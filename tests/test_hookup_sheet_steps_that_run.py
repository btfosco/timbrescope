"""What the hookup sheet of a sequence says will play is made from the steps that will run (the owner, 23 December 2026:
"5 B"). A step that is turned off sets nothing: where step 1 sets Signal source to a DAC and is off, step 2 plays from the
analyzer's outputs, and the sheet says so. Every fact is read off the walk that the run's own check makes (Controller._sequence_facts)
and only worded by the window, and here it is held to what a run then played, by what the simulated analyzer and the simulated DAC
were given. A sheet can be confirmed only with the description of that very run on it, of a run that this hookup lets play. The
ticks are word for word what they were (tests/fixtures/hookup_ticks.json, made with 902c9a0a's code). Simulated analyzer and
simulated DAC only."""
import html
import itertools
import json
import os
import re
import time
from pathlib import Path

import pytest

import older_sequence
from app import canned
from app import client as CLI
from app import dacsource as DS
from app import engine as E
from app import recipes as RC
from app import settings as ST
from app.client import Client, ClientError
from app.controller import Controller
from app.server import AppServer
from app.store import Store
from browser import Browser, need_browser
from dac.sim import dac as SIMDAC
from qa403.fake import FakeAnalyzer
from test_dac_recipes import checked
from test_window_js import app, window_js, window_js_async  # noqa: F401

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hookup_ticks.json"
DAC, FILES, AO = "Audio device", "Test files", "Analyzer outputs"
SHARP = "sim-sharp-filter"
SILENT = ("outputs are silent", "outputs stay silent")
QUICK = {"thd": {"fft": 8192, "avg": 1}, "noise": {"fft": 8192, "avg": 1}, "imd": {}, "tvl": {}}
BY = "Sam, at the bench"
REST = {"meas": "rest", "name": "Wait", "seconds": 5}
PAGE = "the DAC: device and path page"


def step(meas, name, source=None, **own):
    st = {"meas": meas, "name": name, "settings": {meas: dict(QUICK.get(meas, {}), **own)}}
    if source is not None:
        st["settings"]["dac"] = {"source": source}
    return st


def read(c, rid, levels=None, **query):
    """GET /hookup as the window asks for it: with the sequence about to run, and how."""
    return c.get("/api/v1/hookup", recipe=rid, **({"levels": json.dumps(levels)} if levels else {}), **query)


def plays(c, rid, **query):
    """{step (from 1): what plays it}, or {(round, step): ...} in a run of several rounds."""
    got = read(c, rid, **query)["recipe"]
    return {(x["round"] + 1, x["step"] + 1) if query.get("every") else x["step"] + 1: x["plays"] for x in got["steps"]}


def drawn(a, rid, off=None, ui=None, plan=None, **query):
    """The sheet as the window draws it from the app's answer, every check ticked: {said: the words above the ticks, line: the
    line over them, or "", ready: whether Confirm and run can be pressed}."""
    c, ctl, tmp = a
    if off is not None:
        c.set_recipe_steps(rid, off)
    err = None
    try:
        hk = read(c, rid, **query)
    except ClientError as e:
        hk, err = dict(c.hookup(), recipe=None), e.message
    st = ctl.state()
    st["hookup"] = {k: v for k, v in hk.items() if k != "recipe"}
    P = json.dumps(plan or {"data": hk["recipe"], "err": err})
    body = ("var r = QA.recipeOf(" + json.dumps(rid) + "), hk = QA.S.server.hookup; QA.S.ui.pendingRecipe = r.id;"
            " QA.S.ui.seqPlan = Object.assign({ mark: QA.sequenceMark(r) }, " + P + ");"
            " QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: hk.checks.map(function () { return true; }), why: false, key: hk.key };"
            " return QA.pages.sheet();")
    page = window_js(tmp, body, st, c.schema(), ui or {})
    plain = lambda x: html.unescape(re.sub(r"<[^>]+>", "", x)).strip()      # noqa: E731
    said = plain(re.search(r"</h2><p>(.*?)</p>", page, re.S)[1])
    ticks = [html.unescape(x) for x in re.findall(r'data-act="hookup-check"[^>]*><span>(.*?)</span>', page)]
    assert ticks == hk["checks"]                                    # the ticks shown are the gate's, all of them, in order
    line = re.search(r'<p class="hint[^"]*seq-line"[^>]*>(.*?)</p>', page, re.S)
    assert line is None or page.index("seq-line") < page.index('data-act="hookup-check"')
    out = {"said": said, "line": plain(line[1]) if line else "", "ready": not re.search(r'data-act="hookup-confirm"[^>]*disabled', page),
           "retry": 'data-act="sequence-again"' in page}
    for x in (out["said"], out["line"]):
        assert "…" not in x and "undefined" not in x and "NaN" not in x and "null" not in x, x
    return out


def sheet(a, rid, **kw):
    return drawn(a, rid, **kw)["said"]


def seq(c, name, steps, **more):
    return c.save_recipe({"name": name, "session": {"dut": "device"}, "steps": steps, **more})["id"]


class Played:
    """What was played in each step of a run, as the simulated analyzer and the simulated DAC were given it: {step (from 1), or
    (round, step): "analyzer", "dac" or "nothing"}, and the most the analyzer's outputs gave the device in it, dBV."""

    def __init__(self, ctl, monkeypatch):
        self.ctl, self.by, self.most = ctl, {}, {}
        process, play = FakeAnalyzer._process, SIMDAC.SimulatedDac.play

        def processed(fake, out, *a, **k):
            got = fake._played(out)
            self.note("analyzer" if got else "nothing", got and got[2])
            return process(fake, out, *a, **k)

        def dac_played(sim, **k):
            self.note("dac")
            return play(sim, **k)
        monkeypatch.setattr(FakeAnalyzer, "_process", processed)
        monkeypatch.setattr(SIMDAC.SimulatedDac, "play", dac_played)

    def note(self, what, dbv=None):
        j = self.ctl.job
        if j is None or not j.step or j.kind != "recipe":
            return
        at = (j.pass_index + 1, j.step["index"] + 1) if j.in_series() else j.step["index"] + 1
        if what != "nothing" or at not in self.by:
            assert self.by.get(at, "nothing") in ("nothing", what), (at, self.by[at], what)       # never both in one step
            self.by[at] = what
        if dbv is not None:                                         # (a balanced pair gives the device twice what one leg has)
            both = 20 * E.math.log10(2) if ST.wiring(self.ctl.settings["path"])["out"] == "balanced" else 0.0
            self.most[at] = max(self.most.get(at, -999.0), dbv + both)


@pytest.fixture
def played(app, monkeypatch):  # noqa: F811
    return Played(app[1], monkeypatch)


def run(c, rid, answered=None, **kw):
    """The sequence run to its end, its stops answered (`answered`: {step from 1: the kind of stop} is filled with them)."""
    if not c.hookup()["confirmed"]:
        c.confirm_hookup(by=BY, key=c.hookup()["key"])
    j = c.run_recipe(rid, wait=True, **kw)
    while j["state"] == "waiting":
        if answered is not None:
            p = j["prompt"]
            answered.append((j["progress"]["index"] + 1, p.get("step"), p.get("load")))
        j = c.wait(c.continue_job(j["id"], by=BY, prompt=j["prompt"]["n"])["id"])
    return j


@pytest.fixture
def two(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Bench", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Two steps", [step("thd", "Through the DAC", DAC), step("thd", "Again", level=-13.0)])
    return app, rid


def dac_project(c, ctl, name="Converter", **dac):
    """A project set up for a DAC that has been checked, whose runs play one short part each."""
    c.new_project(name, dut="device", device="Amp", load=8)
    c.set(analyzer={"settle": 0.1}, dac=dict({"source": DAC, "device": SHARP, "acquisitionS": 0.25}, **dac))
    c.connect(demo=True)
    checked(ctl)


@pytest.fixture
def one_part(monkeypatch):
    whole = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: whole(*a, **k)[:1])
    for m in ("thd", "noise"):
        analogue = E.ANALYSE[m]
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s, f=analogue: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}} if E.is_digital_raw(raw) else f(raw, s))


# -- the fault, and the steps that run ---------------------------------------------------------------------------------------
def test_step_1_off_sets_nothing_and_step_2_plays_from_the_analyzer(two, played):
    """The fault: with step 1 off the sheet still said "Steps 1 and 2 are played by the DAC … the analyzer's outputs play
    nothing for them", while step 2 plays from those outputs. No step that is on uses a DAC: the sheet is the ordinary one."""
    a, rid = two
    c, ctl, _ = a
    got = drawn(a, rid, off=[0])
    said = got["said"]
    assert "“Two steps” runs 1 step." in said and got["ready"] and not got["line"]
    assert "DAC" not in said and not any(x in said for x in SILENT), said
    assert "never above +0.0 dBV at the device" in said              # the analyzer's own lead, as for any analyzer run
    # and the run does what the sheet says
    assert run(c, rid)["state"] == "done"
    assert played.by == {2: "analyzer"} and played.most[2] == pytest.approx(-13.0, abs=0.2)
    s = c.run_record(c.runs()[-1]["id"])["settings"]
    assert s["dac"]["source"] == AO and s["thd"]["level"] == -13.0 and len(c.runs()) == 1


def test_step_1_on_has_both_played_by_the_dac(two):
    a, rid = two
    said = sheet(a, rid, off=[])
    assert "“Two steps” runs 2 steps, " in said
    assert "Every step plays through the DAC, at levels up to its full scale. The analyzer’s outputs are silent throughout." in said, said


def test_step_2_alone_run_again_is_played_by_the_analyzer(two):
    """Run again, one step: the step that sets the source is left out of it, as the run leaves it out."""
    a, rid = two
    said = sheet(a, rid, off=[], ui={"pendingOnly": [1]}, only="1")
    assert "runs 1 step." in said and "DAC" not in said, said
    said = sheet(a, rid, off=[], ui={"pendingOnly": [0]}, only="0")
    assert "runs 1 step." in said, said
    assert "Step 1 plays through the DAC, at levels up to its full scale. The analyzer’s outputs are silent for it." in said, said
    # the ticks don't count in a run of some steps again
    said = sheet(a, rid, off=[1], ui={"pendingOnly": [1]}, only="1")
    assert "runs 1 step." in said and "DAC" not in said, said


def test_an_empty_list_of_steps_is_refused_and_not_taken_for_every_step(two):
    (c, _, _), rid = two
    for only in ("", ",", "one"):
        with pytest.raises(ClientError) as e:
            read(c, rid, only=only)
        assert (e.value.status, e.value.code) == (400, "bad_query") and "only must be a list of step numbers" in e.value.message, only
    assert plays(c, rid, only="1") == {2: "analyzer"}


def test_a_step_brought_in_by_the_one_that_uses_it_is_named(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Bench", dut="device", device="Amp", load=8)
    rid = seq(c, "Uses", [step("noise", "Listens"), step("thd", "Sets it", DAC), dict(step("imd", "Uses it"), usesPrevious=True)])
    said = sheet(app, rid, ui={"pendingOnly": [2]}, only="2")
    assert "runs 2 steps" in said and "Every step plays through the DAC" in said, said
    # and turned off with it: the step left listens
    said = sheet(app, rid, off=[1])
    assert "runs 1 step." in said and "DAC" not in said and "No step plays a tone. Every step only listens." in said, said


def test_both_groups_are_named_each_with_what_plays_it(app):  # noqa: F811
    """A DAC project with a step that sets the analyzer's outputs: the DAC's steps, the analyzer's with the most they reach,
    and nothing that says those outputs are silent; with that step off, the DAC's alone."""
    c, ctl, _ = app
    c.new_project("Converter", dut="device", device="Amp", load=8)
    c.set(dac={"source": DAC, "device": SHARP})
    rid = seq(c, "Both", [step("thd", "One"), step("thd", "Two", AO, level=-20.0), step("noise", "Three"), step("thd", "Four", level=-12.34),
                          step("thd", "Five", DAC)])
    said = sheet(app, rid)
    assert "Steps 1 and 5 play through the DAC, at levels up to its full scale. The analyzer’s outputs are silent for them." in said, said
    assert "Steps 2 and 4 play from the analyzer’s outputs, up to −12.3 dBV at the device." in said, said
    assert "Step 3 plays nothing: it listens." in said
    assert said.index("Steps 1 and 5 play") < said.index("Steps 2 and 4 play")
    after = sheet(app, rid, off=[0])                        # in the steps' order: the analyzer's come first here
    assert after.index("Steps 2 and 4 play from") < after.index("Step 5 plays through the DAC"), after
    assert "outputs stay silent" not in said and "the DAC plays the test signals" not in said, said
    said = sheet(app, rid, off=[1])
    assert "Every step plays through the DAC" in said and "from the analyzer’s outputs" not in said, said
    assert "The analyzer's outputs stay silent: the DAC plays the test signals" in said      # the DAC hookup's own lead, true here
    # step 2's own level is no part of what plays once it is off, nor step 4 of the analyzer's
    said = sheet(app, rid, off=[0, 2, 3, 4])
    assert "DAC plays" not in said and "through the DAC" not in said and "outputs stay silent" not in said, said
    assert "Step 2 plays from the analyzer’s outputs, up to −20.0 dBV at the device." in said, said
    # steps that listen alone: nothing that the DAC plays, so nothing says that it does
    rid = seq(c, "Listens", [step("noise", "Quiet", AO)])
    said = sheet(app, rid)
    assert "Nothing plays to the DAC until every check is confirmed." in said and "DAC plays" not in said, said


def test_an_analyzer_only_sequence_has_the_ordinary_sheet(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Line", dut="device", device="Line stage", load=10000)
    said = sheet(app, "line-solid")
    assert "“Line stage, solid-state” runs 9 steps" in said and "DAC" not in said, said
    assert "Step 1 plays nothing: it listens. The first tone plays in step 2." in said
    assert "never above +0.0 dBV at the device" in said and said.count("never above") == 1


def test_a_dac_only_sequence_says_every_step_and_its_lead(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Converter", dut="none")
    c.set(dac={"source": FILES, "player": "This computer"})
    rid = seq(c, "Codes", [step("thd", "One"), step("noise", "Two"), step("imd", "Three")], session={"dut": "none"})
    got = drawn(app, rid)
    assert "Every step plays through the DAC" in got["said"] and "The analyzer's outputs stay silent" in got["said"] and got["ready"], got
    said = sheet(app, rid, off=[0])
    assert "runs 2 steps" in said and "Every step plays through the DAC" in said, said


def test_every_step_off_says_why_nothing_can_run(two):
    a, rid = two
    c, _, _ = a
    got = drawn(a, rid, off=[0, 1])
    assert got["line"] == "Couldn’t work out what this sequence plays. Every step of Two steps is turned off: tick a step to run. Retry", got
    assert not got["ready"] and "through the DAC" not in got["said"] and "level" not in got["said"].split("Tones play")[0], got
    with pytest.raises(ClientError) as e:
        read(c, rid)
    assert e.value.code == "all_steps_off"
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    with pytest.raises(ClientError) as x:
        c.run_recipe(rid)
    assert (x.value.code, x.value.message) == (e.value.code, e.value.message)       # refused as the run is


LEVEL = {"level": {"label": "Level", "side": "input", "default": "a", "choices": [
    {"id": "a", "label": "-30 dBV", "short": "-30 dBV", "volts": 10 ** -1.5}, {"id": "b", "label": "-20 dBV", "short": "-20 dBV", "volts": 0.1}]}}
TOKEN = {"level": "dBV"}


def test_in_a_second_round_a_source_holds_for_the_steps_before_it(app):  # noqa: F811
    """A run at several levels: step 2 sets the DAC in round 1, so step 1 plays from the analyzer in round 1 and through the
    DAC in round 2. With step 2 off, from the analyzer in both."""
    c, ctl, _ = app
    c.new_project("Rounds", dut="device", device="Amp", load=8)
    rid = seq(c, "Rounds", [step("thd", "First", level=TOKEN), step("imd", "Second", DAC, level=TOKEN)], levels=LEVEL)
    ui = {"recipeEvery": {rid: "level"}}
    assert read(c, rid, every="level")["recipe"]["rounds"] == 2
    assert plays(c, rid, every="level") == {(1, 1): "analyzer", (1, 2): "dac", (2, 1): "dac", (2, 2): "dac"}
    said = sheet(app, rid, off=[], ui=ui, every="level")
    assert "Step 2 plays through the DAC" in said, said
    assert "Step 1 plays from the analyzer’s outputs in round 1, up to −30.0 dBV at the device, and plays through the DAC in round 2." in said, said
    assert "Every step" not in said
    said = sheet(app, rid, off=[1], ui=ui, every="level")
    assert "DAC" not in said and "all 2 levels in “Level” in turn" in said, said
    one = sheet(app, rid, off=[], ui={"recipeEvery": {rid: ""}}, every="false")      # once, at the level chosen: each step one answer
    assert "Step 1 plays from the analyzer’s outputs, up to −30.0 dBV at the device." in one and "round" not in one, one


def test_a_step_that_its_switch_turns_off_sets_nothing(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Switched", dut="device", device="Amp", load=8)
    switch = {"through": {"label": "DAC first", "switch": True, "default": "yes", "choices": [
        {"id": "yes", "label": "Yes", "short": "yes", "on": True}, {"id": "no", "label": "No", "short": "no", "on": False}]}}
    raw = {"name": "Switched", "session": {"dut": "device"}, "levels": switch, "steps": [dict(step("thd", "One", DAC), switch="through"), step("thd", "Two")]}
    rid = c.save_recipe(raw)["id"]
    assert plays(c, rid) == {1: "dac", 2: "dac"}
    assert plays(c, rid, levels={"through": "no"}) == {2: "analyzer"}


def test_the_other_sentences_name_only_steps_that_will_run(app):  # noqa: F811
    """The probe of the gain, the searches, the loads and the wiring it stops for: of the steps that run."""
    c, ctl, _ = app
    c.new_project("Named", dut="device", device="Amp", load=8, loadWatts=100)
    rid = seq(c, "Named", [step("thd", "One", drive="Output watts", outW=1.0), step("tvl", "Two"), dict(step("thd", "Three"), load=4),
                           step("zout", "Four", load2=16.0), dict(step("thd", "Five"), settings={"thd": QUICK["thd"], "path": {"chan": "Left"}}), step("thd", "Six")])
    every = sheet(app, rid)
    assert "a quiet test tone measures the gain first" in every and "Step 2 raises the level gradually" in every, every
    assert "The run stops before step 3 for a load of 4 Ω, at step 4 for a second load of 16 Ω and before step 5 for the 4 Ω load to be put back." in every, every
    assert "before step 5 for you to change the wiring." in every, every
    said = sheet(app, rid, off=[0, 1, 2, 3, 4])
    assert "quiet test tone" not in said and "raises the level" not in said and "step 5" not in said and "step 3" not in said, said
    # what a step turned off would have connected or set, the next step on it asks for itself (_carry_bench), and is named
    assert "The run stops before step 6 for a load of 4 Ω." in said, said
    assert "The run stops before step 6 for you to change the wiring." in said, said


def test_a_level_not_known_before_the_run_is_the_most_the_project_allows(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Set out", dut="device", device="Amp", load=8, ceiling=6)
    c.set(dac={"source": DAC, "device": SHARP})
    rid = seq(c, "Set out", [step("thd", "One"), step("thd", "Two", AO, drive="Output volts", outV=1.0)])
    assert "Step 2 plays from the analyzer’s outputs, up to +6.0 dBV at the device." in sheet(app, rid)
    rid = seq(c, "Typed", [step("thd", "One"), step("thd", "Two", AO, level=-9.96)])
    assert "up to −9.9 dBV at the device." in sheet(app, rid)      # rounded up: never less than it plays


# -- the rests, the rounds, the loads and the levels: as the run has them ---------------------------------------------------
def test_a_rest_before_a_step_that_is_off_is_taken_before_the_next_step_that_runs(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Rests", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Rests", [step("thd", "One"), REST, step("thd", "Three"), step("thd", "Four"), dict(REST, name="Last"), step("thd", "Six")])
    said = sheet(app, rid, off=[2])
    assert "“Rests” runs 5 steps, " in said, said
    assert read(c, rid)["recipe"]["rests"] == [1, 4]
    run(c, rid)
    assert sorted(ctl.job.rests) == [(0, 1), (0, 4)]                 # the run rested where the sheet counted
    said = sheet(app, rid, off=[2, 3, 5])                           # nothing runs after them: neither is taken
    assert "“Rests” runs 1 step." in said and read(c, rid)["recipe"]["rests"] == [], said


def test_a_run_at_every_level_whose_steps_on_the_level_are_off_is_one_round(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("One round", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "One round", [step("thd", "Follows", level=TOKEN), step("thd", "Does not", level=-40.0)], levels=LEVEL)
    ui = {"recipeEvery": {rid: "level"}}
    assert "all 2 levels in “Level” in turn" in sheet(app, rid, off=[], ui=ui, every="level")
    said = sheet(app, rid, off=[0], ui=ui, every="level")
    assert "“One round” runs 1 step." in said and "in turn" not in said and "Sequence level" not in said, said
    assert read(c, rid, every="level")["recipe"]["rounds"] == 1
    run(c, rid, every="level")
    assert len(c.runs()) == 1
    said = sheet(app, rid, off=[], ui=dict(ui, pendingOnly=[1]), every="level", only="1")       # and left out of a run again
    assert "runs 1 step." in said, said


def test_what_a_preset_sets_is_described_as_the_run_takes_it(app, played):  # noqa: F811
    """A file of an earlier version whose steps name presets: the load of Output impedance, a sweep of IMD, a level."""
    c, ctl, _ = app
    c.new_project("Presets", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    c.save_preset("zout", "16 ohm", {"load2": 16.0, "pts": "1", "fft": 8192, "level": -33.0})
    c.save_preset("imd", "Sweep", {"mode": "Sweep", "from": -40.0, "to": -30.0, "step": 10.0})
    rid = older_sequence.put(ctl, {"name": "Of presets", "session": {"dut": "device"}, "steps": [
        {"meas": "zout", "name": "Zout", "preset": "16 ohm"}, {"meas": "imd", "name": "Sweep", "preset": "Sweep"}, step("thd", "Then")]})
    said = sheet(app, rid)
    assert "The run stops at step 1 for a second load of 16 Ω and before step 2 for the 8 Ω load to be put back." in said, said
    assert "Step 2 raises the level gradually, up to its target or the Generator level limit." in said, said
    got = {x["step"]: x["neverAboveDbv"] for x in read(c, rid)["recipe"]["steps"]}
    assert (got[0], got[1]) == (-33.0, -30.0)
    asked = []
    assert run(c, rid, asked)["state"] == "done"
    assert [(k, load) for k, what, load in asked if what in ("restore", "load")] == [(2, 8.0)] and asked[0][0] == 1
    assert "16 Ω" in json.dumps(c.log(), ensure_ascii=False)
    assert played.by == {1: "analyzer", 2: "analyzer", 3: "analyzer"}
    assert played.most[1] <= -33.0 + 0.4 and played.most[2] <= -30.0 + 0.2, played.most


def test_a_source_that_a_preset_sets_holds_for_the_steps_after_it(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Preset source", dut="device", device="Amp", load=8)
    c.save_preset("dac", "Mine", {"source": FILES})
    rid = older_sequence.put(ctl, {"name": "Source by preset", "session": {"dut": "device"}, "steps": [
        step("thd", "Before"), {"meas": "dac", "name": "Check", "preset": "Mine"}, step("thd", "After")]})
    assert plays(c, rid) == {1: "analyzer", 2: "dac", 3: "dac"}
    clean = RC.check(c.recipe(rid, raw=True), older=True)
    runs = []
    with ctl.lock:
        assert ctl._recipe_unfit(clean, [clean], [(0, 0), (0, 1), (0, 2)], ctl.settings, dac_runs=runs) is None
    assert [(i, s["dac"]["source"]) for _, i, _, s in runs] == [(1, FILES), (2, FILES)]
    # the sequence editor, which has the preset's values in the step
    filled = RC.with_preset_values(clean, ctl.store.presets())
    assert [RC.may_play(filled["steps"], i, ctl.settings, False) for i in range(3)] == [(True, False), (False, True), (False, True)]


def test_a_step_that_cannot_be_set_up_is_not_described_and_not_confirmed(app):  # noqa: F811
    """A sweep that starts above a stop worked out from the rate: the run is refused before anything plays, and the sheet says so
    in the run's words, never what the step would do without its settings."""
    c, ctl, _ = app
    c.new_project("Unfit", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Unfit", [step("thd", "One"), {"meas": "tvf", "name": "Sweep", "settings": {
        "tvf": {"start": 40000.0, "stop": {"timesRate": 0.1}}, "dac": {"source": AO}, "path": {"chan": "Left"}}}])
    got = drawn(app, rid)
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    with pytest.raises(ClientError) as e:
        c.run_recipe(rid)
    assert e.value.code == "step_unfit" and got["line"] == e.value.message, got
    assert not got["ready"] and "Step" not in got["said"] and "runs" not in got["said"], got
    assert read(c, rid)["recipe"]["steps"] == []


def test_a_typed_level_is_not_taken_for_a_choice_of_that_name(app, played):  # noqa: F811
    """A choice named "1", worth 0.1 V, and 1 V typed by hand: the description is of the one asked for."""
    c, ctl, tmp = app
    c.new_project("Named 1", dut="device", device="Amp", load=8)
    c.set(dac={"source": AO})
    c.connect(demo=True)
    levels = {"level": {"label": "Level", "side": "input", "default": "z", "custom": "V", "choices": [
        {"id": "1", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "z", "label": "0.01 V", "short": "0.01 V", "volts": 0.01}]}}
    rid = seq(c, "Named", [step("thd", "One", level=TOKEN)], levels=levels)
    for pick, dbv, words in (("1", -20.0, "0.1 V"), (1.0, 0.0, "1 V"), (1, 0.0, "1 V")):
        got = c.hookup(recipe=rid, levels={"level": pick})["recipe"]
        assert got["steps"][0]["neverAboveDbv"] == pytest.approx(dbv) and got["levels"][0]["text"] == words, pick
        assert c.recipe(rid, levels={"level": pick})["levelText"]["level"] == words
        played.most.clear()
        run(c, rid, levels={"level": pick})
        assert played.most[1] == pytest.approx(dbv, abs=0.2), pick
    # the window sends what it was typed or chosen as, on every way: the card's words, the description and the run
    ans = window_js_async(tmp, """
      var asked = []; QA.api = function (m, u) { asked.push(u); return new Promise(function () {}); };
      QA.S.ui.pendingRecipe = %(r)s; var r = QA.recipeOf(%(r)s);
      ['1', { own: '1' }].forEach(function (v) { var l = {}; l[%(r)s] = { level: v }; QA.S.ui.recipeLevel = l; QA.S.ui.pendingLevels = QA.levelRun(r); QA.readSequence(r); });
      for (var k = 0; k < 20; k++) await Promise.resolve();
      done(asked.map(function (u) { return JSON.parse(decodeURIComponent(/[?&]levels=([^&]*)/.exec(u)[1])); }));""" % {"r": json.dumps(rid)},
                          ctl.state(), c.schema(), pre="var URLSearchParams = function (l) { this.toString = function () { return l.map(function (x) {"
                          " return x.map(encodeURIComponent).join('='); }).join('&'); }; };")
    assert ans == [{"level": "1"}, {"level": 1}], ans
    for bad in ("1", "[1]", "{", ""):
        with pytest.raises(ClientError) as e:
            c.get("/api/v1/hookup", recipe=rid, levels=bad or " ")
        assert e.value.code == "bad_query" and "JSON object" in e.value.message


def test_a_level_just_typed_is_the_one_described(app):  # noqa: F811
    """A level of one's own waits 250 ms on its card before its words are fetched: the sheet's are the app's own for the run."""
    c, ctl, tmp = app
    c.new_project("Typed", dut="device", device="Amp", load=8)
    rid = seq(c, "Typed", [step("thd", "One", level=TOKEN)], levels={"level": dict(LEVEL["level"], custom="V")})
    ui = {"recipeLevel": {rid: {"level": {"own": "0.5"}}}, "pendingLevels": {"level": 0.5}}
    said = sheet(app, rid, ui=ui, levels={"level": 0.5})
    assert "Sequence level: 0.5 V." in said, said


def test_a_custom_list_of_levels_is_described_by_its_own_top(app, played):  # noqa: F811
    """Stepped level sweep with Custom plays its own list, past the Stop level: what is said is worked out from that list, and
    nothing of it passes the project's limit."""
    c, ctl, _ = app
    c.new_project("Custom", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    own = {"plan": "Custom", "from": -40.0, "to": -20.0, "fft": 8192}
    rid = seq(c, "List", [step("tvl", "Mine", list="-30, -10, 0", **own)])
    assert read(c, rid)["recipe"]["steps"][0]["neverAboveDbv"] == 0.0
    run(c, rid)
    assert played.most[1] == pytest.approx(0.0, abs=0.2)
    rid = seq(c, "Lower", [step("tvl", "Mine", list="-30, -25", **own)])
    assert read(c, rid)["recipe"]["steps"][0]["neverAboveDbv"] == -25.0
    played.by.clear()                                               # a list past what a typed level may be plays nothing at all
    run(c, seq(c, "Over", [step("tvl", "Mine", list="-30, 3", **own)]))
    assert "list of levels" in str(c.log()[-3:]) and played.by.get(1, "nothing") == "nothing", c.log()[-3:]
    # set at the device's output: the list's top is past what the outputs may give here, and they stop at the limit
    rid = seq(c, "Out", [step("tvl", "Volts", drive="Output volts", list="0.1, 1, 20", **own)])
    top = read(c, rid)["recipe"]["steps"][0]["neverAboveDbv"]
    played.most.clear()
    run(c, rid)
    assert top == 0.0 and played.most.get(1, -999.0) <= top + 0.1, played.most


def test_a_custom_list_of_frequencies_is_described_by_its_loudest_end(app, played):  # noqa: F811
    c, ctl, _ = app
    c.new_project("RIAA", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Shaped", [step("tvf", "Mine", pts="Custom", list="100, 1000, 20000", start=20.0, stop=1000.0, emph="RIAA inv", level=-40.0, fft=8192, floor="Off")])
    top = read(c, rid)["recipe"]["steps"][0]["neverAboveDbv"]
    run(c, rid)
    assert top == pytest.approx(-40.0 + 19.6, abs=0.1) and top - 0.3 <= played.most[1] <= top + 0.1, (top, played.most)


# -- what a run played, against the sheet -----------------------------------------------------------------------------------
def test_what_the_analyzer_plays_is_held_under_the_figure_the_sheet_says(app, played):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Held", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    rid = seq(c, "Held", [step("noise", "Silent"), step("thd", "Loud", level=-7.3), step("thd", "Set out", drive="Output volts", outV=0.5)])
    got = {x["step"] + 1: (x["plays"], x["neverAboveDbv"]) for x in read(c, rid)["recipe"]["steps"]}
    assert got == {1: ("nothing", None), 2: ("analyzer", -7.3), 3: ("analyzer", 0.0)}
    assert run(c, rid)["state"] == "done"
    assert played.by == {1: "nothing", 2: "analyzer", 3: "analyzer"}
    assert played.most[2] == pytest.approx(-7.3, abs=0.2) and played.most[3] <= 0.0


def test_what_the_dac_plays_is_what_the_sheet_says(app, played, one_part):  # noqa: F811
    c, ctl, _ = app
    dac_project(c, ctl)
    rid = seq(c, "Codes", [step("thd", "Tone"), step("noise", "Dither"), step("thd", "Off", AO)])
    got = drawn(app, rid, off=[2])
    assert "Every step plays through the DAC" in got["said"] and got["ready"], got
    assert run(c, rid)["state"] == "done", c.job()
    assert played.by == {1: "dac", 2: "dac"} and plays(c, rid) == {1: "dac", 2: "dac"}


def test_a_run_over_both_families_says_when_the_hookup_is_checked_again(app, played, one_part):  # noqa: F811
    """A run once for each format of a list with PCM and DSD: the hookup confirmed is one family's, and the other's is asked for
    before its first round. The sheet says so, and it is where the run stops."""
    c, ctl, _ = app
    dac_project(c, ctl, format="DSD", dsdRate=2822400, device="sim-dsd")
    c.set(dac={"format": "PCM", "rate": 48000, "bits": 24})
    checked(ctl)
    c.set(dac={"formats": "48k/24, dsd64"})
    rid = seq(c, "Each format", [step("noise", "Noise"), step("noise", "Again")], everyFormat=True)
    got = drawn(app, rid)
    assert "The run stops before step 1 in round 2 for you to check the DAC hookup again for DSD." in got["said"] and got["ready"], got
    assert [(x["round"], x["step"], x["hookup"]) for x in read(c, rid)["recipe"]["steps"] if x["hookup"]] == [(1, 0, "DSD")]
    asked = []
    assert run(c, rid, asked)["state"] == "done"
    assert [x[:2] for x in asked] == [(1, "hookup")]
    assert played.by == {(1, 1): "dac", (1, 2): "dac", (2, 1): "dac", (2, 2): "dac"}


# -- steps that do not fit the hookup the sheet is for ----------------------------------------------------------------------
def stopped(c, ctl, rid):
    """What a run does today with the hookup confirmed as it stands: (how it ended, the runs it kept)."""
    before = len(c.runs())
    try:
        j = run(c, rid)
    except ClientError as e:
        return e.code, e.message, len(c.runs()) - before
    return j["state"], j.get("error") or "", len(c.runs()) - before


def test_a_dac_project_whose_steps_all_play_from_the_analyzer(app, played):  # noqa: F811
    """(a) The run starts, sets step 1's Signal source, which ends the DAC's hookup, and stops before it plays; the project is left
    on Generator. The sheet says so before anything is confirmed."""
    c, ctl, _ = app
    dac_project(c, ctl)
    rid = seq(c, "Outputs", [step("thd", "One", AO), step("thd", "Two", AO)])
    was, lines = ctl.get_settings(), len(c.log())
    got = drawn(app, rid)
    assert got["line"] == ("Step 1 plays from the analyzer’s outputs, but this project is set up for a DAC. Set Signal source to Generator on "
                           + PAGE + " first."), got
    assert not got["ready"] and "DAC plays" not in got["said"] and "Every step plays from the analyzer’s outputs" in got["said"], got
    assert ctl.get_settings() == was and len(c.log()) == lines and not c.hookup()["confirmed"]
    end, why, kept = stopped(c, ctl, rid)
    assert end == "failed" and why.startswith("Step 1, One: the hookup isn't confirmed") and kept == 0 and played.by == {}
    # what the line says to do is what lets it run
    c.set(dac={"source": AO})
    assert drawn(app, rid)["ready"]
    assert run(c, rid)["state"] == "done" and played.by == {1: "analyzer", 2: "analyzer"}


def test_a_dac_project_with_steps_of_both_kinds(app, played, one_part):  # noqa: F811
    """(b) The DAC's steps play until the first that plays from the analyzer's outputs, where the run stops."""
    c, ctl, _ = app
    dac_project(c, ctl)
    rid = seq(c, "Both", [step("noise", "One"), step("thd", "Two", AO), step("noise", "Three", DAC), step("thd", "Four", AO)])
    got = drawn(app, rid)
    assert got["line"] == ("Step 2 plays from the analyzer’s outputs, but this project is set up for a DAC. One run can’t use both. Turn off steps 2 and 4. "
                           "Or turn off steps 1 and 3, and set Signal source to Generator on " + PAGE + "."), got
    assert not got["ready"] and "the DAC plays the test signals" not in got["said"], got
    end, why, kept = stopped(c, ctl, rid)
    assert end == "failed" and why.startswith("Step 2, Two: the hookup isn't confirmed") and kept == 1 and played.by == {1: "dac"}
    # and either way that it says
    c.set(dac={"source": DAC})
    assert drawn(app, rid, off=[1, 3])["ready"] and run(c, rid)["state"] == "done"
    c.set(dac={"source": AO})
    assert drawn(app, rid, off=[0, 2])["ready"] and run(c, rid)["state"] == "done"


def test_an_analyzer_project_with_a_step_that_sets_a_dac(app, played):  # noqa: F811
    """(c) The run is refused before anything plays, whichever step it is."""
    c, ctl, _ = app
    c.new_project("Outputs", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    both = seq(c, "Second", [step("thd", "One"), step("thd", "Two", FILES)])
    got = drawn(app, both)
    assert got["line"] == ("Step 2 plays through a DAC, but this project is set up for the analyzer’s outputs. One run can’t use both. Turn off step 2. "
                           "Or turn off step 1, and set Signal source to File playback on " + PAGE + "."), got
    assert not got["ready"]
    assert stopped(c, ctl, both)[0] == "dac_hookup_not_confirmed" and played.by == {} and ctl.settings["dac"]["source"] == AO
    first = seq(c, "First", [step("thd", "One", FILES), step("noise", "Two")])
    got = drawn(app, first)
    assert got["line"] == ("Step 1 plays through a DAC, but this project is set up for the analyzer’s outputs. Set Signal source to File playback on "
                           + PAGE + " first."), got
    c.set(dac={"source": FILES})
    assert drawn(app, first)["ready"]
    # a sequence of the DAC's own measurements with no DAC as the source: the run's own refusal, met on the sheet
    c.set(dac={"source": AO})
    got = drawn(app, "dac-quick")
    assert "under Signal source, choose Audio device or File playback" in got["line"] and got["line"].startswith("Step 1, ") and not got["ready"], got
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    with pytest.raises(ClientError) as e:
        c.run_recipe("dac-quick")
    assert e.value.code == "dac_source_needed" and e.value.message == got["line"]


def test_a_dac_s_hookup_in_another_format_and_another_bench(app):  # noqa: F811
    c, ctl, _ = app
    dac_project(c, ctl)
    got = drawn(app, "dac-dsd")
    assert got["line"] == ("Step 1 plays through a DAC but needs a different hookup (the format, from PCM to DSD). Set Format to DSD on "
                           + PAGE + " first."), got
    assert not got["ready"]
    got = drawn(app, "analyzer")                                    # for cables only, on a project with a device
    assert got["line"].startswith("Analyzer baseline is for cables only, ") and "Change what's connected there first." in got["line"] and not got["ready"]


def test_a_wiring_or_a_load_that_the_run_asks_for_does_not_hold_the_sheet_back(app, played):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Stops", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    left = dict(step("thd", "Left"), settings={"thd": QUICK["thd"], "path": {"chan": "Left"}})
    rid = seq(c, "Stops", [step("thd", "One"), left, dict(step("thd", "Load"), load=4), step("thd", "Last")])
    got = drawn(app, rid)
    assert got["ready"] and "The run stops before step 3 for a load of 4 Ω." in got["said"] and "before step 2 " in got["said"], got
    asked = []
    assert run(c, rid, asked)["state"] == "done"
    assert asked == [(2, "wiring", None), (3, "load", 4)] and set(played.by.values()) == {"analyzer"}


# -- the sheet's own state: nothing is confirmed without the description of that very run -----------------------------------
def test_until_the_description_is_there_the_sheet_cannot_be_confirmed(two):
    a, rid = two
    c, ctl, tmp = a
    got = drawn(a, rid, off=[0], plan={"data": None, "err": None})
    assert not got["ready"] and got["line"] == "Working out what this sequence plays. You can confirm the hookup when the description appears." and not got["retry"], got
    assert "own level" not in got["said"], got                      # nothing is said of what plays
    got = drawn(a, rid, plan={"data": None, "err": "The app stopped answering."})
    assert not got["ready"] and got["retry"] and got["line"] == "Couldn’t work out what this sequence plays. The app stopped answering. Retry", got
    # pressed all the same (Return, a click that was under way): nothing is confirmed
    ans = window_js_async(tmp, """
      var sent = [], hk = QA.S.server.hookup; QA.post = function (p) { sent.push(p); return Promise.resolve({}); };
      QA.get = function () { return new Promise(function () {}); };
      QA.S.ui.pendingRecipe = %s; QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: hk.checks.map(function () { return true; }), why: false, key: hk.key };
      await QA.actions['hookup-confirm'](); done(sent);""" % json.dumps(rid), ctl.state(), c.schema())
    assert ans == []


CHANGES = """var r = QA.recipeOf(%s); QA.S.ui.pendingRecipe = r.id; var S = QA.S.server, was = QA.sequenceMark(r), out = {};
  var moved = function (name, f, back) { f(); out[name] = QA.sequenceMark(QA.recipeOf(r.id)) !== was; back(); if (QA.sequenceMark(QA.recipeOf(r.id)) !== was) out[name + ' back'] = false; };
  var kept = JSON.parse(JSON.stringify({ steps: r.steps, presets: S.presets, parts: S.parts }));
  moved('a test condition', function () { S.settings.dac.temperatureC = 31; }, function () { S.settings.dac.temperatureC = 0; });
  moved('a setting', function () { S.settings.dac.source = 'Test files'; }, function () { S.settings.dac.source = 'Analyzer outputs'; });
  moved('a tick', function () { S.recipeOff = {}; S.recipeOff[r.id] = [0]; }, function () { S.recipeOff = {}; });
  moved('the sequence, saved within the second', function () { r.steps[1].settings.thd.level = -3; }, function () { r.steps = kept.steps; });
  moved('a preset', function () { S.presets.thd = [{ name: 'x', settings: { level: -1 } }]; }, function () { S.presets = kept.presets; });
  moved('a saved load', function () { S.parts = { loads: [{ name: 'x', ohms: 8, watts: 1 }], dividers: [] }; }, function () { S.parts = kept.parts; });
  moved('the project', function () { S.projectChange += 1; }, function () { S.projectChange -= 1; });
  return out;"""


def test_the_description_is_asked_for_again_when_anything_it_hangs_on_changes(two):
    (c, ctl, tmp), rid = two
    c.set_recipe_steps(rid, [])
    st = ctl.state()
    st["settings"]["dac"]["temperatureC"] = 0
    ans = window_js(tmp, CHANGES % json.dumps(rid), st, c.schema(), {})
    assert ans == {"a test condition": False, "a setting": True, "a tick": True, "the sequence, saved within the second": True, "a preset": True,
                   "a saved load": True, "the project": True}


def test_a_run_that_would_play_otherwise_than_described_is_refused_and_nothing_stays_confirmed(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Changed", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    c.save_preset("thd", "Mine", {"level": -30.0, "fft": 8192})
    steps = [{"meas": "thd", "name": "One", "preset": "Mine"}, step("thd", "Two", level=-20.0)]
    rid = older_sequence.put(ctl, {"name": "Changes", "session": {"dut": "device"}, "steps": steps})
    words = "The sequence has changed since the hookup sheet was shown. Read the sheet again."

    def sent(change, plan=None, **kw):
        """Described, confirmed, then changed before the run is sent."""
        plan = plan or read(c, rid, **({"only": ",".join(map(str, kw["only"]))} if "only" in kw else {}))["recipe"]["plan"]
        c.confirm_hookup(by=BY, key=c.hookup()["key"])
        change()
        return c.run_recipe(rid, plan=plan, **kw)
    changes = {
        "the file edited outside": lambda: older_sequence.put(ctl, {"name": "Changes", "session": {"dut": "device"}, "steps": [steps[0], step("thd", "Two", level=0.0)]}),
        "the preset saved again": lambda: c.save_preset("thd", "Mine", {"level": -1.0, "fft": 8192}),
        "a frequency": lambda: older_sequence.put(ctl, {"name": "Changes", "session": {"dut": "device"}, "steps": [steps[0], step("thd", "Two", level=0.0, freq=40.0)]}),
        "a step turned off": lambda: c.set_recipe_steps(rid, [1])}
    for name, change in changes.items():
        runs, jobs = len(c.runs()), len(ctl.jobs)
        with pytest.raises(ClientError) as e:
            pytest.fail(f"{name}: {sent(change)}")
        assert (e.value.status, e.value.code, e.value.message) == (409, "plan_changed", words), name
        assert not c.hookup()["confirmed"] and ctl.hookup is None and len(c.runs()) == runs and len(ctl.jobs) == jobs, name
        assert "the sequence changed after its hookup was described" in c.log()[-1]["text"], name
    # nothing changed, or a test condition typed on the sheet: it runs
    c.set_recipe_steps(rid, [])
    j = sent(lambda: c.set(dac={"warmupMin": 20, "temperatureC": 23}))
    assert c.wait(j["id"])["state"] == "done"
    j = sent(lambda: None, only=[1])
    assert c.wait(j["id"])["state"] == "done"
    with pytest.raises(ClientError) as e:                           # the plan of another run than the one sent
        sent(lambda: None, plan=read(c, rid, only="1")["recipe"]["plan"])
    assert e.value.code == "plan_changed"
    # a caller that sends none is treated as before
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    c.save_preset("thd", "Mine", {"level": -31.0, "fft": 8192})
    assert c.run_recipe(rid, wait=True)["state"] == "done"
    with pytest.raises(ClientError) as e:
        c.run_recipe(rid, plan=5)
    assert e.value.code == "bad_request"


FLOW = """
  var H = %(hk)s, R = %(rid)s, sent = [], gets = [], hold = null, mode = %(mode)s, settle = async function () { for (var k = 0; k < 80; k++) await Promise.resolve(); };
  QA.settled = function () { return Promise.resolve(); };
  var answer = function () { var a = JSON.parse(JSON.stringify(H)); return a; };
  QA.get = function (p, q) {
    gets.push([p, q ? JSON.parse(JSON.stringify(q)) : null]);
    if (p === '/api/v1/hookup' && q) return mode === 'late' ? new Promise(function (r) { hold = function () { r(answer()); }; }) : Promise.resolve(answer());
    if (p === '/api/v1/hookup') return Promise.resolve(Object.assign(answer(), { recipe: undefined }));
    return Promise.resolve(Object.assign({}, QA.recipeOf(R), { before: H.recipe.before }));
  };
  QA.post = function (p, b) {
    sent.push([p, JSON.parse(JSON.stringify(b))]);
    if (p === '/api/v1/hookup/confirm') return Promise.resolve(Object.assign(answer(), { recipe: undefined, confirmed: true }));
    if (mode === 'changed' && sent.length === 2) return Promise.reject({ code: 'plan_changed', message: 'The sequence has changed since the hookup sheet was shown. Read the sheet again.', detail: {} });
    return Promise.resolve({});
  };
  var shown = function () { var h = QA.pages.sheet(); return { open: !!QA.S.ui.sheet, off: /data-act="hookup-confirm"[^>]*disabled/.test(h), line: (/seq-line"[^>]*>([^<]*)/.exec(h) || [])[1] || '' }; };
  var tick = function () { QA.S.ui.sheet.beforeOk = true; QA.S.ui.sheet.checks = QA.S.ui.sheet.checks.map(function () { return true; }); };
  await QA.actions['recipe-run']({ dataset: { id: R, steps: %(steps)s } }); await settle();
  tick(); var out = { first: shown() };
  if (hold) { await QA.actions['hookup-confirm'](); await settle(); out.early = sent.length; hold(); await settle(); out.then = shown(); }
  await QA.actions['hookup-confirm'](); await settle();
  out.end = shown(); out.sent = sent; out.gets = gets.filter(function (x) { return x[0] === '/api/v1/hookup' && x[1]; }).map(function (x) { return x[1]; }); out.toast = (QA.S.ui.toast || {}).text || '';
  done(out);"""


def test_run_on_the_card_reads_the_description_waits_for_it_and_sends_its_plan(app):  # noqa: F811
    """The Run button's own way, the hookup not confirmed: the sheet opens, asks about the run that it will send, holds Confirm
    and run until the answer is there, and sends the answer's plan with that run."""
    c, ctl, tmp = app
    c.new_project("Flow", dut="device", device="Amp", load=8, rated=50)
    rid = "amp-solid"
    cases = (({}, "", {}), ({"recipeEvery": {rid: "level"}}, "0,1", {"every": "level", "only": "0,1"}),
             ({"recipeEvery": {rid: ""}, "recipeLevel": {rid: {"level": "2.83v"}}}, "", {"every": "false"}))
    for ui, steps, asked in cases:
        pick = {"level": (ui.get("recipeLevel") or {}).get(rid, {}).get("level", "1w")}
        hk = c.hookup(recipe=rid, levels=pick, every=asked.get("every"), only=[int(x) for x in steps.split(",")] if steps else None)
        assert hk["recipe"]["blocked"] is None
        for mode in ("late", "at once", "changed"):
            ans = window_js_async(tmp, FLOW % {"hk": json.dumps(hk), "rid": json.dumps(rid), "mode": json.dumps(mode), "steps": json.dumps(steps)}, ctl.state(), c.schema(), ui)
            assert "thrown" not in ans, ans
            assert ans["first"]["open"] and ans["first"]["off"] is (mode == "late"), ans["first"]
            if mode == "late":
                assert ans["first"]["line"].startswith("Working out what this sequence plays.") and ans["early"] == 0
                assert ans["then"] == {"open": True, "off": False, "line": ""}
            assert ans["gets"][0] == dict({"recipe": rid, "levels": pick}, **asked), ans["gets"]
            assert ans["sent"][0][0] == "/api/v1/hookup/confirm" and ans["sent"][0][1]["key"] == hk["key"]
            body = dict({"levels": pick, "plan": hk["recipe"]["plan"]}, **({"every": asked["every"] if asked["every"] != "false" else False} if "every" in asked else {}),
                        **({"only": [0, 1]} if steps else {}))
            assert ans["sent"][1] == [f"/api/v1/recipes/{rid}/run", body]
            if mode == "changed":                                   # the sheet again, to be read, with why
                assert ans["end"]["open"] and ans["toast"] == "The sequence has changed since the hookup sheet was shown. Read the sheet again." and len(ans["gets"]) == 2
            else:
                assert not ans["end"]["open"] and len(ans["gets"]) == 1


@need_browser
def test_in_the_window_run_describes_confirms_and_plays_what_it_described(tmp_path, monkeypatch):
    """The whole way in a browser, on the simulated analyzer: Run, the sheet, its description held back and then there, the ticks,
    Confirm and run; what was played is what stood on the sheet. Then a sequence that this hookup does not let play."""
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c", trash=tmp_path / "t"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.connect()
        ctl.new_project("Browser", {"dut": "device", "device": "Amp", "load": 8})
        saw = Played(ctl, monkeypatch)
        steps = [step("thd", "DAC", DAC), step("noise", "Quiet"), step("thd", "Tone", level=-13.0)]
        rid = ctl.save_recipe({"name": "Seen", "session": {"dut": "device"}, "steps": steps})["id"]
        ctl.set_recipe_steps(rid, [0])
        ctl.set_view({"page": "recipes"})
        real, gate = ctl.hookup_for, []

        def slow(*a, **k):
            for _ in range(200):
                if gate:
                    break
                time.sleep(0.02)
            return real(*a, **k)
        monkeypatch.setattr(ctl, "hookup_for", slow)
        until = "var until = async function (f) { for (var i = 0; i < 200; i++) { if (f()) return; await new Promise(function (r) { setTimeout(r, 50); }); } throw new Error('waited for ' + f); };"
        see = ("var S = function () { var d = document.querySelector('#sheet:not(.hidden) .hookup-dialog'); return d ? { said: d.querySelector('p').textContent,"
               " line: (d.querySelector('.seq-line') || {}).textContent || '', off: d.querySelector('[data-act=hookup-confirm]').disabled } : null; };"
               " var press = function (q) { document.querySelector(q).click(); };"
               " var tick = function () { document.querySelectorAll('#sheet [data-act=hookup-check]').forEach(function (e) { if (!e.checked) e.click(); }); };")
        do = lambda js: {"eval": "(async function () { " + until + see + js + " })()"}      # noqa: E731
        run_it = "press('[data-act=recipe-run][data-id=\"%s\"]'); await until(S); tick(); await until(function () { return document.querySelectorAll('#sheet [data-act=hookup-check]:checked').length === QA.S.server.hookup.checks.length; });"
        with Browser(tmp_path / "b") as b:
            ready = "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('[data-act=recipe-run]'))"
            url = f"http://127.0.0.1:{srv.port}/"
            waits = b.run(url, 1280, 900, ready, [do(run_it % rid + " return S();")])[0]
            assert waits["off"] is True and waits["line"].startswith("Working out what this sequence plays."), waits
            gate.append(1)
            got = b.run(url, 1280, 900, ready, [
                do(run_it % rid + " await until(function () { return !S().off; }); var s = S(); press('#sheet [data-act=hookup-confirm]');"
                   " await until(function () { var j = QA.S.server.job; return j && j.state === 'done'; }); return s;"),
                do("await QA.post('/api/v1/hookup/revoke', {}); await QA.put('/api/v1/recipes/" + rid + "/steps', { off: [] });"
                   " await until(function () { return !QA.S.server.hookup.confirmed && !((QA.S.server.recipeOff || {})['" + rid + "'] || []).length; }); "
                   + run_it % rid + " await until(function () { return /^Step/.test(S().line); }); return S();")])
        said = got[0]["said"]
        assert "“Seen” runs 2 steps" in said and "Step 2 plays nothing: it listens. The first tone plays in step 3." in said and "DAC" not in said, said
        assert saw.by == {2: "nothing", 3: "analyzer"} and saw.most[3] == pytest.approx(-13.0, abs=0.2)
        assert got[1]["off"] is True and got[1]["line"].startswith("Step 1 plays through a DAC, but this project is set up for the analyzer’s outputs."), got[1]
        assert ctl.hookup is None and len(ctl.jobs) == 1
    finally:
        ctl.shutdown()
        srv.stop()


# -- the sheet, the run's own check and the editor, over every choice of steps -----------------------------------------------
TABLES = [
    ("own", [step("thd", "1", DAC), step("imd", "2"), step("noise", "3", AO), step("tvl", "4")], None),
    ("rounds", [step("thd", "1", level=TOKEN), step("imd", "2", FILES), step("noise", "3"), step("thd", "4", AO, level=TOKEN)], "level"),
    ("rests", [step("noise", "1", FILES), REST, step("thd", "3"), dict(step("thd", "4", AO), usesPrevious=True)], None),
]


def by_hand(steps, order, project):
    """What plays each step, worked out on paper: a step's own source, else the last one set by a step that ran, else the project's."""
    now, out = project, {}
    for r, i in order:
        now = ((steps[i]["settings"].get("dac") or {}).get("source")) or now
        m = steps[i]["meas"]
        out[(r, i)] = "dac" if now != AO else "nothing" if m == "noise" else "analyzer"
    return out


@pytest.mark.parametrize("project", [AO, DAC, FILES])
@pytest.mark.parametrize("name, steps, every", TABLES, ids=[t[0] for t in TABLES])
def test_the_sheet_the_run_s_check_and_the_editor_agree_for_every_choice_of_steps(app, project, name, steps, every):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Agree", dut="device", device="Amp", load=8)
    c.set(dac={"source": project})
    rid = c.save_recipe({"name": name, "steps": steps, **({"levels": LEVEL} if every else {})})["id"]
    clean = dict(RC.check(c.recipe(rid, raw=True), older=True), id=rid, kind="user")
    can = [k for k, st in enumerate(steps) if st["meas"] != "rest"]
    met = {k: set() for k in can}
    for n in range(len(can)):
        for off in itertools.combinations(can, n):
            off = sorted(set(off) | set(RC.dependents(clean["steps"], list(off))))
            on = [k for k in can if k not in off]
            if not on:
                continue
            c.set_recipe_steps(rid, off)
            got = read(c, rid, **({"every": every} if every else {}))["recipe"]
            said = {(x["round"], x["step"]): x["plays"] for x in got["steps"]}
            if every is None:
                order = [(0, k) for k in on]
            else:                                                   # the steps on the level in both rounds, the others in the first
                follows = [k for k in on if TOKEN in steps[k]["settings"][steps[k]["meas"]].values()]
                order = [(0, k) for k in on] + [(1, k) for k in follows]
            want = by_hand(steps, order, project)
            assert said == want and list(said) == order, (off, said)
            for (_, k), p in want.items():
                met[k].add("dac" if p == "dac" else "generator")
    for k in can:
        gen, digital = RC.may_play(clean["steps"], k, ctl.settings, RC.goes_round(clean))
        may = ({"generator"} if gen else set()) | ({"dac"} if digital else set())
        assert met[k] <= may and (every or met[k] == may), (k, met[k], may)


# what each step of a built-in sequence plays (a: the analyzer's outputs, d: a DAC, -: nothing) in an analyzer's project and in one set up for test
# files, and why its run can't be made there: written out from the sequences' own files, a rest left out, not from the function under test
BUILT_IN = {
    "amp-solid": ("-aaaaaaaaaa", " dac_source_set"),
    "amp-valve": ("-aaaaaaaaaaa", " dac_source_set"),
    "analyzer": ("-aaaa wrong_bench", " wrong_bench"),
    "dac-aes17": ("daaaa-aadddd dac_source_needed", "dddddddddddd"),
    "dac-dsd": ("da-aadad dac_source_needed", "dddddddd other_hookup"),
    "dac-posting": ("daddddd dac_source_needed", "ddddddd"),
    "dac-quick": ("da-a dac_source_needed", "dddd"),
    "headphone-sbaf": ("aaaaaaaaaaaaaaaa", " dac_source_set"),
    "headphone-solid": ("-aaaaaaa", " dac_source_set"),
    "headphone-valve": ("-aaaaaaaa", " dac_source_set"),
    "line-solid": ("-aaaaaaaa", " dac_source_set"),
    "line-valve": ("-aaaaaaaa", " dac_source_set"),
    "phono-solid": ("a-aaaa", " dac_source_set"),
    "phono-solid-mc": ("a-aaaa", " dac_source_set"),
    "phono-valve": ("a-aaaa", " dac_source_set"),
    "phono-valve-mc": ("a-aaaa", " dac_source_set"),
    "quick": ("aa-", " dac_source_set"),
}


def letters(c, rid):
    got = read(c, rid, every="false")["recipe"]
    return "".join({"analyzer": "a", "dac": "d", "nothing": "-"}[x["plays"]] for x in got["steps"]) + ("" if got["blocked"] is None else " " + got["blocked"]["code"])


@pytest.mark.parametrize("project", [AO, FILES])
def test_what_every_built_in_sequence_plays(app, project):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Built in", dut="device", device="Amp", load=8, rated=50)
    c.set(dac={"source": project})
    got = {r["id"]: letters(c, r["id"]) for r in canned.load()}
    assert got == {rid: x[0 if project == AO else 1] for rid, x in BUILT_IN.items()}, got


# -- the closing read's points: the whole of what the sheet says is in the plan, and the stops are the job's own --------------
HELD = {"name": "Held", "session": {"dut": "device"}, "before": "Warm the amplifier up for 20 minutes.", "steps": [
    dict(step("thd", "One"), ask="Set the volume to half.", onFail="stop", limit=-60.0), dict(REST, seconds=60), step("thd", "Two", level=-20.0)]}


def held(first=None, seconds=60, **top):
    one, rest, two = HELD["steps"]
    return dict(HELD, steps=[dict(one, **(first or {})), dict(rest, seconds=seconds), two], **top)


def test_the_instructions_the_rests_the_stopping_rules_and_the_analyzer_s_rate_are_in_the_plan(app):  # noqa: F811
    """What the sheet shows, and what the run reads that changes what plays: with any of it changed after the description was
    read, the run is refused; with it put back, the plan is the one it was."""
    c, ctl, _ = app
    c.new_project("Held", dut="device", device="Amp", load=8)
    c.set(analyzer={"rate": 48000})
    c.connect(demo=True)
    rid = older_sequence.put(ctl, HELD)
    first = read(c, rid)["recipe"]
    edit = lambda *a, **k: (lambda: older_sequence.put(ctl, held(*a, **k)))      # noqa: E731
    changes = {"what to do before it starts": edit(before="Warm the amplifier up for two hours."), "no such words": edit(before=""),
               "a rest made shorter": edit(seconds=5), "a step's instruction": edit({"ask": "Set the volume to a tenth."}),
               "a reading asked for": edit({"note": "The bias"}), "what a failed step does": edit({"onFail": "continue"}),
               "the limit it stops at": edit({"limit": -40.0}), "the analyzer's rate": lambda: c.set(analyzer={"rate": 96000})}
    missed = []
    for name, change in changes.items():
        plan = read(c, rid)["recipe"]["plan"]
        assert plan == first["plan"], name
        c.confirm_hookup(by=BY, key=c.hookup()["key"])
        change()
        if read(c, rid)["recipe"]["plan"] == plan:
            missed.append(name)
        else:
            with pytest.raises(ClientError) as e:
                c.run_recipe(rid, plan=plan)
            assert e.value.code == "plan_changed" and not c.hookup()["confirmed"] and not ctl.jobs, name
        older_sequence.put(ctl, HELD)
        c.set(analyzer={"rate": 48000})
    assert missed == []
    assert first["before"] == "Warm the amplifier up for 20 minutes."
    # the project's own limits, where a step stops at them and has none of its own; where no step stops, they change nothing
    for on_fail, moves in (("stop", True), ("continue", False)):
        older_sequence.put(ctl, held({"limit": None, "onFail": on_fail}))
        c.set(limits={"on": True, "thd": -80.0})
        plan = read(c, rid)["recipe"]["plan"]
        c.set(limits={"thd": -50.0})
        assert (read(c, rid)["recipe"]["plan"] != plan) is moves, on_fail
        plan = read(c, rid)["recipe"]["plan"]
        c.set(limits={"on": False})
        assert (read(c, rid)["recipe"]["plan"] != plan) is moves, on_fail


def test_words_for_before_it_starts_that_changed_are_shown_and_done_is_asked_again(app):  # noqa: F811
    """The sheet open with Done ticked, the words then changed: the sheet asks again, shows the new ones and takes no Done for
    the old."""
    c, ctl, tmp = app
    c.new_project("Held", dut="device", device="Amp", load=8)
    rid = older_sequence.put(ctl, HELD)
    old = read(c, rid)["recipe"]
    older_sequence.put(ctl, held(before="Warm the amplifier up for two hours."))
    new = read(c, rid)["recipe"]
    ans = window_js(tmp, """
      var r = QA.recipeOf(%s), hk = QA.S.server.hookup; QA.S.ui.pendingRecipe = r.id;
      QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: hk.checks.map(function () { return true; }), why: false, key: hk.key, before: 'Warm the amplifier up for 20 minutes.', beforeOk: true };
      var see = function (d) { QA.S.ui.seqPlan = { mark: QA.sequenceMark(r), data: d, err: null }; var h = QA.pages.sheet(); return [/20 minutes/.test(h), /two hours/.test(h), /data-act="before-check" checked/.test(h), /data-act="hookup-confirm"[^>]*disabled/.test(h)]; };
      var out = [see(%s), see(%s)]; QA.S.ui.sheet.beforeOk = true; out.push(see(%s)); out.push(see(%s)); return out;"""
                    % (json.dumps(rid), json.dumps(old), json.dumps(new), json.dumps(new), json.dumps(dict(new, before=""))), ctl.state(), c.schema(), {})
    assert ans[0] == [True, False, True, False]                     # as it was opened: Done, and ready
    assert ans[1] == [False, True, False, True]                     # the new words, Done not ticked, nothing to confirm with
    assert ans[2] == [False, True, True, False]                     # ticked for these
    assert ans[3] == [False, False, False, False]                   # none any more: nothing to tick


def test_a_switch_of_a_step_that_this_run_cannot_run_is_no_part_of_it(app):  # noqa: F811
    c, ctl, _ = app
    c.new_project("Switches", dut="device", device="Amp", load=8)
    c.connect(demo=True)
    yes_no = lambda label: {"label": label, "switch": True, "default": "yes", "choices": [      # noqa: E731
        {"id": "yes", "label": "Yes", "short": label + ": yes", "on": True}, {"id": "no", "label": "No", "short": label + ": no", "on": False}]}
    rid = seq(c, "Switches", [dict(step("thd", "One"), switch="one"), dict(step("thd", "Two", level=-20.0), switch="two"),
                              dict(step("imd", "Uses one"), usesPrevious=True, switch="three")],
              levels={"one": yes_no("First"), "two": yes_no("Second"), "three": yes_no("Third")})

    def got(only=None, **picks):
        x = read(c, rid, levels=picks, **({"only": only} if only else {}))["recipe"]
        return x["plan"], [v["level"] for v in x["levels"]]
    # step 2 alone, run again: the switch of step 1 is no part of it, nor said; its own is
    on, off = got("1", one="yes"), got("1", one="no")
    assert on == off and on[1] == ["two"], (on, off)
    # the same by the ticks: steps 2 and 3 turned off
    c.set_recipe_steps(rid, [1])
    assert c.recipe_steps(rid)["off"] == [1, 2]
    assert got(two="yes") == got(two="no") == got(three="no") and got()[1] == ["one"]
    assert "Second" not in sheet(app, rid) and "First: yes" in sheet(app, rid)
    c.set_recipe_steps(rid, [])
    # a step that uses one whose switch is off can't run either, whatever its own switch says
    assert got(two="no", three="yes") == got(two="no", three="no") and got(two="no")[1] == ["one", "two"]
    assert got(two="yes", three="yes")[0] != got(two="yes", three="no")[0]
    # and the run described with one pick, sent with the other, is the same run
    plan = got("1", one="yes")[0]
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    assert c.run_recipe(rid, levels={"one": "no"}, only=[1], plan=plan, wait=True)["state"] == "done"


def bench_stops(c, ctl, rid, **kw):
    """The loads and the wiring that a run stops to ask for, in the order it asks: [(round, step, ohms or "wiring")]."""
    c.confirm_hookup(by=BY, key=c.hookup()["key"])
    j, out = c.run_recipe(rid, wait=True, **kw), []
    while j["state"] == "waiting":
        p, at = j["prompt"], (ctl.job.pass_index + 1, j["progress"]["index"] + 1)
        if p.get("step") == "wiring":
            out.append(at + ("wiring",))
        elif p.get("measurement") == "zout" and p.get("to") is not None and p.get("step") is None:
            out.append(at + (float(p["to"]),))
        elif p.get("step") in ("load", "restore"):
            out.append(at + (float(p["load"]),))
        j = c.wait(c.continue_job(j["id"], by=BY, prompt=p["n"])["id"])
    assert j["state"] == "done", j
    return out


ZOUT = step("zout", "Zout", load2=4.0, pts="1", fft=8192, level=TOKEN)
FROM_GAIN = {"meas": "noise", "name": "Against the gain", "load": 4, "series": "last", "settings": {"noise": dict(QUICK["noise"], snrRef={"fromGain": {"mv": 5}})}}
LEFT = {"meas": "thd", "name": "Left", "settings": {"thd": dict(QUICK["thd"], level=TOKEN), "path": {"chan": "Left"}}}
BENCH = {
    # the rounds end with Output impedance's 4 Ω on: of the steps after them, the one into 4 Ω comes first
    "regrouped": (8, [step("thd", "Tone", level=TOKEN), ZOUT, dict(step("thd", "Into 8", level=-40.0), series="last"), dict(step("thd", "Into 4", level=-40.0), load=4, series="last")],
                  "The run stops at step 2 in round 1 for a second load of 4 Ω, before step 1 in round 2 for the 8 Ω load to be put back, at step 2 in round 2 for a second load of 4 Ω, "
                  "before step 4 for a load of 4 Ω and before step 3 for a load of 8 Ω."),
    # the same, where the step into 4 Ω needs what the one before it measures: as planned
    "as planned": (8, [step("tvl", "Sweep", **{"from": TOKEN, "to": -10.0, "step": 10.0}), ZOUT, dict(step("thd", "Into 8", level=-40.0), series="last"), FROM_GAIN],
                   "The run stops at step 2 in round 1 for a second load of 4 Ω, before step 1 in round 2 for the 8 Ω load to be put back, at step 2 in round 2 for a second load of 4 Ω, "
                   "before step 3 for the 8 Ω load to be put back and before step 4 for a load of 4 Ω."),
    "none on the Project page": (0, [step("thd", "Tone", level=TOKEN), dict(step("thd", "Into 4", level=TOKEN), load=4)],
                                 "The run stops before step 2 in round 1 for a load of 4 Ω, before step 1 in round 2 for the load to be taken off and before step 2 in round 2 for a load of 4 Ω."),
    "the wiring": (8, [step("thd", "Both", level=TOKEN), LEFT],
                   "The run stops before step 2 in round 1, step 1 in round 2 and step 2 in round 2 for you to change the wiring."),
}


@pytest.mark.parametrize("name", BENCH)
def test_the_stops_at_the_bench_are_the_job_s_own_each_in_its_order(app, name):  # noqa: F811
    c, ctl, _ = app
    load, steps, words = BENCH[name]
    c.new_project("Bench", dut="device", device="Amp", load=load)
    c.connect(demo=True)
    rid = seq(c, "Bench", steps, levels=LEVEL)
    said = sheet(app, rid, ui={"recipeEvery": {rid: "level"}}, every="level")
    told = []
    for x in read(c, rid, every="level")["recipe"]["steps"]:
        at = (x["round"] + 1, x["step"] + 1)
        told += [at + (y,) for y in (x["putBack"], "wiring" if x["rewired"] else None, x["load"], (x["load2"] or {}).get("ohms")) if y is not None]
    asked = bench_stops(c, ctl, rid, every="level")
    assert asked and told == asked, (told, asked)
    assert words in said, said


def cross(name="Cross", source=AO, **more):
    st = step("noise", name, source, avg=2, avgType="Cross-correlation")
    return dict(st, **more)


def test_a_step_that_listens_and_stops_at_the_bench_on_another_hookup_is_not_offered(app, played, one_part):  # noqa: F811
    """A DAC project, a Noise & hum step on the analyzer's outputs that is cross-correlated: it plays nothing, its set-up ends
    the DAC's hookup, and Continue at its splitter instruction finds none. The run ends there, so the sheet says so. The
    same step without a stop runs, and so does one whose own instruction comes before its set-up."""
    c, ctl, _ = app
    dac_project(c, ctl)
    own = " runs with Signal source set to Generator and stops for you at the bench, but this project is set up for a DAC. "
    alone = "Set Signal source to Generator on " + PAGE + " first."
    quiet = step("noise", "Quiet", AO)
    cases = (
        ([cross()], 1, "Step 1" + own + alone),
        ([quiet, dict(step("noise", "Asks", AO), ask="Short the inputs.")], 2, "Step 2" + own + alone),
        ([quiet, dict(step("noise", "Asks", AO), note="The bias")], 2, "Step 2" + own + alone),
        ([quiet, dict(step("noise", "Load", AO), load=4)], 2, "Step 2" + own + alone),
        ([step("noise", "Codes"), cross()], 2, "Step 2" + own + "One run can’t use both. Turn off step 2. Or turn off step 1, and set "
         "Signal source to Generator on " + PAGE + "."),
        ([quiet, dict(quiet, name="Again")], None, ""),
        ([dict(quiet, ask="Short the inputs.", note="The bias"), quiet], None, ""))
    for k, (steps, at, line) in enumerate(cases):
        c.set(noise={"avgType": "Power"}, dac={"source": DAC})      # (a run that ends there leaves its step's settings)
        rid = seq(c, f"Listens {k}", steps)
        got = drawn(app, rid)
        end, why, kept = stopped(c, ctl, rid)
        # what the run does, first: it ends at that step's Continue, or goes through
        assert (end, kept) == (("done", len(steps)) if at is None else ("failed", at - 1)), (k, end, why, kept)
        assert at is None or "nothing more was played" in why, (k, why)
        assert (got["line"], got["ready"]) == (line, at is None), (k, got)


def test_the_step_that_ends_the_confirmation_part_way_is_named_and_not_the_one_held_up(app, played, one_part):  # noqa: F811
    """A DAC's step, one that listens with Signal source set to Generator, a DAC's step: the project's settings match step 3, and it
    is step 2 that ends the DAC's confirmation. The line names step 2 and says what to do about it; either way lets the run go
    through."""
    c, ctl, _ = app
    dac_project(c, ctl)
    codes, quiet = step("noise", "Codes", DAC), step("noise", "Quiet", AO)
    rid = seq(c, "Part-way", [codes, quiet, dict(codes, name="Again")])
    got = drawn(app, rid)
    assert got["line"] == ("Step 2 runs with Signal source set to Generator, but this project is set up for a DAC. The hookup confirmation ends at step 2, "
                           "so step 3 can’t play through the DAC. Turn off step 2, or set Signal source to Audio device in it."), got
    assert not got["ready"] and read(c, rid)["recipe"]["blocked"]["step"] == 1
    end, why, kept = stopped(c, ctl, rid)
    assert (end, kept) == ("failed", 2) and why.startswith("The DAC hookup was withdrawn or changed ") and played.by == {1: "dac", 2: "nothing"}, (end, why, kept)
    c.set(dac={"source": DAC})
    assert drawn(app, rid, off=[1])["ready"] and run(c, rid)["state"] == "done"
    mended = seq(c, "Mended", [codes, step("noise", "Quiet", DAC), codes])
    assert drawn(app, mended)["ready"] and run(c, mended)["state"] == "done"
    # every step of the kind, in one line
    two_of_them = seq(c, "Two of them", [codes, quiet, codes, quiet, codes])
    assert drawn(app, two_of_them)["line"] == (
        "Steps 2 and 4 run with Signal source set to Generator, but this project is set up for a DAC. The hookup confirmation ends at step 2, "
        "so step 3 can’t play through the DAC. Turn off steps 2 and 4, or set Signal source to Audio device in them.")
    assert drawn(app, two_of_them, off=[1, 3])["ready"]
    # a step that itself plays from the analyzer's outputs is still the one named
    own = seq(c, "Own", [codes, quiet, step("thd", "Tone", AO)])
    assert drawn(app, own)["line"].startswith("Step 3 plays from the analyzer’s outputs, but this project is set up for a DAC. ")


def test_the_same_where_the_step_takes_no_dac_and_where_the_one_held_up_plays_otherwise_in_another_round(app, one_part):  # noqa: F811
    c, ctl, _ = app
    dac_project(c, ctl)
    # switching transients are never read through a DAC: turning the step off is the one way
    clicks = {"meas": "pop", "name": "Clicks", "settings": {"pop": {"duration": 2.0}, "dac": {"source": AO}}}
    assert drawn(app, seq(c, "Clicks", [step("noise", "Codes", DAC), clicks, step("noise", "Codes", DAC)]))["line"] == (
        "Step 2 runs with Signal source set to Generator, but this project is set up for a DAC. The hookup confirmation ends at step 2, "
        "so step 3 can’t play through the DAC. Turn off step 2.")
    # a run at every level: step 1 plays through the DAC in round 1, and in round 2 step 2 has left Generator set for it
    rounds = seq(c, "Rounds", [step("thd", "One", level=TOKEN), step("noise", "Quiet", AO)], levels=LEVEL)
    assert plays(c, rounds, every="level") == {(1, 1): "dac", (1, 2): "nothing", (2, 1): "analyzer"}
    assert read(c, rounds, every="level")["recipe"]["blocked"] == {"step": 1, "code": "other_hookup", "words": (
        "Step 2 runs with Signal source set to Generator, but this project is set up for a DAC. The hookup confirmation ends at step 2, "
        "so step 1 can’t play in round 2. Turn off step 2, or set Signal source to Audio device in it.")}


def clicks(source=None, **dac):
    """Switching transients: it only listens, so a DAC's hookup allows it, with no Signal source of its own as with the DAC's."""
    own = dict(dac, **({"source": source} if source else {}))
    return {"meas": "pop", "name": "Clicks", "settings": {"pop": {"duration": 2.0}, **({"dac": own} if own else {})}}


def test_a_step_that_listens_with_the_dac_s_own_source_is_not_blamed(app, played, one_part):  # noqa: F811
    """Switching transients with no Signal source of its own, Noise & hum on Generator, Noise & hum through the DAC: step 1 takes the
    DAC's, and the confirmation ends at step 2. Either way that the line says lets the run go through."""
    c, ctl, _ = app
    dac_project(c, ctl)
    quiet, codes = step("noise", "Quiet", AO), step("noise", "Codes", DAC)
    rid = seq(c, "Clicks first", [clicks(), quiet, codes])
    assert read(c, rid)["recipe"]["blocked"] == {"step": 1, "code": "other_hookup", "words": (
        "Step 2 runs with Signal source set to Generator, but this project is set up for a DAC. The hookup confirmation ends at step 2, "
        "so step 3 can’t play through the DAC. Turn off step 2, or set Signal source to Audio device in it.")}
    end, why, kept = stopped(c, ctl, rid)
    assert (end, kept) == ("failed", 2) and why.startswith("The DAC hookup was withdrawn or changed ") and played.by == {1: "nothing", 2: "nothing"}, (end, why, kept)
    c.set(dac={"source": DAC})
    assert drawn(app, rid, off=[1])["ready"] and run(c, rid)["state"] == "done"
    mended = seq(c, "Mended", [clicks(), codes, codes])
    assert drawn(app, mended)["ready"] and run(c, mended)["state"] == "done"


LISTENS = " runs with Signal source set to Generator, but this project is set up for a DAC. The hookup confirmation ends at step "
TONE = lambda source=None: step("thd", "Tone", source, level=TOKEN)      # noqa: E731
# a project's Signal source, a sequence, whether it is run at every level, the step that is named, the line, and the ways that it
# offers: (the steps turned off, the project's Signal source)
NAMED = {
    "clicks, a tone, noise on Generator": (DAC, [clicks(), TONE(), step("noise", "Quiet", AO)], True, 3,
        "Step 3" + LISTENS + "3, so step 2 can’t play in round 2. Turn off step 3, or set Signal source to Audio device in it.", [([2], DAC)]),
    "a step that takes Generator from the one before": (DAC, [step("noise", "Codes", DAC), step("noise", "Quiet", AO), step("noise", "Takes it"), step("noise", "Codes", DAC)], False, 2,
        "Step 2" + LISTENS + "2, so step 4 can’t play through the DAC. Turn off step 2, or set Signal source to Audio device in it.", [([1], DAC)]),
    "a tone that takes Generator from the one before": (DAC, [TONE(), clicks(AO), TONE()], True, 2,
        "Step 2" + LISTENS + "2, so step 3 can’t play in round 1. Turn off step 2.", [([1], DAC)]),
    "one tone sets Generator": (DAC, [TONE(), TONE(AO)], True, 2,
        "Step 2 plays from the analyzer’s outputs, but this project is set up for a DAC. One run can’t use both. Turn off step 2, or set "
        "Signal source to Generator on " + PAGE + ".", [([1], DAC), ([], AO)]),
    "one tone sets the DAC, one Generator": (DAC, [TONE(), TONE(DAC), TONE(AO)], True, 3,
        "Step 3 plays from the analyzer’s outputs, but this project is set up for a DAC. One run can’t use both. Turn off step 3. Or turn off step 2, "
        "and set Signal source to Generator on " + PAGE + ".", [([2], DAC), ([1], AO)]),
    "one tone sets a DAC": (AO, [TONE(), TONE(DAC)], True, 2,
        "Step 2 plays through a DAC, but this project is set up for the analyzer’s outputs. One run can’t use both. Turn off step 2, or set "
        "Signal source to Audio device on " + PAGE + ".", [([1], AO), ([], DAC)]),
    "clicks set a DAC": (AO, [TONE(), clicks(DAC)], True, 2,
        "Step 2 runs with Signal source set to Audio device, but this project is set up for the analyzer’s outputs. The hookup confirmation ends at "
        "step 2, so step 1 can’t play through the DAC in round 2. Turn off step 2.", [([1], AO)]),
    "clicks set another DAC": (DAC, [step("noise", "Codes", DAC), clicks(FILES), step("noise", "Codes", DAC)], False, 2,
        "Step 2 runs with Signal source set to File playback, but the project’s is set to Audio device. The hookup confirmation ends at step 2, so step 3 "
        "can’t play through the DAC. Turn off step 2.", [([1], DAC)]),
    "clicks set another output": (DAC, [step("noise", "Codes"), clicks(output="Balanced"), dict(step("noise", "Codes"), settings={"noise": QUICK["noise"], "dac": {"output": "Unbalanced"}})], False, 2,
        "Step 2 needs a different hookup (the DAC's output, from Unbalanced to Balanced). The hookup confirmation ends at step 2, so step 3 can’t play "
        "through the DAC. Turn off step 2.", [([1], DAC)]),
}


@pytest.mark.parametrize("name", NAMED)
def test_the_line_names_the_step_that_ends_the_confirmation_and_every_way_it_offers_works(app, name):  # noqa: F811
    c, ctl, _ = app
    source, steps, every, at, line, ways = NAMED[name]
    c.new_project("Named", dut="device", device="Amp", load=8)
    c.set(dac={"source": source, "device": SHARP})
    rid = seq(c, "Named", steps, **({"levels": LEVEL} if every else {}))
    query = {"every": "level"} if every else {}
    assert read(c, rid, **query)["recipe"]["blocked"] == {"step": at - 1, "code": "other_hookup", "words": line}
    for off, project in ways:
        c.set(dac={"source": project})
        c.set_recipe_steps(rid, off)
        assert read(c, rid, **query)["recipe"]["blocked"] is None, (off, project)


def test_run_opens_the_sheet_with_the_words_that_the_description_carries(app):  # noqa: F811
    """The words for before it starts, as the window has them when Run opens the sheet and as the description brings them: the same for
    every built-in sequence, so Done is never cleared where nothing about them changed."""
    c, ctl, _ = app
    c.new_project("Words", dut="device", device="Amp", load=8, rated=50)
    has = {r["id"]: r.get("before") or "" for r in ctl.state()["recipes"] if r["kind"] == "builtin"}
    assert len(has) == len(BUILT_IN) and sum(map(bool, has.values())) >= 10
    assert {rid: read(c, rid)["recipe"]["before"] for rid in has} == has


# -- the sheet and the window's queue of settings changes (QA.pressed, QA.settled) ------------------------------------------------
# The window's requests as they go out, and held at the wire where `hold` says so, each let go or refused by hand
WIRE = r"""const real = window.fetch, log = [], held = []; let hold = /^$/;
  window.fetch = (u, o) => {
    const line = ((o && o.method) || 'GET') + ' ' + u.replace('/api/v1/', '').replace(/\?.*/, '?');
    if (/^(PATCH settings|GET hookup\?|POST (settings\/undo|hookup\/confirm|recipes\/.*\/run|run|outputs\/off))$/.test(line)) log.push(line.replace(/recipes\/.*\/run/, 'recipes/run'));
    if (!hold.test(line)) return real(u, o);
    return new Promise((a, z) => held.push({ go: () => real(u, o).then(a, z), no: (m) => a(new Response(JSON.stringify({ error: { code: 'refused', message: m } }), { status: 400, headers: { 'Content-Type': 'application/json' } })) }));
  };
  const tick = (ms) => new Promise((r) => setTimeout(r, ms || 60)), until = async (f) => { for (let i = 0; i < 200; i++) { if (f()) return; await tick(50); } throw new Error('waited for ' + f); };
  const S = () => { const d = document.querySelector('#sheet:not(.hidden) .hookup-dialog'); return d ? { line: (d.querySelector('.seq-line') || {}).textContent || '', off: d.querySelector('[data-act=hookup-confirm]').disabled,
    ticks: Array.from(d.querySelectorAll('[data-act=hookup-check]')).every((e) => e.checked) } : null; };
  const press = (q) => document.querySelector(q).click(), run = () => press('[data-act=recipe-run][data-id="RID"]'), confirm = () => press('#sheet [data-act=hookup-confirm]');
  const ready = async () => { await until(S); document.querySelectorAll('#sheet [data-act=hookup-check]').forEach((e) => { if (!e.checked) e.click(); }); await until(() => S().ticks && !S().off); log.length = 0; said(); };
  const said = () => QA.toastLog.splice(0).map((x) => x.text || x), jobs = () => (QA.S.server.job ? QA.S.server.job.id + ' ' + QA.S.server.job.state : ''), ends = () => until(() => /done$/.test(jobs())), rate = (r) => { QA.set('analyzer', 'rate', r); }, plan = () => QA.S.ui.seqPlan && QA.S.ui.seqPlan.data && QA.S.ui.seqPlan.data.plan, out = {};
  await QA.put('/api/v1/view', { page: 'recipes' }); await until(() => document.querySelector('[data-act=recipe-run][data-id="RID"]'));
  """


@pytest.fixture
def window(tmp_path):
    """A sequence of two tones on the simulated analyzer, in the window: (the controller, its id, drive(js) -> what it returned)."""
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c", trash=tmp_path / "t"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.connect()
        ctl.new_project("Queue", {"dut": "device", "device": "Amp", "load": 8})
        rid = ctl.save_recipe({"name": "Queue", "session": {"dut": "device"}, "steps": [step("thd", "One", level=-13.0), step("thd", "Two", level=-20.0)]})["id"]
        ctl.set_view({"page": "recipes"})
        with Browser(tmp_path / "b") as b:
            seen = "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('[data-act=recipe-run]'))"
            yield ctl, rid, lambda js: b.run(f"http://127.0.0.1:{srv.port}/", 1280, 900, seen, [{"eval": "(async () => { " + WIRE.replace("RID", rid) + js + " return out; })()"}])[0]
    finally:
        ctl.shutdown()
        srv.stop()


NOT_STARTED = "The sequence was not started because "
CHANGE, UNDO, CONFIRM, RUN = "PATCH settings", "POST settings/undo", "POST hookup/confirm", "POST recipes/run"


@need_browser
def test_a_change_on_its_way_is_waited_for_and_the_sheet_then_describes_what_it_left(window):
    """A setting changed and Confirm and run pressed before the app has answered: nothing is confirmed or sent until it has, the sheet
    then reads the description for the settings as they now are, and that one is what is confirmed and run. An Undo the same."""
    ctl, rid, drive = window
    got = drive("""
      run(); await ready(); out.was = plan();
      for (const [k, change] of [['set', () => rate(96000)], ['undo', () => { QA.post('/api/v1/settings/undo', {}).then(QA.takeSettings); }]]) {
        hold = /^(PATCH settings|POST settings)/; change(); confirm(); await tick(300); const x = { waits: log.slice(), off: S().off };
        hold = /^$/; held.shift().go(); await until(() => log.indexOf('GET hookup?') >= 0); await tick(300);
        x.after = log.filter((l) => l !== 'GET hookup?'); x.open = !!S(); x.rate = QA.settings().analyzer.rate; await ready(); x.plan = plan(); out[k] = x;
      }
      confirm(); await ends(); out.sent = log.slice();""")
    here = {48000: ctl.hookup_for(rid)["recipe"]["plan"]}
    assert got["set"] == {"waits": [CHANGE], "off": True, "after": [CHANGE], "open": True, "rate": 96000, "plan": got["set"]["plan"]} and got["set"]["plan"] != got["was"], got
    assert got["undo"] == {"waits": [UNDO], "off": True, "after": [UNDO], "open": True, "rate": 48000, "plan": got["was"]} and got["was"] == here[48000], got
    assert got["sent"] == [CONFIRM, RUN] and len(ctl.jobs) == 1, got


@need_browser
def test_a_change_that_fails_or_is_never_answered_starts_nothing_and_the_sheet_says_why(window):
    """Refused, or not answered in the queue's time, with Confirm and run pressed behind it: nothing is confirmed and nothing sent, the
    sheet stays with its ticks, says why and offers Retry, and after that it can be confirmed and run, also with the change still
    unanswered."""
    ctl, rid, drive = window
    got = drive("""
      try {
        run(); await ready(); hold = /^PATCH settings/; rate(96000); confirm(); await tick(); held.shift().no('analyzer.rate: not now'); await tick(200);
        out.refused = [log.slice(), S(), said().pop()]; press('#sheet [data-act=sequence-again]'); await until(() => !S().off); out.again = S();
        log.length = 0; QA.TURN_MS = 300; rate(96000); confirm(); await tick(100); out.waits = [log.slice(), S().off]; await tick(500);
        out.silent = [log.slice(), S(), said().pop()]; press('#sheet [data-act=sequence-again]'); await until(() => !S().off); log.length = 0; confirm(); await ends(); out.sent = log.slice(); out.held = held.length;
      } finally { QA.TURN_MS = 30000; }""")
    refused = NOT_STARTED + "an earlier settings change failed. Analyzer sample rate: not now."
    silent = NOT_STARTED + "the app did not answer an earlier settings change within 0.3 s. Check the settings, then try again."
    assert got["refused"] == [[CHANGE], {"line": refused + " Retry", "off": True, "ticks": True}, refused], got["refused"]
    assert got["again"] == {"line": "", "off": False, "ticks": True}
    assert got["waits"] == [[CHANGE], True] and got["silent"] == [[CHANGE], {"line": silent + " Retry", "off": True, "ticks": True}, silent], got["silent"]
    assert got["sent"] == [CONFIRM, RUN] and got["held"] == 1 and len(ctl.jobs) == 1, got


@need_browser
def test_a_stop_while_the_sheet_s_run_waits_starts_nothing(window):
    """Stop while Confirm and run waits for a change, while the confirmation is on its way, while the run itself waits its turn, and while
    Run still reads the hookup: the run never goes, and nothing is said."""
    ctl, rid, drive = window
    got = drive("""
      const stop = () => QA.actions['outputs-off'](), end = async (k) => { hold = /^$/; held.splice(0).forEach((h) => h.go()); await tick(400); out[k] = [log.filter((l) => l !== 'GET hookup?'), !!S(), said()]; if (S()) press('#sheet [data-act=hookup-cancel]'); await QA.post('/api/v1/hookup/revoke', {}); await until(() => !QA.S.server.hookup.confirmed && !S()); };
      run(); await ready(); hold = /^PATCH settings/; rate(96000); confirm(); await tick(); stop(); await tick(); await end('change');
      run(); await ready(); hold = /confirm$/; confirm(); await tick(); stop(); await tick(); await end('confirmation');
      run(); await ready(); hold = /^(PATCH settings|POST hookup.confirm)/; confirm(); await tick(); rate(48000); await tick(); held.shift().go(); await tick(200); stop(); await tick(); await end('run');
      log.length = 0; hold = /^GET hookup$/; run(); await tick(); stop(); await tick(); await end('reading');""")
    off = "POST outputs/off"
    assert got["change"] == [[CHANGE, off], False, []], got["change"]
    assert got["confirmation"] == [[CONFIRM, off], False, []], got["confirmation"]
    assert got["run"] == [[CONFIRM, CHANGE, off], False, []], got["run"]
    assert got["reading"] == [[off], False, []], got["reading"]
    assert not ctl.jobs


@need_browser
def test_a_description_that_is_not_answered_and_a_change_that_fails_while_run_reads(window):
    """The request for the description takes no turn: with a change held it is still asked and answered. One that is never answered
    leaves the sheet, after the queue's time, with why and Retry, and its answer is still taken if it comes. A change made before
    Run that fails while Run reads the hookup: no sheet opens, and the line at the foot says why."""
    ctl, rid, drive = window
    got = drive("""
      try {
        hold = /^PATCH settings/; rate(96000); run(); await ready(); out.beside = [held.length, S()]; held.shift().go(); hold = /^$/; await tick(300); await ready();
        press('#sheet [data-act=hookup-cancel]'); await until(() => !S());
        QA.TURN_MS = 300; hold = /^GET hookup\\?/; run(); await until(S); await tick(100); out.asked = S().line; await tick(500); out.silent = S();
        held.shift().go(); await until(() => !S().line); out.late = S().line; press('#sheet [data-act=hookup-cancel]'); await until(() => !S());
        QA.S.ui.seqPlan = null; run(); await until(S); await tick(500); hold = /^$/; press('#sheet [data-act=sequence-again]'); await until(() => !S().line); out.retried = S().line; press('#sheet [data-act=hookup-cancel]'); await until(() => !S());
        QA.TURN_MS = 30000; held.length = 0; hold = /^(PATCH settings|GET hookup$)/; rate(48000); run(); await tick(); said(); held[0].no('analyzer.rate: not now'); await tick(); held[1].go(); hold = /^$/; await tick(300); out.quick = [!!S(), said().pop()];
      } finally { QA.TURN_MS = 30000; }""")
    assert got["beside"] == [1, {"line": "", "off": False, "ticks": True}], got
    assert got["asked"] == "Working out what this sequence plays. You can confirm the hookup when the description appears."
    assert got["silent"]["line"] == "Couldn’t work out what this sequence plays. The app did not answer within 0.3 s. Retry" and got["silent"]["off"] is True, got
    assert got["late"] == got["retried"] == "", got
    assert got["quick"] == [False, NOT_STARTED + "an earlier settings change failed. Analyzer sample rate: not now."], got["quick"]
    assert not ctl.jobs


@need_browser
def test_a_measurement_s_own_sheet_starts_nothing_behind_a_change_that_failed(window):
    ctl, rid, drive = window
    got = drive("""
      await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.actions.single(); await ready(); hold = /^PATCH settings/; rate(96000); confirm(); await tick();
      held.shift().no('analyzer.rate: not now'); await tick(300); hold = /^$/; out.refused = [log.slice(), S(), said().pop()]; log.length = 0; confirm(); await ends(); out.sent = log.slice();""")
    why = "The run was not started because an earlier settings change failed. Analyzer sample rate: not now."
    assert got["refused"] == [[CHANGE], {"line": why, "off": False, "ticks": True}, why], got
    assert got["sent"] == [CONFIRM, "POST run"], got


@need_browser
def test_the_sheet_that_asks_only_what_comes_first_says_why_it_did_not_start(window):
    """The hookup confirmed already, a sequence with words for before it starts: its sheet has no description to give way, and says why
    over its button."""
    ctl, _, drive = window
    rid = ctl.save_recipe({"name": "Warm", "session": {"dut": "device"}, "before": "Warm the amplifier up.", "steps": [step("thd", "One", level=-20.0)]})["id"]
    hk = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(hk["checks"]), BY, hk["key"])
    got = drive("""
      await until(() => QA.S.server.hookup.confirmed); QA.actions['recipe-run']({ dataset: { id: 'WARM' } }); await until(S); press('#sheet [data-act=before-check]'); await until(() => !S().off); log.length = 0; said();
      hold = /^PATCH settings/; rate(96000); confirm(); await tick(); held.shift().no('analyzer.rate: not now'); await tick(300); hold = /^$/; out.refused = [log.slice(), S(), said().pop()]; log.length = 0; confirm(); await ends(); out.sent = log.slice();""".replace("WARM", rid))
    why = NOT_STARTED + "an earlier settings change failed. Analyzer sample rate: not now."
    assert got["refused"] == [[CHANGE], {"line": why, "off": False, "ticks": True}, why], got
    assert got["sent"] == [RUN], got


@need_browser
def test_check_hookup_s_own_confirm_confirms_nothing_behind_a_change_that_was_not_made(window):
    """The sheet opened with Check hookup, two changes under way as Confirm is pressed: the first is not answered in the queue's time, or
    refused, while the second is still on its way. Nothing is confirmed, the sheet stays with its ticks and says why, and Confirm
    pressed again, with nothing more under way, confirms."""
    ctl, rid, drive = window
    got = drive("""
      const check = async () => { if (S()) press('#sheet [data-act=hookup-cancel]'); await until(() => !S()); await QA.post('/api/v1/hookup/revoke', {}); await until(() => !QA.S.server.hookup.confirmed); QA.actions.check(); await ready(); }, asked = () => log.filter((l) => l !== 'GET hookup?');
      const held2 = async () => { hold = /^PATCH settings/; rate(96000); QA.set('thd', 'level', -30); confirm(); };
      try {
        await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd');
        await check(); QA.TURN_MS = 400; await held2(); await tick(200); out.waits = [asked(), S().off]; await until(() => held.length === 2); await tick(100);
        out.silent = [asked(), S(), said().pop(), QA.S.server.hookup.confirmed]; hold = /^$/; held.splice(0).forEach((h) => h.go()); await tick(300); await QA.settled(); QA.TURN_MS = 30000;
        await check(); await held2(); await tick(); held.shift().no('analyzer.rate: not now'); await until(() => held.length === 1); await tick(100);
        out.refused = [asked(), S(), said().pop(), QA.S.server.hookup.confirmed]; hold = /^$/; held.shift().go(); await QA.settled(); if (!S()) return out;
        await ready(); confirm(); await until(() => !S()); out.again = [asked(), said().pop(), QA.S.server.hookup.confirmed];
      } finally { QA.TURN_MS = 30000; }""")
    cause = "The hookup was not confirmed because "
    silent = cause + "the app did not answer an earlier settings change within 0.4 s. Check the settings, then try again."
    refused = cause + "an earlier settings change failed. Analyzer sample rate: not now."
    assert got["waits"] == [[CHANGE], True], got
    assert got["silent"] == [[CHANGE, CHANGE], {"line": silent, "off": False, "ticks": True}, silent, False], got["silent"]
    assert got["refused"] == [[CHANGE, CHANGE], {"line": refused, "off": False, "ticks": True}, refused, False], got["refused"]
    assert got["again"] == [[CONFIRM], "Hookup confirmed. Run goes straight ahead until the bench changes.", True], got["again"]
    assert not ctl.jobs


# -- the Python client and the command line -----------------------------------------------------------------------------------
def test_the_client_and_the_command_line_read_the_description(app, capsys, monkeypatch):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Client", dut="device", device="Amp", load=8, rated=50)
    rid = seq(c, "Levels", [step("thd", "One", level=TOKEN), step("noise", "Two")], levels=LEVEL)
    got = c.hookup(recipe=rid, levels={"level": "b"}, every=False, only=[0])
    assert c.hookup_read == got["key"] and [(x["step"], x["neverAboveDbv"]) for x in got["recipe"]["steps"]] == [(0, -20.0)]
    assert c.hookup(recipe=rid, every=True)["recipe"]["rounds"] == 2
    with pytest.raises(ClientError) as e:
        c.hookup(recipe=rid, only=[])
    assert e.value.code == "bad_query"
    assert "recipe" not in c.hookup()

    monkeypatch.setattr(Client.__init__, "__defaults__", (None, None, tmp / "api.json", 30.0))
    capsys.readouterr()

    def cli(*args):
        assert CLI.main(list(args)) == 0
        return json.loads(capsys.readouterr().out)
    out = cli("hookup", "--recipe", rid, "--level", "level=b")
    assert out["recipe"]["steps"][0]["neverAboveDbv"] == -20.0 and out["recipe"]["plan"] and out["key"] == got["key"]
    assert "recipe" not in cli("hookup")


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
