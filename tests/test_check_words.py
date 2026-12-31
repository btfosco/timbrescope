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
        for o in (old if isinstance(old, tuple) else (old,)):      # (a check renamed twice: each earlier name, 0.17.1)
            assert o in text, (fam, o)
    assert "run_checks" in HELP and "table" not in HELP["run_checks"]          # (its two paragraphs: the names are each topic's)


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

OLD_CELLS = ("in noise", "clock not timed", "read by periods", "analyzer's share", "a bound", "said above", "see the notice above",
             "clock not found", "no lines to compare", "under the noise")


def test_every_reason_s_cell_reads_cold_and_has_a_hover_line():
    for code, r in NM.REASONS.items():
        assert 0 < len(r["cell"]) <= NM.CELL_MAX and r["cell"] not in OLD_CELLS, (code, r["cell"])
        assert r["tip"] and len(r["tip"].split()) <= NM.HOVER_MAX, (code, r["tip"])
        assert not re.search(r"\bpilots?\b|\bthe block check\b", r["cell"] + r["tip"]), (code, r)
    for k, tip in NM.LABEL_TIPS.items():
        assert len(tip.split()) <= NM.HOVER_MAX, k


def test_the_checks_line_names_what_failed_where_and_the_why_cell_gives_the_short_reason():
    p = present("a")
    assert p["checkTable"]["failedNames"] == ["A dropout at 0 dBFS on the +18 dBV range"]          # (by its fault: 0.11.0; one record, one dropout: 0.13.0)
    js = JS["present.js"]
    assert "(above)" not in js and "said above" not in js and "see the notice above" not in js
    r = next(r for r in p["checkTable"]["run"] if r["label"] == "failed")
    assert r["whyWords"] and r["whyWords"] not in p["notices"][0]["text"]
    e = present("e")
    assert e["checkTable"]["notedNames"]                                  # "1 noted: <its name>"


def test_two_failed_tones_of_one_check_are_said_as_two_places_and_two_of_one_name_are_both_kept():
    rec = copy.deepcopy(ux("c"))
    for q in rec["results"]["dac"]["results"]:
        for k in q.get("checks") or []:
            if k["name"].startswith("K5 two methods (THD+N, t0)") or k["name"].startswith("K5 two methods (THD+N, t1)"):
                k["word"], k["reason"] = "failed", "disagree"
    p = PR.present("thd", got_of(rec))
    assert any(re.search(r"at 0 dBFS and −1 dBFS|at −1 dBFS and 0 dBFS", n) for n in p["checkTable"]["failedNames"]), p["checkTable"]["failedNames"]
    # the staircase's left and right: one procedure, one name, two checks; the failed one is never dropped
    rec = copy.deepcopy(ux("c"))
    q = rec["results"]["dac"]["results"][0]
    q.setdefault("checks", []).extend([
        {"name": "staircase monotonic", "word": "confirmed", "detail": "L: monotonic.", "figures": {"channel": "L"}},
        {"name": "staircase monotonic", "word": "failed", "detail": "R: not monotonic.", "figures": {"channel": "R"}}])
    p = PR.present("thd", got_of(rec))
    st = [k for k in p["checks"] if k["family"] == "staircase"]
    assert len(st) == 2 and any(k["verdict"] == "failed" for k in st)
    assert any(r["family"] == "staircase" and r["label"] == "failed" for r in p["checkTable"]["run"])


# -- S. nothing stored and nothing a program reads changes -------------------------------------------------------------------

def _names_090():
    """dac/names.py as 0.9.0 had it, from the repository's history (None where the history is not at hand)."""
    import subprocess
    import types
    try:
        src = subprocess.run(["git", "show", "v0.9.0:dac/names.py"], cwd=Path(__file__).resolve().parents[1],
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if src.returncode != 0:
        return None
    mod = types.ModuleType("dac._names_090")
    mod.__package__ = "dac"
    exec(compile(src.stdout, "names_090.py", "exec"), mod.__dict__)
    return mod


def test_a_freshly_stamped_check_stores_what_0_9_0_stored():
    old = _names_090()
    if old is None:
        pytest.skip("the history of 0.9.0 is not at hand")
    from types import SimpleNamespace
    from dac import model as DM
    checks = [("K2 two ranges (t1)", {"channels": {"L": {"harmonics": {"2": {"difference": {"dbc": -150.0, "overNoiseDb": -1.0}}}}}}),
              ("K1 the analyzer's own figure", {"standings": {"thdnRemovedBins:t1|L": "not judged", "k1Thdn:t1|R": "bound"}}),
              ("continuity", {"parts": {"t1": {"flags": []}}, "checked": ["t1"]}), ("level", {}), ("K8 power and vector averages (t1)", {})]
    for name, figs in checks:
        made = []
        for mod in (NM, old):
            k = DM.PathCheck(name, "cannot tell", "words", copy.deepcopy(figs))
            res = SimpleNamespace(readings=[], series=[], checks=[k], record={"parts": {"t1": {}}}, procedure="checks.x")
            inp = SimpleNamespace(parts={"t1": SimpleNamespace(spec=SimpleNamespace(level=-1.0, freq=997.0, fmt="pcm", kind="sine"))},
                                  l1_dbfs=0.0)
            mod.stamp(res, inp)
            made.append(json.dumps(k.evidence, sort_keys=True, ensure_ascii=False))
        assert made[0] == made[1], (name, made)


@pytest.mark.parametrize("name", UX)
def test_the_presentation_s_existing_keys_keep_their_types_and_the_record_keeps_its_caveats(name):
    p = present(name)
    for k in p["checks"]:
        for r in (k.get("evidence") or {}).get("rows") or []:
            assert all(isinstance(x, str) for x in r), (k["name"], r)
    if p["source"] == "dac":
        rec = PR.hoist_shared(copy.deepcopy(p["record"]))[0]
        assert rec == p["record"]                                          # hoisted only for the eye
        deps = [r[1] for s in p["record"] for r in s["rows"] if str(r[0]).strip() == "departs from"]
        for x in p["recordShared"]:
            if x["kind"] == "departure":
                assert x["raw"] in deps                                    # still where it was in the data


def test_a_hoisted_line_counts_readings_not_notes():
    rec = [{"title": "T", "rows": [["A", "1", "2"]],
            "notes": ["A (left): the same long caveat said of every note here; x", "A (left): the same long caveat said of "
                      "every note here; y", "A (left): the same long caveat said of every note here; z",
                      "A (left): the same long caveat said of every note here; w"]}]
    assert not [x for x in PR.hoist_shared(rec)[1] if x["kind"] == "clause"]                   # one reading, four notes
    rec[0]["notes"] = [f"R{i} (left): the same long caveat said of every note here" for i in range(4)]
    got = [x for x in PR.hoist_shared(rec)[1] if x["kind"] == "clause"]
    assert got and got[0]["count"] == 4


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


def test_a_failed_stream_says_what_was_found_where_what_it_touches_and_the_first_step():
    p = present("a")
    n = p["notices"][0]
    assert n["cause"] == "failed" and len(n["text"]) <= PR.NOTICE_MAX
    t = n["text"]
    # what was seen in that record, named by its tone and the analyzer input range it was read on
    assert t.startswith("A dropout at 0 dBFS on the +18 dBV range: a splice in the samples"), t      # (one name: 0.11.0)
    assert not re.search(r"\b(Samples lost|Dropout found|the player)\b", t), t
    # the readings that hold that record, counted as "Every reading" counts them: a reading a channel
    # (changed on purpose: it counted each channel, 36 beside the record's 18)
    assert "36 readings use this record; they are kept; their notes say so." in t, t
    assert "Measure again" in t
    r = next(r for r in p["checkTable"]["run"] if r["label"] == "failed")
    assert "does not show which of them" in r["do"] and "cable" in r["do"]
    # the notice never names a different list from its row's: shorter, or the same
    look = re.search(r"check (.*)\.$", t)
    assert not look or look.group(1) in r["do"], (t, r["do"])
    assert p["flags"][0]["text"] == "A dropout at 0 dBFS on the +18 dBV range"
    # what played the signal, from the run's own record of its route
    for route, player, device, want in (("Test files", "I play them", None, "the device the files were played on"),
                                        ("Audio device", None, "Desk DAC", "Desk DAC"),
                                        ("Analyzer outputs", None, None, "the analyzer's output")):
        q = _with_route(ux("a"), route, player=player, device=device)
        assert want in next(r for r in q["checkTable"]["run"] if r["label"] == "failed")["do"], route


def test_the_readings_a_failed_record_touches_are_counted_for_that_record_and_both_kinds_said():
    p = PR._touched(ux("a")["results"], ["t0 one range up"])
    assert p == {"withheld": 0, "flagged": 36}                     # a reading a channel, as Every reading marks and counts them
    assert PR._touched(ux("a")["results"], ["t1"]) == {"withheld": 0, "flagged": 0}


# the reasons about a player that converts the files (Player conversion, issue 7): there the player is the thing named
CONVERTING_PLAYER = ("image-filtered", "player-converts", "player-tones", "dsd-hiss")


@pytest.mark.parametrize("name", UX)
def test_no_role_word_where_a_thing_can_be_named(name):
    p = present(name)
    words = [n["text"] for n in p["notices"]] + [r["do"] for r in p["checkTable"]["run"] + p["checkTable"]["tone"]]
    assert not any(re.search(r"\bthe player\b", w, re.I) for w in words), words
    assert not any(re.search(r"\bthe player\b", r["do"] + r["why"] + r["tip"], re.I) for code, r in NM.REASONS.items()
                   if code not in CONVERTING_PLAYER)
    assert "the player" not in NM.said_words("The response follows 50/15 µs de-emphasis (1 kHz): the player applies it.")


def test_the_characterisation_notice_gives_its_cause_as_the_run_recorded_it_with_the_analyzer_named():
    a, b, f = present("a"), present("b"), present("f")
    na = next(n for n in a["notices"] if n["cause"] == "characterisation")
    nb = next(n for n in b["notices"] if n["cause"] == "characterisation")
    nf = next(n for n in f["notices"] if n["cause"] == "characterisation")
    assert nb["text"] == "90 readings not judged: the analyzer's characterisation has no figure for them.", nb
    assert na["text"] == "36 readings not judged: the analyzer is characterised only to 8 dB under its input range's top.", na
    # where not every reading not judged was held from a quieter tone, the cause is said plainly; a characterisation saved
    # and used, characterising again gives none of them, and no button offers it (0.39.0, fix 2 item 18)
    assert nf["text"].endswith("no figure for them in the saved characterisation, and characterising again gives none."), nf
    assert nf["action"] is None and nb["action"] == "characterise", (nf, nb)
    own = next(r for r in a["checkTable"]["run"] if r["family"] == "own")
    assert own["whyWords"] == "The analyzer is characterised only to 8 dB under its input range's top."
    pol = next(f for f in a["figures"] if f["id"] == "polarityTwoTone")
    assert pol["said"]["reason"] == "analyzer input's polarity unverified"            # never "not checked"


# -- D. a standing names what limits it -------------------------------------------------------------------------------------

def test_a_pill_names_the_analyzer_s_figure_only_by_the_reading_it_limits():
    assert PR.limit_of({"key": "dynamicRange", "standing": {"word": "limited by the analyzer", "text": "anything"}}) == "noise"
    assert PR.limit_of({"key": "thdn", "standing": {"word": "limited by the analyzer", "text": "x"}}) == "THD+N"
    # a harmonic held against the larger of the range difference and the loopback: no figure named
    assert PR.limit_of({"key": "k2Harmonic:h2:t1", "standing": {"word": "limited by the analyzer",
                                                               "text": "the analyzer in loopback"}}) is None
    p = present("a")
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert thdn["said"]["words"] == "limited by the analyzer's own THD+N"
    assert thdn["said"]["standing"] == "limited by the analyzer"                              # the standing itself as it was


# -- E. evidence tables -------------------------------------------------------------------------------------------------------

SIGNED = re.compile(r"^(?:[+−]\d+\.\d+|0\.0+)(?: dB\S*)?$")


@pytest.mark.parametrize("name", ("a", "c"))
def test_the_window_s_tables_are_signed_figures_under_plain_headers_one_number_of_decimals_a_column(name):
    p = present(name)
    heads = set()
    for k in p["checks"]:
        sh = (k.get("evidence") or {}).get("shown") or {}
        head, rows = sh.get("head") or [], sh.get("rows") or []
        heads |= set(head)
        for i, h in enumerate(head):
            col = [str(r[i]) for r in rows if r[i] not in ("—", "")]
            if " vs " in h or h == "Difference":
                assert all(SIGNED.match(v) for v in col), (k["name"], h, col[:4])
            if i in (sh.get("numeric") or []) and col:
                decs = {len(m.group(1)) if m else 0 for v in col for m in [re.search(r"\d(?:\.(\d+))", v)]}
                assert len(decs) <= 1, (k["name"], h, col[:6])
    assert not heads & {"One method", "The other", "Lines and noise", "Raw capture", "Over the noise"}, heads
    assert {"Difference vs noise", "Smallest slip it could show"} <= heads


def test_the_range_comparison_names_both_input_ranges_and_the_threshold_that_decided():
    p = present("a")
    r = next(r for r in p["checkTable"]["tone"] if r["family"] == "ranges")
    assert "the analyzer's" in r["hover"] and "input range" in r["hover"]
    # (nothing over the noise is a quiet outcome since 0.27.0: noted, in its own words)
    cell = next(c for c in r["cells"].values() if c["label"] == "noted")
    assert cell["whyWords"] == "No harmonic stood above the noise, so there was nothing to compare."
    assert re.fullmatch(r"Read on the analyzer's [+−]?\d+ dBV input range and again on its [+−]?\d+ dBV range\.", cell["compared"]), cell


def test_a_continuity_finding_is_short_with_its_figure_apart_and_the_whole_on_demand():
    p = present("a")
    k = next(k for k in p["checks"] if k["family"] == "continuity" and (k.get("evidence") or {}).get("shown"))
    sh = k["evidence"]["shown"]
    # (a record a row: its tone and the range it was read on in two columns of their own; changed on purpose)
    assert sh["head"][4] == "Smallest slip it could show"
    for r, more in zip(sh["rows"], sh["more"]):
        assert len(r[5]) <= 140 and not re.search(r"\bpilots?\b|\bthe block check\b|sees slips", r[5]), r
        assert r[0].count("one range up") == 0 and r[0].count("read again") == 0, r[0]
        if r[3].endswith("confirmed"):
            assert re.fullmatch(r"\d+\.\d (?:ns|µs|ms)", r[4]) and more is None, (r, more)
    assert NM.short_finding("timing: repeated twice (R)") == "timing: repeated twice (R)"     # unknown: kept whole


# -- G. Every reading ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ("a", "d"))
def test_every_reading_says_a_shared_caveat_once_and_no_clause_or_page_numbers_and_lists_as_their_ends(name):
    p = present(name)
    shared = p["recordShared"]
    assert shared and all(x["count"] >= PR.HOIST_MIN for x in shared)
    words = json.dumps([p["record"], shared], ensure_ascii=False)
    assert not re.search(r"\[[A-Z][^\]]*p\.\s?\d|\(\d+\.\d+ (?:reads|item)|AES17 \d+\.\d", words)
    assert not re.search(r"\b2, 3, 4, 5\b", " ".join(x["text"] for x in shared))
    js = JS["present.js"]
    assert "Applies to several readings" in js and "Said once for many readings" not in js


# -- H. the other words of the page ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", UX)
def test_none_of_the_words_a_person_cannot_read_cold_is_shown(name):
    p = present(name)
    words = json.dumps({k: p.get(k) for k in ("checkTable", "notices", "flags", "line", "views")}, ensure_ascii=False)
    for bad in ("Remainder floor", "relative to an unverified input", "% distortion", "reservation", "Lines and noise",
                "Range consistency", "said above", "Dropout found", "Samples lost"):
        assert bad not in words, (name, bad)
    for f in p["figures"]:
        assert "relative to an unverified input" not in json.dumps(f["said"], ensure_ascii=False)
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


# -- the closing patch: what programs read, and what is true for every run --------------------------------------------------

def test_a_row_s_at_stays_the_record_s_code_and_its_words_are_beside_it():
    p = present("a")
    r = next(r for r in p["checkTable"]["run"] if r["family"] == "continuity")
    assert r["at"] == ["t0 one range up"] and r["atNames"] == ["0 dBFS on the +18 dBV range"]
    # a member said by its failed sibling stays a member of the row
    quiet = [k["id"] for k in p["checks"] if k.get("quiet")]
    assert quiet and set(quiet) <= set(r["members"])


def test_the_checks_line_counts_its_failed_rows_and_names_the_first_two():
    """(Changed on purpose in 0.11.0's fix round: the line counts the rows of the table as shown, one rule for every
    count, said in its hover; two failed members of one row are one failed row.)"""
    rec = copy.deepcopy(ux("c"))
    q = rec["results"]["dac"]["results"][0]
    q.setdefault("checks", []).extend([
        {"name": "staircase monotonic", "word": "failed", "detail": "L: not monotonic.", "figures": {"channel": "L"}},
        {"name": "staircase monotonic", "word": "failed", "detail": "R: not monotonic.", "figures": {"channel": "R"}}])
    p = PR.present("thd", got_of(rec))
    t = p["checkTable"]
    assert t["failedCount"] == 1 and t["failedNames"] == ["Monotonicity failed"]
    js = JS["present.js"]
    assert "' and ' + (which.length - 2) + ' more'" in js and "t.failedCount" in js


def test_one_capture_named_two_ways_is_one_record_and_records_that_differ_leave_the_kind_to_the_rows():
    got = got_of(ux("a"))
    res = copy.deepcopy(got["results"])
    res["checks"] = [c for c in res["checks"] if c.get("id") != "stream.glitch"] + [
        {"level": "bad", "id": "stream.slip", "outcome": "failed", "reason": "slip", "affects": ["*"], "part": "t0",
         "text": "A slip in the stream (7.3) was found in the record of t0, one range up: block 5. The readings that depend "
                 "on it are withheld."}]
    for k in [k for q in res["dac"]["results"] for k in q.get("checks") or [] if k["name"] == "continuity"]:
        k["reasons"] = {"t0 one range up": "flagged"}
    n = next(x for x in PR.present("thd", dict(got, results=res))["notices"] if x["level"] == "bad")
    assert "2 records" not in n["text"] and "at 0 dBFS on the +18 dBV range" in n["text"], n["text"]
    # a slip read again on the first range, named so by both producers: one record
    res2 = copy.deepcopy(res)
    res2["checks"][-1]["text"] = res2["checks"][-1]["text"].replace("t0, one range up", "t0, the first range read again")
    for k in [k for q in res2["dac"]["results"] for k in q.get("checks") or [] if k["name"] == "continuity"]:
        k["reasons"] = {"t0 read again": "flagged"}
    n2 = next(x for x in PR.present("thd", dict(got, results=res2))["notices"] if x["level"] == "bad")
    assert "2 records" not in n2["text"] and "0 dBFS, repeat" in n2["text"], n2["text"]
    # two records with different findings: the notice says the check failed, and leaves what was found to the rows
    res3 = copy.deepcopy(res)
    res3["checks"][-1]["text"] = res3["checks"][-1]["text"].replace("t0, one range up", "t1")
    res3["checks"][-1]["part"] = "t1"
    n3 = next(x for x in PR.present("thd", dict(got, results=res3))["notices"] if x["level"] == "bad")
    assert n3["text"].startswith("Dropouts in 2 records."), n3["text"]
    assert PR.present("thd", got)["notices"][0]["text"].startswith(
        "A dropout at 0 dBFS on the +18 dBV range: a splice in the samples. 36 readings use this record; they are kept; their notes say so.")


def test_the_two_ranges_cell_says_what_is_true_beside_its_table_and_thresholds_are_about():
    p = present("a")
    r = next(r for r in p["checkTable"]["tone"] if r["family"] == "ranges")
    cell = next(c for c in r["cells"].values() if c["label"] == "noted")      # (quiet since 0.27.0)
    assert cell["whyWords"] == "No harmonic stood above the noise, so there was nothing to compare."
    assert "not compared" not in json.dumps(p["checkTable"], ensure_ascii=False)
    for t in [v[1] for v in NM.FAMILIES.values()] + list(NM.INFO.values()) + [r["tip"] + r["why"] for r in NM.REASONS.values()]:
        assert not re.search(r"(?<!about )9\.5 dB", t), t
    assert "not judged or limited" in NM.INFO["own"]


def test_an_old_run_is_told_by_its_version_and_a_current_one_says_its_own_word():
    rec = copy.deepcopy(ux("c"))
    q = rec["results"]["dac"]["results"][0]
    q.setdefault("checks", []).append({"name": "readback", "word": "not shown", "detail": "No read-back on this route.", "figures": {}})
    now = PR.present("thd", dict(got_of(rec), appVersion="0.9.1"))
    r = next(r for r in now["checkTable"]["run"] if r["family"] == "readback")
    assert r["labelWord"] != NM.NOT_RECORDED and not any(n["cause"] == "unrecorded" for n in now["notices"])
    old = PR.present("thd", dict(got_of(rec), appVersion="0.8.0"))
    r = next(r for r in old["checkTable"]["run"] if r["family"] == "readback")
    assert r["labelWord"] == NM.NOT_RECORDED and any(n["cause"] == "unrecorded" for n in old["notices"])
    from app import report as RP
    res = copy.deepcopy(rec["results"])
    lines_now = RP._check_lines(res, False, "0.9.1")
    assert not any(NM.NOT_RECORDED in x for x in lines_now), lines_now
    assert NM.predates_reasons(None) and NM.predates_reasons("0.8.0") and not NM.predates_reasons("0.9.0")


def test_every_reading_says_the_flagged_record_as_the_notice_does_and_counts_it_the_same_way():
    """The note "Every reading" says once for the readings that hold the flagged record names it as the notice does (its
    tone and the range it was read on), says the stream check flagged it (never "the block check", never "no slip"
    beside the notice's slip or splice), and counts the readings as the notice does."""
    p = present("a")
    note = [x for x in p["recordShared"] if "holds the record" in x["text"].lower()]
    assert len(note) == 1, [x["text"] for x in p["recordShared"]]
    n = note[0]
    assert n["text"] == ("Holds the record of 0 dBFS on the +18 dBV range, which the stream check flagged: kept, "
                         "as what it found may be the device's"), n["text"]
    assert f"{n['count']} readings use this record" in p["notices"][0]["text"], (n["count"], p["notices"][0]["text"])
    for x in p["recordShared"] + [s for f in p["figures"] for sec in f.get("record") or [] for s in [{"text": t} for t in sec["notes"]]]:
        assert "block check" not in x["text"] and "no slip" not in x["text"], x["text"]


def test_a_failed_check_says_failed_or_its_finding_unless_its_name_is_the_fault():
    """A check named for a property ("Tone found", "Frequency stability") fails as "<name> failed", never by its name
    alone, which would say the opposite of what happened; a check named for the fault it looks for says what it found;
    only a check whose name today IS the fault ("Input clipped") is named alone: dac.names.FAULT_IS_NAME, one list, read
    by the notice's head (and so the run's flag) and the checks line alike."""
    names = {fam: v[0] for fam, v in NM.FAMILIES.items()}
    names.update({fam: name for fam, name, _ in list(NM.ANALOGUE.values()) + [NM.ANALOGUE_UNNAMED]})
    print("named by the fault:", sorted(names[f] for f in NM.FAULT_IS_NAME if f in names))
    assert not {"settled", "tone", "leakage"} & set(NM.FAULT_IS_NAME)
    props = {"Frequency stability", "Tone found", "Spectral leakage below noise", "Stream continuity", "Bit-perfect",
             "Monotonicity", "Channel identification", "DSD decoding"}
    assert not props & {names.get(f) for f in NM.FAULT_IS_NAME}
    bad = []
    for fam, name in names.items():
        r = {"family": fam, "name": name, "where": "", "label": "failed", "labelWord": "failed", "cell": "failed",
             "fault": None, "id": fam, "members": [], "do": "", "whyWords": ""}
        r["finding"] = PR.finding_of(r)
        for said in (PR.failed_head(r), PR.failed_line(r)):
            if not ("failed" in said or (r["finding"] and r["finding"] in said) or fam in NM.FAULT_IS_NAME):
                bad.append((fam, said))
    assert not bad, bad


def test_a_failed_check_named_for_a_fault_always_carries_its_finding_and_each_check_its_own():
    """A failed De-emphasis with no reason recorded still says what it found (its fault words, else "found") in a run's
    stored sentence of its path checks, and two checks of one name, one confirmed and one failed, each say their own."""
    from app import dacanalyse as DA
    from dac import model as DM
    said = DA._paths_words([DM.PathCheck("de-emphasis", "failed", "")])
    assert said == "In this run, failed: De-emphasis (de-emphasis applied).", said
    said = DA._paths_words([DM.PathCheck("de-emphasis", "confirmed", ""), DM.PathCheck("de-emphasis", "failed", "")])
    assert "confirmed: De-emphasis (none found)" in said and "failed: De-emphasis (de-emphasis applied)" in said, said


def test_what_a_new_run_stores_of_a_check_and_a_notice_s_id_are_as_0_23_0_gave_them():
    """A path check's stored evidence.name is the name 0.23.0 stored ("De-emphasis" for the check now "De-emphasis",
    before it "No de-emphasis applied"), and a failed check's notice keeps the id 0.23.0 gave it, from the check's name
    then: "failed:Left and right not swapped" for Channel identification (dac.names.NAMES_0_23, one place)."""
    assert NM.evidence_name("deemphasis") == "De-emphasis"
    assert NM.evidence_name("channels") == "Left and right"
    assert NM.notice_id("channels", "Channel identification") == "failed:Left and right not swapped"
    assert NM.notice_id("clipped", "Input clipped") == "failed:Input clipped"
    import gzip
    r = json.loads(gzip.open(ROOT / "tests" / "fixtures" / "present" / "check_dx_swap.json.gz").read())
    p = PR.present("dac", {"results": r["results"], "verdict": None, "runId": None, "own": None, "appVersion": "x"})
    ids = [n["id"] for n in p.get("notices") or [] if n["id"].startswith("failed:")]
    assert "failed:Left and right not swapped" in ids, ids
