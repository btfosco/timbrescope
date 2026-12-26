"""The signal library's door and its tonal signals [design 5.1 to 5.3]; dac.signals, dac.signals.tones.

Where the expected figures come from: the AES17 pairs, 41 Hz and 7993 Hz at 4:1 [AES17 6.3.6] and 18 kHz and 20 kHz
at 1:1 [AES17 6.3.5]; levels in dBFS against a full-scale sine [AES17 3.12.1 to 3.12.3], full-level dithered
signals lowered so the dithered peak just reaches the highest code [AES17 3.12.1; design 9.1], a signal that is not
one sine set by its peak [design 9.1]; the default 997 Hz at -1 dBFS [design Decision 7]; the polarity signals, a
burst of 5 cycles on and 20 off from a rising zero crossing and a 1994 Hz sine a quarter cycle behind 997 Hz
[AES17 6.2.8 a, b]; the pilot, 997 Hz at -20 dBFS [design 4.3]; signal modulation's tone at 0.4999 of the band-edge
and -5 dB [AES17 6.4.4]; the rate-check tone 50 Hz under half the rate [design 6.2, "Rate"]; the low-level tones and
the N + 1 form [design 5.3; design 6.2, "Word length, a third way"; design Appendix B]; the known-distortion signal
[design 5.3, 10.4 K4]; a frequency moved by at most a tenth of a generator's 0.05 % [AES17 5.1.4]; the band from
20 Hz to the band-edge [AES17 3.4, 4.3]. The rules of making them (co-prime loops, refusals) are the program's own
[design 5.1]; the other expected values are worked here from the signal's own definition."""
import math
import sys
import types

import numpy as np
import pytest

from dac import assent, dither, grid, levels, model
from dac import signals as S
from dac.errors import NotBuilt, SignalRefused
from dac.model import spec
from dac.signals import tones

RATES = (44100, 48000)
BITS = (16, 24)


def _params(kind):
    if kind == "pair":
        return {"name": "hf"}
    if kind == "known-distortion":
        return {"h": 3, "ratio_db": -60.0, "phase_deg": 30.0, "other_hz": 1500.0}
    return {}


def _fresh(s):
    S.clear_cache()
    return S.make(s)


def test_kinds_table_is_every_pcm_kind_of_both_modules():
    assert set(S.KINDS) == set(model.KINDS_PCM)
    assert {k for k, m in S.KINDS.items() if m == "tones"} == set(tones.KINDS)
    assert set(S.KINDS.values()) == {"tones", "exact", "response"}
    # [AES17 6.3.6]: 41 Hz and 7993 Hz at 4:1; [AES17 6.3.5]: tones 2 kHz apart, the upper at 20 kHz, equal levels
    assert S.AES17_PAIRS["mod"] == (41.0, 7993.0, 4.0) and S.AES17_PAIRS["hf"] == (18000.0, 20000.0, 1.0)


@pytest.mark.parametrize("kind", tones.KINDS)
def test_every_tonal_kind_at_both_rates_and_word_lengths(kind):
    for rate in RATES:
        for bits in BITS:
            s = spec(kind, rate, bits=bits, params=_params(kind))
            sig = _fresh(s)
            assert isinstance(sig, model.PcmSignal) and sig.spec == s
            assert sig.codes.dtype == np.int32 and sig.codes.shape == (sig.period, 2)
            assert sig.ideal.shape == (sig.period, 2)
            top = 1 << (bits - 1)
            assert sig.codes.min() >= -top and sig.codes.max() <= top - 1
            assert sig.rounding == "nearest, ties to even"
            assert sig.digest == model.digest(s, sig.codes) and sig.digest.startswith("sha256:")
            assert np.array_equal(sig.frames(0, sig.period), sig.codes)
            assert sig.looped is (kind == "zero" and s.zero == "codes")
            if kind == "zero":
                assert sig.lines == ()
                continue
            assert sig.lines and {l.channel for l in sig.lines} == {"L", "R"}
            for l in sig.lines:
                assert l.freq == pytest.approx(l.cycles * rate / sig.period, rel=1e-12)
                assert 0 < l.freq < rate / 2
            # the figures are of the codes as sent
            d = levels.figures(None, sig.codes, bits, sig.figures.peak_formula)
            assert sig.figures == model.LevelFigures(**d)
            assert sig.figures.true_peak <= 1.0


def test_same_spec_same_digest_and_another_seed_another_for_dithered_kinds():
    for kind in tones.KINDS:
        s = spec(kind, 48000, bits=16, params=_params(kind))
        a = _fresh(s)
        b = _fresh(spec(kind, 48000, bits=16, params=_params(kind)))
        assert a.digest == b.digest and np.array_equal(a.codes, b.codes)
        c = _fresh(s.with_(seed=2))
        assert c.digest != a.digest
        assert not np.array_equal(c.codes, a.codes)       # the dither itself differs, not only the description


def test_make_keeps_a_signal_by_its_key():
    S.clear_cache()
    s = spec("sine", 48000)
    assert S.make(s) is S.make(spec("sine", 48000, seed=1))
    assert S.make(s) is not S.make(s.with_(seed=3))


def test_minus_one_dbfs_sine_reads_minus_one_dbfs():
    for rate in RATES:
        for bits in BITS:
            for dith in ("tpdf", "off"):
                sig = _fresh(spec("sine", rate, bits=bits, level=-1.0, dither=dith))
                assert sig.figures.rms_dbfs == pytest.approx(-1.00, abs=0.01)
                assert sig.figures.peak_formula == pytest.approx(10 ** (-1 / 20), rel=1e-12)
                assert sig.lines[0].freq == 997.0 and sig.lines[0].cycles == 997 * sig.period // rate


def test_default_sine_is_997_hz_and_decision_7_level():
    # 997 Hz, AES17's test frequency throughout; the level of [design Decision 7]
    sig = _fresh(spec("sine", 44100))
    assert sig.period == 44100 and sig.lines[0].cycles == 997 and sig.lines[0].freq == 997.0
    assert sig.figures.peak_formula == pytest.approx(10 ** (tones.DEFAULT_LEVEL_DBFS / 20))
    assert not any("moved" in n for n in sig.notes)


def test_pair_largest_sample_is_that_of_the_sine_with_the_same_peak():
    # 60 Hz is an exact sub-multiple of both rates, so "60-7k" is refused undithered (tested with the refusals)
    for name in ("hf", "mod", "19-20k", "700-1700"):
        for bits in BITS:
            rate = 48000
            pair = _fresh(spec("pair", rate, bits=bits, level=-3.0, dither="off", params={"name": name}))
            sine = _fresh(spec("sine", rate, bits=bits, level=-3.0, dither="off"))
            assert pair.figures.largest_sample == sine.figures.largest_sample
            assert pair.figures.peak_formula == pytest.approx(sine.figures.peak_formula, rel=1e-12)
            # cosines peaking together on frame 0: the true peak is that sample
            assert pair.figures.true_peak == pytest.approx(pair.figures.largest_sample, abs=2.0 / (1 << (bits - 1)))
            f1, f2, r = S.AES17_PAIRS[name]
            a1, a2 = [l.amp for l in pair.lines if l.channel == "L"]
            assert a1 / a2 == pytest.approx(r, rel=1e-12)


def test_dithered_pair_level_is_that_of_the_sine_with_the_same_peak():
    for name in ("hf", "mod"):
        pair = _fresh(spec("pair", 48000, bits=16, level=-3.0, params={"name": name}))
        assert pair.figures.peak_formula == pytest.approx(10 ** (-3 / 20), rel=1e-12)
        assert sum(l.amp for l in pair.lines if l.channel == "L") == pytest.approx(10 ** (-3 / 20), rel=1e-12)
        # the ideal peaks together on frame 0; the dithered codes within the dither and rounding of it
        assert pair.ideal[0, 0] == pytest.approx(10 ** (-3 / 20) * 32768, rel=1e-12)
        assert abs(pair.figures.largest_sample - 10 ** (-3 / 20)) <= 2.0 / 32768
        assert pair.figures.true_peak <= 10 ** (-3 / 20) + 3.0 / 32768
    # a dithered pair at full level is lowered so its dithered peak just reaches the highest code
    full = _fresh(spec("pair", 48000, bits=16, level=0.0, params={"name": "hf"}))
    assert full.figures.peak_formula == pytest.approx(32766 / 32768, rel=1e-12)


def test_pair_by_frequencies_and_its_mistakes():
    sig = _fresh(spec("pair", 48000, params={"f1": 1000.0, "f2": 1300.0, "ratio": 2}))
    assert len([l for l in sig.lines if l.channel == "L"]) == 2
    with pytest.raises(ValueError):
        S.make(spec("pair", 48000, params={"name": "hf", "f1": 1000.0, "f2": 2000.0}))
    with pytest.raises(ValueError):
        S.make(spec("pair", 48000, params={"name": "nope"}))
    with pytest.raises(ValueError):
        S.make(spec("pair", 48000, params={"f1": 1000.0}))


def test_cycles_are_coprime_with_the_loop_and_a_move_is_noted():
    # 18 and 20 kHz at 48 kHz share factors with every loop of whole hertz: both move, each noted
    sig = _fresh(spec("pair", 48000, params={"name": "hf"}))
    for l in sig.lines:
        assert math.gcd(l.cycles, sig.period) == 1
        assert grid.distinct_phases(sig.period, l.cycles) == sig.period
    moved = [n for n in sig.notes if "moved to" in n]
    assert len(moved) == 2 and "18000 Hz" in moved[0] and "20000 Hz" in moved[1]
    for l, asked in zip([l for l in sig.lines if l.channel == "L"], (18000.0, 20000.0)):
        assert abs(l.freq - asked) / asked <= grid.LOOP_MOVE_TOL_REL
    # 16 kHz at 48 kHz: the single-tone case, through dac.grid
    s16 = _fresh(spec("sine", 48000, freq=16000.0))
    l = s16.lines[0]
    assert math.gcd(l.cycles, s16.period) == 1 and l.freq != 16000.0
    assert any("16000 Hz moved to" in n for n in s16.notes)
    # the rate-check tone at 44.1 kHz: 22 kHz moves, noted
    rc = _fresh(spec("ratecheck", 44100))
    assert abs(rc.lines[0].freq - 22000.0) < 22000.0 * grid.LOOP_MOVE_TOL_REL
    assert math.gcd(rc.lines[0].cycles, rc.period) == 1 and any("moved" in n for n in rc.notes)


def test_over_full_scale_and_exact_submultiple_are_refused():
    with pytest.raises(SignalRefused) as e:
        S.make(spec("sine", 48000, level=0.5))
    assert e.value.code == "over_full_scale" and "full scale" in e.value.words
    with pytest.raises(SignalRefused) as e:
        S.make(spec("pair", 48000, level=0.2, params={"name": "mod"}))
    assert e.value.code == "over_full_scale"
    with pytest.raises(SignalRefused) as e:
        S.make(spec("known-distortion", 48000, level=0.3, params={"h": 2, "ratio_db": -10.0}))
    assert e.value.code == "over_full_scale"
    # its level is its peak [design 9.1]: just under full scale is made, lowered to the highest code
    assert _fresh(spec("known-distortion", 48000, level=-0.1, params={"h": 2, "ratio_db": -10.0})).figures.true_peak <= 1.0
    with pytest.raises(SignalRefused) as e:
        S.make(spec("known-distortion", 48000, level=-0.1, params={"h": 2, "ratio_db": -10.0, "level_of": "tone"}))
    assert e.value.code == "over_full_scale"
    with pytest.raises(SignalRefused) as e:
        S.make(spec("sine", 48000, freq=12000.0, dither="off"))
    assert e.value.code == "exact_submultiple" and "12000 Hz" in e.value.words
    with pytest.raises(SignalRefused) as e:
        S.make(spec("sine", 48000, freq=1000.0, dither="off"))
    assert e.value.code == "exact_submultiple"
    with pytest.raises(SignalRefused) as e:
        S.make(spec("pair", 48000, dither="off", params={"name": "60-7k"}))
    assert e.value.code == "exact_submultiple" and "60 Hz" in e.value.words
    # the same tones dithered are made; an undithered tone that is no sub-multiple is made
    assert _fresh(spec("sine", 48000, freq=12000.0)).lines
    assert _fresh(spec("sine", 48000, freq=997.0, dither="off")).looped
    with pytest.raises(SignalRefused) as e:
        S.make(spec("warble", 48000))
    assert e.value.code == "unknown_kind"


def test_full_level_signals_are_lowered_to_the_highest_code():
    for dith, room in (("tpdf", 2.0), ("off", 1.0)):
        sig = _fresh(spec("sine", 48000, bits=16, level=0.0, dither=dith))
        assert sig.figures.peak_formula == pytest.approx((32768 - room) / 32768, rel=1e-12)
        assert any("AES17 3.12.1" in n for n in sig.notes)
        assert sig.codes.max() <= 32767
        # every pass's dither stays within the word: nothing clips
        if dith == "tpdf":
            for p in range(1, 4):
                fr = sig.frames(p * sig.period, sig.period)
                assert fr.max() <= 32767 and fr.min() >= -32767
    assert not any("3.12.1" in n for n in _fresh(spec("sine", 48000, bits=16, level=-1.0)).notes)


def test_pilot_is_minus_twenty_dbfs():
    # one second of 997 Hz at -20 dBFS [design 4.3]
    for rate in RATES:
        for bits in BITS:
            sig = _fresh(spec("pilot", rate, bits=bits))
            assert sig.figures.rms_dbfs == pytest.approx(-20.0, abs=0.02)
            assert sig.lines[0].freq == 997.0 and not sig.looped


def test_two_tone_polarity_signal_second_harmonic_lags_a_quarter_cycle():
    # [AES17 6.2.8 b]: 997 Hz summed with 1994 Hz shifted by minus a quarter cycle; the peaks worked out below
    for rate in RATES:
        sig = _fresh(spec("polarity-two-tone", rate, bits=24, dither="off"))
        c1, c2 = assent.lines_at(sig, [997.0, 1994.0])
        assert abs(c1) == pytest.approx(abs(c2), rel=1e-6)
        # the fundamental is a sine from a positive-going zero crossing at frame 0 (cosine phase -90 degrees); a
        # 1994 Hz sine in step with it would have cosine phase 2 x that + 90 degrees; the harmonic is 90 behind that
        assert np.angle(c1) == pytest.approx(-np.pi / 2.0, abs=1e-6)
        in_step = 2.0 * np.angle(c1) + np.pi / 2.0
        lag = (np.angle(c2) - in_step + np.pi) % (2.0 * np.pi) - np.pi
        assert lag == pytest.approx(-np.pi / 2.0, abs=1e-6)
        # the waveform is lopsided, so its polarity can be read: peaks +2 and -1.125 in units of each tone
        x = sig.codes[:, 0].astype(float)
        assert x.max() / -x.min() == pytest.approx(2.0 / 1.125, rel=1e-3)
        assert sig.figures.peak_formula == pytest.approx(10 ** (-1 / 20), rel=1e-6)


def test_polarity_burst_five_on_twenty_off_from_a_rising_zero_crossing():
    # [AES17 6.2.8 a]: 997 Hz switched on at a rising zero crossing, 5 cycles on and 20 off
    for rate in RATES:
        sig = _fresh(spec("polarity-burst", rate, bits=24, dither="off"))
        n = sig.period
        x = sig.codes[:, 0]
        k = sig.lines[0].cycles
        assert k % 25 == 0 and math.gcd(k, n) == 1
        bursts = k // 25
        assert x[0] == 0 and x[1] > 0
        # every burst: on for its first 5 of 25 cycles, then zero
        phase = (k * np.arange(n, dtype=np.int64)) % (25 * n)          # cycles x n, counted from frame 0
        assert np.all(x[phase >= 5 * n] == 0)
        burst_of = (k * np.arange(n, dtype=np.int64)) // (25 * n)
        assert all(np.any(x[(burst_of == b) & (phase < 5 * n)] != 0) for b in range(bursts))
        # five whole cycles: the sign changes nine times inside the first burst
        on = int(np.argmax(phase >= 5 * n))
        s = np.sign(x[1:on - 1])
        assert np.count_nonzero(s[1:] * s[:-1] < 0) == 9
        # the move is within the library's own tolerance (a tenth of [AES17 5.1.4]'s 0.05 %), as for every other tone
        assert abs(sig.lines[0].freq - 997.0) / 997.0 <= grid.LOOP_MOVE_TOL_REL


def test_polarity_burst_line_is_what_its_bin_carries_and_it_has_no_thdn():
    for rate in RATES:
        for dith in ("off", "tpdf"):
            sig = _fresh(spec("polarity-burst", rate, bits=16, level=-1.0, dither=dith))
            line = sig.lines[0]
            c = assent.lines_at(sig, [line.freq])[0]
            assert line.amp == pytest.approx(abs(c), rel=1e-4)
            assert line.phase == pytest.approx(np.angle(c), abs=1e-4)
            # 5 of every 25 cycles: a fifth of the tone while on, whose peak is the level asked
            assert sig.figures.peak_formula == pytest.approx(10 ** (-1 / 20), rel=1e-12)
            assert line.amp == pytest.approx(0.2 * sig.figures.peak_formula, rel=1e-3)
            a = assent.as_sent(sig)
            assert a.thdn_db is None and "gat" in a.thdn_why
            assert a.to_json()["thdnWhy"] == a.thdn_why


def test_zero_codes_is_all_zeros_and_zero_dither_is_dither_alone():
    z = _fresh(spec("zero", 48000, bits=16, zero="codes"))
    assert z.looped and not z.codes.any() and not z.frames(5 * z.period, 100).any()
    d = _fresh(spec("zero", 48000, bits=16, zero="dither"))
    assert not d.looped and d.codes.any()
    assert set(np.unique(d.codes).tolist()) <= {-1, 0, 1}
    # fresh dither every pass [design 5.2]: pass 1 is not pass 0
    assert not np.array_equal(d.frames(d.period, d.period), d.codes)
    with pytest.raises(ValueError):
        S.make(spec("zero", 48000, zero="dither", dither="off"))


def test_dithered_passes_are_made_as_the_model_makes_them():
    sig = _fresh(spec("sine", 44100, bits=16, level=-20.0, seed=7))
    want = dither.clip_codes(dither.quantise(sig.ideal + dither.pass_dither(7, 0, sig.period, 2)), 16)
    assert np.array_equal(sig.codes, want)
    want1 = dither.clip_codes(dither.quantise(sig.ideal + dither.pass_dither(7, 1, sig.period, 2)), 16)
    assert np.array_equal(sig.frames(sig.period, sig.period), want1)


def test_an_undriven_channel_carries_what_zero_says():
    a = _fresh(spec("sine", 48000, bits=16, channels="L", zero="codes"))
    assert not a.codes[:, 1].any() and a.codes[:, 0].any()
    assert not a.frames(a.period, a.period)[:, 1].any()
    assert {l.channel for l in a.lines} == {"L"}
    b = _fresh(spec("sine", 48000, bits=16, channels="R", zero="dither"))
    assert b.codes[:, 0].any() and set(np.unique(b.codes[:, 0]).tolist()) <= {-1, 0, 1}
    assert {l.channel for l in b.lines} == {"R"}
    c = _fresh(spec("sine", 48000, bits=16, channels="L", dither="off"))
    assert not c.codes[:, 1].any() and any("undriven" in n for n in c.notes)


def test_lowlevel_dithered_tone_is_one_lsb_of_its_word():
    # [design 5.3]: one LSB peak, 20 log10(2^-(bits-1)): -90.31 dBFS at 16 bits, -138.47 at 24, worked here
    for bits, dbfs in ((16, -90.31), (24, -138.47)):
        sig = _fresh(spec("lowlevel-dithered", 48000, bits=bits))
        assert sig.figures.peak_formula == 1.0 / (1 << (bits - 1))
        assert 20 * math.log10(sig.figures.peak_formula) == pytest.approx(dbfs, abs=0.01)
        assert sig.lines[0].amp == sig.figures.peak_formula and not sig.looped
    with pytest.raises(ValueError):
        S.make(spec("lowlevel-dithered", 48000, dither="off"))
    for bad in (17, 3, 15.5):
        with pytest.raises(ValueError):
            S.make(spec("lowlevel-dithered", 48000, bits=16, params={"n_bits": bad}))


def test_lowlevel_dithered_tone_n_plus_one_form_is_one_lsb_of_n_bits_dithered_for_n_plus_one():
    # [design 5.3]: 1 LSB peak of the 16-bit word (-90.3 dBFS), dithered for 17 bits: the codes and the dither are of 17
    # bits
    sig = _fresh(spec("lowlevel-dithered", 48000, bits=17, seed=4, params={"n_bits": 16}))
    assert sig.figures.peak_formula == 2.0 ** -15
    assert 20 * math.log10(sig.figures.peak_formula) == pytest.approx(-90.31, abs=0.01)
    assert np.abs(sig.ideal[:, 0]).max() == pytest.approx(2.0, abs=1e-3)         # 2 LSBs of the 17-bit word
    want = dither.clip_codes(dither.quantise(sig.ideal + dither.pass_dither(4, 0, sig.period, 2)), 17)
    assert np.array_equal(sig.codes, want)
    assert any("16-bit word" in n and "17 bits" in n for n in sig.notes)


def test_n_plus_one_form_kept_to_n_bits_gives_appendix_b_by_each_rule():
    """[design Appendix B, T24]: the tone dithered for N + 1 bits, kept to N = 16 bits by each rule. Floor: even
    harmonics near
    -113 dBFS, the tone's level unchanged; ties to even: third -102.5, fifth -117.9 dBFS, tone 2.0 dB low; ..."""
    from dac.checkvalues import B
    from dac.sim.faults import keep_bits
    sig = _fresh(spec("lowlevel-dithered", 48000, bits=17, seed=9, params={"n_bits": 16}))
    n, k = sig.period, sig.lines[0].cycles
    passes = 16
    runs = [sig.frames(p * n, n)[:, 0] for p in range(passes)]
    for rule in dither.RULES:
        row = B["truncation"][rule]
        acc = sum(np.fft.rfft(keep_bits(x, 17, 16, rule).astype(float)) for x in runs) / passes
        lvl = lambda h: 20 * math.log10(2 * abs(acc[h * k]) / n / 65536)       # dBFS, a sine's peak over full scale
        even, odd = max(lvl(h) for h in (2, 4, 6)), max(lvl(h) for h in (3, 5, 7))
        if row["harmonics"] == "even":
            assert even > odd + 20, (rule, even, odd)
        else:
            assert odd > even + 20, (rule, even, odd)
        tol = 1.0 if row["levels_near"] else 0.3
        for h, want in row["levels_dbfs"].items():
            assert lvl(h) == pytest.approx(want, abs=tol), (rule, h)
        assert lvl(1) - (-90.309) == pytest.approx(row["tone_shift_db"], abs=0.3), rule


def test_sigmod_and_ratecheck_frequencies_and_levels():
    # [AES17 6.4.4]: a sine at 0.4999 of the band-edge, 5 dB under full scale; the rate-check tone 50 Hz under half
    # the rate [design 6.2, "Rate"]
    for rate in RATES:
        s = _fresh(spec("sigmod", rate, bits=24))
        # 9998 Hz needs no move at either rate: 4999 cycles (a prime) in half a second
        assert s.lines[0].freq == pytest.approx(9998.0, abs=1e-9)
        assert s.figures.rms_dbfs == pytest.approx(-5.0, abs=0.01)
    # 0.4999 of another band-edge: 0.4999 x 22 kHz = 10997.8 Hz, moved onto a co-prime bin
    e = _fresh(spec("sigmod", 48000, bits=24, params={"band_edge_hz": 22000.0}))
    assert abs(e.lines[0].freq - 10997.8) / 10997.8 <= grid.LOOP_MOVE_TOL_REL
    for rate in RATES:
        r = _fresh(spec("ratecheck", rate, bits=24))
        assert r.lines[0].freq == pytest.approx(rate / 2 - 50.0, rel=grid.LOOP_MOVE_TOL_REL)


def test_known_distortion_harmonic_at_its_ratio_and_phase():
    # the known-distortion signal [design 5.3, 10.4 K4; AP 2700 p.105]: its harmonics at the ratios and phase asked
    for deg in (0.0, 90.0, 225.0):
        sig = _fresh(spec("known-distortion", 48000, bits=24, dither="off",
                          params={"h": 3, "ratio_db": -40.0, "phase_deg": deg, "other_hz": 1501.0, "other_db": -50.0}))
        tone, harm, other = [l for l in sig.lines if l.channel == "L"]
        assert harm.cycles == 3 * tone.cycles and harm.role == "harmonic" and harm.order == 3
        c = assent.lines_at(sig, [tone.freq, harm.freq, other.freq])
        assert 20 * math.log10(abs(c[1]) / abs(c[0])) == pytest.approx(-40.0, abs=0.01)
        assert 20 * math.log10(abs(c[2]) / abs(c[0])) == pytest.approx(-50.0, abs=0.01)
        assert math.degrees(np.angle(c[1])) % 360 == pytest.approx(deg, abs=0.05)
        assert other.freq / tone.freq % 1 != 0
    with pytest.raises(ValueError):
        S.make(spec("known-distortion", 48000, params={"h": 2, "ratio_db": -60.0, "other_hz": 1994.0}))
    with pytest.raises(ValueError):
        S.make(spec("known-distortion", 48000, params={"h": 2}))


def test_known_distortion_other_tone_is_never_moved_onto_a_harmonic():
    # a hair off the second harmonic: the move onto co-prime bins must not land it on the harmonic's own bin, nor on
    # any multiple of the tone
    for rate in RATES:
        for other in (1994.01, 2991.002):
            sig = _fresh(spec("known-distortion", rate, params={"h": 2, "ratio_db": -60.0, "other_hz": other}))
            tone, harm, oth = [l for l in sig.lines if l.channel == "L"]
            assert oth.cycles % tone.cycles != 0 and oth.cycles != harm.cycles
            assert len({tone.cycles, harm.cycles, oth.cycles}) == 3
            for l, asked in ((tone, 997.0), (oth, other)):
                assert abs(l.freq - asked) / asked <= grid.LOOP_MOVE_TOL_REL
    # a pair a hair off 1:2 keeps its tones off each other's harmonics too
    p = _fresh(spec("pair", 48000, params={"f1": 1000.0, "f2": 2000.01}))
    a, b = [l.cycles for l in p.lines if l.channel == "L"]
    assert b % a != 0


def test_known_distortion_level_is_that_of_a_sine_with_the_same_peak():
    # [design 9.1]: a signal that is not one sine is set by its peak
    for h, ratio, deg in ((2, -6.0, 0.0), (3, -20.0, 90.0), (2, -60.0, 45.0)):
        sig = _fresh(spec("known-distortion", 48000, bits=24, level=-6.0, dither="off",
                          params={"h": h, "ratio_db": ratio, "phase_deg": deg}))
        assert sig.figures.peak_formula == pytest.approx(10 ** (-6 / 20), rel=1e-9)
        assert abs(sig.figures.largest_sample - 10 ** (-6 / 20)) < 1e-3
    # asked for, the tone's own level instead, so that stepping the phase leaves the tone where it is
    t = _fresh(spec("known-distortion", 48000, bits=24, level=-6.0, dither="off",
                    params={"h": 2, "ratio_db": -6.0, "level_of": "tone"}))
    assert t.lines[0].amp == pytest.approx(10 ** (-6 / 20), rel=1e-12)
    assert t.figures.peak_formula > 10 ** (-6 / 20) * 1.2
    with pytest.raises(ValueError):
        S.make(spec("known-distortion", 48000, params={"h": 2, "ratio_db": -6.0, "level_of": "rms"}))


def _stub_signal(s, true_peak):
    codes = np.zeros((8, 2), dtype=np.int32)
    figs = model.LevelFigures(peak_formula=0.5, largest_sample=0.5, true_peak=true_peak, rms_dbfs=-6.0)
    return model.PcmSignal(spec=s, period=8, ideal=codes.astype(float), codes=codes, lines=(), figures=figs,
                           looped=True, digest=model.digest(s, codes))


def test_exact_kinds_dispatch_and_the_door_refuses_overs_but_lets_through_kinds_defined_to_exceed(monkeypatch):
    stub = types.ModuleType("dac.signals.exact")
    stub.make = lambda s: _stub_signal(s, 1.4)
    monkeypatch.setitem(sys.modules, "dac.signals.exact", stub)
    S.clear_cache()
    # undithered at an exact sub-multiple (the J-test's 12 kHz) is fine: defined that way
    assert S.make(spec("peaks-between", 48000, dither="off", params={"divisor": 4})).figures.true_peak == 1.4
    with pytest.raises(SignalRefused) as e:
        S.make(spec("square", 48000, dither="off"))
    assert e.value.code == "over_full_scale"
    stub.make = lambda s: _stub_signal(s, 0.7)
    sig = S.make(spec("jtest", 48000, dither="off"))
    assert sig.spec.kind == "jtest"
    S.clear_cache()


def test_a_kind_whose_module_is_absent_is_not_built(monkeypatch):
    monkeypatch.setitem(sys.modules, "dac.signals.exact", None)     # import of it fails as if the file were absent
    S.clear_cache()
    with pytest.raises(NotBuilt) as e:
        S.make(spec("toggle", 48000, dither="off"))
    assert e.value.code == "not_built"


def test_a_planted_over_from_the_tonal_module_is_refused(monkeypatch):
    monkeypatch.setattr(tones, "make", lambda s: _stub_signal(s, 1.001))
    S.clear_cache()
    with pytest.raises(SignalRefused) as e:
        S.make(spec("sine", 48000, bits=16))
    assert e.value.code == "over_full_scale"
    # one LSB over full scale is an over [design 5.1]: refused
    monkeypatch.setattr(tones, "make", lambda s: _stub_signal(s, 1.0 + 1.0 / 32768))
    S.clear_cache()
    with pytest.raises(SignalRefused) as e:
        S.make(spec("sine", 48000, bits=16))
    assert e.value.code == "over_full_scale"
    # within the rounding allowance of dither interpolated at a crest (under half an LSB): made
    assert S.OVER_SLACK_LSB < 1.0
    monkeypatch.setattr(tones, "make", lambda s: _stub_signal(s, 1.0 + 0.25 / 32768))
    S.clear_cache()
    assert S.make(spec("sine", 48000, bits=16)) is not None
    S.clear_cache()


# ---- the band-edge [AES17 3.4, 4.3] ------------------------------------------------------------------

def test_the_hf_pairs_20_khz_tone_never_moves_above_a_20_khz_edge_at_any_pcm_rate():
    """Two tones sharing a loop take dac.grid's edge rule too: a tone asked at the band-edge is moved only into the
    band. Without it the 18 + 20 kHz pair's 20 kHz tone went to 20000.6 Hz at 48 kHz and 20001 Hz at 384 kHz, past
    the band every AES17 sum reads to, and the pair's own lower tone or 20 Hz never below 20 Hz."""
    from app.settings import DAC_RATES
    for rate in DAC_RATES:
        for name in ("hf", "19-20k"):
            sig = _fresh(spec("pair", rate, bits=24, level=0.0, params={"name": name}))
            tones_ = sorted(ln.freq for ln in sig.lines if ln.channel == "L")
            assert tones_[-1] <= 20000.0, (rate, name, tones_)
            assert abs(tones_[-1] / 20000.0 - 1) <= grid.LOOP_MOVE_TOL_REL, (rate, name, tones_)
    # the shared loop itself, with a low tone at 20 Hz: neither end moves out of the band
    for rate in (48000, 96000, 384000):
        n, ks = tones._shared_loop(rate, [20.0, 20000.0])
        f = [k * rate / n for k in ks]
        assert f[0] >= 20.0 and f[1] <= 20000.0, (rate, f)


def test_band_edge_hz_reaches_loop_length_on_every_tonal_kind(monkeypatch):
    """Every tonal kind takes band_edge_hz, given to dac.grid.loop_length as the upper of its edges (20 Hz the lower):
    at 192 kHz a 40 kHz tone moves up to 40001.95 Hz with no edge given, and stays under a 40 kHz edge with one."""
    seen = []
    real = grid.loop_length

    def spy(rate, freq, **kw):
        seen.append(kw.get("edges"))
        return real(rate, freq, **kw)
    monkeypatch.setattr(grid, "loop_length", spy)
    S.clear_cache()
    S.make(spec("sine", 96000, bits=24, freq=30000.0, params={"band_edge_hz": 40000.0}))
    S.make(spec("ratecheck", 96000, bits=24, params={"band_edge_hz": 40000.0}))
    assert seen == [(grid.AES17_LOW_HZ, 40000.0)] * 2
    seen.clear()
    S.make(spec("sine", 96000, bits=24, freq=30000.0))
    assert seen == [(grid.AES17_LOW_HZ, 20000.0)]                 # the default: [AES17 4.3]'s 20 kHz
    monkeypatch.setattr(grid, "loop_length", real)
    free = _fresh(spec("sine", 192000, bits=24, freq=40000.0, level=-20.0))
    held = _fresh(spec("sine", 192000, bits=24, freq=40000.0, level=-20.0, params={"band_edge_hz": 40000.0}))
    assert free.lines[0].freq > 40000.0 and held.lines[0].freq <= 40000.0
    # the pair and the known-distortion signal (several tones on one loop) take it too
    pair = _fresh(spec("pair", 192000, bits=24, level=-1.0, params={"f1": 38000.0, "f2": 40000.0,
                                                                     "band_edge_hz": 40000.0}))
    assert max(ln.freq for ln in pair.lines) <= 40000.0
    for bad in (0.0, 10.0, "edge", True):
        with pytest.raises(ValueError):
            _fresh(spec("sine", 48000, bits=24, params={"band_edge_hz": bad}))
