"""The block length block_check chooses is the one every later reading of the record uses [design 7.3; design errata
E19].

block_check makes each block the whole number of the tone's cycles nearest block_s, on the fit it was given. The
record is then read again with a fit that differs a little: refined on the blocks when a slip pulled it, or moved to
the start of the blocks that end where the record ends. Each block is still the same number of cycles; rounded afresh
on the moved fit, a length that lay within a hair of half a frame went over to the next frame, and a record of four
blocks, read exactly, held only three of the longer ones: the end of the record went unread and the word became
"cannot tell" on a clean record.
"""
import math

import numpy as np

from dac import model as M
from dac.clock import blocks as BK

FS = 48000
F_TONE = 997.0
WHOLE = 169                              # cycles of 997 Hz in a block of about 0.17 s
EXACT = WHOLE * FS / F_TONE              # 8136.41 frames on a clock with no offset


def _a1_for(frames):
    """The ratio at which WHOLE cycles of the tone last `frames` capture frames."""
    return EXACT / frames


def _tone(n, a1, a2, noise=1e-6, seed=3):
    k = np.arange(n, dtype=float) / FS
    tau = a1 * k + a2 * k * k
    rng = np.random.default_rng(seed)
    return np.cos(2 * math.pi * F_TONE * tau + 0.3) + noise * rng.standard_normal(n)


def test_a_reading_on_a_moved_fit_keeps_the_chosen_blocks():
    # the blocks chosen on a fit whose 169 cycles last 8136.4999 frames: 8136 frames each, four of them read exactly
    a1 = _a1_for(8136.5 - 1e-4)
    fit = M.ClockFit(FS, FS, (0.0, a1, 0.0))
    blk = 8136
    x = _tone(4 * blk, a1, 0.0)
    # the same record read on a fit moved by 0.03 ppm (a refinement, or the fit moved to a later start): 169 cycles
    # now last 8136.5002 frames
    moved = M.ClockFit(FS, FS, (0.0, a1 * (1 - 3e-8), 0.0))
    for used in (fit, moved):
        rep, _ = BK._check_once(x, FS, F_TONE, blk / FS, [], used, [], None, False, None, FS, leave=())
        assert rep.blocks == 4, (used.a, rep.blocks, rep.text)
        assert int(round(rep.block_s * FS)) == blk


def test_the_blocks_that_end_where_the_record_ends_are_as_many():
    # a clean record of four blocks and 2000 frames more, its clock drifting by -0.72 ppm/s: the blocks from its start
    # are 8136 frames; those that end where it ends start 2000 frames later, where the fit's ratio is 0.03 ppm lower,
    # which rounded afresh made them 8137 frames, three of them
    a1 = _a1_for(8136.5 - 1e-4)
    a2 = -3.6e-7
    n = 4 * 8136 + 2000
    x = _tone(n, a1, a2)
    fit = M.ClockFit(FS, FS, (0.0, a1, a2))
    assert int(round(WHOLE * FS / (F_TONE * (a1 + 2 * a2 * 2000 / FS)))) == 8137    # the trap is set
    rep = BK.block_check(x, FS, F_TONE, fit)
    assert rep.blocks == 4 and int(round(rep.block_s * FS)) == 8136, rep.text
    assert rep.word == "confirmed", rep.text
    assert rep.unread_s == (0.0, 0.0)
