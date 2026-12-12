"""A block report that cannot tell gives continuity no slip it could show [design 7.3].

The block check answers "cannot tell" when blocks depart from the clock fit by more than its threshold and no slip
explains it (a clock that moved, or a fit borrowed from elsewhere that is off for this record); the smallest slip it
prints is then what it could have shown against a fit that held, not what it showed. A pair (two tones: no predictor)
with one period on its grid (no periods to compare) and no pilots has nothing else to show a slip, so continuity
cannot tell. Parts are built with tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.clock import blocks as BK
from dac.sink.base import StreamStatus
from test_dac_pathcheck import FS_HI, RATE, _make, _part
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def test_a_block_check_that_cannot_tell_does_not_confirm_continuity():
    sig = _make("pair", params={"name": "hf"})
    p = _part("pair", sig, fs=FS_HI, seconds=1.2)
    tones = sorted({float(ln.freq) for ln in sig.lines if ln.role == "tone"})
    f = max(t for t in tones if t <= PC.CONTINUITY_TOP_SHARE * RATE)
    g = p.grid
    off = dataclasses.replace(g.fit, a=(g.fit.a[0], g.fit.a[1] + 0.05e-6, g.fit.a[2]))   # a borrowed fit 0.05 ppm off
    rep = BK.block_check(np.asarray(p.capture.left), FS_HI, f, off, others=[t for t in tones if t != f]).to_json()
    assert rep["word"] == "cannot tell" and rep["smallestSlipS"] < 1.0 / RATE, rep
    one = dataclasses.replace(g, left=g.left[:g.period], right=g.right[:g.period], periods=1)
    part = dataclasses.replace(p, grid=one, blocks=rep)
    pc = PC.continuity([part], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert "pair" not in pc.figures["checked"], pc.figures
    # the same record with a block report that confirms is confirmed
    good = BK.block_check(np.asarray(p.capture.left), FS_HI, f, g.fit, others=[t for t in tones if t != f]).to_json()
    assert good["word"] == "confirmed", good
    assert PC.continuity([dataclasses.replace(part, blocks=good)], StreamStatus()).word == "confirmed"


# [design 6.2, 7.3; design errata E19]: the pilots either side of a part time the whole stretch between them, the ends
# outside the part's grid record among it; the record's periods and its predictor read only the grid's span. A pilot
# departure that is not a whole number of frames is a doubt they can't clear; a block check that could not tell, read
# over the same samples, they still can.

def _departing(frames):
    """pilot_slip's answer for a second pilot `frames` frames off where the first predicts it (1 kHz pilots)."""
    f = 1000.0
    return dict(BK.pilot_slip(0.0, 2.0 * np.pi * f * frames / RATE, 0.0, f, RATE), channel="L")


def test_a_clean_interior_does_not_clear_a_pilot_departure(monkeypatch):
    from test_dac_pathcheck import _tone
    p = _part("t20", _tone(-20.0), seconds=0.9)
    assert PC.continuity([p], StreamStatus()).word == "confirmed"          # the interior alone shows no slip
    dep = _departing(0.4)
    assert dep["departs"] and not dep["slip"] and dep["word"] == "cannot tell", dep
    monkeypatch.setattr(PC, "_pilots_check", lambda part: dict(dep))
    pc = PC.continuity([p], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["pilotDeparts"] == ["t20"], pc.figures


def test_a_clean_interior_still_clears_a_block_check_that_cannot_tell():
    from test_dac_pathcheck import _tone
    p = _part("t20", _tone(-20.0), seconds=0.9)
    unsure = {"word": "cannot tell", "text": "Cannot tell: blocks depart from the fit by more than a slip explains.",
              "smallestSlipS": 1e-9}
    pc = PC.continuity([dataclasses.replace(p, blocks=unsure)], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert "The block check can't tell for t20" in pc.detail, pc.detail
