"""Limits stay off by default; their defaults follow the project's kind of device, its Test sequence (the owner's
decision of 11 December 2026): the figure the sequence gives the first step of each measurement that carries one,
Noise & hum's only in the metric its step grades by; today's where the sequence gives none, in Manual mode, or for a
sequence of one's own with no figure. A new project of a kind starts with them; changing the Test sequence moves a
limit that still stands at the previous kind's default to the new one's and leaves one set otherwise, one step for
Undo; an existing project's limits read as 0.26.0 read them (tests/fixtures/projects_0260: projects made and kept by
0.26.0's own code, of several kinds, limits set and never set, one kept earlier without two limits, and every limit
0.26.0 read on opening each). GET /schema keeps each setting's `default`, and gives the project's beside it."""
import json
import shutil
from pathlib import Path

import pytest

from app import recipes as RC
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store

FX = Path(__file__).parent / "fixtures" / "projects_0260"
UNIVERSAL = {k: f.default for k, f in ST.SCHEMA["limits"].items()}


def _ctl(tmp_path):
    return Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)


@pytest.fixture
def ctl(tmp_path):
    c = _ctl(tmp_path)
    yield c
    c.shutdown()


def canned(rid):
    return next(r for r in RC.canned_raw() if r["id"] == rid)


def test_each_built_in_sequence_gives_its_first_figure_of_each_measurement():
    lv = RC.limit_defaults(canned("line-valve"))
    assert {k: v["value"] for k, v in lv.items()} == {"noise": 75.0, "thd": -46.0, "fr": 0.5, "tvf": -40.0, "xtalk": -50.0}
    assert lv["noise"]["grade"] == "S/N against the reference" and lv["thd"]["grade"] is None
    an = RC.limit_defaults(canned("analyzer"))
    assert an["noise"] == {"value": -112.0, "step": 0, "grade": "Level"}
    for rid in ("dac-aes17", "dac-quick", "headphone-sbaf", "quick"):      # none (null, or not graded)
        assert RC.limit_defaults(canned(rid)) == {}, rid
    # a step not graded is passed over, and the next of its measurement looked at; a figure a limit can't hold is none
    mine = {"steps": [{"meas": "thd", "limit": False}, {"meas": "thd", "limit": -55.0}, {"meas": "fr", "limit": 99.0},
                      {"meas": "noise", "limit": -105.0}, {"meas": "maxout", "limit": None}]}
    assert {k: (v["value"], v["grade"]) for k, v in RC.limit_defaults(mine).items()} == {"thd": (-55.0, None), "noise": (-105.0, "Level")}


def test_a_new_project_of_a_kind_starts_with_its_defaults_and_limits_off(ctl):
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    lim = ctl.settings["limits"]
    assert lim["on"] is False
    want = dict(UNIVERSAL, thd=-46.0, fr=0.5, tvf=-40.0, xtalk=-50.0)      # (Noise & hum grades the level: today's there)
    assert lim == want, lim
    d = ctl.state()["limitDefaults"]
    assert d["kind"] == "line-valve" and d["name"] == "Line stage, valve" and d["values"] == {k: v for k, v in want.items() if k != "on"}
    # Manual mode: today's defaults (the valve project's, at their defaults, follow back)
    ctl.new_project("Manual", {"dut": "device", "kind": ""})
    assert ctl.settings["limits"] == UNIVERSAL
    assert ctl.state()["limitDefaults"]["values"]["thd"] == UNIVERSAL["thd"]


def test_noise_follows_only_in_the_metric_its_step_grades_by(ctl):
    ctl.new_project("First", {"dut": "device", "kind": ""})
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    assert ctl.settings["limits"]["noise"] == 75.0
    ctl.new_project("Analyzer", {"dut": "none", "kind": "analyzer"})      # its step grades the level: SNR stays today's
    assert ctl.settings["noise"]["grade"] == "S/N against the reference"
    assert ctl.settings["limits"]["noise"] == UNIVERSAL["noise"]


def test_a_limit_set_by_hand_carries_into_a_new_project_as_before(ctl):
    ctl.new_project("Manual", {"dut": "device", "kind": ""})
    ctl.patch_settings({"limits": {"thd": -60.0}})
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    assert ctl.settings["limits"]["thd"] == -60.0 and ctl.settings["limits"]["fr"] == 0.5


def test_changing_the_test_sequence_moves_only_the_limits_at_the_previous_kind_s_defaults(ctl):
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    ctl.patch_settings({"limits": {"on": True, "fr": 0.3}})
    before = dict(ctl.settings["limits"])
    ctl.patch_settings({"session": {"kind": "line-solid"}})
    lim = ctl.settings["limits"]
    assert (lim["thd"], lim["tvf"], lim["xtalk"]) == (-80.0, -74.0, -80.0) and lim["fr"] == 0.3 and lim["on"] is True
    assert lim["noise"] == UNIVERSAL["noise"] and lim["imd"] == UNIVERSAL["imd"]
    # one step for Undo, with the rest
    ctl.undo()
    assert ctl.settings["session"]["kind"] == "line-valve" and ctl.settings["limits"] == before
    ctl.redo()
    assert ctl.settings["limits"]["thd"] == -80.0
    # a limit sent with the change is the person's own
    ctl.patch_settings({"session": {"kind": "line-valve"}, "limits": {"thd": -70.0}})
    assert ctl.settings["limits"]["thd"] == -70.0 and ctl.settings["limits"]["xtalk"] == -50.0
    # to Manual mode: the limits at the valve kind's defaults go back to today's
    ctl.patch_settings({"session": {"kind": ""}})
    assert ctl.settings["limits"]["xtalk"] == UNIVERSAL["xtalk"] and ctl.settings["limits"]["thd"] == -70.0


def test_defaults_puts_a_limit_back_to_the_kind_s_default(ctl):
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    ctl.patch_settings({"limits": {"thd": -60.0}})
    out = ctl.set_defaults(["limits.thd"])
    assert out["changed"] == 1 and ctl.settings["limits"]["thd"] == -46.0
    ctl.undo()
    assert ctl.settings["limits"]["thd"] == -60.0


def test_the_schema_keeps_each_default_and_gives_the_project_s_beside_it(ctl):
    from app.client import Client
    from app.server import AppServer
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        sch = Client(srv.url, srv.token).schema()
    finally:
        srv.stop()
    assert sch["groups"]["limits"]["thd"]["default"] == UNIVERSAL["thd"]
    assert sch["defaultsNow"] == {"limits.thd": {"default": -46.0, "sequence": "Line stage, valve"},
                                  "limits.fr": {"default": 0.5, "sequence": "Line stage, valve"},
                                  "limits.tvf": {"default": -40.0, "sequence": "Line stage, valve"},
                                  "limits.xtalk": {"default": -50.0, "sequence": "Line stage, valve"}}


def test_a_sequence_of_one_s_own_with_no_figure_leaves_today_s(ctl, tmp_path):
    ctl.new_project("Mine", {"dut": "device", "kind": ""})
    r = ctl.save_recipe({"name": "My bench", "device": "line", "steps": [{"name": "Distortion", "meas": "thd", "settings": {}}]})
    ctl.patch_settings({"session": {"kind": r["id"]}})
    assert ctl.settings["limits"] == UNIVERSAL
    r2 = ctl.save_recipe({"name": "My strict bench", "device": "line", "steps": [{"name": "Distortion", "meas": "thd", "settings": {}, "limit": -90.0}]})
    ctl.patch_settings({"session": {"kind": r2["id"]}})
    assert ctl.settings["limits"]["thd"] == -90.0


@pytest.mark.parametrize("name", sorted(p.name for p in FX.iterdir() if p.is_dir()))
def test_a_project_kept_by_0_26_0_opens_with_the_limits_0_26_0_gave_it(ctl, tmp_path, name):
    want = json.loads((FX / "limits_0260.json").read_text(encoding="utf-8"))[name]
    w = tmp_path / "open" / name
    shutil.copytree(FX / name, w)
    before = (w / "project.json").read_bytes()
    ctl.open_project(str(w))
    assert ctl.settings["limits"] == want, (name, ctl.settings["limits"])
    # every limit as 0.26.0 read it: the page's own (the window shows it) and in the schema's project defaults beside
    assert ctl.get_settings()["limits"] == want
    # closed, the project is saved whole as 0.26.0 saved it (a limit an earlier version did not keep written in): every
    # limit as 0.26.0 read it
    ctl.close_project()
    assert json.loads((w / "project.json").read_text(encoding="utf-8"))["settings"]["limits"] == want
    assert {k: v for k, v in json.loads(before)["settings"]["limits"].items()} == {k: want[k] for k in json.loads(before)["settings"]["limits"]}
