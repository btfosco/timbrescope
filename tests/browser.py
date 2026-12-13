"""The window's page in a rendering browser, for the tests that measure what is drawn (a line's length, a box's edge,
what the first screen holds): headless Chrome with a profile of its own in a temporary folder, driven over its
DevTools protocol by Node (tests/browser_drive.mjs), against the program's own server on the simulated analyzer.
Skipped where either is missing. Nothing of the person's: no profile, no project, no port of theirs.

    with Browser(tmp_path) as b:                       # a browser of its own for a test
        out = b.run(url, width, height, ready_js, [{"eval": "..."}, {"key": "ArrowRight", "times": 5}, ...])

One Chrome and one Node driver serve all of a test process's Browsers (started with the first, stopped when the
process ends): each Browser is a browser context of its own in it, with storage of its own as a fresh profile has
(what a page keeps in localStorage stays from one run to the next of the same Browser, never to another), removed
when the Browser is left. Each run opens a tab of its own, as it always did. After a driver that did not answer in time
or died, or a context that could not be removed, Chrome is stopped and the next Browser starts a fresh one."""
from __future__ import annotations

import atexit
import json
import os
import select
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

HERE = Path(__file__).resolve().parent
CHROME = os.environ.get("TIMBRESCOPE_TEST_CHROME") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
NODE = shutil.which("node")


def available() -> bool:
    return bool(NODE) and Path(CHROME).exists()


need_browser = pytest.mark.skipif(not available(), reason="a rendering browser (Google Chrome) and Node are needed")


class _Shared:
    """The test process's one Chrome and one Node driver, started on first use, stopped at exit (by their pids)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.chrome: Optional[subprocess.Popen] = None
        self.driver: Optional[subprocess.Popen] = None
        self.devtools = ""
        self.folder: Optional[Path] = None

    def start(self) -> None:
        if self.chrome is not None and self.chrome.poll() is None:
            return
        self.folder = Path(tempfile.mkdtemp(prefix="timbrescope-chrome-"))
        prof = self.folder / "chrome-profile"
        prof.mkdir()
        # a home of its own as well as a profile: nothing is read from or written to the person's; no keychain asked
        home = self.folder / "chrome-home"
        home.mkdir()
        self.chrome = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={prof}",
                                        "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio",
                                        "--disable-background-networking", "--use-mock-keychain", "--password-store=basic",
                                        "--disable-crash-reporter", "--disable-breakpad", "--disable-smooth-scrolling", "about:blank"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, HOME=str(home)))
        port_file = prof / "DevToolsActivePort"
        for _ in range(200):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.05)
        self.devtools = "http://127.0.0.1:" + port_file.read_text().split()[0]
        atexit.register(self.stop)

    def ask(self, req: dict, timeout: float) -> dict:
        """One request to the driver (started if need be), its answer; the driver is stopped if it does not answer in
        `timeout` seconds (subprocess.TimeoutExpired, as a run that took too long always gave)."""
        if self.driver is None or self.driver.poll() is not None:
            self.driver = subprocess.Popen([NODE, str(HERE / "browser_drive.mjs"), "--serve"], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        d = self.driver
        d.stdin.write(json.dumps(dict(req, devtools=self.devtools)) + "\n")
        d.stdin.flush()
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0 or not select.select([d.stdout], [], [], left)[0]:
                if time.monotonic() >= end:
                    # (Chrome stopped with its driver: a tab left at work in it is state the next test never had)
                    self.stop()
                    raise subprocess.TimeoutExpired("browser_drive.mjs --serve", timeout)
                continue
            line = d.stdout.readline()
            if not line:
                self.stop()
                raise RuntimeError("the browser's driver ended without an answer")
            if line.strip():
                return json.loads(line)

    def _stop_driver(self) -> None:
        d, self.driver = self.driver, None
        if d is not None and d.poll() is None:
            d.kill()
            d.wait()

    def stop(self) -> None:
        self._stop_driver()
        c, self.chrome = self.chrome, None
        if c is not None and c.poll() is None:
            c.terminate()
            try:
                c.wait(10)
            except subprocess.TimeoutExpired:
                c.kill()
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)


_SHARED = _Shared()


class Browser:
    def __init__(self, tmp: Path):
        self.tmp = Path(tmp)
        self.context = ""

    def __enter__(self) -> "Browser":
        with _SHARED.lock:
            _SHARED.start()
            ans = _SHARED.ask({"op": "context"}, 60)
        assert ans["ok"], ans.get("error")
        self.context = ans["id"]
        return self

    @property
    def devtools(self) -> str:
        return _SHARED.devtools

    def run(self, url: str, width: int, height: int, ready: str, steps: List[Dict[str, Any]], timeout: float = 120) -> List[Any]:
        with _SHARED.lock:
            ans = _SHARED.ask({"url": url, "width": width, "height": height, "ready": ready, "steps": steps,
                               "context": self.context}, timeout)
        assert ans["ok"], ans.get("error")
        return ans["out"]

    def __exit__(self, exc_type, exc, tb) -> None:
        why = ""
        if self.context and _SHARED.chrome is not None and _SHARED.chrome.poll() is None:
            with _SHARED.lock:
                try:
                    ans = _SHARED.ask({"op": "dispose", "id": self.context}, 60)
                    if not ans.get("ok"):
                        why = str(ans.get("error"))
                except (subprocess.TimeoutExpired, RuntimeError) as e:
                    why = f"{type(e).__name__}: {e}"
                if why:
                    _SHARED.stop()             # (what the context held could not be removed: the next Browser starts afresh)
        self.context = ""
        if why:
            # (reported, never passed over: a failure of the test where it had none of its own, a warning beside its own)
            if exc_type is None:
                raise RuntimeError(f"the browser context could not be removed: {why}")
            import warnings
            warnings.warn(f"the browser context could not be removed: {why}")


def serve_run(tmp: Path, record: dict):
    """A controller on the simulated analyzer and its server, with `record` kept as a run of a project and put on show
    on Level & distortion: (controller, server). The caller shuts both down."""
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    ctl.new_project("Page", {"dut": "none"})
    res = record["results"]
    if res.get("generic"):
        ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files"}})
    info = ctl.session.add_run("thd", record.get("settings") or ctl.settings, E.Raw("thd", 192000, {}), res, record.get("verdict"))
    ctl.open_run(info["id"])
    ctl.set_view({"page": "thd"})
    return ctl, srv


READY = "!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && document.querySelector('#tiles .pc'))"
