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
