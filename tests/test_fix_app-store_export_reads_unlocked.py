"""An archive (the whole project, or chosen runs) reads the project's files without the controller's lock: Outputs off
returns at once while a run's record is being read for it. Under the lock it only writes the project file, lists the
files and reads the project file; a file read later is taken only if it is still the one listed, else the files are
taken again, so the archive is still one state of the project. Two archives written to the same place each go there
whole, and a move of a run that waited for an archive is refused when another project was opened meanwhile, never
made in that one (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import json
import pathlib
import threading
import time
import zipfile

from app import store as STORE
from app.controller import ApiError, Controller
from app.store import Store


def _measured(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j = c.wait_job(c.run("thd")["id"], 60)
    assert j["state"] == "done", j
    return j["runIds"][-1]


def _controller(tmp_path):
    c = Controller(Store(tmp_path / "projects"), demo=True, fake_realtime=False)
    c.connect()
    return c


def _new(c, name):
    c.new_project(name)
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 8192, "xtalk": "Off"}})


def _project(tmp_path):
    c = _controller(tmp_path)
    _new(c, "Export")
    return c, _measured(c)


def _slow_records(monkeypatch):
    """A run's record (runs/rNNNN.json) is read slowly, once, in the exporting thread: `inside` says it is being read,
    `go` lets the reading finish."""
    real = pathlib.Path.read_bytes
    inside, go = threading.Event(), threading.Event()

    def slow(self):
        if threading.current_thread().name == "exporter" and self.parent.name == "runs" and self.suffix == ".json" \
                and not inside.is_set():
            inside.set()
            go.wait(10)
        return real(self)
    monkeypatch.setattr(pathlib.Path, "read_bytes", slow)
    return inside, go


def _slow_captures(monkeypatch, n=1):
    """The kept captures are compressed slowly in the exporting threads: `inside` is set once `n` of them are being
    compressed, `go` lets them finish."""
    real = STORE._shared_capture
    inside, go = threading.Event(), threading.Event()
    seen = []

    def slow(p, *a, **k):
        if threading.current_thread().name == "exporter":
            seen.append(p)
            if len(seen) >= n:
                inside.set()
            go.wait(10)
        return real(p, *a, **k)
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
    return done.wait(within), t


def test_outputs_off_returns_while_the_project_files_are_read(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        inside, go = _slow_records(monkeypatch)
        t, got = _in_thread(lambda: c.export_project(str(tmp_path / "whole.zip")))
        try:
            assert inside.wait(10)
            ok, o = _returns_at_once(c.outputs_off)
            assert ok, "Outputs off waited for the project's files to be read"
            ok, s = _returns_at_once(c.state)
            assert ok, "the state waited for the project's files to be read"
        finally:
            go.set()
            t.join(20)
        o.join(5)
        s.join(5)
        assert "error" not in got, got
        with zipfile.ZipFile(got["out"]["path"]) as z:
            assert z.testzip() is None
            assert any(n.endswith(f"/runs/{rid}.json") for n in z.namelist())
    finally:
        c.shutdown()


def test_outputs_off_returns_while_the_runs_records_are_read(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        inside, go = _slow_records(monkeypatch)
        t, got = _in_thread(lambda: c.export_runs([rid], str(tmp_path / "picked.zip")))
        try:
            assert inside.wait(10)
            ok, o = _returns_at_once(c.outputs_off)
            assert ok, "Outputs off waited for the runs' records to be read"
        finally:
            go.set()
            t.join(20)
        o.join(5)
        assert "error" not in got, got
        with zipfile.ZipFile(got["out"]["path"]) as z:
            assert sorted(z.namelist()) == ["runs.json", f"runs/{rid}.json", f"runs/{rid}.npz"]
    finally:
        c.shutdown()


def test_a_note_written_while_the_files_are_read_leaves_the_archive_one_state(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        sess = c.session
        inside, go = _slow_records(monkeypatch)
        takes = []
        real_take = Store.take_project
        monkeypatch.setattr(Store, "take_project", lambda self, *a, **k: (takes.append(k), real_take(self, *a, **k))[1])
        t, got = _in_thread(lambda: c.export_project(str(tmp_path / "whole.zip")))
        assert inside.wait(10)
        n = threading.Thread(target=lambda: c.set_note(rid, "written meanwhile"))
        n.start()
        n.join(0.5)                                    # done at once now; under the lock, it waits for the reading
        go.set()
        t.join(20)
        n.join(20)
        assert "error" not in got, got
        with zipfile.ZipFile(got["out"]["path"]) as z:
            names = z.namelist()
            index = json.loads(z.read(next(n for n in names if n.endswith("/" + sess.file))))
            record = json.loads(z.read(next(n for n in names if n.endswith(f"/runs/{rid}.json"))))
        listed = next(r for r in index["runs"] if r["id"] == rid)
        assert listed.get("note") == record.get("note")                 # the index and the record agree
        assert len(takes) == 2                         # read without the lock: the changed record made it take them again
        assert record.get("note") == "written meanwhile"
    finally:
        c.shutdown()


def test_two_archives_written_to_the_same_place_are_each_whole(tmp_path, monkeypatch):
    c, rid = _project(tmp_path)
    try:
        sess = c.session
        dest = str(tmp_path / "whole.zip")
        inside, go = _slow_captures(monkeypatch, n=1)
        t1, got1 = _in_thread(lambda: c.export_project(dest))
        assert inside.wait(10)
        c.set_note(rid, "a longer note, written between the two archives, " * 20)
        t2, got2 = _in_thread(lambda: c.export_project(dest))
        time.sleep(0.5)                                # the second has reached its capture too
        go.set()
        t1.join(20)
        t2.join(20)
        assert "error" not in got1 and "error" not in got2, (got1, got2)
        with zipfile.ZipFile(dest) as z:
            assert z.testzip() is None, "the archive is two archives written over each other"
            names = z.namelist()
            json.loads(z.read(next(n for n in names if n.endswith("/" + sess.file))))
            assert any(n.endswith(f"/runs/{rid}.npz") for n in names)
    finally:
        c.shutdown()


def test_emptying_the_trash_that_waited_for_an_archive_is_refused_when_another_project_was_opened(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    try:
        _new(c, "Other")
        other = c.session.path
        gone = _measured(c)
        c.delete_run(gone)
        assert [r["id"] for r in c.session.trash] == [gone]
        _new(c, "Export")
        _measured(c)
        inside, go = _slow_captures(monkeypatch)
        t, got = _in_thread(lambda: c.export_project(str(tmp_path / "whole.zip")))
        assert inside.wait(10)
        emptied: dict = {}

        def empty():
            try:
                emptied["out"] = c.empty_trash()
            except ApiError as e:
                emptied["error"] = e
        e = threading.Thread(target=empty)
        e.start()
        time.sleep(0.3)
        assert not emptied                             # it waits for the archive
        c.open_project(str(other))                     # another project, opened meanwhile
        go.set()
        t.join(20)
        e.join(20)
        assert "error" not in got, got
        assert [r["id"] for r in c.session.trash] == [gone], "the trash of the project opened meanwhile was emptied"
        assert isinstance(emptied.get("error"), ApiError) and emptied["error"].status == 409, emptied
    finally:
        c.shutdown()
