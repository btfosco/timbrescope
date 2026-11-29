"""Common-mode rejection: two passes with a rewiring between, against a simulated input that rejects 80 dB at low
frequencies and less above 1 kHz, by a central difference's slope (6 dB an octave at first, sin(wT)/(wT) of that higher up)."""
import math
import re
import time

import numpy as np

import pytest

from app import engine as E
from app import cmrr as CM  # noqa: I100  (the engine first: it registers the measurement modules)
from app import settings as ST
from app.controller import ApiError, Controller
from app.readings import readings_rows
from app.store import Store
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def run(cmrr_db=80.0, **g):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    fake.cmrr_db_1k = cmrr_db
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"cmrr": dict({"pts": "1", "fft": 16384, "level": -6.0}, **g)})
    asked = []

    def pause(text, info):
        asked.append((text, info))
        fake.cm_wired = True                       # the person at the bench rewires the input
        qa.arm(ST.CEILING_DBV, output="balanced")
    raw = CM.acquire(E.Ctx(qa, s, pause=pause))
    return raw, CM.analyse(raw, s), asked, s


def test_the_rejection_and_its_fall_with_frequency():
    raw, r, asked, s = run()
    assert len(asked) == 1 and "Tie the two legs" in asked[0][0] and "BNC tee on OUT L+" in asked[0][0] and "IN L+ and IN L−" in asked[0][0] and asked[0][1]["measurement"] == "cmrr"
    assert r["cmDriveDb"] == pytest.approx(-6.02, abs=0.01)
    L = r["channels"]["L"]
    # the simulated input lets a voltage on both legs through 80 dB down at low frequencies
    assert L["at60"]["db"] == pytest.approx(80.0, abs=0.5)
    wt = 2 * math.pi * 10000 / 48000
    at10k = 80.0 - 20 * math.log10(math.hypot(1.0, 10.0 * math.sin(wt) / wt))
    assert L["at10k"]["db"] == pytest.approx(at10k, abs=0.7)
    assert L["worst"]["hz"] > 8000 and L["worst"]["db"] < L["at1k"]["db"] < L["at60"]["db"]
    g = r["graph"]
    assert len(g["f"]) == len(g["L"]["cmrr"]) == len(g["L"]["floor"]) and all(abs(v) < 0.05 for v in g["L"]["gainDiff"])
    rows = readings_rows("cmrr", r)
    assert rows[0][0] == "CMRR, lowest" and " at " in rows[0][1] and any(row[0] == "At 1 kHz" for row in rows)
    assert E.verdict("cmrr", r, {}) is None
    pytest.importorskip("matplotlib")
    from app import plots
    assert plots.render_png("cmrr", r, s, width=500, height=260)[:4] == b"\x89PNG"


def test_a_rejection_under_the_floor_reads_more_than():
    raw, r, asked, s = run(cmrr_db=160.0)
    L = r["channels"]["L"]
    assert L["worst"] is None and L["floorWorst"] > 100 and L["at1k"]["db"] is None and L["at1k"]["floor"] > 100
    assert "more than" in r["summary"] and readings_rows("cmrr", r)[0][1].startswith("more than")
    # channels-r1-2, r1-3: a mark between two tones under the noise is no mixed pair, and its bound is rounded down
    assert not L["at1k"]["mixed"]
    row = [x for x in readings_rows("cmrr", r) if x[0] == "At 1 kHz"][0]
    assert row[1] == f"more than {math.floor(L['at1k']['floor'] + 1e-9):.0f} dB"


def test_not_rewired_says_so():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"cmrr": {"pts": "1", "fft": 8192}})
    r = CM.analyse(CM.acquire(E.Ctx(qa, s, pause=lambda text, info: qa.arm(ST.CEILING_DBV, output="balanced"))), s)
    assert r["channels"]["L"]["worst"]["db"] == pytest.approx(-6.0, abs=0.2)
    assert any("was the input rewired" in c["text"] for c in r["checks"])
    with pytest.raises(E.MeasureError):
        CM.acquire(E.Ctx(qa, s))                    # nobody to ask


def test_through_the_app_it_waits_then_withdraws_the_hookup(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Test")
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.patch_settings({"cmrr": {"pts": "1", "fft": 8192}})
        with pytest.raises(ApiError):
            c.run_sequence(["thd", "cmrr"])          # it stops for a rewiring: on its own
        job = c.run("cmrr")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and c.job_info(job["id"])["state"] != "waiting":
            time.sleep(0.01)
        j = c.job_info(job["id"])
        assert j["state"] == "waiting" and "Tie the two legs" in j["prompt"]["text"] and not c.status()["armed"]
        c.continue_job(job["id"], by="test: rewired")
        j = c.wait_job(job["id"], 60)
        assert j["state"] == "done", j
        r = c.results("cmrr")["results"]
        assert r["channels"]["L"]["at1k"]["db"] > 70                 # the demo rewired itself
        assert c.hookup is None and not c.qa.transport.cm_wired       # the wiring changed: confirm again; the demo put back
    finally:
        c.shutdown()


def test_the_floor_is_a_bound_with_the_threshold_on_it_and_tones_leave_the_mains():
    """A38, A39: the floor left the detection threshold out (6 dB), and a tone on the mains read hum as the common mode."""
    raw, r, asked, s = run(cmrr_db=160.0)
    L = r["channels"]["L"]
    assert L["worst"] is None and L["counted"] == 0 and L["floorWorst"] > 100
    assert r["summary"].startswith("CMRR, lowest: L more than") and readings_rows("cmrr", r)[0][1].startswith("more than")
    # the bound is 6 dB under the floor alone (the tone counts only 3 x its floor over it)
    fs, n = raw.fs, int(s["cmrr"]["fft"])
    st = raw.meta["steps"][0]
    pd, _ = CM._tone(raw.arrays["L1"][0].astype(float), st["f"], fs)
    pc, nc = CM._tone(raw.arrays["L2"][0].astype(float), st["f"], fs)
    plain = (10 * math.log10(pd) - st["dbv"]) - (10 * math.log10(nc) - (st["dbv"] + r["cmDriveDb"]))
    tests = len(raw.meta["steps"]) * len(raw.meta.get("channels") or "LR")
    from app import xtalk as XT
    widen = (1 + XT.need(st["f"], fs, n, tests)) * XT.allowance(st["f"], fs, n)   # the threshold and the floor's scatter
    assert r["graph"]["L"]["floor"][0] == pytest.approx(plain - 10 * math.log10(widen), abs=0.11)
    raw2, r2, _, s2 = run(cmrr_db=80.0, start=40.0, stop=90.0, pts="6")      # tones around 60 Hz: the mains multiple is left
    assert raw2.meta["moved"] or raw2.meta["dropped"]
    assert all(abs(st["f"] / (raw2.fs / int(s2["cmrr"]["fft"])) - h) >= E.MAINS_CLEAR_BINS
               for st in raw2.meta["steps"] for h in E.mains_bins(60.0, raw2.fs, int(s2["cmrr"]["fft"])))


def test_at_marks_interpolate_between_tones_and_the_gate_is_nine_db():
    """A96: 'At 1 kHz' was the 1.25 kHz tone; A95, channels2-11: a tone counts clear of its floor by Crosstalk's gate."""
    from app import xtalk as XT
    assert XT.TONE_FALSE == 1e-3                                                # the gate: one noise-made tone in a thousand runs
    raw, r, asked, s = run(cmrr_db=80.0)                                        # one tone an octave: no tone at 1 kHz itself
    L = r["channels"]["L"]
    at = L["at1k"]
    assert at is not None and at["tones"] and at["tones"][0] < 1000.0 < at["tones"][1]
    f = np.array(r["graph"]["f"])
    db = np.array([v if v is not None else np.nan for v in r["graph"]["L"]["cmrr"]])
    i, j = int(np.searchsorted(f, 1000.0)) - 1, int(np.searchsorted(f, 1000.0))
    assert min(db[i], db[j]) - 0.01 <= at["db"] <= max(db[i], db[j]) + 0.01


def test_a_mark_between_a_counted_tone_and_an_uncounted_one_holds_the_counted_reading(monkeypatch):
    """channels-1: 'At 1 kHz' between 632.8 Hz (uncounted, more than 121 dB) and 1259.8 Hz (counted, 110 dB) read
    'more than 121 dB' where the truth between them is about 114 dB: the bound is now the smaller of the uncounted
    tone's bound and the counted tone's reading."""
    F = [316.4, 632.8, 1259.8, 2519.5]
    table = {(1, f): (1.0, 1e-14) for f in F}
    table.update({(2, 316.4): (5e-13, 1e-13), (2, 632.8): (5e-13, 1e-13), (2, 1259.8): (1e-11, 1e-13), (2, 2519.5): (4e-11, 1e-13)})
    monkeypatch.setattr(CM, "_tone", lambda x, f, fs: table[(int(round(float(x[0]))), f)])
    arr = lambda k: np.full((len(F), 32768), float(k), dtype=np.float32)
    raw = E.Raw("cmrr", 48000, {"L1": arr(1), "L2": arr(2)},
                {"channels": "L", "dbv": 0.0, "steps": [{"f": f, "dbv": 0.0, "range1": 0, "range2": 0, "overloaded": False} for f in F],
                 "out_wiring": "unbalanced", "in_wiring": "balanced", "cm_drive_db": 0.0, "load_ohms": 0.0, "moved": [],
                 "method": "Balanced source", "passes": 2, "retaken": [], "missing": []})
    r = CM.analyse(raw, ST.defaults())
    from app import xtalk as XT
    b = 130.0 - 10 * math.log10((1 + XT.need(632.8, 48000, 32768, 4)) * XT.allowance(632.8, 48000, 32768))
    assert r["graph"]["L"]["cmrr"][:3] == [None, None, 110.0] and r["graph"]["L"]["floor"][1] == pytest.approx(b, abs=0.06)
    at = r["channels"]["L"]["at1k"]
    assert at["db"] is None and at["floor"] == 110.0
    # channels-r1-2: the bound is the counted reading, so the words don't say the leak at 1 kHz is under the noise
    assert at["mixed"]
    assert [row for row in readings_rows("cmrr", r) if row[0] == "At 1 kHz"] == [
        ["At 1 kHz", "more than 110 dB (a bound: the leak at one tone beside it is below the noise)", "—"]]


def test_a_mark_bound_from_a_counted_reading_is_rounded_down(monkeypatch):
    """channels-r1-3: 'At 10 kHz' between 5021.5 Hz (uncounted) and 10025.4 Hz (counted, 110.59 dB) read 'more than
    111 dB', 0.4 dB over the truth: a bound is rounded outward, down for 'more than'."""
    F = [2519.5, 5021.5, 10025.4, 19998.0]
    table = {(1, f): (1.0, 1e-14) for f in F}
    table.update({(2, 2519.5): (5e-13, 1e-13), (2, 5021.5): (5e-13, 1e-13), (2, 10025.4): (10 ** (-110.59 / 10), 1e-13),
                  (2, 19998.0): (4e-12, 1e-13)})
    monkeypatch.setattr(CM, "_tone", lambda x, f, fs: table[(int(round(float(x[0]))), f)])
    arr = lambda k: np.full((len(F), 32768), float(k), dtype=np.float32)
    raw = E.Raw("cmrr", 48000, {"L1": arr(1), "L2": arr(2)},
                {"channels": "L", "dbv": 0.0, "steps": [{"f": f, "dbv": 0.0, "range1": 0, "range2": 0, "overloaded": False} for f in F],
                 "out_wiring": "unbalanced", "in_wiring": "balanced", "cm_drive_db": 0.0, "load_ohms": 0.0, "moved": [],
                 "method": "Balanced source", "passes": 2, "retaken": [], "missing": []})
    r = CM.analyse(raw, ST.defaults())
    at = r["channels"]["L"]["at10k"]
    assert at["db"] is None and at["mixed"] and at["floor"] == pytest.approx(110.59, abs=0.001)
    row = [x for x in readings_rows("cmrr", r) if x[0] == "At 10 kHz"][0]
    assert row[1].startswith("more than 110 dB (a bound")                         # whole dB, rounded down (outward)


def _near_floor_run(monkeypatch, near):
    """A common-mode pass whose readings are exact: 'near' maps tone to its common-mode power (the differential tone 1,
    every floor 1e-13, -130 dB); the other tones read 1e-16, uncounted."""
    F = [316.4, 632.8, 1259.8, 2519.5]
    table = {(1, f): (1.0, 1e-14) for f in F}
    table.update({(2, f): (near.get(f, 1e-16), 1e-13) for f in F})
    monkeypatch.setattr(CM, "_tone", lambda x, f, fs: table[(int(round(float(x[0]))), f)])
    arr = lambda k: np.full((len(F), 32768), float(k), dtype=np.float32)
    raw = E.Raw("cmrr", 48000, {"L1": arr(1), "L2": arr(2)},
                {"channels": "L", "dbv": 0.0, "steps": [{"f": f, "dbv": 0.0, "range1": 0, "range2": 0, "overloaded": False} for f in F],
                 "out_wiring": "unbalanced", "in_wiring": "balanced", "cm_drive_db": 0.0, "load_ohms": 0.0, "moved": [],
                 "method": "Balanced source", "passes": 2, "retaken": [], "missing": []})
    return CM.analyse(raw, ST.defaults())


def test_the_lowest_near_the_floor_is_a_bound_at_its_lower_edge(monkeypatch):
    """channels2-16 (the mirror of Crosstalk's worst): the lowest counted rejection 12 dB over its floor is the truth
    less the largest noise excursion of the tones read; printed to the reading and the tone it fell at, it said more
    than it knows. It is 'more than' the reading's lower 99.9 % edge, whole dB rounded down, at no one tone."""
    from app import xtalk as XT
    r = _near_floor_run(monkeypatch, {1259.8: 10 ** (-118.0 / 10)})
    w = r["channels"]["L"]["worst"]
    q = XT._need(XT.floor_bins(1259.8, 48000, 32768), 1)
    edge = math.floor(-10 * math.log10((math.sqrt(10 ** (-118.0 / 10)) + math.sqrt(q * 1e-13)) ** 2))
    assert w["bound"] and w["nearFloor"] and w["db"] == edge and w["reading"] == pytest.approx(118.0, abs=0.01)
    assert f"L more than {edge} dB (near the floor: one reading, within about ±2 dB)" in r["summary"], r["summary"]
    row = [x for x in readings_rows("cmrr", r) if x[0] == "CMRR, lowest"][0]
    assert row[1] == f"more than {edge} dB (near the floor: one reading, within about ±2 dB)"
    # well over its floor (26 dB) the lowest stays a figure at its tone
    r = _near_floor_run(monkeypatch, {1259.8: 10 ** (-104.0 / 10)})
    w = r["channels"]["L"]["worst"]
    assert not w["bound"] and w["db"] == pytest.approx(104.0, abs=0.01) and w["hz"] == 1259.8


def test_a_lowest_no_one_tone_stands_clear_of_is_a_bound_at_no_tone(monkeypatch):
    """b18-cmrr-lowest (Crosstalk's rule, xtalk noneClear): a flat rejection some 26 dB over the floor, every tone alike:
    the lowest of the readings is the truth less the largest noise excursion, at a tone that is only where the noise took
    away, and was printed as a figure at that tone. It is 'more than' the lowest of the readings' lower 99.9 % edges,
    whole dB rounded down, said as no one tone standing clear, with the scatter; a lowest that stands clear keeps its
    figure and its tone."""
    from app import xtalk as XT
    levels = {316.4: 104.0, 632.8: 104.3, 1259.8: 103.8, 2519.5: 104.1}
    r = _near_floor_run(monkeypatch, {f: 10 ** (-db / 10) for f, db in levels.items()})
    w = r["channels"]["L"]["worst"]
    edge = math.floor(min(-10 * math.log10((math.sqrt(10 ** (-db / 10)) + math.sqrt(XT._need(XT.floor_bins(f, 48000, 32768), 1) * 1e-13)) ** 2)
                          for f, db in levels.items()))
    assert w["bound"] and w.get("noneClear") and not w.get("nearFloor") and w["db"] == edge, w
    assert w["reading"] == pytest.approx(103.8, abs=0.01) and w["counted"] == 4 and w["spread"] == 0.6, w
    words = f"more than {edge} dB (no one tone stands clear: the lowest of 4 readings, each within about ±0.6 dB)"
    assert f"L {words}" in r["summary"], r["summary"]
    assert [x for x in readings_rows("cmrr", r) if x[0] == "CMRR, lowest"][0][1] == words
    # one tone 14 dB under the rest stands clear of them: a figure at its tone
    r = _near_floor_run(monkeypatch, {f: 10 ** (-(90.0 if f == 1259.8 else db) / 10) for f, db in levels.items()})
    w = r["channels"]["L"]["worst"]
    assert not w["bound"] and w["db"] == pytest.approx(90.0, abs=0.01) and w["hz"] == 1259.8


def test_the_summary_names_each_input():
    """channels-11: 'CMRR, lowest: 110.6 dB at 10 kHz / 110.1 dB at 10 kHz' named neither input."""
    raw, r2, asked, s = run(cmrr_db=80.0)
    assert r2["channelsPlayed"] == "LR"
    assert re.match(r"CMRR, lowest: L \d+\.\d dB at [\d.]+ k?Hz / R \d+\.\d dB at [\d.]+ k?Hz", r2["summary"]), r2["summary"]
    from app import report as RP
    assert RP._figure({"meas": "cmrr", "results": r2, "settings": s, "id": "r0001"})[1].count(" dB") == 2   # both in the report's figure
    raw.meta["channels"] = "L"                                                  # one input played: named too
    assert CM.analyse(raw, s)["summary"].startswith("CMRR, lowest: L ")


def test_the_imbalance_prompt_names_a_leg_of_each_channel():
    """channels-12: with a device and both channels, the prompt named one '+ leg (XLR pin 2)' and 'the tee', though two
    tees feed two inputs; a channel left without the resistor reads the balanced figure again."""
    # (the legs named by what they do, the pins as on an XLR: the device's connector isn't known)
    t = CM.imbalance_text("+", "device", "LR")
    assert ("the cable from the left channel's tee to the device's left input's + leg (pin 2 on an XLR)" in t
            and "the cable from the right channel's tee to the device's right input's + leg (pin 2 on an XLR)" in t
            and "the − legs fed straight from their tees" in t)
    assert CM.imbalance_text("−", "device", "LR").count("(pin 3 on an XLR)") == 2
    assert "the device's + leg (pin 2 on an XLR)" in CM.imbalance_text("+", "device", "L")         # one channel
    t = CM.imbalance_text("+", "none", "LR")
    assert "the left channel's tee to IN L+" in t and "the right channel's tee to IN R+" in t


def test_the_help_points_to_the_method_for_the_iec_imbalance():
    """channels-13: the help said to add the 10 ohm resistor yourself; Method IEC 60268-3, 10 Ω imbalance runs it."""
    import json
    from pathlib import Path
    help_ = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    text = " ".join(help_["topics"]["cmrr"]["paras"])
    assert "add the resistor yourself" not in text and "usually credited" not in text and "Method IEC 60268-3, 10 Ω imbalance runs" in text


def _hum_run(hum, mains, **g):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=hum)
    fake.cmrr_db_1k = 110.0
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"noise": {"mains": mains}, "cmrr": dict({"level": -10.0}, **g)})

    def pause(text, info):
        fake.cm_wired = True
        qa.arm(ST.CEILING_DBV, output="balanced")
    return CM.analyse(CM.acquire(E.Ctx(qa, s, pause=pause)), s)


def test_a_device_s_hum_beside_a_tone_isn_t_read_as_the_common_mode_tone():
    """channels2-3 (n01): humming 100 uV at 100 Hz with Mains 50 Hz, an input of 110 dB read 88.9 dB at the tone moved
    to 105 Hz, the hum in its lobe."""
    r = _hum_run([(100.0, 1e-4), (50.0, 3e-5)], 50)
    g = r["graph"]
    for c in "LR":
        near = [(f, v, fl) for f, v, fl in zip(g["f"], g[c]["cmrr"], g[c]["floor"]) if 80.0 < f < 120.0]
        # within 1 dB of the input's 110 dB, or a 'more than' bound no higher than that
        assert near and all(abs(v - 110.0) < 1.0 if v is not None else fl is not None and fl < 111.0 for f, v, fl in near), near
        assert not 80.0 < r["channels"][c]["worst"]["hz"] < 120.0          # the lowest is the input's own fall at the top


def test_a_mains_setting_the_hum_contradicts_is_said_and_its_tones_are_bounds():
    """channels2-14 (p23): a 50 Hz device (hum at 50, 100, 150 Hz) with Mains 60 Hz read 83.9 dB at 99.6 Hz on an input
    of 110 dB."""
    r = _hum_run([(50.0, 3e-6), (100.0, 1e-5), (150.0, 2e-6)], 60)
    assert any(c["level"] == "warn" and "multiples of 50 Hz, but Mains is set to 60 Hz" in c["text"] for c in r["checks"])
    g = r["graph"]
    for c in "LR":
        i = min(range(len(g["f"])), key=lambda j: abs(g["f"][j] - 99.6))
        assert abs(g["f"][i] - 99.6) < 0.1 and g[c]["cmrr"][i] is None and g[c]["floor"][i] is not None
        w = r["channels"][c]["worst"]
        assert w is None or w["hz"] > 1000.0 or (w["bound"] and w["db"] < 90.0)          # a 'more than' at most what it read
    assert "(a bound: the hum there)" in r["summary"]
    r = _hum_run([(50.0, 3e-6), (100.0, 1e-5), (150.0, 2e-6)], 50)
    assert not any("Mains is set to" in c["text"] for c in r["checks"])


def test_a_few_steps_still_tell_the_device_s_hum_from_the_common_mode_tone():
    """channels2-3-again (q03): From 80 To 125 Hz, ISO 1/3 octave (3 tones), Mains 50, hum at 100 Hz on an input of
    110 dB: the tone moved to 90.8 Hz read 108.9 dB (100 uV) and 94.0 dB (1 mV), the hum in its lobe."""
    for hv in (1e-4, 1e-3):
        r = _hum_run([(100.0, hv), (50.0, hv / 3)], 50, pts="ISO3", start=80.0, stop=125.0)
        g = r["graph"]
        assert len(g["f"]) == 3
        for c in "LR":
            i = min(range(3), key=lambda j: abs(g["f"][j] - 90.82))
            assert g[c]["cmrr"][i] is None and g[c]["floor"][i] is not None and g[c]["floor"][i] < 111.0, g[c]
            assert any(abs(f - 90.82) < 0.01 for f in g[c]["hum"])
        assert any("read no more than the hum beside it puts there" in x["text"] for x in r["checks"]), r["checks"]


def test_a_mark_beside_a_tone_the_other_mains_hum_made_a_bound_says_the_hum():
    """channels-04-b6-1 (q02): a device humming at 60 Hz multiples with Mains 50 Hz: the 63 Hz tone read that hum and is
    a bound, and the At 50 Hz mark beside it said the leak at a tone beside it was below the noise."""
    r = _hum_run([(60.0, 1e-4), (120.0, 3e-5), (180.0, 1e-5)], 50, pts="ISO3", fft=32768)
    for c in "LR":
        x = r["channels"][c]["at50"]
        assert x and x["db"] is None and x.get("hum") is True, x
    rows = {row[0]: row for row in readings_rows("cmrr", r)}
    assert "(a bound: the hum at a tone beside it)" in rows["At 50 Hz"][1] and "below the noise" not in rows["At 50 Hz"][1], rows["At 50 Hz"]


def test_moved_tones_stay_in_order_and_the_marks_read_between_their_neighbours():
    """channels2-13 (p30): at 48 kHz on 8192 points, ISO 1/3 octave, the moved tones left the list out of order and
    'At 50 Hz' was read between 29.3 and 87.9 Hz."""
    raw, r, _, s = run(cmrr_db=80.0, pts="ISO3", fft=8192)
    f = r["graph"]["f"]
    assert f == sorted(set(f))
    for st in raw.meta["steps"]:
        k = st["f"] / (raw.fs / 8192)
        assert all(abs(k - h) >= E.MAINS_CLEAR_BINS for h in E.mains_bins(60.0, raw.fs, 8192))
    at = r["channels"]["L"]["at50"]
    j = [i for i, x in enumerate(f) if x > 50.0][0]
    if any(f[j - 1] < x < f[j] for x in raw.meta["dropped"]):
        assert at is None                              # 23.4 to 398 Hz with the tones between left out: not read across that
    else:
        assert at["tones"] == [f[j - 1], f[j]]
    raw2, r2, _, _ = run(cmrr_db=80.0, pts="ISO3", fft=32768)                 # room for every tone: read between its neighbours
    f2 = r2["graph"]["f"]
    j = [i for i, x in enumerate(f2) if x > 50.0][0]
    assert f2 == sorted(set(f2)) and not raw2.meta["dropped"] and r2["channels"]["L"]["at50"]["tones"] == [f2[j - 1], f2[j]]
    assert raw.meta["dropped"] and any(c["text"].startswith(f"{len(raw.meta['dropped'])} tones left out: no bin between their neighbours")
                                       for c in r["checks"])


def test_a_stored_run_without_hum_on_its_marks_still_blames_the_hum_in_the_report():
    """channels-f04-b9-1: a run stored before the marks carried 'hum' (the 63 Hz tone read the 60 Hz family's hum, Mains
    50): the window read the graph's hum lists and said the hum at a tone beside it, while the report, CSV and compare
    said the leak at one tone beside it was below the noise."""
    import copy
    r = _hum_run([(60.0, 1e-4), (120.0, 3e-5), (180.0, 1e-5)], 50, pts="ISO3", fft=32768)
    old = copy.deepcopy(r)
    for c in "LR":
        for v in old["channels"][c].values():
            if isinstance(v, dict):
                v.pop("hum", None)
    rows = {row[0]: row for row in readings_rows("cmrr", old)}
    for c in (1, 2):
        assert "(a bound: the hum at a tone beside it)" in rows["At 50 Hz"][c] and "below the noise" not in rows["At 50 Hz"][c], rows["At 50 Hz"]
