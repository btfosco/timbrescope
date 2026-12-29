"""The app's life and its hardening: every way of stopping logged and shut down the same way, the search for a lost
analyzer that never dies, recipe files that can't take the state down (NaN, Infinity, nesting, a link to nothing),
odd types and paths on the recipe routes answered 400, the listen queue, and the project file written once for a burst
of log lines. All on the simulated analyzer, on free ports, in temp folders."""
import json
import os
import re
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
    c.confirm_hookup(key=c.hookup()["key"], by=BY)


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
    for path, words in ((str(tmp / "adir"), f"Couldn't read a sequence from {tmp / 'adir'}: it is a folder, not a file."),
                        ("/dev/zero", "Couldn't read a sequence from /dev/zero: it isn't a file."),
                        (str(tmp / "fifo.json"), f"Couldn't read a sequence from {tmp / 'fifo.json'}: it isn't a file."),
                        (str(tmp / "missing.json"), f"Couldn't read a sequence from {tmp / 'missing.json'}: there is no file there."),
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


def test_an_analyzer_lost_while_a_job_waits_at_the_bench_ends_the_job_and_is_looked_for(tmp_path):
    """The USB lead goes while Output impedance waits for its load swap: the job ends at once, cancelled, saying the
    analyzer was lost (not later, blaming the hookup), and the app looks for the analyzer and finds it again."""
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, reconnect_demo=True)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    ctl.RECONNECT_EVERY_S = 0.2
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.connect(demo=True)
        c.new_project("Lost", dut="device", device="Power amplifier", load=8)
        c.set(zout={"load2": 4, "pts": "ISO"})
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        job = c.run("zout")
        j = c.wait(job["id"], 120)
        assert j["state"] == "waiting" and j["prompt"]
        ctl.qa.transport.is_open = False             # the lead is pulled while the person swaps the load
        t0 = time.monotonic()
        while c.job(job["id"])["state"] == "waiting" and time.monotonic() - t0 < 5:
            time.sleep(0.05)
        j = c.job(job["id"])
        assert j["state"] == "cancelled" and "analyzer" in j["cancelReason"] and not j["prompt"], j
        assert not j["error"]
        e = refused(c.continue_job, job["id"], by="Sam: the 4 ohm load is on")
        assert (e.status, e.code) == (409, "not_waiting")
        assert any(x["text"] == "Cancelled: " + ctl.LOST for x in c.log() if x.get("job") == job["id"])
        while not c.status()["connected"] and time.monotonic() - t0 < 6:
            time.sleep(0.05)
        assert c.status()["connected"] and any("reconnected by itself" in x["text"] for x in c.log())
    finally:
        ctl.shutdown()
        srv.stop()


def test_the_quarter_hour_of_looking_counts_from_when_a_try_can_first_be_made(tmp_path):
    """While a job runs or waits the looking makes no try; the quarter of an hour starts when it can."""
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, reconnect_demo=True)
    ctl.RECONNECT_EVERY_S, ctl.RECONNECT_FOR_S = 0.05, 0.3
    try:
        ctl.connect()
        busy = CT.Job("j9999", "run", ["thd"])       # running: the loss leaves it to fail on its own next call
        with ctl.lock:
            ctl.job = busy
            ctl._lost(ctl.qa)
        time.sleep(0.6)                              # longer than the whole looking, all of it while the job runs
        assert not ctl.status()["connected"] and ctl.status()["reconnecting"]
        busy.state = "done"
        busy.done.set()
        t0 = time.monotonic()
        while not ctl.status()["connected"] and time.monotonic() - t0 < 5:
            time.sleep(0.02)
        assert ctl.status()["connected"] and not any(x["text"] == "Stopped looking for the analyzer" for x in ctl.log())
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
    where = ctl.session.path / "project.json"
    ctl.shutdown()
    ctl.stopped(0)
    assert ctl.jobs[job["id"]].state == "cancelled"
    log = (tmp / "cfg" / "events.log").read_text(encoding="utf-8")
    assert f"started: pid {os.getpid()}, port {srv.port}, demo, data {tmp / 'data'}" in log
    assert "app: Stopping: the first cause" in log and "a second one" not in log
    assert "job: Cancelled: the app is quitting" in log and log.rstrip().endswith("app: Stopped (exit 0)")
    # in the project's log as written at shutdown, which then lets the project go (then the recipe's closing line)
    kept = json.loads(where.read_text(encoding="utf-8"))["log"]
    assert "Cancelled: the app is quitting" in [e["text"] for e in kept if e["kind"] == "job"]
    assert ctl.session is None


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
import os, sys, pathlib, signal
# a suite run under nohup hands its children SIGHUP ignored, which the app leaves alone by design: the child here is
# put back to the default, so the hang-up case is tested however the suite was launched
signal.signal(signal.SIGHUP, signal.SIG_DFL)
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


# -- R22: a recipe that is a link to a file elsewhere --------------------------------------------------------------------------------
def test_a_linked_recipe_is_yours_and_saving_it_writes_through_the_link(app):
    c, ctl, tmp, _ = app
    folder = Path(ctl.recipe_folder())
    elsewhere = tmp / "shared"
    elsewhere.mkdir()
    target = elsewhere / "kept-here.json"
    target.write_text(json.dumps({"format": "timbrescope-recipe", "version": 1, "name": "Linked", "steps": [{"meas": "thd"}]}))
    os.chmod(target, 0o640)
    os.symlink(target, folder / "linked.json")
    mine = next(r for r in c.recipes() if r["id"] == "linked")
    assert mine["kind"] == "user" and mine["name"] == "Linked"
    back = c.recipe("linked", raw=True)
    back["about"] = "Changed through the link."
    assert c.save_recipe(back, "linked")["about"] == "Changed through the link."
    assert (folder / "linked.json").is_symlink() and os.path.realpath(folder / "linked.json") == str(target.resolve())   # the link kept
    assert json.loads(target.read_text())["about"] == "Changed through the link." and (target.stat().st_mode & 0o777) == 0o640
    assert c.recipe("linked")["about"] == "Changed through the link."
    again = dict(back, about="Replaced by name.")                        # a new one by the same name, replacing: through the link too
    c.save_recipe({k: v for k, v in again.items() if k in ("name", "about", "steps")}, if_exists="replace")
    assert (folder / "linked.json").is_symlink() and json.loads(target.read_text())["about"] == "Replaced by name."
    c.delete_recipe("linked")                                            # deleting it takes the link away, never the file
    assert not os.path.lexists(folder / "linked.json") and target.exists()
    os.symlink(tmp / "nowhere.json", folder / "gone.json")               # a link to nothing stays unreadable
    assert any(u["file"] == "gone.json" for u in c.state()["recipeUnreadable"]) and "gone" not in [r["id"] for r in c.recipes()]


def test_a_link_that_isnt_one_of_your_recipes_is_replaced_never_written_through(app):
    """A link listed unreadable (to a file that isn't a recipe, to a built-in recipe's marked copy): a recipe saved over
    its name with ifExists replace (as the creator offers for the clash) takes the link's place, and what it pointed to
    is left as it was."""
    c, ctl, tmp, _ = app
    folder = Path(ctl.recipe_folder())
    other = tmp / "elsewhere" / "settings.json"
    other.parent.mkdir()
    other.write_text('{"not": "a sequence", "keep": "me"}')
    os.symlink(other, folder / "notes.json")
    assert any(u["file"] == "notes.json" for u in c.state()["recipeUnreadable"])
    clash = c.check_recipe({"name": "Notes", "steps": [{"meas": "thd"}]})["clash"]
    assert clash["by"] == "file" and clash["file"] == "notes.json" and clash.get("error")
    assert c.save_recipe({"name": "Notes", "steps": [{"meas": "thd"}]}, if_exists="replace")["id"] == "notes"
    assert other.read_text() == '{"not": "a sequence", "keep": "me"}'                    # the outside file untouched
    assert not (folder / "notes.json").is_symlink() and json.loads((folder / "notes.json").read_text())["name"] == "Notes"
    assert ((folder / "notes.json").stat().st_mode & 0o777) == 0o644
    marked = next(p for p in sorted(folder.iterdir()) if p.is_file() and not p.is_symlink() and '"builtin": true' in p.read_text())
    before, mode = marked.read_bytes(), marked.stat().st_mode & 0o777
    os.symlink(marked, folder / "mine.json")                             # a link to a built-in recipe's marked copy
    assert any(u["file"] == "mine.json" for u in c.state()["recipeUnreadable"])
    assert c.save_recipe({"name": "Mine", "steps": [{"meas": "thd"}]}, if_exists="replace")["id"] == "mine"
    assert marked.read_bytes() == before and (marked.stat().st_mode & 0o777) == mode == 0o444
    assert not (folder / "mine.json").is_symlink() and c.recipe("mine")["name"] == "Mine"
    assert {"notes", "mine"} <= {r["id"] for r in c.recipes() if r["kind"] == "user"}


@pytest.mark.skipif(os.geteuid() == 0, reason="permissions don't hold for root")
def test_a_linked_recipe_whose_folder_cant_be_written_is_saved_in_place_or_refused_in_words(app):
    c, ctl, tmp, _ = app
    folder = Path(ctl.recipe_folder())
    ro = tmp / "read-only"
    ro.mkdir()
    f = ro / "ro.json"
    f.write_text(json.dumps({"format": "timbrescope-recipe", "version": 1, "name": "RO", "steps": [{"meas": "thd"}]}))
    os.symlink(f, folder / "ro.json")
    os.chmod(ro, 0o555)
    try:
        b = c.recipe("ro", raw=True)
        b["about"] = "Written in place."
        c.save_recipe(b, "ro")                                           # no file can go beside it: the file itself is written
        assert json.loads(f.read_text())["about"] == "Written in place." and (folder / "ro.json").is_symlink()
        assert sorted(x.name for x in ro.iterdir()) == ["ro.json"] and (f.stat().st_mode & 0o777) == 0o644
        os.chmod(f, 0o444)                                               # the file can't be written either: refused, in words
        b["about"] = "Not written."
        e = refused(c.save_recipe, b, "ro")
        assert (e.status, e.code) == (400, "bad_path") and str(ro) in e.message and "permission denied" in e.message
        assert json.loads(f.read_text())["about"] == "Written in place." and (folder / "ro.json").is_symlink()
    finally:
        os.chmod(ro, 0o755)
        os.chmod(f, 0o644)


# -- R2: one Timbrescope at a time -----------------------------------------------------------------------------------------------------
def headless_args(tmp_path, *more):
    return M._args(["--headless", "--demo", "--port", "0", "--projects-dir", str(tmp_path / "second"), *more])


def test_a_second_start_is_refused_naming_the_one_that_runs_and_how_to_quit_it(app, tmp_path, monkeypatch, capsys):
    c, ctl, tmp, srv = app
    c.new_project("On the bench")
    api_before = (tmp / "api.json").read_text()
    monkeypatch.setattr(M, "API_FILE", tmp / "api.json")
    monkeypatch.setattr(M, "CONFIG_DIR", tmp_path / "second-config")
    monkeypatch.setattr(M, "adopt_legacy_config", lambda: [])
    alerts = []
    monkeypatch.setattr(M, "_alert", lambda title, text: alerts.append((title, text)))
    built = []
    monkeypatch.setattr(M, "Controller", lambda *a, **k: built.append(1))        # nothing of a second app is made
    assert M.main(["--headless", "--demo", "--port", "0", "--projects-dir", str(tmp_path / "second")]) == M.ALREADY_RUNNING == 3
    err = capsys.readouterr().err
    assert f"pid {os.getpid()}, port {srv.port}, the project “On the bench” open" in err and "python -m app.client quit" in err
    assert "Timbrescope is already running" in err and "doesn't start" in err and alerts == [] and built == []
    assert (tmp / "api.json").read_text() == api_before and c.status()["demo"] is True       # the running one untouched
    log = (tmp_path / "second-config" / "events.log").read_text(encoding="utf-8")
    assert "app: A second start (pid " in log and "was refused: Timbrescope is already running" in log
    assert M.main(["--demo", "--port", "0"]) == 3                       # with the window: the same, in an alert as well
    assert len(alerts) == 1 and alerts[0][0] == "Timbrescope is already running" and f"port {srv.port}" in alerts[0][1]
    c.close_project()
    assert "no project open" in M._already_running_words(M._running_instance(tmp / "api.json", 0))


def test_a_stale_api_file_or_a_port_held_by_another_program_doesnt_stop_a_start(tmp_path):
    import http.server
    import socket
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()                                                         # nothing listens there now
    stale = tmp_path / "api.json"
    stale.write_text(json.dumps({"url": f"http://127.0.0.1:{port}", "token": "old", "pid": 1}))
    assert M._running_instance(stale, 0) is None and M._running_instance(stale, port) is None
    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)   # not Timbrescope
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        assert M._running_instance(tmp_path / "none.json", other.server_address[1]) is None
    finally:
        other.shutdown()
        other.server_close()


def test_a_timbrescope_on_the_port_that_the_api_file_doesnt_name_is_found_too(app, tmp_path):
    c, ctl, tmp, srv = app
    r = M._running_instance(tmp_path / "no-such-api.json", srv.port)
    assert r == {"pid": os.getpid(), "port": srv.port, "named": False, "project": None} or (r and r["pid"] is None)
    words = M._already_running_words(r)
    assert f"port {srv.port}" in words and "python -m app.client quit" not in words       # the API file isn't its: no client quit offered
    other = dict(json.loads((tmp / "api.json").read_text()), token="not its token")       # an API file naming its port, with another token
    (tmp_path / "wrong.json").write_text(json.dumps(other))
    assert M._running_instance(tmp_path / "wrong.json", 0)["named"] is False


def test_the_headless_app_refuses_to_start_beside_another_and_exits_3(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    first = subprocess.Popen([sys.executable, "-c", RUN_HEADLESS, str(tmp_path)], cwd=str(tmp_path), env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(400):
            if (tmp_path / "api.json").exists():
                break
            time.sleep(0.05)
        info = json.loads((tmp_path / "api.json").read_text())
        second = subprocess.run([sys.executable, "-c", RUN_HEADLESS, str(tmp_path)], cwd=str(tmp_path), env=env,
                                capture_output=True, text=True, timeout=60)
        assert second.returncode == 3, second.stdout + second.stderr
        assert f"pid {first.pid}, port {info['url'].rsplit(':', 1)[1]}, no project open" in second.stderr
        assert json.loads((tmp_path / "api.json").read_text()) == info                     # its API file left alone
        Client(info["url"], info["token"]).quit()
        first.communicate(timeout=60)
    finally:
        if first.poll() is None:
            first.kill()
    assert first.returncode == 0


# -- Opening Timbrescope.app while it runs: its window comes to the front (the usability review's R10) -----------------------
def test_the_front_route_says_whether_there_is_a_window_and_whether_it_came_forward(app):
    c, ctl, tmp, srv = app
    assert srv.front is None and c.window_front() == {"window": False, "front": False}     # headless: no window to show
    asked = []
    srv.front = lambda: asked.append(1) or True        # a window (stands in for _bring_to_front, which needs AppKit's loop)
    assert c.window_front() == {"window": True, "front": True} and asked == [1]
    srv.front = lambda: False                          # the window didn't get to it within its wait
    assert c.window_front() == {"window": True, "front": False}
    e = refused(c.request, "POST", "/api/v1/window/front", {"page": "thd"})
    assert (e.status, e.code) == (400, "bad_request") and e.body["allowed"] == [] and "takes no body" in e.message
    assert refused(c.request, "GET", "/api/v1/window/front").status == 405
    assert asked == [1] and not srv.quit_event.is_set()


def test_bringing_the_window_forward_shows_the_app_unminimises_the_window_and_activates():
    said = []

    class Stub:                                        # an NSApplication or NSWindow: answers what it is asked, records the rest
        def __init__(self, who, **state):
            self.who, self.state = who, state

        def __getattr__(self, name):
            if name in self.state:
                return lambda: self.state[name]
            return lambda *a: said.append((self.who, name) + a)
    assert M._front(Stub("app", isHidden=True), Stub("win", isMiniaturized=True)) is True
    assert said == [("app", "unhide_", None), ("win", "deminiaturize_", None), ("win", "makeKeyAndOrderFront_", None),
                    ("win", "orderFrontRegardless"), ("app", "activateIgnoringOtherApps_", True)]
    said.clear()
    assert M._front(Stub("app", isHidden=False), Stub("win", isMiniaturized=False)) is True
    assert said == [("win", "makeKeyAndOrderFront_", None), ("win", "orderFrontRegardless"), ("app", "activateIgnoringOtherApps_", True)]
    said.clear()
    assert M._front(Stub("app", isHidden=True), None) is False and said == []           # the window has closed: nothing done


def test_bringing_the_window_forward_waits_for_the_main_thread_a_while_only(monkeypatch, capsys):
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: threading.Thread(target=fn, args=a).start())   # a main thread that runs it
    monkeypatch.setattr(M, "_front_now", lambda: True)
    assert M._bring_to_front(5.0) is True
    monkeypatch.setattr(M, "_front_now", lambda: False)                                  # no window any more
    assert M._bring_to_front(5.0) is False

    def broken():
        raise RuntimeError("no window server")
    monkeypatch.setattr(M, "_front_now", broken)
    assert M._bring_to_front(5.0) is False and "To the front: RuntimeError: no window server" in capsys.readouterr().out
    queued = []
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: queued.append(fn))       # the main thread busy: not done in time
    t0 = time.monotonic()
    assert M._bring_to_front(0.3) is False and len(queued) == 1 and 0.25 < time.monotonic() - t0 < 3


@pytest.mark.parametrize("how", ["window", "headless", "self-test"])
def test_a_start_with_a_window_says_so_from_the_moment_its_api_answers(how, tmp_path, monkeypatch, capsys):
    """The route asked while the app is still starting (its API up, the analyzer connecting, the window not yet open): a
    start with a window answers window: true already, so Timbrescope.app opened then ends quietly, its window brought
    forward once it is up; a headless start, or a self-test (whose window stays hidden), answers window: false."""
    monkeypatch.setattr(M, "API_FILE", tmp_path / "api.json")
    monkeypatch.setattr(M, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(M, "adopt_legacy_config", lambda: [])
    monkeypatch.setattr(M, "_crash_log", lambda folder: None)
    fronted, seen = [], {}
    monkeypatch.setattr(M, "_bring_to_front", lambda timeout=3.0: fronted.append(1) or True)   # (AppKit's run loop isn't here)

    class Connecting(Controller):
        def connect(self, *a, **k):                    # the analyzer connecting: the API answers, the window isn't open yet
            if how != "self-test":
                seen["answer"] = Client(api_file=tmp_path / "api.json").window_front()
                args = M._args(["--front-if-running", "--demo", "--port", "0"])
                seen["second"] = M._second_start(args, tmp_path / "api.json", tmp_path / "second-config",
                                                 alert=lambda title, text: seen.setdefault("alerts", []).append(text))
            return super().connect(*a, **k)

    def opened(srv, *a):
        seen["front"] = srv.front
        return 0
    monkeypatch.setattr(M, "Controller", Connecting)
    monkeypatch.setattr(M, "_window", opened)
    monkeypatch.setattr(M, "_headless", opened)
    # (a self-test in this process: one shard of it; --smoke alone starts every shard, each a process of its own)
    argv = {"window": [], "headless": ["--headless"], "self-test": ["--smoke", "--smoke-shard", "start"]}[how]
    assert M.main(argv + ["--demo", "--port", "0", "--projects-dir", str(tmp_path / "projects")]) == 0
    if how == "window":
        assert seen["answer"] == {"window": True, "front": True} and seen["second"] == 0 and "alerts" not in seen
        assert fronted == [1, 1] and seen["front"] is M._bring_to_front
        assert "brought the window of the one running" in (tmp_path / "second-config" / "events.log").read_text(encoding="utf-8")
    elif how == "headless":
        assert seen["answer"] == {"window": False, "front": False} and seen["second"] == 3 and seen["front"] is None
        assert fronted == [] and "headless" in seen["alerts"][0] and "Cmd-Q" not in seen["alerts"][0]
    else:
        assert seen["front"] is None and fronted == [] and not (tmp_path / "api.json").exists()
    assert "Traceback" not in capsys.readouterr().err


def second_start(monkeypatch, api_file, config_dir, by_the_app=False):
    """main() as a second start would run it, pointed at the test's own API file: nothing of a second app is made."""
    monkeypatch.setattr(M, "API_FILE", api_file)
    monkeypatch.setattr(M, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(M, "adopt_legacy_config", lambda: [])
    monkeypatch.setattr(M, "_started_by_the_app", lambda: by_the_app)
    alerts, built = [], []
    monkeypatch.setattr(M, "_alert", lambda title, text: alerts.append((title, text)))
    monkeypatch.setattr(M, "Controller", lambda *a, **k: built.append(1))
    return alerts, built


def test_opening_the_app_while_it_runs_brings_its_window_forward_and_ends_quietly(app, tmp_path, monkeypatch, capsys):
    c, ctl, tmp, srv = app
    c.new_project("On the bench")
    api_before = (tmp / "api.json").read_text()
    asked = []
    srv.front = lambda: asked.append(1) or True
    alerts, built = second_start(monkeypatch, tmp / "api.json", tmp_path / "second-config")
    assert M.main(["--front-if-running", "--demo", "--port", "0", "--projects-dir", str(tmp_path / "second")]) == 0
    out = capsys.readouterr()
    who = f"pid {os.getpid()}, port {srv.port}"
    assert out.out.strip() == f"Timbrescope is already running ({who}): its window was brought to the front, and this start ends."
    assert out.err == "" and alerts == [] and built == [] and asked == [1]
    assert (tmp / "api.json").read_text() == api_before and c.project()["name"] == "On the bench"   # the running one untouched
    log = (tmp_path / "second-config" / "events.log").read_text(encoding="utf-8")
    assert f"app: A second start (pid {os.getpid()}) brought the window of the one running ({who}) to the front, and ended." in log
    assert "refused" not in log
    monkeypatch.setattr(M, "_started_by_the_app", lambda: True)          # a Timbrescope.app built before the option: its launcher
    assert M.main(["--demo", "--port", "0"]) == 0 and asked == [1, 1] and alerts == []
    monkeypatch.setattr(M, "_started_by_the_app", lambda: False)         # from the command line: refused as ever, nothing asked
    assert M.main(["--demo", "--port", "0"]) == 3 and asked == [1, 1] and len(alerts) == 1
    assert f"({who}, the project “On the bench” open)" in alerts[0][1] and "Quit in its window (Cmd-Q)" in alerts[0][1]
    assert M.main(["--front-if-running", "--headless", "--demo", "--port", "0"]) == 3      # headless wins: refused, no alert
    assert asked == [1, 1] and len(alerts) == 1 and built == []
    assert "was refused: Timbrescope is already running" in (tmp_path / "second-config" / "events.log").read_text(encoding="utf-8")


def test_opening_the_app_while_it_runs_headless_or_cant_come_forward_is_refused(app, tmp_path, monkeypatch, capsys):
    from app import server as S
    c, ctl, tmp, srv = app
    alerts, built = second_start(monkeypatch, tmp / "api.json", tmp_path / "second-config")
    args = ["--front-if-running", "--demo", "--port", "0", "--projects-dir", str(tmp_path / "second")]
    assert M.main(args) == 3                                             # headless: no window to bring forward, and it says so
    err = capsys.readouterr().err
    assert f"Timbrescope is already running (pid {os.getpid()}, port {srv.port}, headless, no project open), so this one doesn't start" in err
    assert "Quit that one first: Ctrl-C where it runs headless or python -m app.client quit, which reaches it through" in err
    assert "Cmd-Q" not in err and len(alerts) == 1 and alerts[0][1] == err.strip() and built == []
    srv.front = lambda: False                                            # a window that didn't come forward within its wait
    assert M.main(args) == 3 and len(alerts) == 2 and "Quit in its window (Cmd-Q)" in alerts[1][1]
    assert f"(pid {os.getpid()}, port {srv.port}, no project open)" in alerts[1][1]                  # not said to be headless
    asked = []
    srv.front = lambda: asked.append(1) or True
    monkeypatch.setattr(S, "ROUTES", [r for r in S.ROUTES if r[2] != "post_window_front"])     # one older than the request: 404
    assert M.main(args) == 3 and len(alerts) == 3 and asked == []
    monkeypatch.undo()
    alerts, built = second_start(monkeypatch, tmp_path / "wrong.json", tmp_path / "second-config")
    (tmp_path / "wrong.json").write_text(json.dumps(dict(json.loads((tmp / "api.json").read_text()), token="not its token")))
    assert M.main(args) == 3 and len(alerts) == 1 and asked == []        # found only by its port: it can't be asked
    assert c.window_front() == {"window": True, "front": True} and asked == [1]


def launcher_in(folder: Path, bundle: str = "Timbrescope.app", body: str = "") -> Path:
    """A stand-in Timbrescope.app: its launcher, a bash script at Contents/MacOS/Timbrescope."""
    exe = folder / bundle / "Contents" / "MacOS" / "Timbrescope"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/bash\n" + body)
    exe.chmod(0o755)
    return exe


def test_a_start_is_told_as_timbrescope_app_s_by_its_parent_and_the_launcher_passes_the_option(monkeypatch, tmp_path):
    assert M._args([]).front_if_running is False and M._args(["--front-if-running"]).front_if_running is True
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_app", ROOT / "scripts" / "make_app.py")
    make_app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_app)
    assert '"$REPO/.venv/bin/python" -m app --front-if-running "$@" >>"$LOG" 2>&1' in make_app.LAUNCHER
    one, spaced = launcher_in(tmp_path / "Applications"), launcher_in(tmp_path / "My Apps", "Timbrescope 2.app")
    seen = []
    for command, want in ((f"/bin/bash {one}\n", True), (f"/bin/bash {spaced}\n", True),       # a double-click (spaces kept)
                          (f"/bin/bash {one} -psn_0_123\n", True),                                  # with an argument
                          (f"zsh -c : {one}; python -m app\n", False),           # a shell whose text only names the path
                          (f"/bin/bash /some/script.sh {one}\n", False),         # another script, given it as an argument
                          (f"/bin/bash {one}.old\n", False),
                          ("/bin/bash /nowhere/Timbrescope.app/Contents/MacOS/Timbrescope\n", False),   # no such launcher
                          (f"{one}\n", False), ("-zsh\n", False), ("/usr/bin/python3 -m pytest\n", False), ("", False)):
        monkeypatch.setattr(M.subprocess, "run", lambda argv, **k: (seen.append(argv), types.SimpleNamespace(stdout=command))[1])
        assert M._started_by_the_app() is want, command
    assert seen[0] == ["ps", "-o", "command=", "-p", str(os.getppid())]

    def fails(argv, **k):
        raise OSError("no ps")
    monkeypatch.setattr(M.subprocess, "run", fails)
    assert M._started_by_the_app() is False


ASK_THE_PARENT = r'''
import json, os, subprocess
import app.__main__ as M
parent = subprocess.run(["ps", "-o", "command=", "-p", str(os.getppid())], capture_output=True, text=True).stdout.strip()
print(json.dumps({"app": M._started_by_the_app(), "parent": parent}))
'''


def test_the_launcher_is_told_by_what_ps_says_of_the_parent_however_the_start_is_wrapped(tmp_path):
    """As on the Mac: a start whose parent is a stand-in bundle's launcher is told as Timbrescope.app's; one whose parent is
    a shell that only names the launcher's path in its command text is not."""
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    (tmp_path / "ask.py").write_text(ASK_THE_PARENT)
    ask = f'"{sys.executable}" "{tmp_path / "ask.py"}"'
    exe = launcher_in(tmp_path / "My Apps", "Timbre scope.app", ask + "\ncode=$?\nexit $code\n")      # (as the launcher: more after)
    got = subprocess.run([str(exe)], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
    said = json.loads(got.stdout)
    assert said == {"app": True, "parent": f"/bin/bash {exe}"}, got.stdout + got.stderr
    got = subprocess.run(["/bin/zsh", "-c", f": '{exe}'; {ask}; :"], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
    said = json.loads(got.stdout)
    assert said["app"] is False and said["parent"].startswith("/bin/zsh -c") and str(exe) in said["parent"], got.stdout + got.stderr


RUN_SECOND = r'''
import os, sys, pathlib
tmp = pathlib.Path(sys.argv[1])
import app.__main__ as M
M.CONFIG_DIR = tmp / "config-second"
M.API_FILE = tmp / "api.json"
M.adopt_legacy_config = lambda: []
M._alert = lambda title, text: (tmp / "alert.txt").write_text(title + "\n" + text)
M._window = lambda *a, **k: 99                         # (never a window from a test, whatever happens)
code = M.main(["--front-if-running", "--demo", "--no-connect", "--port", "0", "--projects-dir", str(tmp / "second")])
sys.stdout.flush(); sys.stderr.flush()
os._exit(code)
'''


def test_timbrescope_app_opened_beside_a_headless_app_is_refused_saying_it_runs_headless(tmp_path):
    """Two processes, as on the Mac: the first headless; the second as Timbrescope.app starts it, asking over HTTP."""
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    first = subprocess.Popen([sys.executable, "-c", RUN_HEADLESS, str(tmp_path)], cwd=str(tmp_path), env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(400):
            if (tmp_path / "api.json").exists():
                break
            time.sleep(0.05)
        info = json.loads((tmp_path / "api.json").read_text())
        assert not info["url"].endswith(":8403")
        second = subprocess.run([sys.executable, "-c", RUN_SECOND, str(tmp_path)], cwd=str(tmp_path), env=env,
                                capture_output=True, text=True, timeout=60)
        assert second.returncode == 3, second.stdout + second.stderr
        assert f"(pid {first.pid}, port {info['url'].rsplit(':', 1)[1]}, headless, no project open)" in second.stderr
        alert = (tmp_path / "alert.txt").read_text()
        assert alert.startswith("Timbrescope is already running\n") and "headless" in alert and "Cmd-Q" not in alert
        assert json.loads((tmp_path / "api.json").read_text()) == info                     # its API file left alone
        assert Client(info["url"], info["token"]).window_front() == {"window": False, "front": False}
        Client(info["url"], info["token"]).quit()
        first.communicate(timeout=60)
    finally:
        if first.poll() is None:
            first.kill()
    assert first.returncode == 0


# -- R10: asking before quitting while something plays --------------------------------------------------------------------------------
def test_closing_the_window_while_a_measurement_runs_asks_first(app):
    c, ctl, tmp, srv = app
    device_project(c, ctl)
    why = {"cause": None, "system": False, "how": None}
    assert c.request("GET", "/api/v1/quit/ask") == {"ask": False, "question": None, "asked": None}
    asks = two_steps("Asks")
    asks["steps"][0]["ask"] = "Connect the line stage."
    job = c.run_recipe(c.save_recipe(asks)["id"], show=False)
    assert ctl.wait_job(job["id"], 30)["state"] == "waiting"
    q = c.request("GET", "/api/v1/quit/ask")
    assert q["ask"] is True and q["question"] == ("A measurement is running. Quit anyway? The outputs go silent and the run "
                                                  "is saved as cancelled.") and q["asked"] is None
    rev = c.state()["rev"]
    assert M._closing(ctl, why) is False                                 # the red button or Cmd-W: called off, the window asks
    st = c.state(after=rev, timeout=5)
    assert st["quitAsk"]["question"] == q["question"] and ctl._stopping is None and ctl.jobs[job["id"]].state == "waiting"
    assert c.request("POST", "/api/v1/quit/answer", {"answer": "keep"}) == {"quitting": False}
    assert c.state()["quitAsk"] is None and ctl.jobs[job["id"]].state == "waiting" and not srv.quit_event.is_set()
    why.update(how="Quit")
    assert M._closing(ctl, why) is False and c.state()["quitAsk"] is not None    # Quit (Cmd-Q, the Dock) asks the same
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/quit/answer", {"answer": "maybe"})
    assert e.value.code == "bad_request"
    called = []
    srv.on_quit = lambda: called.append(True)
    assert c.request("POST", "/api/v1/quit/answer", {"answer": "quit"}) == {"quitting": True}
    assert srv.quit_event.wait(5) and called == [True]
    M._shut_down(ctl, srv, "the window's run loop stopped", 0)
    assert ctl.jobs[job["id"]].state == "cancelled"
    log = (tmp / "cfg" / "events.log").read_text(encoding="utf-8")
    assert "Asked to quit (the window's close button or Cmd-W) while a measurement was running: the window asks first" in log
    assert "Kept running: Keep running was chosen in the window" in log
    assert "Stopping: Quit was chosen in the window while a measurement was running" in log


def test_closing_again_while_asked_a_logout_or_nothing_playing_never_waits(app):
    c, ctl, tmp, srv = app
    device_project(c, ctl)
    why = {"cause": None, "system": False, "how": None}
    c.live_start("thd")
    assert c.request("GET", "/api/v1/quit/ask")["question"] == "A tone is playing. Quit anyway? The outputs go silent."
    assert M._closing(ctl, why) is False                                 # live mode plays: asked
    assert M._closing(ctl, why) is None and ctl._stopping == "the window was closed"     # closed again while asked: it goes
    c.live_stop()


def test_the_question_follows_what_plays_and_a_new_measurement_is_asked_about_again(app):
    """Asked while the tone played, then the tone stopped unanswered: the question is taken back, and a later close
    during a measurement asks again, in the measurement's words. Still out when what plays changes, it is reworded."""
    c, ctl, tmp, srv = app
    device_project(c, ctl)
    why = {"cause": None, "system": False, "how": None}
    c.live_start("thd")
    assert M._closing(ctl, why) is False
    for _ in range(100):                                                 # (the state takes it on a thread of its own)
        if c.state()["quitAsk"] is not None:
            break
        time.sleep(0.02)
    assert c.state()["quitAsk"]["question"] == ctl.QUIT_TONE_QUESTION
    c.live_stop()
    assert c.state()["quitAsk"] is None and c.request("GET", "/api/v1/quit/ask")["asked"] is None    # taken back
    asks = two_steps("Asks")
    asks["steps"][0]["ask"] = "Connect the line stage."
    job = c.run_recipe(c.save_recipe(asks)["id"], show=False)
    assert ctl.wait_job(job["id"], 30)["state"] == "waiting"
    assert M._closing(ctl, why) is False and ctl._stopping is None       # asked again, not taken as the earlier answer
    assert ctl.quit_ask["question"] == ctl.QUIT_JOB_QUESTION
    with ctl.lock:                                                       # out with the tone's words when a measurement plays
        ctl.quit_ask = {"n": 99, "question": ctl.QUIT_TONE_QUESTION}
        ctl._bump()
    assert ctl.quit_ask == {"n": 99, "question": ctl.QUIT_JOB_QUESTION}  # reworded, still the same question
    assert M._closing(ctl, why) is None and ctl._stopping == "the window was closed"     # closing again is the answer
    c.cancel(job["id"])
    ctl.wait_job(job["id"], 30)
    assert ctl.quit_ask is None                                          # nothing plays: taken back


def test_a_logout_never_asks_and_closing_with_nothing_playing_goes_at_once(app):
    c, ctl, tmp, srv = app
    device_project(c, ctl)
    c.live_start("thd")
    assert M._closing(ctl, {"cause": "the Mac is restarting", "system": True, "how": "Quit"}) is None
    assert ctl._stopping == "the Mac is restarting" and ctl.quit_ask is None
    c.live_stop()


def test_closing_with_nothing_playing_goes_at_once(app):
    c, ctl, tmp, srv = app
    assert ctl.quit_question() is None
    assert M._closing(ctl, {"cause": None, "system": False, "how": None}) is None and ctl._stopping == "the window was closed"


def test_a_busy_app_is_found_running_though_it_can_t_say_its_project_in_time(app):
    """The app's lock held (a long call under way): the index still answers, so the start is refused all the same."""
    c, ctl, tmp, srv = app
    c.new_project("Busy")
    with ctl.lock:
        r = M._running_instance(tmp / "api.json", 0)
    assert r == {"pid": os.getpid(), "port": srv.port, "named": True, "project": None}
    words = M._already_running_words(r)
    assert f"(pid {os.getpid()}, port {srv.port})" in words and "python -m app.client quit" in words


class _Shard:
    """A shard's process as python -m app --smoke starts it, stood in for: it writes its result as the window would have
    posted it (the steps, ok or not) and its output, and ends with its exit code."""
    failing: set = set()

    def __init__(self, cmd, stdout=None, **kw):
        type(self).started.append(cmd)
        name, report = cmd[cmd.index("--smoke-shard") + 1], cmd[cmd.index("--smoke-report") + 1]
        ok = name not in self.failing
        steps = [{"name": "set up: a project", "ok": True, "ms": 300, "detail": ""},
                 dict({"name": name + ": a step", "ok": ok, "ms": 2500}, **({"detail": "fine"} if ok else {"error": "it broke"}))]
        Path(report).write_text(json.dumps({"report": {"mode": "demo", "done": True, "ok": ok, "steps": steps, "errors": []}}), encoding="utf-8")
        stdout.write("the window's own output\n")
        self.code = 0 if ok else 1

    def poll(self):
        return self.code

    def wait(self):
        return self.code

    def kill(self):
        pass


@pytest.mark.parametrize("failing", [set(), {"two"}])
def test_the_self_test_runs_its_shards_at_once_and_says_each_one_s_steps_then_one_result(failing, monkeypatch, capsys):
    """python -m app --smoke: every shard at once, each a process of its own (python -m app --smoke --smoke-shard NAME,
    this same code), their steps grouped by shard with how fast each one's analyzer ran, then one result line (the
    failures with their shard), the wall time and each shard's; 0 only if every shard passed, and a failing shard's
    output kept and said where."""
    monkeypatch.setattr(M, "SMOKE_SHARDS", {"one": 64.0, "two": 1.0})
    monkeypatch.setattr(_Shard, "failing", failing)
    monkeypatch.setattr(_Shard, "started", [], raising=False)
    monkeypatch.setattr(M.subprocess, "Popen", _Shard)
    assert M.main(["--smoke"]) == (1 if failing else 0)
    out = capsys.readouterr().out
    cmds = _Shard.started
    assert [c[c.index("--smoke-shard") + 1] for c in cmds] == ["one", "two"]
    assert all(c[0] == sys.executable and c[1:4] == ["-m", "app", "--smoke"] and "--smoke-timeout" in c for c in cmds)
    one, two = out.index("Shard one (the simulated analyzer 64 times faster)"), out.index("Shard two (real time)")
    assert one < out.index("  ok   one: a step") < two < out.index("two: a step")
    assert out.count("set up: a project") == 2
    assert re.search(r"Wall time [\d.]+ s · one [\d.]+ s, two [\d.]+ s", out)
    if failing:
        assert "  FAIL two: a step" in out and "Self-test FAILED (demo), in 1 of 2 shards:\n  two: two: a step: it broke" in out
        kept = re.search(r"its whole output: (\S+two\.log)", out).group(1)
        assert Path(kept).read_text(encoding="utf-8") == "the window's own output\n" and "    | the window's own output" in out
        import shutil
        shutil.rmtree(Path(kept).parent, ignore_errors=True)
    else:
        assert "Self-test passed (demo)" in out and "FAIL" not in out and "its whole output" not in out


def test_a_shard_of_the_self_test_is_named_and_only_of_the_demo(capsys):
    """--smoke-shard takes the shards' names only, and isn't a part of --smoke-hw or --smoke-serial."""
    with pytest.raises(SystemExit):
        M._args(["--smoke-shard", "no-such-shard"])
    assert "invalid choice" in capsys.readouterr().err
    assert M.main(["--smoke-hw", "--smoke-shard", "start"]) == 2 and M.main(["--smoke", "--smoke-serial", "--smoke-shard", "start"]) == 2
    assert "--smoke-shard is a shard of the demo self-test" in capsys.readouterr().err
    a = M._args(["--smoke", "--smoke-serial"])
    assert a.smoke_serial and a.smoke_shard is None and a.smoke_timeout is None


@pytest.mark.parametrize("argv, said", [
    (["--smoke-serial"], "give --smoke --smoke-serial"),
    (["--smoke-serial", "--demo"], "give --smoke --smoke-serial"),
    (["--smoke-hw", "--smoke-serial"], "give --smoke --smoke-serial"),
    (["--smoke-timeout", "60"], "--smoke-timeout belongs to a self-test"),
    (["--smoke-report", "r.json"], "--smoke-report belongs to a self-test")])
def test_an_option_of_the_self_test_without_it_ends_at_once_and_opens_nothing(argv, said, monkeypatch, capsys):
    """Passed over, it would start the ordinary app, which connects to the analyzer: a usage error instead, before a
    store, a controller or a look for a running app."""
    def never(*a, **k):
        raise AssertionError("the app went on to start")
    for name in ("Store", "Controller", "AppServer", "_second_start", "adopt_legacy_config", "_smoke_parallel", "_crash_log"):
        monkeypatch.setattr(M, name, never)
    with pytest.raises(SystemExit) as e:
        M.main(argv)
    err = capsys.readouterr().err
    assert e.value.code == 2 and said in err and "usage: python -m app" in err


def test_the_self_test_s_documented_commands_are_taken():
    for argv in (["--smoke"], ["--smoke", "--smoke-serial"], ["--smoke", "--smoke-serial", "--smoke-timeout", "9"],
                 ["--smoke", "--smoke-timeout", "9"], ["--smoke-shard", "report"], ["--smoke-hw", "--smoke-timeout", "9"],
                 ["--smoke", "--smoke-shard", "start", "--smoke-timeout", "9", "--smoke-report", "r.json"]):
        assert M._args(argv)


class _Running:
    """A shard's process that runs until it is told to stop: told (SIGTERM, as the runner passes a stop on), it writes how
    far it got, as the window would have posted it, into its result file, clears away the folder it made in its TMPDIR,
    and ends; killed, it just ends. The first one to be looked at asks the runner itself to stop (`signal`)."""
    signal = signal.SIGTERM
    told: list = []
    looked = False

    def __init__(self, cmd, stdout=None, env=None, **kw):
        self.name, self.report = cmd[cmd.index("--smoke-shard") + 1], cmd[cmd.index("--smoke-report") + 1]
        self.own = Path(env["TMPDIR"]) / ("qa403-smoke-" + self.name)
        self.own.mkdir()                                   # as a shard's mkdtemp makes its throwaway folder
        self.code = None

    def poll(self):
        if not _Running.looked:
            _Running.looked = True
            if _Running.signal == signal.SIGINT:           # Ctrl-C, as Python raises it (a test worker may ignore the signal)
                raise KeyboardInterrupt
            os.kill(os.getpid(), _Running.signal)          # SIGTERM to the runner
        return self.code

    def send_signal(self, sig):
        type(self).told.append((self.name, sig))
        steps = [{"name": "set up: a project", "ok": True, "ms": 300, "detail": ""}]
        Path(self.report).write_text(json.dumps({"report": {"mode": "demo", "done": False, "ok": None, "steps": steps, "errors": [], "visibility": "hidden"}}), encoding="utf-8")
        self.own.rmdir()
        self.code = 1

    def wait(self):
        return self.code

    def kill(self):
        self.code = -9


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_the_self_test_stopped_stops_its_shards_says_how_far_they_got_and_leaves_nothing_behind(sig, monkeypatch, capsys, tmp_path):
    """Ctrl-C, or SIGTERM to python -m app --smoke: every shard still running is told to stop as that signal tells the app
    (SIGTERM: it says how far it got and clears its folder away), then the runner says how far each got and that it was
    stopped, removes its own folder (the shards' throwaway folders were made inside it: TMPDIR), exits 1, and gives its
    signals back as they were."""
    monkeypatch.setattr(M, "SMOKE_SHARDS", {"one": 64.0, "two": 1.0})
    monkeypatch.setattr(_Running, "signal", sig)
    monkeypatch.setattr(_Running, "told", [])
    monkeypatch.setattr(_Running, "looked", False)
    monkeypatch.setattr(M.subprocess, "Popen", _Running)

    def mkdtemp(prefix=""):                                  # the runner's own folder, where it can be seen
        (tmp_path / prefix).mkdir()
        return str(tmp_path / prefix)
    monkeypatch.setattr(M.tempfile, "mkdtemp", mkdtemp)
    before = signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)
    assert M.main(["--smoke"]) == 1
    out = capsys.readouterr().out
    assert sorted(_Running.told) == [("one", signal.SIGTERM), ("two", signal.SIGTERM)]
    words = M.SIGNAL_WORDS[sig]
    assert f"Stopping: {words}; telling the 2 shards still running to stop" in out
    assert "Shard one (the simulated analyzer 64 times faster)" in out and "Self-test didn't finish; it got this far" in out
    assert f"Self-test stopped (demo): {words}, with 2 of 2 shards not through:\n  one: stopped with the rest ({words})\n  two: stopped with the rest ({words})" in out
    assert "its whole output" not in out and list(tmp_path.iterdir()) == []          # nothing left behind
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before


def test_a_shard_whose_steps_passed_but_whose_window_reported_an_error_says_so():
    """A shard's every step passed, yet its window reported an error outside them: the result line says that, not that
    it didn't finish; one stopped for its time, one stopped with the rest and one that ended with an error of its own say
    so too."""
    ok = [{"name": "a step", "ok": True, "ms": 10}]
    rep = {"done": True, "ok": False, "steps": ok, "errors": ["render: TypeError: x is undefined", "another"]}
    assert M._shard_failure(rep, {"code": 1}) == "every step passed, but the window reported an error outside them: render: TypeError: x is undefined (and 1 more)"
    assert M._shard_failure({"done": True, "ok": True, "steps": ok, "errors": []}, {"code": 3}) == "every step passed, but its process ended with exit 3"
    assert M._shard_failure({"done": False, "steps": ok}, {"code": 1}) == "didn't finish"
    assert M._shard_failure(None, {"code": -9, "killed": True}) == "stopped, it took too long"
    assert M._shard_failure(None, {"code": 1, "stopped": True}, "Ctrl-C (SIGINT)") == "stopped with the rest (Ctrl-C (SIGINT))"
    assert M._shard_failure(None, {"code": 1}) == "no result (the window never reported; exit 1)"
    bad = {"done": True, "ok": False, "steps": ok + [{"name": "b", "ok": False, "error": "it broke"}], "errors": ["x"]}
    assert M._shard_failure(bad, {"code": 1}) == "b: it broke"


def test_the_analyzer_s_self_test_keeps_its_own_time():
    """--smoke-hw is as it was: the whole of it may take 900 s unless told otherwise; the demo's sequence in one window
    (--smoke-serial) 1500 s, a shard 300 s; --smoke-timeout is each one's own."""
    assert M._smoke_timeout(M._args(["--smoke-hw"]), "hw") == 900.0
    assert M._smoke_timeout(M._args(["--smoke", "--smoke-serial"]), "demo") == 1500.0
    assert M._smoke_timeout(M._args(["--smoke-shard", "start"]), "demo") == 300.0
    assert M._smoke_timeout(M._args(["--smoke-hw", "--smoke-timeout", "60"]), "hw") == 60.0
