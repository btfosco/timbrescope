"""The signals defined by their codes, and noise and multitones [design 5.3, 5.2; design T22 codes, T23].

Appendix B's figures are read from dac.checkvalues, where each exists once [design Appendix B]. dac.signals.exact is
imported directly: the library's make() (dac.signals) dispatches to it.

Where the expected codes and figures come from, each signal by its row of [design 5.3]: the J-test's 192-sample cycle of
C00000, C00000, 400000, 400000 then BFFFFF, BFFFFF, 3FFFFF, 3FFFFF, a 12 kHz tone at -3.01 dBFS with a 1 LSB square at
250 Hz [Dunn AN-5 p.32]; the peaks between samples [design Appendix B, T23; Dunn AN-5 pp.39-40]; the full-code square's
+3.01 dBFS [AES17 3.12.3, note 3]; the toggle, every bit zero but the last in use following 1, 1, 0, 0 [AES17 6.7.3 b];
the sub-LSB tone at -110 dBFS and the low-bits signal [design 5.3, 6.2]; the staircase, five cycles at each of the ten
lowest amplitudes [AP 2700 p.113]; the tone on an offset [AP 2700 p.106; design 10.2 X8]; the headroom sequence, a
maximum-length sequence [Dunn AN-5 p.100]; noise, Gaussian to four standard deviations [design 5.3], with a Gaussian's
kurtosis of 3 and 4.55 % beyond two deviations (textbook statistics); the multitone, a tone unique to each channel
[design 5.3; AES17 A.3]. The pinned digests are the program's own codes."""
import hashlib
import math

import numpy as np
import pytest

from dac import dither as D
from dac import grid as G
from dac.checkvalues import B
from dac.errors import SignalRefused
from dac.levels import full_scale, rms_dbfs, true_peak
from dac.model import PcmSignal, digest, spec
from dac.signals import exact as X

JTEST = B["jtest"]
PEAKS = B["peaks_between_db"]
CREST_3K = B["crest_3k_48k_low_db"]


def db(x):
    return 20.0 * math.log10(x)


def hex24(h):
    v = int(h, 16)
    return v - (1 << 24) if v & 0x800000 else v


def hex16(h):
    v = int(h, 16)
    return v - (1 << 16) if v & 0x8000 else v


def amp_at(x, k):
    """Peak amplitude of bin k of one exact period (no window)."""
    Xf = np.fft.rfft(np.asarray(x, dtype=np.float64))
    return 2.0 * abs(Xf[k]) / len(x)


# --- [design T22]: the J-test's codes [Dunn AN-5 p.32] ----------------------------------------------------------------

@pytest.mark.parametrize("rate", [48000, 44100, 96000])
def test_jtest_24_bit_cycle_is_the_hexadecimal_sequence(rate):
    want = ([hex24(h) for h in ("C00000", "C00000", "400000", "400000")] * 24
            + [hex24(h) for h in ("BFFFFF", "BFFFFF", "3FFFFF", "3FFFFF")] * 24)
    assert want[0] == -4194304 and want[-1] == 4194303            # sign-extended
    s = X.make(spec("jtest", rate, bits=24))
    assert s.period == 192 and s.looped
    assert s.codes.dtype == np.int32 and s.codes.shape == (192, 2)
    assert s.codes[:, 0].tolist() == want and s.codes[:, 1].tolist() == want
    assert s.figures.rms_dbfs == pytest.approx(JTEST["tone_dbfs"], abs=0.01)
    # the square wave's lines are the signal's own, beside the quarter-rate tone
    own = {l.cycles for l in s.lines if l.role == "own" and l.channel == "L"}
    tone = [l for l in s.lines if l.role == "tone" and l.channel == "L"]
    assert len(tone) == 1 and tone[0].freq == pytest.approx(rate / 4) and tone[0].cycles == 48
    assert {47, 49, 1} <= own
    assert not any("adaptation" in n for n in s.notes)


def test_jtest_16_bit_form_is_labelled_an_adaptation():
    want = ([hex16(h) for h in ("C000", "C000", "4000", "4000")] * 24
            + [hex16(h) for h in ("BFFF", "BFFF", "3FFF", "3FFF")] * 24)
    s = X.make(spec("jtest", 48000, bits=16))
    assert s.codes[:, 0].tolist() == want
    assert any("adaptation" in n for n in s.notes)
    assert s.figures.rms_dbfs == pytest.approx(JTEST["tone_dbfs"], abs=0.01)


def test_jtest_control_has_the_tone_and_no_250_hz():
    j = X.make(spec("jtest", 48000))
    c = X.make(spec("jtest-control", 48000))
    assert c.period == 192 and c.looped
    x = c.codes[:, 0]
    assert amp_at(x, 1) < 1e-9                                       # no 250 Hz line at all
    assert amp_at(j.codes[:, 0], 1) > 0.5                            # the J-test has one (about 0.64 LSB)
    assert amp_at(x, 48) == pytest.approx(amp_at(j.codes[:, 0], 48), rel=1e-9)
    assert not any(l.role == "own" for l in c.lines)
    assert c.codes[:, 0].tolist()[:4] == [-4194304, -4194304, 4194304, 4194304]


def test_jtest_is_undithered_whatever_the_spec_asks():
    a = X.make(spec("jtest", 48000, dither="tpdf", seed=3))
    b = X.make(spec("jtest", 48000, dither="off", seed=9))
    assert np.array_equal(a.codes, b.codes) and a.looped and b.looped
    assert np.array_equal(a.frames(1000, 500), b.frames(1000, 500))


# --- [design T23]: peaks between samples, the full-code square --------------------------------------------------------

@pytest.mark.parametrize("divisor", [4, 6, 8])
@pytest.mark.parametrize("bits", [16, 24])
def test_peaks_between_samples(divisor, bits):
    s = X.make(spec("peaks-between", 48000, bits=bits, params={"divisor": divisor}))   # never refused
    mc = (1 << (bits - 1)) - 1
    c = s.codes[:, 0]
    assert s.period == divisor and s.looped
    # the largest samples sit on the highest code (both signs); at a quarter of the rate every sample does
    assert np.abs(c).max() == mc and (c == mc).any() and (c == -mc).any()
    if divisor == 4:
        assert (np.abs(c) == mc).all()
    assert db(s.figures.true_peak / s.figures.largest_sample) == pytest.approx(PEAKS[divisor], abs=0.01)
    assert db(s.figures.true_peak) == pytest.approx(PEAKS[divisor], abs=0.01)
    assert db(s.figures.peak_formula) == pytest.approx(PEAKS[divisor], abs=0.01)
    assert s.lines[0].freq == pytest.approx(48000 / divisor)


def test_3k_at_48k_crest_midway_reads_low_by_samples():
    s = X.make(spec("peaks-between", 48000, params={"divisor": 16}))
    assert s.lines[0].freq == pytest.approx(3000.0)
    assert db(s.figures.largest_sample / s.figures.true_peak) == pytest.approx(-CREST_3K, abs=0.01)
    assert db(s.figures.true_peak / s.figures.peak_formula) == pytest.approx(0.0, abs=0.005)


def test_peaks_between_at_a_level_and_samples_that_do_not_fit():
    s = X.make(spec("peaks-between", 48000, level=0.0, params={"divisor": 4}))   # the same tone 3.01 dB lower
    assert db(s.figures.true_peak) == pytest.approx(0.0, abs=0.01)
    assert db(s.figures.largest_sample) == pytest.approx(-PEAKS[4], abs=0.01)
    with pytest.raises(ValueError):
        X.make(spec("peaks-between", 48000, level=4.0, params={"divisor": 4}))


@pytest.mark.parametrize("divisor", [2, 3, 5, 7])
def test_peaks_between_takes_only_even_divisors_of_four_or_more(divisor):
    # an odd divisor puts a sample on the opposite crest, above the highest code: it can never be built
    with pytest.raises(ValueError, match="even number of 4 or more"):
        X.make(spec("peaks-between", 48000, params={"divisor": divisor}))


def test_full_code_square_is_plus_3_01_dbfs():
    s = X.make(spec("headroom-square", 48000, bits=16, params={"fraction": 1.0}))
    assert s.figures.rms_dbfs == pytest.approx(3.01, abs=0.01)
    assert s.figures.largest_sample == pytest.approx(1.0, abs=1e-4)
    assert s.figures.true_peak > 1.1                                  # defined to ring over full scale: not refused
    assert s.period % 2 == 0


def test_square_is_even_and_refused_over_full_scale():
    s = X.make(spec("square", 48000, params={"half_period_frames": 120}))
    assert s.period == 240 and s.looped
    c = s.codes[:, 0]
    assert (c[:120] == c[0]).all() and (c[120:] == -c[0]).all() and c[0] > 0
    assert s.lines[0].role == "tone" and s.lines[0].freq == pytest.approx(200.0)
    assert {l.order for l in s.lines if l.channel == "L"} >= {1, 3, 5}
    # its own odd harmonics are the signal's [design 5.1], never "harmonic" lines a reading would count as the DAC's
    assert all(l.role == "own" for l in s.lines if l.order > 1) and not any(l.role == "harmonic" for l in s.lines)
    h = X.make(spec("headroom-square", 48000, params={"fraction": 0.5}))
    assert {l.role for l in h.lines if l.order > 1} == {"own"} and {l.order for l in h.lines} >= {1, 3, 5}
    # a square's peak between samples passes its samples, so one at full scale is an over by accident
    with pytest.raises(SignalRefused) as e:
        X.make(spec("square", 48000, level=0.0))
    assert e.value.code == "over_full_scale"


# --- Word-length signals [design 5.3, 6.2; AES17 6.7.3 b] -------------------------------------------------------------

@pytest.mark.parametrize("bits", [16, 24])
def test_toggle_has_the_right_single_bit(bits):
    for n in range(12, bits + 1):
        s = X.make(spec("toggle", 48000, bits=bits, params={"n_bits": n}))
        assert s.period == 4 and s.looped
        c = s.codes[:, 0].astype(np.int64)
        words = c & ((1 << bits) - 1)
        bit = 1 << (bits - n)
        assert words.tolist() == [bit, bit, 0, 0]
        assert bin(bit).count("1") == 1
        # a tone at a quarter of the rate
        assert any(l.freq == pytest.approx(12000.0) for l in s.lines)
    s = X.make(spec("toggle", 48000, bits=24))
    assert s.codes[:, 0].tolist() == [1, 1, 0, 0]                      # by default the last bit of the word
    with pytest.raises(ValueError):
        X.make(spec("toggle", 48000, bits=16, params={"n_bits": 17}))


def test_toggle_lower_edge_is_bit_two():
    s = X.make(spec("toggle", 48000, bits=16, params={"n_bits": 2}))
    assert s.codes[:, 0].tolist() == [16384, 16384, 0, 0] and s.figures.true_peak <= 1.0
    # the sign bit alone would pass full scale between samples: not offered, and said plainly (not an over refused)
    with pytest.raises(ValueError, match="2 to 16") as e:
        X.make(spec("toggle", 48000, bits=16, params={"n_bits": 1}))
    assert not isinstance(e.value, SignalRefused)
    with pytest.raises(ValueError):
        X.make(spec("toggle", 48000, bits=16, params={"n_bits": 0}))
    with pytest.raises(ValueError, match="2 to 24"):
        X.toggle_code(24, 1)


def test_sublsb_tone_is_minus_110_dbfs_undithered():
    s = X.make(spec("sublsb", 48000, bits=24))
    assert s.figures.rms_dbfs == pytest.approx(-110.0, abs=0.05)
    assert s.looped
    assert s.lines[0].freq == pytest.approx(997.0) and math.gcd(s.lines[0].cycles, s.period) == 1
    assert np.abs(s.codes).max() <= 27                                # 26.5 LSB peak
    with pytest.raises(ValueError):                                   # under half an LSB: no codes
        X.make(spec("sublsb", 48000, bits=16))


def test_lowbits_on_its_offset_keeps_to_the_lowest_four_bits():
    s = X.make(spec("lowbits", 48000, bits=24))
    ideal = s.ideal[:, 0]
    assert ideal.min() >= 0.3 - 1e-9 and ideal.max() <= 15.3 + 1e-9
    c = s.codes[:, 0]
    assert c.min() >= 0 and c.max() <= 15
    assert not (c.astype(np.int64) >> 4).any()                        # nothing above bit 4
    assert set(np.unique(c).tolist()) == set(range(16))               # every code of the four bits
    assert s.looped


def test_lowbits_generalised_and_without_offset():
    s = X.make(spec("lowbits", 48000, params={"low_bits": 6}))
    c = s.codes[:, 0]
    assert c.min() >= 0 and c.max() <= 63 and not (c.astype(np.int64) >> 6).any()
    assert s.ideal[:, 0].min() >= 0.3 - 1e-9 and s.ideal[:, 0].max() <= 64 - 0.7 + 1e-9
    n = X.make(spec("lowbits", 48000, params={"offset": False}))
    cn = n.codes[:, 0]
    assert cn.min() < 0 < cn.max() and np.abs(cn).max() <= 8
    assert abs(n.ideal[:, 0].mean()) < 1e-6


def test_lowlevel_undithered_three_levels_at_16_bits_and_the_24_bit_form():
    s = X.make(spec("lowlevel-undithered", 48000, bits=16))
    c = s.codes[:, 0]
    assert set(np.unique(c).tolist()) == {-1, 0, 1}                   # three levels of code
    assert s.lines[0].freq == pytest.approx(1000.0)                   # 1 kHz exactly: not moved
    assert db(s.lines[0].amp) == pytest.approx(-90.31, abs=0.01)
    s24 = X.make(spec("lowlevel-undithered", 48000, bits=24))
    assert s24.figures.rms_dbfs == pytest.approx(-90.31, abs=0.01)
    s5 = X.make(spec("lowlevel-undithered", 44100, bits=16, params={"levels": 5}))
    assert set(np.unique(s5.codes[:, 0]).tolist()) == {-2, -1, 0, 1, 2}
    with pytest.raises(ValueError):
        X.make(spec("lowlevel-undithered", 48000, level=-90.31, params={"levels": 3}))


# --- Low-level waveforms [design 5.3, 10.2 X6 to X8] ------------------------------------------------------------------

def test_staircase_has_ten_steps_of_five_cycles_then_zero():
    h = 24
    s = X.make(spec("staircase", 48000, bits=16, params={"half_period_frames": h, "record_s": 1.4}))
    c = s.codes[:, 0]
    step = 2 * h * 5
    for a in range(1, 11):
        seg = c[(a - 1) * step: a * step]
        cyc = np.concatenate([np.full(h, a), np.full(h, -a)])
        assert seg.tolist() == np.tile(cyc, 5).tolist()
    rest = c[10 * step:]
    assert rest.size >= step and not rest.any()
    assert s.looped and s.period >= 11 * step
    assert G.mains_clear(48000, s.period, record_s=1.4)


@pytest.mark.parametrize("rate", [44100, 48000, 96000])
def test_staircase_and_impulse_defaults_keep_clear_of_the_mains(rate):
    # [design 8.3]: both are read as their average over periods, so their period obeys [design 5.1] by default, given
    # only the record
    s = X.make(spec("staircase", rate, params={"record_s": 10.0}))
    assert G.mains_clear(rate, s.period, record_s=10.0)
    assert G.mains_clearance_bins(rate, s.period, record_s=10.0) > 3.0
    h = int(round(rate / 500.0))                                         # 250 Hz: an even number of samples
    assert not s.codes[10 * 10 * h:, 0].any() and s.codes[:, 0].max() == 10
    i = X.make(spec("impulse", rate, params={"record_s": 1.4}))
    assert G.mains_clear(rate, i.period, record_s=1.4)
    assert abs(i.period - 0.05 * rate) <= 0.15 * rate * 0.05             # near the 50 ms asked
    assert any("moved from" in n and str(i.period) in n for n in i.notes)  # the interval used is printed
    assert i.codes[0, 0] == 2 ** 23 - 1 and not i.codes[1:, 0].any()
    # the record is required, and one too short for the staircase says so
    for kind in ("staircase", "impulse"):
        with pytest.raises(ValueError, match="record_s"):
            X.make(spec(kind, rate))
    with pytest.raises(ValueError, match="longer record"):
        X.make(spec("staircase", rate, params={"record_s": 1.4}))


def test_staircase_period_kept_clear_of_the_mains_when_the_record_is_given():
    s = X.make(spec("staircase", 48000, params={"half_period_frames": 24, "record_s": 10.0}))
    assert s.period >= 11 * 240
    assert G.mains_clear(48000, s.period, record_s=10.0)
    assert not s.codes[10 * 240:, 0].any()


def test_offset_tone_crosses_its_transition():
    s = X.make(spec("offset-tone", 48000, bits=24, dither="off", level=-120.0))
    c = s.codes[:, 0]
    assert s.looped
    assert c.min() <= (1 << 22) - 1 and c.max() >= 1 << 22             # both sides of 0x3FFFFF / 0x400000
    assert any("23 bits change" in n for n in s.notes)
    t = X.make(spec("offset-tone", 48000, bits=16, dither="off", params={"offset_lsb": -0.5}))
    assert set(np.unique(t.codes[:, 0])) >= {-1, 0}
    d = X.make(spec("offset-tone", 48000, bits=16))                     # dithered by default
    assert not d.looped


# --- the offset in fractions of full scale [design 10.2 X8] ----------------------------------------------

def _offset(bits, dither="off", **params):
    return X.make(spec("offset-tone", 48000, bits=bits, dither=dither, params=params))


def test_offset_tone_default_fractions_are_the_owners_three():
    # half, a quarter and an eighth of full scale, in that order: the program's defaults for [design 10.2 X8]
    assert X.OFFSET_TONE_FRACTIONS == (0.5, 0.25, 0.125)
    assert X.OFFSET_TONE_RANGE == (-1.0, 1.0)


@pytest.mark.parametrize("bits", [16, 24])
@pytest.mark.parametrize("dither", ["off", "tpdf"])
def test_offset_in_fractions_of_full_scale_gives_the_codes_of_the_equal_lsbs(bits, dither):
    top = 2 ** (bits - 1)
    for f in X.OFFSET_TONE_FRACTIONS + (-0.5,):
        a = _offset(bits, dither, offset=f)
        b = _offset(bits, dither, offset_lsb=f * top)
        assert np.array_equal(a.codes, b.codes), (bits, dither, f)
        assert X.offset_param_lsb(a.spec) == (f * top, "offset")
        # the DC of the codes over a whole period is the offset, within an LSB (the tone sums to nothing over it)
        for ch in (0, 1):
            assert abs(float(a.codes[:, ch].mean()) - f * top) <= 1.0, (bits, dither, f, ch)


def test_offset_and_offset_lsb_together_are_refused_and_the_range_is_kept():
    with pytest.raises(ValueError, match="not both"):
        _offset(16, offset=0.5, offset_lsb=100)
    for bad in (1.5, -1.0001, 2.0):
        with pytest.raises(ValueError):
            _offset(16, offset=bad)


@pytest.mark.parametrize("bits", [16, 24])
@pytest.mark.parametrize("dither", ["off", "tpdf"])
@pytest.mark.parametrize("f", [1.0, -1.0])
def test_offset_of_full_scale_is_lowered_under_it_with_a_note(bits, dither, f):
    s = _offset(bits, dither, offset=f)
    hi, lo = 2 ** (bits - 1) - 1, -(2 ** (bits - 1))
    # every pass of the dither, not only the first, stays inside the codes (never clipped [design 5.1])
    fr = s.frames(0, 40 * s.period)
    assert int(fr.max()) <= hi and int(fr.min()) >= lo, (int(fr.min()), int(fr.max()))
    assert int(s.codes.max()) <= hi and int(s.codes.min()) >= lo
    assert s.figures.true_peak <= 1.0
    lowered = [n for n in s.notes if "lowered to" in n]
    assert len(lowered) == 1 and lowered[0].startswith("The offset asked, " + ("+1" if f > 0 else "−1")), s.notes
    # lowered only as far as it must be: the -60 dBFS tone's peak (about 0.001 of full scale) and the dither's LSB
    dc = float(s.codes[:, 0].mean()) / 2 ** (bits - 1)
    assert 0.998 <= abs(dc) < 1.0 and math.copysign(1.0, dc) == f, dc
    # half of full scale needs no lowering
    assert not any("lowered" in n for n in _offset(bits, dither, offset=0.5 * f).notes)
    # the room left: the highest code (or the lowest) less the tone's peak, less TPDF dither's 1 LSB peak when dithered
    amp = 10.0 ** (-60.0 / 20.0) * 2 ** (bits - 1)
    d = 1.0 if dither == "tpdf" else 0.0
    assert X.offset_limits(bits, amp, dither == "tpdf") == pytest.approx((lo + amp + d, hi - amp - d), abs=1e-9)


def test_slow_sweep_peaks_and_the_tone_under_it():
    peaks = X.slow_sweep_peaks(24, under_tone=True)
    fs = full_scale(24)
    dbs = [db(p / fs) for p in peaks]
    assert all(b > a for a, b in zip(dbs, dbs[1:]))
    assert peaks[0] == pytest.approx(4.0)                              # from a few LSB
    dense = [d for d in dbs if -60.0 - 1e-6 <= d <= -20.0 + 1e-6]
    assert len(dense) == 21                                           # 2 dB steps from -60 to -20 dBFS
    below = [d for d in dbs if d < -60.0 - 1e-6]
    assert [b - a for a, b in zip(below[1:], below[2:] + [-60.0])] == pytest.approx([6.0] * (len(below) - 1))
    s = X.make(spec("slow-sweep", 48000, params={"peak_lsb": peaks[-1], "under_tone": True}))   # the top: not refused
    assert s.figures.true_peak <= 1.0
    assert s.period == 48000 and not s.looped
    freqs = sorted(round(l.freq, 6) for l in s.lines if l.channel == "L")
    assert freqs == [1.0, 997.0]
    with pytest.raises(SignalRefused):
        X.make(spec("slow-sweep", 48000, params={"peak_lsb": fs, "under_tone": True}))
    with pytest.raises(ValueError):
        X.make(spec("slow-sweep", 48000, freq=2.0))


# --- Headroom, impulse [design 5.3; Dunn AN-5 p.100] ------------------------------------------------------------------

def test_headroom_mls_is_a_maximum_length_sequence():
    b = X.mls_bits()
    assert b.size == 32767 and int(b.sum()) == 16384                  # 2**14 ones, 2**14 - 1 zeros
    # every 15-bit window differs: the register went through every non-zero state
    w = np.zeros(b.size, dtype=np.int64)
    ext = np.concatenate([b, b[:14]]).astype(np.int64)
    for i in range(15):
        w = (w << 1) | ext[i:i + b.size]
    assert np.unique(w).size == 32767 and 0 not in w
    s = X.make(spec("headroom-mls", 48000, bits=16, params={"fraction": 0.5}))
    c = s.codes[:, 0]
    assert s.period == 32767 and set(np.unique(c).tolist()) == {-16384, 16384}
    assert s.figures.true_peak > 2.0 * s.figures.largest_sample         # rings far over its samples: not refused


def test_impulse_one_full_scale_sample_per_interval():
    s = X.make(spec("impulse", 48000, bits=16, params={"interval_frames": 480, "record_s": 1.4}))
    c = s.codes[:, 0]
    assert s.period != 480 and abs(s.period - 480) <= 240               # 480 frames lands 100 Hz on a bin: moved
    assert G.mains_clear(48000, s.period, record_s=1.4)
    assert c[0] == 32767 and not c[1:].any()
    w = X.make(spec("impulse", 48000, bits=16, params={"interval_frames": 480, "offset_lsb": 1, "record_s": 1.4}))
    cw = w.codes[:, 0]
    assert cw[0] == 32767 and (cw[1:] == 1).all()
    assert s.figures.true_peak <= 1.0
    k = X.make(spec("impulse", 48000, params={"interval_frames": s.period, "record_s": 1.4}))   # already clear: kept
    assert k.period == s.period and not any("moved" in n for n in k.notes)


# --- Noise and multitones [design 5.3] --------------------------------------------------------------------------------

@pytest.mark.parametrize("level,bits", [(-20.0, 24), (-30.0, 16)])
def test_noise_level_and_four_sigma_limit(level, bits):
    s = X.make(spec("noise", 48000, bits=bits, level=level, params={"record_s": 2.0}))
    fs = full_scale(bits)
    assert s.figures.rms_dbfs == pytest.approx(level, abs=0.1)
    x = s.ideal[:, 0]
    sigma = math.sqrt(float(np.mean(x * x)))
    assert rms_dbfs(x / fs) == pytest.approx(level, abs=1e-6)
    assert np.abs(x).max() <= 4.0 * sigma * (1 + 1e-9)                # nothing beyond four standard deviations
    c = s.codes[:, 0].astype(np.float64)
    assert np.abs(c).max() <= 4.0 * math.sqrt(float(np.mean(c * c))) + 1.5
    assert G.mains_clear(48000, s.period, record_s=2.0)


def test_low_level_dithered_noise_states_the_noise_and_the_codes():
    # [design 5.3]: the level is the noise's own RMS (as a tone's is its amplitude); at -90 dBFS, 16 bits, the dither
    # and the rounding (1/4 LSB squared together) lift the codes about 1.7 dB, and the note gives both figures
    s = X.make(spec("noise", 48000, bits=16, level=-90.0, params={"record_s": 2.0}))
    fs = full_scale(16)
    assert rms_dbfs(s.ideal[:, 0] / fs) == pytest.approx(-90.0, abs=0.1)
    sigma2 = float(np.mean(s.ideal[:, 0] ** 2))
    model = 10.0 * math.log10((sigma2 + 0.25) / (fs * fs / 2.0))
    assert s.figures.rms_dbfs == pytest.approx(model, abs=0.1)
    assert s.figures.rms_dbfs - (-90.0) > 1.0
    first = s.notes[0]
    assert "−90 dBFS RMS" in first and "−88.3 dBFS RMS" in first and "codes as sent" in first
    # at a level where they agree, one figure is enough
    t = X.make(spec("noise", 48000, bits=16, level=-30.0, params={"record_s": 2.0}))
    assert "codes as sent" not in t.notes[0]


def test_noise_band_limits_and_refusals():
    s = X.make(spec("noise", 48000, dither="off", params={"record_s": 2.0, "lo_hz": 1000.0, "hi_hz": 5000.0}))
    x = s.ideal[:, 0]
    Xf = np.abs(np.fft.rfft(x)) ** 2
    f = np.arange(Xf.size) * 48000.0 / s.period
    inside = (f >= 1000.0) & (f <= 5000.0)
    assert Xf[~inside].sum() < 1e-4 * Xf[inside].sum()                 # clipping leaves under -40 dB outside the band
    assert s.looped and s.lines == ()
    with pytest.raises(ValueError):                                     # the averaged record is required when periodic
        X.make(spec("noise", 48000))
    with pytest.raises(SignalRefused) as e:                             # four standard deviations past full scale
        X.make(spec("noise", 48000, level=-6.0, params={"record_s": 2.0}))
    assert e.value.code == "over_full_scale"
    n = X.make(spec("noise", 48000, params={"periodic": False, "record_s": 0.2}))
    assert n.period == 9600


def test_noise_is_gaussian_up_to_its_limit():
    s = X.make(spec("noise", 48000, dither="off", params={"periodic": False}))   # one reading's 1.4 s
    assert s.period == 67200
    x = s.ideal[:, 0]
    sigma = math.sqrt(float(np.mean(x * x)))
    assert float(np.mean(x ** 4)) / sigma ** 4 == pytest.approx(3.0, abs=0.15)   # a Gaussian's kurtosis
    assert np.abs(x).max() == pytest.approx(4.0 * sigma, rel=1e-9)               # the tail reaches the limit
    assert abs(float(np.mean(np.abs(x) > 2.0 * sigma)) - 0.0455) < 0.005        # and 4.55 % lie past two


def test_noise_seed_and_independent_channels():
    a = X.make(spec("noise", 48000, dither="off", params={"record_s": 2.0}))
    b = X.make(spec("noise", 48000, dither="off", seed=2, params={"record_s": 2.0}))
    assert not np.array_equal(a.codes, b.codes) and a.digest != b.digest
    i = X.make(spec("noise", 48000, dither="off", params={"record_s": 2.0, "independent": True}))
    assert not np.array_equal(i.codes[:, 0], i.codes[:, 1])
    assert np.array_equal(a.codes[:, 0], a.codes[:, 1])


def test_multitone_has_a_tone_on_each_channel_the_other_lacks():
    s = X.make(spec("multitone", 48000, level=-10.0, params={"record_s": 2.0}))
    L = {l.cycles for l in s.lines if l.channel == "L"}
    R = {l.cycles for l in s.lines if l.channel == "R"}
    assert len(L - R) == 1 and len(R - L) == 1 and len(L & R) == 31
    # each tone is where its line says, in the codes as sent
    for ch, ks in ((0, L - R), (1, R - L)):
        k = next(iter(ks))
        x = s.ideal[:, ch]
        other = s.ideal[:, 1 - ch]
        assert amp_at(x, k) == pytest.approx(s.lines[0].amp * full_scale(24), rel=1e-6)
        assert amp_at(other, k) < 1e-6
    assert db(true_peak(s.ideal[:, :] / full_scale(24))) == pytest.approx(-10.0, abs=0.01)
    assert G.mains_clear(48000, s.period, record_s=2.0)
    # [design 5.1]: every tone's cycles share no factor with the period (2981 = 11 x 271 at 48 kHz in 2 s)
    assert s.period == 2981
    assert all(math.gcd(l.cycles, s.period) == 1 for l in s.lines)
    # phases keep the crest low: well under the sum of the amplitudes
    a = s.lines[0].amp
    assert true_peak(s.ideal[:, 0] / full_scale(24)) < 0.4 * a * len(L)


def test_multitone_given_frequencies():
    s = X.make(spec("multitone", 48000, dither="off",
                    params={"record_s": 2.0, "freqs": [100.0, 1000.0, 3000.0, 10000.0], "unique": [500.0, 5000.0]}))
    fl = sorted(l.freq for l in s.lines if l.channel == "L")
    fr = sorted(l.freq for l in s.lines if l.channel == "R")
    bin_hz = 48000.0 / s.period
    assert len(fl) == 5 and len(fr) == 5
    assert min(abs(f - 500.0) for f in fl) <= bin_hz / 2 and min(abs(f - 500.0) for f in fr) > bin_hz
    assert min(abs(f - 5000.0) for f in fr) <= bin_hz / 2 and min(abs(f - 5000.0) for f in fl) > bin_hz
    assert all(math.gcd(l.cycles, s.period) == 1 for l in s.lines)
    # a frequency on a bin that shares a factor is moved to the nearest that doesn't, and the move is printed
    m = X.make(spec("multitone", 48000, dither="off",
                    params={"record_s": 2.0, "freqs": [11 * 48000.0 / 2981, 1000.0], "unique": [500.0, 5000.0]}))
    assert m.period == 2981 and all(math.gcd(l.cycles, m.period) == 1 for l in m.lines)
    cyc = {l.cycles for l in m.lines if l.channel == "L"}
    assert 11 not in cyc and {10, 62} <= cyc                             # 11 cycles: 10 and 12 are as near; the lower
    assert any("share no factor" in n for n in m.notes)
    with pytest.raises(ValueError):
        X.make(spec("multitone", 48000))                                 # record_s required


# --- Every kind -------------------------------------------------------------------------------------------------------

def _all_specs():
    p = {"noise": {"record_s": 1.4}, "multitone": {"record_s": 2.0}, "staircase": {"record_s": 10.0},
         "impulse": {"record_s": 1.4}}
    return [spec(k, 48000, params=p.get(k, {})) for k in X.KINDS]


def test_every_kind_is_made_deterministic_and_digested():
    seen = set()
    for sp in _all_specs():
        a = X.make(sp)
        b = X.make(sp)
        assert isinstance(a, PcmSignal) and a.spec == sp
        assert np.array_equal(a.codes, b.codes) and a.digest == b.digest
        assert a.digest == digest(sp, a.codes) and a.digest.startswith("sha256:")
        assert a.codes.dtype == np.int32 and a.codes.shape == (a.period, 2)
        assert a.ideal.shape == (a.period, 2)
        assert a.rounding == "nearest, ties to even"
        assert a.notes and all(isinstance(n, str) and "e-" not in n and "e+" not in n for n in a.notes)
        assert a.looped == (sp.kind not in ("offset-tone", "slow-sweep", "noise", "multitone") or sp.dither == "off")
        seen.add(sp.kind)
    assert seen == set(X.KINDS)


# sha256 of the codes (int32, little-endian, C order) of one spec per kind at 48 kHz, from a checked run. If the noise
# stream, the phase search, the register's start, the rounding or a period rule changes, these change, and every stored
# result's digest no longer matches the signal remade from its spec ([design 5.1]: the same description, the same
# codes). The J-test, toggle, square, staircase and impulse values were also recomputed from their definitions by hand.
GOLDEN = {
    "jtest": "f611ca89b92741e12a52b358e7c59afba9cb6ee496b441df395647058b58a33f",
    "toggle": "e2f4af86234f23860ceebc749776478462c7442464da93cbcbbb5a5cdac87272",
    "staircase": "6a65c0df8c85f688bedb6914b55a65406f256153e04485b4c7bf6c1d78eaf2d5",
    "headroom-mls": "bd6d29dc9a773e5e40b550f2286b7b43f35b9081bffc0ef79ef389708254a53b",
    "noise": "63807a61734542b2d4f611c7e521d9bccf1a37e575aceab9e2167932687ee5ef",
    "multitone": "6675f0ae7ed239eec97a0165097a5f1199947101e5826b88d3934ccd19172424",
    "offset-tone": "dd75538862cd633b00a8e1e6ad0fdb71ff0f0137b69ce5e8c9ef95fc0e40082d",
    "impulse": "8ec9fa5531eb5dfc6f406416301db4852d52898be7364ec6e9cddc955b84c105",
    "square": "89fc79a36a075a3797a224b2f068ce81cfb6d5f7b701b7882e74d6319cd1470d",
}


def _golden_specs():
    return {
        "jtest": spec("jtest", 48000),
        "toggle": spec("toggle", 48000, bits=16, params={"n_bits": 12}),
        "staircase": spec("staircase", 48000, bits=16, params={"record_s": 10.0}),
        "headroom-mls": spec("headroom-mls", 48000, bits=16, params={"fraction": 0.5}),
        "noise": spec("noise", 48000, seed=1, params={"record_s": 1.4}),
        "multitone": spec("multitone", 48000, params={"record_s": 2.0}),
        "offset-tone": spec("offset-tone", 48000, bits=16, seed=1),
        "impulse": spec("impulse", 48000, params={"record_s": 1.4}),
        "square": spec("square", 48000),
    }


def test_digests_are_stable():
    for name, sp in _golden_specs().items():
        s = X.make(sp)
        got = hashlib.sha256(np.ascontiguousarray(s.codes, dtype="<i4").tobytes()).hexdigest()
        assert (name, got) == (name, GOLDEN[name])
        assert s.digest == digest(sp, s.codes)
    assert set(GOLDEN) == set(_golden_specs())


def _sha(s):
    return hashlib.sha256(np.ascontiguousarray(s.codes, dtype="<i4").tobytes()).hexdigest()


def test_golden_digests_catch_a_changed_rule(monkeypatch):
    # planted faults: a different noise stream, a different register start, a different rounding rule
    g = _golden_specs()
    monkeypatch.setattr(X, "NOISE_STREAM", X.NOISE_STREAM + 1)
    assert _sha(X.make(g["noise"])) != GOLDEN["noise"]
    orig = X.mls_bits
    monkeypatch.setattr(X, "mls_bits", lambda: orig(15, (15, 1)))
    assert _sha(X.make(g["headroom-mls"])) != GOLDEN["headroom-mls"]
    monkeypatch.setattr(X, "RULE", "floor")
    assert _sha(X.make(g["offset-tone"])) != GOLDEN["offset-tone"]


def test_kinds_match_the_model_and_the_contract():
    from dac.model import KINDS_PCM
    assert set(X.KINDS) <= set(KINDS_PCM)
    assert set(X.KINDS) == {"jtest", "jtest-control", "toggle", "sublsb", "lowbits", "lowlevel-undithered",
                            "staircase", "offset-tone", "slow-sweep", "peaks-between", "headroom-square",
                            "headroom-mls", "impulse", "square", "noise", "multitone"}


def test_dithered_passes_follow_the_model():
    s = X.make(spec("offset-tone", 48000, bits=16))
    assert not s.looped
    f0 = s.frames(0, s.period)
    assert np.array_equal(f0, s.codes)                                   # pass 0 is codes
    f1 = s.frames(s.period, s.period)
    q = D.clip_codes(D.quantise(s.ideal + D.pass_dither(s.spec.seed, 1, s.period, 2)), 16)
    assert np.array_equal(f1, q.astype(np.int32)) and not np.array_equal(f1, f0)
    # an undithered signal tiles
    j = X.make(spec("jtest", 48000))
    assert np.array_equal(j.frames(190, 4), np.vstack([j.codes[190:], j.codes[:2]]))


def test_undriven_channel():
    s = X.make(spec("jtest", 48000, channels="L", zero="dither"))
    assert s.looped and not s.codes[:, 1].any()
    assert any("undriven" in n for n in s.notes)
    n = X.make(spec("noise", 48000, channels="R", zero="dither", params={"record_s": 1.4}))
    assert n.codes[:, 0].any() and np.abs(n.codes[:, 0]).max() <= 1      # dither alone on the left
    assert all(l.channel == "R" for l in n.lines)
    z = X.make(spec("noise", 48000, channels="R", zero="codes", params={"record_s": 1.4}))
    assert not z.codes[:, 0].any() and not z.frames(z.period, z.period)[:, 0].any()


def test_unknown_kind_and_dsd_are_refused():
    with pytest.raises(SignalRefused) as e:
        X.make(spec("sine", 48000))
    assert e.value.code == "unknown_kind"
    with pytest.raises(ValueError):
        X.make(spec("jtest", 2822400, bits=1, fmt="dsd"))


def test_the_kinds_defined_over_full_scale_are_one_list():
    # The library's door and this module both exempt these kinds from the over-full-scale refusal: one list, so the
    # two can never disagree (a kind exempt in one and refused by the other).
    import dac.signals as S
    assert X.DEFINED_OVER is S.OVER_FULL_SCALE_KINDS
    assert set(X.DEFINED_OVER) == {"peaks-between", "headroom-square", "headroom-mls"}
    assert set(X.DEFINED_OVER) <= set(X.KINDS)
