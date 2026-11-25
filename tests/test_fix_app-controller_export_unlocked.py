"""An archive (the whole project, or chosen runs) is written without the controller's lock: Outputs off, and every
other control that silences the analyzer, returns at once while the recordings are being compressed. The archive is
still one state of the project: a run moved to the trash meanwhile waits for it, and the archive's index and files
agree (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import json
import threading
import time
import zipfile

from app import store as STORE
from app.controller import Controller
from app.store import Store


def _project(tmp_path):
    c = Controller(Store(tmp_path / "projects"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 8192, "xtalk": "Off"}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j = c.wait_job(c.run("thd")["id"], 60)
    assert j["state"] == "done", j
    return c, j["runIds"][-1]


def _slow_captures(monkeypatch):
    """The kept captures are compressed slowly in the exporting thread: `inside` says one is being compressed, `go`
    lets it finish."""
    real = STORE._shared_capture
    inside, go = threading.Event(), threading.Event()

    def slow(p):
        if threading.current_thread().name == "exporter":
            inside.set()
            go.wait(10)
        return real(p)
    monkeypatch.setattr(STORE, "_shared_capture", slow)
    return inside, go


def _in_thread(fn):
    got: dict = {}

    def run():
        try:
            got["out"] = fn()
        except Exception as e:                          # noqa: BLE001
            got["error"] = e
    t = threading.Thread(target=run, name="exporter")
    t.start()
    return t, got


def _returns_at_once(fn, within=2.0):
    done = threading.Event()
    t = threading.Thread(target=lambda: (fn(), done.set()))
    t.start()
    ok = done.wait(within)
    return ok, t


def test_outputs_off_returns_while_the_project_archive_is_written(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        inside, go = _slow_captures(monkeypatch)
        t, got = _in_thread(lambda: c.export_project(str(tmp_path / "whole.zip")))
        try:
            assert inside.wait(10)
            ok, o = _returns_at_once(c.outputs_off)
            assert ok, "Outputs off waited for the archive to be written"
            ok, s = _returns_at_once(c.state)
            assert ok, "the state waited for the archive to be written"
        finally:
            go.set()
            t.join(20)
        o.join(5)
        s.join(5)
        assert "error" not in got, got
        with zipfile.ZipFile(got["out"]["path"]) as z:
            assert any(n.endswith(f"/runs/{rid}.npz") for n in z.namelist())
    finally:
        c.shutdown()


def test_outputs_off_returns_while_runs_are_exported(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        inside, go = _slow_captures(monkeypatch)
        t, got = _in_thread(lambda: c.export_runs([rid], str(tmp_path / "picked.zip")))
        try:
            assert inside.wait(10)
            ok, o = _returns_at_once(c.outputs_off)
            assert ok, "Outputs off waited for the archive to be written"
        finally:
            go.set()
            t.join(20)
        o.join(5)
        assert "error" not in got, got
        with zipfile.ZipFile(got["out"]["path"]) as z:
            assert sorted(z.namelist()) == ["runs.json", f"runs/{rid}.json", f"runs/{rid}.npz"]
    finally:
        c.shutdown()


def test_a_run_trashed_while_the_captures_are_compressed_waits_for_the_archive(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        sess = c.session
        inside, go = _slow_captures(monkeypatch)
        t, got = _in_thread(lambda: c.export_project(str(tmp_path / "whole.zip")))
        assert inside.wait(10)
        deleted = threading.Event()
        d = threading.Thread(target=lambda: (c.delete_run(rid), deleted.set()))
        d.start()
        time.sleep(0.3)
        assert not deleted.is_set()                    # the move waits for the archive
        go.set()
        t.join(20)
        d.join(20)
        assert "error" not in got, got
        assert deleted.is_set()
        on_disk = json.loads((sess.path / sess.file).read_text(encoding="utf-8"))
        assert rid in [r["id"] for r in on_disk["trash"]]
        with zipfile.ZipFile(got["out"]["path"]) as z:
            names = z.namelist()
            index = json.loads(z.read(next(n for n in names if n.endswith("/" + sess.file))))
        assert rid in [r["id"] for r in index["runs"]]                  # the archive is the state before the move
        assert any(n.endswith(f"/runs/{rid}.json") for n in names)
        assert any(n.endswith(f"/runs/{rid}.npz") for n in names)
    finally:
        c.shutdown()
