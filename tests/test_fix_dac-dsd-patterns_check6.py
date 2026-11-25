"""Check 6 [design 5.5, check 6]: a quantiser input held on a few values is a band, even when one of them is exactly
zero and so leaves no gap round zero for patterns.empty_gap to read (after Angus, AES paper 5692, 2002, pp. 12-13,
Figs. 40-50: a pattern shows as lines in the quantiser input against the DC)."""
import numpy as np
import pytest

from dac.dsd import checks as C
from dac.dsd import patterns as PT
from dac.dsd.reference import ChainLoop

DSD64 = 2822400


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    # nothing is built outside a temporary folder
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


def test_check6_does_not_confirm_a_quantiser_input_fixed_at_zero():
    # a loop whose filter feeds nothing to the quantiser: its input is exactly zero throughout and its output one
    # value for ever, the plainest pattern there is
    zero = C.referee(ChainLoop(c=(0.0,)), DSD64, name="zero coefficient")
    o = C.check6_quantiser_vs_dc(zero, True)
    assert o.word == "failed"
    # (a slice without a "band" reading falls back on the gap round zero, the only reading there was)
    assert all(s.get("band", s["empty"]) for s in o.figures["slices"])
    assert all(s["values"] == 1 for s in o.figures["slices"])


def test_check6_finds_bands_that_include_an_exact_zero(monkeypatch):
    # an odd number of slices puts the DCs on sixteenths of the step, so the undithered first-order loop's state runs
    # on an exact lattice that holds zero: each slice is a short cycle on a few values, exact zero among them, which
    # would leave no gap round zero if the zero were counted as filling it, although the input is a set of separate
    # lines; read on the other values, the gap is empty, and the few values make the slice a band besides
    monkeypatch.setitem(C.QUICK, "slices6", 17)
    first = C.referee(ChainLoop(c=(1.0,)), DSD64, name="first order")
    o = C.check6_quantiser_vs_dc(first, True)
    assert o.word == "failed"
    slices = o.figures["slices"]
    assert all(s["band"] and s["empty"] for s in slices), [s["dc"] for s in slices if not s["empty"]]
    for s in slices:
        assert s["values"] < PT.GAP_NEIGHBOURS, s


def test_check6_one_exact_zero_does_not_fill_an_empty_gap(monkeypatch):
    # every slice of the quantiser input sits on many values near -1 and +1, with the space round zero empty but for
    # a single sample at exactly zero: the input does not fill the space round zero, and one zero must not say it does
    first = C.referee(ChainLoop(c=(1.0,)), DSD64, name="first order")
    ns, sl = C.QUICK["slices6"], C.QUICK["slice6"]
    skip = int(sl * C.CHECK6_SETTLE_SHARE)
    half = C._half(C._profile(first))
    rng = np.random.default_rng(6)
    q = np.empty(C.CHECK6_LEAD_SAMPLES + ns * sl)
    q[:C.CHECK6_LEAD_SAMPLES] = 0.5
    for s in range(ns):
        v = rng.uniform(0.6, 1.0, sl) * rng.choice((-1.0, 1.0), sl)
        v[skip + sl // 2] = 0.0
        q[C.CHECK6_LEAD_SAMPLES + s * sl:C.CHECK6_LEAD_SAMPLES + (s + 1) * sl] = v
    fake = C._R.ModResult(bits=(q >= 0).astype(np.uint8), clips=[0], overloads=0, max_state=0.0, q_max=1.0, q=q * half)
    monkeypatch.setattr(C._R, "run", lambda *a, **k: fake)
    o = C.check6_quantiser_vs_dc(first, True)
    slices = o.figures["slices"]
    assert all(s["values"] >= PT.GAP_NEIGHBOURS for s in slices)    # the count of values alone passes them
    assert o.word == "failed"
    assert all(s["band"] and s["empty"] for s in slices)
