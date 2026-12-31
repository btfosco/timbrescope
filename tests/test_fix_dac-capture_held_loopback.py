"""[design 2.2, 11.2; AES17 5.2.11]: a loopback figure held from a quieter tone is no limit on the analyzer's own.

Nearer a range's top than any distance characterised, dac.capture holds the nearest figure. That figure comes from a
quieter tone, and the analyzer's own harmonics are usually larger nearer the top [design 2.2], so it may be far under
the analyzer's own at the tone in use: it is shown with where it was held from, and nothing is verified or bounded
against it. Planted: the analyzer's harmonics -160 dBc (and its noise -150 dBV) known only from 6 and 16 dB further
under the range than the tone; the control holds the same figures at a distance above the tone and one below it, so
the tone's figure is interpolated. PCM (AES17 6.3.1 and its harmonics), K1, DSD S3 and the modulation distortion
baseline [AES17 6.3.6]. Simulated DAC and analyzer only."""
import math

import numpy as np
import pytest

from conftest import need_native

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from dac import meas
from dac.capture import Characterisation, characterisation_from
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)
from conftest import run_native_dir  # noqa: E402

HS = tuple(range(2, 41))
HELD_DBC = -160.0
NOISE_DBV = -150.0


def _under(part, ch="L"):
    tone = max((lf for lf in part.split.lines[ch] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    return float(part.capture.input_range) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))


def _char(part, held):
    """The analyzer's harmonics at two distances: both further under than the tone (held), or one either side."""
    u = _under(part)
    us = (u + 6.0, u + 16.0) if held else (max(u - 6.0, 0.0), u + 16.0)
    rows = {c: {str(h): HELD_DBC for h in HS} for c in "LR"}
    rng, fs = part.capture.input_range, part.capture.fs
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": NOISE_DBV, "R": NOISE_DBV}},
                            harmonics={f"{rng}|{round(x, 3)}": rows for x in us}).to_json()


def _held_said(r):
    return r.standing is not None and "quieter tone" in r.standing.text


def test_the_lookup_marks_a_figure_held_nearer_the_top():
    ch = Characterisation(harmonics={"0|8": {"L": {"3": -130.0}}, "0|20": {"L": {"3": -126.0}}})
    lb = ch.loopback(0, 2.0, 3, "L")
    assert lb["dbc"] == -130.0 and lb["heldFromDb"] == 8.0 and lb["heldNearerTop"] is True
    assert "quieter" not in lb["words"] and "no limit" in lb["words"]
    assert ch.loopback(0, 10.0, 3, "L")["heldNearerTop"] is False


@pytest.fixture(scope="module")
def pcm():
    return TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6, a3=1e-4), fs=192000)


def test_pcm_thdn_and_harmonics_are_not_judged_against_a_held_figure(pcm):
    res = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, held=True)))
    TA._readable(res)
    for c in "LR":
        r = res.reading("thdn", c)
        assert r.standing.word == "not judged" and r.bound is None, (c, r.standing)
        assert any("quieter tone" in n for n in r.notes), r.notes
        h3 = res.reading("h3", c)          # seen, -94 dBc: 66 dB over the held figure, yet not verified by it
        assert h3.bound is None and h3.interval is None and h3.standing.word == "not judged", h3.standing
        assert _held_said(h3), h3.standing.text
        h5 = res.reading("h5", c)          # under the noise: no bound at the floor and the held figure summed
        assert h5.bound == "<" and h5.interval is None and h5.standing.word == "not judged", h5.standing
        assert _held_said(h5), h5.standing.text
    ok = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, held=False)))
    for c in "LR":
        assert ok.reading("thdn", c).standing.word == "verified"
        assert ok.reading("h3", c).standing.word == "verified"
        assert ok.reading("h5", c).standing.word == "bound"


@pytest.fixture(scope="module")
def k1():
    return TC._part("t1", TC._sine(-1.0), SimulatedDac(filter="sharp", noise_v=1e-6, a3=1e-4), fs=TC.T6_FS,
                    periods=1, seed=3)


def test_k1_is_not_judged_against_a_held_figure(k1):
    res = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(k1, held=True)))
    for c in "LR":
        r = res.reading("k1Thdn:t1", c)
        assert r.standing.word == "not judged" and r.bound is None, (c, r.standing)
        h3 = res.reading("k1H3:t1", c)
        assert h3.standing.word == "not judged" and h3.interval is None and _held_said(h3), h3.standing
        h5 = res.reading("k1H5:t1", c)
        assert h5.standing.word == "not judged" and h5.interval is None and _held_said(h5), h5.standing
        assert any("Held from" in n for n in h3.notes), h3.notes
    ok = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(k1, held=False)))
    for c in "LR":
        assert ok.reading("k1Thdn:t1", c).standing.word == "verified"
        assert ok.reading("k1H3:t1", c).standing.word == "verified"


@pytest.fixture(scope="module")
def dsd_t0(tmp_path_factory):
    import dac.native as N
    import tests.test_dac_dsd_meas as TD
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    part = TD.Player(TD._dac()).part("dsd:t0", TD._dsd("sine", 0.0, 1000.0))
    yield part, TD
    N.reset()
    mp.undo()


def _against_analyzer(st):
    if st.word != "limited by the test signal":
        return st.word
    return st.text.split("Against the analyzer (")[1].split(")")[0]


def test_dsd_s3_is_not_judged_against_a_held_figure(dsd_t0):
    part, TD = dsd_t0
    res = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=_char(part, held=True)))
    for c in "LR":
        r = res.reading("thdn", c)
        assert _against_analyzer(r.standing) == "not judged" and r.bound is None, (c, r.standing)
        h = res.reading("h3", c)
        assert _against_analyzer(h.standing) == "not judged" and h.interval is None, h.standing
        assert "quieter tone" in h.standing.text, h.standing.text
    ok = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=_char(part, held=False)))
    for c in "LR":
        assert _against_analyzer(ok.reading("thdn", c).standing) == "verified"


def _pair():
    """[AES17 6.3.6]'s pair on a clean DAC of 0.2 V full scale, the analyzer's noise -118 dBV."""
    from dac import signals
    from dac.capture import lowest_range, peak_dbv
    from dac.clock import coherent as C
    from dac.clock import resample as RS
    from dac.model import Capture, ClockFit, Part, spec
    from dac.sim.dac import capture, lines_of
    rate = fs = 48000
    sig = signals.make(spec("pair", rate, params={"name": "mod"}))
    dac = SimulatedDac(full_scale_v=0.2)
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int(math.ceil(sig.period / rate * fs * 1.001)) + 1024
    left, right = capture(dac, fs, 0.25, n, analyzer_noise_dbv=-118.0, seed=4)
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))))))
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta={})
    g = RS.to_grid(cap, ClockFit.of(fs, rate, a0=0.25, source="unity"), sig.period, rate, periods=1, kind="pcm")
    return Part(name="pair:mod", spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def test_a_held_modulation_distortion_baseline_is_shown_and_not_judged_against():
    from dac.capture import peak_dbv, under_range_db
    from dac.meas import aes17more as M
    from dac.model import MeasInput
    p = _pair()
    rng, fs = p.capture.input_range, p.capture.fs
    under = under_range_db(peak_dbv(float(np.max(np.abs(p.capture.left)))), rng)
    settings = {"dac": {"supply": "The maker's supply", "control": "No volume control", "bandEdge": 20000.0,
                        "notchQ": 3.0}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
    noise = [{"range": rng, "rate": fs, "L": -160.0, "R": -160.0}]

    def run(unders):
        imd = [{"range": rng, "underDb": u, "L": {"41": -170.0}, "R": {"41": -170.0}} for u in unders]
        cz = characterisation_from({"imdBaseline": imd, "noise": noise}).to_json()
        return M.mod_dist(MeasInput(parts={"pair:mod": p}, settings=settings, analyzer=cz))

    res = run((under + 6.0, under + 16.0))
    for c in "LR":
        r = res.reading("modDist", c)
        assert r.standing.word == "not judged" and r.bound is None and r.interval is None, r.standing
        assert any("quieter pair" in d for d in r.departures), r.departures
        own = res.reading("modDistAnalyzer", c)
        assert own is not None and not own.is_dash and any("held from" in n for n in own.notes), own
    ok = run((max(under - 6.0, 0.0), under + 16.0))
    for c in "LR":
        assert ok.reading("modDist", c).standing.word == "verified", ok.reading("modDist", c).standing
