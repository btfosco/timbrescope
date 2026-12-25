"""A listening run keeps up with the analyzer, and where frames are lost all the same it says where and how many (issue #10).

Two simulations: the modelled device of tests/late_analyzer.py, which loses what falls due while the computer is late (an
assumption about the real unit), and the simulated analyzer (qa403.fake), told to lose frames at a place. The expected
values are written out from the arithmetic: at 192 kHz a transfer is 2048 frames, 10.7 ms, and a block of the run 8192."""
import contextlib
import json
import sys
import threading
import time

import numpy as np
import pytest

from app import engine as E
from app import pop as POP
from app import settings as ST
from app.controller import Controller
from app.store import Store
from qa403 import QA403, live as LV
from qa403 import protocol as P
from qa403 import signals
from qa403 import transport as T
from qa403.fake import FakeAnalyzer
from tests import late_analyzer as LA

CHUNK, FS = 2048, 192000
REST = 0.0085                        # volts: what an idle input rests at


@pytest.fixture(autouse=True)
def no_settling(monkeypatch):
    monkeypatch.setattr(POP, "_settle", lambda ctx: {"waitedS": 0.0, "settled": True, "capped": False})


def settings(seconds=2.0, rng=42):
    return ST.validate_patch(ST.defaults(), {"pop": {"duration": seconds, "range": rng}})


def late(seconds=2.0, reader=(), whole=False, consumer=(), beside=(), monkeypatch=None):
    """A run over the modelled device: (its Raw, the frames' numbers, the device). reader: {transfer: seconds late};
    consumer: {block: seconds late}, before the block is asked for; beside: functions of a stop event, each in a thread."""
    qa, devices = LA.analyzer(FS, reader, whole)
    todo, n, real = dict(consumer), [0], LV.LiveSession.next_block

    def next_block(self, *a, **k):
        hold = todo.pop(n[0], None)
        n[0] += 1
        if hold:
            time.sleep(hold)
        return real(self, *a, **k)
    if consumer:
        monkeypatch.setattr(LV.LiveSession, "next_block", next_block)
    stop = threading.Event()
    threads = [threading.Thread(target=f, args=(stop,), daemon=True) for f in beside]
    [t.start() for t in threads]
    try:
        raw = POP.acquire(E.Ctx(qa, settings(seconds)))
    finally:
        stop.set()
        [t.join() for t in threads]
    return raw, LA.numbers(qa, raw.arrays["L"], raw.arrays["R"]), devices[-1]


def nothing_missing(raw, k):
    assert LA.gaps(k) == [] and int(raw.arrays["lost"]) == 0
    assert (raw.meta["lost"], raw.meta["losses"], raw.meta["lostFrames"]) == (0, [], 0)


def told(seconds=2.0, lose=(), rate=FS, thumps=(), rng=42, arrive=None, **kw):
    """A run on the simulated analyzer, unpaced, told to lose frames: (its Raw, its results)."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, **kw)
    qa = QA403(fake, relock_s=0, sample_rate=rate)
    qa.connect()
    qa.set_input_range(rng)
    qa.settle_s = 0.0
    fake.lose, fake.thumps, fake.arrive = list(lose), list(thumps), arrive
    s = settings(seconds, rng)
    raw = POP.acquire(E.Ctx(qa, s))
    return raw, POP.analyse(raw, s)


SKIP = signals.lead_frames(FS)       # 8192: the frames a stream passes before frame 0 at 192 kHz


# -- nothing is lost where the app can help it ------------------------------------------------------------------------------

def test_a_reader_of_the_blocks_held_up_for_a_second_loses_nothing(monkeypatch):
    raw, k, dev = late(consumer={5: 1.0}, monkeypatch=monkeypatch)
    nothing_missing(raw, k)
    assert len(k) == 47 * 8192 and dev.lost == []                  # 2 s: 46.9 blocks


def test_the_thread_that_reads_held_up_for_half_a_second_loses_nothing():
    raw, k, dev = late(reader={60: 0.5})
    nothing_missing(raw, k)
    assert dev.lost == [] and raw.meta["behindMs"] > 400


def test_the_whole_program_stopped_for_a_quarter_second_loses_nothing():
    raw, k, dev = late(reader={60: 0.251}, whole=True)
    nothing_missing(raw, k)
    assert dev.lost == []


def test_with_the_old_queue_a_stop_of_the_whole_program_is_told_with_its_place_and_length(monkeypatch):
    """0.2 s queued ahead: a stop of 0.4 s leaves the device without a transfer for about 0.2 s, some 38000 frames."""
    monkeypatch.setattr(POP, "AHEAD_S", T.STREAM_QUEUE_S, raising=False)
    raw, k, dev = late(reader={60: 0.4}, whole=True)
    assert sum(n for _, n in dev.lost) > 30000
    losses = raw.meta["losses"]
    assert raw.meta["lost"] == len(losses) >= 1 and all(e["estimated"] and not e["filled"] for e in losses)
    place, n = max(LA.gaps(k), key=lambda g: g[1])
    e = max(losses, key=lambda e: e["frames"] or 0)
    assert abs(e["frames"] - n) <= e["withinFrames"] + FS // 1000 and abs(e["frame"] - place) <= e["placeWithinFrames"]
    assert raw.meta["lostFrames"] == sum(e["frames"] or 0 for e in losses)
    assert not (k == 0).any()                                      # the audio is left as it came


def test_a_thread_of_plain_python_beside_the_run_loses_nothing():
    def spin(stop):
        x = 0
        while not stop.is_set():
            for i in range(20000):
                x += i * i
    was = sys.getswitchinterval()
    raw, k, dev = late(4.0, beside=[spin])
    nothing_missing(raw, k)
    assert dev.lost == [] and sys.getswitchinterval() == was


def test_a_block_that_takes_long_to_make_does_not_hold_the_stream_up(monkeypatch):
    """Any session that only listens, with the usual 0.2 s queued: the reading is not in the thread that makes the volts."""
    qa, devices = LA.analyzer()
    real, todo, by = P.adc_to_volts, [0.6], set()

    def slow(*a, **k):
        by.add(threading.current_thread().name)
        if todo:
            time.sleep(todo.pop())
        return real(*a, **k)
    monkeypatch.setattr(P, "adc_to_volts", slow)
    with qa.live(block=8192, queue_blocks=64) as live:
        got = [live.next_block() for _ in range(24)]
    assert devices[0].lost == [] and live.stats.dropped == 0 and "qa403-live" not in by
    assert [b.index for b in got] == list(range(24))
    k = np.concatenate([LA.numbers(qa, b.left, b.right) for b in got])
    assert LA.gaps(k) == [] and k[0] == SKIP


def test_blocks_after_the_last_one_wanted_are_no_loss(monkeypatch):
    real = LV.LiveSession.stop

    def stop(self, *a, **k):
        time.sleep(0.5)
        return real(self, *a, **k)
    monkeypatch.setattr(LV.LiveSession, "stop", stop)
    raw, k, _dev = late()
    nothing_missing(raw, k)


def test_a_queue_that_reaches_its_limit_is_a_counted_loss(monkeypatch):
    """Room for 10 transfers behind the 8 blocks (32 transfers): held up for a second, some 94 come, so about 50 are left
    out. Silence stands in their place, and time in the recording stays true."""
    monkeypatch.setattr(LV, "QUEUE_BYTES", 10 * P.CHUNK_BYTES, raising=False)
    raw, k, dev = late(consumer={5: 1.0}, monkeypatch=monkeypatch)
    assert dev.lost == [] and raw.meta["lost"] == len(raw.meta["losses"]) == int(raw.arrays["lost"]) >= 1
    want = np.arange(SKIP, SKIP + len(k))
    for e in raw.meta["losses"]:
        assert (e["cause"], e["estimated"], e["filled"], e["withinFrames"], e["placeWithinFrames"]) == ("writer", False, True, 0, 0)
        want[e["frame"]:e["frame"] + e["frames"]] = 0
    assert raw.meta["lostFrames"] == int((want == 0).sum()) > 30 * CHUNK and np.array_equal(k, want)


# -- what is lost all the same is said, at its place ---------------------------------------------------------------------------

def test_frames_lost_in_the_analyzer_are_one_entry_and_a_number():
    raw, r = told(lose=[(100 * CHUNK + 777, 9216, "pause")])
    e, = raw.meta["losses"]
    assert (e["frame"], e["frames"], e["cause"], e["estimated"], e["filled"]) == (100 * CHUNK - SKIP, 9216, "stream", True, False)
    assert set(e) == {"frame", "frames", "cause", "estimated", "filled", "withinFrames", "placeWithinFrames"}
    assert 0 < e["withinFrames"] <= 20 and e["placeWithinFrames"] == CHUNK
    assert int(raw.arrays["lost"]) == raw.meta["lost"] == r["lost"] == 1 and isinstance(r["lost"], int)
    assert r["losses"] == [e] and r["lostFrames"] == raw.meta["lostFrames"] == 9216
    assert r["behindMs"] == raw.meta["behindMs"] == pytest.approx(48.0, abs=0.1)     # 9216 / 192000 s


def test_a_short_transfer_is_filled_and_what_follows_is_at_its_time():
    """Transfer 50 brings 500 of its 2048 frames. A thump at 1.5 s of the stream is 1.4573 s into the recording: 8192
    frames, 42.7 ms, pass before frame 0."""
    raw, r = told(lose=[(50 * CHUNK + 500, 1548, "short")], thumps=[(int(1.5 * FS), 0.5, 0.01)])
    e, = raw.meta["losses"]
    assert e == {"frame": 50 * CHUNK + 500 - SKIP, "frames": 1548, "cause": "short", "estimated": False, "filled": True,
                 "withinFrames": 0, "placeWithinFrames": 0}
    a = e["frame"]
    for c in "LR":
        x = raw.arrays[c]
        assert not x[a:a + 1548].any() and x[a - 9:a].any() and x[a + 1548:a + 1557].any()
    L = r["channels"]["L"]
    assert L["found"] and L["peakV"] == pytest.approx(0.5, rel=0.02) and L["atS"] == pytest.approx(1.5 - SKIP / FS, abs=2e-4)
    assert (r["lost"], r["lostFrames"]) == (1, 1548)


def test_a_loss_after_the_last_frame_wanted_does_not_count():
    # 47 blocks are wanted, 385024 frames after the 8192 of the lead-in: up to transfer 192
    raw, r = told(lose=[(196 * CHUNK, 9216, "pause"), (197 * CHUNK + 5, 100, "short")])
    assert raw.meta["losses"] == [] and r["lost"] == 0 and len(raw.arrays["L"]) == 47 * 8192


def test_a_queue_seen_empty_with_nothing_late_is_an_entry_without_a_number():
    raw, r = told(lose=[(100 * CHUNK, 0, "dry")])
    e, = raw.meta["losses"]
    assert (e["frame"], e["frames"], e["cause"], e["estimated"]) == (100 * CHUNK - SKIP, None, "stream", True)
    assert r["lost"] == 1 and r["lostFrames"] == 0 and any("may be missing" in c["text"] for c in r["checks"])


@pytest.mark.parametrize("whole", [False, True])
def test_how_far_the_app_fell_behind_is_always_there(whole):
    raw, k, _dev = late(reader={60: 0.15}, whole=whole)
    nothing_missing(raw, k)
    assert 130 <= raw.meta["behindMs"] < 1000                      # 150 ms, less a transfer of 10.7 ms; more on a busy computer
    raw, r = told()
    assert r["behindMs"] == raw.meta["behindMs"] == 0.0 and r["lost"] == r["lostFrames"] == 0 and r["losses"] == []


def test_a_run_reports_its_progress_at_most_four_times_a_second():
    qa, _ = LA.analyzer()
    said = []
    t0 = time.monotonic()
    POP.acquire(E.Ctx(qa, settings(), progress=lambda k, n, msg: said.append(msg)))
    took = time.monotonic() - t0
    heard = [m for m in said if m.startswith("Listening, ")]       # (after "Listening: switch the device now")
    assert 3 <= len(heard) <= 4 * took


# -- the analysis leaves silence that was put in out ------------------------------------------------------------------------

def recording(seconds=4.0, filled=(), thump=None, hum=0.0, **meta):
    """A run's Raw at 48 kHz of inputs resting at 8.5 mV with 2 uV of noise: `filled` [(s, s)] replaced by zeros."""
    fs, n = 48000, int(48000 * seconds)
    rng, t = np.random.default_rng(5), np.arange(n) / fs
    x = REST + 2e-6 * rng.standard_normal(n) + hum * np.sin(2 * np.pi * 50 * t)
    if thump:
        at = int(thump[0] * fs)
        x[at:] += thump[1] * np.exp(-(t[at:] - thump[0]) / 0.02)
    losses = []
    for a, s in filled:
        a, m = int(a * fs), int(s * fs)
        x[a:a + m] = 0.0
        losses.append({"frame": a, "frames": m, "cause": "short", "estimated": False, "filled": True, "withinFrames": 0, "placeWithinFrames": 0})
    m = {"input_range": 0, "overloaded": False, "cancelled": False, "asked": seconds, "load_ohms": 0.0}
    if filled:
        m.update(lost=len(losses), losses=losses, lostFrames=sum(e["frames"] for e in losses), behindMs=0.0)
    return E.Raw("pop", fs, {"lost": len(losses), "L": x.astype(np.float32), "R": x.astype(np.float32)}, dict(m, **meta))


@pytest.mark.parametrize("filled", [[(1.0, 0.3)], [(0.0, 0.3)], [(3.7, 0.3)], [(0.1 + 0.2 * k, 0.01) for k in range(19)]])
def test_silence_put_in_is_no_pop_and_not_the_quietest_stretch(filled):
    clean = POP.analyse(recording(), ST.defaults())["channels"]["L"]
    L = POP.analyse(recording(filled=filled), ST.defaults())["channels"]["L"]
    assert not clean["found"] and not L["found"]
    assert L["quietRms"] == pytest.approx(2e-6, rel=0.05) and L["restV"] == pytest.approx(REST, abs=1e-6)
    assert abs(L["peakV"]) < 2e-5 and abs(L["truePeakV"]) < 2e-5 and L["peakAV"] < 2e-5


def test_the_edges_of_silence_in_hum_are_no_pop():
    """50 Hz of 1 mV: cut off at its crest, the step into silence is a click of 1 mV, which the A-weighting lets through
    and the hum itself does not (-30 dB at 50 Hz, 32 uV)."""
    L = POP.analyse(recording(filled=[(1.005, 0.3)], hum=1e-3), ST.defaults())["channels"]["L"]
    clean = POP.analyse(recording(hum=1e-3), ST.defaults())["channels"]["L"]
    assert L["found"] == clean["found"] is False
    assert L["peakAV"] == pytest.approx(clean["peakAV"], rel=0.25) and abs(L["peakV"]) == pytest.approx(1e-3, rel=0.05)
    assert L["restV"] == pytest.approx(REST, abs=4e-5)


def test_a_pop_beside_silence_is_still_found():
    L = POP.analyse(recording(filled=[(1.0, 0.3)], thump=(2.0, 0.05)), ST.defaults())["channels"]["L"]
    assert L["found"] and L["peakV"] == pytest.approx(0.05, rel=0.01) and L["atS"] == pytest.approx(2.0, abs=1e-3)


# -- what the person reads ------------------------------------------------------------------------------------------------------

def warned(raw, s=None):
    r = POP.analyse(raw, s or ST.defaults())
    return [c for c in r["checks"] if "missing" in c["text"]]


def entry(frame, frames, estimated=False, within=0, around=0, cause=None):
    return {"frame": frame, "frames": frames, "cause": cause or ("stream" if estimated else "short"), "estimated": estimated,
            "filled": not estimated, "withinFrames": within, "placeWithinFrames": around}


AGAIN = " Listen again with less running on the computer."


@pytest.mark.parametrize("losses, text", [
    ([entry(96000, 4608)], "Part of the recording is missing: 96 ms, 2.00 s in. A pop there was missed." + AGAIN),
    ([entry(48000, 2400), entry(96000, 57600)],
     "Part of the recording is missing: 1.25 s at 2 places, the first 1.00 s in. A pop there was missed." + AGAIN),
    ([entry(96000, 2304, True, 5, 2048)],
     "Part of the recording may be missing: 48 ms, 2.00 s in. A pop there may have been missed, and times after 2.00 s may be "
     "about 48 ms too early." + AGAIN),
    ([entry(48000, 2304), entry(96000, 2304, True, 5, 2048)],
     "Part of the recording is missing: 96 ms at 2 places, the first 1.00 s in. A pop there may have been missed, and times "
     "after 2.00 s may be about 48 ms too early." + AGAIN),
    ([entry(96000, None, True, None, 200000, "unsettled")],
     "Part of the recording may be missing: an unknown length, 2.00 s in. A pop there may have been missed, and times after "
     "2.00 s may be too early." + AGAIN),
])
def test_the_warning_says_what_was_lost_what_it_means_and_what_to_do(losses, text):
    raw = recording()
    raw.meta.update(lost=len(losses), losses=losses, lostFrames=sum(e["frames"] or 0 for e in losses), behindMs=1.0)
    c, = warned(raw)
    assert c == {"level": "warn", "text": text}


def test_a_run_saved_by_an_earlier_version_reads_as_it_did():
    """A bare number among the arrays, as every version up to 0.63.0 saved it, and nothing about it shown."""
    old = recording(thump=(2.0, 0.05))
    none = POP.analyse(old, ST.defaults())
    old.arrays["lost"] = np.asarray(3)
    r = POP.analyse(old, ST.defaults())
    assert r == none and not {"lost", "losses", "lostFrames", "behindMs"} & set(r) and warned(old) == []


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Listen")
    c.connect()
    c.patch_settings({"pop": {"duration": 2.0, "range": 42}, "analyzer": {"settle": 0.1}})
    yield c
    c.shutdown()


@pytest.mark.parametrize("how, head", [("short", "Part of the recording is missing: 21 ms, "), ("pause", "Part of the recording may be missing: 21 ms, ")])
def test_through_the_app_the_loss_is_on_the_results_page_and_in_the_saved_run(ctl, how, head):
    ctl.qa.transport.lose = [(20 * CHUNK + 1048, 1000, how)]        # 1000 frames at 48 kHz: 20.8 ms
    j = ctl.wait_job(ctl.run("pop")["id"], 60)
    assert j["state"] == "done", j
    got = ctl.results("pop")
    r = got["results"]
    assert r["lost"] == 1 and r["lostFrames"] == 1000 and r["losses"][0]["cause"] == {"short": "short", "pause": "stream"}[how]
    n, = [n for n in got["present"]["notices"] if n["cause"] == "pop.lost"]
    assert n["level"] == "warn" and n["text"].startswith(head) and n["text"].endswith(AGAIN) and len(n["text"]) <= 160
    rid = j["runIds"][-1]
    folder = next(p for p in ctl.session.path.rglob("*.npz") if rid in str(p))
    with np.load(folder) as z:
        assert int(z["lost"]) == 1
    again = ctl.open_run(rid)["results"]
    assert (again["lost"], again["losses"], again["lostFrames"], again["behindMs"]) == (1, r["losses"], 1000, r["behindMs"])
    json.dumps(again)


def test_a_run_that_lost_nothing_has_no_warning(ctl):
    ctl.wait_job(ctl.run("pop")["id"], 60)
    got = ctl.results("pop")
    assert (got["results"]["lost"], got["results"]["losses"]) == (0, []) and not any(n["cause"] == "pop.lost" for n in got["present"]["notices"])


# -- how the stream is opened, and by whom it may be asked for more ----------------------------------------------------------------

def opened(qa):
    """How each continuous stream is opened from here on."""
    seen, real = [], qa.transport.open_stream
    qa.transport.open_stream = lambda *a, **k: (seen.append((a, k)), real(*a, **k))[1]
    return seen


@pytest.mark.parametrize("fs, usual, more", [(48000, 5, 19), (96000, 10, 38), (192000, 19, 75)])
def test_only_the_listening_run_queues_more_with_the_analyzer(fs, usual, more):
    qa = QA403(FakeAnalyzer(), relock_s=0, sample_rate=fs)
    qa.connect()
    seen = opened(qa)
    with qa.live(block=8192) as live:
        live.next_block()
    POP.acquire(E.Ctx(qa, settings()))
    # 0.2 s and 0.8 s of transfers of 2048 frames; the usual stream is opened with exactly what it was opened with before
    assert seen == [((usual,), {}), ((more, 0.8), {})]


def test_more_ahead_and_every_block_are_for_a_session_that_plays_nothing():
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}), relock_s=0)
    qa.connect()
    qa.arm(0.0)
    tone, wave = dict(tone_hz=1000.0, tone_dbv=-20.0), dict(waveform=(np.zeros(4800) + 0.01, np.zeros(4800)))
    for plays in (tone, wave):
        with pytest.raises(ValueError, match="0.8 s late"):
            qa.live(block=8192, ahead_s=0.8, **plays)
        with pytest.raises(ValueError, match="plays nothing"):
            qa.live(block=8192, keep_when_full=True, **plays)
        assert qa._live is None
    with pytest.raises(ValueError):
        qa.live(block=8192, ahead_s=0.1)                            # less than every stream has
    for kw in (dict(ahead_s=0.8), dict(keep_when_full=True)):
        with qa.live(block=8192, **kw) as live:
            with pytest.raises(ValueError, match="plays nothing"):
                live.set_tone(1000.0, -20.0)
    with qa.live(block=8192, keep_when_full=True) as live:
        with pytest.raises(ValueError, match="one stream"):
            live.set_input_range(6)


def test_the_transport_waits_longer_where_more_is_queued():
    """A transfer waits for all those before it: 1 s of patience with 0.2 s queued is 1.6 s with 0.8 s."""
    for ahead, ms in ((T.STREAM_QUEUE_S, 1000), (0.8, 1600)):
        qa, devices = LA.analyzer()
        with qa.live(block=8192, ahead_s=ahead) as live:
            assert live.next_block() is not None
        assert devices[0].timeouts == {ms} and live.error is None


def test_a_tone_set_on_a_session_that_listened_plays_in_a_new_stream():
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}), relock_s=0, settle_s=0.0)
    qa.connect()
    qa.set_input_range(6)
    qa.arm(0.0)
    qa.transport.keep_stream_out = True
    with qa.live(block=4096, wait_when_full=True) as live:
        first = live.next_block()
        f = live.set_tone(1000.0, -20.0, "L")
        got = next(b for b in iter(live.next_block, None) if b.tone_hz and b.settled)
    assert first.tone_hz is None and got.tone_hz == f and got.segment == 2
    assert np.sqrt(np.mean(got.left ** 2)) == pytest.approx(0.1, rel=0.01)          # -20 dBV
    out = np.asarray(P.deinterleave_out(b"".join(qa.transport.stream_out[-2:])))
    assert not out.any()                                                            # and it ends in silence


# -- the program's own scheduling, while a session is open ----------------------------------------------------------------------------

def test_threads_change_over_sooner_while_any_session_is_open_and_only_then():
    was = sys.getswitchinterval()
    make = lambda: QA403(FakeAnalyzer(realtime=True), relock_s=0)  # noqa: E731
    a, b = make(), make()
    a.connect(), b.connect()
    one = a.live(block=4096)
    one.next_block()
    assert sys.getswitchinterval() == pytest.approx(0.0005, abs=1e-6)
    two = b.live(block=4096)
    two.next_block()
    one.stop()
    assert sys.getswitchinterval() == pytest.approx(0.0005, abs=1e-6)
    b.transport.unplug_after_chunks = b.transport.stream_chunks         # and after an error, as after a stop
    with pytest.raises(Exception, match="unplugged"):
        while two.next_block() is not None:
            pass
    two.stop()
    assert sys.getswitchinterval() == was
    a.record(4096)
    assert sys.getswitchinterval() == was


def test_the_threads_that_read_ask_for_a_higher_class_and_do_without(monkeypatch):
    from qa403 import scheduling
    real, by = scheduling.user_interactive, []
    monkeypatch.setattr(scheduling, "user_interactive", lambda: by.append((threading.current_thread().name, real())))
    qa, _ = LA.analyzer()
    with qa.live(block=8192) as live:
        live.next_block()
    assert {n for n, _ in by} == {"qa403-live", "qa403-usb-stream"}
    if sys.platform == "darwin":
        assert all(ok for _, ok in by)
    monkeypatch.setattr(scheduling.ctypes, "CDLL", lambda *a, **k: (_ for _ in ()).throw(OSError("no such library")))
    assert real() is False
    monkeypatch.setattr(scheduling.ctypes, "CDLL", lambda *a, **k: type("NoSuchCall", (), {})())
    assert real() is False


def test_the_app_is_kept_awake_while_it_listens_and_let_go_after_an_error_too(ctl, monkeypatch):
    from app import awake
    holds = []

    @contextlib.contextmanager
    def held(why):
        holds.append(why)
        try:
            yield
        finally:
            holds.append("let go")
    monkeypatch.setattr(awake, "awake", held)
    ctl.wait_job(ctl.run("pop")["id"], 60)
    assert len(holds) == 2 and holds[1] == "let go"
    ctl.qa.transport.lose = [(30 * CHUNK, 0, "error")]
    assert ctl.wait_job(ctl.run("pop")["id"], 60)["state"] == "failed"
    assert len(holds) == 4 and holds[3] == "let go"
    ctl.capture(0.5)
    assert ctl.job.done.wait(30) and len(holds) == 6 and holds[5] == "let go"
    ctl.qa.transport.lose = [(10 * CHUNK, 0, "error")]
    ctl.capture(2)
    assert ctl.job.done.wait(30) and ctl.job.state == "failed" and len(holds) == 8 and holds[7] == "let go"


def test_the_hold_on_app_nap_is_the_systems_and_is_given_back(monkeypatch):
    from app import awake
    foundation = pytest.importorskip("Foundation")
    calls = []

    class Info:
        def beginActivityWithOptions_reason_(self, options, why):
            calls.append((options, why))
            return "the hold"

        def endActivity_(self, hold):
            calls.append(hold)
    info = Info()
    monkeypatch.setattr(foundation, "NSProcessInfo", type("NSProcessInfo", (), {"processInfo": staticmethod(lambda: info)}))
    with pytest.raises(KeyError):
        with awake.awake("a test listens"):
            raise KeyError
    assert calls == [(foundation.NSActivityUserInitiatedAllowingIdleSystemSleep, "a test listens"), "the hold"]
    monkeypatch.setattr(foundation, "NSProcessInfo", None)            # not to be had: nothing happens, nothing fails
    with awake.awake("a test listens"):
        pass
    assert len(calls) == 2


def test_the_arrivals_are_in_the_analyzers_package_and_the_recorder_uses_them():
    from app import capture
    from qa403 import arrivals
    assert capture.Arrivals is arrivals.Arrivals and capture.Transfer is arrivals.Transfer and capture.Loss is arrivals.Loss
