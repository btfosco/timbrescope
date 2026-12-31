"""A level sweep's table says on the row itself that the step's DSD test signal passes the Scarlet Book's peak modulation
limit [SA-CD Part 2 D.3.1]: short, after what the row's Note says already, with the figure the reading's own departure
gives (dac.meas.dsd). A row within the limit says nothing new. The card of such a level says the same words."""
import copy
import gzip
import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import present as PR
from app import present_sweeps as SW
from dac import model as M
from dac.meas import dsd as D

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "present" / "sweep_dc_tvl.json.gz"
SAID = "test signal over the Scarlet Book's peak modulation limit"


def _departure(n, name="dsd:lvl:3"):
    """The departure the engine writes for a stream whose largest window is n/28."""
    figs = {"peakModulation": n / 28.0, "peakModulationWhole": n / 28.0, "limitsOk": {"peakModulation": n <= 20}}
    sp = M.spec("sine", 2822400, bits=1, fmt="dsd", level=3.0, freq=1000.0, profile="high-level", seed=1)
    sent = M.DsdStream(spec=sp, profile="high-level", rate=2822400, bits=np.zeros((56, 2), dtype=np.uint8), lead=0,
                       tail=0, period=0, lines=(), counts={"clips": [0, 0], "overloads": 0}, figures=figs, digest="x")
    words = D._over_peak(SimpleNamespace(name=name, sent=sent))
    assert words
    return words


def _present(r):
    return PR.present(r["meas"], {"results": r["results"], "verdict": r.get("verdict"), "runId": "r0001",
                                  "created": r.get("created"), "own": r.get("own"), "appVersion": r.get("appVersion")})


@pytest.fixture(scope="module")
def plain():
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        return json.load(f)


def _with(r, over):
    """The run with the departure on the readings of the levels in over ({level: n of n/28})."""
    r = copy.deepcopy(r)
    marked = 0
    for p in r["results"]["dac"]["results"]:
        for x in p["readings"]:
            for lv, n in over.items():
                if x["key"] == f"thdnLevel:{lv}":
                    x["departures"] = list(x.get("departures") or []) + [_departure(n)]
                    marked += 1
    assert marked >= len(over)
    return r


def _levels(r):
    """The sweep's level codes as the readings' keys hold them, highest first."""
    ks = {x["key"].split(":")[1] for p in r["results"]["dac"]["results"] for x in p["readings"]
          if x["key"].startswith("thdnLevel:")}
    return sorted(ks, key=float, reverse=True)


def test_the_share_is_read_from_the_departure_by_the_code_that_writes_it():
    assert D.peak_share(_departure(22)) == "22/28"
    assert D.peak_share(_departure(26)) == "26/28"
    assert D.peak_share("AES17-2020's notch: its Q is 5") is None
    assert D.peak_share("") is None


def test_a_row_over_the_limit_says_so_after_what_its_note_says(plain):
    top, second = _levels(plain)[:2]
    before = _present(plain)["steps"]
    after = _present(_with(plain, {top: 24, second: 22}))["steps"]
    assert before["head"] == after["head"] and after["head"][-1] == "Note"
    assert after["axis"] == before["axis"] and float(top) in after["axis"] and float(second) in after["axis"]
    for i, (a, b) in enumerate(zip(before["rows"], after["rows"])):
        assert a[:-1] == b[:-1]                              # no figure moves
        n = {float(top): 24, float(second): 22}.get(after["axis"][i])
        assert b[-1] == ("; ".join(x for x in (a[-1], f"{SAID} ({n}/28)") if x) if n else a[-1]), i


def test_it_stands_after_a_note_the_row_has_already():
    readings = {(3.0, None): {c: {"key": "thdnLevel:3", "channel": c, "value": -60.0, "unit": "dB",
                                  "standing": {"word": "limited by the test signal", "text": "limited by the test signal"},
                                  "departures": [_departure(22)]} for c in "LR"},
                (0.0, None): {c: {"key": "thdnLevel:0", "channel": c, "value": -75.0, "unit": "dB",
                                  "standing": {"word": "limited by the test signal", "text": "limited by the test signal"},
                                  "departures": []} for c in "LR"}}
    token = SW._DSD.set(True)
    try:
        t = SW._dac_table("tvl", {"thdnLevel": readings}, None, False, None)
    finally:
        SW._DSD.reset(token)
    assert t["rows"][0][-1] == f"THD+N: limited by the test signal; {SAID} (22/28)"
    assert t["rows"][1][-1] == "THD+N: limited by the test signal"


def _cards(r):
    return {f["id"]: f for f in _present(r)["figures"]}


def test_the_card_of_a_level_over_the_limit_says_the_same_words(plain):
    top, second = _levels(plain)[:2]
    before, after = _cards(plain), _cards(_with(plain, {top: 24}))
    assert "topThdn" in after and "short" not in before["topThdn"]
    f = after["topThdn"]
    assert f["short"] == f"{SAID} (24/28)" and f["per"] == before["topThdn"]["per"]       # no figure moves
    assert PR.card_said(f, None, {})["reason"] == f"{SAID} (24/28)"
    # a card read at another level says nothing, and one read at this level (the lowest THD+N may be) the same
    assert all(("short" in x) == (float(top) in (x.get("rows") or [])) for k, x in after.items() if k != "levels"), [
        (k, x.get("rows"), x.get("short")) for k, x in after.items()]
    assert "short" not in _cards(_with(plain, {second: 22}))["topThdn"]
    # the lowest THD+N, where the level it was read at is the one over the limit
    every = _cards(_with(plain, {k: 22 for k in _levels(plain)}))
    assert every["lowestThdn"]["short"] == f"{SAID} (22/28)"


def test_a_card_with_one_channel_over_the_limit_names_it():
    both = {c: {"departures": [_departure(22)]} for c in "LR"}
    assert SW.peak_said(both) == f"{SAID} (22/28)"
    assert SW.peak_said(dict(both, L={"departures": []})) == f"R: {SAID} (22/28)"
    assert SW.peak_said({"L": {}, "R": {"departures": ["another"]}}) == ""
    louder = [d.replace("22/28", "24/28") for d in both["L"]["departures"]]
    assert louder != both["L"]["departures"]
    assert SW.peak_said(dict(both, L={"departures": louder})) == f"{SAID} (L 24/28, R 22/28)"


def test_the_words_have_no_clause_number_code_or_file_name(plain):
    top = _levels(plain)[0]
    said = _present(_with(plain, {top: 22}))["steps"]["rows"][0][-1]
    assert f"{SAID} (22/28)" in said
    assert not re.search(r"\bD\.\d|\d+\.\d+|\bSB\b|dsd:|\.wav|\.py", said)
