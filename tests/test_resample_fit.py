"""Resample a tone from outside onto a bin (Cabot, Fundamentals of Modern Audio Measurement: "frequency shifting"): a tone
the analyzer didn't play is resampled to hold a whole number of its cycles, so it and its harmonics sit on bins as the
analyzer's own tones do, and a cosine-sum window then leaks nothing of them past its main lobe."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import measure as M

FS = 48000


def tone(f0, n=32768, h2=-120.0, h3=-125.0, noise=1e-8, phase=0.3):
    t = np.arange(n) / FS
    x = 0.5 * np.sin(2 * np.pi * f0 * t + phase)
    for h, lv in ((2, h2), (3, h3)):
        if h * f0 < 0.45 * FS:
            x += 0.5 * 10 ** (lv / 20) * np.sin(2 * np.pi * h * f0 * t + h)
    return x + np.random.default_rng(1).normal(0, noise, n)


def test_the_frequency_is_found_to_a_ten_millionth_of_a_hertz():
    for f0 in (20.37, 997.3, 17777.7):
        x = tone(f0, noise=3e-6)
        assert E.tone_between_bins(x, FS, round(f0)) == pytest.approx(f0, abs=1e-6)


def test_resampled_onto_a_bin_the_harmonics_read_exactly_where_a_window_on_the_record_leaks():
    for f0 in (20.37, 997.3, 6123.4):
        x = tone(f0)
        sp, fit = E.resampled_reading([x], FS, f0)
        assert fit["how"] == "Resampled" and abs(fit["rateHz"] - FS) < FS / 20000 and fit["periods"] > 10
        r = M.analyse_tone_spectrum(sp, fit["toneHz"], 20.0, 20000.0, "none", 5)
        assert r.thd_db == pytest.approx(-118.81, abs=0.1) and r.thdn_db == pytest.approx(-118.81, abs=0.3)
        assert dict(r.harmonics_dbc)[2] == pytest.approx(-120.0, abs=0.1)
    k = M.analyse_tone(tone(20.37), FS, 20.37, 20.0, 20000.0, "kaiser14", max_harmonic=5)
    # Kaiser 14 at 20 Hz off a bin: its skirts past the ±10 Hz notch stand over what is left once they are taken off,
    # so THD+N reads nothing rather than the model's error (it read the skirts as noise, high)
    assert np.isnan(k.thdn_db) and k.leakage_over


def test_listen_only_level_and_distortion_reads_by_resampling_unless_asked_for_the_window():
    x = tone(40.3, n=32768, h2=-100.0, h3=-110.0, noise=1e-7)               # a 40 Hz tone from outside, H2 -100 dB
    raw = E.Raw("thd", FS, {"L": np.array([x]), "R": np.array([x * 0.5])},
                {"tone": None, "f": None, "dbv": None, "channels": "", "input_range": 6, "output_range": None, "overloaded": False})
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fund": "Strongest peak", "win": "Hann", "fft": 32768, "avg": 1}})
    r = E.analyse_thd(raw, s)
    assert r["fit"]["how"] == "Resampled" and r["fundamentalHz"] == pytest.approx(40.3, abs=1e-5)
    L = r["channels"]["L"]
    assert L["thd"] == pytest.approx(-99.59, abs=0.1) and L["harmonics"][0]["dbc"] == pytest.approx(-100.0, abs=0.1)
    w = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"fit": "Window"}}))
    # Hann's skirts past the ±10 Hz notch stand over what is left: THD+N and SNR read nothing (they read -77 dB, 22 dB
    # high), and a check says why
    wl = w["channels"]["L"]
    assert w["fit"]["how"] == "Window" and wl["thdn"] is None and wl["snr"] is None and wl["leakageOver"]
    assert any("stands too far over what is left" in c["text"] and "Read the tone by Resample" in c["text"] and "Round to the FFT" not in c["text"] for c in w["checks"])
    assert ST.SCHEMA["thd"]["fit"].relevant(ST.defaults()["thd"]) is False                 # the analyzer's own tone: not asked


def test_on_a_bin_hann_reads_a_low_tones_harmonics_in_a_short_block_where_kaiser_14_cannot():
    # the analyzer's inputs drift slowly after a range change: the record isn't the tone alone. Resampled onto a bin, Hann
    # leaks nothing of the tone past two bins and still tapers the drift; Kaiser 14's wide lobe swallows a 30 Hz tone's
    # H2 in 8192 points, and the record as it is through Hann reads its own skirts
    n = 8192
    t = np.arange(n) / FS
    for f0 in (30.3, 60.7):
        x = 0.447 * np.sin(2 * np.pi * f0 * t + 0.3) + 0.447e-5 * np.sin(2 * np.pi * 2 * f0 * t + 1)      # H2 -100 dB
        x = x + 130e-6 * np.exp(-t / 2.0) + np.random.default_rng(3).normal(0, 2e-6, n)
        sp, fit = E.resampled_reading([x], FS, f0, window="hann")
        r = M.analyse_tone_spectrum(sp, fit["toneHz"], 20.0, 20000.0, "none", 5)
        assert dict(r.harmonics_dbc)[2] == pytest.approx(-100.0, abs=0.3) and r.thdn_db == pytest.approx(-99.0, abs=1.0)
        k = M.analyse_tone(x, FS, f0, 20.0, 20000.0, "kaiser14", max_harmonic=5)
        assert 2 not in dict(k.harmonics_dbc) or not math.isfinite(dict(k.harmonics_dbc)[2])        # not found through Kaiser 14


def test_the_leaky_windows_read_the_noise_from_the_resampled_blocks():
    """tones2-8: Kaiser 5, Kaiser 7 and Bartlett with a tone between bins and Resample took THD+N, SNR and the noise
    through Hann from the blocks as they were, not the resampled ones (THD+N -116.8 dB for -67.0, density 372 nV/rtHz)
    while the result said Resampled. A 1000.3 Hz tone from outside at 0 dBV, sidebands ±120 Hz at -70 dBc each."""
    fs, n = 48000, 65536
    rng = np.random.default_rng(9)
    t = np.arange(n) / fs
    side = 10 ** (-70 / 20)
    x = math.sqrt(2) * (np.sin(2 * np.pi * 1000.3 * t + 0.3) + side * np.sin(2 * np.pi * 880.3 * t + 0.9)
                        + side * np.sin(2 * np.pi * 1120.3 * t + 0.9))
    noise = 10 ** (-116.7 / 20) * math.sqrt((fs / 2) / 19980.0)
    L = (x + rng.normal(0, noise, n)).reshape(1, n).astype(np.float32)
    R = (x + rng.normal(0, noise, n)).reshape(1, n).astype(np.float32)
    raw = E.Raw("thd", fs, {"L": L, "R": R},
                {"tone": False, "f": None, "dbv": None, "channels": None, "input_range": 6, "output_range": None,
                 "overloaded": False, "block_starts": [0], "fft": n, "avg": 1})
    for win in ("Kaiser 5", "Kaiser 7", "Bartlett"):
        s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n, "fund": "Strongest peak",
                                                       "win": win, "xtalk": "Off"}})
        r = E.analyse_thd(raw, s)
        c = r["channels"]["L"]
        assert r["fit"]["how"] == "Resampled" and c["noiseWindow"] == "Hann", win
        assert c["thdn"] == pytest.approx(-66.99, abs=0.1), (win, c["thdn"])
        assert c["density"]["at"]["1000"] is not None and c["density"]["at"]["1000"] < 15.0, (win, c["density"]["at"])
