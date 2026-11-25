"""Unity is the setting the device calls 0 dB [design 6.1], found under whichever spelling of a control the device
uses: "L" and "left" (and "master" and "main") are one control for its reading, its unity setting and the level the
simulated device plays at. The aliases are the program's own."""
import pytest

from dac.errors import OpenRefused
from dac.sim import presets
from dac.sink import base, simulated
from dac.sink.base import Device, OpenRequest, Readback

SLOW = "sim-slow-filter"


def _device():
    return Device(id="dev-1", name="Test DAC", transport="usb", channels=2, rates=(44100, 48000),
                  formats=("int24",), volume=True, mute=True, dop=False)


def _req():
    return OpenRequest(device_id="dev-1", rate=48000, bits=24)


def _rb(volume_db, unity_db):
    return Readback(rate=48000, physical="int24", integer=True, width=24, volume_db=volume_db, unity_db=unity_db,
                    muted={"master": False}, sole_use=True, transport="usb")


UNITY = {"left": -6.0, "right": -6.0, "main": -6.0}


def test_mixed_spellings_accept_true_unity():
    assert base.conditions(_device(), _req(), _rb({"L": -6.0, "R": -6.0, "master": -6.0}, UNITY)) == []
    assert base.conditions(_device(), _req(), _rb({"1": -6.0, "2": -6.0, "0": -6.0}, UNITY)) == []


@pytest.mark.parametrize("vol,named", [({"L": 0.0, "R": 0.0, "master": 0.0}, ("left", "right", "master")),
                                       ({"L": 0.0, "R": -6.0, "master": -6.0}, ("left",)),
                                       ({"L": -6.0, "R": -6.0, "master": 0.0}, ("master",))])
def test_mixed_spellings_refuse_six_db_above_unity(vol, named):
    failed = base.conditions(_device(), _req(), _rb(vol, UNITY))
    assert [c for c, _ in failed] == ["volume"]
    words = failed[0][1]
    assert words.count("where unity is") == len(named), words
    for w in named:
        assert w in words


def test_the_simulated_device_sets_and_plays_unity_under_another_spelling(tmp_path):
    sink = presets.demo_sink(tmp_path / "state", guard=False)
    sink.set_state(SLOW, unity_db={"left": -6.0, "right": -6.0})
    st = sink.open(OpenRequest(SLOW, 48000, 24))
    try:
        assert sink.state(SLOW)["volumeDb"] == {"L": -6.0, "R": -6.0}
        assert simulated._volume_offset(st.readback()) == 0.0
    finally:
        st.close()
    sink.set_state(SLOW, volume_db={"L": 0.0, "R": 0.0}, unity_db={"left": -6.0, "right": -6.0},
                   stuck=["volume"])
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(SLOW, 48000, 24))
    assert e.value.code == "volume"
