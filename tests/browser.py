"""The window's page in a rendering browser, for the tests that measure what is drawn (a line's length, a box's edge,
what the first screen holds): headless Chrome with a profile of its own in a temporary folder, driven over its
DevTools protocol by Node (tests/browser_drive.mjs), against the program's own server on the simulated analyzer.
Skipped where either is missing. Nothing of the person's: no profile, no project, no port of theirs.

    with Browser(tmp_path) as b:                       # one browser for a test
        out = b.run(url, width, height, ready_js, [{"eval": "..."}, {"key": "ArrowRight", "times": 5}, ...])"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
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


class Browser:
    def __init__(self, tmp: Path):
        self.tmp = Path(tmp)
        self.proc: Optional[subprocess.Popen] = None
        self.devtools = ""

    def __enter__(self) -> "Browser":
        prof = self.tmp / "chrome-profile"
        prof.mkdir(parents=True, exist_ok=True)
        # a home of its own as well as a profile: nothing is read from or written to the person's; no keychain asked
        home = self.tmp / "chrome-home"
        home.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={prof}",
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
        return self

    def run(self, url: str, width: int, height: int, ready: str, steps: List[Dict[str, Any]], timeout: float = 120) -> List[Any]:
        plan = self.tmp / f"plan-{time.monotonic_ns()}.json"
        plan.write_text(json.dumps({"devtools": self.devtools, "url": url, "width": width, "height": height, "ready": ready,
                                    "steps": steps}), encoding="utf-8")
        p = subprocess.run([NODE, str(HERE / "browser_drive.mjs"), str(plan)], capture_output=True, text=True, timeout=timeout)
        ans = json.loads(p.stdout.strip().splitlines()[-1])
        assert ans["ok"], ans.get("error")
        return ans["out"]

    def __exit__(self, *exc) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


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
