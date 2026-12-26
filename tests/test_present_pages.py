"""Noise & hum, Intermodulation and Readings over time drawn from their run's presentation (app/present_pages.py), from
either source: their cards, their notices one a cause, their checks named, what they read as rows of tables; every
figure the run's own reading, every count counted from the run, and every sentence true of each run that can show it
(a clean run, a fault, a run stopped half way, one channel, a weighting or detector the analyzer's figures do not
cover, a run saved by an earlier version, a DAC and an analogue device). Nothing the run stored is changed, and a saved
run opens as measured, its recording never analysed again."""
from __future__ import annotations

import copy
import gzip
import json
import re
from pathlib import Path

import pytest

from app import present as PR
from app import present_pages as PP
from dac import names as NM

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
ANALOGUE = ("an_noise", "an_noise_hum", "an_noise_c", "an_noise_qp", "an_imd_smpte", "an_imd_ccif", "an_imd_din",
            "an_imd_multitone", "an_imd_npr", "an_imd_sweep", "an_imd_freq", "an_trend", "an_trend_stopped",
            # (made in the fix round: an external gain, dBu, 50 Hz mains, a multitone whose channels read apart, DIM, by hand)
            "ax_noise_eg", "ax_noise_dbu", "ax_noise_50", "ax_imd_multitone_lr", "ax_imd_dim", "ax_trend_hand",
            # (0.49.0: three tones, Cordell's defaults, through a device of known second- and third-order terms)
            "ax_imd_three")
DAC = ("dc_noise", "dc_imd", "dc_trend", "dx_noise", "dx_imd", "dx_trend")
ALL = ANALOGUE + DAC
HELP = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]


def rec(name: str) -> dict:
    with gzip.open(HERE / f"pages_{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def got_of(r: dict) -> dict:
    # (as the controller draws a run shown as measured: its own external gain, the Display units and what is connected
    # as its settings had them)
    st = r.get("settings") or {}
    g, sess = st.get(r.get("meas")) or {}, st.get("session") or {}
    return {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001", "created": r.get("created"),
            "own": r.get("own"), "appVersion": r.get("appVersion"), "extGain": float(g.get("extGain") or 0.0),
            "units": g.get("units") or "dBV", "dut": sess.get("dut"), "load": float(sess.get("load") or 0.0)}


def pres(name: str, r: dict = None) -> dict:
    r = r or rec(name)
    return PR.present(r["meas"], got_of(r))


def _words(p: dict):
    """What the page prints of the presentation: its notices, flags, line, cards and their reasons, checks, tables."""
    out = [n["text"] for n in p["notices"]] + [n["head"] for n in p["notices"]] + [f["text"] for f in p["flags"]]
    out += [p["line"]["head"], p["line"]["text"], p.get("stopped") or ""]
    for f in p["figures"]:
        out += [f["name"], f.get("hover") or "", (f.get("said") or {}).get("reason") or ""]
        out += [str((c or {}).get(k) or "") for c in f["per"].values() for k in ("text", "why", "where", "alt")]
        out += [str(x) for d in f.get("detail") or [] for x in d]
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        out += [r["name"], r.get("cell") or "", r.get("whyWords") or "", r.get("do") or "", r.get("hover") or ""]
    for t in p.get("tables") or []:
        out += [t["title"], t.get("note") or "", t.get("empty") or ""] + [str(h) for h in t["head"]] + [str(c) for row in t["rows"] for c in row]
    return [w for w in out if w]


@pytest.mark.parametrize("name", ALL)
def test_each_page_presents_in_the_fixed_words_with_no_code_clause_or_file(name):
    p = pres(name)
    assert p["kind"] == "tables" and p["measurement"] == rec(name)["meas"] and p["measurement"] in PR.TABLED
    for f in p["figures"]:
        for c in f["per"].values():
            assert c.get("standing") in PR.STANDINGS + (None,), (f["id"], c)
    bad = [w for w in _words(p) if re.search(r"\b[KX]\d{1,2}\b|\bAES17(?:-\d{4})? \d+\.\d|\(\d+\.\d+(?:\.\d+)?\)|\.wav\b|"
                                              r"\bstab:\d|\bpair:[\w-]|\bt60\b|\bL[12]\b|−0\.0+\b(?![\d.])|\bNone\b|\bnan\b", w)]
    assert bad == [], (name, bad[:6])
    assert len([f for f in p["figures"] if f["card"]]) <= 6          # (two a row at 1280: the checks line on the first screen)


@pytest.mark.parametrize("name", ALL)
def test_every_card_has_a_hover_line_of_twelve_words_and_an_i_and_a_reason_of_a_few(name):
    p = pres(name)
    for f in p["figures"]:
        assert f.get("hover") and len(f["hover"].split()) <= NM.HOVER_MAX, (name, f["id"], f.get("hover"))
        assert f.get("topic") and f["topic"] in HELP, (name, f["id"], f.get("topic"))
        reason = (f.get("said") or {}).get("reason") or ""
        assert len(reason.split()) <= PR.CARD_WORDS + 2, (name, f["id"], reason)


@pytest.mark.parametrize("name", ALL)
def test_presenting_a_run_changes_nothing_it_stored(name):
    r = rec(name)
    before = copy.deepcopy(r)
    pres(name, r)
    assert r == before


# -- no claim moves: the cards are the run's own readings ----------------------------------------------------------------

def _value(p: dict, fid: str, ch: str):
    f = next(f for f in p["figures"] if f["id"] == fid)
    c = f["per"].get(ch) or f["per"].get("LR")
    return c.get("value"), c


@pytest.mark.parametrize("name", ("an_noise", "an_noise_hum", "an_noise_c"))
def test_the_noise_card_is_the_run_s_own_reading_in_its_weighting_named_so(name):
    r = rec(name)
    p = pres(name, r)
    f = next(f for f in p["figures"] if f["id"] == "noise")
    w = PP.weight_words(r["results"])
    assert w in f["name"] and "RMS" in f["name"]
    for c in "LR":
        v, cell = _value(p, "noise", c)
        rms = r["results"]["channels"][c]["rms"]
        assert v == pytest.approx(rms) or ("LR" in f["per"] and cell["text"] == PR._m(rms, 1))    # (L and R one where alike)
    lines = next(t for t in p["tables"] if t["id"] == "lines")
    hl = r["results"]["channels"]["L"]["humLines"]
    assert len(lines["rows"]) == len(hl) and lines["head"][:2] == ["Line", "Frequency"]
    assert [row[2] for row in lines["rows"]] == [PP._db(x["dbv"], 1, unit="dBV") for x in hl]      # one line a row


def test_a_detector_s_reading_is_the_card_named_by_its_detector_the_rms_beside_it():
    r = rec("an_noise_qp")
    p = pres("an_noise_qp", r)
    f = next(f for f in p["figures"] if f["id"] == "noise")
    assert "ITU-R 468" in f["name"] and "quasi-peak" in f["name"]
    assert _value(p, "noise", "L")[0] == pytest.approx(r["results"]["channels"]["L"]["detected"])
    assert any(x["id"] == "rms" for x in p["figures"])


@pytest.mark.parametrize("name", ("an_noise_c", "an_noise_qp"))
def test_no_standing_against_the_analyzer_where_its_figures_have_no_such_weighting_or_detector(name):
    """D2: a dash and a reason of a few words, never a standing borrowed from another weighting: even where a
    comparison of another weighting is handed to it."""
    r = rec(name)
    borrowed = rec("an_noise")["own"]
    assert borrowed and r["own"] is None
    for own in (None, borrowed):
        p = PR.present("noise", dict(got_of(r), own=own))
        m = next(f for f in p["figures"] if f["id"] == "ownMargin")
        for c in m["per"].values():
            assert c["value"] is None and c["standing"] == "not judged" and c["why"].startswith("no analyzer figure for"), c
            assert len(c["why"].split()) <= 8
        n = next(f for f in p["figures"] if f["id"] == "noise")
        assert all(c["standing"] == "measured" for c in n["per"].values()), n["per"]
    assert ("C-weighted" if name == "an_noise_c" else "ITU-R 468") in m["per"][next(iter(m["per"]))]["why"]
    r = rec("an_noise")                                 # a detector alone with no such figure: said by its detector
    r["results"]["detector"] = "Average"
    m = next(f for f in PR.present("noise", got_of(r))["figures"] if f["id"] == "ownMargin")
    assert all(c["why"] == "no analyzer figure for average-responding" for c in m["per"].values())


def test_the_analyzer_s_margin_is_its_own_figure_signed_where_the_weighting_has_one():
    r = rec("an_noise")
    p = pres("an_noise", r)
    for c in "LR":
        v, cell = _value(p, "ownMargin", c)
        assert v == pytest.approx(r["own"]["channels"][c]["above"]) and cell["text"].startswith("+")


def test_an_imd_card_a_product_and_an_order_are_the_run_s_own():
    r = rec("an_imd_smpte")
    p = pres("an_imd_smpte", r)
    C = r["results"]["channels"]
    assert _value(p, "imd", "L")[0] == pytest.approx(C["L"]["imd"])
    assert _value(p, "d3", "L")[0] == pytest.approx(C["L"]["d3"])
    prod = next(t for t in p["tables"] if t["id"] == "products")
    assert len(prod["rows"]) == len(C["L"]["products"]) and prod["head"] == ["Order", "Product", "Frequency", "L", "R"]
    assert "f2 − 2 f1" in [row[1] for row in prod["rows"]]
    d2 = next(f for f in p["figures"] if f["id"] == "d2")
    assert all(c["standing"] == "below the noise" and c["bound"] == "<" and not c["alt"] for c in d2["per"].values())


@pytest.mark.parametrize("name", ("an_imd_smpte", "an_imd_ccif", "an_imd_din", "an_imd_multitone", "an_imd_npr", "an_imd_sweep",
                                  "an_imd_freq", "dc_imd"))
def test_one_card_per_method_run_and_its_rows(name):
    p = pres(name)
    std = rec(name)["results"].get("std")
    cards = [f for f in p["figures"] if f["card"]]
    if name == "dc_imd":
        ids = [f["id"] for f in cards]
        assert ids[:2] == ["diffFreq", "modDist"] and any(i.startswith("pairProducts:") for i in ids) and "multitoneResidue" in ids
        assert next(t for t in p["tables"] if t["id"] == "products")["head"][:4] == ["Pair", "Product", "Order", "Frequency"]
        return
    first = cards[0]["name"]
    assert (std in first) or (std == "Multitone" and "multitone" in first) or (std == "NPR" and "Noise power ratio" in first), first
    assert p["tables"] and all(t["rows"] for t in p["tables"])


def test_a_sweep_s_worst_and_best_name_their_step_and_mark_its_row():
    r = rec("an_imd_sweep")
    p = pres("an_imd_sweep", r)
    steps = next(t for t in p["tables"] if t["id"] == "steps")
    for fid in ("worst", "best"):
        f = next(f for f in p["figures"] if f["id"] == fid)
        assert len(f["rows"]) == 1
        row = steps["rows"][f["rows"][0]]
        c = next(iter(f["per"].values()))
        assert c["where"] == "at " + row[0] and row[1].startswith(c["text"]), (fid, c, row)


def test_readings_over_time_statistics_are_the_run_s_and_the_readings_are_rows():
    r = rec("an_trend")
    p = pres("an_trend", r)
    C = r["results"]["channels"]
    assert _value(p, "levelDrift", "L")[0] == pytest.approx(C["L"]["level"]["drift"])
    assert _value(p, "levelSpan", "L")[0] == pytest.approx(C["L"]["level"]["span"])
    t = next(t for t in p["tables"] if t["id"] == "readings")
    assert len(t["rows"]) == r["results"]["points"] and t["head"][0] == "Time"
    sd = next(f for f in p["figures"] if f["id"] == "level:sd")
    assert next(iter(sd["per"].values()))["unit"] == "dB"          # a spread of levels is so many dB, never dBV


def test_a_dac_figure_is_its_reading_and_its_mains_lines_are_rows():
    r = rec("dc_noise")
    p = pres("dc_noise", r)
    reads = {(x["key"], x.get("channel")): x for q in r["results"]["dac"]["results"] for x in q.get("readings") or []}
    assert _value(p, "idleNoise", "L")[0] == pytest.approx(reads[("idleNoise", "L")]["value"])
    lines = next(t for t in p["tables"] if t["id"] == "lines")
    n = len([k for k in reads if k[0].startswith("powerLine:") and k[1] == "L"])
    assert len(lines["rows"]) == n
    big = next(f for f in p["figures"] if f["id"] == "#largestLine")
    best = max(v["value"] for k, v in reads.items() if k[0].startswith("powerLine:") and k[1] == "L")
    assert big["per"]["L"]["value"] == pytest.approx(best) and big["per"]["L"]["where"].startswith("at ")
    m = next(f for f in p["figures"] if f["id"] == "#ownMargin")
    assert m["per"]["L"]["value"] == pytest.approx(reads[("idleNoise", "L")]["standing"]["marginDb"])


# -- the words true for every run that can show them ----------------------------------------------------------------------

def test_a_clean_analogue_run_with_no_checks_says_nothing_to_report_never_a_warning():
    for name in ("an_noise", "an_imd_ccif", "an_trend"):
        p = pres(name)
        assert not p["checks"] and p["line"]["head"] == "Nothing to report" and p["line"]["level"] == "ok", name
        assert p["notices"] == [] and p["flags"] == []


def test_a_run_stopped_half_way_says_where_it_stopped_from_its_record():
    r = rec("an_trend_stopped")
    p = pres("an_trend_stopped", r)
    assert p["line"]["head"] == "Stopped before its end"
    assert p["stopped"] == f"at {PP.clock(r['results']['duration'])} of {PP.clock(r['results']['asked'])}; the readings so far are saved"
    row = next(x for x in p["checkTable"]["run"] if x["name"] == "Ran to its end")
    assert row["do"] == "Run it again for the whole of it." and p["notices"] == []       # (the line says it: no notice)
    assert "stopped" not in str(row.get("whyWords") or "").lower()                      # (said once, by the line)
    # a clean run of the same page says no such thing
    assert pres("an_trend")["stopped"] is None


def test_the_low_tone_on_the_mains_is_a_notice_naming_the_control_only_where_the_control_cures_it():
    p = pres("an_imd_smpte")
    n = [x for x in p["notices"] if x["cause"] == "imd.low_on_mains"]
    assert len(n) == 1 and "SMPTE low tone to Away from mains" in n[0]["text"]
    # the same words from a pair the control does not reach: no action, so no notice, its row in the checks
    r = rec("an_imd_smpte")
    r["results"]["std"] = "DIN"
    r["results"]["checks"][0]["text"] = r["results"]["checks"][0]["text"].replace("SMPTE low tone: Off the mains plays 50 Hz instead",
                                                                                  "a low tone off the mains' multiples avoids it")
    p = pres("an_imd_smpte", r)
    assert not [x for x in p["notices"] if x["cause"] == "imd.low_on_mains"]
    assert any(x["name"] == "Products clear of the mains" for x in p["checkTable"]["run"])


def test_a_failed_stream_check_names_the_reading_whose_record_broke():
    p = pres("dx_trend")
    assert p["line"]["level"] == "bad" and p["flags"][0]["text"] == "A dropout at reading 11"
    t = next(t for t in p["tables"] if t["id"] == "readings")
    marked = [row[0] for row in t["rows"] if row[-1]]
    assert marked == ["11"] and t["rows"][10][-1] == "left out of the run's figures; a dropout in its record", t["rows"][10]
    assert t["rows"][10][1:4] == ["—", "—", "—"] and t["rows"][11][1] != "—"     # (the next reading keeps its own time)
    assert pres("dc_trend")["flags"] == []


def test_a_dropout_the_checks_could_not_see_is_never_said_to_be_found():
    """dx_noise and dx_imd each had a dropout in one file that no check could see (a tone too weak to time, a pair): the
    page says what the checks said, nothing more."""
    for name in ("dx_noise", "dx_imd"):
        p = pres(name)
        assert not any("dropout" in w.lower() and "no dropout" not in w.lower() for w in [n["text"] for n in p["notices"]] + [f["text"] for f in p["flags"]]), name


def test_one_channel_played_says_not_playing_on_the_other_never_a_figure():
    r = rec("an_imd_ccif")
    r["results"]["channelsPlayed"] = "L"
    p = pres("an_imd_ccif", r)
    for f in p["figures"]:
        assert "LR" not in f["per"] and f["per"]["R"]["value"] is None and f["per"]["R"]["why"] == "not playing", f["id"]
    t = next(t for t in p["tables"] if t["id"] == "products")
    assert all(row[4] == "—" for row in t["rows"])


def test_a_run_saved_by_an_earlier_version_presents_and_says_nothing_of_reasons_it_never_kept():
    r = rec("dc_noise")
    r["appVersion"] = "0.6.0"
    p = pres("dc_noise", r)
    assert p["kind"] == "tables" and p["figures"]
    r = rec("an_noise")
    r.pop("appVersion", None)
    r["results"]["checks"] = [{"level": "warn", "text": "Something an older version noticed, in its own words."}]
    p = pres("an_noise", r)
    row = p["checkTable"]["run"][0]
    assert row["name"] == NM.ANALOGUE_UNNAMED[1] and row.get("whyWords") == "Something an older version noticed, in its own words."


# -- the checks: named, hovered, explained, each from the code that makes it --------------------------------------------

# the opening words each producer writes, as app.engine, app.imd and app.trend write them (a sample of each form)
PRODUCED = {
    "noise": [("A line stands at 50.02 Hz and none near 60 Hz: the mains here reads 50 Hz", "mains.other"),
              ("The input clipped: choose a higher input range.", "run.clipped")],
    "imd": [("The low tone (60.1 Hz) sits on the mains frequency: the device's own ...", "imd.low_on_mains"),
            ("SMPTE's the third-order lower sideband (6879.7 Hz) lies on the 115th multiple of the 60 Hz mains: a hum or buzz line there reads as d3.",
             "imd.product_on_mains"),
            ("Orders 3 and 5 of the sidebands (120.0, 240.0 Hz from the high tone) lie on a multiple of the 60 Hz mains: x", "imd.sidebands_on_mains"),
            ("Lines stand at 50 Hz multiples (50, 150 Hz) and none at 60 Hz: the mains here reads 50 Hz", "mains.other"),
            ("The bins are 1.5 Hz wide at this FFT size and rate, and the tones must sit on bins", "imd.bins_coarse"),
            ("L and R: a hum line lies almost on a bin of its own, one where products land", "imd.hum_unread"),
            ("L: a hum line near 60 Hz couldn't be taken out (the mains further from 60 Hz than the fit searches)", "imd.hum_left"),
            ("L: TD+N isn't given at 3 steps, from −20.0 to −10.0 dBV (x): the worst", "imd.not_given"),
            ("L: the 1 kHz notch holds a hum line near 1020 Hz: its NPR is at least 40.0 dB", "npr.line_in_notch"),
            ("L: at 48 kHz on 65536 points the 250 Hz notch is 31 bins, every one within 8 of a 60 Hz multiple: hum there can't be told from distortion.",
             "npr.near_mains"),
            ("L: the notches hold hum on 50 Hz mains, not the 60 Hz the Mains setting gives", "npr.other_mains"),
            ("d3 is read from one product alone (1000 Hz): the other lies on a tone, so d3 leaves it out", "imd.product_shared"),
            ("d2 isn't read for this pair: it lies on a tone.", "imd.product_unread"),
            ("IN R: none of the signal played is on this input (is it connected?): its readings are left out.", "imd.unheard"),
            ("L: nothing came back on it, so L is not graded.", "imd.ungraded"),
            ("the input overloaded on its +42 dBV range at step 9", "imd.stopped"),
            ("THD+N 12 %, above the 10.0 dB stop, at step 7", "imd.stopped"),
            ("The sweep ends short of the target: the gain reads", "imd.short_of_target"),
            ("The input clipped: choose a higher input range.", "run.clipped")],
    "trend": [("The input clipped in 3 reading(s): choose a higher input range.", "run.clipped"),
              ("Stopped early, 0:12 into 1:00: the readings so far are kept.", "trend.stopped"),
              ("Stopped while it waited for the next reading: the readings so far are kept.", "trend.stopped")],
}


@pytest.mark.parametrize("meas", sorted(PRODUCED))
def test_each_check_these_producers_keep_without_an_id_is_read_as_the_check_it_is(meas):
    for text, cid in PRODUCED[meas]:
        got, reason = NM.unnamed_check(meas, {"level": "warn", "text": text})
        assert got == cid, (text, got)
        fam, name, hover = NM.ANALOGUE[got]
        assert name != NM.ANALOGUE_UNNAMED[1] and len(hover.split()) <= NM.HOVER_MAX
        assert reason in NM.REASONS and NM.info(fam) and NM.topic(fam) in HELP
    # never another page's, and never a check that carries an id of its own
    assert NM.unnamed_check("thd", {"text": PRODUCED[meas][0][0]}) == (None, None)
    assert NM.unnamed_check(meas, {"id": "band.reach", "text": PRODUCED[meas][0][0]}) == (None, None)


def test_the_producers_still_write_the_words_their_checks_are_read_by():
    """Each pattern's opening words stand in the code that writes them: a producer reworded is caught here."""
    src = {m: "".join((Path(__file__).resolve().parents[1] / "app" / f).read_text(encoding="utf-8") for f in files)
           for m, files in {"noise": ["engine.py"], "imd": ["imd.py", "engine.py"], "trend": ["trend.py"]}.items()}
    probes = {"noise": ["A line stands at", "The input clipped: choose a higher input range."],
              "imd": ["sits on {where}: the device's own supply ripple", "a hum or buzz line there reads as", "of the sidebands (",
                      "Lines stand at", "The bins are", "a hum line lies almost on a bin of its own", "couldn't be taken out",
                      "TD+N isn't given at", "notch holds a", "hum there can't be told from distortion",
                      "the notches hold hum on", "is read from {fr}", "isn't read for this pair", "none of the signal played is on this input",
                      "is not judged.", "the input overloaded on its", "dB stop, at step", "The sweep ends short of the target"],
              "trend": ["The input clipped in", "Stopped early, ", "Stopped while it waited for the next reading"]}
    for m, ps in probes.items():
        for p_ in ps:
            assert p_ in src[m], (m, p_)


@pytest.mark.parametrize("name", ALL)
def test_each_check_row_is_named_hovered_and_explained_with_a_reason_where_it_is_not_confirmed(name):
    p = pres(name)
    t = p["checkTable"]
    for r in t["run"] + t["tone"]:
        assert r["name"] and r["name"] != NM.UNKNOWN_CHECK, (name, r["name"])
        assert r["hover"] and len(r["hover"].split()) <= NM.HOVER_MAX, (name, r["name"])
        assert r["topic"] and r["topic"] in HELP, (name, r["name"])
        if r["label"] not in ("confirmed", "none"):
            assert r.get("cell") or r.get("whyWords"), (name, r["name"])


def test_the_noise_and_imd_checks_are_counted_once_each_by_their_worst_result():
    p = pres("an_imd_sweep")
    t = p["checkTable"]
    assert sum(t["counts"].values()) == len(t["run"]) + len(t["tone"])


# -- the window: the label the owner asked about -------------------------------------------------------------------------

def test_the_sweep_setting_once_called_points_then_steps_is_sweep_points_everywhere_its_id_and_values_kept():
    from app import settings as ST
    for g, k in (("tvf", "pts"), ("tvf", "count"), ("xtalk", "pts"), ("imd", "fPts"), ("maxout", "pts"), ("cmrr", "pts"),
                 ("zout", "pts"), ("fr", "ppo")):
        f = ST.SCHEMA[g][k]
        assert f.label == "Sweep points", (g, k, f.label)          # (0.23.0: the industry's name, docs/terminology.md)
    assert ST.SCHEMA["tvf"]["pts"].choices[:2] == ("ISO3", "ISO")
    panels = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "'Points'" not in panels and "'Sweep points'" in panels
    assert HELP["points"]["title"] == "Sweep points"


# -- D1: a saved run of these pages opens as measured, at once, its recording never analysed -------------------------------

@pytest.fixture
def saved(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved runs", {"dut": "none"})
    path = Path(c.session.path)
    pj = json.loads((path / "project.json").read_text(encoding="utf-8"))
    ids = {}
    (path / "runs").mkdir(exist_ok=True)
    for i, name in enumerate(ALL, start=1):
        r = copy.deepcopy(rec(name))
        rid = f"r{i:04d}"
        r["id"] = rid
        r.pop("own", None)
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": r["meas"], "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[name] = rid
    pj["runCount"] = len(ALL)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def _refuse(*a, **k):
    raise AssertionError("a recording was analysed on opening")


def test_opening_a_saved_run_of_these_pages_never_analyses_its_recording(saved, monkeypatch):
    """Each run opened as a person opens it, and its page asked for again, with every analysis refused: shown as
    measured, its stored results, its presentation this page's."""
    from app import engine as E
    c, ids = saved
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, _refuse)
    for name, rid in ids.items():
        c.error = None
        got = c.open_run(rid)
        assert c.error is None, (name, c.error)
        assert got["runId"] == rid and got["analysis"] == "as measured", name
        assert got["results"] == c.session.run_record(rid)["results"], name
        assert got["present"]["kind"] == "tables" and got["present"]["mode"]["analysis"] == "as measured", name
        again = c.results(got["measurement"])
        assert again["analysis"] == "as measured" and again["present"]["figures"], name


def test_the_test_that_refuses_analysis_would_catch_a_page_that_analyses(saved, monkeypatch):
    """The control: the same opening with Noise & hum taken off the pages built on their presentation (as it was before
    this version) works its recording out again, and the refusal is seen."""
    from app import engine as E
    c, ids = saved
    monkeypatch.setattr(PR, "PAGES", tuple(x for x in PR.PAGES if x != "noise"))
    seen = []
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: seen.append(1) or _refuse())
    monkeypatch.setattr(c.session, "raw", lambda r: object())
    try:
        c.open_run(ids["an_noise"])
    except AssertionError:
        pass
    assert seen, "the control saw no analysis"


def test_a_live_view_of_noise_carries_its_presentation(monkeypatch):
    """Noise & hum's live view is drawn with its cards and tables: the live result carries its presentation."""
    from app.controller import Controller
    r = rec("an_noise")["results"]

    class Lv:
        meas, seq, latest = "noise", 3, r
    c = Controller.__new__(Controller)
    import threading
    c.lock = threading.RLock()
    c.live, c.frozen = Lv(), None
    c.settings = {"limits": {"on": False}, "moreLimits": None, "noise": {"grade": "Level"}}
    c.session, c._no_project = None, {}                 # (no project: the noise limit's metric is the page's)
    got = Controller.live_latest(c, 0)
    assert got["present"]["measurement"] == "noise" and got["present"]["kind"] == "tables"
    assert r.get("present") is None                     # (the live result itself is left as it was)


# -- what the tiles of these pages said rightly, said by their cards (the tiles' own tests, carried over) ----------------

def _fig(p, fid):
    return next(f for f in p["figures"] if f["id"] == fid)


def _cell(f, ch):
    return f["per"].get(ch) or f["per"].get("LR") or next(iter(f["per"].values()))


def test_each_channel_s_frequency_in_its_own_unit_and_none_where_no_tone_played():
    r = rec("an_trend")
    R = r["results"]["channels"]["R"]
    R["hz"] = dict(r["results"]["channels"]["L"]["hz"], mean=997.413, span=0.5)
    f = _fig(pres("an_trend", r), "hz")
    # (in Hz, never kHz; the pair at the finer of its two places, app.figs: "997.413" beside "1000.488", its own value)
    assert _cell(f, "R")["text"] == "997.413 Hz" and _cell(f, "L")["text"] == "1000.488 Hz"
    r = rec("an_trend")
    r["results"]["channelsPlayed"] = "L"
    for k in ("hz", "thdn"):
        r["results"]["channels"]["R"][k] = None
    p = pres("an_trend", r)
    for fid in ("hz", "thdnMax", "thdnMin"):
        c = _fig(p, fid)["per"]["R"]
        assert c["value"] is None and c["why"] == "not playing", (fid, c)


def test_imd_orders_under_the_noise_each_their_own_bound_and_an_order_not_read_says_why():
    r = rec("an_imd_smpte")
    for ch in r["results"]["channels"].values():
        ch.update(d2=None, d3=None, orders={k: None for k in ("2", "3", "4", "5")},
                  orderBounds={"2": -121.0, "3": -124.0, "4": -125.0, "5": -126.0})
    p = pres("an_imd_smpte", r)
    assert _cell(_fig(p, "d2"), "L")["text"] == "<−121.0" and _cell(_fig(p, "d3"), "L")["text"] == "<−124.0"
    assert _cell(_fig(p, "higher"), "L")["text"] == "<−125"          # the largest bound of the higher orders, outward
    r = rec("an_imd_smpte")
    r["results"]["maxOrder"] = 2
    for ch in r["results"]["channels"].values():
        ch.update(d3=None, orders={"2": None, "3": None})
    assert _cell(_fig(pres("an_imd_smpte", r), "d3"), "L")["why"] == "not read: up to order 2 chosen"
    r = rec("an_imd_ccif")
    for ch in r["results"]["channels"].values():
        ch.update(d3=None, orders={"2": None, "3": None}, products=[p_ for p_ in ch["products"] if p_["order"] != 3])
    assert _cell(_fig(pres("an_imd_ccif", r), "d3"), "L")["why"] == "not read for this pair"
    r = rec("an_imd_smpte")
    r["results"]["channels"]["R"]["noSignal"] = True
    p = pres("an_imd_smpte", r)
    for fid in ("imd", "d2", "d3", "higher"):
        assert _fig(p, fid)["per"]["R"]["why"] == "no signal on this input", fid


def test_how_an_order_s_products_were_added_is_said_as_the_run_read_them():
    r = rec("an_imd_smpte")
    for ch in r["results"]["channels"].values():
        ch["summing"] = "am"
    d = dict(_fig(pres("an_imd_smpte", r), "imd")["detail"])
    assert d["Products added"] == "AM only, each pair as a demodulator reads it"


def test_the_worst_notch_to_the_decimals_its_bins_allow():
    r = rec("an_imd_npr")
    for ch in r["results"]["channels"].values():
        ch["npr"] = 87.46
        ch["notches"] = [dict(x, npr=v, bins=b, nprAtLeast=False) for x, v, b in zip(ch["notches"], (87.46, 95.0, 99.0), (20, 70, 300))]
    assert _cell(_fig(pres("an_imd_npr", r), "npr"), "L")["text"] == "87"
    for ch in r["results"]["channels"].values():
        ch["notches"][0]["bins"] = 300
    assert _cell(_fig(pres("an_imd_npr", r), "npr"), "L")["text"] == "87.5"


def test_a_sweep_s_worst_under_the_noise_is_its_bound_and_a_range_where_what_is_under_it_counts():
    r = rec("an_imd_sweep")
    for ch in r["results"]["channels"].values():
        ch.update(worst=None, worstMax=-60.04, unseenBound=None)
    c = _cell(_fig(pres("an_imd_sweep", r), "worst"), "L")
    assert c["text"] == "<−60.0" and c["bound"] == "<" and c["standing"] == "below the noise"
    for ch in r["results"]["channels"].values():
        ch.update(worst=-70.0, worstMax=-60.0)
    c = _cell(_fig(pres("an_imd_sweep", r), "worst"), "L")
    assert c["text"] == "−70.0 to −60.0" and c["standing"] == "between"
    for ch in r["results"]["channels"].values():
        ch.update(best=None, bestUnder=-80.04, bestAtMost=False)
    c = _cell(_fig(pres("an_imd_sweep", r), "best"), "L")
    assert c["text"] == "<−80.0" and c["why"] == "some products under the noise"


def test_a_multitone_reading_not_given_says_why_never_below_the_noise_and_its_crosstalk_bound_rounds_up():
    r = rec("an_imd_multitone")
    for ch in r["results"]["channels"].values():
        ch["imdNotGiven"] = "humOnTone"
    c = _cell(_fig(pres("an_imd_multitone", r), "imd"), "L")
    assert c["value"] is None and c["why"] == "not given: a hum line on or beside a tone's bin" and c["standing"] != "below the noise"
    r = rec("an_imd_multitone")
    r["results"]["crosstalk"]["LR"]["worst"] = {"db": -80.04, "hz": 12619.6, "bound": True}
    c = _fig(pres("an_imd_multitone", r), "xtalk")["per"]["L→R"]
    assert c["text"] == "<−80.0" and c["where"] == "a bound set at 12.6 kHz" and c["bound"] == "<"
    assert c["why"] == "no tone leaks more than this"


def test_hum_too_coarse_or_at_the_other_mains_says_so_never_no_hum():
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch.update(hum=None, humCoarse=True, biggestLine=None)
    p = pres("an_noise", r)
    assert _cell(_fig(p, "hum"), "L")["why"] == "not told apart from the noise: a larger FFT"
    assert _cell(_fig(p, "largestLine"), "L")["why"] == "bins too coarse: a larger FFT"
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch.update(hum=None, hiss=None, humShare=None, humKind=None, humLines=[], lines=[], biggestLine=None, humOther=50.6)
    p = pres("an_noise", r)
    for fid in ("hum", "largestLine", "hiss"):
        assert _cell(_fig(p, fid), "L")["why"] == "mains reads 50 Hz: set Mains frequency", fid
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch.update(biggestLine=None)
    c = _cell(_fig(pres("an_noise", r), "largestLine"), "L")
    assert c["value"] is None and c["why"] == "no mains line found" and not c.get("where")


def test_with_an_external_gain_the_noise_is_referred_to_the_device_and_every_other_level_said_at_the_analyzer():
    r = rec("an_noise")
    p = PR.present("noise", dict(got_of(r), extGain=20.0))
    n = _fig(p, "noise")
    v = r["results"]["channels"]["L"]["rms"]
    # (changed in the fix round: its companion is the same input-referred level in volts, as the tile had it, never the
    # analyzer's reading beside it; every other level card says it is the analyzer's inputs' on its face and in Detail)
    assert _cell(n, "L")["value"] == pytest.approx(v - 20.0) and _cell(n, "L")["alt"].endswith("V") and "analyzer" not in _cell(n, "L")["alt"]
    assert "DUT gain" in dict(n["detail"])["Read at"]
    for fid in ("hum", "a", "hiss", "largestLine"):
        assert any(d[0] == "Read at" and d[1].startswith("the analyzer's inputs") for d in _fig(p, fid)["detail"]), fid
    assert not any(d[0] == "Read at" for d in _fig(p, "density:1000")["detail"])
    p0 = pres("an_noise", r)
    assert _cell(_fig(p0, "noise"), "L")["value"] == pytest.approx(v) and not any(d[0] == "Read at" for d in _fig(p0, "hum")["detail"])


def test_a_figure_through_the_user_curve_names_it_and_the_density_is_no_finer_than_it_is_known():
    r = rec("an_noise")
    for wt, user, said in (("None", True, "Noise, through your curve (Mic), RMS"), ("A", True, "Noise, A-weighted + your curve (Mic), RMS"),
                           ("User", False, "Noise, through your curve (Mic), RMS"), ("A", False, "Noise, A-weighted, RMS")):
        r["results"].update(weighting=wt, weightingUser=user, weightingUserName="Mic" if user or wt == "User" else None)
        assert _fig(pres("an_noise", r), "noise")["name"] == said, (wt, user)
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch["density"] = {"at": {"100": 260.4, "1000": 141.7, "10000": 139.2}, "input": {"1000": None, "100": None, "10000": None},
                         "atHw": {"100": 150.0, "1000": 87.0, "10000": 9.0}, "inputHw": {"1000": None, "100": None, "10000": None}}
    p = pres("an_noise", r)
    assert _cell(_fig(p, "density:1000"), "L")["text"] == "140" and _cell(_fig(p, "density:10000"), "L")["text"] == "139"


def test_each_card_s_i_is_two_or_three_sentences_about_that_figure_and_the_guide_holds_it():
    for k, v in PP.card_topics().items():
        assert HELP.get(k) == v, k
        para = v["paras"][0]
        n = len(re.findall(r"[.!?](?:\s|$)", para))
        assert 1 <= n <= 3 and "tile" not in para.lower() and not re.search(r"\(\d+\.\d|\bK\d\b", para), (k, n, para)
    used = set()
    for name in ALL:
        for f in pres(name)["figures"]:
            used.add(f["topic"])
            first = HELP[f["topic"]]["paras"][0]
            assert "tile" not in first.lower() and len(re.findall(r"[.!?](?:\s|$)", first)) <= 3, (name, f["id"], f["topic"])
    # every topic written is one a figure of these fixtures, or of the pages only a DAC plays, opens (none written for
    # nothing)
    import test_present_dacpages as DP
    for name in DP.ALL:
        used |= {f["topic"] for f in DP.pres(name)["figures"]}
    # (Impulse & step response's, opened by a run of its own: tests/test_dac_response_run.py)
    own = {"card_ir_step", "card_ir_times", "card_ir_floor"}
    assert set(PP.CARD_TOPICS) - used - own <= {"card_imd_tones"}, set(PP.CARD_TOPICS) - used


def test_two_faults_are_two_notices_counted_and_named_by_their_fault_most_severe_first():
    r = rec("an_imd_ccif")
    r["results"]["checks"] = [{"level": "warn", "text": "L: the notches hold hum on 50 Hz mains, not the 60 Hz the Mains setting gives, and it isn't taken out."},
                              {"level": "bad", "text": "IN R: none of the signal played is on this input (is it connected?): its readings are left out."},
                              {"level": "bad", "text": "The input clipped: choose a higher input range."}]
    p = pres("an_imd_ccif", r)
    heads = [n["head"] for n in p["notices"]]
    assert heads[:2] == ["IN R heard none of the tones", "The input clipped"] or heads[:2] == ["The input clipped", "IN R heard none of the tones"], heads
    assert [n["level"] for n in p["notices"]] == ["bad", "bad", "warn"] and "Set Mains frequency to 50 Hz on Noise & hum" in p["notices"][2]["text"]
    assert p["line"]["head"] == "2 checks failed" and p["checkTable"]["failedCount"] == 2
    assert p["flags"][0]["level"] == "bad" and p["flags"][1]["level"] == "warn"
    # one fault: one notice, the line says one
    r["results"]["checks"] = r["results"]["checks"][2:]
    p = pres("an_imd_ccif", r)
    assert len(p["notices"]) == 1 and p["line"]["head"] == "1 check failed" and p["notices"][0]["text"].startswith("The input clipped. ")
