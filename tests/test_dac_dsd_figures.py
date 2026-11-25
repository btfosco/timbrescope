"""A DSD stream's own figures: the decimator, the format's meters, the in-band and above-band figures, and the two
synchronous averages [design 5.4, 5.5, 9.2; design T16; design Appendix B DSD levels].

Where the expected figures come from: the DSD modulation level over 28 bits and its limit of 20/28, +3.10 dB SA-CD
[SA-CD Part 2 D.3.1]; 0 dB SA-CD a sine at half the full modulation [SA-CD Part 2 D.2], so full modulation is
+6.02 dB SA-CD and a +-1 stream +9.03 dB ([design Appendix B]); the 50 kHz low-pass of 30 dB per octave and the
L-Level limit of +1.51 dB SA-CD [SA-CD Part 2 D.1, D.3.2]; the idle lines of a 1-bit loop at (1 + u) times half the
rate, folded [Vanderkooy & Lipshitz I §6, p. 5]; the published seventh-order loop [Lipshitz & Vanderkooy 2001, p. 4].
The decimator and the two synchronous averages are the program's own [design 5.5]; their expected figures are worked
out here from the planted streams (square waves, first-order loops, white noise)."""
import math

import numpy as np
import pytest

from dac import spectra as S
from dac import thresholds as T
from dac.checkvalues import B
from dac.dsd import figures as F
from dac.dsd.referees import SEVENTH_ORDER, SEVENTH_ORDER_0DB_SACD_AMP
from dac.dsd.reference import run
from dac.levels import sacd_db

DSD64 = 2822400
DSD128_48 = 6144000


def _alternating(n):
    return (np.arange(n) % 2).astype(np.uint8)


def _run_of_ones(ones):
    # a balanced stream (alternating bits, 14 ones in any 28) with one run of `ones` ones fenced by four zeros
    # either side, so no 28-bit window holds more ones than the run
    return np.concatenate([_alternating(1000), np.zeros(4, np.uint8), np.ones(ones, np.uint8),
                           np.zeros(4, np.uint8), _alternating(1000)])


def _first_order(u, n):
    # a first-order 1-bit loop fed the DC u (fraction of full modulation): its idle lines are known [design 5.5;
    # Vanderkooy & Lipshitz I §6, p. 5]
    s, out = 0.0, np.empty(n, np.uint8)
    for i in range(n):
        y = 1 if s >= 0.0 else 0
        out[i] = y
        s += u - (2 * y - 1)
    return out


def _fit(y, t, f):
    a = np.c_[np.cos(2 * np.pi * f * t), np.sin(2 * np.pi * f * t), np.ones_like(t)]
    c = np.linalg.lstsq(a, y, rcond=None)[0]
    return float(np.hypot(c[0], c[1]))


# --- the format's meters [SA-CD Part 2 D.3; design Appendix B] -------------------------------------------------------

def test_24_ones_in_28_is_plus_310_db_sacd():
    peak = F.modulation_peak(_run_of_ones(24))
    # (28 - 2N) / 28 with N = 4 zeros: 20/28, D.3.1's limit, +3.10 dB SA-CD [SA-CD Part 2 D.3.1]
    assert peak == pytest.approx(20 / 28, abs=1e-12)
    assert sacd_db(peak) == pytest.approx(B["dsd"]["plus310_sacd_db"], abs=0.01)
    assert peak <= T.DSD_MOD_LIMIT + 1e-12
    # zeros count as ones do: 24 zeros in 28 is the same modulation, negative
    assert F.modulation_peak(1 - _run_of_ones(24)) == pytest.approx(20 / 28, abs=1e-12)


def test_25_ones_in_28_is_over_the_limit():
    bits = _run_of_ones(25)
    peak = F.modulation_peak(bits)
    assert peak == pytest.approx(22 / 28, abs=1e-12)
    assert peak > T.DSD_MOD_LIMIT
    figs = F.stream_figures(np.tile(bits, 64), DSD64)
    assert figs["limitsOk"]["peakModulation"] is False
    ok = F.stream_figures(np.tile(_run_of_ones(24), 64), DSD64)
    assert ok["limitsOk"]["peakModulation"] is True


def test_full_modulation_is_plus_602_db_sacd():
    for bits in (np.ones(100, np.uint8), np.zeros(100, np.uint8)):
        assert F.modulation_peak(bits) == 1.0
        assert sacd_db(F.modulation_peak(bits)) == pytest.approx(B["dsd"]["full_mod_sacd_db"], abs=0.01)
    assert F.modulation_peak(_alternating(1000)) == 0.0


def test_a_pm1_stream_carries_903_db_over_a_0_db_sacd_sine():
    rng = np.random.default_rng(7)
    bits = rng.integers(0, 2, 1 << 18).astype(np.uint8)
    sp = F.above_band_spectrum(bits, DSD64)
    total = F.db_sacd(S.band_power(sp, 0.0, DSD64 / 2))
    assert total == pytest.approx(B["dsd"]["pm1_over_0sacd_db"], abs=0.01)
    # a DC at full modulation has the same power, read as a long-term level (the 50 kHz low-pass passes DC)
    assert F.long_term_db(np.ones(DSD64 // 4, np.uint8), DSD64) == pytest.approx(B["dsd"]["pm1_over_0sacd_db"], abs=0.01)


def test_long_term_level_is_a_one_second_running_mean():
    rate = 352800
    t = np.arange(int(2.5 * rate)) / rate
    # the L-Level's limit, +1.51 dB SA-CD, is [SA-CD Part 2 D.3.2]'s; the one-second running mean of power is the
    # program's stand-in for D.3.2's meter (a peak hold of 258 ms then a 64 ms low-pass), not that meter
    amp = 0.5 * 10 ** (2.0 / 20)                       # +2 dB SA-CD, over the +1.51 limit ...
    x = np.where(t < 0.5, amp * np.sin(2 * np.pi * 1000 * t), 0.0)
    lt = F.long_term_db(x, rate)
    assert lt == pytest.approx(2.0 - 10 * math.log10(2.0), abs=0.02)   # ... for half a second: 3.01 dB under in a second
    assert lt <= T.DSD_LONG_TERM_DB
    steady = 0.5 * np.sin(2 * np.pi * 1000 * t)
    assert F.long_term_db(steady, rate) == pytest.approx(0.0, abs=0.01)


def test_sb_lowpass_50k_30db_per_octave():
    # [SA-CD Part 2 D.1]: 50 kHz, 30 dB per octave (a fifth-order Butterworth): -3.01 dB at the corner
    assert float(F.sb_lowpass_db(50000.0)) == pytest.approx(-3.01, abs=0.01)
    assert abs(float(F.sb_lowpass_db(1000.0))) < 1e-6
    assert float(F.sb_lowpass_db(400000.0) - F.sb_lowpass_db(800000.0)) == pytest.approx(30.1, abs=0.1)


# --- [design T16]: a stream at 0 dB SA-CD decimates to half the maximum amplitude [SA-CD Part 2 D.2] -----------------

@pytest.fixture(scope="module")
def seventh_1k():
    n = 1 << 17
    x = SEVENTH_ORDER_0DB_SACD_AMP * np.sin(2 * np.pi * 1000.0 * np.arange(n) / DSD64)
    r = run(x, SEVENTH_ORDER)
    assert r.overloads == 0
    return r.bits


def test_t16_seventh_order_0_db_sacd_decimates_to_half_full_modulation(seventh_1k):
    y = F.decimate(seventh_1k, DSD64, 44100)
    assert len(y) == len(seventh_1k) // 64
    e = F.edge_samples(DSD64, 44100)
    t = np.arange(len(y)) * 64 / DSD64                     # output n is the stream at input n M: no delay
    amp = _fit(y[e:-e], t[e:-e], 1000.0)
    assert 20 * math.log10(amp / 0.5) == pytest.approx(0.0, abs=0.05)
    # and the stream's own figure says 0 dB SA-CD, read on whole periods (14112 samples is 5 cycles) or windowed
    for period, how in ((14112, "exact"), (0, "windowed")):
        f = F.stream_figures(seventh_1k, DSD64, tone_hz=1000.0, period=period)
        assert f["inBand"]["how"] == how
        assert f["toneDbSacd"] == pytest.approx(0.0, abs=0.05)
        assert f["thdnDb"] < -110.0                        # the design's 126 dB class [design 5.5], at 1 kHz in 20 kHz
        assert f["peakModulationDbSacd"] <= B["dsd"]["plus310_sacd_db"] + 0.01


# --- the decimator's rejection and flatness --------------------------------------------------------------------------

@pytest.mark.parametrize("rate,out", [(DSD64, 44100), (DSD128_48, 48000), (DSD64, 176400)])
def test_decimator_rejects_what_folds_into_the_band_by_150_db_and_is_flat(rate, out):
    stages = F.design(rate, out)
    assert all(st.stop_db <= -F.REJECT_DB for st in stages)
    p = F.PASS_SHARE * out
    f = np.linspace(0.0, rate / 2, 600001)
    g, lands = F.response_db(rate, out, f)
    folds = (lands <= p) & (f > p)
    assert folds.sum() > 1000
    assert g[folds].max() <= -150.0
    band = f <= 20000.0
    assert np.abs(g[band]).max() <= 0.001
    # every stop band edge itself, where a stage is at its weakest
    edges = np.array([st.rate_in / 2 - p for st in stages])
    ge, le = F.response_db(rate, out, edges)
    assert np.all(le <= p + 1e-6) and ge.max() <= -150.0


def test_decimator_rejection_on_real_tones():
    # tones of full modulation at frequencies that fold onto 1 kHz at each stage: what reaches 1 kHz is under -150 dB
    n = 1 << 18
    t = np.arange(n) / DSD64
    out = 44100
    folding = [DSD64 / 2 - 1000.0, DSD64 / 4 + 1000.0, DSD64 / 8 - 1000.0, 3 * out - 1000.0, out + 1000.0, out - 1000.0]
    for fz in folding:
        y = F.decimate(np.cos(2 * np.pi * fz * t), DSD64, out)
        e = F.edge_samples(DSD64, out)
        to = np.arange(len(y)) * 64 / DSD64
        assert 20 * math.log10(_fit(y[e:-e], to[e:-e], 1000.0) + 1e-300) <= -150.0, fz
    # and a tone in band passes at its level
    y = F.decimate(np.cos(2 * np.pi * 19000.0 * t), DSD64, out)
    e = F.edge_samples(DSD64, out)
    to = np.arange(len(y)) * 64 / DSD64
    assert abs(20 * math.log10(_fit(y[e:-e], to[e:-e], 19000.0))) <= 0.001


def test_decimator_refuses_what_it_cannot_do():
    with pytest.raises(ValueError):
        F.decimate(np.zeros(1024, np.uint8), DSD64, 44100 * 3)       # not a power of two
    with pytest.raises(ValueError):
        F.decimate(np.zeros(1024, np.uint8), DSD64, 44100, pass_hz=23000.0)
    with pytest.raises(ValueError):
        F.decimate(np.full(1024, 2, np.uint8), DSD64, 44100)        # bits are 0 or 1
    with pytest.raises(ValueError):
        F.decimate(np.zeros((1024, 2), np.uint8), DSD64, 44100)     # one channel


# --- above the band: band powers and lines ---------------------------------------------------------------------------

def test_band_powers_of_a_stream_of_known_spectrum():
    # a square wave of 96 bits (48 ones, 48 zeros): odd harmonics of 29.4 kHz at known powers, from its exact period
    p = 96
    period = np.r_[np.ones(p // 2), np.zeros(p // 2)].astype(np.uint8)
    X = np.fft.rfft(period * 2.0 - 1.0) / p
    pw = 2 * np.abs(X) ** 2
    pw[-1] /= 2                                          # the bin at half the rate is not doubled
    fk = np.arange(len(X)) * DSD64 / p

    def want(lo, hi):
        return 10 * math.log10(np.sum(pw[(fk >= lo) & (fk < hi)]) / 0.125)

    f = F.stream_figures(np.tile(period, (1 << 18) // p), DSD64)
    assert f["bandsDb"]["20-50k"] == pytest.approx(want(20e3, 50e3), abs=0.01)
    assert f["bandsDb"]["50-100k"] == pytest.approx(want(50e3, 100e3), abs=0.01)
    assert f["bandsDb"]["100k-half"] == pytest.approx(want(100e3, DSD64 / 2 + 1), abs=0.01)
    assert f["hf40to100DbSacd"] == pytest.approx(want(40e3, 100e3), abs=0.01)
    assert f["bandsDb"]["20-50k"] == pytest.approx(10 * math.log10(8 / math.pi ** 2 / 0.125), abs=0.05)
    assert f["limitsOk"]["hf40to100"] is False
    assert "D.4" in f["notes"]["hf40to100"]


def test_half_rate_line_of_a_dc_input_at_its_known_frequency():
    # a 1-bit loop fed a DC u has a line at (1 + u) x half the rate, folded: half the rate less u x half the rate
    u = 1 / 64
    bits = _first_order(u, 1 << 18)
    f = F.stream_figures(bits, DSD64)
    want_hz = DSD64 / 2 * (1 - u)
    assert f["halfRateLine"]["hz"] == pytest.approx(want_hz, abs=1.0)
    X = np.fft.rfft(bits * 2.0 - 1.0) / len(bits)        # whole periods: every line on a bin
    k = int(round(want_hz / DSD64 * len(bits)))
    assert f["halfRateLine"]["db"] == pytest.approx(10 * math.log10(2 * abs(X[k]) ** 2 / 0.125), abs=0.05)


def test_quarter_rate_line_against_the_exact_spectrum():
    u = 0.5 + 1 / 128
    bits = _first_order(u, 1 << 18)
    f = F.stream_figures(bits, DSD64)
    X = np.fft.rfft(bits * 2.0 - 1.0) / len(bits)
    fk = np.arange(len(X)) * DSD64 / len(bits)
    win = (fk >= DSD64 / 4 * 0.98) & (fk <= DSD64 / 4 * 1.02)
    k = np.nonzero(win)[0][np.argmax(np.abs(X[win]))]
    assert f["quarterRateLine"]["hz"] == pytest.approx(fk[k], abs=1.0)
    assert f["quarterRateLine"]["db"] == pytest.approx(10 * math.log10(2 * abs(X[k]) ** 2 / 0.125), abs=0.05)
    # the idle family of [design 5.5]: (1 + u) x half the rate, folded, is the line found
    assert fk[k] == pytest.approx(DSD64 - (1 + u) * DSD64 / 2, abs=1.0)


def test_the_silence_pattern_has_lines_at_an_eighth_and_three_eighths_not_near_half_or_quarter():
    # 0,1,1,0,1,0,0,1 repeating: lines at rate/8 and 3 rate/8 only; nothing near half or a quarter of the rate
    sil = np.tile(np.array([0, 1, 1, 0, 1, 0, 0, 1], np.uint8), 1 << 15)
    f = F.stream_figures(sil, DSD64)
    for k in ("halfRateLine", "quarterRateLine"):
        assert f[k]["seen"] is False and f[k]["db"] is None and f[k]["underDb"] == F.DUST_DB_SACD
    assert f["peakModulation"] == pytest.approx(2 / 28)
    assert f["bandsDb"]["100k-half"] == pytest.approx(B["dsd"]["pm1_over_0sacd_db"], abs=0.01)
    sp = F.above_band_spectrum(sil, DSD64)
    for frac in (1 / 8, 3 / 8):
        assert F.db_sacd(S.line_power(sp, DSD64 * frac)) > 0.0


# --- in band: harmonics against the local floor ------------------------------------------------------------------------

def test_harmonic_judged_against_the_local_shaped_floor():
    n = 1 << 19
    t = np.arange(n) / DSD64
    rng = np.random.default_rng(3)
    x = 0.5 * np.sin(2 * np.pi * 1000 * t) + 0.5e-5 * np.sin(2 * np.pi * 3000 * t) + 1e-6 * rng.standard_normal(n)
    f = F.stream_figures(x, DSD64, tone_hz=1000.0, period=14112)
    assert f["inBand"]["how"] == "exact"
    h = {d["h"]: d for d in f["harmonics"]}
    assert h[3]["seen"] and h[3]["dbc"] == pytest.approx(-100.0, abs=0.05)
    assert not any(d["seen"] for k, d in h.items() if k != 3)
    assert f["thdDb"] == pytest.approx(-100.0, abs=0.05)
    assert f["toneDbSacd"] == pytest.approx(0.0, abs=0.001)
    # the noise: white of 1e-6 RMS, from 20 Hz to 20 kHz of half the rate
    want = 10 * math.log10(1e-12 * (20000 - 20) / (DSD64 / 2) / 0.125)
    assert f["noiseDbSacd"] == pytest.approx(want, abs=0.3)
    tot = 10 ** (f["noiseDbSacd"] / 10) * 0.125 + (0.5e-5) ** 2 / 2
    assert f["thdnDb"] == pytest.approx(10 * math.log10(tot / 0.125), abs=0.05)


# --- the dictionary dac.dsd.figures.stream_figures returns [design 5.5, 11.1] ----------------------------------------

def test_stream_figures_carries_every_key_of_the_contract_and_reads_both_channels(seventh_1k):
    n = len(seventh_1k)
    sil = np.tile(np.array([0, 1, 1, 0, 1, 0, 0, 1], np.uint8), n // 8)
    bits = np.c_[seventh_1k, sil]
    f = F.stream_figures(bits, DSD64, tone_hz=1000.0, period=14112)
    for k in ("thdnDb", "noiseDbSacd", "hf40to100DbSacd", "peakModulation", "longTermDbSacd", "bandsDb",
              "halfRateLine", "quarterRateLine", "toneDbSacd"):
        assert k in f, k
    assert set(f["bandsDb"]) == {"20-50k", "50-100k", "100k-half"}
    assert {"hz", "db", "seen"} <= set(f["halfRateLine"]) and {"hz", "db", "seen"} <= set(f["quarterRateLine"])
    assert set(f["channels"]) == {"L", "R"}
    assert f["toneDbSacd"] == pytest.approx(0.0, abs=0.05)                 # the tone's channel
    assert f["thdnDb"] == f["channels"]["L"]["thdnDb"] < -115.0            # not R's, which carries no tone
    assert f["channels"]["R"]["thdnDb"] is None
    assert f["bandsDb"]["100k-half"] == f["channels"]["R"]["bandsDb"]["100k-half"]   # the worse of the two
    assert f["peakModulation"] == max(f["channels"]["L"]["peakModulation"], f["channels"]["R"]["peakModulation"])
    import json
    json.dumps(f)
    for words in f["notes"].values():
        assert "e-" not in words and "e+" not in words


def test_notes_say_the_convention_at_other_rates():
    bits = np.tile(np.array([0, 1, 1, 0, 1, 0, 0, 1], np.uint8), 1 << 15)
    assert "convention" not in F.stream_figures(bits, DSD64)["notes"]["level"]
    assert "convention" in F.stream_figures(bits, DSD128_48)["notes"]["level"]


# --- the two synchronous averages -------------------------------------------------------------------------------------

def test_sync_average_takes_3_db_a_doubling_off_what_is_not_locked():
    rng = np.random.default_rng(11)
    p = 4096
    bits = rng.integers(0, 2, 64 * p).astype(np.uint8)
    s16 = F.sync_average(bits[:16 * p], p)
    s32 = F.sync_average(bits[:32 * p], p)
    tot16 = 10 * math.log10(np.sum(s16.pwr))
    tot32 = 10 * math.log10(np.sum(s32.pwr))
    assert tot16 == pytest.approx(-10 * math.log10(16), abs=0.3)
    assert tot16 - tot32 == pytest.approx(3.01, abs=0.4)
    assert F.unlocked_drop_db(s32) == pytest.approx(10 * math.log10(32))


def test_sync_keeps_a_locked_pattern_and_seed_average_removes_it():
    p, k, seeds = 512, 32, 8
    t = np.arange(p * k)
    sig = 0.25 * np.sin(2 * np.pi * 8 * t / p)            # the signal: 8 cycles a period, the same in every stream
    streams = []
    for s in range(seeds):
        pat = np.random.default_rng(100 + s).choice([-0.25, 0.25], p)     # a pattern locked to the period, per seed
        noise = np.random.default_rng(200 + s).standard_normal(p * k) * 0.1
        streams.append(sig + np.tile(pat, k) + noise)
    sy = F.sync_average(streams[0], p)
    pat_bins = np.r_[1:8, 9:p // 2]
    locked = S.exact(sig[:p] + np.random.default_rng(100).choice([-0.25, 0.25], p), 1.0)
    # sync: what is locked (signal and pattern) stays as it is, the noise falls by 10 log10 32
    assert 10 * math.log10(np.sum(sy.pwr[pat_bins])) == pytest.approx(10 * math.log10(np.sum(locked.pwr[pat_bins])),
                                                                      abs=0.3)
    assert sy.pwr[8] == pytest.approx(locked.pwr[8], rel=0.05)
    assert 10 * math.log10(np.sum(locked.pwr[pat_bins])) == pytest.approx(10 * math.log10(0.0625), abs=0.5)
    # seeds: the signal stays, the patterns (independent between seeds) fall by about 10 log10 8
    se = F.seed_average([x[:p] for x in streams])
    assert se.averages == seeds
    assert se.pwr[8] == pytest.approx(0.25 ** 2 / 2, rel=0.15)
    drop = 10 * math.log10(0.0625) - 10 * math.log10(np.sum(se.pwr[pat_bins]))
    assert drop == pytest.approx(10 * math.log10(seeds), abs=1.5)
    assert drop > 6.0
    # and bit streams that repeat exactly: sync gives the period's own spectrum, unchanged
    bits = np.random.default_rng(5).integers(0, 2, p).astype(np.uint8)
    sb = F.sync_average(np.tile(bits, 16), p, rate=DSD64)
    ex = S.exact(bits * 2.0 - 1.0, DSD64)
    assert np.allclose(sb.pwr, ex.pwr, atol=1e-15) and sb.fs == DSD64


def test_averages_refuse_bad_arguments():
    with pytest.raises(ValueError):
        F.sync_average(np.zeros(100, np.uint8), 0)
    with pytest.raises(ValueError):
        F.sync_average(np.zeros(100, np.uint8), 200)
    with pytest.raises(ValueError):
        F.seed_average([np.zeros(100, np.uint8)])


# --- a DC in a windowed reading, a channel without the tone, lines in shaped noise, the low-pass ---------------------

def _seventh(n, amp=SEVENTH_ORDER_0DB_SACD_AMP, dc=0.0, tone_hz=1000.0):
    # dc as a fraction of full modulation, at the modulator's input (the loop's step is 1, full modulation 2)
    x = amp * np.sin(2 * np.pi * tone_hz * np.arange(n) / DSD64) + 0.5 * dc
    r = run(x, SEVENTH_ORDER)
    assert r.overloads == 0
    return r.bits


@pytest.mark.parametrize("dc", [0.0, 1e-4, 1e-3])
def test_a_dc_does_not_reach_into_the_band_of_a_windowed_reading(dc):
    # the flat-top's lobe from DC is 11 bins, wider than 20 Hz: a DC left in would read as in-band noise
    bits = _seventh(1 << 18, dc=dc)
    ex = F.stream_figures(bits, DSD64, tone_hz=1000.0, period=14112)
    wi = F.stream_figures(bits, DSD64, tone_hz=1000.0, period=0)
    assert (ex["inBand"]["how"], wi["inBand"]["how"]) == ("exact", "windowed")
    assert wi["noiseDbSacd"] == pytest.approx(ex["noiseDbSacd"], abs=0.5)
    assert wi["thdnDb"] == pytest.approx(ex["thdnDb"], abs=0.5)
    assert ex["thdnDb"] < -115.0
    # and the modulator fed the DC alone (its idle lines crowd the band's top: a longer record, so that the
    # flat-top's lobe straddling 20 kHz holds less of them)
    idle = _seventh(1 << 19, amp=0.0, dc=dc)
    ie = F.stream_figures(idle, DSD64, period=14112)
    iw = F.stream_figures(idle, DSD64)
    assert iw["inBand"]["how"] == "windowed"
    assert iw["noiseDbSacd"] == pytest.approx(ie["noiseDbSacd"], abs=0.5)
    assert "mean" in iw["notes"]["inBand"]


def test_a_tone_off_any_bin_and_a_dc_read_windowed_as_built():
    # a float stream: 0 dB SA-CD at 1001.3 Hz (no whole period), a DC of 1e-3 and white noise of known level
    n = 1 << 18
    t = np.arange(n) / DSD64
    rng = np.random.default_rng(21)
    x = 0.5 * np.sin(2 * np.pi * 1001.3 * t) + 1e-3 + 1e-6 * rng.standard_normal(n)
    f = F.stream_figures(x, DSD64, tone_hz=1001.3)
    assert f["inBand"]["how"] == "windowed"
    want = 10 * math.log10(1e-12 * (20000 - 20) / (DSD64 / 2) / 0.125)
    assert f["noiseDbSacd"] == pytest.approx(want, abs=1.0)
    assert f["toneDbSacd"] == pytest.approx(0.0, abs=0.01)


def test_a_channel_without_the_tone_reads_no_thdn_and_the_top_level_is_the_tones_channel(seventh_1k):
    n = len(seventh_1k)
    sil = np.tile(np.array([0, 1, 1, 0, 1, 0, 0, 1], np.uint8), n // 8)
    zero = _seventh(n, amp=0.0)
    for other in (sil, zero):
        f = F.stream_figures(np.c_[seventh_1k, other], DSD64, tone_hz=1000.0, period=14112)
        L, R = f["channels"]["L"], f["channels"]["R"]
        assert L["thdnDb"] < -115.0
        assert R["thdnDb"] is None and R["thdDb"] is None and R["toneDbSacd"] is None and R["harmonics"] == []
        assert "no tone" in R["reasons"]["thdnDb"]
        assert f["thdnDb"] == L["thdnDb"] and f["thdDb"] == L["thdDb"]
        assert f["toneDbSacd"] == L["toneDbSacd"] and f["fromChannel"]["toneDbSacd"] == "L"
        assert f["fromChannel"]["thdnDb"] == "L"
        assert f["harmonics"] == L["harmonics"]
    # the silence pattern has nothing in band: its noise is the arithmetic's residue, a dash with its reason
    f = F.stream_figures(np.c_[seventh_1k, sil], DSD64, tone_hz=1000.0, period=14112)
    assert f["channels"]["R"]["noiseDbSacd"] is None
    assert "-250" in f["channels"]["R"]["reasons"]["noiseDbSacd"].replace("−", "-")
    assert f["noiseDbSacd"] == f["channels"]["L"]["noiseDbSacd"]
    # the modulator fed zero has real noise: read as the whole band, the worse of the two at the top
    f = F.stream_figures(np.c_[seventh_1k, zero], DSD64, tone_hz=1000.0, period=14112)
    assert -140.0 < f["channels"]["R"]["noiseDbSacd"] < -110.0
    assert f["noiseDbSacd"] == max(f["channels"]["L"]["noiseDbSacd"], f["channels"]["R"]["noiseDbSacd"])


def test_harmonics_at_the_top_come_from_the_channel_whose_thd_is_taken():
    n = 1 << 18
    t = np.arange(n) / DSD64
    a = 0.5 * np.sin(2 * np.pi * 1000 * t) + 0.5e-5 * np.sin(2 * np.pi * 3000 * t)
    b = 0.5 * np.sin(2 * np.pi * 1000 * t) + 0.5e-4 * np.sin(2 * np.pi * 2000 * t)
    f = F.stream_figures(np.c_[a, b], DSD64, tone_hz=1000.0, period=14112)
    assert f["thdDb"] == pytest.approx(-80.0, abs=0.05) and f["fromChannel"]["thdDb"] == "R"
    assert f["harmonics"] == f["channels"]["R"]["harmonics"]


def _shaped_noise(n, seed):
    # white noise through a third-order difference: a density rising 18 dB an octave, as a modulator's does
    w = np.random.default_rng(seed).standard_normal(n + 3)
    return 0.02 * np.diff(w, 3)


def test_a_line_in_shaped_noise_is_seen_and_noise_alone_is_a_bound():
    n = 1 << 18
    t = np.arange(n) / DSD64
    noise = _shaped_noise(n, 5)
    f0 = F.stream_figures(noise, DSD64)
    for k in ("halfRateLine", "quarterRateLine"):
        d = f0[k]
        assert d["seen"] is False and d["db"] is None and d["hz"] is None
        assert d["underDb"] is not None and d["floorDbSacdHz"] is not None
    # the bound sits a few dB over the noise in a lobe, nowhere near a line's level
    sp = F.above_band_spectrum(noise, DSD64)
    assert f0["halfRateLine"]["underDb"] < F.db_sacd(sp.bin_hz * 10 ** (f0["halfRateLine"]["floorDbSacdHz"] / 10)
                                                      * 0.125 * 5) + 6.0
    # a line planted near half the rate, 20 dB over the noise in its lobe
    f_line = DSD64 / 2 * 0.99
    amp = 0.1
    f1 = F.stream_figures(noise + amp * np.sin(2 * np.pi * f_line * t), DSD64)
    d = f1["halfRateLine"]
    assert d["seen"] is True
    assert d["hz"] == pytest.approx(f_line, abs=20.0)
    assert d["db"] == pytest.approx(F.db_sacd(amp ** 2 / 2), abs=0.3)
    assert f1["quarterRateLine"]["seen"] is False


def test_the_seventh_order_stream_has_a_quarter_rate_line_and_noise_at_half_the_rate():
    bits = _seventh(1 << 19)
    f = F.stream_figures(bits, DSD64, tone_hz=1000.0)
    assert f["quarterRateLine"]["seen"] is True and f["quarterRateLine"]["db"] > -20.0
    assert f["halfRateLine"]["seen"] is False and f["halfRateLine"]["db"] is None


def test_long_term_level_is_read_after_the_50_khz_low_pass(seventh_1k):
    f = F.stream_figures(seventh_1k, DSD64)
    # the stream's whole power is +9.03 dB SA-CD [design Appendix B]; through the low-pass [SA-CD Part 2 D.1] only the
    # tone remains
    assert f["longTermDbSacd"] == pytest.approx(0.0, abs=0.05)
    assert f["limitsOk"]["longTerm"] is True
    n = int(DSD64 * 2 * F.LONG_TERM_STEP_S)
    t = np.arange(n) / DSD64
    for fz in (80000.0, 200000.0):
        x = 0.5 * np.sin(2 * np.pi * fz * t)              # 0 dB SA-CD before the low-pass
        assert F.long_term_db(x, DSD64) == pytest.approx(float(F.sb_lowpass_db(fz)), abs=0.05), fz
    assert "low-pass" in f["notes"]["level"] and "30 dB" in f["notes"]["level"]
