"""A simulated QA403 for tests: registers, a calibration page, and the outputs looped back to the inputs through the
same scaling as the real analyzer, with its output-to-input delay (the real unit's, 46.3036 frames at 48 kHz: whole frames
and a fraction), an input noise floor per range, optional distortion, an
optional device with gain that clips softly and an output impedance into a load (an amplifier), and the burst the real one gives about a second after a change from an attenuated range straight to 0 dBV.
It also logs every register write, and can be absent, busy or unplugged. Continuous streams (open_stream) carry the
latency across chunks, so a continuous tone comes back continuous; they can log what they played (keep_stream_out).
Paced (realtime), a stream takes as long as the real analyzer's would; realtime=n paces it n times faster (the self-test's
shards that don't watch the clock), with the same data: only the waits shorten (see speed). Each stream's noise is its
own (from the seed and the stream's number), so what one holds never depends on how long the streams before it ran.

An injected source (`source`, None by default: then nothing here changes) stands for a device on its own clock whose
outputs feed the inputs while the analyzer's outputs are unconnected, as in DAC work [design 12.9, 13.1] (a simulated
DAC, dac.sim.dac: anything with volts(channel, fs, t0_s, n)). The arrangement is the program's own simulation, not a
model from a publication. Each input then reads source.volts("L" or "R", fs, t0, n) for every frame
streamed, lead-in and tail included, in place of what the outputs drive (the wiring, the device chain and the loop's
delay play no part); the analyzer's own side stays as it is: its input distortion, coupling, hum, noise per range,
pops, thumps, the burst and the ADC's clipping. The source's time base (`source_time_s`, seconds) runs across
records: a single acquisition starts at it and moves it on by its frames over the rate plus `source_gap_s` (the time
between two records); a continuous stream moves it on chunk by chunk, and by the gap when it closes."""
from __future__ import annotations

import functools
import math
import threading
import contextlib
import time
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from . import protocol as P
from .errors import AnalyzerBusy, AnalyzerNotFound, ShortRead, Silenced, TransferError, Unplugged
from .transport import STREAM_QUEUE_S, DeviceInfo, Stream, StreamStats, Transport, stream_depth
from .sweep import LOOPBACK_DELAY_FRAMES

FD_HALF = 40                        # the fractional part of the delay: a 2 x FD_HALF + 1 tap filter, exact (within 0.0001 dB and
FD_BAND = 0.9                       # degree) up to FD_BAND x the Nyquist frequency, 0.45 x the rate, rolling off above it


@functools.lru_cache(maxsize=32)
def fractional_delay_taps(frac: float, half: int) -> np.ndarray:
    """A least-squares FIR delaying by half + frac frames over 0 to FD_BAND x Nyquist: the error against an ideal delay,
    in amplitude and phase, integrated over that band, as small as 2 x half + 1 taps allow."""
    k = np.arange(2 * half + 1)
    wp = FD_BAND * np.pi
    q = wp * np.sinc((k[:, None] - k[None, :]) * wp / np.pi)        # the integral of cos(w (k - l)) from 0 to wp
    b = wp * np.sinc((k - half - frac) * wp / np.pi)
    taps = np.linalg.solve(q, b)
    taps.setflags(write=False)
    return taps


def band_limited(v: np.ndarray, law, oversample: int) -> np.ndarray:
    """v through a law with no memory (law(x) -> y), as a device in the analogue domain followed by an ideal anti-alias
    filter at the analyzer's input: what the law adds is worked out on v interpolated `oversample` times (band-limited,
    from its spectrum) and kept only below the Nyquist frequency, so a product above it is filtered away, not folded
    back onto the band (a product of order k needs oversample >= (k + 1) / 2 to come out clean). v itself passes
    unchanged at its own samples. The buffer is taken whole (no carry): for a one-shot acquisition."""
    n = len(v)
    if n == 0:
        return v
    m = 1 << int(math.ceil(math.log2(n + 1024)))       # zero padding: what wraps round is silence
    x = np.fft.rfft(v, m)
    x[-1] *= 0.5                                         # the Nyquist bin, shared between its two images
    up = np.zeros(oversample * m // 2 + 1, dtype=complex)
    up[:len(x)] = x * oversample
    xu = np.fft.irfft(up, oversample * m)
    d = np.fft.rfft(law(xu) - xu)[:m // 2 + 1] / oversample
    d[-1] = 0.0                                          # nothing kept at the Nyquist frequency itself
    return v + np.fft.irfft(d, m)[:n]


# The simulated time between two records on an injected source's time base, seconds: what the program spends between
# acquisitions (range changes, analysis), so two records in a row are not one continuous span [design 12.9: a time
# base that runs across records]. A judgement of the build, not a measured figure.
SOURCE_GAP_S = 0.05

# Noise floor per input range, 20 Hz-20 kHz, dBV: 0, +6 and +42 measured (tube-bench trial); the rest interpolated.
FLOOR_DBV = {0: -116.7, 6: -113.0, 12: -109.0, 18: -105.0, 24: -95.0, 30: -89.0, 36: -83.0, 42: -77.1}


class FakeAnalyzer(Transport):
    def __init__(self, *, adc_db: float = 9.6, dac_db: float = -1.2, latency: Optional[float] = None,  # wiring: {"IN L": "OUT L"}
                                                                                      # unbalanced, "OUT L±" balanced
                 wiring: Optional[Dict[str, Optional[str]]] = None, distortion: Tuple[float, float] = (0.0, 0.0),
                 noise: bool = True, seed: int = 1, present: bool = True, busy: bool = False, realtime=False,
                 dut_gain_db: float = 0.0, dut_clip_v: Optional[float] = None, dut_out=None,
                 crosstalk_db_1k: Optional[float] = None, jig=None, hum=None, dut_hp=None, dut_noise: float = 0.0,
                 dut_knee: Optional[float] = None, input_coupling_hz: Optional[float] = None, dut_in=None,
                 source=None, source_time_s: float = 0.0, source_gap_s: float = SOURCE_GAP_S,
                 coupling_follows_source: bool = False, range_settle_v: float = 0.0, shared_noise: float = 0.0):
        self.page = P.encode_calibration({r: (adc_db, adc_db - 0.007) for r in P.INPUT_RANGES_DBV},
                                         {r: (dac_db, dac_db + 0.001) for r in P.OUTPUT_RANGES_DBV})
        self.cal = P.decode_calibration(self.page)
        # The output-to-input delay in frames, whole and fractional: None, the real unit's at each rate
        # (LOOPBACK_DELAY_FRAMES, 46 whole frames where it isn't known), so a straight loopback reads 0 degrees as the
        # real one does once the app takes that delay off; a number, that delay at every rate.
        self._latency = latency
        self.wiring = wiring if wiring is not None else {"IN L": "OUT L", "IN R": None}
        self.a2, self.a3 = distortion       # y = x + a2*x^2 + a3*x^3, in volts, on the way into the inputs
        # A device between the outputs and the inputs: a gain, and an output that clips softly at dut_clip_v
        # (v -> clip * tanh(v / clip)), as an amplifier into its load does; None: no clipping.
        self.dut_gain = 10 ** (dut_gain_db / 20)
        self.pad_db = 0.0                   # an attenuator of this many dB after each output (the bench's, not the driver's)
        self.dut_clip_v = dut_clip_v
        self.dut_out = dut_out              # qa403.dut.OutputStage: its output impedance into a load (None: ideal)
        # Capacitive crosstalk between the channels: each input also gets the other's signal, differentiated by a central
        # difference (np.gradient), crosstalk_db_1k below it at 1 kHz. None: none. The central difference has sin(wT)/(wT)
        # of a true derivative's gain: it rises 6 dB an octave at low frequencies only, falling short of that higher up
        # (at 48 kHz 2.6 dB short at 10 kHz, 14.4 dB at 20 kHz) and peaking at a quarter of the rate.
        self.crosstalk = None if crosstalk_db_1k is None else 10 ** (crosstalk_db_1k / 20)
        # qa403.dut.Jig: an impedance jig on OUT L, IN L at the generator side, IN R at the node (wiring ignored)
        self.jig = jig
        self.cm_wired, self.cmrr_db_1k = False, 80.0     # set cm_wired for a common-mode pass (app/cmrr.py)
        self.hum = list(hum or [])          # [(Hz, volts RMS)]: pickup added at the inputs, hum or a supply's whine
        self.dut_hp = dut_hp                # qa403.dut.HighPass: the device's low-frequency corner (None: DC-coupled)
        self.dut_in = dut_in                # qa403.dut.InputStage: the device's input impedance, loading the generator (None: none)
        # The analyzer's own inputs are AC-coupled (4.7 uF into 100 kohm: about 0.4 Hz on the real one). Given a corner
        # here, each input gets that high-pass, and its capacitor keeps its charge from one recording to the next, as
        # the real one does: what a signal's onset leaves behind is still there when the next recording starts. None
        # (the default): DC-coupled inputs, as this simulation always was.
        self.input_coupling = None
        if input_coupling_hz:
            from .dut import HighPass
            self.input_coupling = HighPass(float(input_coupling_hz))
        self._coupling_state: Dict[str, tuple] = {}
        # Two additions for the tests of the wait for the input to settle, both off by default (and in the demo), when
        # nothing differs from before them. coupling_follows_source: with an injected source, which plays on between
        # recordings, each input's coupling follows it through the gaps, from the source's time it last stood at
        # (_coupled_to), as a real capacitor does, so a tone's start settles across records. range_settle_v: with an
        # injected source and the coupling, the offset each input-range change leaves at both inputs, volts, settling
        # with the coupling's time constant from the source's time at the change, each change's added to those before
        # (L positive, R negative): a judgement of the build standing for what the bench showed, not a measured figure.
        self.coupling_follows_source = bool(coupling_follows_source)
        self._coupled_to: Dict[str, float] = {}
        self._coupled_source = None
        self.range_settle_v = float(range_settle_v)
        self._range_changes: List[float] = []
        self.dut_noise = float(dut_noise)   # the device's own output noise, volts RMS in 20 Hz - 20 kHz (white)
        # Clipping with a knee: straight up to dut_knee x dut_clip_v, then rounding off to dut_clip_v, as a valve stage
        # runs out of swing (None: a tanh from the start, which compresses even quiet signals a little)
        self.dut_knee = dut_knee
        self.pops: list = []                # [(input frame of a stream, volts)]: one-sample spikes, a glitch to catch
        # Spoilt acquisitions, for tests: [{"hz", "dbv" (optional), "faults": ["stale" | "silent" | "dropout" | "partial",
        # ...]}]. The next stream whose tone is at hz (and dbv at the outputs, if given) uses up the first fault: "stale"
        # plays the stream before it again, as it was played (its tone where this one's should be: a device slower than
        # the dwell, a block dropped), "silent" plays nothing, "dropout" falls silent for the middle 40 % of what lies
        # between the lead-in and the tail (a gap in the block), "partial" plays the stream before for the first 60 % of
        # that, then its own (a change of tone part-way). See _spoilt.
        self.spoil: list = []
        self._last_out: Optional[bytes] = None
        self.thumps: list = []              # [(input frame of a stream, volts, seconds)]: decaying steps (app/pop.py)
        # Frames lost on purpose in a continuous stream, for tests: [(input frame of the stream, frames, how)], none by
        # default, when a stream is what it always was. how: "short", the transfer that frame is in comes back cut off
        # there (`frames` is at most the rest of it); "pause", the stream stands still at that frame while as many go by, so
        # that every transfer from there on is complete that much later; "dry", the same, and the stream's queue is seen
        # empty as that transfer is queued (StreamStats.underruns); "unseen", as many frames are dropped there, and the
        # transfers after it come on time with later audio; "error", that transfer fails, and the stream with it. Each
        # happens once.
        self.lose: List[Tuple[int, int, str]] = []
        # Frames lost on purpose in single acquisitions, for tests: [{"frame": the frame of the stream, its lead-in counted,
        # before which the queue is empty, "frames": for how many, "how": "pause" (the default: what comes is as it would have
        # been, later) or "drop" (as many of the inputs' frames go by unread, and what follows them comes), "hz": only in an
        # acquisition that plays this tone (as `spoil`), "after": not in the next so many}], none by default. The first that
        # fits an acquisition is used up by it: for a loss in its repeat too, a second one.
        self.lose_in: List[dict] = []
        # When the computer notices each transfer of a continuous stream, for tests: (its number, when it was complete, s
        # after the stream's start) -> when it is noticed. None: at once.
        self.arrive: Optional[Callable[[int, float], float]] = None
        self.noise = noise
        # The part of each input's own noise power that the two inputs share (a common reference, supply or ground), as a
        # signed fraction from -1 to 1: under nought, in opposite polarity on IN R. Each input's noise keeps its level.
        # 0 (the default and the demo's): each input's noise is its own, drawn as it always was.
        if not -1.0 <= float(shared_noise) <= 1.0:
            raise ValueError("shared_noise is a fraction from -1 to 1")
        self.shared_noise = float(shared_noise)
        self._shared_draw: Optional[np.ndarray] = None       # IN L's draw of it, for IN R of the same buffer
        # An injected source on its own time base [design 12.9] (see the module's docstring): None, the inputs read the
        # outputs.
        self.source = source
        self.source_time_s = float(source_time_s)
        self.source_gap_s = float(source_gap_s)
        self.voiced_with_source = 0     # buffers whose outputs weren't all zeros while a source was set (DAC work: none)
        self._whole_buffer = False         # set while stream() works out a whole acquisition (see _process)
        # Pace streams to the sample rate, as the real analyzer does (demo mode): True at real time, a number n > 0 that
        # many times faster, False not at all (each stream returns as soon as it is worked out). See speed.
        self.realtime = realtime
        self.seed = seed                    # each stream's noise comes from a generator of its own (see _noise_for)
        self.present, self.busy = present, busy
        self.registers: Dict[int, int] = {}
        self.writes: List[Tuple[int, int]] = []
        self.streams = 0
        self.voiced_at_384 = 0          # buffers that weren't all zeros while the rate was 384 kHz (there should be none)
        self.in_flight_asked: Optional[int] = None
        self.unplug_after_streams: Optional[int] = None
        self.is_open = False
        self._cal_word = 0
        self._risky_switch_at: Optional[float] = None   # time of a too-quick change into 0 dBV, for the burst
        self._attenuator_out_at = -1e9
        self.streaming = False
        self.stream_writes: List[Tuple[int, int]] = []  # register writes made while a continuous stream was running
        self.keep_stream_out = False                     # log every output chunk of continuous streams (tests)
        self.stream_out: List[bytes] = []
        self.unplug_after_chunks: Optional[int] = None
        self.stream_chunks = 0
        self._io = threading.RLock()
        self.ping_in_streams = True
        # Status registers, as a QA403 answers them: firmware build 60, a USB supply of 4.85 V at 870 mA, the board at
        # 31.5 degrees C (the units are qa403.protocol's), and a serial number of 0
        self.status = {P.REG_FIRMWARE: 60, P.REG_USB_MV: 4850, P.REG_USB_MA: 870, P.REG_TEMPERATURE: 315,
                       P.REG_SERIAL: 0}

    @property
    def latency(self) -> float:
        """The output-to-input delay at the current sample rate, frames (whole and fractional)."""
        if self._latency is not None:
            return float(self._latency)
        return float(LOOPBACK_DELAY_FRAMES.get(P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)], 46))

    @latency.setter
    def latency(self, frames: Optional[float]) -> None:
        self._latency = frames

    def latency_frames(self, fs: int) -> float:
        """The output-to-input delay at the rate fs, frames (whole and fractional), whatever rate is set now."""
        if self._latency is not None:
            return float(self._latency)
        return float(LOOPBACK_DELAY_FRAMES.get(fs, 46))

    @property
    def speed(self) -> float:
        """How fast the simulation's time runs against the wall clock: 1.0 at real time (realtime=True), n for realtime=n
        (a stream of one second's frames then takes 1/n s), 0.0 unpaced (realtime=False)."""
        r = self.realtime
        if r is True:
            return 1.0
        if not r:
            return 0.0
        return float(r)

    def _clock(self) -> float:
        """The simulation's own clock, in its seconds: the wall clock, sped up as the streams are (speed), so whatever
        it times (the burst about a second after a risky range change) falls at the same place in the data at any speed.
        Unpaced, the wall clock."""
        return time.monotonic() * (self.speed or 1.0)

    def _noise_for(self, stream: int) -> np.random.Generator:
        """The noise generator of one stream, from the seed and the stream's number: a stream (one acquisition, or a
        continuous one) draws only from its own, so its noise is the same whatever came before it. With one generator
        for all, a live stream that ran on a little longer (as it does sped up, or under load: its producer runs ahead of
        its reader by its queue) shifted the noise of every capture after it."""
        return np.random.default_rng([int(self.seed), int(stream)])

    def _pace(self, started: float, seconds: float) -> None:
        """Wait until `seconds` of the simulation's time have passed since `started` (its clock), when paced."""
        speed = self.speed
        if speed > 0:
            wait = (started + seconds - self._clock()) / speed
            if wait > 0:
                time.sleep(wait)

    # -- the Transport interface ------------------------------------------------------------------------------------
    def open(self) -> DeviceInfo:
        if not self.present:
            raise AnalyzerNotFound("No QA403 on USB (simulated).")
        if self.busy:
            raise AnalyzerBusy("The QA403 is in use by another program (simulated).")
        self.is_open = True
        return DeviceInfo("QUANTASYLUM", "QA403 Audio Analyzer", "FAKE_0001", 0)

    def close(self) -> None:
        self.is_open = False

    def _check(self) -> None:
        if not self.is_open:
            raise Unplugged("The analyzer connection is closed (simulated).")

    def write_register(self, reg: int, value: int) -> None:
        self._check()
        P.pack_write(reg, value)                    # refuses unpublished registers, as the real transport does
        if reg == P.REG_INPUT_RANGE:
            now = self._clock()
            was_in = P.INPUT_RANGES_DBV[self.registers.get(reg, 7)] >= P.ATTENUATOR_FROM_DBV
            if was_in and P.INPUT_RANGES_DBV[value] < P.ATTENUATOR_FROM_DBV:
                self._attenuator_out_at = now
            # Seen on the bench: into 0 dBV from an attenuated range, or within ~1 ms of the attenuator coming out
            # (+42 -> +6 -> 0), gives the burst; 50 ms at +6 first does not.
            if value == 0 and (was_in or now - self._attenuator_out_at < 0.04):
                self._risky_switch_at = now
            elif value != 0:
                self._risky_switch_at = None
            if (self.range_settle_v and self.source is not None and self.input_coupling is not None
                    and value != self.registers.get(reg, 7)):
                self._range_changes.append(float(self.source_time_s))
        if reg == P.REG_CAL_PAGE:
            self._cal_word = 0
        if self.streaming and reg != P.REG_STREAM:
            self.stream_writes.append((reg, value))
        self.registers[reg] = value
        self.writes.append((reg, value))

    def read_register(self, reg: int) -> int:
        self._check()
        P.pack_read(reg)
        if reg in P.STATUS_REGISTERS:
            return self.status[reg]
        if reg == P.REG_CAL_DATA:
            word = int.from_bytes(self.page[4 * self._cal_word:4 * self._cal_word + 4], "little")
            self._cal_word = (self._cal_word + 1) % P.CAL_PAGE_WORDS
            return word
        return self.registers.get(reg, 0)

    def is_streaming(self) -> bool:
        return self.streaming

    def stream(self, out: bytes, in_flight: Optional[int] = None, started=None, stop=None, stop_gate=None,
               times: Optional[list] = None) -> bytes:
        """As the real transport's: started (one acquisition's own notice, QA403.on_started) is told once, when the
        samples flow, here at the stream's start on the source's time base; a fault of its own never breaks the
        acquisition. stop: asked before each chunk is handed over, as the real transport asks it (Silenced, nothing more
        sent); on_chunk(i), when set, is told each chunk handed over (a test's count), and a paced simulation takes the
        chunks' time as they go. times: each input transfer's, as the real transport gives them, at the sample rate however
        the simulation is paced; frames are only lost (lose_in) where they are asked for."""
        self.in_flight_asked = in_flight
        with self._io:                    # the acquisition's own, held under the acquisition's lock
            if stop is not None:
                n = len(out) // P.CHUNK_BYTES
                held = stop_gate if stop_gate is not None else contextlib.nullcontext()
                for i in range(n):
                    hook = getattr(self, "on_chunk", None)
                    if hook is not None:
                        hook(i)
                    with held:                  # the last look and the handing over: one step to a disarm
                        if stop():
                            raise Silenced(f"stopped at chunk {i} of {n}: the outputs were disarmed (simulated)")
                        self.chunks_handed = getattr(self, "chunks_handed", 0) + 1
            self._notice = started
            self._stop_paced = stop if self.speed > 0 else None     # paced: asked again as each chunk's time passes
            lost = self._loses(out) if self.lose_in and times is not None else None
            try:
                if lost is not None and lost.get("how") == "drop":
                    data = self._with_dropped(out, int(lost["frame"]), int(lost["frames"]))
                else:
                    data = self._stream(out)
                if times is not None:
                    times.extend(self._times(len(out) // P.CHUNK_BYTES, lost))
                return data
            finally:
                self._notice = None
                self._stop_paced = None

    def _loses(self, out: bytes) -> Optional[dict]:
        """The entry of lose_in that this acquisition uses up, or None."""
        found = None
        for e in self.lose_in:
            if e.get("after"):
                e["after"] -= 1
            elif found is None and (e.get("hz") is None or self._plays_tone(self._played(out), float(e["hz"]))):
                found = e
        if found is not None:
            self.lose_in.remove(found)
        return found

    def _with_dropped(self, out: bytes, frame: int, frames: int) -> bytes:
        """What the inputs read as `frames` of them go by unread before the stream's frame `frame` (the outputs, which
        have nothing more to play than what they were given, silent at the end)."""
        more = -(-frames // P.CHUNK_FRAMES) * P.CHUNK_BYTES
        data = self._stream(out + bytes(more))
        return data[:frame * P.FRAME_BYTES] + data[(frame + frames) * P.FRAME_BYTES:][:len(out) - frame * P.FRAME_BYTES]

    def _times(self, count: int, lost: Optional[dict]) -> List[Tuple[float, float]]:
        """(when each input transfer was handed over, when it was complete), the queue as deep as the program keeps it, and
        empty once where frames are lost: up to that transfer nothing more is handed over in time."""
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        depth, one, t0 = stream_depth(fs), P.CHUNK_FRAMES / fs, time.monotonic()
        k0 = int(lost["frame"]) // P.CHUNK_FRAMES if lost is not None else count
        late = int(lost["frames"]) / fs if lost is not None else 0.0
        end = lambda k: t0 + (k + 1) * one + (late if k >= k0 else 0.0)        # noqa: E731
        return [(max(t0 if k < depth else end(k - depth), t0 + k0 * one + late if k >= k0 else t0), end(k)) for k in range(count)]

    def _stream(self, out: bytes) -> bytes:
        notice, self._notice = getattr(self, "_notice", None), None
        self._check()
        if not out or len(out) % P.CHUNK_BYTES:
            raise ValueError("stream length is not a whole number of chunks")
        self.streams += 1
        if self.unplug_after_streams is not None and self.streams > self.unplug_after_streams:
            self.is_open = False
            raise Unplugged("The analyzer was unplugged during an acquisition (simulated).")
        started = self._clock()
        played = self._spoilt(out) if self.spoil else out
        self._last_out = played                  # as played: a stale block twice is the tone before, twice
        self._whole_buffer = True
        t0 = self.source_time_s
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        try:
            if notice is not None:        # the samples flow from t0 on the source's time base (QA403.on_started)
                try:
                    notice(0)
                except Exception:         # noqa: BLE001  as the real transport: the listener's fault is its own
                    pass
            # the source's time only when there is a source: subclasses in tests override _process without it
            extra = {} if self.source is None else {"source_t0": t0}
            data = self._process(played, {}, started, 0, self._noise_for(self.streams), **extra)
        finally:
            self._whole_buffer = False
        if self.source is not None:      # the source runs on between records: this one's frames, then the gap
            self.source_time_s = t0 + len(out) / P.FRAME_BYTES / fs + self.source_gap_s
        stop = getattr(self, "_stop_paced", None)
        if stop is None:
            self._pace(started, len(out) / P.FRAME_BYTES / fs)
        else:                            # as the real transport: its stop asked as each chunk would be handed over
            n = len(out) // P.CHUNK_BYTES
            for i in range(n):
                if stop():
                    raise Silenced(f"stopped at chunk {i} of {n}: the outputs were disarmed (simulated)")
                self._pace(started, (i + 1) * P.CHUNK_FRAMES / fs)
        return data

    def _process(self, out: bytes, delay: Dict[str, np.ndarray], started: float, frames_before: int,
                 rng: np.random.Generator, source_t0: Optional[float] = None) -> bytes:
        """Outputs -> inputs for one buffer. `delay` holds the volts at each input still in the delay line from the
        previous buffer of the same stream (empty: silence before), and is updated, so a stream comes back continuous.
        `rng`: the stream's own noise (_noise_for). A whole acquisition (stream(), self._whole_buffer set, not a chunk
        of a continuous stream) has the device's clipping and distortion band-limited (band_limited), as the
        analyzer's anti-alias filter would leave them; a continuous stream's chunks take them sample by sample, and
        their products above the Nyquist frequency fold back onto the band. With a source set, the inputs read it
        from source_t0 (its time base, seconds) instead (see _from_source)."""
        if self.source is not None:
            return self._from_source(out, started, frames_before, rng, source_t0)
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        whole_buffer = self._whole_buffer
        total = self.latency
        whole = int(math.floor(total + 1e-9))
        frac = total - whole
        half = min(FD_HALF, whole) if frac > 1e-9 else 0
        taps = fractional_delay_taps(round(frac, 9), half) if frac > 1e-9 else None
        held = whole + half                      # what the delay line holds from one buffer to the next
        if fs == P.CAPTURE_RATE and out.count(0) != len(out):          # the driver's promise: only zeros go out at the capture-only rate
            self.voiced_at_384 += 1
        out_range = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        in_range = P.INPUT_RANGES_DBV[self.registers.get(P.REG_INPUT_RANGE, 7)]
        frac_l, frac_r = P.deinterleave_out(out)
        dac_slot0, dac_slot1 = self.cal.dac_db[out_range]
        pad = 10 ** (-float(self.pad_db) / 20)          # an attenuator after each output: what the device is given
        outputs = {"OUT L": P.dac_to_volts(frac_l, out_range, dac_slot1) * pad,
                   "OUT R": P.dac_to_volts(frac_r, out_range, dac_slot0) * pad}
        n = len(frac_l)
        adc_l, adc_r = self.cal.adc_db[in_range]
        result = []
        def driven(name):
            src = self.wiring.get(name)
            if src is None:
                return np.zeros(n)
            if src.endswith("±") and self.cm_wired:
                # both legs of the device's input tied to one generator leg: only what its common-mode rejection lets
                # through, cmrr_db_1k down at low frequencies and rising from 1 kHz by the central difference's slope
                # (6 dB an octave at first, sin(wT)/(wT) of a true derivative's: less toward a quarter of the rate)
                leg = outputs[src[:-1]]
                return 10 ** (-self.cmrr_db_1k / 20) * (leg + np.gradient(leg) * fs / (2 * np.pi * 1000.0))
            if src.endswith("±"):                 # "OUT L±": both legs into IN+ and IN-, which read twice one leg
                return 2 * outputs[src[:-1]]
            return outputs[src].copy()
        for name, adc_db in (("IN L", adc_l), ("IN R", adc_r)):
            src = self.wiring.get(name)
            v = driven(name)
            if self.jig is not None:
                if name == "IN R":
                    v = self.jig.apply(outputs["OUT L"], fs)
                else:                             # IN L: the generator's side, unless the jig shapes that too (apply_l)
                    v = self.jig.apply_l(outputs["OUT L"], fs) if hasattr(self.jig, "apply_l") else outputs["OUT L"].copy()
            if self.crosstalk:
                other = driven("IN R" if name == "IN L" else "IN L")
                v = v + self.crosstalk * np.gradient(other) * fs / (2 * np.pi * 1000.0)
            if self.dut_in is not None and src is not None:
                v = self.dut_in.apply(v, fs, delay, "in " + name)
            v = v * self.dut_gain
            if self.dut_hp is not None and src is not None:
                v = self.dut_hp.apply(v, fs, delay, "hp " + name)
            if self.dut_noise and src is not None:
                v = v + rng.normal(0.0, self.dut_noise * np.sqrt((fs / 2) / 19980.0), n)
            if self.dut_clip_v:
                v = band_limited(v, self._clip, 4) if whole_buffer else self._clip(v)
            if self.dut_out is not None and src is not None:
                v = self.dut_out.apply(v, fs, delay, "stage " + name)
            if self.a2 or self.a3:
                v = band_limited(v, self._law, 2) if whole_buffer else self._law(v)
            full = np.concatenate([delay.get(name, np.zeros(held)), v])
            delay[name] = full[len(full) - held:] if held else np.zeros(0)
            # whole frames, and the fraction through the filter (its own half frames come out of the whole ones)
            v = full[:n] if taps is None else np.convolve(full, taps, "valid")[:n]
            result.append(self._at_input(v, name, fs, in_range, adc_db, started, frames_before, rng, src is not None))
        return P.interleave_in(result[0], result[1])

    def _at_input(self, v: np.ndarray, name: str, fs: int, in_range: int, adc_db: float, started: float,
                  frames_before: int, rng: np.random.Generator, connected: bool) -> np.ndarray:
        """The analyzer's own side of one input, from the volts arriving at it to ADC counts: its coupling, hum (on a
        connected input), noise per range, the burst after a risky range change, pops and thumps, and the ADC's
        clipping."""
        n = len(v)
        if self.input_coupling is not None:
            v = self.input_coupling.apply(v, fs, self._coupling_state, "in " + name)
            at = getattr(self, "_settle_at", None)
            if self._range_changes and at is not None:
                tau = 1.0 / (2.0 * math.pi * self.input_coupling.f_hz)
                t = at[0] + np.arange(n) / at[1]
                self._range_changes = [c for c in self._range_changes if t[0] - c < 20.0 * tau]
                for c in self._range_changes:
                    v = v + np.where(t >= c, self.range_settle_v * np.exp(-np.maximum(t - c, 0.0) / tau), 0.0) \
                        * (1.0 if name == "IN L" else -1.0)
        if self.hum and connected:
            t = (frames_before + np.arange(n)) / fs
            for hz, rms in self.hum:
                v = v + rms * np.sqrt(2) * np.sin(2 * np.pi * hz * t + (0.7 if name == "IN R" else 0.0))
        if self.noise:
            sd = 10 ** (FLOOR_DBV[in_range] / 20) * np.sqrt((fs / 2) / 19980.0)
            own = rng.normal(0.0, sd, n)
            if self.shared_noise:
                if name == "IN L":
                    self._shared_draw = rng.normal(0.0, sd, n)
                sign = -1.0 if name == "IN R" and self.shared_noise < 0 else 1.0
                own = math.sqrt(1.0 - abs(self.shared_noise)) * own + sign * math.sqrt(abs(self.shared_noise)) * self._shared_draw
            v = v + own
        if self._risky_switch_at is not None:
            k = int((self._risky_switch_at + 1.0 - started) * fs) - frames_before   # about 1 s after the change
            if -2048 < k < n:
                seg = np.arange(max(k, 0), min(k + 2048, n))
                v[seg] += 0.0891 * np.sin(2 * np.pi * 300 * (seg - k) / fs)
        for frame, volts in self.pops:
            if frames_before <= frame < frames_before + n:
                v[frame - frames_before] += volts
        for frame, volts, tau in self.thumps:      # a switch-on thump: a step that decays with time constant tau
            k = frames_before + np.arange(n) - frame
            on = (k >= 0) & (k < 12 * tau * fs)
            if on.any():
                v[on] += volts * np.exp(-k[on] / (tau * fs)) * (-1.0 if name == "IN R" else 1.0)
        return P.volts_to_adc(v, in_range, adc_db)

    def _from_source(self, out: bytes, started: float, frames_before: int, rng: np.random.Generator,
                     source_t0: Optional[float]) -> bytes:
        """The inputs for one buffer when a source is set: the source's volts at its own time base from source_t0
        (in DAC work the analyzer's outputs are unconnected, so what they play reaches nothing), then the analyzer's
        own side (its input distortion and _at_input). The outputs are only checked: a buffer that wasn't silent is
        counted in voiced_with_source [design 12.3: in DAC work the analyzer plays nothing]."""
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        n = len(out) // P.FRAME_BYTES
        if out.count(0) != len(out):
            self.voiced_with_source += 1
        if fs == P.CAPTURE_RATE and out.count(0) != len(out):
            self.voiced_at_384 += 1
        t0 = self.source_time_s if source_t0 is None else float(source_t0)
        in_range = P.INPUT_RANGES_DBV[self.registers.get(P.REG_INPUT_RANGE, 7)]
        adc_l, adc_r = self.cal.adc_db[in_range]
        result = []
        if self.coupling_follows_source and self.input_coupling is not None:
            self._coupling_follows(fs, t0)
        for name, ch, adc_db in (("IN L", "L", adc_l), ("IN R", "R", adc_r)):
            v = np.array(self.source.volts(ch, fs, t0, n), dtype=float)
            if v.shape != (n,):
                raise ValueError(f"the source gave {v.shape} volts for {n} frames")
            if self.a2 or self.a3:              # the analyzer's own input distortion still applies
                v = band_limited(v, self._law, 2) if self._whole_buffer else self._law(v)
            self._settle_at = (t0, fs)
            try:
                result.append(self._at_input(v, name, fs, in_range, adc_db, started, frames_before, rng, True))
            finally:
                self._settle_at = None
        if self.coupling_follows_source and self.input_coupling is not None:
            self._coupled_to = {"in IN L": t0 + n / fs, "in IN R": t0 + n / fs}
        return P.interleave_in(result[0], result[1])

    def _coupling_follows(self, fs: int, t0: float) -> None:
        """The source's volts through each input's coupling (and the analyzer's input law) from where the coupling last
        stood up to t0, before the recording itself is rendered: the first time, after the source changed, after time
        went back or after a gap longer than ten time constants, from ten time constants back with no charge."""
        span = 10.0 / (2.0 * math.pi * self.input_coupling.f_hz)
        if self._coupled_source is not self.source:
            self._coupled_source, self._coupled_to = self.source, {}
        for name, ch in (("IN L", "L"), ("IN R", "R")):
            key = "in " + name
            last = self._coupled_to.get(key)
            if last is None or last > t0 or t0 - last > span:
                self._coupling_state.pop(key, None)
                last = t0 - span
            m = int(round((t0 - last) * fs))
            if m > 0:
                gap = np.array(self.source.volts(ch, fs, last, m), dtype=float)
                if self.a2 or self.a3:
                    gap = self._law(gap)
                self.input_coupling.apply(gap, fs, self._coupling_state, key)

    def _clip(self, v: np.ndarray) -> np.ndarray:
        """The device's output clipping: a knee (straight to dut_knee x dut_clip_v, then rounding off), or a tanh."""
        c, k = self.dut_clip_v, self.dut_knee
        if k:
            a = np.abs(v) / c
            return np.sign(v) * c * np.where(a > k, k + (1 - k) * np.tanh((a - k) / (1 - k)), a)
        return c * np.tanh(v / c)

    def _law(self, v: np.ndarray) -> np.ndarray:
        """The distortion: y = x + a2 x^2 + a3 x^3 (products to order 3: twice oversampled is enough to keep them clean)."""
        return v + self.a2 * v ** 2 + self.a3 * v ** 3

    def _played(self, out: bytes):
        """(the magnitude spectrum, its bin width, the dBV RMS) of what a buffer plays on its louder output; None for silence."""
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        out_range = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        frac_l, frac_r = P.deinterleave_out(out)
        dac_r, dac_l = self.cal.dac_db[out_range]
        v = [P.dac_to_volts(frac_l, out_range, dac_l), P.dac_to_volts(frac_r, out_range, dac_r)]
        x = max(v, key=lambda a: float(np.max(np.abs(a))))
        if not np.any(x):
            return None
        n = len(x)
        mid = x[n // 4:3 * n // 4]
        return np.abs(np.fft.rfft(x * np.hanning(n))), fs / n, 20 * np.log10(max(float(np.sqrt(np.mean(mid ** 2))), 1e-12))

    @staticmethod
    def _plays_tone(played, hz: float) -> bool:
        """Whether a buffer (_played) plays a tone at hz: a line within half a percent or two bins of it, a tenth of the
        strongest's height or more."""
        if played is None:
            return False
        mag, bin_hz, _ = played
        k, w = int(round(hz / bin_hz)), max(2, int(math.ceil(0.005 * hz / bin_hz)))
        return bool(1 <= k < len(mag) and float(mag[max(1, k - w):k + w + 1].max()) >= 0.1 * float(mag[1:].max()))

    def _spoilt(self, out: bytes) -> bytes:
        """The buffer a spoilt acquisition plays in place of `out` (see self.spoil): the first entry whose tone it plays
        (a line within half a percent or two bins of hz, a tenth of the strongest's height or more: either tone of a
        pair) at its level (the buffer's RMS within 1 dB of dbv, where given) gives up its first fault."""
        got = self._played(out)
        if got is None:
            return out
        dbv = got[2]
        for sp in self.spoil:
            if not sp.get("faults") or (sp.get("dbv") is not None and abs(dbv - sp["dbv"]) > 1.0):
                continue
            if self._plays_tone(got, sp["hz"]):
                fault = sp["faults"].pop(0)
                if fault == "silent":
                    return bytes(len(out))
                prev = (self._last_out * (len(out) // len(self._last_out) + 1))[:len(out)] if self._last_out else None
                if fault == "stale" and prev is not None:
                    return prev
                if fault in ("dropout", "partial"):
                    fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
                    lead = 2048 * max(1, fs // 48000)             # qa403.signals.lead_frames: the lead-in and the tail
                    l, r = (a.copy() for a in P.deinterleave_out(out))
                    span = len(l) - 2 * lead
                    if fault == "dropout":
                        a, b = lead + int(0.3 * span), lead + int(0.7 * span)
                        l[a:b] = 0.0
                        r[a:b] = 0.0
                    elif prev is not None:
                        pl, pr = P.deinterleave_out(prev)
                        cut = lead + int(0.6 * span)
                        l[:cut], r[:cut] = pl[:cut], pr[:cut]
                    return P.interleave_out(l, r)
                return out
        return out

    def open_stream(self, depth: int, ahead_s: float = STREAM_QUEUE_S) -> Stream:
        self._check()
        self.streams += 1
        if self.unplug_after_streams is not None and self.streams > self.unplug_after_streams:
            self.is_open = False
            raise Unplugged("The analyzer was unplugged during an acquisition (simulated).")
        return _FakeStream(self, depth, self._noise_for(self.streams))

    # -- for tests ------------------------------------------------------------------------------------------------------
    def unplug_during_next_stream(self) -> None:
        self.unplug_after_streams = self.streams


class _FakeStream(Stream):
    """A continuous stream through the simulated analyzer: each put() is processed at once, paced as the analyzer is
    (once `depth` chunks are queued, each further one waits for a chunk's worth of playing)."""

    def __init__(self, fake: FakeAnalyzer, depth: int, rng: np.random.Generator):
        self.fake, self.depth, self.rng = fake, depth, rng
        self.stats = StreamStats()
        self.inputs: List[bytes] = []
        self.delay: Dict[str, np.ndarray] = {}
        self.started = fake._clock()
        self.frames = 0
        self.closed = False
        self.source_t0 = fake.source_time_s     # an injected source's time at this stream's first frame
        self.passed = 0                         # frames that went by unread (fake.lose): time runs on without them
        self.paused = 0                         # those of them that the transfers waited for
        self.opened = time.monotonic()
        self.arrivals: List[float] = []         # when each of `inputs` was complete, at the sample rate, however it is paced
        self.failed: Optional[int] = None       # chunks still to hand over before the failed one (fake.lose, "error")
        with fake._io:
            fake.write_register(P.REG_STREAM, P.STREAM_START)
            fake.streaming = True

    def put(self, chunk: bytes) -> None:
        f = self.fake
        f._check()
        if len(chunk) != P.CHUNK_BYTES:
            raise ValueError(f"a stream chunk is {P.CHUNK_BYTES} bytes, not {len(chunk)}")
        f.stream_chunks += 1
        if f.unplug_after_chunks is not None and f.stream_chunks > f.unplug_after_chunks:
            f.is_open = False
            f.streaming = False
            raise Unplugged("The analyzer was unplugged during a live acquisition (simulated).")
        if f.keep_stream_out:
            f.stream_out.append(chunk)
        if f.speed and self.frames >= self.depth * P.CHUNK_FRAMES:
            # Paced: the queue holds `depth` chunks; each further one waits for a chunk's worth of playing.
            f._pace(self.started, (self.frames - self.depth * P.CHUNK_FRAMES) / P.RATE_CODES[f.registers.get(P.REG_SAMPLE_RATE, 0)])
        fs = P.RATE_CODES[f.registers.get(P.REG_SAMPLE_RATE, 0)]
        lost = [x for x in f.lose if self.frames <= x[0] < self.frames + P.CHUNK_FRAMES] if f.lose else []
        for x in lost:
            f.lose.remove(x)
            if x[2] == "error":
                self.failed = len(self.inputs)
        data, pos = b"", 0
        for x in sorted((x for x in lost if x[2] in ("pause", "dry", "unseen")), key=lambda x: x[0]):
            cut = int(x[0]) - self.frames
            data += self._part(chunk, pos, cut, fs)
            pos = cut
            self.passed += int(x[1])
            self.paused += int(x[1]) if x[2] != "unseen" else 0
            self.stats.underruns += 1 if x[2] == "dry" else 0
        data += self._part(chunk, pos, P.CHUNK_FRAMES, fs)
        for x in lost:
            if x[2] == "short":
                data = data[:(x[0] - self.frames) * P.FRAME_BYTES]
        at = (self.frames + P.CHUNK_FRAMES + self.paused) / fs
        self.arrivals.append(self.opened + (at if f.arrive is None else f.arrive(self.frames // P.CHUNK_FRAMES, at)))
        self.inputs.append(data)
        self.frames += P.CHUNK_FRAMES
        if f.source is not None:            # the source's time base moves on chunk by chunk
            f.source_time_s = self.source_t0 + (self.frames + self.passed) / fs
        self.stats.chunks += 1

    def _part(self, chunk: bytes, a: int, b: int, fs: int) -> bytes:
        """What comes back for the chunk's frames a to b (all of it, unless frames are lost in it)."""
        if a >= b:
            return b""
        now = self.frames + a + self.passed
        extra = {} if self.fake.source is None else {"source_t0": self.source_t0 + now / fs}
        return self.fake._process(chunk[a * P.FRAME_BYTES:b * P.FRAME_BYTES], self.delay, self.started, now, self.rng, **extra)

    def get(self, timeout: Optional[float] = None) -> bytes:
        self.fake._check()
        if not self.inputs:
            raise RuntimeError("get() before put(): the simulated stream has nothing to return")
        if self.failed is not None:
            if self.failed == 0:
                raise TransferError("USB transfer errors during a live acquisition (simulated)")
            self.failed -= 1
        data, self.arrived = self.inputs.pop(0), self.arrivals.pop(0)
        if len(data) != P.CHUNK_BYTES:
            raise ShortRead(f"a live input chunk came back with {len(data)} bytes (simulated)", data)
        return data

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        with self.fake._io:
            if self.fake.source is not None:
                self.fake.source_time_s += self.fake.source_gap_s
            self.fake.streaming = False
            if self.fake.is_open:
                try:
                    self.fake.write_register(P.REG_STREAM, P.STREAM_STOP)
                except Exception as e:          # noqa: BLE001  as the real transport's stream
                    self.stop_failed = str(e) or type(e).__name__


class LoudspeakerDriver:
    """The "Loudspeaker driver" fixture: a moving-coil driver in free air on the impedance jig (in FakeAnalyzer's jig
    slot, as qa403.dut.Jig), typical of a 6.5-inch woofer, a part for the Impedance page and a load whose curve Output
    impedance can import. The voice coil's resistance re and inductance le_h in series with the motional impedance, a
    parallel resonant circuit across the coil made from the moving mass, the suspension's compliance and its losses as
    the magnet's Bl turns them:

        Bl^2 = 2 pi fs Mms Re / Qes,  Cms = 1 / ((2 pi fs)^2 Mms),  Rms = 2 pi fs Mms / Qms,
        Zm = 1 / (Rms / Bl^2 + 1 / (j w Cms Bl^2) + j w Mms / Bl^2).

    rs is the jig's series resistor."""

    def __init__(self, rs: float = 100.0, re: float = 5.6, le_h: float = 0.45e-3, fs: float = 42.0, qms: float = 4.2,
                 qes: float = 0.42, mms_g: float = 18.0, input_ohm: float = 100e3):
        self.rs, self.re, self.le_h, self.fs, self.qms, self.qes = float(rs), float(re), float(le_h), float(fs), float(qms), float(qes)
        self.mms_g, self.input_ohm = float(mms_g), float(input_ohm)

    def cms(self) -> float:
        """The suspension's compliance, m/N."""
        return 1.0 / ((2 * np.pi * self.fs) ** 2 * self.mms_g / 1000.0)

    def z(self, f) -> np.ndarray:
        """The driver's own impedance at f Hz (complex ohms)."""
        w = 2 * np.pi * np.asarray(f, dtype=float)
        ws, mms = 2 * np.pi * self.fs, self.mms_g / 1000.0
        bl2 = ws * mms * self.re / self.qes
        rms = ws * mms / self.qms
        with np.errstate(divide="ignore", invalid="ignore"):
            y = rms / bl2 + 1 / (1j * np.where(w > 0, w, 1.0) * self.cms() * bl2) + 1j * w * mms / bl2
            zm = np.where(w > 0, 1 / y, 0.0)
        return self.re + 1j * w * self.le_h + zm

    def response(self, f) -> np.ndarray:
        z = self.z(f)
        zp = z * self.input_ohm / (z + self.input_ohm)
        return zp / (self.rs + zp)

    def apply(self, v: np.ndarray, fs: int, carry=None, key: str = "") -> np.ndarray:
        """The node's voltage for the generator's v: exactly in frequency, over a whole buffer (single acquisitions)."""
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * self.response(f), size)[:n]
