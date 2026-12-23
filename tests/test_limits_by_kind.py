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
    assert not any(d["differs"].values())
    # Manual mode, from a valve project: today's defaults, nothing carried from another kind
    ctl.patch_settings({"limits": {"thd": -60.0}})
    ctl.new_project("Manual", {"dut": "device", "kind": ""})
    assert ctl.settings["limits"] == UNIVERSAL


def test_a_new_project_of_the_same_sequence_carries_its_limits_and_of_another_takes_its_own(ctl):
    """(A2) a new project of the Test sequence of the project open carries its limits, as 0.26.0 did; of another, it
    takes its own kind's defaults (0.26.0 carried −100 dB from a valve project into a solid-state one)."""
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    ctl.patch_settings({"limits": {"thd": -60.0, "on": True}})
    ctl.new_project("Valve 2", {"dut": "device", "kind": "line-valve"})
    assert ctl.settings["limits"]["thd"] == -60.0 and ctl.settings["limits"]["on"] is False
    ctl.new_project("Solid", {"dut": "device", "kind": "line-solid"})
    assert ctl.settings["limits"] == dict(UNIVERSAL, thd=-80.0, fr=0.1, tvf=-74.0, xtalk=-80.0)
    ctl.patch_settings({"limits": {"fr": 0.3}})
    ctl.new_project("Manual", {"dut": "device", "kind": ""})
    ctl.patch_settings({"limits": {"fr": 0.2}})
    ctl.new_project("Manual 2", {"dut": "device", "kind": ""})
    assert ctl.settings["limits"]["fr"] == 0.2


def test_a_template_s_limits_win_in_a_new_project(ctl):
    ctl.new_project("Mine", {"dut": "device", "kind": "line-valve"})
    ctl.patch_settings({"limits": {"thd": -52.0}})
    ctl.save_template("Strict valve")
    ctl.new_project("Manual", {"dut": "device", "kind": ""})
    ctl.new_project("From it", {"dut": "device", "kind": "line-valve"}, template="Strict valve")
    assert ctl.settings["limits"]["thd"] == -52.0


def test_noise_s_default_belongs_to_its_metric(ctl):
    """(A3) under Level: the sequence's Level figure, else −110 dBV; under S/N: the sequence's S/N figure, else none:
    no default offered, Defaults leaves the limit alone, defaultsNow has no entry."""
    ctl.new_project("Manual", {"dut": "device", "kind": ""})
    assert ctl.limit_defaults()["values"]["noise"] == -110.0
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}, "limits": {"noise": 70.0}})
    d = ctl.limit_defaults()
    assert "noise" not in d["values"] and "noise" not in d["differs"]
    assert ctl.set_defaults(["limits.noise"])["changed"] == 0 and ctl.settings["limits"]["noise"] == 70.0
    ctl.patch_settings({"session": {"kind": "line-valve"}})
    assert ctl.limit_defaults()["values"]["noise"] == 75.0 and ctl.settings["limits"]["noise"] == 70.0
    # Defaults of the grade and the limit at once: the limit's worked out against the grade it puts back (Level)
    out = ctl.set_defaults(["noise.grade", "limits.noise"])
    assert ctl.settings["noise"]["grade"] == "Level" and ctl.settings["limits"]["noise"] == -110.0, out
    # a new project of a kind whose noise figure is of the other metric: none of it
    ctl.new_project("Analyzer", {"dut": "none", "kind": "analyzer"})
    assert ctl.settings["limits"]["noise"] == -112.0


def test_a_noise_step_s_metric_is_its_effective_one_a_preset_s_included(ctl):
    ctl.new_project("Mine", {"dut": "device", "kind": ""})
    ctl.save_preset("noise", "SNR", {"grade": "S/N against the reference", "snrRef": 0.0})
    r = ctl.save_recipe({"name": "My noise", "device": "line", "steps": [{"name": "Noise", "meas": "noise", "settings": {},
                                                                        "preset": "SNR", "limit": 75.0}]})
    ctl.patch_settings({"session": {"kind": r["id"]}})
    assert ctl.limit_defaults()["values"]["noise"] == -110.0           # (Level: the step's figure is an S/N floor)
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
    assert ctl.limit_defaults()["values"]["noise"] == 75.0


def test_changing_the_test_sequence_never_moves_a_limit(ctl):
    """(A1) a limit set on purpose to what happens to be a default is the person's: a change of Test sequence moves
    no limit; each limit that differs from the new kind's default says so, and Defaults puts it there."""
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    ctl.patch_settings({"limits": {"on": True, "thd": -46.0}})
    before = dict(ctl.settings["limits"])
    ctl.patch_settings({"session": {"kind": "line-solid"}})
    assert ctl.settings["limits"] == before
    d = ctl.state()["limitDefaults"]
    assert d["values"]["thd"] == -80.0 and d["differs"]["thd"] is True and d["differs"]["fr"] is True and d["differs"]["imd"] is False
    ctl.undo()
    assert ctl.settings["session"]["kind"] == "line-valve" and ctl.settings["limits"] == before
    # set by hand, the sequence changed, Undo: the limit as it was set
    ctl.patch_settings({"limits": {"thd": -80.0}})
    ctl.patch_settings({"session": {"kind": "line-solid"}})
    ctl.undo()
    assert ctl.settings["limits"]["thd"] == -80.0
    ctl.set_defaults(["limits.thd"])
    assert ctl.settings["limits"]["thd"] == -46.0


def test_a_setup_naming_a_kind_and_a_limit_keeps_its_limit(ctl):
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve"})
    ctl.apply_setup({"format": "qa403-setup", "settings": {"session": {"kind": "line-solid"}, "limits": {"thd": -46.0, "xtalk": -50.0}}})
    assert ctl.settings["session"]["kind"] == "line-solid" and ctl.settings["limits"]["thd"] == -46.0 and ctl.settings["limits"]["xtalk"] == -50.0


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
    assert ctl.settings["limits"] == UNIVERSAL and ctl.limit_defaults()["values"]["thd"] == -90.0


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


def test_a_step_s_limit_of_nought_is_a_limit_the_run_takes_and_its_default():
    """(0.27.0 left this) a step's limit of 0 was taken as none by a run of the sequence (0 equals false in Python),
    while the sequence editor offered it as a Level limit. Nought is a limit now: the run takes it, and it gives the
    default; one function decides both. False and none are still none."""
    r = {"steps": [{"meas": "noise", "limit": 0}, {"meas": "noise", "limit": -105.0}, {"meas": "thd", "limit": 0.0}]}
    got = RC.limit_defaults(r)
    assert got["noise"] == {"value": 0.0, "step": 0, "grade": "Level"}, got
    assert [RC.takes_limit(s) for s in r["steps"]] == [True, True, True]
    assert RC.takes_limit({"limit": False}) is False and RC.takes_limit({}) is False and RC.takes_limit({"limit": None}) is False
    assert RC.step_patch({"meas": "noise", "limit": 0}, ST.defaults(), {})["noise"]["grade"] == "Level"


def test_a_noise_step_with_a_limit_of_nought_is_run_with_that_limit(ctl):
    """(0.27.0 left this) the run took a noise step's limit of 0 as none: the step was graded by whatever the project
    held. It is run with 0 dBV as its limit now, the noise graded as a level."""
    ctl.new_project("Nought")
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "limits": {"noise": -150.0}})
    ctl.connect()
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    rid = ctl.save_recipe({"name": "Nought", "session": {"dut": "none"}, "steps": [{"meas": "noise", "limit": 0}]})["id"]
    j = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], 120)
    v = ctl.run_record(j["runIds"][-1])["verdict"]
    assert v["limit"] == 0.0 and v["pass"] is True, v


def test_a_sequence_file_replaced_by_one_of_the_same_size_and_time_gives_its_own_defaults(ctl):
    """(0.27.0 left this) the sequence folder's files were known by name, size and modified time: one replaced by a file
    of the same size and modified time served the earlier defaults until restart."""
    import os
    ctl.new_project("Replaced")
    rid = ctl.save_recipe({"name": "Mine", "steps": [{"meas": "thd", "limit": -61.0}]})["id"]
    ctl.patch_settings({"session": {"kind": rid}})
    assert ctl.limit_defaults()["values"]["thd"] == -61.0
    f = ctl.store.recipe_dir / f"{rid}.json"
    st = f.stat()
    text = f.read_text(encoding="utf-8")
    assert "-61.0" in text
    new = ctl.store.recipe_dir / "new.tmp"
    new.write_text(text.replace("-61.0", "-62.0"), encoding="utf-8")
    os.utime(new, ns=(st.st_atime_ns, st.st_mtime_ns))
    new.replace(f)                                     # (a file of the same size and modified time put in its place)
    assert f.stat().st_size == st.st_size and f.stat().st_mtime_ns == st.st_mtime_ns
    assert ctl.limit_defaults()["values"]["thd"] == -62.0
    with open(f, "r+", encoding="utf-8") as h:         # and one written over in place, its time put back
        h.write(text)
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert ctl.limit_defaults()["values"]["thd"] == -61.0


def test_a_new_project_of_a_sequence_with_no_snr_figure_is_judged_by_the_level_not_the_open_project_s_snr(ctl):
    """(0.27.0 left this) a new project of another Test sequence, made while Noise & hum was judged by the SNR and the
    new sequence gives no SNR figure, kept the open project's noise limit and metric. It is judged by the level now,
    with the level's default: the new sequence's level figure, else the program's."""
    for kind, want in (("analyzer", -112.0), ("quick", UNIVERSAL["noise"])):
        ctl.new_project("Line " + kind, fields={"kind": "line-valve"})
        ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
        ctl.patch_settings({"limits": {"noise": 75.0}})
        ctl.new_project("Other " + kind, fields={"kind": kind})
        s = ctl.get_settings()
        assert s["noise"]["grade"] == "Level" and s["limits"]["noise"] == want, (kind, s["noise"]["grade"], s["limits"]["noise"])
        assert ctl.limit_defaults()["differs"]["noise"] is False


def test_a_step_s_limit_of_true_is_refused_in_words(ctl):
    """(review F6) `limit: true` in a sequence was taken as a limit of 1.0. A boolean other than false is refused."""
    ctl.new_project("Booleans")
    out = ctl.check_recipe({"name": "B", "steps": [{"meas": "noise", "limit": True}]}, None, None, None)
    assert out["ok"] is False and out["problem"]["field"] == "limit" and "number" in out["problem"]["message"]
    with pytest.raises(ApiError):
        ctl.save_recipe({"name": "B", "steps": [{"meas": "noise", "limit": True}]})
    assert ctl.check_recipe({"name": "B", "steps": [{"meas": "noise", "limit": False}]}, None, None, None)["ok"] is True


def test_a_step_from_limit_checking_disabled_to_a_limit_of_nought_is_a_change(ctl):
    """(closing G8) `limit: false` to `limit: 0` read as no change (False == 0 in Python): the sequence editor's Changes
    said nothing. A boolean and a number are never the same there."""
    ctl.new_project("Changes")
    rid = ctl.save_recipe({"name": "Mine", "steps": [{"meas": "noise", "limit": False}]})["id"]
    out = ctl.check_recipe({"name": "Mine", "steps": [{"meas": "noise", "limit": 0}]}, rid, rid, None)
    steps = out["changes"]["fromOriginal"]["steps"]
    assert steps and steps[0]["fields"][0]["field"] == "limit" and steps[0]["fields"][0]["text"] == "Limit: 0 dBV (Was: not checked)", out["changes"]
