import json

import numpy as np
import pytest

from app import settings as ST
from app.engine import Raw
from app.store import ProjectExists, SessionUnreadable, Store
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402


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
    st.delete_project(copy.path)
    assert not copy.path.exists() and all(e["name"] != "Preamp rev C" for e in st.recent())
    st.forget(str(tpl.path))
    assert all(e["path"] != str(tpl.path) for e in st.recent())
    assert st.prefs() == {"openLastAtStart": False, "followRuns": True, "resultLayout": "columns", "checkForRelease": True} and st.set_prefs({"openLastAtStart": True})["openLastAtStart"]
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


# -- F10's first step: a kept capture read on its own, the version in every record, a project in use ----------------------

def _one_run(st, name="Kept"):
    s = st.new_project(name, ST.defaults())
    raw = Raw("thd", 48000, {"L": np.arange(16, dtype=np.float32).reshape(2, 8), "R": np.zeros((2, 8), np.float32)},
              {"f": 1000.0, "steps": [{"a": None, "b": [1, 2]}], "analyzer": {"rate": 48000}})
    s.add_run("thd", ST.defaults(), raw, {"summary": "THD+N −107 dB"}, {"pass": True})
    return s, raw


def test_every_new_record_names_the_program_version_that_made_it(tmp_path):
    from app import APP_VERSION
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s, _ = _one_run(st)
    assert s.run_record("r0001")["appVersion"] == APP_VERSION and APP_VERSION
    assert json.loads((s.path / "runs" / "r0001.json").read_text())["appVersion"] == APP_VERSION


def test_a_kept_capture_reads_on_its_own_as_through_its_project_with_one_reader(tmp_path, monkeypatch):
    import app.store as SR
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s, raw = _one_run(st)
    npz = s.path / "runs" / "r0001.npz"
    alone = SR.read_capture(npz)
    assert (alone.meas, alone.fs, alone.meta) == ("thd", 48000, {"f": 1000.0, "steps": [{"a": None, "b": [1, 2]}], "analyzer": {"rate": 48000}})
    assert set(alone.arrays) == {"L", "R"} and np.array_equal(alone.arrays["L"], raw.arrays["L"]) and alone.arrays["L"].dtype == np.float32
    got, rec = SR.read_kept(npz)                                   # with the record beside it
    assert rec == s.run_record("r0001") and np.array_equal(got.arrays["L"], raw.arrays["L"])
    lone = tmp_path / "lone"
    lone.mkdir()
    (lone / "r0001.npz").write_bytes(npz.read_bytes())
    assert SR.read_kept(lone / "r0001.npz")[1] is None             # standing alone: no record
    with pytest.raises(KeyError):
        SR.read_capture(lone / "r0002.npz")
    calls = []                                                     # Session.raw reads through the same function
    real = SR.read_capture
    monkeypatch.setattr(SR, "read_capture", lambda p: calls.append(p) or real(p))
    fresh = SR.read_project(s.path)
    back = fresh.raw("r0001")
    assert calls == [npz] and back.meta == alone.meta and np.array_equal(back.arrays["R"], alone.arrays["R"])
    with pytest.raises(KeyError):
        fresh.raw("r0009")


def test_a_project_read_from_a_script_is_neither_remembered_nor_marked_in_use(tmp_path):
    import app.store as SR
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s, _ = _one_run(st)
    s.release()
    before = st.recent()
    r = SR.read_project(s.path)
    assert [x["id"] for x in r.runs] == ["r0001"] and st.recent() == before and not SR.project_in_use(s.path)
    with pytest.raises(KeyError):
        SR.read_project(tmp_path / "nowhere")
    (tmp_path / "plain").mkdir()
    with pytest.raises(SessionUnreadable):
        SR.read_project(tmp_path / "plain")


def test_an_open_project_is_in_use_until_it_is_let_go_and_the_mark_never_leaves_it(tmp_path):
    """Store.open_project and new_project hold an advisory lock on the project's in-use file; another opener (here the
    same process through another descriptor, as the command line would be) can tell. Closing it, or the session going,
    lets go; the lock file goes into no export."""
    import gc
    import zipfile
    import app.store as SR
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s, _ = _one_run(st)
    assert SR.project_in_use(s.path)                               # new_project holds it
    s.release()
    assert not SR.project_in_use(s.path)
    o = st.open_project(s.path)
    assert SR.project_in_use(s.path)
    second = st.open_project(s.path)                               # a second open in this process shares the hold
    assert second._in_use is not None and SR.project_in_use(s.path)
    o.release()
    assert SR.project_in_use(s.path)                               # the second still has it open
    del second
    gc.collect()
    assert not SR.project_in_use(s.path)                           # the session gone, the lock let go
    third = st.open_project(s.path)
    z = st.export_project(third, tmp_path / "out.zip")
    with zipfile.ZipFile(z) as f:
        assert not [n for n in f.namelist() if SR.IN_USE_FILE in n] and any(n.endswith("runs/r0001.npz") for n in f.namelist())
    assert not SR.project_in_use(tmp_path / "nowhere")


_COLLECTED_INSIDE_HOLD = r"""
import gc, os, sys, threading
from pathlib import Path
import app.store as SR
from app import settings as ST

def say(word, code):
    print(word)
    sys.stdout.flush()
    os._exit(code)              # at once: a thread stopped with the lock taken would stop an orderly exit too

root = Path(sys.argv[1])
st = SR.Store(root / "projects", config_dir=root / "cfg")
gone = [st.new_project("Gone", ST.defaults())]        # held; this list has the only reference
gone_path = gone[0].path
stays = st.new_project("Stays", ST.defaults())
stays.release()
if not SR.project_in_use(gone_path) or SR.project_in_use(stays.path):
    say("WRONG START", 4)
real_open, seen = os.open, []

def opening(path, *a, **k):
    if str(path).endswith(SR.IN_USE_FILE) and SR._HELD_LOCK.locked() and not seen:
        seen.append(True)
        gone.clear()            # the last reference goes: its finalizer runs here, inside hold(), the lock taken
        gc.collect()
    return real_open(path, *a, **k)

os.open = opening
out = {}
th = threading.Thread(target=lambda: out.setdefault("held", stays.hold()), daemon=True)
th.start()
th.join(20)
os.open = real_open
if not seen:
    say("NOT MADE", 3)
if th.is_alive():
    say("STOPPED", 2)
fine = (out.get("held") is True and SR.project_in_use(stays.path) and not SR._HELD_LOCK.locked() and not SR._LET_GO
        and not SR.project_in_use(gone_path))             # the collected session's hold was let go as hold() left
stays.release()
fine = fine and not SR.project_in_use(stays.path)
say("FINE" if fine else "WRONG END", 0 if fine else 1)
"""


def test_a_session_collected_while_another_is_being_marked_in_use_does_not_stop_the_program(tmp_path):
    """A session's finalizer may run at any point, also inside hold() while the table of holds is locked, in the same
    thread. It must not wait for that lock (it would never get it). Here it is made to run exactly there: the last
    reference to a held session is dropped when hold() opens the in-use file. In a process of its own: where the
    fault is back the thread stops with the lock taken, and nothing after it in the same process could open or close
    a project, so the rest of the run would hang instead of this test failing."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    p = subprocess.run([sys.executable, "-c", _COLLECTED_INSIDE_HOLD, str(tmp_path)], capture_output=True, text=True,
                       timeout=180, env=env, cwd=str(tmp_path))
    said = p.stdout.strip().splitlines()[-1:] or [""]
    assert said != ["NOT MADE"], "the finalizer was not made to run inside hold(): the test no longer tests what it says"
    assert said != ["STOPPED"], "hold() never came back: a session's finalizer waited for the lock its own thread had taken"
    assert said == ["FINE"] and p.returncode == 0, (p.stdout, p.stderr[-2000:])


def test_a_session_collected_in_one_thread_while_another_has_the_holds_locked_is_let_go_afterwards(tmp_path):
    """A finalizer that finds the table of holds locked by another thread leaves its folder to be let go, and comes
    back at once; the thread that has the lock lets it go before leaving."""
    import gc
    import threading
    import app.store as SR
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    gone = [st.new_project("Gone", ST.defaults())]
    gone_path, key = gone[0].path, SR._held_key(gone[0].path)
    other = st.new_project("Other", ST.defaults())
    gc.collect()                                                   # earlier tests' sessions, if any are waiting, go first
    SR._HELD_LOCK.acquire()                                        # as hold() or release() has it, part way through
    try:
        def collect():
            gone.clear()
            gc.collect()
        th = threading.Thread(target=collect, daemon=True)
        th.start()
        th.join(20)
        assert not th.is_alive(), "the finalizer waited for the lock"
        assert key in SR._LET_GO and SR.project_in_use(gone_path)   # left to be let go, and not let go yet
    finally:
        SR._leave()                                                # leaving lets go of what was left (and frees the lock)
    assert key not in SR._LET_GO
    assert not SR.project_in_use(gone_path) and SR.project_in_use(other.path)
    other.release()


def test_a_project_closed_in_the_app_after_a_run_is_no_longer_in_use_and_reopened_is_again(tmp_path):
    """The app lets go of the project it leaves (closed, or another opened) at once, though a finished job still refers
    to its session; opened again in the same process, it is marked in use again (one hold, shared), so the command
    line's --keep is refused only while the app really has it open."""
    import gc
    import time
    import app.store as SR
    from app.controller import Controller
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("Locked")
        path = c.session.path
        c.patch_settings({"thd": {"fft": 8192}, "analyzer": {"settle": 0.1}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        j = c.run("thd", show=False)
        end = time.monotonic() + 60
        while c.job_info(j["id"])["state"] not in ("done", "failed", "cancelled"):
            assert time.monotonic() < end
            time.sleep(0.02)
        assert SR.project_in_use(path)
        c.close_project()
        gc.collect()
        assert not SR.project_in_use(path)                         # closed: let go, the finished job notwithstanding
        c.open_project(str(path))
        assert SR.project_in_use(path)                             # open again: in use again
        c.new_project("Other")
        gc.collect()
        assert not SR.project_in_use(path)                         # another project opened: the first let go
        assert SR.project_in_use(c.session.path)
    finally:
        c.shutdown()


def test_a_run_kept_from_another_runs_recording_copies_it_byte_for_byte(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s, raw = _one_run(st)
    info = s.add_run("thd", ST.defaults(), raw, {"summary": "again"}, {"pass": True},
                     {"reanalysedFrom": {"id": "r0001"}}, recording_of="r0001")
    assert info["id"] == "r0002" and info["reanalysedFrom"] == {"id": "r0001"}
    assert (s.path / "runs" / "r0002.npz").read_bytes() == (s.path / "runs" / "r0001.npz").read_bytes()
    assert s.run_record("r0002")["reanalysedFrom"] == {"id": "r0001"}


PART_S = 0.15                                      # each digital part's seconds: short, so the file stays quick


# -- the DAC-capable measurements' digital runs, kept and analysed again from their captures (F10, step 1, 6) -------------
# (the DAC-only measurements and the DAC check itself: tests/test_reanalyse_dac.py; the analogue ones: test_reanalyse.py)

@pytest.fixture(scope="module")
def digital_runs(tmp_path_factory):
    """A project holding a digital run of each DAC-capable measurement from the demo's simulated slow-filter DAC (the
    audio-device route's simulated sink: nothing plays to the computer's audio devices), each on one short part, after
    a DAC check kept for the device and format as tests/test_dac_recipes.py keeps one; the project closed."""
    import time
    import dac.native as N
    from dac.run import Plan
    from app import dacsource as DS
    from app import engine as E
    from app.controller import Controller
    tmp = tmp_path_factory.mktemp("digital")
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    mp.setattr(Controller, "DAC_GUARD", False)
    plans = DS.plans

    def one(meas, s, l1_dbfs=None):
        ps = plans(meas, s, l1_dbfs=l1_dbfs)
        p = next((x for x in ps if not x.pilots and "997" in x.name), next((x for x in ps if not x.pilots), ps[0]))
        return [Plan(p.name, p.spec, seconds=PART_S, ranges="one", pilots=p.pilots)]
    mp.setattr(DS, "plans", one)
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Digital runs")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A DAC"}})
        c.connect()
        c.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter", "acquisitionS": 0.25}})
        res = {"summary": "", "checks": [], "channels": {"L": {}, "R": {}},
               "dac": {"record": {"l1Dbfs": -0.5, "l2V": 1.99, "l2VByChannel": {"L": 1.99, "R": 1.99}}, "paths": [],
                       "sentence": "", "l1Dbfs": -0.5, "l2V": 1.99}}
        c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        runs = {}
        for m in ST.DAC_CAPABLE:
            j = c.run(m, show=False)
            end = time.monotonic() + 120
            while j["state"] not in ("done", "failed", "cancelled"):
                assert time.monotonic() < end, j
                time.sleep(0.05)
                j = c.job_info(j["id"])
            assert j["state"] == "done", (m, j)
            runs[m] = j["results"][-1]["runId"]
        path = c.session.path
        c.close_project()
    finally:
        c.shutdown()
        mp.undo()
        N.reset()
    return {"path": path, "runs": runs, "native": Path(run_native_dir())}


def test_every_dac_capable_measurement_s_digital_run_analysed_again_gives_its_stored_figures_exactly(digital_runs, monkeypatch):
    import app.store as SR
    from app import dacanalyse as DA
    from app import reanalyse as RA
    from qa403.fake import FakeAnalyzer
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(digital_runs["native"]))
    made = []
    init = FakeAnalyzer.__init__
    monkeypatch.setattr(FakeAnalyzer, "__init__", lambda self, *a, **kw: made.append(1) or init(self, *a, **kw))
    sess = Store(digital_runs["path"].parent / "again", config_dir=digital_runs["path"].parent / "cfg2").open_project(digital_runs["path"])
    assert set(digital_runs["runs"]) == set(ST.DAC_CAPABLE)
    for m, rid in digital_runs["runs"].items():
        rec = sess.run_record(rid)
        assert rec["results"]["generic"] == "dac" and rec["settings"]["dac"]["source"] == "Audio device"
        DA.clear_cache()                                           # from the capture, not the analysis kept in this process
        res = RA.analyse_again(sess, rid)
        assert json.dumps(RA._tree(res["results"])) == json.dumps(rec["results"]), m
        assert json.dumps(RA._tree(res["verdict"])) == json.dumps(rec["verdict"]), m
        assert res["sameAsKept"] is True and res["assumed"] == [] and res["resampler"]
        assert rec["resampler"] == res["resampler"] and res["compared"] == "exactly"       # which made the figures, kept
    assert made == []
