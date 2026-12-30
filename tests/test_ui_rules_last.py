"""The start page, the sheets (dialogs) and the Guide read against docs/ui-rules.md, in a rendering browser (tests/browser.py):

- rule 8: of the buttons that a person can press (not those behind an open sheet), exactly one is filled, on the start page, with
  each sheet open and in each question of the sequence editor: the main action. A choice made in segmented buttons is filled too, but
  it is a choice. The Stop in the bar is filled as well while something runs. The hookup confirmation is left out by name
  (NOT_BY_THE_RULE);
- rule 2: two to four choices are segmented buttons, five or more a pulldown, and none is a radio button; a label of the report's
  sheet stands at the left of its control, and the line that says what a choice does is read with it;
- no label on the start page, in a sheet or in the Guide's panel ends in "…", and nothing there is cut or drawn over its box;
- the Guide: a table of two columns is drawn in two, the heading of a search counts the lines of its list, All topics is pressed
  only while it lists them all, a line for several topics of one title opens the page's own, and no topic uses "kept" for saved,
  "tiles" for cards, a path in place of a name, or a title that ends in "…"."""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a11y_tree as T  # noqa: E402
import older_sequence  # noqa: E402
from app import characterise as CH  # noqa: E402
from app import engine as E  # noqa: E402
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
SHEETS = {"reportSheet": ["report", "report_five", "report_pulldown", "report_selected"], "projectsSheet": ["projects", "projects_ticked", "projects_delete", "projects_open"],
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
  // (a choice is a segmented button in its group; any other button counts, a pressed one too)
  const isChoice = (b) => b.getAttribute('role') === 'radio' && !!b.closest('[role=radiogroup]');
  // (what a person can press: not what is behind an open sheet. A main action that is greyed is one all the same: known by its class)
  const filled = $$('button').filter(vis).filter((b) => !b.closest('[inert]') && !isChoice(b) && (b.matches('.primary, .run') || fills.indexOf(getComputedStyle(b).backgroundColor) >= 0));
  const box = $('.dialog, .cr-sheet', root) || root, q = box.getBoundingClientRect();
  return {
    filled: filled.filter((b) => !b.closest('#bar')).map(txt), bar: filled.filter((b) => b.closest('#bar')).map(txt),
    prompt: !!$('#welcome .banner.wait'), job: (QA.S.server.job || {}).state || '', focus: ((document.activeElement || {}).dataset || {}).act || '',
    red: $$('.cr-ask button', root).filter((b) => getComputedStyle(b).color === rgb('var(--danger)')).map(txt),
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
# the start page while a characterisation waits for the person: (what the window has, whether its prompt is on the page)
WAITING = {"shown": ("await until(() => $('#welcome .banner.wait'));", True),
           "figures_not_loaded": ("QA.S.char = null;", False),
           "disconnected": ("QA.S.char = Object.assign({}, QA.S.char, { connected: false, words: 'No analyzer is connected.' });", False)}
# ... and once it has ended (cancelled: the job itself; the two others: the window given that ending)
ENDED = {"cancelled": ("await until(() => QA.S.server.job && QA.S.server.job.state === 'cancelled');", ""),
         "failed": ("QA.S.server = Object.assign({}, QA.S.server, { job: Object.assign({}, QA.S.server.job, { state: 'failed', error: 'The analyzer was disconnected.' }) });", ""),
         "done": ("QA.S.server = Object.assign({}, QA.S.server, { job: Object.assign({}, QA.S.server.job, { state: 'done', error: null }) });", "")}
IN_PROJECT = "!!(window.QA && QA.S && QA.S.server && QA.S.results && document.querySelector('#nav [data-page=thd]'))"
RESET = ("Object.assign(QA.S.ui, { guide: false, topic: null, report: null, sheet: null, xfer: null, projects: null, imported: null, explain: false, guideFind: '', guideAll: false }); if (QA.S.ui.creator) QA.creator.close(); "
         "const nav = async (p) => { $('#nav [data-act=nav][data-page=' + p + ']').click(); await until(() => QA.page() === p); await draw(); }; if (QA.page() !== 'thd') await nav('thd'); ")
REPORT = "$('#titlebar [data-act=report-open]').click(); await draw(); "
EDITOR = "await nav('recipes'); $('[data-act=creator-open]').click(); await until(() => $('#creator .cr-sheet')); await draw(); "
INSIDE = {
    "report": (REPORT, "Make the report"),
    "report_five": (REPORT + "Object.assign(QA.S.ui.report, { recipeRun: 'S003', nRun: 5, scope: 'recipeRun' });", "Make the report"),
    "report_pulldown": (REPORT + "Object.assign(QA.S.ui.report, { recipeRun: 'S003', nRun: 5, scope: 'recipeRun', series: 'x', rounds: 3, nSeries: 15 });", "Make the report"),
    "report_selected": (REPORT + "$('#sheet [data-act=rs-set][data-k=scope][data-v=pick]').click();", "Make the report"),
    "projects_open": ("await nav('session'); " + BROWSE, "Open"),
    "export": ("await nav('session'); $('[data-act=xfer-export]').click();", "Export"),
    "import": ("QA.S.ui.xfer = { mode: 'import', path: '/x', from: 'Bench A.qa403runs', list: QA.runs().slice(), pick: {} }; QA.S.ui.xfer.pick[QA.runs()[0].id] = true;", "Import 1 run"),
    "imported": ("QA.S.ui.imported = { changed: 12, also: ['weighting curve'], ignored: ['DUT name'] };", "Close"),
    "imported_none": ("QA.S.ui.imported = { changed: 0, also: [], ignored: [] };", "Close"),
}
ASK = EDITOR + "QA.S.ui.creator.ask = %s;"
# a sequence that an earlier version saved, with a setting that is now the project's: saving it changes the step, so the editor asks
OLD = {"name": "Older", "steps": [{"meas": "thd", "name": "Level"}, {"meas": "noise", "name": "Hum", "settings": {"noise": {"mains": 50}}}]}
OLDER = ("await nav('recipes'); const c = await QA.creator.open({ edit: 'older' }), save = '#creator [data-act=creator-save]:not([data-as])'; "
         "await until(() => { QA.renderNow(); return QA.creator.checked() && $(save) && !$(save).disabled; }); $(save).click(); await until(() => { QA.renderNow(); return $('#creator .cr-ask'); });")
ENTER = {"key": "Enter", "code": "Enter", "vk": 13, "text": "\r"}
CREATOR = {"editor": (EDITOR, "Save the sequence"),
           "editor_name_taken": (ASK % "{ kind: 'taken', by: 'name', name: 'My sequence', file: 'my-sequence.json' }", "Change the name"),
           "editor_name_built_in": (ASK % "{ kind: 'builtin' }", "Change the name"),
           "editor_older": (OLDER, "Save the sequence")}
# a row's line that says what its choice does, and whether each control of the row is tied to it
TIED = """$$(%s).filter((r) => $('.hint.fact', r)).map((r) => { const h = $('.hint.fact', r), c = $$('[role=radio], select', r);
  return [txt(r.children[0]), !!h.id && $$('#' + h.id).length === 1, c.length > 0 && c.every((x) => (x.getAttribute('aria-describedby') || '').split(' ').indexOf(h.id) >= 0)]; })"""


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
            for _ in range(600):
                if ctl.job_info(job["id"])["state"] == "waiting":
                    break
                time.sleep(0.05)
            got["continue"] = ctl.job_info(job["id"])["prompt"]["continueLabel"]
            got["waiting"] = drawn(b, url, NO_PROJECT, CLEAN, WAITING, "#welcome")
            ctl.cancel_job(job["id"])
            got["ended"] = drawn(b, url, NO_PROJECT, CLEAN, ENDED, "#welcome")
            got["how"] = drawn(b, url, NO_PROJECT, CLEAN, {k: START[k] for k in ("named", "sequence")}, "", ret="""(%s, (() => { const g = $('[role=radiogroup][aria-label="How do you want to measure?"]'); return !g ? [] : (g.getAttribute('aria-describedby') || '').split(' ').map((i) => txt(document.getElementById(i) || g)); })())""")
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
            assert older_sequence.put(ctl, OLD) == "older"
            got = {"sheets": drawn(b, url, IN_PROJECT, RESET, INSIDE, "#sheet"), "creator": drawn(b, url, IN_PROJECT, RESET, CREATOR, "#creator")}
            asks = "return [$$('#creator .cr-ask button').map((x) => x.dataset.act), ((document.activeElement || {}).dataset || {}).act || '', QA.S.ui.creator.open]; })()"
            run = b.run(url, 1440, 900, IN_PROJECT, [{"eval": "(async () => { " + LIB + RESET + "await draw(); " + OLDER + " await draw(); " + asks}, ENTER,
                                                     {"eval": "(async () => { " + LIB + "await draw(); " + asks}], timeout=120)
            got["older_return"] = [x for x in run if isinstance(x, list)]
            got["rows"] = drawn(b, url, IN_PROJECT, RESET, {"r": INSIDE["report"]}, "#sheet .rs-card > .row", ret="""$$(%s).map((r) => { const a = r.children[0].getBoundingClientRect(), c = r.children[1].getBoundingClientRect(); return [txt(r.children[0]), a.right <= c.left + 1, Math.round(c.left)]; })""")["r"]
            got["tied"] = {k: drawn(b, url, IN_PROJECT, RESET, {k: INSIDE[k]}, "#sheet .rs-card > .row", ret=TIED)[k] for k in ("report", "report_five", "report_pulldown")}
            topics = {k: ("QA.S.ui.guide = true; await draw(); QA.openTopic('%s');" % k, "") for k in ("glossary", "hb_trouble", "tutorial")}
            panel = dict(topics, guide=("QA.S.ui.guide = true;", ""), search=("QA.S.ui.guide = true; QA.S.ui.guideFind = 'noise';", ""), every=("QA.S.ui.guide = true; QA.S.ui.guideAll = true;", ""))
            got["guide"] = {size: drawn(b, url, IN_PROJECT, RESET, panel, "#guide", size) for size in ((1440, 900), (1280, 800), (1024, 768))}
            got["table"] = drawn(b, url, IN_PROJECT, RESET, topics, "#guide .hb-row", ret="$$(%s).slice(0, 3).map((r) => [r.children.length, getComputedStyle(r).gridTemplateColumns.split(' ').length])")
            got["found"] = drawn(b, url, IN_PROJECT, RESET, {"f": panel["search"]}, "#guide", ret="[$('.ghead', $(%s)).textContent, $$('#guide .guide-hits [data-topic]').length]")["f"]
            got["all"] = drawn(b, url, IN_PROJECT, RESET, {"a": ("QA.S.ui.guide = true; QA.S.ui.guideFind = 'zebra'; await draw(); $('[data-act=guide-all]').click();", "")}, "#guide", ret="[$('#guideFind').value, $$(%s + ' .guide-hits [data-topic]').length]")["a"]
            typed = "const type = async (t) => { const f = $('#guideFind'); f.value = t; f.dispatchEvent(new Event('input', { bubbles: true })); await draw(); }, "
            typed += "now = () => [$('[data-act=guide-all]').getAttribute('aria-pressed'), $('#guide .guide-hits') ? txt($('#guide .ghead')) : '', $('#guideFind').value]; const out = []; "
            typed += "const press = async () => { $('[data-act=guide-all]').click(); await sl(30); await draw(); }; "
            got["pressed"] = drawn(b, url, IN_PROJECT, RESET, {"p": ("QA.S.ui.guide = true; await draw(); " + typed + "await press(); out.push(now()); await type('noise'); out.push(now()); await type(''); out.push(now()); "
                                                                     "await type('  '); await press(); out.push(now()); await press(); out.push(now()); window.outP = out;", "")}, "", ret="(%s, window.outP)")["p"]
            count = ("QA.S.ui.guide = true; let n = 0, m = 0; const T = QA.S.help.topics.hb_trouble, p = T.paras; Object.defineProperty(T, 'paras', { get() { n++; return p; }, configurable: true, enumerable: true }); "
                     "const names = {}; Object.keys(QA.S.help.topics).forEach((k) => { names[QA.S.help.topics[k].title] = 1; }); const was = String.prototype.localeCompare; "
                     "String.prototype.localeCompare = function (x) { if (names[this] && names[x]) m++; return was.apply(this, arguments); }; "
                     "for (const q of ['zebra', 'zeb', 'ze', 'xyzzy']) { QA.S.ui.guideFind = q; await draw(); } QA.S.ui.guideFind = ''; QA.S.ui.guideAll = true; await draw(); const first = m; await draw(); await draw(); "
                     "String.prototype.localeCompare = was; Object.defineProperty(T, 'paras', { value: p, writable: true, configurable: true, enumerable: true }); window.outC = [n, m - first];")
            got["built"] = drawn(b, url, IN_PROJECT, RESET, {"c": (count, "")}, "", ret="(%s, window.outC)")["c"]
            same = "await nav('%s'); QA.S.ui.guide = true; QA.S.ui.guideFind = 'Generator frequency'; await draw(); $$('#guide .guide-hits button').find((x) => txt(x) === 'Generator frequency').click(); await draw();"
            got["same"] = drawn(b, url, IN_PROJECT, RESET, {k: (same % k, "") for k in ("thd", "wave", "session")}, "", ret="(%s, [QA.S.ui.topic, $$('#guide .guide-hits button.on').map(txt)])")
            # (the sequence editor opened on a step with a Generator frequency, and closed: its markup stays in the page, hidden)
            used = EDITOR + "window.outE = $$('#creator .info[data-topic=gen_freq]').length; QA.creator.close(true); await draw(); window.outE = [window.outE, $$('#creator .info[data-topic=gen_freq]').length, vis($('#creator'))]; "
            got["after_editor"] = drawn(b, url, IN_PROJECT, RESET, {"wave": (used + same % "wave", "")}, "", ret="(%s, [QA.S.ui.topic, window.outE])")["wave"]
            # (more runs than the window's own list of the latest 60)
            rec = ctl.session.run_record(_runs["thd"])
            while len(ctl.session.runs) < 64:
                ctl.session.add_run("thd", rec["settings"], E.Raw("thd", 48000, {}), rec["results"], rec.get("verdict"))
            got["ids"] = [x["id"] for x in ctl.session.runs]
            pick = (REPORT + "$('#sheet [data-act=rs-set][data-k=scope][data-v=pick]').click(); await draw(); const ticks = await until(() => { const x = $$('#sheet .rs-pick input'); return x.length > 60 && x; }); "
                    "ticks[60].click(); await draw(); const sent = [], was = QA.post; QA.post = (p, b) => { if (p !== '/api/v1/report') return was(p, b); sent.push(JSON.parse(JSON.stringify(b))); return Promise.resolve({ files: ['/a/b/c.pdf'], runs: b.runIds || [], dir: '/a/b' }); }; "
                    "const line = txt($('#sheet .dialog-buttons .grow')), on = $$('#sheet .rs-pick input').filter((x) => x.checked).length; $('#sheet [data-act=rs-make]').click(); await until(() => sent.length); QA.post = was; window.outR = { sent, line, on, n: ticks.length };")
            got["run_61"] = drawn(b, url, IN_PROJECT, RESET, {"r": (pick, "")}, "", ret="(%s, window.outR)")["r"]
        yield got
    finally:
        ctl.shutdown()
        srv.stop()


def wrong_filled(got, states, bar=()):
    """The states whose filled buttons are not their main action alone, with the bar's own (`bar`)."""
    return {k: (v["filled"], v["bar"]) for k, v in got.items() if (v["filled"], v["bar"]) != ([states[k][1]], list(bar))}


@need_browser
def test_the_start_page_has_one_filled_button(outside):
    assert not wrong_filled(outside["start"], START)


@need_browser
def test_while_a_characterisation_waits_its_prompt_has_the_filled_button(outside):
    """What continues it is the main action where its prompt is on the page. Where the page has no prompt (the saved figures not
    loaded yet, the analyzer disconnected) Create the project is, and never no button at all. The bar's Stop is there beside it."""
    assert outside["continue"] and outside["continue"] != "Create the project"
    for k, (_js, shown) in WAITING.items():
        v = outside["waiting"][k]
        assert v["job"] == "waiting" and v["prompt"] == shown, (k, v["job"], v["prompt"])
        assert (v["filled"], v["bar"]) == ([outside["continue"] if shown else "Create the project"], ["Stop"]), k


@need_browser
def test_once_a_characterisation_has_ended_create_the_project_is_filled_again(outside):
    for k, v in outside["ended"].items():
        assert (v["job"], v["filled"], v["bar"], v["prompt"]) == (k, ["Create the project"], [], False), k


@need_browser
def test_every_sheet_has_one_filled_button(outside, inside):
    assert not wrong_filled(outside["sheets"], OUTSIDE)
    assert not wrong_filled(inside["sheets"], INSIDE)
    assert not wrong_filled(inside["creator"], CREATOR)


@need_browser
def test_a_question_of_the_sequence_editor_starts_where_it_did_and_overwrites_in_red(inside):
    got = inside["creator"]
    # (the keyboard is on the first button; of an older sequence's question that is the first change, which opens its step)
    assert [got[k]["focus"] for k in ("editor_name_taken", "editor_name_built_in", "editor_older")] == ["creator-rename", "creator-rename", "creator-step-open"]
    assert {k: v["red"] for k, v in got.items()} == {"editor": [], "editor_name_taken": ["Overwrite it"], "editor_name_built_in": [], "editor_older": []}


@need_browser
def test_return_in_the_question_about_an_older_sequence_opens_the_step_and_leaves_the_question_open(inside):
    before, after = inside["older_return"]
    assert before == [["creator-step-open", "creator-older-back", "creator-older-save"], "creator-step-open", 0], before
    assert after[0] == before[0] and after[2] == 1, after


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
    # (the levels of a characterisation are cards: each shows the figures for its level, on which the choice is based, docs/ui-rules.md, rule 2)
    assert not {k: g for k, v in looks.items() for g in v["groups"] if not 2 <= g[1] <= 4 and not g[2]}
    assert not {k: s for k, v in inside["sheets"].items() for s in v["pulldowns"] if s[1] < 5}
    for k, n in (("report_five", 5), ("report_pulldown", 6)):
        assert inside["sheets"][k]["pulldowns"] == [["Runs", n]], k
        assert not [g for g in inside["sheets"][k]["groups"] if g[0] == "Runs"], k
    assert [g[1] for g in inside["sheets"]["report"]["groups"] if g[0] == "Runs"] == [4]
    rows = inside["rows"]
    assert len(rows) == 7 and all(r[1] for r in rows) and len({r[2] for r in rows}) == 1, rows


@need_browser
def test_what_a_choice_does_is_read_with_it(outside, inside):
    for k, rows in inside["tied"].items():
        assert len(rows) == (6 if k == "report" else 5) and all(r[1] and r[2] for r in rows), (k, rows)
    said = "In Manual mode, you run each measurement yourself. A test sequence runs a set of measurements in order."
    assert outside["how"]["named"] == [said, "Choose Manual mode or Test sequence."] and outside["how"]["sequence"] == [said]


@need_browser
def test_a_report_of_a_run_past_the_latest_sixty_names_that_run(inside):
    got, ids = inside["run_61"], inside["ids"]
    assert got["n"] == len(ids) > 60 and got["on"] == 1 and got["line"].startswith("1 run ·"), got
    assert len(got["sent"]) == 1 and got["sent"][0]["runIds"] == [ids[-61]]
    assert not {"scope", "recipeRun", "series"} & set(got["sent"][0])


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


@need_browser
def test_all_topics_is_pressed_only_while_it_lists_them_all(inside):
    listed, search, empty, spaces, off = inside["pressed"]
    assert listed == ["true", "All topics", ""]
    assert search[0] == "false" and search[1].endswith("topics with “noise”")
    assert empty == ["false", "", ""]
    assert spaces == ["true", "All topics", ""]                     # (only spaces in the box: emptied too)
    assert off == ["false", "", ""]


@need_browser
def test_the_guide_s_search_text_and_titles_are_made_once(inside):
    read, compared = inside["built"]
    assert read <= 1 and compared == 0, (read, compared)


@need_browser
def test_a_line_for_several_topics_of_one_title_opens_the_page_s_own(inside):
    own = {k: v[0] for k, v in inside["same"].items()}
    assert [HELP["topics"][k]["title"] for k in own.values()] == ["Generator frequency"] * 3
    assert own["wave"] == "wave_freq" and own["thd"] == own["session"] == "gen_freq", own
    assert all(v[1] == ["Generator frequency"] for v in inside["same"].values()), inside["same"]      # (its line is marked, whichever it is)


@need_browser
def test_a_closed_sequence_editor_does_not_answer_for_the_page(inside):
    """Generator frequency on Square & triangle response, after the editor was used: the page's own topic. The (i)s of the closed
    editor are still in the page, hidden, and do not count."""
    topic, (was, left, shown) = inside["after_editor"]
    assert was > 0 and left > 0 and shown is False, inside["after_editor"]
    assert topic == "wave_freq"


# where "kept" is not "saved", phrase by phrase: what an output or a limit does, a block of a sweep that counts, the name of a check
# and the words of dac/names.py
KEPT = {"run": ["the tone kept between runs"], "load_rating": ["counts, kept or not", "none kept (a held sweep"],
        "st_regulate": ["is kept within what the load is rated for", "counts, kept or not", "the rating is kept: it is kept only where the output rises"],
        "st_approach": ["reaches the load, kept or not"], "check_lost": ["Every block of the listening kept"],
        "check_rangekept": ["Whether the sweep kept one input range for every step."],
        "check_retake": ["the second acquisition is kept"], "check_louder": ["so the step was read and kept."]}
# (a folder by its path: from the disk's top, from the home folder, or a relative one such as reports/graphs)
PATH = r"~/|/Users/|\bDocuments/|(?<![\w/.’])[a-z][\w-]*/[a-z][\w-]*"


def test_the_guide_s_words():
    def words(x):
        return [x] if isinstance(x, str) else [w for y in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else []) for w in words(y)]
    topics, bad = HELP["topics"], []
    for key, topic in topics.items():
        for text in words(topic):
            for phrase in KEPT.get(key, []):
                text = text.replace(phrase, "")
            for name, pattern in (("kept", r"\bkept\b"), ("tiles", r"(?i)\btiles?\b"), ("a path", PATH), ("a clause's number", r"\bclause \d")):
                if re.search(pattern, text):
                    bad.append((key, name, text[:80]))
        if topic["title"].endswith("…"):
            bad.append((key, "dots", topic["title"]))
    assert not bad
    assert not [(k, x) for k, xs in KEPT.items() for x in xs if not any(x in w for w in words(topics[k]))], "an exception that is no longer one"
    assert re.search(PATH, "in the project’s reports/graphs folder") and not re.search(PATH, "GET /api/v1/jobs/3, S/PDIF, V1/R1 and n/N")
    assert not [e for e in HELP["explain"] if re.search(r"\bkept\b|\btiles?\b|…$", e[0])]


def test_rule_8_is_written_for_every_window():
    doc = (ROOT / "docs" / "ui-rules.md").read_text(encoding="utf-8")
    later = doc[doc.index("## Decided, not built yet"):]
    assert "filled" not in later
    assert "**One filled button** in every window" in doc and "test_ui_rules_last.py" in doc
    assert "The Stop in the bar is not the page’s main action" in " ".join(doc.split())
