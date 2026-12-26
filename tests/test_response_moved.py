"""The step figures and the place of a sweep's harmonics, moved to qa403/response.py for the DAC's impulse response,
against the code as it was in 0.68.0 (copied below word for word): the same figures to the last bit, so no analogue
result moves."""
import math
from typing import Optional, Tuple

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M
from qa403 import response as RS

IR_PRE_MS, IR_POST_MS = 0.5, 10.0
IR_POINTS = 2000


def num(v, dp: int = 4) -> Optional[float]:
    if v is None:
        return None
    v = float(v)
    return round(v, dp) if math.isfinite(v) else None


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
    read = {"peakMs": num((pk - pre) / fs * 1000, 4)}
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
        read["stepSagPct"] = num(100 * (1.0 - settled / top0), 2)    # how far the step has sagged from its top by 1-3 ms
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
            read["stepRiseUs"] = num((t90 - t10) / fs * 1e6, 2)
    if settled != 0 and st is not None and float((st - trend)[:b].max()) > 1.0:
        # more than 100 % over: no resonance does that (a second-order one with no damping at all reaches 100 %). It is a
        # response that rises with frequency (treble lifted 20 dB, a differentiator), whose step is a spike, not a level
        read.update(stepRiseUs=None, stepOvershootPct=None, ringKhz=None)
        st = None
    if settled != 0 and st is not None:
        read["stepOvershootPct"] = num(max(0.0, float((st - trend)[:b].max())) * 100, 2)
        dev = (st - trend)[pre:a]
        k0 = int(np.argmax(st[pre:a])) if a > pre else 0
        d = dev[k0:]
        z = np.flatnonzero(d[:-1] * d[1:] < 0)
        zc = z + d[z] / (d[z] - d[z + 1])                       # fractional zero crossings
        if zc.size >= 2 and float(np.max(np.abs(d))) > 0.01:
            read["ringKhz"] = num(1.0 / (2 * float(np.mean(np.diff(zc))) / fs) / 1000, 3)
    peak = float(np.max(np.abs(seg))) or 1.0
    every = max(1, len(seg) // IR_POINTS)
    views = {"t0Ms": t0 * 1000, "dtMs": every / fs * 1000, "h": [num(v, 5) for v in (seg / peak)[::every]],
             "step": [num(v, 5) for v in (step / (settled or 1.0))[::every]]}
    return views, read


def _responses():
    """Impulse responses of the kinds a Frequency response sweep gives, time 0 at index 0: a wire, a resonance, a rolled
    off top and bottom, a sagging step, a treble lift, silence and noise."""
    rng = np.random.default_rng(12)
    for fs in (48000, 96000, 192000):
        n = 1 << 15
        f = np.fft.rfftfreq(n, 1.0 / fs)
        s = 1j * np.maximum(f, 1e-9)
        roll = np.exp(-0.5 * np.log(2) * (f / (0.15 * fs)) ** 2)
        shapes = [roll, roll / (1 + 1j * 0.2 * f / 12000.0 - (f / 12000.0) ** 2), roll * s / (s + 20.0),
                  roll / (1 + s / 9000.0), roll * (1 + s / 700.0), -0.3 * roll * s / (s + 90.0)]
        for H in shapes:
            yield np.fft.irfft(H * np.exp(-2j * np.pi * f * 0.3 / fs), n), fs
        yield np.zeros(n), fs
        yield rng.normal(size=n), fs


def test_the_step_figures_and_both_traces_are_the_same_to_the_last_bit():
    seen = 0
    for h, fs in _responses():
        assert RS.ir_views(h, fs) == ir_views(h, fs)
        seen += RS.ir_views(h, fs)[1].get("stepRiseUs") is not None
    assert seen >= 6
    assert E.ir_views is RS.ir_views and (E.IR_PRE_MS, E.IR_POST_MS, E.IR_POINTS) == (IR_PRE_MS, IR_POST_MS, IR_POINTS)


@pytest.mark.parametrize("length", [131072, 48000 * 3, 1.7])
@pytest.mark.parametrize("f1,f2", [(20.0, 20000.0), (5.0, 80000.0)])
def test_the_place_of_a_harmonic_is_the_same_to_the_last_bit(length, f1, f2):
    assert RS.echo_lead(length, 2, f1, f2) == length * np.log(2) / np.log(f2 / f1)


def test_the_gate_uses_it():
    import inspect
    assert "echo_lead(length, 2, f1, f2)" in inspect.getsource(M._gate_harmonics)
