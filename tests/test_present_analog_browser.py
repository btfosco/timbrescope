"""Frequency response, Output & input impedance, Impedance and CMRR measured where they are drawn, in a rendering browser
(tests/browser.py), at 1280 by 800 and 1440 by 900: a run of each page kept by 0.14.0, one of one channel, one whose
input clipped and one near the floor. Nothing runs past the box that holds it (QA.unreadable) as opened, with its checks
open, with every reading open and with a card's detail open; at 1280 by 800 the run's line, its cards and the top of
the graph on the first screen; every card's name and every check's with its hover line (at most twelve words, reached
by the keyboard) and its (i); the card chooser named "Cards…"; no old tile drawn. And on a converter project: each page
says in one line why it is not read there and where it is, the Frequency response page the latest sweep's response and
one button to that page, its settings folded, its run line and the list saying nothing of an analogue device."""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_present_analog import rec  # noqa: E402
from test_present_sweeps_browser import CLICK, MEASURE, ready, serve_sweep  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
RUNS = ("fr", "fr_clipped", "fr_ref", "fr_loop", "zout", "zout_one", "zout_spk", "zout_input", "imp", "imp_mass", "cmrr_lower", "cmrr_iec")
ROOT = Path(__file__).resolve().parents[1]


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
  var bar = document.querySelector('#tiles [data-act=tiles-edit]'), g = document.getElementById('graph');
  return { chooser: bar ? bar.textContent.trim() : '', tiles: !!document.querySelector('#tiles .tile, #tiles .headline'),
           graphTop: g ? Math.round(g.getBoundingClientRect().top) : null, cardsBottom: Math.round(Math.max.apply(null,
             Array.prototype.map.call(document.querySelectorAll('#tiles .pc'), function (x) { return x.getBoundingClientRect().bottom; }))),
           vh: window.innerHeight, line: (document.querySelector('#titlebar .sub') || {}).textContent || '' };
})()
"""


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", RUNS)
def test_each_page_opened_and_each_of_its_tables_opened_is_read_whole(browser, tmp_path, name, size):
    steps = [{"eval": MEASURE}, {"eval": LOOK},
             {"eval": CLICK % "[data-act=present-checks]"}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": MEASURE}, {"eval": EVERY},
             {"eval": CLICK % "#tiles .pc [data-act=present-detail]"}, {"wait": 400}, {"eval": MEASURE}]
    if rec(name)["meas"] in ("zout", "cmrr"):                                        # (and every tone, alone)
        steps += [{"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": MEASURE}, {"eval": EVERY}]
    out = [x for x in _measured(browser, tmp_path, name, size, steps) if isinstance(x, dict)]
    evs = [x for x in out if "everyChars" in x]
    every = evs[0]
    got = [x for x in out if "everyChars" not in x]
    assert len(got) == (6 if len(evs) > 1 else 5)
    assert 0 < every["everyChars"] < 15000 and every["rows"] > 5, (name, every)          # (folds closed, the usual run)
    for e in evs:                                                       # (no table scrolls sideways, at 1280 either)
        assert e["sideways"] == [], (name, size, e["sideways"])
    if len(evs) > 1:
        assert got[5]["steps"] > 0 and got[5]["bad"] == [], (name, got[5]["bad"][:4])
    look = got[1]
    for g in [got[0]] + got[2:]:
        assert g["bad"] == [], (name, size, g["bad"][:5])
        assert all(n <= 2 for n in g["notices"]), (name, size, g["notices"])
    assert look["chooser"] == "Cards…" and not look["tiles"], look
    assert look["line"].startswith("Run ") and "as measured" in look["line"], look["line"]
    if size == (1280, 800):
        assert look["graphTop"] is not None and look["graphTop"] < look["vh"] and look["cardsBottom"] <= look["vh"], (name, look)
    for n in got[2]["names"]:
        assert n["tip"] and len(n["tip"].split()) <= 12 and n["keys"] >= 0 and n["info"], (name, n)


EVERY = r"""
(function () {
  var d = document.querySelector('#tiles section.detail[aria-label="Every reading"]');
  var wide = Array.prototype.filter.call(document.querySelectorAll('#tiles .table-scroll'), function (b) { return b.scrollWidth > b.clientWidth + 1; })
    .map(function (b) { return (b.getAttribute('data-name') || '') + ' ' + b.scrollWidth + '>' + b.clientWidth; });
  return { everyChars: d ? d.innerText.length : 0, rows: d ? d.querySelectorAll('tbody tr').length : 0, sideways: wide };
})()
"""


CONVERTER = r"""
(function () {
  var t = document.getElementById('tiles'), e = t.querySelector('.elsewhere'), nav = document.querySelector('#nav [data-page="%s"]');
  var panels = document.getElementById('panels'), open = panels.cloneNode(true);
  Array.prototype.forEach.call(open.querySelectorAll('details.panel-unused'), function (x) { x.remove(); });
  return { said: e ? e.textContent : '', button: !!t.querySelector('[data-act=present-sweep]'), nav: nav ? nav.textContent : '',
           folded: (panels.querySelector('details.panel-unused > summary') || {}).textContent || '', open: open.textContent,
           title: document.getElementById('titlebar').textContent, bad: QA.unreadable(), banners: document.getElementById('banners').textContent,
           empty: (document.getElementById('plotEmpty') || {}).textContent || '' };
})()
"""


def _converter(tmp_path, sweep: bool):
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    ctl.new_project("DAC", {"dut": "none"})
    ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "player": "This computer"}})
    if sweep:
        with gzip.open(ROOT / "tests" / "fixtures" / "present" / "sweep_dc_tvf.json.gz", "rt", encoding="utf-8") as f:
            r = json.load(f)
        ctl.session.add_run("tvf", ctl.settings, E.Raw("tvf", 48000, {}), r["results"], r.get("verdict"))
    return ctl, srv


@pytest.mark.parametrize("sweep", (True, False), ids=("with a sweep", "no sweep yet"))
@pytest.mark.parametrize("page", ("fr", "zout", "imp", "cmrr"))
def test_on_a_converter_project_each_page_says_why_it_is_not_read_there_and_where_it_is(browser, tmp_path, page, sweep):
    ctl, srv = _converter(tmp_path, sweep)
    try:
        ctl.set_view({"page": page})
        steps = [{"eval": CONVERTER % page}]
        if page == "fr":
            steps += [{"eval": CLICK % "[data-act=present-sweep]"}, {"wait": 2000},
                      {"eval": "({ page: QA.page(), view: QA.present.view('tvf') })"}]
        got = [x for x in browser.run(srv.url + "/", 1280, 800, f"QA.page() === '{page}' && !!document.querySelector('#tiles .elsewhere')", steps)
               if isinstance(x, dict)]
    finally:
        ctl.shutdown()
        srv.stop()
    g = got[0]
    assert g["said"].startswith("Not read on a DAC project.") and "DAC" in g["said"], g["said"]
    assert g["bad"] == [], g["bad"][:4]
    assert g["folded"].startswith("Not used on a DAC project: ") and 'data-set="' not in g["open"], g["folded"]
    assert "Not read on a DAC project" in g["title"] and "Next run" not in g["title"] and "will play" not in g["title"]
    assert "characterised" not in g["banners"]
    assert g["empty"] == "Not read on a DAC project: see above.", g["empty"]          # (never "Press Run")
    if page == "fr":
        assert g["button"] and "Read in Frequency sweep" in g["nav"]
        assert ("Latest sweep, run r0001" in g["said"] and "Response, largest departure" in g["said"]) if sweep else "No frequency sweep in this project yet." in g["said"]
        assert got[1] == {"page": "tvf", "view": "response"} or not sweep, got[1]
    else:
        assert not g["button"] and "Not read of a DAC" in g["nav"]
