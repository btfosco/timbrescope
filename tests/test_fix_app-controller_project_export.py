"""A project's export writes the project file (the log lines not yet in it) and archives the folder as one step with
the project's own changes: a run moved to the trash meanwhile is either in the archive's trash or not moved yet, and
the project file left on disk keeps the move, never an older index written back over it (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import copy
import json
import threading
import zipfile

from app import store as STORE
from app.controller import Controller
from app.store import Store


def test_a_run_trashed_during_an_export_stays_trashed(tmp_path, monkeypatch):
    c = Controller(Store(tmp_path / "projects"), demo=True, fake_realtime=False)
    try:
        c.new_project("Export")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 8192, "xtalk": "Off"}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        j = c.wait_job(c.run("thd")["id"], 60)
        assert j["state"] == "done", j
        rid = j["runIds"][-1]
        sess = c.session
        with c.lock:
            c._log("project", "a line not yet in the project file")
        assert sess.dirty
        project_file = sess.path / sess.file
        real = STORE._dump
        in_flush, go = threading.Event(), threading.Event()

        def slow_dump(path, obj, indent=1):
            if threading.current_thread().name == "exporter" and path == project_file:
                snap = copy.deepcopy(obj)               # what the export's flush took to write
                in_flush.set()
                go.wait(5)
                return real(path, snap, indent)
            return real(path, obj, indent)
        monkeypatch.setattr(STORE, "_dump", slow_dump)
        got: dict = {}

        def export():
            try:
                got["out"] = c.export_project(str(tmp_path / "whole.zip"))
            except Exception as e:                      # noqa: BLE001
                got["error"] = e
        t = threading.Thread(target=export, name="exporter")
        t.start()
        assert in_flush.wait(5)
        deleted = threading.Event()

        def trash():
            c.delete_run(rid)
            deleted.set()
        d = threading.Thread(target=trash)
        d.start()
        deleted.wait(0.5)                               # the trash goes ahead now, or waits for the export
        go.set()
        t.join(10)
        d.join(10)
        assert "error" not in got, got
        assert deleted.is_set()
        on_disk = json.loads(project_file.read_text(encoding="utf-8"))
        assert rid not in [r["id"] for r in on_disk["runs"]]          # the move is kept in the live project
        assert rid in [r["id"] for r in on_disk["trash"]]
        with zipfile.ZipFile(got["out"]["path"]) as z:
            names = z.namelist()
            index = json.loads(z.read(next(n for n in names if n.endswith("/" + sess.file))))
        in_runs = rid in [r["id"] for r in index["runs"]]
        in_trash = rid in [r["id"] for r in index.get("trash") or []]
        assert in_runs != in_trash                                     # the archive's index says one or the other
        folder = "runs" if in_runs else "trash"
        assert any(n.endswith(f"/{folder}/{rid}.json") for n in names)  # and its files are where it says
    finally:
        c.shutdown()
