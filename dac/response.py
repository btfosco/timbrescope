"""The impulse response of a DAC, with whatever plays to it, from one recording of the signal of dac.signals.response:
its envelope, the ringing times, the floor under them and the copies a device's harmonics leave.

What is done, in order [the program's own arrangement of textbook parts]:

1. The clock: the two marks give the DAC's time at every frame of the record (dac.clock.marks). Frames lost or played
   twice between them end the analysis there: the response of such a recording is not the DAC's.
2. Each sweep, with the window and a little more either side of it, is resampled at the DAC's own instants
   (dac.clock.resample) and band-limited (band). The sweeps are averaged frame for frame.
3. The average is divided by the sweep as made, in the frequency domain (linear deconvolution: the transform is long
   enough for both). The file's codes repeat their spectrum above half the rate, and so the division holds a little
   way past it: the band ends in a smooth fall that starts at half the rate, not in an edge at it, so the band's own
   end adds next to no ringing (own_times says how much).
4. Under the sweep's start nothing was played. There, and for the high-pass of the DAC's and the analyzer's coupling, a
   first or second-order high-pass is fitted to the response above it (low_end). The impulse and step views hold that
   high-pass; the envelope has it taken out, since a coupling's slow decay is not a filter's ringing.
5. The envelope is the analytic signal's magnitude, unsmoothed, of what lies above SPLIT_HZ, plus the size of the
   response itself under it. (The analytic signal of a response that reaches down to 0 Hz falls only as 1/t, whatever
   the device: at 10 ms it would stand at −57 dB under a perfect wire.)
6. The floor is the noise of the recording's silence before the first sweep, its density taken through the same
   division and band: the RMS of the envelope noise alone would have, and the most it reaches in the window (floorDb).
7. The k-th harmonic's copy of the response lies echo_lead before it. Those that stand above the floor are listed, and
   the time each one takes up is left out of the ringing times.

Nothing here knows the DAC, the player or the filter."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import text as _W
from dac.clock import marks as _MK
from dac.clock import resample as _RS
from dac.signals import response as _SR

LEVELS_DEFAULT = (-40.0, -60.0, -80.0, -100.0)
LEVEL_RANGE = (-160.0, -3.0)
LEVELS_MOST = 12

PAD_S = 0.2                 # recorded either side of the window and used with it (a silence is GAP_MORE_S longer)
BAND_OVER = 1.2             # the band falls from half the rate to this times it ...
CAPTURE_SHARE = 0.96        # ... and no higher than this share of half the capture rate
SPLIT_HZ = (2000.0, 400.0)  # the envelope's two parts change over here: the middle, and the width (one sigma)
LOW_FROM = 1.3              # the response is read from this many times the sweep's start frequency ...
LOW_BLEND = 1.6             # ... wholly from this many times that
LOW_FIT_TO = 12.0           # the high-pass is fitted up to this many times the start frequency
LOW_FIT_LEAST_HZ = 150.0
LOW_BAD = 0.03              # a fit this far out (relative, RMS) is no plain high-pass
FLOOR_ODDS = 0.01           # the noise reaches the floor given somewhere in the window about this often
ORDERS_MOST = 20
ECHO_NEAR_S = 0.004         # a copy is looked for this near its place
ECHO_LEAST_S = 0.002        # and takes up at least this either side of it
VIEW_UP = 4                 # the impulse and step views are read this much finer
VIEW_CUT_S = 0.05
PREDICT_LEAST_S = 0.5       # the check for a dropout compares the recording with the response this far either side
DROP_BLOCK_S = 0.005
DROP_OVER_DB = -45.0        # a block departing by more than this of the sweep, and
DROP_TIMES = 8.0            # by this many times what its neighbours do, is a dropout
TRACE_POINTS = 600


def levels_of(text: Any) -> List[float]:
    """The levels typed as a list ("-40, -60, -80"), highest first, each once; LEVELS_DEFAULT where none is."""
    if isinstance(text, (list, tuple)):
        got = [float(v) for v in text]
    else:
        got = []
        for tok in re.split(r"[,;\s]+", str(text or "").replace("−", "-").strip()):
            if tok:
                got.append(float(tok[:-1]) * {"k": 1e3, "m": 1e-3}[tok[-1]] if tok[-1] in "km" else float(tok))
    return sorted(set(got), reverse=True)[:LEVELS_MOST] or list(LEVELS_DEFAULT)


# ------------------------------------------------------------------------------------------------------------ figures

@dataclass
class Times:
    """One level's ringing times on one channel. A time is None where there is none to give: `before_why` and
    `after_why` then say which ("below the floor", "beyond the window")."""
    level_db: float
    before_s: Optional[float]
    after_s: Optional[float]
    before_why: str = ""
    after_why: str = ""
    over_floor_db: float = 0.0
    own_before_s: float = 0.0
    own_after_s: float = 0.0
    before_own: bool = False                 # no longer than the measurement's own time at this level
    after_own: bool = False
    before_echo: bool = False                # the time ends against a harmonic's copy
    before_tol_s: Optional[float] = None     # how far two runs may differ in it (tolerance_db, _within_s)
    after_tol_s: Optional[float] = None

    def to_json(self) -> Dict[str, Any]:
        return {"levelDb": self.level_db, "beforeMs": _ms(self.before_s), "afterMs": _ms(self.after_s),
                "beforeWhy": self.before_why or None, "afterWhy": self.after_why or None,
                "overFloorDb": _r(self.over_floor_db, 1), "ownBeforeMs": _ms(self.own_before_s),
                "ownAfterMs": _ms(self.own_after_s), "beforeOwn": bool(self.before_own),
                "afterOwn": bool(self.after_own), "beforeAtEcho": bool(self.before_echo),
                "beforeToleranceMs": _ms(self.before_tol_s), "afterToleranceMs": _ms(self.after_tol_s)}


BELOW_FLOOR = "below the floor"
BEYOND_WINDOW = "beyond the window"


@dataclass
class Channel:
    """One channel's response. trace and trace_even: (seconds from
    the peak, dB of the peak), in steps even in the time's logarithm and in the time; views and step: qa403.response.ir_views'."""
    channel: str
    peak_s: float
    peak_v: float
    inverted: bool
    floor_db: float
    noise_db: float
    lowered_db: float
    times: List[Times]
    echoes: List[Dict[str, Any]]
    trace: Tuple[np.ndarray, np.ndarray]
    trace_even: Tuple[np.ndarray, np.ndarray]
    views: Dict[str, Any]
    step: Dict[str, Any]
    low: Dict[str, Any]
    dropouts: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class Response:
    """What a recording gave. `broken`: words, where the recording is not whole between its marks; channels is then
    empty."""
    layout: _SR.Layout
    marks: Optional[_MK.MarksFit]
    broken: str = ""
    channels: Dict[str, Channel] = field(default_factory=dict)
    band_hz: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    own_step: Dict[str, Any] = field(default_factory=dict)
    kinds: List[str] = field(default_factory=list)


def _r(v: Optional[float], dp: int) -> Optional[float]:
    return None if v is None or not math.isfinite(float(v)) else round(float(v), dp)


def _ms(s: Optional[float]) -> Optional[float]:
    return None if s is None else float(f"{1000.0 * float(s):.5g}")


def _db(x: float) -> float:
    return 20.0 * math.log10(max(float(x), 1e-300))


# ---------------------------------------------------------------------------------------------------- the frequency side

def _good(n: int) -> int:
    """The least 2^a 3^b 5^c of at least n, even: a length the transform is quick at."""
    best = 1 << int(math.ceil(math.log2(max(2, n))))
    p5 = 1
    while p5 < best:
        p3 = p5
        while p3 < best:
            a = max(1, int(math.ceil(math.log2(max(1.0, n / p3)))))
            v = p3 << a
            if n <= v < best:
                best = v
            p3 *= 3
        p5 *= 5
    return best


def _fall(f: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """1 to lo, 0 from hi, between them a Gaussian's integral over ten of its widths: its own response dies away
    faster than any exponential."""
    mid, sig = 0.5 * (lo + hi), (hi - lo) / 10.0
    z = (np.asarray(f, dtype=np.float64) - mid) / sig
    return np.where(z <= -5.0, 1.0, np.where(z >= 5.0, 0.0, _half_erfc(z)))


_ERF_X = np.linspace(-5.0, 5.0, 4001)
_ERF_Y = np.concatenate([[0.0], np.cumsum(0.5 * (np.exp(-0.5 * _ERF_X[1:] ** 2) + np.exp(-0.5 * _ERF_X[:-1] ** 2)))])


def _half_erfc(z: np.ndarray) -> np.ndarray:
    return 1.0 - np.interp(z, _ERF_X, _ERF_Y / _ERF_Y[-1])


def band(rate: int, fs: int) -> Tuple[float, float]:
    """Where the band's fall begins and ends for a file at `rate` captured at fs: from half the rate to BAND_OVER times
    it, or, where the capture reaches no further than that, wholly under CAPTURE_SHARE of half the capture rate."""
    half = 0.5 * rate
    hi = min(BAND_OVER * half, CAPTURE_SHARE * 0.5 * fs)
    lo = half if hi >= 0.5 * (1.0 + BAND_OVER) * half else hi / BAND_OVER
    return lo, hi


def _low_end(H: np.ndarray, f: np.ndarray, f1: float) -> Dict[str, Any]:
    """The response's low end, fitted from LOW_FROM to LOW_FIT_TO times the sweep's start frequency: 1/H as a constant,
    a delay and a curve (the response above) with terms in 1/(jf) and 1/(jf)^2 (a coupling's high-pass, first or
    second order). H has its delay taken out. {"p", "error", "plain" (whether the fit holds), "cornerHz"}."""
    lo, hi = LOW_FROM * f1, max(LOW_FIT_TO * f1, LOW_FIT_LEAST_HZ)
    m = (f >= lo) & (f <= hi) & (np.abs(H) > 0)
    jf = 1j * f[m]
    inv = 1.0 / H[m]
    unit = float(np.median(np.abs(inv)))
    s = math.sqrt(lo * hi)
    cols = np.stack([np.ones_like(jf), s / jf, (s / jf) ** 2, jf / s, (jf / s) ** 2], axis=1)
    A = np.concatenate([cols.real, cols.imag])
    y = np.concatenate([inv.real, inv.imag]) / unit
    # each octave counts the same
    w = np.tile(1.0 / np.sqrt(f[m]), 2)
    p, *_ = np.linalg.lstsq(A * w[:, None], y * w, rcond=None)
    fitted = cols @ p
    # the noise of single bins is not the fit's error: read over tenths of a decade
    bins = np.clip((10.0 * np.log10(f[m] / lo)).astype(int), 0, None)
    num = np.bincount(bins, ((inv / unit) - fitted).real) + 1j * np.bincount(bins, ((inv / unit) - fitted).imag)
    cnt = np.maximum(np.bincount(bins), 1)
    err = float(np.sqrt(np.mean(np.abs(num / cnt) ** 2))) / max(abs(p[0]), 1e-9)
    a, b = s * p[1] / p[0], s * s * p[2] / p[0]
    plain = bool(err < LOW_BAD and p[0] != 0)
    # the frequency at which that high-pass is 3 dB down
    g = np.geomspace(1e-3, hi, 4000)
    hp = np.abs(1.0 / (1.0 + a / (1j * g) + b / (1j * g) ** 2))
    under = np.flatnonzero(hp < math.sqrt(0.5))
    return {"p": p * unit, "scale": s, "a": a, "b": b, "error": err, "plain": plain,
            "cornerHz": float(g[under[-1]]) if under.size and plain else None}


def _filled(H: np.ndarray, f: np.ndarray, f1: float, low: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """(the response with its high-pass, the response without it), both from 0 Hz up."""
    lo, up = LOW_FROM * f1, LOW_FROM * LOW_BLEND * f1
    s, p = low["scale"], low["p"]
    x = np.clip(np.log(np.maximum(f, 1e-12) / lo) / math.log(up / lo), 0.0, 1.0)
    w = 0.5 - 0.5 * np.cos(np.pi * x)
    n = int(np.searchsorted(f, up)) + 1
    jf = 1j * np.maximum(f[:n], 1e-9)
    above = p[0] + p[3] * jf / s + p[4] * (jf / s) ** 2
    hp = 1.0 / (1.0 + low["a"] / jf + low["b"] / jf ** 2)
    flat = 1.0 / above
    whole = 1.0 / (above + p[1] * s / jf + p[2] * (s / jf) ** 2)
    whole[f[:n] < 1e-6] = 0.0
    view, env = H.copy(), H.copy()
    view[:n] = w[:n] * H[:n] + (1.0 - w[:n]) * whole
    if low["plain"]:
        jfa = 1j * np.maximum(f, 1e-9)
        env = env * (1.0 + low["a"] / jfa + low["b"] / jfa ** 2)
        env[:n] = w[:n] * env[:n] + (1.0 - w[:n]) * flat
    else:
        env[:n] = w[:n] * H[:n] + (1.0 - w[:n]) * whole
    return view, env


def _envelope(E: np.ndarray, f: np.ndarray, n: int) -> np.ndarray:
    """The envelope of the response with spectrum E (an rfft's bins, of n samples): see the module's step 5."""
    w = 1.0 - _half_erfc(np.clip((f - SPLIT_HZ[0]) / SPLIT_HZ[1], -5.0, 5.0))
    low = np.fft.irfft(E * (1.0 - w), n)
    one = np.zeros(n, dtype=np.complex128)
    one[:len(E)] = 2.0 * E * w
    one[0] *= 0.5
    if n % 2 == 0:
        one[n // 2] *= 0.5
    return np.abs(np.fft.ifft(one)) + np.abs(low)


def _split_weight(f: np.ndarray) -> np.ndarray:
    return 1.0 - _half_erfc(np.clip((f - SPLIT_HZ[0]) / SPLIT_HZ[1], -5.0, 5.0))


# ------------------------------------------------------------------------------------------------------- the times

def _outer(env: np.ndarray, fo: float, level: float, window: int, side: int,
           zones: Sequence[Tuple[float, float]] = ()) -> Tuple[Optional[float], bool]:
    """(the last instant, seconds from the peak, at which env (peak 1 at index 0, negative times at its end) is above
    `level` on one side (-1 before, 1 after) within `window` samples; whether it is the window's own end). None:
    above it nowhere on that side."""
    seg = env[1:window + 1] if side > 0 else env[-1:-window - 1:-1]
    on = seg > level
    if side < 0:
        for a, b in zones:                       # (seconds before the peak, the nearer first)
            on[max(0, int(math.floor(a * fo)) - 1):max(0, int(math.ceil(b * fo)))] = False
    i = np.flatnonzero(on)
    if not i.size:
        return None, False
    k = int(i[-1])
    if k >= window - 1:
        return window / fo, True
    y0, y1 = float(seg[k]), float(seg[k + 1])
    part = (y0 - level) / (y0 - y1) if y0 > level >= y1 else 0.0
    return (k + 1 + part) / fo, False


def own_times(lo: float, hi: float, fo: float, levels: Sequence[float]) -> Tuple[List[float], Dict[str, Any]]:
    """What this measurement gives a perfect wire: the ringing time at each level (either side alike) and the step
    figures. A device's time no longer than that is the measurement's own."""
    from qa403.response import ir_views
    n = _good(int(0.4 * fo))
    f = np.fft.rfftfreq(n, 1.0 / fo)
    H = _fall(f, lo, hi).astype(np.complex128)
    env = _envelope(H, f, n)
    env = env / env[0]
    out = []
    for lv in levels:
        t, _ = _outer(env, fo, 10.0 ** (lv / 20.0), n // 2 - 2, 1)
        out.append(float(t or 0.0))
    return out, ir_views(*_finer(np.fft.irfft(H, n), fo))[1]


def _finer(h: np.ndarray, fo: float) -> Tuple[np.ndarray, int]:
    """The response round time 0 (index 0), read VIEW_UP times finer by a band-limited interpolation: (it, its
    rate)."""
    k = min(len(h) // 2, _good(int(VIEW_CUT_S * fo)))
    seg = np.concatenate([h[:k], h[-k:]])
    S = np.fft.rfft(seg)
    n = len(seg) * VIEW_UP
    out = np.zeros(n // 2 + 1, dtype=np.complex128)
    out[:len(S)] = S
    return np.fft.irfft(out, n) * VIEW_UP, int(round(fo * VIEW_UP))


# ------------------------------------------------------------------------------------------------------- repeatability

TOLERANCE_LEAST_S = 2e-5       # no time is given closer than about one frame of the file


def tolerance_db(over_db: float) -> float:
    """How far the noise can move the envelope at a level `over_db` over the floor: the two added in step, dB. The floor
    is the most the noise reaches in the window, so this is a bound, not a typical error."""
    return 20.0 * math.log10(1.0 + 10.0 ** (-float(over_db) / 20.0))


def _within_s(env: np.ndarray, fo: float, t: float, level_db: float, floor_db: float, w_n: int, side: int, zones=()
              ) -> float:
    """How far a ringing time t may move for the noise: to where the envelope crosses the level moved by tolerance_db
    either way (upward alone where the lower one is under the floor). A steep envelope holds its time closely, a slow
    one does not: that is the filter's own, so the figure is made from the envelope read. Held by
    tests/test_dac_response_repeat.py."""
    d = tolerance_db(level_db - floor_db)
    up, _ = _outer(env, fo, 10.0 ** ((level_db + d) / 20.0), w_n, side, zones)
    tol = t - (up or 0.0)
    if level_db - d > floor_db:
        down, _ = _outer(env, fo, 10.0 ** ((level_db - d) / 20.0), w_n, side, zones)
        tol = max(tol, (down or 0.0) - t)
    return max(TOLERANCE_LEAST_S, tol)


# ------------------------------------------------------------------------------------------------------- the analysis

def _density(x: np.ndarray, fs: int) -> Tuple[np.ndarray, np.ndarray]:
    """The one-sided power density of a silence, V^2/Hz: Hann-windowed blocks overlapping by half."""
    n = min(len(x), 1 << int(math.floor(math.log2(max(256, min(len(x) / 4.0, 0.2 * fs))))))
    w = np.hanning(n + 1)[:n]
    x = x - np.mean(x)
    got = [np.abs(np.fft.rfft(w * x[i:i + n])) ** 2 for i in range(0, len(x) - n + 1, n // 2)]
    return np.fft.rfftfreq(n, 1.0 / fs), np.mean(got, axis=0) * 2.0 / (fs * float(np.sum(w * w)))


def analyse(left: np.ndarray, right: np.ndarray, fs: int, lay: _SR.Layout, played_from: float,
            levels: Sequence[float] = LEVELS_DEFAULT, channels: Sequence[str] = ("L", "R"),
            progress: Optional[Callable[[str], None]] = None) -> Response:
    """The response a recording holds, for the signal laid out by `lay`: played_from the signal's frame at the record's
    first. Refused "mark_missing" where a mark was not heard."""
    fs, rate = int(fs), int(lay.rate)
    levels = sorted({float(v) for v in levels}, reverse=True)
    mk = _MK.fit_marks(left, right, fs, rate, lay.start_mark, lay.end_mark, played_from)
    lo, hi = band(rate, fs)
    out = Response(layout=lay, marks=mk, band_hz=(lay.f1, lo, hi))
    if mk.slip:
        out.broken = _MK.slip_words(mk)
        out.kinds.append("slip")
        return out
    fs_g = _RS.grid_rate(rate, fs)
    m_g = fs_g // rate
    m_o = min(2, m_g)
    fo = float(m_o * rate)
    a0, b0 = lay.sweeps[0]
    pad = int(round((lay.window_s + PAD_S) * rate)) if lay.window_s >= _SR.GAP_LEAST_S else \
        int(round((_SR.GAP_LEAST_S + PAD_S) * rate))
    n_sw = b0 - a0
    n_y = _good(n_sw + 2 * pad)                                # frames of the DAC's rate, the sweep `pad` in
    kt = _RS.kernel_table(fs, fs_g)
    f_g = np.arange(n_y * m_o // 2 + 1) * (rate / float(n_y))
    cut = _fall(f_g, lo, hi)
    n_t = _good(n_y + n_sw + 2 * pad)
    n_h = n_t * m_o
    f = np.arange(n_h // 2 + 1) * (rate / float(n_t))
    stuffed = np.zeros(n_h)
    stuffed[: n_sw * m_o: m_o] = _SR.sweep_wave(lay) * 10.0 ** (lay.level_db / 20.0)
    X = np.fft.rfft(stuffed) * m_o
    del stuffed
    use = (f >= 0.5 * lay.f1) & (f < hi)
    own, out.own_step = own_times(lo, hi, fo, levels)
    data = {"L": np.asarray(left, dtype=np.float64), "R": np.asarray(right, dtype=np.float64)}
    q0, q1 = lay.silences[0]
    guard = int(0.05 * rate)
    kq = [int(round(float(v))) for v in mk.clock.capture_frame(np.array([(q0 + 2 * guard) / rate, (q1 - guard) / rate]))]
    names = [c for c in channels if c in data]
    top = {}
    for c in names:
        x = data[c]
        if progress is not None:
            progress(c)
        each = []
        for a, b in lay.sweeps:
            pos = _RS.positions(mk.clock, fs_g, (a - pad) / float(rate), n_y * m_g)
            y = _RS.resample(x, pos, kt)
            Y = np.fft.rfft(y - np.mean(y))[:len(cut)] * cut / m_g * m_o
            if len(Y) < len(cut):
                Y = np.concatenate([Y, np.zeros(len(cut) - len(Y))])
            each.append(np.fft.irfft(Y, n_y * m_o).astype(np.float32))
        mean = np.mean(np.stack(each), axis=0, dtype=np.float64) if len(each) > 1 else each[0].astype(np.float64)
        Y = np.fft.rfft(mean, n_h) * np.exp(2j * np.pi * f * pad / rate)
        H = np.zeros(len(f), dtype=np.complex128)
        H[use] = Y[use] / X[use]
        del Y
        top[c] = _one(c, H, f, fo, n_h, lay, x, fs, kq, X, use, lo, hi, levels, own, each, pad, m_o)
    if not top:
        return out
    # a channel the file drives and the DAC does not play (nothing connected) has no response of its own
    best = max(ch.peak_v for ch in top.values())
    out.channels = {c: ch for c, ch in top.items() if ch.peak_v > 1e-3 * best}
    bad = [d for ch in out.channels.values() for d in ch.dropouts]
    if bad:
        first = min(bad, key=lambda d: d["atS"])
        n = max(len(ch.dropouts) for ch in out.channels.values())
        out.broken = (f"{n} dropout{'s' * (n != 1)} during the sweep{'s' * (len(lay.sweeps) != 1)}, the first "
                      f"{_W.num(first['atS'], 's')} after the start mark")
        out.kinds.append("dropout")
        out.channels = {}
    return out


def _one(c, H, f, fo, n_h, lay, x, fs, kq, X, use, lo, hi, levels, own, each, pad, m_o) -> Channel:
    from qa403.response import ir_views
    w_n = max(2, int(round(lay.window_s * fo)))
    # the peak, between samples: time 0
    h = np.fft.irfft(H, n_h)
    k = int(np.argmax(np.abs(h)))
    near, _ = _finer(np.roll(h, -k), fo)
    span = 2 * VIEW_UP
    cand = np.concatenate([near[-span:], near[:span + 1]])
    j = int(np.argmax(np.abs(cand)))
    if 0 < j < len(cand) - 1:
        y0, y1, y2 = (abs(float(v)) for v in cand[j - 1:j + 2])
        d = 0.5 * (y0 - y2) / (y0 - 2.0 * y1 + y2) if (y0 - 2.0 * y1 + y2) != 0 else 0.0
    else:
        d = 0.0
    t0 = ((k if k <= n_h // 2 else k - n_h) + (j - span + d) / VIEW_UP) / fo
    sign = 1.0 if float(cand[j]) >= 0 else -1.0
    H = H * np.exp(2j * np.pi * f * t0) * sign
    low = _low_end(H, f, lay.f1)
    view, flat = _filled(H, f, lay.f1, low)
    env = _envelope(flat, f, n_h)
    peak = float(env[0])
    env /= peak
    # the noise, through the same division [step 6]
    fd, S = _density(x[max(0, kq[0]):kq[1]], fs)
    part = np.zeros(len(f))
    part[use] = np.interp(f[use], fd, S) * (0.5 * fo) * (_fall(f[use], lo, hi) / np.maximum(np.abs(X[use]), 1e-300)) ** 2
    part[f < LOW_FROM * lay.f1] = 0.0
    ws = _split_weight(f)
    var = float(2.0 / n_h * np.sum(part * (2.0 * ws ** 2 + (1.0 - ws) ** 2)))
    # (what a sample at fo holds of a density S is S fo / 2; the averaged sweeps hold it over their number)
    n_sweeps = len(each)
    rms = math.sqrt(var / n_sweeps) / peak
    many = max(1.0, 2.0 * lay.window_s * (hi + lo) / 2.0)
    noise_db = _db(rms)
    floor_db = noise_db + 10.0 * math.log10(max(1.0, math.log(many / FLOOR_ODDS)))
    # the harmonics' copies [step 7]
    echoes, zones = _echoes(env, fo, lay, floor_db, n_h)
    times = []
    for lv, o in zip(levels, own):
        t = Times(level_db=lv, before_s=None, after_s=None, over_floor_db=lv - floor_db, own_before_s=o, own_after_s=o)
        if lv <= floor_db:
            t.before_why = t.after_why = BELOW_FLOOR
        else:
            a = 10.0 ** (lv / 20.0)
            t.before_s, over_b = _outer(env, fo, a, w_n, -1, zones)
            t.after_s, over_a = _outer(env, fo, a, w_n, 1)
            t.before_s, t.after_s = t.before_s or 0.0, t.after_s or 0.0
            t.before_own = bool(t.before_s <= 1.25 * o)
            t.after_own = bool(t.after_s <= 1.25 * o)
            t.before_echo = any(abs(t.before_s - z[0]) < 2.0 / fo + 1e-4 for z in zones)
            t.before_tol_s = _within_s(env, fo, t.before_s, lv, floor_db, w_n, -1, zones)
            t.after_tol_s = _within_s(env, fo, t.after_s, lv, floor_db, w_n, 1)
            if over_b:
                t.before_s, t.before_tol_s, t.before_why = None, None, BEYOND_WINDOW
            if over_a:
                t.after_s, t.after_tol_s, t.after_why = None, None, BEYOND_WINDOW
        times.append(t)
    views, step = ir_views(*_finer(np.fft.irfft(view, n_h), fo))
    got = Channel(channel=c, peak_s=t0, peak_v=peak * m_o, inverted=sign < 0, floor_db=floor_db, noise_db=noise_db,
                  lowered_db=10.0 * math.log10(n_sweeps), times=times, echoes=echoes, trace=_trace(env, fo, w_n),
                  trace_even=_trace(env, fo, w_n, even=True), views=views, step=step, low={"cornerHz": low["cornerHz"], "plain": low["plain"], "error": low["error"]})
    got.dropouts = _dropouts(each, view, f, X, t0 * 1.0, sign, fo, n_h, lay, pad, m_o)
    return got


def _echoes(env: np.ndarray, fo: float, lay: _SR.Layout, floor_db: float, n_h: int
            ) -> Tuple[List[Dict[str, Any]], List[Tuple[float, float]]]:
    """The harmonics' copies above the floor, to the last order that stands over it (two in a row under it end the
    search), and the stretches (seconds before the peak) they take up."""
    out, zones, missed = [], [], 0
    most = n_h - int(round((lay.sweep_s + 0.1) * fo))
    for order in range(2, ORDERS_MOST + 1):
        at = _SR.echo_lead(lay.sweep_s, order, lay.f1, lay.f2)
        i, r = int(round(at * fo)), int(ECHO_NEAR_S * fo)
        if at >= 0.9 * lay.sweep_s or i + r >= most:
            break
        seg = env[n_h - i - r:n_h - i + r + 1]
        level = _db(float(np.max(seg)))
        if level <= floor_db:
            missed += 1
            if missed >= 2:
                break
            continue
        missed = 0
        # it is a copy of the response: over the floor for as long as the response is over (floor - level)
        under = 10.0 ** ((floor_db - level) / 20.0)
        # (nearer the peak than half the copy's own lead it is the response, not the copy, that is read)
        reach = max(2, int(0.5 * i))
        pre, _ = _outer(env, fo, under, reach, -1)
        post, _ = _outer(env, fo, under, reach, 1)
        far, nearer = at + max(ECHO_LEAST_S, pre or 0.0), at - max(ECHO_LEAST_S, post or 0.0)
        zones.append((max(0.0, nearer), far))
        out.append({"order": order, "atMs": _ms(at), "levelDb": _r(level, 1), "inWindow": bool(nearer < lay.window_s),
                    "fromMs": _ms(max(0.0, nearer)), "toMs": _ms(far)})
    return out, zones


def _dropouts(each, view, f, X, t0, sign, fo, n_h, lay, pad, m_o) -> List[Dict[str, Any]]:
    """Where a sweep's recording departs from what the response says it should be: each recording against the sweep
    through the averaged response, cut to the window. A stretch lost, silent or repeated with its timing held stands
    out of its neighbours there; distortion does not, since it is as large beside it."""
    keep = int(max(lay.window_s, PREDICT_LEAST_S) * fo)
    h = np.fft.irfft(view, n_h)
    ramp = max(1, keep // 8)
    w = np.zeros(n_h)
    w[:keep - ramp] = 1.0
    w[keep - ramp:keep] = 0.5 + 0.5 * np.cos(np.pi * (np.arange(ramp) + 0.5) / ramp)
    w[1:] = np.maximum(w[1:], w[:0:-1])
    made = np.fft.irfft(np.fft.rfft(h * w) * X * np.exp(-2j * np.pi * f * (t0 + pad * m_o / fo)) * sign, n_h)
    n_sw = int(round(lay.sweep_s * fo))
    a = pad * m_o
    ref = made[a:a + n_sw]
    size = math.sqrt(float(np.mean(ref * ref))) or 1e-300
    hop = max(1, int(round(DROP_BLOCK_S * fo)))
    skip = int(round(4.0 / lay.f1 * fo / hop)) + 1
    out = []
    for i, y in enumerate(each):
        d = np.asarray(y[a:a + n_sw], dtype=np.float64) - ref
        n = len(d) // hop
        b = np.sqrt(np.mean(d[:n * hop].reshape(n, hop) ** 2, axis=1)) / size
        r = 20
        idx = np.clip(np.arange(n)[:, None] + np.arange(-r, r + 1)[None, :], 0, n - 1)
        med = np.median(b[idx], axis=1)
        hit = np.flatnonzero((b > 10.0 ** (DROP_OVER_DB / 20.0)) & (b > DROP_TIMES * med))
        hit = hit[(hit >= skip) & (hit < n - 2)]
        last = None
        for k in hit:
            if last is None or k - last > 4:
                at = lay.sweeps[i][0] / lay.rate + k * hop / fo - lay.start_mark[0] / lay.rate
                out.append({"sweep": i + 1, "atS": float(at), "departsDb": _r(_db(b[k]), 1)})
            last = k
    return out


def _trace(env: np.ndarray, fo: float, w_n: int, even: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """The envelope for a graph, either side of the peak: the highest value in each of TRACE_POINTS steps of time,
    even in the logarithm of the time from the peak, or `even` in the time itself."""
    edges = np.unique(np.round((np.linspace if even else np.geomspace)(1.0, w_n + 1, TRACE_POINTS)).astype(int))
    after = env[1:w_n + 1]
    before = env[-1:-w_n - 1:-1]
    out_t, out_y = [], []
    for seg, s in ((before, -1.0), (after, 1.0)):
        i = edges[:-1] - 1
        i = i[i < len(seg)]
        top = np.maximum.reduceat(seg, i)
        out_t.append(s * (i + 1) / fo)
        out_y.append(20.0 * np.log10(np.maximum(top, 1e-15)))
    return (np.concatenate([out_t[0][::-1], [0.0], out_t[1]]), np.concatenate([out_y[0][::-1], [0.0], out_y[1]]))
