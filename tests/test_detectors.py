"""Quasi-peak (ITU-R BS.468-4) and average-responding (CCIR-ARM) detectors for Noise & hum (Metzler, AMH pp.18-19,
144, 157): the quasi-peak against the standard's tone-burst tables, both against a sine and noise."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000
TABLE2 = [(1, -17.4, -13.4), (2, -13.0, -10.0), (5, -9.3, -6.6), (10, -7.7, -5.2), (20, -7.1, -4.4), (50, -6.0, -3.3), (100, -4.7, -2.2), (200, -3.3, -0.7)]
TABLE3 = [(2, -7.3, -5.5), (10, -2.9, -1.7), (100, -0.5, 0.0)]


def tone(ms):
    n = int(round(ms / 1000 * 5000)) * (FS // 5000)
    return np.sin(2 * np.pi * 5000 * np.arange(n) / FS)


def test_the_quasi_peak_meets_the_standards_tone_burst_limits():
    steady = M.quasi_peak(tone(3000), FS)[-FS // 5:].max()
    for ms, lo, hi in TABLE2:                                    # single bursts (Table 2)
        x = np.concatenate([tone(ms), np.zeros(FS // 10)])
        r = 20 * math.log10(M.quasi_peak(x, FS).max() / steady)
        assert lo <= r <= hi, (ms, r)
    for rate, lo, hi in TABLE3:                                  # 5 ms bursts, repeated (Table 3)
        period = FS // rate
        one = np.concatenate([tone(5), np.zeros(period - len(tone(5)))])
        y = M.quasi_peak(np.tile(one, max(4, 3 * rate)), FS)
        r = 20 * math.log10(y[-2 * period:].max() / steady)
        assert lo <= r <= hi, (rate, r)


def test_a_sine_reads_its_rms_on_either_detector_and_noise_reads_higher_on_the_quasi_peak():
    t = np.arange(3 * FS) / FS
    x = 0.1 * math.sqrt(2) * np.sin(2 * np.pi * 997 * t)          # -20 dBV
    assert M.detector_level(x, FS, "Average") == pytest.approx(-20.0, abs=0.02)
    assert M.detector_level(x, FS, "Quasi-peak") == pytest.approx(-20.0, abs=0.1)
    n = np.random.default_rng(3).normal(0, 0.01, 4 * FS)          # -40 dBV of white noise
    assert M.detector_level(n, FS, "Average") == pytest.approx(-40.0 - 1.05, abs=0.2)   # sqrt(2/pi) against the RMS, times 1.11
    assert M.detector_level(n, FS, "Quasi-peak") > -40.0 + 3.0     # the peaks of noise: several dB over its RMS
    assert M.detector_level(n[:FS], FS, "Quasi-peak") is None      # too short to settle
    # read as the most it reached: a sine the same, noise higher than the mean reading, a click far higher
    assert M.detector_level(x, FS, "Quasi-peak", "Highest") == pytest.approx(M.detector_level(x, FS, "Quasi-peak"), abs=0.05)
    assert M.detector_level(n, FS, "Quasi-peak", "Highest") > M.detector_level(n, FS, "Quasi-peak") + 0.1      # steady hiss: a little
    click = n.copy()
    click[2 * FS:2 * FS + 48] += 0.2
    assert M.detector_level(click, FS, "Quasi-peak", "Highest") > M.detector_level(click, FS, "Quasi-peak") + 6


def test_noise_and_hum_reads_with_the_chosen_detector_and_grades_on_it():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 8, "weight": "468", "detector": "Quasi-peak"}})
    r = E.analyse_noise(E.acquire_noise(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    assert L["detected"] is not None and L["detected"] > L["rms"] + 2 and r["summary"].startswith("Noise (quasi-peak)")
    assert E.verdict("noise", r, {"noise": L["detected"] - 0.1})["pass"] is False      # graded on what the meter reads
    assert L["detectedMean"] == L["detected"] and L["detectedHighest"] > L["detectedMean"] and r["qpRead"] == "Mean"
    raw = E.acquire_noise(E.Ctx(qa, s))
    hi = E.analyse_noise(raw, ST.validate_patch(s, {"noise": {"qpRead": "Highest"}}))
    assert hi["channels"]["L"]["detected"] == hi["channels"]["L"]["detectedHighest"] and hi["qpRead"] == "Highest"
    assert E.verdict("noise", hi, {"noise": hi["channels"]["L"]["detectedMean"] + 0.1})["pass"] is False      # graded on the highest
    r2 = E.analyse_noise(E.acquire_noise(E.Ctx(qa, s)), ST.validate_patch(s, {"noise": {"detector": "RMS"}}))
    assert r2["channels"]["L"]["detected"] is None and not r2["summary"].startswith("Noise (")


def test_a_record_whose_dc_drifts_reads_the_same():
    # the inputs' DC drifts a little as their coupling settles (on the QA403, -1.07 to -1.28 mV over 5 s): filtered as a
    # circle, the jump from the record's end to its start was a click at each end, read in full by the quasi-peak meter
    n = np.random.default_rng(5).normal(0, 2e-6, 5 * FS)
    drift = np.linspace(-1e-3, -1.3e-3, len(n))
    clean = M.detector_level(M.band_signal(n, FS, 22.0, 22000.0, "none"), FS, "Quasi-peak")
    drifting = M.detector_level(M.band_signal(n + drift, FS, 22.0, 22000.0, "none"), FS, "Quasi-peak")
    assert abs(drifting - clean) < 0.3


def test_the_blocks_one_by_one_spread_little_on_hiss_and_more_with_a_pop():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 16384, "avg": 8}})
    r = E.analyse_noise(E.acquire_noise(E.Ctx(qa, s)), s)
    b = r["channels"]["L"]["blocks"]
    assert b["n"] == 8 and b["sd"] < 0.5 and b["min"] <= b["mean"] <= b["max"]
    fake.pops = [(4096 * 2 + 3 * 16384 + 5000, 0.01)]                 # a pop in the fourth block
    r = E.analyse_noise(E.acquire_noise(E.Ctx(qa, s)), s)
    b2 = r["channels"]["L"]["blocks"]
    assert b2["max"] > b["max"] + 10 and b2["sd"] > 3
    assert E.analyse_noise(E.acquire_noise(E.Ctx(qa, ST.validate_patch(s, {"noise": {"avg": 2}}))), s)["channels"]["L"]["blocks"] is None


def test_the_average_detector_is_unbiased_on_short_records_and_the_quasi_peak_says_when_it_cannot_read():
    from qa403 import measure as M
    fs = 48000
    rng = np.random.default_rng(1)
    for n in (8192, 16384, 32768, 131072):                 # 0.17 to 2.7 s: the average read 2.5 dB low under 0.4 s before
        x = M.band_signal(1e-4 * rng.standard_normal(n), fs, 20.0, 20000.0, "none")
        avg = M.detector_level(x, fs, "Average")
        rms = M.dbv(float(np.sqrt(np.mean(x[len(x) // 4:-len(x) // 4] ** 2))))
        assert avg == pytest.approx(rms - 1.05, abs=0.35), n          # Gaussian noise: the average meter reads 1.05 dB under RMS
    assert M.detector_level(M.band_signal(1e-4 * rng.standard_normal(32768), fs, 20.0, 20000.0, "none"), fs, "Quasi-peak") is None   # 0.68 s: too short


def test_noise_density_leaves_hum_lines_out_of_its_median():
    from app import engine as E
    from qa403 import measure as M
    fs = 48000
    rng = np.random.default_rng(2)
    for n in (65536, 16384):                               # 0.73 Hz bins: the skirts leave most of the third octave clean; 2.9 Hz: they cover it
        t = np.arange(n) / fs
        noise = 3e-6 * rng.standard_normal(n)
        clean = E.noise_density(M.spectrum(noise, fs, "hann"), 0.0, 60.0)["at"]["100"]
        hummed = noise + 3e-4 * np.sin(2 * np.pi * 120 * t) + 2e-4 * np.sin(2 * np.pi * 60 * t)    # lines 40 dB over the bins near 100 Hz
        with_mask = E.noise_density(M.spectrum(hummed, fs, "hann"), 0.0, 60.0)["at"]["100"]
        without = E.noise_density(M.spectrum(hummed, fs, "hann"), 0.0, None)["at"]["100"]
        if n == 65536:
            assert with_mask == pytest.approx(clean, rel=0.35)
        else:
            assert without > 1.3 * clean                   # the skirts lifted the figure 3 dB before (fivefold at 192 kHz)
            assert with_mask is None or with_mask == pytest.approx(clean, rel=0.5)   # masked: read from what is clean, or say it can't be
    noise = 3e-6 * rng.standard_normal(65536)
    d = E.noise_density(M.spectrum(noise, fs, "hann"), 40.0, 60.0)
    assert d["input"]["1000"] == pytest.approx(d["at"]["1000"] / 100, abs=6e-4) and d["input"]["100"] is None


def test_the_meters_run_through_each_record_as_it_was_heard_not_the_blocks_laid_end_to_end():
    """A20: a run over 2^22 frames is several records, and live blocks overlap: the join read as a click before."""
    from app import engine as E
    from qa403 import measure as M
    fs, nfft = 48000, 32768
    rng = np.random.default_rng(5)
    t = np.arange(8 * nfft) / fs
    x = 1e-4 * rng.standard_normal(8 * nfft) + 2e-3 * np.sin(2 * np.pi * 60 * t)      # hiss with hum: a join jumps the hum's phase
    blocks = np.stack([x[i * nfft:(i + 1) * nfft] for i in range(8)])
    whole = M.detector_level(M.band_signal(x, fs, 20.0, 20000.0, "A"), fs, "Quasi-peak", "Highest")
    # overlapping live blocks at a half-block hop over the same 4.5 blocks of audio: rebuilt, they read as the record does
    hop = nfft // 2
    ov = np.stack([x[i * hop:i * hop + nfft] for i in range(8)])
    starts = [i * hop for i in range(8)]
    recs = E.contiguous_records(ov, starts, [0] * 8)
    assert len(recs) == 1 and len(recs[0]) == 7 * hop + nfft and np.array_equal(recs[0], x[:7 * hop + nfft])
    joined = M.detector_level(M.band_signal(np.concatenate(list(ov)), fs, 20.0, 20000.0, "A"), fs, "Quasi-peak", "Highest")
    rebuilt = E.noise_detected(ov, fs, 20.0, 20000.0, "A", "Quasi-peak", starts, [0] * 8)["Highest"]
    part = M.detector_level(M.band_signal(x[:7 * hop + nfft], fs, 20.0, 20000.0, "A"), fs, "Quasi-peak", "Highest")
    assert rebuilt == pytest.approx(part, abs=0.05) and joined > part + 3.0        # laid end to end the joins read as clicks
    # two records of four blocks with a gap: each run on its own, pooled; no join between them
    two = E.contiguous_records(blocks, [0, nfft, 2 * nfft, 3 * nfft] * 2, [0] * 4 + [1] * 4)
    assert len(two) == 2 and all(len(r) == 4 * nfft for r in two)
    pooled = E.noise_detected(blocks, fs, 20.0, 20000.0, "A", "Quasi-peak", [0, nfft, 2 * nfft, 3 * nfft] * 2, [0] * 4 + [1] * 4)
    halves = [M.detector_level(M.band_signal(x[i * 4 * nfft:(i + 1) * 4 * nfft], fs, 20.0, 20000.0, "A"), fs, "Quasi-peak", "Highest") for i in range(2)]
    assert pooled["Highest"] == pytest.approx(max(halves), abs=0.05)
    # the average meter over two records: every frame weighs the same
    av = E.noise_detected(blocks, fs, 20.0, 20000.0, "none", "Average", [0, nfft, 2 * nfft, 3 * nfft] * 2, [0] * 4 + [1] * 4)["Mean"]
    assert av == pytest.approx(M.detector_level(M.band_signal(x, fs, 20.0, 20000.0, "none"), fs, "Average"), abs=0.1)
    # without starts: one record laid end to end, as before (a run recorded in one go)
    assert E.noise_detected(blocks, fs, 20.0, 20000.0, "A", "Quasi-peak")["Highest"] == pytest.approx(whole, abs=1e-3)
    # a record too short for the quasi-peak, however many overlapping blocks it is cut into
    short = np.stack([x[i * 2048:i * 2048 + 16384] for i in range(8)])            # 8 blocks over 0.64 s of audio
    assert E.noise_detected(short, fs, 20.0, 20000.0, "A", "Quasi-peak", [i * 2048 for i in range(8)], [0] * 8)["Highest"] is None
    # block statistics and the spectrogram know the hop
    bs = E.block_stats(ov, fs, "hann", 20.0, 20000.0, "none", starts, [0] * 8)
    # (Hann blocks at 50 % correlate little, c = 0.167: 7.63 averages in effect by the window's own correlation, the one
    # F5 definition; 4 before, counted as whole blocks' worth of frames. 8 is the right count: the scatter of averaged
    # bins measured over 1,000 runs equals Welch's figure, and with it live noise densities read within 0.1 dB of the
    # truth where the old count read them up to 0.5 dB high; the owner ruled it kept, and test_gate_existing.py holds
    # it, with docs/changes.md saying what it moved)
    assert bs["overlap"] == pytest.approx(0.5) and bs["independent"] == 8 and bs["n"] == 8
    assert bs["effective"] == pytest.approx(7.63, abs=0.01)
    assert E.block_stats(blocks, fs, "hann", 20.0, 20000.0, "none")["overlap"] == 0.0
    sg = E.spectrogram_graph({"L": ov, "R": ov}, fs, "hann", starts, [0] * 8)
    assert sg["dt"] == pytest.approx(hop / fs) and sg["records"] == 1
    sg2 = E.spectrogram_graph({"L": blocks, "R": blocks}, fs, "hann", [0, nfft, 2 * nfft, 3 * nfft] * 2, [0] * 4 + [1] * 4)
    assert sg2["dt"] == pytest.approx(nfft / fs) and sg2["records"] == 2
