"""The DAC's clock from the two marks of a signal played once (dac.signals.response): a pilot before what is read and
a pilot after it, both inside one record.

Each mark is found by its own 997 Hz where the file's header puts it, and its steady part fitted as the header's pilot
is (dac.clock.fit). Each gives the ratio of the two clocks while it lasts and, by its phase, the time at which it was
played, to a fraction of a microsecond; the middle of its energy says which cycle that phase belongs to. The clock
between them is the quadratic that passes through both times and whose ratio moves by what the two ratios differ by: a
clock off by any constant amount and drifting steadily is followed exactly.

The two are told apart from a loss by the same figures. Between two marks a clock that drifts steadily advances by the
mean of the two ratios times the time between them; frames lost or played twice in between leave the marks' times apart
by that much more or less, and move neither ratio. A difference of half a frame or more is a slip. (The method is the
program's own, from the pilots' check of dac.clock.blocks.)"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Tuple

import numpy as np

from dac import model as _M
from dac import text as _W
from dac import thresholds as _T
from dac.errors import Refused

SOURCE = "the marks before and after the sweep"
SEARCH_S = 1.0            # how far either side of where the header puts it a mark is looked for
BLOCK_S = 0.005           # the 997 Hz envelope's step; its Hann window is EACH blocks long (odd: it stays centred)
EACH = 5
HELD_LEAST_S = 0.8        # a mark lasts a second: less of it than this and it was not heard whole
CLEAR_DB = 12.0           # and it stands at least this over what lies around it at 997 Hz
GUARD_S = 0.1             # the fit reads the mark this far inside its ends
SLIP_FRAMES = 0.5         # the marks' times apart by this much of a frame or more: a slip


@dataclass
class MarksFit:
    """clock: the fit over the whole record; ppm at each mark; elapsedOffS: how far the time between the marks departs
    from what their ratios give, slipFrames that in frames of the DAC's rate, `slip` whether it is one; spans: where
    each mark's steady part lies in the record; channel: the one timed; rmsV: that channel's level there."""
    clock: _M.ClockFit
    start_ppm: float
    end_ppm: float
    apart_s: float
    off_s: float
    slip: bool
    spans: Tuple[Tuple[int, int], Tuple[int, int]]
    channel: str
    rms_v: Tuple[float, float]

    @property
    def slip_frames(self) -> float:
        return self.off_s * self.clock.rate

    def to_json(self) -> Dict[str, Any]:
        return {"clock": self.clock.to_json(), "startPpm": self.start_ppm, "endPpm": self.end_ppm,
                "apartS": self.apart_s, "offS": self.off_s, "offFrames": self.slip_frames, "slip": bool(self.slip),
                "spans": [list(v) for v in self.spans], "channel": self.channel, "rmsV": list(self.rms_v)}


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


def _find(x: np.ndarray, fs: int, centre: float, which: str) -> Tuple[float, float]:
    """(the capture frame at the middle of the mark, its level) in one channel, looked for near `centre`."""
    half = int((SEARCH_S + 0.5 * _T.PILOT_S) * fs)
    a, b = max(0, int(centre) - half), min(len(x), int(centre) + half)
    if b - a < HELD_LEAST_S * fs:
        raise Refused("mark_missing", f"The {which} mark lies outside what was recorded.", mark=which)
    env, hop = _envelope(x[a:b], fs, a)
    top = float(np.percentile(env, 90)) if env.size else 0.0
    on = env > 0.5 * top
    held = float(np.count_nonzero(on)) * hop / fs
    rest = env[env < 0.25 * top]
    around = float(np.median(rest)) if rest.size else 0.0
    if not top > 0 or held < HELD_LEAST_S or (around > 0 and 20.0 * math.log10(top / around) < CLEAR_DB):
        raise Refused("mark_missing", f"The {which} mark was not heard.", mark=which)
    p = np.where(env > 0.1 * top, env, 0.0) ** 2
    # (each block's value stands at the block's middle)
    return a + (float(np.sum(p * np.arange(len(env))) / np.sum(p)) + 0.5) * hop, top


def _fit(x: np.ndarray, fs: int, rate: int, middle: float, mark: Tuple[int, int], which: str
         ) -> Tuple[_M.ClockFit, Tuple[int, int]]:
    """The mark's own clock: its ratio, and its origin such that DAC time is the file's, from the signal's first
    frame."""
    from dac.clock import fit as _FIT
    from dac.files import header as _H
    half = 0.5 * _T.PILOT_S - GUARD_S
    a, b = int(round(middle - half * fs)), int(round(middle + half * fs))
    if a < 0 or b > len(x):
        raise Refused("mark_missing", f"The {which} mark was not recorded whole.", mark=which)
    seg = x[a:b]
    try:
        c = _FIT.fit_report(seg, None, fs, rate, [_H.pilot_line("L", 10.0 ** (_H.PILOT_DBFS / 20.0))],
                            block_s=_H.FIT_BLOCK_S, drift=False).clock
    except (Refused, ValueError):
        raise Refused("mark_missing", f"The {which} mark could not be timed, because it is not far enough above the noise "
                                      "of the recording. A higher level in the test file raises it.", mark=which) from None
    # the DAC's time at the middle of the mark, on the mark's own time (0 at its first frame), known modulo a cycle
    mid = 0.5 * (mark[1] - mark[0]) / rate
    s = 0.5 * (b - a - 1)
    got = float(c.dac_time(s))
    there = mid + (a + s - middle) / fs * c.a[1]
    cyc = 1.0 / float(_T.PILOT_HZ)
    # (an inverted output is half a cycle out: the nearest half cycle, so the marks' own difference stays exact)
    got += round((there - got) / (0.5 * cyc)) * 0.5 * cyc
    t = mark[0] / rate + got                      # the signal's time at record frame a + s
    r = float(c.a[1])
    return _M.ClockFit(fs, rate, (t - r * (a + s) / fs, r, 0.0), float(c.sigma_s), SOURCE), (a, b)


def fit_marks(left: np.ndarray, right: np.ndarray, fs: int, rate: int, start: Tuple[int, int], end: Tuple[int, int],
              played_from: float) -> MarksFit:
    """The clock of a record that holds both marks: `start` and `end` in frames of the signal, played_from the signal's
    frame at the record's first (as the file's header places it). Refused "mark_missing" when one is not there."""
    fs, rate = int(fs), int(rate)
    X = {"L": np.asarray(left, dtype=np.float64), "R": np.asarray(right, dtype=np.float64)}

    def near(mark):
        return (0.5 * (mark[0] + mark[1]) - float(played_from)) / rate * fs
    found, why = {}, None
    for c, x in X.items():
        try:
            k1, v1 = _find(x, fs, near(start), "start")
            # (the end mark is looked for from where the start mark was found: a late player moves both)
            k2, v2 = _find(x, fs, k1 + (0.5 * (end[0] + end[1]) - 0.5 * (start[0] + start[1])) / rate * fs, "end")
            found[c] = (min(v1, v2), k1, k2)
        except Refused as e:
            why = why or e
    if not found:
        raise why
    c = max(found, key=lambda q: found[q][0])
    x = X[c]
    _, k1, k2 = found[c]
    f1, s1 = _fit(x, fs, rate, k1, start, "start")
    f2, s2 = _fit(x, fs, rate, k2, end, "end")
    p1, p2 = 0.5 * (s1[0] + s1[1] - 1), 0.5 * (s2[0] + s2[1] - 1)
    t1, t2 = float(f1.dac_time(p1)), float(f2.dac_time(p2))
    r1, r2 = f1.a[1], f2.a[1]
    d = (p2 - p1) / fs
    off = (t2 - t1) - 0.5 * (r1 + r2) * d
    # the half cycles were chosen by each mark's own middle; the two must agree on the sign, so a whole cycle is what is
    # left to choose between them, and the ratios say it
    half = 0.5 / float(_T.PILOT_HZ)
    if abs(abs(off) - half) < 0.1 * half:
        t2 -= math.copysign(half, off)
        off = (t2 - t1) - 0.5 * (r1 + r2) * d
    curve = (r2 - r1) / (2.0 * d)
    ratio = (t2 - t1) / d                         # through both times
    # t(s) = t1 + (ratio - curve d)(s - s1) + curve (s - s1)^2, put on the record's own first frame
    b1 = ratio - curve * d
    at = p1 / fs
    clock = _M.ClockFit(fs, rate, (t1 - b1 * at + curve * at * at, b1 - 2.0 * curve * at, curve),
                        math.hypot(f1.sigma_s, f2.sigma_s) / math.sqrt(2.0), SOURCE)
    rms = tuple(float(np.std(x[a:b])) for a, b in (s1, s2))
    return MarksFit(clock=clock, start_ppm=(r1 - 1.0) * 1e6, end_ppm=(r2 - 1.0) * 1e6, apart_s=d, off_s=off,
                    slip=bool(abs(off) * rate >= SLIP_FRAMES), spans=(s1, s2), channel=c, rms_v=rms)


def slip_words(m: MarksFit) -> str:
    """What a slip was, for a person."""
    n = m.slip_frames
    k = int(round(abs(n)))
    if abs(abs(n) - k) <= 0.1 and k:
        what = f"{k} frame{'s' * (k != 1)} {'lost' if n > 0 else 'played twice'}"
    else:
        what = f"{_W.num(abs(m.off_s) * 1e6, 'µs')} {'lost' if n > 0 else 'too many'}"
    return f"{what} between the two marks"
