"""The "as sent" analysis (dac.assent; [design 5.1; design T21, T22]).

Where the expected numbers come from: the J-test's tone and sideband levels and the 16-bit dithered noise are
[design Appendix B]'s (read through dac.checkvalues.B), the J-test itself built here from its codes [Dunn & Dennis
1994, 2.6; Dunn AN-5 p. 32]; the rounding-error spread (an LSB squared over 12) and the gamma median of a power
average are textbook results, computed here."""
import json
import math

import numpy as np
import pytest

from dac import assent, levels, model
from dac import signals as S
from dac.checkvalues import B
from dac.model import spec


def _jtest(bits):
    """The J-test's 192-sample cycle from its hexadecimal codes [Dunn & Dennis 1994, 2.6; Dunn AN-5 p. 32], built here
    from the definition so this test does not lean on the module that makes it."""
    if bits == 24:
        hexes = ["C00000", "C00000", "400000", "400000"] * 24 + ["BFFFFF", "BFFFFF", "3FFFFF", "3FFFFF"] * 24
    else:
        hexes = ["C000", "C000", "4000", "4000"] * 24 + ["BFFF", "BFFF", "3FFF", "3FFF"] * 24
    raw = np.array([int(h, 16) for h in hexes], dtype=np.int64)
    codes1 = np.where(raw >= 1 << (bits - 1), raw - (1 << bits), raw)
    codes = np.stack([codes1, codes1], axis=1).astype(np.int32)
    s = spec("jtest", 48000, bits=bits, dither="off")
    fs = levels.full_scale(bits)
    amp = math.sqrt(2.0) * (1 << (bits - 2)) / fs            # the quarter-rate tone: samples at +-45 degrees, -3.01 dB
    lines = tuple(model.Line(freq=12000.0, cycles=48, amp=amp, phase=-3 * math.pi / 4, channel=c, role="tone")
                  for c in "LR")
    figs = model.LevelFigures(**levels.figures(None, codes, bits, amp))
    return model.PcmSignal(spec=s, period=192, ideal=codes.astype(float), codes=codes, lines=lines, figures=figs,
                           looped=True, digest=model.digest(s, codes))


def _own_at(a, hz, channel="L"):
    got = [l for l in a.own if l.channel == channel and abs(l.freq - hz) < 1e-6]
    assert len(got) == 1, f"no own line at {hz} Hz"
    return got[0]


def test_t22_jtest_as_sent_24_bits():
    sig = _jtest(24)
    assert sig.codes[0, 0] == -0x400000 and sig.codes[2, 0] == 0x400000
    assert sig.codes[96, 0] == -0x400001 and sig.codes[98, 0] == 0x3FFFFF
    a = assent.as_sent(sig)
    tone_db = a.dbfs[48, 0]
    assert tone_db == pytest.approx(B["jtest"]["tone_dbfs"], abs=0.01)
    lo, hi = B["jtest"]["lines24_dbc"]
    assert 20 * math.log10(_own_at(a, 11750.0).amp) - tone_db == pytest.approx(lo, abs=0.3)
    assert 20 * math.log10(_own_at(a, 12250.0).amp) - tone_db == pytest.approx(hi, abs=0.3)
    # the tone is the signal's own component, never an own line; the sidebands are marked so nobody reads them as the
    # DAC's
    assert all(l.role == "own" for l in a.own) and not any(l.cycles == 48 for l in a.own)
    assert a.passes == 1 and a.digest == sig.digest


def test_t22_jtest_as_sent_16_bit_adaptation():
    sig = _jtest(16)
    a = assent.as_sent(sig)
    tone_db = a.dbfs[48, 0]
    assert tone_db == pytest.approx(B["jtest"]["tone_dbfs"], abs=0.01)
    lo, hi = B["jtest"]["lines16_dbc"]
    assert 20 * math.log10(_own_at(a, 11750.0).amp) - tone_db == pytest.approx(lo, abs=0.2)
    assert 20 * math.log10(_own_at(a, 12250.0).amp) - tone_db == pytest.approx(hi, abs=0.2)
    assert 20 * math.log10(_own_at(a, 250.0).amp) == pytest.approx(B["jtest"]["line250_16_dbfs"], abs=0.2)
    assert a.dbfs[1, 0] == pytest.approx(B["jtest"]["line250_16_dbfs"], abs=0.2)
    # lines_at gives the same lines as complex amplitudes, for vector subtraction [design 10.2 X14]
    c = assent.lines_at(sig, [11750.0, 12000.0, 12250.0])
    assert abs(c[0]) == pytest.approx(_own_at(a, 11750.0).amp, rel=1e-9)
    assert np.angle(c[0]) == pytest.approx(_own_at(a, 11750.0).phase, abs=1e-9)
    assert 20 * math.log10(abs(c[1])) == pytest.approx(-3.0103, abs=0.001)
    # the square wave at -1 LSB has a DC line of its own too
    assert _own_at(a, 0.0).amp == pytest.approx(0.5 / 32768, rel=1e-9)


@pytest.mark.parametrize("rate", [44100, 48000, 96000])
def test_t21_noise_as_sent_of_dithered_16_bit_silence(rate):
    sig = S.make(spec("zero", rate, bits=16, zero="dither", seed=11))
    a = assent.as_sent(sig, band=(20.0, 20000.0), passes=8)
    assert a.passes == 8
    assert a.noise_dbfs == pytest.approx(B["dither_silence_16_dbfs"][rate], abs=0.1)
    assert a.thdn_db is None and a.thdn_why   # no tone to hold it against, and said so
    assert a.own == []                        # dither leaves no line of its own


def test_noise_per_bin_from_the_median_of_a_power_average_of_any_number_of_passes():
    # a bin of noise averaged over P passes is a gamma of shape P (a textbook result): its median is ln 2 of its mean
    # for one pass and nearer its mean for more (about 0.959 at eight); the estimate of the mean must hold at every P
    rng = np.random.default_rng(1)
    for p in (1, 2, 8, 64):
        pwr = rng.exponential(3.0, size=(20000, p)).mean(axis=1)
        got = assent._noise_per_bin(pwr, p)
        assert 10 * math.log10(got / 3.0) == pytest.approx(0.0, abs=0.1), p
    assert assent._median_over_mean(1) == pytest.approx(math.log(2.0), rel=1e-9)
    assert assent._median_over_mean(8) == pytest.approx(0.9587, abs=2e-4)


def test_an_undithered_full_level_tone_spreads_its_error_and_lists_no_noise_floor_as_lines():
    for bits in (16, 24):
        sig = S.make(spec("sine", 48000, bits=bits, level=-1.0, dither="off"))
        a = assent.as_sent(sig)
        assert a.own_dropped == {} and len(a.own) < 100
        # the error of rounding (an LSB squared over 12, uniform quantisation error, a textbook result) fills a
        # quarter of the period's bins: the tone's half-wave
        # symmetry leaves the even ones of its own cycle empty
        want = 10 * math.log10(2 * (1 / 12) / (1 << (bits - 1)) ** 2 / (sig.period / 4))
        assert a.own_spread_dbfs["L"] == pytest.approx(want, abs=0.5)
        assert a.to_json()["ownSpreadDbfs"]["L"] == pytest.approx(want, abs=0.5)
    # a short period (the J-test's 192 frames) keeps every line: its sidebands stay its own
    assert assent.as_sent(_jtest(24)).own_spread_dbfs == {}


def test_weighted_noise_of_white_dither_against_unweighted():
    sig = S.make(spec("zero", 48000, bits=16, seed=3))
    flat = assent.as_sent(sig, passes=8)
    for w, key in (("CCIR-RMS", "ccir"), ("468", "468"), ("A", "a")):
        got = assent.as_sent(sig, passes=8, weight=w).noise_dbfs - flat.noise_dbfs
        assert got == pytest.approx(B["white_weighted_db"][key], abs=0.1)


def test_an_undithered_low_level_sine_shows_its_quantisation_products_as_own_lines():
    sig = S.make(spec("sine", 48000, bits=16, level=-90.0, dither="off"))
    a = assent.as_sent(sig)
    tone = sig.lines[0]
    own_l = [l for l in a.own if l.channel == "L"]
    assert own_l and all(l.role == "own" for l in own_l)
    # the odd harmonics of a sine quantised to a couple of codes stand among them
    third = _own_at(a, 3 * tone.freq)
    assert 20 * math.log10(third.amp / tone.amp) > -40.0
    assert not any(l.cycles == tone.cycles for l in own_l)
    # dithered at the same level: nothing repeats with the period, so no own line
    d = S.make(spec("sine", 48000, bits=16, level=-90.0))
    assert assent.as_sent(d, passes=4).own == []


def test_thdn_of_the_known_distortion_signal_is_its_harmonic():
    sig = S.make(spec("known-distortion", 48000, bits=24, level=-6.0, params={"h": 2, "ratio_db": -60.0}))
    a = assent.as_sent(sig, passes=2)
    assert a.thdn_db == pytest.approx(-60.0, abs=0.05)
    # noise leaves every component out: 24-bit dither, far under the harmonic
    assert a.noise_dbfs < -130.0
    assert a.by_channel["R"]["thdnDb"] == pytest.approx(a.thdn_db, abs=0.05)


def test_a_dithered_sine_as_sent_and_its_passes():
    sig = S.make(spec("sine", 48000, bits=16, level=-1.0, seed=5))
    a1 = assent.as_sent(sig, passes=1)
    a4 = assent.as_sent(sig, passes=4)
    k = sig.lines[0].cycles
    assert a4.dbfs[k, 0] == pytest.approx(-1.0, abs=0.01)
    assert a4.passes == 4 and not np.array_equal(a1.dbfs, a4.dbfs)
    # 16-bit TPDF noise in 20 Hz to 20 kHz under the tone: the tone's level less the noise's ([design Appendix B],
    # from [Dunn AN-5 pp. 109-110])
    assert a4.thdn_db == pytest.approx(B["dither_silence_16_dbfs"][48000] + 1.0, abs=0.15)
    assert a4.own == []
    # a looped signal is one pass, whatever is asked
    u = S.make(spec("sine", 48000, bits=16, level=-1.0, dither="off"))
    assert assent.as_sent(u, passes=5).passes == 1


def test_lines_at_reads_a_dithered_signal_from_its_ideal():
    sig = S.make(spec("pilot", 48000, bits=16))
    c = assent.lines_at(sig, [997.0, 1994.0, 0.0])
    assert abs(c[0]) == pytest.approx(0.1, rel=1e-9) and np.angle(c[0]) == pytest.approx(0.0, abs=1e-9)
    assert abs(c[1]) < 1e-12 and abs(c[2]) < 1e-12
    # off the period's bins: read at that frequency all the same
    assert abs(assent.lines_at(sig, [997.5])[0]) < 0.1
    with pytest.raises(ValueError):
        assent.lines_at(sig, [997.0], channel="C")


def test_series_is_as_sent_for_overlays_and_silence_is_a_gap():
    sig = S.make(spec("sine", 48000, bits=16, channels="L", zero="codes"))
    a = assent.as_sent(sig)
    sL, sR = assent.series(a, "spectrum", "L"), assent.series(a, "spectrum", "R")
    assert sL.role == "as sent" and sL.view == "spectrum" and sL.channel == "L" and sL.y_unit == "dBFS"
    assert len(sL.x) == len(sL.y) == len(a.f)
    assert all(v is None for v in sR.y)             # all-zero codes: no level in any bin
    assert a.by_channel["R"]["noiseDbfs"] is None and a.channel == "L"
    json.dumps(sL.to_json())
    o = assent.own_series(assent.as_sent(_jtest(16)), "spectrum", "L")
    assert o.kind == "stem" and o.role == "as sent" and len(o.x) == len(o.y) > 0


def test_report_is_the_arithmetic_of_post_dac_signal():
    out = assent.report({"kind": "pair", "rate": 48000, "bits": 24, "params": {"name": "mod"}})
    json.dumps(out)
    assert out["digest"].startswith("sha256:") and out["spec"]["kind"] == "pair"
    assert out["asSent"]["thdnDb"] < -100.0 and out["asSent"]["passes"] == 1
    assert len(out["lines"]) == 4 and out["figures"]["db"]["peakFormulaDb"] == pytest.approx(-1.0, abs=1e-9)
    from dac.errors import SignalRefused
    with pytest.raises(SignalRefused):
        assent.report(spec("sine", 48000, level=1.0))


def test_bad_arguments():
    sig = S.make(spec("sine", 48000, bits=16))
    for kw in ({"band": (20000.0, 20.0)}, {"weight": "B"}, {"passes": 0}, {"passes": 1.5}):
        with pytest.raises(ValueError):
            assent.as_sent(sig, **kw)
    with pytest.raises(ValueError):
        assent.as_sent("not a signal")
