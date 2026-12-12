"""A pytest plugin for scripts/check.py and scripts/affected.py: what the run that loads it did, written as it goes into the
folder named by TIMBRESCOPE_CHECK_DIR (nothing at all when that is not set), by the controlling process only:

  outcomes.tsv   a line per test as it ends: its outcome (passed, failed, error, skipped, xfailed, xpassed) and its id
  nodes_down     a line per worker process that has ended (pytest-xdist), as it ends: a slot the check may use again
  timeline.tsv   with TIMBRESCOPE_CHECK_TIMELINE=1: a line per phase of each test, as the controller hears of it (the
                 wall clock, the worker, setup/call/teardown, its seconds, the test's id), for finding idle workers
  finished       the run's exit status, written last: without it the run did not end by itself

It changes nothing a test sees: no option, no fixture, no order. Loaded with `-p timbrescope_check_hooks` and this folder
on PYTHONPATH."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

_STATE = {"dir": None, "timeline": False, "worst": {}}
_RANK = {"passed": 0, "xfailed": 0, "skipped": 0, "xpassed": 1, "failed": 2, "error": 3}


def _append(name: str, line: str) -> None:
    with open(_STATE["dir"] / name, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def pytest_configure(config):
    where = os.environ.get("TIMBRESCOPE_CHECK_DIR", "").strip()
    if not where or hasattr(config, "workerinput"):       # (a worker: its controller writes)
        return
    _STATE["dir"] = Path(where)
    _STATE["dir"].mkdir(parents=True, exist_ok=True)
    _STATE["timeline"] = os.environ.get("TIMBRESCOPE_CHECK_TIMELINE") == "1"


def _outcome(report) -> str | None:
    """The test's outcome as this phase leaves it (None: this phase says nothing new)."""
    xfail = hasattr(report, "wasxfail")
    if report.when == "call":
        if report.passed:
            return "xpassed" if xfail else "passed"
        if report.skipped:
            return "xfailed" if xfail else "skipped"
        return "failed"
    if report.failed:                                     # set-up or tear-down
        return "error"
    if report.when == "setup" and report.skipped:
        return "xfailed" if xfail else "skipped"
    return None


def pytest_runtest_logreport(report):
    if _STATE["dir"] is None:
        return
    if _STATE["timeline"]:
        node = getattr(report, "node", None)
        worker = getattr(getattr(node, "gateway", None), "id", None) or "main"
        _append("timeline.tsv", f"{time.time():.3f}\t{worker}\t{report.when}\t{report.duration:.3f}\t{report.nodeid}")
    got = _outcome(report)
    if got is not None:
        worst = _STATE["worst"]
        if report.nodeid not in worst or _RANK[got] > _RANK[worst[report.nodeid]]:
            worst[report.nodeid] = got
    if report.when == "teardown":
        _append("outcomes.tsv", f"{_STATE['worst'].pop(report.nodeid, 'error')}\t{report.nodeid}")


def pytest_collectreport(report):
    if _STATE["dir"] is not None and report.failed:
        _append("outcomes.tsv", f"error\t{report.nodeid or '(collection)'}")


@pytest.hookimpl(optionalhook=True)                      # (pytest-xdist's: a worker process ended)
def pytest_testnodedown(node, error):
    if _STATE["dir"] is not None:
        _append("nodes_down", f"{time.time():.3f}\t{getattr(getattr(node, 'gateway', None), 'id', '?')}\t{'crashed' if error else 'ended'}")


def pytest_sessionfinish(session, exitstatus):
    if _STATE["dir"] is None:
        return
    for nodeid, got in sorted(_STATE["worst"].items()):   # (a test whose tear-down was never heard of: interrupted)
        _append("outcomes.tsv", f"{got}\t{nodeid}")
    _STATE["worst"].clear()
    _append("finished", str(int(exitstatus)))
