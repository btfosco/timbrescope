"""The window's settings read against the rules for how a row is laid out (docs/ui-rules.md, rule 2), in a rendering
browser (tests/browser.py), over the states that tests/rules_walk.js draws (tests/test_ui_rules_text.py):

- two to four choices are segmented buttons, five or more a pulldown;
- in a card at least 350 px wide the label stands at the left of its control, the two columns aligned, every line under a
  control in the control's column; in a narrower card the label stands over the control;
- a number's field is at most 200 px wide, its unit in the box after the figure and heard with it;
- every figure of the window has digits of one width; no text of the window is a folder path; no label ends in "…";
- nothing is broken, cut, or drawn over another thing.

At 1440 and 1280 px, each page as it stands; and with every card given a width (WIDTHS), since the settings column's cards are
narrower than 350 px at both."""
from __future__ import annotations

import json
import math
import plistlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
from app import recipes as RC  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
JS = {f: (ROOT / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in ("panels.js", "creator.js", "main.js", "pages.js", "core.js")}
LAYOUT = (ROOT / "tests" / "rules_layout.js").read_text(encoding="utf-8")

# the pulldowns whose number of choices does not tell their form, each with its reason
EXEMPT = {
    "part:loads": "the person's own saved loads: a list that grows, with Save and Remove beside it; choosing one fills in the fields above",
    "part:dividers": "the person's own saved dividers, likewise",
    "preset": "the person's own saved presets: choosing one copies its values into the step",
    "copyFrom": "the sequences and a file to start from: choosing one replaces the draft",
    "unit": "the unit of the number beside it, a part of that field",
    "the pulldown as the card shows it": "a picture of the pulldown on the sequence's card, not to be used here",
    "meas": "the step's measurement, in the step's header",
    "addMeas": "the measurement of the step to add, beside its button",
    "temp-unit": "the unit of the room temperature, two buttons inside its field",
    "char-pick": "the wiring to characterise, a part of the procedure on that card and not a setting",
}
# A setting that a step may take from the project is a pulldown whatever the number of its choices (docs/ui-rules.md, rule 7): its first
# entry is the project's present value, "Project · 48 kHz", beside the choices, so that the step can go back to it; buttons would have
# to say one value twice. tests/rules_layout.js knows it by that entry and lists it in `project`; these are the ones there are.
PROJECT_FIRST = {f"{g}.{k}" for g, ks in RC.PROJECT_OWN.items() for k in ks if k not in RC.NOT_IN_STEPS.get(g, ())}
# Not walked, as they are no settings: the tabs over a graph and the graph's own pulldown of views (navigation between
# views), the window's layout in the top bar (it shows the same page arranged in another way), the cells of the table of
# limits (each row's choices follow the reading in its first cell), and the level on a sequence's card (the sequence's own
# entries, picked for one run).
WIDTHS = (350, 400, 466, 560, 760)
# (the choices whose number depends on the state, and so their form: on another setting; on what there is, the playback devices
# connected, the sequences on this Mac, the units and the entries of a sequence's level)
CHANGES_FORM = {"thd.panes", "gen.panes", "trend.show", "zout.show", "imd.maxOrder", "dac.device", "session.kind", "custom", "pick"}
BY_WHAT_THERE_IS = {"dac.device", "session.kind", "custom", "pick"}


def contexts(p):
    if p == "imp":
        return [T.JIG, T.CONTEXTS[0]]
    if p == "analyzer":
        return T.CONTEXTS[:1]
    if p == "session":
        return T.CONTEXTS + [T.JIG]
    if p == "signal":
        return T.CONTEXTS + [T.JIG] + T.DACS[:1]
    return (T.DACS if p in T.DAC_ONLY else T.CONTEXTS + (T.DACS if p in T.CAPABLE else [])) + T.DEEP.get(p, [])


PAGES = T.ANALOGUE + T.DAC_ONLY + ("imp", "session", "signal", "analyzer")
OPEN = "(async function () { await QA.creator.open({}); for (var i = 0; i < 80 && !document.querySelector('.cr-panels'); i++) { QA.render(); await new Promise(function (r) { setTimeout(r, 50); }); } return !!document.querySelector('.cr-panels'); })()"
# a step with everything its box can hold, and a level with several entries, so that each of the editor's own fields is drawn
FULL = """(async function () {
  var c = QA.S.ui.creator, d = c.draft;
  d.levels = { level: { label: 'Level', side: 'output', default: 'a', custom: 'V', choices: [{ id: 'a', label: '1 V', volts: 1 }, { id: 'b', label: '2 V', volts: 2 }] } };
  d.steps.push(JSON.parse(JSON.stringify(d.steps[0])));
  Object.assign(d.steps[1], { ask: 'Short the inputs', note: 'Bias current', usesPrevious: true, askAfterPrevious: true, limit: -80, onFail: 'stop' });
  c.open = 1; c.rev += 1; QA.render(); QA.renderNow();
  await new Promise(function (r) { setTimeout(r, 400); });
  return document.querySelectorAll('#creator .cr-f').length; })()"""
READ = "(function () { var out = { bad: [], rows: {}, seen: {} }; LAYOUT.cards(document.getElementById('creator'), function (x) { if (out.bad.indexOf(x) < 0) out.bad.push(x); }, out, %s); var w = LAYOUT.whole(); out.whole = w; return out; })()" % json.dumps(EXEMPT)


def forced(width):
    return {"eval": "(function () { var s = document.getElementById('forced') || document.head.appendChild(document.createElement('style')); s.id = 'forced'; "
                    "s.textContent = '#panels .panel, .cr-panels .panel { width: %dpx !important; flex: none !important; max-width: none !important; max-height: none !important; }'; return true; })()" % width}


def show(p):
    return {"eval": f"(async function () {{ await QA.put('/api/v1/view', {{ page: '{p}' }}); for (var i = 0; i < 80 && QA.page() !== '{p}'; i++) await new Promise(function (r) {{ setTimeout(r, 50); }}); QA.render(); QA.renderNow(); return QA.page(); }})()"}


def walk(p, ctx, root="null", picks="true"):
    return {"eval": f"(function () {{ var o = RULES.page('{p}', {json.dumps(ctx)}, {json.dumps(EXEMPT)}, {root}, LAYOUT.judge, {picks}); return o; }})()"}


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("layout"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, srv, ctl
    ctl.shutdown()
    srv.stop()


@pytest.fixture(scope="module", params=[1440, 1280])
def walked(request, served):
    """{page: what the walk found} at one width: every state as the page shows it, then its contexts in cards of each of
    WIDTHS (at 1440); the sequence editor's cards the same."""
    b, srv, ctl = served
    W, got = request.param, {}
    for p in PAGES:
        steps = [show(p), {"eval": T.WALK}, {"eval": LAYOUT}, {"eval": "LAYOUT.whole()"}, walk(p, contexts(p))]
        out = b.run(srv.url + "/", W, 900, T.READY, steps, timeout=600)
        got[p], got[p]["whole"] = out[-1], out[-2]
        if W == 1440:
            out = b.run(srv.url + "/", W, 900, T.READY, [show(p), {"eval": T.WALK}, {"eval": LAYOUT}] + [x for w in WIDTHS for x in (forced(w), walk(p, contexts(p), picks="false"))], timeout=600)
            for w, o in zip(WIDTHS, out[4::2]):
                got[f"{p}, cards of {w}"] = o
    cr = "document.querySelector('.cr-panels')"
    for p in T.ANALOGUE + T.DAC_ONLY:
        ctx = T.CONTEXTS[:1] + (T.DACS if p in T.CAPABLE else [])
        got["the editor, " + p] = b.run(srv.url + "/", W, 900, T.READY, [{"eval": T.WALK}, {"eval": LAYOUT}, {"eval": OPEN}, walk(p, ctx, cr)], timeout=600)[-1]
    out = b.run(srv.url + "/", W, 900, T.READY, [{"eval": T.WALK}, {"eval": LAYOUT}, {"eval": OPEN}, {"eval": READ}, {"eval": FULL}, {"eval": READ}], timeout=600)
    got["the editor’s own fields"], got["the editor’s own fields, a full step"] = out[-3], out[-1]
    return W, got


@need_browser
def test_every_row_of_every_card_is_laid_out_by_the_rules(walked):
    W, got = walked
    bad = [f"{W}: {where}: {x}" for where, g in got.items() for x in g["bad"]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:80])
    # (the walk met both forms of a row, many times, and hundreds of number fields)
    left, top = (sum(g["cards"][k] for g in got.values()) for k in ("left", "top"))
    assert top > 2000 and left > (400 if W == 1440 else 20), (left, top)
    assert sum(g["fields"] for g in got.values()) > 2000
    if W == 1440:
        assert all(got[f"{p}, cards of {w}"]["cards"]["left"] > 0 for p in PAGES for w in WIDTHS), {k: g["cards"] for k, g in got.items()}


@need_browser
def test_a_choice_has_the_form_its_number_of_choices_gives_it(walked):
    """(the rule itself is held in every state by the walk) Every setting with choices that the pages draw is met; those
    whose number of choices depends on another setting are the ones named here."""
    W, got = walked
    forms: dict = {}
    for g in got.values():
        for key, by in g["forms"].items():
            forms.setdefault(key, {}).update(by)
    met = {k for key in forms for k in key.split("+")}
    named = {f"{g}.{k}" for g, k in re.findall(r"R\.pick\('([a-zA-Z]+)', '([a-zA-Z0-9]+)'", JS["panels.js"])}
    assert len(named) > 130 and not sorted(named - met), sorted(named - met)
    first = {k for g in got.values() for k in g.get("project", {})}
    # (DSD file format: with a file route alone)
    assert first <= PROJECT_FIRST and PROJECT_FIRST - first <= {"dac.dsdFile"}, (first ^ PROJECT_FIRST)
    both = {k for k, by in forms.items() if len(set(by.values())) > 1 and k not in EXEMPT and k not in first}
    assert both | BY_WHAT_THERE_IS == CHANGES_FORM, both
    assert {"range", "weight"} <= {k.split(".")[1] for k, by in forms.items() if "." in k and set(by.values()) == {"pulldown"}}
    for key in ("side", "dut", "graded", "onFail", "usesPrevious", "askAfterPrevious"):              # (the editor's own)
        assert set(forms[key].values()) == {"segments"}, (key, forms[key])


@need_browser
def test_the_window_s_figures_paths_and_labels(walked):
    W, got = walked
    bad = [f"{W}: {where}: {x}" for where, g in got.items() if "whole" in g for x in g["whole"]["bad"]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:60])
    assert sum(g["whole"]["figures"] for g in got.values() if "whole" in g) > 1000


@need_browser
def test_a_folded_card_keeps_its_width_in_every_layout(served):
    """A card is a size container, which takes no width from what it holds: folded, it is as wide as it was open."""
    b, srv, ctl = served
    read = "(function () { var p = document.querySelector('#panels .panel[data-panel=\"band\"]'), r = p.getBoundingClientRect(); return { folded: p.classList.contains('folded'), w: Math.round(r.width) }; })()"
    for arr in "ABCD":
        out = b.run(srv.url + "/", 1440, 900, T.READY, [show("thd"), {"eval": f"QA.S.ui.folded = {{}}; QA.arrange('{arr}'); QA.render(); QA.renderNow(); true"}, {"wait": 300}, {"eval": read},
                                                        {"eval": "document.querySelector('#panels .panel[data-panel=\"band\"] .panel-fold').click(); QA.render(); QA.renderNow(); true"}, {"wait": 200}, {"eval": read}])
        was, now = [x for x in out if isinstance(x, dict)]
        assert not was["folded"] and now["folded"] and was["w"] == now["w"] > 250, (arr, was, now)


@need_browser
def test_a_press_on_a_choice_of_the_editor_s_own_writes_it(served):
    """The segmented buttons of the sequence editor's own fields write what their pulldowns did, by the pointer and by the
    arrow keys, and the words beside a choice do not press one."""
    b, srv, ctl = served
    press = lambda key, v: {"eval": f"document.querySelector('#creator .segs button[data-cs=\"{key}\"][data-v=\"{v}\"]').click(); QA.render(); QA.renderNow(); true"}  # noqa: E731
    state = {"eval": "(function () { var c = QA.S.ui.creator.draft, s = c.steps[0], on = document.querySelector('#creator .segs button[data-cs=\"graded\"].on'); return { limit: s.limit, onFail: s.onFail, dut: (c.session || {}).dut, on: on && on.dataset.v }; })()"}
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        {"eval": OPEN}, {"eval": "QA.creator.limitAdd(0); QA.render(); QA.renderNow(); true"}, state, press("onFail", "stop"), state, press("graded", "yes"), state,
        {"eval": "document.querySelector('#creator .segs button[data-creator=\"dut\"][data-v=\"none\"]').click(); QA.render(); QA.renderNow(); true"}, state,
        {"eval": "Array.prototype.find.call(document.querySelectorAll('#creator .cr-f > span'), function (x) { return x.textContent === 'Runs with'; }).click(); QA.render(); QA.renderNow(); true"}, state])
    first, fail, same, dut, words = [x for x in out if isinstance(x, dict)]
    assert first["on"] == "yes" and first["limit"] is None
    assert fail["onFail"] == "stop" and same == fail                    # (Off closes the bar: tests/test_ui_rules_pattern.py)
    assert dut["dut"] == "none" and words == dut


# -- the choices whose number depends on what there is ------------------------------------------------------------------------------
@need_browser
def test_a_choice_made_from_what_there_is_has_the_form_its_number_gives_it(served):
    """The playback devices, the sequences and a level's entries, four of them and five: segmented buttons, then a pulldown; and
    a device chosen that is no longer there is shown as the choice in both, not to be pressed, and is no choice counted."""
    b, srv, ctl = served
    dac = json.dumps({"session": {"dut": "none"}, "dac": {"source": "Audio device", "format": "PCM", "device": "gone"}})
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        show("dac"), {"eval": T.WALK}, {"eval": """(function () { var S = RULES.clone(QA.S.server.settings), o = JSON.parse(%s), keep = QA.S.server.dac; Object.keys(o).forEach(function (g) { Object.assign(S[g], o[g]); });
          var at = function (n) { QA.S.server.dac = Object.assign({}, keep, { computerPlays: 'device', devices: Array.from({ length: n }, function (x, i) { return { id: 'd' + i, name: 'DAC ' + i, rates: [48000] }; }) });
            var c = RULES.draw('dac', S, true).querySelector('[data-ck="dac.device"]'), on = c.tagName === 'SELECT' ? c.options[c.selectedIndex] : c.querySelector('[aria-checked="true"]');
            return [c.tagName, on.textContent, c.tagName === 'SELECT' || on.disabled, c.querySelectorAll('button:not(.gone), option').length]; };
          var r = { device: [at(4), at(5)] }; QA.S.server.dac = keep; return r; })()""" % json.dumps(dac)},
        show("session"), {"eval": """(function () { var S = RULES.clone(QA.S.server.settings), keep = QA.S.server.recipes; S.session.kind = '';
          var at = function (n) { QA.S.server.recipes = keep.filter(function (r) { return r.kind === 'builtin'; }).slice(0, n); return RULES.draw('session', S, true).querySelector('[data-ck="session.kind"]').tagName; };
          var r = { kind: [at(3), at(4)] }; QA.S.server.recipes = keep; return r; })()"""},
        {"eval": OPEN}, {"eval": """(function () { var c = QA.S.ui.creator, d = c.draft; c.open = 0;
          var at = function (n, side) { d.levels = { level: { label: 'Level', side: side, default: 'c0', choices: Array.from({ length: n }, function (x, i) { return { id: 'c' + i, label: (i + 1) + ' V', volts: i + 1 }; }) } }; c.rev += 1; QA.render(); QA.renderNow();
            return [document.querySelector('#creator [data-ck^="creator=pick"]').tagName, document.querySelector('#creator [data-ck^="cl=custom"]').tagName]; };
          return { entries: [at(4, 'output'), at(5, 'input')] }; })()"""}])
    got = {k: v for x in out if isinstance(x, dict) for k, v in x.items()}
    assert got["device"] == [["DIV", "Not attached", True, 4], ["SELECT", "Not attached", True, 6]], got
    assert got["kind"] == ["DIV", "SELECT"] and [x[0] for x in got["entries"]] == ["DIV", "SELECT"], got
    assert {x[1] for x in got["entries"]} == {"DIV", "SELECT"}, got


# -- one threshold, long labels and long names ---------------------------------------------------------------------------------------
@need_browser
def test_every_kind_of_card_puts_its_label_left_at_350_px(served):
    """The four kinds of card, measured the same way, by their outer width: over the control at 349 px, at its left at 350."""
    b, srv, ctl = served
    out = b.run(srv.url + "/", 1440, 900, T.READY, [show("session"), {"eval": """(function () { var host = document.body.appendChild(document.createElement('div')); host.style.cssText = 'position: fixed; left: 0; top: 0'; document.getElementById('app').appendChild(host);
      var r = {}; ['panel', 'cr-sec', 'cr-box', 'cr-level'].forEach(function (k) { r[k] = [349, 350].map(function (w) {
        host.innerHTML = '<div class="' + k + '" style="width: ' + w + 'px; box-sizing: border-box"><div class="row" data-fit="1"><div class="row-label"><span>Label</span></div><div class="field"><input></div></div></div>';
        var row = host.querySelector('.row'), a = row.children[0].getBoundingClientRect(), c = row.children[1].getBoundingClientRect(); return c.left > a.left + 20 ? 'left' : 'top'; }); }); host.remove(); return r; })()"""}])[-1]
    assert out == {k: ["top", "left"] for k in ("panel", "cr-sec", "cr-box", "cr-level")}, out


@need_browser
def test_a_tall_label_parts_no_lines_and_a_name_without_a_space_stays_in_its_column(served):
    """In a card of 760 and of 350 px: a label of five lines leaves the lines under the control together, at their usual 4 px; a
    name of 60 characters with no space (a label, a device, a sequence) stays in its column, its button and its card."""
    b, srv, ctl = served
    out = b.run(srv.url + "/", 1440, 900, T.READY, [show("session"), {"eval": """(function () { var host = document.createElement('div'); host.style.cssText = 'position: fixed; left: 0; top: 0'; document.getElementById('app').appendChild(host);
      var long = 'Playbackdevicewithaverylongnameandnospaceanywhereinitatall12', words = 'A label of a good many words that takes five lines or more at the left of its control in a card of this width, however it is read';
      var R = function (e) { return e.getBoundingClientRect(); }, r = [];
      [350, 760].forEach(function (w) {
        var C = QA.choice({ attrs: 'data-x="1"', value: 'a', name: long, options: ['a', 'b', 'c'].map(function (v) { return { v: v, label: long + v }; }) });
        host.innerHTML = '<div class="panel" style="width: ' + w + 'px; box-sizing: border-box">'
          + '<div class="row" data-fit="1"><div class="row-label"><span>' + words + words + words + '</span></div><div class="field"><input></div><div class="hint fact">One</div><div class="hint warn">Two</div><div class="hint bad">Three</div></div>'
          + '<div class="row" data-fit="1"><div class="row-label"><span>' + long + '</span></div><div class="field"><input></div></div>'
          + '<div class="row" data-fit="' + C.fit + '"><div class="row-label"><span>' + long + '</span></div>' + C.html + '</div>'
          + '<label class="cr-f" data-fit="1"><span>' + long + '</span><span class="field"><input></span></label></div>';
        var p = R(host.firstChild), rows = host.querySelectorAll('.row, .cr-f'), k = rows[0].children;
        var gaps = [2, 3, 4].map(function (i) { return Math.round(R(k[i]).top - R(k[i - 1]).bottom); });
        var out = []; host.querySelectorAll('.row-label span, .cr-f > span, .segs, .segs button').forEach(function (e) { var q = document.createRange(); q.selectNodeContents(e); q = q.getBoundingClientRect(); if (q.right > p.right - 14 || e.scrollWidth > e.clientWidth + 1 && e.tagName === 'BUTTON') out.push(e.tagName); });
        [1, 3].forEach(function (i) { var q = document.createRange(); q.selectNodeContents(rows[i].firstChild); if (q.getBoundingClientRect().right > R(rows[i].children[1]).left + 1) out.push('label into control, ' + i); });
        r.push({ w: w, gaps: gaps, tall: R(k[0]).height > R(k[4]).bottom - R(k[1]).top, out: out }); });
      host.remove(); return r; })()"""}])[-1]
    assert [x["gaps"] for x in out] == [[4, 4, 4]] * 2 and all(x["tall"] for x in out) and all(not x["out"] for x in out), out


# -- what a screen reader hears ------------------------------------------------------------------------------------------------------
@need_browser
def test_a_unit_is_heard_once_and_the_temperature_s_unit_by_the_arrows(served):
    """A field whose name says its unit is not described by it too; every other is, the sequence editor's own among them; the
    arrow keys move between °C and °F as in every group of buttons."""
    b, srv, ctl = served
    heard = """(function () { var one = function (root) { return Array.prototype.filter.call(root.querySelectorAll('.field input'), function (e) { return e.getClientRects().length; }).map(function (e) {
        var by = (e.getAttribute('aria-describedby') || '').split(' ').map(function (i) { return document.getElementById(i); }).filter(Boolean), f = e.closest('.field'), u = Array.prototype.find.call(f.children, function (x) { return x.tagName === 'SPAN'; });
        if (!u || !u.textContent.trim()) return null; var name = ' ' + e.getAttribute('aria-label').replace(/[(),]/g, ' ') + ' ', unit = u.textContent.trim();
        return (name.indexOf(' ' + unit + ' ') >= 0 ? 1 : 0) + (by.indexOf(u) >= 0 ? 1 : 0) === 1 ? null : e.getAttribute('aria-label') + ' (' + unit + ')'; }).filter(Boolean); };
      window.__heard = one; return one(document.getElementById('panels')); })()"""
    pages = [x for p in ("thd", "wave", "zout", "signal", "session", "dac") for x in (show(p), {"eval": heard})]
    out = b.run(srv.url + "/", 1440, 900, T.READY, pages + [
        {"eval": "QA.S.ui.sheet = null; QA.render(); QA.renderNow(); (function () { var g = document.querySelector('#panels .temp-unit'), b = g.querySelector('[aria-checked=\"true\"]'); b.focus(); return [g.getAttribute('role'), b.dataset.u, b.tabIndex, g.querySelectorAll('button')[1].tabIndex]; })()"},
        {"key": "ArrowRight", "code": "ArrowRight", "vk": 39}, {"eval": "[document.activeElement.dataset.u, document.activeElement.tabIndex]"},
        {"eval": OPEN}, {"eval": FULL}, {"eval": "__heard(document.getElementById('creator'))"},
        {"eval": "(function () { var c = QA.S.ui.creator; c.draft.steps.push({ meas: 'rest', seconds: 60 }); c.open = c.draft.steps.length - 1; QA.render(); QA.renderNow(); var e = document.querySelector('#creator input[data-cs=seconds]'); return [e.closest('.cr-f').firstElementChild.textContent, document.getElementById(e.getAttribute('aria-describedby').split(' ')[0]).textContent]; })()"}], timeout=300)
    lists = [x for x in out if isinstance(x, list)]
    assert lists[:6] == [[]] * 6, lists[:6]
    assert lists[6] == ["radiogroup", "C", 0, -1] and lists[7] == ["F", 0], lists[6:8]
    assert lists[8] == [] and lists[9] == ["Length", "s"], lists[8:]


@need_browser
def test_the_popover_says_its_words_and_the_i_that_it_is_open_only_while_it_is(served):
    b, srv, ctl = served
    st = {"eval": "(function () { var p = document.getElementById('infoPop'), d = document.getElementById(p.getAttribute('aria-describedby')); return { said: d ? d.textContent.length > 40 : false, open: !p.classList.contains('hidden'), marked: document.querySelectorAll('.info[aria-expanded=true]').length }; })()"}
    out = b.run(srv.url + "/", 1440, 900, T.READY, [T.go("thd"), st, T.focus('#panels .info[data-for="thd.band"]'), T.ENTER, st, {"eval": "QA.forget('panels'); QA.render(); QA.renderNow(); true"}, st, T.ESC, st,
                                                    T.focus('#panels .info[data-for="thd.band"]'), T.ENTER, {"eval": "QA.S.server.view.page = 'fr'; QA.render(); QA.renderNow(); true"}, st, show("thd")], timeout=300)
    a, opened, drawn, shut, gone = [x for x in out if isinstance(x, dict)]
    assert not a["open"] and a["marked"] == 0 and opened == {"said": True, "open": True, "marked": 1} == drawn, (a, opened, drawn)
    assert not shut["open"] and shut["marked"] == 0 and not gone["open"] and gone["marked"] == 0, (shut, gone)


def test_the_style_sheet_has_a_rule_for_each_room_a_control_may_need():
    """panels.js names the rooms a control may need (QA.FITS); app.css has a rule for each: the label at the left from the card
    that holds it in 58 %, never one under 350 px (320 inside); segmented buttons on one line from the card that holds them."""
    fits = [int(x) for x in re.search(r"const FITS = \[([\d, ]+)\]", JS["panels.js"]).group(1).split(",")]
    left = {int(n): int(w) for w, n in re.findall(r'@container card \(min-width: (\d+)px\) \{ :is\(\.row, \.cr-f\)\[data-fit="(\d)"\] \{ display: grid;', CSS)}
    line = {int(n): int(w) for w, n in re.findall(r'@container card \(min-width: (\d+)px\) \{ \[data-fit="(\d)"\] > \.segs \{ flex-flow: row;', CSS)}
    assert left == {i + 1: max(320, math.ceil(f / 0.58)) for i, f in enumerate(fits)}
    assert line == {i + 1: f for i, f in enumerate(fits)}
    assert "[data-fit] { grid-template-columns: 42% minmax(0, 1fr); grid-template-rows: repeat(12, auto) minmax(0, 1fr); }" in CSS and "--num-most: 200px" in CSS


def test_no_caller_chooses_a_control_s_form():
    """One builder draws every choice of a setting; the window's own code writes no pulldown or segmented buttons past it, but
    for the exceptions."""
    js = JS["panels.js"]
    assert not re.search(r"\bR\.(?:sel|seg)\(", js) and js.count("QA.PULLDOWN_FROM = 5;") == 1
    # (`held` rewrites the saved loads' pulldown, "/<select data-part=" to "`<select disabled …": no control of its own)
    drawn = [x for x in re.findall(r".<select [^>]{0,12}", js) if not x.startswith("/") and "`<select disabled" not in x]
    assert len(drawn) == 2, drawn                     # (QA.choice's, and the person's saved parts, EXEMPT)
    # (QA.choice, the unit of the room temperature, and `held` again, which names them twice)
    assert js.count('class="segs ') == 4 and js.count('class="segs held ') == 1 and 'class="segs temp-unit"' in js
    # (no caller gives a form; each names what the choice is of, by which the window finds it again in its other form)
    calls = [x for f in ("panels.js", "creator.js", "pages.js", "main.js") for x in re.findall(r"QA\.choice\(\{.*?\}\)", JS[f], re.S)]
    assert len(calls) == 7 and all(not re.search(r"\bform\b", x) and "ck:" in x for x in calls), calls
    fields = set(re.findall(r"<select data-(?:cs|cl|cc|creator)=\"(\w+)\"", JS["creator.js"]))
    assert fields == {"unit", "copyFrom", "addMeas", "preset", "meas"} and fields <= set(EXEMPT)


def test_the_link_to_the_finder_names_what_it_shows_and_sends_nothing_new():
    """Where a path stood there is a name and the link; the link sends the place the app itself gave, on the route that shows
    only what lies in the projects folder, the open project or the sequence folder."""
    js = JS["panels.js"]
    for row in ("'Location', baseName(info.path)", "'Copy saved to', baseName(copyFolder)", "'Projects folder', baseName((QA.S.server.app || {}).dataDir)"):
        assert row in js, row
    assert js.count(">Reveal in Finder</button>") == 1 and "Show in Finder" not in js + JS["main.js"] + JS["pages.js"]


def test_the_stated_minimum_macos_is_13_3_where_a_person_and_the_system_read_it(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_app as M
    monkeypatch.setattr(M, "make_icns", lambda src, dest: dest.write_bytes(b""))
    monkeypatch.setattr(M.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["make_app.py", "--dest", str(tmp_path)])
    M.main()
    info = plistlib.loads((tmp_path / "Timbrescope.app" / "Contents" / "Info.plist").read_bytes())
    assert info["LSMinimumSystemVersion"] == "13.3"
    assert "macOS 13.3 or later" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_rules_are_written_down_and_listed_with_the_documents():
    doc = (ROOT / "docs" / "ui-rules.md").read_text(encoding="utf-8")
    assert "22 December 2026" in doc and "## Decided, not built yet" in doc
    # (the README names the list of the documents, and that list names this one)
    assert "](docs/README.md)" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "](ui-rules.md)" in (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    for name in re.findall(r"`(test_\w+\.py)`", doc):
        assert (ROOT / "tests" / name).is_file(), name
    for fn in re.findall(r"`(?:R|QA)\.(\w+)", doc):
        assert re.search(r"(?:^    " + fn + r"\(|QA\." + fn + r"\b)", JS["panels.js"] + JS["core.js"] + JS["main.js"], re.M), fn
