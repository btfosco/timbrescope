"""[design T21]: TPDF dither, the per-pass generator and the quantiser's five rules [design 5.2, 13.3, Appendix B].

[design Appendix B]'s figures are read from dac.checkvalues, where each exists once. The dither is AES17's: triangular,
+-1 LSB peak [AES17 5.1.3, 3.13]; dithered silence is 3.01 - 6.02 N dBFS to half the rate [Dunn AN-5 p. 109]; the
sub-LSB tone on an offset is [Dunn AN-5 pp. 143-144]'s example. The five rounding rules are [design Appendix B]'s;
the per-pass generator and its seeding are the program's own [design 5.2].
"""
import math

import numpy as np
import pytest

from dac.checkvalues import B
from dac.dither import RULES, clip_codes, pass_dither, quantise, tpdf
from dac.grid import loop_length
from dac.levels import full_scale, rms_dbfs


def _triangle_cdf(x):
    x = np.asarray(x, dtype=float)
    return np.where(x < 0, (1 + x) ** 2 / 2, 1 - (1 - x) ** 2 / 2)


def _triangular_on_one_lsb(samples, bins=40, tol=0.02):
    """Each bin of the histogram within tol of the triangle on +-1 LSB, as a fraction of the triangle's height (the
    count it expects in its tallest bin): the outermost bins expect 1 250 of a million, too few for 2 % of their own."""
    edges = np.linspace(-1.0, 1.0, bins + 1)
    counts, _ = np.histogram(samples, edges)
    expect = samples.size * np.diff(_triangle_cdf(edges))
    inside = np.all(np.abs(samples) < 1.0)
    return bool(inside and np.all(np.abs(counts - expect) <= tol * expect.max()))


def _band_dbfs(x_fs, rate, lo=20.0, hi=20000.0):
    """RMS level in dBFS of what lies from lo to hi Hz, by summing the bins of one FFT of the whole record."""
    n = x_fs.size
    X = np.fft.rfft(x_fs)
    f = np.arange(X.size) * rate / n
    sel = (f >= lo) & (f <= hi)
    ms = 2.0 * float(np.sum(np.abs(X[sel]) ** 2)) / n ** 2
    return 10 * math.log10(2 * ms)


def test_tpdf_histogram_is_triangular_on_one_lsb():
    d = tpdf(np.random.default_rng(21), (1_000_000,))
    assert d.dtype == np.float64 and d.shape == (1_000_000,)
    assert _triangular_on_one_lsb(d)
    assert d.min() < -0.95 and d.max() > 0.95                 # reaches its peaks, +-1 LSB
    assert abs(d.mean()) < 0.002 and d.var() == pytest.approx(1 / 6, rel=0.01)
    # the check can fail: rectangular dither of +-1 and of +-0.5 LSB are not triangular
    rng = np.random.default_rng(21)
    assert not _triangular_on_one_lsb(rng.random(1_000_000) * 2 - 1)
    assert not _triangular_on_one_lsb(rng.random(1_000_000) - 0.5)


def test_tpdf_is_white():
    d = tpdf(np.random.default_rng(5), (400_000,))
    lim = 5 / math.sqrt(d.size)
    for lag in (1, 2, 3, 7):
        assert abs(np.corrcoef(d[:-lag], d[lag:])[0, 1]) < lim
    with pytest.raises(ValueError):
        tpdf(np.random, (10,))


def test_pass_dither_regenerates_and_never_repeats():
    a = pass_dither(7, 0, 200_000)
    assert a.shape == (200_000, 2) and a.dtype == np.float64
    assert np.array_equal(a, pass_dither(7, 0, 200_000))     # any pass can be made again alone
    b = pass_dither(7, 1, 200_000)
    lim = 5 / math.sqrt(a.shape[0])
    assert not np.array_equal(a, b)
    assert abs(np.corrcoef(a[:, 0], b[:, 0])[0, 1]) < lim     # two passes uncorrelated
    assert abs(np.corrcoef(a[:, 1], b[:, 1])[0, 1]) < lim
    assert abs(np.corrcoef(a[:, 0], a[:, 1])[0, 1]) < lim     # and the two channels
    assert abs(np.corrcoef(a[:, 0], pass_dither(8, 0, 200_000)[:, 0])[0, 1]) < lim   # another seed
    assert np.all(np.abs(a) < 1.0)
    assert pass_dither(7, 3, 5, channels=1).shape == (5, 1)
    assert pass_dither(7, 3, 0).shape == (0, 2)
    for bad in ((-1, 0, 4), (7, -1, 4), (7, 0, -4), (7, 0, 4, 0), (1.5, 0, 4)):
        with pytest.raises(ValueError):
            pass_dither(*bad)


def test_dither_has_a_stream_of_its_own():
    """The dither shares no bits with other uses of the signal's seed, and seeds of any width don't run into the
    pass number (planted: a generator of [seed, pass] makes pass 0 default_rng(seed), and seed 5 + 3 * 2**32 pass 0
    the same as seed 5 pass 3)."""
    n = 1000
    d = pass_dither(7, 0, n)
    assert not np.array_equal(d, tpdf(np.random.default_rng(7), (n, 2)))
    for stream in (0, 1, 2, 3):                               # the simulators' default_rng([seed, stream])
        assert not np.array_equal(d, tpdf(np.random.default_rng([7, stream]), (n, 2)))
    assert not np.array_equal(pass_dither(5 + 3 * 2 ** 32, 0, n), pass_dither(5, 3, n))
    assert not np.array_equal(pass_dither(2 ** 40, 0, n), pass_dither(0, 0, n))
    # the planted fault, to show the checks can fail
    def listed(seed, pass_no):
        return tpdf(np.random.default_rng(np.random.SeedSequence([seed, pass_no])), (n, 2))
    assert np.array_equal(listed(7, 0), tpdf(np.random.default_rng(7), (n, 2)))
    assert np.array_equal(listed(5 + 3 * 2 ** 32, 0), listed(5, 3))


@pytest.mark.parametrize("bits", [8, 16, 24])
def test_dithered_silence_to_half_the_rate(bits):
    d = pass_dither(3, 0, 1 << 20, channels=1)[:, 0]
    codes = clip_codes(quantise(d), bits)
    got = rms_dbfs(codes / full_scale(bits))
    want = 10 * math.log10(2) - 20 * math.log10(2) * bits     # 3.01 - 6.02 N (N = 16: -93.32) [Dunn AN-5 p. 109]
    assert got == pytest.approx(want, abs=0.05)
    if bits == 16:
        # silence to half the rate is the full-scale sine's SNR below 0 dBFS: 3.01 - 6.02 N against 6.02 N - 3.01
        assert got == pytest.approx(-B["tpdf_sine_snr_16_db"], abs=0.05)


@pytest.mark.parametrize("rate", [44100, 48000, 96000])
def test_dithered_16_bit_silence_from_20_hz_to_20_khz(rate):
    d = pass_dither(11, 0, 1 << 20, channels=1)[:, 0]
    codes = quantise(d)
    got = _band_dbfs(codes / full_scale(16), rate)
    assert got == pytest.approx(B["dither_silence_16_dbfs"][rate], abs=0.05)
    # undithered silence has no noise at all, so the dither is what is being read
    assert not np.any(quantise(np.zeros(1000)))


def test_full_scale_sine_over_dithered_16_bit_quantisation():
    rate = 48000
    period, cycles = loop_length(rate, 997.0)
    assert (period, cycles) == (48000, 997)
    fs = full_scale(16)
    amp = fs - 2                    # lowered so the dithered peak can't pass the highest code [AES17 3.12.1, NOTE 2]
    m = np.arange(period)
    ideal = amp * np.sin(2 * np.pi * cycles * m / period)
    passes = 8
    raw = np.concatenate([quantise(ideal + pass_dither(4, p, period, 1)[:, 0]) for p in range(passes)])
    codes = clip_codes(raw, 16)
    assert np.array_equal(codes, raw)                         # nothing clipped
    X = np.fft.rfft(codes / fs)
    n = codes.size
    p = 2 * np.abs(X) ** 2 / n ** 2
    p[0] = 0.0
    p[-1] /= 2
    tone = p[cycles * passes]
    noise = p.sum() - tone
    assert 10 * math.log10(tone * 2) == pytest.approx(20 * math.log10(amp / fs), abs=0.001)
    snr = 10 * math.log10(0.5 / noise)                       # against a full-scale sine
    assert snr == pytest.approx(B["tpdf_sine_snr_16_db"], abs=0.05)


def test_sub_lsb_sine_is_gone_undithered_and_even_with_tpdf():
    rate = 48000
    period, cycles = loop_length(rate, 997.0)
    m = np.arange(period)
    s = np.sin(2 * np.pi * cycles * m / period)
    ideal = 0.3 * s + 0.15            # 0.6 LSB peak to peak on +0.15 LSB of DC [Dunn AN-5 pp. 143-144]
    assert not np.any(quantise(ideal))                        # all zeros undithered
    passes = 16
    sig = np.tile(ideal, passes)
    pos = np.tile(s > 0, passes)
    neg = np.tile(s < 0, passes)

    def halves_db(codes):
        e = codes - sig
        return 10 * math.log10(np.mean(e[pos] ** 2) / np.mean(e[neg] ** 2))

    tp = np.concatenate([quantise(ideal + pass_dither(9, p, period, 1)[:, 0]) for p in range(passes)])
    assert np.any(tp)
    assert abs(halves_db(tp)) < 0.2                           # the noise is the same in both half-cycles
    # the check can fail: rectangular dither leaves the noise following the signal [Dunn AN-5 pp. 142, 144]
    rng = np.random.default_rng(9)
    rp = np.concatenate([quantise(ideal + rng.random(period) - 0.5) for _ in range(passes)])
    assert abs(halves_db(rp)) > 2.0
    # and the tone itself survives the dithered quantiser: its mean level over the loop is the sine's
    avg = tp.reshape(passes, period).mean(axis=0)
    assert np.corrcoef(avg, s)[0, 1] > 0.5


HAND = [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5, 0.49, -0.51]
WANT = {
    "floor":        [-3, -2, -1, 0, 1, 2, 0, -1],
    "nearest-up":   [-2, -1, 0, 1, 2, 3, 0, -1],
    "nearest-even": [-2, -2, 0, 0, 2, 2, 0, -1],
    "nearest-away": [-3, -2, -1, 1, 2, 3, 0, -1],
    "toward-zero":  [-2, -1, 0, 0, 1, 2, 0, 0],
}


@pytest.mark.parametrize("rule", RULES)
def test_each_rule_on_hand_values(rule):
    got = quantise(np.array(HAND), rule)
    assert got.dtype == np.int64
    assert got.tolist() == WANT[rule]


def test_rules_are_appendix_b_five_and_differ():
    assert RULES == ("floor", "nearest-up", "nearest-even", "nearest-away", "toward-zero")
    outs = {tuple(quantise(np.array(HAND), r).tolist()) for r in RULES}
    assert len(outs) == 5
    # the default is nearest, ties to even (floating-point arithmetic's default, [design Appendix B])
    assert quantise(np.array([1.5, 2.5])).tolist() == [2, 2]


def test_ties_near_a_half_and_bad_input():
    under = np.nextafter(0.5, 0.0)                            # 0.49999999999999994
    for rule in ("nearest-up", "nearest-even", "nearest-away"):
        assert quantise(np.array([under, -under]), rule).tolist() == [0, 0]
    assert quantise(np.array([-np.nextafter(0.5, 1.0)]), "nearest-up").tolist() == [-1]
    big = np.array([2 ** 23 + 0.5, -(2 ** 23) - 0.5])
    assert quantise(big, "nearest-up").tolist() == [2 ** 23 + 1, -(2 ** 23)]
    assert quantise(big, "nearest-away").tolist() == [2 ** 23 + 1, -(2 ** 23) - 1]
    assert quantise(np.zeros((3, 2))).shape == (3, 2)
    with pytest.raises(ValueError):
        quantise(np.array([0.1]), "nearest")
    with pytest.raises(ValueError):
        quantise(np.array([np.nan]))


def test_clip_codes():
    assert clip_codes([40000, -40000, 5], 16).tolist() == [32767, -32768, 5]
    assert clip_codes(np.array([1 << 30, -(1 << 30)]), 24).tolist() == [8388607, -8388608]
    assert clip_codes([2, -3], 2).tolist() == [1, -2]
    for bad in (0, 33, 16.0):
        with pytest.raises(ValueError):
            clip_codes([0], bad)
