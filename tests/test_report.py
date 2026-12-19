"""Reports: grading against the limits, runs side by side, what a run's page and CSV say, and pages laid out so that
nothing is cut at an edge or printed over its neighbour. Demo only."""
import csv
import re

import pytest

pytest.importorskip("matplotlib")

from app import compare as CP                                       # noqa: E402
from app import report as RP                                        # noqa: E402
from app.controller import ApiError, Controller                     # noqa: E402
from app.readings import drive_line, readings_rows                  # noqa: E402
from app import readings as RD                                      # noqa: E402
from app.store import Store                                         # noqa: E402
from app import words as W                                          # noqa: E402
from qa403.fake import FakeAnalyzer                                 # noqa: E402

BY = "the report tests"


def amp():
    return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=amp)
    c.new_project("Report tests", {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0})
    # (a range that reads the 20 dB amplifier's output: at the default +6 dBV the analyzer's input clips, and a clipped run's
    # readings are the analyzer's, not the device's)
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "xtalk": "Off", "range": 24}, "fr": {"len": 65536}, "noise": {"fft": 8192}})
    c.connect()
    yield c
    c.shutdown()


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)


def through(c, job):
    for _ in range(40):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            assert j["state"] == "done", j
            return j
        p = j.get("prompt") or {}
        c.continue_job(j["id"], by=BY, answer="230 V" if p.get("note") else None)
    raise AssertionError("the job never ended")


def pages(monkeypatch, ctl, *a, **kw):
    """A report made, and what each page of the PDF holds: [(fig texts [(x, y, text, size, weight, ha)], axes titles)]."""
    got = []
    save = RP._Book.save

    def keep(book, fig):
        if not book.dry:
            texts = [(t.get_position()[0], t.get_position()[1], t.get_text(), t.get_fontsize(), t.get_fontweight(), t.get_ha(),
                      t.get_fontstyle()) for t in fig.texts]
            titles = [ax.get_title(loc="left") for ax in fig.axes if ax.get_title(loc="left")]
            got.append((texts, titles))
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    res = RP.make_report(ctl, *a, **kw)
    return res, got


# -- grading ----------------------------------------------------------------------------------------------------------------
def test_a_tolerance_grades_marginal_past_three_quarters_used_and_an_absolute_limit_keeps_its_margin():
    fr = lambda lim, dev, ok=True: RP.grade("fr", {"metric": "Deviation from 1 kHz", "limit": lim, "values": {"L": dev, "R": dev / 2}, "pass": ok})   # noqa: E731
    # ±0.2 dB: flat within 0.007 dB passes (it read MARGINAL against the 3 dB margin before); 0.16 dB used is marginal
    assert fr(0.2, 0.0068)["grade"] == "pass" and fr(0.2, 0.0068)["used"] == pytest.approx(0.034, abs=0.001)
    assert fr(0.2, 0.14)["grade"] == "pass" and fr(0.2, 0.16)["grade"] == "marginal" and fr(0.2, 0.24, False)["grade"] == "fail"
    # ±1 dB the same way, whatever the margin in dB asked for
    assert fr(1.0, 0.5)["grade"] == "pass" and fr(1.0, 0.75)["grade"] == "pass" and fr(1.0, 0.76)["grade"] == "marginal"
    assert RP.grade("fr", {"metric": "Deviation", "limit": 1.0, "values": {"L": 0.5}, "pass": True}, margin_db=40.0)["grade"] == "pass"
    assert fr(1.0, 0.5)["byDb"] == pytest.approx(0.5)                      # the dB of tolerance left
    # an absolute limit keeps the margin in dB
    thd = lambda v: RP.grade("thd", {"metric": "THD+N", "limit": -80.0, "values": {"L": v}, "pass": v <= -80.0})   # noqa: E731
    assert thd(-81.0)["grade"] == "marginal" and thd(-90.0)["grade"] == "pass" and thd(-79.0)["grade"] == "fail"
    # a limit the reading must reach (S/N against a reference): the room is how far the worse channel is over it
    sn = lambda vals: RP.grade("noise", {"metric": "S/N against 0 dBV", "limit": 80.0, "values": vals, "atLeast": True,   # noqa: E731
                                         "pass": min(vals.values()) >= 80.0})
    assert sn({"L": 116.6, "R": 116.7})["grade"] == "pass" and sn({"L": 116.6, "R": 116.7})["byDb"] == pytest.approx(36.6)
    assert sn({"L": 116.6, "R": 116.7})["unit"] == "dB" and sn({"L": 81.0, "R": 90.0})["grade"] == "marginal"
    assert sn({"L": 79.0, "R": 90.0})["grade"] == "fail"


def test_a_limit_curve_s_ungraded_steps_are_named_on_the_grade_line_sweeps2_12():
    """sweeps2-12: a step inside a limit curve's span with no THD+N figure was not graded and nothing said so, so a pass
    read as covering it. The grade line names it."""
    v = {"metric": "THD+N", "limit": None, "values": {}, "pass": True,
         "curve": {"name": "Spec", "pass": True, "from": 20.0, "to": 20000.0, "whole": True, "ungraded": [20.0],
                   "channels": {"L": {"pass": True, "by": 1.1, "at": 23.44, "points": 30, "whole": True, "ungraded": [20.0],
                                      "covered": {"from": 23.44, "to": 20000.0}}}}}
    g = RP.grade("tvf", v)
    assert g["curveUngraded"] == [20.0]
    assert RP._grade_line(dict(g, runId="r0001", measurement="tvf")).endswith("(limit curve not judged at 20 Hz: no THD+N reading there)")
    v["curve"]["ungraded"] = []
    assert "not judged" not in RP._grade_line(dict(RP.grade("tvf", v), runId="r0001", measurement="tvf"))

def test_marginal_has_a_floor_and_a_step_may_grade_pass_or_fail_only():
    """R8: a ± tolerance tighter than 0.2 dB has no marginal band (three quarters of ±0.1 dB is inside the analyzer's own
    flatness): pass or fail, and its line says why; ±0.2 dB is graded as before. A verdict whose recipe step grades pass
    or fail only (marginalOff) is never marginal, and its fail stays a fail."""
    fr = lambda lim, dev, ok=True, **kw: RP.grade("fr", dict({"metric": "Deviation from 1 kHz", "limit": lim, "values": {"L": dev}, "pass": ok}, **kw))   # noqa: E731
    tight = fr(0.1, 0.09)
    assert tight["grade"] == "pass" and tight["tight"] and tight["used"] == pytest.approx(0.9)
    assert fr(0.1, 0.12, False)["grade"] == "fail" and fr(0.19, 0.18)["grade"] == "pass"
    assert fr(0.2, 0.18)["grade"] == "marginal" and not fr(0.2, 0.18)["tight"]
    line = RP._grade_line(dict(tight, runId="r0001", measurement="fr"))
    assert line.endswith("PASS: 90 % of the tolerance used (a tolerance under ±0.2 dB isn't graded marginal)"), line
    assert "isn't graded marginal" not in RP._grade_line(dict(fr(0.1, 0.05), runId="r0001", measurement="fr"))    # said only where it mattered
    thd = lambda v, **kw: RP.grade("thd", dict({"metric": "THD+N", "limit": -80.0, "values": {"L": v}, "pass": v <= -80.0}, **kw))   # noqa: E731
    assert thd(-81.0)["grade"] == "marginal" and thd(-81.0, marginalOff=True)["grade"] == "pass"
    assert thd(-79.0, marginalOff=True)["grade"] == "fail" and fr(0.5, 0.45, marginalOff=True)["grade"] == "pass"
    off = thd(-81.0, marginalOff=True)
    assert off["marginalOff"] and RP._grade_line(dict(off, runId="r0002", measurement="thd")).endswith(
        "PASS by 1.0 dB (its sequence step grades pass or fail only)")
    assert RP._grade_line(dict(thd(-95.0, marginalOff=True), runId="r0003", measurement="thd")).endswith("PASS by 15.0 dB")   # said where it mattered


def test_a_rule_passed_inside_its_margin_grades_the_run_marginal_in_the_report_as_on_the_page(ctl, monkeypatch):
    """Final pass, F7: the page grades a run MARGINAL where a limit on one of its readings passed inside its own margin
    (the verdict's marginal), and the report graded it PASS, as it looked only at the measurement's own limit and the
    curve. The report grades it MARGINAL too, naming the rule and then the room its own limit kept; its own limit close
    as well, that comes first. A run whose recipe step grades pass or fail only, or a rule with room, stays a pass."""
    from app import limits as LM
    res = {"meas": "thd", "channels": {"L": {"thdn": -95.0, "gain": 0.05}}, "channelsPlayed": "L"}
    rules = [{"meas": "thd", "reading": "Gain", "channel": "LR", "min": -0.1, "max": 0.1, "margin": 0.2}]
    v = LM.grade("thd", res, {"thd": -80.0}, {"rules": rules})
    assert v["pass"] and v["marginal"]                                                     # MARGINAL on the page
    g = RP.grade("thd", v)
    assert g["grade"] == "marginal" and g["inMargin"] == ["Gain"]
    assert RP._grade_line(dict(g, runId="r0001", measurement="thd")).endswith(
        "MARGINAL: Gain inside its margin; its own limit passed by 15.0 dB")
    assert RP._cell_grade(g, RP.MARGIN_DB) == "MARGINAL (Gain inside its margin)"
    close = RP.grade("thd", LM.grade("thd", dict(res, channels={"L": {"thdn": -81.0, "gain": 0.05}}), {"thd": -80.0}, {"rules": rules}))
    assert RP._grade_line(dict(close, runId="r0002", measurement="thd")).endswith("MARGINAL passes by 1.0 dB; also Gain inside its margin")
    assert RP._cell_grade(close, RP.MARGIN_DB) == "MARGINAL (also Gain inside its margin)"
    assert RP.grade("thd", LM.grade("thd", res, {"thd": -80.0}, {"rules": rules}, marginal=False))["grade"] == "pass"
    assert RP.grade("thd", LM.grade("thd", res, {"thd": -80.0}, {"rules": [dict(rules[0], margin=0.01)]}))["grade"] == "pass"
    # a run on the demo amplifier (20 dB of gain): its gain inside the rule's 1 dB margin, its THD+N far under its limit
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}, "thd": {"drive": "Generator", "level": -30.0}})
    ctl.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": 19.5, "max": 20.5, "margin": 1.0}])
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    page = ctl.results("thd")["verdict"]
    assert page["pass"] and page["marginal"] and page["own"] is True
    out, got = pages(monkeypatch, ctl, "pdf", [rid])
    assert [x["grade"] for x in out["grades"]] == ["marginal"]
    text = " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())
    # (a report of one run: its grade among the report's own lines over its page, as the summary page gave it)
    assert "Against the limits: " in text and "MARGINAL: Gain inside its margin; its own limit passed by" in text


def test_a_recipe_step_marked_marginal_false_is_graded_pass_or_fail_only(ctl, tmp_path, monkeypatch):
    """R8: two steps alike but for marginal false: against a 40 dB margin the first reads marginal, the second pass, in
    the report, the run's record, the project's list of runs, the page and a re-analysis."""
    from app.client import Client
    from app.server import AppServer
    step = {"meas": "thd", "base": "defaults", "limit": -70, "settings": {"thd": {"fft": 8192, "xtalk": "Off", "level": -30.0}}}
    rid = ctl.save_recipe({"name": "Production check", "session": {"dut": "device"}, "about": "Twice.", "needs": "Nothing.",
                           "steps": [dict(step, name="Graded with a margin"), dict(step, name="Pass or fail", marginal=False)]},
                          None, "replace")["id"]
    assert ctl._stored_recipe(rid)["steps"][1]["marginal"] is False and "marginal" not in ctl._stored_recipe(rid)["steps"][0]
    confirm(ctl)
    j = through(ctl, ctl.run_recipe(rid, show=False))
    a, b = j["runIds"]
    ra, rb = ctl.run_record(a), ctl.run_record(b)
    assert "marginalOff" not in ra["verdict"] and rb["verdict"]["marginalOff"] is True and rb["verdict"]["marginal"] is False
    assert rb["recipe"]["marginal"] is False and "marginal" not in ra["recipe"]
    assert [(r.get("recipe") or {}).get("marginal") for r in ctl.session.runs[-2:]] == [None, False]
    assert j["results"][1]["verdict"]["marginalOff"] is True
    res, got = pages(monkeypatch, ctl, "pdf", [a, b], margin_db=40)
    grades = {g["runId"]: g for g in res["grades"]}
    text = " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())
    assert f"{a} · Graded with a margin (Level & distortion)" in text and "MARGINAL passes by" in text
    assert "PASS by" in text and "(its sequence step grades pass or fail only)" in text
    assert grades[a]["grade"] == "marginal" and grades[b]["grade"] == "pass" and grades[b]["marginalOff"], grades      # THD+N about −100 dB
    assert ctl.results("thd")["runId"] == b and ctl.results("thd")["verdict"]["marginalOff"] is True      # the page, on show
    assert ctl.run_results(b)["verdict"]["marginalOff"] is True and "marginalOff" not in ctl.run_results(a)["verdict"]
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        runs = c.request("GET", "/api/v1/runs")["runs"]
        assert next(r for r in runs if r["id"] == b)["recipe"]["marginal"] is False
        assert c.request("POST", "/api/v1/report", {"format": "csv", "runIds": [a, b], "marginDb": 40})["grades"][1]["grade"] == "pass"
    finally:
        srv.stop()


def test_the_grade_line_and_the_verdict_say_their_units(ctl):
    g = RP.grade("thd", {"metric": "THD+N", "limit": -40.0, "values": {"L": -115.04, "R": -115.12}, "pass": True})
    line = RP._grade_line(dict(g, runId="r0001", measurement="thd"))
    assert "THD+N L −115.0 / R −115.1 dB, limit −40 dB · PASS by 75.0 dB" in line
    f = RP.grade("fr", {"metric": "Deviation from 1 kHz", "limit": 0.5, "values": {"L": 0.0068}, "pass": True})
    assert "limit ±0.5 dB · PASS: 1 % of the tolerance used" in RP._grade_line(dict(f, runId="r0002", measurement="fr"))
    v = {"metric": "THD+N", "limit": -40.0, "values": {"L": -100.0}, "pass": True}
    assert RP._verdict_words("thd", v) == "THD+N limit −40 dB" and RP._verdict_words("thd", v, "≤") == "THD+N ≤ −40 dB"
    assert RP._verdict_words("fr", {"metric": "Deviation from 1 kHz", "limit": 0.5}) == "Deviation from 1 kHz limit ±0.5 dB"
    assert RP._verdict_words("noise", {"metric": "S/N against 0 dBV", "limit": 80.0, "atLeast": True}, "≤") == "S/N against 0 dBV ≥ 80 dB"
    # a run's settings with their units, no float artefacts
    import app.settings as ST
    assert RP._setting_words(ST.SCHEMA["thd"]["freq"], 1000.0) == "1 kHz"
    assert RP._setting_words(ST.SCHEMA["thd"]["outW"], 1.0) == "1 W"
    assert RP._setting_words(ST.SCHEMA["thd"]["level"], -46.021) == "−46.0 dBV"
    assert RP._setting_words(ST.SCHEMA["thd"]["fft"], 16384) == "16384"
    # a range signed as the window shows it; a level as typed
    assert [RP._setting_words(ST.SCHEMA["thd"]["range"], v) for v in (6, 0, "Auto")] == ["+6 dBV", "0 dBV", "Auto"]
    assert RP._setting_words(ST.SCHEMA["analyzer"]["outRange"], -12) == "−12 dBV" and RP._setting_words(ST.SCHEMA["analyzer"]["outRange"], 8) == "+8 dBV"
    assert RP._setting_words(ST.SCHEMA["thd"]["level"], 6.0) == "6 dBV"


def test_an_empty_list_of_runs_is_refused(ctl):
    confirm(ctl)
    through(ctl, ctl.run("thd"))
    with pytest.raises(ApiError) as e:
        RP.make_report(ctl, "pdf", [])
    assert e.value.status == 409 and e.value.code == "nothing_to_report" and "runIds names none" in e.value.message
    with pytest.raises(ApiError) as e:
        RP.make_report(ctl, "pdf", "r0001")
    assert e.value.status == 400 and e.value.code == "bad_request"
    assert RP.make_report(ctl, "csv", None)["runs"] == ["r0001"]            # left out: the runs on show


# -- runs side by side --------------------------------------------------------------------------------------------------------
def test_runs_side_by_side_keep_every_reading_under_its_own_parent(ctl):
    confirm(ctl)
    a = through(ctl, ctl.run("fr"))["runIds"][-1]
    b = through(ctl, ctl.run("fr"))["runIds"][-1]
    recs = [ctl.run_record(a), ctl.run_record(b)]
    own = readings_rows("fr", recs[0]["results"])
    names = [r[0] for r in own]
    assert names.count("  phase") >= 5 and names.count("  a flat device's, here") == 2      # labels a run repeats
    t = CP.table("fr", recs)
    assert len(t["rows"]) == len(own) >= 30                                  # every reading a row of its own
    for mine, row in zip(own, t["rows"]):                                    # in the run's order, with the run's own figure
        assert row["reading"] == mine[0] and row["L"][0] == mine[1] and row["R"][0] == mine[2]
    phases = [r["L"][0] for r in t["rows"] if r["reading"] == "  phase"]
    assert len(set(phases)) > 1                                               # each frequency's own phase, not the last one's
    text = CP.to_csv(t)
    assert len(text.splitlines()) == len(own) + 1


# -- a run's page and CSV -------------------------------------------------------------------------------------------------------
def _recipe(ctl):
    return ctl.save_recipe({"name": "Report test amp", "session": {"dut": "device"}, "about": "An amplifier.", "needs": "An 8 Ω load.",
                            "steps": [{"name": "Gain and distortion", "meas": "thd", "base": "defaults", "limit": -40, "ask": "Connect it.",
                                       "note": "Mains volts", "settings": {"thd": {"drive": "Output watts", "outW": 0.5, "fft": 8192, "xtalk": "Off"}}}]},
                           None, "replace")["id"]


def test_answers_typed_at_a_step_are_on_the_run_s_page_and_in_its_csv(ctl, monkeypatch):
    confirm(ctl)
    j = through(ctl, ctl.run_recipe(_recipe(ctl), show=False))
    rid = j["runIds"][-1]
    assert ctl.run_record(rid)["answers"] == {"Mains volts": "230 V"}
    res, got = pages(monkeypatch, ctl, "both", [rid])
    words = [t[2] for texts, _ in got for t in texts]
    assert "Typed at the step: Mains volts: 230 V" in words
    rows = list(csv.reader(open([f for f in res["files"] if f.endswith(".csv")][0], encoding="utf-8")))
    assert ["answers", "Mains volts: 230 V"] in rows


def _overlaps(texts):
    """Pairs of texts on one baseline whose drawn extents overlap."""
    out = []
    spans = []
    for x, y, text, size, weight, ha, style in texts:
        if not text.strip():
            continue
        w = RP._width(text, size, weight if isinstance(weight, str) else "bold" if weight >= 600 else "normal", style)
        a = x - w if ha == "right" else x - w / 2 if ha == "center" else x
        spans.append((round(y, 6), a, a + w, text))
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            p, q = spans[i], spans[j]
            if p[0] == q[0] and p[1] < q[2] - 1e-6 and q[1] < p[2] - 1e-6:
                out.append((p[3], q[3]))
    return out


def test_nothing_on_a_page_is_cut_at_an_edge_or_printed_over_another(ctl, monkeypatch):
    confirm(ctl)
    j = through(ctl, ctl.run_recipe(_recipe(ctl), show=False))
    thd = j["runIds"][-1]
    ctl.patch_settings({"thd": {"drive": "Generator"}})
    confirm(ctl)
    thd2 = through(ctl, ctl.run("thd"))["runIds"][-1]
    confirm(ctl)
    fr = [through(ctl, ctl.run("fr"))["runIds"][-1] for _ in range(3)]
    sections = {k: True for k in RP.SECTIONS}
    res, got = pages(monkeypatch, ctl, "pdf", [thd, thd2] + fr, sections=sections, title="A report title long enough to need a second line on the page, and more")
    assert res["pages"] == len(got)
    for k, (texts, _) in enumerate(got, 1):
        for x, y, text, size, weight, ha, style in texts:
            if not text.strip():
                continue
            w = RP._width(text, size, weight if isinstance(weight, str) else "bold" if weight >= 600 else "normal", style)
            left = x - w if ha == "right" else x
            assert left >= 0.0 and left + w <= 0.955, (k, text)               # inside the page, nothing run off its edge
        assert not _overlaps(texts), (k, _overlaps(texts))
    # the drive line whole (it was cut at 150 characters), and the THD cell's qualifier kept
    words = " ".join(t[2] for texts, _ in got for t in texts)
    line = W.minus(drive_line(ctl.run_record(thd)["results"]))          # (in the setup's table, the window's minus sign)
    assert line.endswith("dBV") and " ".join(line.split()) in " ".join(words.split())
    assert "no harmonic above the noise" in words or "no harmonic" in words
    # the harmonics page: a harmonic under the noise reads "<" its floor, not a bare dash
    assert any(re.fullmatch(r"< −\d+\.\d", t[2]) for texts, _ in got for t in texts)


def test_graph_titles_are_wrapped_inside_the_frame_in_round_figures(ctl, monkeypatch):
    confirm(ctl)
    fr = through(ctl, ctl.run("fr"))["runIds"][-1]
    th = through(ctl, ctl.run("thd"))["runIds"][-1]
    res, got = pages(monkeypatch, ctl, "pdf", [fr, th], views="all")
    titles = [ln for _, ts in got for t in ts for ln in t.split("\n")]
    assert any("spectrogram" in t for t in titles) and any("impulse response" in t for t in titles)
    for t in titles:
        if t.startswith(("Level & distortion", "Frequency response")) or "·" in t:
            assert RP._width(t, RP.TITLE_SIZE) <= 0.85 - RP.BRAND_W + 1e-6, t      # clear of the mark above the right corner
        assert not re.search(r"\d+\.\d{4,}", t), t                                # 8.98 ms, not 8.9792 ms


# -- the graphs a report draws ------------------------------------------------------------------------------------------------
def test_the_response_s_legend_sits_clear_of_its_limit_lines_and_an_empty_view_says_so(ctl):
    import matplotlib.pyplot as plt
    from app import plots
    confirm(ctl)
    ctl.patch_settings({"limits": {"fr": 0.5}})
    rec = ctl.run_record(through(ctl, ctl.run("fr"))["runIds"][-1])
    fig = plt.figure(figsize=(8.27, 4))
    ax = fig.add_axes([0.1, 0.1, 0.85, 0.8])
    plots.draw(ax, "fr", rec["results"], rec["settings"], "gain")
    fig.canvas.draw()
    leg = ax.get_legend().get_window_extent()
    upper = ax.transData.transform((1000.0, 0.5))[1]
    assert leg.y0 > upper                                                     # above the +0.5 dB line, not on it
    plt.close(fig)
    # harmonics from the sweep with nothing above the noise: a note, not an empty frame
    r = dict(rec["results"])
    g = dict(r.get("graph") or {})
    f = [100.0, 1000.0, 10000.0]
    g["harm"] = {c: {"f": f, "thd": [None] * 3, "h2": [None] * 3, "h3": [None] * 3} for c in "LR"}
    r["graph"] = g
    fig = plt.figure()
    ax = fig.add_axes([0.1, 0.1, 0.8, 0.8])
    plots.draw(ax, "fr", r, rec["settings"], "harmonics")
    assert any("below the sweep's noise" in t.get_text() for t in ax.texts)
    assert ax.get_legend() is None and not ax.lines                           # no legend for traces that aren't drawn
    plt.close(fig)


def test_an_input_the_generator_did_not_play_has_no_response_in_the_readings_the_csv_or_the_graphs(ctl):
    """Generator channels = Left: the report drew an 'IN R' line on the gain, phase, Bode and delay graphs and the CSV
    gave R a gain and phase at every frequency, off its own noise; the readings gave R THD+N +35.9 dB and SNR -35.9 dB.
    With the right input as the reference R is read whatever played, and stays."""
    import matplotlib.pyplot as plt
    from app import plots
    ctl.patch_settings({"path": {"chan": "Left"}})
    confirm(ctl)
    th = ctl.run_record(through(ctl, ctl.run("thd"))["runIds"][-1])
    rows = {r[0]: r for r in readings_rows("thd", th["results"])}
    for k in ("THD", "THD+N", "SNR", "Gain", "SINAD", "Fundamental"):
        assert rows[k][2] == "—" and rows[k][1] != "—", rows[k]
    assert rows["RMS level"][2] != "—" and "/" not in th["results"]["summary"]
    rec = ctl.run_record(through(ctl, ctl.run("fr"))["runIds"][-1])
    rows = {r[0]: r for r in readings_rows("fr", rec["results"])}
    assert rows["Gain at 1 kHz"][2] == "—" and rows["Gain at 1 kHz"][1] != "—"
    assert all(r[2] in ("", "—") for r in readings_rows("fr", rec["results"])), [r for r in readings_rows("fr", rec["results"]) if r[2] not in ("", "—")]
    lines = list(csv.reader(ctl.run_csv(rec["id"]).splitlines()))
    head = next(i for i, x in enumerate(lines) if x and x[0] == "frequency Hz")
    assert lines[head][4].startswith("R gain")
    pts = [x for x in lines[head + 1:] if x and x[0] and x[0][0].isdigit()]
    assert pts and all(x[1] != "" and x[4:7] == ["", "", ""] for x in pts[:50])
    for view in ("gain", "phase", "gd", "pd", "bode"):
        fig = plt.figure()
        ax = fig.add_axes([0.1, 0.1, 0.8, 0.8])
        plots.draw(ax, "fr", rec["results"], rec["settings"], view)
        labels = [ln.get_label() for ln in ax.lines]
        assert "IN L" in labels and "IN R" not in labels, (view, labels)
        plt.close(fig)
    # the right input as the reference, with nothing on IN R (its output silent): no response is made up for it either
    ctl.patch_settings({"fr": {"ref": "Right input"}})
    rec2 = ctl.run_record(through(ctl, ctl.run("fr"))["runIds"][-1])
    assert rec2["results"]["referenceMissing"] == "IN R reads no signal" and rec2["results"]["channels"]["R"]["gain1k"] is None
    fig = plt.figure()
    ax = fig.add_axes([0.1, 0.1, 0.8, 0.8])
    plots.draw(ax, "fr", rec2["results"], rec2["settings"], "gain")
    assert "IN R" not in [ln.get_label() for ln in ax.lines]
    plt.close(fig)


def test_the_harmonics_page_s_floor_lines_say_what_they_are(ctl, monkeypatch):
    confirm(ctl)
    th = through(ctl, ctl.run("thd"))["runIds"][-1]
    legends = []
    save = RP._Book.save

    def keep(book, fig):
        if not book.dry:
            legends.extend([t.get_text() for t in ax.get_legend().get_texts()] for ax in fig.axes
                           if ax.get_legend() and ax.get_title(loc="left").startswith("Harmonics against the tone"))
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    RP.make_report(ctl, "pdf", [th], sections={"harmonics": True})
    assert legends and "IN L, its floor" in legends[0] and "IN R, its floor" in legends[0]       # the colours explained, bars or none


# -- recipe runs in a report ------------------------------------------------------------------------------------------------
LEVELS = {"level": {"label": "Measurement level", "default": "1w", "custom": "W", "choices": [
    {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
    {"id": "20w", "label": "20 W (above the ceiling)", "short": "20 W", "watts": 20.0},
    {"id": "0.5w", "label": "0.5 W", "short": "0.5 W", "watts": 0.5}]}}


def _recipe_runs(ctl):
    """A recipe run once at 0.5 W (q0001), then at every level in turn (q0002 to q0004, from the lowest level to the
    highest: 0.5 W, 1 W, then 20 W, which is above the ceiling and can't run), then a run of its own: {single, series
    (the job), rounds [q], plain}."""
    rid = ctl.save_recipe({"name": "Report levels amp", "session": {"dut": "device"}, "about": "An amplifier at {level}.",
                           "needs": "An 8 Ω and a 4 Ω load.", "levels": LEVELS,
                           "steps": [{"name": "Gain and distortion at {level}", "meas": "thd", "base": "defaults", "limit": -40,
                                      "ask": "Connect it.", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
                                     {"name": "Response at {level}", "meas": "fr", "base": "defaults", "limit": 0.5,      # the same load: at 20 W both steps are above the ceiling, so the round keeps no run
                                      "settings": {"fr": {"drive": "Output watts", "outW": {"level": "W"}, "range": "Auto", "len": 65536}}}]}, None, "replace")["id"]
    confirm(ctl)
    single = through(ctl, ctl.run_recipe(rid, levels={"level": "0.5w"}, every=False, show=False))
    ctl.patch_settings({"session": {"load": 8.0}})
    confirm(ctl)
    j = ctl.run_recipe(rid, every="level", show=False)
    for _ in range(40):
        j = ctl.wait_job(j["id"], 120)
        if j["state"] != "waiting":
            break
        ctl.continue_job(j["id"], by=BY)
    rr = ctl.recipe_runs()
    rounds = [e["id"] for e in rr if e.get("job") == j["id"]]
    # decision W-07: the 20 W round keeps its first step as couldn't run and goes on (its 4 Ω response step plays under
    # the ceiling), so the round ends done with the note; a round "couldn't run" when any of its steps couldn't
    couldnt = [e for e in rr if e["id"] in rounds and (e["state"] == "failed" or any(st["state"] == "failed" for st in e["steps"]))]
    assert len(rounds) == 3 and len(couldnt) == 1, rr
    confirm(ctl)
    ctl.patch_settings({"thd": {"outW": 1.0}})            # the last round's 20 W left on the page: a level that plays
    plain = through(ctl, ctl.run("thd"))["runIds"][-1]
    return {"single": single, "series": j["id"], "rounds": rounds, "plain": plain, "rr": {e["id"]: e for e in rr}}


def test_a_report_groups_runs_under_their_recipe_run_and_lists_a_round_that_couldn_t_run(ctl, monkeypatch):
    """F4/F6 (decisions 7, 49, 50, 53): a heading per recipe run (recipe, round n of N, level), run pages titled by their
    step with the measurement under it, the round that couldn't run listed under its series with its reason, and the
    summary counting the rounds and the recipe runs."""
    x = _recipe_runs(ctl)
    q1, (r1, r2, r3) = x["single"]["recipe"]["run"], x["rounds"]
    failed = x["rr"][r3]
    res, got = pages(monkeypatch, ctl, "both", scope="all", sections={"contents": True})
    assert res["recipeRuns"] == [q1, r1, r2, r3] and res["pages"] == len(got)
    words = [t[2] for texts, _ in got for t in texts]
    text = " ".join(" ".join(words).split())
    assert "Sequence runs: 4" in words
    assert f"“Report levels amp” at each entry of “Measurement level” in turn · {x['series']}: 3 rounds, 2 ran through, 1 couldn't run through" in text
    assert failed["state"] == "failed" and failed["note"].startswith("2 of 2 steps couldn't run: Step 1, Gain and distortion at 20 W: ")
    assert f"Round 3 of 3 · at 20 W · {r3}: ⚠ couldn't run: " in text and "20 W into 8 Ω" in text      # the round's line carries its reason
    e1 = x["rr"][q1]
    assert "Runs not from a sequence" in words and f"“Report levels amp” · at 0.5 W · {q1}: ran through, {e1['passed']} passed, {e1['failed']} failed" in text
    # the contents: each recipe run, its runs under it; the series, its rounds that kept runs, theirs under them
    contents = next(texts for texts, _ in got if any(t[2] == "Contents" for t in texts))
    entries = [t[2].strip() for t in contents if t[5] != "right" and t[2] != "Contents"]
    assert entries[1] == f"“Report levels amp” · at 0.5 W · {q1}" and entries[2].startswith("Gain and distortion at 0.5 W · r0001")
    k = entries.index(f"“Report levels amp” at each entry of “Measurement level” in turn · {x['series']}")
    assert entries[k + 1] == f"Round 1 of 3 · at 0.5 W · {r1}" and entries[k + 2].startswith("Gain and distortion at 0.5 W · ")
    assert f"Round 2 of 3 · at 1 W · {r2}" in entries and not any(e.startswith("Round 3 of 3") for e in entries)   # no runs, no page
    # a round's first run page: its recipe run's heading over the run's own title, the step's, the measurement under it
    for texts, _ in got:
        tops = [t for t in texts if t[3] == 14]
        if tops and tops[0][2].startswith("Gain and distortion at 1 W · "):
            band = [t[2] for t in texts if t[3] in (11, 8.5) and t[1] > tops[0][1]]
            e = x["rr"][r2]
            assert band[:2] == ["“Report levels amp” · round 2 of 3 · at 1 W",
                                f"{r2} · started {e['started'][:16].replace('T', ' ')} · ran through, {e['passed']} passed, {e['failed']} failed"]
            sub = " ".join(t[2] for t in texts if t[3] == 8.5 and t[1] < tops[0][1])
            assert sub.startswith(f"Level & distortion · step 1 of “Report levels amp”, round 2 of 3 at 1 W ({r2})"), sub
            break
    else:
        raise AssertionError("no page for round 2's first run")
    # the series' own page lists every round, the one that couldn't run too
    series_page = next(texts for texts, _ in got if any(t[2].startswith("“Report levels amp” at each entry") and t[3] == 16 for t in texts))
    assert [t[2] for t in series_page if t[2].startswith(("Round ",))] == [f"Round 1 of 3 · at 0.5 W · {r1}", f"Round 2 of 3 · at 1 W · {r2}",
                                                                           f"Round 3 of 3 · at 20 W · {r3}"]
    for k_, (texts, _) in enumerate(got, 1):                                  # nothing off the page or printed over another
        assert not _overlaps(texts), (k_, _overlaps(texts))
    # each run's CSV says which recipe, recipe run, step, round and level it was
    rid = x["rr"][r2]["steps"][0]["runId"]
    rows = list(csv.reader(open(next(f for f in res["files"] if f.endswith(f"{rid}_thd.csv")), encoding="utf-8")))
    assert ["recipe", "Report levels amp"] in rows and ["recipe run", r2] in rows and ["recipe step", "1, Gain and distortion at 1 W"] in rows
    assert ["recipe round", "2 of 3"] in rows and ["recipe levels", "1 W"] in rows
    plain = list(csv.reader(open(next(f for f in res["files"] if f.endswith(f"{x['plain']}_thd.csv")), encoding="utf-8")))
    assert not any(r and r[0].startswith("recipe") for r in plain)


def test_a_report_of_one_recipe_run_or_of_a_series(ctl, tmp_path):
    """F16 (decision 55): {recipeRun} or {series} as the report's scope, through the API too; one way of naming the runs;
    a recipe run that kept none, or an id the project hasn't, refused with what is wrong."""
    from app.client import Client, ClientError
    from app.server import AppServer
    x = _recipe_runs(ctl)
    q1, (r1, r2, r3) = x["single"]["recipe"]["run"], x["rounds"]
    one = RP.make_report(ctl, "csv", recipe_run=r1)
    assert one["runs"] == [s["runId"] for s in x["rr"][r1]["steps"]] and one["recipeRuns"] == [r1]
    whole = RP.make_report(ctl, "pdf", series=x["series"])
    assert whole["runs"] == [s["runId"] for q in (r1, r2) for s in x["rr"][q]["steps"]] and whole["recipeRuns"] == [r1, r2, r3]
    assert RP.make_report(ctl, "csv", recipe_run=q1)["runs"] == x["single"]["runIds"]
    for kw, status, code, words in ((dict(recipe_run=r3), 409, "nothing_to_report", f"{r3} saved no runs: it couldn't run: "),
                                    (dict(recipe_run="q0099"), 404, "no_such_recipe_run", "No sequence run q0099"),
                                    (dict(series="j0099"), 404, "no_such_series", "No series j0099"),
                                    (dict(series=x["series"], scope="all"), 400, "bad_request", "one way"),
                                    (dict(recipe_run=r1, run_ids=["r0001"]), 400, "bad_request", "one way"),
                                    (dict(recipe_run=3), 400, "bad_request", "recipeRun is a sequence run's id")):
        with pytest.raises(ApiError) as e:
            RP.make_report(ctl, "csv", **kw)
        assert (e.value.status, e.value.code) == (status, code) and words in e.value.message, (kw, e.value.message)
    # over HTTP, as the window's button and the client send it
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        assert c.report("csv", recipe_run=r2)["recipeRuns"] == [r2]
        assert c.request("POST", "/api/v1/report", {"format": "csv", "series": x["series"]})["recipeRuns"] == [r1, r2, r3]
        with pytest.raises(ClientError) as e:
            c.request("POST", "/api/v1/report", {"format": "csv", "recipeRun": r3})
        assert e.value.status == 409 and e.value.code == "nothing_to_report"
    finally:
        srv.stop()


def test_a_figure_of_the_pair_of_channels_is_printed_once_across_both_columns(ctl, monkeypatch):
    """F24 (decision 56): the channel match (R−L) one figure across the L and R columns, set in the middle of them, as
    the window's card and Every reading give it; in the CSV under L, R empty."""
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    res, got = pages(monkeypatch, ctl, "both", [rid])
    for texts, _ in got:
        heads = [t for t in texts if t[2] == "L" and t[4] == "bold"]
        names = [t for t in texts if t[2].startswith("Gain matching") and t[0] == RP.LEFT]      # (its card: the figures under it give it once)
        if heads and names:
            break
    y = names[0][1]
    cells = [t for t in texts if abs(t[1] - y) < 1e-9 and not t[2].startswith("Gain matching") and t[5] != "left"]
    top = min((t for t in texts if t[2] == "L" and t[4] == "bold" and t[1] > y), key=lambda t: t[1] - y)     # its table's head
    l_right = top[0]
    r_right = next(t[0] for t in texts if t[2] == "R" and t[4] == "bold" and abs(t[1] - top[1]) < 1e-9)
    assert len(cells) == 1 and cells[0][5] == "center" and l_right - 0.1 < cells[0][0] < r_right, cells       # across L and R
    assert cells[0][2].startswith("0.0") or cells[0][2].startswith("R−L ")
    rows = list(csv.reader(open(next(f for f in res["files"] if f.endswith(".csv")), encoding="utf-8")))
    match = next(r for r in rows if r and r[0] == "Gain matching")
    assert match[1].endswith("(R-L)") and match[2] == ""           # (a CSV's minus the hyphen-minus)


def test_series_are_told_apart_and_their_rounds_worded_from_the_records_alone():
    """A job id used again after a restart (before ids were kept across launches) starts a new series when its rounds
    start over; an entry left out for coming to the same level is said; a recipe run no longer kept is named from its
    run's record."""
    def q(n, job, idx, state="done", of=3, **kw):
        return dict({"id": f"q{n:04d}", "recipe": "amp", "name": "Amp", "job": job, "state": state, "passed": 2, "failed": 0,
                     "levels": {"level": f"{idx + 1} W"}, "series": {"level": "level", "index": idx, "of": of}}, **kw)
    rr = [q(1, "j0001", 0), q(2, "j0001", 1, "failed", note="Step 1, Gain at 2 W: above the ceiling."), q(3, "j0001", 2),
          {"id": "q0004", "recipe": "amp", "name": "Amp", "job": "j0002", "state": "done", "passed": 1, "failed": 1},
          q(5, "j0001", 0, of=2), q(6, "j0001", 1, "stopped", of=2, note="Stopped after step 1, it failed.",
                                     series={"level": "level", "index": 1, "of": 2, "skipped": [{"entry": "3 W", "same": "2 W"}]})]
    groups = RP._series_groups(rr)
    assert [[e["id"] for e in g] for g in groups] == [["q0001", "q0002", "q0003"], ["q0005", "q0006"]]
    assert RP._series_count(groups[0]) == "3 rounds, 2 ran through, 1 couldn't run through"
    assert RP._series_count(groups[1]) == "2 rounds, 1 ran through, 1 stopped at a step that failed its limit"
    assert RP._skipped(groups[1]) == "3 W was left out: on this project it comes to the same level as 2 W."
    assert RP._outcome(rr[1]) == "couldn't run: Step 1, Gain at 2 W: above the ceiling."
    assert RP._recipe_title(rr[1]) == "“Amp” · round 2 of 3 · at 2 W" and RP._recipe_title(rr[3]) == "“Amp”"
    with pytest.raises(ApiError) as e:
        RP._scoped(type("C", (), {"session": type("S", (), {"runs": []})()})(), rr, None, "j0001")
    assert e.value.code == "ambiguous_series" and "q0001, q0002, q0003; q0005, q0006" in e.value.message
    ref = {"run": "q0001", "id": "amp", "name": "Amp", "step": 0, "stepName": "Gain at 1 W", "pass": 0, "level": "1 W"}
    gone = RP._stand_in(ref, rr[4:])                                       # older than the oldest kept: it went with the cut
    assert RP._recipe_title(gone) == "“Amp” · round 1 · at 1 W"
    assert RP._outcome(gone) == "no longer in the project (up to 200 recent sequence runs remain; older ones are removed)"
    for kept in (rr, []):                                                   # any other id the project hasn't: not said to be cut
        assert RP._outcome(RP._stand_in(ref, kept)) == "not among the project's saved sequence runs"


def test_a_round_that_went_on_past_a_step_that_couldn_t_run_counts_as_done_with_its_steps_that_ran_and_says_why():
    """F6 (decision 50) with W-07's records: a step refused by the ceiling is kept failed while its round goes on and ends
    done; the round counts as the Recipes card counts it, done with how many of its steps ran (the final pass's runs
    check: the report called it "couldn't run through", the card's word for a round where not one step could, while the
    card said "done (1 of 2 ran)"), and says which step and why. A round cancelled by the hookup's withdrawal says so
    once."""
    why = "20 W into 8 Ω takes +2.0 dBV at its input: above the +0.0 dBV ceiling."
    ok = {"name": "Response", "state": "done", "pass": True, "runId": "r0001"}
    refused = {"name": "Gain at 20 W", "state": "failed", "why": why, "runId": None, "pass": None}

    def q(n, idx, state, steps, note=None):
        return {"id": f"q{n:04d}", "recipe": "amp", "name": "Amp", "job": "j0004", "state": state, "note": note,
                "passed": sum(1 for x in steps if x.get("pass") is True), "failed": 0, "levels": {"level": ["1 W", "20 W", "0.5 W"][idx]},
                "series": {"level": "level", "index": idx, "of": 3}, "steps": steps}
    rr = [q(1, 0, "done", [ok, ok]), q(2, 1, "done", [refused, ok], note=f"1 of 2 steps couldn't run: Step 1, Gain at 20 W: {why}"),
          q(3, 2, "done", [ok, ok])]
    assert RP._series_count(RP._series_groups(rr)[0]) == "3 rounds, 2 ran through, 1 done (1 of 2 ran)"
    # such rounds' steps counted together, a step run once in another round not among them; one where not one step could
    # run couldn't run through
    once = {"name": "Noise", "state": "once"}
    mixed = [q(1, 0, "done", [ok, refused, once]), q(2, 1, "done", [refused, ok, ok]), q(3, 2, "failed", [refused, refused, once])]
    assert RP._series_count(RP._series_groups(mixed)[0]) == "3 rounds, 0 ran through, 2 done (3 of 5 ran), 1 couldn't run through"
    # R5: never a plain done, and never "failed" for a step that couldn't run: "done, 1 of 2 ran"
    assert RP._outcome(rr[1]) == ("done, 1 of 2 ran, 1 passed, 0 failed. Couldn't run: Step 1, Gain at 20 W: "
                                  + why.replace("-", "−"))
    assert RP._partial(rr[1]) and not RP._partial(rr[0]) and RP._outcome_short(rr[1]) == "done, 1 of 2 ran"
    rr[1]["note"] = None                                                    # no note: the reason comes from the step itself
    assert RP._outcome(rr[1]).endswith("1 passed, 0 failed. Couldn't run: Step 1, Gain at 20 W: " + why)
    # cancelled when the hookup was withdrawn: said once, the reason beside the word
    gone = {"id": "q0009", "recipe": "amp", "name": "Amp", "job": "j0009", "state": "cancelled", "passed": 0, "failed": 0,
            "note": "Cancelled: the hookup was withdrawn.", "steps": [{"name": "Gain", "state": "not run"}]}
    assert RP._outcome(gone) == "cancelled (the hookup was withdrawn), 0 passed, 0 failed"
    with pytest.raises(ApiError) as e:
        RP._scoped(type("C", (), {"session": type("S", (), {"runs": []})()})(), [gone], "q0009", None)
    assert e.value.message == "q0009 saved no runs: it was cancelled (the hookup was withdrawn), 0 passed, 0 failed."
    # a single recipe run's job is not taken for a series: refused, pointing to recipeRun
    with pytest.raises(ApiError) as e:
        RP._scoped(type("C", (), {"session": type("S", (), {"runs": []})()})(), [gone], None, "j0009")
    assert (e.value.status, e.value.code) == (404, "no_such_series") and 'recipeRun "q0009"' in e.value.message


def test_a_report_made_while_a_recipe_runs_names_its_recipe_run_in_progress(ctl, monkeypatch):
    """W-11/F4 (decisions 7, 49): a report made while a recipe waits at a prompt between its steps (its first run in the
    project, its recipe run not yet kept) says the recipe run is in progress and where, never that the project no longer
    keeps it; a series part way through counts its round in progress with its other rounds, as one series."""
    levels = {"level": {"label": "Measurement level", "default": "a", "custom": "V", "choices": [
        {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2},
        {"id": "c", "label": "0.3 V", "short": "0.3 V", "volts": 0.3}]}}

    def step(name, **kw):
        return dict({"name": name, "meas": "thd", "base": "defaults",
                     "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}, **kw)
    rid = ctl.save_recipe({"name": "Live levels", "session": {"dut": "device"}, "about": "A stage at {level}.", "needs": "Nothing.",
                           "levels": levels, "steps": [step("First look at {level}"), step("Second look at {level}", ask="Turn it up, then Continue.")]},
                          None, "replace")["id"]

    def at_second_step(job, k=0):
        """On to the prompt before step 2 of round k (0: a single run)."""
        for _ in range(40):
            j = ctl.wait_job(job["id"], 120)
            assert j["state"] == "waiting", j
            if j["progress"]["index"] == 1 and (j.get("series") or {}).get("index", 0) == k:
                return j
            ctl.continue_job(j["id"], by=BY)
        raise AssertionError("never reached step 2")

    def summary(**kw):
        res, got = pages(monkeypatch, ctl, "both", **kw)
        words = [t[2] for texts, _ in got for t in texts]
        return res, words, " ".join(" ".join(words).split())
    confirm(ctl)
    j = at_second_step(ctl.run_recipe(rid, levels={"level": "b"}, every=False, show=False))
    q = j["recipe"]["run"]
    assert ctl.recipe_runs() == [] and len(ctl.session.runs) == 1
    res, words, text = summary(scope="all")
    assert res["recipeRuns"] == [q] and "Sequence runs: 1, still in progress" in words
    assert f"“Live levels” · at 0.2 V · {q}: in progress, waiting at step 2 of 2: " in text and "so far" in text
    assert "no longer in the project" not in text and "not among" not in text
    assert any(w.startswith(f"{q} · started ") and "in progress, waiting at step 2 of 2" in w for w in words)    # the band
    assert RP.make_report(ctl, "csv", recipe_run=q)["runs"] == [ctl.session.runs[0]["id"]]
    ctl.cancel_job(j["id"])
    ctl.wait_job(j["id"], 120)
    # a run at every level in turn, waiting in its second round: the round in progress is one of the series' rounds
    confirm(ctl)
    j = at_second_step(ctl.run_recipe(rid, every="level", show=False), k=1)
    first, now = [e["id"] for e in ctl.recipe_runs() if e.get("job") == j["id"]], j["recipe"]["run"]
    assert len(first) == 1 and now not in first
    res, words, text = summary(scope="all")
    assert res["recipeRuns"] == [q, first[0], now] and "Sequence runs: 3, one of them still in progress" in words
    assert f"“Live levels” at each entry of “Measurement level” in turn · {j['id']}: 2 of 3 rounds, 1 ran through, 1 in progress" in text
    assert f"Round 2 of 3 · at 0.2 V · {now}: in progress, waiting at step 2 of 2: " in text
    assert "no longer in the project" not in text and "not among" not in text
    heads = [w for w in words if w.startswith("“Live levels” at each entry")]
    assert len(heads) == 3                                                  # one series: the summary's line, its table's title and its page's title
    assert [w for w in words if w.startswith("Round ") and " · " in w] == [f"Round 1 of 3 · at 0.1 V · {first[0]}", f"Round 2 of 3 · at 0.2 V · {now}"]
    whole = RP.make_report(ctl, "csv", series=j["id"])
    assert whole["recipeRuns"] == [first[0], now] and len(whole["runs"]) == 3
    rid2 = next(r["id"] for r in ctl.session.runs if (r.get("recipe") or {}).get("run") == now)
    rows = list(csv.reader(open(next(f for f in whole["files"] if rid2 in f), encoding="utf-8")))
    assert ["recipe round", "2 of 3"] in rows
    ctl.cancel_job(j["id"])
    ctl.wait_job(j["id"], 120)
    # a report of a single recipe run's job as a series is refused, pointing to recipeRun
    with pytest.raises(ApiError) as e:
        RP.make_report(ctl, "csv", series=next(x["job"] for x in ctl.recipe_runs() if x["id"] == q))
    assert e.value.code == "no_such_series" and f'recipeRun "{q}"' in e.value.message


def test_the_summary_lists_the_runs_not_from_a_recipe_once_after_the_recipe_runs(ctl, monkeypatch):
    """A project whose first and last runs are runs of their own: one heading over them, after the recipe runs."""
    ctl.patch_settings({"limits": {"on": True}})       # the runs graded, so the report has its "Against the limits"
    confirm(ctl)
    a = through(ctl, ctl.run("thd"))["runIds"][-1]
    rid = ctl.save_recipe({"name": "One look", "session": {"dut": "device"}, "about": "One look.", "needs": "Nothing.",
                           "steps": [{"name": "A look", "meas": "thd", "base": "defaults", "settings": {"thd": {"fft": 8192, "xtalk": "Off"}}}]},
                          None, "replace")["id"]
    confirm(ctl)
    q = through(ctl, ctl.run_recipe(rid, show=False))["recipe"]["run"]
    confirm(ctl)
    b = through(ctl, ctl.run("thd"))["runIds"][-1]
    _, got = pages(monkeypatch, ctl, "pdf", scope="all")
    words = [t[2] for texts, _ in got for t in texts]
    assert words.count("Runs not from a sequence") == 1
    k = words.index("Runs not from a sequence")
    assert any(w.startswith(f"“One look” · {q}:") for w in words[:k])
    end = next(i for i, w in enumerate(words) if w.startswith("Against the limits"))
    assert [w.split()[0] for w in words[k + 1:end] if re.match(r"r\d{4} · ", w)] == [a, b]


# -- a series at a glance ----------------------------------------------------------------------------------------------------
def test_a_series_report_opens_with_each_step_at_each_level(ctl, monkeypatch):
    """R9: a report of a series opens with a table, each step down and each round across headed by its level, its round
    and recipe run and how it went; in each cell the step's figure and its grade, a round that couldn't run said in its
    column and why under the table; the same table as series_summary.csv. R5: nothing there reads "failed" for a step
    that couldn't run. A report of one round is no series: no table."""
    x = _recipe_runs(ctl)
    r1, r2, r3 = x["rounds"]
    res, got = pages(monkeypatch, ctl, "both", series=x["series"], sections={"contents": True})
    k = next(i for i, (texts, _) in enumerate(got) if any(t[2].startswith("Each cell: the step's figure there") for t in texts))
    table = got[k][0]
    words = [t[2].replace("\u00a0", " ") for t in table]                  # a number kept with its unit: a no-break space
    series_page = next(i for i, (texts, _) in enumerate(got) if any(t[2].startswith("3 rounds, 2 ran through") for t in texts))
    first_run = next(i for i, (texts, _) in enumerate(got) if any(t[2].startswith("Gain and distortion at 1 W · ") and t[3] == 14 for t in texts))
    assert k < series_page < first_run                                     # the table first, then the rounds, then their runs
    assert " ".join(w for w in words if w and table[words.index(w)][3] in (14, 11)).startswith("“Report levels amp” at each entry")
    heads = [t for t in table if t[3] == 7.5]
    assert [t[2] for t in heads if t[4] == "bold"] == ["Step", "0.5 W", "1 W", "20 W"]          # rounds run lowest first (R3, second pass)
    assert f"round 1 · {r1}" in words and f"round 2 · {r2}" in words and "⚠ couldn't run" in words and words.count("ran through") == 2
    assert "1. Gain and distortion at each level" in words and "2. Response at each level" in words
    assert "THD+N, 20–20k" in words and "Deviation from 1 kHz" in words                # the figure's name, its band too
    cells = [t[2] for t in table if t[3] == 8.0 and t[0] > RP.LEFT + 0.1]
    assert cells.count("⚠ couldn't run") == 2 and cells.count("PASS") == 4
    assert any(re.fullmatch("−\\d+\\.\\d\u00a0dB", t) for t in cells) and any(re.fullmatch("±\\d\\.\\d{3}\u00a0dB", t) for t in cells)   # kept with its unit
    text = " ".join(words)
    assert "Couldn't run:" in words and "Round 3 (20 W), step 1, Gain and distortion at 20 W: 20 W into 8 Ω" in text
    assert "Why a step couldn't run is under the table." in text                       # it is there: the intro says so
    assert not _overlaps(table) and "failed" not in text.replace("failed its limit", "")
    contents = next(texts for texts, _ in got if any(t[2] == "Contents" for t in texts))
    entries = [t[2].strip() for t in contents if t[5] != "right" and t[2] != "Contents"]
    joined = " ".join(entries)                                              # the table's entry first, then the series' own
    assert joined.startswith("Summary “Report levels amp” at each entry") and joined.index("each step at each level") < joined.index("Round 1 of 3")
    # the CSV: the same table, the rounds and why a step couldn't run; its signs plain ASCII, as each run's CSV beside it
    f = next(p for p in res["files"] if p.endswith("series_summary.csv"))
    rows = list(csv.reader(open(f, encoding="utf-8")))
    assert rows[0] == ["series", f'"Report levels amp" at each entry of "Measurement level" in turn · {x["series"]}']
    assert not any(ch in c for r in rows for c in r for ch in "\u2212\u2013\u2018\u2019\u201c\u201d")
    assert any(re.fullmatch(r"-\d+\.\d dB", c) for r in rows for c in r)              # "-111.8 dB", as a spreadsheet reads it
    head = next(r for r in rows if r and r[0] == "step")
    assert head[:6] == ["step", "name", "figure", "round 1, 0.5 W: reading", "round 1, 0.5 W: grade", "round 1, 0.5 W: run"]
    assert head[9:12] == ["round 3, 20 W: reading", "round 3, 20 W: grade", "round 3, 20 W: run"] and len(head) == 12
    gain = next(r for r in rows if r and r[0] == "1")
    assert gain[1:3] == ["Gain and distortion at each level", "THD+N, 20-20k"] and gain[4] == "PASS" and gain[5] == x["rr"][r1]["steps"][0]["runId"]
    assert gain[9:12] == ["couldn't run", "", ""] and gain[7] == "PASS"
    assert [r1, "ran through"] == next(r for r in rows if r and r[0] == "1" and len(r) == 4)[2:]
    assert next(r for r in rows if len(r) == 4 and r[2] == r3)[3] == "couldn't run"
    assert any(r and r[0].startswith("Round 3 (20 W), step 2, Response at 20 W: ") for r in rows)
    assert not any(c == "failed" or "failed step" in c for r in rows for c in r)
    # one round alone is no series: neither the table nor its CSV
    one, got = pages(monkeypatch, ctl, "both", recipe_run=r1)
    assert not any(p.endswith("series_summary.csv") for p in one["files"])
    assert not any(t[2].startswith("Each cell:") for texts, _ in got for t in texts)


def test_the_series_table_says_where_a_step_ran_and_why_it_didn_t(tmp_path):
    """R9 from the records alone: a step that doesn't follow the level reads where it ran (in round 1, after the rounds), a
    step that couldn't run says so with why under the table, one not run (a round stopped before it) and one not yet run
    (a round in progress) say so; a step's name across the rounds puts "each level" for the level's words; the figure is
    the worse channel's; a round's head says how it went; more rounds than a page holds go on the next, the steps named
    again."""
    def rec(rid, q, i, meas="thd", thdn=-80.0, ok=True, **kw):
        res = {"channels": {"L": {"thdn": thdn}, "R": {"thdn": thdn - 1.0}}, "channelsPlayed": "LR", "summary": kw.pop("summary", "")}
        v = {"metric": "THD+N", "limit": -60.0, "values": {"L": thdn, "R": thdn - 1.0}, "pass": ok} if meas == "thd" else None
        return dict({"id": rid, "meas": meas, "results": res, "verdict": v, "recipe": {"run": q, "step": i}}, **kw)

    def st(name, state, **kw):
        return dict({"name": name, "meas": "thd", "state": state, "graded": True}, **kw)

    def rnd(n, idx, level, state, steps, of=4, **kw):
        return dict({"id": f"q{n:04d}", "recipe": "amp", "name": "Amp", "job": "j0007", "state": state, "levels": {"level": level},
                     "series": {"level": "level", "index": idx, "of": of}, "steps": steps, "passed": 0, "failed": 0}, **kw)
    zout = "Zout 0.051 / 0.052 Ω at 1 kHz · damping factor 157 / 154"
    rounds = [rnd(1, 0, "1 W", "done", [st("Gain at 1 W", "done", runId="r0001"), st("Noise", "done", runId="r0002"),
                                       st("Response at 1 W", "done", runId="r0003"), st("Output impedance", "once", round=2, after=True)]),
              rnd(2, 1, "10 W", "done", [st("Gain at 10 W", "failed", why="10 W takes +2.0 dBV: above the ceiling."), st("Noise", "once", round=0),
                                        st("Response at 10 W", "done", runId="r0004"), st("Output impedance", "once", round=2)]),
              rnd(3, 2, "5 W", "stopped", [st("Gain at 5 W", "done", runId="r0005", **{"pass": False}), st("Noise", "once", round=0),
                                          st("Response at 5 W", "not run"), st("Output impedance", "done", runId="r0006")]),
              {"id": "q0004", "recipe": "amp", "name": "Amp", "job": "j0007", "live": True, "state": "running", "levels": {"level": "2 W"},
               "series": {"level": "level", "index": 3, "of": 4}}]
    records = {("q0001", 0): rec("r0001", "q0001", 0), ("q0001", 1): rec("r0002", "q0001", 1, thdn=-90.0),
               ("q0001", 2): rec("r0003", "q0001", 2, thdn=-85.0), ("q0002", 2): rec("r0004", "q0002", 2, thdn=-84.0),
               ("q0003", 0): rec("r0005", "q0003", 0, thdn=-50.0, ok=False),
               ("q0003", 3): rec("r0006", "q0003", 3, meas="zout", summary=zout), ("q0004", 0): rec("r0007", "q0004", 0, thdn=-81.0)}
    t = RP._series_table({"rounds": rounds}, records, 3.0)
    assert [(c["round"], c["level"], c["outcome"]) for c in t["rounds"]] == [
        (1, "1 W", "ran through"), (2, "10 W", "done, 1 of 2 ran"), (3, "5 W", "stopped at a step that failed its limit"), (4, "2 W", "in progress")]
    assert [c["partial"] for c in t["rounds"]] == [False, True, False, False]
    assert [r["name"] for r in t["rows"]] == ["Gain at each level", "Noise", "Response at each level", "Output impedance"]
    cell = lambda i: [(c["text"], c["grade"]) for c in t["rows"][i]["cells"]]   # noqa: E731
    assert cell(0) == [("−80.0 dB", "PASS"), ("couldn't run", ""), ("−50.0 dB", "FAIL"), ("−81.0 dB", "PASS")]    # the worse channel
    assert cell(1) == [("−90.0 dB", "PASS"), ("ran once, in round 1", ""), ("ran once, in round 1", ""), ("not yet run", "")]
    assert cell(2) == [("−85.0 dB", "PASS"), ("−84.0 dB", "PASS"), ("not run", ""), ("not yet run", "")]
    assert cell(3) == [("ran once, after the rounds", ""), ("ran once, in round 3", ""), ("Zout 0.051 / 0.052 Ω at 1 kHz", "no limit"), ("not yet run", "")]
    assert t["rows"][0]["figure"] == "THD+N" and t["rows"][3]["figure"] == ""
    assert t["notes"] == [{"col": 1, "text": "Round 2 (10 W), step 1, Gain at 10 W: 10 W takes +2.0 dBV: above the ceiling."}]
    # a step that ran but whose run is no longer in the project: the step kept only whether it passed, so a pass may have
    # been marginal, and the cell says so; and a step not graded
    rounds[0]["steps"][0]["pass"] = True
    t2 = RP._series_table({"rounds": rounds[:1]}, {k: v for k, v in records.items() if k != ("q0001", 0)}, 3.0)
    assert (t2["rows"][0]["cells"][0]["text"], t2["rows"][0]["cells"][0]["grade"]) == ("ran; its run was removed since", "PASS or MARGINAL")
    assert t2["rows"][0]["cells"][0]["mark"] is None                                 # drawn muted: not a grade of its own
    rounds[0]["steps"][1]["graded"] = False
    noise = dict(records[("q0001", 1)], verdict=None)
    t3 = RP._series_table({"rounds": rounds[:1]}, {**records, ("q0001", 1): noise}, 3.0)
    assert (t3["rows"][1]["cells"][0]["text"], t3["rows"][1]["cells"][0]["grade"]) == ("−90.0 dB", "Limit checking disabled")   # the figure its limit would grade
    # graded, but nothing its limit could read (an IMD under the noise): its figure, and no grade; no limit at all: said
    imd = {"id": "r0009", "meas": "imd", "verdict": None, "settings": {"limits": {"imd": -30.0}}, "recipe": {"run": "q0001", "step": 1},
           "results": {"channels": {"L": {"imd": None}}, "channelsPlayed": "L", "summary": "SMPTE IMD below the noise (< 0.000281 %)"}}
    rounds[0]["steps"][1]["graded"] = True
    t4 = RP._series_table({"rounds": rounds[:1]}, {**records, ("q0001", 1): imd}, 3.0)
    assert (t4["rows"][1]["cells"][0]["text"], t4["rows"][1]["cells"][0]["grade"]) == ("SMPTE IMD below the noise (< 0.000281 %)", "")
    assert RP._tight("SMPTE IMD below the noise (< 0.000281 %) · 8.96 W · ran once, in round 1") == \
        "SMPTE IMD below the noise (<\u00a00.000281\u00a0%) · 8.96\u00a0W · ran once, in round\u00a01"       # drawn: never parted
    # a step that doesn't follow the level and couldn't run in the round that was to run it never reads "ran once" in the
    # others; one after the rounds the same; one still to come in a series in progress "runs once"; and the cell of the
    # step that ran after the rounds says so under its figure (it wasn't at that round's level)
    mx = lambda state, **kw: st("Maximum output", state, **kw)                              # noqa: E731
    two = [rnd(1, 0, "1 W", "done", [mx("failed", why="the search stopped: the input overloaded.")], of=2),
           rnd(2, 1, "10 W", "done", [mx("once", round=0)], of=2)]
    t5 = RP._series_table({"rounds": two}, {}, 3.0)
    assert [(c["kind"], c["text"]) for c in t5["rows"][0]["cells"]] == [("couldnt", "couldn't run"), ("once", "couldn't run, in round 1")]
    after = [rnd(1, 0, "1 W", "done", [mx("once", round=1, after=True)], of=2),
             rnd(2, 1, "10 W", "done", [mx("failed", why="no load.", after=True)], of=2)]
    assert RP._series_table({"rounds": after}, {}, 3.0)["rows"][0]["cells"][0]["text"] == "couldn't run, after the rounds"
    after[1]["steps"][0] = mx("done", runId="r0008", after=True)
    maxout = rec("r0008", "q0002", 0, meas="maxout", summary="Maximum output at 1 % THD+N: 8.96 W / 8.96 W")
    t6 = RP._series_table({"rounds": after}, {("q0002", 0): maxout}, 3.0)
    assert [(c["text"], c["where"]) for c in t6["rows"][0]["cells"]] == [("ran once, after the rounds", ""), ("8.96 W / 8.96 W", "once, after the rounds")]
    going = [after[0], {"id": "q0002", "recipe": "amp", "name": "Amp", "job": "j0007", "live": True, "state": "running",
                        "levels": {"level": "10 W"}, "series": {"level": "level", "index": 1, "of": 2}}]
    assert RP._series_table({"rounds": going}, {}, 3.0)["rows"][0]["cells"][0]["text"] == "runs once, after the rounds"
    # the CSV: nothing reads "failed" for a step that couldn't run
    RP._write_series_csv(tmp_path / "s.csv", [("Amp · j0007", t)])
    rows = list(csv.reader(open(tmp_path / "s.csv", encoding="utf-8")))
    assert ["2", "10 W", "q0002", "done, 1 of 2 ran"] in rows and not any(c == "failed" for r in rows for c in r)
    # seven rounds: five to a page, the other two on the next, each page naming the steps again
    many = [rnd(n + 1, n, f"{n + 1} W", "done", [st(f"Gain at {n + 1} W", "done", runId=f"r{n + 1:04d}")], of=7) for n in range(7)]
    t7 = RP._series_table({"rounds": many}, {(f"q{n + 1:04d}", 0): rec(f"r{n + 1:04d}", f"q{n + 1:04d}", 0) for n in range(7)}, 3.0)

    class Book:
        dry, pages = False, []

        def save(self, fig):
            self.pages.append([(t.get_position()[0], t.get_position()[1], t.get_text(), t.get_fontsize(), t.get_fontweight(), t.get_ha(),
                                t.get_fontstyle()) for t in fig.texts])
            RP.plt.close(fig)
    book = Book()
    RP._series_table_pages(book, t7, "“Amp” at each entry of “Level” in turn · j0007", "light")
    assert len(book.pages) == 2
    titles = [" ".join(t[2] for t in p if t[3] in (14, 11)) for p in book.pages]
    assert titles[0].endswith("each step at each level (rounds 1 to 5)") and titles[1].endswith("(rounds 6 to 7)")
    assert [t[2] for t in book.pages[1] if t[3] == 7.5 and t[4] == "bold"] == ["Step", "6 W", "7 W"]
    assert all("1. Gain at each level" in [t[2] for t in p] for p in book.pages) and not any(_overlaps(p) for p in book.pages)
    intro = " ".join(t[2] for t in book.pages[0] if t[3] == 8.5)
    assert intro.startswith("Each cell:") and "couldn't run" not in intro and "runs once" not in intro   # nothing promised that isn't there
    # six rounds: the second page holds one, titled so; a step that couldn't run in round 2 and in round 6 has its reason
    # under the band of rounds that holds it, and the first page says where the reasons are
    many[1]["steps"][0] = st("Gain at 2 W", "failed", why="2 W takes +2.0 dBV: above the ceiling.")
    many[5]["steps"][0] = st("Gain at 6 W", "failed", why="6 W takes +6.0 dBV: above the ceiling.")
    t6b = RP._series_table({"rounds": many[:6]}, {(f"q{n + 1:04d}", 0): rec(f"r{n + 1:04d}", f"q{n + 1:04d}", 0) for n in (0, 2, 3, 4)}, 3.0)
    book = Book()
    book.pages = []
    RP._series_table_pages(book, t6b, "“Amp” at each entry of “Level” in turn · j0007", "light")
    assert len(book.pages) == 2
    titles = [" ".join(t[2] for t in p if t[3] in (14, 11)) for p in book.pages]
    assert titles[0].endswith("(rounds 1 to 5)") and titles[1].endswith("each step at each level (round 6)")
    text = [" ".join(t[2] for t in p) for p in book.pages]
    assert "Round 2 (2 W), step 1" in text[0] and "Round 6" not in text[0] and "Round 6 (6 W), step 1" in text[1] and "Round 2 (" not in text[1]
    assert "Why a step couldn't run is under the table that holds its round." in " ".join(t[2] for t in book.pages[0] if t[3] == 8.5)
    assert not any(_overlaps(p) for p in book.pages)


def test_a_series_cell_says_where_its_grade_came_from_and_a_curve_s_fail_says_how_far():
    """R9 (review): a cell shows its own limit's figure; when the FAIL or MARGINAL comes from a rule or the limit curve the
    grade says so ("FAIL (the limit curve)", "MARGINAL (the limit curve, 83 % used)"), and "also" where the figure shown
    failed too. A run that passes its own limit but fails the curve: its grade line says how far outside and where, not
    the room its own limit kept as if that were the fail."""
    fr = lambda own_dev, lim, curve, ok, **kw: RP.grade("fr", dict({"metric": "Deviation from 1 kHz", "limit": lim, "values": {"L": own_dev},   # noqa: E731
                                                                     "pass": ok, "curve": curve}, **kw))
    out = {"name": "+0 / −1 dB", "pass": False, "channels": {"L": {"pass": False, "by": -0.8, "at": 20000.0, "used": None}}}
    g = fr(0.8, 20.0, out, False)
    assert g["grade"] == "fail" and g["curveBy"] == -0.8 and g["curveAt"] == 20000.0
    assert RP._cell_grade(g, 3.0) == "FAIL (the limit curve)"
    line = RP._grade_line(dict(g, runId="r0003", measurement="fr"))
    assert line.endswith("FAIL: the limit curve by 0.80 dB at 20 kHz; 4 % of its own tolerance used"), line
    both = fr(0.8, 0.5, out, False)
    assert RP._cell_grade(both, 3.0) == "FAIL (also the limit curve)"
    assert RP._grade_line(dict(both, runId="r0004", measurement="fr")).endswith("FAIL by 0.3 dB (failed: the limit curve by 0.80 dB at 20 kHz)")
    close = {"name": "±0.5 dB", "pass": True, "channels": {"L": {"pass": True, "by": 0.08, "at": 20000.0, "used": 0.83}}}
    assert RP._cell_grade(fr(0.1, 3.0, close, True), 3.0) == "MARGINAL (the limit curve, 83 % used)"
    assert RP._cell_grade(fr(2.5, 3.0, close, True), 3.0) == "MARGINAL (also the limit curve, 83 % used)"
    assert RP._cell_grade(fr(0.1, 3.0, None, True), 3.0) == "PASS"
    thd = RP.grade("thd", {"metric": "THD+N", "limit": -60.0, "values": {"L": -80.0}, "pass": False, "own": True,
                           "more": [{"reading": "Gain", "ok": False}]})
    assert RP._cell_grade(thd, 3.0) == "FAIL (Gain)"
    assert RP._grade_line(dict(thd, runId="r0005", measurement="thd")).endswith("FAIL: Gain; its own limit passed by 20.0 dB")


def test_a_heading_never_sits_alone_at_a_page_s_foot():
    """A bold line (the grades' heading) goes on with the first line under it: however many lines come before it, no page
    ends with it."""
    class Book:
        dry = False

        def __init__(self):
            self.pages = []

        def save(self, fig):
            self.pages.append([t.get_text() for t in fig.texts])
            RP.plt.close(fig)
    for n in range(28, 40):
        book = Book()
        RP._text_page(book, [f"line {k}" for k in range(n)] + ["**Against the limits: 1 pass", "r0001  THD+N · PASS"], "Summary")
        assert all(p[-1] != "Against the limits: 1 pass" for p in book.pages), n
        assert sum("Against the limits: 1 pass" in p for p in book.pages) == 1


def test_a_report_gives_its_runs_as_the_window_shows_them_or_as_measured_and_says_which(ctl, monkeypatch):
    """Audit reports-1 and reports-3: analysis settings, the view and the limits changed after a run. A report of the runs
    on show gives each run's figures, verdict, settings and graph as the window shows them now (the default, analysis
    "now"); "measured" gives them as they were made. Every run page and CSV says which; a recipe run's report is always
    as measured."""
    confirm(ctl)
    ctl.patch_settings({"limits": {"thd": 0.0, "on": True}})
    rid = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    made = ctl.run_record(rid)
    assert made["verdict"]["pass"] is True
    ctl.patch_settings({"limits": {"thd": -150.0}, "thd": {"band": "20-80k", "weight": "A", "view": "Waveform"}})
    shown = ctl.results("thd")
    assert shown["verdict"]["pass"] is False and shown["verdict"]["limit"] == -150.0
    res, got = pages(monkeypatch, ctl, "both", scope="shown")
    assert res["analysis"] == "now" and res["views"] == {rid: ["waveform"]}          # the window's view, not the one it was made with
    g = res["grades"][0]
    assert g["grade"] == "fail" and g["limit"] == -150.0 and g["values"] == shown["verdict"]["values"]
    text = " ".join(t[2] for p in got for t in p[0])
    assert "FAIL" in text and "PASS" not in text and "recalculated" in text       # the run line, as the window's
    assert "Recalculated on " in text and "as the window shows it" in text
    rows = dict((r[0], r[1]) for r in csv.reader(open(next(f for f in res["files"] if f.endswith(".csv")), encoding="utf-8")) if len(r) > 1)
    assert rows["analysis"].startswith("Recalculated on ") and rows["band"] == "20-80k, 20 Hz to 21.6 kHz" and rows["weighting"] == "A"   # the band as read: cut at 48 kHz
    # as measured: the figures, verdict, settings and view of the time, and it says so
    res, got = pages(monkeypatch, ctl, "both", scope="shown", analysis="measured")
    assert res["analysis"] == "measured" and res["views"] == {rid: ["spectrum"]}
    assert res["grades"][0]["grade"] == "pass" and res["grades"][0]["limit"] == 0.0 and res["grades"][0]["values"] == made["verdict"]["values"]
    text = " ".join(t[2] for p in got for t in p[0])
    assert "As measured: analysed and graded on " in text and "FAIL" not in text
    rows = dict((r[0], r[1]) for r in csv.reader(open(next(f for f in res["files"] if f.endswith(".csv")), encoding="utf-8")) if len(r) > 1)
    assert rows["analysis"].startswith("As measured") and rows["band"] == "20-20k, 20 Hz to 20 kHz"
    # (changed on purpose, 0.44.0) a run not on show is given as measured, with its saved verdict, as the window shows
    # it opened; the run on show, recalculated there, is given recalculated and says so
    rid2 = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    res = RP.make_report(ctl, "pdf", [rid, rid2])
    assert [(x["limit"], x["basis"]) for x in res["grades"]] == [(0.0, "saved"), (-150.0, "saved")]
    assert res["grades"][0]["values"] == made["verdict"]["values"]
    with pytest.raises(ApiError) as e:
        RP.make_report(ctl, "pdf", scope="shown", analysis="later")
    assert e.value.code == "bad_analysis"
    with pytest.raises(ApiError) as e:
        RP.make_report(ctl, "pdf", recipe_run="q0001", analysis="now")
    assert e.value.code == "bad_analysis" and "as measured" in e.value.message


def test_with_limits_off_a_report_neither_grades_nor_counts_a_run_and_a_run_kept_so_stays_ungraded_as_measured(ctl, monkeypatch):
    """Audit consistency2-1: limits start off. Two runs that fail the project's limit: the report has no pass/fail tally,
    no "Against the limits", no FAIL. With limits turned on the default report ("now") grades them; a report as measured
    of a run kept with limits off still has no verdict."""
    confirm(ctl)
    ctl.patch_settings({"limits": {"thd": -150.0}})
    assert ctl.settings["limits"]["on"] is False
    a = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    b = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    assert ctl.run_record(a)["verdict"]["pass"] is False                     # graded all the same
    res, got = pages(monkeypatch, ctl, "pdf", scope="latest")
    text = " ".join(t[2] for p in got for t in p[0])
    assert res["grades"] == [] and " pass, " not in text and "Against the limits" not in text and "FAIL" not in text
    ctl.patch_settings({"limits": {"on": True}})
    res = RP.make_report(ctl, "pdf", [a, b])
    # (changed on purpose, 0.44.0: both are given as the window shows them opened, as measured with the verdict saved
    # with each, made with Limits off: none)
    assert res["grades"] == []
    res, got = pages(monkeypatch, ctl, "pdf", [a], analysis="measured")
    text = " ".join(t[2] for p in got for t in p[0])
    assert res["grades"] == [] and "Against the limits" not in text and "FAIL" not in text


def test_with_limits_off_a_recipe_step_taking_the_project_s_limit_is_neither_counted_nor_stops_the_run(ctl, monkeypatch):
    """Audit consistency-01-b6-1/-2: limits off as the run starts, a recipe step taking the project's limit (limit None)
    isn't graded against it (recipes2-8): the step reads no verdict, the recipe run counts it neither passed nor failed
    (so the report's tally and its recipe line agree), and its onFail stop doesn't stop the run. A step with a limit of
    its own is graded and counted."""
    confirm(ctl)
    ctl.patch_settings({"limits": {"thd": -150.0}})
    assert ctl.settings["limits"]["on"] is False
    step = {"meas": "thd", "base": "defaults", "settings": {"thd": {"fft": 8192, "xtalk": "Off", "level": -30.0}}}
    rid = ctl.save_recipe({"name": "Project limit steps", "session": {"dut": "device"}, "about": "Twice.", "needs": "Nothing.",
                           "steps": [dict(step, name="At the project limit", limit=None, onFail="stop"),
                                     dict(step, name="Its own limit", limit=-40.0, onFail="continue")]}, None, "replace")["id"]
    j = through(ctl, ctl.run_recipe(rid, show=False))
    assert len(j["runIds"]) == 2                                             # the first step's stop didn't stop it
    assert j["results"][0]["verdict"] is None                                # not graded: the limits weren't shown as it started
    e = ctl.session.data["recipeRuns"][-1]
    assert [s["pass"] for s in e["steps"]] == [None, True] and (e["passed"], e["failed"]) == (1, 0)
    res, got = pages(monkeypatch, ctl, "pdf", recipe_run=e["id"])
    text = " ".join(t[2] for p in got for t in p[0])
    assert "Runs: 2 · 1 pass, 0 fail" in text and "ran through, 1 passed, 0 failed" in text and "FAIL" not in text


def test_with_external_gain_or_other_units_the_report_gives_the_window_s_level_too_and_says_which_readings_have_them(ctl, monkeypatch):
    """Audit reports-2: with External gain 34 dB and units dBu the window's Noise tile shows the noise less the gain, in
    dBu, input-referred. The report and the CSV give that figure too, on a row that says so, beside the readings at the
    analyzer's inputs in dBV; the settings line and the CSV say which readings the units and the gain apply to."""
    confirm(ctl)
    ctl.patch_settings({"noise": {"extGain": 34.0, "units": "dBu"}})
    rid = ctl.wait_job(ctl.run("noise")["id"], 180)["runIds"][-1]
    rms = {c: ctl.run_record(rid)["results"]["channels"][c]["rms"] for c in "LR"}
    res, got = pages(monkeypatch, ctl, "both", [rid])
    text = [t[2].replace("\u00a0", " ") for p in got for t in p[0]]
    # the noise as the window's card gives it: in dBu, less the gain, referred to the device's input
    noise = next(f for f in ctl.results("noise")["present"]["figures"] if f["id"] == "noise")
    for c in "LR":
        assert noise["per"][c]["unit"] == "dBu" and float(noise["per"][c]["text"].replace("−", "-")) == pytest.approx(rms[c] - 34 + 2.2185, abs=0.051)
        assert any(t.startswith(noise["per"][c]["text"] + " dBu") for t in text)
    foot = " ".join(text)
    assert "Referred to the device's input" in foot
    assert "Level unit dBu" in foot and "DUT gain (input-referred) 34 dB (taken off the readings referred to the device’s input" in foot
    rows = {r[0]: r for r in csv.reader(open(next(f for f in res["files"] if f.endswith(".csv")), encoding="utf-8")) if r}
    said = next(k for k in rows if k.startswith("Noise, "))
    assert rows[said][1] == RD.csv_text(noise["per"]["L"]["text"] + " dBu")       # (a CSV's minus the hyphen-minus)
    assert rows["level reading as the window shows it"][1].startswith("in dBu, less the 34 dB DUT gain (input-referred)")
    # volts, watts into the run's load (a dash without one) and dBr, as the tiles' QA.fmtLevel works them out
    r = {"channels": {"L": {"level": 20.0}, "R": {"level": 14.0}}, "loadOhms": 8.0}
    rows = {x[0]: x[1:] for x in readings_rows("thd", r, {"units": "V", "extGain": 20.0})}
    assert rows["  in V, input-referred (less the 20 dB external gain)"] == ["1 V", "0.501 V"]
    rows = {x[0]: x[1:] for x in readings_rows("thd", r, {"units": "W", "extGain": 0.0})}
    assert rows["  in W"] == ["12.5 W", "3.14 W"]
    rows = {x[0]: x[1:] for x in readings_rows("thd", dict(r, loadOhms=None), {"units": "W", "extGain": 0.0})}
    assert rows["  in W"][0].startswith("—")
    rows = {x[0]: x[1:] for x in readings_rows("thd", r, {"units": "dBr", "dbrRef": "Left level", "extGain": 0.0})}
    assert rows["  in dBr (0 dBr is 20 dBV, the left channel's level)"] == ["0.0 dBr", "-6.0 dBr"]
    assert not any(x[0].startswith("  in ") for x in readings_rows("thd", r, {"units": "dBV", "extGain": 0.0}))


def test_dbr_against_the_left_level_takes_no_external_gain_off_as_the_tile_does(ctl):
    """Audit reports-r1-1: in dBr against the left channel's level the tile (tiles.js QA.unitOff) takes nothing off for
    an External gain, since both sides of the ratio have it: the left level reads 0 dBr, the right R less L. The report's
    and the CSV's row gave every cell the gain too low and called a ratio input-referred."""
    r = {"channels": {"L": {"level": 20.0}, "R": {"level": 14.0}}, "loadOhms": 8.0}
    for m in ("thd", "gen"):
        rows = {x[0]: x[1:] for x in readings_rows(m, r, {"units": "dBr", "dbrRef": "Left level", "extGain": 20.0})}
        assert rows["  in dBr (0 dBr is 20 dBV, the left channel's level)"] == ["0.0 dBr", "-6.0 dBr"]
        assert not any("input-referred" in k for k in rows)
    # a typed reference is a level of its own: the gain still comes off the reading (the tile's -dbrVal - eg)
    rows = {x[0]: x[1:] for x in readings_rows("thd", r, {"units": "dBr", "dbrRef": "Typed", "dbrVal": -10.0, "extGain": 20.0})}
    assert rows["  in dBr, input-referred (less the 20 dB external gain) (0 dBr is -10 dBV)"] == ["10.0 dBr", "4.0 dBr"]
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192, "xtalk": "Off", "extGain": 20.0, "units": "dBr", "dbrRef": "Left level"}})
    rid = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    rows = {x[0]: x for x in csv.reader(ctl.run_csv(rid).splitlines()) if x}
    assert rows["RMS level"][1] == "0.000 dBr"                 # the window's level card: the left level is 0 dBr, nothing taken off
    assert rows["level reading as the window shows it"][1].startswith("in dBr; ")


def test_dbr_against_the_left_level_takes_no_external_gain_off_as_the_level_tile(ctl):
    """Audit window-r1-2: in dBr against the left channel's level both sides of the ratio lose the External gain, so
    the left channel is 0.0 dBr, as the Level tile (QA.unitOff) says; the readings row, the CSV's detail and the
    report's settings line say no gain was taken off it. A typed reference still takes it off."""
    r = {"channels": {"L": {"level": 20.0}, "R": {"level": 14.0}}}
    g = {"units": "dBr", "dbrRef": "Left level", "extGain": 20.0}
    rows = {x[0]: x[1:] for x in readings_rows("thd", r, g)}
    assert rows["  in dBr (0 dBr is 20 dBV, the left channel's level)"] == ["0.0 dBr", "-6.0 dBr"]
    assert not any("input-referred" in k for k in rows)
    rows = {x[0]: x[1:] for x in readings_rows("thd", r, dict(g, dbrRef="Typed", dbrVal=-10.0))}
    assert rows["  in dBr, input-referred (less the 20 dB external gain) (0 dBr is -10 dBV)"] == ["10.0 dBr", "4.0 dBr"]
    confirm(ctl)
    ctl.patch_settings({"thd": dict(g)})
    rid = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    rec = ctl.run_record(rid)
    assert "DUT gain (input-referred) 20 dB (taken off no reading: it falls out of dBr against the left channel’s level)" in RP._settings_text(rec, "thd")
    rows = {x[0]: x[1:] for x in readings_rows("thd", rec["results"], rec["settings"]["thd"])}
    dbr = [v for k, v in rows.items() if k.startswith("  in dBr")]
    assert dbr and dbr[0][0] == "0.0 dBr"


def test_the_external_gain_help_says_the_gain_falls_out_of_dbr_against_the_left_level():
    """Audit window-r2-1: the help's External gain topic promised the gain taken off the level reading and its graph,
    and a report row marked input-referred; in dBr against the left channel's level (as_window gives no gain) neither
    holds, and the help says so."""
    import json
    from pathlib import Path
    from app.readings import as_window
    para = json.loads((Path(RP.__file__).parent / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["extgain"]["paras"][0]
    g = {"units": "dBr", "dbrRef": "Left level", "extGain": 20.0}
    assert as_window("thd", g) == ("dBr", 0.0) and as_window("gen", g) == ("dBr", 0.0)
    rows = [x[0] for x in readings_rows("thd", {"channels": {"L": {"level": 0.0}, "R": {"level": 0.0}}}, g)]
    assert not any("input-referred" in k for k in rows)
    assert "In dBr against the left channel’s level the gain falls out of the ratio" in para
    assert "nothing is taken off the dBr figures, the graph or the report" in para


def test_a_response_s_csv_names_what_its_gain_is_against_and_the_size_row_is_named_by_its_setting(ctl):
    """Audit reports-6 and reports-9: the gain column of a response's CSV is against the gain at 1 kHz by default and
    its heading and details say so (and whether the analyzer's delay is in the phase); the size the run was read with
    is named by its own setting (a response's Length, not "FFT size"), and left out where none applies."""
    confirm(ctl)
    rid = ctl.wait_job(ctl.run("fr")["id"], 180)["runIds"][-1]

    def parts(text):
        rows = list(csv.reader(text.splitlines()))
        head = next(r for r in rows if r and r[0] == "frequency Hz")
        return {r[0]: r[1] for r in rows[:rows.index(head)] if len(r) > 1}, head
    details, head = parts(ctl.run_csv(rid))
    assert head[1] == "L gain dB against 1 kHz" and head[4] == "R gain dB against 1 kHz"
    assert details["gain against"] == "the gain at 1 kHz (0 dB there)" and details["analyzer delay"] == "removed from the phase and the delays"
    assert details["Sweep length"] == "65536" and "FFT size" not in details
    ctl.patch_settings({"fr": {"norm": "Absolute", "delay": "Included"}})
    details, head = parts(ctl.run_csv(rid))
    assert head[1] == "L gain dB" and details["gain against"] == "the generator (absolute)"
    assert details["analyzer delay"] == "included in the phase and the delays"
    ctl.patch_settings({"fr": {"norm": "1 kHz", "normHz": 400.0}})
    assert parts(ctl.run_csv(rid))[1][1] == "L gain dB against 400 Hz"
    from app.readings import _size_row
    assert _size_row("fr", {"method": "Stepped", "len": 65536, "nfft": 8192, "view": "Gain"}) == (None, None)
    assert _size_row("thd", {"fft": 8192}) == ("FFT size", 8192) and _size_row("wave", {"fft": 4096}) == ("FFT size", 4096)


def test_a_run_s_csv_names_its_band_s_edges_the_user_curve_and_an_adaptive_sweep_s_sizes(ctl):
    """Audit reports2-15 and reports2-23: the details give a band's edges beside its setting's name and the user's own
    weighting curve by its name when it was on; an adaptive sweep gives the range of its steps' own FFT sizes, and each
    step's size is in its row."""
    confirm(ctl)

    def details(rid):
        rows = list(csv.reader(ctl.run_csv(rid).splitlines()))
        return {r[0]: r[1] for r in rows[1:rows.index([])] if len(r) > 1}, rows
    ctl.set_user_weighting("my curve", [[20, -20.0], [1000, 0.0], [20000, -20.0]])
    ctl.patch_settings({"noise": {"band": "Custom", "lo": 400.0, "hi": 8000.0, "weightUser": "On"}})
    d, _ = details(ctl.wait_job(ctl.run("noise")["id"], 180)["runIds"][-1])
    assert d["band"] == "Custom, 400 Hz to 8 kHz" and d["weighting"] == 'None, with the user curve "my curve"'
    ctl.patch_settings({"noise": {"band": "20-20k", "weightUser": "Off", "weight": "A"}})
    d, _ = details(ctl.wait_job(ctl.run("noise")["id"], 180)["runIds"][-1])
    assert d["band"] == "20-20k, 20 Hz to 20 kHz" and d["weighting"] == "A"
    ctl.patch_settings({"tvf": {"pts": "1", "fft": 8192, "fftMode": "Adaptive", "level": -30.0}})
    d, rows = details(ctl.wait_job(ctl.run("tvf")["id"], 300)["runIds"][-1])
    assert d["FFT size"] == "adaptive, 8192 to 131072"
    k = next(i for i, r in enumerate(rows) if r and r[0] == "step")
    assert rows[k][-1] == "FFT size" and {int(r[-1]) for r in rows[k + 1:] if r and r[0].isdigit()} == {8192, 16384, 32768, 65536, 131072}


def test_a_response_s_csv_read_against_the_riaa_curve_says_the_curve_s_delay_is_out_of_its_group_delay(ctl):
    """Audit reports-r2-1: read against the RIAA curve, the curve's phase is taken out of the phase, and the group delay
    column comes from that phase, so the curve's own group delay is out of it too: the column moves from the Flat
    reading by the curve's group delay, and the details say so."""
    import numpy as np
    from qa403.measure import riaa_response
    confirm(ctl)
    rid = ctl.wait_job(ctl.run("fr")["id"], 180)["runIds"][-1]

    def read():
        rows = list(csv.reader(ctl.run_csv(rid).splitlines()))
        i = next(k for k, r in enumerate(rows) if r and r[0] == "frequency Hz")
        assert rows[i][3] == "L group delay us"
        return ({r[0]: r[1] for r in rows[:i] if len(r) > 1},
                np.array([[float(r[0]), float(r[3]) if r[3] else np.nan] for r in rows[i + 1:] if r and r[0]]))
    ctl.patch_settings({"fr": {"norm": "Absolute", "target": "Flat"}})
    _, flat = read()
    ctl.patch_settings({"fr": {"target": "RIAA"}})
    details, riaa = read()
    assert details["phase"] == "the RIAA curve's phase taken out, and so its group delay out of the group delay"
    for f0 in (100.0, 400.0, 1000.0, 10000.0):
        k = int(np.argmin(np.abs(riaa[:, 0] - f0)))
        f = riaa[k, 0] * np.array([0.999, 1.001])
        ph = np.unwrap(np.radians(riaa_response(f)[1]))
        curve_gd = -(ph[1] - ph[0]) / (2 * np.pi * (f[1] - f[0])) * 1e6
        assert abs((riaa[k, 1] - flat[k, 1]) + curve_gd) < 1.0 + 0.01 * abs(curve_gd), (f0, riaa[k, 1] - flat[k, 1], curve_gd)


def test_a_response_s_csv_read_against_the_riaa_curve_says_the_curve_is_taken_out_of_its_gain(ctl):
    """Audit reports-r1-2: read against the RIAA curve, a response's gain column is the device's departure from the
    curve (the gain against the generator less the curve, 0 dB at 1 kHz), not its gain against the generator: the
    details say so, and that the curve's phase is out of the phase; a correction curve and the loopback calibration
    taken out are named the same way."""
    import numpy as np
    from qa403.measure import riaa_response
    from app.readings import _fr_rows
    confirm(ctl)
    rid = ctl.wait_job(ctl.run("fr")["id"], 180)["runIds"][-1]

    def read():
        rows = list(csv.reader(ctl.run_csv(rid).splitlines()))
        i = next(k for k, r in enumerate(rows) if r and r[0] == "frequency Hz")
        return {r[0]: r[1] for r in rows[:i] if len(r) > 1}, np.array([[float(r[0]), float(r[1])] for r in rows[i + 1:] if r and r[0]])
    ctl.patch_settings({"fr": {"norm": "Absolute"}})
    details, against = read()
    assert details["gain against"] == "the generator (absolute)"
    ctl.patch_settings({"fr": {"target": "RIAA"}})
    details, riaa = read()
    assert details["gain against"] == "the generator (absolute), less the RIAA curve (0 dB at 1 kHz)"
    assert details["phase"] == "the RIAA curve's phase taken out, and so its group delay out of the group delay"
    # the column is what the words say: the gain against the generator less the curve
    assert np.allclose(riaa[:, 0], against[:, 0])
    assert np.allclose(riaa[:, 1], against[:, 1] - riaa_response(riaa[:, 0])[0], atol=1e-3)
    ctl.patch_settings({"fr": {"norm": "1 kHz"}})
    details = {r[0]: r[1] for r in csv.reader(ctl.run_csv(rid).splitlines()) if len(r) > 1}
    assert details["gain against"] == "the gain at 1 kHz (0 dB there), after taking out the RIAA curve"
    ctl.patch_settings({"fr": {"target": "Flat"}})
    details = {r[0]: r[1] for r in csv.reader(ctl.run_csv(rid).splitlines()) if len(r) > 1}
    assert details["gain against"] == "the gain at 1 kHz (0 dB there)" and "phase" not in details
    done = {"target": "RIAA + IEC", "corrected": {"cal": {"runId": "r0001"}, "curve": "mic.txt"}}
    assert _fr_rows({"norm": "Absolute"}, done)[0][1] == ("the generator (absolute), less the loopback calibration, the "
                                                         "correction curve mic.txt and the RIAA + IEC curve (0 dB at 1 kHz)")


def test_latest_is_the_newest_by_date_and_the_runs_together_list_every_run_they_count(ctl, tmp_path):
    """Audit reports-7: scope "latest" took the highest-numbered run, so a run imported from another project, measured
    earlier, was reported as the latest. Audit reports-8: the runs-together table listed the newest 18 under a heading
    counting all of them."""
    confirm(ctl)
    src = ctl.session.path
    ctl.wait_job(ctl.run("thd")["id"], 180)                       # the source project's run, made first
    ctl.new_project("Report tests, two", {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0})
    confirm(ctl)
    import time
    time.sleep(1.1)                                               # a second later: the own run is the newer
    own = ctl.wait_job(ctl.run("thd")["id"], 180)["runIds"][-1]
    got = ctl.import_runs(str(src))["imported"][0]["id"]
    assert got > own and ctl.run_record(got)["created"] < ctl.run_record(own)["created"]
    assert RP._pick(ctl, None, "latest") == [own]

    class Book:
        dry = True

        def __init__(self):
            self.pages = []

        def save(self, fig):
            self.pages.append([t.get_text() for t in fig.texts])
            RP.plt.close(fig)
    recs = [{"id": f"r{n:04d}", "meas": "thd", "created": f"2026-11-18T08:{n:02d}:00", "results": {"summary": "THD+N −90.0 dB"},
             "verdict": None, "settings": {}} for n in range(1, 21)]
    book = Book()
    RP._together_page(book, "thd", recs, "light")
    listed = {m for p in book.pages for t in p for m in re.findall(r"\br\d{4}\b", t)}
    assert listed == {r["id"] for r in recs} and book.pages[0][0] == "Level & distortion: 20 runs together"


def test_the_cover_run_pages_and_csv_name_each_run_s_own_device_not_the_project_page_s_today(ctl, monkeypatch):
    """Audit consistency2-6: a run keeps the device it was measured on; after the Project page's device is changed, a
    report of the run names the run's device on its cover, its page and its CSV, never today's; runs of two devices
    are both named."""
    ctl.patch_settings({"session": {"device": "A device"}})
    confirm(ctl)
    rid = ctl.wait_job(ctl.run("thd")["id"], 120)["runIds"][-1]
    ctl.patch_settings({"session": {"device": "Another amplifier", "model": "Mk II"}})
    for how in ("now", "measured"):
        res, got = pages(monkeypatch, ctl, "both", [rid], analysis=how)
        words = [t[2] for texts, _ in got for t in texts]
        lines = [ln for w in words for ln in w.splitlines()]
        assert any("Device under test: A device" in ln for ln in lines[:4]), lines[:4]        # the report's own lines
        assert not any("Another amplifier" in w for w in words)
        assert "Device under test" in lines and "A device" in lines                             # and the run's setup
        rows = list(csv.reader(open([f for f in res["files"] if f.endswith(".csv")][0], encoding="utf-8")))
        assert ["device under test", "A device"] in rows
    assert ["device under test", "A device"] in list(csv.reader(ctl.run_csv(rid).splitlines()))
    confirm(ctl)                                       # the hookup is asked again for the new device
    other = ctl.wait_job(ctl.run("thd")["id"], 120)["runIds"][-1]
    _, got = pages(monkeypatch, ctl, "pdf", [rid, other])
    lines = [ln for texts, _ in got for t in texts for ln in t[2].splitlines()]
    assert "Device under test: several: A device; Another amplifier, Mk II" in lines


def test_a_note_made_on_the_window_s_waveform_lands_at_its_place_on_the_report_s_graph(ctl, monkeypatch):
    """reports2-12: a note on a quiet tone's waveform is kept in the window's units (mV, as graph.js picks them by the
    signal's size); the report drew that view always in volts, so a note at the 141 mV peak sat at y = 141 on an axis
    running ±0.156. The report's graph now picks its units as the window does, and the note lands on the peak."""
    confirm(ctl)
    ctl.patch_settings({"thd": {"view": "Waveform", "level": -40.0}})
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    w = ctl.results("thd")["results"]["graph"]["waveform"]
    i = max(range(len(w["L"])), key=lambda k: abs(w["L"][k]))
    peak = max(abs(v) for c in "LR" for v in w[c])
    assert 5e-4 <= peak < 0.5, peak                    # the window draws this in mV (graph.js waveModel)
    note = {"view": "Waveform", "x": i * w["dt"] * 1000, "y": w["L"][i] * 1e3, "text": "the peak"}
    ctl.set_annotations(rid, [note])
    got = []
    save = RP._Book.save

    def keep(book, fig):
        if not book.dry:
            got.extend((ax.get_ylabel(), ax.get_ylim(), [t.xy for t in ax.texts if t.get_text().endswith("the peak")])
                       for ax in fig.axes if ax.get_title(loc="left").split("\n")[0] == "Waveform")
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    RP.make_report(ctl, "pdf", [rid], sections={"cover": False, "summary": False, "grades": False})
    assert got, "no waveform graph in the report"
    ylabel, (y0, y1), anchors = got[0]
    assert ylabel == "mV" and anchors and y0 <= anchors[0][1] <= y1, got[0]


def test_an_imported_run_keeps_its_graph_notes_in_the_window_and_its_first_edit_there_keeps_them(ctl, tmp_path):
    """Audit reports2-11: an imported run's notes on its graph were in its record but not in the project's index, so the
    window (GET /results) showed none and its first edit replaced them. A project that imported runs before the index
    kept them reads them from the record."""
    confirm(ctl)
    a = through(ctl, ctl.run("thd"))["runIds"][-1]
    two = [{"view": "Spectrum", "x": 2000.0, "y": -80.0, "text": "the second harmonic"}, {"view": "Spectrum", "x": 60.0, "y": -120.0, "text": "hum?"}]
    ctl.set_annotations(a, two)
    arch = ctl.export_runs([a], str(tmp_path / "one run"))["path"]
    ctl.new_project("Project B", {"dut": "device", "device": "Preamp B"})
    ia = ctl.import_runs(arch)["imported"][0]["id"]
    ctl.open_run(ia)
    w = ctl.results("thd")["annotations"]
    assert [x["text"] for x in w] == ["the second harmonic", "hum?"]
    ctl.set_annotations(ia, w + [{"view": "Spectrum", "x": 3000.0, "y": -90.0, "text": "added here"}])
    assert [x["text"] for x in ctl.run_record(ia)["annotations"]] == ["the second harmonic", "hum?", "added here"]
    ib = ctl.import_runs(arch)["imported"][0]["id"]                 # as a project that imported it before the fix holds it
    with ctl.lock:
        info = next(r for r in ctl.session.runs if r["id"] == ib)
        info.pop("annotations", None)
    assert [x["text"] for x in ctl.annotations(ib)] == ["the second harmonic", "hum?"]


def test_a_run_imported_from_another_project_says_so_on_its_page_in_the_summary_and_in_its_csv(ctl, tmp_path, monkeypatch):
    """Audit reports2-17: a run brought in from another project was reported as this project's, with no word of where it
    came from on its page, in the summary or in its CSV."""
    confirm(ctl)
    a = through(ctl, ctl.run("thd"))["runIds"][-1]
    arch = ctl.export_runs([a], str(tmp_path / "from A"))["path"]
    ctl.new_project("Project B", {"dut": "device", "device": "Preamp B"})
    ri = ctl.import_runs(arch)["imported"][0]["id"]
    res, got = pages(monkeypatch, ctl, "both", [ri])
    words = "\n".join(t[2] for texts, _ in got for t in texts)
    assert f"Imported from Report tests, its {a} (measured there)" in words
    assert "Device under test\nAn amplifier" in words                     # (its setup's record: the run's own device)
    rows = list(csv.reader(open([f for f in res["files"] if f.endswith(".csv")][0], encoding="utf-8")))
    assert ["imported from", f"Report tests, its {a}"] in rows
    confirm(ctl)
    other = through(ctl, ctl.run("thd"))["runIds"][-1]
    _, got = pages(monkeypatch, ctl, "pdf", [ri, other])
    words = " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())
    assert f"imported from Report tests, its {a}" in words                 # the summary of a report of two runs


def test_the_readings_of_a_run_whose_input_clipped_say_so_first_and_give_levels_only_as_lower_bounds():
    """window2-8: the readings (the report's table, the CSV, the API's readings) of a clipped Level & distortion run gave
    the analyzer's clipped input as the device's: Level 8.4 dBV, 0.872 W, Gain 8.240 dB, THD+N -13.3 dB. They say first
    that the input clipped; the levels, power and gain are only what the output was at least (a clipped sine reads low);
    THD, THD+N, SNR, SINAD and the residuals are a dash. A Noise run's noise figures too."""
    from app import readings as RD
    ch = {"level": 8.437, "fundamental": 8.24, "gain": 8.24, "watts": 0.8722, "volts": 2.642, "thd": -13.3, "thdn": -13.33,
          "snr": 90.0, "sinad": 13.3, "enob": 1.9, "phase": 0.0, "polarity": "same", "thdnLevel": -4.9, "noiseLevel": -90.0}
    res = {"meas": "thd", "overloaded": True, "loadOhms": 8.0, "channels": {"L": dict(ch), "R": dict(ch)},
           "tone": {"hz": 1000.0, "dbv": 0.0, "channels": "LR"}, "channelsPlayed": "LR"}
    rows = readings_rows("thd", res)
    assert rows[0][0] == "The input clipped" and "not the device's" in rows[0][1]
    by = {r[0]: r for r in rows}
    assert by["THD+N"][1:] == ["—", "—"] and by["THD"][1:] == ["—", "—"] and by["SNR"][1:] == ["—", "—"] and by["SINAD"][1:] == ["—", "—"]
    assert by["THD+N as a level"][1:] == ["—", "—"]
    assert by["RMS level"][1] == "more than 8.4 dBV" and by["Gain"][1] == "more than 8.240 dB"
    power = next(r for r in rows if r[0].startswith("Output power"))
    assert power[1] == "more than 0.872 W"
    assert by["Polarity"][1] == "normal"
    assert ("THD+N", "L") not in RD.last_raw() and ("Level", "L") not in RD.last_raw()       # nothing graded or differenced on them
    noise = readings_rows("noise", {"meas": "noise", "overloaded": True, "weighting": "None",
                                    "channels": {"L": {"rms": -2.0, "unweighted": -2.0, "a": -3.0, "c": -2.1, "snr": 2.0, "dc_mv": 0.1}, "R": None}})
    assert noise[0][0] == "The input clipped"
    assert all(r[1] in ("—", "") for r in noise[1:]), noise
    plain = readings_rows("thd", dict(res, overloaded=False))
    assert plain[0][0] == "RMS level" and {r[0]: r for r in plain}["THD+N"][1] == "-13.3 dB"
