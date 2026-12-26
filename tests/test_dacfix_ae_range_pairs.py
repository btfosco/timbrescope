"""Levels read on two input ranges are compared by the step between those two ranges [AES17 5.2.11; design 7.2
item 7]. A step below both of them that was never characterised takes nothing from a comparison whose own step is
known: the ladder's shortfall and L2 [AES17 6.2.1, 6.2.6], and the output level of [AES17 6.3.4] against an L2 taken
from one of the sweep's own steps. A comparison whose own step is not known departs as before.

An L2 from a DAC check made before its input range was saved is said to be so, wherever a level is taken against it.

The same captures throughout (one simulated DAC, one seed); only the steps planted and the ranges named differ."""
import importlib.util
import os

import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.capture import Characterisation

_spec = importlib.util.spec_from_file_location(
    "l2_basis", os.path.join(os.path.dirname(__file__), "test_fix_dac-capture_l2_basis.py"))
LB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(LB)

_native_dir = TA._native_dir

STEP_DB = 0.4                   # the +12 dBV range reads this much high against the +6 dBV range
CHAR = Characterisation(range_steps_db={"6|12": STEP_DB}).to_json()        # 0 to +6 dBV not characterised


def _on(name, level):
    """A part read on +12 dBV from -10 dBFS up, on +6 dBV below."""
    high = level >= -10.0
    return LB._part(name, TA._sine(48000, level=level), rng=12 if high else 6, scale_db=STEP_DB if high else 0.0)


def _as_read(r):
    return [d for d in r.departures if d.startswith("AES17 5.2.11: ") and "without a correction" in d]


@pytest.fixture(scope="module")
def ladder():
    out = {f"ladder:{lvl:g}": _on(f"ladder:{lvl:g}", lvl) for lvl in LB.LADDER}
    out["t20"] = _on("t20", -20.0)
    return out


def test_the_ladder_rests_on_the_step_between_its_own_ranges(ladder):
    control = LB._l2(LB._ladder_on(0, 0.0), None)
    res = meas.run("aes17.max_levels", TA._inp(ladder, analyzer=CHAR))
    TA._readable(res)
    for ch in ("L", "R", ""):
        for key in ("l1Dbfs", "l2V"):
            assert _as_read(res.reading(key, ch)) == [], (key, ch)
        assert not any("not characterised" in n for n in res.reading("l2V", ch).notes)
    # L2 as the control's, where everything is read on one range; uncorrected, L1 is found 0.3 dB short and L2 is high
    assert res.record["l1Dbfs"] == control["l1Dbfs"] == 0.0
    for ch in "LR":
        assert res.record["l2VByChannel"][ch] == pytest.approx(control["l2VByChannel"][ch], rel=1e-3)
    assert res.record["l2BasisRange"] == {"L": 6, "R": 6, "": 6}


def test_the_ladder_still_departs_where_its_own_step_is_not_known(ladder):
    char = Characterisation(range_steps_db={"0|6": 0.1}).to_json()
    res = meas.run("aes17.max_levels", TA._inp(ladder, analyzer=char))
    for ch in ("L", "R", ""):
        assert _as_read(res.reading("l1Dbfs", ch)), ch


def _sweep():
    return {f"lvl:{lvl:g}": _on(f"lvl:{lvl:g}", lvl) for lvl in (0.0, -20.0)}


def test_the_output_level_against_an_l2_from_the_sweep_rests_on_the_step_between_the_two():
    res = meas.run("aes17.thdn_vs_level", TA._inp(_sweep(), analyzer=CHAR, l2=None))
    TA._readable(res)
    s = next(s for s in res.series if s.key == "thdnVsOutput:L")
    x = dict(zip(s.reading_keys, s.x))
    assert x["thdnOutput:0"] == pytest.approx(0.0, abs=1e-9)
    assert x["thdnOutput:-20"] == pytest.approx(-20.0, abs=0.02)
    for d in (0, -20):
        assert _as_read(res.reading(f"thdnOutput:{d}", "L")) == [], d
    # the control: that step not known, compared as read
    res = meas.run("aes17.thdn_vs_level", TA._inp(_sweep(), analyzer=None, l2=None))
    assert _as_read(res.reading("thdnOutput:-20", "L"))
    assert _as_read(res.reading("thdnOutput:0", "L")) == []


OLDER = "did not save its input range"


@pytest.mark.parametrize("proc, key, part", [("aes17.dynamic_range", "dynamicRange", "t60"),
                                              ("aes17.thdn_vs_level", "thdnOutput:-20", "lvl:-20"),
                                              ("checks.k1_analyzer", "k1DynamicRange", "t60")])
def test_an_l2_saved_without_its_range_is_said_to_be_so(proc, key, part):
    p = LB._part(part, TA._sine(48000, level=-60.0 if part == "t60" else -20.0))
    by = {"l2VByChannel": {"L": 0.5, "R": 0.5}}
    old = meas.run(proc, TA._inp({part: p}, analyzer=CHAR, record=by)).reading(key, "L")
    assert any(OLDER in n for n in old.notes), old.notes
    new = meas.run(proc, TA._inp({part: p}, analyzer=CHAR, record={**by, "l2BasisRange": {"L": 0, "R": 0}}))
    new = new.reading(key, "L")
    assert not any(OLDER in n for n in new.notes), new.notes
    assert new.value == old.value
