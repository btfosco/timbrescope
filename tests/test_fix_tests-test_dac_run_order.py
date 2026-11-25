"""The bench of test_dac_run [design T3, T7] is the same whatever ran before it: a case captures the same samples alone
and after another case at the same capture rate. The analyzer's noise comes from its seed and the number of the stream
(qa403.fake), so an analyzer shared between cases gave each case noise that depended on the cases run before it."""
import numpy as np

from dac import run as RUN
from test_dac_run import Bench, _native_dir, _sine, state_root  # noqa: F401  (the bench of the runner's tests)


def _case(root, ppm):
    """A [design T3] part's capture, on the bench as those tests build it."""
    b = Bench(root, fs=48000, ppm=ppm, range_dbv=6)
    try:
        cap = b.runner(first_on_top=False).capture(RUN.Plan("t1", _sine(), seconds=1.0, ranges="one"))
    finally:
        b.close()
    return cap


def test_a_case_captures_the_same_samples_after_another_case_at_its_rate(state_root):
    alone = _case(state_root, -123.7)
    _case(state_root, 50.0)                           # another case at the same capture rate
    again = _case(state_root, -123.7)
    assert len(alone.left) == len(again.left)
    assert np.array_equal(alone.left, again.left) and np.array_equal(alone.right, again.right)
