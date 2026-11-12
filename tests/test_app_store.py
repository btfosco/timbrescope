import json

import numpy as np
import pytest

from app import settings as ST
from app.engine import Raw
from app.store import ProjectExists, SessionUnreadable, Store


def test_projects_and_runs_round_trip(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Preamp rev B", ST.defaults())
    assert s.path.name == "Preamp rev B.qa403" and (s.path / "project.json").exists() and s.name == "Preamp rev B"
    raw = Raw("thd", 48000, {"L": np.ones((2, 8), np.float32), "R": np.zeros((2, 8), np.float32)}, {"f": 1000.0, "steps": [{"a": None}]})
    info = s.add_run("thd", ST.defaults(), raw, {"summary": "THD+N −107 dB"}, {"pass": True})
    assert info["id"] == "r0001" and info["verdict"] is True and info["wiring"] == "balanced, stereo"
    s._raw_cache.clear()
    back = s.raw("r0001")
    assert back.meas == "thd" and back.fs == 48000 and back.meta["f"] == 1000.0 and back.meta["steps"][0]["a"] is None
    assert np.array_equal(back.arrays["L"], raw.arrays["L"])
    assert s.run_record("r0001")["results"]["summary"] == "THD+N −107 dB"
    s.log("hookup", "Confirmed")
    s2 = st.open_project(s.path)
    assert [r["id"] for r in s2.runs] == ["r0001"] and s2.data["log"][-1]["kind"] == "hookup"
    assert st.list_projects()[0]["runs"] == 1
    with pytest.raises(ProjectExists):
        st.new_project("Preamp rev B", ST.defaults())
    copy = st.save_as(s2, None, "Preamp rev C", include_runs=True)
    assert copy.runs and (copy.path / "runs" / "r0001.npz").exists() and copy.name == "Preamp rev C"
    tpl = st.save_as(s2, tmp_path / "elsewhere" / "Template", "Template", include_runs=False)
    assert tpl.path == tmp_path / "elsewhere" / "Template.qa403" and tpl.runs == []
    assert [e["name"] for e in st.recent()][:2] == ["Template", "Preamp rev C"]
    s2.delete_run("r0001")
    assert s2.runs == [] and not (s2.path / "runs" / "r0001.npz").exists()
    with pytest.raises(KeyError):
        st.open_project(tmp_path / "nothing here")
    st.delete_project(copy)
    assert not copy.path.exists() and all(e["name"] != "Preamp rev C" for e in st.recent())
    st.forget(str(tpl.path))
    assert all(e["path"] != str(tpl.path) for e in st.recent())
    assert st.prefs() == {"openLastAtStart": False, "followRuns": True} and st.set_prefs({"openLastAtStart": True})["openLastAtStart"]
    with pytest.raises(ValueError):
        st.set_prefs({"nonsense": 1})
    st2 = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")      # the recent list and preferences persist
    assert st2.prefs()["openLastAtStart"] and st2.recent()[0]["name"] == "Preamp rev B"


def test_a_folder_from_before_projects_still_opens(tmp_path):
    st = Store(tmp_path)
    old = tmp_path / "2026-11-10_092327_api-check"
    (old / "runs").mkdir(parents=True)
    (old / "session.json").write_text(json.dumps({"version": 1, "created": "2026-11-10T09:23:27", "runs": [], "log": [],
                                                  "settings": {"session": {"name": "API check"}}}))
    s = st.open_project(old)
    assert s.name == "API check" and s.file == "session.json"
    s.log("project", "Opened")
    assert json.loads((old / "session.json").read_text())["log"][-1]["text"] == "Opened"
    assert [e["name"] for e in st.list_projects()] == ["API check"]
    bad = tmp_path / "not a project"
    bad.mkdir()
    with pytest.raises(SessionUnreadable):
        st.open_project(bad)
