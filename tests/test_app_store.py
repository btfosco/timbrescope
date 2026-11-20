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
    info = s.add_run("thd", ST.defaults(), raw, {"summary": "THD+N −107 dB"}, {"pass": True, "limitsOn": True})
    assert info["id"] == "r0001" and info["verdict"] is True and info["limitsOn"] is True and info["wiring"] == "balanced, stereo"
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


def test_a_template_keeps_its_reference_curves_with_their_files(tmp_path):
    """Audit reports-5: a template (saved without its runs) listed the LTspice references but had none of their files, so
    each listed curve answered 404. The curves are the design's: they go with it, files and all."""
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Amp", ST.defaults())
    ref = s.add_reference("a filter", "pasted", [{"name": "V(out)", "f": [100.0, 1000.0], "db": [0.0, -1.0], "deg": [0.0, -10.0]}])
    tpl = st.save_as(s, None, "Template", include_runs=False)
    assert [r["id"] for r in tpl.references] == [ref["id"]] and tpl.reference(ref["id"])["traces"][0]["f"] == [100.0, 1000.0]
    assert [r["id"] for r in st.open_project(tpl.path).references] == [ref["id"]]
    tpl.add_reference("another", "pasted", [{"name": "V(out)", "f": [100.0], "db": [0.0], "deg": [0.0]}])
    assert [r["id"] for r in tpl.references] == [ref["id"], "x0002"]               # numbered on from the curves it took
    bare = st.new_project("Bare", ST.defaults())
    assert st.save_as(bare, None, "Bare template", include_runs=False).references == []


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


def test_past_200_recipe_runs_the_oldest_go_but_never_part_of_a_series(tmp_path):
    """Decisions F15 and R21: the project keeps the newest 200 recipe runs; the cut never splits a series (the rounds of
    one run at every level in turn): the oldest series goes whole."""
    from app.store import cap_recipe_runs
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Many", ST.defaults())
    assert s.RECIPE_RUNS_KEPT == 200

    def one(n, job, series=None):
        r = {"id": f"q{n:04d}", "job": job, "state": "done"}
        if series is not None:
            r["series"] = {"level": "level", "index": series[0], "of": series[1]}
        return r
    n = 0
    # a series of three rounds first, then single runs
    for k in range(3):
        n += 1
        s.add_recipe_run(one(n, "j0001", (k, 3)))
    for k in range(197):
        n += 1
        s.add_recipe_run(one(n, f"j{k + 2:04d}"))
    assert len(s.data["recipeRuns"]) == 200
    n += 1
    gone = s.add_recipe_run(one(n, "j0999"))                  # one over: the cut would take one round of three, so all three go
    assert [r["id"] for r in gone] == ["q0001", "q0002", "q0003"] and len(s.data["recipeRuns"]) == 198
    assert s.data["recipeRuns"][0]["id"] == "q0004" and s.data["recipeRuns"][-1]["id"] == f"q{n:04d}"
    n += 1
    gone = s.add_recipe_run(one(n, "j1000"))                  # under the cap: nothing goes
    assert gone == [] and len(s.data["recipeRuns"]) == 199
    # single runs go one at a time; two series side by side: only the older goes
    runs = [one(1, "a", (0, 2)), one(2, "a", (1, 2)), one(3, "b", (0, 2)), one(4, "b", (1, 2)), one(5, "c")]
    assert [r["id"] for r in cap_recipe_runs(runs, 4)] == ["q0001", "q0002"] and [r["id"] for r in runs] == ["q0003", "q0004", "q0005"]
    runs = [one(1, "x"), one(2, "y"), one(3, "z")]
    assert [r["id"] for r in cap_recipe_runs(runs, 2)] == ["q0001"] and len(runs) == 2
    s.save()
    again = st.open_project(s.path)
    assert len(again.data["recipeRuns"]) == 199


def test_an_imported_run_keeps_its_notes_on_its_graph_in_the_index(tmp_path):
    """Audit reports2-11: import_run copied name, note and flags into the index but not the notes on the graph, which the
    window reads from the index; its first edit there then replaced the record's notes with its own list."""
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Source", ST.defaults())
    raw = Raw("thd", 48000, {"L": np.ones((2, 8), np.float32), "R": np.zeros((2, 8), np.float32)}, {"f": 1000.0})
    s.add_run("thd", ST.defaults(), raw, {"summary": "THD+N −107 dB"}, {"pass": True})
    notes = [{"view": "Spectrum", "x": 2000.0, "y": -80.0, "text": "the second harmonic"}, {"view": "Spectrum", "x": 60.0, "y": -120.0, "text": "hum?"}]
    s.update_run("r0001", annotations=notes)
    other = st.new_project("Other", ST.defaults())
    info = other.import_run(s.run_record("r0001"), (s.path / "runs" / "r0001.npz").read_bytes(), {"project": s.name, "id": "r0001"})
    assert info["annotations"] == notes and other.runs[-1]["annotations"] == notes
    assert st.open_project(other.path).runs[-1]["annotations"] == notes                 # kept in the project's file
