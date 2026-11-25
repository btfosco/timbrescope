"""[design T23] and the level arithmetic: dBFS, the true peak, the four figures, dB SA-CD, gain and compression
[design 5.1, 9.1, 9.2], and the loop arithmetic of dac.grid [design 5.1, 5.3].

Appendix B's figures are read from dac.checkvalues, where each exists once [design Appendix B].

Where the expected figures come from: dBFS against a full-scale sine [AES17 3.12.1 to 3.12.3], so a full-code square
reads +3.01 dB [AES17 3.12.3, note 3]; full scale as 2^(n-1) [design errata, "Full scale"]; the 3 kHz tone at 48 kHz
0.17 dB low by its samples [Dunn AN-5 pp.39-40] and the peaks between samples at a quarter, a sixth and an eighth of the
rate, -20 log10(cos(pi / divisor)) worked here [design Appendix B, T23; Dunn AN-5 pp.39-41]; dB SA-CD with 0 dB a sine
of half full modulation [SA-CD Part 2 D.2; design 5.4], +6.02 dB at full modulation and +3.10 dB at 20/28
[design Appendix B]; gain in dB(V/FS) from a tone at -20 dBFS and compression at full scale
[design 9.1; Dunn AN-5 p.96]; the generator's frequency accuracy of 0.05 % [AES17 5.1.4]; the passband from 20 Hz to the
band-edge [AES17 3.4]; sweeps from 20 Hz to the band-edge in steps of no more than an octave, with 997 Hz
[AES17 6.2.3, 5.3]; Table 3's frequencies [AES17 5.4]. The loop lengths, the mains clearance and the band-edge rule of
dac.grid are the program's own [design 5.1, 5.3]; their expected figures are counted here independently, in exact
fractions.
"""
import math

import numpy as np
import pytest

from dac.checkvalues import B
from dac.dither import quantise
from dac.grid import (aes17_frequencies, aes17_sweep, aes17_sweep_shortfalls, bin_freq, distinct_phases,
                      is_exact_submultiple, loop_length, mains_clear, mains_clear_period, mains_clearance_bins)
from dac.levels import (amp_of_sacd, compression_db, figures, full_scale, gain_db_v_per_fs, rms_dbfs, sacd_db,
                        true_peak)

CREST_3K_48K_LOW_DB = B["crest_3k_48k_low_db"]
PEAKS_BETWEEN_DB = B["peaks_between_db"]
FULL_MOD_SACD_DB = B["dsd"]["full_mod_sacd_db"]
PLUS310_SACD_DB = B["dsd"]["plus310_sacd_db"]


def db(x):
    return 20 * math.log10(x)


def test_3k_at_48k_crest_midway_reads_low_by_samples_and_right_by_true_peak():
    m = np.arange(4800)
    x = np.cos(2 * np.pi * 3000 * (m + 0.5) / 48000)          # the crest falls midway between two samples
    assert db(np.abs(x).max()) == pytest.approx(-CREST_3K_48K_LOW_DB, abs=0.01)
    assert db(true_peak(x)) == pytest.approx(0.0, abs=0.005)
    # the same through figures(), as 16-bit codes of a tone at -0.5 dB FS peak
    fs = full_scale(16)
    amp = 10 ** (-0.5 / 20)
    codes = quantise(amp * fs * x)
    f = figures(amp * fs * x, codes, 16, amp)
    assert set(f) == {"peak_formula", "largest_sample", "true_peak", "rms_dbfs"}
    assert db(f["largest_sample"] / f["peak_formula"]) == pytest.approx(-CREST_3K_48K_LOW_DB, abs=0.01)
    assert db(f["true_peak"] / f["peak_formula"]) == pytest.approx(0.0, abs=0.01)   # 16-bit codes: 0.0003 dB of steps
    assert f["rms_dbfs"] == pytest.approx(-0.5, abs=0.01)


@pytest.mark.parametrize("divisor", [4, 6, 8])
def test_peaks_between_samples(divisor):
    """A tone at a quarter, a sixth and an eighth of the rate, its crests midway: the samples read 3.01, 1.25 and
    0.69 dB under the true peak [design Appendix B, T23; Dunn AN-5 pp.39-41]."""
    m = np.arange(48 * divisor)
    x = np.cos(2 * np.pi * m / divisor + np.pi / divisor)
    x = x / np.abs(x).max()                                   # every largest sample at full scale
    assert np.abs(x).max() == pytest.approx(1.0)
    assert db(true_peak(x)) == pytest.approx(PEAKS_BETWEEN_DB[divisor], abs=0.01)
    assert db(true_peak(x)) == pytest.approx(-db(math.cos(math.pi / divisor)), abs=0.005)


def test_quarter_rate_tone_at_45_degrees_reads_3_01_low_by_samples():
    m = np.arange(4096)
    x = np.cos(np.pi / 2 * m + np.pi / 4)                      # peak by formula 1.0
    f = figures(None, np.round(x * 8388607).astype(np.int64), 24, 1.0)
    assert db(f["largest_sample"] / f["peak_formula"]) == pytest.approx(-PEAKS_BETWEEN_DB[4], abs=0.01)
    assert db(f["true_peak"]) == pytest.approx(0.0, abs=0.005)


def test_true_peak_is_within_0_005_db_anywhere_in_the_band():
    rng = np.random.default_rng(23)
    n = 4410
    for _ in range(12):
        k = int(rng.integers(1, n // 2 - 1))
        k = k if k < n * 0.46 else int(n * 0.45)               # up to 20 kHz at 44.1 kHz
        ph = rng.uniform(0, 2 * np.pi)
        a = rng.uniform(0.2, 1.0)
        x = a * np.cos(2 * np.pi * k * np.arange(n) / n + ph)
        assert db(true_peak(x) / a) == pytest.approx(0.0, abs=0.005)
    # two tones: their sum's crest is found between samples (checked against a 4096-times dense evaluation)
    m = np.arange(480)
    x = 0.5 * np.cos(2 * np.pi * 37 * m / 480 + 0.3) + 0.4 * np.cos(2 * np.pi * 211 * m / 480 + 1.1)
    t = np.arange(480 * 4096) / 4096
    dense = 0.5 * np.cos(2 * np.pi * 37 * t / 480 + 0.3) + 0.4 * np.cos(2 * np.pi * 211 * t / 480 + 1.1)
    assert db(true_peak(x) / np.abs(dense).max()) == pytest.approx(0.0, abs=0.001)
    # a sharp band-limited pulse whose crest lies half a step of the 16-times grid from every grid point: the grid
    # alone reads it 0.0097 dB low, so this holds only through the refinement
    K, t0 = 200, 100 + 1 / 32
    pulse = sum(np.cos(2 * np.pi * k * (m - t0) / 480) for k in range(-K, K + 1)) / (2 * K + 1)
    assert db(np.abs(pulse).max()) < -0.009
    assert db(true_peak(pulse)) == pytest.approx(0.0, abs=0.001)
    # two channels: the larger
    assert true_peak(np.stack([0.5 * x, x], axis=1)) == pytest.approx(true_peak(x))
    # the oversampling is at least 16 times however it is asked
    assert true_peak(x, up=1) == pytest.approx(true_peak(x), abs=1e-9)


def test_true_peak_of_a_signal_that_is_not_periodic():
    n = 4800
    t = np.arange(n)
    env = np.sin(np.pi * (t + 0.5) / n) ** 2                  # a smooth burst, quiet at both ends
    x = env * np.cos(2 * np.pi * 997 * (t - 2400.37) / 48000)
    tt = np.linspace(2390, 2410, 200001)
    cont = np.sin(np.pi * (tt + 0.5) / n) ** 2 * np.cos(2 * np.pi * 997 * (tt - 2400.37) / 48000)
    assert db(true_peak(x, periodic=False) / np.abs(cont).max()) == pytest.approx(0.0, abs=0.005)
    assert np.abs(x).max() < np.abs(cont).max()


def _sinc_peak(x, lo, hi, step):
    """The largest |value| on [lo, hi) of the signal extended by zeros both ways and played band-limited (the plain
    sinc sum, worked out directly in time: nothing shared with true_peak's FFT), with the time where it lies."""
    m = np.arange(x.size)
    t = np.arange(lo, hi, step)
    best, where = 0.0, lo
    for i in range(0, t.size, 1024):
        tt = t[i:i + 1024]
        y = np.abs(np.sinc(tt[:, None] - m[None, :]) @ x)
        j = int(np.argmax(y))
        if y[j] > best:
            best, where = float(y[j]), float(tt[j])
    return best, where


def test_true_peak_of_a_signal_whose_ends_are_not_quiet():
    # a tone that starts at 0.86 and stops mid-cycle at -0.13: the steps from and to silence at its ends overshoot,
    # and only the zero padding sees them (read as periodic, the wrap from -0.13 to 0.86 is a different step)
    n = 4800
    x = 0.9 * np.cos(2 * np.pi * 997 * np.arange(n) / 48000 + 0.3)
    assert abs(x[0]) > 0.8 and abs(x[-1]) > 0.1
    peak = 0.0
    for lo, hi in ((-40.0, 40.0), (n - 40.0, n + 40.0), (n / 2 - 30.0, n / 2 + 30.0)):
        p, t0 = _sinc_peak(x, lo, hi, 1 / 64)
        p, _ = _sinc_peak(x, t0 - 1 / 64, t0 + 1 / 64, 1 / 8192)
        peak = max(peak, p)
    assert db(peak / 0.9) > 0.5                               # the overshoot at a start step, well above the tone
    got = true_peak(x, periodic=False)
    assert db(got / peak) == pytest.approx(0.0, abs=0.002)
    # read as periodic it is a different signal, and the difference is far outside the tolerance above
    assert abs(db(true_peak(x, periodic=True) / peak)) > 0.05


def test_rms_dbfs_of_sine_and_square():
    m = np.arange(48000)
    assert rms_dbfs(np.sin(2 * np.pi * 997 * m / 48000)) == pytest.approx(0.0, abs=1e-9)
    fs = full_scale(16)
    square = np.where(m % 48 < 24, 32767, -32768)              # a full-code square
    assert rms_dbfs(square / fs) == pytest.approx(3.01, abs=0.01)
    assert figures(None, square, 16, 1.0)["rms_dbfs"] == pytest.approx(3.01, abs=0.01)
    assert rms_dbfs(np.full(10, 0.1)) == pytest.approx(db(0.1) + 3.0103, abs=1e-3)
    assert rms_dbfs(np.zeros(8)) == float("-inf")
    with pytest.raises(ValueError):
        rms_dbfs(np.array([]))


def test_full_scale():
    assert full_scale(16) == 32768.0 and full_scale(24) == 8388608.0 and full_scale(1) == 1.0
    # full scale is 2**(bits-1) [design errata, "Full scale"], not the highest code of [AES17 3.9, 3.12.1] and
    # [design 9.1]: a sine peaking on that code reads 20 log10(1 - 2**(1-bits))
    for bits, want in ((8, -0.0681), (12, -0.00424), (16, -0.000265)):
        m = np.arange(4800)
        top = (2 ** (bits - 1) - 1) * np.cos(2 * np.pi * 997 * m / 4800)     # whole cycles
        got = rms_dbfs(top / full_scale(bits))
        assert got == pytest.approx(20 * math.log10(1 - 2.0 ** (1 - bits)), abs=1e-9)
        assert got == pytest.approx(want, rel=0.01)                          # as the docstring states it
    with pytest.raises(ValueError):
        full_scale(0)


def test_db_sacd():
    # 0 dB SA-CD is a sine peaking at half full modulation [SA-CD Part 2 D.2]; +6.02 and +3.10 dB [design Appendix B]
    assert sacd_db(0.5) == pytest.approx(0.0, abs=1e-12)
    assert sacd_db(1.0) == pytest.approx(FULL_MOD_SACD_DB, abs=0.01)
    assert sacd_db(20 / 28) == pytest.approx(PLUS310_SACD_DB, abs=0.01)
    assert amp_of_sacd(0.0) == 0.5
    for d in (-60.0, -20.0, 0.0, 3.1, 6.0):
        assert sacd_db(amp_of_sacd(d)) == pytest.approx(d, abs=1e-9)
    with pytest.raises(ValueError):
        sacd_db(0.0)


def test_gain_and_compression():
    # [design 9.1; Dunn AN-5 p.96]: Dunn writes the compression (A + 20 dB) - B, positive when the output falls short;
    # the program states it as B - (A + 20 dB), negative when short
    g = gain_db_v_per_fs(0.2)                                  # 0.2 V at -20 dBFS: 2 V for full scale
    assert g == pytest.approx(db(2.0), abs=1e-9)
    assert compression_db(2.0, g) == pytest.approx(0.0, abs=1e-9)
    assert compression_db(1.9, g) == pytest.approx(db(1.9 / 2.0), abs=1e-9)   # short at full scale: negative
    with pytest.raises(ValueError):
        gain_db_v_per_fs(0.0)


# --- dac.grid: the program's own loop arithmetic [design 5.1, 5.3] ---

def test_loop_length_keeps_997_hz_where_it_is():
    for rate in (44100, 48000, 96000, 192000):
        N, k = loop_length(rate, 997.0)
        assert (N, k) == (rate, 997) and math.gcd(N, k) == 1


def test_loop_length_moves_16_khz_off_its_three_phases():
    rate = 48000
    assert distinct_phases(48000, 16000) == 3                 # on a loop of whole hertz it visits three phases
    N, k = loop_length(rate, 16000.0)
    assert math.gcd(N, k) == 1 and distinct_phases(N, k) == N >= 4096
    moved = bin_freq(rate, N, k)
    assert moved != 16000.0
    assert abs(moved - 16000.0) < rate / N                    # by less than one bin of its loop
    assert abs(moved - 16000.0) / 16000.0 < 0.05e-2 / 10      # a tenth of [AES17 5.1.4]'s 0.05 % for a generator
    codes = quantise(30000 * np.sin(2 * np.pi * k * np.arange(N) / N))
    assert np.unique(codes).size > 1000                       # it falls on many codes


def test_loop_length_on_many_frequencies():
    rng = np.random.default_rng(1)
    asked = [20.0, 31.5, 41.0, 1000.0, 7993.0, 12000.0, 19999.0] + list(rng.uniform(20, 21000, 8))
    for rate in (44100, 48000):
        for f in asked:
            N, k = loop_length(rate, f)
            assert 4096 <= N <= 1 << 20 and math.gcd(N, k) == 1 and 0 < 2 * k < N
            assert abs(bin_freq(rate, N, k) - f) <= max(rate / N, 0.05e-2 / 10 * f) + 1e-9
    with pytest.raises(ValueError):
        loop_length(48000, 24000.0)
    with pytest.raises(ValueError):
        loop_length(48000, 0.0)


def _clearance(rate, period, record_s):
    """[design 5.1]'s distance worked here apart from dac.grid, in exact fractions: from each of 50 and 60 Hz to the
    fifth harmonic and 1 and 8 kHz, in hertz to the nearest multiple of rate / period, over the averaged record's bin
    width rate / (P period), P the whole periods in record_s."""
    from fractions import Fraction
    P = max(1, int(record_s * rate // period))
    width = Fraction(rate, P * period)
    step = Fraction(rate, period)
    keep = [m * h for m in (50, 60) for h in range(1, 6)] + [1000, 8000]
    return min(float(abs(f - round(Fraction(f) / step) * step) / width) for f in keep if f < rate / 2)


def test_mains_clear_period_keeps_clear_by_an_independent_count():
    for rate in (44100, 48000):
        N = mains_clear_period(rate, near_frames=4096, record_s=1.4)     # one reading's record
        assert _clearance(rate, N, 1.4) > 3
        assert mains_clearance_bins(rate, N, record_s=1.4) == pytest.approx(_clearance(rate, N, 1.4), abs=1e-9)
        assert 2048 <= N <= 6144
    # the rule can fail: a second's loop has every hertz as a bin; a tenth of a second has 50 Hz on one
    assert not mains_clear(48000, 48000, record_s=1.4)
    assert not mains_clear(48000, 4800, record_s=1.4)
    assert _clearance(48000, 4800, 1.4) == 0.0
    assert mains_clearance_bins(48000, 4800, record_s=1.4) == pytest.approx(0.0, abs=1e-9)
    assert mains_clear_period(48000, near_frames=4800, record_s=1.4) != 4800
    # planted near misses: periods with something 1 to 2 record bins from one of their bins are refused
    for N, rec in ((2504, 1.4), (2506, 1.4), (60026, 40.0)):
        assert 1.0 < _clearance(48000, N, rec) < 2.0
        assert not mains_clear(48000, N, record_s=rec)
        assert mains_clear(48000, N, record_s=rec, bins=0.5)              # and are clear by a looser count


def test_mains_clear_period_of_a_usual_multitone_length():
    """A period of 65 536 frames is found when the record it is averaged over is given: 40 s is about 29 periods at
    48 kHz. One reading's 1.4 s holds a single period, whose bins every tone lies within half a bin of."""
    for rate in (44100, 48000, 96000):
        N = mains_clear_period(rate, near_frames=65536, record_s=40.0)
        assert abs(N - 65536) <= 65536 // 2 and _clearance(rate, N, 40.0) > 3
    with pytest.raises(ValueError) as e:
        mains_clear_period(48000, near_frames=65536, record_s=1.4)
    assert "record of 1.4 s" in str(e.value)
    with pytest.raises(ValueError) as e:                                  # its words never in exponent notation
        mains_clear_period(48000, near_frames=65536, record_s=0.00001234)
    assert "record of 0.0000123 s" in str(e.value)
    # the record has no default: a caller that leaves it out is told, not given one reading's record
    with pytest.raises(TypeError):
        mains_clear_period(48000, near_frames=65536)
    for bad in (0.0, -1.0, float("nan"), True, "40"):
        with pytest.raises(ValueError):
            mains_clear_period(48000, near_frames=4096, record_s=bad)


def test_is_exact_submultiple():
    assert is_exact_submultiple(48000, 12000.0) and is_exact_submultiple(48000, 1000.0)
    assert is_exact_submultiple(44100, 11025.0)
    assert not is_exact_submultiple(48000, 997.0) and not is_exact_submultiple(44100, 1000.0)
    with pytest.raises(ValueError):
        is_exact_submultiple(48000, 0.0)


def test_aes17_frequencies():
    from app.engine import ISO3                               # the program's own list of third-octave centres
    want = [997.0 if f == 1000 else float(f) for f in ISO3]
    assert aes17_frequencies("third") == want
    assert aes17_frequencies("octave") == [31.5, 63.0, 125.0, 250.0, 500.0, 997.0, 2000.0, 4000.0, 8000.0, 16000.0]
    assert aes17_frequencies("third", 40000.0)[-3:] == [25000.0, 31500.0, 40000.0]
    assert aes17_frequencies("third", 15000.0)[-1] == 12500.0
    with pytest.raises(ValueError):
        aes17_frequencies("decade")


OCTAVE_SWEEP = [20.0, 31.5, 63.0, 125.0, 250.0, 500.0, 997.0, 2000.0, 4000.0, 8000.0, 16000.0, 20000.0]


@pytest.mark.parametrize("rate", [44100, 48000])
def test_aes17_sweep_runs_from_20_hz_to_the_band_edge_with_997_hz(rate):
    # [AES17 6.2.3] (and [AES17 6.2.7, 6.3.2, 6.5.2, 6.5.5]): from 20 Hz to the upper band-edge, octave steps at
    # most, 997 Hz among them. [AES17 5.4] Table 3's bold octave series alone has neither end.
    assert aes17_sweep("octave", 20000.0, rate) == OCTAVE_SWEEP
    assert aes17_sweep_shortfalls(OCTAVE_SWEEP, "octave", 20000.0, rate, ref_hz=997.0) == []
    third = aes17_sweep("third", 20000.0, rate)
    assert third[0] == 20.0 and third[-1] == 20000.0 and 997.0 in third and len(third) == 31
    assert aes17_sweep_shortfalls(third, "third", 20000.0, rate) == []
    assert max(b / a for a, b in zip(third, third[1:])) <= 1.28           # Table 3's widest nominal third (125 to 160 Hz)


def test_aes17_sweep_never_passes_the_band_edge_or_what_the_rate_carries():
    assert aes17_sweep("octave", 15000.0, 48000)[-2:] == [8000.0, 15000.0]
    assert aes17_sweep("octave", 20000.0, 32000)[-2:] == [8000.0, 0.49 * 32000]
    assert aes17_sweep("third", 40000.0, 96000)[-1] == 40000.0
    assert aes17_sweep("octave", 16100.0)[-2:] == [8000.0, 16100.0]          # 16 kHz within 1 % of the top is it
    with pytest.raises(ValueError):
        aes17_sweep("decade")


def test_aes17_sweep_shortfalls_name_each_gap():
    table = aes17_frequencies("octave")                      # [AES17 5.4] Table 3's bold series: no 20 Hz, no 20 kHz
    got = aes17_sweep_shortfalls(table, "octave", 20000.0, 48000, ref_hz=997.0)
    assert got == ["the sweep starts at 31.5 Hz, not 20 Hz", "the sweep ends at 16000 Hz, under 20000 Hz"]
    # app/engine's "ISO3" points have 1 kHz, not 997 Hz
    from app.engine import ISO3
    got = aes17_sweep_shortfalls([float(f) for f in ISO3], "octave", 20000.0, 48000, ref_hz=997.0)
    assert got == ["997 Hz is not among the frequencies"]
    got = aes17_sweep_shortfalls([1000.0, 5000.0, 16000.0], "third", 20000.0, 48000)
    assert got[-1] == "the sweep steps by up to 6.97 third octaves, not one at most"
    # a tone moved by a hair onto a co-prime bin still meets the ends; finer steps meet the clause [AES17 5.3]
    moved = [OCTAVE_SWEEP[0] * 1.0002] + [f * 1.00005 for f in OCTAVE_SWEEP[1:-1]] + [19999.0]
    assert aes17_sweep_shortfalls(moved, "octave", 20000.0, 48000, ref_hz=997.0) == []
    assert aes17_sweep_shortfalls(aes17_sweep("third", 20000.0), "octave", 20000.0, 48000, ref_hz=997.0) == []


# --- the band-edge tone [AES17 3.4, 5.1.4] ---

def _every_pcm_rate():
    from dac.sink.files import PCM_RATES
    return PCM_RATES


@pytest.mark.parametrize("rate", _every_pcm_rate())
def test_a_tone_asked_at_the_band_edge_never_moves_past_it(rate):
    # [AES17 3.4]: the passband runs from 20 Hz to the upper band-edge, and every band sum reads only that. The co-prime
    # move used to put 20 kHz at 20 000.98 Hz at 96 and 192 kHz (20 000.58 at 352.8, 20 000.19 at 705.6), past the
    # 20 kHz edge, where THD+N and crosstalk lost their own fundamental. A tone asked at or within the move's
    # tolerance of an edge now moves only into the band, and no further than a tenth of [AES17 5.1.4]'s 0.05 %.
    tol = 0.05e-2 / 10
    for asked in (20000.0, 20000.0 * (1 - tol / 2), 20000.0 * (1 + tol / 2)):
        N, k = loop_length(rate, asked)
        f = bin_freq(rate, N, k)
        assert math.gcd(N, k) == 1 and 4096 <= N <= 1 << 20
        assert f <= min(asked, 20000.0), (rate, asked, f)
        assert asked - f <= 2 * tol * 20000.0, (rate, asked, f)
    for asked in (20.0, 20.0 * (1 - tol / 2), 20.0 * (1 + tol / 2)):
        N, k = loop_length(rate, asked)
        f = bin_freq(rate, N, k)
        assert math.gcd(N, k) == 1
        assert f >= max(asked, 20.0), (rate, asked, f)
        # bounded as the 20 kHz half is: never more than a tenth of [AES17 5.1.4]'s 0.05 % (a whole bin, 20 Hz at
        # 768 kHz, would let a tone a bin too high through)
        assert f - asked <= 2 * tol * 20.0 + 1e-12, (rate, asked, f)
    # a tone well inside the band moves either way, as before, and edges=None restores the old search
    assert loop_length(rate, 16000.0) == loop_length(rate, 16000.0, edges=None)
    assert loop_length(rate, 997.0) == loop_length(rate, 997.0, edges=None)


def test_the_band_edge_rule_is_what_moved_20_khz_at_96_khz():
    # the fault itself, kept as a figure: without the edges the nearest co-prime bin to 20 kHz at 96 kHz lies above it
    N, k = loop_length(96000, 20000.0, edges=None)
    assert bin_freq(96000, N, k) == pytest.approx(20000.976, abs=0.001)
    N, k = loop_length(96000, 20000.0)
    assert 19999.0 <= bin_freq(96000, N, k) < 20000.0
    # another band-edge is passed by the caller
    N, k = loop_length(96000, 40000.0, edges=(20.0, 40000.0))
    assert bin_freq(96000, N, k) <= 40000.0
