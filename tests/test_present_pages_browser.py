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
RUNS = ("an_noise", "an_imd_smpte", "an_imd_multitone", "an_imd_sweep", "an_trend_stopped", "dc_noise", "dc_imd", "dx_trend")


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
        assert look["folded"] and look["folded"][0].startswith("Not used by a DAC run"), look["folded"]
        assert not any(w in look["open"] for w in ("Say how the device", "It listens to what the device", "Detector",
                                                    "External gain", "Floors on other ranges", "Block")), look["open"][:600]
