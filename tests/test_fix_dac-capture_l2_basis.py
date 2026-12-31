"""[design 7.2 item 7]: "Dynamic range divides a level read on one range by a level read on another. The step between
adjacent ranges is calibrated by reading one steady tone on both." [AES17 6.4.1]: the dynamic range is L2 over the
-60 dB tone's noise, so the two must be on one range's basis.

- The design's other dynamic ranges (X3's A-weighted and unweighted, K1's beside the analyzer's own) divide the same
  L2 by the same tone's noise: read on a range 0.4 dB high against the one L2 came from, they read as the control
  where everything is read on one range, as AES17's does.
- L2 is kept with the range whose basis it is on (aes17.max_levels, record "l2BasisRange"), so that only the steps
  between the two ranges in use are needed: a known +6 to +12 dBV step applies though the 0 to +6 dBV step was not
  characterised.

The same captures throughout (one simulated DAC, one seed): a case and its control differ only by the steps planted
and the range each part is labelled with."""
import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.capture import Characterisation
from dac.clock import coherent as C
from dac.clock import fit as F
from dac.clock import resample as RS
from dac.errors import Refused
from dac.model import Capture, Part
from dac.sim.dac import SimulatedDac, capture, lines_of

_native_dir = TA._native_dir

STEP_DB = 0.4                       # the +6 dBV range reads this much high against 0 dBV
STEP_6_12_DB = 0.3                  # and the +12 dBV range this much higher again
FULL_V = 0.5                        # a full-scale sine of 0.5 V (-6 dBV), so every step fits the 0 dBV range
LADDER = (-30.0, -20.0, -10.0, -3.0, 0.0)


def _part(name, sig, *, rng=0, scale_db=0.0, fs=48000, periods=1):
    """A capture of one simulated DAC, read by an analyzer whose range `rng` reads scale_db high on both inputs."""
    rate = sig.spec.rate
    dac = SimulatedDac(filter="sharp", full_scale_v=FULL_V, noise_v=1e-6, ppm=0.0)
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int((periods * sig.period / rate + TA.MARGIN_S) * fs)
    left, right = capture(dac, fs, TA.START_S, n, analyzer_noise_dbv=-130.0, seed=1)
    k = 10.0 ** (scale_db / 20.0)
    cap = Capture(fs=fs, left=left * k, right=right * k, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest)
    try:
        fit = F.fit(cap.left, cap.right, fs, rate, sig.lines)
    except Refused:
        fit = F.unity(fs, rate)
    grid = RS.to_grid(cap, fit, sig.period, rate, periods=periods, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=grid, split=C.split(grid, sig))


def _ladder_on(rng, scale_db):
    """The ladder (and the gain's t20) read on one range that reads scale_db high."""
    out = {f"ladder:{lvl:g}": _part(f"ladder:{lvl:g}", TA._sine(48000, level=lvl), rng=rng, scale_db=scale_db)
           for lvl in LADDER}
    out["t20"] = _part("t20", TA._sine(48000, level=-20.0), rng=rng, scale_db=scale_db)
    return out


def _l2(ladder, char):
    ml = meas.run("aes17.max_levels", TA._inp(ladder, analyzer=char))
    return ml.record


def _x3(t60, char, record):
    res = meas.run("spectra.x3_variants", TA._inp({"t60": t60}, analyzer=char, record=record))
    return {(k, c): res.reading(k, c).value for k in ("drA", "drUnweighted") for c in "LR"}


def _k1(t60, char, record):
    res = meas.run("checks.k1_analyzer", TA._inp({"t60": t60}, analyzer=char, record=record))
    return {c: res.reading("k1DynamicRange", c).value for c in "LR"}


def _dr(t60, char, record):
    res = meas.run("aes17.dynamic_range", TA._inp({"t60": t60}, analyzer=char, record=record))
    return {c: res.reading("dynamicRange", c).value for c in "LR"}


@pytest.fixture(scope="module")
def control():
    rec = _l2(_ladder_on(0, 0.0), None)
    t60 = _part("t60", TA._sine(48000, level=-60.0))
    return rec, t60


def test_x3_and_k1_put_l2_on_the_basis_of_the_tones_range(control):
    rec, t60 = control
    char = Characterisation(range_steps_db={"0|6": STEP_DB}).to_json()
    t60_high = _part("t60", TA._sine(48000, level=-60.0), rng=6, scale_db=STEP_DB)
    x3_c, x3_s = _x3(t60, char, rec), _x3(t60_high, char, rec)
    for k, v in x3_c.items():
        assert x3_s[k] == pytest.approx(v, abs=0.01), (k, x3_s[k], v)
    k1_c, k1_s = _k1(t60, char, rec), _k1(t60_high, char, rec)
    for c in "LR":
        assert k1_s[c] == pytest.approx(k1_c[c], abs=0.01), (c, k1_s[c], k1_c[c])


def test_a_known_step_between_the_two_ranges_in_use_applies_without_the_one_below(control):
    rec_c, t60 = control
    _, dr_c = rec_c, _dr(t60, None, rec_c)
    # 0|6 not characterised; 6|12 is. L2 read on +12, the tone's noise on +6
    char = Characterisation(range_steps_db={"6|12": STEP_6_12_DB}).to_json()
    rec = _l2(_ladder_on(12, STEP_DB + STEP_6_12_DB), char)
    assert rec.get("l2BasisRange", {}).get("L") == 12, rec.get("l2BasisRange")
    t60_6 = _part("t60", TA._sine(48000, level=-60.0), rng=6, scale_db=STEP_DB)
    dr = _dr(t60_6, char, rec)
    for c in "LR":
        assert dr[c] == pytest.approx(dr_c[c], abs=0.01), (c, dr[c], dr_c[c])


def test_l2_on_the_lowest_ranges_basis_is_kept_so(control):
    rec_c, _ = control
    assert rec_c.get("l2BasisRange") == {"L": 0, "R": 0, "": 0}
    char = Characterisation(range_steps_db={"0|6": STEP_DB}).to_json()
    rec = _l2(_ladder_on(6, STEP_DB), char)
    assert rec.get("l2BasisRange") == {"L": 0, "R": 0, "": 0}
    for c in "LR":
        assert rec["l2VByChannel"][c] == pytest.approx(rec_c["l2VByChannel"][c], rel=1e-3)


def test_a_record_without_the_basis_is_not_taken_for_any_ranges(control):
    """An L2 kept without its basis (a record made before it was kept) is compared as read, by no step, and the figure departs
    by [AES17 5.2.11] with the reason."""
    rec_c, t60 = control
    char = Characterisation(range_steps_db={"0|6": STEP_DB}).to_json()
    old = {k: v for k, v in rec_c.items() if k != "l2BasisRange"}
    t60_high = _part("t60", TA._sine(48000, level=-60.0), rng=6, scale_db=STEP_DB)
    dr_c = _dr(t60, None, rec_c)
    dr = _dr(t60_high, char, old)
    res = meas.run("aes17.dynamic_range", TA._inp({"t60": t60_high}, analyzer=char, record=old))
    for c in "LR":
        assert dr[c] == pytest.approx(dr_c[c] - STEP_DB, abs=0.01), (c, dr[c], dr_c[c])
        assert any("the maximum output level (L2) is not known" in d for d in res.reading("dynamicRange", c).departures)
