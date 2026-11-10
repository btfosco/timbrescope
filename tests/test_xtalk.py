"""Crosstalk against frequency, against a simulated capacitive leak (-80 dB at 1 kHz, rising 6 dB an octave)."""
import math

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
    v = E.verdict("xtalk", r, {"xtalk": -60.0})
    assert v["metric"] == "Worst crosstalk" and v["pass"]


def test_no_leak_reads_under_the_floor():
    r = run()
    assert all(r["directions"][d]["worst"] is None for d in ("LR", "RL"))
    assert r["directions"]["LR"]["floorBest"] < -120 and "under" in r["summary"]
