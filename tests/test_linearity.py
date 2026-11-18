"""The level sweep's linearity: the gain read from the tone alone, against a reference from the middle of the sweep
(Metzler, AMH pp.23-26, 129), so compression near the top shows and noise at the bottom doesn't bend it."""
import math

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def sweep(**fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"tvl": {"from": -60.0, "to": 0.0, "step": 3.0, "fft": 16384, "range": "Auto", "stopAt": "Off"}})
    return E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)


def test_the_reference_is_the_middle_of_the_sweep_and_compression_reads_below_it():
    r = sweep(dut_gain_db=6.0, dut_clip_v=2.5, dut_knee=0.8)    # 6 dB of gain, straight until 2 V peak, then rounding off
    L = r["channels"]["L"]
    assert abs(L["gainRef"] - 6.0) < 0.05                    # the middle of the sweep: the device's own gain
    assert L["gainDeparture"] < -0.3 and L["departureAt"] >= -6.0        # the largest departure, near the top, below 0
    top, quiet = r["steps"][-1]["L"], r["steps"][0]["L"]
    assert top["linDev"] < -0.3 and abs(quiet["linDev"]) < 0.05
    assert all(abs(st["L"]["linDev"] - (st["L"]["gain"] - L["gainRef"])) < 1e-6 for st in r["steps"])


def test_noise_at_the_bottom_doesnt_bend_the_tone():
    r = sweep(dut_noise=3e-3)                                # -50 dBV of noise: the band RMS flattens below it
    L = r["channels"]["L"]
    q = r["steps"][0]
    assert q["L"]["level"] - q["dbv"] > 3.0                  # the RMS in the band is mostly noise at -60 dBV ...
    assert abs(q["L"]["fundamental"] - q["dbv"]) < 0.5       # ... the tone alone isn't
    # (noise 10 dB over the tone moves its fundamental a little: up to 0.68 dB at the bottom step over twenty seeds of the
    # simulated analyzer; the band RMS, which this must not follow, is more than 3 dB off there)
    assert abs(L["gainDeparture"]) < 1.0
