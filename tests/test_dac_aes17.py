"""AES17's tone measurements, the maximum levels and the volume-control rule (dac.meas.aes17): [design T5], the first
half of [design T6], polarity of [design T1], and the rules of naming, standing and readability [design 9.1, 9.3,
10.1, 11; design 0, rule 3]. Each test names the AES17-2020 clause it holds the program to.

Where the expected numbers come from: the dynamic ranges of a perfect 16-bit DAC are [design Appendix B]'s, read
through dac.checkvalues.B, by the method of [AES17 6.4.1]; the weighted white noise is [design Appendix B; design
T20]. Every other expected figure, except the 16-bit stimulus's dither in the idle-noise test (a consistency check
against the program's own dither model, said so there), is computed here, independently of dac.meas and dac.filters,
from what was planted
(a cubic coefficient's harmonic, a leak, a gain, a delay) and, where a filter acts on it, from that filter's transfer
function written out in this file."""
import math
import os
import re

import numpy as np
import pytest

from dac import meas
from dac import signals
from dac import thresholds as T
from dac.capture import Characterisation
from dac.checkvalues import B
from dac.clock import coherent as C
from dac.clock import fit as F
from dac.clock import resample as RS
from dac.errors import Refused
from dac.levels import compression_db
from dac.meas import aes17 as A
from dac.model import Capture, MeasInput, Part, Reading, Result, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from dac.sim.faults import FaultyFeed, fault
from conftest import run_native_dir  # noqa: E402

START_S = 0.1           # the capture starts after the sharp filter's start transient has died away
MARGIN_S = 0.02         # beyond the whole periods: the resampler's reach either side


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


def _part(name, sig, dac, *, fs=48000, periods=1, faults=(), noise_dbv=-116.0, rng=18, use_fit=True,
          swap=False, gain_left_db=0.0, delay_right=0, seed=1):
    """One signal played on a simulated DAC and captured, brought onto the DAC's grid and split [design 8.1 to 8.3]:
    what dac.run.analyse_part makes, built here from the clock fit, the resampler and the split. swap, gain_left_db and
    delay_right stand for the analyzer: its inputs swapped (the cable swap of [design 7.5]), its left input's gain and
    its right input's delay in capture frames."""
    rate = sig.spec.rate
    frames, lines, play_rate = sig.frames, lines_of(sig), rate
    if faults:
        feed = FaultyFeed(sig.frames, list(faults), bits=sig.spec.bits, rate=rate)
        frames, lines, play_rate = feed.frames, feed.lines(lines_of(sig)), feed.rate
    dac.play(rate=play_rate, bits=sig.spec.bits, frames=frames, lines=lines, start_s=0.0)
    n = int((periods * sig.period / rate + MARGIN_S) * fs)
    left, right = capture(dac, fs, START_S, n + delay_right, analyzer_noise_dbv=noise_dbv, seed=seed)
    if swap:
        left, right = right, left
    left = left[delay_right:] * 10.0 ** (gain_left_db / 20.0)
    right = right[:n]
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest)
    try:
        fit = F.fit(left, right, fs, rate, sig.lines) if use_fit else F.unity(fs, rate)
    except Refused:
        fit = F.unity(fs, rate)
    grid = RS.to_grid(cap, fit, sig.period, rate, periods=periods, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=grid, split=C.split(grid, sig))


def _notch_power(f, f0, q=T.AES17_NOTCH_Q):
    """The second-order notch's power gain written out here from its transfer function, H(s) = (s^2 + w0^2) /
    (s^2 + s w0 / Q + w0^2) at s = j 2 pi f, apart from dac.filters, so a truth made with it can catch a fault there.
    [AES17 5.2.8] sets only the Q (1.2 to 3, from the -3 dB points), which this form meets exactly; the second-order
    shape at Q 3 is the program's choice [design Decision 8; design 10.1]."""
    s = 2j * np.pi * np.asarray(f, dtype=float)
    w0 = 2.0 * np.pi * f0
    return np.abs((s * s + w0 * w0) / (s * s + s * w0 / q + w0 * w0)) ** 2


def _char(**kw):
    """The analyzer's figures as the app holds them: Characterisation(...).to_json()."""
    return Characterisation(**kw).to_json()


def _sine(rate=48000, level=-20.0, freq=997.0, bits=24, **kw):
    return signals.make(spec("sine", rate, bits=bits, level=level, freq=freq, **kw))


# [AES17 4.1, 4.4, 4.5] stated and met, so that nothing departs by them unless a test says otherwise
STATED = {"temperatureC": 23.0, "warmupMin": 5.0, "emphasis": "No emphasis control"}


def _inp(parts, *, dac=None, analyzer=None, l1=0.0, l2=None, record=None):
    st = {"dac": {"supply": "the maker's own", "control": "No volume control", **STATED, **(dac or {})},
          "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
    return MeasInput(parts=dict(parts), settings=st, analyzer=analyzer, l1_dbfs=l1, l2_v=l2, record=record or {})


def _readable(res: Result):
    """[design T19]: every reading a number, a "<" or ">" bound, or a dash with its reason; words never print a
    hyphen as a minus or an exponent. A figure named "AES17" carries no departure [design 0, rule 3]."""
    assert isinstance(res, Result)
    for r in res.readings:
        w = r.words()
        assert w
        if r.is_dash:
            assert r.reason and r.reason.strip(), r
        else:
            assert math.isfinite(r.value), r
            assert r.bound in (None, "<", ">")
        assert "e+" not in w and "e-" not in w, w
        if r.named.startswith("AES17"):
            assert not r.departures, r


# ---------------------------------------------------------------------------------------------------------------------
# [design T5]: a perfect 16-bit DAC, [design Appendix B]'s dynamic range figures [AES17 6.4.1, 5.2.7, 5.2.8]
# ---------------------------------------------------------------------------------------------------------------------

T5_PERIODS = 6          # six one-second passes of fresh dither on each channel: about ±0.02 dB of scatter


@pytest.mark.parametrize("rate", [44100, 48000])
def test_t5_dynamic_range_of_a_perfect_16_bit_dac(rate):
    sig = _sine(rate, level=-60.0, bits=16)
    dac = SimulatedDac(filter="sharp", full_scale_v=2.0, noise_v=0.0, ppm=0.0)
    part = _part("t60", sig, dac, fs=192000, periods=T5_PERIODS, noise_dbv=None, use_fit=False)
    want = B["dr16"][rate]

    def both(res, key):
        # the two channels carry independent dither: their noise powers averaged
        vals = [res.reading(key, ch).value for ch in "LR"]
        return -10.0 * math.log10(np.mean([10.0 ** (-v / 10.0) for v in vals]))

    for q, k in ((1.2, "ccir_q1.2"), (1.41, "ccir_q1.41"), (3.0, "ccir_q3")):
        res = meas.run("aes17.dynamic_range", _inp({"t60": part}, dac={"notchQ": q}, l2=2.0))
        _readable(res)
        assert both(res, "dynamicRange") == pytest.approx(want[k], abs=0.05), (q, both(res, "dynamicRange"))
        r = res.reading("dynamicRange", "L")
        assert r.unit == "dB CCIR-RMS"
        assert f"notch Q {q:g}, second-order" in r.notes, r.notes
        assert "detector RMS" in r.notes
    assert both(res, "dynamicRangeNoNotch") == pytest.approx(want["ccir_none"], abs=0.05)
    assert both(res, "dynamicRangeUnweighted") == pytest.approx(want["unweighted"], abs=0.05)
    # no characterisation: not judged, so the margin of [AES17 5.2.11] is not shown and the figure is not named AES17
    r = res.reading("dynamicRange", "L")
    assert r.standing.word == "not judged"
    assert not r.named.startswith("AES17") and any("5.2.11" in d for d in r.departures)


# ---------------------------------------------------------------------------------------------------------------------
# [design T6], first half: the figure read is the figure sent, at each clock offset
# ---------------------------------------------------------------------------------------------------------------------

def _a3_for(dbc, amp):
    """The cubic coefficient giving a third harmonic dbc under the fundamental for a tone of peak `amp` (fraction of
    full scale): y = x + a3 x^3 makes a3 amp^3 / 4 at 3f and amp + 3 a3 amp^3 / 4 at f, by cos^3 t = (3 cos t +
    cos 3t) / 4. Computed here, so the truth owes nothing to the code under test."""
    r = 10.0 ** (dbc / 20.0)
    return 4.0 * r / (amp * amp * (1.0 - 3.0 * r))


def _h3_truth(a3, amp):
    return 20.0 * math.log10(abs(a3) * amp ** 3 / 4.0 / (amp + 3.0 * a3 * amp ** 3 / 4.0))


@pytest.fixture(scope="module")
def t6_parts():
    sig = _sine(48000, level=-1.0)
    amp = sig.lines[0].amp
    a3 = _a3_for(-100.0, amp)
    out = {}
    for ppm in (0.0, 50.0, -1000.0):
        dac = SimulatedDac(filter="sharp", ppm=ppm, a3=a3, noise_v=2e-6)
        out[ppm] = _part("t1", sig, dac, fs=192000)
    return out, a3, amp


def test_t6_third_harmonic_reads_as_set_at_each_offset(t6_parts):
    parts, a3, amp = t6_parts
    truth = _h3_truth(a3, amp)
    assert truth == pytest.approx(-100.0, abs=1e-6)
    for ppm, part in parts.items():
        res = meas.run("aes17.thdn", _inp({"t1": part}))
        _readable(res)
        for ch in "LR":
            h3 = res.reading("h3", ch)
            assert h3.bound is None, (ppm, h3)
            assert h3.value == pytest.approx(truth, abs=0.1), (ppm, ch, h3.value)
            h2 = res.reading("h2", ch)
            assert h2.bound == "<" and h2.value < -120.0, (ppm, h2)   # nothing planted there: a bound


def test_thdn_of_known_noise_and_distortion_is_its_truth():
    sig = _sine(48000, level=-1.0)
    amp = sig.lines[0].amp
    a3 = _a3_for(-95.0, amp)
    noise_v = 30e-6
    dac = SimulatedDac(filter="sharp", a3=a3, noise_v=noise_v)
    part = _part("t1", sig, dac, fs=96000, noise_dbv=None)
    res = meas.run("aes17.thdn", _inp({"t1": part}))
    _readable(res)
    # the truth by [AES17 6.3.1]: the DAC's noise (white in 20 Hz to 20 kHz) and its third harmonic, each through the
    # Q 3 notch, over the total through the same low-pass; written out here from the planted noise and harmonic
    pk = 2.0 * math.sqrt(2.0)
    f0 = sig.lines[0].freq
    fund = (amp + 3.0 * a3 * amp ** 3 / 4.0) * pk
    h3 = a3 * amp ** 3 / 4.0 * pk
    f = np.linspace(20.0, 20000.0, 200001)
    kept = float(np.mean(_notch_power(f, f0)))
    res_p = noise_v ** 2 * kept + h3 ** 2 / 2.0 * float(_notch_power(3 * f0, f0))
    tot_p = fund ** 2 / 2.0 + h3 ** 2 / 2.0 + noise_v ** 2
    truth = 10.0 * math.log10(res_p / tot_p)
    for ch in "LR":
        r = res.reading("thdn", ch)
        assert r.value == pytest.approx(truth, abs=0.1), (ch, r.value, truth)
        assert "band 20 Hz to 20000 Hz" in r.notes and "unweighted" in r.notes and "detector RMS" in r.notes
        assert "notch Q 3, second-order" in r.notes
        assert any("guard ±12 Hz" in n for n in r.notes)
        assert any("total signal read through the same low-pass" in n for n in r.notes)
        # beside it: removed bins, the narrow notch, the close-to-the-tone line, the out-of-band reading
        nar = res.reading("thdnNarrow", ch)
        assert nar.named == "" and nar.value > r.value          # less noise taken out than the Q 3 notch
        rb = res.reading("thdnRemovedBins", ch)
        assert rb.value == pytest.approx(r.value, abs=0.3)
        assert rb.named == "" and "AES17" not in rb.label             # [design Decision 8]: beside, never named
        # [design 11.1]: the test level and what it is relative to
        assert "test level −1 dB re L1 (−1 dBFS)" in r.notes, r.notes
        close = res.reading("thdnClose", ch)
        assert close.value < r.value - 20.0                     # 24 Hz of white noise is far under the residual
        assert res.reading("thdnWide", ch).named == ""


# ---------------------------------------------------------------------------------------------------------------------
# L1, L2, the gain and compression [design 9.1; AES17 6.2.1, 6.2.6], and the volume-control rule [design 9.3]
# ---------------------------------------------------------------------------------------------------------------------

def _ladder(dac_kw, levels):
    parts = {}
    for lvl in levels:
        parts[f"ladder:{lvl:g}"] = _part(f"ladder:{lvl:g}", _sine(48000, level=float(lvl)), SimulatedDac(**dac_kw))
    parts["t20"] = _part("t20", _sine(48000, level=-20.0), SimulatedDac(**dac_kw))
    return parts


def test_l1_is_full_scale_for_a_dac_that_reaches_neither():
    parts = _ladder({"filter": "sharp", "noise_v": 2e-6}, (-10, -3, -1, 0))
    res = meas.run("aes17.max_levels", _inp(parts))
    _readable(res)
    l1 = res.reading("l1Dbfs")
    assert l1.channel == "" and l1.value == 0.0
    assert any("Table 4" in n for n in res.reading("l1Dbfs", "L").notes)
    assert res.record["l1Dbfs"] == 0.0
    # L2 at L1: a full-scale sine of a 2 V DAC, in V, dBV and dBu (dBu re sqrt(0.6) V, 1 mW in 600 ohms); the gain
    # from t20 and no compression; each figure is the simulator's 2 V full scale, computed here
    assert res.reading("l2V").value == pytest.approx(2.0, abs=0.002)
    assert res.reading("l2Dbv").value == pytest.approx(20 * math.log10(2.0), abs=0.01)
    assert res.reading("l2Dbu").value == pytest.approx(20 * math.log10(2.0 / math.sqrt(0.6)), abs=0.01)
    for ch in "LR":
        assert res.reading("gainDbVfs", ch).value == pytest.approx(20 * math.log10(2.0), abs=0.01)
        assert res.reading("compressionFs", ch).value == pytest.approx(0.0, abs=0.01)
        # [design 9.1]'s own words, L2 less the gain, printed beside: the same where L1 is full scale
        g = res.reading("gainDbVfs", ch).value
        assert res.reading("l2LessGain", ch).value == pytest.approx(compression_db(res.reading("l2V", ch).value, g),
                                                                    abs=1e-9)
        assert res.reading("l2LessGain", ch).value == pytest.approx(0.0, abs=0.01)
    assert res.record["volumeRule"]["control"] == "No volume control"
    # the record holds what this run found, not the L2 it was given (none here): L2 overall and by channel
    assert res.record["l2V"] == pytest.approx(2.0, abs=0.002)
    assert set(res.record["l2VByChannel"]) == {"L", "R"}
    # [design 11.1]: each part's level in the record, and what it is relative to
    assert res.record["parts"]["ladder:-10"]["levelDbfs"] == -10.0
    assert res.record["parts"]["ladder:-10"]["levelRe"] == -10.0 and res.record["parts"]["t20"]["levelReWhat"] == "L1"


def test_l1_already_passed_at_the_lowest_step_is_a_bound_and_l2_a_dash():
    # a hard soft clip: THD+N is -22 dB already at -3 dBFS, so [AES17 6.2.1 a]'s -40 dB was crossed somewhere under
    # the ladder
    parts = _ladder({"filter": "sharp", "noise_v": 2e-6, "a3": -0.5}, (-3, -1, 0))
    res = meas.run("aes17.max_levels", _inp(parts, l1=0.0, l2=2.0))
    _readable(res)
    for ch in ("L", "R", ""):
        r = res.reading("l1Dbfs", ch)
        assert r.channel == ch and r.bound == "<" and r.value == -3.0, r
        assert r.words() == "< −3 dBFS"
    for ch in "LR":
        l2 = res.reading("l2V", ch)
        assert l2.channel == ch and l2.is_dash and "lowest step" in l2.reason, l2
    assert res.reading("l2V") is None or res.reading("l2V").is_dash
    # nothing downstream may take the bound for a level: the record holds None, the bound beside it
    assert res.record["l1Dbfs"] is None and res.record["l1UnderDbfs"] == -3.0
    assert res.record["l2V"] is None
    assert "< −3 dBFS" in res.summary


def test_l1_is_the_minus_40_db_thdn_point_of_a_soft_clip():
    a3 = -0.069
    parts = _ladder({"filter": "sharp", "noise_v": 2e-6, "a3": a3}, (-6, -5, -4, -3, -2, -1, 0))
    res = meas.run("aes17.max_levels", _inp(parts))
    _readable(res)
    # the truth: where the third harmonic, through the Q 3 notch, over the total reaches -40 dB [AES17 6.2.1 a],
    # found here by bisection on the planted cubic
    f0 = parts["t20"].sent.lines[0].freq
    keep = math.sqrt(float(_notch_power(3 * f0, f0)))

    def thdn(x):
        amp = 10.0 ** (x / 20.0)
        f1, h3 = amp + 3 * a3 * amp ** 3 / 4, abs(a3) * amp ** 3 / 4
        return 20 * math.log10(h3 * keep / math.hypot(f1, h3))

    lo, hi = -6.0, 0.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if thdn(mid) < T.L1_THDN_DB else (lo, mid)
    truth = (lo + hi) / 2
    assert -3.0 < truth < -2.0
    for ch in "LR":
        r = res.reading("l1Dbfs", ch)
        assert r.value == pytest.approx(truth, abs=0.05), (ch, r.value, truth)
        assert any("THD+N reaches" in n for n in r.notes)
    assert res.reading("compressionFs", "L").value < -0.3      # the soft clip compresses at full scale


def test_volume_control_at_maximum_departs_from_6_2_1_and_prints_the_setting():
    parts = _ladder({"filter": "sharp", "noise_v": 2e-6}, (-1, 0))
    res = meas.run("aes17.max_levels", _inp(parts, dac={"control": "At maximum", "volume": "100 of 100"}))
    _readable(res)
    rule = res.record["volumeRule"]
    assert rule["departure"] and "100 of 100" in rule["words"] and "6.2.1" in rule["words"]
    l1 = res.reading("l1Dbfs", "L")
    assert any(d.startswith("AES17 6.2.1") for d in l1.departures) and not l1.named.startswith("AES17")
    # L2 asks for the most output [AES17 6.2.6], which the control at maximum gives: no [AES17 6.2.1] departure there
    assert not any(d.startswith("AES17 6.2.1") for d in res.reading("l2V", "L").departures)
    res2 = meas.run("aes17.max_levels", _inp(parts, dac={"control": "Fixed (line) mode"}))
    assert "fixed-level" in res2.record["volumeRule"]["words"]
    assert not any(d.startswith("AES17 6.2.1") for d in res2.reading("l1Dbfs", "L").departures)


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.4.2] idle noise, both kinds, and the mute [design Decision 17]
# ---------------------------------------------------------------------------------------------------------------------

def _noise_parts(mute_after, *, bits=24, noise_v=10e-6, codes_noise_dbv=-116.0):
    kw = {"filter": "sharp", "noise_v": noise_v, "mute_after": mute_after}
    zero = signals.make(spec("zero", 48000, bits=bits, zero="dither"))
    codes = signals.make(spec("zero", 48000, bits=bits, zero="codes"))
    return {"zero": _part("zero", zero, SimulatedDac(**kw)),
            "zero:codes": _part("zero:codes", codes, SimulatedDac(**kw), noise_dbv=codes_noise_dbv),
            "t60": _part("t60", _sine(48000, level=-60.0, bits=bits), SimulatedDac(**kw))}


def test_a_dac_that_mutes_on_zeros_is_suspected_and_one_that_doesnt_is_not_accused():
    muting = meas.run("aes17.idle_noise", _inp(_noise_parts(1024)))
    plain = meas.run("aes17.idle_noise", _inp(_noise_parts(None)))
    for res in (muting, plain):
        _readable(res)
        r = res.reading("idleNoise", "L")
        assert r.unit == "dBV CCIR-RMS"
        # the DAC's 10 µV of white noise, CCIR-RMS weighted: 1.67 dB over unweighted, B["white_weighted_db"]
        # [design Appendix B; design T20]; the weighting is [AES17 5.2.7]'s
        assert r.value == pytest.approx(20 * math.log10(10e-6) + B["white_weighted_db"]["ccir"], abs=0.3)
        codes = res.reading("idleNoiseZeroCodes", "L")
        assert codes.named == "" and "AES17" not in codes.label
    assert muting.record["muteSuspected"] is True
    assert "Mute suspected" in muting.summary
    assert muting.reading("zeroCodesBetter", "L").value > A.MUTE_SUSPECT_DB
    assert plain.record["muteSuspected"] is False
    assert abs(plain.reading("zeroCodesBetter", "R").value) < A.MUTE_SUSPECT_DB


def test_a_16_bit_stimulus_does_not_accuse_a_dac_quieter_than_its_dither():
    # 1 µV of noise never muting: the -60 dB tone's noise is the stimulus's own 16-bit TPDF dither (about -86 dBV
    # CCIR-RMS at 2 V full scale: 3.01 - 6.02 N dBFS to half the rate [Dunn AN-5 p. 109], scaled to 20 kHz and
    # weighted), which all-zero codes do not carry. Not accused: "cannot tell", with its reason [design 0, rule 2].
    quiet = meas.run("aes17.idle_noise", _inp(_noise_parts(None, bits=16, noise_v=1e-6)))
    _readable(quiet)
    assert quiet.record["muteSuspected"] is False and "Mute suspected" not in quiet.summary
    assert quiet.record["muteCannotTell"] == ["L", "R"] and "cannot tell" in quiet.summary
    for ch in "LR":
        r = quiet.reading("zeroCodesBetter", ch)
        assert r.is_dash and r.reason.startswith("cannot tell") and "16-bit TPDF dither" in r.reason, r
    # the dither expected is the dither read. The expected figure is dac.meas.aes17's own model (_stimulus_noise_v2,
    # through dac.filters' notch), checked against what _noise_t60 reads: a consistency check, not an independent
    # figure. The model rests on LSB^2/4 white to 24 kHz [Dunn AN-5 p. 109; AES17 5.1.3] through the band, CCIR-RMS
    # and the Q 3 notch
    assert quiet.record["parts"]["t60"]["bits"] == 16
    part = _part("t60", _sine(48000, level=-60.0, bits=16), SimulatedDac(filter="sharp", noise_v=0.0))
    want = A._stimulus_noise_v2(part, A._tone(part, "L"), 20.0, 20000.0, A.WEIGHTING,
                                A._F.Notch(part.sent.lines[0].freq, T.AES17_NOTCH_Q))
    got, _ = A._noise_t60(A._Ctx(_inp({"t60": part})), part, "L", A.WEIGHTING,
                          A._F.Notch(part.sent.lines[0].freq, T.AES17_NOTCH_Q))
    assert 10 * math.log10(got / want) == pytest.approx(0.0, abs=0.3)
    # a 16-bit DAC whose own noise stands over the dither is still judged: muting is caught, not muting is not
    loud_mute = meas.run("aes17.idle_noise", _inp(_noise_parts(1024, bits=16, noise_v=100e-6)))
    loud = meas.run("aes17.idle_noise", _inp(_noise_parts(None, bits=16, noise_v=100e-6)))
    assert loud_mute.record["muteSuspected"] is True
    assert loud_mute.reading("zeroCodesBetter", "L").value > 30.0
    assert loud.record["muteSuspected"] is False
    assert abs(loud.reading("zeroCodesBetter", "L").value) < 1.0


def test_all_zero_codes_read_exactly_silent_are_a_mute_suspected():
    res = meas.run("aes17.idle_noise", _inp(_noise_parts(1024, codes_noise_dbv=None)))
    _readable(res)
    assert res.record["muteSuspected"] is True and "Mute suspected" in res.summary
    r = res.reading("zeroCodesBetter", "L")
    assert r.is_dash and r.reason.startswith("mute suspected"), r


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.5.2] crosstalk, with dither on the undriven channel (digital zero, [AES17 3.14])
# ---------------------------------------------------------------------------------------------------------------------

def _crosstalk_dac(db, db_into_r=None):
    """A leak of db into the left channel from the right, and of db_into_r (default db) into the right from the left."""
    k_l = 10.0 ** (db / 20.0)
    k_r = 10.0 ** ((db if db_into_r is None else db_into_r) / 20.0)
    dac = SimulatedDac(filter="sharp", noise_v=1e-6)

    def leak(d, v, span):
        out = np.array(v, dtype=float, copy=True)
        out[:, 0] += k_l * v[:, 1]
        out[:, 1] += k_r * v[:, 0]
        return out

    dac.extra_stages.append(leak)
    return dac


XT_INTO_L_DB, XT_INTO_R_DB = -90.0, -80.0      # planted; unequal, so a reading put on the wrong channel shows


def test_crosstalk_planted_at_minus_90_db_reads_within_half_a_db():
    parts = {}
    for drv in "LR":
        sig = signals.make(spec("sine", 48000, level=-20.0, freq=997.0, channels=drv, zero="dither"))
        parts[f"xt:997:{drv}"] = _part(f"xt:997:{drv}", sig, _crosstalk_dac(XT_INTO_L_DB, XT_INTO_R_DB))
    res = meas.run("aes17.crosstalk", _inp(parts))
    _readable(res)
    for ch, want in (("L", XT_INTO_L_DB), ("R", XT_INTO_R_DB)):
        r = res.reading("crosstalk:997", ch)
        assert r.value == pytest.approx(want, abs=0.5), (ch, r.value)
        assert any("dither alone" in n for n in r.notes)
        band = res.reading("crosstalkBand:997", ch)
        assert band.value == pytest.approx(want, abs=0.5)
        assert any("5.2.9" in d for d in band.departures) and not band.named.startswith("AES17")
        # [AES17 6.5.2] asks for the low-pass: the band at the tone departs by 6.5.2 ([AES17 5.2.9] names no
        # band-pass there)
        assert any(d.startswith("AES17 6.5.2: read in a band a third of an octave wide") for d in band.departures)
        # one frequency is not [AES17 6.5.2]'s sweep from 20 Hz to the band-edge
        assert "AES17 6.5.2: the sweep starts at 997 Hz, not 20 Hz" in r.departures, r.departures
        assert res.reading("crosstalk", ch).value == r.value
    # a key's readings carry one label on both channels (a row of the views has one label), naming no channel
    for key in ("crosstalk", "crosstalk:997", "crosstalkBand:997"):
        labs = {res.reading(key, ch).label for ch in "LR"}
        assert len(labs) == 1 and not re.search(r"\b[LR]\b", labs.pop()), (key, labs)
    from app import dacviews as DV
    gen = {"generic": "dac", "summary": res.summary, "checks": [], "channels": {"L": {}, "R": {}},
           "dac": {"results": [res.to_json()], "paths": [], "record": {}, "headline": ["crosstalk"]}}
    row = next(r for r in DV.readings_rows(gen) if r[0].startswith("Crosstalk at 997"))
    cells = [float(c.split(" ")[0].replace("−", "-")) for c in row[1:]]
    assert cells == [pytest.approx(XT_INTO_L_DB, abs=0.5), pytest.approx(XT_INTO_R_DB, abs=0.5)], row
    # the undriven channel on all-zero codes departs from [AES17 6.5.2], which asks for digital zero [AES17 3.14]
    sig = signals.make(spec("sine", 48000, level=-20.0, freq=997.0, channels="L", zero="codes"))
    res2 = meas.run("aes17.crosstalk", _inp({"xt:997:L": _part("xt:997:L", sig, _crosstalk_dac(-90.0))}))
    assert any("all-zero codes" in d for d in res2.reading("crosstalk:997", "R").departures)


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.2.8] polarity ([design T1]: the polarity fault is caught)
# ---------------------------------------------------------------------------------------------------------------------

def _pol_parts(faults=(), level=-20.0):
    out = {}
    for name, kind, periods in (("pol:burst", "polarity-burst", 8), ("pol:two-tone", "polarity-two-tone", 1)):
        sig = signals.make(spec(kind, 48000, level=level))
        out[name] = _part(name, sig, SimulatedDac(filter="minimum", noise_v=2e-6), faults=faults, periods=periods)
    return out


def test_polarity_reads_as_sent_and_a_planted_inversion_reads_inverted():
    plain = meas.run("aes17.polarity", _inp(_pol_parts()))
    flipped = meas.run("aes17.polarity", _inp(_pol_parts([fault("polarity", channels="LR")])))
    one = meas.run("aes17.polarity", _inp(_pol_parts([fault("polarity", channels="R")])))
    for res in (plain, flipped, one):
        _readable(res)
    # [AES17 6.2.8] reports the polarity in its own words, "non-inverting" or "inverting"; 0 or 180 degrees beside
    assert plain.record["polarity"] == {"L": "non-inverting", "R": "non-inverting"}
    assert flipped.record["polarity"] == {"L": "inverting", "R": "inverting"}
    assert one.record["polarity"] == {"L": "non-inverting", "R": "inverting"}
    assert flipped.reading("polarityBurst", "L").value == 180.0
    assert flipped.reading("polarityTwoTone", "R").value == 180.0
    assert flipped.reading("polarityTwoTone", "R").notes[0].startswith("inverting, in the words clause 6.2.8")
    assert plain.reading("polarityBurst", "L").notes[0].startswith("non-inverting, in the words clause 6.2.8")
    # [design errata E7]: the word is the reading as printed; its degrees stay its value and in the record
    assert A.reading_words(flipped.reading("polarityTwoTone", "R")) == "inverting"
    assert A.reading_words(plain.reading("polarityBurst", "L")) == "non-inverting"
    assert one.record["polarityDeg"]["R"] == {"pol:burst": 180.0, "pol:two-tone": 180.0}
    assert one.record["polarityDeg"]["L"] == {"pol:burst": 0.0, "pol:two-tone": 0.0}
    assert "L non-inverting; R inverting" in one.summary, one.summary
    r = plain.reading("polarityTwoTone", "L")
    assert "relative to an unverified input (7.5)" in r.notes and not r.named.startswith("AES17")
    assert "unverified input" in plain.summary
    known = meas.run("aes17.polarity", _inp(_pol_parts(), analyzer=_char(polarity_known=True)))
    assert known.reading("polarityTwoTone", "L").named == "AES17 6.2.8"
    assert known.record["polarityRelativeToUnverifiedInput"] is False
    # [AES17 6.2.8] plays every signal at -20 dB re L1: one played at -1 dB departs, and is no longer under the name
    loud = meas.run("aes17.polarity", _inp(_pol_parts(level=-1.0), analyzer=_char(polarity_known=True)))
    _readable(loud)
    r = loud.reading("polarityTwoTone", "L")
    assert "AES17 6.2.8: the signal at −1 dB re L1 (0 dBFS), not −20 dB" in r.departures, r.departures
    assert r.named == "by the method of AES17 6.2.8"


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.2.4] gain matching and [AES17 6.2.7] phase between channels, with the cable swap [design 7.5]
# ---------------------------------------------------------------------------------------------------------------------

def test_gain_matching_and_phase_averaged_over_the_cable_swap():
    dac_kw = {"filter": "sharp", "noise_v": 2e-6, "channel_gain_db": (0.0, -0.1)}
    sig = _sine(48000, level=-20.0)
    plant = {"gain_left_db": 0.05, "delay_right": 1}       # the analyzer's own: +0.05 dB on its left, 1 frame late on its right
    t20 = _part("t20", sig, SimulatedDac(**dac_kw), **plant)
    sw = _part("t20:swapped", sig, SimulatedDac(**dac_kw), swap=True, **plant)
    res = meas.run("aes17.gain_matching", _inp({"t20": t20, "t20:swapped": sw}))
    _readable(res)
    assert res.reading("gainMatching").value == pytest.approx(0.1, abs=0.005)
    assert res.reading("analyzerGainDiff").value == pytest.approx(0.05, abs=0.005)
    alone = meas.run("aes17.gain_matching", _inp({"t20": t20}))
    assert alone.reading("gainMatching").value == pytest.approx(0.15, abs=0.005)
    assert any("not averaged over a cable swap" in n for n in alone.reading("gainMatching").notes)
    # phase: the analyzer's one frame of delay on its right input is 360 x 997 / 48000 degrees at 997 Hz (computed
    # here); the expected gains above are the planted 0.1 dB and 0.05 dB, and their sum unswapped
    own = 360.0 * sig.lines[0].freq / 48000.0
    ph = meas.run("aes17.phase_between", _inp({"t20": t20, "t20:swapped": sw}))
    _readable(ph)
    assert ph.reading("phaseBetween:997").value == pytest.approx(0.0, abs=0.02)
    assert ph.reading("analyzerPhaseDiff:997").value == pytest.approx(own, abs=0.02)
    ph1 = meas.run("aes17.phase_between", _inp({"t20": t20}))
    r = ph1.reading("phaseBetween:997")
    assert r.value == pytest.approx(own, abs=0.02)
    assert any(d.startswith("AES17 5.2.4") for d in r.departures) and not r.named.startswith("AES17")
    # gain matching neither swapped nor characterised: the analyzer's own difference is in it, unknown [AES17 5.2.11]
    a = alone.reading("gainMatching")
    assert any(d.startswith("AES17 5.2.11") for d in a.departures) and not a.named.startswith("AES17"), a
    assert not any(d.startswith("AES17 5.2.11") for d in res.reading("gainMatching").departures)
    assert res.reading("gainMatching").named == "AES17 6.2.4"
    # the fitted line is a band-pass about the tone: [AES17 5.2.9] asks only that it be noted, so a note and no
    # departure
    assert any(n.startswith("read through a band-pass about the tone (AES17 5.2.9, noted)")
               for n in res.reading("gainMatching").notes)
    # a characterised difference is printed, not taken out: the figure still holds the analyzer's bias [AES17 5.2.11]
    known = meas.run("aes17.gain_matching", _inp({"t20": t20}, analyzer=_char(channel_diff={"levelDb": 0.05})))
    assert any(d.startswith("AES17 5.2.11") for d in known.reading("gainMatching").departures)
    # the DAC's right channel inverted: the swap knows the difference only to 180 degrees, and must not hand the
    # DAC's 180 to the analyzer
    fl = [fault("polarity", channels="R")]
    t20i = _part("t20", sig, SimulatedDac(**dac_kw), faults=fl, **plant)
    swi = _part("t20:swapped", sig, SimulatedDac(**dac_kw), faults=fl, swap=True, **plant)
    phi = meas.run("aes17.phase_between", _inp({"t20": t20i, "t20:swapped": swi}))
    _readable(phi)
    assert abs(phi.reading("phaseBetween:997").value) == pytest.approx(180.0, abs=0.02)
    assert phi.reading("analyzerPhaseDiff:997").value == pytest.approx(own, abs=0.02)
    assert not any("180° from this" in n for n in phi.reading("phaseBetween:997").notes)


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.2.3] response and [AES17 6.3.2] THD+N against frequency
# ---------------------------------------------------------------------------------------------------------------------

def test_response_follows_the_filter_and_thdn_marks_points_with_no_harmonic_in_band():
    from dac.sim.dac import filter_response
    parts = {}
    for f in (997.0, 10000.0, 20000.0):
        sig = _sine(48000, level=-20.0, freq=f)
        parts[f"f:{f:g}:-20"] = _part(f"f:{f:g}:-20", sig, SimulatedDac(filter="slow", noise_v=2e-6))
    # [AES17 6.3.2] at -1 dB re L1 as well, with a planted third harmonic of -90 dBc; the expected response is the
    # simulator's own filter curve (dac.sim.dac.filter_response) relative to 997 Hz, as [AES17 6.2.3] reports it
    sig1 = _sine(48000, level=-1.0)
    a3 = _a3_for(-90.0, sig1.lines[0].amp)
    for f in (997.0, 20000.0):
        parts[f"f:{f:g}:-1"] = _part(f"f:{f:g}:-1", _sine(48000, level=-1.0, freq=f),
                                     SimulatedDac(filter="sharp", noise_v=2e-6, a3=a3))
    res = meas.run("aes17.response", _inp(parts))
    _readable(res)
    ref = abs(filter_response("slow", np.array([997.0]), 48000)[0])
    for name, part in parts.items():
        f0 = part.sent.lines[0].freq
        want = 20 * math.log10(abs(filter_response("slow", np.array([f0]), 48000)[0]) / ref)
        if not name.endswith(":-20"):
            continue
        r = res.reading(f"response:{name.split(':')[1]}", "L")
        assert r.value == pytest.approx(want, abs=0.01), (name, r.value, want)
        assert any("not known here (7.5)" in n for n in r.notes)
    assert res.reading("response:20000", "R").value < -1.0      # the slow filter droops there
    # the analyzer's characterisation carries no response by frequency: never named AES17, no interval
    # [AES17 5.2.11; design 0, rule 3]
    with_char = meas.run("aes17.response", _inp(parts, analyzer=_clean_char(parts["f:997:-20"])))
    r = with_char.reading("response:20000", "L")
    assert r.interval is None and r.named == "by the method of AES17 6.2.3", r
    assert any(d.startswith("AES17 5.2.11") for d in r.departures)
    # three tones are not [AES17 6.2.3]'s sweep from 20 Hz by octaves; the band-pass of the fitted line is noted
    # [AES17 5.2.9]
    assert "AES17 6.2.3: the sweep starts at 997 Hz, not 20 Hz" in r.departures
    assert any(d.startswith("AES17 6.2.3: the sweep steps by up to") for d in r.departures)
    assert any(n.startswith("read through a band-pass about the tone (AES17 5.2.9, noted)") for n in r.notes), r.notes
    tvf = meas.run("aes17.thdn_vs_freq", _inp(parts))
    _readable(tvf)
    for db in ("-20", "-1"):
        assert any("no harmonic in band" in n for n in tvf.reading(f"thdn:20000:{db}", "L").notes), db
        assert not any("no harmonic in band" in n for n in tvf.reading(f"thdn:997:{db}", "L").notes), db
    assert any(s.kind == "points" for s in tvf.series)
    assert {s.key for s in tvf.series} >= {"thdnVsFreq:-1:L", "thdnVsFreq:-20:R"}
    # at -1 dB re L1 the planted harmonic dominates: THD+N is it, through the Q 3 notch at 3 f0, within 0.1 dB
    # (the notch's gain from _notch_power, written out here)
    f0 = parts["f:997:-1"].sent.lines[0].freq
    truth = -90.0 + 10 * math.log10(float(_notch_power(3 * f0, f0)))
    for ch in "LR":
        assert tvf.reading("thdn:997:-1", ch).value == pytest.approx(truth, abs=0.1)
    assert "2 points at −1 dB re L1" in tvf.summary


def test_a_sweep_from_20_hz_to_the_band_edge_meets_its_clauses():
    # every frequency of dac.grid.aes17_sweep, octaves from 20 Hz to the band-edge [AES17 5.3, 5.4 Table 3] (the one
    # 997 Hz part stands for each: only the names are checked here)
    from dac.grid import aes17_sweep
    p = _part("f:997:-20", _sine(48000, level=-20.0), SimulatedDac(filter="sharp", noise_v=2e-6))
    full = {f"f:{f:g}:-20": p for f in aes17_sweep("octave", 20000.0, 48000)}
    part_way = {k: v for k, v in full.items() if k not in ("f:20:-20", "f:20000:-20")}
    for proc, clause in (("aes17.response", "6.2.3"), ("aes17.thdn_vs_freq", "6.3.2"),
                         ("aes17.phase_between", "6.2.7")):
        res = meas.run(proc, _inp(full))
        _readable(res)
        assert res.readings
        assert not any(d.startswith(f"AES17 {clause}: the sweep") for r in res.readings for d in r.departures), proc
        short = meas.run(proc, _inp(part_way))
        deps = {d for r in short.readings for d in r.departures}
        assert f"AES17 {clause}: the sweep starts at 31.5 Hz, not 20 Hz" in deps, (proc, deps)
        assert f"AES17 {clause}: the sweep ends at 16000 Hz, under 20000 Hz" in deps, (proc, deps)
    # [AES17 6.3.2] at -1 dB re L1: its own sweep is judged apart from the -20 dB one
    both = dict(full, **{"f:997:-1": p})
    tvf = meas.run("aes17.thdn_vs_freq", _inp(both))
    assert not any("the sweep" in d for d in tvf.reading("thdn:997:-20", "L").departures)
    assert "AES17 6.3.2: the sweep starts at 997 Hz, not 20 Hz" in tvf.reading("thdn:997:-1", "L").departures


def test_thdn_vs_level_steps_down_from_l1():
    parts = {f"lvl:{d}": _part(f"lvl:{d}", _sine(48000, level=float(d)), SimulatedDac(filter="sharp", noise_v=5e-6))
             for d in (0, -20, -40)}
    res = meas.run("aes17.thdn_vs_level", _inp(parts))
    _readable(res)
    vals = [res.reading(f"thdnLevel:{d}", "L").value for d in (0, -20, -40)]
    # noise-limited: THD+N rises 20 dB for every 20 dB the tone falls (the planted noise is fixed) [AES17 6.3.3]
    assert vals[1] - vals[0] == pytest.approx(20.0, abs=0.3) and vals[2] - vals[1] == pytest.approx(20.0, abs=0.3)
    assert res.reading("thdnLevelDbv:-40", "L").unit == "dBV"
    assert res.series and res.series[0].x == [-40.0, -20.0, 0.0]


# ---------------------------------------------------------------------------------------------------------------------
# Naming [design 0, rule 3], departures and standings [design 11.1]
# ---------------------------------------------------------------------------------------------------------------------

def _clean_char(part):
    key = f"{part.capture.input_range}|{part.capture.fs}"
    # its loopback harmonics too, every one in the band (beyond the tenth as well): its noise alone earns THD+N no
    # margin [AES17 5.2.11, Table 2]
    rows = {c: {str(h): -160.0 for h in range(2, 41)} for c in ("L", "R")}
    rng = part.capture.input_range
    return _char(noise_dbv={key: {"L": -150.0, "R": -150.0}}, harmonics={f"{rng}|0": rows, f"{rng}|200": rows})


def test_a_figure_with_an_unknown_supply_carries_4_2_and_is_not_named_aes17(t6_parts):
    part = t6_parts[0][0.0]
    char = _clean_char(part)
    ok = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char))
    r = ok.reading("thdn", "L")
    assert r.standing.word == "verified", r.standing
    assert r.named == "AES17 6.3.1" and r.departures == () and r.label == "THD+N (AES17 6.3.1)"
    # everything met, the removed-bins figure beside it still never carries the standard's name [design Decision 8]
    rb = ok.reading("thdnRemovedBins", "L")
    assert rb.standing.word == "verified" and rb.named == "" and "AES17" not in rb.label, rb
    for supply in ("", "   "):
        res = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char, dac={"supply": supply}))
        r = res.reading("thdn", "L")
        assert any(d.startswith("AES17 4.2") for d in r.departures)
        assert r.named == "by the method of AES17 6.3.1" and "AES17 6.3.1)" in r.label
    usb = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char, dac={"supply": "USB bus power"}))
    assert any("USB bus" in d for d in usb.reading("thdn", "L").departures)
    # a path wider than the stimulus's dither [AES17 5.1.3] and a band-edge off 20 kHz at 48 kHz [AES17 4.3]
    wide = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char, record={"readback": {"width": 32}}))
    assert any(d.startswith("AES17 5.1.3") for d in wide.reading("thdn", "L").departures)
    edge = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char, dac={"bandEdge": 22000.0}))
    assert any(d.startswith("AES17 4.3") for d in edge.reading("thdn", "L").departures)


def test_standings_from_the_characterisation():
    part = _part("t1", _sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)
    no = meas.run("aes17.thdn", _inp({"t1": part}))
    assert no.reading("thdn", "L").standing.word == "not judged"
    # the analyzer's own noise put level with the reading: limited by the analyzer (the three-times rule of
    # [AES17 5.2.11] not met; the standings are [design 11.1]). With its harmonics in band characterised, far under,
    # a "<" bound at the reading; with them not characterised, they may cancel the DAC's, so no bound [design 11.2]
    r0 = no.reading("thdn", "L")
    tone_dbv = 20 * math.log10(part.split.lines["L"][0].amp_v / math.sqrt(2))
    noise = {"18|192000": {"L": tone_dbv + r0.value, "R": tone_dbv + r0.value}}
    rows = {c: {str(h): -200.0 for h in range(2, 41)} for c in ("L", "R")}
    noisy = _char(noise_dbv=noise, harmonics={"18|0": rows, "18|200": rows})
    lim = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=noisy)).reading("thdn", "L")
    assert lim.standing.word == "limited by the analyzer" and lim.bound == "<"
    assert any("5.2.11" in d for d in lim.departures)
    bare = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=_char(noise_dbv=noise))).reading("thdn", "L")
    assert bare.standing.word == "limited by the analyzer" and bare.bound is None
    # dynamic range against dr_limits: verified when the analyzer's own is far better
    t60 = _part("t60", _sine(48000, level=-60.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)
    dr = meas.run("aes17.dynamic_range", _inp({"t60": t60}, analyzer=_clean_char(t60), l2=2.0,
                                                 record={"l2BasisRange": {"": 18}}))
    _readable(dr)
    assert dr.reading("dynamicRange", "L").standing.word == "verified"
    assert dr.reading("dynamicRange", "L").named == "AES17 6.4.1"
    rb = dr.reading("dynamicRangeRemovedBins", "L")
    assert rb.named == "" and "AES17" not in rb.label, rb


def test_dynamic_range_reads_each_channel_over_its_own_l2():
    # the right channel 1 dB quieter: the run's L2 is the right's, the left's own L2 is 1 dB higher
    t60 = _part("t60", _sine(48000, level=-60.0), SimulatedDac(filter="sharp", noise_v=5e-6,
                                                              channel_gain_db=(0.0, -1.0)))
    l2_r = 2.0 * 10.0 ** (-1.0 / 20.0)
    own = meas.run("aes17.dynamic_range", _inp({"t60": t60}, l2=l2_r, record={"l2VByChannel": {"L": 2.0, "R": l2_r}}))
    _readable(own)
    left_at_2v = meas.run("aes17.dynamic_range", _inp({"t60": t60}, l2=2.0)).reading("dynamicRange", "L").value
    right_at_r = meas.run("aes17.dynamic_range", _inp({"t60": t60}, l2=l2_r)).reading("dynamicRange", "R").value
    assert own.reading("dynamicRange", "L").value == pytest.approx(left_at_2v, abs=1e-9)
    assert own.reading("dynamicRange", "R").value == pytest.approx(right_at_r, abs=1e-9)
    assert "L2 of the L channel itself" in own.reading("dynamicRange", "L").notes


def test_every_procedure_runs_through_the_registry_and_dashes_what_was_not_measured():
    names = ["max_levels", "response", "gain_matching", "phase_between", "polarity", "thdn", "thdn_vs_freq",
             "thdn_vs_level", "dynamic_range", "idle_noise", "crosstalk"]
    for n in names:
        assert callable(meas.get(f"aes17.{n}"))
        res = meas.run(f"aes17.{n}", _inp({}))
        _readable(res)
        assert res.readings and all(r.is_dash for r in res.readings), n
        assert any(r.reason == "not measured in this run" for r in res.readings), n
        assert res.summary


def test_a_part_never_brought_onto_the_grid_is_a_dash_with_why():
    # the part as dac.run.analyse_part leaves it: a capture of noise alone, no grid, its reason in meta["analysis"]
    from dac import run as RUN
    sig = _sine(48000, level=-1.0)
    rng = np.random.default_rng(1)
    n = 48000
    cap = Capture(fs=48000, left=rng.standard_normal(n) * 1e-6, right=rng.standard_normal(n) * 1e-6, input_range=0,
                  overloaded=False, spec=sig.spec, digest=sig.digest, meta={})
    part = RUN.analyse_part("t1", sig, cap)
    assert part.grid is None
    why = cap.meta["analysis"]["why"]
    assert why and "could not time" in why[0]
    res = meas.run("aes17.thdn", _inp({"t1": part}))
    _readable(res)
    for ch in "LR":
        r = res.reading("thdn", ch)
        assert r.is_dash and r.reason.startswith(A.NOT_ON_GRID) and why[0].rstrip(".") in r.reason, r.reason
    cap.overloaded = True
    r = meas.run("aes17.thdn", _inp({"t1": part})).reading("thdn", "R")
    assert r.is_dash and "overloaded" in r.reason


def test_constants_are_named_and_the_thresholds_own():
    assert A.LOW_HZ == 20.0
    assert A.MUTE_SUSPECT_DB == 3.0
    from dac.signals import tones
    assert A.REF_HZ == tones.REF_HZ


# ---------------------------------------------------------------------------------------------------------------------
# Clause details: a tone at the band-edge, [AES17 6.3.4]'s axes, the shared departures and the crosstalk headline
# ---------------------------------------------------------------------------------------------------------------------

def test_a_tone_a_hair_past_the_band_edge_keeps_its_own_line_in_the_total():
    # a 20 kHz tone moved a hair past the band-edge must stay in the total [AES17 6.3.1, 6.5.2]: dropped from the
    # low-pass sum, THD+N would read the residual over itself (about 0 dB) and crosstalk the noise over the noise.
    # The band-edge is set here just under where the library put the tone (19 999.03 Hz at 96 kHz), as a maker may
    # state it at this rate [AES17 4.3]
    rate, fs = 96000, 192000
    sig = _sine(rate, level=-20.0, freq=20000.0)
    f0 = sig.lines[0].freq
    edge = f0 - 0.5
    assert 19999.0 < f0 < 20000.0
    part = _part("f:20000:-20", sig, SimulatedDac(filter="sharp", noise_v=1e-6), fs=fs, periods=12, use_fit=False)
    res = meas.run("aes17.thdn_vs_freq", _inp({"f:20000:-20": part}, dac={"bandEdge": edge}))
    inside = meas.run("aes17.thdn_vs_freq", _inp({"f:20000:-20": part}, dac={"bandEdge": 20000.0}))
    _readable(res)
    for ch in "LR":
        r = res.reading("thdn:20000:-20", ch)
        # noise alone (no harmonic in band) under a -14 dBV tone, about -101 dB, as with the tone inside the band;
        # never near 0 dB
        assert r.value < -95.0, (ch, r.value)
        assert r.value == pytest.approx(inside.reading("thdn:20000:-20", ch).value, abs=0.1), ch
    xt = {}
    for drv in "LR":
        s = signals.make(spec("sine", rate, level=-20.0, freq=20000.0, channels=drv, zero="dither"))
        xt[f"xt:20000:{drv}"] = _part(f"xt:20000:{drv}", s, _crosstalk_dac(XT_INTO_L_DB, XT_INTO_R_DB), fs=fs,
                                      periods=12, use_fit=False)
    res = meas.run("aes17.crosstalk", _inp(xt, dac={"bandEdge": edge}))
    _readable(res)
    for ch, want in (("L", XT_INTO_L_DB), ("R", XT_INTO_R_DB)):
        assert res.reading("crosstalk:20000", ch).value == pytest.approx(want, abs=0.5), ch
        assert res.reading("crosstalkBand:20000", ch).value == pytest.approx(want, abs=0.5), ch


def test_thdn_against_output_level_is_its_own_reading_on_6_3_4s_axes():
    # [AES17 6.3.4] plots the THD+N RATIO against the total output level relative to the maximum output level (L2);
    # the residual's level in dBV is no clause's figure and is shown beside, unnamed
    dac = SimulatedDac(filter="sharp", noise_v=5e-6, channel_gain_db=(0.0, -1.0))
    parts = {f"lvl:{d}": _part(f"lvl:{d}", _sine(48000, level=float(d)), dac) for d in (0, -20, -40)}
    l2 = {"L": 2.0, "R": 2.0 * 10 ** (-1 / 20)}
    res = meas.run("aes17.thdn_vs_level", _inp(parts, l2=l2["R"], record={"l2VByChannel": l2}))
    _readable(res)
    for ch in "LR":
        series = next(s for s in res.series if s.key == f"thdnVsOutput:{ch}")
        assert series.x_unit == "dB re L2" and series.y_unit == "dB"
        for d, x, y in zip((-40, -20, 0), series.x, series.y):
            ratio = res.reading(f"thdnLevel:{d}", ch).value
            out = res.reading(f"thdnOutput:{d}", ch)
            assert out.value == ratio == y                                 # the same ratio, on [AES17 6.3.4]'s x
            # the total output re L2: the step's level (each channel over its own L2), within the noise and
            # the dither's 2 LSB
            assert x == pytest.approx(d, abs=0.05), (ch, d, x)
            assert "6.3.4" in out.named and out.label.endswith("AES17 6.3.4)")
            assert any(n.startswith("total output") and "re L2" in n for n in out.notes)
            dbv = res.reading(f"thdnLevelDbv:{d}", ch)
            assert dbv.unit == "dBV" and dbv.named == "" and "AES17" not in dbv.label
            assert dbv.value == pytest.approx(ratio + 10 * math.log10(2.0 ** 2 * (1.0 if ch == "L" else 10 ** -0.1))
                                              + d, abs=0.1)
    # with no L2 known, the step played at L1 (lvl:0) is L2 by [design 9.1]'s definition: no departure
    res0 = meas.run("aes17.thdn_vs_level", _inp(parts, l2=None))
    out = res0.reading("thdnOutput:-20", "L")
    assert not any("6.2.6" in d for d in out.departures)
    assert res0.series[1].x[-1] == pytest.approx(0.0, abs=1e-9)
    # without lvl:0 either, the highest step scaled up stands in, and departs by [AES17 6.2.6]
    res1 = meas.run("aes17.thdn_vs_level", _inp({k: v for k, v in parts.items() if k != "lvl:0"}, l2=None))
    out = res1.reading("thdnOutput:-40", "L")
    assert any(d.startswith("AES17 6.2.6: L2 not measured in this run") for d in out.departures), out.departures


def test_departures_shared_with_aes17more_and_the_input_word_length():
    # one function words the run's departures for both modules; the DAC's input word length [AES17 3.7] (stated,
    # else the [AES17 6.7.3] toggle's bits in use) against the stimulus's dither [AES17 5.1.3] on every low-level
    # reading; L1 unknown [AES17 6.2.1]
    from dac.meas import aes17more as AM
    t60 = _part("t60", _sine(48000, level=-60.0), SimulatedDac(filter="sharp", noise_v=2e-6))
    zero = _part("zero", signals.make(spec("zero", 48000)), SimulatedDac(filter="sharp", noise_v=2e-6), periods=1)
    lin = {f"lin:{d}": _part(f"lin:{d}", _sine(48000, level=float(d)), SimulatedDac(noise_v=2e-6))
           for d in (-5, -10)}
    lowmod = {f"lowmod:{d}": _part(f"lowmod:{d}", _sine(48000, level=float(d), freq=41.0), SimulatedDac(noise_v=2e-6))
              for d in (-40, -50)}
    parts = {"t60": t60, "zero": zero, **lin, **lowmod}

    def deps(record, l1=0.0):
        inp = _inp(parts, l2=2.0, l1=l1, record=record)
        out = {}
        for proc, key in (("aes17.dynamic_range", "dynamicRange"), ("aes17.idle_noise", "idleNoise"),
                          ("aes17more.gain_nonlinearity", "gainNonlinearity"),
                          ("aes17more.noise_mod_low", "noiseModLow")):
            res = meas.run(proc, inp)
            r = res.reading(key, "L")
            out[proc] = r.departures if r is not None else ()
            if r is not None and not r.is_dash:
                assert res.record.get("aes17Notes") == list(A.AES17_NOTES), proc       # once a result
        return out

    stated = deps({"inputBits": 16})
    for proc in ("aes17.dynamic_range", "aes17.idle_noise", "aes17more.gain_nonlinearity", "aes17more.noise_mod_low"):
        assert ("AES17 5.1.3: the stimulus is dithered at 24 bits; the DAC's input word length is 16 bits "
                "(as stated)") in stated[proc], (proc, stated[proc])
    toggled = deps({"bitsInUse": 20})
    assert ("AES17 5.1.3: the stimulus is dithered at 24 bits; the DAC's input word length is 20 bits (as the 6.7.3 "
            "toggle found it)") in toggled["aes17more.noise_mod_low"]
    # a stated length wins over the toggle's; one equal to the stimulus's departs nowhere
    same = deps({"inputBits": 24, "bitsInUse": 20})
    assert not any("input word length" in d for v in same.values() for d in v), same
    # the path wider than the stimulus: worded alike by both modules (one trigger, one wording: [AES17 5.1.3]'s
    # leftover)
    wide = deps({"readback": {"width": 32}})
    want = "AES17 5.1.3: the stimulus is dithered at 24 bits; the path carries 32"
    assert all(want in v for v in wide.values()), wide
    assert not any("32 bits" in d and "signal's word length" in d for v in wide.values() for d in v)
    # the input word length known and equal to the stimulus's: [AES17 5.1.3] is met, a wider path stands in for
    # nothing
    met = deps({"inputBits": 24, "readback": {"width": 32}})
    assert not any(d.startswith("AES17 5.1.3") for v in met.values() for d in v), met
    # and [AES17 5.1.3] applies to every digital test signal: a known length other than the stimulus's departs on a
    # reading that is not a low-level one too, and alone (no path-width wording beside it)
    thd = {"t1": _part("t1", _sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6))}
    for rec, want in (({"inputBits": 16, "readback": {"width": 32}},
                       ["AES17 5.1.3: the stimulus is dithered at 24 bits; the DAC's input word length is 16 bits "
                        "(as stated)"]),
                      ({"inputBits": 24, "readback": {"width": 32}}, [])):
        got = A.run_departures(_inp(thd, l2=2.0, l1=0.0, record=rec), thd["t1"])
        assert [d for d in got if d.startswith("AES17 5.1.3")] == want, (rec, got)
    # every one of them at 48 kHz capture carries [AES17 5.2.5], aes17more's as aes17's
    assert all(AM_CAPTURE_48K in v for v in wide.values()), wide
    # L1 not known: the levels re L1 were played re full scale, a departure by [AES17 6.2.1] (digital zero has no
    # level)
    unknown = deps({}, l1=None)
    for proc, v in unknown.items():
        assert (A.L1_UNKNOWN_DEPARTURE in v) == (proc != "aes17.idle_noise"), (proc, v)
    # L2 not measured: the -60 dB tone scaled up stands in for it, a departure by [AES17 6.2.6]
    r = meas.run("aes17.dynamic_range", _inp({"t60": t60})).reading("dynamicRange", "L")
    assert "AES17 6.2.6: L2 not measured in this run: taken as the tone's level scaled up 60 dB" in r.departures
    assert AM._general_departures(_inp({}, dac={"supply": ""})) == ["AES17 4.2: the DAC's supply is not stated"]


AM_CAPTURE_48K = ("AES17 5.2.5: captured at 48 kHz, under 192 kHz, so the low-pass as a sum of bins may take in what "
                  "folds into the band")


def test_crosstalks_largest_is_shown_beside_never_under_the_name():
    # [AES17 6.5.2] reports a graph ([AES17 5.5.3]: or its words); one figure taken from it is no figure of the clause
    parts = {}
    for drv in "LR":
        sig = signals.make(spec("sine", 48000, level=-20.0, freq=997.0, channels=drv, zero="dither"))
        parts[f"xt:997:{drv}"] = _part(f"xt:997:{drv}", sig, _crosstalk_dac(XT_INTO_L_DB, XT_INTO_R_DB), fs=192000)
    res = meas.run("aes17.crosstalk", _inp(parts, analyzer=_clean_char(parts["xt:997:L"])))
    _readable(res)
    for ch in "LR":
        head = res.reading("crosstalk", ch)
        assert head.named == "" and head.label == A.XT_WORST_LABEL and A.XT_WORST_NOTE in head.notes
        assert res.reading("crosstalk:997", ch).named.endswith("AES17 6.5.2")


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 4.1, 4.4, 4.5]: the conditions as departures
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def _cond_parts():
    """The parts of a ladder [AES17 6.2.1, 6.2.6], a phase sweep point [AES17 6.2.7] and a THD+N tone
    [AES17 6.3.1]."""
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    parts = {f"ladder:{d}": _part(f"ladder:{d}", _sine(48000, level=float(d)), dac) for d in (-20, -6, -1, 0)}
    parts["t20"] = parts["ladder:-20"]
    parts["f:997:-20"] = parts["ladder:-20"]
    parts["t1"] = parts["ladder:-1"]
    return parts


def _cond_runs(parts, dac):
    """(procedure, reading) -> departures, for max_levels' L1 and L2, phase_between and thdn."""
    inp = _inp(parts, dac=dac, l2=2.0)
    out = {}
    for proc, key, ch in (("aes17.max_levels", "l1Dbfs", "L"), ("aes17.max_levels", "l2V", "L"),
                          ("aes17.phase_between", "phaseBetween:997", ""), ("aes17.thdn", "thdn", "L")):
        r = meas.run(proc, inp).reading(key, ch)
        assert r is not None and not r.is_dash, (proc, key)
        out[(proc, key)] = r
    return out


def _by(deps, clause):
    return [d for d in deps if d.startswith(f"AES17 {clause}:")]


def test_conditions_stated_and_met_depart_nowhere(_cond_parts):
    runs = _cond_runs(_cond_parts, {})
    for k, r in runs.items():
        for clause in ("4.1", "4.4", "4.5"):
            assert not _by(r.departures, clause), (k, r.departures)
    assert A.condition_departures({"dac": STATED}) == [] and A.condition_departures({"dac": STATED}, emphasis=True) == []
    for em in ("No emphasis control", "Off, as the maker recommends", "On, as the maker recommends"):
        assert A.condition_departures({"dac": {**STATED, "emphasis": em}}, emphasis=True) == [], em
    # the edges of 23 ± 5 °C [AES17 4.1] and the 5 minutes of [AES17 4.5] are met
    for t in (18.0, 28.0):
        assert A.condition_departures({"dac": {**STATED, "temperatureC": t}}) == [], t


def test_temperature_not_stated_or_outside_departs_by_4_1_on_every_reading(_cond_parts):
    absent = {k: v for k, v in STATED.items() if k != "temperatureC"}
    assert A.condition_departures({"dac": absent}) == [A.TEMPERATURE_NOT_STATED]
    for t in (0, 0.0, "", "warm", None):
        assert A.condition_departures({"dac": {**STATED, "temperatureC": t}}) == [A.TEMPERATURE_NOT_STATED], t
    runs = _cond_runs(_cond_parts, {"temperatureC": 0.0})
    for k, r in runs.items():
        assert _by(r.departures, "4.1") == [A.TEMPERATURE_NOT_STATED], (k, r.departures)
        assert not r.named.startswith("AES17"), k
    clause = "outside 23 ± 5 °C, the clause's range where the maker states none"
    for t, words in ((17.9, "17.9 °C"), (28.5, "28.5 °C"), (-3.0, "−3 °C")):
        got = A.condition_departures({"dac": {**STATED, "temperatureC": t}})
        assert got == [f"AES17 4.1: measured at {words}, {clause}"], (t, got)
    r = _cond_runs(_cond_parts, {"temperatureC": 30.0})[("aes17.thdn", "thdn")]
    assert _by(r.departures, "4.1") == [f"AES17 4.1: measured at 30 °C, {clause}"], r.departures


def test_a_temperature_just_outside_reads_outside():
    # rounded to 3 figures, 28.01 and 17.99 would print as 28 and 18 °C, the range's own edges, beside "outside"
    for t, words in ((28.01, "28.01 °C"), (17.99, "17.99 °C"), (28.0004, "28.0004 °C"), (-0.5, "−0.5 °C")):
        got = A.condition_departures({"dac": {**STATED, "temperatureC": t}})
        assert got and got[0].startswith(f"AES17 4.1: measured at {words}, outside"), (t, got)
    # 28 and 18 °C are inside, and depart nowhere
    for t in (28.0, 18.0, 27.99, 18.01):
        assert A.condition_departures({"dac": {**STATED, "temperatureC": t}}) == [], t


def test_the_makers_rated_temperature_range_takes_the_place_of_23_plus_or_minus_5(_cond_parts):
    lo_k, hi_k = A.TEMPERATURE_MAKER_KEYS
    rated = {**STATED, lo_k: 0.0, hi_k: 40.0}
    # [AES17 4.1], "unless otherwise specified by the manufacturer": 30 °C is inside a rated 0 to 40 °C
    for t in (30.0, 10.0, 40.0, 1.0):
        assert A.condition_departures({"dac": {**rated, "temperatureC": t}}) == [], t
    assert A.condition_departures({"dac": {**rated, "temperatureC": 41.0}}) == \
        ["AES17 4.1: measured at 41 °C, outside 0 to 40 °C, the maker's range"]
    assert A.condition_departures({"dac": {**rated, "temperatureC": 40.01}})[0].startswith(
        "AES17 4.1: measured at 40.01 °C, outside 0 to 40 °C")
    # one end alone, or the ends the wrong way round, is no range: the clause's 23 ± 5 °C
    for d in ({lo_k: 0.0}, {hi_k: 40.0}, {lo_k: 40.0, hi_k: 0.0}, {lo_k: "x", hi_k: 40.0}):
        got = A.condition_departures({"dac": {**STATED, **d, "temperatureC": 30.0}})
        assert got == ["AES17 4.1: measured at 30 °C, outside 23 ± 5 °C, the clause's range where the maker states "
                       "none"], (d, got)
    # through a procedure: a reading at 30 °C keeps the standard's name with the maker's range, loses it without
    st = {"temperatureC": 30.0, lo_k: 0.0, hi_k: 40.0}
    assert not _by(_cond_runs(_cond_parts, st)[("aes17.thdn", "thdn")].departures, "4.1")


def test_warm_up_not_stated_or_short_departs_by_4_5(_cond_parts):
    absent = {k: v for k, v in STATED.items() if k != "warmupMin"}
    assert A.condition_departures({"dac": absent}) == [A.WARMUP_NOT_STATED]
    runs = _cond_runs(_cond_parts, {"warmupMin": None})
    for k, r in runs.items():
        assert _by(r.departures, "4.5") == [A.WARMUP_NOT_STATED], (k, r.departures)
    short = A.condition_departures({"dac": {**STATED, "warmupMin": 2.0}})
    assert short == ["AES17 4.5: the warm-up stated, 2 min, is under 5 min, the clause's period where the maker "
                     "states none"], short
    # 0 is "not stated", as for the temperature: neither a warm-up of no minutes nor met by anything
    for w in (0, 0.0):
        assert A.condition_departures({"dac": {**STATED, "warmupMin": w}}) == [A.WARMUP_NOT_STATED], w
    assert A.condition_departures({"dac": {**STATED, "warmupMin": 0.0, A.WARMUP_MAKER_KEY: 0.0}}) == \
        [A.WARMUP_NOT_STATED]
    # the maker's own period, where the settings carry one, is the measure [AES17 4.5]: longer or shorter than
    # 5 minutes
    assert _by(A.condition_departures({"dac": {**STATED, "warmupMin": 10.0, A.WARMUP_MAKER_KEY: 30.0}}), "4.5") == \
        ["AES17 4.5: the warm-up stated, 10 min, is under 30 min, the maker's period"]
    assert A.condition_departures({"dac": {**STATED, "warmupMin": 2.0, A.WARMUP_MAKER_KEY: 2.0}}) == []


def test_emphasis_not_stated_departs_by_4_4_on_the_clauses_that_name_it(_cond_parts):
    assert A.EMPHASIS_CLAUSES == ("6.2.1", "6.2.6", "6.2.7")
    for dac in ({"emphasis": "Not stated"}, {"emphasis": None}, {"emphasis": ""}):
        runs = _cond_runs(_cond_parts, dac)
        for k in (("aes17.max_levels", "l1Dbfs"), ("aes17.max_levels", "l2V"), ("aes17.phase_between",
                                                                                 "phaseBetween:997")):
            assert _by(runs[k].departures, "4.4") == [A.EMPHASIS_UNSTATED], (dac, k, runs[k].departures)
            assert runs[k].named.startswith("by the method of AES17"), k
        # a clause that names no emphasis: nothing by [AES17 4.4] (6.2.1, 6.2.6 and 6.2.7 name it; 6.3.1 does not)
        assert not _by(runs[("aes17.thdn", "thdn")].departures, "4.4"), dac
    # the key absent reads as not stated
    absent = {k: v for k, v in STATED.items() if k != "emphasis"}
    assert A.condition_departures({"dac": absent}, emphasis=True) == [A.EMPHASIS_UNSTATED]
    assert A.condition_departures({"dac": absent}) == []


def test_a_stated_emphasis_setting_is_said_on_each_reading_of_the_clauses_that_name_it(_cond_parts):
    # [design errata E11]: where dac.emphasis states the setting, each reading of [AES17 6.2.1, 6.2.6, 6.2.7] says
    # which setting it was taken with, not only the run's record row; other clauses and an unstated setting say none
    keys = (("aes17.max_levels", "l1Dbfs"), ("aes17.max_levels", "l2V"), ("aes17.phase_between", "phaseBetween:997"))
    for em, how in (("Off, as the maker recommends", "setting off, as the maker recommends"),
                    ("On, as the maker recommends", "setting on, as the maker recommends"),
                    ("No emphasis control", "setting: none, the DAC having no emphasis control")):
        runs = _cond_runs(_cond_parts, {"emphasis": em})
        for k in keys:
            clause = {"l1Dbfs": "6.2.1", "l2V": "6.2.6"}.get(k[1], "6.2.7")
            want = A.EMPHASIS_TAKEN_WORDS.format(how=how, clause=clause)
            assert runs[k].notes.count(want) == 1, (em, k, runs[k].notes)
            assert f"emphasis {how}" in want
        assert not any("emphasis" in n for n in runs[("aes17.thdn", "thdn")].notes), em
    for em in ("Not stated", "Off (supplementary)"):
        runs = _cond_runs(_cond_parts, {"emphasis": em})
        for k in keys:
            assert not any(n.startswith("taken with the DAC's emphasis") for n in runs[k].notes), (em, k)


def test_a_supplementary_emphasis_setting_marks_every_reading(_cond_parts):
    # [AES17 4.4] allows a result at another setting, clearly marked supplementary: a mark, not a departure, so the
    # reading keeps the name it has at the recommended position
    plain = _cond_runs(_cond_parts, {"emphasis": "Off, as the maker recommends"})
    for em, how in (("Off (supplementary)", "off"), ("On (supplementary)", "on")):
        want = A.EMPHASIS_SUPPLEMENTARY_WORDS.format(how=how)
        assert "supplementary result" in want and f"emphasis {how}," in want
        assert A.condition_departures({"dac": {**STATED, "emphasis": em}}, emphasis=True) == []
        assert A.condition_notes({"dac": {**STATED, "emphasis": em}}) == [want]
        runs = _cond_runs(_cond_parts, {"emphasis": em})
        for k, r in runs.items():
            assert not _by(r.departures, "4.4"), (em, k, r.departures)
            assert r.departures == plain[k].departures and r.named == plain[k].named, k
            assert r.notes.count(want) == 1, (k, r.notes)
            assert "supplementary" in r.label and r.label != plain[k].label, (k, r.label)
            assert r.value == plain[k].value, k
    # a reading named under the standard reads "(AES17 <clause>, supplementary)"
    thdn = _cond_runs(_cond_parts, {"emphasis": "On (supplementary)"})[("aes17.thdn", "thdn")]
    assert thdn.label.endswith(", supplementary)") and "AES17 6.3.1" in thdn.label, thdn.label
    # not supplementary: nothing marked
    for em in ("No emphasis control", "Off, as the maker recommends", "Not stated", None):
        assert A.condition_notes({"dac": {**STATED, "emphasis": em}}) == [], em
        assert not any("supplementary" in r.label for r in _cond_runs(_cond_parts, {"emphasis": em}).values()), em


def test_mark_supplementary_on_labels_of_either_module():
    st = {"dac": {**STATED, "emphasis": "Off (supplementary)"}}
    res = Result("aes17more.x", readings=[
        Reading(key="a", label="THD+N (AES17 6.3.1)", value=-90.0, unit="dB", named="AES17"),
        Reading(key="b", label="Difference products", value=-100.0, unit="dB", named="AES17 6.4.1"),
        Reading(key="c", label="Wide band (L)", value=None, unit="dB", reason="not measured")])
    got = A.mark_supplementary(res, st)
    assert [r.label for r in got.readings] == ["THD+N (AES17 6.3.1, supplementary)",
                                               "Difference products (supplementary)",
                                               "Wide band (L) (supplementary)"]
    assert got.record["aes17Supplementary"] == A.condition_notes(st)
    again = A.mark_supplementary(got, st)                        # once only
    assert [r.label for r in again.readings] == [r.label for r in got.readings]
    assert all(len(r.notes) == 1 for r in again.readings)
    # dac.meas.run marks the AES17 modules only
    import dac.meas as MEAS
    assert MEAS.AES17_MODULES == ("aes17", "aes17more")


def test_the_existing_4_2_and_5_1_3_departures_are_unchanged(_cond_parts):
    t1 = _cond_parts["t1"]
    got = A.run_departures(_inp({"t1": t1}, dac={"supply": ""}), t1)
    assert got[0] == "AES17 4.2: the DAC's supply is not stated"
    assert not any(d.startswith(("AES17 4.1", "AES17 4.4", "AES17 4.5")) for d in got), got
    usb = A.run_departures(_inp({"t1": t1}, dac={"supply": "USB bus power"}), t1)
    assert usb[0].startswith("AES17 4.2: powered from the USB bus")
    undith = signals.make(spec("sine", 48000, bits=24, level=-1.0, freq=997.0, dither="off"))
    p = _part("t1", undith, SimulatedDac(filter="sharp", noise_v=2e-6))
    assert "AES17 5.1.3: the stimulus is not dithered" in A.run_departures(_inp({"t1": p}), p)
    # with nothing stated at all, [AES17 4.2, 4.1, 4.5] print, in that order, and 4.4 only where the clause names
    # emphasis
    bare = MeasInput(parts={"t1": t1}, settings={"dac": {}}, l1_dbfs=0.0)
    got = A.run_departures(bare, t1)
    heads = [d.split(":")[0] for d in got if d.startswith(("AES17 4.1", "AES17 4.2", "AES17 4.4", "AES17 4.5"))]
    assert heads == ["AES17 4.2", "AES17 4.1", "AES17 4.5"], got
    assert "AES17 4.4" in [d.split(":")[0] for d in A.run_departures(bare, t1, emphasis=True)]
