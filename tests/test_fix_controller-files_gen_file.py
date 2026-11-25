"""The Generator's file as a path on this computer stays here [design 12.2]: a recipe written out to share leaves it out
of its File step, and where the recipe is run the step plays the file chosen on the Generator page. A step on the app's
defaults ("base": "defaults") puts its page back to them first, but never the file chosen here, or no exported File
step could play anything. A file named under another account's home ("~name/...") or by a Windows share path
("\\\\server\\share\\...") is such a path too, and a setup holding one is still written out, without it.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder; the
WAVE file is one the test writes there."""
import json
import struct

import numpy as np
import pytest

from app import recipes as RC
from app.controller import Controller
from app.store import Store


def _wav(p):
    t = np.arange(48000) / 48000
    x = 0.3 * np.sin(2 * np.pi * 1000 * t)
    data = np.stack([x, x], 1).astype("<f4").tobytes()
    p.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt "
                  + struct.pack("<IHHIIHH", 16, 3, 2, 48000, 48000 * 8, 8, 32) + b"data" + struct.pack("<I", len(data)) + data)


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Shared", {"dut": "device"})
    c.patch_settings({"analyzer": {"settle": 0.1, "rate": 48000}})
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    yield c
    c.shutdown()


def test_the_defaults_a_step_puts_back_keep_the_file_chosen_here():
    assert "file" not in RC.defaults_patch("gen")["gen"]
    assert "signal" in RC.defaults_patch("gen")["gen"]


def test_an_exported_file_step_on_the_defaults_plays_the_file_chosen_on_the_generator_page(ctl, tmp_path):
    take = tmp_path / "take.wav"
    _wav(take)
    mine = ctl.save_recipe({"name": "Plays a take", "session": {"dut": "device"}, "steps": [
        {"meas": "gen", "name": "The take", "base": "defaults", "limit": False,
         "settings": {"gen": {"signal": "File", "file": "/elsewhere/theirs.wav", "level": -20.0}}}]})["id"]
    out = ctl.export_recipe(mine, str(tmp_path / "shared.json"))
    assert "theirs.wav" not in open(out["path"], encoding="utf-8").read()
    rid = ctl.import_recipe(out["path"], if_exists="rename")["id"]
    ctl.patch_settings({"gen": {"signal": "File", "file": str(take)}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    job = ctl.run_recipe(rid, show=False)
    for _ in range(10):
        st = ctl.wait_job(job["id"], 60)
        if st["state"] != "waiting":
            break
        ctl.continue_job(job["id"])
    assert st["state"] == "done", st
    run = ctl.session.run_record(st["runIds"][-1])
    assert run["settings"]["gen"]["file"] == str(take)


@pytest.mark.parametrize("path", ["~zqnoaccount4471/take.wav", "\\\\server\\share\\take.wav"])
def test_a_path_under_another_home_or_on_a_share_is_left_out(ctl, tmp_path, path):
    ctl.patch_settings({"gen": {"file": path}})
    assert "file" not in ctl.setup()["settings"]["gen"]
    out = ctl.export_setup(str(tmp_path / "shared"))
    assert "take.wav" not in open(out["path"], encoding="utf-8").read()
    assert json.loads(open(out["path"], encoding="utf-8").read())["settings"]["gen"]
