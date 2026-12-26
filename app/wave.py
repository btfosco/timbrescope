"""Square and triangle waves: how a device handles edges and ramps, read off one averaged period.

The stimulus is band-limited on purpose: its odd harmonics roll off as a Gaussian, -3 dB at EDGE_FRACTION of the
sample rate, so its edges don't ring and any overshoot or ringing on the way back is the device's (and the analyzer's
anti-alias filter's, which is why the stimulus's own rise time is reported beside the device's). The frequency is
bin-centred, so the block holds a whole number of periods and repeats exactly: the device's periodic response is the
set of harmonic bins of the recording, averaged over blocks and resynthesised as one period at fine resolution, which
also reduces everything that isn't locked to the generator (noise, and hum: a mains component within a bin of an odd
harmonic is reduced only by its phase drift between blocks, so the result warns of a square whose harmonics sit on the
mains' multiples).

Square: rise and fall times (10-90 %), overshoot and undershoot against the flat top's own line, ringing (frequency
and settling to 1 %), tilt (the flat top's sag over a half period: a low-frequency corner near tilt x f / pi), and the
fastest slope (slew). Triangle: linearity of each ramp, rise against fall, and flat tops (clipping or slew limiting).
Levels are peak-to-peak volts: the ceiling is a peak, 2.83 V peak to peak at 0 dBV."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from qa403 import signals
from qa403 import sweep as SW
from qa403.acquisitions import acquiring, replaced

from . import engine as E
from . import headline as HL
from .settings import CEILING_DBV, ceiling, wiring

EDGE_FRACTION = 0.15            # the stimulus's Gaussian roll-off: -3 dB at 0.15 x the sample rate
MIN_HARMONIC = 9                # a square needs its 9th harmonic below 0.45 x the rate to look like one
PERIOD_POINTS = 4096            # the period as the graph shows it
OVERSAMPLE = 8                  # the period is read at 8 points per sample period (at least PERIOD_POINTS) ...
MAX_POINTS = 1 << 17            # ... up to this many
EDGE_POINTS = 1500              # an edge view's points
TILT_MIN_HALF = 10              # tilt is read only when a half period is at least this many stimulus rise times
CEILING_VPP = 2 * math.sqrt(2) * 10 ** (CEILING_DBV / 20)
RING_FLOOR = 0.005              # ringing smaller than this fraction of the step isn't counted
SETTLE = 0.01                   # settled: within 1 % of the step
TILT_MEANINGFUL = 0.002         # a tilt under 0.2 % is the stimulus's own ripple: no low-frequency corner from it
RISE_FIT = 0.1                  # a rising top is fitted as an exponential only where that misses it by under this
                                # fraction of the line's squared miss
RISE_GRID = 0.1                 # a rising top's time constant is looked for down to this fraction of the half period
RISE_RUNUP = 2.0                # ... fitted only up to this many times the step over its steepest slope before the next edge
RISE_NOISE = 3.0                # ... and only where it is still rising at the next edge by more than this many times
                                # the fit's rms miss (the noise and ripple it can't explain)
FLAT_EXCESS = 2.0               # a triangle's peaks flat for this many % of the period more than the stimulus's
OVERSHOOT_BUDGET = 0.30         # the input-peak guard allows a square's overshoot of this share of its step over the flat top:
                                # the step is twice the flat top, so the peak allowed is the flat top x (1 + 2 x this), 1.6;
                                # a triangle has no step and no allowance: its own peak is held to the line
PROBE_FRACTION = 0.25           # with the gain unknown, the level is probed at this fraction of itself on the top range first
CAME_BACK = 100.0               # the fundamental's bin this many times the noise's power beside it (20 dB) or the channel
                                # reads no wave: noise alone essentially never passes, and every figure read from it was noise
LEAK_DB = 80.0                  # ... and its fundamental no more than this many dB under the stimulus's, or what it reads is
                                # leakage, not the device's output (an open input beside a live one read -106 dB of crosstalk
                                # as a triangle of 'linearity error 35 %')
LEAK_OTHER_DB = 40.0            # ... nor this many dB under the other played channel's (60 dB of crosstalk read as a wave)


def max_freq(fs: int) -> float:
    return 0.45 * fs / MIN_HARMONIC


def _gauss(f: np.ndarray, fs: int) -> np.ndarray:
    f3 = EDGE_FRACTION * fs
    return np.exp(-(math.log(2) / 2) * (f / f3) ** 2)


def stimulus_block(shape: str, k: int, n: int, fs: int, amp: float) -> np.ndarray:
    """One n-frame block (k periods) of the band-limited square or triangle, `amp` volts peak between its samples too;
    it repeats every n."""
    spec = np.zeros(n // 2 + 1, dtype=complex)
    f0 = k * fs / n
    for h in range(1, (n // 2) // k + 1, 2):
        if h * f0 >= 0.49 * fs:
            break
        a = 4 / (math.pi * h) if shape == "Square" else 8 / (math.pi ** 2 * h * h) * (-1) ** ((h - 1) // 2)
        spec[h * k] = -1j * a * amp * n / 2 * _gauss(np.array(h * f0), fs)
    x = np.fft.irfft(spec, n)
    peak = signals.true_peak_of(x)                                   # the block repeats: its peak between samples
    return x * (amp / peak) if peak > 0 else x                      # exactly `amp` peak, whatever the rounding


def _harmonics(x: np.ndarray, k: int) -> np.ndarray:
    """The complex amplitudes (volts peak) of every harmonic of the block's k-period tone, h = 1, 2 ..."""
    n = len(x)
    X = np.fft.rfft(x - x.mean())
    hs = np.arange(1, (n // 2) // k + 1)
    return X[hs * k] * 2 / n


def _came_back(blocks: np.ndarray, k: int) -> bool:
    """Whether the wave came back on a channel: its fundamental's bin (k) over CAME_BACK times the noise beside it,
    each a power averaged over the blocks (the noise: the median bin from k/2 to 3k/2 but the fundamental's own three;
    when k is small, the 11 bins above it that aren't the wave's odd harmonics)."""
    p_k, noise = 0.0, 0.0
    for b in blocks:
        X = np.abs(np.fft.rfft(np.asarray(b, dtype=float) - float(np.mean(b)))) ** 2
        # with few periods in the block the bins above the fundamental hold the wave's own odd harmonics (at one period,
        # 3 to 13 were six of the eleven, and a square through a high-pass at its frequency read as nothing): those are
        # left out, the next eleven bins taken instead
        j = (np.array([i for i in range(k + 2, k + 2 + 40 * k) if not (i % k == 0 and (i // k) % 2 == 1)][:11]) if k < 6
             else np.array([i for i in range(max(2, k // 2), k + k // 2 + 1) if abs(i - k) > 1]))
        j = j[j < len(X)]
        p_k += float(X[k])
        noise += float(np.median(X[j])) if j.size else 0.0
    return p_k > CAME_BACK * noise


def _period(A: np.ndarray, points: int = PERIOD_POINTS) -> np.ndarray:
    """One period from its harmonics, at `points` points."""
    spec = np.zeros(points // 2 + 1, dtype=complex)
    m = min(len(A), points // 2 - 1)
    spec[1:m + 1] = A[:m] * points / 2                # a cos(2 pi h t / T + phi) <- A_h = a e^(i phi)
    return np.fft.irfft(spec, points)


def _cross(y: np.ndarray, level: float, start: int, step: int, limit: Optional[int] = None) -> Optional[float]:
    """Where y crosses `level`, walking from `start` by `step` (+1 or -1), as a fractional index; None if it doesn't
    within a half period, or within `limit` samples when that is given."""
    n = len(y)
    i = start + step * np.arange((n // 2 if limit is None else min(n // 2, max(1, int(limit)))) + 1)
    v = y[i % n] - level
    hit = np.flatnonzero(v[:-1] * v[1:] <= 0)
    for j in hit:
        a, b = v[j], v[j + 1]
        if a != b:
            return float(i[j] + step * (-a) / (b - a))
    return None


def _edge_time(y, lo, hi, centre, rising, window: Optional[int] = None) -> Optional[float]:
    """10-90 % time of the edge through `centre` (an index), in samples. `lo` and `hi` are the levels at the edge
    itself (a drooping top's level where the edge leaves or meets it, not its middle: read against the middle, a top
    that sags past the 10 % or 90 % level was read as the edge, 6.9 ms for a 47 us edge); each crossing is looked for
    within `window` samples of the centre, and None (a dash) when it isn't there."""
    amp = hi - lo
    if not amp > 0:
        return None
    a = _cross(y, lo + (0.1 if rising else 0.9) * amp, int(centre), -1, window)
    b = _cross(y, lo + (0.9 if rising else 0.1) * amp, int(centre), +1, window)
    if a is None or b is None:
        return None
    return b - a


FIT_END = 0.9                   # the flat top's line is fitted up to this fraction of the half period ...
FIT_FROM = 0.3                  # ... from this one, or from where the output has settled if that is later
FIT_LEAST = 0.2                 # ... keeping at least this much of the half period to fit over


def corner_from_tilt(tilt: float, f: float) -> float:
    """A first-order low corner from the tilt of a square at f: the sag is an exponential, not the straight line the
    tilt is read from, so pi fL / f understates it a little; this inversion matches the line fit to under 0.4 % at
    practical tilts (several corners at once read about their sum). analyse reports this for every channel, the
    stimulus's own tilt taken off first."""
    return f / math.pi * tilt / (1.0 - 0.1 * tilt)


def exp_fit(tt: np.ndarray, yy: np.ndarray, half: int, sign: int = 1) -> Optional[Tuple[float, float, float]]:
    """(A, c, tau in samples) of c + A exp(-(t - t0) / tau) through the flat top's points: tau from a grid, A and c by
    least squares at each. A drooping top is an exponential (a coupling capacitor discharging), and read against a
    straight line its convex curve showed as overshoot (5.6 % for a 5 Hz corner under a 20 Hz square). `sign` is the
    sign A must have: +1 for a droop, -1 for a top that rises towards a higher level (a bass shelf's boost is one);
    None when the best fit has the other sign."""
    tt = np.asarray(tt, dtype=float)
    yy = np.asarray(yy, dtype=float)
    if len(tt) < 8:
        return None
    def at(tau):
        e = np.exp(-(tt - tt[0]) / tau)
        B = np.stack([e, np.ones_like(e)], axis=1)
        coef, *_ = np.linalg.lstsq(B, yy, rcond=None)
        return float(coef[0]), float(coef[1]), float(tau), float(np.sum((yy - B @ coef) ** 2))
    # a droop: slower than the half period (faster is ringing or settling); a rise may be faster (a bass shelf's corner
    # near the square's frequency rises with a time constant of a third of the half period)
    grid = np.geomspace((0.5 if sign > 0 else RISE_GRID) * half, 400 * half, 64)
    best = min((at(tau) for tau in grid), key=lambda b: b[3])
    for _ in range(3):                                      # then finer, about the best
        step = (grid[1] / grid[0]) ** (1 / 8)
        grid = best[2] * step ** np.arange(-8, 9)
        best = min((at(tau) for tau in grid), key=lambda b: b[3])
    if best[0] * sign <= 0:
        return None                                         # not a droop (or, with sign -1, not a rise)
    return best[:3]


def analyse_square(y: np.ndarray, T: float) -> dict:
    """Metrics of one period y (rolled so its rising edge is at an eighth of the way in), T seconds long. The flat top's
    line is fitted from where the output has settled (within SETTLE of it) to FIT_END of the half period, and
    overshoot, ringing and settling are read over the whole half period against it; an output still outside SETTLE
    when the next edge comes is reported unsettled (settleUs None, settleBeyondUs the half period), and its tilt is not
    read."""
    M = len(y)
    dt = T / M
    e1, e2 = M // 8, M // 8 + M // 2                   # the rising and falling edges
    half = M // 2
    t = np.arange(M)

    def fit(start: float):
        hi_seg = np.arange(e1 + int(start * half), e1 + int(FIT_END * half))
        lo_seg = np.arange(e2 + int(start * half), e2 + int(FIT_END * half)) % M
        p_hi = np.polyfit(t[hi_seg], y[hi_seg], 1)
        lo_t = np.where(lo_seg < e1, lo_seg + M, lo_seg)
        p_lo = np.polyfit(lo_t, y[lo_seg], 1)
        return p_hi, p_lo

    def tops(p_hi, p_lo):
        top, bottom = np.polyval(p_hi, e1 + half / 2), np.polyval(p_lo, e2 + half / 2)
        return top, bottom, top - bottom

    p_hi, p_lo = fit(FIT_FROM)
    top, bottom, amp = tops(p_hi, p_lo)
    # 'vpp' is the period's own peak to peak, as a scope reads it; 'stepV' the step between the flat tops at their middles
    # (the level the gain is read from): on a sagging top the two differ, and the row named peak to peak held the step
    # (0.451 V for a 0.719 V peak to peak through a 3 Hz corner under a 10 Hz square)
    vpp = float(y.max() - y.min())
    out = {"vpp": vpp, "stepV": float(amp)}
    if not amp > 0:
        return out
    # the whole half period after the rising edge, short of the next edge's own run-up (an edge is band-limited, so it
    # starts about a rise time before its centre)
    EDGE_WINDOW = int(0.4 * half)                      # an edge's 10 and 90 % crossings are looked for this near its centre
    steep = float(np.max(np.abs(np.diff(np.concatenate([y, y[:1]])))))   # steepest step between points: an edge is about the step over it wide

    def curves(p_hi, p_lo, amp, start, rise_ok=True):
        """The flat tops as functions of time, (top(t), bottom(t)) with the bottom's t unwrapped as lo_t: their lines,
        or, where the line's tilt says the tops droop or rise, the exponentials fitted to them from `start` (a coupling
        capacitor's sag is one, a bass shelf's rise another: past the fitted part the line drifts off it by more than
        SETTLE at a large tilt, so the top read as unsettled, and an edge's levels taken off the line came out a few %
        short, or for a rising top so far over that the rise itself was read as the edge). The third item says whether
        they are a rising top's exponentials (never with `rise_ok` False)."""
        line = (lambda tt: np.polyval(p_hi, tt), lambda tt: np.polyval(p_lo, tt), False)
        tilt = (p_lo[0] - p_hi[0]) * half / amp
        if abs(tilt) < TILT_MEANINGFUL or (tilt < 0 and not rise_ok):
            return line
        sign = 1 if tilt > 0 else -1
        end = FIT_END
        if sign < 0:
            # a rising top is fitted short of the next edge's run-up (a band-limited edge starts a few of its own widths
            # before its centre): at 1 kHz on 48 kHz it reaches into the last tenth of the half period, and pulled down
            # there the exponential's time constant came out 10 % short, so carried back it lay under the wave at the
            # edge and its gap read as overshoot (1.6 % on a monotone step), or the rise was refused and the top's own
            # rise read as the edge (169 us for 45 us)
            end = min(FIT_END, 1.0 - RISE_RUNUP * amp / max(steep, 1e-300) / half)
            if end - start < FIT_LEAST:
                return line
        hs = np.arange(e1 + int(start * half), e1 + int(end * half))
        ls = np.arange(e2 + int(start * half), e2 + int(end * half))
        fh = exp_fit(hs, y[hs], half, sign)
        fl_ = exp_fit(ls, -y[ls % M], half, sign)               # the bottom mirrors the top: fitted upside down
        if fh is None or fl_ is None:
            return line
        c = (lambda tt: fh[1] + fh[0] * np.exp(-(np.asarray(tt, dtype=float) - hs[0]) / fh[2]),
             lambda tt: -(fl_[1] + fl_[0] * np.exp(-(np.asarray(tt, dtype=float) - ls[0]) / fl_[2])), sign < 0)
        if sign < 0:
            # a rise is taken as one only where the exponential follows the top far closer than the line does: ringing
            # left in the fitted part tilts the line too, and an exponential fitted to its tail, carried back to the
            # edge, misplaced the edge's level (114 % overshoot read for 61 %)
            def miss(k):
                return np.sum((y[hs] - k[0](hs)) ** 2) + np.sum((y[ls % M] - k[1](ls)) ** 2)
            if not miss(c) < RISE_FIT * miss(line):
                return line
            # ... and only where the top is still rising at the next edge by more than the fit's own miss explains, with
            # a time constant inside exp_fit's grid: a top that has settled by then (a slow low-pass, a fast bass shelf)
            # is followed in its tail by an exponential that, carried back to the edge, lies far under the real top
            # (a 50 Hz low-pass under a 10 Hz square read a 4.3 ms rise for 7.0 ms); its level is the settled one
            noise = RISE_NOISE * math.sqrt(miss(c) / (len(hs) + len(ls)))
            left = min(abs(fh[0]) * math.exp(-(e1 + half - hs[0]) / fh[2]), abs(fl_[0]) * math.exp(-(e2 + half - ls[0]) / fl_[2]))
            if not (left > noise and min(fh[2], fl_[2]) >= RISE_GRID * half):
                return line
        return c

    def edge_levels(c, rising):
        """The tops where an edge leaves and meets them, (lo, hi): a drooping or rising top's level at the edge, not its middle."""
        at = e1 if rising else e2
        return float(c[1](at + M if rising else at)), float(c[0](at))

    # a rising top's exponential is kept only where the top judged against it settles and its edge is found: carried
    # back over a time constant near the edge's own (a bass shelf near a 1 kHz square's frequency) it fell below the
    # wave by the edge and read 4.4 % overshoot on a step that has none, and unsettled; the line is used instead
    first = (p_hi, p_lo, top, bottom, amp)
    for rise_ok in (True, False):
        p_hi, p_lo, top, bottom, amp = first
        c = curves(p_hi, p_lo, amp, FIT_FROM, rise_ok)
        rise0 = _edge_time(y, *edge_levels(c, True), e1, True, EDGE_WINDOW)
        rising = c[2] and rise0 is not None
        rise0 = rise0 or int(0.02 * half)
        margin = int(min(0.25 * half, 2 * rise0))
        whole = np.arange(e1, e1 + half - margin)
        whole_lo = np.arange(e2, e2 + half - margin) % M
        lo_x = np.where(whole_lo < e1, whole_lo + M, whole_lo)

        def deviation(c):
            return y[whole] - c[0](whole), c[1](lo_x) - y[whole_lo]

        def settled_from(dev, amp):
            """The fraction of the half period after which the deviation stays within SETTLE of the line (1 when it never does)."""
            big = np.flatnonzero(np.abs(dev) > SETTLE * amp)
            return (whole[big[-1]] + 1 - e1) / half if big.size else 0.0

        dev_hi, dev_lo = deviation(c)
        at = max(settled_from(dev_hi, amp), settled_from(dev_lo, amp))
        if FIT_FROM < at <= FIT_END - FIT_LEAST:           # settled later than the fit began: fit again from there
            p_hi, p_lo = fit(at)
            top, bottom, amp = tops(p_hi, p_lo)
            c = curves(p_hi, p_lo, amp, at, rise_ok)
            rising = rising or c[2]
            dev_hi, dev_lo = deviation(c)
            at = max(settled_from(dev_hi, amp), settled_from(dev_lo, amp))
        settled = bool(at <= FIT_END - FIT_LEAST)
        if not (c[2] or rising) or (settled and rising):
            break
    window = int(min(EDGE_WINDOW, max(20 * rise0, 8)))
    lv_r, lv_f = edge_levels(c, True), edge_levels(c, False)
    rise = _edge_time(y, *lv_r, e1, True, window)
    fall = _edge_time(y, *lv_f, e2, False, window)
    # what follows an edge is a share of that edge's own step, between the tops where it leaves and meets them: against
    # the step at the tops' middles, smaller under a sag, a 15 kHz resonance's 9.6 % overshoot read 11.3 % and its
    # settling 153 us for 113 under a 20 Hz corner, and the stimulus's own edge 'settled' 16 us late
    step_r = lv_r[1] - lv_r[0] if lv_r[1] - lv_r[0] > 0 else amp
    step_f = lv_f[1] - lv_f[0] if lv_f[1] - lv_f[0] > 0 else amp
    # Overshoot: the largest excursion past the flat top's own line (so tilt doesn't count), anywhere in the half period
    k = int(np.argmax(dev_hi))
    over = max(0.0, float(dev_hi[k]) / step_r)
    under = max(0.0, float(dev_lo.max()) / step_f)
    # Ringing: extrema of the deviation after the overshoot's peak, while they stay above the floor
    ring_hz, settle = None, None
    d = dev_hi[k:]
    ext = [i for i in range(1, len(d) - 1) if (d[i] - d[i - 1]) * (d[i + 1] - d[i]) < 0 and abs(d[i]) > RING_FLOOR * step_r]
    # a ring crosses its settled level: its extrema alternate about the top's curve; bumps all on one side (a sag's
    # curve against a line, ripple riding on it) are not ringing
    if len(ext) >= 2 and any(d[i] * d[j] < 0 for i, j in zip(ext, ext[1:])):
        ring_hz = 1.0 / (2 * float(np.mean(np.diff(ext))) * dt)
    mid = _cross(y, (lv_r[0] + lv_r[1]) / 2, e1 - half // 4, +1)
    big = np.flatnonzero(np.abs(dev_hi) > SETTLE * step_r)
    if settled and mid is not None and big.size:
        settle = max(0.0, (whole[big[-1]] - mid) * dt)
    elif settled and mid is not None:
        settle = 0.0
    # Tilt, as on a scope: each flat top's sag over its half period against its height above the middle (half the
    # step), positive when it droops; only from a settled top. A first-order low corner fL tilts it by about pi fL / f.
    tilt = (-(p_hi[0] * half) + p_lo[0] * half) / amp if settled else None
    corner = None
    if tilt is not None and tilt >= TILT_MEANINGFUL:
        # a drooping top is an exponential: fitted as one on each top, the overshoot is read against that curve (a
        # straight line left its convex sag as 'overshoot') and the corner comes from its time constant (several low
        # corners at once read about their sum)
        start = at if at > FIT_FROM else FIT_FROM
        hi_seg = np.arange(e1 + int(start * half), e1 + int(FIT_END * half))
        lo_seg = np.arange(e2 + int(start * half), e2 + int(FIT_END * half))
        fh = exp_fit(hi_seg, y[hi_seg], half)
        fl_ = exp_fit(lo_seg, -y[lo_seg % M], half)             # the bottom droops upward: fitted upside down
        if fh is not None and fl_ is not None and fh[2] > 0 and fl_[2] > 0:
            tau = 0.5 * (fh[2] + fl_[2]) * dt                        # seconds
            corner = 1.0 / (2 * math.pi * tau)
            model_hi = fh[1] + fh[0] * np.exp(-(whole - hi_seg[0]) / fh[2])
            model_lo = -(fl_[1] + fl_[0] * np.exp(-(lo_x - lo_seg[0]) / fl_[2]))
            over = max(0.0, float(np.max(y[whole] - model_hi)) / step_r)
            under = max(0.0, float(np.max(model_lo - y[whole_lo])) / step_f)
        else:
            corner = corner_from_tilt(tilt, 1.0 / T)
    slew = float(np.max(np.abs(np.diff(np.concatenate([y, y[:1]]))))) / dt
    d = np.diff(np.concatenate([y, y[:1]])) / dt
    return {"slewRiseVus": float(np.max(d)) / 1e6, "slewFallVus": float(np.max(-d)) / 1e6, "vpp": vpp, "stepV": float(amp), "riseUs": None if rise is None else rise * dt * 1e6, "fallUs": None if fall is None else fall * dt * 1e6,
            "overshootPct": 100 * over, "undershootPct": 100 * under, "ringKhz": None if ring_hz is None else ring_hz / 1000,
            "settleUs": None if settle is None else settle * 1e6, "settleBeyondUs": None if settled else half * dt * 1e6,
            "settled": bool(settled), "fitFrom": float(at if at > FIT_FROM else FIT_FROM),
            "tiltPct": None if tilt is None else 100 * tilt, "topRises": None if tilt is None else bool(tilt < -TILT_MEANINGFUL),
            "lfCornerHz": corner if tilt is not None and T > 0 and tilt >= TILT_MEANINGFUL else None,
            "slewVus": slew / 1e6}


def analyse_triangle(y: np.ndarray, T: float) -> dict:
    M = len(y)
    i_lo, i_hi = int(np.argmin(y)), int(np.argmax(y))
    top, bottom = float(y[i_hi]), float(y[i_lo])
    amp = top - bottom
    if not amp > 0:
        return {"vpp": float(amp)}
    up = (i_hi - i_lo) % M
    down = M - up

    def ramp_error(a, length):
        idx = (a + np.arange(int(0.1 * length), int(0.9 * length))) % M
        tt = np.arange(len(idx))
        p = np.polyfit(tt, y[idx], 1)
        return float(np.max(np.abs(y[idx] - np.polyval(p, tt)))) / amp
    lin = max(ramp_error(i_lo, up), ramp_error(i_hi, down))
    flat = float(np.mean((y > top - 0.005 * amp) | (y < bottom + 0.005 * amp)))
    slew = float(np.max(np.abs(np.diff(np.concatenate([y, y[:1]]))))) / (T / M)
    d = np.diff(np.concatenate([y, y[:1]])) / (T / M)
    return {"slewRiseVus": float(np.max(d)) / 1e6, "slewFallVus": float(np.max(-d)) / 1e6, "vpp": amp, "linearityPct": 100 * lin, "symmetryPct": 100 * (up - down) / M, "flatPct": 100 * flat,
            "slewVus": slew / 1e6}


def _points(T: float, fs: int) -> int:
    want = max(PERIOD_POINTS, int(OVERSAMPLE * T * fs))
    return min(MAX_POINTS, 1 << int(math.ceil(math.log2(want))))


def _decimate(y: np.ndarray, points: int) -> np.ndarray:
    return y[:: max(1, len(y) // points)][:points]


def _edge_window(y: np.ndarray, centre: int, T: float, rise_s: Optional[float]) -> Tuple[int, int]:
    """The samples around an edge worth showing: a few rise times before it, enough after for ringing to die out."""
    M = len(y)
    r = rise_s or T / 50
    before = min(T / 8, max(5 * r, 50e-6))
    after = min(3 * T / 8, max(40 * r, 400e-6))
    return int(centre - before / T * M), int(centre + after / T * M)


def _edge(y: np.ndarray, stim: np.ndarray, a: int, b: int, T: float) -> dict:
    M = len(y)
    idx = np.arange(a, b) % M
    step = max(1, len(idx) // EDGE_POINTS)
    idx = idx[::step]
    dt = T / M * step
    return {"t0Us": a * T / M * 1e6, "dtUs": dt * 1e6, "y": [E.num(v, 6) for v in y[idx]], "stim": [E.num(v, 6) for v in stim[idx]]}


def _roll_to_edge(y: np.ndarray, shape: str) -> int:
    """How far to roll y so the rising edge (square: where it crosses its middle, or its steepest rise where that
    crossing isn't on the edge) or the minimum (triangle) sits an eighth of the way in."""
    M = len(y)
    if shape == "Triangle":
        return M // 8 - int(np.argmin(y))
    mid = (y.max() + y.min()) / 2
    s = np.sign(y - mid)
    ups = np.flatnonzero((s[:-1] < 0) & (s[1:] >= 0))
    i = int(ups[0]) if ups.size else 0
    d = np.diff(np.concatenate([y, y[:1]]))
    if d[i] < 0.5 * d.max():
        # the middle is crossed after the edge, as the top rises on towards a level well past where the edge left it
        # (a bass shelf's boost): the edge is the wave's steepest rise, when that comes in the quarter period before
        # and the wave rises on from it to the crossing without falling back (ringing does, and is left where it is)
        j = np.arange(i - M // 4, i + 1) % M
        k = int(np.argmax(d[j]))
        on = y[j[k:]]
        if d[j[k]] >= 0.9 * d.max() and np.min(on - np.maximum.accumulate(on)) > -0.02 * (y.max() - y.min()):
            i = int(j[k])
    return M // 8 - i


def rms_of(shape: str, vpp: float) -> float:
    """The RMS of a square (half its peak to peak) or a triangle (its peak over the square root of 3) of vpp."""
    return vpp / 2 if shape == "Square" else vpp / (2 * math.sqrt(3))


def parts_problem(s: dict) -> Optional[str]:
    """Why a wave set in output volts is refused before anything plays because of the bench's parts: its RMS at the
    device's output above what the load's rating or a divider before the inputs allows (E.parts_limit); None where it
    isn't, or where the level is the generator's own (a run at it is checked after: E.parts_checks)."""
    g = s["wave"]
    if g.get("drive", "Generator") != "Output volts":
        return None
    part, why = E.parts_limit(s)
    if part is None:
        return None
    target = float(g["outVpp"])
    rms = rms_of(g.get("shape", "Square"), target)
    if rms <= 10 ** (part / 20) * (1 + 1e-6):
        return None
    return (f"{target:g} V peak to peak at the device's output is a {g.get('shape', 'Square').lower()} of {rms:.4g} V RMS, more "
            f"than {why}. Nothing was played.")


def peak_factor(shape: str) -> float:
    """The peak the run may provoke over its flat top (a triangle: its peak): a square's overshoot budgeted as
    OVERSHOOT_BUDGET of its step, twice the flat top; a triangle, which has no step, none."""
    return 1 + 2 * OVERSHOOT_BUDGET if shape == "Square" else 1.0


def past_the_line(flat: float, shape: str = "Square") -> bool:
    """A flat top (a triangle: its peak) of `flat` volts peak at the analyzer's inputs, a square's overshoot budgeted
    on top of it, past the line the inputs are held to: the one rule of the run's checks and the settings' (the
    window's is the same: the Square & triangle response page's DUT output voltage)."""
    return flat * peak_factor(shape) > E.INPUT_PEAK_LIMIT_V + 1e-9


def _past_words(shape: str) -> str:
    if shape == "Square":
        return (f", and a square's overshoot (budgeted at {100 * OVERSHOOT_BUDGET:.0f} % of the step) could take that past "
                f"the {E.INPUT_PEAK_LIMIT_V:g} V they may take.")
    return f", past the {E.INPUT_PEAK_LIMIT_V:g} V they may take."


def flat_words(target: float, flat: float, shape: str = "Square") -> str:
    """Why a wave set at `target` V peak to peak at the device's output may not play: its flat top (a triangle's peak)
    on the inputs."""
    return f"{target:g} V peak to peak at the device's output puts about {flat:.1f} V peak on the inputs" + _past_words(shape)


def flat_at_inputs(target: float, s: dict) -> float:
    """The flat top's peak on the analyzer's inputs for `target` V peak to peak at the device's output: behind the input
    with the most gain before it."""
    return target / 2 * 10 ** (max(E.ext_db(s)) / 20)


def level_problem(s: dict, gain: Optional[float]) -> Optional[str]:
    """Why a wave set in output volts can't play as the settings `s` have it, worked out before anything plays with the
    device's gain `gain` (dB, the channel with more; None where it isn't known), as acquire finds it: its flat top and a
    square's overshoot past the inputs' limit, or the peak to peak it takes at the device above the ceiling; None where
    it can (as far as that tells), or where the level is the generator's own."""
    g = s["wave"]
    if g.get("drive", "Generator") != "Output volts":
        return None
    part = parts_problem(s)
    if part:
        return part
    target = float(g["outVpp"])
    flat = flat_at_inputs(target, s)
    if past_the_line(flat, g.get("shape", "Square")):
        return flat_words(target, flat, g.get("shape", "Square"))
    if gain is None:
        return None
    vpp = target / 10 ** (gain / 20)
    top_dbv = ceiling(s)
    top_vpp = 2 * math.sqrt(2) * 10 ** (top_dbv / 20)
    if vpp <= top_vpp * (1 + 1e-9):
        return None
    return (f"{target:g} V peak to peak at the device's output takes {vpp:.3f} V peak to peak at the device, as the gain "
            f"measured so far reads {gain:+.2f} dB: above the {top_vpp:.2f} V the {top_dbv:+.1f} dBV ceiling allows (it is a peak).")


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["wave"], wiring(s["path"])
    fs, n, avg = qa.sample_rate, int(g["fft"]), int(g["avg"])
    chans = w["channels"]
    if float(g["freq"]) > max_freq(fs) * 1.0001:
        raise E.MeasureError(f"At {fs // 1000} kHz a {g['shape'].lower()} wave goes up to {max_freq(fs):.0f} Hz: it needs its "
                             f"{MIN_HARMONIC}th harmonic under {0.45 * fs / 1000:g} kHz. Choose a lower frequency or a higher rate.")
    f = signals.bin_centred(float(g["freq"]), fs, n)
    k = int(round(f * n / fs))
    drive, gain = None, None
    if g.get("drive", "Generator") == "Output volts":
        part = parts_problem(s)
        if part:
            raise E.MeasureError(part)
        target = float(g["outVpp"])
        tdbv = 20 * math.log10(target / (2 * math.sqrt(2)))            # the sine with the same peak
        flat = flat_at_inputs(target, s)              # the rule of the run's own check below, before anything plays
        if past_the_line(flat, g["shape"]):
            raise E.MeasureError(flat_words(target, flat, g["shape"]) + " Nothing was played.")
        back: Dict[str, Optional[float]] = {}         # what came back to each input, playing or not
        pr = E.probe_gain(ctx, tdbv, f, chans, returns=back)
        gain = max(pr["gainDb"].values())
        vpp = target / 10 ** (gain / 20)
        drive = dict(pr, by="Output volts", unit="Vpp", target=target, targetDbv=round(tdbv, 4), generatorVpp=round(vpp, 6),
                     # the generator is set from the gain a sine probe reads: a square's step between its flat tops comes
                     # near the target, its overshoot and sag on top of it (the output's peak to peak read 2.98 V for 2 V)
                     text=f"{target:g} V peak to peak at the gain a sine probe reads" + ("; the step between the flat tops comes near it, overshoot and sag on top"
                                                                                       if g["shape"] == "Square" else ""))
    else:
        vpp = float(g["vpp"])
    top_dbv = ceiling(s) if drive else CEILING_DBV       # past 1 V RMS only from a measured gain, as far as the project allows
    top_vpp = 2 * math.sqrt(2) * 10 ** (top_dbv / 20)
    if vpp > top_vpp * (1 + 1e-9):
        e = E.MeasureError(f"{vpp:.3f} V peak to peak at the device is above the {top_vpp:.2f} V the {top_dbv:+.1f} dBV "
                           "ceiling allows (it is a peak). " + ("Only the probe played." if drive else "Nothing was played."))
        raise (E.probed(e, pr, E.load_ohms(s)) if drive else e)
    block = stimulus_block(g["shape"], k, n, fs, vpp / 2)
    lead = signals.lead_frames(fs)
    total = 2 * lead + avg * n
    full = block[(np.arange(total) - lead) % n]
    # the flat top's peak at the analyzer's inputs, in the analyzer's volts (each input times its own gain before it: the
    # recordings and the probe's gains are the device's): from the probe's gain, or from a short playing at a quarter of
    # the level on the top range when the gain isn't known (Generator drive, which had no check at all)
    ext = dict(zip("LR", E.ext_db(s)))
    if gain is not None:
        # both inputs, whatever plays (an input that doesn't play may still be fed: a split, crosstalk, a path the
        # playing channels don't name), each with its own return and its own gain before it. A return that couldn't be
        # read is not nothing: the level at that input isn't known, and nothing louder than the probe plays
        unknown = [c for c in "LR" if back.get(c) is None and c not in pr["gainDb"]]
        if unknown:
            raise E.probed(E.MeasureError(
                f"The probe couldn't establish the level at IN {unknown[0]}: what came back there can't be read, so how much "
                f"the {g['shape'].lower()} would put on that input isn't known. Nothing louder than the probe was played."),
                pr, E.load_ohms(s))
        rets = {c: (back[c] if back.get(c) is not None else pr["gainDb"][c]) for c in "LR"}
        flat_peak = max(vpp / 2 * 10 ** ((r + ext[c]) / 20) if math.isfinite(r) else 0.0 for c, r in rets.items())
    else:
        E._set_range(ctx, 42)
        ctx.progress(0, 2, "Setting the input range")
        short = block[(np.arange(2 * lead + n) - lead) % n] * PROBE_FRACTION

        def flat(rec):
            return max(float(np.abs(x - x.mean()).max()) * 10 ** (ext[c] / 20) for c, x in (("L", rec.left), ("R", rec.right))) / PROBE_FRACTION
        with acquiring(counts=False, again=lambda rec: not past_the_line(flat(rec), g["shape"])):
            rec = qa.record_waveform(n, left=short if "L" in chans else None, right=short if "R" in chans else None)
        flat_peak = flat(rec)
    # overshoot is a share of the whole step, so the budget is for the peak the test provokes, not the flat top (a 15 kHz
    # resonance at 80 Vpp peaked at 78 V, past the inputs' rating)
    keep = (f" Keep {'the flat top' if g['shape'] == 'Square' else 'its peak'} under "
            f"{E.INPUT_PEAK_LIMIT_V / peak_factor(g['shape']):.0f} V peak at the inputs, or put a divider "
            "before them (and give its gain under Probe / preamp gain, on the Signal path page) for a high-level ringing test.")
    if past_the_line(flat_peak, g["shape"]):
        raise E.MeasureError(f"{vpp:.3g} V peak to peak at the device puts about {flat_peak:.1f} V peak on the inputs"
                             + _past_words(g["shape"]) + keep)
    if drive:
        E.level_found(ctx)
    if g["range"] == "Auto":
        # flat_peak is at the analyzer already: the range for it, the gain before the inputs not added again
        rng = SW.auto_range(20 * math.log10(max(flat_peak, 1e-6) * peak_factor(g["shape"]) / math.sqrt(2)))
    else:
        rng = int(g["range"])
    def play():
        return qa.record_waveform(avg * n, left=full if "L" in chans else None, right=full if "R" in chans else None)
    while True:
        E._set_range(ctx, rng)
        ctx.check()
        ctx.progress(1, 2, f"{g['shape']} at {f:g} Hz, {vpp:.3g} V peak to peak")
        rec = play()
        if not (rec.overloaded and g["range"] == "Auto" and rng < SW.P.INPUT_RANGES_DBV[-1]):
            break
        # its peak passed what the probe or the gain led to expect, by how much isn't known: played once more on the top
        # range, which reads it (stopped there past the limit), then on the range it needs, rather than a range at a
        # time up at a level not known; stopped at the clip where a part's rating holds the level
        what = f"The {g['shape'].lower()} wave"
        E.stop_past_or_clipped(s, rec, fs, what, "play it again on a higher input range", reread=True)
        replaced(rec)
        rng = E.reread_on_top(ctx, play, rng, what)
    arrays = {"L": rec.left.astype(np.float32).reshape(avg, n), "R": rec.right.astype(np.float32).reshape(avg, n),
              "stim": block.astype(np.float32)}
    return E.Raw("wave", fs, arrays, {"shape": g["shape"], "f": f, "k": k, "vpp": vpp, "channels": chans, "drive": drive,
                                      "input_range": qa.input_range, "overloaded": rec.overloaded, "out_wiring": w["out"],
                                      "in_wiring": w["in"], "load_ohms": E.load_ohms(s)})


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    shape, f, k = meta["shape"], float(meta["f"]), int(meta["k"])
    T = 1.0 / f
    played = meta.get("channels") or "LR"
    M = _points(T, fs)
    stim = _period(_harmonics(raw.arrays["stim"].astype(float), k), M)
    stim = np.roll(stim, _roll_to_edge(stim, shape))
    ana = analyse_square if shape == "Square" else analyse_triangle
    ref = ana(stim, T)
    rise_s = (ref.get("riseUs") or 0) * 1e-6 or None
    tilt_ok = shape == "Square" and rise_s is not None and T / 2 >= TILT_MIN_HALF * rise_s
    chans: Dict[str, Optional[dict]] = {}
    graph = {"T": T, "points": PERIOD_POINTS, "stim": [E.num(v, 6) for v in _decimate(stim, PERIOD_POINTS)], "edges": {}}
    windows = {"rise": _edge_window(stim, M // 8, T, rise_s), "fall": _edge_window(stim, M // 8 + M // 2, T, rise_s)}
    A_stim = _harmonics(raw.arrays["stim"].astype(float), k)
    own = E.loop_delay(raw) or 0.0
    # what each played channel's fundamental reads (volts peak, averaged over the blocks), and why one reads no wave:
    # nothing above the noise, or only a trace of it, far under the stimulus or the other channel (leakage: an open input
    # beside a live one picks up its crosstalk, which stands clear of the noise)
    fund = {c: abs(np.mean([_harmonics(b.astype(float), k)[0] for b in raw.arrays[c]])) for c in played}
    gone: Dict[str, str] = {}
    for c in played:
        other = [o for o in played if o != c]
        if not _came_back(raw.arrays[c], k):
            gone[c] = f"IN {c} reads no {shape.lower()}: nothing came back above the noise. Is it connected?"
        elif abs(A_stim[0]) > 0 and fund[c] < abs(A_stim[0]) * 10 ** (-LEAK_DB / 20):
            gone[c] = (f"IN {c} reads no {shape.lower()} of its own: what it reads is {20 * math.log10(abs(A_stim[0]) / max(fund[c], 1e-30)):.0f} dB "
                       "under the stimulus, too little to be the device's output (leakage, most likely). Is it connected?")
        elif other and fund[other[0]] > 0 and fund[c] < fund[other[0]] * 10 ** (-LEAK_OTHER_DB / 20):
            gone[c] = (f"IN {c} reads no {shape.lower()} of its own: what it reads is {20 * math.log10(fund[other[0]] / max(fund[c], 1e-30)):.0f} dB "
                       f"under IN {other[0]}'s, too little to be the device's output (IN {other[0]}'s crosstalk, most likely). Is it connected?")
    for c in "LR":
        if c not in played:
            chans[c] = None
            continue
        if c in gone:
            # no wave came back: no figure is read from it (noise read a 0.4 µs rise and a 2439 % overshoot, and failed
            # the limit), its trace isn't drawn, and the verdict doesn't grade it
            chans[c] = dict({key: None for key in ref}, gainDb=None, polarity=None, phaseDeg=None, noSignal=True)
            continue
        A = np.mean([_harmonics(b.astype(float), k) for b in raw.arrays[c]], axis=0)
        # which way up: the fundamental's phase against the stimulus's, the analyzer's own delay taken off (each
        # channel's period is lined up on its own rising edge below, which throws that away)
        phase = (math.degrees(np.angle(A[0] / A_stim[0])) + 360.0 * f * own / fs + 180.0) % 360.0 - 180.0 if abs(A_stim[0]) > 0 and abs(A[0]) > 0 else None
        y = _period(A, M)
        y = np.roll(y, _roll_to_edge(y, shape))
        r = ana(y, T)
        # a square's gain is that of the step between its flat tops ('stepV'), not of its peak to peak, which takes in
        # overshoot and sag; a triangle's is its peak to peak
        lev = "stepV" if shape == "Square" else "vpp"
        r["gainDb"] = 20 * math.log10(r[lev] / ref[lev]) if r.get(lev, 0) > 0 and ref.get(lev, 0) > 0 else None
        r["phaseDeg"], r["polarity"] = phase, E.polarity_of(phase)
        if shape == "Square":
            # The device's own tilt: what the stimulus's shape alone reads is taken off; with too short a flat top to
            # tell a sag from the edges, none.
            if tilt_ok and r.get("tiltPct") is not None:
                r["tiltPct"] -= ref.get("tiltPct") or 0.0
                r["topRises"] = bool(r["tiltPct"] / 100 < -TILT_MEANINGFUL)
                r["lfCornerHz"] = corner_from_tilt(r["tiltPct"] / 100, f) if r["tiltPct"] / 100 >= TILT_MEANINGFUL else None
            else:
                r["tiltPct"], r["lfCornerHz"], r["topRises"] = None, None, None
        chans[c] = {key: (E.num(v, 5) if isinstance(v, float) else v) for key, v in r.items()}
        graph[c] = [E.num(v, 6) for v in _decimate(y, PERIOD_POINTS)]
        # the stimulus drawn scaled by the device's gain at the flat tops, in every view: scaled by the peak to peak, the
        # period view put the stimulus's flat top on the overshoot's peak (1.72 x for a 36 % overshoot)
        if graph.get("stimScale") is None and ref.get(lev) and r.get(lev):
            graph["stimScale"] = E.num(r[lev] / ref[lev], 6)
        for name, (a, b) in windows.items():
            e = _edge(y, stim * (r[lev] / ref[lev] if ref.get(lev) else 1.0), a, b, T)
            graph["edges"].setdefault(name, {"t0Us": e["t0Us"], "dtUs": e["dtUs"], "stim": e["stim"]})[c] = e["y"]
    checks = []
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    for c in played:
        if c in gone:
            checks.append({"level": "bad", "text": gone[c]})
        elif (chans.get(c) or {}).get("polarity") == "inverted":
            # read from the fundamental alone: a delay of half a cycle reads the same (the headline's hedge)
            checks.append({"level": "ok", "text": f"IN {c} is inverted, or delayed by about {HL.half_cycle(f)}: its output falls where the stimulus "
                                                  "rises. Each trace is drawn lined up on its own rising edge, so the graph doesn't show it."})
    if shape == "Square":
        # odd harmonics below 1 kHz within a bin of a mains multiple: hum there is reduced by the averaging, not removed
        mains = float((s.get("noise") or {}).get("mains") or 0.0)
        bin_hz = fs / raw.arrays["L"].shape[1]
        hit = [h for h in range(1, int(1000.0 / f) + 1, 2) if mains and E.mains_hit(h * f, mains, bin_hz, 60)]
        if hit:
            # the remedy found for this run (a fixed "a 40 or 50 Hz square reads it clean" was said to 40 and 50 Hz squares)
            other = _off_mains_square(f, mains, fs, raw.arrays["L"].shape[1])
            checks.append({"level": "warn", "text": f"The square's harmonic{'s' if len(hit) > 1 else ''} {', '.join(f'{h} ({h * f:.4g} Hz)' for h in hit[:4])} "
                                                    f"sit{'' if len(hit) > 1 else 's'} within a bin of a multiple of the mains ({mains:g} Hz): hum there is "
                                                    "reduced by the averaging, not removed, and reads into the tilt. "
                                                    + (f"A {other:g} Hz square misses them at this FFT size." if other else "A larger FFT size narrows the bins.")})
    if shape == "Square" and ref.get("riseUs"):
        checks.append({"level": "ok", "text": f"The stimulus's own edges rise in {ref['riseUs']:.1f} µs at {fs // 1000} kHz: a rise "
                                              "time near that is the stimulus's, not the device's; the overshoot is the device's response to that edge, not to a "
                                              "step (a resonance above about 0.15 × the rate is barely excited: a 60 kHz one reads nothing at "
                                              "48 kHz, 11 % at 192 kHz for 53 % on a true step). The limit and the rules of thumb are for this edge."
                                              + (f" 192 kHz gives edges {({2: 'twice', 4: 'four times'}).get(round(192000 / fs), format(192000 / fs, '.3g') + ' times')} "
                                                 f"as fast ({ref['riseUs'] * fs / 192000:.1f} µs)." if fs < 192000 else "")})
        for c in played:
            if chans.get(c) and chans[c].get("settled") is False:
                checks.append({"level": "warn", "text": f"IN {c}: the output was still more than 1 % from its flat top when the next edge came "
                                                        f"({T / 2 * 1e6:.0f} µs after the last): overshoot and ringing are read, but settling and "
                                                        "tilt can't be, and the flat top's line is a guess. A lower square frequency gives it room."})
            elif chans.get(c) and chans[c].get("topRises"):
                checks.append({"level": "ok", "text": f"IN {c}: the flat top rises towards the next edge rather than sagging: a bass boost, or "
                                                      "a slow settling, not a low corner."})
    if shape == "Triangle":
        for c in played:
            extra = (chans[c].get("flatPct") or 0) - (ref.get("flatPct") or 0) if chans.get(c) else 0
            if extra > FLAT_EXCESS:
                checks.append({"level": "warn", "text": f"The {'left' if c == 'L' else 'right'} output's peaks are flat for "
                                                        f"{extra:.0f} % more of the period than the stimulus's: clipping or "
                                                        "slew limiting."})
    on = [c for c in played if chans.get(c)]
    if shape == "Square":
        summary = (f"Square {f:.0f} Hz · rise " + " / ".join(_fmt(chans[c].get("riseUs"), 1) for c in on) + " µs · overshoot "
                   + " / ".join(_fmt(chans[c].get("overshootPct"), 1) for c in on) + " % · tilt "
                   + " / ".join(_fmt(chans[c].get("tiltPct"), 2) for c in on) + " %")
    else:
        summary = (f"Triangle {f:.0f} Hz · linearity " + " / ".join(_fmt(chans[c].get("linearityPct"), 2) for c in on) + " %")
    return {"meas": "wave", "fs": fs, "shape": shape, "freq": f, "vpp": meta["vpp"], "channelsPlayed": played,
            "drive": meta.get("drive"), "loadOhms": meta.get("load_ohms") or None, "inputRange": meta.get("input_range"),
            "overloaded": meta.get("overloaded"), "averages": int(raw.arrays["L"].shape[0]),
            "stimulus": {key: (E.num(v, 5) if isinstance(v, float) else v) for key, v in ref.items()},
            "channels": chans, "graph": graph, "summary": summary, "checks": checks}


def _off_mains_square(f: float, mains: float, fs: int, n: int) -> Optional[int]:
    """The whole-hertz square frequency nearest f (from 0.7 f to 1.4 f), other than f's own bin, whose odd harmonics up to
    1 kHz all miss every multiple of the mains by more than a bin at this rate and block (as it plays, bin-centred);
    None if none does."""
    bin_hz = fs / n
    for x in sorted(range(int(math.ceil(0.7 * f)), int(1.4 * f) + 1), key=lambda x: (abs(x - f), x)):
        g = signals.bin_centred(float(x), fs, n)
        if abs(g - f) < bin_hz / 2 or g > max_freq(fs):
            continue
        if not any(E.mains_hit(h * g, mains, bin_hz, 60) for h in range(1, int(1000.0 / g) + 1, 2)):
            return x
    return None


def _fmt(v, dp):
    if v is None:
        return "—"
    t = f"{v:.{dp}f}"
    return t[1:] if t.startswith("-") and float(t) == 0 else t
