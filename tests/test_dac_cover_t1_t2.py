"""[design 13.3]: [design T1] (simulated truths: a set random jitter reads as set) and [design T2] (arithmetic: every
value the design derives), the clauses no other test covers by a second way.

T1: the simulated DAC's white timing jitter (SimulatedDac(jitter_rms_s=...): RMS per DAC clock period, white from 0
to half the DAC's rate) read by lowlevel.x15_jitter's skirt and its running total (jitterSkirt, jitterTotal). The
tolerance is derived here, not taken from the program: white jitter of RMS s on a tone f puts a total of (2 pi f s)^2
of the tone's power into the remainder, white from 0 to half the DAC's rate (the error is the tone's slope times a
sample-by-sample independent timing, so it is white whatever the tone). X15 reads the skirt from JITTER_FROM_BINS
bins to its span on both sides of the tone: 2 x span of the DAC's rate / 2, so the skirt total is
s x sqrt(2 span / (rate / 2)) = s x sqrt(4 span / rate), and its density sqrt(2) s / sqrt(rate / 2) (each side
also carries the jitter from 2 f - offset, folded: the narrow-band reading of one sideband pair is the upper bound X15
says it is). The reading's scatter: the band sum of about 2 span / bin independent bins times the effective averages,
under 0.05 dB; the tolerance is 0.15 dB. Sinusoidal jitter and the gain error at -100 dBFS are covered in
tests/test_dac_beyond_lowlevel.py and tests/test_dac_beyond_spectra.py.

T2: each value of [design Appendix B] (dac.checkvalues.B) that was checked only against the program's own function,
worked out here a second way sharing no code with the program: the weighting curves integrated from their closed forms
(BS.468-4's network [BS.468-4 1, Fig. 1a], shifted to 0 dB at 2 kHz for CCIR-RMS [AES17 5.2.7]; IEC 61672-1's A),
the dithered silence from triangular dither of +-1 LSB [AES17 5.1.3, 3.13; Dunn AN-5
p. 109], the J-test's lines by numpy's FFT of the hexadecimal codes written out [Dunn & Dennis 1994, 2.6; Dunn AN-5
p. 32], the jitter conversions by synthesising phase modulation and reading its sidebands (against [Dunn AN-5 pp.
22-23, eqs. 7-9; Dunn 1992, 3.2; Dunn & Dennis 1994, 3.1, 3.3]), de-emphasis from the 50/15 us network (the CD
emphasis, IEC 60908), [design 11.2]'s interval by sweeping two vectors' phase, the linear model's
ceiling by integrating a fifth-order differencing shaper [design 5.5], [design 7.3]'s scatter between blocks from its
formula, the windows' noise bandwidths from their cosine sums [Heinzel 2002, eq. 21; C.4, eq. 70; C.6, eq. 80; the
plain Blackman's coefficients are the textbook ones, not in Heinzel], and the idle line of [design 5.5] from a
first-order 1-bit modulator run here. Each value is asserted to its printed precision."""
import math

import numpy as np
import pytest

from dac import thresholds as T
from dac.checkvalues import ANALYZER_VS_DAC_NOISE_DBV, B
from dac.meas import lowlevel as M
from dac.signals.exact import jtest_cycle
from dac.sim.dac import SimulatedDac
from test_dac_cover_t3 import _native_dir, inp, made, sig  # noqa: F401

# ---- [design T1]: random jitter read as set --------------------------------------------------------------------------

RATE = 48000
T1_TOL_DB = 0.15
T1_TONE_HZ = 10000.0


def _jitter_read(jitter_rms_s, fs=48000, tone_hz=T1_TONE_HZ):
    s = sig("sine", level=-1.0, freq=tone_hz, channels="L")
    name = f"mid:{tone_hz:g}"
    part = made(name, s, SimulatedDac(jitter_rms_s=jitter_rms_s, seed=4), fs=fs, seconds=2.0, analyzer_dbv=-130.0)
    res = M.x15_jitter(inp({name: part}))
    skirt = res.reading(f"jitterSkirt:{name}", "L")
    total = next(x for x in res.series if x.key == f"jitterTotal:{name}:L")
    dens = next(x for x in res.series if x.key == f"jitterDensity:{name}:L")
    return res, skirt, np.asarray(total.x), np.asarray(total.y), np.asarray(dens.y)


def _set_from(total_ns, offsets):
    """The jitter set, from the skirt's total: over the span read both sides cover 2 x span of the rate / 2."""
    span = float(offsets[-1] - offsets[0]) + float(offsets[1] - offsets[0])      # each offset stands for its cell
    return total_ns / math.sqrt(4.0 * span / RATE)


@pytest.mark.parametrize("jitter_s,fs,tone_hz", [(1e-9, 48000, T1_TONE_HZ), (2e-9, 48000, T1_TONE_HZ),
                                                 (1e-9, 96000, T1_TONE_HZ), (0.5e-9, 48000, 3000.0)])
def test_t1_random_jitter_reads_as_set(jitter_s, fs, tone_hz):
    res, skirt, offs, tot, dens = _jitter_read(jitter_s, fs, tone_hz)
    assert skirt.bound == "<" and skirt.unit == "ns"
    assert tot[0] == pytest.approx(skirt.value, rel=1e-9)            # the reading is the running total's top
    got = _set_from(skirt.value, offs)
    assert abs(20 * math.log10(got / (jitter_s * 1e9))) <= T1_TOL_DB, (jitter_s, fs, tone_hz, got)
    # the density is white: its mean square is sqrt(2) times the set density's, squared (both sides, folded)
    want_d = math.sqrt(2.0) * jitter_s / math.sqrt(RATE / 2.0) * 1e9
    assert abs(10 * math.log10(float(np.mean(dens ** 2)) / want_d ** 2)) <= T1_TOL_DB
    # and white jitter makes no pair of lines: nothing is read as sinusoidal jitter
    assert res.record["jitter"][f"mid:{tone_hz:g}"]["L"]["pairs"] == []
    assert res.reading("jitter", "L").is_dash


def test_t1_planted_another_jitter_reads_otherwise():
    """The test can fail: the same reading against a jitter set 1 dB away departs by more than the tolerance."""
    _, skirt, offs, _, _ = _jitter_read(1e-9)
    assert abs(20 * math.log10(_set_from(skirt.value, offs) / (10 ** (1 / 20)))) > T1_TOL_DB


# ---- [design T2]: weighting, dither and dynamic range ----------------------------------------------------------------

F = np.linspace(20.0, 20000.0, 400001)     # the band 20 Hz to 20 kHz, finely, for the integrals


def _bs468(f):
    """BS.468-4's network (its Fig. 1a [BS.468-4 1]) in closed form: a voltage gain (tests/test_dac_filters.py derives
    the same from its components)."""
    f = np.asarray(f, dtype=float)
    h1 = -4.737338981378384e-24 * f ** 6 + 2.043828333606125e-15 * f ** 4 - 1.363894795463638e-07 * f ** 2 + 1
    h2 = 1.306612257412824e-19 * f ** 5 - 2.118150887518656e-11 * f ** 3 + 5.559488023498642e-04 * f
    return 1.246332637532143e-4 * f / np.sqrt(h1 ** 2 + h2 ** 2)


def _iec_a(f):
    """IEC 61672-1's A-weighting in closed form (its four pole frequencies): a voltage
    gain."""
    f2 = np.asarray(f, dtype=float) ** 2
    return 12194.0 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2))
                                     * (f2 + 12194.0 ** 2))


def _trap(y, x):
    """The trapezoid rule, written out: numpy.trapezoid is NumPy 2 only and the project supports NumPy 1.26."""
    y = np.asarray(y, dtype=float)
    x = np.asarray(x, dtype=float)
    return float(np.sum((y[1:] + y[:-1]) * np.diff(x)) / 2.0)


def _mean(y):
    return _trap(y, F) / (F[-1] - F[0])


def _notch(f, f0, q):
    s = 2j * np.pi * f
    w0 = 2.0 * np.pi * f0
    return np.abs((s * s + w0 * w0) / (s * s + s * w0 / q + w0 * w0)) ** 2


W468 = (_bs468(F) / _bs468(1000.0)) ** 2
CCIR = (_bs468(F) / _bs468(2000.0)) ** 2           # CCIR-RMS: the 468 curve at 0 dB at 2 kHz [AES17 5.2.7]
AW = (_iec_a(F) / _iec_a(1000.0)) ** 2


def test_t2_white_noise_weighted_against_unweighted():
    for key, g in (("468", W468), ("ccir", CCIR), ("a", AW)):
        assert 10 * math.log10(_mean(g)) == pytest.approx(B["white_weighted_db"][key], abs=0.006), key


def _tpdf_silence_lsb2():
    """The variance of rounding triangular dither of +-1 LSB [AES17 5.1.3] (silence): P(|d| > 1/2) by integrating the
    pdf. It is the LSB^2 / 4 behind [Dunn AN-5 p. 109]'s 3.01 - 6.02 N dBFS."""
    d = np.linspace(-1.0, 1.0, 2000001)
    pdf = 1.0 - np.abs(d)
    return _trap(np.where(np.abs(d) > 0.5, 1.0, 0.0) * pdf, d)


def _silence_16_dbfs(rate):
    full_rms2 = (2.0 ** 15) ** 2 / 2.0                  # a full-scale sine, LSB^2
    return 10 * math.log10(_tpdf_silence_lsb2() * (F[-1] - F[0]) / (rate / 2.0) / full_rms2)


def test_t2_dithered_16_bit_silence_by_sample_rate():
    assert _tpdf_silence_lsb2() == pytest.approx(0.25, abs=1e-5)
    for rate, want in B["dither_silence_16_dbfs"].items():
        assert _silence_16_dbfs(rate) == pytest.approx(want, abs=0.006), rate


def test_t2_dynamic_range_of_a_perfect_16_bit_dac():
    """[AES17 6.4.1] on a 16-bit dithered -60 dBFS 997 Hz tone: the noise (dithered silence's, white) through the
    low-pass, unweighted, and CCIR-RMS with no notch and with the notch of each Q at 997 Hz, against full scale."""
    for rate, want in B["dr16"].items():
        sil = _silence_16_dbfs(rate)
        assert -sil == pytest.approx(want["unweighted"], abs=0.006)
        assert -sil - 10 * math.log10(_mean(CCIR)) == pytest.approx(want["ccir_none"], abs=0.006)
        for q, key in ((1.2, "ccir_q1.2"), (1.41, "ccir_q1.41"), (3.0, "ccir_q3")):
            got = -sil - 10 * math.log10(_mean(CCIR * _notch(F, 997.0, q)))
            assert got == pytest.approx(want[key], abs=0.006), (rate, q, got)


# ---- [design T2]: the J-test as sent ([design T22]) ------------------------------------------------------------------

def _codes(hexes, bits):
    out = []
    for h in hexes:
        v = int(h, 16)
        out.append(v - (1 << bits) if v >= 1 << (bits - 1) else v)
    return out


def _jtest(bits):
    """[design 5.3]'s cycle written out from the hexadecimal [Dunn & Dennis 1994, 2.6; Dunn AN-5 p. 32]: four words
    twenty-four times, then four more twenty-four times."""
    a = ("C00000", "C00000", "400000", "400000") if bits == 24 else ("C000", "C000", "4000", "4000")
    b = ("BFFFFF", "BFFFFF", "3FFFFF", "3FFFFF") if bits == 24 else ("BFFF", "BFFF", "3FFF", "3FFF")
    return np.array(_codes(a, bits) * 24 + _codes(b, bits) * 24, dtype=np.int64)


def test_t2_jtest_lines_from_the_hexadecimal_codes():
    jt = B["jtest"]
    for bits in (24, 16):
        x = _jtest(bits)
        assert len(x) == 192
        assert np.array_equal(x, jtest_cycle(bits))                     # the program's codes are these
        X = np.fft.rfft(x.astype(float)) * 2.0 / len(x)
        k = lambda hz: int(round(hz * len(x) / 48000.0))              # 250 Hz bins at 48 kHz
        fs_peak = 2.0 ** (bits - 1)
        tone = abs(X[k(12000.0)])
        assert 20 * math.log10(tone / fs_peak) == pytest.approx(jt["tone_dbfs"], abs=0.006)
        lo = 20 * math.log10(abs(X[k(11750.0)]) / tone)
        hi = 20 * math.log10(abs(X[k(12250.0)]) / tone)
        want = jt["lines24_dbc"] if bits == 24 else jt["lines16_dbc"]
        assert (lo, hi) == (pytest.approx(want[0], abs=0.06), pytest.approx(want[1], abs=0.06)), (bits, lo, hi)
        if bits == 16:
            assert 20 * math.log10(abs(X[k(250.0)]) / fs_peak) == pytest.approx(jt["line250_16_dbfs"], abs=0.06)


# ---- [design T2]: jitter to sidebands ([design T25]) -----------------------------------------------------------------

def _sideband_db(f, fj, j_peak, fs=96000):
    """A tone of f whose timing moves by j_peak sin(2 pi fj t), synthesised and read by an FFT of whole cycles: the
    lower and upper sidebands against the tone, dB."""
    n = fs                                             # 1 Hz bins: f, fj whole
    t = np.arange(n) / fs
    X = np.abs(np.fft.rfft(np.cos(2 * np.pi * f * (t + j_peak * np.sin(2 * np.pi * fj * t)))))
    return 20 * math.log10(X[int(f - fj)] / X[int(f)]), 20 * math.log10(X[int(f + fj)] / X[int(f)])


def _random_pair_db(f, j_rms, fs, n=1 << 18, seed=9):
    """A tone of f whose timing carries white jitter of j_rms: everything but the tone's bin, against the tone."""
    t = np.arange(n) / fs
    j = np.random.default_rng(seed).normal(0.0, j_rms, n)
    f_bin = round(f * n / fs) * fs / n
    X = np.abs(np.fft.rfft(np.cos(2 * np.pi * f_bin * (t + j)))) ** 2
    b = int(round(f_bin * n / fs))
    return 10 * math.log10((float(np.sum(X)) - X[b]) / X[b])


def test_t2_jitter_conversions_by_synthesis():
    jb = B["jitter"]
    for key, f, j_pp in (("pp500p_20k_each_db", 20000.0, 500e-12), ("pp5n_12k_each_db", 12000.0, 5e-9),
                         ("pp12n_12k_each_db", 12000.0, 12e-9)):
        lo, hi = _sideband_db(f, 3000.0, j_pp / 2.0)
        assert lo == pytest.approx(jb[key], abs=0.06) and hi == pytest.approx(jb[key], abs=0.06), (key, lo, hi)
    assert _random_pair_db(12000.0, 3.5e-9, 96000) == pytest.approx(jb["rms3n5_12k_pair_db"], abs=0.06)
    assert _random_pair_db(1e6, 1e-9, 4e6) == pytest.approx(jb["rms1n_noise1MHz_db"], abs=0.06)


def test_t2_a_pair_going_with_its_own_frequencies():
    """[Dunn & Dennis 1994, 3.1, Model 2]: a DAC delivering a charge per sample gives each side the size of its own
    frequency: pi (f -+ fj) J. 5 ns peak to peak at 4.9 kHz on 12 kHz, the example of [Dunn & Dennis 1994, 3.3.1]
    (85.10 and 77.53 dB there)."""
    j = 2.5e-9
    below = 20 * math.log10(math.pi * (12000.0 - 4900.0) * j)
    above = 20 * math.log10(math.pi * (12000.0 + 4900.0) * j)
    assert (below, above) == (pytest.approx(B["jitter"]["own_freq_5n_4k9_12k_db"][0], abs=0.06),
                              pytest.approx(B["jitter"]["own_freq_5n_4k9_12k_db"][1], abs=0.06))


# ---- [design T2]: de-emphasis, [design 11.2]'s interval, the analyzer against a DAC ----------------------------------

def test_t2_deemphasis_of_the_50_15_us_network():
    """The 50/15 us network (the CD emphasis, IEC 60908): a pole at 1/(2 pi 50 us), a zero at
    1/(2 pi 15 us), unity at DC."""
    for hz, want in B["deemphasis_db"].items():
        w = 2 * math.pi * hz
        h = complex(1.0, w * 15e-6) / complex(1.0, w * 50e-6)
        assert 20 * math.log10(abs(h)) == pytest.approx(want, abs=0.006), hz


def test_t2_near_the_analyzers_own_at_a_three_times_margin():
    """[design 11.2]: the truth lies between the difference and the sum of the reading and the analyzer's own; at a
    three-times margin the analyzer's is a third of the reading. Swept through every relative phase."""
    th = np.linspace(0.0, 2 * np.pi, 360001)
    v = np.abs(1.0 + np.exp(1j * th) / 3.0)
    high, low = B["near_own_db"]
    assert 20 * math.log10(float(v.max())) == pytest.approx(high, abs=0.006)
    assert 20 * math.log10(float(v.min())) == pytest.approx(low, abs=0.006)


def test_t2_analyzer_against_a_dac_of_2_and_4_volts():
    """[design 2.2]: the DAC's noise equals the analyzer's (-116.0 dBV) at the dynamic range of full scale over it;
    [AES17 5.2.11]'s three times (9.54 dB, its Table 2 note) less is the most the bench verifies."""
    assert ANALYZER_VS_DAC_NOISE_DBV == -116.0
    for volts, (equal, verified) in B["analyzer_vs_dac"].items():
        dr = 20 * math.log10(volts) - ANALYZER_VS_DAC_NOISE_DBV
        assert dr == pytest.approx(equal, abs=0.05)
        assert dr - 20 * math.log10(3.0) == pytest.approx(verified, abs=0.05)


# ---- [design T2]: DSD ------------------------------------------------------------------------------------------------

def test_t2_linear_ceiling_of_a_fifth_order_differencing_shaper_at_dsd64():
    """[design 5.5]: (1 - 1/z)^5 shapes a quantiser error of step^2 / 12 (step 2, output +-1; uniform quantisation
    error, a textbook model), white to half the rate; a sine
    at full modulation (power 1/2) over the noise in the band."""
    fs = 2822400.0
    for key, band in (("20k", 20000.0), ("22k05", 22050.0)):
        f = np.linspace(0.0, band, 200001)
        ntf2 = (2.0 * np.sin(np.pi * f / fs)) ** 10
        noise = (4.0 / 12.0) / (fs / 2.0) * _trap(ntf2, f)
        assert 10 * math.log10(0.5 / noise) == pytest.approx(B["linear_ceiling_5th_dsd64_db"][key], abs=0.06)


def _sd1(x, n):
    """A first-order 1-bit modulator with DC input x (a fraction of full modulation), n samples of +-1."""
    y = np.empty(n)
    acc, q = 0.0, 1.0
    for i in range(n):
        acc += x - q
        q = 1.0 if acc >= 0.0 else -1.0
        y[i] = q
    return y


def test_t2_the_second_idle_line_falls_under_20_khz_below_0_709_percent():
    """[design 5.5]: lines at the multiples of (1 + x) x half the rate, folded; the second of them lands at x times the
    rate, the second multiple of x times half the rate. A first-order modulator run here shows its lowest strong line
    under the audio band there, and the input at which that line reaches 20 kHz at DSD64 is 0.709 % of full modulation,
    -43.0 dB."""
    n, x = 1 << 14, 1.0 / 64.0
    y = _sd1(x, n)
    Y = np.abs(np.fft.rfft(y * np.hanning(n)))
    low = Y[4:n // 8]
    # the strong lines (within 10 dB of the strongest under an eighth of the rate; the odd multiples of x times half
    # the rate a rational input adds stand 13 dB or more lower)
    seen = np.nonzero((low > 10 ** (-10 / 20) * low.max()) & (low >= np.roll(low, 1)) & (low >= np.roll(low, -1)))[0]
    lowest = (int(seen[0]) + 4) / n                             # cycles per sample
    assert lowest == pytest.approx(x, abs=1.0 / n)              # x times the rate: the second multiple of x / 2
    folded = abs(((2 * (1 + x) / 2.0 + 0.5) % 1.0) - 0.5)       # the second multiple of (1 + x) / 2, folded
    assert folded == pytest.approx(x, abs=1e-12)
    under = 20000.0 / 2822400.0
    assert 100 * under == pytest.approx(B["dsd"]["idle2_under_pct"], abs=0.0006)
    assert 20 * math.log10(under) == pytest.approx(B["dsd"]["idle2_re_full_db"], abs=0.06)


# ---- [design T2]: scatter between blocks [design 7.3], window noise bandwidths [Heinzel 2002, eq. 21] ----------------

def _scatter_ns(tone_db, noise_dbv, freq=997.0, block_s=0.17, full_v=2.0):
    """[design 7.3]: a tone of RMS S in noise of density n over a block of T seconds has a phase that scatters by
    n / (S sqrt(2 T)) radians, between two blocks sqrt(2) times that; over 2 pi f in time."""
    s = full_v * 10.0 ** (tone_db / 20.0)
    n = 10.0 ** (noise_dbv / 20.0) / math.sqrt(20000.0 - 20.0)
    return math.sqrt(2.0) * n / (s * math.sqrt(2.0 * block_s)) / (2.0 * math.pi * freq) * 1e9


def test_t2_scatter_between_blocks():
    bb = B["between_blocks_ns"]
    # [design 2.2]: the 0 dBV range, where the low tones are read
    analyzer = -116.0
    # [design 2.2]: the +12 dBV range, which holds a 2 V DAC's full level
    full_range = -107.5
    dac110 = 10 * math.log10(10 ** ((20 * math.log10(2.0) - 110.0) / 10) + 10 ** (analyzer / 10))
    assert _scatter_ns(0.0, full_range) == pytest.approx(bb["full"], abs=0.0005)
    assert _scatter_ns(-60.0, analyzer) == pytest.approx(bb["m60_analyzer"], abs=0.05)
    assert _scatter_ns(-60.0, dac110) == pytest.approx(bb["m60_dac110"], abs=0.05)
    assert _scatter_ns(-80.0, analyzer) == pytest.approx(bb["m80"], abs=0.5)
    assert _scatter_ns(-40.0, analyzer, freq=41.0) == pytest.approx(bb["41hz_m40"], abs=0.05)
    # the gate's weak-tone limit [design 8.5] sits between -60 and -80 dB at 997 Hz
    assert _scatter_ns(-60.0, analyzer) < T.WEAK_TONE_SCATTER_S * 1e9 < _scatter_ns(-80.0, analyzer)


def _cosine_sum(a, n=1 << 16):
    k = np.arange(n)
    return sum((-1) ** i * c * np.cos(2 * np.pi * i * k / n) for i, c in enumerate(a))


def test_t2_window_noise_bandwidths_and_amplitude_factors():
    for name, a in (("hann", (0.5, 0.5)), ("blackman", (0.42, 0.5, 0.08)),
                    ("blackmanharris", (0.35875, 0.48829, 0.14128, 0.01168))):
        w = _cosine_sum(a)
        nbw = len(w) * float(np.sum(w * w)) / float(np.sum(w)) ** 2
        assert nbw == pytest.approx(B["nbw_bins"][name], abs=0.00006), name
        if name in B["amp_factor"]:
            assert 1.0 / math.sqrt(nbw) == pytest.approx(B["amp_factor"][name], abs=0.00006), name
    # Blackman's 0.7610 is not its coherent gain, the window's mean (0.42) [design T8]
    assert float(np.mean(_cosine_sum((0.42, 0.5, 0.08)))) == pytest.approx(0.42, abs=1e-9)
