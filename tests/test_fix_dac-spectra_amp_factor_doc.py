"""amp_factor's docstring names the spectral ratio the right way round [Heinzel 2002, eq. 23, 24]."""
import math
import re

import numpy as np

from dac import spectra


def _heinzel_ratio(w: np.ndarray) -> tuple[float, float]:
    """PS / (PSD x bin width) and its reciprocal for one bin-centred line, from Heinzel's eq. 23 and 24."""
    n = len(w)
    fs = 48000.0
    x = np.fft.rfft(w * np.cos(2 * np.pi * 64 * np.arange(n) / n))
    y2 = float(np.max(np.abs(x)) ** 2)
    s1, s2 = float(np.sum(w)), float(np.sum(w * w))
    ps = 2.0 * y2 / s1 ** 2                       # [Heinzel 2002, eq. 23]
    psd_bin = 2.0 * y2 / (fs * s2) * (fs / n)     # [Heinzel 2002, eq. 24] times the bin width
    return ps / psd_bin, psd_bin / ps


def test_amp_factor_is_root_of_psd_per_bin_over_ps():
    w = spectra.window("hann", 4096)
    ps_over_psd, psd_over_ps = _heinzel_ratio(w)
    assert math.isclose(math.sqrt(psd_over_ps), spectra.amp_factor(w), rel_tol=1e-9)
    assert math.isclose(spectra.amp_factor(w), math.sqrt(2.0 / 3.0), rel_tol=1e-9)
    assert math.isclose(math.sqrt(ps_over_psd), math.sqrt(1.5), rel_tol=1e-9)   # the reciprocal, 1.2247


def test_amp_factor_docstring_orders_the_ratio_as_computed():
    doc = re.sub(r"\s+", " ", spectra.amp_factor.__doc__)
    assert "ratio of Heinzel's PS to PSD per bin" not in doc
    assert "ratio of Heinzel's PSD per bin to his PS" in doc
