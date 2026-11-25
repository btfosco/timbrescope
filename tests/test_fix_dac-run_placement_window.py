"""Placing a capture against the signal as sent looks for the match within ALIGN_MOST_S either side of where the
stream's count puts it, no further [design 8.5]: a match at either end of that span is flagged as one, a match beyond
it is not taken, and the offset from the estimate is reported. Synthetic noise on one clock; no device."""
import numpy as np
import pytest

from dac import model as M
from dac import run as RUN

RATE = 8000
EST = 3 * RATE                       # the feed frame the stream's count puts at capture frame 0
N = RATE                             # one second of capture
MOST = int(round(RUN.ALIGN_MOST_S * RATE))


@pytest.fixture(scope="module")
def feed():
    return np.random.default_rng(11).standard_normal((8 * RATE, 2))


def _capture(feed, *matches):
    """A capture holding the feed from EST + d on, times g, for each (d, g)."""
    x = np.zeros((N, 2))
    for d, g in matches:
        x += g * feed[EST + d:EST + d + N]
    return x


def _place(feed, x):
    fit = M.ClockFit(RATE, RATE, (0.0, 1.0, 0.0))
    out, how = RUN._placed(x[:, 0], x[:, 1], fit, RUN._array_frames(feed), float(EST))
    return int(round(out.a[0] * RATE)) - EST, how


@pytest.mark.parametrize("d,edge", [(0, False), (MOST // 2, False), (-MOST // 2, False), (MOST, True),
                                    (-MOST, True)])
def test_a_match_inside_the_span_is_found_and_its_offset_reported(feed, d, edge):
    got, how = _place(feed, _capture(feed, (d, 1.0)))
    assert got == d
    assert how["offsetFrames"] == d
    assert how["atEdge"] is edge, how


def test_a_stronger_match_just_beyond_the_early_end_is_not_taken(feed):
    """0.35 s early, beyond the 0.25 s either side: the weaker match inside the span is the one taken."""
    early = -int(round(0.35 * RATE))
    got, how = _place(feed, _capture(feed, (early, 1.0), (-MOST // 3, 0.5)))
    assert got == -MOST // 3, how
    assert abs(how["offsetFrames"]) <= MOST


def test_a_match_only_beyond_the_early_end_is_flagged_not_taken_as_inside(feed):
    early = -int(round(0.35 * RATE))
    got, how = _place(feed, _capture(feed, (early, 1.0)))
    assert got != early
    assert abs(how["offsetFrames"]) <= MOST
