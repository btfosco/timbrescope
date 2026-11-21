"""The level sweep's linearity: the gain read from the tone alone, against a reference from where the sweep is cleanest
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
    assert abs(L["gainRef"] - 6.0) < 0.05                    # where the sweep is cleanest: the device's own gain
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


def test_the_reference_is_the_gain_where_the_sweep_is_cleanest_as_the_words_say():
    """The help, tiles, graph hints and docs said the reference was 'the middle of the sweep: the median gain over the 20
    dB that end 3 dB under the loudest step'; it is the median over the steps whose THD+N is within 3 dB of the lowest
    (0.34 dB apart on a soft-clipping stage). The words now say what the code does."""
    import json
    from pathlib import Path
    import numpy as np
    import pytest
    r = sweep(dut_gain_db=20.0, dut_clip_v=8.0, dut_noise=20e-6)
    rows, L = r["steps"], r["channels"]["L"]
    best = min(st["L"]["thdn"] for st in rows)
    clean = [st["L"]["gain"] for st in rows if st["L"]["thdn"] <= best + E.LINEAR_CLEAN_DB and not st["overloaded"]]
    assert len(clean) >= 3 and L["gainRef"] == pytest.approx(float(np.median(clean)), abs=1e-4)
    root = Path(__file__).resolve().parent.parent
    help_ = json.loads((root / "app/ui/help.json").read_text(encoding="utf-8"))["topics"]
    assert "within 3 dB of the sweep’s lowest" in " ".join(help_["gainlvl"]["paras"])
    for f in ("app/ui/help.json", "app/ui/js/tiles.js", "app/ui/js/graph.js", "app/ui/js/panels.js", "docs/api.md"):
        assert "gain in the middle of the sweep" not in (root / f).read_text(encoding="utf-8"), f


def test_the_largest_gain_change_leaves_out_the_steps_whose_tone_is_lost_in_the_noise():
    """sweeps2-11: a linear loopback with 1 mV of noise, swept from -100 dBV, read 'Gain, largest change +8.1375 dB' from
    its -100 dBV step, the noise in the tone's own bin (4 to 10 dB over ten seeds). Only steps whose tone reads its gain
    to 0.1 dB count, and a check says how many were left out."""
    for seed in (1, 2, 3):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed, dut_noise=1e-3)
        qa = QA403(fake, settle_s=0.0, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"tvl": {"from": -100.0, "to": -20.0, "step": 5.0, "floor": "Off"}})
        r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
        qa.close()
        for c in "LR":
            ch = r["channels"][c]
            assert ch["gainDeparture"] is not None and abs(ch["gainDeparture"]) <= 0.1, (seed, c, ch["gainDeparture"])
            assert ch["departureLeftOut"] >= 1 and ch["departureAt"] > -100.0
        assert any("largest change leaves out" in k["text"] and "too near the noise" in k["text"] for k in r["checks"]), r["checks"]
    # a sweep whose tone stands clear at every step leaves nothing out and says nothing
    r = sweep()
    assert all(r["channels"][c]["departureLeftOut"] == 0 for c in "LR")
    assert not any("largest change leaves out" in k["text"] for k in r["checks"])


def test_every_step_in_the_noise_gives_no_largest_gain_change_and_says_so():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, dut_noise=1e-3)
    qa = QA403(fake, settle_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"tvl": {"plan": "Custom", "list": "-100, -95, -90", "floor": "Off"}})
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
    qa.close()
    L = r["channels"]["L"]
    assert L["gainDeparture"] is None and L["departureAt"] is None and L["departureLeftOut"] == 3
    assert any("leaves out every step" in k["text"] for k in r["checks"]), r["checks"]
