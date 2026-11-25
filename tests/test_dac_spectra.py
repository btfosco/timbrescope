"""dac.spectra: window factors from the window as applied [design T8], noise from a spectrum [design T26], bands
fixed in hertz [design T4; AES17 B.5.1], effective averages [Heinzel 2002, section 10], vector averages, exact
periods and line power.

Where the expected figures come from: the noise bandwidths and amplitude factors, Hann 1.5000, Blackman 1.7268
(0.7610), four-term Blackman-Harris 2.0044 (0.7063) [design Appendix B, T8]; NENBW as N sum w^2 / (sum w)^2 and the
spectrum's and density's scaling [Heinzel 2002, eqs. 21 to 24]; HFT248D's 5.6512 bins, its first zero at 11 bins
and highest side lobe of -248.4 dB at 13.37 bins, its 84.1 % overlap with flatnesses 0.934 and 0.659 and overlap
correlation 0.080 [Heinzel 2002, D.3.9, Table 2]; Hann's 50 % overlap with flatnesses 1.000 and 0.707 and
correlation 0.167 [Heinzel 2002, C.4], the correlation by [Heinzel 2002, eq. 27]; white noise's density the same
under every window and length, its band sum the RMS in time [design T26; Dunn AN-5 pp.78-80]; a band summed in hertz,
not in bins, so that noise reads alike at every FFT length [AES17 B.5.1]; Parseval's theorem and the effective
averages of Welch's method (textbook)."""
import math

import numpy as np
import pytest

from dac import spectra as S

from dac.checkvalues import B


def db(x):
    return 10 * math.log10(x)


def white(seed, n, sigma):
    return np.random.default_rng(seed).normal(0.0, sigma, n)


# ---- [design T8]: window factors [design Appendix B] -----------------------------------------------------------------

@pytest.mark.parametrize("name", ["hann", "blackman", "blackmanharris"])
def test_t8_noise_bandwidth_from_the_window_as_applied(name):
    for n in (4096, 32768):
        assert S.nbw_bins(S.window(name, n)) == pytest.approx(B["nbw_bins"][name], abs=1e-4)


@pytest.mark.parametrize("name", ["blackman", "blackmanharris"])
def test_t8_amplitude_factor(name):
    w = S.window(name, 32768)
    assert S.amp_factor(w) == pytest.approx(B["amp_factor"][name], abs=1e-4)
    assert S.amp_factor(w) == pytest.approx(1 / math.sqrt(S.nbw_bins(w)), rel=1e-12)


def test_amp_factor_is_not_the_plain_coherent_gain():
    # [design Appendix B]'s factor is mean/RMS; the plain coherent gain (the mean) is a different number, 0.42 for
    # Blackman
    w = S.window("blackman", 32768)
    assert S.coherent_gain(w) == pytest.approx(0.42, abs=1e-9)
    assert S.amp_factor(w) == pytest.approx(S.coherent_gain(w) / math.sqrt(float(np.mean(w * w))), rel=1e-12)
    assert abs(S.amp_factor(w) - S.coherent_gain(w)) > 0.3


def test_t8_blackman_harris_is_not_the_published_tables_blackman_figure():
    # [design T8]: the published table's 0.7610 is the plain Blackman's; the four-term Blackman-Harris must not read it
    assert abs(S.amp_factor(S.window("blackmanharris", 8192)) - 0.7610) > 0.05


def test_factors_follow_the_window_applied_not_a_table():
    # a window changed by hand (here truncated) reads its own bandwidth, not the name's
    w = S.window("hann", 4096)
    w2 = w.copy()
    w2[:512] = 0.0
    assert S.nbw_bins(w2) == pytest.approx(len(w2) * np.sum(w2 ** 2) / np.sum(w2) ** 2, rel=1e-12)
    assert abs(S.nbw_bins(w2) - S.nbw_bins(w)) > 0.02


def test_hft248d_verifies_against_heinzel():
    # [Heinzel 2002, D.3.9, eqs. 194, 195]: NENBW 5.6512 bins, first zero at 11 bins, highest side lobe -248.4 dB at
    # 13.37 bins
    w = S.window("hft248d", 4096)
    assert S.nbw_bins(w) == pytest.approx(5.6512, abs=1e-4)
    pad = 64
    X = np.abs(np.fft.rfft(w, len(w) * pad))
    X /= X[0]
    side = X[int(11.2 * pad):60 * pad]
    k = int(np.argmax(side))
    assert 20 * np.log10(side[k]) == pytest.approx(-248.4, abs=0.1)
    assert (k + int(11.2 * pad)) / pad == pytest.approx(13.37, abs=0.03)
    # the first zero at 11 bins: everything past it is the side lobes
    assert 20 * np.log10(X[11 * pad]) < -240


def test_hft248d_flat_top_reads_a_tone_between_bins():
    fs, n = 48000, 8192
    for off in (0.0, 0.25, 0.5):
        f = (1000 + off) * fs / n
        x = math.sqrt(2) * 0.5 * np.sin(2 * np.pi * f * np.arange(n) / fs)
        sp = S.power_average(x, fs, n, "hft248d", overlap=0.0)
        assert 20 * np.log10(sp.amp.max() / 0.5) == pytest.approx(0.0, abs=0.0015)


def test_windows_list_and_unknown_window():
    for name in ("hann", "blackman", "blackmanharris", "flattop", "kaiser14", "hft248d"):
        assert name in S.WINDOWS and len(S.window(name, 64)) == 64
    with pytest.raises(ValueError):
        S.window("gauss", 64)


# ---- the scaling: tones and densities --------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["hann", "blackman", "blackmanharris", "flattop", "kaiser14", "hft248d"])
def test_bin_centred_tone_reads_its_rms_and_its_lobe_holds_its_power(name):
    fs, n = 192000, 16384
    f = 997 * fs / n                      # on bin 997
    a = 0.3                               # V RMS
    x = a * math.sqrt(2) * np.cos(2 * np.pi * f * np.arange(4 * n) / fs + 0.4)
    sp = S.power_average(x, fs, n, name)
    assert sp.amp[997] == pytest.approx(a, rel=1e-6)
    assert S.line_power(sp, f) == pytest.approx(a * a, rel=1e-6)
    assert sp.pwr[997] == pytest.approx(a * a / sp.nbw_bins, rel=1e-6)


def test_line_power_of_a_tone_between_bins():
    fs, n = 192000, 16384
    f = 997.37 * fs / n
    x = 0.3 * math.sqrt(2) * np.cos(2 * np.pi * f * np.arange(4 * n) / fs)
    for name in ("blackmanharris", "kaiser14", "hft248d"):
        sp = S.power_average(x, fs, n, name)
        assert S.line_power(sp, f) == pytest.approx(0.09, rel=2e-3)


def test_dc_level_reads_as_itself():
    fs, n = 48000, 4096
    sp = S.exact(np.full(n, 0.25), fs)
    assert sp.amp[0] == pytest.approx(0.25, rel=1e-12)
    assert sp.pwr[0] == pytest.approx(0.0625, rel=1e-12)
    assert np.all(sp.pwr[1:] < 1e-25)


def test_exact_period_lines_on_bins_and_parseval():
    fs, n = 48000, 4800
    t = np.arange(n) / fs
    x = 0.7 * np.sin(2 * np.pi * 1000 * t) + 0.01 * np.cos(2 * np.pi * 3000 * t + 1) + 0.002
    sp = S.exact(x, fs)
    assert sp.window_name == "rect" and sp.nbw_bins == 1.0
    assert sp.amp[100] == pytest.approx(0.7 / math.sqrt(2), rel=1e-12)
    assert S.line_power(sp, 3000.0) == pytest.approx(0.01 ** 2 / 2, rel=1e-9)
    assert np.sum(sp.pwr) == pytest.approx(np.mean(x * x), rel=1e-12)


def test_vector_average_keeps_the_locked_tone_and_lowers_the_noise():
    fs, n, m = 48000, 4800, 16
    t = np.arange(n) / fs
    tone = 0.1 * math.sqrt(2) * np.sin(2 * np.pi * 1000 * t)
    sig = 1e-3
    blocks = np.array([tone + white(100 + i, n, sig) for i in range(m)])
    va = S.vector_average(blocks, fs)
    assert va.amp[100] == pytest.approx(0.1, rel=2e-3)
    assert va.effective_averages == 1.0 and va.averages == m
    noise_v = S.band_power(va, 2000, 20000)
    noise_p = S.band_power(S.power_average(blocks.ravel(), fs, n, "rect", overlap=0.0), 2000, 20000)
    want = sig ** 2 * 18000 / (fs / 2)
    assert db(noise_p / want) == pytest.approx(0.0, abs=0.15)          # the power average keeps the noise
    assert db(noise_v / want) == pytest.approx(-db(m), abs=0.5)        # the vector average lowers it by M


# ---- [design T26]: noise from a spectrum [Dunn AN-5 pp.78-80; Heinzel 2002, eq. 24] ----------------------------------

RECORD = 1 << 19


@pytest.mark.parametrize("fs", [48000, 192000, 384000])
def test_t26_white_noise_reads_the_same_density_everywhere(fs):
    sigma = 2e-3
    x = white(fs, RECORD, sigma)
    true = sigma / math.sqrt(fs / 2)
    seen = []
    for n in (4096, 32768, 262144):
        for name in ("hann", "blackmanharris", "flattop", "kaiser14"):
            sp = S.power_average(x, fs, n, name)
            d = S.density(sp)
            got = math.sqrt(float(np.mean(d * d)))
            assert 20 * math.log10(got / true) == pytest.approx(0.0, abs=0.1), (n, name)
            seen.append(got)
            # the ends' half cells read the same density as the rest, on average over the record
            assert np.isfinite(d).all()
    assert 20 * math.log10(max(seen) / min(seen)) < 0.1


@pytest.mark.parametrize("fs", [48000, 192000, 384000])
def test_t26_band_sum_equals_the_rms_through_the_same_band_in_time(fs):
    sigma = 2e-3
    x = white(fs + 1, 4 * RECORD, sigma)    # long, so the blocks' uneven weighting of the record's samples stays under 0.03 dB
    x = x - x.mean()
    lo, hi = 20.0, 20000.0
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / fs)
    X[(f < lo) | (f > hi)] = 0.0                       # a brick-wall filter of the record
    rms2 = float(np.mean(np.fft.irfft(X, len(x)) ** 2))
    for n in (4096, 32768, 262144):
        for name in ("hann", "blackmanharris", "flattop", "kaiser14"):
            bp = S.band_power(S.power_average(x, fs, n, name), lo, hi)
            assert db(bp / rms2) == pytest.approx(0.0, abs=0.05), (n, name)


@pytest.mark.parametrize("name", ["hann", "blackmanharris"])
def test_t26_density_at_the_dc_and_half_rate_cells(name):
    # [design T26]'s "every bin": the two end cells are half a bin each, and white noise must read the same density
    # there. Short blocks, many of them, so each end cell's average is tight (about 0.04 dB scatter); detrend "none",
    # since a mean taken off takes part of the noise at DC with it (density's docstring)
    fs, n, sigma = 48000, 256, 1e-3
    sp = S.power_average(white(21, 1 << 22, sigma), fs, n, name, detrend="none")
    d2 = S.density(sp) ** 2
    true = 2 * sigma ** 2 / fs
    assert db(d2[0] / true) == pytest.approx(0.0, abs=0.2)
    assert db(d2[-1] / true) == pytest.approx(0.0, abs=0.2)
    assert db(float(np.mean(d2[1:-1])) / true) == pytest.approx(0.0, abs=0.05)


def test_density_and_level_convert_through_the_stored_bandwidth():
    fs, n = 192000, 8192
    sp = S.power_average(white(7, 8 * n, 1e-3), fs, n, "blackmanharris")
    d = S.density(sp)
    k = slice(1, -1)
    assert np.allclose(d[k] ** 2 * sp.nbw_bins * sp.bin_hz, sp.amp[k] ** 2, rtol=1e-12)
    assert np.allclose(d[k] ** 2 * sp.bin_hz, sp.pwr[k], rtol=1e-12)
    assert sp.to_json()["nbwBins"] == pytest.approx(S.nbw_bins(S.window("blackmanharris", n)))


# ---- [design T4; AES17 B.5.1]: bands fixed in hertz ------------------------------------------------------------------

def _flat(fs, n, level=1e-12):
    f = np.fft.rfftfreq(n, 1 / fs)
    p = np.full(len(f), level * fs / n)
    p[0] *= 0.5
    p[-1] *= 0.5
    return S.Spec(f, p, np.sqrt(p * 1.5), fs, n, "hann", 1.5, 1, 1.0)


def test_annex_b_a_band_is_its_width_in_hertz_at_every_fft_length():
    fs = 192000
    for lo, hi in ((20.0, 20000.0), (7952.0 - 20, 7952.0 + 20), (1750.0, 2250.0), (37.3, 41.9)):
        for n in (4096, 32768, 262144):
            assert S.band_power(_flat(fs, n), lo, hi) == pytest.approx(1e-12 * (hi - lo), rel=1e-9)


def test_counting_whole_bins_would_move_with_the_fft_length():
    # the fault the bin weights prevent: a 40 Hz band counted by bin centres at a 47 Hz bin is a bin or nothing
    fs, n = 192000, 4096
    sp = _flat(fs, n)
    lo, hi = 7932.0, 7972.0
    whole = float(np.sum(sp.pwr[(sp.f >= lo) & (sp.f <= hi)]))
    assert abs(db(max(whole, 1e-30) / (1e-12 * 40))) > 0.05
    assert db(S.band_power(sp, lo, hi) / (1e-12 * 40)) == pytest.approx(0.0, abs=1e-9)


def test_t4_the_same_recording_at_three_fft_lengths_gives_the_same_band_sums():
    fs = 192000
    t = np.arange(1 << 20) / fs
    x = (0.5 * math.sqrt(2) * np.sin(2 * np.pi * 997.3 * t)
         + 1e-3 * math.sqrt(2) * np.sin(2 * np.pi * 2003.7 * t)
         + 1e-3 * math.sqrt(2) * np.sin(2 * np.pi * 16021.1 * t)
         + white(4, len(t), 1e-4))
    bands = ((20.0, 20000.0), (1750.0, 2250.0), (15750.0, 16250.0))
    sums = {b: [] for b in bands}
    for n in (4096, 32768, 262144):
        sp = S.power_average(x, fs, n, "blackmanharris")
        for b in bands:
            sums[b].append(S.band_power(sp, *b))
    for b, v in sums.items():
        assert db(max(v) / min(v)) < 0.05, (b, v)
    # and each band holds what was put in it
    assert db(sums[(1750.0, 2250.0)][0] / (1e-6 + 1e-8 * 500 / (fs / 2))) == pytest.approx(0.0, abs=0.05)


def test_band_power_through_a_weighting_and_a_notch():
    from dac import filters as F
    sp = _flat(192000, 32768)
    plain = S.band_power(sp, 20, 20000)
    assert S.band_power(sp, 20, 20000, weight="none") == plain
    assert S.band_power(sp, 20, 20000, weight="A") < plain
    assert S.band_power(sp, 20, 20000, notch=F.Notch(997.0, 3.0)) < plain


# ---- [AES17 5.2.8, B.5.1; design Decision 8]: the removed-bins notch on a spectrum -----------------------------------

def test_removed_bins_width_is_fixed_in_hertz_at_every_fft_length():
    from dac import filters as F
    fs = 192000
    nt = F.Notch(997.3, 3.0, "removed-bins")                    # f0/Q = 332.4 Hz, wider than any lobe here
    for n in (4096, 32768, 262144):
        sp = _flat(fs, n)
        assert S.notch_as_applied(sp, nt) is nt
        removed = S.band_power(sp, 20, 20000) - S.band_power(sp, 20, 20000, notch=nt)
        assert removed / 1e-12 == pytest.approx(997.3 / 3.0, rel=1e-9), n


@pytest.mark.parametrize("n", [4096, 32768])
def test_removed_bins_narrower_than_the_lobe_never_leave_the_fundamental_in(n):
    # a 0 dBV tone between bins under Blackman-Harris, and a removed band of 12 Hz (narrower than a bin at n 4096,
    # 192 kHz): the notch must take the whole of the tone's lobe, leaving the noise and nothing of the fundamental
    from dac import filters as F
    fs, sigma = 192000, 1e-3
    t = np.arange(16 * n) / fs
    noise = white(31, len(t), sigma)
    x = math.sqrt(2) * np.sin(2 * np.pi * 1000.0 * t) + noise
    # detrend "none": taking the record's mean off would put the tone's part-period mean at DC, which is not the notch
    sp = S.power_average(x, fs, n, "blackmanharris", detrend="none")
    asked = F.Notch(1000.0, 3.0, "removed-bins", width_hz=12.0)
    used = S.notch_as_applied(sp, asked)
    assert used.width == pytest.approx(9 * fs / n) and used.widened_from_hz == 12.0
    assert "widened from 12 Hz" in used.describe()
    left = S.band_power(sp, 20, 20000, notch=asked)
    want = S.band_power(S.power_average(noise, fs, n, "blackmanharris", detrend="none"), 20, 20000, notch=asked)
    assert db(left / want) == pytest.approx(0.0, abs=0.1)
    assert db(left / S.band_power(sp, 20, 20000)) < -40


def test_removed_bins_need_a_known_lobe():
    from dac import filters as F
    sp = _flat(192000, 4096)
    sp.window_name = "unknown"
    with pytest.raises(ValueError):
        S.band_power(sp, 20, 20000, notch=F.Notch(997.0, 3.0, "removed-bins"))
    assert S.band_power(sp, 20, 20000, notch=F.Notch(997.0, 3.0)) > 0     # a second-order notch needs no lobe


# ---- [Heinzel 2002, section 10]: overlap and effective averages ------------------------------------------------------

def test_overlap_figures_agree_with_heinzels_tables():
    # Hann [Heinzel 2002, C.4]: 50 %, flatnesses 1.000 and 0.707, correlation 0.167; HFT248D [Heinzel 2002, D.3.9]:
    # 84.1 %, 0.934 and 0.659, correlation 0.080
    w = S.window("hann", 8192)
    assert S.overlap_correlation(w, 4096) == pytest.approx(0.167, abs=5e-4)
    assert S.flatness(w, 0.5) == pytest.approx(1.000, abs=5e-4)
    assert S.flatness(w, 0.5, power=True) == pytest.approx(0.707, abs=5e-4)
    assert S.recommended_overlap("hann") == pytest.approx(0.500, abs=1e-3)
    h = S.window("hft248d", 8192)
    hop = int(round(8192 * (1 - 0.841)))
    assert S.recommended_overlap("hft248d") == pytest.approx(0.841, abs=1e-3)
    assert S.flatness(h, 0.841) == pytest.approx(0.934, abs=1e-3)
    assert S.flatness(h, 0.841, power=True) == pytest.approx(0.659, abs=1e-3)
    assert S.overlap_correlation(h, hop) == pytest.approx(0.080, abs=1e-3)


def test_effective_averages_of_50_percent_hann():
    w = S.window("hann", 1024)
    # Welch's variance (textbook; not given in Heinzel) with Heinzel's overlap correlation c = 1/6
    # [Heinzel 2002, eq. 27; C.4]: M / (1 + 2 (1 - 1/M) c^2)
    for m in (2, 8, 100):
        assert S.effective_averages(w, 512, m) == pytest.approx(m / (1 + 2 * (1 - 1 / m) / 36), rel=1e-9)
    assert S.effective_averages(w, 1024, 8) == 8.0               # no overlap: the count
    sp = S.power_average(np.zeros(1024 * 9 // 2), 48000, 1024, "hann", 0.5)
    assert sp.averages == 8 and sp.effective_averages == pytest.approx(8 / (1 + 2 * (7 / 8) / 36), rel=1e-9)


def test_effective_averages_match_the_scatter_of_gaussian_noise():
    n, m, trials = 1024, 8, 400
    rng = np.random.default_rng(11)
    est = []
    for _ in range(trials):
        sp = S.power_average(rng.normal(0, 1, n * (m + 1) // 2), 48000, n, "hann", 0.5, detrend="none")
        est.append(sp.pwr[8:n // 2 - 8])
    est = np.array(est)
    rel_var = float(np.mean(est.var(axis=0) / est.mean(axis=0) ** 2))
    m_eff = sp.effective_averages
    assert rel_var * m_eff == pytest.approx(1.0, abs=0.02)
    assert abs(rel_var * m - 1.0) > 0.03                         # the plain count would be visibly wrong


def test_power_average_refuses_bad_arguments():
    with pytest.raises(ValueError):
        S.power_average(np.zeros(100), 48000, 4096)
    with pytest.raises(ValueError):
        S.power_average(np.zeros((4096, 2)), 48000, 1024)
    with pytest.raises(ValueError):
        S.power_average(np.zeros(4096), 48000, 1024, overlap=1.0)
    with pytest.raises(ValueError):
        S.power_average(np.zeros(4096), 48000, 1024, detrend="linear")
