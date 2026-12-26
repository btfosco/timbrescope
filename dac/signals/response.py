"""The signal of the impulse and step response measurement: a logarithmic sweep between two marks, played once.

In order, from the signal's first frame (after a test file's header): LEAD_S of idle, in which nothing is read (a DAC
settles, and a reading may begin anywhere in it); the start mark; silence; the sweep; silence; the sweep and its silence
again, as many times as asked; the end mark; and a tail. The marks are the header's own pilot (997 Hz for a second,
its ends shaped by a raised cosine), so whatever carries the header carries them, at the sweep's level or the pilot's,
whichever is lower. Every silence is at least the window the response is read over and holds dither, never all-zero
codes: a DAC may mute on those. The tail is as long as the window (TAIL_S at least), for a player that ends a file
without playing out what its filter still holds.

The sweep is the exponential one of Farina (AES 108th Convention, 2000): its frequency rises by the same ratio in every
second, so the k-th harmonic of the device leaves a copy of the response at a fixed time before it (echo_lead). It runs from f1 to
TOP of the rate, just under half of it. Its level is constant; it is faded in over FADE_IN_CYCLES of f1 and out over
FADE_OUT_S, and its phase is set so that it ends at END_PHASE: with these the sweep's own spectrum holds within about a
decibel up to half the rate, where a longer fade, or another phase, leaves a hole that the response could not be read
in. (The figures are the program's own, found by trying every phase in steps of an eighth of a half turn, at 44.1 to
96 kHz and 3 to 60 s.)
"""
from __future__ import annotations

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

# The automatic length: the second harmonic's copy falls ECHO_CLEAR windows before the peak, within these.
ECHO_CLEAR = 1.2
AUTO_S = (10.0, 60.0)

# The layout.
LEAD_S = 3.0                    # the idle before the start mark
READ_BEFORE_S = 0.5             # a recording that is to hold it all begins at least this long before the start mark ...
READ_AFTER_S = 0.3              # ... and runs on this long after the end mark
MARK_S = _T.PILOT_S
GAP_LEAST_S = 0.5               # a silence is the window, at least this long ...
GAP_MORE_S = 0.25               # ... and this much more
TAIL_S = 2.0

# The sweep.
TOP = 0.4999                    # where it ends, as a share of the rate
FADE_IN_CYCLES = 2.0
FADE_OUT_S = 0.0005
END_PHASE = math.pi / 8.0


def echo_lead(length: float, order: float, f1: float, f2: float) -> float:
    """How far before the response the order-th harmonic's copy lies, in the unit of `length` (the sweep's)."""
    from qa403.response import echo_lead as lead
    return float(lead(length, order, f1, f2))


def auto_length_s(window_s: float, f1: float, f2: float) -> float:
    """A sweep's automatic length: long enough for the second harmonic's copy to fall outside the window, ECHO_CLEAR
    windows before the peak, between AUTO_S."""
    need = ECHO_CLEAR * float(window_s) * math.log(f2 / f1) / math.log(2.0)
    return float(math.ceil(10.0 * min(max(need, AUTO_S[0]), AUTO_S[1])) / 10.0)


@dataclass(frozen=True)
class Layout:
    """Where everything lies, in frames of the file's rate from the signal's first: each mark, each sweep and each
    silence as (first, one past the last)."""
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

    @property
    def seconds(self) -> float:
        return self.total / float(self.rate)

    def reading_s(self, lead_s: float) -> float:
        """How long a recording lasts that begins lead_s into the signal and holds everything read in it."""
        return self.end_mark[1] / float(self.rate) + READ_AFTER_S - float(lead_s)

    @property
    def begin_by(self) -> int:
        """The last frame a recording can begin at and still hold everything read in it."""
        return self.start_mark[0] - int(READ_BEFORE_S * self.rate)

    def to_json(self) -> Dict[str, Any]:
        def s(span):
            return {"startS": span[0] / self.rate, "seconds": (span[1] - span[0]) / self.rate}
        return {"rate": int(self.rate), "windowS": self.window_s, "startHz": self.f1, "stopHz": self.f2,
                "sweepS": self.sweep_s, "sweeps": len(self.sweeps), "levelDbfs": self.level_db,
                "marks": {"hz": float(_T.PILOT_HZ), "levelDbfs": self.mark_db, "start": s(self.start_mark),
                          "end": s(self.end_mark)},
                "sweepAt": [s(v) for v in self.sweeps], "silences": [s(v) for v in self.silences],
                "seconds": self.seconds}


def _within(v: Any, lo_hi: Tuple[float, float], what: str, unit: str) -> float:
    v = float(v)
    if not (math.isfinite(v) and lo_hi[0] - 1e-12 <= v <= lo_hi[1] + 1e-12):
        raise ValueError(f"{what} is {_W.num(lo_hi[0], unit)} to {_W.num(lo_hi[1], unit)}, not {_W.num(v, unit)}")
    return v


def layout(spec: _M.SignalSpec) -> Layout:
    """The layout of a description: its params windowS, sweeps, f1 and lengthS (0 or none: automatic_length)."""
    rate = int(spec.rate)
    w = _within(spec.p("windowS", WINDOW_DEFAULT_S), WINDOW_S, "the window", "s")
    n_sw = int(spec.p("sweeps", 1))
    if not SWEEPS[0] <= n_sw <= SWEEPS[1]:
        raise ValueError(f"the number of sweeps is {SWEEPS[0]} to {SWEEPS[1]}, not {n_sw}")
    f1 = _within(spec.p("f1", START_DEFAULT_HZ), START_HZ, "the start frequency", "Hz")
    f2 = TOP * rate
    asked = float(spec.p("lengthS", 0) or 0)
    t = _within(asked, LENGTH_S, "the sweep length", "s") if asked > 0 else auto_length_s(w, f1, f2)
    level = LEVEL_DEFAULT_DBFS if spec.level is None else float(spec.level)
    mark = min(level, float(_T.PILOT_DBFS))

    def fr(s: float) -> int:
        return int(math.ceil(s * rate - 1e-9))
    gap = fr(max(w, GAP_LEAST_S) + GAP_MORE_S)
    at = fr(LEAD_S)
    start = (at, at + fr(MARK_S))
    at = start[1]
    sweeps, silences = [], [(at, at + gap)]
    at += gap
    for _ in range(n_sw):
        sweeps.append((at, at + fr(t)))
        at += fr(t)
        silences.append((at, at + gap))
        at += gap
    end = (at, at + fr(MARK_S))
    return Layout(rate=rate, window_s=w, f1=f1, f2=f2, sweep_s=fr(t) / float(rate), level_db=level, mark_db=mark,
                  start_mark=start, sweeps=tuple(sweeps), silences=tuple(silences), end_mark=end,
                  total=end[1] + fr(max(w, TAIL_S)))


def sweep_wave(lay: Layout) -> np.ndarray:
    """One sweep as made, at unit peak: float64, a frame a sample. The response is deconvolved against this."""
    a, b = lay.sweeps[0]
    n, rate = b - a, float(lay.rate)
    rise = (n / rate) / math.log(lay.f2 / lay.f1)              # the time in which the frequency rises e times
    turns = lay.f1 * rise * np.expm1(np.arange(n) / rate / rise)
    end = lay.f1 * rise * math.expm1(n / rate / rise)
    x = np.sin(2.0 * np.pi * (turns - end) + END_PHASE)
    i = min(n // 2, int(round(FADE_IN_CYCLES / lay.f1 * rate)))
    x[:i] *= 0.5 - 0.5 * np.cos(np.pi * (np.arange(i) + 0.5) / i)
    o = min(n // 2, max(1, int(round(FADE_OUT_S * rate))))
    x[n - o:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(o) + 0.5) / o)
    return x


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


def make(spec: _M.SignalSpec) -> ResponseSignal:
    """The signal of a description of the kind "response": level (dBFS), params windowS, sweeps, f1 and lengthS."""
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
                                               "over full scale; lower its level.", peak=top / fs)
    codes = q.astype(np.int32)
    largest = top / fs
    # (every part is a sine of one level at a time: its peak between samples is the sine's, with the dither on it)
    figs = _M.LevelFigures(peak_formula=amp, largest_sample=largest, true_peak=max(amp, largest),
                           rms_dbfs=max(_L.rms_dbfs(codes[:, c] / fs) for c in range(2)))
    notes = [f"A sweep from {_W.num(lay.f1, 'Hz')} to {_W.num(lay.f2 / 1000.0, 'kHz')} in {_W.num(lay.sweep_s, 's')}, "
             f"{len(lay.sweeps)} time{'s' * (len(lay.sweeps) != 1)}, between two marks: played once."]
    return ResponseSignal(spec=spec, period=lay.total, ideal=ideal, codes=codes, lines=(), figures=figs,
                          looped=not dithered, notes=tuple(notes), digest=_M.digest(spec, codes), layout=lay)
