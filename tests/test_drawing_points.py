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
        assert all(c["text"] == "—" and c["why"] == "the run named no load" for c in cells), cells      # (watts need a load)
    elif unit:
        assert all(c["unit"] == unit for c in cells), cells
    else:
        assert all(c["unit"] in (("V", "mV", "µV") if units == "V" else ("W", "mW", "µW", "nW")) for c in cells), cells
    if units == "dBu":
        assert cells[0]["text"] == FG.level(lv + 2.2185, 3) and cells[0]["alt"] == FG.level(lv, 3) + " dBV"
    dbv = next(f for f in PR.present("thd", dict(got, units="dBV"))["figures"] if f["id"] == "level")
    assert all(c["unit"] == "dBV" for c in dbv["per"].values())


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
    assert SW.steps_of([fs, [f * 1.005 for f in fs]]) == fs
    assert len(SW.steps_of([[1000.0, 1059.5], [1000.0]])) == 2                 # (a 24th of an octave apart: two steps)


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
