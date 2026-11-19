"""Runs side by side: a measurement's readings with a column per run and what changed; noise in three bands."""
import pytest

from app import compare as CP
from app.controller import ApiError, Controller
from app.store import Store


def test_differences_are_worked_out_only_where_they_mean_something():
    assert CP._delta(["-62.3 dB", "-60.1 dB"]) == "+2.2 dB"                       # dB: the change itself
    assert CP._delta(["-20.009 dBV", "-10.010 dBV"]) == "+9.999 dB"               # two levels differ by dB, not dBV
    assert CP._delta(["2.000 V", "2.500 V"]) == "+0.500 V (+25.0 % relative)"              # volts: the change and its share
    assert CP._delta(["0.2000 Ω", "0.1000 Ω"]) == "-0.1000 Ω (-50.0 % relative)"
    assert CP._delta(["1.00", "1.00"]) == "+0.00 (+0.0 % relative)" and CP._delta(["-0.010 dB", "-0.010 dB"]) == "+0.000 dB"
    assert CP._delta(["-62.3 dB", "—"]) is None and CP._delta(["1 V", "1 W"]) is None and CP._delta(["ripple", "ripple"]) is None
    assert CP._delta(["-62.3 dB"]) is None
    assert CP._delta(["-60.0 dB", "-70.0 dB", "-65.5 dB"]) == "10.0 dB"           # more than two: the spread
    recs = [{"id": "r0001", "created": "2026-11-11T10:00:00", "results": {"loadOhms": 8.0}},
            {"id": "r0002", "created": "2026-11-11T10:05:00", "results": {"loadOhms": 4.0}}]
    assert CP.labels(recs) == ["8 Ω", "4 Ω"]                                      # by load where the loads differ
    recs[1]["results"]["loadOhms"] = 8.0
    assert CP.labels(recs) == ["r0001 · 10:00", "r0002 · 10:05"]
    recs[0]["name"] = "Before"
    assert CP.labels(recs)[0] == "Before"


def test_a_reading_with_words_after_its_unit_takes_the_unit_s_rule():
    """channels-8: 'dB at 1 kHz' was taken for the unit, so a change in dB got a '% relative' and dBV stayed dBV."""
    assert CP._delta(["62.3 dB at 1 kHz", "63.3 dB at 1 kHz"]) == "+1.0 dB at 1 kHz"
    assert CP._delta(["-20.0 dBV at 1 kHz", "-10.0 dBV at 1 kHz"]) == "+10.0 dB at 1 kHz"
    assert CP._delta(["179.9 ° at 20 Hz", "-179.9 ° at 20 Hz"]) == "+0.2 ° at 20 Hz"            # the angle's wrap too
    assert CP._delta(["2.000 V at 1 kHz", "2.500 V at 1 kHz"]) == "+0.500 V at 1 kHz (+25.0 % relative)"
    assert CP._delta(["62.3 dB at 1 kHz", "63.3 dB at 10 kHz"]) is None                    # not the same reading
    assert CP._parse("62.3 dB at 1 kHz") == (62.3, "dB at 1 kHz", 1)                       # (as the limits read it)


def test_the_spread_of_three_angles_is_taken_on_the_circle():
    """channels-9: the spread of three or more angles was max less min wrapped into ±180: -2.0° for 179°, -179° and 178°."""
    assert CP._delta(["179.0 °", "-179.0 °", "178.0 °"]) == "3.0 °"
    assert CP._delta(["170.0 °", "-175.0 °", "0.0 °"]) == "185.0 °"
    assert CP._delta(["10.0 °", "20.0 °", "30.0 °"]) == "20.0 °"
    assert CP._delta(["179.0 °", "-179.0 °"]) == "+2.0 °"


def test_a_frequency_of_a_kilohertz_or_more_and_a_run_s_length_side_by_side():
    def zout(i, at):
        return {"id": f"r000{i}", "created": f"2026-11-16T10:0{i}:00", "name": None,
                "results": {"meas": "zout", "nominal": 8.0, "channels": {c: {"worst": 0.05, "worstAt": at, "z1k": 0.04} for c in "LR"}}}
    t = CP.table("zout", [zout(1, 1200.0), zout(2, 1500.0)])
    at = next(r for r in t["rows"] if r["reading"] == "  at")
    assert at["L"] == ["1200 Hz", "1500 Hz"] and at["deltaL"] == "+300 Hz (+25.0 % relative)"        # not "+300.0 kHz"
    t = CP.table("zout", [zout(1, 980.0), zout(2, 1020.0)])                                           # either side of 1 kHz: one unit
    assert next(r for r in t["rows"] if r["reading"] == "  at")["deltaL"].startswith("+40 Hz")

    def trend(i, n, secs):
        return {"id": f"r000{i}", "created": f"2026-11-16T10:0{i}:00", "name": None,
                "results": {"meas": "trend", "points": n, "duration": secs, "channels": {}}}
    t = CP.table("trend", [trend(1, 25, 4.1), trend(2, 37, 6.14)])                   # runs of different lengths share their rows
    assert [(r["reading"], r["L"]) for r in t["rows"]] == [("Readings", ["25", "37"]), ("  over", ["4.1 s", "6.14 s"])]
    assert t["rows"][0]["deltaL"].startswith("+12") and t["rows"][1]["deltaL"].startswith("+2.04 s")


def test_runs_side_by_side_through_the_controller(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Compare")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off"}})
    c.connect()
    with pytest.raises(ApiError) as e:
        c.compare("thd")
    assert e.value.code == "nothing_on_show"
    ids = []
    for level in (-20.0, 0.0, -10.0):
        c.patch_settings({"thd": {"level": level}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        j = c.wait_job(c.run("thd")["id"], 60)
        assert j["state"] == "done"
        ids.append(j["runIds"][-1])
    one = c.compare("thd")                                             # nothing laid over: the run on show alone
    assert [r["id"] for r in one["runs"]] == [ids[2]] and one["delta"] is None and one["rows"][0]["deltaL"] is None
    c.set_overlays("thd", [ids[0]])
    two = c.compare("thd")                                             # the overlay first, then the run on show
    assert [r["id"] for r in two["runs"]] == [ids[0], ids[2]] and two["delta"] == "difference"
    rows = {r["reading"]: r for r in two["rows"]}
    assert rows["Level"]["L"][0].startswith("-20.0") and rows["Level"]["L"][1].startswith("-10.0") and rows["Level"]["deltaL"].startswith("+10.0")
    assert rows["THD+N"]["deltaL"].startswith("-") and rows["THD+N"]["deltaL"].endswith(" dB")      # 10 dB more signal over the same noise
    three = c.compare("thd", ids)
    assert three["delta"] == "spread" and {r["reading"]: r for r in three["rows"]}["Level"]["deltaL"].startswith("20.0")
    text = CP.to_csv(three)
    assert text.splitlines()[0].startswith('analysis,"Analysed again on ') and three["analysis"] == "now"       # first: how the runs were analysed
    assert text.splitlines()[1].startswith("reading,") and "spread L" in text.splitlines()[1] and len(text.splitlines()) == len(three["rows"]) + 2
    def broken(rid):                                                   # a run that can't be analysed again: as measured, saying why
        raise ApiError(500, "analysis_failed", f"Couldn't analyse {rid}: its recording is gone")
    c.run_results, kept = broken, c.run_results
    off = c.compare("thd", ids[:2])
    assert all(r["note"].startswith("As measured: ") and "couldn't be analysed again: Couldn't analyse" in r["note"] for r in off["runs"])
    assert {r["reading"]: r for r in off["rows"]}["Level"]["L"][0].startswith("-20.0") and f"{ids[0]}: As measured" in CP.to_csv(off).splitlines()[0]
    c.run_results = kept
    c.patch_settings({"noise": {"fft": 16384}})
    j = c.wait_job(c.run("noise")["id"], 60)
    with pytest.raises(ApiError) as e:
        c.compare("thd", [ids[0], j["runIds"][-1]])
    assert e.value.code == "wrong_measurement"
    with pytest.raises(ApiError) as e:
        c.compare("thd", ids * 3 + ["r9999"])
    assert e.value.code in ("too_many_runs", "no_such_run")
    # noise in three bands: on white noise the band from 400 Hz is a shade under the whole audio band, the wide one a shade over
    b = c.results("noise")["results"]["channels"]["L"]["bands"]
    assert b["noHum"] < b["audio"] < b["wide"] and b["audio"] - b["noHum"] < 0.3 and c.results("noise")["results"]["bandsWide"] == [10.0, 21000.0]
    names = [r["reading"] for r in c.compare("noise")["rows"]]
    assert "Noise, 400 Hz – 20 kHz (hum left out)" in names and "Noise, 10 Hz – 21 kHz" in names


def test_two_cmrr_runs_by_different_methods_say_which_is_which():
    """channels-10: a balanced-source run and an IEC 10 ohm run compared as a 26 dB 'change' with no row naming the
    method; the readings (and so the table, the report and the CSV) now lead with it."""
    def rec(i, method, worst):
        return {"id": f"r000{i}", "created": f"2026-11-18T10:0{i}:00", "name": None,
                "results": {"meas": "cmrr", "method": method, "channelsPlayed": "L", "summary": "",
                            "channels": {"L": {"worst": {"db": worst, "hz": 10025.4, "bound": False}, "counted": 10, "floorWorst": None}, "R": None}}}
    t = CP.table("cmrr", [rec(1, "Balanced source", 92.0), rec(2, "IEC 60268-3, 10 Ω imbalance", 66.0)])
    row = next(r for r in t["rows"] if r["reading"] == "Method")
    assert row["L"] == ["Balanced source", "IEC 60268-3, 10 Ω imbalance"] and row["deltaL"] is None
