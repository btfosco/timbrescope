"""The points test of test_dac_app_record reads its expected block figures from the result it checks, not from
whatever part of the same name the in-process analysis cache happens to hold first [design F4/F5 5]."""
import types

import numpy as np

from app import dacanalyse as DA
import test_dac_app_record as REC
from test_dac_app_record import reach_raw  # noqa: F401
from test_dac_app_analyse import _native_dir  # noqa: F401


def test_the_points_test_ignores_a_stale_same_name_part_in_the_cache(reach_raw):  # noqa: F811
    """A pair:mod left over from an earlier analysis (one period at 48 kHz, 8192 samples) sits first in the cache;
    the points test, run on the 96 kHz session, must still check the figures against that session's record."""
    stale = types.SimpleNamespace(name="pair:mod", grid=types.SimpleNamespace(fs=48000, period=8192, periods=1),
                                  split=types.SimpleNamespace(remainder={"L": np.zeros(8192), "R": np.zeros(8192)}))
    key = ("pair:mod", "stale")
    with DA._CACHE_LOCK:
        DA._CACHE[key] = (stale, None, False)
        DA._CACHE.move_to_end(key, last=False)
    try:
        REC.test_each_part_s_points_carry_the_default_block_s_and_each_procedure_s_own(reach_raw)
    finally:
        with DA._CACHE_LOCK:
            DA._CACHE.pop(key, None)
