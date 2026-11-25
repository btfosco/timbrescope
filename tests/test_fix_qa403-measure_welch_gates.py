"""The gates' count of averages follows Welch's pairwise count whenever any two blocks of a record overlap [design
F4/F5 5], not only when the median step between starts is under a block: starts 0, h, h + N, h + 2N (h = N/8) have a
median step of a whole block, and their four blocks, two of them overlapping, are about 2.9 averages, not 4. And the
pairwise count walks the blocks without copying what is left of the list at each one."""
import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000
N = 8192
H = N // 8


def _pairwise(win, starts):
    # independent of the code under test: every pair at its own separation, the overlap correlation squared
    w = M.window(win, N)
    den = 0.0
    for si in starts:
        for sj in starts:
            d = abs(si - sj)
            den += 0.0 if d >= N else float(np.dot(w[:N - d], w[d:]) / np.dot(w, w)) ** 2
    return len(starts) ** 2 / den


@pytest.mark.parametrize("win", ["rect", "hann"])
def test_one_overlapping_pair_among_blocks_a_record_apart(win):
    starts = [0, H, H + N, H + 2 * N]
    assert E.block_hop(starts, [0] * 4, N) == N                # the median step: a whole block
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(N) for i in range(4)], FS, win)
    E.effective_averages(sp, starts, [0] * 4)
    want = _pairwise(win, starts)
    assert sp.effective == pytest.approx(want, rel=1e-9)
    assert sp.averages == max(1, int(round(want))) == 3


def test_blocks_that_never_overlap_keep_their_number():
    starts = [0, N, 3 * N, 4 * N]
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(N) for i in range(4)], FS, "hann")
    E.effective_averages(sp, starts, [0] * 4)
    assert sp.effective == pytest.approx(4.0) and sp.averages == 4


class _Counted(list):
    """The blocks' order as effective_averages_at builds it, counting the work done on it: entries read by index and
    entries copied by slices."""
    work = 0

    def __getitem__(self, key):
        got = list.__getitem__(self, key)
        _Counted.work += len(got) if isinstance(key, slice) else 1
        return got


def _work(m, monkeypatch):
    w = M.window("hann", 64)
    starts = [64 * 2 * i for i in range(m)]
    starts[1] = 1                                              # uneven: the pairwise sum, not the even shortcut
    monkeypatch.setattr(M, "sorted", lambda *a, **k: _Counted(sorted(*a, **k)), raising=False)
    _Counted.work = 0
    M.effective_averages_at(w, starts)
    return _Counted.work


def test_the_pairwise_count_grows_with_the_blocks_not_their_square(monkeypatch):
    # the work counted, not the seconds: a busy machine cannot change it
    small, big = _work(4000, monkeypatch), _work(64000, monkeypatch)
    assert 0 < small <= 2 * 4000 and 0 < big <= 2 * 64000     # about one read per block; a suffix copy is m^2 / 2
    assert big / small < 20                                     # 16 times the blocks: linear is 16, the square 256
