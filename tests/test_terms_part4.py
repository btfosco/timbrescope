"""Part 4 of the names (docs/terminology.md, decided by the owner on 13 December 2026, built in 0.26.0): the results and
words found while part 2 was built (f-1 to f-12) and four names left from part 1 (p-161 to p-164). A renamed result is
also a limit rule's address (the list's `readings`), a CSV row keeps its key, a person's labels typed for Data logging's
readings by hand are never renamed, and nothing a run stored is rewritten."""
from __future__ import annotations

import copy
import csv
import gzip
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import present as PR  # noqa: E402
from app import readings as RD  # noqa: E402
from app import runpage as RP  # noqa: E402
from app import terms as TM  # noqa: E402

HERE = Path(__file__).resolve().parent / "fixtures" / "present"


def _load(name):
    return json.load(gzip.open(HERE / name, "rt", encoding="utf-8"))


def test_each_row_is_decided_and_built_with_its_former_names():
    by = {}
    for e in TM.load()["terms"]:
        for i in e.get("ids") or []:
            by.setdefault(i, []).append(e)
    for i in [f"f-{n}" for n in range(1, 13)] + ["p-161", "p-162", "p-163", "p-164"]:
        assert by.get(i), i
        for e in by[i]:
            assert e["status"] in ("decided", "kept") and e.get("built", True), (i, e["name"])
    names = {e["name"]: e for e in TM.load()["terms"]}
    for new, old in (("Mains hum re maximum output level", "Mains hum against the full-level output"),
                     ("Maximum input level (DSD)", "Highest usable level"), ("Maximum output level (DSD)", "Output at the highest usable level"),
                     ("Frequency response flatness", "Response, largest departure from 997 Hz"), ("Noise spectral density", "Noise density"),
                     ("RMS level, mean", "Level, mean"), ("Level (equivalent sine)", "Level, peak as a sine"),
                     ("Peak-to-peak level", "Level, peak to peak"), ("Lower ±1 dB point", "±1 dB, low end"),
                     ("Repeatability", "Spread over the repeats"), ("Maximum output re rated output", "Maximum output against the rated output"),
                     ("THD, THD+N and SNR", "Distortion of what came back"), ("Not judged", "Not graded"),
                     ("Sequence editor", "Sequence creator")):
        assert old in names[new]["was"], (new, old)
    assert names["Output 3 dB over the maximum input level"]["status"] == "kept"


@pytest.mark.parametrize("meas,old,new", [
    ("trend", "Level, first", "RMS level, first"), ("trend", "Level, span", "RMS level, highest less lowest"),
    ("trend", "Level, largest jump", "RMS level, largest jump"), ("imd", "Level, peak as a sine", "Level (equivalent sine)"),
    ("wave", "Level, peak to peak", "Peak-to-peak level"), ("fr", "±1 dB, low", "Lower ±1 dB point"),
    ("fr", "±1 dB, high", "Upper ±1 dB point"), ("thd", "Noise density at 1 kHz, tone on", "Noise spectral density at 1 kHz, tone on"),
    ("gen", "Noise density at 1 kHz, tone on", "Noise spectral density at 1 kHz, tone on")])
def test_a_limit_rule_kept_under_the_former_row_name_reads_today_s_row_and_the_csv_keeps_the_key(meas, old, new):
    assert TM.reading_now(meas, old) == new and TM.reading_was(meas, new) == old
    assert TM.reading_now("zout", old) == old                    # (by its measurement only)


def test_the_renamed_rows_stand_in_the_tables_of_kept_runs():
    """The rows 0.25.0 named so, in the kept runs that hold them, read today's names; tests/test_terms.py holds every row
    main gave each kept run against today's table through the list."""
    want = {"words_wa_trend.json.gz": ("trend", "RMS level, first"), "words_wa_imd.json.gz": ("imd", "Level (equivalent sine)"),
            "words_wa_wave.json.gz": ("wave", "Peak-to-peak level"), "words_wa_fr.json.gz": ("fr", "Lower ±1 dB point")}
    for f, (m, name) in want.items():
        r = _load(f)
        names = [row[0] for row in RD.readings_rows(m, r["results"], (r.get("settings") or {}).get(m))]
        assert name in names, (f, names[:20])
        assert not any(n.startswith(("Level, peak", "±1 dB,", "Level, first")) for n in names), (f, names)


LABELS = ["Level, mean", "Level, peak to peak", "±1 dB, low end", "Not graded", "Spread over the repeats"]


def _by_hand():
    r = _load("pages_ax_trend_hand.json.gz")
    res = copy.deepcopy(r["results"])
    h = res["hand"]
    old = list(h["labels"])
    h["labels"] = LABELS[:len(old)]
    h["what"] = "Level, first to last"
    h["numeric"] = False
    for row in h.get("rows") or []:
        if row.get("label") in old:
            row["label"] = LABELS[old.index(row["label"])]
    return r, res


def test_labels_typed_for_readings_by_hand_are_never_renamed(tmp_path):
    """Data logging by hand: the label typed for each reading, and what was varied, are a person's words (app.present
    own_words): a former name typed as one stays letter for letter in the presentation, the report's page and the CSV,
    beside the statistics that are now RMS level's."""
    r, res = _by_hand()
    got = {"results": res, "verdict": r.get("verdict"), "runId": "r0001", "settings": r.get("settings"), "appVersion": r.get("appVersion")}
    pres = PR.present("trend", got)
    text = json.dumps(pres, ensure_ascii=False)
    n = len(res["hand"]["labels"])
    for lab in LABELS[:n]:
        assert json.dumps(lab, ensure_ascii=False)[1:-1] in text, lab
    assert "RMS level, mean" in [f["name"] for f in pres["figures"]]
    assert "level, first to last" in text                         # (what was varied, as typed, in the level's detail)
    for lab, now in (("Level, mean", "RMS level, mean"), ("Level, peak to peak", "Peak-to-peak level"), ("±1 dB, low end", "Lower ±1 dB point"),
                     ("Not graded", "Not judged")):
        if lab in LABELS[:n]:
            table = json.dumps(pres.get("tables"), ensure_ascii=False)
            assert lab in table and now not in table, (lab, now)
    pg = RP.Page("trend", dict(r, results=res), pres)
    assert pg is not None
    f = tmp_path / "hand.csv"
    RD.write_csv(f, "trend", dict(r, results=res))
    cells = [c for row in csv.reader(io.StringIO(f.read_text(encoding="utf-8"))) for c in row]
    for lab in LABELS[:n]:
        assert lab in cells or any(c.startswith(lab) or lab in c for c in cells), lab
    assert not any(c in ("Peak-to-peak level", "Lower ±1 dB point") for c in cells)


def test_the_words_guard_finds_a_one_word_setting_after_and_or_the_in_a_message():
    """0.25.0's sweep notice named Measurement bandwidth by its former one-word name, "Band", after "and" and after
    "the", where the guard did not look; it looks there now, before the message's punctuation, and not in prose. It
    found six messages that said "between From and To" and a Guide paragraph's "and Slices", each put right."""
    import terms_check as TC
    from app import terms as TM
    terms = TM.load()
    if "Band" in TM.shown_names(terms):                 # (as the planted cases of tests/test_terms.py: Band as a retired label)
        terms = dict(terms, terms=[e for e in terms["terms"] if TM.norm(e["name"]) != "Band"])
    bad = TC.findings_retired([], [("app/x.py:1", "Harmonics outside the band: THD+N reads low. Raise Analyzer sample rate (Analyzer page) and Band."),
                                   ("app/x.py:2", "Widen the Band, at an Analyzer sample rate that offers it."),
                                   ("app/x.py:5", "no frequencies between From and To"),
                                   # (the Guide's "and Slices", of the Waterfall's settings: taken out in 0.32.0; another one-word former label)
                                   ("app/x.py:6", "dBr reference, Spot frequencies and Reference."),
                                   ("app/x.py:3", "Band the tones by octave."), ("app/x.py:4", "the band and the weighting"),
                                   ("app/x.py:7", "The search covers and reaches."), ("app/x.py:8", "Weightings 467 and 468.")], terms=terms)
    for k in ("app/x.py:1", "app/x.py:2", "app/x.py:5", "app/x.py:6"):
        assert any(k in b for b in bad), (k, bad)
    assert not any(k in b for b in bad for k in ("app/x.py:3", "app/x.py:4", "app/x.py:7", "app/x.py:8")), bad
    from app import present_sweeps as PS
    src = Path(PS.__file__).read_text(encoding="utf-8")
    assert "and Measurement bandwidth." in src and "Widen Measurement bandwidth, at an Analyzer sample rate" in src


def _tvf(note=None, drop=(), dsd=False, unread=None):
    r = _load("words_wc_tvf.json.gz")
    res = copy.deepcopy(r["results"])
    if dsd:
        res["dac"].setdefault("record", {})["format"] = "DSD64"
    for p in res["dac"]["results"]:
        rows = []
        for x in p.get("readings") or []:
            if str(x.get("key", "")).startswith("response:"):
                if x.get("channel") in drop:
                    continue
                if note is not None:
                    x["notes"] = [note for n in x.get("notes") or [] if "tone's level" in str(n) and note]
                if unread and x.get("channel") == "R":
                    x.update(value=None, reason=unread, standing=None)
            rows.append(x)
        p["readings"] = rows
    pres = PR.present("tvf", {"results": res, "runId": "r0001", "settings": r.get("settings"), "appVersion": r.get("appVersion")})
    return next(f for f in pres["figures"] if f["id"] == "responseDeparture")


@pytest.mark.parametrize("note,ref", [(None, "997 Hz"), ("against dsd:f:1000", "1 kHz"), ("against dsd:t20", "1 kHz"),
                                      ("against dsd:f:1250", "1.25 kHz")])
def test_a_converter_s_flatness_names_the_reference_its_run_read_against(note, ref):
    """f-3: the line under the figure and its Detail give the frequency the run read the response against: 997 Hz on
    PCM, a DSD run's own tone (dac.meas.dsd.s7_response: dsd:f:1000, else dsd:t20 at 1 kHz, else the nearest point)."""
    f = _tvf(note)
    assert f.get("short") == "re " + ref and f["said"]["reason"] == "re " + ref, (f.get("short"), f["said"])
    assert f["detail"][0][1].startswith(ref + ","), f["detail"]


@pytest.mark.parametrize("drop", [("R",), ("L", "R")])
def test_a_channel_without_its_reading_keeps_its_own_reason_never_the_reference(drop):
    f = _tvf(None, drop)
    assert "short" not in f and "re 997 Hz" not in json.dumps(f["said"]), (f.get("short"), f["said"])
    for c in drop:
        assert "re 997 Hz" not in json.dumps(f["per"].get(c) or f["per"].get("LR") or {}), f["per"]
    if drop == ("L", "R"):                             # (a PCM run with nothing read: still its 997 Hz tone, no line)
        assert f["detail"][0][1].startswith("997 Hz,"), f["detail"]


@pytest.mark.parametrize("dsd,want", [(False, "re 997 Hz"), (True, None)])
def test_a_run_that_says_nothing_of_its_reference_is_pcm_s_997_hz_and_a_dsd_run_s_nothing(dsd, want):
    """A sweep kept by an earlier version keeps no note of its reference: on PCM it was read against its 997 Hz tone,
    as 0.25.0's name said; on DSD the line and the Detail row are left out, never "not read"."""
    f = _tvf("", dsd=dsd)
    assert f.get("short") == want, f.get("short")
    rows = [d for d in f["detail"] if d[0] == "Against"]
    assert (rows[0][1].startswith("997 Hz,") if want else rows == []), f["detail"]
    assert "not read" not in json.dumps(f)


def test_a_channel_whose_reference_could_not_be_read_says_so_in_words():
    f = _tvf("against dsd:f:1000", dsd=True, unread="the reference dsd:f:1000 could not be read: the tone was not found in the capture")
    text = json.dumps(f, ensure_ascii=False)
    assert "dsd:f" not in text and "the reference dsd" not in text, text[:600]
    r = f["per"].get("R") or {}
    assert r.get("why") == "its reference tone not found in the capture", r
    assert [d for d in f["detail"] if d[0] == "Against"][0][1].startswith("1 kHz,"), f["detail"]


OWN_L = ["Tap L2", "L2.wav", "sweep re L2.wav", "L1 and L2 (mine)"]


@pytest.mark.parametrize("own", OWN_L)
def test_l1_and_l2_are_read_out_in_the_program_s_words_never_in_a_person_s(own):
    """The reading-out of AES17's codes ("L2": the maximum output level) leaves a person's own words as typed, on an
    analogue page (a label typed for a reading by hand) and on a converter's (a run's name and note, a file played), in
    the program (app.shown.Words) and in the window (present.js, P.plain and P.named), from the same set: the run's own
    words (present.own_words) carried as its presentation's `typed`."""
    import test_shown as TS
    from app import shown as SH
    r, res = _by_hand()
    res["hand"]["labels"] = [own] + res["hand"]["labels"][1:]
    for row in res["hand"].get("rows") or []:
        if row.get("label") == LABELS[0]:
            row["label"] = own
    an = PR.present("trend", {"results": res, "runId": "r0001", "settings": r.get("settings")})
    d = _load("words_wc_thd.json.gz")
    dc = PR.present("thd", {"results": d["results"], "runId": "r0002", "settings": d.get("settings"), "name": own, "note": "played " + own})
    cases = []
    for page, pres in (("trend", an), ("thd", dc)):
        assert own in (pres.get("typed") or []), (page, pres.get("typed"))
        cases.append({"page": page, "pres": pres, "strs": [f"Played {own}; L2 at 1 kHz", own]})
    got = TS._window(cases)
    for c, rows in zip(cases, got):
        w = SH.Words(c["page"], c["pres"])
        for s, js in zip(c["strs"], rows):
            for x in [w.plain(s), w.shown(s), js[1], js[3]]:
                assert own in x, (c["page"], s, x)
        assert "the maximum output level at 1 kHz" in w.plain(c["strs"][0]) and "the maximum output level at 1 kHz" in rows[0][1]


def test_not_graded_where_a_limit_cannot_judge_is_found_in_prose_and_gone_from_the_guide():
    """p-161: the state word "Not graded" (a figure a limit could not judge) is retired as a phrase, not only as a label,
    though part 1 retired the same words as a label of Limit checking disabled: the guard finds it in a sentence; the
    Guide and docs/api.md say "not judged" in that sense and keep "not graded" only for a step set not to be graded."""
    import terms_check as TC
    bad = TC.findings_retired([], [("app/ui/help.json:1", "the card and the graph’s header read Not graded, the reasons in its title.")])
    assert any("'Not graded'" in b for b in bad), bad
    from app import terms as TM
    assert not TM.retired()["Not graded"]["labelOnly"]
    help_ = (Path(TM.FILE).parent / "help.json").read_text(encoding="utf-8")
    for s in ("read Not judged", "L not judged", "not judged at 20 Hz"):
        assert s in help_, s
    assert not any("Not graded" in a["text"] for a in TM.load()["allowed"])


def test_a_person_s_word_is_held_back_only_where_the_reading_out_would_change_it_and_only_whole():
    """A typed word is set aside from the reading-out of L1 and L2 only where the pass would itself change it, and
    only where it stands whole: a serial of 10 or 0 never masks the "10" of "−100 dB" ("−10the maximum input level"),
    a project named dB or a profile named re changes nothing; the program and the window alike."""
    import test_shown as TS
    from app import shown as SH
    d = _load("words_wc_thd.json.gz")
    pres = PR.present("thd", {"results": d["results"], "runId": "r0002", "settings": d.get("settings")})
    strs = ["Gain non-linearity at −100 dB re L1", "0 dB re L2", "Out-of-band noise re L2", "−10 dB re L1 at 100 Hz"]
    bare = SH.Words("thd", pres)
    want = [bare.plain(s) for s in strs]
    assert want[0] == "Gain non-linearity at −100 dB from the maximum input level" and want[2] == "Out-of-band noise re maximum output level", want
    for typed in (["10"], ["0"], ["dB"], ["re"], ["10", "0", "dB", "re"]):
        w = SH.Words("thd", pres, typed)
        assert [w.plain(s) for s in strs] == want, typed
        got = TS._window([{"page": "thd", "pres": pres, "strs": strs, "typed": typed}])[0]
        assert [g[1] for g in got] == want, (typed, got)


def test_a_weighting_file_and_a_sweep_variable_typed_are_never_read_out():
    """A weighting file of the person's ("L2.txt") in a figure's Detail, and a variable typed for readings by hand
    ("Tap L2", which the Detail writes "tap L2" inside its sentence), stay as typed in the program and the window."""
    import test_shown as TS
    from app import shown as SH
    r, res = _by_hand()
    res["hand"]["what"] = "Tap L2"
    res["weightingUserName"] = "L2.txt"
    pres = PR.present("trend", {"results": res, "runId": "r0001", "settings": r.get("settings")})
    assert {"L2.txt", "Tap L2", "tap L2"} <= set(pres.get("typed") or []), pres.get("typed")
    text = json.dumps(pres, ensure_ascii=False)
    assert "tap L2" in text and "maximum output level" not in text
    strs = ["Against: tap L2", "your curve (L2.txt) beside L2"]
    w = SH.Words("trend", pres)
    got = TS._window([{"page": "trend", "pres": pres, "strs": strs}])[0]
    for s, g in zip(strs, got):
        for x in (w.plain(s), w.shown(s), g[1], g[3]):
            assert ("tap L2" in x) if "tap" in s else ("(L2.txt) beside the maximum output level" in x), (s, x)


def test_data_logging_s_span_row_is_the_card_s_rms_level_highest_less_lowest():
    """The readings route's row of the level's span is the card's figure (the same `span`), under the owner's name; a
    rule kept under "Level, span" (0.25.0) or "RMS level, span" (this branch before) reads it, and the CSV keeps the key."""
    r = _load("words_wa_trend.json.gz")
    names = [row[0] for row in RD.readings_rows("trend", r["results"], (r.get("settings") or {}).get("trend"))]
    assert "RMS level, highest less lowest" in names and not any(n.endswith(", span") and n.startswith(("RMS", "Level")) for n in names), names
    for old in ("Level, span", "RMS level, span"):
        assert TM.rule_reading("trend", old, set(names)) == "RMS level, highest less lowest"
    assert TM.reading_was("trend", "RMS level, highest less lowest") == "Level, span"
