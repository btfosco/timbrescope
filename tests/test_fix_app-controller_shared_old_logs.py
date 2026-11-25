"""A whole project's archive, made to be passed on, carries the project's older logs (log.old.jsonl and the ones before
it, written once the project file's log grows past what it keeps) as it carries the project file's: the home folder put
as ~, and the name this computer's user signs in under put out where the program records it (a Continue that named no
one, and a recipe hookup confirmed by that Continue), however short that name, wherever in the logs its lines fell. No
key is ever rewritten (the program's own rule). The files kept in the project are never altered.

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder, made the home folder for
the test; the login is a one-letter stand-in the test sets."""
import getpass
import json
import zipfile

import pytest

from app import store as STORE
from app.controller import Controller
from app.store import Store

LOGIN = "q"


@pytest.fixture
def home_ctl(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(getpass, "getuser", lambda: LOGIN)
    monkeypatch.setattr(STORE, "LOG_KEEP", 12)          # the log turned over within the test
    c = Controller(Store(home / "projects", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Shared", {"dut": "device"})
    c.patch_settings({"analyzer": {"settle": 0.1, "rate": 48000}, "noise": {"fft": 8192, "range": 0},
                      "thd": {"fft": 8192, "level": -6.0, "range": 6, "xtalk": "Off"}})
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    yield c, home
    c.shutdown()


def _continue_a_recipe(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    rec = c.save_recipe({"name": "Into 4", "session": {"dut": "device"}, "steps": [
        {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
        {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": {"wave": "Sine", "fft": 8192}}, "limit": False}]})["id"]
    job = c.run_recipe(rec, show=False)
    for _ in range(10):
        st = c.wait_job(job["id"], 60)
        if st["state"] != "waiting":
            break
        c.continue_job(job["id"])                      # names no one: recorded as this computer's user


def _old_logs(sess):
    return sorted(p for p in sess.path.glob("log.old*.jsonl"))


def _logged(texts):
    """Where the program records the login: the Continue's own words and a hookup line confirmed by it."""
    return [t for t in texts if f"Continued by {LOGIN} (this computer's user" in t or f"confirmed by Continue ({LOGIN})" in t]


def test_the_older_logs_go_out_without_the_home_folder_or_the_login(home_ctl, tmp_path):
    c, home = home_ctl
    _continue_a_recipe(c)
    with c.lock:
        for k in range(30):                            # lines naming the home folder, turned over into the older logs
            c._log("project", f"Exported to {home}/exports/take {k}.zip")
        c.session.flush()
    sess = c.session
    olds = _old_logs(sess)
    assert olds, "the log never turned over"
    kept = {p.name: p.read_bytes() for p in olds}
    texts = [json.loads(ln).get("text") or "" for p in olds for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert _logged(texts), "the Continue's lines did not reach the older logs"
    assert any(str(home) in t for t in texts)
    out = c.export_project(str(tmp_path / "whole.zip"))["path"]
    with zipfile.ZipFile(out) as z:
        members = {n: z.read(n).decode("utf-8") for n in z.namelist() if not n.endswith(".npz")}
    old_members = [n for n in members if "/log.old" in n]
    assert sorted(n.rsplit("/", 1)[-1] for n in old_members) == sorted(kept)
    for n, text in members.items():
        assert str(home) not in text, f"{n} carries the home folder"
        lines = [text] if not n.endswith(".jsonl") else [json.loads(ln).get("text") or "" for ln in text.splitlines() if ln.strip()]
        assert not _logged(lines), f"{n} carries this computer's login"
        if n.endswith(".jsonl"):
            for ln in text.splitlines():
                e = json.loads(ln)
                if "Continued by" in (e.get("text") or ""):
                    assert e.get("by") != LOGIN, f"{n}: a Continue's `by` is the login"
    said = [json.loads(ln)["text"] for n in old_members for ln in members[n].splitlines() if ln.strip()]
    assert any("Continued by (this computer's user) (this computer's user:" in t for t in said), said
    assert any("~/exports/take 0.zip" in t for t in said), said
    # the project's own files are as they were (the export's own line may since have been added to them)
    now = {p.name: p.read_bytes() for p in _old_logs(sess)}
    assert all(now[n].startswith(b) for n, b in kept.items())


def test_a_hookup_line_whose_continue_went_to_an_older_log_goes_out_without_the_login(home_ctl, tmp_path):
    """The Continue's own line turned over into log.old.jsonl, the hookup line it confirmed still in the project file:
    the login is put out of both."""
    c, home = home_ctl
    with c.lock:
        c._log("job", f"Continued by {LOGIN} (this computer's user: the Continue named no one, and the Project page names "
                      "no operator): Connect the 4 Ω load. Then Continue.", by=LOGIN)
        for k in range(STORE.LOG_KEEP):                # the Continue's line turned over into the older log
            c._log("project", f"Line {k}")
        c._log("hookup", f"Load changed to 4 Ω during Into 4: confirmed by Continue ({LOGIN})")
        c.session.flush()
    sess = c.session
    in_file = json.loads((sess.path / sess.file).read_text(encoding="utf-8"))["log"]
    assert not any("Continued by" in e["text"] for e in in_file)
    assert any(f"confirmed by Continue ({LOGIN})" in e["text"] for e in in_file)
    out = c.export_project(str(tmp_path / "whole.zip"))["path"]
    with zipfile.ZipFile(out) as z:
        members = {n: z.read(n).decode("utf-8") for n in z.namelist() if not n.endswith(".npz")}
    for n, text in members.items():
        lines = [text] if not n.endswith(".jsonl") else [json.loads(ln).get("text") or "" for ln in text.splitlines() if ln.strip()]
        assert not _logged(lines), f"{n} carries this computer's login"
    index = json.loads(next(t for n, t in members.items() if n.endswith("/" + sess.file)))
    assert any("confirmed by Continue ((this computer's user))" in e["text"] for e in index["log"]), index["log"]
    assert set(index) == set(json.loads((sess.path / sess.file).read_text(encoding="utf-8")))   # no key rewritten
