"""The window's own code, run outside the window: its scripts loaded into JavaScriptCore (osascript, macOS) with a small
stand-in for the page, fed the state a demo server gives, and asked what it would draw or send. The self-test
(python -m app --smoke) clicks through the real window; these look at one piece of it at a time, quickly."""
import json
import re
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
    # step 2 is refused at the ceiling: nothing louder played. Kept "couldn't run" while the rest goes on, the run ending
    # done (16 Nov decisions, W-07); before that the run itself ended failed. The card says the step couldn't run either way.
    assert job["state"] in ("failed", "done")
    ans = run(tmp, c, ctl, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st), runs: st.recipeRuns };")
    kept = ans["runs"][-1]
    assert kept["state"] == job["state"] and kept["steps"][1]["state"] == "failed"
    card = ans["card"]
    assert "Couldn’t run" in card                                       # the step that couldn't run says so, as the kept run has it
    assert f'data-act="film-open" data-id="{kept["steps"][0]["runId"]}"' in card     # the step that ran opens its run
    assert "1 of 2 steps run, 1 couldn’t run" in card and ">done<" not in card and " done " not in card
    assert ans["line"].startswith("Two steps · ") and "1 of 2 steps run" in ans["line"] or ans["line"].endswith(", 1 couldn’t run")     # not "0 passed, 0 failed" alone
    assert "couldn’t run" in ans["line"]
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


def test_a_waiting_series_says_its_round_in_the_left_list_and_its_card(app):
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
    assert ans["line"] == "Every level · round 1 of 2 · step 1 of 1"          # one go of the series is a round (16 Nov decisions)
    assert "round 1 of 2 · at 0.1 V · step 1 of 1" in ans["card"] and "Waiting for you" in ans["card"]
    assert ans["due"] is True                                           # the banner with Done: continue is brought into view
    # the card of the recipe, ticked to run at every level: the level's label quoted whatever its shape (Ω kept), About and
    # the ceiling line follow; the steps that don't follow the level are said to run once
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeEvery": {rid: "level"}})
    assert "Run at each entry of “Into 33 Ω” in turn" in page and "into 33 ω" not in page
    assert "each round kept as a run of its own; steps that don’t follow the level run once" in page
    assert "A stage at every level." in page and "kept as couldn’t run, and the steps after it still run, in each round." in page
    assert "<option selected>Each entry in turn</option>" in page
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeEvery": {rid: ""}})
    assert "A stage at 0.1 V." in page and "kept as couldn’t run, and the steps after it still run." in page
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


# -- the second fix round (16 Nov 2026 decisions): rounds, the run card, the tiles' ends, the words -------------------------------
SERIES = {"name": "Every level", "session": {"dut": "device"}, "every": "level",
          "levels": {"level": {"label": "Measurement level", "default": "a", "side": "output", "choices": [
              {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2}]}},
          "steps": [{"name": "Reading at {level}", "meas": "thd", "base": "defaults",
                     "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto"}}}]}


def test_a_series_shows_every_round_by_a_pulldown_under_a_heading_that_sums_it_up(app):
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(SERIES)["id"]
    job = c.run_recipe(rid, wait=True, timeout=180, show=False)
    assert job["state"] == "done"
    rounds = [x for x in c.recipe_runs() if x.get("job") == job["id"]]
    assert len(rounds) == 2
    body = "var st = QA.S.server; st.view.page = 'recipes'; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st), title: QA.pages.titlebar() };"
    ans = run(tmp, c, ctl, body)
    card = ans["card"]
    assert 'data-ui-select="roundPick"' in card                                  # the rounds by a pulldown
    assert ">round 1 of 2 · at 0.1 V</option>" in card and ">round 2 of 2 · at 0.2 V</option>" in card
    assert f'<option value="{rounds[1]["id"]}" selected>' in card               # the last round on show by itself
    assert "2 rounds: 1 passed, 1 failed" in card                              # the heading sums up the series (0.1 V fails the limit)
    assert f'data-id="{rounds[1]["steps"][0]["runId"]}"' in card and f'data-id="{rounds[0]["steps"][0]["runId"]}"' not in card
    assert f'data-act="recipe-report" data-run="{rounds[1]["id"]}" data-series="{job["id"]}"' in card
    assert ans["line"] == "Every level · 2 rounds: 1 passed, 1 failed"
    assert "2 recipe runs kept here, the last at " in ans["title"] and "run 2 times" not in ans["title"]
    # the first round chosen: the table is that round's kept run
    card = run(tmp, c, ctl, "return QA.recipeRunCard(QA.S.server);", ui={"roundPick": rounds[0]["id"]})
    assert f'<option value="{rounds[0]["id"]}" selected>' in card
    assert f'data-id="{rounds[0]["steps"][0]["runId"]}"' in card and f'data-id="{rounds[1]["steps"][0]["runId"]}"' not in card
    # with no job in the state (a restart), the same series from the project's kept runs
    ans = run(tmp, c, ctl, "var st = QA.S.server; st.job = null; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };")
    assert ">round 1 of 2 · at 0.1 V</option>" in ans["card"] and "2 rounds: 1 passed, 1 failed · the last recipe run here" in ans["card"]
    assert ans["line"] == "Every level · 2 rounds: 1 passed, 1 failed"


def test_a_round_that_couldn_t_run_is_counted_and_said_in_the_pulldown(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    q = lambda i, state, passed, failed: {"id": f"q{i:04d}", "recipe": "x", "name": "Iteration check", "job": "j0009", "started": "2026-11-16T14:05:00",
                                          "finished": "2026-11-16T14:06:00", "state": state, "passed": passed, "failed": failed, "levels": {"level": ["0.1 V", "0.3 V", "1 V"][i]},
                                          "series": {"level": "level", "index": i, "of": 3}, "steps": [{"name": "A", "meas": "thd", "runId": None, "state": "done" if state == "done" else "failed", "pass": None}]}
    st["job"] = None
    st["recipeRuns"] = [q(0, "done", 1, 0), q(1, "failed", 0, 0), q(2, "done", 0, 1)]
    ans = window_js(tmp, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };", st, c.schema())
    assert "3 rounds: 1 passed, 1 failed, 1 couldn’t run through" in ans["card"]
    assert ">round 2 of 3 · at 0.3 V · couldn’t run through</option>" in ans["card"]
    assert ans["line"] == "Iteration check · 3 rounds: 1 passed, 1 failed, 1 couldn’t run through"


def test_from_twelve_recipe_runs_the_whole_list_is_asked_for_and_counted(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    one = lambda i: {"id": f"q{i:04d}", "recipe": "x", "name": "Quick", "job": f"j{i:04d}", "started": "2026-11-15T09:00:00", "finished": f"2026-11-15T09:{i:02d}:00",
                     "state": "done", "passed": 1, "failed": 0, "steps": []}
    st["recipeRuns"] = [one(i) for i in range(4, 16)]                         # the state's newest twelve
    st["view"]["page"] = "recipes"
    ans = window_js(tmp, """var asked = []; QA.get = function (p) { asked.push(p); return new Promise(function () {}); };
      var before = QA.pages.titlebar();
      QA.S.rrAll.list = """ + json.dumps([one(i) for i in range(1, 16)]) + """;              // the whole list, as GET /recipe-runs answers
      return { asked: asked, before: before, after: QA.pages.titlebar() };""", st, c.schema())
    assert ans["asked"] == ["/api/v1/recipe-runs"]
    assert "12 or more recipe runs kept here" in ans["before"]
    assert "15 recipe runs kept here, the last on " in ans["after"] and " at 09:15" in ans["after"]


def test_report_this_run_opens_the_report_builder_on_the_round_or_its_series(app):
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(SERIES)["id"]
    job = c.run_recipe(rid, wait=True, timeout=180, show=False)
    rounds = [x for x in c.recipe_runs() if x.get("job") == job["id"]]
    ans = run(tmp, c, ctl, """var sent = []; QA.post = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
      QA.actions['recipe-report']({ dataset: { run: '""" + rounds[1]["id"] + """', series: '""" + job["id"] + """' } });
      var rs = QA.S.ui.report, sheet = QA.pages.sheet();
      QA.actions['rs-make']();
      var series = sent.slice(-1)[0];
      QA.actions['report-open']();
      QA.S.ui.report.scope = 'recipeRun'; QA.S.ui.report.recipeRun = '""" + rounds[1]["id"] + """'; QA.actions['rs-make']();
      var one = sent.slice(-1)[0];
      QA.actions['report-open']();
      var again = QA.S.ui.report.scope;
      QA.S.ui.report.scope = 'pick';
      return { scope: rs.scope, sheet: sheet, series: series, one: one, again: again, pick: QA.pages.sheet() };""")
    assert ans["scope"] == "series"                                            # a series' card reports the series first
    assert f"This round, {rounds[1]['id']}" in ans["sheet"] and "Its whole series: 2 rounds" in ans["sheet"] and "(2)" in ans["sheet"]
    assert ans["series"][0] == "/api/v1/report" and ans["series"][1]["series"] == job["id"] and "scope" not in ans["series"][1]
    assert ans["one"][1]["recipeRun"] == rounds[1]["id"]
    assert ans["again"] == "shown"                                             # the title bar's Report… starts on the runs on show again
    assert "Every level, round 2 at 0.2 V, step 1" in ans["pick"]                # Runs I pick says which recipe step a run is


def test_the_progress_line_names_the_recipe_its_round_and_the_step(app):
    c, ctl, tmp = app
    ans = run(tmp, c, ctl, """
      var job = { kind: 'recipe', state: 'running', recipe: { name: 'Iteration check', levels: { level: '0.3 V' } },
                  series: { level: 'level', index: 1, of: 3, entries: ['0.1 V', '0.3 V', '1 V'] }, progress: { measurement: 'fr', index: 1, of: 2, k: 0, n: 1, message: 'Sweeping' } };
      var one = { kind: 'recipe', state: 'running', recipe: { name: 'Line stage' }, progress: { measurement: 'thd', index: 0, of: 9, k: 0, n: 1 } };
      var plain = { kind: 'run', state: 'running', progress: { measurement: 'noise', index: 0, of: 1 } };
      return [QA.progressHead(job), QA.progressHead(one), QA.progressHead(plain)];""")
    assert ans == ["Iteration check, round 2 of 3 at 0.3 V · step 2 of 2 · Frequency response", "Line stage · step 1 of 9 · Level & distortion", "Noise & hum"]


def test_the_window_s_iso_series_is_the_one_the_app_plays(app):
    from app import engine as E
    c, ctl, tmp = app
    spans = [(20, 20000), (10, 40000), (100, 10000), (1000, 2000), (31.5, 16000)]
    js = "return " + json.dumps(spans) + ".map(function (s) { return ['ISO', 'ISO3'].map(function (p) { return QA.stepPoints({ start: s[0], stop: s[1], pts: p, spacing: 'Log' }, 'tvf'); }); });"
    got = run(tmp, c, ctl, js)
    for (lo, hi), (iso, iso3) in zip(spans, got):
        assert iso == E.step_points({"start": lo, "stop": hi, "pts": "ISO", "spacing": "Log"}, "tvf")
        assert iso3 == E.step_points({"start": lo, "stop": hi, "pts": "ISO3", "spacing": "Log"}, "tvf")
    assert got[0][0][0] == 25 and got[0][0][-1] == 16000 and len(got[0][0]) == 15       # 25 Hz to 16 kHz, as the app plays it
    # the schema's series, when it hands one out, is the one used
    sch = dict(c.schema(), isoPoints={"ISO": [50, 1000], "ISO3": [1000]})
    assert window_js(tmp, "return QA.stepPoints({ start: 20, stop: 20000, pts: 'ISO', spacing: 'Log' }, 'tvf');", ctl.state(), sch) == [50, 1000]


def _zout_res(f, mag, ends=None, z20=None, z20k=None):
    ch = {"z20": z20, "z1k": 0.1, "z20k": z20k, "worst": 0.2, "worstAt": 16000, "rp": None, "cpPf": None, "change1k": -0.01, "df1k": 80.0, "dfMin": 50.0,
          "seriesR": 0.1, "seriesLuH": 1.0, "watts2": None}
    if ends:
        ch.update(zLo=mag[0], zHi=mag[-1])
    return {"side": "output", "loads": [8, 4], "nominal": 8, "channelsPlayed": "LR", "channels": {"L": dict(ch), "R": dict(ch)},
            "graph": {"f": f, "L": {"mag": mag}, "R": {"mag": mag}}, **({"ends": ends} if ends else {})}


def test_the_end_tiles_are_named_for_the_ends_measured_never_dashes(app):
    c, ctl, tmp = app
    bench(c, ctl)
    f = [25, 40, 63, 100, 1000, 10000, 16000]
    mag = [0.105, 0.104, 0.103, 0.1, 0.1, 0.15, 0.2]
    for res in (_zout_res(f, mag), _zout_res(f, mag, ends={"lo": 25, "hi": 16000})):
        t = run(tmp, c, ctl, "QA.S.results.zout = { results: " + json.dumps(res) + " }; return QA.tiles('zout');")
        assert "At 25 Hz / 16 kHz" in t and "At 20 Hz / 20 kHz" not in t
        assert ">105 / 200<" in t                                              # the ends' readings (mΩ), not dashes
    # a series that reaches 20 Hz and 20 kHz keeps those names and the app's own readings there
    t = run(tmp, c, ctl, "QA.S.results.zout = { results: " + json.dumps(_zout_res([20, 1000, 20000], [0.3, 0.1, 0.4], z20=0.3, z20k=0.4)) + " }; return QA.tiles('zout');")
    assert "At 20 Hz / 20 kHz" in t
    # crosstalk: the top end as measured, its reading or the bound it is under
    d = {"f": [25, 1000, 16000], "db": [-100.0, -95.0, None], "floor": [-130, -130, -128.0], "bound": [-125, -125, -123.0], "driven": [0, 0, 0],
         "at1k": {"hz": 1000, "db": -95.0, "floor": None}, "at10k": None, "at20k": None, "worst": {"hz": 1000, "db": -95.0, "bound": False}, "counted": 2,
         "boundMax": -123.0, "floorBest": -130}
    res = {"directions": {"LR": d, "RL": d}, "level": -10}
    t = run(tmp, c, ctl, "QA.S.results.xtalk = { results: " + json.dumps(res) + " }; return QA.tiles('xtalk');")
    assert "At 16 kHz" in t and "At 20 kHz" not in t and "&lt; -123" in t.replace("−", "-")


def test_imd_orders_under_the_noise_each_say_their_own_bound(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(imd={"fft": 32768})
    c.run("imd", wait=True)
    got = c.results("imd")
    res = got["results"]
    for ch in res["channels"].values():
        if ch:
            ch.update(d2=None, d3=None, orders={k: None for k in ("2", "3", "4", "5")}, orderBounds={"2": -121.0, "3": -124.0, "4": -125.0, "5": -126.0})
    t = run(tmp, c, ctl, "QA.S.results.imd = " + json.dumps(got) + "; return QA.tiles('imd');").replace("−", "-")
    assert "&lt; -121.0" in t and "&lt; -124.0" in t                   # d2 and d3, each under its own bound
    assert "&lt; -125 / &lt; -126" in t and "—/—" not in t.replace(" ", "")        # one < an order, each with its figure


def test_a_step_s_name_that_holds_its_load_isn_t_followed_by_it_again(app):
    c, ctl, tmp = app
    ans = run(tmp, c, ctl, "return [QA.namesLoad('1 kHz into 330 Ω at 1 mW', 330), QA.namesLoad('THD+N into 1 kΩ', 1000), QA.namesLoad('THD+N at 1 mW', 330), QA.namesLoad('Into 33 Ω', 330)];")
    assert ans == [True, True, False, False]


def _hex_lum(h):
    h = h.lstrip("#")
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(a, b):
    x, y = sorted((_hex_lum(a), _hex_lum(b)))
    return (y + 0.05) / (x + 0.05)


def test_white_on_the_filled_buttons_and_the_right_channel_s_text_read_at_4_5_to_1():
    import re
    css = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    dark = dict(re.findall(r"--([a-z0-9-]+):(#[0-9A-Fa-f]{6})", css.split("#app.light {")[0].split("#app {")[1]))
    light = dict(dark, **dict(re.findall(r"--([a-z0-9-]+):(#[0-9A-Fa-f]{6})", css.split("#app.light {")[1].split("}")[0])))
    for theme in (dark, light):
        assert _contrast("#FFFFFF", theme["accent-fill"]) >= 4.5 and _contrast("#FFFFFF", theme["danger-fill"]) >= 4.5
        assert _contrast(theme["trace-r-text"], theme["panel"]) >= 4.5 and _contrast(theme["trace-r-text"], theme["panel-2"]) >= 4.5
    assert light["trace-r-text"] != light["trace-r"]                            # the text darker than its trace in light
    for rule in (".run {", ".run.stop {", ".primary {", ".segs button.on {"):
        body = css.split(rule)[1].split("}")[0]
        assert "var(--accent)" not in body and "var(--danger)" not in body, rule
    assert "opacity: .75" in (JS / "graph.js").read_text(encoding="utf-8")       # the dimmed harmonic markers, still secondary


def test_a_table_wider_than_its_column_scrolls_with_a_cue(app):
    c, ctl, tmp = app
    ans = run(tmp, c, ctl, """
      var mk = function (sw, cw, left) { var props = {}, cls = {};
        return { scrollWidth: sw, clientWidth: cw, offsetWidth: cw + 8, scrollLeft: left,
          style: { setProperty: function (k, v) { props[k] = v; }, removeProperty: function (k) { delete props[k]; }, getPropertyValue: function (k) { return props[k] || ''; } },
          classList: { toggle: function (c, on) { if (on) cls[c] = 1; else delete cls[c]; } }, props: props, cls: cls }; };
      var wide = mk(640, 420, 0), end = mk(640, 420, 220), fits = mk(400, 420, 0);
      document.querySelectorAll = function (s) { return s === '.table-scroll' ? [wide, end, fits] : []; };
      QA.scrollCues();
      return [wide, end, fits].map(function (e) { return { cls: Object.keys(e.cls).sort(), rowmin: e.props['--rowmin'] || '' }; });""")
    assert ans[0] == {"cls": ["cue-r"], "rowmin": "640px"}                      # more to the right: the right edge fades
    assert ans[1] == {"cls": ["cue-l"], "rowmin": "640px"}                      # scrolled to its end: the left edge does
    assert ans[2] == {"cls": [], "rowmin": ""}


def test_the_question_before_quitting_is_put_with_quit_and_keep_running(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["quitAsk"] = {"n": 1, "question": "A measurement is running. Quit anyway? The outputs go silent and the run is kept as cancelled."}
    ans = window_js(tmp, """var sent = []; QA.post = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
      var sheet = QA.pages.sheet();
      QA.actions['quit-answer']({ dataset: { v: 'quit' } });
      QA.actions['quit-answer']({ dataset: { v: 'keep' } });
      return { sheet: sheet, sent: sent, after: QA.S.server.quitAsk, none: (QA.S.ui.sheet = null, QA.pages.sheet()) };""", st, c.schema())
    assert "<h2>A measurement is running. Quit anyway?</h2><p>The outputs go silent and the run is kept as cancelled.</p>" in ans["sheet"]
    assert 'data-act="quit-answer" data-v="quit">Quit</button>' in ans["sheet"]
    assert 'class="primary" data-act="quit-answer" data-v="keep">Keep running</button>' in ans["sheet"]       # Return keeps it running
    assert ans["sent"] == [["/api/v1/quit/answer", {"answer": "quit"}], ["/api/v1/quit/answer", {"answer": "keep"}]]
    assert ans["after"] is None and ans["none"] == ""                                  # Keep running: the question goes at once


def test_what_a_recipe_set_is_said_on_the_page_without_undo_and_there_is_no_undo_while_one_runs(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    said = "Set by the recipe “Line stage”, step 2"
    st["changes"]["thd"] = {"run": [{"group": "thd", "key": "outV", "label": "Output level", "recipe": said}], "applied": [{"group": "thd", "key": "win", "label": "Window"}]}
    st["history"] = {"undo": {"labels": ["Window"], "where": ["Level & distortion"], "n": 1}, "redo": None}
    ans = window_js(tmp, "return QA.pages.titlebar();", st, c.schema())
    amber = ans.split('class="note amber"')[1].split("</span>")[0]
    assert "Next run: Output level · set by the recipe “Line stage”, step 2" in amber and 'data-act="revert"' not in amber
    assert 'data-act="revert" data-kind="applied"' in ans                             # the person's own change keeps its Undo
    # the page's settings as the recipe left them, the same as the run on show: said in a plain note
    st["changes"]["thd"] = {"run": [], "applied": []}
    st["recipeSet"] = {"thd": {"text": said, "name": "Line stage", "step": 2, "keys": ["outV"]}}
    ans = window_js(tmp, "return QA.pages.titlebar();", st, c.schema())
    assert f'<span class="note plain" title="As the recipe’s step set them: ' in ans and f">{said}</span>" in ans
    # a recipe running: no Undo in the title bar, nor in the bar
    st["changes"]["thd"] = {"run": [{"group": "thd", "key": "fft", "label": "FFT size"}], "applied": []}
    st["job"] = {"id": "j0001", "kind": "recipe", "state": "running", "recipe": {"name": "Line stage", "steps": [], "run": "q0001"}, "progress": {"measurement": "thd", "index": 0, "of": 1, "k": 0, "n": 1}, "results": []}
    ans = window_js(tmp, "return { title: QA.pages.titlebar(), bar: QA.pages.bar() };", st, c.schema())
    assert 'data-act="revert"' not in ans["title"]
    undo = ans["bar"].split('data-act="settings-undo"')[1].split(">")[0]
    assert "disabled" in undo and "A recipe is running" in undo


def test_the_every_tick_is_read_from_the_project_and_kept_there_when_changed(app):
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(dict(SERIES, name="Ticked"))["id"]
    st = ctl.state()
    st["view"]["page"] = "recipes"
    st["recipeEvery"] = {rid: False}                                                  # unticked on its card before, in this project
    ans = window_js(tmp, """var sent = []; QA.put = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
      var r = QA.recipeOf('""" + rid + """'), was = QA.everyOf(r), page = QA.pages.recipes();
      QA.tickEvery('""" + rid + """', 'level');                                  // ticked on the card
      return { was: was, page: page, now: QA.everyOf(r), sent: sent };""", st, c.schema())
    assert ans["was"] == ""                                                           # the project's word: one run at the entry chosen
    card = ans["page"].split(f'data-recipe="{rid}"')[1].split('class="rc-buttons"')[0]
    assert f'data-recipe-every="{rid}" data-level="level" >' in card                   # unticked
    assert ans["now"] == "level"                                                       # shown at once, and kept in the project
    assert ans["sent"] == [[f"/api/v1/recipes/{rid}/levels", {"every": "level", "levels": {}}]]
    # without anything kept, the recipe's own word stands
    st["recipeEvery"] = {}
    assert window_js(tmp, "return QA.everyOf(QA.recipeOf('" + rid + "'));", st, c.schema()) == "level"


def test_an_entry_worked_out_from_the_project_shows_what_it_comes_to(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "recipes"
    st["recipeWorked"] = {"amp-solid": {"level": {"third": "3.33 W", "rated": "10 W"}}, "amp-valve": {"level": {"third": "needs the load"}}}
    page = window_js(tmp, "return QA.pages.recipes();", st, c.schema())
    solid = page.split('data-recipe="amp-solid"')[1].split('class="rc-buttons"')[0]
    valve = page.split('data-recipe="amp-valve"')[1].split('class="rc-buttons"')[0]
    third = [x for x in solid.split("<option") if 'value="third"' in x]
    assert third and "3.33 W)</option>" in third[0] and ") (" not in third[0]          # "(Project page: 3.33 W)": one bracket
    assert any('value="third"' in x and "needs the load)</option>" in x for x in valve.split("<option"))
    assert window_js(tmp, "return QA.entryLabel('x', 'level', { id: 'a', label: 'Half the power' }, { level: { a: '5 W' } });", st, c.schema()) == "Half the power (5 W)"
    assert window_js(tmp, "return QA.entryLabel('x', 'level', { id: 'a', label: '1 V' }, { level: { a: '1 V' } });", st, c.schema()) == "1 V"


def test_the_sbaf_card_leads_each_33_ohm_entry_with_its_rule_and_shows_both_units(app):
    """Scheme B (17 Nov 2026): the two pulldowns are Level into 330 Ω and Level into 33 Ω; the 330 Ω entry shows its
    voltage beside its power, the 33 Ω entries the rule first, then what they come to in both units, following the level
    kept for 330 Ω in the project; the steps' names say the load then the level, and the card doesn't repeat the load."""
    c, ctl, tmp = app
    bench(c, ctl)

    def card():
        st = ctl.state()
        st["view"]["page"] = "recipes"
        page = window_js(tmp, "return QA.pages.recipes();", st, c.schema())
        return page.split('data-recipe="headphone-sbaf"')[1].split('class="rc-buttons"')[0]

    def options(html, level):
        sel = html.split(f'data-level="{level}"')[1].split("</select>")[0]
        return [x.split(">", 1)[1].split("</option>")[0] for x in sel.split("<option")[1:]]

    html = card()
    assert ">Level into 330 Ω<" in html and ">Level into 33 Ω<" in html
    assert options(html, "level") == ["1 mW (0.574 V)", "Your own…"]
    assert options(html, "level33") == ["Same power as 330 Ω — 1 mW (0.182 V)", "Same voltage as 330 Ω — 0.574 V (10 mW)"]
    assert "<li>1\u00a0kHz into 33\u00a0Ω at 1\u00a0mW (same power as 330\u00a0Ω)</li>" in html      # a number kept with its unit
    assert "<li>Clipping (1\u00a0% THD+N) into 330\u00a0Ω</li>" in html
    assert "· 33 Ω" not in html and "· 330 Ω" not in html
    c.set_recipe_levels("headphone-sbaf", {"level": 5})
    assert options(card(), "level33") == ["Same power as 330 Ω — 5 mW (0.406 V)", "Same voltage as 330 Ω — 1.28 V (50 mW)"]
    # the creator shows the same words, from its own check of the recipe (at its defaults, as the card is again)
    c.set_recipe_levels("headphone-sbaf", {})
    raw = c.recipe("headphone-sbaf", raw=True)
    chk = c.check_recipe(raw)
    assert chk["worked"] == ctl.state()["recipeWorked"]["headphone-sbaf"] == {
        "level": {"1mw": "0.574 V"}, "level33": {"same-power": "1 mW (0.182 V)", "same-voltage": "0.574 V (10 mW)"}}
    view = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'a.json'); cr.check = " + json.dumps(chk)
               + "; cr.checkRev = cr.rev; cr.checkErr = null; return QA.creator.view();")
    for words in ("1 mW (0.574 V)", "Same power as 330 Ω — 1 mW (0.182 V)", "Same voltage as 330 Ω — 0.574 V (10 mW)"):
        assert f">{words}</option>" in view
    assert "a step’s name then reads “at 1 mW (same power as 330 Ω)”" in view
    assert "a step’s name then reads “at 0.574 V (same V as 330 Ω)”" in view


def test_a_round_s_steps_say_why_they_couldn_t_run_and_where_a_step_that_runs_once_ran(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["job"] = None
    base = {"recipe": "x", "name": "Line stage", "job": "j0004", "started": "2026-11-16T14:05:00", "finished": "2026-11-16T14:06:00", "state": "done"}
    r1 = dict(base, id="q0001", passed=1, failed=0, levels={"level": "1 V"}, series={"level": "level", "index": 0, "of": 2},
              steps=[{"name": "Noise", "meas": "noise", "runId": "r0001", "summary": "Noise −110 dBV", "state": "done", "pass": True},
                     {"name": "At 1 V", "meas": "thd", "runId": None, "state": "failed", "why": "1 V is above the project’s ceiling", "pass": None}])
    r2 = dict(base, id="q0002", passed=1, failed=0, levels={"level": "0.5 V"}, series={"level": "level", "index": 1, "of": 2},
              steps=[{"name": "Noise", "meas": "noise", "runId": None, "state": "once", "round": 0, "pass": None},
                     {"name": "At 0.5 V", "meas": "thd", "runId": "r0003", "summary": "THD+N −100 dB", "state": "cancelled", "pass": None}])
    st["recipeRuns"] = [r1, r2]
    one = window_js(tmp, "return QA.recipeRunCard(QA.S.server);", st, c.schema(), ui={"roundPick": "q0001"}).replace("\u00a0", " ")
    assert "1 V is above the project’s ceiling" in one and "1 of 2 steps run, 1 couldn’t run" in one
    assert ">round 1 of 2 · at 1 V · 1 step couldn’t run</option>" in one
    assert "2 rounds: 1 passed, 1 couldn’t run through" in one                     # a round with a step that couldn't run
    two = window_js(tmp, "return QA.recipeRunCard(QA.S.server);", st, c.schema(), ui={"roundPick": "q0002"}).replace("\u00a0", " ")
    assert "Doesn’t follow the level: runs once, in round 1" in two and ">Runs once<" in two
    assert "cut short by a cancel: no verdict" in two and ">Cancelled</span>" in two
    assert "1 of 1 steps run" in two                                                  # the step run in another round isn't counted here


# -- the Impedance page's Driver tiles (a loudspeaker driver's parameters, app/ts.py) --------------------------------------------
def test_the_driver_tiles_show_for_a_resonance_name_the_paired_run_and_stay_away_from_a_part_with_none(app):
    c, ctl, tmp = app
    c.new_project("Woofer")
    c.connect(demo=True)
    c.set(analyzer={"demoDevice": "Loudspeaker driver", "settle": 0.1})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.set(imp={"sd": 132})
    free = c.run("imp", wait=True)["runIds"][-1]
    c.set(imp={"mass": 10})
    c.run("imp", wait=True)
    res = c.results("imp")
    ts = res["results"]["ts"]
    tiles = run(tmp, c, ctl, "QA.S.results.imp = " + json.dumps(res) + "; return QA.tiles('imp');").replace(" ", " ")
    for label in ("Driver: fs", "Driver: Qts", "Driver: Re and Zmax", "Driver: Vas", "|Z| at 1 kHz"):
        assert ">" + label + "<" in tiles, label
    assert "Paired with " + free + ", free air: fs 42 Hz" in tiles and "With 10 g on the cone: the added-mass run" in tiles
    assert "With 10 g on the cone; the free-air run gives the driver’s own" in tiles                 # its Qts is with the mass on
    assert ">" + str(float(f"{ts['vas']:.3g}")).rstrip("0").rstrip(".") + "<" in tiles and ">litres<" in tiles and ">mm/N<" in tiles
    assert not re.search(r"\d[eE][+-]?\d", tiles)                                        # no exponent anywhere
    # none found where a driver was typed: said, with a dash; nothing typed and no resonance: no Driver tiles at all
    res["results"]["ts"] = {"found": False, "why": "No |Z| peak with the phase crossing zero beside it between 10.5 Hz and 21.9 kHz."}
    tiles = run(tmp, c, ctl, "QA.S.results.imp = " + json.dumps(res) + "; return QA.tiles('imp');")
    assert ">Driver<" in tiles and "no resonance in this range" in tiles and "No |Z| peak with the phase" in tiles
    res["results"]["ts"] = None
    tiles = run(tmp, c, ctl, "QA.S.results.imp = " + json.dumps(res) + "; return QA.tiles('imp');")
    assert "Driver" not in tiles and ">|Z| at 1 kHz<" in tiles
    # a 600-ohm headphone driver: its Re and Zmax with a prefix, as the Impedance tiles beside them, to 3 figures
    res["results"]["ts"] = dict(ts, re=600.4, zmax=2403.0, r0=4.0, massG=None, pairedWith=None)
    tiles = run(tmp, c, ctl, "QA.S.results.imp = " + json.dumps(res) + "; return QA.tiles('imp');")
    assert ">600<" in tiles and ">2.4<" in tiles and ">kΩ<" in tiles and ">2400<" not in tiles and ">2403<" not in tiles
    # the page's Driver panel: the added mass, the cone's area and the DC resistance
    panel = run(tmp, c, ctl, "QA.S.server.view.page = 'imp'; return QA.panels('imp');")
    assert all(f'data-set="imp.{k}"' in panel for k in ("mass", "sd", "re")) and "This is the added-mass run" in panel


def test_a_sweep_s_retaken_and_left_out_points_are_said_in_its_tiles_and_once_in_the_job_s_log(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(tvf={"settle": None, "pts": "3", "floor": "Off"})
    # the demo analyzer hands back the tone before at 2 kHz once, and nothing at 5 kHz twice
    ctl.qa.transport.spoil = [{"hz": 2000.0, "faults": ["stale"]}, {"hz": 5023.77, "faults": ["silent", "silent"]}]
    job = c.run("tvf", wait=True)
    got = c.results("tvf")
    res = got["results"]
    assert job["state"] == "done" and len(res["retaken"]) == 1 and [round(m["f"]) for m in res["missing"]] == [5024]
    lines = [e["text"] for e in c.log() if e["kind"] == "job" and "retaken" in e["text"]]
    assert lines == ["Stepped frequency sweep: 1 point retaken: 2 kHz · 1 point left out: 5.02 kHz"]
    t = run(tmp, c, ctl, "QA.S.results.tvf = " + json.dumps(got) + "; return QA.tiles('tvf');")
    assert "1 point retaken, 1 left out (left out: 5.02 kHz)" in t and "read once" not in t      # one was read twice
    # a page with no Steps tile shows a tile of its own, only when there is something to say
    d = {"f": [1000, 10000], "db": [-95.0, -90.0], "floor": [-130, -130], "bound": [-125, -125], "driven": [0, 0],
         "at1k": {"hz": 1000, "db": -95.0, "floor": None}, "at10k": {"hz": 10000, "db": -90.0, "floor": None}, "at20k": None,
         "worst": {"hz": 10000, "db": -90.0, "bound": False}, "counted": 2, "boundMax": None, "floorBest": -130}
    xt = {"directions": {"LR": d, "RL": d}, "level": -10, "retaken": [], "missing": [{"f": 5000.0, "dbv": -10.0, "why": "no tone", "driven": "L"}]}
    xt["retaken"], xt["retakenDriven"] = [2000.0, 2000.0], ["L", "R"]
    t = run(tmp, c, ctl, "QA.S.results.xtalk = { results: " + json.dumps(xt) + " }; return QA.tiles('xtalk');")
    # each figure named in its own row, never a pair under an L R badge (which reads as left / right); each point with its way
    assert "Retaken and left out" in t and "What is left out isn’t in the curve, nor graded" in t and " / 1<" not in t
    assert '>2</span><span class="tunit">retaken</span><span class="tsub num">2 kHz L→R, 2 kHz R→L<' in t
    assert '>1</span><span class="tunit">left out</span><span class="tsub num">5 kHz L→R<' in t
    xt["missing"], xt["retaken"], xt["retakenDriven"] = [], [], []
    t = run(tmp, c, ctl, "QA.S.results.xtalk = { results: " + json.dumps(xt) + " }; return QA.tiles('xtalk');")
    assert "Retaken and left out" not in t
    # a level sweep set at the output names a level left out by the output it aimed at, as the server's words do
    c.set(tvl={"settle": None, "floor": "Off", "drive": "Output volts", "fromV": 0.01, "toV": 1.0, "step": 6.0})
    ctl.qa.transport.spoil = [{"hz": 1000.0, "dbv": -28.0, "faults": ["silent", "silent"]}]
    job = c.run("tvl", wait=True)
    got = c.results("tvl")
    miss = got["results"]["missing"]
    out_v = 10 ** (miss[0]["target"] / 20)                                # the output it aimed at, not the generator's dBV
    said = f"{float(f'{out_v * 1000:.3g}'):g} mV"
    assert job["state"] == "done" and len(miss) == 1 and got["results"]["summary"].endswith(f"· 1 point left out ({said}), not graded")
    t = run(tmp, c, ctl, "QA.S.results.tvl = " + json.dumps(got) + "; return QA.tiles('tvl');")
    assert f"1 point left out (left out: {said})" in t
