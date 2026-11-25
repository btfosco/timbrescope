"""A volume control the device says it has, by naming its unity setting, must be read back [design 6.1]: once the
channels report, a master with a unity setting but no reading is refused, not passed."""
from dac import pathcheck
from dac.sink import base
from dac.sink.base import Device, OpenRequest, Readback


def _device():
    return Device(id="dev-1", name="Test DAC", transport="usb", channels=2, rates=(44100, 48000),
                  formats=("int24",), volume=True, mute=True, dop=False)


def _req():
    return OpenRequest(device_id="dev-1", rate=48000, bits=24)


def _rb(volume_db, unity_db):
    return Readback(rate=48000, physical="int24", integer=True, width=24, volume_db=volume_db, unity_db=unity_db,
                    muted={"master": False}, sole_use=True, transport="usb")


def test_an_unread_master_with_a_unity_setting_is_refused():
    unity = {"master": 0.0, "L": 0.0, "R": 0.0}
    for vol in ({"master": None, "L": 0.0, "R": 0.0}, {"L": 0.0, "R": 0.0}):
        failed = base.conditions(_device(), _req(), _rb(vol, unity))
        assert [c for c, _ in failed] == ["volume"], vol
        assert "volume of the master could not be read back" in failed[0][1]
        # The path check's own verdict goes through the same judge.
        assert pathcheck.readback(_rb(vol, unity), _req(), _device()).word == "failed"


def test_master_alone_and_channels_alone_still_pass():
    assert base.conditions(_device(), _req(), _rb({"master": 0.0, "L": None, "R": None}, {"master": 0.0})) == []
    assert base.conditions(_device(), _req(), _rb({"L": 0.0, "R": 0.0}, {"L": 0.0, "R": 0.0})) == []
    assert base.conditions(_device(), _req(), _rb({"master": 0.0, "L": 0.0, "R": 0.0},
                                                  {"master": 0.0, "L": 0.0, "R": 0.0})) == []
    # A channel left unread is named once, not twice.
    failed = base.conditions(_device(), _req(), _rb({"R": 0.0}, {"L": 0.0, "R": 0.0}))
    assert failed[0][1].count("left channel could not be read back") == 1
