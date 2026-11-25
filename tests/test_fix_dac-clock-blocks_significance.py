"""The gate's significance is the chi-square test on the measured variance, apart from the excess it reports
[design 8.4; design errata E16].

[design 8.4] counts only the excess, taken in power: the measured variance less the predicted one. [design errata E16]
judges whether sigma squared stands out by the chi-square point for the degrees of freedom left, at a stated false-alarm
rate. With a fit made from the record over few blocks, sigma squared keeps so little of the scatter that the point lies
under the predicted one-block variance (four blocks, ratio and drift fitted over them, 1 in 10: 0.805 of it). A sigma
squared between the two is significant though its excess in power is nothing; requiring a positive excess as well made
the gate fire at about half its stated rate there.
"""
import math

import numpy as np
import pytest

from dac.clock import blocks as BK

F_TONE = 997.0
PREDICTED_S = 2e-9                     # the scatter between two blocks; one block's is this over sqrt 2


def _layout(nb=4, fitted=2, blk=8160):
    dof, kept = BK._plain_dof(nb, BK._fit_terms(nb, blk, fitted, 1.0, None))
    return dof, kept


def test_significant_with_no_positive_excess():
    nb = 4
    dof, kept = _layout(nb)
    crit = kept / nb * BK.chi2_quantile(dof, 0.9) / dof
    assert crit == pytest.approx(0.805, abs=0.002)
    one = PREDICTED_S / math.sqrt(2.0)
    g = BK.gate(0.95 * one, PREDICTED_S, nb, F_TONE, dof=dof, kept=kept, false_alarm=0.1)
    assert (0.95 ** 2) > crit                    # sigma squared, 0.9025 of one block's, stands over the point
    assert g.seen, g.note
    assert g.excess_s == 0.0 and g.excess_leakage_dbc == -math.inf
    assert g.ok and g.reason is None             # nothing to dash for: the leakage it implies is none
    # under the point it is not significant
    assert not BK.gate(0.85 * one, PREDICTED_S, nb, F_TONE, dof=dof, kept=kept, false_alarm=0.1).seen
    # where the point lies over the one-block variance nothing changes: the excess must reach seen_s
    dof5, kept5 = _layout(5, fitted=1)
    s5 = BK.seen_share(5, dof5, 0.1, kept5)
    assert s5 > 0
    over = math.sqrt(1 + (1.01 * s5) ** 2) * one
    under = math.sqrt(1 + (0.99 * s5) ** 2) * one
    assert BK.gate(over, PREDICTED_S, 5, F_TONE, dof=dof5, kept=kept5, false_alarm=0.1).seen
    assert not BK.gate(under, PREDICTED_S, 5, F_TONE, dof=dof5, kept=kept5, false_alarm=0.1).seen


@pytest.mark.parametrize("alpha", [0.1, 0.05])
def test_the_gate_fires_at_its_stated_rate_where_the_point_is_under_one_block(alpha):
    # sigma squared of a clean clock as the gate models it: one block's variance times kept / blocks times a
    # chi-square over its degrees of freedom
    nb = 4
    dof, kept = _layout(nb)
    one = PREDICTED_S / math.sqrt(2.0)
    rng = np.random.default_rng(5)
    s2 = one * one * kept / nb * rng.chisquare(dof, 20000) / dof
    fired = np.mean([BK.gate(math.sqrt(v), PREDICTED_S, nb, F_TONE, dof=dof, kept=kept, false_alarm=alpha).seen
                     for v in s2])
    # the Wilson-Hilferty point is good to a few per cent of the rate at these degrees of freedom
    assert abs(fired / alpha - 1) < 0.2, fired
