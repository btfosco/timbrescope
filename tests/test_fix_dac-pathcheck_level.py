"""[design 6.2, 9.1; AES17 6.2.6]: the level check's comparison with an earlier run.

An earlier run's L2 (the output at its L1) supplied with a run that gives no L2 at L1 of its own (no ladder) is a
comparison that could not be made: it is said, and the check does not confirm on the maker's figure alone, though a
maker's figure missed still fails. And the output at L1 alone does not show a gain change before a limit in the path:
-3 dB of digital volume in front of a DAC that limits its output moves L1 from about -3 to 0 dBFS and leaves the output
there as it was. The gain at a linear drive (the earlier check's, where the record carries it) and L1 show it."""
from __future__ import annotations

import pytest

from dac import pathcheck as PC
from dac.meas import aes17 as A17
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault

from tests.test_dac_pathcheck import FULL_V, _make, _native_dir, _part, _tone  # noqa: F401  (the module's fixture)


def test_an_earlier_l2_with_no_l2_at_l1_in_this_run_is_not_set_aside():
    t0 = _part("t0", _tone(-1.0), seconds=0.5)
    rec = {"earlierL2V": {"L": FULL_V, "R": FULL_V}}
    res = meas_run("path.level", MeasInput(parts={"t0": t0}, settings={"dac": {"fullScaleV": FULL_V}}, record=rec))
    pc = res.checks[0]
    assert pc.word == "cannot tell", pc.detail
    assert "no earlier run" not in pc.detail and "no L2 at L1" in pc.detail, pc.detail
    for c in "LR":
        assert pc.figures["channels"][c]["makerOk"] and pc.figures["channels"][c]["earlierL2Missing"], pc.figures
    # with no maker's figure either: not "no earlier run of this channel"
    res = meas_run("path.level", MeasInput(parts={"t0": t0}, settings={"dac": {}}, record=rec))
    assert res.checks[0].word == "cannot tell" and "no earlier run" not in res.checks[0].detail, res.checks[0].detail
    # a maker's figure missed still fails
    pc = PC._level({"L": FULL_V * 0.7, "R": FULL_V * 0.7}, FULL_V, {"L": FULL_V, "R": FULL_V}, now_l2_v=None)
    assert pc.word == "failed", pc.detail


LEVELS = (-12.0, -6.0, -4.0, -3.0, -2.5, -2.0, -1.0, 0.0)


def _limit(dbfs):
    """A DAC whose output stops rising at -3 dB re its full scale: an analogue limit after the codes."""
    return -max(dbfs + 3.0, 0.0)


def _run(faults=()):
    kw = {"faults": list(faults), "seconds": 0.5, "dac_kw": {"gain_error_db": _limit}}
    parts = {f"ladder:{lv:g}": _part(f"ladder:{lv:g}", _make("sine", freq=997.0, level=lv), **kw) for lv in LEVELS}
    parts["t20"] = _part("t20", _make("sine", freq=997.0, level=-20.0), **kw)
    return parts


def _earlier_record(parts, gain=True):
    ml = A17.max_levels(MeasInput(parts=parts, settings={"dac": {}}, record={}))
    levels = {"l1Dbfs": ml.record["l1Dbfs"], "l2V": ml.record["l2V"], "l2VByChannel": dict(ml.record["l2VByChannel"]),
              "l2BasisRange": ml.record["l2BasisRange"], "gainBasisRange": ml.record["gainBasisRange"]}
    if gain:
        levels["gainDbVfsByChannel"] = {r.channel: r.value for r in ml.readings
                                        if r.key == "gainDbVfs" and r.channel and not r.is_dash}
    return {"earlierL2V": dict(ml.record["l2VByChannel"]), "dacLevels": levels}, ml


@pytest.fixture(scope="module")
def runs():
    return _run(), _run([fault("volume", db=-3.0)])


@pytest.mark.parametrize("gain", (True, False))
def test_a_volume_change_in_front_of_a_limit_is_not_confirmed(runs, gain):
    clean, cut = runs
    rec, ml = _earlier_record(clean, gain)
    assert -3.5 < ml.record["l1Dbfs"] < -2.5, ml.record          # L1 at the limit
    same = meas_run("path.level", MeasInput(parts=clean, settings={"dac": {}}, record=rec)).checks[0]
    assert same.word == "confirmed", same.detail
    now = A17.max_levels(MeasInput(parts=cut, settings={"dac": {}}, record={}))
    assert now.record["l1Dbfs"] > -0.5, now.record                 # L1 moved to full scale ...
    for c in "LR":                                                  # ... and the output there is the same
        assert abs(now.record["l2VByChannel"][c] / rec["earlierL2V"][c] - 1.0) < 0.01
    moved = meas_run("path.level", MeasInput(parts=cut, settings={"dac": {}}, record=rec)).checks[0]
    assert moved.word != "confirmed", moved.detail
    if gain:
        assert moved.word == "failed", moved.detail
        assert not moved.figures["channels"]["L"]["gainOk"], moved.figures
