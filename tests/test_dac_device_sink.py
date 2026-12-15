"""The device sink on the fake audio layer: the computer's audio output, with sole use, as the program plays to a DAC
itself. Every test runs on dac.sink.fakehal; nothing here loads the real layer (dac.sink.coreaudio) or reaches the
computer's audio devices, and a test holds that importing the app's DAC code leaves the real layer unloaded.

What is held: the order of the changes (written down first, then sole use, rate, format, volume), each refusal before
anything changes, the read-back judged by the conditions, everything put back however the stream ends (closed, a
refusal, the device unplugged, the process killed: the guard; the next start), the counts of the native callback
(frames delivered, silence, underruns, overloads), and the samples handed over as 32-bit floats exactly."""
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native
from dac.errors import OpenRefused
from dac.sink import base, restore
from dac.sink import device as DV
from dac.sink import fakehal as FH
from dac.sink.base import OpenRequest, array_feed
from dac.sink.hal import layer, rates_in

ROOT = Path(__file__).resolve().parents[1]
DAC, SPK = "usb-dac-1", "builtin-spk"


def _devices():
    return [FH.device_state(DAC, "Bench DAC", transport="usb", volume={"master": -20.0, "1": -3.0, "2": -3.0},
                            mute={"master": True}),
            FH.device_state(SPK, "Speakers", transport="built-in", rates=(44100, 48000), formats=("float32",),
                            physical="float32", default=True, volume={"master": -10.0}, mute={"master": False})]


def _sink(tmp_path, clock="manual", guard=False):
    state = tmp_path / "dac" / "devices"
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, devices=_devices(), clock=clock)
    return hal, DV.DeviceSink(hal, state, guard=guard)


def _found(hal, uid):
    # sole use as the system reports it: a holder that died holds nothing
    s = hal.state(uid)
    return dict({k: s[k] for k in ("rate", "physical", "volumeDb", "muted")}, hog=hal.hog_pid(uid))


def _records(sink):
    return restore.read_records(sink.state_dir)


@pytest.fixture(autouse=True)
def _native():
    need_native("the audio ring")


# ---------------------------------------------------------------------------------------------------------------------
# The real layer stays unloaded

def test_the_real_layer_is_not_loaded_unless_asked_for_by_name():
    code = textwrap.dedent("""
        import sys
        import app.controller, app.dacsource, app.dacplayer, dac.sink.device, dac.sink.fakehal, dac.sink.hal
        print("dac.sink.coreaudio" in sys.modules)
    """)
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert out.stdout.strip() == "False", out.stderr


def test_the_layer_is_asked_for_by_name(tmp_path):
    with pytest.raises(ValueError):
        layer("speakers")
    f = layer("fake", state_file=tmp_path / "x.json", devices=_devices())
    assert {d.uid for d in f.list()} == {DAC, SPK}


def test_whole_rates_of_ranges():
    assert rates_in([(44100, 44100), (48000, 48000)]) == (44100, 48000)
    assert rates_in([(8000, 96000)]) == (44100, 48000, 88200, 96000)


# ---------------------------------------------------------------------------------------------------------------------
# Samples as floats

@pytest.mark.parametrize("bits", list(range(1, 25)))
def test_every_code_of_every_width_goes_to_a_float_and_back_exactly(bits):
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    codes = np.arange(lo, hi + 1, dtype=np.int64)
    x = DV.to_float(codes, bits)
    assert x.dtype == np.float32
    assert np.array_equal(DV.from_float(x, bits), codes)
    assert float(x.min()) == -1.0 and float(x.max()) == hi / float(1 << (bits - 1))


def test_a_16_bit_code_is_the_same_float_as_its_24_bit_stream_word():
    codes = np.arange(-32768, 32768, dtype=np.int64)
    assert np.array_equal(DV.to_float(codes, 16), DV.to_float(codes * 256, 24))


def test_words_wider_than_24_bits_are_not_handed_over_as_floats():
    with pytest.raises(ValueError):
        DV.to_float(np.zeros(4, dtype=np.int64), 32)


# ---------------------------------------------------------------------------------------------------------------------
# The native ring, as the callback drains it

def test_the_ring_counts_delivered_silent_underruns_and_overloads():
    from dac import native
    r = native.ring(64, 2)
    try:
        x = np.ones((40, 2), dtype=np.float32) * 0.5
        assert r.write(x) == 40
        assert np.array_equal(r.pull(32, 2), x[:32])
        r.pull(16, 2)                                      # 8 from the ring, 8 of silence: one underrun
        c = r.counts()
        assert (c["delivered"], c["silent"], c["underruns"]) == (40, 8, 1)
        r.end()
        r.pull(16, 2)                                      # silence after the end is no underrun
        r.overload()
        c = r.counts()
        assert (c["silent"], c["underruns"], c["overloads"], c["ended"]) == (8, 1, 1, 1)
    finally:
        r.close()


def test_a_device_with_more_channels_gets_the_ring_s_in_order_and_silence_after():
    from dac import native
    r = native.ring(8, 2)
    try:
        r.write(np.array([[0.25, -0.5]] * 4, dtype=np.float32))
        out = r.pull(4, 4)
        assert out.tolist() == [[0.25, -0.5, 0.0, 0.0]] * 4
    finally:
        r.close()


# ---------------------------------------------------------------------------------------------------------------------
# Listing

def test_devices_are_listed_with_what_the_window_needs(tmp_path):
    hal, sink = _sink(tmp_path)
    devs = {d.id: d for d in sink.list_devices()}
    assert devs[DAC].transport == "usb" and devs[DAC].formats == ("int16", "int24", "int32") and devs[DAC].volume
    desc = {d["id"]: d for d in sink.describe()}
    assert desc[SPK]["default"] and not desc[DAC]["default"]
    hal.plant(DAC, running_elsewhere=True)
    hal.plant(SPK, hog_pid=FH.OTHER_PID)
    desc = {d["id"]: d for d in sink.describe()}
    assert desc[DAC]["inUse"] and desc[SPK]["heldElsewhere"]


# ---------------------------------------------------------------------------------------------------------------------
# Opening: the order, the read-back, the refusals

def test_opening_writes_down_first_then_sole_use_rate_format_and_unity(tmp_path):
    hal, sink = _sink(tmp_path)
    found = _found(hal, DAC)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    try:
        rec = _records(sink)
        got = rec[0][1].settings
        assert len(rec) == 1 and got["found"]["rate"] == 48000.0 and got["set"]["rate"] == 96000.0
        assert got["found"]["volumeDb"] == found["volumeDb"] and got["soleUse"] == -1
        assert got["set"]["volumeDb"] == {"master": 0.0, "1": 0.0, "2": 0.0} and got["set"]["muted"] == {"master": False}
        kinds = [c[0] for c in hal.calls]
        assert kinds[:3] == ["take", "rate", "volume"] or kinds[:2] == ["take", "rate"]
        rb = st.readback()
        assert (rb.rate, rb.physical, rb.integer, rb.width, rb.sole_use) == (96000.0, "int24", True, 24, True)
        assert rb.volume_db == {"master": 0.0, "1": 0.0, "2": 0.0} and rb.muted == {"master": False}
        assert base.conditions(st.device, st.req, rb) == []
    finally:
        st.close()
    assert st.restored_ok and _found(hal, DAC) == found and _records(sink) == []


def test_a_16_bit_signal_still_gets_the_24_bit_format(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, physical="int16")
    with sink.open(OpenRequest(DAC, 44100, 16)) as st:
        assert st.readback().physical == "int24"
    assert hal.state(DAC)["physical"]["name"] == "int16"


@pytest.mark.parametrize("plant,code", [
    ({"hog_pid": FH.OTHER_PID}, "sole_use"),
    ({"running_elsewhere": True}, "in_use"),
])
def test_another_program_s_hold_or_use_is_refused_before_anything_changes(tmp_path, plant, code):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, **plant)
    found = _found(hal, DAC)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert e.value.code == code
    assert hal.calls == [] and _found(hal, DAC) == found and _records(sink) == []


def test_a_rate_not_offered_is_refused_with_the_rates_it_offers(tmp_path):
    hal, sink = _sink(tmp_path)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 32000, 24))
    assert e.value.code == "not_offered"
    assert "44100 Hz, 48000 Hz, 88200 Hz, 96000 Hz, 176400 Hz and 192000 Hz" in e.value.words
    assert hal.calls == []


def test_a_device_with_no_integer_format_is_refused_before_anything_changes(tmp_path):
    hal, sink = _sink(tmp_path)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(SPK, 48000, 24))
    assert e.value.code == "format" and "float32" in e.value.words and hal.calls == []


def test_a_virtual_format_other_than_float_is_refused(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, virtual="int32")
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 48000, 24))
    assert e.value.code == "format" and "32-bit float" in e.value.words


def test_a_device_gone_is_refused(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.unplug(DAC)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 48000, 24))
    assert e.value.code == "gone"


@pytest.mark.parametrize("plant,code", [
    ({"rate_reads": {96000: 95999.5}}, "rate"),
    ({"stuck": ["rate"]}, "rate"),
    ({"physical": "int32", "format_reads": {"int24": "int16"}}, "format"),
    ({"stuck": ["volume"]}, "volume"),
    ({"stuck": ["sole_use"]}, "sole_use"),
])
def test_a_setting_that_does_not_read_back_is_refused_by_name_and_the_device_put_back(tmp_path, plant, code):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, **plant)
    found = _found(hal, DAC)
    with pytest.raises(OpenRefused) as e:
        sink.open(OpenRequest(DAC, 96000, 24))
    assert e.value.code == code
    assert _found(hal, DAC) == found and _records(sink) == []


def test_a_rate_the_device_refuses_to_set_is_refused_and_put_back(tmp_path):
    hal, sink = _sink(tmp_path)
    hal.plant(DAC, refuse_rates=[96000])
    found = _found(hal, DAC)
    with pytest.raises(OpenRefused):
        sink.open(OpenRequest(DAC, 96000, 24))
    assert _found(hal, DAC) == found and _records(sink) == []


# ---------------------------------------------------------------------------------------------------------------------
# Playing: the native callback's counts and the samples it is handed

def test_a_play_hands_the_codes_over_exactly_and_counts_frames(tmp_path):
    hal, sink = _sink(tmp_path)
    rng = np.random.default_rng(1)
    codes = rng.integers(-(1 << 23), 1 << 23, size=(20000, 2)).astype(np.int64)
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        st.play(array_feed(codes, 24))
        for _ in range(60):
            hal.tick(DAC, 512)
            time.sleep(0.002)
        s = st.status()
        out = hal.output(DAC)
    assert s.frames_played == 20000 and s.underruns == 0 and s.overloads == 0 and not s.playing
    assert np.array_equal(DV.from_float(out[:20000], 24), codes)
    assert not out[20000:].any()                            # after the end: digital silence


def test_a_stalled_callback_feed_counts_underruns_and_an_overload_is_counted(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 48000, 16)) as st:
        st.play(array_feed(np.zeros((48000 * 3, 2), dtype=np.int64), 16))
        cap = st._ring.capacity
        hal.tick(DAC, cap + 100)                            # more than the ring holds at once: short
        hal.overload(DAC, 2)
        s = st.status()
        assert s.underruns >= 1 and s.overloads == 2


def test_a_real_time_play_of_silence_delivers_rate_times_time(tmp_path):
    hal, sink = _sink(tmp_path, clock="real")
    with sink.open(OpenRequest(DAC, 48000, 24)) as st:
        st.play(array_feed(np.zeros((4800, 2), dtype=np.int64), 24, loop=True), loop=True)
        t0 = time.monotonic()
        time.sleep(0.6)
        s = st.status()
        took = time.monotonic() - t0
        assert s.playing and s.underruns == 0
        assert abs(s.frames_played - 48000 * took) < 48000 * 0.15


# ---------------------------------------------------------------------------------------------------------------------
# Changes under a run, and every way a run ends

def test_a_rate_changed_by_someone_else_is_said(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 96000, 24)) as st:
        hal.change(DAC, rate=48000.0)
        assert any("rate changed from 96000 Hz to 48000 Hz" in c for c in st.status().changes)
        from app import dacsource as DS
        refused = DS.live_refusal(st)
        assert refused is not None and refused.code == DS.CODE_PATH


def test_sole_use_lost_is_said(tmp_path):
    hal, sink = _sink(tmp_path)
    with sink.open(OpenRequest(DAC, 96000, 24)) as st:
        hal.plant(DAC, hog_pid=FH.OTHER_PID)
        assert DV.LOST_WORDS in st.status().changes


def test_a_device_unplugged_while_playing_stops_the_callback_and_keeps_its_record(tmp_path):
    hal, sink = _sink(tmp_path, clock="real")
    st = sink.open(OpenRequest(DAC, 96000, 24))
    st.play(array_feed(np.zeros((9600, 2), dtype=np.int64), 24, loop=True), loop=True)
    hal.unplug(DAC)
    time.sleep(DV.WATCH_S * 3)
    assert st.status().changes == [DV.GONE_WORDS] and st._handle is None
    st.close()
    assert st.restored_ok is False and len(_records(sink)) == 1       # kept until the device is seen again
    restore.hand_over(_records(sink)[0][0])
    hal.plug(DAC)
    again = DV.DeviceSink(hal, sink.state_dir, guard=False)            # the check at the next start
    assert [r.device_id for r in again.restored] == [DAC] and _records(sink) == []
    s = hal.state(DAC)
    assert s["rate"] == 48000.0 and s["hog"] == -1 and s["volumeDb"]["master"] == -20.0


def test_a_record_left_behind_is_applied_at_the_next_start(tmp_path):
    hal, sink = _sink(tmp_path)
    found = _found(hal, DAC)
    st = sink.open(OpenRequest(DAC, 96000, 24))
    restore.hand_over(st.record_path)                                  # as if this session had died
    hal.plant(DAC, hog_pid=-1)
    again = DV.DeviceSink(hal, sink.state_dir, guard=False)
    assert [r.device_id for r in again.restored] == [DAC]
    assert _found(hal, DAC) == found


CHILD = textwrap.dedent("""
    import sys, time
    from dac.sink import device as DV, fakehal as FH
    from dac.sink.base import OpenRequest
    hal = FH.FakeHal(sys.argv[1], clock="manual")
    sink = DV.DeviceSink(hal, sys.argv[2], guard=True)
    st = sink.open(OpenRequest(sys.argv[3], 96000, 24))
    print("ready", st.guard.pid, flush=True)
    time.sleep(60)
""")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_after_the_holding_process_is_killed_the_guard_puts_the_device_back(tmp_path):
    hal, sink = _sink(tmp_path)
    found = _found(hal, DAC)
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(hal.state_file), str(sink.state_dir), DAC],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    gpid = 0
    try:
        line = child.stdout.readline().decode().split()
        assert line and line[0] == "ready", line
        gpid = int(line[1])
        s = hal.state(DAC)
        assert s["rate"] == 96000.0 and s["hog"] == child.pid and s["volumeDb"]["master"] == 0.0
        child.send_signal(signal.SIGKILL)
        child.wait(10)
        t0 = time.monotonic()
        while _alive(gpid) and time.monotonic() - t0 < 15:
            time.sleep(0.02)
        assert not _alive(gpid), "the guard did not finish"
        gpid = 0
        assert _found(hal, DAC) == found and _records(sink) == []
    finally:
        if gpid:
            child.send_signal(signal.SIGSTOP)
            if child.poll() is None:
                try:
                    os.kill(gpid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if child.poll() is None:
            child.kill()
        child.wait(10)
        child.stdout.close()


def test_a_clean_close_with_a_guard_dismisses_it(tmp_path):
    hal, sink = _sink(tmp_path, guard=True)
    found = _found(hal, DAC)
    st = sink.open(OpenRequest(DAC, 88200, 24))
    try:
        assert st.guard.alive()
    finally:
        st.close()
    assert st.guard.proc.returncode == 0 and _found(hal, DAC) == found


def test_another_rate_is_set_under_the_sole_use_held(tmp_path):
    hal, sink = _sink(tmp_path)
    found = _found(hal, DAC)
    with sink.open(OpenRequest(DAC, 44100, 16)) as st:
        takes = sum(1 for c in hal.calls if c[0] == "take")
        rb = st.set_rate(96000, 24)
        assert rb.rate == 96000.0 and rb.sole_use
        assert sum(1 for c in hal.calls if c[0] == "take") == takes        # never given up in between
        with pytest.raises(OpenRefused) as e:
            st.set_rate(32000)
        assert e.value.code == "not_offered"
    assert _found(hal, DAC) == found
