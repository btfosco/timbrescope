"""The two marks of a signal played once (dac.signals.response) as one input of the analyzer recorded them: a pilot before
what is read and a pilot after it, both inside one record.

Each mark is found by its own 997 Hz where the file's header puts it, and its steady part fitted as the header's pilot
is, by the phase of its tone. Each gives the ratio of the two clocks while it lasts and, by its phase, the time at which it was
played; the middle between its two ends says which half cycle that phase belongs to. How exactly it does either follows from its
own level, its length and the noise found beside it (time_sigma_s): a tone of 0.8 s holds no more than that.

An output that inverts turns both marks over alike. So which way up each was found is kept with it (`turned`), and a
half cycle is taken off the time between the two only where the two were found opposite ways up, which no loss of frames
does: a loss of half a cycle's length (24 frames at 48 kHz are 500 us, the half cycle 501.5 us) is a loss.

The clock given here (base_clock) is a first one, for the sweeps to be found by; dac.clock.wander makes the one they are
read on, from the marks and the sweeps together. (The method is the program's own, from the pilots' check of
dac.clock.blocks.)"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Tuple

import numpy as np

from dac import model as _M
from dac import thresholds as _T
from dac.errors import Refused

SOURCE = "the marks before and after the sweep"
SEARCH_S = 1.0            # how far either side of where the header puts it a mark is looked for
BLOCK_S = 0.005           # the 997 Hz envelope's step; its Hann window is EACH blocks long (odd: it stays centred)
EACH = 5
HELD_LEAST_S = 0.8        # a mark lasts a second: less of it than this and it was not heard whole
CLEAR_DB = 12.0           # and it stands at least this over what lies around it at 997 Hz
GUARD_S = 0.1             # the fit reads the mark this far inside its ends


@dataclass
class Mark:
    """One mark as heard: the record's frame at the middle of what was fitted, the signal's time heard there, the ratio of
    the clocks while it lasted, how exactly it gives each, its level (V RMS), which way up it was found and the frames
    fitted."""
    at: float
    t: float
    ratio: float
    sigma_s: float
    sigma_ratio: float
    rms_v: float
    turned: int
    span: Tuple[int, int]


@dataclass
class MarksFit:
    """The two marks of one input. off_s: how far the time between them departs from what their two ratios give, with
    off_sigma_s how exactly that is known; apart_s: the time between them."""
    fs: int
    rate: int
    start: Mark
    end: Mark
    apart_s: float
    off_s: float
    off_sigma_s: float

    def base_clock(self) -> _M.ClockFit:
        """The clock that runs evenly through both marks; where the time between them is off by far more than their
        ratios can explain (frames were lost), the one that runs at their mean ratio from the first."""
        a, b = self.start, self.end
        if abs(self.off_s) > max(5.0 * self.off_sigma_s, 20e-6):
            w = 1.0 / a.sigma_ratio ** 2, 1.0 / b.sigma_ratio ** 2
            r = (a.ratio * w[0] + b.ratio * w[1]) / (w[0] + w[1])
        else:
            r = (b.t - a.t) / ((b.at - a.at) / self.fs)
        return _M.ClockFit(self.fs, self.rate, (a.t - r * a.at / self.fs, r, 0.0), a.sigma_s, SOURCE)


FIT_BLOCK_S = 0.02         # the steps the mark's phase is read in: a clock 1000 ppm off turns it by 7 degrees in one
LEAST_SURE_RAD = 0.001     # a mark whose phase the noise turns by more than this is not timed: its ends, which say which half
                           # cycle it is, are then known to 40 us, and a half cycle is 501


def time_sigma_s(rms_v: float, density: float, seconds: float) -> float:
    """How exactly the middle of a steady 997 Hz tone of rms_v is timed in `seconds` of it, in noise of `density`
    (V^2/Hz, one-sided) round it: the Cramer-Rao bound of a tone's phase, which a least-squares fit reaches. (Its ratio is
    known to sqrt(12) times that over `seconds`; _tone's weights cost a little of either.)"""
    return math.sqrt(max(density, 0.0) / (2.0 * max(rms_v, 1e-12) ** 2 * seconds)) / (2.0 * math.pi * float(_T.PILOT_HZ))


def _envelope(x: np.ndarray, fs: int, k0: int) -> Tuple[np.ndarray, int]:
    """The 997 Hz level of x (which starts at capture frame k0), one value a block."""
    hop = max(1, int(round(BLOCK_S * fs)))
    n = len(x) // hop
    if n < EACH:
        return np.zeros(0), hop
    k = np.arange(n * hop) + k0
    z = (x[:n * hop] * np.exp(-2j * np.pi * ((float(_T.PILOT_HZ) * k / fs) % 1.0))).reshape(n, hop).mean(axis=1)
    w = np.hanning(EACH + 2)[1:-1]
    return np.abs(np.convolve(z, w / w.sum(), mode="same")), hop


def _find(x: np.ndarray, fs: int, centre: float, which: str) -> float:
    """The capture frame at the middle of the mark, looked for near `centre`."""
    half = int((SEARCH_S + 0.5 * _T.PILOT_S) * fs)
    a, b = max(0, int(centre) - half), min(len(x), int(centre) + half)
    if b - a < HELD_LEAST_S * fs:
        raise Refused("mark_missing", f"The {which} mark lies outside what was recorded.", mark=which)
    env, hop = _envelope(x[a:b], fs, a)
    top = float(np.percentile(env, 90)) if env.size else 0.0
    on = env > 0.5 * top
    # (the longest stretch that holds it: noise holds none, and a tone of the same frequency that never stops is no mark)
    ends = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
    held = float(np.max(ends[1::2] - ends[::2], initial=0)) * hop / fs
    rest = env[env < 0.25 * top]
    around = float(np.median(rest)) if rest.size else 0.0
    if not top > 0 or held < HELD_LEAST_S or not rest.size or (around > 0 and 20.0 * math.log10(top / around) < CLEAR_DB):
        raise Refused("mark_missing", f"The {which} mark was not heard.", mark=which)
    p = np.where(env > 0.1 * top, env, 0.0) ** 2
    # (each block's value stands at the block's middle)
    return a + (float(np.sum(p * np.arange(len(env))) / np.sum(p)) + 0.5) * hop


def _middle(x: np.ndarray, fs: int, near: float) -> float:
    """The capture frame at the mark's middle, by its two ends: the shape its level has (the header's pilot, its ends raised
    cosines) moved until it lies on what was heard, by least squares from `near`."""
    from dac.files import header as _H
    hop = max(1, int(round(0.001 * fs)))
    half = 0.5 * _T.PILOT_S + 0.05
    a = max(0, int(near - half * fs))
    n = (min(len(x), int(near + half * fs)) - a) // hop
    k = np.arange(n * hop) + a
    z = ((x[a:a + n * hop] - np.mean(x[a:a + n * hop])) * np.exp(-2j * np.pi * ((float(_T.PILOT_HZ) * k / fs) % 1.0))).reshape(n, hop).mean(axis=1)
    t = (a + (np.arange(n) + 0.5) * hop) / fs
    inner = np.abs(t - near / fs) < 0.5 * _T.PILOT_S - GUARD_S
    # (the clock's own offset turns the tone slowly against 997 Hz: that taken out, its level is what is left)
    ph = np.unwrap(np.angle(z[inner]))
    m, c = np.polyfit(t[inner], ph, 1)
    y = (z * np.exp(-1j * (m * t + c))).real
    size = float(np.mean(y[inner]))
    edge = float(_H.RAMP_S)

    def shape(u: np.ndarray) -> np.ndarray:
        return 0.5 - 0.5 * np.cos(np.pi * np.clip((0.5 * _T.PILOT_S - np.abs(u)) / edge, 0.0, 1.0))
    at = near / fs
    for _ in range(12):
        step = 1e-4
        slope = (shape(t - at - step) - shape(t - at + step)) / (2.0 * step) * size
        move = float(np.sum(slope * (y - size * shape(t - at))) / max(np.sum(slope * slope), 1e-300))
        at += min(max(move, -edge / 2.0), edge / 2.0)
        if abs(move) < 1e-7:
            break
    return at * fs if abs(at * fs - near) < 0.05 * fs else near


def _density(x: np.ndarray, fs: int) -> float:
    """The density round 997 Hz (V^2/Hz, one-sided) of a steady part x of a mark with its own tone taken off: what lies
    20 to 200 Hz either side of it."""
    n = len(x)
    w = np.hanning(n + 2)[1:-1]
    P = np.abs(np.fft.rfft((x - np.mean(x)) * w)) ** 2 * 2.0 / (fs * float(np.sum(w * w)))
    f = np.arange(len(P)) * fs / float(n)
    d = np.abs(f - float(_T.PILOT_HZ))
    m = (d > 20.0) & (d < 200.0)
    return float(np.mean(P[m])) if np.any(m) else 0.0


def _tone(x: np.ndarray, fs: int) -> Tuple[float, float, float, float]:
    """The mark's tone in its steady part x: (its phase at the middle of x, rad; its frequency, Hz; the sizes by which a
    noise that turns the phase of the whole of x by 1 rad turns the first, rad, and moves the second, Hz). The phase of
    FIT_BLOCK_S after FIT_BLOCK_S, on a line by least squares under a Hann weight, so that a mains multiple beside it (1000 Hz
    is 3 Hz from it) turns it little."""
    hop = max(1, int(round(FIT_BLOCK_S * fs)))
    n = len(x) // hop
    k = np.arange(n * hop) - 0.5 * (len(x) - 1)
    t = (np.arange(n) * hop + 0.5 * (hop - 1) - 0.5 * (len(x) - 1)) / fs
    w = np.hanning(n + 2)[1:-1]
    f, ph = float(_T.PILOT_HZ), 0.0
    for _ in range(3):
        turn = np.exp(-2j * np.pi * f * k / fs)
        z = (x[:n * hop] * turn).reshape(n, hop).mean(axis=1)
        # (a block holds no whole number of cycles, so the tone's own mirror, at minus its frequency, leaves a little in each: its
        # share is known, and taken off)
        g = (turn * turn).reshape(n, hop).mean(axis=1)
        z = (z - g * np.conj(z)) / (1.0 - np.abs(g) ** 2)
        base = np.angle(np.sum(w * z))
        d = np.unwrap(np.angle(z * np.exp(-1j * base)))
        tm = float(np.sum(w * t) / np.sum(w))
        slope = float(np.sum(w * (t - tm) * d) / np.sum(w * (t - tm) ** 2))
        ph = base + float(np.sum(w * d) / np.sum(w)) - slope * tm
        f += slope / (2.0 * math.pi)
    # (a block's phase is as many times less exact as the whole's as it is shorter)
    return (ph, f, math.sqrt(n * float(np.sum(w * w))) / float(np.sum(w)),
            math.sqrt(n * float(np.sum((w * (t - tm)) ** 2))) / float(np.sum(w * (t - tm) ** 2)) / (2.0 * math.pi))


def _fit(x: np.ndarray, fs: int, rate: int, middle: float, mark: Tuple[int, int], which: str) -> Mark:
    """The mark's own time and ratio, the time from the signal's first frame."""
    half = 0.5 * _T.PILOT_S - GUARD_S
    a, b = int(round(middle - half * fs)), int(round(middle + half * fs))
    if a < 0 or b > len(x):
        raise Refused("mark_missing", f"The {which} mark was not recorded whole.", mark=which)
    seg = x[a:b] - np.mean(x[a:b])
    rms, density = float(np.std(seg)), _density(seg, fs)
    turn = time_sigma_s(rms, density, (b - a) / fs) * 2.0 * math.pi * float(_T.PILOT_HZ)     # the phase of the whole of it, rad
    if turn > LEAST_SURE_RAD:
        raise Refused("mark_noisy", f"The {which} mark could not be timed, because it is not far enough above the noise "
                                    "of the recording. A higher level in the test file raises it.", mark=which)
    ph, f, of_phase, of_hz = _tone(seg, fs)
    hz = float(_T.PILOT_HZ)
    ratio = f / hz
    # the tone, a sine from the mark's first frame, passes phase `ph` (of a cosine) at the middle of what was fitted: that
    # is a time on the mark's own clock, known modulo a cycle
    mid = 0.5 * (mark[1] - mark[0]) / rate
    s = 0.5 * (b - a - 1)
    got = (ph + 0.5 * math.pi) / (2.0 * math.pi * hz)
    there = mid + (a + s - middle) / fs * ratio
    halves = int(round((there - got) / (0.5 / hz)))
    got += halves * 0.5 / hz
    return Mark(at=a + s, t=mark[0] / rate + got, ratio=ratio, sigma_s=turn * of_phase / (2.0 * math.pi * hz),
                sigma_ratio=turn * of_hz / hz, rms_v=rms, turned=halves % 2, span=(a, b))


def fit_marks(x: np.ndarray, fs: int, rate: int, start: Tuple[int, int], end: Tuple[int, int], played_from: float) -> MarksFit:
    """The marks one input's record holds: `start` and `end` in frames of the signal, played_from the signal's frame at
    the record's first (as the file's header places it). Refused "mark_missing" when one is not there."""
    fs, rate = int(fs), int(rate)
    x = np.asarray(x, dtype=np.float64)
    if not np.any(x):
        raise Refused("mark_missing", "The start mark was not heard.", mark="start")
    k1 = _find(x, fs, (0.5 * (start[0] + start[1]) - float(played_from)) / rate * fs, "start")
    # (the end mark is looked for from where the start mark was found: a late player moves both)
    k2 = _find(x, fs, k1 + 0.5 * (end[0] + end[1] - start[0] - start[1]) / rate * fs, "end")
    a = _fit(x, fs, rate, _middle(x, fs, k1), start, "start")
    b = _fit(x, fs, rate, _middle(x, fs, k2), end, "end")
    d = (b.at - a.at) / fs
    off = (b.t - a.t) - 0.5 * (a.ratio + b.ratio) * d
    if a.turned != b.turned:
        # one of the two was taken half a cycle off its place: the way that leaves less between them
        b.t -= math.copysign(0.5 / float(_T.PILOT_HZ), off)
        off = (b.t - a.t) - 0.5 * (a.ratio + b.ratio) * d
    return MarksFit(fs=fs, rate=rate, start=a, end=b, apart_s=d, off_s=off,
                    off_sigma_s=math.hypot(math.hypot(a.sigma_s, b.sigma_s),
                                           0.5 * d * math.hypot(a.sigma_ratio, b.sigma_ratio)))
