"""Intermodulation: the three standards against a device whose second- and third-order terms are known, a clean
loopback under the floor, and a sweep in watts on an amplifier that clips."""
import csv
import math
import re

import numpy as np
import pytest

from app import engine as E
from app import imd as I
from app import settings as ST
from app.readings import readings_rows, write_csv
from qa403 import QA403
from qa403 import measure as M
from qa403 import signals
from qa403.fake import FakeAnalyzer


def qa_with(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def run(qa, **g):
    s = ST.defaults()
    s["imd"].update(dict(fft=65536), **g)
    return I.analyse(I.acquire(E.Ctx(qa, s)), s), s


def test_a_level_sweep_stopped_by_the_load_s_rating_names_the_rating():
    """An SMPTE sweep held to an 8 ohm load's 5 W (+16.0 dBV) said it stopped for the inputs: name what sets the limit."""
    qa = qa_with(dut_gain_db=20.0)
    s = ST.defaults()
    s["session"].update(dut="device", device="An amplifier", load=8.0, loadWatts=5.0)
    s["imd"].update(std="SMPTE", mode="Sweep", step=5.0, fft=32768, **{"from": -30.0, "to": 0.0})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert r["stopped"] and "above the +16.0 dBV" in r["stopped"], r["stopped"]
    assert "5 W" in r["stopped"] and "8 Ω" in r["stopped"] and "+29.0" not in r["stopped"], r["stopped"]


def test_a_level_sweep_holds_the_rms_to_the_rating_and_reaches_it():
    """An SMPTE sweep into a 20 dB amplifier with an 8 Ω load rated 1 W: the stop compared the next step's peak as a sine
    with the rating (an RMS) and stopped 1.7 dB early, saying the limit was +29.0 dBV. The last step kept puts 2.83 V RMS
    or less on the load, and comes within one step of it; the stop names the rating and its +9.0 dBV."""
    qa = qa_with(dut_gain_db=20.0)
    s = ST.defaults()
    s["session"].update(dut="device", device="An amplifier", load=8.0, loadWatts=1.0)
    s["imd"].update(std="SMPTE", mode="Sweep", step=2.0, fft=32768, floor="Off", **{"from": -20.0, "to": -6.0})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert r["stopped"] and "above the +9.0 dBV" in r["stopped"] and "the 1 W the 8 Ω load is rated for" in r["stopped"], r["stopped"]
    assert "+29.0" not in r["stopped"], r["stopped"]
    rms = 20 * math.log10(I.rms_ratio(s["imd"], qa.sample_rate))
    last = r["steps"][-1]["L"]["level"] + rms                  # the last step's RMS at the load, dBV
    assert 9.03 - 2.0 - 0.1 < last <= 9.03 + 0.05, (r["steps"][-1]["L"]["level"], last)


def test_what_an_imd_signal_plays_against_its_level_peak_as_a_sine():
    """rms_ratio: a pair's RMS over the sine's with the same peak, sqrt(a1^2 + a2^2) / (a1 + a2); a multitone, NPR and
    DIM from the signal as it is built (a multitone far under its level, DIM's square a little over it)."""
    g = ST.defaults()["imd"]
    assert I.rms_ratio(dict(g, std="CCIF"), 48000) == pytest.approx(math.sqrt(0.5))
    assert I.rms_ratio(dict(g, std="SMPTE"), 48000) == pytest.approx(math.sqrt(17) / 5)
    assert I.rms_ratio(dict(g, std="DIN"), 48000) == pytest.approx(math.sqrt(17) / 5)
    assert I.rms_ratio(dict(g, std="Custom", ratio=1.0), 48000) == pytest.approx(math.sqrt(0.5))
    a1, a2 = I.amplitudes(0.0, 4.0)
    assert I.rms_ratio(dict(g, std="SMPTE"), 48000) == pytest.approx(math.hypot(a1, a2) / (a1 + a2))
    assert 0.3 < I.rms_ratio(dict(g, std="Multitone"), 48000) < 0.45
    assert 0.25 < I.rms_ratio(dict(g, std="NPR"), 48000) < 0.45
    assert 0.99 < I.rms_ratio(dict(g, std="DIM30"), 96000) < 1.1


def imd_on_a_rated_load(std, watts, out_v, load=330.0):
    s = ST.defaults()
    s["session"].update(dut="device", device="An amplifier", load=load, loadWatts=watts)
    s["imd"].update(std=std, mode="Single", drive="Output volts", outV=out_v)
    return s


def test_an_imd_level_set_at_the_output_is_held_to_the_load_s_rating_by_what_plays():
    """'DUT output voltage (equivalent sine)' 0.8124 V is a CCIF pair of 0.5745 V RMS, 1 mW into 330 ohm: the check before a run
    held the 0.8124 V against the rating, as 2 mW, and said '0.8124 V RMS is more than ...' of a pair that plays 0.5745 V."""
    assert E.drive_problem("imd", imd_on_a_rated_load("CCIF", 0.0011, 0.8124)) is None
    why = E.drive_problem("imd", imd_on_a_rated_load("CCIF", 0.0009, 0.8124))
    assert why == ("0.8124 V RMS peak as a sine: 0.5745 V RMS in all, 1 mW, more than the 0.0009 W the 330 Ω load is rated for "
                   "(0.545 V RMS across it). Nothing was played."), why
    # SMPTE's 4:1 pair is 0.8246 of its level: 1 V peak as a sine is 0.8246 V RMS, 2.06 mW into 330 ohm
    assert E.drive_problem("imd", imd_on_a_rated_load("SMPTE", 0.0021, 1.0)) is None
    why = E.drive_problem("imd", imd_on_a_rated_load("SMPTE", 0.002, 1.0))
    assert why.startswith("1 V RMS peak as a sine: 0.8246 V RMS in all, 2.06 mW, more than the 0.002 W"), why
    # in watts: 1 W peak as a sine into 8 ohm, SMPTE, is 0.68 W in all
    s = imd_on_a_rated_load("SMPTE", 0.6, 1.0, load=8.0)
    s["imd"].update(drive="Output watts", outW=1.0)
    assert E.drive_problem("imd", s).startswith("1 W peak as a sine into 8 Ω: 2.332 V RMS in all, 680 mW, more than the 0.6 W"), E.drive_problem("imd", s)
    s["session"]["loadWatts"] = 0.7
    assert E.drive_problem("imd", s) is None
    # the inputs' 40 V peak stays on the peak: 28.3 V peak as a sine is 40 V peak, 20 V RMS in all
    s = imd_on_a_rated_load("CCIF", 0.0, 28.4)
    assert "V peak at the analyzer's inputs" in E.drive_problem("imd", s)
    assert E.drive_of("imd", imd_on_a_rated_load("CCIF", 0.0, 0.8124))["text"] == "0.8124 V RMS peak as a sine"


def test_an_imd_sweep_is_held_to_the_load_s_rating_by_the_pair_s_rms():
    """A CCIF sweep into 8 ohm rated 5 W (+16.0 dBV): its pair is 3.01 dB under its level, peak as a sine, so the step
    at +18 dBV peak as a sine (+15 dBV RMS, 3.95 W) plays, where the stop held the level itself to the rating; the step
    at +20 (+17 dBV RMS, 6.3 W) does not, and the stop says so in the pair's RMS."""
    qa = qa_with(dut_gain_db=20.0)
    s = ST.defaults()
    s["session"].update(dut="device", device="An amplifier", load=8.0, loadWatts=5.0)
    s["imd"].update(std="CCIF", mode="Sweep", step=2.0, fft=32768, **{"from": -6.0, "to": -2.0})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert not r["stopped"] and len(r["steps"]) == 3, r["stopped"]
    assert not [k for k in E.parts_checks(r, s) if k["level"] == "bad"]
    s["imd"]["to"] = 0.0
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert r["stopped"] and len(r["steps"]) == 3, r["stopped"]
    assert re.search(r"an RMS of about \+17\.\d dBV on the inputs \(\+20\.\d dBV peak as a sine\), above the \+16\.0 dBV", r["stopped"]), r["stopped"]
    assert "5 W the 8 Ω load" in r["stopped"], r["stopped"]


def test_a_quiet_start_s_falling_noise_passes_the_imd_stop():
    """A Multitone or NPR sweep from -80 dBV read the analyzer's noise at its first step (4 %) and stopped there, though
    the reading fell 10 dB a step: a falling reading passes the stop, as it does the level sweep's."""
    for std in ("Multitone", "NPR"):
        r, _ = run(qa_with(), std=std, mode="Sweep", step=10.0, stopAt=1, fft=32768, **{"from": -80.0, "to": 0.0})
        assert len(r["steps"]) == 9 and r["stopped"] is None, (std, r["stopped"])
        assert r["steps"][0]["L"]["imd"] > -40.0                    # over the stop at the first step, and passed


def test_the_imd_stop_still_stops_a_clipping_device():
    """Distortion rising over the limit stops the sweep: a multitone at the first step whose TD+N passes 1 % (one step
    later at the latest), and a pair of tones at the step whose IMD passes it; each named by what was read."""
    span = dict(mode="Sweep", step=5.0, fft=32768, **{"from": -40.0, "to": 0.0})
    for std, word in (("Multitone", "TD+N reached"), ("SMPTE", "IMD reached")):
        free, _ = run(qa_with(dut_gain_db=20.0, dut_clip_v=4.0), std=std, stopAt="Off", **span)
        mine = lambda res: [st for st in res["steps"] if (st["dbv"] + 40.0) % 5.0 == 0]     # the sweep's own steps, not those refining 1 %
        over = next(i for i, st in enumerate(mine(free)) if st["L"]["imd"] > -40.0)
        r, _ = run(qa_with(dut_gain_db=20.0, dut_clip_v=4.0), std=std, stopAt=1, **span)
        assert r["stopped"] and r["stopped"].startswith(word), (std, r["stopped"])
        own = mine(r)
        assert over + 1 <= len(own) <= over + (2 if std == "Multitone" else 1), (std, over, len(own))


def test_a_reading_after_a_dash_is_not_the_imd_stop_s_first_step():
    """A sweep whose first step read a dash (CCIF from -60 dBV into a device with 20 dB of gain, a 0.3 V soft clip and
    10 mV of noise) passed the stop at step 2, over it at 2.3 %, as if it were the first step, and played step 3, 20 dB
    louder, into clipping (37 %). Only the sweep's own first step may be over the limit."""
    kw = dict(dut_gain_db=20.0, dut_clip_v=0.3, dut_noise=0.01)
    for std, step, at in (("CCIF", 20.0, 2), ("SMPTE", 20.0, 2), ("CCIF", 10.0, 3)):
        r, _ = run(qa_with(**kw), std=std, mode="Sweep", stopAt=1, step=step, fft=32768, **{"from": -60.0, "to": 0.0})
        assert r["steps"][0]["L"]["imd"] is None and r["steps"][0]["R"]["imd"] is None, (std, step)
        assert len(r["steps"]) == at and r["stopped"] and f"above the -40.0 dB stop, at step {at}" in r["stopped"], (std, step, r["stopped"])


def test_the_imd_stop_s_step_before_is_the_step_before(monkeypatch):
    """The stop compares a reading with the step right before it: after a step that read a dash, the next reading over
    the limit isn't falling (unknown against a dash), nor is it the first step, wherever the dash falls."""
    real = I.read_block
    for script, at in (([None, -30.0, -20.0], 2),               # a dash, then a first reading over the limit
                       ([-30.0, None, -31.0, -20.0], 3)):       # over at the first step, a dash, then a reading a dB under the first
        seen = []

        def scripted(*a, **k):
            r = dict(real(*a, **k))
            r["imd"] = script[len(seen) // 2] if len(seen) // 2 < len(script) else -60.0
            seen.append(1)
            return r
        monkeypatch.setattr(I, "read_block", scripted)
        s = ST.defaults()
        s["imd"].update(std="SMPTE", mode="Sweep", step=10.0, stopAt=1, fft=32768, **{"from": -60.0, "to": 0.0})
        raw = I.acquire(E.Ctx(qa_with(), s))
        # the sweep's own steps; any refining where IMD reaches 1 % lie below the stop, and the step it names is its row by level
        assert len(raw.meta["steps"]) - raw.meta["refined"] == at, (script, raw.meta["stopped"])
        row = [st["dbv"] for st in raw.meta["steps"]].index(-60.0 + 10.0 * (at - 1)) + 1
        assert raw.meta["stopped"] and raw.meta["stopped"].endswith(f"above the -40.0 dB stop, at step {row}"), (script, raw.meta["stopped"])


def test_second_order_sidebands_match_theory():
    a2, level = 0.02, -6.0
    qa = qa_with(distortion=(a2, 0.0))
    peak = math.sqrt(2) * 10 ** (level / 20)
    r, _ = run(qa, std="SMPTE", level=level)
    a_low = peak * 0.8
    expect = 2 * a2 * a_low                               # two sidebands, each a2 A1 A2, added as voltages, against A2:
    assert 10 ** (r["channels"]["L"]["imd"] / 20) == pytest.approx(expect, rel=0.01)     # the modulation depth
    assert r["channels"]["L"]["d2"] == pytest.approx(r["channels"]["L"]["imd"], abs=0.01)
    assert r["summing"].startswith("an order's products added as voltages") and r["reference"] == "the upper tone"
    old, _ = run(qa, std="SMPTE", level=level, sum="Powers")              # every product as a power: 3.01 dB lower for a pair
    assert 10 ** (old["channels"]["L"]["imd"] / 20) == pytest.approx(math.sqrt(2) * a2 * a_low, rel=0.01)
    assert old["summing"] == "every product added as a power"
    r, _ = run(qa, std="CCIF", level=level)                               # the 1 kHz tone against both tones' RMS sum
    assert 10 ** (r["channels"]["L"]["d2"] / 20) == pytest.approx(a2 * peak / 2 / math.sqrt(2), rel=0.01)
    assert r["reference"] == "both tones, their RMS sum"
    one, _ = run(qa, std="CCIF", level=level, ccifRef="One tone")
    assert 10 ** (one["channels"]["L"]["d2"] / 20) == pytest.approx(a2 * peak / 2, rel=0.01)
    assert one["channels"]["L"]["d2"] == pytest.approx(r["channels"]["L"]["d2"] + 3.01, abs=0.02)


def test_third_order_and_a_clean_loopback():
    qa = qa_with(distortion=(0.0, 0.05))
    r, _ = run(qa, std="DIN", level=-6.0)
    d2 = r["channels"]["L"]["d2"]
    assert r["channels"]["L"]["d3"] > -40 and (d2 is None or d2 < -120)        # a pure cubic: no second order to speak of
    clean = qa_with()
    r, _ = run(clean, std="SMPTE", level=-6.0, maxOrder="4 pairs (orders 2–5)")      # the four pairs: with the standard's 12 a noise-made product shows now and then
    for c in "LR":
        assert r["channels"][c]["floor"] < -110
    assert "below the noise" in r["summary"] or all(r["channels"][c]["imd"] < -130 for c in "LR" if r["channels"][c]["imd"] is not None)


def test_a_sweep_in_watts_stops_at_its_limit(tmp_path):
    qa = qa_with(dut_gain_db=20.0, dut_clip_v=12.0)
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0)
    s["imd"].update(std="SMPTE", mode="Sweep", drive="Output watts", fromW=0.05, toW=10.0, step=3.0, stopAt=10, fft=32768)
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    assert r["mode"] == "Sweep" and r["stopped"] and "stop" in r["stopped"]
    imds = [st["L"]["imd"] for st in r["steps"]]
    assert imds == sorted(imds)                           # a soft clip: IMD only rises with level
    assert L["levelAt1pct"]["watts"] == pytest.approx(r["steps"][0]["L"]["watts"] * 10 ** ((-40 - imds[0]) / 10 / 2), rel=0.5)
    v = E.verdict("imd", r, {"imd": -50.0})
    assert v["metric"] == "Worst IMD" and not v["pass"]
    rows = readings_rows("imd", r)
    assert any(row[0] == "Worst IMD" for row in rows) and rows[0][0] == "Gain at the probe"
    rec = {"id": "r0001", "created": "now", "results": r, "settings": s}
    write_csv(tmp_path / "imd.csv", "imd", rec)
    head = next(row for row in csv.reader(open(tmp_path / "imd.csv", encoding="utf-8")) if row and row[0] == "step")
    # audit reports2-7: the levels are those of the sine with the same peak, and the headings and the axis say so
    assert "L IMD dB" in head and "L watts, peak as a sine" in head and "L watts" not in head
    assert {"generator level dBV (equivalent sine)", "L level dBV, peak as a sine", "L volts, peak as a sine"} <= set(head)
    pytest.importorskip("matplotlib")
    from app import plots
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    plots.draw(ax, "imd", r, s)
    assert ax.get_xlabel() == "W at the output, peak as a sine"
    plt.close(fig)


def _periodic(std, distortion=(0.0, 0.0), level=-10.0, fft=65536):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=distortion)
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": std, "level": level, "fft": fft, "range": "Auto"}})
    return E.ANALYSE["imd"](E.ACQUIRE["imd"](E.Ctx(qa, s)), s)


def test_multitone_separates_the_orders_and_reads_the_response():
    from app import imd as I
    plan = I.periodic_plan("Multitone", 48000, 65536)
    assert len(plan["bins"]) == 31 and all(k % 4 == 2 for k in plan["bins"]) and plan["bins"] == sorted(set(plan["bins"]))
    x, rms = I.periodic_wave("Multitone", plan, 65536)
    # equal tones, peak 1 V between the samples (the largest sample a hair under it)
    assert signals.true_peak_of(x) == pytest.approx(1.0) and 0.9999 < np.max(np.abs(x)) <= 1.0 and np.allclose(rms, rms[0])
    clean = _periodic("Multitone")
    L = clean["channels"]["L"]
    assert L["imd"] < -95 and L["even"] is None and L["odd"] is None and L["td"] is None      # just the floor: no products clear of it
    assert abs(L["flatMin"]) < 0.01 and abs(L["flatMax"]) < 0.01 and abs(L["gain1k"]) < 0.01
    assert L["level"] == pytest.approx(-10.0, abs=0.05) and clean["crestDb"] == pytest.approx(11.9, abs=0.5)
    assert len(L["tones"]) == 31 and clean["tonesN"] == 31
    even = _periodic("Multitone", (0.01, 0.0))["channels"]["L"]                              # second order only
    assert even["even"] > L["noise"] + 30 and even["odd"] is None
    odd = _periodic("Multitone", (0.0, 0.01))["channels"]["L"]                                # third order only
    assert odd["odd"] > L["noise"] + 20 and odd["even"] is None
    # the odd bins: the noise alone, the same whatever the distortion (Metzler, AMH p.75)
    assert abs(even["noise"] - L["noise"]) < 1.0 and abs(odd["noise"] - L["noise"]) < 1.0
    assert even["td"] > L["noise"] + 25 and even["td"] == pytest.approx(even["even"], abs=0.3)   # even + odd = td
    assert "TD+N" in clean["summary"]


def test_npr_notches_fill_with_distortion():
    clean = _periodic("NPR")
    L = clean["channels"]["L"]
    assert len(L["notches"]) == 3 and L["npr"] > 90 and L["imd"] == pytest.approx(-L["npr"], abs=0.01)
    dirty = _periodic("NPR", (0.0, 0.01))["channels"]["L"]
    assert dirty["npr"] < L["npr"] - 20
    assert clean["summary"].startswith("NPR")
    rows = readings_rows("imd", clean)
    assert any(r[0].startswith("NPR") for r in rows) and sum(r[0].startswith("  notch at") for r in rows) == 3
    from app import imd as I
    with pytest.raises(E.MeasureError):                                    # a notch narrower than two bins
        I.periodic_plan("NPR", 48000, 2048)


def test_a_sweep_reads_the_floor_with_the_generator_off():
    for std in ("SMPTE", "Multitone", "NPR"):
        qa = qa_with(distortion=(0.0, 0.05))
        s = ST.validate_patch(ST.defaults(), {"imd": {"std": std, "mode": "Sweep", "from": -50, "to": -10, "step": 10, "fft": 32768}})
        raw = I.acquire(E.Ctx(qa, s))
        r = I.analyse(raw, s)
        assert raw.arrays["fL"].shape[0] == len(raw.meta["floor_ranges"]) >= 1
        lo, hi = r["steps"][0]["L"], r["steps"][-1]["L"]
        assert lo["floorOff"] is not None and lo["floorOff"] - hi["floorOff"] > 25, std     # 40 dB more signal
        assert hi["imd"] > hi["floorOff"] + 10, (std, hi["imd"], hi["floorOff"])             # loud steps read distortion
        if std != "SMPTE":
            assert abs(lo["imd"] - lo["floorOff"]) < 4, (std, lo["imd"], lo["floorOff"])     # quiet ones the noise
    s = ST.validate_patch(s, {"imd": {"floor": "Off"}})
    raw = I.acquire(E.Ctx(qa, s))
    assert "fL" not in raw.arrays and "floorOff" not in I.analyse(raw, s)["steps"][0]["L"]


def test_your_own_pair_the_orders_and_the_dfd_reference():
    # two close tones through a square law and a cube law: d2 at f2 - f1, d3 beside the pair, as CCIF has them
    qa = qa_with(distortion=(0.02, 0.05))
    r, s = run(qa, std="Custom", f1=9000.0, f2=10000.0, ratio=1.0, kind="Difference", level=-6.0, ccifRef="One tone", sum="Powers")
    L = r["channels"]["L"]
    assert r["kind"] == "Difference" and r["reference"] == "one tone" and r["maxOrder"] == 3
    assert [p["name"] for p in L["products"]] == ["d2", "d3 low", "d3 high"]
    assert L["products"][0]["hz"] == pytest.approx(1000.0, abs=2) and L["products"][1]["hz"] == pytest.approx(8000.0, abs=3)
    a = math.sqrt(2) * 10 ** (-6 / 20) / 2                 # each tone's peak volts
    assert L["d2"] == pytest.approx(20 * math.log10(0.02 * a), abs=0.3)                       # a2 A^2 over A
    assert L["d3"] == pytest.approx(20 * math.log10(0.75 * 0.05 * a * a * math.sqrt(2)), abs=0.3)   # two of 3/4 a3 A^3, as power
    assert set(L["orders"]) == {"2", "3"} and L["orders"]["2"] == L["d2"]
    # against both tones' voltages summed, the two d3 products added as voltages (Audio Precision's DFD, REW)
    r2 = I.analyse(I.acquire(E.Ctx(qa, s)), ST.validate_patch(s, {"imd": {"ccifRef": "Both tones", "sum": "Voltages", "maxOrder": 5}}))
    L2 = r2["channels"]["L"]
    assert r2["reference"] == "both tones, their voltages summed" and L2["d2"] == pytest.approx(L["d2"] - 6.02, abs=0.1)
    assert L2["d3"] == pytest.approx(L["d3"] - 6.02 + 3.01, abs=0.15)
    # the defaults, as QuantAsylum's ITU test: against the tones' RMS sum, an order's pair added as voltages
    r4 = I.analyse(I.acquire(E.Ctx(qa, s)), ST.validate_patch(s, {"imd": {"ccifRef": "Both, RMS", "sum": "Voltages"}}))
    L4 = r4["channels"]["L"]
    assert ST.defaults()["imd"]["ccifRef"] == "Both, RMS" and ST.defaults()["imd"]["sum"] == "Voltages"
    assert L4["d2"] == pytest.approx(L["d2"] - 3.01, abs=0.1) and L4["d3"] == pytest.approx(L["d3"] - 3.01 + 3.01, abs=0.15)
    assert L4["imd"] == pytest.approx(10 * math.log10(10 ** (L4["d2"] / 10) + 10 ** (L4["d3"] / 10)), abs=0.05)    # orders add as powers
    assert set(L2["orders"]) == {"2", "3", "4", "5"} and [p["name"] for p in L2["products"]][-2:] == ["d5 low", "d5 high"]
    # the same pair read as sidebands is another measurement: 10 kHz +/- n x 9 kHz
    r3, _ = run(qa, std="Custom", f1=100.0, f2=5000.0, ratio=4.0, kind="Sidebands", level=-6.0)
    assert r3["kind"] == "Sidebands" and r3["reference"] == "the upper tone" and r3["channels"]["L"]["products"][0]["hz"] == pytest.approx(4900.0, abs=2)
    assert I.products("SMPTE", 60.0, 7000.0, 48000, None, 5) == I.products("Custom", 60.0, 7000.0, 48000, "Sidebands", 5)
    assert max(o for _, _, o in I.products("SMPTE", 60.0, 7000.0, 48000)) == 13          # the standard's own: every pair to 750 Hz
    assert len(I.products("SMPTE", 60.0, 7000.0, 48000, None, 9)) == 16
    assert [p[0] for p in I.products("CCIF", 19000.0, 20000.0, 96000)] == ["d2", "d3 low", "d3 high"]
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Custom", "f1": 5000.0, "f2": 1000.0}})


def test_intermodulation_against_frequency():
    qa = qa_with(distortion=(0.02, 0.05))
    r, s = run(qa, std="CCIF", mode="Frequency", fStart=2000.0, fStop=20000.0, fPts="1", level=-6.0, fft=32768)
    assert r["mode"] == "Frequency" and r["kind"] == "Difference" and 3 <= len(r["steps"]) <= 5
    for st in r["steps"]:
        assert st["f2"] - st["f1"] == pytest.approx(1000.0, abs=3) and (st["f1"] + st["f2"]) / 2 == pytest.approx(st["f"], rel=0.01)
        assert st["L"]["products"][0]["hz"] == pytest.approx(1000.0, abs=3)             # d2 stays put while the pair climbs
        assert st["L"]["floorOff"] is not None and st["L"]["floorOff"] < st["L"]["imd"] - 20
    d2 = [st["L"]["d2"] for st in r["steps"]]
    assert max(d2) - min(d2) < 0.5                                                       # a law with no memory: the same at each
    assert r["channels"]["L"]["worstAt"] in [st["f"] for st in r["steps"]] and r["channels"]["L"]["levelAt1pct"] is None
    assert E.verdict("imd", r, {"imd": -20.0})["metric"] == "Worst IMD"
    rows = readings_rows("imd", r)
    assert rows[0][0] == "Worst IMD" and rows[1][0] == "  at"
    # a sideband pair keeps its low tone and steps the upper one
    r, s = run(qa, std="SMPTE", mode="Frequency", fStart=1000.0, fStop=16000.0, fPts="1", level=-6.0, fft=32768)
    assert all(st["f1"] == pytest.approx(60.0, abs=2) for st in r["steps"]) and [round(st["f2"] / 1000) for st in r["steps"]] == [1, 2, 4, 8, 16]
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Multitone", "mode": "Frequency"}})
    pytest.importorskip("matplotlib")
    from app import plots
    assert plots.render_png("imd", r, s, width=500, height=260)[:4] == b"\x89PNG"


def test_dim_a_square_and_a_sine():
    fs, n = 96000, 65536
    f1, f2, ratio = I.tones("DIM30", fs, n)
    unit, peak_db = I.dim_unit(fs, n, f1, f2, 30000.0)
    assert signals.true_peak_of(unit) == pytest.approx(1.0) and np.max(np.abs(unit)) <= 1.0     # its peak between samples at 1
    assert 12 < peak_db < 16                                                         # the square's top and a quarter of it more
    names = I.products("DIM30", 3150.0, 15000.0, fs)
    assert [round(p[1]) for p in names] == [11850, 8700, 5550, 2400, 750, 3900, 7050, 10200, 13350]
    # the clean signal has nothing at the nine product frequencies; a cubic law puts something there
    clean = I.analyse_block(np.tile(unit, 1) * 0.5, fs, "DIM30", f1, f2, "DIM", 10, "one", peak_db)
    assert (clean["imd"] is None or clean["imd"] < -150) and clean["level"] == pytest.approx(20 * math.log10(0.5 / math.sqrt(2)), abs=0.05)
    bent = 0.5 * unit + 0.3 * (0.5 * unit) ** 3
    dirty = I.analyse_block(bent, fs, "DIM30", f1, f2, "DIM", 10, "one", peak_db)
    assert dirty["imd"] is not None and -60 < dirty["imd"] < -10 and set(dirty["orders"]) == {"2", "3"}
    # the square has odd harmonics only: against an odd one the product is second order, an even k needs two (third)
    assert [p[2] for p in names] == [2, 3, 2, 3, 2, 3, 2, 3, 2]
    square = 0.5 * unit + 0.05 * (0.5 * unit) ** 2 + 1e-7 * np.random.default_rng(4).standard_normal(n)     # a pure square law: second order only
    sq = I.analyse_block(square, fs, "DIM30", f1, f2, "DIM", 3, "one", peak_db)
    assert sq["d3"] is None and sq["d2"] == pytest.approx(sq["imd"], abs=0.01) and all(p["order"] == 2 for p in sq["products"] if p["dbc"] is not None)
    # through the app: refused at 48 kHz, measured at 96 kHz
    qa = qa_with(distortion=(0.0, 0.05))
    with pytest.raises(E.MeasureError, match="96 kHz"):
        run(qa, std="DIM30", level=-6.0)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.0, 0.05))
    qa = QA403(fake, sample_rate=96000, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    r, s = run(qa, std="DIM30", level=-6.0)
    L = r["channels"]["L"]
    assert r["kind"] == "DIM" and r["reference"] == "the 15 kHz sine" and len(L["products"]) == 9
    assert L["imd"] is not None and L["level"] == pytest.approx(-6.0, abs=0.5)     # the cubic law lifts the sine a little
    assert L["tone1"] > L["tone2"] + 10                                              # the square's fundamental over the sine
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "DIM30", "mode": "Frequency"}})


@pytest.mark.parametrize("fs", [96000, 192000])
def test_dim_at_the_ceiling_is_played_not_refused(fs):
    # the block was scaled by its largest sample, and read as the loop it is it peaks up to 0.002 dB over that: a sweep
    # to its default top (the ceiling) and a single level at the ceiling were refused as above it, the whole run lost
    for std in ("DIM30", "DIM100"):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
        qa = QA403(fake, sample_rate=fs, relock_s=0, settle_s=0.05)
        qa.connect()
        qa.arm(ST.CEILING_DBV)
        s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Unbalanced"}, "session": {"dut": "none"}, "analyzer": {"rate": fs},
                                               "imd": {"std": std, "mode": "Sweep", "step": 10.0}})
        assert s["imd"]["to"] == pytest.approx(ST.CEILING_DBV)                       # the sweep's default top: the ceiling
        r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
        assert r["kind"] == "DIM" and r["mode"] == "Sweep" and len(r["steps"]) == 5 and not r.get("stopped")
        assert r["steps"][-1]["L"]["level"] == pytest.approx(ST.CEILING_DBV, abs=0.05)              # the last step played at it
        s = ST.validate_patch(s, {"imd": {"mode": "Single", "level": ST.CEILING_DBV}})
        r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
        assert r["channels"]["L"]["level"] == pytest.approx(ST.CEILING_DBV, abs=0.05)
        f1, f2, _ = I.tones(std, fs, 65536)
        unit, _ = I.dim_unit(fs, 65536, f1, f2, I.DIM[std])
        assert signals.true_peak_of(unit) <= 1.0 + 1e-9


def test_multitone_crosstalk_and_snr():
    qa = qa_with(crosstalk_db_1k=-70.0)             # (relock_s 0: the DIM test before this one changed the rate)
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "Multitone", "level": -10.0, "fft": 65536, "range": "Auto"}})
    raw = E.ACQUIRE["imd"](E.Ctx(qa, s))
    assert {"xLL", "xLR", "xRL", "xRR", "qL", "qR"} <= set(raw.arrays)
    r = E.ANALYSE["imd"](raw, s)
    for d in ("LR", "RL"):
        x = r["crosstalk"][d]
        f, db = np.array(x["f"]), x["db"]
        assert len(f) == r["tonesN"] and x["worst"]["hz"] > 5000                 # a capacitive leak: worst at the top
        i1k = int(np.argmin(np.abs(f - 1000.0)))
        def leak(hz):                                                            # the simulator differentiates with a central difference
            wt = 2 * math.pi * hz / 48000
            return -70.0 + 20 * math.log10(hz / 1000.0 * math.sin(wt) / wt)
        for hz in (1000.0, 2000.0, 8000.0):                                      # 6 dB an octave
            i = int(np.argmin(np.abs(f - hz)))
            assert db[i] == pytest.approx(leak(f[i]), abs=0.5)
    L = r["channels"]["L"]
    assert L["snr"] > 80 and L["noiseOff"] < -95 and L["snr"] == pytest.approx(L["rms"] - L["noiseOff"], abs=0.05)
    rows = readings_rows("imd", r)
    assert any(row[0].startswith("SNR") for row in rows) and any(row[0].startswith("Crosstalk at the tones") for row in rows)
    # off: the one block only; and no leak reads under the floor
    raw = E.ACQUIRE["imd"](E.Ctx(qa, ST.validate_patch(s, {"imd": {"mtExtra": "Off"}})))
    assert "qL" not in raw.arrays and E.ANALYSE["imd"](raw, s)["crosstalk"] is None
    r = E.ANALYSE["imd"](E.ACQUIRE["imd"](E.Ctx(qa_with(), s)), s)
    assert all(r["crosstalk"][d]["worst"] is None for d in ("LR", "RL"))


def test_a_project_saved_before_the_conventions_were_settings_takes_the_new_defaults():
    from app.controller import Controller
    old = Controller._merge_defaults({"imd": {"std": "CCIF", "ccifRef": "One tone"}})         # no `sum`: saved before
    assert old["imd"]["ccifRef"] == "Both, RMS" and old["imd"]["sum"] == "Voltages" and old["imd"]["std"] == "CCIF"
    chosen = Controller._merge_defaults({"imd": {"std": "CCIF", "ccifRef": "One tone", "sum": "Voltages"}})
    assert chosen["imd"]["ccifRef"] == "One tone"                                         # chosen since: it stays
    assert Controller._merge_defaults({"imd": {"ccifRef": "Both tones"}})["imd"]["ccifRef"] == "Both tones"


def test_a_multitone_is_read_once_the_coupling_s_start_up_step_has_gone(monkeypatch):
    # On the bench (11 Nov 2026) the multitone read TD+N -72 dB through cables alone, the same on both channels: the
    # tones' onset through the analyzer's AC-coupled inputs (0.4 Hz) leaves a decaying step, and a block read with no
    # window takes anything that doesn't repeat for distortion. Whole blocks are played first now.
    from qa403.dut import HighPass

    def tdn(settle_s):
        monkeypatch.setattr(I, "PERIODIC_SETTLE_S", settle_s)
        qa = qa_with(dut_hp=HighPass(0.4))
        r, _ = run(qa, std="Multitone", level=-6.0, mtExtra="Off")
        return r["channels"]["L"]["imd"]
    assert tdn(0.0) > -85.0                                  # as it was: the step, not the device
    assert tdn(2.5) < -98.0                                  # as it is: the simulated analyzer's own noise
    assert I.PERIODIC_SETTLE_S == 2.5


def test_npr_is_the_density_beside_each_notch_not_the_band_s_mean():
    # the played noise with white noise of a known density laid over it: in each notch the ratio is the played density
    # just beside the notch over that white density. The noise is pink, so the band's mean density (which this used)
    # sat 10.8 dB under what is played at 250 Hz, and the NPR there read that much low.
    fs, n = 48000, 65536
    plan = I.periodic_plan("NPR", fs, n)
    unit, rms = I.periodic_wave("NPR", plan, n)
    rng = np.random.default_rng(4)
    white = 1e-5 * unit.std() / 1.0 * rng.standard_normal(n)
    r = I.analyse_periodic(unit + white, fs, "NPR", plan, rms, 0.0)
    p_unit = np.abs(np.fft.rfft(unit) / (n / 2)) ** 2 / 2
    p_white = float(np.mean(np.abs(np.fft.rfft(white) / (n / 2)) ** 2 / 2))
    for row, (fc, a, b) in zip(r["notches"], plan["notches"]):
        w = b - a + 1
        beside = np.concatenate([p_unit[a - w:a], p_unit[b + 1:b + 1 + w]])
        want = 10 * math.log10(float(beside[beside > 0].mean()) / p_white)
        assert row["npr"] == pytest.approx(want, abs=1.5), (fc, row["npr"], want)
    by_hz = {round(row["hz"]): row["npr"] for row in r["notches"]}
    assert by_hz[250] - by_hz[4000] == pytest.approx(10 * math.log10(4000 / 250), abs=2.0)     # pink: 12 dB more at 250 Hz than at 4 kHz



def _pw(*dbs):
    return 10 * math.log10(sum(10 ** (d / 10) for d in dbs))


def test_multitone_products_are_summed_over_their_own_bins_so_td_plus_noise_is_tdn():
    """A33: TD was scaled to the band (+3 dB, over TD+N), even and odd to all the bins (+6 dB), each stretch doubled."""
    r = _periodic("Multitone", (0.001, 0.003))["channels"]["L"]
    assert r["td"] is not None and r["even"] is not None and r["odd"] is not None
    assert _pw(r["even"], r["odd"]) == pytest.approx(r["td"], abs=0.3)             # even + odd = TD
    assert _pw(r["td"], r["noise"]) == pytest.approx(r["imd"], abs=0.5)            # TD + N = TD+N
    assert r["td"] < r["imd"]
    seg = [s_ for s_ in r["segments"] if s_["td"] is not None and s_["even"] is not None and s_["odd"] is not None]
    assert seg and all(_pw(s_["even"], s_["odd"]) == pytest.approx(s_["td"], abs=0.3) for s_ in seg)
    assert all(_pw(s_["td"], s_["noise"]) <= s_["tdn"] + 0.6 for s_ in seg)


def test_a_tones_own_harmonics_are_not_read_as_intermodulation():
    """A34: DIN's 249.76 Hz x 4 sat on the 1 kHz point's products; a 0.73 Hz 'product' was kept."""
    fs = 48000
    f1 = 249.76
    ps = I.products("DIN", f1, 1000.0, fs)
    lobe = 12.0 * fs / 65536
    assert all(not I._on_harmonic(f, f1, 1000.0, lobe) for _, f, _ in ps) and all(f > 2 * lobe for _, f, _ in ps)
    assert len(I.products("DIN", f1, 1000.0, fs, avoid_harmonics=False)) > len(ps)
    assert len(I.products("DIN", 249.76, 8000.0, fs)) == len(I.products("DIN", 249.76, 8000.0, fs, avoid_harmonics=False))   # the standard pair itself is clear
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "DIN", "mode": "Frequency", "fStart": 800.0, "fStop": 3000.0, "fPts": "ISO", "fft": 65536}})
    how = I.spec("DIN", s["imd"])
    f1b, f2b, _ = I.tones("DIN", fs, 65536, s["imd"])
    pts = I.pairs_across(s["imd"], "DIN", f1b, f2b, how, fs, 65536)
    assert pts
    clear = (I.CLEAR_BINS - 0.5) * fs / 65536             # the clearance in bins of the FFT used (9), not 12 x fs / 65536 Hz
    for fc, a, b in pts:                                   # every point's products clear of both tones' harmonics
        assert all(not I._on_harmonic(f, a, b, clear) for _, f, _ in I.products("DIN", a, b, fs, how["kind"], how["max_order"], avoid_harmonics=False, n=65536))
    near = [p for p in pts if abs(p[0] - 1000.0) < 1.0]                      # 1 kHz = 4 x f1: every product on a harmonic before
    assert near and abs(near[0][2] / near[0][1] - round(near[0][2] / near[0][1])) * near[0][1] > clear   # nudged off 4 x f1
    assert len(pts) >= 2


def test_sidebands_are_read_against_clean_noise_when_the_low_tone_is_few_bins_wide():
    """A35: at 192 kHz on a 32k FFT SMPTE's low tone is 10 bins; the neighbouring sidebands filled the noise window."""
    fs, n = 192000, 32768
    f1, f2 = 60.0 * (fs / n) / (fs / n), 7000.0
    from qa403 import signals
    f1, f2 = signals.bin_centred(60.0, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    rng = np.random.default_rng(7)
    low, high = 0.8 * np.sin(2 * np.pi * f1 * t), 0.2 * np.sin(2 * np.pi * f2 * t)
    x = low + high * (1 + 2 * 10 ** (-70 / 20) * np.sin(2 * np.pi * f1 * t)) + 1e-6 * rng.standard_normal(n)   # AM sidebands 70 dB under the high tone
    r = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "volts")
    assert r["d2"] is not None and r["d2"] == pytest.approx(-70.0 + 6.02, abs=1.0)        # the pair as voltages: 6 dB over one sideband
    assert r["floor"] < -95 and r["bound"] < -90



def test_a_clean_device_reads_a_noise_made_sideband_no_more_often_than_the_gate_allows_at_192k():
    """imd-r2-1: with every sideband in the record masked, at 192 kHz on 32k (the low tone 9 or 10 bins wide) the noise
    beside each product was the median of 12 clean bins, not the 32 seen_gate's scatter term assumes: a clean two-tone
    signal read a noise-made product in 5 % of runs (and up to 6.6 % on more seeds), against IMD_FALSE = 1 %."""
    fs, n, seeds = 192000, 32768, 300
    for low in (50.0, 60.0):                                     # 52.7 Hz (9 bins) and 58.6 Hz (10 bins) on the bins
        f1, f2 = signals.bin_centred(low, fs, n), signals.bin_centred(7000.0, fs, n)
        t = np.arange(n) / fs
        clean = 0.8 * np.sin(2 * np.pi * f1 * t) + 0.2 * np.sin(2 * np.pi * f2 * t)
        hits, err = 0, []
        for seed in range(seeds):
            w = 1e-5 * np.random.default_rng(50000 + seed).standard_normal(n)
            a = I.analyse_block(clean + w, fs, "SMPTE", f1, f2, "Sidebands", None)
            hits += any(v is not None for v in a["orders"].values())
            sp = M.spectrum(w, fs, I.WINDOW)                     # the true noise in the products' lobes, from the noise alone
            true = (2 * M._LOBE[I.WINDOW] + 1) * float(np.mean(sp.pwr[int(5000 / sp.bin_hz):int(9000 / sp.bin_hz)])) * a["productsRead"]
            err.append(a["floor"] - 10 * math.log10(true / 10 ** (a["tone2"] / 10)))
        assert hits <= 4, (low, hits)                            # 1 % of 300 is 3
        assert abs(float(np.mean(err))) < 0.2 and float(np.std(err)) < 0.82, (low, np.mean(err), np.std(err))

def _wilson(k, n, z=3.2905):
    """The 99.9 % Wilson interval of k in n."""
    p, d = k / n, 1 + z * z / n
    c, h = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


@pytest.mark.parametrize("fs,n,seeds", [(48000, 65536, 2000), (96000, 32768, 2000)])
def test_the_products_gate_lets_noise_through_at_the_rate_it_is_set_for(monkeypatch, fs, n, seeds):
    """imd2-2: the gate's model of noise alone, checked directly: a clean SMPTE pair in white noise, one block and
    channel (family 1), shows a noise-made product in IMD_FALSE of blocks. With the floor's scatter taken as lognormal it
    let 1.95 % through for 1 % with the low tone 20 bins wide (96 kHz on 32k), and 2 to 2.5 times the rate asked at
    the 0.1 % a measurement it is now set for. Products with more than 32 clean bins beside them keep the 32-bin gate
    (imd-02-b5-1), so where most have 63 (48 kHz on 65k) the gate lets through less than asked, not more."""
    f1n, f2n, ratio = I.STANDARDS["SMPTE"]
    f1, f2 = signals.bin_centred(f1n, fs, n), signals.bin_centred(f2n, fs, n)
    t = np.arange(n) / fs
    a1, a2 = I.amplitudes(-6.0, ratio)
    clean = a1 * np.sin(2 * np.pi * f1 * t) + a2 * np.sin(2 * np.pi * f2 * t)
    noise = [1e-6 * np.random.default_rng(1000 + k).standard_normal(n) for k in range(seeds)]
    for rate in (0.05, 0.01):
        monkeypatch.setattr(I, "IMD_FALSE", rate)
        hits = sum(I.analyse_block(clean + w, fs, "SMPTE", f1, f2, "Sidebands", None, "one", None, "volts")["imd"] is not None
                   for w in noise)
        lo, hi = _wilson(hits, seeds)
        assert lo <= rate and hi >= rate / 4, (fs, n, rate, hits)       # no more often than asked, nor far less


def test_the_products_gate_holds_across_the_whole_measurement():
    """imd2-2: the gate is set for IMD_FALSE (0.1 %) a measurement, every product, channel and step counted: it rises
    with the tests made and with fewer clean bins beside a product, and a sweep's steps are gated harder than one run."""
    assert I.IMD_FALSE <= 0.001
    assert I.seen_gate(24 * 42) > I.seen_gate(24 * 2) > I.seen_gate(24)
    assert I.seen_gate(24, noise_bins=8) > I.seen_gate(24, noise_bins=16) > I.seen_gate(24, noise_bins=32)
    one, _ = run(qa_with(seed=3), std="SMPTE", level=-6.0, fft=32768)
    swept, _ = run(qa_with(seed=3), std="SMPTE", mode="Sweep", step=2.0, fft=32768, **{"from": -40.0, "to": 0.0})
    assert len(swept["steps"]) == 21
    assert swept["channels"]["L"]["seenDb"] > one["channels"]["L"]["seenDb"] + 1.0
    for r in (one, swept):                                     # the largest gate used, and each product's own
        for st in r["steps"]:
            gates = [p["seenDb"] for p in st["L"]["products"]]
            assert all(g is not None for g in gates) and st["L"]["seenDb"] == max(gates)


def test_more_clean_bins_than_32_never_lower_the_products_gate():
    """imd-02-b5-1: at 48 kHz on 65k _read widens its window to 63 clean bins for most of SMPTE's products, and the
    gate the median model gave them (8.2 dB a block, where 32 bins give 9.9) let noise through 1.3 to 2.6 times as
    often as asked: SMPTE showed a noise-made figure in 0.18 % of clean blocks for 0.1 %."""
    for n_tests in (1, 24, 48, 24 * 42):
        g32 = I.seen_gate(n_tests, noise_bins=32)
        assert I.seen_gate(n_tests, noise_bins=63) == g32 and I.seen_gate(n_tests, noise_bins=128) == g32
        assert I.seen_gate(n_tests, noise_bins=16) > g32


@pytest.mark.parametrize("bins", [32, 64, 128])
def test_the_products_gate_on_noise_read_from_many_clean_bins(bins):
    """imd-02-b5-1: pure Blackman-Harris noise read as _read reads it (the largest of three bins, its lobe less the
    median of `bins` clean bins beside it): the gate lets noise through no more often than asked, whatever the count
    (with the median model taken at the count, 1.3 times at 64 bins and up to 2.6 at 128)."""
    n, fs, spectra = 65536, 48000, 1000
    lobe, h = M._LOBE[I.WINDOW], bins // 2
    ks = np.arange(400, n // 2 - 400, 60)
    for n_tests in (1, 8):
        gate, hits = I.seen_gate(n_tests, 1, I.WINDOW, bins), 0
        rng = np.random.default_rng(700 + n_tests)
        for _ in range(spectra):
            sp = M.spectrum(rng.standard_normal(n), fs, I.WINDOW)
            k = ks - 1 + np.argmax(np.stack([sp.amp[ks - 1], sp.amp[ks], sp.amp[ks + 1]]), axis=0)
            raw = sum(sp.pwr[k + d] for d in range(-lobe, lobe + 1))
            idx = np.concatenate([np.stack([k - lobe - 1 - j for j in range(1, h + 1)]),
                                  np.stack([k + lobe + 1 + j for j in range(1, h + 1)])])
            noise = (2 * lobe + 1) * np.median(sp.pwr[idx], axis=0) / M._median_factor(1)
            hits += int(np.sum(np.maximum(raw - noise, 0) > gate * noise))
        lo, _ = _wilson(hits, spectra * len(ks))
        assert lo <= I.IMD_FALSE / n_tests, (bins, n_tests, hits)


def test_a_clean_loopback_shows_no_noise_made_imd_figure():
    """imd2-2: on the simulated analyzer's clean loopback (no distortion at all), SMPTE runs and default level sweeps
    showed a noise-made IMD figure in 2 to 3 % of single runs and a third to a half of sweeps (-40 to 0 dBV in 2 dB)."""
    def qa_with(seed):
        qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed), relock_s=0, settle_s=0.0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        return qa
    shown = 0
    for seed in range(1, 101):
        r, _ = run(qa_with(seed), std="SMPTE", level=-6.0, fft=32768)
        shown += any(r["channels"][c]["imd"] is not None for c in "LR")
    assert shown <= 1, shown                                   # 0.1 % a run: 1 of 100 at the most
    for seed in range(1, 13):
        r, _ = run(qa_with(seed), std="SMPTE", mode="Sweep", step=2.0, fft=32768, **{"from": -40.0, "to": 0.0})
        assert all(r["channels"][c]["worst"] is None for c in "LR"), (seed, r["summary"])


def test_the_imd_bound_is_the_detection_threshold_summed_as_the_reading_is():
    """A36: '<' showed the plain noise sum, 4.8 to 7.8 dB under what could hide there; an unseen partner was dropped."""
    fs, n = 48000, 65536
    from qa403 import signals
    f1, f2 = signals.bin_centred(60.0, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    rng = np.random.default_rng(3)
    x = 0.8 * np.sin(2 * np.pi * f1 * t) + 0.2 * np.sin(2 * np.pi * f2 * t) + 2e-6 * rng.standard_normal(n)
    v = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "volts")
    p = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "powers")
    assert v["imd"] is None and p["imd"] is None
    # each product's own gate (C5, imd2-2: from the tests the measurement makes and the clean bins beside it) times its
    # floor: the products' thresholds, net powers against the high tone
    thr = {}
    for q in v["products"]:
        g = 10 ** (q["seenDb"] / 10) - 1
        assert g >= I.SEEN and q["seenDb"] <= v["seenDb"]
        thr.setdefault(q["order"], []).append(g * 10 ** (q["floorDbc"] / 10))
    volts = sum(sum(math.sqrt(a) for a in lst) ** 2 for lst in thr.values())                  # pairs as voltages, orders as powers
    powers = sum(a for lst in thr.values() for a in lst)
    assert v["bound"] == pytest.approx(10 * math.log10(volts), abs=0.3)
    assert p["bound"] == pytest.approx(10 * math.log10(powers), abs=0.3)                       # powers: each gate once
    # one sideband of a pair seen, the other just under the gate: the pair's voltage sum keeps the partner's net power
    y = x + 0.2 * 2 * 10 ** (-60 / 20) * 0.5 * (np.cos(2 * np.pi * (f2 - f1) * t) * 1.0 + np.cos(2 * np.pi * (f2 + f1) * t) * 0.0)
    one = I.analyse_block(y, fs, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "volts")
    assert one["d2"] is not None and one["d2"] >= -60 - 0.3 - 6.1                            # the lone sideband, 6 dB under a pair, plus the partner's net


def test_the_bound_reaches_the_channel_summary():
    clean = qa_with()
    r, _ = run(clean, std="SMPTE", level=-6.0, maxOrder="4 pairs (orders 2–5)")      # the four pairs: with the standard's 12 a noise-made product shows now and then
    for c in "LR":
        assert r["channels"][c]["bound"] is not None and r["channels"][c]["bound"] > r["channels"][c]["floor"]


def test_the_npr_floor_and_notches_a93_a94():
    """A93: NPR's floor line against the density beside each notch; A94: mains multiples left out of a notch."""
    fs, n = 48000, 65536
    plan = I.periodic_plan("NPR", fs, n)
    unit, rms = I.periodic_wave("NPR", plan, n)
    rng = np.random.default_rng(9)
    white = 1e-5 * rng.standard_normal(n)
    clean = I.analyse_periodic(unit + white, fs, "NPR", plan, rms, 0.0, 50.0)
    t = np.arange(n) / fs
    fhum = round(1000.0 / (fs / n)) * fs / n                                     # the hum line on a bin (as the plan's tones are)
    hum = 3e-4 * np.sin(2 * np.pi * fhum * t)                                   # 20 x 50 Hz: a hum line in the 1 kHz notch
    hummed = I.analyse_periodic(unit + white + hum, fs, "NPR", plan, rms, 0.0, 50.0)
    k1 = [r["hz"] for r in clean["notches"]].index(1000.0)
    assert abs(hummed["notches"][k1]["npr"] - clean["notches"][k1]["npr"]) < 1.5                  # the hum doesn't lower NPR
    # a line on a bin stays in its own bin: left out with the bins round the multiple, or fitted and taken out
    assert hummed["notches"][k1]["nprAtLeast"] or hummed["notches"][k1]["humDbv"] == pytest.approx(20 * math.log10(3e-4 / math.sqrt(2)), abs=0.1)
    no_mains = I.analyse_periodic(unit + white + hum, fs, "NPR", plan, rms, 0.0, None)
    assert no_mains["notches"][k1]["npr"] < clean["notches"][k1]["npr"] - 10                        # it did, unmasked
    assert hummed["notches"][k1]["humIn"] and not clean["notches"][k1]["humIn"]
    # with no line, the notch is read as it was: the bins within 4 of a multiple left out
    for (fc, a, b), row in zip(plan["notches"], clean["notches"]):
        hz = fs / n
        p = np.abs(np.fft.rfft(unit + white - (unit + white).mean()) / (n / 2)) ** 2 / 2
        keep = [k for k in range(a, b + 1) if not (abs(k * hz - round(k * hz / 50.0) * 50.0) <= I.NPR_MAINS_BINS * hz and round(k * hz / 50.0) >= 1)]
        assert row["mainsBinsOut"] == b - a + 1 - len(keep) and row["bins"] == len(keep) and row["humDbv"] is None
        assert row["npr"] == pytest.approx(10 * math.log10(row["densBeside"] / float(p[keep].mean())), abs=0.01)
    # the floor line per notch, against the density played beside it
    fl = I.npr_floor_db(white, fs, plan, clean["notches"])
    assert fl is not None and fl == pytest.approx(-min(r["npr"] for r in clean["notches"]), abs=3.0)      # the worst notch, as IMD = -NPR
    # A93 'rms' reference: the floor line against both tones' RMS sum
    s = ST.defaults()
    qa = qa_with()
    r, _ = run(qa, std="CCIF", level=-6.0, mode="Sweep", **{"from": -20.0, "to": -10.0, "step": 5.0, "floor": "On"})
    st = r["steps"][-1]["L"]
    assert st["floorOff"] is not None and st["floor"] is not None and abs(st["floorOff"] - st["floor"]) < 6.0


def test_nothing_above_the_noise_states_the_bound_the_tile_does_in_plain_figures():
    """L-F2: the summary quoted the noise in the products' lobes (about 10 dB lower) as its bound, as 6e-05 %; the tile
    and the readings give the bound."""
    from app import words as W
    r, _ = run(qa_with(), std="SMPTE", level=-6.0)
    for c in "LR":
        ch = r["channels"][c]
        if ch["imd"] is None:
            assert f"(< {W.pct_of_db(ch['bound'])})" in r["summary"] and ch["bound"] > ch["floor"]
    assert "below the noise" in r["summary"] and not re.search(r"\de-\d", r["summary"])


def test_each_order_under_the_noise_carries_its_own_bound_and_the_readings_say_less_than_it():
    """F8: an order with nothing of it seen is under a bound of its own (its products' detection thresholds, summed as the
    reading is), so the window and the readings show one "<" per order, never a bare dash."""
    fs, n = 48000, 65536
    from qa403 import signals
    f1, f2 = signals.bin_centred(60.0, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    x = 0.8 * np.sin(2 * np.pi * f1 * t) + 0.2 * np.sin(2 * np.pi * f2 * t) + 2e-6 * np.random.default_rng(3).standard_normal(n)
    for summing in ("volts", "powers"):
        v = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", 5, "one", None, summing)
        assert sorted(v["orderBounds"], key=int) == sorted(v["orders"], key=int) == ["2", "3", "4", "5"]
        b = [10 ** (v["orderBounds"][o] / 10) for o in v["orderBounds"]]
        assert 10 * math.log10(sum(b)) == pytest.approx(v["bound"], abs=0.05)          # the orders' bounds add up to the IMD's
        assert all(-140 < v["orderBounds"][o] < v["bound"] for o in v["orderBounds"])
    r, _ = run(qa_with(), std="SMPTE", level=-6.0, maxOrder="4 pairs (orders 2–5)")
    ch = r["channels"]["L"]
    assert set(ch["orderBounds"]) == set(ch["orders"]) == {"2", "3", "4", "5"}
    by = {row[0]: row[1:] for row in readings_rows("imd", r)}
    for o in ("2", "3", "4", "5"):
        for k, c in enumerate("LR"):
            cell = by["d" + o][k]
            if r["channels"][c]["orders"][o] is None:                               # below the noise: "<" its own bound
                # (0.52.0) rounded up, as Three-tone's totals print theirs: never under the bound itself
                assert cell == "< " + f"{math.ceil(r['channels'][c]['orderBounds'][o] * 10 - 1e-9) / 10:.1f} dB", (o, cell)
            else:
                assert cell.endswith(" dB") and not cell.startswith("<")
    for k, c in enumerate("LR"):
        if r["channels"][c]["imd"] is None:
            assert by["IMD"][k] == "< " + f"{math.ceil(r['channels'][c]['bound'] * 10 - 1e-9) / 10:.1f} dB"
    assert not any(cell == "—" for row in readings_rows("imd", r) for cell in row[1:] if row[0] in ("IMD", "d2", "d3", "d4", "d5"))


@pytest.mark.parametrize("low", [60.0, 50.0])
def test_smpte_s_thirteen_orders_read_right_with_the_low_tone_ten_bins_wide(low):
    # 192 kHz on 32k: sidebands 9-10 bins apart. Masked only to order 9, the noise beside a product was read on the
    # sidebands of order 10 and up, and products 60 dB over the true floor read 'below the noise'
    from qa403 import signals
    fs, n = 192000, 32768
    f1, f2 = signals.bin_centred(low, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    w1 = 2 * np.pi * f1 * t
    env = 1 + sum(1e-3 * np.cos(k * w1 + 0.3 * k) for k in range(1, 20))      # every order's AM 60 dB down, to order 20
    x = 0.8 * np.sin(w1) + 0.2 * env * np.sin(2 * np.pi * f2 * t) + 1e-8 * np.random.default_rng(2).standard_normal(n)
    mo = I.standard_max_order("SMPTE", "Sidebands", f1)
    r = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", mo, "one", None, "volts")
    assert r["imd"] == pytest.approx(10 * math.log10((mo - 1) * 1e-6), abs=0.05)
    assert all(v == pytest.approx(-60.0, abs=0.1) for v in r["orders"].values())
    assert r["floor"] < -140


@pytest.mark.parametrize("low", [60.0, 50.0])
@pytest.mark.parametrize("mo", [2, 3, 5, 9])
def test_fewer_orders_read_than_the_device_makes_still_read_right_with_the_low_tone_ten_bins_wide(low, mo):
    # the mask followed the orders read (read + 7): reading to the 2nd, 3rd or 5th order of a device with sidebands to
    # order 20, the noise window found the unmasked sidebands past them and every order read 'below the noise'
    from qa403 import signals
    fs, n = 192000, 32768
    f1, f2 = signals.bin_centred(low, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    w1 = 2 * np.pi * f1 * t
    env = 1 + sum(1e-3 * np.cos(k * w1 + 0.3 * k) for k in range(1, 20))
    x = 0.8 * np.sin(w1) + 0.2 * env * np.sin(2 * np.pi * f2 * t) + 1e-8 * np.random.default_rng(2).standard_normal(n)
    r = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", mo, "one", None, "volts")
    assert r["imd"] == pytest.approx(10 * math.log10((mo - 1) * 1e-6), abs=0.05)
    assert all(v == pytest.approx(-60.0, abs=0.1) for v in r["orders"].values())
    assert r["floor"] < -140


def test_a_clipping_device_s_weak_order_reads_at_32k_as_at_131k_with_the_low_tone_ten_bins_wide():
    # asymmetric clipping: sidebands of every order. At 192 kHz on 32k the noise window went past the masked orders
    # (to 20) onto the device's own sidebands: the floor read 20 dB high and order 9 (-65.9 dB) 'below the noise'
    from qa403 import signals
    fs = 192000
    got = {}
    for n in (32768, 131072):
        f1, f2 = signals.bin_centred(60.0, fs, n), signals.bin_centred(7000.0, fs, n)
        t = np.arange(n) / fs
        s = 0.8 * np.sin(2 * np.pi * f1 * t) + 0.2 * np.sin(2 * np.pi * f2 * t)
        x = s + 0.05 * s ** 2 - 0.8 * np.clip(s - 0.85, 0, None) + 1e-7 * np.random.default_rng(3).standard_normal(n)
        got[n] = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", 13, "one", None, "volts")
    a, b = got[32768], got[131072]
    assert all(v is not None for v in a["orders"].values())
    assert all(a["orders"][o] == pytest.approx(b["orders"][o], abs=0.5) for o in b["orders"])
    assert a["floor"] < b["floor"] + 8                     # 4 x the bin width: 6 dB more noise in each lobe, no more


def test_a_sweep_s_worst_is_under_its_quietest_unseen_step_s_bound_not_the_last_step_s():
    from app import words as W
    sweep = dict(std="SMPTE", mode="Sweep", maxOrder="4 pairs (orders 2–5)", step=10.0, fft=32768, floor="Off")
    sweep["from"], sweep["to"] = -50.0, -10.0
    r, _ = run(qa_with(), **sweep)
    ch = r["channels"]["L"]
    bounds = [st["L"]["bound"] for st in r["steps"]]
    assert ch["worst"] is None and ch["unseenBound"] == max(bounds) and max(bounds) > bounds[-1] + 30
    assert f"below the noise (< {W.pct_of_db(max(bounds))})" in r["summary"]
    assert f"(< {W.pct_of_db(bounds[-1])})" not in r["summary"]
    r, _ = run(qa_with(distortion=(3e-5, 0.0)), **sweep)     # seen only at the loudest step
    ch = r["channels"]["L"]
    assert ch["worst"] is not None and ch["unseenBound"] > ch["worst"]
    assert ch["worstMax"] >= ch["unseenBound"]
    assert f"{W.pct_of_db(ch['worst'])} (< {W.pct_of_db(ch['worstMax'])} with what is under the noise)" in r["summary"]


def test_sidebands_on_a_multiple_of_the_mains_are_warned_of_not_only_a_low_tone_on_the_mains():
    def warns(mains, **g):
        s = ST.defaults()
        s["imd"].update(dict(fft=65536, maxOrder="Standard"), **g)
        s["noise"]["mains"] = mains
        r = I.analyse(I.acquire(E.Ctx(qa_with(), s)), s)
        return [ch["text"] for ch in r["checks"] if "mains" in ch["text"]]
    w = warns(50.0)                                   # 60 Hz on 50 Hz mains: 300 and 600 Hz are multiples of both
    assert len(w) == 1 and "Orders 6 and 11 of the sidebands (300.3, 600.6 Hz from the high tone)" in w[0]
    w = warns(60.0, lowTone="Off the mains")          # 49.8 Hz on 60 Hz mains: 12 x 49.8 lies 2.4 Hz from 600
    assert len(w) == 1 and "Orders 7 and 13" in w[0]
    w = warns(60.0)                                   # the low tone on the mains: the warning there was, alone
    assert len(w) == 1 and "sits on the mains frequency" in w[0]
    assert warns(60.0, std="DIN") == []


@pytest.mark.parametrize("std", ["Multitone", "NPR"])
@pytest.mark.parametrize("mains", [50.0, 60.0])
def test_multitone_and_npr_have_no_sidebands_to_warn_of_on_the_mains(std, mains):
    # read from gap bins and notches, they have no sidebands, orders or high tone: the check spoke of 'Order 4 of the
    # sidebands (60.0 Hz from the high tone)', (order - 1) x 20 Hz, on every default run on 60 Hz mains
    for rate, fft in ((48000, 65536), (192000, 32768)):
        s = ST.defaults()
        s["imd"].update(dict(std=std, fft=fft))
        s["noise"]["mains"] = mains
        qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}), sample_rate=rate, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
        assert not [ch["text"] for ch in r["checks"] if "sidebands" in ch["text"] or "high tone" in ch["text"]]


def test_a_multitone_s_and_dim_s_level_is_the_output_s_peak_through_a_device_that_isn_t_flat():
    from qa403 import signals
    def allpass(x, fs):                                # one pole at 1 kHz: the level unchanged, the phases moved
        f = np.fft.rfftfreq(len(x), 1 / fs)
        return np.fft.irfft(np.fft.rfft(x) * (1 - 1j * f / 1000) / (1 + 1j * f / 1000), len(x))
    fs, n = 48000, 65536
    plan = I.periodic_plan("Multitone", fs, n)
    unit, rms = I.periodic_wave("Multitone", plan, n)
    crest = 20 * math.log10(1.0 / float(np.sqrt(np.mean(unit ** 2))))
    y = allpass(unit * math.sqrt(2) * 10 ** (-10.0 / 20), fs)
    r = I.analyse_periodic(y, fs, "Multitone", plan, rms * math.sqrt(2) * 10 ** (-10.0 / 20), crest)
    truth = 20 * math.log10(signals.true_peak_of(y) / math.sqrt(2))
    assert truth > -9.5 and r["level"] == pytest.approx(truth, abs=0.02)        # it read -10.00 before, as played
    fs = 96000
    f1, f2, _ = I.tones("DIM30", fs, n)
    unit, peak_db = I.dim_unit(fs, n, f1, f2, 30000.0)
    y = allpass(0.5 * unit, fs) + 1e-7 * np.random.default_rng(5).standard_normal(n)
    r = I.analyse_block(y, fs, "DIM30", f1, f2, "DIM", 3, "one", peak_db)
    truth = 20 * math.log10(signals.true_peak_of(y) / math.sqrt(2))
    assert abs(truth - 20 * math.log10(0.5 / math.sqrt(2))) > 0.3 and r["level"] == pytest.approx(truth, abs=0.05)


def test_a_multitone_on_coarse_bins_names_the_band_it_played():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, sample_rate=192000, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    r, s = run(qa, std="Multitone", fft=32768, level=-10.0, mtExtra="Off")
    hz = 192000 / 32768
    plan = I.periodic_plan("Multitone", 192000, 32768)
    assert r["f1"] == pytest.approx(plan["bins"][0] * hz, abs=0.01) and r["f1"] > 35 and r["f2"] == pytest.approx(plan["bins"][-1] * hz, abs=0.01)
    warn = [c["text"] for c in r["checks"] if "bins are" in c["text"]]
    assert warn and "23.4 Hz apart at the least" in warn[0] and "starts at 35.2 Hz" in warn[0]
    assert 10.0 < r["crestDb"] < 14.0


def test_multitone_crosstalk_worst_bound_holds_where_a_few_tones_lead():
    """channels-r1-1: a capacitive leak (rising with frequency, so a few top tones lead) about 24 dB over the noise read
    '< -109.3 dB at 12.6 kHz' where the leak there was -108.4 dB: the largest noisy reading was said as a bound, but noise
    pulls a reading down as often as up, and where a few tones lead nothing stands over the leading one. The bound now
    leaves room for one bin's noise either way, so the truth never breaks it; a leak well clear still reads as a figure."""
    from app import imd as IM
    fs, n = 48000, 65536
    ks = np.unique(np.round(np.geomspace(20.0, 20000.0, 31) * n / fs).astype(int))
    t = np.arange(n)
    ph = 0.7 * ks
    drive = sum(0.1 * np.sin(2 * np.pi * k * t / n + p) for k, p in zip(ks, ph))
    tone_p = 0.1 ** 2 / 2
    hz = ks * fs / n
    misses = []
    for leak_1k, nz_db in ((-126.0, -132.5), (-100.0, -150.0)):
        # the leak at each tone: a central difference's response, -126 dB at 1 kHz, about -108 dB at its peak
        g = 10 ** (leak_1k / 20) * np.sin(2 * np.pi * hz / fs) * fs / (2 * np.pi * 1000.0)
        truth = 20 * np.log10(g)
        nz = 10 ** (nz_db / 10) * tone_p
        for seed in range(30):
            rng = np.random.default_rng(seed)
            vic = sum(gk * 0.1 * np.sin(2 * np.pi * k * t / n + p) for gk, k, p in zip(g, ks, ph)) + rng.normal(0.0, math.sqrt(nz * n / 2), n)
            arr = lambda x: x.astype(np.float32)[None, :]                    # noqa: E731
            raw = E.Raw("imd", fs, {"L": arr(drive), "R": arr(vic), "xLL": drive.astype(np.float32), "xLR": vic.astype(np.float32),
                                    "xRR": drive.astype(np.float32), "xRL": vic.astype(np.float32)}, {})
            w = IM.multitone_extras(raw, {"bins": ks}, "LR")["crosstalk"]["LR"]["worst"]
            if leak_1k < -110:
                if not (w["bound"] and w["db"] >= truth.max()):
                    misses.append((seed, w, round(float(truth.max()), 2)))
            else:                                                            # 50 dB clear: the leak itself, as a figure
                assert not w["bound"] and w["db"] == pytest.approx(truth.max(), abs=0.1)
    assert not misses, misses


def test_multitone_crosstalk_near_the_noise_is_a_bound_and_the_floor_carries_the_threshold():
    """channels-6: a flat leak only a few dB over the listening input's noise read 'worst' 6 to 8 dB over the leak (one
    bin's noise added to it, the largest of 31 taken); and the bound where nothing counted was the plain floor, 9 dB
    under what an uncounted tone could hold. Now each reading has the noise taken off, a worst near the noise is a bound
    no less than the leak, a worst well clear reads the leak, and the bound carries the threshold."""
    from app import imd as IM
    fs, n = 48000, 65536
    ks = np.unique(np.round(np.geomspace(20.0, 20000.0, 31) * n / fs).astype(int))
    t = np.arange(n)
    drive = sum(0.1 * np.sin(2 * np.pi * k * t / n + 0.7 * k) for k in ks)
    tone_p = 0.1 ** 2 / 2                                                    # each tone's power in the driven channel
    for seed in range(4):
        rng = np.random.default_rng(seed)
        for over_db, leak_db in ((2.0, -120.0), (40.0, -90.0), (None, -300.0)):
            nz = 10 ** (leak_db / 10) * tone_p / 10 ** ((over_db or 0.0) / 10) if over_db is not None else 10 ** (-130 / 10) * tone_p
            sigma = math.sqrt(nz * n / 2)                                    # per-bin noise power nz
            vic = 10 ** (leak_db / 20) * drive + rng.normal(0.0, sigma, n)
            arr = lambda x: x.astype(np.float32)[None, :]                    # noqa: E731
            raw = E.Raw("imd", fs, {"L": arr(drive), "R": arr(vic), "xLL": drive.astype(np.float32), "xLR": vic.astype(np.float32),
                                    "xRR": drive.astype(np.float32), "xRL": vic.astype(np.float32)}, {})
            x = IM.multitone_extras(raw, {"bins": ks}, "LR")["crosstalk"]["LR"]
            w = x["worst"]
            if over_db is None:
                # nothing leaks: under the bound, which leaves room for one bin's noise (10 times its power) on the bin
                assert w is None and max(x["floor"]) + 10.0 - 0.05 <= x["floorWorst"] <= max(x["floor"]) + 16.0
            elif over_db < 10:                                               # near the noise: never a figure over the leak
                assert w is None or (w["bound"] and w["db"] >= leak_db)
            else:                                                            # well clear: the leak itself
                assert not w["bound"] and w["db"] == pytest.approx(leak_db, abs=0.5)


def _xtalk_crafted(tones):
    """A multitone's crosstalk blocks built bin by bin: the driven channel's 31 tones at 0.1 V, the listening channel's
    noise of a set power per bin (every bin round a tone the same size, random phase) and, at chosen tones, a leak and
    the noise in the tone's own bin at a set size and sign. tones: {index: (leak dB, noise dB, own-bin noise as a multiple
    of the noise's amplitude, +1 with the leak or -1 against it)}, dB against the driven tone; every other tone has no
    leak and noise 140 dB under it. Returns the readings and each tone's frequency."""
    from app import imd as IM
    fs, n = 48000, 65536
    ks = np.unique(np.round(np.geomspace(20.0, 20000.0, 31) * n / fs).astype(int))
    rng = np.random.default_rng(0)
    D = np.zeros(n // 2 + 1, complex)
    D[ks] = 0.1 * (n / 2) * np.exp(1j * 0.7 * ks)
    a = lambda db: 0.1 * (n / 2) * 10 ** (db / 20)                         # noqa: E731
    V = a(-140.0) * np.exp(2j * np.pi * rng.random(n // 2 + 1))
    V[0] = V[-1] = 0.0
    for i, (leak, noise, own, sign) in tones.items():
        k = ks[i]
        V[k - 12:k + 13] = a(noise) * np.exp(2j * np.pi * rng.random(25))
        V[k] = (a(leak) + sign * own * a(noise)) * np.exp(1j * 0.7 * k)
    drive, vic = np.fft.irfft(D, n), np.fft.irfft(V, n)
    raw = E.Raw("imd", fs, {"L": drive[None, :], "R": vic[None, :], "xLL": drive, "xLR": vic, "xRR": drive, "xRL": vic}, {})
    return IM.multitone_extras(raw, {"bins": ks}, "LR")["crosstalk"]["LR"], ks * fs / n


def test_multitone_crosstalk_bound_holds_at_an_uncounted_tone_and_names_the_tone_that_sets_it():
    """channels-r2-1 and r2-2: a leak 11 dB over the noise at 6.32 kHz with that bin's noise against it read under the
    9 dB threshold, so the tone went uncounted and its bound was the threshold alone, 2 dB under its leak; a tone at
    5.02 kHz in quieter noise, its noise with its leak, set a margin bound over that and named 5.02 kHz, where the leak
    was 17 dB less. Now an uncounted tone's bound leaves room for one bin's noise as a counted one's does: the worst is
    no less than the leak at any tone, and the tone it names is the one whose bound sets it."""
    i5, i6 = 24, 25                                                          # 5.02 kHz and 6.32 kHz
    # 5.02 kHz's own bin 4 times the noise's amplitude (16 times its power): over the crosstalk gate, about 14 times
    x, hz = _xtalk_crafted({i6: (-110.0, -121.0, 2.0, -1), i5: (-127.0, -127.0, 3.0, +1)})
    assert hz[i5] == pytest.approx(5022.9, abs=1) and hz[i6] == pytest.approx(6323.7, abs=1)
    assert x["db"][i6] is None and x["db"][i5] is not None                   # 6.32 kHz uncounted, 5.02 kHz counted near the noise
    w = x["worst"]
    assert w["bound"] and w["db"] >= -110.0 and w["hz"] == pytest.approx(hz[i6], abs=1)
    assert x["bound"][i6] >= -110.0                                          # the tone's own bound holds its leak
    assert all(b is None or b >= f + 10.0 - 0.05 for b, f in zip(x["bound"], x["floor"]))
    row = [r for r in readings_rows("imd", {"std": "Multitone", "mode": "Single", "crosstalk": {"LR": x, "RL": x}, "channels": {}})
           if r[0].startswith("Crosstalk at the tones")][0]
    assert row[1] == f"< {w['db']:.1f} dB, a bound set at 6.32 kHz: too near the noise to read closer"
    # nothing counted: the bound below the noise holds the uncounted tone's leak too, and is printed rounded up
    x, hz = _xtalk_crafted({i6: (-110.0, -121.0, 2.0, -1)})
    assert x["worst"] is None and x["floorWorst"] >= -110.0
    row = [r for r in readings_rows("imd", {"std": "Multitone", "mode": "Single", "crosstalk": {"LR": x, "RL": x}, "channels": {}})
           if r[0].startswith("Crosstalk at the tones")][0]
    assert row[1] == f"< {math.ceil(x['floorWorst']):.0f} dB, below noise floor"


# -- products read apart: CLEAR_BINS bins of the FFT used from a tone, a harmonic or another product -----------------------
def qa_at(rate, seed=1, **kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed, **kw)
    qa = QA403(fake, sample_rate=rate, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def test_a_pair_whose_low_tone_is_under_nine_bins_is_refused_and_one_clear_of_it_reads_clean():
    """imd2-1: 20 Hz + 7 kHz read by sidebands at 96 kHz on 32k puts the low tone 7 bins wide: the first sidebands sat
    inside the high tone's lobe and a clean loopback read 1.15 % to 15 %. Refused, naming the FFT that separates them;
    at 65536 points (14 bins) the clean loopback reads nothing."""
    pair = dict(std="Custom", f1=20.0, f2=7000.0, ratio=4.0, kind="Sidebands", level=-6.0)
    with pytest.raises(E.MeasureError) as e:
        run(qa_at(96000), fft=32768, **pair)
    assert "7 FFT bins" in str(e.value) and "65536" in str(e.value) and "9 bins" in str(e.value), str(e.value)
    assert str(e.value).endswith("Choose an FFT of 65536 points or more, or a lower rate."), str(e.value)
    with pytest.raises(E.MeasureError) as e:          # at 48 kHz, the lowest rate, no lower rate is offered
        run(qa_at(48000), fft=32768, **dict(pair, f1=10.0, f2=1000.0))
    assert "7 FFT bins" in str(e.value) and str(e.value).endswith("Choose an FFT of 65536 points or more."), str(e.value)
    for seed in (1, 2, 3, 4):
        r, _ = run(qa_at(96000, seed=seed), fft=65536, **pair)
        assert r["channels"]["L"]["imd"] is None and r["channels"]["R"]["imd"] is None, (seed, r["summary"])


def test_a_clean_pair_nine_bins_apart_reads_nothing_and_eight_bins_lists_no_product():
    """The rule's edge: with the low tone 9 bins wide a clean pair reads below the noise (in 19 of 20 runs at least, the
    gate's 1 % false-reading rate); at 8 bins the sidebands can't be read apart (a clean pair read -39 dB there), so none
    is listed."""
    fs, n = 48000, 32768
    hz = fs / n
    f2 = signals.bin_centred(7000.0, fs, n)
    a1, a2 = I.amplitudes(-6.0, 4.0)
    t = np.arange(n) / fs
    clean = 0
    for seed in range(20):
        noise = 1e-6 * np.random.default_rng(seed).standard_normal(n)
        x = a1 * np.sin(2 * np.pi * 9 * hz * t) + a2 * np.sin(2 * np.pi * f2 * t) + noise
        clean += I.analyse_block(x, fs, "Custom", 9 * hz, f2, "Sidebands", 5, "one")["imd"] is None
    assert clean >= 19, clean
    assert len(I.products("Custom", 9 * hz, f2, fs, "Sidebands", 5, n=n)) == 8
    assert I.products("Custom", 8 * hz, f2, fs, "Sidebands", 5, n=n) == []
    x = a1 * np.sin(2 * np.pi * 8 * hz * t) + a2 * np.sin(2 * np.pi * f2 * t) + 1e-6 * np.random.default_rng(1).standard_normal(n)
    assert I.analyse_block(x, fs, "Custom", 8 * hz, f2, "Sidebands", 5, "one")["imd"] is None


def test_a_difference_product_below_zero_is_read_at_its_positive_frequency():
    """imd2-11: 600 Hz + 1.7 kHz (the headphone recipe's pair): 2 f1 - f2 is a line at 500 Hz. It was left out as a
    negative frequency and d3 read 6 dB low (-83.5 dB, not -77.5 dB, through a cube law)."""
    a3, level = 1e-3, -6.0
    r, _ = run(qa_with(distortion=(0.0, a3)), std="Custom", f1=600.0, f2=1700.0, ratio=1.0, kind="Difference", level=level,
               ccifRef="Both, RMS")
    L = r["channels"]["L"]
    hzs = [p["hz"] for p in L["products"] if p["order"] == 3]
    assert len(hzs) == 2 and min(hzs) == pytest.approx(500.2, abs=1.0) and all(h > 0 for h in hzs), L["products"]
    A = math.sqrt(2) * 10 ** (level / 20) / 2
    truth = 20 * math.log10(2 * 0.75 * a3 * A ** 3 / (math.sqrt(2) * A))         # the two products as voltages, against both (RMS)
    assert truth == pytest.approx(-77.5, abs=0.1) and L["d3"] == pytest.approx(truth, abs=0.2), L["d3"]
    assert not [c for c in r["checks"] if c["text"].startswith("d3")]
    # the products' lines in the noise mask too: the 500 Hz line isn't read as the noise beside another product
    assert I.products("Custom", 600.0, 1700.0, 48000, "Difference", 3, n=65536)[1][1] == pytest.approx(500.0)


def test_a_pair_whose_products_of_two_orders_share_a_line_is_refused():
    """imd2-12: 10 + 15 kHz: f2 - f1 and 2 f1 - f2 are both 5 kHz, read as d2 and again as d3 (a square law read d3
    -72 dB and IMD 3 dB high). Likewise 4 + 6 kHz, and 8 + 10 kHz read to the 5th order (d4 and d5's lower product at
    4 kHz). Each is refused, naming the line and the orders."""
    for f1, f2, mo, line, names in ((10000.0, 15000.0, "Standard", "5 kHz", ("d2 (f2 − f1)", "d3's lower product (2 f1 − f2)")),
                                    (4000.0, 6000.0, "Standard", "2 kHz", ("d2 (f2 − f1)", "d3's lower product")),
                                    (8000.0, 10000.0, 5, "4 kHz", ("d4 ", "d5's lower product (3 f1 − 2 f2)"))):
        with pytest.raises(E.MeasureError) as e:
            run(qa_with(distortion=(1e-3, 0.0)), std="Custom", f1=f1, f2=f2, ratio=1.0, kind="Difference", level=-6.0, maxOrder=mo)
        msg = str(e.value)
        assert f"both fall at {line}" in msg and all(w in msg for w in names), msg
    assert "third order only" in msg                                   # 8 + 10 kHz: read up to the 3rd order
    # read again with more orders than it was measured with, a run of 8 + 10 kHz says d4 isn't read
    r, s = run(qa_with(distortion=(1e-3, 0.0)), std="Custom", f1=8000.0, f2=10000.0, ratio=1.0, kind="Difference", level=-6.0, maxOrder=3)
    acq = I.acquire(E.Ctx(qa_with(distortion=(1e-3, 0.0)), s))
    r5 = I.analyse(acq, ST.validate_patch(s, {"imd": {"maxOrder": 5}}))
    assert any(c["text"].startswith("d4 isn't read") and "d5's lower product" in c["text"] for c in r5["checks"]), r5["checks"]
    assert "4" not in r5["channels"]["L"]["orders"]


def test_an_order_read_from_one_product_says_so():
    """1 kHz + 2.5 kHz: 2 f2 - f1 is 4 kHz, the lower tone's 4th harmonic, and left out; d3 is its 500 Hz product alone,
    which nothing said. A check says d3 is read from one product and may read 6 dB low."""
    r, _ = run(qa_with(distortion=(0.0, 1e-3)), std="Custom", f1=1000.0, f2=2500.0, ratio=1.0, kind="Difference", level=-6.0)
    L = r["channels"]["L"]
    assert [p["name"] for p in L["products"]] == ["d2", "d3 low"]
    warn = [c["text"] for c in r["checks"] if c["text"].startswith("d3 ")]
    assert len(warn) == 1 and "one product alone (500 Hz)" in warn[0] and "4 kHz (2 f2 − f1)" in warn[0], warn
    assert "fourth harmonic" in warn[0] and "6.0 dB low" in warn[0], warn


def test_a_difference_tone_nine_to_seventeen_bins_up_is_read():
    """A pair 12 to 17 bins apart on a 32k FFT (5 kHz + 5041 Hz at 96 kHz) through a square and cube law: d2 lay under
    18 bins from 0 Hz and was left out with no word, IMD read 6.6 dB low (-77.5 dB, not -70.9) and d2's tile 'below the
    noise'. 0 Hz is held off by 9 bins, as a tone is, and d2 reads in full there."""
    fs, n = 96000, 32768
    for b in (9, 12, 14, 17):
        r, _ = run(qa_at(fs, distortion=(1e-3, 1e-3)), std="Custom", f1=5000.0, f2=5000.0 + b * fs / n, ratio=1.0,
                   kind="Difference", level=-6.0, fft=n)
        L = r["channels"]["L"]
        assert [p["name"] for p in L["products"]] == ["d2", "d3 low", "d3 high"], (b, L["products"])
        assert L["d2"] == pytest.approx(-72.0, abs=0.1) and L["imd"] == pytest.approx(-70.9, abs=0.1), (b, L["d2"], L["imd"])
    assert [p[0] for p in I.products("Custom", 5000.0, 5000.0 + 9 * fs / n, fs, "Difference", 3, n=n)][0] == "d2"


def test_an_order_with_a_product_out_of_the_band_says_so():
    """A product left out for lying near 0 Hz or above 0.45 fs was dropped with no word: 19 + 20 kHz read to the 5th
    order at 48 kHz has 3 f2 - 2 f1 at 22 kHz, past 21.6 kHz, and d5 was its 17 kHz product alone, 6 dB low where the
    two are equal; 1 kHz + 1995 Hz has 2 f1 - f2 at 5 Hz. A check names the product and where it lies."""
    r, _ = run(qa_with(distortion=(1e-3, 1e-3)), std="Custom", f1=19000.0, f2=20000.0, ratio=1.0, kind="Difference",
               level=-6.0, maxOrder=5)
    assert [p["name"] for p in r["channels"]["L"]["products"] if p["order"] == 5] == ["d5 low"]
    warn = [c["text"] for c in r["checks"] if c["text"].startswith("d5 ")]
    assert len(warn) == 1 and "one product alone (17 kHz)" in warn[0] and "22 kHz (3 f2 − 2 f1)" in warn[0], warn
    assert "above 21.6 kHz, the top of the band read" in warn[0] and "6.0 dB low" in warn[0], warn
    how = dict(I.spec("Custom", dict(ST.defaults()["imd"], std="Custom", kind="Difference")), kind="Difference", max_order=3)
    warn = [c["text"] for c in I.one_product_checks("Custom", 1000.0, 1995.0, 48000, 65536, how) if c["text"].startswith("d3 ")]
    assert len(warn) == 1 and "5 Hz (2 f1 − f2) lies under 6.23 Hz, too near 0 Hz to be read" in warn[0], warn


def _ccif_lines(a, b):
    return [b - a, abs(2 * a - b), 2 * b - a]


def test_ccif_against_frequency_keeps_no_point_whose_products_touch_a_tone_or_each_other():
    """With the page's defaults (1 to 20 kHz, ISO thirds) the 1 kHz point's 2 f1 - f2 folds to 7 bins from the 500 Hz
    tone, and at 2.5 kHz d2 and d3's lower product were 8 bins apart on 32k: each kept point is moved clear or left out."""
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "CCIF", "mode": "Frequency"}})
    for fs, n in ((48000, 32768), (48000, 65536)):
        how = I.spec("CCIF", s["imd"])
        f1, f2, _ = I.tones("CCIF", fs, n, s["imd"])
        pts = I.pairs_across(s["imd"], "CCIF", f1, f2, how, fs, n)
        assert len(pts) >= 8
        for _fc, a, b in pts:
            lines = [f for f in _ccif_lines(a, b) if f < 0.45 * fs]
            for i, f in enumerate(lines):
                assert min(abs(f - a), abs(f - b)) >= (I.CLEAR_BINS - 0.5) * fs / n, (n, a, b, f)
                assert all(abs(f - g) >= (I.CLEAR_BINS - 0.5) * fs / n for g in lines[i + 1:]), (n, a, b, lines)


def test_ccif_against_frequency_reads_the_same_d3_at_every_point_through_a_cube_law():
    """A law with no memory has the same d3 at every point: the 1 and 1.25 kHz points read 6 dB low before (their lower
    third-order product, below zero, left out). At 96 kHz, clear of the simulator's aliasing."""
    a3, level = 1e-3, -6.0
    r, _ = run(qa_at(96000, distortion=(0.0, a3)), std="CCIF", mode="Frequency", level=level, floor="Off")
    A = math.sqrt(2) * 10 ** (level / 20) / 2
    truth = 20 * math.log10(2 * 0.75 * a3 * A ** 3 / (math.sqrt(2) * A))
    d3 = [(st["f"], st["L"]["d3"]) for st in r["steps"]]
    assert len(d3) >= 8 and min(f for f, _ in d3) < 1300
    assert all(v is not None and v == pytest.approx(truth, abs=0.2) for _, v in d3), d3


def test_the_standards_and_the_recipes_pairs_are_not_refused():
    """The rule refuses only pairs of your own: SMPTE (either low tone), DIN, CCIF and DIM, and the headphone recipe's
    600 Hz + 1.7 kHz and 50 Hz + 7 kHz pairs, at every rate and FFT size offered."""
    import json
    from pathlib import Path
    recipe = json.loads((Path(__file__).resolve().parents[1] / "app" / "recipes" / "headphone-sbaf.json").read_text(encoding="utf-8"))
    pairs = []

    def walk(o):
        if isinstance(o, dict):
            g = o.get("imd")
            if isinstance(g, dict) and g.get("std") == "Custom":
                pairs.append({k: g[k] for k in ("std", "f1", "f2", "ratio", "kind")})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(recipe)
    assert len(pairs) == 4
    sets = pairs + [{"std": "SMPTE"}, {"std": "SMPTE", "lowTone": "Off the mains"}, {"std": "DIN"}, {"std": "CCIF"},
                    {"std": "DIM30"}, {"std": "DIM100"}]
    for fs in (48000, 96000, 192000):
        for n in (32768, 65536, 131072, 262144):
            for mains in (50.0, 60.0):
                for g in sets:
                    s = ST.validate_patch(ST.defaults(), {"imd": dict(g, fft=n), "noise": {"mains": mains}})
                    f1, f2, _ = I.tones(g["std"], fs, n, dict(s["imd"], _mains=mains))
                    how = I.spec(g["std"], s["imd"], f1=f1)
                    if g["std"] not in I.DIM:
                        I._refuse_unreadable_pair(g["std"], s["imd"], f1, f2, how, fs, n, mains)
                    assert I.product_clashes(g["std"], f1, f2, fs, n, how["kind"], how["max_order"]) == [] or g["std"] == "Custom", (g, fs, n)
                    assert I.products(g["std"], f1, f2, fs, how["kind"], how["max_order"], n=n), (g, fs, n)


def _sidebands_under_the_gate(under_db=2.0):
    """SMPTE to the standard's 13 orders on a signal whose 12 sideband pairs each stand `under_db` under the gate: the
    device's IMD is known (each pair's voltage sum, the orders as powers)."""
    fs, n = 48000, 65536
    f1, f2 = signals.bin_centred(60.0, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    w1 = 2 * np.pi * f1 * t
    a1, a2 = I.amplitudes(-6.0, 4.0)
    sigma = 1e-6
    mo = I.standard_max_order("SMPTE", "Sidebands", f1)
    thr = I.seen_gate(2 * (mo - 1), 1, I.WINDOW) * 9 * 2 * sigma ** 2 / n
    m = 2 * math.sqrt(2 * thr) * 10 ** (-under_db / 20) / a2
    env = 1 + sum(m * np.cos(k * w1 + 0.7 * k) for k in range(1, mo))
    clean = a1 * np.sin(w1) + a2 * env * np.sin(2 * np.pi * f2 * t)
    return clean, sigma, (fs, f1, f2, mo), 10 * math.log10((mo - 1) * m * m)


def test_an_imd_read_with_products_under_the_noise_is_a_range_holding_the_truth():
    """imd2-8: with many small products the seen products' sum read 3 to 7 dB under the device's IMD, given as the IMD
    to 0.01 dB. The reading now runs from that sum to imdMax (every unseen product at its detection threshold), and the
    device's IMD lies between."""
    clean, sigma, (fs, f1, f2, mo), truth = _sidebands_under_the_gate(2.0)
    inside = 0
    for seed in range(60):
        x = clean + sigma * np.random.default_rng(500 + seed).standard_normal(len(clean))
        r = I.analyse_block(x, fs, "SMPTE", f1, f2, "Sidebands", mo, "one", None, "volts")
        lo = r["imd"] if r["imd"] is not None else -math.inf
        hi = r["imdMax"] if r["imdMax"] is not None else r["imd"]
        inside += lo <= truth <= hi
        assert r["productsRead"] == 24 and 0 <= r["productsSeen"] <= 24
        if r["productsSeen"] < r["productsRead"]:
            assert r["imdMax"] is not None
            if r["imd"] is not None:
                assert r["imdMax"] - r["imd"] >= 0.5 and I.is_range(r)
            else:
                assert r["imdMax"] == r["bound"]
    assert inside >= 58


def test_a_product_well_over_the_noise_reads_a_figure_not_a_range():
    """imd2-8: one product far over the noise stands alone: what lies under the noise adds less than 0.5 dB."""
    r, _ = run(qa_with(distortion=(0.02, 0.0)), std="SMPTE")
    for c in "LR":
        ch = r["channels"][c]
        assert ch["imd"] is not None and (ch["imdMax"] is None or ch["imdMax"] - ch["imd"] < 0.5)
        assert not I.is_range(ch)
    assert " to " not in r["summary"]
    row = next(x for x in readings_rows("imd", r) if x[0] == "IMD")
    assert re.fullmatch(r"-\d+\.\d dB", row[1]), row


class _Crossover:
    """A memoryless dead zone at the device's output: its products are a fixed few microvolts, so its IMD falls as the
    level rises, and the loud steps on the higher input ranges read them under the noise."""
    def apply(self, v, fs, delay, key):
        return v - 0.01 * 2e-4 * np.tanh(v / 2e-4)


def test_best_imd_of_a_sweep_with_steps_under_the_noise_is_a_bound_over_the_true_best():
    """imd2-9: 'Best IMD' was the least figure among the steps that read one: a quiet step's partial sum, while the true
    best (the loudest step) read below the noise. It is now a bound, under which the true best lies."""
    kw = dict(std="SMPTE", mode="Sweep", step=5.0, maxOrder="Standard")
    kw["from"], kw["to"] = -50.0, 0.0
    r, _ = run(qa_with(dut_gain_db=20.0, dut_out=_Crossover()), **kw)
    t, _ = run(qa_with(dut_gain_db=20.0, dut_out=_Crossover(), noise=False), **kw)
    truth_best = min(st["L"]["imd"] for st in t["steps"])
    ch = r["channels"]["L"]
    assert ch["best"] is None and ch["bestUnder"] is not None and truth_best < ch["bestUnder"]
    assert ch["worstMax"] >= ch["worst"]
    assert any(I.is_range(st["L"]) or st["L"]["imd"] is None for st in r["steps"])
    rows = {x[0]: x for x in readings_rows("imd", r)}
    assert rows["Best IMD"][1].startswith("< ") and "some products under the noise" in rows["Best IMD"][1]


@pytest.mark.parametrize("seed", range(1, 7))
def test_a_clean_loopback_sweep_never_names_a_best_imd(seed):
    """imd2-9: a clean loopback's default SMPTE sweep named a noise-made product as 'Best IMD'. There is no IMD there:
    the best is never a figure."""
    s = ST.defaults()
    s["imd"].update(std="SMPTE", mode="Sweep", fft=65536)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    for c in "LR":
        assert r["channels"][c]["best"] is None


def test_an_imd_range_straddling_the_limit_is_not_graded():
    """imd2-8: a reading from -117 (the products seen) to -111 dB (with those under the noise) against a -115 dB limit
    can't be told to pass or fail: that channel is left ungraded, with words saying so."""
    ch = {"imd": -117.0, "imdMax": -111.0, "bound": -110.0, "floor": -125.0}
    res = {"mode": "Single", "channelsPlayed": "LR", "channels": {"L": dict(ch), "R": dict(ch, imd=-100.0, imdMax=-99.0)}}
    v = E.verdict("imd", res, {"imd": -115.0})
    assert "L" not in v["values"] and "L" not in v["perChannel"] and v["pass"] is False      # R fails on its seen sum
    assert "can't be told" in v["unsure"]["L"] and "-117.0 and -111.0 dB" in v["unsure"]["L"]
    res["channels"]["R"] = dict(ch, imd=-125.0, imdMax=-120.0)      # under the limit even with all it can add: a pass, by the top
    v = E.verdict("imd", res, {"imd": -115.0})
    assert v["values"] == {"R": -120.0} and v["pass"] is True
    res["channels"]["R"] = dict(ch)
    assert E.verdict("imd", res, {"imd": -115.0}) is None       # nothing graded: no verdict
    sweep = {"mode": "Sweep", "channelsPlayed": "L", "channels": {"L": {"worst": -117.0, "worstMax": -111.0}}}
    assert E.imd_judged(sweep, "L", -115.0)[0] is None and E.imd_judged(sweep, "L", -110.0) == (-111.0, None)


def test_best_imd_seen_at_one_step_alone_is_a_bound_not_that_step_s_figure():
    """imd2-9: a device whose products are seen at the loudest step alone, the quieter ones read below the noise under
    bounds far over that figure: the best is under the smallest step's top, not that one figure (it can't be told that
    a quieter step reads less)."""
    sweep = dict(std="SMPTE", mode="Sweep", maxOrder="4 pairs (orders 2–5)", step=10.0, fft=32768, floor="Off")
    sweep["from"], sweep["to"] = -50.0, -10.0
    r, _ = run(qa_with(distortion=(3e-5, 0.0)), **sweep)
    ch = r["channels"]["L"]
    assert ch["worst"] is not None and any(st["L"]["imd"] is None for st in r["steps"])
    assert ch["best"] is None and ch["bestUnder"] is not None and ch["bestUnder"] >= ch["worst"]


def test_the_imd_reading_row_gives_a_range_with_the_products_under_the_noise():
    """imd2-8: the readings give a range as the seen sum to the most the products under the noise can add, with how many
    were under it, to one decimal; within 0.5 dB, the figure alone."""
    ch = {"imd": -117.06, "imdMax": -111.44, "productsRead": 24, "productsSeen": 12, "bound": -110.0, "floor": -125.0}
    r = {"meas": "imd", "std": "SMPTE", "mode": "Single", "kind": "Sidebands", "channels": {"L": ch, "R": dict(ch, imdMax=-116.9)}}
    row = next(x for x in readings_rows("imd", r) if x[0] == "IMD")
    assert row[1:] == ["-117.1 to -111.4 dB (12 of 24 products under the noise)", "-117.1 dB"]


def _ranged(mode="Single"):
    """An SMPTE result whose products are partly under the noise: L -113.93 to -110.585 dB, R -114.401 to -110.826."""
    chans = {}
    for c, lo, hi in (("L", -113.93, -110.585), ("R", -114.401, -110.826)):
        chans[c] = {"imd": lo, "imdMax": hi, "productsRead": 24, "productsSeen": 7, "bound": -111.7, "floor": -124.5,
                    "worst": lo, "worstMax": hi, "best": None, "bestUnder": hi}
    return {"meas": "imd", "std": "SMPTE", "mode": mode, "kind": "Sidebands", "channels": chans,
            "steps": [{"dbv": -15.0, "L": chans["L"], "R": chans["R"]}] * (1 if mode == "Single" else 2)}


def test_the_cli_verdict_line_names_the_unit_of_an_imd_read_as_a_range():
    """The readings command's verdict took the last word of the IMD row as its unit: 'IMD, limit -100 noise): pass (L
    -111, R -111 noise))' and 'Worst IMD, limit -100 noise): fail (...)' since the rows grew a bracket."""
    from app import client as CL
    for mode, metric in (("Single", "IMD"), ("Sweep", "Worst IMD")):
        r = _ranged(mode)
        if mode == "Sweep":
            r["channels"]["L"].update(worst=-78.5, worstMax=-76.7)
        rows = readings_rows("imd", r)
        assert "(" in next(x for x in rows if x[0] == metric)[1]
        lines = CL._verdict_lines({"metric": metric, "limit": -100.0, "values": {"L": -110.0, "R": -110.0}, "pass": True}, rows)
        assert lines[1].startswith(f"{metric}, limit -100 dB: pass (") and lines[1].endswith(" dB)"), lines


def test_a_graded_imd_read_as_a_range_is_said_as_that_range_never_its_top_alone():
    """The tile and the readings say 'L -113.9 to -110.5 dB'; the verdict grades by the top, and the report's grade line
    said 'IMD L -110.6 / R -110.8 dB', the series table '-110.6 dB' (graded or not) and the readings command
    '(L -111, R -111 dB)': the top as a bare figure nothing read, and rounded inward. Each says the range, the top
    rounded up as the readings round it; where the products under the noise add less than 0.5 dB, the figure read."""
    from app import client as CL
    from app import report as RP
    r = _ranged()
    v = E.verdict("imd", r, {"imd": -100.0})
    assert v["values"] == {"L": -110.585, "R": -110.826} and v["pass"]          # graded by the top, as it was
    g = dict(RP.grade("imd", v), measurement="imd", runId="r0001")
    line = RP._grade_line(g)
    assert "IMD L −113.9 to −110.5 / R −114.4 to −110.8 dB, limit −100 dB" in line and "−110.6" not in line, line
    assert RP._figure({"meas": "imd", "results": r, "verdict": v}) == ("IMD", "−113.9 to −110.5 dB")
    assert RP._figure({"meas": "imd", "results": r, "verdict": None}) == ("IMD", "−113.9 to −110.5 dB")
    lines = CL._verdict_lines(v, readings_rows("imd", r))
    assert lines[1] == "IMD, limit -100 dB: pass (L -114 to -110, R -114 to -110 dB)", lines
    # a sweep: the worst read to the most the steps can be
    w = _ranged("Sweep")
    w["channels"]["L"].update(worst=-78.5, worstMax=-76.7)
    v = E.verdict("imd", w, {"imd": -100.0})
    assert not v["pass"] and v["values"]["L"] == -78.5
    assert "Worst IMD L −78.5 to −76.7 / R" in RP._grade_line(dict(RP.grade("imd", v), measurement="imd", runId="r0002"))
    # products under the noise that add under 0.5 dB: the figure the readings show, not the top it is graded by
    t = _ranged()
    t["channels"]["L"]["imdMax"] = t["channels"]["R"]["imdMax"] = -113.7
    v = E.verdict("imd", t, {"imd": -100.0})
    assert v["values"]["L"] == -113.7 and next(x for x in readings_rows("imd", t) if x[0] == "IMD")[1] == "-113.9 dB"
    assert RP._figure({"meas": "imd", "results": t, "verdict": v}) == ("IMD", "−113.9 dB")
    # a reading with nothing under the noise: the verdict as it always was, no `shown`
    n = _ranged()
    for c in "LR":
        n["channels"][c].update(imdMax=None, productsSeen=24)
    v = E.verdict("imd", n, {"imd": -100.0})
    assert "shown" not in v and RP._figure({"meas": "imd", "results": n, "verdict": v}) == ("IMD", "−113.9 dB")


def test_the_csv_step_table_gives_beside_each_step_s_imd_the_most_it_can_be(tmp_path):
    """imd2-8 (the CSV): the step table's 'L IMD dB' held the seen sum alone, -117.058 from 2 of 24 products where the
    step's IMD was -113.4 and its top -106.5. Beside it, 'IMD at most dB': imdMax; the figure where nothing was left
    under the noise; the bound where nothing was seen."""
    r = _ranged("Sweep")
    r["steps"] = [{"dbv": -20.0, "L": dict(r["channels"]["L"], imd=-117.058, imdMax=-106.53), "R": dict(r["channels"]["R"], imdMax=None)},
                  {"dbv": -15.0, "L": dict(r["channels"]["L"], imd=None, imdMax=-111.7), "R": None}]
    write_csv(tmp_path / "imd.csv", "imd", {"id": "r0001", "created": "now", "results": r, "settings": ST.defaults()})
    table = list(csv.reader(open(tmp_path / "imd.csv", encoding="utf-8")))
    k = next(i for i, row in enumerate(table) if row and row[0] == "step")
    head, one, two = table[k], table[k + 1], table[k + 2]
    at = {name: head.index(name) for name in ("L IMD dB", "L IMD at most dB", "R IMD dB", "R IMD at most dB")}
    assert at["L IMD at most dB"] == at["L IMD dB"] + 1
    assert (one[at["L IMD dB"]], one[at["L IMD at most dB"]]) == ("-117.058", "-106.53")
    assert (one[at["R IMD dB"]], one[at["R IMD at most dB"]]) == ("-114.401", "-114.401")
    assert (two[at["L IMD dB"]], two[at["L IMD at most dB"]]) == ("", "-111.7")


def test_the_report_s_imd_curve_draws_beside_the_products_seen_the_most_each_step_can_be():
    """imd2-8 (the report's graph): the IMD sweep drawn in a report gave the seen sum alone. Where a step is a range, a
    faint line beside it gives each step's top; a sweep with none is drawn as it was."""
    pytest.importorskip("matplotlib")
    from app import plots
    import matplotlib.pyplot as plt
    r = _ranged("Sweep")
    r["steps"] = [{"dbv": -20.0 + 5 * k, "L": dict(r["channels"]["L"], imd=-117.058 + k, imdMax=-106.53 + k, level=-10.0 + 5 * k),
                   "R": None} for k in range(3)]
    for keep in (True, False):
        if not keep:
            for st in r["steps"]:
                st["L"]["imdMax"] = None
        fig, ax = plt.subplots()
        plots.draw(ax, "imd", r, ST.defaults())
        tops = [ln for ln in ax.get_lines() if "products under the noise" in str(ln.get_label())]
        plt.close(fig)
        if keep:
            assert len(tops) == 1 and list(tops[0].get_ydata()) == [-106.53, -105.53, -104.53]
        else:
            assert not tops


def _swept(qa_kw=None, fake_kw=None, session=None, **g):
    fake = FakeAnalyzer(**(fake_kw or {"wiring": {"IN L": "OUT L±", "IN R": "OUT R±"}, **(qa_kw or {})}))
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(session or {})
    s["imd"].update(dict(mode="Sweep", fft=32768, floor="Off"), **g)
    raw = I.acquire(E.Ctx(qa, s))
    return I.analyse(raw, s), raw


@pytest.mark.parametrize("seed", range(1, 7))
def test_where_imd_reaches_1pct_counts_the_steps_below_the_noise(seed):
    """A clean 20 dB amplifier that clips at 4 V reads below the noise at every step up to +8.00 dBV out, then 10 % at
    +9.85 dBV: 'Where IMD reaches 1 %' said 'not reached in this sweep' (and where a noise-made product gave an early
    step a figure, drew the line from it, under steps that read clean). The crossing is between those two steps."""
    r, raw = _swept(qa_kw=dict(seed=seed, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.98), std="SMPTE",
                    **{"from": -40.0, "to": -6.0, "step": 2.0})
    L = r["channels"]["L"]
    x = L["levelAt1pct"]
    assert x is not None and L["levelAt1pctWhy"] is None
    ends = [x["dbv"]] if x["between"] is None else [e["dbv"] for e in x["between"]]
    assert all(7.99 <= e <= 9.86 for e in ends), x
    quiet = [st["L"]["level"] for st in r["steps"] if st["L"]["imd"] is None]
    assert all(min(ends) >= q - 1e-6 for q in quiet), (x, quiet)
    assert "—" not in [row for row in readings_rows("imd", r) if row[0] == "Where IMD reaches 1 %"][0][1]


def test_where_imd_reaches_1pct_is_refined_by_halving():
    """CCIF on a push-pull kind of amplifier, the default 2 dB step: read on a chord across the knee it was 7.95 W
    against 8.51 W from a 0.1 dB-step sweep (7.5 % low). Refined by halving, it agrees; every extra step plays between
    two levels the sweep played. The amplifier is given 22 dB of gain: at the demo's 20 dB, with the products above
    the Nyquist frequency filtered (not folded back), CCIF reaches 1 % just past the 0 dBV ceiling. A 0.1 dB-step
    sweep reads 8.65 W (+18.4 dBV)."""
    from qa403.dut import demo_fake_kwargs
    kw, _ = demo_fake_kwargs("Push-pull amp")
    kw["dut_gain_db"] = 22.0
    planned = [-30.0 + 2.0 * k for k in range(16)]
    r, raw = _swept(fake_kw=kw, session={"dut": "device", "device": "amp", "load": 8.0}, std="CCIF",
                    **{"from": -30.0, "to": 0.0, "step": 2.0})
    x = r["channels"]["L"]["levelAt1pct"]
    assert x["refined"] > 0 and raw.meta["refined"] == x["refined"] and x["between"] is None
    assert x["dbv"] == pytest.approx(18.4, abs=0.1) and x["watts"] == pytest.approx(8.65, rel=0.025)
    lv = [st["dbv"] for st in r["steps"]]
    assert lv == sorted(lv) and max(lv) <= max(planned) + 1e-9
    assert len(lv) == 16 + x["refined"] and all(min(planned) < v < max(planned) for v in lv if v not in planned)


def test_no_step_refining_1pct_plays_past_the_load_s_rating():
    """A device whose gain rises 3 dB at the sweep's last step put that step past the load's 0.6 W rating (the sweep
    stopped after it), and the steps refining where IMD reaches 1 % played between it and the step before: four more
    blocks past the rating before the check after the run. None plays past it after the first, and the crossing is
    the two steps' levels."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.98)
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(dut="device", device="An amplifier", load=8.0, loadWatts=0.6)
    s["imd"].update(std="SMPTE", mode="Sweep", fft=32768, floor="Off", **{"from": -30.0, "to": -6.0, "step": 2.0})
    part, _ = E.parts_limit(s)
    tops, play = [], qa.record_waveform

    def expanding(n, left=None, right=None, **kw):
        x = left if left is not None else right
        fake.dut_gain = 10 ** ((23.0 if float(np.max(np.abs(x))) > 0.30 else 20.0) / 20)
        rec = play(n, left=left, right=right, **kw)
        tops.append(E.recorded_top_dbv([rec.left, rec.right], qa.sample_rate))
        return rec
    qa.record_waveform = expanding
    raw = I.acquire(E.Ctx(qa, s))
    past = [k for k, t in enumerate(tops) if t is not None and t > part + 0.1]
    assert past == [len(tops) - 1] and raw.meta["refined"] == 0, (tops, raw.meta["refined"])
    x = I.analyse(raw, s)["channels"]["L"]["levelAt1pct"]
    assert x["between"] is not None and x["refined"] == 0, x


def test_where_imd_reaches_1pct_says_never_and_over():
    """A sweep that never passes 1 % says 'not reached'; one over 1 % from its first step says so, not 'not reached'."""
    r, raw = _swept(qa_kw=dict(seed=1), std="SMPTE", **{"from": -30.0, "to": -20.0, "step": 5.0})
    L = r["channels"]["L"]
    assert L["levelAt1pct"] is None and L["levelAt1pctWhy"] == "never" and raw.meta["refined"] == 0
    r, raw = _swept(qa_kw=dict(seed=1, dut_gain_db=20.0, dut_clip_v=0.3, dut_knee=0.5), std="SMPTE", **{"from": -20.0, "to": -10.0, "step": 5.0})
    L = r["channels"]["L"]
    assert L["levelAt1pct"] is None and L["levelAt1pctWhy"] == "over", [st["L"]["imd"] for st in r["steps"]]
    assert "over 1 % from the first step" in [row for row in readings_rows("imd", r) if row[0] == "Where IMD reaches 1 %"][0][1]


def test_the_1pct_crossing_is_never_drawn_from_a_step_below_the_noise():
    """With no figure on the step under 1 %, the crossing is the two steps' levels, not a point; a noise-made figure far
    below doesn't draw the line under steps that read clean."""
    def st(dbv, level, imd, bound=-90.0):
        return {"dbv": dbv, "overloaded": False, "L": {"level": level, "imd": imd, "bound": bound, "floor": -100.0}}
    steps = [st(-30, -10.0, -85.0), st(-20, 0.0, None), st(-12, 8.0, None), st(-10, 9.85, -19.5), st(-8, 10.9, -4.6)]
    x, why = I._crossing_1pct(steps, "L", -40.0, 8.0)
    assert why is None and x["dbv"] is None and [e["dbv"] for e in x["between"]] == [8.0, 9.85]
    assert x["between"][0]["watts"] == pytest.approx(10 ** 0.8 / 8, rel=1e-3)
    steps[2]["L"]["bound"] = -30.0         # its bound over 1 %: it says nothing, and the bracket reaches back past it
    x, _ = I._crossing_1pct(steps, "L", -40.0)
    assert [e["dbv"] for e in x["between"]] == [0.0, 9.85]
    x, _ = I._crossing_1pct([st(-12, 8.0, -60.0), st(-10, 10.0, -20.0)], "L", -40.0)
    assert x["between"] is None and x["dbv"] == pytest.approx(9.0)


def _npr_run(rate=48000, fft=65536, mains=60.0, hum=None):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, hum=hum)
    qa = QA403(fake, sample_rate=rate, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "level": 0.0, "fft": fft}, "noise": {"mains": mains}})
    return I.analyse(I.acquire(E.Ctx(qa, s)), s)


@pytest.mark.parametrize("mains, hum, fc", [(60.0, (240.0, -90.0), 250.0), (60.0, (240.0, -80.0), 250.0),
                                            (50.0, (250.0, -90.0), 250.0), (50.0, (1000.0, -100.0), 1000.0),
                                            (60.0, (300.0, -90.0), 250.0), (60.0, (900.0, -90.0), 1000.0)])    # and beside a notch
def test_npr_a_hum_line_in_a_notch_is_taken_out_or_the_notch_is_a_bound(mains, hum, fc):
    """imd2-5: a hum line in a notch isn't periodic in the block, and its skirt filled the notch past the bins left out
    (a -90 dBV line at 240 Hz read the 250 Hz notch 78 dB where the device gives 114). It is fitted on the notch's bins and
    taken out; where it can't be, the notch is a bound, shown with '>' and a check."""
    clean = _npr_run(mains=mains)
    r = _npr_run(mains=mains, hum=[(hum[0], 10 ** (hum[1] / 20))])
    for c in "LR":
        i = [nt["hz"] for nt in r["channels"][c]["notches"]].index(fc)
        nt, cl = r["channels"][c]["notches"][i], clean["channels"][c]["notches"][i]
        assert nt["humIn"]
        if nt["nprAtLeast"]:
            assert any(ch["level"] == "warn" and "at least" in ch["text"] for ch in r["checks"])
        else:
            assert abs(nt["npr"] - cl["npr"]) < 1.5, (nt, cl)
            # the level of a line in the notch; one beside it is fitted on the notch alone, and may stand for several
            inside = abs(hum[0] - fc) < fc * (2 ** (I.NPR_WIDTH / 2) - 1)
            assert (nt["humDbv"] == pytest.approx(hum[1], abs=1.0)) if inside else nt["humDbv"] is None
        # the other notches as clean (the line's skirt reached them too)
        for j, (a, b) in enumerate(zip(r["channels"][c]["notches"], clean["channels"][c]["notches"])):
            if j != i:
                assert abs(a["npr"] - b["npr"]) < 1.5, (a, b)
        assert abs(r["channels"][c]["npr"] - clean["channels"][c]["npr"]) < 1.5


def test_npr_a_hum_line_that_can_t_be_fitted_makes_the_notch_a_bound():
    """imd2-5: a line further from 240 Hz than the fit searches (245 Hz on 60 Hz mains: the hum's fundamental is looked
    for within 1 % of the mains, and a line's own frequency within 0.5 Hz times its multiple of that) can't be taken out
    of the 250 Hz notch: it fills it, and the notch says so ('>', a hum line in it, a check) rather than give the hum as
    the NPR."""
    r = _npr_run(rate=48000, fft=32768, mains=60.0, hum=[(245.0, 10 ** (-80 / 20))])
    for c in "LR":
        nt = r["channels"][c]["notches"][0]
        assert nt["hz"] == 250.0 and nt["humIn"] and nt["nprAtLeast"] and nt["humHz"] == pytest.approx(245.0, abs=0.2)
        assert r["channels"][c]["nprAtLeast"] and r["steps"][0][c]["imdAtMost"]          # it is the worst notch
    assert r["summary"].startswith("NPR > ") and " / > " in r["summary"]
    for c in "LR":
        assert any(ch["level"] == "warn" and c in ch["text"].split(":")[0] and f"the 250 Hz notch holds a line near 245 Hz: its NPR is at least "
                   f"{r['channels'][c]['notches'][0]['npr']:.1f} dB; that line, not distortion, fills it." in ch["text"] for ch in r["checks"])
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert rows["  notch at 250 Hz (a line in it)"][0].startswith("> ")
    assert all(v.startswith("> ") for v in rows["NPR, worst notch"])


def test_an_npr_bound_is_graded_only_where_it_settles_the_limit():
    """gate-b9-n1: a notch a hum line fills reads 'NPR > 48.9 dB'; against an 80 dB limit (IMD -80 dB) it was graded
    Fail as though 48.9 were the figure. It can't be graded either way: no verdict, and a check says why. Against 40 dB
    it passes."""
    r = _npr_run(rate=48000, fft=32768, mains=60.0, hum=[(245.0, 10 ** (-80 / 20))])
    assert all(r["channels"][c]["nprAtLeast"] for c in "LR")
    assert E.verdict("imd", r, {"imd": -80.0}) is None
    for c in "LR":
        v, why = E.imd_judged(r, c, -80.0)
        assert v is None and why.startswith(f"{c}: a line fills the worst notch, so the NPR is only known to be at least ")    # 245 Hz on 60 Hz mains: a line on its own (lineAlone)
        assert "whether it reaches the 80 dB limit can't be told" in why
    ok = E.verdict("imd", r, {"imd": -40.0})
    assert ok["pass"] and set(ok["values"]) == {"L", "R"}
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "level": 0.0, "fft": 32768}, "noise": {"mains": 60.0},
                                          "limits": {"on": True, "imd": -80.0}})
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, hum=[(245.0, 10 ** (-80 / 20))])
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert any(ch["level"] == "warn" and "only known to be at least" in ch["text"] for ch in r["checks"])


def test_an_npr_sweep_s_worst_made_of_bounds_is_graded_only_where_it_settles_the_limit():
    """gate-b9-n1-again: in a level sweep every step's worst notch held a hum line (imdAtMost), yet 'Worst IMD' read a
    plain '-46.0 dB' and failed an 80 dB limit (and a rule 'Worst IMD at most -80') as though it were the figure. The
    worst is at most that: it reads '<', passes where it already meets the limit, and is otherwise not graded, with a
    check saying why."""
    from app import limits as LM
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, hum=[(245.0, 10 ** (-80 / 20))])
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "fft": 32768, "mode": "Sweep", "from": -10.0, "to": 0.0, "step": 5.0},
                                          "noise": {"mains": 60.0}, "limits": {"on": True, "imd": -80.0}})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert all(st[c]["imdAtMost"] for st in r["steps"] for c in "LR")
    for c in "LR":
        ch = r["channels"][c]
        assert ch["worstAtMost"] and ch["worstSeen"] is None and ch["best"] is None and ch["bestAtMost"]
        v, why = E.imd_judged(r, c, -80.0)
        assert v is None and why.startswith(f"{c}: a line fills the worst notch at the sweep's worst step")      # (lineAlone: called a line, imd-f18-b14-1)
    assert E.verdict("imd", r, {"imd": -80.0}) is None
    assert E.verdict("imd", r, {"imd": -40.0})["pass"]
    assert any(ch["level"] == "warn" and "only known to be at most" in ch["text"] for ch in r["checks"])
    assert r["summary"].startswith("NPR IMD < ") and " / < " in r["summary"]
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert all(v.startswith("< ") and v.endswith(", a line in a notch") for v in rows["Worst IMD"] + rows["Best IMD"])
    rule = lambda hi: [{"meas": "imd", "reading": "Worst IMD", "channel": "LR", "min": None, "max": hi, "margin": 0.0}]
    assert LM.grade_rules("imd", r, rule(-80.0))[0]["state"] == "not read"
    assert LM.grade_rules("imd", r, rule(-40.0))[0]["state"] == "pass"


def test_an_npr_sweep_s_best_is_a_bound_where_any_step_is_one():
    """gate-b13-n2 (gate note 5): a -130 dBV line at 245 Hz on 60 Hz mains fills the 250 Hz notch at -20 and -10 dBV
    (bounds: IMD at most the figure) but not at 0 dBV, which reads a figure. 'Best IMD' was that figure, though a bound
    step may lie under it: the best is now at most the least of them, with '<'."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, hum=[(245.0, 10 ** (-130 / 20))])
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "fft": 32768, "mode": "Sweep", "from": -20.0, "to": 0.0, "step": 10.0},
                                          "noise": {"mains": 60.0}})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    figs = [st["L"]["imd"] for st in r["steps"] if not st["L"]["imdAtMost"]]
    assert figs and any(st["L"]["imdAtMost"] for st in r["steps"])
    assert L["best"] is None and L["bestAtMost"] and L["bestUnder"] <= min(figs)
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert rows["Best IMD"][0].startswith("< ") and rows["Best IMD"][0].endswith("a hum line in a notch")


def test_npr_small_notches_on_a_clean_device_say_no_hum_line_and_no_false_bound():
    """imd-07-b9-1: at 192 kHz on 32k the 250 Hz notch is 5 bins, one clear of the 240 Hz multiple: on a clean device
    the 10 dB test passed on noise (one run in seven), and a check said a hum line filled the notch with 'at least 143.8
    dB' where it reads about 124. Now no clean run is said to hold a hum line, and the few bins clear say hum there
    can't be told from distortion instead."""
    for seed in (14, 3, 5, 8):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed)
        qa = QA403(fake, sample_rate=192000, relock_s=0, settle_s=0.0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "level": 0.0, "fft": 32768}, "noise": {"mains": 60.0}})
        r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
        for c in "LR":
            for nt in r["channels"][c]["notches"]:
                assert not nt["nprAtLeast"] and not nt["humIn"], (seed, c, nt)
            assert r["channels"][c]["notches"][0]["humUnknown"] and r["channels"][c]["notches"][0]["bins"] == 5
        assert not any("holds a hum line" in ch["text"] for ch in r["checks"])
        assert any("the 250 Hz notch is 5 bins, all but 1 within 4 of a 60 Hz multiple: hum there can't be told from distortion; "
                   "65536 points or more leave bins clear." in ch["text"] for ch in r["checks"]), r["checks"]


def test_npr_bound_factor_is_the_noise_s_low_tail():
    """A bound read from q bins of noise: q = 1 lies 30 dB under its power once in 1000, q = 2 about 16 dB."""
    assert 10 * math.log10(I.npr_bound_factor(1)) == pytest.approx(30.0, abs=0.01)
    assert 10 * math.log10(I.npr_bound_factor(2)) == pytest.approx(16.44, abs=0.05)
    rng = np.random.default_rng(1)
    for q in (1, 3, 20):
        m = rng.exponential(size=(200000, q)).mean(axis=1)
        assert np.mean(m * I.npr_bound_factor(q) < 1.0) < 0.002


def test_npr_a_small_notch_with_a_line_off_the_mains_says_hum_can_t_be_told():
    """A 243 Hz line in the 5-bin 250 Hz notch at 192 kHz on 32k (60 Hz mains): with one bin clear its skirt passed for
    noise and the notch read 59 dB with nothing said; the notch now says hum there can't be told from distortion."""
    r = _npr_run(rate=192000, fft=32768, mains=60.0, hum=[(243.0, 10 ** (-70 / 20))])
    for c in "LR":
        assert r["channels"][c]["notches"][0]["humUnknown"]
    assert any("the 250 Hz notch is 5 bins" in ch["text"] and "hum there can't be told from distortion" in ch["text"] for ch in r["checks"])


@pytest.mark.parametrize("mains, lines", [(50.0, [(50.0, -60.0)]), (50.0, [(100.0, -60.0)]), (60.0, [(60.0, -50.0)]),
                                          (50.0, "series"), (60.0, "series")])
def test_npr_hum_lines_far_from_a_notch_are_taken_out_of_it(mains, lines):
    """imd2-5-again: a hum line more than four notch widths off (the mains fundamental, its 2nd multiple) still filled a
    notch through its skirt with nothing said (a -60 dBV line at 50 Hz read the 250 Hz notch 92 dB where the device gives
    114, a hum series 84 dB). Every multiple's skirt is fitted on each notch's bins and taken out of that notch."""
    if lines == "series":                       # every multiple to 4.3 kHz, -60 dBV falling 1 dB a multiple
        lines = [(h * mains, -60.0 - (h - 1)) for h in range(1, int(4300 / mains) + 1) if -60.0 - (h - 1) > -140]
    hum = [(f, 10 ** (d / 20)) for f, d in lines]
    clean = _npr_run(fft=32768, mains=mains)
    r = _npr_run(fft=32768, mains=mains, hum=hum)
    for c in "LR":
        for nt, cl in zip(r["channels"][c]["notches"], clean["channels"][c]["notches"]):
            assert nt["nprAtLeast"] or abs(nt["npr"] - cl["npr"]) < 5.0, (c, nt, cl)
        assert abs(r["channels"][c]["npr"] - clean["channels"][c]["npr"]) < 1.5
        assert any(nt["humIn"] for nt in r["channels"][c]["notches"])
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert "  hum taken out of the notch at" in rows


def _series(f0, top, fall, upto=4300.0):
    """A hum series: every multiple of f0 to `upto`, from `top` dBV falling `fall` dB a multiple, as (Hz, peak volts)."""
    return [(h * f0, 10 ** ((top - fall * (h - 1)) / 20)) for h in range(1, int(upto / f0) + 1) if top - fall * (h - 1) > -140]


@pytest.mark.parametrize("rate, fft, mains, f0, top, fall", [(48000, 32768, 50.0, 50.15, -60.0, 1.0),
                                                             (48000, 32768, 60.0, 59.7, -60.0, 1.0),
                                                             (48000, 65536, 50.0, 50.4, -60.0, 1.0),
                                                             (96000, 65536, 50.0, 50.0, -80.0, 0.3)])
def test_npr_a_hum_series_off_the_nominal_mains_is_taken_out_of_the_notches(rate, fft, mains, f0, top, fall):
    """imd2-5-again-again: the lines were looked for, and those beyond a notch fitted, on the nominal's multiples only: a
    series on 50.15 Hz read the 250 Hz notch 22 dB low (the headline NPR 8 dB low), one on 59.7 Hz the 4 kHz notch 13 dB
    low and one on 50.4 Hz the 1 kHz notch 62 dB low, with nothing marked; and the far lines fitted one at a time left a
    96 kHz series' skirts in the 250 Hz notch, 10 dB low. The series' own fundamental is found, and what the lines beyond
    leave in a notch is fitted as the smooth function it is: each notch now reads the device's, or is a bound."""
    clean = _npr_run(rate=rate, fft=fft, mains=mains)
    r = _npr_run(rate=rate, fft=fft, mains=mains, hum=_series(f0, top, fall))
    for c in "LR":
        # (the bins read differ with the hum: the 250 Hz notch on 32k, from 15 of them, scatters 2.3 dB either way)
        for nt, cl in zip(r["channels"][c]["notches"], clean["channels"][c]["notches"]):
            assert nt["nprAtLeast"] or nt["npr"] > cl["npr"] - 4.5, (c, nt, cl)
            assert not nt["nprAtLeast"] or nt["npr"] <= cl["npr"] + 1.0, (c, nt, cl)
        assert r["channels"][c]["npr"] > clean["channels"][c]["npr"] - 1.0
    assert not any("mains" in ch["text"] for ch in r["checks"])


@pytest.mark.parametrize("mains, f0", [(50.0, 50.0), (60.0, 60.25)])
def test_npr_a_hum_series_leaves_the_250_hz_notch_as_clean_on_average(mains, f0):
    """imd2-5-again-again-again: under a -60 dBV hum series the 250 Hz notch at 48 kHz on 32k read 3 dB low (3.8 on a
    60.25 Hz series) against the same run without the hum, every seed and channel, unmarked: the lines' fits were counted
    as whole bins off the bins read though their degrees of freedom fall mostly beside the lines, which are left out, and
    where the polynomial for the skirts beyond didn't clear its gate, what they left stayed in. Paired with the same
    noise, the shift now averages near nought, scattering either way."""
    def run(seed, hum):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed, hum=hum)
        qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "level": 0.0, "fft": 32768}, "noise": {"mains": mains}})
        return I.analyse(I.acquire(E.Ctx(qa, s)), s)
    shifts = []
    for seed in (1, 2, 3):
        clean, r = run(seed, None), run(seed, _series(f0, -60.0, 1.0))
        for c in "LR":
            nt, cl = r["channels"][c]["notches"][0], clean["channels"][c]["notches"][0]
            assert nt["hz"] == 250.0 and nt["humIn"] and not nt["nprAtLeast"]
            shifts.append(nt["npr"] - cl["npr"])
    assert sum(shifts) / len(shifts) > -1.0 and min(shifts) > -2.5, shifts
    assert sum(v < 0 for v in shifts) < len(shifts), shifts


@pytest.mark.parametrize("mains, f0", [(60.0, 50.0), (50.0, 60.0)])
def test_npr_hum_on_the_other_mains_is_said_and_the_notches_it_fills_are_bounds(mains, f0):
    """gate-b12-n6: a clear 50 Hz series with Mains set to 60 read as the device's NPR (36 dB where it gives 103) and
    nothing named the mains. Its family is looked for in the notches once the set mains' lines are out: a check says
    which mains the hum is on, and the notches it fills are given as bounds the device's NPR lies over."""
    clean = _npr_run(fft=32768, mains=mains)
    r = _npr_run(fft=32768, mains=mains, hum=_series(f0, -60.0, 1.0))
    for c in "LR":
        ch = r["channels"][c]
        assert ch["humOtherMains"] == f0 and ch["nprAtLeast"]
        for nt, cl in zip(ch["notches"], clean["channels"][c]["notches"]):
            assert nt["nprAtLeast"] or nt["npr"] > cl["npr"] - 4.5, (c, nt, cl)
            assert not nt["nprAtLeast"] or nt["npr"] <= cl["npr"] + 1.0
    assert r["summary"].startswith("NPR > ")
    assert any(ch["level"] == "warn" and f"hold hum on {f0:g} Hz mains, not the {mains:g} Hz the Mains setting gives" in ch["text"]
               for ch in r["checks"])
    assert clean["channels"]["L"]["humOtherMains"] is None
    assert not any("Mains setting" in ch["text"] for ch in clean["checks"])


def test_npr_a_line_left_in_a_notch_off_every_multiple_makes_it_a_bound():
    """imd2-5-again-again: a -80 dBV line at 246 Hz on 60 Hz mains lies past what the hum fits search and past the bins
    left out beside 240 Hz: the 250 Hz notch read 52 dB, the headline NPR, where the device gives 115, with nothing said.
    A line still standing in a notch once the hum is out makes it a bound, with the line named."""
    r = _npr_run(rate=48000, fft=32768, mains=60.0, hum=[(246.0, 10 ** (-80 / 20))])
    for c in "LR":
        nt = r["channels"][c]["notches"][0]
        assert nt["nprAtLeast"] and nt["humHz"] == pytest.approx(246.0, abs=0.2) and nt["lineAlone"]
    assert r["summary"].startswith("NPR > ")
    # (gate-b13-n2: a line standing alone is called a line, not the hum)
    assert any("the 250 Hz notch holds a line near 246 Hz" in ch["text"] and "that line, not distortion, fills it" in ch["text"]
               for ch in r["checks"])
    assert not any("hum line near 246" in ch["text"] or "the hum, not distortion" in ch["text"] for ch in r["checks"])


@pytest.mark.parametrize("hz", [1020.0, 240.0])
def test_npr_one_device_line_near_the_other_mains_is_no_family(hz):
    """gate-b13-n2: one -80 dBV line at 1020 Hz (or 240 Hz) with Mains 50 set humOtherMains 60 and the check said the
    notches hold hum on 60 Hz mains, where docs/api.md asks for its family of lines. One line is no family: nothing names
    the other mains, and the notch the line fills is a bound with the line named as a line."""
    r = _npr_run(fft=65536, mains=50.0, hum=[(hz, 1e-4)])
    for c in "LR":
        assert r["channels"][c]["humOtherMains"] is None
        assert not any(nt["humOther"] for nt in r["channels"][c]["notches"])
    assert not any("Mains setting" in ch["text"] or "hold hum on 60 Hz mains" in ch["text"] for ch in r["checks"])
    assert any("notch holds a line near" in ch["text"] for ch in r["checks"])


def test_npr_a_243_hz_line_on_60_hz_mains_is_taken_out_as_hum():
    """gate-b13-n2: a -80 dBV line at 243 Hz on 60 Hz mains (48 kHz, 32k) lies within the hum's fundamental search of
    240 Hz: it is taken out as hum, and the 250 Hz notch reads as clean, unmarked."""
    clean = _npr_run(fft=32768, mains=60.0)
    r = _npr_run(fft=32768, mains=60.0, hum=[(243.0, 1e-4)])
    for c in "LR":
        nt, cl = r["channels"][c]["notches"][0], clean["channels"][c]["notches"][0]
        assert nt["hz"] == 250.0 and nt["humIn"] and not nt["nprAtLeast"], nt
        assert abs(nt["npr"] - cl["npr"]) < 2.5, (nt, cl)
    assert not any("holds" in ch["text"] for ch in r["checks"])


def test_npr_a_notch_wholly_near_mains_multiples_says_hum_can_t_be_told():
    """imd2-5: at 192 kHz on 32k with 50 Hz mains every bin of the 250 Hz notch lies within 4 of a multiple: all are read,
    none counted as left out, and a check says hum there can't be told from distortion and names an FFT size that helps."""
    r = _npr_run(rate=192000, fft=32768, mains=50.0)
    for c in "LR":
        nt = r["channels"][c]["notches"][0]
        assert nt["hz"] == 250.0 and nt["humUnknown"] and nt["mainsBinsOut"] == 0 and nt["bins"] == 5
    assert any(ch["level"] == "warn" and "the 250 Hz notch is 5 bins, every one within 4 of a 50 Hz multiple" in ch["text"]
               and "131072 points or more" in ch["text"] for ch in r["checks"])


@pytest.mark.parametrize("std", ["Multitone", "NPR"])
def test_the_floor_line_with_ac_coupled_inputs_lies_under_the_readings(std):
    """imd2-16: the generator-off block isn't periodic; read with no window, the AC-coupled inputs' drift after the
    signal stops leaked across the band and the grey line lay 22 to 26 dB over the readings. Through Hann it lies on
    them, as with DC-coupled inputs."""
    sweep = {"std": std, "mode": "Sweep", "from": -40.0, "to": 0.0, "step": 10.0, "fft": 65536, "range": 6}
    ac, _ = run(qa_with(input_coupling_hz=0.4), **sweep)
    dc, _ = run(qa_with(), **sweep)
    assert len(ac["steps"]) == 5
    for a, d in zip(ac["steps"], dc["steps"]):
        x, y = a["L"], d["L"]
        assert x["floorOff"] is not None and x["imd"] is not None
        assert x["floorOff"] <= x["imd"] + 1.0, (std, a["dbv"], x["imd"], x["floorOff"])
        assert abs(x["floorOff"] - y["floorOff"]) <= 1.0, (std, a["dbv"], x["floorOff"], y["floorOff"])


def test_npr_a_sweep_s_bound_from_a_lone_line_is_called_a_line():
    """imd-f18-b14-1: a -80 dBV line at 246 Hz on 60 Hz mains stands on its own in the 250 Hz notch (lineAlone): the check,
    the notch's row and the worst-notch tile call it a line, but a sweep's Worst and Best IMD rows said 'a hum line in a
    notch'. They now call it a line, as the rest does."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, hum=[(246.0, 10 ** (-80 / 20))])
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "NPR", "fft": 32768, "mode": "Sweep", "from": -10.0, "to": 0.0, "step": 10.0},
                                          "noise": {"mains": 60.0}})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert all(st[c]["imdAtMost"] and st[c]["notches"][0]["lineAlone"] for st in r["steps"] for c in "LR")
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert all(v.startswith("< ") and v.endswith(", a line in a notch") for v in rows["Worst IMD"] + rows["Best IMD"]), rows


def _mains_run(mains, hum=None, seed=1, **g):
    s = ST.defaults()
    s["imd"].update(dict(fft=65536), **g)
    s["noise"]["mains"] = mains
    return I.analyse(I.acquire(E.Ctx(qa_with(hum=hum, seed=seed), s)), s)


_HUM_50 = [(50.0, 1e-4), (100.0, 3e-4), (150.0, 3e-5), (250.0, 3.16e-5)]


def test_a_mains_setting_the_recording_contradicts_is_said():
    """imd2-6: Mains at 60 Hz on a bench whose hum is a 50 Hz family was applied with nothing said; Off the mains then
    played 49.8 Hz, onto the real mains, and read the hum as 0.0316 % IMD. The family is looked for and the low tone
    Off the mains names the mains it was chosen for."""
    r = _mains_run(60.0, _HUM_50, std="SMPTE")
    w = [c["text"] for c in r["checks"] if c["text"].startswith("Lines stand at 50 Hz multiples")]
    assert len(w) == 1 and "where Mains says 60. Set Mains to 50 Hz (under Hum)" in w[0], r["checks"]
    assert "50, 100" in w[0]
    r = _mains_run(50.0, _HUM_50, std="SMPTE")
    assert not [c for c in r["checks"] if c["text"].startswith("Lines stand at")], r["checks"]
    r = _mains_run(60.0, _HUM_50, std="SMPTE", lowTone="Off the mains")
    assert r["offMains"] == 60 and "(low tone 49.8 Hz, off the 60 Hz mains set under Hum)" in r["summary"]
    assert _mains_run(60.0, std="SMPTE")["offMains"] is None


def test_a_mains_setting_the_floor_blocks_contradict_is_said_in_a_sweep():
    # the generator-off blocks hold no tones: the family stands clear there whatever the pair
    sweep = dict(std="CCIF", mode="Sweep", step=10.0, fft=32768, floor="On")
    sweep["from"], sweep["to"] = -30.0, -20.0
    r = _mains_run(60.0, _HUM_50, **sweep)
    assert any(c["text"].startswith("Lines stand at 50 Hz multiples") for c in r["checks"]), r["checks"]


@pytest.mark.parametrize("seed", range(20))
def test_a_clean_loopback_gets_no_mains_contradiction(seed):
    for mains in (50.0, 60.0):
        r = _mains_run(mains, seed=seed, std="SMPTE", fft=32768)
        assert not [c for c in r["checks"] if c["text"].startswith("Lines stand at")], (mains, r["checks"])


def test_ccif_s_d2_on_a_multiple_of_the_mains_is_said():
    """imd2-7: CCIF's d2 (1000.5 Hz) lies 0.67 bins from 20 x 50 Hz: a -110 dBV buzz line there read as d2 -101 dB with
    nothing said. It is a property of the pair and the mains, said with or without a line there."""
    for hum in (None, [(1000.0, 10 ** (-110 / 20))]):
        r = _mains_run(50.0, hum, std="CCIF", level=-6.0)
        w = [c["text"] for c in r["checks"] if "multiple of the 50 Hz mains" in c["text"]]
        assert w == ["CCIF's d2 (1000.5 Hz) lies on the 20th multiple of the 50 Hz mains: a hum or buzz line there reads as d2."], r["checks"]
    r = _mains_run(60.0, std="CCIF", level=-6.0)          # 1000.5 Hz lies 20 Hz from 17 x 60
    assert not [c for c in r["checks"] if "mains" in c["text"]], r["checks"]


def test_a_custom_sideband_pair_s_low_tone_on_the_mains_is_said():
    """imd2-6: the low-tone check was SMPTE's alone; the headphone recipe's own 50 Hz + 7 kHz (Custom, Sidebands 2:1)
    on 50 Hz mains got none."""
    r = _mains_run(50.0, std="Custom", f1=50.0, f2=7000.0, ratio=2.0, kind="Sidebands")
    w = [c["text"] for c in r["checks"] if "sits on" in c["text"]]
    assert len(w) == 1 and w[0].startswith("The low tone (49.8 Hz) sits on the mains frequency") and "off the mains' multiples" in w[0], r["checks"]
    w = [c["text"] for c in _mains_run(50.0, std="DIN")["checks"] if "sits on" in c["text"]]
    assert len(w) == 1 and "the fifth multiple of the 50 Hz mains" in w[0]
    assert not [c for c in _mains_run(60.0, std="Custom", f1=50.0, f2=7000.0, ratio=2.0, kind="Sidebands")["checks"] if "sits on" in c["text"]]


def _wired(r_in, std, seed=1, **kw):
    """One standard at -6 dBV with both outputs playing; IN R wired to `r_in` (None: not connected)."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": r_in}, seed=seed, **kw)
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"fft": 65536, "std": std, "level": -6.0}})
    return I.analyse(I.acquire(E.Ctx(qa, s)), s)


NO_SIGNAL_R = "IN R: none of the signal played is on this input (is it connected?): its readings are left out."


@pytest.mark.parametrize("std", ["SMPTE", "CCIF", "Multitone", "NPR"])
def test_an_input_with_none_of_the_signal_on_it_gives_dashes_and_a_check(std):
    """imd2-21: IN R not connected, both outputs playing: R read noise against noise as figures ('TD+N 3030 %', a
    response of -10.9 / +13.4 dB, 'NPR -1.87 dB', 'IMD < 844 %' against tones of -160 dBV), and no check said so."""
    r = _wired(None, std)
    R, L = r["channels"]["R"], r["channels"]["L"]
    assert R["noSignal"] is True and L["noSignal"] is False
    for k in ("imd", "td", "flatMin", "flatMax", "snr", "npr", "bound", "floor", "imdMax", "d2", "d3"):
        assert R.get(k) is None, (k, R.get(k))
    assert all(v is None for v in (R.get("orders") or {}).values())
    assert all(nt["npr"] is None for nt in R.get("notches") or [])
    assert [c["text"] for c in r["checks"] if c["level"] == "bad"] == [NO_SIGNAL_R], r["checks"]
    assert r["summary"].endswith("/ —") or "/ — dB" in r["summary"], r["summary"]
    rows = {row[0]: row for row in readings_rows("imd", r)}
    head = {"Multitone": "TD+N", "NPR": "NPR, worst notch"}.get(std, "IMD")
    assert rows[head][2] == "— (no signal)", rows[head]
    if std == "Multitone":
        assert r["crosstalk"]["RL"]["noSignal"] and r["crosstalk"]["RL"]["worst"] is None
        assert rows["Crosstalk at the tones, worst, L→R / R→L"][2] == "— (no signal on IN R)"
    # L reads as it does with both inputs wired
    both = _wired("OUT R±", std)
    B = both["channels"]["L"]
    assert both["channels"]["R"]["noSignal"] is False and not [c for c in both["checks"] if c["level"] == "bad"]
    for k in ("imd", "npr", "level", "tone1", "tone2", "bound", "flatMin", "flatMax", "snr"):
        a, b = L.get(k), B.get(k)
        assert (a is None) == (b is None) and (a is None or abs(a - b) <= 0.05), (k, a, b)


@pytest.mark.parametrize("std", ["SMPTE", "CCIF", "Multitone", "NPR"])
def test_a_device_that_clips_hard_is_not_called_no_signal(std):
    """A real device with very poor NPR (clipping hard, NPR about 7 dB) still has its readings."""
    r = _wired("OUT R±", std, dut_clip_v=0.1, dut_knee=0.98)
    for c in "LR":
        x = r["channels"][c]
        assert x["noSignal"] is False and x["imd"] is not None, (c, x.get("imd"))
    assert not [c for c in r["checks"] if "none of the signal" in c["text"]]


def test_a_sweep_s_steps_with_no_signal_are_left_out_of_the_worst_and_best():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None}, seed=1)
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"fft": 32768, "std": "CCIF", "mode": "Sweep", "step": 10.0, "from": -26.0, "to": -6.0}})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    R = r["channels"]["R"]
    assert R["noSignalSteps"] == len(r["steps"]) and R["noSignal"]
    assert R["worst"] is None and R["best"] is None and R["worstMax"] is None and R["unseenBound"] is None and R["bestUnder"] is None
    assert R["levelAt1pct"] is None
    assert r["summary"].endswith("/ — at worst"), r["summary"]
    assert NO_SIGNAL_R in [c["text"] for c in r["checks"]]
    rows = {row[0]: row for row in readings_rows("imd", r)}
    assert rows["Worst IMD"][2] == "— (no signal)" and rows["Best IMD"][2] == "— (no signal)"


@pytest.mark.parametrize("std", ["Multitone", "NPR"])
@pytest.mark.parametrize("quiet", [True, False])
def test_a_sweep_with_no_signal_at_some_steps_is_not_passed_on_the_steps_read(std, quiet):
    """IN R holds none of the signal at one step of five (the quietest, or the last): R was a plain PASS on the four
    read where the silent step wasn't the last, and 'nothing came back on it' where it was, though four steps read."""
    import dataclasses
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1)
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    orig, rng = qa.record_waveform, np.random.default_rng(7)

    def rec(n, left=None, right=None, **k):
        got = orig(n, left=left, right=right, **k)
        x = right if right is not None else left
        pk = float(np.max(np.abs(x))) if x is not None else 0.0
        if (pk < 0.12) if quiet else (pk > 0.5):
            got = dataclasses.replace(got, right=1e-7 * rng.standard_normal(len(got.right)))
        return got
    qa.record_waveform = rec
    s = ST.validate_patch(ST.defaults(), {"imd": {"fft": 32768, "std": std, "mode": "Sweep", "step": 5.0, "from": -26.0, "to": -6.0},
                                          "limits": {"on": True, "imd": -60.0}})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    R = r["channels"]["R"]
    assert R["noSignalSteps"] == 1 and len(r["steps"]) == 5 and R["worst"] is not None and R["worst"] < -60.0
    words = "R: none of the signal played was on this input at 1 of 5 steps, so the sweep's worst isn't known and R is not judged."
    v = E.verdict("imd", r, {"imd": -60.0, "on": True})
    assert v["perChannel"] == {"L": True} and v["unsure"] == {"R": words}, v
    assert words in [c["text"] for c in r["checks"] if c["level"] == "warn"]
    # the steps read already over the limit: a fail, the worst at least that
    v = E.verdict("imd", r, {"imd": R["worst"] - 3.0, "on": True})
    assert v["perChannel"]["R"] is False and v["lowerBound"].get("R") is True and "R" not in (v.get("unsure") or {}), v


def test_a_sweep_with_no_signal_at_every_step_says_nothing_came_back_once():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None}, seed=1)
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"fft": 32768, "std": "Multitone", "mode": "Sweep", "step": 10.0, "from": -26.0, "to": -6.0},
                                          "limits": {"on": True, "imd": -60.0}})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    v = E.verdict("imd", r, {"imd": -60.0, "on": True})
    assert v["perChannel"] == {"L": True} and v["unsure"] == {"R": "R: nothing came back on it, so R is not judged."}, v
    assert not [c for c in r["checks"] if "nothing came back" in c["text"]] and NO_SIGNAL_R in [c["text"] for c in r["checks"]]


def test_smpte_offers_rp_120_s_own_reach_and_names_whose_the_750_hz_is():
    """'Standard' read SMPTE's pairs to 750 Hz 'as RP120's demodulator reads them'; RP 120-2005 (clause 3) gives its
    meter about 10 to 400 Hz, and the 750 Hz is Audio Precision's. RP 120's reach is a choice: the pairs to 400 Hz."""
    assert I.spec("SMPTE", {"maxOrder": "RP 120 (to 400 Hz)"}, f1=60.06)["max_order"] == 7
    assert I.spec("SMPTE", {"maxOrder": "RP 120 (to 400 Hz)"}, f1=49.805)["max_order"] == 9
    assert I.spec("SMPTE", {"maxOrder": "Standard"}, f1=60.06)["max_order"] == 13
    assert I.spec("DIN", {"maxOrder": "RP 120 (to 400 Hz)"})["max_order"] == 3          # SMPTE's alone: DIN reads its own
    ST.validate_patch(ST.defaults(), {"imd": {"maxOrder": "RP 120 (to 400 Hz)"}})
    r, _ = run(qa_with(distortion=(0.01, 0.01)), std="SMPTE", level=-6.0, maxOrder="RP 120 (to 400 Hz)")
    assert r["maxOrder"] == 7 and len(r["channels"]["L"]["products"]) == 12
    assert max(p["hz"] for p in r["channels"]["L"]["products"]) < 7000 + 400 + 5
    import json
    from pathlib import Path
    help_ = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["imd_orders"]["paras"]
    help_ = " ".join(help_)
    assert "RP120’s demodulator" not in help_ and "Audio Precision’s SMPTE" in help_ and "RP 120-2005" in help_
