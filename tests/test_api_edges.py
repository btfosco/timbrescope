"""The API at its edges: what a refused call leaves behind, a report while another caller changes the project, the
relock measurement leaving the rest of the API free, the WAV's scale, the client's bodies and paths, values of the wrong
kind, a chunked body, and the alerts' kinds. Demo only (the simulated analyzer), never port 8403."""
import http.client
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from app import report as RP                                         # noqa: E402
from app.client import Client, ClientError                           # noqa: E402
from app.controller import ApiError, Controller                      # noqa: E402
from app.server import AppServer                                     # noqa: E402
from app.store import Store                                          # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BY = "the API edge tests"


def make(tmp_path, **fields):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    ctl.new_project("Project A", dict({"dut": "none"}, **fields))
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -20.0}})
    ctl.connect()
    confirm(ctl)
    return ctl


def confirm(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by=BY)


@pytest.fixture
def ctl(tmp_path):
    c = make(tmp_path)
    yield c
    c.shutdown()


@pytest.fixture
def app(tmp_path):
    ctl = make(tmp_path)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    yield Client(srv.url, srv.token), ctl, srv, tmp_path
    ctl.shutdown()
    srv.stop()


def thd_run(ctl):
    j = ctl.run("thd", show=False)
    j = ctl.wait_job(j["id"], 120)
    assert j["state"] == "done", j
    return j["runIds"]


def refused(f, *a, **kw):
    with pytest.raises(ApiError) as e:
        f(*a, **kw)
    return e.value.status, e.value.code


# -- api-1: a report holds its project open --------------------------------------------------------------------------------
def test_a_report_being_written_keeps_its_project_open_and_its_log_line(ctl, monkeypatch, tmp_path):
    ids = thd_run(ctl)
    pa = ctl.project_info()["path"]
    go, writing = threading.Event(), threading.Event()
    write = RP._write

    def slow(book, job, toc):
        if not book.dry:
            writing.set()
            assert go.wait(60)
        return write(book, job, toc)

    monkeypatch.setattr(RP, "_write", slow)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", RP.make_report(ctl, "pdf", run_ids=ids)))
    t.start()
    try:
        assert writing.wait(60)
        assert refused(ctl.close_project) == (409, "busy")
        assert refused(ctl.new_project, "Project B", {"dut": "none"}) == (409, "busy")
        assert refused(ctl.save_project_as, "Copy of A") == (409, "busy")
        assert sorted(os.listdir(tmp_path / "data")) == ["Project A.qa403"]       # nothing made by a refused call
    finally:
        go.set()
        t.join(120)
    assert Path(out["r"]["files"][0]).name == "report.pdf"
    assert ctl.project_info()["path"] == pa
    assert ctl.log()[-1]["text"] == "Report: report.pdf"
    ctl.close_project()                                # free again once it is written
    assert ctl.reports_writing == 0


# -- api-2: a refused Save As or import leaves nothing on disk -------------------------------------------------------------
def test_save_as_and_import_refused_while_a_job_waits_leave_nothing_behind(tmp_path):
    ctl = make(tmp_path, dut="device", load=8.0)
    try:
        ctl.patch_settings({"zout": {"load2": 4.0, "pts": "1", "fft": 8192}})
        job = ctl.run("zout")
        for _ in range(100):
            if ctl.wait_job(job["id"], 1)["state"] == "waiting":
                break
        assert ctl.job.state == "waiting"
        zipped = tmp_path / "exp.zip"
        ctl.export_project(str(zipped))
        before = sorted(os.listdir(tmp_path / "data"))
        assert refused(ctl.save_project_as, "Copy while busy") == (409, "busy")
        assert refused(ctl.import_project, str(zipped)) == (409, "busy")
        assert sorted(os.listdir(tmp_path / "data")) == before
        ctl.cancel_job(job["id"])
        ctl.wait_job(job["id"], 30)
        assert ctl.save_project_as("Copy while busy")["name"] == "Copy while busy"     # the name was never taken
    finally:
        ctl.shutdown()


# -- api-3: what 1.0 in a run's WAV stands for -----------------------------------------------------------------------------
def test_a_runs_wav_is_volts_at_the_device_as_the_docs_say(ctl):
    ctl.patch_settings({"path": {"extL": -20.0, "extR": -20.0}, "thd": {"level": -20.0, "range": 6}})
    confirm(ctl)
    rid = thd_run(ctl)[0]
    wav, _ = ctl.run_audio(rid)
    i = 12
    while wav[i:i + 4] != b"data":
        i += 8 + int.from_bytes(wav[i + 4:i + 8], "little")
    n = int.from_bytes(wav[i + 4:i + 8], "little")
    x = np.frombuffer(wav[i + 8:i + 8 + n], dtype="<f4").reshape(-1, 2)[:, 0].astype(float)
    rms_db = 20 * math.log10(np.sqrt(np.mean(x ** 2)))
    assert rms_db == pytest.approx(0.0, abs=0.5)       # -20 dBV at the analyzer, 0 dBV at the device behind the probe
    doc = (ROOT / "docs" / "api.md").read_text()
    assert "1.0 for 1 V at the analyzer's input" not in doc
    assert "run's rate, 1.0 for 1 V at the device" in doc


def test_every_text_on_the_wavs_scale_says_1_v_at_the_device():
    """The run's WAV and the live recording are both stored with the gain before the inputs taken out (api-3): every
    text that says what 1.0 stands for says at the device, none says at the analyzer's input."""
    assert "1.0 = 1 V at the device" in Client.run_audio.__doc__
    guide = json.loads((ROOT / "app" / "ui" / "help.json").read_text())
    said = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and "WAV" in x and ("1.0 in the file" in x or "1.0 for one volt" in x):
            said.append(x)

    walk(guide)
    assert len(said) == 2 and all("at the device" in x and "1 V at the inputs (" not in x for x in said), said
    assert "1.0 = 1 V at the device'" in (ROOT / "app" / "ui" / "js" / "main.js").read_text()
    for path in ("app/client.py", "app/controller.py", "app/server.py", "docs/api.md"):
        text = (ROOT / path).read_text()
        assert "1.0 = 1 V at the input)" not in text and "1.0 for 1 V at the analyzer's input" not in text, path


# -- api-4: the relock leaves the API free, and Outputs off stops it -------------------------------------------------------
def _no_reconnect(ctl, monkeypatch):
    # the simulated analyzer stays: never a real one; each call a change of rate (since 0.53.0 the relock is timed from it,
    # after the clock is held at the other rate, not held here)
    monkeypatch.setattr(ctl, "connect", lambda **kw: setattr(ctl.qa, "rate_changed_at", time.monotonic()))
    ctl.RELOCK_AWAY_S = 0.0


def test_the_relock_leaves_the_api_free_and_outputs_off_stops_it(ctl, monkeypatch):
    _no_reconnect(ctl, monkeypatch)
    ctl.settings["analyzer"]["demo"] = False
    confirm(ctl)                                                       # a confirmation is the analyzer's it was given on
    ctl.RELOCK_STEADY_N, ctl.RELOCK_POLL_S, ctl.RELOCK_MAX_S = 10_000, 0.05, 20.0      # never steady: it reads until stopped
    reading = threading.Event()
    rec = ctl.qa.record

    def record(*a, **kw):
        reading.set()
        return rec(*a, **kw)

    monkeypatch.setattr(ctl.qa, "record", record)
    out = {}

    def relock():
        try:
            out["r"] = ctl.measure_relock(by=BY)
        except ApiError as e:
            out["e"] = (e.status, e.code)

    t = threading.Thread(target=relock)
    t.start()
    assert reading.wait(20)
    answered = {}
    s = threading.Thread(target=lambda: answered.setdefault("status", ctl.status()))
    s.start()
    s.join(3)
    assert "status" in answered, "the API stalled while the relock was measured"
    assert refused(ctl.run, "thd") == (409, "busy")
    off = {}
    o = threading.Thread(target=lambda: off.setdefault("r", ctl.outputs_off()))
    o.start()
    o.join(3)
    assert "r" in off, "Outputs off didn't answer while the relock was measured"
    t.join(10)
    assert not t.is_alive() and out.get("e") == (409, "relock_stopped")
    assert "the relock measurement stopped" in ctl.log()[-1]["text"]
    assert ctl._relocking is None
    ctl.settings["analyzer"]["demo"] = True
    confirm(ctl)
    thd_run(ctl)                                                         # the analyzer free again


# -- api-r1-1 and api-r1-3: while the relock is measured the state says its tone plays, and a settings change puts no wait back
def _relock_reading(ctl, monkeypatch, steady_n=10_000, gate=None):
    _no_reconnect(ctl, monkeypatch)
    ctl.settings["analyzer"]["demo"] = False
    confirm(ctl)                                                       # a confirmation is the analyzer's it was given on
    ctl.RELOCK_STEADY_N, ctl.RELOCK_POLL_S, ctl.RELOCK_MAX_S = steady_n, 0.05, 20.0
    ctl.RELOCK_STEADY_S = 0.1                                          # (steady over a tenth of a second here, not 10 s)
    reading = threading.Event()
    rec = ctl.qa.record

    def record(*a, **kw):
        if reading.is_set() and gate is not None:      # the second reading waits for the test
            assert gate.wait(20)
        reading.set()
        return rec(*a, **kw)

    monkeypatch.setattr(ctl.qa, "record", record)
    out = {}

    def relock():
        try:
            out["r"] = ctl.measure_relock(by=BY)
        except ApiError as e:
            out["e"] = (e.status, e.code)

    t = threading.Thread(target=relock)
    t.start()
    assert reading.wait(20)
    return t, out


def test_while_the_relock_is_measured_its_tone_is_said_and_outputs_off_says_it_stopped_it(ctl, monkeypatch):
    t, out = _relock_reading(ctl, monkeypatch)
    try:
        assert ctl.status()["armed"] is True
        assert ctl.status()["outputOn"] == "relock · 1000 Hz · -10.0 dBV"
        off = ctl.outputs_off()
    finally:
        ctl.outputs_off()
        t.join(10)
    assert off["relock"] is True and off["outputOn"] is None
    assert out.get("e") == (409, "relock_stopped")
    assert ctl.status()["outputOn"] is None
    assert ctl.outputs_off()["relock"] is False                        # nothing left to stop
    ctl.settings["analyzer"]["demo"] = True


def test_a_wait_setting_changed_during_the_relock_puts_no_wait_on_its_readings(ctl, monkeypatch):
    gate = threading.Event()
    t, out = _relock_reading(ctl, monkeypatch, steady_n=3, gate=gate)
    try:
        assert ctl.qa.relock_s == 0.0
        ctl.patch_settings({"analyzer": {"relock": 20}})
        assert ctl.qa.relock_s == 0.0, "a settings change put the clock wait back in the middle of the relock"
        gate.set()
        t.join(15)
    finally:
        gate.set()
        ctl.outputs_off()
        t.join(10)
    r = out["r"]
    assert r["steady"] and r["relockS"] < 5, r
    assert ctl.qa.relock_s == 20.0                                     # the setting's wait, once it ended
    ctl.settings["analyzer"]["demo"] = True


# -- api-5: an empty runIds from the client is refused, as over HTTP -------------------------------------------------------
def test_the_clients_report_of_no_runs_is_refused_not_taken_for_the_runs_on_show(app):
    c, ctl, srv, tmp = app
    thd_run(ctl)
    with pytest.raises(ClientError) as e:
        c.report("csv", run_ids=[])
    assert (e.value.status, e.value.code) == (409, "nothing_to_report")


# -- api-6, api-7, api-16: the command line's paths and its readings with nothing on show ---------------------------------
def cli(tmp, srv, cwd, *args):
    home = tmp / "home"
    (home / ".timbrescope").mkdir(parents=True, exist_ok=True)
    (home / ".timbrescope" / "api.json").write_text(json.dumps({"url": srv.url, "token": srv.token}))
    env = dict(os.environ, HOME=str(home), PYTHONPATH=str(ROOT))
    return subprocess.run([sys.executable, "-m", "app.client", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def test_the_command_lines_location_is_the_folder_to_make_it_in_from_the_shells_folder(app, monkeypatch):
    c, ctl, srv, tmp = app
    app_cwd, shell = tmp / "app_cwd", tmp / "shell"
    app_cwd.mkdir()
    shell.mkdir()
    monkeypatch.chdir(app_cwd)                         # the app's own working folder is elsewhere
    r = cli(tmp, srv, shell, "new-project", "Unit 2", "--location", "bench")
    assert r.returncode == 0, r.stdout + r.stderr
    made = shell / "bench" / "Unit 2.qa403"
    assert made.is_dir() and os.listdir(app_cwd) == []
    assert json.loads(r.stdout)["path"] == str(made)
    r = cli(tmp, srv, shell, "readings", "thd")       # a new project: nothing on show
    assert r.returncode == 1 and "no run on show" in r.stdout and "None" not in r.stdout


def test_relative_paths_from_the_client_are_the_callers_and_a_project_is_kept_by_its_full_path(app, monkeypatch):
    c, ctl, srv, tmp = app
    app_cwd, mine = tmp / "app_cwd", tmp / "mine"
    app_cwd.mkdir()
    mine.mkdir()
    monkeypatch.chdir(mine)
    c.export_project("export.zip")
    assert (mine / "export.zip").is_file()
    c.save_project_as("Copy", folder="copies")
    assert (mine / "copies" / "Copy.qa403").is_dir()
    c.open_project(os.path.join("copies", "Copy.qa403"))
    assert c.project()["path"] == str(mine / "copies" / "Copy.qa403")
    monkeypatch.chdir(app_cwd)                         # the app given a relative path straight: kept whole
    p = ctl.new_project("Relative", {"dut": "none"}, location="rel")["path"]
    assert Path(p).is_absolute() and Path(p) == app_cwd / "rel.qa403"
    assert ctl.store.recent()[0]["path"] == p


# -- api-r1-2: forget_recent by the path a project was opened by, and a forget that finds nothing says so -------------------
def test_forget_recent_takes_the_path_a_project_was_opened_by_and_says_when_nothing_is_listed(app, monkeypatch):
    c, ctl, srv, tmp = app
    mine = tmp / "mine"
    mine.mkdir()
    monkeypatch.chdir(mine)
    c.new_project("P", location=os.path.join("bench", "P"))
    c.open_project(os.path.join("bench", "P.qa403"))
    listed = lambda r: [e["path"] for e in r["recent"] if e["path"].endswith(os.path.join("bench", "P.qa403"))]   # noqa: E731
    assert listed(c.projects())
    sent = []
    request = c.request

    def spy(method, path, body=None, **kw):
        sent.append((path, body))
        return request(method, path, body, **kw)

    monkeypatch.setattr(c, "request", spy)
    assert listed(c.forget_recent(os.path.join("bench", "P.qa403"))) == []
    assert sent[-1] == ("/api/v1/projects/recent", {"path": str(mine / "bench" / "P.qa403")})   # sent whole, from here
    with pytest.raises(ClientError) as e:                                                         # gone: nothing to take off
        c.forget_recent(os.path.join("bench", "P.qa403"))
    assert e.value.status == 404 and e.value.code == "no_such_project"
    with pytest.raises(ApiError):
        ctl.forget_recent("")
    c.open_project(os.path.join("bench", "P.qa403"))
    assert listed(ctl.forget_recent(os.path.join("bench", "P.qa403"))) == []      # the app's own working folder: the same place
    sent.clear()
    with pytest.raises(ClientError):
        c.reveal("nothing.txt")
    assert sent[-1][1] == {"path": str(mine / "nothing.txt")}


def test_the_readme_waits_for_the_app_before_it_drives_it():
    readme = (ROOT / "README.md").read_text()
    block = readme[readme.index("## Driving it from a script"):]
    block = block[block.index("```sh"):block.index("```", block.index("```sh") + 5)]
    lines = [x for x in block.splitlines() if x.startswith(".venv") or x.startswith("until")]
    assert lines[0].endswith("# no window: the API only") and lines[1].startswith("until ") and "app.client status" in lines[1]


# -- api-17: the client's new_project takes folder and template; run names wf ----------------------------------------------
def test_the_clients_new_project_takes_a_folder_and_a_template(app, tmp_path):
    c, ctl, srv, tmp = app
    p = c.new_project("In a folder", folder=str(tmp / "here"), dut="none")
    assert p["path"] == str(tmp / "here" / "In a folder.qa403")
    with pytest.raises(ClientError) as e:
        c.new_project("From nothing", template="No such template", dut="none")
    assert e.value.code == "no_template"
    assert "|wf," in Client.run.__doc__ and "ranged" in Client.clear_alerts.__doc__


# -- api-8: measuring the path with no analyzer, or while live ------------------------------------------------------------
def test_measuring_the_path_says_not_connected_and_stops_live_first(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=True)
    try:
        ctl.new_project("Path", {"dut": "none"})
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0}})
        ctl.connect()
        confirm(ctl)
        ctl.live_start("thd")
        for _ in range(100):
            if ctl.live is not None and ctl.live.blocks:
                break
            time.sleep(0.05)
        out = ctl.measure_path("pad", by=BY)            # live stops first, as for a run
        assert ctl.live is None and "gainsDb" in out
        ctl.disconnect()                                 # withdraws the hookup: confirmed again, the bench as it is
        assert refused(ctl.measure_path, "pad", by=BY) == (409, "hookup_not_confirmed")
        confirm(ctl)
        assert refused(ctl.measure_path, "pad", by=BY) == (409, "not_connected")
    finally:
        ctl.shutdown()


# -- api-9: plot.png takes the setting's label, and a bad view is the request's fault ----------------------------------------
def req(srv, method, path, body=None, headers=None, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=60)
    data = None if body is None else json.dumps(body).encode()
    hdrs = {"Authorization": "Bearer " + (srv.token if token is None else token)}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    conn.request(method, path, body=data, headers=hdrs)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw


def test_plot_png_takes_the_label_and_refuses_a_view_it_does_not_have(app):
    c, ctl, srv, tmp = app
    thd_run(ctl)
    png = c.plot("thd", view="Spectrum")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    st, b = req(srv, "GET", "/api/v1/results/thd/plot.png?view=nonsense")
    assert st == 400 and b["error"]["code"] == "bad_view" and "spectrum" in b["error"]["message"]


# -- api-10: values of the wrong kind are 400s, a bad token 401 ------------------------------------------------------------
def test_values_of_the_wrong_kind_are_refused_naming_the_field_and_a_strange_token_is_unauthorised(app):
    c, ctl, srv, tmp = app
    thd_run(ctl)
    for w in ("wide", None, True, 1.5):
        st, b = req(srv, "POST", "/api/v1/export/png", {"measurement": "thd", "width": w})
        assert st == 400 and b["error"]["code"] == "bad_request" and "width" in b["error"]["message"], (w, st, b)
    for s in (None, "ten", True):
        st, b = req(srv, "POST", "/api/v1/live/record", {"seconds": s})
        assert st == 400 and "seconds" in b["error"]["message"], (s, st, b)
    st, b = req(srv, "POST", "/api/v1/projects", {"name": 5})
    assert st == 400 and b["error"]["code"] == "bad_request" and "name" in b["error"]["message"]
    st, b = req(srv, "GET", "/api/v1/status", token="café")
    assert st == 401 and b["error"]["code"] == "unauthorised"


# -- api-11: a boolean isn't a number, a harmonic's number is whole, demo is true or false ------------------------------------
def test_a_boolean_is_not_a_number_a_harmonic_is_whole_and_demo_is_true_or_false(app):
    c, ctl, srv, tmp = app
    for patch in ({"thd": {"level": False}}, {"thd": {"level": True}}, {"thd": {"hFrom": 2.5}}, {"thd": {"hTo": 4.5}}):
        with pytest.raises(ClientError) as e:
            c.set(**patch)
        assert (e.value.status, e.value.code) == (400, "invalid_setting"), patch
    assert ctl.settings["thd"]["level"] == -20.0 and ctl.settings["thd"]["hFrom"] == 2
    c.set(thd={"hFrom": 3.0, "hTo": "4"})
    assert ctl.settings["thd"]["hFrom"] == 3 and ctl.settings["thd"]["hTo"] == 4
    st, b = req(srv, "POST", "/api/v1/connect", {"demo": "false"})
    assert st == 400 and "demo" in b["error"]["message"]


# -- api-12: a chunked body is read ----------------------------------------------------------------------------------------
def test_a_chunked_body_is_read_and_the_connection_goes_on(app):
    c, ctl, srv, tmp = app
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=60)
    body = json.dumps({"thd": {"freq": 2000}}).encode()
    conn.request("PATCH", "/api/v1/settings", body=iter([body[:7], body[7:]]),
                 headers={"Authorization": "Bearer " + srv.token, "Content-Type": "application/json"}, encode_chunked=True)
    r = conn.getresponse()
    r.read()
    assert r.status == 200 and ctl.settings["thd"]["freq"] == 2000.0
    conn.request("GET", "/api/v1/status", headers={"Authorization": "Bearer " + srv.token})
    r = conn.getresponse()
    assert r.status == 200 and "connected" in json.loads(r.read())
    conn.close()


# -- api-14, api-15: the fourth alert, its banner, its Clear and its docs ---------------------------------------------------
def test_the_ranged_alert_says_what_happened_clears_itself_and_is_documented(app):
    c, ctl, srv, tmp = app
    pages = (ROOT / "app" / "ui" / "js" / "pages.js").read_text()
    line = next(x for x in pages.splitlines() if "if (al.ranged)" in x)
    assert "fell behind" not in line and 'data-kind="ranged"' in line and "al.ranged.where" in line
    ctl._alert("ranged", "Noise & hum live: +0 to +6 dBV after a block clipped")
    assert "ranged" in c.state()["alerts"]
    c.clear_alerts("ranged")
    assert "ranged" not in c.state()["alerts"]
    doc = (ROOT / "docs" / "api.md").read_text()
    row = next(x for x in doc.splitlines() if x.startswith("| `alerts` |"))
    assert "`ranged`" in row
    assert "clipped|dropped|glitch|ranged" in next(d for m, p, n, d in __import__("app.server", fromlist=["ROUTES"]).ROUTES
                                                    if p.endswith("/alerts/clear"))


# -- api2-18: the app's own log goes on numbering past the 200 entries it keeps ----------------------------------------------
def test_the_app_log_numbers_go_on_past_the_two_hundred_kept(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(srv.url, srv.token)
        for _ in range(211):                             # no project open: the app's own log
            ctl._log("app", "an event")
        ns = [e["n"] for e in c.log()]
        assert len(ns) == 200 and all(a < b for a, b in zip(ns, ns[1:])), ns[-5:]
        last = ns[-1]
        ctl._log("app", "one more")
        ctl._log("app", "and another")
        assert [e["text"] for e in c.log(after=last)] == ["one more", "and another"]
    finally:
        ctl.shutdown()
        srv.stop()


# -- api2-19: export/png refuses a view the measurement doesn't have ----------------------------------------------------------
def test_export_png_refuses_a_misspelt_view_and_takes_the_name_or_the_label(app):
    c, ctl, srv, tmp = app
    thd_run(ctl)
    st, b = req(srv, "POST", "/api/v1/export/png", {"measurement": "thd", "view": "wavefrom"})
    assert st == 400 and b["error"]["code"] == "bad_view" and "waveform" in b["error"]["message"]
    for v in ("waveform", "Waveform"):
        st, b = req(srv, "POST", "/api/v1/export/png", {"measurement": "thd", "view": v})
        assert st == 200 and "_waveform_" in b["path"], (v, st, b)


# -- api2-22: setup/export and project/export with no path, or a blank one, are refused and write nothing ---------------------
def test_setup_and_project_export_refuse_no_path_and_a_blank_one(app, tmp_path, monkeypatch):
    c, ctl, srv, tmp = app
    here = tmp_path / "cwd"
    here.mkdir()
    monkeypatch.chdir(here)
    for route in ("/api/v1/setup/export", "/api/v1/project/export"):
        for body in ({}, {"path": ""}, {"path": "   "}, {"path": None}):
            st, b = req(srv, "POST", route, body)
            assert st == 400 and b["error"]["code"] == "bad_path", (route, body, st, b)
    assert list(here.iterdir()) == []
