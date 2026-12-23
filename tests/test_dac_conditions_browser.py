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
    assert by["72"]["c"] == 22.2 and by["72"]["unit"] == "C" and by["72"]["line"] == "72 °F entered · 22.2 °C saved" and by["72"]["shown"] == "22.2", by["72"]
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


# -- fix 2 (closing read of 8ca809d9): the entry machinery ------------------------------------------------------------

@need_browser
def test_a_condition_refused_then_cancelled_never_holds_a_later_sheet(browser, tmp_path):
    js = """
      await open();
      var b = box('warmupMin'); type(b, 'abc'); b.blur(); await wait(300);
      var refused = !!QA.S.ui.fieldErr['dac.warmupMin'];
      document.querySelector('#sheet [data-act="hookup-cancel"]').click(); await wait(300);
      var cleared = !QA.S.ui.fieldErr['dac.warmupMin'];
      // (a sheet with no condition boxes: a sequence's, with the hookup held)
      var hk = QA.S.server.hookup;
      QA.S.server.hookup = await QA.post('/api/v1/hookup/confirm', { checks: hk.checks.map(function () { return true; }), key: hk.key, by: 'the test' });
      QA.S.ui.sheet = { action: 'check', meas: 'thd', checks: [], why: false, key: QA.S.server.hookup.key, before: 'Set the DAC to 0 dB.', beforeOk: true, hookupHeld: true };
      QA.render(); await wait(150);
      var go = null; var realPost = QA.post; QA.post = function (u, b) { go = u; return new Promise(function () {}); };
      document.querySelector('#sheet [data-act="hookup-confirm"]').click(); await wait(400);
      QA.post = realPost;
      return { refused: refused, cleared: cleared, closed: !QA.S.ui.sheet };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got == {"refused": True, "cleared": True, "closed": True}, got


@need_browser
def test_confirm_takes_no_input_while_it_waits_and_checks_again_after(browser, tmp_path):
    js = """
      var realPatch = QA.patch;
      QA.patch = function (u, b) { return wait(700).then(function () { return realPatch(u, b); }); };
      await open();
      type(box('warmupMin'), '12');
      document.querySelector('#sheet [data-act="hookup-confirm"]').click(); await wait(100);
      var tick = document.querySelector('#sheet [data-act="hookup-check"]');
      var during = { disabled: !!(tick && tick.disabled), inert: !!document.querySelector('#sheet [inert] .conds'),
                     confirm: document.querySelector('#sheet [data-act="hookup-confirm"]').disabled };
      QA.S.ui.sheet.checks[0] = false;                     // (a tick withdrawn while it waits, by whatever way)
      await wait(1200);
      QA.patch = realPatch;
      return { during: during, confirmed: !!QA.S.server.hookup.confirmed, sheet: !!QA.S.ui.sheet, warm: QA.S.server.settings.dac.warmupMin };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got == {"during": {"disabled": True, "inert": True, "confirm": True}, "confirmed": False, "sheet": True, "warm": 12}, got


@need_browser
def test_only_the_latest_edit_of_a_field_decides_its_error(browser, tmp_path):
    js = """
      var realPatch = QA.patch;
      await open();
      QA.patch = function (u, b) { return wait(600).then(function () { return realPatch(u, b); }); };
      var b = box('warmupMin'); type(b, '12'); b.blur(); await wait(50);
      b = box('warmupMin'); type(b, 'abc'); b.blur(); await wait(1000);      // (the earlier write's success comes after)
      var newer = { err: !!QA.S.ui.fieldErr['dac.warmupMin'], shown: box('warmupMin').value };
      QA.patch = realPatch;
      var s = box('supply'); type(s, 'x'.repeat(600)); s.blur(); await wait(600);
      var supplyRefused = !!QA.S.ui.fieldErr['dac.supply'];
      QA.patch = function (u, bd) { return (bd.dac && 'warmupMin' in bd.dac ? wait(500) : Promise.resolve()).then(function () { return realPatch(u, bd); }); };
      s = box('supply'); type(s, 'Mains, 230 V'); s.blur(); await wait(50);
      var w = box('warmupMin'); type(w, '20'); w.blur(); await wait(900);
      QA.patch = realPatch;
      // (a refused choice of DUT de-emphasis: its reason beside its box)
      QA.S.ui.fieldErr['dac.emphasis'] = { text: 'Not one of its choices. Not changed.', typed: 'x' }; QA.render(); await wait(100);
      var em = document.querySelector('#sheet .conds [data-set="dac.emphasis"]');
      var row = em && em.closest('.row');
      return { newer: newer, supplyRefused: supplyRefused, supplyNow: !QA.S.ui.fieldErr['dac.supply'], supply: QA.S.server.settings.dac.supply,
               emphasisBeside: !!(row && /Not one of its choices/.test(row.textContent)) };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got["newer"] == {"err": True, "shown": "abc"}, got
    assert got["supplyRefused"] and got["supplyNow"] and got["supply"] == "Mains, 230 V", got
    assert got["emphasisBeside"], got


@need_browser
def test_a_dismissed_sheet_reopens_with_the_stored_values(browser, tmp_path):
    js = """
      await open();
      type(box('warmupMin'), '33');
      var cancel = document.querySelector('#sheet [data-act="hookup-cancel"]');
      cancel.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); box('warmupMin').blur(); cancel.click(); await wait(400);
      await open();
      var afterCancel = box('warmupMin').value;
      var b = box('warmupMin'); type(b, '0'); b.blur(); await wait(600);
      return { afterCancel: afterCancel, zero: box('warmupMin').value, stored: QA.S.server.settings.dac.warmupMin };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got == {"afterCancel": "", "zero": "", "stored": 0}, got


@need_browser
def test_fahrenheit_stays_until_the_app_takes_it_and_its_line_goes_with_any_other_change(browser, tmp_path):
    js = """
      var realPatch = QA.patch;
      await open();
      document.querySelector('#sheet .conds [data-act="temp-unit"][data-u="F"]').click(); await wait(150);
      QA.patch = function (u, b) { var e = new Error('dac.temperatureC: the app refused it'); return Promise.reject(e); };
      var t = box('temperatureC'); t.value = '72'; t.dispatchEvent(new Event('change', { bubbles: true })); await wait(500);
      var e = QA.S.ui.fieldErr['dac.temperatureC'];
      var refused = { unit: QA.tempUnit(), shown: box('temperatureC').value, err: e ? e.text : '', f: !!box('temperatureC').dataset.fahrenheit };
      QA.patch = realPatch; delete QA.S.ui.fieldErr['dac.temperatureC']; QA.render(); await wait(100);
      t = box('temperatureC'); t.value = '72'; t.dispatchEvent(new Event('change', { bubbles: true })); await wait(700);
      var taken = { unit: QA.tempUnit(), shown: box('temperatureC').value, line: QA.S.ui.tempSaid || '' };
      await QA.set('dac', 'temperatureC', 25); await wait(300);
      return { refused: refused, taken: taken, after: QA.S.ui.tempSaid || '', page: /°F entered/.test(document.getElementById('sheet').textContent) };"""
    got, ctl = _run(browser, tmp_path, js)
    assert got["refused"]["unit"] == "F" and got["refused"]["shown"] == "72" and got["refused"]["f"] and "refused" in got["refused"]["err"], got
    assert got["taken"] == {"unit": "C", "shown": "22.2", "line": "72 °F entered · 22.2 °C saved"}, got
    assert got["after"] == "" and got["page"] is False, got


@need_browser
def test_a_custom_sweep_list_typed_as_the_hint_says_is_taken(browser, tmp_path):
    """(fix 2, item 12; older than 0.39.0) "20, 100, 1k" in Frequencies: a text setting, sent as typed, never refused by
    the number parser; a single number too stays text."""
    ctl, srv = _serve(tmp_path)
    ctl.patch_settings({"tvf": {"pts": "Custom"}})
    ctl.set_view({"page": "tvf"})
    try:
        js = OPEN + """
          var b = document.querySelector('#panels [data-set="tvf.list"]');
          type(b, '20, 100, 1k'); b.blur(); await wait(700);
          var one = { list: QA.S.server.settings.tvf.list, err: !!QA.S.ui.fieldErr['tvf.list'] };
          b = document.querySelector('#panels [data-set="tvf.list"]'); type(b, '1000'); b.blur(); await wait(700);
          return { one: one, two: QA.S.server.settings.tvf.list, err: !!QA.S.ui.fieldErr['tvf.list'] };"""
        out = browser.run(srv.url + "/", 1280, 900, READY.replace("'thd'", "'tvf'"), [{"eval": "(async function () {" + js + "})()"}])
    finally:
        ctl.shutdown()
        srv.stop()
    assert out[0] == {"one": {"list": "20, 100, 1k", "err": False}, "two": "1000", "err": False}, out[0]


@need_browser
def test_a_dac_page_before_its_dac_check_invites_no_run_and_its_ways_lead_where_each_condition_is_set(browser, tmp_path):
    """(fix 2, items 16 and 20) Before the DAC check at this format: the empty graph says the DAC check comes first, with
    the way to the DAC page, and no card or graph says Press Run; Next run's ways lead to the Test conditions panel and,
    for DUT de-emphasis, to DUT specifications; the sheet's part says which four these are and why."""
    js = """
      var empty = document.getElementById('plotEmpty'), tiles = document.getElementById('tiles').textContent;
      var nr = document.querySelector('.next-run');
      var ways = Array.prototype.map.call(nr.querySelectorAll('[data-act="open-conditions"]'), function (b) { return [b.textContent, b.dataset.panel, b.dataset.focus || '']; });
      var spec = nr.querySelector('[data-act="open-conditions"][data-panel="dac_full_scale"]');
      spec.click(); await wait(900);
      var focused = (document.activeElement && document.activeElement.dataset && document.activeElement.dataset.set) || '';
      return { empty: empty.textContent, emptyWay: !!empty.querySelector('[data-act="nav"][data-page="dac"]'), pressRun: /Press Run|Run to measure/.test(empty.textContent + tiles),
               ways: ways, page: QA.page(), focused: focused };"""
    got, ctl = _run(browser, tmp_path, js)
    assert isinstance(got, dict) and "focused" in got, got
    assert got["empty"].startswith("No run yet: the DAC check comes first."), got
    assert got["emptyWay"] and not got["pressRun"], got
    assert got["ways"] == [["Test conditions", "dac_power", ""], ["DUT specifications", "dac_full_scale", "dac.emphasis"]], got
    assert got["page"] == "dac" and got["focused"] == "dac.emphasis", got
    sheet_js = "await open(); return document.querySelector('#sheet .conds').textContent;"
    part, ctl = _run(browser, tmp_path / "s", sheet_js)
    assert ("Optional. Each is saved as you enter it and recorded with the results. One left empty adds a note to the results that they "
            "depart from AES17 there. These four are also on the DAC page (de-emphasis under DUT specifications).") in part, part
