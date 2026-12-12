"""[design T3] ([design 13.3], clock offsets) at the level of the procedures, the AES17 tone family: aes17.thdn,
aes17.dynamic_range and aes17.max_levels, and spectra.x2_figures from the same parts.

"Every measurement gives the same figures, within a tolerance fixed beforehand, at 0, +-0.01, +-0.1, +-1, +-50, +-200
and +-1000 parts in a million and at values that are not round; with drift inside a record of 0.001 to 0.1 parts in a
million; with slow random wander." Each part here is a simulated DAC (dac.sim.dac.SimulatedDac) on its own clock,
captured with the analyzer's white floor (dac.sim.dac.capture) and brought onto the DAC's grid by the program's own
analysis (dac.run.analyse_part, the clock fitted from the capture's own lines). Every offset of
dac.thresholds.OFFSETS_PPM is taken with drift of 0.01 ppm/s and wander of 0.01 ppm under 0.3 Hz; the two ends of T3's
drift (0.001 and 0.1 ppm/s) are taken at -123.7 ppm. The wander is chosen to be felt: over a record (0.25 to 1.6 s after
the play's start) its time error is about 11 ns in all, 1.2 ns once a straight line is taken off and 0.15 ns once a
quadratic is (tests/test_dac_blocks.py takes the same), where 0.001 ppm under 0.05 Hz would leave 0.006 ns after a line,
nothing that offset and drift do not already test; the test asserts it is not inert. The tolerances are fixed before
anything is read: the thresholds' OFFSET_TOL_TONE_DB for a tone's level, OFFSET_TOL_HARMONIC_DB for a harmonic and
OFFSET_TOL_NOISE_DB for noise ([design 13.3] T3; starting values of [design 15.2], to be set at the bench). The figures
compared are the program's own readings at 0 ppm, so nothing here rests on a published value; the one figure checked
against a source is the CCIR-RMS weighting's 1.67 dB on white noise [design Appendix B; design errata E13].

The test can fail: it also analyses one case at +50 ppm as if the clocks were one (the fault a broken clock fit would
make), and the same comparison flags every family.

tests/test_dac_cover_t3_more.py takes the rest of the families (aes17.response and thdn_vs_freq with tones at 20 Hz,
41 Hz and 20 kHz, crosstalk, idle noise, aes17more, spectra.x5_linearity and lowlevel.x8_offset) with this file's
helpers. The two files are split so that each stays under 20 seconds."""
import dataclasses
import math
import os

import numpy as np
import pytest

from dac import meas
from dac import signals
from dac import thresholds as T
from dac.capture import lowest_range, peak_dbv
from dac.model import Capture, MeasInput, spec
from dac.run import analyse_part, record_frames
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

RATE = 48000                 # the DAC's rate
FS = 48000                   # the analyzer's capture rate
T0 = 0.25                    # the capture starts this long after the play (the filter's start transient has gone)
DRIFT = 0.01                 # ppm/s, inside [design T3]'s 0.001 to 0.1
DRIFT_ENDS = (0.001, 0.1)    # [design T3]'s two ends, taken at DRIFT_AT
DRIFT_AT = -123.7
WANDER_PPM, WANDER_HZ = 0.01, 0.3     # slow random wander, as tests/test_dac_blocks.py takes it (see the docstring)
WANDER_FELT_NS = 1.0                  # what the wander must leave after a straight line over the record, at least
DAC_NOISE_V = 2e-6           # the DAC's own noise, 20 Hz to 20 kHz
ANALYZER_DBV = -116.0        # the analyzer's floor ([design 2.2]'s unit on 0 dBV), white
H3_DBC = -110.0              # the DAC's third harmonic on the -1 dBFS tone
SETTINGS = {"dac": {}, "mainsHz": 50.0}
CASES = tuple((float(p), DRIFT) for p in T.OFFSETS_PPM) + tuple((DRIFT_AT, d) for d in DRIFT_ENDS)


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The compiled resampler, if it is built at all, goes to a temporary folder, never under the home folder."""
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


# ---- helpers (tests/test_dac_cover_t3_more.py imports these) ---------------------------------------------------------

def a3_for(dbc: float, amp: float) -> float:
    """The cubic coefficient that puts the third harmonic dbc under the fundamental for a tone of peak amp (a
    fraction of full scale): y = x + a3 x^3 gives a3 amp^3 / 4 at 3f and amp + 3 a3 amp^3 / 4 at f (by
    cos^3 t = (3 cos t + cos 3t) / 4, computed here)."""
    r = 10.0 ** (dbc / 20.0)
    return 4.0 * r / (amp * amp * (1.0 - 3.0 * r))


def sig(kind="sine", *, rate=RATE, **kw):
    return signals.make(spec(kind, rate, **kw))


def sine(level, freq=997.0, **kw):
    return sig("sine", level=level, freq=freq, **kw)


def dac_at(ppm, drift=DRIFT, **kw):
    """The simulated DAC of every case: its clock at ppm with drift and slow wander, and a little noise of its own."""
    kw.setdefault("noise_v", DAC_NOISE_V)
    return SimulatedDac(ppm=ppm, drift_ppm_per_s=drift, wander_ppm=WANDER_PPM, wander_hz=WANDER_HZ, seed=3, **kw)


def made(name, s, dac, *, fs=FS, seconds=1.0, fit=None, single_clock=False, analyzer_dbv=ANALYZER_DBV):
    """s played on dac from time 0, captured from T0 for the frames dac.run takes for that reading, and analysed by
    dac.run.analyse_part (the clock from the capture's own lines; `fit` the session's, used only when those can't
    time it, as the runner does)."""
    dac.play(rate=s.spec.rate, bits=s.spec.bits, frames=s.frames, lines=lines_of(s), start_s=0.0)
    n = record_frames(seconds, s, fs)
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=analyzer_dbv, seed=7)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    cap = Capture(fs=fs, left=left, right=right, input_range=lowest_range(peak_dbv(peak)), overloaded=False,
                  spec=s.spec, digest=s.digest, meta={"mainsHz": SETTINGS["mainsHz"]})
    part = analyse_part(name, s, cap, fit=fit, single_clock=single_clock)
    assert part.split is not None, (name, cap.meta["analysis"].get("why"))
    return part


def inp(parts, **kw):
    kw.setdefault("settings", SETTINGS)
    kw.setdefault("l1_dbfs", 0.0)
    return MeasInput(parts=dict(parts), **kw)


def value(res, key, ch):
    """A reading's number; a dash (or a missing reading) is a failure of T3, which asks for the same figure."""
    r = res.reading(key, ch)
    assert r is not None, (res.procedure, key, ch, [x.key for x in res.readings])
    assert not r.is_dash, (res.procedure, key, ch, r.reason)
    return float(r.value)


def departures(figs, tol):
    """Every figure that departs from the first case's by more than its tolerance: [(name, case, got, first)].
    figs: [(case, {name: value})]; tol: {name: dB} fixed before anything was read."""
    first_case, first = figs[0]
    out = []
    for case, f in figs[1:]:
        assert set(f) <= set(first), (case, set(f) - set(first))
        for name, v in f.items():
            if abs(v - first[name]) > tol[name]:
                out.append((name, case, v, first[name]))
    return out


# ---- this file's family ----------------------------------------------------------------------------------------------

TONE_SIG = None


def _signals():
    global TONE_SIG
    if TONE_SIG is None:
        t1 = sine(-1.0)
        TONE_SIG = {"t1": t1, "t0": sine(0.0), "t60": sine(-60.0), "t20": sine(-20.0),
                    "a3": a3_for(H3_DBC, t1.lines[0].amp)}
    return TONE_SIG


def pilots(part):
    """The clock the runner's pilots [design 8.5] would give for another capture of the same DAC: this part's own fit.
    Every part of a case is a fresh DAC of the same settings and seed played from time 0 and captured from T0, so they
    share one clock."""
    return dataclasses.replace(part.grid.fit, source="pilots (the clock of another part of the same DAC)")


def tone_parts(ppm, drift=DRIFT, *, single_clock=False, levels=False):
    """t1 and t60 for every case, each timed by its own lines; with levels, ladder:0 and t20 too (aes17.max_levels),
    which take t1's clock as the pilots would give it (two more strong tones timed the way t1 is; this keeps the file
    under 20 seconds). The drift's two ends take the tone and the noise figures only."""
    s = _signals()
    d = lambda: dac_at(ppm, drift, a3=s["a3"])
    out = {"t1": made("t1", s["t1"], d(), single_clock=single_clock),
           "t60": made("t60", s["t60"], d(), single_clock=single_clock)}
    if levels:
        fit = None if single_clock else pilots(out["t1"])
        out["ladder:0"] = made("ladder:0", s["t0"], d(), fit=fit, single_clock=single_clock)
        out["t20"] = made("t20", s["t20"], d(), fit=fit, single_clock=single_clock)
    return out


# The tolerances, fixed beforehand: each figure takes [design T3]'s tolerance for what it is (a tone's level, a
# harmonic, noise), [design 15.2]'s starting values
TOL = {
    "thdn": T.OFFSET_TOL_NOISE_DB,                 # THD+N at -1 dBFS here is the noise's
    "h3": T.OFFSET_TOL_HARMONIC_DB,
    "dynamicRange": T.OFFSET_TOL_NOISE_DB,
    "dynamicRangeUnweighted": T.OFFSET_TOL_NOISE_DB,
    "dynamicRangeNoNotch": T.OFFSET_TOL_NOISE_DB,
    "l2Db": T.OFFSET_TOL_TONE_DB,                  # L2 (volts) and the gain, as levels
    "gainDbVfs": T.OFFSET_TOL_TONE_DB,
    "l1Dbfs": T.OFFSET_TOL_TONE_DB,
    "sinad": T.OFFSET_TOL_NOISE_DB,
    "snr": T.OFFSET_TOL_NOISE_DB,
    "enob": T.OFFSET_TOL_NOISE_DB / 6.02,          # bits: dB over 6.02
    "sfdr": T.OFFSET_TOL_HARMONIC_DB,
}


def figures(parts):
    """The family's figures on both channels from one case's parts, through the registry (dac.meas.run)."""
    out = {}
    thdn = meas.run("aes17.thdn", inp({"t1": parts["t1"]}))
    dr = meas.run("aes17.dynamic_range", inp({"t60": parts["t60"]}, l2_v=2.0))
    ml = None
    if "ladder:0" in parts:
        ml = meas.run("aes17.max_levels", inp({"ladder:0": parts["ladder:0"], "ladder:-1": parts["t1"],
                                               "ladder:-20": parts["t20"], "t20": parts["t20"]}))
    x2 = meas.run("spectra.x2_figures", inp({"t1": parts["t1"], "t60": parts["t60"]}))
    for ch in "LR":
        out[f"thdn:{ch}"] = value(thdn, "thdn", ch)
        out[f"h3:{ch}"] = value(thdn, "h3", ch)
        for k in ("dynamicRange", "dynamicRangeUnweighted", "dynamicRangeNoNotch"):
            out[f"{k}:{ch}"] = value(dr, k, ch)
        if ml is not None:
            out[f"l2Db:{ch}"] = 20.0 * math.log10(value(ml, "l2V", ch))
            out[f"gainDbVfs:{ch}"] = value(ml, "gainDbVfs", ch)
            out[f"l1Dbfs:{ch}"] = value(ml, "l1Dbfs", ch)
        for k in ("sinad", "snr", "enob", "sfdr"):
            out[f"{k}:{ch}"] = value(x2, k, ch)
    return out


def wander_after_line_ns(seconds=1.6):
    """The wander of dac_at's clock over a record (T0 to `seconds` after the play's start), peak to peak in ns, once
    a straight line (the offset a fit takes off) is taken off: what is left for the clock fit and the blocks to meet."""
    t = np.linspace(T0, seconds, 4001)
    e = np.asarray(dac_at(0.0)._wander_s(t))
    return float(np.ptp(e - np.polyval(np.polyfit(t, e, 1), t))) * 1e9


def _tol(figs):
    return {name: TOL[name.rsplit(":", 1)[0]] for name in figs}


def test_t3_aes17_tone_family_is_the_same_at_every_offset_with_drift_and_wander():
    """[design T3]: thdn, h3, the dynamic range (CCIR-RMS with and without the notch, unweighted), L1, L2 and the gain,
    SINAD, SNR, ENOB and SFDR: each within its fixed tolerance of the 0 ppm case's figure at every offset of
    OFFSETS_PPM, and at both ends of [design T3]'s drift.

    One test holds the whole family (its parts are made once, never again on another worker), and with it the two
    checks on the comparison itself: the figure held alike is the truth, not a common error (at 0 ppm the third
    harmonic reads as planted, L2 and the gain are the 2 V DAC's, L1 is full scale, the dynamic range is the DAC's and
    the analyzer's noise together); and the comparison can fail (a capture at +50 ppm analysed as if the DAC and the
    analyzer shared one clock, what a broken fit would do, departs in every family)."""
    assert wander_after_line_ns() >= WANDER_FELT_NS, wander_after_line_ns()   # the wander is not inert
    family = [((ppm, drift), figures(tone_parts(ppm, drift, levels=drift == DRIFT))) for ppm, drift in CASES]
    bad = departures(family, _tol(family[0][1]))
    assert not bad, bad

    (case, f) = family[0]
    assert case == (0.0, DRIFT)
    # the noise in 20 Hz to 20 kHz: the DAC's 2 uV and the analyzer's -116 dBV, white, so CCIR-RMS adds 1.67 dB
    # ([design Appendix B]); the -60 dBFS tone sits on 2 V of full scale
    noise_dbv = 10.0 * math.log10(DAC_NOISE_V ** 2 + 10.0 ** (ANALYZER_DBV / 10.0))
    for ch in "LR":
        assert f[f"h3:{ch}"] == pytest.approx(H3_DBC, abs=0.2)
        assert f[f"l2Db:{ch}"] == pytest.approx(20.0 * math.log10(2.0), abs=0.02)
        assert f[f"gainDbVfs:{ch}"] == pytest.approx(20.0 * math.log10(2.0), abs=0.02)
        assert f[f"l1Dbfs:{ch}"] == 0.0
        assert f[f"dynamicRangeUnweighted:{ch}"] == pytest.approx(20.0 * math.log10(2.0) - noise_dbv, abs=0.3)
        assert f[f"dynamicRangeNoNotch:{ch}"] == pytest.approx(20.0 * math.log10(2.0) - noise_dbv - 1.67, abs=0.3)
        assert f[f"sfdr:{ch}"] == pytest.approx(-H3_DBC, abs=0.3)       # the planted harmonic is the largest spur

    planted = figures(tone_parts(50.0, single_clock=True, levels=True))
    names = {b[0].rsplit(":", 1)[0] for b in departures([family[0], ((50.0, DRIFT), planted)], _tol(f))}
    assert {"thdn", "h3", "dynamicRange", "gainDbVfs", "sinad", "sfdr"} <= names, names
