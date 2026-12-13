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
    assert any("stands too far over what is left" in c["text"] and "Read the tone by Resample" in c["text"] and "Round to FFT bin" not in c["text"] for c in w["checks"])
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


def _listen_raw(x_l, x_r, fft):
    meta = {"tone": False, "f": None, "dbv": None, "channels": None, "fft": fft, "avg": 1, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0],
            "input_range": 0, "output_range": None, "overloaded": False, "block_starts": [0]}
    return E.Raw("thd", FS, {"L": np.asarray(x_l, dtype=float).reshape(1, fft), "R": np.asarray(x_r, dtype=float).reshape(1, fft)}, meta)


def _noise(rng, n):
    return rng.normal(0.0, 10 ** (-116.7 / 20) * math.sqrt((FS / 2) / 19980.0), n)       # -116.7 dBV in 20 Hz - 20 kHz


SPREAD_CHECK = "The tone wanders within the block"


def test_a_tone_with_wow_is_summed_over_its_spread_and_said_so():
    """A test record's 3150 Hz tone with wow (0.1 % and 0.05 % peak at 0.55 Hz), H2 -50 and H3 -60 dBc: at FFT 131072
    the bins are finer than the wow, and summed over Hann's main lobe alone the fundamental read 3.9 dB low, THD 2.5 dB
    too good and H3 nothing. Summed over the spread (h times as far for the h-th harmonic) they read right, and a
    check says the tone wanders."""
    fft = 131072
    t = np.arange(fft) / FS
    for dev in (0.001, 0.0005):
        ph = 2 * np.pi * 3150.0 * t + (dev * 3150.0 / 0.55) * np.sin(2 * np.pi * 0.55 * t + 0.4)
        x = 0.5 * math.sqrt(2) * (np.sin(ph) + 10 ** (-50 / 20) * np.sin(2 * ph + 0.5) + 10 ** (-60 / 20) * np.sin(3 * ph + 1.0))
        rng = np.random.default_rng(21)
        raw = _listen_raw(x + _noise(rng, fft), x + _noise(rng, fft), fft)
        for fit in ("Resample", "Window"):
            s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": fft, "fund": "Strongest peak",
                                                          "xtalk": "Off", "win": "Hann", "fit": fit}})
            r = E.analyse_thd(raw, s)
            L = r["channels"]["L"]
            assert L["fundamental"] == pytest.approx(-6.02, abs=0.2), (dev, fit, L["fundamental"])
            assert L["thd"] is None or L["thd"] == pytest.approx(-49.59, abs=0.5), (dev, fit, L["thd"])
            hh = {h["n"]: h["dbc"] for h in L["harmonics"]}
            assert hh[2] == pytest.approx(-50.0, abs=0.5) and hh[3] == pytest.approx(-60.0, abs=1.0), (dev, fit, hh)
            assert L["spreadHz"] and dev * 3150.0 * 0.7 < L["spreadHz"] < dev * 3150.0 * 2 + 1.0, (dev, fit, L["spreadHz"])
            assert any(SPREAD_CHECK in c["text"] and "Hann's main lobe" in c["text"] for c in r["checks"]), (dev, fit)


def test_a_steady_tone_never_reads_as_spread():
    """On a bin or between bins, through every window, read by Resample or by Window with its leakage model: the lobe
    holds the whole tone, and nothing is said of a spread."""
    rng = np.random.default_rng(5)
    for fft in (16384, 32768, 131072):
        t = np.arange(fft) / FS
        for f0 in (FS / fft * round(1000.0 * fft / FS), 1000.3):
            x = 0.5 * math.sqrt(2) * (np.sin(2 * np.pi * f0 * t + 0.3) + 10 ** (-50 / 20) * np.sin(4 * np.pi * f0 * t))
            raw = _listen_raw(x + _noise(rng, fft), x + _noise(rng, fft), fft)
            for win in ("Hann", "Blackman-Harris", "Rectangle", "Flat top", "Kaiser 14"):
                for fit in ("Resample", "Window"):
                    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": fft, "fund": "Strongest peak",
                                                                  "xtalk": "Off", "win": win, "fit": fit}})
                    r = E.analyse_thd(raw, s)
                    assert r["channels"]["L"]["spreadHz"] is None and r["channels"]["R"]["spreadHz"] is None, (fft, f0, win, fit)
                    assert not any(SPREAD_CHECK in c["text"] for c in r["checks"]), (fft, f0, win, fit)
    for w in M.WINDOWS:                                  # and the measure itself, every window, between bins, quiet
        t = np.arange(32768) / FS
        x = 1e-5 * math.sqrt(2) * np.sin(2 * np.pi * 3150.47 * t) + _noise(rng, 32768)
        assert M.analyse_tone(x, FS, 3150.47, window_name=w).spread_hz is None, w


def _wow(fft, dev, f0=3150.0, extra=(), v=0.5, seed=21):
    t = np.arange(fft) / FS
    ph = 2 * np.pi * f0 * t + (dev * f0 / 0.55) * np.sin(2 * np.pi * 0.55 * t + 0.4)
    x = v * math.sqrt(2) * (np.sin(ph) + 10 ** (-50 / 20) * np.sin(2 * ph + 0.5) + 10 ** (-60 / 20) * np.sin(3 * ph + 1.0))
    for f, dbc in extra:
        x = x + v * math.sqrt(2) * 10 ** (dbc / 20) * np.sin(2 * np.pi * f * t + 0.7)
    rng = np.random.default_rng(seed)
    return _listen_raw(x + _noise(rng, fft), x + _noise(rng, fft), fft)


def test_a_steady_tone_with_a_separate_line_in_its_notch_is_not_taken_for_a_wandering_one_tones_09_b18_2():
    """A steady 1000 Hz tone (H2 -50, H3 -60 dBc) with a line 5 Hz off at -12 dBc read the fundamental 0.27 dB high and
    was said to wander; one at 1000.3 Hz with lines 100 Hz either side at -15 dBc, read by Window, read THD, H2, H3
    and SNR nothing and was said to spread ±103 Hz. The harmonics stay in their lobes: the lines are separate lines."""
    def read(raw, **thd):
        s = ST.validate_patch(ST.defaults(), {"thd": dict({"wave": "Off: listen only", "fft": raw.meta["fft"],
                                                           "fund": "Strongest peak", "xtalk": "Off", "win": "Hann"}, **thd)})
        r = E.analyse_thd(raw, s)
        return r, r["channels"]["L"]
    for f2, dbc in ((1005.0, -12), (1007.0, -10), (1003.0, -15)):
        r, L = read(_wow(131072, 0.0, f0=1000.0, extra=((f2, dbc),)))
        assert L["spreadHz"] is None and not any(SPREAD_CHECK in c["text"] for c in r["checks"]), (f2, r["checks"])
        assert L["fundamental"] == pytest.approx(-6.02, abs=0.02) and L["thd"] == pytest.approx(-49.59, abs=0.05), (f2, L)
    for fft in (32768, 8192):
        r, L = read(_wow(fft, 0.0, f0=1000.3, v=1.0, extra=((900.3, -15), (1100.3, -15))), fit="Window")
        hh = {h["n"]: h["dbc"] for h in L["harmonics"]}
        assert L["spreadHz"] is None and not L["spreadCrowded"] and not any(SPREAD_CHECK in c["text"] for c in r["checks"]), fft
        assert L["fundamental"] == pytest.approx(0.0, abs=0.02) and L["thd"] == pytest.approx(-49.59, abs=0.05), (fft, L["thd"])
        assert hh[2] == pytest.approx(-50.0, abs=0.1) and hh[3] == pytest.approx(-60.0, abs=0.1), (fft, hh)


def test_a_wandering_tone_whose_fundamental_stays_in_its_lobe_has_its_harmonics_spread_read_b18_wow_small_fft_snr():
    """At FFT 16384 and 32768 the 3150 Hz tone with 0.1 % wow stays within the fundamental's lobe, but its harmonics,
    spread h times as far, don't: their skirts were read as noise (SNR 82 and 60 dB for 110.7, THD 0.4 dB off through
    Hann at 32768) with nothing said. The harmonics show the spread: it is read as one, and said."""
    for fft, win in ((16384, "Hann"), (32768, "Hann"), (32768, "Blackman-Harris"), (65536, "Blackman-Harris")):
        s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": fft, "fund": "Strongest peak",
                                                      "xtalk": "Off", "win": win}})
        r = E.analyse_thd(_wow(fft, 0.001), s)
        L = r["channels"]["L"]
        assert L["snr"] == pytest.approx(110.7, abs=1.0) and L["thd"] == pytest.approx(-49.59, abs=0.1), (fft, win, L["snr"], L["thd"])
        assert L["spreadHz"] and any(SPREAD_CHECK in c["text"] for c in r["checks"]), (fft, win)
        if L["spreadByHarmonics"]:
            assert any("fundamental stays within" in c["text"] for c in r["checks"]), (fft, win)
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": 16384, "fund": "Strongest peak", "xtalk": "Off"}})
    assert E.analyse_thd(_wow(16384, 0.001), s)["channels"]["L"]["spreadByHarmonics"] is True


def test_a_wide_spread_widens_the_notch_and_crowded_harmonics_read_nothing():
    """A 200 Hz tone with 4 % wow at FFT 131072 spreads past ±10 Hz: THD+N's notch follows its skirt (the 0.1 % left
    outside a 99.9 % width read THD+N -37.6 dB for a true -50.5), and with harmonics sought to H20 their spreads (h
    times as wide) reach halfway to each other, so THD and SNR read nothing rather than a guess; THD+N still reads."""
    fs, n = 48000, 131072
    t = np.arange(n) / fs
    ph = 2 * np.pi * 200.0 * t + (0.04 * 200.0 / 0.55) * np.sin(2 * np.pi * 0.55 * t + 0.4)
    x = 0.5 * math.sqrt(2) * (np.sin(ph) + 0.003 * np.sin(2 * ph)) + np.random.default_rng(1).normal(0, 1e-6, n)
    r = M.analyse_tone(x, fs, 200.0, max_harmonic=5)
    assert r.spread_hz and r.notch_hz > 10.0 and not r.spread_crowded
    assert r.thdn_db == pytest.approx(-50.46, abs=0.3) and r.thd_db == pytest.approx(-50.46, abs=0.3)
    assert r.fundamental_dbv == pytest.approx(-6.02, abs=0.05)
    c = M.analyse_tone(x, fs, 200.0, max_harmonic=20)
    assert c.spread_crowded and c.harmonics_unread and math.isnan(c.thd_db) and math.isnan(c.snr_db)
    assert c.thdn_db == pytest.approx(-50.46, abs=0.3)


def test_a_wandering_tone_s_skirt_past_the_notch_reads_no_thd_n_or_snr():
    """The record's 3150 Hz tone with 0.1 % wow, read by Resample through Rectangle or Hamming: its skirt falls so slowly
    that it stands over the noise a quarter octave away, past the widest notch, and was counted as distortion and noise
    (THD+N -43.7 dB and SNR 45 dB through Rectangle, -48.9 and 57 through Hamming, for -49.6 and 110.7). They read
    nothing, with the reason; THD and the harmonics still read, and Hann reads all of them."""
    fft = 131072
    t = np.arange(fft) / FS
    ph = 2 * np.pi * 3150.0 * t + (0.001 * 3150.0 / 0.55) * np.sin(2 * np.pi * 0.55 * t + 0.4)
    x = 0.5 * math.sqrt(2) * (np.sin(ph) + 10 ** (-50 / 20) * np.sin(2 * ph + 0.5) + 10 ** (-60 / 20) * np.sin(3 * ph + 1.0))
    rng = np.random.default_rng(21)
    raw = _listen_raw(x + _noise(rng, fft), x + _noise(rng, fft), fft)
    for win in ("Rectangle", "Hamming", "Hann"):
        s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": fft, "fund": "Strongest peak",
                                                      "xtalk": "Off", "win": win, "fit": "Resample"}})
        r = E.analyse_thd(raw, s)
        L = r["channels"]["L"]
        skirt = [c["text"] for c in r["checks"] if "no notch holds it" in c["text"]]
        assert L["thd"] == pytest.approx(-49.59, abs=0.5), (win, L["thd"])
        if win == "Hann":
            assert L["thdn"] == pytest.approx(-49.59, abs=0.3) and L["snr"] == pytest.approx(110.7, abs=1.5), (win, L["thdn"], L["snr"])
            assert not L["spreadOver"] and not L["leakageOver"] and not skirt
        else:
            assert L["thdn"] is None and L["snr"] is None and L["spreadOver"] and L["leakageOver"], (win, L["thdn"], L["snr"])
            assert len(skirt) == 1 and win in skirt[0] and "so THD+N and SNR read nothing" in skirt[0], r["checks"]
            assert not any("notch was widened" in c["text"] or "couldn't be modelled" in c["text"] or "model" in c["text"] for c in r["checks"]), r["checks"]


def test_live_re_reading_the_most_a_measurement_holds_resamples_nothing_again(monkeypatch):
    """Audit tones-04-b16-1: the resampled blocks' cache held 64 MB, and live re-reads the blocks of its average in the
    same order on each update: past 64 x 64k or 32 x 128k averages (both channels) each block was evicted before it was
    read again, and every update resampled every block (50 s an update for a 1.37 s block). The cache holds both
    channels of the most a measurement may (MAX_FRAMES): the second read resamples nothing. (The resampling itself is
    stood in for, at its size: the cache is what is tested.)"""
    calls = [0]

    def fake(b, fs, f):
        calls[0] += 1
        return np.zeros(len(b)), float(fs), 1
    monkeypatch.setattr(E.M, "resample_onto_bin", fake)
    fft = 131072
    held = [np.full(fft, float(i), dtype=np.float32) for i in range(2 * (E.MAX_FRAMES // fft))]   # both channels
    E._resample_cache.clear()
    E._resample_cache_size[0] = 0
    try:
        for b in held:
            E._resampled_block(b, FS, 1000.3)
        calls[0] = 0
        for b in held:
            E._resampled_block(b, FS, 1000.3)
        assert calls[0] == 0
    finally:
        E._resample_cache.clear()
        E._resample_cache_size[0] = 0
