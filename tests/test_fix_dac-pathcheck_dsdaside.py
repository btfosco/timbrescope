"""A DSD record with no tone, played without pilots because none can be played round a DSD stream, is named and left
out of continuity's word [design 8.5; not-built item 25].

[design 8.5] times digital zero and DSD silence by a pilot before and after; pilots round a DSD stream are not built
(not-built item 25: dac.run raises NotBuilt), so app.dacsource plays dsd:zero and dsd:silence with none. Neither has a
tone, nor periods the grid can compare, so nothing in them can show a slip. They were held against the run as records
that could have been timed and were not: a DSD out-of-band run on a perfect path, its 0 dB SA-CD tone confirmed by its
block check, read "cannot tell ... Nothing could show a slip in dsd:zero, dsd:silence". Such a record is the program's
own choice not to time, as the rate-check tone is (dac.pathcheck._set_aside): it is named and does not hold the run.

The control: a PCM record with no tone still holds the run at "cannot tell", since every PCM plan asks for pilots round
it. The run goes through app.dacsource.acquire and app.dacanalyse.analyse in demo, the simulated analyzer recording the
simulated DSD-capable DAC, as tests/test_dac_dsd_app.py runs it."""
from __future__ import annotations

import pytest

from dac import pathcheck as PC
from dac import run as RUN
from dac.sink.base import StreamStatus
from test_dac_dsd_app import _demo, _settings, native  # noqa: F401
from test_dac_pathcheck import _make, _part, _tone

def said(pc):
    """All a continuity check says: its words (a count, since records are rows of their own) and each record's row."""
    from dac import names as _NM
    return " ".join([pc.detail] + [" ".join(r) for r in _NM.continuity_rows(pc.figures, pc.reasons)])



@pytest.fixture(scope="module")
def oob(native, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setattr(RUN, "DSD_WAIT_S", 1.0)
    try:
        raw, res = _demo(tmp_path_factory.mktemp("oob"), "oob", _settings(acquisitionS=0.25))
    finally:
        mp.undo()
    return raw, res


def _continuity(res):
    r = next(r for r in res["dac"]["results"] if r["procedure"] == "path.continuity")
    return r["checks"][0]


def test_a_dsd_out_of_band_run_on_a_perfect_path_is_confirmed_with_its_toneless_records_named(oob):
    raw, res = oob
    assert [p["name"] for p in raw.meta["parts"]] == ["dsd:zero", "dsd:silence", "dsd:t0"]
    pc = _continuity(res)
    f = pc["figures"]
    assert f["checked"] == ["dsd:t0"], f
    assert pc["word"] == "confirmed", pc["detail"]
    assert f["notTimed"] == [] and f["setAside"] == ["dsd:zero", "dsd:silence"], f
    assert "Nothing could show a slip in" not in pc["detail"], pc["detail"]
    for n in ("dsd:zero", "dsd:silence"):
        assert f"Not judged for continuity: {n}, it carries no tone to time" in pc["detail"], pc["detail"]
    assert "pilots round a DSD stream" in pc["detail"] and "not built" in pc["detail"], pc["detail"]


def test_a_pcm_record_with_no_tone_still_holds_the_run(native):
    t20 = _part("t20", _tone(-20.0), seconds=0.5)
    zero = _part("zero", _make("zero"), seconds=0.3, fit="unity")
    assert zero.spec.fmt == "pcm"
    pc = PC.continuity([t20, zero], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["notTimed"] == ["zero"] and pc.figures["setAside"] == [], pc.figures
    assert "zero" in said(pc) and "nothing in it could show a slip" in said(pc), said(pc)
