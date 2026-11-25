"""What is passed on carries no identity and stays readable (docs/api.md, the diagnostics bundle and the project
export; the program's own rule, as for an export [design F10 step 1, 5]: no user name or file path, and the serial only
when asked; [design 12.2] for what a shared copy leaves out):

- the bundle carries the app's log lines of the project open, told apart by the project itself, not by its name: a
  project of the same name elsewhere is another project;
- no file path outside the home folder either (the home folder shows as ~);
- no serial of an analyzer the program has seen, with that unit connected or not;
- the name this computer's user signs in under is put out only where the program records it (a Continue that named
  no one): a JSON key, a setting or a result is never rewritten, on any computer, whatever its sign-in name.

Demo mode only: a Controller over the simulated analyzer, in a home folder of the test's own (HOME and the sign-in
name set for the test), nothing played."""
import getpass
import json
import time
import zipfile

import pytest

import dac.native as N
from app import engine as E
from app import export as XP
from app.controller import Controller
from app.store import Store

LOGIN = "zq8sentinellogin"
OLD_SERIAL = "QA4OLDUNIT0042"


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "Users" / LOGIN
    h.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    for k in ("USER", "LOGNAME", "LNAME", "USERNAME"):
        monkeypatch.setenv(k, LOGIN)
    return h


def _ctl(home):
    c = Controller(Store(home / "projects", config_dir=home / ".config-test"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    return c


def _members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}


def _continue_unnamed(c, monkeypatch):
    """A prompt Continued with no name: recorded under this computer's sign-in name."""
    def acquire(ctx):
        ctx.pause("Turn the knob, then Continue", {"measurement": "noise", "step": "test"})
        raise E.MeasureError("stopped here by the test")
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test, at the bench")
    job = c.run("noise")
    end = time.monotonic() + 30
    while c.job_info(job["id"])["state"] != "waiting":
        assert time.monotonic() < end
        time.sleep(0.01)
    c.continue_job(job["id"], by=None)
    while c.job_info(job["id"])["state"] in ("running", "waiting"):
        assert time.monotonic() < end
        time.sleep(0.01)


def test_a_project_of_the_same_name_elsewhere_is_another_project(home):
    c = _ctl(home)
    try:
        c.connect()
        c.new_project("Mine", location=str(home / "a" / "Mine.qa403"))
        with c.lock:
            c._log("note", "OTHERPROJECTMARKER happened here")
        c.new_project("Mine", location=str(home / "b" / "Mine.qa403"))
        with c.lock:
            c._log("note", "MINEMARKER happened here")
        files = _members(c.diagnostics_bundle()["path"])
    finally:
        c.shutdown()
    assert "MINEMARKER" in files["events.log"]
    assert "OTHERPROJECTMARKER" not in files["events.log"]


def test_no_path_outside_the_home_folder(home, tmp_path):
    c = _ctl(home)
    elsewhere = tmp_path / "Volumes" / "SENTINELDISK" / "bench work" / "Far.qa403"
    try:
        c.connect()
        c.new_project("Far", location=str(elsewhere))
        with c.lock:
            c._log("note", "Copied to /Volumes/SENTINELDISK2/backup/far.zip and /private/var/SENTINELTMP/x")
        files = _members(c.diagnostics_bundle({"recent": {"1": {"path": "/api/v1/projects/open",
                                                                 "body": {"path": str(elsewhere)}}}})["path"])
    finally:
        c.shutdown()
    every = "\n".join(files.values())
    for w in ("SENTINELDISK", "SENTINELTMP", str(tmp_path)):
        assert w not in every, (w, [n for n, t in files.items() if w in t])
    assert "/api/v1/projects/open" in every                    # an API route is no file path


def test_no_serial_of_a_unit_seen_before_with_none_connected(home):
    c = _ctl(home)
    try:
        XP.unit_label(c.store, OLD_SERIAL)                     # seen before: it has a label on this computer
        c.new_project("Units")
        with c.lock:                                           # as the program says a real unit's connection
            c._log("analyzer", f"Connected: QA403 {OLD_SERIAL} at 48 kHz")
        files = _members(c.diagnostics_bundle()["path"])
    finally:
        c.shutdown()
    assert c.qa is None or not c.qa.connected
    found = [n for n, t in files.items() if OLD_SERIAL in t]
    assert found == [], found


@pytest.mark.parametrize("login", ["dac", "gen", "true"])
def test_a_sign_in_name_that_is_a_word_of_the_program_rewrites_no_key_or_setting(home, monkeypatch, login):
    monkeypatch.setattr(getpass, "getuser", lambda: login)
    c = _ctl(home)
    try:
        c.connect()
        c.new_project("Words")
        _continue_unnamed(c, monkeypatch)
        with c.lock:
            status = json.loads(json.dumps({k: v for k, v in c.status().items() if k != "unitLabel"}, default=str))
            settings = json.loads(json.dumps(c.settings, default=str))
            project = json.loads(json.dumps(c.session.data, default=str))
        files = _members(c.diagnostics_bundle()["path"])
    finally:
        c.shutdown()
    got = {n: json.loads(t) for n, t in files.items() if n.endswith(".json")}     # every JSON member still JSON
    assert set(got["status.json"]) == set(status)
    assert got["settings.json"] == settings
    assert set(got["project.json"]) == set(project)
    assert got["project.json"]["settings"] == project["settings"]
    cont = [e for e in got["project.json"]["log"] if str(e.get("text", "")).startswith("Continued by ")]
    assert cont and all(login not in e["text"].split(" (")[0] and e.get("by") != login for e in cont), cont


@pytest.mark.parametrize("login", ["dac", "gen"])
def test_an_archive_keeps_its_keys_and_settings_whatever_the_sign_in_name(home, monkeypatch, tmp_path, login):
    monkeypatch.setattr(getpass, "getuser", lambda: login)
    c = _ctl(home)
    try:
        c.connect()
        c.new_project("Archive")
        c.patch_settings({"thd": {"fft": 8192, "avg": 1, "level": -6.0}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test, at the bench")
        j = c.run("thd")
        assert c.wait_job(j["id"], 60)["state"] == "done"
        rid = c.job_info(j["id"])["runIds"][0]
        _continue_unnamed(c, monkeypatch)
        kept_run = json.loads((c.session.path / "runs" / f"{rid}.json").read_text(encoding="utf-8"))
        kept_project = json.loads((c.session.path / "project.json").read_text(encoding="utf-8"))
        out = tmp_path / "out"
        out.mkdir()
        c.export_project(str(out / "whole.zip"))
        files = _members(out / "whole.zip")
        run = json.loads(next(t for n, t in files.items() if n.endswith(f"runs/{rid}.json")))
        project = json.loads(next(t for n, t in files.items() if n.endswith("project.json")))
        assert run["settings"] == kept_run["settings"]
        assert run["results"] == kept_run["results"]
        assert set(run) == set(kept_run)
        assert project["settings"] == kept_project["settings"] and set(project) == set(kept_project)
        again = E.ANALYSE["thd"](c.session.raw(rid), run["settings"])
        assert again.get("summary") == kept_run["results"].get("summary")
        cont = [e for e in project["log"] if str(e.get("text", "")).startswith("Continued by ")]
        assert cont and all(e["text"].startswith("Continued by (this computer's user)") for e in cont), cont
    finally:
        c.shutdown()
