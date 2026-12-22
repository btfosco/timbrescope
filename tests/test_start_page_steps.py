"""The start page (0.56.0): a new project in four numbered steps, each closed until the ones before it are answered; one
window to open, delete and import projects; all project settings in one file, without the device's details.

Demo mode only: a simulated analyzer. A deleted project goes to a folder of the test's own, never to this computer's Trash."""
import pytest

from app import canned
from app.controller import Controller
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
  var wire = function (k, v) { return act('new-wiring', { key: k, v: v }); };
  var look = function () {
    var h = QA.pages.welcome(), out = { html: h, steps: {} };
    (h.match(/<li class="wstep[\s\S]*?<\/li>/g) || []).forEach(function (x) {
      var n = x.match(/data-step="(\d)"/)[1], ctl = x.match(/<(button|input|select)\b[^>]*>/g) || [];
      out.steps[n] = { cls: x.match(/class="wstep ?([a-z]*)"/)[1], current: /^<li[^>]*aria-current="step"/.test(x), off: /^<li[^>]*aria-disabled="true"/.test(x),
        num: (x.match(/class="wnum"[^>]*>(\d)</) || [])[1], n: ctl.length, live: ctl.filter(function (c) { return !/ disabled/.test(c); }).length,
        checked: ctl.filter(function (c) { return / checked| class="on"/.test(c); }).map(function (c) { return (c.match(/data-key="(\w+)"/) || ['', c.match(/data-act="([\w-]+)"/)[1]])[1] + ':' + c.match(/data-v="([^"]*)"/)[1]; }),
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
            assert bool(st[str(n)]["need"]) == (n == nxt), (k, n)                            # one line, beside the step to do next
    assert got["blank"] == "1"
    assert got["a"]["steps"]["1"]["need"] == "Give the project a name first."
    assert got["b"]["steps"]["2"]["need"] == "Choose Manual mode or Test sequence."
    assert got["c"]["steps"]["3"]["need"] == "Choose a signal path configuration first."
    assert not got["b"]["steps"]["2"]["checked"] and not got["c"]["steps"]["3"]["checked"]      # nothing chosen for the person
    assert got["again"]["steps"]["2"]["checked"] == ["new-how:manual"] and got["again"]["steps"]["3"]["checked"] == ["mode:Balanced"]   # answers stay


def test_a_name_that_is_taken_is_said_at_the_first_step(app):  # noqa: F811
    got = form(app, """
      ['Line stage', ' line STAGE ', 'A/B', 'A : B', 'Line stage 2'].forEach(function (n) { QA.S.ui.wName = n; var l = look(); out[n] = [l.next, l.steps[1].need, / aria-invalid="true"/.test(l.html)]; });""")
    said = "The projects folder already has a project with this name. Enter another name."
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
    assert "Manual mode : you run each measurement yourself" in got["f"]["steps"]["2"]["text"]
    assert got["posts"] == [["/api/v1/projects", {"name": "Bench", "path": {"mode": "Unbalanced"}}]] and got["toasts"] == ["Created Bench."]
    assert got["after"]["next"] == "1" and not any(s["checked"] for s in got["after"]["steps"].values())       # the form is empty again


def test_an_existing_sequence_is_chosen_from_the_list(app):  # noqa: F811
    got = form(app, """
      QA.S.ui.wName = 'P'; seq('existing'); out.early = QA.S.ui.wSeq || '';                     // (Test sequence not chosen: its list is closed)
      how('sequence'); out.a = look(); seq('existing'); out.b = look(); QA.S.ui.wKind = 'gone'; out.gone = look();
      QA.S.ui.wKind = '%s'; out.c = look(); wire('mode', 'Balanced'); await act('project-new'); out.page = QA.S.ui.recipeFocus;""" % AMP)
    amp = next(r for r in canned.load() if r["id"] == AMP)
    assert got["early"] == ""
    assert [got[k]["next"] for k in "abc"] == ["2", "2", "3"] and got["gone"]["next"] == "2"
    assert got["a"]["steps"]["2"]["need"] == "Use an existing sequence or create one."
    assert got["b"]["steps"]["2"]["need"] == "Choose a sequence from the list."
    assert '<select id="wKind" data-ui-select="wKind" aria-label="Test sequence" disabled>' in got["a"]["html"]
    assert '<select id="wKind" data-ui-select="wKind" aria-label="Test sequence">' in got["b"]["html"]
    assert " ".join(amp["about"].split("{")[0].split()) in got["c"]["text"] and "Its sequence opens when the project is created." in got["c"]["text"]
    assert got["posts"][0][1]["fields"]["kind"] == AMP and got["page"] == AMP


def test_a_custom_sequence_saved_is_the_one_chosen_and_cancelled_changes_nothing(app):  # noqa: F811
    c, ctl, tmp = app
    got = form(app, """
      QA.S.ui.wName = 'P'; how('sequence'); await seq('custom'); out.open = !!QA.S.ui.creator; out.while = look();
      QA.creator.close(true); out.cancelled = look();
      seq('existing'); QA.S.ui.wKind = '%s'; await seq('custom'); QA.creator.close(true); out.kept = look();
      await seq('custom'); QA.S.ui.creator.draft.name = 'Mine';
      QA.post = function (p, b) { QA.S.server.recipes.push({ id: 'mine', name: 'Mine', kind: 'user', about: 'Made just now.', steps: [] }); return Promise.resolve({ id: 'mine', name: 'Mine' }); };
      await QA.creator.save(); out.saved = look(); out.closed = !QA.S.ui.creator;""" % AMP)
    assert got["open"] and got["while"]["steps"]["2"]["checked"] == ["new-how:sequence", "new-seq:custom"] and got["while"]["next"] == "2"
    assert got["cancelled"]["steps"]["2"]["checked"] == ["new-how:sequence"] and got["cancelled"]["next"] == "2"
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
KEY = {"Tab": {"key": "Tab", "vk": 9}, "Enter": {"key": "Enter", "vk": 13, "text": "\r"}, "Space": {"key": " ", "code": "Space", "vk": 32, "text": " "}}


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
    """Typed, step 2 opens with the letters, the keyboard left in the name; Tab never stops on a step not reached; Enter in the
    name makes nothing; Enter twice on the button makes one project."""
    ctl, b, url = served
    typed = "(function () { var e = document.getElementById('wName'); e.focus(); document.execCommand('insertText', false, 'Unit 7'); return new Promise(function (r) { setTimeout(function () { r(%s); }, 300); }); })()" % AT
    live = "Array.prototype.map.call(document.querySelectorAll('.wstep'), function (s) { return s.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled)').length > 0; })"
    got = b.run(url, 1280, 800, READY, [
        {"eval": live}, {"eval": typed}, {"eval": live}, KEY["Enter"], do("await new Promise(function (r) { setTimeout(r, 300); }); return !!QA.S.server.project;"),
        do("$('#wName').focus();"), KEY["Tab"], KEY["Tab"], {"eval": AT}, KEY["Space"], do("await until(function () { return QA.S.ui.wHow === 'manual'; }); QA.renderNow(); return " + AT + ";"),
        KEY["Tab"], KEY["Tab"], {"eval": AT}, KEY["Space"], do("await until(function () { return QA.S.ui.wWired; }); QA.renderNow(); return QA.S.ui.wWired.mode;"),
        KEY["Tab"], {"eval": AT}, KEY["Enter"], KEY["Enter"], do("await until(function () { return QA.S.server.project; }); return QA.S.server.project.name;")])
    assert got[0] == [True, False, False, False] and got[1] == "wName" and got[2] == [True, True, False, False]
    out = [x for x in got if x is not None and x is not True]
    assert False in out                                                               # (Enter in the name: no project)
    assert "new-how:manual" in out and "new-wiring:Unbalanced" in out and "project-new:" in out and out[-1] == "Unit 7"
    assert len(ctl.projects()["projects"]) == 1
