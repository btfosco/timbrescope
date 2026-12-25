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


def late(seconds=2.0, reader=(), whole=False, consumer=(), beside=(), monkeypatch=None, **how):
    """A run over the modelled device: (its Raw, the frames' numbers, the device). reader: {transfer: seconds late};
    consumer: {block: seconds late}, before the block is asked for; beside: functions of a stop event, each in a thread;
    how: the device's own (late_analyzer.Device)."""
    qa, devices = LA.analyzer(FS, reader, whole, **how)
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


SKIP = signals.lead_frames(FS)       # 8192: the frames a stream passes before frame 0 at 192 kHz, with no settling
N = 47 * 8192                        # the frames of a run of 2 s: 46.9 blocks


def nothing_missing(raw, k, n=N):
    """Every frame is there, in order, from the first after the lead-in; and the run says so."""
    assert np.array_equal(k, np.arange(SKIP, SKIP + n))
    assert (raw.meta["lost"], raw.meta["losses"], raw.meta["lostFrames"], int(raw.arrays["lost"])) == (0, [], 0, 0)


def told(seconds=2.0, lose=(), rate=FS, thumps=(), rng=42, arrive=None, settle=0.0):
    """A run on the simulated analyzer, unpaced, told to lose frames: (its Raw, its results, the frames' numbers; None for
    them with thumps, which are no numbers)."""
    fake = FakeAnalyzer(noise=False)
    qa = QA403(fake, relock_s=0, sample_rate=rate)
    qa.connect()
    qa.set_input_range(rng)
    qa.settle_s = settle
    fake.lose, fake.thumps, fake.arrive = list(lose), list(thumps), arrive
    if not thumps:
        fake.source = LA.Numbered(qa, rng)
    s = settings(seconds, rng)
    raw = POP.acquire(E.Ctx(qa, s))
    return raw, POP.analyse(raw, s), None if thumps else LA.numbers(qa, raw.arrays["L"], raw.arrays["R"], rng)


FIELDS = {"frame", "frames", "cause", "estimated", "filled", "withinFrames", "placeWithinFrames"}


# -- nothing is lost where the app can help it ------------------------------------------------------------------------------

def test_a_reader_of_the_blocks_held_up_for_a_second_loses_nothing(monkeypatch):
    raw, k, dev = late(consumer={5: 1.0}, monkeypatch=monkeypatch)
    nothing_missing(raw, k)
    assert dev.lost == []


def test_the_thread_that_reads_held_up_for_half_a_second_loses_nothing():
    raw, k, dev = late(reader={60: 0.5})
    nothing_missing(raw, k)
    assert dev.lost == [] and raw.meta["behindMs"] > 400


def test_the_whole_program_stopped_for_a_quarter_second_loses_nothing():
    raw, k, dev = late(reader={60: 0.251}, whole=True)
    nothing_missing(raw, k)
    assert dev.lost == []


# With 0.2 s queued (19 transfers), a program that stands still for 0.4 s from the 60th transfer on is away for about 0.2 s,
# some 38000 frames, from the 80th or so on. What the arrivals tell: the length to 10 ms (1920 frames, a busy computer's
# scatter), the place within the transfers that were noticed at once, 24 at the most (the queue, and a few beside it).
LENGTH, PLACE = 1920, 24 * CHUNK


def told_truly(e, place, frames):
    """An estimated entry against the truth: the frame where it was, and how many."""
    assert set(e) == FIELDS and (e["cause"], e["estimated"], e["filled"]) == ("stream", True, False)
    assert abs(e["frames"] - frames) <= LENGTH and abs(e["frame"] - place) <= PLACE
    assert e["withinFrames"] <= LENGTH and CHUNK <= e["placeWithinFrames"] <= PLACE


def test_with_the_old_queue_a_stop_of_the_whole_program_is_told_with_its_place_and_length(monkeypatch):
    monkeypatch.setattr(POP, "AHEAD_S", T.STREAM_QUEUE_S, raising=False)
    raw, k, dev = late(reader={60: 0.4}, whole=True)
    assert np.array_equal(k, LA.heard(dev.lost, SKIP, N))          # exactly those the device never sent, the rest in order
    first, frames = max(dev.lost, key=lambda x: x[1])
    assert frames > 30000 and 70 * CHUNK < first < 90 * CHUNK
    losses = raw.meta["losses"]
    told_truly(max(losses, key=lambda e: e["frames"] or 0), first - SKIP, frames)
    assert raw.meta["lost"] == len(losses) and all(e["estimated"] and not e["filled"] for e in losses)
    assert raw.meta["lostFrames"] == sum(e["frames"] or 0 for e in losses) and raw.meta["queuedMs"] == 200


def test_an_analyzer_that_pauses_instead_loses_no_frame_and_the_run_can_only_say_that_some_may_be_missing(monkeypatch):
    """The same stop of the program, on a device that waits while nothing is queued: every frame is there, in order, and the
    arrivals look the same. So the entry is an estimate, and nothing is put in for it."""
    monkeypatch.setattr(POP, "AHEAD_S", T.STREAM_QUEUE_S, raising=False)
    raw, k, dev = late(reader={60: 0.4}, whole=True, pauses=True)
    assert np.array_equal(k, np.arange(SKIP, SKIP + N)) and dev.lost == []
    first, frames = max(dev.paused, key=lambda x: x[1])
    assert frames > 30000
    told_truly(max(raw.meta["losses"], key=lambda e: e["frames"] or 0), first - SKIP, frames)
    r = POP.analyse(raw, settings())
    assert any(c["text"].startswith("Part of the recording may be missing: ") for c in r["checks"])


def test_a_thread_of_plain_python_beside_the_run_loses_nothing():
    def spin(stop):
        x = 0
        while not stop.is_set():
            for i in range(20000):
                x += i * i
    was = sys.getswitchinterval()
    raw, k, dev = late(4.0, beside=[spin])
    nothing_missing(raw, k, 94 * 8192)                             # 4 s: 93.75 blocks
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
    assert np.array_equal(k, np.arange(SKIP, SKIP + 24 * 8192))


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
    want = np.arange(SKIP, SKIP + N)
    for e in raw.meta["losses"]:
        assert (e["cause"], e["estimated"], e["filled"], e["withinFrames"], e["placeWithinFrames"]) == ("writer", False, True, 0, 0)
        want[e["frame"]:e["frame"] + e["frames"]] = 0
    assert raw.meta["lostFrames"] == int((want == 0).sum()) > 30 * CHUNK and np.array_equal(k, want)


# -- what is lost all the same is said, at its place ---------------------------------------------------------------------------

def test_frames_lost_in_the_analyzer_are_one_entry_and_a_number():
    raw, r, k = told(lose=[(100 * CHUNK + 777, 9216, "pause")])
    assert np.array_equal(k, LA.heard([(100 * CHUNK + 777, 9216)], SKIP, N))
    e, = raw.meta["losses"]
    assert (e["frame"], e["frames"], e["cause"], e["estimated"], e["filled"]) == (100 * CHUNK - SKIP, 9216, "stream", True, False)
    assert set(e) == FIELDS and 0 < e["withinFrames"] <= 20 and e["placeWithinFrames"] == CHUNK
    assert int(raw.arrays["lost"]) == raw.meta["lost"] == r["lost"] == 1 and isinstance(r["lost"], int)
    assert r["losses"] == [e] and r["lostFrames"] == raw.meta["lostFrames"] == 9216
    assert r["behindMs"] == raw.meta["behindMs"] == pytest.approx(48.0, abs=0.1)     # 9216 / 192000 s
    assert r["queuedMs"] == raw.meta["queuedMs"] == 800


def test_a_short_transfer_is_filled_and_what_follows_is_at_its_time():
    """Transfer 50 brings 500 of its 2048 frames. A thump at 1.5 s of the stream is 1.4573 s into the recording: 8192
    frames, 42.7 ms, pass before frame 0."""
    lose = [(50 * CHUNK + 500, 1548, "short")]
    a = 50 * CHUNK + 500 - SKIP
    raw, r, k = told(lose=lose)
    want = np.arange(SKIP, SKIP + N)
    want[a:a + 1548] = 0
    assert np.array_equal(k, want) and (r["lost"], r["lostFrames"]) == (1, 1548)
    assert raw.meta["losses"] == [{"frame": a, "frames": 1548, "cause": "short", "estimated": False, "filled": True,
                                   "withinFrames": 0, "placeWithinFrames": 0}]
    _raw, r, _ = told(lose=lose, thumps=[(int(1.5 * FS), 0.5, 0.01)])
    L = r["channels"]["L"]
    assert L["found"] and L["peakV"] == pytest.approx(0.5, rel=0.02) and L["atS"] == pytest.approx(1.5 - SKIP / FS, abs=2e-4)


def test_a_short_transfer_seen_with_the_queue_empty_is_one_entry():
    raw, r, k = told(lose=[(50 * CHUNK, 0, "dry"), (50 * CHUNK + 500, 1548, "short")])
    a = 50 * CHUNK + 500 - SKIP
    want = np.arange(SKIP, SKIP + N)
    want[a:a + 1548] = 0
    assert np.array_equal(k, want)
    assert [(e["frame"], e["frames"], e["cause"], e["filled"]) for e in raw.meta["losses"]] == [(a, 1548, "short", True)]
    assert r["lost"] == 1


def test_a_loss_after_the_last_frame_wanted_does_not_count():
    # 47 blocks are wanted, 385024 frames after the 8192 of the lead-in: up to transfer 192, which begins right after them
    for first in (192, 196):
        raw, r, k = told(lose=[(first * CHUNK, 9216, "pause"), ((first + 1) * CHUNK + 5, 100, "short")])
        nothing_missing(raw, k)
        assert r["lost"] == 0


def test_a_loss_in_the_transfer_that_holds_the_first_frame_is_listed():
    """The default settling of 0.3 s at 192 kHz: 57600 + 8192 frames pass, which end 256 frames into the 33rd transfer. A
    loss 100 frames into the recording makes that transfer late, whose start is 256 frames before the recording's."""
    skip = 57600 + 8192
    assert skip % CHUNK == 256
    raw, r, k = told(lose=[(skip + 100, 9216, "pause")], settle=0.3)
    assert np.array_equal(k, LA.heard([(skip + 100, 9216)], skip, N))
    e, = raw.meta["losses"]
    assert (e["frame"], e["frames"], e["placeWithinFrames"], e["cause"]) == (0, 9216, 1792, "stream") and r["lostFrames"] == 9216
    # and one that ended before the recording's first frame is none of its business: it moves no frame
    raw, r, k = told(lose=[(skip - 2 * CHUNK, 9216, "pause")], settle=0.3)
    assert np.array_equal(k, np.arange(skip + 9216, skip + 9216 + N)) and raw.meta["losses"] == []


def test_two_short_losses_either_side_of_the_last_frame_are_one_entry_at_the_end():
    """2 ms (384 frames) in the last transfer wanted and 2 ms in the one after it: the arrivals tell them as one of 4 ms,
    placed at the second. The first of them is in the recording."""
    lose = [(191 * CHUNK + 10, 384, "pause"), (192 * CHUNK + 10, 384, "pause")]
    raw, r, k = told(lose=lose)
    place = 191 * CHUNK + 10 - SKIP
    assert np.array_equal(k, LA.heard([(191 * CHUNK + 10, 384)], SKIP, N)) and place < N
    e, = raw.meta["losses"]
    assert abs(e["frames"] - 768) <= 20 and e["estimated"] and not e["filled"]
    assert 0 <= e["frame"] < N and e["frame"] - e["placeWithinFrames"] <= place and e["placeWithinFrames"] <= CHUNK
    assert r["lost"] == 1


def test_a_loss_inside_a_last_transfer_that_came_back_short_is_listed():
    """9216 frames lost ten frames into the last transfer wanted, which also comes back cut at frame 500. That transfer's time
    says nothing; the next one's, late by 48 ms, says that they went since the last whole one that was on time."""
    a = 191 * CHUNK
    raw, r, k = told(lose=[(a + 10, 9216, "pause"), (a + 500, 1548, "short")])
    want = LA.heard([(a + 10, 9216)], SKIP, N)
    want[a + 500 - SKIP:] = 0
    assert np.array_equal(k, want)
    short, e = sorted(raw.meta["losses"], key=lambda e: e["estimated"])
    assert (short["frame"], short["frames"], short["cause"]) == (a + 500 - SKIP, 1548, "short")
    assert (e["frames"], e["cause"], e["estimated"], e["filled"]) == (9216, "stream", True, False)
    assert (e["frame"], e["placeWithinFrames"]) == (N - 1, CHUNK - 1)             # so from the start of that transfer on
    assert r["lost"] == 2 and r["lostFrames"] == 9216 + 1548


def test_a_loss_among_transfers_that_came_back_short_may_be_in_any_of_them():
    """Two short ones, the loss in the first of them: it shows with the third, and may be anywhere in the three."""
    a = 100 * CHUNK
    raw, _r, _k = told(lose=[(a + 10, 9216, "pause"), (a + 500, 1548, "short"), (a + CHUNK + 500, 1548, "short")])
    e, = [e for e in raw.meta["losses"] if e["estimated"]]
    assert (e["frame"], e["frames"], e["placeWithinFrames"]) == (a + 2 * CHUNK - SKIP, 9216, 2 * CHUNK)
    # with one on time after them they say nothing of a later loss
    raw, _r, _k = told(lose=[(a + 500, 1548, "short"), (a + 2 * CHUNK + 10, 9216, "pause")])
    e, = [e for e in raw.meta["losses"] if e["estimated"]]
    assert (e["frame"], e["placeWithinFrames"]) == (a + 2 * CHUNK - SKIP, CHUNK)


def test_a_queue_seen_empty_with_nothing_late_is_an_entry_without_a_number():
    raw, r, k = told(lose=[(100 * CHUNK, 0, "dry")])
    assert np.array_equal(k, np.arange(SKIP, SKIP + N))
    e, = raw.meta["losses"]
    assert (e["frame"], e["frames"], e["cause"], e["estimated"]) == (100 * CHUNK - SKIP, None, "stream", True)
    assert (e["withinFrames"], e["placeWithinFrames"]) == (192, CHUNK)                   # 1 ms, the least that shows
    assert r["lost"] == 1 and r["lostFrames"] == 0 and any("may be missing" in c["text"] for c in r["checks"])


@pytest.mark.parametrize("whole", [False, True])
def test_how_far_the_app_fell_behind_is_always_there(whole):
    raw, k, _dev = late(reader={60: 0.15}, whole=whole)
    nothing_missing(raw, k)
    assert 130 <= raw.meta["behindMs"] < 1000                      # 150 ms, less a transfer of 10.7 ms; more on a busy computer
    raw, r, k = told()
    nothing_missing(raw, k)
    assert r["behindMs"] == raw.meta["behindMs"] == 0.0 and r["lost"] == r["lostFrames"] == 0 and r["losses"] == []


def test_how_far_behind_leaves_the_streams_start_out():
    """At 48 kHz with no settling the recording begins with the second transfer. The first three came 30 ms late, as a
    stream may as it begins; the rest on time."""
    raw, r, k = told(rate=48000, arrive=lambda n, at: at + (0.03 if n < 3 else 0.0))
    assert np.array_equal(k, np.arange(2048, 2048 + len(k))) and r["losses"] == [] and r["behindMs"] == 0.0
    raw, r, k = told(rate=48000, arrive=lambda n, at: at + (0.03 if n == 20 else 0.0))
    assert r["behindMs"] == pytest.approx(30.0, abs=0.1) and r["losses"] == []


def test_a_run_reports_its_progress_at_most_four_times_a_second():
    qa, _ = LA.analyzer()
    said = []
    t0 = time.monotonic()
    POP.acquire(E.Ctx(qa, settings(), progress=lambda k, n, msg: said.append(msg)))
    took = time.monotonic() - t0
    heard = [m for m in said if m.startswith("Listening, ")]       # (after "Listening: switch the device now")
    assert 3 <= len(heard) <= 4 * took


def test_switch_now_is_said_only_once_what_arrives_is_recorded(monkeypatch):
    said, real = [], LV.LiveSession.next_block

    def next_block(self, *a, **k):
        blk = real(self, *a, **k)
        said.append("a block")
        return blk
    monkeypatch.setattr(LV.LiveSession, "next_block", next_block)
    qa, _ = LA.analyzer()
    POP.acquire(E.Ctx(qa, settings(), progress=lambda k, n, msg: said.append(msg)))
    assert said[0] == "Starting: don't switch the device yet"
    assert said[1:3] == ["a block", "Listening: switch the device now"] and said.count(said[2]) == 1


def test_a_stream_that_ends_before_the_time_is_a_run_stopped_early():
    """Ended from another thread at its 20th block (Disconnect, or whatever else stops the session): what came is a run
    stopped early, with the frames it has, and never a whole one; under half a second, it is no run at all."""
    for at, seconds in ((20, 0.85), (5, None)):
        qa, _ = LA.analyzer()
        got = [0]

        def progress(k, n, msg):
            pass
        real = LV.LiveSession.next_block

        def next_block(self, *a, **k):
            got[0] += 1
            if got[0] == at:
                self.stop()
            return real(self, *a, **k)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(LV.LiveSession, "next_block", next_block)
            if seconds is None:
                with pytest.raises(E.MeasureError, match="less than half a second"):
                    POP.acquire(E.Ctx(qa, settings()))
                continue
            raw = POP.acquire(E.Ctx(qa, settings()))
        k = LA.numbers(qa, raw.arrays["L"], raw.arrays["R"])
        assert 19 * 8192 <= len(k) <= 28 * 8192 and np.array_equal(k, np.arange(SKIP, SKIP + len(k)))
        r = POP.analyse(raw, settings())
        assert raw.meta["cancelled"] is True and r["stopped"] == "cancelled" and r["asked"] == 2.0
        assert any(c["text"] == "Stopped early: what was recorded is saved." for c in r["checks"])


# -- the analysis leaves silence that was put in out ------------------------------------------------------------------------

def recording(seconds=4.0, filled=(), thump=None, hum=0.0, noise=2e-6, **meta):
    """A run's Raw at 48 kHz of inputs resting at 8.5 mV with 2 uV of noise (or `noise`): `filled` [(s, s)] replaced by zeros."""
    fs, n = 48000, int(48000 * seconds)
    rng, t = np.random.default_rng(5), np.arange(n) / fs
    x = REST + noise * rng.standard_normal(n) + hum * np.sin(2 * np.pi * 50 * t)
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
    L = POP.analyse(recording(filled=[(1.005, 0.3)], hum=1e-3, noise=1e-8), ST.defaults())["channels"]["L"]
    clean = POP.analyse(recording(hum=1e-3, noise=1e-8), ST.defaults())["channels"]["L"]
    assert L["found"] == clean["found"] is False
    assert L["peakAV"] == pytest.approx(clean["peakAV"], rel=0.25) and abs(L["peakV"]) == pytest.approx(1e-3, rel=0.05)
    assert L["restV"] == pytest.approx(REST, abs=4e-5)
    # by hand: the IEC 61672 weighting at 50 Hz is -30.2 dB, so 1 mV peak is 30.9 uV (and the filter's 20 Hz edge, a wall
    # 30 Hz below, takes nothing off it)
    assert clean["peakAV"] == pytest.approx(30.9e-6, rel=0.03) and L["peakAV"] < 40e-6


@pytest.mark.parametrize("filled", [[(0.2 * k, 0.05) for k in range(20)], [(0.0, 3.9)]])
def test_with_no_quarter_second_whole_the_rest_and_the_quiet_are_not_stated(filled):
    """0.15 s at most between two parts put in (or 0.1 s in all): no figure from a few samples, and none from zeros."""
    r = POP.analyse(recording(filled=filled), ST.defaults())
    for c in "LR":
        x = r["channels"][c]
        assert (x["restV"], x["quietRms"], x["quietDbv"], x["found"]) == (None, None, None, None)
        assert abs(x["peakV"]) < 2e-5                                # over the middle of what there is, not over zero
    text, = [c["text"] for c in r["checks"]]
    assert ("Too much of the recording is missing to measure the resting level and the quietest quarter second, so a pop can't be "
            "told from the noise.") in text and "Nothing stood out" not in text
    assert "none" not in r["summary"] and "not judged" in r["summary"]


def joined(cut_at=1.005, seconds=0.048, hum=1e-3, thump=None, around=2048, place=0):
    """A recording of hum with `seconds` missing at `cut_at` and the rest moved up, as an estimated loss leaves it."""
    raw = recording(4.0 + seconds, hum=hum, thump=thump)
    a, m = int(cut_at * 48000), int(seconds * 48000)
    for c in "LR":
        raw.arrays[c] = np.delete(raw.arrays[c], slice(a, a + m))
    e = entry(a + place, m, True, 20, around)
    raw.meta.update(lost=1, losses=[e], lostFrames=m, behindMs=48.0, queuedMs=800)
    return raw


JOIN = "may come from the gap, not from the device"
MARK = "may come from a gap in the recording"


def test_a_peak_at_the_join_of_an_estimated_loss_is_said_to_be_possibly_the_joins():
    """The hum of 1 mV, 2.4 periods taken out at its crest: a step of 1.8 mV, which A-weighting passes. The A-weighted peak
    is there, some thirty times that of the hum; the largest sample is the hum's own."""
    r = POP.analyse(joined(), ST.defaults())
    L = r["channels"]["L"]
    assert L["peakAV"] > 10 * 30.9e-6 and abs(L["peakV"]) < 1.05e-3 and "peakAV" in L["atJoin"]
    text, = [c["text"] for c in r["checks"] if "missing" in c["text"]]
    assert JOIN in text and "The A-weighted peak" in text and "on IN L and IN R" in text
    # its place a transfer off, as the arrivals may have it: found all the same
    assert "peakAV" in POP.analyse(joined(place=-1900), ST.defaults())["channels"]["L"]["atJoin"]
    # a pop well away from it is the device's
    r = POP.analyse(joined(thump=(3.0, 0.5)), ST.defaults())
    assert r["channels"]["L"]["found"] and r["channels"]["L"]["atJoin"] == [] and JOIN not in str(r["checks"])
    # a clean run, and one with silence put in, have no join
    for raw in (recording(hum=1e-3), recording(filled=[(1.005, 0.048)], hum=1e-3)):
        r = POP.analyse(raw, ST.defaults())
        assert not r["channels"]["L"].get("atJoin") and JOIN not in str(r["checks"])


@pytest.mark.parametrize("at, said", [
    ({"peakAV": ["L"]}, "The A-weighted peak on IN L was found"),
    ({"peakAV": ["L", "R"], "truePeakV": ["L", "R"]}, "The A-weighted peak and the largest peak between the samples on IN L and IN R were found"),
    ({"peakAV": ["L", "R"], "truePeakV": ["R"]}, "The A-weighted peak on IN L and IN R and the largest peak between the samples on IN R were found"),
])
def test_the_warning_names_the_peaks_and_their_inputs(at, said):
    text = POP.loss_words([entry(96000, 2304, True, 5, 2048)], 48000, at)
    it = "They" if "were" in said else "It"
    assert f"too early. {said} where part of the recording may be missing. {it} may come from the gap, not from the device. Run" in text


def test_the_results_page_marks_a_peak_that_may_be_the_joins():
    from app import present_analog2 as PA
    r = POP.analyse(joined(), ST.defaults())
    figs = {f["id"]: f for f in PA._pop(r, {})["figures"]}
    for cl in figs["aPeak"]["per"].values():
        assert cl["standing"] == "not judged" and cl["why"] == MARK and cl["value"] is not None
    assert figs["aPeak"]["standing"] == "not judged" and MARK not in str(figs["peak"])     # the largest sample is one that was read
    clean = {f["id"]: f for f in PA._pop(POP.analyse(recording(hum=1e-3), ST.defaults()), {})["figures"]}
    assert clean["aPeak"]["standing"] == "below the noise"


def test_the_true_peak_is_at_the_join_where_it_is_and_not_where_the_largest_sample_is():
    """Two pulses 119.5 frames apart, the edge of what the loss may have touched between them (its place, 2048 frames, and
    256 more). One is 1.0 V, on a sample; the other 1.1 V, half way between two samples of 0.97 V."""
    edge = 96000 + 2048 + 256
    for sign, there in ((-1, True), (1, False)):
        raw = recording()
        t = np.arange(192000)
        on, between = edge - 60 * sign, edge + sign * 59.5
        for c in "LR":
            raw.arrays[c] = (raw.arrays[c] + np.exp(-((t - on) / 5) ** 2 / 2) + 1.1 * np.exp(-(t - between) ** 2 / 2)).astype(np.float32)
        raw.meta.update(lost=1, losses=[entry(96000, 2304, True, 20, 2048)], lostFrames=2304, behindMs=48.0, queuedMs=800)
        L = POP.analyse(raw, ST.defaults())["channels"]["L"]
        assert L["atS"] == pytest.approx(on / 48000, abs=1e-4) and L["peakV"] == pytest.approx(1.0, abs=1e-3)
        assert L["truePeakV"] == pytest.approx(1.1, rel=0.01) and ("truePeakV" in L["atJoin"]) is there


SHORTER = "The transient duration on IN L and IN R was found where part of the recording may be missing. It may be too short."


def test_a_transient_with_a_loss_in_it_may_be_longer_than_it_reads():
    """A pop that decays by a factor e every 20 ms is under a tenth of its peak after 46 ms. 48 ms go missing 5 ms after it
    begins: what is left reads 5 ms."""
    from app import present_analog2 as PA
    whole = POP.analyse(recording(thump=(1.0, 0.5)), ST.defaults())["channels"]["L"]
    assert whole["widthMs"] == pytest.approx(46.05, abs=0.1) and "atJoin" not in whole
    r = POP.analyse(joined(hum=0.0, thump=(1.0, 0.5)), ST.defaults())
    L = r["channels"]["L"]
    assert L["widthMs"] == pytest.approx(5.0, abs=0.1) and "duration" in L["atJoin"]
    text, = [c["text"] for c in r["checks"] if "missing" in c["text"]]
    assert SHORTER in text
    figs = {f["id"]: f for f in PA._pop(r, {})["figures"]}
    for cl in figs["width"]["per"].values():
        assert (cl["standing"], cl["why"]) == ("not judged", "part of it may be missing") and cl["value"] is not None
    assert figs["peak"]["standing"] == "measured"
    # one that is over before the loss, or begins after it, is whole
    for at in (0.8, 3.0):
        r = POP.analyse(joined(hum=0.0, thump=(at, 0.5)), ST.defaults())
        assert "duration" not in r["channels"]["L"]["atJoin"] and "too short" not in str(r["checks"])
        assert {f["id"]: f for f in PA._pop(r, {})["figures"]}["width"]["standing"] == "measured"
    # and where no pop was found there is no duration
    assert "duration" not in POP.analyse(joined(), ST.defaults())["channels"]["L"]["atJoin"]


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


AGAIN = " Run the measurement again. Closing other programs may help."


@pytest.mark.parametrize("losses, text", [
    ([entry(96000, 4608)], "Part of the recording is missing: 96 ms at 2.00 s. Any pop there was missed." + AGAIN),
    ([entry(48000, 2400), entry(96000, 57600)],
     "Part of the recording is missing: 1.25 s at 2 places, the first at 1.00 s. Any pop there was missed." + AGAIN),
    ([entry(96000, 2304, True, 5, 2048)],
     "Part of the recording may be missing: 48 ms at 2.00 s. A pop there may have been missed. Times after 2.00 s may be "
     "about 48 ms too early." + AGAIN),
    ([entry(48000, 2304), entry(96000, 2304, True, 5, 2048)],
     "Part of the recording is missing: 96 ms at 2 places, the first at 1.00 s. A pop there may have been missed. Times after "
     "2.00 s may be about 48 ms too early." + AGAIN),
    ([entry(96000, None, True, 192, 2048)],
     "Part of the recording may be missing: up to 4.0 ms at 2.00 s. A pop there may have been missed. Times after 2.00 s may "
     "be up to 4.0 ms too early." + AGAIN),
    ([entry(96000, 2400, True, 5, 2048), entry(144000, 4800, True, 5, 2048)],
     "Part of the recording may be missing: 150 ms at 2 places, the first at 2.00 s. A pop there may have been missed. Times "
     "after 2.00 s may be up to 150 ms too early." + AGAIN),
    ([entry(48000, 2400), entry(96000, None, True, 192, 2048)],
     "Part of the recording is missing: up to 54 ms at 2 places, the first at 1.00 s. A pop there may have been missed. Times "
     "after 2.00 s may be up to 4.0 ms too early." + AGAIN),
    ([entry(48000, None, True, 192, 2048), entry(96000, None, True, None, 9000, "unsettled")],
     "Part of the recording may be missing: an unknown length at 2 places, the first at 1.00 s. A pop there may have been "
     "missed. Times after 1.00 s may be too early." + AGAIN),
    ([entry(96000, None, True, None, 200000, "unsettled")],
     "Part of the recording may be missing: an unknown length at 2.00 s. A pop there may have been missed. Times after 2.00 s "
     "may be too early." + AGAIN),
])
def test_the_warning_says_what_was_lost_what_it_means_and_what_to_do(losses, text):
    raw = recording()
    raw.meta.update(lost=len(losses), losses=losses, lostFrames=sum(e["frames"] or 0 for e in losses), behindMs=1.0)
    c, = warned(raw)
    assert POP.loss_words(losses, 48000) == text
    # (in the run's own warning, a line more where a peak of its noise happens to lie in the uncertain part)
    assert c["level"] == "warn" and c["text"].startswith(text[:-len(AGAIN)]) and c["text"].endswith(AGAIN)


@pytest.mark.parametrize("raw, cause, reason, notice", [
    # (at most 160 characters: the second goes without its first place, the third without "about", 163 with it, and the fifth
    # without what may help)
    (dict(filled=[(2.0, 0.048)]), "pop.lost", "parts missing",
     "Part of the recording is missing: 48 ms at 2.00 s. Run the measurement again. Closing other programs may help."),
    (dict(filled=[(0.2 * k, 0.05) for k in range(20)]), "pop.lost", "parts missing",
     "Part of the recording is missing: 1.00 s at 20 places. A pop can't be told from the noise. Run the measurement again. Closing "
     "other programs may help."),
    (dict(losses=[(96000, 2304)]), "pop.lost", "parts may be missing",
     "Part of the recording may be missing: 48 ms at 2.00 s. Times after 2.00 s may be 48 ms too early. Run the measurement again. "
     "Closing other programs may help."),
    (dict(losses=[(48240, 2304)]), "pop.lost", "parts may be missing",
     "Part of the recording may be missing: 48 ms at 1.00 s. A peak there may not come from the device. Run the measurement again. "
     "Closing other programs may help."),
    (dict(losses=[(96000, 2400), (144000, 4800)]), "pop.lost", "parts may be missing",
     "Part of the recording may be missing: 150 ms at 2 places, the first at 2.00 s. Times after 2.00 s may be up to 150 ms "
     "too early. Run the measurement again."),
    (dict(stopFailed="a pipe error"), "pop.not_stopped", "not stopped",
     "The analyzer's stream could not be stopped after the recording. If the next run fails, unplug the analyzer, plug it back in and "
     "connect again."),
])
def test_the_notice_and_the_check_find_the_runs_own_sentences(raw, cause, reason, notice):
    """The notice above the cards and the check beside them are made by looking for the warning's own words: each case of
    them is found, so that neither can be reworded alone."""
    from app import present as PR
    losses = [entry(a, m, True, 5, 2048) for a, m in raw.get("losses", [])]
    if losses and losses[0]["frame"] == 48240:                     # the hum cut at its crest: the A-weighted peak is the join's
        run = joined()
    elif losses:                                                   # (a pop well away from them, so that no peak is at a gap)
        run = recording(thump=(0.5, 0.5))
        run.meta.update(lost=len(losses), losses=losses, lostFrames=sum(e["frames"] for e in losses), behindMs=1.0, queuedMs=800)
    else:
        run = recording(**raw)
    r = POP.analyse(run, ST.defaults())
    p = PR.present("pop", {"results": r, "settings": ST.defaults()})
    n, = [n for n in p["notices"] if n["cause"] == cause]
    assert n["text"] == notice and len(n["text"]) <= PR.NOTICE_MAX
    assert reason in json.dumps(p["checks"])


def test_a_run_saved_by_an_earlier_version_reads_as_it_did():
    """A bare number among the arrays, as every version up to 0.63.0 saved it, and nothing about it shown."""
    old = recording(thump=(2.0, 0.05))
    none = POP.analyse(old, ST.defaults())
    old.arrays["lost"] = np.asarray(3)
    r = POP.analyse(old, ST.defaults())
    assert r == none and not {"lost", "losses", "lostFrames", "behindMs", "queuedMs", "stopFailed"} & set(r) and warned(old) == []


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Listen")
    c.connect()
    c.patch_settings({"pop": {"duration": 2.0, "range": 42}, "analyzer": {"settle": 0.1}})
    yield c
    c.shutdown()


@pytest.mark.parametrize("how, head", [("short", "Part of the recording is missing: 21 ms at "), ("pause", "Part of the recording may be missing: 21 ms at ")])
def test_through_the_app_the_loss_is_on_the_results_page_and_in_the_saved_run(ctl, how, head):
    ctl.qa.transport.noise, ctl.qa.transport.source = False, LA.Numbered(ctl.qa)
    ctl.qa.transport.lose = [(20 * CHUNK + 1048, 1000, how)]        # 1000 frames at 48 kHz: 20.8 ms
    j = ctl.wait_job(ctl.run("pop")["id"], 60)
    assert j["state"] == "done", j
    got = ctl.results("pop")
    r = got["results"]
    assert r["lost"] == 1 and r["lostFrames"] == 1000 and r["losses"][0]["cause"] == {"short": "short", "pause": "stream"}[how]
    n, = [n for n in got["present"]["notices"] if n["cause"] == "pop.lost"]
    assert n["level"] == "warn" and n["text"].startswith(head) and "Run the measurement again." in n["text"] and len(n["text"]) <= 160
    k, = [k for k in got["present"]["checks"] if k["name"] == "Every block of the listening kept"]
    assert {"short": "parts missing", "pause": "parts may be missing"}[how] in json.dumps(k)
    rid = j["runIds"][-1]
    folder = next(p for p in ctl.session.path.rglob("*.npz") if rid in str(p))
    with np.load(folder) as z:
        assert int(z["lost"]) == 1
        k = LA.numbers(ctl.qa, z["L"], z["R"])
    # the frames themselves, up to the simulation's own thump at 1.5 s: silence for what was counted, nothing for the rest
    k = k[:int(1.3 * 48000)]
    at = int(np.flatnonzero(np.diff(k) != 1)[0]) + 1
    if how == "short":
        assert not k[at:at + 1000].any() and np.array_equal(np.delete(k, slice(at, at + 1000)), np.delete(np.arange(k[0], k[0] + len(k)), slice(at, at + 1000)))
    else:
        assert np.array_equal(k, LA.heard([(k[0] + at, 1000)], k[0], len(k)))
    again = ctl.open_run(rid)["results"]
    assert (again["lost"], again["losses"], again["lostFrames"], again["behindMs"], again["queuedMs"]) == (1, r["losses"], 1000, r["behindMs"], 800)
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
    assert POP.acquire(E.Ctx(qa, settings())).meta["queuedMs"] == 800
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
        with pytest.raises(ValueError, match="only if the session plays nothing"):
            qa.live(block=8192, keep_when_full=True, **plays)
        assert qa._live is None
    with pytest.raises(ValueError):
        qa.live(block=8192, ahead_s=0.1)                            # less than every stream has
    for kw in (dict(ahead_s=0.8), dict(keep_when_full=True)):
        with qa.live(block=8192, **kw) as live:
            with pytest.raises(ValueError, match="cannot play a tone"):
                live.set_tone(1000.0, -20.0)
    with qa.live(block=8192, keep_when_full=True) as live:
        with pytest.raises(ValueError, match="single stream"):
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
