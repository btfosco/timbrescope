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
    assert rows["RMS level"]["L"][0].startswith("-20.0") and rows["RMS level"]["L"][1].startswith("-10.0") and rows["RMS level"]["deltaL"].startswith("+10.0")
    assert rows["THD+N"]["deltaL"].startswith("-") and rows["THD+N"]["deltaL"].endswith(" dB")      # 10 dB more signal over the same noise
    three = c.compare("thd", ids)
    assert three["delta"] == "spread" and {r["reading"]: r for r in three["rows"]}["RMS level"]["deltaL"].startswith("20.0")
    text = CP.to_csv(three)
    assert text.splitlines()[0].startswith('analysis,"Recalculated on ') and three["analysis"] == "now"       # first: how the runs were analysed
    assert text.splitlines()[1].startswith("reading,") and "spread L" in text.splitlines()[1] and len(text.splitlines()) == len(three["rows"]) + 2
    def broken(rid):                                                   # a run that can't be analysed again: as measured, saying why
        raise ApiError(500, "analysis_failed", f"Couldn't analyse {rid}: its recording is gone")
    c.run_results, kept = broken, c.run_results
    off = c.compare("thd", ids[:2])
    assert all(r["note"].startswith("As measured: ") and "couldn't be recalculated: Couldn't analyse" in r["note"] for r in off["runs"])
    assert {r["reading"]: r for r in off["rows"]}["RMS level"]["L"][0].startswith("-20.0") and f"{ids[0]}: As measured" in CP.to_csv(off).splitlines()[0]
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


def test_a_driver_s_frequencies_above_1_khz_print_and_change_in_hertz():
    """Two drivers on the simulated jig, fs 1202.2 and 1262.4 Hz: the cells print in the row's one unit, 1200 Hz and
    1260 Hz (they printed 1.2 kHz over a raw value in hertz), the change is worked out from the values in hertz and
    printed as such (it read "+60.22 kHz"), and none of the row's words."""
    from app import engine as E
    from app import imp as Z
    from app import settings as ST
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer, LoudspeakerDriver
    recs = []
    for i, fs in enumerate((1200.0, 1260.0), 1):
        fake = FakeAnalyzer(jig=LoudspeakerDriver(re=5.6, le_h=0.02e-3, fs=fs, qms=3.0, qes=1.2, mms_g=0.3, sd_cm2=7.0))
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="unbalanced")
        s = ST.defaults()
        s["session"].update(dut="jig", device="part", rs=100.0)
        s["path"].update(mode="Unbalanced")
        recs.append({"id": f"r000{i}", "created": f"2026-11-18T10:0{i}:00", "name": None, "results": Z.analyse(Z.acquire(E.Ctx(qa, s)), s)})
    rows = {r["reading"]: r for r in CP.table("imp", recs)["rows"]}
    assert rows["Driver: fs"]["L"][0].startswith("1200 Hz,") and rows["Driver: fs"]["L"][1].startswith("1260 Hz,")
    assert rows["Driver: fs"]["deltaL"] == "+60 Hz (+5.0 % relative)"
    assert rows["Driver: f2"]["L"][0].split(",")[0].endswith(" Hz") and rows["Driver: f2"]["deltaL"].startswith("+81 Hz")
    assert all("|Z|" not in (r["deltaL"] or "") for k, r in rows.items() if k.startswith("Driver"))
    assert all("k" not in r["L"][i].split(",")[0] for k, r in rows.items() if k.startswith("Driver") for i in (0, 1))
    assert rows["Driver: Re"]["deltaL"] == "+0.0 Ω (+0.0 % relative)"
    assert CP._delta(["880 Hz", "1.02 kHz"]) == "+140 Hz (+15.9 % relative)"          # prefixes apart: one unit
    assert CP._delta(["1.2 kHz", "1.26 kHz"], raw=[1202.2, 1262.4]) == "+60.2 Hz (+5.0 % relative)"
    assert CP._delta(["1.2 kHz", "1.26 kHz"], raw=[1.2022, 1.2624]).startswith("+60 Hz")   # raw not in hertz: the printed figures
    assert CP._delta(["1 kHz", "1 V"]) is None


def test_a_cell_of_several_figures_changes_figure_by_figure():
    assert CP._delta(["-7.2 ° / -72.0 ° / -144.0 °", "-7.2 ° / -72.0 ° / -144.0 °"]) == "+0.0 ° / +0.0 ° / +0.0 °"
    assert CP._delta(["1.0 ° / 5.0 ° / 9.0 °", "1.5 ° / 5.0 ° / 9.0 °"]) == "+0.5 ° / +0.0 ° / +0.0 °"
    assert CP._delta(["100 % (-59.2 dB)", "100 % (-59.2 dB)"]) == "+0 %"
    assert CP._delta(["-140.0 ° at 19.4 kHz", "-140.0 ° at 19.4 kHz"]) == "+0.0 ° at 19.4 kHz"
    assert CP._delta(["1.0 ° / 5.0 °", "1.0 ° / 5.0 ° / 9.0 °"]) is None                   # not the same figures
    assert CP._delta(["5.6 Ω, the lowest |Z|", "5.6 Ω, the lowest |Z| at 10 Hz"]) is None


def test_runs_side_by_side_are_analysed_as_the_page_shows_them(tmp_path):
    """Two Level & distortion runs, one laid over the graph, then Weighting A: the table's figure for the run on show is
    its tile's (it gave the run as measured, 2 dB apart, without a word); analysis=measured gives that and says so."""
    c = Controller(Store(tmp_path, config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("P")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 32768, "xtalk": "Off"}})
        c.connect()
        ids = []
        for level in (-30.0, -10.0):
            c.patch_settings({"thd": {"level": level}})
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="probe")
            ids.append(c.wait_job(c.run("thd")["id"], 60)["runIds"][-1])
        c.set_overlays("thd", [ids[0]])
        before = {r["reading"]: r for r in c.compare("thd", analysis="measured")["rows"]}["THD+N"]["L"][1]
        c.patch_settings({"thd": {"weight": "A"}})
        tile = c.results("thd")["results"]["channels"]["L"]["thdn"]
        t = c.compare("thd")
        assert {r["reading"]: r for r in t["rows"]}["THD+N"]["L"][1] == f"{tile:.1f} dB" != before
        assert t["analysis"] == "now" and t["analysisWords"].startswith("Recalculated")
        m = c.compare("thd", analysis="measured")
        assert {r["reading"]: r for r in m["rows"]}["THD+N"]["L"][1] == before and m["analysis"] == "measured" and m["analysisWords"].startswith("As measured")
        assert CP.to_csv(t).splitlines()[0].startswith("analysis,\"Recalculated")
        with pytest.raises(ApiError) as e:
            c.compare("thd", analysis="later")
        assert e.value.code == "bad_analysis"
        saved = c.save_compare("thd", analysis="measured")
        assert open(saved["path"], encoding="utf-8").read().startswith('analysis,"As measured')
    finally:
        c.shutdown()


def test_runs_side_by_side_carry_the_page_s_input_referred_row_as_the_tile_does(tmp_path):
    """consistency-03-b7-1: with External gain 20 dB on Noise & hum the table (analysed as the page is set now) had only
    the noise at the analyzer's inputs, while the tile and the page's readings give it less the gain on a row of its own.
    The table now has that row too; as measured it doesn't, as each run was made."""
    c = Controller(Store(tmp_path, config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("P")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "noise": {"fft": 16384}})
        c.connect()
        ids = []
        for _ in range(2):
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="probe")
            ids.append(c.wait_job(c.run("noise")["id"], 60)["runIds"][-1])
        c.patch_settings({"noise": {"extGain": 20.0}})
        label = "  in dBV, input-referred (less the 20 dB external gain)"
        rows = {r["reading"]: r for r in c.compare("noise", ids)["rows"]}
        at = float(rows["Noise (band, weighting)"]["L"][1].split()[0])
        assert label in rows and float(rows[label]["L"][1].split()[0]) == pytest.approx(at - 20.0, abs=0.11)
        assert label not in {r["reading"] for r in c.compare("noise", ids, analysis="measured")["rows"]}
    finally:
        c.shutdown()


def _tweeter(rid, fs):
    """A run record of a driver whose resonance is above 1 kHz, its parameters read by app.ts from the textbook model's
    impedance curve (Re 5.6 Ω, Le 30 µH, a resonance of Q 3 at fs)."""
    import numpy as np
    from app import ts as TS
    f = np.geomspace(100, 20000, 400)
    z = 5.6 + 2j * np.pi * f * 30e-6 + 12.0 / (1 + 1j * 3.0 * (f / fs - fs / f))
    mag, ph = np.abs(z), np.degrees(np.angle(z))
    Z = {"z1k": float(np.interp(1000, f, mag)), "phase1k": float(np.interp(1000, f, ph)), "at1k": {"r": 5.6, "lH": 30e-6},
         "min": {"ohm": float(mag.min()), "hz": float(f[mag.argmin()])}, "max": {"ohm": float(mag.max()), "hz": float(f[mag.argmax()])},
         "z20": None, "z20k": float(mag[-1])}
    return {"id": rid, "created": "2026-11-18T10:00:00", "results": {"channels": {"Z": Z}, "rs": 100.0, "ts": TS.readout(f, mag, ph)}}


def test_a_raw_value_stands_behind_a_cell_only_in_the_cell_s_own_unit():
    """fs read 1203.8 and 1254.1 Hz: the cells print 1200 Hz and 1250 Hz (not 1.2 kHz over a raw value in hertz), and the
    change is +50 Hz (it read "+50.32 kHz"); f2 +66 Hz. A raw value is used only where it is the figure printed."""
    a, b = _tweeter("r0001", 1200.0), _tweeter("r0002", 1250.0)
    assert round(a["results"]["ts"]["fs"], 1) == 1203.8 and round(b["results"]["ts"]["fs"], 1) == 1254.1
    rows = {r["reading"]: r for r in CP.table("imp", [a, b])["rows"]}
    assert [c.split(",")[0] for c in rows["Driver: fs"]["L"]] == ["1200 Hz", "1250 Hz"]
    assert rows["Driver: fs"]["deltaL"] == "+50 Hz (+4.2 % relative)"
    assert rows["Driver: f2"]["deltaL"].startswith("+66 Hz ")
    assert all(c.split(",")[0].endswith(" Ω") and " k" not in c.split(",")[0] for k in ("Driver: Re", "Driver: Zmax") for c in rows[k]["L"])
    assert "kHz" not in CP._delta(["1.20 kHz", "1.25 kHz"], raw=[1203.8, 1254.1])
    assert CP._delta(["1200 Hz", "1250 Hz"], raw=[1203.8, 1254.1]) == "+50 Hz (+4.2 % relative)"   # 3 significant figures: agrees
    assert CP._delta(["1200 Hz", "1250 Hz"], raw=[1.2038, 1.2541]) == "+50 Hz (+4.2 % relative)"   # raw in kHz: the printed figures
    assert CP._delta(["-62.3 dB", "-60.1 dB"], raw=[-62.31, -60.14]) == "+2.2 dB"                   # the raw values themselves
    assert CP._delta(["-62.3 dB", "-60.1 dB"], raw=[-6.23, -60.14]) == "+2.2 dB"                    # one that disagrees: the printed figures


def test_the_same_run_twice_differs_by_nothing_while_another_request_makes_readings():
    """consistency2-7: runs side by side read the raw values readings_rows left module-wide, so another request making a
    run's readings on another thread could put its values under one column: the same run twice read a Gain change of
    +20.012 dB. (A raw value is now used only where it agrees with the cell printed, so another run's shows where it
    prints the same: -0.0124 dB under A's -0.0116 dB, both -0.012 dB, read a change of -0.001 dB.) Each call now keeps
    its own."""
    import copy
    import sys
    import threading
    import time
    from app import readings as RD
    A = {"meas": "thd", "channels": {c: {"level": -10.0, "fundamental": -10.0, "gain": -0.0116, "thd": -75.0, "thdn": -69.9, "snr": 80.0} for c in "LR"},
         "tone": {"hz": 1000.0, "dbv": -10.0, "channels": "LR"}, "channelsPlayed": "LR"}
    B = copy.deepcopy(A)
    for c in "LR":
        B["channels"][c]["gain"] = -0.0124
    recs = [{"id": "rA1", "created": "2026-11-11T10:00:00", "results": A}, {"id": "rA2", "created": "2026-11-11T10:05:00", "results": A}]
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
            row = next(r for r in CP.table("thd", recs)["rows"] if r["reading"] == "Gain")
            n[0] += 1
            if (row["deltaL"], row["deltaR"]) != ("+0.000 dB", "+0.000 dB"):
                wrong.append((row["deltaL"], row["deltaR"]))
    finally:
        stop.set()
        t.join()
        sys.setswitchinterval(was)
    assert not wrong, wrong
    assert n[0] > 100


def test_noise_snr_rows_name_their_reference_and_runs_against_different_ones_are_not_differenced(tmp_path):
    """consistency2-8: Noise & hum's row was the bare 'SNR', the CSV gave no reference, and side by side a run against 6 dBV
    and one against 0 dBV of the same noise read 'change -6.0 dB', the typed reference alone."""
    from app import limits as LM
    from app import readings as RD
    c = Controller(Store(tmp_path, config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("P")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "noise": {"fft": 16384, "snrRef": 6.0}})
        c.connect()
        ids = []
        for ref in (6.0, 0.0):
            c.patch_settings({"noise": {"snrRef": ref}})
            j = c.wait_job(c.run("noise")["id"], 60)
            assert j["state"] == "done"
            ids.append(j["runIds"][-1])
        recs = [c.run_record(i) for i in ids]
        assert recs[0]["results"]["snrRef"] == 6.0
        labels = [row[0] for row in RD.readings_rows("noise", recs[0]["results"])]
        assert "SNR re 6 dBV" in labels and "SNR" not in labels
        assert "SNR reference level,6 dBV" in c.run_csv(ids[0], analysis="measured").splitlines()
        t = CP.table("noise", recs)
        snr = {r["reading"]: r for r in t["rows"] if r["reading"].startswith("SNR re")}
        assert set(snr) == {"SNR re 6 dBV", "SNR re 0 dBV"}                 # two readings, each its own run's
        assert all(r["deltaL"] is None and r["deltaR"] is None for r in snr.values())
        assert snr["SNR re 6 dBV"]["L"][1] == "" and snr["SNR re 0 dBV"]["L"][0] == ""
        # a rule kept from before, naming the bare 'SNR', still grades the row
        g = LM.grade_rules("noise", recs[0]["results"], [{"meas": "noise", "reading": "SNR", "channel": "LR", "min": 100.0, "max": None, "margin": 0.0}])
        assert g[0]["state"] in ("pass", "fail") and set(g[0]["values"]) == {"L", "R"}
        assert g[0]["values"]["L"] == pytest.approx(recs[0]["results"]["channels"]["L"]["snr"])
        # a rule kept under the row's name before 0.24.0 ('SNR against 6 dBV') grades the same row, named as it is now
        g = LM.grade_rules("noise", recs[0]["results"], [{"meas": "noise", "reading": "SNR against 6 dBV", "channel": "LR", "min": 100.0, "max": None, "margin": 0.0}])
        assert g[0]["reading"] == "SNR re 6 dBV" and g[0]["values"]["L"] == pytest.approx(recs[0]["results"]["channels"]["L"]["snr"])
        # a record kept before its results held the reference takes the settings', else stays 'SNR'
        old = {k: v for k, v in recs[0]["results"].items() if k != "snrRef"}
        assert "SNR re 6 dBV" in [row[0] for row in RD.readings_rows("noise", old, {"snrRef": 6.0})]
        assert "SNR" in [row[0] for row in RD.readings_rows("noise", old)]
    finally:
        c.shutdown()
