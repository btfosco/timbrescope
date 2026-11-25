"""A project saved with DAC values that were accepted before the PCM folding-frequency limit [AES17 3.2 NOTE, 3.3
NOTE 1] and the digital sweep-stop limit were added still takes changes on its other pages: those two limits are
checked when a change names the dac group, or, for a sweep stop, the sweep's own group. A change that does name them
is still refused, so the earlier limits hold."""
import pytest

from app import settings as ST


def _stored():
    """Settings as a project load puts them back (no check): a digital PCM source at 44.1 kHz with a 24 kHz edge,
    and 25 kHz sweep stops under an analyzer at 96 kHz."""
    s = ST.defaults()
    s["analyzer"]["rate"] = 96000
    s["dac"].update(source="Test files", format="PCM", rate=44100, capture=192000, bandEdge=24000.0)
    s["tvf"]["stop"] = 25000.0
    s["xtalk"]["stop"] = 25000.0
    return s


@pytest.mark.parametrize("patch", [{"thd": {"fft": 65536}}, {"noise": {"fft": 65536}}, {"session": {"name": "x"}}])
def test_a_change_on_another_page_is_taken(patch):
    out = ST.validate_patch(_stored(), patch)
    g, kv = next(iter(patch.items()))
    k, v = next(iter(kv.items()))
    assert out[g][k] == v


def test_a_change_naming_the_dac_group_is_refused_on_the_band_edge():
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(_stored(), {"dac": {"rate": 44100}})
    assert e.value.key == "bandEdge" and "22.05 kHz" in e.value.message


@pytest.mark.parametrize("g", ["tvf", "xtalk"])
def test_a_change_naming_the_sweep_is_refused_on_its_stop(g):
    s = _stored()
    s["dac"]["bandEdge"] = 20000.0
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {g: {"pts": "3"}})
    assert e.value.group == g and e.value.key == "stop"


def test_without_a_change_every_limit_is_checked():
    with pytest.raises(ST.SettingsError) as e:
        ST.check_consistency(_stored())
    assert e.value.key == "bandEdge"
