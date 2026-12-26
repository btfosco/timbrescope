"""What was still wrong with single acquisitions that may have lost frames, each by the shortest case that shows it (issue #11):
an empty queue that late arrivals hide, times that only leave room for a loss, a reading made again that its caller then
refuses, counts of readings that a stop leaves out, and transfers that come back late. Planted times and the simulated
analyzer; the model of the device is tests/test_single_arrivals.py's."""
import pytest

from app import engine as E
from qa403 import acquisitions as A
from qa403 import protocol as P
from qa403 import sweep as SW
from qa403 import transport as T
from qa403.arrivals import of_acquisition
from qa403.errors import Silenced, TransferError
from tests import late_analyzer as LA
from tests.test_drive import amp, amp_settings
from tests.test_single_arrivals import CHUNK, LEAD, device, near, told
from tests.test_single_repeats import _native_dir, analyzer, made  # noqa: F401


# -- what the hand-overs show ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fs, count, k", [(192000, 28, 4), (384000, 54, 8)])
def test_a_queue_that_ran_dry_is_told_where_the_first_arrivals_say_the_analyzer_began_late(fs, count, k):
    """Everything before transfer k is noticed 252 ms late, evenly, and k is handed over 250 ms after those before it had
    ended. Either the analyzer began 252 ms late or 250 ms are missing: it is told, with 250 ms as the most."""
    times, lost = device(count, fs, {k: 0.25 + k * CHUNK / fs}, frozen=False, late={j: 0.252 if j < k else 0.006 for j in range(count)})
    assert [j for j, _ in lost] == [k] and lost[0][1] == pytest.approx(0.25 * fs, rel=0.01)
    e, = of_acquisition(fs, times, LEAD[fs] * CHUNK, (count - 2 * LEAD[fs]) * CHUNK)
    assert e["frame"] == 0 and e["frames"] is None and lost[0][1] - 100 < e["withinFrames"] < lost[0][1] + 0.002 * fs


def test_an_analyzer_that_began_late_for_a_while_is_believed():
    """The same start, seen in a quarter of a second of even arrivals: a hold-up shorter than what is queued is none."""
    for k in (40, 60, 90):
        times, lost = device(120, 192000, {k: 0.15}, start=0.1, frozen=False)
        assert lost == [] and told(times, 192000) == []


def test_only_a_step_before_one_of_the_first_five_transfers_is_excused():
    """Arrivals 10 ms later from one transfer on, at 48 kHz: 480 frames, under half a transfer."""
    at = lambda k: told(device(60, 48000, late={j: 0.01 for j in range(k, 60)})[0], 48000)          # noqa: E731
    assert at(4) == [] and at(5) == [(5, 480)]


@pytest.mark.parametrize("after_s, is_told", [(-0.0005, False), (0.0001, False), (0.0005, True)])
def test_a_hand_over_as_the_queue_ends_counts_as_late_from_a_quarter_of_a_millisecond_on(after_s, is_told):
    one = CHUNK / 192000
    times, lost = device(60, 192000, {30: 18 * one + after_s}, frozen=False)
    assert len(lost) == (after_s > 0)
    got = told(times, 192000)
    near(got, lost, 10) if is_told else None
    assert bool(got) == is_told


def test_a_computer_that_notices_everything_a_little_later_from_the_start_is_no_loss():
    """6 ms from transfer 4 on, of 28 at 192 kHz: 1152 frames, half a transfer (1024) but for 1 ms (192). From there on it can't
    be told from a pause of the analyzer's own, and is told."""
    def at(s):
        times, lost = device(28, 192000, late={j: s for j in range(4, 28)})
        assert lost == []
        return told(times, 192000)
    assert at(0.006) == [] and at(0.007) == [(4, 1344)]


# -- a second one that the caller would have refused ------------------------------------------------------------------------------------

def test_a_probe_that_gives_no_gain_is_not_made_again(made, monkeypatch):
    qa, _ = analyzer()
    probe = lambda: E.probe_gain(E.Ctx(qa, E.ST.defaults()), -10.0, 1000.0, "L")                     # noqa: E731
    probe()
    n, last = len(made), made[-1]["n"]
    made.lose = lambda e, before: e["n"] == last and not before
    del made[:]
    probe()
    assert len(made) == n + 1                                                  # one that gives the gain is
    monkeypatch.setattr(E, "PROBE_NOISY_DB", -300.0)                            # every reading is mostly noise
    del made[:]
    with pytest.raises(E.MeasureError, match="no gain to set the level from"):
        probe()
    assert len(made) == n


def test_a_level_that_the_device_gives_only_by_clipping_is_not_played_again(made):
    qa, _ = amp(gain_db=20.0, clip_v=1.0)
    s = amp_settings(drive="Output volts", outV=2.0)

    def refused():
        del made[:]
        with pytest.raises(E.MeasureError, match="clipping"):
            E.acquire_thd(E.Ctx(qa, s))
        return len(made), made[-1]["dbv"]
    n, last = refused()
    made.lose = lambda e, before: e["dbv"] == last
    assert refused() == (n, last)


def test_a_level_above_the_ceiling_is_refused_before_the_reading_is_made_again(made):
    qa, _ = analyzer()
    set_to = lambda top: E.trim_level(E.Ctx(qa, E.ST.defaults()), {"targetDbv": -10.0, "text": "0.316 V", "ceilingDbv": top}, -11.0,  # noqa: E731
                                      1000.0, "L")
    set_to(0.0)
    n = len(made)
    made.lose = lambda e, before: not before
    del made[:]
    set_to(0.0)
    assert len(made) == 2 * n and all(e["rec"].repeated for e in made[1::2])                          # each is made again
    del made[:]
    with pytest.raises(E.MeasureError, match="above the -10.5 dBV ceiling"):
        set_to(-10.5)
    assert len(made) == 1


# -- the counts of a sweep's step ---------------------------------------------------------------------------------------------------------

def test_a_stop_before_a_reading_is_taken_on_a_higher_range_leaves_nothing_of_it(made):
    qa, _ = analyzer()
    stop = []

    def lose(e, before):
        if e["dbv"] == -20.0:
            e["rec"].overloaded = True
            stop.append(1)
        return e["dbv"] == -20.0
    made.lose = lose
    with A.counted() as t:
        got = SW.level_sweep(qa, [-40.0, -30.0, -20.0], 1000.0, n=16384, input_range="auto", should_stop=lambda: bool(stop))
    assert len(got.steps) == 2 and got.stop_reason == "cancelled" and stop
    assert t == {"repeated": 0, "withLosses": 0, "losses": []}


def test_the_first_reading_of_a_step_that_settles_is_not_made_again(made):
    """The next one follows it at once, as every other: the lossy one agrees with none."""
    qa, _ = analyzer()
    made.lose = lambda e, before: before == 0
    with A.counted() as t:
        SW.level_sweep(qa, [-20.0], 1000.0, n=16384, input_range=6, settle_db=0.1, settle_tries=5)
    assert [bool(e["rec"].losses) for e in made] == [True, False, False] and not any(e["rec"].repeated for e in made)
    assert t == {"repeated": 0, "withLosses": 0, "losses": []}


# -- transfers that come back late ----------------------------------------------------------------------------------------------------------

class Stuck(LA.Device):
    """Transfers that stay out from the seventh time the run asks whether to stop; `freed`: until the analyzer is told to."""
    freed, stop_asks = True, 0

    def bulkWrite(self, ep, data, timeout):
        if self.freed and data == P.pack_write(P.REG_STREAM, P.STREAM_STOP):
            self.stuck = False
        return super().bulkWrite(ep, data, timeout)

    def stop(self):
        self.stop_asks += 1
        self.stuck = self.stop_asks > 6
        return self.stuck


def held(freed):
    dev, t = Stuck(48000), T.UsbTransport()
    dev.freed = freed
    t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
    return dev, t


def test_transfers_that_come_back_once_the_stream_is_stopped_keep_the_connection():
    """They stay out for the 2 s that a stop waits for them, and come back once the analyzer is told to stop."""
    dev, t = held(True)
    with pytest.raises(Silenced):
        t.stream(bytes(16 * P.CHUNK_BYTES), 5, stop=dev.stop)
    assert t.undrained == 0 and len(dev.ended) == len(dev.handed)
    assert len(t.stream(bytes(8 * P.CHUNK_BYTES), 5)) == 8 * P.CHUNK_BYTES


def test_transfers_that_never_come_back_end_the_use_of_the_connection():
    """The stopped recording says that it was stopped; the next one is refused before anything of it is queued."""
    dev, t = held(False)
    with pytest.raises(Silenced):
        t.stream(bytes(16 * P.CHUNK_BYTES), 5, stop=dev.stop)
    out, handed = t.undrained, len(dev.handed)
    assert out > 0
    with pytest.raises(TransferError, match=f"^{out} USB transfers did not finish after the analyzer was told to stop"):
        t.stream(bytes(8 * P.CHUNK_BYTES), 5)
    assert len(dev.handed) == handed                                             # nothing more is queued
