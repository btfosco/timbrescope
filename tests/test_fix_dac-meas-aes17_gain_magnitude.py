"""[AES17 6.2.4]: "the gain matching shall be the greatest difference in levels, expressed in dB". A difference between
the greatest and the least level is a magnitude: the same two channels, one 0.1 dB lower than the other, give 0.1 dB
whichever of them is the lower. Which channel is the louder is kept in the reading's notes and in the summary."""
import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac


def _gain_matching(gains):
    sig = TA._sine(48000, level=-20.0)
    kw = {"filter": "sharp", "noise_v": 2e-6, "channel_gain_db": gains}
    t20 = TA._part("t20", sig, SimulatedDac(**kw))
    sw = TA._part("t20:swapped", sig, SimulatedDac(**kw), swap=True)
    return meas.run("aes17.gain_matching", TA._inp({"t20": t20, "t20:swapped": sw}))


@pytest.mark.parametrize("gains, louder", [((0.0, -0.1), "left"), ((-0.1, 0.0), "right")])
def test_gain_matching_is_the_same_positive_figure_in_either_order(gains, louder):
    res = _gain_matching(gains)
    TA._readable(res)
    r = res.reading("gainMatching")
    assert r.value == pytest.approx(0.1, abs=0.005), r.value
    assert any(f"the {louder} channel the louder" in n for n in r.notes), r.notes
    assert f"the {louder} channel the louder" in res.summary, res.summary


def test_gain_matching_names_no_louder_channel_where_the_two_levels_are_equal():
    # the same capture given as the cable-swapped one: the two differences are equal, so the DAC's own is exactly 0
    # and all of it is the analyzer's; neither channel is the louder
    sig = TA._sine(48000, level=-20.0)
    t20 = TA._part("t20", sig, SimulatedDac(filter="sharp", noise_v=2e-6, channel_gain_db=(0.0, -0.1)))
    res = meas.run("aes17.gain_matching", TA._inp({"t20": t20, "t20:swapped": t20}))
    TA._readable(res)
    r = res.reading("gainMatching")
    assert r.value == 0.0
    assert not any("louder" in n for n in r.notes), r.notes
    assert "louder" not in res.summary, res.summary
    assert any("the two channels equal in level" in n for n in r.notes), r.notes
    assert "the two channels equal in level" in res.summary, res.summary
