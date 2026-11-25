"""The AES17-2020 notch as the program states it [AES17 5.2.8, 6.3.1; design Decision 8]: the tone's own lobe removed
and every other bin of the residual weighted by a second-order notch of Q 3. A line beside a low tone that the lobe
doesn't hold is weighted, not removed: at 48 kHz and 65,536 points, a tone at bin 30 (21.97 Hz) and a line at bin 40
(29.30 Hz) at -40 dBc, which the Q 3 response passes 1.23 dB down, leave a residual near -41.23 dBc. The ±10 Hz
removed around the tone took the line out whole."""
import math

import numpy as np
import pytest

from qa403 import measure as M

FS = 48000
N = 65536


def _spectrum(with_line=True):
    j = np.arange(N)
    x = math.sqrt(2) * np.cos(2 * np.pi * 30 * j / N)
    if with_line:
        x = x + math.sqrt(2) * 1e-2 * np.cos(2 * np.pi * 40 * j / N)
    x = x + np.random.default_rng(1).normal(0.0, 1e-7, N)
    return M.spectrum(x, FS, "hann")


def test_the_response_stated_is_the_one_applied():
    sp = _spectrum()
    f0, f1 = 30 * sp.bin_hz, 40 * sp.bin_hz
    gain_db = 10 * math.log10(float(M.aes17_notch_gain(np.array([f1]), f0, 3.0)[0]))
    assert gain_db == pytest.approx(-1.23, abs=0.01)
    r = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, notch_width="aes17")
    assert r.thdn_db == pytest.approx(-40.0 + gain_db, abs=0.05)
    # the removed band is the tone's lobe and a bin, as the words say
    lobe_hz = (M._LOBE["hann"] + 1) * sp.bin_hz
    assert r.notch_hz == pytest.approx(lobe_hz, rel=1e-9)
    assert "lobe" in r.notch_words and f"±{M._plain3(lobe_hz)} Hz" in r.notch_words


def test_the_other_notches_keep_their_ten_hertz():
    sp = _spectrum()
    r = M.analyse_tone_spectrum(sp, 30 * sp.bin_hz, 20.0, 20000.0, notch_width="lobe")
    assert r.notch_hz == pytest.approx(10.0)
    assert r.thdn_db < -100                                   # the line is within ±10 Hz: removed, as that notch says
