"""The diagnostics bundle puts out the name this computer's user signs in under exactly where the program records it
(docs/api.md, the diagnostics bundle: a Continue that named no one, its words, its `by`, and a recipe's hookup
confirmed by that Continue; [design 12.2] for what a shared copy leaves out), and nowhere else:

- a setting the person wrote is never rewritten, whatever words it holds;
- in events.log, a line's `by` is put out only on the Continue's own line, not on another event's line that names the
  same word;
- a name whose Continue line went to the project's older log (log.old.jsonl) is put out of the lines that record it
  in the project file too.

Demo mode only: a Controller over the simulated analyzer, in a home folder of the test's own (HOME and the sign-in
name set for the test), nothing played."""
import getpass
import json
import time
import zipfile

import pytest

import dac.native as N
from app import engine as E
from app.controller import Controller
from app.store import Store


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _home(tmp_path, monkeypatch, login):
    h = tmp_path / "Users" / "someone"
    h.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setattr(getpass, "getuser", lambda: login)
    c = Controller(Store(h / "projects", config_dir=h / ".config-test"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    return c


def _members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}


def _continue_unnamed(c, monkeypatch, prompt="Turn the knob, then Continue"):
    def acquire(ctx):
        ctx.pause(prompt, {"measurement": "noise", "step": "test"})
        raise E.MeasureError("stopped here by the test")
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    job = c.run("noise")
    end = time.monotonic() + 30
    while c.job_info(job["id"])["state"] != "waiting":
        assert time.monotonic() < end
        time.sleep(0.01)
    c.continue_job(job["id"], by=None)
    while c.job_info(job["id"])["state"] in ("running", "waiting"):
        assert time.monotonic() < end
        time.sleep(0.01)


def test_a_setting_the_person_wrote_is_never_rewritten(tmp_path, monkeypatch):
    c = _home(tmp_path, monkeypatch, "dac")
    notes = "Bias set by hand, confirmed by Continue (dac) on the bench sheet"
    try:
        c.connect()
        c.new_project("Notes")
        c.patch_settings({"session": {"notes": notes}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test, at the bench")
        _continue_unnamed(c, monkeypatch)
        files = _members(c.diagnostics_bundle()["path"])
    finally:
        c.shutdown()
    assert json.loads(files["settings.json"])["session"]["notes"] == notes
    assert json.loads(files["project.json"])["settings"]["session"]["notes"] == notes


def test_another_event_s_by_in_events_log_is_kept(tmp_path, monkeypatch):
    c = _home(tmp_path, monkeypatch, "dac")
    try:
        c.connect()
        c.new_project("Events")
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="dac")       # a person who signs as dac
        _continue_unnamed(c, monkeypatch)
        _continue_unnamed(c, monkeypatch, "Turn the knob,\nthen Continue")       # its entry runs onto a second line
        files = _members(c.diagnostics_bundle()["path"])
    finally:
        c.shutdown()
    lines = files["events.log"].splitlines()
    hookup = [ln for ln in lines if "Hookup confirmed by dac:" in ln]
    assert hookup and all('"by": "dac"' in ln for ln in hookup), hookup
    cont = [ln for ln in lines if "Continued by " in ln]
    assert len(cont) == 2 and all('"by": "dac"' not in ln for ln in cont), cont
    run_on = lines[lines.index(cont[1]) + 1]                                  # the second Continue's entry, run on
    assert run_on.startswith("then Continue")
    assert '"by": "(this computer\'s user)"' in run_on, run_on


def test_a_name_whose_continue_went_to_the_older_log_is_put_out_of_the_project_file(tmp_path, monkeypatch):
    login = "zq8sentinellogin"
    c = _home(tmp_path, monkeypatch, login)
    try:
        c.new_project("Rolled")
        with c.lock:
            sess = c.session
            # the Continue's own line turned over into the older log; the hookup it confirmed still in the project file
            sess._archive_log([{"n": 1, "at": "2026-11-24T10:00:00", "kind": "job", "job": "j0001", "by": login,
                                "text": f"Continued by {login} (this computer's user: the Continue named no one, and the "
                                        f"Project page names no operator): Connect the 8 Ω load, then Continue"}])
            sess.log("hookup", f"Load changed to 8 Ω during Amp: confirmed by Continue ({login})", job="j0001")
            sess.save()
        files = _members(c.diagnostics_bundle()["path"])
    finally:
        c.shutdown()
    found = [n for n, t in files.items() if login in t and n != "about.json"]
    assert found == [], {n: [ln for ln in files[n].splitlines() if login in ln][:3] for n in found}
    hook = [e["text"] for e in json.loads(files["project.json"])["log"] if e["kind"] == "hookup"]
    assert hook == ["Load changed to 8 Ω during Amp: confirmed by Continue ((this computer's user))"]
