"""A restore record whose publication fails (the flush to disk or the rename raises) must not leave its writer's lock
held: nothing was published, so another process may publish the device's record while this one still runs. A lock
this process already held for a record of its own that stays on disk is kept."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from dac.sink import restore

ROOT = Path(__file__).resolve().parents[1]
FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}}

SECOND = textwrap.dedent("""
    import sys
    from pathlib import Path
    from dac.sink import restore
    rec = restore.RestoreRecord("dev-1", "Test DAC", {"volumeDb": {"L": -20.0}}, "file:" + sys.argv[2])
    try:
        restore.write_record(Path(sys.argv[1]), rec)
        print("published", flush=True)
    except FileExistsError:
        print("refused", flush=True)
""")


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT)] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
    return env


def _rec(devfile):
    return restore.RestoreRecord(device_id="dev-1", device_name="Test DAC", settings=dict(FOUND),
                                 applier=f"file:{devfile}")


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_a_failed_publication_lets_go_of_the_writers_lock(tmp_path, monkeypatch, step):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    rd = tmp_path / "records"
    p = restore.record_path(rd, "dev-1")

    def fail(*a, **k):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(restore.os, step, fail)
        with pytest.raises(OSError):
            restore.write_record(rd, _rec(devfile))
    assert not p.exists() and not list(rd.glob(".*.tmp"))
    assert not restore.held_here(p)
    r = subprocess.run([sys.executable, "-c", SECOND, str(rd), str(devfile)], capture_output=True, env=_env(),
                       timeout=30)
    assert r.stdout.strip() == b"published", r.stderr.decode()
    assert restore.read_records(rd)[0][1].device_id == "dev-1"


def test_a_failed_replacement_of_this_sessions_own_record_keeps_its_lock(tmp_path, monkeypatch):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    rd = tmp_path / "records"
    p = restore.write_record(rd, _rec(devfile))
    try:
        def fail(*a, **k):
            raise OSError("disk full")
        with monkeypatch.context() as m:
            m.setattr(restore.os, "replace", fail)
            with pytest.raises(OSError):
                restore.write_record(rd, _rec(devfile), replace=True)
        assert p.exists() and restore.held_here(p)       # the record on disk is still this session's
        r = subprocess.run([sys.executable, "-c", SECOND, str(rd), str(devfile)], capture_output=True, env=_env(),
                           timeout=30)
        assert r.stdout.strip() == b"refused", r.stderr.decode()
    finally:
        restore.remove(p)
