"""The device sink against the faults a real device can show, on the fake audio layer (which models them): a set that
raises, a control that can be read and not set, a physical format whose choice turns the callback's format, formats
offered only at some rates, a change that lands late, a step of putting back that fails, another program taking the
device between two reads, a callback handed another buffer layout, a listener that can't be added, a callback that
won't stop, the default output moving. The rule held: every write is preceded by proof that the device is this
process's and followed by a read-back that is acted on. Nothing here reaches the computer's audio devices."""
import threading
import time

import numpy as np
import pytest

from conftest import need_native
from dac.errors import OpenRefused
from dac.sink import device as DV
from dac.sink import fakehal as FH
from dac.sink import restore
from dac.sink.base import OpenRequest, array_feed
from dac.sink.hal import FLAG_NONMIXABLE, PhysFormat

DAC, SPK, HP = "usb-dac-1", "builtin-spk", "builtin-hp"


@pytest.fixture(autouse=True)
def _native():
    need_native("the audio ring")


def _sink(tmp_path, clock="manual", **extra):
    state = tmp_path / "dac" / "devices"
    devs = [FH.device_state(DAC, "Bench DAC", transport="usb", volume={"master": -20.0, "1": -3.0, "2": -3.0},
                            mute={"master": True}, **extra),
            FH.device_state(SPK, "Speakers", transport="built-in", formats=("int24",), source="speakers",
                            default=True),
            FH.device_state(HP, "Headphones", transport="built-in", formats=("int24",), source="headphones")]
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, devices=devs, clock=clock)
    return hal, DV.DeviceSink(hal, state, guard=False)


def _as_found(hal, uid):
    s = hal.state(uid)
    return dict({k: s[k] for k in ("rate", "volumeDb", "muted")}, physical=s["physical"]["name"], hog=hal.hog_pid(uid))


def _records(sink):
    return restore.read_records(sink.state_dir)


def _writes(hal):
    return [c for c in hal.calls if c[0] in ("rate", "format", "volume", "mute")]


# -- B: sole use before anything is written ----------------------------------------------------------------------

def test_b1_sole_use_not_taken_means_nothing_is_written(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, stuck=["sole_use"])
    found = _as_found(hal, DAC)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert e.value.code == "sole_use" and _writes(hal) == [] and _as_found(hal, DAC) == found
    assert _records(sink) == []


def test_b1_sole_use_lost_between_files_writes_nothing_more(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 44100, 24)) as st:
        hal.plant(DAC, hog_pid=FH.OTHER_PID)
        n = len(_writes(hal))
        with pytest.raises(OpenRefused) as e:
            st.set_rate(96000)
        assert e.value.code == "sole_use" and len(_writes(hal)) == n
        with pytest.raises(OpenRefused):
            st.play(array_feed(np.zeros((100, 2), dtype=np.int64), 24))
        hal.plant(DAC, hog_pid=hal.pid)


def test_b1_a_closed_stream_changes_no_rate(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 44100, 24))
    st.close()
    n = len(_writes(hal))
    with pytest.raises(OpenRefused):
        st.set_rate(96000)
    assert len(_writes(hal)) == n


def test_b2_running_elsewhere_read_again_just_before_taking(tmp_path, monkeypatch):
    hal, sink = _sink(tmp_path)
    reads = iter([True, True, True])
    real = hal.running_elsewhere
    monkeypatch.setattr(hal, "running_elsewhere", lambda uid: next(reads, real(uid)))
    found = _as_found(hal, DAC)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert e.value.code == "in_use" and "alert sounds" in e.value.words
    assert not [c for c in hal.calls if c[0] == "take"] and _as_found(hal, DAC) == found and _records(sink) == []


# -- C: the format the callback writes ---------------------------------------------------------------------------

def test_c1_a_format_that_turns_the_callback_to_integer_is_refused_and_put_back(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, physical="int16", virtual_for={"int24": "int32"})
    found = _as_found(hal, DAC)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 48000, 24))
    assert e.value.code == "format" and _as_found(hal, DAC) == found and _records(sink) == []


def test_c1_a_non_mixable_format_is_never_chosen():
    mix = FH.phys("int24")
    non = PhysFormat("int24", True, 24, 0.0, dict(mix.asbd, mFormatFlags=mix.flags | FLAG_NONMIXABLE))
    assert DV.choose_format((non,), 24) is None
    assert DV.choose_format((non, FH.phys("int16")), 16).name == "int16"


def test_c1_the_callback_format_is_checked_again_before_the_callback_starts(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        hal.plant(DAC, virtual="int32")
        with pytest.raises(OpenRefused) as e:
            st.play(array_feed(np.zeros((100, 2), dtype=np.int64), 24))
        assert e.value.code == "format"


def test_c2_the_format_is_chosen_among_those_offered_at_the_rate(tmp_path):
    hal, sink = _sink(tmp_path, format_rates={"int24": [(44100, 96000)]})
    with sink.open(OpenRequest(DAC, 192000, 24)) as st:
        assert st.readback().physical == "int32"
    with sink.open(OpenRequest(DAC, 96000, 24)) as st:
        assert st.readback().physical == "int24"


def test_c2_a_change_that_lands_late_is_waited_for(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, late_s=0.4)
    with sink.open(OpenRequest(DAC, 96000, 24)) as st:
        assert st.readback().rate == 96000.0


def test_c2_a_change_that_never_lands_in_time_is_refused_and_put_back(tmp_path, monkeypatch):
    monkeypatch.setattr(DV, "SETTLE_S", 0.3)
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, late_s=1.5)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24), )
    assert e.value.code == "rate" and "did not settle" in e.value.words
    time.sleep(2.0)                                    # the late changes land after the refusal ...
    recs = _records(sink)
    if recs:                                           # ... and the record kept puts it back once it reads as set
        restore.hand_over(recs[0][0])
        DV.DeviceSink(hal, sink.state_dir, guard=False)
    assert hal.rate(DAC) == 48000.0


def test_c3_a_buffer_layout_the_callback_was_not_started_for_is_silence_and_a_fault(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, layout=[1, 1])
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        st.play(array_feed(np.full((4000, 2), 1000, dtype=np.int64), 24))
        hal.tick(DAC, 512, calls=3)
        s = st.status()
        assert s.faults == 3 and not hal.output(DAC).any()


def test_c3_a_null_buffer_and_too_many_buffers_are_zeroed():
    from dac import native
    r = native.ring(64, 2)
    try:
        r.layout([2])
        r.write(np.ones((10, 2), dtype=np.float32))
        out = r.callback([2], [64], missing=(0,))
        assert r.counts()["faults"] == 1
        many = r.callback([1] * 18, [16] * 18)
        assert all(not b.any() for b in many) and r.counts()["faults"] == 2
    finally:
        r.close()


def test_c4_silence_after_the_end_is_not_an_underrun_and_ended_means_every_frame_seen():
    from dac import native
    r = native.ring(64, 2)
    try:
        r.write(np.ones((10, 2), dtype=np.float32))
        r.end()
        c = r.counts()
        assert c["ended"] == 1 and c["written"] == 10
        r.pull(20, 2)
        c = r.counts()
        assert (c["delivered"], c["silent"], c["underruns"]) == (10, 0, 0)
    finally:
        r.close()


class _Bad:
    bits, channels, length, carrier = 24, 2, None, "pcm"

    def __init__(self):
        self.n = 0

    def frames(self, start, n):
        self.n += 1
        if self.n > 40:
            raise RuntimeError("the feed broke")
        return np.zeros((n, 2), dtype=np.int64)


def test_c4_a_feed_that_fails_after_the_play_began_shows_in_status(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        st.play(_Bad(), loop=True)
        for _ in range(200):
            hal.tick(DAC, 2048)
            if st.status().error is not None:
                break
            time.sleep(0.005)
        assert isinstance(st.status().error, RuntimeError)


# -- D: taking apart -----------------------------------------------------------------------------------------------

def test_d1_a_callback_that_will_not_stop_keeps_its_buffer(tmp_path):
    from dac.errors import NotStopped
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 48000, 24))
    st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24, loop=True), loop=True)
    hal.plant(DAC, stop_fails=True)
    st._handle["stopFails"] = True
    # (N1) the stop that failed is said, never taken for silence: it raises, its handle is kept, and the status reads it
    with pytest.raises(NotStopped):
        st.stop()
    assert st._kept_rings and "kept, not freed" in st.notes[0]
    st._kept_rings[0]                                  # (still there: never freed under a running callback)
    assert st._unstopped is not None and "did not stop" in st.status().stop_failed
    assert "did not stop" in st.status().to_json()["stopFailed"]
    with pytest.raises(NotStopped):                    # tried again, failing again: still said
        st.stop()
    hal.plant(DAC, stop_fails=False)
    st._unstopped["stopFails"] = False                 # the callback stops now: the next stop confirms it
    st.stop()
    assert st.stop_failed is None and st._unstopped is None and st.status().stop_failed is None
    st.close()


def test_d1_a_held_device_whose_stop_fails_is_still_given_back(tmp_path):
    """(the controller's hold) the stop raises: close is tried all the same, which puts the device's settings back and
    gives up sole use; the callback that did not stop is said in the log."""
    from app.controller import Controller
    from app.store import Store
    hal, sink = _sink(tmp_path)
    found = _as_found(hal, DAC)
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        st = sink.open(OpenRequest(DAC, 48000, 24))
        st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24, loop=True), loop=True)
        hal.plant(DAC, stop_fails=True)
        st._handle["stopFails"] = True
        c._dac_held = {"stream": st}
        with c.lock:
            got = c._dac_let_go("released")
        assert got == {"device": DAC, "name": "Bench DAC", "restored": True} and c._dac_held is None and st.closed
        assert _as_found(hal, DAC) == found and found["hog"] == -1 and not _records(sink)
        said = [e["text"] for e in c.log()]
        assert any("did not stop" in t and "kept, not freed" in t for t in said), said
        assert st._kept_rings[0].ptr is not None                                    # (never freed under the callback)
        # only where close fails too is it as before: said, and the record saved for the next start
        hal.plant(DAC, stop_fails=False)
        st = sink.open(OpenRequest(DAC, 48000, 24))
        st.stop = st.close = lambda: (_ for _ in ()).throw(RuntimeError("it failed there"))
        c._dac_held = {"stream": st}
        with c.lock:
            assert c._dac_let_go("released")["restored"] is False
        assert "Its restore record is saved." in c.log()[-1]["text"] and _records(sink)
        del st.stop, st.close
        st.close()
    finally:
        c.shutdown()


def test_d1_two_stops_at_once_take_it_apart_once(tmp_path):
    hal, sink = _sink(tmp_path, clock="real")
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        for _ in range(5):
            st.play(array_feed(np.zeros((4800, 2), dtype=np.int64), 24, loop=True), loop=True)
            ts = [threading.Thread(target=st.stop) for _ in range(3)] + [threading.Thread(target=st._teardown)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(5)
            assert st._ring is None and st._handle is None


def test_d2_a_listener_that_could_not_be_added_says_overloads_not_counted(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, no_listener=True)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24))
        assert st.status().overloads_counted is False
        st._ring.overload(0x12345678)                  # another property: not an overload
        assert st.status().overloads == 0


# -- E: putting back ------------------------------------------------------------------------------------------------

def test_e1_a_step_that_fails_does_not_stop_the_others_and_is_said_with_what_to_do(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    hal.plant(DAC, raises=["mute"])
    st.close()
    s = hal.state(DAC)
    assert st.restored_ok is False and s["rate"] == 48000.0 and s["volumeDb"]["master"] == -20.0
    assert hal.hog_pid(DAC) == -1                      # sole use given up all the same
    assert any("mute" in w and "Audio MIDI Setup" in w for w in st.left)
    assert len(_records(sink)) == 1                    # kept, for the next start
    hal.plant(DAC, raises=[])
    restore.hand_over(_records(sink)[0][0])
    again = DV.DeviceSink(hal, sink.state_dir, guard=False)
    assert again.restored and hal.state(DAC)["muted"]["master"] is True


def test_e1_sole_use_that_will_not_go_is_said(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    hal.plant(DAC, raises=["give"])
    st.close()
    assert st.restored_ok is False and any(w.startswith("Sole use") for w in st.left)
    assert hal.state(DAC)["rate"] == 48000.0
    hal.plant(DAC, raises=[], hog_pid=-1)


def test_e2_a_setting_changed_by_someone_since_is_left_as_it_is(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    hal.change(DAC, rate=88200.0)                      # the person chose another rate meanwhile
    st.close()
    assert st.restored_ok and hal.state(DAC)["rate"] == 88200.0
    assert any("rate was changed" in w for w in st.left_alone) and _records(sink) == []
    assert hal.state(DAC)["volumeDb"]["master"] == -20.0


def test_e2_never_put_back_while_another_program_plays_through_it(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    restore.hand_over(st.record_path)                  # as if this session died
    hal.plant(DAC, hog_pid=-1, running_elsewhere=True)
    again = DV.DeviceSink(hal, sink.state_dir, guard=False)
    assert not again.restored and hal.state(DAC)["rate"] == 96000.0 and len(_records(sink)) == 1
    assert any("playing through" in w for w in again.kept[0][1])
    hal.plant(DAC, running_elsewhere=False)
    third = DV.DeviceSink(hal, sink.state_dir, guard=False)
    assert third.restored and hal.state(DAC)["rate"] == 48000.0


def test_e3_a_control_that_can_be_read_and_not_set_is_not_written_and_is_judged(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, readonly=["master"])
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert e.value.code == "volume"
    assert not [c for c in hal.calls if c[0] == "volume" and c[2][0] == "master"]
    assert hal.state(DAC)["volumeDb"]["1"] == -3.0 and hal.state(DAC)["rate"] == 48000.0


def test_e3_a_value_that_can_not_be_read_is_a_refusal_before_any_record(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, volume_db={"master": None, "1": -3.0, "2": -3.0})
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert "could not be read" in e.value.words and _records(sink) == [] and hal.calls == []


def test_e3_master_first_both_ways_and_unity_out_of_range_is_the_volume_refusal(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    ok, left, alone = DV.put_back(hal, DAC, st.record.settings)          # (through this very fake, to see its calls)
    assert ok and not left and not alone
    vols = [c[2][0] for c in hal.calls if c[0] == "volume"]
    assert vols == ["master", "1", "2", "master", "1", "2"]
    st.close()
    hal.calls.clear()
    hal.plant(DAC, volume_range={"master": [-60.0, -6.0]})
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert e.value.code == "volume" and hal.state(DAC)["volumeDb"]["master"] == -20.0


def test_e4_a_second_open_of_a_device_held_here_is_refused_before_its_snapshot(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 96000, 24)):
        with pytest.raises(OpenRefused) as e:
            DV.DeviceSink(hal, sink.state_dir, guard=False).open(OpenRequest(DAC, 96000, 24))
        assert e.value.code == "busy" and len(_records(sink)) == 1
    assert hal.state(DAC)["rate"] == 48000.0


def test_e4_a_record_of_another_layer_is_not_applied_through_this_one(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    restore.hand_over(st.record_path)
    other = FH.FakeHal(tmp_path / "elsewhere" / DV.FAKE_STATE_FILE, devices=[FH.device_state(DAC, "Twin")])
    DV.DeviceSink(other, sink.state_dir, guard=False)
    assert len(_records(sink)) == 1 and hal.state(DAC)["rate"] == 96000.0


# -- A4 and F1 at the sink -------------------------------------------------------------------------------------------

def test_a4_this_computer_s_loudspeakers_are_refused_its_headphone_output_is_not(tmp_path):
    hal, sink = _sink(tmp_path)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(SPK, 48000, 24))
    assert e.value.code == "speakers" and hal.calls == []
    d = {x["id"]: x for x in DV.describe(hal)}
    assert d[SPK]["speakers"] and not d[HP]["speakers"] and d[HP]["drives"]
    with sink.open(OpenRequest(HP, 48000, 24)) as st:
        hal.plant(HP, source="speakers")               # the headphones pulled: the output moves to the speakers
        assert any("moved from headphones to speakers" in c for c in st.status().changes)


def test_f1_the_default_output_moving_while_held_is_said_and_not_set_back(tmp_path):
    hal, sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DAC, 48000, 24))
    hal.plant(SPK, default=False)
    hal.plant(DAC, default=True)
    st.close()
    assert st.moved and "default output moved from Speakers to Bench DAC" in st.moved[0]
    assert hal.default_outputs()["default"] == DAC
