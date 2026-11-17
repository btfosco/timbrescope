"""The app's life and its hardening: every way of stopping logged and shut down the same way, the search for a lost
analyzer that never dies, recipe files that can't take the state down (NaN, Infinity, nesting, a link to nothing),
odd types and paths on the recipe routes answered 400, the listen queue, and the project file written once for a burst
of log lines. All on the simulated analyzer, on free ports, in temp folders."""
import json
import os
import signal
import subprocess
import sys
import threading
import time
import types
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from app import __main__ as M  # noqa: E402
from app import controller as CT  # noqa: E402
from app import recipes as RC  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import ApiError, Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from qa403 import AnalyzerBusy, AnalyzerNotFound, TransferError  # noqa: E402
from qa403.fake import FakeAnalyzer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BY = "the lifetime test, on the simulated analyzer"
LEVELS = {"level": {"label": "Output level", "default": "1v", "custom": "V", "choices": [
    {"id": "1v", "label": "1 V", "short": "1 V", "volts": 1.0},
    {"id": "2v", "label": "2 V", "short": "2 V", "volts": 2.0}]}}


def two_steps(name="Two steps", **extra):
    step = {"meas": "thd", "base": "defaults", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192,
                                                                     "range": "Auto", "xtalk": "Off"}}}
    return dict({"name": name, "device": "line", "session": {"dut": "device"}, "levels": LEVELS,
                 "steps": [dict(step, name="THD 1 at {level}"), dict(step, name="THD 2 at {level}")]}, **extra)


@pytest.fixture
def app(tmp_path):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)   # noqa: E731
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=make)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    c = Client(api_file=tmp_path / "api.json")
    yield c, ctl, tmp_path, srv
    ctl.shutdown()
    srv.stop()


def refused(fn, *a, **k):
    with pytest.raises(ClientError) as e:
        fn(*a, **k)
    return e.value


def raw(c, method, path, text):
    """A body sent as written (NaN and Infinity are what a script's JSON library may send)."""
    req = urllib.request.Request(c.url + path, data=text.encode(), method=method)
    req.add_header("Authorization", "Bearer " + c.token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def device_project(c, ctl, name="Life"):
    c.new_project(name)
    c.edit_project(dut="device", device="A line stage", load=10000.0)
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect(demo=True)
    c.confirm_hookup(by=BY)


def nested(n):
    return "[" * n + "]" * n


def user_files(folder):
    out = []
    for p in folder.glob("*.json"):
        try:
            if json.loads(p.read_text()).get("builtin"):
                continue
        except Exception:
            pass
        out.append(p.name)
    return sorted(out)


# -- R3: a recipe holding NaN, Infinity or nesting too deep -----------------------------------------------------------------------
POISON = {"limit NaN": '{"name": "NaN limit", "steps": [{"meas": "thd", "limit": NaN}]}',
          "limit Infinity": '{"name": "Inf limit", "steps": [{"meas": "thd", "limit": Infinity}]}',
          "limit 1e999": '{"name": "Big limit", "steps": [{"meas": "thd", "limit": 1e999}]}',
          "a setting NaN": '{"name": "NaN setting", "steps": [{"meas": "thd", "settings": {"thd": {"freq": NaN}}}]}',
          "a level's volts Infinity": json.dumps(two_steps("Inf level")).replace('"volts": 2.0', '"volts": Infinity'),
          "limit 1 and 400 zeros": '{"name": "Huge limit", "steps": [{"meas": "thd", "limit": 1' + '0' * 400 + '}]}',
          "a level's volts 1 and 400 zeros": json.dumps(two_steps("Huge level")).replace('"volts": 2.0', '"volts": 1' + '0' * 400),
          "a setting nested 500 deep": '{"name": "Deep", "steps": [{"meas": "thd", "settings": {"thd": {"freq": ' + nested(500) + '}}}]}',
          "the whole file nested 100 000 deep": nested(100_000)}


def test_a_recipe_with_nan_infinity_or_deep_nesting_is_refused_and_never_kept(app):
    c, ctl, tmp, _ = app
    folder = Path(ctl.recipe_folder())
    for label, text in POISON.items():
        st, body = raw(c, "POST", "/api/v1/recipes", text)
        whole = label.startswith("the whole")
        assert (st, body["error"]["code"]) == (400, "bad_json" if whole else "bad_recipe"), (label, body)
        src = tmp / "poison.json"
        src.write_text(text)
        e = refused(c.import_recipe, str(src), if_exists="rename")
        assert (e.status, e.code) == (400, "bad_file" if whole else "bad_recipe"), (label, e.message)
        assert ("nested too deeply" if "nested" in label else "too large" if "zeros" in label
                else "NaN" if "NaN" in label else "Infinity") in e.message, e.message
        assert "Error" not in e.message, e.message
        st, body = raw(c, "POST", "/api/v1/recipes/check", '{"recipe": ' + text + '}')
        if whole:
            assert (st, body["error"]["code"]) == (400, "bad_json")
        else:                                        # the problem alone: nothing of the recipe echoed back
            assert st == 200 and body["ok"] is False and body["problem"]["message"] and body["changes"] is None and body["steps"] == []
        assert user_files(folder) == [], label
    st, body = raw(c, "POST", "/api/v1/recipes", '{"name": "Text NaN", "steps": [{"meas": "thd", "limit": "nan"}]}')
    assert (st, body["error"]["code"]) == (400, "bad_recipe") and "limit is a number" in body["error"]["message"]
    st, body = raw(c, "POST", "/api/v1/recipes/check", '{"recipe": {"name": "x", "steps": [{"meas": "thd"}]}, "original": {"limit": NaN}}')
    assert (st, body["error"]["code"]) == (400, "bad_request")
    assert c.state()["recipeUnreadable"] == []


def test_a_bad_recipe_file_in_the_folder_is_listed_as_unreadable_and_the_state_still_answers(app, monkeypatch):
    c, ctl, tmp, _ = app
    folder = Path(ctl.recipe_folder())
    for label, text in POISON.items():
        (folder / "poison.json").write_text(text)
        st = c.state()                                 # 200, as JSON the window can read
        bad = {u["file"]: u["error"] for u in st["recipeUnreadable"]}
        assert "poison.json" in bad and bad["poison.json"], label
        assert ("nested too deeply" in bad["poison.json"]) == ("nested" in label), (label, bad)
        assert c.request("GET", "/api/v1/recipes")["unreadable"] == st["recipeUnreadable"]
        again = Controller(Store(tmp / "data", config_dir=tmp / "cfg"), demo=True, fake_realtime=False)   # a restart on that folder
        try:
            json.dumps(again.state(), default=str, allow_nan=False)
        finally:
            again.shutdown()
        (folder / "poison.json").unlink()
    # one entry that can't be sent as JSON (whatever the reason) is left out on its own, and said
    c.save_recipe({"name": "Fine", "steps": [{"meas": "thd"}]})
    c.save_recipe({"name": "Spoilt", "steps": [{"meas": "thd"}]})
    public = RC.public

    def spoilt(r, *a, **k):
        out = public(r, *a, **k)
        return dict(out, odd=float("nan")) if r.get("id") == "spoilt" else out
    monkeypatch.setattr(CT.RC, "public", spoilt)
    ctl._own_cache = None
    st = c.state()
    assert "fine" in [r["id"] for r in st["recipes"]] and "spoilt" not in [r["id"] for r in st["recipes"]]
    assert [u["file"] for u in st["recipeUnreadable"]] == ["spoilt.json"]


def test_a_request_body_nested_too_deeply_is_bad_json(app):
    c, *_ = app
    st, body = raw(c, "PATCH", "/api/v1/settings", '{"a": ' + nested(100_000) + '}')
    assert (st, body["error"]["code"]) == (400, "bad_json") and "nested too deeply" in body["error"]["message"]


# -- R6: a link to nothing, or no folder, never wakes the pollers ---------------------------------------------------------------------
def test_a_dangling_recipe_link_or_a_missing_folder_leaves_rev_where_it_is(app):
    c, ctl, tmp, _ = app
    folder = Path(ctl.recipe_folder())
    first = ctl.state()["rev"]
    assert [ctl.state()["rev"] for _ in range(3)] == [first] * 3
    os.symlink(tmp / "nowhere.json", folder / "gone.json")
    revs = [ctl.state()["rev"] for _ in range(5)]
    assert revs == [revs[0]] * 5 and revs[0] <= first + 1             # told once, as a change, then quiet
    st = c.state()
    assert {"file": "gone.json", "error": "it is a link that points to nothing"} in st["recipeUnreadable"]
    t0 = time.monotonic()
    c.state(after=st["rev"], timeout=0.6)                               # a long poll waits out its time: nothing changed
    assert time.monotonic() - t0 > 0.5
    os.symlink(tmp / "loop.json", tmp / "loop.json")
    os.symlink(tmp / "loop.json", folder / "loop.json")
    revs = [ctl.state()["rev"] for _ in range(4)]
    assert revs == [revs[0]] * 4 and any(u["file"] == "loop.json" and "can't be followed" in u["error"] for u in c.state()["recipeUnreadable"])
    (folder / "gone.json").unlink()
    (folder / "loop.json").unlink()
    import shutil
    shutil.rmtree(folder)
    revs = [ctl.state()["rev"] for _ in range(5)]
    assert revs == [revs[0]] * 5
    assert "can't be read" in c.state()["recipeUnreadable"][0]["error"]


# -- R13 / levels F12: odd types on the recipe routes ------------------------------------------------------------------------
def test_odd_types_for_levels_and_editing_are_bad_requests(app):
    c, ctl, tmp, _ = app
    device_project(c, ctl)
    rid = c.save_recipe(two_steps())["id"]
    for levels in (["ab"], "2v", 5, [], True):
        e = refused(c.request, "POST", f"/api/v1/recipes/{rid}/run", {"levels": levels, "show": False})
        assert (e.status, e.code) == (400, "bad_request") and "levels is an object" in e.message, levels
    assert c.status()["armed"] is False and ctl.job is None                    # nothing started
    for editing in ({"a": 1}, ["a"], 5):
        e = refused(c.request, "POST", "/api/v1/recipes/check", {"recipe": two_steps(), "editing": editing})
        assert (e.status, e.code) == (400, "bad_request") and "editing" in e.message, editing
    assert c.request("POST", "/api/v1/recipes/check", {"recipe": two_steps(), "editing": rid})["id"] == rid


# -- R14: the listen queue ----------------------------------------------------------------------------------------------------------
def test_a_burst_of_connections_is_answered_not_reset(app):
    c, ctl, tmp, srv = app
    assert srv.httpd.request_queue_size >= 128
    n = 40
    bar, out = threading.Barrier(n), []

    def one():
        req = urllib.request.Request(c.url + "/api/v1/status")
        req.add_header("Authorization", "Bearer " + c.token)
        bar.wait()
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()
                out.append("ok")
        except Exception as e:                       # noqa: BLE001
            out.append(type(getattr(e, "reason", e)).__name__)
    ts = [threading.Thread(target=one) for _ in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert out.count("ok") == n, out


# -- R16: import and export paths ---------------------------------------------------------------------------------------------------
def test_import_and_export_paths_are_full_text_paths_and_their_refusals_say_why(app):
    c, ctl, tmp, _ = app
    (tmp / "adir").mkdir()
    os.mkfifo(tmp / "fifo.json")
    for path, words in ((str(tmp / "adir"), f"Couldn't read a recipe from {tmp / 'adir'}: it is a folder, not a file."),
                        ("/dev/zero", "Couldn't read a recipe from /dev/zero: it isn't a file."),
                        (str(tmp / "fifo.json"), f"Couldn't read a recipe from {tmp / 'fifo.json'}: it isn't a file."),
                        (str(tmp / "missing.json"), f"Couldn't read a recipe from {tmp / 'missing.json'}: there is no file there."),
                        (5, "as text"), (["a"], "as text"), ("", "as text"), (None, "as text"), ("x.json", "x.json isn't one")):
        e = refused(c.request, "POST", "/api/v1/recipes/import", {"path": path})
        assert (e.status, e.code) == (400, "bad_file") and words in e.message, (path, e.message)
        assert "Errno" not in e.message
    here = os.getcwd()
    os.chdir(tmp)
    try:
        for path, words in ((["a"], "as text"), (5, "as text"), ("rel.json", "rel.json isn't one"), (".", ". isn't one"), ("", "as text")):
            e = refused(c.request, "POST", "/api/v1/recipes/quick/export", {"path": path})
            assert (e.status, e.code) == (400, "bad_path") and words in e.message, (path, e.message)
        assert sorted(p.name for p in tmp.iterdir() if p.suffix == ".json") == ["api.json", "fifo.json"]   # nothing written where the app runs
    finally:
        os.chdir(here)
    e = refused(c.request, "POST", "/api/v1/recipes/quick/export", {"path": str(tmp / "adir")})
    assert e.code == "bad_path" and "is a folder: name the file to write in it" in e.message and not (tmp / "adir.json").exists()
    e = refused(c.request, "POST", "/api/v1/recipes/quick/export", {"path": str(tmp / "no" / "such" / "q.json")})
    assert e.code == "bad_path" and e.message == f"Couldn't write {tmp / 'no' / 'such' / 'q.json'}: there is no such folder."
    out = c.export_recipe("quick", str(tmp / "adir" / "quick"))
    assert out["path"] == str(tmp / "adir" / "quick.json") and c.import_recipe(out["path"], save=False)["recipe"]["name"] == "Quick check"


def test_the_client_makes_a_relative_recipe_path_whole_from_its_own_working_folder(app):
    c, ctl, tmp, _ = app
    (tmp / "work").mkdir()
    here = os.getcwd()
    os.chdir(tmp / "work")
    try:
        out = c.export_recipe("quick", "quick-out")                    # python -m app.client recipe-export quick quick-out
        assert out["path"] == str(tmp / "work" / "quick-out.json") and (tmp / "work" / "quick-out.json").exists()
        assert c.import_recipe("quick-out.json", save=False)["recipe"]["name"] == "Quick check"
        assert c.import_recipe(Path("quick-out.json"), save=False)["recipe"]["name"] == "Quick check"
    finally:
        os.chdir(here)
    for path in ("", None, 5):                                          # anything but a path goes as it is, for the app to refuse
        e = refused(c.import_recipe, path)
        assert (e.status, e.code) == (400, "bad_file") and "as text" in e.message, (path, e.message)


# -- R12: a cancel at a pass's end ----------------------------------------------------------------------------------------------------
def test_a_cancel_just_after_the_last_step_of_a_pass_keeps_that_pass_as_it_ended(app):
    c, ctl, tmp, _ = app
    device_project(c, ctl)
    rid = c.save_recipe(two_steps())["id"]
    real_log, fired = ctl._log, []

    def log(kind, text, **extra):
        out = real_log(kind, text, **extra)
        jb = ctl.job
        if kind == "run" and jb is not None and len(jb.run_ids) == 2 and not fired:     # pass 1's last step, just kept
            fired.append(True)
            ctl.cancel_job(jb.id)
        return out
    ctl._log = log
    try:
        job = c.run_recipe(rid, every="level", show=False)
        j = ctl.wait_job(job["id"], 60)
    finally:
        ctl._log = real_log
    assert fired and j["state"] == "cancelled" and len(j["runIds"]) == 2
    runs = c.recipe_runs()
    assert [r["state"] for r in runs] == ["done", "cancelled"]
    assert [s["state"] for s in runs[0]["steps"]] == ["done", "done"] and [s["state"] for s in runs[1]["steps"]] == ["not run", "not run"]
    assert c.status()["armed"] is False


# -- R4: the search for a lost analyzer, and libusb's own errors --------------------------------------------------------------------
class USBErrorIO(Exception):                         # stands in for usb1's, which isn't one of the package's errors
    pass


def test_the_search_for_a_lost_analyzer_survives_an_error_it_does_not_know(tmp_path):
    state = {"fail": False}

    def factory():
        if state["fail"]:
            raise USBErrorIO("LIBUSB_ERROR_IO [-1] (simulated: re-enumerating after a wake)")
        return FakeAnalyzer(realtime=False)
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=factory,
                     reconnect_demo=True)
    ctl.RECONNECT_EVERY_S = 0.05
    try:
        ctl.connect()
        state["fail"] = True
        with ctl.lock:
            ctl._lost(ctl.qa)
        time.sleep(0.5)                              # several tries, each failing on the unknown error
        st = ctl.status()
        assert ctl._reconnect.is_alive() and st["reconnecting"] and "looking for it" in st["error"]
        said = [e["text"] for e in ctl.log() if e["text"].startswith("Looking for the analyzer")]
        assert len(said) == 1 and "USBErrorIO" in said[0]                         # said once, not at every try
        state["fail"] = False                        # back: picked up
        t0 = time.monotonic()
        while not ctl.status()["connected"] and time.monotonic() - t0 < 10:
            time.sleep(0.02)
        assert ctl.status()["connected"] and any("reconnected by itself" in e["text"] for e in ctl.log())
        state["fail"] = True                         # a Connect meeting it answers as the analyzer's error, not 500
        with pytest.raises(ApiError) as e:
            ctl.connect()
        assert (e.value.status, e.value.code) == (502, "analyzer_error") and "USBErrorIO" in ctl.status()["error"]
    finally:
        ctl.shutdown()


def fake_usb1(fail_at, error):
    """A stand-in for the libusb1 package: `error` (a class name) raised at `fail_at`."""
    m = types.ModuleType("usb1")

    class USBError(Exception):
        pass
    m.USBError = USBError
    for name in ("USBErrorIO", "USBErrorNoDevice", "USBErrorNotFound", "USBErrorBusy", "USBErrorAccess", "USBErrorPipe", "USBErrorTimeout"):
        setattr(m, name, type(name, (USBError,), {}))
    closed = []

    class Handle:
        def getConfiguration(self):
            if fail_at == "configure":
                raise getattr(m, error)("LIBUSB_ERROR [-1]")
            return 1

        def claimInterface(self, n):
            pass

        def releaseInterface(self, n):
            pass

        def close(self):
            closed.append("handle")

    class Context:
        def open(self):
            if fail_at == "context":
                raise getattr(m, error)("LIBUSB_ERROR [-1]")

        def openByVendorIDAndProductID(self, vid, pid):
            if fail_at == "open":
                raise getattr(m, error)("LIBUSB_ERROR [-1]")
            return Handle()

        def close(self):
            closed.append("context")
    m.USBContext = Context
    m.closed = closed
    return m


def test_libusb_errors_while_opening_are_the_package_s_own(monkeypatch):
    from qa403.transport import UsbTransport
    for fail_at, error, want in (("open", "USBErrorIO", TransferError), ("open", "USBErrorNoDevice", AnalyzerNotFound),
                                 ("open", "USBErrorNotFound", AnalyzerNotFound), ("open", "USBErrorBusy", AnalyzerBusy),
                                 ("context", "USBErrorIO", TransferError), ("configure", "USBErrorIO", TransferError),
                                 ("configure", "USBErrorPipe", TransferError), ("configure", "USBErrorNoDevice", AnalyzerNotFound)):
        m = fake_usb1(fail_at, error)
        monkeypatch.setitem(sys.modules, "usb1", m)
        t = UsbTransport()
        with pytest.raises(want) as e:
            t.open()
        assert "connect again" in str(e.value) or "try again" in str(e.value), (fail_at, error, str(e.value))
        assert t._h is None and t._ctx is None and "context" in m.closed, (fail_at, error)        # nothing left open
        if fail_at == "configure":
            assert "handle" in m.closed


# -- R20: the project file and its log --------------------------------------------------------------------------------------------
def test_a_burst_of_log_lines_writes_the_project_file_once_and_nothing_is_lost_on_close(tmp_path):
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    ctl.LOG_SAVE_S = 0.3
    try:
        ctl.new_project("Burst")
        s = ctl.session
        f = s.path / "project.json"
        time.sleep(0.5)                               # what creating it logged, written
        writes = []
        real = s.save
        s.save = lambda: (writes.append(1), real())[1]
        for k in range(25):
            ctl._log("test", f"line {k}")
        assert writes == [] and s.dirty
        time.sleep(0.6)
        assert len(writes) == 1 and not s.dirty
        text = f.read_text()
        assert not text.startswith("{\n") and [e["text"] for e in json.loads(text)["log"]][-25:] == [f"line {k}" for k in range(25)]
        ctl._log("test", "the last line before closing")
        ctl.close_project()                           # closing writes it at once
        assert [e["text"] for e in json.loads(f.read_text())["log"]][-2:] == ["the last line before closing", "Closed"]
        ctl.open_project(str(s.path))
        ctl._log("test", "the last line before quitting")
        ctl.shutdown()                                # and so does the app's shutdown
        assert json.loads(f.read_text())["log"][-1]["text"] == "the last line before quitting"
    finally:
        ctl.shutdown()


def test_opening_the_open_project_again_keeps_the_lines_not_yet_written(tmp_path):
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    ctl.LOG_SAVE_S = 30.0                             # nothing written by the timer while the test runs
    try:
        ctl.new_project("Again")
        s = ctl.session
        f = s.path / "project.json"
        ctl._save_log_now()
        ctl._log("test", "a line not yet in the file")
        s.data["fields"] = {"riding": "on the waiting save"}
        assert s.dirty and "a line not yet in the file" not in f.read_text()
        ctl.open_project(str(s.path))                 # the same project, at once (a script making sure it is open)
        assert ctl.session is not s and ctl.session.data.get("fields") == {"riding": "on the waiting save"}
        ctl._save_log_now()
        texts = [e["text"] for e in json.loads(f.read_text())["log"]]
        assert texts[-2:] == ["a line not yet in the file", "Opened"]
    finally:
        ctl.shutdown()


# -- R5: the app's life in its log ----------------------------------------------------------------------------------------------------
def test_stopping_says_why_once_and_a_job_cancelled_by_quitting_says_so(app):
    c, ctl, tmp, srv = app
    device_project(c, ctl)
    ctl.log_started(srv.port)
    asks = two_steps("Asks")
    asks["steps"][0]["ask"] = "Connect the line stage."
    job = c.run_recipe(c.save_recipe(asks)["id"], show=False)
    assert ctl.wait_job(job["id"], 30)["state"] == "waiting"
    assert ctl.stopping("the first cause") is True and ctl.stopping("a second one") is False
    ctl.shutdown()
    ctl.stopped(0)
    assert ctl.jobs[job["id"]].state == "cancelled"
    log = (tmp / "cfg" / "events.log").read_text(encoding="utf-8")
    assert f"started: pid {os.getpid()}, port {srv.port}, demo, data {tmp / 'data'}" in log
    assert "app: Stopping: the first cause" in log and "a second one" not in log
    assert "job: Cancelled: the app is quitting" in log and log.rstrip().endswith("app: Stopped (exit 0)")
    assert "Cancelled: the app is quitting" in [e["text"] for e in ctl.log() if e["kind"] == "job"]   # then the recipe's closing line


def test_the_quit_route_says_who_asked(app):
    c, ctl, tmp, srv = app
    req = urllib.request.Request(c.url + "/api/v1/quit", data=b"{}", method="POST")
    req.add_header("Authorization", "Bearer " + c.token)
    req.add_header("User-Agent", "restart-script/1.0\t(by  hand)")
    with urllib.request.urlopen(req, timeout=10) as r:
        assert json.loads(r.read()) == {"quitting": True}
    assert srv.quit_event.wait(5)
    log = (tmp / "cfg" / "events.log").read_text(encoding="utf-8")
    assert "Stopping: asked over the API (POST /api/v1/quit, User-Agent restart-script/1.0 (by hand))" in log


RUN_HEADLESS = r'''
import os, sys, pathlib
tmp = pathlib.Path(sys.argv[1])
import app.__main__ as M
M.CONFIG_DIR = tmp / "config"
M.API_FILE = tmp / "api.json"
M.adopt_legacy_config = lambda: []
code = M.main(["--headless", "--demo", "--port", "0", "--projects-dir", str(tmp / "projects")])
sys.stdout.flush(); sys.stderr.flush()
os._exit(code)
'''


@pytest.mark.parametrize("how", ["api", "sigterm", "sighup"])
def test_the_headless_app_logs_its_start_and_its_end_however_it_is_stopped(tmp_path, how):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen([sys.executable, "-c", RUN_HEADLESS, str(tmp_path)], cwd=str(tmp_path), env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(400):
            if (tmp_path / "api.json").exists():
                break
            time.sleep(0.05)
        info = json.loads((tmp_path / "api.json").read_text())
        assert not info["url"].endswith(":8403")
        c = Client(info["url"], info["token"])
        c.status()
        if how == "api":
            c.quit()
        else:
            p.send_signal(signal.SIGTERM if how == "sigterm" else signal.SIGHUP)
        out, _ = p.communicate(timeout=60)
    finally:
        if p.poll() is None:
            p.kill()
    assert p.returncode == 0, out
    lines = [ln.split(" app: ", 1)[1] for ln in (tmp_path / "config" / "events.log").read_text().splitlines() if " app: " in ln]
    assert lines[0].startswith(f"Timbrescope ") and f"pid {p.pid}, port {info['url'].rsplit(':', 1)[1]}, demo, data {tmp_path / 'projects'}" in lines[0]
    why = {"api": "Stopping: asked over the API (POST /api/v1/quit, User-Agent Python-urllib",
           "sigterm": "Stopping: a signal to stop (SIGTERM)", "sighup": "Stopping: a hang-up signal (SIGHUP"}[how]
    assert lines[-2].startswith(why) and lines[-1] == "Stopped (exit 0)", lines
    assert why in out and "Stopped (exit 0)" in out
    assert (tmp_path / "config" / "crash.log").exists()              # where a crash Python can't catch would leave its trace


def test_a_logout_restart_or_shut_down_is_told_from_an_ordinary_quit(monkeypatch):
    """A logout, a restart or a shut-down sends the quit Apple Event with its reason ('why?'): the window then shuts
    down at once and lets it go on (scripts outside the suite send the real event to a hidden window)."""
    import Foundation
    assert M._system_quit() is None                                    # no Apple Event being handled: an ordinary Quit
    four = M._four

    def quit_event(reason, cls="aevt", eid="quit"):
        ev = Foundation.NSAppleEventDescriptor.appleEventWithEventClass_eventID_targetDescriptor_returnID_transactionID_(
            four(cls), four(eid), Foundation.NSAppleEventDescriptor.currentProcessDescriptor(), -1, 0)
        if reason:
            ev.setAttributeDescriptor_forKeyword_(Foundation.NSAppleEventDescriptor.descriptorWithTypeCode_(four(reason)), four("why?"))
        return ev

    class Manager:
        current = None

        @classmethod
        def sharedAppleEventManager(cls):
            return cls

        @classmethod
        def currentAppleEvent(cls):
            return cls.current

    monkeypatch.setattr(Foundation, "NSAppleEventManager", Manager)
    for reason, words in (("rlgo", "the Mac is logging out"), ("logo", "the Mac is logging out"), ("rest", "the Mac is restarting"),
                          ("rrst", "the Mac is restarting"), ("shut", "the Mac is shutting down"), ("rsdn", "the Mac is shutting down"),
                          (None, None), ("abcd", None)):
        Manager.current = quit_event(reason)
        assert M._system_quit() == words, reason
    Manager.current = quit_event("rest", "aevt", "odoc")                # not a quit
    assert M._system_quit() is None
    assert M.NS_TERMINATE_NOW == 1


def test_the_shutdown_runs_once_however_many_ways_ask_for_it(app):
    c, ctl, tmp, srv = app
    device_project(c, ctl)
    asks = two_steps("Asks")
    asks["steps"][0]["ask"] = "Connect the line stage."
    job = c.run_recipe(c.save_recipe(asks)["id"], show=False)
    assert ctl.wait_job(job["id"], 30)["state"] == "waiting"
    M._shut_down(ctl, srv, "the Mac is restarting", 0)                 # a logout, restart or shut-down: at once
    M._shut_down(ctl, srv, "the window's run loop stopped", 0)         # main()'s finally, if it is reached after all
    assert ctl.jobs[job["id"]].state == "cancelled"
    lines = [ln.split(" app: ", 1)[1] for ln in (tmp / "cfg" / "events.log").read_text(encoding="utf-8").splitlines() if " app: " in ln]
    assert lines[-2:] == ["Stopping: the Mac is restarting", "Stopped (exit 0)"] and len([x for x in lines if x.startswith("Stopped")]) == 1


def test_every_way_of_quitting_the_window_goes_through_main_s_shutdown():
    """The window's own quit paths need AppKit's run loop (scripts outside the suite drive them in a hidden window);
    here, that they are wired as described."""
    src = (ROOT / "app" / "__main__.py").read_text()
    assert "_every_quit_closes_the_window(window, close, srv.ctl" in src and M.NS_TERMINATE_CANCEL == 0
    assert "end_now(system)" in src and "return NS_TERMINATE_NOW" in src
    assert "MachSignals.signal(signal.SIGTERM, on_signal)" in src and "MachSignals.signal(signal.SIGHUP, on_signal)" in src
    assert set(M.SIGNAL_WORDS) == {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_app", ROOT / "scripts" / "make_app.py")
    make_app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_app)
    assert 'echo "=== $(date \'+%Y-%m-%d %H:%M:%S\') exit $code" >>"$LOG"' in make_app.LAUNCHER
