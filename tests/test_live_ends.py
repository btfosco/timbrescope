"""How a live session ends: its end and a failure are told apart from the queue of blocks, it holds the analyzer until its
threads are gone, and what the real transport's stream does where a transfer can't be queued or doesn't come back (issue #10).

Nothing here waits on a race: a stream or a thread is held by an event, and the test lets it go."""
import sys
import threading
import time

import numpy as np
import pytest

from app import check384 as CK
from app import engine as E
from app import pop as POP
from app import settings as ST
from app.controller import Controller
from app.store import Store
from qa403 import QA403, scheduling
from qa403 import live as LV
from qa403 import protocol as P
from qa403 import transport as T
from qa403.errors import QA403Error, TransferError, Unplugged
from qa403.fake import FakeAnalyzer
from tests import late_analyzer as LA

CHUNK, FS = 2048, 192000


def until(f, seconds=10.0):
    end = time.monotonic() + seconds
    while not f():
        if time.monotonic() > end:
            return False
        time.sleep(0.005)
    return True


class Planted:
    """The simulated stream with a hand on it: fail (an error for the next get), get_gate and close_gate (events that hold
    a get or the close until set), close_error (raised by the close, after it closed)."""

    def __init__(self, st):
        self.st, self.fail, self.close_error, self.got = st, None, None, 0
        self.get_gate, self.close_gate = threading.Event(), threading.Event()
        self.get_gate.set(), self.close_gate.set()

    def __getattr__(self, name):
        return getattr(self.st, name)

    def get(self, *a, **k):
        self.get_gate.wait()
        if self.fail is not None:
            raise self.fail
        self.got += 1
        return self.st.get(*a, **k)

    def close(self):
        self.close_gate.wait()
        self.st.close()
        if self.close_error is not None:
            raise self.close_error


@pytest.fixture
def bench():
    """(a QA403 on the paced simulation at 192 kHz, its streams as they open). Afterwards nothing is held, and the turn of the
    threads is what it was."""
    was, fake = sys.getswitchinterval(), FakeAnalyzer(realtime=True, noise=False)
    qa = QA403(fake, relock_s=0, sample_rate=FS, settle_s=0.0)
    qa.connect()
    qa.set_input_range(42)
    streams, real = [], fake.open_stream

    def open_stream(*a, **k):
        streams.append(Planted(real(*a, **k)))
        return streams[-1]
    fake.open_stream = open_stream
    yield qa, streams
    for st in streams:
        st.fail = st.fail or TransferError("the test is over")
        st.get_gate.set(), st.close_gate.set()
    if qa._live is not None:
        qa._live.stop()
    assert until(lambda: not any(t.name.startswith("qa403-live") for t in threading.enumerate()))
    now = sys.getswitchinterval()
    sys.setswitchinterval(was)
    assert now == was


def ended(live):
    """Its threads are gone and the turn of the threads is given back."""
    return until(lambda: not live._thread.is_alive())


# -- the end, and a failure, whatever room there is among the blocks --------------------------------------------------------

@pytest.mark.parametrize("how", [dict(keep_when_full=True), dict(wait_when_full=True)])
def test_a_stream_that_fails_while_nobody_takes_the_blocks_ends_the_session(bench, how):
    """One place for a block, and it is taken: the thread that makes them waits with the second. Then the stream fails."""
    qa, streams = bench
    was = sys.getswitchinterval()
    live = qa.live(block=4096, queue_blocks=1, **how)
    assert until(lambda: live.stats.blocks >= 2) and sys.getswitchinterval() < was
    streams[0].fail = TransferError("a transfer failed (planted)")
    assert ended(live) and not live.running and sys.getswitchinterval() == was
    assert live.next_block().index == 0                            # what was ready can still be taken, and then the error
    for _ in range(2):
        with pytest.raises(TransferError, match="planted"):
            live.next_block()
    live.stop()
    assert qa._live is None


def test_the_end_pushes_no_block_out(bench):
    qa, _ = bench
    live = qa.live(block=4096, queue_blocks=1, keep_when_full=True)
    assert until(lambda: live.stats.blocks >= 2)
    live.stop()
    assert live.next_block().index == 0 and live.next_block() is None and live.next_block() is None


def test_a_session_that_throws_blocks_away_counts_each_and_none_for_its_end(bench):
    qa, _ = bench
    live = qa.live(block=4096, queue_blocks=2)
    assert until(lambda: live.stats.dropped >= 3)
    live.stop()
    left = []
    while True:
        b = live.next_block()
        if b is None:
            break
        left.append(b.index)
    assert len(left) == 2 and left == [live.stats.blocks - 2, live.stats.blocks - 1] and live.stats.dropped == left[0]


def test_stop_waits_as_long_as_the_longest_read_and_close_may_take():
    """The waits of the transport, 0.8 s queued: 2.6 s for a transfer, 2.6 s for what is queued to play, 2 s for what is
    cancelled and 1 s for the register; with 0.2 s queued, 7 s."""
    qa = QA403(FakeAnalyzer(), relock_s=0)
    qa.connect()
    for ahead, least in ((T.STREAM_QUEUE_S, 7.0), (0.8, 8.2)):
        with qa.live(block=8192, ahead_s=ahead) as live:
            assert least < live.ends_within() < least + 3


@pytest.fixture
def impatient(monkeypatch):
    """A stop that waits 0.1 s, then 0.1 s more, and gives up."""
    real = LV.LiveSession.stop
    monkeypatch.setattr(LV.LiveSession, "ends_within", lambda self: 0.2, raising=False)
    monkeypatch.setattr(LV.LiveSession, "stop", lambda self, timeout=0.1: real(self, timeout))


def test_a_session_that_has_not_ended_keeps_the_analyzer_and_says_so(bench, impatient):
    qa, streams = bench
    live = qa.live(block=4096, queue_blocks=2)
    live.next_block()
    streams[0].close_gate.clear()
    with pytest.raises(TransferError, match="has not stopped"):
        with live:
            pass
    assert qa._live is live and live.running and isinstance(live.error, TransferError)
    for busy in (lambda: qa.record(4096), lambda: qa.set_input_range(6), lambda: qa.live(block=4096)):
        with pytest.raises(QA403Error, match="live session is running"):
            busy()
    # an error on the way out isn't covered up by this one
    with pytest.raises(KeyError):
        with live:
            raise KeyError("the run's own")
    streams[0].close_gate.set()
    assert ended(live) and qa._live is None and len(qa.record(4096).left) == 4096


def test_a_run_whose_stream_does_not_end_fails_and_says_why(bench, impatient, monkeypatch):
    qa, streams = bench
    monkeypatch.setattr(POP, "_settle", lambda ctx: {})

    def progress(k, n, msg):
        if k > n // 2:
            streams[0].close_gate.clear()
    s = ST.validate_patch(ST.defaults(), {"pop": {"duration": 2.0, "range": 42}})
    with pytest.raises(TransferError, match="has not stopped"):
        POP.acquire(E.Ctx(qa, s, progress=progress))


def test_the_losses_wait_for_the_last_arrivals_to_be_judged(monkeypatch):
    """A loss is held for 5 s of arrivals, or until nothing more comes. The thread that judges it is held up there."""
    fake = FakeAnalyzer(noise=False)
    qa = QA403(fake, relock_s=0, sample_rate=FS, settle_s=0.0)
    qa.connect()
    gate, at_end, real = threading.Event(), threading.Event(), LV.Losses.end

    def end(self):
        at_end.set()
        gate.wait(20)
        real(self)
    monkeypatch.setattr(LV.Losses, "end", end)
    fake.lose = [(10 * CHUNK, 9216, "pause")]
    live = qa.live(block=8192, keep_when_full=True)
    for _ in range(5):
        live.next_block()
    stopper = threading.Thread(target=live.stop, daemon=True)
    stopper.start()
    assert at_end.wait(10)
    out = []
    asker = threading.Thread(target=lambda: out.append(live.losses(5 * 8192)), daemon=True)
    asker.start()
    asker.join(0.3)
    early = list(out)
    gate.set()
    asker.join(10), stopper.join(10)
    assert early == [] and [(e["frame"], e["frames"]) for e in out[0]] == [(6 * CHUNK, 9216)]       # 4 transfers pass before frame 0


def writes_and_closes(fake, streams):
    """What the transport is asked for from here on, in order: each register, "stream closed" and "transport closed"."""
    seen, write, close, stream_close = [], fake.write_register, fake.close, streams[-1].st.close
    fake.write_register = lambda reg, value: (seen.append(reg), write(reg, value))[1]
    fake.close = lambda: (seen.append("transport closed"), close())[1]
    streams[-1].st.close = lambda: (stream_close(), seen.append("stream closed"))[0]
    return seen


@pytest.mark.parametrize("stopped_before", [False, True])
def test_closing_the_analyzer_waits_for_a_stream_that_is_still_open(bench, impatient, stopped_before):
    """The stream's close is held past stop()'s wait: no register is written and the connection isn't closed under the
    session's thread. Both are done as the stream has closed, by that thread."""
    qa, streams = bench
    live = qa.live(block=4096, queue_blocks=2)
    live.next_block()
    streams[0].close_gate.clear()
    if stopped_before:
        live.stop()
    seen = writes_and_closes(qa.transport, streams)
    with pytest.raises(TransferError, match="has not stopped, so the connection is still open"):
        qa.close()
    assert seen == [] and qa.transport.is_open and not qa.connected and live.running
    with pytest.raises(QA403Error):
        qa.connect()                                               # (not while the old stream is open on it)
    streams[0].close_gate.set()
    assert ended(live) and qa._live is None and not qa.transport.is_open
    assert seen == [P.REG_STREAM, "stream closed", P.REG_STREAM, P.REG_OUTPUT_RANGE, P.REG_INPUT_RANGE, "transport closed"]
    qa.close()                                                     # and once more does nothing
    assert seen[-1] == "transport closed" and seen.count("transport closed") == 1


def test_closing_the_analyzer_ends_a_session_that_can_end_first(bench):
    qa, streams = bench
    live = qa.live(block=4096, queue_blocks=2)
    live.next_block()
    seen = writes_and_closes(qa.transport, streams)
    qa.close()
    assert ended(live) and seen.index("stream closed") < seen.index("transport closed") == len(seen) - 1


def test_the_app_lets_go_of_an_analyzer_whose_stream_has_not_stopped_and_says_what_is_left(tmp_path, impatient, monkeypatch):
    monkeypatch.setattr(POP, "_settle", lambda ctx: {})
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Left open")
    c.connect()
    c.patch_settings({"pop": {"duration": 2.0, "range": 42}, "analyzer": {"settle": 0.1}})
    fake, streams = c.qa.transport, []
    real = fake.open_stream

    def open_stream(*a, **k):
        streams.append(Planted(real(*a, **k)))
        streams[-1].close_gate.clear()
        return streams[-1]
    fake.open_stream = open_stream
    try:
        j = c.wait_job(c.run("pop")["id"], 60)
        assert j["state"] == "failed" and "has not stopped" in j["error"]
        c.disconnect()
        assert c.qa is None and fake.is_open and any("the connection is still open" in e["text"] for e in c.log())
    finally:
        c.shutdown()
        [st.close_gate.set() for st in streams]
    assert until(lambda: not fake.is_open)


@pytest.mark.parametrize("what", ["the queue", "the thread", "the blocks of a tone"])
def test_a_stream_is_closed_where_what_it_needs_cannot_be_made(bench, monkeypatch, what):
    """No memory, or no thread to be had, just as the stream has opened."""
    qa, streams = bench
    was = sys.getswitchinterval()

    def none(*a, **k):
        raise MemoryError("none left (planted)")
    init = threading.Thread.__init__
    qa.arm(0.0)
    with monkeypatch.context() as mp:
        if what == "the queue":
            mp.setattr(LV, "_Way", none)
        elif what == "the thread":
            mp.setattr(threading.Thread, "__init__", lambda self, *a, **k: none() if k.get("name") == "qa403-live-blocks" else init(self, *a, **k))
        else:
            mp.setattr(LV, "_Blocks", none)
        with pytest.raises(MemoryError, match="planted"):
            with qa.live(block=4096, **(dict(tone_hz=1000.0, tone_dbv=-20.0) if what == "the blocks of a tone" else {})) as live:
                live.next_block()
    assert qa._live is None and not live.running and sys.getswitchinterval() == was
    assert all(st.st.closed for st in streams) and not qa.transport.is_streaming()
    assert len(qa.record(4096).left) == 4096


@pytest.mark.parametrize("name", ["qa403-live", "qa403-live-blocks"])
def test_a_thread_that_cannot_start_leaves_nothing_set(bench, monkeypatch, name):
    qa, streams = bench
    was, real = sys.getswitchinterval(), threading.Thread.start

    def start(self):
        if self.name == name:
            raise RuntimeError("can't start new thread")
        real(self)
    with monkeypatch.context() as mp:
        mp.setattr(threading.Thread, "start", start)
        with pytest.raises(RuntimeError, match="new thread"):
            with qa.live(block=4096, keep_when_full=True) as live:
                live.next_block()
    assert qa._live is None and sys.getswitchinterval() == was and all(st.st.closed for st in streams)
    assert len(qa.record(4096).left) == 4096
    with qa.live(block=4096) as live:
        assert live.next_block() is not None


def test_a_close_that_fails_ends_the_session_too(bench):
    qa, streams = bench
    live = qa.live(block=4096, queue_blocks=1, keep_when_full=True)
    assert until(lambda: live.stats.blocks >= 2)
    streams[0].close_error = TransferError("the close failed (planted)")
    live.stop()
    assert ended(live) and qa._live is None and "planted" in str(live.error)


# -- the switch interval -------------------------------------------------------------------------------------------------------

def test_the_interval_someone_else_set_meanwhile_stands():
    was = sys.getswitchinterval()
    try:
        with scheduling.quick_turns():
            assert sys.getswitchinterval() == pytest.approx(0.0005)
            sys.setswitchinterval(0.001)
        assert sys.getswitchinterval() == pytest.approx(0.001)
        with scheduling.quick_turns():
            with scheduling.quick_turns():
                pass
            assert sys.getswitchinterval() == pytest.approx(0.0005)
        assert sys.getswitchinterval() == pytest.approx(0.001)
    finally:
        sys.setswitchinterval(was)


def test_an_error_as_the_interval_is_taken_gives_it_back(monkeypatch):
    was, real = sys.getswitchinterval(), sys.setswitchinterval

    def interrupted(s):
        real(s)
        monkeypatch.setattr(sys, "setswitchinterval", real)
        raise KeyboardInterrupt
    monkeypatch.setattr(sys, "setswitchinterval", interrupted)
    try:
        with pytest.raises(KeyboardInterrupt):
            with scheduling.quick_turns():
                pass
        assert sys.getswitchinterval() == was and scheduling._sessions == 0
    finally:
        real(was)
        scheduling._sessions = 0


# -- the real transport's stream over the modelled device ----------------------------------------------------------------------

def usb_stream(depth=19, ahead=T.STREAM_QUEUE_S, make=LA.Device, **how):
    dev = make(FS, **how)
    t = T.UsbTransport()
    t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
    return T._UsbStream(t, depth, ahead), dev


@pytest.mark.parametrize("ep, live", [(P.EP_DATA_OUT, 10), (P.EP_DATA_IN, 11)])
def test_a_transfer_that_cannot_be_queued_is_taken_back_out(ep, live):
    """The sixth pair: its output refused, neither is in flight; its input refused, the output is, and plays."""
    st, dev = usb_stream(refuse=lambda e, k: (e, k) == (ep, 6))
    for _ in range(5):
        st.put(LA.SILENCE)
    with st.cv:                                                    # (nothing completes meanwhile)
        with pytest.raises(TransferError, match="queueing a live transfer"):
            st.put(LA.SILENCE)
        assert len(st.live) == live and st.pending_out == live - 5
    assert all(len(st.get()) == P.CHUNK_BYTES for _ in range(5))
    assert until(lambda: not st.live and st.pending_out == 0, 5)
    t0 = time.monotonic()
    st.close()
    assert time.monotonic() - t0 < 1.0 and st.stop_failed is None and dev.stops == 1


def run(refuse, seconds=2.0):
    qa, devices = LA.analyzer(FS, refuse=refuse)
    s = ST.validate_patch(ST.defaults(), {"pop": {"duration": seconds, "range": 42}})
    raw = POP.acquire(E.Ctx(qa, s))
    return raw, LA.numbers(qa, raw.arrays["L"], raw.arrays["R"]), devices[-1]


@pytest.mark.parametrize("ep", [P.EP_DATA_OUT, P.EP_DATA_IN])
def test_a_deeper_queue_that_is_refused_goes_on_with_what_it_reached(monkeypatch, ep):
    """The 40th transfer refused as the queue fills: 39 of 2048 frames are 416 ms (a few fewer where the first have already
    come back on a busy computer; never under the usual 19). Every frame is there, and the queue holds that many."""
    monkeypatch.setattr(POP, "_settle", lambda ctx: {})
    most = [0]

    def refuse(e, k):
        if e == P.EP_DATA_OUT:
            most[0] = max(most[0], k)
        return (e, k) == (ep, 40)
    raw, k, dev = run(refuse)
    assert np.array_equal(k, np.arange(8192, 8192 + 47 * 8192)) and dev.lost == [] and raw.meta["losses"] == []
    assert 203 <= raw.meta["queuedMs"] <= 416 and most[0] > 41
    r = POP.analyse(raw, ST.defaults())
    assert r["queuedMs"] == raw.meta["queuedMs"]


@pytest.mark.parametrize("at", [10, 19, 120])
def test_a_refusal_within_the_usual_queue_or_once_it_was_full_is_the_error_it_was(monkeypatch, at):
    monkeypatch.setattr(POP, "_settle", lambda ctx: {})
    with pytest.raises(TransferError, match="queueing a live transfer"):
        run(lambda e, k: (e, k) == (P.EP_DATA_OUT, at))


@pytest.mark.parametrize("ep", [P.EP_DATA_OUT, P.EP_DATA_IN])
def test_an_analyzer_that_is_gone_is_no_queue_that_is_full(ep):
    st, _dev = usb_stream(75, 0.8, refuse=lambda e, k: ConnectionError("no such device") if (e, k) == (ep, 40) else False)
    with pytest.raises(Unplugged):
        for _ in range(40):
            st.put(LA.SILENCE)
    st.close()


@pytest.mark.parametrize("ep", [P.EP_DATA_OUT, P.EP_DATA_IN])
@pytest.mark.parametrize("how", ["not found", "an I/O error, and it has left the bus"])
def test_an_analyzer_unplugged_as_the_queue_fills_is_said_to_be_unplugged(ep, how):
    st, dev = usb_stream(75, 0.8)

    def refuse(e, k):
        if (e, k) != (ep, 40):
            return False
        dev.gone = True
        return LA.NotFound("not found") if how == "not found" else True
    dev.refuse = refuse
    with pytest.raises(Unplugged):
        for _ in range(40):
            st.put(LA.SILENCE)
    assert st.depth == 75
    st.close()


class ByHand(LA.Device):
    """Its transfers complete only when the test lets them: those of the pairs under `upto`, and any that was cancelled."""

    def __init__(self, fs, **how):
        super().__init__(fs, **how)
        self.upto = 0

    def handleEventsTimeout(self, timeout):
        with self.lock:
            ready = [tr for _, tr in self.due if tr.idx < self.upto or tr.status]
            self.due = [x for x in self.due if x[1] not in ready]
        for tr in ready:
            tr.out = False
            tr.done(tr)
        time.sleep(0.0 if ready else 0.001)

    def pairs(self):
        """The pairs of which something is in flight."""
        with self.lock:
            return {tr.idx for _, tr in self.due}


@pytest.mark.parametrize("ep", [P.EP_DATA_OUT, P.EP_DATA_IN])
@pytest.mark.parametrize("done", [0, 5])
def test_a_shallower_queue_never_holds_more_pairs_than_its_depth(ep, done):
    """75 pairs asked for; the 40th's output, or its input, is refused, with `done` pairs already back. 39 - done whole pairs
    are in flight then, and that is the depth from there on, whatever completes when."""
    st, dev = usb_stream(75, 0.8, make=ByHand, refuse=lambda e, k: (e, k) == (ep, 40))
    for _ in range(39):
        st.put(LA.SILENCE)
    dev.upto = done
    assert until(lambda: len(dev.pairs()) == 39 - done and st.pending_out == 39 - done)
    put = st.put(LA.SILENCE)
    first = 39 if put is False else 40                             # the next pair's number; the 40th has its output in flight
    assert put is not (ep == P.EP_DATA_OUT) and st.depth == 39 - done == len(dev.pairs()) - (first - 39)

    enough = threading.Event()

    def feed():
        while not enough.is_set():
            try:
                st.put(LA.SILENCE)
            except TransferError as e:                             # (a busy computer may keep the test from letting any go for
                if "stopped taking samples" not in str(e):         # as long as a put waits: it is asked for again)
                    return
    feeder = threading.Thread(target=feed, daemon=True)
    feeder.start()

    def full(upto):
        """With the pairs under `upto` back, `depth` more can be queued, and the next waits."""
        assert until(lambda: st.next_put == upto + st.depth)
        time.sleep(0.1)
        assert st.next_put == upto + st.depth and len(dev.pairs()) <= st.depth
    for upto in (done + 2, done + 10, first, first + 100):
        dev.upto = upto
        full(upto)
    enough.set()
    dev.upto = 10 ** 9
    feeder.join(10)
    st.close()
    assert st.stop_failed is None


def test_the_wait_for_a_transfer_is_as_much_longer_as_the_queue(monkeypatch):
    for ahead, seconds in ((T.STREAM_QUEUE_S, 2.0), (0.8, 2.6)):
        st, _dev = usb_stream(75 if ahead > 0.2 else 19, ahead)
        waited = []
        with monkeypatch.context() as mp:
            mp.setattr(st, "cv", type("Cv", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: None,
                                                 "wait_for": lambda s, f, t=None: waited.append(t) or False})())
            with pytest.raises(TransferError, match="no input"):
                st.get()
        st.close()
        assert waited == [pytest.approx(seconds)]


def test_two_closes_at_once_stop_the_stream_once():
    st, dev = usb_stream()
    for _ in range(8):
        st.put(LA.SILENCE)                                         # 85 ms to play: both are in it by then
    both = [threading.Thread(target=st.close) for _ in range(2)]
    [t.start() for t in both]
    [t.join(10) for t in both]
    assert dev.stops == 1 and st.closed and not st.pump.is_alive()


def test_transfers_that_do_not_come_back_are_said(monkeypatch):
    monkeypatch.setattr(T, "PLAY_OUT_S", 0.1, raising=False)
    monkeypatch.setattr(T, "CANCEL_S", 0.1, raising=False)
    st, dev = usb_stream()
    st.put(LA.SILENCE)
    dev.stuck = True
    st.close()
    assert "2 transfers" in st.stop_failed and dev.stops == 1


def test_a_stream_that_could_not_be_stopped_is_said_with_the_recording(monkeypatch):
    monkeypatch.setattr(POP, "_settle", lambda ctx: {})
    qa, _ = LA.analyzer()
    real = T._UsbStream.close

    def close(self):
        real(self)
        self.stop_failed = "register 8 write failed: a pipe error"
    monkeypatch.setattr(T._UsbStream, "close", close)
    s = ST.validate_patch(ST.defaults(), {"pop": {"duration": 2.0, "range": 42}})
    raw = POP.acquire(E.Ctx(qa, s))
    r = POP.analyse(raw, s)
    assert len(raw.arrays["L"]) == 47 * 8192 and raw.meta["stopFailed"] == "register 8 write failed: a pipe error" == r["stopFailed"]
    text, = [c["text"] for c in r["checks"] if "could not be stopped" in c["text"]]
    assert "pipe error" in text


# -- other users of a session that only listens ----------------------------------------------------------------------------------

@pytest.mark.parametrize("plays", [{}, dict(tone_hz=1000.0, tone_dbv=-20.0)])
def test_a_block_carries_the_count_of_dry_queues_as_far_as_it_reaches(bench, plays):
    """The queue seen empty before transfer 30. The reader is past it by the time the first block is taken; and as it was
    seen, 18 of the transfers before it were still to be read: a block made of those is from before the interruption."""
    qa, streams = bench
    qa.arm(0.0)
    qa.transport.lose = [(30 * CHUNK, 0, "dry")]
    with qa.live(block=8192, queue_blocks=64, **plays) as live:
        assert until(lambda: streams and streams[0].got > 40)
        got = [live.next_block() for _ in range(9)]
    # block n ends with transfer 4 n + 7 (4 pass before frame 0): the sixth, 27; the seventh, 31
    assert [b.underruns for b in got] == [0] * 6 + [1] * 3


def test_continuous_mode_starts_its_average_again_with_the_block_after_the_interruption(tmp_path):
    """The stream ran dry once, and the reader knows it before the first block is taken. The first two blocks are from
    before, the next two from after."""
    from types import SimpleNamespace
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Interrupted")
    c.connect()
    c.patch_settings({"noise": {"fft": 8192, "range": 0, "avg": 8}})
    fs, rng = c.qa.sample_rate, np.random.default_rng(3)
    peaks, averaged, over = [], [], threading.Event()

    class Session:
        stats, error, running, settle_s = SimpleNamespace(underruns=1, dropped=0, blocks=0), None, True, 0.0
        made = 0

        def next_block(self):
            n, self.made = self.made, self.made + 1
            averaged.append([b[2] for b in c.live.blocks])
            if n == 4:
                over.set()
                return None
            x = 1e-5 * rng.standard_normal((2, 8192))
            return LV.LiveBlock(n, x[0], x[1], fs, 1, n * 8192, 0, None, None, None, None, 0.0, True, False, 0.01, None, "unbalanced",
                                time.monotonic(), underruns=int(n >= 2))

        def stop(self):
            self.running = False
    try:
        c.qa.live = lambda **k: Session()
        c.live_start("noise")
        real = c.live.reset_peak
        c.live.reset_peak = lambda: (peaks.append(1), real())[1]
        assert over.wait(30)
        assert averaged == [[], [0], [0, 8192], [16384], [16384, 24576]]
    finally:
        c.shutdown()


def test_the_384_khz_check_counts_the_dry_queues_up_to_its_last_block(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(CK, "STREAM_S", 3 * CK.STREAM_BLOCK / 384000)

    class Live:
        stats, error = SimpleNamespace(underruns=0), None
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *a: None  # noqa: E731

        def next_block(self, timeout=None, n=[0]):
            self.stats.underruns = 7                               # the reader is already past the last block wanted
            n[0] += 1
            return SimpleNamespace(index=n[0] - 1, segment=1, frame_start=(n[0] - 1) * CK.STREAM_BLOCK, left=np.zeros(CK.STREAM_BLOCK),
                                   at=n[0] * CK.STREAM_BLOCK / 384000, underruns=2 if n[0] == 3 else 0)
    out, _rate = CK._stream(SimpleNamespace(qa=SimpleNamespace(sample_rate=384000, live=lambda **k: Live())))
    assert out["stalls"] == 2 == out["lost"]


def test_blocks_that_cannot_be_made_are_an_error_at_once_and_no_late_block(bench, monkeypatch):
    """The stream goes on being read, and its close is held: what failed is told all the same."""
    qa, streams = bench
    planted = MemoryError("no room for a block (planted)")

    def broken(*a, **k):
        streams[0].close_gate.clear()
        raise planted
    monkeypatch.setattr(P, "adc_to_volts", broken)
    live = qa.live(block=8192)
    with pytest.raises(MemoryError, match="planted"):
        live.next_block(timeout=3.0)
    assert live.error is planted
    streams[0].close_gate.set()
    live.stop()


def test_a_block_of_the_stretch_before_a_tone_has_nothing_of_the_tone(monkeypatch):
    """The tone is asked for while blocks of the stream before it are still being made: they are read as what they are,
    blocks with nothing playing, and not held to the limit that a tone that plays is held to."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=True)
    qa = QA403(fake, relock_s=0, settle_s=0.0, sample_rate=FS)
    qa.connect()
    qa.arm(0.0)
    held, go, real, looked = threading.Event(), threading.Event(), P.adc_to_volts, []

    def slow(*a, **k):
        held.set()
        go.wait(10)
        return real(*a, **k)
    monkeypatch.setattr(P, "adc_to_volts", slow)
    monkeypatch.setattr(qa, "_inputs_read", lambda peaks: looked.append(threading.current_thread().name) and False)
    with qa.live(block=4096, queue_blocks=256) as live:
        assert held.wait(10)
        live.set_tone(1000.0, -20.0, "L")
        assert until(lambda: live._tone is not None)
        go.set()
        blocks = []
        while not (blocks and blocks[-1].segment == 2):
            blocks.append(live.next_block())
    first = [b for b in blocks if b.segment == 1]
    assert first and all((b.tone_hz, b.tone_dbv, b.channels, b.output_range, b.output_wiring) == (None,) * 5 for b in first)
    assert "qa403-live-blocks" not in looked

