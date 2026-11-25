"""The share of a clock fit's timing a tone gave counts only the lines the fit used [design 7.3; design errata E16].

A stereo tone whose right channel is silent (an unconnected input, a dead channel) or too weak to time is fitted from
the left alone: the left tone gave all of the fit, and the block check, told so, takes the fit's two terms off its
blocks as a one-channel fit does. Counted by the lines as sent, both channels alike, the share read 0.5: the blocks
kept and the gate's point came out as for a fit shared with another tone, and the smallest slip printed too small.
With both channels strong the share stays a half each, as before."""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import blocks as BK
from dac.clock import fit as F

FS = 16000
FREQ = 3001.0
N = int(0.9 * FS)                # five blocks of 0.17 s


def _tone(rng, amp, ph=0.4):
    k = np.arange(N)
    return amp * np.cos(2 * math.pi * FREQ * (1 + 3e-6) * k / FS + ph) + 1e-3 * rng.standard_normal(N)


LINES = [M.Line(FREQ, 1, 1.0, 0.0, "L"), M.Line(FREQ, 1, 1.0, 0.0, "R")]


@pytest.mark.parametrize("right_amp", [0.0, 2e-7])      # silent, or under WEAK_TONE_SCATTER_S
def test_a_fit_from_one_channel_gave_that_channel_all_of_it(right_amp):
    rng = np.random.default_rng(7)
    xl, xr = _tone(rng, 1.0), _tone(rng, right_amp)
    rep = F.fit_report(xl, xr, FS, FS, LINES)
    assert [(f, ch) for f, ch, _ in rep.timed_lines] == [(FREQ, "L")]
    share = F.timing_share(LINES, FREQ, "L", rep.timed_hz, timed_lines=rep.timed_lines)
    assert share == pytest.approx(1.0)
    assert F.timing_share(LINES, FREQ, "R", rep.timed_hz, timed_lines=rep.timed_lines) == 0.0
    # the block check then keeps what a one-channel fit leaves
    got = BK.block_check(xl, FS, FREQ, rep.clock, fitted=2, fit_share=share)
    mono = BK.block_check(xl, FS, FREQ, rep.clock, fitted=2, fit_share=1.0)
    assert got.kept == pytest.approx(mono.kept, rel=1e-12) and got.dof == pytest.approx(mono.dof, rel=1e-12)


def test_both_channels_strong_still_gave_half_each():
    rng = np.random.default_rng(8)
    xl, xr = _tone(rng, 1.0), _tone(rng, 1.0)
    rep = F.fit_report(xl, xr, FS, FS, LINES)
    assert sorted(ch for _, ch, _ in rep.timed_lines) == ["L", "R"]
    for ch in ("L", "R"):
        assert F.timing_share(LINES, FREQ, ch, rep.timed_hz, timed_lines=rep.timed_lines) == \
            pytest.approx(0.5, abs=1e-3)
    # without the lines the fit used, the lines as sent are counted, as before
    assert F.timing_share(LINES, FREQ, "L", rep.timed_hz) == pytest.approx(0.5)


def test_each_line_weighs_by_its_fitted_level_and_frequency_squared():
    # the 41 + 7993 Hz pair of [design 8.1] on one channel, as fitted: the high tone carries nearly all the timing
    timed = [(41.0, "L", 1.0), (7993.0, "L", 10 ** (-12 / 20))]
    lo_w, hi_w = 41.0 ** 2, 10 ** (-12 / 10) * 7993.0 ** 2
    assert F.timing_share([], 7993.0, "L", timed_lines=timed) == pytest.approx(hi_w / (lo_w + hi_w), rel=1e-12)
    # as read back from a record's JSON: lists, not tuples
    assert F.timing_share([], 41.0, "L", timed_lines=[list(t) for t in timed]) == \
        pytest.approx(lo_w / (lo_w + hi_w), rel=1e-12)
