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

The quiet first reading (0.45.0) reads both inputs by the same figure, before the four pages that play at a generator
level with no probe play that level: the same signal 40 dB lower on the top input range (quiet_read, quiet_figure). With
QUIET off they play as 0.44.0 played them (docs/api.md, "Since 0.45.0")."""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from qa403 import protocol as P
from qa403 import signals
from qa403.acquisitions import acquiring
from qa403.analyzer import INPUT_PEAK_LIMIT_V, OVERLOAD_FRACTION

from . import words as W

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


def look(qa, rec, chans: str, peak: float, lines: Optional[Iterable[float]], n: Optional[int] = None,
         prev: Optional[dict] = None) -> dict:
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
    under 1)."""
    ext = dict(zip("LR", getattr(qa, "ext_db", (0.0, 0.0)) or (0.0, 0.0)))
    fs = getattr(rec, "fs", None)
    fs_ok = isinstance(fs, (int, float)) and math.isfinite(float(fs)) and float(fs) > 0
    good = [float(f) for f in (lines or []) if f is not None and math.isfinite(float(f)) and fs_ok and 0 < float(f) < float(fs) / 2]
    steady = lines is not None
    inputs: Dict[str, Optional[Tuple[float, float, float]]] = {}
    bad: List[str] = []
    ok = math.isfinite(float(peak)) and float(peak) > 0
    for c in idle_of(chans):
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
# Before it does, one silent reading on the top range gives each input's background (its true peak, b), then the same
# signal plays QUIET_DB lower with the inputs on the top range, and both inputs are read by the figure of look above:
# each line of a steady signal fitted and scaled by the rise, what the fit leaves counted once at its true peak, and the
# start and end of the signal guarded (quiet_read); a loop recorded whole, its lines together at the true peak of what
# they put there; any other signal its whole true peak plus b, scaled. Either input past the line at the full level, or
# a reading that isn't one (missing, cut short, not finite, overloaded, still changing, described as another rate or
# range), and the full level isn't played.
# It is a prediction on three assumptions: the path is linear between the two levels; nothing else reaches the inputs at
# or beside the signal's frequencies; and the device answers within quiet_response_s (118 ms at 48, 96 and 192 kHz).
# Within them the figure is never under the true peak, peaks between samples included (true_peak_all's bound).

QUIET = True             # the quiet first reading; False plays as 0.44.0 did (a test's switch)
QUIET_DB = 40.0          # how far under the run's level it plays
QUIET_FRAMES = 8192      # the shortest it records
QUIET_LONGEST_S = 1.4    # a steady signal's reading, doubled while its lines can't be read clear of the rest, goes no longer
QUIET_MIN_DBV = -120.0   # the lowest level the generator is set to (a generator level's floor in the settings)
QUIET_RANGE = P.INPUT_RANGES_DBV[-1]                    # the top input range, +42 dBV
QUIETEST = "the quiet first reading"
LINE_APART = 6           # bins between two lines of a steady signal's reading: Hann's main lobes (two bins either side) and
                         # the bins each line is read by (its core) stand clear of each other
QUIET_UNEXPLAINED = 1e-4  # what the lines kept leave of the played waveform, as a share of its peak, past which it is read by its peak
QUIET_PRE_S = 0.085      # the quiet signal plays at least this much longer before a fitted reading's block begins (whole chunks)
EDGE_RATIO = 1.01        # the start and end of a fitted reading: past this share of the block's true peak (and twice the
                         # background), the device's answer to the signal's start or end is larger than its steady answer
SETTLE_PARTS = 4         # a fitted reading is steady where what the fit leaves is as large in each quarter of it,
SETTLE_RATIO = 1.5       # within this ratio of the quarters' median,
SETTLE_FLOOR = 1e-3      # and this share of the fitted lines' RMS
UP = 32                  # the true peak: every interval between two samples read at this many points,
UP_TAPS = 32             # each by a Kaiser-windowed sinc reaching this many samples either side,
UP_BETA = 8.0
UP_BAND = 0.45           # for what lies below this share of the rate (the inputs' own filter takes away what is above)
# the error of that reading, bounded, for what lies below UP_BAND of the rate: under 0.08 % from the windowed sinc and
# the points read together (tests/test_quiet_first.py checks it on sines up to UP_BAND); added to every true peak the
# quiet first reading takes
UP_ERROR = 0.001


def quiet_dbv(dbv: float) -> float:
    """The level of the quiet first reading for a run at `dbv`: QUIET_DB under it, but never under the generator's lowest
    level (the rise is then the true one, less than QUIET_DB) and never above `dbv`."""
    dbv = float(dbv)
    return min(dbv, max(QUIET_MIN_DBV, dbv - QUIET_DB))


def quiet_pre_frames(fs: float) -> int:
    """The frames the quiet signal plays before a fitted reading's block, past the lead-in: QUIET_PRE_S in whole chunks
    (4096 frames at 48 kHz, 85.3 ms at each rate)."""
    return int(math.ceil(QUIET_PRE_S * float(fs) / P.CHUNK_FRAMES)) * P.CHUNK_FRAMES


def quiet_response_s(fs: float) -> float:
    """The third assumption: the device answers within this many seconds. A fitted reading starts this long after the
    signal reaches full amplitude (the lead-in less its fade, and quiet_pre_frames), and every recording runs on, silent,
    at least this long past the signal's end: 118 ms at 48, 96 and 192 kHz."""
    lead = signals.lead_frames(int(fs))
    return (lead - min(int(signals.FADE_S * fs), lead // 2) + quiet_pre_frames(fs)) / float(fs)


_UPF: Dict[str, np.ndarray] = {}


def _up_filters() -> np.ndarray:
    """The UP phases of the interpolating filter: row p gives the point p / UP of the way from sample k to k + 1 from
    samples k - UP_TAPS + 1 to k + UP_TAPS."""
    if "h" not in _UPF:
        j = np.arange(-UP_TAPS + 1, UP_TAPS + 1)
        t = j[None, :] - (np.arange(UP) / UP)[:, None]
        h = np.sinc(t) * np.i0(UP_BETA * np.sqrt(np.clip(1 - (t / UP_TAPS) ** 2, 0.0, None))) / np.i0(UP_BETA)
        _UPF["h"] = h / h.sum(axis=1, keepdims=True)
    return _UPF["h"]


def true_peak_all(x, lo: int = 0, hi: Optional[int] = None) -> float:
    """The largest |x| between samples lo and hi (every interval from sample lo up to sample hi, read at UP points each
    from the samples around it, those outside lo..hi included), never under the largest sample there; NaN for nothing."""
    x = np.asarray(x, dtype=float)
    hi = x.size if hi is None else int(hi)
    lo = max(0, int(lo))
    if hi <= lo:
        return float("nan")
    top = float(np.max(np.abs(x[lo:hi])))
    h = _up_filters()
    a, b = max(0, lo - UP_TAPS), min(x.size, hi + UP_TAPS)
    seg = np.concatenate([np.zeros(UP_TAPS), x[a:b], np.zeros(UP_TAPS)])
    nfft = 1 << int(math.ceil(math.log2(seg.size + 2 * UP_TAPS)))
    X = np.fft.rfft(seg, nfft)
    k0, k1 = lo - a, hi - a                              # (the point p / UP past sample k is y[k - a + 2 UP_TAPS])
    for p in range(1, UP):
        y = np.fft.irfft(X * np.fft.rfft(h[p][::-1], nfft), nfft)
        top = max(top, float(np.max(np.abs(y[k0 + 2 * UP_TAPS:k1 + 2 * UP_TAPS]))))
    return top


def bounded_peak(x, lo: int = 0, hi: Optional[int] = None) -> float:
    """true_peak_all raised by its bound, UP_ERROR: never under the peak between samples."""
    return true_peak_all(x, lo, hi) * (1.0 + UP_ERROR)


def quiet_lines(loops, fs: float) -> Optional[List[float]]:
    """The lines of a signal the outputs play as loops round and round (each output's one loop; a silent one adds
    nothing): every bin of each loop's spectrum down to LINE_FLOOR under its strongest (no window: the loop repeats
    exactly), both outputs' together. None, read by its peak, where the lines kept leave more of a loop than
    QUIET_UNEXPLAINED of its peak (an impulse, bins under the floor, the bin at half the rate), or there are none."""
    got = set()
    for b in loops:
        b = np.asarray(b, dtype=float)
        if not b.size or not np.any(b):
            continue
        if b.size < 8 or not np.all(np.isfinite(b)):
            return None
        b = b - float(np.mean(b))                       # (DC: the inputs don't pass it)
        X = np.fft.rfft(b)
        mag = np.abs(X)
        mag[0] = 0.0
        top = float(mag.max())
        if top <= 0:
            continue
        keep = mag >= LINE_FLOOR * top
        keep[0] = False
        if b.size % 2 == 0:
            keep[-1] = False                            # half the rate: no line look can fit
        rest = np.fft.irfft(np.where(keep, 0, X), b.size)
        if float(np.max(np.abs(rest))) > QUIET_UNEXPLAINED * float(np.max(np.abs(b))):
            return None
        got.update(float(k) * fs / b.size for k in np.nonzero(keep)[0])
    return sorted(got) or None


def quiet_frames(lines: Sequence[float], fs: float) -> int:
    """How long a steady signal's reading is: QUIET_FRAMES at least, two periods of its lowest line and of the slowest
    beat between two of its lines, and its lines LINE_APART bins apart (each line's lobe read clear of its neighbours'); a
    whole number of 2048-frame chunks."""
    f = np.unique(np.asarray([x for x in lines if x and x > 0], dtype=float))
    need = float(QUIET_FRAMES)
    if f.size:
        need = max(need, 2 * fs / float(f[0]))
        if f.size > 1:
            need = max(need, LINE_APART * fs / float(np.min(np.diff(f))))
    return int(-(-math.ceil(need) // P.CHUNK_FRAMES) * P.CHUNK_FRAMES)


def quiet_valid(qa, rec, total: int) -> Optional[Tuple[str, str]]:
    """A recording of the quiet first reading, whole, before anything of it is read or left out: None where both inputs
    hold `total` finite samples, the recording says it was made at the rate the analyzer is set to and on the top input
    range, and neither input overloaded; else ("bad", input) or ("over", input)."""
    xs = {}
    for c in "LR":
        x = getattr(rec, "left" if c == "L" else "right", None)
        if not isinstance(x, np.ndarray) or x.ndim != 1 or x.size != int(total) or not bool(np.all(np.isfinite(x))):
            return "bad", c
        xs[c] = x
    fs = getattr(rec, "fs", None)
    if (not isinstance(fs, (int, float)) or not math.isfinite(float(fs)) or float(fs) != float(qa.sample_rate)
            or getattr(rec, "input_range", None) != QUIET_RANGE):
        return "bad", "L"
    ext = dict(zip("LR", getattr(qa, "ext_db", (0.0, 0.0)) or (0.0, 0.0)))
    for c in "LR":
        if _clipped(qa, rec, c, xs[c] * 10 ** (float(ext.get(c, 0.0)) / 20)):
            return "over", c
    if getattr(rec, "overloaded", False):
        return "over", max("LR", key=lambda c: float(np.max(np.abs(xs[c]))) if xs[c].size else 0.0)
    return None


def _fit_model(x: np.ndarray, fs: float, lines: Sequence[float]):
    """fit_lines's fit (the same Hann-weighted least squares at the frequencies played), with the fitted lines as a
    function of the frame (from the block's first): (amplitudes, model), or None where it can't be made."""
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
        per = np.fft.irfft(Y, m)                        # the lines repeat every m frames
        return np.abs(c), (lambda t: per[np.mod(np.asarray(t), m)])
    if f.size > MAX_FREE_LINES:
        return None

    def basis(t):
        tt = np.asarray(t, dtype=float)[:, None] / float(fs)
        return np.concatenate([np.cos(2 * np.pi * f[None, :] * tt), np.sin(2 * np.pi * f[None, :] * tt)], axis=1)
    sw = np.sqrt(w)
    coef, *_ = np.linalg.lstsq(basis(np.arange(m)) * sw[:, None], x * sw, rcond=None)
    if not np.all(np.isfinite(coef)):
        return None
    L = f.size
    return np.hypot(coef[:L], coef[L:]), (lambda t: basis(t) @ coef)


def quiet_background(qa, rec) -> Dict[str, float]:
    """Each input's background, from the silent reading (validated whole: quiet_valid): its true peak, b, volts at the
    analyzer's input. Hum or noise there can oppose a crest of the quiet signal and hide at most this much of it."""
    ext = dict(zip("LR", getattr(qa, "ext_db", (0.0, 0.0)) or (0.0, 0.0)))
    return {c: bounded_peak(np.asarray(rec.left if c == "L" else rec.right, dtype=float) * 10 ** (float(ext.get(c, 0.0)) / 20))
            for c in "LR"}


def quiet_read(qa, rec, lead: int, m: int, lines: Optional[Sequence[float]], loop: int = 0,
               bg: Optional[Dict[str, float]] = None) -> dict:
    """What each input took in one recording of the quiet first reading (validated whole: quiet_valid), as (what the
    signal put there, the rest, the least the signal put there: an edge), volts at the analyzer's input; the figure at a
    rise k is the larger of k x the first + the second and k x the third. `lead`, `m`: where the block of a fitted reading
    starts and how long it is; `lines`: the frequencies of a steady signal (None: the whole recording read by its true
    peak, plus the background); `loop`: the frames of a loop the block holds whole (its lines then charged together, at
    the true peak of what they put there); `bg`: each input's background (quiet_background). A fitted reading's start
    and end are guarded: where the true peak outside the block, T, passes EDGE_RATIO x the block's own, P, plus twice the
    background, the device answered the signal's start or end more than its steady state, and the edge is T plus the
    background. {"inputs", "unclear": the fit couldn't be made or left the lines' bands unexplained (read by the peak),
    "unsettled": the input whose fit left more in some quarter than the others (the response still changing),
    "dominant": the input whose fit left more power in the lines' bands than the lines themselves}."""
    fs = float(rec.fs)
    ext = dict(zip("LR", getattr(qa, "ext_db", (0.0, 0.0)) or (0.0, 0.0)))
    out = {"inputs": {}, "unclear": False, "unsettled": None, "dominant": None}
    for c in "LR":
        x = np.asarray(rec.left if c == "L" else rec.right, dtype=float) * 10 ** (float(ext.get(c, 0.0)) / 20)
        b = float((bg or {}).get(c, 0.0))
        good = [float(f) for f in (lines or []) if f and 0 < float(f) < fs / 2]
        if not good:
            out["inputs"][c] = (bounded_peak(x) + b, 0.0, 0.0)
            continue
        n = (m // loop) * loop if loop else m
        blk = x[lead:lead + n]
        fit = _fit_model(blk, fs, good) if n and blk.size == n else None
        if fit is not None:
            amps, model = fit
            y = model(np.arange(n))
            res = blk - y
            fp, rp = _band_power(y, fs, good), _band_power(res, fs, good)
            if fp > rp and rp > RESIDUE * fp:
                fit = None
            elif rp > fp:
                out["dominant"] = out["dominant"] or c
        if fit is None:
            out["unclear"] = True
            out["inputs"][c] = (bounded_peak(x) + b, 0.0, 0.0)
            continue
        q = n // SETTLE_PARTS
        rq = [float(np.sqrt(np.mean(res[i * q:(i + 1) * q] ** 2))) for i in range(SETTLE_PARTS)]
        if max(rq) > SETTLE_RATIO * float(np.median(rq)) + SETTLE_FLOOR * float(np.sqrt(np.mean(y ** 2))):
            out["unsettled"] = out["unsettled"] or c
        t = np.arange(-UP_TAPS, n + UP_TAPS)
        res_ext = x[lead - UP_TAPS:lead + n + UP_TAPS] - model(t)
        w = bounded_peak(res_ext, UP_TAPS, UP_TAPS + n)
        if loop:
            a = bounded_peak(model(t), UP_TAPS, UP_TAPS + n)
        else:
            a = float(np.sum(np.maximum(amps, line_amplitudes(blk, fs, sorted(set(good))))))
        inside = bounded_peak(x, lead, lead + n)
        outside = max(bounded_peak(x, 0, lead) if lead > 0 else 0.0,
                      bounded_peak(x, lead + n, x.size) if lead + n < x.size else 0.0)
        edge = outside + b if outside > EDGE_RATIO * inside + 2 * b else 0.0
        out["inputs"][c] = (a, w, edge)
    return out


def quiet_combine(reads: Sequence[dict], peak: float) -> dict:
    """The quiet first reading's recordings together, each at a stimulus of `peak` volts peak at the device: for each
    input, the largest of what the signal put there, of the rest and of the edge, over them all; {"peak", "inputs":
    {input: (signal, rest, 1.0, edge)}}."""
    got: Dict[str, Tuple[float, float, float, float]] = {}
    for r in reads:
        for c, v in r["inputs"].items():
            e = float(v[2]) if len(v) > 2 else 0.0
            was = got.get(c)
            got[c] = (v[0], v[1], 1.0, e) if was is None else (max(was[0], v[0]), max(was[1], v[1]), 1.0, max(was[3], e))
    return {"peak": float(peak), "inputs": got}


def quiet_volts(seen: Optional[dict], peak: float) -> Dict[str, Optional[float]]:
    """The predicted volts on each input of the quiet first reading `seen` (quiet_combine) at a stimulus of `peak` volts
    peak: the rise k times what the signal put there, plus the rest once, and never under k times the edge (None: not
    measured, or not a number)."""
    inputs = (seen or {}).get("inputs") or {}
    try:
        k = float(peak) / float(seen["peak"])
    except (TypeError, ValueError, ZeroDivisionError):
        k = float("nan")
    if math.isfinite(k):
        k = max(k, 1.0)
    out: Dict[str, Optional[float]] = {}
    for c in sorted(inputs):
        v = inputs[c]
        fig = None
        if v is not None and math.isfinite(k):
            fig = max(k * v[0] + v[1], k * (v[3] if len(v) > 3 else 0.0))
            fig = fig if math.isfinite(fig) else None
        out[c] = fig
    return out


def quiet_figure(seen: Optional[dict], peak: float) -> Optional[Tuple[str, Optional[float]]]:
    """Before a stimulus of `peak` volts peak plays, by the quiet first reading `seen` (quiet_combine): the first input it
    would put past the line, with the predicted volts there (None: not measured), or None where neither would."""
    if not QUIET:
        return None
    inputs = (seen or {}).get("inputs") or {}
    if set(inputs) != {"L", "R"}:
        return ("L" if "L" not in inputs else "R"), None
    for c, fig in quiet_volts(seen, peak).items():
        if fig is None:
            return c, None
        if fig > INPUT_PEAK_LIMIT_V:
            return c, fig
    return None


def quiet_refusal(what: str, c: str, v: Optional[float], off: bool, tail: str = "") -> str:
    """The refusal of a run its quiet first reading held: `what` ("the Signal generator at 0 dBV") would put `v` volts
    peak on IN c (None: not measured). `off`: OUT c doesn't play and the signal reaches IN c all the same. `tail`: after
    "was played" (" for this reading")."""
    w = refusal(what, c, v, QUIETEST, off=off)
    return w[:-1] + tail + "." if tail else w


def quiet_overload(what: str, c: str, below_db: float, at_dbv: float, tail: str = "") -> str:
    """The refusal where the quiet first reading itself overloaded an input on the top range."""
    return (f"{what[:1].upper()}{what[1:]} would overload IN {c}: even the quiet first reading, {below_db:.0f} dB lower at "
            f"{W.minus(f'{at_dbv:g}')} dBV, overloaded that input on the analyzer's top input range. Lower the level, or fit "
            f"a divider before IN {c} and enter its gain as Probe / preamp gain on the Signal path page. Nothing louder "
            f"than {QUIETEST} was played{tail}.")


def quiet_unknown(c: str, tail: str = "") -> str:
    w = unknown_words(c, QUIETEST)
    return w[:-1] + tail + "." if tail else w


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

    def _goes_on(self, peak: float, lines, n: Optional[int]):
        """Asked before the same is played once more for a record that lost frames: the inputs that don't play are read in
        it first, as _after reads them."""
        def may(rec) -> bool:
            if not self.active:
                return True
            got = look(self._qa, rec, self.chans, peak, lines(rec), n, prev=self.seen)
            return not got["bad"] and _first_past({c: v for c, v in got["inputs"].items() if v is not None}, 1.0) is None
        return acquiring(again=may)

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
        def played(rec):
            return [getattr(rec, "tone_hz", None) or tone_hz]
        with self._goes_on(peak, played, n):
            rec = self._qa.record(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        return self._after(rec, peak, played(rec), n)

    def record_waveform(self, n, left=None, right=None, lines=None, **kw):
        """`lines`: the played frequencies of a stimulus of steady tones (a pair, a multitone); None reads the block by
        its own peak (look's peak mode)."""
        played = [np.asarray(x, dtype=float) for x in (left, right) if x is not None]
        if not any(x.size and np.any(x) for x in played):
            self._hold(None)
            return self._qa.record_waveform(n, left=left, right=right, **kw)
        peak = max(true_peak(x) for x in played if x.size) if self.active else 1.0
        self._hold(peak)
        frames = None if kw.get("keep_all") else n
        with self._goes_on(peak, lambda rec: lines, frames):
            rec = self._qa.record_waveform(n, left=left, right=right, **kw)
        return self._after(rec, peak, lines, frames)
