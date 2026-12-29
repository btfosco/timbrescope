"""How a figure is written and how graphs and tables draw it, each fault cured as a class (docs/backlog.md, the drawing
points): the channels of one reading to one place, a level signed always, the history strip's line made from the cards,
Level & distortion's cards in the Display units, a margin over a bound rounded once, the full-level crosstalk drawn,
two crosstalk directions read as one list of steps, a note many neighbouring rows share said once, a channel not played
given no column. Each is held over every presentation the tests keep, not one page."""
from __future__ import annotations

import gzip
import json
import math
import re
from pathlib import Path

import pytest

from app import dacviews as DV
from app import figs as FG
from app import present as PR
from app import present_analog2 as A2
from app import present_sweeps as SW

HERE = Path(__file__).resolve().parent / "fixtures" / "present"


def _load(p: Path):
    return json.load(gzip.open(p, "rt", encoding="utf-8")) if p.name.endswith(".gz") else json.loads(p.read_text(encoding="utf-8"))


def _records():
    for d in (HERE, HERE / "analog"):
        for p in sorted(d.iterdir()):
            if not p.name.endswith((".json", ".json.gz")) or p.name.startswith(("claims_", "main_tiles_", "main_presentations")):
                continue
            try:
                r = _load(p)
            except (ValueError, OSError):
                continue
            if isinstance(r, dict) and isinstance(r.get("results"), dict):
                yield p.name, r


def _presentations():
    for n, r in _records():
        res = r["results"]
        pages = list(PR.PAGES) if (res.get("generic") or res.get("dac")) else [r.get("meas")]
        for m in pages:
            if m not in PR.PAGES:
                continue
            p = PR.present(m, {"results": res, "verdict": r.get("verdict"), "runId": r.get("id") or "r0001",
                               "created": r.get("created"), "appVersion": r.get("appVersion"), "settings": r.get("settings")})
            if p is not None:
                yield f"{n}|{m}", p


@pytest.fixture(scope="module")
def every():
    return list(_presentations())


def _cell_text(c):
    return PR._fig_text(c)


# == 1. the channels of one reading are written to one place ==========================================================

def test_no_card_and_no_table_row_writes_a_pair_of_channels_to_two_places(every):
    """Every card's channels and every row's pair of channel cells (L and R, L→R and R→L) of every presentation:
    never written to two places where the one rule (app.figs.pair) writes them to one."""
    bad = []
    for key, p in every:
        for f in p.get("figures") or []:
            cells = [c for c in (f.get("per") or {}).values() if isinstance(c, dict)]
            texts = [_cell_text(c) for c in cells]
            bad += [f"{key} {f['id']}: {texts[0]!r} beside {t!r}" for t in texts[1:] if FG.differ(texts[0], t)]
        for t in (p.get("tables") or []) + ([p["steps"]] if isinstance(p.get("steps"), dict) else []):
            head = t.get("head") or []
            at = [i for i, h in enumerate(head) if i + 1 < len(head) and (h, head[i + 1]) in (("L", "R"), ("L→R", "R→L"))]
            for row in t.get("rows") or []:
                bad += [f"{key} {t.get('title')}: {row[i]!r} beside {row[i + 1]!r}" for i in at
                        if i + 1 < len(row) and FG.differ(str(row[i]), str(row[i + 1]))]
        for sec in p.get("record") or []:
            for row in sec.get("rows") or []:
                if len(row) == 3 and row[2] != "" and FG.differ(str(row[1]), str(row[2])):
                    bad.append(f"{key} {sec.get('title')}: {row[1]!r} beside {row[2]!r}")
    assert bad == [], bad[:12]


def test_wow_and_flutter_s_smallest_figures_and_a_clipped_level_s_watts_share_their_place():
    """The two the owner saw: "0.000007 %" beside "0.0000074 %", and "> 0.741 W" beside "> 0.74 W"."""
    cells = [PR.cell(7.0e-6, "0.000007", "%"), PR.cell(7.4e-6, "0.0000074", "%")]
    f = PR._figure("x", "x", {"L": cells[0], "R": cells[1]}, True, 1)
    assert [c["text"] for c in f["per"].values()] == ["0.0000070", "0.0000074"]
    cells = [PR.cell(0.7413, "> 0.741", "W", bound=">"), PR.cell(0.7402, "> 0.74", "W", bound=">")]
    f = PR._figure("x", "x", {"L": cells[0], "R": cells[1]}, True, 1)
    assert [c["text"] for c in f["per"].values()] == ["> 0.741", "> 0.740"]


def test_one_figure_stands_for_both_channels_only_where_their_values_agree():
    """Two values that read alike to the digits shown but differ are two figures; only equal ones are one."""
    a, b = PR.cell(-74.91, "−74.9", "dB"), PR.cell(-74.94, "−74.9", "dB")
    assert set(PR._figure("x", "x", {"L": a, "R": b}, True, 1)["per"]) == {"L", "R"}
    assert set(PR._figure("x", "x", {"L": a, "R": dict(a)}, True, 1)["per"]) == {"LR"}


# == 2. a level carries its sign ======================================================================================

_UNSIGNED_LEVEL = re.compile(r"(?<![\w.+−\-])(\d+(?:\.\d+)?)\s(?:%s)\b" % "|".join(re.escape(u) for u in FG.LEVEL_UNITS))


def _strings(x, key=""):
    if isinstance(x, str):
        yield key, x
    elif isinstance(x, dict):
        for k, v in x.items():
            if k not in ("typed", "raw"):
                yield from _strings(v, k)
    elif isinstance(x, list):
        if len(x) >= 2 and isinstance(x[0], str) and x[0].strip() in PR.TYPED_ROWS:
            return
        for v in x:
            yield from _strings(v, key)


def test_every_level_above_nought_is_written_with_its_sign_on_every_page(every):
    """No figure of a level in dBV, dBu, dBFS, dBr, dBW or dB SA-CD above nought written without its "+", anywhere a
    presentation says it (cards, tables, the run's line, notices, every reading); nought carries none."""
    bad = []
    for key, p in every:
        for k, s in _strings(p):
            for m in _UNSIGNED_LEVEL.finditer(s):
                if float(m.group(1)) != 0:
                    bad.append(f"{key} {k}: {s[max(0, m.start() - 30):m.end() + 10]!r}")
        for f in p.get("figures") or []:
            for c in (f.get("per") or {}).values():
                if isinstance(c, dict) and FG.is_level(c.get("unit")) and re.match(r"^([<>]\s?)?\d", str(c.get("text") or "")) \
                        and float(re.search(r"\d+(?:\.\d+)?", c["text"]).group()) != 0:
                    bad.append(f"{key} {f['id']}: {c['text']!r} {c['unit']}")
    assert bad == [], bad[:12]


def test_level_and_distortion_signs_its_level_as_the_other_pages_do():
    r = _load(HERE / "analogue_thd_clipped.json")
    p = PR.present("thd", {"results": r["results"], "runId": "r0001"})
    level = next(f for f in p["figures"] if f["id"] == "level")
    assert all(re.match(r"^> ?\+\d", c["text"]) for c in level["per"].values()), level["per"]


# == 3. the history strip's line is made from the cards ===============================================================

def test_the_run_s_line_in_the_strip_is_its_cards_as_the_page_shows_them():
    r = _load(HERE / "analogue_thd.json")
    p = PR.present("thd", {"results": r["results"], "runId": "r0001"})
    hl = p["headline"]["text"]
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert hl.startswith("THD+N: ") and all(_cell_text(c) in hl for c in thdn["per"].values()), hl
    assert hl != r["results"].get("summary")                   # (never the stored summary, which stays as it was)
    left = _load(HERE / "analog2_an_maxout_left.json.gz")
    q = PR.present("maxout", {"results": left["results"], "runId": "r0001"})
    assert re.search(r"Maximum output: L [\d.]+ m?W", q["headline"]["text"]), q["headline"]


def test_the_strip_s_line_says_where_a_figure_lies_and_marks_iec_s_method():
    """A worst figure with where it lies ("at 10 kHz", each channel's own where they differ), and CMRR by IEC's method
    marked as its card marks it."""
    cell = lambda v, w: dict(PR.cell(v, PR._m(v, 1), "dB", "db"), where=w)          # noqa: E731
    out = {"measurement": "xtalk", "figures": [
        {"id": "worst", "name": "Worst crosstalk", "card": True, "order": 1, "per": {"L→R": cell(-60.3, "at 10 kHz"), "R→L": cell(-60.3, "at 10 kHz")}},
        {"id": "w2", "name": "Worst, full level", "card": True, "order": 2, "per": {"L→R": cell(-98.0, "at 997 Hz"), "R→L": cell(-98.0, "at 63 Hz")}}]}
    assert PR.headline(out)["text"] == "Worst crosstalk: −60.3 dB at 10 kHz · Worst, full level: L→R −98.0 dB at 997 Hz, R→L −98.0 dB at 63 Hz"
    out = {"measurement": "cmrr", "figures": [{"id": "worst", "name": "CMRR, lowest", "card": True, "order": 1, "short": "over 20 Hz to 20 kHz; IEC's 10 Ω imbalance",
                                               "per": {"LR": dict(PR.cell(62.3, "62.3", "dB", "db"), where="39.6–68.8 Hz")}}]}
    assert PR.headline(out)["text"] == "CMRR, lowest: 62.3 dB (39.6–68.8 Hz) · IEC's 10 Ω imbalance"


def test_every_presentation_gives_the_strip_a_line_of_its_cards(every):
    for key, p in every:
        assert isinstance(p.get("headline"), dict) and isinstance(p["headline"].get("text"), str), key
        cards = [f for f in p.get("figures") or [] if f.get("card") and not f.get("count")
                 and any(_cell_text(c) != "—" for c in (f.get("per") or {}).values() if isinstance(c, dict))]
        assert bool(p["headline"]["text"]) == bool(cards), key


# == 4. Level & distortion's cards follow the Display units ===========================================================

@pytest.mark.parametrize("units,unit", [("dBu", "dBu"), ("V", None), ("dBr", "dBr"), ("W", None)])
def test_level_and_distortion_s_level_card_follows_the_display_units(units, unit):
    r = _load(HERE / "analogue_thd.json")
    got = {"results": r["results"], "runId": "r0001", "units": units, "load": 8.0}
    level = next(f for f in PR.present("thd", got)["figures"] if f["id"] == "level")
    cells = list(level["per"].values())
    lv = (r["results"]["channels"]["L"])["level"]
    if units == "W" and r["results"].get("loadOhms") is None:
        # (watts need a load: with none, the level as measured in dBV, never "not measured")
        assert all(c["unit"] == "dBV" and c["standing"] == "measured" and "in dBV: the run named no load" in c["why"] for c in cells), cells
    elif unit:
        assert all(c["unit"] == unit for c in cells), cells
    else:
        assert all(c["unit"] in (("V", "mV", "µV") if units == "V" else ("W", "mW", "µW", "nW")) for c in cells), cells
    if units == "dBu":
        assert cells[0]["text"] == FG.level(lv + 2.2185, 3) and cells[0]["alt"] == FG.level(lv, 3) + " dBV"
    dbv = next(f for f in PR.present("thd", dict(got, units="dBV"))["figures"] if f["id"] == "level")
    assert all(c["unit"] == "dBV" for c in dbv["per"].values())


@pytest.mark.parametrize("small, units, want", ((998.8e-3, "V", ("0.9988", "V", "1.0000", "V")), (10e-6, "V", ("10.000", "µV", "1.0000", "V")),
                                                (10e-3, "V", ("0.0100", "V", "1.0000", "V")), (9.9e-3, "V", ("9.900", "mV", "1.0000", "V")),
                                                (1e-3, "W", ("125.000", "nW", "125.000", "mW"))))
def test_a_reading_far_below_the_other_channel_s_keeps_its_own_prefix(small, units, want):
    """The two channels share a prefix only where the smaller keeps three figures in it: never "0.0000 V" for 10 µV."""
    import copy
    r = copy.deepcopy(_load(HERE / "analogue_thd.json"))["results"]
    r["channels"]["L"]["level"], r["channels"]["R"]["level"], r["loadOhms"] = 20 * math.log10(small), 0.0, 8.0
    level = next(f for f in PR.present("thd", {"results": r, "runId": "r1", "units": units})["figures"] if f["id"] == "level")
    assert tuple(x for c in ("L", "R") for x in (level["per"][c]["text"], level["per"][c]["unit"])) == want, level["per"]


def test_volts_either_side_of_a_prefix_are_one_pair_and_a_clipped_level_against_the_left_is_no_figure():
    import copy
    r = copy.deepcopy(_load(HERE / "analogue_thd.json"))
    r["results"]["channels"]["L"]["level"] = 20 * math.log10(0.9988)
    r["results"]["channels"]["R"]["level"] = 20 * math.log10(1.0012)
    level = next(f for f in PR.present("thd", {"results": r["results"], "runId": "r1", "units": "V"})["figures"] if f["id"] == "level")
    assert [(c["text"], c["unit"]) for c in level["per"].values()] == [("0.9988", "V"), ("1.0012", "V")], level["per"]
    assert all("shown" not in c for c in level["per"].values())             # (the shown figure never given out)
    c = _load(HERE / "analogue_thd_clipped.json")
    level = next(f for f in PR.present("thd", {"results": c["results"], "runId": "r1", "units": "dBr"})["figures"] if f["id"] == "level")
    for x in level["per"].values():
        assert x["text"] == "—" and x["value"] is None and x["standing"] == "clipped" and x["alt"].startswith("> +"), x


def test_a_clipped_level_in_another_unit_stays_a_bound_rounded_down():
    r = _load(HERE / "analogue_thd_clipped.json")
    level = next(f for f in PR.present("thd", {"results": r["results"], "runId": "r1", "units": "dBu"})["figures"] if f["id"] == "level")
    for c in level["per"].values():
        assert c["bound"] == ">" and c["standing"] == "clipped" and c["text"].startswith(">")
        assert float(c["text"].lstrip("> +").replace("−", "-")) <= c["value"] + 2.2185 + 1e-9


# == 5. a margin "at least" over a bound of the analyzer's is rounded once ============================================

def test_a_margin_over_a_bound_of_the_analyzer_s_is_rounded_down_once_from_the_margin_itself():
    """12.34 dB over a bound reads "at least 12.3", never 12.2 (the shown 12.3 rounded down again)."""
    o = {"value": -140.0, "bound": True, "margin": 12.3, "raw": 12.34}
    assert SW._standing_own(o)[1] == "at least 12.3 dB above the analyzer's own"
    o = {"value": -140.0, "bound": True, "margin": 12.4, "raw": 12.399}
    assert SW._standing_own(o)[1] == "at least 12.3 dB above the analyzer's own"      # (down, never to the nearest)
    # (never over the margin, however near: 12.29999999995 is "at least 12.2"; where the tenth would read under the
    # three-times rule the standing keeps, its hundredth)
    o = {"value": -140.0, "bound": True, "margin": 12.3, "raw": 12.29999999995}
    assert SW._standing_own(o)[1] == "at least 12.2 dB above the analyzer's own"
    o = {"value": -140.0, "bound": True, "margin": 9.6, "raw": 9.56}
    assert SW._standing_own(o) == ("measured", "at least 9.56 dB above the analyzer's own")
    # (the margin before rounding given wherever the directions' entries are: per point and at the worst point)
    from app import baseline as BL
    res = {"directions": {"LR": {"f": [1000.0], "db": [-120.0], "bound": [None], "worst": {"hz": 1000.0, "db": -120.0}}}}
    base = {"crosstalkCurve": {"LR": {"f": [900.0, 1100.0], "db": [-133.26, -133.26], "bound": [None, None]}}}
    got = BL._against_xtalk(res, base)
    assert got["directions"]["LR"]["aboveRaw"][0] == pytest.approx(13.26) and got["channels"]["LR"]["aboveRaw"] == pytest.approx(13.26), got


# == 8. the full-level crosstalk is drawn =============================================================================

def test_a_dac_crosstalk_sweep_s_full_level_readings_are_a_view_of_their_own():
    r = _load(HERE / "sweep_dc_xtalk.json.gz")
    res = r["results"]
    full = [x for p in res["dac"]["results"] for x in p.get("readings") or [] if str(x.get("key", "")).startswith("crosstalkFull:")]
    assert full
    p = PR.present("xtalk", {"results": res, "runId": "r1"})
    v = next(x for x in p["views"] if x["id"] == DV.FULL_XTALK_VIEW)
    assert v["name"].startswith("Crosstalk at ") and v["name"].endswith(", at the tone")
    assert sum(len(s["x"]) for s in v["series"]) == len(full)
    assert {s["channel"] for s in v["series"]} == {x["channel"] for x in full}
    assert DV.FULL_XTALK_VIEW in DV.views(res)               # (the picture and the report draw it too)
    assert "graph" not in res or DV.FULL_XTALK_VIEW not in (res["graph"].get("views") or {})       # (nothing stored)


# == 9. two directions' frequencies within the sweep's rounding are one step ==========================================

def test_two_directions_whose_frequencies_differ_slightly_are_one_row_each_frequency():
    fs = [20.0, 31.5, 63.0, 125.0, 250.0, 500.0, 1000.0]
    res = {"directions": {"LR": {"f": fs, "db": [-90.0] * 7, "bound": [None] * 7},
                          "RL": {"f": [f * 1.005 for f in fs], "db": [-91.0] * 7, "bound": [None] * 7}}}
    t = SW._xtalk_table(res, None)
    assert len(t["rows"]) == len(fs), [r[0] for r in t["rows"]]
    assert all(r[1] != "—" and r[2] != "—" for r in t["rows"])
    # (the row's frequency the L→R point's, both in its hover where they differ)
    assert t["align"][0] == {"f": 20.0, "lr": 0, "rl": 0} and t["rowTips"][0] == "L→R read at 20 Hz, R→L read at 20.1 Hz", t["rowTips"]


def test_one_function_decides_a_crosstalk_sweep_s_rows_and_never_joins_two_points_of_one_direction():
    """1000 and 1001.5 Hz in one direction stay two rows, whatever the tolerance's floor; 1000 Hz one way and 1005 Hz the
    other are one row; a point is paired with the closest of the other direction, once."""
    assert SW.xtalk_rows([1000.0, 1001.5, 2000.0], [1000.0, 2000.0]) == [
        {"lr": 0, "rl": 0, "f": 1000.0}, {"lr": 1, "rl": None, "f": 1001.5}, {"lr": 2, "rl": 1, "f": 2000.0}]
    assert SW.xtalk_rows([1000.0, 2000.0], [1005.0, 2010.0]) == [{"lr": 0, "rl": 0, "f": 1000.0}, {"lr": 1, "rl": 1, "f": 2000.0}]
    assert SW.xtalk_rows([1000.0, 1001.5], [1001.4]) == [{"lr": 0, "rl": None, "f": 1000.0}, {"lr": 1, "rl": 0, "f": 1001.5}]
    # (the run's nominal step names the row where it has one)
    assert SW.xtalk_rows([1000.3], [1004.0], [1000.0])[0]["f"] == 1000.0
    # the analogue table: two points of one direction two rows, each with its own figure, the marks at its own frequency
    res = {"directions": {"LR": {"f": [1000.0, 1001.5], "db": [-90.0, -80.0], "bound": [None, None], "unheard": []},
                          "RL": {"f": [1005.0], "db": [-91.0], "bound": [None], "hum": []}}}
    t = SW._xtalk_table(res, None)
    # (L→R's own steps 0.15 % apart: the tolerance is the floor, 0.2 %, and 1005 Hz the other way is a row of its own)
    assert [r[:3] for r in t["rows"]] == [["1000.0 Hz", "−90.0 dB", "—"], ["1001.5 Hz", "−80.0 dB", "—"], ["1005.0 Hz", "—", "−91.0 dB"]], t["rows"]
    res["directions"]["LR"] = {"f": [1000.0, 2000.0], "db": [-90.0, -80.0], "bound": [None, None]}
    t = SW._xtalk_table(res, None)
    assert [r[:3] for r in t["rows"]] == [["1000.0 Hz", "−90.0 dB", "−91.0 dB"], ["2000.0 Hz", "−80.0 dB", "—"]], t["rows"]


def test_a_dac_crosstalk_sweep_s_table_and_graph_take_one_set_of_rows():
    """The DAC table, the window's graph (the view's rows given with it) and the picture (app.dacviews.draw) take the rows
    of xtalk_rows: a direction read at a frequency the other was not is its own row, never merged into its neighbour."""
    import copy
    r = copy.deepcopy(_load(HERE / "sweep_dc_xtalk.json.gz"))
    res = r["results"]
    v = res["graph"]["views"]["crosstalk"]
    fs = [20.0, 31.5, 63.0, 125.0, 250.0, 500.0, 997.0, 2000.0, 4000.0, 8000.0, 16000.0, 20000.0]
    for s0 in v["series"]:
        # (heard on L, R→L: each read 0.5 % above the other way)
        s0["x"], s0["y"] = [f * (1.005 if s0["channel"] == "L" else 1.0) for f in fs], [-98.0] * len(fs)
    p = PR.present("xtalk", {"results": res, "runId": "r1"})
    al = next(x for x in p["views"] if x["id"] == "crosstalk")["align"]
    rows = al["rows"]
    assert len(rows) == len(fs) and all(x["L"] is not None and x["R"] is not None for x in rows), rows
    from app import dacviews as DV2
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    try:
        DV2.draw(ax, res, "crosstalk")                    # (the picture: one point a row, each direction on each)
        lines = [ln for ln in ax.get_lines() if len(ln.get_xdata()) == len(fs)]
        assert len(lines) >= 2 and all(list(ln.get_xdata()) == [x["f"] for x in rows] for ln in lines[:2])
    finally:
        plt.close(fig)
    assert [x["f"] for x in rows] == sorted(x["f"] for x in rows)
    assert len(p["steps"]["rows"]) == len(rows)          # (the table's rows: the readings' nominal steps, one each)



# == 11. a note neighbouring rows share is said once for them =========================================================

def test_a_note_many_neighbouring_rows_share_is_said_once_for_the_rows_it_covers():
    rows = [[f"−{10 * i} dBFS", "x", "THD+N: limited by the analyzer" if i >= 3 else ""] for i in range(15)]
    t = {"rows": rows, "flags": [[r[2]] if r[2] else [] for r in rows], "said": [r[0] for r in rows],
         "axis": [-10.0 * i for i in range(15)]}
    SW._said_once(t)
    assert t["groups"] == [{"text": "THD+N: limited by the analyzer", "rows": list(range(3, 15)), "where": "12 steps from −30 dBFS down"}]
    # (the rows and their flags keep it, as a program reads them: the window leaves it out of the rows it covers)
    assert t["rows"][5][2] == "THD+N: limited by the analyzer" and t["flags"][5] == ["THD+N: limited by the analyzer"]
    few = {"rows": [r[:] for r in rows[:4]], "flags": [[r[2]] if r[2] else [] for r in rows[:4]], "said": [r[0] for r in rows[:4]]}
    SW._said_once(few)
    assert "groups" not in few                                                  # (one row: said on its row)


# == 13. a one-channel maximum search has no column for the channel not played ========================================

def test_a_one_channel_maximum_search_s_steps_have_no_column_for_the_other_channel():
    r = _load(HERE / "analog2_an_maxout_left.json.gz")
    t = A2._steps_table(r["results"])
    assert t["head"] == ["Generator", "L", "L", "Note"] and "the left channel played alone" in t["title"]
    assert all(len(row) == 4 for row in t["rows"]) and not any(c == "—" for row in t["rows"] for c in row[1:3])
    both = A2._steps_table(dict(r["results"], channelsPlayed="LR"))
    assert both["head"] == ["Generator", "L", "R", "L", "R", "Note"]


# == what grades and compares never reads a paired or signed text ======================================================

def test_a_dac_run_s_limits_and_comparison_read_each_channel_as_it_was_written_never_the_pair():
    """The rows of app.dacviews.readings_rows keep each channel's figure as 0.18.0 wrote it ("−100 dB" of −100.4), while
    the window's record pairs them ("−100.4 dB" beside "−99.6 dB"). A DAC run's limits (app.limits.grade_rules) grade
    each channel's own figure, unrounded (since 0.52.0: before, the printed "−100 dB", which failed a rule at most −100.2
    dB on L): L −100.4 passes it, R −99.6 fails it, whatever the window or the rows print."""
    import copy
    from app import limits as LM
    r = copy.deepcopy(_load(HERE / "dac_thd.json"))
    for p in r["results"]["dac"]["results"]:
        for x in p.get("readings") or []:
            if x.get("key") == "thdnWide":
                x["value"] = -100.4 if x["channel"] == "L" else -99.6
    res = r["results"]
    row = next(x for x in DV.readings_rows(res) if str(x[0]).startswith("THD+N, out of band beside"))
    assert [str(row[1]).split(" (")[0], str(row[2]).split(" (")[0]] == ["−100 dB", "−99.6 dB"], row
    rule = {"meas": "thd", "reading": row[0], "channel": "LR", "min": None, "max": -100.2, "margin": 0.0}
    got = LM.grade_rules("thd", res, [rule])[0]
    assert got["values"]["L"] == -100.4 and got["passes"]["L"] is True and got["passes"]["R"] is False, got
    shown = PR.present("thd", {"results": res, "runId": "r1"})
    rec = [x for sec in shown["record"] for x in sec["rows"] if str(x[0]).startswith("THD+N, out of band beside")]
    assert rec and str(rec[0][1]).startswith("−100.4 dB") and str(rec[0][2]).startswith("−99.6 dB"), rec


# == one reading written one way on one page ===========================================================================

def test_one_reading_is_written_one_way_on_a_dac_page():
    """The mains line in its table as in the record and the card; a harmonic under the noise as its own bound in its
    note; a difference with its sign; a list of readings at one place; a time of nought in its sentence's unit. Only the
    window's: the rows what grades and compares read stay as 0.18.0 wrote them."""
    r = _load(HERE / "pages_dc_noise.json.gz")
    p = PR.present("noise", {"results": r["results"], "runId": "r1"})
    lines = next(t for t in p["tables"] if t["id"] == "lines")["rows"][0]
    rec = next(row for sec in p["record"] for row in sec["rows"] if str(row[0]).startswith("Power-line product at 60 Hz"))
    assert [lines[2].split(" (")[0], lines[3].split(" (")[0]] == [str(rec[1]).split(" (")[0], str(rec[2]).split(" (")[0]], (lines, rec)
    d = _load(HERE / "dac_thd.json")
    p = PR.present("thd", {"results": d["results"], "runId": "r1"})
    rows = {str(row[0]): row for sec in p["record"] for row in sec["rows"]}
    notes = " ".join(n for sec in p["record"] for n in sec["notes"])
    h2 = rows["Harmonic 2"]
    assert str(h2[1]).startswith("< −147 dBc") and "Under the noise (< −147 dBc)" in notes, (h2, notes[:300])
    diff = rows["THD+N of −1 dBFS: the chain less the band sums"]
    assert all(str(x).startswith(("+", "−", "0")) for x in diff[1:]) and str(diff[1]).startswith("+"), diff
    # (the check's words beside the table keep their own figures: a sentence's figure is never rewritten to a cell's,
    # so a tolerance with the same digits as a reading can never be altered)
    words = " ".join(str(row[1]) for sec in p["record"] for row in sec["rows"] if str(row[0]) == "Figures: FFT vs filters")
    assert "+0.01 dB (within 0.1 dB)" in words, words[:400]
    rep = str(rows["Repeat"][1])
    assert len({len(x.split(".")[1]) for x in re.findall(r"[−-]?\d+\.\d+", rep)}) == 1, rep
    clock = str(rows["Clock gate"][1])
    assert "an excess of 0 ps" in clock and "0 ns" not in clock, clock
    raw = DV.readings_rows(d["results"])
    assert not any(str(x).startswith("+") for row in raw if "the chain less the band sums" in str(row[0]) for x in row[1:])  # (as graded)
    assert any("0 ns" in str(row[1]) for row in raw if str(row[0]).startswith("Clock gate"))


def test_a_note_said_once_for_both_channels_says_so():
    """The record's notes: a note the two channels share, said once, names both channels, never the first alone."""
    d = _load(HERE / "dac_thd.json")
    p = PR.present("thd", {"results": d["results"], "runId": "r1"})
    notes = [n for sec in p["record"] for n in sec["notes"]]
    both = [n for n in notes if n.startswith("THD+N (by the method of AES17) (both channels): ")]
    assert both and not any(n.startswith("THD+N (by the method of AES17) (left): ") for n in notes), notes[:5]


def test_a_crosstalk_mark_belongs_to_its_own_point_and_one_direction_drawn_keeps_the_rows():
    """"Heard no tone" at 1000 Hz marks the 1000 Hz point of its direction alone, never its 1001.5 Hz neighbour (−80 dB
    there, as the cursor and the picture give it); a DAC picture of one direction draws it on the table's rows."""
    res = {"directions": {"LR": {"f": [1000.0, 1001.5], "db": [None, -80.0], "bound": [None, None], "unheard": [1000.0]},
                          "RL": {"f": [1000.0, 1001.5], "db": [-90.0, -91.0], "bound": [None, None]}}}
    rows = SW._xtalk_table(res, None)["rows"]
    assert rows[0][1] == "—" and "heard no tone" in rows[0][-1] and rows[1][1] == "−80.0 dB" and "heard no tone" not in rows[1][-1], rows
    import copy
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    r = copy.deepcopy(_load(HERE / "sweep_dc_xtalk.json.gz"))
    fs = [20.0, 31.5, 63.0, 125.0]
    for s0 in r["results"]["graph"]["views"]["crosstalk"]["series"]:
        # (heard on R, L→R, lost 31.5 Hz; heard on L read every step)
        s0["x"], s0["y"] = ([20.0, 31.5, 63.0, 125.0] if s0["channel"] == "L" else [20.0, 63.0, 125.0]), [-98.0] * (4 if s0["channel"] == "L" else 3)
    fig, ax = plt.subplots()
    try:
        DV.draw(ax, r["results"], "crosstalk", channels="L")   # (L→R alone: heard on R, a gap at 31.5 Hz on the rows)
        xs = [list(ln.get_xdata()) for ln in ax.get_lines() if len(ln.get_xdata()) >= 3]
        assert xs and all(x == fs for x in xs), xs
    finally:
        plt.close(fig)


def test_read_twice_said_once_never_names_a_step_left_out():
    """"Every step: read 2 times" only where every row of the table was read so: a step left out says otherwise."""
    t = {"axis": [100.0, None, 1000.0], "rows": [["100 Hz", ""], ["200 Hz", "left out"], ["1 kHz", ""]], "allRows": []}
    SW._tries_once(t, [{"tries": 2}, {"tries": 2}])
    assert t["allRows"] == ["read 2 times, every step but those left out"], t["allRows"]
    t = {"axis": [100.0, 1000.0], "rows": [["100 Hz", ""], ["1 kHz", ""]], "allRows": []}
    SW._tries_once(t, [{"tries": 2}, {"tries": 2}])
    assert t["allRows"] == ["read 2 times"], t["allRows"]
