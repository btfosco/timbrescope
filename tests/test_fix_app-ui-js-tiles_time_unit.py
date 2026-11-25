"""A headline tile prints a time given in ns in the unit that reads best, as the readings table and the run's summary
do (app.dacviews._time_words: ps under 1 ns, µs from 1000 ns, else ns), a bound with its sign and rounded outward;
the program's own rule that every tile figure reads as the report has it."""
import json

import pytest

pytest.importorskip("matplotlib")

from test_dac_window_pages import app, _made, _rd, _tiles_against_cells, window  # noqa: E402,F401  (skips off macOS)


def test_a_time_in_ns_reads_on_its_tile_in_the_unit_the_readings_table_gives(app):
    c, ctl, tmp = app
    rs = [_rd("jitter", 0.0214, "ns", "bound", bound="<"),
          _rd("slow", 1234.5, "ns", None, bound=">"),
          _rd("mid", 5.678, "ns", "verified", "L")]
    rows = {k: row for k, ch, row in _tiles_against_cells(c, ctl, tmp, _made(rs))}
    assert rows["jitter"]["val"].replace("\xa0", " ") == "< 21.4" and rows["jitter"]["unit"] == "ps"
    assert rows["slow"]["val"].replace("\xa0", " ") == "> 1.23" and rows["slow"]["unit"] == "µs"
    assert rows["mid"]["val"] == "5.68" and rows["mid"]["unit"] == "ns"


def test_a_time_in_ns_from_the_channels_alone_reads_in_the_same_unit(app):
    """A channel with no reading of its own shows the figure res.channels gives, in the unit a reading of the key gives,
    scaled the same way and with its bound from channelBounds."""
    c, ctl, tmp = app
    res = _made([_rd("jitter", 0.5, "ns", "verified", "L")])
    res["channels"] = {"L": {}, "R": {"jitter": 0.0214}}
    res["dac"]["channelBounds"] = {"R": {"jitter": "<"}}
    ans = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd');", ctl.state(), c.schema())
    assert ans["bad"] == [], ans["bad"]
    t = next(x for x in ans["tiles"] if x["key"] == "dac_jitter")
    got = {x["ch"]: (x["val"].replace("\xa0", " "), x["unit"]) for x in t["rows"]}
    assert got["L"] == ("500", "ps") and got["R"] == ("< 21.4", "ps"), got
