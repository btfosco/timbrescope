"""The four pages only a DAC plays (Noise modulation, Out of band, Low-level signals, J-test and jitter) drawn from their
run's presentation (app/present_pages.py, the DAC-only part): their cards each a reading the run stored, said where it
was read; what they read band by band, tone by tone or line by line as rows of tables, a table's cell reading as its
card does; their checks named; their notices one a cause; nothing the page said before this version lost (each
headline reading, each path check's word, every row of the record); a saved run opened without its recording read; and
every sentence true of each run that can show it (a clean run, a stream that broke, the analyzer not characterised, a
run at 44.1 kHz and at 192 kHz, a DSD run). The fixtures are runs saved by 0.12.0 on the simulated analyzer."""
from __future__ import annotations

import copy
import math
import gzip
import json
import re
from pathlib import Path

import pytest

from app import present as PR
from app import present_pages as PP
from dac import names as NM

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
HELP = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
CLEAN = ("dc_nmod", "dc_oob", "dc_lowlevel", "dc_jtest")
RATES = ("dc_oob_44k", "dc_jtest_44k", "dc_oob_192k")
DSD = ("dc_oob_dsd", "dc_lowlevel_dsd")
BROKE = ("dx_nmod_drop", "dx_oob_drop", "dx_lowlevel_drop", "dx_jtest_drop", "dx_nmod_drop2", "dx_lowlevel_drop2", "dx_jtest_drop2")
NOCHAR = ("dx_nmod_nochar", "dx_oob_nochar", "dx_lowlevel_nochar", "dx_jtest_nochar")
ALL = tuple(n for n in CLEAN + RATES + DSD + BROKE + NOCHAR if (HERE / f"pages_{n}.json.gz").exists())


def rec(name: str) -> dict:
    with gzip.open(HERE / f"pages_{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def pres(name: str, r: dict = None) -> dict:
    r = r or rec(name)
    return PR.present(r["meas"], {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001",
                                  "created": r.get("created"), "appVersion": r.get("appVersion")})


def _words(p: dict):
    out = [n["text"] for n in p["notices"]] + [n["head"] for n in p["notices"]] + [f["text"] for f in p["flags"]]
    out += [p["line"]["head"], p["line"]["text"], p.get("stopped") or ""]
    for f in p["figures"]:
        out += [f["name"], f.get("hover") or "", (f.get("said") or {}).get("reason") or ""]
        out += [str((c or {}).get(k) or "") for c in f["per"].values() for k in ("text", "why", "where", "alt")]
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        out += [r["name"], r.get("cell") or "", r.get("whyWords") or "", r.get("do") or "", r.get("hover") or ""]
    for t in p.get("tables") or []:
        out += [t["title"], t.get("note") or "", t.get("empty") or ""] + [str(h) for h in t["head"]] + [str(c) for row in t["rows"] for c in row]
    out += [s["name"] for s in p["stimuli"]] + [v["name"] for v in p["views"]] + [s["title"] for s in p.get("record") or []]
    return [w for w in out if w]


def test_the_fixtures_are_there():
    assert set(CLEAN + BROKE) <= set(ALL), sorted(set(CLEAN + BROKE) - set(ALL))
    assert all(rec(n).get("appVersion") == "0.12.0" for n in ALL)                 # (saved by the version before this one)


# -- what each page is -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_each_page_presents_in_its_own_words_with_no_code_clause_or_file(name):
    p = pres(name)
    assert p["kind"] == "tables" and p["source"] == "dac" and p["measurement"] in PR.DAC_ONLY
    for f in p["figures"]:
        for c in f["per"].values():
            assert c.get("standing") in PR.STANDINGS + (None,), (f["id"], c)
    bad = [w for w in _words(p) if re.search(r"\b[KXS]\d{1,2}\b|\bAES17(?:-\d{4})? \d+\.\d|\(\d+\.\d+(?:\.\d+)?\)|\.wav\b|"
                                              r"\b(?:lowmod|image|sweep0|offset|hi|mid):[\w.-]|\bsigmod\b|\bL[12]\b|−0\.0+\b(?![\d.])|"
                                              r"\bNone\b|\bnan\b|digital zero, (?!dither alone)\w|…", w)]
    assert bad == [], (name, bad[:6])
    gone = {x["id"] for x in p["missing"]}
    cards = [f for f in p["figures"] if f["card"] and f["id"] not in gone]
    assert 1 <= len(cards) <= PP.CARDS_MOST <= 6, [f["id"] for f in cards]          # (two rows at 1280 by 800)
    assert len({f["name"] for f in p["figures"]}) == len(p["figures"])                # (each named apart from its neighbours)
    assert len({v["name"] for v in p["views"]}) == len(p["views"])
    assert len({s["name"] for s in p["stimuli"]}) == len(p["stimuli"]), [s["name"] for s in p["stimuli"]]


@pytest.mark.parametrize("name", ALL)
def test_every_card_has_a_hover_line_of_twelve_words_an_i_and_a_reason_of_a_few(name):
    p = pres(name)
    for f in p["figures"]:
        assert f.get("hover") and len(f["hover"].split()) <= 12, (f["id"], f.get("hover"))
        assert f.get("topic") in HELP, (f["id"], f.get("topic"))
        assert len(((f.get("said") or {}).get("reason") or "").split()) <= PR.CARD_WORDS, (f["id"], f["said"])
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        assert r["hover"] and len(r["hover"].split()) <= NM.HOVER_MAX and r["topic"] in HELP, r["name"]
        if r["label"] != "confirmed":
            assert r.get("whyWords") or r.get("cell"), r["name"]


def test_the_cards_are_what_each_page_reads():
    """The two readers' shared lists: a reading before a difference of readings, a band by its frequencies."""
    every = {n: pres(n) for n in CLEAN + DSD}
    names = {n: [f["name"] for f in p["figures"] if f["card"]] for n, p in every.items()}
    shown = {n: [f["name"] for f in p["figures"] if f["card"] and any((x or {}).get("value") is not None for x in f["per"].values())]
             for n, p in every.items()}
    assert names["dc_nmod"][:2] == ["Signal modulation noise, the loudest band", "Low-level noise modulation, the largest change"]
    assert shown["dc_oob"] == ["Out-of-band noise, digital zero", "Image products, the worst tone", "Largest image above the band",
                               "Stop-band attenuation, the least"]
    assert shown["dc_lowlevel"] == ["Low-level tone, its level", "Staircase, the smallest rise", "Staircase, the largest step error",
                                    "Idle tones, the strongest line"]
    assert "Truncation, the strongest line" in names["dc_lowlevel"]                  # (measured, no figure: said so)
    assert names["dc_jtest"] == ["J-test, the largest line beside the tone", "Its control, the largest line beside the tone",
                                 "Sidebands as jitter, the largest", "Skirt as jitter, RMS, the high tone"]
    assert shown["dc_oob_dsd"] == ["Noise above the band, 20 kHz to 50 kHz", "Noise above the band, 40 kHz to 86.4 kHz",
                                   "Noise above the band, 20 kHz to 86.4 kHz", "The DSD filter's 3 dB point"]
    assert shown["dc_lowlevel_dsd"] == ["Harmonic 2, the lowest level", "Harmonic 3, the lowest level",
                                        "Harmonic 2, its change between modulator profiles", "Harmonic 3, its change between modulator profiles"]
    assert all(len(s) <= 4 for s in shown.values())
    card = lambda n, i: next(f for f in every[n]["figures"] if f["id"] == i)            # noqa: E731
    assert all(x["where"].endswith("against the tone") for x in card("dc_nmod", "sigModNoise")["per"].values())
    assert {x["where"] for x in card("dc_oob", "stopAtten:1")["per"].values()} == {"searched 26.2 kHz to 69.8 kHz, against 1 kHz"}
    assert card("dc_oob", "stopAtten:1")["said"]["reason"] == "the floor there limited it"
    assert {x["where"] for x in card("dc_lowlevel", "idleSpectrum:slow")["per"].values()} == {"over the noise there"}
    assert card("dc_lowlevel", "lowtoneDbfs")["per"]["L"]["where"] == "its waveform 0.881 LSB RMS off the codes sent"
    assert {x["where"] for x in card("dc_jtest", next(f["id"] for f in every["dc_jtest"]["figures"] if f["id"].startswith("jitterSkirt:hi")))["per"].values()} \
        == {"offsets 70.31 Hz to 4.992 kHz summed"}
    assert [x["text"] for x in card("dc_oob_dsd", "dsdFilterCut")["per"].values()] == ["48.9 kHz", "50.0 kHz"]
    assert [x["text"] for x in card("dc_oob", "images")["per"].values()] == ["< −91.1 dB", "< −91.0 dB"]


# -- a card is its reading as stored, said where it was read, and reads in its table as on the card -----------------------

def _reading(r: dict, key: str, ch: str):
    for p in r["results"]["dac"]["results"]:
        for x in p.get("readings") or []:
            if x.get("key") == key and (x.get("channel") or "LR") in ((ch,) if ch != "LR" else ("L", "LR", "")):
                return x
    return None


@pytest.mark.parametrize("name", ALL)
def test_a_card_is_its_reading_as_stored_with_its_bound(name):
    r = rec(name)
    p = pres(name, r)
    for f in p["figures"]:
        if f["id"].startswith("#"):
            continue
        for ch, c in f["per"].items():
            x = _reading(r, f["id"], ch)
            assert x is not None, (f["id"], ch)
            if x.get("value") is None:
                assert c["value"] is None and c["text"] == "—"
                continue
            assert c["value"] == x["value"] and (c.get("bound") or None) == (x.get("bound") or None), (f["id"], ch)
            if x.get("bound") in ("<", ">"):
                assert c["text"].startswith(x["bound"]) and c["standing"] == "a bound", (f["id"], c)


@pytest.mark.parametrize("name", ALL)
def test_a_card_reads_in_its_table_as_on_the_card_and_marks_its_rows(name):
    p = pres(name)
    tables = {t["id"]: t for t in p["tables"]}
    for f in p["figures"]:
        if not f.get("table") or not f.get("rows"):
            continue
        t = tables[f["table"]]
        assert all(0 <= i < len(t["rows"]) for i in f["rows"])
        for ch, c in f["per"].items():
            if c["value"] is None or f["id"] in PP.ACROSS:
                continue
            cells = [c for i in f["rows"] for c in t["rows"][i][1:]]
            assert c["text"] in cells or (c["text"] + " " + (c.get("unit") or "")).strip() in cells, (name, f["id"], ch, c["text"], cells)


@pytest.mark.parametrize("name", ALL)
def test_a_bound_says_why_from_its_own_notes_never_noise_it_does_not_name(name):
    r = rec(name)
    p = pres(name, r)
    for f in p["figures"]:
        for ch, c in f["per"].items():
            if c.get("standing") != "a bound" or f["id"].startswith("#"):
                continue
            x = _reading(r, f["id"], ch) or {}
            notes = " ".join(x.get("notes") or []).lower()
            if c.get("why") == "under the noise there":
                assert "noise" in notes or f["id"] in ("jtest", "jtestControl"), (f["id"], notes[:200])


def test_a_time_reads_as_every_reading_gives_it_and_two_places_are_never_one():
    p = pres("dc_jtest")
    skirt = next(f for f in p["figures"] if f["id"].startswith("jitterSkirt:hi:"))
    assert all(re.fullmatch(r"< \d+(?:\.\d+)? ps", c["text"]) for c in skirt["per"].values()), skirt["per"]
    every = [row for sec in p["record"] for row in sec["rows"]]
    assert any(skirt["per"]["L"]["text"] in str(row[1]) for row in every)
    r = rec("dc_jtest")
    for f in p["figures"]:
        if "LR" in f["per"] and f["per"]["LR"]["value"] is not None:
            xs = [_reading(r, f["id"], c) for c in "LR"]
            if all(xs):
                assert PP._note_where(xs[0]) == PP._note_where(xs[1]), f["id"]


def _same_figure(x: str, y: str) -> bool:
    """The report's figure and the window's are one figure written to more places in the window (the two channels of one
    reading at one place, app.figs; a level or a difference with its sign): the window's, rounded to the report's
    places, is the report's, and the words after it are the same."""
    num = re.compile(r"^([<>≤≥]\s?)?([+−-]?)(\d+(?:\.(\d+))?)(.*)$")
    mx, my = num.match(x), num.match(y.replace("\u00a0", " "))
    if not mx or not my or (mx.group(1) or "") != (my.group(1) or "") or mx.group(5) != my.group(5):
        return False
    vx = float(mx.group(3)) * (-1 if mx.group(2) in ("−", "-") else 1)
    vy = float(my.group(3)) * (-1 if my.group(2) in ("−", "-") else 1)
    dp = len(mx.group(4) or "")
    return abs(vy - vx) <= 0.5 * 10 ** -dp + 1e-9 or (mx.group(1) and abs(vy - vx) <= 10 ** -dp + 1e-9)


# -- rule 1: nothing the old page said is lost -----------------------------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_every_row_the_old_page_and_the_report_gave_is_in_every_reading(name):
    """The old page's headline tiles (res.dac.headline), its path-check tiles (each check's word and its words) and its
    foot (the record: format, route, clock, the blocks' averaging) are rows of the record the report prints; every one of
    those rows is in Every reading, its figures as they were."""
    from app import dacviews as DV
    r = rec(name)
    p = pres(name, r)
    old = DV.report_section(r["results"])
    new = {sec["title"]: sec for sec in p["record"]}
    assert len(old) == len(p["record"])
    for o, n in zip(old, p["record"]):
        assert len(o["rows"]) == len(n["rows"]), (o["title"], n["title"])
        for a, b in zip(o["rows"], n["rows"]):
            for x, y in zip(a[1:], b[1:]):              # (each figure as the report gives it; codes put as their names)
                if re.match(r"^[<>]?\s?[−+]?\d", str(x)) and len(str(x)) <= 40 and not re.match(r"^\d+(?:\.\d+)+: ", str(x)):
                    assert str(x) == str(y) or str(x).split(" ")[0] in str(y) or _same_figure(str(x), str(y)), (o["title"], a, b)
    assert "Headline readings" in new or not r["results"]["dac"].get("headline")
    for key in r["results"]["dac"].get("headline") or []:
        assert any(f["id"] == key for f in p["figures"]) or len(new.get("Headline readings", {}).get("rows") or []) > 0, key


@pytest.mark.parametrize("name", ALL)
def test_every_path_check_the_old_page_showed_is_a_check_with_its_word(name):
    r = rec(name)
    p = pres(name, r)
    rows = {x["name"]: x for x in p["checkTable"]["run"] + p["checkTable"]["tone"]}
    for c in r["results"]["dac"].get("paths") or []:
        name_ = NM.FAMILIES[NM.CHECKS[c["name"]]][0]
        assert name_ in rows, (c["name"], list(rows))
        assert rows[name_]["verdict"] == c["word"], (c["name"], rows[name_]["verdict"], c["word"])


# -- rule 3: true for every run that can show it ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", [n for n in CLEAN + RATES + ("dc_oob_dsd",) if n in ALL])
def test_a_clean_run_claims_no_failure(name):
    p = pres(name)
    assert not any(n["level"] == "bad" for n in p["notices"]) and not any(f["level"] == "bad" for f in p["flags"])
    assert "failed" not in p["line"]["head"] and "failed" not in p["checkTable"]["counts"]


@pytest.mark.parametrize("name", [n for n in BROKE if n in ALL])
def test_a_stream_that_broke_is_said_once_and_counted_alike_everywhere(name):
    p = pres(name)
    t = p["checkTable"]
    failed = [r for r in t["run"] + t["tone"] if r["label"] == "failed"]
    if not failed:
        pytest.skip("no check could see the dropout in this run")
    assert p["notices"][0]["level"] == "bad" and p["flags"][0]["level"] == "bad"
    assert p["line"]["head"] == f"{len(failed)} check{'s' if len(failed) > 1 else ''} failed"
    assert t["counts"].get("failed") == len(failed) == t["failedCount"]
    assert any(n["text"].startswith(("A dropout", "Dropouts")) for n in p["notices"])


@pytest.mark.parametrize("name", [n for n in NOCHAR + BROKE if n in ALL])
def test_readings_not_judged_are_one_count_everywhere(name):
    p = pres(name)
    n = next((x for x in p["notices"] if x.get("cause") == "characterisation"), None)
    own = next((r for r in p["checkTable"]["run"] if r.get("family") == "own"), None)
    if n is None:
        assert own is None or own["label"] in ("confirmed", "none") or not (own.get("count") or {}).get("by", {}).get("not judged")
        return
    k = n["count"]
    assert re.match(rf"^{k} readings? ", n["text"]) and n["head"].startswith(f"{k} reading")
    assert (own.get("count") or {}).get("by", {}).get("not judged") == k


def test_a_page_at_another_rate_names_what_its_own_run_played():
    for name in [n for n in RATES if n in ALL]:
        r = rec(name)
        p = pres(name, r)
        sig = r["results"]["dac"]["record"]["signals"]
        for s in p["stimuli"]:
            hz = ((sig.get(s["id"]) or {}).get("spec") or {}).get("freq")
            if hz and s["name"][0].isdigit():
                assert PP._hz(hz) in s["name"] or PP._hz_name(hz) in s["name"], (name, s)
        if "44" in name:
            assert not any("48 kHz" in w for w in _words(p) if "Hz at" in w), name


def test_a_dsd_run_names_its_levels_in_db_sa_cd():
    for name in [n for n in DSD if n in ALL]:
        p = pres(name)
        levels = [s["name"] for s in p["stimuli"] if (s.get("level") or {}).get("value") is not None]
        assert levels and all("dB SA-CD" in x and "dBFS" not in x for x in levels), levels


def test_a_reason_that_runs_long_is_said_short_on_its_card_and_whole_in_its_detail():
    r = rec("dc_oob")
    p = pres("dc_oob", r)
    ov = next((f for f in p["figures"] if f["id"] == "overloadLevel"), None)
    if ov and ov["per"].get("LR", {}).get("value") is None:
        assert ov["said"]["reason"] == "maximum input level too near full scale"
        assert "L1" not in ov["said"]["reason"]


# -- rule 2: a saved run opens as measured, its recording never read ---------------------------------------------------------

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
    names = [n for n in ALL] + ["none", "empty"]
    for i, name in enumerate(names, start=1):
        r = copy.deepcopy(rec(name if name not in ("none", "empty") else "dc_oob"))
        rid = f"r{i:04d}"
        r["id"] = rid
        if name == "none":
            r["results"] = None                             # (a record kept with no results)
        if name == "empty":
            r["results"] = {}                               # (and one kept with an empty result)
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": r["meas"], "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[name] = rid
    pj["runCount"] = len(names)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def test_opening_a_saved_run_of_these_pages_reads_nothing_of_its_recording(saved, monkeypatch):
    """Each run opened as a person opens it, its page asked for again, its overlay as measured, another axis and another
    view chosen, the run opened once more: the analysis and the loading of the recording are counted, and neither is
    called. A run kept with no results says so and offers to analyse it, never another run's figures."""
    from app import dacanalyse as DA
    from app import engine as E
    c, ids = saved
    calls = {"analyse": 0, "raw": 0}

    def count(k):
        def f(*a, **kw):
            calls[k] += 1
            raise AssertionError(f"{k} called on opening")
        return f
    monkeypatch.setattr(DA, "analyse", count("analyse"))
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, count("analyse"))
    monkeypatch.setattr(type(c.session), "raw", lambda self, rid: count("raw")())
    for name, rid in ids.items():
        if name in ("none", "empty"):
            continue
        got = c.open_run(rid)
        m = got["measurement"]
        assert got["runId"] == rid and got["analysis"] == "as measured" and got["present"]["mode"]["runId"] == rid, name
        assert got["results"] == c.session.run_record(rid)["results"], name
        assert c.results(m)["present"]["figures"], name
        c.run_results(rid, "measured")
        c.patch_settings({m: {"view": [v for v in __import__("app.settings", fromlist=["SCHEMA"]).SCHEMA[m]["view"].choices][-1]}})
        assert c.results(m)["runId"] == rid
    got = c.open_run(ids["none"])
    assert got.get("noResults") and got["results"] is None and got["runId"] == ids["none"] and "present" not in got
    got = c.open_run(ids["empty"])                          # (no error: said kept no results, "Analyse again now" offered)
    assert got.get("noResults") and got["results"] is None and got["runId"] == ids["empty"] and "present" not in got
    assert calls == {"analyse": 0, "raw": 0}, calls


def test_the_counting_test_would_catch_a_page_that_reads_its_recording(saved, monkeypatch):
    """The control: Out of band taken off the pages built on their presentation (as it was before this version), opening
    its run (one whose reads changed since, so its stored result does not stand) reads the recording again, and the
    count sees it."""
    from app import dacanalyse as DA
    c, ids = saved
    monkeypatch.setattr(PR, "PAGES", tuple(x for x in PR.PAGES if x != "oob"))
    monkeypatch.setattr(c, "_stored_as_read", lambda m, rid: None)
    seen = []
    monkeypatch.setattr(type(c.session), "raw", lambda self, rid: seen.append(rid) or (_ for _ in ()).throw(AssertionError("read")))
    monkeypatch.setattr(DA, "analyse", lambda *a, **k: seen.append("analyse"))
    try:
        c.open_run(ids["dc_oob"])
    except Exception:
        pass
    assert seen, "the control saw nothing read"


# -- the old drawing is gone for these pages ---------------------------------------------------------------------------------

def test_the_old_tiles_of_these_pages_are_gone_and_the_dac_check_page_s_too():
    root = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"
    tl = root.joinpath("tiles.js").read_text(encoding="utf-8")
    assert "QA.DAC_ONLY.forEach((p) => { T[p] = (res) => dacTiles(res, p); });" not in tl
    assert "T.dac = (res) => dacTiles(res, 'dac');" not in tl          # (since 0.14.0: tests/test_present_checkpage.py)
    assert set(PR.DAC_ONLY) <= set(PR.PAGES) and set(PR.DAC_ONLY) <= set(PR.TABLED)


def test_every_card_topic_is_in_the_guide_as_written():
    for k, v in PP.card_topics().items():
        assert HELP.get(k) == v, k


def test_a_part_whose_code_is_a_word_is_named_only_where_the_words_name_a_part():
    """Low-level signals plays a part coded "floor" (a 1 kHz tone at −80 dBFS): "the record of floor" names it, "the
    floor" in a sentence stays the word. The window holds the same list."""
    named = {"floor": "1 kHz at −80 dBFS", "staircase": "the staircase"}
    assert PR._by_name("no line stood out from the noise", named) == "no line stood out from the noise"
    assert PR._by_name("a slip in the record of floor", named) == "a slip in the record of 1 kHz at −80 dBFS"
    assert PR._by_name("floor", named) == "1 kHz at −80 dBFS"
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    m = re.search(r"const WORD_CODES = \[([^\]]*)\]", js)
    assert m and [x.strip().strip("'") for x in m.group(1).split(",")] == list(PR.WORD_CODES)
    p = pres("dc_lowlevel")
    idle = next(f for f in p["figures"] if f["id"].startswith("idleSpectrum"))
    assert idle["said"]["reason"] == "no line stood out from the noise"


def test_every_reading_names_each_part_as_the_page_does_never_digital_zero_of_a_tone():
    """The record's rows name a part ("Signal …", "Points of …") by the name the page gives it, the three offsets
    apart, never "digital zero, offset tone" of a part that plays a tone."""
    for name in ("dc_oob", "dc_lowlevel", "dc_jtest"):
        p = pres(name)
        text = json.dumps(p["record"], ensure_ascii=False)
        assert not re.search(r"digital zero, (?!dither alone|\d)\w", text), name     # (the part's own row: "digital zero, 24-bit")
        sig = [row[0] for sec in p["record"] for row in sec["rows"] if str(row[0]).startswith("Signal ")]
        if name == "dc_lowlevel":
            assert {"Signal the tone on +0.5 of full scale", "Signal the tone on +0.25 of full scale",
                    "Signal the tone on +0.125 of full scale"} <= set(sig), sig


# -- the fix round: each point a test that failed before it ---------------------------------------------------------------

def _plant_pair(r: dict, called: bool) -> dict:
    """A sideband pair the jitter analysis read, called jitter or not, as lowlevel.x15_jitter keeps it (in ns)."""
    p = next(q for q in r["results"]["dac"]["results"] if q["procedure"] == "lowlevel.x15_jitter")
    verdict = ("Called jitter: the pair is symmetric; the lines scale with the tone; nothing remains at digital zero." if called else
               "Not called jitter: the pair is symmetric; a line remains there at digital zero: not jitter.")
    for ch, v in (("L", 0.0123), ("R", 0.0119)):
        p["readings"].append({"key": "jitterPeak:20000:1000", "label": "Sidebands at ±1 kHz on 20 kHz as sinusoidal jitter, peak",
                              "value": v, "unit": "ns", "channel": ch, "bound": None, "reason": None, "standing": None,
                              "interval": None, "named": "", "departures": [], "notes": [verdict]})
    return r


def test_a_sideband_pair_refused_as_jitter_is_said_so_and_every_time_reads_in_its_stored_ns():
    p = pres("dc_jtest", _plant_pair(rec("dc_jtest"), called=False))
    t = next(x for x in p["tables"] if x["id"] == "pairs")
    assert t["head"][-2:] == ["Called jitter", "Why not"] and t["rows"] == [["±1 kHz on 20 kHz", "12.3 ps", "11.9 ps", "no",
                                                                           "A line remains there at digital zero"]], t["rows"]
    p = pres("dc_jtest", _plant_pair(rec("dc_jtest"), called=True))
    t = next(x for x in p["tables"] if x["id"] == "pairs")
    assert t["rows"][0][3:] == ["yes", ""]
    skirt = next(f for f in p["figures"] if f["id"].startswith("jitterSkirt:hi:"))
    r = rec("dc_jtest")
    assert all(c["unit"] == "ns" and c["value"] == _reading(r, skirt["id"], ch)["value"] and c["text"].endswith(" ps")
               for ch, c in skirt["per"].items())


def test_a_j_test_line_s_offset_is_from_the_tone_at_a_quarter_of_the_rate_one_figure_on_card_and_table():
    for name in ("dc_jtest", "dc_jtest_44k"):
        p = pres(name)
        rate = rec(name)["results"]["dac"]["record"]["signals"]["jtest"]["spec"]["rate"]
        lines = next(x for x in p["tables"] if x["id"] == "lines")
        for f in (x for x in p["figures"] if x["id"] in ("jtest", "jtestControl")):
            for ch, c in f["per"].items():
                m = re.fullmatch(r"at ([\d.]+) kHz, ([+−][\d.]+) Hz from the tone", c["where"])
                assert m, c["where"]
                hz, off = float(m.group(1)) * 1000, float(m.group(2).replace("−", "-"))
                assert abs(hz - rate / 4 - off) < 1.0, (name, c["where"])
                assert any(row[0] == f"{m.group(1)} kHz" and row[1] == m.group(2) + " Hz" for row in lines["rows"]), (name, c["where"])


def test_an_older_record_keeps_a_channel_kept_only_in_channels_a_procedure_only_view_and_dsd_by_its_procedures():
    r = rec("dc_oob")
    d = r["results"]["dac"]
    p = next(q for q in d["results"] if q["procedure"] == "aes17more.oob_noise")
    p["readings"] = [x for x in p["readings"] if not (x["key"] == "oobNoise" and x["channel"] == "R")]
    r["results"]["channels"].setdefault("R", {})["oobNoise"] = -106.4
    d.setdefault("channelBounds", {}).setdefault("R", {})["oobNoise"] = "<"
    f = next(x for x in pres("dc_oob", r)["figures"] if x["id"] == "oobNoise")
    assert f["per"]["R"]["value"] == -106.4 and f["per"]["R"]["bound"] == "<" and f["per"]["R"]["text"].startswith("< ")
    r = rec("dc_nmod")
    views = r["results"]["graph"]["views"]
    views.pop("noisemod", None)
    assert any(s.get("view") == "noisemod" for q in r["results"]["dac"]["results"] for s in q.get("series") or [])
    assert "noisemod" in [v["id"] for v in pres("dc_nmod", r)["views"]]
    r = rec("dc_oob_dsd")
    r["results"]["dac"]["record"].pop("format", None)
    r["results"]["dac"].pop("format", None)
    assert [f["id"] for f in pres("dc_oob_dsd", r)["figures"] if f["card"]][:1] == ["ultra20to50k"]


def test_a_timing_tone_word_the_program_does_not_know_reads_as_no_answer_never_confirmed():
    r = rec("dc_oob")
    cont = [q for q in r["results"]["dac"]["paths"] if q["name"] == "continuity"] + [
        k for q in r["results"]["dac"]["results"] for k in q.get("checks") or [] if k.get("name") == "continuity"]
    part = next(k for k, v in cont[0]["figures"]["parts"].items() if (v or {}).get("pilots"))
    for pc in cont:                                         # (the run's list and its procedure's own, alike)
        x = pc["figures"]["parts"][part]
        x["pilots"]["word"] = "passed"                      # (a part the check otherwise counts as checked, nothing flagged)
        x.pop("doubts", None)
        x["flags"] = []
        pc["figures"]["checked"] = list(set(pc["figures"].get("checked") or []) | {part})
        for key in ("notTimed", "notChecked", "setAside", "pilotDeparts"):
            pc["figures"][key] = [p for p in pc["figures"].get(key) or [] if p != part]
    p = pres("dc_oob", r)
    row = next(x for x in p["checkTable"]["run"] if x["family"] == "continuity")
    ev = row["evidence"].get("shown") or row["evidence"]
    name = next(s["name"] for s in p["stimuli"] if s["id"] == part)
    hit = [x for x in ev["rows"] if x[0] == name]
    assert hit and all("confirmed" not in str(x) and "not checked" in str(x) and "no word the program knows" in str(x)
                       for x in hit), hit


def test_a_margin_under_the_test_signal_is_each_channel_s_own_rounded_toward_it_and_the_card_the_weaker():
    p = pres("dc_oob_dsd")
    r = rec("dc_oob_dsd")
    f = next(x for x in p["figures"] if x["id"] == "ultra20to50k")
    for ch, c in f["per"].items():
        mg = -_reading(r, "ultra20to50k", ch)["standing"]["marginDb"]
        assert c["why"] == f"{math.floor(mg * 10) / 10:.1f} dB under the signal's own", (ch, c["why"], mg)
    assert f["said"]["reason"].startswith("R: 1.6 dB under")


def test_a_merged_card_says_only_what_holds_for_both_channels():
    p = pres("dc_oob_44k")
    f = next(x for x in p["figures"] if x["id"] == "images")
    assert set(f["per"]) == {"L", "R"} and f["per"]["L"]["where"] != f["per"]["R"]["where"], f["per"]


def test_a_dropout_counts_its_records_and_its_readings_whatever_the_minus_sign():
    p = pres("dc_lowlevel_dsd")
    n = p["notices"][0]["text"]
    # (each channel's reading as Every reading marks it: 19, 2 and 12 withheld across three procedures)
    assert n.startswith("A dropout at 1 kHz at −30 dB SA-CD") and "33 readings use this record; they are withheld" in n, n
    assert "24 readings use this record; they are kept" in pres("dx_nmod_drop2")["notices"][0]["text"]
    assert p["checkTable"]["failedNames"] == ["A dropout at 1 kHz at −30 dB SA-CD"]


def test_a_table_row_says_how_its_reading_stands_as_every_reading_does():
    t = next(x for x in pres("dc_lowlevel_dsd")["tables"] if x["id"] == "harmonics3")
    row = next(r for r in t["rows"] if r[0] == "−40 dB SA-CD")
    assert "L: limited by the test signal; between −115 and −88.3 dBc" in row[-1], row
    t = pres("dc_nmod")["tables"][0]
    assert t["allRows"] == ["Not judged"] and all(r[-1] == "" for r in t["rows"])


def test_no_design_section_or_code_is_left_in_the_page_s_words():
    """"Departs from 10.4: is not optional for DSD (10.3 S12)", "7.6 does not measure", "the gate of 8.4", "the fitted
    line of square": each said in words."""
    for name in ALL:
        s = json.dumps(pres(name), ensure_ascii=False)
        bad = re.findall(r".{20}(?:\b\d{1,2}\.\d+(?:\.\d+)? (?:does|reads|allows)|\(\d{1,2}\.\d+ S\d+\)|Departs from \d|"
                         r"line of square\b|the gate of \d|\bK\d\b|reason not recorded: The).{10}", s)
        assert bad == [], (name, bad[:3])


def test_the_signal_modulation_tone_is_named_by_its_frequency_at_half_the_band_edge():
    p = pres("dc_nmod")
    s = next(x for x in p["stimuli"] if x["id"] == "sigmod")
    assert s["name"] == "9.998 kHz at −5 dBFS", s["name"]
    assert "band's top" not in json.dumps(p, ensure_ascii=False) and "band's top" not in json.dumps(HELP["card_nmod_sig"])


def test_a_dac_only_page_s_views_fold_only_beside_the_setting_s_own():
    for name in CLEAN + DSD:
        vs = pres(name)["views"]
        assert vs[-1]["id"] == "clock" or not any(v["id"] == "clock" for v in vs), (name, [v["id"] for v in vs])
        if any(v["more"] for v in vs):
            assert any(not v["more"] and v["id"] != "clock" for v in vs), name
    assert not any(v["more"] for v in pres("dc_lowlevel_dsd")["views"])
    names = {v["id"]: v["name"] for v in pres("dc_oob")["views"]}
    assert names["spectrum-hz-dbc"] == "Spectrum, dBc" and names["compression-hz-db-re-the-total"] == "Compression, residual"


def test_what_was_measured_with_no_figure_is_said_apart_from_what_was_never_played():
    m = {x["id"]: x for x in pres("dc_oob")["missing"]}
    assert m["overloadLevel"]["measured"] is False                      # (never played: no room above the level)
    m = {x["id"]: x for x in pres("dc_jtest")["missing"]}
    assert m["jitter"]["measured"] is True                              # (read, and no pair passed every check)
    m = {x["id"]: x for x in pres("dc_nmod")["missing"]}
    assert {x["why"] for x in m.values()} == {"the weak tones could not be timed on this route"} and all(x["measured"] for x in m.values())


# -- the closing patch ---------------------------------------------------------------------------------------------------

def test_an_older_j_test_record_s_spectrum_kept_only_by_its_procedure_keeps_its_view():
    r = rec("dc_jtest")
    r["results"]["graph"]["views"].pop("spectrum", None)
    assert [s["key"] for q in r["results"]["dac"]["results"] for s in q.get("series") or [] if s.get("view") == "spectrum"] \
        == ["jtestSpectrum:L", "jtestSpectrum:R"]
    assert "spectrum" in [v["id"] for v in pres("dc_jtest", r)["views"]]


def test_a_dsd_rate_row_keeps_a_stored_bound_s_sign():
    r = rec("dc_oob_dsd")
    figs = r["results"]["dac"]["record"]["dsdRateFigures"]
    rate = next(iter(figs))
    for c in "LR":
        figs[rate]["readings"]["ultra40to100k"][c]["bound"] = ">"
    row = next(x for s in pres("dc_oob_dsd", r)["record"] for x in s["rows"] if x[0] == "Figures at each DSD rate")
    assert "> −37.8 dB SA-CD (L), > −37.7 dB SA-CD (R)" in row[1], row


@pytest.mark.parametrize("rate, name", [(2822400, "DSD64 (2.8224 MHz)"), (3072000, "DSD64 (3.072 MHz)"),
                                        (12288000, "DSD256 (12.288 MHz)"), (24576000, "DSD512 (24.576 MHz)"),
                                        (49152000, "DSD1024 (49.152 MHz)")])
def test_a_dsd_rate_has_the_name_it_has_in_the_table_across_rates(rate, name):
    from dac.meas.dsd import _rate_words
    r = rec("dc_oob_dsd")
    record = r["results"]["dac"]["record"]
    record["dsdRateFigures"] = {str(rate): next(iter(record["dsdRateFigures"].values()))}
    row = next(x for s in pres("dc_oob_dsd", r)["record"] for x in s["rows"] if x[0] == "Figures at each DSD rate")
    assert row[1].startswith(name + ", ") and name == _rate_words(rate), row


def test_the_stream_s_own_is_named_by_the_band_it_was_read_over():
    names = {f["id"]: f["name"] for f in pres("dc_oob_dsd")["figures"]}
    assert names["ultra40to100kSent"] == "The stream's own, 40 kHz to 86.4 kHz", names
    assert names["ultraReachSent"] == "The stream's own, 20 kHz to 86.4 kHz", names


def test_every_reading_s_words_are_whole_with_no_code_name_and_no_dither_an_undithered_signal_never_had():
    s = json.dumps(pres("dc_oob_dsd")["record"], ensure_ascii=False)
    assert "jitter a." not in s and "for DSD: not shown" not in s and "was not made in this run" in s
    rows = [x for sec in pres("dc_lowlevel")["record"] for x in sec["rows"] if str(x[0]).startswith("Signal ")]
    said = json.dumps(rows, ensure_ascii=False)
    assert not re.search(r"\b[a-z]+_[a-z_]+\b", said), re.findall(r".{20}\b[a-z]+_[a-z_]+\b.{10}", said)
    assert all(", TPDF dither," not in x[1] for x in rows if "Undithered whatever the spec asks" in x[1]), rows
    assert any("(offset 4190000 LSB)" in x[1] for x in rows) and any("(record 8 s)" in x[1] for x in rows)
