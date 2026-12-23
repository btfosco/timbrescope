"""A change of layout or wording takes no protection away (docs/ui-rules.md), in a rendering browser (tests/browser.py):

- every warning and refusal that the settings gave in 0.57.0 stands under the same control, in the same state, with what it
  said, whether Show descriptions is on or off; and what a setting can do to the device or to a reading is in its (i)'s
  popover before anything else (tests/fixtures/ui_protection.json, a probe for each; tests/rules_protection.js reads them);
- the choice already made is inert: nothing is sent, no draft changes, no limit and no level of a sequence is lost;
- a choice is written one way, whichever form it has, so that an earlier write's late refusal never decides over it;
- a choice that changes its form keeps the keyboard, and an entry that is no longer offered is never sent;
- no popover stands over a dialog, and the hookup sheet's (i)s open in the sheet."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser

ROOT = Path(__file__).resolve().parents[1]
PROBES = json.loads((ROOT / "tests" / "fixtures" / "ui_protection.json").read_text(encoding="utf-8"))
LOOK = (ROOT / "tests" / "rules_protection.js").read_text(encoding="utf-8")
OPEN = "(async function () { await QA.creator.open({}); for (var i = 0; i < 80 && !document.querySelector('.cr-panels'); i++) { QA.render(); await new Promise(function (r) { setTimeout(r, 50); }); } return !!document.querySelector('.cr-panels'); })()"
# every settings write of the window noted, and answered when the test says so: window.__sent, window.__answer(i, refusal)
HOLD = """(function () {
  window.__sent = []; window.__wait = []; var real = window.__patch || (window.__patch = QA.patch);
  QA.patch = function (url, body) { if (url !== '/api/v1/settings') return real(url, body); __sent.push(body); return new Promise(function (a, b) { __wait.push([a, b, body]); }); };
  window.__answer = async function (i, why) { var w = __wait[i];
    if (why) w[1](new Error(why)); else { var s = JSON.parse(JSON.stringify(QA.S.server.settings)); Object.keys(w[2]).forEach(function (g) { Object.assign(s[g], w[2][g]); }); w[0]({ settings: s }); }
    await new Promise(function (r) { setTimeout(r, 90); }); QA.render(); QA.renderNow(); return true; };
  return true; })()"""
FREE = {"eval": "QA.patch = window.__patch || QA.patch; QA.S.ui.fieldErr = {}; true"}


def press(sel):
    return {"eval": f"(function () {{ var b = document.querySelector({json.dumps(sel)}); b.click(); return !!b; }})()"}


def ev(js):
    return {"eval": f"(function () {{ return {{ got: {js} }}; }})()"}


def got(out):
    return [x["got"] for x in out if isinstance(x, dict) and "got" in x]


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("protection"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, srv, ctl
    ctl.shutdown()
    srv.stop()


# -- what 0.57.0 warned of -------------------------------------------------------------------------------------------------------
def test_every_warning_refusal_and_consequence_of_0_57_0_is_where_it_belongs(served):
    b, srv, ctl = served
    bad = []
    for page in sorted({p["page"] for p in PROBES}):
        mine = [p for p in PROBES if p["page"] == page]
        out = b.run(srv.url + "/", 1440, 900, T.READY, [T.go(page), {"eval": T.WALK}, {"eval": LOOK}, {"eval": f"PROTECT.look({json.dumps(mine)})"}], timeout=300)
        bad += out[-1]
    assert not bad, f"{len(bad)} of {len(PROBES)}:\n" + "\n".join(bad)
    assert len(PROBES) > 240 and {p["place"] for p in PROBES} == {"warn", "bad", "fact", "text", "choice", "popover"}


def test_what_to_know_before_a_change_is_of_a_setting_the_topic_serves():
    from app import settings as ST
    for t, v in T.HELP.items():
        for k, text in (v.get("risks") or {}).items():
            assert text.endswith(".") and "—" not in text, (t, k, text)
            if "." in k:
                g, name = k.split(".")
                assert ST.SCHEMA[g][name].topic == t, (t, k)
            else:
                assert (t, k) in {("project_setup", "card"), ("hookup", "Hookup confirmation")}, (t, k)


# -- a choice already made ---------------------------------------------------------------------------------------------------------
def test_a_press_on_the_choice_already_made_sends_nothing(served):
    """On a page: no request, for a choice that writes one setting and for one that writes two; a choice whose last write was
    refused is sent again; and pressing the choice still drawn as made takes back one that is on its way."""
    b, srv, ctl = served
    on, off = '#panels button[data-set="thd.round"][data-v="On"]', '#panels button[data-set="thd.round"][data-v="Off"]'
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": HOLD}, ev("QA.settings().thd.round"), press(on), press('#panels button[data-set="path.mode"].on, #panels button[data-set="thd.drive"].on'), ev("__sent.length"),
        press(off), press(off), ev("__sent.length"), press(on), ev("JSON.stringify(__sent)"),
        {"eval": "__answer(0).then(function () { return __answer(1, 'thd.round: refused for the test'); })"},
        ev("[document.querySelector('#panels [data-ck=\"thd.round\"]').dataset.refused || '', QA.S.ui.fieldErr['thd.round'] ? 'said' : '']"),
        {"wait": 120}, press("#panels button[data-set=\"thd.round\"].on"), ev("__sent.length"), FREE,
        T.go("tvf"), {"eval": HOLD}, press('#panels button[data-set="dac.source"].on'), ev("__sent.length"), FREE], timeout=300)
    first, none, one, both, refused, again, two = got(out)
    assert first == "On" and none == 0 and one == 1, (first, none, one)
    assert json.loads(both) == [{"thd": {"round": "Off"}}, {"thd": {"round": "On"}}]
    assert refused == ["1", "said"] and again == 3 and two == 0, (refused, again, two)


def test_a_press_on_the_choice_already_made_leaves_a_sequence_as_it_is(served):
    """The two cases that lost something: a step's limit (Limit checking enabled, pressed again) and a level that a setting
    follows (its side, pressed again); the draft stays clean."""
    b, srv, ctl = served
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        {"eval": OPEN},
        {"eval": """(function () { var c = QA.S.ui.creator, d = c.draft; d.levels = { level: { label: 'Level', side: 'output', default: 'a', choices: [{ id: 'a', label: '1 V', volts: 1 }] } };
            d.steps = [{ meas: 'noise', settings: { noise: { snrRef: { level: 'dBV' } } }, limit: -90, onFail: 'stop' }]; c.open = 0; c.dirty = false; window.__rev = c.rev; window.__draft = JSON.stringify(d); QA.render(); QA.renderNow(); return true; })()"""},
        ev("[document.querySelector('#creator button[data-cs=\"graded\"].on').dataset.v, document.querySelector('#creator button[data-cl=\"side\"].on').dataset.v]"),
        press('#creator button[data-cs="graded"].on'), press('#creator button[data-cl="side"].on'), press('#creator button[data-cs="onFail"].on'), press('#creator button[data-creator="dut"].on'),
        press('#creator .cr-panels .segs[data-form] button.on'), {"eval": "QA.render(); QA.renderNow(); true"},
        ev("[JSON.stringify(QA.S.ui.creator.draft) === __draft, QA.S.ui.creator.rev === __rev, QA.S.ui.creator.draft.steps[0].limit]"),
        press('#creator button[data-cs="graded"][data-v="no"]'), {"eval": "QA.render(); QA.renderNow(); true"}, ev("QA.S.ui.creator.draft.steps[0].limit")], timeout=300)
    on, same, off = got(out)
    assert on == ["yes", "output"] and same == [True, True, -90] and off is False, (on, same, off)


def test_the_later_of_two_quick_choices_decides_whatever_the_earlier_one_answers(served):
    """Two choices, the first one's answer held and then a refusal: the second stands, with no refusal under it; the same for
    segmented buttons and for a pulldown."""
    b, srv, ctl = served
    seg = lambda v: press(f'#panels button[data-set="thd.harm"][data-v="{v}"]')  # noqa: E731
    sel = lambda v: {"eval": f"(function () {{ var s = document.querySelector('#panels select[data-set=\"thd.avg\"]'); s.value = '{v}'; s.dispatchEvent(new Event('change', {{ bubbles: true }})); return true; }})()"}  # noqa: E731
    now = lambda k: ev(f"[QA.settings().thd.{k}, !!QA.S.ui.fieldErr['thd.{k}'], !!document.querySelector('#panels [data-ck=\"thd.{k}\"]').closest('.row').querySelector('.hint.bad')]")  # noqa: E731
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": HOLD}, seg("H5"), seg("Band"), {"eval": "__answer(1)"}, now("harm"), {"eval": "__answer(0, 'thd.harm: refused late')"}, now("harm"),
        {"eval": HOLD}, sel(4), sel(8), {"eval": "__answer(1)"}, {"eval": "__answer(0, 'thd.avg: refused late')"}, now("avg"), FREE], timeout=300)
    second, late, pulldown = got(out)
    assert second == ["Band", False, False] and late == second, (second, late)
    assert str(pulldown[0]) == "8" and pulldown[1:] == [False, False], pulldown


# -- a choice that changes its form ------------------------------------------------------------------------------------------------
STATE = """(function () { window.__set = async function (g, o) { Object.assign(QA.S.server.settings[g], o); QA.render(); QA.renderNow(); await new Promise(function (r) { setTimeout(r, 30); }); return true; };
  window.__at = function () { var a = document.activeElement, c = a && a.closest('[data-ck]'); return [c ? c.dataset.ck : a && a.className, a.tagName]; }; return true; })()"""


@pytest.mark.parametrize("page,key,few,many", [
    ("thd", "thd.panes", {"view": "Spectrum"}, {"view": "Residual"}), ("trend", "trend.show", {"signal": "Listen"}, {"signal": "Tone"}),
    ("zout", "zout.show", {"side": "Input"}, {"side": "Output"}), ("imd", "imd.maxOrder", {"std": "Three-tone"}, {"std": "SMPTE"})])
def test_a_choice_that_changes_its_form_keeps_the_keyboard(served, page, key, few, many):
    b, srv, ctl = served
    focus = {"eval": f"(function () {{ var c = document.querySelector('#panels [data-ck=\"{key}\"]'); (c.tagName === 'SELECT' ? c : c.querySelector('button.on') || c.querySelector('button')).focus(); return true; }})()"}
    put = lambda o: {"eval": f"__set('{page}', {json.dumps(o)})"}  # noqa: E731
    out = b.run(srv.url + "/", 1440, 900, T.READY, [T.go(page), {"eval": STATE}, put(few), focus, ev("__at()"), put(many), ev("__at()"), put(few), ev("__at()")], timeout=300)
    assert got(out) == [[key, "BUTTON"], [key, "SELECT"], [key, "BUTTON"]], got(out)


def test_a_pulldown_open_while_its_choices_change(served):
    """Drawn again as its list shuts, by Escape or Tab too; an entry chosen that is no longer offered is not sent, and that is
    said; one that still is, is sent, though the setting is segmented buttons by then."""
    b, srv, ctl = served
    pop = {"eval": "(function () { var s = document.querySelector('#panels select[data-ck=\"zout.show\"]'); s.focus(); s.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 })); return QA.S.selectOpen === s; })()"}
    put = lambda o: {"eval": f"__set('zout', {json.dumps(o)})"}  # noqa: E731
    form = ev("document.querySelector('#panels [data-ck=\"zout.show\"]').tagName")
    choose = lambda v: {"eval": f"(function () {{ var s = document.querySelector('#panels select[data-ck=\"zout.show\"]'); s.value = '{v}'; s.dispatchEvent(new Event('change', {{ bubbles: true }})); QA.render(); QA.renderNow(); return true; }})()"}  # noqa: E731
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("zout"), {"eval": STATE}, put({"side": "Output", "show": "Impedance"}), {"eval": HOLD}, pop, put({"side": "Input"}), form, T.ESC, {"wait": 60}, {"eval": "QA.render(); QA.renderNow(); true"}, form, ev("__at()"),
        put({"side": "Output"}), pop, put({"side": "Input"}), {"tab": 1}, {"wait": 60}, {"eval": "QA.render(); QA.renderNow(); true"}, form,
        put({"side": "Output"}), pop, put({"side": "Input"}), choose("Damping factor"), ev("[__sent.length, QA.toastLog[QA.toastLog.length - 1]]"), form,
        put({"side": "Output"}), pop, put({"side": "Input"}), choose("Phase"), ev("JSON.stringify(__sent)"), FREE], timeout=300)
    held, shut, at, tabbed, gone, after, sent = got(out)
    assert held == "SELECT" and shut == "DIV" and at == ["zout.show", "BUTTON"] and tabbed == "DIV", (held, shut, at, tabbed)
    assert gone[0] == 0 and "“Damping factor” is no longer available. Not changed." in gone[1] and after == "DIV", (gone, after)
    assert json.loads(sent) == [{"zout": {"show": "Phase"}}]


# -- the hookup sheet and the popover ------------------------------------------------------------------------------------------------
def test_no_popover_stands_over_a_dialog(served):
    """One held open by a click closes as the hookup sheet opens (Run by its key, the hookup not confirmed), and none opens under
    it; in the sheet an (i) opens its topic in the sheet itself, folded after its first paragraph, and the pointer opens nothing."""
    b, srv, ctl = served
    ctl.revoke_hookup() if hasattr(ctl, "revoke_hookup") else None
    pop = ev("[!document.querySelector('#infoPop').classList.contains('hidden'), !!document.querySelector('#sheet:not(.hidden) .hookup-dialog'), !!document.querySelector('#sheet .hookup-dialog #topicBox'), !!document.querySelector('#sheet #topicBox details.hint-fold:not([open])')]")
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": "(function () { QA.lastPointer = Date.now(); var b = document.querySelector('#panels .info[data-for=\"thd.band\"]'); b.scrollIntoView({ block: 'center' }); b.click(); return true; })()"}, pop,
        {"eval": "QA.command('check'); true"}, T.SETTLE, T.SETTLE, pop,
        {"eval": "QA.openPop(document.querySelector('#panels .info[data-for=\"thd.band\"]'), 'click'); true"}, pop,
        {"eval": "(function () { var b = document.querySelector('#sheet .info[data-topic=\"check\"]'); b.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })); return true; })()"}, {"wait": 450}, pop,
        {"eval": "(function () { document.querySelector('#sheet .info[data-topic=\"check\"]').click(); return true; })()"}, T.SETTLE, pop, {"eval": "QA.closeSheet(); QA.render(); QA.renderNow(); true"}], timeout=300)
    held, opened, under, over, topic = got(out)
    assert held == [True, False, False, False] and opened == [False, True, False, False], (held, opened)
    assert under == opened and over == opened and topic == [False, True, True, True], (under, over, topic)
