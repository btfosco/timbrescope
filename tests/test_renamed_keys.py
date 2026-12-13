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
    recipe = {"name": "Old DAC recipe", "steps": [{"meas": "dac", "settings": {"dac": {"readS": 2.5}}}]}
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
    assert "acquisitionS" in out and "readS" not in out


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
