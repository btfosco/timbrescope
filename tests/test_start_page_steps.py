"""The start page (0.56.0): a new project in four numbered steps, each closed until the ones before it are answered; one
window to open, delete and import projects; all project settings in one file, without the device's details.

Demo mode only: a simulated analyzer. A deleted project goes to a folder of the test's own, never to this computer's Trash."""
import json
import os
import re
import threading
from pathlib import Path

import pytest

from app import canned
from app import settings as ST
from app import store as SR
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from browser import Browser, available
from test_window_js import app, window_js_async  # noqa: F401  (skips off macOS)
from test_new_project_asks import DACS, TERMS

need_browser = pytest.mark.skipif(not available(), reason="needs Google Chrome and node")
AMP = next(r["id"] for r in canned.load() if r["id"].startswith("amp-"))

FORM = r"""
  QA.setTerms(%s); QA.renderNow = function () {}; var posts = [], toasts = []; QA.toast = function (t) { toasts.push(t); };
  QA.post = function (p, b) { posts.push([p, JSON.parse(JSON.stringify(b || {}))]); return Promise.resolve({ project: { name: b.name } }); };
  QA.S.projects = { projects: [{ id: 'Line stage.qa403', path: '/p/Line stage.qa403', name: 'Line stage' }, { id: 'A - B.qa403', path: '/p/A - B.qa403', name: 'A/B' }], prefs: {} };
  var act = function (a, d) { return QA.actions[a]({ dataset: d || {} }); };
  var how = function (v) { return act('new-how', { v: v }); }, seq = function (v) { return act('new-seq', { v: v }); };
  var wire = function (k, v) { return act('new-wiring', { key: k, v: v, q: QA.wiringMark() }); };      // (a button of the page as it is now)
  var look = function () {
    var h = QA.pages.welcome(), out = { html: h, steps: {} };
    (h.match(/<li class="wstep[\s\S]*?<\/li>/g) || []).forEach(function (x) {
      var n = x.match(/data-step="(\d)"/)[1], all = x.match(/<(button|input|select)\b[^>]*>/g) || [], ctl = all.filter(function (c) { return !/class="info"/.test(c); });
      out.steps[n] = { cls: x.match(/class="wstep ?([a-z]*)"/)[1], current: /^<li[^>]*aria-current="step"/.test(x), off: /<div class="wdo"[^>]*aria-disabled="true"/.test(x), tied: /<div class="wdo"[^>]*aria-describedby="wNeed"/.test(x),
        info: all.filter(function (c) { return /class="info"/.test(c) && !/ disabled/.test(c); }).length,
        num: (x.match(/class="wnum"[^>]*>(\d)</) || [])[1], n: ctl.length, live: ctl.filter(function (c) { return !/ disabled/.test(c); }).length,
        checked: ctl.filter(function (c) { return / checked| class="on"/.test(c); }).map(function (c) { return (c.match(/data-key="(\w+)"/) || ['', c.match(/data-act="([\w-]+)"/)[1]])[1] + ':' + c.match(/data-v="([^"]*)"/)[1]; }),
        aria: ctl.filter(function (c) { return /role="radio"/.test(c) && / aria-checked="true"/.test(c); }).map(function (c) { return (c.match(/data-key="(\w+)"/) || ['', c.match(/data-act="([\w-]+)"/)[1]])[1] + ':' + c.match(/data-v="([^"]*)"/)[1]; }),
        need: QA.unesc((x.match(/id="wNeed"[^>]*>([^<]*)</) || [])[1] || ''), text: QA.unesc(x.replace(/<option[\s\S]*?<\/option>/g, ' ').replace(/<[^>]+>/g, ' ')).replace(/[\s ]+/g, ' ') };
    });
    out.next = Object.keys(out.steps).filter(function (n) { return out.steps[n].current; }).join();
    out.text = QA.unesc(h.replace(/<option[\s\S]*?<\/option>/g, ' ').replace(/<[^>]+>/g, ' ')).replace(/[\s ]+/g, ' ');
    return out;
  };
  var out = {};
  %s
  out.posts = posts; out.toasts = toasts; done(out);"""


def form(app_, script, setup=None):
    c, ctl, tmp = app_
    if setup:
        setup(ctl)
    if ctl.session is not None:
        ctl.close_project()
    got = window_js_async(tmp, FORM % (TERMS, script), ctl.state(), c.schema())
    assert "thrown" not in got, got
    return got


def closed(s):
    """Step `s` as one that can't be used yet: greyed, said so, and none of its controls live."""
    return s["cls"] == "off" and s["off"] and not s["current"] and s["n"] > 0 and s["live"] == 0


# -- part 1: the four steps ------------------------------------------------------------------------------------------------------

def test_each_step_opens_only_when_the_one_before_it_is_answered(app):  # noqa: F811
    got = form(app, """
      out.a = look(); QA.S.ui.wName = '   '; out.blank = look().next;
      QA.S.ui.wName = 'New one'; out.b = look();
      how('manual'); out.c = look(); wire('mode', 'Balanced'); out.d = look();
      QA.S.ui.wName = ''; out.back = look(); QA.S.ui.wName = 'New one'; out.again = look();""")
    for k, nxt in (("a", 1), ("b", 2), ("c", 3), ("d", 4), ("back", 1), ("again", 4)):
        st = got[k]["steps"]
        assert sorted(st) == list("1234") and got[k]["next"] == str(nxt), k                 # all four always there, one to do next
        assert [st[n]["num"] for n in "1234"] == list("1234")
        for n in range(1, 5):
            assert closed(st[str(n)]) == (n > nxt), (k, n, st[str(n)])
            assert bool(st[str(n)]["need"]) == st[str(n)]["tied"] == (n == nxt), (k, n)      # one line, beside the step to do next, tied to it
            assert st[str(n)]["info"] == (1 if n in (2, 3) else 0), (k, n)                   # (what a step is about can be read before it)
            assert not (n == 3 and nxt < 3 and st["3"]["checked"]), k                        # (not reached: nothing looks answered)
    assert got["blank"] == "1"
    assert got["a"]["steps"]["1"]["need"] == "Enter a name for the project."
    assert got["b"]["steps"]["2"]["need"] == "Choose Manual mode or Test sequence."
    assert got["c"]["steps"]["3"]["need"] == "Choose how the signal path is wired."
    assert "Choose Mixed if the two ends are wired differently." in got["c"]["steps"]["3"]["text"]
    assert not got["b"]["steps"]["2"]["checked"] and not got["c"]["steps"]["3"]["checked"]      # nothing chosen for the person
    assert got["again"]["steps"]["2"]["checked"] == ["new-how:manual"] and got["again"]["steps"]["3"]["checked"] == ["mode:Balanced"]   # answers stay


def test_a_name_that_is_taken_is_said_at_the_first_step(app):  # noqa: F811
    got = form(app, """
      ['Line stage', ' line STAGE ', 'A/B', 'A : B', 'Line stage 2'].forEach(function (n) { QA.S.ui.wName = n; var l = look(); out[n] = [l.next, l.steps[1].need, / aria-invalid="true"/.test(l.html)]; });""")
    said = "A project with this name already exists. Enter a different name."
    for n in ("Line stage", " line STAGE ", "A/B", "A : B"):
        assert got[n] == ["1", said, True], n
    assert got["Line stage 2"] == ["2", "", False]


def test_the_windows_folder_name_is_the_programs():
    """QA.newNameTaken goes by the folder's name as store.py makes it."""
    from app.store import project_folder_name
    assert [project_folder_name(n) for n in (" line STAGE ", "A/B", "A : B", " .x- ")] == ["line STAGE.qa403", "A - B.qa403", "A - B.qa403", "x.qa403"]


def test_manual_mode_makes_a_project_without_a_sequence(app):  # noqa: F811
    got = form(app, """
      QA.S.ui.wName = ' Bench '; how('manual'); wire('mode', 'Unbalanced'); out.f = look(); await act('project-new'); out.after = look();""")
    assert "In Manual mode, you run each measurement yourself." in got["f"]["steps"]["2"]["text"]
    assert got["posts"] == [["/api/v1/projects", {"name": "Bench", "path": {"mode": "Unbalanced"}, "shown": {"kind": "", "dac": False, "changed": None}}]] and got["toasts"] == ["Created Bench."]
    assert got["after"]["next"] == "1" and not any(s["checked"] for s in got["after"]["steps"].values())       # the form is empty again


def test_an_existing_sequence_is_chosen_from_the_list(app):  # noqa: F811
    got = form(app, """
      QA.S.ui.wName = 'P'; seq('existing'); out.early = QA.S.ui.wSeq || '';                     // (Test sequence not chosen: its list is closed)
      how('sequence'); out.a = look(); seq('existing'); out.b = look(); QA.S.ui.wKind = 'gone'; out.gone = look();
      QA.S.ui.wKind = '%s'; out.c = look(); wire('mode', 'Balanced'); await act('project-new'); out.page = QA.S.ui.recipeFocus;""" % AMP)
    amp = next(r for r in canned.load() if r["id"] == AMP)
    assert got["early"] == ""
    assert [got[k]["next"] for k in "abc"] == ["2", "2", "3"] and got["gone"]["next"] == "2"
    assert got["a"]["steps"]["2"]["need"] == "Choose an existing sequence or create a custom one."
    assert got["b"]["steps"]["2"]["need"] == "Choose a sequence from the list."
    assert '<select id="wKind" data-ui-select="wKind" aria-label="Test sequence" disabled>' in got["a"]["html"]
    assert '<select id="wKind" data-ui-select="wKind" aria-label="Test sequence">' in got["b"]["html"]
    assert " ".join(amp["about"].split("{")[0].split()) in got["c"]["text"] and "The test sequence opens when the project is created." in got["c"]["text"]
    assert got["posts"][0][1]["fields"]["kind"] == AMP and got["page"] == AMP
    assert got["posts"][0][1]["shown"] == {"kind": AMP, "dac": False, "changed": None}


def test_in_manual_mode_no_existing_sequence_looks_chosen(app):  # noqa: F811
    got = form(app, """
      QA.S.ui.wName = 'P'; how('sequence'); seq('existing'); QA.S.ui.wKind = '%s'; out.on = look(); how('manual'); out.manual = look();
      how('sequence'); out.back = look(); seq('custom'); out.custom = look();""" % AMP)
    assert f'value="{AMP}" selected' in got["on"]["html"] and f'value="{AMP}" selected' in got["back"]["html"]
    for k, on in (("on", ["new-how:sequence", "new-seq:existing"]), ("manual", ["new-how:manual"]), ("back", ["new-how:sequence", "new-seq:existing"]), ("custom", ["new-how:sequence", "new-seq:custom"])):
        assert got[k]["steps"]["2"]["checked"] == got[k]["steps"]["2"]["aria"] == on, k                  # (the one filled is the one a screen reader hears as chosen)
    assert 'id="wKind"' in got["manual"]["html"] and '<option value="" selected>' in got["manual"]["html"] and f'value="{AMP}" selected' not in got["manual"]["html"]      # Manual mode: the list has nothing chosen
    assert 'id="wKind"' not in got["custom"]["html"]                                                    # a custom sequence: no list


def test_a_custom_sequence_is_chosen_then_made_and_is_the_one_chosen_once_saved(app):  # noqa: F811
    c, ctl, tmp = app
    got = form(app, """
      var make = function () { return act('new-seq-make'); };
      QA.S.ui.wName = 'P'; how('sequence'); await make(); out.early = !!QA.S.ui.creator; await seq('custom'); out.chosen = look(); out.shut = !QA.S.ui.creator;
      await make(); out.open = !!QA.S.ui.creator; QA.creator.close(true); out.cancelled = look();
      seq('existing'); QA.S.ui.wKind = '%s'; await make(); out.not = !!QA.S.ui.creator; out.kept = look();
      seq('custom'); await make(); QA.S.ui.creator.draft.name = 'Mine';
      QA.post = function (p, b) { QA.S.server.recipes.push({ id: 'mine', name: 'Mine', kind: 'user', about: 'Made just now.', steps: [] }); return Promise.resolve({ id: 'mine', name: 'Mine' }); };
      await QA.creator.save(); out.saved = look(); out.closed = !QA.S.ui.creator;""" % AMP)
    assert not got["early"] and got["shut"] and got["open"] and not got["not"]                      # its button opens the editor, and only there
    for k in ("chosen", "cancelled"):
        st = got[k]["steps"]["2"]
        assert st["checked"] == ["new-how:sequence", "new-seq:custom"] and got[k]["next"] == "2" and "Create a sequence" in st["text"], k
        assert st["need"] == "Click Create a sequence, then save your sequence in the editor."
    assert "Create a sequence" not in got["kept"]["steps"]["2"]["text"].replace(st["need"], "")
    assert got["kept"]["steps"]["2"]["checked"] == ["new-how:sequence", "new-seq:existing"] and f'value="{AMP}" selected' in got["kept"]["html"]
    assert got["closed"] and got["saved"]["next"] == "3" and '<option value="mine" selected>' in got["saved"]["html"] and "Made just now." in got["saved"]["text"]


def test_the_wiring_is_asked_again_when_step_2_changes_between_a_dac_and_anything_else(app):  # noqa: F811
    got = form(app, """
      var kind = function (k) { QA.S.ui.wKind = k; return look().steps[3]; };
      QA.S.ui.wName = 'P'; how('manual'); wire('mode', 'Unbalanced'); out.manual = look().steps[3].checked;
      how('sequence'); seq('existing'); out.amp = kind('%s').checked;                            // another analogue thing: the answer stays
      out.dac = kind('%s').checked; wire('mode', 'Mixed'); wire('out', 'Balanced'); wire('in', 'Unbalanced'); out.answered = look();
      out.dac2 = kind('%s').checked; how('manual'); out.back = look();
      how('sequence'); out.dac3 = look().steps[3].checked;""" % (AMP, DACS[0], DACS[1]))
    assert got["manual"] == got["amp"] == ["mode:Unbalanced"]
    assert got["dac"] == [] and got["answered"]["next"] == "4"
    assert got["dac2"] == ["mode:Mixed", "out:Balanced", "in:Unbalanced"]                          # another DAC sequence: the same question
    assert got["back"]["steps"]["3"]["checked"] == [] and got["back"]["next"] == "3" and got["dac3"] == []       # dropped, not put aside


def test_nothing_makes_a_project_with_a_step_unanswered(app):  # noqa: F811
    """The button's own action asks the steps again: Enter, a double click, a script's press, a window drawn before."""
    got = form(app, """
      var go = async function () { await act('project-new'); await act('project-new'); };
      await go(); QA.S.ui.wName = 'P'; await go(); how('sequence'); await go(); seq('existing'); await go(); QA.S.ui.wKind = '%s'; await go();
      wire('mode', 'Mixed'); await go(); wire('in', 'Balanced'); await go(); QA.S.ui.wName = 'Line stage'; wire('out', 'Balanced'); await go(); out.none = posts.length;
      QA.S.ui.wName = ''; QA.S.ui.wHow = ''; QA.S.ui.wWired = null; how('manual'); out.how = QA.S.ui.wHow; QA.S.ui.wName = 'P'; wire('mode', 'Balanced'); out.wired = QA.S.ui.wWired;
      how('manual'); wire('mode', 'Balanced'); var a = act('project-new'), b = act('project-new'); await a; await b; out.twice = posts.length;""" % DACS[0])
    assert got["none"] == 0 and got["how"] == "" and got["wired"] is None and got["twice"] == 1


def test_a_wiring_refused_as_answered_for_another_question_is_asked_again(app):  # noqa: F811
    got = form(app, """
      var e = new Error('The sequence “Mine” is no longer for a DAC.'); e.code = 'sequence_changed';
      QA.post = function (p, b) { posts.push([p, b]); return Promise.reject(e); };
      QA.S.server.recipes.push({ id: 'mine', name: 'Mine', kind: 'user', device: 'dac', made: '2026-12-01T10:00:00', changed: '2026-12-02T10:00:00', steps: [] });
      QA.S.ui.wName = 'P'; how('sequence'); seq('existing'); QA.S.ui.wKind = 'mine'; wire('mode', 'Balanced'); await act('project-new'); out.after = look();""")
    assert got["posts"][0][1]["shown"] == {"kind": "mine", "dac": True, "changed": "2026-12-02T10:00:00"}
    assert got["after"]["next"] == "3" and got["after"]["steps"]["3"]["checked"] == [] and got["toasts"] == ["The sequence “Mine” is no longer for a DAC."]


def test_the_page_has_no_place_on_disk_and_no_unnumbered_question(app):  # noqa: F811
    got = form(app, "QA.S.ui.wName = 'P'; how('manual'); wire('mode', 'Balanced'); out.f = look();",
               lambda k: (k.new_project("Old", path={"mode": "Balanced"}), k.save_template("Mine")))
    t = got["f"]["text"]
    for w in ("Location", "Another folder", "Start from", "template", "Make the project"):
        assert w not in t, w
    assert "Create the project" in t and "Signal source: Generator." in t and "On startup" in t and "Analyzer characterisation" in t
    ends = got["f"]["html"].index("</ol>")
    assert all(got["f"]["html"].index(w) > ends for w in ("Signal source: ", "Enter the device’s details", "On startup", "Analyzer characterisation"))


READY = "!!(window.QA && QA.S && QA.S.server && QA.S.projects && document.querySelector('#welcome .wsteps'))"
WAIT = ("var until = async function (f) { for (var i = 0; i < 200; i++) { if (f()) return true; await new Promise(function (r) { setTimeout(r, 50); }); } throw new Error('waited for ' + f); };"
        " var $ = function (s) { return document.querySelector(s); }; var click = function (s) { var b = $(s); if (!b) throw new Error('no ' + s); if (b.disabled) throw new Error('off: ' + s); b.click(); };")
AT = "(function () { var a = document.activeElement; return a.id || (a.dataset.act ? a.dataset.act + ':' + (a.dataset.v || '') : a.tagName); })()"
KEY = {"Down": {"key": "ArrowDown", "code": "ArrowDown", "vk": 40}, "Up": {"key": "ArrowUp", "code": "ArrowUp", "vk": 38}, "Tab": {"key": "Tab", "vk": 9}, "Enter": {"key": "Enter", "vk": 13, "text": "\r"}, "Space": {"key": " ", "code": "Space", "vk": 32, "text": " "}}


def do(js):
    return {"eval": "(async function () { " + WAIT + js + " })()"}


@pytest.fixture
def served(tmp_path):
    ctl = Controller(Store(tmp_path / "Timbrescope", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    with Browser(tmp_path / "b") as b:
        yield ctl, b, f"http://127.0.0.1:{srv.port}/"
    ctl.shutdown()
    srv.stop()


@need_browser
def test_the_form_by_the_keyboard_alone(served):
    """Typed, step 2 opens with the letters, the keyboard left in the name; Tab stops on none of the answers of a step not reached; Enter in the
    name makes nothing; Enter twice on the button makes one project."""
    ctl, b, url = served
    typed = "(function () { var e = document.getElementById('wName'); e.focus(); document.execCommand('insertText', false, 'Unit 7'); return new Promise(function (r) { setTimeout(function () { r(%s); }, 300); }); })()" % AT
    live = "Array.prototype.map.call(document.querySelectorAll('.wstep'), function (s) { return s.querySelectorAll('button:not(:disabled):not(.info), input:not(:disabled), select:not(:disabled)').length > 0; })"
    got = b.run(url, 1280, 800, READY, [
        {"eval": live}, {"eval": typed}, {"eval": live}, KEY["Enter"], do("await new Promise(function (r) { setTimeout(r, 300); }); return !!QA.S.server.project;"),
        do("$('#wName').focus();"), KEY["Tab"], KEY["Tab"], KEY["Tab"], {"eval": AT}, KEY["Space"], do("await until(function () { return QA.S.ui.wHow === 'manual'; }); QA.renderNow(); return " + AT + ";"),
        KEY["Tab"], KEY["Tab"], {"eval": AT}, KEY["Space"], do("await until(function () { return QA.S.ui.wWired; }); QA.renderNow(); return QA.S.ui.wWired.mode;"),
        KEY["Tab"], {"eval": AT}, KEY["Enter"], KEY["Enter"], do("await until(function () { return QA.S.server.project; }); return QA.S.server.project.name;")])
    assert got[0] == [True, False, False, False] and got[1] == "wName" and got[2] == [True, True, False, False]
    out = [x for x in got if x is not None and x is not True]
    assert False in out                                                               # (Enter in the name: no project)
    assert "new-how:manual" in out and "new-wiring:Unbalanced" in out and "project-new:" in out and out[-1] == "Unit 7"
    assert len(ctl.projects()["projects"]) == 1


def _own_sequence(ctl, name, device, rid=None):
    r = dict(next(x for x in canned.load() if x["id"] == (DACS[0] if device == "dac" else AMP)))
    r = {k: v for k, v in r.items() if k in ("about", "needs", "device", "session", "levels", "steps", "every", "everyFormat")}
    return ctl.save_recipe(dict(r, name=name), rid=rid)


def test_a_wiring_answered_for_another_kind_of_device_makes_no_project(ctl):
    """The form showed a sequence for a DAC; it was replaced by one for an amplifier before the project was made."""
    got = _own_sequence(ctl, "Mine", "dac")
    rid, mark = got["id"], got.get("changed") or got.get("made")
    ask = lambda dac, changed=mark, kind=rid: ctl.new_project("P", {"kind": kind} if kind else None, path={"mode": "Unbalanced"},      # noqa: E731
                                                              shown={"kind": kind, "dac": dac, "changed": changed})
    _own_sequence(ctl, "Mine", "amp", rid)
    with pytest.raises(ApiError) as e:
        ask(True)
    assert (e.value.status, e.value.code) == (409, "sequence_changed") and "“Mine”" in e.value.message and "no longer for a DAC" in e.value.message
    assert ctl.session is None and ctl.projects()["projects"] == []
    assert ask(False)["name"] == "P"                                                 # (changed, but asked about the same thing)
    ctl.close_project()
    for bad in ({}, 5, {"kind": rid}, {"kind": rid, "dac": 1}, {"kind": AMP, "dac": False}, {"kind": rid, "dac": False, "more": 1}, {"kind": rid, "dac": False, "changed": 1}):
        with pytest.raises(ApiError) as e:
            ctl.new_project("Q", {"kind": rid}, path={"mode": "Balanced"}, shown=bad)
        assert e.value.code == "bad_request", bad
    with pytest.raises(ApiError) as e:
        ctl.new_project("Q", path={"mode": "Balanced"}, shown={"kind": "", "dac": True})
    assert e.value.code == "sequence_changed"
    assert ctl.new_project("Q", {"kind": rid}, path={"mode": "Balanced"})["name"] == "Q"     # a script that sends none of it: as before


def test_a_project_is_made_with_the_sequence_that_was_checked(ctl, monkeypatch):
    """The sequence replaced between the check of what the form showed and the making: the one that was checked is used whole."""
    got = _own_sequence(ctl, "Mine", "dac")
    rid, seen, need = got["id"], [], ctl._need_as_shown

    def then_replaced(shown, kind):
        need(shown, kind)
        seen.append(kind)
        _own_sequence(ctl, "Mine", "amp", rid)
    monkeypatch.setattr(ctl, "_need_as_shown", then_replaced)
    want = ctl.new_project("As shown", {"kind": rid}, path={"mode": "Unbalanced"}, shown={"kind": rid, "dac": True, "changed": got.get("changed") or got.get("made")})
    assert seen == [rid] and want["name"] == "As shown"
    assert (ctl.settings["dac"]["source"], ctl.settings["dac"]["output"], ctl.settings["path"]["mode"]) == ("Test files", "Unbalanced", "Unbalanced")
    monkeypatch.undo()
    # and nothing of it is used after: the sequence, its device and its limits are the new one's
    assert ctl._kind_device(rid)[0] != "dac" and ctl.limit_defaults()["fromSequence"] == ctl.limit_defaults(dict(ctl.settings))["fromSequence"]
    from app import recipes as RC
    assert ctl._sequence_limits(rid)[1] == RC.limit_defaults(ctl._stored_recipe(rid), ctl.store.presets())


@need_browser
def test_a_wiring_button_answers_only_the_question_it_was_drawn_for(served):
    """The sequence is replaced by one for another kind of device from elsewhere, and a button drawn before that is activated."""
    ctl, b, url = served
    rid = _own_sequence(ctl, "Mine", "amp")["id"]
    old = "window.old = $('[data-act=new-wiring][data-v=Unbalanced]'); window.drawn = QA.S.server.rev; QA.render = function () {};"
    steps = [do("$('#wName').focus(); document.execCommand('insertText', false, 'Unit 7'); await until(function () { return !$('[data-act=new-how]').disabled; }); click('[data-act=new-how][data-v=sequence]');"
                " await until(function () { return $('[data-act=new-seq]') && !$('[data-act=new-seq]').disabled; }); click('[data-act=new-seq][data-v=existing]'); await until(function () { return $('#wKind') && !$('#wKind').disabled; });"
                " var k = $('#wKind'); k.value = '%s'; k.dispatchEvent(new Event('change', { bubbles: true })); await until(function () { return !$('[data-act=new-wiring]').disabled; });"
                " window.draw = QA.render; %s return $('.wlead').textContent;" % (rid, old))]
    first = b.run(url, 1280, 800, READY, steps + [
        # (another client saves it as one for a DAC; the state arrives, the page not drawn again yet)
        do("var r = await QA.get('/api/v1/recipes/%s?raw=1'), dac = await QA.get('/api/v1/recipes/%s?raw=1');"
           " ['device', 'session', 'levels', 'steps', 'every', 'everyFormat', 'needs', 'about'].forEach(function (x) { delete r[x]; if (dac[x] !== undefined) r[x] = dac[x]; }); ['id', 'kind', 'file', 'format', 'version', 'changed', 'made', 'from'].forEach(function (x) { delete r[x]; });"
           " await QA.api('PUT', '/api/v1/recipes/%s', r); await until(function () { return QA.newSequence() && QA.newSequence().device === 'dac'; }); return $('.wlead').textContent;" % (rid, DACS[0], rid)),
        do("QA.actions['new-wiring'](window.old); var a = JSON.stringify(QA.S.ui.wWired || null); QA.render = window.draw; QA.render(); QA.renderNow(); return [a, $('.wlead').textContent];"),
        do("click('[data-act=new-wiring][data-v=Balanced]'); await until(function () { return QA.S.ui.wWired; }); return JSON.stringify(QA.S.ui.wWired);")])
    got = [x for x in first if x is not None and x is not True]
    assert got[0].startswith("How the analyzer’s outputs") and got[1] == got[0]                       # (the question on the page is the old one still)
    assert got[2][0] == "null" and got[2][1].startswith("How the DAC’s outputs"), got                 # ignored, and asked again
    assert json.loads(got[3]) == {"dac": True, "mode": "Balanced", "out": "", "in": ""}


def test_a_wiring_button_carries_its_question(app):  # noqa: F811
    """What the button was drawn for, as POST /projects' `shown` says it; one drawn for another sequence, or none, answers nothing."""
    got = form(app, """
      var mark = function () { var h = QA.pages.welcome(), m = h.match(/data-act="new-wiring"[^>]*data-q="([^"]*)"/); return m ? QA.unesc(m[1]) : null; }, drawn = 0, was = QA.render;
      QA.render = function () { drawn += 1; };
      QA.S.ui.wName = 'P'; how('manual'); out.manual = mark(); how('sequence'); seq('existing'); QA.S.ui.wKind = '%s'; out.dac = mark(); QA.S.ui.wKind = '%s'; out.amp = mark();
      drawn = 0; [out.manual, out.dac, undefined].forEach(function (q) { QA.actions['new-wiring']({ dataset: { key: 'mode', v: 'Balanced', q: q } }); });
      out.ignored = [QA.S.ui.wWired || null, drawn]; QA.actions['new-wiring']({ dataset: { key: 'mode', v: 'Balanced', q: out.amp } }); out.taken = QA.S.ui.wWired.mode; QA.render = was;""" % (DACS[0], AMP))
    assert [json.loads(got[k]) for k in ("manual", "dac", "amp")] == [{"kind": "", "dac": False, "changed": None}, {"kind": DACS[0], "dac": True, "changed": None}, {"kind": AMP, "dac": False, "changed": None}]
    assert got["ignored"] == [None, 3] and got["taken"] == "Balanced"


@need_browser
def test_step_2_by_the_arrow_keys_and_what_it_needs_said(served):
    """The choices of step 2 are segmented buttons, as those of every page: the arrows move within them, Space or Return chooses,
    and Create a custom sequence opens nothing by itself. The line that says what is needed is said to a screen reader as it changes."""
    ctl, b, url = served
    ui = "[QA.S.ui.wHow || '', QA.S.ui.wSeq || '', !!QA.S.ui.creator, Array.prototype.map.call(document.querySelectorAll('.wstep [data-act=new-how].on, .wstep [data-act=new-seq].on'), function (x) { return x.dataset.v; }), %s]" % AT
    look = do("await new Promise(function (r) { setTimeout(r, 250); }); QA.renderNow(); return " + ui + ";")
    got = b.run(url, 1280, 800, READY, [
        do("$('#wName').focus(); document.execCommand('insertText', false, 'Unit 7'); await until(function () { return !$('[data-act=new-how]').disabled; }); $('[data-act=new-how][data-v=manual]').focus();"),
        KEY["Space"], look, KEY["Down"], look, KEY["Space"], look, KEY["Tab"], look, KEY["Space"], look, KEY["Down"], KEY["Space"], look, KEY["Tab"], look, KEY["Enter"], look,
        {"key": "Escape", "vk": 27}, do("await until(function () { return !QA.S.ui.creator; }); $('[data-act=new-seq][data-v=custom]').focus();"), KEY["Up"], KEY["Space"], look,
        do("await new Promise(function (r) { setTimeout(r, 900); }); return [QA.saidLog, $('#wNeed').getAttribute('aria-live')];")])
    got = [x for x in got if x is not None and x is not True]
    assert got[:5] == [["manual", "", False, ["manual"], "new-how:manual"], ["manual", "", False, ["manual"], "new-how:sequence"], ["sequence", "", False, ["sequence"], "new-how:sequence"],
                       ["sequence", "", False, ["sequence"], "new-seq:existing"], ["sequence", "existing", False, ["sequence", "existing"], "new-seq:existing"]]
    assert got[5] == ["sequence", "custom", False, ["sequence", "custom"], "new-seq:custom"] and got[6][-1] == "new-seq-make:"
    assert got[7][2] is True and got[8][:4] == ["sequence", "existing", False, ["sequence", "existing"]]
    said, live = got[9]
    assert live == "polite" and said == ["Click Create a sequence, then save your sequence in the editor.", "Choose a sequence from the list."]      # (not what was answered at once)


def test_a_wiring_answer_goes_at_once_with_its_question_or_the_project(app):  # noqa: F811
    """A sequence replaced twice before the page is drawn again, one left for another in the list, and a project opened or
    closed while the form is half filled."""
    got = form(app, """
      QA.get = function (p) { return Promise.resolve(p === '/api/v1/projects' ? QA.S.projects : {}); }; QA.render = function () {};
      var mine = function (device) { return { id: 'mine', name: 'Mine', kind: 'user', device: device, made: 'x', steps: [] }; };
      var state = function (over) { var s = JSON.parse(JSON.stringify(QA.S.server)); s.rev += 1; Object.assign(s, over); return s; };
      var list = function (device) { return QA.S.server.recipes.filter(function (r) { return r.id !== 'mine'; }).concat([mine(device)]); };
      var wired = function () { QA.S.ui.wWired = { dac: QA.newWiring().dac, mode: 'Unbalanced', out: '', in: '' }; };
      QA.S.server.recipes = list('dac'); QA.S.ui.wName = 'P'; how('sequence'); seq('existing'); QA.S.ui.wKind = 'mine'; wired();
      QA.applyState(state({ recipes: list('dac') })); out.kept = !!QA.S.ui.wWired;
      QA.applyState(state({ recipes: list('amp') })); out.amp = !!QA.S.ui.wWired; QA.applyState(state({ recipes: list('dac') })); out.twice = !!QA.S.ui.wWired;
      wired(); how('manual'); how('sequence'); out.left = !!QA.S.ui.wWired;
      wired(); QA.onFieldChange({ target: { id: 'wKind', dataset: { uiSelect: 'wKind' }, value: '%s' } }); QA.onFieldChange({ target: { id: 'wKind', dataset: { uiSelect: 'wKind' }, value: 'mine' } }); out.chosen = !!QA.S.ui.wWired;
      wired(); QA.applyState(state({ project: { name: 'X', path: '/p/X.qa403' }, projectChange: 100, view: { page: 'session' } })); out.opened = !!QA.S.ui.wWired;
      wired(); QA.applyState(state({ project: null, projectChange: 101, view: { page: 'projects' } })); out.closed = !!QA.S.ui.wWired; out.name = QA.S.ui.wName;""" % AMP)
    assert got["kept"] is True and got["name"] == "P"
    assert {k: got[k] for k in ("amp", "twice", "left", "chosen", "opened", "closed")} == dict.fromkeys(("amp", "twice", "left", "chosen", "opened", "closed"), False)


# -- part 2: one window to open, delete and import projects ------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _no_real_trash(monkeypatch):
    """The system's own Trash is never asked, by any test here."""
    monkeypatch.setattr(SR, "_system_trash", lambda p: pytest.fail(f"the computer's own Trash was asked for {p}"), raising=False)


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "Timbrescope", config_dir=tmp_path / "c", trash=tmp_path / "Trash"), demo=True, fake_realtime=False)
    yield c
    c.shutdown()


def _made(ctl, *names, folder=None):
    out = {}
    for n in names:
        ctl.new_project(n, path={"mode": "Balanced"}, folder=folder)
        out[n] = str(ctl.session.path)
    ctl.close_project()
    return out


def test_a_deleted_project_goes_to_the_trash_and_the_trash_is_never_the_real_one_here(tmp_path, monkeypatch):
    """The one function that deletes a project: a folder given, the one the environment names, or a scratch home's own; the
    system's Trash only for this account's own home."""
    asked = []
    monkeypatch.setattr(SR, "_system_trash", lambda p: asked.append(p))
    mk = lambda: (tmp_path / "P.qa403" / "runs").mkdir(parents=True) or tmp_path / "P.qa403"      # noqa: E731
    SR.to_trash(mk(), tmp_path / "given")
    SR.to_trash(mk(), tmp_path / "given")
    assert sorted(x.name for x in (tmp_path / "given").iterdir()) == ["P 2.qa403", "P.qa403"] and (tmp_path / "given" / "P.qa403" / "runs").is_dir()
    monkeypatch.setenv("TIMBRESCOPE_TRASH", str(tmp_path / "named"))
    SR.to_trash(mk())
    monkeypatch.delenv("TIMBRESCOPE_TRASH")
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    SR.to_trash(mk())
    assert (tmp_path / "named" / "P.qa403").is_dir() and (tmp_path / "home" / ".Trash" / "P.qa403").is_dir() and asked == []
    import pwd
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)
    SR.to_trash(mk())
    assert asked == [tmp_path / "P.qa403"] and (tmp_path / "P.qa403").is_dir()
    with pytest.raises(OSError):
        SR.to_trash(tmp_path / "nothing", tmp_path / "given")


def test_deleting_the_open_project_moves_it_to_the_trash(ctl, tmp_path):
    ctl.new_project("One", path={"mode": "Balanced"})
    path = ctl.session.path
    with pytest.raises(ApiError) as e:
        ctl.delete_project("Two")
    assert e.value.code == "confirm_name" and ctl.session.name == "One"
    assert ctl.delete_project("One") == {"deleted": str(path)} and ctl.session is None
    assert not path.exists() and (tmp_path / "Trash" / "One.qa403" / "project.json").is_file() and ctl.projects()["recent"] == []


def test_the_list_has_every_project_the_app_knows_the_one_opened_last_first(ctl, tmp_path):
    at = _made(ctl, "First", "Second", "Third")
    away = _made(ctl, "Away", folder=str(tmp_path / "elsewhere"))["Away"]
    gone = _made(ctl, "Gone", folder=str(tmp_path / "elsewhere"))["Gone"]
    SR.shutil.rmtree(gone)
    recent = [{"path": away, "name": "Away", "opened": "2026-12-20T10:00:00"}, {"path": gone, "name": "Gone", "opened": "2026-12-21T10:00:00"},
              {"path": at["First"], "name": "First", "opened": "2026-12-19T10:00:00"}]
    ctl.store._write("recent", recent)                                      # (Second and Third have dropped off it: by their own logs)
    for n, day in (("Second", "2026-12-18"), ("Third", "2026-12-22")):
        f = Path(at[n]) / "project.json"
        d = json.loads(f.read_text())
        d["log"] = [{"n": 1, "at": day + "T09:00:00", "kind": "project", "text": "Opened"}, {"n": 2, "at": "2026-12-23T09:00:00", "kind": "project", "text": "Closed"}]
        f.write_text(json.dumps(d))
    known = ctl.projects()["known"]
    assert [(p["name"], p["opened"][:10]) for p in known] == [("Third", "2026-12-22"), ("Away", "2026-12-20"), ("First", "2026-12-19"), ("Second", "2026-12-18")]
    assert known[1]["path"] == away


def test_several_are_deleted_and_one_that_cannot_go_is_named(app, ctl, tmp_path, monkeypatch):  # noqa: F811
    at = _made(ctl, "A", "B", "C", "D", "E")
    ctl.open_project(at["E"])
    p = lambda n, confirm=None: {"path": at[n], "confirm": confirm or n}    # noqa: E731
    move = SR.to_trash
    monkeypatch.setattr(SR, "to_trash", lambda path, folder=None: (_ for _ in ()).throw(PermissionError(13, "Permission denied")) if str(path) == at["B"] else move(path, folder))
    held = SR.read_project(at["D"])
    monkeypatch.setattr(SR, "project_in_use", lambda path: str(path) == at["D"])
    import app.controller as CO
    monkeypatch.setattr(CO, "project_in_use", SR.project_in_use, raising=False)
    r = ctl.delete_projects([p("A"), p("B"), p("C", "Another name"), p("D"), p("E"), {"path": str(tmp_path), "confirm": tmp_path.name}])
    assert r["deleted"] == [at["A"]] and (tmp_path / "Trash" / "A.qa403").is_dir() and not Path(at["A"]).exists()
    assert [(f["name"], f["code"]) for f in r["failed"]] == [("B", "not_deleted"), ("C", "confirm_name"), ("D", "project_in_use"), ("E", "project_open"), (tmp_path.name, "no_such_project")]
    assert "couldn't be moved to the Trash" in r["failed"][0]["say"] and all(Path(at[n]).is_dir() for n in "BCDE") and tmp_path.is_dir()
    assert at["A"] not in [x["path"] for x in ctl.projects()["recent"]] and ctl.session.name == "E" and held.name == "D"
    for bad in (None, [], "x", [at["B"]], [{"confirm": "B"}], [{"path": ""}]):
        with pytest.raises(ApiError) as e:
            ctl.delete_projects(bad)
        assert e.value.code == "bad_request"


def test_nothing_is_deleted_while_something_runs_or_a_report_is_written(ctl, monkeypatch):
    at = _made(ctl, "A")
    monkeypatch.setattr(ctl, "reports_writing", 1)
    with pytest.raises(ApiError) as e:
        ctl.delete_projects([{"path": at["A"], "confirm": "A"}])
    assert (e.value.status, e.value.code) == (409, "busy") and Path(at["A"]).is_dir()
    monkeypatch.setattr(ctl, "reports_writing", 0)
    monkeypatch.setattr(ctl, "_relocking", threading.Event())
    with pytest.raises(ApiError) as e:
        ctl.delete_projects([{"path": at["A"], "confirm": "A"}])
    assert e.value.code == "busy" and Path(at["A"]).is_dir()


def test_reopen_ends_when_its_project_is_deleted(ctl):
    ctl.new_project("One", path={"mode": "Balanced"})
    path = str(ctl.session.path)
    ctl.close_project(reopen=True, project=path)
    assert ctl.state()["reopen"]["path"] == path
    rev = ctl.rev
    ctl.delete_projects([{"path": path, "confirm": "One"}])
    assert ctl.state()["reopen"] is None and ctl.rev > rev


SHEET = """
  var posts = [], toasts = [], asked = null, folder = false, said = {}; QA.toast = function (t) { toasts.push(t); }; QA.renderNow = function () {};
  QA.get = function (p) { return Promise.resolve(p === '/api/v1/projects' ? KNOWN : {}); };
  QA.post = function (p, b) { posts.push([p, b]); if (p === '/api/v1/dialog') return Promise.resolve({ path: asked, folder: folder }); if (said.no) return Promise.reject(new Error(said.no)); return Promise.resolve({ project: { name: 'It' } }); };
  QA.del = function (p, b) { posts.push([p, b]); return Promise.resolve(said.del); };
  var KNOWN = %s, act = function (a, d) { return QA.actions['projects-' + a]({ dataset: d || {} }); }, pick = function (p) { act('pick', { path: p }); };
  var look = function () { if (!QA.S.ui.projects) return null; var h = QA.pages.sheet(), out = { html: h, text: QA.unesc(h.replace(/<[^>]+>/g, ' ')).replace(/\\s+/g, ' ') };
    ['import', 'delete', 'cancel', 'open'].forEach(function (a) { var m = h.match(new RegExp('<button[^>]*data-act="projects-' + a + '"([^>]*)>([^<]*)<')); out[a] = m[2] + (/ disabled/.test(m[1]) ? ' (off)' : ''); });
    out.rows = (h.match(/<label[^>]*><input type="checkbox"[^>]*><span>[^<]*/g) || []).map(function (x) { return x.replace(/.*<span>/, '') + (/ checked/.test(x) ? ' ticked' : '') + (/ disabled/.test(x) ? ' (off)' : ''); }); return out; };
  var out = {}; await act('browse'); out.first = look();
  %s
  out.posts = posts; out.toasts = toasts; done(out);"""
LIST = {"folder": "/p", "projects": [], "recent": [], "prefs": {}, "known": [
    {"id": "A", "path": "/p/A.qa403", "name": "Amp", "who": "a1", "opened": "2026-12-22T09:05:00"}, {"id": "B", "path": "/p/B.qa403", "name": "Buffer", "who": "b1", "opened": "2026-12-21T10:00:00"},
    {"id": "C", "path": "/away/C.qa403", "name": "Cable", "who": None, "opened": None, "error": "unreadable: no"}]}


def sheet(app_, script, known=LIST, open_=False):
    c, k, tmp = app_
    if open_:
        k.new_project("Here", path={"mode": "Balanced"})
    got = window_js_async(tmp, SHEET % (json.dumps(known), script), k.state(), c.schema())
    assert "thrown" not in got, got
    return got


def test_open_takes_exactly_one_and_goes_into_it(app):  # noqa: F811
    got = sheet(app, """
      pick('/p/A.qa403'); out.one = look(); pick('/p/B.qa403'); out.two = look(); await act('open'); out.none = posts.length;
      pick('/p/A.qa403'); said.no = 'It is in use.'; await act('open'); out.refused = look();
      said.no = null; await act('open'); out.closed = look();""")
    f = got["first"]
    assert f["rows"] == ["Amp", "Buffer", "Cable"] and (f["import"], f["delete"], f["cancel"], f["open"]) == ("Import", "Delete (off)", "Cancel", "Open (off)")
    assert "Browse / Open Recent Project" in f["text"] and "09:05" in f["text"] and f["text"].count("in another folder") == 1 and "/away/C.qa403" not in f["text"] and 'title="/away/C.qa403"' in f["html"] and "unreadable: no" in f["text"]
    assert got["one"]["open"] == "Open" and got["one"]["delete"] == "Delete" and got["one"]["rows"][0] == "Amp ticked"
    assert got["two"]["open"] == "Open (off)" and got["two"]["delete"] == "Delete" and got["none"] == 0
    assert got["refused"]["open"] == "Open" and got["refused"]["rows"] == ["Amp", "Buffer ticked", "Cable"]              # refused: still there, said
    assert got["posts"][-1] == ["/api/v1/projects/open", {"path": "/p/B.qa403"}] and got["closed"] is None
    assert got["toasts"] == ["It is in use.", "Opened It."]


def test_delete_asks_once_more_in_place_and_names_the_one_that_stays(app):  # noqa: F811
    readable = dict(LIST, known=[dict(p, who=p["who"] or "c1") for p in LIST["known"]])
    got = sheet(app, """
      var t0 = 1e12; Date.now = function () { return t0; };
      ['/p/A.qa403', '/p/B.qa403', '/away/C.qa403'].forEach(pick); await act('delete'); out.armed = look(); await act('delete'); out.dbl = posts.length;
      pick('/away/C.qa403'); out.changed = look(); pick('/away/C.qa403'); await act('delete'); t0 += 1000;
      said.del = { deleted: ['/p/A.qa403', '/p/B.qa403'], failed: [{ path: '/away/C.qa403', name: 'Cable', code: 'not_deleted', say: "it couldn't be moved to the Trash (Permission denied)" }] };
      await act('delete'); out.after = look(); pick('/p/A.qa403'); out.next = look();
      await act('browse'); pick('/p/B.qa403'); await act('delete'); out.one = look(); t0 += 1000; said.del = { deleted: ['/p/B.qa403'], failed: [] }; await act('delete');""", readable)
    assert got["armed"]["delete"] == "Click again to delete 3 projects and their runs" and got["dbl"] == 0
    assert got["changed"]["delete"] == "Delete"                                                                          # another tick: asked afresh
    want = {"projects": [{"path": p["path"], "confirm": p["name"], "who": p["who"]} for p in readable["known"]]}
    said = "Cable was not deleted because it couldn't be moved to the Trash (Permission denied)."
    assert got["posts"][0] == ["/api/v1/projects", want] and said in got["after"]["text"] and said not in got["next"]["text"]      # the window stays, naming it
    assert got["one"]["delete"] == "Click again to delete 1 project and its runs"
    assert got["toasts"] == ["Moved 2 projects to the Trash.", "Moved Buffer to the Trash."]


def test_what_delete_asked_about_is_what_is_deleted_or_nothing(app):  # noqa: F811
    """Another list, another tick or another open project between the two clicks: asked afresh; a tick is for one project."""
    got = sheet(app, """
      var t0 = 1e12; Date.now = function () { return t0 += 1000; }; said.del = { deleted: [], failed: [] };
      var again = async function (change) { ['/p/A.qa403', '/p/B.qa403'].forEach(function (p) { if (!QA.projectsTicked().some(function (x) { return x.path === p; })) pick(p); });
        await act('delete'); var armed = look().delete; await change(); return [armed, look().delete, look().rows]; };
      var refresh = function () { return QA.actions['pref-open-last']({ dataset: { v: 'false' } }).then(async function () { for (var i = 0; i < 20; i++) await null; }); };
      QA.patch = function () { return Promise.resolve({}); };
      out.same = await again(refresh); await act('cancel'); await act('browse');
      out.opened = await again(function () { KNOWN = JSON.parse(JSON.stringify(KNOWN)); KNOWN.known[1].opened = '2026-12-22T11:00:00'; return refresh(); });
      out.replaced = await again(function () { KNOWN = JSON.parse(JSON.stringify(KNOWN)); KNOWN.known[0].who = 'another'; return refresh(); });
      // one of them opened from another window and closed again, in time for the second click
      var state = function (over) { var s = JSON.parse(JSON.stringify(QA.S.server)); s.rev += 1; return Object.assign(s, over); };
      out.elsewhere = await again(function () { QA.applyState(state({ project: { name: 'Amp', path: '/p/A.qa403' }, projectChange: 100, view: { page: 'session' } }));
        QA.applyState(state({ project: null, projectChange: 101, view: { page: 'projects' } })); });
      out.posts0 = posts.length;""")
    arm = "Click again to delete 2 projects and their runs"
    assert got["same"][:2] == [arm, arm] and got["opened"][:2] == [arm, "Delete"] and got["replaced"][:2] == [arm, "Delete"]
    assert got["elsewhere"] == [arm, "Delete", ["Amp", "Buffer ticked", "Cable"]]
    assert got["opened"][2][:2] == ["Amp ticked", "Buffer ticked"] and got["replaced"][2][:2] == ["Amp", "Buffer ticked"] and got["posts0"] == 0


def test_a_project_that_cannot_be_read_is_not_deleted_from_the_window(app):  # noqa: F811
    """No identity to delete it by: Delete says why and asks nothing, till it is no longer ticked. It can still be ticked and opened."""
    got = sheet(app, """
      var t0 = 1e12; Date.now = function () { return t0 += 1000; }; said.del = { deleted: ['/p/A.qa403'], failed: [] };
      pick('/p/A.qa403'); pick('/away/C.qa403'); await act('delete'); out.no = look(); await act('delete'); out.again = look(); out.none = posts.length;
      pick('/away/C.qa403'); out.left = look(); await act('delete'); out.armed = look().delete; await act('delete');""")
    why = "Cable cannot be deleted here because its project file cannot be read. Delete its folder in the Finder."
    for k in ("no", "again"):
        assert got[k]["delete"] == "Delete" and got[k]["text"].count(why) == 1 and got[k]["rows"] == ["Amp ticked", "Buffer", "Cable ticked"]
    assert got["none"] == 0 and why not in got["left"]["text"] and got["armed"] == "Click again to delete 1 project and its runs"
    assert got["posts"] == [["/api/v1/projects", {"projects": [{"path": "/p/A.qa403", "confirm": "Amp", "who": "a1"}]}]]


def test_import_takes_a_folder_or_a_zip(app):  # noqa: F811
    got = sheet(app, """
      await act('import'); out.cancelled = look();
      asked = '/away/Old amp'; folder = true; await act('import'); await act('browse'); asked = '/away/Odd.zip'; await act('import');     // (told by what it is)
      await act('browse'); asked = '/dl/Old amp'; folder = false; await act('import'); out.closed = look();""")
    assert got["cancelled"]["rows"] and got["closed"] is None
    ask = ["/api/v1/dialog", {"kind": "project", "start": got["posts"][0][1]["start"]}]
    assert got["posts"] == [ask, ask, ["/api/v1/projects/open", {"path": "/away/Old amp"}], ask, ["/api/v1/projects/open", {"path": "/away/Odd.zip"}],
                            ask, ["/api/v1/projects/import", {"path": "/dl/Old amp"}]]
    assert got["toasts"] == ["Opened It.", "Opened It.", "Imported and opened It."]


def test_the_dialog_says_whether_it_is_a_folder(ctl, tmp_path):
    from app.client import Client
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    (tmp_path / "Odd.zip").mkdir()
    (tmp_path / "Old amp").write_text("x")
    try:
        for name, folder in (("Odd.zip", True), ("Old amp", False)):
            srv.dialog = lambda *a, p=str(tmp_path / name): p
            assert c.request("POST", "/api/v1/dialog", {"kind": "project"}) == {"path": str(tmp_path / name), "folder": folder}
            assert c.request("POST", "/api/v1/dialog", {"kind": "open"}) == {"path": str(tmp_path / name)}
        srv.dialog = lambda *a: None
        assert c.request("POST", "/api/v1/dialog", {"kind": "project"}) == {"path": None}
    finally:
        srv.stop()


def test_the_window_with_no_projects_and_with_one_open(app):  # noqa: F811
    got = sheet(app, "", dict(LIST, known=[]))
    assert "There are no projects yet." in got["first"]["text"] and got["first"]["open"] == "Open (off)" and got["first"]["import"] == "Import"
    c, k, tmp = app
    k.new_project("Here", path={"mode": "Balanced"})
    here = {"id": "H", "path": str(k.session.path), "name": "Here", "opened": "2026-12-22T09:05:00"}
    got = sheet(app, "pick(%s); out.now = look(); out.panel = QA.panels('session');" % json.dumps(here["path"]), dict(LIST, known=[here] + LIST["known"]))
    assert got["now"]["rows"][0] == "Here (off)" and "open now" in got["now"]["text"] and got["now"]["delete"] == "Delete (off)"
    assert 'data-act="projects-browse"' in got["panel"] and "Open another" not in got["panel"]


def test_a_folder_imported_is_opened_where_it_is_and_a_zip_is_unpacked_into_the_projects_folder(ctl, tmp_path):
    away = _made(ctl, "Away", folder=str(tmp_path / "elsewhere"))["Away"]
    ctl.open_project(away)
    ctl.export_project(str(tmp_path / "Away.zip"))
    ctl.import_project(str(tmp_path / "Away.zip"))
    assert str(ctl.session.path) == str(tmp_path / "Timbrescope" / "Away.qa403")
    assert {p["path"] for p in ctl.projects()["known"]} == {away, str(tmp_path / "Timbrescope" / "Away.qa403")}


def test_the_dialog_takes_a_folder_and_a_file_at_once(app):  # noqa: F811
    from app.__main__ import _project_panel
    set_, url = {}, type("U", (), {"path": lambda self: "/x/Name.qa403"})()

    class Panel:
        ok = 1

        def __getattr__(self, name):
            return lambda v: set_.__setitem__(name, v)

        def runModal(self):
            return self.ok

        def URL(self):
            return url
    p = Panel()
    assert _project_panel(p, "/x") == "/x/Name.qa403"
    assert set_["setCanChooseFiles_"] is True and set_["setCanChooseDirectories_"] is True and set(set_["setAllowedFileTypes_"]) == {"zip", "qa403", "public.folder"}      # (a folder of any name)
    p.ok = 0
    assert _project_panel(p, "/x") is None
    c, k, tmp = app
    from urllib.error import HTTPError
    with pytest.raises((Exception, HTTPError), match="bad_request|no_window"):
        c.request("POST", "/api/v1/dialog", {"kind": "nothing"})


@need_browser
def test_the_window_of_projects_by_the_keyboard(served):
    """Real check boxes named by their projects; Return opens the one ticked; Escape closes the window, the keyboard back on its button."""
    ctl_, b, url = served
    _made(ctl_, "Alpha", "Beta")
    got = b.run(url, 1280, 800, READY, [
        do("$('[data-act=projects-browse]').focus(); return " + AT + ";"), KEY["Space"],
        do("await until(function () { return document.querySelectorAll('#sheet .prow').length === 2; }); QA.renderNow(); var c = $('#sheet input[type=checkbox]'); return { labels: Array.prototype.map.call(document.querySelectorAll('#sheet input[type=checkbox]'), function (x) { return x.labels[0].textContent; }), at: document.activeElement === c };"),
        {"key": "Escape", "vk": 27}, do("await until(function () { return $('#sheet').classList.contains('hidden'); }); return " + AT + ";"), KEY["Space"],
        do("await until(function () { return $('#sheet .prow'); }); QA.renderNow(); $('#sheet input[type=checkbox]').focus();"), KEY["Space"], do("QA.renderNow();"), KEY["Enter"],
        do("await until(function () { return QA.S.server.project; }); return QA.S.server.project.name;")])
    got = [x for x in got if x is not None and x is not True]
    assert got[0] == "projects-browse:" and got[1] == {"labels": ["Beta", "Alpha"], "at": True} and got[2] == "projects-browse:" and got[3] == "Beta", got


# -- part 3: all project settings, without the device's details ----------------------------------------------------------------------

def _other(f):
    """A value of session field `f` that is not its default."""
    if f.type == "enum" or f.choices:
        return next(c for c in f.choices if c != f.default)
    return f.default + 1 if isinstance(f.default, (int, float)) else "typed"


def _amplifier(ctl):
    """An open project whose every Project page field is set, and some settings of its pages, its path and its limits."""
    ctl.new_project("Valve amp", {"kind": AMP, "dut": "device"}, path={"mode": "Balanced"})
    ctl.patch_settings({"session": {"device": "EL84 amp", "model": "Mk 2", "tubes": "EL84", "load": 8.0, "loadWatts": 50.0, "loadTol": 1.0,
                                    "rated": 10.0, "ratedUnit": "W", "ceiling": 12.0, "rs": 220.0},
                        "thd": {"freq": 440.0, "drive": "Output watts", "outW": 5.0}, "noise": {"avg": 16}, "path": {"chan": "Left"}, "zout": {"openOk": True},
                        "limits": {"on": True, "thd": -61.0}})


def test_the_file_holds_every_setting_but_the_devices_details(ctl, tmp_path):
    _amplifier(ctl)
    f = Path(ctl.export_setup(str(tmp_path / "all"))["path"])
    held = json.loads(f.read_text())
    assert f.name == "all.qa403setup.json" and held["format"] == "qa403-setup"
    assert set(held["settings"]) == set(ST.SCHEMA) - {"session"}
    assert held["settings"]["thd"]["freq"] == 440.0 and held["settings"]["path"]["chan"] == "Left" and held["settings"]["limits"]["thd"] == -61.0
    assert "EL84" not in f.read_text()
    assert ctl.setup()["settings"]["session"]["load"] == 8.0                    # GET /setup, and a template, as before


@pytest.mark.parametrize("older", (False, True), ids=("a file of this version", "a file of an earlier one"))
def test_importing_leaves_the_devices_details_as_the_open_project_has_them(ctl, tmp_path, older):
    _amplifier(ctl)
    f = Path(ctl.export_setup(str(tmp_path / "all"))["path"])
    if older:                                                                  # (it held the device's details)
        f.write_text(json.dumps(ctl.setup()))
    ctl.new_project("Line stage", {"kind": "line-valve", "dut": "device", "device": "Line stage", "load": 600.0}, path={"mode": "Unbalanced"})
    was = dict(ctl.settings["session"])
    r = ctl.import_setup(str(f))
    s = ctl.settings
    assert s["session"] == was and ctl.session.data["settings"]["session"] == was
    assert (s["thd"]["freq"], s["thd"]["outW"], s["noise"]["avg"], s["path"]["chan"], s["path"]["mode"], s["limits"]["on"], s["limits"]["thd"]) == (440.0, 5.0, 16, "Left", "Balanced", True, -61.0)
    assert s["zout"]["openOk"] is False and r["ignored"] == ["Open-circuit measurement was not turned on, because it depends on the device"]
    assert ctl.session.data["log"][-1]["text"].startswith("Project settings applied from Valve amp: ")
    # the other way round it is as the file says: turned off
    ctl.patch_settings({"zout": {"openOk": True}})
    d = json.loads(f.read_text())
    d["settings"]["zout"]["openOk"] = False
    f.write_text(json.dumps(d))
    assert ctl.import_setup(str(f))["ignored"] == [] and ctl.settings["zout"]["openOk"] is False


def test_every_field_of_the_project_page_is_left_alone(ctl, tmp_path):
    ctl.new_project("One", path={"mode": "Balanced"})
    whole = ctl.setup()
    whole["settings"]["session"] = {k: _other(f) for k, f in ST.SCHEMA["session"].items()}
    whole["settings"]["session"]["kind"] = AMP
    (tmp_path / "f.json").write_text(json.dumps(whole))
    was = dict(ctl.settings["session"])
    ctl.import_setup(str(tmp_path / "f.json"))
    assert ctl.settings["session"] == was


def test_after_an_import_the_hookup_is_confirmed_again_and_nothing_is_imported_during_a_run(ctl, tmp_path, monkeypatch):
    """Importing a file with another load used to end the confirmation, its load being part of the hookup; the load left alone, a
    file's levels still never play on a confirmation given before them."""
    ctl.connect()
    _amplifier(ctl)
    f = ctl.export_setup(str(tmp_path / "all"))["path"]
    ctl.new_project("Line stage", {"dut": "device", "load": 600.0}, path={"mode": "Balanced"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    assert ctl.hookup_info()["confirmed"]
    ctl.import_setup(f)
    assert not ctl.hookup_info()["confirmed"]
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "hookup_not_confirmed"
    ctl.patch_settings({"thd": {"freq": 1000.0}})
    monkeypatch.setattr(ctl, "_relocking", threading.Event())
    with pytest.raises(ApiError) as e:
        ctl.import_setup(f)
    assert e.value.code == "busy" and ctl.settings["thd"]["freq"] == 1000.0


def _setups(ctl, tmp_path):
    """The three ways of applying all project settings to the open project, each holding what _amplifier set."""
    _amplifier(ctl)
    f = ctl.export_setup(str(tmp_path / "all"))["path"]
    data = ctl.setup()
    ctl.save_template("Mine")
    return {"path": lambda: ctl.import_setup(f), "setup": lambda: ctl.apply_setup(data), "template": lambda: ctl.apply_template("Mine")}


@pytest.mark.parametrize("way", ("path", "setup", "template"))
def test_each_way_of_applying_settings_asks_for_the_hookup_again_and_waits_for_what_runs(ctl, tmp_path, monkeypatch, way):
    ctl.connect()
    do = _setups(ctl, tmp_path)[way]
    ctl.new_project("Line stage", {"dut": "device", "load": 8.0}, path={"mode": "Balanced"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    r = do()
    assert not ctl.hookup_info()["confirmed"] and ctl.settings["thd"]["freq"] == 440.0
    assert ctl.settings["zout"]["openOk"] is False and any(x.startswith("Open-circuit measurement was not turned on") for x in r["ignored"])
    # one that changes nothing still ends the confirmation, and every window hears of it
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    rev = ctl.rev
    assert do()["changed"] == 0 and not ctl.hookup_info()["confirmed"] and ctl.rev > rev
    ctl.patch_settings({"thd": {"freq": 1000.0}})
    for held in ({"_relocking": threading.Event()}, {"reports_writing": 1}):
        with monkeypatch.context() as m:
            for k, v in held.items():
                m.setattr(ctl, k, v)
            with pytest.raises(ApiError) as e:
                do()
        assert (e.value.status, e.value.code) == (409, "busy") and ctl.settings["thd"]["freq"] == 1000.0


@pytest.mark.parametrize("way", ("path", "setup", "template"))
@pytest.mark.parametrize("meas", ("noise", "thd"))
def test_settings_are_not_applied_nor_projects_deleted_in_continuous_mode(ctl, tmp_path, way, meas):
    """Noise & hum runs continuously without a confirmation, so ending one never stopped it."""
    ctl.connect()
    do = _setups(ctl, tmp_path)[way]
    ctl.new_project("Line stage", {"dut": "none"}, path={"mode": "Balanced"})
    if meas == "thd":
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    ctl.patch_settings({"thd": {"freq": 1000.0, "drive": "Generator"}})
    freq = ctl.settings["thd"]["freq"]
    ctl.live_start(meas)
    gone = ctl.store.root / "Valve amp.qa403"
    try:
        for act in (do, lambda: ctl.delete_projects([{"path": str(gone), "confirm": "Valve amp"}])):
            with pytest.raises(ApiError) as e:
                act()
            assert (e.value.status, e.value.code) == (409, "busy") and "Continuous mode" in e.value.message
        assert ctl.live is not None and ctl.settings["thd"]["freq"] == freq and gone.is_dir()
        assert ctl.hookup_info()["confirmed"] is (meas == "thd")
    finally:
        ctl.live_stop()
    assert do()["applied"] > 0


@pytest.mark.parametrize("demo", (True, False))
def test_a_settings_file_never_reaches_the_device_or_the_wiring_through_the_demo_device(ctl, tmp_path, demo):
    ctl.new_project("Amp", {"dut": "device"}, path={"mode": "Balanced"})
    ctl.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}})
    f = Path(ctl.export_setup(str(tmp_path / "all"))["path"])
    held = json.loads(f.read_text())
    assert "demoDevice" not in held["settings"]["analyzer"]
    ctl.new_project("Line", {"dut": "device"}, path={"mode": "Balanced"})
    ctl.patch_settings({"analyzer": {"demoDevice": "Loopback"}})
    ctl.patch_settings({"session": {"dut": "device", "load": 0.0}})
    ctl.settings["analyzer"]["demo"] = demo
    was, wired = dict(ctl.settings["session"]), dict(ctl.settings["path"])
    for dev in ("Push-pull amp", "Feedback loop"):
        held["settings"]["analyzer"]["demoDevice"] = dev
        f.write_text(json.dumps(held))
        ctl.import_setup(str(f))
        assert ctl.settings["session"] == was and ctl.settings["path"] == wired and ctl.settings["analyzer"]["demoDevice"] == "Loopback", dev
    # {setup} holds a demo device as GET /setup gives it: used, but nothing is filled in or rewired for it
    ctl.apply_setup({"format": "qa403-setup", "settings": {"analyzer": {"demoDevice": "Feedback loop"}}})
    assert ctl.settings["analyzer"]["demoDevice"] == "Feedback loop" and ctl.settings["session"] == was and ctl.settings["path"] == wired


def test_an_import_goes_into_the_project_it_was_started_for(ctl, tmp_path):
    _amplifier(ctl)
    f = ctl.export_setup(str(tmp_path / "all"))["path"]
    ctl.new_project("A", path={"mode": "Balanced"})
    a = ctl.state()["project"]
    assert a["who"]
    b = ctl.new_project("B", path={"mode": "Balanced"})["path"]
    freq = ctl.settings["thd"]["freq"] = 1234.0
    for meant in ({"project": a["path"], "who": a["who"]}, {"project": a["path"]}, {"who": a["who"]}, {"project": b, "who": a["who"]}):
        with pytest.raises(ApiError) as e:
            ctl.import_setup(f, **meant)
        assert (e.value.status, e.value.code) == (409, "project_changed") and "B" in e.value.message and ctl.settings["thd"]["freq"] == freq
    ctl.close_project()
    with pytest.raises(ApiError) as e:
        ctl.import_setup(f, project=a["path"], who=a["who"])
    assert e.value.code == "project_changed" and "No project is open" in e.value.message
    ctl.open_project(a["path"])
    r = ctl.import_setup(f, project=a["path"], who=a["who"])
    assert r["settings"]["thd"]["freq"] == 440.0 == ctl.settings["thd"]["freq"]
    for bad in ({"project": 5}, {"who": 5}):
        with pytest.raises(ApiError) as e:
            ctl.import_setup(f, **bad)
        assert e.value.code == "bad_request"


@pytest.mark.parametrize("open_first", (True, False), ids=("another open before", "none open before"))
def test_an_import_by_path_goes_into_the_project_that_was_open_when_it_started(ctl, tmp_path, monkeypatch, open_first):
    """A script names no project: another opened while the file is read gets nothing of it."""
    _amplifier(ctl)
    f = ctl.export_setup(str(tmp_path / "all"))["path"]
    b = ctl.new_project("B", path={"mode": "Balanced"})["path"]
    ctl.patch_settings({"thd": {"freq": 1234.0}})
    a = ctl.new_project("A", path={"mode": "Balanced"})["path"]
    read, reading, go = Path.read_text, threading.Event(), threading.Event()

    def held(self, *args, **k):
        text = read(self, *args, **k)
        if str(self) == f and threading.current_thread() is not threading.main_thread():
            reading.set()
            assert go.wait(20)
        return text
    monkeypatch.setattr(Path, "read_text", held)

    def while_reading(do, **meant):
        reading.clear(), go.clear()
        got = []

        def run():
            try:
                got.append(ctl.import_setup(f, **meant))
            except ApiError as e:
                got.append(e)
        t = threading.Thread(target=run)
        t.start()
        assert reading.wait(20)
        do()
        go.set()
        t.join(20)
        return got[0]
    if not open_first:
        ctl.close_project()
    e = while_reading(lambda: ctl.open_project(b))
    assert isinstance(e, ApiError) and (e.status, e.code) == (409, "project_changed") and "B" in e.message and "Nothing was imported." in e.message
    assert ctl.session.name == "B" and ctl.settings["thd"]["freq"] == 1234.0
    if open_first:
        # the same project, closed and opened again meanwhile, is the one it was started for; closed for good, there is none
        ctl.open_project(a)
        assert while_reading(lambda: (ctl.close_project(), ctl.open_project(a)))["settings"]["thd"]["freq"] == 440.0
        assert while_reading(ctl.close_project).code == "project_changed"
        ctl.open_project(a)
    # named, it goes by the name alone, as before
    assert while_reading(lambda: ctl.open_project(b), project=b)["settings"]["thd"]["freq"] == 440.0 and ctl.session.name == "B"


def test_an_import_says_which_curves_and_limits_changed(ctl, tmp_path):
    """They are saved beside the settings, so `changed` doesn't count them: `also` names them."""
    ctl.new_project("One", path={"mode": "Balanced"})
    whole = ctl.setup()
    flat = [[20.0, 0.0], [1000.0, 0.0], [20000.0, 0.0]]
    curve = {"name": "Mask", "points": [[20, -1, 1], [20000, -1, 1]]}
    rule = {"meas": "thd", "reading": "THD+N", "channel": "LR", "max": -60}
    for more, also in (({"userWeighting": {"name": "Flat", "points": flat}}, ["weighting curve"]), ({"frCorrection": {"curve": {"name": "Mic", "points": flat}}}, ["correction curve"]),
                       ({"moreLimits": {"rules": [], "curves": {"fr": curve}}}, ["limit curve of Frequency response"]), ({"moreLimits": {"rules": [rule], "curves": {}}}, ["limit curve of Frequency response", "limits on other readings"])):
        r = ctl.apply_setup(dict(whole, **more))
        assert (r["changed"], r["ignored"], r["also"]) == (0, [], also)
        assert ctl.apply_setup(dict(whole, **more))["also"] == []                                    # (as it is already)
    assert ctl.apply_setup(dict(whole, userWeighting=None, frCorrection=None, moreLimits=None))["also"] == []


def test_a_file_that_is_no_settings_file_changes_nothing(ctl, tmp_path):
    ctl.connect()
    ctl.new_project("One", {"dut": "none"}, path={"mode": "Balanced"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    (tmp_path / "x.json").write_text("{}")
    (tmp_path / "y.json").write_text("not json")
    for f, code in (("x.json", "not_a_setup"), ("y.json", "bad_file"), ("z.json", "bad_file")):
        with pytest.raises(ApiError) as e:
            ctl.import_setup(str(tmp_path / f))
        assert e.value.code == code and "template" not in e.value.message
    assert ctl.hookup_info()["confirmed"]


def test_the_templates_routes_answer_as_before(app):  # noqa: F811
    c, k, tmp = app
    k.new_project("Valve amp", {"kind": AMP, "dut": "device"}, path={"mode": "Balanced"})
    c.set(session={"device": "EL84 amp", "load": 8}, thd={"freq": 440})
    c.save_template("Mine")
    assert [t["name"] for t in c.templates()] == ["Mine"]
    k.new_project("Other", path={"mode": "Balanced"})
    c.request("POST", "/api/v1/setup", {"template": "Mine"})
    s = c.settings()
    assert (s["session"]["load"], s["session"]["device"], s["session"]["kind"], s["thd"]["freq"]) == (8.0, "EL84 amp", AMP, 440.0)      # its device with it
    c.new_project("Third", template="Mine")
    assert c.settings()["session"]["load"] == 8.0
    c.apply_setup(setup={"format": "qa403-setup", "settings": {"session": {"load": 4}}})
    assert c.settings()["session"]["load"] == 4.0
    c.delete_template("Mine")
    assert c.templates() == []


def test_the_panel_has_two_buttons_and_no_page_says_template(app):  # noqa: F811
    c, k, tmp = app
    k.new_project("Valve amp", path={"mode": "Balanced"})
    k.save_template("Mine")
    got = window_js_async(tmp, """
      var posts = [], h = QA.panels('session'), at = h.indexOf('>Settings &amp; sharing<'); QA.toast = function () {};
      QA.post = function (p, b) { posts.push([p, b]); return Promise.resolve(p === '/api/v1/dialog' ? { path: '/x/a.qa403setup.json' } : { path: '/x/a', changed: 1, ignored: [] }); };
      await QA.actions['setup-export'](); await QA.actions['setup-import']();
      done({ panel: QA.unesc(h.slice(at, h.indexOf('Other projects', at)).replace(/<[^>]+>/g, ' ')).replace(/\\s+/g, ' '), all: h, posts: posts });""", k.state(), c.schema())
    p = got["panel"]
    # (what the file holds and leaves out: the (i) of the card, its topic)
    topic = " ".join(json.loads((Path(__file__).resolve().parent.parent / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["project_setup"]["paras"])
    assert "The file contains the settings of all measurement pages, the signal path (wiring, External attenuation, Probe / preamp gain) and the limits." in topic
    assert "does not contain the settings of the Project page" in topic and "You confirm the hookup again before anything plays." in topic
    assert "Export all project settings" in p and "Import all project settings" in p and "Export the project (.zip)" in p
    assert "emplate" not in got["all"] and "Mine" not in got["all"]
    assert [x[1].get("types") for x in got["posts"] if x[0].endswith("dialog")] == [["Project settings (*.json)"]] * 2
    root = Path(__file__).resolve().parent.parent
    for f in ("app/ui/help.json", "README.md"):
        assert "emplate" not in (root / f).read_text(encoding="utf-8"), f


def test_an_import_names_its_project_and_says_what_is_now_in_force(app):  # noqa: F811
    c, k, tmp = app
    k.new_project("Valve amp", {"dut": "device", "load": 8.0}, path={"mode": "Balanced"})
    run = lambda now, answer: window_js_async(tmp, """      // (noqa)
      var posts = [], toasts = [], text = function () { return QA.unesc((QA.pages.sheet() || '').replace(/<[^>]+>/g, ' ')).replace(/[\\s ]+/g, ' ').trim(); };
      QA.toast = function (t) { toasts.push(t); }; QA.fail = function (e) { toasts.push(e.message); };
      var answer = %s; Object.keys(%s).forEach(function (g) { Object.assign(answer.settings[g], (%s)[g]); });
      QA.post = function (p, b) { posts.push([p, b]); if (p === '/api/v1/dialog') return Promise.resolve({ path: '/x/a.json' });
        return answer.no ? Promise.reject(new Error(answer.no)) : Promise.resolve(answer); };
      await QA.actions['setup-import'](); var out = { text: text(), rows: QA.S.ui.imported ? QA.importedRows() : null };
      QA.actions['imported-close'](); out.closed = text(); out.posts = posts; out.toasts = toasts; done(out);""".replace("      // (noqa)", "") % (json.dumps(answer), json.dumps(now), json.dumps(now)), k.state(), c.schema())      # noqa: E731
    st = k.state()
    base = {"changed": 3, "applied": 9, "ignored": [], "settings": st["settings"]}
    got = run({"path": {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced", "pad": 20, "extL": -10.5, "extR": 0}, "thd": {"drive": "Output watts", "outW": 5},
               "tvl": {"drive": "Output volts", "fromV": 0.1, "toV": 2}, "wave": {"drive": "Output volts", "outVpp": 4}}, base)
    assert got["posts"][-1] == ["/api/v1/setup", {"path": "/x/a.json", "project": st["project"]["path"], "who": st["project"]["who"]}]
    assert got["rows"]["path"] == [["Signal path configuration", "Mixed"], ["Generator output configuration", "Balanced"], ["Analyzer input configuration", "Unbalanced"],
                                   ["External attenuation", "20 dB"], ["Probe / preamp gain (L)", "−10.5 dB"], ["Probe / preamp gain (R)", "0 dB"]]
    levels = {a: b.replace("\u00a0", " ") for a, b in got["rows"]["levels"]}
    assert levels == {"Level & distortion": "Output watts, 5 W into 8 Ω", "Stepped level sweep": "Output volts, 0.1 to 2 V RMS", "Square & triangle response": "Output volts, 4 Vpp"}
    assert "Pages with the level set at the device’s output" in got["text"]
    assert "3 settings changed." in got["text"] and "You must confirm the hookup again before anything plays." in got["text"] and "Left out" not in got["text"]
    assert got["closed"] == "" and got["toasts"] == []
    # no page by the device's output: nothing said of it; what was left out is listed; the device's load not named: said
    got = run({"path": {"mode": "Unbalanced"}}, dict(base, changed=1, ignored=["thd.x"]))
    assert "1 setting changed." in got["text"] and "Pages with the level set" not in got["text"] and "Left out thd.x" in got["text"] and got["rows"]["path"][0] == ["Signal path configuration", "Unbalanced"]
    got = run({"thd": {"drive": "Output watts", "outW": 5}, "session": {"load": 0}}, dict(base, changed=0))
    assert "No setting changed." in got["text"] and "Watts need the load" in got["rows"]["levels"][0][1] and "0 Ω" not in got["rows"]["levels"][0][1]
    # a curve or a limit changed: said by its name, and not that nothing changed
    says = lambda **k: run({}, dict(base, **k))["text"]      # noqa: E731
    assert "Project settings imported The weighting curve changed. You must confirm" in says(changed=0, also=["weighting curve"])
    assert "2 settings changed. The weighting curve and the correction curve changed. You must" in says(changed=2, also=["weighting curve", "correction curve"])
    assert "The path calibration, the correction curve and the limits on other readings changed." in says(changed=0, also=["path calibration", "correction curve", "limits on other readings"])
    # refused, another project being open by then: the reason, and no such message
    got = run({}, dict(base, no="Another project, B, is open now. Nothing was imported."))
    assert got["text"] == "" and got["toasts"] == ["Another project, B, is open now. Nothing was imported."]


# -- part 4: no label ends in an ellipsis ----------------------------------------------------------------------------------------------

DOTS = r"(?:…|\.\.\.)"
# what a button, a link, a menu's or a pulldown's entry, a heading or a tab holds, tag to tag: its words end where a tag or a
# string that a condition chose ends (${on ? 'Done' : 'Cards'}); its attributes (a name for a screen reader) are looked at too
ELEMENT = re.compile(r"<(button|a|option|optgroup|summary|h[1-6]|label|th)\b(?:(?!</\1>)[\s\S]){0,2500}</\1>")
# ... and the words handed to what draws one: a button's, an entry's label, a choice's
CALLS = (re.compile(r"R\.button\((?:[^()]|\([^()]*\)){0,400}"), re.compile(r"\blabel: *(?:[^,}]*\? *)?(?:'[^'\n]*'|\"[^\"\n]*\"|`[^`\n]*`)(?: *: *'[^'\n]*')?"),
         re.compile(r"\bpanel\('[^'\n]*'"), re.compile(r"(?:aria-label|placeholder-label)=\"[^\"\n]*\""), re.compile(r"\bopt\('[^'\n]*', *'[^'\n]*'"))
# a value cut short is not a name: the count that a check is still to give
CUT = ("'…' : n[k]",)


def dotted(src):
    """The labels in a source of the window that end in an ellipsis, each with what is around it."""
    out = []
    for rx in (ELEMENT,) + CALLS:
        for m in rx.finditer(src):
            for d in re.finditer(DOTS + r"(?=\s*(?:['\"`<]|\$\{))", m.group(0)):
                near = m.group(0)[max(0, d.start() - 40):d.end() + 12]
                if not any(c in near for c in CUT) and not re.search(r"[(,=\s]\.\.\.$", m.group(0)[:d.end()]):
                    out.append(" ".join(near.split()))
    return out


@pytest.mark.parametrize("bad", ('<button type="button" class="tool">Export runs…</button>', "<button>${on ? 'Done' : 'Cards…'}</button>", "R.button('Open another...', 'x')",
                                 "<option value=\"\">Choose one…</option>", "{ v: 'PPO', label: 'Points per octave…' }", "<h2>Export runs…</h2>",
                                 '<button aria-label="Characterise the analyzer…">x</button>', "R.button(cv ? 'Another curve…' : 'Import', 'x')", "<button>Earlier runs (${n})…</button>"))
def test_the_guard_finds_a_label_that_ends_in_an_ellipsis(bad):
    assert dotted(bad), bad
    assert dotted(bad.replace("…", "").replace("...", "")) == []


def test_no_label_ends_in_an_ellipsis():
    """The owner: "don't use "..." notation in the tool. It's too casual." Buttons, links, menus, headings and pulldowns, in the
    window's sources, the menu bar, the Guide's titles and the list of names."""
    root = Path(__file__).resolve().parent.parent
    found = {}
    for f in sorted((root / "app" / "ui" / "js").glob("*.js")) + [root / "app" / "ui" / "index.html"]:
        if f.name != "selftest.js":
            found[f.name] = dotted(re.sub(r"(?m)^\s*//.*$", "", f.read_text(encoding="utf-8")))
    from app import menus
    ends = re.compile(DOTS + r"\s*$")
    found["menus.py"] = [t for t in list(menus.commands()) + [m[0] for m in menus.MENUS] if ends.search(t)]
    topics = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    found["help.json"] = [t["title"] for t in topics.values() if ends.search(t.get("title", ""))]
    terms = json.loads((root / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))["terms"]
    found["terms.json"] = [t["name"] for t in terms if ends.search(t["name"])]
    assert {k: v for k, v in found.items() if v} == {}
    # and no sentence names one with its former dots
    names = r"Characterise|Close the project and characterise|Export runs|Import from a (?:file|project)|Import a sequence|New sequence|Create a sequence|Change the wiring|Cards|Custom list|Your own|Export CSV|Check the Hookup|Another folder|Open another"
    for f in ("app/ui/help.json", "README.md", "app/characterise.py", "app/controller.py", "app/server.py", "app/report.py", "docs/measurements.md", "docs/api-reference.md"):
        assert re.findall(rf"\b(?:{names}){DOTS}", (root / f).read_text(encoding="utf-8")) == [], f
