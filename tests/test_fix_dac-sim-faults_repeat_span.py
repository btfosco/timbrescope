"""apply() of a repeat on a finite array of codes: a block within the codes is played twice, a block that starts at
or after their end leaves them unchanged, and a block their end cuts is refused, never an index error."""
import numpy as np
import pytest

from dac.sim.faults import apply, fault


def _codes():
    return np.array([[1, -1], [2, -2], [3, -3], [4, -4]], dtype=np.int64)


def test_last_whole_block_is_played_twice():
    c = _codes()
    r = apply(c, 16, fault("repeat", at=2, count=2))
    assert r.tolist() == np.concatenate([c, c[2:4]]).tolist()
    # the same with the codes taken from a later frame
    r = apply(c, 16, fault("repeat", at=12, count=2), start=10)
    assert r.tolist() == np.concatenate([c, c[2:4]]).tolist()


@pytest.mark.parametrize("at,start", [(4, 0), (9, 0), (14, 10), (40, 10)])
def test_block_at_or_past_the_end_leaves_the_codes(at, start):
    c = _codes()
    assert apply(c, 16, fault("repeat", at=at, count=1), start=start).tolist() == c.tolist()
    assert apply(c[:, 0], 16, fault("repeat", at=at, count=3), start=start).tolist() == c[:, 0].tolist()


@pytest.mark.parametrize("at,count,start", [(3, 2, 0), (2, 5, 0), (0, 5, 0), (13, 2, 10)])
def test_block_cut_by_the_end_is_refused(at, count, start):
    with pytest.raises(ValueError, match="end"):
        apply(_codes(), 16, fault("repeat", at=at, count=count), start=start)
