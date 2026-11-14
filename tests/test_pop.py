"""Switching transients: the analyzer listens, and the simulated bench thumps."""
import math

import pytest

from app import engine as E
from app import pop as POP  # noqa: I100  (the engine first: it registers the measurement modules)
from app import settings as ST
from app.controller import Controller
from app.readings import readings_rows
from app.store import Store
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def listen(thumps=(), pops=(), **g):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    fake.thumps, fake.pops = list(thumps), list(pops)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "amp", "load": 8.0},
                                          "pop": dict({"duration": 4.0, "range": 18}, **g)})
    raw = POP.acquire(E.Ctx(qa, s))
    return raw, POP.analyse(raw, s), s


def test_a_thump_is_found_and_measured():
    fs, v0, tau = 48000, 2.0, 0.02
    raw, r, s = listen(thumps=[(int(1.5 * fs), v0, tau)])
    assert not E.needs_tone("pop", s) and len(raw.arrays["L"]) >= 4 * fs and r["inputRange"] == 18
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["found"] and L["peakV"] == pytest.approx(v0, rel=0.01) and R["peakV"] == pytest.approx(-v0, rel=0.01)   # R thumps the other way
    # (the stream's first third of a second, while the inputs settle, isn't part of the recording)
    assert 1.0 < L["atS"] <= 1.5 and L["startS"] == pytest.approx(L["atS"], abs=0.001)
    assert L["widthMs"] == pytest.approx(tau * math.log(10) * 1000, rel=0.05)          # down to a tenth: tau ln 10
    assert L["energyJ"] == pytest.approx(v0 ** 2 * tau / 2 * (1 - 0.01) / 8.0, rel=0.05)   # the integral of the decay, to a tenth
    z = r["graph"]["zoom"]
    assert z["t0"] == pytest.approx(L["atS"] - 0.05, abs=0.001) and max(z["L"]) == pytest.approx(v0, rel=0.01) and len(r["graph"]["L"]["max"]) == r["graph"]["n"]
    assert max(r["graph"]["L"]["max"]) == pytest.approx(v0, rel=0.01)
    v = E.verdict("pop", r, {"pop": 1.0})
    assert v["metric"] == "Pop, peak" and not v["pass"] and v["values"]["R"] == pytest.approx(v0, rel=0.01)
    assert E.verdict("pop", r, {"pop": 5.0})["pass"]
    rows = readings_rows("pop", r)
    assert rows[0][0] == "Pop, largest peak" and rows[0][1].endswith("V") and any("energy into 8 Ω" in row[0] for row in rows)
    pytest.importorskip("matplotlib")
    from app import plots
    for view in ("pop", "whole"):
        assert plots.render_png("pop", r, s, view=view, width=500, height=260)[:4] == b"\x89PNG"


def test_nothing_switched_and_an_input_that_clips():
    raw, r, s = listen()
    assert not r["channels"]["L"]["found"] and "none" in r["summary"] and any("Nothing stood out" in c["text"] for c in r["checks"])
    assert readings_rows("pop", r)[0][1] == "none" and E.verdict("pop", r, {"pop": 1.0})["pass"]
    raw, r, s = listen(thumps=[(48000, 30.0, 0.01)], range=6)
    assert r["overloaded"] and any("clipped" in c["text"] for c in r["checks"])


def test_through_the_app_the_demo_thumps_by_itself(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Test")
        c.connect()
        c.patch_settings({"pop": {"duration": 3.0, "range": 0}})
        j = c.wait_job(c.run("pop")["id"], 60)                     # no hookup to confirm: nothing plays
        assert j["state"] == "done", j
        r = c.results("pop")
        assert r["results"]["channels"]["L"]["peakV"] == pytest.approx(0.35, rel=0.02) and r["verdict"]["pass"]
        assert c.qa.transport.thumps == []
    finally:
        c.shutdown()


def test_the_analyzers_resting_level_is_not_a_pop():
    # an idle input with the analyzer's own offset (8.5 mV, as R read on 0 dBV) and its noise: nothing found, the level given
    import numpy as np
    fs = 48000
    rng = np.random.default_rng(5)
    quiet = 0.0085 + 2e-6 * rng.standard_normal(2 * fs)
    raw = E.Raw("pop", fs, {"L": quiet.astype(np.float32), "R": (-0.0012 + 2e-6 * rng.standard_normal(2 * fs)).astype(np.float32)},
                {"input_range": 0, "overloaded": False, "cancelled": False, "asked": 2.0, "load_ohms": 0.0})
    r = POP.analyse(raw, ST.defaults())
    assert not r["channels"]["L"]["found"] and not r["channels"]["R"]["found"]
    assert r["channels"]["L"]["restV"] == pytest.approx(0.0085, abs=1e-6) and r["channels"]["R"]["restV"] == pytest.approx(-0.0012, abs=1e-6)
    # a thump on top of it reads from that level, not from zero
    x = quiet.copy()
    t = np.arange(fs) / fs
    x[fs:] += 0.05 * np.exp(-t / 0.02)
    raw.arrays["L"] = x.astype(np.float32)
    L = POP.analyse(raw, ST.defaults())["channels"]["L"]
    assert L["found"] and L["peakV"] == pytest.approx(0.05, rel=0.01) and L["atS"] == pytest.approx(1.0, abs=1e-3)
    assert any("resting level" in row[0] for row in readings_rows("pop", POP.analyse(raw, ST.defaults())))
