"""What Level & distortion says, closely read: a count is of every reading of the run, never of the page's cards; a
failed capture is named once; a card says a reading's own qualification or nothing; a reason's sentence is true at
every writer; the report keeps what it did not print; a notice is there only where there is something to do."""
from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import present as PR  # noqa: E402
from dac import names as NM  # noqa: E402
from test_present_ux import got_of, present, ux  # noqa: E402


def _continuity_failed(rec, flagged="t0 one range up"):
    """Fixture a's run, its continuity failed at `flagged` alone (the record's own flags), nothing else failed."""
    got = got_of(rec)
    res = copy.deepcopy(got["results"])
    for p in res["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "continuity":
                k.update(word="failed", reason="flagged", reasons={flagged: "flagged"})
    return got, res


# -- G2: the count of what is withheld --------------------------------------------------------------------------------------

def test_a_failed_continuity_never_says_that_nothing_is_withheld():
    for name in "abcd":
        for x in present(name)["notices"]:
            assert not re.search(r"No reading is (?:withheld|clipped)", x["text"]), x["text"]


def test_withheld_readings_are_counted_a_reading_a_channel_over_every_reading_of_the_record():
    """(Changed on purpose, a second time: a reading is counted once for each channel, as Every reading marks them and
    as the same page counts its readings not judged; for a while it counted a row with both channels in it, and the
    page gave two counts of one thing.)"""
    got, res = _continuity_failed(ux("a"))
    rows = set()
    for p in res["dac"]["results"]:
        for r in p.get("readings") or []:
            if r.get("key") == "thdn":                 # every THD+N of the run, either channel, shown or not
                r["reason"] = "withheld: a slip in the stream was found in the record of t0, one range up (7.3)"
                r["value"] = None
                rows.add((p.get("procedure"), r.get("key"), r.get("channel")))
    n = len(rows)
    p = PR.present("thd", dict(got, results=res))
    bad = next(x for x in p["notices"] if x["level"] == "bad")
    # (the readings that use that record, both kinds said: changed on purpose)
    assert f": {n} withheld," in bad["text"], (n, bad["text"])                  # (the record's readings, both kinds said)


# -- G3: one failed capture named once ------------------------------------------------------------------------------------

def test_a_capture_that_slipped_is_named_once():
    got, res = _continuity_failed(ux("a"))
    res["checks"] = [c for c in res["checks"] if c.get("id") != "stream.glitch"] + [
        {"level": "bad", "id": "stream.slip", "outcome": "failed", "reason": "slip", "affects": ["*"], "part": "t0",
         "text": "A slip in the stream (7.3) was found in the record of t0, one range up: block 5. The readings that "
                 "depend on it are withheld."}]
    p = PR.present("thd", dict(got, results=res))
    bad = next(x for x in p["notices"] if x["level"] == "bad")
    assert "at 0 dBFS on the +18 dBV range" in bad["text"] and " and 0 dBFS" not in bad["text"], bad["text"]


def test_an_older_failed_continuity_with_clean_rows_keeps_the_words_of_its_failure():
    d = ux("d")
    got = got_of(d)
    res = copy.deepcopy(got["results"])
    for p in res["dac"]["results"]:
        for k in p.get("checks") or []:
            if k["name"] == "continuity":
                for x in (k["figures"].get("parts") or {}).values():
                    x["flags"] = []
                k["detail"] = "Continuity: the stream reported 2 underruns in the run's last play."
    p = PR.present("thd", dict(got, results=res))
    k = next(k for k in p["checks"] if k["family"] == "continuity")
    ev = k["evidence"]
    assert "underruns" in " ".join([ev.get("words") or "", ev.get("stored") or ""]), ev


# -- G5: a card says the reading's own qualification, or nothing ----------------------------------------------------------

def _card(standing, why):
    return {"standing": standing, "why": why, "per": {"LR": PR.cell(None, "x", why=why, standing=standing)}}


def test_a_card_s_reason_is_the_reading_s_own_or_none():
    assert PR.card_said(_card("not judged", "relative to an unverified input"), "no-own-figure", {})["reason"] == \
        "relative to an unverified input"
    long = "inverting, read with a half-cycle delay between the channels at this tone"
    assert PR.card_said(_card("measured", long), None, {})["reason"] in ("", long)
    assert PR.card_said(_card("not judged", "not judged against the analyzer"), "no-own-figure", {})["reason"] == ""
    assert PR.card_said(_card("not judged", ""), "no-own-figure", {})["reason"] == ""
    assert PR.card_said(_card("limited by the analyzer", ""), None, {})["reason"] == ""
    assert PR.card_said(_card("clipped", "analyzer input clipped: not the device's figure"), None, {})["reason"] == ""


# -- G6: three sentences true at every writer -------------------------------------------------------------------------------

def test_the_level_the_phase_step_and_the_analyzer_s_share_say_no_more_than_their_writers_know():
    assert "full-scale" not in NM.REASONS["level-moved"]["why"]
    assert "under the noise" not in NM.REASONS["weak-phase"]["why"]
    assert "three times the analyzer" not in NM.REASONS["analyzer-limited"]["why"]


# -- G7: the report ---------------------------------------------------------------------------------------------------------

def test_the_report_says_a_current_warning_s_reason_and_keeps_an_older_one_it_did_not_print():
    from app import report as RP
    res = copy.deepcopy(ux("a")["results"])
    res["checks"] = [{"level": "warn", "id": "reading.limited", "reason": "analyzer-limited",
                      "text": "THD+N (L) is limited by the analyzer: −116 dB."},
                     {"level": "warn", "text": "Level of the DAC drifted by 0.2 dB during the run."}]
    off = RP._check_lines(res, False)
    assert any("limited by the analyzer" in x for x in off) and not any("reason not recorded" in x and "THD+N" in x for x in off), off
    on = RP._check_lines(res, True)
    assert any("drifted" in x for x in on), on


# -- G9: a notice only where there is something to do -----------------------------------------------------------------------

def test_a_notice_only_for_a_failure_the_characterisation_an_action_or_an_older_run_s_reasons():
    a, c, d = present("a"), present("c"), present("d")
    assert len(a["notices"]) == 2 and len(c["notices"]) == 1, ([x["text"] for x in a["notices"]], [x["text"] for x in c["notices"]])
    for p in (a, c, d):
        for x in p["notices"]:
            assert x["level"] == "bad" or x.get("action"), x
    old = next(x for x in d["notices"] if x["cause"] == "unrecorded")
    assert old["action"] == "again"
    # a check that falls short with no notice is still counted in the Checks line
    rows = c["checkTable"]["run"] + c["checkTable"]["tone"]
    held = [r for r in rows if r["label"] not in ("confirmed", "noted", "none") and not r["notice"]]
    assert held and sum(c["checkTable"]["counts"].values()) == len(rows)


# -- G10: wording ------------------------------------------------------------------------------------------------------------

def test_after_a_colon_the_sentence_goes_on_in_lower_case_and_own_says_own_what():
    for name in "abcdef":
        for x in present(name)["notices"]:
            assert not re.search(r": [A-Z][a-z]", x["text"]), x["text"]
            assert not re.search(r"analyzer's own\.", x["text"]), x["text"]
    # (the characterisation's notice gives its cause as the run recorded it: changed on purpose)
    a = present("a")
    assert any("characterised only to" in x["text"] for x in a["notices"])


def test_a_run_with_no_checks_says_a_limit_that_passed():
    out = {"checks": [], "stimuli": [], "figures": [], "source": "analogue",
           "grade": {"inForce": True, "own": "pass", "state": "pass", "metric": "THD+N", "rules": []}}
    line = PR._line(out)
    assert line["head"] == "No checks made" and "limit PASS" in line["text"] and line["limit"] and line["level"] == "warn", line


def test_a_continuity_record_keeps_every_reason_it_has_and_the_check_says_several():
    from dac import model as DM
    from dac import pathcheck as PC
    figs = {"parts": {"t1": {"flags": [], "pilots": {"word": "cannot tell"}}, "t2": {"flags": []}},
            "notChecked": ["t1"], "checked": ["t2"]}
    pc = PC._short_continuity(DM.PathCheck("continuity", "cannot tell", "Continuity: …", figs))
    assert set(NM._codes(pc.reasons["t1"])) == {"coarse-slip", "pilots-unclear"}, pc.reasons
    assert pc.reason == "several", pc.reason
