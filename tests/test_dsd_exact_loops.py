"""The DSD loops above DSD256 (scripts/dac_profiles/exact_loops.py and design_loops.py): solved exactly, and accepted
from their rounded coefficients; the double-precision way of the first twelve shown not to do there; and the poles
dac.dsd.ntf reads at those rates held to the 60-digit ones."""
import importlib
import sys
from decimal import localcontext
from pathlib import Path
from types import SimpleNamespace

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
def test_a_wrong_target_is_refused_though_the_loop_was_solved_for_it(mods, monkeypatch, name):
    """The solver's own idea of the filter, off by a hundredth of a percent in its corner or in its zeros, gives a loop
    that is exactly what the solver wanted: the acceptance takes the filter from design_loops.py."""
    dl, ex = mods["design_loops"], mods["exact_loops"]
    order, corner = dl.SHAPE[name]
    real = ex._wanted
    for wrong, said in ((lambda o, c, b, r: real(o, c * 1.0001, b, r), "a pole stands"),
                        (lambda o, c, b, r: real(o, c, b * 1.0001, r), "a zero stands")):
        monkeypatch.setattr(ex, "_wanted", wrong)
        with pytest.raises(RuntimeError, match=said):
            dl.design(name, 45158400)
    monkeypatch.setattr(ex, "_wanted", real)
    assert dl.design(name, 45158400)["c"] == P.to_measure(name, 45158400).loop.c


@pytest.mark.parametrize("name", ["quiet", "high-level"])
def test_a_loop_whose_resonators_are_not_the_wanted_ones_is_refused(mods, name):
    """In the wrong place, one missing, one too many, two taken for each other: the zeros are those of the loop as it
    runs."""
    dl, ex = mods["design_loops"], mods["exact_loops"]
    order, corner = dl.SHAPE[name]
    loop = P.to_measure(name, 45158400).loop
    g = list(loop.g)

    def why(new):
        r = ex.realized(SimpleNamespace(c=loop.c, g=tuple(new)), order, corner, dl.BAND_HZ, 45158400)
        assert r["zeroError"] > 1e-5
        return ex.refusals(r)
    moved, gone, more, elsewhere, near = (list(g) for _ in range(5))
    gone[1] = 0.0
    more[2] = g[1]
    elsewhere[2], elsewhere[1] = g[1], 0.0
    near[1] *= 1.0001
    moved[1], moved[3] = 0.9 * g[1], 1.1 * g[3]
    for new in (gone, more, elsewhere, near, moved):
        assert any("a zero stands" in w for w in why(new)), new
    with pytest.raises(ValueError, match="order"):
        ex.realized(SimpleNamespace(c=loop.c, g=loop.g[:-1]), order, corner, dl.BAND_HZ, 45158400)


def test_a_pole_at_dc_is_read_and_refused(mods):
    """Without its feed-forward the loop is a chain of integrators: its poles are where its zeros are, one at z = 1."""
    dl, ex = mods["design_loops"], mods["exact_loops"]
    order, corner = dl.SHAPE["quiet"]
    loop = P.to_measure("quiet", 45158400).loop
    idle = SimpleNamespace(c=(0.0,) * order, g=loop.g)
    sizes = [sorted(abs(v) for v in f(idle)) for f in (ex.poles, ex.zeros)]
    assert sizes[0][0] == 0.0 and sizes[0] == sizes[1]
    assert ex.refusals(ex.realized(idle, order, corner, dl.BAND_HZ, 45158400))
    bare = SimpleNamespace(c=(0.0,) * order, g=(0.0,) * order)
    assert ex.poles(bare) == [0j] * order and ex.refusals(ex.realized(bare, order, corner, dl.BAND_HZ, 45158400))


def test_the_in_band_noise_is_of_the_band_given(mods):
    dl, ex = mods["design_loops"], mods["exact_loops"]
    from decimal import Decimal
    one = [(Decimal(0), Decimal(0))]                                    # a single zero at DC: |2 sin(pi f / rate)|^2
    for band in ((20.0, 20000.0), (20.0, 40000.0), (0.0, 1000.0)):
        want = sum((-1) ** i * (2.0 * f - 1e6 / np.pi * np.sin(2.0 * np.pi * f / 1e6)) for i, f in enumerate(band[::-1]))
        assert ex._band_power(one, [], 1000000, band) == pytest.approx(want, rel=1e-6)
    for band in ((20.0, 20.0), (-1.0, 5.0), (20.0, 600000.0)):
        with pytest.raises(ValueError, match="band"):
            ex._band_power(one, [], 1000000, band)


@pytest.mark.parametrize("name", ["quiet", "high-level"])
@pytest.mark.parametrize("rate", NEW_RATES)
def test_a_design_above_dsd256_has_the_wanted_poles_and_noise_with_its_rounded_coefficients(mods, name, rate):
    dl, ex = mods["design_loops"], mods["exact_loops"]
    order, corner = dl.SHAPE[name]
    d = dl.design(name, rate)
    loop = ChainLoop(c=d["c"], g=d["g"])
    r = ex.realized(loop, order, corner, dl.BAND_HZ, rate)
    assert r["poleError"] < 1e-12 and r["zeroError"] < 1e-12 and abs(r["noiseDb"]) < 1e-9 and ex.refusals(r) == []
    assert ex.POLE_TOL <= 1e-6 and ex.NOISE_TOL_DB <= 0.01
    # a last coefficient 1 % off is refused
    bent = ChainLoop(c=d["c"][:-1] + (d["c"][-1] * 1.01,), g=d["g"])
    assert ex.refusals(ex.realized(bent, order, corner, dl.BAND_HZ, rate))
    # the program's own reading of the poles, against the 60-digit ones
    wanted = ex.poles(loop)
    zeros, poles, k = NT.ntf_zpk(loop)
    for w in wanted:
        assert np.min(np.abs((poles - 1.0) - w)) < 1e-12 * abs(w)
    f = np.sort(np.abs(np.angle(zeros))) * rate / (2 * np.pi)
    assert f[0] < 1e-6 and np.allclose(f[1::2], d["zeros_hz"], atol=0.06)
    assert k == 1.0 and NT.accept_loop(loop) == (True, []) and NT.has_dc_zero(loop)


TODAY = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000)
EVERY = [(n, r) for n in ("quiet", "high-level") for r in TODAY + NEW_RATES]


def _loop(name, rate):
    return P.to_measure(name, rate).loop


@pytest.mark.parametrize("name, rate", EVERY)
def test_the_shifted_roots_are_the_exact_ones_at_every_rate(mods, monkeypatch, name, rate):
    """Every state on one scale: the ones under the diagonal of the loop's matrix stay ones."""
    ex, loop = mods["exact_loops"], _loop(name, rate)
    a, _, by, c = NT.chain_state_space(loop)
    closed = a + np.outer(by, c)
    r = float(loop.order - np.trace(closed)) / loop.order
    solved, eigvals = [], np.linalg.eigvals
    monkeypatch.setattr(np.linalg, "eigvals", lambda m: solved.append(m) or eigvals(m))
    for m, exact in ((closed, ex.poles(loop)), (a, ex.zeros(loop))):
        got = list(NT._shifted_eigenvalues(m, r) - 1.0)
        for w in exact:
            best = min(got, key=lambda v: abs(v - w))
            got.remove(best)
            assert abs(best - w) < 1e-12 * max(abs(w), r)
    for m in solved:
        assert np.allclose(np.diag(m, -1), 1.0, rtol=1e-12) and np.max(np.abs(m)) < 100.0


@pytest.mark.parametrize("name, rate", EVERY)
def test_the_transfer_functions_are_the_exact_ones_through_the_band_and_at_the_zeros(mods, name, rate):
    """The renderer divides its input by the signal transfer, and the checks set noise against the noise transfer: both
    are solved from the loop's matrices as they stand. Held to 70-digit arithmetic on the loop's own coefficients."""
    ex, loop = mods["exact_loops"], _loop(name, rate)
    zeros = [0.0] + [2.0 * np.arcsin(np.sqrt(g) / 2.0) * rate / (2.0 * np.pi) for g in loop.g if g]
    f = np.concatenate([np.geomspace(20.0, 20000.0, 31), zeros, [5e4, 1e5, 1e6, rate / 2.0]])
    with localcontext() as ctx:
        ctx.prec = 70
        num, den = ([ex._decimal(v) for v in ex._characteristic(loop, closed)] for closed in (False, True))
        want = []
        for v in f:
            h = ex._pi() * ex._decimal(float(v)) / rate
            s, c = ex._sin(h), ex._cos(h)
            w = (-2 * s * s, 2 * s * c)                                 # exp(2 j h) - 1
            q = ex._cx_over(ex._at(num, w), ex._at(den, w))
            want.append((complex(float(q[0]), float(q[1])), complex(float(1 - q[0]), float(-q[1]))))
    ntf, stf = (np.array(v) for v in zip(*want))
    got_n, got_s = NT.ntf_of(loop, f, rate), NT.stf_of(loop, f, rate)
    band = slice(0, 31)
    # (b0 is 1, so the signal's transfer is 1 less the noise's)
    assert np.max(np.abs(got_s[band] / stf[band] - 1.0)) < 5e-15
    assert np.max(np.abs(got_n[band] - ntf[band])) < 5e-15 and np.max(np.abs(got_n[31:31 + len(zeros)])) < 5e-15
    assert np.max(np.abs(20.0 * np.log10(np.abs(got_n[band] / ntf[band])))) < 1e-6
    assert np.max(np.abs(got_n[-4:] / ntf[-4:] - 1.0)) < 1e-12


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
