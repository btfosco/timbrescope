"""The coherent part and the remainder [design 8.3, 7.3; design T7 on the grid]: dac.clock.coherent.

Every record here is built straight on the DAC's grid (192 kHz for a 48 kHz DAC), a whole number of the signal's
periods, as dac.clock.resample hands them on; nothing is resampled.

The split is the program's own method [design 8.3]; averaging in step keeps what is locked to the signal and lowers
what is not [Dunn AN-5 p. 80]. The expected figures are those planted (harmonics, hum, noise densities) and the
record's own exact spectrum computed here (whole periods, no window); folded lines are enumerated here independently
of the module; the 0.707 power flatness of Hann blocks is [Heinzel 2002, C.4]'s."""
import dataclasses
import math

import numpy as np
import pytest

from dac import filters as F
from dac import signals
from dac import spectra as S
from dac.clock import coherent as C
from dac.model import ClockFit, GridRecord, Line, LineFit, spec

RATE = 48000
G = 192000                    # the grid for the 48 kHz family captured at 192 kHz
UP = G // RATE


def _db(p):
    return 10.0 * math.log10(p)


def _cos(f, amp, phase, n):
    t = np.arange(n)
    return amp * np.cos(2.0 * np.pi * ((f / G * t) % 1.0) + phase)


def _grid(left, right, period_dac, periods):
    return GridRecord(fs=G, left=np.asarray(left, float), right=np.asarray(right, float), period=period_dac * UP,
                      periods=periods, fit=ClockFit.of(G, RATE, source="unity"), start_t=0.0)


def _tone_record(sig, periods, volts=1.0):
    """Both channels of the signal's lines on the grid, volts per unit of full scale."""
    n = sig.period * UP * periods
    x = {"L": np.zeros(n), "R": np.zeros(n)}
    for ln in sig.lines:
        x[ln.channel] += _cos(ln.freq, volts * ln.amp, ln.phase, n)
    return x, n


def _sine997():
    return signals.make(spec("sine", RATE, freq=997.0, level=-1.0))


def _harmonic_record(seed=1, sigma=2e-6, hum=None):
    """A 997 Hz tone with harmonics 2 to 5 at -120 dBc and white noise; 2 periods of 1 s on the grid."""
    sig = _sine997()
    x, n = _tone_record(sig, 2)
    rng = np.random.default_rng(seed)
    a0 = sig.lines[0].amp
    harm = {}
    for h in range(2, 6):
        ph = float(rng.uniform(-np.pi, np.pi))
        harm[h] = (a0 * 1e-6, ph)
        for ch in "LR":
            x[ch] += _cos(997.0 * h, a0 * 1e-6, ph, n)
    noise = {ch: sigma * rng.standard_normal(n) for ch in "LR"}
    for ch in "LR":
        x[ch] += noise[ch]
        if hum is not None:
            x[ch] += _cos(hum[0], hum[1], 0.3, n)
    return sig, _grid(x["L"], x["R"], sig.period, 2), harm, noise


# ---- tones: harmonics at -120 dBc in noise ----------------------------------------------------------------------------

def test_harmonics_at_minus_120_dbc_fitted_and_noise_untouched():
    sig, g, harm, noise = _harmonic_record()
    sp = C.split(g, sig)
    assert sp.method == "lines"
    a0 = sig.lines[0].amp
    for ch in "LR":
        by_f = {round(lf.line.freq, 6): lf for lf in sp.lines[ch]}
        tone = by_f[997.0]
        assert abs(_db(tone.amp_v / a0) * 2) < 1e-4
        for h, (amp, ph) in harm.items():
            lf = by_f[round(997.0 * h, 6)]
            assert lf.line.role == "harmonic" and lf.line.order == h
            assert abs(20.0 * math.log10(lf.amp_v / amp)) < 0.2, (h, lf.amp_v, amp)
        # the remainder's noise density is the noise's own: nothing of the tone left, nothing of the noise taken
        r = S.power_average(sp.remainder[ch], G, 16384)
        z = S.power_average(noise[ch], G, 16384)
        d = _db(S.band_power(r, 100.0, 90000.0) / S.band_power(z, 100.0, 90000.0))
        assert abs(d) < 0.1, d
        # and at the harmonics themselves
        d3 = _db(S.band_power(r, 2900.0, 3100.0) / S.band_power(z, 2900.0, 3100.0))
        assert abs(d3) < 0.5, d3


def test_split_keeps_the_record_whole():
    sig, g, _, _ = _harmonic_record()
    sp = C.split(g, sig)
    assert np.allclose(sp.coherent["L"] + sp.remainder["L"], g.left, atol=1e-15, rtol=0)
    # the line list carries every harmonic to the tenth and images about 48 kHz below half the grid's rate
    fr = [lf.line.freq for lf in sp.lines["L"]]
    assert all(0 < f < G / 2 for f in fr)
    assert any(abs(f - (48000 - 997)) < 1e-6 for f in fr) and any(abs(f - 9970.0) < 1e-6 for f in fr)
    # a fault planted: a tone left out of the list stays whole in the remainder
    bare = C.split(g, sig, lines=[Line(freq=1994.0, cycles=1994, amp=0.0, phase=0.0, channel="L", role="harmonic")])
    assert S.band_power(S.power_average(bare.remainder["L"], G, 16384), 900, 1100) > 0.3


# ---- mains and USB lines -------------------------------------------------------------------------------------------------

def test_hum_not_on_the_list_stays_in_the_remainder():
    hum = (50.0031, 1e-5)            # mains on a third clock, between bins
    sig, g, _, _ = _harmonic_record(hum=hum)
    sp = C.split(g, sig)
    for ch in "LR":
        assert all(abs(lf.line.freq - 50.0) > 5 for lf in sp.lines[ch])
        assert C.band_parts(sp, ch, 40.0, 60.0, fs=G)[0] == 0.0
        rem = C.band_parts(sp, ch, 40.0, 60.0, fs=G)[1]
        assert abs(_db(rem / (hum[1] ** 2 / 2))) < 0.2
        # 997 Hz and its harmonics in band were chosen to be clear of mains multiples and the USB frame rates
        assert not any(lf.may_include_mains for lf in sp.lines[ch] if lf.line.freq < 20000)


def _hum_power(x, lo, hi):
    return S.band_power(S.exact(x, G), lo, hi)


def test_hum_stays_in_the_remainder_of_a_period_average_whose_period_is_not_clear():
    # a 997 Hz tone whose period is a whole second, forced to a period average over two of them, with hum on a third
    # clock at 50.0031 Hz and 250.0155 Hz: every hertz is a bin of the period, so the average would keep the hum
    sig = _sine997()
    x, n = _tone_record(sig, 2)
    hum = _cos(50.0031, 1e-4, 0.3, n) + _cos(250.0155, 1e-4, 1.1, n)
    g = _grid(x["L"] + hum, x["R"] + hum, sig.period, 2)
    sp = C.split(g, sig, method="period-average")
    assert sp.method == "period-average"
    for lo, hi in ((45.0, 55.0), (245.0, 255.0)):
        kept = _hum_power(sp.coherent["L"], lo, hi) / _hum_power(hum, lo, hi)
        assert kept < 1e-3, (lo, kept)
    # the tone is still all coherent, and the record is whole
    assert _hum_power(sp.coherent["L"], 990.0, 1000.0) > 0.99 * _hum_power(x["L"], 990.0, 1000.0)
    assert np.allclose(sp.coherent["L"] + sp.remainder["L"], g.left, atol=1e-15, rtol=0)
    # the bins given back are those of [design 5.1]'s list only
    hit = C.mains_bins(sig.period * UP, G, n) * G / (sig.period * UP)
    assert set(np.round(hit).astype(int)) >= {50, 60, 250, 300, 1000, 8000}
    assert not any(abs(f - 997.0) < 1.0 or abs(f - 350.0) < 1.0 for f in hit)


def test_tones_of_period_a_second_or_on_the_mains_are_split_as_lines():
    assert C.method_for("lowlevel-dithered") == C.method_for("jtest") == C.method_for("jtest-control") == "lines"
    # the dithered 1 LSB tone: hum stays in the remainder
    sig = signals.make(spec("lowlevel-dithered", RATE, bits=16))
    x, n = _tone_record(sig, 2)
    hum = _cos(50.0031, 1e-4, 0.3, n)
    sp = C.split(_grid(x["L"] + hum, x["R"] + hum, sig.period, 2), sig)
    assert sp.method == "lines"
    assert C.band_parts(sp, "L", 40.0, 60.0, fs=G)[0] == 0.0
    assert _hum_power(sp.coherent["L"], 45.0, 55.0) < 1e-6 * _hum_power(hum, 45.0, 55.0)
    # the J-test: its 250 Hz line, the square wave's, is fitted and marked (every line of it is a multiple of 250 Hz,
    # so all are marked, the 12 kHz tone too); 50 Hz hum is not on its list
    sig = signals.make(spec("jtest", RATE, bits=16))
    x, n = _tone_record(sig, 250)                              # one second
    hum = _cos(50.0031, 1e-4, 0.3, n) + _cos(250.0155, 1e-5, 1.1, n)
    sp = C.split(_grid(x["L"] + hum, x["R"] + hum, sig.period, 250), sig)
    by_f = {round(lf.line.freq, 3): lf for lf in sp.lines["L"]}
    assert by_f[250.0].may_include_mains and by_f[12000.0].may_include_mains
    assert all(abs(f - 50.0) > 5 for f in by_f)
    assert _hum_power(sp.coherent["L"], 45.0, 55.0) < 1e-6 * _hum_power(hum, 45.0, 55.0)
    own = {round(ln.freq, 3) for ln in sig.lines if ln.channel == "L"}
    assert own <= set(by_f)


def test_period_clear_of_the_mains_gives_nothing_back():
    sig = signals.make(spec("noise", RATE, level=-30.0, params={"record_s": 1.4}))
    periods = int(1.4 * RATE // sig.period)
    pg = sig.period * UP
    assert C.mains_bins(pg, G, periods * pg).size == 0
    avg = np.random.default_rng(2).standard_normal(pg)
    assert C.mains_clear_average(avg, G, periods * pg) is avg


def test_skirt_of_strong_hum_half_a_bin_off_is_not_read_as_harmonics():
    hum = [(50.25, 1e-3), (150.75, 1e-3), (251.25, 1e-3)]       # half a bin of the 2 s record off
    sig, g, harm, _ = _harmonic_record(sigma=2e-7)
    n = len(g.left)
    for f, a in hum:
        g.left = g.left + _cos(f, a, 0.4, n)
    sp = C.split(g, sig)
    by_f = {round(lf.line.freq, 6): lf for lf in sp.lines["L"]}
    for h, (amp, _) in harm.items():
        err = 20.0 * math.log10(by_f[round(997.0 * h, 6)].amp_v / amp)
        assert abs(err) < 0.1, (h, err)
    # the hum is fitted only to be kept out of the list's bins: it stays in the remainder
    assert _hum_power(sp.coherent["L"], 40.0, 260.0) < 1e-6 * 3 * (1e-3 ** 2 / 2)
    rem = C.band_parts(sp, "L", 40.0, 60.0, fs=G)[1]
    assert abs(_db(rem / (1e-3 ** 2 / 2))) < 0.2
    # read without the joint fit, the skirt moves a harmonic by a dB or more: the fault the fit removes
    plain = C.fit_lines(g.left, G, [lf.line for lf in sp.lines["L"]], skirt=False)
    worst = max(abs(20.0 * math.log10(lf.amp_v / harm[round(lf.line.freq / 997.0)][0]))
                for lf in plain if lf.line.role == "harmonic" and round(lf.line.freq / 997.0) in harm)
    assert worst > 1.0, worst


def test_a_line_within_resolution_of_1khz_is_marked():
    sig = signals.make(spec("sine", RATE, freq=1000.0, level=-1.0))
    f1 = sig.lines[0].freq
    assert f1 != 1000.0 and abs(f1 - 1000.0) < 0.1          # the loop moved it, a little
    x, n = _tone_record(sig, 2)
    sp = C.split(_grid(x["L"], x["R"], sig.period, 2), sig)
    tone = [lf for lf in sp.lines["L"] if lf.line.role == "tone"][0]
    assert tone.may_include_mains
    assert G / n > abs(f1 - 1000.0)


def _lf(f):
    return LineFit(Line(freq=f, cycles=0, amp=0.0, phase=0.0, channel="L"), 1e-3, 0.0)


def test_mains_marks_by_order_and_resolution():
    n = G                                       # one second: 1 Hz resolution
    got = C.mains_marks([_lf(f) for f in (120.4, 300.0, 350.0, 997.0, 8000.9, 8001.5, 1002.0, 4200.8, 12345.0)], G, n)
    # [design 8.3] marks a line near any mains multiple: 350 Hz (7 x 50) and 4 200.8 Hz (70 x 60) as well as the first
    # five
    assert [m.may_include_mains for m in got] == [True, True, True, False, True, False, False, True, False]
    # with an order given, the marks stop there: 300 Hz is 6 x 50, past the fifth with 50 Hz mains only
    only50 = C.mains_marks([_lf(300.0), _lf(250.0)], G, n, mains=50.0, orders=C.MAINS_ORDERS)
    assert [m.may_include_mains for m in only50] == [False, True]
    assert C.mains_marks([_lf(300.0)], G, n, mains=50.0)[0].may_include_mains
    # a coarser fit (a shorter record) marks further out
    assert C.mains_marks([_lf(1002.0)], G, G // 4)[0].may_include_mains


def test_harmonics_of_1khz_marked_and_997hz_clear_of_every_mains_multiple():
    # 1 kHz (moved to 1000.05 Hz by the loop) on two periods: its harmonics are each within the resolution of a
    # multiple of 50 or 60 Hz, though all past the fifth
    sig = signals.make(spec("sine", RATE, freq=1000.0, level=-1.0))
    x, n = _tone_record(sig, 2)
    sp = C.split(_grid(x["L"], x["R"], sig.period, 2), sig)
    marked = {round(lf.line.freq / sig.lines[0].freq): lf.may_include_mains
              for lf in sp.lines["L"] if lf.line.role in ("tone", "harmonic")}
    assert all(marked[h] for h in range(1, 11)), marked
    # 997 Hz on a 2 s record: its harmonics in band are 1 Hz or more from every multiple (the 13th and 17th, 12 961
    # and 16 949 Hz, are the nearest), so none is marked
    two = C.mains_marks([_lf(997.0 * h) for h in range(1, 21)], G, 2 * G)
    assert not any(m.may_include_mains for m in two)
    one = C.mains_marks([_lf(997.0 * 13), _lf(997.0 * 17)], G, G)
    assert all(m.may_include_mains for m in one)


# ---- the line lists ------------------------------------------------------------------------------------------------------

def test_pair_products_to_third_order_and_their_images():
    sig = signals.make(spec("pair", RATE, params={"name": "hf"}))
    f1, f2 = sorted({ln.freq for ln in sig.lines})
    top = 90000.0
    lst = C.line_list(sig.lines, RATE, G, top_hz=top)
    left = [ln for ln in lst if ln.channel == "L"]
    fr = {round(ln.freq, 4): ln for ln in left}
    assert all(0 < ln.freq < top for ln in lst)
    assert len(fr) == len(left)                                    # each frequency once
    prods = {(1, 1): f1 + f2, (-1, 1): f2 - f1, (2, -1): 2 * f1 - f2, (-1, 2): 2 * f2 - f1,
             (2, 1): 2 * f1 + f2, (1, 2): f1 + 2 * f2}
    for (m, k), f in prods.items():
        ln = fr[round(f, 4)]
        assert ln.role == "imd" and ln.order == abs(m) + abs(k)
        for j in (1, 2):
            for g in (j * RATE - f, j * RATE + f):
                if 0 < g < top:
                    assert round(g, 4) in fr, (m, k, j, g)
    # fourth order is not listed (3 f1 - f2 is 34 kHz, near nothing else)
    assert round(3 * f1 - f2, 4) not in fr
    # images of the tones themselves, and nothing at or over top_hz
    for g in (RATE - f1, RATE + f1, RATE - f2, RATE + f2, 2 * RATE - f1):
        assert fr[round(g, 4)].role in ("image", "imd", "harmonic")
    assert fr[round(RATE - f1, 4)].role == "image"
    assert all(ln.freq < top for ln in lst) and not any(abs(ln.freq - (2 * RATE + f1)) < 1 for ln in lst)
    # cycles count in the signal's period, so each line is a whole number of cycles of it
    for ln in left:
        assert abs(ln.cycles * RATE / sig.period - ln.freq) < 1e-6
    # the right channel has the same list
    assert len([ln for ln in lst if ln.channel == "R"]) == len(left)
    # with the default top, half the grid's rate
    assert max(ln.freq for ln in C.line_list(sig.lines, RATE, G)) < G / 2


def _folded(base, top, rate=RATE):
    """An independent enumeration: every |j rate +/- f| of the given frequencies, j from 0, between 0 and top."""
    out = set()
    for f in base:
        for j in range(0, int((max(base) + top) // rate) + 2):
            for g in (abs(j * rate - f), j * rate + f):
                if 0.0 < g < top:
                    out.add(round(g, 4))
    return out


def test_images_of_a_tone_near_the_top_fold_into_band():
    sig = signals.make(spec("sine", RATE, freq=20000.0, level=-1.0))
    f0 = sig.lines[0].freq
    assert abs(f0 - 20000.0) < 20.0
    lst = [ln for ln in C.line_list(sig.lines, RATE, G) if ln.channel == "L"]
    got = {round(ln.freq, 4) for ln in lst}
    want = _folded([h * f0 for h in range(1, 11)], G / 2.0)
    assert got == want, (sorted(want - got)[:8], sorted(got - want)[:8])
    # the third harmonic (60 kHz) about 48 kHz is near 12 kHz; the fifth (100 kHz) about 96 kHz near 4 kHz
    assert round(abs(3 * f0 - RATE), 4) in got and round(abs(5 * f0 - 2 * RATE), 4) in got
    assert abs(abs(3 * f0 - RATE) - 12000.0) < 60 and abs(abs(5 * f0 - 2 * RATE) - 4000.0) < 100
    for ln in lst:
        assert ln.cycles > 0 and abs(ln.cycles * RATE / sig.period - ln.freq) < 1e-6
    # the same in a list cut at 20 kHz: images of lines above the cut still land in it
    cut = {round(ln.freq, 4) for ln in C.line_list(sig.lines, RATE, G, top_hz=20000.0) if ln.channel == "L"}
    assert cut == _folded([h * f0 for h in range(1, 11)], 20000.0)


def test_images_of_the_19_20khz_pair_and_its_products_fold_into_band():
    sig = signals.make(spec("pair", RATE, params={"name": "19-20k"}))
    f1, f2 = sorted({ln.freq for ln in sig.lines})
    base = [h * f for f in (f1, f2) for h in range(1, 11)]
    for o in range(2, 4):
        for m in range(-(o - 1), o):
            if m:
                for k in (o - abs(m), -(o - abs(m))):
                    if m * f1 + k * f2 > 0:
                        base.append(m * f1 + k * f2)
    got = {round(ln.freq, 4) for ln in C.line_list(sig.lines, RATE, G) if ln.channel == "L"}
    want = _folded(base, G / 2.0)
    assert got == want, (sorted(want - got)[:8], sorted(got - want)[:8])
    # e.g. 2 f1 + f2 (58 kHz) folds about 48 kHz to near 10 kHz, and 3 f2 (60 kHz) to near 12 kHz
    assert round(abs(2 * f1 + f2 - RATE), 4) in got and round(abs(3 * f2 - RATE), 4) in got


def test_imd_order_and_harmonics_are_honoured():
    sig = signals.make(spec("pair", RATE, params={"name": "hf"}))
    lst = C.line_list(sig.lines, RATE, G, harmonics=1, imd_order=2, images=False)
    roles = sorted({(ln.role, ln.order) for ln in lst if ln.channel == "L"})
    assert roles == [("imd", 2), ("tone", 1)]


def test_multitone_list_is_its_tones_alone():
    sig = signals.make(spec("multitone", RATE, params={"count": 5, "record_s": 1.4}))
    lst = C.line_list(sig.lines, RATE, G)
    assert len(lst) == len(sig.lines) and all(ln.role == "tone" for ln in lst)
    assert sorted((ln.freq, ln.channel) for ln in lst) == sorted((ln.freq, ln.channel) for ln in sig.lines)
    # split fits every tone of either channel on both: the other channel's unique tone is fitted as crosstalk
    x, n = _tone_record(sig, 3)
    sp = C.split(_grid(x["L"], x["R"], sig.period, 3), sig)
    allf = {round(ln.freq, 6) for ln in sig.lines}
    for ch in "LR":
        assert {round(lf.line.freq, 6) for lf in sp.lines[ch]} == allf
        own = {round(ln.freq, 6): ln.amp for ln in sig.lines if ln.channel == ch}
        for lf in sp.lines[ch]:
            assert abs(lf.amp_v - own.get(round(lf.line.freq, 6), 0.0)) < 1e-9
        assert float(np.max(np.abs(sp.remainder[ch]))) < 1e-9


def test_zero_is_split_by_an_empty_list():
    sig = signals.make(spec("zero", RATE))
    rng = np.random.default_rng(3)
    n = G
    x = 1e-6 * rng.standard_normal(n) + _cos(50.0, 1e-5, 0.0, n)
    sp = C.split(_grid(x, x, sig.period, 1), sig)
    assert sp.method == "lines" and sp.lines["L"] == []
    assert np.array_equal(sp.remainder["L"], x)


# ---- fitting off the bins --------------------------------------------------------------------------------------------------

def test_off_bin_lines_fall_back_to_least_squares():
    n = int(1.37 * G)                        # not a whole number of anything
    lines = [Line(freq=997.3, cycles=0, amp=0.0, phase=0.0, channel="L"),
             Line(freq=1001.9, cycles=0, amp=0.0, phase=0.0, channel="L")]
    x = _cos(997.3, 0.5, 0.7, n) + _cos(1001.9, 1e-3, -2.0, n)
    fits = C.fit_lines(x, G, lines)
    assert abs(fits[0].amp_v - 0.5) < 1e-9 and abs(fits[0].phase - 0.7) < 1e-9
    assert abs(fits[1].amp_v - 1e-3) < 1e-9 and abs(fits[1].phase + 2.0) < 1e-6
    assert np.max(np.abs(x - C.synthesise(fits, G, n))) < 1e-9
    # on the bins the exact DFT gives the same as the joint fit
    m = G
    y = _cos(997.0, 0.5, 0.7, m) + _cos(1994.0, 2e-6, 1.1, m)
    on = C.fit_lines(y, G, [Line(997.0, 997, 0.0, 0.0, "L"), Line(1994.0, 1994, 0.0, 0.0, "L")])
    amps, phs = C._lsq(y, G, np.array([997.0, 1994.0]))
    assert np.allclose([f.amp_v for f in on], amps, rtol=1e-9) and np.allclose([f.phase for f in on], phs, atol=1e-6)
    with pytest.raises(ValueError):
        C.fit_lines(y, G, [Line(G / 2, 0, 0.0, 0.0, "L")])


# ---- [design T7] on the grid: averaging in step --------------------------------------------------------------------------

def _upsample(codes_fs, up):
    """Band-limited interpolation of a periodic record (the DAC's ideal reconstruction)."""
    n = len(codes_fs)
    X = np.fft.rfft(codes_fs)
    Y = np.zeros(n * up // 2 + 1, dtype=complex)
    Y[: len(X)] = X
    if n % 2 == 0:
        Y[n // 2] *= 0.5                     # the shared Nyquist bin, split between its two halves
    return np.fft.irfft(Y, n * up) * up


def _t7(level, looped, periods=16):
    sig = signals.make(spec("sine", RATE, bits=16, freq=997.0, level=level, dither="tpdf"))
    assert not sig.looped and sig.period == RATE
    codes = np.tile(sig.codes, (periods, 1)) if looped else sig.frames(0, periods * sig.period)
    x = _upsample(codes[:, 0].astype(float) / 32768.0, UP)
    # the analyzer's own noise, 20 dB under the dither's, white to the grid's half rate
    x = x + np.random.default_rng(11).standard_normal(len(x)) * (0.5 / 32768.0) * 0.1
    return sig, x


@pytest.mark.parametrize("level", [-90.0, -100.0])
def test_t7_level_kept_and_noise_falls_as_periods_are_averaged(level):
    sig, x = _t7(level, looped=False)
    tone = sig.lines[0]
    pg = sig.period * UP
    noise = {}
    for p in (1, 2, 4, 8, 16):
        avg = C.period_average(x[: p * pg], pg)
        (fit,) = C.fit_lines(avg, G, [tone])
        assert abs(20.0 * math.log10(fit.amp_v / tone.amp)) < 0.3, (level, p, fit.amp_v, tone.amp)
        r = avg - C.synthesise([fit], G, pg)
        noise[p] = float(np.mean(r * r))
    for p in (2, 4, 8, 16):
        fall = _db(noise[1] / noise[p])
        assert abs(fall - _db(p)) < 0.5, (level, p, fall)
    # a fault planted: averaging out of step (each period 12 grid samples long, as a 62.5 ppm offset left
    # uncorrected would make it) loses the tone
    bad = C.period_average(x[: 16 * (pg + 12)], pg + 12)
    (fb,) = C.fit_lines(bad, G, [tone])
    assert 20.0 * math.log10(fb.amp_v / tone.amp) < -3.0


def test_t7_looped_dither_does_not_average_down():
    sig, xf = _t7(-90.0, looped=False)
    _, xl = _t7(-90.0, looped=True)
    pg = sig.period * UP
    tone = sig.lines[0]

    def noise(x, p):
        avg = C.period_average(x[: p * pg], pg)
        r = avg - C.synthesise(C.fit_lines(avg, G, [tone]), G, pg)
        return float(np.mean(r * r))
    fresh = _db(noise(xf, 1) / noise(xf, 16))
    looped = _db(noise(xl, 1) / noise(xl, 16))
    assert abs(fresh - _db(16)) < 0.5
    assert looped < 0.5, looped                   # the looped dither is locked to the period: it stays


def test_period_average_shapes_and_refusals():
    x = np.arange(12.0).reshape(6, 2)
    assert np.array_equal(C.period_average(x, 3), np.array([[3.0, 4.0], [5.0, 6.0], [7.0, 8.0]]))
    with pytest.raises(ValueError):
        C.period_average(np.zeros(5), 6)
    with pytest.raises(ValueError):
        C.period_average(np.zeros(5), 0)
    assert C.remainder_noise_factor(4) == pytest.approx(4 / 3)


# ---- band sums -----------------------------------------------------------------------------------------------------------

def _total(x, lo, hi, weight="none", notch=None):
    """The record's own power in the band: its exact spectrum (whole periods, no window)."""
    return S.band_power(S.exact(x, G), lo, hi, weight, notch)


# Where lines carry the band, band_sum and the record's exact power agree within 0.01 dB. Where noise
# alone fills a band the two are two estimates of one noise record, the windowed blocks weighting the samples unevenly
# (Hann's power flatness is 0.707 [Heinzel 2002, C.4]) and leaving the tail past the last block unread: they scatter
# by about 0.005 dB over seeds at 2 s and reach 0.013 dB (0.017 dB for a period average of two periods), so those
# bands are held to 0.03 dB: 0.01 dB everywhere is more than a windowed estimate of noise can meet.
LINES_TOL_DB = 0.01
NOISE_TOL_DB = 0.03


def test_band_sum_of_lines_split_is_the_records_power_in_the_band():
    sig, g, _, _ = _harmonic_record(sigma=2e-7, hum=(50.0031, 1e-6))
    g.left = g.left + 1e-3                                    # a DC offset
    sp = C.split(g, sig)
    for lo, hi, w, nt in ((20.0, 20000.0, "none", None), (0.0, 20000.0, "none", None),
                          (20.0, 20000.0, "CCIR-RMS", None), (20.0, 20000.0, "none", F.Notch(997.0)),
                          (20.0, 20000.0, "CCIR-RMS", F.Notch(997.0)),
                          (20.0, 20000.0, "A", F.Notch(997.0, shape="removed-bins"))):
        got = C.band_sum(sp, "L", lo, hi, fs=G, weight=w, notch=nt)
        want = _total(g.left, lo, hi, w, nt)
        assert abs(_db(got / want)) < LINES_TOL_DB, (lo, hi, w, nt, _db(got / want))
    # through the notch the harmonics carry the sum, with the noise and hum a quarter of it
    coh, rem = C.band_parts(sp, "L", 20.0, 20000.0, fs=G, notch=F.Notch(997.0))
    assert 2 * rem < coh < 10 * rem
    # the DC offset counts only in a band from 0 Hz
    d = C.band_sum(sp, "L", 0.0, 20000.0, fs=G) - C.band_sum(sp, "L", 20.0, 20000.0, fs=G)
    assert abs(d / 1e-6 - 1.0) < 0.01
    # noise and hum alone
    sig, g, _, _ = _harmonic_record(sigma=2e-5, hum=(50.0031, 1e-4))
    sp = C.split(g, sig)
    for lo, hi, w, nt in ((26000.0, 86400.0, "none", None), (20.0, 20000.0, "A", F.Notch(997.0, shape="removed-bins")),
                          (20.0, 20000.0, "none", F.Notch(997.0))):
        got = C.band_sum(sp, "L", lo, hi, fs=G, weight=w, notch=nt)
        assert abs(_db(got / _total(g.left, lo, hi, w, nt))) < NOISE_TOL_DB, (lo, hi, w, nt)


def test_band_sum_of_period_average_reads_noise_from_power_averages():
    sig = signals.make(spec("noise", RATE, level=-30.0, params={"record_s": 1.4}))
    periods = 8
    codes = np.tile(sig.codes[:, 0].astype(float), periods) / 2.0 ** 23
    x = _upsample(codes, UP) + 3e-5 * np.random.default_rng(5).standard_normal(len(codes) * UP)
    g = _grid(x, x, sig.period, periods)
    sp = C.split(g, sig)
    assert sp.method == "period-average"
    for lo, hi, w, tol in ((20.0, 20000.0, "none", LINES_TOL_DB), (20.0, 20000.0, "CCIR-RMS", LINES_TOL_DB),
                           (26000.0, 86400.0, "none", NOISE_TOL_DB)):
        got = C.band_sum(sp, "L", lo, hi, fs=G, weight=w)
        want = _total(x, lo, hi, w)
        assert abs(_db(got / want)) < tol, (lo, hi, w, _db(got / want))
    # above the DAC's band the record is the analyzer's noise alone, and the coherent part keeps only 1/periods of it:
    # a reading of the period average alone (a vector average) would read it 9 dB low (10 log10 of the periods;
    # [design 7.3; Dunn AN-5 p. 80])
    coh, rem = C.band_parts(sp, "L", 26000.0, 86400.0, fs=G)
    assert abs(_db((coh + rem) / coh) - _db(periods)) < 0.3
    # the noise as sent is locked to the period and is all in the coherent part
    coh, rem = C.band_parts(sp, "L", 20.0, 20000.0, fs=G)
    assert coh > 100 * rem


def test_remainder_block_never_finer_than_its_limit():
    assert C.remainder_block(int(1.4 * G), G) == 65536                     # 2.93 Hz bins, 7 blocks
    for n in (1 << 21, 1 << 22, 10 * G):
        nb = C.remainder_block(n, G)
        assert G / nb >= C.REMAINDER_FINEST_HZ, (n, nb, G / nb)
    assert C.remainder_block(1 << 22, G) == 1 << 18


def test_period_average_needs_two_periods_and_a_period():
    sig = signals.make(spec("noise", RATE, level=-30.0, params={"record_s": 1.4}))
    n = sig.period * UP
    x = np.random.default_rng(1).standard_normal(n)
    with pytest.raises(ValueError):
        C.split(_grid(x, x, sig.period, 1), sig)
    sp = C.split(_grid(x, x, 0, 1), None, method="period-average")
    assert not np.any(sp.coherent["L"]) and np.array_equal(sp.remainder["L"], x)
    with pytest.raises(ValueError):
        C.split(_grid(x, x, sig.period, 1), sig, method="vector")


def test_method_by_kind():
    assert C.method_for("sine") == C.method_for("pair") == C.method_for("multitone") == "lines"
    for k in ("noise", "impulse", "staircase", "polarity-burst", "headroom-mls"):
        assert C.method_for(k) == "period-average"
    assert C.METHODS == ("lines", "period-average")
    for name in ("line_list", "fit_lines", "mains_marks", "period_average", "split", "band_sum"):
        assert callable(getattr(C, name))
    assert C.MAINS_HZ is __import__("dac.thresholds", fromlist=["x"]).MAINS_HZ


# ---- the signal's own line beside a USB frame line stays coherent [design 8.3, 5.3] --------------------------------------

def _lowtone_beside_usb(seconds=1.0, channels="LR"):
    """The 1 kHz low-level tone of [design 5.3] (16 bits, 1 LSB peak) on the grid, with a USB frame line on its own
    clock 0.5 Hz above it at 40 dB under the tone, and another at 8 kHz where the signal sends nothing."""
    sig = signals.make(spec("lowlevel-undithered", RATE, bits=16, channels=channels))
    pg = sig.period * UP                                     # 48 frames: a bin every 1 kHz
    periods = int(round(seconds * G / pg))
    x, n = _tone_record(sig, periods)
    tone = sig.lines[0]
    usb = _cos(1000.5, 0.01 * tone.amp, 0.7, n) + _cos(8000.5, 10.0 * tone.amp, 0.2, n)
    noise = np.random.default_rng(5).standard_normal(n) * 0.01 * tone.amp
    return sig, _grid(x["L"] + usb + noise, x["R"] + usb + noise, sig.period, periods), n, tone


def _bin_db(x, f, amp):
    X = np.fft.rfft(np.asarray(x, float))
    k = int(round(f * len(x) / G))
    return 20.0 * math.log10(max(2.0 * abs(X[k]) / len(x), 1e-300) / amp)


def test_lowlevel_tone_on_a_usb_frame_rate_stays_in_the_coherent_part():
    sig, g, n, tone = _lowtone_beside_usb()
    assert sig.spec.kind == "lowlevel-undithered" and C.method_for(sig.spec.kind) == "period-average"
    assert tone.freq == pytest.approx(1000.0)
    pg = sig.period * UP
    sp = C.split(g, sig)
    assert sp.method == "period-average"
    for ch in "LR":
        # the tone's line is in the coherent part at its level (within 0.1 dB), not handed to the remainder
        assert abs(_bin_db(sp.coherent[ch], 1000.0, tone.amp)) < 0.1, ch
        assert _bin_db(sp.remainder[ch], 1000.0, tone.amp) < -20.0, ch
        coh, _rem = C.band_parts(sp, ch, 900.0, 1100.0, fs=G)
        assert abs(10.0 * math.log10(coh / (0.5 * tone.amp ** 2))) < 0.1, ch
        # and its fit is marked as sharing its bin with the USB line
        (lf,) = [lf for lf in sp.lines[ch] if abs(lf.line.freq - 1000.0) < 1e-6]
        assert lf.may_include_mains
        # the 8 kHz USB line, where the signal sends nothing, is still given back to the remainder
        assert _bin_db(sp.coherent[ch], 8000.0, tone.amp) < -20.0, ch
    assert np.allclose(sp.coherent["L"] + sp.remainder["L"], g.left, atol=1e-15, rtol=0)
    # 1 kHz is a USB frame rate: it is among the bins a period average gives back, unless a line of the signal is there
    assert 1 in set(C.mains_bins(pg, G, n).tolist())
    assert set(C.mains_bins(pg, G, n, keep=C.signal_bins(sig.lines, pg, G)).tolist()) == {8}


def test_only_the_channel_that_sends_a_line_keeps_its_bin():
    # left alone driven: the right channel sends nothing at 1 kHz, so its bin there goes to the remainder as before
    sig, g, n, tone = _lowtone_beside_usb(channels="L")
    sp = C.split(g, sig)
    assert abs(_bin_db(sp.coherent["L"], 1000.0, tone.amp)) < 0.1
    assert _bin_db(sp.coherent["R"], 1000.0, tone.amp) < -60.0
    assert C.signal_bins([], 48, G).size == 0
    # a line of amp 0 (derived, nothing sent) keeps nothing
    assert C.signal_bins([dataclasses.replace(tone, amp=0.0)], sig.period * UP, G).size == 0
