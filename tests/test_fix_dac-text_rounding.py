"""A bound or an interval's end printed to its figures still holds the figure it stands for [design 11.2; design errata
E20]: a "<" bound and an interval's upper end round up, a ">" bound and an interval's lower end round down, in the
report (dac.text, app.dacviews) and in the window (tiles.js), the volts beside a bound included."""
import json
import re

import pytest

from dac import text as T
from app import dacviews as DV

UNITS = {"dBc": "dBc", "dB": "dB", "dBFS": "dBFS", "ppm": "ppm", "": ""}
SI = {"": 1.0, "m": 1e-3, "µ": 1e-6, "n": 1e-9, "p": 1e-12}


def _figure(text):
    """The figure a printed bound or end stands at: "< −111 dBc" is −111; "< 2.11 mV" is 0.00211."""
    s = text.replace("\xa0", " ").replace("−", "-").strip().lstrip("<>").strip()
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(?:([mµnp]?)V)?", s)
    assert m, text
    return float(m.group(1)) * (SI[m.group(2)] if m.group(2) is not None else 1.0)


VALUES = [-110.6794, -110.4, -107.5, -0.0004, 0.0004, 0.00031, 12.36, 12.34, 99.951, -99.951, 1.0049, -1.0049, 123456.7,
          -0.0000123, 0.0016, 2.6751]


@pytest.mark.parametrize("unit", list(UNITS))
def test_a_bound_printed_to_its_figures_holds_the_figure_it_bounds(unit):
    for v in VALUES:
        up, down = _figure(T.bound("<", v, unit)), _figure(T.bound(">", v, unit))
        assert up >= v, (v, unit, T.bound("<", v, unit))
        assert down <= v, (v, unit, T.bound(">", v, unit))
    assert T.bound("<", -110.6794, "dBc") == "< −110 dBc"
    assert T.bound(">", -110.4, "dBc") == "> −111 dBc"
    assert T.bound("<", 0.00031, "dB") == "< 0.001 dB"
    assert T.bound("<", -120.0, "dBc") == "< −120 dBc"      # a figure already at its figures stays as it is
    assert T.bound("<", 0.1, "") == "< 0.1"


def test_an_interval_s_ends_hold_the_interval():
    for lo, hi in [(-113.52, -107.5), (-110.6794, -104.21), (0.0016, 3.3449), (-0.0000123, 0.00031)]:
        r = {"key": "second", "value": (lo + hi) / 2, "unit": "dBc", "standing": {"word": "interval"}, "interval": [lo, hi]}
        w = DV._standing_words(r)
        a, b = re.match(r"between (\S+) and (\S+) dBc", w.replace("\xa0", " ")).groups()
        assert _figure(a) <= lo and _figure(b) >= hi, (lo, hi, w)
        r["interval"] = [None, hi]
        assert _figure(re.match(r"at most (\S+)", DV._standing_words(r)).group(1)) >= hi
    r = {"value": -110.0, "unit": "dBc", "standing": {"word": "interval"}, "interval": [-113.52, -107.5]}
    assert DV._standing_words(r) == "between −114 and −107 dBc"


def test_volts_beside_a_bound_hold_the_bound():
    l1, l2 = -0.5, 1.99
    res = {"dac": {"l1Dbfs": l1, "l2V": l2, "record": {"l1Dbfs": l1, "l2V": l2}}}
    levels = DV._Levels(res)
    fs = l2 * 10 ** (-l1 / 20)
    for v in (-60.0, -60.04, -61.3, -20.3):
        volts = fs * 10 ** (v / 20)
        c = DV.cell({"key": "level", "value": v, "unit": "dBFS", "channel": "R", "bound": "<"}, levels)
        assert _figure(re.search(r"\(< ([^;)]*)", c).group(1)) >= volts * (1 - 1e-12), c
        c = DV.cell({"key": "level", "value": v, "unit": "dBFS", "channel": "R", "bound": ">"}, levels)
        assert _figure(re.search(r"\(> ([^;)]*)", c).group(1)) <= volts * (1 + 1e-12), c


# ---- the window ------------------------------------------------------------------------------------------------------

pytest.importorskip("matplotlib")
from test_dac_window_pages import app, window, _made, _rd, _tiles_against_cells, _native_dir  # noqa: E402,F401


def test_the_window_s_bounds_intervals_and_volts_hold_their_figures_as_the_report_s_do(app):
    c, ctl, tmp = app
    l1, l2 = -0.5, 1.99
    rs = [_rd("second", -110.6794, "dBc", "bound", "L", bound="<"), _rd("second", -110.4, "dBc", "bound", "R", bound=">"),
          _rd("third", -110.0, "dBc", "interval", interval=[-113.52, -107.5]),
          _rd("fourth", 0.0002, "dB", "limited by the test signal", interval=[None, 0.00031]),
          _rd("level", -60.04, "dBFS", "bound", "L", bound="<"), _rd("level", -61.3, "dBFS", "bound", "R", bound=">")]
    res = _made(rs, l1Dbfs=l1, l2V=l2, record={"l1Dbfs": l1, "l2V": l2})
    rows = {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, res)}       # every row as DV.cell has it
    assert rows[("second", "L")]["val"].replace("\xa0", " ") == "< −110"
    assert rows[("second", "R")]["val"].replace("\xa0", " ") == "> −111"
    assert rows[("third", "")]["sub"] == "between −114 and −107 dBc"
    assert rows[("fourth", "")]["sub"] == "limited by the test signal; at most 0.001 dB, perhaps nothing"
    fs = l2 * 10 ** (-l1 / 20)
    assert _figure(rows[("level", "L")]["sub"].split(" · ")[0]) >= fs * 10 ** (-60.04 / 20)
    assert _figure(rows[("level", "R")]["sub"].split(" · ")[0]) <= fs * 10 ** (-61.3 / 20)
    # the same rule for every figure the window prints as a bound or an end, against dac.text
    units = list(UNITS)
    figs = window(tmp, "var vs = " + json.dumps(VALUES) + ", us = " + json.dumps(units) + ";"
                  " return us.map(function (u) { return vs.map(function (v) { return [QA.dacFig(v, u, false, 'up'), QA.dacFig(v, u, false, 'down')]; }); });",
                  ctl.state(), c.schema())
    for u, got in zip(units, figs):
        step = T.step_for(u)
        assert got == [[T.sig(v, step=step, toward="up"), T.sig(v, step=step, toward="down")] for v in VALUES], u


def test_a_headline_figure_with_only_its_channel_s_bound_rounds_outward_too(app):
    c, ctl, tmp = app
    res = _made([_rd("thdn", -100.0, "dB", "verified", "L")])
    res["dac"]["headline"] = ["thdn"]
    res["channels"] = {"L": {"thdn": -100.0}, "R": {"thdn": -110.6794}}
    res["dac"]["channelBounds"] = {"R": {"thdn": "<"}}
    ans = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd');", ctl.state(), c.schema())
    r = next(x for t in ans["tiles"] if t["key"] == "dac_thdn" for x in t["rows"] if x["ch"] == "R")
    assert r["val"].replace("\xa0", " ") == "< −110"
