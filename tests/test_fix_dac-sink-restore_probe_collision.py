"""A probe from another process (writer_running, which takes the writer's lock for a moment without the device's
lock) that falls just as a record's writer's lock is first taken never makes the publication refuse: the lock is
tried again for a short while before the record is said to be another session's. The lock is the program's own
[design 4.1]."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from dac.sink import restore

FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}}

# Another process's probe, caught mid-flight: it holds the lock for a moment (longer here than a real probe does, so
# that the collision is certain), then lets go.
HOLDER = textwrap.dedent("""
    import fcntl, os, sys, time
    fd = os.open(sys.argv[1], os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("held", flush=True)
    time.sleep(0.1)
    os.close(fd)
""")


def _rec(devfile):
    return restore.RestoreRecord(device_id="dev-1", device_name="Test DAC", settings=dict(FOUND),
                                 applier=f"file:{devfile}")


@pytest.mark.parametrize("case", ["first", "after_lock_removed"])
def test_a_probe_holding_the_lock_for_a_moment_does_not_make_publication_refuse(tmp_path, monkeypatch, case):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    rd = tmp_path / "records"
    p = restore.record_path(rd, "dev-1")
    lp = restore.lock_path(p)
    if case == "after_lock_removed":
        restore.write_record(rd, _rec(devfile))
        lp.unlink()                     # the lock file gone: the next publication creates and locks a new one
    real_open = os.open
    holders = []

    def on_open(path, flags, *a, **k):
        fd = real_open(path, flags, *a, **k)
        if Path(path) == lp and flags & os.O_CREAT and not holders:
            h = subprocess.Popen([sys.executable, "-c", HOLDER, str(lp)], stdout=subprocess.PIPE)
            holders.append(h)
            assert h.stdout.readline().strip() == b"held"
        return fd

    try:
        monkeypatch.setattr(restore.os, "open", on_open)
        restore.write_record(rd, _rec(devfile), replace=True)
        monkeypatch.undo()
        assert holders                  # the probe did fall in the window
        assert restore.held_here(p) and p.exists()
    finally:
        monkeypatch.undo()
        for h in holders:
            h.wait(10)
            h.stdout.close()
        restore.remove(p)
