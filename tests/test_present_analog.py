"""Frequency response, Output & input impedance, Impedance and CMRR drawn from their run's presentation
(app/present_analog.py), from runs of the simulated analyzer kept by 0.14.0 (tests/fixtures/present/analog, made by
make_analog_fixtures.py beside it): every figure the old tiles gave, with its bound, sign and unit; a channel the run
did not read a dash that says so; a sentence true for every run that shows it; the checks named, with their hover
lines, their (i) and a reason where they are not confirmed; a saved run opened without its recording read; and, on a
converter project, why these pages are not read there and where they are."""
from __future__ import annotations

import copy
import gzip
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import present as PR  # noqa: E402
from app import present_analog as PA  # noqa: E402
from dac import names as NM  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tests" / "fixtures" / "present" / "analog"
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
ALL = tuple(sorted(p.name[:-len(".json.gz")] for p in HERE.glob("*.json.gz") if not p.name.endswith("_empty.json.gz")))
EMPTY = tuple(sorted(p.name[:-len(".json.gz")] for p in HERE.glob("*_empty.json.gz")))


def rec(name: str) -> dict:
    with gzip.open(HERE / f"{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def pres(r: dict, limits=None, settings=None) -> dict:
    return PR.present(r["meas"], {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001",
                                  "created": r.get("created"), "appVersion": r.get("appVersion"),
                                  "settings": settings if settings is not None else r.get("settings")}, "as measured", limits)


LIMITS_ON = {"on": True, "fr": 0.1}


def graded(r: dict) -> dict:
    """A run whose limit is in force, as the page grades a run made with limits off once they are on."""
    r["verdict"] = dict(r["verdict"], limitsOn=True)
    return r


def fig(p: dict, fid: str) -> dict:
    return next(f for f in p["figures"] if f["id"] == fid)


def has(p: dict, fid: str) -> bool:
    return any(f["id"] == fid for f in p["figures"])


def row(ch: str, c: dict) -> str:
    """A channel as its card shows it: its figure and unit, where it was read, its standing where it is not a plain
    measurement ("[a bound]"), and why (tests/sweep_figures.py's rule)."""
    text = str(c.get("text") or "—")
    unit = c.get("unit") or ""
    shown = text + (" " + unit if unit and unit not in text and c.get("kind") not in ("word",) else "")
    st = c.get("standing")
    said = f"[{st}]" if st and st not in ("measured", "not measured") else ""
    return " ".join(x for x in (ch, shown, c.get("where") or "", said, c.get("why") or "") if x)


def rows(f: dict):
    return [row(ch, c) for ch, c in f["per"].items()]


def shown(p: dict) -> list:
    """Every word the page shows of a presentation: names, figures, reasons, details, checks, notices, tables."""
    out = [p["line"].get("head"), p["line"].get("text")] + [n["text"] for n in p["notices"]] + [x["text"] for x in p["flags"]]
    for f in p["figures"]:
        out += [f["name"], f.get("hover")] + [x for d in f.get("detail") or [] for x in d]
        out += [str(c.get(k)) for c in f["per"].values() for k in ("text", "unit", "where", "why", "alt") if c.get(k)]
    for r_ in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        out += [r_["name"], r_.get("hover"), r_.get("whyWords"), r_.get("do"), r_.get("labelWord")]
    for t in (p.get("tables") or []) + ([p["steps"]] if p.get("steps") else []):
        out += [t.get("title")] + list(t.get("head") or []) + [g[0] for g in t.get("top") or []] + [x for r_ in t["rows"] for x in r_] + [t.get("note")]
    return [x for x in out if x]


def detail(f: dict) -> dict:
    return {d[0]: d[1] for d in f.get("detail") or []}


# -- every fixture: the page's shape and its words ------------------------------------------------------------------------

def test_the_fixtures_cover_every_page_and_the_cases_the_brief_names():
    assert {rec(n)["meas"] for n in ALL} == set(PA.PAGES)
    assert {"fr_one", "zout_one", "cmrr_one", "fr_clipped", "fr_limit", "cmrr_lower", "zout_noload", "imp_mass"} <= set(ALL)
    assert {n.split("_")[0] for n in EMPTY} == set(PA.PAGES)
    assert all(rec(n)["appVersion"] == "0.14.0" for n in ALL)


@pytest.mark.parametrize("name", ALL)
def test_each_run_is_drawn_from_its_presentation_with_named_cards_and_checks(name):
    r = rec(name)
    p = pres(r)
    m = r["meas"]
    assert p["source"] == "analogue" and p["measurement"] == m and p["kind"] in ("tables", "sweep")
    cards = [f for f in p["figures"] if f["card"]]
    assert 1 <= len(cards) <= 4, [f["name"] for f in cards]
    for f in p["figures"]:
        assert f.get("hover") and len(f["hover"].split()) <= 12, (name, f["id"], f.get("hover"))
        assert f.get("topic") in HELP, (name, f["id"], f.get("topic"))
        for c in f["per"].values():
            # (a value the run took as known or as typed has no standing: never "measured", its reason says which)
            assert c["standing"] in PR.STANDINGS or f.get("count") or (c["standing"] is None and c["why"] in (
                "not playing", "as typed", "the analyzer's own, not measured")), (name, f["id"], c)
            if c.get("value") is None and not f.get("count"):
                assert c["text"] == "—" and c.get("why"), (name, f["id"], c)        # a dash always says why
    for r_ in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        assert r_["name"] and r_["hover"] and len(r_["hover"].split()) <= 12, (name, r_["name"])
        assert r_["topic"] in HELP, (name, r_["name"], r_["topic"])
        if r_["label"] != "confirmed":
            assert r_.get("whyWords"), (name, r_["name"])                    # a reason for every result not confirmed
    words = json.dumps(shown(p), ensure_ascii=False)
    assert not re.search(r"cmrrBalanced|\bgain1k\b|\bflatMin\b|\bdfMin\b|\bseriesLuH\b|\bz20k\b|\bat1k\b", words), name
    assert "NaN" not in words and "None" not in words and "undefined" not in words and "null" not in words, name


@pytest.mark.parametrize("name", EMPTY)
def test_a_run_kept_with_an_empty_result_has_no_presentation(name):
    r = rec(name)
    assert r["results"] == {} and pres(r) is None


def test_the_pages_are_on_the_shared_presentation_and_their_old_tiles_are_gone():
    assert set(PA.PAGES) <= set(PR.PAGES) and PR.ANALOGUE_ONLY == PA.PAGES
    tl = (ROOT / "app" / "ui" / "js" / "tiles.js").read_text(encoding="utf-8")
    for gone in ("    fr(res, S, v) {", "    imp(res) {", "    cmrr(res, S, v, all) {", "    zout(res, S) {", "const tsTiles", "const retakeTile",
                 "'Bandwidth, −3 dB'", "'Zout at 1 kHz'", "'Driver: fs'"):
        assert gone not in tl, gone


def test_every_card_topic_is_in_the_guide_as_written():
    for k, v in PA.card_topics().items():
        assert HELP.get(k) == v, k
        assert 2 <= len([x for x in re.split(r"(?<=[.!?])\s+(?=[A-Z])", v["paras"][0]) if x]) <= 3, k


# -- rule 1: what the old pages said, each still said (the tiles' tests, as presentation tests) --------------------------

def test_frequency_response_gives_every_figure_its_tiles_gave_with_its_bound_and_sign():
    r = graded(rec("fr"))
    p = pres(r, LIMITS_ON)
    C = r["results"]["channels"]
    assert [f["id"] for f in sorted(p["figures"], key=lambda x: x["order"]) if f["card"]] == ["gain1k", "departure", "lo3", "hi3"]
    assert rows(fig(p, "gain1k")) == ["LR +18.88 dB"]                    # (to two places, as the run's own line and check give it)
    dep = fig(p, "departure")
    assert rows(dep) == ["L −0.644 dB", "R −0.645 dB"] and detail(dep)["Read over"] == "20 Hz to 20 kHz"
    assert dep["said"]["reason"] == "over 20 Hz to 20 kHz"                        # (the band searched, on its card)
    assert fig(pres(rec("cmrr_iec")), "worst")["said"]["reason"] == "over 24.9 Hz to 16 kHz; IEC's 10 Ω imbalance"
    assert p["grade"]["figure"] == "departure" and "figures" not in p["grade"]        # (the limit on the reading it judges)
    assert fig(p, "lo3")["per"]["LR"]["text"] == "<10.7 Hz" and fig(p, "lo3")["per"]["LR"]["bound"] == "<"     # 10.62, up
    assert fig(p, "hi3")["per"]["LR"]["text"] == ">21.81 kHz" and fig(p, "hi3")["per"]["LR"]["bound"] == ">"   # 21819, down
    assert fig(p, "lo1")["per"]["LR"]["text"] == "15.7 Hz" and fig(p, "hi1")["per"]["LR"]["text"] == "20.83 kHz"
    assert detail(fig(p, "lo3"))["Against"] == "the passband's median"
    lo = fig(p, "flatMin")
    assert lo["name"] == "Response against 1 kHz, lowest" and fig(p, "flatMax")["name"] == "Response against 1 kHz, highest"
    assert [c["text"] for c in lo["per"].values()] == ["−0.644", "−0.645"] and not lo["per"]["L"].get("where")
    assert detail(lo) == {"Against": "the gain at 1 kHz", "Read over": "20 Hz to 20 kHz", "Smoothed": "the curve smoothed to 1/24 octave"}
    assert fig(p, "flatMax")["per"]["LR"]["text"] == "0.000"                                     # (+0.000 at three places: no sign)
    assert rows(fig(p, "phase20")) == ["LR +21.80°"] and rows(fig(p, "phase20k")) == ["LR −21.52°"]
    assert rows(fig(p, "gd20")) == ["LR 2.75 ms"]
    mt = r["results"]["match"]
    assert rows(fig(p, "match1k")) == ["R−L 0.000 dB"] and rows(fig(p, "matchMax")) == [f"R−L +0.002 dB at {PA._hz(mt['bandMaxAt'])}"]
    assert rows(fig(p, "phaseApart")) == [f"R−L −0.02° at {PA._hz(mt['phaseDevAt'])}"] and fig(p, "phaseApart10k")["per"]["R−L"]["text"] == "0.00°"
    thd = fig(p, "sweepThd")
    assert thd["per"]["L"]["text"] == f"{C['L']['sweepThd1k']:.1f}".replace("-", "−") and not thd["per"]["L"].get("where")
    assert rows(fig(p, "sweepThdMax")) == [f"L −77.6 dB at {PA._hz(C['L']['sweepThdMax']['hz'])}", f"R −77.6 dB at {PA._hz(C['R']['sweepThdMax']['hz'])}"]
    assert rows(fig(p, "stepRise")) == ["LR 51.2 µs"] and rows(fig(p, "stepOvershoot")) == ["LR 0.2 %"] and rows(fig(p, "stepSag")) == ["LR 9.5 %"]
    assert not has(p, "stepRing")                                   # (no ringing found: none given, as the old tile said none)
    assert detail(fig(p, "stepRise"))["A flat device reads"] == "51.1 µs here"
    assert rows(fig(p, "delay")) == ["LR 0.966 ms the device adds none"] and not fig(p, "delay")["per"]["LR"].get("where")
    assert "where the impulse response peaks" in detail(fig(p, "delay"))["How"]
    # inside the limit, with the limit in force: its band, each end a figure
    lim = fig(p, "withinLo")
    assert lim["name"] == "Inside the ±0.1 dB limit, low end" and rows(lim) == ["LR 52.3 Hz"] and rows(fig(p, "withinHi")) == ["LR 14.76 kHz"]
    assert p["grade"]["own"] == "fail"
    # one channel over the limit, the other inside it: the one over says so on the reading that breaks it
    r2 = graded(rec("fr"))
    r2["verdict"] = dict(r2["verdict"], perChannel={"L": False, "R": True}, limit=0.6)
    d = fig(pres(r2, LIMITS_ON), "departure")["per"]
    assert d["L"]["why"] == "over the ±0.6 dB limit" and not d["R"]["why"]
    # only this page's own limit marks a channel: another limit failing L leaves its departure unmarked; limits off, nothing
    r3 = graded(rec("fr"))
    r3["verdict"] = dict(r3["verdict"], perChannel={"L": False, "R": True}, ownPerChannel={"L": True, "R": True}, limit=1.0,
                         more=[{"reading": "gain1k", "state": "fail", "passes": {"L": False, "R": True}}])
    assert not any(c["why"] for c in fig(pres(r3, LIMITS_ON), "departure")["per"].values())
    assert not any(c["why"] for c in fig(pres(r2, {"on": False, "fr": 0.1}), "departure")["per"].values())
    # read against the right input only L is graded: R, the reference, is not shown under the verdict
    assert set(fig(pres(graded(rec("fr_ref")), LIMITS_ON), "departure")["per"]) == {"L"}
    # the response at the frequencies named under Read at: a row each, relative, gain and phase
    t = p["tables"][0]
    assert [x[0] for x in t["rows"]] == ["20 Hz", "100 Hz", "1 kHz", "10 kHz", "20 kHz"]
    assert t["rows"][0][1:7] == ["−0.644 dB", "−0.645 dB", "+18.24 dB", "+18.24 dB", "+21.80°", "+21.80°"]
    assert t["top"][1][0] == "Against 1 kHz" and "the analyzer's delay removed" in t["note"]


def test_inside_the_limit_is_said_only_where_the_limit_is_in_force():
    r = rec("fr")
    assert not has(pres(r, LIMITS_ON), "withinLo")                    # (graded with limits off: not in force)
    r = graded(r)
    assert not has(pres(r, {"on": False, "fr": 0.1}), "withinLo") and has(pres(r, LIMITS_ON), "withinLo")
    assert pres(r, LIMITS_ON)["line"]["limit"] == "limit FAIL: Deviation from 1 kHz, at most 0.1 dB"


def test_the_right_input_as_the_reference_names_l_over_r_and_leaves_the_reference_unjudged():
    r = graded(rec("fr_ref"))
    p = pres(r, LIMITS_ON)
    assert rows(fig(p, "lOverR1k")) == ["L over R 0.00 dB"] and rows(fig(p, "lOverRMax"))[0].startswith("L over R −0.0014 dB at ") and not has(p, "gain1k")
    assert fig(p, "lOverR1k")["card"] and rows(fig(p, "match1k")) == ["R−L 0.00 dB"]        # (signed R−L kept, as the old page had it)
    assert detail(fig(p, "phase20"))["Against"].startswith("L: against R, the reference; R: against the generator")
    assert detail(fig(p, "lOverRMax"))["Read over"] == "20 Hz to 20 kHz"
    assert p["columns"] == [["L", "L over R"], ["R", "R, the reference"]] and not fig(p, "flatMin")["per"]["L"].get("where")
    assert p["pageNote"].startswith("Read against the right input: L is L over R") and not any(f.get("note") for f in p["figures"])
    assert "pageNote" not in pres(rec("fr"))
    r["verdict"] = dict(r["verdict"], within={"L": {"lo": {"hz": 10.5, "beyond": True}, "hi": {"hz": 21900.0, "beyond": True}}})
    w = fig(pres(r, LIMITS_ON), "withinLo")
    assert w["per"]["R"]["why"] == "the reference: not judged" and w["per"]["R"]["standing"] == "not judged"
    assert w["per"]["L"]["text"] == "<10.5 Hz" and w["per"]["L"]["standing"] == "a bound"


def test_a_reference_that_read_no_signal_gives_no_l_over_r_figure():
    r = rec("fr")
    r["results"].update(reference="Generator", referenceMissing="IN R reads no signal")
    p = pres(r)
    f = fig(p, "lOverR1k")
    assert rows(f) == ["L over R — IN R reads no signal"] and "against the generator" in detail(f)["Read"]


def test_with_one_channel_playing_no_channel_match_or_phase_between_them_is_given():
    r = rec("fr")
    r["results"]["channelsPlayed"] = r["results"]["channelsRead"] = "L"
    r["results"]["match"].update(at1kDb=-116.911, bandMaxDb=29.878, bandMaxAt=30.8, phaseDevDeg=-179.36, phaseDevAt=30.8)
    p = pres(r)
    words = json.dumps(p["figures"], ensure_ascii=False)
    assert "116.9" not in words and "179.3" not in words and not has(p, "phaseApart")
    assert rows(fig(p, "match1k")) == ["R−L — needs both channels"]
    one = pres(rec("fr_one"))
    for f in one["figures"]:                                  # (the right channel never given the left's figure)
        assert "R" not in f["per"] and ("LR" not in f["per"] or f.get("count")), f["id"]


def test_the_span_flatness_reads_over_the_corners_reference_and_the_match_s_largest_difference():
    r = rec("fr")
    R = r["results"]
    R["match"].update(at1kDb=-0.5, bandDevDb=0.0, bandMaxDb=-0.5, bandMaxAt=20.0)
    R["flatSpan"] = [21.42, 18885.1]
    R["refHz"] = 100.0
    for c in "LR":
        R["channels"][c]["corners"]["against"] = "1 kHz"
        R["channels"][c]["corners"]["refHz"] = 100.0
    p = pres(r)
    assert rows(fig(p, "matchMax")) == ["R−L −0.500 dB at 20 Hz"]
    assert detail(fig(p, "flatMin"))["Read over"] == "21.4 Hz to 18.89 kHz"
    assert detail(fig(p, "lo3"))["Against"] == "the gain at 100 Hz" and fig(p, "flatMin")["name"] == "Response against 100 Hz, lowest"


def test_against_the_riaa_curve_the_phase_is_the_deviation_s_and_the_noise_method_measures_the_delay():
    r = rec("fr")
    r["results"]["target"] = "RIAA + IEC 7950 µs"
    p = pres(r)
    assert detail(fig(p, "phase20"))["Against"].startswith("against the RIAA + IEC curve: the deviation's phase")
    assert p["tables"][0]["top"][1][0] == "Against the RIAA + IEC curve"
    e = rec("fr")
    e["results"]["method"] = "Noise"
    for ch in e["results"]["channels"].values():
        ch.update(fittedDelayFrames=ch["delayFrames"] + 24.0, extraDelayUs=500.0)
    d = fig(pres(e), "delay")
    assert rows(d)[0].endswith("the device adds +500 µs") and "found by the noise" in detail(d)["How"] and "not measured" not in json.dumps(d)
    s = fig(pres(rec("fr_stepped")), "delay")
    assert rows(s)[0].endswith("the analyzer's own, not measured") and "doesn't measure" in detail(s)["How"]


def test_the_group_delay_at_20_hz_to_the_precision_it_holds_and_a_dash_where_the_sweep_starts_higher():
    r = rec("fr")
    r["results"]["channels"]["L"]["gd20us"] = 3978.94
    assert fig(pres(r), "gd20")["per"]["L"]["text"] == "3.98"
    r["results"]["channels"]["L"]["gd20us"] = None
    r["results"]["graph"]["L"]["f"] = [213.1] + r["results"]["graph"]["L"]["f"][1:]
    c = fig(pres(r), "gd20")["per"]["L"]
    assert c["text"] == "—" and c["why"] == "the sweep is read from 213.1 Hz"


def test_a_stepped_response_counts_its_tones_and_names_where_an_end_was_read():
    p = pres(rec("fr_stepped"))
    assert rows(fig(p, "steps")) == ["LR 31"] and fig(p, "phase20")["per"]["LR"]["where"] == "read at 20.5 Hz"
    assert fig(p, "lo3")["per"]["LR"]["text"] == "<20.6 Hz"
    assert p["tables"][0]["rows"][0][-1] == "read at 20.5 Hz"


def test_the_noise_method_gives_its_coherence_and_averages():
    p = pres(rec("fr_noise"))
    assert rows(fig(p, "coherence")) == ["LR 1.000"] and rows(fig(p, "coherenceMin"))[0].startswith("LR 1.00 at ")
    assert rows(fig(p, "averages"))[0].startswith("LR 16 overlap 0 %")


def test_the_loop_gain_s_margins_are_the_cards_of_a_loop_run_and_named_for_l_over_r():
    p = pres(rec("fr_loop"))
    assert [f["id"] for f in p["figures"] if f["card"]] == ["pmHigh", "gmHigh", "pmLow", "gmLow"]
    assert rows(fig(p, "pmHigh")) == ["L over R 17° at 4.61 kHz"] and rows(fig(p, "gmHigh")) == ["L over R 4.8 dB at 6.05 kHz"]
    assert rows(fig(p, "gmLow")) == ["L over R — the phase never reaches +180°"]
    assert rows(fig(p, "loop1k")) == ["L over R +16.41 dB"] and rows(fig(p, "feedback1k")) == ["L over R 17.1 dB"]
    assert rows(fig(p, "lOverR1k")) == ["L over R +16.41 dB"] and rows(fig(p, "match1k")) == ["R−L −16.41 dB"]   # (one rounding)
    marks = next(t for t in p["tables"] if t["id"] == "marks")
    at1k = next(r for r in marks["rows"] if r[0] == "1 kHz")
    assert "+16.41 dB" in at1k, at1k
    assert detail(fig(p, "loop1k"))["The loop"].startswith("read as −T")
    assert rows(fig(p, "closest")) == ["L over R 0.24 at 5 kHz"] and rows(fig(p, "peaking")) == ["L over R +12 dB at 5 kHz"]


def test_a_clipped_response_is_a_failed_check_and_a_notice_with_its_first_step():
    p = pres(rec("fr_clipped"))
    assert p["line"]["level"] == "bad" and p["line"]["head"] == "1 check failed"
    assert [n["text"] for n in p["notices"]] == ["The input clipped during the sweep: no figure here is the device's. Choose a higher input range and measure again."]
    row_ = p["checkTable"]["run"][0]
    assert row_["name"] == "Input clipped during the run" and row_["labelWord"] == "failed" and row_["material"]
    assert p["checkTable"]["failedNames"] == ["The input clipped during the sweep"]          # (its fault, never "… failed")
    for f in p["figures"]:                         # (no figure of a clipped run is the device's: each says so, its value kept)
        if not f.get("count"):
            assert all(c["standing"] == "clipped" for c in f["per"].values() if c.get("value") is not None), f["id"]
    assert "pageNote" not in p                                    # (said once, in its notice)
    gain = next(k for k in p["checks"] if k["id"].startswith("path.gain"))
    assert gain["evidence"]["words"].startswith("The gain read at 1 kHz") and "device's gain" not in gain["whyWords"] + gain["evidence"]["words"]
    lo3 = fig(p, "lo3")["per"]["LR"]
    assert lo3["standing"] == "clipped" and lo3["why"] == "beyond the sweep" and lo3["bound"] == "<"     # (its reason and sign kept)
    assert fig(p, "flatMax")["said"]["standing"] == "clipped"
    clean = pres(rec("fr"))
    assert not any(c["standing"] == "clipped" for f in clean["figures"] for c in f["per"].values())


def test_output_impedance_gives_every_figure_its_tiles_gave():
    r = rec("zout")
    p = pres(r)
    assert [f["id"] for f in p["figures"] if f["card"]] == ["z1k", "df1k", "worst", "change1k"]          # (no loudspeaker set)
    assert rows(fig(p, "z1k")) == ["LR 1.103 Ω"] and detail(fig(p, "z1k"))["From"] == "8 Ω then 4 Ω"
    assert fig(p, "z1k")["said"]["reason"] == "from 8 Ω then 4 Ω" and fig(p, "df1k")["said"]["reason"] == "against 8 Ω"
    assert rows(fig(p, "df1k")) == ["LR 7.26"] and rows(fig(p, "dfMin")) == ["LR 4.01"] and detail(fig(p, "df1k"))["Against"] == "8 Ω"
    assert rows(fig(p, "worst")) == ["LR 1.994 Ω at 16 kHz"]
    assert fig(p, "zLo")["name"] == "Output impedance at 26.4 Hz" and fig(p, "zHi")["name"] == "Output impedance at 16 kHz"
    assert detail(fig(p, "zLo"))["In the series"] == "the tone named 25 Hz"
    assert rows(fig(p, "seriesR")) == ["LR 1.101 Ω"] and rows(fig(p, "seriesL")) == ["LR 14.4 µH"]
    assert rows(fig(p, "change1k")) == ["LR −0.992 dB"] and detail(fig(p, "change1k"))["Into the second load"] == "at most 153.8 mW"
    t = p["steps"]
    assert t["title"] == "Every tone" and len(t["rows"]) == 15 and [g[0] for g in t["top"]][1:5] == ["|Z|", "Phase", "Damping factor", "Level change"]
    assert all(x.endswith(" Ω") or x == "—" for x in t["rows"][0][1:3])
    assert [r[0] for r in t["rows"]][::7] == ["26.4 Hz", "629.9 Hz", "16 kHz"]           # (as the program writes a frequency)


def test_the_ends_are_named_for_the_tones_measured_never_dashes():
    r = rec("zout")
    R = r["results"]
    # the series' own ends name them (25 Hz, 16 kHz); where a tone was played elsewhere its Detail says where, as Every tone has it
    named = pres(rec("zout"))
    # (an end is named for the tone it was read at, as Every tone's row says it; the series' name for it in its Detail)
    assert fig(named, "zLo")["name"] == f"Output impedance at {PA._hz(R['graph']['f'][0])}" == "Output impedance at 26.4 Hz"
    assert detail(fig(named, "zLo"))["In the series"] == "the tone named 25 Hz" and "In the series" not in detail(fig(named, "zHi"))
    R.pop("ends")
    for c in "LR":
        R["channels"][c].update(z20=None, z20k=None)
    p = pres(r)
    assert fig(p, "zLo")["name"] == f"Output impedance at {PA._hz(R['graph']['f'][0])}" and fig(p, "zLo")["per"]["LR"]["text"] == "1.101"
    assert fig(p, "zHi")["per"]["LR"]["text"] == "1.994"


def test_the_response_into_a_loudspeaker_names_the_frequency_it_is_against():
    p = pres(rec("zout_spk"))
    f = fig(p, "speaker")
    assert f["card"] and detail(f)["Against"] == "1 kHz" and detail(f)["The loudspeaker"].startswith("a simulated 8 Ω")
    assert rows(f) == ["LR 0.82 dB"] and rows(fig(p, "speakerMax"))[0].startswith("LR +0.33 dB at ") and rows(fig(p, "speakerMin"))[0].startswith("LR −0.49 dB at ")
    r = rec("zout_spk")
    r["results"]["speaker"]["refHz"] = 501.0
    assert detail(fig(pres(r), "speaker"))["Against"] == "501 Hz"


def test_an_input_s_impedance_is_its_own_page():
    p = pres(rec("zout_input"))
    assert [f["id"] for f in p["figures"] if f["card"]] == ["z1k", "rp", "cp", "zHi"]
    assert rows(fig(p, "z1k")) == ["LR 46.24 kΩ"] and fig(p, "z1k")["name"] == "Input impedance at 1 kHz"
    assert rows(fig(p, "cp")) == ["LR 324 pF"] and rows(fig(p, "change1k")) == ["LR −3.107 dB"]
    assert detail(fig(p, "z1k"))["Through"] == "10 kΩ in series, each leg (20 kΩ in all)"
    one_k = next(r for r in p["steps"]["rows"] if r[0] == "999 Hz" or r[0] == "1 kHz")
    assert "46.24 kΩ" in one_k and "−3.107 dB" in one_k, one_k                             # (the card's figure, the table's alike)
    assert fig(p, "z1k")["topic"] == "card_zin_z" and "Damping factor" not in json.dumps(p["steps"]["top"])


def test_a_run_with_no_load_first_says_so():
    p = pres(rec("zout_noload"))
    assert detail(fig(p, "z1k"))["From"] == "no load then 600 Ω"


def test_impedance_gives_the_driver_s_parameters_and_the_part_s_readings():
    p = pres(rec("imp"))
    assert [f["id"] for f in p["figures"] if f["card"]] == ["fs", "qts", "re", "zmax"]          # (free air: its |Z| at resonance)
    assert rows(fig(p, "fs")) == ["Part 42 Hz"] and rows(fig(p, "f1")) == ["Part 28.6 Hz"] and rows(fig(p, "f2")) == ["Part 61.5 Hz"]
    assert rows(fig(p, "re")) == ["Part 5.63 Ω the lowest |Z|"] and rows(fig(p, "r0")) == ["Part 10.9"]
    assert rows(fig(p, "qts")) == ["Part 0.386"] and rows(fig(p, "qms")) == ["Part 4.22"] and rows(fig(p, "qes")) == ["Part 0.425"]
    assert p["columns"] == [["Part", "The part"]] and rows(fig(p, "phase1k")) == ["Part +22.0°"]
    assert rows(fig(p, "zMin"))[0].startswith("Part 5.6") and rows(fig(p, "x1k")) == ["Part 361 µH"]
    m = pres(rec("imp_mass"))
    assert [f["id"] for f in m["figures"] if f["card"]] == ["fs", "qts", "re", "vas"]
    vas = fig(m, "vas")
    assert rows(vas) == ["Part 19.7 litres"] and rows(fig(m, "sd")) == ["Part 132 cm² as typed"] and detail(vas)["Paired with"] == "r0001, free air: fs 42 Hz"
    assert fig(m, "sd")["per"]["Part"]["standing"] is None                   # (a typed value is never "measured")
    assert detail(fig(m, "fs"))["On the cone"] == "10 g: the added-mass run"
    assert detail(fig(m, "qts"))["On the cone"] == "10 g; the free-air run gives the driver's own"
    assert rows(fig(m, "cms")) == ["Part 0.798 mm/N"] and not re.search(r"\d[eE][+-]?\d", json.dumps(m["figures"]))


def test_a_driver_with_no_resonance_says_why_and_a_part_with_none_shows_no_driver():
    r = rec("imp")
    r["results"]["ts"] = {"found": False, "why": "No |Z| peak with the phase crossing zero beside it between 10.5 Hz and 21.9 kHz."}
    assert rows(fig(pres(r), "fs")) == ["Part — No |Z| peak with the phase crossing zero beside it between 10.5 Hz and 21.9 kHz."]
    r["results"]["ts"] = None
    p = pres(r)
    assert not has(p, "fs") and [f["id"] for f in p["figures"] if f["card"]] == ["z1k", "r1k", "x1k", "zMin"]
    r = rec("imp")
    r["results"]["ts"] = dict(r["results"]["ts"], re=600.4, zmax=2403.0, r0=4.0, massG=None, pairedWith=None)
    p = pres(r)
    assert rows(fig(p, "re"))[0].startswith("Part 600 Ω") and rows(fig(p, "zmax"))[0].startswith("Part 2.4 kΩ")


def test_impedance_prints_a_negative_r_in_ohms_and_l_or_c_without_exponents():
    Zc = {"z20": 30.0, "z1k": 18.95, "phase1k": -90.0, "z20k": 2.0, "min": {"hz": 20000.0, "ohm": 2.0}, "max": {"hz": 20.0, "ohm": 30.0},
          "at1k": {"r": -18.94, "x": -159.2, "lH": None, "cF": 9.998e-07, "xBoundOhm": None}}
    r = {"meas": "imp", "results": {"meas": "imp", "rs": 1000.0, "part": "cap", "channels": {"Z": Zc}, "ts": None, "checks": []}}
    p = pres(r)
    assert rows(fig(p, "r1k")) == ["Part −18.94 Ω"] and rows(fig(p, "x1k")) == ["Part 1 µF"] and fig(p, "x1k")["name"] == "Capacitance at 1 kHz"
    Zc["at1k"] = {"r": 8.0, "x": 0.0, "lH": None, "cF": None, "xBoundOhm": 1.6e-05}
    x = fig(pres(r), "x1k")
    assert rows(x) == ["Part <0.01600 mΩ [a bound] no reactance measurable"] and x["per"]["Part"]["bound"] == "<"
    Zc.update(z1k=None, phase1k=None, at1k=None)
    p = pres(r)
    assert [fig(p, k)["per"]["Part"]["why"] for k in ("z1k", "r1k", "x1k")] == ["1 kHz not in the sweep"] * 3
    assert "—°" not in json.dumps(p["figures"], ensure_ascii=False)


def test_cmrr_gives_its_lowest_and_its_marks_as_its_tiles_did():
    p = pres(rec("cmrr"))
    assert [f["id"] for f in p["figures"] if f["card"]] == ["worst", "atMains", "at1k", "at10k"]
    assert rows(fig(p, "worst")) == ["LR 62.6 dB at 10 kHz"] and fig(p, "atMains")["name"] == "CMRR at 60 Hz"
    low = pres(rec("cmrr_lower"))
    w = fig(low, "worst")
    assert rows(w) == ["L >58 dB [a bound] near the floor: the lowest of 3 readings, ±2 dB each",
                       "R >59 dB [a bound] near the floor: the lowest of 4 readings, ±2 dB each"]
    assert w["said"]["reason"] == "near the floor, ±2 dB each; over 24.9 Hz to 16 kHz" and "near the floor" in detail(w)["A bound, “>”"]
    t = low["steps"]
    assert t["rows"][0][1].startswith("> ") and [g[0] for g in t["top"]][1:4] == ["CMRR", "Differential gain", "Common-mode gain"]
    iec = pres(rec("cmrr_iec"))
    assert [g[0] for g in iec["steps"]["top"]][1:5] == ["CMRR, lower leg", "Balanced source", "10 Ω in +", "10 Ω in −"]
    assert "IEC 60268-3" in detail(fig(iec, "worst"))["Method"] and "cmrrBalanced" not in json.dumps(iec, ensure_ascii=False)


def test_a_cmrr_mark_beside_one_uncounted_tone_says_so_and_a_hummed_one_names_the_hum():
    cm = {"meas": "cmrr", "channelsPlayed": "L", "checks": [],
          "channels": {"L": {"worst": {"db": 110.0, "hz": 1259.8, "bound": False}, "floorWorst": 121.0, "counted": 2, "at60": None, "at50": None, "at20k": None,
                             "at1k": {"hz": 1000, "db": None, "floor": 110.59, "tones": [632.8, 1259.8], "mixed": True},
                             "at10k": {"hz": 10000, "db": None, "floor": 121.4, "tones": [5021.5, 12500], "mixed": False}}, "R": None}}
    p = pres({"meas": "cmrr", "results": cm})
    assert rows(fig(p, "at1k"))[0] == "L >110 dB [a bound] the leak at one tone beside it is below the noise"
    assert rows(fig(p, "at10k"))[0] == "L >121 dB [a bound] the leak is below the noise"
    assert len(rows(fig(p, "at1k"))) == 1 and p["columns"] == [["L", "L"]]                 # (R not played: no cell of it)
    at = {"hz": 50.0, "db": None, "floor": 79.83, "tones": [41.0156, 62.9883], "mixed": True}
    for mark, graph in ((dict(at, hum=True), {"hum": [], "mainsOther": []}), (at, {"hum": [], "mainsOther": [62.9883, 124.5117]})):
        cm = {"meas": "cmrr", "channelsPlayed": "L", "graph": {"L": graph, "R": None}, "checks": [],
              "channels": {"L": {"worst": {"db": 62.3, "hz": 12500, "bound": False}, "floorWorst": 121.0, "counted": 2,
                                 "at50": mark, "at60": mark, "at1k": None, "at10k": None, "at20k": None}, "R": None}}
        p = pres({"meas": "cmrr", "results": cm}, settings={"noise": {"mains": 50}})
        f = fig(p, "atMains")
        assert f["name"] == "CMRR at 50 Hz" and rows(f)[0] == "L >79 dB [a bound] a bound: the hum at a tone beside it"


def test_cmrr_s_lowest_names_the_kind_of_bound_its_rows_show_and_none_for_a_figure():
    ch = {"worst": {"db": 62.3, "hz": 1000.0, "bound": True}, "floorWorst": 121.0, "counted": 2, "at50": None, "at60": None, "at1k": None, "at10k": None, "at20k": None}
    cm = {"meas": "cmrr", "channelsPlayed": "L", "graph": {"L": {"hum": [1000.0], "mainsOther": []}, "R": None}, "channels": {"L": ch, "R": None}, "checks": []}
    w = fig(pres({"meas": "cmrr", "results": cm}), "worst")
    assert rows(w)[0] == "L >62 dB at 1 kHz [a bound] a bound: the hum there"
    assert "hum" in detail(w)["A bound, “>”"] and "threshold" not in detail(w)["A bound, “>”"]
    cm["graph"]["L"]["hum"] = []
    w = fig(pres({"meas": "cmrr", "results": cm}), "worst")
    assert rows(w)[0] == "L >62 dB at 1 kHz [a bound] nothing came through there"
    assert detail(w)["A bound, “>”"] == "the floor there with the threshold on it"
    cm["channels"]["L"] = dict(ch, worst={"db": 62.3, "hz": 1000.0, "bound": False})
    w = fig(pres({"meas": "cmrr", "results": cm}), "worst")
    assert rows(w)[0] == "L 62.3 dB at 1 kHz" and "A bound, “>”" not in detail(w)


def test_one_channel_is_never_shown_for_the_other_on_any_page():
    for name in ("fr_one", "zout_one", "cmrr_one"):
        p = pres(rec(name))
        for f in p["figures"]:
            if f.get("count"):
                continue
            assert "LR" not in f["per"], (name, f["id"])
            assert "R" not in f["per"], (name, f["id"])                    # (the channel not played: no cell of it)
        assert p["columns"] == [["L", "L"]], name
        for t in (p.get("tables") or []) + ([p["steps"]] if p.get("steps") else []):
            assert "R" not in t["head"], (name, t["head"])


def test_an_older_record_without_the_fields_a_later_version_added_keeps_what_it_has():
    r = rec("zout")
    R = r["results"]
    for c in "LR":
        for k in ("dfForm", "dfComplex1k", "dfScalar1k", "watts2", "level", "changeMin"):
            R["channels"][c].pop(k, None)
    R.pop("ends")
    p = pres(r)
    assert rows(fig(p, "z1k")) == ["LR 1.103 Ω"] and rows(fig(p, "df1k")) == ["LR 7.26"] and rows(fig(p, "dfMin")) == ["LR 4.01"]
    assert "From" not in detail(fig(p, "df1k"))                     # (a record that kept no form: none said)
    f = rec("fr")
    for c in "LR":
        for k in ("readAt", "corners", "sweepThd1k", "sweepThdBound1k", "stepRiseUs"):
            f["results"]["channels"][c].pop(k, None)
    f["results"].pop("flatSpan")
    f["results"].pop("stepRiseFloorUs")
    q = pres(f)
    assert detail(fig(q, "flatMin"))["Read over"] == "20 Hz to 20 kHz" and fig(q, "lo3")["per"]["LR"]["why"] == "no reading"
    assert not has(q, "sweepThd") and not has(q, "stepRise")


# -- rule 3: words true for every run that shows them ----------------------------------------------------------------------

def test_a_run_with_nothing_to_report_says_so_and_a_noted_check_its_own_reason():
    p = pres(rec("zout"))
    assert p["line"]["head"] == "Nothing to report" and not p["notices"] and not p["flags"]
    q = pres(rec("fr"))
    assert q["line"]["head"] == "Measured cleanly" and q["checkTable"]["run"][0]["whyWords"].startswith("The device's gain at 1 kHz: +18.88 dB")


def test_the_card_count_and_the_steps_count_are_the_rows():
    for name in ("zout", "cmrr", "cmrr_lower", "zout_input"):
        p = pres(rec(name))
        n = len(p["steps"]["rows"])
        assert n == len(rec(name)["results"]["graph"]["f"])
        if name.startswith("cmrr"):                            # (CMRR's count of tones in the name of what came through)
            assert not has(p, "steps") and fig(p, "counted")["name"] == f"Tones that came through, of {n}"
        else:
            assert fig(p, "steps")["per"]["LR"]["text"] == str(n)


def test_an_older_record_s_channels_and_corners_reference_are_honoured():
    """A run kept before channelsPlayed (tone.channels) and before its corners said what they were against (the run's
    own Bandwidth setting, bwRef), read as the old page read them."""
    r = rec("fr")
    R = r["results"]
    R.pop("channelsPlayed", None)
    R.pop("channelsRead", None)
    R["tone"] = {"channels": "L"}
    R["channels"]["R"] = None
    p = pres(r)
    assert p["columns"] == [["L", "L"]] and set(fig(p, "gain1k")["per"]) == {"L"}
    r = rec("fr")
    for c in "LR":
        r["results"]["channels"][c]["corners"].pop("against", None)
    s = copy.deepcopy(r["settings"])
    s["fr"]["bwRef"] = "1 kHz"
    assert detail(fig(pres(r, settings=s), "lo3"))["Against"] == "the gain at 1 kHz"
    s["fr"]["bwRef"] = "Median"
    assert detail(fig(pres(r, settings=s), "lo3"))["Against"] == "the passband's median"


def test_a_part_s_impedance_keeps_its_megohms_and_a_typed_re_is_never_measured():
    r = rec("imp")
    r["results"]["channels"]["Z"].update(z1k=2.2e6)
    r["results"]["channels"]["Z"]["min"] = dict(r["results"]["channels"]["Z"]["min"], ohm=1.5e6)
    r["results"]["ts"] = None
    p = pres(r)
    assert rows(fig(p, "z1k")) == ["Part 2.200 MΩ"] and rows(fig(p, "zMin"))[0].startswith("Part 1.500 MΩ")
    r = rec("imp")
    r["results"]["ts"] = dict(r["results"]["ts"], reTyped=True, re=5.2)
    c = fig(pres(r), "re")["per"]["Part"]
    assert c["standing"] is None and c["why"] == "as typed"


def test_a_cmrr_mark_inside_the_sweep_whose_tone_was_left_out_is_not_outside_the_sweep():
    r = rec("cmrr")
    r["results"]["channels"]["L"]["at1k"] = None
    r["results"]["channels"]["L"]["at20k"] = None
    p = pres(r)
    assert fig(p, "at1k")["per"]["L"]["why"] == "not read: a tone beside it was left out"
    assert (fig(p, "at20k")["per"].get("L") or fig(p, "at20k")["per"]["LR"])["why"] == "outside the sweep"                  # (20 kHz: past its 16 kHz top)
    # a mark a tone lies on is read at that tone, said so; the table of tones read keeps its order, and says it is not sorted
    at1k = fig(pres(rec("cmrr_iec")), "at1k")["per"]
    assert all(c["where"] == "at 1 kHz" for c in at1k.values()), at1k
    assert "not sorted" in pres(rec("fr"))["tables"][0]["note"]


def test_the_closing_patch_s_small_points():
    """The sweep's THD in per cent in its Detail; a clipped run's delay makes no claim about the device; L over R and the
    match read against the right input to places enough to show their sign; the moved tone as its row says it."""
    p = pres(rec("fr"))
    C = rec("fr")["results"]["channels"]
    assert detail(fig(p, "sweepThd"))["In per cent"] == f"L {PR._pct(C['L']['sweepThd1k'])}; R {PR._pct(C['R']['sweepThd1k'])}"
    assert "In per cent" in detail(fig(p, "sweepThdMax"))
    d = fig(pres(rec("fr_clipped")), "delay")["per"]
    assert all(c["standing"] == "clipped" and "device" not in c["why"] for c in d.values()), d
    q = pres(rec("fr_ref"))
    assert rows(fig(q, "lOverRMax"))[0].startswith("L over R −0.0014 dB at ") and rows(fig(q, "matchMax"))[0].startswith("R−L +0.0014 dB at ")
    moved = next(k for k in pres(rec("cmrr_iec"))["checks"] if "→" in k["evidence"]["words"])
    assert moved["evidence"]["words"].endswith("63 Hz → 68.8 Hz") and moved["atNames"] == ["68.8 Hz"], moved["evidence"]["words"]


def test_a_start_of_these_pages_on_a_dac_project_answers_with_the_page_s_own_reason(tmp_path):
    from app.controller import ApiError, Controller
    from app.store import Store
    js = (ROOT / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    m = re.search(r"const ELSEWHERE = \{(.*?)\n  \};", js, re.S)
    assert dict(re.findall(r"(\w+): '([^']*)'", m.group(1))) == PA.ELSEWHERE             # (the window's line, word for word)
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.connect()
        c.new_project("DAC", {"dut": "none"})
        c.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "player": "This computer"}})
        for page in PA.PAGES:
            with pytest.raises(ApiError) as e:
                c.run(page)
            assert ("Not read on a DAC project. " + PA.ELSEWHERE[page]) in str(e.value), (page, str(e.value))
            assert "Analyzer outputs" not in str(e.value), (page, str(e.value))
    finally:
        c.shutdown()


def test_a_mains_of_50_hz_names_its_own_mark():
    r = rec("cmrr")
    s = copy.deepcopy(r["settings"])
    s["noise"]["mains"] = 50
    p = pres(r, settings=s)
    assert fig(p, "atMains")["name"] == "CMRR at 50 Hz" and fig(p, "atOther")["name"] == "CMRR at 60 Hz"


# Each check these pages keep without an id, as its producer words it (app.engine, app.zout, app.imp, app.ts, app.cmrr), the
# level it is stored with, and the reason it must be given: every one of the pages' own reasons is reached by one.
CHECK_CASES = {
    "fr": [("bad", "L over R can't be formed: Reference is Right input, but IN R heard nothing, so the readings are of L against the generator.", "right-ref-missing"),
           ("bad", "The input clipped during the sweep: choose a higher input range.", "clipped"),
           ("warn", "The tone at 20 Hz clipped the input and is left out of the flatness, the verdict and the curve: x.", "tones-clipped"),
           ("bad", "IN L: the device's delay, 3 ms, with the analyzer's own, is longer than the silence after the sweep.", "late-top"),
           ("warn", "IN L and IN R: a device this late (3 ms) leaves 5 of the 16 averages in the record: x.", "late-averages"),
           ("warn", "IN L: the phase turns more than a third of a cycle between the 10 kHz and 20 kHz tones, x.", "phase-unfollowed"),
           ("warn", "The sweep lasts 0.68 s at 48 kHz: too short for the harmonics' echoes to be gated out of the response, x.", "short-sweep"),
           ("warn", "Calibration is on but none is stored: measure the path without the device, then store that run as the calibration.", "cal-missing"),
           ("warn", "The calibration was made at 96 kHz, this run at 48 kHz: x.", "cal-other"),
           ("ok", "The calibration was read on the +6 dBV input range, this run on +0 dBV: x.", "cal-range"),
           ("warn", "Correction is on but no curve is imported.", "corr-missing"),
           ("warn", "The correction curve, on both inputs, cancels in L over R: x.", "corr-cancels"),
           ("warn", "The reference frequency, 1000 Hz, is outside the sweep: flatness has nothing to read against.", "ref-outside"),
           ("warn", "The sweep stopped early: stopped by hand.", "fr-stopped-early")],
    "zout": [("warn", "The left output fell by only 0.010 dB with the resistor in: x.", "drop-small"),
             ("warn", "The right output fell by 30 dB with the resistor in: x.", "drop-large"),
             ("bad", "The input clipped in a pass: choose a higher input range.", "clipped"),
             ("warn", "x Import one (a file, or an Impedance run of this project), or y.", "speaker-missing"),
             ("warn", "The imported curve covers 100 Hz to 20 kHz: x.", "speaker-cover"),
             ("warn", "The sweep doesn't reach 1 kHz: x.", "speaker-ref"),
             ("warn", "IN L: the output impedance reads over 5 kΩ at the top of the band and x.", "cap-untyped"),
             ("warn", "The left output's level changed by at most 0.0010 dB between the passes: x.", "load-unchanged"),
             ("bad", "The left output got louder with the smaller load: x.", "loads-reversed")],
    "imp": [("warn", "The part reads over 5 kΩ at the top of the band and no capacitance is typed for the node x.", "cap-untyped-node"),
            ("bad", "The input clipped: choose a higher input range.", "clipped"),
            ("warn", "The part reads 5 Ω to 60 kΩ, far from the 100 Ω resistor x.", "far-from-rs"),
            ("warn", "The resonance's peak (fs ÷ Qms, 5 Hz wide) spans only 2 of x.", "peak-narrow"),
            ("warn", "f1 × f2 ÷ fs² is 0.900, under x.", "coil-inductance"),
            ("warn", "The DC resistance typed, 4 Ω, is well under x.", "re-low")],
    "cmrr": [("bad", "The input clipped: choose a higher input range.", "clipped"),
             ("ok", "Nothing came through in the common-mode pass clear of the floor: x.", "cm-nothing-through"),
             ("warn", "The listening input hums at multiples of 50 Hz, but Mains is set to 60 Hz. x.", "mains-other"),
             ("warn", "2 tones of the common-mode pass read no more than the hum beside them puts there: x.", "cm-hum"),
             ("warn", "The second pass reads about what the first did: was the input rewired?", "not-rewired"),
             ("ok", "IEC 60268-3's method: x.", "iec-method")]}
# the reasons these pages brought (0.15.0), every one written for an analogue run
OWN_REASONS = ("right-ref-missing", "tones-clipped", "late-top", "late-averages", "phase-unfollowed", "short-sweep", "cal-missing",
               "cal-other", "cal-range", "corr-missing", "corr-cancels", "ref-outside", "fr-stopped-early", "drop-small", "drop-large",
               "speaker-missing", "speaker-cover", "speaker-ref", "cap-untyped", "load-unchanged", "loads-reversed",
               "cap-untyped-node", "far-from-rs", "peak-narrow", "coil-inductance", "re-low", "cm-nothing-through", "cm-hum",
               "not-rewired", "iec-method")
# nothing to do: a note, or a reading the part itself makes (the voice coil's inductance)
NOTHING_TO_DO = ("cal-range", "coil-inductance", "cm-nothing-through", "iec-method")


def test_the_reasons_dictionary_writes_no_key_twice():
    """A key written twice in REASONS keeps only its later entry: an analogue reason once lost to a converter's that way."""
    import ast
    tree = ast.parse((ROOT / "dac" / "names.py").read_text(encoding="utf-8"))
    node = next(n.value for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "REASONS" for t in n.targets))
    keys = [k.value for k in node.keys]
    assert len(keys) > 100 and not [k for k in set(keys) if keys.count(k) > 1]


def test_each_check_these_pages_keep_without_an_id_is_named_by_its_words_and_given_its_own_reason():
    reached = set()
    for m, cases in CHECK_CASES.items():
        r = rec({"fr": "fr", "zout": "zout", "imp": "imp", "cmrr": "cmrr"}[m])
        r["results"]["checks"] = [{"level": lv, "text": t} for lv, t, _ in cases]
        got = {x["evidence"]["words"]: x for x in pres(r)["checks"]}
        shown = {t: PA._plain_check({"text": t})["text"] for _, t, _ in cases}
        assert set(shown.values()) <= set(got), sorted(set(shown.values()) - set(got))
        for lv, t, code in cases:
            k = got[shown[t]]
            cid, why = NM.unnamed_check(m, {"text": t, "level": lv})
            assert why == code and k["reason"] == code, (m, t, why, k["reason"])
            fam = (NM.ANALOGUE.get(cid) or (None,))[0]
            assert fam and NM.topic(fam) in HELP, (m, cid)
            R = NM.REASONS[code]
            assert (k["cell"], k["tip"], k["do"]) == (R["cell"], R["tip"], R["do"]), (m, code, k)
            assert k["labelWord"] == {"bad": "failed", "warn": "inconclusive", "ok": "noted"}[lv], (m, code, k["labelWord"])
            said = " ".join((k["cell"], k["tip"], k["do"], R["why"]))
            assert not any(w in said for w in ("DAC", "997", "converter", "rate-check")), (code, said)   # (never a converter's words)
            reached.add(code)
    assert set(OWN_REASONS) <= reached, sorted(set(OWN_REASONS) - reached)


def test_every_reason_of_these_pages_not_confirmed_says_what_to_do_where_there_is_something():
    for code in OWN_REASONS:
        R = NM.REASONS[code]
        assert len(R["tip"].split()) <= 12 and len(R["cell"]) <= NM.CELL_MAX, code
        assert bool(R["do"]) == (code not in NOTHING_TO_DO), code
    r = rec("fr")
    r["results"]["checks"] = [{"level": "warn", "text": "Calibration is on but none is stored: measure the path without the device, then store that run as the calibration."},
                              {"level": "bad", "text": "IN L: the device's delay, 3 ms, with the analyzer's own, is longer than the silence after the sweep."}]
    said = [n["text"] for n in pres(r)["notices"]]
    assert any(t.endswith("Measure the path without the device, then store that run as the calibration.") for t in said), said
    assert any(t.endswith("Measure with the Stepped method, which waits for each tone.") for t in said), said


def test_a_warning_is_inconclusive_and_a_failure_failed_as_the_run_stored_them():
    r = rec("zout")
    r["results"]["checks"] = [{"level": "warn", "text": "The left output's level changed by at most 0.0010 dB between the passes: was the load swapped?"},
                              {"level": "bad", "text": "The right output got louder with the smaller load: the loads look swapped."}]
    p = pres(r)
    words = {x["name"]: x["labelWord"] for x in p["checkTable"]["run"]}
    assert words == {"Load swapped between the passes": "failed"}          # (one row, its worst member's word)
    member = {k["id"].split(":")[0]: (k["verdict"], k["labelWord"]) for k in p["checks"]}
    assert member == {"zout.load_unchanged": ("cannot tell", "inconclusive"), "zout.loads_reversed": ("failed", "failed")}
    assert p["notices"][0]["level"] == "bad" and p["notices"][0]["text"].startswith("The level moved the wrong way")
    assert len(p["notices"]) == 2 and p["notices"][1]["text"] == "The level barely moved between the loads. Swap the load between the passes, or use loads further apart."


def test_every_hover_line_and_check_word_of_these_pages_is_twelve_words_or_fewer():
    for fam in {v[0] for k, v in NM.ANALOGUE.items() if k.split(".")[0] in ("fr", "zout", "zin", "imp", "ts", "cmrr")}:
        assert len(NM.hover(fam).split()) <= 12 and NM.info(fam), fam


# -- rule 2: a saved run opens as measured, its recording never read ----------------------------------------------------------

@pytest.fixture
def saved(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved runs", {"dut": "device"})
    path = Path(c.session.path)
    pj = json.loads((path / "project.json").read_text(encoding="utf-8"))
    ids = {}
    (path / "runs").mkdir(exist_ok=True)
    for i, name in enumerate(ALL + EMPTY + ("none",), start=1):
        r = copy.deepcopy(rec(name if name != "none" else "cmrr"))
        rid = f"r{i:04d}"
        r["id"] = rid
        if name == "none":
            r["results"] = None
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": r["meas"], "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[name] = rid
    pj["runCount"] = len(ids)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def _counting(monkeypatch, c):
    from app import engine as E
    calls = {"analyse": 0, "raw": 0}

    def count(k):
        def f(*a, **kw):
            calls[k] += 1
            raise AssertionError(f"{k} called on opening")
        return f
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, count("analyse"))
    monkeypatch.setattr(type(c.session), "raw", lambda self, rid: count("raw")())
    return calls


def test_opening_a_saved_run_of_these_pages_reads_nothing_of_its_recording(saved, monkeypatch):
    """Each run opened as a person opens it, its page asked for again, its overlay as measured, another view chosen, the
    run opened once more: the analysis and the loading of the recording are counted, and neither is called. A run kept
    with no results, or an empty one, says so and offers to analyse it, never another run's figures."""
    from app import settings as ST
    c, ids = saved
    calls = _counting(monkeypatch, c)
    for name, rid in ids.items():
        if name in EMPTY or name == "none":
            continue
        got = c.open_run(rid)
        m = got["measurement"]
        assert got["runId"] == rid and got["analysis"] == "as measured" and got["present"]["mode"]["runId"] == rid, name
        assert got["results"] == c.session.run_record(rid)["results"], name
        assert c.results(m)["present"]["figures"], name
        assert c.run_results(rid, "measured")["results"] == got["results"]
        view = next((k for k, f in ST.SCHEMA[m].items() if f.kind == "view" and getattr(f, "choices", None)), None)
        if view:
            c.patch_settings({m: {view: ST.SCHEMA[m][view].choices[-1]}})
        assert c.results(m)["runId"] == rid and c.results(m)["present"]["mode"]["runId"] == rid
        c.open_run(rid)
    for name in EMPTY + ("none",):
        got = c.open_run(ids[name])
        assert got.get("noResults") and got["results"] is None and got["runId"] == ids[name] and "present" not in got, name
        assert c.run_results(ids[name], "measured").get("noResults"), name
    assert calls == {"analyse": 0, "raw": 0}, calls


def test_an_added_mass_run_s_pairing_reads_no_recording_on_opening_any_page(tmp_path, monkeypatch):
    """The free-air run an added-mass run pairs with, kept before its driver's readout was stored: whether the pairing
    has moved is asked on every page's results (all_changes), and it must not load that run's recording to answer."""
    from app import engine as E
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Pairing", {"dut": "device"})
        free, mass = rec("imp"), rec("imp_mass")
        free["results"].pop("ts", None)                # (a free-air run from before the readout was kept)
        a = c.session.add_run("imp", free["settings"], E.Raw("imp", 48000, {}), free["results"], free.get("verdict"))
        mass["results"]["ts"]["pairedWith"] = a["id"]
        b = c.session.add_run("imp", mass["settings"], E.Raw("imp", 48000, {}), mass["results"], mass.get("verdict"))
        f = c.session.add_run("fr", rec("fr")["settings"], E.Raw("fr", 48000, {}), rec("fr")["results"], rec("fr").get("verdict"))
        calls = _counting(monkeypatch, c)
        c.open_run(b["id"])
        c.all_changes()
        c.results("imp")
        c.open_run(f["id"])
        c.results("fr")
        c.state()
        assert calls == {"analyse": 0, "raw": 0}, calls
    finally:
        c.shutdown()


def test_a_pairing_that_moved_to_an_older_free_air_run_kept_before_its_readout_is_seen_reading_nothing(tmp_path, monkeypatch):
    """The free-air run an added-mass run was paired with removed: the candidate is now an older free-air run kept before
    its resonance figures were stored. That the pairing moved is known from its id alone, nothing loaded."""
    from app import engine as E
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Pairing moved", {"dut": "device"})
        free, mass = rec("imp"), rec("imp_mass")
        old = copy.deepcopy(free)
        old["results"].pop("ts", None)
        o = c.session.add_run("imp", old["settings"], E.Raw("imp", 48000, {}), old["results"], old.get("verdict"))
        f = c.session.add_run("imp", free["settings"], E.Raw("imp", 48000, {}), free["results"], free.get("verdict"))
        mass["results"]["ts"]["pairedWith"] = f["id"]
        b = c.session.add_run("imp", mass["settings"], E.Raw("imp", 48000, {}), mass["results"], mass.get("verdict"))
        c.open_run(b["id"])
        calls = _counting(monkeypatch, c)
        assert c.all_changes()["imp"]["extras"] is False
        c.delete_run(f["id"])
        c.open_run(b["id"])
        assert c.all_changes()["imp"]["extras"] is True and o["id"] != f["id"]
        assert calls == {"analyse": 0, "raw": 0}, calls
    finally:
        c.shutdown()


def test_a_loudspeaker_curve_imported_or_cleared_leaves_a_run_as_measured_unread(tmp_path, monkeypatch):
    """Output & input impedance's run on show as measured: importing a loudspeaker's curve, or clearing it, reads nothing
    of its recording and shows the stored result, the change said beside it, until "Analyse again now"."""
    from app import engine as E
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Speaker", {"dut": "device"})
        z = rec("zout")
        a = c.session.add_run("zout", z["settings"], E.Raw("zout", 48000, {}), z["results"], z.get("verdict"))
        c.open_run(a["id"])
        calls = _counting(monkeypatch, c)
        c.set_speaker(points=[[20, 8.0, 0.0], [1000, 9.0, 10.0], [20000, 16.0, 40.0]], name="a box")
        got = c.results("zout")
        assert got["analysis"] == "as measured" and got["results"] == z["results"] and not got["results"].get("speaker")
        assert c.all_changes()["zout"]["extras"] is True                   # (the change said beside the run)
        c.set_speaker(points=None)
        assert c.results("zout")["analysis"] == "as measured"
        assert calls == {"analyse": 0, "raw": 0}, calls
    finally:
        c.shutdown()


def test_the_counting_test_would_catch_a_page_that_reads_its_recording(saved, monkeypatch):
    """The control: Output & input impedance taken off the pages built on their presentation (as it was before this
    version), opening its run reads the recording again, and the count sees it."""
    c, ids = saved
    monkeypatch.setattr(PR, "PAGES", tuple(x for x in PR.PAGES if x != "zout"))
    monkeypatch.setattr(c, "_stored_as_read", lambda m, rid: None)
    seen = []
    monkeypatch.setattr(type(c.session), "raw", lambda self, rid: seen.append(rid) or (_ for _ in ()).throw(AssertionError("read")))
    try:
        c.open_run(ids["zout"])
    except Exception:
        pass
    assert seen, "the control saw nothing read"


def test_a_saved_cmrr_run_names_the_mains_it_was_made_on_not_today_s(saved):
    c, ids = saved
    c.patch_settings({"noise": {"mains": 50}})
    got = c.open_run(ids["cmrr"])
    assert next(f for f in got["present"]["figures"] if f["id"] == "atMains")["name"] == "CMRR at 60 Hz"


# -- a converter project: why these pages are not read there, and where -----------------------------------------------------

def test_a_converter_project_s_state_gives_the_latest_frequency_sweep_s_response_and_none_without_one(tmp_path):
    from app import engine as E
    from app.controller import Controller
    from app.store import Store
    with gzip.open(ROOT / "tests" / "fixtures" / "present" / "sweep_dc_tvf.json.gz", "rt", encoding="utf-8") as f:
        sweep = json.load(f)
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("DAC", {"dut": "none"})
        c.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files"}})
        assert c.dac_info()["response"] is None
        info = c.session.add_run("tvf", c.settings, E.Raw("tvf", 48000, {}), sweep["results"], sweep.get("verdict"))
        resp = c.dac_info()["response"]
        want = next(f for f in PR.present("tvf", {"results": sweep["results"], "runId": info["id"]})["figures"] if f["id"] == "responseDeparture")
        assert resp["runId"] == info["id"] and resp["name"] == want["name"] and resp["format"] == sweep["results"]["dac"]["format"]
        assert {k: v["text"] for k, v in resp["per"].items()} == {k: v["text"] for k, v in want["per"].items()}
        c.patch_settings({"dac": {"source": "Analyzer outputs"}})
        assert c.dac_info()["response"] is None                 # (an analogue project: nothing said of a DAC's sweep)
    finally:
        c.shutdown()


def test_the_window_says_why_these_pages_are_not_read_on_a_converter_project_in_one_line_each():
    js = (ROOT / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    m = re.search(r"const ELSEWHERE = \{(.*?)\n  \};", js, re.S)
    said = dict(re.findall(r"(\w+): '([^']*)'", m.group(1)))
    assert set(said) == set(PA.PAGES)
    assert said["fr"] == "A DAC’s frequency response is read with steady stepped tones, on the Stepped frequency sweep page."
    for page, t in said.items():
        assert t.count(".") == 1 and "DAC" in t, page               # one sentence, said of a DAC, and where it is read
        assert "has none" not in t and "none of" not in t, page                 # (what is so, never that a DAC "has none")
    assert "data-act=\"present-sweep\"" in js and "Open the Stepped frequency sweep" in js
    main = (ROOT / "app" / "ui" / "js" / "main.js").read_text(encoding="utf-8")
    assert "QA.on('present-sweep'" in main and "QA.present.choose('tvf', 'response')" in main
    pages = (ROOT / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "viaDac ? 'Read in Stepped frequency sweep'" in pages
    panels = (ROOT / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "Not used on a DAC project: " in panels
