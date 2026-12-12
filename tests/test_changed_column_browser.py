"""The settings column's changes measured where they are drawn, in a rendering browser (tests/browser.py), at 1280 by
800 and 1440 by 900 in each of the three layouts: Level & distortion on the simulated analyzer with five settings
changed since this run (two in folded panels, one set on another page). The count line is the first thing in the
column and wraps, if at all, only before "since"; the line under it says where the five are; each changed setting's
two values are one line; no changed row's words run past its box or over its control (QA.unreadable); the column does
not scroll sideways; an Undo is reached by the keyboard and Enter on it puts back that setting alone; Undo all puts
back the rest."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
FIVE = {"thd": {"freq": 2000.0, "range": 18, "win": "Flat top", "weight": "A"}, "analyzer": {"rate": 96000}}


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    tmp = tmp_path_factory.mktemp("served")
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.new_project("Column", {"dut": "device", "device": "A line stage"})
    ctl.connect()
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    ctl.set_view({"page": "thd"})
    yield ctl, srv
    ctl.shutdown()
    srv.stop()


READY = "!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && QA.page() === 'thd' && document.querySelector('#panels .chg-box'))"
SET = ("(function () { QA.S.ui.arr = %r; QA.S.ui.folded = { 'thd:Analysis': true, 'thd:Band & weighting': true }; QA.saveUi && QA.saveUi();"
       " QA.render(); return true; })()")
MEASURE = r"""
(function () {
  var P = document.getElementById('panels'), box = P.querySelector('.chg-box'), line = box && box.querySelector('.chg-line');
  var lh = line ? parseFloat(getComputedStyle(line).lineHeight) || 18 : 18;
  var over = [];
  P.querySelectorAll('.row.chg').forEach(function (r) {
    var w = r.querySelector('.was'), c = r.querySelector('select, .field, .segs, textarea'), R = r.getBoundingClientRect();
    if (w && c && w.getBoundingClientRect().top < c.getBoundingClientRect().bottom - 1) over.push('over its control: ' + r.textContent.slice(0, 40));
    r.querySelectorAll('*').forEach(function (e) { var b = e.getBoundingClientRect(); if (b.width && (b.right > R.right + 1 || b.left < R.left - 1)) over.push('out of its row: ' + e.textContent.slice(0, 40)); });
  });
  var undos = Array.prototype.map.call(P.querySelectorAll('.was-undo, .chg-all'), function (b) { return { tag: b.tagName, tab: b.tabIndex, tip: b.getAttribute('data-tip') || '' }; });
  // (first of the column's blocks with words, or straight under the next run's path where the column has it)
  // (with the settings above the two may share a box of the strip: its own two counted in its place)
  var said = Array.prototype.reduce.call(P.children, function (a, k) { return a.concat(k.classList.contains('col-pair') ? Array.prototype.slice.call(k.children) : [k]); }, []).filter(function (k) { return k.textContent.trim(); });
  return { first: said[0] === box || (!!said[0] && said[0].classList.contains('next-run') && said[1] === box),
           lines: line ? Math.round(line.getBoundingClientRect().height / lh) : 0, count: box ? box.querySelector('.chg-n').textContent : '',
           sideways: QA.S.ui.arr === 'C' ? box.scrollWidth > box.clientWidth + 1 : P.scrollWidth > P.clientWidth + 1,
           over: over, bad: QA.unreadable(), undos: undos, rows: P.querySelectorAll('.row.chg[data-chg]').length,
           folds: Array.prototype.map.call(P.querySelectorAll('.fold-count'), function (x) { return x.textContent; }),
           own: P.querySelectorAll('[data-chg-top]').length, say: (box.querySelector('.chg-say') || {}).textContent || '',
           sinceLines: (function (e) { return e ? Math.round(e.getBoundingClientRect().height / lh) : 0; })(box.querySelector('.chg-n .nw')),
           wasLines: Array.prototype.map.call(P.querySelectorAll('.was-text'), function (e) { var l = parseFloat(getComputedStyle(e).lineHeight) || 16; return Math.round(e.getBoundingClientRect().height / l); }) };
})()
"""


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("arr", ["A", "B", "C", "D"])
def test_the_line_and_the_changed_rows_are_read_whole_in_every_layout(browser, served, size, arr):
    ctl, srv = served
    ctl.patch_settings(FIVE)
    try:
        out = browser.run(srv.url + "/", size[0], size[1], READY, [{"eval": SET % arr}, {"wait": 500}, {"eval": MEASURE}])
    finally:
        ctl.revert("thd", "all")
    got = out[-1]
    # (the count line may wrap before "since", never inside a word or the phrase; the line under it says where they are)
    assert got["first"] and got["lines"] <= 2 and got["sinceLines"] == 1, (arr, size, got["lines"], got["sinceLines"])
    assert got["count"] == "5 settings changed since this run", got["count"]
    assert got["say"] == "4 on their rows (2 folded) · 1 on another page:", got["say"]          # (shorter words, 0.17.1)
    assert len(got["wasLines"]) == 3                                  # (the two open rows and the one in the card: read)
    assert got["wasLines"] == [1] * len(got["wasLines"]), (arr, size, got["wasLines"])
    assert got["rows"] == 2 and got["folds"] == ["1 applied", "1 applied"] and got["own"] == 1, got
    assert not got["sideways"] and got["over"] == [] and got["bad"] == [], (arr, size, got["over"][:3], got["bad"][:3])
    assert len(got["undos"]) == 4                                     # two rows, the one of its own, Undo all
    for u in got["undos"]:
        assert u["tag"] == "BUTTON" and u["tab"] >= 0 and 0 < len(u["tip"].split()) <= 12, u


# the keyboard on the count (its button: the one place a test puts it by hand), then Enter: the count's button takes the
# keyboard to the first changed row's Undo; Enter there puts back that setting alone
KEYS = r"""
(function () {
  var b = document.querySelector('#panels .chg-go'); if (!b) return 'no count button';
  b.focus(); return document.activeElement === b;
})()
"""
WHERE = r"""
(function () { var a = document.activeElement; return a && a.classList.contains('was-undo') ? a.getAttribute('data-k') : (a ? a.className + '|' + a.textContent : null); })()
"""
AFTER = "(function () { var s = QA.S.server.changes.thd; return { n: s.run.length + s.applied.length, freq: QA.settings().thd.freq, count: (document.querySelector('#panels .chg-n') || {}).textContent || '' }; })()"

NONE = "(function () { var s = QA.S.server.changes.thd; return s.run.length + s.applied.length === 0 && !document.querySelector('#panels .chg-box'); })()"


def test_an_undo_is_reached_and_pressed_by_the_keyboard_and_undo_all_puts_back_the_rest(browser, served):
    ctl, srv = served
    ctl.patch_settings(FIVE)
    try:
        out = browser.run(srv.url + "/", 1440, 900, READY,
                          [{"eval": SET % "A"}, {"wait": 400}, {"eval": KEYS}, {"key": "Enter", "text": "\r", "vk": 13}, {"wait": 300}, {"eval": WHERE},
                           {"key": "Enter", "text": "\r", "vk": 13}, {"wait": 1500}, {"eval": AFTER},
                           {"eval": "(function () { document.querySelector('#panels [data-act=revert-all]').click(); return true; })()"}, {"wait": 1500},
                           {"eval": NONE}])
    finally:
        ctl.revert("thd", "all")
    assert out[1] is True and out[2] == "freq", out[:3]               # (each eval's answer, in order)
    assert out[3] == {"n": 4, "freq": 1000.0, "count": "4 settings changed since this run"}, out[3]
    assert out[5] is True and ctl.all_changes()["thd"]["run"] == [] and ctl.all_changes()["thd"]["applied"] == []


# the keyboard put in Frequency's field and a digit typed there (the keys as a person presses them); then another
# setting changed while the field keeps the keyboard and what was typed
FOCUS = r"""(function () { var f = document.querySelector('#panels input[data-set="thd.freq"]'); f.focus(); f.setSelectionRange(f.value.length, f.value.length); return document.activeElement === f; })()"""
TYPING = r"""
(async function () {
  var f = document.querySelector('#panels input[data-set="thd.freq"]');
  await QA.set('thd', 'avg', 4);                     // another setting changed while the keyboard stays in a field
  await new Promise(function (r) { setTimeout(r, 800); });
  return { still: document.activeElement === f, typed: f.value, count: document.querySelector('#panels .chg-n').textContent,
           avg: (document.querySelector('#panels [data-key="thd:Analysis"] .fold-count') || {}).textContent || '' };     // (folded: its head counts it)
})()
"""
# a change made and put back while the field keeps the keyboard leaves no mark, then or after the keyboard leaves
BACK = r"""
(async function () {
  var f = document.querySelector('#panels input[data-set="thd.freq"]'); f.focus();
  var mark = function () { return !!document.querySelector('#panels .row.chg[data-chg="thd.range"]'); };
  await QA.set('thd', 'range', 12); await new Promise(function (r) { setTimeout(r, 600); });
  var on = mark();
  await QA.set('thd', 'range', 6); await new Promise(function (r) { setTimeout(r, 600); });
  var still = mark();
  f.blur(); QA.render(); await new Promise(function (r) { setTimeout(r, 600); });
  return { on: on, focused: still, after: mark(), card: !!document.querySelector('#panels .chg-box') };
})()
"""
FIELD = r"""
(async function () {
  var f = document.querySelector('#panels input[data-set="thd.freq"]');
  await QA.set('thd', 'freq', 999999);               // refused: its text stays, marked, with the reason
  QA.render(); await new Promise(function (r) { setTimeout(r, 300); });
  var bad = !!QA.S.ui.fieldErr['thd.freq'];
  document.activeElement && document.activeElement.blur && document.activeElement.blur();
  document.querySelector('#panels .row.chg[data-chg="thd.freq"] .was-undo').click();
  await new Promise(function (r) { setTimeout(r, 1500); });
  var g = document.querySelector('#panels input[data-set="thd.freq"]');
  return { bad: bad, after: !!QA.S.ui.fieldErr['thd.freq'], shown: g ? g.value : null, red: g ? g.closest('.field').classList.contains('bad') : null };
})()
"""


def test_the_column_follows_a_change_made_while_a_field_is_typed_in_and_an_undo_clears_a_refused_field(browser, served):
    ctl, srv = served
    ctl.patch_settings(FIVE)
    try:
        out = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": SET % "A"}, {"wait": 400}, {"eval": FOCUS}, {"key": "5", "text": "5"},
                                                             {"eval": TYPING}, {"eval": FIELD}])
    finally:
        ctl.revert("thd", "all")
        ctl.patch_settings({"thd": {"avg": 1}})
    assert out[1] is True
    assert out[2] == {"still": True, "typed": "20005", "count": "6 settings changed since this run", "avg": "2 changed"}, out[2]
    assert out[3] == {"bad": True, "after": False, "shown": "1000", "red": False}, out[3]


def test_a_change_put_back_while_a_field_keeps_the_keyboard_leaves_no_mark(browser, served):
    ctl, srv = served
    try:
        out = browser.run(srv.url + "/", 1440, 900, r"""!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && QA.page() === 'thd' && document.querySelector('#panels input[data-set="thd.freq"]'))""",
                          [{"eval": BACK}])
    finally:
        ctl.revert("thd", "all")
    assert out[0] == {"on": True, "focused": False, "after": False, "card": False}, out[0]


# the next run's path while a field keeps the keyboard and what was typed: another setting it reads changed meanwhile
# (the input range), then the column drawn without the box and with it again (as a page with no next run to say, and
# back): the box follows each time, first in the column, and the field keeps the keyboard and its text
PATH_TYPING = r"""
(async function () {
  var P = document.getElementById('panels'), f = document.querySelector('#panels input[data-set="thd.freq"]');
  var text = function () { var b = P.querySelector('.next-run'); return b ? b.textContent : null; };
  var first = function () { var k = Array.prototype.filter.call(P.children, function (x) { return x.textContent.trim(); }); return !!k[0] && k[0].classList.contains('next-run'); };
  var was = text();
  await QA.set('thd', 'range', 12); await new Promise(function (r) { setTimeout(r, 800); });
  var changed = text();
  var html = QA.panels('thd'), without = html.replace(/^<div class="next-run"[\s\S]*?<\/ol><\/div>/, '');
  QA.setHTML(P, without); var gone = text();
  QA.setHTML(P, html); var back = text();
  return { kept: document.activeElement === f, typed: f.value, was: /\+6 dBV range/.test(was || ''), changed: /\+12 dBV range/.test(changed || ''),
           gone: gone === null, back: /\+12 dBV range/.test(back || ''), first: first() };
})()
"""


def test_the_next_run_s_path_follows_while_a_field_keeps_the_keyboard(browser, served):
    ctl, srv = served
    try:
        out = browser.run(srv.url + "/", 1440, 900, READY.replace(" && document.querySelector('#panels .chg-box')", ""),
                          [{"eval": SET % "A"}, {"wait": 400}, {"eval": FOCUS}, {"key": "5", "text": "5"}, {"eval": PATH_TYPING}])
    finally:
        ctl.revert("thd", "all")
    assert out[1] is True
    assert out[2]["kept"] and out[2]["typed"].endswith("5"), out[2]
    assert out[2]["was"] and out[2]["changed"] and out[2]["gone"] and out[2]["back"] and out[2]["first"], out[2]
