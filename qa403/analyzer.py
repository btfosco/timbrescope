"""The QA403 as an instrument, with the safety rules enforced here rather than left to whoever calls it:

- connect and close leave the analyzer as QuantAsylum's application starts it: streaming off, input +42 dBV
  (attenuator in), output -12 dBV;
- a tone needs the output armed, and arming is for the caller to do only after the hookup has been confirmed,
  including how the output is wired: unbalanced (OUT+ only) or balanced (OUT+ and OUT-, which the analyzer drives
  180 degrees apart, so the device sees twice either leg);
- every level is the voltage at the device, and a signal whose peak there, between its samples too, is above the
  ceiling's (a sine's at 0 dBV unless armed higher) is refused, whatever its shape; with a balanced output each leg
  plays half;
- after any error during a tone the output is flushed with silence where possible and disarmed;
- a block that played (or, with limit_silent, any block) and read more than INPUT_PEAK_LIMIT_V at the peak on an
  analyzer input disarms the output as soon as it is read (input_over says which input and how much), and nothing plays again until the caller clears it, after
  the hookup has been confirmed afresh: a level typed at the generator into a gain not yet measured can't be checked
  before it plays, but it isn't let play on;
- the input never reaches 0 dBV within VIA6_S of the attenuator coming out: from an attenuated range (+24 dBV and up)
  it goes through +6 dBV and waits there, and from a lower range it waits out what is left. Otherwise the analyzer
  produces a burst on both inputs about a second later (docs/protocol.md);
- after a sample-rate change the converters' clock takes up to ~40 s to settle, and THD+N reads high until it has:
  acquisitions wait out relock_s (clock_settling, wait_for_clock);
- a block that lost frames, as far as the arrival of its transfers tells (arrivals.of_acquisition), is taken again once,
  through every one of these rules anew, where that is the same acquisition over again (acquisitions.acquiring); the record
  returned says what it lost (Recording.losses);
- the LINK LED is kept lit as QuantAsylum's application keeps it: the scratch register written and read back every
  0.25 s (keepalive), during acquisitions and live streams too; the status registers (USB supply and current,
  temperature) once a second.

Nothing here knows about high voltage: keeping anything over +/-40 V (peak, DC included) away from the inputs stays with
whoever wires the bench."""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from . import acquisitions
from . import arrivals
from . import protocol as P
from . import signals
from .errors import (AboveCeiling, CaptureOnly, NotArmed, NotConnected, OtherUnit, QA403Error, Silenced, TransferError,
                     Unplugged)
from .transport import STREAM_QUEUE_S, DeviceInfo, Transport, UsbTransport, stream_depth

REST_INPUT_DBV = 42
REST_OUTPUT_DBV = -12
OUTPUT_MARGIN_DB = 0.5          # a tone's peak stays at least this far below the output range's full-scale peak
CEILING_TOLERANCE = 1e-6       # a peak this much over the ceiling (relative) is at it: the true-peak estimates of one waveform
                                # (looped or not) agree within it; 0.00001 dB
OVERLOAD_FRACTION = 0.999       # ADC counts this close to full scale mean the input clipped
WIRINGS = ("unbalanced", "balanced")
INPUT_PEAK_LIMIT_V = 40.0       # peak, DC included, on an analyzer input: they take 40 V RMS (56 V at the peak, DC included)
INPUT_OVER_DB = 0.1             # a peak more than this over it is past it (40.5 V): a level held at it (sweeps and searches
INPUT_OVER_MARGIN = 10 ** (INPUT_OVER_DB / 20)   # aim at it exactly) is not; the stop and every check use this one figure
RELOCK_S = 45.0                 # after a sample-rate change: THD+N settled after 12, 20 and 36 s at 96, 192 and 48 kHz
def _stream_takes(transport) -> frozenset:
    """What a transport's stream() takes by name (the program's own transports take it all; a stand-in may not). Asked each
    time: a stream can be replaced on the object or its class at any time."""
    import inspect
    try:
        return frozenset(inspect.signature(transport.stream).parameters)
    except (TypeError, ValueError):
        return frozenset()


def _takes_stop(transport) -> bool:
    return {"stop", "stop_gate"} <= _stream_takes(transport)


_RATE_CHANGED_AT: Dict[str, float] = {}   # per analyzer serial: when this process last changed its sample rate
REACH_WINDOW_S = 0.2            # what a run reached (QA403.reach): the highest RMS over a Hann window this long (top_rms)


def top_rms(x: np.ndarray, fs: int) -> float:
    """The highest RMS, volts, over any REACH_WINDOW_S of x, each window Hann-weighted (its weights add up to a tenth
    of a second) and a quarter of one from the next, its mean taken off (the analyzer's own offset is not the device's).
    A tone reads its own RMS whether or not it fits a window a whole number of times (within 0.01 dB from 20 Hz up,
    0.05 dB from 12.5 Hz), a multitone up to 0.3 dB over its RMS and NPR up to 0.6 dB: a plain tenth of a second reads
    a low tone up to 0.4 dB high, and a Hann window a tenth of a second long a multitone about 1 dB high. A block no
    longer than one window: the whole block, Hann-weighted. The stops during a run read their recordings the same way
    (app.engine.recorded_top_dbv)."""
    x = np.asarray(x, dtype=float)
    if x.size == 0:
        return 0.0
    x = x - x.mean()
    sq = x * x
    win = max(16, int(REACH_WINDOW_S * fs))
    if sq.size <= win:
        w = np.hanning(sq.size + 2)[1:-1]
        return float(np.sqrt(sq @ w / w.sum()))
    w = np.hanning(win + 2)[1:-1]
    top = float(sq[-win:] @ w)                      # the block's end: a window ending there
    for off in range(0, win, max(1, win // 4)):
        k = (sq.size - off) // win
        if k:
            top = max(top, float((sq[off:off + k * win].reshape(k, win) @ w).max()))
    return float(np.sqrt(top / w.sum()))


@dataclass
class Recording:
    left: np.ndarray             # IN L, volts, the analysed block only
    right: np.ndarray            # IN R
    fs: int
    input_range: int
    output_range: Optional[int]  # None when the outputs were silent
    tone_hz: Optional[float]     # the bin-centred frequency actually played
    tone_dbv: Optional[float]
    seconds: float
    overloaded: bool             # the ADC reached full scale within what is returned (the block, or all of it with keep_all)
    adc_peak_fraction: float     # the largest ADC count there, a fraction of full scale
    output_wiring: Optional[str] = None   # "unbalanced" or "balanced" when a signal played
    input_wiring: str = "unbalanced"      # as the caller described it: the analyzer always reads IN+ minus IN-
    block_start: int = 0                  # where the block starts in the played stream, in frames (for phase readings)
    since_change_s: Optional[float] = None  # from the last input-range change to the stream's start, seconds on the analyzer's
                                            # clock: the block's first frame came this plus block_start / fs after the change
    over_input: bool = False              # an input read past INPUT_PEAK_LIMIT_V in it: the outputs were disarmed after it
    losses: List[dict] = field(default_factory=list)      # where frames of it may be missing, places counted in it, as a
                                          # listening session's losses (docs/api.md); [] for a clean one. Nothing is filled
    repeated: bool = False                # one before it lost frames and was thrown away
    account: Any = field(default=None, repr=False, compare=False)      # what a run's count holds of it, and that count
    tally: Any = field(default=None, repr=False, compare=False)        # (acquisitions.made)

    def part(self, first: int, frames: Optional[int] = None, since: Optional[int] = None) -> "Recording":
        """The `frames` frames from frame `first` on (None: all the rest), where only those are used: the places of its
        losses are counted there, one that touches none of them is none of its own, and the run's count follows. `since`:
        the frame the place of that part was worked out from, where it was (arrivals.within)."""
        last = len(self.left) if frames is None else first + frames
        out = replace(self, left=self.left[first:last], right=self.right[first:last],
                      losses=arrivals.within(self.losses, first, len(self.left[first:last]), since))
        acquisitions.recount(out)
        return out


def input_peaks(raw_l: np.ndarray, raw_r: np.ndarray, input_range: int, cal: Tuple[float, float]) -> Tuple[Tuple[float, bool], ...]:
    """Per input, from its raw ADC counts: the largest |volts| on the analyzer's input itself (before any gain or
    divider in front of it is taken out, DC included), and whether it clipped there (then the input carried that or
    more)."""
    out = []
    for x, c in ((raw_l, cal[0]), (raw_r, cal[1])):
        top = float(np.abs(x).max(initial=0))
        out.append((float(P.adc_to_volts(np.array([top]), input_range, c)[0]), top >= OVERLOAD_FRACTION * P.FULL_SCALE))
    return tuple(out)


def input_over_of(peaks: Tuple[Tuple[float, bool], ...]) -> Optional[dict]:
    """{channel, peakV, read, words} when an input read past INPUT_PEAK_LIMIT_V (by more than INPUT_OVER_DB), the higher
    one named first; None otherwise. peaks: input_peaks'."""
    over = [(v, clip, c) for c, (v, clip) in zip("LR", peaks) if v > INPUT_PEAK_LIMIT_V * INPUT_OVER_MARGIN]
    if not over:
        return None
    over.sort(reverse=True)
    say = lambda v, clip: (f"{v:.0f}" if v >= 999.5 else f"{v:.3g}") + " V peak" + (" or more (it clipped)" if clip else "")
    read = " and ".join(f"IN {c} {say(v, clip)}" if k else f"IN {c} read {say(v, clip)}" for k, (v, clip, c) in enumerate(over))
    words = (f"{read}, more than the {INPUT_PEAK_LIMIT_V:g} V peak this app lets the analyzer's inputs take: the "
             "outputs were silenced.")
    return {"channel": over[0][2], "peakV": round(over[0][0], 3), "read": read, "words": words}


class QA403:
    """One analyzer. Use as a context manager so it is always left at rest:

        with QA403() as qa:
            quiet = qa.record(32768)                        # outputs silent: no arming needed
            qa.arm(0.0)                                     # only after the hookup is confirmed
            rec = qa.record(131072, tone_hz=1000, tone_dbv=0.0)
    """

    def __init__(self, transport: Optional[Transport] = None, *, sample_rate: int = 48000,
                 settle_s: float = 0.3, via6_s: Optional[float] = 0.1, input_wiring: str = "unbalanced",
                 relock_s: float = RELOCK_S, keepalive_s: Optional[float] = None,
                 on_lost: Optional[Callable[[Exception], None]] = None, capture_384: bool = False):
        self.transport = transport if transport is not None else UsbTransport()
        # 384 kHz is capture only and has to be asked for by name (capture_384): nothing plays at it, the outputs are
        # sent zeros, and more output chunks are kept in flight (a chunk lasts 5 ms there).
        self.capture_384 = bool(capture_384)
        P.sample_rate_index(sample_rate, self.capture_384)
        self.sample_rate = sample_rate
        self.settle_s = settle_s              # wait after an input-range change before recording
        self.via6_s = via6_s                  # minimum time between the attenuator coming out and 0 dBV; None: no wait
        self.ceiling_dbv: Optional[float] = None
        # taken by disarm, and by a stream around its last look at the stop and its handing over of a chunk, so no chunk
        # is handed over once disarm has returned
        self.arm_gate = threading.RLock()
        # Set when a block that played read past INPUT_PEAK_LIMIT_V on an input ({channel, peakV, words}): the output is
        # disarmed then, and stays refused (armed False, NotArmed with the words) until the caller sets it back to None,
        # which it does only once the hookup has been confirmed again: arm() alone doesn't clear it.
        self.input_over: Optional[dict] = None
        # While set, a block with the outputs silent is held to the same limit, and stops the same way: a DAC's capture,
        # where something other than the analyzer plays into its inputs (docs/api.md, the rules, item 3). The caller sets
        # it for the length of such a capture.
        self.limit_silent = False
        # While a block with a signal is in flight (handed to the analyzer and not yet back): when it ends, on
        # time.monotonic(); None otherwise. Disarming doesn't stop a block in flight: it plays to its end (see playing).
        self._playing_until: Optional[float] = None
        self.output_wiring = "unbalanced"     # set by arm()
        self.armed_channels = "LR"            # set by arm(): the outputs the confirmed hookup names, the only ones that play
        if input_wiring not in WIRINGS:
            raise ValueError(f"input wiring {input_wiring!r}: choose one of {WIRINGS}")
        self.input_wiring = input_wiring      # labels recordings; the hardware always reads IN+ minus IN-
        # The gain (dB) of whatever sits between the device and IN L, IN R: a divider or probe negative, a preamp
        # positive. Recordings are divided by it, so every level is the device's; overload is still the ADC's own.
        self.ext_db: Tuple[float, float] = (0.0, 0.0)
        # An attenuator (pad) between each output and the device, in dB (0: none). Levels and the ceiling are the
        # device's, what comes out of the pad; the outputs play that much more to give them. The person at the bench
        # has to have said the pad is there (the hookup): without it the device would get all of that.
        self.pad_db: float = 0.0
        self.output_pin: Optional[int] = None  # an output range (dBV) to stay on whatever plays; None: the smallest that fits
        self.unit: dict = {}                   # this unit's own figures as the app measured and kept them (app.baseline.unit_of)
        self.connected = False
        self.info: Optional[DeviceInfo] = None
        self.calibration: Optional[P.Calibration] = None
        self.input_range = REST_INPUT_DBV
        self.output_range = REST_OUTPUT_DBV
        self._input_changed_at = 0.0
        self._frames_since_change: Optional[int] = None   # frames captured since the input range last changed
        self._attenuator_out_at = -1e9        # when the input last left an attenuated range
        self.rate_written = False
        self._live = None                     # the LiveSession running, if any (see live())
        # Told when a block starts streaming (how many seconds it should take) and when it ends (None), for a progress
        # line that moves inside a long capture: on_capture(seconds) then on_capture(None).
        self.on_capture: Optional[Callable[[Optional[float]], None]] = None
        # Told once a block's samples are flowing (the transport's first input chunk back, or the simulated one's start),
        # with how many frames of the block had already passed then and, from the real transport, the monotonic time it
        # saw them (at=): what starts at this moment plays into the block (a test file's player). On the real analyzer
        # it is called from a thread of its own, never the USB event pump; a fault of its own never breaks the block.
        self.on_started: Optional[Callable[..., None]] = None
        self.relock_s = relock_s              # how long acquisitions wait after a sample-rate change (0: not at all)
        self.rate_changed_at: Optional[float] = None
        self.keepalive_s = keepalive_s        # also keep LINK lit from a background thread this often (None: only
                                              # before acquisitions)
        self.on_lost = on_lost                # called from that thread if it finds the analyzer gone
        self.firmware: Optional[int] = None   # status registers (read-only, see protocol.STATUS_REGISTERS)
        self.serial_register: Optional[str] = None
        self.telemetry: Optional[dict] = None
        self.link_error: Optional[str] = None
        self._pattern = 0
        self._last_telemetry = -1e9
        self._ka_thread: Optional[threading.Thread] = None
        self._ka_stop = threading.Event()
        self._pings_off_in = None             # the live session in which a ping failed: no more pings during it
        # What every block read since reach_reset() reached, per input ("L", "R"): {"rmsV": the highest RMS at the
        # device (top_rms, after the gain before the inputs), "peakV": the largest peak on the analyzer's input itself,
        # DC included}. Single acquisitions and live blocks alike, kept or not: probes, retakes and regulating tries too.
        self.reach: Dict[str, Dict[str, float]] = {}
        self._reach_lock = threading.Lock()

    # -- what the inputs read ---------------------------------------------------------------------------------------
    def reach_reset(self) -> None:
        """Start counting what the inputs reach afresh (a run, or live mode, starting)."""
        with self._reach_lock:
            self.reach = {}

    def reach_add(self, at_device: Tuple[np.ndarray, np.ndarray], at_inputs: Tuple[np.ndarray, np.ndarray]) -> None:
        """Count a block read: (IN L, IN R) in volts at the device, and the same on the analyzer's inputs."""
        fs = self.sample_rate
        for c, d, i in zip("LR", at_device, at_inputs):
            if d is None or i is None or len(d) == 0:
                continue
            rms, pk = top_rms(d, fs), float(np.abs(i).max())
            with self._reach_lock:
                r = self.reach.get(c) or {"rmsV": 0.0, "peakV": 0.0}
                self.reach[c] = {"rmsV": max(r["rmsV"], rms), "peakV": max(r["peakV"], pk)}

    def reach_summary(self) -> Dict[str, Dict[str, Optional[float]]]:
        """What the inputs reached since reach_reset(), per input: {"rmsDbv": the highest RMS at the device, dBV (None
        for silence), "peakV": the largest peak on the analyzer's input, volts}, to 3 decimals. {} if nothing was read."""
        with self._reach_lock:
            reach = {c: dict(r) for c, r in self.reach.items()}
        return {c: {"rmsDbv": round(20 * math.log10(r["rmsV"]), 3) if r["rmsV"] > 0 else None,
                    "peakV": round(float(r["peakV"]), 3)} for c, r in sorted(reach.items())}

    # -- connection -------------------------------------------------------------------------------------------------
    def connect(self, expect_serial: Optional[str] = None) -> DeviceInfo:
        """Open the analyzer and set it up. expect_serial: the unit it must be; another serial, or none readable, is
        closed again before it is set up (writing the sample rate clicks the outputs): OtherUnit. The transport's open has
        by then written the stop command to it (UsbTransport._recover), and no other register."""
        self._not_live()                          # (a stream that would not stop is still open on this connection: close)
        info = self.transport.open()
        if expect_serial is not None and (not info.serial or info.serial != expect_serial):
            self.transport.close()
            raise OtherUnit("The analyzer opened is another one, or one whose serial can't be read. Only the stop "
                            "command, which is sent whenever an analyzer is opened, was written to it.")
        try:
            self._verify_link()
            self._rest()
            # The registers read back what was last written (tested 9 Nov 2026), so the rate is written only when it
            # changes: writing it resets the converters, which clicks the outputs.
            rate = P.sample_rate_index(self.sample_rate, self.capture_384)
            self.rate_written = self.transport.read_register(P.REG_SAMPLE_RATE) != rate
            if self.rate_written:
                self.transport.write_register(P.REG_SAMPLE_RATE, rate)
                _RATE_CHANGED_AT[info.serial] = time.monotonic()
                time.sleep(0.1)               # PyQa40x: let the converters restart before the next register write
            self.rate_changed_at = _RATE_CHANGED_AT.get(info.serial)
            self.transport.write_register(P.REG_CAL_PAGE, P.CAL_PAGE_SELECT)
            words = [self.transport.read_register(P.REG_CAL_DATA) for _ in range(P.CAL_PAGE_WORDS)]
            self.calibration = P.decode_calibration(b"".join(int(w).to_bytes(4, "little") for w in words))
        except Exception:
            self.transport.close()
            raise
        self.info, self.connected = info, True
        self._input_changed_at = self.clock()
        self._frames_since_change = 0             # (connecting sets the input range: a change)
        self._read_identity()
        if self.keepalive_s:
            self._ka_stop.clear()
            self._ka_thread = threading.Thread(target=self._keepalive_loop, name="qa403-keepalive", daemon=True)
            self._ka_thread.start()
        return info

    # -- the link, the LINK LED and the status registers ---------------------------------------------------------------
    def _next_pattern(self) -> int:
        self._pattern = (self._pattern + 1) & 0xFFFF
        return 0x51A40000 | self._pattern

    def _verify_link(self) -> None:
        """Write a pattern to the scratch register and read it back, as QuantAsylum's code checks the link. A program
        that died mid-exchange can leave a stale answer waiting, so a second try before giving up."""
        for _ in range(2):
            pattern = self._next_pattern()
            self.transport.write_register(P.REG_SCRATCH, pattern)
            got = self.transport.read_register(P.REG_SCRATCH)
            if got == pattern:
                self.transport.last_ping = time.monotonic()
                return
        raise TransferError(f"the analyzer answered {got:#010x} for {pattern:#010x} on its scratch register: unplug it, "
                            "plug it back in and connect again")

    def _read_identity(self) -> None:
        """Firmware build and serial number from the status registers, best effort (they are not published)."""
        try:
            self.firmware = int(self.transport.read_register(P.REG_FIRMWARE))
            raw = self.transport.read_register(P.REG_SERIAL)
            self.serial_register = P.serial_text(raw) if raw else None
            self._read_telemetry()
        except Unplugged:
            raise
        except (QA403Error, ValueError):
            pass

    def _read_telemetry(self) -> None:
        try:
            mv = self.transport.read_register(P.REG_USB_MV)
            ma = self.transport.read_register(P.REG_USB_MA)
            deci_c = self.transport.read_register(P.REG_TEMPERATURE)
        except Unplugged:
            raise
        except (QA403Error, ValueError):
            return
        self.telemetry = {"usbVolts": round(mv / 1000.0, 3), "usbMilliamps": int(ma),
                          "temperatureC": round(deci_c / 10.0, 1), "at": time.time()}

    def keepalive(self) -> bool:
        """One keepalive: the LINK ping (the scratch register written and read back, transport.ping) and, once a second,
        the status registers. It runs during a continuous stream too when the transport allows it (ping_in_streams),
        as QuantAsylum's application pings during measurements; otherwise it is skipped there, returning False: where the
        transport doesn't allow it, or for the rest of a live session in which a ping failed (the next one pings again)."""
        with self.transport.io_lock():
            if not self.connected:
                return False
            if self.transport.is_streaming() and (not self.transport.ping_in_streams
                                                  or (self._pings_off_in is not None and self._pings_off_in is self._live)):
                return False
            ok = self.transport.ping()
            self.link_error = None if ok else "the analyzer's scratch register read back wrong"
            if time.monotonic() - self._last_telemetry >= P.TELEMETRY_S:
                self._read_telemetry()
                self._last_telemetry = time.monotonic()
        return True

    def keepalive_if_due(self) -> None:
        if self.connected and time.monotonic() - self.transport.last_ping >= P.KEEPALIVE_S:
            try:
                self.keepalive()
            except Unplugged:
                raise
            except QA403Error:
                pass

    def _keepalive_loop(self) -> None:
        period = max(0.05, float(self.keepalive_s or P.KEEPALIVE_S))
        while not self._ka_stop.wait(min(0.05, period / 4)):
            if not self.connected:
                return
            if time.monotonic() - self.transport.last_ping < period:
                continue
            try:
                self.keepalive()
            except Unplugged as e:
                self.link_error = str(e)
                if self.on_lost is not None:
                    try:
                        self.on_lost(e)
                    except Exception:
                        pass
                return
            except QA403Error as e:
                self.link_error = str(e)
                if self.transport.is_streaming() and self._live is not None:
                    self._pings_off_in = self._live             # a ping failed during a live stream: none for the rest of it

    def _stop_keepalive(self) -> None:
        t, self._ka_thread = self._ka_thread, None
        self._ka_stop.set()
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2.0)

    # -- the clock after a sample-rate change ---------------------------------------------------------------------------
    def clock_settling(self) -> float:
        """Seconds left until the converters' clock has settled after the last sample-rate change (relock_s after it).
        Until then THD+N reads up to 15 dB high: the QA403 re-locks its clock in small phase steps (measured
        10 Nov 2026, captures/2026-11-10_settling_checks; docs/protocol.md, "Sample-rate changes", has the figures)."""
        if self.rate_changed_at is None or self.relock_s <= 0:
            return 0.0
        return max(0.0, self.rate_changed_at + self.relock_s - time.monotonic())

    def wait_for_clock(self, progress: Optional[Callable[[float], None]] = None,
                       cancelled: Optional[Callable[[], bool]] = None) -> None:
        """Wait out clock_settling(), telling `progress` the seconds left every half second; `cancelled` ends it early."""
        while True:
            left = self.clock_settling()
            if left <= 0 or (cancelled is not None and cancelled()):
                return
            if progress is not None:
                progress(left)
            time.sleep(min(0.5, left))

    CLOSE_LOCK_S = 10.0                  # the longest close waits for the exchange lock (a ping is far shorter)

    def close(self) -> None:
        """Back to rest and let go of the analyzer. Safe to call twice, and after an unplug. A live session ends first: no
        register is written and nothing is closed under its open stream. Where its threads have not ended after all that
        stop() waits, the connection stays as it is, open, and they let go of it as they end (or the process does, ending;
        the next one to open the analyzer stops what still streams, UsbTransport._recover): that is raised."""
        self.ceiling_dbv = None
        self._stop_keepalive()
        live = self._live
        if live is not None:
            live.stop()
        # marked disconnected under the exchange lock a keep-alive takes (keepalive): a ping under way (the keep-alive
        # thread can outlast the wait for it) ends before the transport closes, and none starts after, so nothing this
        # driver sends reaches a transport opened again after it (the simulation's one object, a change of rate). An
        # acquisition holding the lock longer than CLOSE_LOCK_S is not waited for beyond it.
        lock = self.transport.io_lock()
        got = lock.acquire(timeout=self.CLOSE_LOCK_S) if hasattr(lock, "acquire") else False
        try:
            was, self.connected = self.connected, False
        finally:
            if got:
                lock.release()
        if live is not None and live.when_ended(self._let_go):
            raise TransferError("The analyzer's stream has not stopped, so the connection is still open. It is closed when the "
                                "stream stops, or when the app quits.")
        if was:
            self._let_go()

    def _let_go(self) -> None:
        """At rest, and the connection closed (no stream is open)."""
        try:
            self._rest()
        except QA403Error:
            pass
        finally:
            self.transport.close()

    def __enter__(self) -> "QA403":
        if not self.connected:
            self.connect()
        return self

    def __exit__(self, *exc) -> None:
        try:
            self.close()
        except TransferError:                     # (the block's own error isn't covered up by this one)
            if exc[0] is None:
                raise

    def _rest(self) -> None:
        self.transport.write_register(P.REG_STREAM, P.STREAM_STOP)
        self.transport.write_register(P.REG_OUTPUT_RANGE, P.output_range_index(REST_OUTPUT_DBV))
        self.transport.write_register(P.REG_INPUT_RANGE, P.input_range_index(REST_INPUT_DBV))
        self.output_range, self.input_range = REST_OUTPUT_DBV, REST_INPUT_DBV

    def _need(self) -> None:
        if not self.connected:
            raise NotConnected("Connect to the analyzer first.")

    def _not_live(self) -> None:
        """Single acquisitions and range changes from outside wait until a live session stops (the session's own
        thread changes ranges through here, with its stream stopped)."""
        live = self._live
        if live is not None and live.running and threading.current_thread() is not live._thread:
            raise QA403Error("A live session is running: change it through its own controls, or stop it first.")

    # -- ranges -----------------------------------------------------------------------------------------------------
    def set_input_range(self, dbv: int) -> None:
        self._need()
        self._not_live()
        index = P.input_range_index(dbv)
        if dbv == self.input_range:
            return
        if dbv == 0 and self.via6_s is not None:
            if self.attenuator_in:
                self._write_input(6)
            self._sleep(self.via6_s - (self.clock() - self._attenuator_out_at))
        self._write_input(dbv)
        self._input_changed_at = self.clock()
        self._frames_since_change = 0

    def _write_input(self, dbv: int) -> None:
        was_in = self.attenuator_in
        self.transport.write_register(P.REG_INPUT_RANGE, P.input_range_index(dbv))
        self.input_range = dbv
        if was_in and not self.attenuator_in:
            self._attenuator_out_at = self.clock()

    @property
    def attenuator_in(self) -> bool:
        return self.input_range >= P.ATTENUATOR_FROM_DBV

    def _set_output_range(self, dbv: int) -> None:
        if dbv != self.output_range:
            self.transport.write_register(P.REG_OUTPUT_RANGE, P.output_range_index(dbv))
            self.output_range = dbv

    def output_range_for(self, peak_volts: float) -> int:
        """The smallest output range whose full-scale peak clears the tone's peak by OUTPUT_MARGIN_DB; or the pinned
        range (output_pin), refusing a signal that doesn't fit it."""
        need = None
        for rng in P.OUTPUT_RANGES_DBV:
            if peak_volts <= np.sqrt(2) * 10 ** ((rng - OUTPUT_MARGIN_DB) / 20):
                need = rng
                break
        if need is None:
            raise AboveCeiling(f"a {peak_volts:.2f} V peak is beyond the analyzer's largest output range"
                               + (f": through the {self.pad_db:g} dB attenuator after the outputs, the device can be given "
                                  f"{P.OUTPUT_RANGES_DBV[-1] - OUTPUT_MARGIN_DB - self.pad_db - 20 * np.log10(self.leg_scale):+.1f} dBV at most"
                                  if self.pad_db else ""))
        if self.output_pin is not None:
            if need > self.output_pin:
                raise AboveCeiling(f"a {peak_volts:.2f} V peak on an output leg doesn't fit the {self.output_pin:+d} dBV output "
                                   f"range it is pinned to (it needs {need:+d} dBV): pin a higher range, or Auto.")
            return self.output_pin
        return need

    # -- arming -----------------------------------------------------------------------------------------------------
    def arm(self, ceiling_dbv: float = 0.0, output: str = "unbalanced", channels: str = "LR") -> None:
        """Allow signals up to `ceiling_dbv` (RMS of a sine) at the device, for the output wiring the user confirmed:
        "unbalanced" (OUT+ only) or "balanced" (OUT+ and OUT-), on the outputs that hookup names (`channels`: "L", "R"
        or "LR"); a signal on any other output is refused (NotArmed). Call only after that hookup has been confirmed.
        After a block read past the inputs' limit (input_over) nothing plays, armed or not, until input_over is set back
        to None."""
        self._need()
        if output not in WIRINGS:
            raise ValueError(f"output wiring {output!r}: choose one of {WIRINGS}")
        if channels not in ("L", "R", "LR"):
            raise ValueError("channels is 'L', 'R' or 'LR'")
        self.ceiling_dbv = float(ceiling_dbv)
        self.output_wiring = output
        self.armed_channels = channels

    def _need_outputs(self, plays: str) -> None:
        """Refuse a signal on an output the hookup armed for doesn't name (arm's channels): NotArmed, before it plays.
        `plays`: the outputs that carry something ("L", "R", "LR" or "")."""
        off = [f"OUT {c}" for c in "LR" if c in plays and c not in self.armed_channels]
        if off:
            raise NotArmed(f"{' and '.join(off)} {'is' if len(off) == 1 else 'are'} not among the outputs the confirmed hookup "
                           "names: nothing played.")

    def disarm(self) -> None:
        with self.arm_gate:           # never between a stream's last look at the stop and its handing over of a chunk
            self.ceiling_dbv = None

    @property
    def input_changed_at(self) -> float:
        """When the input range last changed (or the analyzer connected), on the analyzer's clock (clock())."""
        return self._input_changed_at

    @property
    def frames_since_change(self) -> Optional[int]:
        """The frames the analyzer has captured since its input range last changed (each record's whole stream, its
        lead-in and tail too), or None before the first change: the time since the change on the acquisition's own
        count, which no wait for the relays or gap between records adds to (so never more than the time passed)."""
        return self._frames_since_change

    @property
    def attenuator_out_at(self) -> float:
        """When the input last left an attenuated range (+24 dBV and up), on the analyzer's clock (clock()); on the way
        to 0 dBV that is the change to +6 dBV, VIA6_S before the input changed."""
        return self._attenuator_out_at

    # -- the analyzer's own time ----------------------------------------------------------------------------------------
    @property
    def pace(self) -> float:
        """How many times faster than the wall clock the analyzer's time runs: 1 for the real one. A simulated analyzer
        sped up (qa403.fake with realtime=n: the self-test's shards that don't watch the clock) runs n times faster, and
        so do the waits for it to settle after a range change: only the waits (what they wait for, and the data, are the
        same). An unpaced one (realtime=False) waits them out in full, as the real one does."""
        return max(1.0, float(getattr(self.transport, "speed", 1.0) or 1.0))

    def clock(self) -> float:
        """The analyzer's time, in seconds: time.monotonic(), sped up by pace. The waits after a range change are timed
        on it (settle_s, via6_s, and the app's own watching for the inputs to settle)."""
        return time.monotonic() * self.pace

    def _sleep(self, seconds: float) -> None:
        """Wait `seconds` of the analyzer's time (see pace); nothing when it is not more than 0."""
        if seconds > 0:
            time.sleep(seconds / self.pace)

    @property
    def armed(self) -> bool:
        return self.ceiling_dbv is not None and self.input_over is None

    @property
    def playing(self) -> bool:
        """True while a block with a signal is in flight: handed to the analyzer and still playing. Disarming refuses
        the next block but doesn't end this one, so only this says whether a single acquisition's signal is sounding
        (a live session's is its own: LiveSession.running)."""
        return getattr(self, "_playing_until", None) is not None

    def _inputs_read(self, peaks: Tuple[float, float]) -> bool:
        """After a block that played: an input past INPUT_PEAK_LIMIT_V disarms the output there and then (input_over).
        True when it did."""
        over = input_over_of(peaks)
        if over is None:
            return False
        self.ceiling_dbv = None
        if self.input_over is None:
            self.input_over = over
        return True

    def _check_ceiling(self, *at_device: np.ndarray, periodic: bool = False) -> None:
        """Refuse anything whose peak at the device, between its samples too (signals.true_peak_of: a waveform held to
        the ceiling on its samples alone runs up to 3 dB over it between them), is above the ceiling. One array per
        channel; periodic: each loops round and round (a live session's waveform)."""
        if self.input_over is not None:
            raise NotArmed(self.input_over["words"])
        if self.ceiling_dbv is None:
            raise NotArmed("The output isn't armed. Confirm the hookup, then arm it.")
        limit = np.sqrt(2) * 10 ** (self.ceiling_dbv / 20)   # the peak of a sine at the ceiling
        peak = max((float(signals.true_peak_of(np.asarray(x, dtype=float), periodic=periodic)) for x in at_device), default=0.0)
        if peak > limit * (1 + CEILING_TOLERANCE):
            # the excess in dB too: a few hundredths of a percent over read the same volts either side of "above"
            ex = 20 * float(np.log10(peak / limit))
            by = "under 0.001 dB" if ex < 0.001 else f"{ex:.3g} dB" if ex < 100 else f"{ex:.0f} dB"
            raise AboveCeiling(f"the device would see {peak:.3f} V peak, {by} above the {self.ceiling_dbv:+.1f} dBV ceiling "
                               f"({limit:.3f} V peak)")

    @property
    def leg_scale(self) -> float:
        """Each output leg's share of the voltage at the device: all of it unbalanced, half of it balanced."""
        return 0.5 if self.output_wiring == "balanced" else 1.0

    @property
    def out_scale(self) -> float:
        """Volts on each output leg for one volt at the device: the wiring's share, times what the attenuator after
        the outputs takes away."""
        return self.leg_scale * 10 ** (float(self.pad_db) / 20)

    # -- acquisition ------------------------------------------------------------------------------------------------
    @property
    def capture_only(self) -> bool:
        """At 384 kHz: the inputs capture, the outputs stay silent."""
        return self.sample_rate == P.CAPTURE_RATE

    def _no_playing(self) -> None:
        if self.capture_only:
            raise CaptureOnly("384 kHz is capture only: nothing plays at this sample rate. Choose 192 kHz or lower to play.")

    def record_waveform(self, n: int, left: Optional[np.ndarray] = None, right: Optional[np.ndarray] = None,
                        keep_all: bool = False) -> Recording:
        """Play any waveform (volts at the device; lead-in + n + tail frames, see signals.lead_frames; None = silent)
        and record both inputs. Same rules as a tone: armed, under the ceiling, outputs faded to zero at both ends.
        keep_all returns the whole recording, lead-in and tail included, instead of the n-frame block."""
        self._need()
        self._not_live()
        fs = self.sample_rate
        total = signals.lead_frames(fs) * 2 + n
        bufs = []
        for b in (left, right):
            if b is None:
                bufs.append(np.zeros(total))
                continue
            b = np.asarray(b, dtype=float)
            if len(b) != total:
                raise ValueError(f"waveform is {len(b)} frames; expected lead-in + n + tail = {total}")
            bufs.append(signals.fade_ends(b, fs))
        playing = any(np.any(b) for b in bufs)
        return self._play(n, bufs[0], bufs[1], tone_hz=None, tone_dbv=None, playing=playing, keep_all=keep_all)

    def record(self, n: int, tone_hz: Optional[float] = None, tone_dbv: Optional[float] = None,
               channels: str = "L", dwell_s: float = 0.0, centre_n: Optional[int] = None) -> Recording:
        """Record an n-frame block from both inputs, with the outputs silent or playing a tone on `channels`
        ("L", "R" or "LR"). n is a multiple of 2048 frames (any power of two from 2048 up). dwell_s plays the tone
        that much longer before the block (rounded up to whole 2048-frame chunks), for a device that needs time to
        settle at a new frequency or level. centre_n: the tone is bin-centred for blocks of that many frames (n holds
        several of them, to average)."""
        self._need()
        self._not_live()
        fs = self.sample_rate
        extra = 0
        if tone_hz is None:
            out_l = out_r = signals.silence(fs, n)
            freq = None
        else:
            if dwell_s < 0:
                raise ValueError("dwell_s can't be negative")
            extra = -(-int(round(dwell_s * fs)) // P.CHUNK_FRAMES) * P.CHUNK_FRAMES
            if tone_dbv is None:
                raise ValueError("a tone needs a level (tone_dbv)")
            if channels not in ("L", "R", "LR"):
                raise ValueError("channels is 'L', 'R' or 'LR'")
            wave, freq = signals.tone(tone_hz, tone_dbv, fs, n, extra_lead=extra, centre_n=centre_n)
            silent = np.zeros_like(wave)
            out_l = wave if "L" in channels else silent
            out_r = wave if "R" in channels else silent
        return self._play(n, out_l, out_r, tone_hz=freq, tone_dbv=tone_dbv, playing=tone_hz is not None,
                          skip=signals.lead_frames(fs) + extra, of=None if tone_hz is None else (float(tone_hz), float(tone_dbv)))

    def _play(self, n: int, out_l: np.ndarray, out_r: np.ndarray, tone_hz: Optional[float],
              tone_dbv: Optional[float], playing: bool, keep_all: bool = False,
              skip: Optional[int] = None, of: Any = None) -> Recording:
        """One acquisition (_play_once), and where its record lost frames the same once more, that record thrown away: every
        rule it passed is asked again, from the start. Not after a block that clipped (its level isn't known) or went past the
        inputs' limit, or with the outputs disarmed since, nor where whoever makes the acquisition says, with the record
        before them, that a second would not be the same or that the run would not have played on (acquisitions.acquiring);
        the record is then returned with its losses, as a second one is. `of`: what it is, for the count of those."""
        how = dict(tone_hz=tone_hz, tone_dbv=tone_dbv, playing=playing, keep_all=keep_all, skip=skip)
        rec = self._play_once(n, out_l, out_r, **how)
        if rec.losses and acquisitions.used() and not rec.over_input and not rec.overloaded and (self.armed or not playing) \
                and acquisitions.may_repeat(rec):
            self._need()
            self._not_live()
            acquisitions.prepare()
            rec = self._play_once(n, out_l, out_r, **how)
            rec.repeated = True
        acquisitions.made(rec, of if of is not None else "signal" if playing else "silence")
        return rec

    def _play_once(self, n: int, out_l: np.ndarray, out_r: np.ndarray, tone_hz: Optional[float],
                   tone_dbv: Optional[float], playing: bool, keep_all: bool = False,
                   skip: Optional[int] = None) -> Recording:
        if n < P.CHUNK_FRAMES or n % P.CHUNK_FRAMES:
            raise ValueError(f"block length {n} must be a multiple of {P.CHUNK_FRAMES} frames")
        fs = self.sample_rate
        lead = signals.lead_frames(fs)
        freq = tone_hz
        at_device = (out_l, out_r)
        scale = self.out_scale
        plays = ("L" if np.any(out_l) else "") + ("R" if np.any(out_r) else "")
        if playing:
            self._no_playing()
            self._check_ceiling(out_l, out_r)
            self._need_outputs(plays)
            out_l, out_r = out_l * scale, out_r * scale                         # volts on each leg, ahead of any attenuator
            # the range from the waveform's true peak: a stimulus held to the ceiling on its samples still runs higher
            # between them, and the margin was set against samples
            self._set_output_range(self.output_range_for(float(max(signals.true_peak_of(out_l, periodic=False),
                                                                   signals.true_peak_of(out_r, periodic=False)))))
        else:
            # Silent: the quietest output range. The outputs' own noise follows their range (on a loopback, -112 dBV
            # on -12 dBV, -111.3 on -2, -106.7 on +8, -98.3 on +18; 10 Nov 2026), so a noise reading mustn't depend
            # on what the last tone needed.
            self._set_output_range(REST_OUTPUT_DBV if self.output_pin is None else self.output_pin)
        self._sleep(self.settle_s - (self.clock() - self._input_changed_at))
        self.wait_for_clock()
        self.keepalive_if_due()
        if playing:
            # Again, right before it plays: the waits above can be seconds, and the output may have been disarmed (Outputs
            # off, the hookup withdrawn), stopped by an input past its limit, or re-armed for something else meanwhile.
            if self.input_over is not None:
                raise NotArmed(self.input_over["words"])
            if self.ceiling_dbv is None:
                raise NotArmed("The output was disarmed while the analyzer waited to play: nothing played.")
            if self.out_scale != scale:
                raise NotArmed("The output's wiring or attenuator changed while the analyzer waited to play: nothing played.")
            self._check_ceiling(*at_device)
            self._need_outputs(plays)                  # re-armed meanwhile for other outputs
        cal = self.calibration
        dac_r_db, dac_l_db = cal.dac_db[self.output_range]          # slot 0 (OUT R) takes the 'left' factor
        if self.capture_only:                          # zeros, whatever the calibration would make of silence
            data_out = bytes(len(out_l) * P.FRAME_BYTES)
        else:
            data_out = P.interleave_out(P.volts_to_dac(out_l, self.output_range, dac_l_db),
                                        P.volts_to_dac(out_r, self.output_range, dac_r_db))
        since_change = self.clock() - self._input_changed_at
        t0 = time.monotonic()
        told = self.on_capture
        if told is not None:
            told(len(out_l) / fs)                      # the block plays and records in real time: this long, near enough
        if playing:
            self._playing_until = time.monotonic() + len(out_l) / fs / self.pace
        # this acquisition's own notice of its samples flowing, given to its stream alone (never a field of the shared
        # transport, which another caller could replace or clear), and to none other: not the flush after a failed tone
        started = self.on_started
        kw = {} if started is None else {"started": started}
        takes = _stream_takes(self.transport)
        times: List[Tuple[float, float]] = []
        if "in_flight" in takes:                       # as long in the queue at every rate, playing or not
            kw["in_flight"] = stream_depth(fs)
        if "times" in takes:
            kw["times"] = times
        if playing and not self.capture_only and _takes_stop(self.transport):
            # sound stops when its authorisation goes (Stop, Cancel, Outputs off, a hookup withdrawn, a block past the
            # inputs' limit): the rest of the tone is not handed to the analyzer, chunk by chunk
            kw["stop"] = lambda: self.ceiling_dbv is None or self.input_over is not None
            kw["stop_gate"] = self.arm_gate
        try:
            data_in = self.transport.stream(data_out, **kw)
        except Silenced:
            if playing:
                self._after_failed_tone()
            raise NotArmed("The outputs were disarmed while the tone played: the rest of it was not sent.") from None
        except QA403Error:
            if playing:
                self._after_failed_tone()
            raise
        finally:
            self._playing_until = None
            if told is not None:
                told(None)
        seconds = time.monotonic() - t0
        raw_l, raw_r = P.deinterleave_in(data_in)
        if self._frames_since_change is not None:
            self._frames_since_change += len(raw_l)
        adc_l_db, adc_r_db = cal.adc_db[self.input_range]
        start = lead if skip is None else skip
        keep = slice(None) if keep_all else slice(start, start + n)
        # overload in what is returned: a spike in the lead-in or the dwell, thrown away, doesn't make a clean block clipped
        peak = float(max(np.abs(raw_l[keep]).max(initial=0), np.abs(raw_r[keep]).max(initial=0)) / P.FULL_SCALE)
        in_l = P.adc_to_volts(raw_l, self.input_range, adc_l_db)[keep]          # volts on the analyzer's inputs
        in_r = P.adc_to_volts(raw_r, self.input_range, adc_r_db)[keep]
        left = in_l * 10 ** (-self.ext_db[0] / 20)                                # volts at the device
        right = in_r * 10 ** (-self.ext_db[1] / 20)
        self.reach_add((left, right), (in_l, in_r))
        # what played reached the inputs: past what they take, the outputs stop now, before anything else plays (with
        # limit_silent, a silent block too: what another source played)
        over = (playing or self.limit_silent) and \
            self._inputs_read(input_peaks(raw_l[keep], raw_r[keep], self.input_range, (adc_l_db, adc_r_db)))
        first = 0 if keep_all else start               # what is kept, from the stream's frame `first` on
        losses = arrivals.of_acquisition(fs, times, first, len(left)) if times else []
        return Recording(left, right, fs, self.input_range, self.output_range if playing else None,
                         freq, tone_dbv, seconds, peak >= OVERLOAD_FRACTION, peak,
                         self.output_wiring if playing else None, self.input_wiring,
                         block_start=first, since_change_s=since_change, over_input=over, losses=losses)

    def live(self, block: int = 32768, tone_hz: Optional[float] = None, tone_dbv: Optional[float] = None,
             channels: str = "L", queue_blocks: int = 8, wait_when_full: bool = False, hop: Optional[int] = None,
             waveform=None, waveform_hz: Optional[float] = None, round_to_bin: bool = True,
             keep_when_full: bool = False, ahead_s: float = STREAM_QUEUE_S):
        """Start a live acquisition for Bench mode (qa403.live): the analyzer streams without a break, the generator
        plays continuously (or not at all, tone_hz None), and consecutive `block`-frame blocks come back from
        next_block(). `hop` (frames, up to `block`) starts a block that often: overlapping blocks, sooner. Use it as a
        context manager so it always stops. A tone needs the output armed. `waveform` (left, right: volts at the device,
        one length) plays any waveform round and round instead of a tone, under the same ceiling.

        For a session that plays nothing: `keep_when_full` never throws a block away for a slow reader, and lists what was
        lost all the same (LiveSession.losses); `ahead_s` is how long the transfers queued with the analyzer last, so how
        long the program may be held up before the stream runs dry."""
        self._need()
        self._not_live()
        if tone_hz is not None or waveform is not None:
            self._no_playing()
        from .live import LiveSession
        # A simulated analyzer sped up (pace) stands in for real time, where the reader keeps up: it waits for its reader
        # rather than drop a block, so what is read is the same at any speed (a queue of one is the idle tone's: never read)
        if not wait_when_full and queue_blocks > 1 and (self.pace > 1.0 or keep_when_full and getattr(self.transport, "realtime", None) is False):
            wait_when_full = True
        session = LiveSession(self, block, tone_hz, tone_dbv, channels, queue_blocks, wait_when_full, hop, waveform, waveform_hz, round_to_bin=round_to_bin,
                              keep_when_full=keep_when_full, ahead_s=ahead_s)
        self._live = session
        session.start()
        return session

    def _after_failed_tone(self) -> None:
        """Something went wrong while a tone played: disarm, and push a short silent block so the outputs end at zero
        whatever sample they stopped on. Best effort: after an unplug there is nothing to talk to."""
        self.ceiling_dbv = None
        try:
            self.transport.stream(bytes(P.CHUNK_BYTES))
        except QA403Error:
            pass
        except Exception:
            pass

    def unplugged(self) -> None:
        """For the app: mark the connection lost after an Unplugged error."""
        self.connected = False
        self.ceiling_dbv = None
        self._stop_keepalive()
        try:
            self.transport.close()
        except Exception:
            pass
