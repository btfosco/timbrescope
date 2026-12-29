"""The start page, the sheets (dialogs) and the Guide read against docs/ui-rules.md, in a rendering browser (tests/browser.py):

- rule 8: the start page and every sheet hold exactly one filled button, the main action; a choice made in segmented buttons is
  filled too, but it is a choice. The hookup confirmation is left out by name (NOT_BY_THE_RULE);
- rule 2: two to four choices are segmented buttons, five or more a pulldown, and none is a radio button; a label of the report's
  sheet stands at the left of its control;
- no label on the start page, in a sheet or in the Guide's panel ends in "…", and nothing there is cut or drawn over its box;
- the Guide: a table of two columns is drawn in two, the heading of a search counts the lines of its list, and no topic uses
  "kept" for saved, "tiles" for cards, a path in place of a name, or a title that ends in "…"."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a11y_tree as T  # noqa: E402
from app import characterise as CH  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from browser import Browser, need_browser  # noqa: E402
from test_charcard import _base, _confirm, _put  # noqa: E402
from test_characterise_kept import _full  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "app" / "ui"
HELP = json.loads((UI / "help.json").read_text(encoding="utf-8"))

# the sheets that rule 8 does not apply to, each with its reason
NOT_BY_THE_RULE = {"hookupSheet": "the hookup confirmation is a safety check: tests/test_hookup_sheet.py compares its markup with the one of 0.57.0"}
# every function that draws a sheet, and the states below that open it
SHEETS = {"reportSheet": ["report", "report_pulldown", "report_selected"], "projectsSheet": ["projects", "projects_ticked", "projects_delete", "projects_open"],
          "importedSheet": ["imported", "imported_none"], "xferSheet": ["export", "import"], "quitSheet": ["quit"],
          "charSheet": ["characterise", "characterise_level", "characterise_none"], "charReadoutSheet": ["readout"], "c384Sheet": ["c384"]}

LIB = r"""
const sl = (ms) => new Promise((r) => setTimeout(r, ms)), $ = (s, r) => (r || document).querySelector(s), $$ = (s, r) => Array.prototype.slice.call((r || document).querySelectorAll(s));
const until = async (f) => { for (let i = 0; i < 100; i++) { const v = f(); if (v) return v; await sl(60); } throw new Error('never: ' + f); };
const draw = async () => { QA.render(); QA.renderNow(); await sl(80); QA.renderNow(); };
const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
const rgb = (v) => { const d = document.createElement('i'); d.style.color = v; $('#app').appendChild(d); const c = getComputedStyle(d).color; d.remove(); return c; };
const txt = (e) => (e.textContent || '').replace(/\s+/g, ' ').trim();
const look = (scope) => {
  const fills = [rgb('var(--accent-fill)'), rgb('var(--danger-fill)')], root = $(scope), all = $$('*', root).filter(vis);
  const isChoice = (b) => b.getAttribute('role') === 'radio' || b.hasAttribute('aria-pressed');
  const box = $('.dialog, .cr-sheet', root) || root, q = box.getBoundingClientRect();
  return {
    // (a main action that is greyed is one all the same: known by its class)
    filled: $$('button', root).filter(vis).filter((b) => !isChoice(b) && (b.matches('.primary, .run') || fills.indexOf(getComputedStyle(b).backgroundColor) >= 0)).map(txt),
    radios: $$('input[type=radio]', root).length,
    groups: $$('[role=radiogroup]', root).filter(vis).map((g) => [g.getAttribute('aria-label') || g.className, $$('[role=radio]', g).length, !!g.closest('.char-levels, .char-level') || g.matches('.char-levels, .char-level')]),
    pulldowns: $$('select', root).filter(vis).map((g) => [g.getAttribute('aria-label') || g.id, g.options.length]),
    dots: $$('button, label, h1, h2, h3, option, summary, [placeholder], [aria-label]', root).reduce((o, e) => o.concat([txt(e), e.getAttribute('placeholder') || '', e.getAttribute('aria-label') || '']), []).filter((x) => /(…|\.\.\.)$/.test(x)),
    cut: all.filter((e) => !e.closest('.sr') && Array.prototype.some.call(e.childNodes, (n) => n.nodeType === 3 && n.textContent.trim()) && getComputedStyle(e).display !== 'inline' && getComputedStyle(e).textOverflow !== 'ellipsis' && e.clientWidth && e.scrollWidth > e.clientWidth + 1).map(txt),
    over: all.filter((e) => !e.closest('.table-scroll, svg, .sr')).filter((e) => { const x = e.getBoundingClientRect(); return x.right > q.right + 1 || x.left < q.left - 1; }).map((e) => e.tagName + ' ' + txt(e).slice(0, 40)),
    errors: QA.errors };
};
"""
NO_PROJECT = "!!(window.QA && QA.S && QA.S.server && document.querySelector('#welcome .welcome') && QA.S.char)"
CLEAN = "Object.assign(QA.S.ui, { projects: null, charSheet: null, charView: null, c384Open: false, creator: null, topic: null, wName: '', wHow: null, wSeq: null, wKind: null, wWired: null }); "
AMP = "QA.S.server.recipes.find((r) => /^amp-/.test(r.id)).id"
NAMED = "QA.S.ui.wName = 'New amplifier'; "
START = {
    "nothing": ("", "Create the project"), "named": (NAMED, "Create the project"),
    "sequence": (NAMED + "Object.assign(QA.S.ui, { wHow: 'sequence', wSeq: 'existing', wKind: %s });" % AMP, "Create the project"),
    "custom": (NAMED + "Object.assign(QA.S.ui, { wHow: 'sequence', wSeq: 'custom' });", "Create the project"),
    "complete": (NAMED + "QA.S.ui.wHow = 'manual'; await draw(); $('[data-act=new-wiring][data-v=Balanced]').click();", "Create the project"),
}
BROWSE = "$('[data-act=projects-browse]').click(); await until(() => $('#sheet .prow')); "
V384 = {"connected": True, "available": False, "case": "failed", "words": "Its 384 kHz check failed", "why": "", "checkedAt": None, "notMeasured": ["The response from 86 to 173 kHz."],
        "figureHints": {}, "parts": [{"key": "quiet", "name": "Part 1 of 2 (nothing playing)", "hint": "", "state": "failed", "made": "2026-12-16T10:00:00Z", "firmware": 60, "notes": [], "rows": []}]}
OUTSIDE = {
    "projects": (BROWSE, "Open"),
    "projects_ticked": (BROWSE + "$('#sheet .prow input:not(:disabled)').click();", "Open"),
    "projects_delete": (BROWSE + "$('#sheet .prow input:not(:disabled)').click(); await draw(); $('[data-act=projects-delete]').click();", "Open"),
    "quit": ("QA.S.server = Object.assign({}, QA.S.server, { quitAsk: { question: 'A measurement is running. Quit anyway?' } });", "Keep running"),
    "characterise": ("await QA.actions['char-open']({ dataset: { wiring: 'unbalanced' } });", "Start"),
    "characterise_level": ("await QA.actions['char-open']({ dataset: { wiring: 'balanced' } }); await draw(); $('[data-act=char-level]').click();", "Start"),
    "characterise_none": ("await QA.actions['char-open']({ dataset: {} }); QA.S.char = Object.assign({}, QA.S.char, { sheet: null, words: 'Connect the analyzer first.' });", "Close"),
    "readout": ("await QA.actions['char-view']({ dataset: { wiring: 'unbalanced' } });", "Close"),
    "c384": ("QA.S.c384 = %s; QA.S.ui.c384Open = true;" % json.dumps(V384), "Close"),
}
IN_PROJECT = "!!(window.QA && QA.S && QA.S.server && QA.S.results && document.querySelector('#nav [data-page=thd]'))"
RESET = ("Object.assign(QA.S.ui, { guide: false, topic: null, report: null, sheet: null, xfer: null, projects: null, imported: null, explain: false, guideFind: '', guideAll: false }); if (QA.S.ui.creator) QA.creator.close(); "
         "const nav = async (p) => { $('#nav [data-act=nav][data-page=' + p + ']').click(); await until(() => QA.page() === p); await draw(); }; if (QA.page() !== 'thd') await nav('thd'); ")
REPORT = "$('#titlebar [data-act=report-open]').click(); await draw(); "
EDITOR = "await nav('recipes'); $('[data-act=creator-open]').click(); await until(() => $('#creator .cr-sheet')); await draw(); "
INSIDE = {
    "report": (REPORT, "Make the report"),
    "report_pulldown": (REPORT + "Object.assign(QA.S.ui.report, { recipeRun: 'S003', nRun: 5, scope: 'recipeRun', series: 'x', rounds: 3, nSeries: 15 });", "Make the report"),
    "report_selected": (REPORT + "$('#sheet [data-act=rs-set][data-k=scope][data-v=pick]').click();", "Make the report"),
    "projects_open": ("await nav('session'); " + BROWSE, "Open"),
    "export": ("await nav('session'); $('[data-act=xfer-export]').click();", "Export"),
    "import": ("QA.S.ui.xfer = { mode: 'import', path: '/x', from: 'Bench A.qa403runs', list: QA.runs().slice(), pick: {} }; QA.S.ui.xfer.pick[QA.runs()[0].id] = true;", "Import 1 run"),
    "imported": ("QA.S.ui.imported = { changed: 12, also: ['weighting curve'], ignored: ['DUT name'] };", "Close"),
    "imported_none": ("QA.S.ui.imported = { changed: 0, also: [], ignored: [] };", "Close"),
}
CREATOR = {"editor": (EDITOR, "Save the sequence"),
           "editor_name_taken": (EDITOR + "QA.S.ui.creator.ask = { kind: 'taken', by: 'name', name: 'My sequence', file: 'my-sequence.json' };", "Save the sequence")}


def drawn(b, url, ready, before, states, scope, size=(1440, 900), ret="look(%s)"):
    """What each state shows, {name: look}."""
    out = {}
    for name, (js, _main) in states.items():
        out[name] = b.run(url, *size, ready, [{"eval": "(async () => { " + LIB + before + "await draw(); " + js + " await draw(); return " + ret % json.dumps(scope) + "; })()"}], timeout=120)[0]
    return out


@pytest.fixture(scope="module")
def outside(tmp_path_factory):
    """With no project open: the start page, its sheets, and the start page while a characterisation waits for the person."""
    tmp = tmp_path_factory.mktemp("rules_last")
    ctl = Controller(Store(tmp / "Projects", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.patch_settings({"analyzer": {"settle": 0.1}})
        ctl.connect()
        for name in ("Line stage", "Power amplifier"):
            ctl.new_project(name, {"dut": "none"})
        ctl.close_project()
        serial = ctl.qa.info.serial
        for rate in (48000, 96000, 192000):
            CH.keep(ctl.store, rate, "unbalanced", _full(rate=rate), unit=serial)
        _put(ctl, serial, [_base(48000, "unbalanced")])
        with Browser(tmp / "b") as b:
            url = srv.url + "/"
            got = {"start": drawn(b, url, NO_PROJECT, CLEAN, START, "#welcome"), "sheets": drawn(b, url, NO_PROJECT, CLEAN, OUTSIDE, "#sheet")}
            job = ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl))
            assert job
            got["waiting"] = drawn(b, url, NO_PROJECT, CLEAN, {"waiting": ("await until(() => $('#welcome .banner.wait'));", "")}, "#welcome")["waiting"]
        yield got
    finally:
        ctl.shutdown()
        srv.stop()


@pytest.fixture(scope="module")
def inside(tmp_path_factory):
    """With a project open: its sheets, the sequence editor and the Guide's panel."""
    tmp = tmp_path_factory.mktemp("rules_last_in")
    ctl, srv, _runs, _empty, _path = T.serve(tmp, "an")
    try:
        with Browser(tmp / "b") as b:
            url = srv.url + "/"
            got = {"sheets": drawn(b, url, IN_PROJECT, RESET, INSIDE, "#sheet"), "creator": drawn(b, url, IN_PROJECT, RESET, CREATOR, "#creator")}
            got["rows"] = drawn(b, url, IN_PROJECT, RESET, {"r": INSIDE["report"]}, "#sheet .rs-card > .row", ret="""$$(%s).map((r) => { const a = r.children[0].getBoundingClientRect(), c = r.children[1].getBoundingClientRect(); return [txt(r.children[0]), a.right <= c.left + 1, Math.round(c.left)]; })""")["r"]
            topics = {k: ("QA.S.ui.guide = true; await draw(); QA.openTopic('%s');" % k, "") for k in ("glossary", "hb_trouble", "tutorial")}
            panel = dict(topics, guide=("QA.S.ui.guide = true;", ""), search=("QA.S.ui.guide = true; QA.S.ui.guideFind = 'noise';", ""), every=("QA.S.ui.guide = true; QA.S.ui.guideAll = true;", ""))
            got["guide"] = {size: drawn(b, url, IN_PROJECT, RESET, panel, "#guide", size) for size in ((1440, 900), (1280, 800), (1024, 768))}
            got["table"] = drawn(b, url, IN_PROJECT, RESET, topics, "#guide .hb-row", ret="$$(%s).slice(0, 3).map((r) => [r.children.length, getComputedStyle(r).gridTemplateColumns.split(' ').length])")
            got["found"] = drawn(b, url, IN_PROJECT, RESET, {"f": panel["search"]}, "#guide", ret="[$('.ghead', $(%s)).textContent, $$('#guide .guide-hits [data-topic]').length]")["f"]
            got["all"] = drawn(b, url, IN_PROJECT, RESET, {"a": ("QA.S.ui.guide = true; QA.S.ui.guideFind = 'zebra'; await draw(); $('[data-act=guide-all]').click();", "")}, "#guide", ret="[$('#guideFind').value, $$(%s + ' .guide-hits [data-topic]').length]")["a"]
        yield got
    finally:
        ctl.shutdown()
        srv.stop()


def wrong_filled(got, states):
    return {k: v["filled"] for k, v in got.items() if v["filled"] != [states[k][1]]}


@need_browser
def test_the_start_page_has_one_filled_button(outside):
    assert not wrong_filled(outside["start"], START)
    # (while a characterisation waits for the person, what continues it is the main action, and Create the project is plain)
    waiting = outside["waiting"]["filled"]
    assert len(waiting) == 1 and waiting != ["Create the project"], waiting


@need_browser
def test_every_sheet_has_one_filled_button(outside, inside):
    assert not wrong_filled(outside["sheets"], OUTSIDE)
    assert not wrong_filled(inside["sheets"], INSIDE)
    assert not wrong_filled(inside["creator"], CREATOR)


def test_every_sheet_of_the_window_is_on_the_list():
    js = (UI / "js" / "pages.js").read_text(encoding="utf-8") + (UI / "js" / "panels.js").read_text(encoding="utf-8")
    drawn_by = set(re.findall(r"(?:function |QA\.)(\w+Sheet)(?:\(\w*\) \{| = \(\) => \{)", js))
    assert drawn_by == set(SHEETS), drawn_by ^ set(SHEETS)
    assert {x for v in SHEETS.values() for x in v} == set(OUTSIDE) | set(INSIDE)
    # (every dialog's markup is in one of those, or is the hookup confirmation's)
    assert js.count('class="dialog hookup-dialog"') == 2 and set(NOT_BY_THE_RULE) == {"hookupSheet"}


@need_browser
def test_a_choice_has_the_form_its_number_of_choices_gives_it(outside, inside):
    looks = {**outside["start"], **outside["sheets"], **inside["sheets"]}
    assert not {k: v["radios"] for k, v in looks.items() if v["radios"]}
    # (the levels of a characterisation are cards: each shows the figures that it is chosen by, docs/ui-rules.md, rule 2)
    assert not {k: g for k, v in looks.items() for g in v["groups"] if not 2 <= g[1] <= 4 and not g[2]}
    assert not {k: s for k, v in inside["sheets"].items() for s in v["pulldowns"] if s[1] < 5}
    assert [s for s in inside["sheets"]["report_pulldown"]["pulldowns"] if s[0] == "Runs"], "six choices of runs are a pulldown"
    rows = inside["rows"]
    assert len(rows) == 7 and all(r[1] for r in rows) and len({r[2] for r in rows}) == 1, rows


@need_browser
def test_no_label_ends_in_dots_and_nothing_is_cut(outside, inside):
    looks = {**{"start " + k: v for k, v in outside["start"].items()}, **outside["sheets"], **inside["sheets"],
             **{f"{k} at {size[0]}": v for size, g in inside["guide"].items() for k, v in g.items()}}
    for what in ("dots", "cut", "over", "errors"):
        assert not {k: v[what] for k, v in looks.items() if v[what]}, what


@need_browser
def test_the_guide_s_tables_search_and_list(inside):
    assert inside["table"]["glossary"] == [[2, 2]] * 3 and inside["table"]["hb_trouble"] == [[3, 3]] * 3
    head, n = inside["found"]
    assert n > 40 and head == f"{n} topics with “noise”", (head, n)
    # (All topics lists them all, also with something in the search box, which it empties)
    assert inside["all"][0] == "" and inside["all"][1] > 400, inside["all"]


# where "kept" is not "saved": what an output or a rating does, and the name of a check
KEPT = {"run": "a tone kept playing", "load_rating": "what a limit does", "st_regulate": "what a limit does", "st_approach": "what a limit does",
        "check_lost": "the name of a check", "check_rangekept": "one range for a whole sweep",
        "check_retake": "the words of dac/names.py", "check_louder": "the words of dac/names.py"}


def test_the_guide_s_words():
    def words(x):
        return [x] if isinstance(x, str) else [w for y in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else []) for w in words(y)]
    topics, bad = HELP["topics"], []
    for key, topic in topics.items():
        for text in words(topic):
            for name, pattern in (("kept", r"\bkept\b"), ("tiles", r"(?i)\btiles?\b"), ("a path", r"~/|/Users/|\bDocuments/"), ("a clause's number", r"\bclause \d")):
                if re.search(pattern, text) and not (name == "kept" and key in KEPT):
                    bad.append((key, name, text[:80]))
        if topic["title"].endswith("…"):
            bad.append((key, "dots", topic["title"]))
    assert not bad
    assert all(any("kept" in w for w in words(topics[k])) for k in KEPT), "an exception that is no longer one"
    assert not [e for e in HELP["explain"] if re.search(r"\bkept\b|\btiles?\b|…$", e[0])]


def test_rule_8_is_written_for_every_window():
    doc = (ROOT / "docs" / "ui-rules.md").read_text(encoding="utf-8")
    later = doc[doc.index("## Decided, not built yet"):]
    assert "filled" not in later
    assert "**One filled button** in every window" in doc and "test_ui_rules_last.py" in doc
