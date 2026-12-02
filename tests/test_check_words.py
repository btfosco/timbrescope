"""Level & distortion's checks in a bench user's words, from the presentation of the six runs of tests/test_present_ux.py:
every check a plain name, a hover line of at most twelve words and a paragraph behind its (i), the same in the Guide
(where its earlier name still finds it); each cell's words readable cold with a hover line of their own; a notice that
says what was found, what it touches and the first step, naming what played the signal from the run's own record; a
standing that names the analyzer's figure that limits it where the run recorded which; evidence as signed figures under
plain headers, one number of decimals a column; "Every reading" saying a caveat shared by many readings once; and none
of the words a person could not read cold."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from app import present as PR
from dac import names as NM
from test_present_ux import UX, got_of, present, ux

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
JS = {n: (ROOT / "app" / "ui" / "js" / n).read_text(encoding="utf-8") for n in ("present.js", "panels.js", "pages.js", "graph.js")}


def _sentences(t: str) -> int:
    return len([x for x in re.split(r"(?<=[.!?])\s+(?=[A-Z])", t.strip()) if x])


def _families():
    """Every family the window can show: the DAC's and the run's own, and the analogue after-run checks'."""
    fams = set(NM.FAMILIES) | set(NM.RUN_CHECKS.values())
    fams |= {fam for fam, _, _ in NM.ANALOGUE.values()} | {NM.ANALOGUE_UNNAMED[0]}
    return sorted(fams)


# -- A. every check: a plain name, a hover line, an (i) paragraph ---------------------------------------------------------

@pytest.mark.parametrize("fam", _families())
def test_every_check_has_a_plain_name_a_hover_line_of_twelve_words_and_an_i_paragraph(fam):
    names = {f: v[0] for f, v in NM.FAMILIES.items()}
    names.update({f: n for f, n, _ in list(NM.ANALOGUE.values()) + [NM.ANALOGUE_UNNAMED]})
    assert names.get(fam) and not re.search(r"\b[KX]\d", names[fam]), fam
    hover = NM.hover(fam)
    assert hover and len(hover.split()) <= NM.HOVER_MAX, (fam, hover)
    info = NM.info(fam)
    assert info and 2 <= _sentences(info) <= 3, (fam, _sentences(info), info)
    assert not re.search(r"\(\d+\.\d|\[[A-Z][^\]]*p\.|\bK\d\b|the player\b", info), (fam, info)
    # its (i) opens its own topic in the Guide, whose words are these
    t = NM.topic(fam)
    assert t in HELP and HELP[t]["title"] == names[fam] and HELP[t]["paras"][0] == info, fam


def test_the_guide_holds_every_check_s_topic_as_the_registry_says_it_and_finds_each_by_its_earlier_name():
    for k, v in NM.check_topics().items():
        assert HELP.get(k) == v, k
    for fam, old in NM.FORMERLY.items():
        t = HELP[NM.topic(fam)]
        text = " ".join([t["title"]] + t["paras"])
        assert old in text, (fam, old)
    assert "run_checks" in HELP and all(row[0] in [v[0] for v in NM.FAMILIES.values()] for row in HELP["run_checks"]["table"][1:])


def test_no_two_checks_share_a_name_and_the_drafts_the_owner_saw_are_kept_or_bettered():
    names = [v[0] for v in NM.FAMILIES.values()] + list({n for _, n, _ in NM.ANALOGUE.values()})
    assert len(names) == len(set(names))
    old = {"Lines and noise add up", "Two methods agree", "Range consistency", "Analyzer's own margin", "Continuity"}
    assert not old & set(names)


@pytest.mark.parametrize("name", UX)
def test_each_row_and_cell_carries_its_hover_line_and_its_topic_and_the_checks_i_opens_this_run_s_topic(name):
    p = present(name)
    t = p["checkTable"]
    assert t["topic"] == ("session_check" if name == "e" else "run_checks")
    for r in t["run"] + t["tone"]:
        assert r["hover"] and len(r["hover"].split()) <= NM.HOVER_MAX, r["name"]
        assert r["topic"] and r["topic"] in HELP, r["name"]
        for c in (r.get("cells") or {}).values():
            assert c["tip"] and len(c["tip"].split()) <= NM.HOVER_MAX, (r["name"], c)


# -- B. cell and row words --------------------------------------------------------------------------------------------------

OLD_CELLS = ("in noise", "clock not timed", "read by periods", "analyzer's share", "a bound", "said above", "see the notice above")


def test_every_reason_s_cell_reads_cold_and_has_a_hover_line():
    for code, r in NM.REASONS.items():
        assert 0 < len(r["cell"]) <= NM.CELL_MAX and r["cell"] not in OLD_CELLS, (code, r["cell"])
        assert r["tip"] and len(r["tip"].split()) <= NM.HOVER_MAX, (code, r["tip"])
    for k, tip in NM.LABEL_TIPS.items():
        assert len(tip.split()) <= NM.HOVER_MAX, k


def test_the_checks_line_names_what_failed_and_the_why_cell_gives_the_short_reason():
    p = present("a")
    assert p["checkTable"]["failedNames"] == ["No dropouts"]
    js = JS["present.js"]
    assert "(above)" not in js and "said above" not in js and "see the notice above" not in js
    assert "' failed: '" in js or "': ' + failed.join" in js
    r = next(r for r in p["checkTable"]["run"] if r["label"] == "failed")
    assert r["whyWords"] and r["whyWords"] not in p["notices"][0]["text"]


# -- C. notices ---------------------------------------------------------------------------------------------------------------

def _with_route(rec, route, player=None, device=None):
    rec = copy.deepcopy(rec)
    d = rec["results"]["dac"]
    d["route"] = route
    if player is not None:
        d["record"]["playback"]["player"] = player
    if device is not None:
        d["device"] = device
    return PR.present("thd", got_of(rec))


def test_a_failed_stream_says_what_was_found_where_what_it_touches_the_first_step_and_names_what_played_it():
    p = present("a")
    n = p["notices"][0]
    assert n["cause"] == "failed" and len(n["text"]) <= PR.NOTICE_MAX
    t = n["text"]
    assert re.match(r"Samples (lost|spliced|lost or spliced|lost, repeated or spliced) at 0 dBFS \(one range up\)", t), t
    assert re.search(r"\b36 readings use it\b", t), t                    # the readings that hold the record, counted
    assert "Measure again" in t and t.index("Measure again") < t.index("this computer's sound output"), t
    assert "player" not in t.lower()
    r = next(r for r in p["checkTable"]["run"] if r["label"] == "failed")
    assert "does not show which of them" in r["do"] and "cable" in r["do"]
    # what played the signal, from the run's own record of its route
    other = _with_route(ux("a"), "Test files", player="I play them")["notices"][0]["text"]
    assert "the device the files were played on" in other, other
    dev = _with_route(ux("a"), "Audio device", device="Desk DAC")
    assert "Desk DAC" in dev["notices"][0]["text"] or "Desk DAC" in next(
        r for r in dev["checkTable"]["run"] if r["label"] == "failed")["do"]
    ana = _with_route(ux("a"), "Analyzer outputs")
    assert "the analyzer's own output" in ana["notices"][0]["text"]


@pytest.mark.parametrize("name", UX)
def test_no_role_word_where_a_thing_can_be_named(name):
    p = present(name)
    words = [n["text"] for n in p["notices"]] + [r["do"] for r in p["checkTable"]["run"] + p["checkTable"]["tone"]]
    assert not any(re.search(r"\bthe player\b", w, re.I) for w in words), words
    assert not any(re.search(r"\bthe player\b", r["do"] + r["why"] + r["tip"], re.I) for r in NM.REASONS.values())


def test_the_characterisation_notice_gives_its_cause_as_the_run_recorded_it():
    a, b = present("a"), present("b")
    na = next(n for n in a["notices"] if n["cause"] == "characterisation")
    nb = next(n for n in b["notices"] if n["cause"] == "characterisation")
    assert re.match(r"\d+ readings not judged: no usable characterisation for these inputs", nb["text"]), nb
    assert "characterised only to 8 dB under the range's top" in na["text"], na                        # an incomplete one: up to where
    # (its polarity not checked: said on the polarity card, where it applies)
    pol = next(f for f in present("a")["figures"] if f["id"] == "polarityTwoTone")
    assert "polarity not checked" in pol["said"]["reason"]
    assert na["action"] == nb["action"] == "characterise" and na["text"] != nb["text"]


# -- D. a standing names what limits it -------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ("a", "c", "f"))
def test_a_card_limited_by_the_analyzer_names_which_of_its_figures_where_the_run_recorded_it(name):
    rec = ux(name)
    p = present(name)
    texts = {(r["key"], r.get("channel") or ""): (r.get("standing") or {}).get("text") or ""
             for q in rec["results"]["dac"]["results"] for r in q.get("readings") or []}
    seen = 0
    for f in p["figures"]:
        for c, x in (f.get("per") or {}).items():
            if (x or {}).get("standing") != "limited by the analyzer":
                continue
            of = x.get("limitOf")
            t = texts.get((f["id"], "" if c == "LR" else c), "")
            if of == "noise":
                assert "the analyzer's noise is part of this figure" in t, (f["id"], t)    # never a guess
            seen += bool(of)
        if f["card"] and f["said"].get("standing") == "limited by the analyzer":
            assert f["said"]["words"].startswith("limited by the analyzer's own "), f["said"]
            assert f["said"]["standing"] == "limited by the analyzer"                      # the standing itself as it was
    assert seen


# -- E. evidence tables -------------------------------------------------------------------------------------------------------

SIGNED = re.compile(r"^(?:[+−]\d+\.\d+|0\.0+)(?: dB\S*)?$")


@pytest.mark.parametrize("name", ("a", "c"))
def test_evidence_is_signed_figures_under_plain_headers_one_number_of_decimals_a_column(name):
    p = present(name)
    heads = set()
    for k in p["checks"]:
        ev = k.get("evidence") or {}
        head, rows = ev.get("head") or [], ev.get("rows") or []
        heads |= set(head)
        for i, h in enumerate(head):
            col = [str(r[i]) for r in rows if isinstance(r[i], str) and r[i] not in ("—", "")]
            if " vs " in h or h == "Difference":
                assert all(SIGNED.match(v) for v in col), (k["name"], h, col[:4])
            decs = {len(m.group(1)) for v in col for m in [re.search(r"\d\.(\d+)", v)] if m}
            if len(col) > 1 and re.search(r"\d", "".join(col)) and all(re.search(r"\d", v) for v in col):
                assert len(decs) <= 1, (k["name"], h, col[:6])
            assert "over" not in h.lower() or not any(SIGNED.match(v) for v in col), (k["name"], h)
    assert not heads & {"One method", "The other", "Lines and noise", "Raw capture", "Over the noise"}, heads
    assert "Difference vs noise" in heads


def test_the_range_comparison_names_both_input_ranges_and_the_amount_a_difference_needs():
    p = present("a")
    r = next(r for r in p["checkTable"]["tone"] if r["family"] == "ranges")
    assert r["hover"].find("the analyzer's") >= 0 and "input range" in r["hover"]
    cell = next(c for c in r["cells"].values() if c["label"] == "inconclusive")
    assert re.search(r"[+]\d+\.\d dB over its own noise", cell["whyWords"]), cell["whyWords"]
    assert re.fullmatch(r"Read on the analyzer's [+−]?\d+ dBV input range and again on its [+−]?\d+ dBV range\.", cell["compared"]), cell


def test_a_continuity_finding_is_short_with_the_whole_of_it_on_demand():
    p = present("a")
    k = next(k for k in p["checks"] if k["family"] == "continuity" and (k.get("evidence") or {}).get("rows"))
    found = [r[3] for r in k["evidence"]["rows"]]
    for x in found:
        text = x["text"] if isinstance(x, dict) else x
        assert len(text) <= 80, text
    assert any(isinstance(x, dict) and len(x["more"]) > len(x["text"]) for x in found)


# -- G. Every reading ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ("a", "d"))
def test_every_reading_says_a_shared_caveat_once_above_and_no_clause_or_page_numbers(name):
    p = present(name)
    shared = p["recordShared"]
    assert shared and all(x["count"] >= PR.HOIST_MIN for x in shared)
    deps = [r[1] for s in p["record"] for r in s["rows"] if str(r[0]).strip() == "departs from"]
    for x in shared:
        if x["text"].startswith("Departs from "):
            assert x["text"][len("Departs from "):] not in deps
    words = json.dumps([p["record"], shared], ensure_ascii=False)
    assert not re.search(r"\[[A-Z][^\]]*p\.\s?\d|\(\d+\.\d+ (?:reads|item)|AES17 \d+\.\d", words), re.findall(r".{30}(?:p\.\d|reads 2).{10}", words)[:3]
    assert "removed bins" not in words and "out of band beside" not in words


# -- H. the other words of the page ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", UX)
def test_none_of_the_words_a_person_cannot_read_cold_is_shown(name):
    p = present(name)
    words = json.dumps({k: p.get(k) for k in ("checkTable", "notices", "flags", "line", "views", "figures")}, ensure_ascii=False)
    for bad in ("Remainder floor", "relative to an unverified input", "% distortion", "reservation", "Lines and noise",
                "Range consistency", "said above"):
        assert bad not in words, (name, bad)
    for f, src in JS.items():
        for bad in ("A DAC fed codes", "as they always have", "nobody is asked", "no reading is read from it",
                    "! reservation", "'remainder floor and fitted lines"):
            assert bad not in src, (f, bad)


def test_the_presentation_changes_no_stored_field_of_the_run():
    for name in UX:
        rec = ux(name)
        before = json.dumps(rec, sort_keys=True)
        PR.present("thd", got_of(rec))
        assert json.dumps(rec, sort_keys=True) == before, name
