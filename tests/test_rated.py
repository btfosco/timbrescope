"""The device's rated output (Project page): results stated against it, as a spec states them (Metzler, AMH pp.86,
98): SNR against rated, maximum output's margin over it, power bandwidth at half the rated power, headroom against
it; and the recipes' distortion across the band near it."""
import math

import pytest

from app import engine as E
from app import recipes as RC
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def with_rated(rated, unit, load=8.0):
    return ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "load": load, "rated": rated, "ratedUnit": unit}})


def test_the_rated_output_as_a_level():
    assert E.rated_dbv(with_rated(50, "W")) == pytest.approx(10 * math.log10(400))      # 50 W into 8 ohms: 20 V
    assert E.rated_dbv(with_rated(2, "V", load=0)) == pytest.approx(6.0206, abs=1e-3)
    assert E.rated_dbv(with_rated(50, "W", load=0)) is None and E.rated_dbv(with_rated(0, "W")) is None
    assert E.rated_text(with_rated(50, "W")) == "50 W into 8 Ω" and E.rated_text(with_rated(2, "V")) == "2 V"


def test_the_recipes_run_near_the_rated_output_or_as_before():
    amp = next(r for r in RC.builtin() if r["id"] == "amp-solid")
    st = next(x for x in amp["steps"] if x["meas"] == "tvf")
    assert RC.step_patch(st, with_rated(50, "W"))["tvf"]["outW"] == 25.0            # half the rated power
    assert RC.step_patch(st, with_rated(0, "W"))["tvf"]["outW"] == 1.0              # none given: 1 W
    line = next(r for r in RC.builtin() if r["id"] == "line-solid")
    st = next(x for x in line["steps"] if x["meas"] == "tvf")
    assert RC.step_patch(st, with_rated(2, "V", load=0))["tvf"]["outV"] == pytest.approx(1.416, abs=1e-3)


def run(meas, s, **fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(E.arm_dbv(meas, s), output="balanced")
    return E.ANALYSE[meas](E.ACQUIRE[meas](E.Ctx(qa, s)), s)


def test_noise_and_maximum_output_are_stated_against_it():
    s = ST.validate_patch(with_rated(2, "V", load=0), {"noise": {"fft": 8192}})
    r = run("noise", s)
    assert r["rated"] == "2 V" and r["snrRated"]["L"] == pytest.approx(6.02 - r["channels"]["L"]["rms"], abs=0.01)
    s = ST.validate_patch(with_rated(1, "V", load=0), {"session": {"ceiling": 6.0},
                          "maxout": {"mode": "Across frequency", "start": 100.0, "stop": 10000.0, "pts": "1", "metric": "THD+N", "target": 1,
                                     "startLevel": -20.0, "top": 6.0, "fft": 8192}})
    r = run("maxout", s, dut_gain_db=6.0, dut_clip_v=2.0)
    L = r["channels"]["L"]
    assert L["reached"] and L["againstRatedDb"] == pytest.approx(L["dbv"], abs=0.01)    # rated 1 V is 0 dBV
    assert L["ratedBandwidth"] is not None and "dB against rated" in r["summary"]
