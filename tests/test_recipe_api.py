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
from app import engine as E  # noqa: E402
from app import recipes as RC  # noqa: E402
from app import settings as ST  # noqa: E402
import older_sequence  # noqa: E402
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
BY = "the sequence API test, on the simulated analyzer"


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
    raise AssertionError("the sequence never ended")


def device_project(c, ctl, name="Levels", **session):
    c.new_project(name)
    c.edit_project(**dict({"dut": "device", "device": "An amplifier", "load": 8.0}, **session))
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)


# a project page as 0.58.1 and earlier left it after a run: the load a step connected, the rating still into the one named with
# it (-1: none named). A run puts the page back since; a project saved then still opens so
def left_on_the_page(ctl, load, rated_load):
    ctl.patch_settings({"session": {"load": load, "loadWatts": 0.0, "ratedLoad": rated_load}})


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
    e = refused(c.save_recipe, {"name": "Analyzer baseline", "steps": [{"meas": "thd"}]}, "my-amp")        # PUT changing the name to one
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
    assert mine["picks"] == {"level": "1w", "level4": "same-power"} and mine["levelText"] == {"level": "1 W", "level4": "1 W (same power as 8 Ω)"}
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
    assert away[0]["text"] == "FFT size: 65536 (Default: 131072)" and away[0]["inEffect"] is True
    assert (away[0]["main"], away[0]["aside"], away[0]["step"], away[0]["meas"]) == ("FFT size: 65536", "Default: 131072", 0, "thd")
    assert away[2]["text"] == "Limit check: Off (Default: project limit)"
    assert away[1]["inEffect"] is False and away[1]["text"].endswith(" · No effect as set)")      # the output level, with the level set at the generator
    copy_ = c.recipe("analyzer", raw=True)
    draft = dict(copy.deepcopy(copy_), name="Analyzer baseline, copy")
    r = c.check_recipe(draft, original="analyzer")["changes"]
    assert r["counts"]["fromDefaults"] > 0 and r["counts"]["fromOriginal"] == 1              # a copy's new name is listed, as the Guide says
    assert r["fromOriginal"]["recipe"] == [{"field": "name", "was": "Analyzer baseline", "now": "Analyzer baseline, copy",
                                            "main": "Name: “Analyzer baseline, copy”", "aside": "Was: “Analyzer baseline”",
                                            "text": "Name: “Analyzer baseline, copy” (Was: “Analyzer baseline”)"}]
    draft["steps"][1]["settings"]["thd"]["fft"] = 65536
    del draft["steps"][2]
    r = c.check_recipe(draft, original="analyzer")["changes"]
    assert r["counts"]["fromOriginal"] == 3 and [s["change"] for s in r["fromOriginal"]["steps"]] == ["changed", "removed"]
    assert r["fromOriginal"]["steps"][0]["fields"][0]["text"] == "FFT size: 65536 (Was: 131072)"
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
def test_every_step_starts_from_the_app_s_defaults_whatever_the_page_holds(app):
    c, ctl, tmp = app
    device_project(c, ctl)
    c.set(thd={"win": "Flat top", "avg": 4, "freq": 2000.0})                          # the page, left changed
    r = c.save_recipe({"name": "Defaults", "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "base": "defaults", "settings": {"thd": {"fft": 8192, "range": "Auto", "xtalk": "Off"}}},
        {"meas": "thd", "settings": {"thd": {"fft": 8192, "range": "Auto", "xtalk": "Off"}}}]})
    assert all("base" not in st for st in r["steps"])                                   # (read, never written: 0.57.0)
    j = c.run_recipe(r["id"], wait=True, timeout=300)
    assert j["state"] == "done", j.get("error")
    first, second = (c.run_record(x)["settings"]["thd"] for x in j["runIds"])
    d = ST.defaults()["thd"]
    assert (first["win"], first["avg"], first["freq"], first["fft"]) == (d["win"], d["avg"], d["freq"], 8192)
    assert (second["win"], second["avg"]) == (d["win"], d["avg"])
    assert second["freq"] == d["freq"]


def test_a_recipe_runs_at_the_level_chosen_and_says_so(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=0.0)
    mine = c.save_recipe(MINE)
    cp = c.copy_recipe(mine["id"], "Mine at 2.83 V")
    job = ctl.run_recipe(cp["id"], levels={"level": "2.83v"})
    # an entry held the same as another level says what it comes to, then its rule (Scheme B, 17 Nov 2026)
    assert job["recipe"]["levels"] == {"level": "2.83 V", "level4": "1 W (same power as 8 Ω)"}
    assert [s["name"] for s in job["recipe"]["steps"]] == ["Gain and distortion at 2.83 V", "Into 4 Ω at 1 W (same power as 8 Ω)"]
    j = through(ctl, job, {"Mains volts": "230 V"})
    assert j["state"] == "done", j.get("error")
    recs = [ctl.run_record(x) for x in j["runIds"]]
    assert [r["settings"]["thd"]["outW"] for r in recs] == [1.001, 1.001]               # 2.83 V into 8 Ω; the same power into 4 Ω
    assert [r["settings"]["session"]["load"] for r in recs] == [8.0, 4.0]
    assert recs[0]["recipe"]["levels"] == {"level": "2.83 V", "level4": "1 W (same power as 8 Ω)"} and recs[0]["recipe"]["stepName"] == "Gain and distortion at 2.83 V"
    kept = c.recipe_runs()[-1]
    assert kept["levels"] == {"level": "2.83 V", "level4": "1 W (same power as 8 Ω)"} and kept["picks"] == {"level": "2.83v", "level4": "same-power"}
    assert c.state()["recipeRuns"][-1]["picks"]["level"] == "2.83v"
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, ctl.run_recipe(cp["id"], levels={"level": "2.83v", "level4": "same-voltage"}), {"Mains volts": "230 V"})
    assert j["state"] == "done" and [ctl.run_record(x)["settings"]["thd"]["outW"] for x in j["runIds"]] == [1.001, 2.002]     # 2.83 V into 4 Ω
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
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
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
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
    del d["settings"]["session"]["ratedLoad"]                                              # (as a project of that time: it had none)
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
    assert "session.kind: no sequence 'a-recipe-from-elsewhere' here" in got["ignored"] and c.settings()["session"]["kind"] == ""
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
    ctl.patch_settings({"limits": {"on": True}})           # shown: step 2 is graded against the project's limit, step 1's
    mine = c.save_recipe(MINE)
    e = refused(c.run_recipe, mine["id"], every="nope")
    assert (e.status, e.code) == (400, "bad_level") and "level (Measurement level), level4 (Into 4 Ω)" in e.message
    job = c.run_recipe(mine["id"], every="level")
    # decision W-14: 2.83 V into the project's 8 Ω is 1 W again (every step plays what the 1 W round plays, to within
    # 0.03 dB), so its round is left out and said; the series' `of` counts the rounds actually run
    assert job["series"] == {"level": "level", "index": 0, "of": 2, "entries": ["1 W", "a third of rated power"],
                             "skipped": [{"entry": "2.83 V", "same": "1 W"}], "once": [None, None],     # both steps follow the level
                             "referred": [None, None]}
    assert job["recipe"]["note"] == "2.83 V was left out: on this project it comes to the same level as 1 W."
    assert job["recipe"]["levels"]["level"] == "1 W" and len(job["measurements"]) == 4
    first = job["recipe"]["run"]
    j = through(ctl, job, {"Mains volts": "230 V"})
    assert j["state"] == "done", j.get("error")
    assert j["series"]["index"] == 1 and j["recipe"]["levels"]["level"] == "a third of rated power" and j["recipe"]["run"] != first
    assert j["recipe"]["note"] == "2.83 V was left out: on this project it comes to the same level as 1 W."
    assert len(j["runIds"]) == 4 and len(j["results"]) == 4                      # every round's rows, each saying its round and level
    assert [(r["pass"], r["level"], r["step"]) for r in j["results"]] == [(p, w, k) for p, w in enumerate(["1 W", "a third of rated power"]) for k in (0, 1)]
    assert [r["runId"] for r in j["results"]] == j["runIds"] and all(r["graded"] is True for r in j["results"])
    runs = c.recipe_runs()[-2:]
    assert [r["levels"]["level"] for r in runs] == ["1 W", "a third of rated power"]
    assert [r["series"]["index"] for r in runs] == [0, 1] and all(r["series"]["of"] == 2 and r["state"] == "done" and r["finished"] for r in runs)
    assert all(r["series"]["skipped"] == [{"entry": "2.83 V", "same": "1 W"}] for r in runs)
    assert [r["id"] for r in runs] == [first, runs[1]["id"]] and len({r["id"] for r in runs}) == 2
    assert [r["job"] for r in runs] == [j["id"]] * 2
    recs = [ctl.run_record(x) for x in j["runIds"]]
    assert [r["settings"]["thd"]["outW"] for r in recs] == [1.0, 1.0, 2.0, 2.0]                          # 1 W; a third of 6 W
    assert [r["settings"]["session"]["load"] for r in recs] == [8.0, 4.0] * 2                             # each round starts from the 8 Ω the job started with
    assert [r["recipe"]["run"] for r in recs] == [runs[0]["id"]] * 2 + [runs[1]["id"]] * 2
    assert all(r["answers"] == {"Mains volts": "230 V"} for r in runs)
    # each round keeps its own start, once the round before it has ended
    assert runs[0]["started"] == j["created"] and runs[0]["started"] < runs[1]["started"]
    assert runs[0]["finished"] <= runs[1]["started"]
    # the load each step had connected is on its run, and the runs index tells the recipe's runs and rounds apart
    assert [r["load"] for r in recs] == [8.0, 4.0] * 2 and [r["recipe"]["pass"] for r in recs] == [0, 0, 1, 1]
    listed = {r["id"]: r for r in c.runs()}
    assert listed[j["runIds"][3]]["load"] == 4.0
    assert listed[j["runIds"][3]]["recipe"] == {"id": mine["id"], "run": runs[1]["id"], "step": 1, "pass": 1, "level": "a third of rated power"}
    from app.report import _run_name
    assert _run_name(recs[3]) == f"{j['runIds'][3]} · 4 Ω"                     # a report's title for the run says its load
    # the log closes the series with how it ended, what it counted and the recipe runs it was kept as
    start = [e["text"] for e in c.log() if e["text"].startswith("Sequence started: My valve amplifier")][-1]
    assert "at every level in turn (Measurement level): 2 rounds of its 3 entries, the first at 1 W" in start
    assert "2.83 V was left out" in start
    end = [e for e in c.log() if e["text"].startswith("Sequence done: My valve amplifier at every level in turn")][-1]
    assert end["job"] == j["id"] and all(f"{r['id']} at {r['levels']['level']}, done" in end["text"] for r in runs)
    assert "2 of 2 rounds saved" in end["text"] and "4 steps passed, 0 failed" in end["text"]
    # an entry the project can't give is refused before anything plays, naming it
    c.edit_project(rated=0.0, load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    e = refused(c.run_recipe, mine["id"], every="level")
    assert (e.status, e.code) == (409, "level_unmet") and "a third of rated power" in e.message and c.status()["armed"] is False
    # a pass that stops at a failed step is kept as stopped, and the next pass still runs
    c.edit_project(rated=6.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    strict = copy.deepcopy(MINE)
    strict["name"] = "Strict"
    strict["steps"][0]["limit"] = -200
    strict["steps"][0]["onFail"] = "stop"
    sid = c.save_recipe(strict)["id"]
    j = through(ctl, c.run_recipe(sid, every="level"), {"Mains volts": "230 V"})
    assert j["state"] == "done" and len(j["runIds"]) == 2                     # two rounds: 2.83 V is 1 W again (W-14)
    runs = c.recipe_runs()[-2:]
    assert [r["state"] for r in runs] == ["stopped", "stopped"] and [r["steps"][1]["state"] for r in runs] == ["not run", "not run"]
    assert all("failed its limit" in (r["note"] or "") for r in runs)
    # a single run that stops at a failed step is kept stopped too, and the log's closing line says so
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(sid, every=False), {"Mains volts": "230 V"})
    one = c.recipe_runs()[-1]
    assert j["state"] == "done" and one["state"] == "stopped" and [s["state"] for s in one["steps"]] == ["done", "not run"]
    assert "Stopped after step 1" in one["note"] and one["passed"] == 0 and one["failed"] == 1
    assert f"Sequence stopped: Strict, 1 of 2 steps run, 0 passed, 1 failed; saved as {one['id']}" in [e["text"] for e in c.log()[-4:]]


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
    assert any(x["field"] == "every" and x["text"].startswith("Run at every level in turn: off (Was: ") for x in chg["changes"]["fromOriginal"]["recipe"]), chg["changes"]["fromOriginal"]
    job = c.run_recipe(mine["id"])                                                        # not said: as the recipe asks
    assert job["series"]["of"] == 2                                                       # 2.83 V is 1 W into 8 Ω: left out (W-14)
    j = through(ctl, job, {"Mains volts": "230 V"})
    assert j["state"] == "done" and len(j["runIds"]) == 4
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    job = c.run_recipe(mine["id"], every=False)                                           # said otherwise: once, at the pick
    assert "series" not in job
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)


def test_a_step_that_can_t_run_is_kept_as_such_and_the_rest_of_the_run_goes_on(app):
    """Decision W-07 (this test was "a pass that can't run ends as failed"): a step the ceiling refuses is kept as
    couldn't run, with its reason, and the rest of the run goes on, in a single run as in a round of a series; the run
    ends done with a note counting the steps that couldn't run, and failed when none ran."""
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    hot = copy.deepcopy(MINE)
    hot["name"] = "Hot"
    entry = {w: {"id": w, "label": w.replace("w", " W"), "short": w.replace("w", " W"), "watts": float(w[:-1])} for w in ("1w", "20w", "30w", "40w", "0.5w")}
    # 20 W into 8 Ω is 12.6 V out, +2 dBV at the generator: above the 0 dBV ceiling; into 4 Ω (step 2) it is 8.9 V, -1 dBV
    hot["levels"]["level"]["choices"] = [entry["1w"], entry["20w"], entry["0.5w"]]
    hot["levels"]["level"]["default"] = "1w"
    hid = c.save_recipe(hot)["id"]
    j = through(ctl, c.run_recipe(hid, every="level"), {"Mains volts": "230 V"})
    note = j["recipe"]["note"] or ""
    # the rounds run from the lowest level to the highest (R3's second pass, (d)): 20 W last; its first step, worked out
    # with the gain measured so far before its question was put (c), couldn't run, and nothing was asked for it
    # the round went on past it: counted as the Recipes card counts it (done, 1 of 2 ran), never as one that couldn't run
    # through, which is a round where not one step could (the final pass's runs check)
    assert j["state"] == "done" and note.startswith("1 of 3 rounds went on past steps that couldn't run: Round 3 of 3, at 20 W: 1 of 2 steps couldn't run: "
                                                    "Step 1, Gain and distortion at 20 W: ") and "ceiling" in note, note
    assert "as the gain measured so far reads +20.00 dB" in note and note.endswith("Nothing was asked for it, and nothing played.")
    runs = c.recipe_runs()[-3:]
    assert [r["state"] for r in runs] == ["done", "done", "done"] and [r["levels"]["level"] for r in runs] == ["0.5 W", "1 W", "20 W"]
    assert [s["state"] for s in runs[2]["steps"]] == ["failed", "done"] and "ceiling" in runs[2]["steps"][0]["why"]
    assert runs[2]["note"].startswith("1 of 2 steps couldn't run: Step 1, Gain and distortion at 20 W: ") and runs[2]["note"].lower().count("step 1,") == 1
    assert not runs[1].get("note") and not runs[0].get("note")                    # the series' note is the job's, not a round's
    assert len(j["runIds"]) == 5 and c.status()["armed"] is False
    end = [e for e in c.log() if e["text"].startswith("Sequence done: Hot at every level in turn")][-1]["text"]
    assert f"{runs[2]['id']} at 20 W, done" in end and "1 of 3 rounds went on past steps that couldn't run" in end
    assert "couldn't run through" not in end
    # a round that went on past a step that couldn't run never reads a plain done in the log either (R5), and its reasons
    # are run together without ".; "
    assert f"{runs[2]['id']} at 20 W, done, 1 of 2 ran" in end and ".; " not in end                 # the last round named: no ";" after it
    # the last round with a step that couldn't run, or more than one round: each keeps its own reason, the job's note counts them
    for name, picks, count, states in (("Hot last", ["1w", "20w"], "1 of 2", ["done", "done"]),
                                       ("Hot two", ["1w", "20w", "40w"], "2 of 3", ["done", "done", "failed"])):
        hot["levels"]["level"]["choices"] = [entry[k] for k in picks]
        hot["name"] = name
        hid = c.save_recipe(hot)["id"]
        c.edit_project(load=8.0)
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        j = through(ctl, c.run_recipe(hid, every="level"), {"Mains volts": "230 V"})
        runs = c.recipe_runs()[-len(picks):]
        assert j["state"] == "done" and [r["state"] for r in runs] == states, name
        note = j["recipe"]["note"]
        assert note.startswith(f"1 of {len(picks)} rounds went on past steps that couldn't run: Round 2 of {len(picks)}, at 20 W"), note
        # the 40 W round, where not one step could run (kept failed), couldn't run through: said after
        whole = " 1 of 3 rounds couldn't run through: Round 3 of 3, at 40 W: 2 of 2 steps couldn't run: "
        assert (whole in note) == (picks[-1] == "40w"), note
        assert int(count.split()[0]) == 1 + (whole in note)                       # the rounds with a step that couldn't run, both kinds
        n = 2 if picks[-1] == "40w" else 1                                          # 40 W can't run into 4 Ω either
        assert runs[-1]["note"].startswith(f"{n} of 2 steps couldn't run: Step 1, ")
        assert "couldn't run through" not in runs[-1]["note"] and j["error"] is None
    # not one step of any round could run: the series failed, the note and the error saying why
    hot["levels"]["level"]["choices"] = [entry["30w"], entry["40w"]]               # 30 W into 4 Ω is 11 V: +0.8 dBV at the generator
    hot["levels"]["level"]["default"] = "30w"
    hot["name"] = "Hot all"
    hid = c.save_recipe(hot)["id"]
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(hid, every="level"), {"Mains volts": "230 V"})
    runs = c.recipe_runs()[-2:]
    assert j["state"] == "failed" and [r["state"] for r in runs] == ["failed", "failed"] and j["runIds"] == []
    assert j["recipe"]["note"].startswith("2 of 2 rounds couldn't run through") and j["error"] == j["recipe"]["note"]
    assert any(e["text"].startswith("Sequence failed: Hot all at every level in turn, 2 of 2 rounds saved") for e in c.log()[-4:])
    # a single run: none of its steps could run, so it failed, naming each step once
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(hid, every=False), {"Mains volts": "230 V"})
    assert j["state"] == "failed" and j["error"].startswith("2 of 2 steps couldn't run: Step 1, Gain and distortion at 30 W: ")
    assert j["error"].lower().count("step 1,") == 1 and "; Step 2, Into 4 Ω at 30 W (same power as 8 Ω): " in j["error"]
    assert c.recipe_runs()[-1]["note"] == j["error"] and [s["state"] for s in c.recipe_runs()[-1]["steps"]] == ["failed", "failed"]
    # a single run with one step that can't run (20 W, a value of one's own): kept as such, and the next step still ran
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(hid, levels={"level": 20.0}, every=False), {"Mains volts": "230 V"})
    one = c.recipe_runs()[-1]
    assert j["state"] == "done" and j["error"] is None and [s["state"] for s in one["steps"]] == ["failed", "done"]
    assert j["recipe"]["note"] == one["note"] and one["note"].startswith("1 of 2 steps couldn't run: Step 1, Gain and distortion at 20 W: ")
    assert len(j["runIds"]) == 1 and one["steps"][1]["runId"] == j["runIds"][0]
    assert any(e["text"].startswith(f"Sequence done: Hot all, 1 of 2 steps run, ") and "1 of 2 steps couldn't run" in e["text"] for e in c.log()[-4:])


def test_a_level_within_a_tenth_of_a_db_of_the_ceiling_plays_at_the_ceiling():
    """Decision W-07: a unity-gain stage reading a hair under 0 dB asked for 1 V out takes the generator a hundredth of a
    dB over the 0 dBV ceiling: within 0.1 dB, it plays at the ceiling; further over, it is refused as before."""
    from app import engine as E
    d = {"targetDbv": 0.0, "text": "1 V", "ceilingDbv": 0.0}
    assert E.drive_generator(d, {"gainDb": {"L": -0.01, "R": -0.02}, "probeDbv": -40.0}) == 0.0
    assert E.drive_generator(d, {"gainDb": {"L": -0.0999}, "probeDbv": -40.0}) == 0.0
    assert E.drive_generator(d, {"gainDb": {"L": 3.0}, "probeDbv": -40.0}) == -3.0
    with pytest.raises(E.MeasureError) as e:
        E.drive_generator(d, {"gainDb": {"L": -0.2}, "probeDbv": -40.0})
    assert "+0.20 dBV at the device" in str(e.value) and "ceiling" in str(e.value)
    assert E.at_ceiling(0.05, 0.0) == 0.0 and E.at_ceiling(-1.0, 0.0) == -1.0 and E.at_ceiling(0.11, 0.0) is None


def test_a_step_that_can_t_run_is_named_once_and_a_withdrawn_hookup_is_said_in_words(app):
    c, ctl, tmp = app
    c.new_project("Loud", dut="none")
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    # an output level the generator can reach only above the ceiling: found when the step runs, after its probe (an
    # input level above it is refused before anything plays: test_a_run_that_can_t_finish_is_refused_before_anything_is_asked)
    loud = c.save_recipe({"name": "Loud output", "session": {"dut": "none"},
                          "levels": {"level": {"label": "Output level", "side": "output", "default": "low", "choices": [
                              {"id": "low", "label": "1 V", "short": "1 V", "volts": 1.0},
                              {"id": "high", "label": "20 V", "short": "20 V", "volts": 20.0}]}},
                          "steps": [{"meas": "thd", "name": "Distortion at {level}",
                                     "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto"}}}]})
    # the step's setup refuses the level and names the step: the round's note names it once all the same (decision W-07:
    # the step is kept as couldn't run, and with no other step the round failed). An output level: the ceiling is known
    # only once the probe has read the gain, so this is found at the step, not up front.
    j = through(ctl, c.run_recipe(loud["id"], every="level"))
    kept = c.recipe_runs()[-1]
    note = kept["note"]
    assert j["state"] == "done" and kept["state"] == "failed" and note.startswith("1 of 1 step couldn't run: Step 1, Distortion at 20 V: ") and "ceiling" in note
    assert note.lower().count("step 1,") == 1 and note.count("Distortion at 20 V") == 1
    assert j["recipe"]["note"].startswith("1 of 2 rounds couldn't run through: Round 2 of 2, at 20 V: 1 of 1 step couldn't run: ")
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(loud["id"], levels={"level": "high"}))
    assert j["state"] == "failed" and j["error"].startswith("1 of 1 step couldn't run: Step 1, Distortion at 20 V: ") and j["error"].lower().count("step 1,") == 1
    # a hookup withdrawn before a step that plays: said for the person at the bench, no routes in it
    from app import engine as E
    from app.controller import Job
    ctl.revoke_hookup()
    step = RC.check({"name": "One", "steps": [{"meas": "thd", "name": "A tone"}]})["steps"][0]
    from app.controller import _HookupLost
    job = Job("j9999", "recipe", ["thd"])
    job.recipe = {"id": "one", "name": "One", "steps": [step, step]}
    with pytest.raises(E.MeasureError) as e:
        ctl._recipe_step_setup(job, ctl.qa, 1, step)
    assert str(e.value).startswith("Step 2, A tone: the hookup isn't confirmed") and "/api/" not in str(e.value) and "Confirm the hookup" in str(e.value)
    assert isinstance(e.value, _HookupLost)                                       # it ends the job: nothing more may play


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
    assert "the entry “1 W” is a power" in e.message and "worked out as the device's input from step 1" in e.message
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
    assert r["steps"][0]["why"]["thd"]["outW"].startswith("the sequence's levels can't be worked out: ")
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
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    mine = c.save_recipe({"name": "A watt in volts", "levels": ONE_WATT,
                          "steps": [{"meas": "thd", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}}]})
    e = refused(c.run_recipe, mine["id"])
    assert (e.status, e.code) == (409, "level_unmet") and e.message == ("Step 1, Level & distortion: 1 W needs the load on the device's "
                                                                       "output: name it on the Project page, or choose a level in volts")
    # decision 28: one missing-load message, nothing connected or a device with no load alike (it said "and it says no
    # device is connected" here before)
    assert c.check_recipe(c.recipe(mine["id"], raw=True))["steps"][0]["preview"] == {"thd": {"outV": None}}


def test_every_on_the_run_call_is_as_strict_as_the_file_and_a_pick_sent_for_it_is_checked(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    plain = c.save_recipe({"name": "Plain", "steps": [{"meas": "thd", "settings": {"thd": {"fft": 8192}}}]})
    e = refused(c.run_recipe, plain["id"], every=True)
    assert (e.status, e.code) == (400, "bad_level") and "has no levels" in e.message
    mine = c.save_recipe(MINE)
    e = refused(c.run_recipe, mine["id"], every="level", levels={"level": "no-such-choice"})
    assert (e.status, e.code) == (400, "bad_level") and "no entry 'no-such-choice'" in e.message
    e = refused(c.run_recipe, mine["id"], every="level", levels={"level": 5000})
    assert (e.status, e.code) == (400, "bad_level") and "outside" in e.message
    def started(levels):
        job = ctl.run_recipe(mine["id"], show=False, every="level", levels=levels)
        ctl.cancel_job(job["id"])
        ctl.wait_job(job["id"], 60)
        c.confirm_hookup(key=c.hookup()["key"], by=BY)                    # a run cancelled after its first step asked withdraws the hookup, rightly
        return job, next(x["text"] for x in c.log() if x.get("job") == job["id"] and x["text"].startswith("Sequence started"))
    job, line = started({"level": "2.83v"})
    assert job["series"]["entries"] == ["1 W", "a third of rated power"]                    # 2.83 V is 1 W into 8 Ω (W-14)
    assert job["series"]["skipped"] == [{"entry": "2.83 V", "same": "1 W"}]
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
    assert errs["bad_recipe"][0] == "400" and errs["bad_level"][1].startswith("every names a level the sequence offers")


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
    # (what Reset all puts back is the project's limit, whose figure hangs on the project and on the steps before: not named)
    assert lim["unit"] == "dB" and (lim["main"], lim["aside"], lim["text"]) == ("Limit: 85 dB", "Default: project limit", "Limit: 85 dB (Default: project limit)")
    level = dict(snr, steps=[dict(snr["steps"][0], settings={}, limit=-100)])
    lim = next(e for e in c.check_recipe(level)["changes"]["fromDefaults"] if e["key"] == "limit")
    assert lim["unit"] == "dBV" and (lim["aside"], lim["text"]) == ("Default: project limit", "Limit: −100 dBV (Default: project limit)")
    mine = c.save_recipe(MINE)
    edited = copy.deepcopy(MINE)
    edited["levels"]["level"]["default"] = "third"
    r = c.check_recipe(edited, original=mine["id"], editing=mine["id"])["changes"]["fromOriginal"]["recipe"]
    assert [x["text"] for x in r] == ["Level “Measurement level”, default entry: “A third of the rated power” (Was: “1 W”)"]
    assert (r[0]["was"], r[0]["now"]) == ("1w", "third")


# -- 16 Nov 2026: decisions 10, 14, 18, 20, 21, 22, 25, 26 ---------------------------------------------------
def test_saving_refuses_a_value_that_doesn_t_fit_its_setting(app):
    """Decision 10 (W-18): a recipe whose check reports problems is refused when saved or imported, naming the first."""
    c, ctl, tmp = app
    bad = {"name": "Odd FFT", "steps": [{"meas": "noise"}, {"meas": "thd", "settings": {"thd": {"fft": 12345, "freq": -5}}}]}
    ch = c.check_recipe(bad)
    assert ch["ok"] is False and ch["problem"] is None and [p["key"] for p in ch["problems"]] == ["fft", "freq"]
    e = refused(c.save_recipe, bad)
    assert (e.status, e.code) == (400, "bad_recipe") and e.message.startswith("step 2: thd.fft: choose one of")
    assert (e.body["step"], e.body["field"]) == (1, "settings") and not (tmp / "cfg" / "recipes" / "odd-fft.json").exists()
    (tmp / "odd.json").write_text(json.dumps(bad))
    assert refused(c.import_recipe, str(tmp / "odd.json")).code == "bad_recipe"
    assert c.import_recipe(str(tmp / "odd.json"), save=False)["recipe"]["name"] == "Odd FFT"      # only read: the creator shows the problems


def test_a_run_that_can_t_finish_is_refused_before_anything_is_asked(app):
    """Decisions 10 and 21 (W-18, F3): every step's settings and levels are worked out against the project before the first
    prompt: what the project can't give is 409 level_unmet, a setting that doesn't fit as worked out 409 step_unfit, each
    naming the step (and carrying it, from 0); nothing plays and nothing is asked."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=0.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)

    def unfit(recipe, **kw):
        r = c.save_recipe(dict(recipe, name=recipe.get("name") or "Unfit"), if_exists="replace")
        e = refused(c.run_recipe, r["id"], **kw)
        assert c.state()["job"] is None and c.status()["armed"] is False and ctl.hookup_info()["confirmed"], e.message
        return e
    first = {"meas": "noise", "name": "Quiet first"}
    e = unfit({"steps": [first, {"meas": "zout", "name": "Second load", "settings": {"zout": {"load2": {"timesLoad": 2}}}}]})
    assert (e.status, e.code, e.body["step"]) == (409, "level_unmet", 1)
    assert e.message == "Step 2, Second load: “Second load” (twice the load) needs the load on the device's output: name it on the Project page"
    e = unfit({"steps": [first, {"meas": "thd", "name": "A watt", "settings": {"thd": {"drive": "Output watts", "outW": 1.0}}}]})
    assert (e.code, e.message) == ("level_unmet", "Step 2, A watt: 1 W needs the load on the device's output: name it on the "
                                                  "Project page, or choose a level in volts")                 # said as the recipe's own are
    e = unfit({"steps": [first, {"meas": "tvl", "name": "Sweep", "settings": {"tvl": {"drive": "Output watts", "toW": {"inputMax": True}}}}]})
    assert (e.code, e.message) == ("level_unmet", "Step 2, Sweep: “Stop DUT output level” (the most the analyzer's inputs allow in watts) "
                                                  "needs the load on the device's output: name it on the Project page")
    e = unfit({"steps": [first, {"meas": "noise", "name": "SNR", "settings": {"noise": {"snrRef": {"ratedDbv": 0}}}}]})
    assert e.code == "level_unmet" and e.message == "Step 2, SNR: this step needs the rated output, and the Project page gives none"
    e = unfit({"steps": [first, {"meas": "noise", "name": "SNR", "settings": {"noise": {"snrRef": {"fromGain": {"mv": 5}}}}}]})
    assert e.code == "level_unmet" and "needs the device's gain from a Level & distortion step before it" in e.message
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)                                                                # the load is part of the hookup
    loud = {"name": "Loud input", "levels": {"level": {"label": "Input level", "side": "input", "default": "low", "choices": [
                {"id": "low", "label": "-10 dBV", "short": "-10 dBV", "dbv": -10.0}, {"id": "high", "label": "+10 dBV", "short": "+10 dBV", "dbv": 10.0}]}},
            "steps": [first, {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": dict(THD, drive="Generator", level={"level": "dBV"})}}]}
    e = unfit(loud, levels={"level": "high"})                                               # an input level above the ceiling: no probe needed to know
    assert (e.code, e.body["step"]) == ("step_unfit", 1) and e.message == "Step 2, Distortion at +10 dBV: thd.level: at most 0 dBV (the ceiling at the device)"
    e = unfit(loud, every="level")
    assert e.message.endswith("(the entry '+10 dBV' of a run at every level, round 2 of 2)")     # the rounds lowest first: its round
    e = unfit({"steps": [first, {"meas": "thd", "name": "A kilowatt", "settings": {"thd": {"drive": "Output watts", "outW": 1000.0}}}]})
    assert e.code == "step_unfit" and "126.5 V peak at the analyzer's inputs" in e.message
    # a preset that isn't there, named in a file of an earlier version
    e = refused(c.run_recipe, older_sequence.put(ctl, {"name": "Older", "steps": [first, {"meas": "thd", "name": "Set up", "preset": "Not saved"}]}), show=False)
    assert e.code == "step_unfit" and e.message == "Step 2, Set up: no preset “Not saved” for " + ST.TITLES["thd"] + "."
    # a level token with no effect as the preset sets the step up
    follows = {"name": "Follows", "levels": HALF, "steps": [first, {"meas": "thd", "name": "At {level}", "preset": "Out", "settings": {"thd": {"outV": {"level": "V"}}}}]}
    c.save_preset("thd", "Out", {"drive": "Generator"})
    e = refused(c.run_recipe, older_sequence.put(ctl, follows), show=False)
    assert e.code == "step_unfit" and e.message.startswith("Step 2, At 500 mV: thd.outV (DUT output voltage (RMS)) follows the sequence's level, but has no effect with "
                                                            "the step's other settings, so the step would play a different level: Level control is “Generator”")
    c.save_preset("thd", "Out", {"drive": "Output volts"})
    j = through(ctl, c.run_recipe(c.save_recipe(follows, if_exists="replace")["id"], show=False))
    assert j["state"] == "done", j.get("error")


def test_a_power_entry_keeps_its_power_into_another_load_and_the_rating_its_words(app):
    """R1 of the outside review (17 Nov 2026, a safety fault; this test held decision 22's rule before, a third of 6 W
    into 8 Ω played 4 V into the 4 Ω too, 4 W): a level taken from a rating in watts is that power into the load
    connected. Rated 6 W into 8 Ω, a third is 2 W: 4 V into 8 Ω and 2.83 V into the 4 Ω a later step connects, the check
    working out the same figures before the run; the rated form gives half the rated power, 3 W, into either. The S/N
    reference stays the rating's own 6.93 V (16.81 dBV), and after the recipe the Project page names the 8 Ω again. In a
    project an earlier version left at the 4 Ω, the rating reads "6 W into 8 Ω", and the person stating the load puts the
    rating into it."""
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    third = {"level": {"label": "Measurement level", "default": "third", "choices": [{"id": "third", "label": "A third of the rated power", "short": "a third", "rated": -4.7712}]}}
    two = {"name": "Two loads", "levels": third, "steps": [
        {"meas": "thd", "name": "Into 8 Ω", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "thd", "name": "Into 4 Ω", "load": 4, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "thd", "name": "Half into 4 Ω", "settings": {"thd": dict(THD, drive="Output watts", outW={"rated": -3.0103, "unit": "W"})}},
        {"meas": "noise", "name": "Noise", "settings": {"noise": {"grade": "S/N against the reference", "snrRef": {"ratedDbv": 0}}}}]}
    chk = c.check_recipe(two)
    assert [st["preview"].get("thd", {}).get("outV") for st in chk["steps"][:2]] == [4.0, 2.828]
    assert chk["steps"][2]["preview"]["thd"]["outW"] == 3.0 and chk["steps"][3]["preview"]["noise"]["snrRef"] == pytest.approx(16.81, abs=0.01)
    assert chk["worked"] == {"level": {"third": "2 W (4 V into 8 Ω, 2.83 V into 4 Ω)"}}
    r = c.save_recipe(two)
    j = through(ctl, c.run_recipe(r["id"], show=False))
    assert j["state"] == "done", j.get("error")
    runs = [ctl.run_record(x["runId"]) for x in c.recipe_runs()[-1]["steps"]]
    assert [x["settings"]["thd"]["outV"] for x in runs[:2]] == [4.0, 2.828]
    assert [x["settings"]["session"]["load"] for x in runs[:3]] == [8.0, 4.0, 4.0]
    for x in runs[:2]:                                                                       # 2 W into each load, as played
        assert x["results"]["channels"]["L"]["watts"] == pytest.approx(2.0, rel=0.05), x["settings"]["session"]["load"]
    assert runs[2]["settings"]["thd"]["outW"] == 3.0                                         # half of 6 W, into the 4 Ω (6 W before)
    assert runs[3]["settings"]["noise"]["snrRef"] == pytest.approx(16.81, abs=0.01) and runs[3]["results"]["rated"] == "6 W into 8 Ω"
    sess = ctl.settings["session"]
    assert (sess["load"], sess["ratedLoad"]) == (8.0, 0.0)
    assert {x["settings"]["session"]["ratedLoad"] for x in runs[1:]} == {8.0}
    left_on_the_page(ctl, 4.0, 8.0)
    # the 4 Ω left connected: the built-in recipes' entries from the rating say what they come to into it
    assert c.state()["recipeWorked"]["amp-solid"] == {"level": {"third": "2 W (2.83 V into 4 Ω)", "rated": "6 W (4.9 V into 4 Ω)"}}
    c.edit_project(load=4.0)                                         # the load shown, named (the final pass's review, S1): the rating is into it
    assert ctl.settings["session"]["ratedLoad"] == 0.0 and E.rated_text(ctl.settings) == "6 W into 4 Ω"
    c.edit_project(load=2.0)                                                                 # the person names another load: the rating is into it
    assert ctl.settings["session"]["ratedLoad"] == 0.0 and E.rated_text(ctl.settings) == "6 W into 2 Ω"
    c.edit_project(load=8.0)
    assert c.state()["recipeWorked"]["amp-solid"] == {"level": {"third": "2 W", "rated": "6 W"}}


NO_LOAD_LEVELS = {"level": {"label": "Measurement level", "default": "r", "choices": [
    {"id": "r", "label": "3 dB under the rated output", "short": "3 dB under rated", "rated": -3.0103, "else": {"volts": 1}},
    {"id": "t", "label": "A third of the rated power", "short": "a third of rated power", "rated": -4.7712}]}}


def test_a_watts_rating_with_no_load_named_is_put_into_no_load_a_step_connects(app):
    """Second pass of R1 (17 Nov 2026), the adversarial check's probe: a rating of 6 W with no load on the Project page,
    and a recipe whose steps connect 8 Ω and 4 Ω. The card said 1 V (the entry's else) while the run played 3 dB under
    6 W into each load, 4.9 V and 3.46 V: the first load a step connected stood in for the one the rating is into. No
    load a step connects stands in for it: the words, the check's preview and the run all say and play 1 V, the noise
    step's SNR takes its else and names no rating, an entry with no else is refused before anything plays (409
    level_unmet), and after the run the page names no load again. In a project an earlier version left at the 4 Ω, the
    rating is into no load still. The person naming a load on the Project page puts the rating into it, that one too."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=6.0)
    two = {"name": "No load named", "levels": NO_LOAD_LEVELS, "steps": [
        {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "noise", "name": "Noise", "settings": {"noise": {"grade": "S/N against the reference", "snrRef": {"ratedDbv": 0, "else": -20.0}}}}]}
    words = {"level": {"r": "1 V (125 mW into 8 Ω, 250 mW into 4 Ω)", "t": "needs the load"}}
    chk = c.check_recipe(two, levels={"level": "r"})
    assert chk["worked"] == words
    assert [st["preview"].get("thd", {}).get("outV") for st in chk["steps"][:2]] == [1.0, 1.0]
    assert chk["steps"][2]["preview"]["noise"]["snrRef"] == -20.0
    chk = c.check_recipe(two, levels={"level": "t"})
    assert [st["preview"]["thd"]["outV"] for st in chk["steps"][:2]] == [None, None]
    assert all("names no load to put them into" in st["why"]["thd"]["outV"] for st in chk["steps"][:2])
    r = c.save_recipe(two)
    assert c.state()["recipeWorked"][r["id"]] == words
    e = refused(c.run_recipe, r["id"], levels={"level": "t"})
    assert (e.status, e.code, e.body["step"]) == (409, "level_unmet", 0)
    assert e.message == ("Step 1, Into 8 Ω at a third of rated power: this level is set from the rated output, and the "
                         "Project page gives it in watts and names no load to put them into")
    j = through(ctl, c.run_recipe(r["id"], show=False, levels={"level": "r"}))
    assert j["state"] == "done", j.get("error")
    runs = [ctl.run_record(x["runId"]) for x in c.recipe_runs()[-1]["steps"]]
    assert [x["settings"]["session"]["load"] for x in runs] == [8.0, 4.0, 4.0]
    assert [x["settings"]["thd"]["outV"] for x in runs[:2]] == [1.0, 1.0]
    assert [x["results"]["channels"]["L"]["watts"] for x in runs[:2]] == [pytest.approx(0.125, rel=0.05), pytest.approx(0.25, rel=0.05)]
    assert runs[2]["settings"]["noise"]["snrRef"] == -20.0 and runs[2]["results"]["rated"] is None
    assert {x["settings"]["session"]["ratedLoad"] for x in runs} == {-1.0}
    sess = ctl.settings["session"]
    assert (sess["load"], sess["ratedLoad"]) == (0.0, 0.0) and c.state()["recipeWorked"][r["id"]] == words
    left_on_the_page(ctl, 4.0, -1.0)
    assert E.rated_text(ctl.settings) is None
    assert c.state()["recipeWorked"][r["id"]] == words                                     # the same words after the run
    assert c.state()["recipeWorked"]["amp-solid"] == {"level": {"third": "needs the load", "rated": "needs the load"}}
    c.confirm_hookup(key=c.hookup()["key"], by=BY)                                                                 # withdrawn by the load swaps
    e = refused(c.run_recipe, r["id"], levels={"level": "t"})                               # the 4 Ω left on doesn't stand in either
    assert (e.status, e.code) == (409, "level_unmet")
    c.edit_project(load=4.0)                                                                # the person names the load left on
    assert ctl.settings["session"]["ratedLoad"] == 0.0 and E.rated_text(ctl.settings) == "6 W into 4 Ω"
    assert c.state()["recipeWorked"]["amp-solid"] == {"level": {"third": "2 W", "rated": "6 W"}}


def test_a_series_with_no_load_named_plays_what_its_check_worked_out_in_every_round(app):
    """Second pass of R1 (17 Nov 2026), the adversarial check's series probe: a rating of 6 W with no load on the Project
    page, a first step that connects none and later ones that connect 8 Ω and 4 Ω, run at every level. The check worked
    the first step out into no load (the entry's else, 1 V) while round 2 found the 4 Ω round 1 left connected and put
    3 dB under 6 W into it. Every step at that entry plays 1 V, as the check and the card say, in whichever round it
    comes."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=6.0)
    lv = {"level": {"label": "Measurement level", "default": "w", "choices": [
        {"id": "w", "label": "2 V", "short": "2 V", "volts": 2.0}, NO_LOAD_LEVELS["level"]["choices"][0]]}}
    rec = {"name": "Series, no load named", "levels": lv, "steps": [
        {"meas": "thd", "name": "First at {level}", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}}]}
    want = {"2 V": [2.0, 2.0, 2.0], "3 dB under rated": [1.0, 1.0, 1.0]}
    for pick, words in (("w", "2 V"), ("r", "3 dB under rated")):
        assert [st["preview"]["thd"]["outV"] for st in c.check_recipe(rec, levels={"level": pick})["steps"]] == want[words]
    saved = c.save_recipe(rec)
    assert c.state()["recipeWorked"][saved["id"]] == {"level": {"r": "1 V (125 mW into 8 Ω, 250 mW into 4 Ω)"}}
    j = through(ctl, c.run_recipe(saved["id"], show=False, every="level"))
    assert j["state"] == "done", j.get("error")
    played: dict = {}                                                                     # by entry, whatever order the rounds run in
    for x in j["runIds"]:
        kept = ctl.run_record(x)
        played.setdefault(kept["recipe"]["stepName"].split(" at ")[-1], []).append(kept["settings"]["thd"]["outV"])
    assert played == want


def test_editing_the_rating_its_unit_or_what_is_connected_leaves_a_rating_into_none_until_a_load_is_named(app):
    """Second pass of R1, its review (17 Nov 2026): after a run with a rating of 50 W and no load named, the 4 Ω a step
    left on the Project page (0.58.1 and earlier) (the rating into none, ratedLoad -1) became the rating's load when the rating, its unit or
    what is connected was edited: "60 W into 4 Ω", and the card's words a third of 60 W into each load, though nobody
    named a load. Only naming one does: typing it, picking it from Saved loads, or Rated into (the load the page shows,
    sent again). Edits that touch none of these leave it as it was, as before."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=50.0)
    rec = {"name": "Leaves 4 Ω", "levels": NO_LOAD_LEVELS, "steps": [
        {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}}]}
    r = c.save_recipe(rec)
    j = through(ctl, c.run_recipe(r["id"], show=False, levels={"level": "r"}))
    assert j["state"] == "done", j.get("error")
    left_on_the_page(ctl, 4.0, -1.0)

    def rating():
        s = ctl.settings["session"]
        return s["load"], s["ratedLoad"], E.rated_text(ctl.settings), c.state()["recipeWorked"][r["id"]]["level"]["r"]
    assert rating() == (4.0, -1.0, None, "1 V (250 mW into 4 Ω)")
    for edit in ({"rated": 60.0}, {"ratedUnit": "mW"}, {"ratedUnit": "W"}, {"dut": "none"}, {"dut": "device"},
                 {"notes": "after the run"}, {"loadTol": 1.0}, {"rated": 60.0}):
        c.edit_project(**edit)
        assert rating() == (4.0, -1.0, None, "1 V (250 mW into 4 Ω)"), edit
    c.edit_project(ratedUnit="V")                                                            # volts need no load: the rating is read
    assert ctl.settings["session"]["ratedLoad"] == -1.0 and E.rated_text(ctl.settings) == "60 V"
    c.edit_project(ratedUnit="W")
    assert rating() == (4.0, -1.0, None, "1 V (250 mW into 4 Ω)")
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(r["id"], show=False, levels={"level": "r"}))               # still the else, never 30 W into 4 Ω
    assert j["state"] == "done", j.get("error")
    assert ctl.run_record(c.recipe_runs()[-1]["steps"][0]["runId"])["settings"]["thd"]["outV"] == 1.0
    c.edit_project(load=4.0)                                                                 # named: Rated into sends this
    assert rating() == (4.0, 0.0, "60 W into 4 Ω", "30 W")
    c.undo()
    assert rating() == (4.0, -1.0, None, "1 V (250 mW into 4 Ω)")
    c.edit_project(load=8.0)                                                                 # another load typed
    assert rating() == (8.0, 0.0, "60 W into 8 Ω", "30 W (11 V into 4 Ω)")
    c.edit_project(rated=40.0)                                                               # a load named: the rating follows the page, as before
    assert rating() == (8.0, 0.0, "40 W into 8 Ω", "20 W (8.94 V into 4 Ω)")


def test_editing_the_rating_while_a_step_s_load_is_on_the_page_keeps_the_rating_s_load(app):
    """Final pass, F4 (a ruling): after a recipe's step left 4 Ω on the Project page (0.58.1 and earlier), the rating of 6 W into the 8 Ω the
    page named stays into the 8 Ω; editing the rating moved it into the 4 Ω ("7 W into 4 Ω"), and the card's words, a
    third of it, with it, though nobody named that load. Editing the rating, its unit or what is connected keeps the
    rating's load; only the person naming a load changes it."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=6.0)
    r = c.save_recipe({"name": "Leaves 4 Ω", "steps": [
        {"meas": "thd", "name": "1 V into 4 Ω", "load": 4.0, "settings": {"thd": dict(THD, drive="Output volts", outV=1.0)}}]})
    assert through(ctl, c.run_recipe(r["id"], show=False))["state"] == "done"
    left_on_the_page(ctl, 4.0, 8.0)

    def rating():
        s = ctl.settings["session"]
        return s["load"], s["ratedLoad"], E.rated_text(ctl.settings), c.state()["recipeWorked"]["amp-solid"]["level"]["third"]
    assert rating() == (4.0, 8.0, "6 W into 8 Ω", "2 W (2.83 V into 4 Ω)")
    c.edit_project(rated=7.0)
    assert rating() == (4.0, 8.0, "7 W into 8 Ω", "2.33 W (3.06 V into 4 Ω)")                 # still into the 8 Ω named with it
    for edit in ({"ratedUnit": "mW"}, {"ratedUnit": "W"}, {"dut": "none"}, {"dut": "device"}, {"rated": 7.0}):
        c.edit_project(**edit)
        assert ctl.settings["session"]["ratedLoad"] == 8.0, edit
    assert rating() == (4.0, 8.0, "7 W into 8 Ω", "2.33 W (3.06 V into 4 Ω)")
    c.edit_project(load=16.0)                                                                  # the person names a load: the rating is into it
    assert rating() == (16.0, 0.0, "7 W into 16 Ω", "2.33 W")


def test_naming_the_load_a_step_left_on_the_page_puts_the_rating_into_it(app):
    """The final pass's review (S1): once a step left 4 Ω on the Project page with the rating into the 8 Ω named with it,
    sending the 4 Ω shown (picking it from Saved loads, or the window's Rated into button) kept the rating into 8 Ω, though
    the hint says naming a load puts the rating into it; the only way was to name another load, then 4 Ω. Sending
    session.load names it, the one shown too; editing the rating still doesn't."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=6.0)
    r = c.save_recipe({"name": "Leaves 4 Ω", "steps": [
        {"meas": "thd", "name": "1 V into 4 Ω", "load": 4.0, "settings": {"thd": dict(THD, drive="Output volts", outV=1.0)}}]})
    assert through(ctl, c.run_recipe(r["id"], show=False))["state"] == "done"
    left_on_the_page(ctl, 4.0, 8.0)
    c.edit_project(rated=7.0)
    s = ctl.settings["session"]
    assert (s["load"], s["ratedLoad"], E.rated_text(ctl.settings)) == (4.0, 8.0, "7 W into 8 Ω")
    c.edit_project(load=4.0)                                                                   # the one shown, named
    s = ctl.settings["session"]
    assert (s["load"], s["ratedLoad"], E.rated_text(ctl.settings)) == (4.0, 0.0, "7 W into 4 Ω")


def test_while_a_recipe_runs_the_rating_its_unit_the_load_and_what_is_connected_stay_as_its_run_was_checked(app):
    """Final pass, L4 (a ruling): the check before anything plays works every step out from the Project page's rating,
    its unit, the load it is into, the load on the output and what's connected, so while the recipe runs none of them
    can be changed (409 busy, through the project's fields and the settings alike), nor any other setting that a run puts
    back when it ends (the owner, issue #6: tests/test_pages_after_sequence.py), as Undo isn't offered then either. The
    project's labels may still be typed, and the load a step connects is the run's own change. Once the run ends (or is
    stopped) they can be changed again."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=6.0)
    out = {"thd": dict(THD, drive="Output volts", outV=1.0)}
    r = c.save_recipe({"name": "Waits, then into 4 Ω", "steps": [
        {"meas": "thd", "name": "1 V", "ask": "Ready? Then Continue.", "settings": out},
        {"meas": "thd", "name": "1 V into 4 Ω", "load": 4.0, "settings": out}]})
    job = c.run_recipe(r["id"], wait=True, timeout=120, show=False)
    assert job["state"] == "waiting"
    HELD = "A test sequence is running. Settings can be changed when it has ended."
    for edit in ({"rated": 7.0}, {"ratedUnit": "V"}, {"load": 4.0}, {"load": 8.0}, {"dut": "none"}, {"ratedLoad": 4.0}, {"kind": "line-valve"}):
        e = refused(c.edit_project, **edit)
        assert (e.status, e.code) == (409, "busy") and e.body["group"] == "session" and e.body["key"] == next(iter(edit)), edit
        assert e.message == HELD
    e = refused(c.set, session={"rated": 7.0})
    assert (e.status, e.code) == (409, "busy") and e.message == HELD
    # a setup is refused as a whole while anything runs (since 0.56.0, whatever it would change): nothing of it applied, what goes beside the settings neither
    setup = copy.deepcopy(c.setup())
    setup["settings"]["session"]["load"] = 4.0
    setup["settings"]["thd"]["fft"] = 32768
    setup["userWeighting"] = {"name": "Mine", "points": [[20.0, -3.0], [20000.0, -3.0]]}
    before = copy.deepcopy(ctl.settings)
    e = refused(c.apply_setup, setup)
    assert (e.status, e.code) == (409, "busy") and ctl.settings == before
    assert ctl.settings["session"]["rated"] == 6.0 and ctl.settings["session"]["load"] == 8.0
    c.edit_project(model="Mk II", notes="Warm for an hour")                                # the labels: taken
    assert ctl.settings["session"]["model"] == "Mk II" and ctl.settings["session"]["ratedUnit"] == "W"
    j = through(ctl, job)
    assert j["state"] == "done", j.get("error")
    s = ctl.settings["session"]
    # the step's load was the run's own change: the page is as it was before the run, with what was typed in it meanwhile
    assert (s["load"], s["ratedLoad"], s["rated"], s["model"], s["kind"]) == (8.0, 0.0, 6.0, "Mk II", "")
    assert ctl.run_record(j["runIds"][-1])["settings"]["session"]["load"] == 4.0
    c.edit_project(rated=0.0, kind="")
    c.edit_project(kind="line-valve", load=8.0)
    assert (ctl.settings["session"]["ratedUnit"], ctl.settings["session"]["load"]) == ("V", 8.0)


def test_a_sweep_top_capped_at_a_watts_rating_with_no_load_named_is_refused_never_run_uncapped(app):
    """The second adversarial check of R1's second pass (17 Nov 2026): a level sweep's top of {"inputMax": true, "dB":
    -0.5, "rated": 6} on a project rated 10 W with no load named was set to 178 W into a 4 Ω step, the inputs' limit,
    and run there ("largest output 178 W"), while its words promise the rated output 6 dB up where that is lower (39.8 W,
    as before the pass). The cap is worked out from the rating, which can't be, and it has no else: the step is refused
    before anything plays with 409 level_unmet, as an entry with no else is. The built-in amplifier recipes, after a
    step left 4 Ω on such a page, likewise; naming the load puts the cap back."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=10.0)
    tvl = {"drive": "Output watts", "fft": 8192, "freq": 1000.0, "fromW": 1.0, "plan": "Steps", "range": "Auto", "step": 3.0,
           "toW": {"inputMax": True, "dB": -0.5, "rated": 6.0}}
    rec = {"name": "Capped sweep", "device": "amp", "steps": [
        {"meas": "tvl", "name": "Distortion against power into 4 Ω", "load": 4.0, "limit": False, "settings": {"tvl": tvl}}]}
    why = "the Project page gives it in watts and names no load to put them into"
    chk = c.check_recipe(rec)
    assert chk["steps"][0]["preview"]["tvl"]["toW"] is None
    assert chk["steps"][0]["why"]["tvl"]["toW"] == f"“Stop DUT output level” is capped at the rated output, and {why}"
    r = c.save_recipe(rec)
    e = refused(c.run_recipe, r["id"], show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "level_unmet", 0)
    assert e.message == f"Step 1, Distortion against power into 4 Ω: “Stop DUT output level” is capped at the rated output, and {why}"
    assert ctl.settings["session"]["load"] == 0.0                                             # nothing was asked or connected
    leaves = c.save_recipe({"name": "Leaves 4 Ω", "steps": [
        {"meas": "thd", "name": "1 V into 4 Ω", "load": 4.0, "settings": {"thd": dict(THD, drive="Output volts", outV=1.0)}}]})
    assert through(ctl, c.run_recipe(leaves["id"], show=False))["state"] == "done"
    assert (ctl.settings["session"]["load"], ctl.settings["session"]["ratedLoad"]) == (0.0, 0.0)
    left_on_the_page(ctl, 4.0, -1.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    for rid in ("amp-solid", "amp-valve"):
        raw = c.recipe(rid, raw=True)
        top = next(i for i, st in enumerate(raw["steps"]) if st["meas"] == "tvl")
        assert c.check_recipe(raw, levels={"level": "1w"})["steps"][top]["preview"]["tvl"]["toW"] is None, rid
        e = refused(c.run_recipe, rid, show=False, levels={"level": "1w"})
        assert (e.status, e.code, e.body["step"]) == (409, "level_unmet", top), rid
        assert e.message.endswith(f": “Stop DUT output level” is capped at the rated output, and {why}"), rid
    c.edit_project(load=4.0)                                                                  # named: four and sixteen times 10 W
    assert [c.check_recipe(c.recipe(rid, raw=True), levels={"level": "1w"})["steps"][4]["preview"]["tvl"]["toW"]
            for rid in ("amp-solid", "amp-valve")] == [39.81, 158.4]
    assert c.check_recipe(rec)["steps"][0]["preview"]["tvl"]["toW"] == 39.81


def test_output_impedance_at_a_level_in_watts_says_and_checks_what_its_second_load_takes(app):
    """The second check of R1's second pass (17 Nov 2026): Output impedance's output power following a level, a third of
    a 10 W rating into 8 Ω, with a second load half the first. The card said 3.33 W, and the up-front check worked out
    the first load only, while the second pass played the same generator level into the 4 Ω: 6.67 W, twice the power
    into half the load (the method: both passes play the same level). The words say what the second load takes, and
    the check refuses the step before anything plays (409 step_unfit) when Saved loads rates that load for less."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=10.0)
    lv = {"level": {"label": "Measurement level", "default": "t", "choices": [
        {"id": "t", "label": "A third of the rated power", "short": "a third of rated power", "rated": -4.7712},
        {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
    rec = {"name": "Output impedance at a level", "device": "amp", "levels": lv, "steps": [
        {"meas": "zout", "name": "Output impedance at {level}", "settings": {"zout": {
            "drive": "Output watts", "outW": {"level": "W"}, "load2": {"timesLoad": 0.5}, "fft": 8192, "pts": "1", "range": "Auto",
            "side": "Output", "start": 20.0, "stop": 20000.0}}}]}
    words = {"level": {"t": "3.33 W (Output impedance’s second load: 6.67 W into 4 Ω)", "w": "1 W (Output impedance’s second load: 2 W into 4 Ω)"}}
    assert c.check_recipe(rec)["worked"] == words
    r = c.save_recipe(rec)
    assert c.state()["recipeWorked"][r["id"]] == words == c.recipe_levels(r["id"])["worked"]
    c.set_parts(loads=[{"name": "4 Ω, 5 W", "ohms": 4.0, "watts": 5.0}])
    e = refused(c.run_recipe, r["id"], show=False, levels={"level": "t"})
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 0)
    assert e.message == ("Step 1, Output impedance at a third of rated power: its second pass plays the level the first set into the "
                         "4 Ω second load, 6.67 W, more than the 5 W Saved loads rates it for.")
    asked = []
    job = c.run_recipe(r["id"], show=False, levels={"level": "w"})                          # 2 W: within the 5 W
    for _ in range(10):
        j = ctl.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            break
        asked.append(j["prompt"].get("text") or "")
        ctl.continue_job(j["id"], by=BY)
    assert j["state"] == "done", j.get("error")
    assert any("The 4 Ω load must be rated for at least 4 W: it takes at most 2 W at this level" in x
               and "Swap the 8 Ω load for the 4 Ω load on each measured output." in x for x in asked)
    kept = ctl.run_record(c.recipe_runs()[-1]["steps"][0]["runId"])
    assert kept["settings"]["zout"]["outW"] == 1.0
    assert kept["results"]["channels"]["L"]["watts2"] == pytest.approx(2.0, rel=0.05)


def test_output_impedance_into_a_larger_second_load_says_the_least_it_takes_and_stops_at_its_rating(tmp_path):
    """loads2-4: into a larger second load the output's own impedance raises the voltage the first pass set. The demo's
    single-ended amplifier (a 3 Ω output) at 2 W into 8 Ω, then a second load twice that: the card said "1 W into 16 Ω",
    the check before the run passed a 16 Ω load rated 1.2 W in Saved loads, and the second pass put 1.34 W into it. The
    card now says that is the least, with the most the output's impedance can raise it to; the check still refuses
    where the least is over the rating; and the second pass stops at the rating as it plays."""
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Second load")
        ctl.patch_settings({"analyzer": {"demoDevice": "Single-ended amp", "settle": 0.1}})
        ctl.connect()
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by=BY)
        lv = {"level": {"label": "Measurement level", "default": "w2", "choices": [
            {"id": "w2", "label": "2 W", "short": "2 W", "watts": 2.0}, {"id": "w25", "label": "2.5 W", "short": "2.5 W", "watts": 2.5}]}}

        def recipe(times):
            return {"name": f"Output impedance, second load {times:g} times", "device": "amp", "levels": lv, "steps": [
                {"meas": "zout", "name": "Output impedance at {level}", "settings": {"zout": {
                    "drive": "Output watts", "outW": {"level": "W"}, "load2": {"timesLoad": times}, "fft": 8192, "pts": "1",
                    "range": "Auto", "side": "Output", "start": 20.0, "stop": 20000.0}}}]}
        assert ctl.check_recipe(recipe(2.0))["worked"]["level"]["w2"] == (
            "2 W (Output impedance’s second load: at least 1 W into 16 Ω, up to 4 W with the output’s own impedance; "
            "the run stops if it passes the rating Saved loads gives it)")
        assert ctl.check_recipe(recipe(0.5))["worked"]["level"]["w2"] == "2 W (Output impedance’s second load: 4 W into 4 Ω)"
        r = ctl.save_recipe(recipe(2.0))
        ctl.set_parts({"loads": [{"name": "16 Ω, 1.2 W", "ohms": 16.0, "watts": 1.2}, {"name": "8 Ω, 50 W", "ohms": 8.0, "watts": 50.0}]})
        with pytest.raises(ApiError) as e:                                   # the least, 1.25 W, is over: refused up front
            ctl.run_recipe(r["id"], show=False, levels={"level": "w25"})
        assert e.value.code == "step_unfit" and "16 Ω second load, 1.25 W, more than the 1.2 W" in e.value.message
        j = through(ctl, ctl.run_recipe(r["id"], show=False, levels={"level": "w2"}))
        assert j["state"] == "failed", j
        assert ("Into the 16 Ω second load the output reached" in j["error"]
                and "more than the 1.2 W Saved loads rates it for: stopped" in j["error"]), j["error"]
        assert ctl.recipe_runs()[-1]["steps"][0].get("runId") is None              # nothing kept of a run stopped there
    finally:
        ctl.shutdown()


def test_output_impedance_with_no_first_load_checks_its_second_load_too(app):
    """The follow-up pass, N2: Output impedance with its first pass into no load ("Allow a pass with no load", a line
    stage, no load on the Project page) never had its second load checked against Saved loads, though a level in volts
    says that load's power directly: 2 V across a 32 Ω second load rated 50 mW is 125 mW. It is checked whatever the
    first pass runs into, and refused before anything plays (409 step_unfit); within the rating it runs."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=2.0, ratedUnit="V")
    rec = {"name": "Output impedance, no load first", "device": "line", "session": {"dut": "device"}, "steps": [
        {"meas": "zout", "name": "Output impedance at 2 V", "settings": {"zout": {
            "side": "Output", "openOk": True, "load2": 32.0, "drive": "Output volts", "outV": 2.0, "fft": 8192, "pts": "1",
            "range": "Auto", "start": 100.0, "stop": 10000.0}}}]}
    r = c.save_recipe(rec)
    c.set_parts(loads=[{"name": "32 Ω, 50 mW", "ohms": 32.0, "watts": 0.05}])
    e = refused(c.run_recipe, r["id"], show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 0)
    assert e.message == ("Step 1, Output impedance at 2 V: its second pass plays the level the first set into the 32 Ω second "
                         "load, 0.125 W, more than the 0.05 W Saved loads rates it for.")
    c.set_parts(loads=[{"name": "32 Ω, 250 mW", "ohms": 32.0, "watts": 0.25}])
    j = through(ctl, c.run_recipe(r["id"], show=False))
    assert j["state"] == "done", j.get("error")


def test_generator_shaping_with_the_level_set_at_the_output_is_refused_but_for_a_phono_stage(app):
    """The follow-up pass, N3: a level stated at the device's output with Generator EQ RIAA inv, set by the step
    or by its saved setup, played up to about 20 dB above its words at the top of the band (1 W into 8 Ω as 92 W at
    20 kHz) on anything but a phono stage. It is refused before anything plays (409 step_unfit), naming the step and
    where the shaping comes from; not where the Project page says the device is a phono stage (its playback curve
    takes it off again), nor where the generator sets the level (a phono recipe's own way)."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=12.0, ratedUnit="W")
    fr = {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0, "range": "Auto"}
    own = c.save_recipe({"name": "Shaped, its own", "device": "amp", "session": {"dut": "device"}, "steps": [
        {"meas": "fr", "name": "Response at 10 mW", "settings": {"fr": dict(fr, emph="RIAA inv", drive="Output watts", outW=0.01)}}]})
    e = refused(c.run_recipe, own["id"], show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 0)
    assert e.message == ("Step 1, Response at 10 mW: Generator EQ is “Inverse RIAA”, as the step sets it, while the level is set "
                         "at the device's output (Level control is “DUT output power”): the inverse RIAA curve plays up to about "
                         "20 dB above that level at the top of the band, which only a phono stage's playback curve takes off "
                         "again. Set Generator EQ to Flat in the step; for a phono stage, say so on the Project page "
                         "(Test sequence).")
    c.save_preset("tvf", "Shaped", {"pts": "3", "start": 1000.0, "stop": 20000.0, "emph": "RIAA inv", "range": "Auto"})
    preset = older_sequence.put(ctl, {"name": "Shaped, its preset", "device": "amp", "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "name": "Distortion at 1 W", "settings": {"thd": {"drive": "Output watts", "outW": 1.0, "fft": 8192, "range": "Auto"}}},
        {"meas": "tvf", "name": "Distortion across the band at 1 W", "preset": "Shaped",
         "settings": {"tvf": {"drive": "Output watts", "outW": 1.0, "fft": 8192}}}]})
    e = refused(c.run_recipe, preset, show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 1)
    assert e.message.startswith("Step 2, Distortion across the band at 1 W: Generator EQ is “Inverse RIAA”, as its preset "
                                "“Shaped” sets it, while the level is set at the device's output (Level control is “DUT output power”)")
    gen = c.save_recipe({"name": "Shaped, by the generator", "device": "amp", "session": {"dut": "device"}, "steps": [
        {"meas": "fr", "name": "Response, shaped", "settings": {"fr": dict(fr, emph="RIAA inv", drive="Generator", level=-30.0)}}]})
    assert through(ctl, c.run_recipe(gen["id"], show=False))["state"] == "done"
    c.edit_project(kind="phono-solid")                                  # a phono stage: its playback curve takes it off again
    j = through(ctl, c.run_recipe(own["id"], show=False))
    assert j["state"] == "done", j.get("error")


def test_a_phono_stage_of_one_s_own_named_on_the_project_page_takes_shaping_on_an_output_level(app):
    """The follow-up pass, N3: the phono stage's exemption read only the built-in recipes named on the Project page
    (Test sequence), though it may name a recipe of one's own: one for a phono stage ("device": "phono") named
    there had its shaped step at an output level refused, told to say on the Project page that it is a phono stage,
    which it said. It runs; named as one of one's own for another kind of device, it is refused as before."""
    c, ctl, tmp = app
    device_project(c, ctl, load=0.0, rated=2.0, ratedUnit="V")
    fr = {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0, "range": "Auto", "emph": "RIAA inv",
          "drive": "Output volts", "outV": 0.03}
    mine = c.save_recipe({"name": "My phono stage", "device": "phono", "session": {"dut": "device"}, "steps": [
        {"meas": "fr", "name": "Response at 30 mV out", "settings": {"fr": fr}}]})
    line = c.save_recipe({"name": "My line stage", "device": "line", "session": {"dut": "device"}, "steps": [
        {"meas": "fr", "name": "Response at 30 mV out", "settings": {"fr": fr}}]})
    c.edit_project(kind=line["id"])
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    e = refused(c.run_recipe, mine["id"], show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 0)
    assert e.message.endswith("Set Generator EQ to Flat in the step; for a phono stage, say so on the Project page "
                              "(Test sequence).")
    c.edit_project(kind=mine["id"])
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(mine["id"], show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))


def test_generator_shaping_on_the_recipe_s_input_level_is_refused_but_for_a_phono_stage(app):
    """The follow-up pass's check, beside N3: a level that is the recipe's, set at the generator (an input level), with
    Generator EQ RIAA inv, on a project that isn't a phono stage, played up to about 20 dB above its words at the
    top of the band (100 mV in as 45 W into an amplifier rated 12 W at 20 kHz). It is refused before anything plays
    (409 step_unfit) where the Project page says the device is something else, or names no kind of device and the
    recipe isn't for a phono stage; a phono recipe runs where the Project page says a phono stage or names no kind of
    device; a level typed at the generator (not the recipe's) is the level at 1 kHz, as ever."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=12.0, ratedUnit="W")
    levels = {"level": {"label": "Input level", "side": "input", "default": "a", "choices": [
        {"id": "a", "label": "5 mV in", "short": "5 mV", "volts": 0.005}]}}
    fr = {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0, "range": "Auto", "drive": "Generator",
          "level": {"level": "dBV"}, "emph": "RIAA inv"}

    def rec(name, device):
        return {"name": name, "device": device, "session": {"dut": "device"}, "levels": levels, "steps": [
            {"meas": "fr", "name": "Response at {level}", "settings": {"fr": fr}}]}
    amp, phono = c.save_recipe(rec("Shaped amplifier", "amp")), c.save_recipe(rec("Shaped phono stage", "phono"))
    c.edit_project(kind="amp-solid")
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    for rid in (amp["id"], phono["id"]):                               # the Project page says an amplifier: both refused
        e = refused(c.run_recipe, rid, show=False)
        assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 0)
        assert e.message == (
            "Step 1, Response at 5 mV: Generator EQ is “Inverse RIAA”, as the step sets it, while the level is the sequence's, at "
            "the generator: the inverse RIAA curve plays up to about 20 dB above it at the top of the band, which only a phono "
            "stage's playback curve takes off again, and the Project page says the device is not one (Test sequence "
            f"“{next(r for r in canned.load() if r['id'] == 'amp-solid')['name']}”). Set Generator EQ to Flat in the step; for a phono stage, say so on "
            "the Project page (Test sequence).")
    c.edit_project(kind="")
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    e = refused(c.run_recipe, amp["id"], show=False)                   # nothing says it is a phono stage
    assert (e.status, e.code) == (409, "step_unfit") and ("and nothing says the device is one (the Project page's Test "
                                                          "sequence names no kind of device, and the sequence isn't for a "
                                                          "phono stage)") in e.message
    assert through(ctl, c.run_recipe(phono["id"], show=False))["state"] == "done"     # a phono recipe, nothing said otherwise
    c.edit_project(kind="phono-solid")
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    assert through(ctl, c.run_recipe(amp["id"], show=False))["state"] == "done"       # the Project page says a phono stage


def test_a_saved_setup_s_extra_levels_are_checked_against_the_load_before_anything_plays(app):
    """The follow-up pass's check: a step at the recipe's level plays its saved setup's Nested sweep levels too
    (tvf.nest), but the check before the run held only its own level against the load's rating, so an extra 12 W into
    an 8 Ω load rated 5 W was found only when its step came to run, after the steps before had played. Each extra level
    is held to the same checks as the step's own, before anything plays (409 step_unfit, saying where it comes from)."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=12.0, ratedUnit="W")
    c.set_parts(loads=[{"name": "8 Ω, 5 W", "ohms": 8.0, "watts": 5.0}])
    c.edit_project(loadWatts=5.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    levels = {"level": {"label": "Measurement level", "default": "one", "choices": [{"id": "one", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
    c.save_preset("tvf", "T", {"nest": "12"})
    rid = older_sequence.put(ctl, {"name": "Extra levels from a preset", "device": "amp", "session": {"dut": "device"}, "levels": levels, "steps": [
        {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192, "range": "Auto"}}},
        {"meas": "tvf", "name": "Distortion across the band at {level}", "preset": "T", "settings": {"tvf": {"drive": "Output watts", "outW": {"level": "W"}}}}]})
    c.save_preset("tvf", "T", {"pts": "1", "start": 1000.0, "stop": 4000.0, "nest": "12", "drive": "Output watts", "outW": 0.5})
    e = refused(c.run_recipe, rid, show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 1)
    assert e.message == ("Step 2, Distortion across the band at 1 W: Nested sweep levels, as its preset “T” sets them, 12 W: "
                         "12 W into 8 Ω is more than the 5 W the 8 Ω load is rated for (6.325 V RMS across it). Nothing was played.")
    c.save_preset("tvf", "T", {"pts": "1", "start": 1000.0, "stop": 4000.0, "nest": "4", "drive": "Output watts", "outW": 0.5})
    j = through(ctl, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))


def test_the_card_s_second_load_words_come_from_each_step_s_own_second_load(app):
    """Final pass, F2: the card's words (the state's recipeWorked, which the card's pulldown reads) for an Output
    impedance step's second load were worked out from the steps as listed, which keep only their tokens beside their
    settings: each step's own second load (a quarter of the load, 2 Ω; 16 Ω given) was lost and the page's 4 Ω stood
    in for both ("8 W into 4 Ω"), while the level answer and the check said 16 W into 2 Ω and 2 W into 16 Ω, and the run
    put that in. The card works them out from the steps as written, and says what plays."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=12.0)
    assert ctl.settings["zout"]["load2"] == 4.0                                            # the page's, left at its default
    lv = {"level": {"label": "Measurement level", "default": "t", "choices": [
        {"id": "t", "label": "A third of the rated power", "short": "a third of rated power", "rated": -4.7712},
        {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
    zout = {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192, "pts": "1", "range": "Auto", "side": "Output",
            "start": 100.0, "stop": 10000.0}
    rec = {"name": "Two second loads", "device": "amp", "levels": lv, "steps": [
        {"meas": "zout", "name": "Then a quarter of the load at {level}", "settings": {"zout": dict(zout, load2={"timesLoad": 0.25})}},
        {"meas": "zout", "name": "Then 16 Ω at {level}", "settings": {"zout": dict(zout, load2=16.0)}}]}
    words = {"level": {"t": "4 W (Output impedance’s second load: 16 W into 2 Ω; at least 2 W into 16 Ω, up to 8 W with the output’s own impedance; the run stops if it passes the rating Saved loads gives it)",
                       "w": "1 W (Output impedance’s second load: 4 W into 2 Ω; at least 500 mW into 16 Ω, up to 2 W with the output’s own impedance; the run stops if it passes the rating Saved loads gives it)"}}
    assert c.check_recipe(rec)["worked"] == words
    r = c.save_recipe(rec)
    assert c.state()["recipeWorked"][r["id"]] == words == c.recipe_levels(r["id"])["worked"]
    assert c.state()["recipeWorked"]["amp-solid"] == c.recipe_levels("amp-solid")["worked"]      # a built-in one's too
    j = through(ctl, c.run_recipe(r["id"], show=False, levels={"level": "w"}))
    assert j["state"] == "done", j.get("error")
    kept = [ctl.run_record(x["runId"]) for x in c.recipe_runs()[-1]["steps"]]
    assert [x["results"]["loads"] for x in kept] == [[8.0, 2.0], [8.0, 16.0]]
    assert [x["results"]["channels"]["L"]["watts2"] for x in kept] == [pytest.approx(4.0, rel=0.05), pytest.approx(0.5, rel=0.05)]


def test_the_card_s_second_load_words_use_the_second_load_the_step_will_set(app):
    """Final pass, L3: the card's words for an Output impedance step's second load took the step's own second load,
    else the Project page's as it stands, while the run uses its saved setup's (2 Ω, the page having 4 Ω). They use the
    second load the step will actually set: its own, else its preset's (named in an older file), else the app's default,
    4 Ω, whatever the page holds or a step before it set (0.57.0). The card, the level answer and the creator say the
    same, and the run puts that in."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=12.0)
    assert (ctl.settings["zout"]["load2"], ctl.settings["zout"]["side"]) == (4.0, "Output")      # the page's, at their defaults
    lv = {"level": {"label": "Measurement level", "default": "w", "choices": [
        {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "w2", "label": "2 W", "short": "2 W", "watts": 2.0}]}}
    base = {"fft": 8192, "pts": "1", "range": "Auto", "start": 100.0, "stop": 10000.0}
    tok = dict(base, drive="Output watts", outW={"level": "W"})

    def said(rec, rid):
        w = c.check_recipe(rec, editing=rid)["worked"]
        assert c.state()["recipeWorked"][rid] == w == c.recipe_levels(rid)["worked"]
        return w["level"]

    def loads(j, name):
        return [ctl.run_record(x)["results"]["loads"] for x in j["runIds"] if ctl.run_record(x)["recipe"]["stepName"].startswith(name)]
    # its saved setup's second load, 2 Ω
    c.save_preset("zout", "Two ohm second load", settings=dict(base, side="Output", load2=2.0))
    own = {"name": "Second load from a preset", "device": "amp", "levels": lv, "steps": [
        {"meas": "zout", "name": "Z at {level}", "preset": "Two ohm second load", "settings": {"zout": tok}}]}
    rid = older_sequence.put(ctl, own)
    assert said(own, rid) == {"w": "1 W (Output impedance’s second load: 4 W into 2 Ω)", "w2": "2 W (Output impedance’s second load: 8 W into 2 Ω)"}
    j = through(ctl, c.run_recipe(rid, show=False, every=False))
    assert j["state"] == "done", j.get("error")
    assert loads(j, "Z at") == [[8.0, 2.0]]
    # set by the step before (16 Ω): the next step has the default, 4 Ω, in a single run and in one at every level
    left = {"name": "Second load after another step's", "device": "amp", "levels": lv, "steps": [
        {"meas": "zout", "name": "Plain at 1 W", "settings": {"zout": dict(base, side="Output", load2=16.0, drive="Output watts", outW=1.0)}},
        {"meas": "zout", "name": "Z at {level}", "settings": {"zout": tok}}]}
    rid = c.save_recipe(left)["id"]
    c.set_recipe_levels(rid, every=False)
    assert said(left, rid) == {"w": "1 W (Output impedance’s second load: 2 W into 4 Ω)", "w2": "2 W (Output impedance’s second load: 4 W into 4 Ω)"}
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(rid, show=False))
    assert j["state"] == "done", j.get("error")
    assert loads(j, "Plain") == [[8.0, 16.0]] and loads(j, "Z at") == [[8.0, 4.0]]
    c.set(zout={"load2": 2.0})                                  # the page's: nothing to the step
    c.set_recipe_levels(rid, every="level")
    assert said(left, rid) == {"w": "1 W (Output impedance’s second load: 2 W into 4 Ω)", "w2": "2 W (Output impedance’s second load: 4 W into 4 Ω)"}
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(rid, show=False))
    assert j["state"] == "done", j.get("error")
    assert loads(j, "Z at") == [[8.0, 4.0], [8.0, 4.0]] and loads(j, "Plain") == [[8.0, 16.0]]


def test_an_output_impedance_step_takes_no_second_load_from_a_step_or_a_preset_before_it(app):
    """Review of L3, and 0.57.0: the second load that a step before it set, by its own settings or by a preset that an
    older file names, is nothing to a later step, which starts from the app's default, 4 Ω. The card, the level answer
    and the creator say what the run puts in."""
    c, ctl, tmp = app
    device_project(c, ctl, load=8.0, rated=12.0)
    lv = {"level": {"label": "Measurement level", "default": "w", "choices": [
        {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "w2", "label": "2 W", "short": "2 W", "watts": 2.0}]}}
    base = {"fft": 8192, "pts": "1", "range": "Auto", "start": 100.0, "stop": 10000.0}
    tok = dict(base, drive="Output watts", outW={"level": "W"})
    c.save_preset("zout", "Two ohm second load", settings=dict(base, side="Output", load2=2.0, drive="Output watts", outW=0.5))
    c.set(zout={"load2": 4.0, "side": "Output"})

    def said(rec, rid):
        w = c.check_recipe(rec, editing=rid)["worked"]
        assert c.state()["recipeWorked"][rid] == w == c.recipe_levels(rid)["worked"]
        return w["level"]

    def second(rec, name):
        rid = older_sequence.put(ctl, rec)
        c.set_recipe_levels(rid, every=False)
        words = said(rec, rid)["w"]
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        j = through(ctl, c.run_recipe(rid, show=False))
        assert j["state"] == "done", j.get("error")
        played = [ctl.run_record(x)["results"]["loads"] for x in j["runIds"] if ctl.run_record(x)["recipe"]["stepName"].startswith(name)]
        c.set(zout={"load2": 4.0})
        return words, played
    held = {"name": "Second load held by a preset", "device": "amp", "levels": lv, "steps": [
        {"meas": "zout", "name": "Held by a preset", "preset": "Two ohm second load"},
        {"meas": "zout", "name": "Z at {level}", "settings": {"zout": tok}}]}
    assert second(held, "Z at") == ("1 W (Output impedance’s second load: 2 W into 4 Ω)", [[8.0, 4.0]])
    fresh = {"name": "Second load from the defaults", "device": "amp", "levels": lv, "steps": [
        {"meas": "zout", "name": "Plain at 1 W", "settings": {"zout": dict(base, load2=16.0, drive="Output watts", outW=1.0)}},
        {"meas": "zout", "name": "From the defaults", "base": "defaults"},
        {"meas": "zout", "name": "Z at {level}", "settings": {"zout": tok}}]}
    c.set(zout={"load2": 8.0})                                  # the defaults' 4 Ω, not the page's, after the step before's 16 Ω
    rid = c.save_recipe(fresh)["id"]
    assert said(fresh, rid)["w"] == "1 W (Output impedance’s second load: 2 W into 4 Ω)"
    c.set(zout={"load2": 4.0})
    assert second(fresh, "Z at") == ("1 W (Output impedance’s second load: 2 W into 4 Ω)", [[8.0, 4.0]])


def test_an_entry_that_falls_back_to_its_else_says_what_plays_into_each_load(app):
    """Review of R1: a power amplifier's project with no rating typed, and an entry from the rating whose else is 1 V. It
    plays 1 V into 8 Ω and into the 4 Ω a later step connects, and the check's words, the state's and the run agree:
    "1 V (125 mW into 8 Ω, 250 mW into 4 Ω)", never "0.125 W (1 V into 8 Ω, 0.707 V into 4 Ω)", 3 dB under what
    plays into the 4 Ω."""
    c, ctl, tmp = app
    device_project(c, ctl, rated=0.0)
    assert ctl.settings["session"]["ratedUnit"] == "W"
    lv = {"level": {"label": "Measurement level", "default": "r", "choices": [
        {"id": "r", "label": "3 dB under the rated output", "short": "3 dB under rated", "rated": -3, "else": {"volts": 1}}]}}
    two = {"name": "Else into two loads", "levels": lv, "steps": [
        {"meas": "thd", "name": "Into 8 Ω", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}},
        {"meas": "thd", "name": "Into 4 Ω", "load": 4, "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}}]}
    words = {"level": {"r": "1 V (125 mW into 8 Ω, 250 mW into 4 Ω)"}}
    chk = c.check_recipe(two)
    assert chk["worked"] == words and [st["preview"]["thd"]["outV"] for st in chk["steps"]] == [1.0, 1.0]
    r = c.save_recipe(two)
    assert c.state()["recipeWorked"][r["id"]] == words
    j = through(ctl, c.run_recipe(r["id"], show=False))
    assert j["state"] == "done", j.get("error")
    runs = [ctl.run_record(x["runId"]) for x in c.recipe_runs()[-1]["steps"]]
    assert [x["settings"]["thd"]["outV"] for x in runs] == [1.0, 1.0]
    assert [x["results"]["channels"]["L"]["watts"] for x in runs] == [pytest.approx(0.125, rel=0.05), pytest.approx(0.25, rel=0.05)]


def test_a_value_of_one_s_own_is_kept_with_its_unit_and_dropped_when_the_unit_changes(app):
    """Decision 20 (F5): a number kept on a card is kept with the unit it was typed in; once the recipe's "Your own"
    takes another unit it is dropped, so the default stands (never read again in the new unit)."""
    c, ctl, tmp = app
    own = {"name": "Own", "levels": {"level": {"label": "Measurement level", "default": "1v", "custom": "V", "choices": [
        {"id": "1v", "label": "1 V", "volts": 1.0}, {"id": "2v", "label": "2 V", "volts": 2.0}]}},
           "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}]}
    r = c.save_recipe(own)
    c.new_project("Own unit")
    assert c.set_recipe_levels(r["id"], {"level": 0.75})["levelText"] == {"level": "0.75 V"}
    assert c.state()["recipeLevels"] == {r["id"]: {"level": 0.75}}                          # the state and the API as before: a bare number
    path = Path(ctl.session.path) / ctl.session.file
    assert json.loads(path.read_text())["recipeLevels"] == {r["id"]: {"level": {"value": 0.75, "unit": "V"}}}
    own["levels"]["level"]["custom"] = "mV"
    c.save_recipe(own, r["id"])
    assert c.recipe_levels(r["id"])["levels"] == {} and c.recipe_levels(r["id"])["picks"] == {"level": "1v"}
    assert c.state()["recipeLevels"] == {}
    ctl.session.data["recipeLevels"] = {r["id"]: {"level": 0.75}}                           # kept bare, before units were kept: read in the unit now
    assert c.recipe_levels(r["id"])["levels"] == {"level": 0.75}


def test_every_naming_a_level_with_one_entry_is_refused_on_the_run_call(app):
    """Decision 25 (F14): as the file check does."""
    c, ctl, tmp = app
    device_project(c, ctl)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    two = {"level": {"label": "Only one", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0}]},
           "level2": {"label": "Two", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0}, {"id": "b", "label": "2 V", "volts": 2.0}]}}
    r = c.save_recipe({"name": "One entry", "levels": two, "steps": [{"meas": "thd", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V", "param": "level2"})}},
                                                                     {"meas": "fr", "settings": {"fr": {"drive": "Output volts", "outV": {"level": "V"}}}}]})
    for every in ("level", True):                                                            # true: the first level, which offers one
        e = refused(c.run_recipe, r["id"], every=every)
        assert (e.status, e.code) == (400, "bad_level") and e.message == "every names a level the sequence offers with more than one entry: level2 (Two) (level offers one)."
    one = c.save_recipe({"name": "Only one", "levels": {"level": two["level"]}, "steps": [{"meas": "thd", "settings": {"thd": dict(THD, drive="Output volts", outV={"level": "V"})}}]})
    e = refused(c.run_recipe, one["id"], every=True)
    assert e.code == "bad_level" and "this sequence has no level that offers more than one entry: leave every out" in e.message
    assert c.state()["job"] is None


def test_import_s_rename_makes_the_name_distinct_too(app):
    """Decision 18 (W-42): two recipes under one name can't be told apart in the pulldown."""
    c, ctl, tmp = app
    mine = c.save_recipe(MINE)
    out = c.export_recipe(mine["id"], str(tmp / "posted.json"))
    a = c.import_recipe(out["path"], if_exists="rename")
    b = c.import_recipe(out["path"], if_exists="rename")
    assert (a["id"], a["name"]) == ("my-valve-amplifier-2", "My valve amplifier (2)")
    assert (b["id"], b["name"]) == ("my-valve-amplifier-3", "My valve amplifier (3)")
    built = c.export_recipe("quick", str(tmp / "quick.json"))
    q = c.import_recipe(built["path"], if_exists="rename")
    assert q["name"] == "Quick check (2)" and q["from"] == "Quick check"
    assert c.save_recipe({"name": "My valve amplifier", "steps": [{"meas": "thd"}]})["name"] == "My valve amplifier"   # POST /recipes: as before


def test_the_state_and_the_check_say_what_entries_from_the_project_come_to(app):
    """Decision 14 (W-34): state.recipeWorked, the levels answers' and the check's worked."""
    c, ctl, tmp = app
    st = c.state()
    assert st["recipeWorked"]["amp-solid"] == {"level": {"third": "needs the rated output", "rated": "needs the rated output"}}
    assert "analyzer" not in st["recipeWorked"] and "line-solid" in st["recipeWorked"]
    device_project(c, ctl, rated=30.0)
    assert c.state()["recipeWorked"]["amp-valve"] == {"level": {"third": "10 W", "rated": "30 W"}}
    assert c.recipe_levels("amp-valve")["worked"] == {"level": {"third": "10 W", "rated": "30 W"}}
    c.edit_project(load=0.0)
    assert c.state()["recipeWorked"]["amp-valve"]["level"]["third"] == "needs the load"
    c.edit_project(load=8.0)
    # held the same as another level: what it keeps and the other unit into the 4 Ω its step connects; the 1 W entry
    # of the level it is held to, its voltage into 8 Ω (Scheme B, 17 Nov 2026)
    assert c.check_recipe(MINE, levels={"level": "third"})["worked"] == {"level": {"1w": "2.83 V", "third": "10 W"},
                                                                         "level4": {"same-power": "10 W (6.32 V)", "same-voltage": "8.94 V (20 W)"}}
    assert c.check_recipe({"name": "x", "steps": []})["worked"] == {}


def test_a_key_given_twice_is_refused_in_a_body_and_in_a_recipe_file(app):
    """Decision 26 (F21): never read last-wins."""
    c, ctl, tmp = app
    body = ('{"name": "Twice", "levels": {"level": {"label": "A", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1}]},'
            ' "level": {"label": "B", "default": "b", "choices": [{"id": "b", "label": "2 V", "volts": 2}]}}, "steps": [{"meas": "thd"}]}')
    import urllib.request
    req = urllib.request.Request(c.url + "/api/v1/recipes", data=body.encode(), method="POST",
                                 headers={"Authorization": "Bearer " + c.token, "Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    err = json.loads(e.value.read().decode())["error"]
    assert e.value.code == 400 and err["code"] == "bad_json" and 'the key "level" is given twice in one object' in err["message"]
    (tmp / "twice.json").write_text(body)
    e = refused(c.import_recipe, str(tmp / "twice.json"))
    assert e.code == "bad_file" and 'the key "level" is given twice' in e.message
    (tmp / "cfg" / "recipes" / "twice.json").write_text(body)
    assert [(u["file"], 'the key "level" is given twice' in u["error"]) for u in c.recipe_folder()["unreadable"]] == [("twice.json", True)]
    same = {"name": "Same labels", "levels": {"level": {"label": "Level", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1}]},
                                              "level2": {"label": "Level", "default": "a", "choices": [{"id": "a", "label": "2 V", "volts": 2}]}},
            "steps": [{"meas": "thd"}]}
    assert "both labelled “Level”" in refused(c.save_recipe, same).message


# -- the up-front check as the steps are set up ------------------------------------------------------------------------------
def test_the_up_front_check_takes_a_load_a_step_connects_with_its_own_rating(app):
    """M1 (decision 10): a step that connects another load runs with that load's power rating from the parts list (none
    when the list has none), never the Project page load's; the check made before anything is asked does the same, so
    it neither refuses what the run plays nor lets through what the run refuses."""
    c, ctl, tmp = app
    device_project(c, ctl, loadWatts=1.0)                                                    # 8 Ω rated 1 W: 2.83 V at most
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    four = {"name": "Into four", "session": {"dut": "device"},
            "steps": [{"name": "Three volts into 4 Ω", "meas": "thd", "load": 4, "base": "defaults",
                       "settings": {"thd": dict(THD, drive="Output volts", outV=3.0)}}]}
    r = c.save_recipe(four)
    j = through(ctl, c.run_recipe(r["id"], show=False))                                       # 4 Ω, not in the parts list: no rating
    assert j["state"] == "done", j.get("error")
    rec = ctl.run_record(j["runIds"][0])["settings"]["session"]
    assert (rec["load"], rec["loadWatts"]) == (4.0, 0.0)
    assert (ctl.settings["session"]["load"], ctl.settings["session"]["loadWatts"]) == (8.0, 1.0)    # the page as before the run
    c.set_parts(loads=[{"name": "Small 4R", "ohms": 4, "watts": 0.5}])                       # 4 Ω rated 0.5 W: 1.41 V at most
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    e = refused(c.run_recipe, r["id"], show=False)
    assert (e.status, e.code, e.body["step"]) == (409, "step_unfit", 0) and "the 0.5 W the 4 Ω load is rated for" in e.message
    assert c.state()["job"]["id"] == j["id"] and ctl.settings["session"]["load"] == 8.0            # nothing started, nothing asked
    same = c.save_recipe(dict(four, name="Into eight", steps=[dict(four["steps"][0], load=8, name="Three volts into 8 Ω")]))
    e = refused(c.run_recipe, same["id"], show=False)                                        # the load as it stands: its rating stays
    assert e.code == "step_unfit" and "the 1 W the 8 Ω load is rated for" in e.message


def test_a_token_whose_effect_a_saved_setup_decides_is_judged_with_the_saved_setup(app):
    """M2 (decision 4): a step at the app's defaults that also applies a saved setup: what the saved setup sets is in
    force, so a token on thd.outV with the saved setup's drive at Output volts is saved and played, and refused before
    anything is asked when the saved setup leaves the drive at the generator."""
    c, ctl, tmp = app
    device_project(c, ctl)
    c.save_preset("thd", "Volts out", {"drive": "Output volts"})
    c.save_preset("thd", "Generator", {"drive": "Generator"})
    ctl.patch_settings({"thd": {"drive": "Generator"}})
    r = {"name": "Preset drives", "levels": HALF, "steps": [{"name": "At {level}", "meas": "thd", "base": "defaults", "preset": "Volts out",
                                                                  "settings": {"thd": dict(THD, outV={"level": "V"})}}]}
    assert c.save_recipe(dict(r, name="Its values"))["steps"][0]["settings"]["thd"]["drive"] == "Output volts"      # saved: the preset's values
    j = through(ctl, c.run_recipe(older_sequence.put(ctl, r), show=False))
    assert j["state"] == "done", j.get("error")
    played = ctl.run_record(j["runIds"][0])["settings"]["thd"]
    assert (played["drive"], played["outV"]) == ("Output volts", 0.5)
    other = dict(r, name="Preset at the generator", steps=[dict(r["steps"][0], preset="Generator")])
    e = refused(c.save_recipe, other)
    assert e.code == "bad_recipe" and "Level control is “Generator”" in e.message
    e = refused(c.run_recipe, older_sequence.put(ctl, other), show=False)
    assert e.code == "step_unfit" and "thd.outV (DUT output voltage (RMS)) follows the sequence's level, but has no effect" in e.message
    e = refused(c.save_recipe, dict(r, name="No preset", steps=[dict(r["steps"][0], preset="")]))     # the defaults alone: at the check
    assert e.code == "bad_recipe" and "Level control is “Generator”" in e.message


def test_the_change_summary_says_a_relative_value_once(app):
    """S2: "the" goes before a level token's words only ("the measurement level, in volts"), never before words that
    carry their own ("the project’s ceiling", "twice the load …")."""
    c, ctl, tmp = app
    base = {"name": "Relative", "steps": [{"meas": "tvl", "settings": {"tvl": {"drive": "Output watts", "toW": 200.0}}},
                                          {"meas": "zout", "settings": {"zout": {"load2": 16.0}}}]}
    mine = c.save_recipe(base)
    now = copy.deepcopy(base)
    now["steps"][0]["settings"]["tvl"]["toW"] = {"inputMax": True}
    now["steps"][1]["settings"]["zout"]["load2"] = {"timesLoad": 2}
    steps = c.check_recipe(now, original=mine["id"], editing=mine["id"])["changes"]["fromOriginal"]["steps"]
    texts = [f["text"] for s in steps for f in s["fields"]]
    assert texts == ["Stop DUT output level: the most the analyzer’s inputs allow into the load (Was: 200 W)",
                     "Second load: twice the load named on the Project page (Was: 16 Ω)"], texts
# -- the hookup withdrawn, and who said so (decisions R7, R11) ------------------------------------------------------------------
def test_withdrawing_the_hookup_stops_a_recipe_at_once_and_tries_no_further_round(app, monkeypatch):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    mine = c.save_recipe(MINE)
    # waiting at a step's question: the job ends cancelled, saying why, and the next round never starts
    job = c.run_recipe(mine["id"], every="level")
    assert ctl.wait_job(job["id"], 60)["state"] == "waiting"
    c.revoke_hookup()
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "cancelled" and j["cancelReason"] == "the hookup was withdrawn" and j["error"] is None
    kept = [r for r in c.recipe_runs() if r["job"] == j["id"]]
    assert len(kept) == 1 and kept[0]["state"] == "cancelled" and kept[0]["note"] == "Cancelled: the hookup was withdrawn."
    assert j["runIds"] == [] and c.status()["armed"] is False
    assert any(e["text"] == "Cancelled: the hookup was withdrawn" for e in c.log() if e.get("job") == j["id"])
    # while a step plays: the outputs are silenced at once, and the job ends cancelled, not failed
    import app.engine as E
    orig = E.ACQUIRE["thd"]
    plays = []

    def withdrawn_mid_step(ctx):
        plays.append(ctx.qa.armed)
        ctl.revoke_hookup()
        plays.append(ctx.qa.armed)
        return orig(ctx)
    monkeypatch.setitem(E.ACQUIRE, "thd", withdrawn_mid_step)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    j = through(ctl, c.run_recipe(mine["id"], every="level"), {"Mains volts": "230 V"})
    assert plays == [True, False]                                                    # armed until the withdrawal, silent from it
    assert j["state"] == "cancelled" and j["cancelReason"] == "the hookup was withdrawn" and j["error"] is None
    kept = [r for r in c.recipe_runs() if r["job"] == j["id"]]
    assert len(kept) == 1 and kept[0]["state"] == "cancelled" and kept[0]["steps"][0]["state"] == "not run"


def test_a_confirmation_without_a_usable_by_is_refused_and_a_continue_is_recorded_as_the_operator(app, monkeypatch):
    """Round three, R2: the hookup's confirmation still needs `by` (the record that a person at the bench said the wiring
    is as described); a Continue without a usable one is never refused: it is recorded as the Project page's operator
    when one is typed, else as this computer's user, and the log says which."""
    import getpass
    c, ctl, tmp = app
    monkeypatch.setattr(getpass, "getuser", lambda: "bench-login")
    device_project(c, ctl, rated=6.0)
    checks = [True] * len(c.hookup()["checks"])
    for by in (None, "", "  ", "ab", 5, ["Sam"]):
        body = {"checks": checks} if by is None else {"checks": checks, "by": by}
        e = refused(c.request, "POST", "/api/v1/hookup/confirm", body)
        assert (e.status, e.code) == (400, "bad_request") and "who at the bench" in e.message, by
    c.revoke_hookup()
    assert c.request("POST", "/api/v1/hookup/confirm", {"checks": checks, "key": c.hookup()["key"], "by": "  Sam  "})["confirmedBy"] == "Sam"
    mine = c.save_recipe(MINE)
    # no operator on the Project page: this computer's user, at the question and at the load swap alike
    job = c.run_recipe(mine["id"], every=False)
    assert ctl.wait_job(job["id"], 60)["state"] == "waiting"
    n = lambda: c.job(job["id"])["prompt"]["n"]       # noqa: E731  the prompt answered
    c.request("POST", f"/api/v1/jobs/{job['id']}/continue", {"answer": "230 V", "prompt": n()})
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "waiting" and j["prompt"]["step"] == "load"
    c.request("POST", f"/api/v1/jobs/{job['id']}/continue", {"by": "x", "prompt": n()})                # too short to say who: the same
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "done", j.get("error")
    said = [e for e in c.log() if e.get("job") == job["id"] and e["text"].startswith("Continued by")]
    assert [e["by"] for e in said] == ["bench-login", "bench-login"]
    assert said[0]["text"].startswith("Continued by bench-login (this computer's user: the Continue named no one, and the "
                                      "Project page names no operator): Connect the amplifier.") and "Noted: 230 V" in said[0]["text"]
    # a name sent that is too short to say who is said as such, not as no name at all
    assert said[1]["text"].startswith("Continued by bench-login (this computer's user: the name the Continue sent (“x”) is too "
                                      "short to say who, and the Project page names no operator): ")
    assert any(e["text"].startswith("Load changed to 4 Ω during My valve amplifier: confirmed by Continue (bench-login)") for e in c.log())
    # an operator typed on the Project page is who a Continue that names no one is recorded as; one that names someone, them
    c.edit_project(operator="  A. Tester  ", load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    job = c.run_recipe(mine["id"], every=False)
    assert ctl.wait_job(job["id"], 60)["state"] == "waiting"
    for body in ({"by": None, "answer": "230 V"}, {"by": 12}):
        c.request("POST", f"/api/v1/jobs/{job['id']}/continue", dict(body, prompt=n()))
        ctl.wait_job(job["id"], 60)
    said = [e for e in c.log() if e.get("job") == job["id"] and e["text"].startswith("Continued by")]
    assert [e["by"] for e in said] == ["A. Tester"] * 2 and "(the project's operator: the Continue named no one)" in said[0]["text"]
    assert "(the project's operator: the name the Continue sent isn't text)" in said[1]["text"]
    c.edit_project(load=8.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    job = c.run_recipe(mine["id"], every=False)
    assert ctl.wait_job(job["id"], 60)["state"] == "waiting"
    c.request("POST", f"/api/v1/jobs/{job['id']}/continue", {"by": "Sam, at the bench", "answer": "230 V", "prompt": n()})
    assert any(e["text"].startswith("Continued by Sam, at the bench: Connect the amplifier.") for e in c.log())
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
    # with no name to be had anywhere, it says so rather than inventing one
    c.edit_project(operator="")

    def nobody():
        raise OSError("no user name")
    monkeypatch.setattr(getpass, "getuser", nobody)
    who, how = ctl._continued_by(None)
    assert who == "someone at the bench" and "neither the Project page nor this computer gives a name" in how
    assert ctl._continued_by("  Sam  ") == ("Sam", None)
    # the review's S3: initials typed as the project's operator, sent by the window's Continue, are who said so, with no
    # remark that the name is too short (the log said "Continued by BF (the project's operator: the name the Continue sent
    # (“BF”) is too short to say who)"); another short name is still said as such
    c.edit_project(operator=" BF ")
    assert ctl._continued_by("BF") == ("BF", None)
    who, how = ctl._continued_by("xy")
    assert who == "BF" and how == "the project's operator: the name the Continue sent (“xy”) is too short to say who"


# -- the card's tick, kept per recipe in the project (decision F30) --------------------------------------------------------------
def test_run_at_every_level_is_kept_per_recipe_in_the_project_until_changed(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    mine = c.save_recipe(MINE)
    rid = mine["id"]
    assert c.recipe_levels(rid)["every"] is None and c.state()["recipeEvery"] == {}
    c.set_recipe_levels(rid, {"level": "third"})
    got = c.set_recipe_levels(rid, every="level")                                     # the tick alone: the kept pick stays
    assert got["every"] == "level" and got["levels"] == {"level": "third"} and c.state()["recipeEvery"] == {rid: "level"}
    assert c.set_recipe_levels(rid, {"level": "1w"})["every"] == "level"              # the levels alone: the tick stays
    job = c.run_recipe(rid)                                                           # no every sent: as the card's tick was left
    assert job["series"]["level"] == "level"
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    assert c.set_recipe_levels(rid, every=False)["every"] is None and c.state()["recipeEvery"] == {}    # as the recipe asks: nothing kept
    job = c.run_recipe(rid)
    assert "series" not in job
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    # a recipe that asks for it itself: unticking is kept (false) until it is ticked again, in this project
    own = c.save_recipe(dict(copy.deepcopy(MINE), name="Asks every", every="level"))
    assert c.recipe_levels(own["id"])["every"] == "level"
    assert c.set_recipe_levels(own["id"], every=False)["every"] is None and c.state()["recipeEvery"] == {own["id"]: False}
    job = c.run_recipe(own["id"])
    assert "series" not in job
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    assert json.loads((Path(ctl.session.path) / "project.json").read_text()).get("recipeEvery") == {own["id"]: False}
    assert c.set_recipe_levels(own["id"], every=True)["every"] == "level" and c.state()["recipeEvery"] == {}
    # refused: a level the recipe doesn't offer, one with a single entry, every on a recipe without levels
    assert refused(c.set_recipe_levels, rid, every="nope").code == "bad_level"
    one = copy.deepcopy(MINE)
    one["name"] = "One entry"
    one["levels"]["level"]["choices"] = one["levels"]["level"]["choices"][:1]
    oid = c.save_recipe(one)["id"]
    e = refused(c.set_recipe_levels, oid, every="level")
    assert e.code == "bad_level" and "one entry only" in e.message
    plain = c.save_recipe({"name": "Plain", "steps": [{"meas": "thd"}]})
    assert refused(c.set_recipe_levels, plain["id"], every=True).code == "bad_level"
    # the project remembers it; a deleted recipe's goes with it
    c.set_recipe_levels(rid, every="level")
    ctl.open_project(str(ctl.session.path))
    assert c.state()["recipeEvery"] == {rid: "level"}
    c.delete_recipe(rid)
    assert c.state()["recipeEvery"] == {}


def test_a_recipe_step_s_sweep_cancelled_part_way_is_kept_cancelled_and_never_counted_as_passed(app):
    """Decision F9: the step reads cancelled, with no verdict, and the recipe run counts it neither passed nor failed."""
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    rid = c.save_recipe({"name": "Long sweep", "session": {"dut": "device"}, "steps": [
        {"meas": "tvf", "name": "Distortion across the band", "limit": 0.0,
         "settings": {"tvf": {"pts": "12", "fft": 32768, "level": -20.0, "settle": None}}}]})["id"]
    job = ctl.run_recipe(rid, show=False)
    import time
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and ctl.job_info(job["id"])["progress"].get("k", 0) < 4:
        time.sleep(0.005)
    ctl.cancel_job(job["id"])
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "cancelled" and len(j["runIds"]) == 1
    kept = c.recipe_runs()[-1]
    assert kept["state"] == "cancelled" and kept["steps"][0]["state"] == "cancelled" and kept["steps"][0]["pass"] is None
    assert kept["passed"] == 0 and kept["failed"] == 0 and ctl.run_record(j["runIds"][0])["verdict"] is None


# -- what a recipe set says so, and Undo leaves it alone (decision W-37) -------------------------------------------------------
def test_settings_a_running_recipe_set_say_so_and_after_it_the_pages_and_undo_are_as_before(app):
    c, ctl, tmp = app
    device_project(c, ctl, rated=6.0)
    ctl.patch_settings({"thd": {"fft": 32768, "avg": 2}})                          # the person's own change: one step for Undo
    rid = c.save_recipe({"name": "Sets", "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "name": "Distortion", "ask": "Ready?", "settings": {"thd": {"fft": 8192, "range": "Auto", "xtalk": "Off"}}},
        {"meas": "fr", "name": "Response into 4 Ω", "load": 4, "settings": {"fr": {"len": 65536, "level": -20.0}}},
        {"meas": "noise", "name": "Noise", "note": "Mains volts"}]})["id"]
    before = c.settings()
    job = ctl.run_recipe(rid, show=False)
    assert ctl.wait_job(job["id"], 60)["state"] == "waiting"
    hist = c.state()["history"]                                                    # while a recipe runs, no Undo at all
    assert hist["undo"] is None and hist["redo"] is None and hist["recipe"] is True
    assert refused(c.undo).code == "busy" and refused(c.revert, "thd", "run").code == "busy"
    while ctl.wait_job(job["id"], 60)["prompt"].get("note") is None:
        ctl.continue_job(job["id"], by=BY)
    st = c.state()                                                                 # stopped before its last step
    rs = st["recipeSet"]
    assert rs["thd"]["text"] == "Set by the sequence “Sets”, step 1" and {"fft", "range", "xtalk"} <= set(rs["thd"]["keys"])
    assert rs["thd"]["recipe"] == rid and rs["thd"]["stepName"] == "Distortion" and rs["thd"]["job"] == job["id"]
    assert rs["fr"]["text"] == "Set by the sequence “Sets”, step 2"
    assert rs["session"]["text"] == "Set by the sequence “Sets”, step 2" and set(rs["session"]["keys"]) == {"load", "loadWatts", "loadTol", "ratedLoad"}
    # the Level & distortion page: its run on show was at 8 Ω, the recipe then connected 4 Ω: said as the recipe's
    load = next(x for x in st["changes"]["thd"]["run"] if x["key"] == "load")
    assert load["recipe"] == "Set by the sequence “Sets”, step 2"
    # the step started from the app's defaults, so it set the averages back too: marked as the recipe's, with what it
    # changed alone (not the settings that were at their defaults)
    assert "avg" in rs["thd"]["keys"] and "win" not in rs["thd"]["keys"] and c.settings()["thd"]["avg"] == ST.SCHEMA["thd"]["avg"].default
    assert c.settings()["thd"]["fft"] == 8192
    # held while it runs (tests/test_pages_after_sequence.py): nobody's but the recipe's
    assert refused(c.set, thd={"fft": 16384}).code == "busy" and c.state()["recipeSet"] == rs
    j = through(ctl, job)
    assert j["state"] == "done", j.get("error")
    # after the run: no mark, the pages as before it, and Undo takes back the last change made before the run
    st, s = c.state(), c.settings()
    assert st["recipeSet"] == {} and st["history"]["recipe"] is False
    assert s == before
    c.undo()
    assert c.settings()["thd"]["fft"] == ST.SCHEMA["thd"]["fft"].default and c.settings()["thd"]["avg"] == ST.SCHEMA["thd"]["avg"].default
    c.new_project("Another")                                                       # another project: nothing set by a recipe there
    assert c.state()["recipeSet"] == {}


# -- round three: where a step runs in a series, and an ask that undoes the step before ---------------------------------------
def test_a_step_s_series_and_ask_after_previous_are_checked_kept_and_summed_up(app):
    """Round three, R3 as revised: a step's `series` ("first" or "last") and `askAfterPrevious` (true) are checked, kept
    in the recipe's file and given back; false or left out keeps nothing; the change summary names them in words."""
    c, ctl, tmp = app
    own = copy.deepcopy(MINE)
    own["name"] = "Placed"
    own["steps"][1].update(series="last", ask="Swap the load, then put the first one back.")
    own["steps"].append({"meas": "thd", "name": "Back on 8 Ω", "load": 8, "ask": "Put the 8 Ω load back.", "askAfterPrevious": True})
    saved = c.save_recipe(own)
    kept = stored(tmp, saved["id"])["steps"]
    assert kept[1]["series"] == "last" and kept[2]["askAfterPrevious"] is True
    assert "series" not in kept[0] and "askAfterPrevious" not in kept[0] and "askAfterPrevious" not in kept[1]
    assert c.recipe(saved["id"])["steps"][2]["askAfterPrevious"] is True and c.recipe(saved["id"], raw=True)["steps"][1]["series"] == "last"
    off = copy.deepcopy(own)
    off["name"] = "Placed, off"
    off["steps"][2]["askAfterPrevious"] = False
    off["steps"][1]["series"] = False                    # false or null: left out, the app places it
    kept = stored(tmp, c.save_recipe(off)["id"])["steps"]
    assert "askAfterPrevious" not in kept[2] and "series" not in kept[1]
    for step, change, field, words in ((1, {"series": "middle"}, "series", 'series is "first"'),
                                       (1, {"series": True}, "series", 'series is "first"'),
                                       (0, {"askAfterPrevious": True}, "askAfterPrevious", "the first step has no step before it"),
                                       (2, {"askAfterPrevious": True, "ask": ""}, "askAfterPrevious", "give the step an ask"),
                                       (2, {"askAfterPrevious": "yes"}, "askAfterPrevious", "askAfterPrevious is true"),
                                       (2, {"askAfterPrevious": 1}, "askAfterPrevious", "askAfterPrevious is true")):
        bad = copy.deepcopy(own)
        bad["name"] = "Bad placing"
        bad["steps"][step].update(change)
        e = refused(c.save_recipe, bad)
        assert (e.code, e.body["step"], e.body["field"]) == ("bad_recipe", step, field) and words in e.message, (change, e.message)
    chg = c.check_recipe(off, original=saved["id"])["changes"]["fromOriginal"]["steps"]
    texts = [f["text"] for s in chg for f in s["fields"]]
    # in the creator's own words: the field's label and its options
    assert "Position in a run at all levels: Automatic (Was: After the last round)" in texts
    assert "Instruction shown: Whenever the step runs (Was: Only right after the step before)" in texts


def test_the_state_and_the_level_answers_say_which_entries_a_run_at_every_level_would_leave_out(app):
    """Round three, R6: before a run, the state (recipeSeries) and the level answers (series) say what a run at every
    level would make of the recipe as the project stands, worked out as the run's own plan: the level it goes through,
    its rounds of its entries, the entries left out as the same level as one before, and those the project can't give
    yet (unmet: a run at every level is refused until it does)."""
    c, ctl, tmp = app
    st = c.state()
    unmet = [{"entry": "a third of rated power", "id": "third"}, {"entry": "rated power", "id": "rated"}]
    every = [{"entry": "1 W", "id": "1w"}, {"entry": "a third of rated power", "id": "third"}, {"entry": "rated power", "id": "rated"},
             {"entry": "2.83 V", "id": "2.83v"}]
    assert st["recipeSeries"]["amp-valve"] == {"level": "level", "rounds": 4, "entries": 4, "skipped": [],       # nothing to compare yet
                                               "order": every,                                                   # nor to order
                                               "unmet": unmet + [{"entry": "2.83 V", "id": "2.83v"}]}            # (no load, no rating)
    assert "analyzer" not in st["recipeSeries"] and st["recipeSeries"]["headphone-sbaf"]["level"] == "level33"
    device_project(c, ctl)
    # no rated output: the entries worked out from it can't be given yet, and a run at every level is refused (not promised)
    assert c.state()["recipeSeries"]["amp-valve"]["unmet"] == unmet and c.recipe_levels("amp-valve")["series"]["unmet"] == unmet
    e = refused(c.run_recipe, "amp-valve", every="level")
    assert (e.status, e.code) == (409, "level_unmet")
    c.edit_project(rated=3.0, ratedUnit="W")
    want = {"level": "level", "rounds": 2, "entries": 4, "skipped": [{"entry": "a third of rated power", "same": "1 W", "id": "third", "sameId": "1w"},
                                                                       {"entry": "2.83 V", "same": "1 W", "id": "2.83v", "sameId": "1w"}], "unmet": [],
            "order": [{"entry": "1 W", "id": "1w"}, {"entry": "rated power", "id": "rated"}]}
    assert c.state()["recipeSeries"]["amp-valve"] == want and c.recipe_levels("amp-valve")["series"] == want
    assert c.state()["recipeSeries"]["amp-valve"] == want                       # the same, worked out once for both (kept until a change)
    mine = c.save_recipe(MINE)
    assert c.recipe_levels(mine["id"])["series"] == {"level": "level", "rounds": 1, "entries": 3, "skipped": [     # a third of 3 W is 1 W too
        {"entry": "2.83 V", "same": "1 W", "id": "2.83v", "sameId": "1w"}, {"entry": "a third of rated power", "same": "1 W", "id": "third", "sameId": "1w"}],
        "unmet": [], "order": [{"entry": "1 W", "id": "1w"}]}
    # the card's tick on the other level: the preview follows it, as the run would
    got = c.set_recipe_levels(mine["id"], every="level4")
    assert got["series"] == {"level": "level4", "rounds": 2, "entries": 2, "skipped": [], "unmet": [],
                             "order": [{"entry": "1 W (same power as 8 Ω)", "id": "same-power"}, {"entry": "2.83 V (same V as 8 Ω)", "id": "same-voltage"}]}
    assert c.state()["recipeSeries"][mine["id"]]["level"] == "level4"
    # and it is what the run then does
    c.edit_project(load=16.0)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    pre = c.recipe_levels(mine["id"])["series"]
    job = c.run_recipe(mine["id"])
    assert job["series"]["of"] == pre["rounds"] and job["series"]["skipped"] == [{"entry": x["entry"], "same": x["same"]} for x in pre["skipped"]]
    assert job["series"]["entries"] == [x["entry"] for x in pre["order"]]                # in the order the preview said
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
    assert c.recipe_levels("analyzer")["series"] is None


# -- a Continue names the prompt it answers ---------------------------------------------------------------------------------
def test_a_client_continue_answers_the_prompt_it_read_never_the_one_up_when_it_sends(app):
    """api2-4 (again): the client filled the prompt in from a read made as it sent, so a script's late Continue for the
    load swap answered the next instruction unread, and the log said so. It now sends the number of the last prompt it
    read of the job, and with none read it sends nothing."""
    c, ctl, tmp = app
    device_project(c, ctl, device="Power amplifier", load=4.0)
    rec = c.save_recipe({"name": "Two stops", "session": {"dut": "device"},
                         "steps": [{"meas": "thd", "name": "Gain into 8 ohms", "load": 8, "base": "defaults",
                                    "ask": "Turn the amplifier's volume control to its lowest setting.",
                                    "settings": {"thd": {"level": -20, "fft": 8192}}}]})
    job = c.run_recipe(rec["id"], every=False)
    assert c.wait(job["id"], 60)["prompt"]["n"] == 1
    url = c.url + "/api/v1/jobs/" + job["id"]
    # two callers that read nothing (the finding's own repro): neither is sent
    for who in ("the window", "the script"):
        e = refused(Client(c.url, c.token).continue_job, job["id"], by=f"{who}: the 8 ohm load is on")
        assert (e.status, e.code) == (400, "bad_request") and "hasn't read a prompt of job" in e.message, who
    assert c.job(job["id"])["state"] == "waiting" and c.job(job["id"])["prompt"]["n"] == 1
    # the script reads the load swap; the window answers it first; the script's Continue, sent late, is refused
    script = Client(c.url, c.token)
    assert script.job(job["id"])["prompt"]["step"] == "load"
    assert c.request("POST", url[len(c.url):] + "/continue", {"by": "the window: the 8 ohm load is on", "prompt": 1})["state"] == "running"
    j = c.wait(job["id"], 60)
    ask = "Turn the amplifier's volume control to its lowest setting."
    assert j["state"] == "waiting" and j["prompt"]["n"] == 2 and j["prompt"]["text"] == ask + " Then it reads: Level & distortion."
    e = refused(script.continue_job, job["id"], by="the script (Sam said so in chat): the 8 ohm load is on", answer="x")
    assert (e.status, e.code) == (409, "prompt_changed") and ask in e.message
    assert c.job(job["id"])["state"] == "waiting" and ctl.jobs[job["id"]].answer is None
    assert not any(x["text"].startswith("Continued") and "volume control" in x["text"] for x in c.log())
    # once it has read the new prompt, its Continue answers that one
    assert script.wait(job["id"], 5)["prompt"]["n"] == 2
    assert script.continue_job(job["id"], by="the script, having read it out: volume at its lowest")["state"] == "running"
    assert c.wait(job["id"], 120)["state"] == "done"


def test_a_continue_naming_a_prompt_the_job_never_showed_is_not_told_the_prompt_changed(app):
    """api-03-b2-1: a Continue naming prompt 7 while the job waited at its first was told the prompt "changed since it was
    read": no prompt 7 was ever shown. A number the job never showed says so; one already answered says the prompt changed."""
    c, ctl, tmp = app
    device_project(c, ctl, device="Power amplifier", load=4.0)
    rec = c.save_recipe({"name": "Two stops", "session": {"dut": "device"},
                         "steps": [{"meas": "thd", "name": "Gain into 8 ohms", "load": 8, "base": "defaults",
                                    "ask": "Turn the amplifier's volume control to its lowest setting.",
                                    "settings": {"thd": {"level": -20, "fft": 8192}}}]})
    job = c.run_recipe(rec["id"], every=False)
    j = c.wait(job["id"], 60)
    assert j["state"] == "waiting" and j["prompt"]["n"] == 1
    url = f"/api/v1/jobs/{job['id']}/continue"
    for n in (7, 0, -1):
        e = refused(c.request, "POST", url, {"by": "the script", "prompt": n})
        assert (e.status, e.code) == (409, "prompt_changed"), n
        assert f"has shown no prompt {n}: the one up is prompt 1" in e.message and "changed since" not in e.message, e.message
        assert j["prompt"]["text"] in e.message and "Nothing was carried on" in e.message
    assert c.job(job["id"])["state"] == "waiting" and c.job(job["id"])["prompt"]["n"] == 1
    assert c.request("POST", url, {"by": "the window: the 8 ohm load is on", "prompt": 1})["state"] == "running"
    j = c.wait(job["id"], 60)
    assert j["state"] == "waiting" and j["prompt"]["n"] == 2
    e = refused(c.request, "POST", url, {"by": "the script", "prompt": 1})
    assert e.code == "prompt_changed" and "changed since it was read: prompt 1 was answered already" in e.message
    e = refused(c.request, "POST", url, {"by": "the script", "prompt": 3})
    assert "has shown no prompt 3: the one up is prompt 2" in e.message
    c.cancel(job["id"])
    c.wait(job["id"], 60)


def test_a_second_continue_for_a_stop_already_answered_never_answers_the_next_prompt(app):
    """Two callers answer one stop a moment apart (the window and a script): the first carries the job on, and the job at
    once stops again with the step's own instruction. The second, sent for the load swap, names that stop's prompt: it is
    refused (409 prompt_changed), the new instruction stays up unread, and nothing is logged as confirming it."""
    c, ctl, tmp = app
    device_project(c, ctl, device="Power amplifier", load=4.0)
    rec = c.save_recipe({"name": "Two stops", "session": {"dut": "device"},
                         "steps": [{"meas": "thd", "name": "Gain into 8 ohms", "load": 8, "base": "defaults",
                                    "ask": "Turn the amplifier's volume control to its lowest setting.",
                                    "settings": {"thd": {"level": -20, "fft": 8192}}}]})
    job = c.run_recipe(rec["id"], every=False)
    j = c.wait(job["id"], 60)
    assert j["state"] == "waiting" and j["prompt"]["step"] == "load" and j["prompt"]["n"] == 1
    first = j["prompt"]["n"]
    url = f"/api/v1/jobs/{job['id']}/continue"
    assert c.request("POST", url, {"by": "the window: the 8 ohm load is on", "prompt": first})["state"] == "running"
    j = c.wait(job["id"], 60)
    ask = "Turn the amplifier's volume control to its lowest setting."
    assert j["state"] == "waiting" and j["prompt"]["text"] == ask + " Then it reads: Level & distortion." and j["prompt"]["n"] == 2
    e = refused(c.request, "POST", url, {"by": "the script: the 8 ohm load is on", "answer": "x", "prompt": first})
    assert (e.status, e.code) == (409, "prompt_changed") and ask in e.message and "Nothing was carried on" in e.message
    j = c.job(job["id"])
    assert j["state"] == "waiting" and j["prompt"]["text"] == ask + " Then it reads: Level & distortion." and j["prompt"]["n"] == 2
    assert not any(x["text"].startswith("Continued") and "volume control" in x["text"] for x in c.log())
    assert ctl.jobs[job["id"]].answer is None                           # nothing typed was kept for the wrong question
    # a Continue over HTTP says which prompt it answers; a prompt that isn't a number is refused the same way
    for body in ({"by": "the script"}, {"by": "the script", "prompt": None}, {"by": "the script", "prompt": "2"},
                 {"by": "the script", "prompt": True}):
        e = refused(c.request, "POST", url, body)
        assert (e.status, e.code) == (400, "bad_request") and "prompt" in e.message, body
    assert c.job(job["id"])["state"] == "waiting"
    # the client without a prompt answers the one it last read (the wait above read prompt 2): it carries on
    assert c.continue_job(job["id"], by="the script, having read it: volume at its lowest")["state"] == "running"
    j = c.wait(job["id"], 120)
    assert j["state"] == "done", j.get("error")
    said = [x["text"] for x in c.log() if x.get("job") == job["id"] and x["text"].startswith("Continued")]
    assert len(said) == 2 and said[1].startswith("Continued by the script, having read it: volume at its lowest: " + ask)
    # a job no longer waiting answers not_waiting, prompt or none
    e = refused(c.continue_job, job["id"], by="late")
    assert (e.status, e.code) == (409, "not_waiting")
    e = refused(c.continue_job, job["id"], by="late", prompt=2)
    assert (e.status, e.code) == (409, "not_waiting")


ROUNDS = {"name": "Noise at a level", "session": {"dut": "device"},
          "levels": {"level": {"label": "Measurement level", "default": "0.5v", "custom": "V", "choices": [
              {"id": "0.5v", "label": "0.5 V", "short": "0.5 V", "volts": 0.5},
              {"id": "2v", "label": "2 V", "short": "2 V", "volts": 2.0}]}},
          "steps": [{"name": "Noise, as SNR against {level}", "meas": "noise", "base": "defaults", "limit": 115.0, "onFail": "continue",
                     "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}}]}


def test_a_round_s_run_opened_is_shown_as_its_step_graded_it_and_its_settings_go_on_no_page(app):
    c, ctl, tmp = app
    device_project(c, ctl, name="Rounds")
    ctl.patch_settings({"limits": {"on": True}})
    rid = c.save_recipe(ROUNDS)["id"]
    j = through(ctl, c.run_recipe(rid, every="level"))
    assert j["state"] == "done", j.get("error")
    first, last = j["runIds"]
    rec = ctl.run_record(first)
    kept = rec["verdict"]
    assert abs(rec["settings"]["noise"]["snrRef"] - (-6.02)) < 0.01
    assert abs(ctl.run_record(last)["settings"]["noise"]["snrRef"] - 6.02) < 0.01
    assert c.settings()["noise"]["snrRef"] == ST.SCHEMA["noise"]["snrRef"].default      # the page's own, as before the run
    assert ctl.run_record(last)["verdict"]["pass"] is True                # 12 dB higher: round 2 passes where round 1 fails
    # its settings are the step's: refused for the page (up to 0.65.0 its analysis settings went there), and opened it shows what
    # its step gave it, a round at another level against its own level
    had = c.settings()
    e = refused(c.open_run, first, settings="run")
    assert (e.status, e.code) == (409, "run_of_sequence") and c.settings() == had
    o = c.open_run(first)
    v = o["verdict"]
    assert v["metric"] == kept["metric"] and "−6.02 dBV" in v["metric"].replace("-", "−")
    assert v["pass"] is kept["pass"] is False
    assert all(abs(a - b) < 0.01 for a, b in zip(v["values"].values() if isinstance(v["values"], dict) else v["values"],
                                                 kept["values"].values() if isinstance(kept["values"], dict) else kept["values"]))
    assert c.settings() == had
    shown = {x["key"]: x["was"] for x in c.results("noise")["changes"]["applied"]}
    assert shown["snrRef"] == rec["settings"]["noise"]["snrRef"]         # and the page lists what differs
    # opened without a body: the page's settings as they stand, the run shown as measured with its own grade (Noise &
    # hum opens a saved run as measured since 0.12.0, changed on purpose); analysed again, graded by today's reference
    ctl.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": 6.0206}})
    o = c.open_run(first)
    assert o["verdict"]["metric"] == kept["metric"] and c.settings()["noise"]["snrRef"] == 6.0206
    again = c.results_analysis("noise", "analysed again")
    assert again["verdict"]["metric"] != kept["metric"]
    c.results_analysis("noise", "as measured")
    e = refused(c.open_run, first, settings="mine")
    assert (e.status, e.code) == (400, "bad_request")
    e = refused(c.request, "POST", f"/api/v1/runs/{first}/open", {"settings": "run", "also": 1})
    assert (e.status, e.code) == (400, "bad_request") and "also" in e.message
    job = c.run_recipe(rid, every=False)
    try:
        e = refused(c.open_run, last, settings="run")
        assert (e.status, e.code) == (409, "busy")
    finally:
        through(ctl, job)
