"""The DAC check page measured where it is drawn, in a rendering browser (tests/browser.py), at 1280 by 800 and 1440 by
900: a clean check, one whose stream broke, one whose channels are swapped, one at 192 kHz and a DSD check. Nothing runs
past the box that holds it (QA.unreadable) as opened, with a check's evidence open, with every reading open and with a
card's detail open; at 1280 by 800 the verdict line, the summary table's head and the first cards on the first screen;
every row's name and every card's with its hover line (at most twelve words, reached by the keyboard) and its (i); the
card chooser named "Cards…"; and the settings column folding what the check does not read."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_present_checkpage import rec  # noqa: E402
from test_present_sweeps_browser import CLICK, serve_sweep  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
RUNS = ("dc_clean", "dx_drop", "dx_swap", "dc_192k", "dc_dsd")

READY = "!!(window.QA && QA.S && QA.S.results && QA.S.results.dac && QA.page() === 'dac' && document.querySelector('#tiles .cs-summary'))"
MEASURE = r"""
(function () {
  var vh = window.innerHeight, q = function (s) { return document.querySelector(s); };
  var bottom = function (e) { return e ? Math.round(e.getBoundingClientRect().bottom) : null; };
  var names = [];
  document.querySelectorAll('#tiles .cs-summary th[scope=row]').forEach(function (h) {
    names.push({ text: h.textContent, tip: h.getAttribute('data-tip'), keys: h.tabIndex, info: !!h.querySelector('.info') });
  });
  document.querySelectorAll('#tiles .pc .tile-head').forEach(function (h) {
    var n = h.querySelector('.pc-name'), i = h.querySelector('.info');
    names.push({ text: (n || h).textContent, tip: n ? n.getAttribute('data-tip') : '', keys: n ? n.tabIndex : -1, info: !!i });
  });
  var cards = document.querySelectorAll('#tiles .pc');
  var bar = q('#tiles [data-act=tiles-edit]');
  var panels = Array.prototype.map.call(document.querySelectorAll('#panels details.panel-unused > summary'), function (s) { return s.textContent; });
  var every = q('#tiles section.detail[aria-label="All results"]');
  return { bad: QA.unreadable(), vh: vh, text: document.getElementById('tiles').innerText,
           evOpen: !!q('#tiles .cs-summary .ck-ev'), everyOpen: !!every, everyLen: every ? every.innerText.length : 0,
           foldClosed: every ? Array.prototype.every.call(every.querySelectorAll('details.rec-fold'), function (d) { return !d.open; }) : null,
           cardOpen: !!q('#tiles section.detail[aria-label^="Detail of"]'), line: bottom(q('#tiles .cs-line')), head: bottom(q('#tiles .cs-table thead')),
           firstCard: bottom(cards[0]), names: names, chooser: bar ? bar.textContent.trim() : '', folded: panels,
           order: q('#tiles .cs-summary') && q('#tiles .cards') ? !!(q('#tiles .cs-summary').compareDocumentPosition(q('#tiles .cards')) & 4) : false };
})()
"""


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


def _measured(browser, tmp_path, name, size, steps):
    r = rec(name)
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        return browser.run(srv.url + "/", size[0], size[1], READY, steps)
    finally:
        ctl.shutdown()
        srv.stop()


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", RUNS)
def test_the_check_page_opened_and_each_of_its_tables_opened_is_read_whole(browser, tmp_path, name, size):
    steps = [{"eval": MEASURE},
             {"eval": CLICK % "#tiles .cs-summary [data-act=present-check]"}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % "#tiles .pc [data-act=present-detail]"}, {"wait": 400}, {"eval": MEASURE}]
    got = [x for x in _measured(browser, tmp_path, name, size, steps) if isinstance(x, dict)]
    assert len(got) == 4
    for g in got:
        assert g["bad"] == [], (name, size, g["bad"][:5])
        # (the standard's L1 and L2, a book's annex or a design section never in the page's words, Every reading's included)
        assert not __import__("re").search(r"\bL[12]\b|\bSB D\.|\b\d\.\d+'s ", g["text"]), (name, __import__("re").findall(r".{0,40}(?:\bL[12]\b|SB D\.|\d\.\d+'s ).{0,20}", g["text"])[:4])
    # (each click seen to open what it opens: never passed over)
    assert got[1]["evOpen"], name
    assert got[2]["everyOpen"] and got[2]["foldClosed"], name
    assert got[3]["cardOpen"] and not got[3]["everyOpen"], name          # (a card's Detail opened in Every reading's place)
    if name == "dc_clean":                    # (Every reading of a clean check, its fold closed: readable, nothing lost)
        assert got[2]["everyLen"] < 15000, got[2]["everyLen"]
    opened = got[0]
    assert opened["order"], name                                          # the summary first, then the cards
    if size == (1280, 800):
        assert opened["line"] is not None and opened["head"] is not None and opened["firstCard"] is not None
        assert max(opened["line"], opened["head"], opened["firstCard"]) <= opened["vh"], (name, opened)
    for n in opened["names"]:
        assert n["tip"] and len(n["tip"].split()) <= 12 and n["keys"] >= 0 and n["info"], (name, n)
    assert opened["chooser"] == "Cards…", opened["chooser"]
    assert any(s.startswith("Not used by the DAC check: Sequence formats") for s in opened["folded"]), opened["folded"]
