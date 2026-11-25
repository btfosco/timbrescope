"""A DAC feed never starts once a stop has been asked for (the hookup withdrawn) [docs/api.md, Hookup]: dac.run.Runner
checks the stop as the last thing before it starts the stream, after telling its progress, and under the gate the
controller withdraws the hookup under, on both the plain path and the path between two pilots [design 8.5].

The runner here plays to a stream that only notes what it is asked to play; the analyzer is a stand-in that is never
reached. The progress callback stands in for the window being told: the hookup is withdrawn while it runs."""
import threading

import numpy as np
import pytest

from dac import model as M
from dac import run as RUN
from dac import signals

RATE = 48000


class _Stream:
    def __init__(self):
        self.played = []

    def play(self, feed, loop=False):
        self.played.append(feed)

    def stop(self):
        pass


class _Analyzer:
    sample_rate = 48000
    input_range = 0

    def record(self, n):                    # never reached: the run stops before anything is recorded
        raise AssertionError("recorded after the hookup was withdrawn")


def _runner(gate=None):
    stop = threading.Event()
    stream = _Stream()

    def progress(k, n, words):
        stop.set()                           # the hookup is withdrawn while the window is being told
    kw = {"gate": gate} if gate is not None else {}
    r = RUN.Runner(_Analyzer(), stream, progress=progress, should_stop=stop.is_set, **kw)
    return r, stream


def _sine():
    return signals.make(M.spec("sine", RATE, bits=24, freq=997.0, level=-20.0))


def test_the_plain_path_starts_no_feed_after_a_withdrawal_during_its_progress():
    r, stream = _runner()
    sent = _sine()
    with pytest.raises(RUN.Stopped):
        r._play(RUN.Plan("t20", sent.spec, seconds=0.2, ranges="one"), sent)
    assert stream.played == []


def test_the_pilot_path_starts_no_feed_after_a_withdrawal_during_its_progress():
    r, stream = _runner()
    sent = _sine()
    codes = np.zeros((4800, 2), dtype=np.int64)
    with pytest.raises(RUN.Stopped):
        r._take_pilots(RUN.Plan("t20", sent.spec, seconds=0.2, ranges="one", pilots=True), sent, codes, RATE, 0.0,
                       0.2)
    assert stream.played == []


def test_the_last_check_and_the_feeds_start_are_taken_under_the_gate():
    """The check and the start happen while the gate is held, so a withdrawal that takes the gate either comes first
    (and nothing plays) or after the feed has started (a play already under way, which the next check stops)."""
    held = []

    class _Gate:
        def __init__(self):
            self.lock = threading.RLock()
            self.depth = 0

        def __enter__(self):
            self.lock.acquire()
            self.depth += 1

        def __exit__(self, *a):
            self.depth -= 1
            self.lock.release()
    gate = _Gate()
    stop = threading.Event()
    stream = _Stream()
    stream.play = lambda feed, loop=False: held.append(gate.depth)
    asked = []

    def should_stop():
        asked.append(gate.depth)
        return stop.is_set()
    r = RUN.Runner(_Analyzer(), stream, should_stop=should_stop, gate=gate)
    sent = _sine()
    r._play(RUN.Plan("t20", sent.spec, seconds=0.2, ranges="one"), sent)
    try:                                     # and the path between two pilots
        r._take_pilots(RUN.Plan("t20", sent.spec, seconds=0.2, ranges="one", pilots=True), sent,
                       np.zeros((4800, 2), dtype=np.int64), RATE, 0.0, 0.2)
    except AssertionError:
        pass                                 # the stand-in analyzer: reached only after the feed has started
    assert held == [1, 1]
    assert asked and asked[-1] == 1
