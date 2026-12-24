"""The noise correlated between the analyzer's two inputs, measured with both shorted as part of the characterisation: what
cross-correlation averaging cannot remove (and, in opposite polarity, takes from the device's own noise). The estimate
and its stated uncertainty, over seeded trials and on the simulated analyzer, whose inputs can be made to share a signed
fraction of their noise; mains and other lines apart; a record that will not do, with its cause; saved per rate and range
and shown on the Analyzer page; and that nothing the characterisation, the simulation or cross-correlation read before has
moved.

Demo mode only: a simulated analyzer (unpaced); nothing is played to the computer's audio devices."""
import copy
import dataclasses
import hashlib
import html
import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

import char_golden as G
from app import characterise as CH
from app import xcorr as X
from dac import capture as C
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from test_characterise_kept import _full
from test_hookup_sheet import NAMES
from test_window_js import app, window_js  # noqa: F401  (skips off macOS)

BEFORE = json.loads((Path(__file__).parent / "data" / "shared_input_noise_before.json").read_text(encoding="utf-8"))
RATES = (48000, 96000, 192000)
OPEN = {"IN L": None, "IN R": None}
OLD = "Not measured: this characterisation was made with a version before 0.61.0. Characterise again."


def _unit(rate, seed=7, wiring=OPEN, **kw):
    fake = FakeAnalyzer(realtime=False, seed=seed, wiring=dict(wiring), **kw)

    def make(r):
        qa = QA403(fake, sample_rate=r, settle_s=0.0, relock_s=0.0)
        qa.connect()
        return qa
    return fake, make(rate), make


def _shorted(seed=7, record=None, **kw):
    """The shorted inputs' part alone on a simulated unit, as the run makes it: its figures (at 48 kHz, every rate's
    noise in them)."""
    fake, qa, make = _unit(48000, seed, **kw)
    return CH.run(G._Ctx(qa, fake, make), steps=["shorted"])


@pytest.fixture(scope="module")
def runs():
    """One run of the shorted inputs for each shared fraction tried."""
    return {f: _shorted(shared_noise=f) for f in (0.0, 0.01, -0.01, -0.1)}


# ---- the simulated analyzer -----------------------------------------------------------------------------------------

def test_the_simulated_analyzer_gives_what_it_gave_sample_for_sample_with_nothing_shared():
    """The default (and an explicit nought): every sample of silent and playing captures at each rate as version 0.59.0
    made them, by digest."""
    for rate in RATES:
        for kw in ({}, {"shared_noise": 0.0}):
            fake, qa, _ = _unit(rate, **kw)
            real, h = fake.stream, hashlib.sha256()

            def stream(*a, **k):
                d = real(*a, **k)
                h.update(d)
                return d
            fake.stream = stream
            for rng in (0, 18, 42):
                qa.set_input_range(rng)
                qa.record(CH._chunks(rate * 1.4))
            fake.wiring, fake.hum, fake.dut_noise = {"IN L": "OUT L", "IN R": "OUT R"}, [(60.0, 1e-5)], 1e-5
            qa.arm(0.0, output="unbalanced", channels="LR")
            qa.record(16384, tone_hz=997.0, tone_dbv=-10.0, channels="LR")
            assert h.hexdigest() == BEFORE["captures"][str(rate)], (rate, kw)


def test_the_simulated_inputs_share_the_signed_fraction_asked_for_at_their_own_level():
    for f in (0.3, -0.3, 1.0, -1.0):
        fake, qa, _ = _unit(48000, shared_noise=f)
        qa.set_input_range(0)
        r = qa.record(65536)
        assert np.corrcoef(r.left, r.right)[0, 1] == pytest.approx(f, abs=0.02)
        for x in (r.left, r.right):
            assert 20 * math.log10(np.std(x)) == pytest.approx(-116.7 + 10 * math.log10(24000 / 19980), abs=0.1)
    with pytest.raises(ValueError):
        FakeAnalyzer(shared_noise=1.2)


# ---- the estimate ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("f", (0.0, 0.01, -0.01, -0.1))
def test_what_the_inputs_share_is_recovered_within_its_uncertainty_at_every_rate(runs, rate, f):
    """Each range's figure within four of its own standard deviations (so are the A-weighted and CCIR-RMS ones), the mean
    over the eight ranges within four of the mean's, and every standard deviation under 1 %."""
    fig = runs[f]["byRate"][str(rate)]
    at = [fig["sharedNoise"][f"{r}|{rate}"] for r in C.RANGES_DBV]
    for wt in ("none", "A", "CCIR-RMS"):
        got = [e["noise"][wt] for e in at]
        assert all(abs(g["share"] - f) < 4 * g["shareSd"] for g in got), (wt, [(g["share"], g["shareSd"]) for g in got])
        mean, sd = np.mean([g["share"] for g in got]), math.sqrt(sum(g["shareSd"] ** 2 for g in got)) / len(got)
        assert abs(mean - f) < 4 * sd, (wt, mean, sd)
        assert np.median([g["shareSd"] for g in got]) < 0.01, wt
    assert max(e["noise"]["none"]["shareSd"] for e in at) < 0.01
    # its level, signed in volts squared: the fraction of the noise the phase reads on the same range
    for e, r in zip(at, C.RANGES_DBV):
        g = e["noise"]["none"]
        level = 10 ** (np.mean([fig["noiseDbv"][f"{r}|{rate}"][c] for c in "LR"]) / 10)
        assert g["power"] == pytest.approx(g["share"] * level, rel=0.02, abs=0.002 * level)
        assert e["blocks"] == 7 and e["blockLen"] / rate == pytest.approx(0.341, abs=0.001) and e["band"] == [20.0, 20000.0]


@pytest.mark.parametrize("rate", RATES)
def test_ten_per_cent_in_opposite_polarity_is_measured_and_nothing_shared_is_a_bound(runs, rate):
    for r in C.RANGES_DBV:
        g = runs[-0.1]["byRate"][str(rate)]["sharedNoise"][f"{r}|{rate}"]["noise"]["none"]
        assert g["measured"] and g["polarity"] == "opposite" and g["under"] is None and g["power"] < 0
        assert g["dbv"] == pytest.approx(10 * math.log10(-g["power"]), abs=0.01)
        g = runs[0.0]["byRate"][str(rate)]["sharedNoise"][f"{r}|{rate}"]["noise"]["none"]
        assert not g["measured"] and g["polarity"] is None
        # (Student's point is the Gaussian's 3 unless the blocks scattered more than steady noise does on average)
        point = X.student_point(3.0, g["dof"])
        assert 3.0 <= point < 5.0 and g["under"] == pytest.approx(abs(g["share"]) + point * g["shareSd"], rel=2e-3) and 0.01 < g["under"] < 0.05
        assert g["dbv"] == pytest.approx(10 * math.log10(abs(g["power"]) + point * g["powerSd"]), abs=0.05)


FS, N = 6000, 8400                     # (records of the trials: short ones, for speed; blocks of 0.34 s as at every rate)


def _estimate(left, right, fs=48000, hi=20000.0):
    try:
        return X.shared_noise(left, right, fs, 20.0, hi)
    except X.NotRead as e:
        return {"notMeasured": e.why, "channel": e.channel, "hz": e.hz}


def _noise(g, kind, k, n=N, fs=FS):
    """k independent records of 1 uV white noise, 1/f noise, or noise in 1.0 to 1.1 kHz alone (over a floor 60 dB down)."""
    x = g.normal(0.0, 1e-6, (k, n))
    if kind == "white":
        return x
    f = np.fft.rfftfreq(n, 1 / fs)
    h = 30.0 / np.sqrt(np.maximum(f, 2.0)) if kind == "1/f" else np.where((f > 1000) & (f < 1100), 1.0, 1e-3)
    return np.fft.irfft(np.fft.rfft(x) * h, n)


def _pair(g, kind, share, n=N, fs=FS):
    s, a, b = _noise(g, kind, 3, n, fs)
    own, common = math.sqrt(1 - abs(share)), math.sqrt(abs(share))
    return own * a + common * s, own * b + math.copysign(common, share) * s


def _sine(hz, rms, n=67584, fs=48000, phase=0.0):
    return rms * math.sqrt(2) * np.sin(2 * np.pi * hz * np.arange(n) / fs + phase)


def test_the_figure_is_a_correlation_coefficient_not_a_part_of_an_input_s_noise():
    """L = s and R = s + sqrt(3) n: everything in L, a quarter of R's power: 1 / sqrt(1 x 4) = 50 %. And its level: the
    common noise's own power over the band, the reference the geometric mean of the two."""
    g = np.random.default_rng(1)
    s, n = g.normal(0.0, 1e-6, (2, 67584))
    f = _estimate(s, s + math.sqrt(3) * n)["noise"]["none"]
    assert f["measured"] and f["polarity"] == "same" and f["share"] == pytest.approx(0.5, abs=4 * f["shareSd"]) and f["shareSd"] < 0.005
    band = 10 * math.log10(1e-12 * 19980 / 24000)
    assert f["dbv"] == pytest.approx(band, abs=0.15) and f["ofDbv"] == pytest.approx(band + 10 * math.log10(2), abs=0.15)


def _a_weight(f):
    r = 12194.0 ** 2 * f ** 4 / ((f ** 2 + 20.6 ** 2) * (f ** 2 + 12194.0 ** 2) * np.sqrt((f ** 2 + 107.7 ** 2) * (f ** 2 + 737.9 ** 2)))
    return (r * 10 ** (2.0 / 20)) ** 2


def _ccir_weight(f):
    # ITU-R BS.468-4's curve, 0 dB at 2 kHz as CCIR-RMS (AES17) takes it: its published points, joined in log frequency
    hz = [20, 31.5, 63, 100, 200, 400, 800, 1000, 2000, 3150, 4000, 5000, 6300, 7100, 8000, 9000, 10000, 12500, 14000, 16000, 20000]
    db = [-33.8, -29.9, -23.9, -19.8, -13.8, -7.8, -1.9, 0, 5.6, 9.0, 10.5, 11.7, 12.2, 12.0, 11.4, 10.1, 8.1, 0, -5.3, -11.7, -22.2]
    return 10 ** ((np.interp(np.log10(f), np.log10(hz), db) - 5.6) / 10)


def test_unequal_inputs_and_parts_of_opposite_sign_read_as_worked_out_by_hand():
    """IN R ten times IN L's power, with 80 % of the noise under 3 kHz in common in the same polarity and 40 % of that over
    8 kHz in opposite polarity: each weighting's figure is the integral of rho g over that of g, taken here from the curves
    themselves; the power the same times the geometric mean, sqrt(10) of IN L's."""
    f = np.arange(20.0, 20000.0, 1.0)
    rho = np.where(f < 3000, 0.8, np.where(f > 8000, -0.4, 0.0))
    want = {w: float((rho * c).sum() / c.sum()) for w, c in (("none", np.ones_like(f)), ("A", _a_weight(f)), ("CCIR-RMS", _ccir_weight(f)))}
    assert want["none"] < -0.1 and want["A"] > 0.05 and -0.06 < want["CCIR-RMS"] < -0.04          # (each weighting has its own answer)
    g, n = np.random.default_rng(2), 67584
    got = {w: [] for w in want}
    for _ in range(12):
        s, a, b = np.fft.rfft(g.normal(0.0, 1e-6, (3, n)))
        hz = np.fft.rfftfreq(n, 1 / 48000)
        r = np.where(hz < 3000, 0.8, np.where(hz > 8000, -0.4, 0.0))
        left, right = (np.fft.irfft(np.sqrt(1 - np.abs(r)) * own + c * np.sqrt(np.abs(r)) * s, n) for own, c in ((a, 1.0), (b, np.sign(r))))
        e = _estimate(left, math.sqrt(10) * right)
        for w in want:
            got[w].append(e["noise"][w])
    for w, x in got.items():
        sd = math.sqrt(np.mean([y["shareSd"] ** 2 for y in x]) / len(x))
        assert np.mean([y["share"] for y in x]) == pytest.approx(want[w], abs=4 * sd + 0.003), w
        assert sum(abs(y["share"] - want[w]) < 3 * y["shareSd"] + 0.003 for y in x) >= 11, w
    of = 10 ** (np.mean([y["ofDbv"] for y in got["none"]]) / 10)
    assert of == pytest.approx(math.sqrt(10) * 1e-12 * 19980 / 24000, rel=0.02)
    assert np.mean([y["power"] for y in got["none"]]) == pytest.approx(want["none"] * of, rel=0.05)


def test_the_stated_spread_is_the_spread_it_has():
    """Over seeded trials: the standard deviation stated is mostly the one the figure has, to 12 % (300 trials give it to 4 %), and
    never much under it (it takes in the blocks' own scatter where that is larger, by chance too), with nothing in common, with
    a third and with nine tenths, for the weighted figures and the part out of phase, with the two inputs equal and one ten
    times the other; and the mean is the share planted."""
    g = np.random.default_rng(3)
    for f, k in ((0.0, 1.0), (0.33, 1.0), (-0.33, 10.0), (0.9, 1.0)):
        got = []
        for _ in range(300):
            left, right = _pair(g, "white", f)
            o = _estimate(left, math.sqrt(k) * right, FS, 2500.0)
            got.append([[x["share"], x["shareSd"]] for x in o["noise"].values()]
                       + [[o["noise"]["none"]["quadrature"][y] for y in ("share", "shareSd")]])
        got = np.array(got)
        for i in range(got.shape[1]):
            seen, said = got[:, i, 0].std(ddof=1), np.quantile(got[:, i, 1], (0.1, 0.5, 0.9))
            assert said[:2] == pytest.approx(seen, rel=0.15) and said[2] < 1.6 * seen, (f, k, i, said, seen)
            assert got[:, i, 0].mean() == pytest.approx(f if i < 3 else 0.0, abs=4 * seen / math.sqrt(300) + 0.002), (f, k, i)


TRIALS = 2000


@pytest.mark.parametrize("kind", ("white", "1/f", "narrow"))
def test_independent_noise_is_not_measured_as_correlated(kind):
    """Nothing in common, over seeded records of white noise, 1/f noise and noise in a band 100 Hz wide: no figure of any
    weighting reads measured, no third-octave band but one in a thousand, and a record in a hundred at most is refused or
    loses a line that is none. (With four blocks' scatter alone and 5 standard deviations, one narrow figure in 70 did.)"""
    g, bands, false, spoilt = np.random.default_rng(21), 0, 0, 0
    for _ in range(TRIALS):
        e = _estimate(*_pair(g, kind, 0.0), FS, 2500.0)
        if "notMeasured" in e:
            spoilt += 1
            continue
        spoilt += bool(e["lines"]) or any(e["mains"].values())
        assert not any(x["measured"] or x["quadrature"]["measured"] for x in e["noise"].values())
        for row in e["spectrum"]:
            bands, false = bands + 1, false + row[-1]
    assert bands > 10 * TRIALS and false <= bands / 1000, (false, bands)
    assert spoilt <= TRIALS / 100, spoilt


@pytest.mark.parametrize("kind, share", (("white", 0.03), ("1/f", 0.25), ("narrow", -0.45)))
def test_the_interval_and_the_bound_hold_and_a_figure_clear_of_nought_is_measured(kind, share):
    """A share planted, over seeded records: it lies under the interval, over it, or over the bound in no more than one record in
    200 each; and a figure standing from nought by Student's point for 5 standard deviations is measured, never "under", in the
    narrow band too."""
    g, passed, low, high, eight = np.random.default_rng(22), 0, 0, 0, 0
    for _ in range(TRIALS):
        e = _estimate(*_pair(g, kind, share), FS, 2500.0)
        if "notMeasured" in e:
            continue
        x = e["noise"]["none"]
        half = x["interval"][1] - x["share"]
        assert x["interval"][0] == pytest.approx(x["share"] - half) and (x["measured"] or x["under"] == pytest.approx(abs(x["share"]) + half))
        passed, low, high = passed + (abs(share) > abs(x["share"]) + half), low + (share < x["interval"][0]), high + (share > x["interval"][1])
        if abs(x["share"]) >= 1.01 * X.student_point(5.0, x["dof"] or 1e9) * x["shareSd"]:          # (the entry's dof is rounded)
            eight += 1
            assert x["measured"] and x["under"] is None and x["polarity"] == ("same" if share > 0 else "opposite")
    assert max(passed, low, high) <= TRIALS / 200, (passed, low, high)
    assert kind == "white" or eight > TRIALS / 20


def test_the_interval_holds_at_both_ends_over_the_whole_band():
    """20 Hz to 20 kHz at 48 kHz, the characterisation's own records: white, 1/f and narrow-band noise, the inputs equal and ten to
    one in power, shares from nought to 10 %: the true share lies under the interval in one record in 100 at most, and over it
    in one in 100 at most, for every weighting (38,000 records gave 0.8 and 0.4 in 1,000)."""
    g, n, low, high = np.random.default_rng(24), 0, 0, 0
    for i in range(300):
        kind, ratio, share = ("white", "1/f", "narrow")[i % 3], (1.0, math.sqrt(10))[i // 3 % 2], (0.0, 0.02, 0.05, -0.1)[i // 6 % 4]
        a, b = _pair(g, kind, share, 67584, 48000)
        e = _estimate(a, ratio * b)
        for x in e.get("noise", {}).values():
            n, low, high = n + 1, low + (share < x["interval"][0]), high + (share > x["interval"][1])
    assert n > 850 and low <= n / 100 and high <= n / 100, (n, low, high)


def test_a_few_bins_that_hold_most_of_the_variance_give_few_degrees_of_freedom():
    """Half of the noise in common everywhere but in 20 bins, where IN L has 341 times the noise and IN R a 341st of it and
    nothing is in common. Those bins hold nineteen twentieths of the share's variance: its degrees of freedom are theirs (some
    20,000 were stated, of all the bins alike). The cross power's variance is spread over all, and keeps its many."""
    g, n, got = np.random.default_rng(25), 67584, []
    f = np.fft.rfftfreq(n, 1 / 48000)
    few = (f > 6000) & (f < 6000 + 20 * 48000 / 16384)
    for _ in range(60):
        s, a, b = np.fft.rfft(g.normal(0.0, 1e-6, (3, n)))
        left, right = np.where(few, math.sqrt(341) * a, math.sqrt(0.5) * (a + s)), np.where(few, b / math.sqrt(341), math.sqrt(0.5) * (b + s))
        x = _estimate(np.fft.irfft(left, n), np.fft.irfft(right, n))["noise"]["none"]
        got.append([x["dof"] or 1e9, x["shareSd"], x["share"]])
    dof, said, share = np.array(got).T
    assert 15 < np.median(dof) < 250, np.median(dof)
    assert math.sqrt(np.mean(said ** 2)) == pytest.approx(share.std(ddof=1), rel=0.35)


def test_a_true_share_of_eight_standard_deviations_mostly_reads_measured_and_of_twelve_nearly_always():
    """White noise with 8 and 12 analytic standard deviations of the figure in common: measured in five records of six, and in
    39 of 40 (the blocks' own scatter, where by chance it is larger, asks for more)."""
    g = np.random.default_rng(23)
    sd = np.quantile([_estimate(*_pair(g, "white", 0.0), FS, 2500.0)["noise"]["none"]["shareSd"] for _ in range(40)], 0.1)
    for z, most in ((8, 66), (12, 10)):
        missed = sum(not _estimate(*_pair(g, "white", z * sd), FS, 2500.0)["noise"]["none"]["measured"] for _ in range(400))
        assert missed <= most, (z, missed)


def test_student_s_points():
    """Of the tables: 3 and 5 standard deviations' probabilities with few degrees of freedom."""
    for sigma, dof, want in ((3.0, 3.03, 9.17), (3.0, 10.05, 3.95), (3.0, 1e6, 3.0), (5.0, 20.1, 7.18), (5.0, 1e6, 5.0)):
        assert X.student_point(sigma, dof) == pytest.approx(want, rel=0.01)
    assert X.student_point(5.0, 3.0) > 100 and X.student_point(3.0, 50.0) > X.student_point(3.0, 60.0) > 3.0


# ---- what is not steady noise ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("click", (1e-4, 5e-4))
def test_a_click_in_both_inputs_is_not_read_as_noise(click):
    """The whole band moving together in one block (a click both inputs pick up, a sixth of the record's noise and four times
    it): the scatter between the blocks is far over what steady noise has, and nothing is read; so with a burst of shared
    noise."""
    g = np.random.default_rng(8)
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    assert "noise" in _estimate(a, b)
    a[24000] += click
    b[24000] += click
    assert _estimate(a, b)["notMeasured"] == "unsteady"
    s, a, b = g.normal(0.0, 1e-6, (3, 67584))
    s = 3e4 * click * s * np.exp(-((np.arange(67584) - 30000) / 4000.0) ** 2)
    assert _estimate(a + s, b + s)["notMeasured"] == "unsteady"
    assert "changed during the recording" in CH.SHARED_WHY["unsteady"]


@pytest.mark.parametrize("start, end, most", ((0.0, 0.5, 0), (0.0, 2.2, 3), (1.8, 2.3, 0), (1.0, 3.5, 15), (3.6, 4.2, 0), (2.0, 4.2, 3)))
def test_a_burst_common_to_both_inputs_hardly_ever_reads_as_measured(start, end, most):
    """Broadband noise common to both inputs for a part of the record alone (from and to in blocks of 0.34 s: at the start, in the
    middle and at the end, short and long), as strong as gives the whole record 4, 6 and 8 analytic standard deviations: the
    whole band's scatter between the blocks is in the uncertainty. Of 75 records 11, 43 and 8 of the long ones' read measured
    without it; from block 1 to 3.5, three fifths of the record, some still do, where the blocks by chance scatter little."""
    n, got = 67584, 0
    on = ((np.arange(n) >= start * 16384) & (np.arange(n) < end * 16384)).astype(float)
    held = np.mean([np.average(on[i * 8192:i * 8192 + 16384], weights=np.hanning(16384) ** 2) for i in range(7)])
    for z in (4, 6, 8):
        g = np.random.default_rng(26)
        for _ in range(25):
            s, a, b = g.normal(0.0, 1e-6, (3, n))
            s *= math.sqrt(z * 0.0047 / held) * on
            got += _estimate(a + s, b + s).get("noise", {}).get("none", {}).get("measured", False)
    assert got <= most, got


def test_an_offset_moving_or_settling_in_both_inputs_is_not_read_as_correlated_noise():
    """A common slope of 1 mV/s, the same in every block, reads nothing in common (its straight line is off each block); an
    offset settling so far that its curve still reaches into the band gives no figure, and says why; so on one input,
    named. One that has all but settled changes nothing."""
    g, t = np.random.default_rng(9), np.arange(67584) / 48000
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    quiet = _estimate(a, b)["noise"]["none"]
    for move in (1e-3 * t, -1e-3 * t, 1e-4 * np.exp(-t / 1.0), 1e-4 * np.exp(-t / 0.3)):
        x = _estimate(a + move, b + move)
        assert x["noise"]["none"]["share"] == pytest.approx(quiet["share"], abs=0.002) and not x["lines"]
        assert not x["noise"]["none"]["measured"]
    for move in (1e-3 * np.exp(-t / 0.05), 4e-3 * np.exp(-t / 0.3)):
        assert _estimate(a + move, b + move) == {"notMeasured": "belowBand", "channel": None, "hz": None}
        assert _estimate(a, b + 3 * move) == {"notMeasured": "belowBand", "channel": "R", "hz": None}
    assert CH._shared_why({"notMeasured": "belowBand", "channel": "R"}).startswith("noise or drift below 20 Hz on IN R was too strong")
    assert CH._shared_why({"notMeasured": "belowBand", "channel": None}).startswith("noise or drift below 20 Hz on both inputs was too strong")


def test_strong_noise_below_the_band_gives_no_figure_and_is_not_called_settling():
    """Four common components at 0.73 to 2.9 Hz, 200 uV falling as 1/sqrt(j), over 1 uV of noise in the band: what the window
    leaks of them could make the figure, so there is none, and the cause given is true of them."""
    g, t = np.random.default_rng(27), np.arange(67584) / 48000
    for _ in range(8):
        a, b = g.normal(0.0, 1e-6, (2, 67584))
        slow = sum(2e-4 / math.sqrt(j) * math.sqrt(2) * np.sin(2 * np.pi * f * t + g.uniform(0, 2 * np.pi)) for j, f in enumerate((0.73, 1.46, 2.2, 2.9), 1))
        e = _estimate(a + slow, b + slow)
        assert e == {"notMeasured": "belowBand", "channel": None, "hz": None}
        assert "settling" not in CH._shared_why(e) and "below 20 Hz" in CH._shared_why(e)


def test_a_step_of_the_offset_is_not_read_as_correlated_noise():
    """A common step of 1.4 uV over 1 uV of noise moved the share by 0.6 % (more than its standard deviation) and was read: a step
    gives no figure where it could add 0.2 %, wherever it is, and names its input. One a quarter as high changes nothing; a
    click is no step, nor is an even drift or an offset settling."""
    g, t = np.random.default_rng(28), np.arange(67584) / 48000
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    quiet = _estimate(a, b)["noise"]["none"]["share"]
    for at in (0.14, 0.33, 0.7, 0.97, 1.27):
        for size in (1.4e-6, -1e-5, 1e-3):
            step = np.where(t < at, 0.0, size)
            assert _estimate(a + step, b + step + 1e-3 * t) == {"notMeasured": "step", "channel": None, "hz": None}, (at, size)
        step = np.where(t < at, 0.0, 1e-5)
        assert _estimate(a + step, b) == {"notMeasured": "step", "channel": "L", "hz": None}, at
        step = np.where(t < at, 0.0, 3.5e-7)
        assert _estimate(a + step, b + step)["noise"]["none"]["share"] == pytest.approx(quiet, abs=0.0015), at
    click = np.where(np.arange(67584) == 24000, 1e-2, 0.0)
    assert _estimate(a + click, b + click)["notMeasured"] == "unsteady"
    assert "noise" in _estimate(a, b + 1e-3 * np.exp(-t / 0.05))
    assert CH._shared_why({"notMeasured": "step", "channel": None}).startswith("the DC offset on both inputs jumped during the recording")


@pytest.mark.parametrize("hz", (17.0, 19.4))
def test_a_tone_just_under_the_band_is_not_read_as_correlated_noise(hz):
    g = np.random.default_rng(10)
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    quiet, tone = _estimate(a, b)["noise"]["none"], _sine(hz, 9e-7)
    e = _estimate(a + tone, b + tone)
    assert e["noise"]["none"]["share"] == pytest.approx(quiet["share"], abs=0.002) and not e["noise"]["none"]["measured"]
    assert [x["hz"] for x in e["lines"]] == [pytest.approx(hz, abs=0.1)] and e["lines"][0]["common"]


# ---- lines ------------------------------------------------------------------------------------------------------------

def test_noise_in_common_at_low_frequencies_reads_whole_where_there_is_no_mains():
    """1/f noise in common under white noise of each input's own, a fifth of the power of the band: read as a fifth (with every
    multiple of 50 and 60 Hz left out it read 14 %), nothing left out and every third-octave band there."""
    g, hz, got, n = np.random.default_rng(12), np.fft.rfftfreq(67584, 1 / 48000), [], 67584
    for _ in range(16):
        s, a, b = g.normal(0.0, 1e-6, (3, n))
        low = np.fft.rfft(s) / np.sqrt(np.maximum(hz, 2.0))
        on = (hz >= 20) & (hz <= 20000)
        low = np.fft.irfft(low * math.sqrt(0.25 * 1e-12 * 19980 / 24000 / (2 * np.sum(np.abs(low[on]) ** 2) / n ** 2)), n)
        e = _estimate(a + low, b + low)
        assert e["mains"] == {"50": None, "60": None} and e["kept"] > 0.995 and len(e["spectrum"]) >= 25
        got.append(e["noise"]["none"]["share"])
    assert np.mean(got) == pytest.approx(0.2, abs=0.01)


def test_the_mains_frequency_is_found_and_only_its_lines_that_stand_out_are_left_out():
    """Hum at 60 Hz and 0.5 % off 50 Hz, to the 40th multiple (12 Hz from 2 kHz): found at its own frequency, its lines left
    out and read by themselves, the figure as without them."""
    g = np.random.default_rng(13)
    for f0, name in ((60.0, "60"), (50.25, "50"), (49.75, "50")):
        a, b = g.normal(0.0, 1e-6, (2, 67584))
        quiet = _estimate(a, b)
        orders = [1, 3, 5, 7, 21, 39, 40]
        hum = sum(_sine(h * f0, 3e-7 if h > 1 else 2e-6, phase=h) for h in orders)
        e = _estimate(a + hum, b + hum)
        m, n = e["mains"][name], e["noise"]["none"]
        assert e["mains"]["60" if name == "50" else "50"] is None and not e["lines"]
        assert m["hz"] == pytest.approx(f0, abs=0.01) and set(orders) <= set(m["orders"]) and len(m["orders"]) <= 8
        assert m["measured"] and m["share"] > 0.98 and m["power"] == pytest.approx(4e-12 + 6 * 9e-14, rel=0.05)
        assert not n["measured"] and n["share"] == pytest.approx(quiet["noise"]["none"]["share"], abs=0.003)
        assert 0.98 < e["kept"] < 0.996
        # the level is that of the bins it was read over: the band's less the part left out
        assert n["ofDbv"] == pytest.approx(quiet["noise"]["none"]["ofDbv"] + 10 * math.log10(e["kept"]), abs=0.05)


def test_hum_of_opposite_polarity_and_hum_too_strong_to_read_beside():
    """Hum on both inputs in opposite polarity; and hum 25 dB over the noise on either input alone: not read, naming it (the two
    inputs' geometric mean let it pass)."""
    g = np.random.default_rng(4)
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    hum = _sine(60.03, 3.5e-6)
    o = _estimate(a + hum, b - hum)
    assert o["mains"]["60"]["share"] == pytest.approx(-1.0, abs=0.01) and o["mains"]["60"]["polarity"] == "opposite"
    assert not o["noise"]["none"]["measured"]
    loud = _sine(50.0, 1.7e-5)
    for left, right, c in ((a + loud, b, "L"), (a, b + loud, "R")):
        assert _estimate(left, right) == {"notMeasured": "hum", "channel": c, "hz": pytest.approx(50.0, abs=0.02)}
    assert CH._shared_why({"notMeasured": "hum", "channel": "R", "hz": 50.0}).startswith("mains hum on IN R was more than 15 dB above the noise")


def test_a_hum_line_shared_at_full_strength_is_kept_apart_from_the_noise():
    """Hum in both simulated inputs 10 dB over their noise: the noise figure still reads nothing in common, and the lines' own
    part stands by itself, measured, at the hum's level (the simulated pickup is 0.7 rad apart on the two inputs: cos 0.7 of
    it is in phase)."""
    for rate in RATES:
        for hz in (50.0, 60.0):
            fake, qa, _ = _unit(rate, wiring={"IN L": "OUT L", "IN R": "OUT R"}, hum=[(hz, 4.5e-6), (3 * hz, 1.5e-6)])
            qa.set_input_range(0)
            e = CH.shared_noise_of(qa.record(CH._chunks(rate * 1.4)))
            n, m = e["noise"]["none"], e["mains"][str(int(hz))]
            assert not n["measured"] and abs(n["share"]) < 4 * n["shareSd"] and n["shareSd"] < 0.006, (rate, hz, n)
            assert m["measured"] and m["polarity"] == "same" and m["share"] == pytest.approx(math.cos(0.7), abs=0.02)
            assert m["power"] == pytest.approx(math.cos(0.7) * (4.5e-6 ** 2 + 1.5e-6 ** 2), rel=0.05)
            assert not any(row[-1] for row in e["spectrum"]), e["spectrum"]


def test_a_steady_line_common_to_both_inputs_is_left_out_and_named():
    """A line at 8 kHz of a fifth of the noise's power read as "+19 % noise": the figure is without it, and the entry names it
    with its level. So nineteen of 1 % each, 1 kHz apart: together they are 18 %. A line on one input alone is left out of
    that input's noise."""
    g = np.random.default_rng(14)
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    quiet = _estimate(a, b)
    q = quiet["noise"]["none"]
    line = _sine(8000.3, 4.4e-7)
    e = _estimate(a + line, b - line)
    x, = e["lines"]
    assert x["hz"] == pytest.approx(8000.3, abs=0.1) and x["common"] and x["named"] and x["polarity"] == "opposite"
    assert x["crossDbv"] == pytest.approx(20 * math.log10(4.4e-7), abs=0.5) and x["cross"] < 0
    n = e["noise"]["none"]
    assert not n["measured"] and n["share"] == pytest.approx(q["share"], abs=0.002) and n["ofDbv"] == pytest.approx(q["ofDbv"], abs=0.02)
    comb = sum(_sine(1000.0 * k, 9.1e-8, phase=k) for k in range(1, 20))
    e = _estimate(a + comb, b + comb)
    assert len(e["lines"]) == 19 and all(x["common"] and x["named"] for x in e["lines"]) and e["mains"] == {"50": None, "60": None}
    assert e["noise"]["none"]["share"] == pytest.approx(q["share"], abs=0.004) and not e["noise"]["none"]["measured"]
    alone = _estimate(a + _sine(8000.3, 3e-6), b)
    x, = alone["lines"]
    assert not x["common"] and x["named"] and x["polarity"] is None and x["crossDbv"] is None and x["dbv"]["R"] is None
    assert alone["noise"]["none"]["ofDbv"] == pytest.approx(q["ofDbv"], abs=0.02)
    assert _estimate(a, b + _sine(8000.3, 1e-5)) == {"notMeasured": "line", "channel": "R", "hz": pytest.approx(8000.3, abs=0.1)}


@pytest.mark.parametrize("how", ("one sample late", "a quarter cycle"))
def test_noise_in_common_out_of_phase_is_said_beside_the_figure(how):
    """30 % in common, one sample late on IN R (at 48 kHz: the real part over the band is sin(x)/x of it, 19 %) or a quarter
    cycle apart (none of it): the figure is what cross-correlation averaging keeps, and the part out of phase is given."""
    g, n = np.random.default_rng(15), 67584
    s, a, b = g.normal(0.0, 1e-6, (3, n))
    late = np.roll(s, 1) if how == "one sample late" else np.fft.irfft(np.fft.rfft(s) * 1j, n)
    x = _estimate(math.sqrt(0.7) * a + math.sqrt(0.3) * s, math.sqrt(0.7) * b + math.sqrt(0.3) * late)["noise"]["none"]
    w = 2 * math.pi * np.array([20.0, 20000.0]) / 48000
    real, imag = ((np.diff(np.sin(w))[0], -np.diff(np.cos(w))[0]) / np.diff(w)[0]) if how == "one sample late" else (0.0, 1.0)
    assert x["share"] == pytest.approx(0.3 * real, abs=4 * x["shareSd"]) and x["measured"] == (how == "one sample late")
    q = x["quadrature"]
    assert q["measured"] and abs(q["share"]) == pytest.approx(0.3 * imag, abs=4 * q["shareSd"])
    in_phase = _estimate(math.sqrt(0.7) * a + math.sqrt(0.3) * s, math.sqrt(0.7) * b + math.sqrt(0.3) * s)["noise"]["none"]
    assert not in_phase["quadrature"]["measured"]


def test_the_spectrum_shows_where_the_correlation_is():
    """Noise in common under 1 kHz alone: the bands under it read it, those over it nothing; every band wide enough for its
    spread, without a gap, from 20 Hz to 20 kHz."""
    g = np.random.default_rng(6)
    s, a, b = g.normal(0.0, 1e-6, (3, 67584))
    low = np.fft.irfft(np.where(np.fft.rfftfreq(67584, 1 / 48000) < 1000.0, np.fft.rfft(s), 0.0), 67584)
    spec = _estimate(a + 3 * low, b + 3 * low)["spectrum"]
    assert spec[0][0] == 20.0 and spec[-1][1] == 20000.0 and all(x[1] == y[0] for x, y in zip(spec, spec[1:]))
    assert len(spec) >= 25
    assert all(row[2] == pytest.approx(0.9, abs=0.1) and row[-1] for row in spec if row[1] < 950)
    assert not any(row[-1] for row in spec if row[0] > 1200)
    assert all(row[4] <= row[2] <= row[5] for row in spec)


# ---- a record that will not do --------------------------------------------------------------------------------------

def _spoilt(monkeypatch, how):
    real = QA403.record

    def record(self, n, **kw):
        r = real(self, n, **kw)
        return how(r) if self.input_range == 6 else r
    monkeypatch.setattr(QA403, "record", record)


@pytest.mark.parametrize("why, how, words", [
    ("overloaded", lambda r: dataclasses.replace(r, overloaded=True),
     "an input overloaded with the inputs shorted. Check the shorting caps, then characterise again."),
    ("gap", lambda r: dataclasses.replace(r, right=np.where(np.arange(len(r.right)) // 2048 == 9, 0.0, r.right)),
     "IN R returned the same value many times in a row, so part of the recording is missing. Characterise again."),
    ("notFinite", lambda r: dataclasses.replace(r, left=np.where(np.arange(len(r.left)) == 100, np.nan, r.left)),
     "IN L returned invalid data (values that are not numbers). Characterise again."),
    ("short", lambda r: dataclasses.replace(r, left=r.left[:40000], right=r.right[:40000]), "the recording was too short. Characterise again.")])
def test_a_broken_or_overloaded_record_reads_not_measured_with_its_cause(monkeypatch, why, how, words):
    _spoilt(monkeypatch, how)
    fake, qa, make = _unit(48000)
    out = CH.run(G._Ctx(qa, fake, make), steps=["shorted"]) if why == "overloaded" else None
    if out is None:
        qa.set_input_range(6)
        e = CH.shared_noise_of(qa.record(CH._chunks(48000 * 1.4)))
        fig = _full(sharedNoise={"0|48000": {"notMeasured": why, "channel": e["channel"]}, "6|48000": e})
        assert e["notMeasured"] == why
        assert CH.shared_line(fig, 48000)["words"].startswith("Not measured: ")
    else:
        fig = out["byRate"]["48000"]
        assert fig["sharedNoise"]["6|48000"] == {"notMeasured": "overloaded", "channel": None}
        assert "6|48000" not in fig["noiseDbv"]
        assert CH.shared_line(fig, 48000)["words"].startswith("< ")
    line = CH.shared_line(fig, 48000)
    assert ([line["words"]] if why != "overloaded" else line["notes"]) == [f"Not measured{' (+6 dBV range)' if why == 'overloaded' else ''}: {words}"], line
    row = next(x for x in CH.shared_table(fig, [48000])["byRate"]["48000"]["rows"] if x["range"] == 6)
    assert row["noise"] is None and row["why"] + "." == words


# ---- nothing the program read before has moved ------------------------------------------------------------------------

def _as_before(rec, fs, rng):
    """What 0.59.0 made of one record (its loop's body, copied)."""
    row, mains = {}, {}
    for c, x in zip("LR", (rec.left, rec.right)):
        v = CH._noise_dbv(x, fs)
        if v is not None:
            row[c] = v
        for m in CH.MAINS_HZ:
            mains.setdefault(f"{m:g}", {})[c] = CH.mains_bands_dbv(x, fs, m)
    return row, mains


def test_the_phase_makes_the_captures_and_the_figures_it_made_bit_for_bit(monkeypatch):
    """The same 24 captures, of the same length, in the same order; every figure computed from exactly those samples, bit
    for bit as computed before; and equal to the ones version 0.59.0 stored."""
    real, seen = QA403.record, []

    def record(self, n, **kw):
        r = real(self, n, **kw)
        seen.append(((self.sample_rate, self.input_range, n), r))
        return r
    monkeypatch.setattr(QA403, "record", record)
    fig = _shorted()
    assert [list(k) for k, _ in seen] == BEFORE["frames"]
    for (rate, rng, _), r in seen:
        row, mains = _as_before(r, rate, rng)
        key = f"{rng}|{rate}"
        assert fig["noiseDbv"][key] == row and fig["mainsDbv"][key] == mains, key
        assert fig["noiseDbv"][key] == BEFORE["noiseDbv"][key], key
        assert fig["mainsDbv"][key] == BEFORE["mainsDbv"][key], key
    assert fig["notes"] == [] or all("shared" not in n for n in fig["notes"])


def test_cross_correlation_averaging_reads_what_it_read():
    """app.xcorr's figures for a fixed pair of records, as version 0.59.0 made them."""
    g = np.random.default_rng(11)
    s, a, b = g.normal(0, 1e-6, (3, 6 * 8192))
    x = X.Cross(list((s + a).reshape(6, -1)), list((s + 0.7 * b).reshape(6, -1)), 48000.0, "hann", 5.5)
    got = x.band((x.f >= 20) & (x.f <= 20000))
    want = {"p": 8.492026924396276e-13, "sd": 1.2840976252679113e-14, "pa": 1.6823332427225543e-12, "pb": 1.2432960415231931e-12,
            "im": -6.0545647826299915e-15, "sdIm": 8.384875024431528e-15, "bins": 3410}
    assert got == want
    assert X.figure(got["p"], got["sd"])["value"] == -120.71
    assert float(x.magnitude_db().sum()) == -633531.3099413158
    assert X.check_band(x, 20, 20000)["coherence"] == 0.5872


# ---- saved with the characterisation ------------------------------------------------------------------------------------

def test_saved_per_rate_and_range_with_the_shorted_inputs_and_replaced_with_them(tmp_path, runs):
    """Every range at every rate in each rate's record, as its noise is; a run without the shorted inputs carries it over;
    the shorted inputs run again replace it; a record from before says so until then."""
    from app.store import Store
    store = Store(tmp_path / "p", config_dir=tmp_path / "c")
    for r, fig in runs[-0.1]["byRate"].items():
        assert set(fig["sharedNoise"]) == {f"{x}|{y}" for x in C.RANGES_DBV for y in RATES} == set(fig["noiseDbv"])
        CH.keep(store, int(r), "unbalanced", copy.deepcopy(fig), unit="U")
    got = CH.kept(store, 96000, "unbalanced", unit="U")
    assert got["sharedNoise"] == runs[-0.1]["byRate"]["96000"]["sharedNoise"]
    json.dumps(got, allow_nan=False)
    loop = _full(stepsRun=["loopback"], rate=96000)
    for k in ("noiseDbv", "mainsDbv", "channelDiff", "polarity", "polarityKnown"):
        loop.pop(k)
    loop["parts"] = {"loopback": loop["parts"]["loopback"]}
    CH.keep(store, 96000, "unbalanced", loop, unit="U")
    assert CH.kept(store, 96000, "unbalanced", unit="U")["sharedNoise"] == got["sharedNoise"]
    CH.keep(store, 96000, "unbalanced", copy.deepcopy(runs[0.0]["byRate"]["96000"]), unit="U")
    assert CH.kept(store, 96000, "unbalanced", unit="U")["sharedNoise"] == runs[0.0]["byRate"]["96000"]["sharedNoise"]
    # a record from before, and what it says until the shorted inputs are measured again
    CH.keep(store, 48000, "balanced", _full(wiring="balanced"), unit="U")
    old = CH.kept(store, 48000, "balanced", unit="U")
    assert "sharedNoise" not in old and CH.shared_line(old, 48000) == {"state": "notMeasured", "words": OLD, "notes": []}
    CH.keep(store, 48000, "balanced", dict(copy.deepcopy(runs[0.0]["byRate"]["48000"]), wiring="balanced"), unit="U")
    assert CH.shared_line(CH.kept(store, 48000, "balanced", unit="U"), 48000)["state"] == "under"


def test_no_standing_moves_and_a_dac_run_is_handed_the_record_without_it(runs):
    shared = runs[-0.1]["byRate"]["48000"]["sharedNoise"]
    a, b = _full(), _full(sharedNoise=shared)
    assert CH.standing(a, "unbalanced", firmware=60) == CH.standing(b, "unbalanced", firmware=60)
    assert CH.dac_rate_state(a, "unbalanced", 48000, firmware=60) == CH.dac_rate_state(b, "unbalanced", 48000, firmware=60)
    assert CH.for_dac(b, "unbalanced", firmware=60) == (a, None) and "sharedNoise" in b


def test_a_record_without_the_shorted_inputs_has_no_line_and_no_table():
    fig = _full(stepsRun=["loopback", "swap"])
    assert CH.shared_line(fig, 48000) is None and CH.shared_line(None, 48000) is None
    assert CH.shared_table(fig, RATES) is None


# ---- the words ----------------------------------------------------------------------------------------------------------

def _fig(share, sd=0.006, of=1e-12):
    return X.shared_figure({"p": share * of, "sd": sd * of, "rho": share, "rhoSd": sd, "of": of})


def _entry(share=0.0, lines=(), late=0.0, **mains):
    f = dict(_fig(share), quadrature={"share": late, "shareSd": 0.005, "measured": abs(late) > 0.025})
    return {"noise": {"none": f}, "mains": {"50": None, "60": None, **mains}, "lines": list(lines), "spectrum": []}


def _line(hz, dbv, common=True, named=True):
    return {"hz": hz, "dbv": {"L": dbv, "R": dbv if common else None}, "crossDbv": dbv if common else None, "common": common, "named": named}


def _record(entries, rate=48000):
    return _full(sharedNoise={f"{r}|{rate}": e if isinstance(e, dict) else _entry(e) for r, e in zip(C.RANGES_DBV, entries)})


@pytest.mark.parametrize("shares, state, words", [
    ([0.0] * 8, "under", "< 1.8 % (all ranges)"),
    ([0.0, 0.0291] + [0.0] * 6, "under", "< 4.8 % (all ranges)"),
    ([0.05] * 8, "measured", "+5.0 % (all ranges)"),
    ([-0.041] + [0.0] * 7, "measured", "−4.1 ± 0.6 % (0 dBV range) · < 1.8 % (other ranges)"),
    ([-0.04, 0.036 / 2, -0.031, 0.0, 0.0, 0.0, -0.035, 0.0], "measured", "−4.0 to −3.1 % (0, +12 and +36 dBV ranges) · < 3.6 % (other ranges)"),
    ([-0.041, -0.052, 0.08, 0.0, 0.0, 0.0, 0.0, 0.0], "measured", "+8.0 ± 0.6 % (+12 dBV range) · −5.2 to −4.1 % (0 and +6 dBV ranges) · < 1.8 % (other ranges)"),
    ([0.05] * 7 + [0.0], "measured", "+5.0 % (0, +6, +12, +18, +24, +30 and +36 dBV ranges) · < 1.8 % (+42 dBV range)")])
def test_the_line_gives_the_figures_signed_and_bounds_the_rest(shares, state, words):
    assert CH.shared_line(_record(shares), 48000) == {"state": state, "words": words, "notes": []}


def test_the_notes_name_what_was_left_out_what_is_out_of_phase_and_what_was_not_measured():
    usb = _line(8000.3, -123.2)
    got = CH.shared_line(_record([_entry(lines=[usb])] * 8), 48000)
    assert got == {"state": "under", "words": "< 1.8 % (all ranges)",
                   "notes": ["Excluded: a line at 8.00 kHz common to both inputs, −123 dBV (all ranges)"]}
    settling = {"notMeasured": "belowBand", "channel": None}
    got = CH.shared_line(_record([_entry(lines=[usb], late=-0.61), _entry(lines=[_line(8000.9, -118.0), _line(1000.0, -140.0, named=False)], late=0.3),
                                  settling, settling, _entry(-0.05, lines=[_line(50.0, -100.0, common=False)]),
                                  _entry(lines=[_line(1000.0, -121.0), _line(2000.0, -125.0)]), 0.0, 0.0]), 48000)
    assert got["words"] == "−5.0 ± 0.6 % (+24 dBV range) · < 1.8 % (0, +6, +30, +36 and +42 dBV ranges)"
    assert got["notes"] == [
        "Not measured (+12 and +18 dBV ranges): noise or drift below 20 Hz on both inputs was too strong to exclude from the 20 Hz to 20 kHz band. Characterise again.",
        "Excluded: a line at 8.00 kHz common to both inputs, −123 to −118 dBV (0 and +6 dBV ranges)",
        "Excluded: 2 lines common to both inputs, the largest −121 dBV at 1.00 kHz (+30 dBV range)",
        "Excluded: a line at 50.0 Hz on IN L, −100 dBV (+24 dBV range)",
        "In quadrature (90° apart): 30.0 to 61.0 % (0 and +6 dBV ranges)"]
    # none on any range: one cause is the line itself, several are its notes
    got = CH.shared_line(_record([settling] * 8), 48000)
    assert got["words"].startswith("Not measured: noise or drift below 20 Hz on both inputs") and got["notes"] == []
    got = CH.shared_line(_record([settling] * 7 + [{"notMeasured": "line", "channel": "R", "hz": 8000.3}]), 48000)
    assert got["state"] == "notMeasured" and got["words"] == "Not measured on any range." and len(got["notes"]) == 2
    assert got["notes"][1].startswith("Not measured (+42 dBV range): a line at 8.00 kHz on IN R was more than 15 dB above the noise")
    for why, words in CH.SHARED_WHY.items():
        assert not set("{}") & set(CH._shared_why({"notMeasured": why, "channel": "L", "hz": 50.0})), why


def test_a_figure_is_signed_with_its_spread_and_a_bound_is_rounded_outward():
    assert CH.shared_words(_fig(-0.041)) == {"share": "−4.1 ± 0.6 %", "below": "13.9 dB", "level": "−133.9 dBV"}
    assert CH.shared_words(_fig(0.041)) == {"share": "+4.1 ± 0.6 %", "below": "13.9 dB", "level": "−133.9 dBV"}
    assert CH.shared_words(_fig(0.00301)) == {"share": "< 2.2 %", "below": "> 16.7 dB", "level": "< −136.7 dBV"}
    assert CH.shared_words(_fig(1.0, 1e-9)) == {"share": "+100.0 ± 0.1 %", "below": "0.0 dB", "level": "−120.0 dBV"}
    # five standard deviations are a measurement, a hair under them a bound; more are needed with few degrees of freedom
    assert _fig(0.03, 0.006)["measured"] and not _fig(0.0299, 0.006)["measured"]
    few = X.shared_figure({"p": 3.6e-14, "sd": 6e-15, "dof": 20.1, "rho": 0.036, "rhoSd": 0.006, "rhoDof": 20.1, "of": 1e-12})
    assert not few["measured"] and few["under"] == pytest.approx(0.036 + 3.42 * 0.006, rel=0.01) and few["dbv"] is not None


def test_the_mains_frequency_shown_is_the_one_with_more_power():
    """Over two ranges: 60 Hz at -90 dBV on one, 50 Hz at -100 dBV on both. Added in dBV, 50 Hz came out over 60 Hz's one
    range with a line; a range where no line stands out counts for nothing."""
    m = lambda dbv: dict(_fig(0.9, 0.001, 10 ** (dbv / 10)), hz=50.0, orders=[1])    # noqa: E731
    fig = _record([_entry(**{"60": m(-90.0), "50": m(-130.0)}), _entry(**{"60": m(-130.0), "50": m(-100.0)})])
    t = CH.shared_table(fig, [48000])["byRate"]["48000"]
    assert t["mainsHz"] == 60 and t["rows"][0]["mains"]["share"].startswith("+90.0")
    fig = _record([_entry(**{"60": m(-90.0)}), _entry()])
    t = CH.shared_table(fig, [48000])["byRate"]["48000"]
    assert t["mainsHz"] == 60 and t["rows"][1]["mains"] is None
    assert CH.shared_table(_record([0.0] * 8), [48000])["byRate"]["48000"]["mainsHz"] is None


# ---- on the Analyzer page ------------------------------------------------------------------------------------------------

def _text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _shown(tmp, ctl, char, pre="", rate=96000):
    return window_js(tmp, NAMES + """QA.S.char = %s; QA.S.ui.dates = 'Day first'; %s
      var page = QA.charRows(), welcome = QA.charCard('welcome');
      QA.S.ui.charView = { rate: %d, wiring: 'unbalanced' };
      return { page: page, welcome: welcome, results: QA.charReadoutSheet() };""" % (json.dumps(char), pre, rate), ctl.state(), {})


def _rows(h):
    return re.findall(r'<li class="char-shared">(.*?)</li>', h, re.S)


def test_the_card_shows_each_rate_s_line_and_the_results_each_range(app, runs):  # noqa: F811
    c, ctl, tmp = app
    assert json.loads(json.dumps(ctl.characterisation()))["sharedNoise"] == {} or ctl.qa is not None
    c.connect(demo=True)
    serial = ctl.qa.info.serial

    def own(r, f=None):
        # a record holding its own rate's noise alone, so that each rate's is its own here
        mine = lambda d: {k: v for k, v in d.items() if k.endswith(f"|{r}")}    # noqa: E731
        fig = _full(rate=r)
        fig["noiseDbv"] = mine(fig["noiseDbv"])
        return fig if f is None else dict(fig, sharedNoise=mine(runs[f]["byRate"][str(r)]["sharedNoise"]))
    CH.keep(ctl.store, 48000, "unbalanced", own(48000), unit=serial)                       # one from before
    CH.keep(ctl.store, 96000, "unbalanced", own(96000, -0.1), unit=serial)
    CH.keep(ctl.store, 192000, "unbalanced", own(192000, 0.0), unit=serial)
    char = json.loads(json.dumps(ctl.characterisation()))
    by = char["sharedNoise"]["unbalanced"]
    # each rate from its own record; the other wiring has none
    assert by["48000"] == {"state": "notMeasured", "words": OLD, "notes": []}
    assert (by["96000"]["state"], by["192000"]["state"]) == ("measured", "under")
    assert char["sharedNoise"]["balanced"] == {str(r): None for r in RATES}
    got = _shown(tmp, ctl, char)
    for where in ("page", "welcome"):
        rows = _rows(got[where])
        assert len(rows) == 1
        t = _text(rows[0])
        assert t.startswith("Correlated input noise") and 'data-topic="char_shared"' in rows[0]
        assert "In percent of their noise power (+: same polarity, −: opposite polarity)." in t
        assert t.count("Noise common to both inputs, so cross-correlation cannot remove it.") == 1
        for r in RATES:
            assert f"{r // 1000} kHz {by[str(r)]['words']}" in t.replace(" ", " "), t
        assert "noise power" not in " ".join(x["words"] for x in by.values())          # (figures, not prose: said once, above them)
        for verdict in ("passed", "failed", "limit", "within", "healthy", "not judged"):
            assert verdict not in t
    assert serial not in got["page"] and serial not in got["results"]
    # the results: a row per range, the figure signed, its level, the mains lines apart
    table = re.search(r'data-name="Correlated input noise">(.*?)</div></div>', got["results"], re.S).group(1)
    assert "Range Correlated Below the noise Level Mains lines Mains level" in _text(table)
    cells = char["readouts"]["96000"]["sharedNoise"]["byRate"]["96000"]["rows"]
    assert [x["range"] for x in cells] == list(C.RANGES_DBV)
    for x in cells:
        assert x["noise"]["share"].startswith("−") and all(x["noise"][k] in html.unescape(table) for k in ("share", "below", "level"))
        assert x["mains"] is None
    # with Show descriptions off the line goes, the figures stay
    off = _rows(_shown(tmp, ctl, char, "QA.S.ui.why = false;")["page"])[0]
    assert "cannot remove it" not in off and by["96000"]["words"].split(" ")[0] in _text(off)
    # a note (a line left out, a range with no figure) stands under its rate's figures
    char["sharedNoise"]["unbalanced"]["96000"]["notes"] = ["Excluded: a line at 8.00 kHz common to both inputs, −123 dBV (all ranges)"]
    row = _rows(_shown(tmp, ctl, char)["page"])[0]
    assert row.count('class="char-shared-note"') == 1 and "8.00 kHz common to both inputs, −123 dBV (all ranges)" in _text(row).replace("\u00a0", " ")
    # a record from before says so in its results too
    assert OLD in _text(_shown(tmp, ctl, char, rate=48000)["results"])


def test_the_results_show_the_rate_chosen_with_its_causes_where_every_range_overloaded(tmp_path):
    """Every range overloaded at 48 kHz: that rate has no noise of its own, and its table fell back to another rate's. It
    shows its own rows, each with its cause; the other rates' tables their own."""
    noise = {k: v for k, v in _full()["noiseDbv"].items() if not k.endswith("|48000")}
    at = {f"{r}|{f}": {"notMeasured": "overloaded", "channel": None} if f == 48000 else _entry(0.05) for r in C.RANGES_DBV for f in RATES}
    fig = _full(rate=48000, sharedNoise=at)
    fig["noiseDbv"] = noise
    ro = json.loads(json.dumps(CH.readout(fig)))
    assert set(ro["sharedNoise"]["byRate"]) == {str(r) for r in RATES}
    got = {r: _text(window_js(tmp_path, NAMES + "QA.S.char = {}; return { h: QA.charReadoutHtml(%s, %d, [48000, 96000, 192000]) };"
                              % (json.dumps(ro), r), {}, {})["h"]) for r in (48000, 96000)}
    mine = {r: h[h.index("Correlated input noise"):h.index("Distortion, clip points")] for r, h in got.items()}
    assert "48 kHz, 20 Hz to 20 kHz" in mine[48000].replace(" ", " ") and "+5.0" not in mine[48000]
    assert mine[48000].count("Not measured: an input overloaded with the inputs shorted. Check the shorting caps") == len(C.RANGES_DBV)
    assert "96 kHz, 20 Hz to 20 kHz" in mine[96000].replace(" ", " ") and mine[96000].count("+5.0 ± 0.6 %") == len(C.RANGES_DBV)


def test_the_results_name_a_line_left_out(tmp_path):
    e = _entry(lines=[_line(8000.3, -123.2)], late=0.3)
    fig = _record([e] * 8)
    line = CH.shared_line(fig, 48000)
    ro = json.loads(json.dumps(CH.readout(fig)))
    got = window_js(tmp_path, NAMES + "QA.S.char = {}; return { h: QA.charReadoutHtml(%s, 48000, [48000]) };" % json.dumps(ro), {}, {})
    assert len(line["notes"]) == 2
    text = _text(got["h"]).replace(" ", " ")
    assert all(n in text for n in line["notes"])


def test_the_help_says_what_it_is_why_it_matters_and_what_it_does_not_cover():
    t = json.loads((Path(CH.__file__).parent / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["char_shared"]
    text = " ".join(t["paras"])
    assert t["title"] == CH.SHARED_NAME == "Correlated input noise"
    for part in ("geometric mean of the two inputs’ noise powers", "removes only the noise that is not correlated", "opposite polarity is subtracted",
                 "polarity differs from one frequency to another, the two parts cancel", "one standard deviation", "at least 99 of 100 simulated recordings", "“Excluded”", "“In quadrature”",
                 "no limit", "current noise", "hum picked up by the cables"):
        assert part in text, part
    assert "the most it can be" not in text and "99.8" not in text and "99.7" not in text
