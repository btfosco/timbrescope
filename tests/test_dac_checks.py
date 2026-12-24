"""Checks on the measurement itself (dac.meas.checks): K1 to K5 and K8 of [design 10.4], [design 11.2]'s intervals,
[design 7.2]'s two ranges; [design T6] (a DAC harmonic near the analyzer's own, its phase swept through a turn) and
[design T9] (two methods with one notch response), and the readability of [design T19].

The checks are the program's own [design 10.4]. The expected figures are computed here: harmonics and their phases
from the planted cubic and delay (a delay of k samples turns a third harmonic by -3 w k / fs), the notch's response
from its second-order transfer function and its digital form by the bilinear transform (a textbook map), the
intervals by dac.standing's three-times rule [AES17 5.2.11; design 11.2], and the vector and power averages of
[design 7.3] ([Dunn AN-5 p. 80]: a vector average lowers what is not locked to the signal)."""
import dataclasses
import json
import math
import os
import re
import types

import numpy as np
import pytest

from dac import capture as CP
from dac import filters as FL
from dac import meas
from dac import signals
from dac import standing as ST
from dac import thresholds as T
from dac.capture import Characterisation
from dac.clock import coherent as C
from dac.meas import checks as K
from dac import spectra as SP
from dac.model import Capture, MeasInput, Result, spec
from dac.run import analyse_part
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

RATE = 48000
FS = 192000
START_S = 0.1           # after the sharp filter's start transient
MARGIN_S = 0.02         # the resampler's reach either side of the whole periods
FULL_V = 2.0            # the simulated DAC's full-scale sine, volts RMS


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The compiled resampler builds into a temp folder, never under the home folder."""
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _sine(level=-1.0, freq=1000.0, rate=RATE):
    # 1000 Hz at 48 kHz loops in 20015 frames (0.417 s): whole periods in short captures
    return signals.make(spec("sine", rate, level=level, freq=freq))


def _cap(sig, dac, *, fs=FS, periods=3, t0=START_S, seed=1, noise_dbv=-116.0, rng=6, analyzer=None):
    """One capture of a playing simulated DAC; `analyzer` (volts -> volts) stands for the analyzer's own input."""
    n = int((periods * sig.period / sig.spec.rate + MARGIN_S) * fs)
    left, right = capture(dac, fs, t0, n, analyzer_noise_dbv=noise_dbv, seed=seed)
    if analyzer is not None:
        left, right = analyzer(left), analyzer(right)
    return Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                   digest=sig.digest, meta={"plan": {"periods": periods}})


def _played(sig, dac):
    dac.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    return dac


def _part(name, sig, dac, **kw):
    fit = kw.pop("fit", None)
    single = kw.pop("single_clock", False)
    return analyse_part(name, sig, _cap(sig, _played(sig, dac), **kw), fit=fit, single_clock=single)


def _cubic(dbc, peak_v, delay=0):
    """The analyzer's own third harmonic: v + b v(t - delay)^3, b set so that a tone of peak_v makes it dbc under the
    fundamental; its phase against the fundamental is -3 w delay."""
    b = 4.0 * 10.0 ** (dbc / 20.0) / (peak_v * peak_v)

    def f(v):
        d = np.concatenate([np.full(delay, v[0]), v[:len(v) - delay]]) if delay else v
        return v + b * d ** 3
    return f


def _inp(parts, *, analyzer=None, l2=None, record=None, dac=None):
    st = {"dac": {"supply": "the maker's own", "control": "No volume control", **(dac or {})}, "mainsHz": 50.0}
    return MeasInput(parts=dict(parts), settings=st, analyzer=analyzer, l1_dbfs=0.0, l2_v=l2, record=record or {})


def _readable(res: Result):
    """[design T19]: every reading a number, a "<" or ">" bound, or a dash with its reason; no exponent; minus
    signs."""
    assert isinstance(res, Result)
    for r in res.readings:
        w = r.words()
        assert w
        if r.is_dash:
            assert r.reason and r.reason.strip(), r
        else:
            assert math.isfinite(r.value), r
            assert r.bound in (None, "<", ">")
        for text in (w,) + tuple(r.notes) + ((r.standing.text,) if r.standing else ()):
            assert not re.search(r"\de[+-]?\d", text), text              # no exponent notation
            assert not re.search(r"(?<![\w.])-\d", text), text          # a minus sign, never a hyphen
    for c in res.checks:
        assert c.word in ("confirmed", "not shown", "cannot tell", "failed")
        assert c.detail.strip(), c
        assert "passed" not in c.detail.lower()
    assert res.summary
    back = Result.from_json(json.loads(json.dumps(res.to_json(), allow_nan=False)))   # plain JSON, no NaN
    assert [r.words() for r in back.readings] == [r.words() for r in res.readings]


# ---------------------------------------------------------------------------------------------------------------------
# [design T9, 10.4 K5, 8.6]: the time-domain chain and the band sums, with one notch response; the split against the
# raw capture
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def t9_parts():
    out = {}
    for label, kw in (("clean", {}), ("noisy", {"noise_v": 30e-6}),
                      ("distorting", {"a3": 3e-4, "a2": 1e-4, "noise_v": 2e-6})):
        t1 = _part("t1", _sine(-1.0), SimulatedDac(filter="sharp", **kw))
        # the -60 dB tone of a noisy DAC is too weak to time: the session's fit from t1, as the runner does
        t60 = _part("t60", _sine(-60.0), SimulatedDac(filter="sharp", **kw), seed=2, fit=t1.grid.fit)
        out[label] = {"t1": t1, "t60": t60}
    zero = signals.make(spec("zero", RATE))
    out["clean"]["zero"] = _part("zero", zero, SimulatedDac(filter="sharp", noise_v=3e-6), fs=96000, periods=1,
                                 single_clock=True)
    return out


def test_t9_chain_and_band_sums_agree(t9_parts):
    for label, parts in t9_parts.items():
        res = meas.run("checks.k5_chain", _inp(parts, l2=FULL_V))
        _readable(res)
        diffs = [r for r in res.readings if r.key.startswith("k5ChainDiff:")]
        figs = {r.key.split(":")[1] for r in diffs}
        assert {"thdn", "noise", "dynamicRange"} <= figs, (label, figs)
        if "zero" in parts:
            assert "idleNoise" in figs
        for r in diffs:
            assert abs(r.value) <= K.CHAIN_AGREE_DB, (label, r.key, r.channel, r.value)
        assert res.checks and all(c.word == "confirmed" for c in res.checks), (label, res.checks)


def test_t9_chain_matches_the_reported_aes17_figures(t9_parts):
    """The chain against what aes17 reports (the band sums as published), not only against this module's sums."""
    parts = t9_parts["distorting"]
    chain = meas.run("checks.k5_chain", _inp(parts, l2=FULL_V))
    thdn = meas.run("aes17.thdn", _inp(parts, l2=FULL_V))
    dr = meas.run("aes17.dynamic_range", _inp(parts, l2=FULL_V))
    for ch in "LR":
        assert chain.reading("k5Chain:thdn:t1", ch).value == pytest.approx(thdn.reading("thdn", ch).value, abs=0.1)
        assert chain.reading("k5Chain:dynamicRange:t60", ch).value == pytest.approx(
            dr.reading("dynamicRange", ch).value, abs=0.1)
    # a distorting DAC reads a THD+N far over the clean one's, so the agreement is not two floors agreeing
    assert chain.reading("k5Chain:thdn:t1", "L").value > -90.0


# The chain runs on the DAC's grid: at 44.1 and 48 kHz the bilinear map (a textbook transform) bends the notch's
# skirts by about 0.01 dB at Q 1.2 (still a tenth of CHAIN_AGREE_DB), at 192 kHz by under a thousandth.
NOTCH_MATCH_DB = {(44100, 1.2): 0.012, (48000, 1.2): 0.010, (192000, 1.2): 7e-4,
                  (44100, 3.0): 0.0035, (48000, 3.0): 0.003, (192000, 3.0): 3e-4}


@pytest.mark.parametrize("fs,q", sorted(NOTCH_MATCH_DB))
@pytest.mark.parametrize("f0", [997.0, 1000.05])
def test_one_notch_response_in_both_methods(fs, q, f0):
    """The chain's biquad and dac.filters' second-order notch are one response: within NOTCH_MATCH_DB from 20 Hz to
    20 kHz away from the null at each rate the chain runs at, and a null at f0 itself."""
    fs = float(fs)
    (b0, b1, b2), (a1, a2) = K.chain_notch_coeffs(fs, f0, q)
    f = np.concatenate([np.geomspace(20.0, 20000.0, 400), [950.0, 1050.0, 2 * f0, 3 * f0]])
    f = f[np.abs(f - f0) > 1.0]
    z = np.exp(-2j * np.pi * f / fs)
    h = np.abs((b0 + b1 * z + b2 * z * z) / (1.0 + a1 * z + a2 * z * z)) ** 2
    want = FL.notch_response(FL.Notch(f0, q), f)
    err = np.max(np.abs(10 * np.log10(h) - 10 * np.log10(want)))
    assert err < NOTCH_MATCH_DB[(int(fs), q)], err
    f = np.array([20.0, 200.0, 700.0, 950.0, 1050.0, 1500.0, 2000.05, 3000.0, 10000.0, 20000.0])
    z0 = np.exp(-2j * np.pi * f0 / fs)
    assert abs((b0 + b1 * z0 + b2 * z0 * z0) / (1.0 + a1 * z0 + a2 * z0 * z0)) < 1e-9
    # the impulse response run in time is that biquad: its spectrum matches the coefficients' response
    ir = K.chain_notch_ir(fs, f0, q)
    H = np.fft.rfft(ir, 1 << 20)
    k = np.round(f / fs * (1 << 20)).astype(int)
    fk = k * fs / (1 << 20)
    zk = np.exp(-2j * np.pi * fk / fs)
    hk = np.abs((b0 + b1 * zk + b2 * zk * zk) / (1.0 + a1 * zk + a2 * zk * zk))
    assert np.allclose(np.abs(H[k]), hk, rtol=1e-9, atol=1e-12)


def test_chain_band_limit_and_weighting_firs():
    fs = float(FS)
    band = K.chain_band_fir(fs, K.LOW_HZ, 20000.0)
    n = 1 << 21
    H = np.abs(np.fft.rfft(band, n))
    f = np.arange(len(H)) * fs / n
    flat = (f > 100.0) & (f < 19900.0)
    assert np.max(np.abs(20 * np.log10(H[flat]))) < 0.02
    assert np.max(np.abs(20 * np.log10(H[flat & (f > 1000.0)]))) < 0.002
    stop = f > 20100.0
    assert np.max(20 * np.log10(H[stop] + 1e-30)) < -K.CHAIN_STOP_DB + 1.0
    assert 20 * np.log10(H[0] + 1e-30) < -K.CHAIN_LOW_STOP_DB                 # DC, on top of the mean taken off
    assert abs(20 * np.log10(H[np.argmin(np.abs(f - 20.0))])) < 0.1                         # whole at 20 Hz
    w = K.chain_weight_fir(fs, K.WEIGHTING)
    W = np.abs(np.fft.rfft(w, n)) ** 2
    probe = np.array([500.0, 1000.0, 2000.0, 6300.0, 10000.0, 15000.0])
    k = np.round(probe / fs * n).astype(int)
    assert np.max(np.abs(10 * np.log10(W[k]) - FL.weighting_db(K.WEIGHTING, k * fs / n))) < 0.01


def test_chain_catches_a_planted_fault(t9_parts, monkeypatch):
    """A chain whose notch sits 1 % off the tone lets the tone through: the two methods no longer agree."""
    orig = K.chain_notch_ir
    monkeypatch.setattr(K, "chain_notch_ir", lambda fs, f0, q: orig(fs, f0 * 1.01, q))
    res = meas.run("checks.k5_chain", _inp(t9_parts["clean"], l2=FULL_V))
    _readable(res)
    words = {c.name: c.word for c in res.checks}
    assert words["K5 two methods (THD+N, t1)"] == "failed"
    assert abs(res.reading("k5ChainDiff:thdn:t1", "L").value) > 10.0


def test_k5_chain_shares_no_code_with_spectra_or_coherent():
    """[design 10.4 K5]: the two methods share no code, so the chain imports nothing from dac.spectra or
    dac.clock.coherent. Every global the chain's functions reach (followed through this module's own functions) is
    checked."""
    banned = {SP.__name__, C.__name__}
    seen, todo = set(), [K.time_chain]
    while todo:
        fn = todo.pop()
        fn = getattr(fn, "__wrapped__", fn)
        if fn in seen:
            continue
        seen.add(fn)
        codes = [fn.__code__]
        while codes:
            co = codes.pop()
            codes.extend(c for c in co.co_consts if isinstance(c, types.CodeType))
            for name in co.co_names:
                obj = fn.__globals__.get(name)
                if obj is None:
                    continue
                if isinstance(obj, types.ModuleType):
                    assert obj.__name__ not in banned, (fn.__name__, name)
                mod = getattr(obj, "__module__", None)
                assert mod not in banned, (fn.__name__, name, mod)
                if isinstance(obj, (types.FunctionType,)) or hasattr(obj, "__wrapped__"):
                    if getattr(obj, "__module__", None) == K.__name__:
                        todo.append(obj)
    names = {f.__name__ for f in seen}
    assert {"time_chain", "chain_band_fir", "chain_weight_fir", "chain_notch_ir", "_chain_convolve"} <= names


def test_k5_split_agrees_and_catches_a_fault(t9_parts):
    for label, parts in t9_parts.items():
        res = meas.run("checks.k5_split", _inp(parts))
        _readable(res)
        diffs = [r for r in res.readings if r.key.startswith("k5Split:") and not r.is_dash]
        assert {r.key.split(":")[1] for r in diffs} >= {"band", "awayFromTone"}, label
        for r in diffs:
            assert abs(r.value) <= K.SPLIT_AGREE_DB, (label, r.key, r.channel, r.value)
        assert all(c.word == "confirmed" for c in res.checks), (label, res.checks)
    # a raw capture that is not what the grid was made from (0.5 dB louder) fails the check
    p = t9_parts["distorting"]["t1"]
    bad = dataclasses.replace(p, capture=dataclasses.replace(p.capture, left=p.capture.left * 10 ** (0.5 / 20)))
    res = meas.run("checks.k5_split", _inp({"t1": bad}))
    _readable(res)
    assert res.checks[0].word == "failed"
    assert res.reading("k5Split:band:t1", "L").value == pytest.approx(-0.5, abs=0.01)


# ---------------------------------------------------------------------------------------------------------------------
# [design T6, 10.4 K4]: a DAC harmonic near the analyzer's own, its phase stepped through a turn
# ---------------------------------------------------------------------------------------------------------------------

T6_FS = 96000
T6_INJECTED_DBC = -100.0
T6_DAC_OWN_DBC = -106.0      # the DAC's own third harmonic (a3), phase 0 against the fundamental
T6_ANALYZER_DBC = -103.0     # the analyzer's own, delayed so its phase is -112.5 degrees
T6_DELAY = 10                # samples at 96 kHz: -3 x 2 pi x 1000.05 Hz x 10 / 96000 = -112.5 degrees
T6_OTHER_DBC = -90.0


def _known(deg, ratio_db=T6_INJECTED_DBC):
    return signals.make(spec("known-distortion", RATE, level=-1.0, freq=1000.0,
                             params={"h": 3, "ratio_db": ratio_db, "phase_deg": deg, "level_of": "tone",
                                     "other_hz": 2500.0, "other_db": T6_OTHER_DBC}))


def _t6_char():
    """The analyzer as characterised [design 7.6]: its noise on range 6 dBV at 96 kHz and its third harmonic in
    loopback."""
    rows = {"L": {"3": T6_ANALYZER_DBC}, "R": {"3": T6_ANALYZER_DBC}}
    return Characterisation(noise_dbv={"6|96000": {"L": -116.0, "R": -116.0}},
                            harmonics={"6|0": rows, "6|3": rows}).to_json()


@pytest.fixture(scope="module")
def t6_parts():
    amp = _known(0).lines[0].amp
    r_own = 10 ** (T6_DAC_OWN_DBC / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    peak = FULL_V * math.sqrt(2.0) * amp * (1.0 + 3.0 * a3 * amp * amp / 4.0)
    ana = _cubic(T6_ANALYZER_DBC, peak, delay=T6_DELAY)
    parts = {}
    for i, deg in enumerate(range(0, 360, 45)):
        sig = _known(deg)
        parts[f"known:{deg}"] = _part(f"known:{deg}", sig, SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6),
                                      fs=T6_FS, periods=1, seed=10 + i, analyzer=ana)
    phase_a = -3.0 * 2.0 * math.pi * sig.lines[0].freq * T6_DELAY / T6_FS
    return parts, r_own, phase_a


def test_t6_interval_contains_the_truth_at_every_phase(t6_parts):
    parts, r_own, _ = t6_parts
    res = meas.run("checks.k1_analyzer", _inp(parts, analyzer=_t6_char()))
    _readable(res)
    inj = 10 ** (T6_INJECTED_DBC / 20)
    seen_words = set()
    for name in parts:
        deg = float(name.split(":")[1])
        truth = 20 * math.log10(abs(inj * complex(math.cos(math.radians(deg)), math.sin(math.radians(deg))) + r_own))
        for ch in "LR":
            r = res.reading(f"k1H3:{name}", ch)
            assert r is not None and not r.is_dash, (name, ch)
            assert r.interval is not None, (name, ch, r)
            lo, hi = r.interval
            assert lo <= truth <= hi, (name, ch, lo, truth, hi)
            assert r.standing.own_db == pytest.approx(T6_ANALYZER_DBC, abs=1e-6)
            seen_words.add(r.standing.word)
            # [design 11.2]: the interval is dac.standing's own for the reading as read
            read = r.value if r.bound is None else None
            if read is not None:
                assert r.interval == pytest.approx(ST.interval(read, T6_ANALYZER_DBC))
    # the sweep passes both sides of the analyzer's own: intervals over it, "<" bounds at the sum under it
    assert {"interval", "bound"} <= seen_words
    k1 = res.checks[0]
    assert k1.word == "cannot tell"


T6_EQUAL_DBC = -103.0        # the DAC's own third harmonic and the analyzer's, equal in size
# the noise in the harmonic's bin (about -147 dBc) moves a reading, and so an interval's ends, by up to 0.05 dB
T6_NOISE_TOL_DB = 0.1


@pytest.fixture(scope="module")
def t6_equal_parts():
    """[design 11.2]'s case: the DAC's third harmonic as large as the analyzer's, the analyzer's phase stepped through a
    turn (its delay in steps of 4 samples at 96 kHz, -45.0 degrees a step), so at 180 degrees the two cancel. One
    capture of the DAC, the analyzer's own applied to it at each phase."""
    sig = _sine(-1.0)
    amp = sig.lines[0].amp
    r = 10 ** (T6_EQUAL_DBC / 20)
    a3 = 4.0 * r / (amp * amp * (1.0 - 3.0 * r))
    peak = FULL_V * math.sqrt(2.0) * amp
    dac = _played(sig, SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6))
    base = _cap(sig, dac, fs=T6_FS, periods=1, seed=50)
    parts = {}
    for k in range(8):
        ana = _cubic(T6_EQUAL_DBC, peak, delay=4 * k)
        cap = dataclasses.replace(base, left=ana(base.left), right=ana(base.right))
        parts[f"t{k}"] = analyse_part(f"t{k}", sig, cap)
    deg = {f"t{k}": math.degrees(-3.0 * 2.0 * math.pi * sig.lines[0].freq * 4 * k / T6_FS) for k in range(8)}
    return parts, deg


def test_t6_equal_and_opposite_harmonics_never_hide_the_dacs(t6_equal_parts):
    """[design T6, 11.2]: at every phase the stated interval, or the "<" bound, holds the DAC's own -103 dBc; where the
    two cancel the reading falls under the noise, and the bound is the sum of the noise and the analyzer's own (never
    the noise alone), with the analyzer's figure beside it."""
    parts, deg = t6_equal_parts
    res = meas.run("checks.k1_analyzer", _inp(parts, analyzer=_t6_char()))
    _readable(res)
    truth = T6_EQUAL_DBC
    under = []
    for name in parts:
        for ch in "LR":
            r = res.reading(f"k1H3:{name}", ch)
            assert r is not None and not r.is_dash, (name, ch)
            assert r.standing is not None and r.standing.own_db == pytest.approx(T6_ANALYZER_DBC), (name, ch, r)
            assert r.interval is not None, (name, ch, r)
            lo, hi = r.interval
            assert lo - T6_NOISE_TOL_DB <= truth <= hi + T6_NOISE_TOL_DB, (name, deg[name], ch, lo, truth, hi)
            if r.bound == "<":
                assert r.value >= truth, (name, deg[name], ch, r.value)
                assert r.standing.word == "bound"
                assert any("analyzer in loopback" in n for n in r.notes), r.notes
                under.append((name, ch))
    # at 180 degrees the two cancel to under the noise on both channels
    assert abs(deg["t4"] + 180.0) < 0.1 and {("t4", "L"), ("t4", "R")} <= set(under), under
    assert res.checks[0].word == "cannot tell"
    # each figure that falls short is a row of the check's evidence, its standing beside it (never listed in its words)
    assert res.checks[0].figures["standings"]["k1H3:t4|L"] == "bound" and res.checks[0].reasons["k1H3:t4|L"] == "bound"


def test_k1_harmonic_under_the_noise_without_the_analyzers_figure_is_not_judged(t6_equal_parts):
    """Without a characterisation a harmonic under the noise stays a bound at the noise, but it is "not judged" and
    says the analyzer's own is not known: it can't make the check "confirmed"."""
    parts, _ = t6_equal_parts
    res = meas.run("checks.k1_analyzer", _inp({"t4": parts["t4"]}, analyzer=_t6_char()))
    r = res.reading("k1H3:t4", "L")
    assert r.bound == "<" and r.standing.word == "bound"
    no_lb = Characterisation(noise_dbv={"6|96000": {"L": -116.0, "R": -116.0}}).to_json()
    res = meas.run("checks.k1_analyzer", _inp({"t4": parts["t4"]}, analyzer=no_lb))
    _readable(res)
    r = res.reading("k1H3:t4", "L")
    assert r.bound == "<" and r.value < -140.0
    assert r.standing.word == "not judged" and "not known" in r.standing.text
    assert res.checks[0].word == "cannot tell"


def test_k4_circle_centre_is_the_combined_harmonic(t6_parts):
    parts, r_own, phase_a = t6_parts
    res = meas.run("checks.k4_known", _inp(parts, analyzer=_t6_char()))
    _readable(res)
    combined = r_own + 10 ** (T6_ANALYZER_DBC / 20) * complex(math.cos(phase_a), math.sin(phase_a))
    want = 20 * math.log10(abs(combined))
    for ch in "LR":
        centre = res.reading("k4Centre", ch)
        assert centre.bound is None and centre.value == pytest.approx(want, abs=0.5), (ch, centre.value, want)
        # the DAC's own share of the centre, the analyzer's known in size only: its interval holds the DAC's -106 dBc
        own = res.reading("k4DacHarmonic", ch)
        assert own.interval is not None and own.interval[0] <= T6_DAC_OWN_DBC <= own.interval[1], own.interval
        assert res.reading("k4Radius", ch).value == pytest.approx(T6_INJECTED_DBC, abs=0.2)
        assert abs(res.reading("k4RadiusError", ch).value) < 0.2
        # the tone that is no harmonic: the cleaner known answer
        assert res.reading("k4Other", ch).value == pytest.approx(T6_OTHER_DBC, abs=0.1)
    assert [c.word for c in res.checks] == ["confirmed", "confirmed"]
    assert any(s.view == "checks" and len(s.x) == 8 for s in res.series)


def test_k4_catches_a_harmonic_not_as_sent(t6_parts):
    """The parts' descriptions say -94 dBc while -100 was played: the radius disagrees and the check says so."""
    parts, _, _ = t6_parts
    wrong = {n: dataclasses.replace(p, sent=_known(float(n.split(":")[1]), ratio_db=-94.0)) for n, p in parts.items()}
    res = meas.run("checks.k4_known", _inp(wrong))
    _readable(res)
    assert all(c.word == "failed" for c in res.checks)
    assert res.reading("k4RadiusError", "L").value == pytest.approx(-6.0, abs=0.3)
    # without a characterisation the DAC's own share carries no interval: not judged
    assert res.reading("k4DacHarmonic", "L").standing.word == "not judged"
    # two phases are not a circle
    two = dict(list(parts.items())[:2])
    res = meas.run("checks.k4_known", _inp(two))
    _readable(res)
    assert res.reading("k4Centre", "L").is_dash and "phases or more" in res.reading("k4Centre", "L").reason
    assert all(c.word == "cannot tell" for c in res.checks)


def test_fit_circle_is_exact_on_a_circle():
    c, r = complex(3e-6, -2e-6), 1e-5
    pts = [c + r * complex(math.cos(a), math.sin(a)) for a in np.linspace(0, 2 * math.pi, 8, endpoint=False)]
    cc, rr, resid = K.fit_circle(pts)
    assert abs(cc - c) < 1e-9 * r and rr == pytest.approx(r, rel=1e-9) and resid < 1e-9 * r
    with pytest.raises(ValueError):
        K.fit_circle(pts[:2])


# ---------------------------------------------------------------------------------------------------------------------
# [design 10.4 K1] with and without the analyzer's figures
# ---------------------------------------------------------------------------------------------------------------------

def test_k1_verified_far_from_the_analyzer_and_not_judged_without_it(t9_parts):
    parts = t9_parts["distorting"]
    char = Characterisation(noise_dbv={"6|192000": {"L": -120.0, "R": -120.0}},
                            harmonics={"6|0": {c: {str(h): -125.0 for h in range(2, 41)} for c in "LR"},
                                       "6|3": {c: {str(h): -125.0 for h in range(2, 41)} for c in "LR"}}).to_json()
    res = meas.run("checks.k1_analyzer", _inp(parts, analyzer=char, l2=FULL_V))
    _readable(res)
    for ch in "LR":
        h3 = res.reading("k1H3:t1", ch)
        assert h3.standing.word == "verified" and h3.interval is None
        assert h3.standing.own_db == pytest.approx(-125.0)
        assert res.reading("k1Thdn:t1", ch).standing.word == "verified"
        # the residual of the -60 dB tone is the DAC's noise (2 uV, about -114 dBV) against the analyzer's -120 dBV
        # through the same notch: within the three-times margin [AES17 5.2.11]. The analyzer's harmonics are not
        # characterised that far under the range, and they may cancel the DAC's, so no bound is given [design 11.2]
        n = res.reading("k1Noise:t60", ch)
        assert n.standing.word == "limited by the analyzer" and n.bound is None
        dr = res.reading("k1DynamicRange", ch)
        assert dr.standing is not None and dr.standing.own_db is not None
    assert res.checks[0].word == "cannot tell"
    # without a characterisation: every figure "not judged", and the check says why
    bare = meas.run("checks.k1_analyzer", _inp(parts, l2=FULL_V))
    _readable(bare)
    judged = [r for r in bare.readings if r.standing is not None]
    assert judged and all(r.standing.word == "not judged" for r in judged)
    assert bare.checks[0].word == "cannot tell" and "characteris" in bare.checks[0].detail


def test_k1_idle_noise_against_the_shorted_input(t9_parts):
    zero = t9_parts["clean"]["zero"]
    char = Characterisation(noise_dbv={"6|96000": {"L": -150.0, "R": -150.0}}).to_json()
    res = meas.run("checks.k1_analyzer", _inp({"zero": zero}, analyzer=char))
    _readable(res)
    r = res.reading("k1IdleNoise", "L")
    assert r.unit == "dBV CCIR-RMS" and r.standing.word == "verified"
    assert res.checks[0].word == "confirmed"


# ---------------------------------------------------------------------------------------------------------------------
# [design 10.4 K8]: power and vector averages [design 7.3]
# ---------------------------------------------------------------------------------------------------------------------

def test_k8_passes_an_ordinary_harmonic(t9_parts):
    res = meas.run("checks.k8_averages", _inp({"t1": t9_parts["distorting"]["t1"]}))
    _readable(res)
    for ch in "LR":
        p, v = res.reading("k8Power:h3:t1", ch), res.reading("k8Vector:h3:t1", ch)
        assert p.bound is None and v.bound is None
        assert p.value == pytest.approx(v.value, abs=K.AVERAGES_AGREE_DB)
    assert res.checks[0].word == "confirmed"


def test_k8_flags_a_line_not_locked_to_the_signal():
    """A line on the analyzer's side 0.8 Hz from the third harmonic: one bin of the three-period record away, so the
    vector average of the periods cancels it, while the power average's lobe holds it."""
    sig = _sine(-1.0)
    dac = SimulatedDac(filter="sharp", noise_v=1e-6)
    period_s = sig.period / RATE
    f_line = 3.0 * sig.lines[0].freq + 1.0 / (3.0 * period_s)

    def plant(v):
        t = np.arange(len(v)) / FS
        return v + 2.5 * 10 ** (-100 / 20) * np.cos(2 * np.pi * f_line * t + 0.3)
    part = _part("t1", sig, dac, analyzer=plant)
    res = meas.run("checks.k8_averages", _inp({"t1": part}))
    _readable(res)
    assert res.checks[0].word == "failed"
    assert "not locked" in res.checks[0].detail
    p, v = res.reading("k8Power:h3:t1", "L"), res.reading("k8Vector:h3:t1", "L")
    planted_dbc = -100.0 - 20 * math.log10(FULL_V * math.sqrt(2) * sig.lines[0].amp / 2.5)
    assert p.bound is None and p.value == pytest.approx(planted_dbc, abs=1.0)
    assert v.bound == "<" and v.value < p.value - 10.0


def _plant_in_vector_average(monkeypatch, part, rel_amp):
    """A line at three times the tone, locked to the signal, added to the period average alone (the vector average),
    rel_amp times the tone's amplitude: what the power average of the same record never holds."""
    tone = K._tone(part, "L")
    f3, fs = 3.0 * float(tone.line.freq), float(part.grid.fs)
    orig = C.period_average

    def planted(x, period):
        avg = np.array(orig(x, period), dtype=float)
        return avg + rel_amp * tone.amp_v * np.cos(2 * np.pi * f3 * np.arange(len(avg)) / fs + 0.4)
    monkeypatch.setattr(C, "period_average", planted)


def test_k8_flags_a_line_locked_in_the_vector_average_only(t9_parts, monkeypatch):
    """End to end: a line in the vector average 10 dB and more over what the power average's floor allows, and absent
    from the power average, is "vector only" and fails the check."""
    part = t9_parts["clean"]["t1"]
    _plant_in_vector_average(monkeypatch, part, 10 ** (-100 / 20))
    res = meas.run("checks.k8_averages", _inp({"t1": part}))
    _readable(res)
    assert res.checks[0].word == "failed"
    assert "harmonic 3: " + K.VERDICT_WORDS["vector only"] in res.checks[0].detail
    assert res.checks[0].figures["flagged"]
    for ch in "LR":
        v, p = res.reading("k8Vector:h3:t1", ch), res.reading("k8Power:h3:t1", ch)
        assert v.bound is None and v.value == pytest.approx(-100.0, abs=0.5), v
        assert p.bound == "<" and p.value < v.value - 10.0, p
        assert K.VERDICT_WORDS["vector only"] in v.notes


def test_k8_a_line_only_the_vector_average_reaches_is_said_to_be_unconfirmed(t9_parts, monkeypatch):
    """A line the vector average shows under the power average's floor ("deeper", [design 7.3]) is not flagged, but its
    reading and the check's detail say the power average could not confirm it."""
    part = t9_parts["noisy"]["t1"]
    row = next(r for r in K._k8_part(part, "L", _inp({"t1": part})) if r["h"] == 3)
    seen = 10 ** (K.SEEN_OVER_NOISE_DB / 10)
    assert row["vectorNoise"] * seen < row["powerNoise"] * seen      # the vector average reaches lower here
    # a line between the two floors, in power terms: half-way between them in decibels
    target = math.sqrt(row["vectorNoise"] * row["powerNoise"]) * seen
    # the line's power in the vector average's terms, from a probe far over the noise there (power goes as amplitude^2)
    _plant_in_vector_average(monkeypatch, part, 1e-4)
    probe = next(r for r in K._k8_part(part, "L", _inp({"t1": part})) if r["h"] == 3)["vector"]
    monkeypatch.undo()
    _plant_in_vector_average(monkeypatch, part, 1e-4 * math.sqrt(target / probe))
    res = meas.run("checks.k8_averages", _inp({"t1": part}))
    _readable(res)
    v = res.reading("k8Vector:h3:t1", "L")
    assert v.bound is None and K.VERDICT_WORDS["deeper"] in v.notes
    assert "could not confirm" in K.VERDICT_WORDS["deeper"]
    assert "L, harmonic 3: " + K.VERDICT_WORDS["deeper"] in res.checks[0].detail
    assert res.checks[0].word != "failed"


def test_averages_verdict_both_ways():
    n = 1e-16
    assert K.averages_verdict(1e-12, n, 1.05e-12, n * 1e-3) == "agree"
    assert K.averages_verdict(1e-12, n, 1e-14, n * 1e-3) == "power only"
    assert K.averages_verdict(1e-14, n, 1e-12, n * 1e-3) == "vector only"       # locked in the vector average only
    assert K.averages_verdict(1e-17, n, 1e-12, n * 1e-3) == "vector only"
    assert K.averages_verdict(1e-17, 1e-11, 1e-12, n * 1e-3) == "deeper"       # under the power average's floor
    assert K.averages_verdict(1e-17, n, 1e-19, n * 1e-3) == "neither"


# ---------------------------------------------------------------------------------------------------------------------
# [design 10.4 K2]: two ranges [design 7.2]
# ---------------------------------------------------------------------------------------------------------------------

K2_FS = 96000


def _two_range_part(dac, sig, *, first=None, up=None, again_volume_db=None, rng=6, up_rng=12, seed=20):
    _played(sig, dac)
    c1 = _cap(sig, dac, fs=K2_FS, periods=2, t0=START_S, seed=seed, rng=rng, analyzer=first)
    cu = _cap(sig, dac, fs=K2_FS, periods=2, t0=START_S + 1.0, seed=seed + 1, rng=up_rng, analyzer=up)
    if again_volume_db is not None:
        dac.volume_db = again_volume_db
    ca = _cap(sig, dac, fs=K2_FS, periods=2, t0=START_S + 2.0, seed=seed + 2, rng=rng, analyzer=first)
    return analyse_part("t1", sig, c1, up=cu, again=ca)


@pytest.fixture(scope="module")
def k2_parts():
    sig = _sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    peak = FULL_V * math.sqrt(2.0) * amp
    same = _two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)
    # the analyzer's own third harmonic on the first range only (it changes with range), 7 dB under the DAC's
    differs = _two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig,
                              first=_cubic(-107.0, peak, delay=7), again_volume_db=0.1, seed=30)
    return same, differs


def test_k2_constant_dac_harmonic_is_the_same_on_both_ranges(k2_parts):
    same, _ = k2_parts
    res = meas.run("checks.k2_ranges", _inp({"t1": same}))
    _readable(res)
    for ch in "LR":
        d = res.reading("k2Diff:h3:t1", ch)
        assert d.bound == "<" and d.value < -120.0, (ch, d)
        assert any("not the analyzer's share" in n for n in d.notes)
        assert any(n == CP.TWO_RANGES_LIMIT_WORDS for n in d.notes)        # what the two readings can't see
        h = res.reading("k2Harmonic:h3:t1", ch)
        assert h.value == pytest.approx(-100.0, abs=0.1) and h.standing is None
        again = res.reading("k2Again:t1", ch)
        assert abs(again.value) < T.REREAD_LEVEL_TOL_DB
    # [design 7.2 items 2 and 4]: the difference alone is not the analyzer's share, so without the analyzer in
    # loopback nothing clears; with it known far under, confirmed
    assert res.checks[0].word == "cannot tell"
    rows = {c: {"3": -150.0} for c in "LR"}
    char = Characterisation(harmonics={"6|0": rows, "6|60": rows}).to_json()
    res = meas.run("checks.k2_ranges", _inp({"t1": same}, analyzer=char))
    assert res.checks[0].word == "confirmed"
    assert "share" not in res.checks[0].detail


def test_k2_an_analyzer_term_that_changes_with_range_is_a_difference(k2_parts):
    _, differs = k2_parts
    res = meas.run("checks.k2_ranges", _inp({"t1": differs}))
    _readable(res)
    for ch in "LR":
        d = res.reading("k2Diff:h3:t1", ch)
        assert d.bound is None and d.value == pytest.approx(-107.0, abs=0.5), (ch, d.value)
        h = res.reading("k2Harmonic:h3:t1", ch)
        # within the three-times margin of the difference: limited by the analyzer ([design 7.2] item 4)
        assert h.standing is not None and h.standing.word == "limited by the analyzer"
        assert h.standing.own_db == pytest.approx(d.value, abs=1e-9)
        # the first range read again after a 0.1 dB step of the DAC's volume: the DAC moved between captures
        again = res.reading("k2Again:t1", ch)
        assert again.value == pytest.approx(0.1, abs=0.01)
        assert any("moved between captures" in n for n in d.notes)
    assert res.checks[0].word == "cannot tell"
    assert "moved between captures" in res.checks[0].detail and "limited by the analyzer" in res.checks[0].detail


def test_k2_attenuator_range_is_a_weaker_check(k2_parts):
    same, _ = k2_parts
    hi = dataclasses.replace(same, capture=dataclasses.replace(same.capture, input_range=18),
                             up=dataclasses.replace(same.up, capture=dataclasses.replace(same.up.capture,
                                                                                          input_range=24)))
    res = meas.run("checks.k2_ranges", _inp({"t1": hi}))
    _readable(res)
    d = res.reading("k2Diff:h3:t1", "L")
    assert CP.UP_ATTENUATOR_WORDS in d.notes
    assert CP.UP_ATTENUATOR_WORDS in res.checks[0].detail


def test_k2_below_200_hz_weighs_the_range_up():
    sig = _sine(-1.0, freq=100.0)
    part = _two_range_part(SimulatedDac(filter="sharp", a2=2e-5, noise_v=1e-6), sig, seed=40)
    res = meas.run("checks.k2_ranges", _inp({"t1": part}))
    _readable(res)
    d = res.reading("k2Diff:h2:t1", "L")
    assert K.LOW_FREQ_WORDS in d.notes
    assert K.LOW_FREQ_WORDS in res.checks[0].detail          # and in the part's check, not only each reading


def test_k2_harmonic_close_over_an_unseen_difference_is_not_confirmed():
    """[design 7.2] items 2 and 4: a harmonic of -121 dBc in noise (30 uV): the difference between ranges is under its
    noise and printed as a "<" bound some -125 dBc. The harmonic is only a few dB over that bound, so it is limited by
    the analyzer as far as the two ranges can tell, and the check can't say it stands the three-times margin clear."""
    sig = _sine(-1.0)
    amp = sig.lines[0].amp
    r = 10 ** (-121 / 20)
    a3 = 4.0 * r / (amp * amp * (1.0 - 3.0 * r))
    part = _two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=30e-6), sig, seed=60)
    res = meas.run("checks.k2_ranges", _inp({"t1": part}))
    _readable(res)
    for ch in "LR":
        d = res.reading("k2Diff:h3:t1", ch)
        h = res.reading("k2Harmonic:h3:t1", ch)
        assert d.bound == "<", (ch, d)
        assert h.bound is None and h.value == pytest.approx(-121.0, abs=2.0), (ch, h)   # noise in its bin about -134 dBc
        assert h.value - d.value < T.THREE_TIMES_DB, (ch, h.value, d.value)
        assert h.standing is not None and h.standing.word == "limited by the analyzer", (ch, h)
        assert h.standing.own_db == pytest.approx(d.value, abs=1e-9)
        assert "under its noise" in h.standing.text
    assert res.checks[0].word == "cannot tell"
    assert "or more over" not in res.checks[0].detail


def test_k2_with_a_loopback_figure(k2_parts):
    same, _ = k2_parts
    rows = {c: {"3": -95.0} for c in "LR"}
    char = Characterisation(harmonics={"6|0": rows, "6|3": rows}).to_json()
    res = meas.run("checks.k2_ranges", _inp({"t1": same}, analyzer=char))
    _readable(res)
    h = res.reading("k2Harmonic:h3:t1", "L")
    # -100 dBc is under the analyzer's -95 dBc in loopback: limited by the analyzer ([design 7.2] item 4)
    assert h.standing.word == "limited by the analyzer" and h.standing.own_db == pytest.approx(-95.0)
    d = res.reading("k2Diff:h3:t1", "L")
    assert any("analyzer in loopback" in n and "starting value" in n for n in d.notes)


# ---------------------------------------------------------------------------------------------------------------------
# [design 10.4 K3]: with and without a low-pass (arithmetic on two synthetic results)
# ---------------------------------------------------------------------------------------------------------------------

LP_RESPONSE = {"20": 0.0, "1000": -0.01, "3000": -0.05, "10000": -0.3, "20000": -1.0, "100000": -20.0}
# [design 13.2] fixed vectors whose answers come from arithmetic done another way, not from the code under test:
# the gains at 1 and 3 kHz are points of the response itself; the mean power gain over 20 Hz to 20 kHz is the closed
# form of the integral of 10^(g/10) with g straight in log f between points (on each piece p1 (f/f1)^k, so the
# integral is p1 (f2^(k+1) - f1^(k+1)) / ((k+1) f1^k)), over the band's width: -0.4077977 dB. The code averages
# 2001 points, which lies within 1e-4 dB of it.
LP_G1K, LP_G3K, LP_BAND = -0.01, -0.05, -0.4077977
LP_TOL = 1e-4


def _lp_record(thdn_with=None):
    band, g1k, g3k = LP_BAND, LP_G1K, LP_G3K
    without = [{"key": "thdn", "label": "THD+N", "value": -100.0, "unit": "dB", "channel": "L",
                "band": [20.0, 20000.0], "refHz": 1000.0},
               {"key": "h3", "label": "Harmonic 3", "value": -110.0, "unit": "dBc", "channel": "L", "hz": 3000.0,
                "refHz": 1000.0},
               {"key": "level", "label": "Level", "value": 5.0, "unit": "dBV", "channel": "L", "hz": 1000.0},
               {"key": "dr", "label": "Dynamic range", "value": 115.0, "unit": "dB CCIR-RMS", "channel": "L",
                "band": [20.0, 20000.0], "largerIsBetter": True}]
    # what the same DAC reads through the filter, out-of-band energy upsetting nothing
    with_ = [dict(without[0], value=-100.0 + band - g1k if thdn_with is None else thdn_with),
             dict(without[1], value=-110.0 + g3k - g1k),
             dict(without[2], value=5.0 + g1k),
             dict(without[3], value=115.0 - band),
             {"key": "h5", "value": -120.0, "unit": "dBc", "channel": "L", "hz": 200000.0, "refHz": 1000.0}]
    return {"lowpass": {"filter": "a two-pole RC low-pass", "responseDb": LP_RESPONSE, "without": without,
                        "with": with_}}


def test_k3_lowpass_on_two_synthetic_results():
    res = meas.run("checks.k3_lowpass", _inp({}, record=_lp_record()))
    _readable(res)
    for key in ("thdn", "h3", "level", "dr"):
        r = res.reading(f"k3:{key}", "L")
        assert r is not None and not r.is_dash and abs(r.value) < LP_TOL, (key, r)
    # a figure whose frequency the response does not reach is a dash with its reason, not a guess
    h5 = res.reading("k3:h5", "L")
    assert h5.is_dash and "not read without" in h5.reason
    assert res.checks[0].word == "cannot tell"           # h5 had nothing to compare with
    # the same with the stray figure taken out: confirmed
    rec = _lp_record()
    rec["lowpass"]["with"] = rec["lowpass"]["with"][:4]
    res = meas.run("checks.k3_lowpass", _inp({}, record=rec))
    assert res.checks[0].word == "confirmed"
    # out-of-band energy upsetting the input: THD+N 3 dB better through the filter than its response accounts for
    upset = _lp_record(thdn_with=-103.0 + LP_BAND - LP_G1K)
    upset["lowpass"]["with"] = upset["lowpass"]["with"][:4]
    res = meas.run("checks.k3_lowpass", _inp({}, record=upset))
    _readable(res)
    assert res.checks[0].word == "failed"
    assert res.reading("k3:thdn", "L").value == pytest.approx(-3.0, abs=LP_TOL)


def test_k3_a_flat_6_db_pad_takes_6_db_off_a_band_level():
    """[design 10.4 K3; design 13.2]: a filter flat at -6 dB over everything. A band level of -100 dBV without it reads
    -106 dBV through it, a 1 kHz level 5 dBV reads -1 dBV, a dynamic range of 115 dB reads 121 dB, and a THD+N
    against 1 kHz is unmoved: each, the response taken off, agrees exactly with the figure read without it. A
    correction that left out the filter's gain over the band would leave the band figures 6 dB apart."""
    flat = {"20": -6.0, "100000": -6.0}
    without = [{"key": "noise", "label": "Noise", "value": -100.0, "unit": "dBV", "channel": "L",
                "band": [20.0, 20000.0]},
               {"key": "level", "label": "Level", "value": 5.0, "unit": "dBV", "channel": "L", "hz": 1000.0},
               {"key": "dr", "label": "Dynamic range", "value": 115.0, "unit": "dB CCIR-RMS", "channel": "L",
                "band": [20.0, 20000.0], "largerIsBetter": True},
               {"key": "thdn", "label": "THD+N", "value": -100.0, "unit": "dB", "channel": "L",
                "band": [20.0, 20000.0], "refHz": 1000.0}]
    with_ = [dict(without[0], value=-106.0), dict(without[1], value=-1.0), dict(without[2], value=121.0),
             dict(without[3], value=-100.0)]
    rec = {"lowpass": {"filter": "a 6 dB pad", "responseDb": flat, "without": without, "with": with_}}
    res = meas.run("checks.k3_lowpass", _inp({}, record=rec))
    _readable(res)
    for key in ("noise", "level", "dr", "thdn"):
        r = res.reading(f"k3:{key}", "L")
        assert r is not None and not r.is_dash and abs(r.value) < 1e-9, (key, r)
    assert res.checks[0].word == "confirmed"
    # the band level read 3 dB lower through the pad than the pad accounts for: -3 dB, failed
    rec["lowpass"]["with"] = [dict(without[0], value=-109.0)] + with_[1:]
    res = meas.run("checks.k3_lowpass", _inp({}, record=rec))
    assert res.checks[0].word == "failed"
    assert res.reading("k3:noise", "L").value == pytest.approx(-3.0, abs=1e-9)


def test_k3_a_thdn_made_of_one_harmonic_takes_the_gain_at_that_harmonic():
    """[design 10.4 K3]: a THD+N whose residual is the third harmonic alone loses the filter's gain at 3 kHz (-0.05 dB),
    not its mean over the band (-0.41 dB). With the line list given, the correction follows it; without one, the
    residual is taken as white and the words say so."""
    resp = K._response(LP_RESPONSE)
    g1k, g3k = LP_G1K, LP_G3K
    without = {"key": "thdn", "label": "THD+N", "value": -100.0, "unit": "dB", "channel": "L",
               "band": [20.0, 20000.0], "refHz": 1000.0, "lines": [[3000.0, -100.0]]}
    with_ = dict(without, value=-100.0 + g3k - g1k)
    with_.pop("lines")
    rec = {"lowpass": {"filter": "a two-pole RC low-pass", "responseDb": LP_RESPONSE, "without": [without],
                       "with": [with_]}}
    res = meas.run("checks.k3_lowpass", _inp({}, record=rec))
    _readable(res)
    r = res.reading("k3:thdn", "L")
    assert abs(r.value) < 1e-9, r.value
    assert any("lines" in n and "100 %" in n for n in r.notes), r.notes
    # the lines carried by the figure read through the filter instead: the same answer
    rec2 = {"lowpass": dict(rec["lowpass"], without=[dict(without, lines=None)],
                            **{"with": [dict(with_, lines={"3000": -100.0 + g3k - g1k})]})}
    assert abs(meas.run("checks.k3_lowpass", _inp({}, record=rec2)).reading("k3:thdn", "L").value) < 1e-9
    # half the residual at 3 kHz, half white: the correction lies between the two
    half = dict(without, lines=[[3000.0, -103.0103]])
    corr, how = K._k3_correction(dict(with_), resp, half)
    want = 10 * math.log10(0.5 * 10 ** (g3k / 10) + 0.5 * 10 ** (LP_BAND / 10)) - g1k     # -0.2152152 dB
    assert corr == pytest.approx(want, abs=1e-4) and "white" in how
    # no lines: the band's mean gain, the residual taken as white, said so
    corr, how = K._k3_correction(dict(with_), resp, dict(without, lines=None))
    assert corr == pytest.approx(LP_BAND - g1k, abs=LP_TOL) and "taken as white" in how


def test_k3_without_a_fixture_is_a_dash():
    res = meas.run("checks.k3_lowpass", _inp({}))
    _readable(res)
    assert res.readings[0].is_dash and "fixture" in res.readings[0].reason
    bad = meas.run("checks.k3_lowpass", _inp({}, record={"lowpass": {"responseDb": {"1000": 0.0}}}))
    _readable(bad)
    assert bad.readings[0].is_dash and "two points" in bad.readings[0].reason


# ---------------------------------------------------------------------------------------------------------------------
# [design T6, T3]: the figure read is the figure sent at each clock offset; the split's frequency map by the clock's
# ratio
# ---------------------------------------------------------------------------------------------------------------------

OFFSETS_PPM = (1000.0, -137.3)      # [design T3]'s largest offset and one that is not round


@pytest.mark.parametrize("ppm", OFFSETS_PPM)
def test_t6_t9_at_clock_offsets(ppm):
    fs = 96000
    t1 = _part("t1", _sine(-1.0), SimulatedDac(filter="sharp", ppm=ppm, a3=3e-4, noise_v=30e-6), fs=fs, seed=70)
    # the split reads the raw capture at the DAC's frequencies times the clock's ratio: the raw tone lies there
    raw, ratio = K._raw_span(t1, "L")
    assert ratio == pytest.approx(1.0 + ppm * 1e-6, abs=2e-7)
    f0 = float(K._tone(t1, "L").line.freq)
    t = np.arange(len(raw)) / fs
    xw = raw * np.hanning(len(raw))
    grid = f0 + np.linspace(-1.5, 1.5, 601)                     # 5 mHz steps over the two candidates
    mags = [abs(np.dot(xw, np.exp(-2j * np.pi * f * t))) for f in grid]
    peak = float(grid[int(np.argmax(mags))])
    assert abs(peak - f0 * ratio) < 0.02, (peak, f0 * ratio, f0 / ratio)     # not at f0 / ratio, 2 ppm x f0 away
    for proc, tol in (("checks.k5_split", K.SPLIT_AGREE_DB), ("checks.k5_chain", K.CHAIN_AGREE_DB)):
        res = meas.run(proc, _inp({"t1": t1}, l2=FULL_V))
        _readable(res)
        diffs = [r for r in res.readings if not r.is_dash and (r.key.startswith("k5Split:")
                                                                 or r.key.startswith("k5ChainDiff:"))]
        assert diffs, proc
        assert all(abs(r.value) <= tol for r in diffs), (proc, [(r.key, r.channel, r.value) for r in diffs])
        assert res.checks and all(c.word == "confirmed" for c in res.checks), (proc, res.checks)
    # [design 10.4 K4]: four phases of the injected harmonic; the radius is the harmonic as sent, the other tone as sent
    parts = {}
    for i, deg in enumerate(range(0, 360, 90)):
        parts[f"known:{deg}"] = _part(f"known:{deg}", _known(deg), SimulatedDac(filter="sharp", ppm=ppm, noise_v=1e-6),
                                      fs=T6_FS, periods=1, seed=80 + i)
    res = meas.run("checks.k4_known", _inp(parts))
    _readable(res)
    for ch in "LR":
        assert res.reading("k4Radius", ch).value == pytest.approx(T6_INJECTED_DBC, abs=0.2)
        assert res.reading("k4Other", ch).value == pytest.approx(T6_OTHER_DBC, abs=0.1)
    assert [c.word for c in res.checks] == ["confirmed", "confirmed"]


# ---------------------------------------------------------------------------------------------------------------------
# Every procedure through dac.meas.run, with nothing measured and with a part that never reached the grid
# ---------------------------------------------------------------------------------------------------------------------

PROCEDURES = ("k1_analyzer", "k2_ranges", "k3_lowpass", "k4_known", "k5_chain", "k5_split", "k8_averages")


def test_every_procedure_runs_through_meas_run_with_nothing_measured():
    for name in PROCEDURES:
        assert meas.get(f"checks.{name}") is getattr(K, name)
        res = meas.run(f"checks.{name}", _inp({}))
        _readable(res)
        assert res.procedure == f"checks.{name}"
        assert res.readings and all(r.is_dash for r in res.readings), name
        assert all(r.reason for r in res.readings)


def test_a_part_without_a_grid_gives_dashes_with_the_runners_reasons():
    sig = _sine(-1.0)
    dac = _played(sig, SimulatedDac(filter="sharp"))
    # noise alone where a tone was expected: the runner can't time the clock, and says why
    cap = _cap(sig, dac, fs=48000, periods=1)
    cap = dataclasses.replace(cap, left=np.random.default_rng(1).normal(0, 1e-6, len(cap.left)),
                              right=np.random.default_rng(2).normal(0, 1e-6, len(cap.right)), meta={})
    part = analyse_part("t1", sig, cap)
    assert part.grid is None
    for name in ("k1_analyzer", "k5_chain", "k5_split", "k8_averages"):
        res = meas.run(f"checks.{name}", _inp({"t1": part}))
        _readable(res)
        dashes = [r for r in res.readings if r.is_dash]
        assert dashes, name
        assert all(K.NOT_ON_GRID in r.reason for r in dashes), (name, [r.reason for r in dashes])
