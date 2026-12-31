"""The impulse response of a DAC, with whatever plays to it, from one recording of the signal of dac.signals.response:
its envelope, the ringing times, the floor under them and the places where a device's distortion falls.

What is done, in order, for each input of the analyzer on its own [the program's own arrangement of textbook parts]:

1. The marks are found (dac.clock.marks), and each sweep, with the window either side of it and not a frame more, is
   resampled at the DAC's own instants (dac.clock.resample) and band-limited (band).
2. Each sweep is held against the one that was written (dac.sweepcheck): a stretch that is silent, broken or shifted ends
   the reading there. The response of such a recording is not the DAC's.
3. The clock's course is found from the marks and the sweeps together (dac.clock.wander), with how exactly it is known. A
   sweep that comes later or earlier than it can explain, by half a frame of the file or of the recording, whichever is
   shorter, is a step: frames were lost in the silence before it, or the clock moved there. The sweeps are resampled on
   that course, so each lies where it arrived, and averaged frame for frame.
4. The average is divided by the sweep as written, in the frequency domain (linear deconvolution: the transform is long
   enough for both). The file's codes repeat their spectrum above half the rate, and so the division holds past it: the
   band ends in a smooth fall that starts at half the rate and ends at BAND_OVER times it, not in an edge at it, so the
   band's own end adds next to no ringing. A bin the sweep hardly excites is not raised by more than WEAK of what its
   neighbours are (inverse). What all of this gives a perfect wire is read from one: the written sweep itself goes through
   steps 4 to 6 (_Plan.wire_read). A ringing time that is not clearly longer is the measurement's own.
5. Under the sweep's start nothing was played. There, for the impulse and the step, the high-pass that fits the response
   above it is put in (low_end): a coupling's, first or second-order.
6. The envelope is the analytic signal's magnitude, 0 dB at the impulse's peak. A response that reaches down to 0 Hz has an
   analytic signal that falls only as 1/t, whatever the device: at 10 ms it would stand at -57 dB under a perfect wire.
   So at a time t from the peak the envelope holds what lies above about CYCLES / t: what has gone through CYCLES cycles
   by then (Envelope), and nothing under the sweep's start. That is all the smoothing there is.
7. The floor is measured: the quiet stretches of the same recording, one a sweep, at the sweeps' own spacing, go through
   steps 3 to 6 as the sweeps do. With two sweeps or more, so do the differences between their own responses (_between),
   which hold the noise that is there only while something plays. The floor is the most that either gives in the window.
8. The k-th harmonic's copy of the response lies echo_lead from it. One sweep cannot tell what stands there from the
   response, so a ringing time that would end there is not given, and says why.
9. Every figure carries how far from it another run of the same filter may read, that run as noisy and as well timed as
   this one: a ringing time by the envelope's own slope and what the two runs' noise and clocks can move it by (_apart), the
   step's figures by reading them again with the recording's own noise added and the clock off as it may be.

Nothing here knows the DAC, the player or the filter."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import model as _M
from dac import sweepcheck as _CK
from dac import text as _W
from dac.clock import marks as _MK
from dac.clock import resample as _RS
from dac.clock import wander as _WD
from dac.clock.wander import told_from
from dac.errors import Refused
from dac.signals import response as _SR

LEVELS_DEFAULT = (-40.0, -60.0, -80.0, -100.0)
LEVEL_RANGE = (-160.0, -3.0)
LEVELS_MOST = 12

BAND_OVER = 1.2             # the band falls from half the rate to this times it ...
CAPTURE_SHARE = 0.96        # ... and no higher than this share of half the capture rate
WEAK = 0.25                 # a bin of the sweep under this share of its own course is not divided by in full
LOW_FROM = 1.3              # the response is read from this many times the sweep's start frequency ...
LOW_BLEND = 1.6             # ... wholly from this many times that
LOW_FIT_TO = 12.0           # the high-pass is fitted up to this many times the start frequency
LOW_FIT_LEAST_HZ = 150.0
LOW_BAD = 0.03              # a fit this far out (relative, RMS) is no plain high-pass
CYCLES = 5.0                # the envelope at t from the peak holds what lies above this over t (half of it at that)
CYCLES_WIDE = 0.2           # the rise's width (one sigma) as a share of its middle
ENV_FIRST_S = 0.00025       # nearer the peak than this the envelope changes over to the whole response
ENV_LOW = 2.5               # ... and it holds nothing under the sweep's start: its rise is centred no lower than this times it
CLEAR_DB = 6.0              # a level closer to the floor than this has no time (Channel.clear_db: nor one that noise can reach)
OWN_TIMES = 1.25            # a time no longer than this many times a perfect wire's is the measurement's own ...
OWN_UNDER = 0.5             # ... and one at whose place a perfect wire still stands at this share of the level, or over it
SURE = 3.5                  # two runs are taken to differ by no more than this many times the RMS of their difference
LEAK = 0.01                 # of the response there: what a difference between sweeps is not taken for noise under
HEARD_DB = 26.0             # a response whose peak stands less than this over its own usual size is none
SLIP_FAR_S = 0.05           # a time between the marks further off than this is a slip without looking any closer
FLOOR_READS = 4             # the floor is the most of this many arrangements of the quiet stretches
FLOOR_LEAST_S = 0.05        # a shorter window's floor is read over this
FADE_S = 0.01
ORDERS_MOST = 20
ECHO_NEAR_S = 0.004         # a copy is looked for this near its place
ECHO_LEAST_S = 0.002        # and takes up at least this either side of it
VIEW_UP = 8                 # the impulse and step views are read this much finer
VIEW_CUT_S = 0.05
VIEW_S = 0.010              # and shown this far either side of the peak, or the window where that is shorter
VIEW_POINTS = 4000
SETTLED_DB = -60.0          # the step has settled where the envelope has fallen under this for good
RING_OVER_DB = 10.0         # the ring's frequency is read where the envelope stands this far over the floor
STEP_READS = 8              # the step's figures are read again with this many pieces of the recording's own noise
STEP_SURE = 4.0             # ... and two runs may differ by this many times the RMS of their difference
CLOCK_READS = 4             # the clock's own error is drawn this many times for the ringing times
CLOCK_AT = 9                # ... at this many frequencies of each sweep
TRACE_POINTS = 600
ARRIVALS = 28               # the frequencies at which a sweep's arrival is read
ARRIVE_TO = 0.2             # ... up to this share of the rate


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

BELOW_FLOOR = "below the floor"
BEYOND_WINDOW = "longer than the window"
COPY = "not given: the time would end at the echo of harmonic {order}"
OWN_LIMIT = "the measurement's own limit"
OWN_LONGER = "not given: a perfect wire also reaches the end of the window"
CODES = {BELOW_FLOOR: "belowFloor", BEYOND_WINDOW: "beyondWindow", OWN_LIMIT: "analysisLimited", OWN_LONGER: "analysisLimited"}
CODE_COPY = "distortion"


@dataclass
class Times:
    """One level's ringing times on one channel. A time is None where there is none to give: `before_why` and
    `after_why` then say why (BELOW_FLOOR, BEYOND_WINDOW, OWN_LONGER, OWN_LIMIT with the most it can be in before_most_s, after_most_s,
    or COPY with its order in before_order, after_order). own: a perfect wire's time. less and more: how much shorter and how
    much longer another run of the same filter may read; tol: the larger of the two."""
    level_db: float
    before_s: Optional[float] = None
    after_s: Optional[float] = None
    before_why: str = ""
    after_why: str = ""
    before_order: Optional[int] = None
    after_order: Optional[int] = None
    over_floor_db: float = 0.0
    own_before_s: float = 0.0
    own_after_s: float = 0.0
    before_most_s: Optional[float] = None
    after_most_s: Optional[float] = None
    before_less_s: Optional[float] = None
    before_more_s: Optional[float] = None
    after_less_s: Optional[float] = None
    after_more_s: Optional[float] = None

    @property
    def before_own(self) -> bool:
        return self.before_why == OWN_LIMIT

    @property
    def after_own(self) -> bool:
        return self.after_why == OWN_LIMIT

    @property
    def before_tol_s(self) -> Optional[float]:
        return None if self.before_s is None else max(self.before_less_s, self.before_more_s)

    @property
    def after_tol_s(self) -> Optional[float]:
        return None if self.after_s is None else max(self.after_less_s, self.after_more_s)

    def to_json(self) -> Dict[str, Any]:
        def code(why, order):
            return CODE_COPY if order else CODES.get(why)
        return {"levelDb": self.level_db, "beforeMs": _ms(self.before_s), "afterMs": _ms(self.after_s),
                "beforeWhy": self.before_why or None, "afterWhy": self.after_why or None,
                "beforeCode": code(self.before_why, self.before_order), "afterCode": code(self.after_why, self.after_order),
                "beforeOrder": self.before_order, "afterOrder": self.after_order,
                "overFloorDb": _r(self.over_floor_db, 1), "ownBeforeMs": _ms(self.own_before_s),
                "ownAfterMs": _ms(self.own_after_s), "beforeAtMostMs": _ms(self.before_most_s),
                "afterAtMostMs": _ms(self.after_most_s),
                "beforeLessMs": _ms(self.before_less_s), "beforeMoreMs": _ms(self.before_more_s),
                "afterLessMs": _ms(self.after_less_s), "afterMoreMs": _ms(self.after_more_s),
                "beforeToleranceMs": _ms(self.before_tol_s), "afterToleranceMs": _ms(self.after_tol_s)}


@dataclass
class Channel:
    """One channel's response. trace and trace_even: (seconds from the peak, dB of the peak), in steps even in the time's
    logarithm and in the time; views: the impulse and the step for a graph; step: their figures, step_tol how far from each
    another run may read, step_order the harmonic whose copy lies where the step is read (None: none does); floor_db: the
    higher of what the silences give and of what the sweeps' own differences give (floor_sweeps_db, None of one sweep);
    clear_db: how far over it a level has to stand to have a time; peak_s: how much later the peak comes than the marks' own tone."""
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
    step_tol: Dict[str, Any]
    settled: Dict[str, Any]
    low: Dict[str, Any]
    weak_bins: int = 0
    step_order: Optional[int] = None
    floor_silences_db: float = 0.0
    floor_sweeps_db: Optional[float] = None
    clear_db: float = CLEAR_DB
    heard_s: float = 0.0                     # when, in the recording, the peak of a frame played at the signal's first came


WHOLE, SLIP, DROPOUT, NO_SIGNAL, NO_MARK, NOISY_MARK = "whole", "slip", "dropout", "noSignal", "noMark", "noisyMark"
STEP = "timingStep"                     # in a silence: frames lost there, or a clock that moved
NOT_WHOLE = (SLIP, DROPOUT, STEP)


@dataclass
class Verdict:
    """What one channel's recording is: `kind` WHOLE or why there is no response of it, `words` what was found; mark:
    which one was not found (NO_MARK) or not timed for the noise (NOISY_MARK); marks and timing: what the marks and the
    clock's course gave; unsure: the silences in which the timing does not tell half a frame; ends_hz: where the response of
    a lone sweep ends early, as a filter or a mute would end it (None: it does not, or other sweeps tell)."""
    kind: str
    words: str = ""
    mark: str = ""
    marks: Optional[_MK.MarksFit] = None
    timing: Dict[str, Any] = field(default_factory=dict)
    unsure: Tuple[int, ...] = ()
    ends_hz: Optional[float] = None


@dataclass
class Response:
    """What a recording gave. verdicts: each channel's; channels: the response of those that have one. `broken`: words,
    where frames were lost, played twice or silent on a channel and none has a response."""
    layout: _SR.Layout
    verdicts: Dict[str, Verdict] = field(default_factory=dict)
    channels: Dict[str, Channel] = field(default_factory=dict)
    band_hz: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    own_step: Dict[str, Any] = field(default_factory=dict)

    @property
    def broken(self) -> str:
        if self.channels:
            return ""
        return next((v.words for v in self.verdicts.values() if v.kind in NOT_WHOLE), "")

    @property
    def marks(self) -> Optional[_MK.MarksFit]:
        return self.timed.marks if self.timed is not None else None

    @property
    def timed(self) -> Optional[Verdict]:
        """The verdict the clock is told by: a channel's with a response, or any whose marks were found."""
        order = [self.verdicts[c] for c in self.channels] + list(self.verdicts.values())
        return next((v for v in order if v.marks is not None), None)

    @property
    def unsure(self) -> bool:
        """Whether every channel with a response leaves the timing of a silence untold."""
        got = [self.verdicts[c].unsure for c in self.channels]
        return bool(got) and all(got)


def _r(v: Optional[float], dp: int) -> Optional[float]:
    return None if v is None or not math.isfinite(float(v)) else round(float(v), dp)


def _ms(s: Optional[float]) -> Optional[float]:
    """Seconds as the record's milliseconds: more figures than a page writes, so that a time read from the record (the
    table) and one read from the result (the list) round to the same three figures."""
    return None if s is None else float(f"{1000.0 * float(s):.9g}")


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


def inverse(X: np.ndarray, f: np.ndarray, lay: _SR.Layout, amp: float, lo_hz: float, hi_hz: float) -> Tuple[np.ndarray, int]:
    """(1 / X from lo_hz to hi_hz and 0 elsewhere, how many bins between the sweep's own ends were held back). X: the
    spectrum of the written sweep of amplitude `amp`, sampled at the file's rate. A sweep's spectrum follows the time it
    spends at each frequency, amp / 2 sqrt(L / f), and its image above half the rate that of the frequency it mirrors.
    Where a bin lies under WEAK of that, the division is held to what it gives there, falling with the bin."""
    L = lay.sweep_s / math.log(lay.f2 / lay.f1)
    out = np.zeros(len(X), dtype=np.complex128)
    m = (f >= lo_hz) & (f < hi_hz) & (np.abs(X) > 0)
    g = np.abs(((f[m] + 0.5 * lay.rate) % lay.rate) - 0.5 * lay.rate)
    course = 0.5 * amp * lay.rate * np.sqrt(L / np.maximum(g, lay.f1))
    x = np.abs(X[m])
    held = np.minimum(1.0, x / (WEAK * course)) ** 2
    out[m] = held / X[m]
    return out, int(np.count_nonzero((held < 1.0) & (g >= LOW_FROM * lay.f1) & (f[m] <= lay.f2)))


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
    """(the response with its high-pass, the response without it), both from 0 Hz up: under LOW_FROM times the sweep's
    start the high-pass fitted, blended over to what was read by LOW_BLEND times that. Where none fits, what was read at
    the lowest frequency is held from there down, in both."""
    lo, up = LOW_FROM * f1, LOW_FROM * LOW_BLEND * f1
    s, p = low["scale"], low["p"]
    x = np.clip(np.log(np.maximum(f, 1e-12) / lo) / math.log(up / lo), 0.0, 1.0)
    w = 0.5 - 0.5 * np.cos(np.pi * x)
    n = int(np.searchsorted(f, up)) + 1
    view = H.copy()
    if not low["plain"]:
        near = (f >= lo) & (f <= up)
        held = np.mean(H[near]).real if np.any(near) else 0.0
        view[:n] = w[:n] * H[:n] + (1.0 - w[:n]) * held
        return view, view
    jf = 1j * np.maximum(f[:n], 1e-9)
    above = p[0] + p[3] * jf / s + p[4] * (jf / s) ** 2
    flat = 1.0 / above
    whole = 1.0 / (above + p[1] * s / jf + p[2] * (s / jf) ** 2)
    whole[f[:n] < 1e-6] = 0.0
    view[:n] = w[:n] * H[:n] + (1.0 - w[:n]) * whole
    jfa = 1j * np.maximum(f, 1e-9)
    env = H * (1.0 + low["a"] / jfa + low["b"] / jfa ** 2)
    env[:n] = w[:n] * env[:n] + (1.0 - w[:n]) * flat
    return view, env


class Envelope:
    """The analytic signal of responses of n samples at fo: at a time t from the peak (index 0, negative times at the end)
    of what lies above about CYCLES / t. It is made of a few analytic signals, each of what lies above a smooth rise an
    octave lower than the one before (0 to 1 over ten of its widths), that change over to each other as t doubles."""

    def __init__(self, n: int, fo: float, f1: float):
        self.n, self.fo = int(n), float(fo)
        self.f = np.arange(self.n // 2 + 1) * (self.fo / self.n)
        i = np.arange(self.n)
        self.t = np.minimum(i, self.n - i) / self.fo
        mids, t = [], ENV_FIRST_S
        least = ENV_LOW * f1
        while CYCLES / t > least and t < self.t.max():
            mids.append(CYCLES / t)
            t *= 2.0
        self.mids = mids + [least]

    def _rise(self, mid: float) -> np.ndarray:
        wide = 5.0 * CYCLES_WIDE * mid
        return 1.0 - _fall(self.f, max(0.0, mid - wide), mid + wide)

    def of(self, E: np.ndarray) -> np.ndarray:
        """The analytic signal of the response with spectrum E (an rfft's bins)."""
        n = self.n
        x = np.log2(np.maximum(self.t, 1e-9) / ENV_FIRST_S) + 1.0          # 0 to 1: from the whole response to the first
        out = np.zeros(n, dtype=np.complex128)
        for k in range(len(self.mids) + 1):
            last = k == len(self.mids)
            w = np.clip(1.0 - np.abs(x - k), 0.0, 1.0)
            if k == 0:
                w = np.clip(1.0 - x, 0.0, 1.0)
            if last:
                w = np.clip(x - (k - 1), 0.0, 1.0)
            at = np.flatnonzero(w)
            if not at.size:
                continue
            one = np.zeros(n, dtype=np.complex128)
            one[:len(E)] = 2.0 * E * (self._rise(self.mids[k - 1]) if k else 1.0)
            one[0] *= 0.5
            if n % 2 == 0:
                one[n // 2] *= 0.5
            w = w * w * (3.0 - 2.0 * w)
            out[at] += w[at] * np.fft.ifft(one)[at]
        return out


# ------------------------------------------------------------------------------------------------------- the times

def _outer(env: np.ndarray, fo: float, level: float, window: int, side: int) -> Tuple[Optional[float], bool]:
    """(the last instant, seconds from the peak, at which env (peak 1 at index 0, negative times at its end) is above
    `level` on one side (-1 before, 1 after) within `window` samples; whether it is the window's own end). None:
    above it nowhere on that side."""
    seg = env[1:window + 2] if side > 0 else env[-1:-window - 2:-1]
    i = np.flatnonzero(seg[:window] > level)
    if not i.size:
        return None, False
    k = int(i[-1])
    if k >= window - 1:
        return window / fo, True
    y0, y1 = float(seg[k]), float(seg[k + 1])
    part = (y0 - level) / (y0 - y1) if y0 > level >= y1 else 0.0
    return (k + 1 + part) / fo, False


def wire_sweep(P: "_Plan") -> np.ndarray:
    """A sweep's stretch as a perfect wire would leave it on the grid: the written sweep's frames, and nothing between them or
    round them."""
    y = np.zeros(P.n_y * P.m_g)
    a = P.reach * P.m_g
    y[a:a + P.n_sw * P.m_g:P.m_g] = _SR.sweep_wave(P.lay) * 10.0 ** (P.lay.level_db / 20.0) * P.m_g
    return y


# ------------------------------------------------------------------------------------------------------- repeatability

TOLERANCE_LEAST_S = 2e-5       # no time is given closer than about one frame of the file


def _apart(sigma: float, floor: float) -> float:
    """The most that the noise of two runs, each of RMS sigma and reaching up to `floor` in the window, moves one's envelope
    from the other's: SURE times the RMS of their difference, or twice the floor where that is less (steady lines stand at
    one level, and two of them at opposite phases differ by twice that)."""
    return min(2.0 * floor, SURE * math.sqrt(2.0) * sigma)


def _within_s(env: np.ndarray, moved: np.ndarray, fo: float, t: float, level: float, w_n: int, side: int) -> Tuple[float, float]:
    """(how much shorter, how much longer) than t another run may read a ringing time: where that run's envelope is within
    `moved` of this one's at every instant, its last one over the level lies no nearer than the last at which this one stands
    `moved` over the level, and no further than the last at which this one stands `moved` under it. A steep envelope holds
    its time closely, a slow one does not: that is the filter's own."""
    up, _ = _outer(env - moved, fo, level, w_n, side)
    down, _ = _outer(env + moved, fo, level, w_n, side)
    return max(TOLERANCE_LEAST_S, t - (up or 0.0)), max(TOLERANCE_LEAST_S, (down or 0.0) - t)


def _by_octaves(heard: Sequence[np.ndarray], fo: float, w_n: int) -> np.ndarray:
    """The RMS of the noise's envelopes `heard` at each distance from the peak, in octaves of it (it changes with the
    distance, for nearer the peak the envelope holds more of the low end), as an array like theirs."""
    n = len(heard[0])
    out = np.zeros(n)
    a = 0
    b = max(8, int(0.001 * fo))
    far = min(n // 2, max(w_n, int(FLOOR_LEAST_S * fo)) + 2)
    while a < n // 2:
        b = far if a < far <= 2 * b else min(b, n // 2)
        got = math.sqrt(float(np.mean([np.mean(np.square(np.concatenate([e[a:b], e[n - b:n - a]]))) for e in heard])))
        out[a:b] = out[n - b:n - a] = got
        a, b = b, 2 * b
    out[n // 2] = got
    return out


# ------------------------------------------------------------------------------------------------------- the step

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


def _summed(H: np.ndarray, n: int) -> np.ndarray:
    """The samples of a response (index 0 its time 0) weighted so that their running sum is its integral, exactly, at every
    frequency they hold."""
    x = 2.0 * np.pi * np.arange(len(H)) / n
    with np.errstate(divide="ignore", invalid="ignore"):
        w = np.where(x > 0, (1.0 - np.exp(-1j * x)) / (1j * np.where(x > 0, x, 1.0)), 1.0)
    return np.fft.irfft(H * w, n)


def _sagged(low: Dict[str, Any], t: np.ndarray) -> np.ndarray:
    """What the high-pass fitted (_low_end: 1 / (1 + a / jf + b / (jf)^2)) has taken from a step of 1 by t seconds after it."""
    A, B = 2.0 * math.pi * low["a"], (2.0 * math.pi) ** 2 * low["b"]
    d = np.sqrt(complex(A * A / 4.0 - B))
    p, q = -A / 2.0 + d, -A / 2.0 - d
    if abs(p - q) < 1e-6 * (abs(p) + 1e-9):
        left = (1.0 + p * t) * np.exp(p * t)
    else:
        left = (p * np.exp(p * t) - q * np.exp(q * t)) / (p - q)
    return np.where(t >= 0, 1.0 - np.real(left), 0.0)


def _top(y: np.ndarray) -> float:
    """The largest value of a curve between its points too, by the parabola through the highest three."""
    j = int(np.argmax(y))
    if not 0 < j < len(y) - 1:
        return float(y[j])
    a, b, c = (float(v) for v in y[j - 1:j + 2])
    bend = a - 2.0 * b + c
    return b - 0.125 * (a - c) ** 2 / bend if bend < 0 else b


def step_figures(view: np.ndarray, flat: np.ndarray, low: Optional[Dict[str, Any]], a: np.ndarray, fo: float,
                 window_s: float, floor_db: float, zones: Sequence[Tuple[float, float]], wire: Optional[np.ndarray] = None
                 ) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """(the impulse and the step for a graph, their figures, how the step was settled) of a response with its high-pass
    (view) and without it (flat), both as an rfft's bins on the grid of its analytic signal a (at fo). low: the high-pass
    (_low_end), None where there is none.

    The step is the integral over the window, from its start. Its settled level is what it stands at where the envelope
    has fallen under SETTLED_DB for good (or CLEAR_DB over the floor, where that is higher), with a coupling's high-pass
    taken out, so a filter that rings for seconds is read where it has done with it, and a coupling's sag is not. The sag
    is what the high-pass takes from the step by 1 to 3 ms after the edge. The ring's frequency is the middle, by power, of
    what is left of the response once its first ENV_FIRST_S have gone, for as long as it stands RING_OVER_DB over the
    floor and twice over a perfect wire's own envelope there (wire, on the grid of a); the zones (s, negative before the
    peak) are left out of it, as distortion may lie there."""
    n = len(a)
    env = np.abs(a) / max(abs(a[0]), 1e-300)
    w_s = max(float(window_s), VIEW_CUT_S)
    w_n = min(int(round(w_s * fo)), n // 2 - 2)
    out: Dict[str, Any] = {"stepRiseUs": None, "stepOvershootPct": None, "stepSagPct": None, "ringKhz": None}
    h = np.fft.irfft(flat, n)
    s = np.cumsum(np.concatenate([_summed(flat, n)[-w_n:], _summed(flat, n)[:w_n + 1]]))       # s[w_n]: time 0
    level_db = max(SETTLED_DB, floor_db + CLEAR_DB)
    t_set, over = _outer(env, fo, 10.0 ** (level_db / 20.0), w_n, 1)
    t_set = max(t_set or 0.0, 0.0005)
    done = not over and t_set < 0.9 * w_s
    a0 = w_n + int(t_set * fo)
    settled = float(np.mean(s[a0:])) if done else float(np.mean(s[-max(2, w_n // 10):]))
    k = min(n // 2, _good(int(VIEW_CUT_S * fo)))
    # the step near its edge, finer: what it stands at VIEW_CUT_S before, and the integral on from there
    fine, F = _finer(h, fo)
    m = len(fine) // 2
    x = _summed(np.fft.rfft(fine), len(fine)) / VIEW_UP
    x = np.concatenate([x[-m:], x[:m]])
    st = (float(s[w_n - k]) if w_n > k else 0.0) + np.cumsum(x) - float(x[0])
    peak = float(np.max(np.abs(h))) or 1.0
    ok = settled != 0 and abs(settled) > 0.02 * float(np.max(np.abs(st)))
    fits = low is not None and low["plain"]
    views = _views(view, h, st, low if fits else None, settled if ok else (float(np.max(np.abs(st))) or 1.0), peak, m, F, fo,
                   window_s)
    how = {"levelDb": round(level_db, 1), "fromMs": _ms(t_set) if done else None, "done": bool(done)}
    if ok and done:
        q = st / settled
        mid = np.flatnonzero((q[:-1] < 0.5) & (q[1:] >= 0.5))
        top = max(_top(q), float(np.max(s[w_n:])) / settled)
        if mid.size and top - 1.0 <= 1.0:
            j = int(mid[np.argmin(np.abs(mid - m))])
            lo = np.flatnonzero(q[:j + 1] < 0.1)
            hi = np.flatnonzero(q[j:] >= 0.9)
            if lo.size and hi.size:
                i0, i1 = int(lo[-1]), j + int(hi[0]) - 1
                t10 = i0 + (0.1 - q[i0]) / (q[i0 + 1] - q[i0])
                t90 = i1 + (0.9 - q[i1]) / (q[i1 + 1] - q[i1])
                out["stepRiseUs"] = (t90 - t10) / F * 1e6
                out["stepOvershootPct"] = 100.0 * max(0.0, top - 1.0)
                if fits:
                    out["stepSagPct"] = 100.0 * float(np.median(_sagged(low, np.linspace(0.001, 0.003, 201))))
    out["ringKhz"] = _ring_khz(a, env, fo, w_n, floor_db, zones, wire)
    return views, out, how


def _ring_khz(a: np.ndarray, env: np.ndarray, fo: float, w_n: int, floor_db: float, zones: Sequence[Tuple[float, float]],
              wire: Optional[np.ndarray]) -> Optional[float]:
    if wire is None:
        return None
    n = len(a)
    first = max(2, int(math.ceil(ENV_FIRST_S * fo)))
    level = 10.0 ** (max(floor_db + RING_OVER_DB, -100.0) / 20.0)
    r = 0.0 + 0.0j
    held = 0
    for side in (1, -1):
        t, _ = _outer(env, fo, level, w_n, side)
        k = int((t or 0.0) * fo)
        if k <= first + 8:
            continue
        i = np.arange(first, k)
        at = i if side > 0 else n - i
        keep = env[at] > 2.0 * wire[at]                                     # (the band's own end is no ring)
        for z0, z1 in zones:
            keep &= ~((side * i / fo >= z0 - 1e-3) & (side * i / fo <= z1 + 1e-3))
        i = i[keep]
        held += len(i)
        p, q = (a[i], a[i + 1]) if side > 0 else (a[n - i - 1], a[n - i])
        r += complex(np.sum(q * np.conj(p)))
    if not held or r == 0:
        return None
    hz = float(np.angle(r)) / (2.0 * math.pi) * fo
    # (three cycles of it at least, or it is no ring)
    return hz / 1000.0 if hz > 0 and held / fo * hz >= 3.0 else None


def _views(view: np.ndarray, h: np.ndarray, st: np.ndarray, low: Optional[Dict[str, Any]], settled: float, peak: float, m: int,
           F: int, fo: float, window_s: float) -> Dict[str, Any]:
    """The impulse and the step to be drawn, VIEW_S either side of the peak: the step as it is, its high-pass with it, over
    the settled level the figures are read against. h: the response without its high-pass; st: its step, finer (at F, its
    edge at m)."""
    lost = np.zeros(len(st))
    if low is not None:
        near = np.concatenate([h[-(m // VIEW_UP):], h[:m // VIEW_UP]])
        gone = _sagged(low, np.arange(len(near)) / fo)
        size = _good(2 * len(near))
        lost = np.fft.irfft(np.fft.rfft(near, size) * np.fft.rfft(gone, size), size)[:len(near)]
        lost = np.interp(np.arange(len(st)) / VIEW_UP, np.arange(len(near)), lost)
    hv, _ = _finer(np.fft.irfft(view, len(h)), fo)
    hv = np.concatenate([hv[-m:], hv[:m]])
    r = max(8, min(m - 1, int(min(VIEW_S, window_s) * F)))
    every = max(1, int(math.ceil(2 * r / VIEW_POINTS)))
    i = np.arange(m - r, m + r + 1, every)
    return {"t0Ms": -r / F * 1000.0, "dtMs": every / F * 1000.0, "h": [round(float(v), 5) for v in hv[i] / peak],
            "step": [round(float(v), 5) for v in (st - lost)[i] / settled]}


# ------------------------------------------------------------------------------------------------------- the analysis

def _density(x: np.ndarray, fs: int) -> Tuple[np.ndarray, np.ndarray]:
    """The one-sided power density of a silence, V^2/Hz: Hann-windowed blocks overlapping by half."""
    n = min(len(x), 1 << int(math.floor(math.log2(max(256, min(len(x) / 4.0, 0.2 * fs))))))
    w = np.hanning(n + 1)[:n]
    x = x - np.mean(x)
    got = [np.abs(np.fft.rfft(w * x[i:i + n])) ** 2 for i in range(0, len(x) - n + 1, n // 2)]
    return np.fft.rfftfreq(n, 1.0 / fs), np.mean(got, axis=0) * 2.0 / (fs * float(np.sum(w * w)))


class _Plan:
    """What every channel's analysis shares: the grids, the written sweep's inverse, a perfect wire's own figures."""

    def __init__(self, lay: _SR.Layout, fs: int, levels: Sequence[float]):
        self.lay, self.fs, self.levels = lay, int(fs), list(levels)
        rate = lay.rate
        self.lo, self.hi = band(rate, fs)
        self.fs_g = _RS.grid_rate(rate, fs, "pcm")
        self.m_g = self.fs_g // rate
        self.m_o = min(2, self.m_g)
        self.fo = float(self.m_o * rate)
        self.kt = _RS.kernel_table(fs, self.fs_g)
        self.n_sw = lay.sweeps[0][1] - lay.sweeps[0][0]
        self.reach = lay.reach
        self.n_y = self.n_sw + 2 * self.reach                  # frames of the DAC's rate read for a sweep, and no more
        self.n_b = _good(self.n_y + int(0.02 * rate))          # ... and the length of their transform, zeros after them
        self.f_b = np.arange(self.n_b * self.m_o // 2 + 1) * (rate / float(self.n_b))
        self.cut = _fall(self.f_b, self.lo, self.hi)
        self.n_h = _good(self.n_y + self.n_sw) * self.m_o
        self.f = np.arange(self.n_h // 2 + 1) * (self.fo / self.n_h)
        amp = 10.0 ** (lay.level_db / 20.0)
        stuffed = np.zeros(self.n_h)
        stuffed[: self.n_sw * self.m_o: self.m_o] = _SR.sweep_wave(lay) * amp
        X = np.fft.rfft(stuffed)
        # (a response's sample at fo is fo times the integral's: so that a wire's spectrum is 1)
        inv, self.weak = inverse(X, self.f, lay, amp, 0.5 * lay.f1, self.hi)
        self.inv = inv * np.exp(2j * np.pi * self.f * self.reach / rate) / self.m_o
        # what is kept of a response: the window and, for the copies near it, half as much again
        self.far_s = max(1.5 * lay.window_s + 0.4, 1.0)
        self.w_n = max(2, int(round(lay.window_s * self.fo)))
        half = min(int(self.far_s * self.fo), self.n_h // 2 - 2)
        self.n = _good(2 * half)
        self.half = min(self.n // 2, self.n_h // 2)
        self.E = Envelope(self.n, self.fo, lay.f1)
        r = max(8, int(0.05 * self.fo))
        g = np.ones(self.half)
        g[-r:] = 0.5 + 0.5 * np.cos(np.pi * (np.arange(r) + 0.5) / r)
        self.gate = g
        self.wire_read()

    def wire_read(self) -> None:
        """What this measurement gives a perfect wire, by the same sweep, stretch, inverse and envelope as the recording's:
        own, its ringing times at each level (before the peak, after it), own_step, its step figures, and wire, its envelope.
        (Alike sweeps average to one of them, so it is the same for any number.)"""
        fo = self.fo
        K = self.kept(self.response(self.banded(wire_sweep(self), 0.0)))
        a = self.E.of(K)
        self.wire = np.abs(a) / abs(a[0])
        self.own = [tuple(float(_outer(self.wire, fo, 10.0 ** (lv / 20.0), self.w_n, side)[0] or 0.0) for side in (-1, 1))
                    for lv in self.levels]
        low = _low_end(K, self.E.f, self.lay.f1)
        view, flat = _filled(K, self.E.f, self.lay.f1, low)
        step = step_figures(view, flat, low, a, fo, self.lay.window_s, -140.0, ())[1]
        self.own_step = {k: None if v is None else float(v) for k, v in step.items()}

    def read(self, x: np.ndarray, clock: _M.ClockFit, first: int, n: int, late=None) -> np.ndarray:
        """n frames of the DAC's rate from the signal's frame `first`, on the grid, each where `late` (us at given
        instants of the signal) says it came."""
        t = first / float(self.lay.rate) + np.arange(n * self.m_g, dtype=np.float64) / float(self.fs_g)
        if late is not None:
            at = np.linspace(t[0], t[-1], 257)
            t = t + 1e-6 * np.interp(t, at, late(at))
        return _RS.resample(x, np.asarray(clock.capture_frame(t), dtype=np.float64), self.kt)

    def banded(self, y: np.ndarray, rest: Optional[float] = None) -> np.ndarray:
        """A stretch read (n_y frames on the grid) in the band, at fo: what it stands at in silence (its mean where not
        given) taken off, its ends faded where nothing is read, zeros after it."""
        y = y - (np.mean(y) if rest is None else rest)
        r = int(FADE_S * self.fs_g)
        up = 0.5 - 0.5 * np.cos(np.pi * (np.arange(r) + 0.5) / r)
        y[:r] *= up
        y[-r:] *= up[::-1]
        Y = np.fft.rfft(y, self.n_b * self.m_g)[:len(self.cut)] * self.cut * (self.m_o / self.m_g)
        if len(Y) < len(self.cut):
            Y = np.concatenate([Y, np.zeros(len(self.cut) - len(Y))])
        return np.fft.irfft(Y, self.n_b * self.m_o)

    def response(self, y: np.ndarray) -> np.ndarray:
        """The spectrum of the response of a banded stretch, time 0 where the written sweep would come without delay."""
        return np.fft.rfft(y, self.n_h) * self.inv

    def kept(self, H: np.ndarray) -> np.ndarray:
        """The part of a response round its time 0 that is kept, as a spectrum on the envelope's grid."""
        h = np.fft.irfft(H, self.n_h)
        out = np.zeros(self.n)
        out[:self.half] = h[:self.half] * self.gate
        out[-self.half:] += h[-self.half:] * self.gate[::-1]
        return np.fft.rfft(out)


def analyse(left: np.ndarray, right: np.ndarray, fs: int, lay: _SR.Layout, played_from: float,
            levels: Sequence[float] = LEVELS_DEFAULT, channels: Sequence[str] = ("L", "R"),
            progress: Optional[Callable[[str], None]] = None) -> Response:
    """The response a recording holds, for the signal laid out by `lay`: played_from the signal's frame at the record's
    first. Each of `channels` is read on its own, from its own marks: nothing on one of them says anything of the other."""
    levels = sorted({float(v) for v in levels}, reverse=True)
    P = _Plan(lay, int(fs), levels)
    out = Response(layout=lay, band_hz=(lay.f1, P.lo, P.hi), own_step=P.own_step)
    for c, x in (("L", left), ("R", right)):
        if c not in channels:
            continue
        if progress is not None:
            progress(c)
        got, out.verdicts[c] = _channel(c, np.asarray(x, dtype=np.float64), P, float(played_from))
        if got is not None:
            out.channels[c] = got
    return out


def _peak(h: np.ndarray, fo: float) -> Tuple[float, float]:
    """(when, s, the largest swing of a response (index 0 its time 0) comes, between samples; its sign)."""
    n = len(h)
    k = int(np.argmax(np.abs(h)))
    near, _ = _finer(np.roll(h, -k), fo)
    span = 2 * VIEW_UP
    cand = np.concatenate([near[-span:], near[:span + 1]])
    j = int(np.argmax(np.abs(cand)))
    d = 0.0
    if 0 < j < len(cand) - 1:
        y0, y1, y2 = (abs(float(v)) for v in cand[j - 1:j + 2])
        d = 0.5 * (y0 - y2) / (y0 - 2.0 * y1 + y2) if (y0 - 2.0 * y1 + y2) != 0 else 0.0
    return ((k if k <= n // 2 else k - n) + (j - span + d) / VIEW_UP) / fo, 1.0 if float(cand[j]) >= 0 else -1.0


def _arrivals(h: np.ndarray, t0: float, P: _Plan, span: Tuple[int, int], density, swing: float) -> _WD.Sweep:
    """When one sweep comes at each of a few frequencies, by the phase of its response there. density: the silence's;
    swing: the sweep's peak as recorded, V."""
    lay, fo = P.lay, P.fo
    r = int(min(0.05, 0.9 * P.reach / lay.rate) * fo)
    n = _good(max(4 * r, int(0.4 * fo)))
    k = int(round(t0 * fo))
    g = np.arange(-r, r)
    seg = np.zeros(n)
    seg[g % n] = h[(k + g) % len(h)] * (0.5 + 0.5 * np.cos(np.pi * g / float(r))) ** 0.5
    f = np.arange(n // 2 + 1) * fo / n
    G = np.fft.rfft(seg)
    lo, hi = max(150.0, 4.0 * lay.f1), min(ARRIVE_TO * lay.rate, 0.4 * lay.f2)
    from dac import thresholds as _T
    hz0 = float(_T.PILOT_HZ)
    hz = np.unique(np.concatenate([np.geomspace(lo, hz0, ARRIVALS // 3), np.geomspace(hz0, hi, ARRIVALS - ARRIVALS // 3)]))
    base = float(np.angle(np.sum(G[(f > 0.8 * hz0) & (f < 1.25 * hz0)])))
    turned = abs(base) > math.pi / 2.0
    G = G * (-1.0 if turned else 1.0)
    m = (f > 0.6 * lo) & (f < 1.3 * hi)
    ph = np.unwrap(np.angle(G[m]))
    ph -= 2.0 * math.pi * round(float(np.interp(hz0, f[m], ph)) / (2.0 * math.pi))
    late = -ph / (2.0 * math.pi * f[m])
    L = lay.sweep_s / math.log(lay.f2 / lay.f1)
    fd, S = density
    out, sig = [], []
    for v in hz:
        d = max(0.05 * v, 1.6 * fo / n)
        q = np.abs(f[m] - v) <= d
        out.append(k / fo + float(np.mean(late[q])))
        sig.append(math.sqrt(float(np.interp(v, fd, S)) * v / (max(swing, 1e-12) ** 2 * L * 2.0 * d)) / (2.0 * math.pi * v))
    rise = L * np.log(hz / lay.f1)
    at = span[0] / lay.rate + (lay.sweep_s - rise if lay.direction == _SR.DOWN else rise)
    return _WD.Sweep(at=at, hz=hz, late=1e6 * np.array(out), sigma=1e6 * np.array(sig))


def _place(lay: _SR.Layout, g: int) -> str:
    """A silence by what lies either side of it."""
    n = len(lay.sweeps)

    def sweep(i):
        return f"sweep {i}" if n > 1 else "the sweep"
    if g == 0:
        return f"between the start mark and {sweep(1)}"
    return f"between {sweep(n)} and the end mark" if g == n else f"between {sweep(g)} and {sweep(g + 1)}"


def slip_words(late_s: float, rate: int, where: str) -> str:
    """What a slip was, for a person: everything after it came late_s later than the clock says (negative: earlier, for
    frames were lost)."""
    n = abs(late_s) * rate
    k = int(round(n))
    if abs(n - k) <= max(0.25, 0.01 * n) and k:
        what = f"{k} sample{'s' * (k != 1)} {'lost' if late_s < 0 else 'repeated'}"
    else:
        what = f"{_W.num(abs(late_s) * 1e6, 'µs')} {'lost' if late_s < 0 else 'added'}"
    return f"{what} {where}"


STEP_MORE = ", or the DAC's clock shifted"


def _in_sweep(lay: _SR.Layout, i: int, b: _CK.Break) -> str:
    """A break inside a sweep, in words."""
    where = f"sweep {i + 1}" if len(lay.sweeps) > 1 else "the sweep"
    at = f"{_W.num(b.at, 's', n=3)} into {where}"
    if b.kind == "silent":
        return f"silent for {_W.num(1000.0 * b.long_s, 'ms', n=3)}, {at}"
    if b.kind == "slip":
        return slip_words(b.long_s, lay.rate, at)
    return f"a break {at}"


def _channel(c: str, x: np.ndarray, P: _Plan, played_from: float) -> Tuple[Optional[Channel], Verdict]:
    lay, fo, rate = P.lay, P.fo, P.lay.rate
    if not np.any(x) or not np.all(np.isfinite(x)):
        return None, Verdict(NO_SIGNAL, "no signal")
    try:
        mk = _MK.fit_marks(x, P.fs, rate, lay.start_mark, lay.end_mark, played_from)
    except Refused as e:
        which = str(e.details.get("mark") or "start")
        return None, Verdict(NOISY_MARK if e.code == "mark_noisy" else NO_MARK, e.words, mark=which)
    clock = mk.base_clock()
    v = Verdict(WHOLE, marks=mk)
    if abs(mk.off_s) > max(SLIP_FAR_S, 5.0 * mk.off_sigma_s):
        v.kind, v.words = SLIP, slip_words(-mk.off_s, rate, "between the two marks")
        return None, v
    # the silence's own noise
    q0, q1 = lay.quiets[0]
    kq = [int(round(float(k))) for k in clock.capture_frame(np.array([q0 / rate, q1 / rate]))]
    quiet = x[max(0, kq[0]):kq[1]]
    rest = float(np.mean(quiet))
    density = _density(quiet, P.fs)
    in_band = density[0] < P.hi
    noise = math.sqrt(float(np.sum(density[1][in_band])) * float(density[0][1]))
    # each sweep as it came
    read, sweeps, gains = [], [], []
    r0 = P.reach * P.m_o
    for i, span in enumerate(lay.sweeps):
        y = P.banded(P.read(x, clock, span[0] - P.reach, P.n_y), rest)
        h = np.fft.irfft(P.response(y), P.n_h)
        near = int((P.reach / rate) * fo)
        kept = np.concatenate([h[:near], h[-near:]])
        if _db(float(np.max(np.abs(kept)))) - _db(float(np.median(np.abs(kept)))) < HEARD_DB:
            v.kind, v.words = NO_SIGNAL, "no signal"
            return None, v
        t0, _ = _peak(h, fo)
        body = y[r0:r0 + P.n_sw * P.m_o + int(0.02 * fo)]
        found, gain = _CK.check(body, fo, lay, t0, noise)
        if found:
            b = found[0]
            v.kind = SLIP if b.kind == "slip" else DROPOUT
            if b.kind == "broken" and abs(mk.off_s) >= max(0.5 / rate, 5.0 * mk.off_sigma_s):
                # (too near the sweep's end for its own phase to say how much: the marks say)
                b = _CK.Break(at=b.at, kind="slip", long_s=-mk.off_s)
                v.kind = SLIP
            v.words = _in_sweep(lay, i, b) + (f", and {len(found) - 1} more" if len(found) > 1 else "")
            return None, v
        gains.append(gain)
        swing = float(np.median(np.abs(gain.g)))
        sweeps.append(_arrivals(h, t0, P, span, density, swing))
    if len(gains) == 1:
        v.ends_hz = _CK.ends_at(gains[0], min(P.lo, 0.5 * rate), fo, noise)
    for i, b in _CK.compare(gains, fo, noise):
        v.kind, v.words = DROPOUT, _in_sweep(lay, i, b)
        return None, v
    # the clock's course, and the silences
    base_ratio = float(clock.a[1])
    marks = []
    for m in (mk.start, mk.end):
        there = float(clock.dac_time(m.at))
        marks.append((there, 1e6 * (there - m.t), 1e6 * m.sigma_s, 1e6 * (base_ratio - m.ratio), 1e6 * m.sigma_ratio))
    from dac import thresholds as _T
    way = _WD.course(marks, sweeps, float(_T.PILOT_HZ))
    frame_us = 1e6 / max(rate, P.fs)                    # (either may lose a frame: the shorter of the two)
    said = _WD.told(way.steps, way.steps_sigma, frame_us)
    v.timing = {"walkPpm": way.walk, "ratioSigmaPpm": float(np.max(way.ratio_sigma)),
                "silences": [{"offUs": float(s), "sigmaUs": float(q), "said": w or "whole"}
                             for s, q, w in zip(way.steps, way.steps_sigma, said)]}
    if "step" in said:
        g = said.index("step")
        more = said.count("step") - 1
        v.kind = STEP
        v.words = slip_words(1e-6 * float(way.steps[g]), rate, _place(lay, g)) + STEP_MORE + (
            f" ({more} more silence{'s are' if more > 1 else ' is'} affected)" if more else "")
        return None, v
    v.unsure = tuple(i for i, w in enumerate(said) if w)
    # each sweep, and the quiet stretch before it and after it, where it came
    n_s = len(lay.sweeps)
    total = None
    long_q = lay.quiets[0][1] - lay.quiets[0][0]
    before, after, each = [], [], []
    first = None
    for i, (a, _) in enumerate(lay.sweeps):
        def late(t, i=i):
            return way.late(i, t)
        y = P.read(x, clock, a - P.reach, P.n_y, late)
        total = y if total is None else total + y
        if n_s > 1:
            one = P.response(P.banded(y.copy()))
            first = _peak(np.fft.irfft(one, P.n_h), fo)[0] if first is None else first
            each.append(P.kept(one * np.exp(2j * np.pi * P.f * first)))
        before.append(P.read(x, clock, lay.quiets[i][0], long_q, late))
        after.append(P.read(x, clock, lay.quiets[i + 1][0], long_q, late))
    H = P.response(P.banded(total / n_s))
    t0, sign = _peak(np.fft.irfft(H, P.n_h), fo)
    turn = np.exp(2j * np.pi * P.f * t0) * sign
    K = P.kept(H * turn)
    noises = [P.kept(P.response(P.banded(q)) * turn) for q in _quiets(before, after, P)]
    between = _between([k * (np.exp(2j * np.pi * P.E.f * (t0 - first)) * sign) for k in each], K, P) if n_s > 1 else []
    got = _one(c, K, noises, between, _lowered(before, P), P, t0, sign, v, way)
    got.heard_s = mk.start.at / P.fs - mk.start.t + t0
    return got, v


def _quiets(before: Sequence[np.ndarray], after: Sequence[np.ndarray], P: _Plan) -> List[np.ndarray]:
    """Recordings as long as a sweep's made of the quiet stretches alone, averaged as the sweeps are: each stretch lies as
    far from its sweep as the next sweep's from it, so what repeats in step with the sweeps does so here. An average is
    laid end to end, turned over by chance and passing into the next by equal powers, as often as a sweep's length
    needs."""
    n = P.n_y * P.m_g
    sets = [np.mean(np.stack(q), axis=0) for q in (before, after)]
    long = len(sets[0])
    r = long // 5
    up = np.sin(0.5 * np.pi * (np.arange(r) + 0.5) / r)
    w = np.ones(long)
    w[:r], w[-r:] = up, up[::-1]
    sets = [(q - np.mean(q)) * w for q in sets]
    step = long - r
    rng = np.random.default_rng(12)
    out = []
    for k in range(FLOOR_READS if n < 6e6 else 2):
        y = np.zeros(n + 2 * long)
        at = int(rng.integers(0, step))
        i = k
        while at + long <= len(y):
            y[at:at + long] += sets[i % 2] * (1.0 if rng.random() < 0.5 else -1.0)
            at += step
            i += 1
        out.append(y[long:long + n])
    return out


def _between(each: Sequence[np.ndarray], K: np.ndarray, P: _Plan) -> List[np.ndarray]:
    """The noise in the average K of the sweeps' responses `each`, by what they differ in: half of them against the other half,
    in as many ways as FLOOR_READS (what is the same in each is gone, and what is not stands as high as it does in the average).
    What a level that drifts and a clock that wanders leave between the sweeps goes with the response itself, by a gain and a
    delay that change slowly along the sweep: that is fitted, and taken off."""
    n = len(each)
    f = P.E.f
    m = (f >= LOW_FROM * P.lay.f1) & (f < P.hi)
    x = np.log(np.maximum(f, 1e-9) / P.lay.f1) / math.log(P.hi / P.lay.f1)            # 0 to 1 over the band
    bins = np.minimum((400 * x[m]).astype(int), 399)
    w = 2.0 * np.pi * f / (2.0 * np.pi * P.hi)
    p2 = np.abs(K[m]) ** 2
    size = np.bincount(bins, p2, 400), np.bincount(bins, p2 * w[m] ** 2, 400)
    used = size[0] > 0
    mid = (np.arange(400) + 0.5) / 400
    out = []
    for way in range(1, min(n, FLOOR_READS + 1)):
        sign = np.array([(-1.0) ** bin(i & way).count("1") for i in range(n)])
        sign -= np.mean(sign)
        sign /= math.sqrt(float(np.sum(sign ** 2)) * n)
        R = sum(s * k for s, k in zip(sign, each))
        both = np.conj(K[m]) * R[m]
        took = np.zeros(len(f), dtype=np.complex128)
        for part, power, got, terms in ((1.0, size[0], np.bincount(bins, both.real, 400), 3),
                                        (1j, size[1], np.bincount(bins, both.imag * w[m], 400), 6)):
            A = np.vander(mid[used], terms) * np.sqrt(power[used])[:, None]
            c = np.linalg.lstsq(A, got[used] / np.sqrt(np.maximum(power[used], 1e-300)), rcond=None)[0]
            took += part * np.polyval(c, x) * (1.0 if part == 1.0 else w)
        out.append(R - np.where(m, took, 0.0) * K)
    return out


def _clock_errors(way: _WD.Course, K: np.ndarray, P: _Plan, many: int) -> List[np.ndarray]:
    """What a response's bins may be turned and lowered by for the clock's course being known only so well: `many` draws from the
    course's own covariance (dac.clock.wander), over the sweeps as they are averaged. The delay they share is no error: the
    response is read from its own peak."""
    lay, f = P.lay, P.E.f
    hz = np.geomspace(lay.f1, lay.f2, CLOCK_AT)
    rise = lay.sweep_s / math.log(lay.f2 / lay.f1) * np.log(hz / lay.f1)
    at = lay.sweep_s - rise if lay.direction == _SR.DOWN else rise
    C = way.late_covariance([a / float(lay.rate) + at for a, _ in lay.sweeps])
    size, axes = np.linalg.eigh(0.5 * (C + C.T))
    root = axes * np.sqrt(np.maximum(size, 0.0))
    rng = np.random.default_rng(7)
    x, xk = np.log(np.clip(f, lay.f1, lay.f2)), np.log(hz)
    w = np.abs(K) ** 2 * f * f
    out = []
    for _ in range(many):
        late = 1e-6 * (root @ rng.normal(size=root.shape[1])).reshape(len(lay.sweeps), CLOCK_AT)
        mean = np.interp(x, xk, np.mean(late, axis=0))
        mean -= float(np.sum(w * mean) / np.sum(w))
        out.append(np.exp(-2j * np.pi * f * mean) * (1.0 - 0.5 * (2.0 * np.pi * f) ** 2 * np.interp(x, xk, np.var(late, axis=0))))
    return out


def _lowered(quiet: Sequence[np.ndarray], P: _Plan) -> float:
    """By how much averaging lowered the noise, dB, as measured: the quiet stretches' own power through the sweep's inverse,
    each on its own against their average."""
    if len(quiet) < 2:
        return 0.0
    n = _good(len(quiet[0]))
    w = np.hanning(len(quiet[0]) + 2)[1:-1]
    f = np.arange(n // 2 + 1) * P.fs_g / float(n)
    m = (f > ENV_LOW * P.lay.f1) & (f < P.hi)
    weight = f[m] * _fall(f[m], P.lo, P.hi) ** 2                # (a logarithmic sweep's inverse, in power)
    each = [np.abs(np.fft.rfft((q - np.mean(q)) * w, n)[m]) ** 2 for q in quiet]
    whole = np.abs(np.fft.rfft((np.mean(np.stack(quiet), axis=0) - np.mean(quiet)) * w, n)[m]) ** 2
    return 10.0 * math.log10(float(np.sum(np.mean(each, axis=0) * weight)) / max(float(np.sum(whole * weight)), 1e-300))


def _one(c: str, K: np.ndarray, noises: Sequence[np.ndarray], between: Sequence[np.ndarray], lowered: float, P: _Plan, t0: float,
         sign: float, v: Verdict, way: _WD.Course) -> Channel:
    lay, fo, w_n = P.lay, P.fo, P.w_n
    a = P.E.of(K)
    peak = float(np.fft.irfft(K, P.n)[0])
    size = abs(a[0])
    env = np.abs(a) / size
    # the noise, as the response is read: in the silences, and between the sweeps
    reach = max(w_n, int(FLOOR_LEAST_S * fo))
    heard = [np.abs(P.E.of(q)) / size for q in noises]

    def within(e):
        return np.concatenate([e[1:reach + 1], e[-reach:]])
    quiet_db = _db(max(float(np.max(within(e))) for e in heard))
    rms = _by_octaves(heard, fo, w_n)
    noise = math.sqrt(float(np.mean([np.mean(within(e) ** 2) for e in heard])))
    sweeps_db = None
    if between:
        most, usual = _noise_between([np.abs(P.E.of(q)) / size for q in between], env, fo, within)
        sweeps_db = _db(most)
        if usual > noise:
            if usual > 1.1 * noise:
                noises = between
            rms, noise = rms * (usual / noise), usual
    floor_db = quiet_db if sweeps_db is None else max(quiet_db, sweeps_db)
    floor = 10.0 ** (floor_db / 20.0)
    clock = _clock_errors(way, K, P, STEP_READS if P.n < 1 << 20 else 4)
    off = np.sqrt(np.mean([np.abs(P.E.of(K * (g - 1.0))) ** 2 for g in clock[:CLOCK_READS]], axis=0)) / size
    moved = np.minimum(2.0 * floor, SURE * math.sqrt(2.0) * rms) + SURE * math.sqrt(2.0) * off
    # (a level that the noise reaches in another run, by what the two may differ by, holds no time at all)
    clear_db = max(CLEAR_DB, _db(1.0 + _apart(float(np.max(rms[w_n // 2:w_n + 1])), floor) / floor))
    echoes, zones = _copies(env, P, floor_db)
    times = []
    for lv, (own_b, own_a) in zip(P.levels, P.own):
        t = Times(level_db=lv, over_floor_db=lv - floor_db, own_before_s=own_b, own_after_s=own_a)
        for name, side, own in (("before", -1, own_b), ("after", 1, own_a)):
            if t.over_floor_db < clear_db:
                setattr(t, name + "_why", BELOW_FLOOR)
                continue
            _time(t, name, side, env, moved, P, echoes, own)
        times.append(t)
    low = _low_end(K, P.E.f, lay.f1)
    view, flat = _filled(K, P.E.f, lay.f1, low)
    views, step, settled = step_figures(view, flat, low, a, fo, lay.window_s, floor_db, zones, P.wire)
    # (the step is read from its edge to the window's end: a copy that lies there may be what it reads)
    order = next((int(e["order"]) for e in echoes if e["side"] == "after" and e["inWindow"]), None)
    if order is not None:
        step.update(stepRiseUs=None, stepOvershootPct=None, stepSagPct=None)
    return Channel(channel=c, peak_s=t0, peak_v=peak * fo / lay.rate, inverted=sign < 0, floor_db=floor_db, noise_db=_db(noise),
                   lowered_db=lowered, times=times, echoes=echoes, trace=_trace(env, fo, w_n),
                   trace_even=_trace(env, fo, w_n, even=True), views=views, step=_rounded(step),
                   step_tol=_step_tolerance(K, noises, clock, step, P, floor_db, zones), settled=settled,
                   low={"cornerHz": low["cornerHz"], "plain": low["plain"], "error": low["error"]}, weak_bins=P.weak,
                   step_order=order, floor_silences_db=quiet_db, floor_sweeps_db=sweeps_db, clear_db=clear_db)


def _highest_near(v: np.ndarray, r: int) -> np.ndarray:
    """The highest of v within r samples or a little more of each (v goes round): the highest of each block of r, and of its two
    neighbours."""
    n = len(v)
    top = np.maximum.reduceat(v, np.arange(0, n, r))
    return np.repeat(np.maximum(top, np.maximum(np.roll(top, 1), np.roll(top, -1))), r)[:n]


def _noise_between(heard: Sequence[np.ndarray], env: np.ndarray, fo: float, within: Callable[[np.ndarray], np.ndarray]
                   ) -> Tuple[float, float]:
    """(the most, the RMS) of the noise between the sweeps in the window: of their differences' envelopes `heard`, what stands
    over LEAK of the response within a millisecond of it. Under that a difference may be the response's own, left by a clock
    not followed to the last."""
    near = within(_highest_near(env, int(0.001 * fo) + 1)) * LEAK
    most, usual = 0.0, []
    for e in heard:
        e = within(e)
        most = max(most, float(np.max(e[e > near], initial=0.0)))
        clear = near < 0.5 * float(np.median(e))
        if np.count_nonzero(clear) > 100:
            usual.append(float(np.mean(e[clear] ** 2)))
    return max(most, 1e-15), math.sqrt(float(np.mean(usual))) if usual else 0.0


STEP_PLACES = {"stepRiseUs": 2, "stepOvershootPct": 2, "stepSagPct": 2, "ringKhz": 3}


def _rounded(step: Dict[str, Any]) -> Dict[str, Any]:
    # (+ 0.0: no "-0")
    return {k: None if step.get(k) is None else _r(step[k], d) + 0.0 for k, d in STEP_PLACES.items()}


def _step_tolerance(K, noises, clock, step, P: _Plan, floor_db: float, zones) -> Dict[str, Optional[float]]:
    """How far from each of the step's figures another run may read: STEP_SURE times the RMS of two runs' difference, by what
    the figure scatters as the recording's own noise is added to the response and the clock is as far off as it may be
    (_clock_errors), both at once; never under the last place it is given to."""
    lay = P.lay

    def read(H):
        low = _low_end(H, P.E.f, lay.f1)
        view, flat = _filled(H, P.E.f, lay.f1, low)
        return step_figures(view, flat, low, P.E.of(H), P.fo, lay.window_s, floor_db, zones, P.wire)[1]
    got = []
    for j, turned in enumerate(clock):
        q = noises[j % len(noises)]
        shift = int(P.n * (j + 0.5) / len(clock))
        got.append(read(K * turned + q * np.exp(-2j * np.pi * np.arange(len(q)) * shift / P.n)))
    out: Dict[str, Optional[float]] = {}
    for k, places in STEP_PLACES.items():
        d = [g[k] - step[k] for g in got if g.get(k) is not None] if step.get(k) is not None else []
        if step.get(k) is None:
            out[k] = None
            continue
        scatter = math.sqrt(float(np.mean(np.square(d)))) if d else 0.0
        out[k] = float(f"{max(STEP_SURE * math.sqrt(2.0) * scatter, 10.0 ** -places):.2g}")
    return out


def _time(t: Times, name: str, side: int, env: np.ndarray, moved: np.ndarray, P: _Plan, echoes, own: float) -> None:
    """One level's time on one side, into t."""
    fo, lv = P.fo, t.level_db
    level = 10.0 ** (lv / 20.0)
    at, over = _outer(env, fo, level, P.w_n, side)
    at = at or 0.0
    # a copy whose place, or whose own ringing at this level, holds the instant: the two cannot be told apart
    for e in echoes:
        if e["side"] != name or e["levelDb"] <= lv:
            continue
        near, far = _reach_of(env, fo, lv - e["levelDb"], P, side)
        place = 1e-3 * e["atMs"]
        # (a copy is shorter or longer than the response by what the device adds after its filter)
        if place - near - 1e-3 <= at <= place + far + 1e-3 or (place < at <= place + 3.0 * far + 0.01
                                                               and _joined(env, fo, level, side, place, at)):
            setattr(t, name + "_why", COPY.format(order=e["order"]))
            setattr(t, name + "_order", int(e["order"]))
            return
    # (what the sweep itself leaves far from the peak is not the same through a filter as through the wire, but near it)
    left, left_over = _outer(P.wire, fo, OWN_UNDER * level, P.w_n, side)
    if over:
        setattr(t, name + "_why", OWN_LONGER if left_over or OWN_TIMES * own >= P.w_n / fo else BEYOND_WINDOW)
        return
    if at <= max(OWN_TIMES * own, left or 0.0):
        setattr(t, name + "_why", OWN_LIMIT)
        setattr(t, name + "_most_s", max(at, own, 1.0 / fo))
        return
    less, more = _within_s(env, moved, fo, at, level, P.w_n, side)
    setattr(t, name + "_s", at)
    setattr(t, name + "_less_s", less)
    setattr(t, name + "_more_s", more)


def _joined(env: np.ndarray, fo: float, level: float, side: int, place: float, at: float) -> bool:
    """Whether the envelope stays above `level` from a copy's top near `place` out to `at`, but for a millisecond."""
    n = len(env)
    i = np.arange(max(1, int((place - 0.001) * fo)), min(int(at * fo) + 1, n // 2 - 1))
    on = np.flatnonzero(env[i if side > 0 else n - i] > level)
    return bool(on.size) and int(np.max(np.diff(on), initial=0)) <= 0.001 * fo and on[0] <= 0.003 * fo


def _reach_of(env: np.ndarray, fo: float, under_db: float, P: _Plan, side: int) -> Tuple[float, float]:
    """How far a copy of the response is above a level under_db (negative) from its own top: (towards the response, away
    from it), at least ECHO_LEAST_S."""
    n = min(P.n // 2 - 2, int(P.far_s * fo))
    away, _ = _outer(env, fo, 10.0 ** (under_db / 20.0), n, side)
    towards, _ = _outer(env, fo, 10.0 ** (under_db / 20.0), n, -side)
    return max(ECHO_LEAST_S, towards or 0.0), max(ECHO_LEAST_S, away or 0.0)


def _copies(env: np.ndarray, P: _Plan, floor_db: float) -> Tuple[List[Dict[str, Any]], List[Tuple[float, float]]]:
    """The places of the harmonics' copies at which the envelope stands above the floor, for every order to ORDERS_MOST that
    lies in what is kept of the response: before the peak for a sweep that rises, after it for one that falls; and the
    stretches those take up that reach into the window (s, negative before the peak)."""
    lay, fo, n = P.lay, P.fo, P.n
    side = 1 if lay.direction == _SR.DOWN else -1
    out, zones = [], []
    r = int(ECHO_NEAR_S * fo)
    for order in range(2, ORDERS_MOST + 1):
        at = _SR.echo_lead(lay.sweep_s, order, lay.f1, lay.f2)
        i = int(round(at * fo))
        if i + r >= min(P.half - int(0.05 * fo), n // 2 - 2):
            break
        seg = env[i - r:i + r + 1] if side > 0 else env[n - i - r:n - i + r + 1]
        level = _db(float(np.max(seg)))
        if level <= floor_db:
            continue
        near, far = _reach_of(env, fo, floor_db - level, P, side)
        near, far = min(near, 0.5 * at), min(far, 0.5 * at)
        if at - near < lay.window_s:
            zones.append((side * at - (near if side > 0 else far), side * at + (far if side > 0 else near)))
        out.append({"order": order, "side": "after" if side > 0 else "before", "atMs": _ms(at), "levelDb": _r(level, 1),
                    "inWindow": bool(at - near < lay.window_s), "fromMs": _ms(at - near), "toMs": _ms(at + far)})
    return out, zones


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
