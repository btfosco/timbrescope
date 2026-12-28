"""The four pages only a DAC plays measured where they are drawn, in a rendering browser (tests/browser.py), at 1280 by
800 and 1440 by 900: a clean run of each, one whose stream broke, one at another rate and a DSD run. Nothing runs past
the box that holds it (QA.unreadable) as opened, with its checks open, with every reading open and with a card's
detail open; a notice two lines at most; at 1280 by 800 the run's line, its notices, its cards and the checks line on
the first screen; every card's name and every check's with its hover line (at most twelve words, reached by the
keyboard) and its (i), the (i) on its name's last line; the card chooser named "Cards"; and the settings column
saying what a DAC run of the page reads, nothing of an analogue device."""
from __future__ import annotations

import sys
import re
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_present_dacpages import ALL, rec  # noqa: E402
from test_present_sweeps_browser import CLICK, MEASURE, ready, serve_sweep  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
RUNS = tuple(n for n in ("dc_nmod", "dc_oob", "dc_lowlevel", "dc_jtest", "dx_oob_drop", "dx_jtest_nochar", "dc_oob_44k",
                         "dc_lowlevel_dsd") if n in ALL)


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
  var panels = Array.prototype.map.call(document.querySelectorAll('.panel'), function (p) { return p.textContent; }).join(' ');
  var heads = Array.prototype.map.call(document.querySelectorAll('#tiles .pc .tile-head'), function (h) {
    var n = h.querySelector('.pc-name-end') || h.querySelector('.pc-name'), i = h.querySelector('.info');
    if (!n || !i) return null;
    var a = n.getBoundingClientRect(), b = i.getBoundingClientRect();
    return Math.abs((a.bottom) - (b.bottom)) <= 6 || (b.top >= a.top - 2 && b.bottom <= a.bottom + 2);
  });
  return { chooser: bar ? bar.textContent.trim() : '', tiles: /Tiles…/.test(document.getElementById('tiles').textContent), panels: panels,
           infoOnLine: heads.every(function (x) { return x !== false; }), placeholder: (document.getElementById('pName') || {}).placeholder || '' };
})()
"""


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", RUNS)
def test_a_dac_only_page_opened_and_each_of_its_tables_opened_is_read_whole(browser, tmp_path, name, size):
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
        assert opened["checksBottom"] is not None and opened["checksBottom"] <= opened["vh"], (name, opened["checksBottom"], opened["vh"])
    for n in got[1]["names"]:
        assert n["tip"] and len(n["tip"].split()) <= 12 and n["keys"] >= 0 and n["info"], (name, n)
    look = got[4]
    assert look["chooser"] == "Cards" and not look["tiles"], look
    assert look["infoOnLine"], name
    # the settings column: what a DAC run of this page reads, and nothing of an analogue device
    assert re.search(r"Uses [^·]{4,80} from this page\. All other settings come from the DAC page\.", look["panels"]), look["panels"][:400]
    assert not any(w in look["panels"] for w in ("Say how the device", "the device’s input", "External gain", "1 W into 8 Ω"))
    assert "1 W into 8 Ω" not in look["placeholder"]


DSD_PANELS = r"""
(function () {
  var S = QA.S.server.settings;
  S.dac.source = 'Test files'; S.dac.format = 'DSD'; S.lowlevel.what = 'All';
  var html = QA.panels('lowlevel'), d = document.createElement('div');
  d.innerHTML = html;
  Array.prototype.forEach.call(d.querySelectorAll('details.panel-unused'), function (x) { x.remove(); });
  var open = d.innerHTML;
  S.dac.format = 'PCM';
  var pcm = QA.panels('lowlevel');
  return { open: open, all: html, pcm: pcm };
})()
"""


def test_a_dsd_run_s_settings_column_folds_what_it_does_not_read(browser, tmp_path):
    """A DSD run of Low-level signals plays a set of its own: the page's Measure, offsets and tone are folded, and the
    format line says it reads nothing of the page; a PCM run reads them, open."""
    r = rec("dc_lowlevel_dsd")
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        got = [x for x in browser.run(srv.url + "/", 1440, 900, ready("lowlevel"), [{"eval": DSD_PANELS}]) if isinstance(x, dict)][0]
    finally:
        ctl.shutdown()
        srv.stop()
    assert 'data-set="lowlevel.offsetPlan"' in got["all"] and 'data-set="lowlevel.offsetPlan"' not in got["open"]
    assert 'data-set="lowlevel.what"' not in got["open"] and "A DSD run plays a set of its own here: it reads nothing from this page, its format and level from the DAC page." in got["open"]
    assert 'data-set="lowlevel.offsetPlan"' in got["pcm"] and "Settings a DAC run does not take" not in got["pcm"]
