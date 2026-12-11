"""The window's readability check (QA.unreadable) in a rendering browser (tests/browser.py) has the class "a pair of
channels written to two places": a Level & distortion run whose input clipped (its level and watts bounds, the pair the
owner saw as "> 0.741 W" beside "> 0.74 W") reads clean, its line in the history strip is made from its cards, and a card and a table row planted with a pair written to two
places are each caught."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser, serve_run  # noqa: E402

pytestmark = need_browser
HERE = Path(__file__).resolve().parent / "fixtures" / "present"
READY = "!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && document.querySelector('#tiles .pc'))"
STRIP = r"""
(function () {
  var r = QA.S.results.thd, on = document.querySelector('#film .fcard.on .fopen');
  var lines = on ? Array.prototype.map.call(on.querySelectorAll('small.fline'), function (x) { return [x.textContent.trim(), x.getAttribute('title')]; }) : [];
  return { parts: r.present && r.present.headline ? r.present.headline.parts : null, stored: (r.results || {}).summary || null, lines: lines };
})()
"""
HIDE = r"""
(function () {
  var r = QA.S.results.thd;
  QA.S.ui.cardsOff = QA.S.ui.cardsOff || {};
  QA.S.ui.cardsOff.thd = (r.present.headline.parts || []).map(function (x) { return x.id; });
  QA.render();
  return true;
})()
"""
HIDDEN = r"""
(function () {
  var on = document.querySelector('#film .fcard.on .fopen'), small = on ? on.querySelectorAll('small') : [];
  var out = { lines: on ? on.querySelectorAll('small.fline').length : -1, last: small.length ? small[small.length - 1].textContent.trim() : null };
  QA.S.ui.cardsOff.thd = [];
  QA.render();
  return out;
})()
"""
PLANT = r"""
(function () {
  var box = document.getElementById('tiles');
  var card = document.createElement('div');
  card.className = 'pc'; card.setAttribute('data-fig', 'planted');
  card.innerHTML = '<div class="tile-head"><span class="pc-name">Planted</span></div><div class="pc-figs">'
    + '<div class="trow"><span class="ch l">L</span><span class="tfig nw"><span class="tval num">0.000007</span><span class="tunit">%</span></span></div>'
    + '<div class="trow"><span class="ch r">R</span><span class="tfig nw"><span class="tval num">0.0000074</span><span class="tunit">%</span></span></div></div>';
  box.appendChild(card);
  var t = document.createElement('table');
  t.className = 'dt';
  t.innerHTML = '<thead><tr><th>Reading</th><th>L</th><th>R</th></tr></thead><tbody><tr><th>Planted row</th><td>&lt; −92 dBc</td><td>&lt; −90.9 dBc</td></tr></tbody>';
  box.appendChild(t);
  // (two column groups of one direction pair each: never R→L of one beside L→R of the next)
  var g = document.createElement('table');
  g.className = 'dt';
  g.innerHTML = '<thead><tr><th></th><th colspan="2">Crosstalk</th><th colspan="2">In a band</th></tr><tr><th>Frequency</th><th>L→R</th><th>R→L</th><th>L→R</th><th>R→L</th></tr></thead>'
    + '<tbody><tr><th>20 Hz</th><td>−100 dB</td><td>−100 dB</td><td>−131.8 dB</td><td>−131.8 dB</td></tr></tbody>';
  box.appendChild(g);
  // (a table of rows of spans, its channels' columns apart: "L · dBV" and "R · dBV")
  var d = document.createElement('div');
  d.className = 'table-scroll';
  d.innerHTML = '<div class="table-head"><span>Frequency</span><span>L · dBV</span><span>L · dBc</span><span>R · dBV</span><span>R · dBc</span></div>'
    + '<div class="table-row"><span>1 kHz</span><span>+1.2</span><span>−90.0</span><span>+1.25</span><span>−90.0</span></div>';
  box.appendChild(d);
  // (a DAC record's columns by direction: "L→R, heard on R" beside "R→L, heard on L")
  var h = document.createElement('table');
  h.className = 'dt';
  h.innerHTML = '<thead><tr><th>Reading</th><th>L→R, heard on R</th><th>R→L, heard on L</th></tr></thead><tbody><tr><th>Heard</th><td>−98 dB</td><td>−98.1 dB</td></tr></tbody>';
  box.appendChild(h);
  return true;
})()
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    rec = json.loads((HERE / "analogue_thd_clipped.json").read_text(encoding="utf-8"))
    ctl, srv = serve_run(tmp_path_factory.mktemp("served"), rec)
    yield ctl, srv
    ctl.shutdown()
    srv.stop()


def test_a_pair_written_to_two_places_is_caught_and_a_clipped_run_reads_clean(tmp_path, served):
    ctl, srv = served
    with Browser(tmp_path) as b:
        out = b.run(srv.url + "/", 1440, 900, READY, [{"wait": 600}, {"eval": "QA.pairsApart()"},
                                                     {"eval": "Array.prototype.map.call(document.querySelectorAll('#tiles .pc .tval'), function (x) { return x.textContent; })"},
                                                     {"eval": STRIP}, {"eval": "QA.unreadable()"}, {"eval": HIDE}, {"wait": 400}, {"eval": HIDDEN}, {"wait": 400},
                                                     {"eval": PLANT}, {"wait": 100}, {"eval": "QA.unreadable()"}])
    clean, figs, strip, bad = out[0], out[1], out[2], out[-1]
    assert out[3] == [], out[3]                      # (the whole check clean before anything is planted)
    # (the run on show's lines in the history strip: its first two cards as the page shows them, a line each, each figure
    # whole, never the summary it stored)
    assert strip["parts"] and len(strip["lines"]) == 2, strip
    for (text, title), part in zip(strip["lines"], strip["parts"]):
        assert title == "As the page shows it now: " + part["name"] + ": " + part["text"], (title, part)
        assert text.split(": ")[0] and ": " in text, text                       # (never a figure without its name)
    assert strip["stored"] not in " ".join(t for t, _ in strip["lines"]), strip
    # (every card hidden: the line the run stored, as before this build)
    assert out[5]["lines"] == 0 and out[5]["last"] and out[5]["last"][:8] == strip["stored"][:8], (out[5], strip["stored"])
    assert clean == [], clean
    assert clean == [], clean
    assert any(v.startswith(">") for v in figs), figs                 # (the clipped run's bounds are on the page)
    pairs = [x for x in bad if x.startswith("a pair of channels written to different places")]
    assert any("“0.000007 %” beside “0.0000074 %”" in x for x in pairs), bad
    assert any("“< −92 dBc” beside “< −90.9 dBc”" in x for x in pairs), bad
    assert any("“+1.2” beside “+1.25”" in x for x in pairs), bad
    assert not any("131.8" in x for x in pairs), bad
    assert any("“−98 dB” beside “−98.1 dB”" in x for x in pairs), bad
