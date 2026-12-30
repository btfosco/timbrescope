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
from app import settings as ST  # noqa: E402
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
    block = js[js.index("QA.STEP_STATUS = {"):js.index("QA.STATUS_ORDER =")]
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
    assert deps == {1: [{"step": 0, "uses": "the gain that step 1 measures"}]}     # the noise's SNR from the gain step 1 reads
    a = c.set_recipe_steps("phono-solid", [0])
    assert a["off"] == [0, 1] and a["added"] == [1]
    assert a["dependsOn"] == [{"step": 1, "uses": 0, "words": "the gain that step 1 measures"}]
    names = [s["name"] for s in RC.check(next(r for r in canned.load() if r["id"] == "phono-solid"))["steps"]]
    assert c.session.data["recipeOff"]["phono-solid"] == [{"step": 0, "meas": "thd", "name": names[0]},
                                                          {"step": 1, "meas": "noise", "name": names[1]}]
    assert c.recipe_steps("phono-solid")["off"] == [0, 1]
    assert file.read_bytes() == before                  # the built-in file is never written
    assert c.set_recipe_steps("phono-solid", [])["off"] == []      # Undo: the list as it was
    assert "recipeOff" not in c.session.data
    # a dependent turned on again while its step is off goes off with it again
    assert c.set_recipe_steps("phono-solid", [0])["off"] == [0, 1]
    # a recipe changed since: an entry whose place holds another measurement is let go (its step ticked again)
    c.session.data["recipeOff"]["phono-solid"] = [{"step": 2, "meas": "thd", "name": names[0]}]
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
    assert {n for _, n in seen if n} == {9}             # "step k of 9": a step is named by its row, of the table's rows
    assert {k for k, _ in seen if k} <= {1, 2, 3, 5, 6, 7, 8}     # never the rows of the steps turned off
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
    assert clean["steps"][0] == {"name": RC.REST_NAME, "meas": "rest", "settings": {}, "load": None, "ask": "",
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
        if p.get("measurement") == "rest" and p.get("rest"):            # (none once it has ended)
            seen.append((p["rest"]["left"], c.qa.armed_channels if getattr(c.qa, "ceiling_dbv", None) is not None else None,
                         statuses(j)[1], p["recipe"]["step"]))
    j = through(c, jid := c.run_recipe(rid, show=False)["id"], watch)
    assert j["state"] == "done" and time.monotonic() - t0 >= 2.5
    assert statuses(j) == ["passed" if j["recipe"]["steps"][0]["status"] == "passed" else j["recipe"]["steps"][0]["status"], "rested",
                           j["recipe"]["steps"][2]["status"]]
    assert seen and all(s == "running" for _, _, s, _ in seen) and all(k == 2 for *_, k in seen)
    assert seen[0][0] <= 60.0 and seen[-1][0] < seen[0][0]                  # it counts down, in the rest's own seconds
    assert all(armed is None for _, armed, _, _ in seen)                    # nothing armed: the outputs silent
    # Skip: on with the next step at once; the rest reads skipped
    t0 = time.monotonic()

    def skip(j):
        p = j["progress"]
        if p.get("measurement") == "rest" and not skipped:
            skipped.append(c.skip_rest(jid2, p["index"]))
            with pytest.raises(ApiError) as e:             # a second Skip for the same rest does nothing
                c.skip_rest(jid2, p["index"])
            assert e.value.code == "step_changed"
    skipped = []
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
    assert j["recipe"]["steps"][4]["why"].startswith("You aborted this step.")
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
    assert j["recipe"]["steps"][1]["why"] == "It uses the gain that step 1 measures, which was aborted."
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
    assert j["recipe"]["endedWhy"] == "Stopped at step 3: you stopped the sequence."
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
    assert j["recipe"]["steps"][2]["why"] == "This step was not part of the run."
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
    # (Quick check at 1 V, as it played until 0.57.0: its card starts on 100 mV since)
    jid = c.run_recipe(rid, show=False, **({"levels": {"level": "1v"}, "every": False} if rid == "quick" else {}))["id"]

    def rest(j):
        if j["progress"].get("measurement") == "rest":
            c.skip_rest(jid, j["progress"]["index"])
    j = through(c, jid, rest, timeout=600)
    runs = []
    for r in j["results"]:
        if r.get("runId"):
            rec = c.run_record(r["runId"])
            # (0.52.0, how a reading is graded: a Level & distortion channel keeps `exact`, its figures as measured, beside
            # the stored ones, which stay 0.51.0's; left out here, every other key compared)
            res = dict(rec["results"], channels={c: {k: v for k, v in (x or {}).items() if k != "exact"} if isinstance(x, dict) else x
                                                for c, x in (rec["results"].get("channels") or {}).items()}) \
                if isinstance(rec["results"].get("channels"), dict) else rec["results"]
            # (the count of recordings that lost frames, which it did not keep: left out where there was none)
            res = {k: v for k, v in res.items() if (k, v) != ("acquisitions", {"repeated": 0, "withLosses": 0})}
            # (Player conversion, a setting that 0.51.0 did not have: left out at its default alone, every other key compared)
            own = dict(rec["settings"], dac={k: v for k, v in rec["settings"]["dac"].items() if (k, v) != ("conversion", "None")})
            # (and Impulse & step response's settings, a page that 0.51.0 did not have: left out at their defaults alone)
            if own.get("impulse") == ST.defaults()["impulse"]:
                own.pop("impulse")
            # (and Loop inversion, a Frequency response setting that 0.51.0 did not have: left out at its default alone)
            if isinstance(own.get("fr"), dict):
                own["fr"] = {k: v for k, v in own["fr"].items() if (k, v) != ("loopInversion", "auto")}
            runs.append({"meas": rec["meas"], "summary": r.get("summary"), "results": _digest(res),
                         "verdict": _clean(rec.get("verdict")), "settings": _digest(own)})
    kept = [[{"name": s["name"], "meas": s["meas"], "state": s["state"], "pass": s["pass"], "why": s.get("why"), "summary": s.get("summary")}
             for s in k["steps"] if s["meas"] != "rest"] for k in c.recipe_runs() if k.get("job") == jid]
    c.shutdown()
    return {"state": j["state"], "error": j.get("error"), "runs": runs, "kept": kept}


@pytest.mark.parametrize("rid", ["quick", "amp-solid", "dac-quick"])
def test_a_whole_sequence_saves_the_same_runs_and_figures_as_0_51_0(tmp_path, monkeypatch, rid):
    """Every measurement each step makes, with the settings it saves, its figures, its verdict and its summary, as 0.51.0
    saved them (tests/fixtures/sequence_runs_0.51.0.json, made by the same code on 0.51.0); a step's number in its
    sequence moves by one after the rest the amplifier sequences gain, and nothing else."""
    if rid.startswith("dac-"):
        pytest.importorskip("dac.native")
        # (what later versions changed on purpose has tests of its own, named there)
        import as_0_59
        as_0_59.put_back(monkeypatch)
        # (the fixture was made with an Acquisition length of 0.25 s set on the DAC page, for time; since 0.57.0 each
        # step puts that page's settings back to the defaults, so it is kept from this one here)
        real = RC.defaults_patch
        monkeypatch.setattr(RC, "defaults_patch", lambda m, digital=False: {g: {k: v for k, v in kv.items() if k != "acquisitionS"} for g, kv in real(m, digital).items()})
    want = json.loads(FIX.read_text(encoding="utf-8"))[rid]
    got = _run_whole(tmp_path, rid)
    norm = lambda t: re.sub(r"[Ss]tep \d+", "step N", t or "")      # noqa: E731
    assert (got["state"], got["error"]) == (want["state"], want["error"])
    assert [{k: v for k, v in x.items()} for x in got["runs"]] == want["runs"]
    assert [[dict(s, why=norm(s["why"])) for s in k] for k in got["kept"]] == [[dict(s, why=norm(s["why"])) for s in k] for k in want["kept"]]


# -- the fix round: the safety of a sequence run (S1 to S9) -------------------------------------------------------------------
def seq(c, name, steps, session=None):
    """A sequence of the user's own, saved, its id."""
    c.save_recipe(dict({"name": name, "steps": steps}, **({"session": session} if session else {})))
    return next(r["id"] for r in c.recipes() if r["name"] == name)


def bench_log(c):
    """Every arming of the analyzer's outputs, in order with the stops shown (drive adds those): [("arm", step)]."""
    ev = []
    real = c.qa.arm

    def arm(*a, **k):
        ev.append(("arm", c.job.step.get("index") if c.job is not None else None))
        return real(*a, **k)
    c.qa.arm = arm
    return ev


def drive(c, jid, ev, on_prompt=None, during=None, timeout=240.0):
    """As `through`, each new stop logged in ev as ("prompt", its step kind, its recipe step, its words); on_prompt(j, p)
    returning true has acted on it (Abort): it is not continued."""
    end = time.monotonic() + timeout
    seen = set()
    while True:
        j = c.job_info(jid)
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        if during is not None:
            during(j)
        if j["state"] == "waiting" and j["prompt"]:
            p = j["prompt"]
            if p["n"] not in seen:
                seen.add(p["n"])
                ev.append(("prompt", p.get("step"), p.get("recipeStep"), p.get("text") or ""))
                if on_prompt is not None and on_prompt(j, p):
                    time.sleep(0.02)
                    continue
            kw = {"choice": p["choices"][0]["id"]} if "choice" in (p.get("needs") or "") else {"answer": "x"} if "answer" in (p.get("needs") or "") else {}
            try:
                c.continue_job(jid, by=BY, prompt=p["n"], **kw)
            except ApiError:
                pass
        assert time.monotonic() < end, j
        time.sleep(0.02)


def first_after(ev, mark, step):
    """What came first for `step` after the event at index `mark`: ("prompt", kind, ...) or ("arm", step)."""
    return next((e for e in ev[mark + 1:] if (e[0] == "arm" and e[1] == step) or (e[0] == "prompt" and e[2] == step)), None)


def _trip(c, words="IN L read 52 V peak"):
    c.qa.input_over = {"read": words, "words": f"The input read {words}: the outputs were stopped.", "told": False}


@pytest.mark.parametrize("how", ["abort, NotArmed", "abort, MeasureError", "no abort, MeasureError", "no abort, the block ends"])
def test_s1_an_input_limit_trip_ends_the_whole_sequence_whatever_abort_does(tmp_path, monkeypatch, how):
    from qa403.errors import NotArmed
    c = device(tmp_path)
    rid = seq(c, "Trip", [{"meas": "thd", "name": "Tone"}, {"meas": "noise", "name": "Noise after"},
                          {"meas": "noise", "name": "Noise again"}])
    jid = None
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        raw = real(ctx)
        _trip(c)
        if how.startswith("abort"):
            c.abort_step(jid, 0)
        if how.endswith("NotArmed"):
            raise NotArmed(c.qa.input_over["words"])
        if how.endswith("MeasureError"):
            raise E.MeasureError(c.qa.input_over["words"])     # (a DAC run says its trip so)
        return raw
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "failed", j["state"]                  # never Done, never a step Abort ended
    assert c.hookup is None                                    # the hookup withdrawn
    assert not [r for r in j["results"] if r.get("step") in (1, 2)]      # no later step ran
    st = statuses(j)
    assert st[1] == st[2] == "skipped" and st[0] != "aborted"
    assert "52 V" in j["recipe"]["endedWhy"]
    c.shutdown()


def test_s1_a_transfer_error_with_abort_ends_as_it_would_without(tmp_path, monkeypatch):
    c = device(tmp_path)
    rid = seq(c, "Fault", [{"meas": "thd", "name": "Tone"}, {"meas": "noise", "name": "Noise after"}])
    jid = None

    def thd(ctx):
        c.abort_step(jid, 0)
        raise OSError("transfer error on the USB pipe")
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "failed" and "transfer error" in j["error"]
    assert statuses(j)[1] == "skipped"
    c.shutdown()


def _abort_at(kind, step):
    def act(j, p):
        if p.get("step") == kind and p.get("recipeStep") == step:
            act.mark = act.ev_len()
            c = act.c
            c.abort_step(j["id"], step)
            return True
        return False
    return act


def _run_aborting(c, rid, kind, step, ev):
    act = _abort_at(kind, step)
    act.c, act.ev_len, act.mark = c, (lambda: len(ev) - 1), None
    j = drive(c, c.run_recipe(rid, show=False)["id"], ev, act)
    assert act.mark is not None, ev
    return j, act.mark


def test_s2_abort_at_a_restore_prompt_leaves_the_restore_owed(tmp_path):
    c = device(tmp_path)
    rid = seq(c, "Restore", [{"meas": "zout", "name": "Impedance", "settings": {"zout": {"drive": "Output volts", "load2": {"timesLoad": 10.0},
                                                                                       "outV": 0.5, "pts": "1", "side": "Output", "start": 1000.0, "stop": 2000.0}}},
                             {"meas": "thd", "name": "Tone A"}, {"meas": "thd", "name": "Tone B"}])
    confirm(c)
    ev = bench_log(c)
    j, mark = _run_aborting(c, rid, "restore", 1, ev)
    first = first_after(ev, mark, 2)
    assert first is not None and first[:3] == ("prompt", "restore", 2), ev[mark:]
    assert statuses(j)[1] == "aborted"
    c.shutdown()


def test_s2_abort_at_a_carried_prompt_leaves_it_owed(tmp_path):
    c = device(tmp_path)
    rid = seq(c, "Carried", [{"meas": "noise", "name": "Shorted", "ask": "Put shorting plugs in the inputs."},
                             {"meas": "thd", "name": "Plugs out", "ask": "Take the shorting plugs out.", "askAfterPrevious": True},
                             {"meas": "thd", "name": "Tone A"}, {"meas": "thd", "name": "Tone B"}])
    c.set_recipe_steps(rid, [1])
    confirm(c)
    ev = bench_log(c)
    j, mark = _run_aborting(c, rid, "prompt", 2, ev)
    first = first_after(ev, mark, 3)
    assert first is not None and first[0] == "prompt" and "shorting plugs out" in first[3], ev[mark:]
    c.shutdown()


def test_s2_abort_at_a_step_s_own_instruction_leaves_its_undo_owed(tmp_path):
    """line-solid's shorting plugs: Abort at "Put shorting plugs in" (the plugs may be in): the next step still asks for
    them to be taken out before anything plays."""
    c = device(tmp_path)
    rid = seq(c, "Plugs", [{"meas": "noise", "name": "Shorted", "ask": "Put shorting plugs in the inputs."},
                           {"meas": "thd", "name": "Plugs out", "ask": "Take the shorting plugs out.", "askAfterPrevious": True}])
    confirm(c)
    ev = bench_log(c)
    j, mark = _run_aborting(c, rid, "prompt", 0, ev)
    first = first_after(ev, mark, 1)
    assert first is not None and first[0] == "prompt" and "shorting plugs out" in first[3], ev[mark:]
    c.shutdown()


@pytest.mark.parametrize("kind", ["load", "wiring"])
def test_s2_abort_at_a_load_or_wiring_prompt_has_the_next_step_ask_for_its_bench(tmp_path, kind):
    c = device(tmp_path)
    first_step = ({"meas": "thd", "name": "Into 4.7 k", "load": 4700.0} if kind == "load"
                  else {"meas": "thd", "name": "Left only", "settings": {"path": {"chan": "Left"}}})
    rid = seq(c, "Bench " + kind, [first_step, {"meas": "thd", "name": "Tone B"}])
    confirm(c)
    ev = bench_log(c)
    j, mark = _run_aborting(c, rid, kind, 0, ev)
    first = first_after(ev, mark, 1)
    assert first is not None and first[0] == "prompt", ev[mark:]
    # (N2) the load and the wiring each asked for by name before anything plays, each by a stop of its own or the bench's
    before = []
    for e in ev[mark + 1:]:
        if e[0] == "arm" and e[1] == 1:
            break
        if e[0] == "prompt" and e[2] == 1:
            before.append(e)
    if kind == "load":                                 # the load it was planned to run on, by name, before anything plays
        assert any(e[1] == "load" and "4.7 kΩ" in e[3] for e in before), before
    else:
        assert any("OUT R" in e[3] or "both" in e[3].lower() for e in before), before
    assert any(e[1] == "bench" for e in before), before   # (the other of the two, which its own stops don't name)
    c.shutdown()


def test_s3_abort_checks_the_outputs_silent_and_a_failed_disarm_ends_the_sequence(tmp_path, monkeypatch):
    c = device(tmp_path)
    rid = seq(c, "Silent", [{"meas": "thd", "name": "Tone"}, {"meas": "noise", "name": "Noise after"}])
    jid = None
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        c.abort_step(jid, 0)
        def stuck():                                   # the outputs won't go silent from here on
            raise OSError("the analyzer didn't take the disarm")
        c.qa.disarm = stuck
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "failed" and statuses(j)[1] == "skipped"
    assert "silent" in (j["error"] or "") or "disarm" in (j["error"] or "")
    c.shutdown()


def test_s3_keep_playing_never_follows_an_aborted_last_step(tmp_path, monkeypatch):
    c = device(tmp_path)
    c.patch_settings({"analyzer": {"idle": "Keep playing"}})
    rid = seq(c, "Two tones", [{"meas": "thd", "name": "Tone A"}, {"meas": "thd", "name": "Tone B"}])
    jid = None
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        if c.jobs[jid].step["index"] == 1:
            c.abort_step(jid, 1)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "done" and statuses(j) == ["passed" if statuses(j)[0] == "passed" else statuses(j)[0], "aborted"]
    assert c.idle is None                               # step 1's tone was never started again
    c.shutdown()


def test_s3_abort_with_i_play_them_asks_the_player_stopped_before_the_next_step(_native3, tmp_path, monkeypatch):
    from test_dac_three_tone import _controller as dac_controller
    ctl = dac_controller(tmp_path, source="Test files", player="I play them")
    ctl.dac_testfiles(str(tmp_path / "files"), ["thd"])
    ctl.patch_settings({"session": {"dut": "device"}})
    rid = seq(ctl, "Files", [{"meas": "thd", "name": "Files A"}, {"meas": "thd", "name": "Files B"}])
    info = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(info["checks"]), by=BY, key=info.get("key"))
    jid = None
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        if ctl.jobs[jid].step["index"] == 0:
            ctl.abort_step(jid, 0)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    ev = []
    jid = ctl.run_recipe(rid, show=False)["id"]
    j = drive(ctl, jid, ev)
    asked = [e for e in ev if e[0] == "prompt" and e[3] == "Stop your player. Then continue."]
    assert asked and asked[0][2] == 0, ev
    assert statuses(j)[0] == "aborted"
    ctl.shutdown()


@pytest.fixture(scope="module")
def _native3(tmp_path_factory):
    pytest.importorskip("dac.native")
    import dac.native as N
    from conftest import run_native_dir
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    mp.delenv(N.ENV_SWITCH, raising=False)
    N.reset()
    yield
    mp.undo()
    N.reset()


def _nested(c, limit):
    return seq(c, f"Nested {limit}", [
        {"meas": "tvf", "name": "Two levels", "limit": limit, "onFail": "stop",
         "settings": {"tvf": {"drive": "Generator", "level": -20.0, "nest": "-30", "pts": "1", "start": 1000.0, "stop": 2000.0}}},
        {"meas": "noise", "name": "Noise after"}])


@pytest.mark.parametrize("first", ["passes", "fails"])
def test_s4_a_step_of_two_levels_aborted_at_the_second(tmp_path, monkeypatch, first):
    c = device(tmp_path)
    rid = _nested(c, 0.0 if first == "passes" else -190.0)
    jid = None
    real = E.ACQUIRE["tvf"]
    calls = []

    def tvf(ctx):
        calls.append(1)
        if len(calls) == 2:
            c.abort_step(jid, 0)
            raise E.Cancelled("cancelled")             # before the second level saved anything
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "tvf", tvf)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    s0 = j["recipe"]["steps"][0]
    kept = c.recipe_runs()[-1]["steps"][0]
    if first == "passes":
        assert s0["status"] == "aborted" and s0.get("aborted") is True
        assert kept["status"] == "aborted" and kept["pass"] is None and kept.get("incomplete") is True
        assert statuses(j)[1] != "skipped"                # the sequence went on
    else:
        assert s0["status"] == "failed" and kept["pass"] is False      # the earlier part's fail stays a fail
        assert statuses(j)[1] == "skipped"                # and its onFail stop still stops the sequence
        assert not [r for r in j["results"] if r.get("step") == 1]
    c.shutdown()


def test_s5_a_saved_tick_names_its_step_and_one_for_an_edited_sequence_is_dropped(tmp_path):
    c = device(tmp_path)
    rid = seq(c, "Edited", [{"meas": "thd", "name": "Tone A"}, {"meas": "thd", "name": "Tone B"}, {"meas": "noise", "name": "Noise"}])
    c.set_recipe_steps(rid, [1])
    assert c.session.data["recipeOff"][rid] == [{"step": 1, "meas": "thd", "name": "Tone B"}]
    # the two steps of one measurement swapped: the tick follows no step by place alone
    c.save_recipe({"name": "Edited", "steps": [{"meas": "thd", "name": "Tone B"}, {"meas": "thd", "name": "Tone A"},
                                               {"meas": "noise", "name": "Noise"}]}, rid=rid)
    assert c.recipe_steps(rid)["off"] == []
    c.shutdown()


def test_s5_dependents_are_worked_out_at_every_start_whatever_the_project_file_says(tmp_path):
    c = device(tmp_path)
    c.patch_settings({"session": {"load": 47000.0}})
    steps = RC.check(next(r for r in canned.load() if r["id"] == "phono-solid"))["steps"]
    # a project file that turns off step 1 alone (the noise step that uses its gain left ticked)
    c.session.data["recipeOff"] = {"phono-solid": [{"step": 0, "meas": "thd", "name": steps[0]["name"]}]}
    with c.lock:
        assert c._kept_off("phono-solid", steps) == [0, 1]
    confirm(c)
    j = through(c, c.run_recipe("phono-solid", show=False)["id"])
    assert statuses(j)[:2] == ["turned off", "turned off"]
    assert not [r for r in j["results"] if r.get("step") in (0, 1)]
    c.shutdown()


def test_s5_a_dac_check_turned_off_turns_off_a_new_step_that_needs_it(tmp_path):
    c = device(tmp_path)
    rid = seq(c, "Checked", [{"meas": "dac", "name": "The check"}, {"meas": "noise", "name": "Noise"}])
    c.set_recipe_steps(rid, [0])
    c.save_recipe({"name": "Checked", "steps": [{"meas": "dac", "name": "The check"}, {"meas": "noise", "name": "Noise"},
                                                {"meas": "thd", "name": "Added"}]}, rid=rid)
    steps = RC.check(c._stored_recipe(rid))["steps"]
    with c.lock:
        assert c._kept_off(rid, steps) == [0, 1, 2]
    c.shutdown()


def test_s6_the_input_overload_step_declares_the_maximum_output_it_uses():
    for rid in ("line-solid", "line-valve", "headphone-solid", "headphone-valve"):
        steps = RC.check(next(r for r in canned.load() if r["id"] == rid))["steps"]
        k = next(i for i, s in enumerate(steps) if s["name"].startswith("Input overload"))
        deps = RC.depends_on(steps)
        assert {"step": k - 1, "uses": f"the maximum output that step {k} measures"} in deps[k], (rid, deps.get(k))
        assert k in RC.dependents(steps, [k - 1]) and k - 1 in RC.needed_by(steps, [k])
    # every other use of another step's result in the built-in sequences is declared: none is left in words alone
    for r in canned.load():
        steps = RC.check(r)["steps"]
        deps = RC.depends_on(steps)
        for i, s in enumerate(steps):
            if re.search(r"step before|what it reached|the previous step", s.get("ask") or "") and not s.get("askAfterPrevious"):
                assert i in deps, (r["id"], i, s["ask"])


def _rest_seq(c, seconds=60):
    return seq(c, "Rest " + str(seconds), [{"meas": "noise", "name": "Noise first"}, {"meas": "rest", "name": "A rest", "seconds": seconds},
                                          {"meas": "noise", "name": "Noise again"}])


@pytest.mark.parametrize("how", ["stop", "lost", "withdrawn", "abort", "skip"])
def test_s7_a_rest_ends_at_once_however_the_run_ends(tmp_path, how):
    c = device(tmp_path, realtime=1)                    # a minute of rest is a minute of wall time
    rid = _rest_seq(c)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    acted = []

    def act(j):
        if j["progress"].get("measurement") == "rest" and not acted:
            acted.append(time.monotonic())
            if how == "stop":
                c.cancel_job(jid)
            elif how == "lost":
                with c.lock:
                    c._lost(c.qa)
            elif how == "withdrawn":
                c.revoke_hookup()
            elif how == "abort":
                c.abort_step(jid, j["progress"]["index"])
            else:
                c.skip_rest(jid, j["progress"]["index"])
    j = through(c, jid, act, timeout=50)
    assert acted and time.monotonic() - acted[0] < 10
    assert c.jobs[jid].resting is None
    if how in ("abort", "skip"):
        assert statuses(j)[1] == "skipped"
    else:
        assert j["state"] == "cancelled" and statuses(j)[2] == "skipped"
    c.shutdown()


def test_s8_a_cut_short_sweep_is_saved_incomplete_and_gives_no_gain(tmp_path, monkeypatch):
    from app.controller import Controller as C
    c = device(tmp_path)
    jid = None
    real = E.ACQUIRE["tvl"]

    def tvl(ctx):                                      # aborted once two levels are measured: a sweep cut short
        seen = []
        own = ctx.point

        def point(p):
            seen.append(p)
            if len(seen) == 2:
                c.abort_step(jid, c.jobs[jid].step["index"])
            return own(p)
        ctx.point = point
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "tvl", tvl)
    real_gain = C._gain_read
    monkeypatch.setattr(C, "_gain_read", staticmethod(lambda m, raw, res: {"hz": 1000.0, "gain": 99.0} if raw.meta.get("cancelled")
                                                       else real_gain(m, raw, res)))
    confirm(c)
    jid = c.run_recipe("line-solid", show=False)["id"]
    j = through(c, jid)
    rows = [r for r in j["results"] if r.get("step") == 4]
    assert rows and all(r.get("cancelled") for r in rows)
    assert all(c.run_record(r["runId"]).get("incomplete") is True for r in rows)
    assert all(g["gain"] != 99.0 for g in c.jobs[jid].gains)       # nothing later takes a gain from it
    # graded again (a report, a regrade): incomplete by its own field, whatever its results' words say
    from app.controller import _graded
    rec = c.run_record(rows[0]["runId"])
    res = dict(rec["results"], stopped=None)
    assert _graded("tvl", res, {"on": True, "tvl": -40.0}, None, incomplete=True) is None
    c.shutdown()


def test_s8_a_later_round_s_good_result_is_used(tmp_path):
    from app.controller import Job
    c = device(tmp_path)
    job = Job("jx", "recipe", [])
    job.recipe = {"steps": [{"name": "Gain", "meas": "thd"}, {"name": "Noise", "meas": "noise"}]}
    job.deps = {1: [{"step": 0, "uses": "the gain that step 1 measures"}]}
    job.aborted[(0, 0)] = "You aborted this step. Nothing was saved."
    with c.lock:
        assert c._after_aborted(job, 1, 1) is None       # round 2 measured its own gain
        assert c._after_aborted(job, 0, 1) is not None
    job.once_in = {0: 0}                                 # a gain measured once, in round 1, for every round
    with c.lock:
        assert c._after_aborted(job, 1, 1) is not None
    c.shutdown()


def test_s9_abort_once_the_acquisition_has_ended_is_refused_and_the_step_saved_as_it_is(tmp_path, monkeypatch):
    c = device(tmp_path)
    rid = seq(c, "Late", [{"meas": "thd", "name": "Tone"}, {"meas": "noise", "name": "Noise after"}])
    jid = None
    real = E.ANALYSE["thd"]
    said = []

    def analyse(raw, s):
        if c.jobs.get(jid) is not None and c.jobs[jid].step.get("index") == 0 and not said:
            with pytest.raises(ApiError) as e:
                c.abort_step(jid, 0)
            said.append(e.value.code)
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "thd", analyse)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    assert said == ["step_changed"]
    assert statuses(j)[0] in ("passed", "failed", "measured", "not judged") and not j["recipe"]["steps"][0].get("aborted")
    assert not any("aborted" in str(x.get("text") or "") for x in c.log(everything=True) if x.get("job") == jid)
    c.shutdown()


def test_s9_a_second_abort_continue_after_abort_and_skip_twice_are_refused(tmp_path, monkeypatch):
    c = device(tmp_path)
    rid = seq(c, "Twice", [{"meas": "thd", "name": "Asks", "ask": "Check the stage is warm."}, {"meas": "noise", "name": "Noise after"}])
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    codes = []

    def act(j, p):
        if p.get("recipeStep") == 0 and p.get("step") == "prompt":
            c.abort_step(jid, 0)                       # wakes the prompt: Continue is refused from now on
            for f in (lambda: c.abort_step(jid, 0), lambda: c.continue_job(jid, by=BY, prompt=p["n"])):
                try:
                    f()
                    codes.append("taken")
                except ApiError as e:
                    codes.append(e.code)
            return True
        return False
    j = drive(c, jid, [], act)
    assert codes[0] == "step_changed" and codes[1] in ("not_waiting", "step_changed"), codes
    assert statuses(j)[0] == "aborted"
    with pytest.raises(ApiError) as e:                  # a round that isn't the one running
        c.abort_step(jid, 0, round=3)
    assert e.value.status in (409, 400)
    c.shutdown()


def test_s9_ticks_are_not_changed_while_a_sequence_runs(tmp_path, monkeypatch):
    c = device(tmp_path)
    rid = seq(c, "Busy", [{"meas": "thd", "name": "Asks", "ask": "Wait here."}, {"meas": "noise", "name": "Noise"}])
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    codes = []

    def act(j, p):
        try:
            c.set_recipe_steps(rid, [1])
        except ApiError as e:
            codes.append((e.status, e.code))
        return False
    drive(c, jid, [], act)
    assert codes == [(409, "busy")]
    assert c.recipe_steps(rid)["off"] == []
    c.shutdown()


# -- the fix round: the page (P1 to P8) ----------------------------------------------------------------------------------------
def _schema(c, tmp_path):
    """The settings' schema as the window gets it (GET /schema)."""
    srv = AppServer(c, port=0, api_file=tmp_path / "schema_api.json").start()
    try:
        return Client(api_file=tmp_path / "schema_api.json").schema()
    finally:
        srv.stop()


def _page_run(tmp_path):
    """A sequence of five rows, a rest and a step turned off among them, run through on the simulation at 24 times the
    wall clock's pace; the state as the window has it during the rest, during the step after it, and at the end."""
    c = device(tmp_path, realtime=24)
    rid = seq(c, "Five rows", [{"meas": "noise", "name": "Noise A"}, {"meas": "rest", "name": "Cool down", "seconds": 30},
                               {"meas": "noise", "name": "Noise B"}, {"meas": "thd", "name": "Tone off"}, {"meas": "noise", "name": "Noise D"}])
    c.set_recipe_steps(rid, [3])
    confirm(c)
    seen = {}

    def watch(j):
        p = j["progress"]
        if p.get("measurement") == "rest" and "rest" not in seen and p.get("rest"):
            seen["rest"] = c.state()
        if p.get("index") == 2 and p.get("measurement") == "noise" and "step" not in seen:
            seen["step"] = c.state()
    j = through(c, c.run_recipe(rid, show=False)["id"], watch)
    assert j["state"] == "done", j["state"]
    seen["end"] = c.state()
    return c, rid, seen


def test_p1_to_p8_the_page_numbers_rows_counts_them_once_and_says_what_it_shows(tmp_path):
    from test_window_js import recipe_plays, window_js
    c, rid, seen = _page_run(tmp_path)
    schema = _schema(c, tmp_path)
    # P1: a step is named by its row, of the table's rows, in the API as in the window; a rest is a row like any other
    pr = seen["step"]["job"]["progress"]["recipe"]
    assert (pr["step"], pr["steps"]) == (3, 5)
    rest = window_js(tmp_path, "var j = QA.S.server.job; return { live: QA.liveStep(j, true), head: QA.progressHead(j) };", seen["rest"], schema)
    assert rest["live"] == "step 2 of 5, Cool down: resting", rest
    live = window_js(tmp_path, """var st = QA.S.server, j = st.job; st.view = Object.assign({}, st.view, { page: 'recipes' });
      return { head: QA.progressHead(j), live: QA.liveStep(j), buttons: QA.seqButtons(j, false), card: QA.recipeRunCard(st), mine: QA.stepButtons(j) };""",
                     seen["step"], schema)
    assert live["live"] == "step 3 of 5, Noise B: Running"
    # P3: the progress strip names the step, as the left list does, never its measurement's title in its place
    assert live["head"].endswith("step 3 of 5 · Noise B"), live["head"]
    # P5: each control once on the page: on the Test sequences page, in the head of the table alone
    assert live["buttons"] == "" and live["card"].count(">Abort this step<") == 1 and live["card"].count(">Stop the sequence<") == 1
    # P4: Skip this rest, never "Skip the rest"
    rest_btn = window_js(tmp_path, "return QA.stepButtons(QA.S.server.job);", seen["rest"], schema)
    assert ">Skip this rest<" in rest_btn and "Skip the rest" not in rest_btn
    # P2: the end line counts every row once, the counts adding up to the number it names; the mark carries no count
    end = window_js(tmp_path, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st), mark: QA.recipeMark(st) };",
                    seen["end"], schema)
    total = re.search(r'<b class="rr-total">(\d+) steps: ([^<]+)</b>', end["card"])
    assert total and int(total.group(1)) == 5 == end["card"].count('<div class="table-row rr')
    assert sum(int(n) for n in re.findall(r"(\d+) [a-z’ ]+", total.group(2))) == 5, total.group(2)
    assert "1 rested" in total.group(2) and "1 turned off" in total.group(2)
    assert end["mark"] == {"words": "done", "tone": "ok"} and 'var(--ok)">Done</span>' in end["card"]
    assert not re.search(r"\d", end["line"].split(" · ", 1)[1].replace("5 steps", "")) or "5 steps" in end["line"]
    # P7: the words: a finished rest Rested, a step with no limit in force Measured with its cause
    assert ">Rested</span>" in end["card"] and "No verdict: limits were off." in end["card"]      # (the project's limits not shown)
    # P6: the Run sheet's count: the rows that will run, the rest among them (the step turned off, not)
    plays = recipe_plays(tmp_path, c, schema, rid, seen["end"])
    assert "runs 4 steps" in plays, plays
    c.shutdown()


def test_p7_p8_the_status_words_and_the_sentences(tmp_path):
    from test_window_js import window_js
    c = device(tmp_path)
    st, schema = c.state(), _schema(c, tmp_path)
    words = window_js(tmp_path, """return { words: Object.keys(QA.STEP_STATUS).map(function (k) { return QA.STEP_STATUS[k].word; }),
      why: QA.tickWhy({ off: [0, 1, 2], added: [1, 2], dependsOn: [{ step: 1, uses: 0, words: 'the gain that step 1 measures' },
                                                                  { step: 2, uses: 1, words: 'the maximum output that step 2 measures' }] }) };""", st, schema)
    assert "Rested" in words["words"] and "Not judged" in words["words"] and "Done" not in words["words"]
    assert words["why"] == ("Step 2 uses the gain that step 1 measures, so it is turned off too. "
                            "Step 3 uses the maximum output that step 2 measures, so it is turned off too.")
    # Run … again: its tooltip; not offered for a run whose sequence was edited since, the cause beside it
    rid = seq(c, "Again", [{"meas": "noise", "name": "One"}, {"meas": "noise", "name": "Two"}])
    c.patch_settings({"session": {"dut": "device"}})
    j = through(c, c.run_recipe(rid, show=False)["id"])
    assert j["state"] == "done"
    st = c.state()
    body = """var st = QA.S.server, k = st.recipeRuns[st.recipeRuns.length - 1]; st.job = null; k.steps[1].status = 'aborted'; k.steps[1].why = 'You aborted this step. Nothing was saved.';
      var a = QA.recipeRunCard(st); QA.recipeOf(k.recipe).steps[1].name = 'Two, edited'; return { a: a, b: QA.recipeRunCard(st) };"""
    ans = window_js(tmp_path, body, st, schema)
    assert 'title="Runs again the steps that failed, could not run or were aborted, with the steps they depend on. The Run sheet opens as for a first run."' in ans["a"]
    assert "You aborted this step. Nothing was saved." in ans["a"]
    assert 'data-act="recipe-rerun"' not in ans["b"] and "edited since this run" in ans["b"]
    # a step left out of a run of some steps again, and a run ended early: their own sentences
    j = through(c, c.run_recipe(rid, show=False, only=[1])["id"])
    assert j["recipe"]["steps"][0]["why"] == "This step was not part of the run."
    c.shutdown()


# -- the closing read's cures (N1 to N4, N8 to N11) ----------------------------------------------------------------------
def test_n5_no_signal_found_stops_the_sequence_whatever_the_limits_on_its_readings_say(tmp_path, monkeypatch):
    """As on 0.51.0: a step that stops on a fail and finds no signal stops the sequence, though a limit on a reading
    that stands (its RMS level) passes."""
    c = device(tmp_path, gain=0.0)
    c.patch_settings({"limits": {"on": True}})
    c.set_limit_rules([{"meas": "thd", "reading": "RMS level", "channel": "LR", "max": 50.0}])
    rid = seq(c, "Nothing found", [{"meas": "thd", "name": "Tone", "onFail": "stop"}, {"meas": "noise", "name": "Noise after"}])
    real = E.ANALYSE["thd"]

    def none_found(raw, s, _real=real):
        out = _real(raw, s)
        out["noSignal"] = True
        for ch in out["channels"].values():
            ch.update(noSignal=True, thd=None, thdn=None, snr=None, sinad=None, enob=None, gain=None, fundamental=None)
        return out
    monkeypatch.setitem(E.ANALYSE, "thd", none_found)
    confirm(c)
    j = through(c, c.run_recipe(rid, show=False)["id"])
    assert statuses(j)[1] == "skipped" and not [r for r in j["results"] if r.get("step") == 1], statuses(j)
    assert "no signal was found" in (j["recipe"].get("note") or ""), j["recipe"]
    c.shutdown()


def test_n3_abort_at_the_splitter_s_stop_leaves_its_removal_owed(tmp_path):
    """The stop asks for both inputs on one output (a splitter); Abort at that stop: the next stereo step read L twice.
    The splitter's removal is owed from before the stop is shown, so the next step that is not cross-correlated asks for
    it before anything plays."""
    from app import xcorr as X
    c = device(tmp_path)
    rid = seq(c, "Split", [{"meas": "noise", "name": "Cross", "settings": {"noise": {"avg": 4, "avgType": X.NAME}}},
                           {"meas": "thd", "name": "Stereo tone"}])
    confirm(c)
    ev = bench_log(c)
    at = []

    def act(j, p):                                     # (the splitter's stop names no recipe step: its step is running)
        if p.get("step") == "splitter" and not at:
            at.append(len(ev) - 1)
            c.abort_step(j["id"], 0)
            return True
        return False
    j = drive(c, c.run_recipe(rid, show=False)["id"], ev, act)
    assert at, ev
    mark = at[0]
    first = first_after(ev, mark, 1)
    assert first is not None and first[:2] == ("prompt", "restore") and "splitter" in first[3].lower(), ev[mark:]
    assert statuses(j)[0] == "aborted"
    c.shutdown()


def test_n2_after_an_abort_the_load_and_the_wiring_are_each_asked_for(tmp_path):
    """8 Ω is the project's load; a step asks for 4 Ω, you fit it, Abort. The next step asks for 8 Ω and other wiring:
    its wiring stop cleared what the abort left unknown, the load was never asked for, and it played into 4 Ω. Each is
    asked for on its own: the 8 Ω load by name before anything plays, and the wiring by its own stop."""
    c = device(tmp_path, gain=0.0)
    c.patch_settings({"session": {"load": 8.0}})
    rid = seq(c, "Four then eight", [{"meas": "thd", "name": "Into 4", "load": 4.0},
                                     {"meas": "thd", "name": "Into 8, left only", "load": 8.0,
                                      "settings": {"path": {"chan": "Left"}}}])
    confirm(c)
    ev = bench_log(c)
    j, mark = _run_aborting(c, rid, "load", 0, ev)
    before = []
    for e in ev[mark + 1:]:
        if e[0] == "arm" and e[1] == 1:
            break
        if e[0] == "prompt" and e[2] == 1:
            before.append(e)
    kinds = [e[1] for e in before]
    assert "wiring" in kinds, before
    assert any(e[1] in ("bench", "load") and "8 Ω load" in e[3] for e in before), before
    assert ("arm", 1) in ev[mark + 1:], ev[mark:]
    c.shutdown()


@pytest.mark.parametrize("how", ["other cause, abort before", "disarm words, abort after", "abort's own"])
def test_n10_only_abort_s_own_disarming_counts_as_aborted(tmp_path, monkeypatch, how):
    """NotArmed is raised for an output the hookup doesn't name and for changed wiring as well as for Abort's disarm. A
    step counts as aborted only where the abort, marked for its step and round, came before the refusal was seen and
    the refusal is one a disarm causes; any other ends the sequence as it would without Abort."""
    from qa403.errors import NotArmed
    c = device(tmp_path)
    rid = seq(c, "Refused", [{"meas": "thd", "name": "Tone"}, {"meas": "noise", "name": "Noise after"}])
    jid = None
    late = []

    def thd(ctx):
        if how == "other cause, abort before":
            c.abort_step(jid, 0)
            raise NotArmed("OUT R is not among the outputs the confirmed hookup names: nothing played.")
        if how == "abort's own":
            c.abort_step(jid, 0)
            raise NotArmed("The output was disarmed while the analyzer waited to play: nothing played.")
        late.append(1)                                 # Abort asked once the refusal is on its way (below)
        raise NotArmed("The output was disarmed while the analyzer waited to play: nothing played.")
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    real_hit = c._input_limit_hit

    def hit(qa, what, job=None, _real=real_hit):       # (after the step caught the refusal, before the step ends)
        if late and job is not None and not job.abort.is_set() and job.step_open:
            c.abort_step(jid, 0)
        return _real(qa, what, job)
    monkeypatch.setattr(c, "_input_limit_hit", hit)
    confirm(c)
    jid = c.run_recipe(rid, show=False)["id"]
    j = through(c, jid)
    if how == "abort's own":
        assert j["state"] == "done" and statuses(j)[0] == "aborted" and statuses(j)[1] != "skipped", (j["state"], statuses(j))
    else:
        assert j["state"] == "failed" and statuses(j)[0] != "aborted" and statuses(j)[1] == "skipped", (j["state"], statuses(j))
        assert not [r for r in j["results"] if r.get("step") == 1]
    c.shutdown()


def test_n11_a_switch_that_turns_a_step_off_turns_off_the_steps_that_use_it_at_every_start(tmp_path):
    """A sequence's switch turns step 1 off after a choice of steps (`only`) was widened to step 1, which step 2 uses:
    step 2 ran without it. The steps turned off are closed over what uses them once the switches are bound, at every
    start: with `only` and without."""
    c = device(tmp_path)
    c.save_recipe({"name": "Switched", "levels": {"first": {"label": "First step", "switch": True, "default": "run", "choices": [
        {"id": "skip", "label": "Skip", "on": False}, {"id": "run", "label": "Run", "on": True}]}},
        "steps": [{"meas": "thd", "name": "Gain", "switch": "first"},
                  {"meas": "thd", "name": "Uses it", "usesPrevious": True},
                  {"meas": "noise", "name": "Noise"}]})
    rid = next(r["id"] for r in c.recipes() if r["name"] == "Switched")
    from app import recipes as RC
    steps = RC.check(c._stored_recipe(rid))["steps"]
    assert RC.depends_on(steps).get(1) and RC.depends_on(steps)[1][0]["step"] == 0
    confirm(c)
    for only in ([1, 2], None):
        j = through(c, c.run_recipe(rid, show=False, levels={"first": "skip"}, **({"only": only} if only else {}))["id"])
        st = j["recipe"]["steps"]
        assert st[0]["status"] == "turned off" and st[1]["status"] == "turned off", (only, statuses(j))
        assert st[1]["why"].startswith("It uses ") and st[1]["why"].endswith("which is turned off."), st[1]
        assert not [r for r in j["results"] if r.get("step") in (0, 1)], only
        assert [r for r in j["results"] if r.get("step") == 2], only
    with pytest.raises(ApiError) as e:                 # nothing left to run: refused, not an empty run
        c.run_recipe(rid, show=False, levels={"first": "skip"}, only=[1])
    assert e.value.code == "all_steps_off"
    c.shutdown()


@pytest.mark.parametrize("how", ["abort", "stop"])
def test_n1_abort_with_a_dac_stream_that_will_not_stop_ends_the_sequence_and_no_rest_begins(_native3, tmp_path, monkeypatch, how):
    """A stream to the DAC whose stop fails: the failure became a note, the step's clean-up let the job's stream go, and
    Abort went on into a rest and the next step with the output still playing. Now the held stream is read back after
    its stop: the sequence ends there, saying which output, no rest is entered and no later step runs."""
    from test_dac_three_tone import _controller as dac_controller
    ctl = dac_controller(tmp_path)
    ctl.patch_settings({"session": {"dut": "device"}})
    rid = seq(ctl, "Stuck stream", [{"meas": "thd", "name": "To the DAC"}, {"meas": "rest", "name": "A rest", "seconds": 30},
                                    {"meas": "thd", "name": "Again"}])
    info = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(info["checks"]), by=BY, key=info.get("key"))
    jid = None
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        if ctl.jobs[jid].step["index"] == 0:
            st = ctl._dac_held["stream"]

            def stuck():                               # the device's callback won't stop from here on
                raise RuntimeError("the device's callback did not stop")
            st.stop = stuck
            if how == "abort":
                ctl.abort_step(jid, 0)
            else:                                      # a Stop: it ends the sequence, and says the stream would not stop
                ctl.cancel_job(jid)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    jid = ctl.run_recipe(rid, show=False)["id"]
    j = through(ctl, jid)
    assert j["state"] == "failed" and "stream to the DAC" in (j["error"] or ""), (j["state"], j.get("error"))
    assert statuses(j)[1] != "rested" and statuses(j)[2] == "skipped", statuses(j)
    assert not [r for r in j["results"] if r.get("step") == 2]
    ctl._dac_held["stream"].stop = lambda: None       # (let go of as the test ends)
    ctl.shutdown()


def test_n1_an_output_that_reads_armed_after_a_step_ends_the_sequence_before_its_rest(tmp_path, monkeypatch):
    """The generator's disarm before a rest was not checked: a rest began with the outputs still armed. Every output is
    confirmed stopped by its state read back before a rest or a later step."""
    c = device(tmp_path)
    rid = _rest_seq(c, 30)
    real = E.ACQUIRE["noise"]
    once = []

    def noise(ctx):
        raw = real(ctx)
        if not once:                                   # from here the analyzer takes no disarm, and reads armed
            once.append(1)
            c.qa.disarm = lambda: None
            c.qa.ceiling_dbv = 0.0
        return raw
    monkeypatch.setitem(E.ACQUIRE, "noise", noise)
    confirm(c)
    j = through(c, c.run_recipe(rid, show=False)["id"])
    assert j["state"] == "failed" and "still read as armed" in (j["error"] or ""), (j["state"], j.get("error"))
    assert statuses(j)[1] != "rested" and statuses(j)[2] == "skipped", statuses(j)
    c.shutdown()


def test_n1_the_program_s_player_is_stuck_until_its_stream_reads_stopped():
    """The device player swallowed its stream's stop errors: a stop that fails, or one after which the stream reads as
    playing, leaves it stuck (nothing else plays beside it, and the sequence's check says so) until a stop is confirmed."""
    from types import SimpleNamespace
    from app.dacplayer import DevicePlayer

    class Stream:
        fail, playing, stop_failed = True, False, None

        def stop(self):
            if self.fail:
                raise RuntimeError("the device's callback did not stop")

        def status(self):
            return SimpleNamespace(playing=self.playing, stop_failed=self.stop_failed, underruns=0, overloads=0, changes=[])
    p = DevicePlayer(None, "dac-1")
    p.stream, p._started = Stream(), True
    p.stop()
    assert p.stuck() and not p._settled()
    p.stream.fail, p.stream.playing = False, True      # stopped without an error, but it reads as playing
    p.stop()
    assert p.stuck()
    p.stream.playing = False
    p.stop()
    assert not p.stuck()
