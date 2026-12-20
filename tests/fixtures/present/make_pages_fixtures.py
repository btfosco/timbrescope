"""Makes the fixtures of Noise & hum, Intermodulation and Readings over time beside this file, on the simulated
analyzer, from the program as it stands (run from the repository's root: `python tests/fixtures/present/make_pages_fixtures.py
<tmp> [an dc dx]`). Each is a run record as a project keeps it, with `own` (how it stands against the analyzer's own, as
the page reads it), compressed (pages_<store>_<label>.json.gz), the columns of its spectra left out (the page's figures,
tables and words are what these fixtures test):

  an  a simulated power amplifier (20 dB, 8 ohms, some hum) after "Check the analyzer" kept a baseline in loopback:
      Noise & hum unweighted RMS, with hum well above the noise, C-weighted, ITU-R 468 quasi-peak; Intermodulation by
      SMPTE, CCIF, DIN, multitone and noise power ratio, an SMPTE sweep over level and a CCIF sweep over frequency;
      Readings over time with a tone for 20 s, and one stopped half way through an hour
  dc  a DAC played from test files by this computer's (simulated) player, PCM 48 kHz 24-bit, the analyzer characterised
      in full: one run of each page
  dx  the same DAC with the analyzer characterised by its shorted inputs alone, the noise page set to C weighting and
      quasi-peak (which a DAC run does not read), and a dropout in one file of each page: in the -60 dBFS tone of the
      noise run and a pair of the intermodulation run (no check can see either), and in the eleventh reading over time
      (its stream check fails there)

  ax  the same power amplifier, for what the first set has none of: Noise & hum with an external gain of 20 dB typed,
      shown in dBu, and on 50 Hz mains with its hum there; Intermodulation by DIM30 at 96 kHz and a multitone whose
      channels read apart; Readings over time taken by hand, three readings against a volume control

pages_ax_imd_three (0.49.0) is a three-tone run at Cordell's defaults through the simulated analyzer with a device
y = x + 1e-3 x^2 + 1e-3 x^3 (tests/test_imd_three.py's), its spectrum left out, the record's other fields taken from
pages_ax_imd_dim.

The fixtures an, dc and dx beside this file were made by version 0.11.1, from its tag; ax by 0.12.0 as it was built
(its analysis of these pages is 0.11.1's).

The fixtures of the four pages only a DAC plays (pages_dc_nmod, _oob, _lowlevel, _jtest, their runs at 44.1 and 192 kHz
and in DSD64, and pages_dx_*: the analyzer not characterised, a dropout in one file of each page) were made by version
0.12.0, from its tag, on the simulated analyzer in the same way (a DAC from test files played by this computer's
simulated player; the DSD runs on the simulated DSD converter's audio-device route, which plays DSD, after a DAC check
kept for it in the project as tests/test_dac_window_pages.py keeps one, its own check failing its continuity on the
simulator), each run's series points left out. Nothing plays a sound: the test files are played by the simulated player.

The fixtures of the DAC check page (check_dc_*, check_dx_*) were made by version 0.13.0, from its tag, on the simulated
analyzer in the same way: dc with the analyzer characterised (a check at PCM 48 kHz 24-bit with every path check and the
maker's full scale given; one with "Rate, level and continuity"; one at 44.1 kHz and one at 192 kHz; a DSD64 check on the
simulated DSD converter's audio-device route), dx with none (a clean check; a dropout in the first file it plays; every
file played with its channels swapped; every file with its right channel inverted), each run's long series and its
header left out. A DAC whose output passes the analyzer's input limit is stopped before anything is kept, so none is
among them."""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
import threading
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
    if STATE["drop"] and STATE["drop"] in Path(path).name:
        from dac.sim.faults import apply, fault
        f = apply(f, bits, fault("dropout", at=len(f) // 2, count=480))
        STATE["drop"] = None
    return f, carrier, rate, bits


DP.file_frames = _frames_played


def _through(c, job, stop_after=None):
    """A job to its end, each stop at the bench answered as a person would; stopped by hand after `stop_after` s."""
    if stop_after:
        threading.Thread(target=lambda: (time.sleep(stop_after), c.cancel_job(job["id"])), daemon=True).start()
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


def _strip(v, k=""):
    if isinstance(v, float):
        return float(f"{v:.7g}")
    if isinstance(v, list):
        return [_strip(x) for x in v]
    if isinstance(v, dict):
        return {kk: ([] if kk == "pts" and isinstance(x, list) else _strip(x, kk)) for kk, x in v.items()}
    return v


def _keep(c, store: str, label: str, m: str) -> None:
    rid = c.current[m]
    rec = c.session.run_record(rid)
    rec.pop("raw", None)
    rec["own"] = c.results(m).get("own")
    g = (rec.get("results") or {}).get("graph") or {}
    for k in ("spectrum", "bands", "waveform", "envelope", "mains", "spectrogram", "hum", "residual"):
        if isinstance(g.get(k), dict):
            g[k] = {}
    with gzip.open(HERE / f"pages_{store}_{label}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(_strip(rec), f, ensure_ascii=False, default=str)
    print(store, label, rid, flush=True)


def _run(c, store, label, m, stop_after=None):
    j = _through(c, c.run(m), stop_after)
    assert j["state"] in (("done", "cancelled") if stop_after else ("done",)), j
    _keep(c, store, label, m)


def analogue(tmp: Path, store: str) -> None:
    from qa403.dut import OutputStage
    from qa403.fake import FakeAnalyzer
    stage = OutputStage(r_ohm=1.1, l_h=25e-6, load_ohm=8.0)
    hum = [(60.0, 3e-5), (180.0, 8e-6), (120.0, 2e-6), (17500.0, 1.5e-6)]
    made, box = [], {"device": False}

    def factory():
        f = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False, crosstalk_db_1k=-95.0,
                         **(dict(dut_gain_db=20.0, dut_clip_v=12.0, dut_out=stage, hum=list(hum)) if box["device"] else {}))
        made.append(f)
        return f
    c = Controller(Store(tmp / store / "d", config_dir=tmp / store / "c"), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.new_project("Analyzer loopback", {"dut": "none"})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        assert _through(c, c.run_recipe("analyzer"))["state"] == "done"
        c.disconnect()
        box["device"] = True
        c.new_project("Power amplifier", {"dut": "device", "device": "Power amplifier"})
        c.connect()
        c.patch_settings({"session": {"load": 8}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        _run(c, store, "noise", "noise")
        made[-1].hum = [(60.0, 2e-3), (120.0, 4e-4), (180.0, 6e-4), (240.0, 1e-4), (300.0, 2e-4)]
        _run(c, store, "noise_hum", "noise")
        made[-1].hum = list(hum)
        c.patch_settings({"noise": {"weight": "C"}})
        _run(c, store, "noise_c", "noise")
        c.patch_settings({"noise": {"weight": "468", "detector": "Quasi-peak"}})
        _run(c, store, "noise_qp", "noise")
        c.patch_settings({"noise": {"weight": "None", "detector": "RMS"}})
        for std in ("SMPTE", "CCIF", "DIN", "Multitone", "NPR"):
            c.patch_settings({"imd": {"std": std, "mode": "Single"}})
            _run(c, store, "imd_" + std.lower(), "imd")
        c.patch_settings({"imd": {"std": "SMPTE", "mode": "Sweep", "from": -30.0, "to": 0.0, "step": 6.0}})
        _run(c, store, "imd_sweep", "imd")
        c.patch_settings({"imd": {"std": "CCIF", "mode": "Frequency", "fStart": 4000.0, "fStop": 20000.0, "fPts": "3", "level": -10.0}})
        _run(c, store, "imd_freq", "imd")
        c.patch_settings({"trend": {"signal": "Tone", "duration": 20.0, "every": 1, "level": -20.0}})
        _run(c, store, "trend", "trend")
        c.patch_settings({"trend": {"duration": 3600.0, "every": 2}})
        _run(c, store, "trend_stopped", "trend", stop_after=6.0)
    finally:
        c.shutdown()


def _by_hand(c, store, label, answers):
    """Readings over time by hand: each reading's prompt answered with what was set, then Finish."""
    job = c.run("trend")
    for typed in answers:
        while c.job_info(job["id"])["state"] != "waiting":
            time.sleep(0.05)
        p = c.job_info(job["id"])["prompt"]
        c.continue_job(job["id"], by="the fixture maker", prompt=p["n"], answer=typed)
        time.sleep(0.05)
    while c.job_info(job["id"])["state"] != "waiting":
        time.sleep(0.05)
    p = c.job_info(job["id"])["prompt"]
    c.continue_job(job["id"], by="the fixture maker", prompt=p["n"], choice="finish")
    while c.job_info(job["id"])["state"] not in ("done", "failed", "cancelled"):
        time.sleep(0.05)
    assert c.job_info(job["id"])["state"] == "done", c.job_info(job["id"])
    _keep(c, store, label, "trend")


def more(tmp: Path, store: str) -> None:
    from qa403.dut import OutputStage
    from qa403.fake import FakeAnalyzer
    stage = OutputStage(r_ohm=1.1, l_h=25e-6, load_ohm=8.0)
    made, box = [], {"hum": [(60.0, 3e-5), (180.0, 8e-6), (120.0, 2e-6)]}

    def factory():
        f = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False, crosstalk_db_1k=-95.0,
                         dut_gain_db=20.0, dut_clip_v=12.0, dut_out=stage, hum=list(box["hum"]))
        made.append(f)
        return f
    c = Controller(Store(tmp / store / "d", config_dir=tmp / store / "c"), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.new_project("Power amplifier", {"dut": "device", "device": "Power amplifier"})
        c.connect()
        c.patch_settings({"session": {"load": 8}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        c.patch_settings({"noise": {"extGain": 20.0}})
        _run(c, store, "noise_eg", "noise")
        c.patch_settings({"noise": {"extGain": 0.0, "units": "dBu"}})
        _run(c, store, "noise_dbu", "noise")
        made[-1].hum = [(50.0, 1e-3), (100.0, 2e-4), (150.0, 3e-4)]
        c.patch_settings({"noise": {"units": "dBV", "mains": 50}})
        _run(c, store, "noise_50", "noise")
        made[-1].hum = list(box["hum"])
        c.patch_settings({"noise": {"mains": 60}, "imd": {"std": "Multitone", "mode": "Single", "mtExtra": "On"}})
        _run(c, store, "imd_multitone_lr", "imd")
        c.patch_settings({"trend": {"by": "By hand", "what": "Volume, o'clock", "signal": "Tone", "fft": 8192, "level": -20.0}})
        _by_hand(c, store, "trend_hand", ("8", "10", "12"))
        c.patch_settings({"trend": {"by": "Time"}, "analyzer": {"rate": 96000}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        c.patch_settings({"imd": {"std": "DIM30", "mode": "Single", "fft": 32768}})
        _run(c, store, "imd_dim", "imd")
    finally:
        c.shutdown()


def dac(tmp: Path, store: str) -> None:
    c = Controller(Store(tmp / store / "d", config_dir=tmp / store / "c"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.qa.settle_s = 0.0
        for rate in (48000, 96000, 192000):
            c.patch_settings({"analyzer": {"rate": rate}})
            hk = c.characterisation()["hookup"]
            steps = ["shorted"] if store == "dx" else (["shorted", "loopback", "swap"] if rate == 48000 else ["loopback", "swap"])
            j = _through(c, c.characterise(by="the fixture maker", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])},
                                           steps=steps))
            assert j["state"] == "done", j
        c.patch_settings({"analyzer": {"rate": 48000}})
        c.new_project("DAC, test files", {"dut": "none"})
        c.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "checks": "Rate, level and continuity", "acquisitionS": 0.25},
                          "trend": {"duration": 8.0, "every": 0}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the fixture maker")
        if store == "dx":
            c.patch_settings({"noise": {"weight": "C", "detector": "Quasi-peak"}})
        assert _through(c, c.run("dac"))["state"] == "done"
        for m in ("noise", "imd", "trend"):
            STATE["drop"] = {"noise": "t60", "imd": "pair-19-20k", "trend": "stab-10."}.get(m) if store == "dx" else None
            _run(c, store, m, m)
            STATE["drop"] = None
    finally:
        c.shutdown()


def main() -> None:
    tmp = Path(sys.argv[1])
    for store in sys.argv[2:] or ["an", "dc", "dx", "ax"]:
        (more if store == "ax" else analogue if store.startswith("a") else dac)(tmp, store)


if __name__ == "__main__":
    main()
