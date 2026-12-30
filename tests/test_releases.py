"""The notice of a newer release (app/releases.py): one question as the window opens, answered here by a stand-in on
127.0.0.1. GitHub is never asked: tests/conftest.py turns the question off for the whole suite."""
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import APP_VERSION
from app import releases as RL
from app.controller import Controller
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
            self.send_response(status)
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            for k, v in {"Content-Length": str(len(raw)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    srv.asked, srv.wait = [], 0.0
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
    assert os.environ[RL.CHECK_ENV] == "off" and RL.host() is None and ctl.look_for_release() is None
    monkeypatch.delenv(RL.CHECK_ENV)
    assert RL.host() == RL.HOST == "https://api.github.com"
    for other in ("0", "no", "http://localhost:1", "http://127.0.0.1.example.com", "http://127.0.0.1@example.com/", "https://api.github.com", "http://[", "OFF"):
        monkeypatch.setenv(RL.CHECK_ENV, other)                     # nothing but an address on this Mac is ever asked
        assert RL.host() is None, other


def test_where_it_asks_is_named_in_one_place():
    named = [str(p.relative_to(ROOT)) for top in ("app", "dac", "qa403") for p in (ROOT / top).rglob("*")
             if p.suffix in (".py", ".js", ".html") and re.search(r"api\.github\.com|btfosco/timbrescope", p.read_text(encoding="utf-8"))]
    assert named == ["app/releases.py"]


def test_versions_are_compared_as_numbers():
    new = lambda tag, have: RL.newer({"version": tag, "url": PAGE}, have) is not None      # noqa: E731
    assert new("0.100.0", "0.99.0") and new("1.0", "0.99.9") and new("0.75.1", "0.75.0")
    assert not new("0.99.0", "0.100.0") and not new("0.75.0", "0.75.0") and not new("0.75", "0.75.0") and not new("0.9.9", "0.75.0")
    assert RL.numbers("v0.76.0") == (0, 76, 0) and RL.numbers("0.76") == (0, 76, 0)
    assert [RL.numbers(x) for x in ("0.76.0-beta", "latest", "", "1.2.3.4", None, 76, "٣.1")] == [None] * 7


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
    ((302, b"", {"Location": "http://localhost:1/x"}), "not known: the answer sent the question to another host")])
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


def test_the_link_leads_only_to_this_program_s_releases(github):
    for url in ("https://example.com/", "javascript:alert(1)", PAGE + '"><script>', "https://github.com/btfosco/timbrescope/releases/tag/../../../x/y", 5, None):
        github.reply = (200, {"tag_name": "v0.999.0", "html_url": url}, {})
        assert RL.ask(github.url)["url"] == "https://github.com/btfosco/timbrescope/releases", url


def test_the_preference_turns_it_off(github, ctl):
    assert ctl.store.prefs()["checkForRelease"] is True
    ctl.set_prefs({"checkForRelease": False})
    assert ctl.look_for_release() is None and github.asked == []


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
            assert got["text"] == f"Version 0.999.0 is available. You have {APP_VERSION}. Open the release’s page"
            assert (got["href"], got["target"]) == (PAGE, "_blank") and "noopener" in got["rel"]
            assert got["dialogs"] == 0 and got["above"] and got["closed"] and got["stays"] == 0
            # the setting, with no project open too: off takes the line away
            ctl.set_view({"page": "analyzer"})
            got = b.run(srv.url + "/", 1440, 900, "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('[data-act=\"pref-release\"]'))", [{"eval": LOOK % """
              await until(() => line().length === 1); const p = document.querySelector('[data-act="pref-release"]').closest('.panel'), out = { card: p.textContent };
              p.querySelector('[data-act="pref-release"][data-v="false"]').click(); await until(() => QA.S.server.prefs.checkForRelease === false && !line().length); return out;"""}])[0]
            assert "Asks GitHub once at startup. Downloads nothing." in got["card"] and "Version 0.999.0 is available." in got["card"]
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
