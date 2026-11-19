"""The level a recipe runs at, kept per project: chosen on its card (PUT /recipes/{id}/levels), kept in the project file
per recipe id, read back when the project is opened again and not seen by another project, used by a run that names no
level (a level named wins), forgotten when set back to the default; a kept choice the recipe no longer offers gives way
to its default; and what can't be kept is refused."""
import json
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from app.client import Client, ClientError  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from qa403.fake import FakeAnalyzer  # noqa: E402

BY = "the kept-level test, on the simulated analyzer"
LEVELS = {"level": {"label": "Measurement level", "default": "1v", "custom": "V", "choices": [
    {"id": "1v", "label": "1 V", "short": "1 V", "volts": 1.0},
    {"id": "0.5v", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}]}}
MINE = {"name": "Kept level", "session": {"dut": "device"}, "levels": LEVELS, "about": "A stage at {level}.",
        "steps": [{"name": "Gain and distortion at {level}", "meas": "thd", "base": "defaults",
                   "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]}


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


def project_file(ctl) -> dict:
    return json.loads((Path(ctl.session.path) / ctl.session.file).read_text(encoding="utf-8"))


def test_a_level_chosen_is_kept_in_the_project_and_read_back(app):
    c, ctl, _ = app
    c.new_project("Kept")
    rated3 = {"level": {"rated-3": "needs the rated output"}}             # what the entry from the rated output comes to: none given
    # a run at every level: four rounds, none the same as another; the entry 3 dB under rated can't be given yet (no rating)
    four = {"level": "level", "rounds": 4, "entries": 4, "skipped": [], "unmet": [{"entry": "3 dB under rated", "id": "rated-3"}],
            # the rounds from the lowest level to the highest, the one that can't be worked out yet last (R3's second pass, (d))
            "order": [{"entry": "0.5 V", "id": "0.5v"}, {"entry": "1 V", "id": "1v"}, {"entry": "2 V", "id": "2v"},
                      {"entry": "3 dB under rated", "id": "rated-3"}]}
    assert c.recipe_levels("line-solid") == {"id": "line-solid", "levels": {}, "picks": {"level": "1v"}, "levelText": {"level": "1 V"}, "worked": rated3, "every": None,
                                             "series": four}
    assert c.state()["recipeLevels"] == {} and "recipeLevels" not in project_file(ctl)
    got = c.set_recipe_levels("line-solid", {"level": "0.5v"})
    assert got == {"id": "line-solid", "levels": {"level": "0.5v"}, "picks": {"level": "0.5v"}, "levelText": {"level": "0.5 V"}, "worked": rated3, "every": None,
                   "series": four}
    assert c.state()["recipeLevels"] == {"line-solid": {"level": "0.5v"}}
    assert project_file(ctl)["recipeLevels"] == {"line-solid": {"level": "0.5v"}}
    assert any("Line stage, solid-state" in e["text"] and "0.5 V" in e["text"] for e in c.log())
    own = c.set_recipe_levels("line-solid", {"level": "1.5"})            # a value of one's own, typed as text
    assert own["levels"] == {"level": 1.5} and own["levelText"] == {"level": "1.5 V"}
    path = c.project()["path"]
    c.close_project()
    assert c.state()["recipeLevels"] == {}
    assert c.recipe_levels("line-solid")["picks"] == {"level": "1v"}      # no project: its default
    c.open_project(path)
    assert c.state()["recipeLevels"] == {"line-solid": {"level": 1.5}} and c.recipe_levels("line-solid")["picks"] == {"level": 1.5}
    c.new_project("Another")                                              # each project keeps its own
    assert c.state()["recipeLevels"] == {} and c.recipe_levels("line-solid")["levels"] == {}
    c.open_project(path)
    back = c.set_recipe_levels("line-solid", {"level": "1v"})            # the default: nothing kept
    assert back["levels"] == {} and back["picks"] == {"level": "1v"}
    assert c.state()["recipeLevels"] == {} and "recipeLevels" not in project_file(ctl)
    sbaf = c.set_recipe_levels("headphone-sbaf", {"level33": "same-voltage"})     # one of two levels
    assert sbaf["levels"] == {"level33": "same-voltage"} and sbaf["picks"] == {"level": "1mw", "level33": "same-voltage"}
    assert c.set_recipe_levels("headphone-sbaf", {})["levels"] == {} and c.state()["recipeLevels"] == {}


def test_a_run_that_names_no_level_runs_at_the_kept_one(app):
    c, ctl, _ = app
    mine = c.save_recipe(MINE)
    c.new_project("Runs")
    c.edit_project(dut="device", device="A stage", load=10000.0)
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(key=c.hookup()["key"], by=BY)
    c.set_recipe_levels(mine["id"], {"level": "0.5v"})
    job = c.run_recipe(mine["id"], wait=True, timeout=120, show=False)
    assert job["state"] == "done" and job["recipe"]["levels"] == {"level": "0.5 V"}
    assert job["recipe"]["steps"][0]["name"] == "Gain and distortion at 0.5 V"
    assert c.run_record(job["runIds"][-1])["settings"]["thd"]["outV"] == 0.5
    assert c.recipe_runs()[-1]["picks"] == {"level": "0.5v"} and c.recipe_runs()[-1]["levels"] == {"level": "0.5 V"}
    named = c.run_recipe(mine["id"], wait=True, timeout=120, show=False, levels={"level": "1v"})      # a level named wins
    assert named["state"] == "done" and named["recipe"]["levels"] == {"level": "1 V"}
    assert c.run_record(named["runIds"][-1])["settings"]["thd"]["outV"] == 1.0
    assert c.recipe_levels(mine["id"])["levels"] == {"level": "0.5v"}   # a run doesn't change what is kept


def test_a_kept_choice_the_recipe_no_longer_offers_gives_way_to_its_default(app):
    c, _, _ = app
    mine = c.save_recipe(MINE)
    c.new_project("Changed")
    c.set_recipe_levels(mine["id"], {"level": "0.5v"})
    one = {"level": dict(LEVELS["level"], choices=[LEVELS["level"]["choices"][0]])}
    c.save_recipe(dict(MINE, levels=one), mine["id"])
    assert c.recipe_levels(mine["id"]) == {"id": mine["id"], "levels": {}, "picks": {"level": "1v"}, "levelText": {"level": "1 V"}, "worked": {}, "every": None,
                                           "series": None}               # one entry left: no run at every level to preview


def test_what_cant_be_kept_is_refused(app):
    c, _, _ = app
    assert refused(c.set_recipe_levels, "line-solid", {"level": "0.5v"}).code == "no_project"
    c.new_project("Refusals")
    assert refused(c.set_recipe_levels, "line-solid", {"level": "3v"}).code == "bad_level"
    assert refused(c.set_recipe_levels, "line-solid", {"level": 1000}).code == "bad_level"           # beyond a volts level's bounds
    assert refused(c.set_recipe_levels, "line-solid", {"loudness": "1v"}).code == "bad_level"
    assert refused(c.set_recipe_levels, "analyzer", {"level": "1v"}).code == "bad_level"             # it has no levels
    assert refused(c.set_recipe_levels, "no-such-recipe", {}).code == "no_recipe"
    assert refused(c.request, "PUT", "/api/v1/recipes/line-solid/levels", {"levels": "0.5v"}).code == "bad_request"
    assert c.set_recipe_levels("analyzer", {}) == {"id": "analyzer", "levels": {}, "picks": {}, "levelText": {}, "worked": {}, "every": None, "series": None}
    assert c.state()["recipeLevels"] == {}
