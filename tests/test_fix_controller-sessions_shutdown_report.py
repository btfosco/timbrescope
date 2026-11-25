"""Shutdown while a report of the open project is being written (app.report.make_report holds the session and counts
itself in reports_writing until the report and its log line are written): the project is waited for, and let go only
once the report is done; one still writing when the wait ends keeps the project held, its log line written as the app
writes it (the program's own way, as for a measurement still ending).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder; the report's writing
held back by the test."""
import json
import threading
import time

import pytest

from app import report as RP
from app.controller import Controller
from app.store import Store, project_in_use


@pytest.fixture
def held_report(tmp_path, monkeypatch):
    """A controller with a project holding one run, and a report of it started in a thread whose writing waits for
    `go`. (ctl, go, done: the report's answer or error, thread)."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Reported")
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j = c.run("wave", show=False)
    end = time.monotonic() + 60
    while c.job_info(j["id"])["state"] not in ("done", "failed", "cancelled"):
        assert time.monotonic() < end
        time.sleep(0.02)
    rid = c.job_info(j["id"])["results"][-1]["runId"]
    go, started = threading.Event(), threading.Event()
    write = RP._write_report

    def held(*a, **kw):
        started.set()
        assert go.wait(30)
        return write(*a, **kw)
    monkeypatch.setattr(RP, "_write_report", held)
    done = {}

    def run():
        try:
            done["out"] = RP.make_report(c, "csv", run_ids=[rid])
        except Exception as e:                         # noqa: BLE001
            done["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert started.wait(30)
    assert c.reports_writing == 1
    yield c, go, done, t
    go.set()
    t.join(30)
    c.shutdown()


def _logged(path):
    return [e["text"] for e in json.loads((path / "project.json").read_text(encoding="utf-8"))["log"]]


def test_a_report_still_writing_when_the_wait_ends_keeps_the_project_held(held_report, monkeypatch):
    c, go, done, t = held_report
    path = c.session.path
    monkeypatch.setattr(Controller, "SHUTDOWN_WAIT_S", 0.3)
    c.shutdown()
    assert project_in_use(path), "the project was let go while its report was being written"
    assert c.session is not None and c.session.log_later is not None
    go.set()
    t.join(30)
    assert "out" in done, done
    c._save_log_now()
    assert any(x.startswith("Report: ") for x in _logged(path))


def test_a_report_that_ends_within_the_wait_is_waited_for_then_the_project_is_let_go(held_report, monkeypatch):
    c, go, done, t = held_report
    path = c.session.path
    monkeypatch.setattr(Controller, "SHUTDOWN_WAIT_S", 20.0)
    threading.Timer(0.5, go.set).start()
    c.shutdown()
    assert "out" in done, done
    assert not project_in_use(path) and c.session is None
    assert any(x.startswith("Report: ") for x in _logged(path))
