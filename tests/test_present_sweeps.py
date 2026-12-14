"""The three stepped sweeps drawn from their run's presentation (app/present_sweeps.py), from either source: their cards,
their notices one a cause, their checks named, their steps one table; every count counted from the run's figures, and
every sentence true of each run that can show it (a clean run, two faults, one channel, a run stopped half way, a run
saved by an earlier version, a DAC and an analogue device). Nothing the run stored is changed, and a saved run opens as
measured, its recording never analysed again."""
from __future__ import annotations

import copy
import gzip
import json
import re
from pathlib import Path

import pytest

from app import present as PR
from app import present_sweeps as SW
from dac import names as NM

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
NEW = ("ac_tvf", "ac_tvl", "ac_xtalk", "aw_tvf", "aw_tvl", "aw_xtalk", "dc_tvf", "dc_tvl", "dc_xtalk", "dx_xtalk")
OLD = ("old_tvf", "old_tvl", "old_xtalk", "olddac_xtalk")
ALL = NEW + OLD


def rec(name: str) -> dict:
    with gzip.open(HERE / f"sweep_{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def got_of(r: dict) -> dict:
    return {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001", "created": r.get("created"),
            "own": r.get("own"), "appVersion": r.get("appVersion")}


def pres(name: str, r: dict = None) -> dict:
    r = r or rec(name)
    return PR.present(r["meas"], got_of(r))


def _words(p: dict):
    """What the page prints of the presentation: its notices, flags, cards' reasons, checks' words, every step."""
    out = [n["text"] for n in p["notices"]] + [n["head"] for n in p["notices"]] + [f["text"] for f in p["flags"]]
    out += [p["line"]["head"], p["line"]["text"]]
    for f in p["figures"]:
        out += [f["name"], (f.get("said") or {}).get("reason") or ""] + [str((c or {}).get("why") or "") for c in f["per"].values()]
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        out += [r["name"], r.get("cell") or "", r.get("whyWords") or "", r.get("do") or "", r.get("hover") or ""]
    out += [c for row in (p.get("steps") or {}).get("rows") or [] for c in row]
    return [w for w in out if w]


@pytest.mark.parametrize("name", ALL)
def test_each_sweep_presents_in_the_fixed_words_with_no_code_clause_or_file(name):
    p = pres(name)
    assert p["kind"] == "sweep" and p["measurement"] == rec(name)["meas"]
    for f in p["figures"]:
        for c in f["per"].values():
            assert c.get("standing") in PR.STANDINGS + (None,), (f["id"], c)
    bad = [w for w in _words(p) if re.search(r"\b[KX]\d{1,2}\b|\bAES17(?:-\d{4})? \d+\.\d|\(\d+\.\d+(?:\.\d+)?\)|\.wav\b|\bf:\d|\bxt:\d|\blvl:-?\d", w)]
    assert not bad, bad[:5]


@pytest.mark.parametrize("name", ALL)
def test_at_most_eight_cards_each_named_and_a_count_never_carries_a_standing(name):
    p = pres(name)
    cards = [f for f in p["figures"] if f["card"]]
    assert 1 <= len(cards) <= 8
    for f in p["figures"]:                         # its name's hover line, twelve words at most, and its (i)'s topic
        assert f["hover"] and len(f["hover"].split()) <= NM.HOVER_MAX and f["topic"], (f["id"], f["hover"])
    for f in p["figures"]:
        if f.get("count"):
            assert not f["card"] and all(c.get("standing") is None for c in f["per"].values())


def test_the_presentation_changes_nothing_the_run_stored():
    for name in ALL:
        r = rec(name)
        kept = copy.deepcopy(r)
        pres(name, r)
        assert r == kept, name


# -- B. notices: one a cause, counted from the figures ------------------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_a_notice_is_one_cause_one_or_two_lines_most_severe_first(name):
    p = pres(name)
    ns = p["notices"]
    assert len({n["cause"] for n in ns}) == len(ns)
    assert all(len(n["text"]) <= PR.NOTICE_MAX for n in ns)
    order = [n["level"] for n in ns]
    assert order == sorted(order, key=lambda x: 0 if x == "bad" else 1)
    for n in ns:                                   # never a list of steps in prose: a count, and its ends
        assert len(re.findall(r"\d+(?:\.\d+)? k?Hz", n["text"])) <= 3, n["text"]


def test_a_clean_run_has_no_notice_and_its_line_says_so():
    for name in ("ac_tvf", "ac_tvl", "ac_xtalk"):
        p = pres(name)
        assert p["notices"] == [] and p["flags"] == [], (name, p["notices"])
        assert p["line"]["level"] == "ok" and "failed" not in p["line"]["text"], (name, p["line"])


def test_the_harmonics_notice_counts_the_steps_its_checks_name_and_names_its_one_action():
    """(Changed on purpose in the fix round: the notice counts every step whose row says a harmonic THD+N counts lies
    outside the band, H3 as well as H2: the 8 kHz step, H3 out of reach, is one of them.)"""
    p = pres("aw_tvf")
    n = next(x for x in p["notices"] if x["cause"] == "reach")
    at = sorted({i for k in p["checks"] if k["family"] == "reach" for i in k["atRows"]})
    marked = [i for i, fl in enumerate(p["steps"]["flags"]) if any(re.match(r"H\d (outside the band|out of reach)", x) for x in fl)]
    assert set(at) <= set(n["steps"]) and n["steps"] == sorted(set(at) | set(marked))
    assert any(p["steps"]["said"][i] == "8 kHz" for i in n["steps"]), [p["steps"]["said"][i] for i in n["steps"]]
    assert f"{len(n['steps'])} step" in n["text"] and "Analyzer sample rate" in n["text"] and "Measurement bandwidth" in n["text"]
    # the steps themselves are the rows of the check's evidence, never prose
    r = next(x for x in p["checkTable"]["run"] if x["family"] == "reach")
    assert len(r["evidence"]["shown"]["rows"]) == len(at)


def test_a_note_that_changes_nothing_to_act_on_is_a_row_not_a_notice():
    p = pres("aw_tvf")
    assert not any(n["cause"] in ("mains", "sweep.on_mains", "sweep.harmonics_on_mains") for n in p["notices"])
    rows = {r["family"]: r for r in p["checkTable"]["run"]}
    assert "mains" in rows


def test_a_failed_check_comes_first_names_the_step_and_its_first_action():
    p = pres("dx_xtalk")
    assert p["notices"][0]["level"] == "bad" and p["flags"][0]["level"] == "bad"
    assert "997 Hz" in p["notices"][0]["head"] and "Measure again" in p["notices"][0]["text"]
    assert p["line"]["head"] == "1 check failed"


def test_two_failures_make_two_notices_and_the_line_counts_both():
    r = rec("aw_xtalk")
    res = r["results"]
    res["checks"] = res["checks"] + [{"level": "bad", "id": "xtalk.clipped", "outcome": "failed", "reason": "clipped", "affects": ["*"],
                                      "text": "The input clipped: choose a higher input range."},
                                     {"level": "bad", "id": "xtalk.unheard", "outcome": "failed", "reason": "unheard", "affects": ["worst:L→R"],
                                      "at": [res["directions"]["LR"]["f"][0]], "text": "IN L heard no tone when OUT L played."}]
    p = pres("aw_xtalk", r)
    bad = [n for n in p["notices"] if n["level"] == "bad"]
    assert len(bad) == 2 and p["line"]["head"] == "2 checks failed"
    assert any("20.5 Hz" in n["head"] for n in bad), [n["head"] for n in bad]          # the unheard one names its step


# -- the checks: named, explained, a reason for each that is not confirmed ------------------------------------------------

@pytest.mark.parametrize("name", NEW)
def test_every_check_of_a_run_this_version_made_has_its_name_hover_i_and_a_reason(name):
    p = pres(name)
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        assert r["name"] != NM.ANALOGUE_UNNAMED[1] and r["name"] != NM.UNKNOWN_CHECK, (name, r["name"])
        assert r["hover"] and len(r["hover"].split()) <= NM.HOVER_MAX, r["name"]
        assert r["topic"] and NM.info(r["family"]) or r["family"] in NM.FAMILIES, r["name"]
        if r["label"] not in ("confirmed", "none"):
            assert r["label"] != "unrecorded", (name, r["name"])


def test_every_sweep_check_the_producers_make_is_in_the_registry():
    import app.engine as E
    import app.outside as O
    import app.xtalk as X
    src = "".join(Path(m.__file__).read_text(encoding="utf-8") for m in (E, O, X))
    ids = set(re.findall(r'ck\("(?:ok|warn|bad)"(?: if [^,]+ else "(?:ok|warn|bad)")?, f?"([a-z]+\.[a-z0-9_{}]+)"', src))
    ids = {i.replace("{k}", "2") for i in ids} | {i.replace("{k}", "3") for i in ids}
    ids = {i for i in ids if "{" not in i}
    assert len(ids) > 30
    missing = sorted(i for i in ids if i not in NM.ANALOGUE)
    assert not missing, missing
    # every reason code a call passes (each call read to its closing parenthesis, a code chosen in it too)
    reasons = set()
    for m in re.finditer(r"\bck\(", src):
        seg, depth, i = src[m.end(): m.end() + 900], 1, 0
        while i < len(seg) and depth:
            depth += {"(": 1, ")": -1}.get(seg[i], 0)
            i += 1
        reasons |= set(re.findall(r'"([a-z]+(?:-[a-z0-9]+)+)"', seg[:i]))
    assert len(reasons) > 30 and {"beyond-reach", "past-band", "too-few-bins", "range-changed", "points-left-out", "floor-stopped"} <= reasons
    assert sorted(r for r in reasons if r not in NM.REASONS) == []


def test_a_run_saved_by_an_earlier_version_keeps_each_note_its_own_row_in_its_own_words():
    p = pres("old_tvf")
    notes = [r for r in p["checkTable"]["run"] if r["family"] == NM.ANALOGUE_UNNAMED[0]]
    kept = rec("old_tvf")["results"]["checks"]
    assert len(notes) == len(kept)                                   # one row a note, never merged by their shared name
    shown = " ".join(str(r["evidence"].get("words") or "") + " " + str(r["evidence"].get("stored") or "") for r in notes)
    assert all(str(c.get("text") or "")[:40] in shown for c in kept), shown[:300]      # each note's own stored words
    if any(c.get("level") == "warn" for c in kept):
        assert p["line"]["head"] != "Measured cleanly"


# -- the cards -------------------------------------------------------------------------------------------------------------

def test_best_thd_n_is_quoted_only_at_a_step_whose_second_and_third_harmonics_lie_in_the_band():
    for name in ("aw_tvf", "ac_tvf", "old_tvf"):
        r = rec(name)
        p = pres(name, r)
        best = next(f for f in p["figures"] if f["id"] == "bestThdn")
        steps = r["results"]["steps"]
        lo, hi = r["results"]["band"]
        for i in best["rows"]:                       # (worked out here: H3 and a Hann lobe and a bin below the top, H2 above the bottom)
            st = steps[i]
            w = 3 * r["results"]["fs"] / float(st.get("fft") or 32768)
            assert 3 * st["f"] + w <= hi and 2 * st["f"] >= lo, (name, st["f"])
        for c, x in best["per"].items():
            if x.get("value") is not None:
                chans = "LR" if c == "LR" else c
                assert any(abs(steps[i][ch]["thdn"] - x["value"]) < 1e-9 for i in best["rows"] for ch in chans)
    # the run's own best over every step (its harmonics above the band there) is kept, in every reading, said so
    p = pres("aw_tvf")
    every = next(f for f in p["figures"] if f["id"] == "bestThdnAll")
    assert not every["card"] and "outside the band" in PR._one_why(every)


def test_a_card_s_figure_is_the_stored_reading_of_the_step_it_names():
    for name in ("aw_tvf", "ac_tvf"):
        r = rec(name)
        p = pres(name, r)
        C = r["results"]["channels"]
        w = next(f for f in p["figures"] if f["id"] == "worstThdn")
        for c in "LR":
            cell = w["per"].get(c) or w["per"].get("LR")
            assert cell["value"] == C[c]["worstThdn"]


def test_one_channel_played_says_not_playing_on_the_other():
    r = rec("ac_tvf")
    r["results"]["channelsPlayed"] = "L"
    p = pres("ac_tvf", r)
    w = next(f for f in p["figures"] if f["id"] == "worstThdn")
    assert w["per"]["R"]["why"] == "not playing" and w["per"]["L"]["value"] is not None


def test_a_run_stopped_half_way_says_so_in_its_line():
    r = rec("ac_tvl")
    r["results"]["stopped"] = "Stopped by the person at step 9"
    p = pres("ac_tvl", r)
    assert p["line"]["head"] == "Stopped before its end"


# -- crosstalk: the analyzer's own loopback curve, a bound kept -----------------------------------------------------------

def test_crosstalk_below_the_analyzer_s_own_is_limited_by_it_and_said_so_once():
    p = pres("aw_xtalk")
    w = next(f for f in p["figures"] if f["id"] == "worst")
    assert w["standing"] == "limited by the analyzer" and w["said"]["words"] == "limited by the analyzer's own crosstalk"
    n = [x for x in p["notices"] if x["cause"] == "own"]
    # (changed on purpose: "not clear of" it, never a figure read as a pass; the figure in its Steps button's hover)
    assert len(n) == 1 and n[0]["text"].startswith("Not clear of the analyzer's own crosstalk") and n[0]["action"] == "steps"
    assert "under 9.5 dB (three times) is not clear of it" in (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "Margin over loopback" in p["steps"]["head"]


def test_a_bound_keeps_its_bound_and_gets_no_standing_from_the_analyzer_s_own():
    """(Changed on purpose in the fix round: a point's standing is the baseline's margin at its step, never one worked out
    again here; a bound an uncounted step could hold stands "a bound", as its reason says.)"""
    def own(above, bound=False):
        return {"directions": {"LR": {"own": [-90.0], "ownBound": [bound], "above": [above]}}}
    c = SW._xt_cell({"hz": 1000.0, "db": -100.0, "bound": True}, own(-10.0), "LR", [1000.0], [])
    assert c["bound"] == "<" and c["standing"] == "a bound" and c["text"].startswith("<")
    assert "analyzer's own here" in c["why"]
    counted = SW._xt_cell({"hz": 1000.0, "db": -85.0, "dp": 1}, own(5.0), "LR", [1000.0], [])
    assert counted["standing"] == "limited by the analyzer"
    clear = SW._xt_cell({"hz": 1000.0, "db": -70.0, "dp": 1}, own(20.0), "LR", [1000.0], [])
    assert clear["standing"] == "measured" and clear["why"].startswith("20.0 dB above")
    unknown = SW._xt_cell({"hz": 1000.0, "db": -85.0, "dp": 1}, own(5.0, True), "LR", [1000.0], [])
    assert unknown["standing"] == "not judged"


def test_a_dac_crosstalk_reading_is_the_heard_channel_s_and_its_direction_is_never_reversed():
    r = rec("dc_xtalk")
    p = pres("dc_xtalk", r)
    w = next(f for f in p["figures"] if f["id"] == "worst")
    kept = {x["channel"]: x["value"] for res in r["results"]["dac"]["results"] for x in res.get("readings") or [] if x.get("key") == "crosstalk"}
    assert w["per"]["L→R"]["value"] == kept["R"] and w["per"]["R→L"]["value"] == kept["L"]
    assert p["steps"]["head"][1:3] == ["L→R", "R→L"]


# -- every step: one table -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_every_step_is_a_row_with_one_number_of_decimals_a_column_and_its_unit(name):
    p = pres(name)
    t = p["steps"]
    assert t["rows"] and all(len(r) == len(t["head"]) for r in t["rows"])
    assert sum(g[1] for g in t["top"]) == len(t["head"])
    for i in t["numeric"]:
        # (one number of decimals to a column's readings; a bound, "<", is whole dB rounded outward)
        cells = [r[i] for r in t["rows"] if re.search(r"\d", r[i]) and not r[i].lstrip().startswith(("<", ">"))]
        dps = {len(m.group(1)) if m.group(1) else 0 for c in cells for m in [re.search(r"\d(?:\.(\d+))?\s*(?:[^\d.]|$)", c)] if m}
        assert len(dps) <= 1, (name, t["head"][i], dps, cells[:4])
        assert all(re.search(r"(dB|dBV|Hz|°|W|V)\b|°$", c) for c in cells), (name, t["head"][i], cells[:3])
    n = len(rec(name)["results"].get("missing") or [])
    assert sum(1 for fl in t["flags"] if "left out" in fl) == n


def test_a_dac_sweep_read_at_two_levels_offers_them_on_one_view_and_defaults_to_the_highest():
    p = pres("dc_tvf")
    assert [s["name"] for s in p["stimuli"]] == ["−1 dBFS", "−20 dBFS"] and p["stimuli"][0]["default"]
    v = {x["id"]: x for x in p["views"]}
    assert v["thdn-frequency"]["stimuli"] == ["-1", "-20"] and v["response"]["stimuli"] is None
    assert p["stimWord"] == "Level"


def test_a_dac_sweep_s_checks_made_step_by_step_are_named_by_their_step():
    p = pres("dc_tvf")
    cols = p["checkTable"]["columns"]
    assert cols and all(re.search(r"Hz, −\d+ dBFS$", c["name"]) for c in cols), cols[:3]


# -- D1: opening a saved run: tests/test_open_and_analyse.py (through open_run, on every kind of page)
