"""Recording the inputs in one piece while the app only listens (POST /capture), and what the continuous mode's recorder
(POST /live/record) says of its own file: the pieces it is joined from, and how it ends when it can't fill.

Demo mode only: a Controller over the simulated analyzer, unpaced unless a test says so. The expected values are written
out from the arithmetic: a tone of f Hz moves on by 2 pi f B / rate radians from one block of B frames to the next."""
import contextlib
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
from qa403.errors import TransferError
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
    assert until(lambda: ctl.job.recorder is not None and ctl.job.recorder.streamed.is_set())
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
    assert fake.lose == [] and fake.arrive is None
    got = stream_bytes(fake, 6)
    # what each chunk was before there was a way to lose any: the same buffer worked out from the same noise, one after
    # another on the source's time base
    ref = make()
    ref.open()
    ref.streams, rng, delay = 1, ref._noise_for(1), {}
    want = b"".join(ref._process(bytes(P.CHUNK_BYTES), delay, 0.0, k * CHUNK, rng, source_t0=k * CHUNK / 48000) for k in range(6))
    assert got == want and len(got) == 6 * P.CHUNK_BYTES


# -- sample for sample against what the analyzer was made to deliver -------------------------------------------------------

UNIT = 2e-6                          # volts from one frame's number to the next


class Numbers:
    """A player whose every sample says which frame it is, on IN L counting up and on IN R counting down at half the size,
    so that a sample out of its place, or in the other channel, shows. `bursts`: {channel: (first frame, frames, volts)}."""

    def __init__(self, bursts=None):
        self.start, self.bursts = None, bursts or {}

    def volts(self, ch, fs, t0, n):
        if self.start is None:
            self.start = t0
        k = int(round((t0 - self.start) * fs)) + np.arange(n)
        v = (k + 1) * UNIT if ch == "L" else -(2 * k + 1) * UNIT / 4
        if ch in self.bursts:
            a, m, volts = self.bursts[ch]
            v = np.where((k >= a) & (k < a + m), volts, v)
        return v


def numbered(c, rate=48000, bursts=None):
    """The controller's analyzer, on +6 dBV for a while, reading Numbers and nothing else. The frames a stream passes
    before frame 0 are then the lead-in alone: 2048 at 48 kHz, 8192 at 192 kHz."""
    if rate != 48000:
        c.patch_settings({"analyzer": {"rate": rate}})
    t = c.qa.transport
    t.source, t.noise, t.hum, t.a2, t.a3, t.input_coupling = Numbers(bursts), False, [], 0.0, 0.0, None
    c.qa.set_input_range(6)
    c.qa._input_changed_at -= 10.0
    return 2048 * rate // 48000


def read_numbers(path):
    """(rate, the number of each frame of the file), -1 where both channels are 0; the two channels must agree."""
    fs, x = wav(path)
    x = np.asarray(x, float)
    left, right = np.rint(x[:, 0] / UNIT).astype(int) - 1, np.rint((-x[:, 1] * 4 / UNIT - 1) / 2).astype(int)
    right[x[:, 1] == 0] = -1
    assert np.array_equal(left, right)
    return fs, left


def delivered(total, faults=()):
    """The numbers of the frames as the stream hands them over, one transfer after another: `faults` as FakeAnalyzer.lose
    has them. -1: a frame that a short transfer did not bring."""
    d = np.arange(total)
    for at, m, how in faults:
        if how not in ("short", "error"):
            d[at:] += m
    for at, m, how in faults:
        if how == "short":
            d[at:at + m] = -1
    return d


def holds(rec, skip, faults=()):
    """The file is, sample for sample, what the stream delivered from frame `skip` on, with zeros where `lost` says that
    they were written for an estimated loss, and nothing else in it."""
    fs, got = read_numbers(rec["path"])
    want = delivered(skip + len(got) + CHUNK, faults)[skip:]
    for e in rec["lost"]:
        if e["estimated"] and e["filled"]:
            want = np.concatenate([want[:e["frame"]], np.full(e["frames"], -1), want[e["frame"]:]])
    assert len(got) == rec["frames"] and np.array_equal(got, want[:len(got)])
    return got


def test_the_file_is_what_the_analyzer_delivered_sample_for_sample(ctl):
    skip = numbered(ctl)
    ctl.capture(1.23)                                                             # 59040 frames: 28 transfers and a part of one
    rec = ended(ctl)
    got = holds(rec, skip)
    assert rec["frames"] == 59040 and got[0] == 2048 and got[-1] == 2048 + 59039 and rec["lost"] == rec["lostBefore"] == []


@pytest.mark.parametrize("fill", [False, True])
@pytest.mark.parametrize("place", [100 * CHUNK, 100 * CHUNK + 777])
def test_frames_the_counts_cannot_show_are_found_by_when_the_transfers_came(ctl, place, fill):
    """9216 frames (48 ms, four and a half transfers) gone at one place at 192 kHz, every transfer whole and none missing.
    The file has zeros for them only where they were asked for. The loss is within placeWithinFrames of the entry's place:
    outside that, every frame is where the entry says."""
    skip = numbered(ctl, 192000)
    faults = [(place, 9216, "pause")]
    ctl.qa.transport.lose = list(faults)
    ctl.capture(3, fill=fill)
    rec = ended(ctl)
    e, = rec["lost"]
    assert (e["frame"], e["frames"], e["cause"], e["estimated"], e["filled"]) == (100 * CHUNK - skip, 9216, "stream", True, fill)
    assert 0 < e["withinFrames"] <= 20 and rec["frames"] == 576000 and rec["done"] and rec["why"] is None
    got, k = holds(rec, skip, faults), np.arange(576000)
    around, zeros = e["placeWithinFrames"], 9216 if fill else 0
    assert around == CHUNK and np.count_nonzero(got == -1) == zeros
    before, after = k < e["frame"] - around, k >= e["frame"] + zeros + around
    assert np.array_equal(got[before], k[before] + skip)
    # with the zeros, frame n is n / rate after frame 0 again; without, it was taken `frames` later than that
    assert np.array_equal(got[after], k[after] + skip + (0 if fill else 9216))
    assert abs(place - skip - e["frame"]) <= around


@pytest.mark.parametrize("rate, frames, found", [(48000, 60, True), (48000, 40, False), (192000, 220, True), (192000, 180, False)])
def test_the_shortest_loss_it_finds_is_a_millisecond(ctl, rate, frames, found):
    """(One of 3000 frames later in the same recording is found either way.)"""
    skip = numbered(ctl, rate)
    faults = [(60 * CHUNK, frames, "pause"), (80 * CHUNK, 3000, "pause")]
    ctl.qa.transport.lose = list(faults)
    ctl.capture(4)
    rec = ended(ctl)
    lost = [(x["frame"] + skip, x["frames"]) for x in rec["lost"]]
    # (the late transfers that didn't show it are the line's scatter, or its start: the second one's length is a little out)
    assert lost[:-1] == ([(60 * CHUNK, frames)] if found else []) and lost[-1][0] == 80 * CHUNK and 3000 <= lost[-1][1] <= 3000 + frames
    holds(rec, skip, faults)


def test_transfers_that_come_late_and_catch_up_are_no_loss(ctl):
    """The computer busy: nothing noticed for 0.15 s, then two seconds in which every transfer is noticed 3 ms late. The
    720 frames (15 ms) lost right after that are the only loss."""
    skip = numbered(ctl)
    faults = [(100 * CHUNK, 720, "pause")]                                        # (4.27 s: 0.27 s after the last late one)
    ctl.qa.transport.lose = list(faults)

    def arrive(_k, t):
        if 1.0 <= t < 1.15:
            return 1.15
        return t + 0.003 if 2.0 <= t < 4.0 else t
    ctl.qa.transport.arrive = arrive
    ctl.capture(7)
    rec = ended(ctl)
    assert [(e["frame"], e["frames"]) for e in rec["lost"]] == [(99 * CHUNK, 720)] and len(holds(rec, skip, faults)) == 7 * 48000


def test_scattered_arrivals_give_a_length_true_to_what_it_says(ctl):
    skip = numbered(ctl, 192000)
    rng = np.random.default_rng(3)
    faults = [(150 * CHUNK + 1000, 9216, "pause")]
    ctl.qa.transport.lose = list(faults)
    ctl.qa.transport.arrive = lambda _k, t: t * (1 + 40e-6) + rng.exponential(3e-4)
    ctl.capture(4, fill=True)
    rec = ended(ctl)
    e, = rec["lost"]
    assert abs(e["frames"] - 9216) <= e["withinFrames"] < 400 and e["frame"] == 150 * CHUNK - skip
    got = holds(rec, skip, faults)
    after = np.arange(e["frame"] + e["frames"] + e["placeWithinFrames"], len(got))
    assert np.abs(got[after] - (after + skip)).max() <= e["withinFrames"]


def lines(fs, seconds, lose=(), held=(), scatter=2e-4, ppm=0.0, seed=0):
    """What the arrivals of a stream give (app.capture.Arrivals): [(transfer, frames, within, around, cause)]. lose:
    (transfer, frames); held: (from, to), s, when the computer noticed nothing."""
    from app.capture import Arrivals, Transfer
    rng = np.random.default_rng(seed)
    line, out, late, last = Arrivals(fs, CHUNK), [], 0.0, 0.0
    seen = []
    for k in range(int(seconds * fs) // CHUNK):
        late += sum(m for j, m in lose if j == k) / fs
        t = ((k + 1) * CHUNK / fs + late) * (1 + ppm * 1e-6) + rng.exponential(scatter)
        for a, b in held:
            t = b if a <= t < b else t
        last = t = max(t, last)
        out += line.feed(Transfer(k, k * CHUNK, None, CHUNK, t))
    out += line.end()
    seen = [x[0].k for x in out]
    assert seen == list(range(len(seen))) and len(seen) == int(seconds * fs) // CHUNK        # each handed on once, in order
    return [(x[0].k, *x[1]) for x in out if x[1]]


@pytest.mark.parametrize("fs", [48000, 96000, 192000, 384000])
def test_a_long_recording_with_a_busy_computer_shows_only_the_loss_it_has(fs):
    """Four times nothing is noticed for a while, and once, between two of them, 10 ms are lost."""
    held, k, m = [(20.0, 20.15), (40.0, 40.1), (40.12, 40.2), (99.95, 100.1)], 30 * fs // CHUNK, fs // 100
    for seed, ppm in enumerate((-100, 0, 100)):
        (at, frames, within, around, cause), = lines(fs, 100, lose=[(k, m)], held=held, scatter=5e-4, ppm=ppm, seed=seed)
        assert (at, cause) == (k, "stream") and CHUNK <= around <= 3 * CHUNK and abs(frames - m) <= within < fs // 500


def test_a_loss_among_scattered_and_held_up_arrivals_is_found_where_it_was():
    fs = 192000
    for seed in range(20):
        (k, frames, within, _around, _cause), = lines(fs, 20, lose=[(700, 9216)], scatter=2e-4, ppm=40, seed=seed)
        assert k == 700 and abs(frames - 9216) <= within < 300
    # the computer held up for 0.25 s, longer than the 0.2 s the stream has queued: transfers 468 to 486 are noticed all at
    # once at the end of it, and those that follow come later for good by what the queue did not cover (here 9000 frames)
    c = CHUNK / fs
    (k, frames, within, around, _cause), = lines(fs, 20, lose=[(487, 9000)], held=[(468 * c + 1e-4, 487 * c + 9000 / fs)], scatter=1e-5)
    # (it can be in any of those noticed at once, from the end of transfer 467 on)
    assert k == 487 and abs(frames - 9000) <= within and around == 19 * CHUNK


def test_a_loss_is_within_its_span_wherever_the_computer_was_held_up():
    """Losses of 2 to 60 ms in a stream whose transfers are noticed late now and then, some of them in the middle of that."""
    rng = np.random.default_rng(11)
    for seed in range(60):
        fs = (48000, 192000)[seed % 2]
        c, k = CHUNK / fs, int(rng.integers(40, 90))
        m = int(rng.uniform(0.002, 0.06) * fs)
        a = (k + rng.uniform(-6, 3)) * c
        got = lines(fs, 9, lose=[(k, m)], held=[(a, a + rng.uniform(1, 6) * c)], scatter=2e-5, seed=seed)
        (at, frames, within, around, cause), = got
        assert cause == "stream" and abs(frames - m) <= within and abs(at - k) * CHUNK <= around <= 9 * CHUNK, (seed, k, m, got)
        assert (k + 1 - at) * CHUNK <= around or k < at, (seed, k, m, got)         # (up to the end of the transfer it is in)


def test_losses_that_ran_together_are_one_entry_whose_span_covers_them(ctl):
    """2 ms lost before the second transfer and 2 ms before the third."""
    (at, frames, within, around, _cause), = lines(48000, 7, lose=[(1, 96), (2, 96)], scatter=0)
    assert frames == 192 and within == 1 and at in (1, 2)
    assert at * CHUNK - around <= 1 * CHUNK and at * CHUNK + around >= 2 * CHUNK
    skip = numbered(ctl)
    faults = [(20 * CHUNK + 777, 96, "pause"), (21 * CHUNK + 777, 96, "pause")]
    ctl.qa.transport.lose = list(faults)
    ctl.capture(2)
    rec = ended(ctl)
    e, = rec["lost"]
    got, k = holds(rec, skip, faults), np.arange(96000)
    before, after = k < e["frame"] - e["placeWithinFrames"], k >= e["frame"] + e["placeWithinFrames"]
    assert e["frames"] == 192 and np.array_equal(got[before], k[before] + skip) and np.array_equal(got[after], k[after] + skip + 192)


@pytest.mark.parametrize("fill", [False, True])
def test_a_lateness_that_stays_is_reported_and_changes_the_audio_only_where_asked(ctl, fill):
    """From the 21st transfer on the computer notices every one 2 ms late, and nothing is lost: the arrivals of a real loss
    of 96 frames."""
    skip = numbered(ctl)
    ctl.qa.transport.arrive = lambda k, t: t + (0.002 if k >= 20 else 0.0)
    ctl.capture(2, **({"fill": True} if fill else {}))
    rec = ended(ctl)
    _fs, got = read_numbers(rec["path"])
    zeros = 96 if fill else 0
    assert np.count_nonzero(got == -1) == zeros and np.array_equal(got[got >= 0], np.arange(96000 - zeros) + skip)
    e, = rec["lost"]
    assert e == {"frame": 19 * CHUNK, "frames": 96, "cause": "stream", "estimated": True, "filled": fill, "withinFrames": 1,
                 "placeWithinFrames": CHUNK}
    assert ctl.log()[-1]["text"].endswith("; frames perhaps missing in 1 place")


def test_a_lateness_of_the_last_three_transfers_changes_no_audio(ctl):
    """48 kHz, on the line and then 2, 2 and 2 ms off it, and the end."""
    skip = numbered(ctl)
    ctl.qa.transport.arrive = lambda k, t: t + (0.002 if k >= 13 else 0.0)        # 1.0 s ends in the 25th; what is drained counts too
    ctl.capture(28672 / 48000)                                                    # 14 transfers after the lead-in's one: up to the 15th
    rec = ended(ctl)
    _fs, got = read_numbers(rec["path"])
    assert np.array_equal(got, np.arange(28672) + skip) and [(e["frame"], e["frames"], e["filled"]) for e in rec["lost"]] == [(12 * CHUNK, 96, False)]


@pytest.mark.parametrize("first_on_time", [False, True])
def test_a_backlog_at_the_start_hides_no_loss(ctl, first_on_time):
    """48 kHz: the first two transfers are noticed together at 85.33 ms (or the second to the fourth, at 170.67 ms), and
    2304 frames (48 ms) are lost right after them."""
    skip = numbered(ctl)
    c, last = CHUNK / 48000, 3 if first_on_time else 1
    ctl.qa.transport.arrive = lambda k, t: (last + 1) * c if first_on_time <= k <= last else t
    faults = [((last + 1) * CHUNK, 2304, "pause")]
    ctl.qa.transport.lose = list(faults)
    ctl.capture(2)
    rec = ended(ctl)
    assert [(e["frame"], e["frames"], e["withinFrames"]) for e in rec["lost"]] == [(last * CHUNK, 2304, 1)]
    holds(rec, skip, faults)


@pytest.mark.parametrize("fs", [48000, 192000, 384000])
def test_what_does_not_settle_is_held_for_a_bounded_time_and_said(fs):
    """Every transfer 2 ms later than the one before, for 120 s: no more than 10 s and 16 MiB is ever held, and all of it
    is one stretch after another whose timing told nothing. A loss after the lateness has steadied is found again."""
    from app.capture import QUEUE_BYTES, Arrivals, Transfer
    a, out, most, t0 = Arrivals(fs, CHUNK), [], 0, time.process_time()
    total, steady = 120 * fs // CHUNK, 100 * fs // CHUNK
    for k in range(total):
        out += a.feed(Transfer(k, k * CHUNK, None, CHUNK, (k + 1) * CHUNK / fs + 0.002 * min(k, steady) + (0.03 if k >= steady + 200 else 0)))
        most = max(most, k + 1 - len(out))
        assert most * CHUNK <= 10 * fs + CHUNK and most * P.CHUNK_BYTES <= QUEUE_BYTES // 4, k
    out += a.end()
    assert [t.k for t, _ in out] == list(range(total)) and time.process_time() - t0 < 20
    said = [(t.k, x) for t, x in out if x]
    unsettled = [(k, x.around // CHUNK) for k, x in said if x.cause == "unsettled"]
    assert unsettled[0][0] == 1 and all(k + m == nxt for (k, m), (nxt, _) in zip(unsettled, unsettled[1:]))
    assert sum(unsettled[-1]) >= steady - 1 - most and all(x.frames is None and x.within is None for _k, x in said if x.cause == "unsettled")
    assert (said[-1][0], said[-1][1].cause) == (steady + 200, "stream") and abs(said[-1][1].frames - 0.03 * fs) <= 1


def test_a_stretch_whose_timing_tells_nothing_is_one_entry_and_its_audio_is_left_alone(ctl):
    """From the 21st transfer to the 400th each is noticed 2 ms later than the one before; 48 kHz, 20 s. Then on time."""
    skip = numbered(ctl)
    ctl.qa.transport.arrive = lambda k, t: t + (0.002 * (k - 19) if 20 <= k < 400 else 0.0)
    ctl.capture(20, fill=True)
    rec = ended(ctl)
    _fs, got = read_numbers(rec["path"])
    assert np.array_equal(got, np.arange(960000) + skip)
    e, = rec["lost"]
    assert {k: e[k] for k in ("frame", "frames", "cause", "estimated", "filled", "withinFrames")} == {
        "frame": 19 * CHUNK, "frames": None, "cause": "unsettled", "estimated": True, "filled": False, "withinFrames": None}
    assert e["placeWithinFrames"] % CHUNK == 0 and 118 * CHUNK <= e["placeWithinFrames"] <= 380 * CHUNK


def test_a_lateness_that_grows_up_to_the_end_is_said(ctl):
    skip = numbered(ctl)
    ctl.qa.transport.arrive = lambda k, t: t + 0.002 * max(0, k - 19)
    ctl.capture(2)
    rec = ended(ctl)
    e, = rec["lost"]
    assert (e["frame"], e["frames"], e["cause"]) == (19 * CHUNK, None, "unsettled") and e["frame"] + e["placeWithinFrames"] >= 96000
    assert len(holds(rec, skip)) == 96000


def test_the_places_a_loss_can_have(ctl):
    """In the file's first transfer, in the last, and a short transfer with a loss right after it."""
    skip = numbered(ctl)
    for faults, want in (([(CHUNK + 300, 5000, "pause")], [(0, 5000, "stream")]),
                         ([(29 * CHUNK + 5, 5000, "pause")], [(28 * CHUNK, 59040 - 28 * CHUNK, "stream")]),
                         ([(CHUNK + 48, 2000, "short")], [(48, 2000, "short")]),
                         ([(29 * CHUNK + 48, 2000, "short")], [(28 * CHUNK + 48, 59040 - 28 * CHUNK - 48, "short")]),
                         ([(20 * CHUNK + 500, 1548, "short"), (21 * CHUNK, 700, "pause")], [(19 * CHUNK + 500, 1548, "short"), (20 * CHUNK, 700, "stream")]),
                         ([(20 * CHUNK, 3000, "pause"), (23 * CHUNK + 9, 4000, "pause")], [(19 * CHUNK, 3000, "stream"), (22 * CHUNK + 3000, 4000, "stream")])):
        ctl.qa.transport.source, ctl.qa.transport.lose = Numbers(), list(faults)
        ctl.capture(1.23, fill=True)
        rec = ended(ctl)
        assert [(e["frame"], e["frames"], e["cause"]) for e in rec["lost"]] == want and rec["frames"] == 59040, faults
        assert all(e["filled"] and (e["withinFrames"], e["placeWithinFrames"]) == ((0, 0) if e["cause"] == "short" else (1, CHUNK)) for e in rec["lost"])
        holds(rec, skip, faults)


def test_a_loss_before_frame_0_is_said_apart(ctl):
    skip = numbered(ctl, 192000)                                                 # four transfers pass before frame 0
    faults = [(2 * CHUNK, 5000, "pause")]
    ctl.qa.transport.lose = list(faults)
    ctl.capture(1)
    rec = ended(ctl)
    assert rec["lost"] == [] and [(e["frame"], e["frames"]) for e in rec["lostBefore"]] == [(-2 * CHUNK, 5000)]
    holds(rec, skip, faults)


def test_a_transfer_that_came_back_short_before_frame_0_is_no_loss_of_the_file(ctl):
    """At 192 kHz four transfers pass before frame 0. The first has 500 of its 2048 frames; then the fourth, 2000."""
    skip = numbered(ctl, 192000)
    for at in (500, 3 * CHUNK + 2000):
        faults = [(at, CHUNK - at % CHUNK, "short")]
        ctl.qa.transport.source, ctl.qa.transport.lose = Numbers(), list(faults)
        ctl.capture(0.5)
        rec = ended(ctl)
        assert rec["lost"] == [] and len(holds(rec, skip, faults)) == 96000
        assert [(e["frame"], e["frames"], e["cause"], e["filled"]) for e in rec["lostBefore"]] == [(at - skip, CHUNK - at % CHUNK, "short", False)]


def test_a_transfer_that_came_back_short_across_frame_0_counts_from_there(ctl):
    """Frame 0 is the 6848th of the stream (0.1 s of settling), the 705th of its fourth transfer, which has only 100."""
    numbered(ctl)
    ctl.qa._input_changed_at = now = ctl.qa.clock()
    ctl.qa.clock = lambda: now
    ctl.qa.transport.lose = [(3 * CHUNK + 100, 1948, "short")]
    ctl.capture(0.5)
    rec = ended(ctl)
    assert [(e["frame"], e["frames"]) for e in rec["lost"]] == [(0, 1344)] and [(e["frame"], e["frames"]) for e in rec["lostBefore"]] == [(-604, 604)]
    got = read_numbers(rec["path"])[1]
    assert not (got[:1344] >= 0).any() and np.array_equal(got[1344:], np.arange(1344, 24000) + 6848)


def test_lost_is_in_the_order_of_the_file_and_never_past_its_end(ctl):
    """The queue seen empty as transfer 22 is queued, up to four before it is read: a short transfer 20 comes before it, and
    a recording that ends at transfer 20 does not have it."""
    skip = numbered(ctl)
    faults = [(20 * CHUNK + 500, 1548, "short"), (22 * CHUNK, 700, "dry")]
    ctl.qa.transport.lose = list(faults)
    ctl.capture(2)
    rec = ended(ctl)
    assert [(e["frame"], e["frames"]) for e in rec["lost"]] == [(19 * CHUNK + 500, 1548), (21 * CHUNK, 700)]
    holds(rec, skip, faults)
    ctl.qa.transport.source, ctl.qa.transport.lose = Numbers(), [(20 * CHUNK, 0, "error"), (22 * CHUNK, 700, "dry")]
    ctl.capture(2)
    rec = ended(ctl)
    assert rec["frames"] == 19 * CHUNK and rec["lost"] == []


def test_a_queue_seen_empty_with_nothing_late_after_it_is_said_without_a_number(ctl):
    skip = numbered(ctl)
    ctl.qa.transport.lose = [(20 * CHUNK, 0, "dry")]
    ctl.capture(2)
    rec = ended(ctl)
    e, = rec["lost"]
    assert (e["frame"], e["frames"], e["cause"], e["withinFrames"], e["filled"]) == (19 * CHUNK, None, "stream", 48, False)     # under 1 ms, if any
    assert len(holds(rec, skip)) == 96000


@pytest.mark.parametrize("late, more, first", [(0.0, 0.0, 6848), (0.3, 0.0, 6848), (0.0, 0.02501, 8048)])
def test_started_at_is_when_frame_0_was_taken(ctl, late, more, first):
    """A settling time that is no whole number of transfers: 0.1 s is 4800 frames, so frame 0 is the 6848th of the stream,
    in its fourth transfer; 25 ms more, and it is among the last 144 of that transfer. That the first transfer was noticed
    late changes nothing."""
    numbered(ctl)
    now = ctl.qa.clock()
    ctl.qa._input_changed_at = now + more
    ctl.qa.clock = lambda: now                                                   # (the change of range was just now)
    ctl.qa.transport.arrive = lambda k, t: t + late if k == 0 else t
    opened, real = [], ctl.qa.transport.open_stream

    def open_stream(depth):
        st = real(depth)
        opened.append(time.time() - (time.monotonic() - st.opened))               # when the simulated stream began
        return st
    ctl.qa.transport.open_stream = open_stream
    ctl.capture(0.5)
    rec = ended(ctl)
    assert read_numbers(rec["path"])[1][0] == first
    t0 = dt.datetime.fromisoformat(rec["startedAt"].replace("Z", "+00:00")).timestamp()
    assert t0 == pytest.approx(opened[0] + first / 48000, abs=0.005)


# -- every sample is held to the inputs' limit -------------------------------------------------------------------------------

# 0.5 s is 24000 frames after the 2048 of the lead-in: the last transfer (from frame 24576) is needed up to frame 26048
@pytest.mark.parametrize("where, channel, frame, kept", [
    ("before frame 0", "R", 100, 0), ("in the part cut off the last transfer", "L", 26500, 22528),
    ("in what is drained at the end", "R", 27000, 24000)])
def test_every_sample_is_held_to_the_limit(ctl, where, channel, frame, kept):
    confirm(ctl)
    numbered(ctl, bursts={channel: (frame, 3, 60.0)})
    ctl.qa.set_input_range(42)
    ctl.qa._input_changed_at -= 10.0
    ctl.capture(0.5)
    rec = ended(ctl)
    said = (rec["why"] or "") + (rec.get("warning") or "")
    assert rec["frames"] == kept and f"IN {channel} read 60 V peak" in said and (rec["why"] is None) == (kept == 24000)
    assert ctl.alerts["inputLimit"]["count"] == 1 and ctl.hookup is None and ctl.job.state == "failed" and "60 V peak" in ctl.job.error


def test_a_second_trip_without_a_new_confirmation_is_said_again(ctl):
    confirm(ctl)
    for n, volts in ((1, 60.0), (2, 70.0)):
        ctl.qa.transport.source = Tone(peak=1.0, loud=(0.3, volts))
        ctl.capture(1, range=42)
        rec = ended(ctl)
        assert f"{volts:.0f} V peak" in rec["why"] and ctl.alerts["inputLimit"]["count"] == n
        assert f"{volts:.0f} V peak" in ctl.alerts["inputLimit"]["where"]
        assert sum(f"{volts:.0f} V peak" in e["text"] and e["kind"] == "hookup" for e in ctl.log()) == 1


# -- when something fails ------------------------------------------------------------------------------------------------------

def at_rest(c, range0=6):
    """Nothing left behind: no stream, no job, the range as it was; and a recording can be made."""
    t = c.qa.transport
    assert c.qa._live is None and not t.streaming and c.job.done.is_set() and c.job.state != "running" and c.qa.input_range == range0
    c.qa._input_changed_at -= 10.0
    t.source, t.lose = Numbers(), []
    c.capture(0.5)
    rec = ended(c)
    assert rec["frames"] == 24000 and rec["why"] is None and rec["warning"] is None
    holds(rec, 2048)


@pytest.mark.parametrize("name", ["qa403-app-job", "qa403-live", "qa403-app-capture-writer"])
def test_a_thread_that_cannot_start_leaves_nothing_behind(ctl, monkeypatch, name):
    numbered(ctl)
    real = threading.Thread.start

    def start(self):
        if self.name == name:
            raise RuntimeError("can't start new thread")
        real(self)
    monkeypatch.setattr(threading.Thread, "start", start)
    if name == "qa403-app-job":
        e = refused(ctl.capture, 1, range=18)
        assert e.status == 500 and "can't start new thread" in e.message
        assert "can't start new thread" in ctl.state()["capture"]["why"]
    else:
        ctl.capture(1, range=18)
        assert "can't start new thread" in ended(ctl, 10)["why"]
    rec = ctl.state()["capture"]
    assert rec["done"] and rec["path"] is None and ctl.job.state == "failed" and not list(ctl.session.path.glob("recordings/*.wav"))
    monkeypatch.setattr(threading.Thread, "start", real)
    at_rest(ctl)


@contextlib.contextmanager
def disk_for(size):
    """A disk with room for `size` bytes in a file: a write past it brings what fits, and the next one fails."""
    import resource
    was = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, was[1]))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, was)


def test_a_disk_that_fills_leaves_a_file_with_all_that_fitted(ctl):
    skip = numbered(ctl)
    with disk_for(44 + 8 * 30000 + 3):
        ctl.capture(2)
        rec = ended(ctl)
    assert rec["frames"] == 30000 and "could not be written" in rec["why"] and ctl.job.state == "failed"
    holds(rec, skip)
    at_rest(ctl)


def test_a_disk_that_fills_in_a_run_of_zeros_counts_what_is_there(ctl):
    skip = numbered(ctl)
    faults = [(10 * CHUNK, 30000, "pause"), (12 * CHUNK + 48, 2000, "short")]
    ctl.qa.transport.lose = list(faults)
    with disk_for(44 + 8 * 20000 + 5):
        ctl.capture(2, fill=True)
        rec = ended(ctl)
    assert rec["frames"] == 20000 and "could not be written" in rec["why"]
    assert [(e["frame"], e["frames"]) for e in rec["lost"]] == [(9 * CHUNK, 20000 - 9 * CHUNK)]     # nothing of what isn't there
    holds(rec, skip, faults)
    at_rest(ctl)


def test_a_header_that_cannot_be_written_leaves_the_file_as_its_header_says(tmp_path, monkeypatch):
    import os

    from app.capture import WavFile
    f, real, left = WavFile(tmp_path / "x.wav", 48000), os.pwrite, [2]

    def pwrite(*a):
        left[0] -= 1
        if left[0] < 0:
            raise OSError(28, "No space left on device")
        return real(*a)
    monkeypatch.setattr(os, "pwrite", pwrite)
    one = np.ones((100, 2), "<f4").tobytes()
    f.write(one)
    f.write(one)
    with pytest.raises(OSError):
        f.write(one)
    f.close()
    assert f.frames == 200 and len(wav(tmp_path / "x.wav")[1]) == 200 and f._f.closed
    # and where it can be written again at the close, it says all that is there
    left[0] = 1
    g = WavFile(tmp_path / "y.wav", 48000)
    g.write(one)
    with pytest.raises(OSError):
        g.write(one)
    left[0] = 9
    g.close()
    assert g.frames == 200 and len(wav(tmp_path / "y.wav")[1]) == 200


def test_a_header_written_in_parts_is_written_whole(tmp_path, monkeypatch):
    """The disk takes only 8 bytes of the header at a time, the length at its start alone: the rest follows, or the write
    failed and the header is put right at the close."""
    import os

    from app.capture import WavFile
    real, fails = os.pwrite, []

    def pwrite(fd, data, at):
        if fails and at:
            raise OSError(28, "No space left on device")
        return real(fd, bytes(data)[:8], at)
    f, one = WavFile(tmp_path / "x.wav", 48000), np.ones((100, 2), "<f4").tobytes()
    f.write(one)
    monkeypatch.setattr(os, "pwrite", pwrite)
    f.write(one)
    f.close()
    assert f.frames == 200 and len(wav(tmp_path / "x.wav")[1]) == 200
    f = WavFile(tmp_path / "y.wav", 48000)
    f.write(one)
    fails.append(1)
    with pytest.raises(OSError):
        f.write(one)
    assert f.frames == 100
    fails.clear()
    f.close()
    assert f.frames == 200 and len(wav(tmp_path / "y.wav")[1]) == 200


def test_an_entry_is_said_once_its_zeros_are_in_the_file(ctl, monkeypatch):
    """The disk stalls as the zeros of a short transfer are written: Stop answers with no more than the file holds."""
    from app import capture as CP
    skip, gate, real, at = numbered(ctl), threading.Event(), CP.WavFile.write, []

    def write(self, data):
        if not any(data):
            at.append(self.frames)
            gate.wait(30)
        real(self, data)
    monkeypatch.setattr(CP.WavFile, "write", write)
    ctl.SHUTDOWN_WAIT_S = 0.3
    faults = [(20 * CHUNK + 500, 1548, "short")]
    ctl.qa.transport.lose = list(faults)
    try:
        ctl.capture(2)
        assert until(lambda: at)
        out = ctl.capture_stop()
        assert out["done"] is False and out["frames"] == at[0] == 19 * CHUNK + 500 and out["lost"] == []
        assert len(wav(out["path"])[1]) == out["frames"]
    finally:
        gate.set()
    rec = ended(ctl)
    assert [(e["frame"], e["frames"]) for e in rec["lost"]] == [(19 * CHUNK + 500, 1548)] and rec["frames"] > out["frames"]
    holds(rec, skip, faults)


def test_a_file_that_someone_else_made_is_left_alone(ctl):
    """Another program takes the name just before the recording opens its file."""
    from pathlib import Path
    numbered(ctl)
    real, theirs = ctl.qa.set_input_range, b"someone else's file"

    def set_input_range(dbv):
        path = Path(ctl.job.capture_of["path"])
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(theirs)
        return real(dbv)
    ctl.qa.set_input_range = set_input_range
    ctl.capture(0.5)
    rec = ended(ctl)
    assert rec["path"] is None and "exists" in rec["why"] and ctl.job.state == "failed"
    assert Path(ctl.job.capture_of["path"]).read_bytes() == theirs
    del ctl.qa.set_input_range
    at_rest(ctl)


def test_two_recordings_of_continuous_mode_in_one_second_are_two_files(ctl, monkeypatch):
    import types

    from app import controller as CT

    class Still(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 24, 12, 0, 0, tzinfo=tz)
    numbered(ctl)
    ctl.qa.transport.realtime = True
    ctl.live_start("noise")
    assert until(lambda: ctl.live_latest(0) is not None)
    monkeypatch.setattr(CT, "_dt", types.SimpleNamespace(**dict(vars(dt), datetime=Still)))
    paths, held = [], []
    for _ in range(2):
        ctl.live_record(0.5)
        assert until(lambda: ctl.live.recording()["done"], 10)
        paths.append(ctl.live.recording()["path"])
        held.append(open(paths[0], "rb").read())
    assert paths[0] != paths[1] and held[0] == held[1] and [len(wav(p)[1]) for p in paths] == [24000, 24000]


def test_fill_is_true_or_false(ctl):
    e = refused(ctl.capture, 1, fill="yes")
    assert (e.status, e.code) == (400, "bad_request") and "fill" in e.message and ctl.job is None


def stalled(monkeypatch, at=5):
    """The writer held up at its `at`th transfer, until the event is set."""
    from app import capture as CP
    gate, real, calls = threading.Event(), CP.Recorder._volts, []

    def volts(self, *a):
        calls.append(1)
        if len(calls) == at:
            gate.wait(30)
        return real(self, *a)
    monkeypatch.setattr(CP.Recorder, "_volts", volts)
    return gate


def test_stop_says_that_the_file_is_not_yet_closed(ctl, monkeypatch):
    numbered(ctl)
    gate = stalled(monkeypatch)
    ctl.SHUTDOWN_WAIT_S = 0.5
    ctl.qa.transport.realtime = True
    try:
        ctl.capture(60, range=18)
        assert until(lambda: ctl.state()["capture"]["frames"] > 3 * CHUNK)
        time.sleep(0.3)
        out = ctl.capture_stop()
        assert out["done"] is False and out["closing"] is True and ctl.state()["capture"]["closing"] is True
        assert "writing" in ctl.state()["job"]["progress"]["message"]
        # the analyzer waits for no disk: its stream is closed and its range is back
        assert until(lambda: ctl.qa.input_range == 6, 5) and not ctl.qa.transport.streaming and ctl.qa._live is None
        assert len(wav(out["path"])[1]) == out["frames"]                          # and the file can be read as it is
    finally:
        gate.set()
    rec = ended(ctl)
    assert rec["closing"] is False and rec["why"] == "Stopped" and rec["frames"] > out["frames"]


def test_quitting_with_the_writer_held_up_leaves_a_file_that_can_be_read(tmp_path, monkeypatch):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Quit")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    skip = numbered(c)
    c.SHUTDOWN_WAIT_S = 0.5
    gate = stalled(monkeypatch)
    try:
        c.capture(5)
        assert until(lambda: c.state()["capture"]["frames"] == 4 * CHUNK)
        path, t0 = c.state()["capture"]["path"], time.monotonic()
        c.shutdown()
        assert time.monotonic() - t0 < 5
        assert np.array_equal(read_numbers(path)[1], np.arange(4 * CHUNK) + skip)
        assert any("still being written" in e["text"] and path in e["text"] for e in c.log())
    finally:
        gate.set()
        c.job.done.wait(20)


@pytest.mark.parametrize("what", ["range", "stop"])
def test_an_analyzer_that_cannot_be_put_back_is_taken_as_not_connected(ctl, what):
    confirm(ctl)
    numbered(ctl)
    t = ctl.qa.transport
    real, on = t.write_register, []

    def write(reg, value):
        if (what == "range" and on and reg == P.REG_INPUT_RANGE) or (what == "stop" and on and (reg, value) == (P.REG_STREAM, P.STREAM_STOP)):
            raise TransferError(f"register {reg} write failed: a pipe error")
        if reg == P.REG_STREAM and value == P.STREAM_START:
            on.append(1)
        real(reg, value)
    t.write_register = write
    ctl.capture(0.5, range=18)
    rec = ended(ctl)
    words = {"range": "input range couldn't be put back", "stop": "stream couldn't be stopped"}[what]
    assert rec["frames"] == 24000 and rec["why"] is None and words in rec["warning"] and "a pipe error" in rec["warning"]
    assert ctl.job.state == "failed" and words in ctl.job.error and ctl.state()["error"]
    assert not ctl.status()["connected"] and ctl.hookup is None and refused(ctl.capture, 1).code == "not_connected"
    assert any(words in e["text"] for e in ctl.log())
    ctl.connect()
    numbered(ctl)
    at_rest(ctl)


def test_a_recording_that_fails_plays_nothing_to_recover(ctl):
    """The short silent block that ends a tone that failed is not needed where nothing played."""
    numbered(ctl)
    ctl.qa.transport.lose = [(20 * CHUNK, 0, "error")]
    ctl.capture(2)
    ended(ctl)
    assert ctl.qa.transport.streams == 1
    at_rest(ctl)


# -- the transport's part: when a transfer came, and a stop that failed ------------------------------------------------------------

def usb_stream(stop_fails=False):
    """The real transport's stream (qa403.transport._UsbStream) over a stand-in for libusb that completes a transfer when
    told to: (stream, complete(endpoint), done with)."""
    import collections
    import types

    from qa403.transport import _UsbStream
    waiting, due = collections.deque(), collections.deque()

    class Transfer:
        def setBulk(self, ep, buf, callback, user_data, timeout):
            self.ep, self.cb, self.idx, self.status = ep, callback, user_data, 0

        def submit(self):
            waiting.append(self)

        def cancel(self):
            self.status = 3
            due.append(self)

        getEndpoint = lambda self: self.ep  # noqa: E731
        getUserData = lambda self: self.idx  # noqa: E731
        getStatus = lambda self: self.status  # noqa: E731
        getBuffer = lambda self: bytes(P.CHUNK_BYTES)  # noqa: E731
        getActualLength = lambda self: P.CHUNK_BYTES  # noqa: E731
        isSubmitted = lambda self: self in waiting  # noqa: E731

    def events(_timeout):
        if due:
            tr = due.popleft()
            waiting.remove(tr)
            tr.cb(tr)
        else:
            time.sleep(0.001)

    def write_register(reg, value):
        if stop_fails and (reg, value) == (P.REG_STREAM, P.STREAM_STOP):
            raise TransferError("register 8 write failed: a pipe error")
    usb1 = types.SimpleNamespace(TRANSFER_COMPLETED=0, TRANSFER_CANCELLED=3, TRANSFER_NO_DEVICE=5, USBError=OSError)
    t = types.SimpleNamespace(_usb1=usb1, _handle=lambda: types.SimpleNamespace(getTransfer=Transfer), _io=threading.RLock(),
                              _ctx=types.SimpleNamespace(handleEventsTimeout=events), continuous=False, _gone=lambda: False,
                              write_register=write_register)
    return _UsbStream(t, 5), lambda ep: due.append(next(x for x in waiting if x.ep == ep and x not in due))


def test_a_transfer_is_timed_as_it_completes_not_as_it_is_read():
    st, complete = usb_stream()
    st.put(bytes(P.CHUNK_BYTES))
    st.put(bytes(P.CHUNK_BYTES))
    t0 = time.monotonic()
    complete(P.EP_DATA_OUT), complete(P.EP_DATA_IN)
    time.sleep(0.2)
    complete(P.EP_DATA_OUT), complete(P.EP_DATA_IN)
    time.sleep(0.2)
    st.get()
    first = st.arrived
    st.get()
    assert first - t0 < 0.1 and 0.15 < st.arrived - first < 0.3 and time.monotonic() - st.arrived > 0.15
    st.close()
    assert st.stop_failed is None


def test_a_stop_that_cannot_be_written_is_told():
    st, _complete = usb_stream(stop_fails=True)
    st.close()
    assert "a pipe error" in st.stop_failed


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
    # at most: the update in hand as it is asked for (1.2 s, which holds the lock it waits for); the limit of 3.31 s, twice
    # the second asked for, the 1 s set above, and 0.31 s for the first block (8192 + 2048 frames, and 0.1 s of settling);
    # the update in hand as that is up (1.2 s, for the lock again): 5.7 s, and a second for a busy computer
    assert 2.5 < time.monotonic() - t0 < 6.7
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


def test_live_record_on_a_disk_that_fills_ends_and_says_why(ctl):
    numbered(ctl)
    ctl.qa.transport.realtime = True
    ctl.live_start("noise")
    assert until(lambda: ctl.live_latest(0) is not None)
    with disk_for(44 + 8 * 20000 + 3):
        ctl.live_record(2)
        assert until(lambda: ctl.live.recording()["done"], 10), ctl.live.recording()
    rec = ctl.state()["live"]["recording"]
    assert "could not be written" in rec["why"] and len(wav(rec["path"])[1]) == 20000 and rec["seconds"] == 0.42
    assert ctl.live.error is None and ctl.live.public()["running"]               # continuous mode itself goes on
    ctl.live_record(0.5)
    assert until(lambda: ctl.live.recording()["done"], 10) and ctl.live.recording()["why"] is None


def test_live_record_waits_for_blocks_that_take_long_to_fill(ctl, monkeypatch):
    """A block of 65536 frames takes 1.37 s to fill, longer than twice the 0.5 s asked for (and the 0.1 s allowed here for
    the usual 10 s): the time limit takes the first block's length and the settling time in."""
    from app.controller import LiveBench
    monkeypatch.setattr(LiveBench, "RECORD_EXTRA_S", 0.1)
    ctl.patch_settings({"noise": {"fft": 65536, "avg": 1, "liveHop": "Every block"}})
    ctl.qa.transport.realtime = True
    ctl.live_start("noise")
    ctl.live_record(0.5)                                                          # (before the first block)
    assert until(lambda: ctl.live.recording()["done"], 8)
    rec = ctl.live.recording()
    assert (rec["seconds"], rec["why"], rec["pieces"]) == (0.5, None, 1)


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
    ctl.qa.transport.lose = [(9 * CHUNK, 2400, "pause")]
    assert CL.main(["capture", "0.5", "--range", "6", "--wait"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["done"] and got["seconds"] == 0.5 and got["inputRange"] == 6 and [e["filled"] for e in got["lost"]] == [False]
    ctl.qa.transport.lose = [(9 * CHUNK, 2400, "pause")]
    assert CL.main(["capture", "0.5", "--range", "6", "--fill", "--wait"]) == 0
    assert [e["filled"] for e in json.loads(capsys.readouterr().out)["lost"]] == [True]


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
    st["capture"].update(lost=[], why="the file could not be written (No space left on device)", seconds=0.9, of=2.5)
    assert "The recording ended early (2.5 s requested): the file could not be written (No space left on device)." in words(draw(app, "return QA.pages.banners();", st))
    assert rec["done"]
    st["capture"].update(why=None, seconds=2.5, warning="The input range couldn't be put back: a pipe error.")
    assert "The input range couldn't be put back: a pipe error." in words(draw(app, "return QA.pages.banners();", st))
    st["capture"].update(warning=None, lost=[{"frame": 5, "frames": 100, "cause": "short"}, {"frame": 900, "frames": None, "cause": "stream"}])
    assert "Frames are missing in 1 place. Frames may be missing in 1 more place." in words(draw(app, "return QA.pages.banners();", st))
    st["capture"].update(lost=[{"frame": 5, "frames": 100, "cause": "stream", "estimated": True, "filled": False}])     # (or only late)
    assert ".wav. Frames may be missing in 1 place." in words(draw(app, "return QA.pages.banners();", st))
