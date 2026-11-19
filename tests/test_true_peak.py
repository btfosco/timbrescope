"""True (inter-sample) peak (Cabot, Fundamentals of Modern Audio Measurement): a sampled waveform's own peak lies between
its samples, and the largest sample reads low, by up to 3 dB for a tone at a quarter of the sample rate."""
import math

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000


def test_a_tone_at_a_quarter_of_the_rate_sampled_off_its_crests_reads_its_true_peak():
    t = np.arange(8192) / FS
    x = np.sin(2 * np.pi * 12000 * t + math.pi / 4)              # every sample at +/-0.707: 3 dB under the crest
    assert np.max(np.abs(x)) == pytest.approx(math.sqrt(0.5), abs=1e-9)
    assert M.true_peak(x)[0] == pytest.approx(1.0, abs=2e-4)
    for f in (997.0, 6123.4, 17777.7):
        y = 0.3 * np.sin(2 * np.pi * f * np.arange(16384) / FS + 0.7)
        assert M.true_peak(y)[0] == pytest.approx(0.3, abs=0.3 * 3e-4) and M.true_peak(y)[0] >= np.max(np.abs(y))


def test_the_wideband_reading_and_its_crest_factor_use_the_true_peak():
    t = np.arange(8192) / FS
    w = E._wideband(0.5 * np.sin(2 * np.pi * 12000 * t + math.pi / 4))
    assert w["peakV"] == pytest.approx(0.5, abs=2e-4) and w["samplePeakV"] == pytest.approx(0.5 * math.sqrt(0.5), abs=1e-5)
    assert w["crest"] == pytest.approx(3.01, abs=0.01)            # a sine's, as it should: 0 dB taken from the samples


def test_a_pops_true_peak():
    from app import pop
    x = np.zeros(48000)
    t = np.arange(48) / FS
    x[20000:20048] = 0.8 * np.sin(2 * np.pi * 12000 * t + math.pi / 4) * np.hanning(48)
    ch = pop._channel(x, FS, 0.0)
    assert abs(ch["truePeakV"]) > abs(ch["peakV"]) * 1.2 and abs(ch["truePeakV"]) <= 0.8 and ch["peakV"] == pytest.approx(np.max(np.abs(x)) * np.sign(ch["peakV"]))


def _square(n, half=240):
    return np.where((np.arange(n) // half) % 2 == 0, 1.0, -1.0)


def test_a_flat_top_s_overshoot_at_its_ends_is_read():
    """time2-14: on a flat top every sample ties, so the 32 largest were all along it and the overshoot at its ends was
    never looked at: a 100 Hz square read 1.0023 where it peaks at 1.28 between its samples."""
    from qa403 import signals
    x = _square(4800)
    assert M.true_peak(x)[0] >= 1.27 and M.true_peak(x)[0] == pytest.approx(signals.true_peak_of(x), rel=0.005)
    # a hard-limited programme: hundreds of flat runs, each end looked at (it read 1.52 of full scale, 2.05 is its peak)
    rng = np.random.default_rng(3)
    nz = rng.standard_normal(FS)
    y = np.clip(nz / np.abs(nz).max(), -0.3, 0.3) / 0.3
    assert M.true_peak(y)[0] == pytest.approx(signals.true_peak_of(y), rel=0.06) and M.true_peak(y)[0] > 1.9


def test_a_loop_over_2_21_frames_is_read_round_its_seam_and_its_flat_tops():
    """A loop too long to oversample whole was read as a record that doesn't repeat: a 2.4M-frame square read 1.000 (its
    loop peaks at 1.280), and the step from a loop's end back to its start was never looked at."""
    from qa403 import signals
    sq = _square(2_400_000)
    assert signals.true_peak_of(sq, periodic=True) == pytest.approx(signals.true_peak_of(sq[:4800], periodic=True), rel=0.005)
    # a 1 kHz sine a quarter cycle short of whole cycles: its seam overshoots, as the same cut on a short loop does
    n = 48 * 43800 - 12                                                  # over 2^21 frames
    cut = np.sin(2 * np.pi * 1000 * np.arange(n) / FS)
    short = cut[:48 * 1000 - 12]
    assert signals.true_peak_of(short, periodic=True) > 1.05
    assert signals.true_peak_of(cut, periodic=True) == pytest.approx(signals.true_peak_of(short, periodic=True), rel=0.005)
    assert signals.true_peak_of(cut, periodic=False) < 1.001       # read as a record that doesn't repeat: no seam


def test_very_many_flat_runs_are_read_whole_and_agree_with_looking_round_each_end(monkeypatch):
    """Every flat run's ends are looked at (none dropped: the figure is a ceiling); with very many (a long hard-limited
    file) the whole waveform is read a sixteenth of a sample apart instead, which agrees and is the quicker."""
    rng = np.random.default_rng(5)
    nz = rng.standard_normal(200_000)
    y = np.clip(nz / np.abs(nz).max(), -0.1, 0.1) / 0.1                 # tens of thousands of flat runs
    scanned = []
    monkeypatch.setattr(M, "_scan_peak", lambda *a, _f=M._scan_peak: scanned.append(1) or _f(*a))
    whole = M.true_peak(y)[0]
    monkeypatch.setattr(M, "TRUE_PEAK_SCAN_ABOVE", 10 ** 9)
    each = M.true_peak(y)[0]
    assert scanned == [1] and whole >= each * (1 - 1e-12) and whole == pytest.approx(each, rel=0.006) and whole > 2.2
