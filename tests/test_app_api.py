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
    h = c.confirm_hookup(key=c.hookup()["key"], by="test: simulated balanced loopback")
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
    c.confirm_hookup(key=c.hookup()["key"], by="test")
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
    c.view(page="fr")
    with pytest.raises(ClientError) as e:                      # a mode, as an earlier version took: refused, never ignored (W-19)
        c.request("PUT", "/api/v1/view", {"page": "noise", "mode": "sequence"})
    assert e.value.status == 400 and e.value.code == "bad_request" and e.value.body["fields"] == ["mode"]
    assert c.view() == {"page": "fr"}                           # nothing was done
    c.view(page="noise")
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
    code, out = cli("hookup")
    assert code == 0 and out["checks"] and not out["confirmed"]
    code, out = cli("confirm", "--by", "test", "--key", out["key"])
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


def test_readings_overlays_selftest_and_quit(app, no_finder):
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.confirm_hookup(key=c.hookup()["key"], by="test")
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
    assert rows["runId"] == j2["runIds"][0] and [r[0] for r in rows["rows"]][:2] == ["RMS level", "Fundamental"]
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
    for body in ({}, {"path": ""}, {"path": "  "}, {"path": None}):        # nothing named: refused, never the folder the program runs in
        with pytest.raises(ClientError) as e:
            c.request("POST", "/api/v1/reveal", body)
        assert e.value.status == 400 and e.value.code == "bad_request", body
    import app.server as SV
    assert no_finder == [] and SV.show_in_finder.__self__ is no_finder     # (the stand-in every test has: tests/conftest.py)
    called = []
    srv.on_quit = lambda: called.append(True)
    assert c.quit() == {"quitting": True}
    assert srv.quit_event.wait(3) and called == [True]


def test_run_names_and_saved_setups_over_http(app):
    c, ctl, srv, tmp = app
    c.connect()
    c.confirm_hookup(key=c.hookup()["key"], by="pytest")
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
    c.confirm_hookup(key=c.hookup()["key"], by="pytest")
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
    c.confirm_hookup(key=c.hookup()["key"], by="pytest")
    rid = c.run("thd", wait=True)["runIds"][0]
    assert c.runs(suspect=True) == [] and [r["id"] for r in c.runs()] == [rid]
    wav = c.run_audio(rid, out=str(tmp / "run.wav"))
    assert wav[:4] == b"RIFF" and (tmp / "run.wav").read_bytes() == wav and wav[40:44] == (16384 * 8).to_bytes(4, "little")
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
    c.confirm_hookup(key=c.hookup()["key"], by="pytest")
    rid = c.run("thd", wait=True)["runIds"][0]
    text = c.run_csv(rid, out=str(tmp / "run.csv"))
    assert text.startswith(f"run,{rid},") and "harmonic,Hz" in text and (tmp / "run.csv").read_text(encoding="utf-8") == text
    if HAVE_MPL:                                                         # the report module draws: it needs the app extras
        made = c.report("csv", run_ids=[rid])["files"][0]
        same = lambda t: [x for x in t.splitlines()[1:] if not x.startswith("analysis,")]      # noqa: E731  (its minute may differ)
        assert same(c.download(made, out=str(tmp / "copy.csv")).decode("utf-8")) == same(text)
    # (changed on purpose, 0.44.0: as the window shows it, a run is as measured with its saved verdict, as the report)
    assert [x for x in text.splitlines() if x.startswith("analysis,")][0].startswith('analysis,"As measured: ')
    assert 'analysis,"As measured: ' in c.run_csv(rid, analysis="measured")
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
    c.confirm_hookup(key=c.hookup()["key"], by="pytest")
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


# -- W-19: a body field a route doesn't take is refused, never ignored ------------------------------------------------------------
def object_keys(text: str):
    """The keys at the top of a JavaScript object literal's inside ("a, b: f(1, 2), c: {d: 1}" -> a, b, c)."""
    keys, depth, part = [], 0, ""
    for ch in text + ",":
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            k = part.strip()
            if k and not k.startswith("..."):
                keys.append(k.split(":")[0].strip().strip("'\""))
            part = ""
        else:
            part += ch
    return keys


def sample_path(pattern: str) -> str:
    """A path that fits a route's pattern, its parameters filled with something of their shape (the check comes before
    the handler, so nothing named need exist)."""
    import re
    from app.server import M_RE
    p = pattern.replace(M_RE, "thd")
    for rx, v in ((r"(r[0-9]+)", "r0001"), (r"(x[0-9]+)", "x0001"), (r"([A-Za-z0-9_-]+)", "quick"), (r"([A-Za-z0-9]+)", "j0001"),
                  (r"(.+)", "a-name"), (r"\.", "."), ("/?", "")):
        p = p.replace(rx, v)
    assert re.fullmatch(pattern, p), (pattern, p)
    return p


def test_a_body_field_a_route_doesnt_take_is_refused_on_every_route_and_nothing_is_done(app):
    from app.server import BODY, ROUTES
    c, ctl, srv, tmp = app
    rev = c.state()["rev"]
    seen = 0
    for method, pattern, name, _ in ROUTES:
        if method in ("GET", "HEAD"):
            continue
        path = sample_path(pattern)
        with pytest.raises(ClientError) as e:
            c.request(method, path, {"notAField": 1})
        assert e.value.status == 400 and e.value.code == "bad_request", (method, path, e.value)
        assert e.value.body["fields"] == ["notAField"] and e.value.body["allowed"] == list(BODY.get(name, ())), (method, path)
        assert "notAField" in e.value.message and "Nothing was done." in e.value.message, e.value.message
        seen += 1
    assert seen > 85
    assert c.state()["rev"] == rev and not srv.quit_event.is_set() and c.project()["name"] == "API test"     # nothing was done
    for method, path in (("POST", "/api/v1/disconnect"), ("POST", "/api/v1/settings/undo"), ("POST", "/api/v1/hookup/revoke")):
        c.request(method, path, {})                                   # a call that takes no body takes {}


def test_a_misspelt_field_runs_nothing_and_a_recipe_with_one_is_neither_kept_nor_passed_by_its_check(app):
    """The walkthrough's cases: {level} for {levels} ran the recipe at its default; a recipe's unknown field was dropped
    on saving; the check said nothing."""
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.confirm_hookup(key=c.hookup()["key"], by="test")
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/recipes/quick/run", {"level": {"level": "one"}})
    assert e.value.code == "bad_request" and e.value.body["fields"] == ["level"] and "levels" in e.value.message
    assert c.state()["job"] is None                                   # no job started
    rec = {"name": "With a colour", "colour": "red", "steps": [{"meas": "thd"}]}
    with pytest.raises(ClientError) as e:
        c.save_recipe(rec)
    assert e.value.code == "bad_request" and e.value.body["fields"] == ["colour"]
    assert "with-a-colour" not in [r["id"] for r in c.recipes()]
    chk = c.check_recipe(rec)
    assert chk["ok"] is False and chk["problem"]["field"] == "colour" and "colour" in chk["problem"]["message"]
    rec.pop("colour")
    assert c.check_recipe(rec)["ok"] is True
    mine = c.save_recipe(rec)
    with pytest.raises(ClientError) as e:
        c.save_recipe(dict(rec, ifExists="replace"), mine["id"])        # ifExists is POST's: PUT replaces by its id
    assert e.value.body["fields"] == ["ifExists"]


def test_a_recipe_read_with_get_goes_back_as_it_is(app):
    """The fields GET adds (id, kind, file, picks, levelText, the templates ...) are taken back and ignored, as read
    or raw, so a script can read a recipe, change it and send it back."""
    c, ctl, srv, tmp = app
    c.new_project("Amp", dut="device", device="An amp", load=8)
    for rid in [r["id"] for r in c.recipes() if r["kind"] == "builtin"]:
        for raw in (False, True):
            chk = c.check_recipe(c.recipe(rid, raw=raw))
            assert chk["ok"] is True and chk["problem"] is None, (rid, raw, chk["problem"])
    mine = c.copy_recipe("quick", name="Mine")
    for raw in (False, True):
        back = c.recipe(mine["id"], raw=raw)
        back["about"] = "Changed " + ("raw" if raw else "read")
        assert c.save_recipe(back, mine["id"])["about"] == back["about"]


def test_every_route_s_body_table_is_what_its_handler_reads_and_its_description_says():
    """One table (app.server.BODY) gives each route's fields: the check refuses others by it and the reference lists
    it. Here it is held to the handler (every field the handler reads is in it, and every field in it is read, or the
    whole body is handed on to what checks it) and to the route's description (every field named there)."""
    import inspect
    import re
    from app import server as S
    from app.store import DEFAULT_PREFS
    names = {n for _, _, n, _ in S.ROUTES}
    assert set(S.BODY) <= names, set(S.BODY) - names
    handed_on = {"patch_settings": set(ST.SCHEMA), "patch_project": set(ST.SCHEMA["session"]), "patch_prefs": set(DEFAULT_PREFS),
                 "put_parts": {"loads", "dividers"}, "put_view": {"page"}, "post_recipes": set(S.RECIPE_BODY) | {"ifExists"},
                 "put_recipe": set(S.RECIPE_BODY), "post_selftest": set(S.BODY["post_selftest"])}      # (the self-test's: below)
    ignored = {"post_recipe_import": {"name"}}                       # import doesn't take a name: the file's stands (W-42)
    for method, pattern, name, doc in S.ROUTES:
        src = inspect.getsource(getattr(S.Handler, name))
        read = set(re.findall(r'(?:\bb|\bbody|self\._body\(\))(?:\.get\(|\[)\s*"(\w+)"', src)) | set(re.findall(r'"(\w+)" in b\b', src))
        table = set(S.BODY.get(name, ()))
        assert read <= table, f"{name} reads {sorted(read - table)}: add them to app.server.BODY[{name!r}] and to its description"
        if name in handed_on:
            assert table == handed_on[name], name
        else:
            assert table - read - ignored.get(name, set()) == set(), (name, table - read)
        if not isinstance(S.BODY.get(name), S.Family):
            missing = [f for f in table if not re.search(r"\b" + re.escape(f) + r"\b", doc)]
            assert missing == [], f"{method} {pattern}: its description doesn't name {missing}"
    if "post_selftest" in S.BODY:                                    # what the window's self-test posts
        js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "selftest.js").read_text()
        posted = set()
        for obj in re.findall(r"/api/v1/selftest', \{([^}]*)\}", js) + re.findall(r"const report = \{([^}]*)\}", js):
            posted |= set(object_keys(obj))
        assert posted and posted <= set(S.BODY["post_selftest"]), posted - set(S.BODY["post_selftest"])


def test_every_body_the_client_sends_is_one_its_route_takes():
    """Read from the client's code: for each call with a body, the fields it can send, against its route's table."""
    import ast
    import itertools
    import re
    from app import server as S
    src = (Path(__file__).resolve().parents[1] / "app" / "client.py").read_text()
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "Client")
    samples = ("thd", "r0001", "x0001", "j0001", "quick", "a name")

    def keys(node, local):
        """The field names an expression can give a body; None where they are the caller's own (a recipe, settings)."""
        if isinstance(node, ast.Dict):
            out = set()
            for k, v in zip(node.keys, node.values):
                if k is None:
                    sub = keys(v, local)
                    if sub is None:
                        return None
                    out |= sub
                elif isinstance(k, ast.Constant):
                    out.add(k.value)
            return out
        if isinstance(node, ast.IfExp):
            a, b = keys(node.body, local), keys(node.orelse, local)
            return None if a is None or b is None else a | b
        if isinstance(node, ast.DictComp):
            it = node.generators[0].iter
            if isinstance(it, ast.Tuple):
                return {e.elts[0].value for e in it.elts if isinstance(e, ast.Tuple)}
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr == "items":
                return keys(it.func.value, local)
            return None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
            base = keys(node.args[0], local) if node.args else set()
            return None if base is None else base | {k.arg for k in node.keywords}
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_shown":
            sub = keys(node.args[0], local)
            return None if sub is None else sub | {"show"}
        if isinstance(node, ast.Name):
            return local.get(node.id)
        return None

    checked = 0
    for fn in [f for f in cls.body if isinstance(f, ast.FunctionDef)]:
        local: dict = {}
        for st in ast.walk(fn):                                          # body = {...}; body["k"] = ...; for k, v in ((...)): body[k] = v
            if isinstance(st, (ast.Assign, ast.AnnAssign)):
                targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                for t in targets:
                    if isinstance(t, ast.Name) and st.value is not None:
                        got = keys(st.value, local)
                        if got is not None:
                            local[t.id] = local.get(t.id, set()) | got
                    elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in local:
                        if isinstance(t.slice, ast.Constant):
                            local[t.value.id].add(t.slice.value)
            if isinstance(st, ast.For) and isinstance(st.iter, ast.Tuple):
                for sub in ast.walk(st):
                    if isinstance(sub, ast.Assign) and isinstance(sub.targets[0], ast.Subscript) and isinstance(sub.targets[0].value, ast.Name):
                        local.setdefault(sub.targets[0].value.id, set()).update(e.elts[0].value for e in st.iter.elts if isinstance(e, ast.Tuple))
        for call in [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "request"
                     and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"]:
            method = call.args[0].value if call.args and isinstance(call.args[0], ast.Constant) else None
            if method in (None, "GET") or len(call.args) < 3:
                continue
            p = call.args[1]
            if isinstance(p, ast.Constant):
                paths = [p.value]
            else:
                parts = [v.value if isinstance(v, ast.Constant) else None for v in p.values]
                holes = parts.count(None)
                paths = []
                for combo in itertools.product(samples, repeat=holes):
                    it = iter(combo)
                    paths.append("".join(x if x is not None else next(it) for x in parts))
            routes = {n for m, pat, n, _ in S.ROUTES for q in paths if m == method and re.fullmatch(pat, q)}
            assert routes, (fn.name, method)
            sent = keys(call.args[2], local)
            if sent is None:
                continue                                                 # the caller's own dict (a recipe, settings, prefs)
            for r in routes:
                assert sent <= set(S.BODY.get(r, ())), f"Client.{fn.name} sends {sorted(sent - set(S.BODY.get(r, ())))}, which {method} {r} doesn't take"
            checked += 1
    assert checked > 70


def _raw_confirm(srv, body):
    """POST /hookup/confirm as sent over HTTP: (status, error code or the answer)."""
    req = urllib.request.Request(srv.url + "/api/v1/hookup/confirm", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + srv.token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())["error"]


def test_a_confirmation_names_the_hookup_it_confirms_and_one_read_for_another_is_refused(app):
    """api2-2: the confirmation took only a list of trues and by, and was recorded for whatever the hookup was when it
    arrived; the client counted the checks itself, so even a change in their number went through. It now carries the key
    read with the checks: another hookup by then is refused 409 hookup_changed, nothing recorded or logged."""
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.set(session={"dut": "device", "device": "Amp", "load": 8}, path={"pad": 20})
    h = c.hookup()
    assert len(h["checks"]) == 7 and not h["confirmed"]
    c.set(path={"pad": 40})                                          # the page changed after the checks were read out
    assert len(c.hookup()["checks"]) == 7 and c.hookup()["key"] != h["key"]
    st, e = _raw_confirm(srv, {"checks": [True] * 7, "key": h["key"], "by": "Sam, in chat: as you read it out"})
    assert st == 409 and e["code"] == "hookup_changed", (st, e)
    assert "the attenuator after the outputs, from 20 dB to 40 dB" in e["message"] and "GET /hookup" in e["message"]
    assert c.hookup()["confirmed"] is False and ctl.hookup is None
    assert not any(x["text"].startswith("Hookup confirmed") for x in c.log())
    # without a key it is refused too: over HTTP the key is required
    st, e = _raw_confirm(srv, {"checks": [True] * 7, "by": "Sam, in chat: as you read it out"})
    assert st == 400 and e["code"] == "bad_request" and "key" in e["message"]
    assert c.hookup()["confirmed"] is False
    # the client sends the key of its last hookup() read, or the one it is given: a stale one is refused
    c.set(path={"pad": 20})
    stale = c.hookup()["key"]
    c.set(session={"load": 4, "ceiling": 12}, path={"pad": 0, "extL": -20, "mode": "Unbalanced"})
    with pytest.raises(ClientError) as x:
        c.confirm_hookup(by="Sam, in chat: as you read it out", key=stale)
    assert x.value.status == 409 and x.value.code == "hookup_changed" and "the load, from 8 Ω to 4 Ω" in x.value.message
    assert c.hookup()["confirmed"] is False                         # read: the checks as they now are
    done = c.confirm_hookup(by="Sam, at the bench")
    assert done["confirmed"] and done["key"] == c.hookup()["key"] and len(done["checks"]) == len(c.hookup()["checks"])
    # a key read for this very hookup is taken over HTTP
    c.revoke_hookup()
    now = c.hookup()
    st, ok = _raw_confirm(srv, {"checks": [True] * len(now["checks"]), "key": now["key"], "by": "Sam, at the bench"})
    assert st == 200 and ok["confirmed"] and ok["key"] == now["key"]


def test_a_change_of_the_loads_rating_after_the_checks_were_read_is_refused_not_confirmed(app):
    """api-02-b2-1: the key left out the load's rating, which the load's check states with the volts it allows: the person
    was read "rated for 0.05 W", the window made it 200 W, and the key read with the checks still confirmed the 200 W line;
    a 0.1 W run then played. The rating is now part of the key: that confirmation is refused, and the run with it."""
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.set(session={"dut": "device", "device": "Power amp", "load": 8, "loadWatts": 0.05},
          thd={"fft": 8192, "drive": "Output watts", "outW": 0.1})
    h = c.hookup()
    assert any("rated for 0.05 W" in t for t in h["checks"])
    c.set(session={"loadWatts": 200})                                # meanwhile, at the window
    now = c.hookup()
    assert any("rated for 200 W" in t for t in now["checks"]) and now["key"] != h["key"]
    st, e = _raw_confirm(srv, {"checks": [True] * len(h["checks"]), "key": h["key"], "by": "Sam, in chat: as you read it out"})
    assert st == 409 and e["code"] == "hookup_changed", (st, e)
    assert "the load's rating, from 0.05 W to 200 W" in e["message"]
    assert c.hookup()["confirmed"] is False and ctl.hookup is None
    with pytest.raises(ClientError) as x:
        c.run("thd", wait=True)
    assert x.value.code == "hookup_not_confirmed"
    # a rating given or taken away is a change too; a confirmed hookup lapses with it, and the log says what changed
    c.set(session={"loadWatts": 0.05})
    ok = c.confirm_hookup(by="Sam, at the bench", key=c.hookup()["key"])
    assert ok["confirmed"]
    c.set(session={"loadWatts": 0})
    assert c.hookup()["confirmed"] is False
    assert any(x["text"].startswith("Hookup confirmation lapsed: the load's rating, from 0.05 W to not given") for x in c.log())
    st, e = _raw_confirm(srv, {"checks": [True] * len(h["checks"]), "key": ok["key"], "by": "Sam, in chat"})
    assert st == 409 and "the load's rating, from 0.05 W to not given" in e["message"], e


def test_one_hookup_key_never_stands_for_two_sets_of_checks(app):
    """The key is what a confirmation is checked against: two hookups whose checks (or lead) read differently must never
    share one, whatever the settings (the load's rating was the one left out)."""
    import random
    c, ctl, srv, tmp = app
    rnd = random.Random(7)
    choices = {("session", "dut"): ["none", "device", "jig"], ("session", "device"): ["", "Amp", "x|pad 3"],
               ("session", "load"): [0, 4, 8], ("session", "loadWatts"): [0, 0.05, 2, 200],
               ("session", "rs"): [100, 220], ("session", "ceiling"): [0, 12],
               ("path", "pad"): [0, 20], ("path", "extL"): [0, -20], ("path", "mode"): ["Balanced", "Unbalanced"],
               ("path", "chan"): ["Both", "Left"]}
    seen = {}
    for _ in range(8):                                               # from a few hookups, each setting moved alone
        base = {}
        for (g, k), vals in choices.items():
            base.setdefault(g, {})[k] = rnd.choice(vals)
        for (g, k), vals in choices.items():
            for v in vals:
                try:
                    ctl.patch_settings({**base, g: dict(base[g], **{k: v})})
                except Exception:
                    continue                                         # a combination the settings refuse
                h = ctl.hookup_info()
                said = (tuple(h["checks"]), h["lead"])
                assert seen.setdefault(h["key"], said) == said, (h["key"], seen[h["key"]], said)
    assert len(seen) > 30


def test_the_command_line_confirms_with_the_key_it_was_given(app, capsys, monkeypatch):
    c, ctl, srv, tmp = app
    from app import client as C
    monkeypatch.setattr(C.Client.__init__, "__defaults__", (None, None, tmp / "api.json", 30.0))
    c.connect(demo=True)
    key = c.hookup()["key"]
    c.set(path={"chan": "Left"})
    capsys.readouterr()
    assert C.main(["confirm", "--by", "Sam, at the bench", "--key", key]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "hookup_changed" and not c.hookup()["confirmed"]
    assert C.main(["confirm", "--by", "Sam, at the bench", "--key", c.hookup()["key"]]) == 0
    assert json.loads(capsys.readouterr().out)["confirmed"]


def test_the_client_confirms_the_checks_it_read_never_the_hookup_up_when_it_sends(app):
    """api2-2 (again): the client filled the key in from a read made as it sent, so a script that printed the checks, saw
    the window change the hookup, and then confirmed with no key confirmed the new checks nobody read. It now sends the key
    of its own last hookup() read, and with none read it sends nothing."""
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.set(session={"dut": "device", "device": "Amp", "load": 0})
    a = Client(srv.url, srv.token)
    h = a.hookup()                                                   # read out to the person
    c.set(session={"load": 4}, path={"extL": -20, "mode": "Unbalanced"})    # meanwhile, at the window
    assert len(c.hookup()["checks"]) != len(h["checks"])
    with pytest.raises(ClientError) as x:
        a.confirm_hookup(by="Sam, in chat: as you read it out")
    assert x.value.status == 409 and x.value.code == "hookup_changed" and "the load, from none to 4 Ω" in x.value.message
    assert c.hookup()["confirmed"] is False and ctl.hookup is None
    # a client that never read the checks has nothing to confirm: refused before anything is sent
    fresh = Client(srv.url, srv.token)
    with pytest.raises(ClientError) as x:
        fresh.confirm_hookup(by="Sam, in chat")
    assert x.value.status == 400 and x.value.code == "bad_request" and "hasn't read the hookup's checks" in x.value.message
    assert "Nothing was sent" in x.value.message and c.hookup()["confirmed"] is False
    assert not any(e["text"].startswith("Hookup confirmed") for e in c.log())
    # read again, the checks as they now are: confirmed
    n = len(a.hookup()["checks"])
    done = a.confirm_hookup(by="Sam, in chat: as you read it out")
    assert done["confirmed"] and len(done["checks"]) == n


def test_the_command_line_needs_the_key_and_the_prompt_it_was_shown(app, capsys, monkeypatch):
    """The command line's confirm and continue run in a process of their own, which read nothing: without --key or
    --prompt they would confirm the hookup, or answer the prompt, up when they are sent. Both are required."""
    c, ctl, srv, tmp = app
    from app import client as C
    monkeypatch.setattr(C.Client.__init__, "__defaults__", (None, None, tmp / "api.json", 30.0))
    c.connect(demo=True)
    for argv in (["confirm", "--by", "Sam, at the bench"], ["continue", "j0001", "--by", "Sam, at the bench"]):
        with pytest.raises(SystemExit) as x:
            C.main(argv)
        assert x.value.code == 2, argv
        assert ("--key" if argv[0] == "confirm" else "--prompt") in capsys.readouterr().err
    assert not c.hookup()["confirmed"]


def test_how_many_checks_a_hookup_has_as_the_docs_give_them(app):
    """api2-20: the docs gave the jig four checks and left out the pad and unbalanced wiring."""
    c, ctl, srv, tmp = app
    c.connect(demo=True)

    def n(**patch):
        c.set(**patch)
        return len(c.hookup()["checks"])
    plain = dict(session={"dut": "none", "load": 0, "ceiling": 0}, path={"pad": 0, "extL": 0, "extR": 0, "mode": "Balanced"})
    assert n(**plain) == 4                                             # a loopback: its cables are one check (0.43.0)
    assert n(path={"pad": 20}) == 5
    assert n(path={"pad": 0, "extL": -20, "extR": -20}) == 5
    assert n(path={"extL": 0, "extR": 0}, session={"ceiling": 10}) == 5
    assert n(session={"ceiling": 0, "dut": "device", "device": "Amp", "load": 8}) == 6
    assert n(path={"pad": 20}) == 7
    assert n(path={"pad": 0}, session={"load": 0}) == 5
    assert n(path={"mode": "Unbalanced"}) == 6                         # unbalanced inputs: a terminator on each IN-
    assert n(session={"dut": "jig", "rs": 100}) == 5
    assert n(session={"ceiling": 10}) == 5 and n(path={"pad": 20}) == 5      # the jig's ceiling is never raised; no attenuator
    docs = (Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text()
    para = docs[docs.index("- `POST /api/v1/hookup/confirm`"):]
    para = para[:para.index("\n- `POST /api/v1/hookup/revoke`")]
    words = " ".join(para.split())
    assert "five on a plain hookup with a device, four on a plain loopback" in words and "the impedance jig has five, whatever else is set" in words
    assert "an attenuator after the outputs (`path.pad`)" in words and "unbalanced inputs" in words


def test_get_runs_gives_a_verdict_only_for_a_run_kept_with_limits_on(app):
    """Audit consistency2-1: every run is graded, but the runs list (and the film strip drawn from it) keeps a verdict only
    for a run kept with limits on; each run says which (limitsOn). The run's record keeps its verdict as graded."""
    c, ctl, srv, tmp = app
    c.connect(demo=True)
    c.confirm_hookup(key=c.hookup()["key"], by="test")
    c.set(limits={"thd": 0.0})
    off = c.run("thd", wait=True)["runIds"][0]
    c.set(limits={"on": True})
    on = c.run("thd", wait=True)["runIds"][0]
    runs = {r["id"]: r for r in c.runs()}
    assert runs[off]["verdict"] is None and runs[off]["limitsOn"] is False
    assert runs[on]["verdict"] is True and runs[on]["limitsOn"] is True
    kept = c.run_record(off)["verdict"]
    assert kept["pass"] is True and kept["limitsOn"] is False


def _cli_on(srv, monkeypatch, capsys):
    """python -m app.client against this demo server (never the default api.json): (exit code, what it printed)."""
    from app import client as C
    real = C.Client
    monkeypatch.setattr(C, "Client", lambda *a, **k: real(srv.url, srv.token))

    def cli(*args):
        capsys.readouterr()
        try:
            code = C.main([str(x) for x in args])
        except SystemExit as e:
            code = e.code
        return code, capsys.readouterr().out
    return cli


def test_the_command_line_s_readings_say_what_passed_what_failed_and_a_marginal_pass_api2_14(app, capsys, monkeypatch):
    c, ctl, srv, tmp = app
    cli = _cli_on(srv, monkeypatch, capsys)
    c.connect(demo=True)
    c.hookup()
    c.confirm_hookup(by="the test")
    c.run("thd", wait=True)
    c.set(limits={"thd": -60})
    # limits off (the default): the run's verdict isn't in force, so no grade is printed, as the window shows none
    # (api-06-b7-1)
    assert c.readings("thd")["verdict"]["limitsOn"] is False
    code, out = cli("readings", "thd")
    lines = [x.strip() for x in out.splitlines()]
    assert code == 0 and not {"PASS", "FAIL", "MARGINAL"} & set(lines), out
    assert not [x for x in lines if x.startswith("THD+N, limit ")], out
    c.set(limits={"on": True})
    # the own limit passes and a limit on Gain fails: the Gain rule is named as failed, THD+N's own limit as passed
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": 3}])
    # (changed on purpose, 0.44.0: the run, saved with Limits off, keeps no verdict until it is regraded on request)
    c.request("POST", "/api/v1/results/thd/analysis", {"mode": "as measured", "regrade": True, "run": c.results("thd")["runId"]})
    code, out = cli("readings", "thd")
    lines = [x.strip() for x in out.splitlines()]
    assert code == 0 and "FAIL" in lines, out
    assert [x for x in lines if x.startswith("THD+N, limit -60.0 dB: pass")], out
    assert [x for x in lines if x.startswith("Gain, at least 3.00 dB: fail")], out
    # a rule inside its margin: MARGINAL, never a plain PASS
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -1, "max": 0.02, "margin": 0.5}])
    assert c.readings("thd")["verdict"]["marginal"]
    code, out = cli("readings", "thd")
    lines = [x.strip() for x in out.splitlines()]
    assert "MARGINAL" in lines and "PASS" not in lines and [x for x in lines if x.startswith("Gain, ") and x.split(": ")[1].startswith("marginal")], out
    # a rule on a reading the run hasn't: said not read, and why
    c.set_limit_rules([{"meas": "thd", "reading": "Levl", "min": 3}])
    code, out = cli("readings", "thd")
    assert "Levl: not read: no reading of that name in this run" in out and "PASS" in out.split(), out


def test_the_command_line_sets_a_text_setting_to_what_was_typed_api2_15(app, capsys, monkeypatch):
    c, ctl, srv, tmp = app
    cli = _cli_on(srv, monkeypatch, capsys)
    code, out = cli("set", "session.model=300")
    assert code == 0 and json.loads(out)["settings"]["session"]["model"] == "300", out
    code, out = cli("set", "session.operator=1e3", 'session.device="Line stage"')
    s = json.loads(out)["settings"]["session"]
    assert code == 0 and s["operator"] == "1e3" and s["device"] == "Line stage", out
    code, out = cli("set", "thd.freq=1000")                  # a number setting still takes a number
    assert code == 0 and json.loads(out)["settings"]["thd"]["freq"] == 1000, out


def test_runs_side_by_side_are_analysed_as_the_page_is_set_unless_asked_as_measured(app):
    """consistency2-3: the table took each run as it was measured, so a second noise run made after Weighting was set to A
    read 2.6 dB quieter than the first, and the run on show's column contradicted its own tile once the page was set back."""
    c, ctl, srv, tmp = app
    c.connect()
    c.set(noise={"fft": 16384, "weight": "None"})
    c.confirm_hookup(key=c.hookup()["key"], by="pytest")
    first = c.run("noise", wait=True)["runIds"][-1]
    c.set(noise={"weight": "A"})
    second = c.run("noise", wait=True)["runIds"][-1]
    c.set(noise={"weight": "None"})
    c.overlays("noise", [first])
    t = c.compare("noise")
    assert [r["id"] for r in t["runs"]] == [first, second] and t["analysis"] == "now"
    assert t["analysisWords"].startswith("Recalculated on ") and t["differs"] == [] and all(r["note"] is None for r in t["runs"])
    cells = next(r for r in t["rows"] if r["reading"] == "Noise (band, weighting)")["L"]
    a, b = (float(x.split()[0]) for x in cells)
    assert abs(a - b) < 0.3                                              # the same noise, analysed alike
    shown = c.results("noise")["results"]["channels"]["L"]["rms"]
    assert b == round(shown, len(cells[1].split()[0].split(".")[1]))     # the run on show's column is its tile's figure
    m = c.compare("noise", analysis="measured")
    cells = next(r for r in m["rows"] if r["reading"] == "Noise (band, weighting)")["L"]
    a2, b2 = (float(x.split()[0]) for x in cells)
    assert b2 - a2 < -2.0 and m["analysis"] == "measured" and "Weighting" in m["differs"]
    assert m["analysisWords"].startswith("As measured") and "Weighting differs between the runs" in m["analysisWords"]
    text = c.compare("noise", csv=True)
    assert text.splitlines()[0].startswith('analysis,"Recalculated on ') and text.splitlines()[1].startswith("reading,")
    assert "Weighting differs" in c.compare("noise", csv=True, analysis="measured").splitlines()[0]
    saved = c.save_compare("noise", analysis="measured")
    assert saved["analysis"] == "measured" and Path(saved["path"]).read_text(encoding="utf-8").startswith('analysis,"As measured')
    with pytest.raises(ClientError) as e:
        c.compare("noise", analysis="later")
    assert e.value.status == 400 and e.value.code == "bad_analysis"
