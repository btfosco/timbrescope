"""The signal of the impulse and step response measurement: a logarithmic sweep between two marks, played once.

In order, from the signal's first frame (after a test file's header): LEAD_S of idle, in which nothing is read (a DAC
settles, and a reading may begin anywhere in it); the start mark; silence; the sweep; silence; the sweep and its silence
again, as many times as asked; the end mark; and a tail. The marks are the header's own pilot (997 Hz for a second,
its ends shaped by a raised cosine), so whatever carries the header carries them, at the sweep's level or the pilot's,
whichever is lower. The tail is as long as the window (TAIL_S at least), for a player that ends a file without playing
out what its filter still holds.

A filter that rings for the whole window rings that long after what lies before a silence and that long before what
follows it. So a silence is twice the window's reach (reach_s) and QUIET_S more: in the middle of it lies a stretch that
no response reaches (Layout.quiets), and the floor is read from that. It holds dither, never all-zero codes: a DAC may
mute on those. The stretches lie at one place in every period, sweep and silence, so that what repeats in step with the
sweeps repeats in step in them too. The period is made up to SPREAD_S longer, to a length at which lines at the mains'
multiples and at 1 kHz's fall out of step from sweep to sweep (_apart), as far as the clocks hold them there.

The sweep is the exponential one of Farina (AES 108th Convention, 2000): its frequency rises, or falls, by the same ratio
in every second, so the k-th harmonic of the device leaves a copy of the response at a fixed time from it (echo_lead):
before it for a sweep that rises, after it for one that falls. It runs between f1 and TOP of the rate, just under half
of it; the falling one is the rising one from its end to its start. Its level is constant; it is faded in over FADE_IN_CYCLES of f1 and out over
FADE_OUT_S, and its phase is set so that it ends at END_PHASE: with these the sweep's own spectrum holds within about a
decibel up to half the rate, where a longer fade, or another phase, leaves a hole that the response could not be read
in. (The figures are the program's own, found by trying every phase in steps of an eighth of a half turn, at 44.1 to
96 kHz and 3 to 60 s.)
"""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import numpy as np

from dac import dither as _D
from dac import levels as _L
from dac import model as _M
from dac import text as _W
from dac import thresholds as _T
from dac.errors import SignalRefused

KIND = "response"

# What can be asked for.
WINDOW_S = (0.001, 15.0)        # the window either side of the peak
WINDOW_DEFAULT_S = 1.0
SWEEPS = (1, 64)
START_HZ = (5.0, 200.0)
START_DEFAULT_HZ = 20.0
LEVEL_DEFAULT_DBFS = -20.0
LENGTH_S = (1.0, 120.0)         # a sweep's length, where it is stated
UP, DOWN = "Up", "Down"         # which way the frequency goes
DIRECTIONS = (UP, DOWN)

# The automatic length: the second harmonic's copy falls ECHO_CLEAR windows before the peak, within these.
ECHO_CLEAR = 1.2
AUTO_S = (10.0, 60.0)

# The layout.
LEAD_S = 3.0                    # the idle before the start mark
READ_BEFORE_S = 0.5             # a recording that is to hold it all begins at least this long before the start mark ...
READ_AFTER_S = 0.3              # ... and runs on this long after the end mark
MARK_S = _T.PILOT_S
REACH_LEAST_S = 0.25            # what is read either side of a sweep is the window, at least this long ...
REACH_MORE_S = 0.05             # ... and this much more
QUIET_S = 1.0                   # the stretch in the middle of a silence that no response reaches
SPREAD_S = 0.05                 # the most a period is lengthened to put steady lines out of step
STEADY_HZ = tuple(k * f for f, n in ((50.0, 20), (60.0, 20), (1000.0, 20)) for k in range(1, n + 1))
TAIL_S = 2.0

# The sweep.
TOP = 0.4999                    # where it ends, as a share of the rate
FADE_IN_CYCLES = 2.0
FADE_OUT_S = 0.0005
END_PHASE = math.pi / 8.0


def echo_lead(length: float, order: float, f1: float, f2: float) -> float:
    """How far from the response the order-th harmonic's copy lies, in the unit of `length` (the sweep's): before it for a
    sweep that rises, after it for one that falls."""
    from qa403.response import echo_lead as lead
    return float(lead(length, order, f1, f2))


def auto_length_s(window_s: float, f1: float, f2: float) -> float:
    """A sweep's automatic length: long enough for the second harmonic's copy to fall outside the window, ECHO_CLEAR
    windows from the peak, between AUTO_S."""
    need = ECHO_CLEAR * float(window_s) * math.log(f2 / f1) / math.log(2.0)
    return float(math.ceil(10.0 * min(max(need, AUTO_S[0]), AUTO_S[1])) / 10.0)


def reach_s(window_s: float) -> float:
    """How far either side of a sweep its recording is read, and a silence keeps clear of what lies beside it."""
    return max(float(window_s), REACH_LEAST_S) + REACH_MORE_S


@functools.lru_cache(maxsize=64)
def _apart(period: int, n_sweeps: int, rate: int) -> int:
    """How many frames, up to SPREAD_S, a period of `period` frames is best made longer by, for the lines of STEADY_HZ to
    add least over n_sweeps averages: the least sum of their powers after averaging, the shortest where several are alike."""
    if n_sweeps < 2:
        return 0
    more = np.arange(int(SPREAD_S * rate) + 1)
    cost = np.zeros(len(more))
    for f in STEADY_HZ:
        x = np.pi * ((f * (period + more) / rate) % 1.0)
        s = np.sin(x)
        with np.errstate(divide="ignore", invalid="ignore"):
            d = np.where(np.abs(s) < 1e-9, 1.0, np.sin(n_sweeps * x) / (n_sweeps * s))
        cost += d * d
    return int(np.argmin(np.round(cost, 3)))


@dataclass(frozen=True)
class Layout:
    """Where everything lies, in frames of the file's rate from the signal's first: each mark, each sweep, each silence
    and the quiet stretch in the middle of each as (first, one past the last). reach: the frames either side of a sweep
    that are read with it."""
    rate: int
    window_s: float
    f1: float
    f2: float
    sweep_s: float
    level_db: float
    mark_db: float
    start_mark: Tuple[int, int]
    sweeps: Tuple[Tuple[int, int], ...]
    silences: Tuple[Tuple[int, int], ...]
    end_mark: Tuple[int, int]
    total: int
    direction: str = UP
    reach: int = 0
    quiets: Tuple[Tuple[int, int], ...] = ()

    @property
    def seconds(self) -> float:
        return self.total / float(self.rate)

    def reading_s(self, lead_s: float) -> float:
        """How long a recording lasts that begins lead_s into the signal and holds everything read in it."""
        return self.end_mark[1] / float(self.rate) + READ_AFTER_S - float(lead_s)

    def echo_s(self, order: int) -> float:
        """How far from the peak the order-th harmonic's copy of the response lies, s (echo_lead)."""
        return echo_lead(self.sweep_s, order, self.f1, self.f2)

    @property
    def begin_by(self) -> int:
        """The last frame a recording can begin at and still hold everything read in it."""
        return self.start_mark[0] - int(READ_BEFORE_S * self.rate)

    def to_json(self) -> Dict[str, Any]:
        def s(span):
            return {"startS": span[0] / self.rate, "seconds": (span[1] - span[0]) / self.rate}
        return {"rate": int(self.rate), "windowS": self.window_s, "startHz": self.f1, "stopHz": self.f2,
                "sweepS": self.sweep_s, "sweeps": len(self.sweeps), "direction": self.direction, "levelDbfs": self.level_db,
                "marks": {"hz": float(_T.PILOT_HZ), "levelDbfs": self.mark_db, "start": s(self.start_mark),
                          "end": s(self.end_mark)},
                "sweepAt": [s(v) for v in self.sweeps], "silences": [s(v) for v in self.silences],
                "quiet": [s(v) for v in self.quiets],
                "seconds": self.seconds}


def _within(v: Any, lo_hi: Tuple[float, float], what: str, unit: str) -> float:
    v = float(v)
    if not (math.isfinite(v) and lo_hi[0] - 1e-12 <= v <= lo_hi[1] + 1e-12):
        raise ValueError(f"{what} must be {_W.num(lo_hi[0], unit)} to {_W.num(lo_hi[1], unit)}. It is set to {_W.num(v, unit)}")
    return v


def layout(spec: _M.SignalSpec) -> Layout:
    """The layout of a description: its params windowS, sweeps, f1, lengthS (0 or none: auto_length_s) and direction."""
    rate = int(spec.rate)
    w = _within(spec.p("windowS", WINDOW_DEFAULT_S), WINDOW_S, "the window", "s")
    n_sw = int(spec.p("sweeps", 1))
    if not SWEEPS[0] <= n_sw <= SWEEPS[1]:
        raise ValueError(f"the number of sweeps must be {SWEEPS[0]} to {SWEEPS[1]}. It is set to {n_sw}")
    f1 = _within(spec.p("f1", START_DEFAULT_HZ), START_HZ, "the start frequency", "Hz")
    f2 = TOP * rate
    way = str(spec.p("direction", UP))
    if way not in DIRECTIONS:
        raise ValueError(f"the sweep's direction must be {UP} or {DOWN}. It is set to {way!r}")
    asked = float(spec.p("lengthS", 0) or 0)
    t = _within(asked, LENGTH_S, "the sweep length", "s") if asked > 0 else auto_length_s(w, f1, f2)
    level = LEVEL_DEFAULT_DBFS if spec.level is None else float(spec.level)
    mark = min(level, float(_T.PILOT_DBFS))

    def fr(s: float) -> int:
        return int(math.ceil(s * rate - 1e-9))
    reach, long = fr(reach_s(w)), fr(t)
    gap = 2 * reach + fr(QUIET_S)
    gap += _apart(long + gap, n_sw, rate)
    at = fr(LEAD_S)
    start = (at, at + fr(MARK_S))
    at = start[1]
    sweeps, silences = [], [(at, at + gap)]
    at += gap
    for _ in range(n_sw):
        sweeps.append((at, at + long))
        at += long
        silences.append((at, at + gap))
        at += gap
    end = (at, at + fr(MARK_S))
    return Layout(rate=rate, window_s=w, f1=f1, f2=f2, sweep_s=long / float(rate), level_db=level, mark_db=mark,
                  start_mark=start, sweeps=tuple(sweeps), silences=tuple(silences), end_mark=end,
                  total=end[1] + fr(max(w, TAIL_S)), direction=way, reach=reach,
                  quiets=tuple((a + reach, b - reach) for a, b in silences))


def sweep_at(lay: Layout, t: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(the sweep's phase, rad, its frequency, Hz, and its size with the fades) t seconds after its first frame, by the
    formula: sweep_wave is size sin(phase). The phase of a falling sweep falls."""
    n, rate = lay.sweeps[0][1] - lay.sweeps[0][0], float(lay.rate)
    t = np.asarray(t, dtype=np.float64)
    if lay.direction == DOWN:
        t = (n - 1) / rate - t
    rise = (n / rate) / math.log(lay.f2 / lay.f1)              # the time in which the frequency rises e times
    turns = lay.f1 * rise * np.expm1(t / rise)
    end = lay.f1 * rise * math.expm1(n / rate / rise)
    i = min(n // 2, int(round(FADE_IN_CYCLES / lay.f1 * rate)))
    o = min(n // 2, max(1, int(round(FADE_OUT_S * rate))))
    k = t * rate
    size = 0.5 - 0.5 * np.cos(np.pi * np.clip((k + 0.5) / i, 0.0, 1.0))
    size = size * (0.5 + 0.5 * np.cos(np.pi * np.clip((k - (n - o) + 0.5) / o, 0.0, 1.0)))
    return 2.0 * np.pi * (turns - end) + END_PHASE, lay.f1 * np.exp(t / rise), size


def sweep_wave(lay: Layout) -> np.ndarray:
    """One sweep as made, at unit peak: float64, a frame a sample. The response is deconvolved against this."""
    phase, _, size = sweep_at(lay, np.arange(lay.sweeps[0][1] - lay.sweeps[0][0]) / float(lay.rate))
    return size * np.sin(phase)


def mark_wave(rate: int) -> np.ndarray:
    """A mark at unit peak: the header's pilot (dac.files.header)."""
    from dac.files import header as _H
    return _H._tone(int(rate), _H.PILOT_HZ, 0, _H._frames(MARK_S, int(rate)), 1.0)


@dataclass
class ResponseSignal(_M.PcmSignal):
    """The signal as sent, with its layout. `once`: it is played and read once from end to end, never as repeats of a
    period; `period` is its whole length."""
    layout: Optional[Layout] = None
    once = True

    def to_json(self) -> Dict[str, Any]:
        out = super().to_json()
        out["layout"] = self.layout.to_json() if self.layout is not None else None
        return out


PEAK_BLOCK, PEAK_EDGE = 1 << 16, 1 << 10


def _peak_between(x: np.ndarray) -> float:
    """The largest value between the samples x of a long signal, as a fraction of full scale: dac.levels.true_peak's, over
    blocks that overlap by PEAK_EDGE frames either side, whose own ends are not read."""
    best = 0.0
    omega = np.arange(PEAK_BLOCK // 2 + 1) * (2.0 * np.pi / PEAK_BLOCK)
    step = PEAK_BLOCK - 2 * PEAK_EDGE
    x = np.concatenate([np.zeros(PEAK_EDGE), x, np.zeros(PEAK_BLOCK)])
    inside = slice(PEAK_EDGE, PEAK_BLOCK - PEAK_EDGE)
    for a in range(0, len(x) - PEAK_BLOCK + 1, step):
        seg = x[a:a + PEAK_BLOCK]
        top = float(np.max(np.abs(seg)))
        if top < 0.5 * best:
            continue
        X = np.fft.rfft(seg)
        for j in range(16):
            best = max(best, float(np.max(np.abs(np.fft.irfft(X * np.exp(1j * omega * j / 16.0), PEAK_BLOCK)[inside]))))
    return best


def make(spec: _M.SignalSpec) -> ResponseSignal:
    """The signal of a description of the kind "response": level (dBFS), params windowS, sweeps, f1, lengthS and
    direction."""
    if spec.kind != KIND:
        raise ValueError(f"dac.signals.response makes the kind {KIND!r}, not {spec.kind!r}")
    lay = layout(spec)
    fs = _L.full_scale(spec.bits)
    amp = 10.0 ** (lay.level_db / 20.0)
    mono = np.zeros(lay.total, dtype=np.float64)
    mark = mark_wave(spec.rate) * 10.0 ** (lay.mark_db / 20.0) * fs
    for a, b in (lay.start_mark, lay.end_mark):
        mono[a:b] = mark
    x = sweep_wave(lay) * amp * fs
    for a, b in lay.sweeps:
        mono[a:b] = x
    ideal = np.zeros((lay.total, 2), dtype=np.float64)
    for c in range(2):
        if "LR"[c] in spec.channels:
            ideal[:, c] = mono
    dithered = spec.dither != "off"
    q = _D.quantise(ideal + _D.pass_dither(spec.seed, 0, lay.total, 2) if dithered else ideal, "nearest-even")
    top = int(np.max(np.abs(q)))
    if top > (1 << (spec.bits - 1)) - 1:
        raise SignalRefused("over_full_scale", f"The sweep's peak would reach {_W.db(lay.level_db, 'dB FS peak', signed=True)}, "
                                               "which is over full scale. Lower the DAC peak level.", peak=top / fs)
    codes = q.astype(np.int32)
    largest = top / fs
    # (the sweep ends at half the rate, where a sine's samples may all lie off its peaks, and its ends overshoot: the peak
    # between samples is that of the codes, not the sine's)
    peak = max(_peak_between(codes[:, c] / fs) for c in range(2) if "LR"[c] in spec.channels or c == 0)
    figs = _M.LevelFigures(peak_formula=amp, largest_sample=largest, true_peak=max(largest, peak),
                           rms_dbfs=max(_L.rms_dbfs(codes[:, c] / fs) for c in range(2)))
    ends = (_W.num(lay.f1, "Hz"), _W.num(lay.f2 / 1000.0, "kHz"))
    notes = [f"{'A logarithmic sweep' if len(lay.sweeps) == 1 else f'{len(lay.sweeps)} logarithmic sweeps'} from "
             f"{ends[lay.direction == DOWN]} to {ends[lay.direction == UP]} in {_W.num(lay.sweep_s, 's')}"
             f"{' each' * (len(lay.sweeps) != 1)}, between two marks."]
    return ResponseSignal(spec=spec, period=lay.total, ideal=ideal, codes=codes, lines=(), figures=figs,
                          looped=not dithered, notes=tuple(notes), digest=_M.digest(spec, codes), layout=lay)
