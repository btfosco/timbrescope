"""The impulse and step response as the program shows and reads them, for every measurement that has one: the analyzer's
own sweep (app.engine's Frequency response) and a DAC playing a sweep from a test file (dac.response).

ir_views gives the two traces around time 0 and the figures read from them; echo_lead says where an exponential
sweep's harmonics land. Neither knows where the impulse response came from."""
from __future__ import annotations

import math
from typing import Optional, Tuple

import numpy as np

IR_PRE_MS, IR_POST_MS = 0.5, 10.0  # the impulse and step responses shown: from just before time 0 to 10 ms after
IR_POINTS = 2000


def _num(v, dp: int) -> Optional[float]:
    if v is None:
        return None
    v = float(v)
    return round(v, dp) if math.isfinite(v) else None


def echo_lead(length: float, order: float, f1: float, f2: float) -> float:
    """How far before the response an exponential sweep's order-th harmonic lands, in the unit of `length`: the time
    the sweep from f1 to f2 takes to rise by that ratio."""
    return length * np.log(order) / np.log(f2 / f1)


def ir_views(h: np.ndarray, fs: int) -> Tuple[dict, dict]:
    """From an impulse response (time 0 at index 0): (the impulse and step responses around time 0, their readings).
    The impulse is scaled to its peak, the step to its settled value (its median from 1 to 3 ms: the sweep's low end
    makes it sag slowly after that)."""
    pre, post = int(IR_PRE_MS / 1000 * fs), int(IR_POST_MS / 1000 * fs)
    seg = np.concatenate([h[-pre:], h[:post]])
    t0 = -pre / fs
    step = np.cumsum(seg)
    a, b = pre + int(0.001 * fs), pre + int(0.003 * fs)
    settled = float(np.median(step[a:b])) if b > a else float(step[-1])
    pk = int(np.argmax(np.abs(seg)))
    read = {"peakMs": _num((pk - pre) / fs * 1000, 4)}
    # The step's top state level: its own trend over 1-3 ms, fitted as a quadratic and extrapolated back to the edge. A
    # response that falls at low frequencies sags there (a 20 Hz high-pass loses 12 % by 1 ms and 31 % by 3 ms), and
    # read against the 1-3 ms median that sag looked like overshoot; IEEE 181 reads overshoot from the top state level.
    tt = np.arange(len(step), dtype=float)
    coef = np.polyfit(tt[a:b], step[a:b], 2) if b - a > 8 else np.array([0.0, 0.0, settled])
    trend = np.polyval(coef, tt)
    top0 = float(np.polyval(coef, pre))
    # a step that moves by more than half its top between 1 and 3 ms has no settled value to rise to (a response far from
    # flat: an RIAA stage read as if it were flat, a tone control turned up): the readings then say so (below)
    moving = top0 == 0 or abs(float(np.polyval(coef, a) - np.polyval(coef, b))) > 0.5 * abs(top0)
    if settled != 0 and top0 != 0 and abs(top0 / settled - 1.0) < 1.0 and not moving:
        st = step / top0
        trend = trend / top0
        read["stepSagPct"] = _num(100 * (1.0 - settled / top0), 2)    # how far the step has sagged from its top by 1-3 ms
    elif settled != 0:
        st = step / settled                                            # no usable trend: against the median, as before
        trend = np.ones_like(step)
        if moving:
            st = st * 0.0 + 10.0                                       # fails the 10-90 % rise below: no settled step
    if settled != 0:

        def first_up(level):
            """The fractional index where st first rises through `level`."""
            i = np.flatnonzero(st[:a] >= level)
            if not i.size or i[0] == 0:
                return None
            j = int(i[0])
            return j - 1 + (level - st[j - 1]) / (st[j] - st[j - 1])
        t10, t90 = first_up(0.1), first_up(0.9)
        if t10 is None or t90 is None:
            # no clean rise from 10 to 90 % of a settled value (a response far from flat: an equaliser, a tone control):
            # an "overshoot" against that value would be a number about nothing, so none is given
            read.update(stepRiseUs=None, stepOvershootPct=None, ringKhz=None)
            st = None
        else:
            read["stepRiseUs"] = _num((t90 - t10) / fs * 1e6, 2)
    if settled != 0 and st is not None and float((st - trend)[:b].max()) > 1.0:
        # more than 100 % over: no resonance does that (a second-order one with no damping at all reaches 100 %). It is a
        # response that rises with frequency (treble lifted 20 dB, a differentiator), whose step is a spike, not a level
        read.update(stepRiseUs=None, stepOvershootPct=None, ringKhz=None)
        st = None
    if settled != 0 and st is not None:
        read["stepOvershootPct"] = _num(max(0.0, float((st - trend)[:b].max())) * 100, 2)
        dev = (st - trend)[pre:a]
        k0 = int(np.argmax(st[pre:a])) if a > pre else 0
        d = dev[k0:]
        z = np.flatnonzero(d[:-1] * d[1:] < 0)
        zc = z + d[z] / (d[z] - d[z + 1])                       # fractional zero crossings
        if zc.size >= 2 and float(np.max(np.abs(d))) > 0.01:
            read["ringKhz"] = _num(1.0 / (2 * float(np.mean(np.diff(zc))) / fs) / 1000, 3)
    peak = float(np.max(np.abs(seg))) or 1.0
    every = max(1, len(seg) // IR_POINTS)
    views = {"t0Ms": t0 * 1000, "dtMs": every / fs * 1000, "h": [_num(v, 5) for v in (seg / peak)[::every]],
             "step": [_num(v, 5) for v in (step / (settled or 1.0))[::every]]}
    return views, read
