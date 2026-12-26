"""The DAC check page ("DAC: device and path") drawn from its run's presentation (app/present_check.py): its verdict
line and summary table first (a row a check, what it found, how it stands and why; the polarity a finding), its cards
(the maximum input level, the output there, the full-scale output, the clock; a DSD check's own), "The DAC, as this
run played it", its views and every reading; nothing the old page said lost (each tile's figure, bound, sign and unit,
each path check's word, the DAC card and what was said of it); a saved run opened without its recording read; and
every sentence true of each run that can show it (a clean check, one whose stream broke, the analyzer not
characterised, channels swapped, a channel inverted, 44.1 and 192 kHz, DSD, a run of an earlier version, a bound).
The fixtures are checks saved by 0.13.0 on the simulated analyzer, a DAC from test files played by this computer (the
DSD check on the simulated DSD converter's audio-device route)."""
from __future__ import annotations

import copy
import gzip
import json
import math
import re
from pathlib import Path

import pytest

from app import present as PR
from app import present_check as PC
from dac import names as NM
from dac import text as T

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
HELP = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
PCM = ("dc_clean", "dc_quick", "dc_44k", "dc_192k", "dx_nochar", "dx_drop", "dx_swap", "dx_invert")
ALL = PCM + ("dc_dsd",)
WORDS = {"confirmed", "failed", "not checked", "inconclusive", "limited by the analyzer", "limited by the test signal",
         "noted", "reason not recorded", "does not apply", "measured", "not read here"}


def rec(name: str) -> dict:
    with gzip.open(HERE / f"check_{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def pres(name: str = "", r: dict = None) -> dict:
    r = r or rec(name)
    return PR.present("dac", {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001", "settings": r.get("settings"),
                              "created": r.get("created"), "appVersion": r.get("appVersion")})


def _text(p: dict) -> list:
    out = [p["summary"]["line"]["text"]] + [n["text"] for n in p["notices"]] + [f["text"] for f in p["flags"]]
    for x in p["summary"]["rows"]:
        out += [x["name"], x["found"], x["labelWord"], x["why"], x["where"], x["hover"]]
    for f in p["figures"]:
        out += [f["name"], f.get("hover") or ""] + [str((c or {}).get(k) or "") for c in f["per"].values()
                                                    for k in ("text", "why", "where", "alt")]
        out += [str(d[1]) for d in f.get("detail") or []]
    for a in p["asPlayed"]:
        out += [a["name"], str(a["run"] or ""), str(a["why"] or "")]
    for t in p["tables"]:
        out += [t["title"]] + [str(c) for row in t["rows"] for c in row]
    out += [s["name"] for s in p["stimuli"]] + [v["name"] for v in p["views"]]
    return [w for w in out if w]


def test_the_fixtures_are_there_and_were_saved_by_the_version_before():
    for n in ALL:
        assert rec(n)["meas"] == "dac" and rec(n)["appVersion"] == "0.13.0", n
    assert "dac" in PR.PAGES and "dac" in PR.TONELESS


# -- what the page is --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_the_page_presents_its_summary_first_in_its_own_words(name):
    p = pres(name)
    assert p["kind"] == "tables" and p["source"] == "dac" and p["measurement"] == "dac"
    s = p["summary"]
    assert s["line"]["level"] in ("ok", "warn", "bad") and s["line"]["text"].endswith(".")
    rows = s["rows"]
    ids = [x["id"] for x in rows]
    t = p["checkTable"]
    # (a row a check of this run, in its order; the readings limited by the analyzer or signal said under the table)
    assert [r["id"] for r in t["run"] + t["tone"] if r["family"] != "limited"] == ids
    assert all(x["kind"] == "check" for x in rows) and {n["id"] for n in s["notes"]} <= {"#polarity"} | {r["id"] for r in t["run"]}
    for x in rows:
        # (a check the shorter set does not play says so, its one word everywhere on the page: "not played")
        assert x["labelWord"] in WORDS or (x["labelWord"] == "not played" and x.get("reason") == "not-played"), x
        assert x["hover"] and len(x["hover"].split()) <= NM.HOVER_MAX, x
        assert x["topic"] in HELP, x
        assert x["label"] == "confirmed" or x["why"], x                                    # (a reason for every other word)
    bad = [w for w in _text(p) if re.search(r"\b[KXS]\d{1,2}\b|\bAES17(?:-\d{4})? \d+\.\d|\(\d+\.\d+(?:\.\d+)?\)|\.wav\b|"
                                             r"\b(?:toggle|ladder|lowbits|sublsb|ratecheck):[\w.-]|\bL[12]\b|\bNone\b|\bnan\b|"
                                             r"digital zero, \w|−0\.0+\b(?![\d.])|reason not recorded|A check of this run", w)]
    assert bad == [], (name, bad[:6])
    cards = [f for f in p["figures"] if f["card"]]
    assert 1 <= len(cards) <= 4 and len({f["name"] for f in p["figures"]}) == len(p["figures"])
    for f in p["figures"]:
        assert f["hover"] and len(f["hover"].split()) <= 12 and f["topic"] in HELP, f["id"]
        for c in f["per"].values():
            assert c.get("standing") in PR.STANDINGS + (None,), (f["id"], c)
            assert c["value"] is not None or c.get("why"), (f["id"], c)                       # (a dash with its reason)
    assert [v["id"] for v in p["views"]][:1] == ["clock"] and len({v["name"] for v in p["views"]}) == len(p["views"])


def test_the_cards_are_what_a_bench_user_wants_first():
    pcm = [f["id"] for f in pres("dc_clean")["figures"] if f["card"]]
    assert pcm == ["l1Dbfs", "l2V", "#fullScale", "clockPpm"]
    # (a DSD check: four readings it makes; its highest usable level, the level sweep's, in Every reading)
    dsd = [f["id"] for f in pres("dc_dsd")["figures"] if f["card"]]
    assert dsd == ["sacdV", "dsdOffsetDb", "clockPpm", "dsdPolarity"]


# -- rule 1: nothing the old page said is lost ---------------------------------------------------------------------------

def _dbu(v):
    return T.num(20 * math.log10(v / math.sqrt(0.6)), "dBu", signed=True)


@pytest.mark.parametrize("name", PCM)
def test_every_figure_the_old_tiles_gave_is_on_the_page_with_its_unit_and_sign(name):
    """The old page's tiles: L1 in dBFS with its volts; L2 in volts with dBV and dBu (each channel where both were
    read); the full-scale output in dBV with its volts and dBu, from the gain; the compression at full scale; the clock
    offset and its drift; the gain; each as the record held it."""
    r = rec(name)
    res, d = r["results"], r["results"]["dac"]
    p = pres(name, r)
    by = {f["id"]: f for f in p["figures"]}
    rec_ = d["record"]
    if d.get("l1Dbfs") is not None:
        cells = [c for c in by["l1Dbfs"]["per"].values()]
        assert T.num(d["l1Dbfs"], "dBFS") in [c["text"] for c in cells]     # (the lower of the two: the old tile's one)
    l2 = rec_.get("l2VByChannel") or {}
    for c, v in l2.items():
        cell = by["l2V"]["per"].get(c) or by["l2V"]["per"]["LR"]
        assert cell["value"] == pytest.approx(v) and cell["text"] == T.num(v, "V"), (c, cell)
        assert cell["alt"] == f"{T.num(20 * math.log10(v), 'dBV', signed=True)} · {_dbu(v)}"
    for c in ("L", "R"):
        g = (res["channels"].get(c) or {}).get("gainDbVfs")
        if g is None:
            continue
        fs = by["#fullScale"]["per"].get(c) or by["#fullScale"]["per"]["LR"]
        assert fs["value"] == pytest.approx(10 ** (g / 20)) and fs["alt"].startswith(T.num(g, "dBV", signed=True))
        assert fs["where"] == "from the gain at −20 dBFS"
        cp = (res["channels"].get(c) or {}).get("compressionFs")
        x = by["compressionFs"]["per"].get(c) or by["compressionFs"]["per"]["LR"]
        assert x["text"] == T.num(cp, "dB", signed=True)
        gx = by["gainDbVfs"]["per"].get(c) or by["gainDbVfs"]["per"]["LR"]
        assert gx["value"] == pytest.approx(g)
    ck = d["clock"]
    assert by["clockPpm"]["per"]["LR"]["text"] == T.num(ck["ppm"], "ppm", signed=True)
    assert by["#drift"]["per"]["LR"]["text"] == T.num(ck["driftPpmPerS"], "ppm/s", signed=True)
    maker = (rec_.get("answers") or {}).get("fullScaleV")
    assert ["The maker gives", "2 V" if maker == 2.0 else "not entered"] in by["#fullScale"]["detail"]


@pytest.mark.parametrize("name", ALL)
def test_every_path_check_the_old_page_showed_is_a_row_with_its_word(name):
    r = rec(name)
    p = pres(name, r)
    rows = {x["name"]: x for x in p["summary"]["rows"]}
    said = {"confirmed": "confirmed", "failed": "failed", "not shown": "not checked", "cannot tell": "inconclusive"}
    for c in r["results"]["dac"].get("paths") or []:
        name_ = NM.FAMILIES[NM.CHECKS[c["name"]]][0]
        assert name_ in rows, (c["name"], list(rows))
        want = "not played" if rows[name_].get("reason") == "not-played" else said[c["word"]]
        assert rows[name_]["labelWord"] == want, (c["name"], rows[name_]["labelWord"], c["word"])


@pytest.mark.parametrize("name", ALL)
def test_the_dac_card_and_what_was_said_of_it_are_rows_as_the_run_recorded_them(name):
    r = rec(name)
    d, rec_ = r["results"]["dac"], r["results"]["dac"]["record"]
    rows = {a["name"]: a for a in pres(name, r)["asPlayed"]}
    from app import terms as TM
    assert rows["Signal source"]["run"] == TM.choice_label("dac", "source", d["route"]) and rows["Format"]["run"] == d["format"]
    # (on the test-file route the route is the device: said once; a DAC on the audio-device route by its name)
    assert ("Device" not in rows) if d["route"] == "Test files" else rows["Device"]["run"] == d["device"]["name"]
    assert "About it" not in rows or d["route"] != "Test files"
    if d["route"] == "Test files":
        assert rows["Playback device"]["run"] == "No readback on this route"
        assert rows["Format the device reported"]["run"] is None and rows["Format the device reported"]["why"] == "not known on this route"
        assert rows["Playback mode"]["run"] == "Automatic"          # (This computer, stored, by its name)
    ans = rec_["answers"]
    assert rows["DUT sample rate"]["run"] == (ans["shownRate"] or None)
    assert rows["DUT volume setting"]["run"] is None and rows["DUT volume setting"]["why"] == "not entered"
    assert rows["DUT power supply"]["run"] == rec_["power"]["supply"]
    assert rows["Warm-up time"]["run"] == "5 min, as entered, not timed"
    for a in rows.values():
        assert (a["run"] is None) != (a["why"] is None), a


def _planted(**rec_kw):
    """A check kept the way the old tests planted one: no procedures, its figures in the record and the channels."""
    return {"id": "r0009", "meas": "dac", "appVersion": "0.13.0", "results": {
        "generic": "dac", "summary": "", "checks": [], "graph": {"views": {}},
        "channels": {"L": {"gainDbVfs": 6.02, "compressionFs": -0.04}, "R": {"gainDbVfs": 6.0}},
        "dac": {"route": "Audio device", "device": {"id": "sim-sharp-filter", "name": "Sharp-filter DAC", "transport": "usb"},
                "format": "PCM 48 kHz 24-bit",
                "paths": [{"name": "rate", "word": "confirmed", "detail": "997 Hz read at 997 Hz"}],
                "record": dict({"l1Dbfs": -0.5, "l2V": 1.99, "l2VByChannel": {"L": 1.99, "R": 2.0},
                                "answers": {"shownRate": "48.0 kHz", "shownFormat": "PCM", "volume": "0 dB", "fullScaleV": 2.0,
                                            "shows": "Sharp filter, firmware 1.2"},
                                "dacSettings": {"output": "Unbalanced", "control": "No volume control"},
                                "power": {"supply": "Its own mains supply", "mainsV": 230.0, "computer": "On battery"}}, **rec_kw),
                "clock": {"ppm": -47.1, "driftPpmPerS": -0.0031, "sigmaNs": 2.0},
                "sentence": "", "l1Dbfs": -0.5, "l2V": 1.99}}}


def test_an_older_record_s_figures_come_from_its_record_and_channels_as_the_old_tiles_had_them():
    p = pres(r=_planted())
    by = {f["id"]: f for f in p["figures"]}
    assert by["l1Dbfs"]["per"]["LR"]["text"] == "−0.5 dBFS"
    # (the two channels written to one place since 0.18.1, app.figs: "2 V" beside "1.99 V" reads "2.00 V")
    assert {c: x["text"] for c, x in by["l2V"]["per"].items()} == {"L": "1.99 V", "R": "2.00 V"}
    fs = by["#fullScale"]["per"]
    assert fs["L"]["value"] == pytest.approx(10 ** (6.02 / 20)) and fs["L"]["alt"].startswith("+6.02 dBV")
    assert by["compressionFs"]["per"]["L"]["text"] == "−0.04 dB" and "R" not in by["compressionFs"]["per"]
    assert by["clockPpm"]["per"]["LR"]["text"] == "−47.1 ppm" and by["#drift"]["per"]["LR"]["text"] == "−0.0031 ppm/s"
    rows = {a["name"]: a["run"] for a in p["asPlayed"]}
    assert rows["Mains voltage"] == "230 V" and rows["Computer earthing"] == "On battery" and rows["DUT filter, mode and firmware"] == "Sharp filter, firmware 1.2"


def test_a_maximum_usable_level_known_only_as_a_bound_reads_as_one_and_the_output_says_why_it_is_not_known():
    r = _planted(l1Dbfs=None, l1UnderDbfs=-20.0, l2V=None, l2VByChannel={})
    r["results"]["dac"].update(l1Dbfs=None, l2V=None)
    p = pres(r=r)
    by = {f["id"]: f for f in p["figures"]}
    l1 = by["l1Dbfs"]["per"]["LR"]
    assert l1["text"] == "< −20 dBFS" and l1["bound"] == "<" and l1["why"] == "under the ladder's lowest step"
    assert by["l2V"]["per"]["LR"]["why"] == "not known while the maximum input level is not"
    line = p["summary"]["line"]["text"]
    assert "usable to" not in line and "no step of the level ladder usable (< −20 dBFS)" in line


def test_a_level_the_clock_s_gate_took_away_says_the_check_s_own_reason():
    r = _planted(l1Dbfs=None, l2V=None, l2VByChannel={}, l1Why="the clock could not be timed on this record",
                 l2Why="not known: its record was withheld")
    r["results"]["dac"].update(l1Dbfs=None, l2V=None)
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    assert by["l1Dbfs"]["per"]["LR"]["why"] == "the clock could not be timed on this record"
    assert by["l2V"]["per"]["LR"]["why"] == "not known: its record was withheld"


def test_without_a_gain_the_full_scale_comes_from_l1_and_l2_and_says_so_and_the_compression_from_them():
    r = _planted()
    r["results"]["channels"] = {"L": {}, "R": {}}
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    fs = by["#fullScale"]["per"]
    v = 1.99 * 10 ** (0.5 / 20)
    assert fs["L"]["value"] == pytest.approx(v) and fs["L"]["where"] == "from the maximum input level and the output there: no gain measured"
    # (the compression only where the run read it: never worked out from the gain and an output at another level)
    assert "compressionFs" not in by
    r = _planted(l1Dbfs=-6.0, l2V=1.0, l2VByChannel={"L": 1.0, "R": 1.0})
    r["results"]["dac"].update(l1Dbfs=-6.0, l2V=1.0)
    r["results"]["channels"] = {"L": {"gainDbVfs": 6.02}, "R": {"gainDbVfs": 6.02}}
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    assert "compressionFs" not in by and not any("−6.02 dB" == c.get("text") for f in by.values() for c in f["per"].values())


def test_a_dsd_check_is_in_db_sa_cd_with_its_output_at_0_db_sa_cd_and_names_no_dbfs():
    p = pres("dc_dsd")
    by = {f["id"]: f for f in p["figures"]}
    assert by["#l1sacd"]["per"]["LR"]["why"] == "the level sweep reads it, not this check"
    assert {x["text"] for x in by["sacdV"]["per"].values()} == {"1.5 V"} and all(x["alt"].endswith("dBu") for x in by["sacdV"]["per"].values())
    assert {x["text"] for x in by["dsdOffsetDb"]["per"].values()} == {"−6 dB"}
    assert not any("Maximum usable" in w or "maximum usable" in w for w in _text(p))
    assert not any(f["per"] and any("dBFS" in str((c or {}).get("text")) for c in f["per"].values()) for f in p["figures"])
    # a planted DSD check: its highest level, and the output at 0 dB SA-CD from the offset and the full scale
    r = _planted(format="DSD", l1Dbfs=None, l2V=1.4, l2VByChannel={}, l1DbSacd=2.5, dsdOffsetDb=-6.02)
    r["results"]["dac"].update(format="DSD64 (2.8224 MHz) over DoP", l1Dbfs=None, l2V=1.4)
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    assert by["#l1sacd"]["per"]["LR"]["text"] == "+2.5 dB SA-CD" and by["#l2dsd"]["per"]["LR"]["text"] == "1.4 V"
    v = by["sacdV"]["per"]["LR"]
    assert v["value"] == pytest.approx(10 ** (6.02 / 20) * 10 ** (-6.02 / 20)) and v["where"] == "from the DSD-to-PCM offset and the output at full scale"


# -- rule 2: opening a saved run reads nothing of its recording ----------------------------------------------------------

@pytest.fixture
def saved(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved checks", {"dut": "none"})
    path = Path(c.session.path)
    pj = json.loads((path / "project.json").read_text(encoding="utf-8"))
    ids = {}
    (path / "runs").mkdir(exist_ok=True)
    names = list(ALL) + ["none", "empty", "old"]
    for i, name in enumerate(names, start=1):
        r = copy.deepcopy(rec(name if name in ALL else "dc_clean"))
        rid = f"r{i:04d}"
        r["id"] = rid
        if name == "none":
            r["results"] = None
        if name == "empty":
            r["results"] = {}
        if name == "old":
            r["appVersion"] = "0.8.0"
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": "dac", "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[name] = rid
    pj["runCount"] = len(names)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def test_opening_a_saved_check_reads_nothing_of_its_recording(saved, monkeypatch):
    """Each check opened, asked for again, its overlay as measured, another view chosen, opened once more: the analysis
    and the loading of the recording are counted, and neither is called. A run kept with no results, or an empty one,
    says so and offers to analyse it."""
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
        assert got["runId"] == rid and got["analysis"] == "as measured" and got["present"]["mode"]["runId"] == rid, name
        assert got["results"] == c.session.run_record(rid)["results"], name
        assert c.results("dac")["present"]["summary"]["rows"], name
        c.run_results(rid, "measured")
        for v in ("Levels", "Spectrum", "Clock", "Checks"):
            c.patch_settings({"dac": {"view": v}})
            assert c.results("dac")["runId"] == rid
    for name in ("none", "empty"):
        got = c.open_run(ids[name])
        assert got.get("noResults") and got["results"] is None and got["runId"] == ids[name] and "present" not in got
    assert calls == {"analyse": 0, "raw": 0}, calls


def test_the_counting_test_would_catch_a_check_page_that_reads_its_recording(saved, monkeypatch):
    """The control: the check page taken off the pages built on their presentation (as it was before this version),
    opening its run reads the recording again, and the count sees it."""
    from app import dacanalyse as DA
    c, ids = saved
    monkeypatch.setattr(PR, "PAGES", tuple(x for x in PR.PAGES if x != "dac"))
    monkeypatch.setattr(c, "_stored_as_read", lambda m, rid: None)
    seen = []
    monkeypatch.setattr(type(c.session), "raw", lambda self, rid: seen.append(rid) or (_ for _ in ()).throw(AssertionError("read")))
    monkeypatch.setattr(DA, "analyse", lambda *a, **k: seen.append("analyse"))
    try:
        c.open_run(ids["dc_clean"])
    except Exception:
        pass
    assert seen, "opening the check page read nothing: the counting test could not catch it"


# -- rule 3: no sentence false for some run --------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ("dc_clean", "dc_quick", "dc_44k", "dc_192k", "dx_nochar", "dx_invert", "dc_dsd"))
def test_a_check_with_nothing_failed_claims_no_failure(name):
    p = pres(name)
    assert p["summary"]["line"]["level"] != "bad" and not any(f["level"] == "bad" for f in p["flags"])
    assert "failed" not in p["summary"]["line"]["text"] and not any(x["label"] == "failed" for x in p["summary"]["rows"])


@pytest.mark.parametrize("name,fault", (("dx_drop", "A dropout"), ("dx_swap", "Channels crossed")))
def test_a_failed_check_is_named_by_its_fault_and_counted_alike_everywhere(name, fault):
    p = pres(name)
    t = p["checkTable"]
    failed = [x for x in p["summary"]["rows"] if x["label"] == "failed"]
    assert len(failed) == 1 == t["failedCount"] == t["counts"]["failed"] == len([n for n in p["notices"] if n["level"] == "bad"])
    assert p["summary"]["line"]["level"] == "bad" and p["summary"]["line"]["text"].startswith("Measurements wait: " + fault)
    assert p["flags"][0]["text"].startswith(fault) and p["notices"][0]["text"].startswith(fault)
    assert "failed" not in p["flags"][0]["text"]


def test_two_failed_checks_are_two_everywhere():
    r = rec("dx_swap")
    drop = rec("dx_drop")
    r["results"]["dac"]["results"] = [p for p in r["results"]["dac"]["results"] if p["procedure"] != "path.continuity"] + \
        [p for p in drop["results"]["dac"]["results"] if p["procedure"] == "path.continuity"]
    p = pres(r=r)
    failed = [x for x in p["summary"]["rows"] if x["label"] == "failed"]
    assert len(failed) == 2 == p["checkTable"]["failedCount"] == len([n for n in p["notices"] if n["level"] == "bad"])
    line = p["summary"]["line"]["text"]
    assert line.startswith("Measurements wait: Channels crossed. A dropout at")


def test_the_count_is_every_row_of_the_table_each_word_apart():
    """M9: the line counts every row of the table, by word, and the checks the shorter set did not play apart."""
    for name in ALL:
        p = pres(name)
        rows = p["summary"]["rows"]
        line = p["summary"]["line"]["text"]
        m = re.search(r"(\d+) of (\d+) checks confirmed", line)
        assert m and int(m.group(2)) == len(rows) and int(m.group(1)) == sum(x["label"] == "confirmed" for x in rows), (name, line)
        for word in ("failed", "inconclusive", "not checked"):
            n = sum(x["labelWord"] == word and x.get("reason") != "not-played" for x in rows)
            assert (f"; {n} {word}" in line) == bool(n), (name, word, line)
        skipped = sum(x.get("reason") == "not-played" for x in rows)
        assert (f"{skipped} not played with the shorter set of checks" in line) == bool(skipped), (name, line)
    quick = pres("dc_quick")
    assert [x["why"] for x in quick["summary"]["rows"] if x.get("reason") == "not-played"] == ["with the shorter set of checks"] * 3
    assert quick["summary"]["line"]["level"] == "warn"           # (its continuity is inconclusive; the three skipped no fault)


def test_a_failure_keeps_the_count_and_the_other_clauses():
    line = pres("dx_swap")["summary"]["line"]["text"]
    assert line.startswith("Measurements wait: Channels crossed. ") and "at least 20 of 24 bits shown in use" in line and "3 inconclusive" in line
    line = pres("dx_drop")["summary"]["line"]["text"]
    assert "left and right in order" in line and "1 failed" in line


def test_a_run_with_no_check_gets_no_tick():
    r = rec("dc_clean")
    r["results"]["dac"]["results"] = [p for p in r["results"]["dac"]["results"] if not p["procedure"].startswith("path.")]
    r["results"]["dac"]["paths"] = []
    r["results"]["checks"] = []
    p = pres(r=r)
    assert p["summary"]["rows"] == [] and p["summary"]["line"]["level"] == "warn"
    assert p["summary"]["line"]["text"].endswith("No check of the path in this run.")


def test_polarity_and_the_limited_readings_are_said_under_the_table():
    for name in PCM:
        p = pres(name)
        assert not any("inverting" in w for w in _text(p)), name
        pol = next(x for x in p["summary"]["notes"] if x["id"] == "#polarity")
        assert pol["text"] == "not measured by the DAC check; Level & distortion measures it."
    p = pres("dc_dsd")
    assert not any(n["id"] == "#polarity" for n in p["summary"]["notes"])        # (its card says it)
    pol = next(f for f in p["figures"] if f["id"] == "dsdPolarity")
    assert pol["card"] and {x["where"] for x in pol["per"].values()} == {"non-inverting, on a DSD tone"}
    assert all(re.match(r"^[−-]?\d", x["text"]) for x in pol["per"].values())        # (a figure on its card, its word beside)
    lim = next(n for n in p["summary"]["notes"] if n["name"].startswith("Readings limited"))
    # (seven channel figures of four readings, five by the analyzer and two by the signal: never "a channel each")
    assert lim["text"] == "4 readings (7 channel figures) limited: 5 by the analyzer, 2 by the test signal."


# -- M1, M2, M3: the stored word, no claim past the record, left and right by the check's own rule ------------------------

def test_a_row_s_word_is_the_one_the_run_stored_its_reason_beside_it():
    p = pres("dc_clean")
    cont = next(x for x in p["summary"]["rows"] if x["family"] == "continuity")
    assert cont["labelWord"] == "inconclusive" and cont["found"] == "no break in 17 of 30 records"
    assert cont["why"] == "10 could not show one frame, 3 could show no slip at all" and "several" not in cont["why"]      # (0.17.1: never "3 none", nor "could show none")
    rate = next(x for x in pres("dc_192k")["summary"]["rows"] if x["family"] == "rate")
    assert rate["labelWord"] == "inconclusive" and rate["why"] == "tone past the capture" and rate["do"].startswith("Capture at a higher rate")
    d = pres("dc_dsd")["summary"]["rows"]
    assert {x["family"]: x["labelWord"] for x in d}["dop"] == "not checked"          # (its stored "not shown")
    for name in ALL:
        for x in pres(name)["summary"]["rows"]:
            if x["label"] != "confirmed":
                assert x["why"] and "several" not in x["why"], (name, x)


@pytest.mark.parametrize("word,label", (("cannot tell", "inconclusive"), ("not shown", "not checked"), ("failed", "failed")))
def test_a_reason_never_changes_the_word(word, label):
    r = rec("dc_clean")
    for p in r["results"]["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "rate":
                k["word"] = word
                k["figures"] = dict(k["figures"], beyondReach=True, reachHz=20000.0)
    row = next(x for x in pres(r=r)["summary"]["rows"] if x["family"] == "rate")
    assert row["labelWord"] == label, row


def test_the_line_and_found_claim_no_more_than_the_record():
    line = pres("dc_clean")["summary"]["line"]["text"]
    assert "at the rate sent" not in line and "the rate-check tone's image where 48 kHz puts it" in line and line.startswith("Measurements can go ahead. ")
    assert "at least 20 of 24 bits shown in use" in line
    line = pres("dc_192k")["summary"]["line"]["text"]
    assert "image" not in line and "at least 19 of 24 bits" in line
    rows = {x["family"]: x for x in pres("dc_clean")["summary"]["rows"]}
    assert rows["dither"]["found"] == "No rounding to 16 bits detected"
    r = rec("dc_192k")                                 # (only the image past the capture's reach: never the tone)
    for p in r["results"]["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "rate":
                k["figures"] = dict(k["figures"], toneHz=80000.0, reachHz=86400.0)
    row = next(x for x in pres(r=r)["summary"]["rows"] if x["family"] == "rate")
    assert row["found"].startswith("tone 80 kHz; its image past the capture's reach") and row["why"] == "image past the capture"


def _channels(left, right, word):
    r = rec("dc_clean")
    for p in r["results"]["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "channels":
                k["word"], k["figures"] = word, {"left": left, "right": right}
    for k in r["results"]["dac"].get("paths") or []:   # (the run's own list of path checks agrees: 0.39.0, the line's rule reads it)
        if k["name"] == "channels":
            k["word"] = word
    p = pres(r=r)
    return next(x for x in p["summary"]["rows"] if x["family"] == "channels"), p


def test_left_and_right_by_the_check_s_own_20_db():
    own = lambda apart: {"ownV": 0.28, "otherV": 0.28 / 10 ** (apart / 20), "apartDb": apart, "ownSeen": True, "otherSeen": True}  # noqa: E731
    other = lambda apart: {"ownV": 0.28 / 10 ** (apart / 20), "otherV": 0.28, "apartDb": -apart, "ownSeen": True, "otherSeen": True}  # noqa: E731
    row, _ = _channels(own(60), own(55), "confirmed")              # (ordinary crosstalk over the noise: its own input)
    assert row["found"] == "each tone on its own input" and row["labelWord"] == "confirmed"
    row, p = _channels(own(60), other(40), "failed")               # (one channel crossed beside a good one: not "mixed")
    assert row["found"] == "left tone on its own input, right tone on the other input" and row["why"] == "one on the other input"
    assert p["summary"]["line"]["text"].startswith("Measurements wait: Right tone on the left input. ")
    row, p = _channels(other(50), other(50), "failed")
    assert row["found"] == "each tone on the other input" and p["summary"]["line"]["text"].startswith("Measurements wait: Channels crossed. ")
    row, p = _channels(own(60), own(6), "failed")                  # (6 dB apart: both inputs, mixed, said so)
    assert row["found"] == "left tone on its own input, right tone on both inputs, 6 dB apart" and row["why"] == "tone on both inputs"
    assert p["summary"]["line"]["text"].startswith("Measurements wait: Channels mixed. ")


def test_the_two_dsd_rows_each_say_what_their_check_found():
    rows = {x["family"]: x for x in pres("dc_dsd")["summary"]["rows"]}
    assert rows["dop"]["found"] == "decoded THD+N L −93.6 dB, R −93.7 dB; the stream's own −102 dB"
    assert rows["dsdlock"]["found"] == "no moment out of lock on 3 tones"


def test_channels_left_and_right_are_each_said_where_they_arrived():
    rows = {x["family"]: x for x in pres("dx_swap")["summary"]["rows"] if x["kind"] == "check"}
    assert rows["channels"]["found"] == "each tone on the other input"
    assert rows["channels"]["why"] == "each on the other input"
    rows = {x["family"]: x for x in pres("dc_clean")["summary"]["rows"] if x["kind"] == "check"}
    assert rows["channels"]["found"] == "each tone on its own input"


def test_the_rate_is_the_run_s_own_at_44_1_and_192_khz():
    for name, fmt in (("dc_44k", "PCM 44.1 kHz 24-bit"), ("dc_192k", "PCM 192 kHz 24-bit"), ("dc_clean", "PCM 48 kHz 24-bit")):
        p = pres(name)
        assert fmt in p["summary"]["line"]["text"]
        rate = next(x for x in p["summary"]["rows"] if x["family"] == "rate")
        tone = rec(name)["results"]["dac"]["results"]
        hz = next(k["figures"]["toneHz"] for x in tone for k in x.get("checks") or [] if k["name"] == "rate")
        assert f"tone {__import__('app.words', fromlist=['hz']).hz(hz, 4)}" in rate["found"], (name, rate["found"])


def test_a_check_saved_before_reasons_were_kept_says_so_and_a_path_check_s_reason_is_read_from_its_figures():
    r = rec("dc_clean")
    r["appVersion"] = "0.8.0"
    p = pres(r=r)
    rows = {x["family"]: x for x in p["summary"]["rows"] if x["kind"] == "check"}
    assert rows["wordlength"]["why"] == "a shorter word could fit"           # (from its figures, whatever version)
    assert rows["sublsb"]["why"] == "clean, not proof alone"


def test_every_check_this_page_shows_that_is_not_confirmed_has_a_reason_of_its_own():
    for name in ALL:
        for x in pres(name)["summary"]["rows"]:
            if x["kind"] == "check" and x["label"] not in ("confirmed", "noted", "none"):
                assert x["why"] and x["why"] != "not recorded" and "Its own words" not in x["why"], (name, x)


def test_the_mains_lines_are_named_by_the_mains_the_run_recorded():
    r = rec("dc_clean")
    t = pres(r=r)["tables"][0]
    assert [row[0] for row in t["rows"]] == ["60 Hz", "120 Hz", "180 Hz", "240 Hz", "300 Hz"]
    r["results"]["dac"]["record"]["power"]["mainsHz"] = 50.0
    t = pres(r=r)["tables"][0]
    assert [row[0] for row in t["rows"]] == ["50 Hz", "100 Hz", "150 Hz", "200 Hz", "250 Hz"]


def test_the_analyzer_not_characterised_leaves_the_mains_not_judged_and_says_nothing_of_another_standing():
    p = pres("dx_nochar")
    by = {f["id"]: f for f in p["figures"]}
    assert {x["standing"] for x in by["powerLine"]["per"].values()} == {"not judged"}
    assert p["judgesOwn"] is True                     # (the window's notice of the next run's characterisation may show)
    p = pres("dc_dsd")
    assert p["judgesOwn"] is True


# -- names, hover lines and (i) ---------------------------------------------------------------------------------------------

def test_every_reason_and_family_this_page_brings_is_named_with_a_hover_line_and_an_i():
    fams = {x["family"] for n in ALL for x in pres(n)["summary"]["rows"] if x["kind"] == "check"}
    # (the registry, the record, the report and the CSV keep main's name; only this page names it)
    assert NM.family("lock and switching")[0] is None and NM.CHECK_PAGE_FAMILIES["lock and switching"] == "dsdlock"
    for fam in fams:
        assert fam in NM.FAMILIES and NM.topic(fam) in HELP and HELP[NM.topic(fam)]["hover"] == NM.hover(fam), fam
        assert len(NM.hover(fam).split()) <= NM.HOVER_MAX, fam
    for code in ("no-readback", "resampled", "nothing-through", "image-ambiguous", "image-later", "rate-tone-missing", "no-image",
                 "bits-unproven", "dithered-word-fits", "bits-short", "clean-not-proof", "lowest-bits-changed", "faint-harmonics",
                 "level-unsure", "tone-unseen", "dither-floor", "rounds-words", "several-rules", "no-rule-fits", "signals-unread",
                 "channels-crossed", "channels-mixed", "no-lock", "tone-past-reach", "no-word", "decode-unproven", "deemph-applied", "deemph-unclear",
                 "few-points", "no-lowpass-run", "readback-differs", "reference-missing", "image-past-reach", "one-crossed",
                 "dop-level-off", "dop-level-unknown", "no-room", "not-played"):
        x = NM.REASONS[code]
        assert len(x["cell"]) <= NM.CELL_MAX and len(x["tip"].split()) <= NM.HOVER_MAX and len(x["why"]) <= NM.WHY_MAX, code
        assert not re.search(r"\d+\.\d+\.\d+|\bK\d\b|\bL[12]\b", x["cell"] + x["tip"] + x["why"]), code


def test_a_path_check_s_reason_is_its_producer_s_branch_read_from_its_figures():
    R = NM.path_reason
    assert R("readback", "not shown", {"route": "files"}) == "no-readback"
    assert R("rate", "failed", {"elsewhereHz": 26000.0}) == "resampled"
    assert R("rate", "failed", {"toneSeen": False, "referenceSeen": False}) == "nothing-through"
    assert R("rate", "cannot tell", {"laterImageHz": 72000.0}) == "image-later"
    assert R("rate", "cannot tell", {"channels": {"L": {"usbLineHz": 24000.0}}}) == "image-ambiguous"
    assert R("rate", "cannot tell", {"toneSeen": False, "referenceSeen": True}) == "rate-tone-missing"
    assert R("rate", "not shown", {"toneSeen": True, "imageSeen": False}) == "no-image"
    assert R("wordlength", "not shown", {"bitsInUse": None}) == "not-measured"
    assert R("wordlength", "cannot tell", {"channels": {"L": {"ditheredFrom": 21}}}) == "dithered-word-fits"
    assert R("wordlength", "cannot tell", {"channels": {"L": {"ditheredFrom": None}}}) == "bits-unproven"
    assert R("sublsb", "cannot tell", {"way": "clean"}) == "clean-not-proof"
    assert R("sublsb", "failed", {"way": "gone"}) == "lowest-bits-changed"
    assert R("dither", "failed", {"rule": "floor"}) == "rounds-words"
    assert R("channels", "failed", {"left": {"ownSeen": True, "otherSeen": True, "apartDb": 6.0}}) == "channels-mixed"
    assert R("channels", "failed", {"left": {"ownSeen": False, "otherSeen": True}}) == "one-crossed"
    assert R("channels", "failed", {"left": {"ownSeen": False, "otherSeen": True}, "right": {"ownSeen": False, "otherSeen": True}}) == "channels-crossed"
    assert R("rate", "cannot tell", {"beyondReach": True, "toneHz": 95000.0, "reachHz": 86400.0}) == "tone-past-reach"
    assert R("rate", "cannot tell", {"beyondReach": True, "toneHz": 80000.0, "reachHz": 86400.0}) == "image-past-reach"
    assert R("rate", "failed", {"beyondReach": True, "referenceSeen": False}) == "reference-missing"
    assert R("dither", "cannot tell", {"noRoom": True, "seen": {}}) == "no-room"
    assert R("dop", "not shown", {}) == "decode-unproven" and R("dsdlock", "failed", {}) == "no-lock"
    assert R("dop", "cannot tell", {}) == "dop-level-off"
    assert R("dop", "not shown", {"channels": {"L": {"thdnDb": -100.0, "ownThdnDb": -100.2, "noiseDb": -101.0, "ownNoiseDb": -101.1}}}) == "dop-level-unknown"
    assert R("deemphasis", "failed", {}) == "deemph-applied"
    assert R("rate", "confirmed", {}) is None and R("own", "cannot tell", {}) is None


def test_the_old_builders_of_this_page_are_gone():
    root = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"
    pages = root.joinpath("pages.js").read_text(encoding="utf-8")
    tiles = root.joinpath("tiles.js").read_text(encoding="utf-8")
    for gone in ("const dTile", "const dRow", "QA.dacWordTile", "function dacPage", "QA.pathSentence"):
        assert gone not in pages, gone
    for gone in ("T.dac =", "QA.DAC_HEADS", "const dacFoot", "const dacPilotRows", "const dacMoreTiles", "pathsWords"):
        assert gone not in tiles, gone
    assert "dacSetNow" in pages and "QA.dacHeldWords" in pages


def test_the_summary_the_window_draws_is_present_s_own():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "summaryTableHtml" in js and "asPlayedHtml" in js and "P.dacSetNow" in js
    assert "'nmod', 'oob', 'lowlevel', 'jtest', 'impulse', 'dac'" in js


def test_every_reading_names_each_section_and_signal_as_the_page_does_and_the_path_checks_once():
    for name in ALL:
        p = pres(name)
        titles = [sec["title"] for sec in p["record"]]
        assert not any(re.search(r"^S\d+ |^K\d|^X\d|^Toggle$|^Sublsb$|\(\d+(?:\.\d+)*\)", t) for t in titles), (name, titles)
        assert not any(t.startswith("Path checks") for t in titles), name          # (each a row of the summary)
        # (what the record keeps of each signal: one table folded closed, last, a row a signal by its name)
        fold = p["record"][-1]
        assert fold["title"] == "Each signal played" and fold.get("fold") and sum(bool(s_.get("fold")) for s_ in p["record"]) == 1
        labels = [str(r[0]) for r in fold["rows"]]
        assert labels and not any(re.search(r"^(?:toggle|lowbits|sublsb|ratecheck|ladder|lowlevel)\b|^n$", x) for x in labels), (name, labels[:6])
        assert not any(re.match(r"^(?:Signal|Digest of|Level figures of|Points of) ", str(r[0])) for sec in p["record"][:-1] for r in sec["rows"]), name


def test_every_reading_keeps_a_checks_words_without_the_missing_reason_or_a_designs_code():
    for name in ALL:
        cells = [str(c) for sec in pres(name)["record"] for row in sec["rows"] for c in row] + \
            [str(n) for sec in pres(name)["record"] for n in sec.get("notes") or []]
        assert not any(c.startswith("reason not recorded") for c in cells), name
        assert not any(re.search(r"\b[A-Z]\d+'s switching", c) for c in cells), name
    assert any("by a switching measurement" in str(c) for sec in pres("dc_dsd")["record"] for row in sec["rows"] for c in row)


# -- M4: one channel, and older records ----------------------------------------------------------------------------------

def _left_only():
    """The clean check as a run of the left channel alone: every right-channel reading and figure taken away."""
    r = rec("dc_clean")
    d = r["results"]["dac"]
    for p in d["results"]:
        p["readings"] = [x for x in p.get("readings") or [] if x.get("channel") != "R"]
    r["results"]["channels"] = {"L": r["results"]["channels"]["L"]}
    for k in ("l2VByChannel", "gainDbVfsByChannel"):
        if isinstance(d["record"].get(k), dict):
            d["record"][k] = {c: v for c, v in d["record"][k].items() if c == "L"}
    return r


def test_a_left_only_run_shows_no_right_figure_and_no_lr():
    p = pres(r=_left_only())
    for f in p["figures"]:
        assert "R" not in f["per"] and "LR" not in f["per"], (f["id"], list(f["per"]))
    fs = next(f for f in p["figures"] if f["id"] == "#fullScale")
    assert list(fs["per"]) == ["L"] and fs["per"]["L"]["value"] > 0


def test_an_output_kept_only_in_channel_readings_keeps_its_cells_bounds_and_standings():
    r = rec("dc_clean")
    d = r["results"]["dac"]
    d["record"]["l2VByChannel"], d["record"]["l2V"], d["l2V"] = {}, None, None
    for p in d["results"]:
        for x in p.get("readings") or []:
            if x.get("key") == "l2V" and x.get("channel") == "R":
                x["bound"] = "<"
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    per = by["l2V"]["per"]
    assert per["L"]["value"] == pytest.approx(2.0, rel=1e-3) and per["L"]["alt"].endswith("dBu")
    # (a bound keeps its "<" on its figure and before its dBV and dBu alike)
    assert per["R"].get("bound") == "<" and per["R"]["text"].startswith("<"), per["R"]
    assert per["R"]["alt"].startswith("< ") and " · < " in per["R"]["alt"], per["R"]["alt"]


def test_a_level_s_own_reason_is_kept_where_the_run_gave_no_general_one():
    r = rec("dc_clean")
    d = r["results"]["dac"]
    d["l1Dbfs"] = d["record"]["l1Dbfs"] = None
    d["record"].pop("l1Why", None)
    d["record"].pop("l1UnderDbfs", None)
    for p in d["results"]:
        for x in p.get("readings") or []:
            if x.get("key") == "l1Dbfs":
                x["value"], x["reason"] = None, "its record was withheld by the clock's gate"
                x["standing"] = None
    cells = next(f for f in pres(r=r)["figures"] if f["id"] == "l1Dbfs")["per"]
    assert any("withheld by the clock's gate" in str(c.get("why")) for c in cells.values()), cells


def test_a_record_only_clock_a_pcm_offset_a_dsd_compression_and_a_gain_s_sign():
    r = _planted(dsdOffsetDb=-6.02, clock={"ppm": 3.5, "driftPpmPerS": 0.001, "sigmaNs": 0.004, "fromPart": None,
                                           "label": "relative to the analyzer's clock, of unknown accuracy"})
    r["results"]["dac"].pop("clock")
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    assert by["clockPpm"]["per"]["LR"]["text"] == "+3.5 ppm"                  # (the record's own clock)
    assert by["dsdOffsetDb"]["per"]["LR"]["text"] == "−6.02 dB"               # (a PCM record that keeps the offset)
    assert by["gainDbVfs"]["per"]["L"]["text"] == "+6.02 dB(V/FS)"            # (a gain over 0 dB keeps its sign)
    r = _planted(format="DSD", l1Dbfs=None, l2V=1.4, l2VByChannel={}, l1DbSacd=2.5, dsdOffsetDb=-6.02)
    r["results"]["dac"].update(format="DSD64 (2.8224 MHz) over DoP", l1Dbfs=None, l2V=1.4)
    by = {f["id"]: f for f in pres(r=r)["figures"]}
    assert by["compressionFs"]["per"]["L"]["text"] == "−0.04 dB"              # (a DSD check's compression, as the old tile had it)


def test_a_record_s_timing_tones_keep_their_own_word_beside_its_flags():
    p = pres("dx_drop")
    k = next(x for x in p["checkTable"]["run"] if x["family"] == "continuity")
    ev = k["evidence"]["shown"]
    i = next(i for i, row in enumerate(ev["rows"]) if row[3].endswith("failed"))
    assert "the timing tones around it: inconclusive" in ev["more"][i]
    assert all(m is None or m.count("the timing tones around it") <= 1 for m in ev["more"])


# -- M5: one name, one value ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ("dc_clean", "dx_drop", "dc_dsd"))
def test_each_clock_figure_has_one_value_under_its_name_and_says_what_it_was_fitted_on(name):
    p = pres(name)
    said = {}
    for f in p["figures"]:
        for c in f["per"].values():
            if c.get("value") is not None:
                said.setdefault(f["name"], set()).add(c["text"])
    for sec in p["record"]:
        for row in sec["rows"]:
            if row[1] and not str(row[1]).startswith("—"):
                said.setdefault(str(row[0]).strip(), set()).add(str(row[1]))
    clock = {k: v for k, v in said.items() if re.match(r"(Clock|Timing)", k)}
    assert all(len(v) == 1 for v in clock.values()), clock
    sec = next(s for s in p["record"] if s["title"] == "Clock")
    # (each fit on one tone named by it; the drift over the run, a slope across its records, said so)
    assert all(", fitted on " in r[0] or r[0].endswith("across its records") for r in sec["rows"]) and len(sec["notes"]) == 1
    assert all(not re.match(r"^\d", str(r[1])) for r in sec["rows"] if "ppm" in str(r[1]))      # (signed as the cards are)
    assert any(d[0] == "Fitted on" for d in next(f for f in p["figures"] if f["id"] == "clockPpm")["detail"])


# -- M7: a signal's code never put into running text ------------------------------------------------------------------

def test_the_dither_check_s_n_tone_never_replaces_a_letter_of_a_formula():
    p = pres("dc_clean")
    t = json.dumps(p["record"], ensure_ascii=False)
    assert "2^(n−1)" in t or "2^(n-1)" in t
    assert not re.search(r"2\^\([a-z ]{3,}|\(a low-level tone in \d+-bit words, dithered bits", t)
    assert any(str(r[0]).startswith("a low-level tone in 16-bit words, dithered") for s in p["record"] for r in s["rows"])


# -- M8: a run with no result -----------------------------------------------------------------------------------------

def test_an_empty_check_s_overlay_as_measured_says_it_kept_no_results(saved):
    c, ids = saved
    got = c.run_results(ids["empty"], "measured")
    assert got.get("noResults") is True and got["results"] is None
    assert c.run_results(ids["dc_clean"], "measured")["results"]["dac"]


# -- S2: the DAC as the run played it -------------------------------------------------------------------------------------

def test_what_the_run_recorded_as_not_known_is_never_said_not_recorded_and_temperature_and_de_emphasis_are_rows():
    rows = {a["name"]: a for a in pres("dc_clean")["asPlayed"]}
    assert rows["Mains voltage"]["run"] is None and rows["Mains voltage"]["why"] == "not entered"     # (recorded as null)
    assert rows["Room temperature"]["why"] == "not entered" and rows["DUT de-emphasis"]["why"] == "not entered"
    r = _planted()                                       # (an older record that kept neither: said so)
    rows = {a["name"]: a for a in pres(r=r)["asPlayed"]}
    assert rows["Room temperature"]["why"] == "not recorded with the run"


def test_the_window_s_route_counts_the_shorter_set_s_checks_apart_from_the_run_s_own_settings(saved):
    """The controller gives the page the run's own settings: the checks the shorter set did not play are said so there
    too, never "not checked" (dc_quick and dx_drop were run with Path checks: Rate, level and continuity)."""
    c, ids = saved
    for name in ("dc_quick", "dx_drop"):
        c.open_run(ids[name])
        line = c.results("dac")["present"]["summary"]["line"]["text"]
        assert "3 not played with the shorter set of checks" in line and "not checked" not in line, (name, line)



# -- the closing patch ----------------------------------------------------------------------------------------------------

def test_the_line_says_what_the_run_gives_for_the_pair_and_each_channel_s_volts_their_level():
    r = rec("dc_clean")
    d = r["results"]["dac"]
    d["l1Dbfs"] = d["record"]["l1Dbfs"] = None                     # (the pair's withheld: R's ladder unread)
    for p in d["results"]:
        for x in p.get("readings") or []:
            if x.get("key") == "l1Dbfs" and x.get("channel") == "R":
                x["value"], x["reason"] = None, "its ladder was not read"
            if x.get("key") == "l1Dbfs" and x.get("channel") == "":
                x["value"] = None
    line = pres(r=r)["summary"]["line"]["text"]
    assert "usable to" not in line and "no maximum input level for both channels" in line, line
    r = rec("dc_clean")                                            # (unequal maxima: R's volts read at the pair's −1 dBFS)
    d = r["results"]["dac"]
    d["l1Dbfs"] = d["record"]["l1Dbfs"] = -1.0
    for p in d["results"]:
        for x in p.get("readings") or []:
            if x.get("key") == "l1Dbfs":
                x["value"] = {"L": -1.0, "R": 0.0}.get(x.get("channel"), -1.0)
    p = pres(r=r)
    cells = next(f for f in p["figures"] if f["id"] == "l1Dbfs")["per"]
    assert "at −1 dBFS" in cells["R"]["alt"] and "at " not in cells["L"]["alt"].split(" · ")[0], cells
    assert "usable to −1 dBFS on both channels" in p["summary"]["line"]["text"]


def test_a_channel_s_full_scale_never_comes_from_the_other_channel_s_gain_and_one_channel_s_clock_is_its_own():
    r = _planted(l2VByChannel={"R": 2.0})
    r["results"]["channels"] = {"L": {"gainDbVfs": 6.02}, "R": {}}
    fs = next(f for f in pres(r=r)["figures"] if f["id"] == "#fullScale")["per"]
    assert fs["R"]["where"].startswith("from the maximum input level") and fs["R"]["value"] == pytest.approx(2.0 * 10 ** (0.5 / 20))
    r = _planted(l2VByChannel={})
    r["results"]["channels"] = {"L": {"gainDbVfs": 6.02}}
    clock = next(f for f in pres(r=r)["figures"] if f["id"] == "clockPpm")["per"]
    assert list(clock) == ["L"], clock


def test_the_lock_row_counts_moments_and_says_a_failed_lock_in_hiss():
    r = rec("dc_dsd")
    for p in r["results"]["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "lock and switching":
                k["figures"]["channels"]["L"]["bursts"] = [1.25]
                k["figures"]["channels"]["R"]["bursts"] = [1.26]          # (one moment, on both channels at once)
    row = next(x for x in pres(r=r)["summary"]["rows"] if x["family"] == "dsdlock")
    assert row["found"] == "out of lock 1 time on 3 tones", row["found"]
    for p in r["results"]["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "lock and switching":
                k["word"] = "failed"
                for c in ("L", "R"):
                    k["figures"]["channels"][c].update(bursts=[], thdnDb=-12.0)
    row = next(x for x in pres(r=r)["summary"]["rows"] if x["family"] == "dsdlock")
    assert row["label"] == "failed" and "no moment" not in row["found"] and "hiss" in row["found"], row["found"]


def test_the_count_s_classes_a_played_check_missing_its_reading_and_a_procedure_never_built():
    r = rec("dc_quick")
    for p in r["results"]["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "level":                    # (the shorter set plays it: its reading missing is not "not played")
                k.update(word="not shown", reason="not-measured")
    r["results"]["checks"] = list(r["results"].get("checks") or []) + [
        {"id": "not.built", "text": "Not built yet, shown as dashes: one reading", "level": "warn"}]
    p = pres(r=r)
    rows = {x["family"]: x for x in p["summary"]["rows"]}
    assert rows["level"]["reason"] != "not-played" and "3 not played" in p["summary"]["line"]["text"]
    assert rows["notbuilt"]["labelWord"] != "inconclusive", rows["notbuilt"]


def test_the_record_s_words_say_what_the_record_says():
    cont = next(x for x in pres("dc_clean")["summary"]["rows"] if x["family"] == "continuity")
    assert cont["why"] == "10 could not show one frame, 3 could show no slip at all", cont["why"]
    full = next(r_ for r_ in pres("dc_clean")["checkTable"]["run"] if r_["family"] == "continuity")["whyWords"]
    assert "10 could not show a slip of one frame; 3 could show no slip at all" in full, full
    sec = next(s_ for s_ in pres("dc_clean")["record"] if s_["title"] == "Clock")
    over = next(r_ for r_ in sec["rows"] if "over the run" in r_[0])
    assert "fitted on" not in over[0] and over[0].endswith("across its records")
    assert NM.REASONS["one-crossed"]["why"] == "One channel's tone arrived on the other channel's input."
    t = json.dumps(pres("dc_dsd")["record"], ensure_ascii=False)
    assert "Lock and switching: not shown" not in t and "Lock and switching: not checked" in t


def test_a_one_letter_code_is_never_put_into_a_person_s_own_words():
    r = rec("dc_clean")
    r["results"]["dac"]["record"].setdefault("answers", {})["shows"] = "n"
    p = pres(r=r)
    rows = {a["name"]: a for a in p["asPlayed"]}
    assert rows["DUT filter, mode and firmware"]["run"] == "n"
    assert PR._by_name("n", {"n": "a low-level tone"}) == "n"
    assert PR._by_name("2^(n−1)", {"n": "a low-level tone"}) == "2^(n−1)"
    assert PR._by_name("Signal n", {"n": "a low-level tone"}) == "Signal a low-level tone"


def test_a_spectrum_kept_by_its_procedure_alone_keeps_its_view():
    r = rec("dc_clean")
    res = r["results"]
    views = (res.get("graph") or {}).get("views") or {}
    kept = [dict(s_, view="spectrum") for s_ in (views.get("spectrum") or {}).get("series") or []][:2] or [
        {"key": "powerLine:L", "label": "L", "view": "spectrum", "x": [60.0, 120.0], "y": [-140.0, -141.0], "role": "measured", "channel": "L", "kind": "line"}]
    for s_ in kept:
        s_["key"] = "powerLine:" + str(s_.get("channel") or "L")
    views.pop("spectrum", None)
    p0 = next(p for p in res["dac"]["results"] if any(str(x.get("key", "")).startswith("powerLine") for x in p.get("readings") or []))
    p0["series"] = list(p0.get("series") or []) + kept
    assert "spectrum" in [v["id"] for v in pres(r=r)["views"]]


def test_a_check_named_for_a_fault_shows_its_finding_between_its_name_and_its_verdict(tmp_path):
    """The owner, 13 December 2026: a check named for the fault it looks for (dac.names.FAULT_NAMED: Gain compression,
    Word-length reduction, Zero-data auto-mute, Out-of-band energy, De-emphasis) says what it found between its name
    and its verdict wherever the two stand together: its row's `finding` (what a program reads beside `name` and
    `labelWord`), the checks line and a notice where it failed, the CSV's checks and evidence, the report's line; "none
    found" where it passed with no words of its own. A check named for a property keeps "— confirmed"."""
    from app import engine as E
    from app import readings as RD
    from app import runpage as RPG
    # the converter check page: Word-length reduction confirmed, its finding the summary's Found
    r = json.loads(gzip.open(HERE / "check_dc_clean.json.gz").read())
    p = PR.present("dac", {"results": r["results"], "verdict": None, "runId": None, "own": None, "appVersion": "x"})
    row = next(x for x in p["checkTable"]["run"] if x["family"] == "dither")
    assert (row["name"], row["finding"], row["labelWord"]) == ("Word-length reduction", "No rounding to 16 bits detected", "confirmed")
    f = tmp_path / "a.csv"
    RD.write_csv(f, r.get("meas") or "thd", r)
    heads = [ln.split(",", 1)[1] for ln in f.read_text(encoding="utf-8").splitlines() if ln.startswith("evidence,")]
    assert "Word-length reduction: No rounding to 16 bits detected · confirmed" in heads, heads
    assert not any(h.startswith("Word-length reduction —") for h in heads)
    assert "Channel identification — confirmed" in heads and not any(x.get("finding") for x in p["checkTable"]["run"] if x["family"] == "channels")
    # a sweep's De-emphasis: "none found" where it passed, in the table's row, the CSV's checks and the report's line
    t = gzip.open(HERE / "sweep_dc_tvf.json.gz").read().decode("utf-8")
    r = json.loads(t)
    p = PR.present("tvf", {"results": r["results"], "verdict": None, "runId": None, "own": None, "appVersion": "x"})
    row = next(x for x in p["checkTable"]["run"] if x["family"] == "deemphasis")
    assert (row["name"], row["finding"], row["labelWord"]) == ("De-emphasis", "none found", "confirmed")
    lines = RPG.Page("tvf", r, p).check_lines()
    assert any(ln.endswith("De-emphasis: none found · confirmed") for ln in lines), lines
    f = tmp_path / "b.csv"
    RD.write_csv(f, "tvf", r)
    assert "De-emphasis,confirmed,none found," in f.read_text(encoding="utf-8")
    # ... and where it failed, what it found in the checks line, the notice and the run's flags, never "De-emphasis failed"
    r = json.loads(t.replace('{"name": "de-emphasis", "word": "confirmed"', '{"name": "de-emphasis", "word": "failed"')
                   .replace('"de-emphasis": "confirmed"', '"de-emphasis": "failed"'))
    p = PR.present("tvf", {"results": r["results"], "verdict": None, "runId": None, "own": None, "appVersion": "x"})
    assert p["checkTable"]["failedNames"] == ["De-emphasis: de-emphasis applied"], p["checkTable"]["failedNames"]
    assert any(n.get("head") == "De-emphasis: de-emphasis applied" for n in p.get("notices") or [])
    assert [x["text"] for x in E.run_flags("tvf", r["results"])][:1] == ["De-emphasis: de-emphasis applied"]


def test_no_check_is_named_with_a_leading_no_or_not():
    """The owner, 13 December 2026: a check is named for the thing tested, never "No gain compression": every check the
    program has (the converter's and the analogue registry, the Guide's topics, the list of names) and none begins
    with "No " or "Not "."""
    terms = json.loads((Path(__file__).resolve().parent.parent / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))
    names = ([v[0] for v in NM.FAMILIES.values()] + [n for _, n, _ in NM.ANALOGUE.values() if n] + [NM.ANALOGUE_UNNAMED[1]]
             + [v["title"] for v in NM.check_topics().values()] + [e["name"] for e in terms["terms"] if e["kind"] == "check"])
    assert len(names) > 100
    bad = sorted({n for n in names if re.match(r"(?:No|Not)\b", n)})
    assert not bad, bad


def test_a_format_not_asked_is_worded_as_the_record_words_it_in_as_played_and_the_report():
    """(0.29.0 left this) the As played comparison and the report worded an empty format "— (not asked)" where the record
    says "Not asked". One wording now, the record's."""
    from app import runpage as RPG
    r = _planted(answers={"shownRate": "48.0 kHz", "shownFormat": "Not asked", "volume": "", "fullScaleV": None, "shows": ""})
    p = pres(r=r)
    row = next(a for a in p["asPlayed"] if a["key"] == "shownFormat")
    # (0.39.0: the owner's "not entered (everywhere)": the stored "Not asked" said so, the record unchanged)
    assert row["run"] is None and row["why"] == "not entered"
    t = RPG.Page("dac", r, p).as_played()
    cells = [c for x in t["rows"] for c in x[1:]]
    assert "not entered" in cells and "— (not asked)" not in cells and "Not asked" not in cells
