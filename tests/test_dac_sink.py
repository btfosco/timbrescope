"""The sink interface [design 4.1], the conditions of [design 6.1] and the restore records with their guard
([design T17], the half that needs no device). The device here is a JSON file: nothing touches the computer's audio
devices.

The interface, its conditions, the records and the guard are the program's own [design 4.1, 6.1]; the expected values
are the conditions' own wording. DoP's carrier, the DSD rate over 16 in a 24-bit word, is
[DoP 1.1 §2, §3; design 4.4]."""
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
import tracemalloc
from pathlib import Path

import numpy as np
import pytest

from dac import model
from dac.errors import NotBuilt, OpenRefused
from dac.sink import base, restore
from dac.sink.base import Device, OpenRequest, Readback

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------------------------------------------------
# conditions() [design 6.1]

def _device(**kw):
    d = dict(id="dev-1", name="Test DAC", transport="usb", channels=2, rates=(44100, 48000, 96000, 176400, 192000),
             formats=("int24", "int32"), volume=True, mute=True, dop=True)
    d.update(kw)
    return Device(**d)


def _readback(**kw):
    d = dict(rate=48000, physical="int24", integer=True, width=24,
             volume_db={"master": 0.0, "L": 0.0, "R": 0.0}, unity_db={"master": 0.0, "L": 0.0, "R": 0.0},
             muted={"master": False, "L": False, "R": False}, sole_use=True, transport="usb")
    d.update(kw)
    return Readback(**d)


def _req(**kw):
    d = dict(device_id="dev-1", rate=48000, bits=24)
    d.update(kw)
    return OpenRequest(**d)


def _codes(failed):
    return [c for c, _ in failed]


def test_a_good_device_passes_every_condition():
    assert base.conditions(_device(), _req(), _readback()) == []
    base.refuse_unless(_device(), _req(), _readback())          # does not raise
    # A 16-bit signal into a 24-bit integer format is fine (wider is fine), and so is a device with no volume at all.
    assert base.conditions(_device(volume=False, mute=False), _req(bits=16),
                           _readback(volume_db={}, unity_db={}, muted={})) == []
    # A device whose volume and mute are on the master alone reads back the master alone: fine.
    assert base.conditions(_device(), _req(), _readback(volume_db={"master": 0.0, "L": None, "R": None},
                                                        unity_db={"master": 0.0}, muted={"master": False})) == []


def test_a_device_exposing_volume_or_mute_must_read_them_back():
    # Nothing read back for a control the device exposes is refused, not passed.
    for kw in (dict(volume_db={}, unity_db={}), dict(volume_db={"master": None, "L": None, "R": None})):
        failed = base.conditions(_device(), _req(), _readback(**kw))
        assert _codes(failed) == ["volume"], kw
        assert "no volume setting could be read back" in failed[0][1]
    failed = base.conditions(_device(), _req(), _readback(muted={}))
    assert _codes(failed) == ["volume"] and "no mute setting could be read back" in failed[0][1]
    failed = base.conditions(_device(), _req(), _readback(muted={"master": None}))
    assert _codes(failed) == ["volume"]
    # One channel read back without the other: the missing one is named.
    failed = base.conditions(_device(), _req(), _readback(volume_db={"R": 0.0}, unity_db={}))
    assert _codes(failed) == ["volume"] and "volume of the left channel could not be read back" in failed[0][1]
    failed = base.conditions(_device(), _req(), _readback(muted={"master": False, "1": False}))
    assert _codes(failed) == ["volume"] and "mute of the right channel could not be read back" in failed[0][1]
    # Channels by number count as well as by side.
    assert base.conditions(_device(), _req(), _readback(volume_db={"1": 0.0, "2": 0.0}, unity_db={"1": 0.0, "2": 0.0},
                                                        muted={"1": False, "2": False})) == []
    # The device saying it has no such control: nothing is asked of the read-back.
    assert base.conditions(_device(volume=False), _req(), _readback(volume_db={})) == []
    assert base.conditions(_device(mute=False), _req(), _readback(muted={})) == []


def test_a_volume_or_unity_that_is_not_a_number_is_not_unity():
    nan = float("nan")
    failed = base.conditions(_device(), _req(), _readback(volume_db={"master": 0.0, "L": nan, "R": 0.0}))
    assert _codes(failed) == ["volume"] and "left channel could not be read as a number" in failed[0][1]
    failed = base.conditions(_device(), _req(), _readback(volume_db={"L": -40.0, "R": 0.0}, unity_db={"L": nan}))
    assert _codes(failed) == ["volume"] and "calls 0 dB could not be read as a number" in failed[0][1]
    for bad in (float("inf"), float("-inf"), "loud"):
        assert _codes(base.conditions(_device(), _req(), _readback(volume_db={"master": bad}))) == ["volume"], bad


def test_rate_mismatch_is_refused_by_name():
    failed = base.conditions(_device(), _req(rate=48000), _readback(rate=44100))
    assert _codes(failed) == ["rate"]
    assert "44100 Hz" in failed[0][1] and "48000 Hz" in failed[0][1]


def test_dop_needs_the_carrier_rate():
    dsd64 = 2822400
    # DSD64 by DoP rides a 176.4 kHz carrier [DoP 1.1 §2]: the device at 176.4 kHz passes, given the DSD rate or the
    # carrier rate.
    good = _readback(rate=176400)
    assert base.conditions(_device(), _req(rate=dsd64, bits=1, carrier="dop"), good) == []
    assert base.conditions(_device(), _req(rate=176400, bits=1, carrier="dop"), good) == []
    # At 352.8 kHz (the DSD128 carrier) or at the DSD64 signal's PCM family rate it is refused.
    for wrong in (352800, 192000, 44100):
        failed = base.conditions(_device(), _req(rate=dsd64, bits=1, carrier="dop"), _readback(rate=wrong))
        assert _codes(failed) == ["rate"], wrong
        assert "176400 Hz" in failed[0][1] and "DoP carrier" in failed[0][1]
    assert _req(rate=dsd64, bits=1, carrier="dop").device_rate == 176400
    assert _req(rate=5644800, bits=1, carrier="dop").device_rate == 352800
    # A DoP request names a DSD rate or its carrier rate [design 4.4], never an ordinary PCM rate.
    for dsd in (2822400, 3072000, 5644800, 6144000, 11289600, 12288000):
        assert _req(rate=dsd, bits=1, carrier="dop").device_rate == dsd // 16
        assert _req(rate=dsd // 16, bits=1, carrier="dop").device_rate == dsd // 16
    for wrong in (44100, 48000, 11025, 96000, 2822401):
        with pytest.raises(ValueError):
            _req(rate=wrong, bits=1, carrier="dop")


def test_format_float32_refused_by_its_kind_not_its_bit_count():
    failed = base.conditions(_device(), _req(), _readback(physical="float32", integer=False, width=32))
    assert _codes(failed) == ["format"] and "float32" in failed[0][1] and "not an integer" in failed[0][1]
    # A float format whose flags were somehow read as integer is still refused by its name.
    failed = base.conditions(_device(), _req(), _readback(physical="float32", integer=True, width=32))
    assert _codes(failed) == ["format"]
    # And an integer-named format whose flags say it is not integer is refused by its flags.
    assert _codes(base.conditions(_device(), _req(), _readback(physical="int32", integer=False, width=32))) == ["format"]


def test_format_int16_for_a_24_bit_signal_is_refused():
    failed = base.conditions(_device(), _req(bits=24), _readback(physical="int16", width=16))
    assert _codes(failed) == ["format"] and "16-bit" in failed[0][1] and "24 bits" in failed[0][1]
    # DoP needs 24 bits whatever the signal's word length says (1 for DSD).
    failed = base.conditions(_device(), _req(rate=2822400, bits=1, carrier="dop"),
                             _readback(rate=176400, physical="int16", width=16))
    assert _codes(failed) == ["format"] and "DoP" in failed[0][1]
    # 32-bit integer carries 24-bit codes: fine.
    assert base.conditions(_device(), _req(), _readback(physical="int32", width=32)) == []


def test_volume_down_on_the_right_channel_is_refused():
    failed = base.conditions(_device(), _req(), _readback(volume_db={"master": 0.0, "L": 0.0, "R": -3.0}))
    assert _codes(failed) == ["volume"]
    assert "right channel" in failed[0][1] and "−3 dB" in failed[0][1]


def test_muted_master_is_refused():
    failed = base.conditions(_device(), _req(), _readback(muted={"master": True, "L": False, "R": False}))
    assert _codes(failed) == ["volume"] and "master is muted" in failed[0][1]


def test_a_mute_on_one_channel_is_refused():
    failed = base.conditions(_device(), _req(), _readback(muted={"master": False, "L": False, "R": True}))
    assert _codes(failed) == ["volume"] and "right channel is muted" in failed[0][1]
    failed = base.conditions(_device(), _req(), _readback(muted={"master": False, "L": True, "R": False}))
    assert _codes(failed) == ["volume"] and "left channel is muted" in failed[0][1]


def test_the_rate_read_back_is_compared_exactly_and_printed_as_read():
    failed = base.conditions(_device(), _req(rate=48000), _readback(rate=48000.7))
    assert _codes(failed) == ["rate"] and "48000.7 Hz" in failed[0][1]
    assert base.conditions(_device(), _req(rate=48000), _readback(rate=48000.0)) == []
    assert _codes(base.conditions(_device(), _req(), _readback(rate=float("nan")))) == ["rate"]
    rb = _readback(rate=48000.7)
    assert Readback.from_json(rb.to_json()).rate == 48000.7


def test_a_width_that_disagrees_with_the_formats_name_is_refused():
    failed = base.conditions(_device(), _req(bits=24), _readback(physical="int16", width=24))
    assert _codes(failed) == ["format"] and "disagrees" in failed[0][1]
    failed = base.conditions(_device(), _req(bits=16), _readback(physical="int32", width=16))
    assert _codes(failed) == ["format"]
    # A name with no bit count leaves the width read back to judge.
    assert base.conditions(_device(), _req(), _readback(physical="int", width=24)) == []


def test_unity_is_not_always_the_maximum():
    # A control reaching +6 dB whose 0 dB is unity: set to its maximum, it is NOT at unity.
    rb = _readback(volume_db={"master": 6.0}, unity_db={"master": 0.0})
    failed = base.conditions(_device(), _req(), rb)
    assert _codes(failed) == ["volume"] and "+6 dB" in failed[0][1]
    # A control whose scale puts unity at -10 on its read-out: -10 passes, its maximum 0 does not.
    assert base.conditions(_device(), _req(), _readback(volume_db={"L": -10.0, "R": -10.0},
                                                        unity_db={"L": -10.0, "R": -10.0})) == []
    failed = base.conditions(_device(), _req(), _readback(volume_db={"L": 0.0}, unity_db={"L": -10.0}))
    assert _codes(failed) == ["volume"] and "unity is" in failed[0][1]
    # Within the rounding of a single-precision read-out counts as unity; a hundredth of a decibel does not.
    assert base.conditions(_device(), _req(), _readback(volume_db={"L": 0.0004, "R": 0.0},
                                                        unity_db={"L": 0.0, "R": 0.0})) == []
    assert _codes(base.conditions(_device(), _req(), _readback(volume_db={"L": -0.01}))) == ["volume"]


def test_sole_use_not_held_is_refused():
    failed = base.conditions(_device(), _req(), _readback(sole_use=False))
    assert _codes(failed) == ["sole_use"] and "Sole use" in failed[0][1]
    assert _codes(base.conditions(_device(), _req(sole_use=False), _readback(sole_use=False))) == ["sole_use"]


def test_transports_outside_the_allow_list_are_refused():
    for t in ("bluetooth", "airplay", "aggregate", "virtual"):
        failed = base.conditions(_device(transport=t), _req(), _readback(transport=t))
        assert _codes(failed) == ["transport"], t
    words = dict(base.conditions(_device(transport="bluetooth"), _req(), _readback(transport="bluetooth")))
    assert "Bluetooth" in words["transport"]
    # Listed as USB but read back as virtual (a driver in between) is refused too, and so is no transport at all.
    assert _codes(base.conditions(_device(), _req(), _readback(transport="virtual"))) == ["transport"]
    assert _codes(base.conditions(_device(), _req(), _readback(transport=""))) == ["transport"]
    for t in base.TRANSPORTS_ALLOWED:
        assert base.conditions(_device(transport=t), _req(), _readback(transport=t.upper())) == [], t


def test_every_failure_is_listed_in_order_and_the_refusal_names_the_first():
    rb = _readback(rate=44100, physical="float32", integer=False, width=32, volume_db={"R": -3.0},
                   sole_use=False, transport="airplay")
    failed = base.conditions(_device(transport="airplay"), _req(), rb)
    assert _codes(failed) == list(base.CONDITIONS)
    with pytest.raises(OpenRefused) as e:
        base.refuse_unless(_device(transport="airplay"), _req(), rb)
    assert e.value.code == "rate" and "4 more conditions" in e.value.words
    assert [f["code"] for f in e.value.details["failed"]] == list(base.CONDITIONS)
    assert all(isinstance(f["words"], str) and f["words"] for f in e.value.details["failed"])
    assert "transport:" in e.value.details["failedWords"]
    assert e.value.to_json()["code"] == "rate" and "transport:" in e.value.to_json()["details"]["failedWords"]


def test_requests_and_values_check_what_they_are_given():
    with pytest.raises(NotBuilt):
        OpenRequest(device_id="d", rate=2822400, bits=1, carrier="dsd-native")
    with pytest.raises(ValueError):
        OpenRequest(device_id="d", rate=48000, bits=24, carrier="pcm-float")
    with pytest.raises(ValueError):
        OpenRequest(device_id="d", rate=0, bits=24)
    d = _device()
    assert Device.from_json(d.to_json()) == d and d.offers(48000, "int24") and not d.offers(48000, "float32")
    rb = _readback()
    assert Readback.from_json(rb.to_json()) == rb
    assert base.StreamStatus(frames_played=3).to_json()["framesPlayed"] == 3
    assert _device(transport="Bluetooth").transport_allowed is False


# ---------------------------------------------------------------------------------------------------------------------
# Feeds, to_stream and the feeder

def test_to_stream_shifts_16_bit_codes_by_8_into_a_24_bit_stream():
    codes = np.array([[0, 1], [-1, 32767], [-32768, 12345]], dtype=np.int32)
    s = base.to_stream(codes, 16, 24)
    assert s.dtype == np.int32
    assert s.tolist() == [[0, 256], [-256, 32767 * 256], [-32768 * 256, 12345 * 256]]
    assert int(s.min()) == -(1 << 23) and int(s.max()) == (1 << 23) - 256
    assert np.array_equal(base.to_stream(codes, 16, 16), codes)
    with pytest.raises(ValueError):
        base.to_stream(codes, 24, 16)                       # narrower stream
    with pytest.raises(ValueError):
        base.to_stream(np.array([[40000, 0]]), 16, 24)      # code outside 16 bits
    with pytest.raises(ValueError):
        base.to_stream(codes.astype(np.float32), 16, 24)    # no float audio


def test_array_feed_once_and_looped():
    codes = np.arange(20, dtype=np.int32).reshape(10, 2)
    once = base.array_feed(codes, 16)
    assert isinstance(once, base.Feed) and once.length == 10 and once.channels == 2 and once.bits == 16
    assert np.array_equal(once.frames(8, 2), codes[8:10])
    with pytest.raises(ValueError):
        once.frames(8, 3)
    loop = base.array_feed(codes, 16, loop=True)
    assert loop.length is None
    assert np.array_equal(loop.frames(8, 5), np.concatenate([codes[8:], codes[:3]]))


def _pcm_signal(period=8, bits=16):
    spec = model.SignalSpec(kind="sine", rate=48000, bits=bits, dither="off")
    codes = (np.arange(period * 2, dtype=np.int32).reshape(period, 2) - period)
    return model.PcmSignal(spec=spec, period=period, ideal=codes.astype(float), codes=codes, lines=(),
                           figures=model.LevelFigures(0.1, 0.1, 0.1, -20.0), looped=True)


def test_signal_feed_plays_a_pcm_signal_endlessly_and_carries_it():
    sig = _pcm_signal()
    f = base.signal_feed(sig)
    assert f.signal is sig and f.bits == 16 and f.channels == 2 and f.length is None
    assert np.array_equal(f.frames(6, 4), sig.frames(6, 4))
    with pytest.raises(ValueError):
        base.signal_feed(np.zeros((4, 2), dtype=np.int32))


def test_signal_feed_of_a_dsd_stream_goes_through_dop_feed(monkeypatch):
    stream = model.DsdStream(spec=model.SignalSpec(kind="zero", rate=2822400, bits=1, fmt="dsd", profile="quiet"),
                             profile="quiet", rate=2822400, bits=np.zeros((32, 2), dtype=np.uint8), lead=0, tail=0,
                             period=0, lines=(), counts={}, figures={})
    import types
    fake = types.ModuleType("dac.dsd.render")
    marker = object()
    fake.dop_feed = lambda s: (marker, s)
    monkeypatch.setitem(sys.modules, "dac.dsd.render", fake)
    assert base.signal_feed(stream) == (marker, stream)


def test_feeder_delivers_every_frame_in_order_and_ends():
    codes = np.random.default_rng(3).integers(-30000, 30000, size=(10007, 2)).astype(np.int32)
    fd = base.Feeder(base.array_feed(codes, 16), capacity=1024, chunk=256).start()
    try:
        got, buf = [], np.empty((300, 2), dtype=np.int32)
        while True:
            k = fd.read_into(buf, block=True, timeout=5.0)
            got.append(buf[:k].copy())
            if k < len(buf):
                break
        out = np.concatenate(got)
        assert np.array_equal(out, codes) and fd.ended and fd.underruns == 0 and fd.error is None
    finally:
        fd.stop()
    assert not fd._thread.is_alive()


def test_feeder_loops_a_finite_feed_and_counts_an_underrun_on_a_short_read():
    codes = np.arange(14, dtype=np.int32).reshape(7, 2)
    fd = base.Feeder(base.array_feed(codes, 16), capacity=64, chunk=16, loop=True, start=3)
    buf = np.full((8, 2), 99, dtype=np.int32)
    assert fd.read_into(buf) == 0 and fd.underruns == 1 and not buf.any()     # not started: silence, one underrun
    fd.start()
    try:
        assert fd.wait_ready(20, timeout=5.0)
        out = np.empty((20, 2), dtype=np.int32)
        assert fd.read_into(out, block=True, timeout=5.0) == 20
        want = codes[(np.arange(20) + 3) % 7]
        assert np.array_equal(out, want) and not fd.ended
    finally:
        fd.stop()


def test_feeder_keeps_a_feed_error_for_the_reader():
    class Broken:
        bits, channels, length = 16, 2, None

        def frames(self, start, n):
            raise RuntimeError("feed broke")
    fd = base.Feeder(Broken(), capacity=32, chunk=8).start()
    try:
        with pytest.raises(RuntimeError):
            fd.read_into(np.empty((4, 2), dtype=np.int32), block=True, timeout=5.0)
    finally:
        fd.stop()


def test_feeder_allocates_nothing_per_chunk_from_an_array_feed():
    # 200 chunks of 4096 frames go through the ring; if each chunk allocated its own buffer (32 kB) the traced peak
    # would rise by at least that much over the steady state.
    codes = np.zeros((1 << 20, 2), dtype=np.int32)
    fd = base.Feeder(base.array_feed(codes, 24, loop=True), capacity=1 << 15, chunk=4096)
    out = np.empty((4096, 2), dtype=np.int32)
    tracemalloc.start()
    try:
        fd.start()
        fd.read_into(out, block=True, timeout=5.0)
        tracemalloc.reset_peak()
        base_mem, _ = tracemalloc.get_traced_memory()
        for _ in range(200):
            assert fd.read_into(out, block=True, timeout=5.0) == 4096
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        fd.stop()
    assert peak - base_mem < 16 * 1024, peak - base_mem


# ---------------------------------------------------------------------------------------------------------------------
# Restore records

FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}, "muted": {"master": True}}
SET = {"volumeDb": {"L": 0.0, "R": 0.0}, "muted": {"master": False}}


def _device_file(tmp_path, dev="dev-1", **extra):
    p = tmp_path / "devices.json"
    state = dict(FOUND)
    state.update(extra)
    restore.write_file_devices(p, {dev: state, "other": {"volumeDb": {"L": -5.0}}})
    return p


def _record(devfile, dev="dev-1", pid=None):
    return restore.RestoreRecord(device_id=dev, device_name="Test DAC", settings=dict(FOUND),
                                 applier=f"file:{devfile}", **({} if pid is None else {"pid": pid}))


def _set(devfile, dev, **state):
    d = restore.read_file_devices(devfile)
    d[dev].update(state)
    restore.write_file_devices(devfile, d)


def _state(devfile, dev="dev-1"):
    return restore.read_file_devices(devfile)[dev]


def test_record_round_trip_atomic_and_one_per_device(tmp_path):
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    rec = _record(devfile)
    p = restore.write_record(rd, rec)
    assert p.exists() and p.name.startswith("restore-") and not list(rd.glob(".*.tmp"))
    (back_p, back), = restore.read_records(rd)
    assert back_p == p and back == rec
    with pytest.raises(FileExistsError):
        restore.write_record(rd, _record(devfile))          # the settings as first found are never overwritten
    restore.write_record(rd, rec, replace=True)
    # A damaged file is skipped and listed, never hiding the others.
    (rd / "restore-broken.json").write_text("{not json")
    assert [r.device_id for _, r in restore.read_records(rd)] == ["dev-1"]
    assert restore.unreadable(rd) == [rd / "restore-broken.json"]
    with pytest.raises(ValueError):
        restore.RestoreRecord(device_id="x", device_name="", settings={}, applier="nokind")


def test_pending_keeps_a_record_whose_device_is_not_attached(tmp_path):
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    restore.write_record(rd, _record(devfile, "dev-1"))
    restore.write_record(rd, _record(devfile, "unplugged"))
    now, later = restore.pending(rd, attached=["dev-1", "other"])
    assert [r.device_id for _, r in now] == ["dev-1"]
    assert [r.device_id for _, r in later] == ["unplugged"]
    # Kept, not discarded: still there, and applied once that device is seen.
    now, later = restore.pending(rd, attached=["unplugged"])
    assert [r.device_id for _, r in now] == ["unplugged"]


def test_pending_keeps_a_record_whose_writer_is_still_running(tmp_path):
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    # The child writes the record itself and stays: another session holding the device.
    code = textwrap.dedent("""
        import sys, time
        from pathlib import Path
        from dac.sink import restore
        rec = restore.RestoreRecord("dev-1", "Test DAC", {"volumeDb": {"L": -20.0}}, "file:" + sys.argv[2])
        restore.write_record(Path(sys.argv[1]), rec)
        print("written", flush=True)
        time.sleep(30)
    """)
    child = subprocess.Popen([sys.executable, "-c", code, str(rd), str(devfile)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=_env())
    try:
        assert child.stdout.readline().strip() == b"written"
        (p, rec), = restore.read_records(rd)
        assert rec.pid == child.pid and restore.writer_running(p)
        assert not restore.held_here(p)                 # another process's record is not this session's
        now, later = restore.pending(rd, attached=["dev-1"])
        assert now == [] and len(later) == 1
    finally:
        child.kill()
        child.wait()
        child.stdout.close()
    # Killed, its lock went with it: the record is applied now.
    assert not restore.writer_running(p)
    now, later = restore.pending(rd, attached=["dev-1"])
    assert len(now) == 1 and later == []


def test_pending_applies_a_record_whose_pid_now_belongs_to_another_process(tmp_path):
    # After a reboot, or on a machine that has run for long, the writer's pid can belong to an unrelated live
    # process (here pid 1, which always runs). The record must still be applied now, not kept for ever.
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    p = restore.atomic_write_json(restore.record_path(rd, "dev-1"), _record(devfile, pid=1).to_json())
    assert restore.read_records(rd)[0][1].pid == 1
    now, later = restore.pending(rd, attached=["dev-1"])
    assert [r.device_id for _, r in now] == ["dev-1"] and later == []
    # Likewise with a stale lock file left behind by the dead writer: nobody holds it, so the writer is gone.
    restore.lock_path(p).write_text("")
    assert not restore.writer_running(p)
    assert len(restore.pending(rd, attached=["dev-1"])[0]) == 1


def test_remove_takes_the_writers_lock_away_with_the_record(tmp_path):
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    p = restore.write_record(rd, _record(devfile))
    assert restore.lock_path(p).exists() and not restore.read_records(rd) == []
    assert restore.held_here(p) and not restore.writer_running(p)     # this session's own record
    assert restore.remove(p) is True
    assert not p.exists() and not restore.lock_path(p).exists()
    assert not restore.held_here(p)
    # The record can be written again by this process afterwards.
    p = restore.write_record(rd, _record(devfile))
    assert p.exists()
    restore.remove(p)


def test_apply_retries_until_a_device_that_refuses_two_writes_reads_back_right(tmp_path):
    devfile = _device_file(tmp_path, refuseWrites=2)
    _set(devfile, "dev-1", **SET)
    assert restore.apply(_record(devfile), tries=5, wait_s=0.0) is True
    st = _state(devfile)
    assert st["volumeDb"] == FOUND["volumeDb"] and st["muted"] == FOUND["muted"] and st["writes"] == 3
    assert restore.read_file_devices(devfile)["other"] == {"volumeDb": {"L": -5.0}}      # other devices untouched
    # Two tries are not enough for a device that refuses two writes.
    _set(devfile, "dev-1", refuseWrites=2, **SET)
    assert restore.apply(_record(devfile), tries=2, wait_s=0.0) is False
    assert _state(devfile)["volumeDb"] == SET["volumeDb"]


def test_apply_counts_an_attempt_that_raises_and_refuses_an_unknown_applier(tmp_path, monkeypatch):
    calls = []

    def flaky(rec):
        calls.append(1)
        if len(calls) < 3:
            raise OSError("device busy")
        return True
    monkeypatch.setitem(restore.APPLIERS, "flaky", flaky)
    rec = restore.RestoreRecord(device_id="d", device_name="", settings={}, applier="flaky:x")
    assert restore.apply(rec, tries=5, wait_s=0.0) and len(calls) == 3
    with pytest.raises(ValueError):
        restore.apply(restore.RestoreRecord(device_id="d", device_name="", settings={}, applier="nobody:x"))


def test_apply_file_removes_on_success_and_keeps_on_failure(tmp_path):
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    _set(devfile, "dev-1", **SET)
    p = restore.write_record(rd, _record(devfile))
    assert restore.apply_file(p, tries=2, wait_s=0.0) and not p.exists()
    assert _state(devfile)["volumeDb"] == FOUND["volumeDb"]
    assert restore.apply_file(p) is True                                  # already gone: nothing to do
    _set(devfile, "dev-1", refuseWrites=10, **SET)
    p = restore.write_record(rd, _record(devfile))
    assert restore.apply_file(p, tries=2, wait_s=0.0) is False and p.exists()


# ---------------------------------------------------------------------------------------------------------------------
# The guard, in a child process that is killed

CHILD = textwrap.dedent("""
    import signal, sys, time
    from pathlib import Path
    from dac.sink import restore
    # a program started from a terminal: Ctrl-C ends it. (A test run started in the background has the interrupt
    # ignored, and an ignored signal is inherited: the child would then outlive the interrupt the test sends it.)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    rd, devfile, dev, mode = sys.argv[1:5]
    found = restore.read_file_devices(devfile)[dev]
    rec = restore.RestoreRecord(dev, "Test DAC", {k: found[k] for k in ("volumeDb", "muted")}, "file:" + devfile)
    p = restore.write_record(Path(rd), rec)
    g = restore.Guard.start(p)
    d = restore.read_file_devices(devfile)
    d[dev].update({"volumeDb": {"L": 0.0, "R": 0.0}, "muted": {"master": False}})     # unity, unmuted
    restore.write_file_devices(devfile, d)
    if mode == "clean":
        assert restore.apply(rec)
        restore.remove(p)
        g.clean()
        print("clean", g.pid, int(g.proc.returncode is not None), flush=True)
        sys.exit(0)
    print("ready", g.pid, flush=True)
    time.sleep(60)
""")


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT)] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
    return env


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_gone(pid, timeout=10.0):
    t0 = time.monotonic()
    while _alive(pid) and time.monotonic() - t0 < timeout:
        time.sleep(0.02)
    return not _alive(pid)


def _run_child(tmp_path, mode, devfile, **popen):
    rd = tmp_path / "records"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(rd), str(devfile), "dev-1", mode],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_env(), **popen)
    line = child.stdout.readline().decode().split()
    assert line and line[0] in ("ready", "clean"), line
    return child, int(line[1]), rd, line


def _cleanup(child, guard_pid):
    if child.poll() is None:
        child.kill()
    child.wait(10)
    child.stdout.close()
    if guard_pid and _alive(guard_pid):
        os.kill(guard_pid, signal.SIGKILL)
        _wait_gone(guard_pid)


def test_guard_puts_the_volume_back_after_a_kill(tmp_path):
    devfile = _device_file(tmp_path, refuseWrites=2)     # still held for two writes, as by the dying process
    child, gpid = None, 0
    try:
        child, gpid, rd, _ = _run_child(tmp_path, "kill", devfile)
        assert _state(devfile)["volumeDb"] == SET["volumeDb"]                 # changed while the child ran
        assert len(restore.read_records(rd)) == 1
        child.send_signal(signal.SIGKILL)
        child.wait(10)
        assert _wait_gone(gpid), "the guard did not finish"
        st = _state(devfile)
        assert st["volumeDb"] == FOUND["volumeDb"] and st["muted"] == FOUND["muted"]
        assert st["writes"] == 3                                               # tried again after two refusals
        assert restore.read_records(rd) == []                                  # record removed
    finally:
        if child is not None:
            _cleanup(child, gpid)


def test_a_clean_close_leaves_nothing_to_restore_twice(tmp_path):
    devfile = _device_file(tmp_path)
    child, gpid = None, 0
    try:
        child, gpid, rd, line = _run_child(tmp_path, "clean", devfile)
        assert child.wait(10) == 0
        assert line[2] == "1"                                  # the guard had left when clean() returned
        assert _wait_gone(gpid)
        assert _state(devfile)["volumeDb"] == FOUND["volumeDb"] and _state(devfile)["writes"] == 1
        assert restore.read_records(rd) == []
        # The user turns the volume up afterwards; nothing comes along later to put it back again.
        _set(devfile, "dev-1", volumeDb={"L": -6.0, "R": -6.0})
        now, later = restore.pending(rd, attached=["dev-1"])
        assert now == [] and later == []
        assert _state(devfile)["volumeDb"] == {"L": -6.0, "R": -6.0} and _state(devfile)["writes"] == 1
    finally:
        if child is not None:
            _cleanup(child, gpid)


def test_an_interrupt_to_the_childs_group_does_not_kill_the_guard(tmp_path):
    devfile = _device_file(tmp_path)
    child, gpid = None, 0
    try:
        # The child leads a process group of its own, as a program started from a terminal does.
        child, gpid, rd, _ = _run_child(tmp_path, "kill", devfile, start_new_session=True)
        assert os.getpgid(gpid) != os.getpgid(child.pid) and os.getsid(gpid) != os.getsid(child.pid)
        # The terminal's signals sent to the guard itself are ignored.
        for s in (signal.SIGINT, signal.SIGHUP, signal.SIGQUIT, signal.SIGTSTP):
            os.kill(gpid, s)
        time.sleep(0.2)
        assert _alive(gpid) and _state(devfile)["volumeDb"] == SET["volumeDb"]
        # An interrupt from the keyboard goes to the child's whole group: the child dies, the guard restores.
        os.killpg(child.pid, signal.SIGINT)
        child.wait(10)
        assert _wait_gone(gpid)
        assert _state(devfile)["volumeDb"] == FOUND["volumeDb"]
        assert restore.read_records(rd) == []
    finally:
        if child is not None:
            _cleanup(child, gpid)


def test_told_clean_the_guard_touches_nothing_and_a_closed_pipe_restores(tmp_path):
    devfile = _device_file(tmp_path)
    rd = tmp_path / "records"
    p = restore.write_record(rd, _record(devfile))
    g = restore.Guard.start(p)
    try:
        _set(devfile, "dev-1", **SET)
        g.clean()                       # the record is still there, but "clean" means: touch nothing
        assert not g.alive() and g.proc.returncode == 0
        assert _state(devfile)["volumeDb"] == SET["volumeDb"] and "writes" not in _state(devfile) and p.exists()
    finally:
        g.kill()
    g = restore.Guard.start(p)
    try:
        g.release()                     # the pipe closes with nothing said: as after a crash
        assert not g.alive() and g.proc.returncode == 0
        assert _state(devfile)["volumeDb"] == FOUND["volumeDb"] and not p.exists()
    finally:
        g.kill()


def test_guard_start_refuses_when_the_guard_does_not_say_ready(tmp_path, monkeypatch):
    # A Python that exits at once never says "ready": Guard.start raises rather than letting the device be changed.
    p = restore.write_record(tmp_path / "records", _record(_device_file(tmp_path)))
    monkeypatch.setattr(restore.sys, "executable", "/usr/bin/false")
    try:
        with pytest.raises(restore.GuardNotStarted):
            restore.Guard.start(p, timeout=5.0)
    finally:
        restore.remove(p)


def test_guard_called_wrongly_exits_2_and_a_missing_record_is_nothing_to_do(tmp_path):
    for args in ([], [str(tmp_path / "restore-none.json")], [str(tmp_path / "restore-none.json"), ""]):
        r = subprocess.run([sys.executable, "-m", "dac.sink.guard", *args], input=b"", capture_output=True,
                           env=_env(), timeout=20)
        assert r.returncode == 2 and b"ready" not in r.stdout       # not told its record: never ready
    r = subprocess.run([sys.executable, "-m", "dac.sink.guard", str(tmp_path / "restore-none.json"), "0123abcd"],
                       input=b"", capture_output=True, env=_env(), timeout=20)
    assert r.returncode == 0 and r.stdout.strip() == b"ready"


def test_the_dop_word_width_is_defined_once():
    # [design 4.4; DoP 1.1 §2]: a DoP word is 24 bits; the sink's condition and the simulated DAC's decoder read the one
    # constant.
    from dac import thresholds as T
    from dac.sim import dac as simdac
    assert T.DOP_WORD_BITS == 24
    assert base.DOP_WIDTH_BITS is T.DOP_WORD_BITS and simdac.DOP_WORD_BITS is T.DOP_WORD_BITS
    assert _req(rate=2822400, bits=1, carrier="dop").width_needed == T.DOP_WORD_BITS


# ---------------------------------------------------------------------------------------------------------------------
# A record names the file its applier writes: only ever one inside the program's own DAC folder

def _dac_layout(tmp_path):
    """<config>/dac with its records' folder (devices) and a device file inside it; a file of the person's outside."""
    dac = tmp_path / "config" / "dac"
    rd = dac / "devices"
    rd.mkdir(parents=True)
    inside = _device_file(dac)
    _set(inside, "dev-1", **SET)
    outside = tmp_path / "elsewhere" / "settings.json"
    outside.parent.mkdir()
    restore.write_file_devices(outside, {"dev-1": dict(SET)})
    return rd, inside, outside


def test_a_record_naming_a_file_outside_the_dac_folder_is_refused_and_never_written(tmp_path):
    rd, inside, outside = _dac_layout(tmp_path)
    before = outside.read_bytes()
    for target in (outside, rd.parent / ".." / "elsewhere" / "settings.json", "relative/devices.json"):
        p = restore.atomic_write_json(restore.record_path(rd, "dev-1"),
                                      _record(target, pid=999999).to_json())
        with pytest.raises(restore.OutsideFolder) as e:
            restore.apply_file(p, tries=2, wait_s=0.0)
        assert "outside the program's DAC folder" in str(e.value) and "Test DAC" in str(e.value)
        assert outside.read_bytes() == before and p.exists()               # not written to; the record is kept
    # with the folder given, apply() refuses it before any attempt; the applier itself is never called
    with pytest.raises(restore.OutsideFolder):
        restore.apply(_record(outside), tries=1, wait_s=0.0, within=restore.dac_folder_of(rd))
    assert outside.read_bytes() == before
    # the honest record, naming the device file inside the DAC folder, is applied and removed
    restore.remove(restore.record_path(rd, "dev-1"))
    p = restore.write_record(rd, _record(inside))
    assert restore.apply_file(p, tries=2, wait_s=0.0) and not p.exists()
    assert _state(inside)["volumeDb"] == FOUND["volumeDb"]


def test_a_link_inside_the_dac_folder_that_leads_outside_is_refused(tmp_path):
    rd, inside, outside = _dac_layout(tmp_path)
    before = outside.read_bytes()
    link = rd.parent / "devices-link.json"
    link.symlink_to(outside)
    p = restore.atomic_write_json(restore.record_path(rd, "dev-1"), _record(link, pid=999999).to_json())
    with pytest.raises(restore.OutsideFolder):
        restore.apply_file(p, tries=2, wait_s=0.0)
    assert outside.read_bytes() == before and p.exists()


def test_the_simulated_sink_leaves_a_record_naming_a_file_outside_and_says_so(tmp_path):
    from dac.sim import presets
    from dac.sink import simulated
    state = tmp_path / "dac" / "devices"
    sink = presets.demo_sink(state, guard=False)                    # the devices' state, as a first start leaves it
    dev = sink.list_devices()[0]
    outside = tmp_path / "elsewhere.json"
    outside.write_text(json.dumps({dev.id: {"rate": 96000}}))
    before = outside.read_bytes()
    rec = restore.RestoreRecord(dev.id, dev.name, {"rate": 44100}, f"{simulated.APPLIER_KIND}:{outside}", pid=999999)
    p = restore.atomic_write_json(restore.record_path(state, dev.id), rec.to_json())
    again = presets.demo_sink(state, guard=False)                   # a start: records left behind are applied
    assert again.restored == [] and [q for q, _ in again.refused] == [p]
    assert "outside the program's DAC folder" in again.refused[0][1]
    assert outside.read_bytes() == before and p.exists()
