"""A table of unit labels whose labels are not of the program's own form (a serial kept as its own label, or any other
string) is never taken as the table: an export would otherwise carry the serial as the unit's label while saying the
serial is not in it [design F10 step 1, 5]. Such a table goes the way of any other that can't be read: set aside, and a
new one started. The label's form (LABEL_PREFIX and LABEL_LENGTH characters of LABEL_ALPHABET) is the program's own.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import json
import re
import time
from pathlib import Path

import pytest

from app import export as XP
from app.controller import Controller
from app.store import Store

SERIAL = "FAKE_0001"                          # the simulated analyzer's
FORM = re.compile(re.escape(XP.LABEL_PREFIX) + "[" + XP.LABEL_ALPHABET + "]{" + str(XP.LABEL_LENGTH) + "}")


def finish(c, job, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j
        time.sleep(0.01)
    raise AssertionError(f"job never finished: {c.job_info(job['id'])}")


@pytest.mark.parametrize("bad", [
    {"QA403-00123": "QA403-00123"},                       # the serial kept as its own label
    {"QA403-00123": ""},
    {"QA403-00123": "U-ABC"},                             # too short
    {"QA403-00123": "U-ABCDEFGHJ"},                       # too long
    {"QA403-00123": "U-ABCDEFG0"},                        # 0 is not in the alphabet
    {"QA403-00123": "u-abcdefgh"},
    {"QA403-00123": "X-ABCDEFGH"},
    {"QA403-00123": "U-ABCDEFGH", "U-ABCDEFGH": "U-JKLMNPQR"},   # a label that is another unit's serial
])
def test_a_table_whose_labels_are_not_the_program_s_is_set_aside_and_never_gives_them(tmp_path, bad):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    raw = json.dumps({"labels": bad}).encode()
    (cfg / XP.UNITS_FILE).write_bytes(raw)
    said = []
    got = XP.unit_label(Store(tmp_path / "p", config_dir=cfg), "QA403-00123", said)
    assert FORM.fullmatch(got) and got not in bad.values() and got not in bad
    assert (cfg / (XP.UNREADABLE_STEM + ".json")).read_bytes() == raw          # set aside as it was, never lost
    assert json.loads((cfg / XP.UNITS_FILE).read_text())["labels"] == {"QA403-00123": got}
    assert len(said) == 1 and XP.UNITS_FILE in said[0]


def test_a_table_of_the_program_s_own_labels_is_kept_as_it_is(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    table = {"QA403-00123": "U-ABCDEFGH", "QA403-00124": "U-23456789"}
    (cfg / XP.UNITS_FILE).write_text(json.dumps({"labels": table}))
    said = []
    assert XP.unit_label(Store(tmp_path / "p", config_dir=cfg), "QA403-00123", said) == "U-ABCDEFGH"
    assert said == [] and not (cfg / (XP.UNREADABLE_STEM + ".json")).exists()


def test_a_serial_kept_as_its_own_label_never_reaches_an_anonymous_export(tmp_path):
    cfg = tmp_path / "config"
    c = Controller(Store(tmp_path / "projects", config_dir=cfg), demo=True, fake_realtime=False)
    try:
        c.new_project("Export")
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0, "snr": "Measured"}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        rid = finish(c, c.run("thd"))["runIds"][0]
        (cfg / XP.UNITS_FILE).write_text(json.dumps({"labels": {SERIAL: SERIAL}}))
        out = c.export_run_audio(rid, path=str(tmp_path / "out" / "a.wav"))
        wav, text = Path(out["path"]).read_bytes(), Path(out["notesPath"]).read_text(encoding="utf-8")
        assert out["serialIncluded"] is False
        assert SERIAL.encode() not in wav and SERIAL not in text and out["unitLabel"] != SERIAL
        assert FORM.fullmatch(XP.parse_notes(text)[XP.K_UNIT])
        mem, info = c.run_audio(rid)
        assert SERIAL.encode() not in mem and info["unitLabel"] == out["unitLabel"]
    finally:
        c.shutdown()
