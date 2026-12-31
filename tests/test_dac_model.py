"""The DAC measurements' shared model: signal descriptions and digests, the clock fit's inverse, frames of an endless
play, readings in words, the three-times rule and its intervals, the check values, the procedure registry, and numbers
that never print in exponent notation.

Where the expected figures come from: the digest's layout is the program's own
[design 5.1: a digest of the codes goes with every result]; the four words and the standings
[design 6, 11.2; design 0, rule 2]; the three-times rule, 9.54 dB = 20 lg 3 [AES17 5.2.11, Table 2, note 1]; the
interval at a three-times margin, 2.50 dB high to 3.52 dB low [design 11.2, Appendix B], and the dynamic-range limits
[design 2.2, Appendix B]; every other check value as the design's Appendix B prints it, those that are plain arithmetic
recomputed here; the starting values of thresholds [design 15.2]; readable numbers [design T19; design 0, rule 2]. The
clock fit's inverse and the frames of an endless play are the program's own [design 8.1, 5.1], checked here by round
trips.
"""
import hashlib
import json
import math
import sys
import types

import numpy as np
import pytest

from dac import checkvalues as CV
from dac import errors as E
from dac import meas as M
from dac import model as MD
from dac import standing as ST
from dac import text as T
from dac import thresholds as TH
from dac.checkvalues import B


# --- SignalSpec -------------------------------------------------------------------------------------------------------

def test_spec_round_trip_and_key_independent_of_param_order():
    a = MD.spec("multitone", 48000, bits=16, level=-20, params={"freqs": [100.0, 1000.0], "count": 2, "b": True},
                seed=7)
    b = MD.SignalSpec(kind="multitone", rate=48000, bits=16, level=-20.0, seed=7,
                      params=(("b", True), ("count", 2), ("freqs", (100.0, 1000.0))))
    assert a == b
    assert a.key() == b.key()
    assert a.params == (("b", True), ("count", 2), ("freqs", (100.0, 1000.0)))
    back = MD.SignalSpec.from_json(json.loads(json.dumps(a.to_json())))
    assert back == a and back.key() == a.key()
    assert a.p("count") == 2 and a.p("missing", "x") == "x"
    assert a.with_(seed=8).key() != a.key()
    assert a.with_(params={"count": 3}).p("count") == 3
    assert MD.spec("sine", 48000, freq=997).key() == MD.spec("sine", 48000, freq=997.0).key()
    d = MD.spec("sine", 48000).to_json()
    assert set(d) == {"kind", "rate", "bits", "channels", "level", "freq", "params", "dither", "zero", "seed", "fmt",
                      "profile"}


def test_spec_key_is_its_identity_whatever_the_number_type():
    # JavaScript writes 4.0 as 4: a spec back from the window is the same spec, with the same key and digest
    a = MD.spec("pair", 48000, params={"ratio": 4.0, "freqs": [100.0, 1000.5], "n": np.int64(3), "x": np.float64(2.0)})
    b = MD.spec("pair", 48000, params={"ratio": 4, "freqs": [100, 1000.5], "n": 3, "x": 2})
    assert a == b and a.key() == b.key() and hash(a) == hash(b)
    assert a.p("ratio") == 4 and a.p("freqs") == (100, 1000.5) and a.p("x") == 2
    from_js = MD.SignalSpec.from_json(json.loads('{"kind": "pair", "rate": 48000, "level": null, '
                                                 '"params": {"ratio": 4, "freqs": [100, 1000.5], "n": 3, "x": 2}}'))
    assert from_js == a and from_js.key() == a.key()
    codes = np.zeros((4, 2), dtype=np.int32)
    assert MD.digest(a, codes) == MD.digest(b, codes)
    # a bool is not a number: true and 1 are different specs, as they are in JSON, and equality agrees with the key
    t, one = MD.spec("pair", 48000, params={"periodic": True}), MD.spec("pair", 48000, params={"periodic": 1})
    assert t.key() != one.key() and t != one
    assert MD.spec("pair", 48000, params={"ratio": 4.5}) != MD.spec("pair", 48000, params={"ratio": 4})
    with pytest.raises(ValueError):
        MD.spec("pair", 48000, params={"ratio": float("inf")})


def test_a_spec_with_a_dict_param_is_frozen_and_hashable():
    s = MD.spec("multitone", 48000, params={"freqs": {"R": [200.0], "L": [100.0, 300.5]}})
    assert hash(s) == hash(MD.spec("multitone", 48000, params={"freqs": {"L": [100, 300.5], "R": [200]}}))
    assert len({s, s.with_(seed=2), s}) == 2
    f = s.p("freqs")
    assert f["L"] == (100, 300.5) and isinstance(f, dict)
    with pytest.raises(TypeError):
        f["L"] = (1.0,)
    with pytest.raises(TypeError):
        f.update(R=())
    back = MD.SignalSpec.from_json(json.loads(json.dumps(s.to_json())))
    assert back == s and back.key() == s.key()
    import copy
    import pickle
    assert pickle.loads(pickle.dumps(s)) == s and copy.deepcopy(s) == s


def test_spec_refuses_bad_fields():
    for bad in ({"channels": "M"}, {"dither": "rpdf"}, {"zero": "none"}, {"fmt": "dsf"}, {"bits": 0},
                {"level": float("nan")}, {"seed": 1.5}):
        with pytest.raises(ValueError):
            MD.spec("sine", 48000, **bad)
    for rate in (0, -48000, 44100.5):
        with pytest.raises(ValueError):
            MD.spec("sine", rate)
    with pytest.raises(ValueError):
        MD.spec("sine", 48000, params=[("a", 1), ("a", 2)])


def test_digest_changes_with_one_code_and_with_the_seed():
    s = MD.spec("sine", 48000, bits=16, seed=1)
    codes = (np.arange(200, dtype=np.int32) - 100).reshape(100, 2)
    d0 = MD.digest(s, codes)
    assert d0.startswith("sha256:") and len(d0) == 7 + 64
    assert MD.digest(s, codes.copy()) == d0
    changed = codes.copy()
    changed[57, 1] += 1
    assert MD.digest(s, changed) != d0
    assert MD.digest(s.with_(seed=2), codes) != d0
    # the same codes in Fortran order are the same signal
    assert MD.digest(s, np.asfortranarray(codes)) == d0


def test_digest_is_of_the_values_not_their_type():
    # frames are int32, the quantiser gives int64: the same codes are the same signal
    s = MD.spec("sine", 48000, bits=24)
    codes = (np.arange(200, dtype=np.int64) * 40000 - 4_000_000).reshape(100, 2)
    d = MD.digest(s, codes.astype(np.int32))
    assert MD.digest(s, codes) == d and MD.digest(s, codes.astype(">i8")) == d
    with pytest.raises(ValueError):
        MD.digest(s, codes * 2 ** 32)
    sd = MD.spec("sine", 2822400, bits=1, fmt="dsd")
    bits = (np.arange(64) % 3 == 0).reshape(32, 2)
    db = MD.digest(sd, bits.astype(np.uint8))
    assert MD.digest(sd, bits.astype(np.int64)) == db and MD.digest(sd, bits) == db


def test_digest_is_the_contracts_definition():
    # The program's own layout [design 5.1]: "sha256:" + sha256(key in UTF-8, one NUL byte, the codes as little-endian
    # int32 in C order), worked out here without the module's helpers: the separator keeps a key that ends where the
    # data begins from colliding
    s = MD.spec("sine", 48000, bits=16, seed=3)
    codes = (np.arange(40, dtype=np.int32) * 7 - 120).reshape(20, 2)
    body = b"".join(int(v).to_bytes(4, "little", signed=True) for v in codes.ravel())
    want = "sha256:" + hashlib.sha256(s.key().encode("utf-8") + bytes([0]) + body).hexdigest()
    assert MD.digest(s, codes) == want
    assert MD.digest(s, codes) != "sha256:" + hashlib.sha256(s.key().encode("utf-8") + body).hexdigest()
    sd = MD.spec("sine", 2822400, bits=1, fmt="dsd")
    bits = (np.arange(32) % 3 == 0).astype(np.uint8).reshape(16, 2)
    assert MD.digest(sd, bits) == "sha256:" + hashlib.sha256(sd.key().encode("utf-8") + b"\x00" + bits.tobytes()).hexdigest()


# --- The clock fit ----------------------------------------------------------------------------------------------------

def test_clock_fit_inverse_within_a_nanoframe_across_offsets_and_drift():
    k = np.array([0.0, 1.0, 12345.678, 192000 * 3.3, 192000 * 20.0])
    for ppm in (-1000.0, -123.7, -1.0, 0.0, 0.01, 37.3, 1000.0):
        for drift in (-0.1, 0.0, 0.001, 0.1):
            fit = MD.ClockFit.of(192000, 48000, ppm=ppm, drift_ppm_per_s=drift, a0=0.0123)
            t = fit.dac_time(k)
            assert np.max(np.abs(fit.capture_frame(t) - k)) < 1e-9
            assert fit.ppm == pytest.approx(ppm, abs=1e-9)
            assert fit.drift_ppm_per_s == pytest.approx(drift, abs=1e-12)
    fit = MD.ClockFit.of(192000, 48000, ppm=1000.0)
    # one second of capture is 1.001 s on the DAC's clock at +1000 ppm
    assert float(fit.dac_time(192000)) == pytest.approx(1.001, abs=1e-15)
    assert MD.ClockFit.from_json(json.loads(json.dumps(fit.to_json()))) == fit


def test_clock_fit_sigma_dash_survives_json():
    # a fit with too few blocks has no timing residual (dac.clock.fit gives NaN, a dash): stored, it is null, and it
    # must come back as a dash, never as 0.0, a perfect clock
    fit = MD.ClockFit.of(192000, 48000, ppm=3.8, sigma_s=math.nan, source="tone 997 Hz")
    d = json.loads(json.dumps(fit.to_json()))
    assert d["sigmaS"] is None
    back = MD.ClockFit.from_json(d)
    assert math.isnan(back.sigma_s) and back.a == fit.a and back.source == fit.source
    # a figure comes back as itself, and a record written without the key takes the field's default
    assert MD.ClockFit.from_json(MD.ClockFit.of(192000, 48000, sigma_s=4.5e-12).to_json()).sigma_s == 4.5e-12
    d.pop("sigmaS")
    assert MD.ClockFit.from_json(d).sigma_s == 0.0


# --- Frames of the endless play ---------------------------------------------------------------------------------------

def _signal(looped, period=10, zero="dither", channels="LR"):
    s = MD.spec("sine", 48000, bits=16, dither="off" if looped else "tpdf", zero=zero, channels=channels, seed=5)
    ideal = np.stack([np.linspace(-1000.3, 1000.7, period), np.linspace(50.2, -40.6, period)], axis=1)
    codes = np.round(ideal).astype(np.int32)
    fig = MD.LevelFigures(0.5, 0.5, 0.5, -9.03)
    return MD.PcmSignal(s, period, ideal, codes, (), fig, looped)


def test_frames_tile_a_looped_signal_exactly():
    sig = _signal(True, period=10)
    got = sig.frames(7, 25)
    want = np.concatenate([sig.codes[7:], sig.codes, sig.codes, sig.codes[:2]])
    assert got.dtype == np.int32 and got.shape == (25, 2)
    assert np.array_equal(got, want)
    assert np.array_equal(sig.frames(1_000_003, 4), sig.codes[3:7])
    assert sig.frames(0, 0).shape == (0, 2)
    with pytest.raises(ValueError):
        sig.frames(-1, 3)


class _StandIn:
    """A stand-in for dac.dither: dither different for every pass, known exactly."""
    calls = []

    @staticmethod
    def pass_dither(seed, pass_no, n, channels=2):
        _StandIn.calls.append(pass_no)
        rng = np.random.default_rng([seed, pass_no])
        return rng.uniform(-1, 1, (n, channels)) + rng.uniform(-1, 1, (n, channels))

    @staticmethod
    def quantise(x, rule="nearest-even"):
        assert rule == "nearest-even"
        return np.round(x).astype(np.int64)

    @staticmethod
    def clip_codes(codes, bits):
        return np.clip(codes, -2 ** (bits - 1), 2 ** (bits - 1) - 1)


def _with_stand_in(monkeypatch):
    mod = types.ModuleType("dac.dither")
    for name in ("pass_dither", "quantise", "clip_codes"):
        setattr(mod, name, getattr(_StandIn, name))
    monkeypatch.setitem(sys.modules, "dac.dither", mod)
    _StandIn.calls.clear()


def test_frames_of_a_dithered_signal_are_fresh_every_pass(monkeypatch):
    _with_stand_in(monkeypatch)
    sig = _signal(False, period=10)
    pass1 = np.round(sig.ideal + _StandIn.pass_dither(5, 1, 10)).astype(np.int32)
    pass2 = np.round(sig.ideal + _StandIn.pass_dither(5, 2, 10)).astype(np.int32)
    got = sig.frames(7, 16)          # across two pass boundaries
    want = np.concatenate([sig.codes[7:], pass1, pass2[:3]])
    assert np.array_equal(got, want)
    assert not np.array_equal(pass1, sig.codes)     # the dither really is fresh
    assert np.array_equal(sig.frames(12, 5), pass1[2:7])   # deterministic, from the cache or not
    sig2 = _signal(False, period=10)
    assert np.array_equal(sig2.frames(7, 16), got)


def test_an_undriven_channel_of_zero_codes_gets_no_dither(monkeypatch):
    _with_stand_in(monkeypatch)
    sig = _signal(False, period=10, zero="codes", channels="L")
    sig.ideal[:, 1] = 0.0
    sig.codes[:, 1] = 0
    got = sig.frames(0, 40)
    assert np.all(got[:, 1] == 0)
    assert not np.array_equal(got[10:20, 0], got[:10, 0])


# --- Readings in words ------------------------------------------------------------------------------------------------

def test_reading_words_number_bound_and_dash():
    assert MD.Reading("thdn", "THD+N", -104.27, "dB").words() == "−104 dB"
    assert MD.Reading("h3", "Third harmonic", -120.4, "dBc", bound="<").words() == "< −120 dBc"
    assert MD.Reading("dr", "Dynamic range", 118.6, "dB", bound=">").words() == "> 118 dB"
    assert MD.Reading("x", "X", None, "dB", reason="not measured in this run").words() == \
        "— (not measured in this run)"
    assert MD.Reading("p", "Phase", 12.34, "°").words() == "12.3°"
    # [design 0, rule 2]: a dash without its reason is refused where it is made, not later when it is printed
    for value in (None, float("nan"), float("inf")):
        for reason in (None, "", "  "):
            with pytest.raises(ValueError):
                MD.Reading("x", "X", value, "dB", reason=reason)
    with pytest.raises(ValueError):
        MD.Reading("x", "X", 1.0, "dB", bound="<=")


def test_result_reading_and_round_trip():
    r = MD.Result("aes17.thdn", readings=[MD.Reading("thdn", "THD+N", -100.0, "dB", channel="L"),
                                           MD.Reading("thdn", "THD+N", -101.0, "dB", channel="R")],
                  checks=[MD.PathCheck("rate", "confirmed", "the image sits 100 Hz above the tone")])
    assert r.reading("thdn", "R").value == -101.0
    assert r.reading("thdn").value == -100.0
    assert r.reading("thdn", "L").channel == "L" and r.reading("none") is None
    back = MD.Result.from_json(json.loads(json.dumps(r.to_json())))
    assert back.reading("thdn", "R").value == -101.0 and back.checks[0].word == "confirmed"


def test_words_and_standings_are_exactly_the_specifications():
    # the four words [design 6], never "passed" [design 0, rule 2]; the standings [design 11.2, 7.2 item 4, 5.5]
    assert MD.WORDS == ("confirmed", "not shown", "cannot tell", "failed")
    assert "passed" not in MD.WORDS
    with pytest.raises(ValueError):
        MD.PathCheck("rate", "passed", "")
    with pytest.raises(ValueError):
        MD.Standing("good")
    assert set(MD.STANDINGS) >= {"verified", "interval", "bound", "limited by the analyzer",
                                 "limited by the test signal", "not judged"}


def test_meas_input_part_refuses_a_missing_part():
    inp = MD.MeasInput(parts={}, settings={})
    with pytest.raises(E.Refused) as e:
        inp.part("t1")
    assert e.value.code == "part_missing" and "t1" in e.value.words


# --- Standings --------------------------------------------------------------------------------------------------------

def test_interval_at_a_three_times_margin_is_appendix_b():
    # 2.50 dB high, 3.52 dB low [design 11.2, Appendix B]: 20 lg(1 + 1/3) and 20 lg(1 - 1/3); equal figures give
    # nothing to the sum, 20 lg 2 over the reading, worked here
    high, low = B["near_own_db"]
    for own in (-130.0, -100.0, 0.0):
        reading = own + TH.THREE_TIMES_DB
        lo, hi = ST.interval(reading, own)
        assert hi - reading == pytest.approx(high, abs=0.01)
        assert lo - reading == pytest.approx(low, abs=0.01)
    lo, hi = ST.interval(-120.0, -120.0)
    assert lo == -math.inf and hi == pytest.approx(-120.0 + 20 * math.log10(2), abs=1e-9)


def test_interval_holds_the_truth_at_every_phase():
    # harmonics near the analyzer's own add as vectors [design 11.2]: the truth lies between difference and sum
    own_amp, dac_amp = 1.0, 2.0
    for ph in np.linspace(0, 2 * np.pi, 16, endpoint=False):
        reading = abs(dac_amp + own_amp * np.exp(1j * ph))
        lo, hi = ST.interval(20 * math.log10(reading), 0.0)
        truth = 20 * math.log10(dac_amp)
        assert lo - 1e-9 <= truth <= hi + 1e-9


def test_standing_words():
    assert ST.standing(-100.0, -110.0).word == "verified"
    assert ST.standing(-105.0, -110.0).word == "interval"
    b = ST.standing(-112.0, -110.0)
    assert b.word == "bound"
    assert ST.standing(-100.0, None).word == "not judged"
    assert ST.standing(-105.0, -110.0, kind="noise").word == "limited by the analyzer"
    t = ST.standing(-100.0, -130.0, signal_db=-105.0)
    assert t.word == "limited by the test signal" and t.own_db == -105.0
    assert ST.standing(-100.0, -130.0, signal_db=-120.0).word == "verified"
    assert ST.standing(-100.0, None, signal_db=-105.0).word == "limited by the test signal"


def test_the_test_signal_marks_a_reading_whatever_the_analyzers_standing():
    # [design 5.5]: the stream's own figure within 9.54 dB [AES17 5.2.11] marks the result, even when the analyzer's
    # own is nearer still
    for reading, own, signal in ((-100.0, -102.0, -105.0), (-100.0, -101.0, -108.0), (-100.0, -99.0, -104.0),
                                 (-100.0, -100.5, -109.5)):
        st = ST.standing(reading, own, signal)
        assert st.word == "limited by the test signal", (reading, own, signal)
        assert st.own_db == signal and st.margin_db == pytest.approx(reading - signal)
        assert "analyzer" in st.text
    assert ST.standing(-100.0, -101.0, -109.6).word == "interval"       # the signal just clear of the margin
    # the analyzer's own still shapes the figure: its interval, or a bound at the sum, never at its figure alone
    r = ST.judged(MD.Reading("h2", "Second harmonic", -100.0, "dBc"), own_db=-102.0, signal_db=-105.0)
    assert r.standing.word == "limited by the test signal" and r.interval == ST.interval(-100.0, -102.0, -105.0)
    r = ST.judged(MD.Reading("h2", "Second harmonic", -100.0, "dBc"), own_db=-99.0, signal_db=-104.0)
    assert r.standing.word == "limited by the test signal" and r.bound == "<"
    assert r.value == pytest.approx(ST.interval(-100.0, -99.0, -104.0)[1])    # the signal's line adds as a vector too
    n = ST.judged(MD.Reading("n", "Noise", -110.0, "dBV"), own_db=-112.0, signal_db=-115.0, kind="noise")
    assert n.standing.word == "limited by the test signal" and n.bound == "<"


def test_noise_within_the_three_times_margin_is_a_bound():
    # powers add: the DAC's noise is below the reading, never printed as the DAC's own figure
    for reading in (-110.0, -116.0, -117.0):
        r = ST.judged(MD.Reading("n", "Noise", reading, "dBV"), own_db=-116.0, kind="noise")
        assert r.standing.word == "limited by the analyzer" and r.bound == "<" and r.value == reading
        assert r.words().startswith("< ")
    ok = ST.judged(MD.Reading("n", "Noise", -106.0, "dBV"), own_db=-116.0, kind="noise")
    assert ok.standing.word == "verified" and ok.bound is None
    # [design 2.2]: above dr_limits' verified figure a dynamic range is a bound, ">"
    for volts in (2.0, 4.0):
        equal, verified = ST.dr_limits(volts, CV.ANALYZER_VS_DAC_NOISE_DBV)
        above = ST.judged(MD.Reading("dr", "Dynamic range", verified + 0.3, "dB"), own_db=equal, kind="noise",
                          larger_is_better=True)
        assert above.bound == ">" and above.value == pytest.approx(verified + 0.3)
        assert above.standing.word == "limited by the analyzer" and above.words().startswith("> ")
        below = ST.judged(MD.Reading("dr", "Dynamic range", verified - 0.3, "dB"), own_db=equal, kind="noise",
                          larger_is_better=True)
        assert below.bound is None and below.standing.word == "verified"
    with pytest.raises(ValueError):
        ST.standing(-100.0, -110.0, larger_is_better=True)       # a harmonic is never larger-is-better


def test_a_bound_is_never_set_at_the_analyzers_figure_alone():
    r = ST.judged(MD.Reading("h2", "Second harmonic", -125.0, "dBc"), own_db=-120.0)
    assert r.bound == "<" and r.standing.word == "bound"
    assert r.value > -120.0 + 0.1                      # at the sum, above the analyzer's own
    assert r.value == pytest.approx(20 * math.log10(10 ** (-125 / 20) + 10 ** (-120 / 20)), abs=1e-9)
    near = ST.judged(MD.Reading("h2", "Second harmonic", -116.0, "dBc"), own_db=-120.0)
    assert near.standing.word == "interval" and near.interval[0] < -116.0 < near.interval[1]
    dash = MD.Reading("h2", "Second harmonic", None, "dBc", reason="not measured in this run")
    assert ST.judged(dash, -120.0) is dash


def test_dr_limits_are_appendix_b():
    # 122.0 and 112.5 dB for a 2 V DAC, 128.0 and 118.5 dB for 4 V [design Appendix B, 2.2]
    noise = CV.ANALYZER_VS_DAC_NOISE_DBV
    for volts, (equal, verified) in B["analyzer_vs_dac"].items():
        e, v = ST.dr_limits(volts, noise)
        assert e == pytest.approx(equal, abs=0.05)
        assert v == pytest.approx(verified, abs=0.05)


def test_limited_by_analyzer():
    # [design 7.2 item 4]: within the three-times margin (THREE_TIMES_DB, 9.54 dB) of the larger
    assert ST.limited_by_analyzer(-125.0, -130.0, -140.0)        # 5 dB over the larger
    assert not ST.limited_by_analyzer(-115.0, -130.0, -126.0)    # 11 dB over the larger
    assert ST.limited_by_analyzer(-120.0, None, -126.0)
    assert not ST.limited_by_analyzer(-120.0, None, None)


# --- Check values [design Appendix B] and thresholds [design 15.2] ----------------------------------------------------

CONTRACT_KEYS = {
    "tpdf_sine_snr_16_db", "dither_silence_16_dbfs", "dr16", "w468_db", "white_weighted_db", "qp_over_rms_db", "jtest",
    "jitter", "peaks_between_db", "crest_3k_48k_low_db", "nbw_bins", "amp_factor", "deemphasis_db", "near_own_db",
    "ripple_echo_db", "truncation", "dsd", "linear_ceiling_5th_dsd64_db", "analyzer_vs_dac", "between_blocks_ns"}


def test_every_contract_key_is_in_b():
    assert CONTRACT_KEYS <= set(B)
    assert set(B["dr16"][44100]) == {"unweighted", "ccir_none", "ccir_q1.2", "ccir_q1.41", "ccir_q3"}
    assert set(B["jtest"]) == {"tone_dbfs", "lines24_dbc", "lines16_dbc", "line250_16_dbfs"}
    assert set(B["jitter"]) == {"rms3n5_12k_pair_db", "pp500p_20k_each_db", "pp5n_12k_each_db", "pp12n_12k_each_db",
                                "own_freq_5n_4k9_12k_db", "rms1n_noise1MHz_db"}
    assert set(B["dsd"]) == {"plus310_sacd_db", "full_mod_sacd_db", "idle2_under_pct", "idle2_re_full_db",
                             "cycle328_hz", "pm1_over_0sacd_db"}
    assert set(B["between_blocks_ns"]) == {"full", "m60_analyzer", "m60_dac110", "m80", "41hz_m40"}
    tr = B["truncation"]
    rules = ("floor", "nearest-up", "nearest-even", "nearest-away", "toward-zero")
    assert set(tr) == set(rules) | {"n_dither", "floor_24_even_dbfs"}
    for rule in rules:
        r = tr[rule]
        assert r["harmonics"] in ("even", "odd") and r["offset"] in ("silence", "pulses")
        assert r["plain"] in ("silence", "pulses") and r["sublsb"] in ("square", "gone") and r["words"]
    # the five rules are told apart by the three signals [design 6.2, "Word length, a third way"; Appendix B]
    sigs = {(tr[r]["harmonics"], tr[r]["tone_shift_db"], tr[r]["offset"], tr[r]["plain"], tr[r]["sublsb"])
            for r in rules}
    assert len(sigs) == 5
    assert B["near_own_db"] == (2.50, -3.52)


def test_check_values_agree_with_their_own_arithmetic():
    # values that are plain arithmetic are checked here, so a slip in transcription shows: 6.02 N - 3.01
    # [Dunn AN-5 p.109], dB SA-CD against half full modulation [SA-CD Part 2 D.2], the 328-bit cycle at DSD64, the
    # J-test's tone at half full scale, a quarter-rate tone's 3.01 dB, and 20 lg 3 [AES17 5.2.11, Table 2, note 1]
    assert B["tpdf_sine_snr_16_db"] == pytest.approx(16 * 20 * math.log10(2) - 10 * math.log10(2), abs=0.005)
    assert B["dsd"]["plus310_sacd_db"] == pytest.approx(20 * math.log10((20 / 28) / TH.DSD_SACD_REF_AMP), abs=0.005)
    assert B["dsd"]["full_mod_sacd_db"] == pytest.approx(20 * math.log10(1 / TH.DSD_SACD_REF_AMP), abs=0.005)
    assert B["dsd"]["pm1_over_0sacd_db"] == pytest.approx(20 * math.log10(1 / (TH.DSD_SACD_REF_AMP / math.sqrt(2))),
                                                          abs=0.005)
    assert B["dsd"]["cycle328_hz"] == pytest.approx(2822400 / 328, abs=0.05)
    assert B["jtest"]["tone_dbfs"] == pytest.approx(20 * math.log10(0.5 * math.sqrt(2)), abs=0.005)
    assert B["peaks_between_db"][4] == pytest.approx(20 * math.log10(math.sqrt(2)), abs=0.005)
    assert TH.THREE_TIMES_DB == pytest.approx(9.54, abs=0.005)
    assert TH.DSD_MOD_LIMIT == 20 / 28
    assert "qp_over_rms_db" in CV.NOT_TESTED


# [design Appendix B] as the design specification prints it, transcribed here by hand for the values that the
# measurements' own tests rest on and that no arithmetic in this file reproduces: the five truncation rules, the
# J-test, between blocks.
APPENDIX_B_TRUNCATION = {
    # rule: (harmonics, {order: dBFS at N = 16}, tone shift dB, low-bits sine on its offset, with no offset, sub-LSB)
    "floor": ("even", {2: -113.0, 4: -113.0, 6: -113.0}, 0.0, "silence", "pulses", "square"),
    "nearest-up": ("even", {}, 0.0, "pulses", "silence", "gone"),
    "nearest-even": ("odd", {3: -102.5, 5: -117.9}, -2.0, "pulses", "silence", "gone"),
    "nearest-away": ("odd", {3: -104.1, 5: -114.3}, 2.0, "pulses", "silence", "gone"),
    "toward-zero": ("odd", {3: -104.1, 5: -114.1}, -2.6, "silence", "silence", "gone"),
}


def test_appendix_b_values_for_later_jobs():
    t = CV.B["truncation"]
    for rule, (harm, levels, shift, offset, plain, sublsb) in APPENDIX_B_TRUNCATION.items():
        r = t[rule]
        assert (r["harmonics"], r["levels_dbfs"], r["tone_shift_db"]) == (harm, levels, shift), rule
        assert (r["offset"], r["plain"], r["sublsb"]) == (offset, plain, sublsb), rule
        assert r["levels_near"] == (rule == "floor"), rule          # only floor's levels are "near"
        for v in levels.values():                                   # the words carry the figures they state
            assert f"{abs(v):g}".replace(".0", "") in r["words"], (rule, v)
    assert t["floor_24_even_dbfs"] == -160.7 and t["n_dither"] == "no harmonics"
    assert CV.B["jtest"] == {"tone_dbfs": -3.01, "lines24_dbc": (-172.0, -172.2), "lines16_dbc": (-123.8, -124.1),
                             "line250_16_dbfs": -94.2}
    assert CV.B["between_blocks_ns"] == {"full": 0.006, "m60_analyzer": 2.2, "m60_dac110": 8.9, "m80": 22.0,
                                         "41hz_m40": 5.3}


# The design's figures: the starting values of [design 15.2] and the other fixed figures of the design (the ranges
# [design 2.2], the pilot and header [design 4.3], the mains [design 5.1], the DSD levels
# [design 5.4; SA-CD Part 2 D.2, D.3.1, D.3.2], DoP's markers and lock [DoP 1.1 §2, §4], the silence byte
# [DSDIFF 1.5 §1.2], the band-edge [AES17 4.3], L1's -40 dB and 0.3 dB [AES17 6.2.1], the notch's Q
# [AES17 5.2.8; design Decision 8]), each asserted against its constant. THREE_TIMES_DB to 0.005 dB (20 log10 3
# [AES17 5.2.11]); everything else exactly.
THRESHOLD_VALUES = {
    "RANGES_DBV": (0, 6, 12, 18, 24, 30, 36, 42), "ATTENUATOR_FROM_DBV": 24,
    "RANGE_CLIP_ABOVE_NAME_DB": 0.5, "RANGE_SPARE_DB": 1.0, "HARMONICS_RANGE_MAX_UNDER_DB": 20.0,
    "REREAD_LEVEL_TOL_DB": 0.06, "REREAD_HARMONIC_TIMES_NOISE": 3.0, "LOOPBACK_TOL_DB": 1.0,
    "BLOCK_SCATTER_TIMES": 6.0, "BLOCK_FLOOR_S": 5e-9, "SINGLE_CLOCK_SPAN_S": 1e-9,
    "GATE_EXCESS_MAX_S": 100e-9, "GATE_MARGIN_DB": 10.0, "GATE_MIN_SEEN": 0.6, "WEAK_TONE_SCATTER_S": 10e-9,
    "STEADY_LEVEL_DB": 0.01, "STEADY_BLOCKS": 3, "METHODS_TOL_DB": 0.5, "METHODS_MIN_OVER_NOISE_DB": 20.0,
    "OFFSET_TOL_TONE_DB": 0.01, "OFFSET_TOL_HARMONIC_DB": 0.5, "OFFSET_TOL_NOISE_DB": 0.1,
    "LEVEL_CONFIRM_MAKER_DB": 1.0, "LEVEL_CONFIRM_EARLIER_DB": 0.05, "MOD_STATE_WATCH_TIMES": 4.0,
    "RESAMPLER_REACH": 160, "RESAMPLER_ATTEN_DB": 160.0, "RESAMPLER_ACCEPT_DBC": -150.0, "RESAMPLER_FLAT_DB": 0.001,
    "OFFSETS_PPM": (0, 0.01, -0.01, 0.1, -0.1, 1, -1, 50, -50, 200, -200, 1000, -1000, 37.3, -123.7),
    "CAPTURE_RATE_DEFAULT": 192000, "UPPER_BAND_EDGE_HZ": 20000.0, "L1_THDN_DB": -40.0, "L1_SHORTFALL_DB": 0.3,
    "DR_DOWN_DB": 60.0, "AES17_NOTCH_Q": 3.0, "GUARD_HZ": 12.0, "TOGGLE_DROP_DB": (3.0, 9.0), "WORDLEN_FROM_BITS": 12,
    "PILOT_HZ": 997.0, "PILOT_DBFS": -20.0, "PILOT_S": 1.0, "HEADER_TONES_HZ": (1200.0, 1600.0, 2000.0, 2400.0),
    "HEADER_SYMBOL_S": 0.1, "HEADER_SYMBOLS": 8, "HEADER_IDLE_S": 0.5,
    "MAINS_HZ": (50.0, 60.0), "MAINS_ORDERS": 5, "USB_FRAME_HZ": (1000.0, 8000.0), "MAINS_CLEAR_BINS": 3,
    "PILOT_DRIFT_SHARE": 1.0 / 2.0, "VECTOR_RANGE_DB": 20.0,
    "DSD_SACD_REF_AMP": 0.5, "DSD_MOD_LIMIT": 20 / 28, "DSD_LONG_TERM_DB": 1.51, "DSD_HF_LIMIT_SACD_DB": -20.0,
    "DSD_FADE_S": 0.05, "DSD_SILENCE_BYTE": 0x69, "DOP_MARKERS": (0x05, 0xFA), "DOP_LOCK_MARKERS": 32,
    "DSD_RATES": (2822400, 3072000, 5644800, 6144000, 11289600, 12288000, 22579200, 24576000, 45158400, 49152000),
    "ACQUISITION_S_DEFAULT": 1.4,
}


def test_thresholds_are_the_specifications_figures():
    assert TH.THREE_TIMES_DB == pytest.approx(9.54, abs=0.005)
    for name, want in THRESHOLD_VALUES.items():
        assert getattr(TH, name) == want, name


def test_constants_are_defined_once_in_thresholds():
    # the older names in grid, levels and dop are the thresholds' own objects, not copies that could drift
    from dac import grid, levels
    from dac.files import dop
    assert grid.MAINS_HZ is TH.MAINS_HZ and grid.MAINS_ORDERS is TH.MAINS_ORDERS
    assert grid.USB_FRAME_HZ is TH.USB_FRAME_HZ and levels.SACD_REF_AMP is TH.DSD_SACD_REF_AMP
    assert dop.MARKERS is TH.DOP_MARKERS and dop.SILENCE_BYTE is TH.DSD_SILENCE_BYTE
    assert dop.LOCK_RUN is TH.DOP_LOCK_MARKERS
    # the mains-clear width of [design 5.1] is one figure for the grid's periods and the coherent split's period
    # average
    import inspect
    from dac.clock import coherent
    assert coherent.MAINS_CLEAR_BINS is TH.MAINS_CLEAR_BINS
    for fn in (grid.mains_clear, grid.mains_clear_period):
        assert inspect.signature(fn).parameters["bins"].default is TH.MAINS_CLEAR_BINS


def test_thresholds_name_their_section():
    src = open(TH.__file__, encoding="utf-8").read()
    names = ["RANGES_DBV", "ATTENUATOR_FROM_DBV", "RANGE_CLIP_ABOVE_NAME_DB", "RANGE_SPARE_DB",
             "HARMONICS_RANGE_MAX_UNDER_DB", "REREAD_LEVEL_TOL_DB", "REREAD_HARMONIC_TIMES_NOISE", "LOOPBACK_TOL_DB",
             "THREE_TIMES_DB", "BLOCK_SCATTER_TIMES", "BLOCK_FLOOR_S",
             "SINGLE_CLOCK_SPAN_S", "GATE_EXCESS_MAX_S", "GATE_MARGIN_DB", "GATE_MIN_SEEN", "WEAK_TONE_SCATTER_S",
             "STEADY_LEVEL_DB", "STEADY_BLOCKS", "METHODS_TOL_DB", "METHODS_MIN_OVER_NOISE_DB", "OFFSET_TOL_TONE_DB",
             "OFFSET_TOL_HARMONIC_DB", "OFFSET_TOL_NOISE_DB", "LEVEL_CONFIRM_MAKER_DB", "LEVEL_CONFIRM_EARLIER_DB",
             "MOD_STATE_WATCH_TIMES", "RESAMPLER_REACH", "RESAMPLER_ATTEN_DB", "RESAMPLER_ACCEPT_DBC",
             "RESAMPLER_FLAT_DB", "OFFSETS_PPM", "CAPTURE_RATE_DEFAULT", "UPPER_BAND_EDGE_HZ", "L1_THDN_DB",
             "L1_SHORTFALL_DB", "DR_DOWN_DB", "AES17_NOTCH_Q", "GUARD_HZ", "TOGGLE_DROP_DB", "WORDLEN_FROM_BITS",
             "PILOT_HZ", "PILOT_DBFS", "PILOT_S", "HEADER_TONES_HZ", "HEADER_SYMBOL_S", "HEADER_SYMBOLS",
             "HEADER_IDLE_S", "MAINS_HZ", "MAINS_ORDERS", "USB_FRAME_HZ", "DSD_SACD_REF_AMP", "DSD_MOD_LIMIT",
             "DSD_LONG_TERM_DB", "DSD_HF_LIMIT_SACD_DB", "DSD_FADE_S", "DSD_SILENCE_BYTE", "DOP_MARKERS",
             "DOP_LOCK_MARKERS", "DSD_RATES", "ACQUISITION_S_DEFAULT", "MAINS_CLEAR_BINS", "PILOT_DRIFT_SHARE",
             "VECTOR_RANGE_DB"]
    starting = {"RANGE_CLIP_ABOVE_NAME_DB", "REREAD_LEVEL_TOL_DB", "REREAD_HARMONIC_TIMES_NOISE", "BLOCK_SCATTER_TIMES",
                "BLOCK_FLOOR_S", "GATE_EXCESS_MAX_S", "GATE_MARGIN_DB", "STEADY_LEVEL_DB", "STEADY_BLOCKS",
                "METHODS_TOL_DB", "METHODS_MIN_OVER_NOISE_DB", "OFFSET_TOL_TONE_DB", "OFFSET_TOL_HARMONIC_DB",
                "OFFSET_TOL_NOISE_DB", "LEVEL_CONFIRM_MAKER_DB", "LEVEL_CONFIRM_EARLIER_DB", "MOD_STATE_WATCH_TIMES"}
    lines = {ln.split("=")[0].strip(): ln for ln in src.splitlines() if ln and ln[0].isupper() and "=" in ln}
    for name in names:
        assert hasattr(TH, name), name
        line = lines[name]
        assert "#" in line and any(ch.isdigit() for ch in line.split("#", 1)[1]), f"{name} names no section"
        if name in starting:
            assert "starting value (15.2)" in line, name


# --- The procedure registry -------------------------------------------------------------------------------------------

def test_get_of_an_absent_module_raises_not_built(monkeypatch):
    # every module MODULES lists exists, so the absent one is planted
    monkeypatch.setitem(M.MODULES, "absent", "dac.meas.absent_for_this_test")
    with pytest.raises(E.NotBuilt) as e:
        M.get("absent.s1_reference")
    assert e.value.code == "not_built" and "absent.s1_reference" in e.value.words
    # a module key MODULES does not list is not built: a recipe naming it gets a dash, not a stopped run
    with pytest.raises(E.NotBuilt) as e:
        M.get("nosuch.thing")
    assert "nosuch" in e.value.words
    res = M.run("nosuch.thing", MD.MeasInput(parts={}, settings={}))
    assert res.readings[0].is_dash and "nosuch" in res.readings[0].words()
    assert res.record["refused"]["code"] == "not_built"
    with pytest.raises(ValueError):
        M.get("aes17")


def test_get_of_an_absent_function_raises_not_built(monkeypatch):
    mod = types.ModuleType("dac.meas.aes17")

    def thdn(inp):
        return MD.Result("aes17.thdn", readings=[MD.Reading("thdn", "THD+N", -100.0, "dB")])

    def refuses(inp):
        inp.part("t1")

    mod.thdn = thdn
    mod.refuses = refuses
    monkeypatch.setitem(sys.modules, "dac.meas.aes17", mod)
    assert M.get("aes17.thdn") is thdn
    with pytest.raises(E.NotBuilt):
        M.get("aes17.no_such_procedure")
    inp = MD.MeasInput(parts={}, settings={})
    assert M.run("aes17.thdn", inp).reading("thdn").value == -100.0
    res = M.run("aes17.refuses", inp)
    assert res.readings[0].value is None and "t1" in res.readings[0].words()
    assert res.record["refused"]["code"] == "part_missing"
    nb = M.run("aes17.not_yet", inp)
    assert nb.readings[0].words().startswith("— (") and "not built" in nb.readings[0].reason


def test_refusals_carry_code_words_and_details():
    e = E.SignalRefused("over_full_scale", "The true peak is over full scale.", true_peak=1.02)
    assert e.code == "over_full_scale" and str(e) == e.words and e.details["true_peak"] == 1.02
    assert E.NotLocked("The DAC did not lock to DoP.").code == "dop_not_locked"
    assert E.NotBuilt("waits for the bench").code == "not_built"
    assert isinstance(E.OpenRefused("rate", "x"), E.Refused) and issubclass(E.Refused, E.DacError)
    with pytest.raises(TypeError):
        E.OpenRefused("only words")


# --- Numbers in words -------------------------------------------------------------------------------------------------

def test_text_num_never_prints_an_exponent():
    for e in range(-12, 13):
        for m in (1.0, 1.23456, 9.996, 5.5):
            for v in (m * 10.0 ** e, -m * 10.0 ** e):
                s = T.num(v, "V")
                assert "e" not in s.replace(" V", "") and "E" not in s, s
                assert "-" not in s, s
                assert s.endswith(" V")
                # three significant figures
                digits = s.replace(" V", "").replace("−", "").replace(".", "").lstrip("0")
                assert len(digits.rstrip("0")) <= 3, s


def test_text_forms():
    assert T.num(-104.27, "dB") == "−104 dB"
    assert T.db(-3.0103, "dBFS") == "−3.01 dBFS"
    assert T.num(0.0, "dB") == "0 dB" and T.num(-0.0001, "dB", n=1) == "0.000 dB"
    assert T.num(None, "dB") == "—" and T.num(float("nan")) == "—"
    assert T.num(2.5, "dB", signed=True) == "+2.5 dB"
    assert T.bound("<", -120.4, "dBc") == "< −120 dBc"
    assert T.dash("not measured in this run") == "— (not measured in this run)"
    with pytest.raises(ValueError):
        T.dash("")
    assert T.minus("-102.7 dB") == "−102.7 dB"
    assert T.sig(9.996) == "10"


def test_text_never_prints_finer_than_its_units_step():
    """[design T19; design 0, rule 2]: three significant figures at any size printed a flat response as
    "−0.000000872 dB". A level or ratio in
    dB is never finer than 0.001 dB, degrees 0.001, ppm 0.0001, percent 0.0001; a figure other than nought that rounds
    to nought there prints as nought to the step with its sign dropped; volts and seconds keep three figures."""
    assert T.STEPS == {"dB": 0.001, "°": 0.001, "ppm": 0.0001, "%": 0.0001}
    assert T.num(-0.000000872, "dB") == "0.000 dB"
    assert T.num(0.000000323, "dB", signed=True) == "0.000 dB"
    assert T.num(0.000000872, "dB", signed=True) == "0.000 dB"
    for unit in ("dBc", "dBFS", "dBV", "dB SA-CD", "dB FS peak", "dBV/√Hz"):
        assert T.num(-4e-6, unit) == f"0.000 {unit}"
    assert T.num(0.0123, "dB") == "0.012 dB" and T.num(0.0006, "dBFS", signed=True) == "+0.001 dBFS"
    assert T.num(-104.27, "dB") == "−104 dB" and T.num(-3.0103, "dB") == "−3.01 dB"     # coarse figures unchanged
    assert T.num(1.23e-5, "°") == "0.000°" and T.num(0.01234, "°") == "0.012°"
    assert T.num(2.5e-5, "ppm/s") == "0.0000 ppm/s" and T.num(-1.23e-5, "ppm") == "0.0000 ppm"
    assert T.num(0.000123, "ppm") == "0.0001 ppm" and T.num(5.00001, "ppm", signed=True) == "+5 ppm"
    assert T.num(1.2e-7, "%") == "0.0000 %"
    assert T.num(0.000398, "V") == "0.000398 V" and T.num(5.86e-12 * 1e9, "ns") == "0.00586 ns"
    assert T.bound("<", -0.00001, "dB") == "< 0.000 dB"
    assert T.num(0.0, "dB") == "0 dB"               # nought itself: a reference or a level as set
    r = MD.Reading(key="tvf", label="Response at 100 Hz", value=-8.72e-7, unit="dB")
    assert r.words() == "0.000 dB"
    assert T.step_for("dB re the 1 kHz tone") == 0.001 and T.step_for("Hz") is None and T.step_for("") is None


# --- to_json leaves arrays out ----------------------------------------------------------------------------------------

def test_to_json_leaves_arrays_out():
    s = MD.spec("sine", 48000)
    cap = MD.Capture(192000, np.zeros(10), np.zeros(10), 0, False, s, "sha256:x",
                     meta={"route": "simulated", "arrivals": np.arange(3), "n": np.int64(4), "x": float("inf")})
    d = cap.to_json()
    json.dumps(d, allow_nan=False)
    assert d["frames"] == 10 and "arrivals" not in d["meta"] and d["meta"]["n"] == 4 and d["meta"]["x"] is None
    fig = MD.LevelFigures(0.5, 0.49, 0.51, -9.03)
    assert MD.LevelFigures.from_json(json.loads(json.dumps(fig.to_json()))) == fig
    assert fig.db()["peakFormulaDb"] == pytest.approx(-6.0206, abs=1e-4)
