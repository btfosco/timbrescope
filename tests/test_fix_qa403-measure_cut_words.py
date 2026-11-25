"""The AES17-2020 notch's removed band in words [design Decision 8: the filter actually applied]. A 1 kHz tone between
bins at 48 kHz and 32,768 points through Hann leaks over the noise out to the quarter octave, so the cut is widened to
±189 Hz; the tone's lobe and a bin is ±4.39 Hz. The words give the band removed and the lobe it was widened from,
not "the tone's lobe ±189 Hz". A lobe-sized cut keeps the lobe's words."""
import math

import numpy as np
import pytest

from qa403 import measure as M

FS = 48000


def _spectrum(n, f):
    j = np.arange(n)
    x = math.sqrt(2) * np.cos(2 * np.pi * f * j / FS) + np.random.default_rng(1).normal(0.0, 1e-7, n)
    return M.spectrum(x, FS, "hann")


def test_a_widened_cut_is_the_band_removed_not_the_lobe():
    n = 32768
    r = M.analyse_tone_spectrum(_spectrum(n, 1000.0), 1000.0, 20.0, 20000.0, notch_width="aes17")
    lobe_hz = (M._LOBE["hann"] + 1) * FS / n
    assert lobe_hz == pytest.approx(4.39453125)
    assert r.notch_hz == pytest.approx(1000.0 * (2 ** 0.25 - 1), rel=1e-6)    # widened to the quarter octave
    assert "the tone's lobe ±189 Hz" not in r.notch_words
    assert "±189 Hz round the tone removed" in r.notch_words
    assert "lobe ±4.39 Hz" in r.notch_words and "(AES17-2020)" in r.notch_words


def test_a_lobe_sized_cut_keeps_the_lobe_words():
    n = 65536
    sp = _spectrum(n, 1365 * FS / n)
    r = M.analyse_tone_spectrum(sp, 1365 * sp.bin_hz, 20.0, 20000.0, notch_width="aes17")
    assert r.notch_words == "notch Q 3, second-order (AES17-2020), the tone's lobe ±2.2 Hz removed"
