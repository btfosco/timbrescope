"""The analyzer's own readings kept as a baseline by "Check the analyzer", and results set against them."""
import pytest

from app import baseline as BL
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

BY = "the test"


def controller(tmp_path, name="Baseline", **fake_kw):
    make = (lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)) if fake_kw else None
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project(name)
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}})
    c.connect()
    return c


def run(c, what, recipe=False):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
    job = c.run_recipe(what) if recipe else c.run(what)
    j = c.wait_job(job["id"], timeout=120)
    assert j["state"] == "done", j
    return j


def test_what_the_analyzer_itself_reads():
    base = {"floors": {"0": {"L": {"flat": -111.0, "a": -113.5}}, "18": {"L": {"flat": -100.0, "a": -102.0}}},
            "thd": {"L": {"thd": -116.0}}}
    assert BL.own_thdn(base, 0.0, 0, "L") == pytest.approx(-109.8, abs=0.1)          # its noise and its distortion, as powers
    # the generator's own noise at its level and output range, where the check read it (D2): measured on +8 and +18,
    # estimated under the inputs' floor on -12 and -2 (the attenuator's step off the nearest measured, never under -124)
    base2 = dict(base, outputs={"18": {"L": {"total": -98.0, "alone": -98.3}}, "8": {"L": {"total": -106.0, "alone": -106.7}},
                                "-2": {"L": {"total": -111.0, "alone": None}}, "-12": {"L": {"total": -111.5, "alone": None}}})
    assert BL.outputs_noise(base2, 18, "L") == (-98.3, False) and BL.outputs_noise(base2, -2, "L") == (pytest.approx(-116.7), True)
    assert BL.outputs_noise(base2, -12, "L") == (pytest.approx(-124.0), True) and BL.outputs_noise(base, 8, "L") is None
    # a 5 mV phono level from the generator on its -12 dBV range: the generator's -124 dBV against -46 dBV is -78 dB,
    # which the inputs' floor against the device's output never showed
    assert BL.own_thdn(base2, 0.0, 0, "L", gen_dbv=-46.0, out_range=-12) == pytest.approx(-78.0, abs=0.1)
    assert BL.own_thdn(base2, 0.0, 0, "L", gen_dbv=0.0, out_range=8) == pytest.approx(-105.0, abs=0.3)
    # the driver's waits from the unit's figures: cautious until measured, the measured time with a margin after
    assert BL.settle_wait("Measured", None) == BL.SETTLE_UNMEASURED_S and BL.settle_wait(0.3, {"release": 2.0}) == 0.3
    assert BL.settle_wait("Measured", {"release": 0.6}) == pytest.approx(0.9) and BL.settle_wait("Measured", {"release": 0.05}) == BL.SETTLE_MIN_S
    assert BL.relock_wait("Measured", None) == 45.0 and BL.relock_wait("Measured", {"relock": 40.0}) == 60.0 and BL.relock_wait(20, {"relock": 40.0}) == 20.0
    u = BL.unit_of({"48000|balanced": {"at": "2", "rate": 48000, "wiring": "balanced", "release": 0.4, "loopbackDelayFrames": 46.31, "relock": 30.0},
                    "96000|balanced": {"at": "3", "rate": 96000, "wiring": "balanced", "release": 0.5, "loopbackDelayFrames": 46.49, "settle": {"0": 2.0}}}, 48000, "balanced")
    assert u["loopbackDelayFrames"] == 46.31 and u["relock"] == 30.0 and u["release"] == 0.5 and u["settle"] == {"0": 2.0}       # the rate's own delay; the newest release
    assert BL.own_thdn(base, -40.0, 0, "L") == pytest.approx(-71.0, abs=0.05)        # a small signal: the noise is all of it
    assert BL.own_thdn(base, 10.0, 18, "L") == pytest.approx(-109.0, abs=0.1) and BL.own_thdn(base, 0.0, 6, "L") is None
    noise = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 18, "channels": {"L": {"unweighted": -97.0, "a": -99.5}}}
    o = BL.against("noise", noise, base)
    # (each channel says whether the rule is true of it: its own margin, unrounded)
    assert o["channels"]["L"] == {"own": -100.0, "above": 3.0, "alone": -100.0, "close": True, "same": False} and o["close"] and not o["same"]
    assert "only 3.0 dB above" in o["text"] and "+18 dBV range" in o["text"] and "lower input range" in o["text"]
    o = BL.against("noise", dict(noise, weighting="A"), base)
    assert o["what"] == "A-weighted noise" and o["channels"]["L"]["above"] == 2.5
    o = BL.against("noise", dict(noise, channels={"L": {"unweighted": -99.8}}), base)
    assert o["same"] and "can't be told" in o["text"] and o["channels"]["L"]["alone"] is None
    o = BL.against("noise", dict(noise, channels={"L": {"unweighted": -60.0}}), base)
    assert not o["close"] and o["text"].startswith("40 dB above the analyzer's own")
    assert BL.against("noise", dict(noise, band=[20.0, 80000.0]), base) is None and BL.against("fr", noise, base) is None
    thd = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0, "channels": {"L": {"thdn": -60.0, "level": -40.0}}}
    o = BL.against("thd", thd, base)
    assert o["channels"]["L"]["own"] == -71.0 and o["channels"]["L"]["above"] == 11.0 and "about -71.0 dB" in o["text"]
    assert BL.against("thd", dict(thd, weighting="A"), base) is None


def test_a_reading_nearer_the_analyzers_own_than_three_times_is_partly_the_analyzers():
    """One margin for the analyzer's own, the DAC side's: the three-times rule, 20 lg 3 = 9.54 dB [AES17 5.2.11,
    Table 2 note (1)]. 7 and 9 dB above it are partly the analyzer's, 10 dB is the device's; the figures (the
    analyzer's own, how far above it, the device alone) are the same whatever the margin."""
    import math
    from dac import thresholds as DT
    assert BL.THREE_TIMES_DB is DT.THREE_TIMES_DB and not hasattr(BL, "CLOSE_DB")       # one constant, one source
    base = {"floors": {"0": {"L": {"flat": -100.0, "a": -102.0}}}, "thd": {"L": {"thd": -116.0}}}
    noise = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0}
    for above, close in ((7.0, True), (9.0, True), (9.5, True), (9.6, False), (10.0, False)):
        v = -100.0 + above
        o = BL.against("noise", dict(noise, channels={"L": {"unweighted": v}}), base)
        alone = round(10 * math.log10(10 ** (v / 10) - 10 ** (-100.0 / 10)), 1) if above < 10 else None
        assert o["channels"]["L"] == {"own": -100.0, "above": above, "alone": alone, "close": close, "same": False}, (above, o)
        assert o["close"] is close and not o["same"] and o["least"] == above, (above, o)
        if close:
            assert o["text"] == (f"Noise is only {above:.1f} dB above the analyzer's own (-100.0 dBV on the 0 dBV range), "
                                 "short of three times it (9.54 dB): part of what is read is the analyzer's."), o["text"]
        else:
            # to a tenth while the device alone is given beside it (under 10 dB), whole decibels from there up
            said = f"{above:.1f}" if above < BL.ALONE_UNDER_DB else f"{above:.0f}"
            assert o["text"] == f"{said} dB above the analyzer's own (-100.0 dBV on the 0 dBV range).", o["text"]
    # THD+N: its own worked out from the floor under a tone at -29 dBV and the distortion (-71.0 dB here); no device alone
    thd = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0}
    for above, close in ((7.0, True), (9.0, True), (10.0, False)):
        o = BL.against("thd", dict(thd, channels={"L": {"thdn": -71.0 + above, "level": -29.0}}), base)
        assert o["channels"]["L"] == {"own": -71.0, "above": above, "alone": None, "close": close, "same": False} and o["close"] is close, (above, o)
        assert ("part of what is read is the analyzer's" in o["text"]) is close and ("about -71.0 dB" in o["text"])


MARGINS = ((BL.THREE_TIMES_DB - 0.001, True, 9.5), (BL.THREE_TIMES_DB, False, 9.6), (9.545, False, 9.6),
           (9.55, False, 9.6), (9.44, True, 9.4))      # (the margin itself, partly the analyzer's, as shown)


def test_the_rule_is_judged_on_the_margin_itself_and_the_figure_shown_never_crosses_it(monkeypatch):
    """The three-times rule is applied to the unrounded margin, as dac.standing applies it; the figure shown is to a
    tenth, on the margin's own side of the rule: just at or over 9.54 dB is shown 9.6, never 9.5. The API's above and
    least, the sentence and the headline say the same figure."""
    from app import headline as HL
    base = {"floors": {"0": {"L": {"flat": 0.0, "a": 0.0}}}, "thd": {"L": {"thd": -200.0}}}
    for m, close, shown in MARGINS:
        o = BL.against("noise", {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0,
                                 "channels": {"L": {"unweighted": m}}}, base)
        assert o["close"] is close and not o["same"] and o["channels"]["L"]["above"] == shown and o["least"] == shown, (m, o)
        assert o["channels"]["L"]["alone"] is not None
        assert o["text"].startswith((f"Noise is only {shown:.1f} dB above" if close else f"{shown:.1f} dB above")), (m, o["text"])
        h = HL.headline("noise", {"weighting": "None", "channels": {"L": {"rms": m, "humShare": 0.0}}}, o)["text"]
        assert (f"Only {shown:.1f} dB above the analyzer’s own noise" in h) is close and ("Only 9.6" not in h), (m, h)
    monkeypatch.setattr(BL, "own_thdn", lambda *a, **k: 0.0)            # the analyzer's own THD+N, exactly 0 dB here
    for m, close, shown in MARGINS:
        o = BL.against("thd", {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0,
                               "channels": {"L": {"thdn": m, "level": 0.0}}}, base)
        assert o["close"] is close and o["channels"]["L"]["above"] == shown and o["least"] == shown, (m, o)
        assert (f"THD+N is only {shown:.1f} dB above" if close else f"{shown:.1f} dB above") in o["text"], (m, o["text"])
        h = HL.headline("thd", {"channels": {"L": {"thdn": m, "level": 0.0}}}, o)["text"]
        assert (f"Only {shown:.1f} dB above the analyzer’s own:" in h) is close, (m, h)
    # a crosstalk point against a counted loopback reading, and against a bound
    f = [1000.0, 2000.0]
    for m, close, shown in MARGINS:
        res = {"directions": {"LR": {"f": f, "db": [m, -40.0], "bound": [m - 1.0, -41.0], "worst": {"hz": 1000.0, "db": m}}}}
        o = BL.against("xtalk", res, {"crosstalkCurve": {"LR": {"f": f, "db": [0.0, 0.0], "bound": [-1.0, -1.0]}}})
        x = o["directions"]["LR"]
        assert x["above"] == [shown, -40.0] and x["analyzers"] == (2 if close else 1) and o["close"] is close, (m, o)
        assert o["channels"]["LR"]["above"] == o["least"] == shown, (m, o)
        o = BL.against("xtalk", res, {"crosstalkCurve": {"LR": {"f": f, "db": [None, None], "bound": [0.0, 0.0]}}})
        assert o["directions"]["LR"]["couldBe"] == (2 if close else 1) and o["couldBe"] is close and not o["close"], (m, o)
    # the same on the other rule: just under 1 dB (can't be told apart) is never shown as 1.0
    assert [BL.shown_margin(v) for v in (0.96, 1.0, 9.96, 40.04, -0.04)] == [0.9, 1.0, 10.0, 40.0, 0.0]


def test_the_help_and_the_guide_say_the_three_times_rule_for_the_analyzers_own():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    topic = " ".join(json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["baseline"]["paras"])
    assert "three times" in topic and "9.54 dB" in topic and "6 dB" not in topic and "5.2.11" not in topic, topic
    assert "where the analyzer still adds about half a decibel or more" in topic, topic     # why the device alone is given above the rule
    api = (root / "docs" / "api.md").read_text(encoding="utf-8")
    at = api.index("`close` is under")
    said = api[at:at + 200]
    assert "three-times" in said and "9.54 dB" in said and "6 dB" not in said, said
    assert "within 10 dB" not in api[api.index("`directions {LR|RL"):at] and "crosstalk: under 10 dB" not in api   # crosstalk too


def test_check_the_analyzer_keeps_a_baseline_and_results_stand_against_it(tmp_path):
    c = controller(tmp_path)
    assert c.baseline()["baseline"] is None and c.state()["baseline"] is None
    with pytest.raises(ApiError) as e:
        c.forget_baseline()
    assert e.value.code == "no_baseline"
    j = run(c, "analyzer", recipe=True)
    b = c.baseline()
    base = b["baseline"]
    assert base and base["rate"] == 48000 and base["wiring"] == "balanced" and base["recipeRun"] == j["recipe"]["run"]
    assert sorted(base["floors"], key=int) == ["0", "6", "12", "18", "24", "30", "36", "42"]      # the floor of every range
    assert base["floors"]["42"]["L"]["flat"] > base["floors"]["0"]["L"]["flat"] and base["floors"]["0"]["L"]["a"] < base["floors"]["0"]["L"]["flat"]
    assert base["thd"]["L"]["thdn"] < -100 and base["crosstalk"] and base["response"]["L"][1] < 0.1
    # the unit's own figures the check timed and fitted (D2-D7): the outputs' noise per output range, the inputs'
    # settling per range, the attenuator's release, the loopback delay, the low corner, the crosstalk curve; no flags
    assert sorted(base["outputs"], key=int) == ["-12", "-2", "8", "18"] and all(d["L"]["total"] is not None for d in base["outputs"].values())
    assert sorted(base["settle"], key=int) == ["0", "6", "12", "18", "24", "30", "36", "42"] and all(v is None or v >= 0 for v in base["settle"].values())
    assert "release" in base and base["loopbackDelayFrames"] is not None and "inputCornerHz" in base and set(base["crosstalkCurve"]) == {"LR", "RL"}
    assert base["flags"] == [] and all(mk["pass"] for mk in base["marks"]) and {mk["what"] for mk in base["marks"]} >= {"noise L", "THD L", "THD+N L"}
    unit = c.qa.unit
    assert unit["loopbackDelayFrames"] == base["loopbackDelayFrames"] and unit["settle"] == base["settle"] and "release" in unit
    assert c.qa.settle_s == 0.1 and c.analyzer_record()["loopbackDelayOwn"] is True       # the wait set by hand stands ...
    c.patch_settings({"analyzer": {"settle": "Measured"}})                                 # ... "Measured" follows the unit's release
    c.connect()
    assert c.qa.settle_s == pytest.approx(BL.settle_wait("Measured", {"release": base["release"]})) and c.qa.settle_s >= BL.SETTLE_MIN_S
    st = c.state()["baseline"]
    assert st["noise"]["L"] == base["floors"]["0"]["L"]["flat"] and st["thdn"]["L"] == base["thd"]["L"]["thdn"] and len(b["kept"]) == 1
    assert any("Baseline saved" in e["text"] for e in c.log())
    # the runs it was made from are the baseline, not above it
    assert c.results("noise")["own"] is None and c.results("thd")["own"] is None
    # the loopback again: can't be told from the analyzer's own
    c.patch_settings({"noise": {"floors": "Off", "avg": 4}})
    run(c, "noise")
    o = c.results("noise")["own"]
    assert o and abs(o["channels"]["L"]["above"]) < 1.5 and o["close"]
    run(c, "thd")
    o = c.results("thd")["own"]
    assert o and abs(o["channels"]["L"]["above"]) < 2.5 and o["what"] == "THD+N"
    # a higher range: against that range's floor, not the lowest one's
    c.patch_settings({"noise": {"range": 42}})
    run(c, "noise")
    o = c.results("noise")["own"]
    assert abs(o["channels"]["L"]["above"]) < 1.5 and o["channels"]["L"]["own"] == pytest.approx(base["floors"]["42"]["L"]["flat"], abs=0.06)
    # another band: nothing said
    c.patch_settings({"noise": {"band": "22-22k"}})
    assert c.results("noise")["own"] is None
    # another sample rate has no baseline of its own
    c.patch_settings({"noise": {"band": "20-20k"}, "analyzer": {"rate": 96000}})
    assert c.baseline()["baseline"] is None and c.state()["baseline"] is None and len(c.baseline()["kept"]) == 1
    c.patch_settings({"analyzer": {"rate": 48000}})
    # kept with the app, not the project: there again for another controller on the same store
    c2 = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c2.new_project("Another")
    c2.connect()
    assert c2.baseline()["baseline"]["at"] == base["at"]
    assert c.forget_baseline() == {"forgotten": True} and c.baseline()["baseline"] is None and c.results("noise")["own"] is None


def test_a_device_stands_above_the_baseline_and_a_failed_check_keeps_one_flagged(tmp_path):
    c = controller(tmp_path, distortion=(1e-3, 0.0))              # a fault on the loopback: -60 dB of second harmonic
    j = run(c, "analyzer", recipe=True)
    # the mark fails, and the baseline is kept all the same, flagged (everything that compares with the analyzer's own
    # needs one; a failed check used to keep none)
    assert any(r["verdict"] and not r["verdict"]["pass"] for r in j["results"])
    kept = c.baseline()["baseline"]
    assert kept and kept["flags"] == ["thd"] and any(not mk["pass"] for mk in kept["marks"] if mk["what"].startswith("THD"))
    assert any("Baseline saved, flagged" in e["text"] for e in c.log()) and c.state()["baseline"]["flags"] == ["thd"]
    # a baseline from a sound loopback, in the same store; then the faulty one is a device standing well above it
    good = controller(tmp_path, name="A sound loopback")
    run(good, "analyzer", recipe=True)
    c._baselines = None
    c.patch_settings({"thd": {"fft": 32768}})
    run(c, "thd")
    o = c.results("thd")["own"]
    assert o and 40 < o["channels"]["L"]["above"] < 60 and not o["close"] and "dB above the analyzer's own (about" in o["text"]


def test_check_the_analyzer_grades_its_own_noise_whatever_a_phono_recipe_left_on_the_pages(tmp_path):
    """A phono recipe leaves the Noise page grading S/N against the output for its level, the input shorted, and the
    Frequency response page against the RIAA curve with four sweeps (a new project carries them): Check the analyzer
    read its noise as 'S/N at least -112 dB', which anything passes, said a device's input was shorted on cables only,
    read a flat loopback against the RIAA curve, and kept a noisy loopback as an unflagged baseline."""
    c = controller(tmp_path, dut_noise=6e-6)                     # 6 uV on the cables: -104 dBV, over the -112 dBV mark
    c.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": -46.0, "input": "Shorted"},
                      "fr": {"target": "RIAA", "sweeps": 4}})
    j = run(c, "analyzer", recipe=True)
    rows = {r["measurement"]: r for r in j["results"]}
    noise, fr = c.run_record(rows["noise"]["runId"]), c.run_record(rows["fr"]["runId"])
    v = noise["verdict"]
    assert (v["metric"], v["limit"], v["atLeast"], v["pass"]) == ("Noise", -112.0, False, False), v
    assert "input shorted" not in noise["results"]["summary"] and "S/N" not in noise["results"]["summary"], noise["results"]["summary"]
    assert fr["results"]["summary"].startswith("Flat within") and fr["verdict"]["pass"], fr["results"]["summary"]
    assert c.baseline()["baseline"]["flags"] == ["noise"]


def test_a_noise_mark_failed_flags_the_baseline_though_its_step_passed_a_looser_limit(tmp_path, monkeypatch):
    """The baseline is flagged where a mark against the published figures failed (the recipe's About promises it), not
    only where a step failed its limit: Check the analyzer with its noise limit loosened to -90 dBV passes a loopback
    with 6 uV on it, and the noise mark (-115 dBV, with 3 dB to spare) still fails, so the baseline is kept flagged."""
    from app import canned
    load = canned.load

    def loose():
        out = load()
        for r in out:
            if r["id"] == "analyzer":
                r["steps"][0]["limit"] = -90.0
        return out

    monkeypatch.setattr(canned, "load", loose)
    c = controller(tmp_path, dut_noise=6e-6)
    j = run(c, "analyzer", recipe=True)
    noise = next(r for r in j["results"] if r["measurement"] == "noise")
    assert noise["verdict"]["pass"] is True
    kept = c.baseline()["baseline"]
    assert any(not mk["pass"] for mk in kept["marks"] if mk["what"].startswith("noise"))
    assert kept["flags"] == ["noise"]
    assert any("Baseline saved, flagged" in e["text"] for e in c.log())


def test_the_comparison_allows_for_a_divider_or_preamp_before_the_inputs():
    base = {"floors": {"0": {"L": {"flat": -112.0, "a": -114.0}, "R": {"flat": -111.0, "a": -113.0}}}, "thd": {"L": {"thd": -115.0}, "R": {"thd": -115.0}}}
    noise = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0, "channels": {"L": {"unweighted": -72.0}, "R": {"unweighted": -71.0}}}
    plain = BL.against("noise", noise, base)
    # behind a -20 dB divider the readings are 20 dB higher at the device, and so is the analyzer's floor there
    at_device = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0, "channels": {"L": {"unweighted": -52.0}, "R": {"unweighted": -51.0}}}
    div = BL.against("noise", at_device, base, ext_db=(-20.0, -20.0))
    assert div["channels"]["L"]["own"] == -92.0 and div["channels"]["L"]["above"] == plain["channels"]["L"]["above"] == 40.0
    thd = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0, "channels": {"L": {"thdn": -60.0, "level": -40.0}}}
    o = BL.against("thd", thd, base)
    o2 = BL.against("thd", {**thd, "channels": {"L": {"thdn": -60.0, "level": -20.0}}}, base, ext_db=(-20.0, 0.0))   # the same signal at the analyzer
    assert o2["channels"]["L"]["own"] == o["channels"]["L"]["own"]


def test_the_stored_loopback_calibration_comes_out_of_stepped_sweeps_and_the_relock_needs_a_real_clock(tmp_path):
    c = controller(tmp_path)
    j = run(c, "analyzer", recipe=True)
    fr_run = [r for r in j["results"] if r["measurement"] == "fr"][0]["runId"]
    # a stepped THD sweep before any calibration: the gain is the reading as made
    c.patch_settings({"tvf": {"start": 100.0, "stop": 10000.0, "pts": "1", "level": -10.0, "fft": 16384, "range": 6}})
    run(c, "tvf")
    r0 = c.results("tvf")["results"]
    assert r0["calibration"] is None and not any(st.get("calibrated") for st in r0["steps"])
    assert all(st["L"]["gain"] == st["L"]["gainRaw"] for st in r0["steps"] if st["L"])
    # the check's response stored as the loopback calibration: the analyzer's own path comes out of every step (D10)
    c.set_fr_calibration(fr_run)
    r1 = c.results("tvf")["results"]                                   # the run on show, worked out again
    assert r1["calibration"] and r1["calibration"]["runId"] == fr_run and all(st.get("calibrated") for st in r1["steps"])
    for st in r1["steps"]:
        assert st["L"]["gainRaw"] == pytest.approx(st["L"]["gain"], abs=0.2) and st["L"]["gainRaw"] is not None   # a flat path: a small correction
        assert abs(st["L"]["gain"]) < 0.05 and st["L"]["phase"] is not None                                        # the loopback reads flat and 0 degrees through its own calibration
    assert any("taken out of each step" in ch["text"] for ch in r1["checks"])
    # the relock can't be timed on the simulated analyzer
    with pytest.raises(ApiError) as e:
        c.measure_relock(by=BY)
    assert e.value.code == "demo"


def test_above_the_analyzers_own_follows_the_project_a_run_number_belongs_to(tmp_path):
    # run numbers start again at r0001 in each project: who measured a run (its gain before the inputs among it) is kept
    # by project and run, and the baseline's own runs are left out only in the project where Check the analyzer ran
    check = controller(tmp_path, name="Check")
    try:
        run(check, "analyzer", recipe=True)
        base = check.baseline()["baseline"]
        assert "r0001" in base["runs"].values()
        with check.lock:
            assert check._own("noise", base["runs"]["noise"], check.run_results(base["runs"]["noise"])["results"]) is None
    finally:
        check.shutdown()
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_noise=1e-5))
    try:
        def noise_runs(n):
            out = []
            for _ in range(n):
                j = run(c, "noise")
                out.append((j["runIds"][-1], c.results("noise").get("own")))
            return out
        c.new_project("A")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A device"},
                          "path": {"extL": -20.0, "extR": -20.0}, "noise": {"fft": 32768}})
        c.connect()
        a = noise_runs(6)
        assert a[-1][0] == "r0006" and a[-1][1] is not None
        c.new_project("B")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A device"},
                          "path": {"extL": 0.0, "extR": 0.0}, "noise": {"fft": 32768}})
        b = noise_runs(6)
        assert [r for r, _ in b] == [f"r{i:04d}" for i in range(1, 7)]
        assert all(o is not None for _, o in b), b                 # r0001..r0005 are not the baseline's runs here
        o = b[-1][1]["channels"]["L"]
        assert o["above"] > 10 and "can't be told" not in b[-1][1]["text"], b[-1][1]
    finally:
        c.shutdown()


def test_the_baseline_s_own_runs_are_told_by_the_run_itself_not_its_folder(tmp_path):
    # the baseline's own runs are known by when they were made, not only by their number and project folder: a Save as
    # copy of the project carries them (still the baseline itself, so no comparison), while another project's runs of the
    # same numbers are compared
    c = controller(tmp_path, name="Check")
    try:
        run(c, "analyzer", recipe=True)
        base = c.baseline()["baseline"]
        rid = base["runs"]["noise"]
        assert base["runsAt"]["noise"] == c.run_record(rid)["createdUtc"]
        c.save_project_as("Check copy")
        assert c.session.name == "Check copy"
        with c.lock:
            assert c._own("noise", rid, c.run_results(rid)["results"]) is None
        c.new_project("Other")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}})
        run(c, "noise")
        assert c.results("noise")["runId"] == "r0001" == rid and c.results("noise")["own"] is not None
    finally:
        c.shutdown()


def test_a_baseline_kept_without_its_runs_times_knows_its_project_by_any_spelling_of_the_folder(tmp_path):
    # a baseline kept before the times of its runs were kept with it knows its own runs by the project's folder: the same
    # folder reached by another spelling (through "..") is still that project, so its runs are not set against themselves
    c = controller(tmp_path, name="Check")
    try:
        run(c, "analyzer", recipe=True)
        rid = c.baseline()["baseline"]["runs"]["noise"]
        with c.lock:
            for kept in c._baselines.values():
                for b in kept.values():
                    b.pop("runsAt", None)
        p = c.session.path
        c.close_project()
        c.open_project(str(p.parent / ".." / p.parent.name / p.name))
        assert str(c.session.path) != str(p)
        with c.lock:
            assert c._own("noise", rid, c.run_results(rid)["results"]) is None
    finally:
        c.shutdown()


def test_a_project_made_again_at_the_same_folder_is_not_judged_by_the_deleted_one_s_runs(tmp_path):
    # who measured a run is kept by project folder and run number: a project deleted and made again at the same folder
    # numbers its runs from r0001 again, so its r0001 (behind a -20 dB divider) is judged by its own gain, not the
    # deleted project's r0001 (none), which would read the analyzer's own floor as 20 dB above it
    c = controller(tmp_path, name="Base")
    try:
        run(c, "analyzer", recipe=True)

        def noise_in_x(ext):
            c.new_project("X")
            c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"},
                              "noise": {"floors": "Off", "avg": 4}, "path": {"extL": ext, "extR": ext}})
            run(c, "noise")
            r = c.results("noise")
            return str(c.session.path), r["runId"], r["own"]
        where, rid, own = noise_in_x(0.0)
        assert rid == "r0001" and own is not None and own["channels"]["L"]["above"] < 1, own
        c.delete_project("X")
        where2, rid2, own2 = noise_in_x(-20.0)
        assert (where2, rid2) == (where, rid)
        assert own2["channels"]["L"]["above"] < 1 and "can't be told" in own2["text"], own2
        assert own2["channels"]["L"]["own"] == pytest.approx(own["channels"]["L"]["own"] + 20.0, abs=0.5), (own, own2)
    finally:
        c.shutdown()


def test_crosstalk_takes_the_three_times_rule_against_the_analyzers_own_loopback():
    """The same margin as noise and THD+N (20 lg 3 = 9.54 dB [AES17 5.2.11]): a point 9.4 dB above the analyzer's own
    loopback reading is partly the analyzer's, one 9.7 dB or 10.5 dB above is not; the figures are unchanged."""
    assert not hasattr(BL, "XTALK_OWN_DB")                                             # one constant, one source
    f = [1000.0, 2000.0, 4000.0]
    counted = {"at": "2026-11-29T10:00:00", "crosstalkCurve": {d: {"f": f, "db": [-130.0] * 3, "bound": [-131.0] * 3} for d in ("LR", "RL")}}
    dev = [-120.6, -120.3, -119.5]                                                     # 9.4, 9.7 and 10.5 dB above it
    for worst, close in ((0, True), (1, False), (2, False)):
        res = {"directions": {d: {"f": f, "db": list(dev), "bound": [-121.0] * 3, "worst": {"hz": f[worst], "db": dev[worst]}} for d in ("LR", "RL")}}
        o = BL.against("xtalk", res, counted)
        for d in ("LR", "RL"):
            x = o["directions"][d]
            assert x["own"] == [-130.0] * 3 and x["above"] == [9.4, 9.7, 10.5] and x["counted"] == 3, x
            assert x["analyzers"] == 1 and x["couldBe"] == 0, x
            # (and the margin before rounding beside it, since the figures-and-drawing build)
            assert o["channels"][d] == {"own": -130.0, "above": [9.4, 9.7, 10.5][worst], "aboveRaw": pytest.approx(dev[worst] + 130.0),
                                        "alone": None, "hz": f[worst], "ownIsBound": False}
        assert o["close"] is close and not o["same"] and not o["couldBe"], (worst, o)
        assert "L→R: 1 of 3 counted points within 9.54 dB of the analyzer's own loopback reading" in o["text"], o["text"]
    # against a loopback of bounds only, the same margin for "could be"
    bounds = {"at": "2026-11-29T10:00:00", "crosstalkCurve": {d: {"f": f, "db": [None] * 3, "bound": [-130.0] * 3} for d in ("LR", "RL")}}
    for worst, could in ((0, True), (1, False), (2, False)):
        res = {"directions": {d: {"f": f, "db": list(dev), "bound": [-121.0] * 3, "worst": {"hz": f[worst], "db": dev[worst]}} for d in ("LR", "RL")}}
        o = BL.against("xtalk", res, bounds)
        assert o["directions"]["LR"]["couldBe"] == 1 and o["directions"]["LR"]["analyzers"] == 0 and o["couldBe"] is could and not o["close"]
        assert "1 of 3 counted points within 9.54 dB of what the analyzer's own loopback could hide" in o["text"], o["text"]


def test_crosstalk_against_an_own_loopback_of_bounds_says_could_be_not_is():
    # the analyzer's own loopback read nothing over its noise: its curve is bounds only. A device with a flat -130 dB leak
    # stands within the three-times margin of those bounds, and that can't say the points are partly the analyzer's, only
    # that they could be
    f = [100.0 * 2 ** i for i in range(8)]
    base = {"at": "2026-11-19T10:00:00", "crosstalkCurve": {d: {"f": f, "db": [None] * 8, "bound": [-138.0] * 8} for d in ("LR", "RL")}}
    res = {"directions": {d: {"f": f, "db": [-130.0] * 8, "bound": [-129.0] * 8, "worst": {"hz": 1600.0, "db": -130.0}} for d in ("LR", "RL")}}
    o = BL.against("xtalk", res, base)
    assert o and not o["close"] and not o["same"] and o["couldBe"]
    assert "are partly the analyzer's" not in o["text"] and "could be" in o["text"]
    assert o["channels"]["LR"]["ownIsBound"] and o["directions"]["LR"]["analyzers"] == 0 and o["directions"]["LR"]["couldBe"] == 8
    # against counted readings the same device is partly the analyzer's
    base["crosstalkCurve"] = {d: {"f": f, "db": [-138.0] * 8, "bound": [-137.0] * 8} for d in ("LR", "RL")}
    o = BL.against("xtalk", res, base)
    assert o["close"] and not o["couldBe"] and "are partly the analyzer's" in o["text"] and o["directions"]["LR"]["analyzers"] == 8
    assert not o["channels"]["LR"]["ownIsBound"]
