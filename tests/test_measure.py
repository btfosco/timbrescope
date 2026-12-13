import numpy as np
import pytest

from qa403 import measure as M

FS = 48000


def sine(f, dbv, n, phase=0.3):
    return np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f * np.arange(n) / FS + phase)


def centred(f, n):
    return round(f / (FS / n)) * FS / n


def test_level_of_a_bin_centred_tone():
    n = 32768
    f = centred(1000, n)
    r = M.analyse_tone(sine(f, -6.0, n), FS, f)
    assert r.level_dbv == pytest.approx(-6.0, abs=0.001)
    assert r.peak_dbv == pytest.approx(-6.0, abs=0.001)
    assert r.freq_hz == pytest.approx(f)


def test_flat_top_reads_an_off_bin_tone():
    n = 32768
    f = centred(1000, n) + 0.4 * FS / n
    s = M.spectrum(sine(f, 0.0, n), FS, "flattop")
    assert M.dbv(float(s.amp.max())) == pytest.approx(0.0, abs=0.02)


@pytest.mark.parametrize("win", ["hann", "flattop", "rect"])
def test_thd_of_known_harmonics(win):
    n = 65536
    f = centred(1000, n)
    x = sine(f, 0.0, n) + sine(2 * f, -80, n, 1.1) + sine(3 * f, -90, n, 2.0)
    r = M.analyse_tone(x, FS, f, window_name=win)
    expected = 10 * np.log10(1e-8 + 1e-9)
    assert r.thd_db == pytest.approx(expected, abs=0.05)
    h = dict(r.harmonics_dbc)
    assert h[2] == pytest.approx(-80, abs=0.05) and h[3] == pytest.approx(-90, abs=0.05)
    assert r.thd_pct == pytest.approx(100 * 10 ** (expected / 20), rel=0.01)


def test_thdn_and_snr_with_known_noise():
    n = 131072
    f = centred(1000, n)
    rng = np.random.default_rng(0)
    x = sine(f, 0.0, n) + rng.normal(0, 10 ** (-100 / 20), n)     # white, -100 dBV over 0-24 kHz
    r = M.analyse_tone(x, FS, f)
    in_band = -100 + 10 * np.log10(19980 / 24000)
    assert r.level_dbv == pytest.approx(0.0, abs=0.01)
    assert r.thdn_db == pytest.approx(in_band, abs=0.2)
    assert r.snr_db == pytest.approx(-in_band, abs=0.2)


def test_a_weighting_reference_values():
    g = 10 * np.log10(M.a_weighting(np.array([100.0, 1000.0, 10000.0])))
    assert g[0] == pytest.approx(-19.1, abs=0.1)
    assert g[1] == pytest.approx(0.0, abs=0.05)
    assert g[2] == pytest.approx(-2.5, abs=0.1)


def test_noise_analysis_finds_dc_and_a_hum_line():
    n = 32768
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1e-6, n) + sine(centred(60, n), -130, n) + 0.009
    r = M.analyse_noise(x, FS)
    assert r.dc_v == pytest.approx(0.009, abs=1e-5)
    line = r.lines[0]
    assert line.freq_hz == 60 and line.level_dbv == pytest.approx(-130, abs=0.5)
    assert line.above_noise_db > 10
    assert r.a_weighted_dbv < r.rms_dbv                       # white noise: A-weighting cuts the top octave


def test_a_weighted_thdn_of_a_known_third_harmonic():
    n = 65536
    f = centred(1000, n)
    x = sine(f, 0.0, n) + sine(3 * f, -80, n, 0.7)
    a3k = 10 * np.log10(M.a_weighting(np.array([3 * f])))[0]       # about +1.2 dB at 3 kHz
    r = M.analyse_tone(x, FS, f, weighting="A")
    assert r.thdn_db == pytest.approx(-80 + a3k, abs=0.1)
    assert M.analyse_tone(x, FS, f, lo=22, hi=22000).thdn_db == pytest.approx(-80, abs=0.1)


def test_frequency_response_of_a_delayed_copy():
    from qa403 import signals
    n = 65536
    full, block = signals.log_sweep(10, 22000, 0.0, FS, n)
    response = np.concatenate([np.zeros(46), block])[:n] * 10 ** (-1 / 20)    # 1 dB down, 46 frames late
    fr = M.frequency_response(block, response, FS)
    assert fr.delay_frames == pytest.approx(46, abs=0.01)
    assert np.allclose(fr.gain_db, -1.0, atol=0.01)
    assert np.allclose(fr.phase_deg, 0.0, atol=0.5)


def test_frequency_response_removes_a_fractional_delay():
    from qa403 import signals
    n = 65536
    full, block = signals.log_sweep(10, 22000, 0.0, FS, n)
    f = np.fft.rfftfreq(n, 1 / FS)
    response = np.fft.irfft(np.fft.rfft(block) * np.exp(-2j * np.pi * f * 46.3 / FS), n)
    fr = M.frequency_response(block, response, FS)
    assert fr.delay_frames == pytest.approx(46.3, abs=0.01)
    assert np.allclose(fr.phase_deg[fr.f < 18000], 0.0, atol=0.5)


@pytest.mark.parametrize("win", ["rect", "bartlett", "hamming", "hann", "blackmanharris", "flattop"])
def test_every_window_reads_a_bin_centred_tone_and_its_harmonics(win):
    n = 65536
    f = centred(1000, n)
    x = sine(f, -3.0, n) + sine(2 * f, -83, n, 1.1)
    r = M.analyse_tone(x, FS, f, window_name=win)
    assert r.level_dbv == pytest.approx(-3.0, abs=0.01)
    assert dict(r.harmonics_dbc)[2] == pytest.approx(-80, abs=0.1)


def test_c_weighting_reference_values():
    g = 10 * np.log10(M.c_weighting(np.array([31.5, 100.0, 1000.0, 10000.0])))
    assert g[0] == pytest.approx(-3.0, abs=0.1)
    assert g[1] == pytest.approx(-0.3, abs=0.1)
    assert g[2] == pytest.approx(0.0, abs=0.05)
    assert g[3] == pytest.approx(-4.4, abs=0.1)


def test_harmonics_can_stop_at_a_given_order():
    n = 65536
    f = centred(1000, n)
    x = sine(f, 0.0, n) + sine(3 * f, -80, n, 0.4) + sine(7 * f, -80, n, 0.9)
    assert M.analyse_tone(x, FS, f).thd_db == pytest.approx(-80 + 10 * np.log10(2), abs=0.05)
    assert M.analyse_tone(x, FS, f, max_harmonic=5).thd_db == pytest.approx(-80, abs=0.05)


def test_synchronous_averaging_lowers_the_noise_and_power_averaging_does_not():
    n, k = 16384, 16
    f = centred(1000, n)
    rng = np.random.default_rng(3)
    tone = sine(f, -20.0, n * k)                              # bin-centred: every block holds whole cycles
    x = tone + rng.normal(0, 10 ** (-90 / 20), n * k)
    blocks = x.reshape(k, n)
    one = M.analyse_tone_spectrum(M.spectrum(blocks[0], FS), f)
    pw = M.analyse_tone_spectrum(M.average_spectra(blocks, FS, mode="power"), f)
    sy = M.analyse_tone_spectrum(M.average_spectra(blocks, FS, mode="sync"), f)
    assert pw.level_dbv == pytest.approx(one.level_dbv, abs=0.05)
    assert pw.snr_db == pytest.approx(one.snr_db, abs=0.5)
    assert sy.snr_db == pytest.approx(one.snr_db + 10 * np.log10(k), abs=0.6)
    assert sy.level_dbv == pytest.approx(-20.0, abs=0.05)


@pytest.mark.parametrize("f_set, lo, hi", [(20.5, 20.0, 20000.0), (19990.0, 20.0, 20000.0), (22.3, 22.0, 22000.0)])
def test_a_tone_at_a_band_edge_still_reads_its_full_level(f_set, lo, hi):
    n = 32768
    f = centred(f_set, n)
    r = M.analyse_tone(sine(f, -3.0, n) + sine(2 * f, -103, n), FS, f, lo=lo, hi=hi)
    assert r.level_dbv == pytest.approx(-3.0, abs=0.005)
    assert r.fundamental_dbv == pytest.approx(-3.0, abs=0.005)
    if 2 * f <= hi:
        assert dict(r.harmonics_dbc)[2] == pytest.approx(-100, abs=0.1)


@pytest.mark.parametrize("win", ["flattop", "blackmanharris", "hann"])
def test_a_tone_a_few_bins_from_dc_with_a_wide_window(win):
    n = 8192                                       # 5.9 Hz bins: 20.5 Hz is bin 3.5, inside flat top's 5-bin lobe
    f = centred(20.5, n)
    r = M.analyse_tone(sine(f, -10.0, n), FS, f, lo=10, window_name=win)
    assert r.fundamental_dbv == pytest.approx(-10.0, abs=0.1)   # flat top's lobe meets the tone's mirror below DC: -0.06 dB


def test_harmonics_too_close_to_the_fundamental_are_not_counted():
    """A tone only a few bins up (17.6 Hz in an 8k FFT, bin 3 with Hann): H2's lobe overlaps the fundamental's, so
    THD can't be measured and reads nothing (it read -7.8 dB before), and nor can THD+N or the SNR: any notch wide
    enough for the fundamental takes in part of H2 (THD+N read 6 dB low). harmonics_unread says why. A tone 7 bins up
    is fine."""
    from qa403.measure import analyse_tone
    fs, n = 48000, 8192
    k = np.arange(n)
    for kbin, expect_thd in ((3, False), (7, True)):
        f = kbin * fs / n
        x = np.sin(2 * np.pi * f * k / fs) + 1e-4 * np.sin(2 * np.pi * 2 * f * k / fs)
        r = analyse_tone(x, fs, f, lo=10.0, hi=20000.0, window_name="hann")
        if expect_thd:
            assert r.thd_db == pytest.approx(-80.0, abs=0.5) and r.thdn_db < -75 and not r.harmonics_unread
        else:
            assert r.harmonics_unread and r.harmonics_dbc == []
            assert np.isnan(r.thd_db) and np.isnan(r.thdn_db) and np.isnan(r.snr_db)


def _comb(kbin, n, orders=range(2, 21), dbc=-40.0, noise_dbv=-120.0, seed=2):
    """A tone at 0 dBV on bin kbin of an n-point record with harmonics at `dbc`, and white noise."""
    f = kbin * FS / n
    x = sine(f, 0.0, n)
    for h in orders:
        x = x + sine(h * f, dbc, n, 0.3 * h)
    x = x + 10 ** (noise_dbv / 20) * np.random.default_rng(seed).standard_normal(n)
    return f, x


@pytest.mark.parametrize("win,kbin", [("hann", 5), ("hann", 6), ("blackmanharris", 9), ("blackmanharris", 10)])
def test_a_low_tones_harmonic_floors_leave_the_other_harmonics_out(win, kbin):
    """A low tone with many harmonics a few bins apart (8k FFT, H2 to H20 at -40 dBc): each harmonic's floor was the
    median of 16 bins either side, which held its neighbours' lobes, so the floor was a harmonic, every harmonic read
    under it and THD read nothing (Hann bins 5 and 6), or 1.3 dB low with one missing (Blackman-Harris 9 and 10). The
    floor is read from bins that hold no line."""
    n = 8192
    f, x = _comb(kbin, n)
    r = M.analyse_tone(x, FS, f, window_name=win, max_harmonic=10)
    assert not r.harmonics_unread
    assert r.thd_db == pytest.approx(10 * np.log10(9e-4), abs=0.2)
    for h, d in r.harmonics_dbc:
        assert d == pytest.approx(-40.0, abs=0.2), h
    assert max(v for _, v in r.harmonic_floors_dbc) < -100


def test_harmonics_whose_lobes_fill_the_bins_between_them_are_not_read():
    """Kaiser 14 (a lobe of 5 bins either side, every bin of it filled) on bin 11 of an 8k FFT: the harmonics' lobes
    leave too few bins without a line to read a floor from, so THD and the SNR read nothing and harmonics_unread says
    why (THD read -37 dB for a true -30.5, harmonics under a floor of -46 dBc); THD+N, which needs no harmonic told
    apart, still reads."""
    n = 8192
    f, x = _comb(11, n)
    r = M.analyse_tone(x, FS, f, window_name="kaiser14", max_harmonic=10)
    assert r.harmonics_unread and r.harmonics_crowded and r.harmonics_dbc == []
    assert np.isnan(r.thd_db) and np.isnan(r.snr_db) and r.thd_bound_db is None
    assert r.thdn_db == pytest.approx(10 * np.log10(19e-4), abs=0.2)


def clip_shaped(n, noise_dbv=-116.7, seed=3):
    """1 kHz (bin-centred) at 0 dBV with odd harmonics H3 to H19 falling 1/n^2 from -60 dBc, as a symmetric clip
    leaves them, and white noise of noise_dbv over 20 Hz to 20 kHz."""
    f = centred(1000, n)
    x = sine(f, 0.0, n)
    for h in range(3, 20, 2):
        x = x + sine(h * f, -60.0 - 40 * np.log10(h / 3), n, 0.2 * h)
    sd = 10 ** (noise_dbv / 20) * np.sqrt((FS / 2) / 19980.0)
    return f, x + np.random.default_rng(seed).normal(0.0, sd, n)


@pytest.mark.parametrize("top", [10, 5])
def test_the_snr_leaves_out_every_harmonic_in_the_band_not_only_those_thd_counts(top):
    """With Maximum harmonic order H10 (or H5), H11 to H19 were read as noise: SNR 79.4 dB and the noise -79.4 dBV (72.4
    with H5) for a true 116.7. THD still counts to H10 (or H5)."""
    n = 131072
    f, x = clip_shaped(n)
    r = M.analyse_tone(x, FS, f, max_harmonic=top)
    assert r.snr_db == pytest.approx(116.7, abs=0.5)
    assert r.noise_dbv == pytest.approx(-116.7, abs=0.5)
    assert max(h for h, _ in r.harmonics_dbc) == top


@pytest.mark.parametrize("name,side_db", [("kaiser5", -36), ("kaiser7", -50), ("kaiser14", -100)])
def test_kaiser_windows_read_level_distortion_and_noise_true(name, side_db):
    fs, n = 48000, 32768
    t = np.arange(n) / fs
    rng = np.random.default_rng(4)
    f0 = 1000.3                                                 # between bins: the window has to cope
    x = 0.5 * np.sin(2 * np.pi * f0 * t) + 0.5e-3 * np.sin(2 * np.pi * 2 * f0 * t) + 1e-6 * rng.standard_normal(n)
    r = M.analyse_tone(x, fs, f0, window_name=name)
    assert r.level_dbv == pytest.approx(20 * np.log10(0.5 / np.sqrt(2)), abs=0.02)
    assert dict(r.harmonics_dbc)[2] == pytest.approx(-60.0, abs=0.1)
    # white noise of 1 uV RMS per sample over 24 kHz: 20 Hz - 20 kHz holds 19980/24000 of its power
    noise = M.analyse_tone(1e-6 * rng.standard_normal(n) + 1e-9 * np.sin(2 * np.pi * 1000 * t), fs, 1000.0, window_name=name)
    assert M.db_power(M.band_power(M.spectrum(1e-6 * rng.standard_normal(n), fs, name))) == pytest.approx(-120 + 10 * np.log10(19980 / 24000), abs=0.3)
    # the first sidelobe is where the theory puts it, and the leakage at this length follows the window
    lobe = M._LOBE[name]
    assert 20 * np.log10(np.max(M.leak_ratio(name, n, np.linspace(lobe + 0.6, lobe + 6, 200)))) < side_db + 4
    assert 1.0 < M.enbw(name) < 2.6 and noise is not None


def test_exponential_averaging_weights_the_newest_blocks():
    fs, n = 48000, 4096
    rng = np.random.default_rng(9)
    quiet = [1e-6 * rng.standard_normal(n) for _ in range(12)]
    loud = [1e-4 * rng.standard_normal(n) for _ in range(4)]            # the last four blocks are 40 dB louder
    w = (1 - 1 / 4) ** np.arange(15, -1, -1)
    lin = M.average_spectra(quiet + loud, fs)
    exp = M.average_spectra(quiet + loud, fs, weights=w)
    share = w[-4:].sum() / w.sum()                                       # how much of the average the loud blocks are
    assert M.db_power(M.band_power(exp) / M.band_power(lin)) == pytest.approx(10 * np.log10(share / 0.25), abs=0.4)
    assert 4 <= exp.averages <= 8 and lin.averages == 16
    with pytest.raises(ValueError):
        M.average_spectra(quiet, fs, weights=[1, 2])


def test_riaa_and_combined_weightings():
    f = np.array([20.0, 1000.0, 20000.0])
    db = 10 * np.log10(M.weighting_gain("RIAA", f))
    assert db == pytest.approx([19.27, 0.0, -19.62], abs=0.03)             # the standard's table
    assert 10 * np.log10(M.weighting_gain("RIAA inv", f)) == pytest.approx(-db, abs=1e-9)
    user = M.register_weighting([[10, -6.0], [30000, -6.0]])
    both = 10 * np.log10(M.weighting_gain("A+" + user, f))
    assert both == pytest.approx(10 * np.log10(M.a_weighting(f)) - 6.0, abs=1e-9)


def test_snr_with_a_counted_harmonic_above_the_band():
    # 10 kHz at 96 kHz with a third harmonic 60 dB down, at 30 kHz: counted in THD (as far as the analyzer captures),
    # outside the 20 kHz band. The SNR is the tone over the band's noise; it read 300 dB when the harmonic's power was
    # taken off a residual it was never part of.
    fs, n = 96000, 65536
    f0 = round(10000 * n / fs) * fs / n
    t = np.arange(n) / fs
    rng = np.random.default_rng(7)
    sigma = 1e-4
    x = np.sqrt(2) * np.sin(2 * np.pi * f0 * t) + np.sqrt(2) * 1e-3 * np.sin(2 * np.pi * 3 * f0 * t) + sigma * rng.standard_normal(n)
    r = M.analyse_tone(x, fs, f0, lo=20.0, hi=20000.0)
    true_snr = -20 * np.log10(sigma * np.sqrt(19980 / (fs / 2)))       # white noise: the band's share of it
    assert r.thd_db == pytest.approx(-60.0, abs=0.2)
    assert r.snr_db == pytest.approx(true_snr, abs=0.6) and r.snr_db < 100
    assert r.thdn_db == pytest.approx(-true_snr, abs=0.6)                 # nothing of the harmonic is in the band
    assert r.thd_db > r.thdn_db                                           # so here THD reads above THD+N, by 24 dB
    # with the harmonic inside the band nothing changes from before: the SNR leaves it out, THD+N counts it
    f1 = round(1000 * n / fs) * fs / n
    y = np.sqrt(2) * np.sin(2 * np.pi * f1 * t) + np.sqrt(2) * 1e-3 * np.sin(2 * np.pi * 3 * f1 * t) + sigma * rng.standard_normal(n)
    q = M.analyse_tone(y, fs, f1, lo=20.0, hi=20000.0)
    assert q.snr_db == pytest.approx(true_snr, abs=0.6) and q.thdn_db == pytest.approx(-60.0, abs=0.3)


@pytest.mark.parametrize("delay_ms", [0.02, 0.1, 1.0, 12.0])
def test_a_device_s_own_delay_doesn_t_lower_the_smoothed_response(delay_ms):
    # a flat device that adds delay: the gain is 0 dB everywhere. With only the analyzer's delay taken out before the
    # bands were averaged, 1 ms read 5.4 dB low at 20 kHz in 1/24-octave bands.
    from qa403 import signals
    fs, n = 48000, 131072
    full, stim = signals.log_sweep(10.0, 23000.0, 0.0, fs, n)
    d = int(round(delay_ms * 1e-3 * fs))
    analyzer = 46
    y = np.roll(stim, analyzer + d)
    for per in (24, 3):
        r = M.frequency_response(stim, y, fs, 20.0, 20000.0, per, delay_frames=float(analyzer))
        assert np.max(np.abs(r.gain_db)) < 0.02, (per, float(np.min(r.gain_db)))
        # the phase still shows the device's delay, since only the analyzer's was asked to be removed
        k = int(np.argmin(np.abs(r.f - 1000.0)))
        want = (-360.0 * r.f[k] * d / fs + 180.0) % 360.0 - 180.0
        assert abs((r.phase_deg[k] - want + 180.0) % 360.0 - 180.0) < 1.5
    rng = np.random.default_rng(5)
    x = rng.standard_normal(fs * 6)
    yn = np.roll(x, analyzer + d)
    rn = M.noise_response(x, yn, fs, 8192, 20.0, 20000.0, 24, delay_frames=float(analyzer))
    assert np.max(np.abs(rn.gain_db[(rn.f > 100)])) < 0.5, float(np.min(rn.gain_db))


def test_synchronous_averaging_aligns_blocks_that_start_a_hop_apart():
    # live mode: blocks an eighth of a block apart (90 degrees a block at the tone); unaligned they cancel the tone
    n, hop = 16384, 2048
    f = centred(1000, n)
    x = sine(f, -20.0, n + 7 * hop) + np.random.default_rng(5).normal(0, 10 ** (-90 / 20), n + 7 * hop)
    starts = [j * hop for j in range(8)]
    blocks = [x[s:s + n] for s in starts]
    aligned = M.analyse_tone_spectrum(M.average_spectra(blocks, FS, mode="sync", starts=starts), f)
    plain = M.analyse_tone_spectrum(M.average_spectra(blocks, FS, mode="sync"), f)
    assert aligned.level_dbv == pytest.approx(-20.0, abs=0.05) and plain.level_dbv < -40.0
    assert M.aligned_mean(blocks, starts).shape == (n,)


def test_leaky_windows_and_off_bin_tones_read_thdn_true():
    n = 32768
    rng = np.random.default_rng(1)
    f = centred(1000, n)
    x = sine(f, 0.0, n) + sine(3 * f, -110.0, n) + 2e-6 * rng.standard_normal(n)
    for w in ("kaiser5", "kaiser7", "bartlett", "kaiser14"):
        r = M.analyse_tone(x, FS, f, window_name=w)
        # was -49, -59, -37 for the first three; Bartlett's leakage stays 37 dB over the noise past a quarter octave,
        # and its beat with the noise scatters the reading about 1.5 dB: more than the scatter it may leave (leak_scatter),
        # so it reads nothing and says why (the app reads THD+N through Hann for it)
        if w == "bartlett":
            assert np.isnan(r.thdn_db) and r.leakage_over, r.thdn_db
        else:
            assert r.thdn_db == pytest.approx(-108.8, abs=0.6), w
        assert r.leakage_dbc is not None
    y = sine(1000.0, 0.0, n) + sine(3000.0, -110.0, n) + 2e-6 * rng.standard_normal(n)     # between bins
    assert M.analyse_tone(y, FS, 1000.0, window_name="hann").thdn_db == pytest.approx(-108.8, abs=0.6)
    assert M.analyse_tone(y, FS, 1000.0, window_name="kaiser14").thdn_db == pytest.approx(-108.8, abs=0.6)
    assert M.analyse_tone(x, FS, f, window_name="hann").leakage_dbc is None                 # a cosine sum on a bin leaks nothing


def test_the_harmonic_gate_passes_about_one_noise_slot_in_a_hundred():
    # a clean tone in noise: with the fixed 3 dB gate 13 % of the harmonic slots passed on one spectrum
    n = 32768
    f = centred(1000, n)
    rng = np.random.default_rng(9)
    passed = {1: 0, 4: 0}
    slots = {1: 0, 4: 0}
    for k in (1, 4):
        for trial in range(40):
            blocks = [sine(f, -10.0, n) + 2e-5 * rng.standard_normal(n) for _ in range(k)]
            sp = M.average_spectra(blocks, FS, "hann") if k > 1 else M.spectrum(blocks[0], FS, "hann")
            r = M.analyse_tone_spectrum(sp, f, max_harmonic=20)
            passed[k] += sum(1 for _, v in r.harmonics_dbc if np.isfinite(v))
            slots[k] += len(r.harmonics_dbc)
            assert r.thd_floor_db is not None and r.thd_floor_db < -100
    assert passed[1] / slots[1] < 0.03 and passed[4] / slots[4] < 0.02
    # a real harmonic 6 dB over its floor is still found on one spectrum; the gate's values
    x = sine(f, -10.0, n) + sine(3 * f, -100.0, n) + 2e-5 * rng.standard_normal(n)
    r = M.analyse_tone(x, FS, f)
    assert dict(r.harmonics_dbc)[3] == pytest.approx(-90.0, abs=1.5) and 3.5 < M.harmonic_gate(1, 2) < 3.9 and M.harmonic_gate(16, 2) < 1.5


def test_stimuli_are_held_to_the_ceiling_on_their_true_peak():
    from qa403 import signals
    fs, n = 48000, 32768
    want = np.sqrt(2) * 10 ** (-10 / 20)
    for kind in ("White", "Pink"):
        full, blk = signals.noise(kind, -10.0, fs, n, 20.0, 20000.0, seed=1)
        assert signals.true_peak_of(full, periodic=False) <= want * 1.001 and np.max(np.abs(full)) > 0.8 * want
    for kind in ("Square", "Burst", "Two tones"):
        try:
            x, hz = signals.loop_wave(kind, fs, 4096, 1000.0)
        except (ValueError, TypeError):
            continue
        assert signals.true_peak_of(x) == pytest.approx(1.0, abs=1e-3)              # the loop's own peak, between samples
    x = np.sin(2 * np.pi * np.arange(64) * 16 / 64 + 0.4)                                # a tone near a quarter of the rate: samples miss the crest
    assert signals.true_peak_of(x) == pytest.approx(1.0, abs=2e-3) and np.max(np.abs(x)) < 0.999


def test_the_sweeps_harmonic_gate_leaves_a_wire_flat_in_phase_at_the_bottom():
    """The response's mean is taken out, so H is 0 at DC: a constant offset under the whole impulse response, which
    the harmonic gate cut to its own length. A perfect wire swept from 10 Hz in 131072 frames read -9.9 us of group
    delay at 20 Hz and +169 us at 12 Hz, and 0.007 dB of ripple. The gate still takes out the harmonics' echoes."""
    from qa403 import signals
    n, d = 131072, 46.3036
    _, block = signals.log_sweep(10.0, 23000.0, -10.0, FS, n, fade_s=0.005)
    F = np.fft.rfftfreq(n, 1 / FS)
    y = np.fft.irfft(np.fft.rfft(block) * np.exp(-2j * np.pi * F * d / FS), n)
    fr = M.frequency_response(block, y, FS, 10.5, 23000 / 1.05, 24, delay_frames=d, sweep=(10.0, 23000.0, n - 4096))
    assert fr.gated
    low = fr.f < 60
    ph = np.unwrap(np.radians(fr.phase_deg[low]))
    gd = -np.diff(ph) / (2 * np.pi * np.diff(fr.f[low])) * 1e6
    assert np.max(np.abs(gd)) < 0.5 and np.max(np.abs(fr.gain_db[fr.f < 20000])) < 0.001
    # 1 % H2 and H3: the echoes are still gated out of the bottom octaves
    x = y / np.max(np.abs(y))
    yd = (x + 0.01 * x ** 2 + 0.01 * x ** 3) * np.max(np.abs(y))
    fd = M.frequency_response(block, yd, FS, 10.5, 23000 / 1.05, 24, delay_frames=d, sweep=(10.0, 23000.0, n - 4096))
    band = (fd.f > 20) & (fd.f < 200)
    assert np.ptp(fd.gain_db[band]) < 0.03


def test_the_harmonic_gate_shares_one_measurement_in_1000_over_every_harmonic_position_and_channel():
    # reports2-26: each harmonic was gated at 1 % on its own, so over H2 to H20 and two channels a clean tone printed a
    # THD from a lone harmonic in 1 run of 5. The gate is now the FAMILY_FALSE quantile shared over them all.
    n = 8192
    f = centred(1000, n)
    rng = np.random.default_rng(7)
    sp = M.spectrum(sine(f, -6.0, n) + 1e-6 * rng.standard_normal(n), FS)
    r = M.analyse_tone_spectrum(sp, f, max_harmonic=10, family=2, tried=19)
    assert M.FAMILY_FALSE == 0.001 and r.harmonics_tried == 9
    lobe = M._LOBE["hann"]
    nu = M.lobe_dof("hann", 2 * lobe + 1, 1)
    s = M.noise_rel_sd("hann", 32, 1)
    lognormal = M.ratio_gate(round(M.FAMILY_FALSE / (1 * 19 * 2), 12), round(nu, 6), round(s, 6))
    one_sided = sum(M.bin_correlation("hann", d) ** 2 for d in range(9))           # one spectrum: the median's own model
    want = max(lognormal, M.median_gate(round(M.FAMILY_FALSE / (1 * 19 * 2), 12), round(nu, 6), round(32 / one_sided, 4)))
    assert M.harmonic_gate(1, lobe, 1 * 19 * 2, false=M.FAMILY_FALSE) == pytest.approx(want)
    assert M.ratio_tail(lognormal, nu, s) == pytest.approx(M.FAMILY_FALSE / 38, rel=1e-3)


def test_the_one_spectrum_harmonic_gate_holds_its_rate_on_a_median_of_few_bins():
    """integ-b5-2: on one spectrum the floor is the median of exponential bins, whose low tail ratio_gate's lognormal
    under-rates: a lobe tested at 0.1 % against the median of 16 bins beside it passed noise 1.24 times as often as
    asked (1.1 to 1.6 times with 32 or 48 bins at 0.1 % and below). The one-spectrum gate now models the median."""
    n, lobe, span = 32768, M._LOBE["hann"], 8
    rate = 1e-3
    gate = M.harmonic_gate(1, lobe, 1, rate, "hann", 2 * span)
    rng = np.random.default_rng(43)
    ks = np.arange(100, n // 2 - 100, 30)
    off = np.concatenate([np.arange(-lobe - 1 - span, -lobe - 1), np.arange(lobe + 2, lobe + 2 + span)])
    tested = passed = 0
    for _ in range(600):
        p = M.spectrum(rng.standard_normal(n), FS, "hann").pwr
        raw = sum(p[ks + d] for d in range(-lobe, lobe + 1))
        noise = (2 * lobe + 1) * np.median(p[ks[:, None] + off[None, :]], axis=1) / M._median_factor(1)
        passed += int(np.sum(raw > gate * noise))
        tested += len(ks)
    assert tested >= 300000 and passed <= rate * tested, (passed, rate * tested)


def test_noise_alone_shows_a_harmonic_in_hardly_any_clean_measurement():
    # a clean tone, one Hann spectrum of 8192 per channel, both channels: at 1 % a harmonic, 1 measurement in 5 showed
    # one; seeded, so the count is fixed
    n = 8192
    f = centred(1000, n)
    rng = np.random.default_rng(2026)
    shown = 0
    for _ in range(400):
        seen = False
        for _ch in range(2):
            sp = M.spectrum(sine(f, -6.0, n, rng.uniform(0, 6)) + 1e-6 * rng.standard_normal(n), FS)
            rh = M.analyse_tone_spectrum(sp, f, 20, FS / 2 * 0.999, "none", 20, family=2)
            r = M.analyse_tone_spectrum(sp, f, max_harmonic=10, family=2, tried=rh.harmonics_tried)
            seen |= np.isfinite(r.thd_db) or any(np.isfinite(v) for _, v in rh.harmonics_dbc)
        shown += seen
    assert shown <= 2


def test_a_real_harmonic_near_the_floor_still_reads_through_the_stricter_gate():
    # H3 at -90 dBc on a -6 dBV tone, FFT 32768: the gate costs sensitivity only near the floor
    n = 32768
    f = centred(1000, n)
    rng = np.random.default_rng(3)
    x = sine(f, -6.0, n) + sine(3 * f, -96.0, n, 1.1) + 1e-6 * rng.standard_normal(n)
    r = M.analyse_tone_spectrum(M.spectrum(x, FS), f, max_harmonic=10, family=2, tried=19)
    h = dict(r.harmonics_dbc)
    assert h[3] == pytest.approx(-90.0, abs=0.5) and r.thd_db == pytest.approx(-90.0, abs=0.5)


def test_thd_read_as_under_a_bound_is_under_it_when_harmonics_hide_between_their_floor_and_the_gate():
    # sweeps2-16: '< X' printed the harmonics' floors summed, while a harmonic counts only over gate x its floor, so a
    # 5 kHz tone with H2 and H3 at 2.2 and 2.0 times the noise in their lobes read '< X' with the truth over X every time
    # (by 2.7 dB at the median). The bound (thd_bound_db) is now what the harmonics could hold and still read as they did.
    import math
    n, f0, sigma = 32768, FS * 3413 / 32768, 1e-6
    lobe_noise = 5 * sigma ** 2 / (n / 2) * 1.5
    a = math.sqrt(2) * 10 ** (-10 / 20)
    h2, h3 = math.sqrt(2 * 2.2 * lobe_noise), math.sqrt(2 * 2.0 * lobe_noise)
    truth = 10 * math.log10((h2 ** 2 + h3 ** 2) / a ** 2)
    t = np.arange(n) / FS
    under = broken = 0
    for seed in range(150):
        rng = np.random.default_rng(seed)
        x = (a * np.sin(2 * np.pi * f0 * t) + h2 * np.sin(2 * np.pi * 2 * f0 * t + 1.0)
             + h3 * np.sin(2 * np.pi * 3 * f0 * t + 2.0) + rng.normal(0, sigma, n))
        r = M.analyse_tone(x, FS, f0, max_harmonic=10)
        if not math.isfinite(r.thd_db):
            under += 1
            broken += truth > r.thd_bound_db
    assert under > 30 and broken == 0


def test_the_tone_gate_holds_its_rate_where_the_floor_models_tail_runs_light():
    """tones2-13: ratio_gate's lognormal floor under-rates a median's low tail, so a lobe tested at 1e-4 on one Hann
    spectrum passed noise 1.7 times as often as asked, and the harmonics table (H2 to H20, both channels) showed a
    noise-made row in about 0.19 % of measurements against ruling 4's 0.1 %. The tone's gate asks TAIL_ALLOWANCE less.
    Pooled over 500 000 lobes of noise, read as analyse_tone_spectrum reads a harmonic (its lobe over 16 bins' median
    each side), at the gate a 9-harmonic, 2-channel measurement uses: no more pass than the rate it stands for."""
    n, lobe = 32768, M._LOBE["hann"]
    positions = 9 * 2
    gate = M.harmonic_gate(1, lobe, positions, false=M.FAMILY_FALSE / M.TAIL_ALLOWANCE)
    rng = np.random.default_rng(41)
    ks = np.arange(100, n // 2 - 100, 40)
    span = 16
    off = np.concatenate([np.arange(-lobe - 1 - span, -lobe - 1), np.arange(lobe + 2, lobe + 2 + span)])
    tested = passed = 0
    for _ in range(1250):
        p = M.spectrum(rng.standard_normal(n), FS, "hann").pwr
        raw = sum(p[ks + d] for d in range(-lobe, lobe + 1))
        noise = (2 * lobe + 1) * np.median(p[ks[:, None] + off[None, :]], axis=1) / M._median_factor(1)
        passed += int(np.sum(raw > gate * noise))
        tested += len(ks)
    want = M.FAMILY_FALSE / positions
    assert tested >= 500000 and passed <= want * tested, (passed, want * tested)


def test_clean_tones_show_a_noise_made_thd_or_table_row_in_hardly_any_measurement():
    """tones2-13: a clean bin-centred 1 kHz tone at 0 dBV over -116.7 dBV of noise, FFT 32768, read as analyse_thd reads
    it (both channels, the table's count shared): at 1 % a harmonic THD read a figure in 7.8 % of spectra and the table
    a row in 17.8 %."""
    import math
    n = 32768
    f = centred(1000, n)
    sig = 10 ** (-116.7 / 20) * math.sqrt((FS / 2) / 19980.0)
    thd = table = 0
    for seed in range(400):
        x = (sine(f, 0.0, n) + np.random.default_rng(1000 + seed).normal(0, sig, n)).astype(np.float32).astype(float)
        sp = M.spectrum(x, FS, "hann")
        rh = M.analyse_tone_spectrum(sp, f, 20.0, FS / 2 * 0.999, "none", 20, family=2)
        r = M.analyse_tone_spectrum(sp, f, 20.0, 20000.0, "none", 10, family=2, tried=rh.harmonics_tried)
        thd += np.isfinite(r.thd_db) and r.thd_db > -400
        table += any(np.isfinite(v) for _, v in rh.harmonics_dbc)
    assert thd <= 2 and table <= 2, (thd, table)


def test_a_harmonic_at_minus_100_dbc_still_counts_through_the_family_gate():
    """tones2-13: the tighter gate costs sensitivity only near the floor: H2 at -100 dBc on a 0 dBV tone over -116.7 dBV
    of noise at FFT 131072 is still counted."""
    import math
    n = 131072
    f = centred(1000, n)
    sig = 10 ** (-116.7 / 20) * math.sqrt((FS / 2) / 19980.0)
    for seed in range(5):
        x = sine(f, 0.0, n) + sine(2 * f, -100.0, n, 1.1) + np.random.default_rng(seed).normal(0, sig, n)
        sp = M.spectrum(x, FS, "hann")
        rh = M.analyse_tone_spectrum(sp, f, 20.0, FS / 2 * 0.999, "none", 20, family=2)
        r = M.analyse_tone_spectrum(sp, f, 20.0, 20000.0, "none", 10, family=2, tried=rh.harmonics_tried)
        assert dict(r.harmonics_dbc)[2] == pytest.approx(-100.0, abs=1.0), seed


def test_thds_bound_holds_for_a_lone_h2_hiding_under_the_gate():
    """tones2-2: 10 kHz at 48 kHz (only H2 counted), H2 3.5 dB over the noise in its lobe, FFT 131072: THD read '<' the
    floors summed in 131 of 200 records, the truth above it in all of them. The bound shown is thd_bound_db."""
    import math
    n = 131072
    f = centred(10000, n)
    sig = 10 ** (-116.7 / 20) * math.sqrt((FS / 2) / 19980.0)
    lobe_noise = 5 * sig ** 2 / (n / 2) * 1.5                     # Hann: the noise in H2's 5-bin lobe, V^2
    p2 = (10 ** 0.35 - 1) * lobe_noise                           # the lobe 3.5 dB over its noise
    truth = 10 * math.log10(p2 / 10 ** (0 / 10))
    t = np.arange(n) / FS
    under = broken = 0
    for seed in range(200):
        x = sine(f, 0.0, n) + math.sqrt(2 * p2) * np.sin(2 * np.pi * 2 * f * t + 0.7) + np.random.default_rng(500 + seed).normal(0, sig, n)
        r = M.analyse_tone_spectrum(M.spectrum(x, FS, "hann"), f, family=2)
        if not (np.isfinite(r.thd_db) and r.thd_db > -400):
            under += 1
            broken += truth > r.thd_bound_db
    assert under >= 50 and broken <= 2, (under, broken)
