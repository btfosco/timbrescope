"""What the hookup sheet of a sequence says will play is made from the steps that will run (the owner, 23 December 2026:
"5 B"). A step that is turned off sets nothing: where step 1 sets Signal source to a DAC and is off, step 2 plays from the
analyzer's outputs, and the sheet says so. The run and the sheet work it out by the same walk over the same steps, and the
rule that a Signal source holds for the steps after it is one function (recipes.run_sources). The ticks are word for word what
they were (tests/fixtures/hookup_ticks.json, made with 902c9a0a's code). Simulated analyzer and simulated DAC only."""
import html
import itertools
import json
import os
import re
from pathlib import Path

import pytest

from app import canned
from app import engine as E
from app import levels as LV
from app import recipes as RC
from app import settings as ST
from app.client import ClientError
from test_window_js import app, window_js, window_js_async  # noqa: F401

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hookup_ticks.json"
DAC, FILES, AO = "Audio device", "Test files", "Analyzer outputs"
SILENT = ("play nothing for", "outputs stay silent")
QUICK = {"thd": {"fft": 8192, "avg": 1}, "noise": {"fft": 8192, "avg": 1}, "imd": {}, "tvl": {}}


def step(meas, name, source=None, **own):
    st = {"meas": meas, "name": name, "settings": {meas: dict(QUICK.get(meas, {}), **own)}}
    if source is not None:
        st["settings"]["dac"] = {"source": source}
    return st


def read(c, rid, **query):
    """GET /hookup as the window asks for it: with the sequence about to run, and how."""
    return c.get("/api/v1/hookup", recipe=rid, **query)


def sheet(a, rid, off=None, ui=None, **query):
    """The sheet's own words above the ticks, as the window draws them from the answer."""
    c, ctl, tmp = a
    if off is not None:
        c.set_recipe_steps(rid, off)
    try:
        hk = read(c, rid, **query)
    except ClientError as e:
        hk = dict(c.hookup(), recipe=None, refused=e.message)
    st = ctl.state()
    st["hookup"] = {k: v for k, v in hk.items() if k != "recipe"}
    body = ("var r = QA.recipeOf(" + json.dumps(rid) + "), hk = QA.S.server.hookup; QA.S.ui.pendingRecipe = r.id;"
            " if (QA.sequenceMark) QA.S.ui.seqPlan = { mark: QA.sequenceMark(r), data: " + json.dumps(hk.get("recipe")) + " };"
            " QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: hk.checks.map(function () { return false; }), why: false, key: hk.key };"
            " return QA.pages.sheet();")
    page = window_js(tmp, body, st, c.schema(), ui or {})
    said = html.unescape(re.sub(r"<[^>]+>", "", re.search(r"</h2><p>(.*?)</p>", page, re.S)[1]))
    ticks = [html.unescape(x) for x in re.findall(r'data-act="hookup-check"[^>]*><span>(.*?)</span>', page)]
    assert ticks == hk["checks"]                                    # the ticks shown are the gate's, all of them, in order
    assert "…" not in said and "undefined" not in said and "NaN" not in said, said
    return said


def seq(c, name, steps, **more):
    return c.save_recipe({"name": name, "session": {"dut": "device"}, "steps": steps, **more})["id"]


@pytest.fixture
def two(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Bench", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Two steps", [step("thd", "Through the DAC", DAC), step("thd", "Again", level=-13.0)])
    return app, rid


# -- the fault, and the steps that run ---------------------------------------------------------------------------------------
def test_step_1_off_sets_nothing_and_step_2_plays_from_the_analyzer(two):
    """The fault: with step 1 off the sheet still said "Steps 1 and 2 are played by the DAC … the analyzer's outputs play
    nothing for them", while step 2 plays from those outputs. No step that is on uses a DAC: the sheet is the ordinary one."""
    a, rid = two
    c, ctl, _ = a
    said = sheet(a, rid, off=[0])
    assert "“Two steps” runs 1 step, " in said
    assert "DAC" not in said and not any(x in said for x in SILENT), said
    assert "never above +0.0 dBV at the device" in said              # the analyzer's own lead, as for any analyzer run
    # and the run does what the sheet says
    c.confirm_hookup(by="Sam, at the bench", key=c.hookup()["key"])
    done = c.run_recipe(rid, wait=True)
    assert done["state"] == "done", done
    run = c.run_record(c.runs()[-1]["id"])
    assert run["settings"]["dac"]["source"] == AO and run["settings"]["thd"]["level"] == -13.0 and len(c.runs()) == 1


def test_step_1_on_has_both_played_by_the_dac(two):
    a, rid = two
    said = sheet(a, rid, off=[])
    assert "“Two steps” runs 2 steps, " in said
    assert "Every step is played by the DAC, fed codes, at levels up to its full scale; the analyzer’s outputs play nothing for any of them." in said, said


def test_step_2_alone_run_again_is_played_by_the_analyzer(two):
    """Run again, one step: the step that sets the source is left out of it, as the run leaves it out."""
    a, rid = two
    said = sheet(a, rid, off=[], ui={"pendingOnly": [1]}, only="1")
    assert "runs 1 step, " in said and "DAC" not in said, said
    said = sheet(a, rid, off=[], ui={"pendingOnly": [0]}, only="0")
    assert "runs 1 step, at its own level." in said, said
    assert "Step 1 is played by the DAC, fed codes, at levels up to its full scale; the analyzer’s outputs play nothing for it." in said, said
    # the ticks don't count in a run of some steps again
    said = sheet(a, rid, off=[1], ui={"pendingOnly": [1]}, only="1")
    assert "runs 1 step, " in said and "DAC" not in said, said


def test_a_step_brought_in_by_the_one_that_uses_it_is_named(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Bench", dut="device", device="Amp", load=8)
    rid = seq(c, "Uses", [step("noise", "Listens"), step("thd", "Sets it", DAC), dict(step("imd", "Uses it"), usesPrevious=True)])
    said = sheet(app, rid, ui={"pendingOnly": [2]}, only="2")
    assert "runs 2 steps" in said and "Every step is played by the DAC" in said, said
    # and turned off with it: the step left listens
    said = sheet(app, rid, off=[1])
    assert "runs 1 step, " in said and "DAC" not in said and "No step plays a tone: every one listens." in said, said


def test_both_groups_are_named_each_with_what_plays_it(app):  # noqa: F811
    """A DAC project with a step that sets the analyzer's outputs: the DAC's steps, the analyzer's with the most they reach,
    and nothing that says those outputs are silent; with that step off, the DAC's alone."""
    c, ctl, _ = app
    c.new_project("Converter", dut="device", device="Amp", load=8)
    c.set(dac={"source": DAC, "device": "sim-sharp-filter"})
    rid = seq(c, "Both", [step("thd", "One"), step("thd", "Two", AO, level=-20.0), step("noise", "Three"), step("thd", "Four", level=-12.34),
                          step("thd", "Five", DAC)])
    said = sheet(app, rid)
    assert "Steps 1 and 5 are played by the DAC, fed codes, at levels up to its full scale; the analyzer’s outputs play nothing for them." in said, said
    assert "Steps 2 and 4 play from the analyzer’s outputs, never above −12.3 dBV at the device." in said, said
    assert "Step 3 plays nothing: it listens." in said
    assert "outputs stay silent" not in said, said
    said = sheet(app, rid, off=[1])
    assert "Every step is played by the DAC" in said and "from the analyzer’s outputs" not in said, said
    assert "The analyzer's outputs stay silent" in said               # the DAC hookup's own lead, true here
    # step 2's own level is no part of what plays once it is off, nor step 4 of the analyzer's
    said = sheet(app, rid, off=[0, 2, 3, 4])
    assert "played by the DAC" not in said and "outputs stay silent" not in said, said
    assert "Step 2 plays from the analyzer’s outputs, never above −20.0 dBV at the device." in said, said


def test_an_analyzer_only_sequence_has_the_ordinary_sheet(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Line", dut="device", device="Line stage", load=10000)
    said = sheet(app, "line-solid")
    assert "“Line stage, solid-state” runs 9 steps" in said and "DAC" not in said, said
    assert "Step 1 plays nothing (it listens): the first tone is step 2’s." in said
    assert "never above +0.0 dBV at the device" in said and said.count("never above") == 1


def test_a_dac_only_sequence_says_every_step_and_its_lead(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Converter", dut="none")
    c.set(dac={"source": FILES, "player": "This computer"})
    rid = seq(c, "Codes", [step("thd", "One"), step("noise", "Two"), step("imd", "Three")], session={"dut": "none"})
    said = sheet(app, rid)
    assert "Every step is played by the DAC" in said and "The analyzer's outputs stay silent" in said, said
    said = sheet(app, rid, off=[0])
    assert "runs 2 steps" in said and "Every step is played by the DAC" in said, said


def test_every_step_off_says_that_nothing_runs(two):
    a, rid = two
    c, _, _ = a
    said = sheet(a, rid, off=[0, 1])
    assert "Every step of “Two steps” is turned off: nothing runs." in said and "played by" not in said, said
    with pytest.raises(ClientError) as e:
        read(c, rid)
    assert e.value.code == "all_steps_off"
    c.confirm_hookup(by="Sam, at the bench", key=c.hookup()["key"])
    with pytest.raises(ClientError) as x:
        c.run_recipe(rid)
    assert (x.value.code, x.value.message) == (e.value.code, e.value.message)       # refused as the run is


LEVEL = {"level": {"label": "Level", "side": "input", "default": "a", "choices": [
    {"id": "a", "label": "-30 dBV", "short": "-30 dBV", "volts": 10 ** -1.5}, {"id": "b", "label": "-20 dBV", "short": "-20 dBV", "volts": 0.1}]}}


def test_in_a_second_round_a_source_holds_for_the_steps_before_it(app):  # noqa: F811
    """A run at several levels: step 2 sets the DAC in round 1, so step 1 plays from the analyzer in round 1 and through the
    DAC in round 2. With step 2 off, from the analyzer in both."""
    c, ctl, _ = app
    c.new_project("Rounds", dut="device", device="Amp", load=8)
    token = {"level": "dBV"}
    rid = seq(c, "Rounds", [step("thd", "First", level=token), step("imd", "Second", DAC, level=token)], levels=LEVEL)
    ui = {"recipeEvery": {rid: "level"}}
    got = read(c, rid, every="level")["recipe"]
    assert got["rounds"] == 2
    assert [(x["round"], x["step"], x["plays"]) for x in got["steps"]] == [(0, 0, "analyzer"), (0, 1, "dac"), (1, 0, "dac"), (1, 1, "dac")]
    said = sheet(app, rid, off=[], ui=ui, every="level")
    assert "Step 2 is played by the DAC" in said, said
    assert "Step 1 plays from the analyzer’s outputs in round 1, never above −30.0 dBV at the device, and is played by the DAC in round 2." in said, said
    assert "Every step" not in said
    said = sheet(app, rid, off=[1], ui=ui, every="level")
    assert "DAC" not in said and "in turn" in said, said
    one = sheet(app, rid, off=[], ui={"recipeEvery": {rid: ""}}, every="false")      # once, at the level chosen: each step one answer
    assert "Step 1 plays from the analyzer’s outputs, never above −30.0 dBV at the device." in one and "round" not in one, one


def test_a_step_that_its_switch_turns_off_sets_nothing(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Switched", dut="device", device="Amp", load=8)
    switch = {"through": {"label": "DAC first", "switch": True, "default": "yes", "choices": [
        {"id": "yes", "label": "Yes", "short": "yes", "on": True}, {"id": "no", "label": "No", "short": "no", "on": False}]}}
    raw = {"name": "Switched", "session": {"dut": "device"}, "levels": switch, "steps": [dict(step("thd", "One", DAC), switch="through"), step("thd", "Two")]}
    rid = c.save_recipe(raw)["id"]
    assert [x["plays"] for x in read(c, rid)["recipe"]["steps"]] == ["dac", "dac"]
    assert [(x["step"], x["plays"]) for x in read(c, rid, **{"pick.through": "no"})["recipe"]["steps"]] == [(1, "analyzer")]


def test_the_other_sentences_name_only_steps_that_will_run(app):  # noqa: F811
    """The probe of the gain, the searches, the loads and the wiring it stops for: of the steps that run."""
    c, ctl, _ = app
    c.new_project("Named", dut="device", device="Amp", load=8, loadWatts=100)
    rid = seq(c, "Named", [step("thd", "One", drive="Output watts", outW=1.0), step("tvl", "Two"), dict(step("thd", "Three"), load=4),
                           step("zout", "Four"), dict(step("thd", "Five"), settings={"thd": QUICK["thd"], "path": {"chan": "Left"}}), step("thd", "Six")])
    every = sheet(app, rid)
    assert "a quiet probe reads the gain first" in every and "Step 2 raises the level step by step" in every, every
    assert "a load of 4 Ω before step 3" in every and "at step 4" in every and "before step 5." in every, every
    said = sheet(app, rid, off=[0, 1, 2, 3, 4])
    assert "probe" not in said and "raises the level" not in said and "step 5" not in said and "step 3" not in said, said
    # what a step turned off would have connected or set, the next step on it asks for itself (_carry_bench), and is named
    assert "It stops to ask for a load of 4 Ω before step 6." in said, said
    assert "It stops for the wiring to be changed, as the step sets it, before step 6." in said, said


def test_a_level_not_known_before_the_run_is_the_most_the_project_allows(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Set out", dut="device", device="Amp", load=8, ceiling=6)
    c.set(dac={"source": DAC, "device": "sim-sharp-filter"})
    rid = seq(c, "Set out", [step("thd", "One"), step("thd", "Two", AO, drive="Output volts", outV=1.0)])
    assert "Step 2 plays from the analyzer’s outputs, never above +6.0 dBV at the device." in sheet(app, rid)
    rid = seq(c, "Typed", [step("thd", "One"), step("thd", "Two", AO, level=-9.96)])
    assert "never above −9.9 dBV at the device." in sheet(app, rid)      # rounded up: never less than it plays


# -- one function: the sheet, the run and the editor -----------------------------------------------------------------------
def walks(ctl, clean, off, every):
    """What the run's own check before it starts works out for each step it takes (Controller._recipe_unfit)."""
    entries = [None] if every is None else [x["id"] for x in clean["levels"][every]["choices"]]
    passes = [LV.apply(clean, {every: e} if e else None) for e in entries]
    for p in passes:
        ctl._mark_off(p, [k for k, st in enumerate(clean["steps"]) if RC.is_rest(st)], list(off), "you", clean["steps"])
    if all(st.get("off") for st in passes[0]["steps"]):
        return None
    passes, plan, _, once_in, _, _, _, refer = ctl._plan_rounds(passes, every)
    dacs: list = []
    found = ctl._recipe_unfit(clean, passes, plan, ctl.settings, refer, once_in, dac_runs=dacs)
    return passes, plan, {x[:2]: x[3]["dac"]["source"] for x in dacs}, found


TABLES = [
    ("own", [step("thd", "1", DAC), step("imd", "2"), step("noise", "3", AO), step("tvl", "4")], None),
    ("rounds", [step("thd", "1", level={"level": "dBV"}), step("imd", "2", FILES), step("noise", "3"), step("thd", "4", AO, level={"level": "dBV"})], "level"),
    ("rests", [step("noise", "1", FILES), {"meas": "rest", "name": "2", "seconds": 5}, step("thd", "3"), dict(step("thd", "4", AO), usesPrevious=True)], None),
]


@pytest.mark.parametrize("project", [AO, DAC, FILES])
@pytest.mark.parametrize("name, steps, every", TABLES, ids=[t[0] for t in TABLES])
def test_the_sheet_the_run_and_the_editor_agree_for_every_choice_of_steps(app, project, name, steps, every):  # noqa: F811
    """For every choice of which steps are on: which steps a DAC plays by the sheet, by the run's own check and by the one
    function are the same; and the editor's answer over every choice is what those come to together."""
    c, ctl, _ = app
    c.new_project("Agree", dut="device", device="Amp", load=8)
    c.set(dac={"source": project})
    raw = {"name": name, "steps": steps, **({"levels": LEVEL} if every else {})}
    rid = c.save_recipe(raw)["id"]
    clean = dict(RC.check(c.recipe(rid, raw=True), older=True), id=rid, kind="user")
    can = [k for k, st in enumerate(steps) if st["meas"] != "rest"]
    met = {k: set() for k in can}
    for n in range(len(can)):
        for off in itertools.combinations(can, n):
            off = sorted(set(off) | set(RC.dependents(clean["steps"], list(off))))
            got = walks(ctl, clean, off, every)
            if got is None:
                continue
            passes, plan, dacs, found = got
            assert found is None, found
            by = RC.run_sources(passes, plan, ctl.settings)
            assert {x: s for x, s in by.items() if ST.dac_reads(steps[x[1]]["meas"], {"dac": {"source": s}})} == dacs, off
            c.set_recipe_steps(rid, off)
            said = read(c, rid, **({"every": every} if every else {}))["recipe"]["steps"]
            assert [(x["round"], x["step"]) for x in said] == plan and {(x["round"], x["step"]) for x in said if x["plays"] == "dac"} == set(dacs), off
            for x, s in by.items():
                met[x[1]].add(s)
    for k in can:
        may = RC.sources(clean["steps"], k, ctl.settings, RC.goes_round(clean))
        assert met[k] <= set(may) and (every or met[k] == set(may)), (k, met[k], may)


def test_the_sheet_of_every_built_in_sequence_is_the_run_s_own_check(app):  # noqa: F811
    c, ctl, _ = app
    for project in (AO, FILES):
        c.new_project("Built in " + project, dut="device", device="Amp", load=8, rated=50)
        c.set(dac={"source": project})
        for r in canned.load():
            raw = c.recipe(r["id"], raw=True)
            clean = dict(RC.check(raw, older=True), id=r["id"], kind="builtin")
            levels = LV.steppable(clean.get("levels") or {})
            for off in ([], [next(k for k, st in enumerate(clean["steps"]) if not RC.is_rest(st))]):
                off = c.set_recipe_steps(r["id"], off)["off"]
                every = None if clean.get("everyFormat") or not levels else levels[0]
                got = walks(ctl, clean, off, every)
                if got is None:                                     # (every other step uses the first one's result)
                    continue
                passes, plan, dacs, found = got
                said = read(c, r["id"], every=every or "false")["recipe"]["steps"]
                if clean.get("everyFormat"):
                    assert {x["plays"] for x in said} <= {"dac", "nothing"} or project == AO
                    continue
                by = {(x["round"], x["step"]): x["plays"] for x in said}
                if found is None:
                    assert {x for x in by if by[x] == "dac"} == set(dacs), (r["id"], off)
                src = RC.run_sources(passes, plan, ctl.settings)
                for x, plays in by.items():
                    assert (plays == "dac") == ST.dac_reads(clean["steps"][x[1]]["meas"], {"dac": {"source": src[x]}}), (r["id"], x)


def test_what_the_analyzer_plays_is_held_under_the_figure_the_sheet_says(app):  # noqa: F811
    """A run as it plays: no level that a step's run was made at is above the figure given for it."""
    c, ctl, _ = app
    c.new_project("Held", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Held", [step("noise", "Silent"), step("thd", "Loud", level=-7.3), step("thd", "Set out", drive="Output volts", outV=0.5)])
    got = read(c, rid)["recipe"]["steps"]
    assert [x["plays"] for x in got] == ["nothing", "analyzer", "analyzer"]
    assert [x["neverAboveDbv"] for x in got] == [None, -7.3, 0.0]
    c.confirm_hookup(by="Sam, at the bench", key=c.hookup()["key"])
    assert c.run_recipe(rid, wait=True)["state"] == "done"
    for x, run in zip(got[1:], [r for r in c.runs() if r["meas"] == "thd"]):
        s = c.run_record(run["id"])
        level = (s["results"].get("drive") or {}).get("generatorDbv", s["settings"]["thd"]["level"])
        assert level <= x["neverAboveDbv"] + 1e-9, (level, x)


def test_a_change_after_the_sheet_opened_is_not_described_by_the_words_from_before_it(two):
    """The words are for the project and the steps as they were asked for: with either changed since, and the app's new
    answer not here yet, the sheet says nothing of who plays, rather than something that was true before."""
    a, rid = two
    c, ctl, tmp = a
    c.set_recipe_steps(rid, [])
    hk = read(c, rid)
    st = ctl.state()
    body = ("var r = QA.recipeOf(" + json.dumps(rid) + "); QA.S.ui.pendingRecipe = r.id; QA.S.ui.seqPlan = { mark: QA.sequenceMark(r), data: " + json.dumps(hk["recipe"]) + " };"
            " var was = QA.recipePlays(r); QA.S.server.settings.dac.temperatureC = 31; was = [was, QA.recipePlays(r)]; QA.S.server.recipeOff = {}; QA.S.server.recipeOff[r.id] = [0]; var now = QA.recipePlays(r);"
            " QA.S.server.recipeOff = {}; var back = QA.recipePlays(r); QA.S.server.settings.dac.source = 'Test files'; return [was, now, back, QA.recipePlays(r)];")
    was, now, back, moved = window_js(tmp, body, st, c.schema(), {})
    assert "Every step is played by the DAC" in was[0] and was[1] == was[0]      # (a test condition typed on the sheet moves no word)
    assert now == back == moved == "The sequence plays each step at its own level."


def test_the_words_are_for_the_very_run_that_is_sent(two):
    """The sheet asks about the run with what Run sends: the levels picked, the tick "Run at every level", the steps again."""
    a, rid = two
    c, ctl, tmp = a
    st = ctl.state()
    c.confirm_hookup(by="Sam, at the bench", key=c.hookup()["key"])
    for ui, steps in (({}, ""), ({"recipeEvery": {"amp-solid": "level"}}, "0,1"), ({"recipeEvery": {"amp-solid": ""}, "recipeLevel": {"amp-solid": {"level": "2.83v"}}}, "")):
        ans = window_js_async(tmp, """
          var sent = [], asked = []; QA.S.server.hookup.confirmed = true; QA.recipeOf('amp-solid').before = '';
          QA.get = function (p, q) { asked.push(q || null); return Promise.resolve(p === '/api/v1/hookup' ? QA.S.server.hookup : Object.assign({}, QA.recipeOf('amp-solid'), { before: '' })); };
          QA.post = function (p, b) { sent.push([p, b]); return Promise.resolve({}); };
          await QA.actions['recipe-run']({ dataset: { id: 'amp-solid', steps: '%s' } });
          for (var k = 0; k < 50; k++) await Promise.resolve();
          var about = QA.sequenceRun('amp-solid'); await QA.readSequence(QA.recipeOf('amp-solid'));
          done({ sent: sent, about: about, asked: asked[asked.length - 1] });""" % steps, st, c.schema(), ui)
        (path, body), about = ans["sent"][-1], ans["about"]
        assert path == "/api/v1/recipes/amp-solid/run" and body == about, ans
        q = ans["asked"]
        assert q["recipe"] == "amp-solid" and {k[5:]: v for k, v in q.items() if k.startswith("pick.")} == about.get("levels", {})
        assert q.get("only", "") == steps and q.get("every") == (None if "every" not in about else str(about["every"] or "false"))


# -- the ticks ---------------------------------------------------------------------------------------------------------------
def ticks(c):
    """The gate's ticks, its lead and what it asks for, for a set of runs."""
    out = {}

    def take(name):
        hk = c.hookup()
        out[name] = {"checks": hk["checks"], "lead": hk["lead"], "dac": hk.get("dac", False), "ceilingDbv": hk["ceilingDbv"]}
    amp = {"dut": "device", "device": "Amp", "load": 8}
    c.new_project("Amp", **amp)
    take("an amplifier")
    c.set(path={"mode": "Unbalanced", "pad": 20, "extL": -20.0, "extR": -20.0}, session={"loadWatts": 50, "ceiling": 6})
    take("a pad, dividers and a raised limit")
    c.new_project("Left", **dict(amp, load=0))
    c.set(path={"chan": "Left"})
    take("one channel, no load")
    c.new_project("Loop", dut="none")
    take("a loopback")
    c.new_project("Jig", dut="jig", device="Woofer")
    take("a jig")
    c.new_project("Converter", dut="none")
    for source, more in ((DAC, {"device": "sim-sharp-filter"}), (DAC, {"device": "sim-dsd", "format": "DSD", "fullScaleV": 2.5}),
                         (FILES, {"player": "This computer", "format": "PCM"}), (FILES, {"player": "I play them", "output": "Balanced", "fullScaleV": 4.0})):
        c.set(dac=dict({"source": source}, **more))
        take(f"a DAC, {source}, {json.dumps(more)}")
    c.set(path={"mode": "Unbalanced", "extL": -6.0})
    take("a DAC, unbalanced, a divider")
    return out


def test_the_ticks_are_word_for_word_what_they_were(app):  # noqa: F811
    c, _, _ = app
    now = ticks(c)
    if os.environ.get("HOOKUP_TICKS_OUT"):
        Path(os.environ["HOOKUP_TICKS_OUT"]).write_text(json.dumps(now, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    was = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert now == was and len(was) == 10


def test_naming_a_sequence_changes_no_tick_no_key_and_no_confirmation(two):
    """GET /hookup with a sequence describes it, beside the same gate: the same ticks, key and confirmation."""
    a, rid = two
    c, _, _ = a
    for source in (AO, DAC):
        c.set(dac={"source": source})
        for off in ([], [0], [1]):
            c.set_recipe_steps(rid, off)
            plain, with_it = c.hookup(), read(c, rid)
            assert {k: v for k, v in with_it.items() if k != "recipe"} == plain
        c.confirm_hookup(by="Sam, at the bench", key=plain["key"])
        assert read(c, rid)["confirmed"] is True
