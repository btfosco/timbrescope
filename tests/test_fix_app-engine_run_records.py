"""A Level & distortion run of more than 2^22 frames is taken in several records, each restarting at the same frames
(the record's lead-in), and no record writes its segment. The pairwise count took blocks at one start as one block:
64 x 128k read as 32 averages in effect, 0-100 % overlap. Where each average is its own capture the overlap is nought
and the effective number is the number set [design F4/F5 5]; overlapping live blocks keep their Welch count."""
from types import SimpleNamespace

import numpy as np
import pytest

from app import engine as E
from app import readings
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000


@pytest.fixture
def qa():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


def test_a_run_in_two_records_counts_every_block(qa):
    # the default FFT, 131072, with 64 averages: two records of 32, each starting at its lead-in
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 131072, "avg": 64, "range": 0, "xtalk": "Off"}})
    raw = E.ACQUIRE["thd"](E.Ctx(qa, s))
    st = raw.meta["block_starts"]
    assert len(st) == 64 and st[32] == st[0] and raw.meta.get("block_segments") is None
    r = E.ANALYSE["thd"](raw, s)
    assert r["effectiveAverages"] == 64 and r["overlapPct"] == 0 and "overlapRangePct" not in r
    row = next(x for x in readings.readings_rows("thd", r, None) if x[0] == readings.AVERAGING_LABEL)
    assert row[1] == readings.averaging_text(0.0, 64, 64) and "each block its own capture" in row[1]


@pytest.mark.parametrize("n,per,records", [(131072, 32, 2), (1048576, 4, 2), (65536, 64, 2), (262144, 16, 2), (524288, 8, 2)])
def test_repeated_starts_are_separate_records(n, per, records):
    # the FFT sizes whose runs at 8M frames take two records of 2^22 frames, each block starting a lead-in on
    lead = 2048
    starts = [lead + j * n for _ in range(records) for j in range(per)]
    m = len(starts)
    # the count depends on the starts, the window and its length alone: a spectrum's fields without its bins
    sp = SimpleNamespace(averages=m, nfft=n, window="hann", effective=None, overlap=None)
    E.effective_averages(sp, starts, None)
    assert sp.effective == m and sp.averages == m
    fig = E.averaging_figures(sp, m)
    assert fig["overlapPct"] == 0 and "overlapRangePct" not in fig


def test_overlapping_live_blocks_keep_their_welch_count():
    # the earlier fault stays fixed: starts 0, h, 16h, 17h within one record, no segments recorded
    n, h = 8192, 1024
    starts = [0, h, 16 * h, 17 * h]
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(n) for i in range(4)], FS, "hann")
    E.effective_averages(sp, starts, None)
    assert sp.effective == pytest.approx(2.2053, abs=1e-4) and sp.averages == 2
    sp2 = M.average_spectra([np.random.default_rng(i).standard_normal(n) for i in range(4)], FS, "hann")
    E.effective_averages(sp2, starts, [0] * 4)
    assert sp2.effective == sp.effective


def test_recorded_segments_are_taken_as_they_are():
    assert E.segments_of([5, 9, 1], [0, 0, 0]) == [0, 0, 0]
    assert E.segments_of([5, 9, 5, 9, 9], None) == [0, 0, 1, 1, 2]
    assert E.segments_of(None, None) is None
