"""A level held against an L2 that was read on another input range is put on that range by the characterised step between
the two [AES17 5.2.11; design 7.2 item 7]: the level check of a run with no ladder, against the earlier DAC check's L2,
and the readings in dB re maximum output level (out-of-band noise, power-line products). Where that step is not
characterised the comparison says so: the check does not confirm, the reading departs.

One simulated DAC throughout; the L2 saved is on +6 dBV, the later run reads on +12 dBV, 0.4 dB high against it."""
import importlib
import math

import numpy as np
import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac import names as NM
from dac.capture import Characterisation

LB = importlib.import_module("test_fix_dac-capture_l2_basis")
_native_dir = TA._native_dir

KNOWN = Characterisation(range_steps_db={"6|12": 0.4}).to_json()             # 0 to +6 dBV not characterised
UNKNOWN = Characterisation(range_steps_db={"0|6": 0.1}).to_json()


@pytest.fixture(scope="module")
def t0():
    p = LB._part("t0", TA._sine(48000, level=0.0), rng=12)
    return p, float(np.sqrt(np.mean(np.asarray(p.capture.left) ** 2)))        # its RMS, volts, as this range reads it


def _level(p, l2, char, basis=6):
    by = {"L": l2, "R": l2}
    rec = {"l2VByChannel": by, "earlierL2V": by, "dacLevels": {"l1Dbfs": 0.0, "l2V": l2, "l2VByChannel": by}}
    if basis is not None:
        rec["l2BasisRange"] = {"L": basis, "R": basis, "": basis}
    return meas.run("path.level", TA._inp({"t0": p}, analyzer=char, l2=l2, record=rec)).checks[0]


def test_a_dac_turned_down_by_as_much_as_the_ranges_differ_is_not_confirmed(t0):
    """The DAC gives 0.4 dB less than at its check and the range reads 0.4 dB more: the figures are the same."""
    p, v = t0
    pc = _level(p, v, KNOWN)
    assert pc.word == "failed", pc.detail
    assert pc.figures["channels"]["L"]["earlierDb"] == pytest.approx(-0.4, abs=0.01), pc.figures
    # the DAC as it was: its check read 0.4 dB less on +6 dBV
    pc = _level(p, v * 0.955, KNOWN)
    assert pc.word == "confirmed" and pc.figures["channels"]["L"]["earlierDb"] == pytest.approx(0.0, abs=0.01), pc.detail


def test_a_step_that_is_not_characterised_is_said_and_does_not_confirm(t0):
    p, v = t0
    for char in (UNKNOWN, None):
        pc = _level(p, v, char)
        assert pc.word == "cannot tell", pc.detail
        assert "+12 dBV input range" in pc.detail and "+6 dBV" in pc.detail and "not characterised" in pc.detail, pc.detail
        assert pc.figures["channels"]["L"]["earlierOk"] is None and pc.figures["earlierOk"] is None, pc.figures
        assert set((pc.reasons or {}).values()) == {"range-step-unknown"} and "range-step-unknown" in NM.REASONS, pc.reasons
        # a level that moved further than any step stays a failure
        assert _level(p, 2.0 * v, char).word == "failed"
    # both on one range: no step is needed
    assert _level(p, v, None, basis=12).word == "confirmed"


@pytest.mark.parametrize("proc, key, plain", (("aes17more.oob_noise", "oobNoiseReL2", "oobNoise"),
                                               ("aes17more.power_line", "powerLineReL2", "powerLine")))
def test_a_level_re_maximum_output_level_is_put_on_its_range(proc, key, plain):
    from tests.test_dac_aes17_more import SETTINGS, _inp, _part, _sig
    from dac.sim.dac import SimulatedDac
    zero = _part("zero", _sig("zero", rate=48000), SimulatedDac(noise_v=1e-5), fs=192000, seconds=1.0)
    zero.capture.input_range = 12

    def read(char, basis):
        res = meas.run(proc, _inp({"zero": zero}, settings=SETTINGS, analyzer=char, l2_v=2.0,
                                  record={"l2BasisRange": {"L": basis, "R": basis, "": basis}}))
        r = res.reading(key, "L")
        return r.value - res.reading(plain, "L").value, [d for d in r.departures if "compared without a correction" in d], r
    # 2 V is 6.02 dBV; on +12 dBV the same output reads 0.4 dB more
    assert 20.0 * math.log10(2.0) == pytest.approx(6.0206, abs=1e-4)
    off, deps, r = read(KNOWN, 6)
    assert off == pytest.approx(-6.4206, abs=1e-3) and not deps, r
    off, deps, r = read(UNKNOWN, 6)
    assert off == pytest.approx(-6.0206, abs=1e-3) and len(deps) == 1 and "+6 dBV and +12 dBV" in deps[0], r
    off, deps, r = read(None, 12)
    assert off == pytest.approx(-6.0206, abs=1e-3) and not deps, r
