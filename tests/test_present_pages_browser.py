"""Noise & hum, Intermodulation and Readings over time measured where they are drawn, in a rendering browser
(tests/browser.py), at 1280 by 800 and 1440 by 900, for runs of both sources, one with something wrong, one stopped
half way: nothing runs past the box that holds it (QA.unreadable) as opened, with its checks open, with every reading
open and with a card's detail open; a notice two lines at most; at 1280 by 800 the run's line, its notices, its cards
and the checks line on the first screen; every card's name and every check's with its hover line (at most twelve
words, reached by the keyboard) and its (i); the card chooser named "Cards…"; and on a converter's page the panels its
run does not use folded, with no word there of a device's input or a control the run ignores."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_present_pages import rec  # noqa: E402
from test_present_sweeps_browser import CLICK, MEASURE, ready, serve_sweep  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
RUNS = ("an_noise", "an_imd_smpte", "an_imd_multitone", "an_imd_sweep", "an_trend_stopped", "dc_noise", "dc_imd", "dx_trend",
        # (the fix round's: an external gain, a multitone whose channels read apart, DIM, readings by hand)
        "ax_noise_eg", "ax_imd_multitone_lr", "ax_imd_dim", "ax_trend_hand")


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


def _measured(browser, tmp_path, name, size, steps):
    r = rec(name)
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        return browser.run(srv.url + "/", size[0], size[1], ready(r["meas"]), steps)
    finally:
        ctl.shutdown()
        srv.stop()


LOOK = r"""
(function () {
  var bar = document.querySelector('#tiles [data-act=tiles-edit]');
  var side = document.getElementById('side') || document.body;
  var folded = Array.prototype.map.call(document.querySelectorAll('.panel-unused summary'), function (x) { return x.textContent; });
  var open = Array.prototype.filter.call(document.querySelectorAll('.panel'), function (p) { return !p.closest('.panel-unused'); })
    .map(function (p) { return p.textContent; }).join(' ');
  return { chooser: bar ? bar.textContent.trim() : '', tiles: /Tiles…/.test(document.getElementById('tiles').textContent), folded: folded, open: open };
})()
"""


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", RUNS)
def test_a_page_opened_and_each_of_its_tables_opened_is_read_whole(browser, tmp_path, name, size):
    steps = [{"eval": MEASURE},
             {"eval": CLICK % "[data-act=present-checks]"}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % "#tiles .pc [data-act=present-detail]"}, {"wait": 400}, {"eval": MEASURE},
             {"eval": LOOK}]
    got = [x for x in _measured(browser, tmp_path, name, size, steps) if isinstance(x, dict)]
    assert len(got) == 5
    for g in got[:4]:
        assert g["bad"] == [], (name, size, g["bad"][:5])
        assert all(n <= 2 for n in g["notices"]), (name, size, g["notices"])
    opened = got[0]
    if size == (1280, 800):
        # the result within the first screen: its run line, notices, cards and the checks line
        assert opened["checksBottom"] is not None and opened["checksBottom"] <= opened["vh"], (name, opened["checksBottom"], opened["vh"])
    for n in got[1]["names"]:
        assert n["tip"] and len(n["tip"].split()) <= 12 and n["keys"] >= 0 and n["info"], (name, n)
    look = got[4]
    assert look["chooser"] == "Cards…" and not look["tiles"], look
    if name.startswith(("dc_", "dx_")):
        # a converter's run: the panels it does not use folded, and nothing open speaks of a device's input or of the
        # analyzer's generator
        assert look["folded"] and look["folded"][0].startswith("Settings a DAC run does not take"), look["folded"]
        assert not any(w in look["open"] for w in ("Say how the device", "It listens to what the device", "Detector",
                                                    "External gain", "Floors on other ranges", "Block")), look["open"][:600]


EVERY = CLICK % '[data-act=present-detail][data-fig="*"]'
WINDOW = r"""
(function () {
  var tables = Array.prototype.map.call(document.querySelectorAll('#tiles table.dt.every'), function (t) {
    var heads = Array.prototype.map.call(t.querySelectorAll('thead th'), function (h) { return h.textContent; });
    var rows = Array.prototype.map.call(t.querySelectorAll('tbody tr'), function (r) {
      return Array.prototype.map.call(r.querySelectorAll('th, td'), function (c) { return c.textContent.trim(); }); });
    return { heads: heads, rows: rows };
  });
  var figs = Array.prototype.every.call(document.querySelectorAll('#tiles .pc .trow'), function (r) {
    var v = r.querySelector('.tval'), u = r.querySelector('.tunit');
    return !u || (v.parentNode === u.parentNode && v.parentNode.classList.contains('nw'));
  });
  var marks = Array.prototype.map.call(document.querySelectorAll('#tiles .pc .stand i'), function (i) { return i.textContent; });
  return { tables: tables, text: document.getElementById('tiles').textContent, figs: figs, marks: marks };
})()
"""


def test_every_reading_is_a_table_per_kind_of_column_and_no_name_is_said_twice(browser, tmp_path):
    """A multitone whose channels read apart: its L and R figures under L and R, its crosstalk under L→R and R→L in a
    table of its own, never a channel's row blanked under a direction's heading; and a DAC's digital zero said once."""
    got = [x for x in _measured(browser, tmp_path, "ax_imd_multitone_lr", (1440, 900), [{"eval": EVERY}, {"wait": 400}, {"eval": WINDOW}])
           if isinstance(x, dict)][0]
    lr = next(t for t in got["tables"] if t["heads"][1:3] == ["L", "R"])
    way = next(t for t in got["tables"] if t["heads"][1:3] == ["L→R", "R→L"])
    level = next(r for r in lr["rows"] if r[0].startswith("Level (equivalent sine)"))
    assert "—" not in level[1:3] and level[1] != level[2], level
    assert [r[0] for r in way["rows"]] == ["Crosstalk, worst tone"] and all(r[0] != "Crosstalk, worst tone" for r in lr["rows"])
    assert got["figs"], "a figure parted from its unit"
    got = [x for x in _measured(browser, tmp_path / "dac", "dc_noise", (1440, 900), [{"eval": EVERY}, {"wait": 400}, {"eval": WINDOW}])
           if isinstance(x, dict)][0]
    assert "digital digital" not in got["text"].lower(), got["text"][:400]


def test_a_bound_s_mark_is_its_own_sign(browser, tmp_path):
    r = rec("an_imd_npr")
    for ch in r["results"]["channels"].values():
        ch["notches"][0].update(nprAtLeast=True, lineAlone=True)
        ch.update(npr=ch["notches"][0]["npr"], nprAtLeast=True)
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        got = [x for x in browser.run(srv.url + "/", 1440, 900, ready("imd"), [{"eval": WINDOW}]) if isinstance(x, dict)][0]
    finally:
        ctl.shutdown()
        srv.stop()
    assert ">" in got["marks"] and "at least this" in got["text"], got["marks"]


PANELS = r"""
(function () {
  QA.S.server.settings.trend.by = 'By hand';
  var trend = QA.panels('trend');
  var imd = QA.panels('imd');
  var tvf = QA.panels('tvf');
  var open = function (html) { var d = document.createElement('div'); d.innerHTML = html; Array.prototype.forEach.call(d.querySelectorAll('details.panel-unused'), function (x) { x.remove(); }); return d.innerHTML; };
  return { trend: open(trend), imd: imd, imdOpen: open(imd), tvf: tvf };
})()
"""
WAITING = r"""
(function () {
  var was = QA.S.server.current.noise;
  QA.S.server.current.noise = 'r9999';
  var other = QA.present.of('noise'), said = QA.tiles('noise');
  QA.S.server.current.noise = was;
  return { other: other === null, said: said };
})()
"""


def test_a_dac_page_s_panels_offer_what_its_run_reads_and_a_run_not_on_show_is_never_drawn(browser, tmp_path):
    """Readings over time left at By hand: a DAC run still offers Run for and Logging interval; Intermodulation's FFT
    size, which a DAC run does not read, folded; the setting is called Steps, its choices steps; and while another run
    is read the page says so, never the run before's figures."""
    r = rec("dc_noise")
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        got = [x for x in browser.run(srv.url + "/", 1440, 900, ready("noise"), [{"eval": PANELS}, {"eval": WAITING}]) if isinstance(x, dict)]
    finally:
        ctl.shutdown()
        srv.stop()
    pn, wt = got
    assert 'data-set="trend.duration"' in pn["trend"] and 'data-set="trend.every"' in pn["trend"]
    assert 'data-set="imd.fft"' in pn["imd"] and 'data-set="imd.fft"' not in pn["imdOpen"]
    assert '<span>Points</span>' not in pn["tvf"] and ("10 steps" in pn["tvf"] or 'label: ' not in pn["tvf"])
    assert wt["other"] and "Reading run r9999" in wt["said"], wt


def test_the_self_test_reads_every_page_drawn_from_its_presentation_and_live_cards_keep_their_heights():
    root = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"
    st = root.joinpath("selftest.js").read_text(encoding="utf-8")
    assert "const READ_AT_PAGES = ['thd', 'noise', 'imd', 'trend'];" in st and "classList.contains('stale')" not in st[st.index("a noise reading has no steps"):st.index("a response of four long sweeps")]
    tl = root.joinpath("tiles.js").read_text(encoding="utf-8")
    assert "el.querySelectorAll('.tile, .pc')" in tl
