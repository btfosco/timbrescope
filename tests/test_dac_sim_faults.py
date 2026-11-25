"""Deliberate path faults and the simulated DAC's further behaviours
[design 13.1, 4.4; design Appendix B's truncation rules].

Signals are made inline as integer codes, so that nothing of the signal library is relied on; every figure is read
here by plain least squares or an FFT of whole periods, never by the analysis.

The faults and the simulated DAC are the program's own [design 13.1]. Where the expected figures come from: each
rounding rule's harmonics and level shift, and the low-bits and sub-LSB results
[design Appendix B; design 6.2, "Word length", the second and third ways]; triangular dither of +-1 LSB [AES17 5.1.3],
whose error with the rounding is 0.5 LSB RMS (1/6 + 1/12 = 1/4 LSB^2, worked here); the rate-check tone and its image,
100 Hz above it, or at 26.0 kHz once resampled [design 6.2, "Rate"; 5.3]; DoP's lock after 32 marked frames [DoP 1.1 §4]
and the hiss of a DAC without DoP, near -50 dBFS [design 4.4]; 0 dB SA-CD at PCM full scale less the DAC's offset
[design 9.2; SA-CD Part 2 E.1]; the mute after 1024 zero frames (the design's example of a common chip [design 4.3]; a
mute on digital zero [Dunn AN-5 p.106]); the idle tone that moves with the DC offset
[Dunn AN-5 pp.107-108; design 13.1, T29]; the clipped cosine's Fourier series and the saturating interpolator's hold
[design 13.1, T11], worked here.
"""
import ast
import math
from pathlib import Path

import numpy as np

from dac.checkvalues import B
from dac.dither import RULES, pass_dither, quantise
from dac.files import dop
from dac.sim import SimulatedDac
from dac.sim.dac import filter_response
from dac.sim.faults import FAULTS, Fault, FaultyFeed, apply, fault, keep_bits, resample_response

TRUNC = B["truncation"]


def db(x):
    return 20 * math.log10(x)


def array_frames(codes):
    """frames(start, n) over an array of codes [n, 2], zeros outside it."""
    codes = np.asarray(codes, dtype=np.int64)

    def frames(start, count):
        out = np.zeros((count, 2), dtype=np.int64)
        a, b = max(start, 0), min(start + count, len(codes))
        if b > a:
            out[a - start:b - start] = codes[a:b]
        return out
    return frames


def fit(x, fs, freqs, t0=0.0):
    """Least-squares peak amplitudes and cosine phases at freqs, with a constant, at t0 + k / fs."""
    t = t0 + np.arange(len(x)) / fs
    cols = [np.ones_like(t)]
    for f in freqs:
        cols += [np.cos(2 * np.pi * f * t), np.sin(2 * np.pi * f * t)]
    sol, *_ = np.linalg.lstsq(np.array(cols).T, x, rcond=None)
    amps = [math.hypot(sol[1 + 2 * i], sol[2 + 2 * i]) for i in range(len(freqs))]
    phases = [math.atan2(-sol[2 + 2 * i], sol[1 + 2 * i]) for i in range(len(freqs))]
    return amps, phases


# ------------------------------------------------------------------------------------------------ keep_bits by hand

def test_keep_bits_each_rule_on_hand_values():
    # a 20-bit word into a path keeping 16: each code over 16, by the rule, times 16
    codes = np.array([-24, -16, -9, -8, -7, 0, 7, 8, 9, 24, 40])
    want = {
        "floor":        [-2, -1, -1, -1, -1, 0, 0, 0, 0, 1, 2],
        "nearest-up":   [-1, -1, -1, 0, 0, 0, 0, 1, 1, 2, 3],
        "nearest-even": [-2, -1, -1, 0, 0, 0, 0, 0, 1, 2, 2],
        "nearest-away": [-2, -1, -1, -1, 0, 0, 0, 1, 1, 2, 3],
        "toward-zero":  [-1, -1, 0, 0, 0, 0, 0, 0, 0, 1, 2],
    }
    assert set(want) == set(RULES)
    for rule in RULES:
        got = keep_bits(codes, 20, 16, rule)
        assert list(got) == [16 * w for w in want[rule]], rule
    # the top code rounds up past the kept word's range and is held at its top code
    top = (1 << 19) - 1
    assert keep_bits(np.array([top]), 20, 16, "nearest-even")[0] == 32767 * 16
    assert keep_bits(np.array([-(1 << 19)]), 20, 16, "floor")[0] == -32768 * 16
    # keeping every bit changes nothing
    assert list(keep_bits(codes, 20, 20, "floor")) == list(codes)
    for bad in (dict(keep=0, rule="floor"), dict(keep=16, rule="round")):
        try:
            keep_bits(codes, 20, **bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)


# ------------------------------------------------------------------------- [design Appendix B], path of 16 bits

RATE, PERIOD, TONE = 48000, 48000, 997          # 997 whole cycles in the period: every harmonic on a bin
PASSES = 16


def delivered_spectrum(rule, *, dither_bits, keep=16):
    """The vector average over passes of the spectrum (peak amplitude, LSBs of keep + 1 bits) of a 1 LSB (of `keep`
    bits) 997 Hz tone dithered for `dither_bits` bits, delivered by a path keeping `keep` of keep + 1 bits by `rule`."""
    n = np.arange(PERIOD)
    x1 = np.cos(2 * np.pi * np.mod(TONE * n / PERIOD, 1.0) + 0.3)             # 1 LSB peak of the kept word
    acc = 0
    for p in range(PASSES):
        d = pass_dither(11, p, PERIOD, 1)[:, 0]
        if dither_bits == keep + 1:
            c = quantise(2 * x1 + d, "nearest-even")
        else:
            c = 2 * quantise(x1 + d, "nearest-even")
        out = keep_bits(c, keep + 1, keep, rule)
        acc = acc + np.fft.rfft(out) * 2 / PERIOD
    return acc / PASSES


def level_dbfs(spec, h, keep=16):
    return db(abs(spec[h * TONE]) / 2 ** keep)      # a sine's peak over full scale: its level against a full-scale sine


def test_appendix_b_harmonics_and_tone_for_each_rule():
    for rule in RULES:
        row = TRUNC[rule]
        spec = delivered_spectrum(rule, dither_bits=17)
        even = max(level_dbfs(spec, h) for h in (2, 4, 6))
        odd = max(level_dbfs(spec, h) for h in (3, 5, 7))
        if row["harmonics"] == "even":
            assert even > odd + 20, (rule, even, odd)
        else:
            assert odd > even + 20, (rule, even, odd)
        tol = 1.0 if row["levels_near"] else 0.3
        for h, want in row["levels_dbfs"].items():
            assert abs(level_dbfs(spec, h) - want) < tol, (rule, h, level_dbfs(spec, h), want)
        # the tone's level against the tone as sent (1 LSB of 16 bits, 2 of 17)
        shift = db(abs(spec[TONE]) / 2.0)
        assert abs(shift - row["tone_shift_db"]) < 0.3, (rule, shift)


def test_appendix_b_floor_at_24_bits_gives_even_harmonics_near_minus_160_7_dbfs():
    # [design Appendix B]: "At N = 24, floor | Even harmonics near -160.7 dBFS" (near: within 1 dB, as the 16-bit row)
    want = TRUNC["floor_24_even_dbfs"]
    spec = delivered_spectrum("floor", dither_bits=25, keep=24)
    even = [level_dbfs(spec, h, keep=24) for h in (2, 4, 6)]
    for h, got in zip((2, 4, 6), even):
        assert abs(got - want) < 1.0, (h, got)
    assert max(level_dbfs(spec, h, keep=24) for h in (3, 5, 7)) < min(even) - 20
    assert abs(db(abs(spec[TONE]) / 2.0)) < 0.3                     # the tone's level unchanged
    # the other rounding rules at 24 bits leave no even harmonics there
    near = delivered_spectrum("nearest-even", dither_bits=25, keep=24)
    assert max(level_dbfs(near, h, keep=24) for h in (2, 4, 6)) < want - 20


def test_appendix_b_dithered_for_n_bits_shows_no_harmonics():
    assert TRUNC["n_dither"] == "no harmonics"
    for rule in RULES:
        spec = delivered_spectrum(rule, dither_bits=16)
        assert max(level_dbfs(spec, h) for h in range(2, 8)) < -135, rule
        assert abs(db(abs(spec[TONE]) / 2.0)) < 0.1, rule


def low_bits_pair(bits=20, low=4):
    """Undithered: a sine of +-7.5 LSB on +7.8 LSB, and the same with no offset [design 5.3], for `low` low bits."""
    n = np.arange(4800)
    s = (2 ** low / 2 - 0.5) * np.sin(2 * np.pi * 997 * n / RATE + 0.1)
    on = quantise(s + 7.8 * 2 ** (low - 4), "nearest-even")
    off = quantise(s, "nearest-even")
    return on, off


def test_low_bits_pair_silence_or_pulses_per_rule():
    on, off = low_bits_pair()
    assert on.min() >= 0 and on.max() <= 15 and off.min() >= -7 and off.max() <= 7    # every bit above four zero
    for rule in RULES:
        for sig, key in ((on, "offset"), (off, "plain")):
            out = keep_bits(sig, 20, 16, rule)
            got = "silence" if not np.any(out) else "pulses"
            assert got == TRUNC[rule][key], (rule, key)
            if got == "pulses":                         # single codes of the kept word, now and then
                assert set(np.unique(out)) <= {-16, 0, 16} and 0 < np.mean(out != 0) < 0.6


def test_sub_lsb_tone_survives_as_a_square_only_by_floor():
    n = np.arange(PERIOD)
    x = 10 ** (-110 / 20) * 2 ** 23 * np.cos(2 * np.pi * TONE * n / PERIOD + 0.2)
    sub = quantise(x, "nearest-even")                   # 24-bit, no dither
    for rule in RULES:
        out = keep_bits(sub, 24, 16, rule) // 256       # in 16-bit codes
        if TRUNC[rule]["sublsb"] == "gone":
            assert not np.any(out), rule
            continue
        assert set(np.unique(out)) == {-1, 0}, rule
        spec = np.fft.rfft(out.astype(float)) * 2 / PERIOD
        fund = db(abs(spec[TONE]) / 2 ** 15)
        assert abs(fund + 94.2) < 0.1, fund             # [design 6.2]: a square wave near -94.2 dBFS
        # its third 9.54 dB lower (20 lg 3; [design 6.2] rounds it to 9.6)
        assert abs(db(abs(spec[3 * TONE]) / abs(spec[TONE])) + 9.54) < 0.3


# ------------------------------------------------------------------------------------------------ faults on codes

def test_each_fault_on_codes():
    rng = np.random.default_rng(3)
    c = rng.integers(-30000, 30000, (5000, 2))
    # volume and balance: floating point, rounded to nearest (ties to even), clipped
    v = apply(np.array([[1000, -1000], [32767, -32768]]), 16, fault("volume", db=-6.0))
    assert v[0].tolist() == [501, -501] and v[1].tolist() == [16422, -16423]
    assert apply(np.array([[32767, -32768]]), 16, fault("volume", db=6.0)).tolist() == [[32767, -32768]]
    bal = apply(c, 16, fault("balance", left_db=-3.0))
    assert np.array_equal(bal[:, 1], c[:, 1]) and np.array_equal(bal[:, 0], np.rint(c[:, 0] * 10 ** (-3 / 20)))
    # swap and polarity (the most negative code inverts to the top code)
    assert np.array_equal(apply(c, 16, fault("swap")), c[:, ::-1])
    pol = apply(np.array([[5, -32768], [-7, 3]]), 16, fault("polarity", channels="R"))
    assert pol.tolist() == [[5, 32767], [-7, -3]]
    # dropout: zeros from its frame for its count, wherever the block starts
    d = fault("dropout", at=1200, count=300)
    out = apply(c, 16, d)
    assert not np.any(out[1200:1500]) and np.array_equal(out[:1200], c[:1200]) and np.array_equal(out[1500:], c[1500:])
    assert np.array_equal(apply(c[1300:], 16, d, start=1300), out[1300:])
    # repeat: the block twice, everything after it later by its count
    r = apply(c, 16, fault("repeat", at=2000, count=480))
    assert len(r) == len(c) + 480
    assert np.array_equal(r, np.concatenate([c[:2480], c[2000:2480], c[2480:]]))
    # added dither at 16 bits on 24-bit codes: multiples of 256, within 1.5 LSB, the same for any block
    c24 = rng.integers(-2 ** 22, 2 ** 22, (10000, 2))
    ad = fault("add-dither", word=16, seed=4)
    dd = apply(c24, 24, ad)
    assert np.all(dd % 256 == 0) and np.max(np.abs(dd - c24)) <= 1.5 * 256
    # non-subtractive TPDF of +-1 LSB plus the rounding: an error of exactly 0.5 LSB RMS in expectation
    assert abs(np.mean(dd - c24)) < 10 and abs(np.std((dd - c24) / 256.0) - 0.5) < 0.01
    # its shape ([design 5.2; AES17 5.1.3]: triangular, +-1 LSB peak): on codes already on the word the error is 0 three
    # times in four and +-1 LSB one time in eight each; rectangular dither would never move them, Gaussian would reach
    # +-2
    on_word = (c24 // 256) * 256
    e = (apply(on_word, 24, ad) - on_word) // 256
    assert set(np.unique(e)) <= {-1, 0, 1}
    for v, p in ((0, 0.75), (1, 0.125), (-1, 0.125)):
        assert abs(np.mean(e == v) - p) < 0.01, (v, np.mean(e == v))
    assert np.array_equal(apply(c24[777:], 24, ad, start=777), dd[777:])
    assert not np.array_equal(apply(c24, 24, fault("add-dither", word=16, seed=5)), dd)


def test_lost_dop_marker_drops_lock_for_32_frames():
    # [DoP 1.1 §4]: back into DSD mode only after 32 consecutive marked frames
    rng = np.random.default_rng(2)
    words = dop.pack(rng.integers(0, 2, (16 * 400, 2)).astype(np.uint8))
    lost = apply(words, 24, fault("lose-dop-marker", at=100))
    assert np.array_equal(lost[:, 0] & 0xFFFF, words[:, 0] & 0xFFFF)        # the DSD bits are untouched
    assert (int(lost[100, 0]) & 0xFFFFFF) >> 16 == 0x00
    lock = dop.lock_states(lost)
    assert lock[99] and not lock[100:132].any() and lock[132:].all()
    assert np.sum(~lock[32:]) == 32
    # a 32-bit stream carries the words shifted up 8 bits; the fault finds the marker there too
    lost32 = apply(words.astype(np.int64) << 8, 32, fault("lose-dop-marker", at=100))
    assert np.array_equal(lost32 >> 8, lost)


def tone_codes(rate, freq, dbfs, seconds, bits=24, phase=0.4):
    n = np.arange(int(seconds * rate))
    x = 10 ** (dbfs / 20) * 2 ** (bits - 1) * np.cos(2 * np.pi * np.mod(freq * n / rate, 1.0) + phase)
    c = quantise(x, "nearest-even")
    return np.stack([c, c], axis=1), (freq, 10 ** (dbfs / 20), phase)


def test_resample_44k1_to_48k_keeps_the_tone_and_moves_the_rate_check_image():
    rs = fault("resample")                                  # 44.1 kHz material played at 48 kHz
    assert rs.p("from_rate") == 44100 and rs.p("to_rate") == 48000
    codes, (f, amp, ph) = tone_codes(44100, 997.0, -20.0, 0.25)
    out = apply(codes, 24, rs)
    assert abs(len(out) - len(codes) * 48000 / 44100) <= 1
    mid = out[3000:9000, 0] / 2 ** 23
    (a,), (p,) = fit(mid, 48000, [f], t0=3000 / 48000)
    assert abs(db(a / amp)) < 0.001 and abs(math.remainder(p - ph, 2 * math.pi)) < 1e-4
    # the rate-check tone (50 Hz under half the rate) passes; its image 100 Hz above, at 22.1 kHz, does not
    rc, _ = tone_codes(44100, 22000.0, -6.0, 0.25)
    out = apply(rc, 24, rs)[3000:9000, 0] / 2 ** 23
    (a, img), _ = fit(out, 48000, [22000.0, 22100.0], t0=3000 / 48000)
    assert abs(db(a / 10 ** (-6 / 20))) < 0.01 and db(img / a) < -100
    assert float(resample_response(rs, 22000.0)) == 1.0 and float(resample_response(rs, 22100.0)) == 0.0


def test_resampler_edges_can_be_set_so_the_rate_check_tone_is_removed():
    # [design 6.2]: a resampler whose pass band ends near 20 kHz takes the rate-check tone away ("cannot tell")
    rs = fault("resample", pass_edge=0.88, stop_edge=0.95)
    assert rs.truth()["params"] == {"from_rate": 44100, "to_rate": 48000, "pass_edge": 0.88, "stop_edge": 0.95}
    assert fault("resample").truth()["params"]["pass_edge"] == 0.998     # the default, recorded
    assert float(resample_response(rs, 19000.0)) == 1.0 and float(resample_response(rs, 22000.0)) == 0.0
    n = np.arange(int(0.25 * 44100))
    x = 0.25 * 2 ** 23 * (np.cos(2 * np.pi * np.mod(997.0 * n / 44100, 1.0) + 0.5)
                          + np.cos(2 * np.pi * np.mod(22000.0 * n / 44100, 1.0) + 0.2))
    c = quantise(x, "nearest-even")
    out = apply(np.stack([c, c], axis=1), 24, rs)[3000:9000, 0] / 2 ** 23
    (ref, rc), _ = fit(out, 48000, [997.0, 22000.0], t0=3000 / 48000)
    assert abs(db(ref / 0.25)) < 0.01 and db(rc / ref) < -100
    for bad in ({"pass_edge": 0.95, "stop_edge": 0.95}, {"pass_edge": 0.0}, {"stop_edge": 1.5},
                {"pass_edge": float("nan")}):
        try:
            fault("resample", **bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)


def test_resampled_path_moves_the_rate_check_image_through_the_dac():
    # [design 6.2, "Rate"]: the rate-check tone's image sits 100 Hz above it at the signal's rate, at 26.0 kHz once
    # resampled to 48 kHz
    n = np.arange(int(0.3 * 44100))
    x = 0.25 * 2 ** 23 * (np.cos(2 * np.pi * np.mod(997.0 * n / 44100, 1.0) + 0.5)
                          + np.cos(2 * np.pi * np.mod(22000.0 * n / 44100, 1.0) + 0.2))
    c = quantise(x, "nearest-even")
    codes = np.stack([c, c], axis=1)
    lines = [(f, 0.25, ph, ch) for f, ph in ((997.0, 0.5), (22000.0, 0.2)) for ch in "LR"]
    for faults, image, empty in (([], 22100.0, 26000.0), ([fault("resample")], 26000.0, 22100.0)):
        feed = FaultyFeed(array_frames(codes), faults, bits=24, rate=44100)
        dac = SimulatedDac(filter="slow")
        dac.play(rate=feed.rate, bits=24, frames=feed, lines=feed.lines(lines), start_s=0.0)
        left, _ = dac.render(96000, 0.1, 9600)
        (ref, rc, img, none), _ = fit(left, 96000, [997.0, 22000.0, image, empty], t0=0.1)
        h = abs(complex(filter_response("slow", image, feed.rate))) / abs(complex(filter_response("slow", 22000.0,
                                                                                                    feed.rate)))
        assert abs(db(img / rc) - db(h)) < 0.05, (feed.rate, db(img / rc), db(h))
        assert db(none / rc) < db(h) - 60, (feed.rate, image)


def test_faulty_feed_matches_apply_and_records_its_truth():
    rng = np.random.default_rng(8)
    c = rng.integers(-2 ** 15, 2 ** 15, (20000, 2))
    faults = [fault("volume", db=-1.5), fault("swap"), fault("polarity", channels="L"),
              fault("dropout", at=7000, count=50), fault("repeat", at=9000, count=100)]
    feed = FaultyFeed(array_frames(c), faults, bits=16, rate=48000, length=len(c))
    whole = c
    for f in faults:
        whole = apply(whole, 16, f)
    assert feed.length == len(c) + 100 and feed.rate == 48000 and feed.channels == 2
    for start, n in ((0, 20100), (8950, 300), (9095, 20), (12345, 999)):
        assert np.array_equal(feed.frames(start, n), whole[start:start + n]), (start, n)
    assert np.array_equal(feed(5, 7), whole[5:12])
    # a resampling feed plays at the new rate; frames anywhere agree with the array's version
    codes, _ = tone_codes(44100, 997.0, -10.0, 0.5)
    rf = FaultyFeed(array_frames(codes), [fault("resample")], bits=24, rate=44100, length=len(codes))
    assert rf.rate == 48000 and rf.source_rate == 44100 and rf.length == len(codes) * 48000 // 44100
    arr = apply(codes, 24, fault("resample"))
    got = rf.frames(5000, 4000)
    assert np.max(np.abs(got - arr[5000:9000])) <= 1
    # the lines as the path carries them
    lines = feed.lines([(997.0, 0.5, 0.25, "L"), (1994.0, 0.1, -0.5, "R")])
    g = 10 ** (-1.5 / 20)
    assert lines[0][3] == "R" and abs(lines[0][1] - 0.5 * g) < 1e-15 and lines[0][2] == 0.25
    assert lines[1][3] == "L" and abs(math.remainder(lines[1][2] - (-0.5 + math.pi), 2 * math.pi)) < 1e-12
    assert rf.lines([(23000.0, 0.1, 0.0, "L")]) == [] and rf.lines([(997.0, 0.1, 0.0, "L")])[0][1] == 0.1
    # truth: each fault's kind, params and words, also in a DAC's truth when recorded
    dac = SimulatedDac()
    feed.record(dac)
    assert [t["kind"] for t in dac.truth["faults"]] == [f.kind for f in faults]
    assert dac.truth["faults"][3]["params"] == {"at": 7000, "count": 50}


SAMPLE_PARAMS = {"resample": {}, "volume": {"db": -3.0}, "balance": {"right_db": -0.5},
                 "keep-bits": {"keep": 16, "rule": "floor"}, "add-dither": {"word": 16}, "dropout": {"at": 5, "count": 2},
                 "repeat": {"at": 5, "count": 2}, "lose-dop-marker": {"at": 9}, "swap": {}, "polarity": {}}


def test_every_fault_exists_with_its_truth_and_refuses_bad_params():
    assert set(SAMPLE_PARAMS) == set(FAULTS)
    for kind in FAULTS:
        f = fault(kind, **SAMPLE_PARAMS[kind])
        assert f == Fault(kind, tuple(SAMPLE_PARAMS[kind].items()))
        tr = f.truth()
        assert tr["kind"] == kind and isinstance(tr["words"], str) and tr["words"]
        assert "e-" not in tr["words"] and not any(ch.isdigit() and tr["words"][i - 1:i] == "-"
                                                    for i, ch in enumerate(tr["words"]))
    assert "−3 dB" in fault("volume", db=-3.0).truth()["words"]
    for bad in (("nope", {}), ("volume", {}), ("keep-bits", {"keep": 16}), ("keep-bits", {"keep": 16, "rule": "x"}),
                ("dropout", {"at": 1, "count": 0}), ("swap", {"at": 1}), ("lose-dop-marker", {"at": 1, "marker": 0x05}),
                ("resample", {"from_rate": 48000, "to_rate": 48000}), ("polarity", {"channels": "C"})):
        try:
            fault(bad[0], **bad[1])
        except ValueError:
            pass
        else:
            raise AssertionError(bad)


# ------------------------------------------------------------------------------------ the DAC's further behaviours

def test_dropout_and_repeat_at_their_frames_through_the_dac():
    codes, (f, amp, ph) = tone_codes(48000, 997.0, -10.0, 1.0)
    lines = [(f, amp, ph, "L"), (f, amp, ph, "R")]
    feed = FaultyFeed(array_frames(codes), [fault("dropout", at=24000, count=4800),
                                            fault("repeat", at=36000, count=480)], bits=24, rate=48000)
    dac = SimulatedDac(filter="slow")
    dac.play(rate=48000, bits=24, frames=feed, lines=feed.lines(lines), start_s=0.0)
    left, _ = dac.render(96000, 0.0, 96000)
    peak = 2 * math.sqrt(2) * amp
    gap = left[48000 + 200:57600 - 200]                     # frames 24000..28800, away from the edges
    assert np.max(np.abs(gap)) < 1e-4 * peak
    (a1,), (p1,) = fit(left[20000:46000], 96000, [f], t0=20000 / 96000)
    (a2,), (p2,) = fit(left[76000:95000], 96000, [f], t0=76000 / 96000)
    assert abs(db(a1 / peak)) < 0.001 and abs(db(a2 / peak)) < 0.001
    # after the repeat the tone runs 480 frames late
    shift = math.remainder(p1 - p2 - 2 * math.pi * f * 480 / 48000, 2 * math.pi)
    assert abs(shift) < 1e-4


def test_mute_after_1024_zero_frames_and_never_with_dither():
    # a mute on digital zero [Dunn AN-5 p.106]; 1024 frames is the design's example of a common chip [design 4.3]
    zero_from, wake_at = 4800, 14400
    codes, (f, amp, ph) = tone_codes(48000, 997.0, -20.0, 0.5, bits=16)
    codes[zero_from:wake_at] = 0
    dac = SimulatedDac(mute_after=1024, noise_v=1e-6)
    dac.play(rate=48000, bits=16, frames=array_frames(codes), lines=[], start_s=0.0)
    left, right = dac.render(96000, 0.0, 48000)
    muted_from = 2 * (zero_from + 1024)                     # analyzer samples: 96 kHz against 48 kHz
    assert np.all(left[muted_from + 2:2 * wake_at - 2] == 0) and np.all(right[muted_from + 2:2 * wake_at - 2] == 0)
    assert np.all(left[2 * zero_from:muted_from - 2] != 0)  # the zeros before the count is reached: noise still
    assert np.all(left[2 * wake_at + 2:] != 0)              # awake on the first non-zero code
    assert np.all(left[:2 * zero_from] != 0)
    assert dac.truth["mute_after"] == 1024 and "1024" in dac.truth["mute_rule"]
    # dithered silence (AES17's digital zero) never mutes, nor do zeros on one channel only
    d = quantise(pass_dither(3, 0, 48000, 2), "nearest-even")
    assert np.mean(np.all(d == 0, axis=1)) > 0.5            # many all-zero frames, but never 1025 together
    for c in (d, np.stack([np.zeros(48000, dtype=np.int64), d[:, 1]], axis=1)):
        dac = SimulatedDac(mute_after=1024, noise_v=1e-6)
        dac.play(rate=48000, bits=16, frames=array_frames(c), lines=[], start_s=0.0)
        left, right = dac.render(96000, 0.0, 96000)
        assert np.all(left != 0) and np.all(right != 0)


def peaks_between():
    """The quarter-rate tone at 45 degrees with every sample at full scale: +3.01 dB between samples."""
    m = (1 << 23) - 1
    codes = np.tile(np.array([[m, m], [m, m], [-m, -m], [-m, -m]]), (12000, 1))
    a = math.sqrt(2) * m / 2 ** 23
    return codes, [(12000.0, a, -math.pi / 4, "L"), (12000.0, a, -math.pi / 4, "R")]


def test_saturating_interpolator_holds_peaks_between_to_its_headroom():
    codes, lines = peaks_between()
    fs_peak = 2.0 * math.sqrt(2)
    plain = SimulatedDac()
    plain.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
    left, _ = plain.render(192000, 0.2, 19200)
    assert abs(db(np.max(np.abs(left)) / fs_peak) - B["peaks_between_db"][4]) < 0.01
    for head in (0.0, 1.0):
        dac = SimulatedDac(headroom_db=head)
        dac.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
        left, right = dac.render(192000, 0.2, 19200)
        lim = fs_peak * 10 ** (head / 20)
        # held at the headroom, not 3.01 dB over full scale: the hold's products are band-limited to the capture,
        # so the held waveform rings a little round the limit (Gibbs), never far from it
        assert abs(db(np.max(np.abs(left)) / lim)) < 0.3, (head, db(np.max(np.abs(left)) / lim))
        assert np.mean(np.abs(np.abs(left) - lim) < 0.05 * lim) > 0.2          # near it for much of each cycle
        assert dac.truth["headroom_db"] == head and dac.truth["headroom_mode"] == "clip"
    # wrapping: beyond the headroom the sign inverts
    wrap = SimulatedDac(headroom_db=1.0, headroom_mode="wrap")
    wrap.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
    w, _ = wrap.render(192000, 0.2, 19200)
    plain_l, _ = plain.render(192000, 0.2, 19200)
    lim = fs_peak * 10 ** (1 / 20)
    over = plain_l > lim
    assert over.any() and np.all(w[over] < -0.5 * lim)
    # away from the jumps the waveform is the plain one, but for the band-limited jumps' ringing
    calm = np.abs(plain_l) < 0.7 * lim
    assert np.max(np.abs(w[calm] - plain_l[calm])) < 0.1 * lim


def ideal_clip(peak):
    """A cosine of `peak` held at +-1, by its Fourier series on a fine grid: (fundamental, third harmonic) peaks."""
    th = 2 * np.pi * np.arange(1 << 16) / (1 << 16)
    f = np.fft.rfft(np.clip(peak * np.cos(th), -1.0, 1.0)) * 2 / len(th)
    return abs(f[1]), abs(f[3])


def test_saturation_reads_the_same_compression_and_products_at_any_capture_rate():
    # [design 10.2 X12]: the tone's level against the unclipped tone, and the product at three times it (36 kHz, inside
    # both captures' reach). Held at the analyzer's instants the products of the hold would fold back, and a 96 kHz
    # capture would read 0.37 dB less compression and the product 2.4 dB high.
    codes, lines = peaks_between()
    a = lines[0][1]                                         # the tone's peak over full scale: +3.01 dB
    f1, f3 = ideal_clip(a)
    assert abs(db(f1 / a) + 1.742) < 0.005 and abs(db(f3 / f1) + 17.74) < 0.01
    fs_peak = 2.0 * math.sqrt(2)
    for fs in (96000, 192000):
        dac = SimulatedDac(headroom_db=0.0)
        dac.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
        left, right = dac.render(fs, 0.2, fs // 10)
        for x in (left, right):
            (g1, g3), _ = fit(x, fs, [12000.0, 36000.0], t0=0.2)
            assert abs(db(g1 / (a * fs_peak)) - db(f1 / a)) < 0.02, (fs, db(g1 / (a * fs_peak)))
            assert abs(db(g3 / g1) - db(f3 / f1)) < 0.1, (fs, db(g3 / g1))
    # nothing near the headroom: the output is the plain one, sample for sample (the span's context shifts the
    # interpolator's blocks, which moves it by about 1e-11 V: -190 dB re full scale)
    quiet, ql = tone_codes(48000, 997.0, -7.0, 0.3)
    for head in (None, 0.0):
        dac = SimulatedDac(headroom_db=head)
        dac.play(rate=48000, bits=24, frames=array_frames(quiet), lines=[(997.0, ql[1], ql[2], c) for c in "LR"],
                 start_s=0.0)
        got = dac.render(96000, 0.1, 4800)[0]
        if head is None:
            plain = got
    assert np.max(np.abs(got - plain)) < 1e-9


def test_volume_control_on_the_output():
    codes, (f, amp, ph) = tone_codes(48000, 997.0, -1.0, 0.5)
    lines = [(f, amp, ph, "L"), (f, amp, ph, "R")]
    dac = SimulatedDac(volume_db=-6.0)
    dac.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
    left, _ = dac.render(96000, 0.1, 19200)
    (a,), _ = fit(left, 96000, [f], t0=0.1)
    assert abs(db(a / math.sqrt(2)) - db(2.0 * 10 ** (-7 / 20))) < 0.001
    dac.volume_db = -20.0                                   # a sink may change it while playing
    left, _ = dac.render(96000, 0.3, 19200)
    (a,), _ = fit(left, 96000, [f], t0=0.3)
    assert abs(db(a / math.sqrt(2)) - db(2.0 * 10 ** (-21 / 20))) < 0.001
    assert dac.truth["volume_db"] == -20.0
    # a span read again after a change takes the new level (the volts cache is cleared)
    v1 = dac.volts("L", 96000, 0.2, 4800)
    dac.volume_db = -40.0
    v2 = dac.volts("L", 96000, 0.2, 4800)
    assert abs(np.max(np.abs(v2)) / np.max(np.abs(v1)) - 0.1) < 1e-9
    try:
        dac.volume_db = float("inf")
    except ValueError:
        pass
    else:
        raise AssertionError("an infinite volume was accepted")
    assert dac.volume_db == -40.0


def test_idle_tone_frequency_follows_the_dc_offset():
    # an idle tone that moves with the DC offset [Dunn AN-5 pp.107-108; design 13.1, T29]
    tone = {"base_hz": 1000.0, "dbfs": -60.0, "hz_per_lsb": 100.0}
    fs, n = 48000, 24000
    for dc in (0.0, 5.0, -3.0):
        d = quantise(dc + pass_dither(9, 0, 48000, 2), "nearest-even")
        dac = SimulatedDac(idle_tone=tone)
        dac.play(rate=48000, bits=16, frames=array_frames(d), lines=[], start_s=0.0)
        left, right = dac.render(fs, 0.25, n)
        for x in (left, right):
            spec = np.abs(np.fft.rfft((x - x.mean()) * np.hanning(n)))
            k = int(np.argmax(spec[40:]) + 40)
            hz = k * fs / n
            assert abs(hz - dac.idle_tone_hz(dc)) < 4, (dc, hz)
            (a,), _ = fit(x, fs, [dac.idle_tone_hz(dc)], t0=0.25)
            assert abs(db(a / (2 * math.sqrt(2))) + 60) < 0.5
    assert dac.idle_tone_hz(5.0) == 1500.0 and dac.truth["idle_tone"] == tone
    # without one, nothing at those frequencies: the DAC is not accused
    quiet = SimulatedDac()
    quiet.play(rate=48000, bits=16, frames=array_frames(d), lines=[], start_s=0.0)
    left, _ = quiet.render(fs, 0.25, n)
    (a,), _ = fit(left, fs, [700.0], t0=0.25)
    assert db(a / (2 * math.sqrt(2))) < -100


def offset_under_tone(dc, dbfs, seconds=2.0, rate=48000, phase=0.3):
    """24-bit codes of a 997 Hz tone at `dbfs` on a DC offset dc(t) in LSBs (an array over the frames), and its lines."""
    n = np.arange(int(seconds * rate))
    amp = min(10 ** (dbfs / 20), 1 - 1024 / 2 ** 23)        # room for the offset at full scale
    x = amp * 2 ** 23 * np.cos(2 * np.pi * np.mod(997.0 * n / rate, 1.0) + phase) + dc(n / rate)
    c = quantise(x, "nearest-even")
    return np.stack([c, c], axis=1), [(997.0, amp, phase, ch) for ch in "LR"]


def test_idle_tone_follows_the_dc_offset_under_a_tone():
    # [design 10.2 X8] plays the offset alone and under a -60 dBFS tone: the tone must not move the idle tone (a plain
    # block mean of 2048 frames lets 997 Hz through at -42 dB, so it hopped by hundreds of hertz)
    idle = {"base_hz": 5000.0, "dbfs": -80.0, "hz_per_lsb": 10.0}
    fs, n, dc = 48000, 24000, 200.0
    for dbfs in (-60.0, 0.0):
        codes, lines = offset_under_tone(lambda t: dc + 0 * t, dbfs)
        dac = SimulatedDac(idle_tone=idle)
        dac.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
        left, _ = dac.render(fs, 0.5, n)
        spec = np.abs(np.fft.rfft(left * np.hanning(n)))
        f = np.fft.rfftfreq(n, 1 / fs)
        band = (f > 5500) & (f < 8500)
        hz = f[band][int(np.argmax(spec[band]))]
        assert abs(hz - dac.idle_tone_hz(dc)) < 4, (dbfs, hz)
        (a, _t), _ = fit(left, fs, [dac.idle_tone_hz(dc), 997.0], t0=0.5)
        assert abs(db(a / (2 * math.sqrt(2))) + 80) < 0.1, (dbfs, db(a / (2 * math.sqrt(2))))


def test_idle_tone_offset_follows_the_slow_offset_sweep():
    # [design 5.3]'s slow offset sweep (1 Hz or slower) under a -20 dBFS tone: the offset the idle tone follows is the
    # sweep's at each block, to a tenth of an LSB
    codes, lines = offset_under_tone(lambda t: 100.0 * np.sin(2 * np.pi * 1.0 * t), -20.0)
    dac = SimulatedDac(idle_tone={"base_hz": 1000.0, "dbfs": -100.0, "hz_per_lsb": 1.0})
    dac.play(rate=48000, bits=24, frames=array_frames(codes), lines=lines, start_s=0.0)
    j0, j1 = 12, 35                                         # blocks from 0.5 s to 1.5 s
    got = dac._idle_dc(dac._segments[-1], j0, j1)
    centres = (np.arange(j0, j1) * 2048 + 1024) / 48000
    want = 100.0 * np.sin(2 * np.pi * centres)
    assert np.max(np.abs(got - want[:, None])) < 0.1, np.max(np.abs(got - want[:, None]))


def test_idle_tone_is_a_real_tone_inside_the_analyzers_band():
    dac = SimulatedDac(idle_tone={"base_hz": 1000.0, "dbfs": -60.0, "hz_per_lsb": 100.0})
    assert dac.idle_tone_hz(-30.0) == 2000.0 and dac.idle_tone_hz(5.0) == 1500.0
    # a negative offset: the tone at the size of its frequency
    d = np.full((48000, 2), -30, dtype=np.int64)
    dac.play(rate=48000, bits=16, frames=array_frames(d), lines=[], start_s=0.0)
    left, _ = dac.render(48000, 0.3, 24000)
    (a,), _ = fit(left, 48000, [2000.0], t0=0.3)
    assert abs(db(a / (2 * math.sqrt(2))) + 60) < 0.1
    # above half the analyzer's rate it is filtered off, not aliased; inside it, it is at its level
    high = {"base_hz": 30000.0, "dbfs": -60.0, "hz_per_lsb": 0.0}
    for fs, seen in ((48000, False), (96000, True)):
        dac = SimulatedDac(idle_tone=high)
        dac.play(rate=48000, bits=16, frames=array_frames(np.zeros((96000, 2), dtype=np.int64)), lines=[],
                 start_s=0.0)
        left, _ = dac.render(fs, 0.3, fs // 4)
        if seen:
            (a,), _ = fit(left, fs, [30000.0], t0=0.3)
            assert abs(db(a / (2 * math.sqrt(2))) + 60) < 0.1
        else:
            assert not np.any(left)                         # no 18 kHz alias, nothing at all


# ---------------------------------------------------------------------------------------------------------- DoP

DSD64 = 2822400
CARRIER = DSD64 // 16


def dsd_tone(amp, seconds=0.3, freq=997.0, phase=0.0):
    """A first-order delta-sigma stream of a tone (amplitude of full modulation), both channels, as DoP words: the
    modulator is exact and vectorised (each bit is the carry of a running sum), so it is quick and not the library's
    (a first-order loop: textbook)."""
    n = int(seconds * DSD64) // 16 * 16
    t = np.arange(n) / DSD64
    x = amp * np.cos(2 * np.pi * freq * t + phase)
    s = np.floor(np.cumsum((1 + x) / 2))
    bits = np.diff(np.concatenate([[0.0], s])).astype(np.uint8)
    words = dop.pack(np.stack([bits, bits], axis=1))
    return words, [(freq, amp, phase, "L"), (freq, amp, phase, "R")]


def test_dop_to_a_dsd_dac_decodes_the_tone_at_its_level_and_offset():
    words, lines = dsd_tone(0.25)                           # -6 dB SA-CD
    for level in (0.0, -6.0):
        dac = SimulatedDac(dsd={"accepts": True, "level_db": level, "filter_hz": 50000.0})
        dac.play(rate=CARRIER, bits=24, frames=array_frames(words), lines=lines, start_s=0.0, carrier="dop")
        left, right = dac.render(192000, 0.05, 19200)
        # 0 dB SA-CD reaches PCM full scale less the offset [design 9.2]
        want = 2.0 * (0.25 / 0.5) * 10 ** (level / 20)
        for x in (left, right):
            (a,), _ = fit(x, 192000, [997.0], t0=0.05)
            assert abs(db(a / math.sqrt(2)) - db(want)) < 0.05, (level, a)
        tr = dac.truth
        assert tr["dsd"]["level_db"] == level and tr["behaviours"]["dop"]["decoded"]
        assert abs(tr["behaviours"]["dop"]["lines_as_decoded"][0][1] - want / 2.0) < 1e-6
        # locked from the 32nd marked word; never lost within what was rendered
        assert tr["dop_lock"] == {"lost_at": [], "locked_at": [31]}


def test_dop_to_a_dac_without_dop_plays_a_hiss_near_minus_50_dbfs():
    words, lines = dsd_tone(0.5)                            # 0 dB SA-CD
    for dsd in (None, {"accepts": False}):
        dac = SimulatedDac(dsd=dsd)
        dac.play(rate=CARRIER, bits=24, frames=array_frames(words), lines=lines, start_s=0.0, carrier="dop")
        left, _ = dac.render(192000, 0.05, 19200)
        overall = db(np.sqrt(np.mean(left ** 2)) / 2.0)     # against a full-scale sine's 2 V RMS
        assert abs(overall + 50) < 3, overall
        (a,), _ = fit(left, 192000, [997.0], t0=0.05)
        assert abs(db(a / (2 * math.sqrt(2))) + 54.2) < 1.0  # the test tone about 54 dB under full scale
        assert not dac.truth["behaviours"]["dop"]["decoded"]


def test_a_lost_marker_drops_the_dacs_lock_for_32_frames():
    words, lines = dsd_tone(0.25, seconds=0.12)
    at = 10000
    feed = FaultyFeed(array_frames(words), [fault("lose-dop-marker", at=at)], bits=24, rate=CARRIER)
    dac = SimulatedDac(dsd={"accepts": True, "level_db": 0.0, "filter_hz": 50000.0})
    dac.play(rate=CARRIER, bits=24, frames=feed, lines=lines, start_s=0.0, carrier="dop")
    t0 = (at - 2000) / CARRIER
    left, _ = dac.render(192000, t0, 4800)
    assert dac.truth["dop_lock"]["lost_at"] == [at]
    assert dac.truth["dop_lock"]["locked_at"] == [31, at + 32]
    # while out of lock the words play as PCM: a burst stands out of the decoded tone there
    (a,), (p,) = fit(left, 192000, [997.0], t0=t0)
    t = t0 + np.arange(len(left)) / 192000
    rest = left - a * np.cos(2 * np.pi * 997.0 * t + p)
    k_at = int(round((at / CARRIER - t0) * 192000))
    burst = np.sqrt(np.mean(rest[k_at:k_at + 32] ** 2))
    calm = np.sqrt(np.mean(rest[:k_at - 400] ** 2))
    assert burst > 3 * calm


def test_dop_lock_log_reports_only_frames_the_renders_reached():
    words, lines = dsd_tone(0.25, seconds=0.05)
    end_s = len(words) / CARRIER
    for length, past_end in ((None, [len(words)]), (len(words), [])):
        dac = SimulatedDac(dsd={"accepts": True, "level_db": 0.0, "filter_hz": 50000.0})
        dac.play(rate=CARRIER, bits=24, frames=array_frames(words), lines=lines, start_s=0.0, carrier="dop",
                 length=length)
        # up to a few frames short of the stream's end: the filter's look-ahead reaches past it, the render does not
        n = int((end_s - 8 / CARRIER) * 192000)
        dac.render(192000, 0.0, n)
        assert dac.truth["dop_lock"] == {"lost_at": [], "locked_at": [31]}, length
        # on past the end: a play left running receives zero words there and drops out; one that stopped does not
        dac.render(192000, n / 192000, 4800)
        assert dac.truth["dop_lock"] == {"lost_at": past_end, "locked_at": [31]}, length


def test_dac_truth_names_every_behaviour_and_refuses_bad_settings():
    tr = SimulatedDac(mute_after=1024, headroom_db=0.5, idle_tone={"base_hz": 200.0, "dbfs": -140.0},
                      volume_db=-3.0, dsd={"accepts": True, "level_db": -6.0, "filter_hz": 50000.0}).truth
    assert tr["mute_after"] == 1024 and tr["headroom_db"] == 0.5 and tr["volume_db"] == -3.0
    assert tr["idle_tone"] == {"base_hz": 200.0, "dbfs": -140.0, "hz_per_lsb": 0.0}
    assert tr["dsd"] == {"accepts": True, "level_db": -6.0, "filter_hz": 50000.0}
    assert tr["extra_stages"] == ["_saturate", "_volume", "_idle"] and tr["final_stages"] == ["_mute"]
    for bad in (dict(mute_after=0), dict(headroom_db=-1.0), dict(headroom_mode="fold"), dict(idle_tone={"dbfs": 1}),
                dict(dsd={"level_db": 0.0}), dict(volume_db=float("nan"))):
        try:
            SimulatedDac(**bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
    try:
        SimulatedDac().play(rate=CARRIER, bits=16, frames=array_frames(np.zeros((16, 2))), lines=[], start_s=0.0,
                            carrier="dop")
    except ValueError:
        pass
    else:
        raise AssertionError("a 16-bit DoP stream was accepted")


def test_faults_import_nothing_of_the_analysis_or_the_app():
    src = (Path(__file__).resolve().parent.parent / "dac" / "sim" / "faults.py").read_text()
    for node in ast.walk(ast.parse(src)):
        mods = [a.name for a in node.names] if isinstance(node, ast.Import) else (
            [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        for m in mods:
            assert not m.startswith(("dac.clock", "app", "scipy", "sounddevice")), m


def test_words_of_the_simulator_never_use_exponent_formats():
    # Figures a person reads go through dac.text: a ':g' or ':e' format prints exponent notation for large and small
    # figures, so none may appear in an f-string of the simulator.
    root = Path(__file__).resolve().parent.parent / "dac" / "sim"
    for name in ("dac.py", "faults.py"):
        for node in ast.walk(ast.parse((root / name).read_text())):
            if isinstance(node, ast.FormattedValue) and node.format_spec is not None:
                spec = "".join(v.value for v in node.format_spec.values if isinstance(v, ast.Constant))
                assert not spec.rstrip().endswith(("g", "e", "G", "E")), f"{name}:{node.lineno} formats with :{spec}"
    rule = SimulatedDac(idle_tone={"base_hz": 200.0, "dbfs": -140.0}).truth["idle_tone_rule"]
    assert "0.5 s" in rule and "8 Hz" in rule
