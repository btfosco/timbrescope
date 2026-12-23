"""The window worked by the keyboard alone, with real keys, in a rendering browser (tests/browser.py), over the analogue
project of the layout test (tests/a11y_tree.py serve): what a key does where the keyboard is, and where the keyboard
is after a redraw, a dialog, an (i), a group of choices; and what a screen reader is told (QA.say).

- a dialog's first focus is its field or its main button, never a button that ends or discards, never its (i);
- a radio and a select are not "being typed into": the page they change is drawn at once, the keyboard stays on them;
- after a redraw the keyboard is on the one control it was on (its region, its action or setting, its value, its
  row), else on a stated successor, never on another control where Space would act;
- a menu, a fold, a word with a hover line and a box that scrolls keep the keyboard, and an open menu stays open;
- while a dialog is open the rest of the window is out of reach; an (i) in a dialog opens its words in the dialog and
  Escape closes the innermost thing first;
- a group of choices is one stop: its arrows move within it, Tab leaves it and comes back to the choice made;
- what is said comes in order, once: a job seen only once it has ended, a failure, a characterisation, clipping
  counted three times in one run, two things said at once."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a11y_tree as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser

ENTER = {"key": "Enter", "code": "Enter", "vk": 13, "text": "\r"}
SPACE = {"key": " ", "code": "Space", "vk": 32, "text": " "}
ESC = {"key": "Escape", "code": "Escape", "vk": 27}
DOWN = {"key": "ArrowDown", "code": "ArrowDown", "vk": 40}
RIGHT = {"key": "ArrowRight", "code": "ArrowRight", "vk": 39}
TAB = {"tab": 1}
BACKTAB = {"tab": -1}
SETTLE = {"eval": "(async function () { QA.renderNow && QA.renderNow(); if (window.__settle) await window.__settle(0, 300); QA.renderNow && QA.renderNow(); return true; })()"}
# where the keyboard is: its tag, action, setting, value, row, text, and whether it is in a dialog
WHERE = """(function () { var a = document.activeElement; if (!a || a === document.body) return null;
  return { tag: a.tagName.toLowerCase(), act: a.getAttribute('data-act'), set: a.getAttribute('data-set'), v: a.getAttribute('data-v'), n: a.getAttribute('data-n'),
           topic: a.getAttribute('data-topic'), text: (a.textContent || '').trim().slice(0, 40), id: a.id, cls: a.className, inDialog: !!a.closest('[aria-modal="true"]'),
           primary: a.classList.contains('primary'), field: /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName), info: a.classList.contains('info'), region: (a.closest('[id]') || {}).id }; })()"""


def go(page, extra=""):
    """The page on show, light, settings on the right, nothing open, nothing focused, then `extra` (JS)."""
    return {"eval": """(async function () { var sl = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  QA.S.ui.arr = 'A'; QA.S.ui.theme = 'light'; QA.S.ui.guide = false; QA.S.ui.topic = null; QA.S.ui.report = null; QA.S.ui.sheet = null; QA.S.ui.xfer = null;
  if (QA.S.ui.creator && QA.creator) QA.creator.close();
  if (QA.page() !== '%s') { var b = document.querySelector('#nav [data-act=nav][data-page="%s"]'); if (b) b.click(); }
  for (var i = 0; i < 100 && QA.page() !== '%s'; i++) await sl(100);
  QA.render(); QA.renderNow && QA.renderNow(); if (window.__settle) await window.__settle(0, 400);
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  %s
  QA.renderNow && QA.renderNow(); if (window.__settle) await window.__settle(0, 300); return QA.page(); })()""" % (page, page, page, extra)}


def focus(sel):
    return {"eval": "(function () { var e = document.querySelector(%s); if (!e) return false; e.focus(); return document.activeElement === e; })()" % json.dumps(sel)}


# a region drawn again with nothing in it changed but its markup's last character (QA.setHTML rewrites it whole)
def redraw(region):
    return {"eval": "(function () { var el = document.getElementById(%s); QA.setHTML(el, el.innerHTML + '<!-- -->'); return true; })()" % json.dumps(region)}


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = T.serve(tmp_path_factory.mktemp("keys"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, srv, ctl
    ctl.shutdown()
    srv.stop()


def run(served, steps, timeout=300):
    b, srv, ctl = served
    return b.run(srv.url + "/", 1280, 800, T.READY, steps, timeout=timeout)


def test_a1_a_dialog_s_first_focus_is_its_field_or_its_main_button(served):
    """Every dialog: the quit question (Keep running), the hookup check, the report, the runs' export, the
    characterisation's sheet, the sequence editor."""
    out = run(served, [go("thd", "QA.S.server = Object.assign({}, QA.S.server, { quitAsk: { question: 'A measurement is running. Quit anyway? It stops.' } }); QA.render();"), SETTLE, {"eval": WHERE},
                       go("thd", "QA.S.server = Object.assign({}, QA.S.server, { quitAsk: null }); QA.render();"),
                       go("thd", "document.querySelector('#bar [data-act=check]').click();"), SETTLE, {"eval": WHERE}, ESC, SETTLE,
                       go("thd", "document.querySelector('#titlebar [data-act=report-open]').click();"), SETTLE, {"eval": WHERE}, ESC, SETTLE,
                       go("session", "document.querySelector('[data-act=xfer-export]').click();"), SETTLE, {"eval": WHERE}, ESC, SETTLE,
                       # (0.54.0) the characterisation's sheet, from inside the project: its button closes the project, and Reopen opens it
                       go("analyzer", "document.querySelector('[data-act=project-characterise]').click(); for (var k = 0; k < 100 && !(QA.S.ui.charSheet && !QA.S.server.project); k++) await sl(100);"), SETTLE, {"eval": WHERE}, ESC, SETTLE,
                       {"eval": "(async function () { document.querySelector('[data-act=project-reopen]').click(); for (var k = 0; k < 100 && !QA.S.server.project; k++) await new Promise(function (r) { setTimeout(r, 100); }); return true; })()"}, SETTLE,
                       go("recipes", "document.querySelector('[data-act=creator-open]').click();"), SETTLE, {"eval": WHERE}, ESC, SETTLE])
    got = [x for x in out if isinstance(x, dict) or x is None]
    quit_, *rest = got
    assert quit_ and quit_["act"] == "quit-answer" and quit_["v"] == "keep", quit_
    for w in rest:
        assert w and w["inDialog"] and (w["primary"] or w["field"]) and not w["info"], w
        assert not (w["act"] or "").endswith(("cancel", "close", "delete")), w


def test_a2_a_radio_arrowed_to_draws_what_it_changes_and_keeps_the_keyboard(served):
    out = run(served, [go("thd", "document.querySelector('#titlebar [data-act=report-open]').click();"), SETTLE,
                       {"eval": """(function () { var rs = Array.prototype.slice.call(document.querySelectorAll('#sheet input[name="rs-scope"]')), i = rs.findIndex(function (r) { return r.dataset.v === 'pick'; });
                          rs[i - 1].focus(); return i; })()"""}, DOWN, SETTLE,
                       {"eval": "!!document.querySelector('#sheet .rs-pick')"}, {"eval": WHERE}, ESC, SETTLE])
    assert out[-3] is True, "the list of runs to pick never appeared"
    assert out[-2] and out[-2]["act"] == "rs-set" and out[-2]["v"] == "pick", out[-2]


def test_a2_a_select_keeps_the_keyboard_after_a_choice(served):
    """A window chosen by its first letter (Rectangle): the setting changes and the keyboard stays on the select."""
    out = run(served, [go("thd"), focus('#panels select[data-set="thd.win"]'), {"key": "r", "code": "KeyR", "vk": 82, "text": "r"}, SETTLE,
                       {"eval": "QA.settings().thd.win"}, {"eval": WHERE},
                       {"eval": "(async function () { await QA.set('thd', 'win', 'Hann'); return true; })()"}, SETTLE])
    assert out[1] is True and out[-4] == "Rectangle", out[-4]
    assert out[-3] and out[-3]["set"] == "thd.win", out[-3]


def test_a3_an_edit_begun_in_one_project_does_not_reach_another(served):
    """A field typed into while another project was opened (as a script may open one): its change is dropped, the
    project open now unchanged."""
    out = run(served, [go("session"), focus('#panels input[data-set="session.device"]'),
                       {"eval": "window.__was = QA.S.server.settings.session.device; document.activeElement._qaProject = 'a project no longer open'; true"},
                       {"key": "x", "code": "KeyX", "vk": 88, "text": "x"}, {"key": "y", "code": "KeyY", "vk": 89, "text": "y"},
                       TAB, SETTLE, {"eval": "[QA.S.server.settings.session.device, window.__was]"}])
    assert out[1] is True and out[-1][0] == out[-1][1], (out[1], out[-1])


def test_b1_choosing_a_choice_keeps_the_keyboard_on_it(served):
    out = run(served, [go("tvf"), {"eval": """(function () { var b = Array.prototype.find.call(document.querySelectorAll('#panels .segs[aria-label="Signal source"] button'), function (x) { return x.textContent.trim() === 'Audio device'; });
                          b.focus(); return !!b; })()"""}, ENTER, SETTLE, {"eval": WHERE},
                       {"eval": "(async function () { await QA.setMany({ dac: { source: 'Analyzer outputs' }, tvf: { source: 'The analyzer' } }); return QA.settings().dac.source; })()"}, SETTLE])
    w = out[-3]
    assert w and w["text"] == "Audio device", w


NOTES3 = """var r = QA.S.results.thd, v = QA.noteView('thd'); r.annotations = [{ x: 1000, y: -20, text: 'One', view: v }, { x: 3000, y: -40, text: 'Two', view: v }, { x: 8000, y: -60, text: 'Three', view: v }];
  QA.graph.invalidate(); QA.render();"""


def test_b1_a_deleted_note_s_cross_hands_the_keyboard_to_the_next_never_back_to_the_first(served):
    out = run(served, [go("thd", NOTES3), focus('#plotOverlay [data-act=annot-del][data-n="1"]'), ENTER, SETTLE, {"eval": WHERE},
                       {"eval": "(QA.S.results.thd.annotations || []).map(function (a) { return a.text; })"},
                       focus('#plotOverlay [data-act=annot-del][data-n="1"]'), ENTER, SETTLE, {"eval": WHERE},
                       {"eval": "(QA.S.results.thd.annotations || []).map(function (a) { return a.text; })"}])
    after1, texts1, after2, texts2 = out[-6], out[-5], out[-2], out[-1]
    assert texts1 == ["One", "Three"] and after1 and after1["act"] == "annot-del" and after1["n"] == "1", (texts1, after1)
    assert texts2 == ["One"] and after2 and not (after2["act"] == "annot-del"), (texts2, after2)


def test_b1_one_control_of_several_alike_keeps_the_keyboard_in_its_own_region(served):
    out = run(served, [go("thd"),
                       {"eval": """(function () { var seen = {}, two = null; Array.prototype.forEach.call(document.querySelectorAll('#panels .info[data-topic]'), function (b) { var t = b.dataset.topic; if (seen[t] && !two) two = b; seen[t] = 1; });
                          if (!two) return null; two.focus(); window.__two = two.dataset.topic; window.__nth = Array.prototype.filter.call(document.querySelectorAll('#panels .info'), function (b) { return b.dataset.topic === two.dataset.topic; }).indexOf(two); return window.__nth; })()"""},
                       redraw("panels"), {"eval": "(function () { var a = document.activeElement, all = Array.prototype.filter.call(document.querySelectorAll('#panels .info'), function (b) { return b.dataset.topic === window.__two; }); return [all.indexOf(a), window.__nth]; })()"},
                       focus('#nav [data-act=nav][data-page="noise"]'), redraw("nav"), {"eval": WHERE}])
    if out[1] is not None:
        assert out[3][0] == out[3][1], out[3]
    assert out[-1] and out[-1]["region"] == "nav" and out[-1]["text"].startswith("Noise"), out[-1]


def test_b2_a_menu_a_word_with_a_hover_line_and_a_box_that_scrolls_keep_the_keyboard(served):
    out = run(served, [go("thd"), focus('#graphHead details.menu > summary'), ENTER, SETTLE, redraw("graphHead"),
                       {"eval": "(function () { var d = document.querySelector('#graphHead details.menu'); return { open: !!(d && d.open), here: !!(d && d.contains(document.activeElement)) }; })()"}, ESC, SETTLE,
                       go("thd"), focus('#tiles [data-tip][tabindex="0"]'), redraw("tiles"), {"eval": "!!(document.activeElement && document.activeElement.matches('#tiles [data-tip][tabindex=\"0\"]'))"},
                       go("thd", "document.querySelector('#tiles [data-act=present-checks]').click();"), SETTLE,
                       {"eval": "(function () { var b = document.querySelector('#tiles .table-scroll[tabindex=\"0\"]'); if (!b) return null; b.focus(); window.__box = b.dataset.name; return window.__box; })()"},
                       redraw("tiles"), SETTLE, {"eval": "(function () { var a = document.activeElement; return !!a && a.classList.contains('table-scroll') && a.dataset.name === window.__box; })()"}])
    menu = out[4]
    assert menu == {"open": True, "here": True}, menu
    assert out[9] is True, "a word with a hover line lost the keyboard"
    if out[12] is not None:
        assert out[-1] is True, "the box that scrolls lost the keyboard"


def test_c1_c2_a_dialog_keeps_the_window_out_of_reach_and_its_i_opens_in_it(served):
    out = run(served, [go("thd", "document.querySelector('#bar [data-act=check]').click();"), SETTLE,
                       {"eval": "['bar', 'nav', 'main', 'foot'].map(function (id) { var e = document.getElementById(id); return !!(e.closest('[inert]')); })"},
                       focus('#sheet [aria-modal="true"] .info'), ENTER, SETTLE,
                       {"eval": "(function () { var d = document.querySelector('#sheet [aria-modal=\"true\"]'); var p = document.getElementById('infoPop'), i = d && d.querySelector('.info[aria-expanded=true]'); return { of: !!i, open: !p.classList.contains('hidden') && !p.closest('[inert]'), here: p.contains(document.activeElement) }; })()"},
                       ESC, SETTLE, {"eval": "(function () { var d = document.querySelector('#sheet [aria-modal=\"true\"]'); return { open: !!d, topic: !document.querySelector('#infoPop.hidden'), onInfo: !!(document.activeElement && document.activeElement.classList.contains('info')) }; })()"},
                       ESC, SETTLE, {"eval": "['bar', 'nav', 'main', 'foot'].map(function (id) { var e = document.getElementById(id); return !!(e.closest('[inert]')); })"}])
    assert out[2] == [True, True, True, True], out[2]
    assert out[5] == {"of": True, "open": True, "here": True}, out[5]
    assert out[7] == {"open": True, "topic": False, "onInfo": True}, out[7]
    assert out[-1] == [False, False, False, False], out[-1]


def test_d4_a_group_of_choices_is_one_stop_its_arrows_move_within_and_tab_comes_back_to_the_choice(served):
    out = run(served, [go("thd"),
                       {"eval": "(function () { var g = document.querySelector('#panels [role=radiogroup]'); if (!g) return null; var c = g.querySelector('[aria-checked=true]'); c.focus(); window.__g = g.getAttribute('aria-label'); return c.textContent.trim(); })()"},
                       RIGHT, {"eval": WHERE}, TAB, BACKTAB,
                       {"eval": "(function () { var a = document.activeElement; return { group: a.closest('[role=radiogroup]') ? a.closest('[role=radiogroup]').getAttribute('aria-label') : null, checked: a.getAttribute('aria-checked'), text: a.textContent.trim() }; })()"}])
    chosen = out[1]
    assert chosen, "no group of choices is a radiogroup"
    assert out[2] and out[2]["text"] != chosen, out[2]
    assert out[-1] == {"group": out[-1]["group"], "checked": "true", "text": chosen} and out[-1]["group"], out[-1]


# a state as the long wait brings it, laid over the one the window has (nothing runs)
def state(js):
    return {"eval": "(function () { var s = JSON.parse(JSON.stringify(QA.S.server)); %s; QA.applyState(s); return true; })()" % js}


def test_e_what_is_said_comes_in_order_and_once(served):
    said = "(async function () { await new Promise(function (r) { setTimeout(r, 2500); }); var l = QA.saidLog.slice(); QA.saidLog.length = 0; return l; })()"
    out = run(served, [go("thd", "QA.saidLog.length = 0;"),
                       # a job first seen already ended
                       state("s.rev += 1; s.job = { id: 'jfast', kind: 'run', state: 'done', created: 'now', measurements: ['thd'], progress: { measurement: 'thd' }, runIds: [s.current.thd] }"), {"eval": said},
                       # a failure, the error said with it
                       state("s.rev += 1; s.job = { id: 'jfail', kind: 'run', state: 'running', created: 'now2', measurements: ['thd'], progress: { measurement: 'thd' } }"),
                       state("s.rev += 1; s.job = Object.assign({}, s.job, { state: 'failed', error: 'The analyzer stopped answering' }); s.error = 'The analyzer stopped answering'"), {"eval": said},
                       # a characterisation's end
                       state("s.rev += 1; s.error = null; s.job = { id: 'jchar', kind: 'characterise', state: 'running', created: 'now3', measurements: [], progress: {} }"),
                       state("s.rev += 1; s.job = Object.assign({}, s.job, { state: 'done', results: [] })"), {"eval": said},
                       # clipping counted three times in one run
                       state("s.rev += 1; s.job = { id: 'jclip', kind: 'run', state: 'running', created: 'now4', measurements: ['thd'], progress: { measurement: 'thd' } }; s.alerts = { clipped: { count: 1, where: 'Level & distortion', last: '2026-12-14T10:00:00' } }"),
                       state("s.rev += 1; s.alerts = { clipped: { count: 2, where: 'Level & distortion', last: '2026-12-14T10:00:01' } }"),
                       state("s.rev += 1; s.alerts = { clipped: { count: 3, where: 'Level & distortion', last: '2026-12-14T10:00:02' } }"), {"eval": said},
                       # two things said at once: both heard, in order
                       {"eval": """(async function () { var seen = [], el = document.getElementById('sayPolite'); QA.say('First of two'); QA.say('Second of two');
                          for (var i = 0; i < 60; i++) { var t = (el.textContent || '').trim(); if (t && seen[seen.length - 1] !== t) seen.push(t); await new Promise(function (r) { setTimeout(r, 100); }); } return seen; })()"""}])
    fast, fail, char, clip, two = out[2], out[5], out[8], out[12], out[13]
    assert any("Level & distortion" in x for x in fast), fast
    assert len([x for x in fail if "stopped answering" in x]) == 1, fail
    assert char and not any("undefined" in x for x in char) and any("haracteris" in x for x in char), char
    assert len([x for x in clip if "clipped" in x.lower()]) == 1, clip
    assert "First of two" in two and "Second of two" in two and two.index("First of two") < two.index("Second of two"), two


# -- the closing points --------------------------------------------------------------------------------------------------
def test_n1_return_on_the_name_taken_question_overwrites_nothing(served):
    """The question "Change the name, or overwrite it?" opens on Change the name: Return there overwrites nothing."""
    out = run(served, [go("recipes", "document.querySelector('[data-act=creator-open]').click();"), SETTLE,
                       {"eval": "(function () { var c = QA.S.ui.creator; c.draft.name = 'Kept name'; window.__n = (QA.S.server.recipes || []).length; c.ask = { kind: 'exists', name: 'Kept name', file: 'kept-name.json', by: 'name' }; QA.render(); return true; })()"},
                       SETTLE, {"eval": WHERE}, ENTER, SETTLE,
                       {"eval": "[(QA.S.server.recipes || []).length === window.__n, !!QA.S.ui.creator, !!(QA.S.ui.creator && QA.S.ui.creator.ask)]"}, ESC, SETTLE, ESC, SETTLE])
    w = out[4]
    assert w and w["act"] != "creator-overwrite", w
    assert out[6][:2] == [True, True], out[6]


def test_n2_a_redraw_never_writes_over_a_field_emptied_or_typed_in_another_of_its_region(served):
    """Axes open: "Across, from" typed into (a figure added at its end), Tab to the next field, the head drawn again
    with other figures: what was typed is still there."""
    out = run(served, [go("thd", "var b = document.querySelector('#graphHead [data-act=axes-toggle]'); if (b && b.getAttribute('aria-pressed') !== 'true') b.click();"), SETTLE,
                       focus('#graphHead input[data-axes="x0"]'), {"eval": "(function () { var e = document.activeElement; e.setSelectionRange(e.value.length, e.value.length); return e.value; })()"},
                       {"key": "7", "code": "Digit7", "vk": 55, "text": "7"}, TAB, {"eval": "(function () { var h = document.getElementById('graphHead'); QA.setHTML(h, h.innerHTML.replace(/value=\"[^\"]*\"/g, 'value=\"5\"') + '<!-- -->'); return true; })()"},
                       {"eval": "[document.querySelector('#graphHead input[data-axes=\"x0\"]').value, document.activeElement && document.activeElement.getAttribute('data-axes')]"},
                       go("thd", "var b = document.querySelector('#graphHead [data-act=axes-toggle]'); if (b && b.getAttribute('aria-pressed') === 'true') b.click();")])
    assert out[-2][0] == out[3] + "7" and out[-2][1] == "x1", (out[3], out[-2])


def test_n2_the_report_s_runs_to_pick_appear_with_the_keyboard_in_its_untouched_title(served):
    out = run(served, [go("thd", "document.querySelector('#titlebar [data-act=report-open]').click();"), SETTLE, {"eval": WHERE},
                       {"eval": "(function () { document.querySelector('#sheet [data-act=rs-set][data-v=pick]').click(); return true; })()"}, SETTLE,
                       {"eval": "[!!document.querySelector('#sheet .rs-pick'), document.activeElement && document.activeElement.id]"}, ESC, SETTLE])
    assert out[2] and out[2]["id"] == "rsTitle", out[2]
    assert out[5] == [True, "rsTitle"], out[5]


def test_n3_an_edit_begun_in_the_project_open_now_is_sent(served):
    """The keyboard came to the field while another project was open; the typing begins in this one: it is sent."""
    out = run(served, [go("session"), {"eval": "window.__path = QA.S.server.project.path; QA.S.server.project.path = 'a project open before'; true"},
                       focus('#panels input[data-set="session.model"]'), {"eval": "QA.S.server.project.path = window.__path; true"},
                       {"key": "z", "code": "KeyZ", "vk": 90, "text": "z"}, TAB, SETTLE, {"eval": "QA.S.server.settings.session.model"},
                       {"eval": "(async function () { await QA.set('session', 'model', ''); return true; })()"}, SETTLE])
    assert str(out[-3]).endswith("z"), out[-3]


def test_n4_a_panel_s_defaults_pressed_never_hands_the_keyboard_to_another_panel_s(served):
    out = run(served, [go("thd", "await QA.setMany({ thd: { freq: 997, fft: 65536 } });"), SETTLE,
                       {"eval": "(function () { var d = Array.prototype.filter.call(document.querySelectorAll('#panels [data-act=panel-defaults]'), function (b) { return !b.disabled; }); window.__two = d.map(function (b) { return b.dataset.title; }); if (d.length < 2) return null; d[0].focus(); return window.__two; })()"},
                       SPACE, SETTLE, {"eval": "(function () { var a = document.activeElement; return { act: a && a.getAttribute('data-act'), title: a && a.dataset ? a.dataset.title : null, text: a ? a.textContent.trim().slice(0, 40) : null }; })()"},
                       {"eval": "(async function () { await QA.setMany({ thd: { freq: 1000, fft: 131072 } }); return true; })()"}, SETTLE])
    assert out[2] and len(out[2]) >= 2, out[2]
    w = out[4]
    assert not (w["act"] == "panel-defaults" and w["title"] != out[2][0]), (w, out[2])


def test_n4_a_second_press_that_confirms_is_called_off_when_another_project_opens(served):
    out = run(served, [go("thd"), {"eval": "QA.S.ui.emptyAsk = true; QA.S.ui.recipeAsk = 'x'; QA.S.ui.delArm = 'y'; true"},
                       state("s.rev += 1; s.project = Object.assign({}, s.project, { path: s.project.path + '-other' })"),
                       {"eval": "[QA.S.ui.emptyAsk, QA.S.ui.recipeAsk, QA.S.ui.delArm]"}, state("s.rev += 1"),
                       {"eval": "(async function () { location.reload(); return true; })()"}])
    assert not any(out[3]), out[3]


QUIT = "QA.S.server = Object.assign({}, QA.S.server, { quitAsk: { question: 'A measurement is running. Quit anyway? It stops.' } }); QA.render();"


def test_n5_the_quit_question_is_drawn_over_a_typed_report_and_over_the_sequence_editor(served):
    out = run(served, [go("thd", "document.querySelector('#titlebar [data-act=report-open]').click();"), SETTLE, focus('#rsTitle'),
                       {"key": "q", "code": "KeyQ", "vk": 81, "text": "q"}, {"eval": QUIT + " true"}, SETTLE, {"eval": WHERE},
                       ENTER, SETTLE, {"eval": "[!!document.querySelector('#sheet:not(.hidden) .quit-dialog'), (document.getElementById('rsTitle') || {}).value]"}, ESC, SETTLE,
                       go("recipes", "document.querySelector('[data-act=creator-open]').click();"), SETTLE, focus('#crName'),
                       {"key": "w", "code": "KeyW", "vk": 87, "text": "w"}, {"eval": QUIT + " true"}, SETTLE, {"eval": WHERE},
                       {"eval": "!!(document.querySelector('#sheet .quit-dialog') && !document.querySelector('#sheet').closest('[inert]'))"},
                       ENTER, SETTLE, {"eval": "[!!document.querySelector('#sheet:not(.hidden) .quit-dialog'), (document.getElementById('crName') || {}).value, !!document.getElementById('creator').closest('[inert]')]"}, ESC, SETTLE, ESC, SETTLE])
    w1, after1, w2, top2, after2 = out[5], out[7], out[14], out[15], out[17]
    assert w1 and w1["act"] == "quit-answer" and w1["v"] == "keep", w1
    assert after1[0] is False and str(after1[1]).endswith("q"), after1
    assert w2 and w2["act"] == "quit-answer" and w2["v"] == "keep" and top2 is True, (w2, top2)
    assert after2[0] is False and str(after2[1]).endswith("w") and after2[2] is False, after2


def test_n6_an_i_in_a_dialog_after_one_on_the_page_and_cancel_with_a_topic_open(served):
    out = run(served, [go("thd"), focus('#panels .info'), ENTER, SETTLE, ESC, SETTLE,
                       {"eval": "document.querySelector('#titlebar [data-act=report-open]').click(); true"}, SETTLE, focus('#sheet .info'), ENTER, SETTLE,
                       {"eval": "[document.querySelectorAll('.info[aria-expanded=true]').length, !!(document.activeElement && document.activeElement.closest('#infoPop'))]"},
                       {"eval": "document.querySelector('#sheet [data-act=rs-cancel], #sheet .dialog-buttons .plain').click(); true"}, SETTLE,
                       {"eval": "[QA.S.ui.topic, QA.popOpen()]"}])
    assert out[8] == [1, True], out[8]
    assert out[-1] == [None, None], out[-1]


def test_n7_clipping_in_continuous_live_readings_is_said_once_a_session(served):
    said = "(async function () { await new Promise(function (r) { setTimeout(r, 2500); }); var l = QA.saidLog.slice(); QA.saidLog.length = 0; return l; })()"
    out = run(served, [go("thd", "QA.saidLog.length = 0;"),
                       state("s.rev += 1; s.job = null; s.live = { id: 'l1', measurement: 'thd' }; s.alerts = { clipped: { count: 1, where: 'Level & distortion', last: '2026-12-14T10:00:00' } }"), {"eval": said},
                       state("s.rev += 1; s.live = null; s.alerts = {}"),
                       state("s.rev += 1; s.live = { id: 'l2', measurement: 'thd' }; s.alerts = { clipped: { count: 2, where: 'Level & distortion', last: '2026-12-14T10:01:00' } }"), {"eval": said},
                       state("s.rev += 1; s.live = null; s.alerts = {}"), {"eval": said}])
    assert len([x for x in out[2] if "clipped" in x.lower()]) == 1 and len([x for x in out[5] if "clipped" in x.lower()]) == 1, (out[2], out[5])


def test_n8_a_topic_in_a_dialog_does_not_move_the_settings_column(served):
    out = run(served, [go("thd"), {"eval": "(function () { var p = document.getElementById('panels'), w = document.getElementById('workMain'); return !!(w.compareDocumentPosition(p) & Node.DOCUMENT_POSITION_FOLLOWING); })()"},
                       {"eval": "document.querySelector('#bar [data-act=check]').click(); true"}, SETTLE, focus('#sheet .info'), ENTER, SETTLE,
                       {"eval": "[!document.getElementById('guide').classList.contains('hidden'), getComputedStyle(document.getElementById('panels')).order]"}, ESC, SETTLE, ESC, SETTLE])
    assert out[1] is True and out[6] == [False, "2"], out
