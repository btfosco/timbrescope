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
