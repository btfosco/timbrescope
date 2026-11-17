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


def _recipe_project(st, name="Recipes"):
    """A project with two runs a recipe's steps took, kept as one recipe run, and the level picked for the recipe."""
    s = st.new_project(name, ST.defaults())
    raw = Raw("thd", 48000, {"L": np.ones((2, 8), np.float32), "R": np.zeros((2, 8), np.float32)}, {"f": 1000.0})
    for k in range(2):
        s.add_run("thd", ST.defaults(), raw, {"summary": f"step {k + 1}"}, {"pass": True},
                  {"recipe": {"id": "mine", "name": "Mine", "run": "q0001", "step": k, "stepName": f"Step {k + 1}", "pass": 1, "level": "2 V"},
                   "load": 8.0})
    s.data["recipeRuns"] = [{"id": "q0001", "recipe": "mine", "job": "j0001", "state": "done",
                             "steps": [{"name": f"Step {k + 1}", "runId": f"r000{k + 1}"} for k in range(2)]}]
    s.data.update(recipeRunCount=1, recipeLevels={"mine": {"level": "2v"}}, jobCount=1)
    s.save()
    return s


def test_a_recipe_s_runs_say_so_in_the_index_and_a_template_starts_without_recipe_runs(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = _recipe_project(st)
    assert [r["recipe"] for r in s.runs] == [{"id": "mine", "run": "q0001", "step": k, "pass": 1, "level": "2 V"} for k in range(2)]
    assert [r["load"] for r in s.runs] == [8.0, 8.0] and s.run_record("r0002")["load"] == 8.0
    tpl = st.save_as(s, None, "Template", include_runs=False)
    assert tpl.data["recipeRuns"] == [] and tpl.data["recipeRunCount"] == 0 and "jobCount" not in tpl.data
    assert tpl.data["recipeLevels"] == {"mine": {"level": "2v"}}                   # the levels picked are settings: they stay
    again = st.open_project(tpl.path)
    assert again.data["recipeRuns"] == [] and again.data["recipeRunCount"] == 0
    full = st.save_as(s, None, "Copy", include_runs=True)                          # a copy with its runs keeps its recipe runs
    assert len(full.data["recipeRuns"]) == 1 and full.data["recipeRunCount"] == 1


def test_a_trashed_step_run_is_marked_on_its_recipe_run_and_an_imported_run_keeps_its_recipe_run_as_where_it_came_from(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = _recipe_project(st)
    s.delete_run("r0002")
    assert [x.get("trashed") for x in s.data["recipeRuns"][0]["steps"]] == [None, True]
    assert st.open_project(s.path).data["recipeRuns"][0]["steps"][1]["trashed"] is True          # kept in the file
    s.restore_run("r0002")
    assert all("trashed" not in x for x in s.data["recipeRuns"][0]["steps"])
    other = st.new_project("Other", ST.defaults())
    rec = s.run_record("r0001")
    info = other.import_run(rec, (s.path / "runs" / "r0001.npz").read_bytes(), {"project": s.name, "id": "r0001"})
    got = other.run_record(info["id"])
    assert "recipe" not in got and "recipe" not in info                               # q0001 is no recipe run of this project
    assert got["importedFrom"] == {"project": "Recipes", "id": "r0001", "recipe": rec["recipe"]} and info["importedFrom"] == got["importedFrom"]
