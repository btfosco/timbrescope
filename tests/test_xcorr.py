"""Cross-correlation averaging (app.xcorr): the derivation held to seeded simulations. Uncorrelated noise on each input
falls to c_N / sqrt(N) of its power average, 5 dB a tenfold of averages; noise common to both does not fall; a tone and
its harmonics read as the power average reads them; the same-signal check passes one signal split to both inputs and
fails two signals, or one input left open."""
import math

import numpy as np
import pytest

from app import xcorr as X
from qa403 import measure as M

FS, NFFT = 48000, 4096


def blocks(rng, n, common=0.0, own=(1e-3, 1e-3), tone=None, tone_r=None, harm=None):
    """n blocks of each input: a common white noise of RMS `common`, each input's own of RMS own[0], own[1], a tone
    (volts RMS, Hz) common to both (tone_r: IN R's tone instead, (volts, Hz, degrees))."""
    t = np.arange(NFFT) / FS
    a, b = [], []
    for _ in range(n):
        s = rng.normal(0.0, common, NFFT) if common else np.zeros(NFFT)
        if tone:
            s = s + tone[0] * math.sqrt(2) * np.sin(2 * np.pi * tone[1] * t)
            if harm:
                s = s + harm * tone[0] * math.sqrt(2) * np.sin(2 * np.pi * 2 * tone[1] * t)
        x = s + rng.normal(0.0, own[0], NFFT)
        y = s + rng.normal(0.0, own[1], NFFT)
        if tone_r is not None:
            y = y - (tone[0] * math.sqrt(2) * np.sin(2 * np.pi * tone[1] * t) if tone else 0.0) \
                + tone_r[0] * math.sqrt(2) * np.sin(2 * np.pi * tone_r[1] * t + math.radians(tone_r[2]))
        a.append(x)
        b.append(y)
    return a, b


def band_mask(sp, lo=20.0, hi=20000.0):
    return (sp.f >= lo) & (sp.f <= hi)


def test_the_residual_factor_is_the_exact_mean_of_the_magnitude():
    assert X.residual_factor(1) == pytest.approx(math.pi / 4, rel=1e-12)
    assert X.residual_factor(1e6) == pytest.approx(math.sqrt(math.pi) / 2, rel=1e-5)
    # 5 dB a tenfold of averages once c_N has settled; 10 log10(sqrt(N) / c_N) in all
    assert X.suppression_db(640) - X.suppression_db(64) == pytest.approx(5.0, abs=0.01)
    assert X.suppression_db(64) == pytest.approx(10 * math.log10(8 / X.residual_factor(64)), abs=1e-9)
    assert X.suppression_db(64) == pytest.approx(9.56, abs=0.01)
    assert X.suppression_db(4) == pytest.approx(3.67, abs=0.01)


@pytest.mark.parametrize("n", [4, 16, 64])
def test_uncorrelated_noise_falls_as_derived(n):
    # tolerance: the band holds about 2700 independent bins, its sum scatters by 0.6 / sqrt(2700), 1.2 %: 0.15 dB is
    # more than six standard deviations, for every seed
    rng = np.random.default_rng(100 + n)
    a, b = blocks(rng, n)
    xs = X.cross_spectrum(a, b, FS, "hann")
    m = band_mask(xs.sp)
    power = float(xs.paa[m].sum())
    read = float(xs.sp.pwr[m].sum())
    assert 10 * math.log10(read / power) == pytest.approx(-X.suppression_db(n), abs=0.15)
    bd = X.cross_spectrum(a, b, FS, "hann").band(m)
    # the floor stated is what the band reads (noise alone: the reading is all residual), within its stated reach
    assert bd["read"] == pytest.approx(bd["floor"], rel=0.04)
    assert bd["read"] <= bd["limit"]
    assert X.standing_of(bd["read"], bd["floor"], bd["limit"]) == "under"


def test_the_residual_falls_five_db_for_every_tenfold():
    reads = {}
    for n in (4, 40):
        a, b = blocks(np.random.default_rng(5), n)
        xs = X.cross_spectrum(a, b, FS, "hann")
        m = band_mask(xs.sp)
        reads[n] = 10 * math.log10(float(xs.sp.pwr[m].sum()) / float(xs.paa[m].sum()))
    assert reads[4] - reads[40] == pytest.approx(X.suppression_db(40) - X.suppression_db(4), abs=0.2)
    assert X.suppression_db(40) - X.suppression_db(4) == pytest.approx(5.0 + 10 * math.log10(X.residual_factor(4) / X.residual_factor(40)), abs=1e-9)


@pytest.mark.parametrize("n", [4, 16, 64])
def test_noise_common_to_both_does_not_fall(n):
    rng = np.random.default_rng(200 + n)
    a, b = blocks(rng, n, common=1e-3, own=(1e-4, 1e-4))     # the common part 20 dB over each input's own
    xs = X.cross_spectrum(a, b, FS, "hann")
    m = band_mask(xs.sp)
    common = float(np.mean([M.band_power(M.spectrum(x, FS, "hann"), 20, 20000) for x in a]))
    assert 10 * math.log10(float(xs.sp.pwr[m].sum()) / common) == pytest.approx(0.0, abs=0.15)
    bd = xs.band(m)
    assert X.standing_of(bd["read"], bd["floor"], bd["limit"]) == "clear"


@pytest.mark.parametrize("n", [4, 16, 64])
def test_a_tone_and_its_harmonic_read_as_the_power_average(n):
    rng = np.random.default_rng(300 + n)
    f0 = 64 * FS / NFFT                                       # on a bin, as the analyzer's own tone is
    a, b = blocks(rng, n, tone=(0.5, f0), harm=1e-4, own=(1e-4, 1e-4))
    xs = X.cross_spectrum(a, b, FS, "hann")
    pa = M.average_spectra(a, FS, "hann", "power")
    k1, k2 = 64, 128
    assert 20 * math.log10(xs.sp.amp[k1] / pa.amp[k1]) == pytest.approx(0.0, abs=0.01)
    assert 20 * math.log10(xs.sp.amp[k2] / pa.amp[k2]) == pytest.approx(0.0, abs=0.3)
    r = M.analyse_tone_spectrum(xs.sp, f0, 20.0, 20000.0, "none", 5, None)
    rp = M.analyse_tone_spectrum(pa, f0, 20.0, 20000.0, "none", 5, None)
    assert r.fundamental_dbv == pytest.approx(rp.fundamental_dbv, abs=0.01)
    assert dict(r.harmonics_dbc)[2] == pytest.approx(dict(rp.harmonics_dbc)[2], abs=0.3)
    # the noise in the residual falls; the harmonic does not: THD+N comes down towards THD
    assert r.thdn_db < rp.thdn_db - 1.5


def test_one_signal_split_to_both_inputs_passes():
    f0 = 64 * FS / NFFT
    a, b = blocks(np.random.default_rng(1), 16, tone=(0.5, f0), own=(1e-4, 1e-4))
    xs = X.cross_spectrum(a, b, FS, "hann")
    v = X.same_signal(a, b, FS, f0, True, xs, 20, 20000)
    assert v["outcome"] == "passed" and v["how"] == "tone" and abs(v["levelDb"]) < 0.01 and abs(v["phaseDeg"]) < 0.1
    # no tone: noise common to both, standing over the inputs' own
    a, b = blocks(np.random.default_rng(2), 16, common=1e-4, own=(1e-4, 1e-4))
    xs = X.cross_spectrum(a, b, FS, "hann")
    assert X.same_signal(a, b, FS, None, False, xs, 20, 20000)["outcome"] == "passed"


def test_two_different_signals_and_an_open_input_fail():
    f0 = 64 * FS / NFFT
    # the device's two channels, one on each input: another level, or another phase
    a, b = blocks(np.random.default_rng(3), 16, tone=(0.5, f0), tone_r=(0.4, f0, 0.0), own=(1e-4, 1e-4))
    xs = X.cross_spectrum(a, b, FS, "hann")
    assert X.same_signal(a, b, FS, f0, True, xs, 20, 20000)["outcome"] == "failed"
    a, b = blocks(np.random.default_rng(3), 16, tone=(0.5, f0), tone_r=(0.5, f0, 30.0), own=(1e-4, 1e-4))
    xs = X.cross_spectrum(a, b, FS, "hann")
    assert X.same_signal(a, b, FS, f0, True, xs, 20, 20000)["reason"] == "phases differ"
    # IN R open: nothing of the tone on it
    a, b = blocks(np.random.default_rng(4), 16, tone=(0.5, f0), tone_r=(0.0, f0, 0.0), own=(1e-4, 1e-4))
    xs = X.cross_spectrum(a, b, FS, "hann")
    assert X.same_signal(a, b, FS, f0, True, xs, 20, 20000)["outcome"] == "failed"
    # no tone: IN R open while IN L carries noise well over the inputs' own
    rng = np.random.default_rng(6)
    a = [rng.normal(0, 1e-3, NFFT) for _ in range(16)]
    b = [rng.normal(0, 1e-5, NFFT) for _ in range(16)]
    xs = X.cross_spectrum(a, b, FS, "hann")
    assert X.same_signal(a, b, FS, None, False, xs, 20, 20000)["reason"] == "levels differ"
    # no tone: two channels' own noise, alike in level, well over the analyzer's own floor known: little in common
    a, b = blocks(np.random.default_rng(7), 16, own=(1e-3, 1e-3))
    xs = X.cross_spectrum(a, b, FS, "hann")
    own = float(xs.paa[band_mask(xs.sp)].sum()) / 100.0
    v = X.same_signal(a, b, FS, None, False, xs, 20, 20000, own=own)
    assert v["outcome"] == "failed" and v["reason"] == "little in common"
    # ... and with no own floor known, nothing common is seen: unconfirmed, never passed
    assert X.same_signal(a, b, FS, None, False, xs, 20, 20000)["outcome"] == "unconfirmed"
