"""The block check's word and its figures speak for the whole record [design 7.3]: what the second reading, in blocks
that end where the record ends, leaves out or finds.

- A record the blocks from its start can't judge ("cannot tell") is still read in blocks that end where it ends, so a
  slip of many frames past the blocks from its start fails it.
- When both readings confirm, the smallest slip printed is the larger of the two, the reading less able to show one.
- A periodic signal's blocks start where its cycle is flattest and are moved by whole cycles only, so up to a cycle at
  each end of the record lies outside them: the record says how much, and a confirmed record says it was not read.
"""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import blocks as BK

FS = 48000
RATE = 48000
F_TONE = 997.0
FIT = M.ClockFit.of(FS, RATE, ppm=37.3)


def _record(seconds, *, slip_at_s=None, slip_frames=0, tone_v=2.0, noise_v=2e-6, noise_from_s=None,
            noise_after_v=None, seed=5):
    n = int(round(seconds * FS))
    t = np.arange(n) / FS
    tau = FIT.dac_time(np.arange(n))
    if slip_at_s is not None:
        tau = tau + (t >= slip_at_s) * slip_frames / RATE
    rng = np.random.default_rng(seed)
    noise = noise_v * rng.standard_normal(n)
    if noise_from_s is not None:
        noise = np.where(t >= noise_from_s, noise * noise_after_v / noise_v, noise)
    return tone_v * math.sqrt(2.0) * np.cos(2 * np.pi * F_TONE * tau) + noise


def test_a_slip_past_the_blocks_from_the_start_fails_a_record_they_cannot_judge():
    # a weak tone: the blocks scatter so much that the smallest slip they could show is about seven frames, so the
    # reading from the start is "cannot tell"; 20 frames played twice at 1.03 s, past its six blocks (1.02 s)
    clean = BK.block_check(_record(1.15, tone_v=0.02, noise_v=0.15), FS, F_TONE, FIT)
    assert clean.word == "cannot tell" and not clean.flagged, clean.text
    assert clean.smallest_slip_s > 1.0 / RATE
    rep = BK.block_check(_record(1.15, slip_at_s=1.03, slip_frames=-20, tone_v=0.02, noise_v=0.15), FS, F_TONE,
                         FIT)
    assert rep.word == "failed", rep.text
    assert any(fl["kind"] in BK.HARD_KINDS for fl in rep.flagged)
    assert "These blocks end where the record ends" in rep.text


def test_both_readings_confirm_and_the_less_sensitive_one_sets_the_smallest_slip():
    # the noise rises at 0.5 s: the six blocks that end where the record ends hold four noisy ones, those from its
    # start only three and a half, so the reading from the end is the less able to show a slip
    x = _record(1.10, noise_v=0.2, noise_from_s=0.5, noise_after_v=0.6, seed=11)
    rep = BK.block_check(x, FS, F_TONE, FIT)
    assert rep.word == "confirmed", rep.text
    n = int(round(1.10 * FS))
    blk = int(round(rep.block_s * FS))
    # the two readings on their own: the same blocks (whole cycles of the tone), from the start and to the end
    start = BK.block_check(x[:rep.blocks * blk], FS, F_TONE, FIT, block_s=rep.block_s)
    k = n - rep.blocks * blk
    end = BK.block_check(x[k:], FS, F_TONE, BK._shifted(FIT, k), block_s=rep.block_s)
    assert start.blocks == end.blocks == rep.blocks
    assert start.word == end.word == "confirmed"
    assert end.smallest_slip_s > 1.05 * start.smallest_slip_s, (start.smallest_slip_s, end.smallest_slip_s)
    assert rep.smallest_slip_s == pytest.approx(end.smallest_slip_s, rel=1e-9)
    assert rep.threshold_s == pytest.approx(end.threshold_s, rel=1e-9)


# ------------------------------------------------------------------------------------- a periodic signal's own cycle

F_SLOW = 25.0                    # 1920 capture frames a cycle at 48 kHz: blocks of four or five whole cycles
OWN = [F_SLOW * h for h in (1, 3, 5)]


def _periodic(seconds, slip_at_s=None, slip_frames=0):
    n = int(round(seconds * FS))
    t = np.arange(n) / FS
    tau = FIT.dac_time(np.arange(n))
    if slip_at_s is not None:
        tau = tau + (t >= slip_at_s) * slip_frames / RATE
    rng = np.random.default_rng(3)
    x = sum(2.0 / h * np.cos(2 * np.pi * F_SLOW * h * tau) for h in (1, 3, 5))
    return x + 2e-6 * rng.standard_normal(n)


@pytest.mark.parametrize("seconds", [0.83, 1.032])
def test_a_periodic_record_says_what_its_whole_cycle_blocks_leave_unread(seconds):
    # the blocks start where the cycle is flattest and move by whole cycles only: 0.83 s is read in four blocks of
    # five cycles (0.8 s), under a cycle to spare, so there is no second reading at all; 1.032 s in six of four cycles
    # (0.96 s), the second reading moved by a whole cycle or none. Either way part of a cycle at the end is not read
    rep = BK.block_check(_periodic(seconds), FS, F_SLOW, FIT, own=OWN)
    assert rep.word == "confirmed", rep.text
    assert "not read" in rep.text, rep.text
    cycle = 1.0 / F_SLOW
    first, last = rep.unread_s
    assert 0.0 <= first < cycle and 0.0 < last < cycle, rep.unread_s
    assert rep.to_json()["unreadS"] == [pytest.approx(first), pytest.approx(last)]
    # a frame played twice there changes nothing the blocks hold: the record still reads confirmed, and says so
    slip_at = seconds - 0.5 * last
    slipped = BK.block_check(_periodic(seconds, slip_at, -1), FS, F_SLOW, FIT, own=OWN)
    assert slipped.word == "confirmed" and "not read" in slipped.text, slipped.text


def test_a_record_read_to_its_ends_leaves_nothing_unread():
    rep = BK.block_check(_record(1.10), FS, F_TONE, FIT)
    assert rep.word == "confirmed", rep.text
    assert "not read" not in rep.text and rep.unread_s == (0.0, 0.0)
