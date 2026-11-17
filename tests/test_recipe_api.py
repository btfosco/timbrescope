"""Recipes over the API: saving when a name is taken (refuse, replace, rename), a recipe read and sent back keeping its
levels, copies, the check the creator leans on, import and export, a step at the app's defaults, running at a chosen
level, and what a project's kind may be. The levels are a recipe of the test's own, saved here (the built-in recipes'
levels are tested with their files)."""
import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from app import canned  # noqa: E402
from app import recipes as RC  # noqa: E402
from app import settings as ST  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import ApiError, Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from qa403.fake import FakeAnalyzer  # noqa: E402

LEVELS = {"level": {"label": "Measurement level", "default": "1w", "custom": "W", "choices": [
              {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
              {"id": "2.83v", "label": "2.83 V (1 W into 8 Ω)", "short": "2.83 V", "volts": 2.83},
              {"id": "third", "label": "A third of the rated power", "short": "a third of rated power", "rated": -4.7712}]},
          "level4": {"label": "Into 4 Ω", "default": "same-power", "choices": [
              {"id": "same-power", "label": "The same power as into 8 Ω", "short": "the same power", "same": "level", "keep": "W", "at": 8},
              {"id": "same-voltage", "label": "The same voltage as into 8 Ω", "short": "the same voltage", "same": "level", "keep": "V", "at": 8}]}}
MINE = {"name": "My valve amplifier", "device": "amp", "session": {"dut": "device"}, "levels": LEVELS,
        "about": "A valve power amplifier at {level} into 8 Ω, then {level4} into 4 Ω.", "needs": "An 8 Ω and a 4 Ω load.",
        "steps": [{"name": "Gain and distortion at {level}", "meas": "thd", "base": "defaults", "limit": -40, "ask": "Connect the amplifier.",
                   "note": "Mains volts", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
                  {"name": "Into 4 Ω at {level4}", "meas": "thd", "load": 4,
                   "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W", "param": "level4"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]}
BY = "the recipe API test, on the simulated analyzer"


@pytest.fixture
def app(tmp_path):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)   # noqa: E731
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=make)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def refused(fn, *a, **k):
    with pytest.raises(ClientError) as e:
        fn(*a, **k)
    return e.value


def stored(tmp_path, rid):
    return json.loads((tmp_path / "cfg" / "recipes" / f"{rid}.json").read_text())


def without_changed(d):
    return {k: v for k, v in d.items() if k != "changed"}


def through(ctl, job, answers=None):
    for _ in range(20):
        j = ctl.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            return j
        ctl.continue_job(j["id"], by=BY, answer=(answers or {}).get(j["prompt"].get("note")))
    raise AssertionError("the recipe never ended")


def device_project(c, ctl, name="Levels", **session):
    c.new_project(name)
    c.edit_project(**dict({"dut": "device", "device": "An amplifier", "load": 8.0}, **session))
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(by=BY)


# -- when a name is taken ---------------------------------------------------------------------------------------------------
def test_a_taken_name_is_refused_replaced_or_renamed_and_the_built_in_names_are_read_only(app):
    c, ctl, tmp = app
    first = c.save_recipe({"name": "My amp", "steps": [{"meas": "thd"}]}, if_exists="refuse")
    assert first["id"] == "my-amp" and first["kind"] == "user" and first["file"] == "my-amp.json"
    e = refused(c.save_recipe, {"name": "my amp ", "steps": [{"meas": "noise"}]}, if_exists="refuse")       # by name, whatever the case
    assert (e.status, e.code) == (409, "recipe_exists")
    assert {k: e.body[k] for k in ("id", "name", "file", "by")} == {"id": "my-amp", "name": "My amp", "file": "my-amp.json", "by": "name"}
    assert e.body["code"] == "recipe_exists" and "Change the name, or overwrite it" in e.body["message"]     # the extras beside code and message
    again = c.save_recipe({"name": "My amp", "steps": [{"meas": "noise"}]}, if_exists="replace")
    assert again["id"] == "my-amp" and [s["meas"] for s in again["steps"]] == ["noise"] and again["made"] == first["made"]
    assert c.save_recipe({"name": "My amp", "steps": [{"meas": "noise"}]})["id"] == "my-amp-2"                # rename: today's default
    renamed = c.save_recipe({"name": "Big amp", "steps": [{"meas": "thd"}]}, "my-amp")                      # PUT keeps the id and file
    assert renamed["id"] == "my-amp" and renamed["name"] == "Big amp" and stored(tmp, "my-amp")["name"] == "Big amp"
    c.delete_recipe("my-amp-2")
    e = refused(c.save_recipe, {"name": "My amp", "steps": [{"meas": "thd"}]}, if_exists="refuse")         # by id: the file it makes holds another
    assert e.body["by"] == "id" and e.body["id"] == "my-amp" and e.body["name"] == "Big amp"
    for mode in ("refuse", "replace"):                                                                       # a built-in recipe's name, or its id
        e = refused(c.save_recipe, {"name": "Line stage, solid-state", "steps": [{"meas": "thd"}]}, if_exists=mode)
        assert e.code == "builtin_recipe" and "read-only" in e.message and e.body["id"] == "line-solid"
        assert refused(c.save_recipe, {"name": "Quick", "steps": [{"meas": "thd"}]}, if_exists=mode).code == "builtin_recipe"
    kept = c.save_recipe({"name": "Line stage, solid-state", "steps": [{"meas": "thd"}]})                    # rename: accepted, as today
    assert kept["id"] == "line-stage-solid-state" and kept["name"] == "Line stage, solid-state"
    assert c.save_recipe(dict(kept, about="still saves"), kept["id"])["about"] == "still saves"              # already holding the name: saves
    e = refused(c.save_recipe, {"name": "Check the analyzer", "steps": [{"meas": "thd"}]}, "my-amp")        # PUT changing the name to one
    assert e.code == "builtin_recipe" and stored(tmp, "my-amp")["name"] == "Big amp"
    assert refused(c.save_recipe, {"name": "x", "steps": [{"meas": "thd"}]}, "line-solid").code == "builtin_recipe"
    assert refused(c.save_recipe, {"name": "x", "steps": [{"meas": "thd"}]}, "nobody").code == "no_recipe"
    assert refused(c.request, "POST", "/api/v1/recipes", {"name": "x", "steps": [{"meas": "thd"}], "ifExists": "maybe"}).code == "bad_request"


def test_a_file_of_that_name_that_can_t_be_read_is_in_the_way_too(app):
    c, ctl, tmp = app
    (tmp / "cfg" / "recipes" / "my-amp.json").write_text("{this isn't JSON")
    assert [u["file"] for u in c.recipe_folder()["unreadable"]] == ["my-amp.json"]
    e = refused(c.save_recipe, {"name": "My amp", "steps": [{"meas": "thd"}]}, if_exists="refuse")
    assert e.code == "recipe_exists" and e.body["by"] == "file" and e.body["name"] is None and "isn't JSON" in e.body["error"]
    assert c.save_recipe({"name": "My amp", "steps": [{"meas": "thd"}]})["id"] == "my-amp-2"                 # rename steps round it
    c.delete_recipe("my-amp-2")
    over = c.save_recipe({"name": "My amp", "steps": [{"meas": "thd"}]}, if_exists="replace")
    assert over["id"] == "my-amp" and stored(tmp, "my-amp")["name"] == "My amp" and c.recipe_folder()["unreadable"] == []


def test_a_recipe_whose_id_is_check_or_import_is_still_one_of_yours(app):
    c, ctl, tmp = app
    for name in ("Check", "Import"):
        r = c.save_recipe({"name": name, "steps": [{"meas": "thd"}]})
        assert r["id"] == name.lower() and c.recipe(r["id"])["name"] == name
        assert c.save_recipe({"name": name, "about": "changed", "steps": [{"meas": "thd"}]}, r["id"])["about"] == "changed"
        assert c.delete_recipe(r["id"]) == {"deleted": r["id"]}
    assert c.check_recipe({"name": "Fine", "steps": [{"meas": "thd"}]})["ok"] is True                        # the routes are still there


# -- read, sent back, copied ----------------------------------------------------------------------------------------------------
def test_a_recipe_read_and_sent_back_keeps_its_levels_and_what_was_changed(app):
    c, ctl, tmp = app
    mine = c.save_recipe(MINE)
    rid = mine["id"]
    before = stored(tmp, rid)
    assert before["steps"][0]["settings"]["thd"]["outW"] == {"level": "W"} and before["about"] == MINE["about"]
    assert mine["steps"][0]["name"] == "Gain and distortion at 1 W" and mine["steps"][0]["nameTpl"] == "Gain and distortion at {level}"
    assert mine["picks"] == {"level": "1w", "level4": "same-power"} and mine["levelText"] == {"level": "1 W", "level4": "the same power"}
    assert mine["steps"][1]["settingsTpl"] == {"thd": {"outW": {"level": "W", "param": "level4"}}} and mine["aboutTpl"] == MINE["about"]
    c.save_recipe(c.recipe(rid), rid)                                                    # read and sent back unchanged
    assert without_changed(stored(tmp, rid)) == without_changed(before)
    at = c.recipe(rid, levels={"level": "2.83v", "level4": "same-voltage"})              # at other picks: bound tokens, templates beside
    assert at["steps"][0]["name"] == "Gain and distortion at 2.83 V" and "is" in at["steps"][1]["settings"]["thd"]["outW"]
    c.save_recipe(at, rid)
    assert without_changed(stored(tmp, rid)) == without_changed(before)
    pub = c.recipe(rid)
    pub["steps"][0]["settings"]["thd"]["outW"] = 3.0                                     # changed: kept as sent, a plain value now
    pub["steps"][0]["name"] = "At three watts"
    c.save_recipe(pub, rid)
    now = stored(tmp, rid)
    assert now["steps"][0]["settings"]["thd"]["outW"] == 3.0 and now["steps"][0]["name"] == "At three watts"
    assert now["steps"][1]["settings"]["thd"]["outW"] == {"level": "W", "param": "level4"} and now["about"] == MINE["about"]
    c.save_recipe(MINE, rid)
    bad = c.recipe(rid, levels={"level": "2.83v"})
    del bad["steps"][0]["settingsTpl"]                                                    # a bound token without its template
    e = refused(c.save_recipe, bad, rid)
    assert e.code == "bad_recipe" and "?raw=1" in e.message and "step 1: thd.outW" in e.message
    trimmed = c.copy_recipe(rid, "Trimmed")
    trimmed["steps"] = trimmed["steps"][1:]                                               # a step list cut short, sent back
    assert len(c.save_recipe(trimmed, trimmed["id"])["steps"]) == 1
    assert stored(tmp, "trimmed")["steps"][0]["settings"]["thd"]["outW"] == {"level": "W", "param": "level4"}


def test_a_recipe_is_read_as_written_or_at_the_levels_chosen(app):
    c, ctl, tmp = app
    rid = c.save_recipe(MINE)["id"]
    raw = c.recipe(rid, raw=True)
    assert raw["format"] == "timbrescope-recipe" and raw["kind"] == "user" and raw["file"] == f"{rid}.json"
    assert raw["steps"][0]["name"] == "Gain and distortion at {level}" and raw["levels"]["level"]["default"] == "1w" and "picks" not in raw
    both = c.request("GET", f"/api/v1/recipes/{rid}", query={"raw": 1, "pick.level": "2.83v"})                 # raw wins
    assert both["steps"][0]["name"] == "Gain and distortion at {level}"
    at = c.request("GET", f"/api/v1/recipes/{rid}", query={"pick.level": "1.5"})                               # a value of one's own
    assert at["steps"][0]["name"] == "Gain and distortion at 1.5 W" and at["picks"]["level"] == 1.5
    assert at["steps"][0]["settings"]["thd"]["outW"] == 1.5 and at["steps"][1]["settings"]["thd"]["outW"] == 1.5
    for bad in ({"pick.level": "9v"}, {"pick.nope": "1w"}, {"pick.level": "5000"}):
        e = refused(c.request, "GET", f"/api/v1/recipes/{rid}", query=bad)
        assert (e.status, e.code) == (400, "bad_level")
    canned_raw = c.recipe("line-solid", raw=True)
    assert canned_raw["kind"] == "builtin" and canned_raw["file"] == "line-solid.json" and "builtin" not in canned_raw and canned_raw["order"]
    assert refused(c.recipe, "nobody").code == "no_recipe"


def test_every_built_in_recipe_copies_with_its_levels_and_a_copy_of_one_s_own_keeps_them(app):
    c, ctl, tmp = app
    for raw in RC.canned_raw():
        cp = c.copy_recipe(raw["id"])
        mine = c.recipe(cp["id"], raw=True)
        RC.check(mine)
        assert bool(mine.get("levels")) == bool(raw.get("levels")) and mine["levels" if raw.get("levels") else "name"]
        assert mine["steps"] == RC.check(raw)["steps"] and cp["from"] == raw["name"]
        c.delete_recipe(cp["id"])
    own = c.save_recipe(MINE)
    cp = c.copy_recipe(own["id"], "My copy")
    assert stored(tmp, cp["id"])["levels"] == RC.check(MINE)["levels"] and stored(tmp, cp["id"])["steps"] == RC.check(MINE)["steps"]


# -- the check ----------------------------------------------------------------------------------------------------------------------
def test_the_check_says_what_is_wrong_what_is_in_the_way_and_what_the_levels_give(app):
    c, ctl, tmp = app
    r = c.check_recipe({"name": "x", "steps": [{"meas": "thd"}, {"meas": "thd", "settings": {"thd": {"nope": 1}}}]})
    assert r["ok"] is False and r["problem"] == {"step": 1, "field": "settings", "message": "step 2: no setting thd.nope"}
    r = c.check_recipe({"name": "x", "steps": [{"meas": "thd", "settings": {"thd": {"fft": 1000, "freq": "high"}}}]})
    assert r["ok"] is False and r["problem"] is None and [(p["step"], p["key"]) for p in r["problems"]] == [(0, "fft"), (0, "freq")]
    assert "choose one of" in r["problems"][0]["message"]
    mine = c.save_recipe(MINE)
    r = c.check_recipe(MINE, levels={"level": "2.83v"})
    assert r["ok"] and r["id"] == "my-valve-amplifier" and r["file"] == "my-valve-amplifier.json"
    assert r["clash"] == {"id": mine["id"], "name": MINE["name"], "file": mine["file"], "builtin": False, "by": "name"}
    assert r["steps"][0]["tokens"] == {"thd": {"outW": "measurement level, in watts"}}
    assert r["steps"][0]["preview"] == {"thd": {"outW": None}} and "load" in r["steps"][0]["why"]["thd"]["outW"]     # no project: no load named
    assert r["steps"][1]["preview"] == {"thd": {"outW": 1.001}}                       # 2.83 V into 8 Ω, held as the same power into 4 Ω
    assert r["picks"] == {"level": "2.83v", "level4": "same-power"} and r["levelText"]["level"] == "2.83 V"
    assert r["text"]["steps"][0]["name"] == "Gain and distortion at 2.83 V" and r["text"]["about"].startswith("A valve power amplifier at 2.83 V")
    c.new_project("Previews")
    c.edit_project(dut="device", device="An amplifier", load=8.0)
    assert c.check_recipe(MINE, levels={"level": "2.83v"})["steps"][0]["preview"] == {"thd": {"outW": 1.001}}
    assert c.check_recipe(dict(MINE, name="Quick"))["clash"]["builtin"] is True
    assert c.check_recipe(MINE, editing=mine["id"])["clash"] is None                    # editing: never its own clash
    c.save_recipe({"name": "Another", "steps": [{"meas": "thd"}]})
    assert c.check_recipe(dict(MINE, name="another"), editing=mine["id"])["clash"]["by"] == "name"
    assert c.check_recipe(dict(MINE, name="Quick check"), editing=mine["id"])["clash"]["builtin"] is True
    held = c.save_recipe({"name": "Quick check", "steps": [{"meas": "thd"}]})            # one already holding a built-in name
    assert c.check_recipe({"name": "Quick check", "steps": [{"meas": "noise"}]}, editing=held["id"])["clash"] is None
    lv = c.check_recipe(dict(MINE, steps=[dict(MINE["steps"][0], settings={"thd": {"outV": {"level": "V", "param": "nope"}}})]))
    assert lv["ok"] is False and "no level named 'nope'" in lv["problem"]["message"] and "text" not in lv
    assert refused(c.request, "POST", "/api/v1/recipes/check", {"recipe": "no"}).code == "bad_request"


def test_the_change_summary_against_the_defaults_and_the_original(app):
    c, ctl, tmp = app
    blank = {"name": "Mine", "steps": [{"meas": "thd", "base": "defaults", "settings": {}}]}
    assert c.check_recipe(blank)["changes"]["counts"] == {"fromDefaults": 0, "fromOriginal": 0}
    away = c.check_recipe({"name": "Mine", "steps": [{"meas": "thd", "base": "defaults", "limit": False,
                                                      "settings": {"thd": {"fft": 65536, "outV": 2.0}}}]})["changes"]["fromDefaults"]
    assert [(e["key"], e["kind"]) for e in away] == [("fft", "value"), ("outV", "value"), ("limit", "ungraded")]
    assert away[0]["text"] == "Level & distortion, step 1: FFT size 65536 (the app’s default is 131072)" and away[0]["inEffect"] is True
    assert away[1]["inEffect"] is False and away[1]["text"].endswith("(no effect as set)")      # the output level, with the level set at the generator
    copy_ = c.recipe("analyzer", raw=True)
    draft = dict(copy.deepcopy(copy_), name="Check the analyzer, copy")
    r = c.check_recipe(draft, original="analyzer")["changes"]
    assert r["counts"]["fromDefaults"] > 0 and r["counts"]["fromOriginal"] == 1              # a copy's new name is listed, as the Guide says
    assert r["fromOriginal"]["recipe"] == [{"field": "name", "was": "Check the analyzer", "now": "Check the analyzer, copy",
                                            "text": "Name: was “Check the analyzer”, now “Check the analyzer, copy”"}]
    draft["steps"][1]["settings"]["thd"]["fft"] = 65536
    del draft["steps"][2]
    r = c.check_recipe(draft, original="analyzer")["changes"]
    assert r["counts"]["fromOriginal"] == 3 and [s["change"] for s in r["fromOriginal"]["steps"]] == ["changed", "removed"]
    assert r["fromOriginal"]["steps"][0]["fields"][0]["text"] == "FFT size: was 131072, now 65536"
    mine = c.save_recipe(MINE)
    edited = dict(copy.deepcopy(MINE), name="My amplifier, renamed")
    edited["levels"]["level"]["default"] = "2.83v"
    r = c.check_recipe(edited, original=mine["id"], editing=mine["id"])["changes"]
    assert [x["field"] for x in r["fromOriginal"]["recipe"]] == ["name", "levels"] and r["counts"]["fromOriginal"] == 2


# -- import and export -------------------------------------------------------------------------------------------------------------
def test_a_recipe_exported_and_imported_and_the_files_refused(app):
    c, ctl, tmp = app
    mine = c.save_recipe(MINE)
    out = c.export_recipe(mine["id"], str(tmp / "posted"))                              # .json added
    assert out["path"] == str(tmp / "posted.json") and out["bytes"] == Path(out["path"]).stat().st_size
    assert json.loads(Path(out["path"]).read_text()) == stored(tmp, mine["id"])           # exactly the user's file
    e = refused(c.import_recipe, out["path"])                                             # refuse, by default
    assert e.code == "recipe_exists" and e.body["by"] == "name" and e.body["recipe"]["levels"] == RC.check(MINE)["levels"]
    assert c.import_recipe(out["path"], if_exists="rename")["id"] == "my-valve-amplifier-2"
    assert c.import_recipe(out["path"], if_exists="replace")["id"] == "my-valve-amplifier"
    peek = c.import_recipe(out["path"], save=False)
    assert peek["id"] == "my-valve-amplifier" and peek["clash"]["by"] == "name" and peek["recipe"]["steps"][0]["name"] == "Gain and distortion at {level}"
    built = c.export_recipe("quick", str(tmp / "quick.json"))                            # a built-in one: no marker, no place, from its name
    got = json.loads(Path(built["path"]).read_text())
    assert "builtin" not in got and "order" not in got and got["from"] == "Quick check" and got["format"] == "timbrescope-recipe"
    e = refused(c.import_recipe, built["path"])
    assert e.code == "builtin_recipe" and e.body["recipe"]["name"] == "Quick check"
    marked = dict(got, builtin=True, order=5, name="Marked by hand", made="2020-01-01T00:00:00")
    (tmp / "marked.json").write_text(json.dumps(marked))
    r = c.import_recipe(str(tmp / "marked.json"))
    f = stored(tmp, r["id"])
    assert "builtin" not in f and "order" not in f and f["made"] != "2020-01-01T00:00:00" and f["from"] == "Quick check"
    (tmp / "big.json").write_text(json.dumps(dict(got, about="x" * 1_100_000)))
    files = {"none.json": None, "notjson.json": "{nope", "list.json": "[1, 2]", "newer.json": json.dumps(dict(got, version=2)),
             "setup.json": json.dumps({"format": "qa403-setup", "version": 1}), "big.json": False}
    for name, text in files.items():
        if text:
            (tmp / name).write_text(text)
        e = refused(c.import_recipe, str(tmp / name))
        assert (e.status, e.code) == (400, "bad_file"), name
    (tmp / "unsound.json").write_text(json.dumps({"name": "x", "steps": [{"meas": "nope"}]}))
    assert refused(c.import_recipe, str(tmp / "unsound.json")).code == "bad_recipe"
    assert refused(c.export_recipe, "quick", str(tmp / "no" / "such" / "folder" / "q.json")).code == "bad_path"
    assert refused(c.export_recipe, "nobody", str(tmp / "q.json")).code == "no_recipe"


# -- a step at the app's defaults; running at a level -------------------------------------------------------------------------------
def test_a_step_at_the_app_s_defaults_puts_back_a_page_left_changed(app):
    c, ctl, tmp = app
    device_project(c, ctl)
    c.set(thd={"win": "Flat top", "avg": 4, "freq": 2000.0})                          # the page, left changed
    r = c.save_recipe({"name": "Defaults", "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "base": "defaults", "settings": {"thd": {"fft": 8192, "range": "Auto", "xtalk": "Off"}}},
        {"meas": "thd", "settings": {"thd": {"fft": 8192, "range": "Auto", "xtalk": "Off"}}}]})
    assert r["steps"][0]["base"] == "defaults" and "base" not in r["steps"][1]
    j = c.run_recipe(r["id"], wait=True, timeout=300)
    assert j["state"] == "done", j.get("error")
    first, second = (c.run_record(x)["settings"]["thd"] for x in j["runIds"])
    d = ST.defaults()["thd"]
    assert (first["win"], first["avg"], first["freq"], first["fft"]) == (d["win"], d["avg"], d["freq"], 8192)
    assert (second["win"], second["avg"]) == (d["win"], d["avg"])                       # the page now stands as the first left it


def test_a_recipe_runs_at_the_level_chosen_and_says_so(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=0.0)
    mine = c.save_recipe(MINE)
    cp = c.copy_recipe(mine["id"], "Mine at 2.83 V")
    job = ctl.run_recipe(cp["id"], levels={"level": "2.83v"})
    assert job["recipe"]["levels"] == {"level": "2.83 V", "level4": "the same power"}
    assert [s["name"] for s in job["recipe"]["steps"]] == ["Gain and distortion at 2.83 V", "Into 4 Ω at the same power"]
    j = through(ctl, job, {"Mains volts": "230 V"})
    assert j["state"] == "done", j.get("error")
    recs = [ctl.run_record(x) for x in j["runIds"]]
    assert [r["settings"]["thd"]["outW"] for r in recs] == [1.001, 1.001]               # 2.83 V into 8 Ω; the same power into 4 Ω
    assert [r["settings"]["session"]["load"] for r in recs] == [8.0, 4.0]
    assert recs[0]["recipe"]["levels"] == {"level": "2.83 V", "level4": "the same power"} and recs[0]["recipe"]["stepName"] == "Gain and distortion at 2.83 V"
    kept = c.recipe_runs()[-1]
    assert kept["levels"] == {"level": "2.83 V", "level4": "the same power"} and kept["picks"] == {"level": "2.83v", "level4": "same-power"}
    assert c.state()["recipeRuns"][-1]["picks"]["level"] == "2.83v"
    c.edit_project(load=8.0)
    c.confirm_hookup(by=BY)
    j = through(ctl, ctl.run_recipe(cp["id"], levels={"level": "2.83v", "level4": "same-voltage"}), {"Mains volts": "230 V"})
    assert j["state"] == "done" and [ctl.run_record(x)["settings"]["thd"]["outW"] for x in j["runIds"]] == [1.001, 2.002]     # 2.83 V into 4 Ω
    c.edit_project(load=8.0)
    c.confirm_hookup(by=BY)
    e = refused(c.run_recipe, cp["id"], levels={"level": "third"})                      # needs the rated output: refused before anything plays
    assert (e.status, e.code) == (409, "level_unmet") and "rated output" in e.message and c.state()["job"]["id"] == j["id"]
    assert c.status()["armed"] is False
    assert refused(c.run_recipe, cp["id"], levels={"level": "nope"}).code == "bad_level"
    assert refused(c.run_recipe, cp["id"], levels={"nope": "1w"}).code == "bad_level"
    c.edit_project(rated=60.0)
    job = ctl.run_recipe(cp["id"], levels={"level": "third"})
    assert job["recipe"]["steps"][0]["name"] == "Gain and distortion at a third of rated power"
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)


def test_a_recipe_without_levels_runs_and_is_kept_as_before(app):
    c, ctl, tmp = app
    c.new_project("Plain", dut="none")
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(by=BY)
    plain = c.save_recipe({"name": "Plain", "session": {"dut": "none"}, "steps": [{"meas": "thd", "name": "One", "settings": {"thd": {"fft": 8192}}}]})
    assert "levels" not in plain and "picks" not in plain and "levelText" not in plain
    j = c.run_recipe(plain["id"], wait=True, timeout=300)
    assert j["state"] == "done" and "levels" not in j["recipe"]
    assert c.run_record(j["runIds"][0])["recipe"] == {"id": "plain", "name": "Plain", "run": "q0001", "step": 0, "stepName": "One"}
    kept = c.recipe_runs()[-1]
    assert "levels" not in kept and "picks" not in kept
    c.new_project("Next", dut="none")                                                  # another project: not this one's recipe job
    assert c.state()["job"] is None and c.state()["recipeRuns"] == []


# -- what a project's kind may be -----------------------------------------------------------------------------------------------------
def test_a_project_keeps_a_recipe_of_its_own_as_its_kind_and_forgets_only_the_retired_ones(app):
    c, ctl, tmp = app
    mine = c.save_recipe({"name": "Mine", "steps": [{"meas": "thd"}]})
    p = c.new_project("Kind", kind=mine["id"])
    assert c.settings()["session"]["kind"] == "mine"
    c.delete_recipe("mine")
    c.close_project()
    c.open_project(p["path"])
    assert c.settings()["session"]["kind"] == "mine"                                      # kept: it comes back when the file does
    c.edit_project(kind="mine")                                                           # what it already holds: accepted
    e = refused(c.edit_project, kind="nothing-of-the-kind")
    assert e.code == "invalid_setting" and e.body["group"] == "session" and e.body["key"] == "kind"
    c.edit_project(kind="phono-solid")
    c.edit_project(kind="")
    for old in ("headphone", "phono-mm", "phono-mc", "not an id", 5):
        assert Controller._merge_defaults({"session": {"kind": old}})["session"]["kind"] == ""
    for kept in ("line-valve", "my-own-thing", ""):
        assert Controller._merge_defaults({"session": {"kind": kept}})["session"]["kind"] == kept
    f = Path(p["path"]) / "project.json"
    d = json.loads(f.read_text())
    d["settings"]["session"]["kind"] = "headphone"
    c.close_project()
    f.write_text(json.dumps(d))
    c.open_project(p["path"])
    assert c.settings()["session"]["kind"] == ""


def test_a_template_s_kind_that_is_no_recipe_here_is_left_out_and_said(app):
    c, ctl, tmp = app
    c.new_project("Templated")
    setup = ctl.setup()
    setup["settings"]["session"]["kind"] = "a-recipe-from-elsewhere"
    got = ctl.apply_setup(setup)
    assert "session.kind: no recipe 'a-recipe-from-elsewhere' here" in got["ignored"] and c.settings()["session"]["kind"] == ""
    setup["settings"]["session"]["kind"] = "amp-valve"
    assert ctl.apply_setup(setup)["ignored"] == [] and c.settings()["session"]["kind"] == "amp-valve"
    with pytest.raises(ApiError):
        ctl.patch_settings({"session": {"kind": "a-recipe-from-elsewhere"}})


def test_the_state_carries_the_recipe_folder(app):
    c, ctl, tmp = app
    st = c.state()
    assert st["recipeFolder"] == str(tmp / "cfg" / "recipes") and st["recipeUnreadable"] == []
    assert [r["id"] for r in st["recipes"]][:len(canned.ids())] == canned.ids()
    listed = c.request("GET", "/api/v1/recipes")
    assert listed["folder"] == st["recipeFolder"] and listed["unreadable"] == [] and listed["recipes"] == st["recipes"]


def test_a_recipe_runs_at_every_level_in_turn_each_pass_kept_as_its_own_run(app, monkeypatch):
    c, ctl, tmp = app
    import app.controller as AC
    ticks = iter(range(10 ** 6))

    def clock():                                           # the controller's clock, a second on at every reading
        n = next(ticks)
        return f"2026-11-16T{n // 3600:02d}:{n // 60 % 60:02d}:{n % 60:02d}"
    monkeypatch.setattr(AC, "_now", clock)
    device_project(c, ctl, rated=6.0)                      # a third of 6 W is 2 W: within the simulated amplifier's ceiling
    mine = c.save_recipe(MINE)
    e = refused(c.run_recipe, mine["id"], every="nope")
    assert (e.status, e.code) == (400, "bad_level") and "level, level4" in e.message
    job = c.run_recipe(mine["id"], every="level")
    assert job["series"] == {"level": "level", "index": 0, "of": 3, "entries": ["1 W", "2.83 V", "a third of rated power"]}
    assert job["recipe"]["levels"]["level"] == "1 W" and len(job["measurements"]) == 6
    first = job["recipe"]["run"]
    j = through(ctl, job, {"Mains volts": "230 V"})
    assert j["state"] == "done", j.get("error")
    assert j["series"]["index"] == 2 and j["recipe"]["levels"]["level"] == "a third of rated power" and j["recipe"]["run"] != first
    assert len(j["runIds"]) == 6 and len(j["results"]) == 6                      # every pass's rows, each saying its pass and level
    assert [(r["pass"], r["level"], r["step"]) for r in j["results"]] == [(p, w, k) for p, w in enumerate(["1 W", "2.83 V", "a third of rated power"]) for k in (0, 1)]
    assert [r["runId"] for r in j["results"]] == j["runIds"] and all(r["graded"] is True for r in j["results"])
    runs = c.recipe_runs()[-3:]
    assert [r["levels"]["level"] for r in runs] == ["1 W", "2.83 V", "a third of rated power"]
    assert [r["series"]["index"] for r in runs] == [0, 1, 2] and all(r["series"]["of"] == 3 and r["state"] == "done" and r["finished"] for r in runs)
    assert [r["id"] for r in runs] == [first, *[r["id"] for r in runs[1:]]] and len({r["id"] for r in runs}) == 3
    assert [r["job"] for r in runs] == [j["id"]] * 3
    recs = [ctl.run_record(x) for x in j["runIds"]]
    assert [r["settings"]["thd"]["outW"] for r in recs] == [1.0, 1.0, 1.001, 1.001, 2.0, 2.0]            # 1 W; 2.83 V into 8 Ω; a third of 6 W
    assert [r["settings"]["session"]["load"] for r in recs] == [8.0, 4.0] * 3                             # each pass starts from the 8 Ω the job started with
    assert [r["recipe"]["run"] for r in recs] == [runs[0]["id"]] * 2 + [runs[1]["id"]] * 2 + [runs[2]["id"]] * 2
    assert all(r["answers"] == {"Mains volts": "230 V"} for r in runs)
    # each pass keeps its own start, once the pass before it has ended
    assert runs[0]["started"] == j["created"] and runs[0]["started"] < runs[1]["started"] < runs[2]["started"]
    assert runs[0]["finished"] <= runs[1]["started"] and runs[1]["finished"] <= runs[2]["started"]
    # the load each step had connected is on its run, and the runs index tells the recipe's runs and passes apart
    assert [r["load"] for r in recs] == [8.0, 4.0] * 3 and [r["recipe"]["pass"] for r in recs] == [0, 0, 1, 1, 2, 2]
    listed = {r["id"]: r for r in c.runs()}
    assert listed[j["runIds"][3]]["load"] == 4.0
    assert listed[j["runIds"][3]]["recipe"] == {"id": mine["id"], "run": runs[1]["id"], "step": 1, "pass": 1, "level": "2.83 V"}
    from app.report import _run_name
    assert _run_name(recs[3]) == f"{j['runIds'][3]} · 4 Ω"                     # a report's title for the run says its load
    # the log closes the series with how it ended, what it counted and the recipe runs it was kept as
    start = [e["text"] for e in c.log() if e["text"].startswith("Recipe started: My valve amplifier")][-1]
    assert "at every level in turn (Measurement level): 3 passes, the first at 1 W" in start
    end = [e for e in c.log() if e["text"].startswith("Recipe done: My valve amplifier at every level in turn")][-1]
    assert end["job"] == j["id"] and all(f"{r['id']} at {r['levels']['level']}, done" in end["text"] for r in runs)
    assert "3 of 3 passes kept" in end["text"] and "6 steps passed, 0 failed" in end["text"]
    # an entry the project can't give is refused before anything plays, naming it
    c.edit_project(rated=0.0, load=8.0)
    c.confirm_hookup(by=BY)
    e = refused(c.run_recipe, mine["id"], every="level")
    assert (e.status, e.code) == (409, "level_unmet") and "a third of rated power" in e.message and c.status()["armed"] is False
    # a pass that stops at a failed step is kept as stopped, and the next pass still runs
    c.edit_project(rated=6.0)
    c.confirm_hookup(by=BY)
    strict = copy.deepcopy(MINE)
    strict["name"] = "Strict"
    strict["steps"][0]["limit"] = -200
    strict["steps"][0]["onFail"] = "stop"
    sid = c.save_recipe(strict)["id"]
    j = through(ctl, c.run_recipe(sid, every="level"), {"Mains volts": "230 V"})
    assert j["state"] == "done" and len(j["runIds"]) == 3
    runs = c.recipe_runs()[-3:]
    assert [r["state"] for r in runs] == ["stopped", "stopped", "stopped"] and [r["steps"][1]["state"] for r in runs] == ["not run", "not run", "not run"]
    assert all("failed its limit" in (r["note"] or "") for r in runs)
    # a single run that stops at a failed step is kept stopped too, and the log's closing line says so
    c.edit_project(load=8.0)
    c.confirm_hookup(by=BY)
    j = through(ctl, c.run_recipe(sid, every=False), {"Mains volts": "230 V"})
    one = c.recipe_runs()[-1]
    assert j["state"] == "done" and one["state"] == "stopped" and [s["state"] for s in one["steps"]] == ["done", "not run"]
    assert "Stopped after step 1" in one["note"] and one["passed"] == 0 and one["failed"] == 1
    assert f"Recipe stopped: Strict, 1 of 2 steps run, 0 passed, 1 failed; kept as {one['id']}" in [e["text"] for e in c.log()[-4:]]


def test_a_recipe_can_ask_to_run_at_every_level_itself(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    bad = dict(copy.deepcopy(MINE), name="Bad every", every="level4")                   # level4 offers two entries: fine; "nope" isn't a level
    assert c.save_recipe(bad)["every"] == "level4"
    e = refused(c.save_recipe, dict(copy.deepcopy(MINE), name="Bad every 2", every="nope"))
    assert (e.status, e.code) == (400, "bad_recipe") and "level (Measurement level), level4 (Into 4 Ω)" in e.message
    mine = c.save_recipe(dict(copy.deepcopy(MINE), name="Every", every="level"))
    assert mine["every"] == "level" and stored(tmp, mine["id"])["every"] == "level"
    assert c.recipe(mine["id"])["every"] == "level" and c.recipe(mine["id"], raw=True)["every"] == "level"
    sent = c.recipe(mine["id"])                                                           # read and sent back, the field stays
    sent["every"] = None
    c.save_recipe(sent, recipe_id=mine["id"])
    assert "every" not in stored(tmp, mine["id"])
    sent["every"] = "level"
    c.save_recipe(sent, recipe_id=mine["id"])
    chg = c.check_recipe(dict(copy.deepcopy(MINE), name="Every"), original=mine["id"])
    assert any(x["field"] == "every" and "now off" in x["text"] for x in chg["changes"]["fromOriginal"]["recipe"]), chg["changes"]["fromOriginal"]
    job = c.run_recipe(mine["id"])                                                        # not said: as the recipe asks
    assert job["series"]["of"] == 3
    j = through(ctl, job, {"Mains volts": "230 V"})
    assert j["state"] == "done" and len(j["runIds"]) == 6
    c.edit_project(load=8.0)
    c.confirm_hookup(by=BY)
    job = c.run_recipe(mine["id"], every=False)                                           # said otherwise: once, at the pick
    assert "series" not in job
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)


def test_a_pass_that_can_t_run_ends_as_failed_and_the_next_pass_still_runs(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    hot = copy.deepcopy(MINE)
    hot["name"] = "Hot"
    hot["levels"]["level"]["choices"] = [{"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
                                         {"id": "20w", "label": "20 W", "short": "20 W", "watts": 20.0},     # 12.6 V out, +2 dBV at the generator: above the 0 dBV ceiling
                                         {"id": "0.5w", "label": "0.5 W", "short": "0.5 W", "watts": 0.5}]
    hot["levels"]["level"]["default"] = "1w"
    hid = c.save_recipe(hot)["id"]
    j = through(ctl, c.run_recipe(hid, every="level"), {"Mains volts": "230 V"})
    assert j["state"] == "done" and "1 of 3 passes couldn't run through" in (j["recipe"]["note"] or "") and "ceiling" in j["recipe"]["note"]
    runs = c.recipe_runs()[-3:]
    assert [r["state"] for r in runs] == ["done", "failed", "done"] and [r["levels"]["level"] for r in runs] == ["1 W", "20 W", "0.5 W"]
    assert "Pass 2 of 3, at 20 W, stopped at step 1" in runs[1]["note"] and [s["state"] for s in runs[1]["steps"]] == ["failed", "not run"]
    assert runs[1]["note"].lower().count("step 1,") == 1                          # the step named once
    assert not runs[2].get("note") and not runs[0].get("note")                    # the series' note is the job's, not a pass's
    assert len(j["runIds"]) == 4 and c.status()["armed"] is False
    end = [e for e in c.log() if e["text"].startswith("Recipe done: Hot at every level in turn")][-1]["text"]
    assert f"{runs[1]['id']} at 20 W, failed" in end and "1 of 3 passes couldn't run through" in end
    # the last pass failing, or more than one: kept as failed with its own reason, and the job's note still counts them
    entry = {w: {"id": w, "label": w.replace("w", " W"), "short": w.replace("w", " W"), "watts": float(w[:-1])} for w in ("1w", "20w", "30w")}
    for name, picks, count in (("Hot last", ["1w", "20w"], "1 of 2"), ("Hot two", ["1w", "20w", "30w"], "2 of 3")):
        hot["levels"]["level"]["choices"] = [entry[k] for k in picks]
        hot["name"] = name
        hid = c.save_recipe(hot)["id"]
        c.edit_project(load=8.0)
        c.confirm_hookup(by=BY)
        j = through(ctl, c.run_recipe(hid, every="level"), {"Mains volts": "230 V"})
        runs = c.recipe_runs()[-len(picks):]
        assert j["state"] == "done" and [r["state"] for r in runs] == ["done"] + ["failed"] * (len(picks) - 1), name
        assert j["recipe"]["note"].startswith(f"{count} passes couldn't run through: Pass 2 of {len(picks)}, at 20 W"), j["recipe"]["note"]
        assert runs[-1]["note"].startswith(f"Pass {len(picks)} of {len(picks)}, at {runs[-1]['levels']['level']}, stopped at step 1, ")
        assert "couldn't run through" not in runs[-1]["note"] and j["error"] is None
    # every pass couldn't run: the series failed, the note and the error saying why
    hot["levels"]["level"]["choices"] = [entry["20w"], entry["30w"]]
    hot["levels"]["level"]["default"] = "20w"
    hot["name"] = "Hot all"
    hid = c.save_recipe(hot)["id"]
    c.edit_project(load=8.0)
    c.confirm_hookup(by=BY)
    j = through(ctl, c.run_recipe(hid, every="level"), {"Mains volts": "230 V"})
    runs = c.recipe_runs()[-2:]
    assert j["state"] == "failed" and [r["state"] for r in runs] == ["failed", "failed"] and j["runIds"] == []
    assert j["recipe"]["note"].startswith("2 of 2 passes couldn't run through") and j["error"] == j["recipe"]["note"]
    assert any(e["text"].startswith("Recipe failed: Hot all at every level in turn, 2 of 2 passes kept") for e in c.log()[-4:])
    # a single run that can't run a step fails naming the step once
    c.edit_project(load=8.0)
    c.confirm_hookup(by=BY)
    j = through(ctl, c.run_recipe(hid, every=False), {"Mains volts": "230 V"})
    assert j["state"] == "failed" and j["error"].startswith("Step 1, Gain and distortion at 20 W: ") and j["error"].lower().count("step 1,") == 1
    assert c.recipe_runs()[-1]["note"] == j["error"] and [s["state"] for s in c.recipe_runs()[-1]["steps"]] == ["failed", "not run"]


def test_a_step_that_can_t_run_is_named_once_and_a_withdrawn_hookup_is_said_in_words(app):
    c, ctl, tmp = app
    c.new_project("Loud", dut="none")
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(by=BY)
    loud = c.save_recipe({"name": "Loud input", "session": {"dut": "none"},
                          "levels": {"level": {"label": "Input level", "side": "input", "default": "low", "choices": [
                              {"id": "low", "label": "-10 dBV", "short": "-10 dBV", "dbv": -10.0},
                              {"id": "high", "label": "+10 dBV", "short": "+10 dBV", "dbv": 10.0}]}},
                          "steps": [{"meas": "thd", "name": "Distortion at {level}",
                                     "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"}, "fft": 8192, "range": "Auto"}}}]})
    # the step's setup refuses the level and names the step: the pass's note names it once all the same
    j = through(ctl, c.run_recipe(loud["id"], every="level"))
    note = c.recipe_runs()[-1]["note"]
    assert j["state"] == "done" and note.startswith("Pass 2 of 2, at +10 dBV, stopped at step 1, Distortion at +10 dBV: ") and "ceiling" in note
    assert note.lower().count("step 1,") == 1 and note.count("Distortion at +10 dBV") == 1
    c.confirm_hookup(by=BY)
    j = through(ctl, c.run_recipe(loud["id"], levels={"level": "high"}))
    assert j["state"] == "failed" and j["error"].startswith("Step 1, Distortion at +10 dBV: ") and j["error"].lower().count("step 1,") == 1
    # a hookup withdrawn before a step that plays: said for the person at the bench, no routes in it
    from app import engine as E
    from app.controller import Job
    ctl.revoke_hookup()
    step = RC.check({"name": "One", "steps": [{"meas": "thd", "name": "A tone"}]})["steps"][0]
    with pytest.raises(E.MeasureError) as e:
        ctl._recipe_step_setup(Job("j9999", "recipe", ["thd"]), ctl.qa, 1, step)
    assert str(e.value).startswith("Step 2, A tone: the hookup isn't confirmed") and "/api/" not in str(e.value) and "Confirm the hookup" in str(e.value)


def test_a_level_bound_to_both_sides_or_against_its_side_is_refused_and_the_side_is_read_back(app):
    c, ctl, tmp = app
    mixed = copy.deepcopy(MINE)
    mixed["name"] = "Mixed"
    mixed["steps"][1]["settings"]["thd"] = {"drive": "Generator", "level": {"level": "dBV"}}          # the input, where step 1 binds the output
    e = refused(c.save_recipe, mixed)
    assert (e.status, e.code) == (400, "bad_recipe") and "bound to the device's output in step 1" in e.message and "input in step 2" in e.message
    against = copy.deepcopy(MINE)
    against["name"] = "Against"
    against["levels"]["level"].update(side="input", default="2.83v", custom="V", choices=[{"id": "2.83v", "label": "2.83 V", "short": "2.83 V", "volts": 2.83}])
    e = refused(c.save_recipe, against)
    assert e.code == "bad_recipe" and "is the device's input level, but step 1" in e.message
    mine = c.save_recipe(MINE)
    assert c.recipe(mine["id"])["levels"]["level"]["side"] == "output" and c.recipe(mine["id"])["levels"]["level4"]["side"] == "output"
    assert stored(tmp, mine["id"])["levels"]["level"]["side"] == "output"
    assert c.recipe("phono-solid")["levels"]["level"]["side"] == "input"
    chg = c.check_recipe(dict(copy.deepcopy(MINE), name="Mine", levels=dict(MINE["levels"], level=dict(MINE["levels"]["level"], side="output"))), original=mine["id"])
    assert not any(x["field"].endswith(".side") for x in chg["changes"]["fromOriginal"]["recipe"])


# -- what the recipe routes refuse, and how (16 Nov 2026) -------------------------------------------------------------------------------
A5 = {"name": "A5", "session": {"dut": "device"},
      "levels": {"level": {"label": "Measurement level", "default": "v", "choices": [
          {"id": "v", "label": "1 V", "volts": 1}, {"id": "1w", "label": "1 W", "watts": 1}]}},
      "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"}}}}]}
HALF = {"level": {"label": "Measurement level", "default": "500mv", "choices": [{"id": "500mv", "label": "500 mV", "mv": 500}]}}
ONE_WATT = {"level": {"label": "Measurement level", "default": "1w", "choices": [{"id": "1w", "label": "1 W", "watts": 1}]}}
THD = {"fft": 8192, "range": "Auto", "xtalk": "Off"}


def test_a_level_worked_out_as_the_input_that_offers_a_power_is_refused_and_its_file_is_listed_unreadable(app):
    """Saved, checked or imported: 400 bad_recipe (ok false), saying the side came from the steps; a file in the folder
    is listed in unreadable and the state still answers."""
    c, ctl, tmp = app
    e = refused(c.save_recipe, A5)
    assert (e.status, e.code, e.body["step"], e.body["field"]) == (400, "bad_recipe", None, "levels")
    assert "the choice “1 W” is a power" in e.message and "worked out as the device's input from step 1" in e.message
    r = c.check_recipe(A5)
    assert r["ok"] is False and r["problem"]["field"] == "levels" and "is a power" in r["problem"]["message"]
    (tmp / "a5.json").write_text(json.dumps(A5))
    e = refused(c.import_recipe, str(tmp / "a5.json"))
    assert (e.status, e.code) == (400, "bad_recipe") and e.message.startswith("a5.json: ") and e.body["field"] == "levels"
    (tmp / "cfg" / "recipes" / "a5.json").write_text(json.dumps(A5))                 # put in the folder by hand
    st = c.state()
    assert [u["file"] for u in st["recipeUnreadable"]] == ["a5.json"] and "is a power" in st["recipeUnreadable"][0]["error"]
    assert [u["file"] for u in c.request("GET", "/api/v1/recipes")["unreadable"]] == ["a5.json"]
    assert c.check_recipe(MINE)["ok"] and c.save_recipe(MINE)["id"] == "my-valve-amplifier"


def test_a_refused_recipe_says_its_step_and_field_as_the_check_counts_them(app):
    c, ctl, tmp = app
    bad = {"name": "x", "steps": [{"meas": "thd"}, {"meas": "thd", "settings": {"thd": {"nope": 1}}}]}
    e = refused(c.save_recipe, bad)
    assert (e.code, e.body["step"], e.body["field"], e.message) == ("bad_recipe", 1, "settings", "step 2: no setting thd.nope")
    assert c.check_recipe(bad)["problem"] == {"step": 1, "field": "settings", "message": "step 2: no setting thd.nope"}
    e = refused(c.save_recipe, dict(copy.deepcopy(MINE), name="Every true", every=True))
    assert (e.body["step"], e.body["field"]) == (None, "every") and "isn't taken in a file" in e.message and "level (Measurement level)" in e.message
    e = refused(c.save_recipe, {"name": "Watts on volts", "levels": HALF, "steps": [{"meas": "thd", "settings": {"thd": {"outV": {"level": "W"}}}}]})
    assert (e.code, e.body["step"], e.body["field"]) == ("bad_recipe", 0, "settings") and e.message.startswith("step 1: thd.outV: it is in V") and "not W" in e.message


def test_the_check_never_answers_500_and_a_step_s_why_points_at_the_levels_when_they_aren_t_sound(app):
    c, ctl, tmp = app
    for v in ({"ratedDbv": "lots"}, {"timesLoad": {"level": "W"}}, {"fromGain": 5}, {"rated": {"level": "dBV"}, "unit": "V", "else": 1},
              {"fromGain": {"mv": 0}}, {"nonsense": 1}):
        r = c.check_recipe(dict(copy.deepcopy(MINE), steps=[{"meas": "noise", "settings": {"noise": {"snrRef": v}}}]))
        assert r["ok"] is False and (r["problem"]["step"], r["problem"]["field"]) == (0, "settings"), (v, r["problem"])
        assert isinstance(r["steps"][0]["tokens"]["noise"]["snrRef"], str)
    unsound = dict(copy.deepcopy(MINE), levels=dict(copy.deepcopy(LEVELS), level=dict(LEVELS["level"], default="nope")))
    r = c.check_recipe(unsound)
    assert r["problem"]["field"] == "levels" and r["steps"][0]["preview"] == {"thd": {"outW": None}}
    assert r["steps"][0]["why"]["thd"]["outW"].startswith("the recipe's levels can't be worked out: ")
    big = int("9" * 400)                                                               # an integer too large to be a number
    for st, field in (({"meas": "zout", "settings": {"zout": {"load2": {"timesLoad": big}}}}, "settings"), ({"meas": "thd", "limit": big}, "limit"),
                      ({"meas": "thd", "load": big}, "load"), ({"meas": "thd", "settings": {"thd": {"outW": {"level": "W", "dB": big}}}}, "settings")):
        huge = dict(copy.deepcopy(MINE), steps=[st])
        r = c.check_recipe(huge)
        assert r["ok"] is False and (r["problem"]["step"], r["problem"]["field"]) == (0, field), (st, r["problem"])
        e = refused(c.check_recipe, MINE, original=huge)                           # a bad original: refused in words, never 500
        assert (e.status, e.code) == (400, "bad_request")
        e = refused(c.save_recipe, huge)
        assert (e.status, e.code) == (400, "bad_recipe")
    huge = dict(copy.deepcopy(MINE), levels={"level": dict(LEVELS["level"], choices=[dict(LEVELS["level"]["choices"][0], watts=big)])})
    assert c.check_recipe(huge)["problem"]["field"] == "levels"


def test_a_token_in_another_unit_of_its_setting_s_kind_runs_at_the_level_and_says_the_unit_it_plays_in(app):
    c, ctl, tmp = app
    device_project(c, ctl)
    mine = c.save_recipe({"name": "Millivolts", "session": {"dut": "device"}, "levels": HALF,
                          "steps": [{"name": "At {level}", "meas": "thd", "base": "defaults",
                                     "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "mV"})}}]})
    r = c.check_recipe(c.recipe(mine["id"], raw=True))
    assert r["steps"][0]["tokens"] == {"thd": {"outV": "measurement level, in volts"}} and r["steps"][0]["preview"] == {"thd": {"outV": 0.5}}
    j = through(ctl, ctl.run_recipe(mine["id"], show=False))
    assert j["state"] == "done", j.get("error")
    assert ctl.run_record(j["runIds"][0])["settings"]["thd"]["outV"] == 0.5               # 500 mV, played as 0.5 V


def test_with_nothing_connected_a_level_that_needs_the_load_is_refused_before_anything_plays(app):
    c, ctl, tmp = app
    device_project(c, ctl)                                                             # a load of 8 Ω named for a device
    c.edit_project(dut="none")
    assert ctl.settings["session"]["load"] == 8.0                                     # left over in the project
    c.confirm_hookup(by=BY)
    mine = c.save_recipe({"name": "A watt in volts", "levels": ONE_WATT,
                          "steps": [{"meas": "thd", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}}]})
    e = refused(c.run_recipe, mine["id"])
    assert (e.status, e.code) == (409, "level_unmet") and "needs the load named on the Project page" in e.message
    assert "it says no device is connected" in e.message
    assert c.check_recipe(c.recipe(mine["id"], raw=True))["steps"][0]["preview"] == {"thd": {"outV": None}}


def test_every_on_the_run_call_is_as_strict_as_the_file_and_a_pick_sent_for_it_is_checked(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    plain = c.save_recipe({"name": "Plain", "steps": [{"meas": "thd", "settings": {"thd": {"fft": 8192}}}]})
    e = refused(c.run_recipe, plain["id"], every=True)
    assert (e.status, e.code) == (400, "bad_level") and "has no levels" in e.message
    mine = c.save_recipe(MINE)
    e = refused(c.run_recipe, mine["id"], every="level", levels={"level": "no-such-choice"})
    assert (e.status, e.code) == (400, "bad_level") and "no choice 'no-such-choice'" in e.message
    e = refused(c.run_recipe, mine["id"], every="level", levels={"level": 5000})
    assert (e.status, e.code) == (400, "bad_level") and "outside" in e.message
    def started(levels):
        job = ctl.run_recipe(mine["id"], show=False, every="level", levels=levels)
        ctl.cancel_job(job["id"])
        ctl.wait_job(job["id"], 60)
        c.confirm_hookup(by=BY)                    # a run cancelled after its first step asked withdraws the hookup, rightly
        return job, next(x["text"] for x in c.log() if x.get("job") == job["id"] and x["text"].startswith("Recipe started"))
    job, line = started({"level": "2.83v"})
    assert job["series"]["entries"] == ["1 W", "2.83 V", "a third of rated power"]
    assert "(2.83 V, sent for it, gives way to every entry)" in line
    assert "sent for it" not in started({"level": "1w", "level4": "same-power"})[1]       # the card's pick, the default: nothing to say
    c.set_recipe_levels(mine["id"], {"level": "third"})
    assert "sent for it" not in started({"level": "third"})[1]                             # the kept pick
    assert "(1 W, sent for it, gives way to every entry)" in started({"level": "1w"})[1]


def test_the_api_reference_catalogues_bad_recipe_and_bad_level_by_their_usual_words():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import gen_api_reference as G
    errs = G.errors()
    assert errs["bad_recipe"][0] == "400" and errs["bad_level"][1].startswith("every names a level the recipe offers")


def test_a_copy_keeps_every_and_a_deleted_recipe_s_kept_level_goes_with_it(app):
    c, ctl, tmp = app
    ev = c.save_recipe(dict(copy.deepcopy(MINE), name="Every", every="level"))
    cp = c.copy_recipe(ev["id"])
    assert cp["every"] == "level" and stored(tmp, cp["id"])["every"] == "level"
    c.new_project("Kept")
    mine = c.save_recipe(MINE)
    c.set_recipe_levels(mine["id"], {"level": "2.83v"})
    c.set_recipe_levels("line-solid", {"level": "0.5v"})
    assert c.state()["recipeLevels"] == {mine["id"]: {"level": "2.83v"}, "line-solid": {"level": "0.5v"}}
    c.delete_recipe(mine["id"])
    assert c.state()["recipeLevels"] == {"line-solid": {"level": "0.5v"}}
    assert json.loads((Path(ctl.session.path) / ctl.session.file).read_text())["recipeLevels"] == {"line-solid": {"level": "0.5v"}}
    again = c.save_recipe(MINE)                                                        # the same id again: it starts at its defaults
    assert again["id"] == mine["id"] and c.recipe_levels(again["id"])["levels"] == {}
    with ctl.lock:                                                                     # entries the project file still holds for what is gone
        ctl.session.data["recipeLevels"] = {"line-solid": {"level": "0.5v", "gone": "x"}, "no-such": {"level": "1v"}, again["id"]: {"level": "nope"}}
    assert c.state()["recipeLevels"] == {"line-solid": {"level": "0.5v"}}


def test_a_bound_recipe_sent_back_with_its_levels_or_picks_changed_keeps_following_its_level(app):
    c, ctl, tmp = app
    lv = {"level": {"label": "Measurement level", "default": "2.83v", "choices": [
        {"id": "2.83v", "label": "2.83 V", "short": "2.83 V", "volts": 2.83}, {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
    own = c.save_recipe({"name": "Bound", "levels": lv, "steps": [{"name": "At {level}", "meas": "thd", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}}}}]})
    pub = c.recipe(own["id"])
    assert pub["steps"][0]["name"] == "At 2.83 V"
    pub["levels"]["level"]["choices"][0]["volts"] = 3.0
    c.save_recipe(pub, own["id"])
    got = c.recipe(own["id"], raw=True)
    assert got["levels"]["level"]["choices"][0]["volts"] == 3.0 and got["steps"][0]["settings"]["thd"]["outW"] == {"level": "W"}
    assert got["steps"][0]["name"] == "At {level}"
    c.save_recipe(dict(c.recipe(own["id"]), picks={"level": "1w"}), own["id"])
    got = c.recipe(own["id"], raw=True)
    assert got["steps"][0]["settings"]["thd"]["outW"] == {"level": "W"} and got["steps"][0]["name"] == "At {level}"
    assert c.recipe(own["id"], levels={"level": "1w"})["steps"][0]["name"] == "At 1 W"
    edited = c.recipe(own["id"])
    edited["steps"][0]["settings"]["thd"]["outW"]["dB"] = -3                             # the token itself edited: kept, as a token of one's own
    c.save_recipe(edited, own["id"])
    got = c.recipe(own["id"], raw=True)
    assert got["steps"][0]["settings"]["thd"]["outW"] == {"level": "W", "dB": -3} and got["steps"][0]["name"] == "At {level}"


def test_the_change_summary_gives_a_limit_in_its_own_unit_and_a_level_s_default_by_its_label(app):
    c, ctl, tmp = app
    snr = {"name": "S/N", "steps": [{"meas": "noise", "base": "defaults", "limit": 85, "settings": {"noise": {"grade": "S/N against the reference"}}}]}
    lim = next(e for e in c.check_recipe(snr)["changes"]["fromDefaults"] if e["key"] == "limit")
    assert lim["unit"] == "dB" and lim["text"] == "Noise & hum, step 1: limit 85 dB (the app’s default is -110 dB)"
    level = dict(snr, steps=[dict(snr["steps"][0], settings={})])
    assert next(e for e in c.check_recipe(level)["changes"]["fromDefaults"] if e["key"] == "limit")["unit"] == "dBV"
    mine = c.save_recipe(MINE)
    edited = copy.deepcopy(MINE)
    edited["levels"]["level"]["default"] = "third"
    r = c.check_recipe(edited, original=mine["id"], editing=mine["id"])["changes"]["fromOriginal"]["recipe"]
    assert [x["text"] for x in r] == ["Level “Measurement level”, its default: was “1 W”, now “A third of the rated power”"]
    assert (r[0]["was"], r[0]["now"]) == ("1w", "third")
