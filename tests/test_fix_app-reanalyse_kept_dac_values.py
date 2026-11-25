"""A kept run analysed again [design F10 step 1] with stored dac values that the limits of a digital source (the PCM
folding frequency [AES17 3.2 NOTE, 3.3 NOTE 1], a digital sweep's stop) now refuse: a change that doesn't name the dac
group, or the sweep's own group, is checked as a change of settings is (check_consistency's patch), not refused on
values it doesn't touch. A change that names the dac group is still checked against them."""
import pytest

from app import reanalyse as RA
from app import settings as ST


def _kept_with_dac_past_folding():
    s = ST.defaults()
    s["dac"].update({"source": "Audio device", "format": "PCM", "rate": 44100, "bandEdge": 24000.0})
    with pytest.raises(ST.SettingsError):
        ST.check_consistency(s)         # the present checks refuse the stored values as a whole
    return s


def test_a_change_elsewhere_is_not_refused_on_dac_values_it_does_not_touch():
    s = _kept_with_dac_past_folding()
    out, changed = RA.check_changes(s, {"thd": {"win": "Hann"}})
    assert out["thd"]["win"] == "Hann"
    assert out["dac"]["bandEdge"] == 24000.0
    assert [c["setting"] for c in changed] == ["thd.win"]


def test_a_change_to_the_dac_group_is_still_checked_against_the_folding_frequency():
    s = _kept_with_dac_past_folding()
    with pytest.raises(RA.Refused) as e:
        RA.check_changes(s, {"dac": {"bandEdge": 23000.0}})
    assert e.value.code == "invalid_setting" and "folding frequency" in e.value.message
