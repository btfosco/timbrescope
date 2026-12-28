"""Impulse & step response's tables measured where they are drawn, in a rendering browser (tests/browser.py): a run whose
every ringing time is at most what a perfect wire gives, so that every cell of Ringing times is an upper bound. With All
results open, no table of it scrolls sideways and nothing is cut off; nor with times, their variation and a level below the floor."""
from __future__ import annotations

import json

import pytest

from app import dacanalyse as DA

import test_dac_response_run as RUN
from browser import Browser, need_browser
from test_present_sweeps_browser import CLICK, ready, serve_sweep

pytestmark = need_browser
M = "impulse"
_native_dir = RUN._native_dir
LOOK = r"""
(function () {
  var wide = [], cells = [];
  document.querySelectorAll('#tiles .detail .table-scroll').forEach(function (b) {
    if (b.scrollWidth > b.clientWidth + 1) wide.push(b.getAttribute('data-name') + ': ' + b.scrollWidth + ' in ' + b.clientWidth);
  });
  document.querySelectorAll('#tiles .detail .table-scroll[data-name="Ringing times"] tbody td').forEach(function (c) { cells.push(c.textContent.trim()); });
  return { wide: wide, cells: cells, bad: QA.unreadable() };
})()
"""


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


@pytest.fixture(scope="module")
def bounds(tmp_path_factory):
    s = RUN.settings({"levels": "-10, -20, -30", "sweeps": 2})
    raw, _ = RUN.acquired(tmp_path_factory.mktemp("bounds"), s)
    res = DA.analyse(raw, s)
    for c in res["dac"]["record"]["response"]["channels"].values():
        assert all(t[side + "Code"] == "analysisLimited" for t in c["times"] for side in ("before", "after"))
    return {"meas": M, "results": res, "settings": s, "verdict": None}


@pytest.fixture(scope="module")
def mixed(bounds):
    """The same run with two levels timed, each with its run-to-run variation, and one below the floor."""
    r = json.loads(json.dumps(bounds))
    for p in r["results"]["dac"]["results"]:
        for c in (((p.get("record") or {}).get("response") or {}).get("channels") or {}).values():
            for t, ms, off in zip(c["times"], (0.732, 7.29, None), (0.0201, 0.0254, None)):
                for side in ("before", "after"):
                    t.update({side + "Ms": ms, side + "Code": None if ms else "belowFloor", side + "AtMostMs": None,
                              side + "LessMs": off, side + "MoreMs": off})
                t["overFloorDb"] = 81.8 if ms else 1.79
    return r


SIZES = pytest.mark.parametrize("size", [(1440, 900), (1040, 900)], ids=lambda s: f"{s[0]}x{s[1]}")


def _seen(browser, record, tmp_path, size):
    ctl, srv = serve_sweep(tmp_path, record)
    try:
        got = browser.run(srv.url + "/", size[0], size[1], ready(M),
                          [{"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 600}, {"eval": LOOK}])
    finally:
        ctl.shutdown()
        srv.stop()
    return [x for x in got if isinstance(x, dict)][-1]


@SIZES
def test_no_table_scrolls_sideways_with_every_ringing_time_a_bound(browser, bounds, tmp_path, size):
    seen = _seen(browser, bounds, tmp_path, size)
    assert sum(c.startswith("≤ ") for c in seen["cells"]) == 12, seen["cells"]       # (three levels, two sides, two channels)
    assert seen["wide"] == [] and seen["bad"] == [], seen


@SIZES
def test_no_table_scrolls_sideways_with_a_level_below_the_floor(browser, mixed, tmp_path, size):
    seen = _seen(browser, mixed, tmp_path, size)
    assert seen["cells"].count("below the floor") == 4 and "−0.025, +0.025" in seen["cells"], seen["cells"]
    assert seen["wide"] == [] and seen["bad"] == [], seen
