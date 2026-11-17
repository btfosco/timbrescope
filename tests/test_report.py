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
from app.store import Store                                         # noqa: E402
from qa403.fake import FakeAnalyzer                                 # noqa: E402

BY = "the report tests"


def amp():
    return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=amp)
    c.new_project("Report tests", {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0})
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "xtalk": "Off"}, "fr": {"len": 65536}, "noise": {"fft": 8192}})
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
    # ±0.1 dB: flat within 0.007 dB passes (it read MARGINAL against the 3 dB margin before); 0.08 dB used is marginal
    assert fr(0.1, 0.0068)["grade"] == "pass" and fr(0.1, 0.0068)["used"] == pytest.approx(0.068, abs=0.001)
    assert fr(0.1, 0.07)["grade"] == "pass" and fr(0.1, 0.08)["grade"] == "marginal" and fr(0.1, 0.12, False)["grade"] == "fail"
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


def test_the_grade_line_and_the_verdict_say_their_units(ctl):
    g = RP.grade("thd", {"metric": "THD+N", "limit": -40.0, "values": {"L": -115.04, "R": -115.12}, "pass": True})
    line = RP._grade_line(dict(g, runId="r0001", measurement="thd"))
    assert "THD+N L −115.0 / R −115.1 dB, limit −40 dB  ·  PASS by 75.0 dB" in line
    f = RP.grade("fr", {"metric": "Deviation from 1 kHz", "limit": 0.5, "values": {"L": 0.0068}, "pass": True})
    assert "limit ±0.5 dB  ·  PASS: 1 % of the tolerance used" in RP._grade_line(dict(f, runId="r0002", measurement="fr"))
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
    line = drive_line(ctl.run_record(thd)["results"])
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
    assert any("spectrogram" in t for t in titles) and any("waterfall" in t for t in titles)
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
    """A recipe run once at 0.5 W (q0001), then at every level in turn (q0002 to q0004: 20 W is above the ceiling and
    can't run), then a run of its own: {single, series (the job), rounds [q], plain}."""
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
    plain = through(ctl, ctl.run("thd"))["runIds"][-1]
    return {"single": single, "series": j["id"], "rounds": rounds, "plain": plain, "rr": {e["id"]: e for e in rr}}


def test_a_report_groups_runs_under_their_recipe_run_and_lists_a_round_that_couldn_t_run(ctl, monkeypatch):
    """F4/F6 (decisions 7, 49, 50, 53): a heading per recipe run (recipe, round n of N, level), run pages titled by their
    step with the measurement under it, the round that couldn't run listed under its series with its reason, and the
    summary counting the rounds and the recipe runs."""
    x = _recipe_runs(ctl)
    q1, (r1, r2, r3) = x["single"]["recipe"]["run"], x["rounds"]
    failed = x["rr"][r2]
    res, got = pages(monkeypatch, ctl, "both", scope="all", sections={"contents": True})
    assert res["recipeRuns"] == [q1, r1, r2, r3] and res["pages"] == len(got)
    words = [t[2] for texts, _ in got for t in texts]
    text = " ".join(" ".join(words).split())
    assert "Recipe runs: 4" in words
    assert f"“Report levels amp” at each entry of “Measurement level” in turn · {x['series']}: 3 rounds, 2 ran through, 1 couldn't" in text
    assert failed["state"] == "failed" and failed["note"].startswith("2 of 2 steps couldn't run: Step 1, Gain and distortion at 20 W: ")
    assert f"Round 2 of 3 · at 20 W · {r2}: couldn't run: " in text and "20 W into 8 Ω" in text        # the round's line carries its reason
    e1 = x["rr"][q1]
    assert "Runs not from a recipe" in words and f"“Report levels amp” · at 0.5 W · {q1}: ran through, {e1['passed']} passed, {e1['failed']} failed" in text
    # the contents: each recipe run, its runs under it; the series, its rounds that kept runs, theirs under them
    contents = next(texts for texts, _ in got if any(t[2] == "Contents" for t in texts))
    entries = [t[2].strip() for t in contents if t[5] != "right" and t[2] != "Contents"]
    assert entries[1] == f"“Report levels amp” · at 0.5 W · {q1}" and entries[2].startswith("Gain and distortion at 0.5 W  ·  r0001")
    k = entries.index(f"“Report levels amp” at each entry of “Measurement level” in turn · {x['series']}")
    assert entries[k + 1] == f"Round 1 of 3 · at 1 W · {r1}" and entries[k + 2].startswith("Gain and distortion at 1 W  ·  ")
    assert f"Round 3 of 3 · at 0.5 W · {r3}" in entries and not any(e.startswith("Round 2 of 3") for e in entries)   # no runs, no page
    # a round's first run page: its recipe run's heading over the run's own title, the step's, the measurement under it
    for texts, _ in got:
        tops = [t for t in texts if t[3] == 14]
        if tops and tops[0][2].startswith("Gain and distortion at 1 W  ·  "):
            band = [t[2] for t in texts if t[3] in (11, 8.5) and t[1] > tops[0][1]]
            e = x["rr"][r1]
            assert band[:2] == ["“Report levels amp” · round 1 of 3 · at 1 W",
                                f"{r1} · started {e['started'][:16].replace('T', ' ')} · ran through, {e['passed']} passed, {e['failed']} failed"]
            sub = " ".join(t[2] for t in texts if t[3] == 9)
            assert sub.startswith(f"Level & distortion  ·  step 1 of “Report levels amp”, round 1 of 3 at 1 W ({r1})")
            break
    else:
        raise AssertionError("no page for round 1's first run")
    # the series' own page lists every round, the one that couldn't run too
    series_page = next(texts for texts, _ in got if any(t[2].startswith("“Report levels amp” at each entry") and t[3] == 16 for t in texts))
    assert [t[2] for t in series_page if t[2].startswith(("Round ",))] == [f"Round 1 of 3 · at 1 W · {r1}", f"Round 2 of 3 · at 20 W · {r2}",
                                                                           f"Round 3 of 3 · at 0.5 W · {r3}"]
    for k_, (texts, _) in enumerate(got, 1):                                  # nothing off the page or printed over another
        assert not _overlaps(texts), (k_, _overlaps(texts))
    # each run's CSV says which recipe, recipe run, step, round and level it was
    rid = x["rr"][r1]["steps"][0]["runId"]
    rows = list(csv.reader(open(next(f for f in res["files"] if f.endswith(f"{rid}_thd.csv")), encoding="utf-8")))
    assert ["recipe", "Report levels amp"] in rows and ["recipe run", r1] in rows and ["recipe step", "1, Gain and distortion at 1 W"] in rows
    assert ["recipe round", "1 of 3"] in rows and ["recipe levels", "1 W"] in rows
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
    assert whole["runs"] == [s["runId"] for q in (r1, r3) for s in x["rr"][q]["steps"]] and whole["recipeRuns"] == [r1, r2, r3]
    assert RP.make_report(ctl, "csv", recipe_run=q1)["runs"] == x["single"]["runIds"]
    for kw, status, code, words in ((dict(recipe_run=r2), 409, "nothing_to_report", f"{r2} kept no runs: it couldn't run: "),
                                    (dict(recipe_run="q0099"), 404, "no_such_recipe_run", "No recipe run q0099"),
                                    (dict(series="j0099"), 404, "no_such_series", "No series j0099"),
                                    (dict(series=x["series"], scope="all"), 400, "bad_request", "one way"),
                                    (dict(recipe_run=r1, run_ids=["r0001"]), 400, "bad_request", "one way"),
                                    (dict(recipe_run=3), 400, "bad_request", "recipeRun is a recipe run's id")):
        with pytest.raises(ApiError) as e:
            RP.make_report(ctl, "csv", **kw)
        assert (e.value.status, e.value.code) == (status, code) and words in e.value.message, (kw, e.value.message)
    # over HTTP, as the window's button and the client send it
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        assert c.report("csv", recipe_run=r3)["recipeRuns"] == [r3]
        assert c.request("POST", "/api/v1/report", {"format": "csv", "series": x["series"]})["recipeRuns"] == [r1, r2, r3]
        with pytest.raises(ClientError) as e:
            c.request("POST", "/api/v1/report", {"format": "csv", "recipeRun": r2})
        assert e.value.status == 409 and e.value.code == "nothing_to_report"
    finally:
        srv.stop()


def test_a_figure_of_the_pair_of_channels_is_printed_once_across_both_columns(ctl, monkeypatch):
    """F24 (decision 56): "Channel match, R−L" one figure spanning L and R, the phase between the channels its own row."""
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    rows = {row[0]: row[1:] for row in readings_rows("thd", ctl.run_record(rid)["results"])}
    assert rows["Channel match, R−L"][1] == "" and rows["Channel match, R−L"][0].endswith(" dB")
    assert rows["Phase between the channels, R−L"][1] == "" and rows["Phase between the channels, R−L"][0].endswith(" °")
    _, got = pages(monkeypatch, ctl, "pdf", [rid])
    texts = [t for tx, _ in got for t in tx]
    for label in ("Channel match, R−L", "Phase between the channels, R−L"):
        y = next(t[1] for t in texts if t[2] == label)
        cells = [t for t in texts if abs(t[1] - y) < 1e-9 and t[2] != label]
        assert len(cells) == 1 and cells[0][0] == RP.READ_COLS[1], cells          # under L, nothing under R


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
    assert RP._series_count(groups[0]) == "3 rounds, 2 ran through, 1 couldn't"
    assert RP._series_count(groups[1]) == "2 rounds, 1 ran through, 1 stopped at a failed step"
    assert RP._skipped(groups[1]) == "3 W was left out: on this project it comes to the same level as 2 W."
    assert RP._outcome(rr[1]) == "couldn't run: Step 1, Gain at 2 W: above the ceiling."
    assert RP._recipe_title(rr[1]) == "“Amp” · round 2 of 3 · at 2 W" and RP._recipe_title(rr[3]) == "“Amp”"
    with pytest.raises(ApiError) as e:
        RP._scoped(type("C", (), {"session": type("S", (), {"runs": []})()})(), rr, None, "j0001")
    assert e.value.code == "ambiguous_series" and "q0001, q0002, q0003; q0005, q0006" in e.value.message
    ref = {"run": "q0001", "id": "amp", "name": "Amp", "step": 0, "stepName": "Gain at 1 W", "pass": 0, "level": "1 W"}
    gone = RP._stand_in(ref, rr[4:])                                       # older than the oldest kept: it went with the cut
    assert RP._recipe_title(gone) == "“Amp” · round 1 · at 1 W"
    assert RP._outcome(gone) == "no longer kept in the project (the newest 200 recipe runs are kept)"
    for kept in (rr, []):                                                   # any other id the project hasn't: not said to be cut
        assert RP._outcome(RP._stand_in(ref, kept)) == "not among the project's kept recipe runs"


def test_a_round_that_went_on_past_a_step_that_couldn_t_run_counts_as_couldn_t_and_says_why():
    """F6 (decision 50) with W-07's records: a step refused by the ceiling is kept failed while its round goes on and ends
    done; the round counts as one that couldn't run through, as the Recipes card counts it, and says which step and why.
    A round cancelled by the hookup's withdrawal says so once."""
    why = "20 W into 8 Ω takes +2.0 dBV at its input: above the +0.0 dBV ceiling."
    ok = {"name": "Response", "state": "done", "pass": True, "runId": "r0001"}
    refused = {"name": "Gain at 20 W", "state": "failed", "why": why, "runId": None, "pass": None}

    def q(n, idx, state, steps, note=None):
        return {"id": f"q{n:04d}", "recipe": "amp", "name": "Amp", "job": "j0004", "state": state, "note": note,
                "passed": sum(1 for x in steps if x.get("pass") is True), "failed": 0, "levels": {"level": ["1 W", "20 W", "0.5 W"][idx]},
                "series": {"level": "level", "index": idx, "of": 3}, "steps": steps}
    rr = [q(1, 0, "done", [ok, ok]), q(2, 1, "done", [refused, ok], note=f"1 of 2 steps couldn't run: Step 1, Gain at 20 W: {why}"),
          q(3, 2, "done", [ok, ok])]
    assert RP._series_count(RP._series_groups(rr)[0]) == "3 rounds, 2 ran through, 1 couldn't"
    assert RP._outcome(rr[1]) == ("ran, 1 of 2 steps couldn't run, 1 passed, 0 failed. Step 1, Gain at 20 W: "
                                  + why.replace("-", "−"))
    rr[1]["note"] = None                                                    # no note: the reason comes from the step itself
    assert RP._outcome(rr[1]).endswith("1 passed, 0 failed. Step 1, Gain at 20 W: " + why)
    # cancelled when the hookup was withdrawn: said once, the reason beside the word
    gone = {"id": "q0009", "recipe": "amp", "name": "Amp", "job": "j0009", "state": "cancelled", "passed": 0, "failed": 0,
            "note": "Cancelled: the hookup was withdrawn.", "steps": [{"name": "Gain", "state": "not run"}]}
    assert RP._outcome(gone) == "cancelled (the hookup was withdrawn), 0 passed, 0 failed"
    with pytest.raises(ApiError) as e:
        RP._scoped(type("C", (), {"session": type("S", (), {"runs": []})()})(), [gone], "q0009", None)
    assert e.value.message == "q0009 kept no runs: it was cancelled (the hookup was withdrawn), 0 passed, 0 failed."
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
    assert res["recipeRuns"] == [q] and "Recipe runs: 1, still in progress" in words
    assert f"“Live levels” · at 0.2 V · {q}: in progress, waiting at step 2 of 2: " in text and "so far" in text
    assert "no longer kept" not in text and "not among" not in text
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
    assert res["recipeRuns"] == [q, first[0], now] and "Recipe runs: 3, one of them still in progress" in words
    assert f"“Live levels” at each entry of “Measurement level” in turn · {j['id']}: 2 of 3 rounds, 1 ran through, 1 in progress" in text
    assert f"Round 2 of 3 · at 0.2 V · {now}: in progress, waiting at step 2 of 2: " in text
    assert "no longer kept" not in text and "not among" not in text
    heads = [w for w in words if w.startswith("“Live levels” at each entry")]
    assert len(heads) == 2                                                  # one series: the summary's line and its page's title
    assert [w for w in words if w.startswith("Round ")] == [f"Round 1 of 3 · at 0.1 V · {first[0]}", f"Round 2 of 3 · at 0.2 V · {now}"]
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
    assert words.count("Runs not from a recipe") == 1
    k = words.index("Runs not from a recipe")
    assert any(w.startswith(f"“One look” · {q}:") for w in words[:k])
    end = next(i for i, w in enumerate(words) if w.startswith("Against the limits"))
    assert [w.split()[0] for w in words[k + 1:end] if re.match(r"r\d{4}  ", w)] == [a, b]
