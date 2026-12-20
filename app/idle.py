"""The inputs that don't play (0.42.0): an input whose channel doesn't play can still be fed, and fed more than the playing
one (a bridged or split output, more gain to it, a preamp before it). Wherever the program raises a level from a quiet
reading, each such input (the "idle" input) is held to the line before the louder level plays, by what it read at the
level played last:

    predicted peak = (rise in drive) x (what the stimulus puts there now) + (everything else there, once)

- "What the stimulus puts there now": for each line of the stimulus (a tone; each tone of a pair or a multitone; each
  line of a burst or a square wave, however weak), its amplitude at that input read from the bins of the line's main
  lobe in a Hann-weighted spectrum of the whole recording, at the frequency actually played: the largest of those bins
  against the lobe's own shape, raised by how far they disagree (a foreign tone near the line leaks into them unevenly,
  so it can add to the figure but not hide the line). The lines' amplitudes are summed as if every peak coincided.
- "Everything else there": the peak of what is left of the recording once the stimulus's lines are taken out of it (each
  line fitted at its frequency, its amplitude and phase from the same Hann-weighted reading, and subtracted sample by
  sample), its mean kept in, counted once and never scaled. The recording is the lines plus that residual, so after
  the rise it is at most the rise times the lines' amplitudes plus the residual's peak; a foreign tone inside a line's
  lobe is counted with the line, scaled.
- No magnitude is ever subtracted from another. A level is held only where it is louder than the one read; a reading that can't be read
  (empty, not finite, the wrong length, or clipped on that input) lets nothing louder play.

The holds only add refusals and stops: with HOLDS off, every run plays as 0.41.0 played it. What they leave to the
driver's own stop is said in docs/api.md ("Since 0.42.0").

The quiet first reading (0.45.0) reads both inputs the same way, before the four pages that play at a generator level
with no probe play that level: the same signal 40 dB lower on the top input range (quiet_look, quiet_figure). With QUIET
off they play as 0.44.0 played them (docs/api.md, "Since 0.45.0")."""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

from qa403 import protocol as P
from qa403 import signals
from qa403.analyzer import INPUT_PEAK_LIMIT_V, OVERLOAD_FRACTION

HOLDS = True             # the holds on the inputs that don't play; False plays as 0.41.0 did (a test's switch)
BAND_BINS = 4            # a line's band: its nearest bin and this many either side (Hann's main lobe and its neighbours)
CORE = 0.2               # the bins of the band a line itself fills: its lobe at this share of its peak or more
SPREAD = 0.5             # how much of the disagreement between those bins is added to the largest (see the module's note)
LINE_FLOOR = 1e-5        # a component of a played waveform down to -100 dB under its strongest counts as a line


def idle_of(chans: str) -> str:
    """The inputs that don't play while `chans` ("L", "R" or "LR") do: '' when both play."""
    return "".join(c for c in "LR" if c not in (chans or "LR"))


def sine_peak(dbv: float) -> float:
    """The peak of a sine of `dbv` (dBV RMS at the device): the stimulus's peak a tone's level stands for."""
    return math.sqrt(2) * 10 ** (float(dbv) / 20)


def _valid(x, n: Optional[int]) -> Optional[np.ndarray]:
    """A recording that can be read: finite, not empty, and `n` frames where a length was asked for."""
    if x is None:
        return None
    x = np.asarray(x, dtype=float)
    if x.ndim != 1 or not x.size or (n is not None and x.size != int(n)) or not bool(np.all(np.isfinite(x))):
        return None
    return x


def _clipped(qa, rec, c: str, x_in: np.ndarray) -> bool:
    """Did input `c` itself reach full scale in `rec` (x_in: its volts at the analyzer's input)? From the calibration where
    the driver gives one, else the block's own overload flag (either input)."""
    try:
        adc = qa.calibration.adc_db[rec.input_range][0 if c == "L" else 1]
        full = OVERLOAD_FRACTION * 10 ** (adc / 20) * 10 ** ((rec.input_range - 6) / 20)
        return float(np.max(np.abs(x_in))) >= full * (1 - 1e-9)
    except Exception:                                    # (no calibration to read it by)
        return bool(getattr(rec, "overloaded", False))


_KERNELS: Dict[Tuple[int, float], np.ndarray] = {}


def _kernel(m: int, delta: float) -> np.ndarray:
    """|Hann-weighted spectrum| over a line's band, for a unit sine `delta` bins off its nearest bin, on m frames."""
    key = (int(m), round(float(delta), 3))
    if key not in _KERNELS:
        k_ref = m // 4
        t = np.arange(m)
        x = np.sin(2 * np.pi * (k_ref + key[1]) * t / m)
        X = np.abs(np.fft.rfft(np.hanning(m) * x))
        if len(_KERNELS) > 256:
            _KERNELS.clear()
        _KERNELS[key] = X[k_ref - BAND_BINS:k_ref + BAND_BINS + 1]
    return _KERNELS[key]


def line_amplitudes(x: np.ndarray, fs: float, lines: Iterable[float]) -> np.ndarray:
    """Each line's amplitude in `x` (volts peak, as x is): the bins of its main lobe read against the lobe's own shape at
    the frequency played, the largest of them raised by SPREAD of how far they disagree."""
    x = np.asarray(x, dtype=float)
    m = x.size
    lines = [float(f) for f in lines if f is not None and math.isfinite(float(f)) and 0 < float(f) < fs / 2]
    if not lines or m < 2 * BAND_BINS + 2:
        return np.zeros(len(lines))
    X = np.abs(np.fft.rfft(np.hanning(m) * x))
    pos = np.array(lines) * m / float(fs)
    k0 = np.round(pos).astype(int)
    delta = np.round(pos - k0, 3)
    out = np.zeros(len(lines))
    for d in np.unique(delta):
        ker = _kernel(m, float(d))
        core = np.nonzero(ker >= CORE * ker.max())[0]
        sel = np.nonzero(delta == d)[0]
        idx = k0[sel][:, None] + (core - BAND_BINS)[None, :]
        ok = (idx >= 0) & (idx < X.size)
        ratios = np.where(ok, X[np.clip(idx, 0, X.size - 1)], 0.0) / ker[core][None, :]
        hi = np.max(np.where(ok, ratios, -np.inf), axis=1)
        lo = np.min(np.where(ok, ratios, np.inf), axis=1)
        out[sel] = np.where(np.isfinite(hi), hi + SPREAD * (hi - np.where(np.isfinite(lo), lo, hi)), 0.0)
    return out


RESIDUE = 0.01           # a fit that leaves this share of the power by its lines unexplained, where they stand clear of it,
                         # isn't what the block holds: the figure is then the block's own peak, scaled (peak mode)
MAX_FREE_LINES = 8       # lines off the bins fitted jointly at most; more (or lines on bins closer than 3 apart): peak mode


def true_peak(x: np.ndarray) -> float:
    """A recording's peak between its samples too (qa403.signals.true_peak_of), never under its largest sample."""
    x = np.asarray(x, dtype=float)
    try:
        tp = float(signals.true_peak_of(x, periodic=False))
    except Exception:                                   # (a block the estimate can't take: its samples alone)
        tp = 0.0
    return max(tp, float(np.max(np.abs(x))) if x.size else 0.0)


def fit_lines(x: np.ndarray, fs: float, lines: List[float]) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """One joint Hann-weighted least-squares fit of a sine and a cosine at each played frequency: (each line's fitted
    amplitude, volts peak; the fitted lines sample by sample). Lines on bins at least 3 apart are fitted exactly from
    the spectrum (Hann leaves them independent); otherwise up to MAX_FREE_LINES are solved together. None where the
    block can't be fitted that way (too short, a line within 2 bins of DC, too many lines)."""
    m = x.size
    if m < 64 or not lines:
        return None
    f = np.unique(np.asarray(lines, dtype=float))
    pos = f * m / float(fs)
    if np.any(pos < 2) or np.any(pos > m / 2 - 2):
        return None
    k = np.round(pos).astype(int)
    w = np.hanning(m)
    if np.all(np.abs(pos - k) < 1e-6) and (k.size == 1 or np.min(np.diff(k)) >= 3):
        c = 2 * np.fft.rfft(w * x)[k] / w.sum()
        Y = np.zeros(m // 2 + 1, dtype=complex)
        Y[k] = c * m / 2
        return np.abs(c), np.fft.irfft(Y, m)
    if f.size > MAX_FREE_LINES:
        return None
    t = np.arange(m) / float(fs)
    A = np.concatenate([np.cos(2 * np.pi * f[None, :] * t[:, None]), np.sin(2 * np.pi * f[None, :] * t[:, None])], axis=1)
    sw = np.sqrt(w)
    coef, *_ = np.linalg.lstsq(A * sw[:, None], x * sw, rcond=None)
    if not np.all(np.isfinite(coef)):
        return None
    L = f.size
    return np.hypot(coef[:L], coef[L:]), A @ coef


def _band_power(x: np.ndarray, fs: float, lines: List[float]) -> float:
    """The Hann-weighted power of `x` over the bands of `lines` (each line's bin and BAND_BINS either side, counted once)."""
    m = x.size
    X = np.abs(np.fft.rfft(np.hanning(m) * x)) ** 2
    k = np.round(np.asarray(lines, dtype=float) * m / float(fs)).astype(int)
    idx = np.unique((k[:, None] + np.arange(-BAND_BINS, BAND_BINS + 1)[None, :]).ravel())
    idx = idx[(idx >= 0) & (idx < X.size)]
    return float(np.sum(X[idx]))


def waveform_lines(block, fs: float) -> List[float]:
    """The lines of a played waveform `block` (one block of it, as recorded): every peak of its Hann-weighted spectrum down
    to LINE_FLOOR under the strongest, at its bin."""
    b = np.asarray(block, dtype=float)
    if b.size < 8 or not np.all(np.isfinite(b)):
        return []
    X = np.abs(np.fft.rfft(np.hanning(b.size) * b))
    top = float(X.max()) if X.size else 0.0
    if top <= 0:
        return []
    k = np.arange(1, X.size - 1)
    peak = (X[k] >= X[k - 1]) & (X[k] >= X[k + 1]) & (X[k] >= LINE_FLOOR * top)
    return [float(i) * fs / b.size for i in k[peak]]


def loop_lines(loop, fs: float) -> List[float]:
    """The lines of a loop the outputs play round and round (one loop, as played): every bin of its spectrum down to
    LINE_FLOOR under the strongest, read with no window, as the loop repeats exactly (each line on a bin of it)."""
    b = np.asarray(loop, dtype=float)
    if b.size < 8 or not np.all(np.isfinite(b)):
        return []
    X = np.abs(np.fft.rfft(b))
    X[0] = 0.0
    top = float(X.max()) if X.size else 0.0
    if top <= 0:
        return []
    return [float(k) * fs / b.size for k in np.nonzero(X >= LINE_FLOOR * top)[0]]


def look(qa, rec, chans: str, peak: float, lines: Optional[Iterable[float]], n: Optional[int] = None,
         prev: Optional[dict] = None, read: Optional[str] = None, whole: bool = False) -> dict:
    """What each input that doesn't play took in `rec`, played with a stimulus of `peak` volts peak at the device:
    {"peak", "inputs": {input: (what the stimulus put there, the peak of the rest, the rise per dB the input showed),
    volts at the analyzer's input; None where it can't be read}, "bad": the inputs whose samples can't be read at all
    (None, not one-dimensional, empty, not finite, a length other than `n` or than the other input's: such a block is
    never kept)}.
    `lines` (Hz, as played), for a stimulus of steady tones: they are fitted jointly (fit_lines); each is charged the
    larger of its fitted amplitude and its reading by its lobe (line_amplitudes), and the rest is what the fit leaves,
    at its true peak. Where the fit can't be made or leaves the lines' own bands unexplained, and for any other
    stimulus (`lines` None: a burst, noise, a square wave), the block's own true peak is charged whole, nothing left
    over (peak mode). `prev`: the reading before, for the rise per dB the input itself showed between the two (never
    under 1). `read`: the inputs to read ("LR" for the quiet first reading); by default the ones that don't play. `whole`: the
    recording holds whole periods of every line (a loop that plays round and round, recorded once whole), so the lines
    are charged together at the true peak of what was fitted, not as if their peaks met."""
    ext = dict(zip("LR", getattr(qa, "ext_db", (0.0, 0.0)) or (0.0, 0.0)))
    fs = getattr(rec, "fs", None)
    fs_ok = isinstance(fs, (int, float)) and math.isfinite(float(fs)) and float(fs) > 0
    good = [float(f) for f in (lines or []) if f is not None and math.isfinite(float(f)) and fs_ok and 0 < float(f) < float(fs) / 2]
    steady = lines is not None
    inputs: Dict[str, Optional[Tuple[float, float, float]]] = {}
    bad: List[str] = []
    ok = math.isfinite(float(peak)) and float(peak) > 0
    for c in (idle_of(chans) if read is None else read):
        x = _valid(getattr(rec, "left" if c == "L" else "right", None), n)
        other = getattr(rec, "right" if c == "L" else "left", None)
        if x is not None and other is not None and (np.ndim(other) != 1 or len(other) != x.size):
            x = None
        if x is None or not fs_ok or not ok:
            inputs[c] = None
            bad.append(c)
            continue
        x_in = x * 10 ** (float(ext.get(c, 0.0)) / 20)
        if _clipped(qa, rec, c, x_in):
            inputs[c] = None                            # clipped: kept as 0.41.0 keeps it, marked overloaded
            continue
        if (steady and not good) or x_in.size < 64:
            inputs[c] = None                            # no line to read the tones by (a frequency not a number), too short
            bad.append(c)
            continue
        fitted = fit_lines(x_in, fs, good) if steady else None
        a = w = None
        if fitted is not None:
            amps, y = fitted
            res = x_in - y
            fp, rp = _band_power(y, fs, good), _band_power(res, fs, good)
            if not (fp > rp and rp > RESIDUE * fp):     # the lines stand clear and account for their bands
                if whole:
                    # whole periods of every line: what they put there together peaks, at most, where the fitted lines
                    # do (a square's harmonics, an FM tone's sidebands never all meet at once)
                    a = max(true_peak(y), float(signals.true_peak_of(y, periodic=True)))
                else:
                    a = float(np.sum(np.maximum(amps, line_amplitudes(x_in, fs, sorted(set(good))))))
                w = true_peak(res)
        if a is None:                                   # peak mode
            a, w = true_peak(x_in), 0.0
        slope = 1.0
        was = ((prev or {}).get("inputs") or {}).get(c)
        if was is not None and (prev or {}).get("peak"):
            dp = 20 * math.log10(float(peak) / float(prev["peak"]))
            slope = float(was[2]) if len(was) > 2 else 1.0
            if abs(dp) >= 0.5 and a > 0 and was[0] > 0:
                slope = max(1.0, 20 * math.log10(a / was[0]) / dp)
        if not all(math.isfinite(v) for v in (a, w, slope)):
            inputs[c] = None
            continue
        inputs[c] = (a, w, slope)
    return {"peak": float(peak) if ok else float("nan"), "inputs": inputs, "bad": bad}


def figure(seen: Optional[dict], peak: float) -> Optional[Tuple[str, Optional[float]]]:
    """Before a stimulus of `peak` volts peak at the device plays, by what the inputs that don't play read in `seen`
    (look): the first input it would put past the line, with the predicted volts there (None: its reading can't be read,
    or the figure isn't a number), or None where none would or the level is no louder than the one read. The rise is
    raised to the input's own rise per dB (look's slope)."""
    if not HOLDS or not seen or not seen.get("inputs"):
        return None
    try:
        k = float(peak) / float(seen["peak"])
    except (TypeError, ValueError, ZeroDivisionError):
        k = float("nan")
    if math.isfinite(k) and not k > 1 + 1e-12:
        return None
    return _first_past(seen["inputs"], k)


def _first_past(inputs: dict, k: float) -> Optional[Tuple[str, Optional[float]]]:
    """The first input of `inputs` (look's) that a rise of `k` (a ratio of peaks) puts past the line, with the figure
    (None: its reading can't be read, or the figure isn't a number); None where none would pass it."""
    for c in sorted(inputs):
        v = inputs[c]
        if v is None or not math.isfinite(k):
            return c, None
        fig = k ** max(1.0, v[2] if len(v) > 2 else 1.0) * v[0] + v[1]
        if not math.isfinite(fig):
            return c, None
        if fig > INPUT_PEAK_LIMIT_V:
            return c, fig
    return None


def unknown(seen: Optional[dict]) -> Optional[str]:
    """The first input in `seen` whose reading can't be read."""
    for c in sorted((seen or {}).get("inputs") or {}):
        if seen["inputs"][c] is None:
            return c
    return None


# -- the quiet first reading (0.45.0) -------------------------------------------------------------------------------------
# Four pages play at a generator level with no probe at all (Signal generator, Data logging's tone, Wow & flutter's own
# tone, the Impedance page's jig), so nothing is known of the device's gain to either input before that level plays.
# Before it does, the same signal plays QUIET_DB lower with the inputs on the top range, and both inputs are read as
# the inputs that don't play are read (look): each line of a steady signal fitted and scaled by the rise, what the fit
# leaves counted once at its true peak; any other signal its whole true peak, scaled. Either input past the line at the
# full level, or a reading that can't be read (empty, cut short, not finite, clipped on the top range), and the full
# level isn't played. The same two assumptions as look's: the path is linear between the two levels, and nothing else
# reaches the inputs at or beside the signal's frequencies.

QUIET = True             # the quiet first reading; False plays as 0.44.0 did (a test's switch)
QUIET_DB = 40.0          # how far under the run's level it plays
QUIET_FRAMES = 8192      # what it records of a steady signal (a signal read by its peak is recorded whole: one loop, a sweep)
QUIET_MIN_DBV = -120.0   # the lowest level the generator is set to (a generator level's floor in the settings)
QUIET_RANGE = P.INPUT_RANGES_DBV[-1]                    # the top input range, +42 dBV
QUIETEST = "the quiet first reading"


def quiet_dbv(dbv: float) -> float:
    """The level of the quiet first reading for a run at `dbv`: QUIET_DB under it, but never under the generator's lowest
    level (the rise is then the true one, less than QUIET_DB) and never above `dbv`."""
    dbv = float(dbv)
    return min(dbv, max(QUIET_MIN_DBV, dbv - QUIET_DB))


def quiet_look(qa, recs, peak: float, lines: Optional[Iterable[float]], whole: bool = False) -> dict:
    """What both inputs took in the quiet first reading, `recs` its recordings as (recording, the frames asked of it),
    played with a stimulus of `peak` volts peak at the device: as look reads them (`lines`, the frequencies of a steady
    signal, fitted in its one recording; None, or a signal recorded in several parts, read by its true peak, the largest
    of the parts; `whole`, look's: one recording of whole periods of every line). An input that can't be read in any
    part is None; no recording at all, both are."""
    recs = list(recs or [])
    seen = {"peak": float(peak), "inputs": {c: None for c in "LR"}, "bad": []}
    if not recs:
        return seen
    if len(recs) > 1:
        lines = None
    got: Dict[str, Optional[Tuple[float, float, float]]] = {}
    for rec, n in recs:
        one = look(qa, rec, "LR", peak, lines, n, read="LR", whole=whole)
        for c in "LR":
            v = one["inputs"].get(c)
            if v is None or (c in got and got[c] is None):
                got[c] = None
            else:
                was = got.get(c)
                got[c] = v if was is None else (max(was[0], v[0]), max(was[1], v[1]), 1.0)
        seen["peak"] = one["peak"]
    seen["inputs"] = got
    return seen


def quiet_figure(seen: Optional[dict], peak: float) -> Optional[Tuple[str, Optional[float]]]:
    """Before a stimulus of `peak` volts peak plays, by the quiet first reading `seen` (quiet_look): the first input it
    would put past the line, with the predicted volts there (None: not measured), or None where neither would."""
    if not QUIET:
        return None
    inputs = (seen or {}).get("inputs") or {}
    if not inputs:
        return "L", None
    try:
        k = float(peak) / float(seen["peak"])
    except (TypeError, ValueError, ZeroDivisionError):
        k = float("nan")
    if math.isfinite(k):
        k = max(k, 1.0)
    return _first_past(inputs, k)


def quiet_refusal(what: str, c: str, v: Optional[float], chans: str) -> str:
    """The refusal of a run its quiet first reading held: `what` ("the Signal generator at 0 dBV") would put `v` volts
    peak on IN c (None: not measured); `chans` the channels that play."""
    return refusal(what, c, v, QUIETEST, off=c not in (chans or "LR"))


# -- words ---------------------------------------------------------------------------------------------------------------

def volts(v: float) -> str:
    """A figure past the line, rounded up so that it never reads at or under it: 40.01 V rather than 40.00 V."""
    if v >= 999.5:
        return f"{math.ceil(v):.0f}"
    dp = 2 if v < INPUT_PEAK_LIMIT_V + 0.05 else 1
    return f"{math.ceil(v * 10 ** dp - 1e-9) / 10 ** dp:.{dp}f}"


def unknown_words(c: str, quietest: str = "the probe") -> str:
    return (f"Timbrescope could not measure the level at IN {c}, so it cannot tell how much the test signal would put on "
            f"that input. Nothing louder than {quietest} was played.")


def refusal(what: str, c: str, v: Optional[float], quietest: str = "the probe", off: bool = True) -> str:
    """A refusal: `what` ("20 V RMS at the device's output") would put `v` volts peak on IN c (None: not measured).
    `off`: OUT c doesn't play, which is said."""
    if v is None:
        return unknown_words(c, quietest)
    return (f"{what[:1].upper()}{what[1:]} would put about {volts(v)} V peak on IN {c}. The limit is "
            f"{INPUT_PEAK_LIMIT_V:g} V peak. " + (f"OUT {c} is off, but the signal still reaches IN {c}. " if off else "")
            + f"Lower the level, or fit a divider before IN {c} and enter its gain as Probe / preamp gain on the Signal path "
            f"page. Nothing louder than {quietest} was played.")


def stop_words(what: str, c: str, v: Optional[float]) -> str:
    """A sweep's or search's stop, as their stops are worded ("step 7 would put about ...")."""
    if v is None:
        return f"the level at IN {c} could not be measured, so nothing louder was played"
    return (f"{what} would put about {volts(v)} V peak on IN {c}, above the {INPUT_PEAK_LIMIT_V:g} V peak limit (OUT {c} is "
            f"off, but the signal still reaches IN {c})")


def held_short(stopped) -> bool:
    """Whether a run's `stopped` words are this check's (stop_words): the run ended before its plan, for an input that
    doesn't play, and so has no verdict."""
    return isinstance(stopped, str) and (", but the signal still reaches IN " in stopped and "above the" in stopped
                                         or "could not be measured, so nothing louder was played" in stopped)


def held_why(stopped) -> str:
    """Why a run held_short has no verdict, for a sequence's note: "it ended early to keep IN R within the 40 V peak
    limit", or "it ended early, as the level at IN R could not be measured"."""
    import re
    m = re.search(r"IN ([LR])", stopped or "")
    c = m.group(1) if m else "R"
    if "could not be measured" in (stopped or ""):
        return f"it ended early, as the level at IN {c} could not be measured"
    return f"it ended early to keep IN {c} within the {INPUT_PEAK_LIMIT_V:g} V peak limit"


class Held(Exception):
    """Raised by Watch before a louder level would pass the line on an input that doesn't play (or follow a reading that
    can't be read): nothing was played. (input, volts or None)."""

    def __init__(self, c: str, v: Optional[float]):
        super().__init__(c, v)
        self.c, self.v = c, v


class Watch:
    """The analyzer as a measurement that steps its level sees it, with every acquisition held first by what the inputs
    that don't play read in the one before (figure) and read after (look): one that would pass the line, or follow a
    reading that can't be read, isn't played (Held, or the sweep's own stop `stop_exc`). A block whose samples on such an
    input can't be read at all is not returned (nothing keeps it). `sticky`: once held, nothing more is acquired through
    it (a sweep's later steps, its refining, its noise floor); a search that may carry on lower (Maximum output) passes
    False. `seen`: a reading to start from (the probe's); `played`: the loudest stimulus played, volts peak at the
    device."""

    def __init__(self, qa, chans: str, seen: Optional[dict] = None, stop_exc=None, sticky: bool = True):
        self._qa, self.chans = qa, chans
        self.seen = seen if idle_of(chans) else None
        self.stop: Optional[Tuple[str, Optional[float]]] = None
        self.played: Optional[float] = None
        self._stop_exc, self._sticky = stop_exc, sticky

    def __getattr__(self, name):
        return getattr(self._qa, name)

    @property
    def active(self) -> bool:
        return HOLDS and bool(idle_of(self.chans))

    def _raise(self):
        if self._stop_exc is not None:
            raise self._stop_exc()
        raise Held(*self.stop)

    def _hold(self, peak: Optional[float]) -> None:
        if self.active and self._sticky and self.stop is not None:
            self._raise()
        hit = figure(self.seen, peak) if self.active and peak is not None else None
        if hit is not None:
            self.stop = hit
            self._raise()

    def _after(self, rec, peak: float, lines, n: Optional[int]):
        self.played = peak if self.played is None else max(self.played, peak)
        if not self.active:
            return rec
        self.seen = look(self._qa, rec, self.chans, peak, lines, n, prev=self.seen)
        if self.seen["bad"]:
            # samples that can't be read: not returned (nothing keeps them), and nothing louder plays after them
            self.stop = (self.seen["bad"][0], None)
            self._raise()
        return rec

    def record(self, n, tone_hz=None, tone_dbv=None, **kw):
        if tone_hz is None or tone_dbv is None:
            self._hold(None)                            # (a silent block: none after a hold)
            return self._qa.record(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        peak = sine_peak(tone_dbv)
        self._hold(peak)
        rec = self._qa.record(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        return self._after(rec, peak, [getattr(rec, "tone_hz", None) or tone_hz], n)

    def record_waveform(self, n, left=None, right=None, lines=None, **kw):
        """`lines`: the played frequencies of a stimulus of steady tones (a pair, a multitone); None reads the block by
        its own peak (look's peak mode)."""
        played = [np.asarray(x, dtype=float) for x in (left, right) if x is not None]
        if not any(x.size and np.any(x) for x in played):
            self._hold(None)
            return self._qa.record_waveform(n, left=left, right=right, **kw)
        peak = max(true_peak(x) for x in played if x.size) if self.active else 1.0
        self._hold(peak)
        rec = self._qa.record_waveform(n, left=left, right=right, **kw)
        return self._after(rec, peak, lines, None if kw.get("keep_all") else n)
