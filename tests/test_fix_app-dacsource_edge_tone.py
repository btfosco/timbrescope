"""[AES17 6.3.1]: THD+N is the residual over the total read through the same low-pass. The tone's own line is counted
in that total past the band's end only when it was meant to lie in the band and sits past the end by no more than the
generator's frequency tolerance [AES17 5.1.4, ±0.05 %]. A band-edge set well under the tone leaves the tone out of the
total, and then the narrow notch beside it has no tone to take out of that total either. The in-band power expected
is summed here from the grid's own samples by a discrete Fourier transform, apart from the code under test. Simulated
DAC only."""
import numpy as np
import pytest

from dac import meas
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part, _sine  # noqa: F401  (the fixture builds in a temp folder)


def _tone_part(f):
    return _part(f"f:{f:g}:-20", _sine(48000, level=-20.0, freq=f), SimulatedDac(filter="sharp", noise_v=2e-6))


def _power_in(part, ch, lo, hi):
    """The power in [lo, hi] in V^2, from the grid's samples of channel ch (a whole number of periods, so each
    component lies on its own bin): one-sided, 2 |X_k|^2 / N^2 per bin."""
    x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
    n = len(x)
    f = np.fft.rfftfreq(n, 1.0 / float(part.grid.fs))
    p = 2.0 * np.abs(np.fft.rfft(x)) ** 2 / float(n) ** 2
    return float(p[(f >= lo) & (f <= hi)].sum())


def test_a_tone_far_past_a_reduced_band_edge_is_not_in_the_total():
    part = _tone_part(20000.0)
    ctx = A._Ctx(_inp({}, dac={"bandEdge": 10000.0}))
    t = A._thdn(ctx, part, "L")
    in_band = _power_in(part, "L", A.LOW_HZ, 10000.0)
    assert t["edge"] == 10000.0
    assert t["total"] == pytest.approx(in_band, rel=0.05)    # the noise in band: no tone in it
    assert t["total"] < 1e-6 * t["fund"]
    assert t["totalWide"] > 0.5 * t["fund"]                 # read to the capture's reach, the tone is in it


def test_a_tone_far_past_the_band_edge_is_not_taken_out_of_the_narrow_notch_total():
    # the total holds no tone, so the narrow notch takes nothing out of it but what lies in the guard (here nothing,
    # the guard lying wholly past the band-edge): the noise in band remains, not a dash
    part = _tone_part(20000.0)
    ctx = A._Ctx(_inp({}, dac={"bandEdge": 10000.0}))
    t = A._thdn(ctx, part, "L")
    in_band = _power_in(part, "L", A.LOW_HZ, 10000.0)
    assert t["close"] == 0.0
    assert t["narrow"] == pytest.approx(in_band, rel=0.05)
    res = meas.run("aes17.thdn", _inp({"t1": part}, dac={"bandEdge": 10000.0}))
    rn = res.reading("thdnNarrow", "L")
    assert not rn.is_dash, rn
    assert rn.value == pytest.approx(0.0, abs=0.01)          # the narrow residual is the whole of the total


def test_a_tone_moved_a_hair_past_the_band_edge_stays_in_the_total():
    part = _tone_part(20000.0)
    f0 = float(A._tone(part, "L").line.freq)
    edge = f0 * (1.0 - 0.0003)                               # 0.03 % under the tone: within 5.1.4's 0.05 %
    ctx = A._Ctx(_inp({}, dac={"bandEdge": edge}))
    t = A._thdn(ctx, part, "L")
    fund = 0.5 * float(A._tone(part, "L").amp_v) ** 2
    assert fund == pytest.approx(_power_in(part, "L", f0 - 1.0, f0 + 1.0), rel=0.01)
    assert t["total"] == pytest.approx(_power_in(part, "L", A.LOW_HZ, edge) + fund, rel=1e-3)
    assert t["total"] > 0.9 * t["fund"]
    # the narrow notch takes that line out again: what remains is the noise in band, not nothing
    assert t["narrow"] > 0.0
