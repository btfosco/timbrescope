"""Level & distortion measured where it is drawn, in a rendering browser (tests/browser.py), for each of the six runs
of tests/test_present_ux.py at 1280 by 800 and 1440 by 900: nothing runs past the box that holds it (QA.unreadable:
a table or a run of text past its column, its checks' box, its card or the window, a column that scrolls sideways; a
box that scrolls only where marked, reachable from the keyboard and showing that more is hidden); a notice two lines at
most; the run's line, its notices and the first row of cards on the first screen; no sentence twice on a screen;
"cannot tell" nowhere; what failed before everything else in the order the page gives it."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import READY, Browser, need_browser, serve_run  # noqa: E402
from test_present_ux import UX, ux  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))

# what a person can see: every run of text drawn on the screen in #titlebar and #workMain (the cards, notices, checks,
# graph's head), each a sentence of the page; and the facts the tests measure
MEASURE = r"""
(function () {
  var main = document.getElementById('main'), vh = window.innerHeight;
  var seen = function (el) { var r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < vh; };
  var texts = [];
  document.querySelectorAll('#titlebar, #tiles').forEach(function (root) {
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) { var t = n.textContent.replace(/\s+/g, ' ').trim(); if (t && n.parentElement && seen(n.parentElement)) texts.push(t); }
  });
  var lines = function (el) { var cs = getComputedStyle(el), lh = parseFloat(cs.lineHeight) || 18; return Math.round(el.getBoundingClientRect().height / lh); };
  var notices = Array.prototype.map.call(document.querySelectorAll('#tiles .notice .ntext'), function (x) { return { text: x.textContent, lines: lines(x) }; });
  var top = function (sel) { var e = document.querySelector(sel); return e ? Math.round(e.getBoundingClientRect().bottom) : null; };
  var firstCards = Array.prototype.slice.call(document.querySelectorAll('#tiles .pc'));
  var row = firstCards.length ? firstCards.filter(function (c) { return Math.abs(c.getBoundingClientRect().top - firstCards[0].getBoundingClientRect().top) < 2; }) : [];
  var failedOrder = ['#titlebar .rf', '#tiles .notice', '#tiles .ck-run tbody > tr[data-row]', '#tiles .ck-tone tbody > tr'].map(function (sel) {
    return Array.prototype.map.call(document.querySelectorAll(sel), function (e) { return /\b(bad|ck-failed)\b/.test(e.className) ? 'bad' : 'other'; }); });
  // the first column of every table of the checks, in lines: never more than two
  var textLines = function (el) { var r = document.createRange(); r.selectNodeContents(el); var rs = Array.prototype.slice.call(r.getClientRects());
    var tops = rs.map(function (q) { return Math.round(q.top); }).filter(function (t, i, a) { return a.indexOf(t) === i; }); return tops.length; };
  // (a check's name, measured without the (i) beside it: changed on purpose, each row now carries its own)
  var heads = Array.prototype.map.call(document.querySelectorAll('#tiles .checks th[scope=row]'), function (x) {
    var w = document.createTreeWalker(x, NodeFilter.SHOW_TEXT), n, tops = [];
    while ((n = w.nextNode())) { if (n.parentElement.closest('.info')) continue; var r = document.createRange(); r.selectNodeContents(n);
      Array.prototype.forEach.call(r.getClientRects(), function (q) { var t = Math.round(q.top); if (tops.every(function (u) { return Math.abs(u - t) > 3; })) tops.push(t); }); }
    return { text: x.textContent, lines: tops.length, infoApart: (function () { var i = x.querySelector('.info'), nw = x.querySelector('.nw'); return !!(i && nw && !nw.contains(i)); })() }; });
  return { texts: texts, notices: notices, heads: heads, bad: QA.unreadable(), flagsBottom: top('#titlebar .run-flags') || top('#titlebar .sub'),
           noticesBottom: top('#tiles .notices'), cardsRowBottom: row.length ? Math.round(Math.max.apply(null, row.map(function (c) { return c.getBoundingClientRect().bottom; }))) : null,
           graphTop: (function () { var g = document.getElementById('graph'); return g ? Math.round(g.getBoundingClientRect().top) : null; })(),
           failedOrder: failedOrder, vh: vh, page: document.body.innerText };
})()
"""
OPEN_CHECKS = "(function () { var b = document.querySelector('[data-act=present-checks]'); if (b && b.getAttribute('aria-expanded') !== 'true') b.click(); return true; })()"


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


def _measured(browser, tmp_path, name, size, steps):
    ctl, srv = serve_run(tmp_path, ux(name))
    try:
        return browser.run(srv.url + "/", size[0], size[1], READY, steps)
    finally:
        ctl.shutdown()
        srv.stop()


def _repeats(texts):
    seen, twice = set(), []
    for t in texts:
        if len(t) > 40:
            if t in seen:
                twice.append(t)
            seen.add(t)
    return twice


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", UX)
def test_the_page_as_opened_and_with_its_checks_open_is_read_without_scrolling_sideways_or_saying_anything_twice(browser, tmp_path, name, size):
    out = _measured(browser, tmp_path, name, size, [{"eval": MEASURE}, {"eval": OPEN_CHECKS}, {"wait": 300}, {"eval": MEASURE}])
    opened, checks = out[0], out[2]
    for got, how in ((opened, "as opened"), (checks, "checks open")):
        assert got["bad"] == [], (name, size, how, got["bad"][:5])
        assert not _repeats(got["texts"]), (name, size, how, _repeats(got["texts"])[:3])
        assert "cannot tell" not in got["page"].lower(), (name, how)
        # every failed item before every one that is not: the flags, the notices, the rows of the checks
        for order in got["failedOrder"]:
            assert order == sorted(order, key=lambda x: 0 if x == "bad" else 1), (name, how, got["failedOrder"])
    for h in checks["heads"]:
        assert h["lines"] <= 2 and not h["infoApart"], (name, size, h)        # (its (i) kept with its last word)
    for n in opened["notices"]:
        assert n["lines"] <= 2, (name, size, n)
    # the first screen: the run's line, its notices and the first row of cards
    vh = opened["vh"]
    assert opened["cardsRowBottom"] is not None and opened["cardsRowBottom"] <= vh, (name, size, opened["cardsRowBottom"], vh)
    assert (opened["noticesBottom"] or 0) <= vh and opened["flagsBottom"] <= vh
    print(f"{name} {size[0]}x{size[1]}: graph's top at {opened['graphTop']} px of {vh}")


UNREADABLE = r"""
(function (marked) {
  var box = document.getElementById('tiles');
  var wide = '<table class="dt"><tbody><tr>' + Array.apply(null, Array(30)).map(function (_, i) { return '<td class="n">cell number ' + i + ' of a wide row</td>'; }).join('') + '</tr></tbody></table>';
  box.insertAdjacentHTML('beforeend', '<section class="checks" id="planted">' + (marked ? '<div class="table-scroll ck-scroll" tabindex="0" id="sc">' + wide + '</div>' : wide) + '</section>');
  QA.scrollCues && QA.scrollCues();
  return QA.unreadable();
})
"""


def test_the_readability_check_finds_a_table_past_its_box_and_passes_one_in_a_box_marked_to_scroll(browser, tmp_path):
    ctl, srv = serve_run(tmp_path, ux("c"))
    try:
        url = srv.url + "/"
        QA_stop = "(function () { QA.render = function () {}; QA.renderNow = function () {}; return true; })()"   # the planted table stays
        hidden = browser.run(url, 1280, 800, READY, [{"eval": QA_stop}, {"eval": UNREADABLE + "(false)"}])[1]
        assert any("runs past its box" in x for x in hidden), hidden
        marked = browser.run(url, 1280, 800, READY, [
            {"eval": QA_stop}, {"eval": UNREADABLE + "(true)"},
            {"eval": "document.getElementById('sc').focus(); document.activeElement.id"},
            {"key": "End", "vk": 35}, {"key": "ArrowRight", "vk": 39, "times": 400}, {"wait": 200},
            {"eval": "(function () { var b = document.getElementById('sc'), cells = b.querySelectorAll('td'), last = cells[cells.length - 1];"
                     " var r = last.getBoundingClientRect(), o = b.getBoundingClientRect();"
                     " return { left: b.scrollLeft, max: b.scrollWidth - b.clientWidth, seen: r.right <= o.right + 1 && r.left >= o.left - 1 }; })()"}])
        assert [x for x in marked[1] if "planted" in x or "cell number" in x] == [], marked[1]
        assert marked[2] == "sc"
        assert marked[3]["seen"] and marked[3]["left"] >= marked[3]["max"] - 1, marked[3]   # its last cell, by keyboard
        # the same box unreachable from the keyboard or with no cue is said
        cue = browser.run(url, 1280, 800, READY, [{"eval": QA_stop}, {"eval": UNREADABLE + "(true)"},
                                                  {"eval": "(function () { var b = document.getElementById('sc'); b.removeAttribute('tabindex'); b.className = 'table-scroll ck-scroll'; return QA.offEdges(); })()"}])[2]
        assert any("keyboard" in x for x in cue) and any("more is hidden" in x for x in cue), cue
    finally:
        ctl.shutdown()
        srv.stop()


# each opener of the page used as a person uses it: what it opens is open and said so (aria-expanded), the keyboard's
# focus is back on the control once the page is drawn again, and nothing it shows runs past its box
OPENED = r"""
(function (sel) {
  var el = document.querySelector(sel);
  if (!el) return null;
  var key = Array.prototype.map.call(el.attributes, function (a) { return /^data-/.test(a.name) ? '[' + a.name + '="' + a.value + '"]' : ''; }).join('');
  el.click();
  return key;
})
"""
AFTER = r"""
(function (key) {
  var el = document.querySelector(key), a = document.activeElement;
  return { expanded: el ? el.getAttribute('aria-expanded') : null, focused: !!(el && a === el), bad: QA.unreadable(),
           cell: (document.getElementById('ckCell') || {}).textContent || '', detail: !!document.querySelector('#tiles .detail'),
           ev: !!document.querySelector('#tiles .ck-ev') };
})
"""


@pytest.mark.parametrize("name", ("a", "d"))
def test_every_opener_opens_says_so_keeps_the_focus_and_what_it_shows_fits(browser, tmp_path, name):
    seq = [("notice", "[data-act=present-notice]"), ("notice again", "[data-act=present-notice]"), ("row", ".ck-row-btn"),
           ("cell", ".cellbtn"), ("detail", ".pc-detail"), ("every", "[data-act=present-detail][data-fig='*']")]
    steps = [{"eval": OPEN_CHECKS}, {"wait": 300}]
    for _, sel in seq:
        steps += [{"eval": "window.__k = " + OPENED + f"({json.dumps(sel)})"}, {"wait": 300},
                  {"eval": "window.__k ? " + AFTER + "(window.__k) : null"}]
    out = _measured(browser, tmp_path, name, (1280, 800), steps)
    for i, (what, _) in enumerate(seq):
        f = out[2 + 2 * i]                       # (an eval's answer each; a wait answers nothing)
        if f is None:
            assert what in ("cell", "every"), (name, what, "no such control")
            continue
        assert f["bad"] == [], (name, what, f["bad"][:5])
        assert f["focused"], (name, what, "the focus was lost")
        if what in ("row", "notice", "cell"):
            assert f["expanded"] == "true", (name, what, f)
        if what == "notice again":
            assert f["expanded"] == "false", (name, what, f)
        if what == "cell":
            assert f["cell"].strip(), (name, f)
        if what in ("detail", "every"):
            assert f["detail"], (name, what, f)


# a table planted in the page: its figure column right-aligned under a header set to the left (a failing control), and
# the same table drawn by the page's own rule, its header taking its column's alignment (a passing one)
MISALIGNED = r"""
(function (wrong) {
  var rows = ['−17.4 dB', '+6.0 dB', '0.0 dB'].map(function (v, i) { return '<tr><td class="what">H' + (i + 2) + '</td><td class="n">' + v + '</td></tr>'; }).join('');
  document.getElementById('tiles').insertAdjacentHTML('beforeend', '<section class="checks" id="planted"><table class="dt"><thead><tr>'
    + '<th scope="col" class="what">Harmonic</th><th scope="col" class="' + (wrong ? 'what' : 'n') + '">Difference vs noise</th></tr></thead><tbody>' + rows + '</tbody></table></section>');
  return QA.misaligned();
})
"""


def test_the_readability_check_finds_a_header_not_aligned_with_its_column_and_passes_one_that_is(browser, tmp_path):
    ctl, srv = serve_run(tmp_path, ux("c"))
    try:
        url = srv.url + "/"
        QA_stop = "(function () { QA.render = function () {}; QA.renderNow = function () {}; return true; })()"
        wrong = browser.run(url, 1280, 800, READY, [{"eval": QA_stop}, {"eval": MISALIGNED + "(true)"}, {"eval": "QA.unreadable()"}])
        assert any("Difference vs noise" in x and "not aligned" in x for x in wrong[1]), wrong[1]
        assert any("not aligned" in x for x in wrong[2])                          # QA.unreadable says it too
        right = browser.run(url, 1280, 800, READY, [{"eval": QA_stop}, {"eval": MISALIGNED + "(false)"}])
        assert right[1] == [], right[1]
    finally:
        ctl.shutdown()
        srv.stop()


# every table of the page as a person opens it: the checks, a cell's evidence, a check's evidence, a card's Detail,
# every reading; no header misaligned with its column in any of them
ALIGN_STEPS = [{"eval": OPEN_CHECKS}, {"wait": 300}, {"eval": "QA.misaligned()"},
               {"eval": "(function () { var c = Array.prototype.find.call(document.querySelectorAll('.cellbtn'), function (b) { return !/v-confirmed/.test(b.className); }); if (c) c.click(); return !!c; })()"},
               {"wait": 300}, {"eval": "QA.misaligned()"},
               {"eval": "(function () { var b = document.querySelector('.ck-row-btn'); if (b) b.click(); return !!b; })()"}, {"wait": 300},
               {"eval": "QA.misaligned()"},
               {"eval": "(function () { var b = document.querySelector('.pc-detail'); if (b) b.click(); return !!b; })()"}, {"wait": 300},
               {"eval": "QA.misaligned()"},
               {"eval": "(function () { var b = document.querySelector('[data-act=present-detail][data-fig=\"*\"]'); if (b) b.click(); return !!b; })()"},
               {"wait": 400}, {"eval": "QA.misaligned()"}]


@pytest.mark.parametrize("name", ("a", "e"))
def test_no_header_of_the_page_is_misaligned_with_its_column(browser, tmp_path, name):
    out = _measured(browser, tmp_path, name, (1440, 900), ALIGN_STEPS)
    for got in (out[1], out[3], out[5], out[7], out[9]):          # (an eval's answer each; a wait answers nothing)
        assert got == [], (name, got[:5])
    # every opener was there to open (a test that passes with them gone tests nothing)
    assert out[2] is (name == "a") and out[4] is True and out[6] is True and out[8] is True, out


# a check's hover line, reached by the keyboard as by the pointer: its name takes the focus and the line shows; its own
# (i) is beside it, and the column of evidence buttons has a header a person can see
HOVER = r"""
(function () {
  var n = document.activeElement;
  // (a page without the window's focus, as a headless one is, gets no focus event: the one the keyboard gives is sent)
  if (n && n.getAttribute('data-tip')) n.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
  var box = document.getElementById('ckTipBox'), r = box ? box.getBoundingClientRect() : null;
  var said = document.getElementById(n.getAttribute('aria-describedby'));
  var head = Array.prototype.map.call(document.querySelectorAll('#tiles .ck-run thead th'), function (h) { return { t: h.textContent, w: h.getBoundingClientRect().width, sr: !!h.querySelector('.sr') }; });
  return { name: n.textContent, focused: document.activeElement === n, tip: box ? box.textContent : '', shown: !!(r && r.width && r.height),
           said: said ? said.textContent : '', infos: document.querySelectorAll('#tiles .ck-run th[scope=row] .info, #tiles .ck-tone th[scope=row] .info').length,
           rows: document.querySelectorAll('#tiles .ck-run tbody > tr[data-row], #tiles .ck-tone tbody > tr').length,
           checksInfo: (document.querySelector('#tiles .ck-line .info') || {}).getAttribute ? document.querySelector('#tiles .ck-line .info').getAttribute('data-topic') : null,
           head: head, line: document.querySelector('#tiles .ck-counts').textContent };
})()
"""


def test_a_check_s_hover_line_is_reached_by_the_keyboard_and_each_row_has_its_own_i(browser, tmp_path):
    # the keyboard's own way to a check's name: from the Checks line's toggle, Tab
    out = _measured(browser, tmp_path, "a", (1440, 900), [{"eval": OPEN_CHECKS}, {"wait": 300},
                                                          {"eval": "document.querySelector('[data-act=present-checks]').focus(); true"},
                                                          {"key": "Tab", "vk": 9}, {"wait": 200}, {"eval": HOVER}])
    h = out[2]
    assert h["focused"] and h["shown"] and h["tip"] and h["tip"] == h["said"], h
    assert len(h["tip"].split()) <= 12
    assert h["infos"] == h["rows"], h                                       # every row its own (i)
    assert h["checksInfo"] == "run_checks", h
    ev = h["head"][-1]
    assert ev["t"] == "Evidence" and not ev["sr"] and ev["w"] > 0, h["head"]
    assert "1 failed: A dropout at 0 dBFS on the +18 dBV range" in h["line"].replace("\u00a0", " "), h["line"]      # (by its fault: 0.11.0)
    assert h["name"].startswith("Stream continuity")


# a unit drawn re-cased (a header in capitals) and a unit on a line of its own: each said, with its passing control
UNITS = r"""
(function (bad) {
  var box = document.getElementById('tiles');
  box.insertAdjacentHTML('beforeend', '<section class="checks" id="planted"><div style="text-transform: ' + (bad ? 'uppercase' : 'none') + '">L dBV</div>'
    + '<div style="width: 44px; font-size: 13px">' + (bad ? '−74.6 dBc' : '−74.6 dBc') + '</div></section>');
  return QA.unitsAsWritten();
})
"""


def test_the_readability_check_finds_a_re_cased_unit_and_a_unit_alone_on_its_line(browser, tmp_path):
    ctl, srv = serve_run(tmp_path, ux("c"))
    try:
        url = srv.url + "/"
        QA_stop = "(function () { QA.render = function () {}; QA.renderNow = function () {}; return true; })()"
        bad = browser.run(url, 1280, 800, READY, [{"eval": QA_stop}, {"eval": UNITS + "(true)"}])[1]
        assert any("re-cased" in x and "dBV" in x for x in bad), bad
        assert any("line of its own" in x for x in bad), bad
        good = browser.run(url, 1280, 800, READY, [{"eval": QA_stop}, {"eval": UNITS + "(false)"}])[1]
        assert [x for x in good if "L dBV" in x or "74.6" in x] == [], good
    finally:
        ctl.shutdown()
        srv.stop()
