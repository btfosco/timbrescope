"""A guard, or a start-up recovery, acts only on the restore record it owns [design 4.1]: a session that died and was
recovered, then a new session of the same device that published its own record, must find that new record still
there for its own guard, however late the old guard or the old recovery gets to its end. The device here is a JSON
file: nothing touches the computer's audio devices. The arrangement (one lock per device taken to publish, recover
and remove; a record's generation) is the program's own."""
import errno
import fcntl
import os
import subprocess
import sys
import textwrap
import threading
from contextlib import contextmanager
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


def _record(devfile, settings, kind="file"):
    return restore.RestoreRecord("dev-1", "Test DAC", dict(settings), f"{kind}:{devfile}")


def _found_as_record(devfile):
    return _record(devfile, _state(devfile))


def _die(p):
    """The writer of the record at `p` gone, as after a kill: its writer's lock let go (by the system, for a real
    process)."""
    restore._release(p)


def test_a_late_old_guard_leaves_a_new_sessions_record_alone(tmp_path):
    devfile = _devices(tmp_path)
    rd = tmp_path / "records"
    # Session A: its record (the settings as found) and its guard, then the device changed.
    p = restore.write_record(rd, _found_as_record(devfile))
    ga = restore.Guard.start(p)
    gb = None
    try:
        _set(devfile, **SET)
        _die(p)                                            # A is killed; its guard has not yet run
        # Session B starts: the record left behind is applied, and B opens the device again.
        now, _ = restore.pending(rd, ["dev-1"])
        assert [q for q, _ in now] == [p]
        assert restore.apply_file(p, tries=2, wait_s=0.0) and _state(devfile) == FOUND
        _set(devfile, volumeDb={"L": -30.0, "R": -30.0})   # the person turns it down between the sessions
        b_found = _state(devfile)
        pb = restore.write_record(rd, _found_as_record(devfile))
        assert pb == p
        gb = restore.Guard.start(pb)
        _set(devfile, **SET)                               # B sets unity, and measures
        # A's guard gets to its end only now: B's record and B's settings are not its to touch.
        ga.release()
        assert pb.exists() and restore.read_record(pb).settings == b_found
        assert _state(devfile) == SET                      # nothing put back under B's feet
        # B is killed: its own guard puts the device back as B found it.
        _die(pb)
        gb.release()
        assert _state(devfile) == b_found and not pb.exists()
    finally:
        ga.kill()
        if gb is not None:
            gb.kill()
        restore.remove(p)


def test_an_old_recovery_paused_after_readback_cannot_remove_the_next_record(tmp_path, monkeypatch):
    devfile = _devices(tmp_path)
    rd = tmp_path / "records"
    paused, go = threading.Event(), threading.Event()

    def pausing(rec):
        ok = restore._file_applier(rec)
        if ok and not paused.is_set():                     # the old recovery read the device back right: it stops here
            paused.set()
            go.wait(20)
        return ok
    monkeypatch.setitem(restore.APPLIERS, "pause", pausing)
    # The new session must meet the device's lock held by the paused recovery: only then is the race under test (a new
    # session that comes after the old recovery's end proves nothing). Its lock is looked at, without being kept, each
    # time the new session goes to take it.
    contended = threading.Event()
    device_lock = restore._device_lock

    @contextmanager
    def watched(path, *a, **k):
        if threading.current_thread().name == "new-session":
            fd = os.open(restore.device_lock_path(path), os.O_RDWR | os.O_CREAT, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    raise
                contended.set()
            finally:
                os.close(fd)
        with device_lock(path, *a, **k):
            yield
    monkeypatch.setattr(restore, "_device_lock", watched)
    # Session A wrote its record and changed the device, then died.
    p = restore.write_record(rd, _record(devfile, FOUND, kind="pause"))
    _set(devfile, **SET)
    _die(p)
    old = threading.Thread(target=lambda: restore.apply_file(p, tries=1, wait_s=0.0))
    old.start()
    assert paused.wait(20)
    # A new session starts while the old recovery is paused: it recovers what is waiting, then opens the device.
    news = {}

    def new_session():
        news["listed"] = [q for q, _ in restore.pending(rd, ["dev-1"])[0]]
        for q in news["listed"]:
            restore.apply_file(q, tries=2, wait_s=0.0)
        news["found"] = _state(devfile)
        news["path"] = restore.write_record(rd, _found_as_record(devfile))
        news["guard"] = restore.Guard.start(news["path"])
        _set(devfile, **SET)
    b = threading.Thread(target=new_session, name="new-session")
    b.start()
    try:
        assert contended.wait(20), "the new session never met the device's lock held by the old recovery"
        assert b.is_alive() and p.exists()                 # it waits; the old record is not yet removed
    finally:
        go.set()                                           # the old recovery goes on to its end
    old.join(30)
    b.join(30)
    assert not old.is_alive() and not b.is_alive() and "guard" in news
    assert news["listed"] == [p]                           # it listed the old record while that was being recovered
    gb = news["guard"]
    try:
        assert news["path"].exists()                       # the new session's record is still there
        # The new writer is killed: its guard restores from its own record.
        _die(news["path"])
        gb.release()
        assert _state(devfile) == news["found"] == FOUND and not news["path"].exists()
    finally:
        gb.kill()
        restore.remove(p)


def test_a_record_listed_at_start_is_not_applied_once_a_running_session_has_replaced_it(tmp_path):
    devfile = _devices(tmp_path)
    rd = tmp_path / "records"
    p = restore.write_record(rd, _record(devfile, FOUND))
    _set(devfile, **SET)
    _die(p)
    now, _ = restore.pending(rd, ["dev-1"])
    assert [q for q, _ in now] == [p]
    # Before this process gets to it, the record is recovered elsewhere and a session in another process opens the
    # device: its own record, with its writer's lock held.
    assert restore.apply_file(p, tries=2, wait_s=0.0)
    code = textwrap.dedent("""
        import sys, time
        from pathlib import Path
        from dac.sink import restore
        rec = restore.RestoreRecord("dev-1", "Test DAC", {"volumeDb": {"L": -7.0, "R": -7.0}}, "file:" + sys.argv[2])
        restore.write_record(Path(sys.argv[1]), rec)
        print("written", flush=True)
        time.sleep(30)
    """)
    child = subprocess.Popen([sys.executable, "-c", code, str(rd), str(devfile)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=_env())
    try:
        assert child.stdout.readline().strip() == b"written"
        _set(devfile, **SET)
        # This process now acts on what it listed: the running session's record is not applied, nor removed.
        restore.apply_file(p, tries=2, wait_s=0.0)
        assert p.exists() and restore.writer_running(p)
        assert _state(devfile) == SET
        assert restore.remove(p) is False and p.exists()   # nor dismissed while its writer runs
    finally:
        child.kill()
        child.wait()
        child.stdout.close()
    assert restore.remove(p) is True


def test_records_carry_a_generation_and_old_ones_still_read(tmp_path):
    devfile = _devices(tmp_path)
    a, b = _record(devfile, FOUND), _record(devfile, FOUND)
    assert a.generation and a.generation != b.generation
    assert restore.RestoreRecord.from_json(a.to_json()) == a
    old = a.to_json()
    del old["generation"]
    assert restore.RestoreRecord.from_json(old).generation == ""

