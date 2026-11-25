"""The guard's process and its pipes are tidied away whatever goes wrong [design 4.1]: a handshake that fails with an
error (not only one the guard never answers) stops and reaps the guard and closes its pipe, and a clean close whose
pipe is broken still closes this process's end."""
import select
import subprocess
import sys

import pytest

from dac.sink import restore

FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}}


def test_a_handshake_that_raises_reaps_the_guard_and_closes_its_pipes(tmp_path, monkeypatch):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    rec = restore.RestoreRecord(device_id="dev-1", device_name="Test DAC", settings=dict(FOUND),
                                applier=f"file:{devfile}")
    p = restore.write_record(tmp_path / "records", rec)
    started = []
    real_popen = subprocess.Popen

    def popen(*a, **k):
        proc = real_popen(*a, **k)
        started.append(proc)
        return proc

    def broken_select(*a, **k):
        raise ValueError("filedescriptor out of range in select()")

    try:
        monkeypatch.setattr(restore.subprocess, "Popen", popen)
        monkeypatch.setattr(restore.select, "select", broken_select)
        with pytest.raises(ValueError):
            restore.Guard.start(p)
        monkeypatch.undo()
        assert len(started) == 1
        proc = started[0]
        assert proc.returncode is not None                   # stopped and reaped
        assert proc.stdin.closed and proc.stdout.closed
        assert p.exists()                                    # the record is untouched
    finally:
        monkeypatch.undo()
        for proc in started:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)
        restore.remove(p)


def test_a_clean_close_on_a_broken_pipe_still_closes_this_end():
    proc = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.PIPE)
    proc.wait(30)                                            # the guard is gone: the pipe is broken
    g = restore.Guard(proc, "unused")
    g.clean()
    assert proc.stdin.closed
