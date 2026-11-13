"""A regulated frequency sweep: the generator moved at each step until the device's output is back at the target
(Metzler, AMH p.139), never past the ceiling."""
import math

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.dut import HighPass
from qa403.fake import FakeAnalyzer


def sweep(regulate, ceiling=0.0, out_v=0.1):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=6.0, dut_hp=HighPass(300.0))
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "ceiling": ceiling},
                                          "tvf": {"drive": "Output volts", "outV": out_v, "start": 50.0, "stop": 5000.0, "pts": "1",
                                                  "fft": 16384, "settle": None, "regulate": regulate}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)


def test_held_the_output_stays_at_the_target_across_the_band():
    free = sweep("Off")
    held = sweep("On")
    out = lambda st: st["L"]["fundamental"]                       # noqa: E731
    assert out(free["steps"][0]) < -20.0 - 10                        # a 300 Hz high-pass: far under the target at 50 Hz, unheld
    assert all(abs(out(st) - (-20.0)) <= 0.1 for st in held["steps"])
    assert held["regulated"]["held"] == held["regulated"]["steps"] == len(held["steps"])
    assert held["steps"][0]["dbv"] > held["steps"][-1]["dbv"] + 10  # the generator came up at the bottom of the band
    assert any("held within 0.1 dB" in c["text"] for c in held["checks"]) and free["regulated"] is None


def test_not_past_the_ceiling():
    r = sweep("On", ceiling=0.0, out_v=1.0)                        # 1 V out at 50 Hz would need +9.7 dBV from the generator
    assert max(st["dbv"] for st in r["steps"]) <= 0.0 + 1e-6
    assert r["regulated"]["capped"] and r["regulated"]["capped"][0] < 100
    assert any("reached the ceiling" in c["text"] for c in r["checks"])
