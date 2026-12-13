"""A sweep's checks as its page says them (0.11.0's fix round, item 6): a clean run never warned of checks not made; a
warning that names a direction, or no figure at all, never dropped into "Measured cleanly"; a failed check's notice
states the fault, never the check's name; a sweep whose every step overloaded the input says so; a stop during the
noise floor, after every step, never called a stop before the last step."""
from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import engine as E  # noqa: E402
from app import present as PR  # noqa: E402
from test_present_sweeps import rec  # noqa: E402


def present(m, res, own=None):
    return PR.present(m, {"results": res, "verdict": None, "runId": "r0001", "own": own})


def test_a_clean_analogue_sweep_is_never_warned_of_checks_not_made():
    for name in ("aw_tvf", "aw_tvl", "aw_xtalk"):
        r = copy.deepcopy(rec(name)["results"])
        r["checks"] = []
        p = present(r.get("meas") or name.split("_")[1], r)
        line = p["line"]
        assert "No checks made" not in line["head"] and "nothing was checked" not in line.get("text", ""), (name, line)
        if not p["notices"]:
            assert line["level"] == "ok", (name, line)


def _xt(checks):
    r = copy.deepcopy(rec("aw_xtalk")["results"])
    r["checks"] = checks
    return r


def test_a_crosstalk_warning_on_one_direction_or_on_no_figure_is_never_measured_cleanly():
    straddled = {"level": "warn", "id": "xtalk.limit_straddled", "text": "The limit lies between L→R's bound and its reading.",
                 "reason": "bound-straddles-limit", "affects": ["worst:L→R"], "outcome": "inconclusive"}
    p = present("xtalk", _xt([straddled]))
    k = p["checks"][0]
    assert "worst" in k["bears"] and k["material"], k
    assert p["line"]["head"] != "Measured cleanly", p["line"]
    lost = {"level": "warn", "id": "outside.blocks_lost", "text": "Two blocks of the outside source were lost.",
            "reason": "blocks-lost", "affects": [], "outcome": "inconclusive"}
    p = present("xtalk", _xt([lost]))
    assert p["checks"][0]["material"] and p["line"]["head"] != "Measured cleanly", p["line"]


def test_a_failed_gate_check_s_notice_states_the_fault_not_the_check_s_name():
    late = {"level": "bad", "id": "xtalk.late", "text": "L→R's response came 0.2 s after the sweep's gate: not read.",
            "reason": "too-late", "affects": ["worst:L→R"], "outcome": "failed",
            "at": list(rec("aw_xtalk")["results"]["directions"]["LR"]["f"])}
    p = present("xtalk", _xt([late]))
    bad = [n for n in p["notices"] if n["level"] == "bad"]
    assert bad and not bad[0]["text"].startswith("Response inside the sweep's gate"), bad
    assert "late" in bad[0]["text"].lower(), bad


def test_a_sweep_whose_every_step_overloaded_says_so():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    for st in r["steps"]:
        st["overloaded"] = True
    p = present("tvf", r)
    best = next(f for f in p["figures"] if f["id"] == "bestThdn")
    assert all("overloaded" in (c or {}).get("why", "") for c in best["per"].values()), best["per"]
    assert p["line"]["head"] != "Measured cleanly", p["line"]


def test_a_stop_in_the_noise_floor_is_not_a_stop_before_the_last_step():
    assert E.FLOOR_CANCELLED == PR.FLOOR_CANCELLED                   # (the presentation keeps the engine's words)
    r = copy.deepcopy(rec("aw_tvf")["results"])
    r["stopped"] = E.FLOOR_CANCELLED
    r["checks"] = [{"level": "warn", "id": "sweep.stopped", "text": E.stopped_check(E.FLOOR_CANCELLED), "reason": "floor-stopped",
                    "affects": ["*"]}]
    p = present("tvf", r)
    words = " ".join([p["line"]["head"], p["line"].get("text", "")] + [k.get("tip", "") + " " + k.get("cell", "") for k in p["checks"]]
                     + [str((f["per"].get("LR") or {}).get("why")) for f in p["figures"] if f["id"] == "steps"])
    assert "before its last step" not in words and "stopped early" not in words and "before its end" not in words, words
    assert "floor" in words, words


def test_the_checks_line_counts_the_rows_its_table_shows():
    """One rule for the count, on every page: each row of the checks table once, by the result its row shows (said in
    the line's hover): never a row's members, never its cells."""
    from test_present_sweeps import NEW, OLD
    for name in NEW + OLD:
        r = rec(name)
        p = PR.present(r["meas"], {"results": r["results"], "verdict": None, "runId": "r0001", "own": None})
        t = p["checkTable"]
        rows = t["run"] + t["tone"]
        assert sum(t["counts"].values()) == len(rows), (name, t["counts"], len(rows))
        assert t["failedCount"] == sum(1 for x in rows if x["label"] == "failed"), name
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "Each check counted once, by its worst result" in js
    # a check of two failed members (left and right) is one failed check
    r = copy.deepcopy(rec("dc_tvf"))
    r["results"]["dac"]["results"][0].setdefault("checks", []).extend([
        {"name": "staircase monotonic", "word": "failed", "detail": "L: not monotonic.", "figures": {"channel": "L"}},
        {"name": "staircase monotonic", "word": "failed", "detail": "R: not monotonic.", "figures": {"channel": "R"}}])
    t = PR.present("tvf", {"results": r["results"], "verdict": None, "runId": "r0001", "own": None})["checkTable"]
    assert t["failedCount"] == 1, t["failedCount"]


# -- item 8: what one page says, said once -------------------------------------------------------------------------------

def test_a_crosstalk_card_read_between_two_steps_names_them_and_one_at_a_step_says_so():
    p = present("xtalk", rec("aw_xtalk")["results"])
    one = next(f for f in p["figures"] if f["id"] == "at1k")
    assert one.get("short", "").startswith("between ") and "between the steps" in one["hover"], one
    ten = next(f for f in p["figures"] if f["id"] == "at10k")
    assert "between" not in ten["hover"] and not any(c.get("where") for c in ten["per"].values()), ten


def test_a_level_sweep_of_one_step_quotes_no_other_level_from_it_and_a_lone_channel_is_not_not_playing():
    r = copy.deepcopy(rec("aw_tvl")["results"])
    r.pop("drive", None)
    st = r["steps"][len(r["steps"]) // 2]
    r["steps"] = [st]
    for c in "LR":
        r["channels"][c]["thdnAt"] = {k: {"dbv": st["dbv"], "thdn": st[c]["thdn"]} for k in ("0", "-10", "-20", "-40")}
    p = present("tvl", r)
    dashed = [f for f in p["figures"] if f["id"].startswith("thdnAt") and all(c.get("value") is None for c in f["per"].values())]
    assert len(dashed) >= 3, [(f["id"], [c.get("why") for c in f["per"].values()]) for f in p["figures"] if f["id"].startswith("thdnAt")]
    nm = next(f for f in p["figures"] if f["id"] == "noiseMod")
    assert all("two steps" in c["why"] for c in nm["per"].values()), nm["per"]
    r2 = copy.deepcopy(rec("aw_tvf")["results"])
    r2["channelsPlayed"], r2["channels"]["L"] = "L", None
    w = next(f for f in present("tvf", r2)["figures"] if f["id"] == "worstThdn")
    assert w["per"]["L"]["why"] != "not playing" and w["per"]["R"]["why"] == "not playing", w["per"]


def test_an_outside_source_s_response_is_never_called_a_gain():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    r["outside"] = {"ref": {"hz": 1000.0}}
    p = present("tvf", r)
    for f in p["figures"]:
        if f["id"] in ("gainMin", "gainMax"):
            assert not re.search(r"\bgain\b", f["hover"].lower()) and f["name"].startswith("Response"), (f["name"], f["hover"])


def test_a_notice_that_names_no_step_never_says_some_steps():
    r = copy.deepcopy(rec("aw_tvf")["results"])
    r["checks"] = [{"level": "warn", "id": "sweep.left_off_mains", "text": "No bin clear of the mains.", "reason": "left-off-mains",
                    "affects": ["thdn"], "outcome": "inconclusive"}]
    words = " ".join(n["text"] for n in present("tvf", r)["notices"])
    assert "Some steps" not in words and " at ." not in words, words


def test_a_card_s_why_never_repeats_its_standing_and_no_word_is_doubled():
    for name in ("dx_xtalk", "dc_tvf", "dc_tvl"):
        r = rec(name)
        p = present(r["meas"], r["results"])
        for f in p["figures"]:
            for c in f["per"].values():
                if c and c.get("standing"):
                    assert str(c.get("why") or "").strip().lower() != c["standing"].lower(), (name, f["id"], c)
    assert PR._by_name("noise from digital zero (dither alone)", {"zero": "digital zero"}) == "noise from digital zero (dither alone)"
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "the step at the maximum input level" in js and "re L2" in js


def test_a_digital_run_s_history_flags_are_its_page_s_and_its_summary_names_its_checks_as_the_page_does():
    from app import dacanalyse as DA
    from dac.model import PathCheck
    for name in ("dc_tvf", "dx_xtalk"):
        r = rec(name)
        flags = E.run_flags(r["meas"], r["results"])
        page = present(r["meas"], r["results"])["flags"]
        assert [f["text"] for f in flags] == [f["text"] for f in page][:6], (name, flags, page)
    words = DA._paths_words([PathCheck("continuity", "failed", "...", {}), PathCheck("de-emphasis", "confirmed", "...", {})])
    assert "Stream continuity" in words and "No de-emphasis applied" in words and not re.search(r"(?<!Stream )continuity", words), words


# -- item 9: the (i) beside a thing explains that thing -----------------------------------------------------------------

def _page_has(term: str, p: dict) -> bool:
    """Whether the page a figure is on has the control or column a Guide paragraph names."""
    head = [h.lower() for h in (p.get("steps") or {}).get("head") or []]
    return {"Generator channels": p["source"] == "analogue",
            "Tries": "tries" in head,
            "Data (CSV)": p["source"] == "analogue",
            "the generator": p["source"] == "analogue"}[term]


def test_every_figure_s_i_names_only_controls_and_columns_its_page_has():
    import json as _json
    from test_present_sweeps import NEW
    topics = _json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    for name in NEW:
        r = rec(name)
        p = present(r["meas"], r["results"])
        for f in p["figures"]:
            assert f.get("topic") in topics, (name, f["id"], f.get("topic"))
            text = " ".join(topics[f["topic"]].get("paras") or [])
            for term in ("Generator channels", "Tries", "Data (CSV)", "the generator"):
                if term in text:
                    assert _page_has(term, p), (name, f["id"], f["topic"], term)


# -- item 11: one number of decimals to a figure kind on a page ---------------------------------------------------------

def test_one_number_of_decimals_to_a_figure_kind_on_each_page():
    from test_present_sweeps import NEW
    for name in NEW:
        r = rec(name)
        p = present(r["meas"], r["results"])
        by_kind = {}
        pcts = set()
        for f in p["figures"]:
            for c in f["per"].values():
                if not isinstance(c, dict) or not isinstance(c.get("value"), (int, float)) or c.get("kind") in ("count", "word"):
                    continue
                t = str(c.get("text") or "")
                assert "dB" not in t and not re.fullmatch(r"[−-]0(?:\.0+)?°?", t), (name, f["id"], t)    # unit beside it; never −0
                if c.get("bound"):
                    assert t.startswith(("<", ">")) and "." not in t, (name, f["id"], t)        # a bound: whole, outward
                    continue
                m = re.search(r"\.(\d+)", t)
                # (an output in watts or volts carries its unit in its words, W or mW: the kind is the unit it reads in)
                shown_unit = c.get("unit") or (re.search(r"[µm]?[WV]$", t).group(0) if re.search(r"[µm]?[WV]$", t) else "")
                by_kind.setdefault((f.get("quantity"), shown_unit), set()).add(len(m.group(1)) if m else 0)
                if str(c.get("alt") or "").endswith("%") and not str(c["alt"]).startswith(("<", ">")):
                    digits = re.sub(r"^0+", "", re.sub(r"[^\d]", "", c["alt"]))       # (one rule: three significant figures)
                    pcts.add(len(digits))
        for k, dps in by_kind.items():
            assert len(dps) == 1, (name, k, dps)
        assert pcts <= {3}, (name, pcts)


def test_a_level_sweep_s_output_column_is_never_zero_for_a_small_output():
    r = copy.deepcopy(rec("aw_tvl")["results"])
    r["steps"][0]["L"]["watts"] = 0.00012
    t = present("tvl", r)["steps"]
    col = t["head"].index("L")
    assert "0.000 W" not in [row[col] for row in t["rows"]] and t["rows"][0][col].endswith("mW"), t["rows"][0][:3]


# -- item 12: a sweep's presentation grows with its steps, no faster -----------------------------------------------------

def test_a_long_sweep_s_presentation_is_built_in_time_linear_in_its_steps():
    import time

    def grown(n):
        r = copy.deepcopy(rec("aw_tvf")["results"])
        base = r["steps"]
        r["steps"] = [dict(base[i % len(base)], f=20.0 * (1000.0 ** (i / n))) for i in range(n)]
        return r

    def took(n):
        r = grown(n)
        t0 = time.perf_counter()
        for _ in range(3):
            present("tvf", r)
        return (time.perf_counter() - t0) / 3
    small, large = took(150), took(600)
    assert large < 8 * small + 0.05, (small, large)         # four times the steps: well under sixteen times the time


# -- part 2: what a user reads ----------------------------------------------------------------------------------------

def test_what_every_step_says_alike_is_said_once_and_a_row_says_its_own_cause_and_direction():
    p = present("xtalk", rec("dx_xtalk")["results"])
    t = p["steps"]
    assert t.get("allRows") and not any(x in (row[-1] or "") for row in t["rows"] for x in t["allRows"]), t.get("allRows")
    odd = [row[-1] for row in t["rows"] if row[-1]]
    assert odd and all(re.match(r"(L→R|R→L) ", n) for n in odd), odd


def test_a_dac_page_s_cards_and_views_are_named_for_what_they_are_and_never_l1_or_l2():
    names = [f["name"] for f in present("xtalk", rec("dx_xtalk")["results"])["figures"] if f["card"]]
    assert any(n.startswith("Crosstalk, worst") for n in names) and any(n.startswith("Selective crosstalk") for n in names), names
    for name in ("dc_tvl", "dc_tvf", "dx_xtalk"):
        r = rec(name)
        p = present(r["meas"], r["results"])
        views = [v["name"] for v in p["views"]]
        assert len(set(views)) == len(views) and not any(re.search(r"\bL[12]\b", v) for v in views), views
        assert all(f["per"][k].get("standing") for f in p["figures"] if f["card"] for k in f["per"]), name


# -- part 3: what the old tiles and table had, back ------------------------------------------------------------------

def test_what_the_old_tiles_said_is_back_in_every_reading_and_the_step_table():
    p = present("tvl", rec("ac_tvl")["results"])
    by = {f["id"]: f for f in p["figures"]}
    assert "20 Hz to 20 kHz" in by["band"]["per"]["LR"]["text"]                                  # the band and weighting read in
    assert by["probeGain"]["per"]["LR"]["text"].startswith("+18") and "at 1 kHz" in by["probeGain"]["per"]["LR"]["where"]
    assert by["maxOut"]["per"]["LR"]["where"] == "into 8 Ω"                                      # the load it was read into
    assert all("chance" in (c.get("why") or "") for c in by["noiseMod"]["per"].values())          # noise modulation against chance
    r = copy.deepcopy(rec("aw_tvl")["results"])
    for c in "LR":
        r["channels"][c]["dynamics"] = dict(r["channels"][c]["dynamics"], clipping=True, thdnAbove=-22.6)
    ratio = next(f for f in present("tvl", r)["figures"] if f["id"] == "ratio")
    # (changed on purpose: THD+N at the knee was read at another step, so none is quoted)
    assert all("clips above" in c["why"] and "THD+N" not in c["why"] for c in ratio["per"].values()), ratio["per"]
    t = present("tvl", rec("aw_tvl")["results"])["steps"]
    assert any("input range changed" in fl for fl in t["flags"])                                   # each step's range change marked
