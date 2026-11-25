"""A PCM stream's upper band-edge is at most its folding frequency, half its rate [AES17 3.2 NOTE, 3.3 NOTE 1]: the
settings refuse one above it, so no digital run is started that asks for a tone the stream can't carry."""
import pytest

from app import dacsource as DS
from app import settings as ST
from dac import signals as SG


def _digital(rate):
    return ST.validate_patch(ST.defaults(), {"dac": {"source": "Test files", "format": "PCM", "rate": rate}})


@pytest.mark.parametrize("rate", [44100, 48000])
def test_a_50_khz_band_edge_is_refused_at_44_1_and_48_khz(rate):
    s = _digital(rate)
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"dac": {"bandEdge": 50000}})
    assert e.value.key == "bandEdge" and f"{rate / 2000:g} kHz" in e.value.message
    # nor reached by lowering the rate under an edge already set
    hi = ST.validate_patch(_digital(96000), {"dac": {"bandEdge": 40000}})
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(hi, {"dac": {"rate": rate}})
    assert e.value.key == "bandEdge"


@pytest.mark.parametrize("rate", [44100, 48000])
def test_an_edge_at_the_folding_frequency_is_accepted_and_signal_modulation_plays(rate):
    s = ST.validate_patch(_digital(rate), {"dac": {"bandEdge": rate / 2}, "nmod": {"what": "Signal modulation (6.4.4)"}})
    ps = DS.plans("nmod", s)
    assert [p.name for p in ps] == ["sigmod"]
    SG.make(ps[0].spec)                       # 0.4999 of the edge, under half the rate


def test_the_analyzer_route_and_dsd_are_not_held_to_a_pcm_rate():
    s = ST.validate_patch(ST.defaults(), {"dac": {"rate": 48000, "bandEdge": 50000}})
    assert s["dac"]["bandEdge"] == 50000.0
    t = ST.validate_patch(ST.defaults(), {"dac": {"source": "Test files", "format": "DSD", "rate": 48000,
                                                  "bandEdge": 50000}})
    assert t["dac"]["bandEdge"] == 50000.0
