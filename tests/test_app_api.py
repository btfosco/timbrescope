import json
import os
import time
import urllib.request
from pathlib import Path

import pytest

from app import settings as ST
from app.client import Client, ClientError
from app.controller import Controller
from app.server import AppServer
from app.store import Store

try:
    import matplotlib  # noqa: F401
    HAVE_MPL = True
except ImportError:                                  # the plots and reports need the app extras (pip install -e '.[app]')
    HAVE_MPL = False


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    assert c.project() is None
    c.new_project("API test", dut="none")
    c.set(analyzer={"settle": 0.1}, thd={"fft": 16384, "level": -6.0}, fr={"len": 65536, "level": -6.0},
          noise={"fft": 8192}, tvf={"pts": "1", "fft": 8192, "settle": None}, tvl={"from": -30, "to": -10, "step": 10, "fft": 8192})
    yield c, ctl, srv, tmp_path
    ctl.shutdown()
    srv.stop()


def raw_get(url, headers):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_auth_host_and_origin_are_checked(app):
    c, ctl, srv, tmp = app
    info = json.loads((tmp / "api.json").read_text())
    assert info["url"] == srv.url and (tmp / "api.json").stat().st_mode & 0o077 == 0
    st, body = raw_get(srv.url + "/api/v1/status", {})
    assert st == 401 and json.loads(body)["error"]["code"] == "unauthorised"
    st, _ = raw_get(srv.url + "/api/v1/status", {"Authorization": "Bearer " + c.token, "Origin": "http://evil.example"})
    assert st == 403
    st, _ = raw_get(srv.url + "/api/v1/status", {"Authorization": "Bearer " + c.token, "Host": "evil.example"})
    assert st == 403
    st, html = raw_get(srv.url + "/", {})
    assert st == 200 and c.token.encode() in html                       # the window's page carries the token
    with pytest.raises(ClientError) as e:
        c.request("GET", "/api/v1/nope")
    assert e.value.status == 404
    idx = c.index()
    assert idx["api"] == "v1" and len(idx["endpoints"]) >= 40


def test_the_whole_workflow_through_the_api(app):
    c, ctl, srv, tmp = app
    st = c.connect(demo=True)
    assert st["connected"] and st["demo"]
    sch = c.schema()
    assert sch["groups"]["thd"]["win"]["kind"] == "analysis" and sch["ceilingDbv"] == 0.0
    with pytest.raises(ClientError) as e:
        c.run("thd")
    assert e.value.code == "hookup_not_confirmed" and e.value.status == 409
    h = c.confirm_hookup(by="test: simulated balanced loopback")
    assert h["confirmed"] and h["confirmedBy"].startswith("test")
    j = c.run("thd", wait=True)
    assert j["state"] == "done" and j["results"][0]["verdict"]["metric"] == "THD+N"
    r = c.results("thd")
    assert r["results"]["channels"]["R"]["fundamental"] == pytest.approx(-6.0, abs=0.02)
    out = c.set(thd={"win": "Blackman-Harris"})
    assert [x["key"] for x in out["changes"]["thd"]["applied"]] == ["win"]
    assert c.results("thd")["results"]["window"] == "Blackman-Harris"
    if not HAVE_MPL:
        seq = c.sequence(["noise", "fr", "tvf", "tvl"], wait=True)
        assert seq["state"] == "done" and len(seq["runIds"]) == 4
        return
    png = c.plot("thd", out=str(tmp / "spectrum.png"))
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and (tmp / "spectrum.png").stat().st_size > 10000
    assert c.plot(run=j["runIds"][0], view="waveform", theme="dark")[:4] == b"\x89PNG"
    with pytest.raises(ClientError):
        c.plot("thd", view="phase")                                      # not a view of this measurement
    seq = c.sequence(["noise", "fr", "tvf", "tvl"], wait=True)
    assert seq["state"] == "done" and len(seq["runIds"]) == 4
    for m, view in (("fr", "phase"), ("tvf", "phase"), ("tvl", "output"), ("noise", "spectrum")):
        assert c.plot(m, view=view)[:4] == b"\x89PNG"
    rep = c.report("both")
    names = sorted(p.split("/")[-1] for p in rep["files"])
    assert "report.pdf" in names and len(names) == 6
    pdf = c.request("GET", "/api/v1/files", query={"path": [p for p in rep["files"] if p.endswith(".pdf")][0]}, raw=True)
    assert pdf[:4] == b"%PDF"
    with pytest.raises(ClientError):
        c.request("GET", "/api/v1/files", query={"path": "/etc/passwd"}, raw=True)
    assert [e["kind"] for e in c.log()][-1] == "report"


def test_live_and_state_following(app):
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.confirm_hookup(by="test")
    s0 = c.state()
    c.live_start("thd")
    s1 = c.state(after=s0["rev"], timeout=10)
    assert s1["rev"] > s0["rev"] and s1["live"]["measurement"] == "thd"
    got = None
    for _ in range(200):
        got = c.live_latest(0)
        if got:
            break
        time.sleep(0.02)
    assert got and got["live"]["seq"] >= 1 and got["verdict"] is not None
    assert c.live_keep()["id"].startswith("r")
    c.live_stop()
    assert c.status()["armed"] is False
    c.request("PUT", "/api/v1/view", {"page": "noise", "mode": "sequence"})      # a mode, as an earlier version took: let pass, and gone
    assert c.view() == {"page": "noise"}
    with pytest.raises(ClientError) as e:
        c.set(sequence={"fr": True})                           # nothing is ticked any more: several measurements are a recipe, or POST /sequence
    assert e.value.status == 400
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/sequence", {})
    assert e.value.code == "empty_sequence"
    with pytest.raises(ClientError) as e:
        c.set(thd={"level": 5})
    assert e.value.code == "invalid_setting" and e.value.body.get("key") == "level"


def test_the_command_line(app, capsys, monkeypatch):
    c, ctl, srv, tmp = app
    from app import client as C
    monkeypatch.setattr(C.Client.__init__, "__defaults__", (None, None, tmp / "api.json", 30.0))

    def cli(*args):
        capsys.readouterr()
        code = C.main(list(args))
        return code, json.loads(capsys.readouterr().out)

    code, out = cli("connect", "--demo")
    assert code == 0 and out["connected"]
    code, out = cli("set", "thd.freq=2000", 'thd.win="Flat top"')
    assert code == 0 and out["settings"]["thd"]["freq"] == 2000 and out["settings"]["thd"]["win"] == "Flat top"
    code, out = cli("run", "thd")
    assert code == 1 and out["error"]["code"] == "hookup_not_confirmed"
    code, out = cli("confirm", "--by", "test")
    assert code == 0 and out["confirmed"]
    code, out = cli("run", "thd", "--wait")
    assert code == 0 and out["state"] == "done"
    if HAVE_MPL:
        code, out = cli("plot", "thd", "--out", str(tmp / "p.png"))
        assert code == 0 and (tmp / "p.png").read_bytes()[:4] == b"\x89PNG"


def test_a_body_nobody_reads_doesnt_spoil_the_connection(app):
    """Endpoints that ignore their body must still consume it: on a kept-alive connection it would otherwise be read
    as the start of the next request (the window's 'Unsupported method {}GET' of 10 Nov)."""
    import http.client
    c, ctl, srv, tmp = app
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    hdr = {"Authorization": "Bearer " + c.token, "Content-Type": "application/json"}
    for _ in range(3):
        conn.request("POST", "/api/v1/disconnect", body=b"{}", headers=hdr)
        r = conn.getresponse()
        assert r.status == 200
        r.read()
        conn.request("GET", "/api/v1/status", headers=hdr)
        r = conn.getresponse()
        assert r.status == 200 and json.loads(r.read())["connected"] is False
    conn.close()


def test_readings_overlays_selftest_and_quit(app):
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.confirm_hookup(by="test")
    j1 = c.run("thd", wait=True)
    j2 = c.run("thd", wait=True)
    first = j1["runIds"][0]
    lean = c.results("thd", graph=False)
    assert "graph" not in lean["results"] and "graph" in c.results("thd")["results"]
    z = c.spectrum("thd", 900, 1100)                                    # a stretch of the spectrum, bin by bin
    assert z["spectrum"]["fmin"] == 900 and z["spectrum"]["fmax"] == 1100 and len(z["spectrum"]["Lmx"]) == z["spectrum"]["cols"]
    with pytest.raises(ClientError):
        c.spectrum("thd", 1100, 900)
    rows = c.readings("thd")
    assert rows["runId"] == j2["runIds"][0] and [r[0] for r in rows["rows"]][:2] == ["Level", "Fundamental"]
    assert rows["rows"][0][1].endswith("dBV") and rows["verdict"]["metric"] == "THD+N"
    c.set(thd={"win": "Flat top"})
    again = c.run_results(first)
    assert again["runId"] == first and again["results"]["window"] == "Flat top"
    assert c.run_record(first)["results"]["window"] == "Hann"            # the record keeps what it was taken with
    assert "graph" not in c.run_results(first, graph=False)["results"]
    assert c.overlays("thd", [first])["overlays"] == [first]
    assert c.selftest()["selftest"] is None
    c.request("POST", "/api/v1/selftest", {"mode": "demo", "done": True, "ok": True, "steps": []})
    c.request("POST", "/api/v1/selftest", {"mode": "demo", "done": False, "ok": None, "steps": []})   # late progress
    assert c.selftest()["selftest"]["ok"] is True and srv.selftest_event.is_set()
    with pytest.raises(ClientError) as e:
        c.reveal("/etc/hosts")
    assert e.value.code == "no_such_file"
    called = []
    srv.on_quit = lambda: called.append(True)
    assert c.quit() == {"quitting": True}
    assert srv.quit_event.wait(3) and called == [True]


def test_run_names_and_saved_setups_over_http(app):
    c, ctl, srv, tmp = app
    c.connect()
    c.confirm_hookup(by="pytest")
    rid = c.run("thd", wait=True)["runIds"][0]
    assert c.set_run_name(rid, "unit 2, left")["name"] == "unit 2, left" and c.state()["runs"][-1]["name"] == "unit 2, left"
    assert c.presets() == {m: [] for m in c.presets()} and "thd" in c.presets()
    saved = c.save_preset("thd", "1 W / 8 Ω")                           # a name with a slash and a space, as people write them
    assert saved["presets"][0]["name"] == "1 W / 8 Ω" and saved["presets"][0]["settings"]["level"] == -6.0
    c.save_preset("thd", "Quiet", settings={"level": -20.0}, limit=-95.0)
    assert c.settings()["thd"]["level"] == -6.0                          # saved, not applied
    got = c.apply_preset("thd", "Quiet")
    assert got["changed"] == 2 and c.settings()["thd"]["level"] == -20.0 and c.settings()["limits"]["thd"] == -95.0
    assert [p["name"] for p in c.presets("thd")] == ["1 W / 8 Ω", "Quiet"] and c.state()["presets"]["thd"][1]["limit"] == -95.0
    assert [p["name"] for p in c.delete_preset("thd", "1 W / 8 Ω")["presets"]] == ["Quiet"]
    for call in (lambda: c.apply_preset("thd", "nope"), lambda: c.save_preset("thd", ""), lambda: c.delete_preset("thd", "nope"),
                 lambda: c.set_run_name("r9999", "x")):
        with pytest.raises(ClientError):
            call()


def test_runs_out_and_in_over_http(app):
    c, ctl, srv, tmp = app
    c.connect()
    c.confirm_hookup(by="pytest")
    rid = c.run("thd", wait=True)["runIds"][0]
    out = c.export_runs([rid], str(tmp / "one"))
    assert out["path"].endswith("one.qa403runs.zip") and out["runs"] == [rid]
    assert [r["id"] for r in c.runs_in(out["path"])["runs"]] == [rid]
    got = c.import_runs(out["path"])
    assert got["imported"] == [{"id": "r0002", "from": rid, "measurement": "thd"}] and c.state()["runs"][-1]["importedFrom"]["id"] == rid
    assert c.import_runs(out["path"], [rid])["imported"][0]["id"] == "r0003"
    for call in (lambda: c.import_runs(str(tmp / "nope.zip")), lambda: c.export_runs(["r0099"], str(tmp / "x")), lambda: c.import_runs(out["path"], ["r0099"])):
        with pytest.raises(ClientError):
            call()


def test_suspect_runs_recordings_and_the_whole_log_over_http(app):
    c, ctl, srv, tmp = app
    c.connect()
    c.confirm_hookup(by="pytest")
    rid = c.run("thd", wait=True)["runIds"][0]
    assert c.runs(suspect=True) == [] and [r["id"] for r in c.runs()] == [rid]
    wav = c.run_audio(rid, out=str(tmp / "run.wav"))
    assert wav[:4] == b"RIFF" and (tmp / "run.wav").read_bytes() == wav and len(wav) == 44 + 16384 * 8
    assert c.run_audio(rid, normalise=True) != wav
    out = c.export_run_audio(rid)
    assert out["path"].endswith(f"recordings/{rid}_thd.wav") and out["bytes"] == len(wav) and "main" in out["parts"]
    c.set(thd={"level": 0.0, "range": 0})
    tight = c.run("thd", wait=True)["runIds"][0]
    assert [r["id"] for r in c.runs(suspect=True)] == [tight] and c.run_record(tight)["flags"][0]["code"] == "near-clip"
    assert [e["n"] for e in c.log(everything=True)] == [e["n"] for e in c.log()]              # nothing archived yet
    with pytest.raises(ClientError):
        c.run_audio(rid, part="nope")


def test_a_run_s_csv_a_file_the_app_made_and_the_preferences_over_http(app):
    c, ctl, srv, tmp = app
    c.connect()
    c.confirm_hookup(by="pytest")
    rid = c.run("thd", wait=True)["runIds"][0]
    text = c.run_csv(rid, out=str(tmp / "run.csv"))
    assert text.startswith(f"run,{rid},") and "harmonic,Hz" in text and (tmp / "run.csv").read_text(encoding="utf-8") == text
    if HAVE_MPL:                                                         # the report module draws: it needs the app extras
        made = c.report("csv", run_ids=[rid])["files"][0]
        assert c.download(made, out=str(tmp / "copy.csv")).decode("utf-8").splitlines()[1:] == text.splitlines()[1:]
    assert c.set_prefs(openLastAtStart=True)["openLastAtStart"] is True and c.projects()["prefs"]["openLastAtStart"] is True
    here = c.project()["path"]
    assert any(e["path"] == here for e in c.projects()["recent"])
    c.forget_recent(here)
    assert not any(e["path"] == here for e in c.projects()["recent"])
    with pytest.raises(ClientError):
        c.run_csv("r9999")


def test_the_client_hands_back_lists_bare_and_downloads_by_a_relative_path(app, monkeypatch):
    """Every list route's method returns the list itself, as docs/api.md's Conventions say (trash and templates
    returned the wrapping object). download() takes a path from the script's own folder, or from ~, and sends the app
    an absolute one: the app is a process of its own, and its current folder isn't the script's."""
    c, ctl, srv, tmp = app
    c.connect()
    c.confirm_hookup(by="pytest")
    gone = c.run("thd", wait=True)["runIds"][0]
    kept = c.run("thd", wait=True)["runIds"][0]
    c.delete_run(gone)
    c.save_template("bare")
    for method, path, key in (("runs", "/api/v1/runs", "runs"), ("recipes", "/api/v1/recipes", "recipes"),
                              ("recipe_runs", "/api/v1/recipe-runs", "recipeRuns"), ("log", "/api/v1/log", "log"),
                              ("trash", "/api/v1/trash", "runs"), ("templates", "/api/v1/templates", "templates")):
        got = getattr(c, method)()
        assert isinstance(got, list) and got == c.get(path)[key], method
    assert c.presets("thd") == c.get("/api/v1/presets/thd")["presets"] == []
    assert [r["id"] for r in c.trash()] == [gone] and [t["name"] for t in c.templates()] == ["bare"]
    wav = Path(c.export_run_audio(kept)["path"])
    sent, real = [], c.request

    def spy(method, path, body=None, query=None, **kw):
        sent.append((query or {}).get("path"))
        return real(method, path, body, query, **kw)
    monkeypatch.setattr(c, "request", spy)
    monkeypatch.chdir(wav.parent.parent)
    assert c.download(os.path.join(wav.parent.name, wav.name)) == wav.read_bytes()
    assert os.path.isabs(sent[-1]) and Path(sent[-1]).resolve() == wav.resolve()
    monkeypatch.setenv("HOME", str(wav.parent.parent))
    monkeypatch.chdir(tmp)
    assert c.download("~/" + wav.parent.name + "/" + wav.name, out="copy.wav") == wav.read_bytes() == (tmp / "copy.wav").read_bytes()
    assert os.path.isabs(sent[-1]) and Path(sent[-1]).resolve() == wav.resolve()
