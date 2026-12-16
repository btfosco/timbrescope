"""Cross-correlation averaging (app.xcorr), held to seeded simulations: the real-part band sum is unbiased for what the
two inputs share and its stated standard deviation is the spread it has, with and without a shared part and with
overlapping blocks; a bound holds as often as K promises and a measurement covers the truth; the magnitude trace's
residual is the exact c_N; the check by paired products agrees with one signal however the tone sits, and contradicts
a tone on one input, two levels, or an input open where the device stands over the inputs' noise."""
import math

import numpy as np
import pytest

from app import xcorr as X
from qa403 import measure as M

FS, N = 48000, 1024


def trial(rng, nb, shared, own, hop=N):
    """nb blocks of each input from one record (hop < N: overlapping), white noise: shared RMS `shared`, each input's
    own RMS `own`."""
    length = hop * (nb - 1) + N
    s = rng.normal(0, shared, length) if shared else np.zeros(length)
    a = s + rng.normal(0, own, length)
    b = s + rng.normal(0, own, length)
    return [a[i * hop:i * hop + N] for i in range(nb)], [b[i * hop:i * hop + N] for i in range(nb)]


def band(x):
    return (x.f >= 100) & (x.f <= 20000)


def truth_power(shared):
    """The shared noise's power in the band, as measure.spectrum scales a bin (V^2 a bin summed)."""
    nb = int(np.count_nonzero((np.fft.rfftfreq(N, 1 / FS) >= 100) & (np.fft.rfftfreq(N, 1 / FS) <= 20000)))
    return shared ** 2 * 2.0 / N * nb


def test_the_residual_factor_is_the_exact_mean_of_the_magnitude():
    assert X.residual_factor(1) == pytest.approx(math.pi / 4, rel=1e-12)
    assert X.residual_factor(1e6) == pytest.approx(math.sqrt(math.pi) / 2, rel=1e-5)
    assert X.suppression_db(640) - X.suppression_db(64) == pytest.approx(5.0, abs=0.01)
    assert X.kappa("hann", 4096) == pytest.approx(35 / 18, rel=1e-3)          # Hann: 35/18


@pytest.mark.parametrize("nb,shared,hop", [(4, 0.0, N), (16, 0.0, N), (64, 0.0, N), (16, 1e-3, N), (16, 0.0, N // 2), (16, 1e-3, N // 2)])
def test_the_real_part_sum_is_unbiased_and_its_sd_is_its_spread(nb, shared, hop):
    rng = np.random.default_rng(1000 + nb + int(shared * 1e4) + hop)
    w = M.window("hann", N)
    eff = M.effective_averages_of(w, hop, nb)
    ps, sds = [], []
    for _ in range(400):
        a, b = trial(rng, nb, shared, 1e-3, hop)
        x = X.Cross(a, b, FS, "hann", eff)
        r = x.band(band(x))
        ps.append(r["p"])
        sds.append(r["sd"])
    ps, sds = np.array(ps), np.array(sds)
    true = truth_power(shared)
    # unbiased: the mean of 400 trials within four of its standard errors of the truth
    assert abs(ps.mean() - true) < 4 * ps.std() / math.sqrt(len(ps))
    # the stated sd is the spread over the trials, within 15 % (400 trials know a spread to about 4 %)
    assert np.mean(sds) == pytest.approx(ps.std(), rel=0.15)


def test_a_bound_holds_and_a_measurement_covers_the_truth_as_often_as_k_promises():
    rng = np.random.default_rng(7)
    held, covered, measured = 0, 0, 0
    trials = 400
    for i in range(trials):
        shared = 1e-4 if i % 2 else 3e-3           # under the inputs' own noise (1e-3), and well over it
        a, b = trial(rng, 16, shared, 1e-3)
        x = X.Cross(a, b, FS, "hann", 16)
        r = x.band(band(x))
        fg = X.figure(r["p"], r["sd"])
        true_db = 10 * math.log10(truth_power(shared))
        if fg["bound"]:
            held += fg["value"] >= true_db
        else:
            measured += 1
            covered += abs(r["p"] - truth_power(shared)) <= X.K_SIGMA * r["sd"]
    assert measured >= trials // 2 - 5               # the device over the inputs' noise: measured
    assert held >= 0.99 * (trials - measured)        # K = 3 promises one in 740 short; 1 % allowed
    assert covered >= 0.99 * measured


def tone_blocks(rng, f, nb=16, level=0.5, own=1e-4, r_level=None, r_phase=0.0, hop=4096, n=4096):
    t = np.arange(hop * (nb - 1) + n) / FS
    s = level * math.sqrt(2) * np.sin(2 * np.pi * f * t)
    rl = level if r_level is None else r_level
    sr = rl * math.sqrt(2) * np.sin(2 * np.pi * f * t + math.radians(r_phase))
    a = s + rng.normal(0, own, len(t))
    b = sr + rng.normal(0, own, len(t))
    return np.array([a[i * hop:i * hop + n] for i in range(nb)]), np.array([b[i * hop:i * hop + n] for i in range(nb)])


@pytest.mark.parametrize("f,hop", [(64 * FS / 4096, 4096), (1003.7, 4096), (1000.0, 512)], ids=["on a bin", "off a bin", "live hop"])
def test_the_tone_check_agrees_with_one_signal_however_the_tone_sits(f, hop):
    a, b = tone_blocks(np.random.default_rng(3), f, hop=hop)
    assert X.check_tone(a, b, FS, f, True, True)["outcome"] == "agrees"


def test_the_tone_check_contradicts_a_tone_on_one_input_two_levels_or_two_phases():
    a, b = tone_blocks(np.random.default_rng(4), 1000.0, r_level=0.4)
    assert X.check_tone(a, b, FS, 1000.0, True, True)["reason"] == "levels differ"
    a, b = tone_blocks(np.random.default_rng(4), 1000.0, r_phase=20.0)
    assert X.check_tone(a, b, FS, 1000.0, True, True)["reason"] == "phases differ"
    assert X.check_tone(a, b, FS, 1000.0, True, False)["outcome"] == "contradicts"


def test_the_band_check_three_outcomes():
    rng = np.random.default_rng(5)
    a, b = trial(rng, 16, 1e-3, 1e-3)                # shared noise standing clear
    assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["outcome"] == "agrees"
    a, b = trial(rng, 16, 1e-6, 1e-3)                # a device far under the inputs' own noise
    assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["outcome"] == "nothing to go by"
    a, _ = trial(rng, 16, 1e-2, 1e-3)                # IN R open while the device stands over the inputs' noise
    _, b = trial(rng, 16, 0.0, 1e-3)
    assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["reason"] == "levels differ"


def test_the_trace_sits_on_its_residual_where_nothing_is_shared():
    a, b = trial(np.random.default_rng(6), 64, 0.0, 1e-3)
    x = X.Cross(a, b, FS, "hann")
    m = band(x)
    mag = 10 ** (x.magnitude_db()[m] / 10)
    res = 10 ** (x.residual_db(1)[m] / 10)
    assert 10 * math.log10(mag.mean() / res.mean()) == pytest.approx(0.0, abs=0.3)
