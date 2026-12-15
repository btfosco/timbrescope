"""This computer's own player of test files (app.dacplayer.DevicePlayer) and the routes around it, on the fake audio
layer: each file played by the program itself to the device chosen, with sole use, its rate set from the file and read
back before it plays; the run's record names the device and each read-back; the hookup's key, its checks and the next
run say so; the controller lists the devices and holds the device on the audio-device route of a real analyzer.
Nothing here loads the real layer or reaches the computer's audio devices."""
import time
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native
from dac.errors import OpenRefused
from dac.files.wav import write_wav
from dac.sink import device as DV
from dac.sink import fakehal as FH
from app import dacplayer as DP
from app import dacsource as DS

DAC = "usb-dac-1"


@pytest.fixture(autouse=True)
def _native():
    need_native("the audio ring")


def _devices():
    return [FH.device_state(DAC, "Bench DAC", transport="usb", volume={"master": -20.0}, mute={"master": False}),
            FH.device_state("spk", "Speakers", transport="built-in", rates=(44100, 48000), formats=("float32",),
                            physical="float32", default=True)]


def _sink(tmp_path, clock="manual"):
    state = tmp_path / "dac" / "devices"
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, devices=_devices(), clock=clock)
    return hal, DV.DeviceSink(hal, state, guard=False)


def _wav(path, rate, bits, n=4800):
    codes = (np.arange(n * 2).reshape(n, 2) % 2000 - 1000).astype(np.int64)
    write_wav(path, codes, rate, bits)
    return path, codes


class _Now:
    """A timer that starts at once (tests)."""

    def __init__(self, s, fn, args=()):
        self.fn, self.args, self.daemon = fn, args, True

    def start(self):
        self.fn(*self.args)

    def cancel(self):
        pass


def test_each_file_s_rate_is_set_under_sole_use_and_read_back_before_it_plays(tmp_path):
    hal, sink = _sink(tmp_path)
    found = hal.state(DAC)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
    try:
        assert p.check() == ""
        a, codes = _wav(tmp_path / "a.wav", 44100, 16)
        b, _ = _wav(tmp_path / "b.wav", 96000, 24)
        src = p.prepare(a)
        assert hal.rate(DAC) == 44100.0 and hal.hog_pid(DAC) == hal.pid      # set before the play, under sole use
        p.play(src)
        for _ in range(12):
            hal.tick(DAC, 512)
            time.sleep(0.002)
        out = hal.output(DAC)
        assert np.array_equal(DV.from_float(out[:4800], 16), codes)
        src = p.prepare(b)
        assert hal.rate(DAC) == 96000.0 and sum(1 for c in hal.calls if c[0] == "take") == 1
        got = p.played_to()
        assert got["device"]["name"] == "Bench DAC"
        assert [(x["rate"], x["readback"]["rate"], x["readback"]["width"], x["readback"]["soleUse"])
                for x in got["readbacks"]] == [(44100, 44100.0, 24, True), (96000, 96000.0, 24, True)]
    finally:
        p.close()
    now = hal.state(DAC)
    assert now["rate"] == found["rate"] and now["volumeDb"] == found["volumeDb"] and hal.hog_pid(DAC) == -1


def test_no_device_chosen_or_one_not_attached_is_said(tmp_path):
    hal, sink = _sink(tmp_path)
    assert DP.DevicePlayer(sink, "").check() == DP.NO_DEVICE_WORDS
    assert "is not attached" in DP.DevicePlayer(sink, "gone-one").check()
    assert DP.DevicePlayer.check_code == DS.CODE_GONE


def test_a_device_another_program_holds_is_refused_at_the_first_file(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, hog_pid=FH.OTHER_PID)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c")
    a, _ = _wav(tmp_path / "a.wav", 48000, 24)
    with pytest.raises(OpenRefused) as e:
        p.prepare(a)
    assert e.value.code == "sole_use"
    assert DS._refusal_of(e.value).code == DS.CODE_BUSY
    p.close()


def test_a_device_in_use_is_refused_as_busy_with_its_condition(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, running_elsewhere=True)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c")
    a, _ = _wav(tmp_path / "a.wav", 48000, 24)
    with pytest.raises(OpenRefused) as e:
        p.prepare(a)
    r = DS._refusal_of(e.value)
    assert r.code == DS.CODE_BUSY and "in use by another program" in r.words
    p.close()


def test_an_underrun_in_a_play_is_said_by_the_player(tmp_path):
    hal, sink = _sink(tmp_path)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
    try:
        a, _ = _wav(tmp_path / "a.wav", 48000, 24, n=48000 * 2)
        p.play(p.prepare(a))
        hal.tick(DAC, p.stream._ring.capacity + 1000)
        assert "ran short" in p.status()["words"]
    finally:
        p.close()


def test_file_player_picks_the_device_player_where_there_is_a_device_sink(tmp_path):
    hal, sink = _sink(tmp_path)
    s = {"dac": {"source": "Test files", "player": "This computer", "device": DAC}}
    p = DS.file_player(s, object(), tmp_path / "c", sink=sink)
    assert isinstance(p, DP.DevicePlayer) and p.device_id == DAC
    assert isinstance(DS.file_player(s, object(), tmp_path / "c"), DP.ComputerPlayer)    # no audio layer: macOS's


def test_the_audio_device_route_on_a_real_analyzer_uses_the_device_sink_with_a_layer(tmp_path):
    hal, _ = _sink(tmp_path)
    s = {"dac": {"source": "Audio device", "device": DAC}}
    sink = DS.sink_from_settings(s, object(), tmp_path / "dac" / "devices", layer=hal)
    assert isinstance(sink, DV.DeviceSink)
    from dac.errors import NotBuilt
    with pytest.raises(NotBuilt):
        DS.sink_from_settings(s, object(), tmp_path / "dac" / "devices")


def test_the_record_names_the_device_and_each_read_back():
    from app import dacanalyse as A
    words = A._played_words({"readback": {"rate": 96000, "width": 24, "integer": True, "soleUse": True,
                                          "volumeDb": {"master": 0.0}}})
    assert words == "96000 Hz, 24-bit integer, sole use held, volume at unity"


def _settings(demo=False, **dac):
    from app import settings as ST
    s = ST.defaults()
    s["analyzer"]["demo"] = demo
    s["dac"].update(dict({"source": "Test files", "player": "This computer", "device": DAC}, **dac))
    return s


def test_the_hookup_names_the_device_the_files_are_played_to():
    from app.controller import Controller
    s = _settings()
    key = Controller.hookup_key_of(s)
    assert f"|player This computer|to {DAC}" in key
    assert Controller._dac_key_parts(key)["to"] == DAC
    assert Controller._dac_files_device(_settings(demo=True)) == ""
    assert Controller._dac_files_device(_settings(player="I play them")) == ""
    lines = " ".join(Controller._dac_hookup_lines(s))
    assert "sole use of the playback device" in lines and "Not yet confirmed exact on a real DAC" in lines
    assert "Audio MIDI Setup" not in lines
    old = Controller.hookup_key_of(_settings(device=""))
    assert "|to " not in old and "Audio MIDI Setup" in " ".join(Controller._dac_hookup_lines(_settings(device="")))
    assert "the device this computer plays the files to" in Controller._hookup_key_change_words(old, key)


def test_the_controller_lists_the_fake_devices_and_says_how_this_computer_plays(tmp_path):
    from app.controller import Controller
    from app.store import Store
    hal, _ = _sink(tmp_path)
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=False,
                     audio_layer=f"fake:{hal.state_file}")
    try:
        with ctl.lock:
            ctl.settings["analyzer"]["demo"] = False
        out = ctl.audio_devices()
        assert {d["id"] for d in out["devices"]} == {DAC, "spk"} and out["default"] == "spk" and "words" not in out
        assert ctl.dac_info()["computerPlays"] == "device"
    finally:
        ctl.shutdown()
    plain = Controller(Store(tmp_path / "d2", config_dir=tmp_path / "c2"), demo=False)
    try:
        with plain.lock:
            plain.settings["analyzer"]["demo"] = False
        assert plain.audio_devices()["devices"] == [] and plain.dac_info()["computerPlays"] == "system"
    finally:
        plain.shutdown()
