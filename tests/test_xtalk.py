"""Crosstalk against frequency, against a simulated capacitive leak (-80 dB at 1 kHz, rising 6 dB an octave)."""
import math
import re

import numpy as np

import pytest

from app import engine as E
from app import settings as ST
from app import xtalk as X
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def run(**fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["xtalk"].update(pts="1", fft=16384, level=-6.0)
    return X.analyse(X.acquire(E.Ctx(qa, s)), s)


def test_a_capacitive_leak_rises_six_db_an_octave():
    r = run(crosstalk_db_1k=-80.0)
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert D["at1k"]["db"] == pytest.approx(-80.0, abs=0.3)
        wt = 2 * math.pi * 10000 / 48000                   # the simulator differentiates with a central difference
        assert D["at10k"]["db"] == pytest.approx(-60.0 + 20 * math.log10(math.sin(wt) / wt), abs=0.3)
        assert D["worst"]["hz"] > 5000                         # (the central difference peaks at a quarter of the rate)
    assert re.fullmatch(r"Crosstalk, worst: L→R -\d+\.\d dB at [\d.]+ kHz · R→L -\d+\.\d dB at [\d.]+ kHz", r["summary"])
    v = E.verdict("xtalk", r, {"xtalk": -60.0})
    assert v["metric"] == "Worst crosstalk" and v["pass"]


def test_no_leak_reads_under_the_floor():
    r = run()
    assert all(r["directions"][d]["worst"] is None for d in ("LR", "RL"))
    assert r["directions"]["LR"]["floorBest"] < -120 and re.fullmatch(r"Crosstalk, worst: L→R below the noise \(< -\d+ dB\) · R→L below the noise \(< -\d+ dB\)", r["summary"])


def run_sweep(**fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": "Sweep", "len": 65536, "level": -6.0}})
    raw = X.acquire(E.Ctx(qa, s))
    return raw, X.analyse(raw, s)


def test_crosstalk_from_one_log_sweep_each_way():
    raw, r = run_sweep(crosstalk_db_1k=-80.0)
    assert r["method"] == "Sweep" and set(raw.arrays) == {"stim", "LL", "LR", "RL", "RR"}
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert len(D["f"]) > 40 and D["f"] == sorted(D["f"])                # a sixth of an octave apart
        assert D["at1k"]["db"] == pytest.approx(-80.0, abs=1.0)
        wt = 2 * math.pi * 10000 / 48000
        assert D["at10k"]["db"] == pytest.approx(-60.0 + 20 * math.log10(math.sin(wt) / wt), abs=1.0)
        assert D["worst"]["hz"] > 5000 and D["floorBest"] < -95
        assert abs(D["driven"][len(D["driven"]) // 2] - (-6.0)) < 0.1       # the driven input reads the level played
    raw, r = run_sweep()
    assert all(r["directions"][d]["worst"] is None for d in ("LR", "RL")) and "below the noise" in r["summary"]


def test_an_input_still_settling_is_not_read_as_crosstalk(monkeypatch):
    # On the bench (11 Nov 2026) the swept method read R to L -83 dB at 31 Hz where tone by tone reads -123 dB: the left
    # input had just been driven, and what the first sweep's onset left in its 0.4 Hz coupling was still dying away.
    # A rest before each sweep helped and didn't cure it (a stream's start leaves its own step), so the settling is
    # fitted and taken out of the recording.
    def low_readings(fit):
        if not fit:
            monkeypatch.setattr(X, "settled", lambda y, fs: np.asarray(y, dtype=float) - np.mean(y))
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, input_coupling_hz=0.4, crosstalk_db_1k=-120.0)
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        monkeypatch.setattr(X, "SWEEP_REST_S", 0.0)
        s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": "Sweep", "level": 0.0}})
        r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
        low = [v for f, v in zip(r["directions"]["RL"]["f"], r["directions"]["RL"]["db"]) if f < 100 and v is not None]
        return low, r["directions"]["RL"]["worst"]["hz"]
    low, rl_hz = low_readings(fit=False)
    assert low and max(low) > -100.0 and rl_hz < 100                     # as it was: a false reading at the bottom
    monkeypatch.undo()
    low, rl_hz = low_readings(fit=True)
    assert not low and rl_hz > 5000                                      # as it is: only the coupling at the top
    # the fit takes out a decaying step and leaves a tone alone
    fs = 48000
    t = np.arange(2 * fs) / fs
    tone = 1e-3 * np.sin(2 * np.pi * 31.5 * t)
    y = X.settled(0.02 * np.exp(-t / 0.47) + 0.004 + tone, fs)
    assert np.sqrt(np.mean((y - tone) ** 2)) < 0.06 * 1e-3 / np.sqrt(2)      # the step gone, the tone within 0.5 dB


def test_a_lone_band_of_the_sweep_is_not_crosstalk(monkeypatch):
    # On the bench one band near the mains frequency now and then stood 11 dB over its floor with nothing either side,
    # and became the "worst" figure, 26 dB over what tone by tone reads there. Bands as the sweep's analysis hands them
    # on: one alone at 56 Hz, and a run of three at the top of the band.
    f = [50.0, 56.0, 63.0, 71.0, 8000.0, 10000.0, 12500.0, 16000.0]
    floor = 1e-12
    victim = [floor, 14 * floor, floor, floor, 2 * floor, 40 * floor, 60 * floor, 90 * floor]      # powers, the floor already off
    bands = (f, [1.0] * len(f), victim, [floor] * len(f), [11.0, 11.0, 11.0, 11.0, 3.0, 3.0, 3.0, 3.0])
    monkeypatch.setattr(X, "_sweep_directions", lambda raw: {"LR": bands, "RL": bands})
    raw = E.Raw("xtalk", 48000, {"stim": np.zeros(8, dtype=np.float32)},
                {"method": "Sweep", "dbv": 0.0, "drive": None, "f1": 20.0, "f2": 20000.0, "input_range": 6, "overloaded": False,
                 "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR"})
    d = X.analyse(raw, ST.defaults())["directions"]["LR"]
    assert d["db"][1] is None                                           # 11.5 dB over its floor, alone: not crosstalk
    assert [v is not None for v in d["db"]] == [False, False, False, False, False, True, True, True]
    assert d["worst"]["hz"] == 16000.0 and d["worst"]["db"] == pytest.approx(10 * math.log10(90 * floor), abs=0.01)
