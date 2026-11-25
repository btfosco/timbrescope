"""The gate's excess and its note say which prediction they stand on [design 8.4; design errata E16].

[design 8.4] counts the excess in power over the scatter the tone's level and noise predict for one block, and puts
its figure (0.6 of that scatter with 60 blocks) on the same footing. [design errata E16]'s chi-square point is for
sigma squared, whose expectation on a clean clock is that scatter squared times kept / blocks: with a fit made from
the record itself over few blocks that is well under one block's variance (eight blocks, ratio and drift fitted over
them: 0.637 of it). The note printed only the one-block figure as "what the tone's level and noise predict", as if
it were sigma's own prediction; it now names the one-block footing of the excess and prints a clean clock's sigma
beside it.
"""
import math

import pytest

from dac.clock import blocks as BK

F_TONE = 997.0
ONE = 10e-9                            # one block's predicted scatter
PREDICTED_S = ONE * math.sqrt(2.0)     # the scatter between two blocks


def _own_fit(nb=8, fitted=2, blk=8160):
    return BK._plain_dof(nb, BK._fit_terms(nb, blk, fitted, 1.0, None))


def test_the_note_names_the_footing_of_the_excess_and_sigmas_own_prediction():
    dof, kept = _own_fit()
    assert kept == pytest.approx(5.09, abs=0.01)
    point = BK._chi2_point(8, dof, None, kept)
    assert point == pytest.approx(1.584, abs=0.002)
    g = BK.gate(math.sqrt(1.6) * ONE, PREDICTED_S, 8, F_TONE, dof=dof, kept=kept)
    assert g.seen, g.note
    # the excess stays on [design 8.4]'s footing, one block's scatter: sqrt(1.6 - 1) of it
    assert g.excess_s / ONE == pytest.approx(math.sqrt(0.6), rel=1e-9)
    # and the note says so, with what a clean clock's sigma would be here (sqrt(kept / 8) of one block's scatter)
    clean = BK._t(ONE * math.sqrt(kept / 8))
    assert clean != BK._t(ONE)
    assert "one block" in g.note, g.note
    assert clean in g.note, g.note
    # its floor holds on that footing: just under the point nothing is seen, and a seen excess is at least seen_s
    assert not BK.gate(math.sqrt(0.99 * point) * ONE, PREDICTED_S, 8, F_TONE, dof=dof, kept=kept).seen
    assert g.excess_s >= g.seen_s


def test_controls_the_significance_and_the_60_block_figure_stay():
    # [design errata E16]: a sigma squared over a point that lies under one block's variance is still seen, with no
    # excess to report (four blocks, ratio and drift fitted over them, 1 in 10)
    dof, kept = _own_fit(nb=4)
    g = BK.gate(0.95 * ONE, PREDICTED_S, 4, F_TONE, dof=dof, kept=kept, false_alarm=0.1)
    assert g.seen and g.excess_s == 0.0 and g.ok
    assert BK._t(ONE * math.sqrt(kept / 4)) in g.note, g.note
    # [design 8.4]'s figure and the rate it sets are unchanged
    assert BK.seen_share(60) == pytest.approx(0.6, abs=1e-6)
    assert BK.GATE_FALSE_ALARM == pytest.approx(0.0273, rel=0.05)
