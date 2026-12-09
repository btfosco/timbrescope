"""Every page of the window read as a bench user reads it, in a rendering browser (tests/browser.py): a DAC run (the
converter's pages) and an analogue run (the analogue's), each page of the sidebar opened in turn and every run of text,
hover line and label it holds collected (the Guide aside: it keeps the documents' references).

What is tested: no design-document section, book page or standard's clause number anywhere the window shows text (a
standard may be named)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import READY, Browser, need_browser, serve_run  # noqa: E402
from test_present_ux import ux  # noqa: E402
from window_project import serve_analogue, serve_converter  # noqa: E402

pytestmark = need_browser

# every page in the sidebar, opened in turn: its text (outside the Guide) and its hover lines and labels
COLLECT = r"""
(async function () {
  var UNTIDY = (function () {
  // what is untidy as a class: a figure parted from its unit, a unit re-cased in a heading, a heading not where its
  // column stands, Tiles… over a card, a short card stretched to its row
    return function () {
    var bad = [], main = document.getElementById('main'), w = document.createTreeWalker(main, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) {
      if (n.parentElement && (n.parentElement.closest('.nw, option, select, textarea, svg') || getComputedStyle(n.parentElement).whiteSpace === 'nowrap')) continue;       // kept whole, or not text that wraps
      // the test's own pattern (not the window's): a figure, a breaking space, a unit
      if (/(^|[^\d.,])[−+-]?\d[\d.,]* (?:[kMmµ]?(?:Hz|Ω|W|V|s)|dB[A-Za-z]*|%|°)(?![A-Za-z])/.test(n.nodeValue) && n.parentElement.closest('#steps .table-row, #tiles .tval, #tiles .tflow') && !n.parentElement.closest('.pc, .tsub')) bad.push('parted: ' + n.nodeValue.slice(0, 80));
    }
    // a degree sign apart from its figure in a tile; an ASCII hyphen for a minus sign before a figure in the readings
    document.querySelectorAll('#tiles .trow, #steps .table-row, #film .fcard').forEach(function (x) {
      if (x.closest('.pc')) return;
      var t = x.textContent;
      if (/\d °/.test(t)) bad.push('degree: ' + t.slice(0, 60));
      if (/(^|[\s(\/])-\d/.test(t)) bad.push('hyphen: ' + t.replace(/\s+/g, ' ').slice(0, 60));
    });
    document.querySelectorAll('.table-head').forEach(function (h) {
      if (/\b(DBV|DBC|DBU|DBFS|KHZ|HZ)\b/.test(h.innerText)) bad.push('re-cased: ' + h.innerText.replace(/\s+/g, ' ').slice(0, 80));
      var row = h.parentElement.querySelector('.table-row'); if (!row) return;
      Array.prototype.forEach.call(h.children, function (c, i) { var cell = row.children[i]; var al = function (e) { var a = getComputedStyle(e).textAlign; return a === 'start' ? 'left' : a === 'end' ? 'right' : a; }; if (cell && al(c) !== al(cell)) bad.push('aligned: ' + c.textContent); });
    });
    // nothing of HTML inside a drawing's text (it would leave the drawing)
    document.querySelectorAll('svg text *').forEach(function (x) { if (x.namespaceURI !== 'http://www.w3.org/2000/svg') bad.push('html in a drawing: ' + x.textContent); });
    var tc = document.querySelector('#tiles .tiles-choose');
    if (tc && tc.offsetParent) { var r = tc.getBoundingClientRect(); document.querySelectorAll('#tiles .tile, #tiles .pc').forEach(function (t) { var q = t.getBoundingClientRect(); if (r.bottom > q.top + 1 && r.top < q.bottom && r.right > q.left && r.left < q.right) bad.push('Tiles… over a card'); }); }
    document.querySelectorAll('.panels > .panel, .recipe-grid > .recipe-card').forEach(function (c) {
      var last = c.lastElementChild; if (!last) return;
      if (c.getBoundingClientRect().bottom - last.getBoundingClientRect().bottom > 48) bad.push('stretched: ' + (c.querySelector('b, .panel-title') || c).textContent.slice(0, 40));
    });
    // a panel's (i) on a line of its own, under its title
    document.querySelectorAll('.panel-head').forEach(function (h) {
      var b = h.querySelector('b'), i = h.querySelector(':scope > .info');
      if (b && i && i.offsetParent && i.getBoundingClientRect().top >= b.getBoundingClientRect().bottom - 1) bad.push('(i) alone: ' + b.textContent.slice(0, 40));
    });
    return bad;
  };
  })();
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var pages = [];
  document.querySelectorAll('#nav [data-act=nav][data-page]').forEach(function (b) { var p = b.getAttribute('data-page'); if (pages.indexOf(p) < 0) pages.push(p); });
  // every setting, tile and table column a person meets: its name, whether an (i) is beside it, its hover line
  var names = function () {
    var got = [], hov = function (el) { var t = el.getAttribute('data-tip') || el.getAttribute('title') || ''; return /^Sort by/.test(t) ? '' : t; };
    document.querySelectorAll('#panels .row > .row-label').forEach(function (l) {
      var sp = l.querySelector('span'); if (!sp || !sp.textContent.trim()) return;
      var ib = l.querySelector('.info');
      got.push({ kind: 'setting', text: sp.textContent.trim(), info: !!ib, title: hov(l) || hov(sp), tip: ib ? ib.getAttribute('data-tip') || '' : '', topic: ib ? ib.getAttribute('data-topic') : '' });
    });
    document.querySelectorAll('#tiles .tile-head').forEach(function (h) {
      if (h.closest('.pc')) return;                    // Level & distortion's cards: their own test (test_present_*)
      var sp = h.querySelector('span'); got.push({ kind: 'tile', text: sp ? sp.textContent.trim() : '', info: !!h.querySelector('.info'), title: hov(h) || (sp ? hov(sp) : '') });
    });
    document.querySelectorAll('.table-head > *').forEach(function (c) {
      if (!c.textContent.trim()) return;
      got.push({ kind: 'column', text: c.textContent.trim(), info: !!c.querySelector('.info'), title: hov(c) });
    });
    return got;
  };
  var untidy = UNTIDY;
  var out = {}, seen = {};             // a text or a label is given once, under the first page that shows it (the
  var once = function (t) { if (seen[t]) return false; seen[t] = 1; return true; };      // whole answer stays small)
  for (var k = 0; k < pages.length; k++) {
    var page = pages[k], b = document.querySelector('#nav [data-act=nav][data-page="' + page + '"]');
    b.click();
    for (var i = 0; i < 60 && QA.page() !== page; i++) await sleep(100);
    // (a page drawn from its run's presentation: its run on show fetched, never the words said while it is read)
    var cur = function () { return ((QA.S.server || {}).current || {})[page]; };
    for (var j = 0; j < 80 && cur() && !(QA.S.results[page] && QA.S.results[page].runId === cur()); j++) await sleep(100);
    await sleep(700);
    QA.renderNow();
    var texts = [], attrs = [];
    var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) {
      var el = n.parentElement;
      if (!el || el.closest('#guide, script, style, template')) continue;
      var t = n.nodeValue.replace(/\s+/g, ' ').trim();
      if (t && once(t)) texts.push(t);
    }
    document.querySelectorAll('[title], [aria-label], [data-tip]').forEach(function (x) {
      if (x.closest('#guide')) return;
      ['title', 'aria-label', 'data-tip'].forEach(function (a) { var t = x.getAttribute(a); if (t && once(t)) attrs.push(t); });
    });
    // what is shown without opening anything: a recipe card's words, a settings hint's and a log entry's characters
    var shown = function (sel) { return Array.prototype.map.call(document.querySelectorAll(sel), function (x) { return x.innerText.replace(/\s+/g, ' ').trim(); }); };
    out[page] = { texts: texts, attrs: attrs, cards: shown('.recipe-card'), hints: shown('#panels .hint:not(.warn):not(.bad)'),
                  log: shown('#pageExtra .table-row > span:last-child'), visible: document.getElementById('main').innerText, names: names(), untidy: untidy(), alone: QA.unitsAsWritten(true), overflow: QA.cellsOverflow ? QA.cellsOverflow() : ['no check'],
                  run: (function () { var r = document.querySelector('.bar [data-act=run]'), t = document.querySelector('.bar [data-act=run-mode]'); return { title: r ? r.getAttribute('title') : null, disabled: r ? r.disabled : null, modeOff: t ? t.disabled : null, mode: t ? t.getAttribute('aria-pressed') : null, buttons: Array.prototype.map.call(document.querySelectorAll('.bar button'), function (x) { return x.textContent.trim(); }) }; })() };
  }
  // fetched in slices, each by a run of its own: the driver's one line of output has a limit
  localStorage.setItem('test-words', JSON.stringify(out));
  return localStorage.getItem('test-words').length;
})()
"""
SLICE = 40000
# the converter's page ready: the DAC page drawn with its run, its summary first (it has no Level & distortion run to wait for)
READY_DAC = "!!(window.QA && QA.S && QA.S.server && QA.page && QA.page() === 'dac' && document.querySelector('#tiles .cs-summary'))"

# what the window may never show: a design document's section, a book's page, a standard's clause
REFERENCES = [
    re.compile(r"of the design\b"), re.compile(r"\[design\b"), re.compile(r"\bDunn\b"), re.compile(r"\bAMH p"),
    re.compile(r"\bpp?\.\s?\d"), re.compile(r"\bAES\d+(?:-\d{4})? (?:[A-Z]\.)?\d+\.\d"), re.compile(r"\(\d+\.\d+\.\d+\)"),
    re.compile(r"\d\.\d+['’]s third way"), re.compile(r"\(\d+\.\d+ reads "), re.compile(r"[a-z] \((?:[1-9]|1[0-2])\.\d\)"),
    re.compile(r"[a-z], (?:[1-9]|1[0-2])\.\d\)"),
]


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """{fixture: {page: {...}}} for a DAC run (a), an analogue Level & distortion run (e), a project with one run of every
    analogue measurement (x) and a converter whose DAC page shows its check (d)."""
    got = {}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        for name in ("a", "e", "x", "d"):
            tmp = tmp_path_factory.mktemp(f"serve-{name}")
            ctl, srv = serve_analogue(tmp) if name == "x" else serve_converter(tmp) if name == "d" else serve_run(tmp, ux(name))
            try:
                n = b.run(srv.url + "/", 1440, 900, READY_DAC if name == "d" else READY, [{"eval": COLLECT}])[0]
                parts = [b.run(srv.url + "/", 1440, 900, "!!localStorage.getItem('test-words')", [{"eval": f"localStorage.getItem('test-words').slice({i}, {i + SLICE})"}])[0]
                         for i in range(0, n, SLICE)]
                got[name] = json.loads("".join(parts))
            finally:
                ctl.shutdown()
                srv.stop()
    return got


def _found(pages, patterns):
    hits = []
    for name, by_page in pages.items():
        for page, got in by_page.items():
            for t in got["texts"] + got["attrs"]:
                for p in patterns:
                    if p.search(t):
                        hits.append(f"{name}/{page}: {t[:160]}")
    return sorted(set(hits))


def test_every_page_is_collected(pages):
    for name in ("a", "e"):
        assert {"thd", "session", "analyzer", "signal", "recipes"} <= set(pages[name]), sorted(pages[name])
        assert sum(len(got["texts"]) for got in pages[name].values()) > 500
    # the converter's DAC page as it shows a run: its summary of the path checks first, and its cards; the run's card in the
    # strip says its verdict line, never the stored sentence of what the path was checked for
    # (since 0.14.0 no sentence of what the path was checked for: each check is a row of the summary)
    # (read from what the page shows: its words are given once, under the first page that shows them)
    dac = pages["d"]["dac"]["visible"]
    assert "Maximum usable level" in dac and "Output level vs maker and past runs" in dac and "Path checked for" not in dac, dac[-2500:]
    # the program's own word for the tones that time a record is not shown: they are its timing tones
    pil = sorted({f"{n}/{p}: {t[:120]}" for n in ("a", "d") for p, got in pages[n].items() for t in got["texts"] if re.search(r"\bpilots?\b", t)})
    assert not pil, pil


def test_no_design_section_book_page_or_clause_number_anywhere_the_window_shows_text(pages):
    found = _found(pages, REFERENCES)
    assert not found, "\n".join(found)


def _all(pages, name, page=None):
    by = pages[name]
    return [t for p, got in by.items() if page in (None, p) for t in got["texts"] + got["attrs"]]


def test_advice_points_to_what_the_page_shows_and_says_what_is_true_where_it_stands(pages):
    # Intermodulation's warning about the mains names "SMPTE low tone": the page shows that setting
    assert "SMPTE low tone" in _all(pages, "e", "imd")
    # Run is live on Level & distortion and Noise & hum; there is no Live button, and a DAC run is never live
    for name in ("a", "e"):
        assert not [t for t in _all(pages, name) if "or Live for" in t or "Single run" in t]
    # the noise tile names the field it asks for
    assert not [t for t in _all(pages, "e") if "gain under Display for" in t]
    # a DAC run's pages give its format, never one level for signals each page sets itself; the sweep's tones come
    # from the DAC, not "the analyzer plays each tone"
    assert not [t for t in _all(pages, "a") if re.search(r"bit at [−-]?\d+(\.\d+)? dBFS$", t)]
    assert not [t for t in _all(pages, "a", "tvf") if t == "The analyzer plays each tone and measures it."]
    # the analyzer's subtitle never calls a project with a DAC or a device a loopback
    for name in ("a",):
        assert not [t for t in _all(pages, name) if "wired as a balanced stereo loopback" in t]


def test_what_is_shown_unopened_is_short_the_rest_folded_or_in_the_guide(pages):
    from app import headline as HL
    import json as _j
    topics = _j.loads((Path(__file__).resolve().parent.parent / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    # the rules of thumb are the Guide's, word for word, with an (i) where they stood
    for m, text in HL.GOOD.items():
        if text:
            body = text.split(": ", 1)[1]
            assert topics[f"scale_{m}"]["paras"] == [body[0].upper() + body[1:]], m
    body = HL.GOOD_ZOUT_INPUT.split(": ", 1)[1]
    assert topics["scale_zout_input"]["paras"] == [body[0].upper() + body[1:]]
    for name in pages:
        for page, got in pages[name].items():
            assert "For scale" not in got["visible"], (name, page)
            # a recipe card: its name, a line, its step count, its levels (two for some), what the ceiling does to a step, and Run; the rest folded
            assert all(len(c.split()) <= 170 for c in got["cards"]), (name, page, [c for c in got["cards"] if len(c.split()) > 140])
            # a settings hint: a line or two to act on, the explanation folded after it
            assert all(len(h) <= 230 for h in got["hints"]), (name, page, [h for h in got["hints"] if len(h) > 230][:3])
            # the project's log: an event in a line
            assert all(len(x) <= 200 for x in got["log"]), (name, page, [x for x in got["log"] if len(x) > 200][:3])
    assert pages["e"]["recipes"]["cards"] and pages["e"]["session"]["log"]


def test_every_setting_tile_and_column_has_a_hover_line_or_an_i(pages):
    missing, long_ = set(), set()
    for name in pages:
        for page, got in pages[name].items():
            for n in got["names"]:
                if not n["info"] and not n["title"]:
                    missing.add(f"{n['kind']}: {n['text']}")
                if n["title"] and len(n["title"].split()) > 12:
                    long_.add(f"{n['kind']}: {n['text']}: {n['title']}")
    assert not missing and not long_, "\n".join(sorted(missing) + sorted(long_))


def test_tidiness_is_kept_as_a_class_on_every_page(pages):
    bad = sorted({f"{name}/{page}: {x}" for name in pages for page, got in pages[name].items() for x in got["untidy"]})
    assert not bad, "\n".join(bad)


NOTE = "Firmware (6.4.4); Q (7.3); Frequency (Hz, 7.3); AES17 6.3.1 and 3.5:1; AMH p.109revB"


def test_a_note_with_figures_in_brackets_is_shown_and_saved_exactly_as_typed(tmp_path):
    """What a person typed is never rewritten by the window: a run's note shown on its card, opened in its box and saved
    without a change, comes back as it was."""
    js = """(async function () {
      var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
      var id = QA.runs()[0].id;
      await QA.api('PUT', '/api/v1/runs/' + id + '/note', { note: %s });
      for (var i = 0; i < 50 && (QA.runs()[0].note || '') === ''; i++) await sleep(100);
      QA.render(); await sleep(400);
      var shown = document.getElementById('film').textContent;
      document.querySelector('[data-act=note-edit][data-id="' + id + '"]').click(); await sleep(500);
      var inBox = document.getElementById('noteInput').value;
      document.querySelector('[data-act=note-save][data-id="' + id + '"]').click(); await sleep(1200);
      return { shown: shown, inBox: inBox, saved: QA.runs().find(function (r) { return r.id === id; }).note };
    })()""" % json.dumps(NOTE)
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert got["inBox"] == NOTE and got["saved"] == NOTE
    assert "Q (7.3)" in got["shown"] or "Firmware (6.4.4)" in got["shown"], got["shown"][:400]


def test_what_run_will_do_reads_the_same_way_on_every_page(pages):
    """The way Run runs is a state beside it (Until stopped, pressed or not), never a second button that runs; Run's hover
    line says what it will do now; a page that runs one way only has no toggle."""
    not_here = ("fr", "zout", "imp", "cmrr", "wave", "maxout", "gen")
    for name in pages:
        # (a converter project: every page not read there says so and offers no Run, never one of them left enabled
        # under another hover line)
        away = [pg for pg in not_here if pg in pages[name] and pages[name][pg]["run"]["title"].startswith("Not read on a DAC project.")]
        if away:
            for pg in not_here:
                if pg in pages[name]:
                    r = pages[name][pg]["run"]
                    assert r["title"].startswith("Not read on a DAC project.") and r["disabled"] is True, (name, pg, r)
        for page, got in pages[name].items():
            r = got["run"]
            assert not {"Single run", "Run repeatedly", "Once", "Repeat"} & set(r["buttons"]), (name, page, r["buttons"])
            if r["title"].startswith("Not read on a DAC project."):
                # (since 0.15.0, the four pages only the analyzer's generator plays, on a converter project: no Run, and
                # no Until stopped, each disabled with the page's own line as its hover)
                # (and since 0.16.0 three more that play from the analyzer's outputs: changed on purpose)
                assert page in ("fr", "zout", "imp", "cmrr", "wave", "maxout", "gen") and r["disabled"] is True and r["modeOff"] in (True, None), (name, page, r)
                continue
            if r["mode"] is not None:
                assert r["mode"] in ("true", "false")
                want = "Runs once" if r["mode"] == "false" else "Runs "
                assert r["title"] and r["title"].startswith(want) and (r["mode"] == "false") == r["title"].startswith("Runs once"), (name, page, r)
    assert pages["x"]["thd"]["run"]["mode"] == "true" and pages["x"]["tvf"]["run"]["mode"] == "false"
    assert pages["a"]["thd"]["run"]["mode"] is None                      # a DAC fed codes runs once only


# names the window no longer uses: a sentence that holds one says it was so called in earlier versions
RETIRED = ("Single run", "Run repeatedly", "film strip", "Film strip", "No colour", "DAC group", "Check, in the top bar",
           "Live mode watches", "Record, above a live graph", "the question is with them", "Greyed out for now",
           "Not held by this program", "Hookup withdrawn", "Withdraw<", "the jig’s series resistor", "on the jig'")


def _sentences(text):
    return re.split(r"(?<=[.;:])\s+", text)


def test_no_retired_name_is_shown_outside_a_note_of_earlier_versions(pages):
    from pathlib import Path as _P
    import json as _j
    h = _j.loads((_P(__file__).resolve().parent.parent / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    words = [p for t in h["topics"].values() for p in t.get("paras", []) + t.get("items", [])]
    words += [x for g in h["guides"].values() for f in ("what", "steps", "reading") for x in ([g.get(f)] if isinstance(g.get(f), str) else g.get(f) or [])]
    words += [e[0] for e in h["explain"]]
    words += [t for got in (p for by in pages.values() for p in by.values()) for t in got["texts"] + got["attrs"]]
    bad = sorted({s for w in words for s in _sentences(w) if any(r in s for r in RETIRED) and "earlier versions" not in s})
    assert not bad, "\n".join(bad)


def test_sentences_hold_for_the_run_and_the_route_that_show_them(pages):
    # the low tone the analyzer plays: not offered where a DAC plays test files, and never promised clear of the mains
    assert "SMPTE low tone" not in _all(pages, "a", "imd") and "SMPTE low tone" in _all(pages, "x", "imd")
    assert not [t for n in pages for t in _all(pages, n) if "clear of the mains" in t]
    # the ceiling as a recipe step meets it: a hair over plays at the ceiling, further over is kept as couldn't run
    assert [t for t in _all(pages, "x", "recipes") if "plays at the ceiling" in t]
    # the second load's rating and what to do with it, before Run, never folded
    loads = [h for h in pages["x"]["zout"]["hints"] if "first pass for you to" in h]
    assert loads and all("More" not in h and ("into it at this drive" in h or "Rate it" in h) for h in loads), loads
    # a sweep's step number is not said to be the order played (a refined level sweep sorts its steps)
    assert not [t for n in pages for t in _all(pages, n) if "in the order played" in t]


def test_the_tidiness_check_finds_each_class_and_passes_its_tidy_form(tmp_path):
    """A failing and a passing control for each class the page test reads: a figure parted from its unit, a degree sign
    apart from its figure, a hyphen for a minus sign."""
    src = COLLECT[COLLECT.index("  var UNTIDY = (function () {"):COLLECT.index("  var untidy = UNTIDY;")]
    js = "(function () {\n" + src + r"""
      var host = document.getElementById('steps'); host.classList.remove('hidden'); host.style.display = 'block';
      var put = function (html) { host.innerHTML = '<div class="table-row">' + html + '</div>'; return UNTIDY().filter(function (x) { return x.indexOf('Control') >= 0 || /−90\.1|-3\.0|44\.5/.test(x); }); };
      return { parted: put('<span>Control −90.1 dBV</span>'), kept: put('<span>Control <span class="nw">−90.1 dBV</span></span>'),
               degree: put('<span>Control 44.5 °</span>'), degreeOk: put('<span>Control 44.5°</span>'),
               hyphen: put('<span>Control -3.0</span>'), minus: put('<span>Control −3.0</span>') };
    })()"""
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert got["parted"] and not got["kept"], got
    assert got["degree"] and not got["degreeOk"], got
    assert got["hyphen"] and not got["minus"], got


def test_a_fold_opens_from_the_keyboard_keeps_it_across_a_redraw_and_belongs_to_its_project(tmp_path):
    go = "(async function () { document.querySelector('[data-act=nav][data-page=recipes]').click(); for (var i = 0; i < 50 && QA.page() !== 'recipes'; i++) await new Promise(function (r) { setTimeout(r, 100); }); await new Promise(function (r) { setTimeout(r, 600); }); var s = document.querySelector('.recipe-card details.fold > summary'); s.focus(); return s.parentElement.dataset.fold; })()"
    redraw = "(async function () { QA.S.ui.recipeFocus = 'line-valve'; QA.render(); await new Promise(function (r) { setTimeout(r, 400); }); var a = document.activeElement; return { tag: a && a.tagName, fold: a && a.parentElement && a.parentElement.dataset ? a.parentElement.dataset.fold : null, open: !!(a && a.parentElement && a.parentElement.open), path: QA.S.server.project.path }; })()"
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": go}, {"key": "Enter", "vk": 13, "text": "\r"}, {"wait": 300}, {"eval": "document.activeElement.parentElement.open"}, {"eval": redraw}])
        finally:
            ctl.shutdown()
            srv.stop()
    key, opened, after = got[0], got[1], got[2]
    assert opened, 'Enter on the fold\'s control opens it'
    assert after["tag"] == "SUMMARY" and after["fold"] == key and after["open"], after
    assert key.startswith(after["path"] + "|"), (key, after["path"])          # another project's fold is another key


def test_each_settings_i_has_a_real_hover_line_and_kept_pages_have_no_unit_alone(pages):
    """A setting whose (i) is its explanation carries a hover line (at most twelve words, in the window's own box), never
    "About <name>"; on the pages that keep figures with their units (QA.UNITS_KEPT) no unit stands alone on a line."""
    bare = sorted({f"{n['topic']}: {n['text']}" for by in pages.values() for got in by.values() for n in got["names"]
                   if n["kind"] == "setting" and n["info"] and not n.get("tip")})
    assert not bare, "\n".join(bare)
    # (changed on purpose: every page now, as QA.UNITS_KEPT says)
    alone = [(name, page, got["alone"]) for name, by in pages.items() for page, got in by.items() if got["alone"]]
    assert not alone, alone


def test_closing_a_topic_gives_the_keyboard_back_to_the_i_that_opened_it(tmp_path):
    go = "(function () { var b = document.querySelector('#panels .row-label .info'); b.focus(); return b.dataset.topic; })()"
    close = "(async function () { var c = document.querySelector('#guide [data-act=topic-close]'); if (!c) return 'no topic open'; c.click(); await new Promise(function (r) { setTimeout(r, 400); }); var a = document.activeElement; return a && a.dataset ? a.dataset.topic || a.tagName : null; })()"
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": go}, {"key": "Enter", "vk": 13, "text": "\r"}, {"wait": 400}, {"eval": close}])
        finally:
            ctl.shutdown()
            srv.stop()
    assert got[1] == got[0], got


# Run once, by the menu (a command), its key (⌘⇧R) and the interface: what each starts, the toggle pressed or not, with
# the posts kept and nothing run; "repeat" from the menu or the interface repeats, the toggle released
RUN_WAYS = r"""(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var sent = [], post = QA.post;
  QA.post = function (p, b) { if (!/\/window/.test(p)) sent.push(p.replace('/api/v1/', '') + (b && b.measurement ? ':' + b.measurement : '')); return Promise.resolve({}); };
  var out = {};
  var go = async function (page) { document.querySelector('[data-act=nav][data-page=' + page + ']').click(); for (var i = 0; i < 50 && QA.page() !== page; i++) await sleep(100); await sleep(500); };
  var take = async function (fn) { sent = []; QA.S.job = null; await fn(); await sleep(300); return sent.slice(); };
  var key = function () { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'R', code: 'KeyR', metaKey: true, shiftKey: true, bubbles: true })); };
  var ask = async function (c) { QA.post = post; var r = QA.api('POST', '/api/v1/window', { command: c }); QA.post = function (p, b) { if (!/\/window/.test(p)) sent.push(p.replace('/api/v1/', '') + (b && b.measurement ? ':' + b.measurement : '')); return Promise.resolve({}); }; await sleep(1500); await r; };
  for (var page of ['noise', 'tvf']) {
    await go(page);
    var o = out[page] = { ways: QA.runWays(page) };
    for (var on of [true, false]) {
      QA.S.ui.untilStopped = QA.S.ui.untilStopped || {}; QA.S.ui.untilStopped[page] = on; QA.render(); await sleep(200);
      o[on ? 'pressed' : 'released'] = { menu: await take(function () { QA.command('once'); }), key: await take(key),
                                         iface: await take(function () { return ask('once'); }), run: await take(function () { QA.command('run'); }),
                                         repeat: await take(function () { QA.command('repeat'); }), ifaceRepeat: await take(function () { return ask('repeat'); }),
                                         still: QA.runsUntilStopped(page) };
    }
  }
  QA.post = post;
  return out;
})()"""


def test_run_once_runs_once_and_repeat_repeats_whatever_until_stopped_says(tmp_path):
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": RUN_WAYS}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert got["noise"]["ways"] == "live" and got["tvf"]["ways"] == "repeat", got
    for page in ("noise", "tvf"):
        for state in ("pressed", "released"):
            o = got[page][state]
            for entry in ("menu", "key", "iface"):
                assert o[entry] == ["run:" + page], (page, state, entry, o)                  # once, whatever the toggle says
            assert o["still"] == (state == "pressed"), (page, state, o)                    # and the toggle is left as it was
        assert got[page]["pressed"]["run"] == [("live/start:" if page == "noise" else "repeat:") + page], got[page]
        assert got[page]["released"]["run"] == ["run:" + page], got[page]
    assert got["tvf"]["released"]["repeat"] == ["repeat:tvf"] and got["tvf"]["released"]["ifaceRepeat"] == ["repeat:tvf"], got["tvf"]
    assert got["noise"]["released"]["repeat"] == [], got["noise"]                          # a live page has no repeating run


# The project's log as it was written: names and anything typed kept whole, brackets and figures and all; a run's line
# without a standard's clause number; a refusal, a failure or a stop shown whole, never folded
LOGGED = [("project", "The recipe “Trial (2)” runs at −10 dBV in this project"),
          ("project", "Level & distortion: the setup 'Bench (7.3) AES17 6.3.1' applied"),
          ("project", "Saved as the template 'Valve (6.4.4)'"),
          ("project", "Exported to /Users/someone/Projects/Amp (2), rev 3.5:1.qa403"),
          ("run", "Level & distortion: THD+N −80.1 dB by the method of AES17 6.3.1"),
          ("analyzer", "Capture rate switched from 48 kHz to 192 kHz for DAC work (the DAC's capture rate, 7.1)."),
          ("job", "Refused a Continue (answer_needed): a person's answer is needed to go on, typed into the box the "
                  "question shows, and an empty answer is not one. Type it and press Continue again.")]


def test_the_project_log_keeps_names_and_typed_words_and_never_folds_a_refusal(tmp_path):
    js = """(async function () {
      var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
      document.querySelector('[data-act=nav][data-page=session]').click(); for (var i = 0; i < 50 && QA.page() !== 'session'; i++) await sleep(100);
      await sleep(800);
      var rows = Array.prototype.map.call(document.querySelectorAll('#main .table-scroll .table-row'), function (r) { var c = r.lastElementChild; return { text: c.textContent, folded: !!c.querySelector('details') }; });
      return rows;
    })()"""
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        for kind, text in LOGGED:
            ctl._log(kind, text)
        try:
            rows = b.run(srv.url + "/", 1440, 900, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    def row(start):
        hit = [r for r in rows if r["text"].startswith(start)]
        assert hit, (start, [r["text"][:60] for r in rows])
        return hit[0]
    for kind, text in LOGGED[:4]:
        assert row(text[:30])["text"] == text, (text, row(text[:30]))
    assert row("Level & distortion: THD+N")["text"] == "Level & distortion: THD+N −80.1 dB by the method of AES17"
    refused = row("Refused a Continue")
    assert refused["text"] == LOGGED[6][1] and not refused["folded"], refused
    # the capture rate's line as earlier versions wrote it, a known sentence, without its section number
    assert row("Capture rate switched")["text"] == "Capture rate switched from 48 kHz to 192 kHz for DAC work (the capture rate a DAC run needs)."


def test_a_fold_kept_under_a_panel_s_earlier_name_keeps_working(tmp_path):
    """The interface's fold and the folds saved in the window take a panel's earlier key ("imp:The jig") as its key now."""
    ask = """(async function () {
      var r = await QA.api('POST', '/api/v1/window', { command: 'fold', args: { panel: 'imp:The jig', folded: true } });
      await new Promise(function (r) { setTimeout(r, 300); });
      return { r: r, folded: Object.keys(QA.S.ui.folded) };
    })()"""
    saved = """(function () { var u = JSON.parse(localStorage.getItem('qa403-ui') || '{}'); u.folded = { 'imp:The jig': 1 }; localStorage.setItem('qa403-ui', JSON.stringify(u)); location.reload(); return true; })()"""
    after = """(async function () { for (var i = 0; i < 100 && !(window.QA && QA.S && QA.S.server); i++) await new Promise(function (r) { setTimeout(r, 100); }); return Object.keys(QA.S.ui.folded); })()"""
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": ask}, {"eval": "QA.S.ui.folded = {}; QA.saveUi(); true"}, {"eval": saved}, {"wait": 2500}, {"eval": after}])
        finally:
            ctl.shutdown()
            srv.stop()
    assert "imp:Impedance jig" in got[0]["folded"] and "imp:The jig" not in got[0]["folded"], got[0]
    assert got[3] == ["imp:Impedance jig"], got[3]


def test_every_way_of_closing_a_topic_gives_the_keyboard_back_to_what_opened_it(tmp_path):
    """Escape, the topic's ✕ and the interface's topic-close close a topic the one way; a topic opened from a search
    result in the Guide gives the keyboard back to that result."""
    from_i = "(function () { var b = document.querySelector('#panels .row-label .info'); b.focus(); return b.dataset.topic; })()"
    where = "(async function () { await new Promise(function (r) { setTimeout(r, 400); }); var a = document.activeElement; return { open: QA.S.ui.topic, at: a && a.dataset ? a.dataset.topic || a.tagName : null, inHits: !!(a && a.closest && a.closest('.guide-hits')) }; })()"
    escape = {"key": "Escape", "vk": 27}
    iface = "(async function () { await QA.api('POST', '/api/v1/window', { command: 'topic-close' }); return QA.S.ui.topic; })()"
    search = """(async function () {
      var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
      if (!QA.S.ui.guide) QA.actions.guide(); await sleep(300);
      var f = document.getElementById('guideFind'); f.value = 'weighting'; f.dispatchEvent(new Event('input', { bubbles: true })); await sleep(500);
      var hit = document.querySelector('#guide .guide-hits [data-topic]'); hit.focus(); return hit.dataset.topic;
    })()"""
    enter = {"key": "Enter", "vk": 13, "text": "\r"}
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [
                {"eval": from_i}, enter, {"wait": 400}, escape, {"eval": where},                   # Escape
                {"eval": from_i}, enter, {"wait": 400}, {"eval": iface}, {"eval": where},           # the interface
                {"eval": search}, enter, {"wait": 400}, {"eval": "QA.S.ui.topic"}, escape, {"eval": where}])
        finally:
            ctl.shutdown()
            srv.stop()
    key = got[0]
    assert got[1] == {"open": None, "at": key, "inHits": False}, got[1]
    assert got[3] is None and got[4] == {"open": None, "at": key, "inHits": False}, got[3:5]
    hit = got[5]
    assert got[6] == hit and got[7]["open"] is None and got[7]["at"] == hit and got[7]["inHits"], got[5:]


def test_no_table_cell_runs_past_its_column_on_any_page(pages):
    """A cell's words stay inside its column at 1440 wide: a cell may break between its two figures, never between a
    figure and its unit (QA.cellsOverflow, part of the readability check)."""
    over = sorted({f"{name}/{page}: {x}" for name, by in pages.items() for page, got in by.items() for x in got["overflow"]})
    assert not over, "\n".join(over)


def test_the_cell_check_finds_a_cell_past_its_column_and_passes_one_that_breaks_between_figures(tmp_path):
    js = """(function () {
      var box = document.createElement('div'); box.id = 'cellCheck'; box.style.width = '220px';
      var row = function (cell) { return '<div class="table-row num" style="display: grid; grid-template-columns: 70px minmax(72px, 1fr) 70px"><span>H2</span>' + cell + '<span>1</span></div>'; };
      box.innerHTML = row('<span class="nw">−98.3 dBc · 0.0012 %</span>');
      document.getElementById('main').appendChild(box);
      var bad = QA.cellsOverflow().slice(), whole = QA.unreadable().filter(function (x) { return x.indexOf('0.0012') >= 0; });
      box.innerHTML = row('<span><span class="nw">−98.3 dBc</span> · <span class="nw">0.0012 %</span></span>');
      var good = QA.cellsOverflow().filter(function (x) { return x.indexOf('0.0012') >= 0; });
      box.remove();
      return { bad: bad, whole: whole, good: good };
    })()"""
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert any("0.0012" in x for x in got["bad"]) and got["whole"], got
    assert not got["good"], got


def test_an_opened_check_s_evidence_fits_its_box_at_1280_or_scrolls_in_its_own_box(tmp_path):
    """No dropouts opened from the notice at 1280 wide: the run's table never scrolls sideways (what to do and the
    evidence's last column inside it), the evidence scrolls in a box of its own, held to a height above eight rows, and a
    dash for a slip not worked out says why when pointed at."""
    js = """(async function () {
      var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
      document.querySelector('[data-act=nav][data-page=thd]').click(); for (var i = 0; i < 50 && QA.page() !== 'thd'; i++) await sleep(100);
      await sleep(1500);
      var b = document.querySelector('[data-act=present-notice]'); if (b && b.getAttribute('aria-expanded') !== 'true') b.click();
      await sleep(1500);
      var run = document.querySelector('.ck-scroll[data-name="Checks of the whole run"]'), ev = document.querySelector('.ck-scroll[data-name$=": evidence"]');
      if (!run || !ev) return { missing: [!!run, !!ev] };
      var R = run.getBoundingClientRect(), E = ev.getBoundingClientRect();
      var todo = Array.prototype.find.call(run.querySelectorAll('b'), function (x) { return x.textContent === 'What to do:'; });
      var T = todo && todo.parentElement.getBoundingClientRect();
      var tip = Array.prototype.map.call(ev.querySelectorAll('tbody tr'), function (tr) { var c = tr.children[4]; var t = c && c.querySelector('[data-tip]'); return [tr.children[3].textContent.trim().charAt(0), c ? c.textContent.trim() : '', t ? t.getAttribute('data-tip') : null]; });
      return { runSide: run.scrollWidth - run.clientWidth, evInside: E.right <= R.right + 1 && E.left >= R.left - 1, todoInside: !!T && T.right <= R.right + 1,
               evHeight: ev.clientHeight, evRows: ev.querySelectorAll('tbody tr').length, evSide: getComputedStyle(ev).overflowX, tips: tip };
    })()"""
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("a"))
        try:
            got = b.run(srv.url + "/", 1280, 800, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert "missing" not in got, got
    assert got["runSide"] <= 1 and got["evInside"] and got["todoInside"], got
    assert got["evRows"] > 8 and got["evHeight"] <= 340 and got["evSide"] == "auto", got
    failed = [t for t in got["tips"] if t[0] == "✗" and t[1] == "—"]
    assert failed and all(t[2] == "Not worked out for a record that failed" for t in failed), got["tips"]


def test_the_guides_describe_run_and_the_sweep_s_source_as_the_converter_s_pages_have_them():
    """A converter's Level & distortion and Noise & hum show no Until stopped (a DAC run is one run each time): their
    Guides say so beside the analyzer's live readings. The frequency sweep's Guide sends a DAC to Signal from, not to
    Outside source, which a DAC run doesn't use."""
    G = json.loads((Path(__file__).resolve().parent.parent / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["guides"]
    for page in ("thd", "noise"):
        run = next(s for s in G[page]["steps"] if s.startswith("Press Run"))
        assert "Until stopped" in run and "From a DAC" in run.replace("from a DAC", "From a DAC") and "one run each time" in run, run
    tvf = " ".join(G["tvf"]["reading"])
    assert "To sweep a DAC, choose it under Signal from" in tvf and "To sweep a DAC, a test record" not in tvf, tvf
