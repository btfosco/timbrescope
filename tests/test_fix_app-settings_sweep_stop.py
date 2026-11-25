"""The frequency and crosstalk sweeps of a digital run play at the DAC's rate and are captured at dac.capture
(app.dacsource): their 'To' is held to those, not to the analyzer's own rate, which the run doesn't use; on the
analyzer's outputs it is held to the analyzer's rate as before."""
import pytest

from app import dacsource as DS
from app import settings as ST


def _digital():
    s = ST.validate_patch(ST.defaults(), {"analyzer": {"rate": 48000}})
    return ST.validate_patch(s, {"dac": {"source": "Test files", "format": "PCM", "rate": 96000, "capture": 192000,
                                         "bandEdge": 40000}})


@pytest.mark.parametrize("g", ["tvf", "xtalk"])
def test_a_40_khz_stop_is_accepted_on_a_96_khz_dac_with_192_khz_capture(g):
    s = ST.validate_patch(_digital(), {g: {"stop": 40000, "pts": 3}})
    assert s[g]["stop"] == 40000.0
    assert max(p.spec.freq or 0 for p in DS.plans(g, s)) > 39000


@pytest.mark.parametrize("g", ["tvf", "xtalk"])
def test_a_stop_past_the_dac_s_rate_is_still_refused(g):
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(_digital(), {g: {"stop": 48000}})
    assert e.value.key == "stop"


@pytest.mark.parametrize("g", ["tvf", "xtalk"])
def test_the_same_stop_on_the_analyzer_s_outputs_is_refused_at_its_rate(g):
    s = ST.validate_patch(ST.defaults(), {"analyzer": {"rate": 48000}})
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {g: {"stop": 40000, "pts": 3}})
    assert e.value.key == "stop" and "23520 Hz" in e.value.message
