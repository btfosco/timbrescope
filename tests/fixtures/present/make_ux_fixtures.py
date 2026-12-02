"""Makes the Level & distortion readability fixtures beside this file, on the simulated analyzer, from the program as
it stands (run from the repository's root: `python tests/fixtures/present/make_ux_fixtures.py <tmp> [--keep DIR]
[names]`). Each is a run record as a project keeps it, compressed (ux_<name>.json.gz), its graph arrays left out (the
page's words and tables are what these fixtures test):

  a  a DAC played from test files: five tones and the two polarity signals, harmonics read at each; the analyzer
     characterised (so its own margin judges every figure and some fall short); a dropout in the 0 dBFS file, so
     continuity fails there, with the test-file route's pilot rows
  b  the same with no characterisation
  c  the same run with nothing wrong: characterised, no dropout
  e  an analogue run whose input clipped: a failed check and clipped readings
  f  a DAC from test files whose right channel alone distorts (a cubic in its codes): the two channels' standings
     differ, a harmonic read on one channel beside a bound on the other

The fixture of a record as 0.8.0 kept case a (ux_d) is not made here: it was made by 0.8.0 itself and is kept as it
was. --keep DIR keeps each run's project and analyzer folders under DIR/<name> (for pictures of the real window).
Nothing plays a sound: the test files are played by the simulated player."""
from __future__ import annotations

import argparse
import copy
import gzip
import json
import shutil
import sys
import time
import types
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

import app.dacplayer as DP  # noqa: E402


def _refuse(*a, **k):
    raise RuntimeError("the fixtures play through the simulated player only")


# this computer's player is never started here: its command and its process start both refuse
DP.AFPLAY = "/usr/bin/false"
DP.subprocess = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith("__")})
DP.subprocess.Popen = _refuse

from app.controller import Controller  # noqa: E402
from app.store import Store  # noqa: E402
from dac.sim.faults import apply, fault  # noqa: E402

PLAN = {"a": dict(characterised=True, drop="t0"), "b": dict(characterised=False, drop="t0"),
        "c": dict(characterised=True), "f": dict(characterised=True, right_cubic=True)}
STATE: dict = {}
_frames = DP.file_frames


def _frames_played(path, container=None):
    """A test file's codes as the simulated player sends them, with the fixture's fault: a dropout in one part's file,
    a cubic on the right channel's codes."""
    f, carrier, rate, bits = _frames(path, container)
    if STATE.get("drop") and Path(path).name.endswith("-" + STATE["drop"] + ".wav"):
        f = apply(f, bits, fault("dropout", at=len(f) // 2, count=480))
    if STATE.get("right_cubic") and carrier == "pcm" and f.shape[1] > 1:
        full = float(2 ** (bits - 1))
        x = f[:, 1].astype(float) / full
        f = f.copy()
        f[:, 1] = np.clip(np.round((x + 2e-4 * x ** 3) * full), -full, full - 1).astype(f.dtype)
    return f, carrier, rate, bits


DP.file_frames = _frames_played


def _wait(c, jid, states):
    while True:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.05)


def _through(c, job):
    """A job seen through, every prompt answered (a choice: skipped)."""
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j
        p = j.get("prompt") or {}
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="the fixture maker", prompt=p.get("n"), **kw)
        _wait(c, job["id"], ("running", "done", "failed", "cancelled"))


def _kept(rec: dict) -> dict:
    """A record without its graph arrays: the graph's views and each procedure's series left out."""
    rec = copy.deepcopy(rec)
    rec.pop("raw", None)
    res = rec["results"]
    if isinstance(res.get("graph"), dict):
        res["graph"] = {"views": {}} if res.get("generic") else {k: v for k, v in res["graph"].items() if k == "spectrum"}
    for p in ((res.get("dac") or {}).get("results") or []):
        p["series"] = []
    return rec


def _dac_run(home: Path, characterised: bool, drop=None, right_cubic=False) -> dict:
    c = Controller(Store(home / "d", config_dir=home / "c"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.qa.settle_s = 0.0
        if characterised:
            for rate in (48000, 96000, 192000):          # the DAC's records are captured at every rate
                c.patch_settings({"analyzer": {"rate": rate}})
                hk = c.characterisation()["hookup"]
                j = _through(c, c.characterise(by="the fixture maker", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])},
                                               steps=["shorted", "loopback", "swap"] if rate == 48000 else ["loopback", "swap"]))
                assert j["state"] == "done", j
            c.patch_settings({"analyzer": {"rate": 48000}})
        c.new_project("DAC, test files", {"dut": "none"})
        c.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "checks": "Rate, level and continuity"}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        STATE.clear()
        STATE["right_cubic"] = right_cubic
        assert _through(c, c.run("dac"))["state"] == "done"
        STATE["drop"] = drop
        j = _through(c, c.run("thd"))
        STATE.clear()
        assert j["state"] == "done", j
        return c.session.run_record(c.current["thd"])
    finally:
        c.shutdown()


def _clipped(home: Path) -> dict:
    """A device with 20 dB of gain on the 0 dBV range: the analyzer's input clips (as make_fixtures.clipped)."""
    from qa403.fake import FakeAnalyzer
    c = Controller(Store(home / "d", config_dir=home / "c"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=20.0))
    try:
        c.new_project("Clipped", {"dut": "device", "device": "A 20 dB stage"})
        c.patch_settings({"analyzer": {"settle": 0.1}, "path": {"mode": "Unbalanced"}})
        c.connect()
        c.patch_settings({"thd": {"range": 0, "level": -10.0}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        j = c.wait_job(c.run("thd")["id"], 600)
        assert j["state"] == "done", j
        rec = c.session.run_record(c.current["thd"])
        assert rec["results"].get("overloaded"), "the input did not clip"
        return rec
    finally:
        c.shutdown()


def make(tmp: Path, names, keep=None) -> dict:
    made = {}
    for n in names:
        home = tmp / n
        t0 = time.time()
        rec = _clipped(home) if n == "e" else _dac_run(home, **PLAN[n])
        made[n] = rec
        if keep is not None:
            shutil.rmtree(keep / n, ignore_errors=True)
            shutil.copytree(home, keep / n, ignore=shutil.ignore_patterns("files", "cache"))
        print(n, f"{time.time() - t0:.0f} s", flush=True)
    return made


def write(name: str, rec: dict) -> None:
    with gzip.open(HERE / f"ux_{name}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(_kept(rec), f, ensure_ascii=False, default=str)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tmp")
    ap.add_argument("names", nargs="*", default=["a", "b", "c", "e", "f"])
    ap.add_argument("--keep")
    a = ap.parse_args(argv)
    for n, rec in make(Path(a.tmp), a.names, Path(a.keep) if a.keep else None).items():
        write(n, rec)


if __name__ == "__main__":
    main()
