"""The app's hold on a project it opens [design F10 step 1, 2: a kept run is a new run, nothing kept is written over]:
opening a project another process has just let go of takes the hold rather than leaving the project open unheld with
the index as it was before; a lock file that exists but can't be written to is still locked; and two holds of one
session at once are one hold, let go by one release. The holding of a project is the program's own arrangement. All
in the test's own temporary folders."""
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import numpy as np
import pytest

from app import settings as ST
from app import store as SR
from app.engine import Raw
from app.store import Store
from conftest import run_native_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _project(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    s = st.new_project("Holds", ST.defaults())
    s.add_run("noise", ST.defaults(), Raw("noise", 48000, {"L": np.ones(8)}, {}), {"summary": "first"}, None)
    s.release()
    return st, s.path


def _env(home):
    return dict(os.environ, PYTHONPATH=str(ROOT), HOME=str(home), TIMBRESCOPE_NATIVE_DIR=run_native_dir())


HOLDER = textwrap.dedent("""
    import sys
    import numpy as np
    from app import store as SR
    from app.engine import Raw
    sess = SR.read_project(sys.argv[1])
    assert sess.hold()
    sess.reread()
    print("held", flush=True)
    sys.stdin.readline()
    info = sess.add_run("noise", sess.data["settings"], Raw("noise", 48000, {"L": np.ones(8)}, {}),
                        {"summary": "kept by the command"}, None)
    print(info["id"], flush=True)
    sess.release()
""")


def test_a_project_let_go_between_the_failed_hold_and_the_probe_is_held_and_read_again(tmp_path, monkeypatch):
    st, path = _project(tmp_path)
    child = subprocess.Popen([sys.executable, "-c", HOLDER, str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=_env(tmp_path))
    real = SR.project_in_use
    other = {}

    def other_keeps_and_lets_go_first(p):
        if not other:                                  # the app's hold has just failed: the command keeps and ends
            child.stdin.write("go\n")
            child.stdin.flush()
            other["id"] = child.stdout.readline().strip()
            child.wait(30)
            other["files"] = {e: (path / "runs" / f"{other['id']}.{e}").read_bytes() for e in ("json", "npz")}
        return real(p)
    try:
        assert child.stdout.readline().strip() == "held", child.stderr.read()
        monkeypatch.setattr(SR, "project_in_use", other_keeps_and_lets_go_first)
        sess = st.open_project(path)
        monkeypatch.setattr(SR, "project_in_use", real)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        for f in (child.stdin, child.stdout, child.stderr):
            f.close()
    assert other["id"] == "r0002"
    try:
        assert sess._in_use is not None and SR.project_in_use(path)          # held, so no command keeps beside it
        assert other["id"] in [r["id"] for r in sess.runs]                   # and the command's run is in its index
        mine = sess.add_run("noise", ST.defaults(), Raw("noise", 48000, {"L": np.zeros(8)}, {}), {"summary": "app"}, None)
    finally:
        sess.release()
    assert mine["id"] != other["id"]
    assert {e: (path / "runs" / f"{other['id']}.{e}").read_bytes() for e in ("json", "npz")} == other["files"]
    assert [r["id"] for r in SR.read_project(path).runs] == ["r0001", other["id"], mine["id"]]


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="file modes don't bind the superuser")
def test_a_lock_file_that_cant_be_written_to_still_holds_the_project(tmp_path):
    # A project copied with its lock file read-only (as from a read-only medium): the folder and the project file can
    # be written, so the app keeps runs in it, and it must be marked in use while it does.
    st, path = _project(tmp_path)
    lock = path / SR.IN_USE_FILE
    assert lock.exists()
    lock.chmod(0o444)
    try:
        sess = st.open_project(path)
        try:
            assert sess._in_use is not None and SR.project_in_use(path)
        finally:
            sess.release()
        assert not SR.project_in_use(path)
    finally:
        lock.chmod(0o644)


class _MeetingLock:
    """The registry lock, with the first blocking acquire of each of two threads waiting for the other: both have
    passed whatever a hold checks before taking the lock."""

    def __init__(self, real, parties):
        self.real, self.parties, self.met = real, parties, set()
        self.barrier = threading.Barrier(len(parties), timeout=10)

    def acquire(self, blocking=True, timeout=-1):
        me = threading.current_thread().name
        if blocking and me in self.parties and me not in self.met:
            self.met.add(me)
            self.barrier.wait()
        return self.real.acquire(blocking, timeout)

    def release(self):
        self.real.release()

    def locked(self):
        return self.real.locked()


def test_two_holds_of_one_session_at_once_are_let_go_by_one_release(tmp_path, monkeypatch):
    st, path = _project(tmp_path)
    sess = SR.read_project(path)
    monkeypatch.setattr(SR, "_HELD_LOCK", _MeetingLock(SR._HELD_LOCK, ("hold-a", "hold-b")))
    got = {}
    threads = [threading.Thread(target=lambda n=n: got.setdefault(n, sess.hold()), name=n) for n in ("hold-a", "hold-b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert got == {"hold-a": True, "hold-b": True}
    monkeypatch.undo()
    sess.release()
    r = subprocess.run([sys.executable, "-c", "import sys\nfrom app import store as SR\n"
                        "s = SR.read_project(sys.argv[1])\nprint(s.hold())", str(path)],
                       capture_output=True, text=True, env=_env(tmp_path), timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "True", "another process can't take the project its one session let go of"
