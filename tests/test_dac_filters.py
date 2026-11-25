"""dac.filters: AES17's filters as filters [design T4], the weighting and detector values [design T20, Decision 13],
the notch [AES17 5.2.8; design Decision 8], the pass masks [AES17 5.2.5, 5.2.6], de-emphasis [design Appendix B] and
the third-octave grid [AES17 5.4, Table 3, which refers to IEC 61260-1].

Where the expected figures come from: the 468 network's response, from the components of its Fig. 1a, and the spot
values of its Table 1 [BS.468-4 §1, Fig. 1a, Table 1], computed here independently of the program's curve; CCIR-RMS
as 468 less 5.63 dB [AES17 5.2.7] (the program uses 5.629 dB, the network's own value at 2 kHz [design Appendix B]);
A-weighting from IEC 61672-1's closed form and table; white noise weighted against unweighted, the
dithered 16-bit dynamic range and the de-emphasis figures [design Appendix B; design T20]; the notch's Q as centre
over the -3 dB width [AES17 5.2.8] and its 0.87 dB off a second harmonic at Q 1.41 [design 10.1, the 5.2.8 row],
which is |1 - 4| / sqrt(9 + (2 / 1.41)^2) of a second-order notch; the masks' edges [AES17 5.2.5, 5.2.6].
"""
import math

import numpy as np
import pytest

from dac import filters as F
from dac import spectra as S

from dac.checkvalues import B


def db(x):
    return 10 * math.log10(x)


def flat(fs, n, per_hz=1.0):
    """A spectrum of white noise with no scatter: per_hz V^2 per hertz in every bin."""
    f = np.fft.rfftfreq(n, 1 / fs)
    p = np.full(len(f), per_hz * fs / n)
    p[0] *= 0.5                     # DC and half the rate hold half a bin's cell each
    p[-1] *= 0.5
    return S.Spec(f, p, np.sqrt(p), fs, n, "rect", 1.0)


# ---- [design T20, Decision 13]: weightings ---------------------------------------------------------------------------

def test_weighting_names():
    assert F.WEIGHTINGS == ("none", "A", "468", "CCIR-RMS")
    f = np.array([20.0, 1000.0, 20000.0])
    assert np.all(F.weighting("none", f) == 1.0)
    assert np.all(F.weighting(None, f) == 1.0)
    with pytest.raises(ValueError):
        F.weighting("ARM", f)              # the program's own name is not one of AES17's [AES17 5.2.7]
    with pytest.raises(ValueError):
        F.weighting("C", f)


def test_468_network_against_1_khz():
    # +5.629 dB at 2 kHz and +12.217 dB at 6.3 kHz [design Appendix B], the network's own values; Table 1 rounds
    # them to +5.6 and +12.2 [BS.468-4 Table 1]
    for hz, want in B["w468_db"].items():
        got = float(F.weighting_db("468", [float(hz)])[0] - F.weighting_db("468", [1000.0])[0])
        assert got == pytest.approx(want, abs=0.001), hz
    assert float(F.weighting_db("468", [1000.0])[0]) == pytest.approx(0.0, abs=1e-9)


def test_ccir_rms_is_468_less_5_629_db_everywhere():
    f = np.geomspace(20, 40000, 200)
    d = F.weighting_db("468", f) - F.weighting_db("CCIR-RMS", f)
    # [AES17 5.2.7] says 5.63 dB; 5.629 is the network's own gain at 2 kHz [design Appendix B, design T20]
    assert np.allclose(d, 5.629, atol=0.001)
    assert float(F.weighting_db("CCIR-RMS", [2000.0])[0]) == pytest.approx(0.0, abs=1e-9)


# ITU-R BS.468-4 section 1: the weighting is the theoretical response of the passive network of its Fig. 1a, a ladder
# between a 600 ohm source and a 600 ohm load, with the component values the figure gives. The test computes that
# response itself, from the components, and shares nothing with the program's curve.
BS468_FIG_1A = {"source_ohm": 600.0, "load_ohm": 600.0,
                "ladder": (("shunt C", 13.85e-9), ("series L", 12.88e-3), ("shunt C", 26.82e-9), ("series C", 33.06e-9),
                           ("shunt C", 9.21e-9), ("series L", 26.49e-3), ("shunt C", 31.47e-9))}

# Five points of BS.468-4 section 1, Table 1: frequency (Hz), response against 1 kHz (dB), and its tolerance below and
# above (dB). 31.5 Hz, 100 Hz, 6.3 kHz and 20 kHz are four of the points its note (1) says define the tolerance mask
# (Fig. 2); 6.3 kHz has no tolerance, so it is held to the table's own rounding to 0.1 dB (the network gives +12.217,
# [design Decision 13]'s check value B["w468_db"]); at 31.5 kHz only an upper limit is given. These spots only say the
# curve is the recommendation's in its broad shape: what holds it everywhere is the network check, to 0.001 dB.
BS468_SPOTS = ((31.5, -29.9, 2.0, 2.0), (100.0, -19.8, 1.0, 1.0), (6300.0, 12.2, 0.05, 0.05),
               (20000.0, -22.2, 2.0, 2.0), (31500.0, -42.7, math.inf, 2.8))


def _bs468_network(f, fig=BS468_FIG_1A):
    """The voltage across the load over the source's open-circuit voltage, for the network of BS.468-4's Fig. 1a,
    from its chain (ABCD) matrices: a series impedance Z is [[1, Z], [0, 1]], a shunt admittance Y [[1, 0], [Y, 1]]."""
    s = 2j * np.pi * np.asarray(f, dtype=float)
    one, zero = np.ones_like(s), np.zeros_like(s)
    m = (one, fig["source_ohm"] * one, zero, one)
    for kind, v in fig["ladder"]:
        z = {"series L": s * v, "series C": 1.0 / (s * v)}.get(kind)
        el = (one, z, zero, one) if z is not None else (one, zero, s * v, one)
        m = (m[0] * el[0] + m[1] * el[2], m[0] * el[1] + m[1] * el[3], m[2] * el[0] + m[3] * el[2],
             m[2] * el[1] + m[3] * el[3])
    r = fig["load_ohm"]
    return np.abs(r / (m[0] * r + m[1]))


def _iec61672_a(f):
    """IEC 61672-1's A-weighting in closed form (its poles 20.6, 107.7, 737.9 and 12194 Hz): a voltage gain."""
    f2 = np.asarray(f, dtype=float) ** 2
    return 12194.0 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2))
                                     * (f2 + 12194.0 ** 2))


def _468_spots_hold(weighting_db):
    """The curve inside BS.468-4's Table 1 tolerances at the five spot frequencies, and 0 dB at 1 kHz."""
    assert abs(float(weighting_db([1000.0])[0])) < 1e-9
    for hz, want, below, above in BS468_SPOTS:
        got = float(weighting_db([hz])[0])
        assert want - below <= got <= want + above, (hz, got)


def _468_network_holds(weighting_db, fig=BS468_FIG_1A):
    """[design Decision 13]: the network's own response governs, to 0.001 dB across the band [design 10.1; AES17 5.2.7],
    6.3 kHz included."""
    assert float(weighting_db([6300.0])[0]) == pytest.approx(B["w468_db"][6300], abs=0.001)
    f = np.geomspace(20, 40000, 400)
    net = 20 * np.log10(_bs468_network(f, fig) / _bs468_network(1000.0, fig))
    assert np.max(np.abs(weighting_db(f) - net)) < 0.001


def test_t4_468_against_the_recommendations_network_and_table():
    w = lambda f: F.weighting_db("468", f)                     # noqa: E731
    _468_spots_hold(w)
    _468_network_holds(w)


def _shifted(scale):
    """The program's curve read at `scale` times the frequency, put back to 0 dB at 1 kHz."""
    return lambda f: F.weighting_db("468", np.asarray(f, dtype=float) * scale) - F.weighting_db("468", [1000.0 * scale])[0]


@pytest.mark.parametrize("fault,spots_catch", [
    (lambda f: F.weighting_db("CCIR-RMS", f), True),                       # normalised at 2 kHz, not 1 kHz
    (lambda f: F.weighting_db("A", f), True),                              # another weighting altogether
    (_shifted(1.02), True),                                                # the frequency scale 2 % out
    (lambda f: 2.0 * F.weighting_db("468", f), True),                      # a voltage gain read as a power gain
    (lambda f: 0.5 * F.weighting_db("468", f), True),                      # ... and the other way round
    (lambda f: F.weighting_db("468", f) + 0.3 * np.log10(np.asarray(f, dtype=float) / 1000.0), True),  # a tilt
    (lambda f: F.weighting_db("468", f) - 1.0 * (np.asarray(f, dtype=float) > 10000.0), False),  # 1 dB off up high
    (lambda f: F.weighting_db("468", f) + 0.6 * ((np.asarray(f, dtype=float) > 1500.0)
                                                 & (np.asarray(f, dtype=float) < 5500.0)), False),  # +0.6 dB mid-band
    (lambda f: F.weighting_db("468", f) - 0.8 * ((np.asarray(f, dtype=float) > 150.0)
                                                 & (np.asarray(f, dtype=float) < 900.0)), False),   # -0.8 dB lower down
])
def test_t4_468_checks_catch_a_wrong_curve(fault, spots_catch):
    """Each planted curve fails the network check, which is what holds the curve to the recommendation. The five spot
    frequencies catch the gross ones on their own; they do not stand in for the whole table (a fault confined to a band
    between them passes them: the network check catches it, as the last case shows, 1 dB low above 10 kHz, which was
    inside the table's tolerances too, and the mid-band cases below)."""
    with pytest.raises(AssertionError):
        _468_network_holds(fault)
    if spots_catch:
        with pytest.raises(AssertionError):
            _468_spots_hold(fault)
    else:
        _468_spots_hold(fault)


def test_t4_468_network_check_catches_a_component_one_percent_out():
    """BS.468-4's Fig. 1a allows 1 % on each component for Table 1's tolerances; the program's curve is the network's
    nominal response, so a ladder with one capacitor 1 % out is told apart from it."""
    ladder = list(BS468_FIG_1A["ladder"])
    ladder[3] = ("series C", ladder[3][1] * 1.01)
    off = dict(BS468_FIG_1A, ladder=tuple(ladder))
    with pytest.raises(AssertionError):
        _468_network_holds(lambda f: F.weighting_db("468", f), fig=off)


def test_t4_a_weighting_against_iec_61672():
    f = np.geomspace(10, 40000, 400)
    ref = 20 * np.log10(_iec61672_a(f) / _iec61672_a(1000.0))
    assert np.max(np.abs(F.weighting_db("A", f) - ref)) < 0.001
    # IEC 61672-1's table, to its 0.1 dB rounding, at the exact base-10 frequencies the table's nominal ones stand for
    for k, want in ((-15, -39.4), (-12, -26.2), (-9, -16.1), (-6, -8.6), (-3, -3.2), (3, 1.2), (6, 1.0),
                    (9, -1.1), (12, -6.6)):
        hz = 1000.0 * 10 ** (k / 10)
        assert float(F.weighting_db("A", [hz])[0]) == pytest.approx(want, abs=0.06), hz


def test_weighting_is_a_power_gain():
    # A-weighting at 100 Hz is -19.1 dB as a level (IEC 61672-1's table): a power gain of 10^(-1.91)
    assert db(float(F.weighting("A", [100.0])[0])) == pytest.approx(-19.1, abs=0.05)


@pytest.mark.parametrize("name,key", [("A", "a"), ("CCIR-RMS", "ccir"), ("468", "468")])
def test_t20_white_noise_weighted_against_unweighted(name, key):
    # A -2.05, CCIR-RMS +1.67, 468 +7.30 dB [design Appendix B, T20]
    sp = flat(48000, 1 << 20)
    got = db(S.band_power(sp, 20, 20000, weight=name) / S.band_power(sp, 20, 20000))
    assert got == pytest.approx(B["white_weighted_db"][key], abs=0.01)


def test_t20_on_real_noise_through_a_power_average():
    fs = 192000
    x = np.random.default_rng(3).normal(0, 1e-3, 1 << 20)
    sp = S.power_average(x, fs, 32768, "blackmanharris")
    u = S.band_power(sp, 20, 20000)
    for name, key in (("A", "a"), ("CCIR-RMS", "ccir"), ("468", "468")):
        assert db(S.band_power(sp, 20, 20000, weight=name) / u) == pytest.approx(B["white_weighted_db"][key], abs=0.05)


# ---- the notch [AES17 5.2.8; design Decision 8] ----------------------------------------------------------------------

def _half_power(notch, lo, hi):
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if (F.notch_response(notch, [mid])[0] - 0.5) * (F.notch_response(notch, [lo])[0] - 0.5) <= 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


@pytest.mark.parametrize("q", [1.2, 1.41, 3.0])
def test_t4_the_notchs_3_db_width_is_f0_over_q(q):
    n = F.Notch(997.0, q)
    below = _half_power(n, 1.0, 997.0)
    above = _half_power(n, 997.0, 1e6)
    assert above - below == pytest.approx(997.0 / q, rel=1e-9)
    assert n.width == pytest.approx(997.0 / q)
    assert F.notch_response(n, [997.0])[0] == 0.0
    assert F.notch_response(n, [0.0, 1e7]) == pytest.approx([1.0, 1.0], abs=1e-6)


def test_a_q_1_41_notch_takes_0_87_db_off_a_second_harmonic():
    # [design 10.1, the 5.2.8 row]; by hand, 20 log10(3 / sqrt(9 + (2 / 1.41)^2)) = -0.876 dB for a second-order notch
    got = float(F.notch_db(F.Notch(997.0, 1.41), [2 * 997.0])[0])
    assert got == pytest.approx(-0.87, abs=0.02)


def test_removed_bins_take_nothing_off_a_second_harmonic():
    fs, n = 48000, 48000
    t = np.arange(n) / fs
    x = 1e-3 * np.sin(2 * np.pi * 2000 * t)          # a second harmonic of 1 kHz alone
    sp = S.exact(x, fs)
    plain = S.band_power(sp, 20, 20000)
    removed = F.Notch(1000.0, 1.41, "removed-bins")
    assert S.band_power(sp, 20, 20000, notch=removed) == pytest.approx(plain, rel=1e-12)
    second = S.band_power(sp, 20, 20000, notch=F.Notch(1000.0, 1.41))
    assert db(second / plain) == pytest.approx(-0.87, abs=0.02)


def test_removed_bins_width():
    n = F.Notch(1000.0, 2.0, "removed-bins", width_hz=100.0)
    assert list(F.notch_response(n, [949.0, 951.0, 1000.0, 1049.0, 1051.0])) == [1.0, 0.0, 0.0, 0.0, 1.0]
    assert F.Notch(1000.0, 2.0, "removed-bins").width == 500.0     # unstated: the second-order notch's own width


def test_starting_values_come_from_thresholds():
    # a starting value lives once, in dac.thresholds [design 15.2]. The notch's default Q and the low-pass edge must be
    # the very objects thresholds holds; a literal copy in filters.py is an equal but separate float, so `is` fails
    import inspect
    from dac import thresholds as T
    assert F.Notch.__dataclass_fields__["q"].default is T.AES17_NOTCH_Q
    assert F.LOWPASS_EDGE_HZ is T.UPPER_BAND_EDGE_HZ
    assert inspect.signature(F.lowpass_mask).parameters["edge"].default is T.UPPER_BAND_EDGE_HZ
    assert F.Notch(997.0).q == 3.0 and F.LOWPASS_EDGE_HZ == 20000.0


def test_notch_words_and_range():
    assert F.Notch(997.0).describe() == "notch Q 3, second-order"
    # wide notches read as plain figures, never in exponent notation [design T19]
    assert F.Notch(20000.0, 3.0, "removed-bins").describe() == "notch Q 3, removed bins 6670 Hz wide"
    wide = F.Notch(20000.0, 1.41, "removed-bins", width_hz=14184.4, widened_from_hz=12345.6)
    assert wide.describe() == "notch Q 1.41, removed bins 14200 Hz wide (widened from 12300 Hz to the window's main lobe)"
    assert F.Notch(997.0).shape == "second-order" and F.Notch(997.0).q == 3.0   # [design Decision 8]'s first
    assert F.Notch(997.0, 1.41).in_aes17_range and not F.Notch(997.0, 5.0).in_aes17_range
    for bad in (dict(f0=0.0), dict(f0=997.0, q=0.0), dict(f0=997.0, shape="comb")):
        with pytest.raises(ValueError):
            F.Notch(**bad)


@pytest.mark.parametrize("fs", [44100, 48000])
def test_dynamic_range_of_dithered_16_bit_through_weighting_and_notch(fs):
    # [design Appendix B]: a perfect 16-bit DAC with the standard's triangular dither [AES17 5.1.3] (3/12 LSB^2 of
    # white noise to half the rate: 1/6 of the dither and 1/12 of the rounding, the floor of [Dunn AN-5 p.109]),
    # read as [AES17 6.4.1] reads it: full-scale sine over the noise in 20 Hz to 20 kHz
    sp = flat(fs, 1 << 20, per_hz=0.25 / (fs / 2))
    full = (2 ** 15) ** 2 / 2
    want = B["dr16"][fs]
    assert db(full / S.band_power(sp, 20, 20000)) == pytest.approx(want["unweighted"], abs=0.01)
    assert db(full / S.band_power(sp, 20, 20000, "CCIR-RMS")) == pytest.approx(want["ccir_none"], abs=0.01)
    for q, key in ((1.2, "ccir_q1.2"), (1.41, "ccir_q1.41"), (3.0, "ccir_q3")):
        got = db(full / S.band_power(sp, 20, 20000, "CCIR-RMS", F.Notch(997.0, q)))
        assert got == pytest.approx(want[key], abs=0.01), q


# ---- the pass masks [AES17 5.2.5, 5.2.6] -----------------------------------------------------------------------------

def test_lowpass_mask_edges_and_template():
    f = np.linspace(0, 192000, 384001)
    g = F.lowpass_mask(f)
    assert F.lowpass_mask([20000.0])[0] == 1.0 and F.lowpass_mask([20000.5])[0] == 0.0
    # from 20 Hz [AES17 5.2.5, passband 20 Hz to 20 kHz; design 10.1]
    assert F.lowpass_mask([0.0, 10.0, 19.9, 20.0]).tolist() == [0.0, 0.0, 0.0, 1.0]
    assert F.lowpass_template_ok(f, g)
    # planted faults: an edge past 24 kHz, and one short of 20 kHz (the clause's stop band starts at 24 kHz)
    assert not F.lowpass_template_ok(f, F.lowpass_mask(f, edge=25000.0))
    assert not F.lowpass_template_ok(f, F.lowpass_mask(f, edge=19000.0))


def test_lowpass_as_a_sum_of_bins_stops_at_20_khz_at_every_fft_length():
    fs = 192000
    for n in (4096, 32768, 262144):
        sp = flat(fs, n)
        assert S.band_power(sp, 0, 20000) == pytest.approx(20000.0, rel=1e-9)
        # given the spectrum, the mask weights each bin by its share, so it is the band in hertz at every length
        assert np.sum(F.lowpass_mask(sp) * sp.pwr) == pytest.approx(19980.0, rel=1e-9)
        assert np.sum(F.lowpass_mask(sp) * sp.pwr) == pytest.approx(S.band_power(sp, 20, 20000), rel=1e-12)
        assert np.sum(F.highpass_mask(sp, hi=F.highpass_top(fs)) * sp.pwr) == pytest.approx(60400.0, rel=1e-9)
        # given bare frequencies, whole bins by their centres: right to about a bin
        assert np.sum(F.lowpass_mask(sp.f) * sp.pwr) == pytest.approx(19980.0, rel=3 * fs / n / 20000)
    # DC far above the noise: where the DC cell ends below 20 Hz, the mask's 20 Hz start keeps it out entirely
    sp = flat(fs, 32768)
    sp.pwr[0] += 1.0
    assert np.sum(F.lowpass_mask(sp) * sp.pwr) == pytest.approx(19980.0, rel=1e-9)
    assert np.sum(F.lowpass_mask(sp.f) * sp.pwr) < 19990.0


def test_highpass_mask_edges_template_and_reach():
    f = np.linspace(0, 400000, 800001)
    g = F.highpass_mask(f)
    assert F.highpass_mask([26000.0, 25999.0, 200000.0, 200001.0]).tolist() == [1.0, 0.0, 1.0, 0.0]
    assert F.highpass_template_ok(f, g)
    assert not F.highpass_template_ok(f, F.highpass_mask(f, lo=30000.0))        # starts too high
    assert not F.highpass_template_ok(f, F.highpass_mask(f, lo=15000.0))        # lets the audio band in
    assert not F.highpass_template_ok(f, F.highpass_mask(f, hi=F.highpass_top(192000)))   # [design 10.1]: in part only
    assert F.highpass_top(192000) == pytest.approx(86400.0)
    assert F.highpass_top(384000) == pytest.approx(172800.0)
    assert F.highpass_departures(192000) == ["AES17 5.2.6: the high-pass reaches 86.4 kHz"]
    assert F.highpass_departures(384000) == ["AES17 5.2.6: the high-pass reaches 173 kHz"]
    assert F.highpass_departures(480000) == []
    # the program's image reading [AES17 6.6.7] starts lower and states that itself (dac.meas.aes17more): no
    # departure from here
    assert F.highpass_departures(480000, lo=24000.0) == []
    assert F.highpass_departures(480000, lo=30000.0) == ["AES17 5.2.6: the high-pass starts at 30 kHz"]


def test_the_highpass_start_follows_the_band_edge():
    # [AES17 5.2.6]: for an upper band-edge other than 20 kHz the high-pass is flat from 1.3 times it and
    # 40 dB down up to it. A 40 kHz band-edge (a 96 kHz DAC) starts the sum at 52 kHz, not 26 kHz, which would count
    # 26 to 40 kHz of the band as out-of-band noise
    assert F.highpass_lo() == 26000.0 and F.highpass_lo(20000.0) == 26000.0
    assert F.highpass_lo(40000.0) == pytest.approx(52000.0)
    # [AES17 5.2.6] has 1.3 times every band-edge other than 20 kHz, one under it too: no 26 kHz floor (the design's
    # [design errata E10] says the higher of 26 kHz and 1.3 times; the clause wins)
    assert F.highpass_lo(15000.0) == pytest.approx(19500.0)
    assert F.highpass_departures(480000, edge=15000.0) == []
    assert F.highpass_departures(480000, lo=26000.0, edge=15000.0) == ["AES17 5.2.6: the high-pass starts at 26 kHz"]
    f = np.linspace(0, 400000, 800001)
    assert F.highpass_template_ok(f, F.highpass_mask(f, lo=52000.0), edge=40000.0)
    assert not F.highpass_template_ok(f, F.highpass_mask(f), edge=40000.0)            # 26 kHz: the band leaks in
    assert not F.highpass_template_ok(f, F.highpass_mask(f, lo=60000.0), edge=40000.0)  # starts too high
    assert F.highpass_departures(480000, edge=40000.0) == []
    assert F.highpass_departures(480000, lo=26000.0, edge=40000.0) == [
        "AES17 5.2.6: the high-pass starts at 26 kHz, inside the band (the band-edge is 40 kHz)"]
    assert F.highpass_departures(480000, lo=60000.0, edge=40000.0) == ["AES17 5.2.6: the high-pass starts at 60 kHz"]
    with pytest.raises(ValueError):
        F.highpass_lo(0.0)


# ---- de-emphasis [design Appendix B; design 6.2] ---------------------------------------------------------------------

def test_deemphasis_50_15_us():
    # -0.37 dB at 1 kHz and -9.49 dB at 20 kHz [design Appendix B]; the shelf's limit 20 log10(15 / 50) by hand
    for hz, want in B["deemphasis_db"].items():
        assert float(F.deemphasis_db([float(hz)])[0]) == pytest.approx(want, abs=0.01), hz
    assert float(F.deemphasis_db([0.0])[0]) == 0.0
    assert float(F.deemphasis_db([1e7])[0]) == pytest.approx(20 * math.log10(15 / 50), abs=0.01)
    assert F.deemphasis_gain([20000.0])[0] == pytest.approx(10 ** (-9.489 / 10), rel=1e-3)


# ---- the third-octave grid [AES17 5.4, Table 3; IEC 61260-1] ---------------------------------------------------------

def test_thirds_on_the_base_10_grid():
    bands = F.thirds(20, 20000)
    assert len(bands) == 31
    centres = [c for c, _, _ in bands]
    assert centres[0] == pytest.approx(19.953, abs=1e-3) and centres[-1] == pytest.approx(19952.6, abs=0.1)
    assert any(abs(c - 1000.0) < 1e-9 for c in centres)
    for (c, lo, hi), (c2, lo2, _) in zip(bands, bands[1:]):
        assert c2 / c == pytest.approx(10 ** 0.1, rel=1e-12)          # base 10: a tenth of a decade apart
        assert hi == pytest.approx(lo2, rel=1e-12)                    # contiguous
        assert hi / lo == pytest.approx(10 ** 0.1, rel=1e-12)
    assert len(F.thirds(50, 500)) == 11                               # [AES17 6.4.4]: 50 Hz to 500 Hz
    two = F.thirds(20, 20000, base10=False)
    assert two[1][0] / two[0][0] == pytest.approx(2 ** (1 / 3), rel=1e-12)
    with pytest.raises(ValueError):
        F.thirds(0, 100)
