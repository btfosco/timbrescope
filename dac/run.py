"""Playing a signal to the DAC and capturing it [design 7.1, 7.2, 7.4, 8.2 "Margin", 8.5, 4.1], and the pipeline
from a capture to a Part on the DAC's grid (analyse_part). The runner and the pipeline are the program's own
[design 7, 8]; the few textbook parts (cross-correlation, a raised-cosine fade, an envelope by demodulation) are named
where they are used.

The runner. A Runner holds an analyzer (anything with what qa403.analyzer.QA403 offers: sample_rate, input_range,
set_input_range, record) and an open sink stream. For each Plan it

1. makes the signal as sent (dac.signals.make; dac.dsd.render.render for DSD) and plays it, unless the stream already
   plays it ([design 4.1]: play returns at once; the analyzer only records, its outputs stay silent);
2. chooses the input range [design 7.2 item 1]: the first capture of a Runner starts on the highest range, every later
   one on the range the analyzer is on; a short probe gives the peak the analyzer reports (Recording.adc_peak_fraction
   times the range's full scale, so whatever is above the audio band counts), and dac.capture.lowest_range picks the
   range;
3. waits until the tone is steady [design 7.4]: short probes read block by block against their own fit
   (dac.clock.fit.block_phases at the strongest line, the other strong lines alongside), judged by dac.capture.steady;
   a probe with no line over the noise yet (a DAC that starts or unmutes late) is not steady and the wait goes on,
   the range chosen afresh from each probe; after STEADY_GIVE_UP_S of probes it records anyway and says so in the
   capture's meta (steady False: never steady; None with toneSeen False: no line ever stood over the noise);
4. records the reading's length plus the margins of [design 8.2] (record_frames; a capture longer than MAX_FRAMES is
   refused, never shortened), taken again one range up if it overloads, and returns a Capture whose meta holds the
   ranges used, the time since the last range change, any overload, the plan, whether the tone was steady and the feed
   frame the capture started at.

Signals with no tone to time [design 8.5] play with pilots when the plan asks: pilot, signal, pilot as one feed, played
once; the ratio comes from the pilots (dac.clock.fit.pilots_report) and the signal is placed against the signal as sent
by cross-correlation (dac.clock.fit.align) [design 8.5; AP 2700 pp. 289-290]. The range is the one the signal between
the pilots needs; pilots that would hold it higher play lower (meta["pilots"]["downDb"]). A record that misses a pilot
is taken once more, longer by how late the first pilot began. A tone too weak to time by its own lines is taken again
between pilots by Runner.part ([design 8.5]'s table). A part on two ranges [design 7.2 items 2, 3, 5] is captured on its
range, one range up, then on its range again.

The pipeline. analyse_part(name, sent, capture, ...) times the DAC's clock from the signal's own lines
(dac.clock.fit.fit_report), or takes the pilots' fit, or one clock (single_clock), or a fit given from a stronger part
of the session (then placed by cross-correlation); resamples onto the DAC's grid (dac.clock.resample.to_grid, a whole
number of the signal's periods) and splits the coherent part from the remainder (dac.clock.coherent.split). It never
raises for a weak or missing tone: what could not be done is a Part without a grid, the reason in the capture's
meta["analysis"]["why"].

Nothing here plays on the analyzer, opens a device or talks to the computer's audio: the stream is given.
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple, Union, runtime_checkable

import numpy as np

from dac import capture as _CP
from dac import model as _M
from dac import text as _W
from dac import thresholds as _T
from dac.clock import coherent as _CO
from dac.clock import fit as _FIT
from dac.clock import resample as _RS
from dac.errors import DacError, NotBuilt, Refused

__all__ = [
    "Plan", "Analyzer", "Runner", "Stopped", "InputOver", "analyse_part", "record_frames", "reading_periods",
    "STEADY_BLOCK_S", "STEADY_MIN_CYCLES", "STEADY_GIVE_UP_S", "PROBE_S", "MAX_FRAMES", "PILOT_GUARD_S",
    "PILOT_FADE_S", "PILOT_TRIM_S", "PILOT_ENV_BLOCK_S", "PILOT_ENV_WIDE_S", "PILOT_END_BLOCK_S", "PILOT_TAIL_S",
    "ALIGN_MOST_S", "ALIGN_MAX_S", "ALIGN_SIGN_TIE", "DSD_WAIT_S", "DSD_SPARE_S", "RANGES", "ACQUISITION_S_MOST", "READ_S_MOST", "PILOT_DOWN_MOST_DB", "NOT_YET_CODES",
    "SETTLE_S", "SETTLE_MOST_S",
]

RANGES = ("one", "two")

# [design 7.4]: the wait reads blocks this long (or STEADY_MIN_CYCLES of the timed line, if longer); the program's own
# choice: the design fixes the rule (STEADY_LEVEL_DB, STEADY_BLOCKS), not the blocks.
STEADY_BLOCK_S = 0.05
STEADY_MIN_CYCLES = 2.0
# [design 7.4]: "a step of a sweep that never settles is flagged", as the AP 2700 marks a timed-out sweep step
# [AP 2700 pp. 433-434]: the wait gives up after this much probing and records anyway, saying so in the capture's meta.
# The program's own figure ([design 15.2] gives none; the AP 2700's default timeout is 4 s a step).
STEADY_GIVE_UP_S = 3.0
# [design 7.4]: a probe whose lines the fit refuses for these reasons holds no tone yet (a stream that starts late, a
# DAC that unmutes late): it counts as not steady and the wait goes on, rather than ending as "can't be judged".
NOT_YET_CODES = ("no_strong_line", "fit_failed")
# [design 7.2 item 1]: the shortest probe that reads the peak for the range when there is no tone to wait for.
PROBE_S = 0.1
# [design 8.1]: a record is checked for a break on the highest-frequency tone within this of the strongest, as its
# analysis checks it (app.dacanalyse.TONE_WITHIN_DB); the program's choice.
TONE_WITHIN_DB = 20.0
# The longest record asked of the analyzer in one acquisition, frames: enough for the longest reading a plan may ask (a
# measurement's acquisitionS, ACQUISITION_S_MOST) with the margins of [design 8.2] at 384 kHz capture, the highest rate
# ([design 8.2 "Speed"] names a 60 s record at 384 kHz). A capture that needs more is refused with the longest reading
# allowed, never shortened. Whether the analyzer's driver takes this much in one acquisition is to be confirmed at the
# bench.
ACQUISITION_S_MOST = 60.0
READ_S_MOST = ACQUISITION_S_MOST                       # (its name before 0.23.0)
MAX_FRAMES = 1 << 25
# [design 8.5], pilots: the signal is read only this far inside its own span, clear of each pilot's edge and the
# filter's ringing there; each pilot fades in and out over PILOT_FADE_S (so its ends are no clicks); a pilot is timed
# only this far inside where its envelope stands; the envelope is read in blocks of PILOT_ENV_BLOCK_S; the capture runs
# on PILOT_TAIL_S past the feed's end (the device's latency). All the program's own choices, from no source.
PILOT_GUARD_S = 0.05
PILOT_FADE_S = 0.01
PILOT_TRIM_S = 0.05
PILOT_ENV_BLOCK_S = 0.01
PILOT_TAIL_S = 0.25
# [design 8.5]: when blocks of PILOT_ENV_BLOCK_S find fewer than two pilots, the envelope is read again in blocks this
# long (a tenth of the bandwidth): a signal spread wide with much power near the pilot's frequency (the full-scale
# headroom sequence at 44.1 kHz) stands as high as the pilot in 10 ms blocks and joins the pilots into one run. Each
# pilot is then trimmed by PILOT_TRIM_S and half the longer block more. The program's own choice.
PILOT_ENV_WIDE_S = 0.1
# ... and the first pilot's end, the signal after it, is then looked for in blocks of this length (_first_pilot_end).
# The program's own choice.
PILOT_END_BLOCK_S = 0.001
# [design 8.5, 7.2 item 1]: pilots that would hold the range above what the signal needs play lower, by at most this
# much under the -20 dBFS of [design 4.3] (still far over any DAC's noise for timing); past it the pilots set the range
# and the meta says so. The program's own choice.
PILOT_DOWN_MOST_DB = 40.0
# [design 8.5]: a record that misses a pilot is taken once more, longer by where the first pilot began in it; the
# pilot counts as begun where its envelope stands this far over the envelope's median (else the record is taken a whole
# record longer). The program's own choice.
PILOT_ONSET_OVER_DB = 20.0
# [design 8.5]: the fit the test-file route takes from a file's header pilot alone (app.dacsource); a PCM part timed by
# it alone, saved before files carried a closing pilot, is not read again by it
HEADER_PILOT_ALONE_SOURCE = "pilots: the file's header pilot (4.3)"
HEADER_PILOT_ALONE_WORDS = ("Timed by the file's header pilot alone (a record taken before test files carried a "
                            "closing pilot): the header's pilot alone can't bound the DAC's drift over the part.")
# [design 8.5], alignment by cross-correlation: the lag is looked for this far either side of where the stream's frame
# count puts the capture (a device's latency is well under it), over at most ALIGN_MAX_S of the capture.
ALIGN_MOST_S = 0.25
ALIGN_MAX_S = 2.0
# [design 8.5]: a positive correlation this close to the largest in size is taken as the match (see _lag): the
# program's own choice.
ALIGN_SIGN_TIE = 0.01
# A DSD stream plays once (its lead of silence pattern and fade-in first): it is rendered DSD_WAIT_S longer than its
# captures need, for the wait after the lead, and DSD_SPARE_S longer per capture (the gap between records, a probe);
# the wait for it gives up when half of DSD_WAIT_S has passed after the lead. The program's own choices.
DSD_WAIT_S = 3.0
DSD_SPARE_S = 0.3
# The bits of DSD streams a run, or a set of test files, has done with are held as far as this, the latest first: as much
# as the analysis keeps of them (app.dacanalyse.SENT_KEEP_BYTES).
STREAMS_KEEP_BYTES = 256 << 20
# [design 7.2 item 1]: a record that overloads is taken again one range up, at most this many times.
RECORD_TRIES = len(_T.RANGES_DBV)
# The wait for the input to settle (Runner._reading_record; the program's own rule). A record of a reading starts at
# least SETTLE_S after the last thing that disturbed the analyzer's input: the played signal starting (a new level or
# rate is a new signal), the input range changing, or the level wait last seeing the level still moving (a converter
# that unmutes after the play command). It can start later by one acquisition's own overhead (the driver's pause after
# a range change, a record's lead-in, tail and the gap after it); nothing bounds it above but that. An AC-coupled input then carries an offset dying away,
# which at low frequencies reads as a shift of the tone's timing and as one period differing from the next. The bench
# showed about 1.7 mV with a time constant of 0.25 s: about 1.4 s for its timing error on a 20 Hz tone to fall under
# 1 ns, about 1.7 s for its step across a one-second period to fall under the noise. Nothing is measured to decide it
# and nothing is taken again; time already spent since the disturbance counts. The wait is spent recording and
# discarding, at most SETTLE_CHUNK_S at a time, so the analyzer's clock runs on as it does and a stop is heard.
SETTLE_S = 2.0
SETTLE_MOST_S = 30.0
SETTLE_CHUNK_S = 0.5


class Stopped(DacError):
    """The run was stopped (the runner's should_stop said so): the stream is stopped too."""


class InputOver(DacError):
    """A record read past what the analyzer's inputs take (the analyzer's input_over, a dict, as `over`): the stream
    is stopped and nothing plays again in the run (docs/api.md, the rules, item 3)."""

    def __init__(self, over: Dict[str, Any]):
        super().__init__(str(over.get("words", "")))
        self.over = over


# A record that clipped on a range whose clip is under the point where a record is stopped (qa403.analyzer.input_over_of:
# 40 V and 0.1 dB; +24 dBV and lower) can hide a peak past it: the input clips first. The very next record of a DAC run
# is then on a range that shows that point (+30 dBV or higher): where the run's own next record is on one already, that
# record is the look, taken when it would have been; else a short look on the lowest such range (+30 dBV) comes first,
# held to the stop as every record is, and the run goes on as it would have (the program's own rule; a clip on a range
# that shows the point needs none).
LIMIT_LOOK_S = 0.05
# After a look the wait for the input to settle starts again, as after any change of range, at most this many times for
# one reading (Runner._reading_record): past them the reading is taken, its settle meta saying how long it waited.
# The program's own bound.
SETTLE_LOOKS_MOST = 3


def range_clip_v(qa: Any, rng: int) -> float:
    """The volts at the analyzer's input that reach the ADC's full scale on range rng: from the unit's calibration when
    the analyzer has one (the larger of its two inputs), else the range's name plus its clip allowance."""
    cal = getattr(qa, "calibration", None)
    db = getattr(cal, "adc_db", None) if cal is not None else None
    if db is not None and rng in db:
        from qa403 import protocol as _P
        return max(float(_P.adc_to_volts(np.array([_P.FULL_SCALE]), rng, float(d))[0]) for d in db[rng])
    return math.sqrt(2.0) * 10.0 ** ((rng + _T.RANGE_CLIP_ABOVE_NAME_DB) / 20.0)


def shows_limit(qa: Any, rng: int) -> bool:
    """Whether a record on range rng can read a peak past the stop point before the input clips."""
    from qa403.analyzer import INPUT_OVER_MARGIN, INPUT_PEAK_LIMIT_V
    return range_clip_v(qa, int(rng)) > INPUT_PEAK_LIMIT_V * INPUT_OVER_MARGIN


def clipped_blind(qa: Any, rec: Any) -> bool:
    """Whether record rec clipped on a range that can't show the stop point (a look is owed after it)."""
    return (rec is not None and bool(getattr(rec, "overloaded", False))
            and not shows_limit(qa, int(getattr(rec, "input_range", getattr(qa, "input_range", 0)))))


def lost_of(rec: Any) -> Dict[str, Any]:
    """{"losses": what record rec may have lost (qa403.analyzer.Recording.losses)} for the meta of its capture; {} where
    nothing was. A capture that is a part of a record is given that part (Recording.part)."""
    out = [dict(e) for e in getattr(rec, "losses", None) or []]
    return {"losses": out} if out else {}


def limit_look(qa: Any, rec: Any, held: Callable[[Any], Any], changed: Optional[Callable[[], None]] = None,
               back: Optional[int] = None) -> None:
    """After record rec: where it clipped on a range that can't show the stop point, one short record on the lowest range
    that can (held(record) holds it to the stop, and raises where it read past it), then the range put back as it was, or
    to `back` where given (the range the next record is on; changed(), where given, is told the input was disturbed).
    Nothing where rec did not clip, or its range shows it."""
    if not clipped_blind(qa, rec):
        return
    rng0 = int(getattr(rec, "input_range", getattr(qa, "input_range", 0))) if back is None else int(back)
    show = next((r for r in _T.RANGES_DBV if shows_limit(qa, r)), int(_T.RANGES_DBV[-1]))
    from qa403.acquisitions import acquiring
    qa.set_input_range(int(show))
    try:
        with acquiring(kept=False):
            held(qa.record(_chunks(LIMIT_LOOK_S * float(qa.sample_rate))))
    finally:
        if int(qa.input_range) != rng0 and getattr(qa, "input_over", None) is None:
            qa.set_input_range(rng0)
        if changed is not None:
            changed()


@dataclass
class Plan:
    """One part to play and capture: its name ([design 7.6]'s vocabulary), the signal, the reading's length in seconds
    (the record is whole periods of the signal at least this long), the ranges ("one", or "two": also one range up and
    the first range again [design 7.2]) and whether pilots time the clock [design 8.5]."""
    name: str
    spec: _M.SignalSpec
    seconds: float = _T.ACQUISITION_S_DEFAULT
    ranges: str = "two"
    pilots: bool = False

    def __post_init__(self):
        if self.ranges not in RANGES:
            raise ValueError(f"ranges {self.ranges!r}: choose one of {', '.join(RANGES)}")
        if not (isinstance(self.seconds, (int, float)) and math.isfinite(self.seconds) and self.seconds > 0):
            raise ValueError(f"a reading's length must be a number of seconds above 0, not {self.seconds!r}")
        if not isinstance(self.spec, _M.SignalSpec):
            raise ValueError("a plan's spec is a dac.model.SignalSpec")

    def to_json(self) -> Dict[str, Any]:
        return {"name": self.name, "spec": self.spec.to_json(), "seconds": float(self.seconds), "ranges": self.ranges,
                "pilots": bool(self.pilots)}


@runtime_checkable
class Analyzer(Protocol):
    """What the runner needs of an analyzer: what qa403.analyzer.QA403 already offers. record(n) records n frames
    (a multiple of 2048) with the outputs silent."""
    sample_rate: int
    input_range: int

    def set_input_range(self, dbv: int) -> None: ...

    def record(self, n: int) -> Any: ...


# ------------------------------------------------------------------------------------------------ the signal's terms

def _rate_period(sent: Any) -> Tuple[int, int]:
    """(the DAC's rate, the signal's period in DAC frames) of a PcmSignal (its spec's rate) or a DsdStream (its bit
    rate and period in DSD samples)."""
    if isinstance(sent, _M.DsdStream):
        return int(sent.rate), int(sent.period)
    return int(sent.spec.rate), int(sent.period)


def _kind(sent: Any) -> str:
    return str(sent.spec.kind)


def reading_periods(seconds: float, sent: Any) -> Tuple[int, float]:
    """(periods, seconds) of the reading: the fewest whole periods of the signal lasting at least `seconds` (two at
    least for a signal split by its period average [design 8.3]), or (0, seconds) for a signal with no period, or one
    played and read once (dac.signals.response)."""
    rate, period = _rate_period(sent)
    if period <= 0 or getattr(sent, "once", False):          # (a signal read once from end to end repeats nothing)
        return 0, float(seconds)
    ps = period / rate
    k = max(1, int(math.ceil(float(seconds) / ps - 1e-9)))
    if _CO.method_for(_kind(sent)) == "period-average":
        k = max(k, 2)
    return k, k * ps


class BitsLetGo:
    """In place of a DSD stream's bits once a run no longer needs them: their shape. A second of stereo DSD1024 is 98 MB,
    and what is still asked of a stream that has been written or played is its description, lines and figures. Asked for
    the bits themselves it raises, so nothing is ever read as silence."""

    def __init__(self, shape: Tuple[int, ...]):
        self.shape = tuple(int(n) for n in shape)

    def __len__(self) -> int:
        return self.shape[0]

    def __array__(self, *_a: Any, **_k: Any):
        raise ValueError("this DSD stream's bits are no longer held: render it again (dac.dsd.render)")

    def __getitem__(self, _k: Any):
        return self.__array__()


class PackedBits:
    """A DSD stream's bits eight to a byte, as the analysis holds them: it keeps every part of a run, and ten seconds of
    stereo DSD1024 are 1 GB with a byte for each bit. Read as an array they are the bits as they were."""

    def __init__(self, bits: np.ndarray):
        b = np.asarray(bits)
        self.shape = b.shape
        self._packed = np.packbits(b, axis=0)
        self.nbytes = int(self._packed.nbytes)

    def __len__(self) -> int:
        return self.shape[0]

    def __array__(self, dtype: Any = None, copy: Any = None):
        b = np.unpackbits(self._packed, axis=0, count=self.shape[0])
        return b if dtype is None else b.astype(dtype, copy=False)

    def __getitem__(self, k: Any):
        return self.__array__()[k]


def pack_bits(stream: Any) -> Any:
    """The same stream with its bits as PackedBits; anything but a DSD stream with its bits in hand as it is."""
    if not isinstance(stream, _M.DsdStream) or not isinstance(stream.bits, np.ndarray) or not len(stream.bits):
        return stream
    return dataclasses.replace(stream, bits=PackedBits(stream.bits))


def let_bits_go(stream: Any) -> Any:
    """The same stream without its bits (BitsLetGo); anything but a DSD stream as it is."""
    if not isinstance(stream, _M.DsdStream) or isinstance(stream.bits, BitsLetGo):
        return stream
    return dataclasses.replace(stream, bits=BitsLetGo(np.shape(stream.bits)))


def streams_past(streams: Sequence[Any], most: int = STREAMS_KEEP_BYTES) -> List[int]:
    """Which of `streams` (the oldest first) are to be let go so that the bits held are `most` bytes at most: the
    oldest, and never the newest."""
    held = [(i, int(np.asarray(s.bits).nbytes)) for i, s in enumerate(streams)
            if isinstance(s, _M.DsdStream) and not isinstance(s.bits, BitsLetGo)]
    total, out = sum(n for _, n in held), []
    for i, n in held[:-1]:
        if total <= most:
            break
        out.append(i)
        total -= n
    return out


def record_frames(seconds: float, sent: Any, fs: int) -> int:
    """The capture's length for a reading of `seconds` [design 8.2 "Margin"]: the reading as whole periods of the signal
    (reading_periods), plus twice the resampler's reach, the largest clock offset the fit looks for
    (dac.clock.fit.OFFSET_SEARCH_PPM) times the record, and the resampler's guard (dac.clock.resample.margin_frames;
    no lead-in, since the runner waits for the tone first); rounded up to a whole number of 2048-frame chunks.
    Refused "too_long", naming the longest reading allowed at this capture rate, when that is over MAX_FRAMES: a
    record is never cut short of its reading and margins."""
    fs = int(fs)
    if fs <= 0:
        raise ValueError("the capture rate must be above 0")
    rate, _ = _rate_period(sent)
    _, read_s = reading_periods(seconds, sent)
    kt = _RS.kernel_table(fs, _RS.grid_rate(rate, fs, str(sent.spec.fmt)))
    n_read = int(math.ceil(read_s * fs))
    n = n_read + _RS.margin_frames(fs, kt.reach, 0.0, _FIT.OFFSET_SEARCH_PPM, n_read)
    return _within(_chunks(n), fs, read_s, extra=n - n_read)


def _chunks(n: int) -> int:
    return int(max(2048, -(-int(n) // 2048) * 2048))


def _within(n: int, fs: int, read_s: float, extra: int = 0) -> int:
    """n, or Refused "too_long" when a capture of n frames is more than one acquisition takes (MAX_FRAMES): the words
    name the reading asked and the longest allowed at this capture rate (whole periods may make it a little less)."""
    if n <= MAX_FRAMES:
        return n
    most = (MAX_FRAMES - 2048 - int(extra)) / (fs * (1.0 + _FIT.OFFSET_SEARCH_PPM * 1e-6))
    most = math.floor(most * 10.0) / 10.0
    raise Refused("too_long", f"A reading of {_W.num(read_s, 's')} at {_W.num(fs / 1000.0, 'kHz')} capture needs "
                              f"{_W.num(n / fs, 's')} in one acquisition, more than the analyzer is asked to take: the "
                              f"longest reading at this capture rate is about {_W.num(most, 's')}.",
                  readingS=float(read_s), mostS=float(most), frames=int(n))


# ------------------------------------------------------------------------------------------------------ alignment

def _pcm_frames(sig: _M.PcmSignal) -> Callable[[int, int], np.ndarray]:
    """frames(start, n) of the endless play of a PcmSignal as floats, silence before its first frame."""
    def get(start: int, n: int) -> np.ndarray:
        out = np.zeros((n, 2))
        a = max(int(start), 0)
        if a < start + n:
            out[a - start:] = sig.frames(a, start + n - a)
        return out
    return get


def _array_frames(codes: np.ndarray) -> Callable[[int, int], np.ndarray]:
    """frames(start, n) of a once-through feed of codes [m, 2], silence outside it."""
    m = len(codes)

    def get(start: int, n: int) -> np.ndarray:
        out = np.zeros((n, 2))
        a, b = max(int(start), 0), min(int(start) + n, m)
        if a < b:
            out[a - start:b - start] = codes[a:b]
        return out
    return get


def _placed(left: np.ndarray, right: np.ndarray, fit: _M.ClockFit, frames: Callable[[int, int], np.ndarray],
            est_frame: float, max_s: Optional[float] = ALIGN_MAX_S) -> Tuple[_M.ClockFit, Dict[str, Any]]:
    """The fit with a0 set so that DAC time 0 is frame 0 of the feed [design 8.5]: the capture is read at the DAC's
    frame instants under the fit's ratio and drift, and dac.clock.fit.align finds the lag against the feed's frames as
    sent, looked for within ALIGN_MOST_S of est_frame (the feed frame the stream's count puts at capture frame 0), over
    at most max_s of the capture (None: all of it). A feed played once is read whole: a pilot alone matches itself
    shifted by whole cycles, and only the end of the first pilot and the start of the second, together, pin the lag."""
    fs, rate = int(fit.fs_capture), int(fit.rate)
    n = len(left)
    base = _M.ClockFit(fs, rate, (0.0, fit.a[1], fit.a[2]), fit.sigma_s, fit.source)
    t_first, t_last = (float(v) for v in base.dac_time(np.array([0.0, n - 1.0])))
    j_lo = int(math.ceil(t_first * rate))
    j_hi = int(math.floor(t_last * rate))
    m = j_hi - j_lo + 1 if max_s is None else min(j_hi - j_lo + 1, int(max_s * rate))
    if m < 16:
        raise ValueError("the capture is too short to align with the signal as sent")
    j = j_lo + np.arange(m)
    k = base.capture_frame(j / rate)
    idx = np.arange(n, dtype=float)
    got = np.column_stack([np.interp(k, idx, left), np.interp(k, idx, right)])
    most = max(1, int(round(ALIGN_MOST_S * rate)))
    est_g0 = int(round(est_frame)) + j_lo
    sent = frames(est_g0 - most, m + 2 * most)
    # the feed frame at the capture's start is est_g0 + offset with lag = -most - offset: offsets of -most to +most,
    # no further, are lags of 0 down to -2 most
    lag, inverted = _lag(sent, got, 2 * most, lo=-2 * most, hi=0)
    offset = -most - lag                   # feed frames from where the stream's count puts it
    first = est_g0 + offset                # the feed frame at DAC time j_lo / rate of the base
    c = (first - j_lo) / rate
    out = _M.ClockFit(fs, rate, (c, fit.a[1], fit.a[2]), fit.sigma_s, fit.source)
    # a lag at either end of the search is no proof of a match: said, so the record can doubt the placing
    return out, {"lagFrames": int(lag), "offsetFrames": int(offset), "searchFrames": int(2 * most),
                 "atEdge": bool(abs(offset) >= most), "inverted": inverted}


def _lag(sent: np.ndarray, got: np.ndarray, most: int, lo: Optional[int] = None, hi: Optional[int] = None) \
        -> Tuple[int, bool]:
    """The lag of got behind sent (got[k] = sent[k - lag]), lo <= lag <= hi (default -most to most), by
    cross-correlation as dac.clock.fit.align takes it (means off, channels summed, FFT: the textbook
    cross-correlation), and whether the match is inverted.

    align() takes the largest correlation in size, so an inverted path aligns. For a tone that is ambiguous: a tone
    inverted is the same tone half a cycle on, and a pilot faded at its ends pins the lag by little more than that
    (the two differ by under 0.01 % in the simulation). So the largest positive correlation is taken when it is
    within ALIGN_SIGN_TIE of the largest in size (a tone, not inverted), and the largest in size otherwise (a
    broadband signal through an inverting path)."""
    s = np.asarray(sent, float)
    g = np.asarray(got, float)
    s = s - s.mean(axis=0)
    g = g - g.mean(axis=0)
    nfft = 1 << int(math.ceil(math.log2(len(s) + len(g) + 2 * most)))
    corr = np.fft.irfft((np.fft.rfft(g, nfft, axis=0) * np.conj(np.fft.rfft(s, nfft, axis=0))).sum(axis=1), nfft)
    lags = np.arange(-most if lo is None else lo, (most if hi is None else hi) + 1)
    vals = corr[lags % nfft]
    big = int(np.argmax(np.abs(vals)))
    if vals[big] >= 0:
        return int(lags[big]), False
    pos = int(np.argmax(vals))
    if vals[pos] >= (1.0 - ALIGN_SIGN_TIE) * abs(vals[big]):
        return int(lags[pos]), False
    return int(lags[big]), True


def _shift(fit: _M.ClockFit, k0: int) -> _M.ClockFit:
    """The same clock for a record that starts at capture frame k0 of the one the fit is for."""
    s0 = k0 / float(fit.fs_capture)
    a0, a1, a2 = fit.a
    return _M.ClockFit(fit.fs_capture, fit.rate, (a0 + a1 * s0 + a2 * s0 * s0, a1 + 2.0 * a2 * s0, a2),
                       fit.sigma_s, fit.source)


# ------------------------------------------------------------------------------------------------- the pipeline

def _tone_lines(sent: Any) -> List[_M.Line]:
    return [ln for ln in getattr(sent, "lines", ()) or () if ln.role not in _FIT.NOT_SENT_ROLES and ln.amp != 0]


def analyse_part(name: str, sent: Any, capture: _M.Capture, *, fit: Optional[_M.ClockFit] = None,
                 up: Optional[_M.Capture] = None, again: Optional[_M.Capture] = None, single_clock: bool = False,
                 characterisation: Optional[_CP.Characterisation] = None,
                 full_scale_v: Union[None, float, Mapping[str, float]] = None) -> _M.Part:
    """A capture onto the DAC's grid, split [design 7.3, 8.1 to 8.3, 8.5], as a Part; `up` and `again`
    [design 7.2 items 2, 3] analysed the same way and nested as Part.up and Part.again.

    The clock: one clock (dac.clock.fit.unity) when single_clock; the pilots' fit when the capture has one
    (meta["pilotFit"], a ClockFit or its to_json) or `fit` is one (its source starts "pilots"); else the capture's own
    lines (dac.clock.fit.fit_report, given full_scale_v: the DAC's RMS volts of a full-scale sine, one figure or one
    per channel, when known, so a sent line on a USB frame rate or mains multiple is told from that line alone by its
    level [design 8.3]); when those can't time it (Refused "no_strong_line" or "fit_failed" [design 8.5])
    the `fit` given (the session's, from a stronger part) with its time origin placed against the signal as sent by
    cross-correlation (from meta["playedFrom"], the feed frame at capture frame 0). With none of these the Part has no
    grid: meta["analysis"]["why"] says why, the pilots' own failure first when they were asked for
    (meta["pilots"]["why"]); meta["analysis"]["ownFitRefused"] holds the refusal's code when the own lines failed. A
    capture with meta["signalSpan"] (pilots around the signal) is read only there. The grid holds
    meta["plan"]["periods"] whole periods when the capture has them (else every whole period it holds); GridRecord.fit
    is for the whole capture.

    With up and again and a tone with harmonics, capture.meta["twoRanges"] holds the figures of [design 7.2]'s check:
    the second range (dac.capture.second_range), the difference between ranges per harmonic (range_difference) and the
    analyzer in loopback beside each harmonic from `characterisation` (Characterisation.loopback; None without one).
    Its verdicts (limited by the analyzer, moved) are the two-ranges check's, written in by the analysis."""
    meta = capture.meta
    info: Dict[str, Any] = {"fit": None, "why": []}
    meta["analysis"] = info
    spec = capture.spec
    if getattr(sent, "once", False):
        # a signal read once from end to end is timed by the marks in it, by the procedure that reads it (dac.response)
        meta["analysis"] = {"fit": "marks"}
        return _M.Part(name=name, spec=spec, sent=sent, capture=capture)
    rate, period = _rate_period(sent)
    fs = int(capture.fs)
    lines = _tone_lines(sent)
    span = meta.get("signalSpan")
    pilot_fit = meta.get("pilotFit")
    if isinstance(pilot_fit, dict):          # a capture's meta read back from JSON (a Raw): the fit as to_json wrote it
        pilot_fit = _M.ClockFit.from_json(pilot_fit)
    if (isinstance(pilot_fit, _M.ClockFit) and pilot_fit.source == HEADER_PILOT_ALONE_SOURCE
            and isinstance(sent, _M.PcmSignal)):
        # a PCM record saved before test files carried a closing pilot: one pilot can't bound the DAC's drift over the
        # part [design 8.5], so it is not read, as a new run with such a file is not (app.dacsource)
        pilot_fit = None
        meta["pilots"] = {"why": HEADER_PILOT_ALONE_WORDS}
    pilots = meta.get("pilots")
    pilots_failed = isinstance(pilots, dict) and bool(pilots.get("why")) and not isinstance(pilot_fit, _M.ClockFit)
    if pilots_failed:
        # the pilots were asked for and failed: that comes first, ahead of whatever the signal's own lines say
        info["why"].append(str(pilots["why"]))

    use: Optional[_M.ClockFit] = None
    if pilots_failed and span is None:
        # the record holds the pilots as well as the signal, and nothing found where the signal alone lies: no grid,
        # whatever other fit there is, or the pilots' power would be read as the signal's [design 8.5]
        info["why"].append("Without the pilots there is no span known to hold the signal alone, so the record is not "
                           "read.")
    elif single_clock:
        use, info["fit"] = _FIT.unity(fs, rate), "unity"
    elif isinstance(pilot_fit, _M.ClockFit):
        use, info["fit"] = pilot_fit, "pilots"
    elif fit is not None and (fit.source.startswith("pilots") or fit.source == "unity"):
        use, info["fit"] = fit, "given"
    else:
        own = _own_fit(capture, span, rate, lines, info, full_scale_v)
        if own is not None:
            use, info["fit"] = own, "own"
        elif fit is not None:
            use = _session_fit(capture, sent, fit, info)
            if use is not None:
                info["fit"] = "session"
    part = _M.Part(name=name, spec=spec, sent=sent, capture=capture)
    if use is not None:
        if int(use.fs_capture) != fs or int(use.rate) != rate:
            info["why"].append(f"The clock fit given is for {_W.num(use.fs_capture, 'Hz')} capture and a DAC at "
                               f"{_W.num(use.rate, 'Hz')}, not this capture's.")
            use = None
    if use is not None:
        info["fitSource"] = use.source
        info["clock"] = use.to_json()
        grid = _grid(capture, use, period, rate, span, info, kind=str(spec.fmt))
        if grid is not None:
            part.grid = grid
            try:
                part.split = _CO.split(grid, sent, mains=_mains(meta.get("mainsHz")))
            except (ValueError, Refused) as e:
                info["why"].append(_why(e, "The record could not be split into its coherent part and remainder"))
    if not info["why"]:
        del info["why"]
    # up and again are captures of their own: their own lines first, else this part's clock placed afresh
    fallback = part.grid.fit if info.get("fit") == "own" and part.grid is not None else fit
    if up is not None:
        part.up = analyse_part(name, sent, up, fit=fallback, single_clock=single_clock,
                               characterisation=characterisation, full_scale_v=full_scale_v)
    if again is not None:
        part.again = analyse_part(name, sent, again, fit=fallback, single_clock=single_clock,
                                  characterisation=characterisation, full_scale_v=full_scale_v)
    if up is not None or again is not None:
        two = _two_ranges(part, characterisation)
        if two is not None:
            meta["twoRanges"] = two
    return part


def _mains(hz: Any) -> Tuple[float, ...]:
    """The mains frequencies split marks lines near: the project's (meta["mainsHz"], 50 or 60), else both."""
    if isinstance(hz, (int, float)) and not isinstance(hz, bool) and hz > 0:
        return (float(hz),)
    return tuple(_T.MAINS_HZ)


def _why(e: Exception, what: str) -> str:
    words = getattr(e, "words", None) or str(e)
    return f"{what}: {words}"


def _own_fit(capture: _M.Capture, span, rate: int, lines: Sequence[_M.Line], info: Dict[str, Any],
             full_scale_v: Union[None, float, Mapping[str, float]] = None) -> Optional[_M.ClockFit]:
    if not lines:
        info["why"].append("The signal has no line to time the DAC's clock by.")
        return None
    left, right = np.asarray(capture.left, float), np.asarray(capture.right, float)
    k0 = 0
    if span is not None:
        k0, k1 = int(span[0]), int(span[1])
        left, right = left[k0:k1], right[k0:k1]
    try:
        rep = _FIT.fit_report(left, right, int(capture.fs), rate, lines, full_scale_v=full_scale_v)
    except (Refused, ValueError) as e:
        info["why"].append(_why(e, "Its own lines could not time the DAC's clock"))
        if isinstance(e, Refused):
            info["ownFitRefused"] = e.code
        return None
    info.update({"a0ModuloS": rep.a0_modulo_s, "referenceHz": rep.reference_hz, "timedHz": list(rep.timed_hz),
                 "timedLines": [list(t) for t in rep.timed_lines],
                 "interferenceHz": list(rep.interference_hz), "unresolvedHz": list(rep.unresolved_hz)})
    if rep.note:
        info["note"] = rep.note
    return _shift(rep.clock, -k0) if k0 else rep.clock


def _session_fit(capture: _M.Capture, sent: Any, fit: _M.ClockFit, info: Dict[str, Any]) -> Optional[_M.ClockFit]:
    """A fit from another capture: its ratio and drift kept, its time origin placed by cross-correlation with the
    signal as sent [design 8.5]. A DSD stream is not aligned: its own origin is kept, and the note says so."""
    if isinstance(sent, _M.DsdStream):
        info["note"] = "The session's clock fit is used as it is: a DSD stream is not aligned by cross-correlation."
        return fit
    est = capture.meta.get("playedFrom")
    try:
        placed, how = _placed(np.asarray(capture.left, float), np.asarray(capture.right, float), fit,
                              _pcm_frames(sent), float(est) if est is not None else 0.0)
    except ValueError as e:
        info["why"].append(_why(e, "The signal could not be placed against the signal as sent"))
        return None
    info["alignment"] = how
    info["note"] = ("The ratio and drift are the session's, from another part; the signal is placed against the signal "
                    "as sent by cross-correlation.")
    return dataclasses.replace(placed, source=fit.source)


def _grid(capture: _M.Capture, fit: _M.ClockFit, period: int, rate: int, span, info: Dict[str, Any],
          kind: str) -> Optional[_M.GridRecord]:
    cap, f = capture, fit
    if span is not None:
        k0, k1 = int(span[0]), int(span[1])
        cap = dataclasses.replace(capture, left=np.asarray(capture.left)[k0:k1], right=np.asarray(capture.right)[k0:k1])
        f = _shift(fit, k0)
    want = (capture.meta.get("plan") or {}).get("periods")
    periods = int(want) if want and period > 0 else None
    lead = float(capture.meta.get("leadS") or 0.0)
    try:
        try:
            g = _RS.to_grid(cap, f, period, rate, periods=periods, lead_s=lead, kind=kind)
        except ValueError:
            if periods is None:
                raise
            g = _RS.to_grid(cap, f, period, rate, periods=None, lead_s=lead, kind=kind)
            info.setdefault("notes", []).append(
                f"The capture holds fewer than the {periods} periods asked: {g.periods} were read.")
    except ValueError as e:
        info["why"].append(_why(e, "The capture could not be brought onto the DAC's grid"))
        return None
    return dataclasses.replace(g, fit=fit)


def _tone_of(lfs: Sequence[_M.LineFit]) -> Optional[_M.LineFit]:
    tones = [lf for lf in lfs if lf.line.role == "tone" and lf.line.amp > 0]
    return tones[0] if len(tones) == 1 else None


def _harmonics(part: _M.Part, ch: str) -> Tuple[Optional[_M.LineFit], Dict[int, _M.LineFit]]:
    if part.split is None or part.split.method != "lines":
        return None, {}
    lfs = part.split.lines.get(ch, [])
    tone = _tone_of(lfs)
    if tone is None:
        return None, {}
    return tone, {int(lf.line.order): lf for lf in lfs if lf.line.role == "harmonic" and lf.line.order >= 2}


def _bin_noise_v(part: _M.Part, ch: str, f: float) -> float:
    """The noise in one bin of the record at f, as a peak (the terms of LineFit.amp_v): the remainder's power in a
    band one record bin wide."""
    g = part.grid
    df = g.fs / len(g.left)
    _, rem = _CO.band_parts(part.split, ch, f - df / 2.0, f + df / 2.0, fs=g.fs)
    return math.sqrt(2.0 * max(rem, 0.0))


def _vector(lf: _M.LineFit) -> complex:
    return complex(lf.amp_v * math.cos(lf.phase), lf.amp_v * math.sin(lf.phase))


def _two_ranges(part: _M.Part, ch_figs: Optional[_CP.Characterisation]) -> Optional[Dict[str, Any]]:
    """[design 7.2 items 2 to 6] for a part with a tone and its harmonics, per driven channel: the figures (the second
    range, each harmonic's difference between ranges, its dBc and the analyzer in loopback beside it). No verdict of
    its own: whether a harmonic is limited by the analyzer and whether the DAC moved are the two-ranges check's answers
    (dac.meas.checks), which the analysis writes into the run's record beside these figures
    (app.dacanalyse._two_ranges_answers), so the record and the check never say two things."""
    first = part.capture
    rng = int(first.input_range)
    out: Dict[str, Any] = {"range": rng, "second": _CP.second_range(rng, ch_figs), "channels": {}}
    if part.up is not None:
        out["upRange"] = int(part.up.capture.input_range)
    if part.again is not None:
        out["againRange"] = int(part.again.capture.input_range)
    for ch in _CP.CHANNELS:
        tone, harm = _harmonics(part, ch)
        if tone is None:
            continue
        fund = _vector(tone)
        tone_dbv = 20.0 * math.log10(tone.amp_v / math.sqrt(2.0)) if tone.amp_v > 0 else None
        row: Dict[str, Any] = {"toneDbv": tone_dbv, "harmonics": {}}
        noise = {h: _bin_noise_v(part, ch, lf.line.freq) for h, lf in harm.items()}
        if part.up is not None:
            t_up, h_up = _harmonics(part.up, ch)
            if t_up is not None:
                for h, lf in harm.items():
                    if h not in h_up:
                        continue
                    d = _CP.range_difference(_vector(lf), _vector(h_up[h]), noise[h],
                                             _bin_noise_v(part.up, ch, h_up[h].line.freq), fund, _vector(t_up), h)
                    row["harmonics"].setdefault(str(h), {})["difference"] = d
        if tone_dbv is not None:
            under = _CP.under_range_db(tone_dbv, rng)
            for h, lf in harm.items():
                lb = ch_figs.loopback(rng, under, h, ch, tone.line.freq) if ch_figs is not None else None
                row["harmonics"].setdefault(str(h), {})["loopback"] = lb
                dbc = 20.0 * math.log10(lf.amp_v / tone.amp_v) if lf.amp_v > 0 and tone.amp_v > 0 else None
                row["harmonics"][str(h)]["dbc"] = dbc
        out["channels"][ch] = row
    return out


def _tone_checked(part: _M.Part) -> Optional[Tuple[float, str, List[float]]]:
    """(frequency, channel, the other tones) of the tone a part's record is checked for a break on, as its analysis
    chooses it (app.dacanalyse._strong_tone) [design 7.3, 8.1]: the highest-frequency tone within TONE_WITHIN_DB of the
    strongest, inside the audio band and under dac.pathcheck's continuity share of the rate; on the channel where it
    came back stronger. None for a part with no such tone."""
    from dac import filters as _FL
    from dac import pathcheck as _PC
    rate = int(getattr(part.sent, "rate", part.spec.rate) or part.spec.rate)
    every = [ln for ln in getattr(part.sent, "lines", ()) or ()
             if ln.role == "tone" and float(ln.amp) > 0 and float(ln.freq) > 0]
    lines = [ln for ln in every if _FL.LOWPASS_LO_HZ <= float(ln.freq) <= _PC.CONTINUITY_TOP_SHARE * rate]
    if not lines:
        return None
    top = max(float(ln.amp) for ln in lines)
    came = part.split.lines if part.split is not None else {}

    def came_back(ln: _M.Line) -> float:
        for lf in came.get(ln.channel) or ():
            if lf.line.role == "tone" and abs(float(lf.line.freq) - float(ln.freq)) < 1e-6 * max(float(ln.freq), 1.0):
                v = _PC._finite(lf.amp_v)
                return v if v is not None else -1.0
        return -1.0
    pick = max((ln for ln in lines if 20.0 * math.log10(float(ln.amp) / top) >= -TONE_WITHIN_DB),
               key=lambda ln: (float(ln.freq), came_back(ln), float(ln.amp)))
    others = sorted({float(ln.freq) for ln in every if abs(float(ln.freq) - float(pick.freq)) > 1e-9})
    return float(pick.freq), pick.channel, others


def _broke(part: _M.Part) -> bool:
    """Whether the first record of a part timed by its own lines slipped or holds a glitch [design 7.3]: its block check
    (dac.clock.blocks.block_check) or its pilots' failed. Such a record is timed by the break as much as by the clock, so
    its fit times no other part. The rule the analysis of a saved run follows (app.dacanalyse._block_check and
    _first_unsound), written here because this package imports no more of the app; a test holds the two alike. The part
    is not changed."""
    from dac import pathcheck as _PC
    from dac.clock import blocks as _BL
    pilots = _PC.pilots_check(part)
    if pilots is not None and pilots.get("word") == "failed":
        return True
    tone = _tone_checked(part) if part.grid is not None and _PC.timed_as_sine(part) else None
    if tone is None:
        return False
    f, ch, others = tone
    cap, fit = part.capture, part.grid.fit
    x = np.asarray(cap.left if ch == "L" else cap.right, float)
    span = cap.meta.get("signalSpan")
    if span is not None:
        x, fit = x[int(span[0]):int(span[1])], _shift(fit, int(span[0]))
    own = [float(ln.freq) for ln in getattr(part.sent, "lines", ()) or ()
           if ln.role == "own" and ln.channel == ch and float(ln.amp) > 0]
    info = cap.meta.get("analysis") or {}
    # the part of the blocks' scatter that a fit made from this very record took with it [design errata E16]
    share = _FIT.timing_share(_tone_lines(part.sent), f, ch, info.get("timedHz"), timed_lines=info.get("timedLines"))
    rate, dsd = None, part.spec.fmt == "dsd"
    if dsd:                                      # held to one DoP carrier frame [DoP 1.1 §2; design 7.3]
        from dac.files import dop as _DOP
        rate = _DOP.carrier_rate(int(part.spec.rate))
    try:
        rep = _BL.block_check(x, int(cap.fs), f, fit, since_change_s=_PC._finite(cap.meta.get("sinceChangeS")),
                              others=others, own=own, fitted=2, fit_share=share, rate=rate, band_limited=dsd)
    except (ValueError, Refused, FloatingPointError, np.linalg.LinAlgError):
        return False                             # (not checked: nothing says it broke, as in the analysis)
    got = rep.to_json()
    return got.get("word") == "failed" and any(fl.get("kind") in _BL.HARD_KINDS for fl in got.get("flagged") or ())


# ---------------------------------------------------------------------------------------------------------- runner

MAKING_WORDS = "Making the test signal"     # told while a DSD part's stream is rendered, or read back where it was before


class Runner:
    """Plays parts through an open stream and captures them with the analyzer (see the module's docstring).

    qa: the analyzer (Analyzer). stream: an open dac.sink stream (dac.sink.base.Stream). characterisation: the unit's
    figures of [design 7.6] (dac.capture.Characterisation) or None. progress(k, n, words): told of each step
    (app.engine's convention). should_stop(): asked before each record; True stops the stream and raises Stopped.
    first_on_top: the first capture starts on the highest range [design 7.2 item 1]; False starts on the analyzer's
    range. single_clock: the DAC and the analyzer share one clock (a loopback self-check [design 7.3]): the fit is
    unity. dsd_cache_dir: where dac.dsd.render keeps its streams (None: in memory only). mains_hz: the project's mains
    frequency (50 or 60), written to each capture's meta["mainsHz"] so the split marks lines near that family only
    [design 8.3]; None marks both. gate: a context manager (a lock) that whoever stops the run (the hookup withdrawn)
    holds while it asks for the stop; the runner holds it from its last should_stop() to the stream's start, so a feed
    never starts after the stop was asked for (None: no gate). The gate is the program's own. live(): asked under the
    gate before every play, after the stop; it raises when the device no longer reads back as opened ([design 4.2],
    steps 8 and 9: a mismatch is a refusal), so nothing plays on (None: not asked). full_scale_v: the DAC's RMS volts of
    a full-scale sine, one figure or {"L": V, "R": V} (the device check's L2 raised by L1), for the clock fit
    (_full_scale_for); None: read from the run's own parts. A record that reads past what the
    analyzer's inputs take (its input_over set) stops the stream and raises InputOver; nothing plays while it is set.
    settle_s: the least time from the last disturbance of the input (a signal starting, the range changing) to a
    reading's record (_reading_record; 0, the default: none; the app gives its setting, SETTLE_S by default). clock: the run's clock in seconds, the one its parts are timed on
    (app.dacsource.run_clock), which the wait counts on and each capture is stamped with ("acquiredS"); None: the
    seconds the analyzer has recorded, which never count the time between records, so the wait is never shorter.
    before_play(plan, sent, measured): asked before each capture of a part plays (or plays on) its signal, with the
    DAC's full scale as this run's own parts have shown it so far (measured_full_scale); it raises to refuse the part,
    before anything of it plays (None: not asked)."""

    def __init__(self, qa: Analyzer, stream: Any, *, characterisation: Optional[_CP.Characterisation] = None,
                 progress: Optional[Callable[[int, int, str], None]] = None,
                 should_stop: Optional[Callable[[], bool]] = None, first_on_top: bool = True,
                 single_clock: bool = False, dsd_cache_dir: Any = None, mains_hz: Optional[float] = None,
                 gate: Any = None, live: Optional[Callable[[], None]] = None,
                 full_scale_v: Union[None, float, Mapping[str, float]] = None, settle_s: float = 0.0,
                 clock: Optional[Callable[[], float]] = None,
                 before_play: Optional[Callable[[Plan, Any, Dict[str, float]], None]] = None):
        self.qa = qa
        self.stream = stream
        self.characterisation = characterisation
        self.progress = progress
        self.should_stop = should_stop
        self.first_on_top = bool(first_on_top)
        self.single_clock = bool(single_clock)
        self.dsd_cache_dir = dsd_cache_dir
        self.mains_hz = float(mains_hz) if mains_hz else None
        self.gate = gate
        self.live = live
        # the session's clock fit (session_fit): the parts whose own lines gave a fit since it was last asked for, the
        # latest last, and what it was then
        self._own_timed: List[_M.Part] = []
        self._session_fit: Optional[_M.ClockFit] = None
        # the DAC's RMS volts of a full-scale sine [AES17 3.12.1], one figure or one per channel, as the caller knows it
        # (the device check's L2 raised by L1): the clock fit holds a sent line found on a USB frame rate or mains
        # multiple against it [design 8.3]; where it is not given, the run's own parts give it (_learn_full_scale)
        self.full_scale_v = full_scale_v
        self.settle_s = max(0.0, float(settle_s or 0.0))
        self.clock = clock
        self._recorded_s = 0.0                   # seconds recorded so far: the clock where none is given
        self._disturbed_at: Optional[float] = None   # the clock at the last signal start or range change
        self._look_due: Any = None               # a record that clipped where the limit can't be seen: a look owed
        self._fs_read: Dict[str, Tuple[float, Dict[str, float]]] = {}   # per format: (the level sent, {channel: V})
        # per format and channel: (the level sent, V), from the loudest part each channel has shown so far (the peak a
        # part will put on the inputs is worked out from it before the part plays: before_play)
        self._fs_seen: Dict[str, Dict[str, Tuple[float, float]]] = {}
        self.before_play = before_play
        self._captures = 0
        self._recs: List[Any] = []
        self._sent: Dict[Tuple[str, Optional[float]], Any] = {}
        self._playing: Optional[str] = None     # the key of what the stream plays now (a feed played once: None)
        self._steady: Dict[str, Any] = {}       # per signal playing: the wait's verdict and the peak last read
        self._dsd_seconds: Dict[str, float] = {}
        self._before = 0                         # the stream's frame count read just before the latest record
        self._feed_rate = 0.0                    # frames a second of what plays (the DoP carrier rate for DSD)

    # -- signals
    def sent(self, spec: _M.SignalSpec, *, seconds: Optional[float] = None) -> Any:
        """The signal as sent: a PcmSignal (dac.signals.make) or, for fmt "dsd", a DsdStream rendered with `seconds`
        of signal (dac.dsd.render.render; default what one capture of a 1.4 s reading needs). Cached, of DSD streams the
        latest as far as STREAMS_KEEP_BYTES holds them."""
        if spec.fmt == "dsd":
            secs = float(seconds) if seconds is not None else self._dsd_seconds.get(spec.key(), self._dsd_default())
            key = (spec.key(), secs)
            if key not in self._sent:
                from dac.dsd import render as _R
                self._say(0, 1, MAKING_WORDS)     # (up to minutes at DSD1024)
                self._sent[key] = _R.render(spec, seconds=secs, cache_dir=self.dsd_cache_dir)
                keys = list(self._sent)          # an earlier part's stream is made again if it is asked for again
                for i in streams_past(list(self._sent.values())):
                    del self._sent[keys[i]]
            return self._sent[key]
        key = (spec.key(), None)
        if key not in self._sent:
            from dac import signals as _SG
            self._sent[key] = _SG.make(spec)
        return self._sent[key]

    def _dsd_default(self) -> float:
        return _T.ACQUISITION_S_DEFAULT + DSD_SPARE_S + DSD_WAIT_S

    # -- plumbing
    def _say(self, k: int, n: int, words: str) -> None:
        if self.progress is not None:
            self.progress(k, n, words)

    def _check_stop(self) -> None:
        if self.should_stop is not None and self.should_stop():
            self.stop()
            raise Stopped("The run was stopped.")

    def _start(self, feed: Any) -> None:
        """Start the stream on `feed` unless a stop was asked for: the last check and the start under the gate, after
        every word told, so a stop asked while the progress was being told is never followed by a new play."""
        if self.gate is None:
            self._check_stop()
            self._check_live()
            self._check_inputs()
            self.stream.play(feed, loop=False)
            return
        with self.gate:
            self._check_stop()
            self._check_live()
            self._check_inputs()
            self.stream.play(feed, loop=False)

    def _check_live(self) -> None:
        if self.live is not None:
            self.live()

    def _check_inputs(self) -> None:
        """An input read past what the analyzer's inputs take (its input_over): the stream stopped, InputOver."""
        over = getattr(self.qa, "input_over", None)
        if isinstance(over, dict):
            self.stop()
            raise InputOver(over)

    def _record(self, n: int) -> Any:
        """The analyzer's record of n frames, then _check_inputs: a record past the inputs' limit ends the run. One that
        clipped on a range that can't show the limit owes a look on one that can (limit_look): the next record is it
        where that is on such a range (taken when it would have been, with nothing before it), else the look comes
        first (_look_before); a capture that ends owing one takes it then (_look_owed)."""
        self._look_before()
        self._look_due = None                    # (none owed, or this record, on a range that shows the limit, is it)
        got = self.qa.record(n)
        self._recorded_s += (2 if getattr(got, "repeated", False) else 1) * n / float(self.qa.sample_rate)
        if getattr(got, "over_input", False):
            self._check_inputs()
        if clipped_blind(self.qa, got):
            self._look_due = got
        return got

    @staticmethod
    def _acquiring(**how: Any) -> Any:
        from qa403.acquisitions import acquiring
        return acquiring(**how)

    @staticmethod
    def _replaced(*recs: Any) -> None:
        """Before a capture's record is taken anew, on another range or with other pilots: those before it are not used."""
        from qa403.acquisitions import replaced
        replaced(*recs)

    def _once_more(self, rec: Any) -> bool:
        """Whether a reading's record that lost frames may be taken again, the signal playing on: not once a stop was asked
        for, nor where rec clipped on a range that can't show the stop point (the look comes first, _record)."""
        return not (self.should_stop is not None and self.should_stop()) and not clipped_blind(self.qa, rec)

    def _look(self, rec: Any, back: Optional[int] = None) -> None:
        def held(got: Any) -> Any:
            self._recorded_s += len(getattr(got, "left", ())) / float(self.qa.sample_rate)
            if getattr(got, "over_input", False):
                self._check_inputs()
            return got
        limit_look(self.qa, rec, held, self._disturbed, back)

    def _look_before(self) -> bool:
        """The look owed (_record), taken now where the range set can't show the limit, the range then put back to it
        (the input disturbed: _disturbed); kept owed where it can (the next record is the look). Whether one was
        taken."""
        rec = getattr(self, "_look_due", None)
        if rec is None or shows_limit(self.qa, int(self.qa.input_range)):
            return False
        self._look_due = None
        self._look(rec, back=int(self.qa.input_range))
        return True

    def _look_owed(self) -> None:
        """A capture that ends owing a look (no record of its own came after the clip): the look, now."""
        rec, self._look_due = getattr(self, "_look_due", None), None
        if rec is not None:
            self._look(rec, back=int(self.qa.input_range))

    def _now(self) -> float:
        return float(self.clock()) if self.clock is not None else self._recorded_s

    def _disturbed(self) -> None:
        """The input was disturbed now: a signal started, or the range changed."""
        self._disturbed_at = self._now()

    def _reading_record(self, n: int, wait: bool = True) -> Tuple[Any, Dict[str, Any]]:
        """A reading's record of n frames, every one goes through here: first, unless `wait` is False (a DSD stream,
        played once for a time set before it starts), what is left of settle_s since the last disturbance is spent
        recording and discarding (SETTLE_CHUNK_S at most at a time: _settle_wait); a look after a piece that clipped
        disturbs the input, and the wait starts again from it (SETTLE_LOOKS_MOST times at most). (the record,
        {"limitS", "waitedS" (the time waited here), "sinceS" (from the last disturbance to the record's start),
        "acquiredS" (the clock at the record's first frame, None without a clock: the reading's alone, any look it
        owes taken after it)})."""
        fs = int(self.qa.sample_rate)
        self._look_before()                      # (a look owed: before the wait, which then counts from it)
        t = self._now()
        looks = 0                                # the waits started again after a look (SETTLE_LOOKS_MOST)
        while True:
            if wait and self.settle_s > 0 and self._disturbed_at is not None:
                looks = self._settle_wait(fs, looks)
            self._check_stop()                   # a stop heard while the last piece was recorded starts no reading
            # a look owed (the last piece clipped where the limit can't be seen) is taken before the reading, and the
            # wait then starts again from it, as after any change of range
            if self._look_before() and wait and self.settle_s > 0 and looks < SETTLE_LOOKS_MOST:
                looks += 1
                continue
            break
        start = self._now()
        since: Optional[float] = None

        def begins() -> None:
            """The record begins now: the first, and one taken again for lost frames."""
            nonlocal since
            since = None if self._disturbed_at is None else self._now() - self._disturbed_at
            self._before = self._frames_now()
        begins()
        with self._acquiring(again=self._once_more if wait else False, before=begins):
            rec = self._record(n)
        acquired = float(self.clock()) - n / float(fs) if self.clock is not None else None
        return rec, {"limitS": self.settle_s if wait else 0.0, "waitedS": start - t, "sinceS": since,
                     "acquiredS": acquired}

    def _settle_wait(self, fs: int, looks: int) -> int:
        """What is left of settle_s since the last disturbance, spent recording and discarding (SETTLE_CHUNK_S at most
        at a time); a look in it (a piece that clipped where the limit can't be seen) disturbs the input, and the wait
        starts again from it, at most SETTLE_LOOKS_MOST times in all for the reading (`looks`: how many so far, returned
        with those here)."""
        while True:
            base = self._disturbed_at
            t, recorded = self._now(), self._recorded_s
            before = t - float(base)
            while True:
                # the larger of the clock's time and the seconds recorded while waiting: a clock that stands still
                # costs at most the setting in recorded time
                left = self.settle_s - before - max(self._now() - t, self._recorded_s - recorded)
                if left <= 0:
                    return looks
                self._check_stop()
                with self._acquiring(kept=False):
                    self._record(_chunks(min(left, SETTLE_CHUNK_S) * fs))
                if self._disturbed_at != base and looks < SETTLE_LOOKS_MOST:
                    looks += 1
                    break                        # disturbed by a look: from it again

    def stop(self) -> None:
        """Stop the stream (the device's settings stay as they are until the stream is closed)."""
        self._playing = None
        try:
            self.stream.stop()
        except Exception:
            pass

    def _set_range(self, rng: int, seq: List[int]) -> None:
        if int(self.qa.input_range) != int(rng):
            self.qa.set_input_range(int(rng))
            self._disturbed()
        if not seq or seq[-1] != int(rng):
            seq.append(int(rng))

    def _full_scale_v(self, rng: int) -> float:
        """The volts at the analyzer's input that reach the ADC's full scale on a range: from the unit's calibration
        when the analyzer has one (the larger of its two inputs), else the range's name plus its clip allowance."""
        return range_clip_v(self.qa, rng)

    def _peak_v(self, rec: Any) -> float:
        frac = getattr(rec, "adc_peak_fraction", None)
        if frac is not None:
            return float(frac) * self._full_scale_v(int(rec.input_range))
        return float(max(np.max(np.abs(rec.left), initial=0.0), np.max(np.abs(rec.right), initial=0.0)))

    def _range_for(self, peak_v: float) -> int:
        return _CP.lowest_range(_CP.peak_dbv(peak_v), self.characterisation)

    def _start_range(self, range_dbv: Optional[int]) -> int:
        if range_dbv is not None:
            return int(range_dbv)
        if self._captures == 0 and self.first_on_top:
            return int(_T.RANGES_DBV[-1])
        return int(self.qa.input_range)

    def _played_from(self, rec_block_start: int) -> Optional[float]:
        """The feed frame at the capture's first frame, from the stream's count before the record (the estimate of
        [design 8.5])."""
        return self._before + rec_block_start / float(self.qa.sample_rate) * self._feed_rate

    def _status(self) -> Dict[str, Any]:
        try:
            st = self.stream.status()
        except Exception:
            return {}
        out = {"framesPlayed": int(st.frames_played), "underruns": int(st.underruns), "overloads": int(st.overloads),
               "changes": list(st.changes), "playing": bool(st.playing)}
        # (a device stream's own, where it has them: kept with the reading, never dropped)
        if getattr(st, "faults", 0):
            out["faults"] = int(st.faults)
        if getattr(st, "error", None) is not None:
            out["error"] = str(st.error)
        if getattr(st, "overloads_counted", True) is False:
            out["overloadsCounted"] = False
        return out

    def _frames_now(self) -> int:
        try:
            return int(self.stream.status().frames_played)
        except Exception:
            return 0

    # -- the steady wait [design 7.4]
    def _block_s(self, f: float) -> float:
        return max(STEADY_BLOCK_S, STEADY_MIN_CYCLES / f) if f > 0 else STEADY_BLOCK_S

    def _probe_frames(self, sent: Any) -> int:
        fs = int(self.qa.sample_rate)
        lines = _tone_lines(sent)
        if not lines:
            return _chunks(PROBE_S * fs)
        f = max(ln.freq for ln in lines)
        lo = min(ln.freq for ln in lines)
        blk = max(self._block_s(f), self._block_s(lo) if lo > 0 else 0.0)
        return _chunks((_T.STEADY_BLOCKS + 2) * blk * fs)

    def _steady_verdict(self, rec: Any, sent: Any) -> Tuple[Optional[bool], str, bool]:
        """(verdict, words, seen): whether the tone is steady over the probe (dac.capture.steady), None when it can't
        be judged at all (a signal with no lines, a probe too short for its blocks); `seen` is whether a line stood
        over the noise. A probe with no line over the noise is not steady yet ([design 7.4]: the stream not started, a
        DAC unmuting or still muted), which the probe alone can't tell from a tone too weak to time."""
        lines = _tone_lines(sent)
        if not lines:
            return None, "The signal has no line to judge the wait by.", False
        fs = int(self.qa.sample_rate)
        rate, _ = _rate_period(sent)
        x_l, x_r = np.asarray(rec.left, float), np.asarray(rec.right, float)
        try:
            rep = _FIT.fit_report(x_l, x_r, fs, rate, lines, block_s=STEADY_BLOCK_S,
                                  full_scale_v=self._full_scale_for(sent))
        except Refused as e:
            if e.code in NOT_YET_CODES:
                return False, _why(e, "No line of the signal has arrived yet"), False
            return None, _why(e, "The wait could not be judged"), False
        except ValueError as e:
            return None, _why(e, "The wait could not be judged"), False
        f = rep.reference_hz
        chans = {"L": x_l, "R": x_r}
        driven = [ln for ln in lines if abs(ln.freq - f) < 1e-9]
        ch = max(driven, key=lambda ln: ln.amp).channel if driven else "L"
        others = [ln.freq for ln in lines if ln.channel == ch and abs(ln.freq - f) > 1e-9]
        # a block holds a couple of cycles of every line fitted in it, the lowest included
        blk = max([self._block_s(f)] + [self._block_s(o) for o in others])
        try:
            bp = _FIT.block_phases(chans[ch], fs, f, rep.clock, blk, others=others,
                                   interference=list(rep.interference_hz))
        except ValueError as e:
            return None, _why(e, "The wait could not be judged"), True
        level = np.asarray(bp["level"], float)
        if len(level) < _T.STEADY_BLOCKS:
            return None, "The probe holds too few blocks to judge the wait.", True
        if not np.all(level > 0):
            # the tone arrived part way through the probe: not steady yet
            return False, "The tone arrived part way through the probe.", True
        threshold = _block_threshold(chans[ch], fs, float(bp["level_fit"]) / math.sqrt(2.0), blk, f, rep.clock,
                                     others, list(rep.interference_hz))
        ok = _CP.steady(20.0 * np.log10(level), np.asarray(bp["time_s"], float), threshold)
        return ok, "", True

    def _settle(self, plan: Plan, sent: Any, range_dbv: Optional[int], seq: List[int]) -> Dict[str, Any]:
        """Choose the range and wait until steady. Returns what the meta records of it."""
        key = plan.spec.key()
        known = self._steady.get(key)
        fixed = range_dbv is not None
        top = int(_T.RANGES_DBV[-1])
        rng = self._start_range(range_dbv)
        if known is not None:
            # the stream already plays this signal: the range from the peak it last showed, no wait (a range
            # change waits only for the driver's own settle [design 7.4])
            self._set_range(rng if fixed else self._range_for(known["peakV"]), seq)
            return {"steady": known["steady"], "steadyWords": known.get("words", ""), "probes": 0, "waitedS": 0.0,
                    "peakV": known["peakV"], "toneSeen": known.get("seen")}
        self._set_range(rng, seq)
        n_probe = self._probe_frames(sent)
        fs = int(self.qa.sample_rate)
        probes, waited, steady, words, peak = 0, 0.0, None, "", 0.0
        lead_frames = self._lead_frames(sent)
        changes = 0
        seen = False          # whether any probe held a line over the noise
        while True:
            self._check_stop()
            with self._acquiring(kept=False):           # (the range and the wait come of it, no figure)
                rec = self._record(n_probe)
            probes += 1
            waited += n_probe / fs
            peak = self._peak_v(rec)
            if not fixed and changes <= 2 * len(_T.RANGES_DBV):
                if rec.overloaded and int(self.qa.input_range) != top:
                    self._set_range(top, seq)
                    changes += 1
                    continue
                want = self._range_for(peak)
                if want != int(self.qa.input_range):
                    self._set_range(want, seq)
                    changes += 1
                    continue
            late = False
            if lead_frames:
                # a DSD stream plays once: wait out its lead (its silence pattern and fade-in), then give up after
                # half of DSD_WAIT_S, which leaves the rest of what it was rendered longer for for the captures
                now = self._frames_now()
                if now < lead_frames and waited < DSD_WAIT_S + lead_frames / max(self._feed_rate, 1.0):
                    continue
                late = now >= lead_frames + DSD_WAIT_S / 2.0 * self._feed_rate
            verdict, words, saw = self._steady_verdict(rec, sent)
            if verdict is False or (saw and not seen):
                # the level still moving, or a line only now arrived (a converter that unmutes late): the input was
                # disturbed this late at least. Only inside this loop, so the wait after it is bounded by
                # STEADY_GIVE_UP_S and the setting together
                self._disturbed()
            seen = seen or saw
            if verdict is None:
                steady = None
                break
            if verdict:
                steady, words = True, ""
                break
            if waited >= STEADY_GIVE_UP_S or late:
                if seen:
                    steady = False
                    words = (f"The tone was not steady from block to block after {_W.num(waited, 's')} of waiting "
                             "(7.4): the reading was taken anyway.")
                else:
                    # never over the noise: a DAC that has not started (or stays muted), or a tone too weak to time,
                    # which [design 8.5] times by the pilots; either way the wait could not be judged
                    steady = None
                    words = (f"No line of the signal stood over the noise in {_W.num(waited, 's')} of waiting (7.4): "
                             "the DAC may not be playing, or the tone is too weak to time; the reading was taken "
                             "anyway.")
                break
        self._steady[key] = {"steady": steady, "words": words, "peakV": peak, "seen": seen}
        return {"steady": steady, "steadyWords": words, "probes": probes, "waitedS": waited, "peakV": peak,
                "toneSeen": seen}

    def _samples_a_frame(self, sent: Any) -> int:
        """How many of the signal's samples one frame of the stream carries: 1 for PCM; for DSD as the stream's request
        says, DoP's 16 where it says nothing."""
        if not isinstance(sent, _M.DsdStream):
            return 1
        from dac.files import dop as _DOP
        return int(getattr(getattr(self.stream, "req", None), "samples_per_frame", _DOP.BITS_PER_WORD))

    def _lead_frames(self, sent: Any) -> int:
        """A DSD stream's lead in the stream's frames, 0 for PCM."""
        if isinstance(sent, _M.DsdStream):
            return int(math.ceil(sent.lead / float(self._samples_a_frame(sent))))
        return 0

    # -- capturing
    def capture(self, plan: Plan, range_dbv: Optional[int] = None) -> _M.Capture:
        """Play the plan's signal (unless the stream already plays it), choose the range (or take range_dbv), wait until
        steady and record the reading with its margins (see the module's docstring). With plan.pilots the signal plays
        once between two pilots [design 8.5] and the capture's meta carries the pilots' fit ("pilotFit") and where the
        signal lies ("signalSpan")."""
        if range_dbv is not None and int(range_dbv) not in _T.RANGES_DBV:
            raise ValueError(f"an input range is one of {_T.RANGES_DBV} dBV, not {range_dbv!r}")
        sent = self.sent(plan.spec)
        if self.before_play is not None:
            self.before_play(plan, sent, self.measured_full_scale(str(plan.spec.fmt)))
        self._look_due = None
        try:
            if plan.pilots:
                if isinstance(sent, _M.DsdStream):
                    raise NotBuilt("Pilots around a DSD stream are not built yet: DSD parts are timed by their own "
                                   "lines.")
                cap = self._capture_pilots(plan, sent, range_dbv)
            else:
                cap = self._capture_plain(plan, sent, range_dbv)
        except BaseException:
            self._look_due = None                # the run ends here: no look after it
            raise
        self._look_owed()                        # its last record clipped where the limit can't be seen: the look now
        return cap

    def _play(self, plan: Plan, sent: Any) -> None:
        key = plan.spec.key()
        if self._playing == key:
            return
        from dac.sink.base import signal_feed
        self._check_stop()
        self._say(0, 1, f"Playing {plan.name}")
        self._start(signal_feed(sent))
        self._disturbed()
        self._playing = key
        self._steady.pop(key, None)

    def _capture_plain(self, plan: Plan, sent: Any, range_dbv: Optional[int]) -> _M.Capture:
        fs = int(self.qa.sample_rate)
        rate, _ = _rate_period(sent)
        self._feed_rate = float(rate) / self._samples_a_frame(sent)
        self._play(plan, sent)
        seq: List[int] = []
        wait = self._settle(plan, sent, range_dbv, seq)
        periods, read_s = reading_periods(plan.seconds, sent)
        n = record_frames(plan.seconds, sent, fs)
        rec, settle = None, {}
        for _ in range(RECORD_TRIES):
            self._check_stop()
            self._replaced(rec)
            self._say(0, 1, f"Capturing {plan.name} on the {_W.num(int(self.qa.input_range), 'dBV', signed=True)} range")
            rec, settle = self._reading_record(n, wait=not isinstance(sent, _M.DsdStream))
            if not rec.overloaded or range_dbv is not None:
                break
            up = _CP.range_up(int(self.qa.input_range))
            if up is None:
                break
            self._set_range(up, seq)
            self._steady[plan.spec.key()]["peakV"] = self._full_scale_v(up) / 10 ** (_T.RANGE_SPARE_DB / 20.0)
        self._captures += 1
        self._recs.append(rec)
        played_from = None if isinstance(sent, _M.DsdStream) else self._played_from(int(rec.block_start))
        meta = self._meta(plan, sent, rec, seq, wait, periods, read_s)
        meta["playedFrom"] = played_from
        if settle.get("acquiredS") is not None:
            # the record's first kept frame on the run's clock, as nearly as the driver's return allows: taken there
            # less the record's length, it carries the transfer's tail and the gap after it as a constant, which
            # cancels between parts. A capture framed by pilots has no such stamp and keeps the earlier convention
            meta["acquiredS"] = settle["acquiredS"]
        if not isinstance(sent, _M.DsdStream):
            meta["settle"] = {k: settle[k] for k in ("limitS", "waitedS", "sinceS")}
        if isinstance(sent, _M.DsdStream):
            # a stream played once may run out under a long wait: a record reaching its fade-out is said so
            end = (len(sent.bits) - int(sent.tail)) / float(self._samples_a_frame(sent))
            if meta["status"].get("framesPlayed", 0) > end:
                meta["pastSignalEnd"] = True
                meta["pastSignalEndWords"] = ("The record ran past the end of the DSD stream's signal into its "
                                              "fade-out: the reading is not to be trusted.")
        return _M.Capture(fs=fs, left=np.asarray(rec.left, float), right=np.asarray(rec.right, float),
                          input_range=int(rec.input_range), overloaded=bool(rec.overloaded), spec=plan.spec,
                          digest=sent.digest, meta=meta)

    def _meta(self, plan: Plan, sent: Any, rec: Any, seq: List[int], wait: Dict[str, Any], periods: int,
              read_s: float) -> Dict[str, Any]:
        pj = plan.to_json()
        pj["periods"] = periods
        pj["readingS"] = read_s
        meta = {"plan": pj, **lost_of(rec), "ranges": list(seq), "sinceChangeS": getattr(rec, "since_change_s", None),
                "overload": bool(rec.overloaded), "adcPeakFraction": float(getattr(rec, "adc_peak_fraction", 0.0)),
                "steady": wait.get("steady"), "probes": wait.get("probes", 0), "waitedS": wait.get("waitedS", 0.0),
                "toneSeen": wait.get("toneSeen"), "leadS": 0.0, "status": self._status(),
                "fsCapture": int(self.qa.sample_rate)}
        if self.mains_hz:
            meta["mainsHz"] = self.mains_hz
        if wait.get("steadyWords"):
            meta["steadyWords"] = wait["steadyWords"]
        if rec.overloaded:
            meta["overloadWords"] = ("The record reached the analyzer's full scale on the "
                                     f"{_W.num(int(rec.input_range), 'dBV', signed=True)} range.")
        return meta

    # -- pilots [design 8.5]
    def _pilot(self, spec: _M.SignalSpec, down_db: float = 0.0) -> _M.PcmSignal:
        """The pilot (997 Hz at PILOT_DBFS [design 4.3]), down_db lower when the signal's range calls for it (see
        _capture_pilots)."""
        level = None if not down_db else float(_T.PILOT_DBFS) + float(down_db)
        return self.sent(_M.spec("pilot", int(spec.rate), bits=int(spec.bits), dither=spec.dither, seed=int(spec.seed),
                                 level=level))

    def _pilots_down(self, want: int, pil_v: float) -> int:
        """The whole decibels (a negative number) that take pilots of peak pil_v, over 0 V, to what range `want` holds with its spare:
        by the choice of range's own bound (dac.capture.held_dbv), or by the unit's full scale there where that asks for more."""
        fits = self._full_scale_v(want) / 10 ** (_T.RANGE_SPARE_DB / 20.0)
        return min(-1, math.floor(20.0 * math.log10(fits / pil_v)),
                   math.floor(_CP.held_dbv(want, self.characterisation) - _CP.peak_dbv(pil_v)))

    def _capture_pilots(self, plan: Plan, sent: _M.PcmSignal, range_dbv: Optional[int]) -> _M.Capture:
        """[design 8.5]: pilot, signal, pilot played once and recorded whole. The range is chosen from the signal's own
        peak between the pilots [design 7.2 item 1]; pilots that would overload that range play lower (they only time
        the clock), by at most PILOT_DOWN_MOST_DB, past which the pilots set the range and the meta says so. A record
        that misses a pilot (a DAC that starts late) is taken once more, longer by how late the first pilot began."""
        fs = int(self.qa.sample_rate)
        rate, period = _rate_period(sent)
        self._feed_rate = float(rate)
        n_p = int(round(_T.PILOT_S * rate))
        guard = int(math.ceil(PILOT_GUARD_S * rate))
        periods, read_s = reading_periods(plan.seconds, sent)
        n_sig = 2 * guard + int(math.ceil(read_s * rate * (1.0 + _FIT.OFFSET_SEARCH_PPM * 1e-6))) + 4
        sig_codes = np.asarray(sent.frames(0, n_sig), np.int64)
        fixed = range_dbv is not None
        down_db = 0.0             # the pilots' level under PILOT_DBFS
        set_by_pilots = False
        late_s: Optional[float] = None   # how late the first pilot began, once a record has missed one
        seq: List[int] = []
        self._set_range(self._start_range(range_dbv), seq)
        rec = got = codes = None
        pilot_hz = float(_T.PILOT_HZ)
        for _ in range(RECORD_TRIES + 2):
            pilot = self._pilot(plan.spec, down_db)
            pilot_hz = float(_tone_lines(pilot)[0].freq)
            codes = np.concatenate([_faded(pilot.frames(0, n_p), rate), sig_codes,
                                    _faded(pilot.frames(n_p, n_p), rate)])
            self._replaced(rec)
            rec, got = self._take_pilots(plan, sent, codes, rate, late_s or 0.0, read_s)
            if got is None and not fixed:              # overloaded: one range up
                up = _CP.range_up(int(self.qa.input_range))
                if up is None:
                    break
                self._set_range(up, seq)
                continue
            if got is None:
                break
            got = self._pilot_analysis(rec, codes, rate, n_p, n_sig, guard, pilot_hz)
            if got.get("missing") and late_s is None:
                # [design 8.5, 7.4]: the DAC started (or unmuted) late and a pilot fell outside the record: once
                # more, longer
                late_s = _pilot_onset_s(rec.left, rec.right, fs, pilot_hz)
                if late_s is None:
                    late_s = len(rec.left) / fs
                late_s += PILOT_TAIL_S
                continue
            if fixed:
                break
            sig_v, pil_v = self._span_peaks(rec, got.get("span"))
            want, cur, was = self._range_for(sig_v), int(self.qa.input_range), down_db
            if self._range_for(pil_v) > want and not set_by_pilots:
                # the pilots alone would hold the range up (or sit inside its spare): play them lower (they only time
                # the clock), so the signal is read on the range its own peak needs [design 7.2 item 1]: to the loudest
                # peak the choice of range reads there, or to the spare under full scale by the unit's calibration where
                # that is lower (never louder than they played)
                need = self._pilots_down(want, pil_v)
                if down_db + need >= -PILOT_DOWN_MOST_DB:
                    down_db += need
                else:
                    # as low as they may go: the range is then what the pilots need
                    then = pil_v * 10 ** ((-PILOT_DOWN_MOST_DB - down_db) / 20.0)
                    down_db = -PILOT_DOWN_MOST_DB
                    want = max(want, self._range_for(then))
                    set_by_pilots = want > self._range_for(sig_v)
            if want == cur and down_db == was:
                break
            self._set_range(want, seq)
        if got is None or got.get("rec") is not rec:
            got = self._pilot_analysis(rec, codes, rate, n_p, n_sig, guard, pilot_hz)
        self._captures += 1
        self._recs.append(rec)
        played_once = ("Played once between two pilots: there is no wait for a steady tone, the signal is read clear "
                       "of each pilot's edge.")
        meta = self._meta(plan, sent, rec, seq, {"steady": None, "steadyWords": played_once, "probes": 0, "waitedS": 0.0},
                          periods, read_s)
        meta["playedFrom"] = got["playedFrom"]
        pil = got["pil"]
        pil["levelDbfs"] = float(_T.PILOT_DBFS) + down_db
        if down_db:
            pil["downDb"] = down_db
        if set_by_pilots:
            pil["setRange"] = True
            pil["setRangeWords"] = (f"The pilots set the range: even {_W.num(PILOT_DOWN_MOST_DB, 'dB')} lower they "
                                    "would overload the range the signal alone needs.")
        if late_s is not None:
            pil["lateS"] = late_s
        meta["pilots"] = pil
        if got.get("fit") is not None:
            meta["pilotFit"] = got["fit"]
            meta["signalSpan"] = list(got["span"])
        return _M.Capture(fs=fs, left=np.asarray(rec.left, float), right=np.asarray(rec.right, float),
                          input_range=int(rec.input_range), overloaded=bool(rec.overloaded), spec=plan.spec,
                          digest=sent.digest, meta=meta)

    def _take_pilots(self, plan: Plan, sent: Any, codes: np.ndarray, rate: int, late_s: float, read_s: float) \
            -> Tuple[Any, Optional[Dict[str, Any]]]:
        """Play the feed once and record it whole, plus PILOT_TAIL_S and late_s: (the Recording, {} or None when it
        overloaded)."""
        from dac.sink.base import array_feed
        fs = int(self.qa.sample_rate)
        feed_s = len(codes) / rate
        n = _within(_chunks((feed_s + PILOT_TAIL_S + late_s) * fs * (1.0 + _FIT.OFFSET_SEARCH_PPM * 1e-6)), fs, read_s)
        self._check_stop()
        self._look_before()                      # (a look owed is taken before the feed starts again, not in it)
        self._say(0, 1, f"Capturing {plan.name} between two pilots on the "
                        f"{_W.num(int(self.qa.input_range), 'dBV', signed=True)} range")
        self._start(array_feed(codes, int(sent.spec.bits), loop=False))
        self._disturbed()
        self._playing = None          # a feed played once: the next capture plays it again
        self._before = self._frames_now()
        with self._acquiring(again=False):       # (the feed plays once, in step with it)
            rec = self._record(n)
        # a feed played once has ended inside its record (the record holds it whole, and PILOT_TAIL_S more): nothing is
        # left to look at after it, so no look is owed, and the run's records are those it took before the look was built
        self._look_due = None
        return rec, (None if rec.overloaded else {})

    def _pilot_analysis(self, rec: Any, codes: np.ndarray, rate: int, n_p: int, n_sig: int, guard: int,
                        pilot_hz: float) -> Dict[str, Any]:
        """The pilots' fit of a record (pilots_report, placed against the feed as sent), the span the signal is read in
        (capture frames, clear of each pilot's edge and the resampler's reach), the meta's "pilots" entry, and whether
        a pilot was missing."""
        fs = int(self.qa.sample_rate)
        left, right = np.asarray(rec.left, float), np.asarray(rec.right, float)
        played_from = self._played_from(int(rec.block_start))
        pil: Dict[str, Any] = {"hz": pilot_hz, "frames": n_p, "signalFrames": n_sig, "guardFrames": guard}
        out: Dict[str, Any] = {"rec": rec, "pil": pil, "playedFrom": played_from, "fit": None, "span": None}
        try:
            spans = _pilot_spans(left, right, fs, pilot_hz)
            pil["spans"] = [list(s) for s in spans]
            rep = _FIT.pilots_report(np.column_stack([left, right]), fs, rate, spans, pilot_hz)
            pil["note"] = rep.note
            # the lag is looked for around where the first pilot was seen (the middle of its span is the middle of
            # the pilot, feed frame n_p / 2), not around the stream's count alone: a DAC that starts later than
            # ALIGN_MOST_S puts the match outside the search [design 8.5]. The program's own way.
            seen_from = n_p / 2.0 - 0.5 * (spans[0][0] + spans[0][1]) * rate / fs
            placed, how = _placed(left, right, rep.clock, _array_frames(codes), seen_from, max_s=None)
            pil["alignment"] = how
            # DAC time 0 at the signal's first frame, not the feed's
            a0, a1, a2 = placed.a
            fit = _M.ClockFit(fs, rate, (a0 - n_p / rate, a1, a2), placed.sigma_s, placed.source)
            kt = _RS.kernel_table(fs, _RS.grid_rate(rate, fs, "pcm"))
            k_a = float(fit.capture_frame(guard / rate))
            k_b = float(fit.capture_frame((n_sig - guard) / rate))
            k0 = max(0, int(math.floor(k_a)) - kt.reach - 2)
            k1 = min(len(left), int(math.ceil(k_b)) + kt.reach + 2)
            # the spans are where each pilot is timed, PILOT_TRIM_S inside where its envelope stands; the pilot sounds
            # on to that edge, which lies within half an envelope block of it, and half its fade beyond (the envelope
            # reads half at the fade's middle). The program's own bound.
            sounds = int(math.ceil((PILOT_TRIM_S + 0.5 * PILOT_ENV_BLOCK_S + 0.5 * PILOT_FADE_S) * fs))
            first_ends, second_starts = spans[0][1] + sounds, spans[1][0] - sounds
            if not _pilots_in_short_blocks(left, right, fs, pilot_hz):
                # spans read in the wide envelope blocks place a pilot's inner edge to within a tenth of a second, so
                # the first pilot's end is found where the record stops following it, and the second's start by its own
                # length from where it falls silent. Each from its own pilot: frames may be lost between the two
                end1 = _first_pilot_end(left, right, fs, fit, pilot_hz, spans)
                end2 = _second_pilot_end(left, right, fs, pilot_hz, spans)
                if end1 is None or end2 is None:
                    raise ValueError(f"the end of the {'first' if end1 is None else 'second'} pilot tone was not found "
                                     f"in the recording, so the position of the signal is not known")
                at = [float(fit.capture_frame(v / rate)) for v in (0, n_sig, n_sig + n_p)]
                short_s = ((at[2] - at[0]) - (end2 - end1)) / fs
                if abs(short_s) > PILOT_ENV_BLOCK_S:
                    raise ValueError(
                        f"the recording is {_W.num(abs(short_s), 's')} {'shorter' if short_s > 0 else 'longer'} than it "
                        f"should be between the ends of the two pilot tones. Frames were "
                        f"{'lost' if short_s > 0 else 'played twice'} there, so the position of the signal is not known")
                edge = (0.5 * PILOT_ENV_BLOCK_S + 0.5 * PILOT_FADE_S) * fs
                first_ends = max(first_ends, end1 + edge)
                second_starts = min(second_starts, end2 - (at[2] - at[1]) - edge)
            if k0 < first_ends or k1 > second_starts:
                # the signal is read only between the pilots as they sound [design 8.5]
                raise ValueError("the signal, placed by cross-correlation, does not lie between the pilots as they "
                                 "were seen in the record")
            out["fit"], out["span"] = fit, (k0, k1)
        except (Refused, ValueError) as e:
            pil["why"] = _why(e, "The pilots could not time the DAC's clock")
            out["missing"] = isinstance(e, Refused) and e.code == "pilot_missing"
        return out

    def _span_peaks(self, rec: Any, span: Optional[Tuple[int, int]]) -> Tuple[float, float]:
        """(the signal's peak, the peak outside it: the pilots'), volts in the terms of _peak_v (the analyzer's
        reported peak scaled by the samples' own ratio, so what is above the band counts as it does there)."""
        whole = self._peak_v(rec)
        # each input's volts as on the analyzer (its gain before it put back) before the larger is taken: the ratio is
        # of what the analyzer's peak reads
        e = getattr(self.qa, "ext_db", None) or (0.0, 0.0)
        x = np.maximum(np.abs(np.asarray(rec.left, float)) * 10 ** (float(e[0] or 0.0) / 20.0),
                       np.abs(np.asarray(rec.right, float)) * 10 ** (float(e[1] or 0.0) / 20.0))
        top = float(x.max(initial=0.0))
        if span is None or top <= 0:
            return whole, whole
        k0, k1 = int(span[0]), int(span[1])
        inside = float(x[k0:k1].max(initial=0.0))
        outside = float(max(x[:k0].max(initial=0.0), x[k1:].max(initial=0.0)))
        return whole * inside / top, whole * outside / top

    def _own_figures(self) -> Optional[_CP.Characterisation]:
        """The unit's figures at the device, as the readings are, for the harmonics' record (dac.capture.own_figures)."""
        e = getattr(self.qa, "ext_db", None) or (0.0, 0.0)
        return _CP.own_figures(self.characterisation, {"path": {"extL": float(e[0] or 0.0), "extR": float(e[1] or 0.0)}})

    # -- parts
    @property
    def session_fit(self) -> Optional[_M.ClockFit]:
        """The latest fit from a part's own lines whose first record holds no break (_broke) [design 7.3, 8.4, 8.5]. The
        records are checked here, when the fit is asked for, the latest first: hardly any part needs it, and the check of
        a long record takes the better part of a second, which no run should wait for between its parts."""
        while self._own_timed:
            part = self._own_timed.pop()
            if not _broke(part):
                self._session_fit = part.grid.fit
                self._own_timed.clear()
        return self._session_fit

    def part(self, plan: Plan) -> _M.Part:
        """Capture the plan (and, with ranges "two", one range up and the first range again [design 7.2 items 2, 3, 5]),
        then analyse_part, the full scale it gives the fit (_full_scale_for) kept in the first capture's
        meta["fitFullScaleV"]. A fit from the part's own lines becomes the session's (session_fit), unless a line on
        another clock lay within the record's resolution of a line that timed it (analysis "unresolvedHz"), or its first
        record may have lost frames, slipped or holds a glitch: the rule of the run's analysis too. A PCM part
        whose tone is too weak to time by its own lines (Refused "no_strong_line") is taken again between pilots
        ([design 8.5]'s table), the meta saying so ("retakenWithPilots"); the session's fit is given to analyse_part
        only as the last resort (analysis "fit" is then "session")."""
        if plan.spec.fmt == "dsd":
            # a DSD stream plays once: long enough for the wait and every capture of the part (its lead comes first)
            per = record_frames(plan.seconds, _DsdLength(plan.spec), int(self.qa.sample_rate)) / self.qa.sample_rate
            self._dsd_seconds[plan.spec.key()] = (3 if plan.ranges == "two" else 1) * (per + DSD_SPARE_S) + DSD_WAIT_S
        def captured(which: str = "", range_dbv: Optional[int] = None) -> _M.Capture:
            with self._acquiring(what={"part": plan.name, "which": which}):
                return self.capture(plan) if range_dbv is None else self.capture(plan, range_dbv)
        self._recs = []                          # the records of this part's captures (_capture_plain, _capture_pilots)
        first = captured()
        up = again = None
        if plan.ranges == "two":
            sr = _CP.second_range(int(first.input_range), self.characterisation)
            first.meta["secondRange"] = sr
            if sr["up"] is not None:
                up = captured("up", int(sr["up"]))
                up.meta["secondRange"] = sr
                again = captured("again", int(first.input_range))
        sent = self.sent(plan.spec)
        full_scale = self._full_scale_for(sent)
        if full_scale is not None:
            # the full scale the fit was given, kept with the record, so the record analysed again is timed as here
            first.meta["fitFullScaleV"] = full_scale
        how = dict(up=up, again=again, single_clock=self.single_clock, characterisation=self._own_figures(),
                   full_scale_v=full_scale)
        part = analyse_part(plan.name, sent, first, **how)
        info = first.meta.get("analysis") or {}
        self._learn_full_scale(part, info)
        if info.get("fit") == "own" and part.grid is not None:
            # a line on another clock within the record's resolution of a line that timed the fit could be all that was
            # found there [design 8.3]: the fit times its own part, so marked, but other parts don't inherit it
            if not info.get("unresolvedHz") and not first.meta.get("losses"):
                self._own_timed.append(part)
        elif (info.get("ownFitRefused") == "no_strong_line" and not plan.pilots and not self.single_clock
                and not isinstance(sent, _M.DsdStream) and _tone_lines(sent) and not first.meta.get("losses")):
            # (not where the record may have lost frames: that, and no weak tone, can be why)
            # [design 8.5]: a tone too weak to time is timed by the pilots, as digital zero is; the session's fit from
            # another part stays the last resort (a DSD stream, which is not played between pilots)
            self._replaced(*self._recs)
            again_part = self.part(dataclasses.replace(plan, pilots=True))
            again_part.capture.meta["retakenWithPilots"] = (
                "Its own tone was too weak to time the DAC's clock, so the part was taken again between two pilots "
                "(8.5).")
            return again_part
        if any((c.meta.get("analysis") or {}).get("fit") is None for c in (first, up, again) if c is not None):
            # the last resort: what could not time itself is timed by the session's fit, where there is one
            fit = self.session_fit
            if fit is not None:
                part = analyse_part(plan.name, sent, first, fit=fit, **how)
        return part

    def _full_scale_for(self, sent: Any) -> Union[None, float, Dict[str, float]]:
        """The DAC's full scale the clock fit is given for this signal (dac.clock.fit.fit_report's full_scale_v): for
        PCM the figure the caller gave, each channel it lacks taken from the run's own parts of the same format
        (_learn_full_scale); for DSD those parts alone, the figure given being PCM's. None when nothing is known: a
        sent line on a USB frame rate or mains multiple is then set aside unless another sent line gives its level
        [design 8.3, 8.5]."""
        fmt = str(sent.spec.fmt)
        out = dict(self._fs_read.get(fmt, (0.0, {}))[1])
        given = self.full_scale_v
        if fmt != "dsd" and given is not None:
            if not isinstance(given, Mapping):
                return float(given) if float(given) > 0 else (out or None)
            out.update({str(c): float(v) for c, v in given.items() if v is not None and float(v) > 0})
        return out or None

    def _learn_full_scale(self, part: _M.Part, info: Dict[str, Any]) -> None:
        """The DAC's full scale as a part shows it (dac.pathcheck.full_scale_per_channel: its strongest tone's volts over
        the tone's level as sent), kept per format from the part sent at the highest level so far, the one read nearest
        full scale. Only a part on a clock of its own (its own lines, pilots or one clock), not one placed on the
        session's: a misplaced grid reads its tone low. The program's own rule."""
        if part.grid is None or info.get("fit") in (None, "session"):
            return
        lines = _tone_lines(part.sent)
        if not lines:
            return
        top = max(abs(float(ln.amp)) for ln in lines)
        fmt = str(part.spec.fmt)
        keep = not (fmt in self._fs_read and self._fs_read[fmt][0] > top)
        seen = self._fs_seen.setdefault(fmt, {})
        if not keep and all(c in seen and seen[c][0] > top for c in "LR"):
            return
        from dac import pathcheck as _PC
        try:
            by = _PC.full_scale_per_channel(part)
        except (ValueError, ArithmeticError):
            return                               # a figure the run can do without: the fit then goes on as before
        got = {str(c): float(v) for c, v in by.items() if math.isfinite(v) and v > 0}
        if got and keep:
            self._fs_read[fmt] = (top, got)
        for c, v in got.items():                 # each channel's own, from the loudest part it has shown
            if c not in seen or seen[c][0] <= top:
                seen[c] = (top, v)

    def measured_full_scale(self, fmt: str) -> Dict[str, float]:
        """The DAC's RMS volts of a full-scale sine at its output, per channel, as this run's own parts of format fmt
        have shown it so far (each channel's from the loudest part it has shown; _learn_full_scale): {} before any."""
        return {c: v for c, (_, v) in (self._fs_seen.get(fmt) or {}).items()}

    def parts(self, plans: Sequence[Plan]) -> Dict[str, _M.Part]:
        """Each plan's Part, by name, in order."""
        out: Dict[str, _M.Part] = {}
        for i, p in enumerate(plans):
            self._say(i, len(plans), f"Part {i + 1} of {len(plans)}: {p.name}")
            out[p.name] = self.part(p)
        return out


class _DsdLength:
    """Stands in for a DsdStream when only the length of a reading is wanted (a stream's period is not known before
    it is rendered: the reading is then the seconds asked)."""

    def __init__(self, spec: _M.SignalSpec):
        self.spec, self.rate, self.period = spec, int(spec.rate), 0


# ------------------------------------------------------------------------------------------------------ helpers

def _block_threshold(x: np.ndarray, fs: int, tone_rms_v: float, block_s: float, f: float, fit: _M.ClockFit,
                     others: Sequence[float] = (), avoid_hz: Sequence[float] = ()) -> float:
    """The block threshold of [design 7.3] for a tone: BLOCK_SCATTER_TIMES times the scatter its level and the noise
    round it predict between two blocks (n / (S sqrt T) radians, over 2 pi f), or BLOCK_FLOOR_S if larger. The noise
    density is the one the record's block check reads, round the tone (dac.clock.blocks.noise_density), not the band's:
    noise loud elsewhere in the band would raise the wait's threshold above the record's [design 7.3, 7.4]."""
    from dac.clock import blocks as _BL
    try:
        d = _BL.noise_density(np.asarray(x, float), fs, f, fit, block_s, others=others, avoid_hz=avoid_hz)
    except ValueError:
        return _T.BLOCK_FLOOR_S
    if tone_rms_v <= 0 or not math.isfinite(d):
        return _T.BLOCK_FLOOR_S
    predicted = _BL.predicted_scatter_s(tone_rms_v, d, block_s, f, between=True)
    return max(_T.BLOCK_SCATTER_TIMES * predicted, _T.BLOCK_FLOOR_S)


def _faded(codes: np.ndarray, rate: int) -> np.ndarray:
    """A pilot's codes faded in and out over PILOT_FADE_S (a raised-cosine fade, a textbook taper), so its ends are no
    clicks."""
    c = np.asarray(codes, dtype=np.float64)
    m = min(len(c) // 2, int(round(PILOT_FADE_S * rate)))
    if m > 0:
        w = 0.5 - 0.5 * np.cos(np.pi * (np.arange(m) + 0.5) / m)
        c[:m] *= w[:, None]
        c[-m:] *= w[::-1, None]
    return np.rint(c).astype(np.int64)


def _pilot_envelope(left: np.ndarray, right: np.ndarray, fs: int, hz: float, block_s: float = PILOT_ENV_BLOCK_S
                    ) -> Tuple[Optional[np.ndarray], int]:
    """(the pilot's envelope on the channel where it is largest, the block it is read in): the capture turned down by
    the pilot's frequency and averaged over blocks of block_s (PILOT_ENV_BLOCK_S), the textbook complex demodulation;
    None when the capture is too short."""
    blk = max(16, int(round(block_s * fs)))
    best = None
    for x in (left, right):
        x = np.asarray(x, float)
        nb = len(x) // blk
        if nb < 4:
            break
        k = np.arange(nb * blk)
        z = (x[:nb * blk] - x.mean()) * np.exp(-2j * np.pi * hz * k / fs)
        env = np.abs(z.reshape(nb, blk).mean(axis=1))
        if best is None or env.max() > best.max():
            best = env
    return best, blk


def _pilot_onset_s(left: np.ndarray, right: np.ndarray, fs: int, hz: float) -> Optional[float]:
    """Where the first pilot begins in a capture, seconds (its envelope first over half its largest), or None when no
    pilot stands over the noise (PILOT_ONSET_OVER_DB over the envelope's median)."""
    env, blk = _pilot_envelope(left, right, fs, hz)
    if env is None or not env.max() > 0:
        return None
    if env.max() < np.median(env) * 10 ** (PILOT_ONSET_OVER_DB / 20.0):
        return None
    return float(np.argmax(env > 0.5 * env.max()) * blk / fs)


def _pilot_spans(left: np.ndarray, right: np.ndarray, fs: int, hz: float) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """Where the two pilots lie in a capture, capture frames [start, stop): the pilot's envelope (the capture turned
    down by the pilot's frequency and averaged over blocks of PILOT_ENV_BLOCK_S) above half its largest value, in runs
    at least half a pilot long; the first and the last such run, each trimmed by PILOT_TRIM_S. Fewer than two: read
    again in blocks of PILOT_ENV_WIDE_S (a signal with much power near the pilot's frequency). Refused
    "pilot_missing" when there are still not two."""
    try:
        return _pilot_spans_in(left, right, fs, hz, PILOT_ENV_BLOCK_S)
    except Refused as e:
        if e.code != "pilot_missing":
            raise
        try:
            return _pilot_spans_in(left, right, fs, hz, PILOT_ENV_WIDE_S)
        except Refused:
            raise e


def _pilots_in_short_blocks(left: np.ndarray, right: np.ndarray, fs: int, hz: float) -> bool:
    """Whether the blocks of PILOT_ENV_BLOCK_S find both pilots: _pilot_spans' spans are then that sharp already."""
    try:
        _pilot_spans_in(left, right, fs, hz, PILOT_ENV_BLOCK_S)
        return True
    except Refused:
        return False


def _first_pilot_end(left: np.ndarray, right: np.ndarray, fs: int, fit: _M.ClockFit, hz: float,
                     spans: Tuple[Tuple[int, int], Tuple[int, int]]) -> Optional[float]:
    """The capture frame the first pilot ends at (the middle of its fade), where a signal with much power near its
    frequency follows it: the pilot as it is within its span, carried on along the fit's clock, is taken off the record,
    and its end is where what is left passes half its level for good, in blocks of PILOT_END_BLOCK_S (a dip within the
    pilot is over again). None where it is not found. The program's own way."""
    a, b = spans[0]
    z = min(b + int(round(2.0 * PILOT_ENV_WIDE_S * fs)), spans[1][0])
    th = 2.0 * np.pi * hz * np.asarray(fit.dac_time(np.arange(a, z, dtype=float)), dtype=float)
    M = np.column_stack([np.cos(th), np.sin(th), np.ones(z - a)])
    best = None
    for x in (left, right):
        x = np.asarray(x[a:z], float)
        c = np.linalg.lstsq(M[:b - a], x[:b - a], rcond=None)[0]
        level = float(math.hypot(c[0], c[1])) / math.sqrt(2.0)
        if best is None or level > best[0]:
            best = level, x - M @ c
    level, left_over = best
    blk = max(1, int(round(PILOT_END_BLOCK_S * fs)))
    nb = len(left_over) // blk
    rms = np.sqrt(np.mean(left_over[:nb * blk].reshape(nb, blk) ** 2, axis=1))
    on = np.flatnonzero(rms < 0.5 * level)
    return float(a + (int(on[-1]) + 1) * blk) if len(on) and on[-1] + 1 < nb else None


def _second_pilot_end(left: np.ndarray, right: np.ndarray, fs: int, hz: float,
                      spans: Tuple[Tuple[int, int], Tuple[int, int]]) -> Optional[float]:
    """The capture frame the second pilot falls silent at (the middle of its fade): nothing plays after it, so its
    envelope is read in blocks of PILOT_ENV_BLOCK_S whatever the signal before it was. Where the envelope passes half
    the pilot's own level for good (a dip within the pilot is over again), on a line between the two blocks' middles:
    to within a tenth of a block. None where the pilot sounds to the record's end."""
    env, blk = _pilot_envelope(left, right, fs, hz)
    a, b = spans[1][0] // blk + 1, spans[1][1] // blk
    if env is None or b <= a:
        return None
    half = 0.5 * float(np.median(env[a:b]))
    k = int(np.flatnonzero(env > half)[-1])
    return None if k + 1 >= len(env) else (k + 0.5 + (env[k] - half) / (env[k] - env[k + 1])) * blk


def _pilot_spans_in(left: np.ndarray, right: np.ndarray, fs: int, hz: float, block_s: float
                    ) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    best, blk = _pilot_envelope(left, right, fs, hz, block_s)
    if best is None or not best.max() > 0:
        raise Refused("pilot_missing", "The capture is too short or silent: no pilot was found.")
    on = best > 0.5 * best.max()
    runs, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j < len(on) and on[j]:
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    need = 0.5 * _T.PILOT_S * fs / blk
    runs = [r for r in runs if r[1] - r[0] >= need]
    if len(runs) < 2:
        raise Refused("pilot_missing", "The capture does not hold a pilot before and a pilot after the signal.")
    # a block straddling a pilot's edge counts when over half in it: the longer block's half more keeps the span inside
    trim = int(round((PILOT_TRIM_S + 0.5 * (block_s - PILOT_ENV_BLOCK_S)) * fs))
    spans = []
    for a, b in (runs[0], runs[-1]):
        s0, s1 = a * blk + trim, b * blk - trim
        if s1 - s0 < blk:
            raise Refused("pilot_missing", "A pilot is too short to time once its edges are left out.")
        spans.append((int(s0), int(s1)))
    return spans[0], spans[1]
