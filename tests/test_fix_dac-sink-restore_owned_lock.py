"""The writer's lock of this process's own record is held without a break [design 4.1; the lock is the program's
own]: replacing the record keeps the descriptor already held, so a probe from another process never finds a live
session's record unlocked (and takes it for one left by a crash), and never makes the replacement refuse; and the
record is known as this process's own whatever spelling of its folder is used."""
import fcntl
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

from dac.sink import restore

ROOT = Path(__file__).resolve().parents[1]
FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}}

PROBE = textwrap.dedent("""
    import sys
    from dac.sink import restore
    print("running" if restore.writer_running(sys.argv[1]) else "gone", flush=True)
""")


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT)] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
    return env


def _probe(path):
    r = subprocess.run([sys.executable, "-c", PROBE, str(path)], capture_output=True, env=_env(), timeout=30)
    return r.stdout.decode().strip() or r.stderr.decode()


def _rec(devfile):
    return restore.RestoreRecord(device_id="dev-1", device_name="Test DAC", settings=dict(FOUND),
                                 applier=f"file:{devfile}")


def test_replacing_this_sessions_record_keeps_its_lock_throughout(tmp_path, monkeypatch):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    rd = tmp_path / "records"
    p = restore.write_record(rd, _rec(devfile))
    lp = restore.lock_path(p)
    seen = []
    real_open, real_write = os.open, restore.atomic_write_json

    def on_open(path, flags, *a, **k):
        # the moment the lock file is opened again for the writer's lock: another process probes, and one probe is
        # mid-flight (it holds the lock for a moment) while the lock is taken
        if Path(path) == lp and flags & os.O_CREAT:
            seen.append(_probe(p))
            fd = real_open(lp, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
            else:
                threading.Timer(0.3, os.close, (fd,)).start()
        return real_open(path, flags, *a, **k)

    def on_write(path, obj):
        seen.append(_probe(p))                             # during the publication itself
        return real_write(path, obj)

    try:
        monkeypatch.setattr(restore.os, "open", on_open)
        monkeypatch.setattr(restore, "atomic_write_json", on_write)
        restore.write_record(rd, _rec(devfile), replace=True)       # no refusal
        monkeypatch.undo()
        assert seen and all(s == "running" for s in seen), seen
        assert restore.held_here(p) and _probe(p) == "running"
    finally:
        monkeypatch.undo()
        restore.remove(p)


def test_a_replacement_after_the_lock_file_was_removed_locks_the_new_one(tmp_path):
    # A guard's recovery removes the lock file with the record; a record published again locks the file there now.
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    rd = tmp_path / "records"
    p = restore.write_record(rd, _rec(devfile))
    try:
        restore.lock_path(p).unlink()
        restore.write_record(rd, _rec(devfile), replace=True)
        assert restore.held_here(p) and _probe(p) == "running"
    finally:
        restore.remove(p)


def test_a_record_written_through_a_linked_folder_is_this_sessions_by_its_real_path(tmp_path):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-1": dict(FOUND)})
    (tmp_path / "real" / "records").mkdir(parents=True)
    (tmp_path / "alias").symlink_to(tmp_path / "real", target_is_directory=True)
    p_alias = restore.write_record(tmp_path / "alias" / "records", _rec(devfile))
    p_real = tmp_path.resolve() / "real" / "records" / p_alias.name
    try:
        assert restore.held_here(p_real)
        assert not restore.writer_running(p_real)
        assert restore.remove(p_real) is True                # never taken for another session's record
        assert not p_real.exists()
        assert not restore.held_here(p_alias)                # the descriptor is let go
        assert _probe(p_alias) == "gone"
    finally:
        restore.remove(p_alias)
