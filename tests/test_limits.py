"""Limits on any reading (at least, at most, a margin) and limit curves, beside each measurement's own limit."""
import numpy as np
import pytest

from app import limits as LM
from app.controller import ApiError, Controller
from app.store import Store


def test_rules_and_curves_are_checked():
    r = LM.check_rules([{"meas": "thd", "reading": " Gain ", "min": "-0.1", "max": 0.1, "margin": 0.05},
                        {"meas": "zout", "reading": "|Z| at 1 kHz", "channel": "L", "max": 2}])
    assert r[0] == {"meas": "thd", "reading": "Gain", "channel": "LR", "min": -0.1, "max": 0.1, "margin": 0.05}
    assert r[1]["channel"] == "L" and r[1]["min"] is None and r[1]["margin"] == 0.0
    for bad, why in (([{"meas": "nope", "reading": "x", "max": 1}], "no measurement"), ([{"meas": "thd", "max": 1}], "which reading"),
                     ([{"meas": "thd", "reading": "Gain"}], "at least, at most"), ([{"meas": "thd", "reading": "Gain", "min": 2, "max": 1}], "above at most"),
                     ([{"meas": "thd", "reading": "Gain", "max": "lots"}], "isn't a number"), ([{"meas": "thd", "reading": "Gain", "max": 1, "channel": "X"}], "channel"),
                     ([{"meas": "thd", "reading": "Gain", "max": 1, "margin": -1}], "negative"), ("rules", "list")):
        with pytest.raises(LM.LimitError) as e:
            LM.check_rules(bad)
        assert why in str(e.value)
    c = LM.check_curve("fr", {"name": "RIAA ±0.5", "points": [[20000, -0.5, 0.5], [20, -1, 1], [1000, -0.5, 0.5]]})
    assert [p[0] for p in c["points"]] == [20, 1000, 20000] and c["name"] == "RIAA ±0.5"
    assert LM.check_curve("tvf", {"points": [[20, -60], [20000, -40]]})["points"] == [[20.0, None, -60.0], [20000.0, None, -40.0]]
    for bad, why in (({"points": [[20, -1, 1]]}, "2 to"), ({"points": [[20, 1, -1], [50, -1, 1]]}, "above the highest"),
                     ({"points": [[20, -1, 1], [20, -1, 1]]}, "share a frequency"), ({"points": [[0, -1, 1], [20, -1, 1]]}, "above 0 Hz"),
                     ({"points": [[20, None, None], [30, -1, 1]]}, "neither")):
        with pytest.raises(LM.LimitError) as e:
            LM.check_curve("fr", bad)
        assert why in str(e.value)
    with pytest.raises(LM.LimitError):
        LM.check_curve("thd", {"points": [[20, -1, 1], [30, -1, 1]]})
    text = "# Hz  low  high\nHz, low, high\n20, -1, 1\n1000\t-0.5\t0.5\n20000 - 0.5\n"
    assert LM.parse_curve_text(text) == [[20.0, -1.0, 1.0], [1000.0, -0.5, 0.5], [20000.0, None, 0.5]]
    lo = LM.curve_at([[20, -1, 1], [2000, -3, 1]], np.array([10.0, 20.0, 200.0, 2000.0, 3000.0]), 1)
    assert np.isnan(lo[0]) and np.isnan(lo[4]) and lo[1] == -1 and lo[2] == pytest.approx(-2.0) and lo[3] == -3      # straight on a log scale


def controller(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Limits")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off"},
                      "fr": {"len": 65536}})
    c.connect()
    return c


def run(c, m):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j = c.wait_job(c.run(m)["id"], 120)
    assert j["state"] == "done", j
    return j


def test_a_limit_on_any_reading_joins_the_verdict(tmp_path):
    c = controller(tmp_path)
    run(c, "thd")
    v0 = c.results("thd")["verdict"]
    assert v0["pass"] and "more" not in v0                                  # nothing more: the verdict as it always was
    with pytest.raises(ApiError) as e:
        c.set_limit_rules([{"meas": "thd", "reading": "Gain"}])
    assert e.value.code == "bad_limit"
    # the loopback's gain is -0.00x dB: inside ±0.1, and inside a margin of 0.2 of its edge
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.1, "max": 0.1}])
    v = c.results("thd")["verdict"]
    assert v["pass"] and v["own"] is True and not v["marginal"] and v["more"][0]["state"] == "pass" and v["more"][0]["unit"] == "dB"
    assert abs(v["more"][0]["values"]["L"]) < 0.02 and v["metric"] == v0["metric"] and v["limit"] == v0["limit"]
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.1, "max": 0.1, "margin": 0.2}])
    v = c.results("thd")["verdict"]
    assert v["pass"] and v["marginal"] and v["more"][0]["state"] == "marginal"
    # at least 6 dB of gain: a loopback has none, and the run fails though its THD+N passes
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": 6.0}, {"meas": "thd", "reading": "No such reading", "max": 1.0},
                       {"meas": "noise", "reading": "A-weighted", "max": -100.0}])
    v = c.results("thd")["verdict"]
    assert not v["pass"] and v["own"] is True and v["more"][0]["state"] == "fail" and v["more"][0]["by"]["L"] < -5.9
    assert v["more"][1]["state"] == "not read" and len(v["more"]) == 2 and v["perChannel"] == {"L": False, "R": False}
    # a new run is graded the same way, and its record keeps the rules it was graded by
    j = run(c, "thd")
    assert j["results"][-1]["verdict"]["pass"] is False and c.run_record(j["runIds"][-1])["settings"]["moreLimits"]["rules"][0]["min"] == 6.0
    run(c, "noise")
    v = c.results("noise")["verdict"]
    assert v["pass"] and v["more"][0]["reading"] == "A-weighted" and v["more"][0]["state"] == "pass"
    # a measurement with no limit of its own gets a verdict from its rules alone
    c.patch_settings({"gen": {"signal": "Sine", "duration": 1.0, "fft": 16384}})
    c.set_limit_rules([{"meas": "gen", "reading": "Level", "channel": "L", "min": -40.0, "max": 0.5}])
    run(c, "gen")
    v = c.results("gen")["verdict"]
    assert v and v["pass"] and v["own"] is None and v["limit"] is None and v["metric"] == "Limits on readings" and list(v["more"][0]["values"]) == ["L"]
    # kept with the project, and gone when emptied
    assert c.more_limits()["rules"][0]["meas"] == "gen"
    c.set_limit_rules([])
    assert "moreLimits" not in c.get_settings() and c.results("gen")["verdict"] is None


def test_a_limit_curve_holds_the_response_between_two_lines(tmp_path):
    c = controller(tmp_path)
    run(c, "fr")
    assert c.results("fr")["verdict"]["pass"]
    c.set_limit_curve("fr", {"name": "Flat ±0.5", "points": [[20, -0.5, 0.5], [20000, -0.5, 0.5]]})
    v = c.results("fr")["verdict"]
    assert v["pass"] and v["curve"]["pass"] and v["curve"]["name"] == "Flat ±0.5" and 0.4 < v["curve"]["channels"]["L"]["by"] <= 0.5
    # a curve the loopback can't meet: it wants 3 dB of lift at 10 kHz
    c.set_limit_curve("fr", {"points": [[20, -0.5, 0.5], [1000, -0.5, 0.5], [10000, 2.5, 3.5], [20000, 2.5, 3.5]]})
    v = c.results("fr")["verdict"]
    assert not v["pass"] and v["own"] is True and not v["curve"]["pass"] and v["curve"]["channels"]["L"]["by"] == pytest.approx(-2.5, abs=0.05)
    assert v["curve"]["channels"]["L"]["at"] >= 10000 and v["perChannel"]["L"] is False
    # from a file, and removed
    f = tmp_path / "mask.txt"
    f.write_text("Hz low high\n20 -1 1\n20000 -1 1\n")
    assert c.set_limit_curve("fr", path=str(f))["curves"]["fr"]["name"] == "mask"
    assert c.results("fr")["verdict"]["pass"]
    with pytest.raises(ApiError) as e:
        c.set_limit_curve("thd", {"points": [[20, -1, 1], [30, -1, 1]]})
    assert e.value.code == "bad_limit"
    c.set_limit_curve("fr", None)
    assert c.more_limits() == {"rules": [], "curves": {}} and "curve" not in c.results("fr")["verdict"]
    # the frequency sweep: THD+N at most, frequency by frequency
    c.patch_settings({"tvf": {"pts": "1", "fft": 8192, "start": 100.0, "stop": 10000.0}})
    run(c, "tvf")
    c.set_limit_curve("tvf", {"points": [[100, -60], [10000, -60]]})
    assert c.results("tvf")["verdict"]["curve"]["pass"]
    c.set_limit_curve("tvf", {"points": [[100, -160], [10000, -160]]})
    v = c.results("tvf")["verdict"]
    assert not v["pass"] and not v["curve"]["pass"] and v["curve"]["channels"]["L"]["by"] < -20


def test_rules_grade_on_raw_values_and_bounds_a109():
    """A109: -79.96 dB printed as -80.0 passed 'at most -80'; a '<' bound was 'not read'."""
    from app import limits as LM
    from app import readings as RD
    res = {"meas": "thd", "channels": {"L": {"level": -10.0, "fundamental": -10.0, "gain": 0.0, "thd": None, "thdFloor": -95.0, "thdn": -79.96, "snr": 80.0},
                                       "R": {"level": -10.0, "fundamental": -10.0, "gain": 0.0, "thd": -90.0, "thdFloor": None, "thdn": -80.04, "snr": 80.0}},
           "tone": {"hz": 1000.0, "dbv": -10.0, "channels": "LR"}, "channelsPlayed": "LR"}
    rows = RD.readings_rows("thd", res)
    raw = RD.last_raw()
    assert raw[("THD+N", "L")] == -79.96 and raw[("THD+N", "R")] == -80.04
    graded = LM.grade_rules("thd", res, [{"meas": "thd", "reading": "THD+N", "channel": "LR", "min": None, "max": -80.0, "margin": 0.0}])
    assert graded[0]["passes"] == {"L": False, "R": True}                        # the printed -80.0 would have passed L
    bound = LM.grade_rules("thd", res, [{"meas": "thd", "reading": "THD", "channel": "L", "min": None, "max": -90.0, "margin": 0.0}])
    assert bound[0]["passes"] == {"L": True} and bound[0]["bounds"] == {"L": True}   # '< -95 dB' settles 'at most -90'


def test_a_rule_on_a_frequency_of_a_kilohertz_or_more_is_in_the_reading_s_own_unit():
    from app import readings as RD
    res = {"meas": "zout", "nominal": 8.0, "channels": {c: {"worst": 0.05, "worstAt": 1500.0, "z1k": 0.04} for c in "LR"}}
    row = next(r for r in RD.readings_rows("zout", res) if r[0] == "  at")
    assert row[1] == "1500 Hz"
    made = float(row[1].split()[0])                                     # a rule made from the figure as printed
    g = LM.grade_rules("zout", res, [{"meas": "zout", "reading": "  at", "channel": "LR", "min": None, "max": made, "margin": 0.0}])
    assert g[0]["state"] == "pass" and g[0]["values"] == {"L": 1500.0, "R": 1500.0} and g[0]["unit"] == "Hz"
    g = LM.grade_rules("zout", res, [{"meas": "zout", "reading": "  at", "channel": "LR", "min": None, "max": 1400.0, "margin": 0.0}])
    assert g[0]["state"] == "fail"
    # a corner at 3 figures is graded on its own value: 19960 Hz prints 20000 Hz and fails "at least 20000"
    fr = {"meas": "fr", "refHz": 1000.0, "channels": {c: {"corners": {"hi3": {"hz": 19960.0, "beyond": False}}} for c in "LR"}}
    assert next(r for r in RD.readings_rows("fr", fr) if r[0] == "−3 dB, high")[1] == "20000 Hz"
    g = LM.grade_rules("fr", fr, [{"meas": "fr", "reading": "−3 dB, high", "channel": "LR", "min": 20000.0, "max": None, "margin": 0.0}])
    assert g[0]["state"] == "fail" and g[0]["values"]["L"] == 19960.0
