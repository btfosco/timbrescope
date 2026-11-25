"""A record whose clock fit was made elsewhere costs the block check nothing for a fit's terms [design errata E16].

Only a fit made from the record itself takes part of its blocks' scatter (_fit_terms), and only then is there a matrix
of the blocks against each other to build for it. With a fit made elsewhere (fitted 0, the default) and no lines on
other clocks fitted beside the tone, the degrees of freedom and the blocks kept are blocks - 1, and working them out
holds nothing the size of the blocks squared: a record of 4000 blocks would otherwise hold 128 MB of zeros.
"""
import tracemalloc

import numpy as np

from dac import model as M
from dac.clock import blocks as BK


def test_a_fit_made_elsewhere_builds_no_matrix_of_the_blocks():
    fs, blk, nb = 1000, 16, 4000
    x = np.random.default_rng(3).standard_normal(nb * blk)
    fit = M.ClockFit.of(fs, fs, source="truth")
    tracemalloc.start()
    try:
        out, inflation, dof, kept = BK._hum_fit(x, fs, [62.5], fit, blk / fs, ())
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert inflation == 1.0 and dof == nb - 1 and kept == nb - 1
    assert np.array_equal(out, x)
    assert peak < 16 * 2 ** 20, peak               # the record is 0.5 MB; the blocks squared would be 128 MB


def test_a_fit_made_from_the_record_still_takes_its_terms():
    nb, blk = 5, 2720
    dof, kept = BK._plain_dof(nb, BK._fit_terms(nb, blk, 2, 1.0, None))
    assert 2.0 < kept < 2.5 and dof < 4.0
    assert BK._plain_dof(nb, BK._fit_terms(nb, blk, 0, 1.0, None)) == (4.0, 4.0)
