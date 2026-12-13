"""Makes the stepped sweeps' fixtures beside this file, on the simulated analyzer, from the program as it stands (run
from the repository's root: `python tests/fixtures/present/make_sweep_fixtures.py <tmp> [names]`). Each is a run record
as a project keeps it, with `own` (how it stands against the analyzer's own, as the page reads it), compressed
(sweep_<store>_<page>.json.gz), the arrays of its graph left out (the page's figures, tables and words are what these
fixtures test):

  ac  a simulated power amplifier (20 dB, 8 ohms, some hum) after "Check the analyzer" kept a baseline in loopback
      (its cabling's crosstalk 95 dB down at 1 kHz): one frequency sweep, level sweep and crosstalk sweep with nothing
      wrong (the level sweep on a fixed input range; the device's crosstalk 80 dB down at 1 kHz)
  aw  the same amplifier, each sweep with something wrong: a frequency sweep whose low steps are too few FFT bins up
      and whose high steps' harmonics leave the band; a level sweep whose input range changes; a crosstalk sweep below
      the analyzer's own (the device's 125 dB down at 1 kHz)
  dc  a DAC played from test files by this computer's (simulated) player, PCM 48 kHz 24-bit, the analyzer characterised
      in full: a frequency sweep, a level sweep and a crosstalk sweep
  dx  the same DAC with the analyzer characterised by its shorted inputs alone, and a dropout in the 997 Hz file of the
      crosstalk sweep: its stream check fails there

The fixtures of runs saved by an earlier version (sweep_old_*) are not made here: version 0.6.0 made them, on the
simulated analyzer, from its own tag, and they are kept as it saved them. Nothing plays a sound: the test files are
played by the simulated player."""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import app.dacplayer as DP  # noqa: E402


def _refuse(*a, **k):
    raise RuntimeError("the fixtures play through the simulated player only")


DP.AFPLAY = "/usr/bin/false"
DP.subprocess = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith("__")})
DP.subprocess.Popen = _refuse

from app.controller import Controller  # noqa: E402
from app.store import Store  # noqa: E402

STATE = {"drop": None}
_frames = DP.file_frames


def _frames_played(path, container=None):
    """A test file's codes as the simulated player sends them, with a dropout in the one file named."""
    f, carrier, rate, bits = _frames(path, container)
    if STATE["drop"] and str(Path(path).name).endswith(STATE["drop"]):
        from dac.sim.faults import apply, fault
        f = apply(f, bits, fault("dropout", at=len(f) // 2, count=480))
        STATE["drop"] = None
    return f, carrier, rate, bits


DP.file_frames = _frames_played


def _through(c, job):
    """A job to its end, each stop at the bench answered as a person would."""
    while True:
        while c.job_info(job["id"])["state"] not in ("waiting", "done", "failed", "cancelled"):
            time.sleep(0.05)
        j = c.job_info(job["id"])
        if j["state"] != "waiting":
            return j
        p = j.get("prompt") or {}
        c.continue_job(job["id"], by="the fixture maker", prompt=p.get("n"), **({"choice": "skip"} if p.get("needs") == "choice" else {}))
        while c.job_info(job["id"])["state"] == "waiting":
            time.sleep(0.05)


def _strip(v):
    """A record as the fixture keeps it: floats to seven figures, a graph's arrays left out."""
    if isinstance(v, float):
        return float(f"{v:.7g}")
    if isinstance(v, list):
        return [_strip(x) for x in v]
    if isinstance(v, dict):
        return {k: ([] if k in ("x", "y", "pts") and isinstance(x, list) else _strip(x)) for k, x in v.items()}
    return v


def _keep(c, name: str, m: str) -> None:
    rid = c.current[m]
    rec = c.session.run_record(rid)
    rec.pop("raw", None)
    rec["own"] = c.results(m).get("own")
    with gzip.open(HERE / f"sweep_{name}_{m}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(_strip(rec), f, ensure_ascii=False, default=str)
    print(name, m, rid, flush=True)


def analogue(tmp: Path, name: str) -> None:
    from qa403.dut import OutputStage
    from qa403.fake import FakeAnalyzer
    stage = OutputStage(r_ohm=1.1, l_h=25e-6, load_ohm=8.0)
    made, box = [], {"device": False}

    def factory():
        f = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False, crosstalk_db_1k=-95.0,
                         **(dict(dut_gain_db=20.0, dut_clip_v=12.0, dut_out=stage,
                                 hum=[(60.0, 3e-5), (180.0, 8e-6), (120.0, 2e-6), (17500.0, 1.5e-6)]) if box["device"] else {}))
        made.append(f)
        return f
    c = Controller(Store(tmp / name / "d", config_dir=tmp / name / "c"), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.new_project("Analyzer loopback", {"dut": "none"})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        assert _through(c, c.run_recipe("analyzer"))["state"] == "done"
        c.disconnect()
        box["device"] = True                               # (the next analyzer made is the amplifier's)
        c.new_project("Power amplifier", {"dut": "device", "device": "Power amplifier"})
        c.connect()
        c.patch_settings({"session": {"load": 8}})
        if name == "ac":
            c.patch_settings({"tvf": {"start": 50.0, "stop": 6300.0, "pts": "ISO", "fft": 32768, "level": -10.0},
                              "tvl": {"drive": "Output watts", "fromW": 0.1, "toW": 5.0, "step": 2.0, "range": "+24"}})
            made[-1].crosstalk = 10 ** (-80.0 / 20)
        else:
            c.patch_settings({"tvf": {"pts": "ISO3", "fft": 8192, "settle": None},
                              "tvl": {"drive": "Output watts", "fromW": 0.05, "toW": 10.0, "step": 1.0, "stopAt": 10}})
            made[-1].crosstalk = 10 ** (-125.0 / 20)
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        for m in ("tvf", "tvl", "xtalk"):
            assert _through(c, c.run(m))["state"] == "done"
            _keep(c, name, m)
    finally:
        c.shutdown()


def dac(tmp: Path, name: str) -> None:
    c = Controller(Store(tmp / name / "d", config_dir=tmp / name / "c"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.qa.settle_s = 0.0
        for rate in (48000, 96000, 192000):
            c.patch_settings({"analyzer": {"rate": rate}})
            hk = c.characterisation()["hookup"]
            steps = ["shorted"] if name == "dx" else (["shorted", "loopback", "swap"] if rate == 48000 else ["loopback", "swap"])
            j = _through(c, c.characterise(by="the fixture maker", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])},
                                           steps=steps))
            assert j["state"] == "done", j
        c.patch_settings({"analyzer": {"rate": 48000}})
        c.new_project("DAC, test files", {"dut": "none"})
        c.patch_settings({"path": {"mode": "Unbalanced"},
                          "dac": {"source": "Test files", "checks": "Rate, level and continuity", "acquisitionS": 0.25}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        assert _through(c, c.run("dac"))["state"] == "done"
        for m in (("tvf", "tvl", "xtalk") if name == "dc" else ("xtalk",)):
            STATE["drop"] = "-xt-997-l.wav" if name == "dx" else None
            assert _through(c, c.run(m))["state"] == "done"
            STATE["drop"] = None
            _keep(c, name, m)
    finally:
        c.shutdown()


def main() -> None:
    tmp = Path(sys.argv[1])
    for name in sys.argv[2:] or ["ac", "aw", "dc", "dx"]:
        (analogue if name.startswith("a") else dac)(tmp, name)


if __name__ == "__main__":
    main()
