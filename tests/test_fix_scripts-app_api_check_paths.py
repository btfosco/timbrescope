"""The bench scripts' summaries and results files are kept in the repository, so they must not name the folder a
project sits in when that folder is a person's home or a per-user temporary folder: paths are given from the folder
that holds the project. The scripts run here against a stand-in for the app's client (no app, no analyzer); the kept
captures are scanned for the same forms. The hookup words given with --by are kept on purpose (docs/bench-log.md)."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
HOME = "/Users/someone-else/Documents/Bench"           # a project folder that names an account
PRIVATE = re.compile(r"/Users/[^/\s\"']+/|/private/tmp/|/private/var/folders/|/var/folders/")


def load(name):
    spec = importlib.util.spec_from_file_location(f"_fixcheck_{name}", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stop(Exception):
    pass


def chans():
    one = {"level": -0.1, "thdn": -100.0, "thd": -110.0, "phase": 0.01, "gain1k": 0.0, "phase20": 0.1,
           "phase20k": -1.0, "delayFrames": 12}
    return {"L": dict(one), "R": dict(one)}


class FakeClient:
    """Answers what the scripts ask of the app's client, with the project made at `where`."""

    def __init__(self, where, stop_after_project=False):
        self.where, self.stop = where, stop_after_project
        self.proj = None
        self.seq = 0

    def status(self):
        return {"connected": True, "demo": True, "rate": 48000, "outputOn": None, "armed": False,
                "inputRange": 6, "outputRange": 0}

    def new_project(self, name, location=None, **fields):
        self.proj = {"id": name + ".qa403", "name": name, "path": f"{self.where}/{name}.qa403",
                     "created": "2026-11-24T00:00:00", "fields": dict(fields, name=name), "runs": 0}
        return self.proj

    def set(self, **kw):
        if self.stop:
            raise Stop

    def hookup(self):
        return {"key": "k"}

    def confirm_hookup(self, key, by):
        return {"confirmedBy": by, "checks": []}

    def revoke_hookup(self):
        return {}

    def run(self, m, wait=True, timeout=0):
        return {"id": "j1", "state": "done", "runIds": ["r0001"]}

    def results(self, m, graph=False):
        return {"results": {"summary": "ok", "channels": chans(), "inputRange": 6}}

    def readings(self, m):
        return {"rows": [], "checks": [], "verdict": None}

    def plot(self, *a, **kw):
        return None

    def live_start(self, m):
        return {}

    def live_latest(self, since):
        self.seq += 1
        return {"live": {"seq": self.seq, "averaged": 4, "of": 4}, "tone": {"dbv": -6.0}, "channels": chans()}

    def live_keep(self):
        return {"id": "r0010"}

    def live_stop(self):
        return {}

    def state(self):
        return {"live": {"blocks": 12, "dropped": 0, "underruns": 0}}

    def sequence(self, ms, wait=True, timeout=0):
        return {"state": "done", "results": [{"measurement": m, "summary": "ok", "verdict": None} for m in ms]}

    def report(self, fmt="both"):
        d = f"{self.proj['path']}/reports/2026-11-24_000000"
        return {"dir": d, "files": [f"{d}/r0011_thd.csv", f"{d}/report.pdf"]}


def drive(monkeypatch, name, argv, client):
    mod = load(name)
    monkeypatch.setattr(mod, "Client", lambda *a, **kw: client)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(sys, "argv", [f"{name}.py", *argv])
    return mod.main()


def test_app_api_check_gives_report_paths_from_the_projects_folder(monkeypatch, tmp_path):
    out = tmp_path / "out"
    drive(monkeypatch, "app_api_check", ["--by", "Sam, at the bench: loopback", "--out", str(out), "--quick"],
          FakeClient(HOME))
    summary = (out / "summary.txt").read_text(encoding="utf-8")
    results = (out / "results.json").read_text(encoding="utf-8")
    assert "someone-else" not in summary and "someone-else" not in results
    rep = json.loads(results)["report"]
    assert rep["dir"].startswith("API check ") and rep["files"][-1].endswith(".qa403/reports/2026-11-24_000000/report.pdf")
    assert "report: 2 files in API check " in summary
    assert "Hookup confirmed by: Sam, at the bench: loopback" in summary      # kept on purpose


def test_bench_pass_names_the_project_not_its_folder(monkeypatch, tmp_path):
    out = tmp_path / "out"
    drive(monkeypatch, "bench_pass", ["--by", "Sam, at the bench: loopback", "--out", str(out), "--only", "none"],
          FakeClient(HOME))
    results = (out / "results.json").read_text(encoding="utf-8")
    assert "someone-else" not in results and "someone-else" not in (out / "summary.txt").read_text(encoding="utf-8")
    proj = json.loads(results)["project"]
    assert proj["path"].startswith("Bench pass ") and proj["path"].endswith(".qa403")
    assert json.loads(results)["by"] == "Sam, at the bench: loopback"                    # kept on purpose


@pytest.mark.parametrize("name", ["drive_check", "imd_check", "wave_check"])
def test_small_checks_name_the_project_not_its_folder(monkeypatch, tmp_path, capsys, name):
    with pytest.raises(Stop):
        drive(monkeypatch, name, ["--by", "Sam", "--out", str(tmp_path / "out")], FakeClient(HOME, stop_after_project=True))
    said = capsys.readouterr().out
    assert said.startswith("Project ") and ".qa403" in said
    assert "someone-else" not in said


def test_glitch_check_gives_the_recording_from_the_projects_folder(monkeypatch, tmp_path):
    where = tmp_path / "someone-else"
    fake = FakeClient(str(where))
    passes = []

    def state():                    # the thd pass carries the recording, the noise pass none (as on the bench)
        rec = None
        if len(passes) == 1:
            wav = Path(fake.proj["path"]) / "recordings" / "x_thd.wav"
            wav.parent.mkdir(parents=True)
            wav.write_bytes(b"\0" * 44 + np.full(200, 0.1, dtype="<f4").tobytes())
            rec = {"path": str(wav), "seconds": 5.0}
        return {"live": {"blocks": 1, "dropped": 0, "glitches": 0, "recording": rec}, "alerts": {}}

    fake.state = state
    fake.live_start = lambda m: passes.append(m)
    fake.live_record = lambda s: {}
    fake.request = lambda *a, **kw: {}
    fake.close_project = lambda: None
    out = tmp_path / "out"
    drive(monkeypatch, "glitch_check", ["--by", "Sam", "--out", str(out), "--seconds", "0.001"], fake)
    results = (out / "results.json").read_text(encoding="utf-8")
    assert "someone-else" not in results and str(tmp_path) not in results
    assert json.loads(results)["thd"]["recording"]["path"].endswith(".qa403/recordings/x_thd.wav")


def test_kept_captures_name_no_home_or_temporary_folder_and_no_operator_by_name():
    # the files the repository tracks; where this tree is a copy with no repository round it, every file in the folder
    got = subprocess.run(["git", "ls-files", "captures"], cwd=ROOT, capture_output=True, text=True)
    files = got.stdout.split() if got.returncode == 0 and got.stdout.strip() else \
        [str(q.relative_to(ROOT)) for q in (ROOT / "captures").rglob("*") if q.is_file()]
    texts = [f for f in files if f.endswith((".json", ".txt", ".csv", ".md"))]
    assert texts
    bad = []
    named = re.compile(r"(?:by: |\"by\": \"|Hookup: |bench_pass\.py: |app_api_check\.py: )(?!the owner)[A-Z][a-z]+, in chat")
    for f in texts:
        text = (ROOT / f).read_text(encoding="utf-8", errors="replace")
        if PRIVATE.search(text) or named.search(text):
            bad.append(f)
    assert bad == []
