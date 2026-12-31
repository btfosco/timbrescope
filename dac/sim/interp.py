"""The simulated DAC's own band-limited interpolator [design 13.1]. The program's own construction, made of textbook
parts: interpolation by zero-stuffing in the frequency domain, and a Kaiser-windowed sinc (Kaiser's window, as in
the textbooks).

It reconstructs a sequence of DAC frames at any instants: each frame is an impulse through the DAC's filter, and the
result is cut at half the analyzer's rate. It works in two stages, so that the filter is reproduced exactly rather
than by a short windowed kernel (which cannot follow a band edge as steep as a sharp filter's):

1. The frames are raised to L times the DAC's rate in the frequency domain: a block's spectrum, repeated L times, is
   multiplied by the filter's own response sampled at every bin, so the filter (and every image it passes) is applied
   as defined. Blocks overlap by the response's reach (where what lies beyond sums to under REACH_TOL), so the
   circular wrap stays outside what is kept.
2. That sequence, whose content now fills at most a quarter of its own rate, is read at the wanted instants by a
   short Kaiser-windowed sinc: flat to 1e-8 over that quarter and as far down over the images.

The analyzer's cut (analyzer_cut) is the one departure from an ideal filter: flat to (1 - TAPER) of half the
analyzer's rate, then a smooth fall (infinitely differentiable, so the response stays short) to nothing at half its
rate. The closed-form lines in dac.sim.dac take the same cut, so the two paths model one analyzer.

It is written apart from the analysis's resampler in dac.clock on purpose [design 13.1]: the simulator is there to
check the analysis, so the two share no code.
"""
from __future__ import annotations

import math
from typing import Callable, Dict, Tuple

import numpy as np

# The figures below are the simulator's own choices, set for its accuracy, not taken from a source.
TAPER = 0.02              # the analyzer's cut falls over this top fraction of half its rate
REACH_TOL = 1e-7          # the filter's response is kept to where the rest of it sums (absolute) to this
NEAR_TOL = 1e-5           # within this, an instant whose reach lies inside a play reads its lines (Plan.near_*)
STAGE2_HALF = 12          # the second stage's half width, in samples at L times the DAC's rate
STAGE2_BETA = 16.0        # its Kaiser window: ripple and image rejection about 1e-8
STAGE2_BAND = 0.25        # the most of its own rate the first stage's output may fill
PROBE_FRAMES = 1 << 17    # the period over which a response's reach is worked out
BLOCK_MIN = 1 << 15       # the smallest first-stage block, in frames
BLOCK_MAX = 1 << 18       # the largest (a longer span is cut into blocks)
CHUNK = 1 << 18           # positions x taps handled at once by the second stage (bounds its memory)


def analyzer_cut(u, band_u: float) -> np.ndarray:
    """The analyzer's cut at |u| (fraction of the DAC's rate), band_u half the analyzer's rate over the DAC's."""
    a = np.abs(np.asarray(u, dtype=float))
    return np.where(a < band_u, _smooth_fall(np.minimum(a, band_u), band_u), 0.0)


def _smooth_fall(a: np.ndarray, band: float) -> np.ndarray:
    """1 to (1 - TAPER) band, 0 from band on, between them an infinitely smooth step (its response decays faster
    than any power, so it adds little reach): the textbook smooth step built from exp(-1/z), a function with every
    derivative zero at its ends."""
    u0 = band * (1.0 - TAPER)
    z = np.clip((np.asarray(a, dtype=float) - u0) / (band - u0), 0.0, 1.0)
    with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
        f = np.where(z > 0, np.exp(-1.0 / np.where(z > 0, z, 1.0)), 0.0)
        g = np.where(z < 1, np.exp(-1.0 / np.where(z < 1, 1.0 - z, 1.0)), 0.0)
        return np.where(z <= 0, 1.0, np.where(z >= 1, 0.0, g / (f + g)))


def cut_response(response: Callable[[np.ndarray], np.ndarray], band_u: float, u: np.ndarray) -> np.ndarray:
    """The filter's response at u >= 0 (fraction of the DAC's rate) with the analyzer's cut at band_u."""
    u = np.asarray(u, dtype=float)
    out = np.zeros(u.shape, dtype=complex)
    on = u < band_u
    if on.any():
        out[on] = np.asarray(response(u[on]), dtype=complex) * _smooth_fall(u[on], band_u)
    return out


def impulse(response: Callable[[np.ndarray], np.ndarray], band_u: float, *, per: int = 0,
            period: int = PROBE_FRAMES) -> Tuple[np.ndarray, np.ndarray]:
    """The filter's impulse response with the analyzer's cut, h(x) at x = j / per frames, over one period centred on
    zero (the response must be real: H(-u) = conj H(u)). For working out the reach, and for tests."""
    per = int(per or max(2, 2 * int(math.ceil(band_u))))
    n = period * per
    u = np.arange(n // 2 + 1) / period
    h = np.fft.irfft(cut_response(response, band_u, u), n) * per
    h = np.fft.fftshift(h)
    x = (np.arange(n) - n // 2) / per
    return x, h


class Plan:
    """How one filter is reconstructed for one analyzer band: the factor L, the reach and the cached spectra."""

    def __init__(self, response: Callable[[np.ndarray], np.ndarray], band_u: float):
        if not band_u > 0:
            raise ValueError("band_u must be positive")
        self.response = response
        self.band_u = float(band_u)
        self.L = max(1, int(math.ceil(self.band_u / STAGE2_BAND - 1e-12)))
        x, h = impulse(response, self.band_u)
        per = (len(x) - 1) / (x[-1] - x[0])
        w = np.abs(h) / per                                # each point's share of a sum over whole frames
        # pre: how far ahead of an instant frames still count (the response before its zero); post: how far behind
        before = np.cumsum(w)                              # sum over x <= x_i
        after = np.cumsum(w[::-1])[::-1]                   # sum over x >= x_i

        def reach(tol):
            lo = int(np.argmax(before > tol / 2))
            hi = len(w) - 1 - int(np.argmax(after[::-1] > tol / 2))
            return max(1, int(math.ceil(-x[lo])) + 1), max(1, int(math.ceil(x[hi])) + 1)
        self.pre, self.post = reach(REACH_TOL)
        near_pre, near_post = reach(NEAR_TOL)
        self.edge = int(math.ceil(STAGE2_HALF / self.L)) + 1   # frames the second stage reaches either side
        self.near_back, self.near_ahead = near_post + self.edge, near_pre + self.edge
        self._spectra: Dict[int, np.ndarray] = {}

    @property
    def back(self) -> int:
        """Frames before an instant that reach it."""
        return self.post + self.edge

    @property
    def ahead(self) -> int:
        """Frames after an instant that reach it."""
        return self.pre + self.edge

    def spectrum(self, n: int) -> np.ndarray:
        """The cut response at the bins of an n-frame block raised L times (u = k / n, k = 0, 1, ..), as far as
        the cut (every later bin is zero)."""
        got = self._spectra.get(n)
        if got is None:
            if len(self._spectra) > 2:
                self._spectra.clear()
            kb = min(int(math.ceil(self.band_u * n)) + 1, n * self.L // 2 + 1)
            got = self._spectra[n] = cut_response(self.response, self.band_u, np.arange(kb) / float(n))
        return got


_PLANS: Dict[Tuple, Plan] = {}


def cached_plan(key: Tuple, response: Callable[[np.ndarray], np.ndarray], band_u: float) -> Plan:
    """A Plan, kept by `key` (the caller's name for the filter) and the band."""
    full = (key, round(float(band_u), 12))
    plan = _PLANS.get(full)
    if plan is None:
        if len(_PLANS) > 16:
            _PLANS.clear()
        plan = _PLANS[full] = Plan(response, band_u)
    return plan


def _stage2(x: np.ndarray) -> np.ndarray:
    """The second stage's kernel at offsets x (samples at L times the DAC's rate). Its window's I0 is evaluated at
    every offset afresh: the instants a clock off the DAC's grid asks for never repeat a fraction of a sample, so
    nothing can be kept from one call to the next without a table, which would change the values (and numpy.i0
    written out by hand, its own series in place, is no faster). Only the window's scale is computed once."""
    z = np.clip(x / STAGE2_HALF, -1.0, 1.0)
    return np.sinc(x) * np.i0(STAGE2_BETA * np.sqrt(1.0 - z * z)) / _I0_BETA


_I0_BETA = np.i0(STAGE2_BETA)          # the window's scale, I0(beta), the same for every call


def _pow2(v: int) -> int:
    return 1 << max(0, int(math.ceil(math.log2(max(v, 1)))))


def interpolate(values: np.ndarray, first: int, positions: np.ndarray, plan: Plan) -> np.ndarray:
    """Sum of values[f - first] h(p - f) over frames f, at each position p (in frames, same origin as `first`), h the
    plan's filter with the analyzer's cut.

    `values` [m] or [m, channels]; frames outside it count as zero. Returns [len(positions)] or [.., channels]."""
    v = np.asarray(values, dtype=float)
    one = v.ndim == 1
    if one:
        v = v[:, None]
    out = interpolate_blocks(lambda a, b: v[a - first:b - first], first, first + len(v), v.shape[1], positions, plan)
    return out[:, 0] if one else out


def interpolate_blocks(get: Callable[[int, int], np.ndarray], first: int, last: int, channels: int,
                       positions: np.ndarray, plan: Plan) -> np.ndarray:
    """interpolate() of frames first to last, which get(a, b) gives as numbers [b - a, channels] for a block at a time
    (BLOCK_MAX frames at most): a long span is never held whole."""
    p = np.asarray(positions, dtype=float)
    out = np.zeros((len(p), channels))
    if len(p) == 0 or last <= first:
        return out
    order = np.argsort(p, kind="stable")
    ps = p[order]
    L, margin = plan.L, plan.pre + plan.post + 2 * plan.edge + 4
    span_max = max(BLOCK_MAX - margin, 1024)
    taps = 2 * STAGE2_HALF
    j = np.arange(taps)
    res = np.empty_like(out)
    s = 0
    while s < len(ps):
        e = int(np.searchsorted(ps, ps[s] + span_max, side="left"))
        e = max(e, s + 1)
        g_lo, g_hi = int(math.floor(ps[s])), int(math.ceil(ps[e - 1]))
        n = max(BLOCK_MIN, _pow2(g_hi - g_lo + margin))
        fb = g_lo - plan.edge - plan.post - 1              # the block's first frame
        # the block's frames from the values (zero outside them)
        blk = np.zeros((n, channels))
        a, b = max(fb, first), min(fb + n, last)
        if b > a:
            blk[a - fb:b - fb] = get(a, b)
        # stage 1: the spectrum repeated L times, times the filter's own response, back at L times the rate
        spec = np.fft.rfft(blk, axis=0)
        h = plan.spectrum(n)
        kb = len(h)
        k = np.arange(kb) % n                              # bin k of the raised block is bin k mod n of the block
        mirror = k > n // 2                                # those are the conjugates of bins n - k (a real block)
        up = spec[np.where(mirror, n - k, k)]
        up[mirror] = np.conj(up[mirror])
        full = np.zeros((n * L // 2 + 1, channels), dtype=complex)
        full[:kb] = up * h[:kb, None]
        y = np.fft.irfft(full, n * L, axis=0) * L          # y[i] at frame fb + i / L
        # stage 2: the short windowed sinc at each position
        idx = (ps[s:e] - fb) * L
        base = np.floor(idx).astype(np.int64) - STAGE2_HALF + 1
        step = max(1, CHUNK // taps)
        for c0 in range(0, e - s, step):
            ic = idx[c0:c0 + step]
            rows = base[c0:c0 + step, None] + j[None, :]
            w = _stage2(ic[:, None] - rows)
            res[s + c0:s + c0 + len(ic)] = np.einsum("pt,ptc->pc", w, y[rows])
        s = e
    out[order] = res
    return out
