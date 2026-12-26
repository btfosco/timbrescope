"""Every check records why its word is not "confirmed", beside the word and without changing it, and one table says
what each (check, word, reason) means to a person: its label, what it guards, what it means for the readings and what
to do. A saved run without reasons reads "reason not recorded"; no check this version makes falls back to a neutral
name; no two checks share a displayed name; the analyzer's own margin and continuity say their members in counts, the
members themselves being rows, never a list in a sentence."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dac import meas  # noqa: E402
from dac import model as DM  # noqa: E402
from dac import names as NM  # noqa: E402
from dac.capture import Characterisation  # noqa: E402
from test_dac_checks import FULL_V, _cap, _inp, _part, _played, _sine, t9_parts  # noqa: E402,F401
from test_dac_checks import _native_dir  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]
PRODUCERS = ["dac/meas/checks.py", "dac/clock/turnback.py", "dac/pathcheck.py", "app/dacanalyse.py", "app/engine.py"]


# -- the record ---------------------------------------------------------------------------------------------------------

def test_a_check_keeps_its_reason_beside_its_word_and_a_run_kept_before_reads_as_it_was():
    pc = DM.PathCheck("K2 two ranges (t1)", "cannot tell", "L: not read one range up.", {"range": 6}).why(
        "not-read-up", {"L": "not-read-up"})
    j = pc.to_json()
    assert j["reason"] == "not-read-up" and j["reasons"] == {"L": "not-read-up"}
    back = DM.PathCheck.from_json(json.loads(json.dumps(j)))
    assert (back.reason, back.reasons, back.word, back.detail) == (pc.reason, pc.reasons, pc.word, pc.detail)
    old = {k: v for k, v in j.items() if k not in ("reason", "reasons")}          # as 0.8.0 kept it
    assert DM.PathCheck.from_json(old) == back                                   # the reason is beside, never a difference
    assert "reason" not in DM.PathCheck.from_json(old).to_json()
    # a confirmed check records none
    assert DM.PathCheck("level", "confirmed", "ok.").why("level-moved").to_json().get("reason") is None


def test_a_check_s_reason_is_the_one_its_members_share_else_several_and_each_keeps_all_of_its_own():
    why = DM.check_why("cannot tell", [("L", "cannot tell", "moved"), ("R", "not shown", "under-noise"),
                                       ("R", "cannot tell", "no-loopback"), ("L", "cannot tell", "no-loopback"),
                                       ("t1", "confirmed", None)])
    # a member keeps every code it was given; the check's own is the one code of its word's members, else "several"
    # (changed on purpose: it was the commonest, which hid the others)
    assert why == ("several", {"L": ["moved", "no-loopback"], "R": ["under-noise", "no-loopback"]})
    assert DM.check_why("not shown", [("L", "not shown", "under-noise")]) == ("under-noise", {"L": "under-noise"})
    assert DM.check_why("confirmed", [("L", "confirmed", None)]) == (None, {})


# -- the producers ------------------------------------------------------------------------------------------------------

def test_the_analyzer_s_own_margin_counts_what_falls_short_and_keeps_each_figure_s_reason(t9_parts):
    parts = t9_parts["distorting"]
    char = Characterisation(noise_dbv={"6|192000": {"L": -120.0, "R": -120.0}},
                            harmonics={"6|0": {c: {str(h): -125.0 for h in range(2, 41)} for c in "LR"},
                                       "6|3": {c: {str(h): -125.0 for h in range(2, 41)} for c in "LR"}}).to_json()
    pc = meas.run("checks.k1_analyzer", _inp(parts, analyzer=char, l2=FULL_V)).checks[0]
    assert pc.word == "cannot tell"
    short = [k for k, w in pc.figures["standings"].items() if w != "verified"]
    assert short and set(pc.reasons) == set(short)                        # a reason per figure that falls short
    assert set(pc.reasons.values()) <= set(NM.REASONS)
    assert pc.reason == (next(iter(set(pc.reasons.values()))) if len(set(pc.reasons.values())) == 1 else "several")
    # its words: counts by standing, never the figures listed one after another (changed on purpose: "N of M are not
    # three times clear" counted figures never judged as if they had a known margin)
    assert re.match(rf"Of {len(pc.figures['standings'])} figures beside the analyzer's own, "
                    rf"{len(pc.figures['standings']) - len(short)} verified", pc.detail), pc.detail
    assert len(pc.detail) < 200 and pc.detail.count(";") <= 1, pc.detail
    bare = meas.run("checks.k1_analyzer", _inp(parts, l2=FULL_V)).checks[0]
    assert (bare.word, bare.reason) == ("cannot tell", "no-characterisation")


def test_a_part_never_brought_onto_the_grid_says_so_in_every_check_that_needs_the_grid():
    import dataclasses
    import numpy as np
    from dac.run import analyse_part
    from dac.sim.dac import SimulatedDac
    sig = _sine(-1.0)
    cap = _cap(sig, _played(sig, SimulatedDac(filter="sharp")), fs=48000, periods=1)
    cap = dataclasses.replace(cap, left=np.random.default_rng(1).normal(0, 1e-6, len(cap.left)),
                              right=np.random.default_rng(2).normal(0, 1e-6, len(cap.right)), meta={})
    part = analyse_part("t1", sig, cap)
    for name in ("checks.k5_chain", "checks.k5_split", "checks.k8_averages", "checks.k2_ranges"):
        for pc in meas.run(name, _inp({"t1": part})).checks:
            assert pc.word != "confirmed" and pc.reason == "not-on-grid", (name, pc.reason, pc.detail)


def _codes_in_source() -> dict:
    """Every reason code a producer writes, by file: a reason given to a check (`.why("x"`, `"reason": "x"`), to a
    member (`(…, "word", "x")`), to a dash (`_Dash(…, "x")`), or to a tone's comparison (`["code"] = "x"`)."""
    pats = [r'\.why\("([a-z0-9-]+)"', r'"reason": "([a-z0-9-]+)"', r'_Dash\([^\n]*?, "([a-z0-9-]+)"\)',
            r'\["code"\] = "([a-z0-9-]+)"', r'\(\w+, "(?:cannot tell|not shown|failed)", "([a-z0-9-]+)"\)',
            r'why_k4\.append\("([a-z0-9-]+)"\)', r'\bcode = "([a-z0-9-]+)"',
            r'K1_REASON = \{[^}]*\}', r'\(\("([a-z0-9-]+)", (?:dep|aside|nt|nc|doubt)\)',
            r'\badd\(\w+, "(?:cannot tell|not shown|failed)", "([a-z0-9-]+)"\)']
    out = {}
    for f in PRODUCERS:
        src = (ROOT / f).read_text(encoding="utf-8")
        got = set()
        for p in pats:
            for m in re.finditer(p, src):
                if m.groups():
                    got.add(m.group(1))
                else:
                    got |= set(re.findall(r'"[a-z ]+": "([a-z0-9-]+)"', m.group(0)))
        out[f] = got
    src = (ROOT / "dac/pathcheck.py").read_text(encoding="utf-8")
    out["dac/pathcheck.py"] |= set(re.findall(r'\("([a-z0-9-]+)", (?:dep|aside|nt|nc|doubt)\)', src))
    out["dac/pathcheck.py"] |= set(re.findall(r'"([a-z0-9-]+)" if (?:dep|nc|pc)', src))
    out["dac/pathcheck.py"] |= set(re.findall(r'"(?:failed|not shown|cannot tell)": "([a-z0-9-]+)"', src))
    return out


def test_every_reason_a_producer_records_has_its_words_within_their_limits():
    codes = _codes_in_source()
    assert all(codes.values()), codes
    for f, got in codes.items():
        assert got <= set(NM.REASONS), (f, sorted(got - set(NM.REASONS)))
    for code, r in NM.REASONS.items():
        assert r["label"] in NM.LABELS, code
        assert 0 < len(r["cell"]) <= NM.CELL_MAX, (code, r["cell"])
        # (a why or a what-to-do that would be false at one of its writers is not said: either may be empty)
        assert len(r["why"]) <= NM.WHY_MAX and len(r["do"]) <= NM.DO_MAX and set(r) == {"label", "cell", "tip", "why", "do"}, code   # (and its hover line, added on purpose)
        for w in r.values():
            assert "cannot tell" not in w and not re.search(r"\b[KX]\d|\d+\.\d+\.\d|\(\d", w), (code, w)
    # every (word, reason) a producer can pair: its label and its cell, never "reason not recorded"
    for code in NM.REASONS:
        for word in ("failed", "cannot tell", "not shown"):
            d = NM.describe("continuity", word, code)
            assert d["label"] != "unrecorded" and d["cell"], (code, word)
            assert d["label"] == "failed" if word == "failed" else d["label"] not in ("failed", "confirmed")


def test_a_check_with_no_reason_recorded_says_so():
    d = NM.describe("ranges", "cannot tell", None)
    assert (d["label"], d["word"]) == ("unrecorded", "reason not recorded")
    assert NM.describe("ranges", "failed", None)["word"] == "failed"
    assert NM.describe("ranges", "confirmed", None)["word"] == "confirmed"


def _check_names_in_source() -> set:
    names = set(DM.PATH_CHECKS)
    for f in ("dac/meas/checks.py", "dac/meas/lowlevel.py", "dac/meas/dsd.py", "dac/dsd/checks.py", "dac/clock/turnback.py"):
        src = (ROOT / f).read_text(encoding="utf-8")
        names |= {re.sub(r"\{[^}]*\}", "x", m.replace("{CHECK_NAME}", "two two-clock methods"))
                  for m in re.findall(r'PathCheck\(\s*(?:name=)?f?"([^"]+)"', src)}
        names |= {m for m in re.findall(r'^CHECK_NAME = "([^"]+)"', src, re.M)}
    return names


def test_every_check_this_version_makes_has_a_name_what_it_guards_and_a_scope():
    for n in _check_names_in_source():
        fam, plain = NM.family(n)
        assert fam is not None and plain != NM.UNKNOWN_CHECK, n
        assert fam in NM.FAMILIES and NM.guards(fam) and NM.scope(fam) in ("run", "tone", "channel"), n
    for cid, fam in NM.RUN_CHECKS.items():
        # (one check alone belongs to an analogue run's family, for a measurement common to both kinds of project:
        # Three-tone's products on the mains, the analogue run's "imdmains", 0.50.0)
        if cid == "three.mains":
            assert fam == "imdmains" and fam not in NM.FAMILIES and NM.ANALOGUE["imd.three_on_mains"][0] == fam, cid
            continue
        # (and one belongs to every run, of both kinds: a recording that may have lost frames, app.lost)
        if cid == "run.losses":
            assert fam not in NM.FAMILIES and NM.ANALOGUE[cid][0] == fam, cid
            continue
        assert fam in NM.FAMILIES, cid
    src = (ROOT / "app/dacanalyse.py").read_text(encoding="utf-8")
    for cid in set(re.findall(r'"id": "([a-z.]+)"', src)):
        assert cid in NM.RUN_CHECKS, cid
    src = (ROOT / "app/engine.py").read_text(encoding="utf-8")
    for cid in set(re.findall(r'"id": "((?:thd|path|parts|step|tone|mains|band|input)\.[a-z_]+)"', src)):
        assert cid in NM.ANALOGUE, cid


def test_no_two_checks_share_a_displayed_name():
    by_name = {}
    for fam, (name, _, _) in NM.FAMILIES.items():
        by_name.setdefault(name, set()).add(("dac", fam))
    for fam, name, _ in NM.ANALOGUE.values():
        by_name.setdefault(name, set()).add(("analogue", fam))
    shared = {n: f for n, f in by_name.items() if len(f) > 1}
    assert not shared, shared
    assert NM.UNKNOWN_CHECK not in by_name


def test_a_figure_limited_by_the_test_signal_is_never_said_to_be_limited_by_the_analyzer():
    assert NM.describe("own", "cannot tell", "signal-limited")["word"] == "limited by the test signal"
    assert NM.describe("own", "cannot tell", "analyzer-limited")["word"] == "limited by the analyzer"


def test_every_check_of_the_kept_runs_has_its_reasons_in_the_table():
    """Not by pattern: every check the simulated runs made (the page's fixtures, made by this program) that is not
    confirmed has a reason the table knows, or "several" with each member's in it."""
    import gzip
    import json
    seen = 0
    for name in "abcf":
        rec = json.loads(gzip.open(ROOT / f"tests/fixtures/present/ux_{name}.json.gz").read())
        for p in rec["results"]["dac"]["results"]:
            for c in p.get("checks") or []:
                if c.get("word") in ("confirmed", "noted", "not applicable", None):
                    continue
                seen += 1
                assert c.get("reason") in NM.REASONS or c.get("reason") == NM.SEVERAL, (name, c["name"], c.get("reason"))
                for v in (c.get("reasons") or {}).values():
                    assert set(NM._codes(v)) <= set(NM.REASONS), (name, c["name"], v)
    assert seen > 20
