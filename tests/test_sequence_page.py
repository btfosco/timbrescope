"""The Test sequences page while a sequence runs (0.52.0): each step's status, in one word the window and the API share;
the ticks that turn a step off, saved with the project, the steps that use its result turned off with it and Undo; Abort
this step, which ends one step and lets the sequence go on; Run again what failed; why a run ended early; a timed rest
and its Skip; sequence files of earlier versions; the step counts. And the proof that a sequence run with every step
ticked saves the same runs with the same figures as 0.51.0 did, on the seeded simulation, analogue and DAC."""
import copy
import hashlib
import json
import re
import time
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

import app.engine as E  # noqa: E402  (before any measurement module)
from app import canned  # noqa: E402
from app import recipes as RC  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import ApiError, Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from qa403.fake import FakeAnalyzer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures" / "sequence_runs_0.51.0.json"
BY = "the Test sequences page test, on the simulated analyzer"


def device(tmp_path, gain=20.0, realtime=False):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain, dut_clip_v=12.0, dut_knee=0.9,   # noqa: E731
                                realtime=realtime)
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("A line stage")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A line stage", "load": 10000.0}})
    c.connect()
    return c


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)


def through(c, jid, during=None, timeout=240.0):
    """Carry a job to its end, answering each stop (Continue, a typed answer, the first choice), calling `during`."""
    end = time.monotonic() + timeout
    while True:
        j = c.job_info(jid)
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        if during is not None:
            during(j)
        if j["state"] == "waiting":
            p = j["prompt"]
            kw = {"choice": p["choices"][0]["id"]} if "choice" in (p.get("needs") or "") else {"answer": "x"} if "answer" in (p.get("needs") or "") else {}
            try:
                c.continue_job(jid, by=BY, prompt=p["n"], **kw)
            except ApiError:
                pass
        assert time.monotonic() < end, j
        time.sleep(0.02)


def statuses(j):
    return [s.get("status") for s in j["recipe"]["steps"]]


# -- the words ----------------------------------------------------------------------------------------------------------
def test_one_word_per_status_in_the_api_and_the_window():
    js = (ROOT / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    block = js[js.index("QA.STEP_STATUS = {"):js.index("QA.STATUS_ORDER")]
    keys = re.findall(r"^\s+(?:'([^']+)'|\"([^\"]+)\"|(\w+)): \{ word: '([^']+)'", block, re.M)
    shown = {(a or b or c): w for a, b, c, w in keys}
    assert set(shown) == set(RC.STEP_STATUSES)
    for k, w in shown.items():                         # each the API's word, capitalised (the window's apostrophe)
        assert w.replace("’", "'").lower() == k, (k, w)
    assert "Couldn’t run" in shown.values() and "Aborted" in shown.values() and "Turned off" in shown.values()
    assert "at skipped" not in js


# -- turning steps off --------------------------------------------------------------------------------------------------
def test_a_tick_turned_off_takes_its_dependents_with_it_is_saved_in_the_project_and_undone(tmp_path):
    c = device(tmp_path)
    file = canned.CANNED_DIR / "phono-solid.json"
    before = file.read_bytes()
    deps = RC.depends_on(RC.check(next(r for r in canned.load() if r["id"] == "phono-solid"))["steps"])
    assert deps == {1: [{"step": 0, "uses": "the gain step 1 measures"}]}     # the noise's SNR from the gain step 1 reads
    a = c.set_recipe_steps("phono-solid", [0])
    assert a["off"] == [0, 1] and a["added"] == [1]
    assert a["dependsOn"] == [{"step": 1, "uses": 0, "words": "the gain step 1 measures"}]
    assert c.session.data["recipeOff"]["phono-solid"] == [{"step": 0, "meas": "thd"}, {"step": 1, "meas": "noise"}]
    assert c.recipe_steps("phono-solid")["off"] == [0, 1]
    assert file.read_bytes() == before                  # the built-in file is never written
    assert c.set_recipe_steps("phono-solid", [])["off"] == []      # Undo: the list as it was
    assert "recipeOff" not in c.session.data
    # a dependent turned on again while its step is off goes off with it again
    assert c.set_recipe_steps("phono-solid", [0])["off"] == [0, 1]
    # a recipe changed since: an entry whose place holds another measurement is let go (its step ticked again)
    c.session.data["recipeOff"]["phono-solid"] = [{"step": 2, "meas": "thd"}]
    assert c.recipe_steps("phono-solid")["off"] == []
    with pytest.raises(ApiError) as e:
        c.set_recipe_steps("phono-solid", [99])
    assert e.value.status == 400
    c.shutdown()


def test_a_step_turned_off_doesn_t_run_reads_turned_off_and_the_counts_leave_it_out(tmp_path):
    c = device(tmp_path)
    c.set_recipe_steps("line-solid", [3, 8])            # Distortion across the band, Output impedance
    confirm(c)
    jid = c.run_recipe("line-solid", show=False)["id"]
    seen = []
    j = through(c, jid, lambda j: seen.append(((j["progress"].get("recipe") or {}).get("step"), (j["progress"].get("recipe") or {}).get("steps"))))
    assert j["state"] == "done"
    st = statuses(j)
    assert st[3] == st[8] == "turned off" and j["recipe"]["steps"][3]["why"] == "You turned it off."
    assert j["recipe"]["steps"][3]["enabled"] is False and j["recipe"]["steps"][3]["off"] is True
    assert all(s in ("passed", "failed", "measured", "couldn't run") for k, s in enumerate(st) if k not in (3, 8))
    ran = {r.get("step") for r in j["results"]}
    assert 3 not in ran and 8 not in ran
    assert {n for _, n in seen if n} == {7}             # "step k of 7": the 9 steps less the 2 turned off
    assert max(k for k, _ in seen if k) == 7            # never "7 of 8", nor "8 of 9" at the end
    kept = c.recipe_runs()[-1]
    assert [s.get("status") for s in kept["steps"]] == st
    c.shutdown()


# -- a sequence file of an earlier version ---------------------------------------------------------------------------------
def test_a_file_without_the_new_fields_runs_every_step_and_a_project_without_ticks_too(tmp_path):
    raw = next(r for r in canned.load() if r["id"] == "quick")
    assert "rest" not in json.dumps(raw) and RC.check(raw)["steps"] == RC.check(RC.stored(RC.check(raw)))["steps"]
    c = device(tmp_path)
    assert "recipeOff" not in c.session.data and c.recipe_steps("quick")["off"] == []
    with c.lock:
        assert c._kept_off("quick", RC.check(raw)["steps"]) == []
    c.shutdown()


def test_a_timed_rest_is_checked_and_kept():
    base = {"name": "R", "steps": [{"meas": "rest", "seconds": 30}, {"meas": "noise"}]}
    clean = RC.check(base)
    assert clean["steps"][0] == {"name": RC.REST_NAME, "meas": "rest", "settings": {}, "preset": "", "load": None, "ask": "",
                                 "note": "", "limit": False, "onFail": "continue", "seconds": 30.0}
    assert RC.check(RC.stored(clean))["steps"] == clean["steps"]                    # saved and read back the same
    assert RC.check({"name": "R", "steps": [{"meas": "rest"}, {"meas": "noise"}]})["steps"][0]["seconds"] == RC.REST_DEFAULT_S
    for bad, field in (({"meas": "rest", "seconds": 1}, "seconds"), ({"meas": "rest", "seconds": 4000}, "seconds"),
                       ({"meas": "rest", "ask": "Wait"}, "ask"), ({"meas": "rest", "load": 8}, "load")):
        with pytest.raises(RC.RecipeError) as e:
            RC.check({"name": "R", "steps": [bad, {"meas": "noise"}]})
        assert e.value.field == field and e.value.step == 0
    with pytest.raises(RC.RecipeError, match="last step"):
        RC.check({"name": "R", "steps": [{"meas": "noise"}, {"meas": "rest"}]})
    with pytest.raises(RC.RecipeError, match="timed rest"):
        RC.check({"name": "R", "steps": [{"meas": "noise", "seconds": 3}]})
    # the power amplifier sequences rest 2 minutes before Power bandwidth; its stop stays, and the Run sheet's warning
    for rid in ("amp-solid", "amp-valve"):
        r = RC.check(next(x for x in canned.load() if x["id"] == rid))
        k = next(i for i, s in enumerate(r["steps"]) if s["name"] == "Power bandwidth")
        assert r["steps"][k - 1]["meas"] == "rest" and r["steps"][k - 1]["seconds"] == 120.0
        assert r["steps"][k]["ask"].endswith("its load must take the full power.") and "Its load must take the full power." in r["before"]


def test_a_rest_counts_down_with_the_outputs_silent_and_skip_ends_it(tmp_path):
    """On the simulation's own time: 60 s of it at 24 times the wall clock's pace take 2.5 s (unpaced, at once)."""
    c = device(tmp_path, realtime=24)
    c.save_recipe({"name": "Rest then measure", "session": {"dut": "device"},
                   "steps": [{"meas": "noise", "name": "Noise first"}, {"meas": "rest", "name": "A short rest", "seconds": 60},
                             {"meas": "noise", "name": "Noise again"}]})
    rid = next(r["id"] for r in c.recipes() if r["name"] == "Rest then measure")
    confirm(c)
    t0 = time.monotonic()
    seen = []

    def watch(j):
        p = j["progress"]
        if p.get("measurement") == "rest":
            seen.append((p["rest"]["left"], c.qa.armed_channels if getattr(c.qa, "ceiling_dbv", None) is not None else None,
                         statuses(j)[1], p["recipe"]["step"]))
    j = through(c, jid := c.run_recipe(rid, show=False)["id"], watch)
    assert j["state"] == "done" and time.monotonic() - t0 >= 2.5
    assert statuses(j) == ["passed" if j["recipe"]["steps"][0]["status"] == "passed" else j["recipe"]["steps"][0]["status"], "done",
                           j["recipe"]["steps"][2]["status"]]
    assert seen and all(s == "running" for _, _, s, _ in seen) and all(k == 2 for *_, k in seen)
    assert seen[0][0] <= 60.0 and seen[-1][0] < seen[0][0]                  # it counts down, in the rest's own seconds
    assert all(armed is None for _, armed, _, _ in seen)                    # nothing armed: the outputs silent
    # Skip: on with the next step at once; the rest reads skipped
    t0 = time.monotonic()

    def skip(j):
        p = j["progress"]
        if p.get("measurement") == "rest":
            c.skip_rest(jid2, p["index"])
    jid2 = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid2, skip)
    assert statuses(j)[1] == "skipped" and j["recipe"]["steps"][1]["why"] == "You skipped it." and time.monotonic() - t0 < 2.5
    c.shutdown()


# -- Abort this step -----------------------------------------------------------------------------------------------------
def test_abort_this_step_ends_it_alone_and_the_sequence_goes_on(tmp_path, monkeypatch):
    c = device(tmp_path)
    jid = None
    real = E.ACQUIRE["tvl"]

    def tvl(ctx):                                      # the level sweep's first step: Abort this step pressed
        c.abort_step(jid, c.jobs[jid].step["index"])
        assert ctx.should_stop()
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "tvl", tvl)
    confirm(c)
    jid = c.run_recipe("line-solid", show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "done"
    st = statuses(j)
    assert st[4] == "aborted" and j["recipe"]["steps"][4].get("aborted") is True
    assert "You aborted it" in j["recipe"]["steps"][4]["why"]
    rows = [r for r in j["results"] if r.get("step") == 4]
    assert all(r.get("cancelled") and r["verdict"] is None for r in rows)    # saved as a Stop saves it: cut short, ungraded
    assert all(s not in ("not run yet", "skipped") for s in st[5:])          # the rest of the sequence ran
    assert not c.jobs[jid].abort.is_set()
    kept = c.recipe_runs()[-1]
    assert kept["steps"][4]["status"] == "aborted" and kept["steps"][4]["aborted"] is True and kept["state"] == "done"
    with pytest.raises(ApiError) as e:                  # no step running
        c.abort_step(jid, 4)
    assert e.value.code == "not_running"
    c.shutdown()


def test_a_step_that_uses_an_aborted_step_s_result_is_skipped_with_the_cause(tmp_path, monkeypatch):
    c = device(tmp_path)
    jid = None
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        if c.jobs[jid].step["index"] == 0:
            c.abort_step(jid, 0)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    c.patch_settings({"session": {"load": 47000.0}})
    confirm(c)
    jid = c.run_recipe("phono-solid", show=False)["id"]
    j = through(c, jid)
    st = statuses(j)
    assert st[0] == "aborted" and st[1] == "skipped"
    assert j["recipe"]["steps"][1]["why"] == "It uses the gain step 1 measures, which was aborted."
    assert not [r for r in j["results"] if r.get("step") == 1]               # nothing played for it
    c.shutdown()


def test_stop_still_ends_the_whole_sequence_and_says_why(tmp_path, monkeypatch):
    c = device(tmp_path)
    jid = None
    real = E.ACQUIRE["fr"]

    def fr(ctx):
        c.cancel_job(jid)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "fr", fr)
    confirm(c)
    jid = c.run_recipe("line-solid", show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "cancelled"
    st = statuses(j)
    assert st[2] == "aborted" and all(s == "skipped" for s in st[3:])
    assert j["recipe"]["endedWhy"] == "You stopped the sequence at step 3, Response."
    assert j["recipe"]["steps"][3]["why"] == "The sequence was stopped before it."
    assert c.recipe_runs()[-1]["endedWhy"] == j["recipe"]["endedWhy"]
    c.shutdown()


# -- Run again what failed -----------------------------------------------------------------------------------------------
def test_run_again_runs_the_steps_named_with_those_whose_results_they_use_through_the_same_gates(tmp_path):
    c = device(tmp_path)
    c.patch_settings({"session": {"load": 47000.0}})
    with pytest.raises(ApiError) as e:                  # the hookup first, as a whole run asks
        c.run_recipe("phono-solid", show=False, only=[1])
    assert e.value.code == "hookup_not_confirmed"
    confirm(c)
    j = through(c, c.run_recipe("phono-solid", show=False, only=[1])["id"])
    st = statuses(j)
    assert st[2:] == ["turned off"] * 4 and st[0] != "turned off" and st[1] != "turned off"
    assert j["recipe"]["only"] == [0, 1]                # step 1's gain, which step 2 uses, measured again with it
    assert j["recipe"]["steps"][2]["why"] == "Not in this run: only the steps run again ran."
    assert {r.get("step") for r in j["results"]} <= {0, 1}
    for bad in ([], [99], "1", [True]):
        with pytest.raises(ApiError):
            c.run_recipe("phono-solid", show=False, only=bad)
    c.shutdown()


def test_a_new_run_starts_with_every_step_not_run_yet(tmp_path):
    c = device(tmp_path)
    c.patch_settings({"session": {"dut": "none"}})
    confirm(c)
    j = through(c, c.run_recipe("quick", show=False)["id"])
    assert "not run yet" not in statuses(j)
    first = []
    jid = c.run_recipe("quick", show=False)["id"]
    first.append(statuses(c.job_info(jid)))
    through(c, jid)
    assert all(s in ("not run yet", "running") for s in first[0])           # nothing of the run before
    c.shutdown()


# -- over the API ---------------------------------------------------------------------------------------------------------
def test_the_routes(tmp_path):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)   # noqa: E731
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=make)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        cl.new_project("API")
        r = cl.request("PUT", "/api/v1/recipes/phono-solid/steps", {"off": [0]})
        assert r["off"] == [0, 1] and r["added"] == [1]
        assert cl.request("GET", "/api/v1/recipes/phono-solid/steps")["off"] == [0, 1]
        assert cl.request("GET", "/api/v1/state")["recipeOff"] == {"phono-solid": [0, 1]}
        steps = next(x for x in cl.request("GET", "/api/v1/recipes")["recipes"] if x["id"] == "phono-solid")["steps"]
        assert steps[1]["uses"] == [0] and "uses" not in steps[0]
        with pytest.raises(ClientError) as e:
            cl.request("PUT", "/api/v1/recipes/phono-solid/steps", {"off": [0], "on": [1]})
        assert e.value.status == 400
        with pytest.raises(ClientError) as e:
            cl.request("POST", "/api/v1/jobs/j1/abort-step", {"step": 0})
        assert e.value.status == 404
    finally:
        ctl.shutdown()
        srv.stop()


# -- the same runs and figures as 0.51.0 -------------------------------------------------------------------------------------
_VOL = {"created", "createdUtc", "id", "runId", "at", "when", "started", "finished", "job", "appVersion", "elapsed", "seconds",
        "took", "duration", "path", "recipeRun", "run"}


def _clean(v):
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if k not in _VOL}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, float):
        return float(f"{v:.6g}")
    return v


def _digest(v) -> str:
    return hashlib.sha256(json.dumps(_clean(v), sort_keys=True, default=str).encode()).hexdigest()


def _run_whole(tmp_path, rid):
    """A built-in sequence run through with every step ticked on the seeded simulation, as 0.51.0's fixture was made
    (each stop answered; a timed rest skipped at once): what it saved, digested."""
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Golden")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    if rid.startswith("dac-"):
        c.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
        c.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter", "acquisitionS": 0.25, "formats": "48k/24"}})
    else:
        c.patch_settings({"session": {"dut": "none"}} if rid in ("quick", "analyzer") else {"session": {"dut": "device", "load": 8.0, "loadWatts": 200.0}})
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]

    def rest(j):
        if j["progress"].get("measurement") == "rest":
            c.skip_rest(jid, j["progress"]["index"])
    j = through(c, jid, rest, timeout=600)
    runs = []
    for r in j["results"]:
        if r.get("runId"):
            rec = c.run_record(r["runId"])
            runs.append({"meas": rec["meas"], "summary": r.get("summary"), "results": _digest(rec["results"]),
                         "verdict": _clean(rec.get("verdict")), "settings": _digest(rec["settings"])})
    kept = [[{"name": s["name"], "meas": s["meas"], "state": s["state"], "pass": s["pass"], "why": s.get("why"), "summary": s.get("summary")}
             for s in k["steps"] if s["meas"] != "rest"] for k in c.recipe_runs() if k.get("job") == jid]
    c.shutdown()
    return {"state": j["state"], "error": j.get("error"), "runs": runs, "kept": kept}


@pytest.mark.parametrize("rid", ["quick", "amp-solid", "dac-quick"])
def test_a_whole_sequence_saves_the_same_runs_and_figures_as_0_51_0(tmp_path, rid):
    """Every measurement each step makes, with the settings it saves, its figures, its verdict and its summary, as 0.51.0
    saved them (tests/fixtures/sequence_runs_0.51.0.json, made by the same code on 0.51.0); a step's number in its
    sequence moves by one after the rest the amplifier sequences gain, and nothing else."""
    if rid.startswith("dac-"):
        pytest.importorskip("dac.native")
    want = json.loads(FIX.read_text(encoding="utf-8"))[rid]
    got = _run_whole(tmp_path, rid)
    norm = lambda t: re.sub(r"[Ss]tep \d+", "step N", t or "")      # noqa: E731
    assert (got["state"], got["error"]) == (want["state"], want["error"])
    assert [{k: v for k, v in x.items()} for x in got["runs"]] == want["runs"]
    assert [[dict(s, why=norm(s["why"])) for s in k] for k in got["kept"]] == [[dict(s, why=norm(s["why"])) for s in k] for k in want["kept"]]
