"""The shaped floor's density beside the half- and quarter-rate lines ("floorDbSacdHz", dac.dsd.figures._line_window)
reads a flat density as it is, whatever the FFT length and the number of averages.

A Spec's bins are power-correct: a sum of bins over a band is the band's power, so flat noise of one-sided density D
puts D times the bin width into each bin, whatever the window [Heinzel 2002, eq. 24 times the bin width; dac.spectra's
docstring]. The density is the mean bin power over the bin width, not over the window's noise bandwidth (which would
read D / 1.5 through Hann, 1.76 dB low). White noise of variance s^2 at rate fs has the one-sided density
s^2 / (fs / 2). The tolerances are the median's own scatter over the 64 floor bins, and the seeds are fixed."""
import math

import numpy as np
import pytest

from dac import spectra as S
from dac.dsd import figures as F

DSD64 = 2822400
SIGMA = 1e-3


def _want_db_hz():
    return F.db_sacd(SIGMA ** 2 / (DSD64 / 2.0))


def _windows():
    half = DSD64 / 2.0
    return {"half": (half * (1.0 - F.LINE_SHARE), half),
            "quarter": (half / 2.0 * (1.0 - F.LINE_SHARE), half / 2.0 * (1.0 + F.LINE_SHARE))}


@pytest.mark.parametrize("n", [4096, 32768])
def test_flat_density_reads_as_it_is_at_two_fft_lengths(n):
    x = SIGMA * np.random.default_rng(31).standard_normal(1 << 20)
    sp = S.power_average(x, float(DSD64), n, "hann", F.ABOVE_OVERLAP, detrend="none")
    for name, (lo, hi) in _windows().items():
        d = F._line_window(sp, lo, hi)
        assert d["seen"] is False
        assert d["floorDbSacdHz"] == pytest.approx(_want_db_hz(), abs=0.3), (name, n)


def test_flat_density_from_one_spectrum_with_the_median_correction():
    # one Hann spectrum (no average): a bin's median is ln 2 of its mean; over twenty records the mean of the floors
    # read lands on the density
    n = 16384
    got = {"half": [], "quarter": []}
    for seed in range(20):
        x = SIGMA * np.random.default_rng(1000 + seed).standard_normal(n)
        sp = S.power_average(x, float(DSD64), n, "hann", F.ABOVE_OVERLAP, detrend="none")
        assert sp.averages == 1
        for name, (lo, hi) in _windows().items():
            got[name].append(10.0 ** (F._line_window(sp, lo, hi)["floorDbSacdHz"] / 10.0))
    for name, v in got.items():
        assert 10.0 * math.log10(float(np.mean(v))) == pytest.approx(_want_db_hz(), abs=0.35), name
