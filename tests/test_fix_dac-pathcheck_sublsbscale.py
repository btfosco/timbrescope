"""The sub-LSB tone is held against its own channel's full scale [design 6.1, 13.1; design 6.2].

A balance setting moves one channel only, so each channel's sub-LSB tone is read against that channel's own full-scale
output, as path.dop's is. The balance here is an analogue one (the right channel's output scaled after the DAC), which
leaves every code as sent. With the right channel 1.5 dB under the left, its tone read against the left's full scale
came out 1.5 dB low and the check said "the path changes the lowest bits", which is a balance, not the word. A word
that is changed (the path keeps 16 bits) still fails on that channel. Parts are built with tests/test_dac_pathcheck.py's
helpers."""
from __future__ import annotations

import dataclasses

import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault
from test_dac_pathcheck import FULL_V, TONE, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402

RIGHT_DB = -1.5


def _balanced(p):
    """p with its right channel's output (capture and grid) RIGHT_DB lower: an analogue balance after the DAC."""
    k = 10.0 ** (RIGHT_DB / 20.0)
    g, c = p.grid, p.capture
    return dataclasses.replace(p, grid=dataclasses.replace(g, right=g.right * k),
                               capture=dataclasses.replace(c, right=c.right * k), split=None)


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


@pytest.fixture(scope="module")
def balanced():
    t0 = _balanced(_part("t0", _tone(-1.0), seconds=0.4))
    sub = _balanced(_part("sublsb", _make("sublsb", freq=TONE), fit="unity"))
    return t0, sub


def test_a_balance_setting_is_not_read_as_the_lowest_bits_changed(balanced):
    t0, sub = balanced
    by = PC.full_scale_per_channel(t0)
    assert by["R"] < by["L"] * 10 ** (-1.0 / 20.0), by
    # the run's one L2 (the left channel's) with each channel's own L2 in the record, as aes17.max_levels leaves them
    for inp in (MeasInput(parts={"t0": t0, "sublsb": sub}, settings={}, l2_v=by["L"]),
                MeasInput(parts={"sublsb": sub}, settings={}, l2_v=by["L"], record={"l2VByChannel": dict(by)})):
        res = meas_run("path.sublsb", inp)
        pc = res.checks[0]
        assert pc.word != "failed", pc.detail
        assert "changes the lowest bits" not in pc.detail, pc.detail
        assert abs(pc.figures["channels"]["R"]["toneDbfs"] - pc.figures["channels"]["R"]["sentDbfs"]) < 0.5, \
            pc.figures["channels"]["R"]


def test_a_changed_word_on_the_balanced_channel_still_fails(balanced):
    t0, _ = balanced
    kept = _balanced(_part("sublsb", _make("sublsb", freq=TONE), faults=[fault("keep-bits", keep=16, rule="nearest-even")],
                           fit="unity"))
    res = meas_run("path.sublsb", MeasInput(parts={"t0": t0, "sublsb": kept}, settings={},
                                            l2_v=PC.full_scale_v(t0, "L")))
    assert res.checks[0].word == "failed", res.checks[0].detail
