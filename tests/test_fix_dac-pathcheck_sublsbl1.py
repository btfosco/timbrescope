"""The sub-LSB tone is read against full scale, not against L2, on a DAC whose L1 is under full scale [design 9.1, 6.2].

L2 is the output at L1 [AES17 6.2.6; design 9.1]. Where L1 is under 0 dBFS, L2 is that much under the output of a
full-scale sine, and a sub-LSB tone read against L2 as if it were full scale came out that much high: with L1 at
-3 dBFS a clean 24-bit path read "the path changes the lowest bits". Full scale is the gain at a linear drive where the
run has it (the -20 dBFS tone scaled up [design 9.1]), else L2 raised by L1's distance under 0 dBFS; L2 with L1 known
only as a bound sits at no known level and is not used. A word that is changed still fails. Parts are built with
tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

import math

import pytest

from dac import native as N
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault
from test_dac_pathcheck import FULL_V, TONE, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402

L1_DB = -3.0
L2_V = FULL_V * 10 ** (L1_DB / 20.0)          # the output at L1, the DAC linear to there


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


@pytest.fixture(scope="module")
def sub():
    return _part("sublsb", _make("sublsb", freq=TONE), fit="unity")


@pytest.fixture(scope="module")
def t20():
    return _part("t20", _tone(-20.0), seconds=0.4)


def _inputs(sub, t20):
    by = {"L": L2_V, "R": L2_V}
    rec = {"l2VByChannel": by, "l1Dbfs": L1_DB}
    gain = {"gainDbVfsByChannel": {"L": 20 * math.log10(FULL_V), "R": 20 * math.log10(FULL_V)}}
    return {
        "L2 by channel, L1 given": MeasInput(parts={"sublsb": sub}, settings={}, l1_dbfs=L1_DB, l2_v=L2_V,
                                             record=dict(rec)),
        "the run's L2, L1 in the record only": MeasInput(parts={"sublsb": sub}, settings={}, l2_v=L2_V,
                                                         record={"l1Dbfs": L1_DB}),
        "L2 by channel and the gain": MeasInput(parts={"sublsb": sub}, settings={}, l1_dbfs=L1_DB, l2_v=L2_V,
                                                record=dict(rec, **gain)),
        "L2 by channel and a -20 dBFS tone": MeasInput(parts={"sublsb": sub, "t20": t20}, settings={},
                                                       l1_dbfs=L1_DB, l2_v=L2_V, record=dict(rec)),
    }


@pytest.mark.parametrize("case", ["L2 by channel, L1 given", "the run's L2, L1 in the record only",
                                  "L2 by channel and the gain", "L2 by channel and a -20 dBFS tone"])
def test_a_clean_path_with_l1_under_full_scale_is_not_read_as_bits_changed(sub, t20, case):
    res = meas_run("path.sublsb", _inputs(sub, t20)[case])
    pc = res.checks[0]
    assert pc.word != "failed", pc.detail
    for ch, c in pc.figures["channels"].items():
        assert abs(c["toneDbfs"] - c["sentDbfs"]) < 0.5, (case, ch, c)


def test_l2_with_l1_only_a_bound_is_not_taken_as_full_scale(sub):
    inp = MeasInput(parts={"sublsb": sub}, settings={}, l2_v=L2_V,
                    record={"l2VByChannel": {"L": L2_V, "R": L2_V}, "l1Dbfs": None, "l1UnderDbfs": L1_DB})
    pc = meas_run("path.sublsb", inp).checks[0]
    assert pc.word != "failed", pc.detail


def test_a_changed_word_still_fails_with_l1_under_full_scale():
    kept = _part("sublsb", _make("sublsb", freq=TONE), faults=[fault("keep-bits", keep=16, rule="nearest-even")],
                 fit="unity")
    inp = MeasInput(parts={"sublsb": kept}, settings={}, l1_dbfs=L1_DB, l2_v=L2_V,
                    record={"l2VByChannel": {"L": L2_V, "R": L2_V}, "l1Dbfs": L1_DB})
    assert meas_run("path.sublsb", inp).checks[0].word == "failed"
