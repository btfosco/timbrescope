"""Every page of the window read as a bench user reads it, in a rendering browser (tests/browser.py): a DAC run (the
converter's pages) and an analogue run (the analogue's), each page of the sidebar opened in turn and every run of text,
hover line and label it holds collected (the Guide aside: it keeps the documents' references).

What is tested: no design-document section, book page or standard's clause number anywhere the window shows text (a
standard may be named)."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import READY, Browser, need_browser, serve_run  # noqa: E402
from saved_words import kept_words  # noqa: E402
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
      got.push({ kind: 'setting', text: sp.textContent.trim(), info: !!ib, title: hov(l) || hov(sp), set: ib ? ib.getAttribute('data-for') || '' : '', why: ib && ib.getAttribute('data-for') ? QA.termHint.apply(null, ib.getAttribute('data-for').split('.')) : '', topic: ib ? ib.getAttribute('data-topic') : '' });
    });
    document.querySelectorAll('#tiles .tile-head').forEach(function (h) {
      if (h.closest('.pc')) return;                    // Level & distortion's cards: their own test (test_present_*)
      var sp = h.querySelector('span'); got.push({ kind: 'tile', text: sp ? sp.textContent.trim() : '', info: !!h.querySelector('.info'), title: hov(h) || (sp ? hov(sp) : '') });
    });
    document.querySelectorAll('.table-head > *').forEach(function (c) {
      if (!c.textContent.trim()) return;
      // (a sortable column's hover line is its sort button's, the button standing in the header cell)
      got.push({ kind: 'column', text: (function () { var k = c.cloneNode(true); k.querySelectorAll('.sort-mark').forEach(function (x) { x.remove(); }); return k.textContent.trim(); })(), info: !!c.querySelector('.info'), title: hov(c) || (c.querySelector('button[data-tip], button[title]') ? hov(c.querySelector('button[data-tip], button[title]')) : '') });
    });
    return got;
  };
  // (for the list of names, tests/test_terms.py: each settings panel's title, each choice a setting offers by name, each
  // page the menu lists; not the project's own name, a sequence's or a value written as a figure)
  var termNames = function () {
    var got = [];
    document.querySelectorAll('#panels .panel-head .panel-fold > b').forEach(function (b) { got.push({ kind: 'panel', text: b.textContent.trim() }); });
    document.querySelectorAll('#panels .row .segs > button[data-v], #panels .row select[data-set] > option, #panels .row select[data-set] > optgroup > option').forEach(function (o) {
      var v = o.getAttribute('data-v') !== null ? o.getAttribute('data-v') : o.value, t = o.textContent.trim();
      if (!t || /^[-−+]?[\d.]+$/.test(v) || /\d/.test(t) && /^[-−+]?[\d.]/.test(t)) return;
      got.push({ kind: 'choice', text: t, key: (o.getAttribute('data-set') || (o.closest('select') || {}).getAttribute && o.closest('select').getAttribute('data-set') || '') + ' ' + v });
    });
    document.querySelectorAll('#nav .nav-item[data-page]:not([data-page="session"])').forEach(function (b) {
      if (b.closest('.nav-subs')) return;
      var h = b.querySelector('.grow > b'); if (h && h.firstChild && h.firstChild.nodeType === 3) got.push({ kind: 'menu', text: h.firstChild.nodeValue.trim() });
    });
    // the run on show's results, checks and views, as its presentation gives the page them; the graph's title and the
    // views it offers, as drawn
    var pg = QA.page(), r = (QA.S.results || {})[pg], p = r && r.present;
    if (p && p.measurement === pg) {
      (p.figures || []).forEach(function (f) { if (f.name) got.push({ kind: 'result', text: String(f.name) }); });
      (p.checks || []).forEach(function (c) { if (c.name) got.push({ kind: 'check', text: String(c.name) }); });
      (p.views || []).forEach(function (v) { if (v.name) got.push({ kind: 'view', text: String(v.name) }); });
    }
    document.querySelectorAll('#main .graph-title').forEach(function (b) { var t = b.textContent.trim(); if (t) got.push({ kind: 'graph', text: t }); });
    // (a view a setting holds is a choice of that setting, by its key and stored value; a converter's own, a view)
    document.querySelectorAll('#main [role="tablist"][aria-label="Graph"] > button, #main select[aria-label="Graph shows"] > option').forEach(function (b) {
      var t = b.textContent.trim(), set = b.getAttribute('data-set') || (b.closest('select') && b.closest('select').getAttribute('data-set'));
      if (t) got.push(set ? { kind: 'choice', text: t, key: set + ' ' + (b.getAttribute('data-v') !== null ? b.getAttribute('data-v') : b.value) } : { kind: 'view', text: t });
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
    if (window.__settle) await window.__settle(0, 700); else await sleep(700);
    QA.renderNow();
    var texts = [], attrs = [];
    var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) {
      var el = n.parentElement;
      if (!el || el.closest('#guide, script, style, template')) continue;
      var t = n.nodeValue.replace(/\s+/g, ' ').trim();
      if (t && once(t)) texts.push(t);
    }
    document.querySelectorAll('[title], [aria-label], [data-tip], [aria-description], [alt]').forEach(function (x) {
      if (x.closest('#guide')) return;
      ['title', 'aria-label', 'data-tip', 'aria-description', 'alt'].forEach(function (a) { var t = x.getAttribute(a); if (t && once(t)) attrs.push(t); });
    });
    // what is shown without opening anything: a sequence card's words, a settings hint's and a log entry's characters
    var shown = function (sel) { return Array.prototype.map.call(document.querySelectorAll(sel), function (x) { return x.innerText.replace(/\s+/g, ' ').trim(); }); };
    out[page] = { termNames: termNames(), texts: texts, attrs: attrs, cards: shown('.recipe-card'), hints: shown('#panels .hint:not(.warn):not(.bad)'),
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
    keep = os.environ.get("TIMBRESCOPE_WORDS_OUT")          # (what was collected, kept for a comparison by hand)
    if keep:
        Path(keep).mkdir(parents=True, exist_ok=True)
        (Path(keep) / "pages.json").write_text(json.dumps(got, ensure_ascii=False, sort_keys=True), encoding="utf-8")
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
    assert "Maximum input level" in dac and "Output level vs maker and past runs" in dac and "Path checked for" not in dac, dac[-2500:]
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


# names and phrases the window no longer uses, from the one list (app/ui/terms.json, "retiredPhrases": each a phrase
# matched as written, or a word's pattern): a sentence that holds one says it was so called in earlier versions
def _retired_phrases():
    from app import terms as TM
    xs = TM.load().get("retiredPhrases") or []
    return (tuple(x["text"] for x in xs if x.get("text")),
            re.compile("|".join(x["pattern"] for x in xs if x.get("pattern")) or r"(?!x)x"))


RETIRED, RETIRED_WORDS = _retired_phrases()


def test_every_name_the_window_shows_is_on_the_list_of_names(pages):
    """Every setting's label, choice, settings panel's title, page in the menu, column head, result, check, graph's view
    and graph's title the window shows, for both kinds of project (a DAC run, an analogue run, a project with a run of
    every analogue measurement, a converter), is on the program's list of names (app/ui/terms.json): one that is not is
    named with the page it was found on."""
    import terms_check as TC
    # (a card the window still draws as a tile is a result's)
    found = [("result" if n["kind"] == "tile" else n["kind"], n["text"], f"the window, project {name}, page {page}" + (f" ({n['key']})" if n.get("key") else ""))
             for name, by_page in pages.items() for page, got in by_page.items() for n in got["names"] + got["termNames"]
             if n["kind"] in ("setting", "column", "panel", "choice", "menu", "result", "check", "view", "graph", "tile") and n["text"]]
    keep = os.environ.get("TIMBRESCOPE_TERMS_OUT")             # (what was found, kept for the list's upkeep)
    if keep:
        Path(keep).write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    assert len({k for k, _, _ in found}) == 9, sorted({k for k, _, _ in found})
    bad = TC.findings_new(found)
    assert not bad, f"{len(bad)} names the window shows are not on the list:\n" + "\n".join(bad)
    # ... and none of them retired, and no graph's title or view saying "against" (rule 9: "vs")
    old = [x for x in TC.findings_retired(found, []) if x.startswith(("setting", "column", "panel", "choice", "menu", "result", "check", "view", "graph"))]
    assert not old, "\n".join(sorted(set(old))[:60])
    vs = TC.graph_faults([], found)
    assert not vs, "\n".join(sorted(set(vs))[:60])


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
    bad = sorted({s for w in words for s in _sentences(w) if (any(r in s for r in RETIRED) or RETIRED_WORDS.search(s)) and "earlier versions" not in s
                  # (and the one sentence of the check topics that says a check's earlier names, as dac/names.py writes it)
                  and not s.startswith("Earlier versions called this check ")})
    assert not bad, "\n".join(bad)
    # and the names the list retired (app/ui/terms.json: the `was` of each entry carried out, not one marked label-only),
    # in what the window shows
    from app import terms as TM
    old = [e["wasShown"][n] for n, e in TM.retired().items() if not e.get("labelOnly") and n not in TM.shown_names()]
    shown = [t for got in (p for by in pages.values() for p in by.values()) for t in got["texts"] + got["attrs"]]
    listed = TM.shown_names()
    holding = sorted({s for s in listed for o in old if TM.norm(o) in s and s != TM.norm(o)}, key=len, reverse=True)

    def blanked(t):                               # (a listed name holding a retired one is accounted for on the list)
        t = TM.norm(t)
        for s in holding:
            t = t.replace(s, " ")
        return t
    bad = sorted({f"{o!r} in: {t[:140]}" for t in shown for o in old
                  if re.search(r"(?<![\w-])" + re.escape(TM.norm(o)) + r"(?![\w-])", blanked(t))})
    assert not bad, "\n".join(bad)


def test_sentences_hold_for_the_run_and_the_route_that_show_them(pages):
    # the low tone the analyzer plays: not offered where a DAC plays test files, and never promised clear of the mains
    assert "SMPTE low tone" not in _all(pages, "a", "imd") and "SMPTE low tone" in _all(pages, "x", "imd")
    # (a check of that name, "Products clear of the mains", said with its notice's Evidence button, is a name, no promise)
    assert not [t for n in pages for t in _all(pages, n) if "clear of the mains" in t and not t.startswith("Evidence, ")]
    # the ceiling as a recipe step meets it: a hair over plays at the ceiling, further over is kept as couldn't run
    assert [t for t in _all(pages, "x", "recipes") if "plays at that limit" in t]          # (0.46.0: the Generator level limit named)
    # the second load's rating and what to do with it, before Run, never folded
    loads = [h for h in pages["x"]["zout"]["hints"] if re.search(r"\bW at this level\.|^At least .* W, up to |^Rate it for the power", h.replace("\u00a0", " "))]
    assert loads and all("More" not in h and ("Use a load rated for twice that" in h or "At least" in h or "Rate it" in h) for h in loads), loads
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


def test_each_settings_i_has_an_explanation_and_kept_pages_have_no_unit_alone(pages):
    """A setting's (i) opens with its explanation, the list of names' (at most 60 characters: the one shown under it); on
    the pages that keep figures with their units (QA.UNITS_KEPT) no unit stands alone on a line."""
    bare = sorted({f"{n['set']}: {n['text']}: {n['why']}" for by in pages.values() for got in by.values() for n in got["names"]
                   if n["kind"] == "setting" and n.get("set") and not 0 < len(n["why"]) <= 60})
    assert not bare, "\n".join(bare)
    assert sum(1 for by in pages.values() for got in by.values() for n in got["names"] if n.get("set")) > 200
    # (changed on purpose: every page now, as QA.UNITS_KEPT says)
    alone = [(name, page, got["alone"]) for name, by in pages.items() for page, got in by.items() if got["alone"]]
    assert not alone, alone


def test_closing_a_topic_gives_the_keyboard_back_to_the_i_that_opened_it(tmp_path):
    """From the keyboard: the (i) opens its popover, More the topic in the Guide, and Close gives the keyboard back to the (i)."""
    go = "(function () { var b = document.querySelector('#panels .row-label .info'); b.focus(); return b.dataset.topic; })()"
    more = "(function () { var m = document.querySelector('#infoPop .pop-more'); m.focus(); return document.activeElement === m; })()"
    close = "(async function () { var c = document.querySelector('#guide [data-act=topic-close]'); if (!c) return 'no topic open'; c.click(); await new Promise(function (r) { setTimeout(r, 400); }); var a = document.activeElement; return a && a.dataset ? a.dataset.topic || a.tagName : null; })()"
    enter = {"key": "Enter", "vk": 13, "text": "\r"}
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": go}, enter, {"wait": 400}, {"eval": more}, enter, {"wait": 400}, {"eval": close}])
        finally:
            ctl.shutdown()
            srv.stop()
    assert got[1] is True and got[2] == got[0], got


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
LOGGED = [("project", "The sequence “Trial (2)” runs at −10 dBV in this project"),
          ("project", "Level & distortion: the preset 'Bench (7.3) AES17 6.3.1' applied"),
          ("project", "Project settings saved as 'Valve (6.4.4)'"),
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
    """Stream continuity opened from the notice at 1280 wide: the run's table never scrolls sideways (what to do and the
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
        assert "Continuous" in run and "From a DAC" in run.replace("from a DAC", "From a DAC") and "one run each time" in run, run
    tvf = " ".join(G["tvf"]["reading"])
    assert "To sweep a DAC, choose it under Signal source" in tvf and "To sweep a DAC, a test record" not in tvf, tvf


# == The words guard ======================================================================================================
# Every string the window receives or draws, over a run of every measurement page on an analogue project and on a DAC
# project by both sources (Test files played by This computer, the acceptance case, first; the audio-device route, PCM,
# and DSD where the page has a DSD form), with the runs earlier releases kept beside them (an empty result, one channel,
# a clipped run, a run stopped half way, a failed check of each kind those hold, a run saved by an earlier version: every
# fixture of tests/fixtures/present was), a project with nothing run, and each stop at the bench the runs made: the
# presentation as drawn (run line, flags, notices and their evidence, cards and their Detail, checks and their evidence,
# every reading, the steps), banners and prompts, the graph's views with legends, axes, captions, the cursor's readout and
# a marker's details, the history strip, the settings column with every panel open, the Project, Analyzer, Signal path,
# DAC and Recipes pages; and, read from where the window gets them, the Guide and every (i), the settings' names, hints
# and choices, the checks' registry, the recipes, the hookup sheets and the characterisation's sheet.
# It fails on the classes below, naming the page, the state and the string.
from window_project import WORDS_PROJECTS, WORDS_PROMPTS, serve_words  # noqa: E402

GUARD_JS = (Path(__file__).resolve().parent / "words_guard.js").read_text(encoding="utf-8")
def _registry_ids():
    """The names the program gives the parts a DAC run plays (app.dacsource.plans, every measurement, PCM and DSD, both
    routes) and the parts' plain-word table: each one a person would read as a code. A plain English word among them
    ("zero", "floor", "square") is a word, and left out."""
    import copy
    from app import dacsource as DS
    from app import settings as ST
    words = {"zero", "left", "right", "floor", "square", "impulse", "staircase", "silence", "over", "wide", "slow", "multitone",
             "offset", "plain", "codes", "under", "control", "periodic", "noise", "burst", "n", "known", "pair", "mid", "image", "filter",
             "peaks", "headroom", "ladder", "toggle", "sweep", "ref", "mod", "sequence", "two-tone", "low", "high"}
    s0 = ST.defaults()
    names = set(DS._SIMPLE_PART_WORDS)
    for fmt in ("PCM", "DSD"):
        for src in ("Audio device", "Test files"):
            s = copy.deepcopy(s0)
            s["dac"].update(format=fmt, source=src)
            for m in ("dac", "thd", "tvf", "tvl", "xtalk", "noise", "imd", "trend", "nmod", "oob", "lowlevel", "jtest"):
                try:
                    names.update(p.name for p in DS.plans(m, s, l1_dbfs=0.0, input_bits=24))
                except Exception:                       # (a page with no DSD form refuses: it plays nothing)
                    pass
    out = set()
    for n in names:
        out.add(n)
        out.update(x for x in n.split(":") if x and not re.fullmatch(r"[−-]?\d+(?:\.\d+)?|[LR]", x))
    return sorted((x for x in out if x not in words and len(x) > 1), key=len, reverse=True)


REGISTRY_IDS = _registry_ids()
_REGISTRY = re.compile(r"(?<![\w:./-])(?:" + "|".join(re.escape(x) for x in REGISTRY_IDS) + r")(?![\w-]|:[\w-])")
UNITS_WORDS = {"dBu", "dBc", "dBr", "dBm", "kHz", "mHz", "dBrG", "dBSPL", "dBqps", "hPa"}
# the classes the guard fails on: (name, pattern); a pattern finds the offending part of a string
CLASSES = [
    # a standard's or a design's clause or section number (a standard may be named: "by the method of AES17")
    ("clause", re.compile(r"\b(?:AES17|AES-?6id|IEC(?: \d{5}(?:-\d+)?)?|BS\.?468(?:-4)?|ITU-R BS\.468(?:-4)?|CCIR|JIS|DIN \d+)(?:-\d{4})?,?\s(?:clauses?\s|§\s?)?\d+(?:\.\d+)+")),
    ("clause", re.compile(r"(?<!version )(?<!versions )(?<!Version )\((?:clauses? |section |design |§\s?)?(?:[1-9]\d?\.)+[1-9]\d?[a-z]?\)")),
    ("clause", re.compile(r"\bclauses?\s\d|§|\[design\b|\bdesign (?:section|errata|Decision)\b|\bAppendix \d|\bAMH p|\bpp?\.\s?\d|(?<!Julian )\bDunn\b")),
    ("clause", re.compile(r"(?<![\d.])\d+\.\d+(?:\.\d+)?['’]s\b(?! \d)|\b\d+\.\d+\.\d+ (?:allows|asks|reads|says|sets|has)\b")),
    # (a section number of the stored list said bare after a word, "as 9.1 for a DAC": never a figure with its unit)
    ("clause", re.compile(r"\b(?:as|in|by|per|under|see|of|from|after) (?:" + "|".join(re.escape(x) for x in __import__("app.present", fromlist=["STORED_SECTIONS"]).STORED_SECTIONS)
                          + r")\b(?![\d.]| ?(?:%|°|[kMmµnp]?(?:dB\w*|Hz|V|W|s|Ω)|ppm|bits?|times|×)(?![\w])|,? (?:and|to|or) [−+-]?\d)")),
    # a part, check or reason code, or any internal key
    ("code", re.compile(r"\b[KXS]\d{1,2}\b(?!\.\d)|\bL[12]\b")),
    ("code", re.compile(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b")),            # camelCase: gainRaw, cmrrBalanced
    ("code", re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")),               # snake_case: answer_needed, full_scale
    ("code", re.compile(r"\b[a-z][A-Za-z]*:(?:-?\d|[a-z]+:)")),         # a series or part key: thdn:997, lvl:-60, dsd:f:
    ("code", re.compile(r"\b(?:dac|thd|noise|imd|fr|tvf|tvl|xtalk|run|pop|wf|wave|maxout|gen|zout|imp|cmrr|trend|nmod|oob|lowlevel|jtest|path|session|analyzer)\.[a-z][A-Za-z_]+\b")),
    ("code", re.compile(r"\bsim-[a-z0-9]")),                            # a device's id where it has a name
    ("code", re.compile(r"(?<![\w:-])(?:dsd:|pcm:)?t\d{1,3}\b")),       # a tone's code: t60, dsd:t20, pcm:t0
    ("code", _REGISTRY),                                                 # a part's name in the program's registry: sigmod, pcm:t0
    ("code", re.compile(r"\b(?:u?int|float)(?:8|16|24|32|64)\b")),      # a sample format's code: int24, float32
    # a file name or a path
    ("file", re.compile(r"\b[\w.-]+\.(?:wav|json|jsonl|npz|csv|pdf|png|dsf|dff|zma|frd|txt|qa403|flac|aiff?)\b|(?:^|[\s(“\"'])(?:~|/(?:Users|private|tmp|var|Volumes))/|\b(?:recordings|reports|runs|cache|files)/[\w.-]|\b[A-Z]:\\")),
    # what can't be read: a value the code never filled, a doubled full stop, a doubled space
    ("unreadable", re.compile(r"\bundefined\b|\bNaN\b|\bnull\b|\[object|\bInfinity\b|\bNone(?=\s?(?:dB\w*|Hz|V|%|s|ms|Ω)\b|\))|(?<=[:=] )None$|\bnan\b|(?<![.…])\.\.(?!\.)|\S {2,}\S")),
    # a bound or a limit with no unit after its figure; a unit with its figure gone ("the kHz tone")
    ("unreadable", re.compile(r"[≤≥<>]\s?[−+-]?\d+(?:\.\d+)?(?=$|[,;)·]|\s(?:·|on|for|at|and)\b)")),
    ("unreadable", re.compile(r"\b(?:the|a|at) [kM]?Hz\b(?! (?:per|scale|axis|bins?))")),
    # a unit in the wrong case, a unit said twice, a hyphen for a minus before a figure with its unit
    ("unreadable", re.compile(r"(?<![\w.-])(?:hz|khz|mhz|db|dbv|dbu|dbfs|dbc|dbr)(?![\w.-])")),
    ("unreadable", re.compile(r"\b(dB(?:FS|V|u|c|r)?|[kM]?Hz|V|%|dB SA-CD)[ \u00a0]\1(?![\w-])")),
    ("unreadable", re.compile(r"(?<![\w\-–./])-\d+(?:\.\d+)?[ \u00a0]?(?:dB\w*|[mµ]?V|[kM]?Hz|%)(?![\w])")),
    # a reading's name lower-cased whole, as code writes it
    ("unreadable", re.compile(r"(?<![\w.-])(?:thd\+n|thd|enob|snr)(?![\w.-])")),
]
_FILE_NAME = re.compile(r"\b[\w.-]+\.(?:wav|dsf|dff|csv|pdf|png|qa403|zma|frd|txt)\b")
# the places an internal code stands on purpose: the standard's own name for a level, said once where the Guide says
# what the window calls it (the exemption covers those words alone)
EXEMPT_CODES = [("the standard's own names for its levels", re.compile(r"\b(?:standard calls (?:it|them)|it calls it) L[12]\b|The standard calls them L1 and L2"))]
# a unit alone, where it stands as words (never a column's head, an axis or a field's unit beside its box)
UNIT_ALONE = re.compile(r"^(?:dB(?:V|u|c|FS|r|A|rG)?|[kMmµn]?(?:Hz|V|W|s|Ω|A)|%|ppm|°)$")
_PATH = r"(?:~|/)[^\s)”\"']*"
# the places a file's name or path is shown on purpose, the person having chosen the file or needing to find it: (why,
# where it applies, what it lets stand there). Only that path or name is let stand; every other word of the string is
# judged as any other.
EXEMPT_FILES = [
    # (a test file the person plays by hand: its name, to find it in the folder named beside it)
    ("a test file to play by hand", re.compile(r"\b(?:[Pp]lay|track \d+)\b|\.(?:wav|dsf|dff) in\b"), re.compile(r"\b[\w.-]+\.(?:wav|dsf|dff)\b|" + _PATH)),
    # (a file a report writes beside its CSV, named so it can be found)
    ("a report's CSV", re.compile(r"\bthe CSV has\b"), re.compile(r"\b[\w.-]+\.csv\b")),
    # (a recording, a report or an export just made: where it went, to find it)
    ("where a saved file went", re.compile(r"^(?:Recorded|Saved|Written|Wrote|Exported|Kept)\b|\bReveal in Finder\b|(?:in|to) the project’s [\w/]+ folder|\bwrites it as a\b"),
     re.compile(r"(?<=[\s:(])" + _PATH + r"\.(?:wav|pdf|csv|png|txt|zip|qa403runs)\b|\b[\w .-]+\.(?:wav|pdf|csv|png|txt)\b|\b(?:recordings|reports)/[\w .-]+")),
    # (the project's own file and folder, and the folders the person chose or opens, each a path alone where the settings
    # column or a button names it)
    ("the project's own folder", re.compile(r"^The open project: |^Folder: |^(?:~|/)[^\s]*$|^/(?:Users|private|tmp|var|Volumes)/[^\n]*(?:\.qa403|/[^/.]*)$|^Show (?:the|its) folder\b|^Open (?:the|its) folder\b|\.qa403\b"),
     re.compile(r"\((?:~|/)[^()]*\.qa403\)|\(?" + _PATH + r"\.qa403\)?|^/(?:Users|private|tmp|var|Volumes)/.*$|^" + _PATH + r"$|\b[\w ,.-]+\.qa403\b")),
    # (the folder a recipe file is kept in, named in the recipe creator so the file can be found)
    ("the sequences' folder", re.compile(r"^Its file is named after it, in "), re.compile(r"(?<=, in )(?:~|/).*$")),
    # (the kind of file a setup is kept in, named where the person chooses one to apply)
    ("a setup file the person chooses", re.compile(r"\.qa403setup\.json file\b"), re.compile(r"\.qa403setup\.json")),
    # (a file the person chose: a loudspeaker's impedance file, the generator's own file)
    ("a file the person chose", re.compile(r"\b(?:Imported|imported|from the file|Your file|your file)\b"), re.compile(r"\b[\w .-]+\.(?:zma|frd|txt|wav|csv)\b|" + _PATH)),
]
# the retired names: a sentence that holds one says it was so called in earlier versions (the list's, above)
RETIRED_GUARD = RETIRED
_PATH_ALONE = re.compile(r"^/(?:Users|private|tmp|var|Volumes)/")


def offences(text: str, where: str = "text", spot: str = "") -> list:
    """[(class, the offending part)] in one string as the window shows it; `where` is what kind of place holds it:
    text, cell, graph (a drawing's), panel (the settings column), an attribute's name, typed (the person's own words,
    never judged)."""
    if where == "typed" or not text:
        return []
    out = []
    # (a doubled space within a line: judged before anything below takes a span out)
    if re.search(r"\S {2,}\S", text):
        out.append(("unreadable", "a doubled space"))
    for why, cue, lets in EXEMPT_FILES:
        if why == "the project's own folder" and _PATH_ALONE.match(text) and not spot.startswith(("#panels", "#bar")):
            continue                                     # (a path standing alone is the project's folder only there)
        if cue.search(text):
            text = lets.sub(" the file ", text)        # (only the path or name it is for: the rest is judged)
    for _, rx2 in EXEMPT_CODES:
        text = rx2.sub(lambda m: re.sub(r"\bL[12]\b", "them", m.group(0)), text)
    for name, rx in CLASSES:
        for m in rx.finditer(text):
            s = m.group(0).strip()
            if s.startswith("a doubled") or (name == "unreadable" and re.fullmatch(r"\S {2,}\S", m.group(0))):
                continue                                 # (said above)
            if name == "code" and (s in UNITS_WORDS or s in ("macOS", "iPhone", "iPad", "iMac", "eBay")):
                continue
            if name == "unreadable" and s.startswith(("<", ">", "≤", "≥")) and where in ("cell", "graph"):
                continue                                 # (a column's or an axis's unit is in its head)
            out.append((name, s))
    # (an entry of a pulldown is a choice's whole name: the units of Level unit, the weighting A)
    if where == "text" and UNIT_ALONE.match(text.strip()) and not re.search(r" (?:select|option)(?:\.[\w-]+)?$", spot):
        out.append(("unreadable", "a unit alone: " + text.strip()))
    # (since 0.38.0 what the program stores is said "saved": a "keep" word in another sense only, tests/saved_words.py)
    out += [("kept", w.strip()) for w in kept_words(text)]
    for s in _sentences(text):
        if "earlier versions" in s or "Earlier versions" in s:
            continue
        if any(r in s for r in RETIRED_GUARD):
            out.append(("retired", next(r for r in RETIRED_GUARD if r in s)))
        elif RETIRED_WORDS.search(s):
            out.append(("retired", RETIRED_WORDS.search(s).group(0)))
    return out


def test_the_guard_finds_each_class_and_passes_its_plain_form():
    """Each class, a string that has it and the same said plainly: the first named, the second not."""
    bad = {"clause": ["THD+N by the method of AES17 6.3.1", "the notch (7.3)", "Signal modulation (6.4.4)", "read after 9.2's low-pass",
                      "clause 6.3.6 allows it", "[design 12.7]", "6.3.7 allows 500 Hz at most", "AES17 § A.2", "§"],
           "code": ["cmrrBalanced", "gainRaw", "K5 two methods", "re L1", "answer_needed", "the series thdn:997", "dac.foldingRate", "sim-dsd",
                    "two ranges (t1) inconclusive", "the record of sigmod", "PCM full scale read on pcm:t0", "48000 Hz, int24, 24 bits",
                    "a float32 file", "Saved: /Users/x/api.json gainRaw"],
           "file": ["noise_t60.wav", "api.json", "kept in /Users/someone/x here", "recordings/r0001", "C:\\bench\\capture.bin",
                    "Saved: /tmp/x/api.json", "/tmp/private.json alone", "Imported a file; also see notes.json"],
           "unreadable": ["undefined", "NaN dB", "null", "[object Object]", "two  spaces", "the end.. ", "PASS · Pop, peak ≤ 1.0", "None dB",
                          "level (None)", "level: None", "the kHz tone, against", "dBFS against hz", "at 0 db", "−1 dBFS dBFS", "the At most you set, -10.0 dBV",
                          "About thd+n", "About enob (effective number of bits)"],
           "kept": ["Keep saves it as a run", "not kept", "Run r0004 kept no results.", "Baseline kept 12 Dec 2026", "Kept as r0004 in the run history."],
           "retired": ["Tiles… at the corner", "the run on show", "Tone wanders", "no DAC check on show", "in the tiles and the table", "The Even, odd and group tile"]}
    good = ["THD+N by the method of AES17", "Saved by version 1.0.0 (1.0.0)", "version (0.17.1)", "the notch", "Signal modulation",
            "re the maximum input level", "−90.1 dBV", "PASS · Pop, peak ≤ 1.0 V", "None of these figures is AES17's.", "macOS 27.2",
            "at 1 kHz, 3 dBu", "ratio 3.5:1", "None", "the 12.5 kHz tone", "frequency in kHz", "None: every frequency counts the same", "ANSI S3.22-1996",
            "Cards", "this run", "Tone steady", "BS.468-4 less 5.6 dB", "AES17: read over 2.5 min", "48 kHz, 24-bit integer", "the 20 Hz – 80 kHz band",
            "Play track 3 from /Volumes/X/dac files/03 t60.wav", "The open project: DAC (/tmp/p/DAC.qa403)", "Saved to reports/2026-12-09 report.pdf",
            "the signal modulation noise", "THD+N at the zero crossing", "A DAC run plays nothing from the analyzer",
            "Quit or Keep running", "the tone kept between runs", "a DAC may keep 16 or 20 bits", "Saved as r0004 in the run history."]
    for cls, xs in bad.items():
        for x in xs:
            assert cls in [c for c, _ in offences(x)], (cls, x, offences(x))
    for x in good:
        assert offences(x) == [], (x, offences(x))
    assert offences("dBV") and not offences("dBV", "cell") and not offences("x.wav", "typed")
    assert not offences("Play noise_t60.wav from the folder") and not offences("Saved to reports/2026-12-09 report.pdf")
    # (an exemption lets stand the path or name it is for, never another word of the string)
    assert [c for c, _ in offences("Saved: /tmp/r/report.pdf, gainRaw was off")] == ["code"]
    assert "sigmod" in REGISTRY_IDS and "pcm:t0" in REGISTRY_IDS and "zero" not in REGISTRY_IDS
    # (a stored section number said bare after a word; a figure with its unit is none)
    assert "clause" in [c for c, _ in offences("level (as 9.1 for a DAC that reaches neither)")] and not offences("raised by 9.1 dB in all")
    # (a path standing alone is let stand only where the settings column or the top bar names the project's folder)
    assert "file" in [c for c, _ in offences("/tmp/private.json")] and not offences("/tmp/p/DAC, test files.qa403", "attr", "#bar button.chip")


def _guard_states(runs: dict, prompts: list, pages: list, nothing: bool, kind: str = ""):
    states = []
    for pg in pages:
        if nothing:
            states.append({"page": pg, "state": "nothing run yet", "views": False})
            continue
        got = runs.get(pg) or []
        if not got:
            states.append({"page": pg, "state": "no run of this page", "views": False})
        for k, (rid, label) in enumerate(got):
            states.append({"page": pg, "state": label, "run": rid, "views": k == 0 or label.startswith("words_")})
        # (a DAC sweep with an earlier DAC sweep laid on: its legend and the runs side by side, stored words and all)
        dacs = [x for x in got if x[1].startswith(("words_wc_", "sweep_dc_"))]
        if pg == "tvf" and kind == "dc" and len(dacs) >= 2:
            states.append({"page": pg, "state": "a DAC sweep with an earlier sweep laid on", "run": dacs[0][0], "overlay": dacs[1][0], "views": False,
                           "ui": "overlay"})
    if not nothing:
        for k, p in enumerate(prompts):
            pg = p["page"] if p["page"] in pages else "analyzer" if p["page"] == "characterisation" else "recipes" if p["page"] == "recipes" else None
            if pg in pages:
                states.append({"page": pg, "state": f"a stop at the bench ({p['store']}, {p['page']}, {k + 1})", "prompt": {"prompt": p["prompt"]}})
        # the window's own dialogs, editors and views, each once: the Guide, the Report dialog, the Trash, the recipe
        # creator and a recipe's progress, the limit curve editor, and the live view (an analogue project's)
        thd = (runs.get("thd") or [(None, "")])[0][0]
        states += [{"page": "thd", "state": "the Guide", "ui": "guide", "run": thd}, {"page": "thd", "state": "the Report dialog", "ui": "report", "run": thd},
                   {"page": "recipes", "state": "the sequence editor", "ui": "creator"}, {"page": "thd", "state": "a sequence's progress", "ui": "progress", "run": thd}]
        if kind == "an":
            # (the limit curve is Frequency response's, an analogue page; live mode an analogue project's)
            states.append({"page": "fr", "state": "the limit curve editor", "ui": "curve", "run": (runs.get("fr") or [(None, "")])[0][0]})
            states.append({"page": "thd", "state": "the live view", "ui": "live"})
        states.append({"page": "thd", "state": "the Trash", "ui": "trash", "run": thd})
    return states


def _guard_read(b, url: str, states: list, sizes) -> list:
    got = []
    for i in range(0, len(states), 5):
        plan = {"states": states[i:i + 5], "sizes": sizes}
        back = b.run(url, 1440, 900, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)",
                     [{"eval": GUARD_JS + f"\n;GUARD({json.dumps(plan)})"}], timeout=900)[0] or []
        # (every state asked for comes back, in order: one that does not is said by name, never passed over)
        for j, st in enumerate(plan["states"]):
            g = back[j] if j < len(back) and back[j].get("page") == st["page"] and back[j].get("state") == st["state"] else None
            got.append(g or {"page": st["page"], "state": st["state"], "texts": [], "attrs": [], "empty": [], "unreadable": {},
                             "missing": ["never came back from the window"], "visible": ""})
    return got


PROMPTS_FILE = Path(__file__).resolve().parent / "fixtures" / "present" / "words_prompts.json"


def words_prompts(kind: str) -> list:
    """The stops at the bench a project kind's runs made (words_prompts.json), each store of the kind with some: a file
    missing or a store with none fails by name."""
    assert PROMPTS_FILE.exists(), f"{PROMPTS_FILE.name} is missing: make it again (make_words_fixtures.py)"
    allp = json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))
    out = [p for p in allp if p["store"] in WORDS_PROMPTS[kind]]
    for store in WORDS_PROMPTS[kind]:
        for page in STOPS_WANTED[store]:
            assert any(p["store"] == store and p["page"] == page for p in allp), f"{PROMPTS_FILE.name}: no stop of {store} at {page}"
    return out


# the stops each store's runs make on the simulator, by page: the analogue pages that ask for a change at the bench, the
# characterisation's sheet on each DAC store, and "I play them" asking for each file on the DAC check and Level &
# distortion. No built-in recipe pauses on the simulator (the maker runs "DAC quick look" whole and it asks nothing):
# a recipe's asks and notes are read where they are made, in the built-in recipes (static_findings), and a stop as the
# window draws it is the same banner as these
STOPS_WANTED = {"wa": ("zout", "cmrr"), "wc": ("characterisation",), "wd": ("characterisation",), "ws": ("characterisation",),
                "wp": ("characterisation", "dac", "thd")}


# the words shown only while something is read, each held so that they are on the page when the guard reads it: a DAC
# tone's spectrum while its raw capture is read (the window's state saying that read is at work, as a stop is said by a
# job: see words_guard.js) and a run's results asked for and not yet come (the window's request held, tests/settle.js).
# The raw capture's words are held in the window's state, never by a read: a run's spectra once read are kept.
RESULTS_READ = "a run's results being read"
RAW_READ = "the words drawn while a DAC tone's raw capture is read (the read set by hand)"


def _loading_read(b, url: str, runs: dict, sizes) -> list:
    thd = runs.get("thd") or []
    got = []
    raw = [rid for rid, label in thd if label in ("words_wc_thd", "words_wd_thd")]
    if raw:
        got += _guard_read(b, url, [{"page": "thd", "state": RAW_READ, "run": raw[0], "ui": "rawread"}], sizes)
    if len(thd) >= 2:
        got += _guard_read(b, url, [{"page": "thd", "state": RESULTS_READ, "run": thd[0][0], "other": thd[1][0], "ui": "resultsread"}], sizes)
    return got


def guard_collect(tmp, kind: str) -> list:
    """Every state of a project kind, read in the window: [{kind, page, state, texts, attrs, empty, unreadable, missing,
    visible}]."""
    import os
    prompts = words_prompts(kind)
    sizes = [[1440, 900], [1280, 800]]
    out = []
    with Browser(tmp / "browser") as b:
        ctl, srv, empty, path, runs = serve_words(tmp / "serve", kind)
        try:
            pages = b.run(srv.url + "/", 1440, 900, "!!(window.QA && QA.S && QA.S.server && QA.page)",
                          [{"eval": "Array.prototype.map.call(document.querySelectorAll('#nav [data-act=nav][data-page]'), function (b) { return b.getAttribute('data-page'); }).filter(function (p, i, a) { return a.indexOf(p) === i; })"}])[0]
            assert len([p for p in pages if p in ("thd", "dac", "fr")]) == 3, pages
            out += [dict(g, kind=kind, project="the project") for g in _guard_read(b, srv.url + "/", _guard_states(runs, prompts, pages, False, kind), sizes)]
            # (last of the project's states: what they open never changes where the others start)
            out += [dict(g, kind=kind, project="the project") for g in _loading_read(b, srv.url + "/", runs, sizes)]
            ctl.open_project(empty)
            out += [dict(g, kind=kind, project="nothing run yet") for g in _guard_read(b, srv.url + "/", _guard_states({}, [], pages, True), sizes)]
        finally:
            ctl.shutdown()
            srv.stop()
    keep = os.environ.get("TIMBRESCOPE_WORDS_OUT")
    if keep:
        Path(keep).mkdir(parents=True, exist_ok=True)
        (Path(keep) / f"guard_{kind}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def guard_findings(got: list) -> list:
    bad = []
    for g in got:
        at = f"{g['kind']}/{g['page']} ({g['state']})"
        if not g["texts"] and not g["missing"]:
            bad.append(f"{at}: not read: nothing gathered")
        for t, places in g["texts"]:
            for where, spot in places:
                bad += [f"{at}: {c}: {s!r} in {t[:140]!r} [{spot}]" for c, s in offences(t, where, spot)]
        for t, places in g["attrs"]:
            for attr, typed, spot in places:
                bad += [f"{at}: {c} ({attr}): {s!r} in {t[:140]!r} [{spot}]" for c, s in offences(t, typed or "attr", spot)]
                if not t.strip() and attr in ("aria-label", "title", "data-tip"):
                    bad.append(f"{at}: unreadable: an empty {attr} [{spot}]")
        bad += [f"{at}: unreadable: an empty label: {e}" for e in g["empty"]]
        bad += [f"{at}: unreadable at {k}: {x}" for k, xs in g["unreadable"].items() for x in xs]
        bad += [f"{at}: not read: {x}" for x in g["missing"]]
    return sorted(set(bad))


def names_findings(got: list) -> list:
    """The names test over every state the words guard opened (not only each page's saved state): each name the window
    showed there, by what it is (words_guard.js, `names`), on the list of names (tests/terms_check.py: a qualified
    result by the name it qualifies with a listed qualifier, a graph's title as drawn, whole), none of them retired, no
    graph's title or view saying "against"; one that is not is named with its project, page and state."""
    import terms_check as TC
    found = [("result" if n["kind"] == "tile" else n["kind"], n["text"], f"{g['kind']}/{g['page']} ({g['state']})" + (f" ({n['key']})" if n.get("key") else ""))
             for g in got for n in g.get("names") or [] if n.get("text")]
    if not found:
        return ["no names gathered in any state"]
    bad = TC.findings_new(found)
    bad += [x for x in TC.findings_retired(found, []) if x.startswith(("setting", "column", "panel", "choice", "menu", "result", "check", "view", "graph"))]
    bad += TC.graph_faults([], found)
    # (and what the list holds for this kind of project is used here: an unlisted place, a qualifier's pair; one this
    # kind's states never show fails, so the list holds only what the program makes, since 0.29.0)
    from app import terms as TM
    kinds = {g["kind"] for g in got}
    places, pairs = TC.holdings_used(found)
    for u in TM.load().get("unlisted") or []:
        for w in u.get("where") or []:
            if w.split("/")[0] in kinds and (u["kind"], TC.shape(u["name"]) if u["kind"] in TC.SHAPED else TM.norm(u["name"]), w) not in places:
                bad.append(f"unlisted {u['kind']} {u['name']!r} is held at {w}, where no state of this project shows it")
    for q in TM.load().get("qualifiers") or []:
        for b in q.get("bases") or []:
            if kinds & set((q.get("where") or {}).get(b) or []) and (q["tail"], TM.norm(b)) not in pairs:
                bad.append(f"qualifier {q['tail']!r} after {b!r} is held for {sorted(kinds)}, where no state of this project shows it")
    return sorted(set(bad))


# the DSD runs a project on the audio-device route must have read, page by page (the store "ws")
DSD_PAGES = ("dac", "thd", "tvf", "tvl", "noise", "imd", "oob", "lowlevel")


@pytest.mark.parametrize("kind", list(WORDS_PROJECTS))
def test_the_words_guard_over_every_page_state_and_source(tmp_path, kind):
    got = guard_collect(tmp_path, kind)
    # (every measurement page read with a run of it on show, where the project's kind reads that page)
    shown = {g["page"] for g in got if g["project"] == "the project" and g.get("texts") and not g["state"].startswith(("no run", "a stop", "the ", "a sequence"))
             and g["state"] not in (RESULTS_READ, RAW_READ)}       # (a page is never covered by its loading states alone)
    want = {"thd", "tvf", "tvl", "xtalk", "noise", "imd", "trend"} | ({"dac", "nmod", "oob", "lowlevel", "jtest", "pop", "wf"} if kind != "an"
                                                                       else {"fr", "zout", "imp", "cmrr", "wave", "maxout", "pop", "gen", "wf"})
    assert want <= shown, sorted(want - shown)
    if kind == "da":
        dsd = {g["page"] for g in got if g["state"].startswith("words_ws_") and g["texts"]}
        assert set(DSD_PAGES) <= dsd, ("DSD states missing", sorted(set(DSD_PAGES) - dsd))
    # (the words shown while a run's results or a tone's raw capture are read, read in states that hold the read)
    loading = {g["state"]: g for g in got if g["state"] in (RESULTS_READ, RAW_READ)}
    assert any("being read…" in t for t, _ in loading[RESULTS_READ]["texts"]), loading[RESULTS_READ]
    if kind != "an":
        assert any("drawn until its raw capture is read" in t for t, _ in loading[RAW_READ]["texts"]), loading[RAW_READ]
    stops = [g for g in got if g["state"].startswith("a stop")]
    assert stops and all(g["texts"] for g in stops), "a stop at the bench not read"
    bad = guard_findings(got)
    assert not bad, f"{len(bad)} findings:\n" + "\n".join(bad[:300])
    # (and the names test over the same states)
    named = names_findings(got)
    assert not named, f"{len(named)} names:\n" + "\n".join(named[:300])


# what the window is sent beside its pages, read where it comes from: the Guide (every topic, each (i) is one), the
# checks' registry, the built-in recipes, the hookup sheet of every page on each project kind, the characterisation's
# sheet, and the stops at the bench the fixture maker met (words_prompts.json)
# (the Guide's pages on the program's interface for scripts, and where it keeps its logs and recipe files, name keys,
# files and folders because a script or a person opening them needs them: they are exempt, and said so here)
GUIDE_EXEMPT = ("api", "logs", "recipe_folder", "session_saved")     # (and what a project's folder holds, by its files' names)


def _strings(v, path=""):
    if isinstance(v, str):
        yield path, v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _strings(x, f"{path}.{k}")
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            yield from _strings(x, f"{path}[{i}]")


def _filled(s: str) -> str:
    """A pattern a sentence is made from, with a sample in each of its places ("{n} records" as "3 records")."""
    return re.sub(r"\{[^{}]*\}", "3", s)


def _said_of(node, consts: dict):
    """The words of a call's argument as a person reads them: a string, an f-string with a sample in each place, a
    constant of the module named by it; None where it is none of those."""
    import ast
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "3" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _said_of(node.left, consts), _said_of(node.right, consts)
        return (a or "3") + (b or "3") if a is not None or b is not None else None
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    if isinstance(node, ast.Attribute) and node.attr in consts:
        return consts[node.attr]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        x = _said_of(node.func.value, consts)
        return _filled(x) if x is not None else None
    return None


# the errors, refusals and notices a person is shown, read where they are made: the API's errors and refusals (ApiError,
# Refusal, MeasureError and the like, their words), the refusals' words the measurements keep as constants (*_WORDS),
# and the window's own toasts and failures (QA.toast, QA.fail's words)
# (what is made for a script or a file's writer alone, named so: an answer of the program's interface for scripts names
# the request's own fields and routes, as its Guide pages do (GUIDE_EXEMPT); a recipe file's own keys are named so the
# person writing the file can mend it)
SCRIPT_ONLY = re.compile(r"/api/v1|^(?:3: )?[a-z]+[A-Za-z.]* is |\(one sequence run: recipeRun|as restorePending gives|condition names the one that failed|"
                         r"^session\.kind: |^dac\.formats: |with recipeRun |^A spectrum belongs to thd")
FILE_KEYS = ("recipes.py",)
_RAISERS = ("ApiError", "Refusal", "MeasureError", "LevelError", "RecipeError", "_HookupLost", "Cancelled", "SettingError", "PlayerError")


def made_where_said() -> list:
    import ast
    root = Path(__file__).resolve().parent.parent
    bad = []
    for f in sorted(list((root / "app").glob("*.py")) + list((root / "dac").glob("*.py"))):
        src = f.read_text(encoding="utf-8")
        tree = ast.parse(src)
        consts = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and n.targets[0].id.endswith("_WORDS"):
                v = _said_of(n.value, {})
                if v is not None:
                    consts[n.targets[0].id] = _filled(v)
        for k, v in consts.items():
            bad += [f"{f.name}:{k}: {c}: {x!r} in {v[:140]!r}" for c, x in offences(v)]
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                fn = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else ""
                if fn in _RAISERS:
                    for a in n.args:
                        w = _said_of(a, consts)
                        # (an error code is a code on purpose: the words beside it are what is shown)
                        if w is None or re.fullmatch(r"[a-z]+(?:_[a-z0-9]+)*", w) or SCRIPT_ONLY.search(w):
                            continue
                        if f.name in FILE_KEYS:
                            w = re.sub(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b", "the key", w)
                        bad += [f"{f.name}:{n.lineno}: {c}: {x!r} in {w[:140]!r}" for c, x in offences(_filled(w))]
    js = root / "app" / "ui" / "js"
    for f in sorted(js.glob("*.js")):
        if f.name == "selftest.js":
            continue
        for m in re.finditer(r"QA\.(?:toast|fail)\(\s*((?:'[^'\n]*'|`[^`\n]*`|\"[^\"\n]*\")(?:\s*\+\s*(?:'[^'\n]*'|`[^`\n]*`|[\w.()]+))*)", f.read_text(encoding="utf-8")):
            parts = re.findall(r"'([^'\n]*)'|`([^`\n]*)`|\"([^\"\n]*)\"|([\w.()]+)", m.group(1))
            w = "".join(a or b or c or ("3" if d else "") for a, b, c, d in parts)
            w = re.sub(r"\$\{[^}]*\}", "3", w)
            bad += [f"{f.name} toast: {c}: {x!r} in {w[:140]!r}" for c, x in offences(w)]
    return bad


def static_findings() -> list:
    from app import settings as ST
    from dac import names as NM
    root = Path(__file__).resolve().parent.parent
    bad = []
    H = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    for k, t in H["topics"].items():
        if k.startswith(GUIDE_EXEMPT):
            continue
        for path, s in _strings(t, f"Guide/{k}"):
            # (a table's first column and a topic's title are terms the topic explains: a unit there is its name)
            bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(s, "cell" if ".table" in path or path.endswith(".title") else "text")]
    for path, s in _strings({"guides": H["guides"], "explain": H["explain"]}, "Guide"):
        bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(s)]
    for name in ("FAMILIES", "INFO", "ANALOGUE", "LABEL_TIPS", "RECORD_WORDS", "SLIP_NOT_WORKED_OUT", "REASONS"):
        for path, s in _strings(getattr(NM, name, {}), f"checks/{name}"):
            # (a pattern a sentence is made from: judged with sample values in its places)
            bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(_filled(s))]
    bad += made_where_said()
    for f in sorted((root / "app" / "recipes").glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        for path, s in _strings({"name": r.get("name"), "about": r.get("about"), "steps": [{k: st.get(k) for k in ("name", "ask", "note")} for st in r.get("steps") or []]}, f"recipe/{f.stem}"):
            bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(s)]
    prompts = Path(__file__).resolve().parent / "fixtures" / "present" / "words_prompts.json"
    assert prompts.exists(), f"{prompts.name} is missing"
    for p in json.loads(prompts.read_text(encoding="utf-8")):
        # (what a stop carries for a script alone, never drawn: its part's name, its file and number; the guard's walk of
        # each stop as the window draws it reads what is shown)
        for path, s in _strings({k: v for k, v in p["prompt"].items() if k not in ("n", "needs", "drawing", "emphasis", "next", "kind", "id", "name", "file", "number", "seconds")}, f"prompt/{p['store']}/{p['page']}"):
            bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(s)]
    return bad, ST


def test_the_words_guard_over_what_the_window_is_sent_beside_its_pages(tmp_path):
    bad, ST = static_findings()
    # the hookup sheet of every measurement page, on each kind of project, and the characterisation's sheet
    from app.controller import Controller
    from app.store import Store
    for kind, (name, fields, patch, _) in WORDS_PROJECTS.items():
        ctl = Controller(Store(tmp_path / kind / "d", config_dir=tmp_path / kind / "c"), demo=True, fake_realtime=False)
        try:
            ctl.connect()
            ctl.new_project(name, dict(fields))
            ctl.patch_settings(patch)
            for m in ST.MEASUREMENTS:
                ctl.set_view({"page": m})
                for path, s in _strings({k: v for k, v in ctl.hookup_info().items() if k not in ("key", "drawing", "emphasis")}, f"hookup/{kind}/{m}"):
                    bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(s)]
            # (codes a program reads, never shown as they are: each standing's state; since 0.37.0 each rate's state and
            # kind, and the 384 kHz line's case)
            codes = lambda d: {a: b for a, b in d.items() if a not in ("state", "kind", "case")}   # noqa: E731
            got = ctl.characterisation()
            for k in ("chars", "others"):
                if k == "chars" and got.get(k):
                    got[k] = {w: {kk: [codes(x) for x in xs] for kk, xs in v.items()} for w, v in got[k].items()}
            for k in ("dacJudged", "check384"):
                if isinstance(got.get(k), dict):
                    got[k] = codes(got[k])
                    if k == "check384":
                        got[k]["parts"] = [codes(x) for x in got[k].get("parts") or []]
            for path, s in _strings({k: (v if k != "wirings" else [{a: b for a, b in w.items() if a != "state"} for w in v]) for k, v in got.items() if k not in ("figures", "key", "drawing")}, f"characterisation/{kind}"):
                bad += [f"{path}: {c}: {x!r} in {s[:140]!r}" for c, x in offences(s)]
        finally:
            ctl.shutdown()
    bad = sorted(set(bad))
    assert not bad, f"{len(bad)} findings:\n" + "\n".join(bad[:300])


# == The guard must be able to fail ======================================================================================
# Made-up records and states, each carrying one offending string where only one of the guard's walkers can see it: a
# hover line (attributes), a check's kept words (a fold), a view's axis (the views), the DAC page of each source (the
# run's own words, test files and audio device), a stop at the bench (the prompts) and a string the graph draws (the
# canvas). The guard reads each in the window and names the page, the state and the exact string. Weakening any one of
# those walkers turns this red (each was tried by hand once when the walkers were written).
PLANTED = {"record": ("code", "dac", "dc, a check's words", "Read through answer_needed again."),
           "record-da": ("code", "dac", "da, a check's words", "Read through gainRaw again."),
           "retired": ("retired", "dac", "dc, a check's words", "Tiles… hide this reading."),
           "fold": ("clause", "thd", "da, a check's kept words", "the band of [design 12.7] here"),
           "view": ("code", "tvl", "dc, a view's axis", "Level answer_needed"),
           "prompt": ("code", "dac", "a planted stop", "Set dac.foldingRate first."),
           "file": ("file", "dac", "a planted stop", "Its file capture.wav was short."),
           "hover": ("unreadable", "noise", "a planted hover", "PASS · Pop, peak ≤ 1.0"),
           "canvas": ("unreadable", "tvl", "dc, a view's axis", "khz")}


def test_the_guard_names_the_page_the_state_and_the_string_planted_for_each_walker(tmp_path):
    import copy
    import gzip
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    here = Path(__file__).resolve().parent / "fixtures" / "present"

    def rec(name):
        with gzip.open(here / f"{name}.json.gz", "rt", encoding="utf-8") as f:
            return copy.deepcopy(json.load(f))
    dc, da, tvl, thd, noise = rec("words_wc_dac"), rec("words_wd_dac"), rec("words_wc_tvl"), rec("words_wd_thd"), rec("words_wc_noise")
    # (the DAC page of each route: a check's kept words, as the check page draws them)
    for r, what in ((dc, "record"), (da, "record-da"), (dc, "retired")):
        kc = [k for p in r["results"]["dac"]["results"] for k in p.get("checks") or [] if k.get("detail")][1 if what == "retired" else 0]
        kc["detail"] = PLANTED[what][3] + " " + str(kc["detail"])
        for c in r["results"].get("checks") or []:
            if str(c.get("text", "")).startswith(str(kc.get("name"))):
                c["text"] = c["text"].replace(": ", ": " + PLANTED[what][3] + " ", 1)
    # (a check's kept words: drawn only in its evidence, a fold)
    k2 = next(k for p in thd["results"]["dac"]["results"] for k in p.get("checks") or [] if str(k.get("name", "")).startswith("K2"))
    k2["detail"] = PLANTED["fold"][3] + ". " + str(k2.get("detail") or "")
    for c in thd["results"].get("checks") or []:
        if str(c.get("text", "")).startswith(k2["name"]):
            c["text"] = c["text"].replace(": ", ": " + PLANTED["fold"][3] + ". ", 1)
    # (a view that is not the first: its axis named in its caption once it is drawn)
    views = tvl["results"]["graph"]["views"]
    other = next(k for k in views if k not in ("thdn-level",))
    views[other]["y"] = dict(views[other]["y"], label=PLANTED["view"][3])
    # (the graph's own drawing of its unit on the canvas: "khz re L1" is drawn "khz" there, said "dB" in the caption)
    first = "thdn-level" if "thdn-level" in views else next(iter(views))
    views[first]["y"] = dict(views[first]["y"], unit=PLANTED["canvas"][3] + " re L1")
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.connect()
        ctl.new_project("Planted", {"dut": "none"})
        ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer"}})
        ids = {}
        for k, r in (("dc", dc), ("da", da), ("tvl", tvl), ("thd", thd), ("noise", noise)):
            ids[k] = ctl.session.add_run(r["meas"], r["settings"], E.Raw(r["meas"], 48000, {}), r["results"], r.get("verdict"))["id"]
        prompt = {"text": "Set it.", "head": "set the DAC", "steps": [PLANTED["prompt"][3], PLANTED["file"][3]], "continueLabel": "Done", "n": 1}
        states = [{"page": "dac", "state": PLANTED["record"][2], "run": ids["dc"], "views": False},
                  {"page": "dac", "state": PLANTED["record-da"][2], "run": ids["da"], "views": False},
                  {"page": "thd", "state": PLANTED["fold"][2], "run": ids["thd"], "views": False},
                  {"page": "tvl", "state": PLANTED["view"][2], "run": ids["tvl"]},
                  {"page": "dac", "state": PLANTED["prompt"][2], "prompt": {"prompt": prompt}},
                  {"page": "noise", "state": PLANTED["hover"][2], "run": ids["noise"], "views": False, "plant": {"where": "title", "text": PLANTED["hover"][3]}}]
        with Browser(tmp_path / "b") as b:
            got = [dict(g, kind="planted") for g in _guard_read(b, srv.url + "/", states, [[1440, 900]])]
    finally:
        ctl.shutdown()
        srv.stop()
    bad = guard_findings(got)
    missed = []
    for what, (cls, page, state, s) in PLANTED.items():
        # (each plant is found by its own class's detector alone, and named with its page, state and string)
        assert {c for c, _ in offences(s, "graph" if what == "canvas" else "text")} == {cls}, (what, offences(s))
        hit = [x for x in bad if x.startswith(f"planted/{page} ({state}): {cls}") and repr(s)[1:-1] in x]
        if not hit:
            missed.append((what, page, state, s, [x for x in bad if x.startswith(f"planted/{page} ({state})")][:6]))
    assert not missed, missed
    # (and where each was seen: the hover in a title, the unit as the graph drew it on its canvas)
    assert any("(title)" in x for x in bad if PLANTED["hover"][3] in x)
    assert any("#graph canvas" in x and "'khz'" in x for x in bad)


def test_the_window_s_list_for_stored_words_keeps_a_version_and_the_readability_check_finds_each_new_class(tmp_path):
    """The list that takes clause numbers out of the words a run kept (present.public, and the window's own) takes only
    the numbers earlier releases stored: a version alone in brackets and a figure stay. QA.unreadable finds a bound with
    no figure and a unit with no number, in a card and in a table, and a table's cell past its column, and passes each
    said properly. The self-test's reading of every page fails a page with a run on show and nothing of it read."""
    from app import present as PR
    for t in ("Saved by version (1.0.0)", "version (0.17.1)", "a level (2.83)", "from 1.2.3: words", "(2.0.0)"):
        assert PR.public(t) == t, t
    for t, want in (("the notch (7.3)", "the notch"), ("noise (6.4.4; 7.3) read", "noise read"), ("(it has not been characterised, 7.6)", "(it has not been characterised)")):
        assert PR.public(t) == want, t
    js = """(function () {
      var keep = ['Saved by version (1.0.0)', 'version (0.17.1)', 'a level (2.83)', '(2.0.0)'].map(function (t) { return [t, QA.present.plain(QA.present.public(t))]; });
      var cut = ['the notch (7.3)', "read after 9.2's 50 kHz low-pass", 'x (AES17 6.2.3)'].map(function (t) { return QA.present.plain(QA.present.public(t)); });
      var host = document.getElementById('tiles');
      var card = function (v, u) { return '<div class="pc" style="width: 300px"><div class="trow"><span class="tfig nw"><span class="tval num">' + v + '</span>' + (u ? '<span class="tunit">' + u + '</span>' : '') + '</span></div></div>'; };
      var table = function (cell, w) { return '<table style="table-layout: fixed; width: 200px"><tbody><tr><td style="width: 60px; white-space: nowrap">' + cell + '</td><td>1</td></tr></tbody></table>'; };
      // (a column of its own: two rows, the column's head given)
      var column = function (a, b, head) { return '<table style="width: 300px"><thead><tr><th>Reading</th><th>' + head + '</th></tr></thead><tbody><tr><td>THD</td><td>' + a + '</td></tr><tr><td>Noise</td><td>' + b + '</td></tr></tbody></table>'; };
      var ask = function (html) { var keep = host.innerHTML; host.innerHTML = html; var x = QA.unreadable().filter(function (s) { return /bound|unit and no number|unit with no number|dash before a unit|past its column|cut off by its column/.test(s); }); host.innerHTML = keep; return x; };
      return { keep: keep, cut: cut, sections: QA.present.STORED_SECTIONS, units: QA.units(),
               bound: ask(card('&lt;', 'dB')), boundOk: ask(card('&lt; −120', 'dB')), unit: ask(card('n/a', 'dBV')), unitOk: ask(card('−90.1', 'dBV')),
               cellBound: ask(table('&gt;')), cellUnit: ask(table('dBV')), cellOk: ask(table('&lt; −97 dB')), past: ask(table('a long cell of words held whole −98.3 dBc · 0.0012 %')),
               boundUnit: ask(table('≤ dBV')), boundDash: ask(table('&gt; — dB')), dashUnit: ask(table('— dBV')), dashAlone: ask(table('—')),
               opColumn: ask(column('&lt;', '≤', 'Sign')), unitColumn: ask(column('dBV', 'dB', 'Unit')),
               decor: ask('<table style="table-layout: fixed; width: 200px"><tbody><tr><td style="width: 60px; white-space: nowrap"><span>1 dB</span><div style="width: 300px; height: 2px; background: currentColor"></div></td><td>1</td></tr></tbody></table>'),
               skipped: QA.pageReadRule('thd', 'r0001', false, false), passed: QA.pageReadRule('nmod', null, false, false), read: QA.pageReadRule('thd', 'r0001', true, false),
               four: QA.pageReadRule('fr', null, false, true) };
    })()"""
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert all(a == b for a, b in got["keep"]), got["keep"]
    assert got["cut"] == ["the notch", "read after the 50 kHz low-pass", "x (AES17)"], got["cut"]
    assert got["sections"] == list(PR.STORED_SECTIONS)
    assert got["bound"] and not got["boundOk"] and got["unit"] and not got["unitOk"], got
    assert got["cellBound"] and got["cellUnit"] and not got["cellOk"] and got["past"], got
    # (each new class: one that must be flagged, one that must not)
    assert got["boundUnit"] and got["boundDash"] and got["dashUnit"] and not got["dashAlone"], got
    assert not got["opColumn"] and not got["unitColumn"] and not got["decor"], got
    assert {"dBV", "Hz"} <= set(got["units"]), got["units"]
    # (the self-test's step uses this rule for every page it opens: a page with its run on show and nothing read fails)
    assert got["skipped"] == "thd: run r0001 on show, nothing of it read" and got["passed"] == "skip" and got["read"] == "read"
    assert got["four"] == "fr: no run on show to read"
    st = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "selftest.js").read_text(encoding="utf-8")
    assert "QA.pageReadRule(pg, cur(), false, ANALOGUE_PAGES.indexOf(pg) >= 0)" in st


# == A person's own words never go through the list of clause numbers ======================================================
# Planted in every field a person types or the system names (a project's, a device's, a run's name and note, a recipe's
# name, a DAC's name and what was said of it, a file's name): the window shows each as written, "(4.2)" and "(5.1.3)"
# kept, which the list would take out of the program's own stored prose.
TYPED = "fw (5.1.3) (4.2)"


def test_a_person_s_own_words_pass_through_the_window_untouched(tmp_path):
    import copy
    import gzip
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    with gzip.open(here / "words_wd_dac.json.gz", "rt", encoding="utf-8") as f:
        chk = json.load(f)
    chk = copy.deepcopy(chk)
    d = chk["results"]["dac"]
    d["device"] = dict(d["device"], name="DAC " + TYPED)
    d["record"]["answers"] = dict(d["record"]["answers"], shows="Filter " + TYPED, volume="Vol " + TYPED, shownRate="48 " + TYPED)
    d["record"]["power"] = dict(d["record"]["power"], supply="Supply " + TYPED)
    d["record"]["playback"] = dict(d["record"]["playback"], player="Player " + TYPED)
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.connect()
        ctl.new_project("Bench " + TYPED, {"dut": "device", "device": "Amp " + TYPED})
        ctl.patch_settings({"dac": {"source": "Audio device", "shows": "Now " + TYPED}, "gen": {"signal": "File", "file": "take " + TYPED + ".wav"}})
        ctl.save_recipe({"name": "Recipe " + TYPED, "device": "amp", "steps": [{"name": "Step " + TYPED, "meas": "thd"}]})
        rid = ctl.session.add_run("dac", chk["settings"], E.Raw("dac", 48000, {}), chk["results"], chk.get("verdict"))["id"]
        ctl.set_run_name(rid, "Run " + TYPED)
        ctl.set_note(rid, "Note " + TYPED)
        ctl.open_run(rid)
        js = """(async function () {
          var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
          var out = {};
          for (var pg of ['dac', 'session', 'recipes', 'gen']) {
            document.querySelector('#nav [data-act=nav][data-page="' + pg + '"]').click();
            for (var i = 0; i < 60 && QA.page() !== pg; i++) await sleep(100);
            await sleep(900);
            var e = document.querySelector('[data-act="present-detail"][data-fig="*"]'); if (e && e.getAttribute('aria-expanded') !== 'true') { e.click(); await sleep(500); }
            out[pg] = document.body.innerText + ' ' + Array.prototype.map.call(document.querySelectorAll('[title], [data-tip], input'), function (x) { return (x.getAttribute('title') || '') + ' ' + (x.getAttribute('data-tip') || '') + ' ' + (x.value || ''); }).join(' ');
          }
          return out;
        })()"""
        with Browser(tmp_path / "b") as b:
            got = b.run(srv.url + "/", 1440, 900, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)", [{"eval": js}], timeout=300)[0]
    finally:
        ctl.shutdown()
        srv.stop()
    every = " ".join(got.values())
    for what in ("Bench", "Amp", "DAC", "Filter", "Vol", "48", "Supply", "Player", "Now", "Run", "Note", "Recipe", "take"):
        assert f"{what} {TYPED}" in every, (what, [x for x in got if what in got[x]])


def test_the_program_and_the_window_take_the_same_numbers_out_of_stored_words():
    """One table (tests/fixtures/present/public_cases.json: a stored sentence, then the words shown), every rule of the
    list with a case and the words that must survive with theirs, run through present.public and the window's
    P.public alike: the two give the same words for every case."""
    import shutil
    import subprocess
    from app import present as PR
    from dac import names as NM
    cases = json.loads((Path(__file__).resolve().parent / "fixtures" / "present" / "public_cases.json").read_text(encoding="utf-8"))
    assert len(cases) >= 40
    for stored, shown in cases:
        # (the window's P.public says the producer's "cannot tell" in its word too, as dac.names.said_words does where the
        # program says a check's words; present.public never does, a verdict's word being a field programs read)
        assert NM.said_words(PR.public(stored)) == shown, (stored, PR.public(stored), shown)
    if not shutil.which("node"):
        pytest.skip("node is needed to run the window's words")
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {}, ui: {}, server: {}}, settings: () => ({}), on: () => {},"
           " infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x};\n" + js
           + "\nconsole.log(JSON.stringify(" + json.dumps([c[0] for c in cases]) + ".map(QA.present.public)));")
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    bad = [(c[0], g, c[1]) for c, g in zip(cases, got) if g != c[1]]
    assert not bad, bad
    # (and the window's own figure words: a low-pass's frequency and a figure before its unit stay)
    src2 = src.rsplit("\nconsole.log", 1)[0] + "\nconsole.log(JSON.stringify(['low-pass of 12.5 kHz', 'the low-pass of 30 dB per octave of 9.2', 'the 12.5 kHz tone'].map((t) => QA.present.checkPlain(QA.present.plain(t)))));"
    p = subprocess.run(["node", "-e", src2], capture_output=True, text=True, timeout=60)
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["low-pass of 12.5 kHz", "the low-pass of 30 dB per octave", "the 12.5 kHz tone"], p.stdout


def test_the_window_s_tables_of_names_are_the_program_s():
    """The window's names for a check (P.CHECK_NAMES) and for a part a DAC run plays (P.PART_WORDS) are the program's
    own (dac.names.CHECKS through FAMILIES; app.dacsource._SIMPLE_PART_WORDS), and a tone's code is said in the run's
    own figures: with a maximum input level of −3 dBFS, "t1" played at −4 dBFS."""
    import shutil
    import subprocess
    from app import dacsource as DS
    from dac import names as NM
    if not shutil.which("node"):
        pytest.skip("node is needed to run the window's words")
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {}, ui: {}, server: {}}, settings: () => ({}), on: () => {},"
           " infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x};\n" + js
           + "\nconsole.log(JSON.stringify([QA.present.CHECK_NAMES, QA.present.PART_WORDS, QA.present.codeWords('read on t1 and t60; at lvl:-20', -3),"
             " QA.present.codeWords('read on t1'), QA.present.codeWords('the record of sigmod: block 4; dsd:lvl:3.1'),"
             " QA.present.plain('In this run, confirmed: level; failed: continuity.'), QA.present.checkNames('Continuity failed: Continuity: left: a splice')]));")
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    names, parts, l1, nol1, part, run, flag = json.loads(p.stdout.strip().splitlines()[-1])
    want = {k: NM.FAMILIES[v][0] for k, v in NM.CHECKS.items() if v in NM.FAMILIES}
    want["lock and switching"] = NM.FAMILIES["dsdlock"][0]
    assert names == want
    assert parts == DS._SIMPLE_PART_WORDS
    assert l1 == "read on −4 dBFS and −63 dBFS; at −23 dBFS", l1
    assert nol1 == "read on 1 dB under the maximum input level", nol1
    assert part == "the record of the signal modulation noise: block 4; +3.1 dB SA-CD", part
    assert run == "In this run, confirmed: Output level vs maker and past runs; failed: Stream continuity.", run
    assert flag == "Stream continuity failed: left: a splice", flag


def test_one_band_per_reading_wherever_the_window_says_it():
    """A band a DAC run kept as reaching 100 kHz is said to the capture's reach with the run's results (as the page's
    own words, present._reach_named), and from its lower edge up where they are not to hand (a run in the history);
    the stream's own figure keeps its band."""
    import shutil
    import subprocess
    from app import present as PR
    if not shutil.which("node"):
        pytest.skip("node is needed to run the window's words")
    res = {"dac": {"record": {"capture": {"nominalHz": 192000}}}}
    t = "Ultrasonic noise, 40 kHz to 100 kHz, the modulator fed zero; the stream's own 40 to 100 kHz, whole: −40 dB"
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {}, ui: {}, server: {}}, settings: () => ({}), on: () => {},"
           " infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x, sig: (v, n) => String(+v.toPrecision(n))};\n" + js
           + f"\nconsole.log(JSON.stringify([QA.present.reach({json.dumps(t)}, {json.dumps(res)}), QA.present.reach({json.dumps(t)}, null)]));")
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    shown, history = json.loads(p.stdout.strip().splitlines()[-1])
    page = PR._reach_named({"t": t}, res)["t"]
    assert shown == page == "Ultrasonic noise, 40 kHz to 86.4 kHz, the modulator fed zero; the stream's own 40 to 100 kHz, whole: −40 dB", (shown, page)
    assert history == "Ultrasonic noise, above 40 kHz, the modulator fed zero; the stream's own 40 to 100 kHz, whole: −40 dB", history



def test_the_window_s_other_passes_keep_figures_and_a_person_s_words_by_one_table():
    """tests/fixtures/present/window_cases.json: the window's plain, checkPlain, codeWords and named passes, each case a
    stored sentence and the words shown; a figure is never cut into ("−20.0 dB re L1"), and a person's words inside a
    sentence (the run's own names: "DAC (5.1.3)", "15.2's driver") are set aside in each pass. The program's own pass,
    present.public, sets the same words aside (typed_words), tested beside it."""
    import shutil
    import subprocess
    from app import present as PR
    if not shutil.which("node"):
        pytest.skip("node is needed to run the window's words")
    cases = json.loads((Path(__file__).resolve().parent / "fixtures" / "present" / "window_cases.json").read_text(encoding="utf-8"))
    typed = ["DAC (5.1.3)", "15.2's driver"]
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {tvf: {present: {typed: " + json.dumps(typed) + "}}}, ui: {},"
           " server: {settings: {}, runs: []}}, settings: () => ({}), on: () => {}, infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x};\n" + js
           + "\nconst of0 = QA.present.of; QA.present.of = () => ({source: 'dac', stimuli: [{id: '-1', name: '−1 dBFS'}], parts: []});"
           + "\nconsole.log(JSON.stringify(" + json.dumps(cases) + ".map((c) => c[0] === 'named' ? QA.present.named('tvf', c[1])"
           " : c[0] === 'codeWords' ? QA.present.codeWords(c[1], c.length > 3 ? c[3] : null) : QA.present[c[0]](c[1]))));")
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    bad = [(c, g) for c, g in zip(cases, got) if g != c[2]]
    assert not bad, bad
    # (the program's own pass: the same words set aside, from the run's record and name)
    token = PR._TYPED_NOW.set(tuple(typed))
    try:
        for c in cases:
            if c[0] == "public":
                assert PR._set_aside(c[1], PR.public) == c[2], c
        assert PR._set_aside("check DAC (5.1.3), its cable (7.3)", PR.public) == "check DAC (5.1.3), its cable"
    finally:
        PR._TYPED_NOW.reset(token)
    assert PR.typed_words({"dac": {"device": {"name": "DAC (5.1.3)"}, "record": {"answers": {"shows": "Filter 40 kHz to 100 kHz"}}}},
                          {"name": "15.2's driver"}) == [
        # (each also as the program writes it inside a sentence, its first letter lower-cased)
        "Filter 40 kHz to 100 kHz", "filter 40 kHz to 100 kHz", "15.2's driver", "DAC (5.1.3)", "dAC (5.1.3)"]


def test_an_old_run_s_history_card_says_the_dac_from_what_the_run_holds():
    """A run kept before the runs list said `dac` (an old DAC run of Level & distortion, nothing named): its card says
    "the DAC" from its own results, whether they are given bare or in the page's entry that holds them; an analogue
    run of the same page "loopback"; an older entry not shown, nothing."""
    import gzip
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node is needed to run the window's words")
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    old = json.loads((here / "dac_thd_old_series.json").read_text(encoding="utf-8"))
    with gzip.open(here / "words_wa_thd.json.gz", "rt", encoding="utf-8") as f:
        ana = json.load(f)
    entry = {"id": "r0001", "meas": "thd", "dut": "none"}
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {}, ui: {}, server: {}}, settings: () => ({}), on: () => {},"
           " infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x};\n" + js
           + f"\nconst e = {json.dumps(entry)}, dac = {json.dumps({'dac': {k: old['results']['dac'][k] for k in ('route', 'format') if k in old['results']['dac']}})}, ana = {json.dumps({'summary': ana['results'].get('summary')})};"
           + "\nconsole.log(JSON.stringify([QA.present.runDac(e, {runId: 'r0001', results: dac}), QA.present.runDac(e, dac),"
             " QA.present.runDac(e, {runId: 'r0001', results: ana}), QA.present.runDac(e, null), QA.present.runDac(Object.assign({}, e, {meas: 'pop'}), null)]));")
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    assert "dac" in old["results"]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == [True, True, False, None, False]


def test_the_closing_patch_keeps_what_programs_read_and_says_each_thing_truly():
    """0.17.1's closing patch: what a program reads is as 0.17.0 gave it (an old clipped check's id and `kept`, a file
    header's start and edge), and the words say truly what each figure is (a DSD tone's level in dB SA-CD, a PCM level
    sweep's axis from the maximum input level, a view of harmonics named so, a band's lower edge, a check whose name
    says its fault, the output at full scale with its unit)."""
    import gzip
    import sys as _sys
    from app import dacsource as DS
    from app import dacviews as DV
    from app import present as PR
    _sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_present_pages import got_of
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    assert DS.part_words("dsd:t20") == "Tone at −20 dB SA-CD" and DS.part_words("t20") == "Tone at −20 dB"
    # (an old check kept with no id, "The input clipped…": its id and kept as 0.17.0 gave them, its name only said so)
    r = json.loads((here / "analogue_thd_clipped.json").read_text(encoding="utf-8"))
    ks = [k for k in PR.present("thd", got_of(r)).get("checks") or [] if str((k.get("evidence") or {}).get("words") or "").startswith("The input clipped")]
    assert ks and all(k["id"].startswith("check:") and k["kept"] is False and k["name"] == "Input clipped" for k in ks), ks
    # (a file header in /readings: where its signal starts and its pilot's edge, as figures)
    w = DV._header_words({"reads": {"L": {"number": 3, "startExact": 12345.678, "edgeErrorS": 2.1e-6}}})
    assert "capture frame 12345.678" in w and "2.1 µs" in w, w
    # (a PCM level sweep with a maximum input level of −3 dBFS: its axis the code's level, named for what it is)
    with gzip.open(here / "words_wc_tvl.json.gz", "rt", encoding="utf-8") as f:
        t = json.load(f)
    t["results"]["dac"]["l1Dbfs"] = -3.0
    st = PR.present("tvl", got_of(t))["steps"]
    assert st["unit"] == "dB from the maximum input level" and st["axis"][1] == -5.0 and st["said"][1] == "−8 dBFS", (st["unit"], st["axis"][:2], st["said"][:2])
    with gzip.open(here / "words_ws_tvl.json.gz", "rt", encoding="utf-8") as f:
        d = json.load(f)
    p = PR.present("tvl", got_of(d))
    assert p["steps"]["unit"] == "dB SA-CD" and "Harmonics vs level, in dBc" in [v["name"] for v in p["views"]]
    # (the remainder's low-pass, the output at full scale with its unit, a clipped reading's notice)
    assert "remainder through the low-pass, its band from 20 Hz" in (Path(__file__).resolve().parents[1] / "app" / "dacviews.py").read_text(encoding="utf-8")
    assert DV._flat({"gainDbVfs": 6.02, "l2VByChannel": {"L": 2.0}}) == "output at full scale: 6.02 dBV; L2 by channel (L: 2 V)"
    assert {"runclip", "sweepclip"} <= PR.FAULT_SAID


def test_a_column_head_s_text_leaves_out_its_sort_arrow_alone():
    """The sort arrow beside a sortable head is the one mark left out of the head's name (its class, sort-mark): any
    other hidden word stays in, so a word hidden from a screen reader can't slip past the names guard."""
    src = Path(__file__).read_text(encoding="utf-8").split("def test_a_column_head_s_text_leaves_out")[0]     # (the collector, above)
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "k.querySelectorAll('.sort-mark')" in src and "querySelectorAll('[aria-hidden" not in src
    assert '<span class="sort-mark" aria-hidden="true">' in js


def test_the_words_guard_takes_its_retired_phrases_from_the_list_and_finds_each():
    """The words guard's retired phrases are the list's (app/ui/terms.json, "retiredPhrases"), not a second list of its
    own: each one is found in a sentence that does not say it is an earlier version's, a word's pattern too, and a
    phrase planted on the list is found by the guard read from it."""
    from app import terms as TM
    xs = TM.load()["retiredPhrases"]
    # (0.32.0: five more, the Waterfall and Burst decay views and their four settings, taken out: "Burst decay" finds
    # "Burst decay length" too)
    # (0.33.0: six more, the Impulse gate and Gate length, and a loudspeaker driver's parameters with the three settings
    # they were typed in)
    assert RETIRED == tuple(x["text"] for x in xs if x.get("text")) and len(RETIRED) == 30
    for r in RETIRED:
        assert ("retired", r) in offences("Press " + r + " now"), r
        assert not offences("Earlier versions said " + r.rstrip("<'") + ".") or r in ("Withdraw<", "on the jig'"), r
    for w in ("the run on show here", "the tiles above"):
        assert [c for c, _ in offences(w)] == ["retired"], w
    planted = dict(TM.load(), retiredPhrases=xs + [{"text": "Gizmo strip", "reason": "planted"}])
    import unittest.mock as M
    with M.patch.object(TM, "load", return_value=planted):
        got, _ = _retired_phrases()
    assert "Gizmo strip" in got
