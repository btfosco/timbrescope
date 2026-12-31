"""The DSD loops above DSD256 (scripts/dac_profiles/exact_loops.py and design_loops.py): solved exactly, and accepted
from their rounded coefficients; the double-precision way of the first twelve shown not to do there; and the poles
dac.dsd.ntf reads at those rates held to the 60-digit ones."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

from dac.dsd import ntf as NT
from dac.dsd import profiles as P
from dac.dsd.reference import ChainLoop, chain_linear_step

FOLDER = Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"
NEW_RATES = (22579200, 24576000, 45158400, 49152000)
NAMES = ("profile_probe", "exact_loops", "design_loops")


@pytest.fixture(scope="module")
def mods():
    prior = {n: sys.modules.get(n) for n in NAMES}
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(FOLDER))
        yield {n: importlib.import_module(n) for n in NAMES}
    for n in NAMES:
        if prior[n] is None:
            sys.modules.pop(n, None)
        else:
            sys.modules[n] = prior[n]


def _by_doubles(dl, name, rate):
    order, corner = dl.SHAPE[name]
    return dl.chain_for(order, dl.zero_freqs(order), dl.butter_hp_poles(order, corner, rate), rate)


@pytest.mark.parametrize("rate", NEW_RATES)
def test_the_old_way_gives_another_quiet_loop_above_dsd256_and_the_acceptance_says_so(mods, rate):
    dl, ex = mods["design_loops"], mods["exact_loops"]
    order, corner = dl.SHAPE["quiet"]
    old = _by_doubles(dl, "quiet", rate)
    c, _ = ex.solve(order, corner, dl.BAND_HZ, rate)
    assert abs(old.c[-1] / c[-1] - 1.0) > 0.3                     # its last coefficient is lost
    why = ex.refusals(ex.realized(old, order, corner, dl.BAND_HZ, rate))
    assert why and "a pole stands" in why[0]


@pytest.mark.parametrize("name", ["quiet", "high-level"])
@pytest.mark.parametrize("rate", NEW_RATES)
def test_a_design_above_dsd256_has_the_wanted_poles_and_noise_with_its_rounded_coefficients(mods, name, rate):
    dl, ex = mods["design_loops"], mods["exact_loops"]
    order, corner = dl.SHAPE[name]
    d = dl.design(name, rate)
    loop = ChainLoop(c=d["c"], g=d["g"])
    r = ex.realized(loop, order, corner, dl.BAND_HZ, rate)
    assert r["poleError"] < 1e-12 and abs(r["noiseDb"]) < 1e-9 and ex.refusals(r) == []
    assert ex.POLE_TOL <= 1e-6 and ex.NOISE_TOL_DB <= 0.01
    # a last coefficient 1 % off is refused
    bent = ChainLoop(c=d["c"][:-1] + (d["c"][-1] * 1.01,), g=d["g"])
    assert ex.refusals(ex.realized(bent, order, corner, dl.BAND_HZ, rate))
    # the program's own reading of the poles, against the 60-digit ones
    wanted = ex.poles(loop)
    zeros, poles, k = NT.ntf_zpk(loop)
    for w in wanted:
        assert np.min(np.abs((poles - 1.0) - w)) < 1e-9 * abs(w)
    f = np.sort(np.abs(np.angle(zeros))) * rate / (2 * np.pi)
    assert f[0] < 1e-6 and np.allclose(f[1::2], d["zeros_hz"], atol=0.06)
    assert k == 1.0 and NT.accept_loop(loop) == (True, []) and NT.has_dc_zero(loop)


def test_a_design_that_rounds_to_another_filter_is_not_printed(mods, monkeypatch):
    dl, ex = mods["design_loops"], mods["exact_loops"]
    c, g = ex.solve(7, 55000.0, dl.BAND_HZ, 45158400)
    monkeypatch.setattr(ex, "solve", lambda *a: (c[:-1] + (-c[-1],), g))
    with pytest.raises(RuntimeError, match="not the one wanted"):
        dl.design("quiet", 45158400)


def test_the_exact_update_is_the_loops_own(mods):
    ex = mods["exact_loops"]
    from fractions import Fraction
    loop = ChainLoop(c=(0.5, 0.25, 0.125, 0.0625, 0.03125), g=(0.0, 0.5, 0.0, 0.25, 0.0))
    s = [1.0, -2.0, 3.0, 5.0, -7.0]
    y = sum(a * b for a, b in zip(loop.c, s))
    got = ex._update([Fraction(v) for v in loop.c], [Fraction(v) for v in loop.g], [Fraction(v) for v in s])
    assert [float(v) for v in got] == chain_linear_step(loop, s, 0.0, y).tolist()


def test_the_twelve_loops_keep_their_poles_as_they_were_read_and_stand_close_to_the_exact_ones(mods):
    dl = mods["design_loops"]
    for key in [(n, r) for n in P.NAMES for r in (2822400, 3072000, 5644800, 6144000, 11289600, 12288000)]:
        loop = P.PROFILES[key].loop
        a, _, by, c = NT.chain_state_space(loop)
        zeros, poles, _ = NT.ntf_zpk(loop)
        assert np.array_equal(zeros, np.linalg.eigvals(a).astype(complex)), key
        assert np.array_equal(poles, np.linalg.eigvals(a + np.outer(by, c)).astype(complex)), key
        r = dl.against_exact(*key)
        assert r["poleError"] < 2e-3 and abs(r["noiseDb"]) < 2e-3, key
    # what the README says of the DSD256 quiet loops
    assert dl.against_exact("quiet", 11289600)["lastC"] == pytest.approx(-0.0101, abs=2e-4)
    assert dl.against_exact("quiet", 12288000)["lastC"] == pytest.approx(-0.0136, abs=2e-4)
