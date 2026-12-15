"""The device sink's closing points, on the fake audio layer: the output's source held to what the hookup was
confirmed with and watched during a play; the checks just before the callback starts; the feed's end read with its
error; a start that fails; a failed open saying what it could not put back; the rate and format put back as a pair
and read together; volume and mute kept as meant and as confirmed; a device with several output streams refused.
Nothing here reaches the computer's audio devices."""
import threading
import time

import numpy as np
import pytest

from conftest import need_native
from dac.errors import OpenRefused
from dac.sink import device as DV
from dac.sink import fakehal as FH
from dac.sink import restore
from dac.sink.base import Feeder, OpenRequest, array_feed

DAC, HP = "usb-dac-1", "builtin-hp"


@pytest.fixture(autouse=True)
def _native():
    need_native("the audio ring")
    DV.drain_notices()


def _sink(tmp_path, clock="manual", expect_source=None):
    state = tmp_path / "dac" / "devices"
    devs = [FH.device_state(DAC, "Bench DAC", transport="usb", volume={"master": -20.0, "1": -3.0, "2": -3.0},
                            mute={"master": True}),
            FH.device_state(HP, "Headphones", transport="built-in", formats=("int24",), source="headphones")]
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, devices=devs, clock=clock)
    return hal, DV.DeviceSink(hal, state, guard=False, expect_source=expect_source)


def _records(sink):
    return restore.read_records(sink.state_dir)


# N2 ---------------------------------------------------------------------------------------------------------------

def test_n2_a_source_other_than_the_one_confirmed_is_refused_at_open(tmp_path):
    hal, sink = _sink(tmp_path, expect_source="headphones")
    hal.plant(HP, source="line")
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(HP, 48000, 24))
    assert e.value.code == "source" and hal.calls == []


def test_n2_the_watcher_stops_the_play_at_once_when_the_source_changes(tmp_path):
    hal, sink = _sink(tmp_path, clock="real", expect_source="headphones")
    with sink.open(OpenRequest(HP, 48000, 24)) as st:
        st.play(array_feed(np.zeros((4800, 2), dtype=np.int64), 24, loop=True), loop=True)
        hal.plant(HP, source="speakers")
        time.sleep(DV.WATCH_S * 3)
        assert st._handle is None and st._ring is None          # taken apart without anyone asking for a status
        assert any("moved from headphones to speakers" in c for c in st._watched)


def test_n2_an_unknown_source_code_is_shown_and_offered_with_the_check(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(HP, source="'xyzw'")
    d = {x["id"]: x for x in DV.describe(hal)}
    assert d[HP]["source"] == "'xyzw'" and d[HP]["drives"] and not d[HP]["speakers"]


# N3 ---------------------------------------------------------------------------------------------------------------

def test_n3_a_change_while_the_ring_fills_starts_nothing(tmp_path, monkeypatch):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        real = st._run_pump

        def slow(*a):
            hal.plant(DAC, hog_pid=FH.OTHER_PID)                   # sole use lost while the ring fills
            real(*a)
        monkeypatch.setattr(st, "_run_pump", slow)
        with pytest.raises(OpenRefused) as e:
            st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24))
        assert e.value.code == "sole_use" and st._handle is None and not hal._runs
        hal.plant(DAC, hog_pid=hal.pid)


# N5 ---------------------------------------------------------------------------------------------------------------

def test_n5_a_feeder_that_failed_is_never_read_as_ended():
    class Broken:
        bits, channels, length = 24, 2, 10

        def frames(self, start, n):
            raise RuntimeError("broken")
    f = Feeder(Broken(), capacity=8, chunk=4).start()
    for _ in range(100):
        err, ended = f.state()
        if err is not None:
            break
        time.sleep(0.01)
    assert isinstance(err, RuntimeError) and ended is False
    f.stop()


# N6 ---------------------------------------------------------------------------------------------------------------

def test_n6_a_failed_start_whose_taking_apart_failed_keeps_the_ring(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        hal.plant(DAC, start_fails=["the device's callback could not be let go of (planted)"])
        with pytest.raises(OpenRefused):
            st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24))
        assert st._kept_rings and "kept, not freed" in st.notes[-1]
        hal.plant(DAC, start_fails=[])
        with pytest.raises(OpenRefused):                           # a clean failure frees it
            st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24))
        assert len(st._kept_rings) == 1
        hal.plant(DAC, start_fails=None)


def test_n6_overloads_not_counted_reach_the_status_and_its_json(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, no_listener=True)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24))
        assert st.status().to_json()["overloadsCounted"] is False


# N7 ---------------------------------------------------------------------------------------------------------------

def test_n7_a_failed_open_says_what_it_could_not_put_back(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, virtual_for={"int24": "int32"}, physical="int16", raises=["mute"])
    with pytest.raises(OpenRefused):
        sink.open(OpenRequest(DAC, 48000, 24))
    kinds = dict(DV.drain_notices())
    assert "dacNotPutBack" not in kinds                             # (mute was never set: nothing left)
    hal.plant(DAC, raises=[], virtual_for={})
    st = sink.open(OpenRequest(DAC, 96000, 24))
    hal.plant(DAC, raises=["rate"])
    st.close()
    kinds = dict(DV.drain_notices())
    assert "The rate" in kinds["dacNotPutBack"] and "Audio MIDI Setup" in kinds["dacNotPutBack"]
    hal.plant(DAC, raises=[])


def test_n7_sole_use_is_given_up_even_when_the_first_read_fails(tmp_path, monkeypatch):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    monkeypatch.setattr(hal, "alive", lambda uid: (_ for _ in ()).throw(DV.HalError("no")))
    ok, left, alone = DV.put_back(hal, DAC, st.record.settings)
    assert not ok and hal.hog_pid(DAC) == -1
    monkeypatch.undo()
    hal.plant(DAC, hog_pid=hal.pid)
    st.close()


# N8 ---------------------------------------------------------------------------------------------------------------

def test_n8_a_rate_change_that_undoes_the_format_is_listed_and_the_record_kept(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    hal.plant(DAC, format_on_rate="int16")                         # putting the rate back resets the format
    ok, left, alone = DV.put_back(hal, DAC, st.record.settings)
    assert ok and hal.state(DAC)["physical"]["name"] == "int24"     # the format put back after the rate
    hal.plant(DAC, format_on_rate=None)
    st.close()


def test_n8_at_a_later_start_only_the_value_written_last_is_the_program_s(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    st.record.settings.setdefault("seen", {})["rate"] = [96000.0, 88200.0]
    hal.change(DAC, rate=88200.0)                                  # seen during the run, chosen by the person since
    ok, left, alone = DV.put_back(hal, DAC, st.record.settings, live=False)
    assert ok and hal.rate(DAC) == 88200.0 and any("rate was changed" in w for w in alone)
    hal.change(DAC, rate=96000.0)
    st.close()


# N9 ---------------------------------------------------------------------------------------------------------------

def test_n9_a_control_that_can_not_be_read_is_not_put_back_not_changed_by_someone(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    hal.plant(DAC, volume_db={"master": None, "1": 0.0, "2": 0.0})
    ok, left, alone = DV.put_back(hal, DAC, st.record.settings)
    assert not ok and any("volume (master)" in w for w in left) and not any("master" in w for w in alone)
    hal.plant(DAC, volume_db={"master": 0.0, "1": 0.0, "2": 0.0})
    st.close()


def test_n9_intent_and_confirmed_are_kept_apart_and_a_late_unity_is_undone(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    s = st.record.settings
    assert s["set"]["volumeDb"]["master"] == 0.0 and s["seen"]["volumeDb"]["master"] == 0.0
    del s["seen"]["volumeDb"]["1"]                                 # channel 1's write never confirmed
    hal.plant(DAC, volume_db={"master": 0.0, "1": -7.0, "2": 0.0})  # ... and it reads otherwise (still landing)
    ok, left, alone = DV.put_back(hal, DAC, s)
    assert ok and hal.state(DAC)["volumeDb"]["1"] == -3.0           # written back, as the rate is
    st.close()


# N10 --------------------------------------------------------------------------------------------------------------

def test_n10_a_device_with_several_output_streams_is_refused(tmp_path, monkeypatch):
    hal, sink = _sink(tmp_path)
    monkeypatch.setattr(hal, "layout", lambda uid: [2, 2])
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 48000, 24))
    assert e.value.code == "format" and "2 output streams" in e.value.words and hal.calls == []
