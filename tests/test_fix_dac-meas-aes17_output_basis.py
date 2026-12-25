"""THD+N against output level [AES17 6.3.4] takes each step's total against L2 on one range basis [design 7.2 item 7].

The run's L2 is on the lowest range's basis (max_levels). A step read on a higher range whose level reads 0.05 dB high
there (the characterised step between ranges) is put on that basis before it is taken against L2; so is the step that
stands in for L2 when the run has none. A linear DAC's steps then sit at their own levels re L2: 0 dB and -20 dB."""
import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac

OFFSET_DB = 0.05


def _parts():
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    # the full-scale step on the 12 dBV range, its left input reading OFFSET_DB high there; the -20 dB step on the
    # lowest (0 dBV) range
    top = TA._part("lvl:0", TA._sine(48000, level=0.0), dac, rng=12, gain_left_db=OFFSET_DB)
    low = TA._part("lvl:-20", TA._sine(48000, level=-20.0), dac, rng=0)
    char = TA._char(range_steps_db={"0|6": OFFSET_DB, "6|12": 0.0})
    return {"lvl:0": top, "lvl:-20": low}, char


def _x(res, d):
    s = next(s for s in res.series if s.key == "thdnVsOutput:L")
    return dict(zip(s.reading_keys, s.x))[f"thdnOutput:{d}"]


def test_the_stored_l2_and_each_step_on_the_lowest_ranges_basis():
    parts, char = _parts()
    res = meas.run("aes17.thdn_vs_level", TA._inp(parts, analyzer=char, l2=2.0, record={
        "l2VByChannel": {"L": 2.0}, "l2BasisRange": {"L": 0, "": 0}}))
    TA._readable(res)
    assert _x(res, 0) == pytest.approx(0.0, abs=0.02)
    assert _x(res, -20) == pytest.approx(-20.0, abs=0.02)


def test_the_zero_step_standing_in_for_l2_on_the_lowest_ranges_basis():
    parts, char = _parts()
    res = meas.run("aes17.thdn_vs_level", TA._inp(parts, analyzer=char, l2=None))
    TA._readable(res)
    assert _x(res, 0) == pytest.approx(0.0, abs=1e-9)
    assert _x(res, -20) == pytest.approx(-20.0, abs=0.02)
