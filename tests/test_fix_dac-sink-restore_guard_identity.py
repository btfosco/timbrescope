"""A guard knows the record it was started for from the process that started it, not from what it finds in the file
when it gets round to looking [design 4.1]: a guard whose interpreter is slow to start, while its session dies, is
recovered and a new session of the same device publishes, must leave the new session's record and settings alone. A
guard that is not told which record it guards never says it is ready. The device here is a JSON file: nothing touches
the computer's audio devices. The generation that identifies a record is the program's own."""
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from dac.sink import restore

ROOT = Path(__file__).resolve().parents[1]
FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}, "muted": {"master": True}}
SET = {"volumeDb": {"L": 0.0, "R": 0.0}, "muted": {"master": False}}


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT)] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
    return env


def _devices(tmp_path):
    p = tmp_path / "devices.json"
    restore.write_file_devices(p, {"dev-1": dict(FOUND)})
    return p


def _set(devfile, **state):
    d = restore.read_file_devices(devfile)
    d["dev-1"].update(state)
    restore.write_file_devices(devfile, d)


def _state(devfile):
    d = restore.read_file_devices(devfile)["dev-1"]
    return {k: d[k] for k in FOUND}


def _record(devfile):
    return restore.RestoreRecord("dev-1", "Test DAC", _state(devfile), f"file:{devfile}")


def _slow_python(tmp_path):
    """An interpreter that waits, before it runs anything, until the file "go" appears (it says it has started by
    making "started"): a guard delayed before its first line."""
    w = tmp_path / "slowpy"
    started, go = tmp_path / "started", tmp_path / "go"
    w.write_text(f'#!/bin/sh\n: > "{started}"\nwhile [ ! -e "{go}" ]; do sleep 0.02; done\n'
                 f'exec "{sys.executable}" "$@"\n')
    w.chmod(w.stat().st_mode | stat.S_IXUSR)
    return w, started, go


def test_a_guard_delayed_before_its_first_read_leaves_the_next_sessions_record_alone(tmp_path, monkeypatch):
    devfile = _devices(tmp_path)
    rd = tmp_path / "records"
    slow, started, go = _slow_python(tmp_path)
    monkeypatch.setattr(restore.sys, "executable", str(slow))
    # Session A publishes its record and starts its guard, whose interpreter is slow to start.
    p = restore.write_record(rd, _record(devfile))
    got = {}
    ta = threading.Thread(target=lambda: got.setdefault("guard", restore.Guard.start(p, timeout=30.0)))
    ta.start()
    t0 = time.monotonic()
    while not started.exists() and time.monotonic() - t0 < 20:
        time.sleep(0.01)
    assert started.exists()
    gb = None
    try:
        # A dies before its guard has read anything; the next start recovers A's record, and session B publishes its
        # own record of the same device and sets unity.
        restore._release(p)
        assert [q for q, _ in restore.pending(rd, ["dev-1"])[0]] == [p]
        assert restore.apply_file(p, tries=2, wait_s=0.0) and not p.exists()
        _set(devfile, volumeDb={"L": -30.0, "R": -30.0})
        b_found = _state(devfile)
        pb = restore.write_record(rd, _record(devfile))
        assert pb == p
        _set(devfile, **SET)
        # A's guard gets going only now, and its pipe closes (A is gone): B's record and settings are not its to touch.
        go.touch()
        ta.join(30)
        ga = got["guard"]
        ga.release(timeout=20.0)
        assert not ga.alive() and ga.proc.returncode == 0
        assert pb.exists() and restore.read_record(pb).settings == b_found
        assert _state(devfile) == SET
    finally:
        go.touch()
        ta.join(30)
        if "guard" in got:
            got["guard"].kill()
        restore.remove(p)


def test_a_record_that_cant_be_read_starts_no_guard(tmp_path):
    rd = tmp_path / "records"
    rd.mkdir()
    bad = rd / "restore-dev-1.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(restore.GuardNotStarted):
        restore.Guard.start(bad, timeout=10.0)
    with pytest.raises(restore.GuardNotStarted):
        restore.Guard.start(rd / "restore-none.json", timeout=10.0)


def test_a_guard_not_told_its_record_never_says_ready(tmp_path):
    devfile = _devices(tmp_path)
    p = restore.write_record(tmp_path / "records", _record(devfile))
    try:
        r = subprocess.run([sys.executable, "-m", "dac.sink.guard", str(p)], input=b"", capture_output=True,
                           env=_env(), timeout=20)
        assert r.returncode == 2 and b"ready" not in r.stdout
        assert p.exists() and _state(devfile) == FOUND
    finally:
        restore.remove(p)
