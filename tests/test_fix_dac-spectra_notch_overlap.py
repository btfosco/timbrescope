"""Removed bins inside a band: a cell that straddles both the band's edge and the notch's edge keeps only the part
of its cell inside the band and outside the notch, on a flat density [AES17 B.5.1; design 10.1]."""
import numpy as np
import pytest

from dac import filters as F
from dac import spectra as S


def _flat10(density=1.0):
    # a 10 Hz bin grid, 1 V^2/Hz flat: a cell of 10 Hz holds 10 V^2, the two end cells half that
    fs, n = 1000.0, 100
    f = np.fft.rfftfreq(n, 1 / fs)
    p = np.full(len(f), density * fs / n)
    p[0] *= 0.5
    p[-1] *= 0.5
    return S.Spec(f, p, np.sqrt(p * 1.5), fs, n, "hann", 1.5, 1, 1.0)


def test_a_band_the_same_as_the_removed_notch_holds_nothing():
    sp = _flat10()
    nt = F.Notch(300.0, 3.0, "removed-bins", width_hz=100.0)       # removes 250 to 350 Hz, wider than the lobe
    assert S.band_power(sp, 250.0, 350.0, notch=nt) == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("lo, hi, f0, width, kept", [
    (250.0, 350.0, 302.0, 100.0, 2.0),      # notch 252 to 352: 250 to 252 survives
    (248.0, 353.0, 300.0, 100.0, 5.0),      # notch 250 to 350: 248 to 250 and 350 to 353
    (100.0, 400.0, 300.0, 100.0, 200.0),    # notch inside the band
    (253.0, 347.0, 300.0, 100.0, 0.0),      # band inside the notch
])
def test_what_survives_is_the_band_less_the_notch(lo, hi, f0, width, kept):
    sp = _flat10()
    nt = F.Notch(f0, 3.0, "removed-bins", width_hz=width)
    assert S.band_power(sp, lo, hi, notch=nt) == pytest.approx(kept, abs=1e-9)
