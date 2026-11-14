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
    assert BL.own_thdn(base, -40.0, 0, "L") == pytest.approx(-71.0, abs=0.05)        # a small signal: the noise is all of it
    assert BL.own_thdn(base, 10.0, 18, "L") == pytest.approx(-109.0, abs=0.1) and BL.own_thdn(base, 0.0, 6, "L") is None
    noise = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 18, "channels": {"L": {"unweighted": -97.0, "a": -99.5}}}
    o = BL.against("noise", noise, base)
    assert o["channels"]["L"] == {"own": -100.0, "above": 3.0, "alone": -100.0} and o["close"] and not o["same"]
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
    st = c.state()["baseline"]
    assert st["noise"]["L"] == base["floors"]["0"]["L"]["flat"] and st["thdn"]["L"] == base["thd"]["L"]["thdn"] and len(b["kept"]) == 1
    assert any("Baseline kept" in e["text"] for e in c.log())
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


def test_a_device_stands_above_the_baseline_and_a_failed_check_keeps_none(tmp_path):
    c = controller(tmp_path, distortion=(1e-3, 0.0))              # a fault on the loopback: -60 dB of second harmonic
    j = run(c, "analyzer", recipe=True)
    assert any(not r["verdict"]["pass"] for r in j["results"]) and c.baseline()["baseline"] is None
    assert any("No baseline kept" in e["text"] for e in c.log())
    # a baseline from a sound loopback, in the same store; then the faulty one is a device standing well above it
    good = controller(tmp_path, name="A sound loopback")
    run(good, "analyzer", recipe=True)
    c._baselines = None
    c.patch_settings({"thd": {"fft": 32768}})
    run(c, "thd")
    o = c.results("thd")["own"]
    assert o and 40 < o["channels"]["L"]["above"] < 60 and not o["close"] and "dB above the analyzer's own (about" in o["text"]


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
