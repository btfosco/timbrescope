"""The diagnostics bundle is made for one request for help with the project open: what it carries of the app's own
log is that project's lines and the app's own, not another project's; and it carries no user name, no home folder and
no serial of the analyzer the person didn't ask to send (the program's own rule for what is passed on, as for an
export [design F10 step 1, 5]: no host name, user name or file path, and the serial only when asked).

Demo mode only: a Controller over the simulated analyzer, in a home folder of the test's own (the HOME and the user
name set for the test), nothing played."""
import json
import time
import zipfile
from pathlib import Path

import pytest

import dac.native as N
from app import engine as E
from app.controller import Controller
from app.store import Store

LOGIN = "zq7sentinellogin"
SERIAL = "QA4SYN0009876"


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
    for k in ("HOME",):
        monkeypatch.setenv(k, str(h))
    for k in ("USER", "LOGNAME", "LNAME", "USERNAME"):
        monkeypatch.setenv(k, LOGIN)
    return h


def _members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}


def test_the_bundle_keeps_to_the_open_project_and_carries_no_identity(home, monkeypatch):
    c = Controller(Store(home / "projects", config_dir=home / ".config-test"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        import dataclasses
        c.qa.info = dataclasses.replace(c.qa.info, serial=SERIAL)      # a unit's serial of the test's own
        c.new_project("Elsewhere")
        with c.lock:
            c._log("note", "OTHERPROJECTMARKER happened here")
        c.new_project("Mine")
        with c.lock:
            c._log("note", "MINEMARKER happened here")

        def acquire(ctx):                                  # a prompt Continued with no name: this computer's user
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
        assert any(LOGIN in json.dumps(e) for e in c.log()), "the unnamed Continue wasn't recorded as the user"
        out = c.diagnostics_bundle({"recent": {"1": {"path": f"/api/v1/projects/open {home}/projects/Mine.qa403"}}})
        files = _members(out["path"])
    finally:
        c.shutdown()
    every = "\n".join(files.values())
    assert "MINEMARKER" in every
    found = {n: [w for w in ("OTHERPROJECTMARKER", LOGIN, str(home), SERIAL) if w in t] for n, t in files.items()}
    assert not any(found.values()), {n: w for n, w in found.items() if w}


def test_only_the_home_folder_itself_is_put_out_not_a_longer_name(home):
    text = f'{{"a": "{home}/projects/x.qa403", "b": "{home}2/elsewhere"}}'
    out = Controller._bundle_scrubbed(text, [])
    # another name is not the home folder ("~2/elsewhere"): a folder outside it, put out whole as one
    assert '"~/projects/x.qa403"' in out and "~2" not in out and "elsewhere" not in out
    assert f'"{Controller.BUNDLE_PATH}"' in out
