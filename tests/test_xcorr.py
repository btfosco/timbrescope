"""Cross-correlation averaging (app.xcorr), held to seeded simulations: the real-part band sum is unbiased for what the
two inputs share and its stated standard deviation is the spread it has, with and without a shared part and with
overlapping blocks; a bound holds as often as K promises and a measurement covers the truth; the magnitude trace's
residual is the exact c_N; the check agrees with one signal split to both inputs, has nothing to go by under the inputs'
noise, and contradicts an input open where the device stands over the inputs' noise or one input reversed."""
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


def test_a_bound_holds_and_a_measurement_covers_the_truth_as_often_as_promised():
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
    assert measured >= trials // 2 - 5               # the device over the inputs' noise: measured (at 5 sigma)
    assert held >= 0.99 * (trials - measured)
    assert covered >= 0.99 * measured


@pytest.mark.parametrize("nb,lo,hi,shared", [(4, 1000, 1000 + 25 * FS / N, 1.5e-3), (25, 1000, 1000 + 4 * FS / N, 3e-3)],
                         ids=["25 bins x 4", "4 bins x 25"])
def test_bounds_hold_at_the_edge_of_the_dof_floor(nb, lo, hi, shared):
    """At bins x averages = MIN_DOF (100), the smallest sum a figure is made from, and at the shared level where the
    figure goes short most often (a sweep of levels, scratch: 0.73 % and 0.60 %; at one bin x two averages, 10.9 %):
    over 2000 seeded trials, a bound under the truth or a measurement more than K sigma off it no more often than 1 %."""
    rng = np.random.default_rng(int(lo) + nb)
    short, n = 0, 2000
    for _ in range(n):
        a, b = trial(rng, nb, shared, 1e-3)
        x = X.Cross(a, b, FS, "hann", nb)
        m = (x.f >= lo) & (x.f < hi)
        r = x.band(m)
        assert int(np.count_nonzero(m)) * nb == pytest.approx(X.MIN_DOF, rel=0.05)
        fg = X.figure(r["p"], r["sd"])
        truth = shared ** 2 * 2.0 / N * int(np.count_nonzero(m))
        if fg["bound"]:
            short += 10 ** (fg["value"] / 10) < truth
        else:
            short += abs(r["p"] - truth) > X.K_SIGMA * r["sd"]
    assert short <= 0.01 * n, short


def test_the_band_check_three_outcomes():
    rng = np.random.default_rng(5)
    a, b = trial(rng, 16, 1e-3, 1e-3)                # shared noise standing clear
    assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["outcome"] == "agrees"
    a, b = trial(rng, 16, 1e-6, 1e-3)                # a device far under the inputs' own noise
    assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["outcome"] == "nothing to go by"
    a, _ = trial(rng, 16, 1e-2, 1e-3)                # IN R open while the device stands over the inputs' noise
    _, b = trial(rng, 16, 0.0, 1e-3)
    assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["reason"] == "levels differ"
    a, b = trial(rng, 16, 1e-3, 1e-3)                # one input reversed: a shared part far under nought
    assert X.check_band(X.Cross(a, [-y for y in b], FS, "hann"), 100, 20000)["reason"] == "reversed"


def test_a_shared_part_a_quarter_turn_apart_contradicts():
    """Something both inputs carry, 90 degrees apart (its real part near nought): never one output split to both."""
    rng = np.random.default_rng(11)
    nb, length = 16, 16 * N
    s = rng.normal(0, 1e-3, length)
    q = np.fft.irfft(np.fft.rfft(s) * -1j, length)                 # the same signal, every frequency a quarter turn late
    a, b = s + rng.normal(0, 1e-3, length), q + rng.normal(0, 1e-3, length)
    x = X.Cross([a[i * N:(i + 1) * N] for i in range(nb)], [b[i * N:(i + 1) * N] for i in range(nb)], FS, "hann")
    ck = X.check_band(x, 100, 20000)
    assert ck["outcome"] == "contradicts" and ck["reason"] == "phases differ", ck
    # and noise the inputs do not share never reads so by chance
    for seed in range(40):
        a, b = trial(np.random.default_rng(100 + seed), 16, 0.0, 1e-3)
        assert X.check_band(X.Cross(a, b, FS, "hann"), 100, 20000)["outcome"] == "nothing to go by"


def test_the_trace_sits_on_its_residual_where_nothing_is_shared():
    a, b = trial(np.random.default_rng(6), 64, 0.0, 1e-3)
    x = X.Cross(a, b, FS, "hann")
    m = band(x)
    mag = 10 ** (x.magnitude_db()[m] / 10)
    res = 10 ** (x.residual_db(1)[m] / 10)
    assert 10 * math.log10(mag.mean() / res.mean()) == pytest.approx(0.0, abs=0.3)
