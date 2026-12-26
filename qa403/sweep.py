"""Stepped sweeps: the generator steps through a list of frequencies or levels and every step is measured as a steady
tone. Slower than a log sweep (chirp), but each point also gives THD, THD+N and SNR; a device gets time to settle at
every step (output transformers, coupling capacitors, limiters); and a level sweep can stop before the device clips.
The same idea as the APx500's stepped sweeps and QuantAsylum's AMP FR+, THD vs Frequency and THD vs Level tests.

Levels are at the device, as everywhere in this package, and the caller arms the output after the hookup check; a
sweep that would go above the ceiling is refused before anything plays."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from . import protocol as P
from .acquisitions import acquiring, lossy, replaced
from .errors import AboveCeiling, NotArmed
from . import measure as M
from .measure import Spectrum, analyse_tone, analyse_tone_spectrum, average_spectra, spectrum, window

# The analyzer's own output-to-input delay, frames, by sample rate, removed from phase readings so a straight loopback
# reads 0 degrees. 48 kHz: 46.3035 (L) and 46.3037 (R) frames from the log sweeps of 9 Nov 2026
# (captures/2026-11-09_balanced_stereo); the stepped sweep of 10 Nov agrees with it to 0.02 degrees up to 20 kHz, where
# the rounded 46.30 left 0.5 degrees. 96 and 192 kHz: log sweeps through the app on the same balanced loopback, 10 Nov
# 2026 (captures/2026-11-10_app_api_hw), 46.4911 / 46.4915 and 46.8361 / 46.8370 frames, L / R; the same sweep read
# 46.3035 / 46.3037 at 48 kHz. Another rate reads phase None unless the caller passes delay_frames.
LOOPBACK_DELAY_FRAMES = {48000: 46.3036, 96000: 46.4913, 192000: 46.8366}
RANGE_HEADROOM_DB = 3.0          # auto-ranging keeps the expected level this far below the input range
STOP_FALLING_DB = 0.5            # a level sweep's THD+N stop lets a step pass that reads this much under the step before ...
STOP_FALLING_MIN_DB = 0.1        # ... or half the level step, whichever is less (noise falls about a dB a dB: 0.25 dB steps fell under 0.5)
SWEEP_HARMONICS_COUNTED = 10     # a step's THD counts H2 to H10, as the stepped analysis does
# A step proves its block holds its own tone before it is kept (prove_tone): the tone asked for heard clear of the noise,
# the strongest line in the block (the mains' multiples aside) not the tone played before, and its level near what the
# gain so far leads to expect.
PROVE_TOL_DB = 6.0               # the level: within this of the expected one (the device's response is what is measured) ...
PROVE_SLOPE_DB_OCT = 24.0        # ... widened by this much an octave from the point the gain was read at (a fourth-order skirt)
PROVE_HEARD_OCT = 1.0            # a tone must be heard where what is expected, less the tolerance widened by at most this many
                                 # octaves, stands PROVE_CLEAR_DB over the quiet (a first point five octaves from the probe too)
PROVE_CLEAR_DB = 20.0            # a tone is heard this far over the noise beside it; one expected under that can't be proven
PROVE_AGREE_DB = 1.0             # a step whose two takes both held the tone, reading this close, is the device's own response
                                 # (a steep filter, a notch), kept though far from what the gain so far led to expect
PROVE_MAINS_ORDERS = 20          # the mains' multiples (to 1 kHz at 50 Hz) whose hum is never taken for the strongest line
RETAKE_DWELL_S = 0.5             # a step that fails is taken once more, its tone played this much longer first (or the dwell
                                 # again, if that is longer)
REGULATE_LIMIT_MARGIN_DB = 0.1   # a regulated step stops this far under the sweep's stop level, where another input's gain
                                 # would take it there (so the readings' scatter doesn't carry it over)
# A regulated move up takes at most half the room left under that stop level, divided by the output's rise per dB of the
# generator where that was read over 1 (a gate opening, an expander: at this step, or until it has read one, as the step
# before last read it), read again before the next, and never from below past the level the step would have started at
# without a reading there. So a gain that rises over the move no more than twice as fast as read so far still leaves the
# load within its rating. Those moves, at most REGULATE_APPROACH_MAX a take, come on top of the tries; a gain that begins
# to rise between two blocks, rises faster than that or jumps (a knee, a gate) can't be foreseen.
REGULATE_APPROACH_MAX = 10
# The careful approach (a frequency sweep's setting, off by default): readings under a knee say nothing of the gain above
# it, so no rule sized from the readings keeps the rating there. Careful bounds the move itself: no move up toward the stop
# level (a held step's, a step's start above where the step before ended or above its sighting, Hold Off's way up from its
# sighting) is larger than REGULATE_CAREFUL_DB, each read before the next, the moves up to REGULATE_CAREFUL_APPROACH_MAX a
# take. A later step is sighted too: one far from every gain read (more than SIGHT_NEAR_OCT) where the gains read so far
# leave its start less than SIGHT_DB under the stop level, that far under it; and, its output not held, one whose
# generator goes up more than REGULATE_CAREFUL_DB from the step before (a shaped sweep), that far over the step before.
# (The level a sweep is set to before it comes up the same way: app.engine.trim_level's careful.) A gain that jumps within
# one move by more than the room left after it (a gate opening 10 dB at once with 6 dB of room) can still pass the rating,
# as can a step's gain more than SIGHT_DB over any read, or one within SIGHT_NEAR_OCT of a gain read that differs from it
# by more than the room left.
REGULATE_CAREFUL_DB = 1.0
REGULATE_CAREFUL_APPROACH_MAX = 40
REGULATE_RATE_MIN_DB = 0.2       # the gain's rise with level is read from two readings this far apart or more
REGULATE_RATE_SCATTER_DB = 0.05  # ... and from two nearer, its steepness only, once this much of the output's rise is taken
                                 # off as the readings' scatter
SIGHT_DB = 20.0                  # a sweep with a level limit plays a first step whose gain wasn't read near its frequency
SIGHT_OCT = 1.0 / 3.0            # (more than this many octaves away) once this far under its level first, to read the gain there
SIGHT_NEAR_OCT = 0.36            # careful: a later step is sighted where no gain was read this near it (a third of an octave,
                                 # as ISO 266's rounded third-octave centres space them: 31.5 to 40 Hz is 0.345 octave)


def points(start: float, stop: float, n: Optional[int] = None, per_octave: Optional[float] = None,
           step: Optional[float] = None, spacing: str = "log") -> np.ndarray:
    """A sweep's set points, start and stop included. Give n (total points); per_octave (log spacing, frequency); or
    step (linear spacing, for example 2 dB in a level sweep)."""
    if sum(v is not None for v in (n, per_octave, step)) != 1:
        raise ValueError("give exactly one of n, per_octave or step")
    if spacing not in ("log", "linear"):
        raise ValueError("spacing is 'log' or 'linear'")
    if per_octave is not None:
        if spacing != "log" or start <= 0 or stop <= 0:
            raise ValueError("points per octave needs log spacing and positive frequencies")
        n = max(2, int(round(abs(math.log2(stop / start)) * per_octave)) + 1)
    if step is not None:
        if spacing != "linear" or step <= 0:
            raise ValueError("a fixed step needs linear spacing and a positive step")
        k = int(math.floor(abs(stop - start) / step + 1e-9))
        v = start + np.sign(stop - start) * step * np.arange(k + 1)
        return v if math.isclose(v[-1], stop) else np.append(v, stop)
    if n < 2:
        raise ValueError("a sweep needs at least two points")
    if spacing == "log":
        if start <= 0 or stop <= 0:
            raise ValueError("log spacing needs positive start and stop")
        return np.geomspace(start, stop, n)
    return np.linspace(start, stop, n)


def auto_range(expected_dbv: float, headroom_db: float = RANGE_HEADROOM_DB) -> int:
    """The most sensitive input range that keeps `expected_dbv` headroom_db below full scale (+42 dBV at most)."""
    for r in P.INPUT_RANGES_DBV:
        if expected_dbv + headroom_db <= r:
            return r
    return P.INPUT_RANGES_DBV[-1]


@dataclass
class Reading:
    level_dbv: float                 # RMS in the band, fundamental included
    fundamental_dbv: float
    gain_db: float                   # fundamental against the generator level at the device
    phase_deg: Optional[float]       # against the generator, the analyzer's own delay removed; None if not known
    thd_db: float
    thdn_db: float
    snr_db: float
    harmonics_dbc: List[Tuple[int, float]] = field(default_factory=list)
    spread_hz: Optional[float] = None   # the tone spread within the block (a gap, a change of tone part way, drift, wow): why THD, THD+N or SNR may read nothing
    spread_over: bool = False           # THD+N or SNR read nothing: that spread's skirt stood past any notch
    spread_crowded: bool = False        # THD and SNR read nothing: its harmonics, spread h times as far, reach halfway to each other


@dataclass
class Step:
    set_value: float                 # the frequency (Hz) or level (dBV) asked for
    freq_hz: float                   # as played: bin-centred for the block
    level_dbv: float                 # generator level at the device
    input_range: int
    output_range: Optional[int]
    readings: Dict[str, Reading]     # by input, "L" and/or "R"
    overloaded: bool = False
    retried: bool = False            # an overload moved the input up a range and the step was measured again
    tries: int = 1                   # acquisitions the step took once the range was right (settling repeats them)
    settled: Optional[bool] = None   # with settling asked for: whether two readings in a row agreed; else None
    raw: Optional[Tuple[np.ndarray, np.ndarray, int]] = None   # keep_raw: (IN L, IN R, block_start), for re-analysis
    n: int = 0                       # the step's FFT size; the recording holds `averages` blocks of it, end to end
    averages: int = 1
    regulated: Optional[dict] = None  # a regulated sweep: {"tries", "held", "capped", "why", "lost", "lostLast", "ceilingTries"}: how the output was held at the target
    spread_db: Optional[float] = None  # settling: how far apart the tries' fundamentals were, the largest on any input


@dataclass
class SweepResult:
    variable: str                    # "frequency" or "level"
    steps: List[Step]
    stopped: Optional[str] = None    # why it ended early, if it did
    stop_reason: Optional[str] = None   # "cancelled", "overload", "thdn" or "level"
    retaken: List[float] = field(default_factory=list)   # the steps taken twice, the second block held the tone: Hz, or a
                                                          # level sweep's dBV at the device
    missing: List[dict] = field(default_factory=list)    # [{f, dbv, why}]: steps left out, neither block held the tone
    top_dbv: Optional[float] = None  # the highest RMS level any block the sweep played read on a measured input (each block's
                                     # mean taken off), dBV at the device: kept or not (a step's first block, regulating,
                                     # settling, an overload's retry, a retake, a first step's sighting); None if none read
    louder: List[dict] = field(default_factory=list)     # [{f, dbv, input, hz, lineDbv, toneDbv, binHz}]: kept steps whose
                                                          # tone was heard and held under a stronger line, on that input

    def series(self, channel: str, name: str) -> np.ndarray:
        """One reading across the steps, e.g. series("L", "thdn_db"); NaN where a value is missing."""
        out = []
        for s in self.steps:
            r = s.readings.get(channel)
            v = None if r is None else getattr(r, name)
            out.append(np.nan if v is None else float(v))
        return np.array(out)

    @property
    def x(self) -> np.ndarray:
        return np.array([s.freq_hz if self.variable == "frequency" else s.level_dbv for s in self.steps])

    @property
    def unsettled(self) -> List[int]:
        """Indexes of the steps that asked to settle and didn't."""
        return [i for i, s in enumerate(self.steps) if s.settled is False]

    def to_dict(self) -> dict:
        d = asdict(self)
        for st in d["steps"]:
            st.pop("raw", None)
        return d


def phase_against_generator(x: np.ndarray, freq_hz: float, fs: int, block_start: int,
                            delay_frames: Optional[float], phase0: float = 0.0) -> Optional[float]:
    """Phase of the tone in x against the tone the generator played (sin(2 pi f k / fs + phase0) at output frame k of
    the stream; phase0 is 0 for single acquisitions, LiveBlock.tone_phase for live ones), with the analyzer's own delay
    removed. Wrapped to -180..180 degrees."""
    if delay_frames is None:
        return None
    w = window("hann", len(x))
    k = np.arange(len(x))
    rot = np.exp(-2j * np.pi * freq_hz * k / fs)
    meas = np.sum(x * w * rot)
    ref = np.sum(np.sin(2 * np.pi * freq_hz * (block_start + k) / fs + phase0) * w * rot)
    deg = math.degrees(np.angle(meas / ref)) + 360.0 * freq_hz * delay_frames / fs
    return (deg + 180.0) % 360.0 - 180.0


ADAPT_BINS = 32                    # adaptive FFT size: the tone on this bin or higher, so its harmonics stand apart
ADAPT_MAX = 262144


def adaptive_n(freq_hz: float, fs: int, n_min: int) -> int:
    """The FFT size for a step at freq_hz: n_min, doubled until the tone sits on bin ADAPT_BINS or higher."""
    n = int(n_min)
    while n * freq_hz / fs < ADAPT_BINS and n < ADAPT_MAX:
        n *= 2
    return n


def step_spectrum(x: np.ndarray, fs: int, n: int, averages: int = 1, window_name: str = "hann") -> Spectrum:
    """The spectrum a step's reading is made from: its first block of n frames, or `averages` of them end to end, their
    power averaged (tone_reading reads the same)."""
    if averages <= 1 or len(x) < 2 * n:
        return spectrum(x[:n] if n else x, fs, window_name)
    return average_spectra(np.asarray(x[:n * averages], dtype=float).reshape(averages, n), fs, window_name)


def _orders_words(orders: Sequence[int]) -> str:
    """Harmonic orders in words: "H8", "H2 to H10" when they run on, else "H2, H5 and H9"."""
    o = sorted(orders)
    if len(o) == 1:
        return f"H{o[0]}"
    if o == list(range(o[0], o[-1] + 1)):
        return f"H{o[0]} to H{o[-1]}"
    return ", ".join(f"H{h}" for h in o[:-1]) + f" and H{o[-1]}"


def _hz_words(f: float) -> str:
    """A frequency at 3 significant figures, kHz from 1 kHz up: 1.6 kHz, 63.5 Hz."""
    return f"{float(f'{f / 1000:.3g}'):g} kHz" if f >= 1000 else f"{float(f'{f:.3g}'):g} Hz"


def _db1(x: float) -> str:
    """A level to one decimal, never "-0.0"."""
    t = f"{x:.1f}"
    return "0.0" if t == "-0.0" else t


class Proof(NamedTuple):
    """What prove_tone made of a step's block on one input."""
    why: Optional[str]               # why the block doesn't hold the tone asked for, in words; None: it does, or can't be told
    heard: bool                      # the tone stands PROVE_CLEAR_DB over the noise beside it
    kind: Optional[str] = None       # what failed: "line" (another line is the strongest), "none" (no tone where one was
                                     # expected), "unclear" (the tone, not clear of the noise beside it: a gap or a change
                                     # in the block spreads it), "level" (heard, far from what was expected); None: held
    dbv: Optional[float] = None      # the tone's level (its main lobe), dBV
    noise: float = 0.0               # the noise beside the tone, power over its lobe: the next step's floor
    line_hz: Optional[float] = None  # a line stronger than the tone, which was still heard and held (hum at the other mains
                                     # frequency, a supply's whine): where it is, Hz; None: the tone was the strongest
    line_dbv: Optional[float] = None # that line's level (its main lobe), dBV


# the failures two takes that agree can outweigh: the tone was there both times, at a level the gain so far didn't expect
AGREEABLE = ("level", "unclear")


def prove_tone(sp: Spectrum, f: float, expected_dbv: Optional[float] = None, tol_db: float = PROVE_TOL_DB,
               mains_hz: Optional[float] = None, level_test: bool = True, others: Sequence[float] = (), *,
               heard_tol_db: Optional[float] = None, floor: Optional[float] = None,
               before: Optional[float] = None) -> Proof:
    """Does a step's block hold the tone asked for (f, as played), or the tone before, silence, or half a change (a
    device slower than the dwell, a block dropped on the way, a gap in it)? From the spectrum the step is read from: no
    other FFT.

    The tone holds when the strongest line between a few hertz and 0.45 of the rate, hum on the mains' multiples aside
    (mains_hz), lies within one bin of it, and, with expected_dbv given (the level the gain read so far leads to expect),
    when it is heard (PROVE_CLEAR_DB over the noise beside it) and within tol_db of that. level_test False (a level
    sweep, whose gain may jump: a gate opening, a device clipping) keeps only the test that it is heard.

    Whether a tone is expected to be heard is judged against the quiet: the lowest of the noise beside it, the block's
    own noise across the band (a gap or a change of tone in the block spreads the tone around it, raising the first
    but hardly the second) and floor, the noise beside the last step kept; and against what is expected less
    heard_tol_db (tol_db where not given: a sweep widens the level test's tolerance far from where the gain was read,
    but not this). Expected under the quiet, or with nothing to expect, a tone that isn't heard can't be told from a
    quiet device and is taken as it is, unless another line stands clear of the noise beside it and is the strongest
    while it is expected, or is at `before` (the tone played before: a stale block). A tone that is heard holds whatever
    else is stronger (hum at the other mains frequency, a supply's whine): the line is carried (line_hz, line_dbv) for
    the run to name, and the block fails on it only where it is the tone played before. others: the other tones playing
    with it (an IMD pair), any of which may be the strongest line; each is proved by a call of its own."""
    lobe = M._LOBE.get(sp.window, 2)
    bin_hz = sp.bin_hz
    n = len(sp.pwr)
    k = int(round(f / bin_hz))
    if not 1 <= k < n - 1:
        return Proof(None, False)
    med = M._median_factor(sp.averages)
    width = 2 * lobe + 1

    def lobe_power(kk: int) -> float:
        return float(sp.pwr[max(kk - lobe, 1):kk + lobe + 1].sum())

    def beside(kk: int) -> float:
        return width * M._local_noise(sp.pwr, kk, lobe) / med

    clear = 10 ** (PROVE_CLEAR_DB / 10)
    p_tone = lobe_power(k)
    noise = beside(k)
    heard = noise > 0 and p_tone > noise * clear
    got = M.db_power(p_tone) if p_tone > 0 else None
    lo_k = max(1, int(math.ceil(min(10.0, f / 2) / bin_hz)))
    hi_k = min(n - 1, int(0.45 * sp.fs / bin_hz))
    band = width * float(np.median(sp.pwr[lo_k:hi_k + 1])) / med if hi_k >= lo_k else 0.0
    quiet = min([x for x in (noise, band, floor) if x is not None and x > 0], default=0.0)
    htol = tol_db if heard_tol_db is None else heard_tol_db
    expect = expected_dbv is not None and quiet > 0 and 10 ** ((expected_dbv - htol) / 10) > quiet * clear
    search = np.zeros(n, dtype=bool)
    search[lo_k:hi_k + 1] = True
    if mains_hz:
        for h in range(1, PROVE_MAINS_ORDERS + 1):
            km = int(round(h * mains_hz / bin_hz))
            if abs(km - k) > lobe + 1 and all(abs(km - o / bin_hz) > lobe + 1 for o in others):   # the tones' own bins are never set aside
                search[max(km - lobe - 1, 0):km + lobe + 2] = False
    played = [k] + [int(round(o / bin_hz)) for o in others]
    for kk in played:
        if 1 <= kk < n - 1:
            search[max(kk - 1, 1):kk + 2] = True
    idx = np.flatnonzero(search)
    kp = int(idx[np.argmax(sp.pwr[idx])])
    louder = {}
    if min(abs(kp - kk) for kk in played) > 1:
        # another line is the strongest. The block holds the tone before (a stale block, or half a change) where the line
        # is at it; a tone not heard where one was expected, under a line clear of the noise, is a block gone wrong. A
        # tone heard clear of the noise holds whatever else is louder (hum at the other mains frequency, a supply's
        # whine): the line is carried, for the run to name. Not heard and not expected, the line is the device's own (a
        # whistle in a filter's stop band).
        line = beside(kp) > 0 and lobe_power(kp) > beside(kp) * clear
        stale = before is not None and abs(kp - before / bin_hz) <= 1
        if (heard and stale) or (not heard and line and (expect or stale)):
            return Proof(f"the strongest line was at {_hz_words(kp * bin_hz)}, not the {_hz_words(f)} asked for", heard, "line", got, noise)
        if heard:
            louder = {"line_hz": float(kp * bin_hz), "line_dbv": M.db_power(lobe_power(kp))}
    if not heard:
        if not expect:
            return Proof(None, False, None, got, noise)
        if got is None or p_tone <= quiet * clear:            # nothing over the quiet: silence, or the noise
            return Proof(f"no tone at {_hz_words(f)}" + (f" ({_db1(got)} dBV there)" if got is not None else "")
                         + f", where {_db1(expected_dbv)} dBV was expected", False, "none", got, noise)
        return Proof(f"the tone at {_hz_words(f)} read {_db1(got)} dBV but stood only {max(got - M.db_power(noise), 0.0):.1f} dB over "
                     f"the noise beside it, where a steady tone stands {PROVE_CLEAR_DB:g} dB or more (a gap or a change of tone "
                     f"in the block spreads it)", False, "unclear", got, noise)
    if level_test and expected_dbv is not None and abs(got - expected_dbv) > tol_db:
        return Proof(f"the tone read {_db1(got)} dBV, {abs(got - expected_dbv):.1f} dB {'under' if got < expected_dbv else 'over'} "
                     f"the {_db1(expected_dbv)} dBV the gain so far leads to expect", True, "level", got, noise, **louder)
    return Proof(None, True, None, got, noise, **louder)


def proof_why(proofs: Dict[str, Proof]) -> Optional[str]:
    """The first input's reason a step's block doesn't hold its tone ("IN R: ..." where more than one is measured)."""
    for c, p in proofs.items():
        if p.why:
            return (f"IN {c}: " if len(proofs) > 1 else "") + p.why
    return None


def takes_agree(first: Dict[str, Proof], second: Dict[str, Proof]) -> bool:
    """Do two takes of a step whose second failed show the device's own response, not a block gone wrong? On every input
    the second failed, the tone was there both times (each take held it, or failed only on its level or on how clear it
    stood) and read within PROVE_AGREE_DB. A stale block, a dropped one or a change part-way doesn't repeat so; a
    steady device does, however steep its response."""
    for c, p in second.items():
        if p.why is None:
            continue
        q = first.get(c)
        if (q is None or p.kind not in AGREEABLE or q.kind not in AGREEABLE + (None,) or p.dbv is None or q.dbv is None
                or abs(p.dbv - q.dbv) > PROVE_AGREE_DB):
            return False
    return True


def tone_reading(x: np.ndarray, fs: int, f0: float, n: int, averages: int = 1, **kw):
    """analyse_tone on a step's recording: one block of n frames, or `averages` of them end to end, their spectra's
    power averaged (the noise reads steadier; the tone is bin-centred for n, so every block sees it alike)."""
    if averages <= 1 or len(x) < 2 * n:
        return analyse_tone(x[:n] if n else x, fs, f0, **kw)
    win = kw.pop("window_name", "hann")
    sp = step_spectrum(x, fs, n, averages, win)
    return analyse_tone_spectrum(sp, f0, kw.get("lo", 20.0), kw.get("hi", 20000.0), kw.get("weighting", "none"),
                                 kw.get("max_harmonic"), kw.get("harm_hi"), family=kw.get("family", 1))


def _fundamentals(rec, channels: str) -> List[float]:
    """Each measured input's fundamental, dBV: what settling compares from one acquisition to the next."""
    return [analyse_tone(rec.left if c == "L" else rec.right, rec.fs, rec.tone_hz).fundamental_dbv for c in channels]


def _block_top_dbv(rec, channels: str) -> Optional[float]:
    """The RMS level of a recording on its highest measured input, its mean taken off, dBV (volts at the device); None
    for silence."""
    top = 0.0
    for c in channels:
        x = np.asarray(rec.left if c == "L" else rec.right, dtype=float)
        if x.size:
            top = max(top, float(np.sqrt(np.mean((x - x.mean()) ** 2))))
    return 20 * math.log10(top) if top > 0 else None


def _check_plan(qa, levels: Iterable[float]) -> None:
    if qa.ceiling_dbv is None:
        raise NotArmed("arm the output after the hookup check before a sweep")
    top = max(levels)
    if top > qa.ceiling_dbv + 1e-9:
        raise AboveCeiling(f"the sweep goes to {top:+.1f} dBV at the device, above the {qa.ceiling_dbv:+.1f} dBV "
                           f"ceiling; nothing was played")


def _input_over(qa) -> Optional[str]:
    """Why the outputs were stopped, when a block read past what the analyzer's inputs take (QA403.input_over); None
    otherwise."""
    over = getattr(qa, "input_over", None)
    return over["words"] if isinstance(over, dict) else None


class _StopNow(Exception):
    """Stop asked for while a step is being taken: the step is dropped and the sweep ends cancelled (_sweep)."""


def _where_level(qa, dbv: float, chans: str = "LR") -> str:
    """A level the readings give (at the device's output: the recordings are divided by the gain before the inputs) in
    words: "+49.0 dBV at the device's output (+29.0 dBV on the analyzer's inputs)", or "+9.0 dBV on the inputs" with
    nothing before them. With unequal gains before the inputs, by the input it came from (chans one channel): "+31.0 dBV
    at the device's output on L (+11.0 dBV on IN L)", or each input's in chans when none is known yet."""
    ext = tuple(getattr(qa, "ext_db", (0.0, 0.0)))
    if all(abs(e) < 1e-9 for e in ext):
        return f"{dbv:+.1f} dBV on the inputs"
    if abs(ext[0] - ext[1]) < 1e-9:
        return f"{dbv:+.1f} dBV at the device's output ({dbv + ext[0]:+.1f} dBV on the analyzer's inputs)"
    on = ", ".join(f"{dbv + ext[0 if c == 'L' else 1]:+.1f} dBV on IN {c}" for c in chans)
    return f"{dbv:+.1f} dBV at the device's output{' on ' + chans if len(chans) == 1 else ''} ({on})"


def _sweep(qa, variable: str, plan: Sequence[Tuple[float, float, float]], *, n: int, channels: str,
           input_range, gain_guess_db: float, dwell_s: float, lo: float, hi: float, window_name: str,
           weighting: str, delay_frames: Optional[float], stop_thdn_db: Optional[float],
           settle_db: Optional[float] = None, settle_tries: int = 5, keep_raw: bool = False,
           stop_level_dbv: Optional[float] = None, should_stop=None, progress=None, averages: int = 1,
           ns: Optional[Sequence[int]] = None, on_step=None, regulate: Optional[dict] = None,
           settle_floor_dbv: Optional[float] = None, settle_pick: str = "last", prove: Optional[dict] = None,
           stop_level_why: Optional[str] = None, careful: bool = False, hold_offered: bool = False) -> SweepResult:
    """regulate: {"target": dBV at the inputs, "tol": dB, "tries": n}: at each step the generator is moved by what the
    first measured input reads short of the target, until it is within tol or the tries run out, never past the
    ceiling (the analyzer "adjusts its generator output level so as to maintain constant the measured input level on
    one channel": Metzler, AMH p.139); the held input's gain at the last step that heard its tone starts the next. Only
    a reading whose held input holds its tone (prove_tone) moves the generator up: one that doesn't (a dropped block, a
    muting relay, a sense lead off) leaves it where it is, or brings it down where another input heard its tone past
    stop_level_dbv; the step's `regulated` says `lost` either way, and `lostLast` where it was the reading that ended
    the take (its proof then takes it again or leaves it out; one brought down is read again). No move takes
    any input whose tone stands clear past stop_level_dbv at the gain it just read, no step starts past it at the highest
    gain any input has read so far in the sweep (gain_guess_db among them), and a reading past it at the gains it read
    (one whose gain rose past that,
    its held input's tone heard or not) is brought down to it before anything else (`why` "limit"), by the output's fall
    per dB the step has read where it falls less than the generator (a compressor); `ceilingTries` counts the readings
    played at the ceiling, a later one that came back too. A move up, a first step's start above its sighting and a step's
    start above where the step before ended take the generator by half the room left under stop_level_dbv at most (less
    where the output was read rising faster than the generator: an expander, a gate opening; at this step, or until it
    has read one, at the step before), read again before the next, and no move from below passes the level the step would
    have started at without a reading there;
    those moves, up to REGULATE_APPROACH_MAX a take, aren't counted against the tries (`tries` counts every reading).
    careful: with a stop level, no move up toward it (those moves; Hold Off's way up from a first step's sighting, and the
    step itself after it) is larger than REGULATE_CAREFUL_DB, up to REGULATE_CAREFUL_APPROACH_MAX moves a take; a Hold Off
    first step whose moves run out more than that under its level isn't played. A later step is sighted as a first step
    is, and comes up the same way, where no gain was read within SIGHT_NEAR_OCT of it and the gains read so far leave
    less than SIGHT_DB under the stop level (sighted that far under it, SIGHT_DB under its level at most), or, not held,
    where its level is more than REGULATE_CAREFUL_DB over the step before's (sighted that far over it); not held, one
    whose moves run out short of it isn't played, and the sweep ends there.
    hold_offered: the caller has a setting that holds the output at every step (regulate), so a refused first step's
    words may advise it; without it they advise a lower level only.
    A block that overloaded the input on an Auto range is played again on the next range up, except where its reading
    (low, as an overloaded one reads) is past stop_level_dbv already: the step ends there and the sweep stops, saying so.
    prove: {"mains": Hz, "gainHz": where gain_guess_db was measured, or None where it is only a guess}: each step proves
    its block holds its own tone on every measured input (prove_tone), against the gain of the last step whose tone was
    heard (the first: gain_guess_db, where measured) and the noise beside the last step kept. One that doesn't is taken
    once more with a longer dwell (RETAKE_DWELL_S) and kept, listed in `retaken`, if the second take holds its tone or
    both read the tone alike (takes_agree: the device's own response, a steep one); else it is left out of the steps,
    into `missing`.
    stop_level_why names what set stop_level_dbv (the load's rating, a divider, the analyzer's inputs), in the words
    that end a stop past it ("..., set by the 1 W the 8 Ω load is rated for")."""
    if channels not in ("L", "R", "LR"):
        raise ValueError("channels is 'L', 'R' or 'LR'")
    if averages < 1 or (ns is not None and len(ns) != len(plan)):
        raise ValueError("averages is 1 or more, and ns has one FFT size per step")
    if settle_db is not None and (settle_db <= 0 or settle_tries < 2):
        raise ValueError("settling needs a positive tolerance and at least two tries")
    _check_plan(qa, [lvl for _, _, lvl in plan])
    # the stop level in a stop's words, and what set it where the caller says
    limit_reach = (f"{stop_level_dbv:+.1f} dBV this sweep may reach there" + (f", set by {stop_level_why}" if stop_level_why else "")
                   if stop_level_dbv is not None else "")
    delay = LOOPBACK_DELAY_FRAMES.get(qa.sample_rate) if delay_frames is None else delay_frames
    auto = input_range == "auto"
    if not auto:
        qa.set_input_range(int(input_range))
    steps: List[Step] = []
    stopped = reason = None
    expected = None
    expected_ch = channels                           # the input `expected` was read on (none yet: every one measured)
    worst_hist = []                                  # (level, worst THD+N) of the steps so far, for the stop's trend
    worst_before = None
    retaken: List[float] = []
    missing: List[dict] = []
    louder: List[dict] = []
    # per input: (the gain a proof expects, dB; where it was read, Hz): the last step whose tone was heard, at first the
    # gain the sweep was given where it was measured (a probe's), else nothing until a step's tone is heard
    ref: Dict[str, Tuple[float, float]] = ({c: (float(gain_guess_db), float(prove["gainHz"])) for c in channels}
                                           if prove is not None and prove.get("gainHz") else {})
    floor: Dict[str, float] = {}                     # per input: the noise beside the last kept step's tone
    before = float(prove["gainHz"]) if prove is not None and prove.get("gainHz") else None   # the tone played last
    held_gain = float(gain_guess_db)                 # regulate: the held input's gain at the last step kept that heard its tone
    heard_gain: Dict[str, float] = {}                # regulate: per input, its gain at the last step kept that heard its tone
    # regulate: the highest gain any input has read with its tone heard so far in the sweep (at first the gain it was
    # given): a step starts no higher than that allows under the stop level, since a gain that dipped at the step before
    # (a notch, a resonance's far side) may be back at this one
    gain_most = [float(gain_guess_db)]
    rise = [1.0]                                 # regulate: the output's rise per dB of the generator as the sweep last read it
    # the careful approach: the largest move up toward the stop level, and the moves a take may make (else unbounded, by
    # the readings only, and REGULATE_APPROACH_MAX)
    move_most = REGULATE_CAREFUL_DB if careful and stop_level_dbv is not None else math.inf
    moves_max = REGULATE_CAREFUL_APPROACH_MAX if careful and stop_level_dbv is not None else REGULATE_APPROACH_MAX

    def most(*gains):
        for v in gains:
            if v is not None and math.isfinite(v):
                gain_most[0] = max(gain_most[0], float(v))
    gain_hz = float(prove["gainHz"]) if prove is not None and prove.get("gainHz") else None
    # careful: the frequencies a gain has been read at with its tone heard (the probe's, then each step kept), so a later
    # step far from all of them is sighted under its level first, as a first step is
    heard_hz: List[float] = [gain_hz] if gain_hz is not None else []
    # the highest level any block read on a measured input, dBV at the device, the sweep's and this step's: every block
    # played reached the device's load, kept or not
    seen: Dict[str, Optional[float]] = {"all": None, "step": None}

    def count(rec):
        v = _block_top_dbv(rec, channels)
        if v is not None:
            for key in seen:
                seen[key] = v if seen[key] is None else max(seen[key], v)
        return rec

    def again(rec):
        """Is a block that overloaded the input played again on the next range up (Auto)? Not where its reading, low as
        an overloaded one reads, is past the stop level already: what the device put out was more than that, and the
        same level would put it out once more (2.44 V read, then 2.80 V on the range above, into a 2 V rating)."""
        if not (rec.overloaded and auto and qa.input_range < P.INPUT_RANGES_DBV[-1]):
            return False
        top = _block_top_dbv(rec, channels)
        return stop_level_dbv is None or top is None or top <= stop_level_dbv + 1e-9

    def _not_again():
        """What a stop on an overloaded block past the stop level adds where a higher range was there to play it on."""
        return ", and wasn't played again on a higher one" if auto and qa.input_range < P.INPUT_RANGES_DBV[-1] else ""

    def thdn_over(readings, lvl, prior):
        """Whether the THD+N stop ends the sweep at a step that read this at `lvl`, after the steps `prior`: ("unread": it
        can't be watched, "over" or None, (the worst figure, which it is, THD+N at that input, that input's reading) or None).
        THD+N in the run's band and weighting, or THD (H2 to H10, to 0.45 of the sample rate, whatever the band;
        unweighted) where it reads higher: a band or weighting that leaves the harmonics out (a Custom 20 Hz-1.5 kHz
        under a 1 kHz tone) read THD+N -58 dB at 33 % THD, and the sweep played on 10 dB into hard clipping."""
        watched = []
        for r in readings.values():
            if r.thdn_db is None or not math.isfinite(r.thdn_db):
                continue
            thd = r.thd_db if r.thd_db is not None and math.isfinite(r.thd_db) else None
            watched.append((thd, "THD", r.thdn_db, r) if thd is not None and thd > r.thdn_db else (r.thdn_db, "THD+N", r.thdn_db, r))
        if stop_thdn_db is None:
            return None, None
        if variable == "level" and len(watched) < len(readings):
            return "unread", None
        if not watched:
            return None, None
        by = max(watched, key=lambda w: w[0])
        worst = by[0]
        # Above the limit ends the sweep, unless it is on its way down: a sweep that starts in a device's hum and
        # hiss reads high at first and falls as the level rises (10 mW into 8 ohms with 3 mV of hum is 1 %), and
        # used to end at its first step. The first step may be over, and so may any step at least STOP_FALLING_DB
        # under the one before; distortion that is level or rising over the limit is the device's, and stops it.
        # falling: against the step before by half the level step (a tenth of a dB at least), or, once three steps are
        # in, by the trend of the last four (a noisy reading scatters about as much as a small step: 0.25 dB steps in
        # a device's noise ended the sweep at step 9 on one step's scatter)
        half_step = 0.5 * abs(float(lvl) - float(prior[-1].level_dbv)) if prior else STOP_FALLING_DB
        recent = (worst_hist + [(float(lvl), float(worst))])[-4:]
        trend_falling = False
        if len(recent) >= 3 and (recent[-1][0] - recent[0][0]) > 0:
            slope = np.polyfit([a for a, _ in recent], [b for _, b in recent], 1)[0]      # dB of THD+N per dB of level
            trend_falling = slope < -0.4                                                 # noise falls about a dB a dB; distortion rises
        falling = not prior or trend_falling or (worst_before is not None and worst < worst_before - min(STOP_FALLING_DB, max(STOP_FALLING_MIN_DB, half_step)))
        return ("over" if worst > stop_thdn_db and not (variable == "level" and falling) else None), by

    for k, (set_value, freq, lvl) in enumerate(plan):
        seen["step"] = None
        if should_stop is not None and should_stop():
            stopped, reason = f"cancelled before step {k + 1} of {len(plan)}", "cancelled"
            break
        g_ref = None
        way = None                                   # regulate: the level this step would have started at (see below)
        if regulate is not None:
            # the held input's gain as last heard: the last step whose held input heard its tone (the proof's reference
            # where the sweep proves its steps), at first the gain the sweep was given; never a step that heard no tone
            g_ref = ref[channels[0]][0] if channels[0] in ref else held_gain
            if k > 0:
                # start where that step needed: the same output, so the generator less its gain; never higher than the
                # highest gain heard on any measured input so far in the sweep allows under the stop level (a channel not
                # held whose gain is higher, as at a step held short by it, or a gain that dipped at the step before and
                # is back at this one, would otherwise take its first reading past the load's rating)
                lvl = min(regulate["target"] - g_ref, qa.ceiling_dbv)
                if stop_level_dbv is not None:
                    known = [ref[c][0] if c in ref else heard_gain[c] for c in channels if c in ref or c in heard_gain]
                    lid = stop_level_dbv - REGULATE_LIMIT_MARGIN_DB - max(known + [g_ref, gain_most[0]])
                    lvl = min(lvl, lid)
                    if steps and lvl > steps[-1].level_dbv:
                        # up from where the step before ended: by half the room left there at that gain, at most (a step
                        # held short below where its gain was read; an expander, a gate opening on the way). `way`: the
                        # level the gains heard so far allowed, which no move from below passes without a reading at it
                        # (the moves up from a reading lower down, where an expander's gain reads low, went past it and
                        # past the load's rating: 2.61 V into 2 V where starting at it had held 2.0 V)
                        way = lvl
                        lvl = min(lvl, steps[-1].level_dbv + min(max(0.0, lid - steps[-1].level_dbv) / 2, move_most))
        if stop_level_dbv is not None:
            # The level at the inputs this step should reach, from the step before (the first: the gain guess), at the
            # level it will start at (a regulated step's: where the step before was held, not the plan's)
            ahead = lvl + gain_guess_db if expected is None else expected + (lvl - steps[-1].level_dbv)
            if ahead > stop_level_dbv + 1e-9:
                stopped, reason = (f"step {k + 1} would put about {_where_level(qa, ahead, expected_ch)}, above the "
                                   f"{limit_reach}"), "level"
                break
        if progress is not None:
            progress(k, len(plan), set_value)
        nk = int(ns[k]) if ns is not None else n
        sighted = None                               # a first step's level at the inputs as its sighting read it
        # regulate: this step's reading the gain's change with level is read from ({"lvl", "outs": by input, tone heard}),
        # and the output's rise per dB of the generator from it to the next reading at least REGULATE_RATE_MIN_DB away
        # ("up": the steepest input, "dn": the least steep): over 1 where the gain rises with the level, under 1 where it
        # falls (a compressor)
        last: dict = {}

        def rates(lv, now):
            """(up, down) from what this step has read so far, `now` (input: dBV, heard inputs only) at lv taken in: up
            no less than 1, down between 0.05 and 1 (none seen yet at this step: up as the sweep last read it, down 1).
            A reading nearer the one kept than
            REGULATE_RATE_MIN_DB leaves it kept (smaller moves, read apart, are mostly the readings' scatter), but a rise
            over that small move steeper than the scatter could make it (REGULATE_RATE_SCATTER_DB taken off the output's
            rise first) still counts towards `up`: a step that saw 3 dB a dB over 0.1 dB made its next move as though at 1."""
            if now and last.get("outs") and 1e-6 < abs(lv - last["lvl"]) < REGULATE_RATE_MIN_DB:
                d = lv - last["lvl"]
                sgn = 1.0 if d > 0 else -1.0
                s = [1.0 + max(0.0, (now[c] - last["outs"][c] - d) * sgn - REGULATE_RATE_SCATTER_DB) / abs(d)
                     for c in now if c in last["outs"]]
                if s and max(s) > last.get("up", rise[0]):
                    last["up"] = max(s)
                    rise[0] = max(1.0, last["up"])
            if now and (not last.get("outs") or abs(lv - last["lvl"]) >= REGULATE_RATE_MIN_DB):
                s = [(now[c] - last["outs"][c]) / (lv - last["lvl"]) for c in now if c in last.get("outs", {})]
                if s:
                    last["up"], last["dn"] = max(s), min(s)
                    rise[0] = max(1.0, last["up"])
                last["lvl"], last["outs"] = lv, dict(now)
            # until this step has read its own, a move up goes by the rise the sweep last read (a step before's: the rise
            # read at 18 Hz forgotten, the 41 Hz step's first move took 1.26 V to 2.48 V into a 2 V rating)
            return max(1.0, last.get("up", rise[0])), min(1.0, max(0.05, last.get("dn", 1.0)))

        def play(lv, dwell, sighting=False, repeat=True):
            """One block of the step's tone at lv, counted towards the highest level the sweep put out. Where it lost frames
            the same is played once more (repeat) only if the sweep would have gone on from it: not past the stop level, nor,
            for a block at the step's own level, where the THD+N stop ends the sweep there."""
            def goes_on(rec):
                count(rec)                             # (it reached the load, whether it is kept or not)
                top = _block_top_dbv(rec, channels)
                if stop_level_dbv is not None and top is not None and top > stop_level_dbv + 1e-9:
                    return False
                return sighting or stop_thdn_db is None or thdn_over(read(rec, lv)[0], lv, steps)[0] is None
            with acquiring(again=goes_on if repeat else False, counts=False if sighting else None):
                if averages == 1:
                    return count(qa.record(nk, tone_hz=freq, tone_dbv=lv, channels=channels, dwell_s=dwell))
                return count(qa.record(nk * averages, tone_hz=freq, tone_dbv=lv, channels=channels, dwell_s=dwell, centre_n=nk))

        def take(lvl, dwell):
            """One acquisition of the step, the tone dwelling `dwell` first: (recording, level played, retried, regulated,
            tries, settled, spread). Where a stop or anything else ends it early nothing of it is used, so what its records
            lost is none of the sweep's."""
            records = []
            try:
                return take_of(lvl, dwell, records)
            except BaseException:
                replaced(*records)
                raise

        def take_of(lvl, dwell, records):
            """take(), every record it makes put in `records`."""
            if auto:
                want = (regulate["target"] if regulate is not None else sighted if sighted is not None else
                        lvl + gain_guess_db if expected is None else expected + (lvl - steps[-1].level_dbv))
                r = auto_range(want + max(getattr(qa, "ext_db", (0.0, 0.0))))   # at the analyzer, after anything before it
                if r != qa.input_range:
                    qa.set_input_range(r)

            def record(lv, was=None, repeat=settle_db is None or regulate is not None):
                """The next block of the step, in place of `was`. Not made again for lost frames where the readings that have
                to agree follow it at once: one that lost some agrees with none. A regulated step's is, since it sets the
                level; they then follow the second one."""
                replaced(was)
                records.append(play(lv, dwell, repeat=repeat))
                return records[-1]
            rec = record(lvl)
            retried = False
            while again(rec):
                if should_stop is not None and should_stop():
                    raise _StopNow()                   # Stop: no retry of an overloaded block (the step is dropped)
                qa.set_input_range(P.INPUT_RANGES_DBV[P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
                rec = record(lvl, rec)
                retried = True
            reg = None
            if regulate is not None and not rec.overloaded:
                # why: what capped it ("ceiling", "limit": stop_level_dbv at another input's gain); ceilingTries: the
                # readings taken with the generator at the ceiling, whether or not a later one came back; lost: the held
                # input heard no tone on a reading (a block dropped, a relay muted, a sense lead off): the generator was
                # not raised on it, and lostLast: that reading ended the take (one brought down was read again)
                reg = {"tries": 1, "held": False, "capped": False, "why": None, "lost": False, "lostLast": False,
                       "ceilingTries": int(lvl >= qa.ceiling_dbv - 1e-9)}
                limited = False
                approach = 0                           # moves up held to half the room under the stop level (not tries)
                while True:
                    if should_stop is not None and should_stop():
                        break                          # Stop: no further try (the step is kept as it got)
                    # only a reading whose held input holds its tone moves the generator: a block with no tone is a failed
                    # block (the step's proof takes it again), not a shortfall to make up
                    heard = _held_tones(rec, lvl)
                    outs = _fundamentals(rec, channels)
                    err = regulate["target"] - outs[0]
                    up, dn = rates(lvl, {c: o for c, o in zip(channels, outs) if heard[c]})
                    aimed = reg["tries"] - approach
                    top = None
                    if stop_level_dbv is not None:
                        # never past what the gains just read allow: every input whose tone stands clear kept under the
                        # sweep's stop level (the inputs' limit, the load's rating), a channel not held too
                        gains = [o - lvl for c, o in zip(channels, outs) if heard[c]]
                        most(*gains)
                        top = stop_level_dbv - REGULATE_LIMIT_MARGIN_DB - max(gains) if gains else None
                    over = top is not None and lvl > top + 1e-6 and (
                        aimed < regulate["tries"]
                        or (lvl > top + REGULATE_LIMIT_MARGIN_DB and aimed < 2 * regulate["tries"]))
                    if not heard[channels[0]]:
                        reg["lost"] = True             # said, whether the take ends here or brings it down first
                        if not over:
                            reg["lostLast"] = True
                            break
                    if over:
                        # a reading already past that (the step's first, where a gain rose since the step before; one at
                        # the ceiling; one within the tolerance; one whose held input heard no tone, from the inputs
                        # that did: lowering the generator is always safe) is brought down to it before anything else:
                        # past the tries too while it is over the stop level itself; by the output's fall per dB seen at
                        # this step, where it fell less than the generator (a compressor, its gain higher lower down), and,
                        # from past the stop level itself, by REGULATE_RATE_MIN_DB at least, so the next reading shows it
                        cut = (lvl - top) / dn
                        new, limited = lvl - (max(cut, REGULATE_RATE_MIN_DB) if lvl > top + REGULATE_LIMIT_MARGIN_DB else cut), True
                    else:
                        if abs(err) <= regulate["tol"]:
                            reg["held"] = True
                            break
                        if limited and err > 0:
                            reg["capped"], reg["why"] = True, "limit"
                            break
                        if aimed >= regulate["tries"] or (err > 0 and lvl >= qa.ceiling_dbv - 1e-9):
                            # short at the last try: held short by the ceiling, or by the limit where the step started at it
                            at_top = top is not None and lvl >= top - regulate["tol"]
                            reg["capped"] = bool(err > 0 and (lvl >= qa.ceiling_dbv - 1e-9 or at_top))
                            reg["why"] = None if not reg["capped"] else "ceiling" if lvl >= qa.ceiling_dbv - 1e-9 else "limit"
                            break
                        new = min(lvl + err, qa.ceiling_dbv)
                        if top is not None and top < new:
                            new, limited = top, True
                            if new <= lvl + 1e-6 and err > 0:
                                reg["capped"], reg["why"] = True, "limit"
                                break
                        # (careful: REGULATE_CAREFUL_DB at most)
                        half = min((top - lvl) / (2 * up), move_most) if top is not None else 0.0
                        # and from under the level the step would have started at (`way`), to it at most: the gain read
                        # lower down says nothing of the gain there
                        cap = min(lvl + half, way) if way is not None and lvl < way - 1e-6 else lvl + half
                        if top is not None and new > cap + 1e-9:
                            # up by half the room left under the stop level at most (less where the gain was seen to rise
                            # with the level), and read again: the move it would have made, at a gain that rises with
                            # the level, could put the load past its rating
                            if half < REGULATE_LIMIT_MARGIN_DB / 2 or approach >= moves_max:
                                # no room left to move in, or the moves ran out: held short where it is (by the limit
                                # where the target lies past it)
                                reg["capped"] = bool(lvl + err > top)
                                reg["why"] = "limit" if reg["capped"] else None
                                break
                            new, limited, approach = cap, False, approach + 1
                    lvl = new
                    if auto:
                        r = auto_range(regulate["target"] + max(getattr(qa, "ext_db", (0.0, 0.0))))
                        if r != qa.input_range:
                            qa.set_input_range(r)
                    rec = record(lvl, rec)
                    while again(rec):
                        if should_stop is not None and should_stop():
                            raise _StopNow()
                        qa.set_input_range(P.INPUT_RANGES_DBV[P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
                        rec = record(lvl, rec)
                    reg["tries"] += 1
                    reg["ceilingTries"] += int(lvl >= qa.ceiling_dbv - 1e-9)
                    if rec.overloaded:
                        break
            tries, settled, spread = 1, None, None
            if settle_db is not None and not rec.overloaded:
                # Settling, as the APx500 does it: measure again until two readings in a row agree on every measured
                # input's fundamental within settle_db, up to settle_tries acquisitions; keep the last one. Each follows
                # the one before at once, so none is taken again for lost frames: one that lost some is a try that agrees
                # with none, and is kept only where every try did.
                settled = False
                before = None if lossy(rec) else _fundamentals(rec, channels)
                seen = [] if before is None else [before]
                recs = [rec]
                while tries < settle_tries:
                    if should_stop is not None and should_stop():
                        break                          # Stop: no further try (the step is kept as it got, unsettled)
                    rec = record(lvl, repeat=False)
                    tries += 1
                    recs.append(rec)
                    if rec.overloaded:
                        break
                    if lossy(rec):
                        before = None
                        continue
                    now = _fundamentals(rec, channels)
                    seen.append(now)
                    # a reading under the floor isn't held to the tolerance (APx's Floor: at -115 dBV, 0.05 dB on noise never
                    # settles and the step timed out; such a step counts as settled on its noise)
                    if before is not None and all(abs(a - b) <= settle_db or (settle_floor_dbv is not None and max(a, b) < settle_floor_dbv) for a, b in zip(before, now)):
                        settled = True
                        break
                    before = now
                spread = max((max(v[i] for v in seen) - min(v[i] for v in seen)) for i in range(len(seen[0]))) if len(seen) > 1 else None if any(map(lossy, recs)) else 0.0
                if not settled and settle_pick == "median" and len(recs) > 2 and not rec.overloaded:
                    # AMH p.56's safety valve, by the try nearest the middle: the tries' mean fundamentals, the one nearest
                    # their median kept (the last try is no better than any other once it never settled)
                    whole = [r for r in recs if not lossy(r)]
                    if whole:
                        means = [sum(v) / len(v) for v in seen]
                        med = sorted(means)[len(means) // 2]
                        rec = whole[min(range(len(means)), key=lambda i: abs(means[i] - med))]
                elif lossy(rec) and not rec.overloaded:
                    rec = next((r for r in reversed(recs) if not lossy(r)), rec)
                replaced(*[r for r in recs if r is not rec])
            return rec, lvl, retried, reg, tries, settled, spread

        def _held_tones(rec, lvl):
            """Per measured input: does this reading hold its tone (prove_tone: heard, and no other line the strongest)?
            A tone heard under a louder line holds for a step's proof (the line is named), but not here: a reading may
            move the generator up only where its own tone is the strongest line, since a block that still holds part of
            the tone before, or a line of the device's own, reads low at the tone asked for."""
            got = {}
            for c in channels:
                sp = step_spectrum(rec.left if c == "L" else rec.right, rec.fs, nk, averages, window_name)
                p = prove_tone(sp, rec.tone_hz, lvl + ref.get(c, (g_ref,))[0], level_test=False,
                               mains_hz=(prove or {}).get("mains"), floor=floor.get(c))
                got[c] = p.heard and p.why is None and p.line_hz is None
            return got

        def read(rec, lvl):
            """The step's readings per input, and what each input's block proved (prove_tone; none where the sweep proves
            nothing), from one spectrum an input."""
            readings, proofs = {}, {}
            for c in channels:
                x = rec.left if c == "L" else rec.right
                sp = step_spectrum(x, rec.fs, nk, averages, window_name)
                t = analyse_tone_spectrum(sp, rec.tone_hz, lo, hi, weighting, SWEEP_HARMONICS_COUNTED,   # H2-H10, as the analysis counts them
                                          family=len(channels))
                readings[c] = Reading(t.level_dbv, t.fundamental_dbv, t.fundamental_dbv - lvl,
                                      phase_against_generator(x[:nk], rec.tone_hz, rec.fs, rec.block_start, delay),
                                      t.thd_db, t.thdn_db, t.snr_db, t.harmonics_dbc, t.spread_hz, bool(t.spread_over),
                                      bool(t.spread_crowded))
                if prove is None or rec.overloaded:
                    continue
                r = ref.get(c)
                octs = abs(math.log2(rec.tone_hz / r[1])) if r is not None and variable == "frequency" else 0.0
                # the level test's tolerance widens with the octaves from where the gain was read; whether the tone must be
                # heard at all, by one octave's at most (a silent first point five octaves from the probe is still caught)
                proofs[c] = prove_tone(sp, rec.tone_hz, None if r is None else lvl + r[0], PROVE_TOL_DB + PROVE_SLOPE_DB_OCT * octs,
                                       prove.get("mains"), level_test=variable == "frequency",
                                       heard_tol_db=PROVE_TOL_DB + PROVE_SLOPE_DB_OCT * min(octs, PROVE_HEARD_OCT),
                                       floor=floor.get(c), before=before)
            return readings, proofs

        sl = None                                    # a sighting's level: the first block played of the step, not kept
        if stop_level_dbv is not None and expected is None and gain_hz is not None and abs(math.log2(freq / gain_hz)) > SIGHT_OCT:
            sl = lvl - SIGHT_DB
        elif (careful and stop_level_dbv is not None and expected is not None and gain_hz is not None
              and variable == "frequency" and steps):
            # careful, a later step: its first block isn't played straight at a frequency far from every gain read
            # (more than SIGHT_NEAR_OCT; a bass 3 dB over the 1 kHz gain put 2.68 V into a 2 V rating at the step after 1 kHz)
            # where the gains read so far leave it less than SIGHT_DB under the stop level: it is sighted that far under
            # (SIGHT_DB under its level at most); nor (Hold Off) where the generator goes up more than REGULATE_CAREFUL_DB
            # from the step before (a shaped sweep's curve): that far over the step before's level. Either way it comes
            # up from there as a first step does, each block read before the next.
            at_most = lvl
            if all(abs(math.log2(freq / h)) > SIGHT_NEAR_OCT for h in heard_hz):
                at_most = min(at_most, max(lvl - SIGHT_DB, stop_level_dbv - REGULATE_LIMIT_MARGIN_DB - gain_most[0] - SIGHT_DB))
            if regulate is None:
                at_most = min(at_most, steps[-1].level_dbv + move_most)
            if at_most < lvl - 1e-6:
                sl = at_most
        if sl is not None:
            # A first step whose gain wasn't read near its frequency (the probe's is at 1 kHz; a tone control's bass may
            # be 15 dB up at 20 Hz): one block SIGHT_DB under its level first, not kept, reads each input's gain there.
            # The step starts from that gain (held: where it brings the held input to its target), and isn't played
            # where it would pass the limit. (Careful: a later step too, as above.)

            blocks_read = 0                            # blocks of the step's tone read to sight it (the refusal's words)

            def sight(lv, want):
                """One block of the step's tone at lv, not kept, the input range chosen for `want` dBV at the inputs."""
                nonlocal blocks_read
                blocks_read += 1
                if should_stop is not None and should_stop():
                    raise _StopNow()
                if auto:
                    r = auto_range(want + max(getattr(qa, "ext_db", (0.0, 0.0))))
                    if r != qa.input_range:
                        qa.set_input_range(r)
                got = play(lv, dwell_s, sighting=True)
                while again(got):
                    if should_stop is not None and should_stop():
                        raise _StopNow()
                    qa.set_input_range(P.INPUT_RANGES_DBV[P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
                    blocks_read += 1
                    got = play(lv, dwell_s, sighting=True)
                return got
            at = sl                                    # the level of the last block read (Hold Off: it comes up)
            climb = {c: 1.0 for c in channels}        # Hold Off: each input's rise per dB of the generator read so far
            try:
                srec = sight(sl, (regulate["target"] if regulate is not None else lvl + gain_guess_db) - SIGHT_DB if expected is None
                             else (regulate["target"] if regulate is not None else lvl + gain_most[0]) - (lvl - sl))
                gains = {c: o - sl for c, o in zip(channels, _fundamentals(srec, channels))}
                for _ in range(moves_max if regulate is None and not srec.overloaded else 0):
                    # Hold Off: up from the sighting by half the room the last block leaves under the stop level at
                    # most, divided by the rise read between the last two, each block read before the next, as a held
                    # step comes up: a gain that rises with the level (an expander, a gate opening) reads low 20 dB down,
                    # and the step played straight after it put the load past its rating (2.38 V into 2 V). Not kept.
                    outs = {c: at + gains[c] for c in channels}
                    if max(outs[c] + lvl - at for c in channels) > stop_level_dbv + 1e-9:
                        break                          # past the stop level even at 1 dB a dB from here: refused below
                    # (careful: by REGULATE_CAREFUL_DB at most, so the step is never played straight after a block far
                    # under it)
                    nxt = at + min(min((stop_level_dbv - outs[c]) / (2 * climb[c]) for c in channels), move_most)
                    if nxt >= lvl - 1e-9 or nxt - at < REGULATE_LIMIT_MARGIN_DB / 2:
                        # the step's own level is within the move: the step plays there. Or the move is too small to
                        # make: the step is refused below where the rise read takes it past the stop level. (Refused
                        # at once on a rise over 1 read 15 dB under it, an expander fully open before the step's
                        # level, within the rating there, was said to pass it: the rise is read again nearer first.)
                        break
                    srec = sight(nxt, max(outs[c] + climb[c] * (nxt - at) for c in channels))
                    if srec.overloaded:
                        at = nxt
                        break
                    now = {c: o - nxt for c, o in zip(channels, _fundamentals(srec, channels))}
                    climb = {c: max(1.0, (nxt + now[c] - outs[c]) / (nxt - at)) for c in channels}
                    gains, at = now, nxt
            except (_StopNow, NotArmed):
                if _input_over(qa):                # a block read past the inputs' limit: the outputs stopped there
                    stopped, reason = _input_over(qa), "level"
                    break
                if should_stop is None or not should_stop():
                    raise
                stopped, reason = f"cancelled during step {k + 1} of {len(plan)}", "cancelled"
                break
            if srec.overloaded:
                # a clipped reading reads less than the device put out: the gain there isn't known, so nothing louder plays
                stopped, reason = (f"the input overloaded on its +{qa.input_range} dBV range at step {k + 1}, played "
                                   f"{round(lvl - at, 1):g} dB under its level first to read the gain there"), "overload"
                if stop_level_dbv is not None and seen["step"] is not None and seen["step"] > stop_level_dbv + 1e-9:
                    # and what it read, low as it is, was past the stop level already: not played again (again())
                    stopped, reason = (f"a reading of step {k + 1}, played {round(lvl - at, 1):g} dB under its level to "
                                       f"read the gain there, put at least about {_where_level(qa, seen['step'], channels)}, "
                                       f"above the {limit_reach}: it overloaded the input on its +{qa.input_range} dBV "
                                       f"range (an overloaded reading reads low){_not_again()}"), "level"
                break
            if regulate is not None:
                held_here = _held_tones(srec, sl)
                most(*(gains[c] for c in channels if held_here[c]))
            start = lvl
            if regulate is not None and held_here[channels[0]]:
                # held: down to where the gain read there brings the held input to its target, never up past the plan's
                # level (a gate or an expander shut 20 dB down reads a gain too low; the moves that follow go up on
                # readings at the level played, each bounded by the limit). A reading that heard no tone leaves the plan's.
                start = min(regulate["target"] - gains[channels[0]], qa.ceiling_dbv, lvl)
            if regulate is not None:
                # and up from the sighting by half the room it leaves under the stop level at most, the rest of the way
                # in the regulation's moves, each read again first: a gain that rises with the level (an expander, a gate
                # opening) reads low 20 dB down, and the step at the gain it read there would put the load past its
                # rating. The start it would have had (never past the plan's level, which the probe's gain set) is the
                # step's `way`: read at before any move goes past it
                room = stop_level_dbv - REGULATE_LIMIT_MARGIN_DB - max(gains.values()) - sl
                way = start
                start = min(start, sl + min(max(0.0, room) / 2, move_most))
                rates(sl, {c: gains[c] + sl for c in channels if held_here[c]})
            # each input at the step's start, from the last block read and the rise read up to it (Hold Off; held: 1)
            reach = {c: at + gains[c] + climb[c] * (start - at) for c in channels}
            top_c = max(reach, key=lambda c: reach[c])
            ahead = reach[top_c]
            if ahead > stop_level_dbv + 1e-9:
                # The figure is an estimate, not a reading: the gain read under the step's level carried up to it (and,
                # where the output was read rising faster than the generator under the step, by that rise). A device
                # that compresses near its top reads more gain down there than at its level, so the words say where the
                # figure comes from and what the blocks read to get it actually put out; the step stays refused.
                rose = (f" and the output's rise read under it ({climb[top_c]:.3g} dB a dB of the generator)"
                        if climb[top_c] > 1.0 + 1e-6 else "")
                played = ""
                if seen["step"] is not None:
                    played = (f"; the {'block' if blocks_read == 1 else 'blocks'} played to read that gain put about "
                              f"{_where_level(qa, seen['step'], channels)}{'' if blocks_read == 1 else ' at most'}")
                way_round = "" if regulate is not None else (": a lower level, or Hold On, which reads its way up to the step, is the "
                                                              "way round" if hold_offered else ": a lower level is the way round")
                stopped, reason = (f"step {k + 1} would put about {_where_level(qa, ahead, top_c)}, going by the gain read "
                                   f"{round(lvl - at, 1):g} dB under its level{rose}, above the {limit_reach}{played}. "
                                   f"A device that compresses near its top would come in lower{way_round}"), "level"
                if seen["step"] is not None and seen["step"] > stop_level_dbv + 1e-9:
                    # a block read on the way up already passed it (the output rose faster than read before it)
                    stopped = (f"a reading of step {k + 1}, played under its level to read the gain there, put about "
                               f"{_where_level(qa, seen['step'], channels)}, above the {limit_reach}")
                break
            if start - at > move_most + 1e-9:
                # careful, Hold Off: the moves ran out (or grew too small to make) short of the step's own level, and the
                # step would come up more than REGULATE_CAREFUL_DB from the last block read: it isn't played
                stopped, reason = (f"step {k + 1} wasn't played: coming up on it {move_most:g} dB at a time at most, "
                                   f"the last reading, {start - at:.1f} dB under its level, put "
                                   f"{_where_level(qa, max(at + gains[c] for c in channels), channels)}, when the moves "
                                   f"ran out"), "level"
                break
            lvl = start
            sighted = ahead
        lvl0 = lvl
        try:
            rec, lvl, retried, reg, tries, settled, spread = take(lvl0, dwell_s)
            heard_now = reg is not None and not reg["lostLast"]
        except (_StopNow, NotArmed):
            # Stop during the step (the outputs disarmed: a further recording of it is refused): the step is dropped,
            # the steps before it kept, as a Stop between steps keeps them; so too when a block of it read past what the
            # analyzer's inputs take, which disarmed them
            if _input_over(qa):
                stopped, reason = _input_over(qa), "level"
                break
            if should_stop is None or not should_stop():
                raise
            stopped, reason = f"cancelled during step {k + 1} of {len(plan)}", "cancelled"
            break
        readings, proofs = read(rec, lvl)
        why = proof_why(proofs)
        if why is not None:
            # the block didn't hold the tone asked for: one more settle (the tone held longer first) and the step again
            replaced(rec)
            if should_stop is not None and should_stop():
                stopped, reason = f"cancelled before step {k + 1} of {len(plan)}", "cancelled"
                break
            first, first_reg = proofs, reg
            try:
                # (from where the first take started, or where it was brought down to: a reading it found past the
                # stop level is not played again)
                rec, lvl, retried, reg, tries, settled, spread = take(min(lvl0, lvl), dwell_s + max(dwell_s, RETAKE_DWELL_S))
            except (_StopNow, NotArmed):
                if _input_over(qa):
                    stopped, reason = _input_over(qa), "level"
                    break
                if should_stop is None or not should_stop():
                    raise
                stopped, reason = f"cancelled during step {k + 1} of {len(plan)}", "cancelled"
                break
            heard_now = reg is not None and not reg["lostLast"]
            if reg is not None and first_reg is not None:
                # the step's account covers both takes: a first take that heard no tone, or played at the ceiling, is said
                reg["lost"] = reg["lost"] or first_reg["lost"]
                reg["ceilingTries"] += first_reg["ceilingTries"]
            readings, proofs = read(rec, lvl)
            why = proof_why(proofs)
            if why is not None and not takes_agree(first, proofs):
                replaced(rec)
                missing.append({"f": float(rec.tone_hz), "dbv": float(lvl), "why": why,
                                **({"regulated": reg or first_reg} if (reg or first_reg) else {})})
                before = float(rec.tone_hz)
                if stop_level_dbv is not None and seen["step"] is not None and seen["step"] > stop_level_dbv + 1e-9:
                    # left out of the curve, but what it played reached the load
                    stopped, reason = (f"a reading of step {k + 1}, left out of the curve, put about "
                                       f"{_where_level(qa, seen['step'], channels)}, above the "
                                       f"{limit_reach}"), "level"
                    break
                continue                           # left out: not in the curve, nor the ranges and stops that follow it
            retaken.append(float(rec.tone_hz) if variable == "frequency" else float(lvl))
        for c, p in proofs.items():
            if p.heard:
                ref[c] = (readings[c].gain_db, float(rec.tone_hz))
            if p.why is None or p.kind == "level":
                floor[c] = p.noise                 # the tone stood clear of it, or none was heard: the noise as it is
        for c, p in proofs.items():
            if p.line_hz is not None:
                louder.append({"f": float(rec.tone_hz), "dbv": float(lvl), "input": c, "hz": p.line_hz,
                               "lineDbv": float(p.line_dbv), "toneDbv": None if p.dbv is None else float(p.dbv),
                               "binHz": float(rec.fs) / nk})
        before = float(rec.tone_hz)
        if heard_now:
            held_gain = readings[channels[0]].gain_db
        for c in channels:
            if (proofs[c].heard if c in proofs else prove is None):
                heard_gain[c] = readings[c].gain_db    # where the sweep proves nothing, every input's gain as read
                most(readings[c].gain_db)
                if not heard_hz or heard_hz[-1] != float(rec.tone_hz):
                    heard_hz.append(float(rec.tone_hz))
        steps.append(Step(float(set_value), float(rec.tone_hz), float(lvl), rec.input_range, rec.output_range,
                          readings, rec.overloaded, retried, tries, settled,
                          (rec.left.copy(), rec.right.copy(), rec.block_start) if keep_raw else None, nk, averages, reg,
                          None if spread is None else float(spread)))
        if on_step is not None:
            on_step(steps[-1])                     # each step as it is measured, for whoever draws the sweep while it runs
        expected_ch = max(readings, key=lambda c: readings[c].level_dbv)
        expected = readings[expected_ch].level_dbv
        if rec.overloaded:
            stopped, reason = f"the input overloaded on its +{qa.input_range} dBV range at step {len(steps)}", "overload"
            if stop_level_dbv is not None and seen["step"] is not None and seen["step"] > stop_level_dbv + 1e-9:
                # and a reading of it, low as an overloaded one reads, was past the stop level already: not played
                # again (again())
                stopped, reason = (f"step {len(steps)} put at least about {_where_level(qa, seen['step'], channels)}, "
                                   f"above the {limit_reach}: a reading of it overloaded the input on its "
                                   f"+{qa.input_range} dBV range (an overloaded reading reads low){_not_again()}"), "level"
            break
        over, by = thdn_over(readings, lvl, steps[:-1])
        if over == "unread":
            # THD+N read nothing (a dash: a tone too few FFT bins up, or more leakage taken off than is left), so the
            # stop can't watch it: the level goes no higher, rather than on unwatched into clipping
            stopped, reason = (f"THD+N read nothing at step {len(steps)} (a dash in the table: a tone too few FFT bins up "
                               f"reads as one, and a larger FFT reads it), so the {stop_thdn_db:.1f} dB stop limit couldn't "
                               "be watched: the sweep went no higher"), "unread"
            break
        if by is not None:
            worst, what, worst_thdn, worst_r = by
            worst_hist.append((float(lvl), float(worst)))
            if over is not None:
                besides = ""
                if what == "THD":
                    # why THD+N read lower, only as far as the readings show it: harmonics THD counted that read
                    # something and lie past the band's edges (named), and, under a weighting, the harmonics the band
                    # holds adding up to more than all THD+N read (so the weighting read them lower). A clipping 10 kHz
                    # tone's H8 at 80.02 kHz lies past a 20-80k band's top but read nothing; A-weighting is what read
                    # THD+N 16 dB under THD.
                    f0 = float(rec.tone_hz)
                    out = [h for h, d in worst_r.harmonics_dbc if math.isfinite(d) and not lo <= h * f0 <= hi]
                    held = sum(10 ** (d / 10) for h, d in worst_r.harmonics_dbc if math.isfinite(d) and lo <= h * f0 <= hi)
                    why = []
                    if out:
                        why.append(f"it leaves out {_orders_words(out)}, which THD counts")
                    if weighting != "none" and held > 10 ** (worst_thdn / 10):
                        why.append("its weighting reads the harmonics it holds lower" if out else
                                   "its weighting reads the harmonics lower")
                    besides = (f" (THD+N, in the run's band of {_hz_words(lo)} to {_hz_words(hi)}"
                               f"{'' if weighting == 'none' else ' and its weighting'}, read {worst_thdn:.1f} dB"
                               f"{': ' + ', and '.join(why) if why else ''})")
                stopped, reason = (f"{what} reached {worst:.1f} dB ({100 * 10 ** (worst / 20):.2g} %), above the "
                                   f"{stop_thdn_db:.1f} dB stop limit, at step {len(steps)}{besides}"), "thdn"
                break
            worst_before = worst
        if stop_level_dbv is not None and expected > stop_level_dbv + 1e-9:
            stopped, reason = (f"step {len(steps)} put {_where_level(qa, expected, expected_ch)}, above the "
                               f"{limit_reach}"), "level"
            break
        if stop_level_dbv is not None and seen["step"] is not None and seen["step"] > stop_level_dbv + 1e-9:
            # a block the step played and didn't keep (its first, before the output was held; a settling try; a retake)
            # put more out than the kept one: the step is kept as it read, and nothing louder plays
            kept_top = _block_top_dbv(rec, channels)
            which = (f"step {len(steps)} put about" if kept_top is not None and kept_top >= seen["step"] - 1e-9 else
                     f"a reading of step {len(steps)} that wasn't kept put about")
            stopped, reason = (f"{which} {_where_level(qa, seen['step'], channels)}, above the "
                               f"{limit_reach}"), "level"
            break
        if _input_over(qa):
            # the step read past what the analyzer's inputs take, and the outputs were stopped: kept as it read, and the
            # sweep goes no further
            stopped, reason = _input_over(qa), "level"
            break
    return SweepResult(variable, steps, stopped, reason, retaken, missing, seen["all"], louder)


def frequency_sweep(qa, freqs: Sequence[float], level_dbv: float, *, n: int = 32768, channels: str = "L",
                    input_range="auto", gain_guess_db: float = 0.0, dwell_s: float = 0.0, lo: float = 20.0,
                    hi: float = 20000.0, window_name: str = "hann", weighting: str = "none",
                    delay_frames: Optional[float] = None, stop_thdn_db: Optional[float] = None,
                    settle_db: Optional[float] = None, settle_tries: int = 5, keep_raw: bool = False,
                    stop_level_dbv: Optional[float] = None, should_stop=None, progress=None, averages: int = 1,
                    ns: Optional[Sequence[int]] = None, on_step=None, levels: Optional[Sequence[float]] = None,
                    regulate: Optional[dict] = None, settle_floor_dbv: Optional[float] = None, settle_pick: str = "last",
                    prove: Optional[dict] = None, stop_level_why: Optional[str] = None, careful: bool = False,
                    hold_offered: bool = False) -> SweepResult:
    """Step the generator through `freqs` at `level_dbv` (at the device; or at `levels`, one for each frequency, for a
    generator shaped across the band) and measure each step: level, gain and phase
    against the generator, THD, THD+N, SNR and harmonics, per input. input_range "auto" picks each step's range
    from the step before (gain_guess_db for the first) and moves up a range and repeats a step that overloads.
    settle_db measures each step again until two readings in a row agree within it (up to settle_tries).
    stop_level_dbv ends the sweep after a step that put more than that at the device's output (the level the readings
    give: on the inputs, less any gain before them; a device with more gain at some frequencies than where it was set). averages records that many blocks per step and averages their spectra's
    power; ns gives each step its own FFT size (see adaptive_n). on_step is called with each Step as it is measured.
    prove has each step prove its block held its own tone, retaking it once or leaving it out (see _sweep). careful: no
    move up toward stop_level_dbv larger than REGULATE_CAREFUL_DB (see _sweep). hold_offered: the caller offers regulate,
    so a refused first step's words may advise it."""
    if levels is not None and len(levels) != len(freqs):
        raise ValueError("levels has one level per frequency")
    plan = [(f, f, level_dbv if levels is None else float(levels[i])) for i, f in enumerate(freqs)]
    return _sweep(qa, "frequency", plan, n=n, channels=channels, input_range=input_range,
                  gain_guess_db=gain_guess_db, dwell_s=dwell_s, lo=lo, hi=hi, window_name=window_name,
                  weighting=weighting, delay_frames=delay_frames, stop_thdn_db=stop_thdn_db,
                  settle_db=settle_db, settle_tries=settle_tries, settle_floor_dbv=settle_floor_dbv, settle_pick=settle_pick, keep_raw=keep_raw,
                  stop_level_dbv=stop_level_dbv, should_stop=should_stop, progress=progress, averages=averages, ns=ns,
                  on_step=on_step, regulate=regulate, prove=prove, stop_level_why=stop_level_why, careful=careful,
                  hold_offered=hold_offered)


def level_sweep(qa, levels: Sequence[float], freq_hz: float, *, n: int = 32768, channels: str = "L",
                input_range="auto", gain_guess_db: float = 0.0, dwell_s: float = 0.0, lo: float = 20.0,
                hi: float = 20000.0, window_name: str = "hann", weighting: str = "none",
                delay_frames: Optional[float] = None, stop_thdn_db: Optional[float] = None,
                settle_db: Optional[float] = None, settle_tries: int = 5, keep_raw: bool = False,
                stop_level_dbv: Optional[float] = None, should_stop=None, progress=None,
                averages: int = 1, on_step=None, settle_floor_dbv: Optional[float] = None, settle_pick: str = "last",
                prove: Optional[dict] = None, stop_level_why: Optional[str] = None) -> SweepResult:
    """Step the generator through `levels` (dBV at the device) at `freq_hz`. stop_thdn_db ends the sweep at the first
    step whose THD+N (in the band and weighting given) or THD (H2 to H10, to 0.45 of the sample rate, whatever the band;
    unweighted) is above it (for example -20 dB, 10 %), so a device isn't driven on into hard clipping by a band that
    leaves its harmonics out.
    stop_level_dbv ends it before a step expected to put more than that at the device's output (as the readings give it:
    on the inputs, less any gain before them; from the step before, or gain_guess_db for the first), or after one that did. settle_db measures each step again until two readings in a
    row agree within it (up to settle_tries). prove: as frequency_sweep's; a level sweep's gain may jump (a gate, a
    clipping device), so its steps prove the tone's frequency and that it is heard, not its level."""
    plan = [(lvl, freq_hz, lvl) for lvl in levels]
    return _sweep(qa, "level", plan, n=n, channels=channels, input_range=input_range,
                  gain_guess_db=gain_guess_db, dwell_s=dwell_s, lo=lo, hi=hi, window_name=window_name,
                  weighting=weighting, delay_frames=delay_frames, stop_thdn_db=stop_thdn_db,
                  settle_db=settle_db, settle_tries=settle_tries, settle_floor_dbv=settle_floor_dbv, settle_pick=settle_pick, keep_raw=keep_raw,
                  stop_level_dbv=stop_level_dbv, should_stop=should_stop, progress=progress, averages=averages,
                  on_step=on_step, prove=prove, stop_level_why=stop_level_why)
