"""The block check's word covers the whole record [design 7.3]. A record of 1.10 s holds six whole blocks of 0.17 s
from its start, 1.02 s; a frame played twice at 1.05 s, past them, must not leave the record "confirmed"."""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import blocks as BK

FS = 48000
RATE = 48000
F_TONE = 997.0
FIT = M.ClockFit.of(FS, RATE, ppm=37.3)


def _record(seconds, slip_at_s=None, slip_frames=0, seed=5):
    n = int(round(seconds * FS))
    t = np.arange(n) / FS
    tau = FIT.dac_time(np.arange(n))
    if slip_at_s is not None:
        tau = tau + (t >= slip_at_s) * slip_frames / RATE
    rng = np.random.default_rng(seed)
    return 2.0 * math.sqrt(2.0) * 0.9 * np.cos(2 * np.pi * F_TONE * tau) + 2e-6 * rng.standard_normal(n)


def test_a_clean_record_with_a_tail_is_confirmed():
    rep = BK.block_check(_record(1.10), FS, F_TONE, FIT)
    assert rep.word == "confirmed", rep.text


@pytest.mark.parametrize("slip_frames", [-1, 1])
def test_a_slip_past_the_last_whole_block_is_not_confirmed(slip_frames):
    rep = BK.block_check(_record(1.10, 1.05, slip_frames), FS, F_TONE, FIT)
    assert rep.blocks * rep.block_s < 1.05            # the slip lies past the blocks read from the start
    assert rep.word != "confirmed", rep.text
    assert rep.word == "failed", rep.text
