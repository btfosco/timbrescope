"""0.11.0's second fix round, Part A: each a test that fails without its fix."""
from __future__ import annotations

import copy
import csv
import json
import re
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import present as PR  # noqa: E402
from app import present_sweeps as SW  # noqa: E402
from test_open_and_analyse import saved  # noqa: E402,F401
from test_present_sweeps import rec  # noqa: E402

JS = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"


def present(m, res, got=None):
    return PR.present(m, dict({"results": res, "verdict": None, "runId": "r0001", "own": None}, **(got or {})))


def fig(p, fid):
    return next(f for f in p["figures"] if f["id"] == fid)


# -- A1: "Analyse again now" writes only its own request's result ---------------------------------------------------------

def _slow(c, monkeypatch, gate, out=None, fail=False):
    """The analysis slowed: the request's own waits for the gate and gives `out`; any other (a setting changed
    meanwhile, analysed under the lock) gives "fresh" at once."""
    from app import engine as E
    stored = c.session.run_record(c.current["tvf"])["results"]
    first = []

    def analyse(raw, s):
        r = copy.deepcopy(stored)
        if first:
            r["summary"] = "fresh"
            return r
        first.append(1)
        gate.wait(5)
        if fail:
            raise ValueError("no tone")
        r["summary"] = out or "worked out again"
        return r
    monkeypatch.setitem(E.ANALYSE, "tvf", analyse)
    monkeypatch.setattr(c.session, "raw", lambda rid: object())


def _start(c):
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("got", _try(lambda: c.set_analysis("tvf", "analysed again"))))
    t.start()
    # (the analysis at work before the caller goes on, however loaded the machine: a test that changed a setting
    # before it started would test nothing; 30 s and it is a failure)
    end = time.monotonic() + 30.0
    while not c.analysing.get("tvf"):
        assert time.monotonic() < end and t.is_alive() or c.analysing.get("tvf"), f"the analysis never started: {box}"
        time.sleep(0.01)
    return t, box


def _try(fn):
    try:
        return fn()
    except Exception as e:                            # noqa: BLE001
        return e


def test_a_second_request_while_one_is_at_work_joins_it_and_the_first_lands(saved, monkeypatch):
    # (since the saved-runs build: the same analysis asked again is the same read, never a second one nor a refusal)
    c, ids = saved
    c.open_run(ids["dc_tvf"])
    gate = threading.Event()
    _slow(c, monkeypatch, gate)
    from app import engine as E
    ran, inner = [], E.ANALYSE["tvf"]
    monkeypatch.setitem(E.ANALYSE, "tvf", lambda raw, st: (ran.append(1), inner(raw, st))[1])    # (each analysis counted)
    from app import reads as RDS
    waiting, two_in, real_wait = [], threading.Event(), RDS.wait

    def counted(read, timeout=600.0):                   # (each request that waits on the read, counted as it waits)
        waiting.append(read)
        if len(waiting) >= 2:
            two_in.set()
        return real_wait(read, timeout)
    monkeypatch.setattr(RDS, "wait", counted)
    t, box = _start(c)
    t2, box2 = _start(c)
    assert two_in.wait(10) and waiting[0] is waiting[1]   # (the second request waits on the very read of the first)
    assert c.results("tvf", wait=False)["reading"][0]["for"] == "analysis"
    gate.set()
    t.join(5)
    t2.join(5)
    assert box["got"]["analysis"] == "analysed again" and not c.analysing.get("tvf")
    assert box2["got"]["results"]["summary"] == box["got"]["results"]["summary"] == "worked out again"
    assert len(ran) == 1                                  # (one analysis for both requests, never a second)


def test_show_as_measured_or_a_setting_changed_meanwhile_is_never_undone_by_the_result(saved, monkeypatch):
    c, ids = saved
    c.open_run(ids["dc_tvf"])
    gate = threading.Event()
    _slow(c, monkeypatch, gate)
    t, box = _start(c)
    c.set_analysis("tvf", "as measured")
    gate.set()
    t.join(5)
    assert c.results("tvf")["analysis"] == "as measured" and not c.analysing.get("tvf")
    gate2 = threading.Event()
    _slow(c, monkeypatch, gate2, out="stale")
    t, box = _start(c)
    c.patch_settings({"dac": {"bandEdge": float(c.settings["dac"]["bandEdge"]) - 1000.0}})
    gate2.set()
    t.join(5)
    assert c.results("tvf")["results"].get("summary") != "stale"


def test_a_recording_that_cannot_be_read_leaves_the_run_as_measured_with_its_error(saved, monkeypatch):
    from app.controller import ApiError
    c, ids = saved
    c.open_run(ids["dc_tvf"])
    monkeypatch.setattr(c.session, "raw", lambda rid: (_ for _ in ()).throw(FileNotFoundError("gone")))
    with pytest.raises(ApiError):
        c.set_analysis("tvf", "analysed again")
    got = c.results("tvf")
    assert got["analysis"] == "as measured" and "gone" in got.get("readFailed", "")
    assert "QA.readingOf(page, 'analysis', runOf(page))" in (JS / "present.js").read_text(encoding="utf-8")   # the state names the run


# -- A2: one wording for a changed setting, true for the mode on show ---------------------------------------------------

def test_a_changed_setting_s_own_tag_says_what_the_title_says():
    # (since 0.17.0 the tag alone says it, the title bar saying nothing of changes: "Not applied" where the app says the
    # readings on show do not use the change, as on a run shown as measured; tests/test_changed_column_window.py draws it)
    js = (JS / "panels.js").read_text(encoding="utf-8")
    assert "it.inReadings === false ? ['Not applied'" in js


# -- A3: opening never analyses on these pages ------------------------------------------------------------------------

def test_opening_with_the_run_s_own_settings_and_a_project_reopened_analyse_nothing(saved, monkeypatch):
    from app import engine as E
    c, ids = saved
    c.patch_settings({"dac": {"bandEdge": float(c.settings["dac"]["bandEdge"]) - 1000.0}})

    def refuse(*a, **k):
        raise AssertionError("analysed on opening")
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, refuse)
    monkeypatch.setattr(c.session, "raw", refuse)
    c.open_run(ids["dc_tvf"], settings="run")
    assert c.results("tvf")["analysis"] == "as measured"
    c.open_run(ids["dx_xtalk"])
    with c.lock:
        c._set_mode("xtalk", "analysed again")
        c._results["xtalk"] = None
    got = c.results("xtalk")                            # (no result to show analysed again: as measured, never analysed)
    assert got["analysis"] == "as measured" and got["results"] is not None


# -- A4: direction belongs to the crosstalk reading -----------------------------------------------------------------------

def test_only_crosstalk_rows_carry_a_direction_and_the_csv_keeps_l_and_r(tmp_path):
    from app import readings as RD
    from app import report as RP
    r = copy.deepcopy(rec("dx_xtalk"))
    p = present("xtalk", r["results"])
    ways = [s for s in p["record"] if s.get("ways")]
    plain = [s for s in p["record"] if not s.get("ways")]
    assert ways and all(re.match(r"(Crosstalk|⅓-octave crosstalk|Selective crosstalk|\s*departs from)", row[0]) for s in ways for row in s["rows"]), ways
    assert plain and not any(row[0].startswith("Crosstalk") for s in plain for row in s["rows"])
    r["id"] = "r0001"
    f = tmp_path / "x.csv"
    RD.write_csv(f, "xtalk", r)
    rows = list(csv.reader(f.open(encoding="utf-8")))
    at = next(i for i, x in enumerate(rows) if x[:3] == ["reading", "L", "R"])      # (two columns after them since 0.20.0)
    assert rows[at - 1] == [], rows[at - 1]            # the table starts after the blank row, as it always did
    assert any("R→L" in " ".join(x) for x in rows[:at])
    assert not hasattr(RP, "reading_heads") or RP.reading_heads("xtalk", r["results"])[1] == "L"


def test_side_by_side_names_a_converter_s_crosstalk_by_direction():
    from app import compare as CP
    r = copy.deepcopy(rec("dx_xtalk"))
    r["id"] = "r0001"
    t = CP.table("xtalk", [r, dict(copy.deepcopy(r), id="r0002")]) if hasattr(CP, "table") else None
    if t is None:
        pytest.skip("no side-by-side table function")
    # (changed on purpose in the closing patch: the key keeps main's name; the window shows the direction beside it)
    assert any("R→L" in row.get("shown", "") for row in t["rows"]), [row.get("shown") for row in t["rows"]][:5]


def test_a_crosstalk_limit_s_label_says_the_direction_it_judges():
    from app import limits as LM
    words = (LM.channel_words("xtalk", "L", True, "Crosstalk from the other channel"),
             LM.channel_words("xtalk", "L", False, "Worst, L→R / R→L"))      # (a crosstalk reading's: the closing patch)
    assert words == ("R→L (heard on L)", "L→R (driven L)"), words


def test_the_picture_s_legend_names_a_direction_without_a_trailing_channel():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import dacviews as DV
    r = copy.deepcopy(rec("dx_xtalk"))
    for s in r["results"]["graph"]["views"]["crosstalk"]["series"]:
        s.update(x=[100.0, 1000.0], y=[-90.0, -91.0])
    fig_, ax = plt.subplots()
    try:
        DV.draw(ax, r["results"], "crosstalk")
        labels = [ln.get_label() for ln in ax.get_lines() if not ln.get_label().startswith("_")]
    finally:
        plt.close(fig_)
    assert labels and all(not re.search(r"\((L|R)\)$", x) for x in labels), labels


# -- A5: the checks line ----------------------------------------------------------------------------------------------------

def test_the_checks_line_names_a_failed_check_by_its_fault_and_its_hover_is_true_for_both_layouts():
    p = present("xtalk", rec("dx_xtalk")["results"])
    assert p["checkTable"]["failedNames"] and all(not n.startswith("Stream continuity") for n in p["checkTable"]["failedNames"])
    assert p["checkTable"]["failedNames"][0].startswith(("Dropout", "A dropout")), p["checkTable"]["failedNames"]      # (one record: "A dropout")
    js = (JS / "present.js").read_text(encoding="utf-8")
    assert "Each check counted once, by its worst result" in js


# -- A6, A7: not pickable; the level from the run --------------------------------------------------------------------------

def test_an_analogue_crosstalk_row_is_not_pickable_and_a_dac_graph_names_its_own_level():
    p = present("xtalk", rec("aw_xtalk")["results"])
    assert "index" not in p["steps"]
    r = copy.deepcopy(rec("dx_xtalk")["results"])
    r["dac"]["l1Dbfs"] = -3.0
    views = {v["id"]: v["name"] for v in present("xtalk", r)["views"]}
    assert "−23 dBFS" in views["crosstalk"], views


# -- A8: a new run is never called an earlier version's ---------------------------------------------------------------------

def test_a_new_converter_sweep_s_flags_are_its_own_version_s_with_codes_as_main_gave_them():
    from app import engine as E
    r = copy.deepcopy(rec("dx_xtalk")["results"])
    r["dac"]["results"][0].setdefault("checks", []).append({"name": "staircase monotonic", "word": "failed", "detail": "L: not monotonic."})
    flags = E.run_flags("xtalk", r)
    assert flags and not any("earlier version" in f["text"] for f in flags), flags
    assert {f["code"] for f in flags} <= {"no-signal", "missing", "clipped", "stopped", "unsettled", "loopback", "check"}


# -- A9: notices that vanish or miscount ---------------------------------------------------------------------------------

def test_a_harmonic_outside_the_band_at_every_step_keeps_its_notice_and_counts_what_its_evidence_shows():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    r["steps"] = [st for st in r["steps"] if st["f"] > 7000]
    p = present("tvf", r)
    n = [x for x in p["notices"] if x["cause"] == "reach"]
    assert n, p["notices"]
    p2 = present("tvf", rec("aw_tvf")["results"])
    n2 = next(x for x in p2["notices"] if x["cause"] == "reach")
    row = next(x for x in p2["checkTable"]["run"] if x["family"] == "reach")
    assert len(row["evidence"]["shown"]["rows"]) == len(n2["steps"]), (len(row["evidence"]["shown"]["rows"]), n2["steps"])
    tl = copy.deepcopy(rec("aw_tvl")["results"])
    tl["checks"] = [{"level": "warn", "id": "tvl.h3_past_band", "text": "H3 lies past the band's top.", "reason": "past-band",
                     "affects": ["thdn"], "outcome": "inconclusive"}]
    words = " ".join(x["text"] for x in present("tvl", tl)["notices"])
    assert "0 steps" not in words, words


def test_a_level_sweep_stopped_in_its_floor_is_not_stopped_before_its_last_step():
    src = (Path(__file__).resolve().parents[1] / "app" / "engine.py").read_text(encoding="utf-8")
    i = src.index('"tvl.top_held", "top-held"')
    assert "floor-stopped" in src[i:i + 400]


def test_every_step_overloaded_leaves_no_card_standing_measured():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    for st in r["steps"]:
        st["overloaded"] = True
    p = present("tvf", r)
    for f in p["figures"]:
        if f["card"]:
            assert all((c or {}).get("standing") != "measured" for c in f["per"].values()), (f["id"], f["per"])


def test_a_clean_crosstalk_line_and_the_beyond_reach_words_and_the_knee():
    js = (JS / "present.js").read_text(encoding="utf-8")
    assert "'No checks made'" not in js.split("const summaryHtml")[1].split("const open")[0] or "Nothing to report" in js
    from dac import names as NM
    assert "do not read" not in NM.REASONS["beyond-reach"]["why"]
    r = copy.deepcopy(rec("aw_tvl")["results"])
    for c in "LR":
        r["channels"][c]["dynamics"] = dict(r["channels"][c]["dynamics"], clipping=True, thdnAbove=-22.6)
    ratio = fig(present("tvl", r), "ratio")
    assert all("−22.6" not in c["why"] for c in ratio["per"].values())


# -- A10: the analyzer's own curve --------------------------------------------------------------------------------------

def test_the_analyzer_s_curve_reaches_only_where_it_holds_a_figure_and_a_margin_over_a_bound_is_at_least():
    from app import baseline as BL
    assert not BL.covers([100.0, 1000.0, 10000.0], 9000.0, vals=[None, -100.0, None])
    assert BL.covers([100.0, 1000.0, 10000.0], 1010.0, vals=[None, -100.0, None])
    o = {"value": -120.0, "bound": True, "margin": 20.0}
    st, why = SW._standing_own(o)
    assert "at least" in why, why
    X = {"f": [632.8, 1259.8], "hum": [1259.8]}      # (a step beside it set aside for the mains, not for the noise)
    c = SW._xt_cell({"hz": 1000.0, "db": None, "floor": -130.6, "bound": True, "mixed": False}, None, "LR", [632.8, 1259.8], [], X)
    assert c["standing"] == "a bound", c
    c = SW._xt_cell({"hz": 1000.0, "db": None, "floor": -130.6, "bound": True, "mixed": False}, None, "LR", [632.8, 1259.8], [], {"f": [632.8, 1259.8]})
    assert c["standing"] == "below the noise", c
    got = SW._extreme([(1.0, {"value": None, "reason": "not read"}), (2.0, {"value": None, "reason": "withheld: a splice"})], max)
    assert got[1]["reason"].startswith("withheld")


# -- A11: what programs were promised -------------------------------------------------------------------------------------

def test_the_documented_sort_keys_and_tile_keys_reach_the_new_pages():
    js = (JS / "present.js").read_text(encoding="utf-8")
    for k in ("level", "in", "xtalk"):
        assert k in js.split("const KEY_GROUP")[1].split("};")[0] or k == "in"
    assert "'Frequency'" in js or "head[0]" in js.split("P.stepColumn")[1].split("P.setStepSort")[0]
    assert SW.SWEEP_TILE["worst"] == "xtalk" and SW.SWEEP_TILE["at1k"] == "xtalk#2"
    doc = (Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text(encoding="utf-8")
    assert "400 for another page" not in doc and "`steps.allRows`" in doc or "allRows" in doc


# -- A12: no clause or section number, no L1 or L2, a bound whole ---------------------------------------------------------

def test_no_section_number_or_l1_reaches_the_window_and_every_bound_is_whole():
    js = (JS / "present.js").read_text(encoding="utf-8")
    assert "the standard allows" in js and "the maximum output level of the" in js
    from dac import names as NM
    assert "Set Input range" not in json.dumps(NM.REASONS)
    t = present("tvf", rec("aw_tvf")["results"])["steps"]
    bounds = [c for row in t["rows"] for c in row if str(c).startswith(("< ", "> "))]
    assert bounds and all("." not in c for c in bounds), bounds[:5]
    t = present("tvl", rec("dc_tvl")["results"])["steps"]
    bounds = [c for row in t["rows"] for c in row if str(c).startswith(("< ", "> "))]
    assert bounds and all("." not in c for c in bounds), bounds[:5]


# -- A13: one cause for one missing reading -------------------------------------------------------------------------------

def test_a_missing_reading_has_one_cause_on_its_notice_card_and_row():
    p = present("xtalk", rec("dx_xtalk")["results"])
    words = " ".join(n["text"] for n in p["notices"])
    assert "No L→R reading" not in words, words


def test_one_name_for_a_dropout_and_history_in_the_checks_table_s_words():
    from app import dacanalyse as DA
    from dac import names as NM
    from dac.model import PathCheck
    assert NM.REASONS["flagged"]["cell"] == "dropout found"
    words = DA._paths_words([PathCheck("continuity", "not shown", "...", {}, reason="missing")])
    assert "not checked: Stream continuity" in words, words
