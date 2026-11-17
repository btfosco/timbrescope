"""The window's own code, run outside the window: its scripts loaded into JavaScriptCore (osascript, macOS) with a small
stand-in for the page, fed the state a demo server gives, and asked what it would draw or send. The self-test
(python -m app --smoke) clicks through the real window; these look at one piece of it at a time, quickly."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots
if sys.platform != "darwin" or not shutil.which("osascript"):
    pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)", allow_module_level=True)

from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "ui" / "js"
FILES = ("core.js", "panels.js", "tiles.js", "graph.js", "pages.js", "help.js", "creator.js", "main.js")
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))

# The page as far as the scripts need it to load and draw into strings: elements that take what is put in them, no
# network (fetch never answers), no timers (a timer's function never runs), no storage.
PAGE = r"""
var window = this; window.addEventListener = function () {}; window.matchMedia = null;
var __els = {};
function __el(id) {
  return { id: id, innerHTML: '', className: '', dataset: {}, style: {}, value: '', hidden: false, scrollTop: 0, scrollHeight: 0, clientWidth: 800, clientHeight: 600, offsetHeight: 400,
    classList: { _s: {}, add: function (c) { this._s[c] = 1; }, remove: function (c) { delete this._s[c]; }, toggle: function (c, on) { if (on === undefined) on = !this._s[c]; if (on) this._s[c] = 1; else delete this._s[c]; return on; }, contains: function (c) { return !!this._s[c]; } },
    addEventListener: function () {}, removeEventListener: function () {}, querySelector: function () { return null; }, querySelectorAll: function () { return []; },
    getBoundingClientRect: function () { return { left: 0, top: 0, width: 800, height: 600, right: 800, bottom: 600 }; }, getContext: function () { return null; },
    contains: function () { return false; }, closest: function () { return null; }, appendChild: function () {}, setAttribute: function () {}, getAttribute: function () { return null; },
    scrollIntoView: function () { (window.__scrolled = window.__scrolled || []).push(id); }, focus: function () {}, blur: function () {} };
}
var document = { querySelector: function () { return null; }, getElementById: function (id) { return __els[id] || (__els[id] = __el(id)); }, addEventListener: function () {}, querySelectorAll: function () { return []; },
  documentElement: __el('html'), body: __el('body'), activeElement: null, visibilityState: 'visible', createElement: function (t) { return __el(t); } };
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
var location = { origin: 'http://127.0.0.1:1', search: '', href: 'http://127.0.0.1:1/' };
var setTimeout = function () { return 0; }, clearTimeout = function () {}, setInterval = function () { return 0; }, clearInterval = function () {}, requestAnimationFrame = function () { return 0; };
var navigator = { userAgent: 'x' };
var fetch = function () { return new Promise(function () {}); };
var ResizeObserver = function () { return { observe: function () {}, disconnect: function () {} }; };
"""


def window_js(tmp_path: Path, body: str, state: dict, schema: dict, ui: dict | None = None):
    """Run `body` (a function body that returns something JSON can carry) with the window's scripts loaded, the state
    and the schema as the server gave them, and `ui` merged into the window's own state; its answer, parsed."""
    src = PAGE + "\n".join((JS / f).read_text(encoding="utf-8") for f in FILES)
    src += ("\n;(function () { QA.S.server = " + json.dumps(state) + "; QA.S.help = " + json.dumps(HELP) + "; QA.S.schema = " + json.dumps(schema)
            + "; Object.assign(QA.S.ui, " + json.dumps(ui or {}) + "); QA.S.results = QA.S.results || {};"
            + " return JSON.stringify((function () {\n" + body + "\n})()); })()")
    f = tmp_path / "window.js"
    f.write_text(src, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def run(tmp_path, c, ctl, body, ui=None):
    return window_js(tmp_path, body, ctl.state(), c.schema(), ui)


# -- the recipe creator --------------------------------------------------------------------------------------------------------
def test_a_level_set_in_the_creator_is_one_the_app_takes_and_saves(app):
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    body = run(tmp, c, ctl, "QA.creator.open({}); QA.creator.levelAdd(); var cr = QA.S.ui.creator; cr.draft.name = 'One level'; return QA.creator.body(cr);")
    assert "custom" not in body["levels"]["level"]                      # no Your own… entry: the unit is left out, not ''
    assert body["steps"][0]["settings"]["thd"]["outV"] == {"level": "V"}  # the step takes the level at once
    chk = c.check_recipe(body)
    assert chk["ok"] is True and chk["problem"] is None and chk["steps"][0]["preview"]["thd"]["outV"] == 1.0
    saved = c.save_recipe(body)
    assert saved["name"] == "One level" and c.recipe(saved["id"], raw=True)["levels"]["level"]["default"] == "1v"


def test_a_draft_with_an_empty_unit_is_sent_without_it_and_a_level_that_can_t_be_bound_says_the_problem(app):
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    ans = run(tmp, c, ctl, """
      QA.creator.open({}); QA.creator.levelAdd(); var cr = QA.S.ui.creator; cr.draft.name = 'Old draft';
      cr.draft.levels.level.custom = '';                               // as a draft made before kept it
      var sent = QA.creator.body(cr);
      // the app's answer for a draft whose levels can't be bound: a problem, no words at a level, the step's reason internal
      cr.check = { ok: false, problem: { step: null, field: 'levels', message: 'Measurement level: its unit isn’t one the app knows.' }, problems: [],
                   steps: [{ tokens: { thd: { outV: 'the measurement level, in V' } }, preview: { thd: { outV: null } }, why: { thd: { outV: 'an internal reason' } } }] };
      cr.checkRev = cr.rev; cr.checkErr = null;
      var tk = QA.creator.ctx(cr, 0).token('thd', 'outV');
      return { sent: sent.levels.level, why: tk.why };""")
    assert "custom" not in ans["sent"]
    assert "Measurement level: its unit isn’t one the app knows" in ans["why"] and "internal" not in ans["why"]


# -- the Recipes page: the run on show, one way of drawing it ---------------------------------------------------------------
TWO = {"name": "Two steps", "session": {"dut": "device"},
       "steps": [{"name": "A quick reading", "meas": "thd", "base": "defaults", "settings": {"thd": {"fft": 8192}}},
                 {"name": "Too loud for the ceiling", "meas": "thd", "base": "defaults",
                  "settings": {"thd": {"drive": "Output volts", "outV": 5.0, "fft": 8192, "range": "Auto"}}}]}


def bench(c, ctl):
    """A device project on the demo loopback, connected, its hookup confirmed."""
    c.new_project("Window", dut="device", device="A line stage")
    c.connect(demo=True)
    c.set(analyzer={"settle": 0.1})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")


def test_an_ended_recipe_is_drawn_from_its_kept_run_and_the_left_list_says_it_couldn_t_run_through(app):
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(TWO)["id"]
    job = c.run_recipe(rid, wait=True, timeout=120, show=False)
    assert job["state"] == "failed"                                     # step 2 is refused at the ceiling: nothing louder played
    ans = run(tmp, c, ctl, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st), runs: st.recipeRuns };")
    kept = ans["runs"][-1]
    assert kept["state"] == "failed" and kept["steps"][1]["state"] == "failed"
    card = ans["card"]
    assert "Couldn’t run" in card                                       # the step that couldn't run says so, as the kept run has it
    assert f'data-act="film-open" data-id="{kept["steps"][0]["runId"]}"' in card     # the step that ran opens its run
    assert "couldn’t run through · 1 of 2 steps run" in card and ">done<" not in card and " done " not in card
    assert ans["line"] == "Two steps · couldn’t run through, 1 of 2 steps run"       # not "0 passed, 0 failed"
    # with no recipe job in the state (another project's, a restart), the project's last kept run, drawn the same way
    ans2 = run(tmp, c, ctl, "var st = QA.S.server; st.job = null; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };")
    assert "Couldn’t run" in ans2["card"] and "the last recipe run here" in ans2["card"] and ans2["line"] == ans["line"]


def test_a_step_whose_run_is_in_the_trash_is_said_not_linked(app):
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(dict(TWO, steps=TWO["steps"][:1]))["id"]
    c.run_recipe(rid, wait=True, timeout=120, show=False)
    step_run = c.recipe_runs()[-1]["steps"][0]["runId"]
    c.delete_run(step_run)
    card = run(tmp, c, ctl, "return QA.recipeRunCard(QA.S.server);")
    assert f'data-id="{step_run}"' not in card and "(its run is in the trash)" in card
    # a kept step marked trashed by the app is said the same way, whether or not the trash still lists it
    card = run(tmp, c, ctl, "var st = QA.S.server; st.trash = []; st.recipeRuns[st.recipeRuns.length - 1].steps[0].trashed = true; return QA.recipeRunCard(st);")
    assert f'data-id="{step_run}"' not in card and "(its run is in the trash)" in card


def test_a_step_run_older_than_the_state_s_list_still_opens_and_a_unit_stays_with_its_number(app):
    c, ctl, tmp = app
    bench(c, ctl)
    one = dict(TWO, steps=[dict(TWO["steps"][0], name="A reading at 1 kHz and 1 W")])
    rid = c.save_recipe(one)["id"]
    c.run_recipe(rid, wait=True, timeout=120, show=False)
    step_run = c.recipe_runs()[-1]["steps"][0]["runId"]
    # the state lists only the project's newest 60 runs: a step's run older than those is in the project still, and opens
    card = run(tmp, c, ctl, "var st = QA.S.server; st.runs = []; st.trash = []; return QA.recipeRunCard(st);")
    assert f'data-act="film-open" data-id="{step_run}"' in card and "in the trash" not in card
    assert "at 1\u00a0kHz and 1\u00a0W" in card                         # the name wraps between words, never between 1 and W
    assert QA_UNITS_KEPT == run(tmp, c, ctl, "return " + json.dumps([x.replace("\u00a0", " ") for x in QA_UNITS_KEPT]) + ".map(QA.unitsWhole);")


# a number and its unit kept together; a word that only starts like a unit, or a lone number, left as it is
QA_UNITS_KEPT = ["1\u00a0W into 8\u00a0Ω", "10\u00a0kHz", "0.5\u00a0%", "step 1 stage", "pass 1 of 2", "3\u00a0dBV and 2 Amps"]


def test_a_waiting_series_says_its_pass_in_the_left_list_and_its_card(app):
    c, ctl, tmp = app
    bench(c, ctl)
    every = {"name": "Every level", "session": {"dut": "device"}, "every": "level",
             "levels": {"level": {"label": "Into 33 Ω", "default": "a", "side": "output", "choices": [
                 {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2}]}},
             "about": "A stage at {level}.",
             "steps": [{"name": "Reading at {level}", "meas": "thd", "base": "defaults", "ask": "Set the volume.",
                        "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto"}}}]}
    rid = c.save_recipe(every)["id"]
    job = c.run_recipe(rid, wait=True, timeout=120, show=False)
    assert job["state"] == "waiting"
    ans = run(tmp, c, ctl, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st), due: QA.bannerDue(null, st) };")
    assert ans["line"] == "Every level · pass 1 of 2 · step 1 of 1"
    assert "pass 1 of 2 · at 0.1 V · step 1 of 1" in ans["card"] and "Waiting for you" in ans["card"]
    assert ans["due"] is True                                           # the banner with Done: continue is brought into view
    # the card of the recipe, ticked to run at every level: the level's own words (Ω kept), About and the ceiling line follow
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeEvery": {rid: "level"}})
    assert "Run at every into 33 Ω in turn" in page and "into 33 ω" not in page
    assert "A stage at every level." in page and "ends that pass at the first step that would play it" in page
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeEvery": {rid: ""}})
    assert "A stage at 0.1 V." in page and "stops the recipe at the first step that would play it" in page
    c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})


def test_the_hookup_sheet_before_a_recipe_says_what_the_recipe_does(app):
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A valve line stage with a long name that would not fit the box", load=10000)
    sheet = run(tmp, c, ctl, "QA.S.ui.pendingRecipe = 'line-solid'; QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: QA.S.server.hookup.checks.map(function () { return false; }), why: false, key: QA.S.server.hookup.key }; return QA.pages.sheet();")
    assert "The analyzer will play" not in sheet                         # not the page's tone
    assert "“Line stage, solid-state” runs 9 steps" in sheet
    assert "a quiet probe reads the gain first" in sheet
    assert "Step 1 plays nothing (it listens): the first tone is step 2’s." in sheet
    assert "It stops to ask for a second load of 100 kΩ (ten times the first, 10 kΩ) at step 9." in sheet   # Output impedance's swap
    assert sheet.count("never above") == 1                              # the ceiling once, in the lead
    assert 'data-act="hookup-wiring"' in sheet and "Change the wiring…" in sheet
    assert "would not fit the box" in sheet and "…" not in sheet.split("hookup-svg")[1].split("</svg>")[0]   # the name wraps, whole
    # the loads a recipe stops for, worked out against the project's load; with none named, said against it
    c.set(session={"load": 8})
    plays = run(tmp, c, ctl, "return ['amp-valve', 'amp-solid', 'headphone-sbaf'].map(function (id) { return QA.recipePlays(QA.recipeOf(id)); });")
    assert "It stops to ask for a second load of 16 Ω (twice the first, 8 Ω) at step 12." in plays[0]
    assert "It stops to ask for a second load of 4 Ω (half the first, 8 Ω) at step 11." in plays[1]
    assert "It stops to ask for a load of 330 Ω before step 1 and a load of 33 Ω before step 9." in plays[2]
    c.set(session={"load": 0})
    plays = run(tmp, c, ctl, "return QA.recipePlays(QA.recipeOf('amp-valve'));")
    assert "It stops to ask for a second load, twice the load named on the Project page, at step 12." in plays


def test_the_verdict_on_an_at_least_limit_says_at_least(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"grade": "S/N against the reference", "fft": 8192}, limits={"on": True, "noise": 60.0})
    c.run("noise", wait=True)
    res = c.results("noise")
    assert res["verdict"]["atLeast"] is True
    head = run(tmp, c, ctl, "QA.S.results.noise = " + json.dumps(res) + "; QA.S.server.view.page = 'noise'; document.getElementById('plot').clientWidth = 0;"
               " QA.graph.render('noise'); return document.getElementById('graphHead').innerHTML;")
    assert " ≥ 60.0" in head and " ≤ " not in head and "at least 60" in head


# -- the window's layout and its words, piece by piece ------------------------------------------------------------------------
RENDER = "QA.renderers.forEach(function (f) { f(); });"


def test_an_info_button_on_the_welcome_screen_shows_its_topic_and_the_guide_is_shown_before_the_graph(app):
    c, ctl, tmp = app
    ans = run(tmp, c, ctl, RENDER + " var g = document.getElementById('guide'); return { hidden: g.classList.contains('hidden'), html: g.innerHTML };",
              ui={"topic": "session_kind", "guide": False})
    assert ans["hidden"] is False and HELP["topics"]["session_kind"]["title"] in ans["html"]          # at once, beside the welcome screen
    bench(c, ctl)
    c.run("thd", wait=True)
    # the guide opened: shown before the graph is drawn, so the graph is drawn to the main column's new width
    ans = run(tmp, c, ctl, "var seen = null; QA.graph.render = function () { seen = !document.getElementById('guide').classList.contains('hidden'); };"
              " document.getElementById('guide').classList.add('hidden'); " + RENDER + " return seen;", ui={"guide": True})
    assert ans is True


def test_a_page_whose_run_is_still_coming_says_analysing_not_not_run(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.run("gen", wait=True) if False else c.run("thd", wait=True)
    ans = run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results = {}; return { line: QA.pages.runLine('thd'), tiles: QA.tiles('thd') };")
    assert ans["line"].endswith("· analysing…") and "Not run yet" not in ans["line"]
    assert "not run" not in ans["tiles"] and "analysing…" in ans["tiles"]
    ans = run(tmp, c, ctl, "QA.S.server.view.page = 'fr'; QA.S.results = {}; return { line: QA.pages.runLine('fr'), tiles: QA.tiles('fr') };")
    assert ans["line"].startswith("Not run yet") and "not run" in ans["tiles"]                    # no run at all: as before
    # the app couldn't give the run's results: said so, not "analysing" for as long as that lasts
    ans = run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results = {}; QA.S.resultsFailed = { thd: QA.S.server.current.thd };"
              " return { line: QA.pages.runLine('thd'), tiles: QA.tiles('thd'), fetching: QA.fetching('thd') };")
    assert ans["line"].endswith("· couldn’t be read") and ans["fetching"] is False
    assert "couldn’t be read" in ans["tiles"] and "analysing…" not in ans["tiles"] and "not run" not in ans["tiles"]


def test_an_impedance_jig_run_is_the_jig_s_not_a_loopback(app):
    c, ctl, tmp = app
    c.new_project("Jig", dut="jig", device="A 10 kΩ resistor")
    c.connect(demo=True)
    c.set(path={"mode": "Unbalanced", "chan": "Left"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.set(imp={"len": 65536})
    c.run("imp", wait=True)
    res = c.results("imp")
    ans = run(tmp, c, ctl, "QA.S.results.imp = " + json.dumps(res) + "; QA.S.server.view.page = 'imp'; return { line: QA.pages.runLine('imp'), film: QA.pages.film('imp') };")
    assert "on the impedance jig" in ans["line"] and "loopback" not in ans["line"]
    assert "loopback" not in ans["film"] and "· jig" in ans["film"]
    # the card keeps its width: a line it cuts holds its whole text in its title
    assert 'title="A 10 kΩ resistor · jig · ' in ans["film"]


def test_the_hints_beside_a_field_being_typed_into_follow_what_the_app_now_says(app):
    c, ctl, tmp = app
    bench(c, ctl)
    # a region holding a focused field isn't redrawn; its hints are put right in place, the one around the field left alone
    ans = run(tmp, c, ctl, r"""
      var field = { tagName: 'INPUT', type: 'text', dataset: {}, id: 'f' };
      var mk = function (cls, html, holds) { return { className: cls, innerHTML: html, contains: function (x) { return holds && x === field; } }; };
      var hints = [mk('hint', 'old one', false), mk('hint', 'old two', false), mk('hint', 'the field’s own', true)];
      var region = document.getElementById('panels');
      region.querySelectorAll = function (s) { return s === '.hint' ? hints : []; };
      region.contains = function (x) { return x === field; };
      document.activeElement = field;
      document.createElement = function () {
        var box = { innerHTML: '' };
        box.querySelectorAll = function (s) { var out = []; box.innerHTML.replace(/<div class="(hint[^"]*)">([^<]*)<\/div>/g, function (m, c, t) { out.push({ className: c, innerHTML: t }); }); return out; };
        return box;
      };
      QA.setHTML(region, '<input id="f"><div class="hint">new one</div><div class="hint bad">new two</div><div class="hint">changed too</div>');
      var after = hints.map(function (h) { return [h.className, h.innerHTML]; }), drawn = region.innerHTML;
      // drawn with another number of hints: nothing is put in place, all waits for the redraw
      QA.setHTML(region, '<input id="f"><div class="hint">only one</div>');
      return { after: after, drawn: drawn, again: hints.map(function (h) { return h.innerHTML; }) };""")
    assert ans["after"] == [["hint", "new one"], ["hint bad", "new two"], ["hint", "the field’s own"]]
    assert ans["drawn"] == ""                                           # the region itself, the field in it, untouched
    assert ans["again"] == ["new one", "new two", "the field’s own"]


def test_the_analyzer_s_waits_show_measured_and_the_project_page_has_the_load_s_tolerance(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8, "loadTol": 5}, analyzer={"settle": "Measured"})
    ans = run(tmp, c, ctl, "return { an: QA.panels('analyzer'), se: QA.panels('session') };")
    for key in ("relock", "settle"):                                    # the default, Measured, is offered and shown as the setting
        sel = ans["an"].split(f'data-set="analyzer.{key}"')[1].split("</select>")[0]
        assert '<option value="Measured" selected>' in sel
    assert "Don’t wait" in ans["an"] and "Measures at once" not in ans["an"] and "For noise readings down to a few hertz" not in ans["an"]
    assert 'data-set="session.loadTol"' in ans["se"] and "±0.21 dB" in ans["se"]


def test_tiles_are_named_for_what_they_read_and_a_share_keeps_its_percent(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(fr={"len": 65536}, limits={"on": True, "fr": 1.0})
    c.run("fr", wait=True)
    c.run("thd", wait=True)
    fr, thd = c.results("fr"), c.results("thd")
    ans = run(tmp, c, ctl, "QA.S.results.fr = " + json.dumps(fr) + "; QA.S.results.thd = " + json.dumps(thd) + "; return { fr: QA.tiles('fr'), thd: QA.tiles('thd') };")
    assert "Bandwidth, ±1 dB" in ans["fr"] and "Inside the ±1.0 dB limit" in ans["fr"] and "Within ±" not in ans["fr"]
    assert "on the curve smoothed to 1/24 octave" in ans["fr"]
    assert "distortion\u00a0&lt;1\u00a0%" in ans["thd"]                       # a share in the tile never splits from its %


def test_the_creator_s_preview_follows_the_default_and_its_level_button_reads_plainly(app):
    c, ctl, tmp = app
    bench(c, ctl)
    raw = c.recipe("amp-solid", raw=True)
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'a.json'); var L = cr.draft.levels.level;"
              " var j = L.choices.findIndex(function (x) { return x.rated === -4.7712 || x.id === 'third'; }); QA.creator.choiceField('level', j, 'default', true);"
              " cr.open = 1; cr.draft.steps[1].settings.thd.outW = 2; return { pick: cr.picks.level, def: L.default, view: QA.creator.view() };")
    assert ans["pick"] == ans["def"]                                    # the preview is on the new default at once
    assert "Use the recipe’s level as the output level: a third of the rated power" in ans["view"]
    assert "(Project page))" not in ans["view"]
    assert "says Use the recipe’s level" not in ans["view"]


def test_the_progress_line_moves_inside_a_long_capture(app):
    c, ctl, tmp = app
    body = """var p = { measurement: 'thd', index: 0, of: 1, k: 0, n: 3, message: 'Acquiring 1–4 of 4', capture: { s: 45, of: 90 } };
    var q = { measurement: 'thd', index: 0, of: 1, k: 0, n: 3, message: 'Acquiring 1–4 of 4' };
    var r = { measurement: 'thd', index: 0, of: 1, k: 2, n: 3, message: 'Crosstalk: R driven', capture: { s: 1.2, of: 2.0 } };
    return { words: QA.progressWords(p), frac: QA.progressFrac(p), still: QA.progressFrac(q), stillWords: QA.progressWords(q), late: QA.progressFrac(r), short: QA.progressWords(r) };"""
    ans = run(tmp, c, ctl, body)
    assert ans["words"] == "Acquiring 1–4 of 4 · 45 s of 90 s" and abs(ans["frac"] - 0.5 / 3) < 1e-9     # half of the first of three parts
    assert ans["still"] == 0 and ans["stillWords"] == "Acquiring 1–4 of 4"                                    # as before, without a capture
    assert abs(ans["late"] - (2 + 0.6) / 3) < 1e-9 and ans["short"] == "Crosstalk: R driven"                 # a 2 s block: no seconds shown
