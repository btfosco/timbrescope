"""The pilots' bound [design 7.3, 8.5]: the ratio is interpolated between a pilot before and a pilot after, "with the
drift between the two as its bound". The second pilot's phase is read against where the first predicts it, so the
bound must cover how far the interpolation can be out at the second pilot. A ratio that moved in one step anywhere in
the gap leaves it out there by up to half of (the change in ratio x the gap), not the eighth a step half way leaves at
the middle. A step just after the first pilot, or just before the second, with a frame lost or played twice between
them, must never be "confirmed"."""
import math

import numpy as np
import pytest

from dac.clock import blocks as BK
from dac.clock import fit as F

FS = 48000
RATE = 48000
F_PILOT = 997.0
AMP = 2.0 * math.sqrt(2.0) * 10 ** (-20 / 20)         # a -20 dBFS pilot on a 2 V DAC, peak volts
SPANS = ((int(0.1 * FS), int(1.1 * FS)), (int(10.1 * FS), int(11.1 * FS)))   # pilot centres 10 s apart
N = int(11.2 * FS)
P0 = 37.3e-6
STEP = 1.875e-6                                        # the ratio's step, parts


def _record(step_at_s, slip_frames, seed=3):
    t = np.arange(N) / FS
    tau = (1.0 + P0) * t
    if step_at_s is not None:
        tau = tau + STEP * np.maximum(0.0, t - step_at_s)
    tau = tau + (t >= 5.0) * slip_frames / RATE           # frames lost (+) or played twice (-) at 5 s
    rng = np.random.default_rng(seed)
    return AMP * np.cos(2 * np.pi * F_PILOT * tau) + 2e-6 * rng.standard_normal(N)


def _phase(x, fit, a, b):
    k = np.arange(a, b, dtype=float)
    th = 2 * np.pi * (fit.dac_time(k) * F_PILOT % 1.0)
    coef, *_ = np.linalg.lstsq(np.stack([np.cos(th), np.sin(th), np.ones(len(k))], axis=1), x[a:b], rcond=None)
    return math.atan2(-coef[1], coef[0])


def _word(step_at_s, slip_frames):
    x = _record(step_at_s, slip_frames)
    cf = F.from_pilots(x, FS, RATE, SPANS)
    ph1, ph2 = (_phase(x, cf, a, b) for a, b in SPANS)
    # the pilot is one unbroken tone on the DAC's clock: the second pilot lands where the first predicts, 0 turns on
    return BK.pilot_slip(ph1, ph2, 0.0, F_PILOT, RATE, scatter_s=cf.sigma_s)


def test_a_clean_gap_is_confirmed():
    assert _word(None, 0)["word"] == "confirmed"


@pytest.mark.parametrize("step_at_s", [1.2, 10.0])          # just after the first pilot, just before the second
@pytest.mark.parametrize("slip_frames", [1, -1])            # a frame lost, a frame played twice
def test_a_step_in_ratio_never_hides_a_slip(step_at_s, slip_frames):
    got = _word(step_at_s, slip_frames)
    assert got["word"] != "confirmed", got["text"]


def test_the_bound_covers_a_step_at_either_end():
    # a step just after the first pilot leaves the interpolated time out by nearly half of (change x gap) at the
    # second; sigma_s, which pilot_slip's threshold and smallest slip are made from, must cover that
    for at in (1.2, 10.0):
        x = _record(at, 0)
        cf = F.from_pilots(x, FS, RATE, SPANS)
        ph1, ph2 = (_phase(x, cf, a, b) for a, b in SPANS)
        out = abs(math.remainder(ph2 - ph1, 2 * math.pi)) / (2 * math.pi * F_PILOT)
        assert out > 0.4 * STEP * 10.0
        assert cf.sigma_s >= out
