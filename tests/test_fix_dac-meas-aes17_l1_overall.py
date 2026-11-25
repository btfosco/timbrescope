"""[design 9.1; AES17 6.2.1]: the device's L1 is the lower of the two channels. Where one channel's L1 was not read,
it may lie under any figure the other gives, so the lower of the two is not a figure: not a reading given as exact,
and not a level later parts are set from (the record holds None), as the DSD highest level withholds its device figure
(dac.meas.dsd). A channel that reached neither by the ladder's top lies over every step and leaves the other's figure
the lower. Simulated DAC only."""
from dac import meas
from dac import signals
from dac.model import spec
from dac.sim.dac import SimulatedDac

import tests.test_dac_aes17 as TA

KW = {"filter": "sharp", "noise_v": 2e-6}


def _ladder_with_a_step_on_the_left_alone(levels=(-10, -3, -1, 0), alone=-1):
    parts = {}
    for lvl in levels:
        chans = "L" if lvl == alone else "LR"
        sig = signals.make(spec("sine", 48000, bits=24, level=float(lvl), freq=997.0, channels=chans))
        parts[f"ladder:{lvl:g}"] = TA._part(f"ladder:{lvl:g}", sig, SimulatedDac(**KW))
    parts["t20"] = TA._part("t20", TA._sine(48000, level=-20.0), SimulatedDac(**KW))
    return parts


def test_l1_of_the_two_is_not_exact_where_one_channel_was_not_read():
    res = meas.run("aes17.max_levels", TA._inp(_ladder_with_a_step_on_the_left_alone()))
    TA._readable(res)
    left, right = res.reading("l1Dbfs", "L"), res.reading("l1Dbfs", "R")
    assert left.value == 0.0 and left.bound is None              # the left reached neither by full scale
    assert right.is_dash                                         # the right was not read at -1 dBFS
    both = res.reading("l1Dbfs", "")
    assert both is not None and both.channel == ""
    assert both.is_dash or both.bound == "<", both
    assert res.record["l1Dbfs"] is None
    assert "L1 0 dBFS" not in res.summary, res.summary
    for ch in "LR":
        assert res.reading("l2V", ch).is_dash


def test_l1_of_the_two_stays_exact_where_both_channels_were_read():
    res = meas.run("aes17.max_levels", TA._inp(_ladder_with_a_step_on_the_left_alone(alone=None)))
    TA._readable(res)
    both = res.reading("l1Dbfs", "")
    assert both.value == 0.0 and both.bound is None
    assert res.record["l1Dbfs"] == 0.0
