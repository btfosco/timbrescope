"""[AES17 5.2.8]: the standard notch's Q, centre over the width between its -3 dB points, is at least 1.2 and not more
than 3, for a multistage notch its combined Q. A caller asking for Q 5 with a lobe-sized cut gets a combined Q of 5,
over the limit: the reading departs from the standard's notch and says which limit it passed. Q 1.2 and Q 3 with a
narrow cut sit on the limits (the combined Q computed 1.1999999999999997 and 2.999999999999999 there) and keep the
standard's name."""
import math

import numpy as np
import pytest

from qa403 import measure as M

FS = 48000
N = 65536


def _spectrum():
    j = np.arange(N)
    x = math.sqrt(2) * np.cos(2 * np.pi * 1365 * j / N) + np.random.default_rng(1).normal(0.0, 1e-7, N)
    return M.spectrum(x, FS, "hann")


def _read(q):
    sp = _spectrum()
    return M.analyse_tone_spectrum(sp, 1365 * sp.bin_hz, 20.0, 20000.0, notch_width="aes17", notch_q=q)


def test_a_q_over_three_departs_and_says_so():
    r = _read(5.0)
    assert r.notch_hz == pytest.approx((M._LOBE["hann"] + 1) * FS / N)      # the narrow cut: the Q is the notch's own
    assert "depart" in r.notch_words and "5.2.8" in r.notch_words
    assert "AES17-2020" in r.notch_words and "over the 3" in r.notch_words
    assert "larger FFT" not in r.notch_words                                # the FFT is not what to change


def test_a_q_under_one_point_two_says_it_is_under():
    r = _read(1.0)
    assert "depart" in r.notch_words and "under the 1.2" in r.notch_words
    assert "larger FFT" not in r.notch_words                                # the cut is not what lowers it


@pytest.mark.parametrize("q", [1.2, 1.41, 3.0])
def test_the_limits_themselves_keep_the_standard_name(q):
    r = _read(q)
    assert "depart" not in r.notch_words and "(AES17-2020)" in r.notch_words
