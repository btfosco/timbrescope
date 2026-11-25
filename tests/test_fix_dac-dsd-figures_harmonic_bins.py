"""Read windowed, each harmonic's floor is centred on its own bin, rounded from its own frequency, not on the
fundamental's rounded bin times the order [design 5.5; Heinzel 2002, §D.3.9]."""
import math

import numpy as np
import pytest

from dac.dsd import figures as F

DSD64 = 2822400
N = 1 << 20


def test_the_tenth_harmonics_floor_is_centred_on_its_own_bin():
    sp0, how = F.in_band_spectrum(np.zeros(N), DSD64)
    assert how == "windowed"
    f0 = 100.49 * sp0.bin_hz                    # the fundamental at bin 100.49: the tenth harmonic at bin 1004.9
    t = np.arange(N) / DSD64
    rng = np.random.default_rng(7)
    x = 0.5 * np.sin(2 * np.pi * f0 * t) + 0.5e-2 * np.sin(2 * np.pi * 10 * f0 * t) + 1e-6 * rng.standard_normal(N)
    fig = F.stream_figures(x, DSD64, tone_hz=f0)
    h10 = [h for h in fig["harmonics"] if h["h"] == 10][0]
    sp, _ = F.in_band_spectrum(x, DSD64, tone_hz=f0)
    lobe = 11
    tone = 0.125                                 # the fundamental's power, 0.5 squared over 2
    bins = [int(round(h * 100.49)) for h in range(1, 11)]
    assert bins[-1] == 1005
    fl = F._floor(sp.pwr, 1005, lobe, bins[:-1])
    want = 10 * math.log10(fl * (2 * lobe + 1) / tone)
    assert h10["floorDbc"] == pytest.approx(want, abs=0.01)
    assert h10["dbc"] == pytest.approx(-40.0, abs=0.05) and h10["seen"]
