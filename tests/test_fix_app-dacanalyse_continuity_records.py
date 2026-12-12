"""Continuity is confirmed only where every record could show a slip of one frame [design 7.3; design errata E19].

[design 7.3]: "The smallest slip the record could have shown is printed with the continuity check. Where it is more than
one frame of the DAC's rate ... the check answers 'cannot tell'." A record whose block check confirms with a smallest
slip over a frame, or whose block check cannot tell, could not show one frame; beside a clean record the run is then
"cannot tell", not "confirmed". A block check that cannot tell gives no slip it could show, so the record's periods,
where they can show one, still count. Parts are built with tests/test_dac_pathcheck.py's helpers; the pair's block
reports are written by hand (only the word and the smallest slip are read here)."""
from __future__ import annotations

import dataclasses

import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.sink.base import StreamStatus
from test_dac_pathcheck import FS_HI, RATE, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402

FRAME_S = 1.0 / RATE


def said(pc):
    """All a continuity check says: its words (a count, since records are rows of their own) and each record's row."""
    from dac import names as _NM
    return " ".join([pc.detail] + [" ".join(r) for r in _NM.continuity_rows(pc.figures, pc.reasons)])


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


@pytest.fixture(scope="module")
def parts():
    timed = _part("t1", _tone(-1.0), seconds=0.4)
    # a pair (two tones: no predictor) with one period on its grid (no periods to compare) and no pilots: its block
    # report is all that could time it
    p = _part("pair", _make("pair", params={"name": "hf"}), fs=FS_HI, seconds=1.2)
    one = dataclasses.replace(p.grid, left=p.grid.left[:p.grid.period], right=p.grid.right[:p.grid.period], periods=1)
    return timed, dataclasses.replace(p, grid=one)


def _blocks(word, slip_s):
    return {"word": word, "smallestSlipS": slip_s, "text": f"{word.capitalize()}: written by the test."}


def test_a_record_that_could_not_show_one_frame_keeps_the_run_from_confirmed(parts):
    timed, pair = parts
    assert PC.continuity([timed], StreamStatus()).word == "confirmed"
    poor = dataclasses.replace(pair, blocks=_blocks("confirmed", 4 * FRAME_S))
    pc = PC.continuity([timed, poor], StreamStatus())
    assert pc.figures["notChecked"] == ["pair"], pc.figures
    assert pc.word == "cannot tell", pc.detail


def test_a_block_check_that_cannot_tell_with_a_poor_slip_does_not_confirm_beside_a_clean_record(parts):
    timed, pair = parts
    doubt = dataclasses.replace(pair, blocks=_blocks("cannot tell", 4 * FRAME_S))
    pc = PC.continuity([timed, doubt], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert "pair" not in pc.figures["checked"]
    assert "pair" in said(pc) and "the block check can't tell" in said(pc), said(pc)


def test_a_block_check_that_cannot_tell_leaves_a_sines_periods_to_show_a_slip():
    # the pair is timed as a sine but has no predictor (two tones); with its periods on the grid the period comparison
    # can show a slip of a frame. A block report that cannot tell, with a smallest slip over a frame, gives no slip of
    # its own and so does not hide the periods' figure
    pair = _part("pair", _make("pair", params={"name": "hf"}), fs=FS_HI, seconds=1.2)
    assert PC.timed_as_sine(pair)
    alone = PC.continuity([dataclasses.replace(pair, blocks=None)], StreamStatus())
    by_period = alone.figures["parts"]["pair"].get("periodsSmallestSlipS")
    assert by_period is not None and by_period <= FRAME_S, alone.figures["parts"]["pair"]
    pc = PC.continuity([dataclasses.replace(pair, blocks=_blocks("cannot tell", 4 * FRAME_S))], StreamStatus())
    info = pc.figures["parts"]["pair"]
    assert info["smallestSlipS"] is not None and info["smallestSlipS"] <= FRAME_S, info
    assert "pair" in pc.figures["checked"], pc.figures
