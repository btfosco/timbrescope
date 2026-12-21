"""Limits on any reading (at least, at most, a margin) and limit curves, beside each measurement's own limit."""
import math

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
    v = c.set_analysis("thd", "as measured", regrade=True, run=c.current["thd"])["verdict"]  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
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
    assert "moreLimits" not in c.get_settings() and c.set_analysis("gen", "as measured", regrade=True, run=c.current["gen"])["verdict"] is None  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)


def test_a_limit_curve_holds_the_response_between_two_lines(tmp_path):
    c = controller(tmp_path)
    run(c, "fr")
    assert c.results("fr")["verdict"]["pass"]
    c.set_limit_curve("fr", {"name": "Flat ±0.5", "points": [[20, -0.5, 0.5], [20000, -0.5, 0.5]]})
    v = c.set_analysis("fr", "as measured", regrade=True, run=c.current["fr"])["verdict"]  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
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
    assert c.set_analysis("tvf", "as measured", regrade=True, run=c.current["tvf"])["verdict"]["curve"]["pass"]  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
    c.set_limit_curve("tvf", {"points": [[100, -160], [10000, -160]]})
    v = c.results("tvf")["verdict"]
    assert not v["pass"] and not v["curve"]["pass"] and v["curve"]["channels"]["L"]["by"] < -20


def test_rules_grade_on_raw_values_and_bounds_a109():
    """A109: -79.96 dB printed as -80.0 passed 'at most -80'; a '<' bound was 'not read'."""
    from app import limits as LM
    from app import readings as RD
    res = {"meas": "thd", "channels": {"L": {"level": -10.0, "fundamental": -10.0, "gain": 0.0, "thd": None, "thdFloor": -105.0, "thdBound": -95.0, "thdn": -79.96, "snr": 80.0},
                                       "R": {"level": -10.0, "fundamental": -10.0, "gain": 0.0, "thd": -90.0, "thdFloor": None, "thdBound": None, "thdn": -80.04, "snr": 80.0}},
           "tone": {"hz": 1000.0, "dbv": -10.0, "channels": "LR"}, "channelsPlayed": "LR"}
    rows = RD.readings_rows("thd", res)
    raw = RD.last_raw()
    assert raw[("THD+N", "L")] == -79.96 and raw[("THD+N", "R")] == -80.04
    graded = LM.grade_rules("thd", res, [{"meas": "thd", "reading": "THD+N", "channel": "LR", "min": None, "max": -80.0, "margin": 0.0}])
    assert graded[0]["passes"] == {"L": False, "R": True}                        # the printed -80.0 would have passed L
    bound = LM.grade_rules("thd", res, [{"meas": "thd", "reading": "THD", "channel": "L", "min": None, "max": -90.0, "margin": 0.0}])
    assert bound[0]["passes"] == {"L": True} and bound[0]["bounds"] == {"L": True}   # '< -95 dB' settles 'at most -90'


def test_a_clipped_level_and_distortion_or_noise_run_reads_no_rule_and_has_no_verdict():
    """window2-8: a run whose analyzer input clipped holds the analyzer's clipped figures, not the device's: a rule on any
    of its readings is not read (neither passed nor failed), and the measurement's own limit gives no verdict."""
    ch = {"level": 8.4, "fundamental": 8.2, "gain": 8.2, "thd": -13.3, "thdn": -13.3, "snr": 90.0}
    res = {"meas": "thd", "overloaded": True, "channels": {"L": dict(ch), "R": dict(ch)},
           "tone": {"hz": 1000.0, "dbv": 0.0, "channels": "LR"}, "channelsPlayed": "LR"}
    rules = [{"meas": "thd", "reading": "THD+N", "channel": "LR", "min": None, "max": 0.0, "margin": 0.0},
             {"meas": "thd", "reading": "Level", "channel": "LR", "min": None, "max": 20.0, "margin": 0.0}]
    assert [g["state"] for g in LM.grade_rules("thd", res, rules)] == ["not read", "not read"]
    assert LM.grade("thd", res, {"thd": 0.0}, {"rules": rules}) is None
    noise = {"meas": "noise", "overloaded": True, "weighting": "None", "channels": {"L": {"rms": -2.0}, "R": {"rms": -2.0}}}
    assert LM.grade("noise", noise, {"noise": 100.0}) is None
    assert LM.grade("thd", dict(res, overloaded=False), {"thd": 0.0}, {"rules": rules})["pass"] is True


def test_a_rule_on_an_npr_bound_settles_only_on_its_passing_side():
    """gate-b9-n1, the rules' side: 'NPR > 48.5 dB' (a hum line fills the notch) was graded as the figure, failing
    'at least 80'; it can't tell that, and is not judged for it (since 0.52.0 the rule is then not judged as a whole). It does settle 'at least 40', and an 'at most' rule can't
    be settled by a lower bound either."""
    from app import readings as RD
    nt = lambda npr, at: {"hz": 250.0, "npr": npr, "nprAtLeast": at, "humIn": at, "humHz": 240.0 if at else None}
    res = {"meas": "imd", "std": "NPR", "mode": "Single", "channelsPlayed": "LR",
           "channels": {"L": {"npr": 48.5, "nprAtLeast": True, "imd": -48.5, "notches": [nt(48.5, True)], "rms": -10.0},
                        "R": {"npr": 90.0, "nprAtLeast": False, "imd": -90.0, "notches": [nt(90.0, False)], "rms": -10.0}}}
    RD.readings_rows("imd", res)
    rule = lambda lo, hi: [{"meas": "imd", "reading": "NPR, worst notch", "channel": "LR", "min": lo, "max": hi, "margin": 0.0}]
    g = LM.grade_rules("imd", res, rule(80.0, None))[0]
    # (0.52.0, G4) R's pass alone is no pass of a limit on both channels: the rule is not judged, and says why for L
    assert "L" not in g["passes"] and g["passes"] == {"R": True} and g["state"] == "not read" and g["ok"] is None
    assert set(g["unsure"]) == {"L"} and g["unsure"]["L"] == "NPR, worst notch on L is only known to be over 48.5 dB: whether it is at least 80 dB can't be told."
    g = LM.grade_rules("imd", res, rule(40.0, None))[0]
    assert g["passes"] == {"L": True, "R": True} and g["bounds"] == {"L": True}
    g = LM.grade_rules("imd", res, rule(None, 60.0))[0]
    assert "L" not in g["passes"] and g["passes"] == {"R": False}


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
    assert next(r for r in RD.readings_rows("fr", fr) if r[0] == "Upper −3 dB cutoff")[1] == "20000 Hz"
    g = LM.grade_rules("fr", fr, [{"meas": "fr", "reading": "Upper −3 dB cutoff", "channel": "LR", "min": 20000.0, "max": None, "margin": 0.0}])
    assert g[0]["state"] == "fail" and g[0]["values"]["L"] == 19960.0
    # a rule kept under the row's name before 0.24.0 judges the same row, and the verdict names it as the table does now
    g = LM.grade_rules("fr", fr, [{"meas": "fr", "reading": "−3 dB, high", "channel": "LR", "min": 20000.0, "max": None, "margin": 0.0}])
    assert g[0]["state"] == "fail" and g[0]["values"]["L"] == 19960.0 and g[0]["reading"] == "Upper −3 dB cutoff"


def test_a_response_s_curve_is_a_tolerance_measured_toward_the_side_the_response_lies_on():
    """R8: under a one-sided curve (+0 / −1 dB) a dip to −0.6 dB has used 60 % of it and a flat response at the reference
    none (not all of the closed side); either side is measured from the reference; an open side uses none; points whose
    lines don't hold the reference (a stopband) and sides narrower than 0.2 dB aren't measured."""
    f = np.array([20.0, 100.0, 1000.0, 10000.0, 20000.0])
    lo, hi = np.full(5, -1.0), np.zeros(5)
    assert LM.tolerance_used(f, np.zeros(5), lo, hi) == (0.0, 20.0)
    used, at = LM.tolerance_used(f, np.array([-0.6, -0.2, 0.0, -0.3, -0.45]), lo, hi)
    assert used == pytest.approx(0.6) and at == 20.0
    two = (f[:2], np.full(2, -1.0), np.full(2, 0.5))
    assert LM.tolerance_used(two[0], np.array([0.4, -0.4]), two[1], two[2])[0] == pytest.approx(0.8)      # 0.4 of +0.5 above
    # +0.5 / −1 holds the reference off-centre: 0.7 of −1 below from the reference, 0.45 of 0.75 from its centre: the smaller
    assert LM.tolerance_used(two[0], np.array([0.1, -0.7]), two[1], two[2])[0] == pytest.approx(0.6)
    assert LM.tolerance_used(f[:1], np.array([3.0]), np.array([-1.0]), np.array([np.nan]))[0] == 0.0     # open above: no limit there
    assert LM.tolerance_used(f[:1], np.array([-25.0]), np.array([np.nan]), np.array([-20.0])) == (None, None)    # a stopband
    assert LM.tolerance_used(f[:1], np.array([0.0]), np.array([-0.1]), np.array([0.1])) == (None, None)     # ±0.1: too tight to grade
    assert LM.tolerance_used(f[:1], np.array([0.005]), np.array([-1.0]), np.array([0.01])) == (None, None)  # +0.01 is +0: too tight above
    # a reading that isn't a number is left out, wherever it comes: it never hides the shares after it
    assert LM.tolerance_used(f[:2], np.array([np.nan, -0.9]), np.full(2, -1.0), np.zeros(2)) == (pytest.approx(0.9), 100.0)
    # through the verdict: a response 0.8 dB down at 20 Hz under a +0 / −1 dB curve passes with 80 % used, and a report
    # grades it marginal; flat at the reference under the same curve, none of it is used: a plain pass
    from app import report as RP
    fs = [20.0, 50.0, 100.0, 1000.0, 10000.0, 20000.0]
    curve = LM.check_curve("fr", {"name": "+0 / −1 dB", "points": [[20, -1, 0], [20000, -1, 0]]})
    droop = {"refHz": 1000.0, "channelsPlayed": "L", "graph": {"L": {"f": fs, "gain": [9.2, 9.7, 9.95, 10.0, 9.9, 9.6]}}}
    v = LM.grade("fr", droop, {"fr": None}, {"curves": {"fr": curve}})
    ch = v["curve"]["channels"]["L"]
    assert v["pass"] and ch["used"] == pytest.approx(0.8) and ch["usedAt"] == 20.0
    g = RP.grade("fr", v)
    assert g["grade"] == "marginal" and g["curveUsed"] == pytest.approx(0.8)
    assert "MARGINAL: 80 % of the limit curve's tolerance used" in RP._grade_line(dict(g, runId="r0001", measurement="fr"))
    flat = {"refHz": 1000.0, "channelsPlayed": "L", "graph": {"L": {"f": fs, "gain": [10.0] * 6}}}
    v = LM.grade("fr", flat, {"fr": None}, {"curves": {"fr": curve}})
    assert v["pass"] and v["curve"]["channels"]["L"]["used"] == 0.0 and RP.grade("fr", v)["grade"] == "pass"
    # a stepped sweep's curve is THD+N at most, not a tolerance about a reference: nothing is measured as one
    tvf = {"channelsPlayed": "L", "steps": [{"f": 100.0, "L": {"thdn": -70.0}}, {"f": 1000.0, "L": {"thdn": -61.0}}]}
    v = LM.grade("tvf", tvf, {"tvf": None}, {"curves": {"tvf": LM.check_curve("tvf", {"points": [[100, -60], [1000, -60]]})}})
    assert v["pass"] and "used" not in v["curve"]["channels"]["L"] and RP.grade("tvf", v)["grade"] == "pass"


def test_a_curve_s_band_off_the_reference_takes_the_smaller_share_and_never_grades_closer_cleaner():
    """R8 (review): a band that holds the reference off-centre has no nominal the curve says. "From this run" puts ±0.5 dB
    about a good unit's response ([−0.9, +0.1] where it reads −0.4 dB); a specification puts +0.5 / −3 dB about the
    reference. The share is the smaller of the two readings (from the reference toward the side, and from the band's
    centre): a unit 0.3 dB under the good one is 60 % used, not marginal; further toward the line, more used; a flat unit
    under +0.5 / −3 dB or +0.05 / −1 dB uses none of it. A side under 0.2 dB from the reference has no marginal band
    (the floor), so a unit flatter than the good one, on that side, is never marginal there."""
    from app import report as RP
    hz = [20, 31.5, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 16000, 20000]

    def resp(top):                                     # flat to 5 kHz, then falling (or rising) to `top` at 20 kHz
        return [0.0 if f <= 5000 else top * math.log(f / 5000) / math.log(4) for f in hz]
    good = resp(-0.4)
    curve = LM.check_curve("fr", {"name": "From this run", "points": [[f, round(v - 0.5, 2), round(v + 0.5, 2)] for f, v in zip(hz, good)]})
    assert curve["points"][-1] == [20000, -0.9, 0.1]

    def graded(top):
        res = {"refHz": 1000.0, "channelsPlayed": "L", "graph": {"L": {"f": hz, "gain": [10 + g for g in resp(top)]}}}
        v = LM.grade("fr", res, {"fr": None}, {"curves": {"fr": curve}})
        ch = v["curve"]["channels"]["L"]
        return ch["used"], ch["by"], RP.grade("fr", v)["grade"]
    assert graded(-0.4)[0] < 0.05 and graded(-0.4)[2] == "pass"                     # the good unit itself
    assert graded(-0.7) == (pytest.approx(0.6), pytest.approx(0.2), "pass")        # 0.3 dB under it: 60 % of ±0.5, not marginal
    assert graded(-0.82)[0] == pytest.approx(0.84) and graded(-0.82)[2] == "marginal"   # 0.08 dB from the lower line: marginal
    shares = [graded(t)[0] for t in (-0.4, -0.55, -0.7, -0.85)]
    assert shares == sorted(shares)                                                 # further from the good unit, never less used
    assert graded(0.05)[2] == "pass" and graded(0.05)[0] < 0.2                      # flatter than it, where +0.1 is under the floor
    # a specification's +0.5 / −3 dB: a flat unit uses none of it, 0.45 dB up is marginal, 2.5 dB down (0.5 dB from a
    # line 3.5 dB wide) reads the smaller share: 71 % from the centre, a pass
    one = lambda y, lo, hi: LM.tolerance_used(np.array([1000.0]), np.array([y]), np.array([lo]), np.array([hi]))[0]   # noqa: E731
    assert one(0.0, -3.0, 0.5) == 0.0 and one(0.45, -3.0, 0.5) == pytest.approx(0.9) and one(-2.5, -3.0, 0.5) == pytest.approx(0.714, abs=0.001)
    assert one(-0.6, -1.0, 0.0) == pytest.approx(0.6) and one(0.4, -0.5, 0.5) == pytest.approx(0.8)   # +0 / −1 and ±0.5: as R8 says
    # +0.05 / −1 dB: a nearly flat unit uses none of it (its +0.05 side is under the floor), 0.1 dB from the −1 line is marginal
    assert one(0.003, -1.0, 0.05) == 0.0 and one(-0.416, -1.0, 0.05) == pytest.approx(0.112, abs=0.001) and one(-0.9, -1.0, 0.05) > 0.75


def test_a_step_that_grades_pass_or_fail_only_is_never_marginal():
    """R8: grade(..., marginal=False) keeps the pass and the fail, takes marginal off and says so (marginalOff); each
    rule's state reads pass where it would have read marginal, so the page's limits panel says what the graph's head says."""
    res = {"meas": "thd", "channels": {"L": {"thdn": -80.5, "gain": 0.05}}, "channelsPlayed": "L"}
    rules = [{"meas": "thd", "reading": "Gain", "channel": "LR", "min": -0.1, "max": 0.1, "margin": 0.2}]
    v = LM.grade("thd", res, {"thd": -80.0}, {"rules": rules})
    assert v["pass"] and v["marginal"] and "marginalOff" not in v and v["more"][0]["state"] == "marginal"
    off = LM.grade("thd", res, {"thd": -80.0}, {"rules": rules}, marginal=False)
    assert off["pass"] and off["marginal"] is False and off["marginalOff"] is True
    assert off["more"][0]["state"] == "pass" and off["more"][0]["marginal"] == {"L": False} and off["more"][0]["ok"] is True
    failing = [dict(rules[0], max=0.01)]
    assert LM.grade("thd", res, {"thd": -80.0}, {"rules": failing}, marginal=False)["more"][0]["state"] == "fail"      # a fail stays one
    bad = LM.grade("thd", dict(res, channels={"L": {"thdn": -79.0}}), {"thd": -80.0}, marginal=False)
    assert bad["pass"] is False and bad["marginalOff"] is True
    assert LM.grade("thd", res, {"thd": None}, marginal=False) is None              # nothing to grade: no verdict


def test_a_put_with_no_usable_points_is_refused_and_removes_nothing(tmp_path):
    """api2-16: a PUT of a limit curve, the weighting curve or the correction curve whose body gave no points list removed
    the curve that was set, answered 200, and a failing verdict turned to pass."""
    from app.client import Client, ClientError
    from app.server import AppServer
    c = controller(tmp_path)
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    try:
        cl = Client(srv.url, srv.token)
        run(c, "fr")
        tight = [[20, 0.5, 1.0], [20000, 0.5, 1.0]]
        cl.set_limit_curve("fr", tight, name="Tight")
        c.set_analysis("fr", "as measured", regrade=True, run=c.current["fr"])  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
        assert c.results("fr")["verdict"]["pass"] is False
        for body in ({"points": "20 0.5 1.0\n20000 0.5 1.0"}, {"points": {"20": [0.5, 1.0]}}, {"points": None}, {}, {"name": "Renamed"}):
            with pytest.raises(ClientError) as e:
                cl.request("PUT", "/api/v1/limits/curve/fr", body)
            assert e.value.status == 400 and e.value.code == "bad_limit", body
            assert c.more_limits()["curves"]["fr"]["name"] == "Tight" and c.results("fr")["verdict"]["pass"] is False
        cl.set_weighting([[20, -10], [1000, 0], [20000, -10]], name="Mine")
        cl.set_fr_curve([[20, 1], [1000, 0], [20000, 1]], name="Mic")
        for route, kept in (("/api/v1/weighting", lambda: c.settings["userWeighting"]["name"] == "Mine"),
                            ("/api/v1/fr/curve", lambda: c.settings["frCorrection"]["curve"]["name"] == "Mic")):
            for body in ({"name": "Renamed"}, {}, {"points": "20 0"}):
                with pytest.raises(ClientError) as e:
                    cl.request("PUT", route, body)
                assert e.value.status == 400 and e.value.code == "bad_curve" and kept(), (route, body)
            cl.request("PUT", route, {"points": None})                     # asked plainly: cleared
        assert "userWeighting" not in c.settings and not (c.settings.get("frCorrection") or {}).get("curve")
        cl.delete_limit_curve("fr")
        assert c.more_limits()["curves"] == {} and c.results("fr")["verdict"]["pass"] is True
    finally:
        c.shutdown()
        srv.stop()


def test_limits_on_readings_and_limit_curves_move_the_stamps_of_what_they_grade(tmp_path):
    """api2-21: GET /results' verdict changed with a limit on a reading or a limit curve, but state.stamps didn't move, so
    a script following the stamps kept a verdict that was no longer the app's."""
    c = controller(tmp_path)
    c.patch_settings({"tvf": {"pts": "1", "fft": 8192, "start": 100.0, "stop": 10000.0}})
    for m in ("thd", "fr", "tvf"):
        run(c, m)
    st = lambda: dict(c.state()["stamps"])
    s0 = st()
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": 5}])
    s1 = st()
    assert s1["thd"] > s0["thd"]
    assert c.set_analysis("thd", "as measured", regrade=True, run=c.current["thd"])["verdict"]["pass"] is False  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
    s1 = st()                                                           # (the regrade moves the page's stamp too)
    assert s1["noise"] == s0["noise"]                                   # nothing on show there: nothing to fetch again
    c.set_limit_curve("fr", {"points": [[20, 0.5, 1.0], [20000, 0.5, 1.0]]})
    s2 = st()
    assert s2["fr"] > s1["fr"] and s2["thd"] == s1["thd"] and s2["tvf"] == s1["tvf"]
    c.set_limit_curve("tvf", {"points": [[100, -160], [10000, -160]]})
    s3 = st()
    assert s3["tvf"] > s2["tvf"] and s3["fr"] == s2["fr"]
    c.set_limit_curve("tvf", {"points": [[100, -160], [10000, -160]]})     # the same again: nothing changed
    assert st() == s3
    # a setup bringing other limits moves them too
    su = c.setup()
    su["moreLimits"] = {"rules": [], "curves": {}}
    c.apply_setup(su)
    s4 = st()
    assert all(s4[m] > s3[m] for m in ("thd", "fr", "tvf")) and c.results("thd")["verdict"]["pass"] is True


def test_a_rule_grades_only_the_channels_that_played(tmp_path):
    # Generator channels = Left: the right input holds only the floor, and a rule set for both channels grades L alone
    # (as the measurement's own verdict does) rather than failing the run on R's -150 dB 'gain'
    c = controller(tmp_path)
    c.patch_settings({"path": {"chan": "Left"}})
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "channel": "LR", "min": -1.0},
                       {"meas": "fr", "reading": "Gain at 1 kHz", "channel": "LR", "min": -1.0}])
    for m in ("thd", "fr"):
        run(c, m)
        v = c.results(m)["verdict"]
        rule = v["more"][0]
        assert list(rule["values"]) == ["L"] and rule["state"] == "pass", (m, rule)
        assert v["pass"] is True and v["perChannel"] == {"L": True}, (m, v)


def test_a_rule_on_a_figure_of_the_whole_run_is_graded_whichever_channel_played():
    # Generator channels = Right: a trend's count of readings and its length are the run's, kept under L with nothing
    # under R; a rule on them is graded (and fails a bound the run breaks), while the balance R−L, which needs L, is not
    res = {"channelsPlayed": "R", "points": 19, "duration": 3.07, "channels": {"R": {}},
           "balance": {"first": 0.5, "last": 0.6, "worst": 0.7, "at": 1.0}}
    g = LM.grade_rules("trend", res, [{"meas": "trend", "reading": "Readings", "channel": "LR", "min": 1e9, "max": None, "margin": 0.0},
                                      {"meas": "trend", "reading": "  over", "channel": "LR", "min": 1.0, "max": None, "margin": 0.0},
                                      {"meas": "trend", "reading": "Balance, R−L, first", "channel": "LR", "min": None, "max": 0.0, "margin": 0.0}])
    assert g[0]["values"] == {"L": 19.0} and g[0]["state"] == "fail", g[0]
    assert g[1]["values"] == {"L": 3.07} and g[1]["state"] == "pass", g[1]
    assert g[2]["values"] == {} and g[2]["state"] == "not read", g[2]


def test_a_verdict_says_whether_limits_were_on_and_is_in_force_only_then():
    """Audit consistency2-1: every run is graded, but a verdict is in force (shown, counted, listed) only where the limits
    it was graded against were on. grade() says so in limitsOn; in_force() reads it, or, for a verdict kept before it
    carried one, its record's own limits."""
    res = {"meas": "thd", "channels": {"L": {"thdn": -70.0}}, "channelsPlayed": "L"}
    off = LM.grade("thd", res, {"thd": -100.0, "on": False})
    on = LM.grade("thd", res, {"thd": -100.0, "on": True})
    assert off["pass"] is False and off["limitsOn"] is False and LM.in_force(off) is False
    assert on["pass"] is False and on["limitsOn"] is True and LM.in_force(on) is True
    assert LM.grade("thd", res, {"thd": -100.0})["limitsOn"] is False                   # on left out: limits start off
    old = {"pass": False, "limit": -100.0}                                              # kept before the flag
    assert LM.in_force(old, {"thd": -100.0, "on": False}) is False
    assert LM.in_force(old, {"thd": -100.0, "on": True}) is True and LM.in_force(old) is True
    assert LM.in_force(dict(on, limitsOn=False), {"on": True}) is False                 # the verdict's own flag decides
    assert LM.in_force(None, {"on": True}) is False


def test_rules_whose_readings_a_run_has_not_give_no_verdict_never_a_pass_api2_11(tmp_path):
    # a measurement with no limit of its own and two rules on readings it doesn't have (typing slips): nothing was graded,
    # so there is no verdict, in the run's results, the runs list, the log and the report alike
    from app.report import make_report
    c = controller(tmp_path)
    c.patch_settings({"gen": {"signal": "Sine", "duration": 1.0, "fft": 8192, "level": -20}})
    c.set_limit_rules([{"meas": "gen", "reading": "THD+N (typo)", "max": -200.0}, {"meas": "gen", "reading": "Levl", "min": 10.0}])
    j = run(c, "gen")
    rid = j["runIds"][-1]
    assert j["results"][-1]["verdict"] is None and c.results("gen")["verdict"] is None
    assert [r for r in c.runs() if r["id"] == rid][0]["verdict"] is None
    assert [e for e in c.log() if e["kind"] == "run"][-1].get("verdict") is None
    rep = make_report(c, "csv", [rid])
    assert not [g for g in rep["grades"] if g["runId"] == rid and g["grade"] == "pass"]
    # one rule read beside them: graded on that one, the others not read
    c.set_limit_rules([{"meas": "gen", "reading": "Levl", "min": 10.0}, {"meas": "gen", "reading": "Level", "channel": "L", "min": -40.0}])
    v = c.set_analysis("gen", "as measured", regrade=True, run=c.current["gen"])["verdict"]  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
    assert v["pass"] and [x["state"] for x in v["more"]] == ["not read", "pass"]


def test_a_limit_curve_file_with_decimal_commas_is_read_as_written_or_refused_reports2_18(tmp_path):
    # a spreadsheet's export where the comma is the decimal mark: ±0.5 dB, never -0 / +5 dB
    assert LM.parse_curve_text("Hz;lowest;highest\n20;-0,5;0,5\n1000\t-0,5\t0,5\n20000;;0,5\n") == \
        [[20.0, -0.5, 0.5], [1000.0, -0.5, 0.5], [20000.0, None, 0.5]]
    # commas between whole numbers still separate, a decimal point elsewhere in the file
    assert LM.parse_curve_text("20,-1,1\n1000 -0.5 0.5\n") == [[20.0, -1.0, 1.0], [1000.0, -0.5, 0.5]]
    # decimal points on one line, decimal commas on another: refused with the line named, not guessed
    with pytest.raises(LM.LimitError) as e:
        LM.parse_curve_text("Hz;lowest;highest\n20;-1.5;1.5\n1000;-0,5;0,5\n")
    assert "Line 3 has a decimal comma" in str(e.value)
    # the verdict: a curve the flat loopback misses (at most -0.5 dB from 10 kHz) fails from the file as typed
    c = controller(tmp_path)
    try:
        run(c, "fr")
        typed = [[20, -0.5, 0.5], [1000, -0.5, 0.5], [10000, -1.5, -0.5], [20000, -1.5, -0.5]]
        c.set_limit_curve("fr", {"points": typed})
        assert c.set_analysis("fr", "as measured", regrade=True, run=c.current["fr"])["verdict"]["pass"] is False  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
        f = tmp_path / "mask.csv"
        f.write_text("Hz;lowest;highest\n20;-0,5;0,5\n1000;-0,5;0,5\n10000;-1,5;-0,5\n20000;-1,5;-0,5\n")
        assert c.set_limit_curve("fr", path=str(f))["curves"]["fr"]["points"] == [[float(x) for x in p] for p in typed]
        assert c.results("fr")["verdict"]["pass"] is False
        f.write_text("20;-1.5;1.5\n1000;-0,5;0,5\n")
        with pytest.raises(ApiError) as e:
            c.set_limit_curve("fr", path=str(f))
        assert e.value.status == 400 and e.value.code == "bad_limit" and "Line 2" in e.value.message
        assert c.more_limits()["curves"]["fr"]["points"][2] == [10000.0, -1.5, -0.5]      # the curve set stays
    finally:
        c.shutdown()


def test_a_limit_curve_file_with_two_decimal_marks_is_refused_reports_f03():
    """reports-05-b9-1: '20<tab>0,5' among lines with decimal points was taken as lowest 0, highest +5 dB at 20 Hz (two
    numbers and a third make a legal line). Refused, naming the line; quoted cells are read, not skipped as headings."""
    for text, words in (("20\t0,5\n1000\t0.5\n", "Line 1 has a decimal comma"),
                        ("20;-0.5;0.5\n31,5;-1;1\n", "Line 2 has a decimal comma"),
                        ("20,-0.5,0.5\n31,5,-1,1\n1000,-0.5,0.5\n", "Line 2 has 4 fields")):
        with pytest.raises(LM.LimitError) as e:
            LM.parse_curve_text(text)
        assert words in str(e.value), text
    assert LM.parse_curve_text('"Hz","lowest","highest"\n"20","-0.5","0.5"\n"1000","","0.5"\n') == \
        [[20.0, -0.5, 0.5], [1000.0, None, 0.5]]
    assert LM.parse_curve_text("20,-1,1\n1000,0,0.5\n") == [[20.0, -1.0, 1.0], [1000.0, 0.0, 0.5]]


def _hp_response(f0: float, f: np.ndarray) -> dict:
    """A frequency response's results as the analysis gives them: a first-order high-pass at f0 on both channels."""
    g = list(20 * np.log10(f / np.sqrt(f ** 2 + f0 ** 2)))
    return {"channelsPlayed": "LR", "refHz": 1000.0, "graph": {c: {"f": list(f), "gain": g} for c in "LR"}}


def test_a_limit_curve_passes_only_what_the_run_covered_safety2_15():
    """safety2-15: a ±1 dB curve from 20 Hz to 20 kHz passed, 'from 20 to 20000', on a 500 Hz to 5 kHz sweep of a device
    that fails it by 12.5 dB at 21 Hz. The curve now says what the run covered, and a run that doesn't reach its ends
    is not read in full: no pass, overall or for the curve."""
    curve = {"name": "Within 1 dB", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]}
    part = _hp_response(100.0, np.geomspace(532.654, 4783.447, 77))
    cv = LM.grade_curve("fr", part, curve)
    assert cv["pass"] is None and cv["whole"] is False and (cv["from"], cv["to"]) == (20.0, 20000.0)
    ch = cv["channels"]["L"]
    assert ch["pass"] is None and ch["whole"] is False and ch["by"] > 0
    assert ch["covered"]["from"] == pytest.approx(533, rel=2e-3) and ch["covered"]["to"] == pytest.approx(4783, rel=2e-3)
    v = LM._grade("fr", part, {"on": True}, {"curves": {"fr": curve}})
    assert v["pass"] is not True and v["perChannel"]["L"] is not True and v["curve"]["pass"] is None
    # the whole of it, swept: fails as before
    full = _hp_response(100.0, np.geomspace(21.423, 18885.132, 236))
    cv = LM.grade_curve("fr", full, curve)
    assert cv["pass"] is False and cv["whole"] is True and cv["channels"]["L"]["by"] == pytest.approx(-12.53, abs=0.05)
    # a flat device swept to within its own point spacing of the curve's ends passes as before
    flat = _hp_response(0.001, np.geomspace(21.423, 18885.132, 236))
    cv = LM.grade_curve("fr", flat, curve)
    assert cv["pass"] is True and cv["whole"] is True and LM._grade("fr", flat, {"on": True}, {"curves": {"fr": curve}})["pass"] is True
    # a stepped sweep whose first step plays bin-centred below the curve's start (17.6 Hz for 20 Hz) reaches it
    steps = [{"f": f, "L": {"thdn": -80.0}, "R": {"thdn": -80.0}} for f in (17.6, 23.4, 46.9, 99.6, 1000.0, 10002.0, 20003.0)]
    cv = LM.grade_curve("tvf", {"channelsPlayed": "LR", "steps": steps}, {"name": "x", "points": [[20.0, None, -60.0], [20000.0, None, -60.0]]})
    assert cv["pass"] is True and cv["whole"] is True and cv["channels"]["L"]["covered"]["from"] == pytest.approx(23.4)
    # and one stopping a decade short of the curve's end isn't read in full
    cv = LM.grade_curve("tvf", {"channelsPlayed": "LR", "steps": steps[:5]}, {"name": "x", "points": [[20.0, None, -60.0], [20000.0, None, -60.0]]})
    assert cv["pass"] is None and cv["whole"] is False


def test_a_report_names_a_curve_not_read_in_full_with_what_the_run_covered_safety2_15():
    from app import report as RP
    curve = {"name": "Within 1 dB", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]}
    v = LM._grade("fr", _hp_response(100.0, np.geomspace(532.654, 4783.447, 77)), {"on": True}, {"curves": {"fr": curve}})
    g = RP.grade("fr", v)
    assert g["grade"] == "fail" and RP.CURVE_PART in g["failed"]
    assert RP._cell_grade(g, 3.0) == "FAIL (the limit curve, not read in full)"
    assert "the limit curve, not read in full: covered 533 Hz to 4.78 kHz of 20 Hz to 20 kHz" in RP._grade_line(dict(g, runId="r0001", measurement="fr"))


def test_a_limit_curve_on_part_of_a_sweep_says_so_from_a_run_safety2_15(tmp_path):
    from qa403.dut import HighPass
    from qa403.fake import FakeAnalyzer
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_hp=HighPass(100.0), realtime=False))
    c.new_project("Limits")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "Filter"},
                      "fr": {"level": -20.0, "len": 65536, "range": "Auto", "start": 500.0, "stop": 5000.0}, "limits": {"on": True, "fr": 20.0}})
    c.connect()
    try:
        c.set_limit_curve("fr", {"name": "Within 1 dB", "points": [[20, -1, 1], [20000, -1, 1]]})
        run(c, "fr")
        v = c.results("fr")["verdict"]
        assert v["pass"] is not True and v["curve"]["pass"] is None
        cov = v["curve"]["channels"]["L"]["covered"]
        assert 450 < cov["from"] < 600 and 4000 < cov["to"] < 5500
    finally:
        c.shutdown()


def _tvf(points, played=None, thdn=-90.0):
    played = played or {}
    return {"channelsPlayed": "LR", "steps": [{"set": f, "f": played.get(f, f), "L": {"thdn": thdn.get(f, -90.0) if isinstance(thdn, dict) else thdn},
                                               "R": {"thdn": -90.0}} for f in points]}


THDN_CURVE = {"name": "THD+N at most -85", "points": [[20.0, None, -85.0], [20000.0, None, -85.0]]}


def test_a_coarse_sweep_does_not_reach_ends_it_never_came_near_safety_14_b11_1():
    """safety-14-b11-1: a stepped sweep of 200 Hz and 5 kHz alone was 'whole' against a curve from 20 Hz to 20 kHz, and
    passed it ('PASS by 45.7 dB'), the allowance at each end being the run's own spacing (25 times, 4.6 octaves) with no
    upper limit; the device failed the curve by 2.3 dB at 20.5 Hz. The allowance is at most a third of an octave."""
    cv = LM.grade_curve("tvf", _tvf([200.0, 5000.0]), THDN_CURVE)
    assert cv["whole"] is False and cv["pass"] is None
    assert all(ch["whole"] is False and ch["pass"] is None for ch in cv["channels"].values())
    v = LM._grade("tvf", dict(_tvf([200.0, 5000.0]), worst={"L": -90.0, "R": -90.0}), {"on": True}, {"curves": {"tvf": THDN_CURVE}})
    assert v["pass"] is not True and v["curve"]["pass"] is None
    # one step an octave (gate-b11-n4: counted as reaching up to an octave beyond its last point): 31.5 Hz is no 20 Hz
    octave = [31.5, 63.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
    cv = LM.grade_curve("tvf", _tvf(octave), THDN_CURVE)
    assert cv["whole"] is False and cv["pass"] is None
    # a third-octave sweep from 25 Hz to 16 kHz is within its own spacing of both ends, as before
    third = [25.0, 31.5, 40.0, 50.0, 1000.0, 10000.0, 12500.0, 16000.0]
    assert LM.grade_curve("tvf", _tvf(third), THDN_CURVE)["whole"] is True
    # a swept response's spacing is its own: points 1/48 octave apart reach an end 1/6 octave on (the floor) and no further
    f = np.geomspace(20 * 2 ** (1 / 6) * 0.999, 20000, 400)
    assert LM.grade_curve("fr", _hp_response(0.001, f), {"name": "x", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]})["whole"] is True
    f = np.geomspace(20 * 2 ** (1 / 4), 20000, 400)
    assert LM.grade_curve("fr", _hp_response(0.001, f), {"name": "x", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]})["whole"] is False


def test_a_step_is_graded_at_its_set_frequency_sweeps2_12():
    """sweeps2-12 / gate-b11-n4: the step set at 20 Hz played 17.6 Hz bin-centred, fell outside a curve from 20 Hz and
    went ungraded, while the run counted as reaching 20 Hz by it: the curve passed with that step 1 dB over it. A step is
    graded at the frequency it was set to, the one the curve names."""
    pts = [20.0, 25.0, 31.5, 1000.0, 20000.0]
    played = {20.0: 17.578, 25.0: 23.438, 31.5: 32.227, 1000.0: 999.0, 20000.0: 20001.0}
    cv = LM.grade_curve("tvf", _tvf(pts, played, {20.0: -84.0}), THDN_CURVE)
    assert cv["pass"] is False and cv["whole"] is True
    L = cv["channels"]["L"]
    assert L["by"] == pytest.approx(-1.0) and L["at"] == 20.0 and L["points"] == 5 and L["covered"]["from"] == 20.0


def _tvf_run(fs, fft, curve, **tvf):
    """A frequency sweep of a device with a 100 Hz high-pass (its THD+N worst at the bottom) on the simulated analyzer,
    graded against a THD+N curve."""
    from app import engine as E
    from app import settings as ST
    from qa403 import QA403
    from qa403.dut import HighPass
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_hp=HighPass(100.0), dut_noise=2e-5)
    qa = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=fs)
    qa.connect()
    try:
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.defaults()
        s = ST.validate_patch(s, {"tvf": dict({"settle": None, "floor": "Off", "level": -20.0, "fft": fft}, **tvf)})
        s = ST.validate_patch(s, {"analyzer": {"rate": fs}})
        r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    finally:
        qa.close()
    return r, LM.grade("tvf", r, {"tvf": None}, {"curves": {"tvf": LM.check_curve("tvf", curve)}})


def test_a_step_set_at_a_curve_s_first_point_and_played_on_the_bin_below_is_graded_sweeps2_12():
    """sweeps2-12 on the merge: a curve from 30 Hz, the sweep's step set at 30 Hz played on the bin below (29.3 Hz at
    96 kHz with 32768 points) and read: it was left out of the curve ('graded 3 of 4') and the curve passed while that
    step was over it. It is graded at its set frequency."""
    r, v = _tvf_run(96000, 32768, {"name": "Spec", "points": [[30, -65.0], [20000, -65.0]]}, pts="Custom", list="30, 100, 1k, 10k")
    first = r["steps"][0]
    assert first["set"] == 30 and first["f"] < 30 and first["L"]["thdn"] is not None and first["L"]["thdn"] > -65.0
    L = v["curve"]["channels"]["L"]
    assert L["points"] == 4 and L["at"] == 30.0 and L["by"] < 0 and v["curve"]["pass"] is False
    assert v["curve"]["ungraded"] == [] and L["ungraded"] == []


def test_a_step_inside_a_curve_with_no_thdn_figure_is_named_ungraded_sweeps2_12():
    """sweeps2-12: a step set inside a curve's span whose THD+N reads a dash (at 192 kHz with 32768 points the 20 Hz step
    plays on bin 3, too few up to read) was silently not graded, so the curve's pass read as covering it. The curve names
    it ungraded, each channel and the curve as a whole."""
    r, v = _tvf_run(192000, 32768, {"name": "Spec", "points": [[20, -60.0], [20000, -60.0]]})
    first = r["steps"][0]
    assert first["set"] == 20 and first["L"]["thdn"] is None
    cv = v["curve"]
    dashed = [float(st["set"]) for st in r["steps"] if st["L"]["thdn"] is None]       # 20 Hz, and 25 Hz on bin 4
    assert dashed[0] == 20.0 and cv["ungraded"] == dashed and cv["channels"]["L"]["ungraded"] == dashed
    assert cv["channels"]["L"]["points"] == len(r["steps"]) - len(dashed)
    # a step outside the curve's span is not the curve's to grade, so not named; a curve whose every step read is silent
    cv = LM.grade_curve("tvf", _tvf([10.0, 20.0, 1000.0, 20000.0], thdn={10.0: None, 20.0: -90.0}), THDN_CURVE)
    assert cv["ungraded"] == [] and cv["channels"]["L"]["ungraded"] == []
    cv = LM.grade_curve("tvf", _tvf([20.0, 1000.0, 20000.0], thdn={20.0: None, 1000.0: -90.0, 20000.0: -90.0}), THDN_CURVE)
    assert cv["ungraded"] == [20.0] and cv["channels"]["R"]["ungraded"] == []
    # a response's curve has no steps: no such list
    assert "ungraded" not in (LM.grade_curve("fr", {"channelsPlayed": "L", "graph": {"L": {"f": [20.0, 1000.0, 20000.0], "gain": [0.0, 0.0, 0.0]}}},
                                             {"name": "x", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]}) or {})


def test_a_run_is_graded_on_its_own_values_while_another_request_makes_readings():
    """consistency2-7: the raw values behind readings_rows were module-wide, so a request making run B's readings on
    another thread (the server answers each on its own) could refill them between run A's rows and its grading: A's Gain
    of -0.012 dB was graded as B's 20 dB and failed. Each call now keeps its own."""
    import copy
    import sys
    import threading
    import time
    from app import readings as RD
    A = {"meas": "thd", "channels": {c: {"level": -10.0, "fundamental": -10.0, "gain": -0.012, "thd": -75.0, "thdn": -69.9, "snr": 80.0} for c in "LR"},
         "tone": {"hz": 1000.0, "dbv": -10.0, "channels": "LR"}, "channelsPlayed": "LR"}
    B = copy.deepcopy(A)
    for c in "LR":
        B["channels"][c]["gain"], B["channels"][c]["thdn"] = 20.0, -20.0
    rules = [{"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0},
             {"meas": "thd", "reading": "THD+N", "channel": "LR", "min": None, "max": -60.0, "margin": 0.0}]
    stop, wrong, n = threading.Event(), [], [0]
    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)                     # threads take turns often, as requests answered at once may

    def other():
        while not stop.is_set():
            RD.readings_rows("thd", B)
    t = threading.Thread(target=other)
    t.start()
    try:
        end = time.monotonic() + 2.0
        while time.monotonic() < end and not wrong:
            g = LM.grade_rules("thd", A, rules)
            n[0] += 1
            if g[0]["values"] != {"L": -0.012, "R": -0.012} or g[1]["values"] != {"L": -69.9, "R": -69.9} or not all(x["state"] == "pass" for x in g):
                wrong.append([(x["values"], x["state"]) for x in g])
    finally:
        stop.set()
        t.join()
        sys.setswitchinterval(was)
    assert not wrong, wrong
    assert n[0] > 100


def test_a_curve_over_steps_that_all_read_a_dash_is_not_read_in_full_sweeps_10_b17_1():
    """sweeps-10-b17-1: a THD+N curve from 20 Hz to 28 Hz at 192 kHz with 32768 points holds only the steps set at 20 and
    25 Hz, both a dash: grade_curve returned None, the curve dropped out of the verdict without a word, and the run read
    PASS on its own limit. The curve is kept, each channel not graded at those steps, not read in full, and no pass."""
    from app import client as CL
    from app import report as RP
    curve = {"name": "Bass", "points": [[20, -80.0], [28, -80.0]]}
    r, v = _tvf_run(192000, 32768, curve)
    assert [st["L"]["thdn"] for st in r["steps"][:2]] == [None, None]
    cv = v["curve"]
    assert cv is not None and cv["pass"] is None and cv["ungraded"] == [20.0, 25.0] and v["pass"] is False
    for ch in cv["channels"].values():
        assert ch["pass"] is None and ch["points"] == 0 and ch["by"] is None and ch["covered"] is None and ch["ungraded"] == [20.0, 25.0]
    # with its own limit on and passed: the curve still keeps the run from a pass, and every surface names the steps
    own = LM.grade("tvf", r, {"tvf": -50.0, "on": True}, {"curves": {"tvf": LM.check_curve("tvf", curve)}})
    assert own["own"] is True and own["pass"] is False and own["curve"]["pass"] is None
    g = RP.grade("tvf", own)
    assert g["grade"] == "fail" and "not judged at 20 Hz, 25 Hz" in RP._grade_line(dict(g, runId="r1", measurement="tvf"))
    assert CL._verdict_lines(own, [])[-1] == "limit curve Bass: not read in full: not judged at 20 Hz, 25 Hz (no THD+N reading there)"


def test_a_curve_with_a_step_inside_its_span_ungraded_is_not_passed_gate_b17_n3():
    """gate-b17-n3 / sweeps-10-b17-2: a curve from 23 Hz whose 23 Hz step reads a dash passed, 'held' on the CLI and the
    graph head, though the step set at 23 Hz was never graded. A pass of a curve not graded at every step in its span is
    no pass: not read in full, naming the step, on every surface (the run list and a recipe's step go by verdict.pass)."""
    from app import client as CL
    from app import report as RP
    r, v = _tvf_run(192000, 32768, {"name": "Spec", "points": [[23, -60.0], [20000, -60.0]]}, pts="Custom", list="23, 28, 100, 1k, 10k, 20k")
    assert r["steps"][0]["L"]["thdn"] is None and r["steps"][1]["L"]["thdn"] is not None
    cv = v["curve"]
    assert cv["whole"] is True and cv["ungraded"] == [23.0] and cv["pass"] is None and v["pass"] is False
    assert all(ch["pass"] is None and ch["by"] >= 0 for ch in cv["channels"].values())
    assert CL._verdict_lines(dict(v, limitsOn=True), [])[-1] == "limit curve Spec: not read in full: not judged at 23 Hz (no THD+N reading there)"
    line = RP._grade_line(dict(RP.grade("tvf", v), runId="r1", measurement="tvf"))
    # the run reached both ends: no 'covered' span (that is for a run short of an end), the step named instead
    assert "FAIL: the limit curve, not read in full" in line and "covered" not in line and line.endswith("(limit curve not judged at 23 Hz: no THD+N reading there)")
    # one channel a dash at a step, the other read there: that channel alone is not read in full, and so the curve
    res = {"channelsPlayed": "LR", "steps": [{"set": f, "f": f, "L": {"thdn": -70.0}, "R": {"thdn": None if f == 20.0 else -70.0}}
                                             for f in (20.0, 25.0, 1000.0, 20000.0)]}
    cv = LM.grade_curve("tvf", res, LM.check_curve("tvf", {"name": "Spec", "points": [[20, -60.0], [20000, -60.0]]}))
    assert cv["channels"]["L"]["pass"] is True and cv["channels"]["R"]["pass"] is None and cv["pass"] is None
    # a channel that did not play has no steps of its own to be ungraded
    res = {"channelsPlayed": "L", "steps": [{"set": f, "f": f, "L": {"thdn": -70.0}} for f in (20.0, 1000.0, 20000.0)]}
    cv = LM.grade_curve("tvf", res, LM.check_curve("tvf", {"name": "Spec", "points": [[20, -60.0], [20000, -60.0]]}))
    assert list(cv["channels"]) == ["L"] and cv["pass"] is True and cv["ungraded"] == []
