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
from dac.sink.base import OpenRequest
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


def test_the_hookup_names_the_device_the_files_are_played_to(monkeypatch):
    from app.controller import Controller
    monkeypatch.setattr(Controller, "_AUDIO_ON", True)            # (a controller with the computer's audio layer)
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


# -- the fix round: what may play, and where (A), what is said (E1, F1), the suite kept off real devices (G) -----------

def _ctl(tmp_path, layer):
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=False, audio_layer=layer)
    with ctl.lock:
        ctl.settings["analyzer"]["demo"] = False
    return ctl


def test_a1_no_device_is_chosen_for_the_person_on_a_real_route(tmp_path):
    hal, sink = _sink(tmp_path)
    ctl = _ctl(tmp_path, f"fake:{hal.state_file}")
    try:
        for src in ({"source": "Test files", "player": "This computer"}, {"source": "Audio device"}):
            s = _settings(**dict(src, device=""))
            with ctl.lock:
                assert "Choose the playback device" in ctl._dac_device_missing(s)
                assert "not attached" in ctl._dac_device_missing(_settings(**dict(src, device="gone-one")))
                assert ctl._dac_device_missing(_settings(**dict(src, device=DAC))) is None
                assert ctl._dac_device_missing(_settings(demo=True, **dict(src, device=""))) is None
        with pytest.raises(DS.Refusal) as e:
            DS._device_id(sink, {"device": ""})
        assert e.value.code == DS.CODE_GONE
    finally:
        ctl.shutdown()


def test_a1_the_hookup_naming_no_device_can_not_be_confirmed(tmp_path):
    from app.controller import ApiError
    hal, sink = _sink(tmp_path)
    ctl = _ctl(tmp_path, f"fake:{hal.state_file}")
    try:
        ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer", "device": ""}})
        with ctl.lock:
            ctl.settings["analyzer"]["demo"] = False
        n = len(ctl.hookup_info()["checks"])
        with pytest.raises(ApiError) as e:
            ctl.confirm_hookup([True] * n, by="Sam, at the bench")
        assert e.value.code == "dac_device_gone" and ctl.hookup is None
    finally:
        ctl.shutdown()


def test_a2_a_layer_asked_for_and_failed_is_said_never_taken_for_none(tmp_path):
    ctl = _ctl(tmp_path, "no-such-layer")
    try:
        with ctl.lock:
            s = _settings()
            why = ctl._dac_device_missing(s)
            assert "can't be reached" in why and "Manual playback" in why
            info = ctl.dac_info()
        assert info["computerPlays"] == "failed" and "can't be reached" in info["audioWords"]
        assert "can't be reached" in ctl.audio_devices()["words"]
    finally:
        ctl.shutdown()


def test_a2_a_listing_that_fails_is_said_not_an_empty_list(tmp_path, monkeypatch):
    hal, sink = _sink(tmp_path)
    ctl = _ctl(tmp_path, f"fake:{hal.state_file}")
    try:
        h = ctl._audio_hal()
        monkeypatch.setattr(h, "list", lambda: (_ for _ in ()).throw(RuntimeError("the system said no")))
        ctl._audio_list_cache = None
        assert ctl._audio_list() == [] and "could not be listed" in ctl._audio_failed()
    finally:
        ctl.shutdown()


def test_a3_the_hookup_names_the_device_by_name_and_connection_and_says_unmuted_full_volume(tmp_path):
    from app.controller import Controller
    hal, sink = _sink(tmp_path)
    ctl = _ctl(tmp_path, f"fake:{hal.state_file}")
    try:
        ctl._audio_list()
        # (through the controller that has the layer: since 0.31.0 the flag is its own, not the process's)
        lines = " ".join(ctl._dac_hookup_lines(_settings()))
        assert "Bench DAC (USB)" in lines and DAC not in lines
        assert "unmutes Bench DAC (USB) and sets its volume to full (0 dB)" in lines
        direct = " ".join(ctl._dac_hookup_lines(_settings(source="Audio device")))
        assert "sole use of Bench DAC (USB)" in direct and "unmutes" in direct
        ctl._AUDIO_NAMES["hdmi-1"] = ("A display", "hdmi", True)
        shown = " ".join(ctl._dac_hookup_lines(_settings(device="hdmi-1")))
        assert "Anything A display (HDMI) drives" in shown and "full level" in shown
    finally:
        ctl._AUDIO_NAMES.pop("hdmi-1", None)
        ctl.shutdown()


def test_a5_an_underrun_fails_the_play_and_a_change_stops_the_run(tmp_path):
    hal, sink = _sink(tmp_path)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
    try:
        a, _ = _wav(tmp_path / "a.wav", 48000, 24, n=48000 * 2)
        p.play(p.prepare(a))
        hal.tick(DAC, p.stream._ring.capacity + 1000)
        st = p.status()
        assert st["early"] and "ran short" in st["words"] and not st["refusal"]
        hal.change(DAC, rate=44100.0)
        st = p.status()
        assert st["refusal"] and "rate changed" in st["refusal"] and st["refusalCode"] == DS.CODE_PATH
    finally:
        hal.change(DAC, rate=48000.0)
        p.close()


class _Left:
    def __init__(self):
        self.device = type("D", (), {"name": "Bench DAC", "id": DAC})()
        self.restored_ok = False
        self.left = ["The mute (master) could not be put back (refused): in Audio MIDI Setup, Output, turn mute on"]
        self.left_alone = []
        self.moved = ["This computer's default output moved from Speakers to Bench DAC while the program held "
                      "Bench DAC: choose it again in System Settings, Sound, if you want it back."]
        self.notes = []


def test_e1_f1_what_could_not_be_put_back_and_the_output_moving_are_said_at_once(tmp_path):
    ctl = _ctl(tmp_path, None)
    try:
        DV.drain_notices()
        left = _Left()                                 # (a stream's close says these as notices: N7)
        DV.notice("dacNotPutBack", DV.not_put_back_words("Bench DAC", left.left))
        DV.notice("dacOutputMoved", left.moved[0])
        with ctl.lock:
            ctl._dac_said_back(left)
        al = ctl.alerts
        assert "Audio MIDI Setup" in al["dacNotPutBack"]["where"] and "default output moved" in al["dacOutputMoved"]["where"]
    finally:
        ctl.shutdown()


def test_g_the_suite_starts_the_app_without_the_audio_layer():
    import os
    from app import __main__ as M
    assert os.environ.get("TIMBRESCOPE_AUDIO_LAYER") == "off" and M._audio_layer(False) is None



# -- the closing points: the hookup made from what is attached (N1, N2), faults after every reading (N4), overloads
# not counted (N6), the alerts said the same everywhere (N7), the recovery and a direct session (N10) ---------------

def test_n1_the_checks_are_made_from_a_fresh_listing_and_the_key_holds_the_extra_check(tmp_path):
    from app.controller import Controller
    state = tmp_path / "dac" / "devices"
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, devices=_devices() + [
        FH.device_state("hdmi-1", "A display", transport="hdmi", rates=(44100, 48000))])
    ctl = _ctl(tmp_path, f"fake:{hal.state_file}")
    try:
        ctl._AUDIO_NAMES.clear()                                   # a cold cache
        ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer", "device": "hdmi-1"}})
        with ctl.lock:
            ctl.settings["analyzer"]["demo"] = False
        info = ctl.hookup_info()
        text = " ".join(info["checks"])
        assert "A display (HDMI)" in text and "full level" in info["checks"][-1]
        assert Controller._key_mark(info["key"])[0].endswith("|drives")        # (the project's mark comes after it)
    finally:
        ctl.shutdown()


def test_n1_with_the_layer_off_no_device_is_named_and_the_key_holds_none(tmp_path):
    from app.controller import Controller
    ctl = _ctl(tmp_path, None)
    try:
        s = _settings()
        assert Controller._dac_files_device(s) == "" and "|to " not in Controller.hookup_key_of(s)
        assert "Audio MIDI Setup" in " ".join(Controller._dac_hookup_lines(s))
    finally:
        ctl.shutdown()


def test_n2_the_source_is_read_at_confirming_and_the_run_held_to_it(tmp_path):
    state = tmp_path / "dac" / "devices"
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, devices=[
        FH.device_state("hp", "Headphones", transport="built-in", formats=("int24",), source="headphones")])
    ctl = _ctl(tmp_path, f"fake:{hal.state_file}")
    try:
        ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer", "device": "hp"}})
        with ctl.lock:
            ctl.settings["analyzer"]["demo"] = False
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="Sam, at the bench")
        with ctl.lock:
            assert ctl._dac_expect_source() == "headphones"
        hal.plant("hp", source="speakers")
        sink = DV.DeviceSink(hal, state, guard=False, expect_source="headphones")
        with pytest.raises(OpenRefused) as e:
            sink.open(OpenRequest("hp", 48000, 24))
        assert e.value.code in ("source", "speakers")
    finally:
        ctl.shutdown()


class _St:
    changes, faults, error = [], 2, None


def test_n4_a_fault_after_any_reading_is_a_refusal_on_both_routes():
    import types
    stream = types.SimpleNamespace(device=None, req=None, readback=lambda: None, status=lambda: _St())
    r = DS.live_refusal(stream, readback=object())
    assert r is not None and r.code == DS.CODE_PATH and "buffer layout" in r.words
    entry = types.SimpleNamespace(number=3)
    faulty = types.SimpleNamespace(status=lambda: {"exit": None, "early": True, "fault": True, "words": "ran short"})
    with pytest.raises(DS._Again):                                 # (after the closing pilot too)
        DS._FileListener._still_playing(types.SimpleNamespace(player=faulty, _timings={}), entry, closing=True)
    changed = types.SimpleNamespace(status=lambda: {"refusal": "The device went away.", "refusalCode": DS.CODE_PATH})
    with pytest.raises(DS.Refusal):
        DS._FileListener._still_playing(types.SimpleNamespace(player=changed, _timings={}), entry)


def test_n6_overloads_not_counted_reach_the_player_and_the_record(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, no_listener=True)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
    try:
        a, _ = _wav(tmp_path / "a.wav", 48000, 24)
        p.play(p.prepare(a))
        assert p.status()["overloadsCounted"] is False and p.played_to()["overloadsCounted"] is False
    finally:
        p.close()
    from app import dacanalyse as A
    assert callable(A._played_words)


def test_n7_the_sink_s_notices_become_the_two_alerts(tmp_path):
    ctl = _ctl(tmp_path, None)
    try:
        DV.drain_notices()
        DV.notice("dacNotPutBack", "Bench DAC: The rate could not be put back: in Audio MIDI Setup, Format, choose 48000 Hz")
        DV.notice("dacOutputMoved", "This computer's default output moved from Speakers to Bench DAC")
        info = ctl.dac_info()
        assert info is not None and "Audio MIDI Setup" in ctl.alerts["dacNotPutBack"]["where"]
        assert "moved" in ctl.alerts["dacOutputMoved"]["where"]
    finally:
        ctl.shutdown()


def test_n10_the_recovery_applies_only_records_of_the_controller_s_own_layer(tmp_path):
    from dac.sink import restore
    other = tmp_path / "config" / "dac" / "devices"
    hal = FH.FakeHal(other / DV.FAKE_STATE_FILE, devices=_devices())
    sink = DV.DeviceSink(hal, other, guard=False)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    restore.hand_over(st.record_path)                              # left behind by a session of another layer
    ctl = _ctl(tmp_path, "fake:" + str(tmp_path / "elsewhere.json"))
    try:
        assert len(restore.read_records(other)) == 1 and hal.rate(DAC) == 96000.0
    finally:
        ctl.shutdown()
    hal.plant(DAC, hog_pid=-1)


def test_n10_a_direct_session_whose_device_changes_gives_the_old_back_at_once(tmp_path):
    ctl = _ctl(tmp_path, None)
    gone = []
    try:
        class S:
            closed, restored_ok, device = False, True, None

            def stop(self):
                pass

            def close(self):
                gone.append(True)
        with ctl.lock:
            ctl.settings["dac"].update(source="Audio device", device="new-one")
            ctl._dac_held = {"stream": S(), "sink": None, "qa": None, "key": ("old-one", "PCM 48 kHz 24-bit"),
                             "since": "", "format": "", "demo": False}
            ctl._dac_settle_hold()
        assert gone and ctl._dac_held is None
    finally:
        ctl.shutdown()


def test_two_controllers_of_different_audio_layers_in_one_process_each_keep_their_own(tmp_path):
    """(0.30.0 left this) whether the program has the computer's audio devices was one flag for the whole process
    (Controller._AUDIO_ON, set by the controller last made): a second controller made without a layer turned it off for
    the first. Each controller carries its own now: its hookup's key and checks name the device only where it has a
    layer (here a fake one; the other none)."""
    hal, _ = _sink(tmp_path)
    with_layer = _ctl(tmp_path / "a", f"fake:{hal.state_file}")
    without = _ctl(tmp_path / "b", None)
    try:
        s = _settings()
        assert f"|to {DAC}" in with_layer.hookup_key_of(s) and "|to " not in without.hookup_key_of(s)
        assert with_layer._dac_files_device(s) == DAC and without._dac_files_device(s) == ""
        assert "Audio MIDI Setup" not in " ".join(with_layer._dac_hookup_lines(s))
        assert "Audio MIDI Setup" in " ".join(without._dac_hookup_lines(s))
        # (review F10) the devices' names a controller listed are its own too: another names none of them
        with_layer._audio_list()
        assert "Bench DAC (USB)" in " ".join(with_layer._dac_hookup_lines(s))
        assert with_layer._dac_device_name(_settings(source="Audio device")) == "Bench DAC (USB)"
        assert without._audio_words(DAC) == "the playback device chosen" and DAC not in without._AUDIO_NAMES
    finally:
        with_layer.shutdown()
        without.shutdown()
