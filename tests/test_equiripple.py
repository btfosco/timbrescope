"""The equiripple window (Dolph-Chebyshev, every sidelobe 170 dB down: Audio Precision's "Equiripple", Cabot,
Fundamentals of Modern Audio Measurement)."""
import numpy as np
import pytest

from app import settings as ST
from qa403 import measure as M


@pytest.mark.parametrize("n", [8191, 8192, 65536, 1048576])
def test_every_sidelobe_stays_170_db_down_at_any_size(n):
    # 165 dB down at up to 131,072 points and 163.7 dB at 1,048,576 before decision 1A (160 was the bound here)
    w = M.window("equiripple", n)
    W = np.abs(np.fft.rfft(w, 4 * n))
    assert 20 * np.log10(W[4 * 8:].max() / W[0]) < -169.9 and abs(w.max() - 1) < 1e-9 and w.min() > -1e-4


def test_it_reads_a_line_150_db_down_beside_a_low_tone():
    fs, n = 48000, 65536
    t = np.arange(n) / fs
    f0 = round(30 / (fs / n)) * fs / n
    x = 0.5 * np.sin(2 * np.pi * f0 * t) + 0.5 * 10 ** (-150 / 20) * np.sin(2 * np.pi * 2 * f0 * t)
    r = M.analyse_tone(x, fs, f0, 10, 20000, "equiripple", max_harmonic=3)
    assert dict(r.harmonics_dbc)[2] == pytest.approx(-150.0, abs=0.5)
    # Kaiser 14's skirt at H2 is modelled and taken off before the harmonic is read: it reads the line too (it read
    # nothing, the skirt standing over it)
    k = M.analyse_tone(x, fs, f0, 10, 20000, "kaiser14", max_harmonic=3)
    assert dict(k.harmonics_dbc)[2] == pytest.approx(-150.0, abs=0.5)
    assert M.enbw("equiripple") == pytest.approx(2.52, abs=0.02) and M._LOBE["equiripple"] == 7


def test_the_settings_offer_it():
    assert "Equiripple" in ST.WINDOWS and ST.WINDOW_KEYS["Equiripple"] == "equiripple"
    assert ST.validate_patch(ST.defaults(), {"thd": {"win": "Equiripple"}})["thd"]["win"] == "Equiripple"
