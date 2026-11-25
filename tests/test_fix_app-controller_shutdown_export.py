"""Shutdown while an archive of the open project is being written (export_project, export_runs: the project's files
read and the archive written without the lock, counted in _exports): the archive is waited for, as a report is, and
the project let go only once it is written; one still writing when the wait ends keeps the project held (the
program's own way, as for a report still writing).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder; the archive's writing
held back by the test."""
import threading
import time
import zipfile

import pytest

from app.controller import Controller
from app.store import Store, project_in_use


@pytest.fixture(params=("project", "runs"))
def held_export(request, tmp_path, monkeypatch):
    """A controller with a project holding one run, and an archive of it started in a thread whose writing waits for
    `go`. (ctl, go, done: the export's answer or error, thread)."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Exported")
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j = c.run("wave", show=False)
    end = time.monotonic() + 60
    while c.job_info(j["id"])["state"] not in ("done", "failed", "cancelled"):
        assert time.monotonic() < end
        time.sleep(0.02)
    rid = c.job_info(j["id"])["results"][-1]["runId"]
    go, started = threading.Event(), threading.Event()
    name = "write_project" if request.param == "project" else "write_runs"
    write = getattr(Store, name)

    def held(*a, **kw):
        started.set()
        assert go.wait(30)
        return write(*a, **kw)
    monkeypatch.setattr(Store, name, staticmethod(held))
    done = {}
    dest = tmp_path / "out" / "archive.zip"
    dest.parent.mkdir()

    def run():
        try:
            if request.param == "project":
                done["out"] = c.export_project(str(dest))
            else:
                done["out"] = c.export_runs([rid], str(dest))
        except Exception as e:                         # noqa: BLE001
            done["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert started.wait(30)
    assert c._exports == 1
    yield c, go, done, t
    go.set()
    t.join(30)
    c.shutdown()


def test_an_archive_still_writing_when_the_wait_ends_keeps_the_project_held(held_export, monkeypatch):
    c, go, done, t = held_export
    path = c.session.path
    monkeypatch.setattr(Controller, "SHUTDOWN_WAIT_S", 0.3)
    c.shutdown()
    assert project_in_use(path), "the project was let go while its archive was being written"
    assert c.session is not None
    go.set()
    t.join(30)
    assert "out" in done, done
    with zipfile.ZipFile(done["out"]["path"]) as z:
        assert z.testzip() is None


def test_an_archive_that_ends_within_the_wait_is_waited_for_then_the_project_is_let_go(held_export, monkeypatch):
    c, go, done, t = held_export
    path = c.session.path
    monkeypatch.setattr(Controller, "SHUTDOWN_WAIT_S", 20.0)
    threading.Timer(0.5, go.set).start()
    c.shutdown()
    assert "out" in done, done
    assert not project_in_use(path) and c.session is None
