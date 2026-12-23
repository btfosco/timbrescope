"""Views taken out of Frequency response in 0.32.0, the owner's decision of 15 December 2026 ("This isn't an acoustics
tool"): the Waterfall (CSD), with its three settings, and Burst decay (the same picture counted in cycles) with its
one. Nothing stored is rewritten: a project, preset, setup or sequence
an earlier version kept that names them opens without an error and does not read them (the view reads as the
default); a program that sends one is refused as for any value or key the program doesn't have; a run kept with the
graph keeps it in its record, unread."""
import json

import pytest

from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from conftest import quick_settle

GONE_VIEWS = ("Waterfall", "Burst decay")
GONE_KEYS = ("csdSpan", "csdWin", "csdSlices", "burstPeriods")
OLD_FR = {"view": "Waterfall", "csdSpan": 5, "csdWin": 16, "csdSlices": 48, "burstPeriods": 40}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    quick_settle(c)
    c.connect()
    yield c
    c.shutdown()


def test_the_schema_has_neither_the_view_nor_its_settings_and_a_program_sending_them_is_refused(ctl):
    fr = ST.SCHEMA["fr"]
    assert not set(GONE_VIEWS) & set(fr["view"].choices) and not set(GONE_KEYS) & set(fr)
    assert all(ST.retired_choice("fr", "view", v) for v in GONE_VIEWS)
    ctl.new_project("Kept", {"dut": "none"})
    for patch in ({"fr": {"view": "Waterfall"}}, {"fr": {"view": "Burst decay"}}, {"fr": {"csdSpan": 5}}, {"fr": {"burstPeriods": 20}}):
        with pytest.raises(ApiError) as e:
            ctl.patch_settings(patch)
        assert e.value.status == 400 and e.value.code == "invalid_setting", patch
    assert ctl.settings["fr"]["view"] == "Gain"
    from app import plots
    assert not {"waterfall", "burst"} & set(plots.VIEWS["fr"])
    assert plots.default_view("fr", {"fr": {"view": "Waterfall"}}) == plots.default_view("fr", {"fr": {"view": "Burst decay"}}) == "gain"


def test_a_project_kept_by_an_earlier_version_naming_them_opens_on_the_default_view(ctl, tmp_path):
    info = ctl.new_project("Kept", {"dut": "none"})
    path = info.get("path") or ctl.project_info()["path"]
    ctl.close_project()
    f = next((tmp_path / "data").rglob("project.json"))
    data = json.loads(f.read_text(encoding="utf-8"))
    data["settings"].setdefault("fr", {}).update(OLD_FR)
    f.write_text(json.dumps(data), encoding="utf-8")
    ctl.open_project(path)
    assert ctl.settings["fr"]["view"] == "Gain" and not set(GONE_KEYS) & set(ctl.settings["fr"])
    assert ctl.state()["settings"]["fr"]["view"] == "Gain"


def test_a_preset_and_a_setup_kept_with_them_apply_without_them_and_say_so(ctl):
    ctl.new_project("Kept", {"dut": "none"})
    saved = ctl.store.presets()
    saved["fr"] = {"Old": {"made": "2026-12-01T10:00:00", "settings": dict(OLD_FR, smooth="12"), "limit": None}}
    ctl.store.save_presets(saved)
    r = ctl.apply_preset("fr", "Old")
    assert ctl.settings["fr"]["smooth"] == "12" and ctl.settings["fr"]["view"] == "Gain"
    assert {x.split(":")[0] for x in r["ignored"]} == {"fr." + k for k in ("view",) + GONE_KEYS}
    r = ctl.apply_setup({"format": "qa403-setup", "settings": {"fr": dict(OLD_FR, smooth="6")}})
    assert ctl.settings["fr"]["smooth"] == "6" and ctl.settings["fr"]["view"] == "Gain"
    assert {x.split(":")[0] for x in r["ignored"]} == {"fr." + k for k in ("view",) + GONE_KEYS}


def test_a_sequence_kept_with_them_still_runs_its_response_step(ctl, tmp_path):
    ctl.new_project("Kept", {"dut": "none"})
    rec = {"format": "timbrescope-recipe", "version": 1, "name": "An old response", "device": "",
           "steps": [{"name": "Response", "meas": "fr", "settings": {"fr": dict(OLD_FR, method="Chirp", len=65536)}}]}
    f = tmp_path / "old.json"
    f.write_text(json.dumps(rec), encoding="utf-8")
    got = ctl.import_recipe(str(f))
    assert got["steps"][0]["settings"]["fr"] == {"method": "Chirp", "len": 65536}       # imported, the taken-out ones not read
    assert ctl.check_recipe(rec) is not None


def test_a_run_kept_with_the_waterfall_reads_as_it_did_in_every_other_view(ctl):
    ctl.new_project("Kept", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.wait_job(ctl.run("fr")["id"], 120)
    got = ctl.results("fr")
    rid, res = got["runId"], got["results"]
    assert "csd" not in res["graph"] and "burst" not in res["graph"]
    f = ctl.session.path / "runs" / f"{rid}.json"
    rec = json.loads(f.read_text(encoding="utf-8"))
    rec["results"]["graph"]["csd"] = {"L": {"times": [0.0, 1.0], "f": [100.0, 1000.0], "db": [[0.0, 0.0], [-40.0, -40.0]], "windowMs": 8.0}}
    rec["results"]["graph"]["burst"] = {"L": {"periods": [0.0, 10.0], "f": [100.0, 1000.0], "db": [[0.0, 0.0], [-40.0, -40.0]]}}
    rec["settings"]["fr"].update(OLD_FR)
    rec["appVersion"] = "0.31.0"
    f.write_text(json.dumps(rec), encoding="utf-8")
    ctl.open_run(rid)
    shown = ctl.results("fr")
    assert shown["results"]["summary"] == res["summary"] and shown["results"]["graph"]["csd"]
    csv = ctl.run_csv(rid, analysis="measured")
    assert "waterfall" not in csv.lower() and "burst decay" not in csv.lower()
    from app import plots
    png = plots.render_png("fr", shown["results"], dict(ctl.settings, fr=dict(ctl.settings["fr"], view="Waterfall")))
    assert png[:4] == b"\x89PNG"                      # drawn in the default view, not refused


def kept_as_031(ctl, rid):
    """The run's record rewritten as 0.31.0 kept a log sweep: no spectrogram, no look settings, its Waterfall and Burst
    decay graphs and their settings, the Waterfall chosen."""
    f = ctl.session.path / "runs" / f"{rid}.json"
    rec = json.loads(f.read_text(encoding="utf-8"))
    rec["results"]["graph"].pop("spectrogram", None)
    rec["results"]["graph"]["csd"] = {"L": {"times": [0.0, 1.0], "f": [100.0, 1000.0], "db": [[0.0, 0.0], [-40.0, -40.0]], "windowMs": 8.0}}
    rec["results"]["graph"]["burst"] = {"L": {"periods": [0.0, 10.0], "f": [100.0, 1000.0], "db": [[0.0, 0.0], [-40.0, -40.0]]}}
    for g in ("thd", "gen", "noise", "fr"):
        for k in ("sgColours", "sgRange", "sgTop", "sgTopLevel", "sgAxes"):
            rec["settings"].get(g, {}).pop(k, None)
    rec["settings"]["fr"].pop("sgFrame", None)
    rec["settings"]["fr"].update(OLD_FR)
    rec["appVersion"] = "0.31.0"
    f.write_text(json.dumps(rec), encoding="utf-8")


def test_a_log_sweep_kept_by_0_31_0_analysed_again_is_the_same_as_kept_and_assumes_only_what_the_analysis_reads(ctl):
    from app import reanalyse as RA
    ctl.new_project("Kept", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.wait_job(ctl.run("fr")["id"], 120)
    rid = ctl.results("fr")["runId"]
    kept_as_031(ctl, rid)
    got = RA.for_app(ctl, rid, {"settings": None, "keep": False})
    # the look of four pages changes no analysis: none of it said to be assumed; the sweep's FFT size is, honestly
    assumed = [a["setting"] for a in got["assumed"]]
    assert "fr.sgFrame" in assumed and not [a for a in assumed if a.split(".")[-1] in ("sgColours", "sgRange", "sgTop", "sgTopLevel", "sgAxes")], assumed
    assert not [a for a in assumed if a.split(".")[-1] in GONE_KEYS], assumed
    # its graph gains the spectrogram and loses the two views taken out: still the same as kept, every figure
    assert got["sameAsKept"] is True, got.get("differences")
    # kept as a new run: the 0.32.0 record carries neither the removed view nor the removed settings
    kept = RA.for_app(ctl, rid, {"settings": None, "keep": True})
    new = ctl.run_record(kept["keptAs"])
    assert new["settings"]["fr"]["view"] != "Waterfall" and not set(GONE_KEYS) & set(new["settings"]["fr"])


def test_a_0_31_0_preset_naming_the_waterfall_applies_whole_but_for_the_view(ctl):
    """Its span fits only as a whole (2 kHz to 20 kHz over a sweep of 10 Hz to 1 kHz): the removed view taken out
    before the group is checked, the rest applied as one, the view on show left as it is, the removed entries listed."""
    ctl.new_project("Kept", {"dut": "none"})
    ctl.patch_settings({"fr": {"start": 10.0, "stop": 1000.0, "view": "Phase"}})
    saved = ctl.store.presets()
    saved["fr"] = {"Old": {"made": "2026-12-01T10:00:00", "settings": {"view": "Waterfall", "csdSpan": 5, "start": 2000.0, "stop": 20000.0},
                           "limit": None}}
    ctl.store.save_presets(saved)
    r = ctl.apply_preset("fr", "Old")
    assert ctl.settings["fr"]["start"] == 2000.0 and ctl.settings["fr"]["stop"] == 20000.0 and ctl.settings["fr"]["view"] == "Phase"
    assert {x.split(":")[0] for x in r["ignored"]} == {"fr.view", "fr.csdSpan"}
    r = ctl.apply_setup({"format": "qa403-setup", "settings": {"fr": {"view": "Burst decay", "smooth": "6"}}})
    assert ctl.settings["fr"]["view"] == "Phase" and ctl.settings["fr"]["smooth"] == "6"
    assert [x for x in r["ignored"] if x.startswith("fr.view")] and all("taken out" in x for x in r["ignored"] if x.startswith("fr.view"))


def test_a_record_without_its_limits_or_frequency_scale_still_says_they_were_assumed(ctl):
    """A view setting a figure, a check or a verdict reads (a limit, the frequency scale) is listed as assumed where an
    older record lacks it, as 0.31.0 listed it; one only shown (a spectrogram's look) is not."""
    from app import reanalyse as RA
    ctl.new_project("Kept", {"dut": "none"})
    ctl.patch_settings({"thd": {"fft": 16384, "xtalk": "Off"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.wait_job(ctl.run("thd")["id"], 120)
    rid = ctl.results("thd")["runId"]
    f = ctl.session.path / "runs" / f"{rid}.json"
    rec = json.loads(f.read_text(encoding="utf-8"))
    del rec["settings"]["limits"]
    del rec["settings"]["thd"]["fscale"]
    del rec["settings"]["thd"]["sgColours"]
    f.write_text(json.dumps(rec), encoding="utf-8")
    assumed = {a["setting"] for a in RA.for_app(ctl, rid, {"settings": None, "keep": False})["assumed"]}
    assert "thd.fscale" in assumed and "limits.on" in assumed and "limits.thd" in assumed, sorted(assumed)
    assert "thd.sgColours" not in assumed
