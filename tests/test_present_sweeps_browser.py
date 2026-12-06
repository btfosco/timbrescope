"""The three stepped sweeps measured where they are drawn, in a rendering browser (tests/browser.py), at 1280 by 800 and
1440 by 900, for runs of both sources, one with something wrong, one saved by an earlier version: nothing runs past
the box that holds it (QA.unreadable) as opened, with its checks open, with every step and with every reading open;
a notice two lines at most; at 1280 by 800 the run's line, its notices, its cards and the checks line on the first
screen; every card's name and every check's with its hover line (at most twelve words, reached by the keyboard) and
its (i); and the readability check failing on a step table made to run past its box."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_present_sweeps import rec  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
RUNS = ("aw_tvf", "aw_tvl", "aw_xtalk", "ac_tvf", "dc_tvf", "dc_tvl", "dx_xtalk", "old_tvf")


def serve_sweep(tmp: Path, record: dict):
    """A controller on the simulated analyzer and its server, `record` kept as a run of a project and put on show on
    its own page: (controller, server). The caller shuts both down."""
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    ctl.new_project("Page", {"dut": "none"})
    m = record["meas"]
    if record["results"].get("generic"):
        ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files"}})
    info = ctl.session.add_run(m, record.get("settings") or ctl.settings, E.Raw(m, 48000, {}), record["results"], record.get("verdict"))
    ctl.open_run(info["id"])
    ctl.set_view({"page": m})
    return ctl, srv


def ready(m: str) -> str:
    return f"!!(window.QA && QA.S && QA.S.results && QA.S.results['{m}'] && QA.page() === '{m}' && document.querySelector('#tiles .pc'))"


MEASURE = r"""
(function () {
  var vh = window.innerHeight;
  var lines = function (el) { var cs = getComputedStyle(el), lh = parseFloat(cs.lineHeight) || 18; return Math.round(el.getBoundingClientRect().height / lh); };
  var bottom = function (sel) { var e = document.querySelector(sel); return e ? Math.round(e.getBoundingClientRect().bottom) : null; };
  var names = [];
  document.querySelectorAll('#tiles .pc .tile-head').forEach(function (h) {
    var n = h.querySelector('.pc-name'), i = h.querySelector('.info');
    names.push({ text: (n || h).textContent, tip: n ? n.getAttribute('data-tip') : '', keys: n ? n.tabIndex : -1, info: !!i });
  });
  document.querySelectorAll('#tiles .checks th.ck-name').forEach(function (h) {
    names.push({ text: h.textContent, tip: h.getAttribute('data-tip'), keys: h.tabIndex, info: !!h.querySelector('.info') });
  });
  return { bad: QA.unreadable(), notices: Array.prototype.map.call(document.querySelectorAll('#tiles .notice .ntext'), function (x) { return lines(x); }),
           checksBottom: bottom('#tiles .ck-line'), vh: vh, names: names, steps: document.querySelectorAll('#tiles .dt.steps tbody tr').length };
})()
"""
CLICK = "(function () { var b = document.querySelector(%r); if (b) b.click(); return !!b; })()"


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


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", RUNS)
def test_a_sweep_page_opened_and_each_of_its_tables_opened_is_read_whole(browser, tmp_path, name, size):
    steps = [{"eval": MEASURE},
             {"eval": CLICK % "[data-act=present-checks]"}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": MEASURE},
             {"eval": CLICK % "#tiles .pc [data-act=present-detail]"}, {"wait": 400}, {"eval": MEASURE}]
    got = [x for x in _measured(browser, tmp_path, name, size, steps) if isinstance(x, dict)]
    assert len(got) == 5
    for g in got:
        assert g["bad"] == [], (name, size, g["bad"][:5])
        assert all(n <= 2 for n in g["notices"]), (name, size, g["notices"])
    opened = got[0]
    if size == (1280, 800):
        # the result within the first screen: its run line, notices, cards and the checks line
        assert opened["checksBottom"] is not None and opened["checksBottom"] <= opened["vh"], (name, opened["checksBottom"], opened["vh"])
    assert got[2]["steps"] > 0 and got[3]["steps"] > 0                          # every step, alone and in every reading
    for n in got[1]["names"]:
        assert n["tip"] and len(n["tip"].split()) <= 12 and n["keys"] >= 0 and n["info"], (name, n)


def test_the_readability_check_finds_a_step_table_run_past_its_box(browser, tmp_path):
    """The control: the same table with its box made not to scroll, and too narrow for it, is found."""
    breaks = ("(function () { var b = document.querySelector('#tiles .detail .table-scroll'); b.className = ''; b.style.overflow = 'visible';"
              " b.style.width = '200px'; return true; })()")
    steps = [{"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": "QA.unreadable()"},
             {"eval": breaks}, {"eval": "QA.unreadable()"}]
    got = [x for x in _measured(browser, tmp_path, "aw_tvf", (1280, 800), steps) if isinstance(x, list)]
    assert got[0] == [] and got[1], got


def test_the_step_table_sorts_by_a_heading_and_back_to_the_order_played(browser, tmp_path):
    """A heading of the step table sorts it, as the table under the graph did: a figure's column largest first, then
    smallest first; the first column its last step first; a third click (the first column's second) as played again.
    Each row keeps its step, and its heading says how the table is sorted."""
    order = ("(function () { return Array.prototype.map.call(document.querySelectorAll('#tiles .dt.steps tbody tr[data-act=step-pick]'),"
             " function (r) { return +r.dataset.i; }); })()")
    sort = CLICK % '#tiles .dt.steps [data-act=steps-sort][data-col="%d"]'
    said = "(function () { var h = document.querySelector('#tiles .dt.steps th[aria-sort=descending], #tiles .dt.steps th[aria-sort=ascending]'); return h ? h.getAttribute('aria-sort') + ' ' + h.textContent : ''; })()"
    steps = [{"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": order},
             {"eval": sort % 1}, {"wait": 300}, {"eval": order}, {"eval": said},
             {"eval": sort % 1}, {"wait": 300}, {"eval": order},
             {"eval": sort % 0}, {"wait": 300}, {"eval": order},
             {"eval": sort % 0}, {"wait": 300}, {"eval": order}, {"eval": said}]
    r = rec("aw_tvf")
    got = [x for x in _measured(browser, tmp_path, "aw_tvf", (1440, 900), steps) if isinstance(x, (list, str))]
    played, worst, head, best, last, back, none = got
    thdn = [((r["results"]["steps"][i].get("L") or {}).get("thdn")) for i in worst]
    vals = [v for v in thdn if v is not None]
    assert played == list(range(len(played))) and len(played) > 3
    assert worst != played and all(a >= b - 0.05 for a, b in zip(vals, vals[1:])), (worst, vals)
    assert head.startswith("descending") and "↓" in head, head
    up = [v for v in (((r["results"]["steps"][i].get("L") or {}).get("thdn")) for i in best) if v is not None]
    assert sorted(best) == played and all(a <= b + 0.05 for a, b in zip(up, up[1:])), (best, up)   # smallest first
    assert last[0] == len(played) - 1 and back == played and none == "", (last, back, none)


def test_every_step_is_one_table_whose_rows_pick_a_step_for_its_spectrum(browser, tmp_path):
    """The steps are one table, the presentation's: a row picks its step, and under the graph is only that step's
    spectrum and waveform (and the run's data), never a second table of the steps."""
    pick = ("(function () { var t = document.querySelector('#tiles .dt.steps tr[data-act=step-pick][data-i=\"2\"]'); if (t) t.click(); return !!t; })()")
    look = ("(function () { var s = document.getElementById('steps'); return { pick: QA.S.ui.stepPick && QA.S.ui.stepPick.i,"
            " tables: s ? s.querySelectorAll('.table-row, table').length : 0, head: s ? s.textContent.slice(0, 60) : '' }; })()")
    steps = [{"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": pick}, {"wait": 600}, {"eval": look}]
    got = _measured(browser, tmp_path, "aw_tvf", (1440, 900), steps)
    seen = [x for x in got if isinstance(x, dict)][-1]
    assert got[1] is True and seen["pick"] == 2 and seen["tables"] == 0 and "spectrum and waveform" in seen["head"], seen


def test_programs_and_the_keyboard_reach_the_step_table_and_the_cards(browser, tmp_path):
    """window("sort", table="steps-tvf"), the `tile` keys of docs/api.md and window.tiles on the new page; a step row
    picked with Enter, said picked, focus kept on it; a heading focused after its sort; the note's heading no button."""
    js = r"""(function () {
      var out = {};
      out.sorted = QA.command('sort', { table: 'steps-tvf', column: 'Lthdn', descending: true });
      QA.renderNow && QA.renderNow();
      out.look = QA.looks();
      out.tileOff = QA.command('tile', { tile: 'gainspread', shown: false });
      QA.renderNow && QA.renderNow();
      out.off = QA.looks().tilesOff;
      out.tiles = QA.looks().tiles;
      QA.command('tiles-all', {});
      var note = Array.prototype.filter.call(document.querySelectorAll('#tiles .dt.steps thead th'), function (h) { return h.textContent.trim() === 'Note'; })[0];
      out.noteButton = !!(note && note.querySelector('button'));
      var row = document.querySelector('#tiles .dt.steps tr[data-act=step-pick][data-i="3"]');
      row.focus();
      row.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      out.picked = QA.S.ui.stepPick && QA.S.ui.stepPick.i;
      var again = document.querySelector('#tiles .dt.steps tr[data-act=step-pick][data-i="3"]');
      out.current = again && again.getAttribute('aria-current');
      out.focusRow = document.activeElement && document.activeElement.getAttribute('data-i');
      var b = document.querySelector('#tiles [data-act=steps-sort][data-col="0"]');
      b.click();
      return out;
    })()"""
    head = "(function () { return document.activeElement && document.activeElement.getAttribute('data-col'); })()"
    steps = [{"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": js}, {"wait": 400}, {"eval": head}]
    res = _measured(browser, tmp_path, "aw_tvf", (1440, 900), steps)
    got = [x for x in res if isinstance(x, dict)][-1]
    got["focusHead"] = res[-1]
    assert got["sorted"] is True and got["look"]["sort"]["steps-tvf"]["descending"] is True, got["look"].get("sort")
    assert got["tileOff"] is True and {"gainMin", "gainMax"} <= set(got["off"]), got["off"]
    assert "worstThdn" in got["tiles"], got["tiles"]
    assert got["noteButton"] is False
    assert got["picked"] == 3 and got["current"] == "true" and got["focusRow"] == "3", got
    assert got["focusHead"] == "0", got


def test_a_redraw_builds_no_step_table_it_does_not_show(browser, tmp_path):
    """A running sweep redraws at every point: the cards' Detail links no longer build (and throw away) the whole step
    table, nor the table under the graph; the step table is built only while it is open."""
    count = ("(function () { QA.present.built.steps = 0; for (var k = 0; k < 5; k++) { QA.render(); QA.renderNow && QA.renderNow(); }"
             " return QA.present.built.steps; })()")
    steps = [{"eval": count}, {"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": count}]
    got = [x for x in _measured(browser, tmp_path, "aw_tvf", (1440, 900), steps) if isinstance(x, (int, float)) and not isinstance(x, bool)]
    assert got[0] == 0 and 1 <= got[-1] <= 5, got
