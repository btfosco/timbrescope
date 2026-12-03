"""A stereo tile's foot claims no more than the least of the figures it shows, the one a channel takes from
res["channels"] included, and says which clause a shown figure departed from, by channel as the report's rows do
[design 0, rule 3; AES17 5.2.11]."""
import json
import re

import pytest

pytest.importorskip("matplotlib")
from test_dac_window_pages import app, window, _made, _rd, _native_dir  # noqa: E402,F401

FULL, METHOD = "AES17 6.3.1", "by the method of AES17 6.3.1"
DEP = "AES17 5.2.11: the analyzer is not shown three times better than this figure (limited by the analyzer)"
WHAT = "the analyzer is not shown three times better than this figure"     # the departure as the tile's foot says it


def _thdn(channel, full):
    named = FULL if full else METHOD
    return _rd("thdn", -98.0 if full else -104.0, "dB", "verified" if full else "limited by the analyzer", channel,
               label=f"THD+N ({named})", named=named, departures=[] if full else [DEP])


def _tile(c, ctl, tmp, res):
    ans = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd');", ctl.state(), c.schema())
    assert ans["bad"] == [], ans["bad"]
    return next(x for x in ans["tiles"] if x["key"] == "dac_thdn")


def test_a_channel_shown_from_a_later_procedure_s_reading_lends_its_weaker_claim_and_departure_to_the_foot(app):
    c, ctl, tmp = app
    res = _made([_thdn("L", True)])
    res["dac"]["results"].append({"procedure": "later", "readings": [_thdn("R", False)]})
    res["channels"] = {"L": {"thdn": -98.0}, "R": {"thdn": -104.0}}
    t = _tile(c, ctl, tmp, res)
    assert [r["val"].replace("−", "-") for r in t["rows"]] == ["-98", "-104"], t["rows"]
    # (changed on purpose: no clause numbers in the window; what was departed from said in words)
    assert t["foot"].startswith("By the method of AES17 · "), t["foot"]
    assert "Departs from AES17: " + WHAT + " (right channel only)" in t["foot"], t["foot"]


def test_a_channel_shown_with_no_reading_behind_it_leaves_the_foot_no_claim(app):
    c, ctl, tmp = app
    res = _made([_thdn("L", True)])
    res["channels"] = {"L": {"thdn": -98.0}, "R": {"thdn": -104.0}}
    t = _tile(c, ctl, tmp, res)
    assert t["rows"][1]["val"].replace("−", "-") == "-104", t["rows"]
    assert "AES17" not in t["foot"], t["foot"]


@pytest.mark.parametrize("order", [("L", "R"), ("R", "L")])
def test_the_foot_says_which_clause_the_weaker_channel_departed_from(app, order):
    c, ctl, tmp = app
    res = _made([_thdn(ch, ch == "L") for ch in order])
    t = _tile(c, ctl, tmp, res)
    assert t["foot"].startswith("By the method of AES17 · "), t["foot"]
    assert "Departs from AES17: " + WHAT + " (right channel only)" in t["foot"], t["foot"]
    assert not re.search(r"AES17 \d", t["foot"]), t["foot"]


def test_a_tile_whose_channels_both_met_the_clause_keeps_its_full_name_and_no_departure(app):
    c, ctl, tmp = app
    t = _tile(c, ctl, tmp, _made([_thdn("L", True), _thdn("R", True)]))
    assert t["foot"] == "AES17", t["foot"]                    # (the full name, without its clause number: on purpose)
