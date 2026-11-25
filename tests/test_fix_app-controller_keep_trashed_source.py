"""A run analysed again and kept while its source run goes to the trash: the keeping is refused in words (no internal
error), no run number is used up and nothing half-made is left; the next run kept is r0002. Keeping a re-analysis makes
a run from an existing recording [design F10 step 1, 2]."""
import numpy as np
import pytest

from app import reanalyse as RA
from app import settings as ST
from app.engine import Raw
from app.store import Store


def _session(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Keep", ST.defaults())
    s.add_run("noise", ST.defaults(), Raw("noise", 48000, {"L": np.ones(8)}, {}), {"summary": "first"}, None)
    return s


def _analysed(raw, record, changes=None, paired=None, rid=None):
    return {"settings": ST.defaults(), "results": {"summary": "again"}, "verdict": None, "changed": [],
            "assumed": [], "same": True}


def test_a_source_trashed_before_the_keep_is_refused_and_uses_no_number(tmp_path, monkeypatch):
    s = _session(tmp_path)
    monkeypatch.setattr(RA, "analyse_capture", _analysed)

    def trashed_meanwhile():                           # the source goes to the trash while the analysis runs
        s.delete_run("r0001")
        return True
    try:
        with pytest.raises(RA.Refused) as e:
            RA.analyse_again(s, "r0001", keep=True, current=trashed_meanwhile)
        assert e.value.status in (404, 409) and e.value.code == "no_such_run"
        assert s.data["runCount"] == 1
        assert sorted(p.name for p in (s.path / "runs").iterdir()) == []
        info = s.add_run("noise", ST.defaults(), Raw("noise", 48000, {"L": np.zeros(8)}, {}), {"summary": "next"}, None)
        assert info["id"] == "r0002"
    finally:
        s.release()


def test_a_kept_run_whose_recording_is_gone_uses_no_number(tmp_path):
    s = _session(tmp_path)
    try:
        (s.path / "runs" / "r0001.npz").unlink()
        with pytest.raises(OSError):
            s.add_run("noise", ST.defaults(), Raw("noise", 48000, {"L": np.ones(8)}, {}), {"summary": "x"}, None,
                      recording_of="r0001")
        assert s.data["runCount"] == 1
        assert not (s.path / "runs" / "r0002.json").exists()
    finally:
        s.release()
