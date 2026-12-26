"""Levels read on different input ranges and compared as read, the step between the ranges not characterised, depart
by [AES17 5.2.11] wherever they meet [design 7.2 item 7; design 0, rule 3]: in L1's 0.3 dB shortfall [AES17 6.2.1 b],
in L2 [AES17 6.2.6], in THD+N against output level [AES17 6.3.4] and in dynamic range [AES17 6.4.1], as gain
non-linearity already does [AES17 6.3.7]. Where the step is characterised the levels are moved and nothing departs by
it; where every level compared was read on one range, nothing departs by it either."""
import importlib.util
import os

import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac

_spec = importlib.util.spec_from_file_location(
    "range_step", os.path.join(os.path.dirname(__file__), "test_fix_dac-meas-aes17_range_step.py"))
RS = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RS)

AS_READ = "AES17 5.2.11: the step between the 0 dBV and +6 dBV input ranges is not characterised"


def _as_read(r):
    return [d for d in r.departures if d.startswith("AES17 5.2.11: ") and "is not characterised" in d]


@pytest.fixture(scope="module")
def ladders():
    return RS._ladder(False), RS._ladder(True)


def test_l1_and_l2_depart_where_the_ladder_s_ranges_are_compared_as_read(ladders):
    _, stepped = ladders
    ml = meas.run("aes17.max_levels", TA._inp(stepped))
    TA._readable(ml)
    for key in ("l1Dbfs", "l2V", "l2Dbv", "l2Dbu"):
        for c in ("L", "R", ""):
            r = ml.reading(key, c)
            assert any(d.startswith(AS_READ) for d in r.departures), (key, c, r.departures)
            assert r.named.startswith("by the method of AES17"), (key, c, r.named)


def test_control_l1_and_l2_with_the_step_characterised_or_on_one_range_do_not(ladders):
    same, stepped = ladders
    for parts, char in ((stepped, RS._char()), (same, None)):
        ml = meas.run("aes17.max_levels", TA._inp(parts, analyzer=char))
        for key in ("l1Dbfs", "l2V"):
            for c in ("L", "R", ""):
                assert _as_read(ml.reading(key, c)) == [], (key, c, char)
    # the earlier fix stays: the characterised step is taken out, and L2 says the levels were moved
    ml = meas.run("aes17.max_levels", TA._inp(stepped, analyzer=RS._char()))
    assert any("corrected to the" in n and "characterised steps" in n for n in ml.reading("l2V", "L").notes)


def test_dynamic_range_departs_where_l2_and_the_noise_are_compared_as_read():
    t60 = RS._part("t60", TA._sine(48000, level=-60.0), rng=6, scale_db=RS.STEP_DB)
    rec = {"l2VByChannel": {"L": 0.5, "R": 0.5}, "l2BasisRange": {"L": 0, "R": 0}}
    dr = meas.run("aes17.dynamic_range", TA._inp({"t60": t60}, record=rec))
    for c in "LR":
        r = dr.reading("dynamicRange", c)
        assert any(d.startswith(AS_READ) for d in r.departures), (c, r.departures)
    # the control: the step characterised, L2 moved onto the noise's range, no such departure
    dr = meas.run("aes17.dynamic_range", TA._inp({"t60": t60}, analyzer=RS._char(), record=rec))
    for c in "LR":
        assert _as_read(dr.reading("dynamicRange", c)) == [], c


def _sweep():
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    top = TA._part("lvl:0", TA._sine(48000, level=0.0), dac, rng=6)
    low = TA._part("lvl:-20", TA._sine(48000, level=-20.0), dac, rng=0)
    return {"lvl:0": top, "lvl:-20": low}


def test_thdn_against_output_level_departs_where_a_step_and_l2_are_compared_as_read():
    parts = _sweep()
    # the run's L2, on the lowest range's basis: the step on +6 dBV is compared with it as read
    res = meas.run("aes17.thdn_vs_level", TA._inp(parts, l2=2.0, record={"l2VByChannel": {"L": 2.0, "R": 2.0},
                                                                         "l2BasisRange": {"L": 0, "R": 0}}))
    assert any(d.startswith(AS_READ) for d in res.reading("thdnOutput:0", "L").departures)
    assert _as_read(res.reading("thdnOutput:-20", "L")) == []
    # L2 taken from the step at L1 (on +6 dBV): the step on 0 dBV is compared with it as read; L1's step with itself
    # is not
    res = meas.run("aes17.thdn_vs_level", TA._inp(parts, l2=None))
    assert any(d.startswith(AS_READ) for d in res.reading("thdnOutput:-20", "L").departures)
    assert _as_read(res.reading("thdnOutput:0", "L")) == []
    # the control: the step characterised, nothing compared as read
    char = TA._char(range_steps_db={"0|6": 0.0})
    res = meas.run("aes17.thdn_vs_level", TA._inp(parts, analyzer=char, l2=2.0, record={"l2VByChannel": {"L": 2.0},
                                                                                        "l2BasisRange": {"L": 0}}))
    for d in (0, -20):
        assert _as_read(res.reading(f"thdnOutput:{d}", "L")) == [], d
