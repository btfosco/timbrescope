"""The eight checks on every DSD profile and the stream's cross-checks [design 5.5; design T28].

Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying
why, when no C compiler can build the compiled loop. The quick forms run here; the full forms filled PROFILE_CHECKS
offline (scripts/dac_profiles/profile_checks.py), and the quick forms are held to the same words on the DSD64
profiles.

Where the expected figures come from: the published seventh-order referee and its 328-bit cycle on silence
[Lipshitz & Vanderkooy 2001, p. 4] (8604.9 Hz, [design Appendix B]), broken by 0.0013 step of dither [Lipshitz &
Vanderkooy 2001, p. 5]; Reiss's referee bounded at a DC of 0.7 [Reiss 2008, Fig. 18, p. 61]; the idle tone at
(1 - u) times half the rate for a DC u, and its harmonics [Vanderkooy & Lipshitz I §6, p. 5], which fold to multiples
of u times half the rate (worked out here); the quarter step of dither that idle
patterns need in fourth- and fifth-order loops [Norsworthy & Rich 1993, §X]; the linear model's ceiling of
[design Appendix B]. The checks themselves, their thresholds and the planted faults are the program's own
[design 5.5]."""
import dataclasses
import json
import re
import math
from fractions import Fraction

import numpy as np
import pytest

from conftest import need_native

from dac.checkvalues import B
from dac.dsd import checks as C
from dac.dsd import profiles as P
from dac.dsd.reference import ChainLoop, Dither
from dac.dsd.referees import FIFTH_ORDER_FF, SEVENTH_ORDER
from dac.model import WORDS
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
DSD64_PROFILES = [("quiet", 2822400), ("high-level", 2822400), ("quiet", 3072000), ("high-level", 3072000)]


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield folder
        N.reset()


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    # whatever a test touches, nothing is built outside a temporary folder
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


@pytest.fixture(scope="module")
def quick(native):
    """run_all's quick form on every DSD64 profile, once for the module."""
    return {key: C.run_all(key, quick=True) for key in DSD64_PROFILES}


# --- every check, quick, on the DSD64 profiles -----------------------------------------------------------------------

def test_quick_forms_of_every_check_on_the_dsd64_profiles(quick):
    for key, res in quick.items():
        assert [o.key for o in res["outcomes"]] == list(C.KEYS)
        for o in res["outcomes"]:
            assert o.word in WORDS and o.word != "passed", (key, o.key, o.word)
            assert o.detail and "passed" not in o.detail.lower()
        assert res["word"] == C.worst([o.word for o in res["outcomes"]])
        # the result is JSON as it stands (no NaN, no numpy types)
        json.dumps(C.to_json(res), allow_nan=False)
        # the quick forms give the words the full offline run recorded. Two can see less: check 3's quick sweep has 4
        # levels of the full 64 and may miss a rise between levels it skips, and check 1's quick runs are 2^15 bits,
        # shorter than where a cycle can start (DC 0.7 on the quiet loop: from sample 35,473). What the quick form
        # finds, the full one found too.
        full = C.PROFILE_CHECKS[key]
        for k, w in res["words"].items():
            if k in ("1", "3"):
                assert w == full[k] or (w == "confirmed" and full[k] != "confirmed"), (key, k, w, full[k])
            else:
                assert w == full[k], (key, k, w, full[k])


def test_outcome_words_are_the_models_and_never_passed():
    with pytest.raises(ValueError):
        C.Outcome("1", "x", "passed", "")
    o = C.Outcome("8", C.NAMES["8"], "confirmed", "fine", {"a": np.float64(1.0), "b": float("nan")})
    assert o.check().word == "confirmed"
    assert o.to_json()["figures"] == {"a": 1.0, "b": None}
    assert C.worst(["confirmed", "cannot tell", "confirmed"]) == "cannot tell"
    assert C.worst(["cannot tell", "failed"]) == "failed"


# --- the published referees -------------------------------------------------------------------------------------------

def test_seventh_order_limit_cycle_on_silence_caught_by_check1(native):
    ref = C.referee(SEVENTH_ORDER, DSD64, name="seventh-order referee")
    o = C.check1_no_repetition(ref, dcs=[0.0], samples=16000)
    assert o.word == "failed"
    row = o.figures["dcs"][0]
    assert row["repetition"]["period"] == 328
    assert abs(row["combHz"] - B["dsd"]["cycle328_hz"]) < 0.05           # 8604.9 Hz, 2822400 / 328
    assert row["gapEmpty"] and row["referenceSameBits"]
    assert "328-bit cycle" in o.detail
    # 0.0013 step of dither breaks it [Lipshitz & Vanderkooy 2001, p. 5]: nothing repeats and the gap fills (a dither
    # peak larger than the empty gap breaks a cycle [Vanderkooy & Lipshitz I §9, p. 10])
    d = C.referee(SEVENTH_ORDER, DSD64, dither=Dither(0.0013, 1))
    od = C.check1_no_repetition(d, dcs=[0.0], samples=16000)
    assert od.word == "confirmed"
    assert od.figures["dcs"][0]["repetition"] is None and not od.figures["dcs"][0]["gapEmpty"]


def test_check1_runs_every_fixed_dc_and_lists_every_period(native):
    for key in P.PROFILES:
        vals = C.dc_values(key)
        assert all(v in vals for v in (0.0, 0.5, 0.6, 0.7)), key
    # the seventh-order referee's cycle on silence [Lipshitz & Vanderkooy 2001, p. 4], its every period listed (one:
    # 328, not its multiples)
    ref = C.referee(SEVENTH_ORDER, DSD64, name="seventh-order referee")
    o = C.check1_no_repetition(ref, dcs=[0.0], samples=16000)
    assert [r["period"] for r in o.figures["dcs"][0]["periods"]] == [328]
    # a DC above a profile's highest level is run all the same and said so: here the referee bounded at -6 dB SA-CD
    # (0.25 of full modulation) at DC 0.5, and silence beside it
    low = C.referee(SEVENTH_ORDER, DSD64, highest_db_sacd=-6.0, dither=Dither(0.0013, 1))
    o = C.check1_no_repetition(low, dcs=[0.0, 0.5], samples=1 << 15)
    rows = {r["dc"]: r for r in o.figures["dcs"]}
    assert rows[0.5]["aboveHighest"] and not rows[0.0]["aboveHighest"]
    assert o.figures["aboveHighest"] == [0.5]
    assert "above the profile's highest level" in o.detail
    assert o.word in ("confirmed", "cannot tell")


def test_reiss_referee_at_dc_1_1_caught_by_the_counts_as_unstable(native):
    ref = C.referee(FIFTH_ORDER_FF, DSD64, name="fifth-order referee")
    o = C.check7_counts(ref, dc=1.1, samples=200000)
    assert o.word == "failed" and "grew steadily" in o.detail
    assert o.figures["growth"]["growth"] and o.figures["maxState"] > 1e12
    # bounded at 0.7 [Reiss 2008, Fig. 18, p. 61]: no growth; with no measured largest state the watch cannot be judged
    ok = C.check7_counts(ref, dc=0.7, samples=200000)
    assert not ok.figures["growth"]["growth"]
    assert ok.word == "cannot tell"


def test_check7_watch_catches_a_state_past_four_times_the_largest(native):
    p = P.profile("high-level", DSD64)
    good = C.check7_counts(p, True)
    assert good.word == "confirmed" and good.figures["watchOk"]
    assert good.figures["stateOverBase"] < C._T.MOD_STATE_WATCH_TIMES
    # plant a profile whose measured largest state is a tenth of the truth: the same run now passes the watch
    low = dataclasses.replace(p, max_state=p.max_state / 10.0)
    bad = C.check7_counts(low, True)
    assert bad.word == "failed" and bad.figures["watchOk"] is False and "watch" in bad.detail


def test_check7_runs_ten_seconds_at_every_rate(monkeypatch):
    # the long run is as long as the profiles' highest levels were measured over, at DSD256 too
    for key, p in P.PROFILES.items():
        n = C.long_run_samples(p.rate)
        assert n == round(P.RUN_S * p.rate), key
        assert (n <= C.LONG_RUN_MAX_SAMPLES) == (p.rate <= 12288000), key     # above DSD256 it goes in pieces
    assert C._PC.PIECE_SAMPLES <= C.LONG_RUN_MAX_SAMPLES                      # ... none of them longer than is held
    assert C.CHECK7_SECONDS == P.RUN_S
    # and check 7 itself, called as a profile's record calls it, hands the modulator that many samples at every rate
    # (the spy stops the run once it has seen the input's length; a DC keeps the input cheap to make)

    class Seen(Exception):
        pass
    lengths = []

    def spy(x, loop, d):
        assert x.size <= C.LONG_RUN_MAX_SAMPLES
        lengths.append(int(x.size))
        raise Seen

    def spy_pieces(source, n, loop, d, *, keep_bits, piece):
        assert n > C.LONG_RUN_MAX_SAMPLES >= piece and not keep_bits
        assert source(n - 5, n).size == 5                       # (the input's last samples can be asked for)
        lengths.append(int(n))
        raise Seen

    def length(key, quick=False):
        try:                        # the exception's frame holds the input: it is let go before the next rate
            C.check7_counts(P.PROFILES[key], quick, dc=0.5)
        except Seen:
            return lengths[-1]
        raise AssertionError("check 7 never reached the modulator")
    monkeypatch.setattr(C, "modulate", spy)
    monkeypatch.setattr(C._PC, "modulate", spy_pieces)
    rates = {}
    for key, p in P.PROFILES.items():
        rates.setdefault(p.rate, key)
    assert len(rates) == 10
    for rate, key in sorted(rates.items()):
        assert length(key) == round(P.RUN_S * rate), (key, lengths[-1])
    assert length(rates[2822400], True) == C.QUICK["samples7"]


def test_steady_growth_reads_rising_segments_only():
    assert C.steady_growth(np.ones(64))["growth"] is False
    assert C.steady_growth(np.exp(np.linspace(0, 5, 64)))["growth"] is True
    rng = np.random.default_rng(3)
    assert C.steady_growth(1.0 + 0.1 * rng.random(64))["growth"] is False
    assert C.steady_growth(np.ones(4)) is None


# --- check 2: the idle tone [design 5.5; Vanderkooy & Lipshitz I §6, p. 5] -------------------------------------------

def test_idle_lines_of_a_quarter():
    fs = float(DSD64)
    got = C.idle_lines(0.25, fs)
    for f in (0.125 * fs, 0.25 * fs, 0.375 * fs, 0.5 * fs):
        assert any(abs(g - f) < 1e-6 for g in got), f
    # in band for a small input: multiples of the input times half the rate (1378.125 Hz for 2^-10)
    small = C.idle_lines(1.0 / 1024, fs)
    assert any(abs(g - fs / 2048) < 1e-6 for g in small)


def test_check2_places_the_idle_lines_of_dc_quarter_within_one_bin(native, monkeypatch):
    p = P.profile("quiet", DSD64)
    o = C.check2_idle_tone(p, True, dcs=[0.25])
    assert o.word == "confirmed"
    seen = [r for r in o.figures["lines"] if r["seen"]]
    assert seen and all(abs(r["offsetBins"]) <= 1 for r in seen)
    assert any(abs(r["predictedHz"] - 0.375 * DSD64) < seen[0]["binHz"] for r in seen)   # the line near half the rate
    assert o.figures["nearHalfRate"][0]["seen"]
    assert all(r["dbSacd"] is not None for r in seen)                                     # its size is recorded
    # plant a wrong prediction, three bins off everywhere: the lines found are then away from it
    bin_hz = seen[0]["binHz"]
    true = C.idle_lines
    monkeypatch.setattr(C, "idle_lines", lambda dc, rate: [f + 3 * bin_hz for f in true(dc, rate)])
    assert C.check2_idle_tone(p, True, dcs=[0.25]).word == "failed"


def test_check2_searches_the_whole_spectrum(native, monkeypatch):
    # every predicted frequency right but the one near half the rate, moved 20 bins: the real line there is found
    # away from every prediction (a search only round each prediction never looked where the line is)
    p = P.profile("quiet", DSD64)
    true = C.idle_lines
    bin_hz = C.check2_idle_tone(p, True, dcs=[0.25]).figures["lines"][0]["binHz"]

    def moved(dc, rate):
        half = (1.0 - abs(dc)) * rate / 2.0
        return [f + 20 * bin_hz if abs(f - half) < 1.0 else f for f in true(dc, rate)]
    monkeypatch.setattr(C, "idle_lines", moved)
    o = C.check2_idle_tone(p, True, dcs=[0.25])
    assert o.word == "failed" and "away from every predicted" in o.detail
    # a wrong theory, multiples of the DC times the rate unfolded, is caught the same way
    monkeypatch.setattr(C, "idle_lines", lambda dc, rate: [m * abs(dc) * rate for m in range(1, 9)])
    assert C.check2_idle_tone(p, True, dcs=[0.25]).word == "failed"
    # the line near half the rate is always there: when nothing is seen, its place can't be confirmed
    monkeypatch.setattr(C, "idle_lines", true)
    monkeypatch.setattr(C, "seen_ratio", lambda *a, **k: 1e30)
    o = C.check2_idle_tone(p, True, dcs=[0.25])
    assert o.word == "cannot tell" and not o.figures["nearHalfRate"][0]["seen"]


def test_idle_lines_lists_every_multiple_of_a_dyadic_dc():
    fs = float(DSD64)
    # 1/1024: every multiple of the rate over 2048 up to half the rate, the in-band 9th multiple included
    got = C.idle_lines(1.0 / 1024, fs)
    assert len(got) == 1025
    assert any(abs(g - 9 * fs / 2048) < 1e-6 for g in got)


# --- cross-checks ----------------------------------------------------------------------------------------------------

def test_stream_mean_equals_the_dc_asked_over_2_20_samples(quick, native):
    for key in DSD64_PROFILES:
        cross = next(o for o in quick[key]["outcomes"] if o.key == "cross")
        rows = cross.figures["mean"]["dcs"]
        assert len(rows) >= 6
        for r in rows:
            assert r["samples"] == 1 << 20
            if not r["aboveHighest"]:          # a DC above the highest level is reported, its word cannot tell
                assert abs(r["meanDc"] - r["dc"]) <= 1e-4, (key, r)
        assert {0.5, 0.6, 0.7} <= {r["dc"] for r in rows}
    # plant an input gain off by a part in a thousand: the mean no longer equals the DC asked
    p = P.profile("high-level", DSD64)
    bent = dataclasses.replace(p, loop=dataclasses.replace(p.loop, b0=0.999))
    bad = C.cross_checks(bent, True, dcs=[0.5])
    assert bad.figures["mean"]["word"] == "failed" and bad.word == "failed"


def test_no_in_band_snr_above_the_linear_ceiling(quick, native, monkeypatch):
    for key in DSD64_PROFILES:
        cross = next(o for o in quick[key]["outcomes"] if o.key == "cross")
        ce = cross.figures["ceiling"]
        assert ce["word"] == "confirmed"
        for r in ce["levels"]:
            assert r["snrDb"] < r["ceilingDb"]
        # the model of the in-band noise is read at every level, with the source's own eq. 16 beside it (Harpe, Reefman
    # and Janssen, AES paper 5845, 2003, §3.1; no key)
        assert all(r["differenceDb"] is not None and r["sourceEq16DbSacd"] is not None
                   for r in cross.figures["model"]["levels"])
    # [design Appendix B]'s ceiling for a fifth-order differencer at DSD64 is what the check reads
    assert abs(C._N.linear_ceiling_db(5, DSD64, 20000.0) - B["linear_ceiling_5th_dsd64_db"]["20k"]) < 0.05
    # plant a reference under the stream's figure: it is reported as above it, and since the pure differencing
    # shaper's figure is a reference and not a bound on every loop of the order, that alone is not a failure
    monkeypatch.setattr(C._N, "linear_ceiling_db", lambda order, rate, band, amp=1.0: 50.0)
    bad = C.cross_checks(P.profile("high-level", DSD64), True, dcs=[0.5])
    assert bad.figures["ceiling"]["word"] == "cannot tell"
    assert not all(r["under"] for r in bad.figures["ceiling"]["levels"]) and "above it" in bad.detail


def test_noise_model_matches_a_sound_loop_and_catches_a_bent_one(native, monkeypatch):
    # a profile with a quarter step of dither: at every level the model's in-band noise is within its tolerance of
    # the stream's, and the stream's noise is shaped as the loop's
    p = P.profile("high-level", 5644800)
    good = C.cross_checks(p, True, dcs=[0.5])
    rows = good.figures["model"]["levels"]
    assert [r["levelDbSacd"] for r in rows] == [-60.0, 0.0, p.highest_db_sacd]
    for r in rows:
        assert abs(r["differenceDb"]) <= C.NOISE_MODEL_TOL_DB and r["fitRmsDb"] <= C.NOISE_FIT_TOL_DB, r
        assert 1.0 < r["quantiserGain"] < 10.0
    assert good.figures["model"]["word"] == "confirmed"
    # plant a stream from a loop whose first resonator is half the declared one: the model, read from the declared
    # loop, no longer matches
    real = C.modulate
    lp = p.loop
    bent = dataclasses.replace(lp, g=tuple(v * 0.5 if i == 1 else v for i, v in enumerate(lp.g)))
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: real(x, bent, d))
    bad = C.cross_checks(p, True, dcs=[0.5])
    assert bad.figures["model"]["word"] == "failed" and bad.word == "failed"
    # and a middle feed-forward coefficient 10 % off
    bent2 = dataclasses.replace(lp, c=tuple(v * 0.9 if i == 2 else v for i, v in enumerate(lp.c)))
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: real(x, bent2, d))
    assert C.cross_checks(p, True, dcs=[0.5]).figures["model"]["word"] == "failed"


# --- the other checks' planted faults ---------------------------------------------------------------------------------

def test_check4_holds_the_noise_to_the_stated_snr(native):
    p = P.profile("high-level", DSD64)
    off = dataclasses.replace(p, snr_db=p.snr_db + 5.0)
    o = C.check4_noise_vs_level(off, True)
    assert o.word == "failed" and abs(o.figures["snrDifferenceDb"] + 5.0) < 1.0
    keys = [s.key for s in o.series]
    assert "dsdNoiseSpectrum0" in keys and "dsdNoiseSpectrum-100" in keys and "dsdNoiseVsLevel" in keys
    ref = C.referee(FIFTH_ORDER_FF, DSD64)
    assert C.check4_noise_vs_level(ref, True, levels=[0.0]).word == "cannot tell"


def test_check3_finds_low_level_harmonics_and_lines_at_fractions(native):
    # Planted: the quiet DSD64 loop with a tenth of a step of dither, set here whatever the profile's own: odd
    # harmonics of a low tone (the idle tone swept by the signal) stand at about -130 dB SA-CD at -42 dB SA-CD, over
    # what they are at -21 dB SA-CD
    p = dataclasses.replace(P.profile("quiet", DSD64), dither=Dither(0.1, 1))
    o = C.check3_level_sweep(p, True)
    assert o.word == "failed"
    assert any(r["h"] == 3 and r["atDbSacd"] == -42.0 and r["higherDbSacd"] == -21.0 for r in o.figures["rises"])
    # with a quarter step of dither [Norsworthy & Rich 1993, §X] they are gone
    d = dataclasses.replace(p, dither=Dither(0.25, 1))
    assert C.check3_level_sweep(d, True).word == "confirmed"
    # an undithered second-order loop locks into patterns longer than the tone's period: lines at fractions of it
    second = C.referee(ChainLoop(c=(1.0, 0.5)), DSD64, name="second order")
    o2 = C.check3_level_sweep(second, True)
    assert o2.word == "failed" and o2.figures["fractionLinesCount"] > 0
    assert all(0.0 < f["ratio"] and f["ofTone"] for f in o2.figures["fractionLines"])


def test_check3_finds_lines_between_bins_from_patterns_of_any_length():
    # whole periods of a tone (32 samples a period, 64 periods), a line at j/P of its frequency and a floor of noise:
    # a pattern of 3, 5, 6 or 12 periods puts its line between the record's bins, one of 16 on them; each is found
    # at its height and named by its fraction
    fo, u, periods = 44100.0, 32, 64
    n = u * periods
    t = np.arange(n)
    rng = np.random.default_rng(7)
    sigma = 1e-7
    for P_, j in ((3, 1), (5, 2), (6, 1), (12, 5), (16, 3)):
        noise = sigma * rng.standard_normal(n)
        # a line 25 dB over the floor's power per bin (sigma^2 / (n/2) per bin of this one-sided spectrum)
        a = math.sqrt(2.0 * 10 ** 2.5 * sigma ** 2 * 2.0 / n)
        rec = 0.5 * np.sin(2 * np.pi * t / u) + a * np.sin(2 * np.pi * t * j / (P_ * u) + 0.3) + noise
        got = C._fraction_lines(rec, fo, periods, 1000, C.CHECK3_REPEAT)["fractionLines"]
        assert len(got) == 1, (P_, j, got)
        assert abs(got[0]["ratio"] - j / P_) < 0.15 / periods, (P_, got)
        assert got[0]["ofTone"] == str(Fraction(j, P_)), (P_, got)
        assert got[0]["overFloorDb"] > 15.0
    # a tone and noise alone: nothing
    clean = 0.5 * np.sin(2 * np.pi * t / u) + sigma * rng.standard_normal(n)
    assert C._fraction_lines(clean, fo, periods, 1000, C.CHECK3_REPEAT)["fractionLines"] == []


def test_check8_refuses_a_loop_without_its_dc_zero():
    assert C.check8_acceptance(C.referee(SEVENTH_ORDER, DSD64)).word == "confirmed"
    bent = dataclasses.replace(SEVENTH_ORDER, gain=SEVENTH_ORDER.gain * 1.01)
    o = C.check8_acceptance(C.referee(bent, DSD64))
    assert o.word == "failed" and o.figures["dcZero"] is False


def test_check5_catches_the_undithered_referees_cycle_in_the_error(native):
    # on silence the seventh-order referee undithered falls into its 328-bit cycle (from about 12,000 samples): the
    # decimated error is then a fixed waveform, its peak-to-peak over RMS far under noise's
    ref = C.referee(SEVENTH_ORDER, DSD64, highest_db_sacd=-6.0)
    o = C.check5_error_waveform(ref, True)
    assert o.word == "failed"
    silence = o.figures["inputs"][0]
    assert silence["levelDbSacd"] is None
    assert silence["ppOverRmsDb"] < silence["gaussianDb"] - C.PP_TOL_DB
    # with 0.0013 step of dither the cycle is broken and the error is noise again
    d = C.referee(SEVENTH_ORDER, DSD64, highest_db_sacd=-6.0, dither=Dither(0.0013, 1))
    od = C.check5_error_waveform(d, True)
    assert abs(od.figures["inputs"][0]["ppOverRmsDb"] - od.figures["inputs"][0]["gaussianDb"]) <= C.PP_TOL_DB


def test_check6_shows_an_undithered_first_order_loops_bands(native):
    # a first-order loop undithered is the classic case: held DCs leave bands in its quantiser input (after Angus's
    # diagrams, AES paper 5692, 2002, pp. 12-13; no key)
    first = C.referee(ChainLoop(c=(1.0,)), DSD64, name="first order")
    o = C.check6_quantiser_vs_dc(first, True)
    assert o.word == "failed"
    assert sum(s["empty"] for s in o.figures["slices"]) >= 4
    good = C.check6_quantiser_vs_dc(P.profile("quiet", DSD64), True)
    assert good.word == "confirmed" and not any(s["empty"] for s in good.figures["slices"])


def test_seen_ratio_allows_for_tests_and_averages():
    one = C.seen_ratio(1.0, 1000)
    assert one > -math.log(C.FALSE_ALARM / 1000)                  # the floor's own doubt on top
    assert C.seen_ratio(1.0, 10000) > one                          # more tests, higher bar
    assert C.seen_ratio(100.0, 1000) < 2.0                         # averaged spectra: a low bar
    assert C.seen_ratio(1e9, 10) >= 10 ** (C.LINE_MIN_DB / 10)


# --- the profiles' own record ----------------------------------------------------------------------------------------

def test_profile_checks_list_every_profile_and_every_check():
    assert C.PROFILE_CHECKS_DATE
    assert set(C.PROFILE_CHECKS) == set(P.PROFILES)
    for key, words in C.PROFILE_CHECKS.items():
        assert list(words) == list(C.KEYS), key
        for k, w in words.items():
            assert w in WORDS and w != "passed"
            if w != "confirmed":
                assert (key, k) in C.PROFILE_FINDINGS, (key, k, w)   # every word but confirmed is explained
    for (key, k), why in C.PROFILE_FINDINGS.items():
        assert C.PROFILE_CHECKS[key][k] != "confirmed" and why
    # [design T28]: a profile passes the eight checks with its dither as set. The open items (PROFILE_CHECKS_HOW), each
    # by its profile, its check and its word, so that a change of a dither, a filter or a check has to bring this test,
    # and the record, with it. Up to DSD256 every profile with a quarter step of dither or more [Norsworthy & Rich 1993,
    # §X] passes them all, and the open ones are three DSD64 loops under it; above DSD256 check 2 sees the idle tone
    # nowhere, and check 5 has one record over its limit
    above = [(n, r) for r in (22579200, 24576000, 45158400, 49152000) for n in P.NAMES]
    want = {("quiet", 2822400): {"1": "cannot tell", "3": "failed", "cross": "failed"},
            ("quiet", 3072000): {"1": "cannot tell", "3": "failed", "cross": "failed"},
            ("high-level", 2822400): {"3": "failed", "cross": "failed"}, **{key: {"2": "cannot tell"} for key in above}}
    want[("high-level", 45158400)] = {"2": "cannot tell", "5": "failed"}
    assert {key: {k: w for k, w in words.items() if w != "confirmed"} for key, words in C.PROFILE_CHECKS.items()
            if any(w != "confirmed" for w in words.values())} == want
    assert all(P.PROFILES[key].dither.pp < 0.25 for key in want if key not in above)
    assert all(P.PROFILES[key].dither.pp == 0.25 for key in above)


def test_what_a_profile_says_of_its_own_measurement_is_its_own():
    """When it was measured, and where its highest level comes from: a margin under the lowest level that failed only
    where one did. The checks' record names which profiles it ran on when, and check 6's longer records."""
    for (name, rate), p in P.PROFILES.items():
        new = rate > 12288000
        assert p.measured.startswith(f"Measured {'31 December' if new else '24 November'} 2026 by "), (name, rate)
        assert ("under the lowest at which any run was void" in p.measured) == (p.first_fail_db is not None), (name, rate)
        assert ("no run was void (an early integrator clipped) at any level tried, up to +3.60 dB SA-CD, so the highest level is "
                "the format's own, +3.10 dB SA-CD" in p.measured) == (p.first_fail_db is None), (name, rate)
        assert p.first_fail_db is None or not new
    how = C.PROFILE_CHECKS_HOW
    assert "every profile, one process" not in how and "on every profile, gives" not in how
    assert "The twelve profiles to DSD256: first on 23 November" in how and len([r for _, r in P.PROFILES if r <= 12288000]) == 12
    assert "check 6 on records twice as many samples long at DSD512 and four times at DSD1024" in how
    base = C.check6_samples(11289600)
    assert [C.check6_samples(r) for r in (22579200, 45158400)] == [tuple(k * n for n in base) for k in (2, 4)]


def test_the_help_topic_says_what_is_open_as_the_record_has_it():
    """The topic of the DSD profiles' own checks names the open items: its figures are the record's."""
    from dac import names as NM
    text = " ".join(NM.check_topics()["check_dsdprofile"]["paras"])
    assert "The checks are not repeated in a run" in text
    found = C.PROFILE_FINDINGS
    low, high = found[(("quiet", 2822400), "3")], found[(("high-level", 2822400), "3")]
    assert "up to −130 dB SA-CD" in low and "up to −110 dB SA-CD" in high
    assert "up to −130 dB SA-CD with Low noise and −110 dB SA-CD with High level" in text
    five = found[(("high-level", 45158400), "5")]
    said = re.search(r"departs from its expected value by up to (\S+), and the limit is (\d\.\d+)\.", text).groups()
    got = re.search(r"off noise's by up to (\S+), at lag \d+ \(limit (\d\.\d+)\)", five).groups()
    assert said == got
    assert five.endswith(C.PROFILE_FINDINGS_MORE[(("high-level", 45158400), "5")]) and "about 7 of 1000 records" in text
    assert round(1000 * C.CHECK5_NOISE_OVER) == 7
