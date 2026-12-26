"""Where a record's smallest slip comes from its block check alone, the continuity text carries what the block check
does not vouch for [design 7.3; dac.clock.blocks]: a slip is tried only at the places it names, and none within half a
block of the blocks' ends, where less than half of any slip shows (the program's own).

A pair (two tones: no predictor) with one period on its grid (no periods to compare) and no pilots has nothing but its
block check to show a slip, as in tests/test_fix_dac-pathcheck_blocks.py. Parts are built with
tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.clock import blocks as BK
from dac.sink.base import StreamStatus
from test_dac_pathcheck import FS_HI, RATE, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def test_a_record_covered_by_the_block_check_alone_names_what_it_leaves_out():
    sig = _make("pair", params={"name": "hf"})
    p = _part("pair", sig, fs=FS_HI, seconds=1.2)
    tones = sorted({float(ln.freq) for ln in sig.lines if ln.role == "tone"})
    f = max(t for t in tones if t <= PC.CONTINUITY_TOP_SHARE * RATE)
    g = p.grid
    rep = BK.block_check(np.asarray(p.capture.left), FS_HI, f, g.fit, others=[t for t in tones if t != f]).to_json()
    assert rep["word"] == "confirmed", rep
    one = dataclasses.replace(g, left=g.left[:g.period], right=g.right[:g.period], periods=1)
    part = dataclasses.replace(p, grid=one, blocks=rep)
    pc = PC.continuity([part], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    info = pc.figures["parts"]["pair"]
    assert "pilots" not in info and "predictor" not in info, info
    assert "half a block" in pc.detail and "places" in pc.detail, pc.detail
    assert "pair" in pc.figures["byBlocksAlone"], pc.figures


def test_a_record_its_predictor_also_covers_carries_no_such_words():
    p = _part("t20", _tone(-20.0), seconds=0.9)
    pc = PC.continuity([p], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert "predictor" in pc.figures["parts"]["t20"], pc.figures["parts"]["t20"]
    assert "half a block" not in pc.detail, pc.detail
    assert pc.figures["byBlocksAlone"] == [], pc.figures


# Where a weaker witness also reads the record, the slip quoted may still rest on the block check alone: its words go
# with the result wherever no other witness could show a slip as small, and the record is "by its block check alone"
# wherever none of them could show one frame [design 7.3]. The block reports here are written by hand (the word, the
# smallest slip and the text are what the continuity check reads).

FRAME_S = 1.0 / RATE
_TRIED = ("16 places evenly in each block, and between neighbouring places where a slip needs the most, none within "
          "half a block of the blocks' ends")


def _confirmed(slip_s):
    return {"word": "confirmed", "smallestSlipS": slip_s,
            "text": f"Confirmed: written by the test; the smallest slip the record could show is {slip_s} s, so a slip "
                    f"of one frame {PC.BLOCK_TRIED_FROM}{_TRIED}."}


def test_a_predictor_weaker_than_the_block_check_leaves_its_words_with_the_result():
    p = _part("t20", _tone(-20.0), seconds=0.9)
    alone = PC.continuity([p], StreamStatus()).figures["parts"]["t20"]["smallestSlipS"]
    assert alone is not None and alone <= FRAME_S, alone
    pc = PC.continuity([dataclasses.replace(p, blocks=_confirmed(alone / 100.0))], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert "half a block" in pc.detail and "smallest slip is its block check's" in pc.detail, pc.detail
    assert pc.figures["slipByBlocks"] == ["t20"] and pc.figures["byBlocksAlone"] == [], pc.figures


def test_a_predictor_that_cannot_show_one_frame_leaves_the_block_check_alone():
    p = _part("t90", _tone(-90.0), seconds=0.9)
    info = PC.continuity([p], StreamStatus()).figures["parts"]["t90"]
    assert "predictor" in info and info["smallestSlipS"] is not None and info["smallestSlipS"] > FRAME_S, info
    pc = PC.continuity([dataclasses.replace(p, blocks=_confirmed(FRAME_S / 10.0))], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert "t90 checked by its block check alone" in pc.detail and "half a block" in pc.detail, pc.detail
    assert pc.figures["byBlocksAlone"] == ["t90"], pc.figures


def test_pilots_that_cannot_show_one_frame_leave_the_block_check_alone(monkeypatch):
    sig = _make("pair", params={"name": "hf"})
    p = _part("pair", sig, fs=FS_HI, seconds=1.2)
    one = dataclasses.replace(p.grid, left=p.grid.left[:p.grid.period], right=p.grid.right[:p.grid.period], periods=1)
    part = dataclasses.replace(p, grid=one, blocks=_confirmed(FRAME_S / 10.0))
    weak = BK.pilot_slip(0.0, 0.0, 0.0, 997.0, RATE, scatter_s=FRAME_S)
    assert weak["word"] == "cannot tell" and not weak["departs"] and weak["smallestSlipS"] > FRAME_S, weak
    monkeypatch.setattr(PC, "_pilots_check", lambda q: dict(weak, channel="L"))
    pc = PC.continuity([part], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert "pair checked by its block check alone" in pc.detail and "half a block" in pc.detail, pc.detail
    assert pc.figures["byBlocksAlone"] == ["pair"], pc.figures
    # and the pilots, which could not show one frame, are not said to have timed it
    assert "timed with the pilot tones" not in pc.detail, pc.detail
