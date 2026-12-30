"""The notice of a newer release (app/releases.py): one question as the window opens, answered here by a stand-in on
127.0.0.1. GitHub is never asked: tests/conftest.py turns the question off for the whole suite."""
import http.server
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import APP_VERSION
from app import releases as RL
from app import store as SR
from app import uninstall as UN
from app.controller import ApiError, Controller
from app.store import Store
from browser import Browser, need_browser

ROOT = Path(__file__).resolve().parents[1]
PAGE = "https://github.com/btfosco/timbrescope/releases/tag/v0.999.0"


@pytest.fixture
def github(monkeypatch):
    """The stand-in: `reply` (status, body, headers) is what it answers, `asked` what it was asked."""
    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            srv.asked.append((self.path, dict(self.headers)))
            status, body, headers = srv.reply
            time.sleep(srv.wait)
            if self.path.startswith("/moved/"):
                status, body, headers = 200, {"tag_name": "v0.999.9"}, {}
            self.send_response(status)
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            for k, v in {"Content-Length": str(len(raw)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            for i in range(0, len(raw), srv.piece or max(len(raw), 1)):
                try:
                    self.wfile.write(raw[i:i + (srv.piece or len(raw))])
                except OSError:                                      # (given up at the other end)
                    return
                time.sleep(0.05 if srv.piece else 0)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    srv.asked, srv.wait, srv.piece = [], 0.0, 0
    srv.reply = (200, {"tag_name": "v0.999.0", "html_url": PAGE}, {})
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv(RL.CHECK_ENV, srv.url)
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    yield c
    c.shutdown()


def log_of(ctl) -> list:
    text = (ctl.store.config_dir / "events.log").read_text(encoding="utf-8")
    return [x.split("New release: ")[1] for x in text.splitlines() if "New release: " in x]


def test_the_suite_never_asks_github(monkeypatch, ctl):
    """Whatever the variable says, or without it: under pytest nobody but a stand-in on this Mac is asked."""
    assert os.environ[RL.CHECK_ENV] == "off" and RL.host() is None and ctl.look_for_release() is None
    monkeypatch.delenv(RL.CHECK_ENV)
    assert RL.HOST == "https://api.github.com" and RL.host() is None and ctl.look_for_release() is None
    for other in ("0", "no", "", "http://localhost:1", "http://127.0.0.1.example.com", "http://127.0.0.1@example.com/", "https://api.github.com", "http://[", "OFF"):
        monkeypatch.setenv(RL.CHECK_ENV, other)                     # nothing but an address on this Mac is ever asked
        assert RL.host() is None, other
    # outside pytest: GitHub, and only without the variable
    code = "from app import releases as R; print(R.host())"
    env = {k: v for k, v in os.environ.items() if k not in (RL.CHECK_ENV, "PYTEST_CURRENT_TEST")}
    for value, said in ((None, RL.HOST), ("off", "None"), ("http://127.0.0.1:9", "http://127.0.0.1:9")):
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**env, **({RL.CHECK_ENV: value} if value else {})}, capture_output=True, text=True, timeout=60)
        assert r.stdout.strip() == said, r.stderr


def test_where_it_asks_is_named_in_one_place():
    named = [str(p.relative_to(ROOT)) for top in ("app", "dac", "qa403") for p in (ROOT / top).rglob("*")
             if p.suffix in (".py", ".js", ".html") and re.search(r"api\.github\.com|btfosco/timbrescope", p.read_text(encoding="utf-8"))]
    assert named == ["app/releases.py"]


def test_versions_are_compared_as_numbers():
    new = lambda tag, have: RL.newer({"version": tag, "url": PAGE}, have) is not None      # noqa: E731
    assert new("0.100.0", "0.99.0") and new("1.0", "0.99.9") and new("0.75.1", "0.75.0")
    assert not new("0.99.0", "0.100.0") and not new("0.75.0", "0.75.0") and not new("0.75", "0.75.0") and not new("0.9.9", "0.75.0")
    assert RL.numbers("v0.76.0") == (0, 76, 0) and RL.numbers("0.76") == (0, 76, 0)
    assert [RL.numbers(x) for x in ("0.76.0-beta", "latest", "", "1.2.3.4", None, 76, "٣.1", "v...", "..", "v1", "vv1.2", " 1.2", "1.2\n", "1.2.", ".1.2")] == [None] * 15


def test_a_newer_release_is_in_the_state_and_one_line_of_the_log(github, ctl):
    rev = ctl.state()["rev"]
    ctl.look_for_release().join(10)
    s = ctl.state()
    assert s["newRelease"] == {"version": "0.999.0", "url": PAGE, "have": APP_VERSION} and s["rev"] > rev
    assert log_of(ctl) == ["0.999.0 is available"]
    (path, headers), = github.asked
    assert path == "/repos/btfosco/timbrescope/releases/latest"
    # the app's name and version, and nothing else that isn't the request itself
    assert headers.pop("User-Agent") == f"Timbrescope/{APP_VERSION}"
    assert set(headers) <= {"Host", "Connection", "Accept-Encoding"}


@pytest.mark.parametrize("reply,said", [
    ((200, {"tag_name": "v" + APP_VERSION, "html_url": PAGE}, {}), f"none newer (the latest is {APP_VERSION})"),
    ((200, {"tag_name": "v0.1.0"}, {}), "none newer (the latest is 0.1.0)"),
    ((404, {"message": "Not Found"}, {}), "not known: no release is published there (HTTP 404)"),
    ((403, {"message": "rate limit"}, {}), "not known: HTTP 403"),
    ((200, b"<html>", {}), "not known: JSONDecodeError"),
    ((200, b"\xff\xfe\x00", {}), "not known: UnicodeDecodeError"),
    ((200, [1], {}), "not known: the answer names no version"),
    ((200, {"tag_name": "nightly"}, {}), "not known: the answer names no version"),
    ((200, {"tag_name": "..."}, {}), "not known: the answer names no version"),
    ((200, {"tag_name": "v0.999.0", "draft": True}, {}), "not known: v0.999.0 is not a finished release"),
    ((200, {"tag_name": "v0.999.0", "prerelease": True}, {}), "not known: v0.999.0 is not a finished release"),
    ((200, b'{"tag_name": "v0.999.0", "body": "' + b"x" * RL.MOST_BYTES + b'"}', {}), "not known: the answer is too long"),
    ((302, b"", {"Location": "http://localhost:1/x"}), "not known: the answer sent the question to another address (HTTP 302)")])
def test_with_nothing_newer_or_no_answer_nothing_is_shown(github, ctl, reply, said):
    github.reply = reply
    ctl.look_for_release().join(10)
    assert ctl.state()["newRelease"] is None and len(log_of(ctl)) == 1 and log_of(ctl)[0].startswith(said), log_of(ctl)


def test_no_network_is_a_line_in_the_log(monkeypatch, ctl):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]                                   # (bound and not listening: refused)
        monkeypatch.setenv(RL.CHECK_ENV, f"http://127.0.0.1:{port}")
        ctl.look_for_release().join(10)
    assert ctl.state()["newRelease"] is None and log_of(ctl)[0].startswith("not known: ")


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_no_redirect_is_followed_not_even_on_the_same_host(github, code):
    github.reply = (code, b"", {"Location": github.url + "/moved/latest"})
    with pytest.raises(RL.NoAnswer):
        RL.ask(github.url)
    assert [p for p, _ in github.asked] == ["/repos/btfosco/timbrescope/releases/latest"]


def test_a_slow_answer_holds_nothing_up_and_is_given_up(github, ctl):
    github.wait = 1.5
    t0 = time.monotonic()
    t = ctl.look_for_release()
    ctl.state()
    assert time.monotonic() - t0 < 1.0 and t.is_alive() and t.daemon
    with pytest.raises(RL.NoAnswer):
        RL.ask(github.url, limit=0.3)
    t.join(10)
    assert RL.LIMIT_S == 5.0


def test_the_limit_is_for_the_whole_question(github, monkeypatch):
    """A body that comes in little pieces, each within the time, and a name that is looked up for longer than it."""
    github.piece = 1                                                 # (a whole answer would take over 2 s)
    t0 = time.monotonic()
    with pytest.raises(RL.NoAnswer, match="no whole answer within 0.4 s"):
        RL.ask(github.url, limit=0.4)
    assert time.monotonic() - t0 < 1.5
    github.piece, over = 0, threading.Event()
    real = socket.getaddrinfo

    def slow(*a, **kw):
        over.wait(20)
        return real(*a, **kw)
    monkeypatch.setattr(socket, "getaddrinfo", slow)
    github.asked.clear()
    t0 = time.monotonic()
    with pytest.raises(RL.NoAnswer, match="no whole answer within 0.3 s"):
        RL.ask(github.url, limit=0.3)
    assert time.monotonic() - t0 < 1.5 and github.asked == []
    over.set()                                                       # what it brings later is dropped


def test_the_link_is_made_here_from_the_tag(github):
    for url in ("https://example.com/", "javascript:alert(1)", PAGE + '"><script>', PAGE.replace("0.999.0", "0.1.0"), 5, None):
        github.reply = (200, {"tag_name": "v0.999.0", "html_url": url}, {})
        assert RL.ask(github.url) == {"version": "0.999.0", "url": PAGE}, url
    github.reply = (200, {"tag_name": "0.999"}, {})
    assert RL.ask(github.url)["url"] == "https://github.com/btfosco/timbrescope/releases/tag/0.999"


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl to make a certificate")
def test_over_https_the_certificate_is_checked(github, tmp_path, monkeypatch):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    config = tmp_path / "openssl.cnf"
    config.write_text("[req]\ndistinguished_name=n\nx509_extensions=e\nprompt=no\n[n]\nCN=127.0.0.1\n[e]\nsubjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:TRUE\n"
                      "keyUsage=critical,digitalSignature,keyCertSign\nsubjectKeyIdentifier=hash\n")
    subprocess.run([shutil.which("openssl"), "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", str(config), "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True, timeout=60)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), github.RequestHandlerClass)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    srv.handle_error = lambda *a: None                               # (a handshake that the other end gave up)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"https://127.0.0.1:{srv.server_address[1]}"
    try:
        with pytest.raises(RL.NoAnswer, match="CERTIFICATE_VERIFY_FAILED"):          # nobody vouches for it
            RL.ask(base)
        assert github.asked == []
        monkeypatch.setenv("SSL_CERT_FILE", str(cert))
        assert RL.ask(base) == {"version": "0.999.0", "url": PAGE} and len(github.asked) == 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_preference_turns_it_off(github, ctl):
    assert ctl.store.prefs()["checkForRelease"] is True
    ctl.set_prefs({"checkForRelease": False})
    assert ctl.look_for_release() is None and github.asked == []


@pytest.mark.parametrize("saved", ["{ torn", "[]", '{"checkForRelease": "yes"}', '{"checkForRelease": null}', '{"checkForRelease": 0}', b"\xff\xfe", None])
def test_a_preference_that_can_t_be_read_is_off(github, ctl, saved):
    p = ctl.store.config_dir / "prefs.json"
    if saved is None:                                                # (a folder where the file should be)
        p.mkdir()
    else:
        p.write_bytes(saved if isinstance(saved, bytes) else saved.encode())
    assert ctl.look_for_release() is None and github.asked == []


def test_with_nothing_saved_it_is_on(github, ctl):
    (ctl.store.config_dir / "prefs.json").unlink(missing_ok=True)
    ctl.look_for_release().join(10)
    assert len(github.asked) == 1


@pytest.mark.parametrize("saved", [b'{"checkForRelease": true, "x": "\xff\xfe"}', b"[1, 2]", b"[]", b'"x"', b"null", b"{ torn", b"", b"[" * 100000,
                                   b'{"followRuns": 1e999}', b'{"followRuns": NaN}', b'{"checkForRelease": true, "later": [-Infinity]}'])
def test_damaged_preferences_are_kept_aside_and_the_app_opens(github, tmp_path, saved):
    """The app opens with the defaults, but asks GitHub nothing: that may have been turned off."""
    config = tmp_path / "config"
    config.mkdir()
    (config / "prefs.json").write_bytes(saved)
    for _ in range(2):                                              # (the next start finds sound preferences, and the question still off)
        c = Controller(Store(tmp_path / "projects", config_dir=config), demo=True)
        try:
            assert c.store.prefs() == {**SR.DEFAULT_PREFS, "checkForRelease": False} and not c.store.asks_for_release()
            assert (config / "events.log").read_text(encoding="utf-8").count("prefs.unreadable.json") == 1
            assert (config / "prefs.unreadable.json").read_bytes() == saved and not (config / "prefs.unreadable-2.json").exists()
        finally:
            c.shutdown()
    assert UN.foreign(config) == []
    c.store.set_prefs({"checkForRelease": True})
    assert c.store.asks_for_release()


def test_preferences_damaged_while_the_app_runs(ctl):
    p = ctl.store.config_dir / "prefs.json"
    p.write_bytes(b"\xff")
    assert ctl.store.prefs()["checkForRelease"] is False
    ctl.set_prefs({"followRuns": False})                             # another choice made: the damaged file is kept, the question stays off
    assert p.with_name("prefs.unreadable.json").read_bytes() == b"\xff"
    assert json.loads(p.read_text()) == {**SR.DEFAULT_PREFS, "followRuns": False, "checkForRelease": False}


def test_a_damaged_file_that_can_t_be_kept_aside_is_never_written_over(github, tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    p = config / "prefs.json"
    p.write_bytes(b"\xff")
    p.chmod(0)                                                      # (no copy of it can be made, but the folder can be written in)
    c = Controller(Store(tmp_path / "projects", config_dir=config), demo=True)
    try:
        assert c.store.prefs() == {**SR.DEFAULT_PREFS, "checkForRelease": False}             # (it opens, with the defaults)
        with pytest.raises(ApiError) as e:
            c.set_prefs({"followRuns": False})
        assert e.value.status == 500 and e.value.code == "not_saved" and "Permission denied" in e.value.message and str(p) in e.value.message
        p.chmod(0o600)
        assert p.read_bytes() == b"\xff" and not list(config.glob("prefs.unreadable*"))
        # kept aside, but the new file can't be written, and the copy can't be taken away again: still nothing is written over
        real = SR._replace_with

        def full(path, write, *a):
            if path.name == "prefs.json":
                raise OSError(28, "No space left on device")
            real(path, write, *a)

        def held(self, missing_ok=False):
            raise PermissionError(1, "Operation not permitted")
        with monkeypatch.context() as m:
            m.setattr(SR, "_replace_with", full)
            m.setattr(Path, "unlink", held)
            with pytest.raises(ApiError, match="No space left on device"):
                c.set_prefs({"followRuns": False})
            Store(tmp_path / "projects", config_dir=config)          # (nor does it keep the app from opening)
        assert p.read_bytes() == b"\xff"
        assert c.set_prefs({"followRuns": False})["followRuns"] is False                     # (it can be kept aside now)
    finally:
        c.shutdown()


def test_a_preference_of_another_type_takes_the_default(tmp_path):
    """Said in the log; whether GitHub is asked is off then, as for any value but on."""
    config = tmp_path / "config"
    config.mkdir()
    (config / "prefs.json").write_text('{"followRuns": 0, "openLastAtStart": "yes", "resultLayout": ["ledger"], "checkForRelease": "no", "later": 7}')
    c = Controller(Store(tmp_path / "projects", config_dir=config), demo=True)
    try:
        assert c.store.prefs() == {**SR.DEFAULT_PREFS, "checkForRelease": False, "later": 7}
        line = [x for x in (config / "events.log").read_text(encoding="utf-8").splitlines() if "of the wrong type" in x]
        assert len(line) == 1 and all(k in line[0] for k in SR.DEFAULT_PREFS)
        assert json.loads((config / "prefs.json").read_text())["later"] == 7 and not list(config.glob("prefs.unreadable*"))
    finally:
        c.shutdown()


def test_the_link_opens_in_the_mac_s_browser(monkeypatch):
    """A click on a link with target=_blank: the web view hands it to pywebview, which opens it in the default browser."""
    if sys.platform != "darwin":
        pytest.skip("macOS's web view")
    webview = pytest.importorskip("webview")
    import WebKit
    import webview.platforms.cocoa as cocoa
    opened = []
    monkeypatch.setattr(cocoa.webbrowser, "open", lambda url, *a: opened.append(url))
    assert webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] is True
    assert "OPEN_EXTERNAL_LINKS_IN_BROWSER" not in "".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").glob("*.py"))
    said = lambda v: lambda self: v                                  # noqa: E731
    url = type("Url", (), {"absoluteString": said(PAGE)})()
    request = type("Request", (), {"URL": said(url), "mainDocumentURL": said(url)})()
    action = type("Action", (), {"navigationType": said(getattr(WebKit, "WKNavigationTypeLinkActivated", 0)), "request": said(request)})()
    delegate = cocoa.BrowserView.BrowserDelegate.alloc().init()
    assert delegate.webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(None, None, action, None) is None
    assert opened == [PAGE]


RUN = """import sys, app.__main__ as M, app.releases as R
from app.controller import Controller
R.HOST = 'http://127.0.0.1:9'                       # (should the question be asked after all, never GitHub)
Controller.look_for_release = lambda self: print('ASKED', flush=True)
M._window = lambda *a: 0
M._headless = lambda *a: 0
sys.exit(M.main(['--demo', '--no-connect', '--port', '0', *sys.argv[1:]]))"""


@pytest.mark.parametrize("args,env,asked", [([], None, True), (["--headless"], None, False), (["--headless"], "http://127.0.0.1:9", True)])
def test_it_is_asked_as_the_window_opens_and_not_without_one(tmp_path, args, env, asked):
    e = {k: v for k, v in os.environ.items() if k != RL.CHECK_ENV}
    e.update({"HOME": str(tmp_path), "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}, **({RL.CHECK_ENV: env} if env else {}))
    r = subprocess.run([sys.executable, "-c", RUN, *args], env=e, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and ("ASKED" in r.stdout) is asked, r.stdout + r.stderr


# ---- in the window --------------------------------------------------------------------------------------------------

LOOK = """(async () => { const until = async (f) => { for (let i = 0; i < 400; i++) { if (f()) return; await new Promise((r) => setTimeout(r, 25)); } throw new Error('not in time: ' + f); };
const line = () => Array.from(document.querySelectorAll('.banner.release')).filter((e) => e.getClientRects().length);
%s })()"""


@need_browser
def test_the_line_in_the_window(tmp_path, ctl):
    from app.server import AppServer
    srv = AppServer(ctl, port=0, api_file=None).start()
    ready = "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('.welcome'))"
    try:
        ctl.new_release = {"version": "0.999.0", "url": PAGE, "have": APP_VERSION}
        with Browser(tmp_path / "b") as b:
            got = b.run(srv.url + "/", 1440, 900, ready, [{"eval": LOOK % """
              await until(() => line().length === 1); const e = line()[0], a = e.querySelector('a'), out = {};
              out.text = e.querySelector('.grow').textContent; out.href = a.href; out.target = a.target; out.rel = a.rel; out.dialogs = document.querySelectorAll('[aria-modal]').length;
              out.above = e.getBoundingClientRect().bottom <= document.querySelector('.welcome').getBoundingClientRect().top;
              e.querySelector('[data-act="release-close"]').click(); await until(() => !line().length); out.closed = true;
              await QA.patch('/api/v1/prefs', { followRuns: false }); await until(() => QA.S.server.prefs.followRuns === false); QA.renderNow(); out.stays = line().length; return out;"""}])[0]
            assert got["text"] == f"Version 0.999.0 is available. You have {APP_VERSION}. Open the release page"
            assert (got["href"], got["target"]) == (PAGE, "_blank") and "noopener" in got["rel"]
            assert got["dialogs"] == 0 and got["above"] and got["closed"] and got["stays"] == 0
            # the setting, with no project open too: off takes the line away
            ctl.set_view({"page": "analyzer"})
            got = b.run(srv.url + "/", 1440, 900, "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('[data-act=\"pref-release\"]'))", [{"eval": LOOK % """
              await until(() => line().length === 1); const p = document.querySelector('[data-act="pref-release"]').closest('.panel'), out = { card: p.textContent };
              p.querySelector('[data-act="pref-release"][data-v="false"]').click(); await until(() => QA.S.server.prefs.checkForRelease === false && !line().length); return out;"""}])[0]
            assert "Asks GitHub at startup for the latest release. Nothing is downloaded." in got["card"] and "Version 0.999.0 is available." in got["card"]
        assert ctl.store.prefs()["checkForRelease"] is False
    finally:
        srv.stop()


@need_browser
def test_the_line_covers_no_result_and_stays_under_the_hookup_sheet(tmp_path, ctl):
    from app.server import AppServer
    ctl.connect()
    ctl.new_project("P", {"dut": "none"})
    ctl.set_view({"page": "thd"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.wait_job(ctl.run("thd")["id"], 120)
    ctl.new_release = {"version": "0.999.0", "url": PAGE, "have": APP_VERSION}
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        with Browser(tmp_path / "b") as b:
            got = b.run(srv.url + "/", 1280, 900, "!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && document.querySelector('#tiles .pc'))", [{"eval": LOOK % """
              await until(() => line().length === 1); const r = line()[0].getBoundingClientRect(), hit = (q) => Array.from(document.querySelectorAll(q)).some((e) => { const x = e.getBoundingClientRect(); return x.width && x.top < r.bottom && x.bottom > r.top && x.left < r.right && x.right > r.left; });
              const out = { over: hit('#tiles .pc, #plot'), last: document.querySelector('#banners').lastElementChild.classList.contains('release') };
              document.querySelector('.bar [data-act="check"]').click(); await until(() => document.querySelector('.hookup-dialog')); const m = line()[0].getBoundingClientRect();
              out.inert = !!line()[0].closest('[inert]'); out.top = document.elementFromPoint(m.left + 20, m.top + 5).closest('#sheet') !== null; return out;"""}])[0]
        assert got == {"over": False, "last": True, "inert": True, "top": True}
    finally:
        srv.stop()
