"""Bandwidth corners of a frequency response: -3 dB and +/-1 dB against the passband median or 1 kHz."""
import numpy as np
import pytest

from app.engine import corners


def bandpass(lo, hi, f):
    s = 1j * f
    return 20 * np.log10(np.abs((s / (s + lo)) / (1 + s / hi)))


def test_a_band_pass_reads_its_corners():
    f = np.geomspace(10, 23000, 400)
    k = corners(f, bandpass(30.0, 15000.0, f))
    assert k["lo3"]["hz"] == pytest.approx(30.0, rel=0.03) and k["hi3"]["hz"] == pytest.approx(15000.0, rel=0.03)
    assert k["lo1"]["hz"] == pytest.approx(30 / np.sqrt(10 ** 0.1 - 1), rel=0.06)
    assert not any(k[x]["beyond"] for x in ("lo3", "hi3", "lo1", "hi1"))


def test_corners_beyond_the_sweep_are_marked():
    f = np.geomspace(20, 20000, 200)
    k = corners(f, bandpass(2.0, 80000.0, f))
    assert k["lo3"] == {"hz": 20.0, "beyond": True} and k["hi3"]["beyond"]


def test_a_transformer_peak_doesnt_move_the_reference():
    f = np.geomspace(10, 23000, 400)
    g = bandpass(20.0, 40000.0, f) + 4.0 * np.exp(-((np.log(f / 18000)) / 0.15) ** 2)   # a 4 dB resonance at 18 kHz
    med, k1 = corners(f, g), corners(f, g, "1 kHz")
    assert abs(med["ref"]) < 0.1 and med["hi1"]["hz"] < 18000 and not med["hi1"]["beyond"]   # it strays up by 1 dB first
    assert k1["ref"] == pytest.approx(med["ref"], abs=0.05)
