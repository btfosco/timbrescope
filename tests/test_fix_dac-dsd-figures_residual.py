"""A stream's own THD+N and noise take the tone out of the band by the share of it the band holds: a tone at the
band's bottom read exact, one at its top read windowed, and one above the band leave the noise planted in the band,
and THD+N is read or given its reason [design 5.5; AES17 5.2.5]."""
import math

import numpy as np
import pytest

from dac.dsd import figures as F

DSD64 = 2822400
SIGMA = 1e-5            # white noise at the DSD rate, fraction of full modulation
AMP = 0.05              # -20 dB SA-CD


def _x(f0, seconds=1.4, seed=11):
    n = int(seconds * DSD64)
    t = np.arange(n) / DSD64
    return AMP * np.sin(2 * np.pi * f0 * t) + SIGMA * np.random.default_rng(seed).standard_normal(n)


def _planted_db_sacd(lo=20.0, hi=20000.0):
    return 10 * math.log10(SIGMA ** 2 * (hi - lo) / (DSD64 / 2) / 0.125)


def test_a_20_hz_tone_read_exact_on_the_bands_bottom_bin():
    # 10 cycles in a period of 22050 frames at 44.1 kHz: the tone on a bin, half its cell under 20 Hz
    f = F.stream_figures(_x(20.0), DSD64, tone_hz=20.0, period=22050 * 64)
    assert f["inBand"]["how"] == "exact"
    assert f["noiseDbSacd"] == pytest.approx(_planted_db_sacd(), abs=0.2)
    assert f["thdnDb"] == pytest.approx(_planted_db_sacd() - (-20.0), abs=0.2)


def test_a_20_khz_tone_read_windowed_at_the_bands_top():
    f = F.stream_figures(_x(20000.0), DSD64, tone_hz=20000.0)
    assert f["inBand"]["how"] == "windowed"
    assert f["toneDbSacd"] == pytest.approx(-20.0, abs=0.01)
    assert f["noiseDbSacd"] == pytest.approx(_planted_db_sacd(), abs=0.2)
    assert f["thdnDb"] == pytest.approx(_planted_db_sacd() - (-20.0), abs=0.2)


@pytest.mark.parametrize("period", [0, 18432 * 64])
def test_a_tone_above_the_band_leaves_the_bands_noise_and_says_why_it_has_no_thdn(period):
    # 21,609.375 Hz: 9032 cycles in 18432 frames at 44.1 kHz (exact), or read windowed without the period
    f0 = 9032 * 44100 / 18432
    f = F.stream_figures(_x(f0), DSD64, tone_hz=f0, period=period)
    assert f["inBand"]["how"] == ("exact" if period else "windowed")
    assert f["toneDbSacd"] == pytest.approx(-20.0, abs=0.02)
    assert f["noiseDbSacd"] == pytest.approx(_planted_db_sacd(), abs=0.2)
    assert f["thdnDb"] is None
    assert "outside the band" in f["reasons"]["thdnDb"]
