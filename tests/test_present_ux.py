"""Level & distortion as a person at the bench reads it, from the presentation of six runs (tests/fixtures/present/
make_ux_fixtures.py): a DAC from test files with a failed continuity check and a characterisation that does not reach
every reading (a); the same with none (b); the same with nothing wrong (c); case a as 0.8.0 kept it, reopened (d); an
analogue run whose input clipped (e); a DAC whose two channels stand differently (f).

What is tested: one notice per cause, failed first, short, never a list, and no more of them for more tones; checks
counted as checks, each at its producer's scope; the run's flag its worst; a card's standing once and its reason in a
few words; "cannot tell" never said; a run kept before reasons were recorded says so and never prints its long words."""
from __future__ import annotations

import copy
import gzip
import json
import re
from pathlib import Path

import pytest

from app import present as PR
from dac import names as NM

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
UX = ("a", "b", "c", "d", "e", "f")


def ux(name: str) -> dict:
    with gzip.open(HERE / f"ux_{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def got_of(rec: dict) -> dict:
    return {"results": rec["results"], "verdict": rec.get("verdict"), "runId": rec.get("id") or "r0001",
            "created": rec.get("created"), "own": rec.get("own")}


def present(name: str) -> dict:
    return PR.present("thd", got_of(ux(name)))


def _shown_words(p: dict):
    """Every string the page may print of the checks, the notices and the cards (never an id or a key)."""
    keep = ("id", "family", "stimulus", "part", "reason", "label", "tile", "measurement", "runId", "created", "source",
            "check", "cause", "action", "members", "rows", "affects", "bears", "kind", "scope", "unit", "severity", "verdict",
            "symbol", "standing")
    def walk(v, k=""):
        if isinstance(v, str):
            if k not in keep:
                yield v
        elif isinstance(v, dict):
            for kk, x in v.items():
                if kk in ("stored", "record"):         # a saved run's kept words: behind a control; the record: below
                    continue
                yield from walk(x, kk)
        elif isinstance(v, list):
            for x in v:
                yield from walk(x, k)
    for part in ("checkTable", "notices", "flags", "checks", "line"):
        yield from walk(p.get(part))
    for f in p.get("figures") or []:
        yield from walk(f.get("said"))


@pytest.mark.parametrize("name", UX)
def test_a_notice_says_one_cause_shortly_with_no_list_and_failed_first(name):
    p = present(name)
    ns = p["notices"]
    for n in ns:
        assert len(n["text"]) <= PR.NOTICE_MAX, n["text"]
        listed = len(re.findall(r"[;,] ", n["text"]))
        assert listed <= 3, n["text"]
        assert "cannot tell" not in n["text"]
    levels = [n["level"] for n in ns]
    assert levels == sorted(levels, key=lambda x: 0 if x == "bad" else 1), levels
    assert len({n["id"] for n in ns}) == len(ns)                        # one per cause (each failed check its own)
    # no notice repeats a check's words: its rows say what they say, the notice the consequence and what to do
    words = {w for k in p["checks"] for w in [(k.get("evidence") or {}).get("words") or ""] if len(w) > 40}
    assert not any(w in n["text"] or n["text"] in w for n in ns for w in words)


def test_the_owner_s_case_says_the_failure_and_the_characterisation_each_once():
    p = present("a")
    causes = [n["cause"] for n in p["notices"]]
    assert causes[:2] == ["failed", "characterisation"], causes
    # (what was found, where: changed on purpose, the check's name said nothing of what broke)
    assert p["notices"][0]["text"].startswith("A dropout at 0 dBFS on the +18 dBV range: a splice in the samples")
    assert p["notices"][1]["action"] == "characterise"
    assert [f["level"] for f in p["flags"]] == ["bad", "warn"]
    # (the record that broke is named whole: changed on purpose, "at 0 dBFS" said the tone's readings had failed)
    assert p["flags"][0]["text"] == "A dropout at 0 dBFS on the +18 dBV range" and re.fullmatch(r"\d+ readings not judged", p["flags"][1]["text"])
    b = present("b")
    # ("no usable characterisation": changed on purpose, the run may have had one out of date or for other inputs)
    # (0.39.0, C4: "not judged" has one reason, said one way: the sentence reworded on purpose, its button kept)
    assert any(n["cause"] == "characterisation" and n["text"].endswith("not judged: the analyzer's characterisation has no figure for them.")
               and n["action"] == "characterise" for n in b["notices"])
    c = present("c")
    assert not any(n["level"] == "bad" for n in c["notices"]) and not any(f["level"] == "bad" for f in c["flags"])


def test_more_tones_add_no_notice():
    """Five tones and twenty: the same causes, the same notices (only where they are said can differ)."""
    rec = ux("a")
    big = copy.deepcopy(rec)
    d = big["results"]["dac"]
    tests = d["record"]["testLevels"]
    sig = d["record"].get("signals") or {}
    for i in range(15):                        # fifteen more tones, each checked as t20 was
        name = f"t{30 + i}"
        tests[name] = dict(tests["t20"], level=-30.0 - i, levelRe=-29.0 - i)
        if "t20" in sig:
            sig[name] = copy.deepcopy(sig["t20"])
        for p in d["results"]:
            for k in list(p.get("checks") or []):
                if re.search(r"\bt20\b", k["name"]):
                    k2 = copy.deepcopy(k)
                    k2["name"] = re.sub(r"\bt20\b", name, k["name"])
                    k2.pop("evidence", None)
                    p["checks"].append(k2)
    five, twenty = PR.present("thd", got_of(rec)), PR.present("thd", got_of(big))
    assert len(twenty["checkTable"]["columns"]) == len(five["checkTable"]["columns"]) + 15
    assert [n["cause"] for n in twenty["notices"]] == [n["cause"] for n in five["notices"]]
    assert sum(twenty["checkTable"]["counts"].values()) == sum(five["checkTable"]["counts"].values())   # checks, not tones


@pytest.mark.parametrize("name", UX)
def test_checks_are_counted_as_checks_each_at_its_producer_s_scope(name):
    p = present(name)
    t = p["checkTable"]
    rows = t["run"] + t["tone"]
    assert sum(t["counts"].values()) == len(rows) and len({r["name"] for r in rows}) == len(rows)
    assert NM.UNKNOWN_CHECK not in {r["name"] for r in rows}, name
    for r in t["tone"]:
        assert all(k in {c["id"] for c in t["columns"]} for k in r["cells"])
        assert NM.scope(r["family"]) == "tone"
    for r in t["run"]:
        scopes = {k["scope"] for k in p["checks"] if k["id"] in r["members"]}
        assert t["flat"] or scopes <= {"run", "channel"}, (name, r["name"], scopes)
    if name in ("e",):
        assert t["flat"] and not t["tone"]                                 # one tone: one table
    # what needs the person first: every failed row before every other, in both tables
    for rs in (t["run"], t["tone"]):
        labels = [r["label"] for r in rs]
        assert labels == sorted(labels, key=lambda x: 0 if x == "failed" else 1)


@pytest.mark.parametrize("name", UX)
def test_cannot_tell_is_never_said(name):
    p = present(name)
    bad = [w for w in _shown_words(p) if re.search(r"\bcannot tell\b", w, re.I)]
    assert not bad, bad[:3]


@pytest.mark.parametrize("name", UX)
def test_a_card_says_its_standing_once_and_its_reason_in_a_few_words(name):
    p = present(name)
    for f in p["figures"]:
        if not f["card"]:
            continue
        s = f["said"]
        assert len(s["reason"].split()) <= PR.CARD_WORDS, (f["id"], s["reason"])
        words = {c: (x or {}).get("standing") for c, x in f["per"].items()}
        if len({w for w in words.values()}) == 1:
            assert s["per"] is None and s["standing"] == next(iter(words.values()))
        else:
            assert s["standing"] is None and s["per"] == words


def test_two_channels_that_stand_differently_keep_each_its_own_and_a_bound_beside_a_figure():
    p = present("f")
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert thdn["said"]["standing"] is None and len(set(thdn["said"]["per"].values())) == 2
    # a harmonic read on one channel, a bound on the other: each cell keeps its own sign
    h = [f for f in p["figures"] if re.fullmatch(r"h\d", f["id"]) and {(x or {}).get("bound") for x in f["per"].values()} == {None, "<"}]
    assert h, [(f["id"], {c: (x or {}).get("text") for c, x in f["per"].items()}) for f in p["figures"] if f["id"].startswith("h")]


def test_a_run_kept_before_reasons_says_reason_not_recorded_and_never_prints_its_long_words():
    p = present("d")
    rows = p["checkTable"]["run"] + p["checkTable"]["tone"]
    assert any(r["labelWord"] == NM.NOT_RECORDED for r in rows)
    for k in p["checks"]:
        ev = k.get("evidence") or {}
        w = ev.get("words") or ""
        # printed words are a sentence or two, never a list: a long one with items listed is kept behind a control
        assert len(w) <= NM.SHORT_WORDS or (len(w) <= 3 * NM.SHORT_WORDS and len(re.findall(r"; |, ", w)) < 3), w[:120]
        if ev.get("stored"):
            assert not ev.get("rows"), k["name"]                         # where rows say it, the rows; else behind a control
    own = next(k for k in p["checks"] if k["family"] == "own")
    assert own["evidence"]["rows"] and not own["evidence"].get("words") and not own["evidence"].get("stored")


def test_the_run_s_flags_are_stored_as_found_and_shown_worst_first():
    """Changed on purpose: the stored flags are as the run found them (as 0.8.0 kept them); what shows them ranks a
    copy. A run whose first flag is a reservation shows its failure first."""
    from app import engine as E
    res = copy.deepcopy(ux("a")["results"])
    res["checks"] = [{"level": "warn", "text": "A reservation found first."}, {"level": "bad", "text": "A failure found later."}]
    flags = E.run_flags("thd", res)
    assert [f["level"] for f in flags[:2]] == ["warn", "bad"]
    assert E.ranked_flags(flags)[0]["text"] == "A failure found later." and flags[0]["text"] == "A reservation found first."


@pytest.mark.parametrize("name", ("a", "d"))
def test_every_reading_and_the_report_say_a_check_shortly_and_its_members_as_rows(name):
    """The record ("Every reading", the PDF's readings table, the CSV's sections) and the report's checks: a check's
    words a short sentence (a run kept before: counted from its figures), the figures that fell short rows of their own;
    no list of readings in a sentence anywhere."""
    from app import dacviews as DV
    from app import report as RP
    res = ux(name)["results"]
    rows = [r for b in DV.report_section(res) for r in b["rows"]] + [[x] for x in RP._check_lines(res)]
    listed = re.compile(r"(?:\([LR]\)[^;]*; ){3,}")
    for r in rows:
        for cell in r:
            assert not listed.search(str(cell)), str(cell)[:200]
            assert "cannot tell" not in str(cell).lower(), str(cell)[:200]
    # (its name changed on purpose: the check is named by what it does)
    own = [r for r in rows if str(r[0]) == "Analyzer's share of each reading"]
    # its figures counted by standing (changed on purpose: "N of M are not three times clear" counted unjudged figures)
    assert own and len(own[0][1]) <= 200 and re.search(r"Of \d+ figures beside the analyzer's own[:,] \d+ ", own[0][1]), own
    sub = rows[rows.index(own[0]) + 1:]
    assert sub and str(sub[0][0]).startswith("    ")                      # what fell short: a row each
    assert len(RP._check_lines(res)) < 10                                  # never a line for each reading's standing


def test_every_figure_of_the_analyzer_s_own_margin_is_named():
    p = present("a")
    own = next(k for k in p["checks"] if k["family"] == "own")
    assert own["evidence"]["rows"] and not any(r[0].startswith("a reading of this run") for r in own["evidence"]["rows"])


def test_the_no_dropouts_evidence_is_one_record_a_row_failed_first_then_inconclusive_then_as_played():
    """The window's table of the continuity check (evidence.shown) gives each record a row of its own: its tone, the
    input range it was read on as the run recorded it, the channels, the result, its own smallest slip (one decimal)
    and what was found; what programs read (evidence.head and rows) keeps its merged rows."""
    p = present("a")
    k = next(k for k in p["checks"] if k.get("family") == "continuity" and (k.get("evidence") or {}).get("shown"))
    sh = k["evidence"]["shown"]
    assert sh["head"] == ["Tone", "Input range", "Channel", "Result", "Smallest slip it could show", "What was found"] and sh["numeric"] == [4]
    rows = sh["rows"]
    assert len(rows) == 17 and len(sh["more"]) == 17
    marks = [r[3][0] for r in rows]
    assert marks[0] == "✗" and marks == sorted(marks, key=lambda m: {"✗": 0, "?": 1}.get(m, 2))
    assert all(re.fullmatch(r"[+−]?\d+ dBV(, repeat)?|the next range up|repeat|not recorded", r[1]) for r in rows), [r[1] for r in rows]
    assert all(r[4] == "—" or re.fullmatch(r"\d+\.\d (ns|µs|ms)", r[4]) for r in rows), [r[4] for r in rows]
    assert not any("; " in r[0] for r in rows)                        # never two records in one row
    # a dash where a record has no smallest slip says why when pointed at: a record that failed was not worked out
    tips = sh["tips"]
    assert len(tips) == 17
    for r, t in zip(rows, tips):
        assert (t or {}).get("4") == (None if r[4] != "—" else "Not worked out for a record that failed" if r[3].startswith("✗")
                                       else "Not worked out for this record"), (r, t)
    assert any(r[4] == "—" and r[3].startswith("✗") for r in rows)
