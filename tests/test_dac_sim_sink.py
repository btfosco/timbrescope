"""The simulated sink ([design 4.1]'s simulated backend, [design 12.9]), the demo's simulated DACs and the simulated
analyzer's injected source: [design T17] (the simulated half: each condition of [design 6.1] refused by name, settings
restored on close and after a crash) and [design T13] (the playback side: a dropout and a repeated block). Nothing
touches the computer's audio devices; every file lives in tmp_path.

The sink, its conditions, its restore records and the simulated devices are the program's own [design 4.1, 6.1, 13.1];
the one published rule here is DoP's: a 24-bit word at the DSD rate over 16 [DoP 1.1 §2, §3]."""
import json
import math
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import numpy as np
import pytest

from dac.errors import OpenRefused
from dac.model import spec
from dac.signals import make
from dac.sim import presets
from dac.sim.dac import SimulatedDac
from dac.sim.faults import fault
from dac.sink import base, restore, simulated
from dac.sink.base import OpenRequest, array_feed, signal_feed
from qa403 import protocol as P
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

ROOT = Path(__file__).resolve().parents[1]
SHARP, SLOW, DSD = "sim-sharp-filter", "sim-slow-filter", "sim-dsd"


def _sink(tmp_path, **kw):
    kw.setdefault("guard", False)
    return presets.demo_sink(tmp_path / "state", **kw)


def _records(sink):
    return restore.read_records(sink.state_dir)


def _refused(sink, req):
    with pytest.raises(OpenRefused) as e:
        sink.open(req)
    return e.value


# ---------------------------------------------------------------------------------------------------------------------
# The demo's devices

def test_demo_dacs_are_four_generic_usb_devices_on_clocks_of_their_own():
    names = [d.name for d, _ in presets.DEMO_DACS]
    assert names == ["Sharp-filter DAC", "Slow-filter DAC with volume control", "DSD-capable DAC", "DSD512-capable DAC"]
    dacs = {d.id: make_dac() for d, make_dac in presets.DEMO_DACS}
    devs = {d.id: d for d, _ in presets.DEMO_DACS}
    assert all(d.transport == "usb" and d.transport_allowed for d in devs.values())
    sharp, slow, dsd = dacs[SHARP], dacs[SLOW], dacs[DSD]
    assert sharp.filter == "sharp" and sharp.full_scale_v == 2.0 and not devs[SHARP].volume
    assert max(devs[SHARP].rates) == 384000 and devs[SHARP].formats == ("int24", "int32")
    assert slow.filter == "slow" and slow.full_scale_v == 2.0 and devs[SLOW].volume and devs[SLOW].mute
    assert dsd.filter == "minimum" and dsd.full_scale_v == 3.0 and devs[DSD].dop  # a full scale of its own
    assert dsd.dsd == {"accepts": True, "level_db": -6.0, "filter_hz": 50000.0}
    assert 176400 in devs[DSD].rates and 352800 in devs[DSD].rates             # DoP carriers of DSD64 and DSD128 ...
    assert max(devs[DSD].rates) == 384000 and 705600 not in devs[DSD].rates    # ... and not DSD256's: out of reach
    more = dacs["sim-dsd512"]
    assert more.filter == "minimum" and more.full_scale_v == 2.5 and devs["sim-dsd512"].dop and more.dsd == dsd.dsd
    assert {705600, 768000, 1411200, 1536000} <= set(devs["sim-dsd512"].rates)  # DoP carriers to DSD512, no further
    assert {i: max(d.rates) for i, d in devs.items()} == {SHARP: 384000, SLOW: 192000, DSD: 384000, "sim-dsd512": 1536000}
    offsets = [d.ppm for d in dacs.values()]
    assert len(set(offsets)) == 4 and all(1.0 <= abs(p) <= 100.0 for p in offsets)   # modest, and each its own
    assert all(d.drift_ppm_per_s and d.noise_v > 0 for d in dacs.values())


def test_importing_the_sink_registers_the_sim_applier():
    assert restore.APPLIERS["sim"] is simulated._sim_applier
    assert restore.applier("sim") is simulated._sim_applier


# ---------------------------------------------------------------------------------------------------------------------
# [design T17]: each condition of [design 6.1], made to fail through set_state, is refused by its name

def _assert_left_as_found(sink, dev, found):
    assert sink.state(dev) == found
    assert _records(sink) == []


def test_a_good_open_sets_rate_format_unity_and_sole_use_and_close_puts_them_back(tmp_path):
    sink = _sink(tmp_path)
    found = sink.state(SLOW)
    assert found["rate"] == 44100 and found["volumeDb"] == {"L": -12.0, "R": -12.0}
    st = sink.open(OpenRequest(SLOW, 96000, 24))
    rb = st.readback()
    assert rb.rate == 96000 and rb.physical == "int24" and rb.integer and rb.width == 24
    assert rb.volume_db == {"L": 0.0, "R": 0.0} and rb.muted == {"master": False} and rb.sole_use
    assert base.conditions(sink.device(SLOW), st.req, rb) == []
    assert len(_records(sink)) == 1
    st.close()
    _assert_left_as_found(sink, SLOW, found)
    assert st.restored_ok


@pytest.mark.parametrize("dev,state,req,code", [
    (SHARP, {"stuck": ["rate"]}, (48000, 24), "rate"),                       # the device won't change its rate
    (SHARP, {}, (705600, 24), "rate"),                                       # a rate the device doesn't offer
    (SHARP, {"physical": "float32", "stuck": ["format"]}, (48000, 24), "format"),
    (SLOW, {"physical": "int16", "stuck": ["format"]}, (48000, 24), "format"),   # 16-bit integer for 24 bits
    (SLOW, {"volume_db": {"L": 0.0, "R": -3.0}, "stuck": ["volume"]}, (48000, 24), "volume"),
    (SLOW, {"muted": {"master": True}, "stuck": ["mute"]}, (48000, 24), "volume"),
    (SHARP, {"stuck": ["sole_use"]}, (48000, 24), "sole_use"),               # sole use not granted
])
def test_each_condition_that_setting_cannot_mend_is_refused_by_name_and_the_device_put_back(tmp_path, dev, state,
                                                                                             req, code):
    sink = _sink(tmp_path)
    sink.set_state(dev, **state)
    found = sink.state(dev)
    e = _refused(sink, OpenRequest(dev, *req))
    assert e.code == code, e.words
    assert e.details["failed"][0]["code"] == code
    _assert_left_as_found(sink, dev, found)              # every change undone, the record removed


def test_the_refusal_words_name_what_failed(tmp_path):
    sink = _sink(tmp_path)
    sink.set_state(SLOW, volume_db={"L": 0.0, "R": -3.0}, stuck=["volume"])
    e = _refused(sink, OpenRequest(SLOW, 48000, 24))
    assert "right channel" in e.words and "−3 dB" in e.words
    sink.set_state(SHARP, stuck=["rate"])
    e = _refused(sink, OpenRequest(SHARP, 48000, 24))
    assert "44100 Hz" in e.words and "48000 Hz" in e.words


@pytest.mark.parametrize("dev,state,code", [
    (SHARP, {"transport": "aggregate"}, "transport"),
    (SHARP, {"transport": "bluetooth"}, "transport"),
    (SLOW, {"transport": "virtual"}, "transport"),
    (SLOW, {"sole_use": "another program"}, "sole_use"),
])
def test_a_refused_transport_or_sole_use_held_elsewhere_changes_nothing_at_all(tmp_path, dev, state, code):
    sink = _sink(tmp_path)
    sink.set_state(dev, **state)
    found = sink.state(dev)
    e = _refused(sink, OpenRequest(dev, 48000, 24))
    assert e.code == code, e.words
    _assert_left_as_found(sink, dev, found)


def test_unity_is_the_setting_the_device_calls_0_db_not_its_maximum(tmp_path):
    sink = _sink(tmp_path)
    sink.set_state(SLOW, unity_db={"L": -6.0, "R": -6.0})
    st = sink.open(OpenRequest(SLOW, 48000, 24))
    assert st.readback().volume_db == {"L": -6.0, "R": -6.0}       # set to its unity, which is not 0 on its scale
    st.play(array_feed(np.zeros((64, 2), dtype=np.int32), 24, loop=True))
    assert sink.dac(SLOW).volume_db == 0.0                         # so the DAC plays at unity
    st.close()
    assert sink.state(SLOW)["volumeDb"] == {"L": -12.0, "R": -12.0}


def test_a_second_open_of_a_device_in_use_is_busy(tmp_path):
    sink = _sink(tmp_path)
    st = sink.open(OpenRequest(SHARP, 48000, 24))
    try:
        assert _refused(sink, OpenRequest(SHARP, 48000, 24)).code == "busy"
    finally:
        st.close()
    assert _records(sink) == []


def test_status_reports_a_change_of_the_device_while_open(tmp_path):
    sink = _sink(tmp_path)
    st = sink.open(OpenRequest(SLOW, 48000, 24))
    assert st.status().changes == []
    sink.set_state(SLOW, volume_db={"L": -20.0, "R": -20.0})        # someone turns it down mid-run
    words = st.status().changes
    assert len(words) == 1 and "volume" in words[0] and "−20 dB" in words[0]
    st.close()


DIES = textwrap.dedent("""
    import sys
    from dac.sim.presets import demo_sink
    from dac.sink.base import OpenRequest
    sink = demo_sink(sys.argv[1], guard=False)
    sink.open(OpenRequest(sys.argv[2], 96000, 24))
    print(sink.state(sys.argv[2])["rate"], flush=True)
""")                                                               # opens, never closes, and ends: the session "dies"


def test_a_record_left_by_a_session_that_died_is_applied_at_the_next_start(tmp_path):
    sink = _sink(tmp_path)
    found = sink.state(SLOW)
    out = subprocess.run([sys.executable, "-c", DIES, str(sink.state_dir), SLOW], capture_output=True, env=_env(),
                         timeout=60)
    assert out.returncode == 0 and out.stdout.split() == [b"96000"], out.stderr.decode()[-2000:]
    assert sink.state(SLOW)["rate"] == 96000 and len(_records(sink)) == 1
    again = _sink(tmp_path)
    assert [r.device_id for r in again.restored] == [SLOW]
    _assert_left_as_found(again, SLOW, found)


def test_a_second_sink_in_the_same_process_leaves_an_open_streams_device_alone(tmp_path):
    a = _sink(tmp_path)
    found = a.state(SLOW)
    st = a.open(OpenRequest(SLOW, 96000, 24))
    opened = a.state(SLOW)
    b = _sink(tmp_path)                                            # another sink while the stream is open
    assert b.restored == []
    assert b.state(SLOW) == opened and opened["rate"] == 96000 and opened["soleUse"] == st.token
    assert st.status().changes == [] and st.readback().sole_use
    assert len(_records(a)) == 1
    st.close()
    _assert_left_as_found(a, SLOW, found)


# ---------------------------------------------------------------------------------------------------------------------
# [design T17]: the guard puts a crashed session's device back; a clean close leaves it nothing to do

CHILD = textwrap.dedent("""
    import sys, time
    from dac.sim.presets import demo_sink
    from dac.sink.base import OpenRequest
    sink = demo_sink(sys.argv[1], guard=True)
    st = sink.open(OpenRequest(sys.argv[2], 96000, 24))
    print("ready", st.guard.pid, flush=True)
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


def test_after_a_guarded_session_is_killed_the_guard_leaves_the_state_file_as_found(tmp_path):
    sink = _sink(tmp_path)                                         # makes the state file, as found
    sink.set_state(SLOW, refuse_writes=1)                          # the device ignores the guard's first write
    found_file = json.loads(sink.state_file.read_text())
    child, gpid = None, 0
    try:
        child = subprocess.Popen([sys.executable, "-c", CHILD, str(sink.state_dir), SLOW], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, env=_env())
        line = child.stdout.readline().decode().split()
        assert line and line[0] == "ready", line
        gpid = int(line[1])
        st = sink.state(SLOW)
        assert st["rate"] == 96000 and st["volumeDb"] == {"L": 0.0, "R": 0.0}
        assert st["soleUse"].startswith(f"pid:{child.pid}:")
        assert len(_records(sink)) == 1
        child.send_signal(signal.SIGKILL)
        child.wait(10)
        assert _wait_gone(gpid), "the guard did not finish"
        gpid = 0                                                   # gone: its number may now be another process's
        after = json.loads(sink.state_file.read_text())
        found_file[SLOW]["refuseWrites"] = 0                       # the one ignored write was used up
        assert after == found_file
        assert _records(sink) == []
    finally:
        if child is not None:
            if gpid:                                               # the guard is the session's child: only while the
                child.send_signal(signal.SIGSTOP)                  # session lives, held still so it can't reap it, is
                if child.poll() is None:                           # the guard's number surely still the guard's
                    try:
                        os.kill(gpid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if child.poll() is None:
                child.kill()
            child.wait(10)
            child.stdout.close()


def test_a_clean_close_restores_removes_the_record_and_dismisses_the_guard(tmp_path):
    sink = _sink(tmp_path, guard=True)
    found_file = json.loads(sink.state_file.read_text())
    st = sink.open(OpenRequest(SLOW, 48000, 24))
    try:
        assert st.guard.alive() and len(_records(sink)) == 1
        assert sink.state(SLOW)["volumeDb"] == {"L": 0.0, "R": 0.0}
        st.close()
        assert st.guard.proc.returncode == 0                       # told "clean": it left touching nothing
        assert json.loads(sink.state_file.read_text()) == found_file
        assert _records(sink) == []
        st.close()                                                 # twice is harmless
    finally:
        if st.guard.alive():                                       # through its handle: a reaped guard's number
            st.guard.kill()                                        # may already be another process's


HOLDS = textwrap.dedent("""
    import sys, time
    from dac.sim.presets import demo_sink
    from dac.sink.base import OpenRequest
    sink = demo_sink(sys.argv[1], guard=False)
    st = sink.open(OpenRequest(sys.argv[2], 96000, 24))
    print("ready", flush=True)
    time.sleep(60)
""")


def test_a_killed_holder_not_yet_reaped_no_longer_holds_sole_use(tmp_path):
    sink = _sink(tmp_path)
    found = sink.state(SLOW)
    child = subprocess.Popen([sys.executable, "-c", HOLDS, str(sink.state_dir), SLOW], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=_env())
    try:
        assert child.stdout.readline().split() == [b"ready"]
        (path, rec), = _records(sink)
        assert restore.writer_running(path)
        token = sink.state(SLOW)["soleUse"]
        assert simulated._held_elsewhere(token, sink.state_dir, SLOW)        # alive: it holds the device
        assert not simulated._sim_applier(rec)
        child.send_signal(signal.SIGKILL)
        t0 = time.monotonic()
        while restore.writer_running(path) and time.monotonic() - t0 < 10:   # the system lets its lock go at death
            time.sleep(0.01)
        assert not restore.writer_running(path)
        assert _alive(child.pid)                                   # not reaped yet: a zombie still answers to its pid
        assert simulated._held_elsewhere(token)                    # so the pid alone would say it still holds
        assert not simulated._held_elsewhere(token, sink.state_dir, SLOW)
        assert simulated._sim_applier(rec)
        assert sink.state(SLOW) == found
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(10)
        child.stdout.close()


# ---------------------------------------------------------------------------------------------------------------------
# End to end: the DAC through the simulated analyzer's injected source

N = 65536


def _fit(x, fs, f0):
    """(frequency, peak amplitude, phase at x[0]) of the one tone near f0: the phase slope between the halves refines
    the frequency, then a least-squares fit of cos, sin and DC at it."""
    t = np.arange(len(x)) / fs
    f = f0
    for _ in range(3):
        h = len(x) // 2
        w = np.hanning(h)
        z = [np.sum(w * x[i * h:(i + 1) * h] * np.exp(-2j * np.pi * f * t[i * h:(i + 1) * h])) for i in (0, 1)]
        f = f + math.remainder(np.angle(z[1]) - np.angle(z[0]), 2 * math.pi) / (2 * math.pi * h / fs)
    a = np.column_stack([np.cos(2 * np.pi * f * t), np.sin(2 * np.pi * f * t), np.ones_like(t)])
    c, s, _ = np.linalg.lstsq(a, x, rcond=None)[0]
    return f, math.hypot(c, s), math.atan2(-s, c)


def _bench(tmp_path, **kw):
    fake = FakeAnalyzer(**kw)
    qa = QA403(fake, settle_s=0.0, relock_s=0.0, via6_s=None)
    qa.connect()
    qa.set_input_range(12)
    return fake, qa, presets.demo_sink(tmp_path / "state", qa, guard=False)


def test_end_to_end_the_tone_arrives_on_the_dacs_clock_at_its_level(tmp_path):
    fake, qa, sink = _bench(tmp_path)
    sig = make(spec("sine", 48000, bits=24, level=-1.0, freq=997.0))
    line = sig.lines[0]
    st = sink.open(OpenRequest(SHARP, 48000, 24))
    assert fake.source is sink.dac(SHARP)                          # opening attached the DAC as the source
    st.play(signal_feed(sig))
    t1 = fake.source_time_s
    r1 = qa.record(N)
    t2 = fake.source_time_s
    total = N + 2 * (r1.block_start)
    assert t2 == pytest.approx(t1 + total / 48000 + fake.source_gap_s, abs=1e-12)
    r2 = qa.record(N)
    ppm = sink.dac(SHARP).ppm
    f1, a1, ph1 = _fit(r1.left, 48000, line.freq)
    f2, a2, ph2 = _fit(r2.left, 48000, line.freq)
    # 997 Hz on the DAC's clock arrives at 997 (1 + offset) Hz on the analyzer's
    assert (f1 / line.freq - 1) * 1e6 == pytest.approx(ppm, abs=0.05)
    assert (f2 / line.freq - 1) * 1e6 == pytest.approx(ppm, abs=0.05)
    # at 2.0 V x 10^(-1/20) RMS, within 0.05 dB, on both channels
    want = 2.0 * 10 ** (-1 / 20)
    for x in (r1.left, r1.right, r2.left):
        _, a, _ = _fit(x, 48000, line.freq)
        assert abs(20 * math.log10(a / math.sqrt(2) / want)) < 0.05
    # the second record continues the DAC's time base: its phase advanced by the time between the blocks, the gap
    # between records included
    dt = (t2 - t1)
    assert abs(math.remainder(ph2 - ph1 - 2 * math.pi * f1 * dt, 2 * math.pi)) < 1e-3
    dt_no_gap = dt - fake.source_gap_s
    assert abs(math.remainder(ph2 - ph1 - 2 * math.pi * f1 * dt_no_gap, 2 * math.pi)) > 0.5
    # the analyzer's outputs carried no signal
    assert fake.voiced_with_source == 0 and fake._last_out.count(0) == len(fake._last_out)
    assert r1.output_range is None
    st.close()


def test_a_continuous_stream_reads_the_source_chunk_by_chunk(tmp_path):
    dac = SimulatedDac(ppm=5.0, seed=3)
    sig = make(spec("sine", 48000, bits=24, level=-6.0, freq=997.0))
    from dac.sim.dac import lines_of
    dac.play(rate=48000, bits=24, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    fake = FakeAnalyzer(noise=False, source=dac, source_time_s=0.25)
    fake.open()
    fake.write_register(P.REG_INPUT_RANGE, P.input_range_index(12))
    s = fake.open_stream(4)
    for _ in range(3):
        s.put(bytes(P.CHUNK_BYTES))
    got = np.concatenate([P.deinterleave_in(s.get())[0] for _ in range(3)])
    assert fake.source_time_s == pytest.approx(0.25 + 3 * P.CHUNK_FRAMES / 48000, abs=1e-12)
    s.close()
    assert fake.source_time_s == pytest.approx(0.25 + 3 * P.CHUNK_FRAMES / 48000 + fake.source_gap_s, abs=1e-12)
    adc_l = fake.cal.adc_db[12][0]
    volts = P.adc_to_volts(got, 12, adc_l)
    want = dac.render(48000, 0.25, 3 * P.CHUNK_FRAMES)[0]
    assert np.max(np.abs(volts - want)) < 1e-8                   # the same span, continuous across the chunks


# SHA-256 (first 16 hex digits) of the simulated analyzer's inputs, taken with the code as it was before the injected
# source was added (commit 1329cfa): two stream() calls of 8192 frames, then a 2-chunk continuous stream, per
# configuration. Without a source the inputs must stay byte for byte what they were.
_OUT = (0.3 * np.sin(2 * np.pi * 1000 * np.arange(8192) / 48000),
        0.2 * np.sin(2 * np.pi * 3000 * np.arange(8192) / 48000))
BEFORE_SOURCE = {
    "default": ({}, ("6673043f4d79cf6d", "49299f48c80ab274", "051e63e24094407c")),
    "quiet": ({"noise": False, "distortion": (1e-3, 2e-3), "hum": [(50, 1e-4), (150, 3e-5)], "input_coupling_hz": 3.0},
              ("274f0129183d7ee4", "f5e8595988e6907c", "c482c5bdfd20667c")),
    "dut": ({"wiring": {"IN L": "OUT L", "IN R": "OUT R"}, "crosstalk_db_1k": -90, "dut_clip_v": 0.5, "dut_gain_db": 6,
             "latency": 10.25, "dut_noise": 1e-5, "seed": 7},
            ("e02abd0f39fbf247", "f0d6e4d5a1361726", "8de9caab5cb88556")),
}


def _digests(fake):
    import hashlib
    out = P.interleave_out(*_OUT)
    fake.open()
    fake.pops.append((5000, 0.01))
    a, b = fake.stream(out), fake.stream(out)
    s = fake.open_stream(2)
    for k in range(2):
        s.put(out[k * P.CHUNK_BYTES:(k + 1) * P.CHUNK_BYTES])
    c = b"".join(s.get() for _ in range(2))
    s.close()
    return tuple(hashlib.sha256(x).hexdigest()[:16] for x in (a, b, c))


@pytest.mark.parametrize("name", sorted(BEFORE_SOURCE))
def test_without_a_source_the_simulated_analyzer_is_as_it_was(name):
    kw, want = BEFORE_SOURCE[name]
    assert _digests(FakeAnalyzer(**kw)) == want
    fake = FakeAnalyzer(source=None, source_time_s=7.0, source_gap_s=1.0, **kw)
    assert _digests(fake) == want
    assert fake.voiced_with_source == 0
    assert fake.source_time_s == 7.0                               # no source: its time base stays put


def _dbv(x):
    return 20 * math.log10(float(np.sqrt(np.mean(np.asarray(x, dtype=float) ** 2))))


def test_closing_a_dac_stream_detaches_it_so_the_analyzers_loopback_works_again(tmp_path):
    fake, qa, sink = _bench(tmp_path)
    qa.arm(0.0)
    before = qa.record(16384, tone_hz=1000.0, tone_dbv=-10.0)
    assert abs(_dbv(before.left) + 10.0) < 0.1                     # the outputs reach the inputs
    st = sink.open(OpenRequest(SHARP, 48000, 24))
    assert fake.source is sink.dac(SHARP)
    t = fake.source_time_s
    st.close()
    assert fake.source is None and fake.source_time_s == t         # detached; its time base left where it was
    after = qa.record(16384, tone_hz=1000.0, tone_dbv=-10.0)
    assert abs(_dbv(after.left) + 10.0) < 0.1                      # the tone played, not the stopped DAC
    assert fake.voiced_with_source == 0
    # a source someone else set since is not this stream's to take away
    st2 = sink.open(OpenRequest(SLOW, 48000, 24))
    other = SimulatedDac(seed=5)
    fake.source = other
    st2.close()
    assert fake.source is other


# ---------------------------------------------------------------------------------------------------------------------
# DoP through the sink ([design 6.1; DoP 1.1 §2]: the device runs at the carrier rate, 24 bits wide)

def _dop_feed(seconds=0.2, rate=176400):
    from dac.files import dop
    words = dop.pack(dop.silence_bits(int(rate * 16 * seconds)), 0)
    f = array_feed(np.asarray(words), 24)
    f.carrier = "dop"
    return f


def test_the_dsd_capable_dac_opens_for_dsd64_over_dop_at_the_carrier_rate_and_locks(tmp_path):
    clock = {"t": 0.0}
    sink = _sink(tmp_path, now=lambda: clock["t"])
    req = OpenRequest(DSD, 2822400, 24, carrier="dop")
    assert req.device_rate == 176400 and req.width_needed == 24
    st = sink.open(req)
    rb = st.readback()
    assert rb.rate == 176400 and rb.physical == "int24" and rb.integer and rb.width == 24
    assert base.conditions(sink.device(DSD), req, rb) == []
    st.play(_dop_feed())
    v = sink.dac(DSD).render(48000, 0.02, 1024)
    lock = sink.dac(DSD).truth["dop_lock"]
    assert lock["locked_at"] == [31] and lock["lost_at"] == []    # locked on the 32nd marked word, never lost
    assert _dbv(v[0]) < -80                                        # DSD silence decoded: the DAC's own noise only
    st.close()


def test_a_dac_without_dop_plays_the_words_as_hiss(tmp_path):
    clock = {"t": 0.0}
    sink = _sink(tmp_path, now=lambda: clock["t"])
    st = sink.open(OpenRequest(SHARP, 2822400, 24, carrier="dop"))
    st.play(_dop_feed())
    v = sink.dac(SHARP).render(48000, 0.02, 1024)
    assert sink.dac(SHARP).truth["dop_lock"]["locked_at"] == []
    assert _dbv(v[0]) > -60                                        # the words as PCM: [design 4.4]'s hiss
    st.close()


def test_a_dop_carrier_rate_the_device_does_not_offer_is_refused_as_the_rate(tmp_path):
    sink = _sink(tmp_path)
    found = sink.state(SLOW)
    req = OpenRequest(SLOW, 5644800, 24, carrier="dop")            # DSD128: a 352.8 kHz carrier [DoP 1.1 §3]
    assert req.device_rate == 352800
    e = _refused(sink, req)
    assert e.code == "rate" and "352800 Hz" in e.words, e.words
    _assert_left_as_found(sink, SLOW, found)


def test_a_feed_of_the_wrong_carrier_is_refused_by_the_stream(tmp_path):
    sink = _sink(tmp_path)
    st = sink.open(OpenRequest(DSD, 2822400, 24, carrier="dop"))
    with pytest.raises(ValueError):
        st.play(array_feed(np.zeros((64, 2), dtype=np.int32), 24))   # a PCM feed on a DoP stream
    st.close()
    st = sink.open(OpenRequest(DSD, 176400, 24))
    with pytest.raises(ValueError):
        st.play(_dop_feed())                                       # DoP words on a PCM stream
    st.close()


# ---------------------------------------------------------------------------------------------------------------------
# The device's volume and mute, changed while playing, reach what is measured

def test_a_volume_or_mute_changed_mid_run_moves_the_captured_level(tmp_path):
    fake, qa, sink = _bench(tmp_path)
    sig = make(spec("sine", 48000, bits=24, level=-1.0, freq=997.0))
    st = sink.open(OpenRequest(SLOW, 48000, 24))
    st.play(signal_feed(sig))
    unity = _dbv(qa.record(16384).left)
    assert abs(unity - 20 * math.log10(2.0 * 10 ** (-1 / 20))) < 0.05
    sink.set_state(SLOW, volume_db={"L": -20.0, "R": -20.0})        # turned down mid-run, in this process
    assert abs(_dbv(qa.record(16384).left) - (unity - 20.0)) < 0.05
    with simulated._updating(sink.state_file) as states:           # ...and by another process: seen at status()
        states[SLOW]["volumeDb"] = {"L": -6.0, "R": -6.0}
    assert st.status().changes
    assert abs(_dbv(qa.record(16384).left) - (unity - 6.0)) < 0.05
    sink.set_state(SLOW, muted={"master": True})
    assert _dbv(qa.record(16384).left) < unity - 80               # muted: the signal is gone
    sink.set_state(SLOW, muted={"master": False}, volume_db={"L": 0.0, "R": 0.0})
    assert abs(_dbv(qa.record(16384).left) - unity) < 0.05
    st.close()


# ---------------------------------------------------------------------------------------------------------------------
# [design T13], the playback side: a dropout and a repeated block

def _clocked(tmp_path, faults):
    clock = {"t": 0.0}
    sink = _sink(tmp_path, faults=faults, now=lambda: clock["t"])
    st = sink.open(OpenRequest(SHARP, 48000, 24))
    codes = (np.arange(4000)[:, None] * np.array([[3, -5]]) + 1).astype(np.int32)
    st.play(array_feed(codes, 24, loop=True), loop=True)
    return clock, st, codes


def test_a_planted_dropout_shows_as_an_underrun_and_in_the_codes(tmp_path):
    clock, st, codes = _clocked(tmp_path, [fault("dropout", at=24000, count=480)])
    clock["t"] = 0.4                                               # about 18700 frames played: not reached yet
    assert st.status().underruns == 0 and st.status().playing
    clock["t"] = 0.6                                               # about 28300 frames: past it
    s = st.status()
    assert s.underruns == 1 and s.overloads == 0
    assert s.frames_played == pytest.approx((0.6 - simulated.PLAY_DELAY_S) * 48000 * (1 + 12.3e-6), abs=2)
    d = st.delivered(23990, 500)
    assert np.all(d[10:490] == 0) and np.array_equal(d[:10], codes[23990 % 4000 + np.arange(10)])
    st.close()


def test_a_silent_dropout_is_in_the_codes_but_not_in_the_flags(tmp_path):
    clock, st, _ = _clocked(tmp_path, [(fault("dropout", at=24000, count=480), {"silent": True})])
    clock["t"] = 0.6
    assert st.status().underruns == 0
    assert np.all(st.delivered(24000, 480) == 0)
    st.close()


def test_a_repeated_block_is_in_the_delivered_codes(tmp_path):
    clock, st, codes = _clocked(tmp_path, [fault("repeat", at=10000, count=256)])
    d = st.delivered(9000, 2000)
    src = lambda a, n: codes[(a + np.arange(n)) % 4000]
    assert np.array_equal(d[:1256], src(9000, 1256))              # up to the end of the block
    assert np.array_equal(d[1256:1512], src(10000, 256))           # the block again
    assert np.array_equal(d[1512:], src(10256, 488))               # then the rest, late by the block
    clock["t"] = 0.6
    assert st.status().overloads == 1                              # the late cycle the stream flags
    st.close()


def test_faults_are_checked_and_recorded_in_the_dacs_truth(tmp_path):
    with pytest.raises(ValueError):
        _sink(tmp_path, faults=[(fault("swap"), {"silent": True})])     # only dropouts and repeats are flagged
    with pytest.raises(ValueError):
        _sink(tmp_path, faults=[(fault("dropout", at=1, count=1), {"quiet": True})])
    clock, st, _ = _clocked(tmp_path, [fault("polarity", channels="R")])
    assert st.dac.truth["faults"][0]["kind"] == "polarity"
    st.close()
