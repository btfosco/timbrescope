"""Recording the inputs in one piece while the app only listens (POST /capture), and what the continuous mode's recorder
(POST /live/record) says of its own file: the pieces it is joined from, and how it ends when it can't fill.

Demo mode only: a Controller over the simulated analyzer, unpaced unless a test says so. The expected values are written
out from the arithmetic: a tone of f Hz moves on by 2 pi f B / rate radians from one block of B frames to the next."""
import datetime as dt
import json
import math
import threading
import time

import numpy as np
import pytest

from app.controller import ApiError, Controller
from app.store import Store
from qa403 import protocol as P
from qa403.fake import FakeAnalyzer
from qa403.transport import stream_depth

CHUNK = 2048                         # frames in one transfer
HZ, PEAK_V = 997.0, 0.5


class Tone:
    """A player outside the app, its outputs on both inputs: a sine on a time base that never stops. `loud`: (from this
    many seconds after the stream's start, this many volts peak)."""

    def __init__(self, hz=HZ, peak=PEAK_V, loud=None):
        self.hz, self.peak, self.loud, self.start = hz, peak, loud, None

    def volts(self, ch, fs, t0, n):
        t = t0 + np.arange(n) / fs
        if self.start is None:
            self.start = t0
        v = self.peak * np.sin(2 * np.pi * self.hz * t)
        if self.loud is not None:
            v = np.where(t - self.start >= self.loud[0], v * self.loud[1] / self.peak, v)
        return v


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Capture")
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -20.0, "range": 6}, "noise": {"fft": 8192, "avg": 1, "range": 6}})
    c.connect()
    c.qa.transport.source = Tone()
    yield c
    c.outputs_off()
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def until(cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def ended(c, timeout=90.0):
    """The recording once it has ended, as GET /state gives it."""
    assert until(lambda: c.state()["capture"]["done"] and c.job.done.is_set(), timeout), c.state()["capture"]
    return c.state()["capture"]


def wav(path):
    """(rate, frames x 2 of float32) of a recording, its header read as written."""
    raw = open(path, "rb").read()
    assert raw[:4] == b"RIFF" and raw[8:16] == b"WAVEfmt " and int.from_bytes(raw[20:22], "little") == 3       # float
    assert int.from_bytes(raw[22:24], "little") == 2 and int.from_bytes(raw[34:36], "little") == 32
    assert int.from_bytes(raw[40:44], "little") == len(raw) - 44 and int.from_bytes(raw[4:8], "little") == len(raw) - 8
    return int.from_bytes(raw[24:28], "little"), np.frombuffer(raw[44:], dtype="<f4").reshape(-1, 2)


def phases(x, fs, hz=HZ, block=4096):
    """The tone's phase at the start of each whole block of `block` frames."""
    n = len(x) // block
    w = np.hanning(block) * np.exp(-2j * np.pi * hz * np.arange(block) / fs)
    return np.angle(np.asarray(x[:n * block], dtype=float).reshape(n, block) @ w)


def steps_off(x, fs, hz=HZ, block=4096):
    """How far each block's phase step is from the step the tone's frequency gives, radians."""
    want = 2 * np.pi * hz * block / fs
    d = np.diff(phases(x, fs, hz, block)) - want
    return np.angle(np.exp(1j * d))


def refused(f, *a, **k):
    with pytest.raises(ApiError) as e:
        f(*a, **k)
    return e.value


# -- one piece, for the time asked --------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", [48000, 96000, 192000])
def test_thirty_seconds_are_one_piece_at_each_rate(ctl, rate):
    if rate != 48000:
        ctl.patch_settings({"analyzer": {"rate": rate}})
        ctl.qa.transport.source = Tone()
    got = ctl.capture(30, range=6)
    assert (got["seconds"], got["of"], got["done"], got["lost"]) == (0.0, 30.0, False, []) and "/recordings/" in got["path"]
    rec = ended(ctl)
    assert (rec["seconds"], rec["of"], rec["done"], rec["lost"], rec["why"]) == (30.0, 30.0, True, [], None)
    assert (rec["frames"], rec["rate"], rec["inputRange"]) == (30 * rate, rate, 6)
    fs, x = wav(rec["path"])
    assert fs == rate and len(x) == 30 * rate
    for c in (0, 1):
        off = steps_off(x[:, c], fs)
        # one frame lost at 192 kHz is 2 pi 997 / 192000 = 0.0326 rad; the tolerance is a three-hundredth of that
        assert len(off) == 30 * rate // 4096 - 1 and np.abs(off).max() < 1e-4
        assert np.abs(x[:, c]).max() == pytest.approx(PEAK_V, rel=1e-3)          # 1.0 is 1 V at the device
    assert ctl.job.kind == "capture" and ctl.job.state == "done" and ctl.state()["job"]["runIds"] == []


def test_384_khz_is_recorded_where_the_app_offers_it(tmp_path):
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False, capture_384=True)
    c.new_project("At 384 kHz")
    c.patch_settings({"analyzer": {"settle": 0.1, "capture384": "On", "rate": 384000}})
    c.connect()
    try:
        c.qa.transport.source = Tone()
        c.capture(2, range=6)
        fs, x = wav(ended(c)["path"])
        assert fs == 384000 and len(x) == 768000 and np.abs(steps_off(x[:, 0], fs)).max() < 1e-4
        assert c.qa.transport.voiced_at_384 == 0
    finally:
        c.shutdown()


def test_the_file_is_volts_at_the_device_and_the_range_is_put_back(ctl):
    before = ctl.qa.input_range
    ctl.patch_settings({"path": {"extL": -20.0}})
    seen = []
    orig = ctl.qa.transport.open_stream
    ctl.qa.transport.open_stream = lambda depth: (seen.append((ctl.qa.input_range, depth)), orig(depth))[1]
    ctl.capture(1.0, range=18)
    rec = ended(ctl)
    assert before != 18 and seen == [(18, stream_depth(48000))] and rec["inputRange"] == 18 and ctl.qa.input_range == before
    _fs, x = wav(rec["path"])
    # behind a -20 dB divider on IN L alone: 0.5 V on the input is 5 V at the device
    assert np.abs(x[:, 0]).max() == pytest.approx(5.0, rel=1e-3) and np.abs(x[:, 1]).max() == pytest.approx(0.5, rel=1e-3)
    ctl.capture(0.5)                                                              # no range given: the one in force
    assert ended(ctl)["inputRange"] == before


def test_a_recording_reads_as_the_recorder_of_continuous_mode_writes(ctl):
    """The same frames of the same source: the two writers give the same samples."""
    ctl.capture(1.0, range=6)
    fs, x = wav(ended(ctl)["path"])
    ctl.qa.transport.realtime = True                                              # (each block analysed: one piece)
    ctl.live_start("noise")
    assert until(lambda: ctl.live_latest(0) is not None)
    r = ctl.live_record(0.5)
    assert until(lambda: ctl.live.recording()["done"])
    ctl.live_stop()
    _fs, y = wav(r["path"])
    amp = lambda v: 2 * np.abs(np.asarray(v[:16384, 0], float) @ (np.hanning(16384) * np.exp(-2j * np.pi * HZ * np.arange(16384) / fs))) / np.hanning(16384).sum()  # noqa: E731
    assert amp(x) == pytest.approx(PEAK_V, rel=1e-5) and amp(y) == pytest.approx(PEAK_V, rel=1e-5)


@pytest.mark.parametrize("bad", [0.4, 601, float("nan"), float("inf"), None, True, "ten", [1]])
def test_seconds_out_of_bounds_are_refused(ctl, bad):
    e = refused(ctl.capture, bad)
    assert e.status == 400 and e.code == "bad_request" and "0.5 to 600" in e.message and ctl.job is None


@pytest.mark.parametrize("bad", [5, "Auto", True, 48, 6.5])
def test_a_range_the_analyzer_has_not_is_refused(ctl, bad):
    e = refused(ctl.capture, 1, range=bad)
    assert e.status == 400 and e.code == "bad_request" and "0, 6, 12, 18, 24, 30, 36, 42" in e.message and ctl.job is None


# -- only listening, and only where listening may start -------------------------------------------------------------------

def test_nothing_plays_and_the_hookup_is_neither_needed_nor_changed(ctl):
    t = ctl.qa.transport
    t.keep_stream_out = True
    ctl.capture(0.5)                                                              # no hookup confirmed
    ended(ctl)
    assert t.stream_out and all(b == bytes(len(b)) for b in t.stream_out) and t.voiced_with_source == 0
    assert ctl.hookup is None and not ctl.qa.armed and ctl.status()["outputOn"] is None
    confirm(ctl)
    was = dict(ctl.hookup)
    ctl.capture(0.5)
    ended(ctl)
    assert ctl.hookup == was and not ctl.qa.armed


def test_the_tone_between_runs_and_continuous_mode_are_off_for_it(ctl):
    ctl.qa.transport.source = None
    ctl.patch_settings({"analyzer": {"idle": "Keep playing"}, "thd": {"fft": 8192, "avg": 1}})
    confirm(ctl)
    ctl.wait_job(ctl.run("thd")["id"], 60)
    assert until(lambda: ctl.idle is not None)
    s0 = ctl.get_settings()
    t = ctl.qa.transport
    t.keep_stream_out = True
    ctl.capture(1.0, range=0)
    mark = len(t.stream_out)                                                      # (the tone faded out before it was answered)
    rec = ended(ctl)
    assert all(b == bytes(len(b)) for b in t.stream_out[mark:])
    _fs, x = wav(rec["path"])
    assert np.sqrt(np.mean(np.asarray(x, float) ** 2)) < 1e-5                     # the inputs' own noise, no tone
    # as after a Noise & hum run today: the page's settings are as they were, and the tone is not started again by itself
    ctl.wait_job(ctl.run("noise")["id"], 60)
    after_noise = ctl.idle is not None
    assert ctl.get_settings() == s0 and after_noise is False and ctl.idle is None
    assert [e for e in ctl.log() if e["text"].startswith("The tone between runs wasn't started")][-1]["text"].endswith("Noise & hum.")
    ctl.live_start("noise")
    assert until(lambda: ctl.live_latest(0) is not None)
    ctl.capture(0.5)
    ended(ctl)
    assert ctl.live is None and ctl.state()["liveFrozen"]["why"] == "a recording of the inputs started"
    assert ctl.idle is None and "The tone between runs wasn't started: the job made no run." in [e["text"] for e in ctl.log()]


def listening(c):
    """What continuous mode that only listens answers now: "" where it starts, else the refusal's status and code."""
    try:
        c.live_start("noise")
    except ApiError as e:
        return (e.status, e.code)
    c.live_stop()
    return ""


def recording(c):
    try:
        c.capture(0.5)
    except ApiError as e:
        return (e.status, e.code)
    ended(c)
    return ""


@pytest.mark.parametrize("case, want", [
    ("as opened", ""), ("no project", (409, "no_project")), ("not connected", (409, "not_connected")),
    ("a digital source", (409, "dac_live_not_offered")), ("another rate in force", (409, "rate_mismatch")),
    ("a job running", (409, "busy")), ("the relock being measured", (409, "busy")), ("quitting", (409, "busy"))])
def test_it_starts_exactly_where_listening_only_starts(ctl, case, want):
    if case == "no project":
        ctl.close_project()
    elif case == "not connected":
        ctl.disconnect()
    elif case == "a digital source":
        ctl.patch_settings({"dac": {"source": "Test files"}})
    elif case == "another rate in force":
        ctl.settings["analyzer"]["rate"] = 96000
    elif case == "a job running":
        ctl.qa.transport.realtime = True
        ctl.patch_settings({"noise": {"fft": 262144, "avg": 4}})
        ctl.run("noise")
    elif case == "the relock being measured":
        ctl._relocking = threading.Event()
    elif case == "quitting":
        ctl._closing = True
    try:
        assert listening(ctl) == want and recording(ctl) == want
    finally:
        ctl._closing, ctl._relocking = False, None
        if ctl.job is not None and case == "a job running":
            ctl.cancel_job(ctl.job.id)
            ctl.job.done.wait(20)


def test_it_is_refused_while_a_test_sequence_runs(ctl):
    ctl.qa.transport.realtime = True
    ctl.qa.transport.source = None
    confirm(ctl)
    job = ctl.run_recipe("quick")
    try:
        e = refused(ctl.capture, 1)
        assert (e.status, e.code) == (409, "busy") and job["id"] in e.message
    finally:
        ctl.cancel_job(job["id"])
        ctl.job.done.wait(30)


# -- what is lost is said, at its place -----------------------------------------------------------------------------------

LEAD = 2048 + 4800                   # what a stream passes before frame 0 at 48 kHz: the lead-in, and 0.1 s for a range changed just now


def test_a_transfer_that_came_back_short_is_said_and_time_in_the_file_stays_true(ctl):
    # the 21st transfer (from frame 40960 of the stream) comes back with 500 of its 2048 frames
    ctl.qa.transport.lose = [(20 * CHUNK + 500, 1548, "short")]
    ctl.capture(2, range=6)
    rec = ended(ctl)
    assert rec["done"] and rec["frames"] == 96000 and len(rec["lost"]) == 1
    lost = rec["lost"][0]
    assert lost["frames"] == 1548 and "short" in lost["cause"]
    _fs, x = wav(rec["path"])
    a, n = lost["frame"], lost["frames"]
    assert not x[a:a + n].any() and x[a - 3:a].any() and x[a + n:a + n + 3].any()
    # the place: the stream's frame less what passed before frame 0 (a whole number of frames, at most the lead-in and
    # the wait after the change of range)
    assert 20 * CHUNK + 500 - LEAD <= a <= 20 * CHUNK + 500 - 2048
    before, after = np.asarray(x[a - 8192:a, 0], float), np.asarray(x[a + n:a + n + 8192, 0], float)
    gap = np.angle(np.exp(1j * (phases(after, 48000, block=8192)[0] - phases(before, 48000, block=8192)[0] - 2 * np.pi * HZ * (8192 + n) / 48000)))
    assert abs(gap) < 1e-4                                                       # frame n is still n / rate after frame 0


def test_a_queue_that_ran_dry_is_said_with_no_number(ctl):
    # 700 frames pass unread as the 21st transfer is queued: the transport sees its queue empty, not how much went by
    ctl.qa.transport.lose = [(20 * CHUNK, 700, "dry")]
    ctl.capture(2, range=6)
    rec = ended(ctl)
    assert rec["frames"] == 96000 and [(e["frames"], "ran dry" in e["cause"]) for e in rec["lost"]] == [(None, True)]
    a = rec["lost"][0]["frame"]
    _fs, x = wav(rec["path"])
    d = np.angle(np.exp(1j * (phases(x[a:a + 8192, 0], 48000, block=8192)[0] - phases(x[a - 8192:a, 0], 48000, block=8192)[0]
                              - 2 * np.pi * HZ * (8192 + 700) / 48000)))
    assert abs(d) < 1e-4                                                         # the place is the right one, to the frame


def test_what_the_transport_cannot_see_is_not_in_lost(ctl):
    """The limit docs/api.md states: frames the analyzer itself drops, every transfer whole and the queue never empty."""
    ctl.qa.transport.lose = [(20 * CHUNK, 700, "unseen")]
    ctl.capture(2, range=6)
    rec = ended(ctl)
    _fs, x = wav(rec["path"])
    assert rec["lost"] == [] and np.abs(steps_off(x[:, 0], 48000)).max() > 1.0


def test_a_failed_transfer_ends_it_with_what_came_before(ctl):
    ctl.qa.transport.lose = [(30 * CHUNK, 0, "error")]
    ctl.capture(5, range=6)
    rec = ended(ctl)
    assert rec["done"] and 0 < rec["seconds"] < 1.3 and rec["of"] == 5.0 and "transfer" in rec["why"]
    fs, x = wav(rec["path"])
    assert len(x) == rec["frames"] <= 30 * CHUNK - 2048 and np.abs(steps_off(x[:, 0], fs)).max() < 1e-4
    assert ctl.job.state == "failed" and "transfer" in ctl.state()["error"] and ctl.live_start("noise")["running"]


def test_a_writer_that_falls_behind_is_said_and_the_zeros_are_its_length(ctl, monkeypatch):
    from app import capture as CP
    gate, real = threading.Event(), CP.Recorder._volts
    calls = []

    def slow(self, *a):
        calls.append(1)
        if len(calls) == 5:
            gate.wait(20)                                                         # the disk stalls once, for a while
        return real(self, *a)
    monkeypatch.setattr(CP.Recorder, "_volts", slow)
    monkeypatch.setattr(CP, "QUEUE_BYTES", 10 * CHUNK * P.FRAME_BYTES)
    ctl.capture(2, range=6)
    assert until(lambda: ctl.job.recorder is not None and len(ctl.job.recorder.lost) > 0)
    gate.set()
    rec = ended(ctl)
    assert rec["frames"] == 96000 and rec["lost"] and all(e["frames"] > 0 and "writ" in e["cause"] for e in rec["lost"])
    _fs, x = wav(rec["path"])
    silent = np.zeros(96000, bool)
    for e in rec["lost"]:
        assert not x[e["frame"]:e["frame"] + e["frames"]].any()
        silent[e["frame"]:e["frame"] + e["frames"]] = True
    # and everything that isn't named is the tone, where it belongs in time
    t = np.arange(96000) / 48000
    ph = phases(x[:4096, 0], 48000)[0]
    ref = PEAK_V * np.cos(2 * np.pi * HZ * t + ph)
    assert np.abs(x[:, 0] - ref)[~silent].max() < 1e-3


def stream_bytes(fake, chunks, lose=None):
    fake.open()
    if lose is not None:
        fake.lose = lose
    st = fake.open_stream(5)
    out = []
    for _ in range(chunks):
        st.put(bytes(P.CHUNK_BYTES))
        out.append(st.get())
    st.close()
    return b"".join(out)


def test_the_simulated_analyzer_loses_nothing_unless_told_to():
    make = lambda: FakeAnalyzer(source=Tone(), hum=[(50.0, 1e-3)], seed=7)  # noqa: E731
    fake = make()
    assert fake.lose == []
    got = stream_bytes(fake, 6)
    # what each chunk was before there was a way to lose any: the same buffer worked out from the same noise, one after
    # another on the source's time base
    ref = make()
    ref.open()
    ref.streams, rng, delay = 1, ref._noise_for(1), {}
    want = b"".join(ref._process(bytes(P.CHUNK_BYTES), delay, 0.0, k * CHUNK, rng, source_t0=k * CHUNK / 48000) for k in range(6))
    assert got == want and len(got) == 6 * P.CHUNK_BYTES


# -- when it began --------------------------------------------------------------------------------------------------------

def test_started_at_is_the_clock_time_of_frame_0(ctl, monkeypatch):
    """The first block is handed over as its last frame has been taken: a stream that takes 0.4 s to get going, then a
    block's 42.7 ms. Frame 0 is the lead-in (and what is left of the wait after a change of range) after its start."""
    from qa403.fake import _FakeStream
    real, at = _FakeStream.get, []

    def get(self, timeout=2.0):
        if not at:
            time.sleep(0.4)
            at.append(time.time())
        return real(self, timeout)
    monkeypatch.setattr(_FakeStream, "get", get)
    time.sleep(0.15)                                                              # the last change of range is over
    assert ctl.capture(0.5)["startedAt"] is None
    s = ended(ctl)["startedAt"]
    assert s.endswith("Z") and len(s) == len("2026-12-24T10:00:00.000Z")
    t0 = dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    assert t0 == pytest.approx(at[0] - CHUNK / 48000 + 2048 / 48000, abs=0.02)


# -- stopping it, and what is refused meanwhile -----------------------------------------------------------------------------

def running(c, seconds=60):
    c.qa.transport.realtime = True
    c.capture(seconds, range=6)
    assert until(lambda: c.state()["capture"]["seconds"] > 0.3)


def test_stop_saves_what_it_has(ctl):
    running(ctl)
    out = ctl.capture_stop()
    assert out["done"] and out["of"] == 60.0 and 0.3 < out["seconds"] < 10 and out["why"] == "Stopped"
    fs, x = wav(out["path"])
    assert len(x) == out["frames"] and np.abs(steps_off(x[:, 0], fs)).max() < 1e-4
    assert ctl.job.state == "done" and ctl.state()["capture"] == out
    assert refused(ctl.capture_stop).code == "not_recording"


@pytest.mark.parametrize("how, why", [("cancel", "Stopped"), ("outputs off", "Stopped"), ("withdrawn", "the hookup was withdrawn")])
def test_the_apps_own_stops_save_it_too(ctl, how, why):
    running(ctl)
    {"cancel": lambda: ctl.cancel_job(ctl.job.id), "outputs off": ctl.outputs_off, "withdrawn": ctl.revoke_hookup}[how]()
    rec = ended(ctl)
    assert ctl.job.state == "cancelled" and rec["why"] == why and rec["seconds"] > 0.3
    assert len(wav(rec["path"])[1]) == rec["frames"]


def test_a_second_job_is_refused_with_the_cause(ctl):
    running(ctl)
    confirm(ctl)
    for f in (lambda: ctl.run("noise"), lambda: ctl.live_start("noise"), lambda: ctl.capture(1), ctl.disconnect,
              lambda: ctl.patch_settings({"analyzer": {"rate": 96000}}), ctl.close_project):
        e = refused(f)
        assert (e.status, e.code) == (409, "busy") and "The inputs are being recorded" in e.message and ctl.job.id in e.message, e.message
    assert ctl.capture_stop()["done"]


def test_the_analyzer_unplugged_ends_it_with_what_came_before(ctl):
    running(ctl)
    ctl.qa.transport.unplug_after_chunks = ctl.qa.transport.stream_chunks + 3
    rec = ended(ctl)
    assert "unplugged" in rec["why"] and len(wav(rec["path"])[1]) == rec["frames"] > 0 and not ctl.status()["connected"]


def test_a_file_that_cannot_be_written_ends_it(ctl, monkeypatch):
    from app import capture as CP

    def full(self, *a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(CP.Recorder, "_volts", full)
    ctl.capture(2, range=6)
    rec = ended(ctl)
    assert "could not be written" in rec["why"] and rec["seconds"] == 0.0 and rec["path"] is None and ctl.job.state == "failed"


# -- the inputs' own limit ---------------------------------------------------------------------------------------------------

def test_an_input_over_its_limit_ends_the_recording(ctl):
    confirm(ctl)
    ctl.qa.transport.source = Tone(peak=1.0, loud=(1.0, 60.0))                    # 60 V peak from 1 s on; the limit is 40 V
    ctl.capture(5, range=42)
    rec = ended(ctl)
    assert rec["done"] and rec["of"] == 5.0 and 0.8 < rec["seconds"] < 1.0
    assert "more than the 40 V peak" in rec["why"] and "60 V peak" in rec["why"]
    _fs, x = wav(rec["path"])
    assert len(x) == rec["frames"] and np.abs(x).max() < 1.01                     # what came before, none of what was over
    # as a run's stop for it: the alert, the hookup withdrawn, and nothing plays until it is confirmed again
    assert ctl.alerts["inputLimit"]["count"] == 1 and ctl.hookup is None and ctl.job.state == "failed"
    assert not ctl.qa.armed and refused(ctl.run, "thd").code == "hookup_not_confirmed"


def test_an_input_that_clips_is_said(ctl):
    ctl.qa.transport.source = Tone(peak=4.0)
    ctl.capture(0.5, range=6)
    ended(ctl)
    assert ctl.alerts["clipped"]["count"] == 1 and "recording" in ctl.alerts["clipped"]["where"]


# -- the recorder of continuous mode ------------------------------------------------------------------------------------------

def slow_live(c, monkeypatch, seconds):
    """Continuous mode whose every update takes `seconds`, so most of its blocks are never analysed."""
    from app.controller import LiveBench
    real = LiveBench.analyse
    monkeypatch.setattr(LiveBench, "analyse", lambda self, s: (time.sleep(seconds), real(self, s))[1])
    c.qa.transport.realtime = True
    c.live_start("noise")
    assert until(lambda: c.live_latest(0) is not None)


def test_live_record_counts_the_pieces_it_is_joined_from(ctl, monkeypatch):
    slow_live(ctl, monkeypatch, 0.5)
    assert ctl.live_record(1.0)["pieces"] == 0
    assert until(lambda: ctl.live.recording()["done"], 60)
    rec = ctl.state()["live"]["recording"]
    fs, x = wav(rec["path"])
    # the joins as the tone shows them: two frames side by side that are not neighbours in time
    t = np.asarray(x[:, 0], float)
    w = 2 * np.cos(2 * np.pi * HZ / fs)
    jumps = np.abs(t[2:] - w * t[1:-1] + t[:-2]) > 1e-4
    joins = int(np.sum(np.diff(np.flatnonzero(jumps), prepend=-10) > 2))
    assert rec["pieces"] == joins + 1 > 1 and rec["why"] is None


def test_live_record_of_blocks_that_follow_on_is_one_piece(ctl):
    ctl.qa.transport.realtime = True
    ctl.live_start("noise")
    assert until(lambda: ctl.live_latest(0) is not None)
    ctl.live_record(1.0)
    assert until(lambda: ctl.live.recording()["done"])
    rec = ctl.live.recording()
    assert rec["pieces"] == 1 and np.abs(steps_off(wav(rec["path"])[1][:, 0], 48000)).max() < 1e-4


def test_live_record_that_cannot_fill_ends_and_says_why(ctl, monkeypatch):
    from app.controller import LiveBench
    monkeypatch.setattr(LiveBench, "RECORD_EXTRA_S", 1.0, raising=False)          # ends after twice the time asked and this
    slow_live(ctl, monkeypatch, 1.2)                                             # a block of 0.17 s every 1.2 s
    t0 = time.monotonic()
    ctl.live_record(1.0)
    assert until(lambda: ctl.live.recording()["done"], 8), ctl.live.recording()
    assert 2.5 < time.monotonic() - t0 < 5.0
    rec = ctl.live.recording()
    assert 0.1 < rec["seconds"] < 1.0 and rec["of"] == 1.0 and "3 s" in rec["why"]
    assert len(wav(rec["path"])[1]) / 48000 == pytest.approx(rec["seconds"], abs=0.006)
    assert ctl.live.public()["running"]                                          # continuous mode itself goes on


def test_live_record_ends_with_the_stream_it_records(ctl):
    ctl.qa.transport.realtime = True
    ctl.live_start("noise")
    assert until(lambda: ctl.live_latest(0) is not None)
    ctl.live_record(60)
    assert until(lambda: ctl.live.recording()["seconds"] > 0)
    ctl.qa.transport.unplug_after_chunks = ctl.qa.transport.stream_chunks + 3
    assert until(lambda: ctl.live.error is not None)
    rec = ctl.live.recording()
    assert rec["done"] and "unplugged" in rec["why"] and len(wav(rec["path"])[1]) > 0


# -- over HTTP, and in the command-line client -----------------------------------------------------------------------------------

@pytest.fixture
def app(tmp_path):
    from app.client import Client
    from app.server import AppServer
    ctl = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=str(tmp_path / "api.json"))
    c.new_project("Over HTTP")
    c.connect(demo=True)
    c.set(analyzer={"settle": 0.1})
    ctl.qa.transport.source = Tone()
    yield c, ctl, tmp_path
    srv.stop()
    ctl.shutdown()


def test_over_http_and_from_the_command_line(app, capsys, monkeypatch):
    from app import client as CL
    c, ctl, _tmp = app
    out = c.capture(1.0, range=12, wait=True)
    assert out["done"] and (out["seconds"], out["inputRange"], out["lost"]) == (1.0, 12, []) and c.state()["capture"] == out
    with pytest.raises(CL.ClientError) as e:
        c.request("POST", "/api/v1/capture", {"seconds": 1, "path": "/x"})
    assert e.value.status == 400 and "path" in e.value.message
    with pytest.raises(CL.ClientError) as e:
        c.capture_stop()
    assert (e.value.status, e.value.code) == (409, "not_recording")
    monkeypatch.setattr(CL, "Client", lambda *a, **k: c)
    assert CL.main(["capture", "0.5", "--range", "6", "--wait"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["done"] and got["seconds"] == 0.5 and got["inputRange"] == 6


# -- what the window shows ----------------------------------------------------------------------------------------------------------

def draw(app, body, state):
    from test_window_js import window_js
    c, _ctl, tmp = app
    return window_js(tmp, body, state, c.schema())


def words(h):
    import html
    import re
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def test_the_window_shows_it_as_a_job_and_its_end(app):
    c, ctl, _tmp = app
    ctl.qa.transport.realtime = True
    c.capture(34)
    assert until(lambda: ctl.state()["capture"]["seconds"] > 0.3)
    st = json.loads(json.dumps(ctl.state()))
    st["job"]["progress"].update(message="12 of 34 s", k=12, n=34)
    top, banners = draw(app, "return [QA.pages.bar(), QA.pages.banners()];", st)
    assert 'data-act="stop"' in top and "Generator off" in words(top)
    assert "Recording the inputs 12 of 34 s Stop" in words(banners)
    c.cancel(ctl.job.id)
    rec = ended(ctl)
    st = json.loads(json.dumps(ctl.state()))
    said = words(draw(app, "return QA.pages.banners();", st))
    assert "Recorded" in said and "of the inputs to recordings/" in said and "No run was saved" not in said and "Reveal in Finder" in said
    st["capture"].update(lost=[{"frame": 5, "frames": 100, "cause": "x"}], why=None, seconds=34.0)
    assert "frames are missing in 1 place" in words(draw(app, "return QA.pages.banners();", st)).lower()
    st["capture"].update(lost=[], why="the file could not be written: No space left on device", seconds=0.9, of=2.5)
    assert "It ended before the 2.5 s asked for: the file could not be written: No space left on device." in words(draw(app, "return QA.pages.banners();", st))
    assert rec["done"]
