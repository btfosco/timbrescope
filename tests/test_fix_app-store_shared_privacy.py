"""An archive made to be passed on (selected runs, or a whole project) carries no path on this computer to the
Generator's file and not the name this computer's user signs in under, which a Continue that named no one is recorded
by: the file is left out of the settings where it is such a path [design 12.2], and the home folder and the login are
put out of the text, as a diagnostics bundle does (the program's own rule). The recording and its record still
analyse as they did. The files kept in the project are never altered.

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder; the login is a
stand-in the test sets."""
import getpass
import io
import json
import struct
import zipfile

import numpy as np
import pytest

from app import engine as E
from app.controller import Controller
from app.store import Store

LOGIN = "zqlogin"
DIR = "SENTINELFOLDER"


def _wav(p):
    t = np.arange(48000) / 48000
    x = 0.3 * np.sin(2 * np.pi * 1000 * t)
    data = np.stack([x, x], 1).astype("<f4").tobytes()
    p.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt "
                  + struct.pack("<IHHIIHH", 16, 3, 2, 48000, 48000 * 8, 8, 32) + b"data" + struct.pack("<I", len(data)) + data)


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    monkeypatch.setattr(getpass, "getuser", lambda: LOGIN)
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Shared", {"dut": "device"})
    c.patch_settings({"analyzer": {"settle": 0.1, "rate": 48000}, "noise": {"fft": 8192, "range": 0},
                      "thd": {"fft": 8192, "level": -6.0, "range": 6, "xtalk": "Off"}})
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    yield c
    c.shutdown()


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def _entries(zp):
    out = {}
    with zipfile.ZipFile(zp) as z:
        for n in z.namelist():
            b = z.read(n)
            if n.endswith(".npz"):
                with np.load(io.BytesIO(b), allow_pickle=False) as a:
                    out[n] = (str(a["__meta__"]), {k: a[k] for k in a.files if k != "__meta__"})
            else:
                out[n] = (b.decode("utf-8", "replace"), None)
    return out


def test_archives_to_pass_on_carry_no_local_path_or_login(ctl, tmp_path):
    folder = tmp_path / DIR
    folder.mkdir()
    _wav(folder / "take.wav")
    ctl.patch_settings({"gen": {"signal": "File", "file": str(folder / "take.wav")}})
    _confirm(ctl)
    j = ctl.run("gen")
    assert ctl.wait_job(j["id"], 60)["state"] == "done"
    rid = ctl.job_info(j["id"])["runIds"][0]
    # a recipe that stops for the bench, continued by no one named: recorded as this computer's user
    rec = ctl.save_recipe({"name": "Into 4", "session": {"dut": "device"}, "steps": [
        {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
        {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": {"wave": "Sine", "fft": 8192}}, "limit": False}]})["id"]
    ctl.patch_settings({"gen": {"signal": "Sine"}})
    _confirm(ctl)
    job = ctl.run_recipe(rec, show=False)
    for _ in range(10):
        st = ctl.wait_job(job["id"], 60)
        if st["state"] != "waiting":
            break
        ctl.continue_job(job["id"])
    assert any(LOGIN in (e.get("text") or "") for e in ctl.log()), "the Continue was not recorded under the login"
    ctl.patch_settings({"gen": {"signal": "File", "file": str(folder / "take.wav")}})
    kept = (ctl.session.path / "runs" / f"{rid}.json").read_text(encoding="utf-8")
    (tmp_path / "out").mkdir()
    ctl.export_runs([rid], str(tmp_path / "out" / "picked.zip"))
    ctl.export_project(str(tmp_path / "out" / "whole.zip"))
    for zp in (tmp_path / "out" / "picked.zip", tmp_path / "out" / "whole.zip"):
        for name, (text, _) in _entries(zp).items():
            assert DIR not in text, f"{zp.name}: {name} carries the path to the Generator's file"
            assert LOGIN not in text, f"{zp.name}: {name} carries this computer's login"
    # the project's own files are as they were
    assert DIR in kept
    # what goes out still analyses as kept
    got = _entries(tmp_path / "out" / "picked.zip")
    record = json.loads(got[f"runs/{rid}.json"][0])
    assert record["settings"]["gen"]["signal"] == "File" and "file" not in record["settings"]["gen"]
    raw = ctl.session.raw(rid)
    arrays = got[f"runs/{rid}.npz"][1]
    for k, a in raw.arrays.items():
        assert np.array_equal(arrays[k], a), k
    again = E.ANALYSE["gen"](raw, record["settings"])
    assert again.get("summary") == ctl.run_record(rid)["results"].get("summary")
