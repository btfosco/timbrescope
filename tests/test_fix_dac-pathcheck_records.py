"""Continuity reads every record of a run, and a record nothing could time keeps the run from "confirmed"
[design 6.2, 7.3; design errata E19].

A part read one range up, or its first range read again [design 7.2 items 2, 3], is a record of its own and is checked
as one. A record with no smallest slip at all (no tone to time, no pilots round it, no periods to compare) was not
checked; a run that holds one can't be confirmed on the others. Parts are built with tests/test_dac_pathcheck.py's
helpers."""
from __future__ import annotations

import dataclasses

import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.sim.faults import fault
from dac.sink.base import StreamStatus
from test_dac_pathcheck import RATE, T0, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402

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


def test_a_splice_in_the_reading_one_range_up_fails_continuity():
    sig = _tone(-1.0)
    clean = _part("t1", sig, seconds=0.4, fit="unity")
    spliced = _part("t1", sig, faults=[fault("repeat", at=int((T0 + 0.2) * RATE), count=4)], seconds=0.4,
                    fit="unity")
    assert PC.continuity([clean], StreamStatus()).word == "confirmed"
    pc = PC.continuity([dataclasses.replace(clean, up=spliced)], StreamStatus())
    assert pc.word == "failed", pc.detail
    assert "t1 one range up" in pc.detail, pc.detail
    pc = PC.continuity([dataclasses.replace(clean, again=spliced)], StreamStatus())
    assert pc.word == "failed" and "t1 read again" in pc.detail, pc.detail


def test_a_record_nothing_could_time_keeps_the_run_from_confirmed():
    timed = _part("t1", _tone(-1.0), seconds=0.4)
    # a record with no tone to time, no pilots round it and no periods to compare: nothing could show a slip in it,
    # and it is not one the program itself chooses not to time (that one is named and set aside, see
    # tests/test_fix_dac-pathcheck_setaside.py), so it holds the run at "cannot tell"
    untimed = _part("zero", _make("zero"), seconds=0.3, fit="unity")
    assert PC.continuity([timed], StreamStatus()).word == "confirmed"
    assert PC.continuity([untimed], StreamStatus()).word == "not shown"
    pc = PC.continuity([timed, untimed], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert "zero" in said(pc) and pc.figures["notTimed"] == ["zero"], (said(pc), pc.figures)
