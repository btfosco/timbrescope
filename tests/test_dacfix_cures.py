"""What a closing read of the DAC corrections found: a dynamic range made by the analyzer's own distortion, volts at the device
held against the input's clip point, a level whose input range was not saved, a saved level held against a capture on another
range, an L2 whose L1 is not known, levels taken by a step's name, and the smallest slip where the slip raises the median it is
held against. Expected values are worked out by hand in each test; simulated analyzer and DAC only."""
import dataclasses
import importlib
import math

import numpy as np
import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_aes17_more as TM
import tests.test_dac_beyond_spectra as TS
import tests.test_dac_checks as TK
import tests.test_dac_pathcheck as TP
from dac import capture as CP
from dac import meas
from dac import names as NM
from dac import pathcheck as PC
from dac.capture import Characterisation
from dac.clock import coherent as C
from dac.meas import dsd as D
from dac.model import ClockFit, GridRecord
from dac.sim.dac import SimulatedDac

_native_dir = TA._native_dir
_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
native, streams = _DOP.native, _DOP.streams
FS = 192000


# ---- 1a: the analyzer's own distortion in a dynamic range -----------------------------------------------------------------------

def _with_line(part, hz, dbv):
    """The part with a line of the analyzer's at hz, dbv RMS, on both inputs."""
    g = part.grid
    y = math.sqrt(2.0) * 10.0 ** (dbv / 20.0) * np.cos(2.0 * np.pi * hz * np.arange(len(g.left)) / g.fs + 1.0)
    g = dataclasses.replace(g, left=np.asarray(g.left) + y, right=np.asarray(g.right) + y)
    return dataclasses.replace(part, grid=g, split=C.split(g, part.sent))


def _own(third, noise=-116.0, others=-150.0):
    """The analyzer's noise, and its harmonics for a tone 60 dB under the 0 dBV range; third None: that one not known."""
    row = {str(h): others for h in range(2, 21)}
    row.pop("3") if third is None else row.update({"3": third})
    return Characterisation(noise_dbv={f"0|{FS}": {"L": noise, "R": noise}},
                            harmonics={f"0|{u}": {c: dict(row) for c in "LR"} for u in (50, 70)}).to_json()


@pytest.fixture(scope="module")
def t60():
    """Full scale 1 V, so the tone is at -60 dBV, on the 0 dBV range; the DAC adds nothing of its own."""
    return TA._part("t60", TA._sine(level=-60.0), SimulatedDac(filter="sharp", full_scale_v=1.0, noise_v=0.0), fs=FS, rng=0)


DR = (("aes17.dynamic_range", "dynamicRangeUnweighted", TA._inp, {"l2": 1.0}), ("aes17.dynamic_range", "dynamicRange", TA._inp, {"l2": 1.0}),
      ("spectra.x3_variants", "drUnweighted", TS._inp, {"l2_v": 1.0, "l1_dbfs": 0.0}),
      ("spectra.x3_variants", "drA", TS._inp, {"l2_v": 1.0, "l1_dbfs": 0.0}), ("checks.k1_analyzer", "k1DynamicRange", TK._inp, {"l2": 1.0}))


@pytest.mark.parametrize("proc, key, make, kw", DR)
def test_a_dynamic_range_made_by_the_analyzers_distortion_is_not_verified(t60, proc, key, make, kw):
    """The analyzer's third harmonic, -40 dBc of a -60 dBV tone, is -100 dBV: 16 dB over its noise of -116 dBV, and all there is."""
    part = _with_line(t60, 3.0 * t60.sent.lines[0].freq, -100.0)

    def read(char):
        r = meas.run(proc, make({"t60": part}, analyzer=char, record={"l2BasisRange": {"": 0}}, **kw)).reading(key, "L")
        assert not r.is_dash, r
        return r
    r = read(_own(-40.0))
    assert r.standing.word == "limited by the analyzer" and abs(r.standing.margin_db) < 0.3 and r.bound == ">", (r.words(), r.standing)
    if key.endswith("Unweighted"):
        # -100 dBV and the noise's -116 dBV as powers: 99.9 dB; the DAC's may be cancelled by it, so over 99.9 dB and 100 dB as
        # amplitudes, 20 lg (1 / (1.013e-5 + 1e-5)) = 93.9 dB
        assert r.standing.own_db == pytest.approx(99.89, abs=0.02) and r.value == pytest.approx(93.9, abs=0.1), (r.value, r.standing)
    # that harmonic not characterised: never verified, and no bound
    r = read(_own(None))
    assert r.standing.word == "not judged" and r.bound is None, (r.words(), r.standing)


def test_a_dynamic_range_well_over_the_analyzers_noise_and_distortion_stays_verified(t60):
    """A line of the DAC's 40 dB over the analyzer's own at the same place: as before."""
    part = _with_line(t60, 3.0 * t60.sent.lines[0].freq, -80.0)
    r = meas.run("aes17.dynamic_range", TA._inp({"t60": part}, l2=1.0, analyzer=_own(-60.0), record={"l2BasisRange": {"": 0}})
                 ).reading("dynamicRangeUnweighted", "L")
    # the analyzer's: -120 dBV and -116 dBV as powers, -114.5 dBV; 80 dB against 114.5 dB
    assert r.standing.word == "verified" and r.standing.margin_db == pytest.approx(34.5, abs=0.1) and r.bound is None, r.standing


# ---- 1b: volts at the analyzer's input against its clip point --------------------------------------------------------------------

def test_the_ultrasonic_noise_is_held_against_the_clip_point_at_the_input(streams):
    """What reads -30 dBV at the device is -10 dBV at the input behind 20 dB of gain, and -50 dBV behind an attenuator."""
    p = _DOP.Player(_DOP._dac()).part("dsd:t20", streams["dsd:t20"])
    p.capture.input_range = 0
    clip = CP.clip_point_dbv(0)

    def read(path):
        inp = dataclasses.replace(_DOP._inp({"dsd:t20": p}), settings={"dac": {}, "mainsHz": 50.0, "path": path})
        return meas.run("dsd.s12_lowpass", inp).reading("ultraAtInput:dsd:t20", "L")
    plain = read({"extL": 0.0, "extR": 0.0})
    x = np.asarray(p.capture.left)
    f = np.fft.rfftfreq(len(x), 1.0 / FS)
    X = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2 * 2.0 / len(x) ** 2 / 0.375
    want = 10.0 * math.log10(float(np.sum(X[(f >= 20000.0) & (f <= 0.45 * FS)]))) - clip
    assert plain.value == pytest.approx(want, abs=0.3)
    up = read({"extL": 20.0, "extR": 0.0})
    assert up.value == pytest.approx(plain.value + 20.0, abs=1e-9) and any("with a Probe / preamp gain of +20 dB" in n for n in up.notes), up.notes
    assert read({"extL": -20.0, "extR": 0.0}).value == pytest.approx(plain.value - 20.0, abs=1e-9)
    lost = read({})
    assert lost.is_dash and "did not save whether a preamplifier or an attenuator" in lost.reason, lost


# ---- 2a: a level saved without its input range -------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def ladder():
    dac = {"filter": "sharp", "noise_v": 2e-6}
    return {f"ladder:{lv}": TA._part(f"ladder:{lv}", TA._sine(level=float(lv)), SimulatedDac(**dac), rng=0) for lv in (-40, -10, 0)}


def _level(parts, char=None, **dl):
    dl = {"l1Dbfs": 0.0, "l2V": dl["l2VByChannel"]["L"], **dl}
    return meas.run("path.level", TA._inp(parts, analyzer=char, record={"earlierL2V": dl["l2VByChannel"], "dacLevels": dl})).checks[0]


@pytest.mark.parametrize("known", (False, True))
def test_a_level_saved_without_its_input_range_confirms_nothing(ladder, known):
    """This run's levels are on the 0 dBV range. The earlier check's figures are the same, but an earlier version did not save
    the range: read on +6 dBV they would be another level."""
    char = TA._char(range_steps_db={"0|6": 0.4}) if known else None
    now = meas.run("aes17.max_levels", TA._inp(ladder))
    l2, g = now.record["l2VByChannel"], {c: now.reading("gainDbVfs", c).value for c in "LR"}
    at0 = {"L": 0, "R": 0, "": 0}
    ok = _level(ladder, char, l2VByChannel=l2, l2BasisRange=at0, gainDbVfsByChannel=g, gainBasisRange=0)
    assert ok.word == "confirmed" and "characterised step" not in ok.detail, ok.detail
    for kept in ({"l2BasisRange": at0}, {"gainBasisRange": 0}, {}):
        pc = _level(ladder, char, l2VByChannel=l2, gainDbVfsByChannel=g, **kept)
        assert pc.word == "cannot tell" and "made with an earlier version" in pc.detail and "Run the DAC check again" in pc.detail, pc.detail
        assert set(pc.reasons.values()) == {"range-not-saved"}, pc.reasons
    # moved by more than a range's step could: failed as before
    off = {c: v * 1.2 for c, v in l2.items()}
    assert _level(ladder, char, l2VByChannel=off).word == "failed"


def test_a_figure_re_an_l2_saved_without_its_range_departs(t60):
    def deps(record):
        res = meas.run("aes17.dynamic_range", TA._inp({"t60": t60}, l2=1.0, record=record))
        return [d for d in res.reading("dynamicRange", "L").departures if "compared without a correction" in d]
    assert deps({"l2BasisRange": {"": 0}}) == []
    got = deps({})
    assert len(got) == 1 and got[0].startswith("AES17 5.2.11: the input range of the maximum output level (L2) is not known"), got


# ---- 2b: a saved level and a capture on another range --------------------------------------------------------------------------------

STEP = TA._char(range_steps_db={"6|12": 0.4})
GAIN_2V = 20.0 * math.log10(2.0)


@pytest.fixture(scope="module")
def sublsb():
    """-110 dBFS of a 2 V DAC, on the +12 dBV range."""
    p = TP._part("sublsb", TP._make("sublsb", freq=TP.TONE), fit="unity")
    p.capture.input_range = 12
    return p


def test_the_sub_lsb_tone_is_read_against_the_gain_on_its_own_range(sublsb):
    """The +6 dBV range reads 0.4 dB less than +12 dBV: the 2 V gain was saved as 0.4 dB under 2 V."""
    def read(basis, char):
        rec = {"gainDbVfsByChannel": {c: GAIN_2V - (0.4 if basis == 6 else 0.0) for c in "LR"}}
        if basis is not None:
            rec["gainBasisRange"] = basis
        res = meas.run("path.sublsb", TA._inp({"sublsb": sublsb}, analyzer=char, record=rec))
        return res.checks[0], res.reading("subLsbToneDbfs")
    pc, one_range = read(12, None)
    assert one_range.value == pytest.approx(-110.0, abs=0.2) and pc.figures["way"] == "clean" and not one_range.notes, one_range
    pc, r = read(6, STEP)
    assert r.value == pytest.approx(one_range.value, abs=1e-9) and pc.figures["way"] == "clean", (r.value, pc.detail)
    for basis, char, says, code in ((6, None, "The step between the +6 dBV and +12 dBV ranges is not characterised", "range-step-unknown"),
                                    (None, STEP, "earlier version", "range-not-saved")):
        pc, r = read(basis, char)
        assert pc.word == "cannot tell" and pc.figures["way"] == "level not known" and says in pc.detail, pc.detail
        assert NM.path_reason("sublsb", pc.word, pc.figures) == code
        assert any("compared without a correction" in n and says in n for n in r.notes), r.notes


@pytest.fixture(scope="module")
def low():
    """The dither check's signals but the N-bit tone, which would give the scale itself; on the +12 dBV range."""
    ps = {n: p for n, p in TP._low_parts(None).items() if n != "n"}
    for p in ps.values():
        p.capture.input_range = 12
    return ps


def test_the_dither_check_holds_each_signal_against_the_gain_on_its_range(low):
    def read(char):
        rec = {"gainDbVfsByChannel": {c: GAIN_2V - 0.4 for c in "LR"}, "gainBasisRange": 6}
        return meas.run("path.dither", TA._inp(low, analyzer=char, record=rec)).checks[0].figures
    assert read(STEP)["seen"]["shift"] == pytest.approx(0.0, abs=0.1)
    assert "shift" not in read(None)["seen"]


def _dop(p, l2, basis, char, l1=0.0, gain=None):
    rec = {"l2VByChannel": {"L": l2, "R": l2}}
    if basis is not None:
        rec["l2BasisRange"] = {"L": basis, "R": basis, "": basis}
    if gain is not None:
        rec.update(gainDbVfsByChannel={"L": gain, "R": gain}, gainBasisRange=basis)
    inp = dataclasses.replace(_DOP._inp({p.name: p}), record=rec, l2_v=l2, l1_dbfs=l1, analyzer=char)
    off = D.s1_reference(inp).reading("dsdOffsetDb", "L")
    return [meas.run("path.dop", inp).checks[0], D.s11_lock(inp).checks[0]], off


def test_a_dop_offset_is_read_with_both_levels_on_one_range(streams):
    """The DAC decodes 0 dB SA-CD at 2 V; its PCM full scale is 2 V less 1.2 dB, a true offset of +1.2 dB, past the 1 dB allowed.
    Read on +12 dBV, 0.4 dB over +6 dBV where the DSD tone is read: 2 V less 0.8 dB was saved, and +0.8 dB read."""
    p = _DOP.Player(_DOP._dac()).part("dsd:t20", streams["dsd:t20"])
    p.capture.input_range = 6
    l2 = 2.0 * 10.0 ** (-0.8 / 20.0)
    for char, l2_v, off, words in ((STEP, l2, 1.2, "cannot tell"), (STEP, 2.0 * 10.0 ** (0.4 / 20.0), 0.0, "confirmed")):
        pcs, r = _dop(p, l2_v, 12, char)
        assert r.value == pytest.approx(off, abs=0.05) and any("−0.4 dB correction for the characterised step between the +12 dBV and +6 dBV input ranges" in n for n in r.notes), r
        assert [pc.word for pc in pcs] == [words] * 2, pcs[0].detail
    # by the gain too, which never confirms
    assert _dop(p, 1.0, 12, STEP, l1=-3.0, gain=GAIN_2V - 0.8)[1].value == pytest.approx(1.2, abs=0.05)
    # the step not known, or the range not saved: the 2 V that would confirm does not
    for basis, char, code in ((12, None, "range-step-unknown"), (None, STEP, "range-not-saved")):
        pcs, r = _dop(p, 2.0, basis, char)
        for pc in pcs:
            assert pc.word == "cannot tell" and NM.path_reason("dop", pc.word, pc.figures) == code, pc.detail
        assert not r.is_dash and ("not characterised" in r.notes[0] or "earlier version" in r.notes[0]), r.notes
    assert _dop(p, 2.0, 6, None)[0][0].word == "confirmed"        # one range: no step is needed


# ---- 2c: an L2 whose L1 is not known ---------------------------------------------------------------------------------------------------

def test_l2_alone_is_no_measured_full_scale(streams):
    p = _DOP.Player(_DOP._dac()).part("dsd:t20", streams["dsd:t20"])
    pc = _dop(p, 2.0, 12, None, l1=None)[0][0]
    assert pc.word == "cannot tell" and "the maximum input level is not known" in pc.detail, pc.detail
    assert pc.figures["channels"]["L"]["fullScaleV"] == pytest.approx(2.0) and pc.figures["channels"]["L"]["fullScaleMeasured"] is False
    assert NM.path_reason("dop", pc.word, pc.figures) == "dop-level-estimated"
    assert _dop(p, 2.0, 12, None, l1=0.0)[0][0].word == "confirmed"


# ---- 3: levels as sent --------------------------------------------------------------------------------------------------------------------

def _sent_at(part, left_db, right_db=None):
    """The part with the level its signal holds moved on each channel, its description as asked."""
    by = {"L": left_db, "R": left_db if right_db is None else right_db}
    lines = tuple(dataclasses.replace(ln, amp=ln.amp * 10.0 ** (by[ln.channel] / 20.0)) for ln in part.sent.lines)
    return dataclasses.replace(part, sent=dataclasses.replace(part.sent, lines=lines))


def _lin(name, level, moved=(0.0, 0.0)):
    """A step asked at `level` and sent, by a linear DAC played, moved on each channel."""
    p = TM._part(f"lin:{name}", TM._sig("sine", freq=997.0, level=level), SimulatedDac(noise_v=1e-7))
    k = {c: 10.0 ** (m / 20.0) for c, m in zip("LR", moved)}
    g = dataclasses.replace(p.grid, left=np.asarray(p.grid.left) * k["L"], right=np.asarray(p.grid.right) * k["R"])
    p = _sent_at(p, *moved)
    return dataclasses.replace(p, grid=g, split=C.split(g, p.sent))


def test_the_ladder_stands_at_the_levels_sent():
    """-5 and -10.2 dBFS on the left, -10 on the right: a linear DAC reads no deviation, and the left's step is 5.2 dB."""
    parts = {"lin:-5": _lin(-5, -5.0), "lin:-10": _lin(-10, -10.0, (-0.2, 0.0))}
    res = meas.run("aes17more.gain_nonlinearity", TM._inp(parts, l1_dbfs=0.0))
    for ch, off in (("L", True), ("R", False)):
        r = TM._get(res, "gainNonlinearity:-10", ch)
        assert r.value == pytest.approx(0.0, abs=0.01), (ch, r.value)
        for key in ("gainNonlinearity:-10", "gainNonlinearity"):
            deps = TM._get(res, key, ch).departures
            assert any("steps of up to 5.2 dB, not 5 dB at most" in d for d in deps) == off, (ch, key, deps)
            assert any("the −10 dB step was sent at −10.2 dB re L1" in d for d in deps) == off, (ch, key, deps)
        assert [round(x, 6) for x in next(s for s in res.series if s.channel == ch).x] == [-5.0, -10.2 if off else -10.0]


def test_a_step_named_right_and_described_wrong_is_no_step_of_the_clause():
    """Described and sent at -10.2 dBFS under the name of the -10 dB step."""
    res = meas.run("aes17more.gain_nonlinearity", TM._inp({"lin:-5": _lin(-5, -5.0), "lin:-10": _lin(-10, -10.2)}, l1_dbfs=0.0))
    r = TM._get(res, "gainNonlinearity:-10", "L")
    assert r.value == pytest.approx(0.0, abs=0.01) and any("5.2 dB, not 5 dB" in d for d in r.departures), r


def test_low_level_modulation_is_held_to_the_levels_sent():
    parts = {f"lowmod:{db}": TM._part(f"lowmod:{db}", TM._sig("sine", freq=41.0, level=float(db)), SimulatedDac(noise_v=3e-5, seed=i + 1),
                                      seed=i + 1) for i, db in enumerate((-40, -50, -60))}

    def deps(**moved):
        ps = {n: _sent_at(p, *moved[n[7:]]) if n[7:] in moved else p for n, p in parts.items()}
        res = meas.run("aes17more.noise_mod_low", TM._inp(ps, l1_dbfs=0.0))
        return {c: [d for d in TM._get(res, "noiseModLow", c).departures if d.startswith("AES17 6.4.5: ") and "idle" not in d] for c in "LR"}
    assert deps() == {"L": [], "R": []}
    got = deps(**{"-50": (-0.2, 0.0)})
    assert got["R"] == [] and any("steps of up to 10.2 dB" in d for d in got["L"]) and any(
        "the −50 dB level was sent at −50.2 dB re L1" in d for d in got["L"]), got
    got = deps(**{"-40": (0.0, 0.3)})
    assert got["L"] == [] and any("the levels start at −39.7 dB re L1, not −40 dB" in d for d in got["R"]), got


@pytest.mark.parametrize("n, left, right, says", (
    (0, 0.0, 0.0, []), (1, -0.2, -0.2, ["the tone at −6.2 dB re L1, not −6 dB", "1 of 3 readings did not use the tone that the clause specifies"]),
    (2, 0.0, -0.02, ["the tone at −6.02 dB re L1 on R, not −6 dB", "1 of 3 readings did not use the tone that the clause specifies"])))
def test_every_stability_reading_is_held_to_its_level(n, left, right, says):
    base = TM._part("stab:0", TM._sig("sine", freq=997.0, level=-6.0), SimulatedDac(seed=1))
    parts = {f"stab:{k}": dataclasses.replace(base, name=f"stab:{k}", capture=dataclasses.replace(base.capture, meta={"atS": 60.0 * k}))
             for k in range(3)}
    parts[f"stab:{n}"] = _sent_at(parts[f"stab:{n}"], left, right)
    res = meas.run("aes17more.gain_stability", TM._inp(parts, l1_dbfs=0.0))
    got = [d for d in TM._get(res, "gainStability", "L").departures if "6.2.5" in d and "hour" not in d]
    assert got == [f"AES17 6.2.5: {s}" for s in says], got


def test_signal_modulation_is_held_to_the_level_sent_not_the_one_asked_for():
    part = TM._part("sigmod", TM._sig("sigmod", level=-5.0), SimulatedDac())

    def deps(p):
        res = meas.run("aes17more.signal_mod_noise", TM._inp({"sigmod": p}))
        return {c: [d for d in TM._get(res, "sigModNoise", c).departures if d.startswith("AES17 6.4.4: the tone")] for c in "LR"}
    assert deps(part) == {"L": [], "R": []}
    assert deps(_sent_at(part, -0.2, 0.0)) == {"L": ["AES17 6.4.4: the tone at −5.2 dBFS, not −5 dBFS"], "R": []}


def test_the_dynamic_range_tone_is_held_to_the_level_sent(t60):
    res = meas.run("aes17.dynamic_range", TA._inp({"t60": _sent_at(t60, -0.2, 0.0)}, l2=1.0))
    got = {c: [d for d in res.reading("dynamicRange", c).departures if d.startswith("AES17 6.4.1: the tone at")] for c in "LR"}
    assert len(got["L"]) == 1 and "−60.2 dB" in got["L"][0] and got["R"] == [], got


# ---- 4: the smallest slip a record can show ----------------------------------------------------------------------------------------------

OFFSETS = (0.0, 0.04, 0.06, 0.08, 0.10, 0.14)


@pytest.fixture(scope="module")
def pcm_t0():
    return TM._part("t0", TM._sig("sine", freq=997.0, level=0.0), SimulatedDac())


def _periods(part, x):
    """A record of six periods of 480 frames at 48 kHz."""
    g = GridRecord(fs=48000, left=x, right=x, start_t=0.0, period=480, periods=6, fit=ClockFit.of(48000, 48000, a0=0.0, source="unity"))
    return PC._period_bursts(dataclasses.replace(part, grid=g), "L")


def _slipped(frames, at=1440, offsets=OFFSETS):
    """A 1 kHz sine of peak 1 with each period's own offset, `frames` late from sample `at` on."""
    n = np.arange(2880)
    return np.sin(2.0 * np.pi * (n - frames * (n >= at)) / 48.0) + np.repeat(offsets, 480)


def test_the_medians_are_worked_out_again_with_the_slip_among_them(pcm_t0):
    """The differences' powers are 0.0016, 0.0004, 0.0004, 0.0004, 0.0016. One frame's slip adds (2 sin(pi / 48))^2 / 2 = 0.00856 to
    one of them, which makes the median 0.0016 and the limit 0.016: not caught. A slip of s frames is where
    2 sin^2(pi s / 48) reaches 0.016: s = 1.369, 28.5 us."""
    still = _periods(pcm_t0, _slipped(0.0))
    assert not still["flagged"]
    assert not _periods(pcm_t0, _slipped(1.0))["flagged"]
    assert 28.5e-6 <= still["smallestSlipS"] <= 28.5e-6 * 1.06, still["smallestSlipS"]
    for at in (1200, 1320, 1440, 1560, 1680):
        assert _periods(pcm_t0, _slipped(48000.0 * still["smallestSlipS"], at))["flagged"], at


def test_an_even_record_claims_what_it_shows(pcm_t0):
    """Equal steps of 0.02 between periods: the median stays 0.0004 whatever slips, and 2 sin^2(pi s / 48) reaches 0.004 at
    s = 0.684, 14.2 us."""
    got = _periods(pcm_t0, _slipped(0.0, offsets=(0.0, 0.02, 0.04, 0.06, 0.08, 0.10)))["smallestSlipS"]
    assert 14.2e-6 <= got <= 14.25e-6 * 1.06, got


def test_the_last_shift_is_tried_too():
    assert PC._least_shift(lambda s: s >= 100.0, 98.0, 100.0) == 100.0
    assert PC._least_shift(lambda s: s >= 101.0, 98.0, 100.0) is None
    assert PC._least_shift(lambda s: True, 101.0, 100.0) is None


# ---- 5: the step applied is said -----------------------------------------------------------------------------------------------------------

def test_the_level_check_names_the_step_it_applied(ladder):
    """This ladder on +12 dBV reads 0.4 dB over the earlier check's, on +6 dBV: the step between the ranges, so nothing moved."""
    parts = {n: dataclasses.replace(p, capture=dataclasses.replace(p.capture, input_range=12)) for n, p in ladder.items()}
    now = meas.run("aes17.max_levels", TA._inp(parts))
    down = 10.0 ** (-0.4 / 20.0)
    l2 = {c: v * down for c, v in now.record["l2VByChannel"].items()}
    g = {c: now.reading("gainDbVfs", c).value - 0.4 for c in "LR"}
    pc = _level(parts, STEP, l2VByChannel=l2, l2BasisRange={"L": 6, "R": 6, "": 6}, gainDbVfsByChannel=g, gainBasisRange=6)
    assert pc.word == "confirmed" and pc.detail.count("+0.4 dB correction for the characterised step between the +6 dBV and +12 dBV input ranges") == 4, pc.detail
