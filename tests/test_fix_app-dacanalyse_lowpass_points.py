"""[design F4/F5 5]: what a part's points say of the remainder's averaging is what the readings used. A low-pass band
sum from 20 Hz (dac.clock.coherent.band_sum's lowpass: THD+N, dynamic range, idle noise, DSD THD+N) reads a short
record in longer blocks than the default, and so fewer (dac.clock.coherent.lowpass_block); the part's points then
give that block's points, blocks, overlap and effective averages as "lowpassBlock" beside the default block's.

Half a second at 192 kHz (96000 samples): the default block is 16384 points, the low-pass one 32768
(192000 x 2.5 / 20 = 24000, the next power of two), 4 blocks against 10. Three seconds: the two are the same and
"lowpassBlock" is None."""
import types

import numpy as np
import pytest

from app import dacanalyse as DA
from dac.clock import coherent as C

FS = 192000


def _part(seconds):
    n = int(seconds * FS)
    return types.SimpleNamespace(split=types.SimpleNamespace(remainder={"L": np.zeros(n), "R": np.zeros(n)}),
                                 grid=types.SimpleNamespace(fs=FS))


def test_a_half_second_record_gives_the_low_pass_block_beside_the_default():
    e = DA._remainder_points(_part(0.5))
    assert e["remainderPoints"] == C.remainder_block(96000, FS) == 16384
    assert C.lowpass_block(96000, FS, 20.0) == 32768
    lp = e.get("lowpassBlock")
    assert isinstance(lp, dict), e
    nb, blocks, ov, eff = DA._remainder_averages(96000, FS, DA.REMAINDER_WINDOW, 32768)
    assert lp == {"remainderPoints": 32768, "remainderBlocks": blocks, "overlapPct": pytest.approx(100.0 * ov),
                  "effectiveAverages": pytest.approx(eff)}
    assert lp["remainderBlocks"] < e["remainderBlocks"] and lp["effectiveAverages"] < e["effectiveAverages"]


def test_a_long_record_has_no_low_pass_block_of_its_own():
    e = DA._remainder_points(_part(3.0))
    assert C.lowpass_block(3 * FS, FS, 20.0) is None
    assert e["lowpassBlock"] is None and e["remainderPoints"] == C.remainder_block(3 * FS, FS)


def test_a_part_not_split_has_none():
    e = DA._remainder_points(types.SimpleNamespace(split=None, grid=None))
    assert e["lowpassBlock"] is None and e["remainderPoints"] is None
