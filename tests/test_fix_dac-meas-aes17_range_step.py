"""[design 7.2 item 7]: "Dynamic range divides a level read on one range by a level read on another. The step between
adjacent ranges is calibrated by reading one steady tone on both." The analyzer here reads 0.4 dB high on its +6 dBV
range against its 0 dBV range, and its characterisation holds that step ("0|6": +0.4 dB). L2 comes from ladder steps
read on the +6 dBV range ([AES17 6.2.6], interpolated by aes17.max_levels) and the -60 dB tone's noise from the 0 dBV
range ([AES17 6.4.1]); uncorrected, the dynamic range reads 0.4 dB high. Taken out, every figure equals the control,
where the same captures are all read on one range.

The same captures throughout (one simulated DAC, one seed), so the only difference between a case and its control is
the planted 0.4 dB and the range each part is labelled with."""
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

STEP_DB = 0.4
FULL_V = 0.5                     # a full-scale sine of 0.5 V (-6 dBV), so every step fits the 0 dBV range
LADDER = (-30.0, -20.0, -10.0, -3.0, 0.0)
HIGH_FROM = -10.0                # ladder steps from here up are read on the +6 dBV range in the stepped case


def _dac():
    return SimulatedDac(filter="sharp", full_scale_v=FULL_V, noise_v=1e-6, ppm=0.0)


def _part(name, sig, *, rng=0, scale_db=0.0, fs=48000, periods=1):
    """TA._part's capture, read by an analyzer whose range `rng` reads scale_db high on both inputs."""
    rate = sig.spec.rate
    dac = _dac()
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int((periods * sig.period / rate + TA.MARGIN_S) * fs)
    left, right = capture(dac, fs, TA.START_S, n, analyzer_noise_dbv=-130.0, seed=1)
    k = 10.0 ** (scale_db / 20.0)
    left, right = left * k, right * k
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec, digest=sig.digest)
    try:
        fit = F.fit(left, right, fs, rate, sig.lines)
    except Refused:
        fit = F.unity(fs, rate)
    grid = RS.to_grid(cap, fit, sig.period, rate, periods=periods, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=grid, split=C.split(grid, sig))


def _ladder(stepped):
    out = {}
    for lvl in LADDER:
        high = stepped and lvl >= HIGH_FROM
        out[f"ladder:{lvl:g}"] = _part(f"ladder:{lvl:g}", TA._sine(48000, level=lvl), rng=6 if high else 0,
                                       scale_db=STEP_DB if high else 0.0)
    out["t20"] = _part("t20", TA._sine(48000, level=-20.0))
    return out


def _char():
    return Characterisation(range_steps_db={"0|6": STEP_DB}).to_json()


def _record(ml):
    """What a later run carries of the DAC check: L2 by channel and the ranges it is on."""
    return {k: ml.record[k] for k in ("l2VByChannel", "l2BasisRange")}


def _l2_and_dr(ladder, t60, char):
    ml = meas.run("aes17.max_levels", TA._inp(ladder, analyzer=char))
    dr = meas.run("aes17.dynamic_range", TA._inp({"t60": t60}, analyzer=char, record=_record(ml)))
    return ml.record["l2VByChannel"], {c: dr.reading("dynamicRange", c).value for c in "LR"}


@pytest.fixture(scope="module")
def parts():
    t60 = _part("t60", TA._sine(48000, level=-60.0))
    t60_high = _part("t60", TA._sine(48000, level=-60.0), rng=6, scale_db=STEP_DB)
    return _ladder(False), _ladder(True), t60, t60_high


def test_l2_read_on_a_higher_range_is_put_on_the_noises_basis(parts):
    same, stepped, t60, _ = parts
    l2_c, dr_c = _l2_and_dr(same, t60, _char())          # the same-range control: no step to take out
    l2_s, dr_s = _l2_and_dr(stepped, t60, _char())
    for c in "LR":
        assert l2_s[c] == pytest.approx(l2_c[c], rel=1e-3), (c, l2_s[c], l2_c[c])
        assert dr_s[c] == pytest.approx(dr_c[c], abs=0.01), (c, dr_s[c], dr_c[c])


def test_the_tones_noise_read_on_a_higher_range_is_put_on_l2s_basis(parts):
    same, _, t60, t60_high = parts
    _, dr_c = _l2_and_dr(same, t60, _char())
    rec = _record(meas.run("aes17.max_levels", TA._inp(same, analyzer=_char())))
    dr = meas.run("aes17.dynamic_range", TA._inp({"t60": t60_high}, analyzer=_char(), record=rec))
    for c in "LR":
        v = dr.reading("dynamicRange", c).value
        assert v == pytest.approx(dr_c[c], abs=0.01), (c, v, dr_c[c])


def test_without_the_characterised_step_the_figure_is_as_read(parts):
    """No step characterised: nothing is taken out, and the L2 reading says the levels are as read on each range."""
    same, stepped, t60, _ = parts
    _, dr_c = _l2_and_dr(same, t60, None)
    _, dr_s = _l2_and_dr(stepped, t60, None)
    for c in "LR":
        assert dr_s[c] - dr_c[c] == pytest.approx(STEP_DB, abs=0.01)
    ml = meas.run("aes17.max_levels", TA._inp(stepped))
    r = ml.reading("l2V", "L")
    assert any("not characterised: levels measured there are not corrected" in n for n in r.notes), r.notes
