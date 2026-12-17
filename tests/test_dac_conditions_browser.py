"""The hookup sheet's Test conditions and the room temperature in °F, by the window's own events in a rendering browser
(tests/browser.py) on the simulated analyzer (0.39.0): an entry is saved as its box is left; Confirm commits a box still
being edited and waits for every write before it confirms; a refused entry keeps the sheet open with its reason
beside the box and nothing confirmed; Cancel and Escape drop an edit still in its box. A °F entry is read in °F, its
limits said in °F, 32 °F refused (0 °C stands for not entered), an empty box is not entered, and after an entry the box
is °C again with one line saying what was done. Plus the warm-up's default in what a run records, and a project made
before this version keeping its 5 minutes."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402

READY = "!!(window.QA && QA.S && QA.S.server && QA.S.server.hookup && QA.S.server.settings && QA.page() === 'thd')"
OPEN = """
  var open = async function () {
    var hk = QA.S.server.hookup;
    QA.S.ui.sheet = { action: 'check', meas: 'thd', checks: hk.checks.map(function () { return true; }), why: false, key: hk.key };
    QA.render(); await new Promise(function (r) { setTimeout(r, 150); });
  };
  var box = function (k) { return document.querySelector('#sheet .conds [data-set="dac.' + k + '"]'); };
  var wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  // (typed as a person types, so that leaving the box fires its change: a value set by script would not)
  var type = function (el, text) { el.focus(); el.select(); document.execCommand('insertText', false, text); };
"""


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


def _serve(tmp):
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    ctl.new_project("Conditions", {"dut": "none"})
    ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "player": "This computer"}})
    ctl.set_view({"page": "thd"})
    return ctl, srv


def _run(browser, tmp, js):
    ctl, srv = _serve(tmp)
    try:
        out = browser.run(srv.url + "/", 1280, 900, READY, [{"eval": "(async function () {" + OPEN + js + "})()"}])
        return out[0], ctl
    finally:
        ctl.shutdown()
        srv.stop()


@need_browser
def test_confirm_waits_for_a_slow_write_and_a_refused_one_keeps_the_sheet_open(browser, tmp_path):
    js = """
      var order = [], realPatch = QA.patch, realPost = QA.post;
      QA.patch = function (u, b) { return wait(600).then(function () { return realPatch(u, b); }).then(function (r) { order.push('patch'); return r; }); };
      QA.post = function (u, b) { if (/hookup\\/confirm/.test(u)) order.push('confirm'); return realPost(u, b); };
      await open();
      var b = box('warmupMin'); type(b, '12');
      document.querySelector('#sheet [data-act="hookup-confirm"]').click();
      await wait(1800);
      var slow = { order: order.slice(), warm: QA.S.server.settings.dac.warmupMin, confirmed: !!QA.S.server.hookup.confirmed, sheet: !!QA.S.ui.sheet };
      QA.patch = realPatch;
      await QA.post('/api/v1/hookup/revoke', {}); await wait(300);
      await open();
      var c = box('supply'); type(c, 'x'.repeat(600));           // (past the 500 characters the setting takes)
      document.querySelector('#sheet [data-act="hookup-confirm"]').click();
      await wait(1200);
      var refused = { sheet: !!QA.S.ui.sheet, err: !!QA.S.ui.fieldErr['dac.supply'], confirmed: !!QA.S.server.hookup.confirmed,
        ticks: QA.S.ui.sheet ? QA.S.ui.sheet.checks.every(Boolean) : null,
        beside: !!document.querySelector('#sheet .conds [data-cond="supply"] .hint.bad') };
      QA.post = realPost;
      return { slow: slow, refused: refused };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got["slow"] == {"order": ["patch", "confirm"], "warm": 12, "confirmed": True, "sheet": False}, got
    assert got["refused"] == {"sheet": True, "err": True, "confirmed": False, "ticks": True, "beside": True}, got


@need_browser
def test_cancel_and_escape_drop_an_edit_still_in_its_box_and_an_empty_box_never_blocks(browser, tmp_path):
    js = """
      await open();
      var b = box('warmupMin'); type(b, '33');
      var cancel = document.querySelector('#sheet [data-act="hookup-cancel"]');
      cancel.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); b.blur(); cancel.click();
      await wait(600);
      var afterCancel = { warm: QA.S.server.settings.dac.warmupMin, sheet: !!QA.S.ui.sheet, confirmed: !!QA.S.server.hookup.confirmed };
      await open();
      var e = box('warmupMin'); type(e, '44');
      e.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await wait(600);
      var afterEscape = { warm: QA.S.server.settings.dac.warmupMin, sheet: !!QA.S.ui.sheet, confirmed: !!QA.S.server.hookup.confirmed };
      await open();
      document.querySelector('#sheet [data-act="hookup-confirm"]').click();
      await wait(900);
      return { cancel: afterCancel, escape: afterEscape, emptyConfirmed: !!QA.S.server.hookup.confirmed };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got["cancel"] == {"warm": 0, "sheet": False, "confirmed": False}, got
    assert got["escape"] == {"warm": 0, "sheet": False, "confirmed": False}, got
    assert got["emptyConfirmed"] is True, got


@need_browser
def test_a_temperature_typed_in_fahrenheit(browser, tmp_path):
    js = """
      await open();
      var said = [];
      var enter = async function (v) {
        var u = document.querySelector('#sheet .conds [data-act="temp-unit"][data-u="F"]'); if (u) u.click(); await wait(150);
        var t = box('temperatureC'); t.value = v; t.dispatchEvent(new Event('change', { bubbles: true })); await wait(700);
        var e = QA.S.ui.fieldErr['dac.temperatureC'], now = box('temperatureC');
        said.push({ typed: v, c: QA.S.server.settings.dac.temperatureC, unit: QA.tempUnit(), err: e ? e.text : '', shown: now ? now.value : null,
                    line: QA.S.ui.tempSaid || '' });
        delete QA.S.ui.fieldErr['dac.temperatureC']; QA.S.ui.tempUnit = 'C'; QA.render(); await wait(100);
      };
      for (var v of ['72', '32', '0', '200', '20', '72junk', '68,5', '']) await enter(v);
      return said;"""
    got, ctl = _run(browser, tmp_path, js)
    by = {x["typed"]: x for x in got}
    assert by["72"]["c"] == 22.2 and by["72"]["unit"] == "C" and by["72"]["line"] == "72 °F entered: 22.2 °C" and by["72"]["shown"] == "22.2", by["72"]
    assert by["32"]["err"].startswith("32 °F is 0 °C, which stands for not entered") and by["32"]["c"] == 22.2 and by["32"]["shown"] == "32", by["32"]
    for v in ("0", "200", "20"):
        assert by[v]["err"] == "Between 32 and 140 °F (0 to 60 °C). Not changed." and by[v]["c"] == 22.2 and by[v]["shown"] == v, by[v]
    assert by["72junk"]["err"].startswith("“72junk” isn’t a temperature in °F") and by["72junk"]["shown"] == "72junk", by["72junk"]
    assert by["68,5"]["c"] == 20.3 and by["68,5"]["err"] == "", by["68,5"]
    assert by[""]["c"] == 0 and by[""]["err"] == "", by[""]                       # (an empty box: not entered)


def test_a_run_made_with_the_default_warm_up_records_it_not_entered_and_departs():
    from app import dacanalyse as DA
    from app import settings as ST
    from dac.meas import aes17 as A17
    s = ST.defaults()
    rec = DA._conditions(s["dac"], {})
    assert rec["warmUp"] == {"statedMin": 0.0, "timed": False}
    assert A17.WARMUP_NOT_STATED in A17.condition_departures(s)


def test_a_project_made_before_this_version_keeps_its_five_minutes(tmp_path):
    from app.controller import Controller
    from app.store import Store
    src = Path(__file__).parent / "fixtures" / "projects_0260" / "amp_never"
    assert json.loads((src / "project.json").read_text(encoding="utf-8"))["settings"]["dac"]["warmupMin"] == 5.0
    w = tmp_path / "amp_never.tbproj"
    shutil.copytree(src, w)
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        ctl.open_project(str(w))
        assert ctl.settings["dac"]["warmupMin"] == 5.0
    finally:
        ctl.shutdown()
