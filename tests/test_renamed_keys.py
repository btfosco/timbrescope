"""A key renamed since an earlier version (settings.RENAMED_KEYS: dac.readS became dac.acquisitionS in 0.23.0) is read in
from every kind of file an earlier version wrote, and taken from a script that still sends it: a project's settings, a
recipe file, a run's record (its file never rewritten for it), a test-file manifest, and the API's settings change,
whose reply says what it took. Nothing written today carries the old key."""
from __future__ import annotations

import json

import numpy as np

from app import recipes as RC
from app import settings as ST
from app.controller import Controller
from app.engine import Raw
from app.store import Store


def test_the_schema_has_the_new_key_only():
    assert "acquisitionS" in ST.SCHEMA["dac"] and "readS" not in ST.SCHEMA["dac"]
    assert ST.RENAMED_KEYS == {("dac", "readS"): "acquisitionS"}
    notes = []
    got = ST.renamed_keys({"dac": {"readS": 2.0, "seed": 3}, "thd": {"fft": 8192}}, notes)
    assert got == {"dac": {"acquisitionS": 2.0, "seed": 3}, "thd": {"fft": 8192}} and len(notes) == 1
    both = ST.renamed_keys({"dac": {"readS": 2.0, "acquisitionS": 3.0}})
    assert both == {"dac": {"acquisitionS": 3.0}}             # the new key wins where both are given
    plain = {"dac": {"acquisitionS": 1.0}}
    assert ST.renamed_keys(plain) is plain


def test_a_project_saved_with_the_old_key_opens_with_its_value():
    saved = {"dac": {"readS": 3.5, "seed": 7}}
    s = Controller._merge_defaults(saved)
    assert s["dac"]["acquisitionS"] == 3.5 and s["dac"]["seed"] == 7 and "readS" not in s["dac"]
    assert saved == {"dac": {"readS": 3.5, "seed": 7}}        # what was read is not altered


def test_a_recipe_file_with_the_old_key_is_read_as_the_new():
    recipe = {"name": "Old DAC sequence", "steps": [{"meas": "dac", "settings": {"dac": {"readS": 2.5}}}]}
    out = RC.check(json.loads(json.dumps(recipe)))
    assert out["steps"][0]["settings"]["dac"] == {"acquisitionS": 2.5}


def test_a_run_record_with_the_old_key_reads_as_the_new_and_its_file_stays_as_written(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Old DAC", ST.defaults())
    old = ST.defaults()
    old["dac"].pop("acquisitionS")
    old["dac"]["readS"] = 4.0
    raw = Raw("dac", 48000, {"L": np.zeros((1, 8), np.float32)}, {})
    info = s.add_run("dac", old, raw, {"summary": ""}, None)
    f = s.path / "runs" / f"{info['id']}.json"
    assert json.loads(f.read_text(encoding="utf-8"))["settings"]["dac"]["readS"] == 4.0
    rec = s.run_record(info["id"])
    assert rec["settings"]["dac"]["acquisitionS"] == 4.0 and "readS" not in rec["settings"]["dac"]
    s.update_run(info["id"], note="a note")                    # a change to the record keeps what it holds as it was
    kept = json.loads(f.read_text(encoding="utf-8"))
    assert kept["settings"]["dac"]["readS"] == 4.0 and "acquisitionS" not in kept["settings"]["dac"] and kept["note"] == "a note"
    # the changed-settings comparison reads the old run under today's key: nothing reported changed for it
    now = ST.defaults()
    now["dac"]["acquisitionS"] = 4.0
    assert not any(it["key"] in ("readS", "acquisitionS") for k in ("run", "applied") for it in ST.changes("dac", now, kept["settings"])[k])


def test_a_test_file_manifest_with_the_old_key_is_read_and_a_new_one_has_the_new_key():
    from dac.files.manifest import Manifest
    m = Manifest.from_json({"version": 1, "made": "", "header": {}, "readS": 1.4, "files": []})
    assert m.files == []
    out = m.to_json()
    assert out["readS"] == 1.4 and "acquisitionS" not in out       # (the files' design length: not the setting, its name kept)
    from dac import run as RUN
    from dac import thresholds as T
    assert T.READ_S_DEFAULT == T.ACQUISITION_S_DEFAULT and RUN.READ_S_MOST == RUN.ACQUISITION_S_MOST


def test_a_script_sending_the_old_key_is_answered_with_the_new_and_a_note(tmp_path):
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Converter", {"dut": "none"})
        got = ctl.patch_settings({"dac": {"readS": 2.0}})
        assert got["settings"]["dac"]["acquisitionS"] == 2.0 and "readS" not in got["settings"]["dac"]
        assert got["notes"] and "dac.acquisitionS" in got["notes"][0]
        plain = ctl.patch_settings({"dac": {"acquisitionS": 1.5}})
        assert plain["settings"]["dac"]["acquisitionS"] == 1.5 and "notes" not in plain
    finally:
        ctl.shutdown()


def test_both_keys_given_the_new_one_is_used_and_the_note_says_the_old_was_not():
    notes = []
    assert ST.renamed_keys({"dac": {"readS": 2.0, "acquisitionS": 3.0}}, notes) == {"dac": {"acquisitionS": 3.0}}
    assert "dac.acquisitionS was used and dac.readS was not" in notes[0] and "taken as" not in notes[0]


def _ctl(tmp_path):
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    ctl.new_project("Converter", {"dut": "none"})
    return ctl


def test_an_old_preset_applies_its_acquisition_and_lists_with_the_new_key(tmp_path):
    ctl = _ctl(tmp_path)
    try:
        ctl.store.save_presets({"dac": {"Long": {"made": "", "settings": {"readS": 4.0, "seed": 9}, "limit": None}}})
        listed = ctl.presets("dac")[0]["settings"]
        assert listed == {"acquisitionS": 4.0, "seed": 9}
        got = ctl.apply_preset("dac", "Long")
        assert ctl.settings["dac"]["acquisitionS"] == 4.0 and "dac.readS" not in str(got.get("ignored"))
        # a sequence step's preset is read from the same place (Controller's step checks and runs use store.presets())
        assert ctl.store.presets()["dac"]["Long"]["settings"]["acquisitionS"] == 4.0
        raw = json.loads(json.dumps(ctl.store._read("presets")))
        assert raw["dac"]["Long"]["settings"] == {"readS": 4.0, "seed": 9}      # the file as it was written
    finally:
        ctl.shutdown()


def test_an_old_setup_file_or_template_applies_its_acquisition(tmp_path):
    ctl = _ctl(tmp_path)
    try:
        got = ctl.apply_setup({"format": "qa403-setup", "settings": {"dac": {"readS": 5.0}}})
        assert ctl.settings["dac"]["acquisitionS"] == 5.0 and "dac.readS" not in got.get("ignored", [])
    finally:
        ctl.shutdown()


def test_an_old_script_puts_back_a_default_and_reverts_one_setting_by_the_old_key(tmp_path):
    ctl = _ctl(tmp_path)
    try:
        ctl.patch_settings({"dac": {"acquisitionS": 3.0}})
        ctl.set_defaults(["dac.readS"])
        assert ctl.settings["dac"]["acquisitionS"] == ST.SCHEMA["dac"]["acquisitionS"].default
        from app.controller import ApiError
        try:                                                    # no run on show: refused for that, never for the key
            ctl.revert("dac", "", "dac", "readS")
        except ApiError as e:
            assert "is not a setting" not in str(e) and "run is shown" in str(e), e
    finally:
        ctl.shutdown()


def test_an_old_capture_recalculated_on_its_own_keeps_its_acquisition():
    from app import reanalyse as RA
    rec = {"appVersion": "0.22.0", "settings": {"dac": {"readS": 6.0}}}
    s, assumed = RA.own_settings(rec)
    assert s["dac"]["acquisitionS"] == 6.0 and not any("acquisitionS" in a["setting"] for a in assumed)


def test_an_old_key_in_a_recalculation_override_is_refused_as_a_capture_setting_not_as_unknown():
    from app import reanalyse as RA
    why = RA.change_refusal("dac", "readS")
    assert why is not None and why.code == "capture_setting", why
    assert RA.change_refusal("dac", "noSuchKey").code == "no_such_setting"


def test_a_draft_that_is_not_sound_is_checked_under_today_s_keys(tmp_path):
    ctl = _ctl(tmp_path)
    draft = {"name": "Odd", "steps": [{"meas": "dac", "settings": {"dac": {"readS": 2.5}}}, {"meas": "nope"}]}   # (not sound)
    out = ctl.check_recipe(draft)
    assert out["problem"] is not None
    got = [(c["key"], c["value"]) for c in out["changes"]["fromDefaults"]]
    assert ("acquisitionS", 2.5) in got and not any(k == "readS" for k, _ in got), got


def test_the_file_route_s_own_device_is_not_said_twice_and_a_real_device_keeps_its_name():
    from app import readings as RD
    assert RD._dac_source_words({"dac": {"route": "Test files", "device": {"name": "Test files"}}}) == "File playback"
    assert RD._dac_source_words({"dac": {"route": "Audio device", "device": {"name": "Test files"}}}) == "Audio device, Test files"
