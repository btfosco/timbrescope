"""The window's own code, run outside the window: its scripts loaded into JavaScriptCore (osascript, macOS) with a small
stand-in for the page, fed the state a demo server gives, and asked what it would draw or send. The self-test
(python -m app --smoke) clicks through the real window; these look at one piece of it at a time, quickly."""
import html
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import sweep_figures as SF  # noqa: E402

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots
if sys.platform != "darwin" or not shutil.which("osascript"):
    pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)", allow_module_level=True)

from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from dac import text as T  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "ui" / "js"
FILES = ("core.js", "panels.js", "tiles.js", "present.js", "graph.js", "pages.js", "help.js", "creator.js", "main.js")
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



# a test reads every reading a page holds: Level & distortion's and the Generator's all open (the tiles past the first
# eight; on a page drawn from its presentation, every reading)
EVERY_READING = {"tilesAll": {"thd": True, "gen": True}}


def window_js(tmp_path: Path, body: str, state: dict, schema: dict, ui: dict | None = None):
    """Run `body` (a function body that returns something JSON can carry) with the window's scripts loaded, the state
    and the schema as the server gave them, and `ui` merged into the window's own state; its answer, parsed."""
    src = PAGE + "\n".join((JS / f).read_text(encoding="utf-8") for f in FILES)
    src += ("\n;(function () { QA.S.server = " + json.dumps(state) + "; QA.S.help = " + json.dumps(HELP) + "; QA.S.schema = " + json.dumps(schema)
            + "; Object.assign(QA.S.ui, " + json.dumps(EVERY_READING if ui is None else ui) + "); QA.S.results = QA.S.results || {};"
            + " return JSON.stringify((function () {\n" + body + "\n})()); })()")
    f = tmp_path / "window.js"
    f.write_text(src, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return as_words(json.loads(p.stdout))


# A tile's title keeps its last word with its (i), and a figure with its unit, each in a span that only stops a line
# breaking inside it (class "nw", no other attribute): the tests read the window's markup with those spans taken off,
# as the words a person reads (changed on purpose when the titles took them)
_NW_INFO = re.compile(r'<span class="nw">([^<]*)(<button[^>]*class="info"[^>]*>(?:(?!</button>).)*</button>)</span>', re.S)
_NW = re.compile(r'<span class="nw">([^<]*)</span>')


def as_words(x):
    if isinstance(x, str):
        return _NW.sub(r"\1", _NW_INFO.sub(r"\1\2", x))
    if isinstance(x, list):
        return [as_words(v) for v in x]
    if isinstance(x, dict):
        return {k: as_words(v) for k, v in x.items()}
    return x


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


def with_plan(plays: dict, body: str) -> str:
    """`body` for the window with what the sequence's run would play answered (GET /hookup's `recipe`, as `plays`), as the
    window has it once it has asked; `r` is the sequence."""
    rid = json.dumps(plays["id"])
    return f"var r = QA.recipeOf({rid}); QA.S.ui.pendingRecipe = r.id; QA.S.ui.seqPlan = {{ mark: QA.sequenceMark(r), data: {json.dumps(plays)} }}; " + body


def recipe_plays(tmp_path, ctl, schema, rid, state=None, ui=None, **asked):
    """What the hookup sheet says a sequence will play (QA.recipePlays), from the app's own answer."""
    return window_js(tmp_path, with_plan(ctl.hookup_for(rid, **asked)["recipe"], "return QA.recipePlays(r);"), state or ctl.state(), schema, ui)


# -- the recipe creator --------------------------------------------------------------------------------------------------------
def test_a_level_set_in_the_creator_is_one_the_app_takes_and_saves(app):
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    body = run(tmp, c, ctl, "QA.creator.open({}); QA.creator.levelAdd(); var cr = QA.S.ui.creator; cr.draft.name = 'One level'; return QA.creator.body(cr);")
    assert "custom" not in body["levels"]["level"]                      # no Your own entry: the unit is left out, not ''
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


def test_the_creator_shows_what_a_step_plays_beside_its_level_whatever_the_page_has(app):
    """Final pass, the levels check: a step that sets its own level plays it alone, flat and from the analyzer (the
    page's Nested sweep levels, Generator EQ and an outside source don't come with it). Since 0.57.0 every step starts
    from the app's defaults, which are those values: nothing of the page is shown, and only what the step sets is marked."""
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    c.set(tvf={"nest": "0.2", "emph": "RIAA inv"})
    ans = run(tmp, c, ctl, """
      QA.creator.open({}); var cr = QA.S.ui.creator;
      cr.draft.steps = [{ meas: 'tvf', name: 'At the level', settings: { tvf: { drive: 'Output volts', outV: { level: 'V' } } } },
                        { meas: 'tvf', name: 'The default’s level', settings: { tvf: { pts: '3' } } },
                        { meas: 'tvf', name: 'Its own other level', settings: { tvf: { outV: 0.5, nest: '0.3' } } }];
      return [0, 1, 2].map(function (i) { var x = QA.creator.ctx(cr, i), S = x.S.tvf, t = x.mark('tvf', 'nest'), e = x.mark('tvf', 'emph');
        return [S.nest, S.emph, S.source, t && t.kind, e && e.kind]; });""")
    assert ans == [["", "None", "The analyzer", None, None], ["", "None", "The analyzer", None, None],
                   ["0.3", "None", "The analyzer", "default", None]]
    alone = c.schema()["alone"]
    assert alone == {"tvf": {"nest": "", "emph": "None", "source": "The analyzer"}, "tvl": {"nest": ""}, "fr": {"emph": "None"}}
    assert all(c.schema()["groups"][g][k]["default"] == v for g, kv in alone.items() for k, v in kv.items())      # the defaults


def test_the_creator_gives_a_noise_step_s_own_limit_the_unit_the_run_grades_it_in(app):
    """A noise step's own limit is a level in dBV unless the step sets Noise limit metric to SNR (a preset loaded into it
    does so by its values). On a page left grading the S/N, the creator showed such a limit in dB (the page's grade) while the run graded it as a
    level, so an S/N floor of 60 passed every device as noise at most +60 dBV. The creator now gives each step's limit the
    unit the run grades it in (as the app's own limit_unit and step_patch work it out)."""
    from app import recipes as RC
    c, ctl, tmp = app
    c.new_project("Creator", dut="none")
    ctl.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": -46.0}})
    ctl.save_preset("noise", "SNR", {"grade": "S/N against the reference"})
    steps = [{"name": "Own limit", "meas": "noise", "limit": 60},
             {"name": "Preset's S/N", "meas": "noise", "limit": 60, "preset": "SNR"},
             {"name": "Its own S/N", "meas": "noise", "limit": 60, "settings": {"noise": {"grade": "S/N against the reference"}}},
             {"name": "The project's", "meas": "noise"}]
    raw = {"name": "Noise limits", "session": {"dut": "none"}, "steps": steps}
    seen = dict(raw, steps=c.check_recipe(raw)["older"]["steps"])       # (the preset's values in its step, as the program gives them to the editor)
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(seen) + ", null, 'a.json'); QA.S.ui.creator = cr;"
              " return [0, 1, 2, 3].map(function (i) { cr.open = i; var v = QA.creator.view(), u = /id=\"crLimit-u\"[^>]*>([^<]*)</.exec(v);"
              " var x = QA.creator.ctx(cr, i), t = x.mark('noise', 'grade'); return [u && u[1], x.S.noise.grade, t && t.kind]; });")
    assert ans == [["dBV", "Level", None], ["dB", "S/N against the reference", "default"],
                   ["dB", "S/N against the reference", "default"], [None, "Level", None]]        # (the last has no limit of its own: a note, no field)
    assert [RC.limit_unit("noise", s.get("settings") or {}) for s in RC.with_preset_values(RC.check(raw), ctl.store.presets())["steps"][:3]] == ["dBV", "dB", "dB"]
    # and the run grades each as the creator says
    rid = c.save_recipe(dict(raw, steps=steps[:3]))["id"]
    ctl.connect()
    info = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(info["checks"]), by="the creator test")
    job = c.run_recipe(rid, wait=True, timeout=120, show=False)
    assert job["state"] == "done"
    assert [r["verdict"]["atLeast"] for r in job["results"]] == [False, True, True]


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
    c.set(limits={"on": True})                       # the project's limits shown: its steps are graded against them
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
    # the step that ran opens its run with its own analysis settings, not a later round's (the limits stay the project's)
    assert f'data-act="step-open" data-id="{kept["steps"][0]["runId"]}" title="Show this step’s run as it was measured, with the grade it was given"' in card
    # a state, never a verdict (17 Nov, R5): done with a step that couldn't run reads "done, 1 of 2 ran", in amber, never a
    # plain green done; the step that couldn't run is amber too, not a Fail's red
    assert job["state"] == "done"
    # (0.52.0: the counts in the line over the table, each step by its status, a word and a colour)
    # (the fix round: the mark carries no count the table could contradict; amber says not every ticked step ran through)
    assert 'var(--warn)">Done</span>' in card and 'var(--ok)">Done<' not in card and "2 steps: 1 passed, 1 couldn’t run" in card
    assert 'class="status-tag st st-warn" title="It could not be measured: the result column says why.">Couldn’t run</span>' in card and 'st-danger" title="It could not be measured' not in card
    assert ans["line"] == "Two steps · done · 2 steps: 1 passed, 1 couldn’t run"     # not "1 passed, 0 failed" alone
    # with no recipe job in the state (another project's, a restart), the project's last kept run, drawn the same way
    ans2 = run(tmp, c, ctl, "var st = QA.S.server; st.job = null; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };")
    assert "Couldn’t run" in ans2["card"] and "the last sequence run here" in ans2["card"] and ans2["line"] == ans["line"]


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


def test_a_step_s_name_clicked_opens_its_run_and_asks_for_none_of_its_settings_also_while_the_relock_is_measured(app):
    # A step's run opens as it was measured, with the page's settings left as they are, and none of the run's can be put on it. So the window asks nothing that a held analyzer would refuse, and says nothing. (Up to
    # 0.65.0 it put the run's analysis settings on the page first.)
    import threading
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(dict(TWO, steps=TWO["steps"][:1]))["id"]
    c.run_recipe(rid, wait=True, timeout=120, show=False)
    step_run = c.recipe_runs()[-1]["steps"][0]["runId"]
    st = ctl.state()
    ctl._relocking = threading.Event()                 # the demo has no clock to relock: held as measure_relock holds it
    try:
        with pytest.raises(Exception) as refused:
            c.request("POST", f"/api/v1/runs/{step_run}/open", {"settings": "run"})
        assert "busy" in str(refused.value) and "sample-rate settling time" in str(refused.value)
        out = tmp / "step-open.json"
        body = ("var sent = []; QA.post = function (p, b) { sent.push({ path: p, body: b }); return Promise.resolve({}); };"
                + " QA.actions['step-open']({ dataset: { id: " + json.dumps(step_run) + " } }).then(function () { ObjC.import('Foundation');"
                + " $.NSString.alloc.initWithUTF8String(JSON.stringify({ sent: sent, toasts: QA.toastLog })).writeToFileAtomicallyEncodingError("
                + json.dumps(str(out)) + ", true, 4, null); }); return null;")
        window_js(tmp, body, st, c.schema())
        ans = json.loads(out.read_text(encoding="utf-8"))
        assert ans == {"sent": [{"path": f"/api/v1/runs/{step_run}/open", "body": {"wait": False}}], "toasts": []}
        before = c.settings()
        c.request("POST", f"/api/v1/runs/{step_run}/open", ans["sent"][-1]["body"])     # what the window sent, the app takes
        assert ctl.current["thd"] == step_run and c.settings() == before
    finally:
        ctl._relocking = None


def test_a_step_run_older_than_the_state_s_list_still_opens_and_a_unit_stays_with_its_number(app):
    c, ctl, tmp = app
    bench(c, ctl)
    one = dict(TWO, steps=[dict(TWO["steps"][0], name="A reading at 1 kHz and 1 W")])
    rid = c.save_recipe(one)["id"]
    c.run_recipe(rid, wait=True, timeout=120, show=False)
    step_run = c.recipe_runs()[-1]["steps"][0]["runId"]
    # the state lists only the project's newest 60 runs: a step's run older than those is in the project still, and opens
    card = run(tmp, c, ctl, "var st = QA.S.server; st.runs = []; st.trash = []; return QA.recipeRunCard(st);")
    assert f'data-act="step-open" data-id="{step_run}"' in card and "in the trash" not in card
    assert "at 1\u00a0kHz and 1\u00a0W" in card                         # the name wraps between words, never between 1 and W
    assert QA_UNITS_KEPT == run(tmp, c, ctl, "return " + json.dumps([x.replace("\u00a0", " ") for x in QA_UNITS_KEPT]) + ".map(QA.unitsWhole);")


def test_the_recipe_card_says_a_marginal_pass_a_step_s_warnings_and_a_fail_at_any_of_its_levels(app):
    """A step that passed inside its margin reads Marginal (amber), not Pass, and the counts say it apart; the warnings its
    run carries are a tag beside its result, their words in its title; a step with a run at each of several levels (a
    nested sweep) reads Fail when any of them failed, its result naming each level's, on the live card as on the kept."""
    c, ctl, tmp = app
    bench(c, ctl)
    ctl.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.1, "max": 0.1, "margin": 0.5}])     # a loopback's 0 dB, inside the margin
    rid = c.save_recipe(dict(TWO, steps=[dict(TWO["steps"][0], limit=-60)]))["id"]
    c.run_recipe(rid, wait=True, timeout=120, show=False)
    assert c.recipe_runs()[-1]["steps"][0]["marginal"] is True
    ans = run(tmp, c, ctl, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };")
    # (0.52.0: the status Passed, said marginal, in amber; the line over the table counts it among the passed, said apart)
    assert 'st-warn" title="It passed, inside its margin">Passed, marginal</span>' in ans["card"] and "✓ Pass" not in ans["card"]
    assert "1 step: 1 passed (1 marginal)" in ans["card"] and ans["line"].endswith("· 0 passed, 1 marginal, 0 failed")
    card = run(tmp, c, ctl, "var st = QA.S.server, k = st.recipeRuns[st.recipeRuns.length - 1]; k.steps[0].checks = [{ level: 'warn', text: 'A warning of its run.' }];"
                            " return QA.recipeRunCard(st);")
    assert 'var(--warn)" title="A warning of its run.">1 warning</span>' in card
    live = run(tmp, c, ctl, """var st = QA.S.server, j = st.job, r = j.results[0];
      st.recipeRuns = [];                                              // drawn from the job's own rows, as while it runs
      j.results = [Object.assign({}, r, { summary: '+0 dBV: worst THD+N -30.9 dB', verdict: Object.assign({}, r.verdict, { pass: false, marginal: false }),
                                          checks: [{ level: 'bad', text: 'The input clipped.' }] }),
                   Object.assign({}, r, { summary: '-20 dBV: worst THD+N -74.9 dB' })];
      return QA.recipeRunCard(st);""")
    # (0.52.0: Failed, and the headline only: the first level's figures; every level's on the step's page)
    assert ">Failed</span>" in live and "marginal<" not in live and "+0 dBV: worst THD+N -30.9 dB" in live.replace("\u00a0", " ")
    assert "-20 dBV: worst THD+N -74.9 dB" not in live.replace("\u00a0", " ")
    assert 'var(--danger)" title="The input clipped.">1 warning</span>' in live


def test_with_limits_off_the_recipe_card_neither_shows_nor_counts_a_step_graded_against_the_project_s_limit(app):
    """Audit consistency-01-b6-2: limits off as the run starts, a step taking the project's limit isn't graded (recipes2-8:
    no verdict): the card, kept or live, reads Limits off for it (not No limit: the project has one, and the step's page
    grades its run against it once limits are on) and counts it neither way."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": False, "thd": -150.0})
    rid = c.save_recipe(dict(TWO, steps=[dict(TWO["steps"][0], limit=None)]))["id"]
    job = c.run_recipe(rid, wait=True, timeout=120, show=False)
    assert job["results"][0]["verdict"] is None
    kept = c.recipe_runs()[-1]
    assert kept["steps"][0]["pass"] is None and (kept["passed"], kept["failed"]) == (0, 0)
    ans = run(tmp, c, ctl, "var st = QA.S.server; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };")
    # (0.52.0: Measured, with no verdict, its result saying why)
    assert ">Failed<" not in ans["card"] and ">Measured</span>" in ans["card"] and "No verdict: limits were off." in ans["card"] and "No verdict: no limit." not in ans["card"]
    assert " failed" not in ans["card"] and " failed" not in ans["line"]
    live = run(tmp, c, ctl, "var st = QA.S.server; st.recipeRuns = []; return QA.recipeRunCard(st);")
    assert ">Failed<" not in live and "No verdict: limits were off." in live and "No verdict: no limit." not in live and " failed" not in live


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
    # one go of the series is a round (16 Nov decisions); the step running named, with its status (0.52.0)
    assert ans["line"] == "Every level · round 1 of 2 · step 1 of 1, Reading at 0.1 V: Waiting for you"
    assert "round 1 of 2 · at 0.1 V · step 1 of 1" in ans["card"] and "Waiting for you" in ans["card"]
    assert ans["due"] is True                                           # the banner with Done: continue is brought into view
    # the card of the recipe, ticked to run at every level: the level's label quoted whatever its shape (Ω kept), About and
    # the ceiling line follow; the steps that don't follow the level are said to run once
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeEvery": {rid: "level"}})
    assert "Run at all 2 levels in “Into 33 Ω”" in page and "into 33 ω" not in page               # a person reads level on the card (R4)
    assert "2 rounds, each saved as a run of its own; steps that don’t follow the level run once" in page
    assert "A stage at every level." in page and "A level up to 0.1 dB over the Generator level limit (0 dBV) plays at that limit; further over, the step is saved as couldn’t run and the rest still run, in each round." in page
    assert "<option selected>every level in turn</option>" in page and ">Run all 2 levels</button>" in page
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeEvery": {rid: ""}})
    assert "A stage at 0.1 V." in page and "A level up to 0.1 dB over the Generator level limit (0 dBV) plays at that limit; further over, the step is saved as couldn’t run and the rest still run." in page
    c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})


def test_the_hookup_sheet_before_a_recipe_says_what_the_recipe_does(app):
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A valve line stage with a long name that would not fit the box", load=10000)
    sheet = run(tmp, c, ctl, with_plan(ctl.hookup_for("line-solid")["recipe"], "QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: QA.S.server.hookup.checks.map(function () { return false; }), why: false, key: QA.S.server.hookup.key }; return QA.pages.sheet();"))
    assert "The analyzer will play" not in sheet                         # not the page's tone
    assert "“Line stage, solid-state” runs 9 steps" in sheet
    assert "a quiet test tone measures the gain first" in sheet
    assert "Step 1 plays nothing: it listens. The first tone plays in step 2." in sheet
    assert "The run stops at step 9 for a second load of 100 kΩ (ten times the first, 10 kΩ)." in sheet   # Output impedance's swap
    assert sheet.count("never above") == 1                              # the ceiling once, in the lead
    assert 'data-act="hookup-wiring"' in sheet and "Change the wiring" in sheet
    assert "would not fit the box" in sheet and "…" not in sheet.split("hk-across")[1].split("</svg>")[0]   # the name wraps, whole
    # the loads a recipe stops for, worked out against the project's load; with none named, said against it
    c.set(session={"load": 8})
    plays = [recipe_plays(tmp, ctl, c.schema(), rid) for rid in ("amp-valve", "amp-solid", "headphone-sbaf")]
    # (0.52.0: a step later, after the rest before the power bandwidth)
    assert "The run stops at step 13 for a second load of 16 Ω (twice the first, 8 Ω)." in plays[0]
    assert "The run stops at step 12 for a second load of 4 Ω (half the first, 8 Ω)." in plays[1]
    assert "The run stops before step 1 for a load of 330 Ω and before step 9 for a load of 33 Ω." in plays[2]
    c.set(session={"load": 0})                                          # (the run is refused: so says the sheet, in its words)
    asked = ctl.hookup_for("amp-valve")["recipe"]
    assert asked["steps"] == [] and asked["blocked"]["code"] == "level_unmet" and asked["blocked"]["words"].startswith("Step 2, ")
    assert recipe_plays(tmp, ctl, c.schema(), "amp-valve") == ""
    # the wiring a step sets, where its hookup is another than the one before it (the attenuator alone, then the left
    # channel; a step that sets what is already so stops for nothing)
    wired = {"name": "Wiring by step", "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "settings": {"path": {"chan": "Both"}}}, {"meas": "thd", "settings": {"path": {"pad": 20.0}}},
        {"meas": "thd", "settings": {"path": {"chan": "Left"}}}, {"meas": "thd", "settings": {"path": {"genUnit": "dBrG"}}}]}
    rid = c.save_recipe(wired)["id"]
    plays = recipe_plays(tmp, ctl, c.schema(), rid)
    assert "The run stops before steps 2 and 3 for you to change the wiring." in plays, plays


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


def test_with_limits_off_no_tile_shows_a_verdict_and_with_them_on_it_does(app):
    """Audit consistency2-1: limits start off. A fresh project's Level & distortion and Noise & hum on the demo line stage
    (worse than the analyzer-class default limits): no tile carries a PASS or FAIL chip, none is drawn failed, no value
    is red. With limits on, the THD+N tile has its FAIL chip."""
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A line stage")
    c.set(analyzer={"settle": 0.1, "demoDevice": "Line stage"}, thd={"fft": 8192, "xtalk": "Off"}, noise={"fft": 8192})
    c.connect(demo=True)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    assert c.settings()["limits"]["on"] is False
    c.run("thd", wait=True)
    c.run("noise", wait=True)
    thd, noise = c.results("thd"), c.results("noise")
    assert thd["verdict"]["pass"] is False and thd["verdict"]["limitsOn"] is False      # graded all the same, and kept out
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; QA.S.results.noise = " + json.dumps(noise)
              + "; return { thd: QA.tiles('thd'), noise: QA.tiles('noise') };")
    for m in ("thd", "noise"):
        assert 'class="fv ' not in ans[m] and "tile fail" not in ans[m] and "tval num fail" not in ans[m], m
    c.set(limits={"on": True, "thd": -100.0})
    c.run("thd", wait=True)
    thd = c.results("thd")
    assert thd["verdict"]["limitsOn"] is True
    t = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; return QA.tiles('thd');")
    assert re.search(r'<span class="fv fail" title="Limit: THD\+N -100">FAIL</span>', t) and "tile fail" in t


def test_a_trend_whose_thd_stayed_below_the_noise_says_so_not_that_it_only_listened(app):
    """Readings over time with a tone playing, every THD reading below the noise (a quiet device, a loopback): the THD
    view has nothing to draw and says it needs a harmonic above the noise, not that the run only listened; a run that
    only listened still says that."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(trend={"duration": 2, "fft": 8192, "show": "THD"})
    c.run("trend", wait=True)
    res = c.results("trend")
    g = res["results"]["graph"]
    for ch in ("L", "R"):
        g[ch]["thd"] = [None] * len(g["t"])

    def empty(r):
        return run(tmp, c, ctl, "QA.S.results.trend = " + json.dumps(r) + "; QA.S.server.view.page = 'trend';"
                   " document.getElementById('plot').clientWidth = 0; QA.graph.render('trend');"
                   " return [QA.graph.model(), document.getElementById('plotEmpty').innerHTML];")
    model, said = empty(res)
    assert model is None and "THD needs a harmonic above the noise" in said and "only listened" not in said
    res["results"]["signal"] = "Listen"
    model, said = empty(res)
    assert model is None and "THD and THD+N need a tone playing: this run only listened." in said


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
    assert ans["line"].endswith("· being read…") and "Not run yet" not in ans["line"]
    assert "not run" not in ans["tiles"] and "being read…" in ans["tiles"]
    ans = run(tmp, c, ctl, "QA.S.server.view.page = 'wave'; QA.S.results = {}; return { line: QA.pages.runLine('wave'), tiles: QA.tiles('wave') };")
    # (changed on purpose: Square & triangle is drawn from its run's presentation since 0.16.0, so with no run at all its
    # page has no card that could say "not run"; the run line says it, and nothing says it is analysing)
    assert ans["line"].startswith("Not run yet") and "analysing" not in ans["tiles"]                    # no run at all: as before
    # the app couldn't give the run's results: said so, not "analysing" for as long as that lasts
    ans = run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results = {}; QA.S.resultsFailed = { thd: QA.S.server.current.thd };"
              " return { line: QA.pages.runLine('thd'), tiles: QA.tiles('thd'), fetching: QA.fetching('thd') };")
    assert ans["line"].endswith("· couldn’t be read") and ans["fetching"] is False
    assert "couldn’t be read" in ans["tiles"] and "being read…" not in ans["tiles"] and "not run" not in ans["tiles"]


def test_a_page_that_only_listens_says_in_the_next_run_s_path_what_it_listens_for_and_names_no_output(app):
    """The next run's path (the settings column's first box) on a page whose outputs stay silent (the state's dac.silent)
    says what the next run listens for, as the hookup sheet does, not only that nothing plays; and it names no OUT
    terminal."""
    c, ctl, tmp = app
    c.set(tvf={"source": "Outside source", "listen": 60}, pop={"duration": 3}, trend={"signal": "Listen"})
    body = ("var out = {}; ['tvf', 'pop', 'trend', 'noise'].forEach(function (m) { QA.S.server.view.page = m; out[m] = QA.pages.nextRun(m); });"
            " return out;")
    # (its rows: what plays, and what it listens for on a row of its own under it, begun with a capital)
    ans = {k: [html.unescape(re.sub(r"<[^>]+>", "", x)) for x in re.findall(r"<li[^>]*>(.*?)</li>", v)] for k, v in run(tmp, c, ctl, body).items()}
    assert ans["tvf"][:2] == ["Nothing played", "It listens for up to 60.0 s to the tones an outside source plays, and records each as a step"], ans["tvf"]
    assert ans["pop"][:2] == ["Nothing played", "It listens for 3 s while you switch the device"], ans["pop"]
    assert ans["trend"][0] == "Nothing played" and ans["trend"][1].startswith("It listens for"), ans["trend"]
    assert ans["noise"][0] == "Nothing played" and not any("listens" in x for x in ans["noise"])      # noise listens to nothing in particular
    assert not any("OUT L" in " ".join(v) or "OUT R" in " ".join(v) for v in ans.values()), ans


def test_a_repeat_pass_on_show_says_it_is_not_kept_yet_and_what_the_project_page_has_connected(app):
    c, ctl, tmp = app
    c.new_project("Repeat", dut="device", device="A device")
    c.connect(demo=True)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("fr", wait=True)
    res = c.results("fr")
    st = ctl.state()
    res["runId"] = None                                        # a pass on show, not a run yet
    st["current"]["fr"] = None
    st["job"] = {"id": "j9", "kind": "repeat", "state": "running", "measurements": ["fr"], "cycle": 2, "runIds": []}
    line = window_js(tmp, "QA.S.results.fr = " + json.dumps(res) + "; QA.S.server.view.page = 'fr'; return QA.pages.runLine('fr');", st, c.schema())
    assert line.startswith("Repeat · pass 2, not saved yet · A device · ") and "log sweep at" in line
    assert "null" not in line and "loopback check" not in line and "Run " not in line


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
      QA.S.typed = field;                     // (typed into since the keyboard came to it: a field with nothing typed is drawn again)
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


def _shown(html):
    """A panel's HTML with a long hint's fold (its first sentence, More, the rest) read as one run of words."""
    return re.sub(r"<summary>More</summary><span class=\"fold-rest\">", "", re.sub(r"\s*<details class=\"fold inline\"[^>]*>", " ", html)).replace("</span></details>", "")


def test_a_watts_rating_into_the_load_named_with_it_says_so_beside_a_step_s_load(app):
    """Final pass, F4: while a recipe's step has left another load on the Project page, the rating stays into the load
    named with it, and editing it keeps that; the hint under the rating says which, and that naming a load moves it."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8, "rated": 6, "ratedUnit": "W"})
    ctl.patch_settings({"session": {"load": 4.0, "ratedLoad": 8.0}})                     # as a recipe's step leaves it
    c.set(session={"rated": 7})                                                           # the rating edited: still into the 8 Ω
    se = _shown(run(tmp, c, ctl, "return QA.panels('session');"))
    # the review's S1: a button names the 4 Ω above as the rating's, as with none named
    assert "Into the 8 Ω named with it: the 4 Ω above was connected by a sequence’s step. Naming a load puts the rating into it; Rated into 4 Ω names that one." in se.replace("\u00a0", " ") and 'data-act="rated-into"' in se
    assert ">Rated into 4 Ω<" in se
    c.set(session={"load": 16})                                                           # a load named: the rating is into it
    se = run(tmp, c, ctl, "return QA.panels('session');")
    assert "entered above" not in se and "by a sequence’s step" not in se and 'data-act="rated-into"' not in se


def test_while_a_recipe_runs_the_project_page_shows_the_rating_and_the_load_held(app):
    """Final pass, L4: while a recipe runs, the Project page's what's connected, load on its output (and Saved loads,
    which sets it), rated output, its unit and Rated into are shown but can't be changed (the app refuses them, 409
    busy), the reason said once above them; the other details stay open. Once the run ends they can be changed again."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8, "rated": 6, "ratedUnit": "W"})
    ctl.patch_settings({"session": {"load": 4.0, "ratedLoad": 8.0}})                     # as a recipe's step leaves it: Rated into shown
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    rid = c.save_recipe({"name": "Waits", "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "name": "1 V", "ask": "Ready? Then Continue.", "settings": {"thd": {"drive": "Output volts", "outV": 1.0, "fft": 8192, "range": "Auto"}}}]})["id"]
    job = c.run_recipe(rid, wait=True, timeout=120, show=False)
    assert job["state"] == "waiting"
    se = run(tmp, c, ctl, "return QA.panels('session');")
    assert ("While the sequence Waits runs, the DUT name, what’s connected, the load on its output and the rated output can’t be changed, "
            "because the run was checked against them.") in se
    # each held field says why where it is (its tooltip), and shows its value without a box to type in (class held)
    tip = 'title="Can’t be changed while the sequence Waits runs, because the run was checked against it."'
    for key in ("session.device", "session.load", "session.rated"):                      # (the name too since 0.66.0: the hookup names it)
        assert re.search(r'<input disabled aria-disabled="true" ' + tip + ' data-set="' + key + '"', se), key
    assert se.count('<div ' + tip + ' class="field held ') == 3 and se.count('<div ' + tip + ' class="segs held ') == 2
    for key in ("session.dut", "session.ratedUnit"):
        assert len(re.findall(r'<button type="button" disabled aria-disabled="true" ' + tip + ' data-set="' + key + '"', se)) == 3, key
    assert ('data-act="rated-into" disabled aria-disabled="true" ' + tip) in se                                     # Saved loads too
    assert ('<select disabled aria-disabled="true" class="held" ' + tip + ' data-part="loads"') in se
    # the rating says that it is held and which load it is into, and no longer offers Rated into beside a button that can't be pressed
    assert "⚠ Held while the sequence runs: stop it to change it." in se and "Into the 8 Ω named with it: the 4 Ω above" in se.replace("\u00a0", " ") and "names that one" not in se
    assert re.search(r'<input data-set="session.model"', se)
    c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
    ctl.wait_job(job["id"], 60)
    se = run(tmp, c, ctl, "return QA.panels('session');")
    assert "because the run was checked against" not in se and ' disabled aria-disabled="true" ' not in se and "held" not in se
    assert '<select data-part="loads"' in se and ">Rated into 4 Ω</button>" in se


def test_a_watts_rating_into_no_load_says_so_beside_a_step_s_load_and_offers_to_name_it(app):
    """Second pass of R1 (17 Nov 2026): with no load named, a recipe's step that connects one leaves it on the Project
    page while the rating stays into none (ratedLoad -1). The rating's hint said "Taken as at 1 % THD+N: … state their
    results against it" though nothing could be; it says the step's load doesn't stand in for the rating's, and a
    button names it as the rating's (the same load sent again, which the app takes as naming it)."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 0, "rated": 6, "ratedUnit": "W"})
    ctl.patch_settings({"session": {"load": 4.0, "ratedLoad": -1.0}})                   # as a recipe's step leaves it
    se = run(tmp, c, ctl, "return QA.panels('session');")
    assert ("⚠ Watts need the load they’re into, and the 4 Ω above was connected by a sequence’s step, which doesn’t stand in for it: name "
            "the load the rating is into, or give the rating in volts.") in se.replace("\u00a0", " ")
    assert 'data-act="rated-into"' in se and ">Rated into 4 Ω</button>" in se
    c.set(session={"load": 4})                                                            # what the button sends
    assert ctl.settings["session"]["ratedLoad"] == 0.0
    se = run(tmp, c, ctl, "return QA.panels('session');")
    assert "Watts need the load" not in se and 'data-act="rated-into"' not in se
    c.set(session={"load": 0})                                                            # none named, nothing connected: as before
    se = run(tmp, c, ctl, "return QA.panels('session');")
    assert "⚠ Watts need the load above: name it, or give the rating in volts." in se and 'data-act="rated-into"' not in se


def test_a_live_page_s_tiles_never_shrink_between_updates(app):
    """Live Noise & hum with hum near what can be told: the notes of one tile ran to one line more or less at each
    update, its row of tiles with them, and the graph under the tiles went up and down several times a second. A tile
    keeps the tallest it has been since live began at this width with these tiles on show."""
    c, ctl, tmp = app
    ans = run(tmp, c, ctl, """
      const a = QA.tilesHeld(null, 'noise|2560|8', { hum: 194, noise: 194 });
      const b = QA.tilesHeld(a, 'noise|2560|8', { hum: 216, noise: 216 });
      const d = QA.tilesHeld(b, 'noise|2560|8', { hum: 201, noise: 201, extra: 90 });
      const e = QA.tilesHeld(d, 'noise|1280|8', { hum: 180 });
      return { a: a.h, b: b.h, d: d.h, e: e.h, kept: a.h.hum };""")
    assert ans["a"] == {"hum": 194, "noise": 194} and ans["kept"] == 194           # what was held is not written over
    assert ans["b"] == {"hum": 216, "noise": 216}                                  # taller: it grows
    assert ans["d"] == {"hum": 216, "noise": 216, "extra": 90}                     # shorter again: it stays
    assert ans["e"] == {"hum": 180}                                                # another width or set of tiles: afresh
    main = (ROOT / "app" / "ui" / "js" / "main.js").read_text()
    assert main.index("QA.setHTML($('tiles')") < main.index("QA.tilesHold($('tiles'), page)") < main.index("QA.graph.render(page)")


def test_live_s_view_held_after_a_stop_keeps_its_tiles_and_says_it_is_stopped_and_not_kept(app):
    """Freeze on stop: once live stops, the page keeps the tiles the last update drew (not the run kept before), the run
    line says it is the live view as it was when stopped, at what time and why if the app stopped it, and that it is not
    kept; Keep is offered, nothing says it plays. The window lets the view go when the state no longer holds it, and a
    held view of another session is never taken for this one."""
    import time as _t
    c, ctl, tmp = app
    c.new_project("Frozen")
    c.connect(demo=True)
    c.set(noise={"fft": 8192})
    c.run("noise", wait=True)                                                    # a run kept before: not what is shown
    ctl.live_start("noise")
    end = _t.monotonic() + 20
    while (ctl.live_latest(0) or {"live": {"seq": 0}})["live"]["seq"] < 2 and _t.monotonic() < end:
        _t.sleep(0.02)
    ctl.live_stop()
    held = ctl.live_latest(0)
    st = ctl.state()
    fz = st["liveFrozen"]
    assert st["live"] is None and fz["measurement"] == "noise"
    body = ("var fz = QA.S.server.liveFrozen, L = " + json.dumps(held) + "; QA.S.server.view.page = 'noise';"
            # as the window held it while live: the last update, not yet said stopped
            " QA.S.live = { measurement: 'noise', id: fz.id, results: L, verdict: L.verdict, seq: fz.seq, live: L.live, stopped: null }; QA.S.liveSeq = fz.seq;"
            " var fetch = QA.liveSync(QA.S.server), kept = !!QA.S.live, stopped = QA.S.live && QA.S.live.stopped;"
            " var out = { fetch: fetch, kept: kept, stopped: stopped, tiles: QA.tiles('noise'), line: QA.pages.runLine('noise'), bar: QA.pages.bar(), nav: QA.pages.nav() };"
            " var other = JSON.parse(JSON.stringify(QA.S.server)); other.liveFrozen.id += 1; QA.liveSync(other); out.otherDropped = !QA.S.live;"
            " QA.S.live = { measurement: 'noise', id: fz.id, results: L, verdict: L.verdict, seq: fz.seq, live: L.live, stopped: null };"
            " var gone = JSON.parse(JSON.stringify(QA.S.server)); gone.liveFrozen = null; QA.liveSync(gone); out.goneDropped = !QA.S.live;"
            " return out;")
    ans = run(tmp, c, ctl, body)
    assert ans["fetch"] is False and ans["kept"] and ans["stopped"]["at"] == fz["at"]         # nothing newer to fetch: kept as drawn
    assert 'class="tval' in ans["tiles"] and "Not run" not in ans["tiles"]
    figs = re.findall(r'class="tval[^"]*"[^>]*>([^<]+)<', ans["tiles"])
    assert figs and all(re.search(r"\d", f) or f.strip() == "—" for f in figs) and any(re.search(r"\d", f) for f in figs), figs
    line = ans["line"]
    assert line.startswith("Continuous view as it was when stopped at " + fz["at"][11:19]) and "not saved yet: Save adds it to the run history" in line
    assert "averaged" in line and "Run r" not in line
    assert 'data-act="keep"' in ans["bar"] and 'data-act="stop"' not in ans["bar"] and "Generator on" not in ans["bar"] and "Generator off" in ans["bar"]
    assert 'data-act="run"' in ans["bar"]                                                    # Run replaces it
    assert ">Stopped</span>" in ans["nav"] and ">Continuous</span>" not in ans["nav"]
    assert ans["otherDropped"] and ans["goneDropped"]
    ctl.live_start("noise")
    while ctl.live_latest(0) is None and _t.monotonic() < end + 20:
        _t.sleep(0.02)
    ctl.patch_settings({"path": {"chan": "Left"}})                                           # a stop the app made: its reason on the line
    st = ctl.state()
    why = st["liveFrozen"]["why"]
    assert why.startswith("the wiring, channels or device changed")
    line = window_js(tmp, "QA.S.server.view.page = 'noise'; return QA.pages.runLine('noise');", st, c.schema())
    assert " · " + why + " · not saved yet" in line


def test_tiles_are_named_for_what_they_read_and_a_share_keeps_its_percent(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(fr={"len": 65536}, limits={"on": True, "fr": 1.0})
    c.run("fr", wait=True)
    c.run("thd", wait=True)
    fr, thd = c.results("fr"), c.results("thd")
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; return { thd: QA.tiles('thd') };")
    # (the response's figures from its run's presentation since 0.15.0)
    names = [f["name"] for f in fr["present"]["figures"]]
    assert "Lower ±1 dB point" in names and "Inside the ±1 dB limit, low end" in names and not any(n.startswith("Within ±") for n in names)
    flat = next(f for f in fr["present"]["figures"] if f["id"] == "flatMin")
    assert dict(flat["detail"])["Smoothed"] == "the curve smoothed to 1/24 octave"
    assert "distortion\u00a0&lt;1\u00a0%" in ans["thd"]                       # a share in the tile never splits from its %
def test_the_creator_s_preview_follows_the_default_and_its_level_button_reads_plainly(app):
    c, ctl, tmp = app
    bench(c, ctl)
    raw = c.recipe("amp-solid", raw=True)
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'a.json'); var L = cr.draft.levels.level;"
              " var j = L.choices.findIndex(function (x) { return x.rated === -4.7712 || x.id === 'third'; }); QA.creator.choiceField('level', j, 'default', true);"
              " cr.open = 1; cr.draft.steps[1].settings.thd.outW = 2; return { pick: cr.picks.level, def: L.default, view: QA.creator.view() };")
    assert ans["pick"] == ans["def"]                                    # the preview is on the new default at once
    assert "Use the sequence’s level as the output level: a third of the rated power" in ans["view"]
    assert "(Project page))" not in ans["view"]
    assert "says Use the sequence’s level" not in ans["view"]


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


# -- the 16 Nov 2026 decisions: rounds, the run card, the tiles' ends, the words -------------------------------
SERIES = {"name": "Every level", "session": {"dut": "device"}, "every": "level",
          "levels": {"level": {"label": "Measurement level", "default": "a", "side": "output", "choices": [
              {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2}]}},
          "steps": [{"name": "Reading at {level}", "meas": "thd", "base": "defaults",
                     "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto"}}}]}


def test_a_series_shows_every_round_by_a_pulldown_under_a_heading_that_sums_it_up(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": True})                       # the project's limits shown: its steps are graded against them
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
    assert "2 sequence runs saved here, the last at " in ans["title"] and "run 2 times" not in ans["title"]
    # the first round chosen: the table is that round's kept run
    card = run(tmp, c, ctl, "return QA.recipeRunCard(QA.S.server);", ui={"roundPick": rounds[0]["id"]})
    assert f'<option value="{rounds[0]["id"]}" selected>' in card
    assert f'data-id="{rounds[0]["steps"][0]["runId"]}"' in card and f'data-id="{rounds[1]["steps"][0]["runId"]}"' not in card
    # with no job in the state (a restart), the same series from the project's kept runs
    ans = run(tmp, c, ctl, "var st = QA.S.server; st.job = null; return { card: QA.recipeRunCard(st), line: QA.recipeLine(st) };")
    assert ">round 1 of 2 · at 0.1 V</option>" in ans["card"] and "2 rounds: 1 passed, 1 failed · the last sequence run here" in ans["card"]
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
    assert ans["line"] == "Iteration check · done · 3 rounds: 1 passed, 1 failed, 1 couldn’t run through"     # led by how it ended (R5)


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
    assert "12 or more sequence runs saved here" in ans["before"]
    assert "15 sequence runs saved here, the last on " in ans["after"] and " at 09:15" in ans["after"]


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
    assert f"This round, {rounds[1]['id']}" in ans["sheet"] and "Whole series: 2 rounds" in ans["sheet"] and ">2 runs · saved in" in ans["sheet"]
    assert ans["series"][0] == "/api/v1/report" and ans["series"][1]["series"] == job["id"] and "scope" not in ans["series"][1]
    assert ans["one"][1]["recipeRun"] == rounds[1]["id"]
    assert ans["again"] == "shown"                                             # the title bar's Report starts on the runs on show again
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
    # (the output impedance's ends: tests/test_present_analog.py, its page drawn from its run's presentation)
    # crosstalk: the top end as measured, its reading or the bound it is under
    d = {"f": [25, 1000, 16000], "db": [-100.0, -95.0, None], "floor": [-130, -130, -128.0], "bound": [-125, -125, -123.0], "driven": [0, 0, 0],
         "at1k": {"hz": 1000, "db": -95.0, "floor": None}, "at10k": None, "at20k": None, "worst": {"hz": 1000, "db": -95.0, "bound": False}, "counted": 2,
         "boundMax": -123.0, "floorBest": -130}
    res = {"directions": {"LR": d, "RL": d}, "level": -10}
    # (changed on purpose: the crosstalk page is drawn from its run's presentation)
    f = SF.figures("xtalk", res)
    assert "At 16 kHz" in f and "At 20 kHz" not in f and all("<−123 dB" in x for x in f["At 16 kHz"][0]), f["At 16 kHz"]


def test_the_response_into_a_loudspeaker_names_the_reference_it_is_against_in_the_window(app):
    """loads2-13: a sweep of 20 Hz to 500 Hz read 'against 1 kHz' on the tile and the graph while the figures were
    against the sweep's 501 Hz tone; loads2-30: an imported curve's held end values were drawn beyond its range."""
    import numpy as np
    from app import engine as E
    from app import zout as Z
    from qa403.dut import OutputStage
    from test_zout import amp, zsettings
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(zout={"show": "Into a loudspeaker", "spk": "Simulated 8 Ω"})
    stage = OutputStage(r_ohm=3.0, l_h=15e-6, load_ohm=8.0, input_ohm=200e3)
    qa, _ = amp(stage, gain_db=18.0)
    s = zsettings(start=20.0, stop=500.0, spk="Simulated 8 Ω")
    raw = Z.acquire(E.Ctx(qa, s, pause=lambda text, info: setattr(stage, "load_ohm", 4.0)))
    res = Z.analyse(raw, s)
    assert res["speaker"]["refHz"] < 1000
    ans = _laid(tmp, c, ctl, "zout", {"runId": "r1", "results": res}, {})
    from app import present as PR
    spk = next(f for f in PR.present("zout", {"results": res})["figures"] if f["id"] == "speaker")
    assert dict(spk["detail"])["Against"] == "501 Hz" and dict(spk["detail"])["Read"] == "from highest to lowest"
    assert ans["yUnit"] == "dB against 501 Hz"
    # an imported curve from 100 Hz on a sweep from 20 Hz: nothing drawn below it, the faint |Z| line too
    fx = np.geomspace(100.0, 20000.0, 50)
    from app import speaker as SPK
    pts = [[float(a), float(abs(b)), float(np.degrees(np.angle(b)))] for a, b in zip(fx, SPK.simulated(fx, 8.0))]
    s = zsettings(spk="Imported", pts="ISO3")
    s["speaker"] = {"name": "My two-way", "points": pts}
    stage.load_ohm = 8.0
    raw = Z.acquire(E.Ctx(qa, s, pause=lambda text, info: setattr(stage, "load_ohm", 4.0)))
    res = Z.analyse(raw, s)
    ans = _laid(tmp, c, ctl, "zout", {"runId": "r2", "results": res}, {})
    lines = [x for x in ans["series"] if x["type"] == "line" and x["n"] > 2]
    covered = sum(1 for v in res["graph"]["L"]["spk"] if v is not None)
    assert covered < len(res["graph"]["f"]) and lines and all(x["n"] == covered for x in lines)


def test_a_crosstalk_direction_whose_driven_input_held_no_tone_shows_a_dash(app):
    """channels2-5: with nothing reaching IN R, the Worst tile read R→L '<20 dB below the noise everywhere' (noise over
    noise); now R→L is not read and the tile says so with a dash, as the top tone's tile does."""
    c, ctl, tmp = app
    c.new_project("Dead channel")
    d = {"f": [1000, 20000], "db": [None, None], "floor": [-140, -138], "bound": [-131, -129], "driven": [0, 0],
         "at1k": {"hz": 1000, "db": None, "floor": -131, "bound": True, "mixed": False}, "at10k": None, "at20k": None,
         "worst": None, "counted": 0, "boundMax": -129, "floorBest": -140, "unheard": [], "lone": []}
    q = {"f": [1000, 20000], "db": [None, None], "floor": [None, None], "bound": [None, None], "driven": [-155, -155],
         "at1k": None, "at10k": None, "at20k": None, "worst": None, "counted": 0, "boundMax": None, "floorBest": None,
         "unheard": [1000, 20000], "lone": []}
    res = {"directions": {"LR": d, "RL": q}, "level": -10, "method": "Sweep",
           "channels": {"L": {"worst": None, "worstIsBound": False, "under": -129}, "R": {"worst": None, "worstIsBound": False, "under": None}}}
    # (changed on purpose: the crosstalk page is drawn from its run's presentation)
    f = SF.figures("xtalk", res)
    worst = f["Worst crosstalk"][0]
    assert "R→L — not read: no tone on the driven input" in worst, worst
    assert "L→R <−129 dB [below the noise] below the noise at every step" in worst, worst       # its standing the same as its words
    top = f["At 20 kHz"][0]
    assert top[1].startswith("R→L — ") and "<" not in top[1], top


def test_a_crosstalk_sweep_whose_response_came_late_says_so_not_that_the_input_was_silent(app):
    """channels-01-b4-2: a device 200 ms slow by sweep: the Worst tile and the graph's cursor said 'no tone on the driven
    input' where the input held the tone and its response came after the sweep's gate (as the checks said)."""
    c, ctl, tmp = app
    c.new_project("Late response")
    q = {"f": [1000, 20000], "db": [None, None], "floor": [None, None], "bound": [None, None], "driven": [-60, -60],
         "at1k": None, "at10k": None, "at20k": None, "worst": None, "counted": 0, "boundMax": None, "floorBest": None,
         "unheard": [1000, 20000], "lone": [], "late": 0.201}
    dead = dict(q, late=None)
    res = {"directions": {"LR": q, "RL": dead}, "level": -10, "method": "Sweep",
           "channels": {"L": {"worst": None, "worstIsBound": False, "under": None}, "R": {"worst": None, "worstIsBound": False, "under": None}}}
    got = run(tmp, c, ctl, "QA.S.results.xtalk = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'xtalk';"
              " QA.report = function (where, e) { throw e; }; var t = '';"
              " document.getElementById('plot').clientWidth = 0; QA.graph.render('xtalk'); var M = QA.graph.model();"
              " return { t: t, cur: M.cursor(0.5).parts.map(function (p) { return p.t; }) };")
    worst = SF.figures("xtalk", res)["Worst crosstalk"][0]                     # (the page drawn from its run's presentation)
    assert "L→R — not read: the response came too late" in worst, worst
    assert "R→L — not read: no tone on the driven input" in worst, worst                  # a silent input keeps its words
    cur = " | ".join(got["cur"])
    assert "L→R not read: the response came too late for the gate" in cur, cur
    assert "R→L not read: no tone on the driven input" in cur, cur


def test_a_crosstalk_worst_where_no_one_tone_stands_clear_says_so_with_its_scatter(app):
    """channels2-16-again: well over the floor the worst of a flat leak is a bound where no one reading stands clear of
    the rest (xtalk.analyse's noneClear): the tile says that, with the readings' own scatter, and names no tone; near
    the floor it keeps its words."""
    c, ctl, tmp = app
    c.new_project("None clear")
    d = {"f": [1000, 10000], "db": [-117.3, -117.1], "floor": [-147, -147], "bound": [-138, -138], "driven": [0, 0],
         "at1k": {"hz": 1000, "db": -117.3, "floor": None, "dp": 1}, "at10k": {"hz": 10000, "db": -117.1, "floor": None, "dp": 1},
         "at20k": None, "worst": {"hz": 10000, "db": -116.0, "bound": True, "noneClear": True, "nearFloor": False, "spread": 0.4,
                                  "reading": -117.1, "counted": 2},
         "counted": 2, "boundMax": None, "floorBest": -147, "unheard": [], "lone": []}
    q = dict(d, worst={"hz": 1000, "db": -130.0, "bound": True, "noneClear": True, "nearFloor": True, "spread": 1.6,
                       "reading": -133.0, "counted": 2})
    res = {"directions": {"LR": d, "RL": q}, "level": -10, "method": "Stepped"}
    worst = SF.figures("xtalk", res)["Worst crosstalk"][0]                     # (the page drawn from its run's presentation)
    assert "L→R <−116 dB [a bound] no one tone stands clear: the largest of 2 readings, ±0.4 dB each" in worst, worst
    assert "R→L <−130 dB [a bound] near the floor: the largest of 2 readings, ±2 dB each" in worst, worst
    assert not any("at 10 kHz" in x for x in worst), worst


def test_a_crosstalk_or_cmrr_mark_beside_one_uncounted_tone_says_so_and_not_below_the_noise(app):
    """channels-r1-2, r1-3: a mark between a counted tone and an uncounted one carries the counted reading as its bound,
    yet the tile said '< -127 dB below the noise · too small to tell from the noise there' (crosstalk) and '>110 dB the
    leak is below the noise' (CMRR), and rounded the bound to the nearer whole dB, tighter than it is. Now the note says
    a tone beside the mark is under the noise, and the bound is rounded outward, to whole dB as every bound is
    (channels2-15); a counted reading near its floor (dp 0) is whole dB too."""
    c, ctl, tmp = app
    c.new_project("Marks")
    d = {"f": [632.8, 1259.8, 10000], "db": [None, -126.55, -110.0], "floor": [-140, -140, -140], "bound": [-131.0, -131.3, -131.0],
         "driven": [0, 0, 0], "at1k": {"hz": 1000, "db": None, "floor": -126.55, "bound": True, "mixed": True},
         "at10k": {"hz": 10000, "db": -110.37, "floor": None, "dp": 0}, "at20k": None, "worst": {"hz": 10000, "db": -110.37, "bound": False, "dp": 0},
         "counted": 2, "boundMax": -131.0, "floorBest": -140}
    q = dict(d, at1k={"hz": 1000, "db": None, "floor": -130.6, "bound": True, "mixed": False})
    # (changed on purpose: the crosstalk page is drawn from its run's presentation, each point's reason beside it)
    f = SF.figures("xtalk", {"directions": {"LR": d, "RL": q}, "level": -10})
    one, ten, worst = f["At 1 kHz"][0], f["At 10 kHz"][0], f["Worst crosstalk"][0]
    # (changed on purpose in the fix round: the steps it lies between are named; a reading has one decimal, as every
    # reading on the page, near its floor too; only a bound is whole dB, rounded outward)
    assert one[0] == "L→R <−126 dB [a bound] a bound, from the steps either side", one
    assert f["At 1 kHz"][1].get("") is None                                           # (the steps it lies between: under the card)
    assert "L→R −110.4 dB" in ten[0], ten
    assert worst[0].startswith("L→R −110.4 dB"), worst
    assert one[1] == "R→L <−130 dB [below the noise] below the listening input's noise", one   # a noise bound, whole dB
    # (CMRR's marks: tests/test_present_analog.py, its page drawn from its run's presentation since 0.15.0)


def test_a_mark_beside_a_tone_made_a_bound_by_hum_says_the_hum_not_below_the_noise(app):
    """channels-04-b6-1: a 60 Hz device with Mains 50 Hz: the 63 Hz tone read the other family's hum and is a bound,
    yet 'At 50 Hz' said 'the leak at one tone beside it is below the noise'. Now it names the hum, from the mark's own
    flag or, for a run stored before it, from the graph's lists (crosstalk likewise)."""
    c, ctl, tmp = app
    c.new_project("Hum marks")
    # (CMRR's mark: tests/test_present_analog.py, its page drawn from its run's presentation since 0.15.0)
    d = {"f": [950.0, 1000.0, 10000], "db": [-120.0, None, -110.0], "floor": [-140, -140, -140], "bound": [-131.0, -100.4, -131.0],
         "driven": [0, 0, 0], "at10k": None, "at20k": None, "hum": [1000.0], "mainsOther": [],
         "at1k": {"hz": 1000, "db": None, "floor": -100.4, "bound": True, "mixed": True, "hum": True},
         "worst": {"hz": 10000, "db": -110.0, "bound": False}, "counted": 2, "boundMax": -100.4, "floorBest": -140}
    one = SF.figures("xtalk", {"directions": {"LR": d, "RL": d}, "level": -10})["At 1 kHz"][0]     # (its presentation)
    assert all(x.endswith("<−100 dB [a bound] the hum beside it was in its reading") and "noise" not in x for x in one), one


def test_am_only_can_be_chosen_in_the_window_for_sidebands_and_says_what_it_reads(app):
    """imd2-19: the help describes 'AM only (RP120)' as a way an order's products add, yet the panel offered Voltages
    and Powers only, and with AM only set over the API it showed the voltage sum's words."""
    c, ctl, tmp = app
    bench(c, ctl)

    def seg(**imd):
        c.set(imd=imd)
        h = run(tmp, c, ctl, "return QA.panels('imd');")
        btns = re.findall(r'<button[^>]*data-set="imd\.sum"[^>]*>(.*?)</button>', h, re.S)
        return btns, re.sub(r"<[^>]+>", " ", h)
    btns, txt = seg(std="SMPTE", mode="Single", sum="Voltages")
    assert btns == ["Voltages", "Powers", "AM only (RP120)"], btns
    btns, txt = seg(sum="AM only (RP120)")
    assert "AM only (RP120) applies to sidebands only" not in txt
    btns, txt = seg(std="Custom", kind="Difference", f1=19000.0, f2=20000.0, ratio=1.0, sum="Voltages")
    assert btns == ["Voltages", "Powers"], btns                    # difference tones: nothing to demodulate
    btns, txt = seg(sum="AM only (RP120)")
    assert "⚠ AM only (RP120) applies to sidebands only. Difference tones are added as powers instead, which gives a result 3 dB lower for an equal pair." in txt


def test_the_imd_sweep_graph_says_a_step_read_as_a_range_as_that_range(app):
    """imd2-8 (the graph): the sweep's points and its cursor gave the seen sum alone ('L IMD -117.1') where the products
    under the noise put the step's IMD up to -106.5 dB. The cursor says the range, the top rounded up; a faint line
    draws the most each step can be; a sweep with no range draws as it did."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(imd={"fft": 32768, "mode": "Sweep", "from": -30.0, "to": -20.0, "step": 10.0, "floor": "Off"})
    c.run("imd", wait=True)
    got = c.results("imd")
    res = got["results"]
    assert res["mode"] == "Sweep" and len(res["steps"]) == 2
    body = """QA.S.results.imd = %s; QA.S.server.view.page = 'imd'; QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('imd'); var M = QA.graph.model();
      return { kind: M.kind, n: M.series.length, chip: M.chip, ylo: M.y.lo, yhi: M.y.hi,
               cur: M.cursor(0).parts.map(function (p) { return p.t; }) };"""
    plain = run(tmp, c, ctl, body % json.dumps(got))
    for st in res["steps"]:
        for ch in "LR":
            st[ch].update(imd=-117.058, imdMax=-106.53, d2=-120.0, d3=-125.0)
    ans = run(tmp, c, ctl, body % json.dumps(got))
    assert ans["kind"] == "imdsweep" and ans["n"] == plain["n"] + 2, (ans, plain)      # a faint top for each channel
    cur = [t.replace("−", "-") for t in ans["cur"]]
    assert any(t.startswith("L IMD -117.1 to -106.5 · d2") for t in cur), cur
    assert "the most it can be with those under the noise" in ans["chip"] and "under the noise" not in plain["chip"]
    assert ans["yhi"] >= -106.53


def test_the_standard_s_order_count_is_the_one_read(app):
    c, ctl, tmp = app
    got = {}
    for std, extra in (("SMPTE", {}), ("DIN", {}), ("CCIF", {}), ("Custom", {})):
        c.set(imd=dict(std=std, **extra))
        got[std] = run(tmp, c, ctl, "return QA.panels('imd');")
    c.set(imd={"std": "SMPTE", "lowTone": "Off the mains"}, noise={"mains": 60})
    off = run(tmp, c, ctl, "return QA.panels('imd');")
    assert "Standard: 13th" in got["SMPTE"] and "Standard: 16th" in off and "Sidebands to ±750 Hz, as Audio Precision counts them" in got["SMPTE"]
    # RP 120-2005's own reach, the pairs to 400 Hz, offered beside it for SMPTE alone
    assert "SMPTE RP 120: 7th" in got["SMPTE"] and "SMPTE RP 120: 9th" in off
    assert not any("SMPTE RP 120" in got[k] or "Audio Precision counts" in got[k] for k in ("DIN", "CCIF", "Custom"))
    # from the low tone as played: 50 Hz on a 131k block at 48 kHz is 50.17 Hz, and 14 x 50.17 Hz is past 750 Hz
    c.set(imd={"std": "SMPTE", "lowTone": "Off the mains", "fft": 131072}, noise={"mains": 60})
    off131 = run(tmp, c, ctl, "return QA.rate() + ' ' + QA.panels('imd');")
    assert off131.startswith("48000 ") and "Standard: 15th" in off131 and "SMPTE RP 120: 8th" in off131
    assert "Standard: 3rd" in got["DIN"] and "Standard: 3rd" in got["CCIF"] and "Standard: 5th" in got["Custom"]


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
    # (0.29.0) the hint bubble in the theme's own colours, as the toast: its words at 4.5 : 1 on its ground in both
    # themes, a border and the theme's shadow that tell it from the panel behind it, no colour of its own
    tip = css.split("#ckTipBox {")[1].split("}")[0]
    assert "background: var(--panel-2)" in tip and "color: var(--text)" in tip and "border: 1px solid var(--line-strong)" in tip
    assert "box-shadow: var(--shadow)" in tip and not re.search(r"#[0-9A-Fa-f]{3,6}\b|rgba?\(", tip), tip
    for theme in (dark, light):
        assert _contrast(theme["text"], theme["panel-2"]) >= 4.5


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


def test_continue_sends_the_project_s_operator_or_no_one_and_the_hookup_still_names_its_own(app):
    """Final pass, F5 (R2): the window's Continue said it was "the window", so every Continue from it was recorded under
    that name. It sends the Project page's operator as by when one is typed, else no by, so the app records this
    computer's user; the hookup's confirmation from the window is unchanged. It names the prompt on show (prompt.n), so a
    Continue meant for a stop a script already answered never answers the next one. A prompt with nothing to type sends
    no answer (an answer field is the prompt's own only)."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["job"] = {"id": "j0007", "state": "waiting", "prompt": {"text": "Swap the load, then Continue.", "n": 3}}
    press = """var sent = []; QA.post = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
      QA.actions['job-continue']();
      QA.S.ui.sheet = { action: 'check', meas: 'thd', checks: [true], why: false, key: 'k' };
      QA.actions['hookup-confirm']();
      for (var i = 0; i < 20; i++) await Promise.resolve();       // (0.39.0: Confirm first waits for the conditions' writes)
      done(sent);"""
    st["settings"]["session"]["operator"] = "  Sam, at the bench "
    assert window_js_async(tmp, press, st, c.schema()) == [["/api/v1/jobs/j0007/continue", {"prompt": 3, "by": "Sam, at the bench"}],
                                                     ["/api/v1/hookup/confirm", {"checks": [True], "key": "k", "by": "the window"}]]
    st["settings"]["session"]["operator"] = ""
    assert window_js_async(tmp, press, st, c.schema()) == [["/api/v1/jobs/j0007/continue", {"prompt": 3}],
                                                     ["/api/v1/hookup/confirm", {"checks": [True], "key": "k", "by": "the window"}]]


def test_a_double_click_on_continue_sends_one_continue_and_a_refused_one_can_be_sent_again(app):
    """A second click on Done: continue (a double click: the window's copy of the job still shows the stop the first click
    answered) sent a second Continue: answered prompt_changed or not_waiting, an error for a stop that had carried on. One
    Continue goes per prompt; the next stop's banner answers once again, and one the app refused can be sent again."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["job"] = {"id": "j0007", "state": "waiting", "prompt": {"text": "Swap the load, then Continue.", "n": 3}}
    ans = window_js_async(tmp, """var sent = [], hold = true;
      QA.post = function (p, b) {
        sent.push(b.prompt);
        if (hold) return new Promise(function () {});
        var e = new Error('Job j0007 is running, not waiting.'); e.code = 'not_waiting'; return Promise.reject(e);
      };
      QA.actions['job-continue'](); QA.actions['job-continue']();
      QA.S.server.job = Object.assign({}, QA.S.server.job, { prompt: { text: 'Turn the volume fully down.', n: 4 } });
      QA.actions['job-continue'](); QA.actions['job-continue']();
      hold = false;
      QA.S.server.job = Object.assign({}, QA.S.server.job, { prompt: { text: 'Again.', n: 5 } });
      await QA.actions['job-continue']();
      await QA.actions['job-continue']();
      done(sent);""", st, c.schema())
    assert ans == [3, 4, 5, 5]

def test_the_question_before_quitting_is_put_with_quit_and_keep_running(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["quitAsk"] = {"n": 1, "question": "A measurement is running. Quit anyway? The outputs go silent and the run is saved as cancelled."}
    ans = window_js(tmp, """var sent = []; QA.post = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
      var sheet = QA.pages.sheet();
      QA.actions['quit-answer']({ dataset: { v: 'quit' } });
      QA.actions['quit-answer']({ dataset: { v: 'keep' } });
      return { sheet: sheet, sent: sent, after: QA.S.server.quitAsk, none: (QA.S.ui.sheet = null, QA.pages.sheet()) };""", st, c.schema())
    assert "<h2>A measurement is running. Quit anyway?</h2><p>The outputs go silent and the run is saved as cancelled.</p>" in ans["sheet"]
    assert 'data-act="quit-answer" data-v="quit">Quit</button>' in ans["sheet"]
    assert 'class="primary" data-act="quit-answer" data-v="keep">Keep running</button>' in ans["sheet"]       # Return keeps it running
    assert ans["sent"] == [["/api/v1/quit/answer", {"answer": "quit"}], ["/api/v1/quit/answer", {"answer": "keep"}]]
    assert ans["after"] is None and ans["none"] == ""                                  # Keep running: the question goes at once


def test_what_a_recipe_set_is_said_on_the_page_without_undo_and_there_is_no_undo_while_one_runs(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    said = "Set by the sequence “Line stage”, step 2"
    st["changes"]["thd"] = {"run": [{"group": "thd", "key": "outV", "label": "Output level", "recipe": said}], "applied": [{"group": "thd", "key": "win", "label": "Window"}]}
    st["history"] = {"undo": {"labels": ["Window"], "where": ["Level & distortion"], "n": 1}, "redo": None}
    ans = window_js(tmp, "return { title: QA.pages.titlebar(), col: QA.panels('thd') };", st, c.schema())
    # (since 0.17.0 the settings column says it, on the setting's row; the title bar has no note about changes)
    assert 'class="note amber"' not in ans["title"] and 'data-act="revert' not in ans["title"]
    row = re.split(r'data-chg(?:-top)?="thd.outV"', ans["col"])[1].split('<div class="was">')[1].split("</div>")[0]
    assert "set by the sequence “Line stage”, step 2" in row and "revert" not in row
    assert 'data-act="revert-one" data-g="thd" data-k="win"' in ans["col"]          # the person's own change keeps its Undo
    # the page's settings as the recipe left them, the same as the run on show: said in a plain note
    st["changes"]["thd"] = {"run": [], "applied": []}
    st["recipeSet"] = {"thd": {"text": said, "name": "Line stage", "step": 2, "keys": ["outV"]}}
    ans = window_js(tmp, "return QA.pages.titlebar();", st, c.schema())
    assert f'<span class="note plain" title="Settings from the sequence’s step: ' in ans and f">{said}</span>" in ans
    # a recipe running: no Undo in the title bar, nor in the bar
    st["changes"]["thd"] = {"run": [{"group": "thd", "key": "fft", "label": "FFT size"}], "applied": []}
    st["job"] = {"id": "j0001", "kind": "recipe", "state": "running", "recipe": {"name": "Line stage", "steps": [], "run": "q0001"}, "progress": {"measurement": "thd", "index": 0, "of": 1, "k": 0, "n": 1}, "results": []}
    ans = window_js(tmp, "return { title: QA.pages.titlebar(), bar: QA.pages.bar() };", st, c.schema())
    assert 'data-act="revert"' not in ans["title"]
    undo = ans["bar"].split('data-act="settings-undo"')[1].split(">")[0]
    assert "disabled" in undo and "A sequence is running" in undo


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
    # R1 of the outside review: an entry from the rating whose steps run into another load keeps its first figure in the
    # pulldown, which reads whole at the window's narrowest, and the entry chosen says both units under it
    assert window_js(tmp, """var w = { level: { a: '16.7 W (8.16 V into 4 Ω)', b: '25 W (11.5 V into 8 Ω, 10 V into 4 Ω)', c: '1 mW (0.182 V)', d: '3.33 W' } };
      return [QA.entryLabel('x', 'level', { id: 'a', label: 'A third of the rated power (Project page)' }, w),
              QA.entryLabel('x', 'level', { id: 'b', label: 'Half the rated power' }, w),
              QA.entryBoth('x', 'level', { id: 'a' }, w), QA.entryBoth('x', 'level', { id: 'b' }, w),
              QA.entryBoth('x', 'level', { id: 'c', same: 'level' }, w), QA.entryBoth('x', 'level', { id: 'd' }, w)];""", st, c.schema()) == [
        "A third of the rated power (Project page: 16.7 W)", "Half the rated power (25 W)",
        "16.7 W (8.16 V into 4 Ω)", "25 W (11.5 V into 8 Ω, 10 V into 4 Ω)", "", ""]
    # an entry held the same as another whose steps run into more than one load: its rule and first figure in the
    # pulldown, both units into each load under it
    assert window_js(tmp, """var w = { level: { e: '16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)' } }, c = { id: 'e', label: 'Same power as 8 Ω', same: 'level' };
      return [QA.entryLabel('x', 'level', c, w), QA.entryBoth('x', 'level', c, w)];""", st, c.schema()) == [
        "Same power as 8 Ω — 16.7 W", "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)"]
    st["recipeWorked"] = {"amp-solid": {"level": {"third": "16.7 W (8.16 V into 4 Ω)", "rated": "50 W (14.1 V into 4 Ω)"}}}
    page = window_js(tmp, "return QA.pages.recipes();", st, c.schema(), {"recipeLevel": {"amp-solid": {"level": "third"}}})
    solid = page.split('data-recipe="amp-solid"')[1].split('class="rc-buttons"')[0]
    assert "Project page: 16.7 W)</option>" in solid and '<small class="rc-worked">16.7 W (8.16 V into 4 Ω) on this project</small>' in solid
    assert "rc-worked" not in page.split('data-recipe="amp-valve"')[1].split('class="rc-buttons"')[0]     # at 1 W: nothing more to say


def _held_step(name, load, param="level"):
    st = {"meas": "thd", "name": name, "settings": {"thd": {"drive": "Output watts", "outW": dict({"level": "W"}, **({"param": param} if param != "level" else {})),
                                                          "fft": 8192, "range": "Auto"}}}
    return dict(st, load=load) if load else st


HELD = {"name": "Held to 8 Ω", "device": "amp", "session": {"dut": "device"}, "levels": {
            "level": {"label": "Measurement level", "default": "w", "choices": [
                {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0},
                {"id": "r", "label": "The rated power", "short": "rated power", "rated": 0.0}]},
            "two": {"label": "Second level", "default": "sp", "choices": [
                {"id": "sp", "label": "Same power as 8 Ω", "same": "level", "keep": "W", "at": 8.0},
                {"id": "v", "label": "2 V", "short": "2 V", "volts": 2.0}]}},
        "steps": [_held_step("At {level}", None), _held_step("Into 4 Ω at {level}", 4.0), _held_step("Into 16 Ω at {level}", 16.0),
                  _held_step("Into 8 Ω at {two}", 8.0, "two")]}


def test_a_held_level_s_entries_say_what_plays_into_each_load_and_follow_each_round_on_the_card(app):
    """The second check of R1's second pass (17 Nov 2026). An entry stated in watts of a level another is held to read
    "1 W (2.83 V)", an unlabelled voltage for the 8 Ω it is held at, while its steps into 4 Ω and 16 Ω played 2 V and
    4 V: it reads "1 W" in the pulldown and its voltage into each load under it. And with the card's tick on, a level
    held the same as the one stepped through showed one round's figure (at the entry kept), while each round plays its
    own: its pulldown shows the entry's rule alone, and the line under it says it follows each round."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8.0, "rated": 10.0, "ratedUnit": "W"})
    rid = c.save_recipe(HELD)["id"]

    def card(ui=None):
        st = ctl.state()
        st["view"]["page"] = "recipes"
        page = window_js(tmp, "return QA.pages.recipes();", st, c.schema(), ui)
        return page.split(f'data-recipe="{rid}"')[1].split('class="rc-buttons"')[0]

    def options(html, level):
        sel = html.split(f'data-level="{level}"')[1].split("</select>")[0]
        return [x.split(">", 1)[1].split("</option>")[0] for x in sel.split("<option")[1:]]

    def worked(html, level):
        row = html.split(f'data-level="{level}"')[1].split('<div class="rc-level">')[0]
        return [x.split(">", 1)[1].split("</small>")[0] for x in row.split('<small class="rc-worked"')[1:]]

    assert ctl.state()["recipeWorked"][rid]["level"]["w"] == "1 W (2.83 V into 8 Ω, 2 V into 4 Ω, 4 V into 16 Ω)"
    html = card()
    assert options(html, "level") == ["1 W", "The rated power (10 W)"]                    # its label, never "1 W (1 W)"
    assert worked(html, "level") == ["1 W (2.83 V into 8 Ω, 2 V into 4 Ω, 4 V into 16 Ω) on this project"]
    assert options(html, "two")[0] == "Same power as 8 Ω — 1 W (2.83 V)"                       # one run: at the entry kept
    html = card({"recipeEvery": {rid: "level"}})                                                # ticked: every entry in turn
    assert options(html, "level") == ["every level in turn"] and worked(html, "level") == []     # the card's words (R4)
    assert options(html, "two") == ["Same power as 8 Ω", "2 V"]
    assert worked(html, "two") == ["In each round, the same power as that round’s level into 8 Ω"]
    steps = [x.split("</li>")[0] for x in html.split('<ol class="rc-steps')[1].split("</ol>")[0].split("<li>")[1:]]
    assert [s.split(" <span")[0] for s in steps] == ["At every level", "Into 4\u00a0Ω at every level", "Into 16\u00a0Ω at every level",
                                                     "Into 8\u00a0Ω at same power as 8\u00a0Ω"]
    assert window_js(tmp, """var w = { level: { w: '1 W (2.83 V into 8 Ω, 2 V into 4 Ω)', m: '0.574 V' } };
      return [QA.entryLabel('x', 'level', { id: 'w', label: '1 W', watts: 1 }, w), QA.entryBoth('x', 'level', { id: 'w', label: '1 W', watts: 1 }, w),
              QA.entryLabel('x', 'level', { id: 'm', label: '1 mW', mw: 1 }, w)];""", ctl.state(), c.schema()) == [
        "1 W", "1 W (2.83 V into 8 Ω, 2 V into 4 Ω)", "1 mW (0.574 V)"]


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
    assert options(html, "level") == ["1 mW (0.574 V)", "Your own"]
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
    # (the fix round: the mark and the rounds' list carry no count the table could contradict: amber Done)
    assert "1 V is above the project’s ceiling" in one and 'var(--warn)">Done</span>' in one and "1 couldn’t run" in one
    assert ">round 1 of 2 · at 1 V · done</option>" in one             # the rounds' list says it too (R5)
    # a round that ended done with a step that couldn't run is counted as its own mark says it, never as couldn't run
    # through (the words of a round where not one step could)
    assert "2 rounds: 1 passed, 1 done (1 of 2 ran)" in one and "couldn’t run through" not in one
    two = window_js(tmp, "return QA.recipeRunCard(QA.S.server);", st, c.schema(), ui={"roundPick": "q0002"}).replace("\u00a0", " ")
    assert '<div class="table-row rr once">' in two and "ran once, in round 1" in two      # a muted row saying where it ran (R3)
    # (0.52.0: a step a Stop cut short reads Aborted, and why)
    assert "The sequence was stopped during this step." in two and ">Aborted</span>" in two
    assert ">Done</span>" in two and "1 step run" in two                             # the step run in another round isn't counted here
    # the left list leads the series' line with how it ended, as its mark beside Recipes says it
    body = "var st = QA.S.server; return { line: QA.recipeLine(st), nav: QA.pages.nav() };"
    ans = window_js(tmp, body, st, c.schema())
    assert ans["line"] == "Line stage · done · 2 rounds: 1 passed, 1 done (1 of 2 ran)"
    assert 'var(--warn)">Done</span>' in ans["nav"].split('data-page="recipes"')[1].split("</button>")[0]
    # a step run once in a round that couldn't run it: said in the past once that round is kept
    st["recipeRuns"] = [dict(r1, steps=[dict(r1["steps"][0], state="failed", why="above the ceiling", runId=None, summary=None, **{"pass": None}), r1["steps"][1]]), r2]
    two = window_js(tmp, "return QA.recipeRunCard(QA.S.server);", st, c.schema(), ui={"roundPick": "q0002"}).replace("\u00a0", " ")
    assert "was to run once, in round 1: couldn’t run there" in two and "runs once, in round 1" not in two
    # where its records say which steps run after the last round, a step handed on to the last round isn't one of them
    rec = lambda i, steps: dict(base, id=f"q000{i + 1}", passed=0, failed=0, levels={"level": ["1 V", "0.5 V"][i]}, series={"level": "level", "index": i, "of": 2}, steps=steps)
    ran = lambda name, **k: dict({"name": name, "meas": "noise", "runId": None, "summary": "Noise −110 dBV", "state": "done", "pass": None}, **k)
    once = lambda name, **k: dict({"name": name, "meas": "noise", "runId": None, "state": "once", "round": 1, "pass": None}, **k)
    st["recipeRuns"] = [rec(0, [ran("Reading"), once("Noise"), once("Noise into 4 Ω", after=True)]),
                        rec(1, [ran("Reading"), ran("Noise"), ran("Noise into 4 Ω", after=True)])]
    rows = window_js(tmp, "return QA.recipeRunCard(QA.S.server);", st, c.schema(), ui={"roundPick": "q0001"}).split('<div class="table-row rr')[1:]
    assert "ran once, in round 2" in rows[1] and "ran once, after the rounds" in rows[2]


# -- round three (17 Nov 2026): the outside review's items -------------------------------------------------------------------
def _card(page, rid):
    """One recipe's card on the Recipes page, its buttons included."""
    return page.split(f'data-recipe="{rid}"')[1].split('<div class="recipe-card')[0]


def _options(html, level):
    sel = html.split(f'data-level="{level}"')[1].split("</select>")[0]
    return [x.split(">", 1)[1].split("</option>")[0] for x in sel.split("<option")[1:]]


def test_the_tick_counts_the_levels_run_says_the_series_and_an_overlap_shows_before_the_run(app):
    """R4 and R6: with the tick on, Run reads Run all 3 levels (the rounds that will run) and the pulldown is disabled on
    every level in turn; the tick reads Run at all 3 levels in “<Label>” and its hint how many rounds, with the entries
    that come to the same level here (from the state's series preview, by its words or its id, in either shape)."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8, "rated": 50, "ratedUnit": "W"})
    st = ctl.state()
    st["view"]["page"] = "recipes"
    st.pop("recipeSeries", None)                    # the server's own preview is put back below; first, none: every entry a round
    every = {"recipeEvery": {"amp-solid": "level"}}
    # without a preview: every entry is a round
    off = _card(window_js(tmp, "return QA.pages.recipes();", st, c.schema()), "amp-solid")
    assert "Run at all 4 levels in “Measurement level”" in off and ">Run</button>" in off and "Run all" not in off
    assert "4 rounds, each saved as a run of its own; steps that don’t follow the level run once." in off
    assert "1 W, a third of rated power, rated power, 2.83 V" not in off               # not a list of its rule words
    on = _card(window_js(tmp, "return QA.pages.recipes();", st, c.schema(), every), "amp-solid")
    assert ">Run all 4 levels</button>" in on and "<option selected>every level in turn</option>" in on
    assert 'data-level="level" aria-label="Measurement level: Solid-state power amplifier" disabled' in on
    # the app's preview: 2.83 V is 1 W into 8 Ω here, so three rounds
    pv = {"level": "level", "rounds": 3, "skipped": [{"entry": "2.83 V", "same": "1 W"}]}
    for shape in ({"recipeSeries": {"amp-solid": pv}}, {"seriesPreview": {"amp-solid": {"level": {"rounds": 3, "skipped": [{"id": "2.83v", "entry": "2.83 V", "same": "1 W"}]}}}}):
        s2 = dict(st, **shape)
        on = _card(window_js(tmp, "return QA.pages.recipes();", s2, c.schema(), every), "amp-solid")
        assert "Run at all 3 levels in “Measurement level”" in on and ">Run all 3 levels</button>" in on
        assert "3 rounds (2.83 V is 1 W here), each saved as a run of its own" in on
        off = _card(window_js(tmp, "return QA.pages.recipes();", s2, c.schema()), "amp-solid")
        opts = _options(off, "level")
        assert opts[3] == "2.83 V (same as 1 W into 8 Ω)" and opts[0] == "1 W" and ">Run</button>" in off
    # an entry worked out from the rating that comes to the same level: its figure, then what it is the same as
    s3 = dict(st, recipeWorked={"amp-solid": {"level": {"third": "1 W (2.83 V)", "rated": "3 W"}}},
              recipeSeries={"amp-solid": {"level": "level", "rounds": 3, "skipped": [{"entry": "a third of rated power", "same": "1 W"}]}})
    opts = _options(_card(window_js(tmp, "return QA.pages.recipes();", s3, c.schema()), "amp-solid"), "level")
    assert opts[1] == "A third of rated power (same as 1 W into 8 Ω)"                 # its short words: the long ones don't fit at 1024
    # the hookup sheet before a run with the tick on says the series, not the one pick
    # (the app's own answer: the rounds this project makes of it, whatever preview the state carries)
    plays = recipe_plays(tmp, ctl, c.schema(), "amp-solid", None, every, every="level")
    assert "Sequence level: all 3 levels in “Measurement level” in turn." in plays
    # every level comes to the same here: one round, said as one, and Run is a plain Run
    one = dict(st, recipeSeries={"amp-solid": {"level": "level", "rounds": 1, "skipped": [{"entry": "2.83 V", "same": "1 W"}]}})
    on = _card(window_js(tmp, "return QA.pages.recipes();", one, c.schema(), every), "amp-solid")
    assert "Run at all levels in “Measurement level”: one level here" in on and ">Run</button>" in on and "Run all" not in on
    assert "1 round (2.83 V is 1 W here): on this project they all come to the same level, so the sequence runs once, saved as a run of its own." in on
    volt = {"label": "Level", "side": "output", "default": "a", "choices": [{"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0},
                                                                           {"id": "b", "label": "2.83 V", "short": "2.83 V", "volts": 8 ** 0.5}]}
    same = c.save_recipe({"name": "One level here", "levels": {"level": volt}, "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}]})["id"]
    plays = recipe_plays(tmp, ctl, c.schema(), same, None, {"recipeEvery": {same: "level"}}, every="level")
    assert "in turn" not in plays and "Sequence level: 1 W." in plays
    # the SBAF set's 33 Ω level: its hint counts rounds, never the bare rule words of its entries (S1)
    sbaf = _card(window_js(tmp, "return QA.pages.recipes();", st, c.schema()), "headphone-sbaf")
    assert "Run at all 2 levels in “Level into 33 Ω”" in sbaf and "2 rounds, each saved as a run of its own" in sbaf
    assert "same power as 330 Ω, same V as 330 Ω" not in sbaf


def test_how_a_run_ended_is_a_state_never_a_verdict_in_the_left_list_and_the_rounds(app):
    """A step that couldn't run reads Couldn't run in amber; a run with such steps reads done, 1 of 2 ran with an
    amber mark (on the card, beside Recipes in the left list, in the rounds' pulldown); green Done only when every step
    it was to run ran."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["job"] = None
    base = {"recipe": "x", "name": "Line stage", "started": "2026-11-17T09:05:00", "finished": "2026-11-17T09:06:00", "state": "done"}
    ran = {"name": "Noise", "meas": "noise", "runId": None, "summary": "Noise −110 dBV", "state": "done", "pass": True}
    bad = {"name": "At 5 V", "meas": "thd", "runId": None, "state": "failed", "why": "above the ceiling", "pass": None}
    body = "var st = QA.S.server; return { line: QA.recipeLine(st), mark: QA.recipeMark(st), nav: QA.pages.nav(), card: QA.recipeRunCard(st) };"

    def recipes_item(nav):
        return nav.split('data-page="recipes"')[1].split("</button>")[0]
    st["recipeRuns"] = [dict(base, id="q0001", job="j0001", passed=2, failed=0, steps=[ran, dict(ran, name="Gain")])]
    a = window_js(tmp, body, st, c.schema())
    assert a["mark"] == {"words": "done", "tone": "ok"} and 'var(--ok)">Done</span>' in recipes_item(a["nav"])
    assert 'var(--ok)">Done</span>' in a["card"] and a["line"] == "Line stage · 2 passed, 0 failed"
    st["recipeRuns"] = [dict(base, id="q0001", job="j0001", passed=1, failed=0, steps=[ran, bad])]
    a = window_js(tmp, body, st, c.schema())
    # (the fix round: the mark carries no count; the left line counts the table's rows as its end line does)
    assert a["mark"] == {"words": "done", "tone": "warn"} and 'var(--warn)">Done</span>' in recipes_item(a["nav"])
    assert a["line"] == "Line stage · done · 2 steps: 1 passed, 1 couldn’t run"
    assert 'var(--warn)">Done</span>' in a["card"] and 'class="status-tag st st-warn" title="It could not be measured: the result column says why.">Couldn’t run</span>' in a["card"] and "Failed</span>" not in a["card"]
    st["recipeRuns"] = [dict(base, id="q0001", job="j0001", state="stopped", passed=0, failed=1, steps=[dict(ran, pass_=None, **{"pass": False}), dict(ran, state="not run", runId=None, summary="")])]
    a = window_js(tmp, body, st, c.schema())
    assert a["mark"]["tone"] == "warn" and 'var(--warn)">Stopped</span>' in recipes_item(a["nav"]) and ">Failed</span>" in a["card"]
    # done with a step that didn't run, nothing graded and nothing that couldn't run: the heading counts the steps that ran
    st["recipeRuns"] = [dict(base, id="q0001", job="j0001", passed=0, failed=0, steps=[dict(ran, **{"pass": None}), dict(ran, name="Gain", **{"pass": None}),
                                                                                       dict(ran, name="Noise into 4 Ω", state="not run", summary="", **{"pass": None})])]
    a = window_js(tmp, body, st, c.schema())
    # (0.52.0: the steps counted by their status in the line over the table, the head keeping its level and when)
    assert 'var(--warn)">Done</span>' in a["card"] and '<b class="rr-total">3 steps: 2 measured, 1 skipped</b>' in a["card"]
    # not one step could run: the mark beside Recipes says it in the card's words
    st["recipeRuns"] = [dict(base, id="q0001", job="j0001", state="failed", passed=0, failed=0, steps=[bad, dict(bad, name="At 6 V")])]
    a = window_js(tmp, body, st, c.schema())
    assert 'var(--warn)">Couldn’t run through</span>' in recipes_item(a["nav"]) and 'var(--warn)">Couldn’t run through</span>' in a["card"]
    # the heading's date and time are never split between two lines
    when = a["card"].split('class="muted num rr-head">')[1].split("</span>")[0]
    assert "the last sequence run here · " in when and " " not in when.split("the last sequence run here · ")[1]
    # a series: each round in the pulldown says how it ended unless it ran through; the series' mark counts every round
    r = lambda i, steps, state="done": dict(base, id=f"q000{i + 1}", job="j0004", state=state, passed=0, failed=0, levels={"level": ["1 V", "2 V"][i]},
                                            series={"level": "level", "index": i, "of": 2}, steps=steps)
    st["recipeRuns"] = [r(0, [ran, bad]), r(1, [dict(ran, state="once", round=0, summary=""), dict(ran, name="Gain")])]
    a = window_js(tmp, body, st, c.schema())
    assert ">round 1 of 2 · at 1 V · done</option>" in a["card"] and ">round 2 of 2 · at 2 V</option>" in a["card"]
    assert a["mark"] == {"words": "done", "tone": "warn"} and 'var(--warn)">Done</span>' in a["card"]
    st["recipeRuns"] = [r(0, [ran, dict(ran, name="Gain")]), r(1, [dict(ran, state="once", round=0, summary=""), dict(ran, name="Gain")])]
    assert window_js(tmp, body, st, c.schema())["mark"] == {"words": "done", "tone": "ok"}


ONCE = {"name": "Once steps", "session": {"dut": "device"}, "every": "level",
        "levels": {"level": {"label": "Measurement level", "default": "a", "side": "output", "choices": [
            {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2}]}},
        "steps": [{"name": "Noise", "meas": "noise", "base": "defaults", "settings": {"noise": {"fft": 8192}}},
                  {"name": "Reading at {level}", "meas": "thd", "base": "defaults",
                   "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto"}}},
                  {"name": "Noise into 4 Ω", "meas": "noise", "base": "defaults", "load": 4, "settings": {"noise": {"fft": 8192}}}]}


def test_a_round_s_table_keeps_every_step_the_ones_run_once_muted_saying_where(app):
    """In every round's table, a step the series runs once in another round is a muted row saying where it ran or will
    run: ran once, in round 1 (a step that doesn't follow the level), runs once, after the rounds (one that changes the
    load), from the job's series.once while it runs and from the kept rounds after."""
    c, ctl, tmp = app
    bench(c, ctl)
    rid = c.save_recipe(ONCE)["id"]
    job = c.run_recipe(rid, wait=True, timeout=180, show=False)
    while job["state"] == "waiting" and not (job.get("series", {}).get("index") == 1 and job["progress"]["index"] == 2):
        job = c.continue_job(job["id"], by="the window test") and c.wait(job["id"], 120)
    # waiting in round 2 for the 4 Ω load: the step that doesn't follow the level ran in round 1, the load step runs now.
    # The job's series.once says where each step runs: one item a step, null where it follows the level, else {round,
    # after} (a {step: round} map is read too)
    assert job["state"] == "waiting" and job["series"]["index"] == 1 and job["progress"]["index"] == 2
    live = "var st = QA.S.server; st.job.series.once = %s; return QA.recipeRunCard(st).replace(/\\u00a0/g, ' ');"
    for once in ([{"round": 0, "after": False}, None, {"round": 1, "after": True}], {"0": 0, "2": 1}):
        rows = run(tmp, c, ctl, live % json.dumps(once)).split('<div class="table-row rr')[1:]
        assert rows[0].startswith(' once">') and "ran once, in round 1" in rows[0] and ">—</span>" in rows[0]
        assert '<span class="num rr-load"></span>' in rows[0]                              # no load: as the kept rounds keep it
        assert rows[1].startswith('">') and rows[2].startswith(' current">')               # the step waiting now: never a once row
        assert ">Waiting for you</span>" in rows[2] and "Waiting for you at the bench" in rows[2] and "NaN" not in "".join(rows)
    first = [x["id"] for x in c.recipe_runs() if x.get("job") == job["id"]][0]
    ans = run(tmp, c, ctl, "return QA.recipeRunCard(QA.S.server).replace(/\\u00a0/g, ' ');", ui={"roundPick": first})
    assert "runs once, after the rounds" in ans.split('<div class="table-row rr')[3]          # not run yet
    # after the rounds as the series says it: a step handed on to round 2 runs in round 2, not after the rounds
    pick = "var st = QA.S.server; st.job.series.once = %s; return QA.recipeRunCard(st).replace(/\\u00a0/g, ' ');"
    ans = run(tmp, c, ctl, pick % json.dumps([{"round": 0, "after": False}, None, {"round": 1, "after": False}]), ui={"roundPick": first})
    assert "runs once, in round 2" in ans.split('<div class="table-row rr')[3]
    while job["state"] == "waiting":
        job = c.continue_job(job["id"], by="the window test") and c.wait(job["id"], 120)
    assert job["state"] == "done"
    rounds = [x for x in c.recipe_runs() if x.get("job") == job["id"]]
    one = run(tmp, c, ctl, "return QA.recipeRunCard(QA.S.server).replace(/\\u00a0/g, ' ');", ui={"roundPick": rounds[0]["id"]})
    rows = one.split('<div class="table-row rr')[1:]
    assert len(rows) == 3 and rows[2].startswith(' once">') and "ran once, after the rounds" in rows[2]
    two = run(tmp, c, ctl, "return QA.recipeRunCard(QA.S.server).replace(/\\u00a0/g, ' ');", ui={"roundPick": rounds[1]["id"]})
    rows = two.split('<div class="table-row rr')[1:]
    assert len(rows) == 3 and rows[0].startswith(' once">') and "ran once, in round 1" in rows[0] and not rows[2].startswith(' once')
    assert ">Done</span>" in two                                                       # every step of the round it was to run ran


def test_an_input_level_in_the_creator_sets_aside_the_entries_it_can_t_take_and_brings_them_back(app):
    """Made the device's input, a level's entries from the rated output (or the same as an output level) are set
    aside, not offered nor sent, with the hint to set Level location to Device output to use a level from its
    rating; made the output again, they are back where they were, the dot and the tick with them. A level with nothing
    else stays the output."""
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    raw = c.recipe("line-solid", raw=True)
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'a.json'); cr.draft.levels.level.default = 'rated-3';"
              " QA.creator.levelField('level', 'side', 'input'); var body = QA.creator.body(cr), view = QA.creator.view(), toast = QA.S.ui.toast && QA.S.ui.toast.text;"
              " QA.creator.levelField('level', 'side', 'output'); return { body: body, view: view, toast: toast, back: QA.creator.body(cr) };")
    lv = ans["body"]["levels"]["level"]
    assert lv["side"] == "input" and [x["id"] for x in lv["choices"]] == ["1v", "0.5v", "2v"] and lv["default"] == "1v"
    assert "To use a level from the device’s rating, set Level location to Device output." in ans["view"]
    assert "Set aside while it is the input, and back when it is the output again: “3 dB under the rated output (Project page)”." in ans["view"]
    assert 'value="rated-3"' not in ans["view"] and "set aside" in ans["toast"]
    assert c.check_recipe(ans["body"])["problem"] is None                              # what is sent is what an input level takes
    back = ans["back"]["levels"]["level"]
    assert back.get("side", "output") == "output" and [x["id"] for x in back["choices"]] == ["1v", "0.5v", "2v", "rated-3"] and back["default"] == "rated-3"
    # two entries, one from the rating, the tick on: the tick goes with it, and comes back
    two = {"name": "Two", "session": {"dut": "device"}, "every": "level",
           "levels": {"level": {"label": "Measurement level", "default": "a", "side": "output", "choices": [
               {"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "r", "label": "The rated output (Project page)", "short": "rated output", "rated": 0}]}},
           "steps": [{"name": "At {level}", "meas": "thd", "base": "defaults", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}]}
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(two) + ", null, 'b.json');"
              " QA.creator.levelField('level', 'side', 'input'); var body = QA.creator.body(cr);"
              " QA.creator.levelField('level', 'side', 'output'); return { body: body, back: QA.creator.body(cr) };")
    assert "every" not in ans["body"] and [x["id"] for x in ans["body"]["levels"]["level"]["choices"]] == ["a"]
    assert ans["back"]["every"] == "level" and [x["id"] for x in ans["back"]["levels"]["level"]["choices"]] == ["a", "r"]
    # nothing but entries from the rating: the level stays the output, and says why
    only = json.loads(json.dumps(two))
    only["levels"]["level"]["choices"] = only["levels"]["level"]["choices"][1:]
    only["levels"]["level"]["default"] = "r"
    del only["every"]
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(only) + ", null, 'c.json');"
              " QA.creator.levelField('level', 'side', 'input'); return { body: QA.creator.body(cr), toast: QA.S.ui.toast && QA.S.ui.toast.text };")
    assert ans["body"]["levels"]["level"]["side"] == "output" and "Every entry of “Measurement level” is taken from the rated output" in ans["toast"]
    # one entry set aside: it comes back, said in the singular
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'e.json'); QA.creator.levelField('level', 'side', 'input'); return QA.S.ui.toast.text;")
    assert ans.startswith("“3 dB under the rated output (Project page)” set aside") and "It comes back when Level location is Device output again" in ans
    # the entries set aside count toward the twelve, so they all come back within it
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'f.json'); QA.creator.levelField('level', 'side', 'input');"
              " for (var i = 0; i < 12; i++) QA.creator.choiceAdd('level'); var n = cr.draft.levels.level.choices.length, toast = QA.S.ui.toast.text;"
              " QA.creator.levelField('level', 'side', 'output'); return { n: n, toast: toast, body: QA.creator.body(cr) };")
    assert ans["n"] == 11 and ans["toast"] == "A level has twelve entries at most, the 1 set aside while it is the input among them."
    assert len(ans["body"]["levels"]["level"]["choices"]) == 12 and c.check_recipe(ans["body"])["problem"] is None
    # an entry held at the same power as another level (the SBAF set's) is set aside too, never refused as a power typed
    # in watts: there is no unit to change
    sbaf = c.recipe("headphone-sbaf", raw=True)
    sbaf["levels"]["level33"]["choices"].insert(0, {"id": "v", "label": "0.2 V", "short": "0.2 V", "volts": 0.2})
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(sbaf) + ", null, 'g.json'); QA.creator.levelField('level33', 'side', 'input');"
              " var body = QA.creator.body(cr), toast = QA.S.ui.toast && QA.S.ui.toast.text; QA.creator.levelField('level33', 'side', 'output');"
              " return { body: body, toast: toast, back: QA.creator.body(cr) };")
    lv = ans["body"]["levels"]["level33"]
    assert lv["side"] == "input" and [x["id"] for x in lv["choices"]] == ["v"] and "watts" not in ans["toast"]
    assert "“Same power as 330 Ω”, “Same voltage as 330 Ω” set aside" in ans["toast"] and "They come back" in ans["toast"]
    assert c.check_recipe(ans["body"])["problem"] is None
    assert [x["id"] for x in ans["back"]["levels"]["level33"]["choices"]] == ["v", "same-power", "same-voltage"]
    # held at the same power as a level that is itself the input: still a power, set aside
    both = json.loads(json.dumps(sbaf))
    both["levels"]["level"] = {"label": "Level into 330 Ω", "default": "a", "side": "input", "choices": [{"id": "a", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}]}
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(both) + ", null, 'h.json'); QA.creator.levelField('level33', 'side', 'input');"
              " return QA.creator.body(cr);")
    assert ans["levels"]["level33"]["side"] == "input" and [x["id"] for x in ans["levels"]["level33"]["choices"]] == ["v", "same-voltage"]
    # the creator's tick counts its entries (a person reads level on the card; entry stays where the list is built)
    assert "Run at all 4 levels in “Measurement level”" in run(tmp, c, ctl, "QA.creator.openImport(" + json.dumps(dict(raw, every="level")) + ", null, 'd.json'); return QA.creator.view();")
    # the hint under it says the rounds go from the lowest level to the highest, as the run takes them (final pass, F6)
    hint = run(tmp, c, ctl, "QA.creator.openImport(" + json.dumps(dict(raw, every="level")) + ", null, 'g.json'); return QA.creator.view();")
    assert "the sequence runs once at each entry above, from the lowest level to the highest, as one job" in hint and ", in order, as one job" not in hint


# -- the Impedance page of a loudspeaker on the jig (its driver's parameters taken out in 0.33.0) ---------------------------
def test_a_loudspeaker_on_the_jig_shows_the_part_s_tiles_and_no_driver_panel(app):
    c, ctl, tmp = app
    c.new_project("Woofer")
    c.connect(demo=True)
    c.set(analyzer={"demoDevice": "Loudspeaker driver", "settle": 0.1})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("imp", wait=True)
    res = c.results("imp")
    names = [f["name"] for f in res["present"]["figures"]]
    assert "|Z| at 1 kHz" in names and "|Z|, lowest" in names and not [n for n in names if "fs" in n or "Qts" in n or "Vas" in n]
    panel = run(tmp, c, ctl, "QA.S.server.view.page = 'imp'; return QA.panels('imp');")
    assert not [k for k in ("mass", "sd", "re") if f'data-set="imp.{k}"' in panel] and "Driver" not in panel
    assert 'data-set="imp.smooth"' in panel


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
    # (changed on purpose: the page is drawn from its run's presentation: a notice, and each step a row saying so)
    p = SF.present("tvf", got)
    n = [x["text"] for x in p["notices"] if x["cause"] == "sweep.points_left_out"]
    assert n and n[0].startswith("Left out of the curve: 1 step (5.02 kHz)"), p["notices"]
    assert sum(1 for fl in p["steps"]["flags"] if "left out" in fl) == 1 and sum(1 for fl in p["steps"]["flags"] if "read again" in fl) == 1
    steps = next(f for f in p["figures"] if f["id"] == "steps")
    assert steps["per"]["LR"]["why"] == "1 left out, 1 read again" and "Settling" not in {d[0] for d in steps["detail"]}
    # a page with no Steps tile shows a tile of its own, only when there is something to say
    d = {"f": [1000, 10000], "db": [-95.0, -90.0], "floor": [-130, -130], "bound": [-125, -125], "driven": [0, 0],
         "at1k": {"hz": 1000, "db": -95.0, "floor": None}, "at10k": {"hz": 10000, "db": -90.0, "floor": None}, "at20k": None,
         "worst": {"hz": 10000, "db": -90.0, "bound": False}, "counted": 2, "boundMax": None, "floorBest": -130}
    xt = {"directions": {"LR": d, "RL": d}, "level": -10, "retaken": [], "missing": [{"f": 5000.0, "dbv": -10.0, "why": "no tone", "driven": "L"}]}
    xt["retaken"], xt["retakenDriven"] = [2000.0, 2000.0], ["L", "R"]
    p = SF.present("xtalk", xt)
    left = [r for r, fl in zip(p["steps"]["rows"], p["steps"]["flags"]) if "left out" in fl]
    assert len(left) == 1 and left[0][0] == "5000.0 Hz" and left[0][-1] == "L→R left out: no tone", left        # its direction
    steps = next(f for f in p["figures"] if f["id"] == "steps")
    assert steps["per"]["LR"]["why"] == "1 left out, 2 read again", steps["per"]
    said = {d[0]: d[1] for d in steps["detail"]}
    assert said["Read again"] == "2 kHz L→R, 2 kHz R→L" and said["Left out"].startswith("5 kHz L→R"), said     # by direction
    xt["missing"], xt["retaken"], xt["retakenDriven"] = [], [], []
    p = SF.present("xtalk", xt)
    assert not any("left out" in fl for fl in p["steps"]["flags"]) and not next(f for f in p["figures"] if f["id"] == "steps")["per"]["LR"]["why"]
    # a level sweep set at the output names a level left out by the output it aimed at, as the server's words do
    c.set(tvl={"settle": None, "floor": "Off", "drive": "Output volts", "fromV": 0.01, "toV": 1.0, "step": 6.0})
    ctl.qa.transport.spoil = [{"hz": 1000.0, "dbv": -28.0, "faults": ["silent", "silent"]}]
    job = c.run("tvl", wait=True)
    got = c.results("tvl")
    miss = got["results"]["missing"]
    out_v = 10 ** (miss[0]["target"] / 20)                                # the output it aimed at, not the generator's dBV
    said = f"{float(f'{out_v * 1000:.3g}'):g} mV"
    assert job["state"] == "done" and len(miss) == 1 and got["results"]["summary"].endswith(f"· 1 point left out ({said}), not judged")
    p = SF.present("tvl", got)
    assert sum(1 for fl in p["steps"]["flags"] if "left out" in fl) == 1


def test_the_creator_shows_and_sets_a_step_s_place_in_a_series_and_an_ask_that_undoes_the_step_before(app):
    """Round three, R3 as revised: a copy of a built-in amplifier recipe keeps its reconnect ask marked as undoing the step
    before, and the creator shows it and can turn it off; a step's place in a run at each entry in turn is set there too,
    and the recipe sent carries both as the app takes them."""
    c, ctl, tmp = app
    bench(c, ctl)
    raw = c.recipe("amp-solid", raw=True)
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'a.json'); cr.draft.name = 'Placed amplifier';"
              " cr.open = 1; var v1 = QA.creator.view(); cr.open = 0; var v0 = QA.creator.view();"
              " QA.creator.stepField(4, 'series', 'first'); QA.creator.stepField(1, 'askAfterPrevious', 'no'); var off = QA.creator.body(cr);"
              " QA.creator.stepField(1, 'askAfterPrevious', 'yes'); QA.creator.stepField(4, 'series', ''); var on = QA.creator.body(cr);"
              " return { v1: v1, v0: v0, off: off, on: on };")
    assert ">Instruction shown</span>" in ans["v1"] and re.search(r'data-cs="askAfterPrevious" data-i="1" data-v="yes" class="on"', ans["v1"])
    assert ">Instruction shown</span>" not in ans["v0"]                       # the first step has none before it
    assert "Position in a run at all levels" in ans["v0"] and "After the last round" in ans["v0"]
    assert ans["off"]["steps"][4]["series"] == "first" and "askAfterPrevious" not in ans["off"]["steps"][1]
    assert ans["on"]["steps"][1]["askAfterPrevious"] is True and "series" not in ans["on"]["steps"][4]
    for body in (ans["off"], ans["on"]):
        chk = c.check_recipe(body)
        assert chk["ok"] is True and chk["problem"] is None, chk["problem"]
    saved = c.save_recipe(ans["off"])
    assert c.recipe(saved["id"], raw=True)["steps"][4]["series"] == "first"


# -- the self-test's shards (python -m app --smoke) ---------------------------------------------------------------------------
PAGES = ["page " + p for p in ("session", "analyzer", "signal", "thd", "fr", "noise", "tvf", "tvl", "xtalk", "zout", "cmrr",
                               "wave", "imd", "maxout", "trend", "pop", "gen", "imp", "wf", "dac", "nmod", "oob", "lowlevel", "jtest", "impulse")]
# The demo sequence's steps as they were when it was split into shards (17 Nov 2026), in its order: a step added to it, or
# renamed, is added here too, and to a shard.
SEQUENCE = [
    "the list of names loaded (app/ui/terms.json): choices and hints are taken from it",
    "what are you testing: every sequence in a pulldown on the welcome screen",
    "a new project from the welcome screen",
    "connect (demo)",
    *PAGES,
    "Level & distortion, once, through the hookup sheet",
    "the spectrum on a linear frequency axis, and back",
    "the harmonics as bars over their table",
    "a harmonic marker and its card",
    "a note on the graph, a PNG of it, then delete the note",
    "zoom the graph by a drag, then Back",
    "the cursor snaps to a peak; two pins and the difference between them",
    "an analysis setting changed: its row in the settings column, the count at the top, its own Undo",
    "settings changed for the next run: their rows, the count, Undo all puts back each of them",
    "waveform view",
    "a limit on another reading: added, failed by asking for gain, marginal, removed",
    "live, Save, Stop",
    "Noise & hum live, then Stop: the readings and the graph stay, said stopped and not saved, and Save adds them to the run history",
    "a diagnostics bundle",
    "Noise & hum, once, averaged",
    "Frequency response, log sweep, all three views",
    "an LTspice simulation over the response: import, show, hide, delete",
    "Frequency response, stepped",
    "Frequency response, noise",
    "stepped frequency sweep",
    "a sweep draws itself as it runs: the curve grows point by point, then the finished result takes its place",
    "the graph’s ranges typed: Axes, four fields, Apply; Back and Reset undo it as they do a drag",
    "stepped level sweep",
    "the level set at the output: volts, a level sweep in volts, watts refused without a load",
    "impedance: the jig on the Project page, unbalanced, a sweep",
    "crosstalk sweep: each channel alone",
    "repeat: the square wave again and again, Stop saves the last pass",
    "signal generator: a square wave for two seconds, then what came back",
    "overload recovery: a burst with a quieter tone after it, read on a loopback",
    "switching transients: the demo thumps while the app listens",
    "frequency sweep from an outside source: the panels listen instead of play, and say when a test file’s tones are too short",
    "wow & flutter: the analyzer’s own tone, swung ±0.1 % at 4 Hz, read back",
    "readings over time: a tone logged for three seconds",
    "a measurement in progress: the graph of the run before is put away, this measurement’s own progress in its place; cancelled, it is back",
    "an attenuator after the outputs: typed on the Signal path page, levels stay the device’s, the hookup asked again, a run reads the device",
    "maximum output: the search for 1 % THD+N",
    "intermodulation: SMPTE at one level, CCIF against level",
    "intermodulation: Three-tone at one level, its three tones and products marked",
    "square and triangle: a period, the edges, the readings",
    "an overlay on the square wave: an earlier run under the one on show",
    "output impedance: the load swap waits for Continue, then the hookup lapses",
    "an overlay on the spectrum",
    "an LTspice transient beside the measured harmonics: ticks on the spectrum, a column in the table",
    "a sequence of your own into two loads: it stops for each, the outputs off, and its card has a row for each step",
    "nothing to tick: Run runs the page; several measurements started from outside run as one job, and a report of them",
    "the report builder: every run, black and white, with the log",
    "Explain, the guide and a topic",
    "the graph taller by its handle, then filling the window, then as it was",
    "theme: light, auto, dark again; a date form; a panel folded and back",
    "every view of every page with a run draws, or says what it needs",
    "save a copy, close, open again from the recent list",
    "the sequence editor from the welcome screen, no project open: a copy of a built-in sequence changed and saved",
    "the overwrite prompt: change the name, or overwrite it",
    "a built-in sequence’s name refused: read-only, change the name",
    "export a sequence to a file and import it again: its name is taken, so the sequence editor asks",
    "a level chosen on the Test sequences page: the steps’ names follow it, and the project saves it",
    "the self-test’s sequences deleted: the lists no longer have them",
    "the analyzer’s own figures from the welcome screen: the card, the sheet, a choice at the prompt, the ending and its readout",
    "all project settings: exported to a file, imported again, the device’s details left alone",
    "a setup saved under a name, a setting changed, the setup applied, then deleted",
    "runs out to a file and back in as copies",
    "a run’s recording as a WAV file; a run with nothing to spare is marked suspect",
    "a run started from outside: the window goes to it, or stays when told to",
    "384 kHz capture: greyed out until this analyzer’s own check has passed, saying why, and refused if asked for",
    "384 kHz capture: its check with nothing playing runs from the Analyzer page; once offered it listens to 192 kHz, refuses to play, and goes back",
    "a raised ceiling: on the Project page, asked about in the hookup check, where the search for maximum output stops",
    "the tone kept between runs: the output light stops it, and so does its setting",
    "sequences: a built-in one run through, a copy changed and run with a question and a note, and deleted",
    "the Test sequences table: a step’s tick, the step that uses its result turned off with it and Undo, each status a word",
    "the bench’s parts: a load with its rating saved, chosen, and a level beyond it refused",
    "readings by hand: three typed and read, the balance, the table, and Finish ends it",
    "a limit curve made by hand: from the run on show, a point changed until it fails, saved, removed",
    "undo and redo of settings; Reset card as one step",
    "what the menu bar is told: the commands that would do nothing, and those in force",
    "typing: 2k, 100 mV and 0 dBu understood; a value refused stays, marked, with its reason",
    "the Guide: searched, browsed, the tutorial and the glossary",
    "the list: Find narrows it by name and by setting; a sequence opens from it",
    "Check: the hookup drawn and confirmed without running anything",
    "the hookup drawn at 300, 380, 640 and 900 px and in the guide: every word 11 px or more, nothing cut",
    "the four arrangements: settings on the right, on the left, above, and the graph first",
    "tiles: one hidden, remembered, and all back",
    "the steps table sorted by a heading, and back",
    "a run analysed again while its recording is read: the state, another page and back answer at once, the page says so in place",
    "runs switched quickly: everything under the run line is the run it names, or nothing",
    "a name for a run: on its card, in the title, and off again",
    "a note on a run, delete it, Undo, delete, restore from the trash, empty it",
    "more than 60 runs: every one still within reach (the strip, the report, the export)",
    "Frequency response, Output & input impedance, Impedance and CMRR, each with a run on show: its cards, their hover lines, every reading, and at 1280 and 1440 wide nothing past its box",
    "every page’s readings, all of them, at the narrowest a tile gets: nothing cut off, every figure a number or a dash",
    # a simulated DAC fed digital codes (23 Nov 2026): its check, Level & distortion from it, and its four pages of its own
    "DAC: device and path, checked on a simulated DAC through its hookup sheet: its verdict line and summary table first, a row a check in its result word, the cards with the maximum input level and the output there, every view drawn",
    "Level & distortion played from the DAC: each card with its stimulus and standing in words, every tone and view drawn",
    "Intermodulation played from the DAC: Three-tone spectrum with its three tones marked, each pair’s spectrum with its two tones",
    "Level & distortion, Noise & hum, Intermodulation and Readings over time at 1280 and 1440 wide, as opened and with their checks and a Detail open: nothing runs past its box",
    "Noise modulation from the DAC, quick: its cards and checks readable, every view of its result drawn",
    "Out-of-band tests from the DAC, quick: its cards and checks readable, every view of its result drawn",
    "Low-level signals from the DAC, quick: its cards and checks readable, every view of its result drawn",
    "J-test & jitter from the DAC, quick: its cards and checks readable, every view drawn, then the analyzer’s outputs the source again",
    "Impulse & step response from a test file, quick: its cards and checks readable, every view of its result drawn",
]
# The steps that watch the clock: their shards run at real time
CLOCKED = ["live, Save, Stop",
           "Noise & hum live, then Stop: the readings and the graph stay, said stopped and not saved, and Save adds them to the run history",
           "a sweep draws itself as it runs: the curve grows point by point, then the finished result takes its place",
           "a measurement in progress: the graph of the run before is put away, this measurement’s own progress in its place; cancelled, it is back",
           "nothing to tick: Run runs the page; several measurements started from outside run as one job, and a report of them"]


def selftest_table(tmp_path: Path) -> dict:
    """selftest.js's sequence and shards as it holds them (?selftest=table), its scripts loaded as the window loads them."""
    src = PAGE + "\n".join((JS / f).read_text(encoding="utf-8") for f in FILES)
    src += ("\nvar URLSearchParams = function (q) { var m = {}; String(q).replace(/^\\?/, '').split('&').forEach(function (kv) {"
            " var i = kv.indexOf('='); if (i > 0) m[kv.slice(0, i)] = kv.slice(i + 1); }); return { get: function (k) { return k in m ? m[k] : null; } }; };"
            "\nlocation.search = '?selftest=table';\n" + (JS / "selftest.js").read_text(encoding="utf-8")
            + "\n;JSON.stringify(window.QA_SELFTEST_TABLE)")
    f = tmp_path / "selftest.js"
    f.write_text(src, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_the_self_test_s_shards_hold_every_step_of_the_sequence_once_in_its_order(tmp_path):
    """python -m app --smoke runs the demo sequence in shards, at once: every step of the sequence is in exactly one shard,
    under its own name, and each shard runs its steps in the sequence's order; the shards are the ones app/__main__.py
    starts, in its order, the steps that watch the clock in shards at real time and the rest sped up; every shard but
    the first (which starts as the sequence does, on the welcome screen) says what it sets up."""
    from app.__main__ import SMOKE_SHARDS
    t = selftest_table(tmp_path)
    assert t["demo"] == SEQUENCE and len(SEQUENCE) == 127        # (Impulse & step response, its page and its run from a test file, since it came; Three-tone's own steps, on the analogue and on a DAC's Intermodulation page, since 0.52.0; the Test sequences table's ticks and statuses, since 0.52.0; a saved run's recording read off the window's path, two steps, since the saved-runs build; the DAC's five pages visited, and run from a simulated DAC, since 23 Nov 2026; the hookup drawn at four widths; Level & distortion read at two widths; the four analogue-only pages read with a run on show, since 0.15.0)
    flat = [n for s in t["shards"] for n in s["steps"]]
    assert sorted(flat) == sorted(SEQUENCE) and len(set(flat)) == len(flat)
    for s in t["shards"]:
        at = [SEQUENCE.index(n) for n in s["steps"]]
        assert at == sorted(at), s["name"]
        assert (s["setup"] is None) == (s["name"] == "start") and not any(n.startswith("set up") for n in s["steps"])
    assert [s["name"] for s in t["shards"]] == list(SMOKE_SHARDS)
    shard_of = {n: s["name"] for s in t["shards"] for n in s["steps"]}
    assert {SMOKE_SHARDS[shard_of[n]] for n in CLOCKED} == {1.0}
    assert all(SMOKE_SHARDS[shard_of[n]] > 1 for n in SEQUENCE if shard_of[n] not in {shard_of[c] for c in CLOCKED})
    # the analyzer's sequence (--smoke-hw) is as it was: one sequence, in one window
    assert t["hw"] == SEQUENCE[:3] + ["connect (QA403)"] + PAGES + ["Level & distortion, listening only (outputs off)", "Noise & hum (outputs off)"] + [
        n for n in SEQUENCE if n.startswith(("the sequence editor from", "the overwrite prompt", "a built-in sequence’s name", "export a sequence",
                                             "a level chosen on the Test sequences", "the self-test’s sequences deleted"))]


def test_a_tone_too_few_bins_up_and_hum_too_coarse_say_why_in_their_tiles(app):
    """20 Hz in an 8k FFT: THD, THD+N and SNR read nothing and the tiles say a larger FFT reads them (THD said 'no
    harmonic above the noise'). Noise & hum at 4096 points: the hum tiles say the bins are too coarse, not that no hum
    line was found."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(thd={"fft": 8192, "freq": 20.0})
    c.run("thd", wait=True)
    c.set(noise={"fft": 4096})
    c.run("noise", wait=True)
    thd, noise = c.results("thd"), c.results("noise")
    assert thd["results"]["channels"]["L"]["harmonicsUnread"] and noise["results"]["channels"]["L"]["humCoarse"]
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; QA.S.results.noise = " + json.dumps(noise)
              + "; return { thd: QA.tiles('thd'), noise: QA.tiles('noise') };")
    assert ans["thd"].count("too low for this FFT size: a larger FFT reads it") >= 3 and "no harmonic above the noise" not in ans["thd"]
    # (changed on purpose: Noise & hum is drawn from its presentation since 0.12.0, its cards in its own words)
    assert "bins too coarse: a larger FFT" in ans["noise"] and "not told apart from the noise: a larger FFT" in ans["noise"] and "no hum line found" not in ans["noise"]
    # Level & distortion at 4096 points with hum: 'THD+N is made of' gives hum and noise together and says why (it said
    # 100 % noise, no hum)
    c.set(thd={"fft": 4096, "freq": 1000.0})
    c.run("thd", wait=True)
    coarse = c.results("thd")
    assert coarse["results"]["channels"]["L"]["made"]["humCoarse"]
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(coarse) + "; return QA.tiles('thd');")
    made = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ans.split('data-tile="thdn_made"')[1].split('data-tile=')[0]))
    assert "hum and noise" in made and "too coarse to tell hum from noise: a larger FFT" in made and "noise 100" not in made


def _steps_tile(html):
    txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    i = txt.find("Steps L R")
    return txt[i:i + 120]


def test_the_steps_tiles_read_the_run_not_the_page_and_plan_as_the_engine_plays(app):
    """A finished sweep's Steps tile said 'Every step settled' (no step was tested) and '2 dB apart · 2 kHz · stops above
    10 %' (the run was 5 dB at 1 kHz with no stop) once the page's settings changed: it took them from the page. Before a
    run it counted tones the engine drops (above 0.45 × the rate) and left averages out of the time."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(tvf={"settle": None, "pts": "1", "floor": "Off"}, tvl={"freq": 1000.0, "step": 5.0, "stopAt": "Off", "floor": "Off", "from": -20.0})
    c.run("tvf", wait=True)
    c.run("tvl", wait=True)
    tvf, tvl = c.results("tvf"), c.results("tvl")
    assert {st["settled"] for st in tvf["results"]["steps"]} == {None}
    c.set(tvf={"settle": 0.05}, tvl={"freq": 2000.0, "step": 2.0, "stopAt": 10})
    # (changed on purpose: the pages are drawn from their run's presentation; the run's own steps in its Steps figure)
    t, lv = SF.figures("tvf", tvf)["Steps"][1], SF.figures("tvl", tvl)["Steps"][1]
    assert t.get("Settling") == "every step read once", t
    assert lv["How it stepped"] == "5 dB apart · 1 kHz", lv
    # the worst THD+N says when the limit's window held no step and the whole sweep is graded
    for ch in tvl["results"]["channels"].values():
        if ch:
            ch["worstTopWindow"] = "the whole sweep"
    assert SF.figures("tvl", tvl)["Worst THD+N"][1]["Over"] == "the whole sweep"
    # before a run: the time the sweep takes, its averages in it (the plan tile is gone with the page's tiles)
    c.set(tvf={"pts": "1", "start": 734.0, "stop": 23488.0, "avg": 1, "settle": None})
    js = "return QA.sweepTime('tvf', QA.settings().tvf, QA.stepPoints(QA.settings().tvf, 'tvf'));"
    one = run(tmp, c, ctl, js)
    c.set(tvf={"avg": 16})
    many = run(tmp, c, ctl, js)
    assert many > 8 * one, (one, many)                                                   # 16 averages: about 16 times as long


def test_the_level_sweep_s_own_limit_in_the_limits_view_names_the_window_its_verdict_graded(app):
    """Audit window-r1-1: with no step from −20 to 0 dBV the verdict grades the whole sweep, but the Limits view named
    the limit 'THD+N from −20 to 0 dBV at most' beside it. It names what the run on show graded, as the verdict does;
    with no run, no window at all."""
    c, ctl, tmp = app
    bench(c, ctl)
    # (0.25.0: the limit is named "Level sweep THD+N limit", the span it is judged on said in the line under it)
    own = lambda html: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.search(r'<div class="hrow own-limit-span">(.*?)</div>', html, re.S).group(1)))  # noqa: E731
    js = "QA.S.server.view.page = 'tvl'; QA.S.results.tvl = %s; return QA.pages.moreLimits('tvl');"
    c.set(tvl={"plan": "Custom", "list": "-60, -45, -30", "freq": 1000.0, "fft": 8192}, limits={"on": True})
    c.run("tvl", wait=True)
    res = c.results("tvl")
    assert res["verdict"]["metric"] == "Worst THD+N, the whole sweep"
    t = own(run(tmp, c, ctl, js % json.dumps(res)))
    assert "Judged on worst THD+N, the whole sweep: at most this." in t and "−20 to 0" not in t, t
    c.set(tvl={"list": "-20, -10"})
    c.run("tvl", wait=True)
    t = own(run(tmp, c, ctl, js % json.dumps(c.results("tvl"))))
    assert "Judged on worst THD+N, −20 to 0 dBV: at most this." in t, t
    t = own(run(tmp, c, ctl, js % "null"))
    assert "Judged on worst THD+N, −20 to 0 dBV: at most this." in t, t


def test_with_one_channel_playing_the_distortion_tiles_say_not_playing_reports_f03(app):
    """reports-04-b9-1: the unplayed channel's THD read '— no harmonic above the noise', its THD+N '— nothing to count in
    the band', SNR and made-of '— no reading', even and odd '— both below the noise': none the reason. They say not
    playing, on Level & distortion and on the Signal generator."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(path={"chan": "Left"}, thd={"fft": 16384}, gen={"fft": 8192, "duration": 1.0})
    for m in ("thd", "gen"):
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
        c.run(m, wait=True)
        if m == "gen":
            # (changed on purpose: the generator's page is drawn from its run's presentation since 0.16.0; the same cases)
            figs = {f["id"]: f for f in c.results("gen")["present"]["figures"]}
            for fid in ("thd", "made", "thdn", "snr", "thdEven", "thdOdd", "thdGroup", "sinad", "enob"):
                assert figs[fid]["per"]["R"]["text"] == "—" and figs[fid]["per"]["R"]["why"] == "not playing", (fid, figs[fid]["per"])
            continue
        ans = run(tmp, c, ctl, "QA.S.results." + m + " = " + json.dumps(c.results(m)) + "; return QA.tiles('" + m + "');")
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ans))
        for name in ("THD", "THD+N breakdown", "THD+N", "SNR", "Even, odd and group", "SINAD and ENOB"):
            i = text.find(" " + name + " L ")
            assert i >= 0, (m, name, text)
            assert re.match(r" R — not playing", text[text.find(" R ", i):]), (m, name, text[i:i + 160])
        for words in ("no harmonic above the noise", "nothing to count in the band", "even and odd below the noise", "— bits"):
            assert "R — " + words not in text, (m, words)


def test_with_one_channel_playing_the_polarity_and_match_tiles_say_not_playing(app):
    """channels-2: the silent input's polarity read 'Inverted · the two channels differ' and the match -154 dB."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(path={"chan": "Left"}, thd={"fft": 16384})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("thd", wait=True)
    thd = c.results("thd")
    assert thd["results"]["match"] is None and thd["results"]["channels"]["R"]["polarity"] is None
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; return QA.tiles('thd');")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ans))
    text = text[text.find("All results of the run"):] if "All results of the run" in text else text   # the tiles in their order
    pol = text[text.find("Polarity"):text.find("Gain and phase")]
    assert "R — not playing" in pol and "differ" not in pol and "Inverted" not in pol
    mt = text[text.find("Gain matching"):text.find("Crosstalk", text.find("Gain matching"))]
    assert "R−L — no reading Needs both channels playing" in mt and "dB +" not in mt


def test_the_polarity_tile_gives_the_delay_caveat_for_an_inverted_channel(app):
    """channels2-6: one tone can't tell an inversion from a delay of half a cycle, yet the tile gave its 'no delay'
    caveat only under Unclear."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(thd={"fft": 8192, "xtalk": "Off"})
    c.run("thd", wait=True)
    thd = c.results("thd")
    r = thd["results"]
    assert r["tone"]["channels"] == "LR"
    r["channels"]["L"].update(phase=-177.8, polarity="inverted")
    r["channels"]["R"].update(phase=2.3, polarity="same")
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; return QA.tiles('thd');")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ans))
    text = text[text.find("All results of the run"):] if "All results of the run" in text else text   # the tiles in their order
    pol = text[text.find("Polarity"):text.find("Gain and phase")]
    assert "L Inverted" in pol and "R Normal" in pol
    assert "Assumes the device adds no delay of its own (half a cycle at 1 kHz is 500 µs)" in pol, pol


def test_in_live_mode_with_both_channels_playing_the_crosstalk_tile_says_live_doesn_t_measure_it(app):
    """channels2-21: in live mode, both channels playing, the Crosstalk tile said 'Needs both channels playing'."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(thd={"fft": 8192, "xtalk": "Off"})
    c.run("thd", wait=True)
    thd = c.results("thd")
    r = thd["results"]
    assert r["tone"]["channels"] == "LR"
    r["live"] = {"seq": 1, "index": 0, "averaged": 1, "of": 1, "segment": 1, "peakBlocks": 1}
    r["crosstalk"] = None
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; return QA.tiles('thd');")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ans))
    i = text.find("Crosstalk L→R")
    xt = text[i:i + 200]
    assert "Needs both channels playing" not in xt and "L→R — not measured in continuous mode" in xt and "Not measured in continuous mode" in xt, xt


def test_the_maximum_against_frequency_graph_words_each_point_by_its_bound(app):
    """loads2-11: points the compression backstop stopped (at most a figure) read 'more than' on the cursor, and the chip
    said the output 'got at least that far'; a point over the target at every level is no maximum at all."""
    c, ctl, tmp = app
    bench(c, ctl)

    def pt(f, w, reached=True, why=None, bound="eq"):
        x = {"reached": reached, "dbv": 10 * math.log10(w * 8.0), "volts": math.sqrt(w * 8.0), "watts": w, "genDbv": -9.3, "gain": 19.6, "bound": bound}
        if why:
            x["why"] = why
        return {"f": f, "played": f, "L": dict(x), "R": dict(x)}
    pts = [pt(4000.0, 1.328), pt(5000.0, 1.326), pt(6300.0, 1.265), pt(8000.0, 2.099, False, "compression", "le"),
           pt(10000.0, 1.935, False, "compression", "le"), pt(12500.0, 0.5, False, "over the target at every level tried", "none")]
    ch = dict(pts[0]["L"], hz=4000.0, refHz=4000.0, bandwidth={"lo": {"hz": 4000.0, "beyond": True}, "hi": {"hz": 6300.0, "beyond": True, "unknown": True}})
    res = {"target": 1, "metric": "THD+N", "freq": 4000.0, "loadOhms": 8.0, "channelsPlayed": "LR", "channels": {"L": dict(ch), "R": dict(ch)},
           "steps": [], "points": pts, "checks": [], "mode": "Across frequency"}
    ans = run(tmp, c, ctl, "QA.S.results.maxout = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'maxout';"
              " document.getElementById('plot').clientWidth = 0; QA.graph.render('maxout'); var M = QA.graph.model();"
              " var seen = {}, out = []; for (var i = 0; i <= 400; i++) { var k = M.cursor(i / 400).parts.map(function (p) { return p.t; }).join(' || ');"
              " if (!seen[k]) { seen[k] = 1; out.push(k); } }"
              " return { chip: M.chip, cursor: out, faint: M.series.filter(function (s) { return s.alpha; }).map(function (s) { return s.pts.length; }) };")
    words = " ## ".join(ans["cursor"])
    assert "L at most 2.099 W" in words and "more than 2.099" not in words, words
    over = [k for k in ans["cursor"] if "over the target" in k]
    assert over and all("W" not in k and "dBV" not in k for k in over), words
    assert "at least that far" not in ans["chip"] and "at most that" in ans["chip"] and "over the target at every level" in ans["chip"], ans["chip"]
    assert ans["faint"] == [2, 2]                                       # the over-at-every-level point isn't drawn


def test_the_wow_and_flutter_quote_it_as_hint_follows_the_peak_and_the_average(app):
    """The hint under Weighting standard said 'the two-sigma peak' whatever Peak detector chose, and 'Weighted, RMS.' for NAB and
    JIS, which quote the weighted average."""
    c, ctl, tmp = app

    def hint(peak, std):
        c.set(wf={"peak": peak, "standard": std})
        p = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", run(tmp, c, ctl, "return QA.panels('wf');")))
        return p[p.find("Weighting standard"):][:200]
    seen = {k: hint(*k) for k in (("2σ (95th percentile)", "IEC/DIN"), ("Highest peak", "IEC/DIN"), ("Highest peak", "Unweighted"),
                                  ("2 × standard deviation", "IEC/DIN"), ("Quasi-peak meter (IEC 60386 Method 2)", "Unweighted"))}
    for k, words in zip(seen, ("Weighted two-sigma peak", "Weighted highest peak", "Unweighted highest peak", "Weighted peak, twice the standard deviation",
                               "Unweighted peak, the quasi-peak meter’s maximum")):
        assert words in seen[k], (k, seen[k])
    for std in ("NAB", "JIS"):
        h = hint("Highest peak", std)
        assert "Weighted average" in h and "Weighted RMS" not in h and "peak" not in h.split("Graph")[0]


def test_the_wave_and_generator_hints_give_the_frequency_played(app):
    """The square's hint said 'Plays 1500.0 Hz' where acquire plays 1497.07 Hz (off a short-period bin); AM at 1 Hz on
    an 8k block plays 5.86 Hz; the Interburst attenuation control lacked the 35 dB the ANSI check asks for."""
    from qa403 import signals
    c, ctl, tmp = app
    c.set(wave={"freq": 1500.0, "fft": 16384}, gen={"signal": "AM", "modHz": 1.0, "fft": 8192})
    ans = run(tmp, c, ctl, "return { w: QA.panels('wave'), g: QA.panels('gen'), bc: [QA.binCentred(3000, 48000, 16384), QA.binCentred(6000, 96000, 16384), QA.binCentred(997, 48000, 32768)], run: QA.pages.runLine('gen') };")
    assert ans["bc"] == pytest.approx([signals.bin_centred(3000, 48000, 16384), signals.bin_centred(6000, 96000, 16384), signals.bin_centred(997, 48000, 32768)])
    assert "Plays 1497.1 Hz" in ans["w"] and "Plays 1500.0 Hz" not in ans["w"] and "511 whole periods in each block" in ans["w"]
    assert "⚠ Plays 5.859 Hz, because the modulation makes a whole number of cycles in the FFT block" in ans["g"] and "AM at 5.9 Hz" in ans["run"]
    c.set(gen={"signal": "Burst", "down": 35})
    assert re.search(r'<button[^>]*class="on"[^>]*data-v="35"|<button[^>]*data-v="35"[^>]*class="on"|<option value="35" selected', run(tmp, c, ctl, "return QA.panels('gen');"))
    c.set(gen={"signal": "Sine", "phaseR": 90.0})
    g = run(tmp, c, ctl, "return QA.panels('gen');")
    assert "The right channel leads by 90°" in g and "nearest sample" not in g


def test_the_play_for_hint_says_how_long_the_generator_really_plays(app):
    """time2-15: the hint said 'Play for 0:03, without a break' where a 131072 block plays whole blocks, the lead-in and
    the output queued ahead of the inputs: 5.86 s (tests/test_gen.py measures it on the simulated analyzer). time2-16:
    the second of two tones is named as it plays, on a bin."""
    import re
    c, ctl, tmp = app
    c.set(analyzer={"settle": 0.1}, gen={"signal": "Sine", "duration": 3.0, "fft": 131072, "avg": 1})
    ans = run(tmp, c, ctl, "return { g: QA.panels('gen'), run: QA.pages.runLine('gen'), est: QA.estimate('gen') };")
    # (0.52.0: the whole time named the play time wherever it is said, the generator duration named as what it is)
    said = float(re.search(r"Plays for about ([0-9.]+)\ss", ans["g"]).group(1))
    assert said == pytest.approx(5.86, abs=0.1) and "0:03, without a break" not in ans["g"]
    assert f"play time about {said:.2f} s (whole blocks)" in ans["run"] and ans["est"] > said
    c.set(gen={"avg": 4, "duration": 1.0})
    said = float(re.search(r"Plays for about ([0-9.]+)\ss", run(tmp, c, ctl, "return QA.panels('gen');")).group(1))
    assert said > 4 * 131072 / 48000                                 # (four whole blocks measured, whatever the duration asked)
    c.set(gen={"signal": "Two tones", "freq": 100.0, "f2": 150.0, "fft": 4096, "avg": 1})
    ans = run(tmp, c, ctl, "return { g: QA.panels('gen'), run: QA.pages.runLine('gen') };")
    assert "Plays 152.3 Hz" in ans["g"] and "152.3 Hz" in ans["run"] and "150 Hz" not in ans["run"]


def test_the_square_waves_period_view_scales_the_stimulus_by_the_flat_tops_gain(app):
    """The window's One period view scaled the dashed stimulus by the output's peak to peak (1.72 x for a 36 % overshoot)."""
    import numpy as np

    from app import engine as E
    from app import settings as ST
    from app import wave as W
    c, ctl, tmp = app
    fs, n, f0, z = 192000, 65536, 8000.0, 0.3
    k = 171
    blk = W.stimulus_block("Square", k, n, fs, 1.0)
    fk = np.maximum(np.fft.rfftfreq(n, 1 / fs), 1e-9)
    H = f0 ** 2 / (f0 ** 2 - fk ** 2 + 2j * z * f0 * fk)
    H[0] = 0
    arr = np.tile(np.fft.irfft(np.fft.rfft(blk) * H, n), (2, 1)).astype(np.float32)
    r = W.analyse(E.Raw("wave", fs, {"L": arr, "R": arr, "stim": blk.astype(np.float32)},
                        {"shape": "Square", "f": k * fs / n, "k": k, "vpp": 2.0, "channels": "LR", "drive": None, "input_range": 0,
                         "overloaded": False, "out_wiring": "unbalanced", "in_wiring": "unbalanced", "load_ohms": 0}), ST.defaults())
    c.set(wave={"view": "One period"})
    m = run(tmp, c, ctl, "QA.S.results.wave = { results: " + json.dumps(r) + " }; QA.S.server.view.page = 'wave';"
                    " try { QA.graph.render('wave'); } catch (e) {} return QA.graph.model();")      # no canvas here: the model is made first
    dashed = [s for s in m["series"] if s.get("dash")][0]
    top = max(p[1] for p in dashed["pts"])
    assert r["channels"]["L"]["overshootPct"] > 30
    assert top == pytest.approx(r["graph"]["stimScale"] * max(r["graph"]["stim"]), rel=1e-3) and top < 0.8 * max(r["graph"]["L"])


def test_the_ceiling_is_shown_as_a_peak_and_the_load_rating_hint_says_what_is_kept(app):
    """safety-r1-6: the Analyzer and Signal path pages' Ceiling row and the Project page's ceiling hint state the ceiling
    as the peak it is counted at, not as RMS (a square at the 0 dBV ceiling plays 1.35 V RMS); safety-r1-1: the load's
    rating hint says what the app does with it."""
    c, ctl, tmp = app
    ctl.new_project("Ceiling words")
    for top, peak, dbv in ((0, "1.414 V peak", "0.0"), (6, "2.822 V peak", "+6.0")):
        c.set(session={"ceiling": top})
        ans = run(tmp, c, ctl, "return { an: QA.panels('analyzer'), pa: QA.panels('path'), se: QA.panels('session') };")
        for k, v in ans.items():
            assert "V RMS at the device" not in v and "dBV at the device (" not in v, (top, k)
        said = f"The analyzer’s outputs play no signal past {peak} at the device (the peak of a {dbv} dBV sine)"
        assert (f"⚠ {said}, raised for this project on its Project page" if top else said) in ans["an"].replace("\u00a0", " "), (top, dbv)
    assert ("⚠ The analyzer’s outputs play no signal past 2.822 V peak at the device (the peak of a +6 dBV sine). Above 0 dBV the app goes only where it "
            "has measured the gain first: a level set at the device’s output, or the Maximum output search.") in ans["se"].replace("\u00a0", " ")
    c.set(session={"ceiling": 0, "dut": "device", "device": "Amp", "load": 8, "loadWatts": 1})
    se = run(tmp, c, ctl, "return QA.panels('session');")
    # (what each way of setting a level meets, under the setting; the engine reports one past the rating by more than 0.1 dB)
    assert ("A level set at the output above 2.83 V RMS is refused. A sweep stops before a step that would exceed it, or right after one that does. "
            "A level set at the generator that exceeds it by more than 0.1 dB shows in red after the run.") in se.replace("\u00a0", " ")
    topic = HELP["topics"]["load_rating"]["paras"][1]
    assert "A sweep or a search for maximum output stops before a step it expects to pass the rating, or after the first step that does" in topic
    assert "Sweeps stop short" not in se


def window_js_async(tmp_path: Path, body: str, state: dict, schema: dict, ui: dict | None = None, pre: str = ""):
    """As window_js, for a body that awaits: it ends by calling done(answer), which prints the answer once the promise
    jobs have run (osascript runs them after the script), and that is what comes back. `pre` runs before the scripts
    load (to stand in for something they take hold of as they load, such as the page's listeners)."""
    src = PAGE + pre + "\n" + "\n".join((JS / f).read_text(encoding="utf-8") for f in FILES)
    src += ("\n;(function () { QA.S.server = " + json.dumps(state) + "; QA.S.help = " + json.dumps(HELP) + "; QA.S.schema = " + json.dumps(schema)
            + "; Object.assign(QA.S.ui, " + json.dumps(ui or {}) + "); QA.S.results = QA.S.results || {};"
            + " var done = function (a) { console.log('ANSWER ' + JSON.stringify(a)); };"
            + " (async function () {\n" + body + "\n})().catch(function (e) { console.log('ANSWER ' + JSON.stringify({ thrown: String(e) })); }); return ''; })()")
    f = tmp_path / "window_async.js"
    f.write_text(src, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    line = [x for x in p.stderr.splitlines() if x.startswith("ANSWER ")]
    assert line, p.stderr[-2000:]
    return json.loads(line[-1][7:])


def test_the_hookup_sheet_sends_the_key_of_the_checks_it_showed_and_asks_again_when_the_hookup_changed(app):
    """api2-2: the window's confirmation named no hookup, so checks ticked for one were recorded for whatever the hookup
    was when they arrived. The sheet keeps the key of the checks it shows and sends it; refused 409 hookup_changed, it
    stays open with the checks as they now are, unticked."""
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A line stage")
    c.connect(demo=True)
    st = ctl.state()
    assert not st["hookup"]["confirmed"]
    before = st["hookup"]
    after = dict(before, key=before["key"] + "|pad 20", checks=before["checks"] + ["An attenuator of 20 dB is between each output and the device."])
    ans = window_js_async(tmp, """
      var sent = [], reads = 0, H = [%s, %s];
      QA.get = function (p) { reads += 1; return Promise.resolve(JSON.parse(JSON.stringify(H[reads > 1 ? 1 : 0]))); };
      QA.post = function (p, b) { sent.push([p, b]); var e = new Error('The hookup changed: read GET /hookup.'); e.code = 'hookup_changed'; e.detail = { say: 'The hookup changed (the attenuator).' }; return Promise.reject(e); };
      await QA.actions['single']();
      var opened = { key: QA.S.ui.sheet.key, n: QA.S.ui.sheet.checks.length };
      QA.S.ui.sheet.checks = QA.S.ui.sheet.checks.map(function () { return true; });
      await QA.actions['hookup-confirm']();
      var sh = QA.S.ui.sheet;
      done({ opened: opened, sent: sent, open: !!sh, key: sh && sh.key, ticks: sh && sh.checks, toast: QA.S.ui.toast && QA.S.ui.toast.text });""" % (json.dumps(before), json.dumps(after)),
        st, c.schema())
    assert ans["opened"] == {"key": before["key"], "n": len(before["checks"])}, ans
    assert ans["sent"] == [["/api/v1/hookup/confirm", {"checks": [True] * len(before["checks"]), "key": before["key"], "by": "the window"}]]
    assert ans["open"] and ans["key"] == after["key"] and ans["ticks"] == [False] * len(after["checks"]), ans
    assert ans["toast"] == "The hookup changed (the attenuator)."            # the app's own sentence for the window


# -- runs laid on the graph: in the run on show's units, every data line, or said why not ---------------------------------
def _laid(tmp, c, ctl, page, main, ovs, extra=""):
    """The window's graph for `page` showing `main` ({runId, results, ...}) with the runs in `ovs` ({id: results}) laid
    on it: each series' colour, width, size and reach, what the model left off, and the graph's head."""
    body = ("QA.S.results[" + json.dumps(page) + "] = " + json.dumps(main) + "; QA.S.server.view.page = " + json.dumps(page) + ";"
            + " QA.S.server.current = QA.S.server.current || {}; QA.S.server.current[" + json.dumps(page) + "] = " + json.dumps(main.get("runId")) + ";"
            + " QA.S.overlayData = {}; QA.S.server.overlays[" + json.dumps(page) + "] = " + json.dumps(list(ovs)) + ";")
    for oid, res in ovs.items():
        body += ("QA.S.overlayData[" + json.dumps(oid) + "] = { key: 'k', page: " + json.dumps(page) + ", id: " + json.dumps(oid)
                 + ", created: '2026-11-18T10:00:00', res: " + json.dumps(res) + " };")
    body += extra + """
      QA.report = function (where, e) { throw e; };                     // a graph that fails says why here
      document.getElementById('plot').clientWidth = 0; QA.graph.render(""" + json.dumps(page) + """); var M = QA.graph.model();
      return { xUnit: M.xUnit, yUnit: M.yUnit, left: M.ovLeftOut || [], head: document.getElementById('graphHead').innerHTML,
        series: M.series.map(function (s) {
          var p = (s.pts || []).filter(function (q) { return q[1] !== null && isFinite(q[1]); });
          var ys = p.map(function (q) { return q[1]; }), xs = p.map(function (q) { return q[0]; });
          return { color: s.color, type: s.type, n: p.length, ymax: ys.length ? Math.max.apply(null, ys) : null, xmax: xs.length ? Math.max.apply(null, xs) : null };
        }) };"""
    return run(tmp, c, ctl, body)


def _ov(ans):
    return [s for s in ans["series"] if s["color"].startswith("--ov")]


def test_a_run_laid_on_the_waveform_or_hum_is_drawn_in_the_unit_of_the_run_on_show(app):
    """reports2-1 (the window): a 1.42 V tone laid on a 141 mV one was drawn as ±1.42 on the mV axis, and 3 mV of hum
    on a 0.3 mV run as ±4.26 on the µV axis: each run's own unit, unconverted."""
    import copy
    import math
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(thd={"fft": 8192, "view": "Waveform", "level": 0.0})
    c.run("thd", wait=True)
    loud = c.results("thd")
    c.set(thd={"level": -20.0})
    c.run("thd", wait=True)
    quiet = c.results("thd")
    peak = max(abs(v) for v in loud["results"]["graph"]["waveform"]["L"])
    assert 1.3 < peak < 1.5
    ans = _laid(tmp, c, ctl, "thd", quiet, {loud["runId"]: loud["results"]})
    assert ans["yUnit"] == "mV" and len(_ov(ans)) == 2
    assert all(s["ymax"] == pytest.approx(1000 * max(loud["results"]["graph"]["waveform"][ch]), rel=1e-6) for s, ch in zip(_ov(ans), ("R", "L")))
    # the other way round: the quiet run on the volts axis, at about 0.14
    ans = _laid(tmp, c, ctl, "thd", loud, {quiet["runId"]: quiet["results"]})
    assert ans["yUnit"] == "V" and all(0.12 < s["ymax"] < 0.16 for s in _ov(ans))
    # the transfer curve: ppm of the peak for a small departure, % for a larger one
    tr = loud["results"]["graph"]["transfer"]
    big = copy.deepcopy(loud["results"])
    for ch in ("L", "R"):
        for h in ("up", "down"):
            big["graph"]["transfer"][ch][h] = [0.2 * math.sin(i / 7.0) for i in range(len(tr["x"]))]
    c.set(thd={"view": "Transfer"})
    ans = _laid(tmp, c, ctl, "thd", loud, {"r0089": big})
    # both halves of each channel, the coming-down one as well as the going-up one (only the going-up one before)
    assert ans["yUnit"] == "ppm of the peak" and len(_ov(ans)) == 4
    assert all(s["ymax"] == pytest.approx(1e4 * max(big["graph"]["transfer"]["L"]["up"]), rel=1e-6) for s in _ov(ans))
    # Hum: 3 mV RMS laid on 0.3 mV RMS, on the µV axis at about 4243 (each run its own unit before: 4.24)
    c.set(noise={"fft": 8192, "view": "Hum"})
    c.run("noise", wait=True)
    base = c.results("noise")
    w = base["results"]["graph"]["mains"]
    n, dt = len(w["L"]), w["dt"]

    def hum(rms, rid):
        r = copy.deepcopy(base)
        for ch in ("L", "R"):
            r["results"]["graph"]["mains"][ch] = [rms * math.sqrt(2) * math.sin(2 * math.pi * 60 * i * dt) for i in range(n)]
        r["runId"] = rid
        return r
    small, big = hum(0.3e-3, "r0090"), hum(3e-3, "r0091")
    ans = _laid(tmp, c, ctl, "noise", small, {"r0091": big["results"]})
    assert ans["yUnit"] == "µV" and len(_ov(ans)) == 2 and all(4100 < s["ymax"] < 4250 for s in _ov(ans))
    ans = _laid(tmp, c, ctl, "noise", big, {"r0090": small["results"]})
    assert ans["yUnit"] == "mV" and all(0.41 < s["ymax"] < 0.425 for s in _ov(ans))
    assert ans["left"] == [] and "nothing to draw" not in ans["head"]


def test_readings_over_time_laid_on_another_keep_their_time_and_the_balance_is_laid_on_too(app):
    """reports2-1 (the window): a 320 s run (drawn in minutes) laid on a 120 s one ended at x = 5.33 on the seconds axis;
    the Balance view's line (the accent's colour) was never laid on at all; a run that can't be put on the same axis
    is named in the legend with why it isn't drawn, not drawn wrongly or silently left off."""
    import copy
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(trend={"duration": 40.0, "every": 10, "fft": 8192})
    c.run("trend", wait=True)
    base = c.results("trend")
    t = base["results"]["graph"]["t"]

    def lasting(sec, rid):
        r = copy.deepcopy(base)
        r["results"]["graph"]["t"] = [v * sec / t[-1] for v in t]
        r["runId"] = rid
        return r
    short, long_ = lasting(120.0, "r0090"), lasting(320.0, "r0091")
    ans = _laid(tmp, c, ctl, "trend", short, {"r0091": long_["results"]})
    assert ans["xUnit"] == "seconds" and _ov(ans) and all(s["xmax"] == pytest.approx(320.0) for s in _ov(ans))
    ans = _laid(tmp, c, ctl, "trend", long_, {"r0090": short["results"]})
    assert ans["xUnit"] == "minutes" and _ov(ans) and all(s["xmax"] == pytest.approx(2.0) for s in _ov(ans))
    # Balance: one line, right less left, laid on as one more series
    c.set(trend={"show": "Balance"})
    alone = _laid(tmp, c, ctl, "trend", short, {})
    ans = _laid(tmp, c, ctl, "trend", short, {"r0091": long_["results"]})
    assert len(ans["series"]) == len(alone["series"]) + 1 and len(_ov(ans)) == 1 and _ov(ans)[0]["xmax"] == pytest.approx(320.0)
    # a run by hand, against what was stepped: not on a time axis; its legend entry says why it isn't drawn
    c.set(trend={"show": "Level"})
    hand = copy.deepcopy(long_["results"])
    hand["hand"] = {"what": "Volume", "numeric": True, "labels": [str(i) for i in range(len(t))]}
    ans = _laid(tmp, c, ctl, "trend", short, {"r0092": hand})
    assert _ov(ans) == [] and ans["left"] == [{"id": "r0092", "why": "against Volume, not seconds"}]
    assert "r0092" in ans["head"] and "· nothing to draw in this view: against Volume, not seconds" in ans["head"]


def test_the_whole_recording_of_a_pop_run_is_laid_on_as_its_outline(app):
    """reports2-1 (the window): the Whole recording view draws each channel as an outline of thinner lines, which the
    overlay never took (only lines as wide as a channel's usual one were): the legend named a run the graph didn't show."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(pop={"duration": 2.0, "view": "Whole recording"})
    c.run("pop", wait=True)
    main = c.results("pop")
    alone = _laid(tmp, c, ctl, "pop", main, {})
    ans = _laid(tmp, c, ctl, "pop", main, {"r0090": main["results"]})
    mine = [s for s in alone["series"] if s["color"] in ("--trace-l", "--trace-r")]
    assert len(mine) == 4 and len(_ov(ans)) == 4 and ans["left"] == []
    assert sorted(s["ymax"] for s in _ov(ans)) == pytest.approx(sorted(s["ymax"] for s in mine))


def test_per_root_hertz_runs_laid_on_the_spectrum_read_as_the_run_on_show_whatever_their_fft(app):
    """reports2-24: with Spectral density on, the run on show is drawn from each column's power mean with its own
    bandwidth taken off; runs laid on it were drawn from each column's loudest bin with the run on show's bandwidth, so
    the same noise read 2.3 dB higher, or 7.4 dB at another FFT size. Now each is drawn as the run on show is, with its
    own bandwidth, and its cursor figure is the same."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"fft": 32768, "avg": 8, "density": "On", "view": "Spectrum"})
    c.run("noise", wait=True)
    a = c.results("noise")
    c.set(noise={"fft": 8192})
    c.run("noise", wait=True)
    b = c.results("noise")
    c.set(noise={"fft": 32768})
    c.run("noise", wait=True)
    main = c.results("noise")
    assert b["results"]["densityOffsetDb"] < a["results"]["densityOffsetDb"] - 5           # the two FFT sizes' bandwidths differ
    ans = run(tmp, c, ctl, "QA.S.results.noise = " + json.dumps(main) + "; QA.S.server.view.page = 'noise';"
              + " QA.S.server.current = QA.S.server.current || {}; QA.S.server.current.noise = " + json.dumps(main["runId"]) + ";"
              + " QA.S.server.overlays.noise = " + json.dumps([a["runId"], b["runId"]]) + "; QA.S.overlayData = {};"
              + "".join("QA.S.overlayData[" + json.dumps(r["runId"]) + "] = { key: 'k', page: 'noise', id: " + json.dumps(r["runId"]) + ", res: " + json.dumps(r["results"]) + " };" for r in (a, b))
              + """
      QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('noise'); var M = QA.graph.model();
      function med(v) { v = v.filter(function (x) { return isFinite(x); }).sort(function (p, q) { return p - q; }); return v[Math.floor(v.length / 2)]; }
      var cur = M.cursor(M.x.map(3000));
      return { unit: M.yUnit, left: M.ovLeftOut || [], cursor: cur.parts.map(function (p) { return p.t; }), series: M.series.map(function (s) {
        return { color: s.color, type: s.type, med: s.pts ? med(s.pts.filter(function (p) { return p[0] >= 1000 && p[0] <= 10000; }).map(function (p) { return p[1]; })) : null }; }) };""")
    assert ans["unit"] == "dBV/√Hz" and ans["left"] == []
    mine = [s["med"] for s in ans["series"] if s["color"] in ("--trace-l", "--trace-r")]
    laid = [s for s in ans["series"] if s["color"].startswith("--ov")]
    assert len(mine) == 2 and len(laid) == 4 and all(s["type"] == "line" for s in laid)
    assert all(abs(s["med"] - mine[0]) < 0.5 for s in laid), (mine, laid)
    # the cursor reads each run laid on it the same way: within a dB or two of the run on show's mean there
    figs = {k: float(v.replace("−", "-")) for k, v in (re.match(r"(.*?) ([−-]?\d[\d.]*)", p).groups() for p in ans["cursor"][1:])}
    assert all(abs(figs[r["runId"] + " " + ch] - figs[ch]) < 3 for r in (a, b) for ch in ("L", "R")), figs
    # a run kept without its bandwidth can't be put per root hertz: left off the graph and the cursor, and said so
    old = dict(b["results"])
    old.pop("densityOffsetDb")
    ans = _laid(tmp, c, ctl, "noise", main, {b["runId"]: old})
    assert _ov(ans) == [] and ans["left"] == [{"id": b["runId"], "why": "no density in this run"}]
    assert "· nothing to draw in this view: no density in this run" in ans["head"]


def test_the_hum_tiles_say_the_mains_reads_at_the_other_nominal_not_no_hum(app):
    """tones2-1: with 50 Hz hum on a project at 60 the Hum and hiss tile said 'no hum found' and the Largest hum line
    'at 60 Hz'; and THD+N's make-up was all noise. Where the result says the mains reads at the other nominal, the
    tiles say that, and a dash. tones-01-b6-2: a mains read at 50.6 Hz is named by its nominal, 50 Hz (what Mains can
    be set to, as the check says), not "51 Hz"."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"fft": 32768}, thd={"fft": 32768, "xtalk": "Off"})
    c.run("noise", wait=True)
    c.run("thd", wait=True)
    noise, thd = c.results("noise"), c.results("thd")
    for ch in noise["results"]["channels"].values():
        ch.update(hum=None, hiss=None, humShare=None, humKind=None, humLines=[], lines=[], biggestLine=None, humOther=50.6)
    for ch in thd["results"]["channels"].values():
        ch["made"] = {"thd": None, "humNoise": -80.0, "hum": None, "noise": None, "share": {"thd": 0.0, "humNoise": 1.0, "hum": None, "noise": None},
                      "most": "humNoise", "humLines": [], "humKind": None, "humCoarse": False, "humOther": 50.6, "mains": 60.0}
    ans = run(tmp, c, ctl, "QA.S.results.noise = " + json.dumps(noise) + "; QA.S.results.thd = " + json.dumps(thd)
              + "; return { noise: QA.tiles('noise'), thd: QA.tiles('thd') };")
    # (changed on purpose: Noise & hum is drawn from its run's presentation since 0.12.0, made by the server: its words
    # for this case are held by tests/test_present_pages.py)
    assert "hum and noise " not in ans["thd"] and "The mains reads 50 Hz, not the project’s 60: hum is given with the noise" in ans["thd"]
    assert "100" in ans["thd"] and "noise 100" not in ans["thd"]


def _film_nav(tmp, c, ctl, loaded):
    """The film strip of Level & distortion and the navigator, with the results in `loaded` ({page: GET /results}) as the
    window fetched them for today's settings; each card's text and the navigator's items, tags stripped."""
    body = "QA.S.server.view.page = 'thd';" + "".join(
        f"QA.S.results.{m} = {json.dumps(r)}; QA.S.resultsKey.{m} = QA.resultsKey(QA.S.server, '{m}');" for m, r in loaded.items())
    ans = run(tmp, c, ctl, body + " return { film: QA.pages.film('thd'), nav: QA.pages.nav() };")
    strip = lambda h: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).replace("&amp;", "&").strip()      # noqa: E731
    cards = re.findall(r'<div class="fcard.*?</div></div>', ans["film"], re.S)
    items = {m.group(1): strip(m.group(2)) for m in re.finditer(r'<button type="button" class="nav-item[^>]*data-page="(\w+)"[^>]*>(.*?)</button>', ans["nav"], re.S)}
    return [(strip(x), x) for x in cards], items


def test_the_run_on_show_s_card_and_the_navigator_grade_it_as_the_page_does(app):
    # C2: the card marked Shown and the navigator's Pass or Fail follow the page; the other cards say they are as measured
    # (changed on purpose, 0.44.0: the page shows the verdict saved with the run, today's limits only when a regrade is
    # asked; every other card keeps the saved verdict, the navigator says the page's)
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(analyzer={"demoDevice": "Line stage"}, thd={"fft": 16384, "level": 0.0})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.set(limits={"on": True, "thd": -100.0})              # graded with limits on, so the runs list keeps its verdict
    c.run("noise", wait=True)
    c.run("thd", wait=True)
    first = ctl.current["thd"]
    # (i) the THD+N limit moved to -50 dB: the run saved FAIL against -100, and the page shows that until a regrade
    c.set(limits={"thd": -50.0})
    res = c.results("thd")
    assert res["verdict"]["pass"] is False and res["gradedNow"] is False and [r for r in c.runs() if r["id"] == first][0]["verdict"] is False
    cards, nav = _film_nav(tmp, c, ctl, {"thd": res})
    assert "Shown" in cards[0][0] and "FAIL" in cards[0][0] and "PASS" not in cards[0][0], cards[0][0]
    assert nav["thd"].endswith("Fail"), nav["thd"]
    res = c.request("POST", "/api/v1/results/thd/analysis", {"mode": "as measured", "regrade": True, "run": first})
    assert res["verdict"]["pass"] is True and res["gradedNow"] is True
    cards, nav = _film_nav(tmp, c, ctl, {"thd": res})
    # (changed on purpose, 0.52.0, G-b: no reader sees two verdicts of one run: regraded on its page, the run on show's
    # card and the navigator say the page's verdict, the card that it was graded against today's limits)
    assert "PASS" in cards[0][0] and "FAIL" not in cards[0][0], cards[0][0]
    assert "Graded against today’s limits" in cards[0][1], cards[0][1]
    assert nav["thd"].endswith("Pass"), nav["thd"]
    res = c.request("POST", "/api/v1/results/thd/analysis", {"mode": "as measured", "regrade": False, "run": first})
    # (iv) noise's limit moved since its run on show, its results not loaded: its saved verdict all the same
    c.set(limits={"noise": -40.0})
    _, nav = _film_nav(tmp, c, ctl, {"thd": res})
    saved = [r for r in c.runs() if r["id"] == ctl.current["noise"]][0]["verdict"]
    assert nav["noise"].endswith("Pass" if saved else "Fail"), nav["noise"]
    # (ii) A-weighting and a 400 Hz to 20 kHz band: the card holds the page's line, not the one kept with the run (since
    # the figures-and-drawing build the line is made from the page's cards, its presentation's headline)
    c.set(thd={"weight": "A", "band": "Custom", "lo": 400.0, "hi": 20000.0})
    res = c.results("thd")
    kept = [r for r in c.runs() if r["id"] == first][0]["summary"]
    assert res["results"]["summary"] != kept
    cards, _ = _film_nav(tmp, c, ctl, {"thd": res})
    parts = res["present"]["headline"]["parts"][:2]           # (a line a reading, as the page shows its cards)
    assert parts and all(x["text"] in cards[0][0] for x in parts) and kept not in cards[0][0], (parts, cards[0][0])
    assert 'title="As the page shows it now' in cards[0][1]
    # (iii) after a second run, the first run's card is as measured, and says so
    c.run("thd", wait=True)
    cards, _ = _film_nav(tmp, c, ctl, {"thd": c.results("thd")})
    old = [x for x in cards if first in x[0]][0]
    assert 'title="As measured: ' in old[1] and 'title="As the page shows it now' not in old[1]


def test_with_limits_turned_off_an_earlier_card_keeps_its_verdict_as_measured_and_the_help_says_so(app):
    """Audit consistency-02-b6-2: two Level & distortion runs kept failing with limits on, then Limits turned off. The
    page, its tiles and the navigator say no Pass or Fail; the run on show's card neither; the earlier card keeps the FAIL
    it was given, said as measured against the limits then. The help says the same in both places it speaks of it."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(analyzer={"demoDevice": "Line stage"}, thd={"fft": 16384, "level": 0.0})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.set(limits={"on": True, "thd": -100.0})
    c.run("thd", wait=True)
    first = ctl.current["thd"]
    c.run("thd", wait=True)
    c.set(limits={"on": False})
    res = c.results("thd")
    # (changed on purpose, 0.44.0: the run on show and its card show the verdict saved with it, Limits off now or not)
    assert res["verdict"]["limitsOn"] is True and res["verdict"]["pass"] is False and res["gradedNow"] is False
    cards, nav = _film_nav(tmp, c, ctl, {"thd": res})
    shown = [x for x in cards if "Shown" in x[0]][0]
    old = [x for x in cards if first in x[0]][0]
    assert "FAIL" in shown[0] and "PASS" not in shown[0], shown[0]
    assert re.search(r'<span class="fv fail" title="As measured, against the limits then">FAIL</span>', old[1]), old[1]
    assert nav["thd"].endswith("Fail"), nav["thd"]                     # (the navigator too, Limits off now: the fix round)
    limits = " ".join(HELP["topics"]["limits"]["paras"])
    film = " ".join(HELP["topics"]["film"]["paras"])
    assert "A run’s Pass or Fail is the one saved when it was measured, against the limits then; a run saved with Limits off has none. Its page, its card in the run history and a report show that one." in limits
    assert "its Pass or Fail when limits are on" not in film                   # read as: only while Limits are on now
    assert "Each card’s Pass or Fail is the one saved with its run (see Limits)" in film


def test_the_navigator_gives_no_verdict_kept_with_a_run_after_a_change_to_what_its_page_analyses_with(app):
    """Audit consistency-02-b6-1: Noise & hum kept passing at -40 dBV with the user weighting curve flat; the curve raised
    80 dB fails it on its page. With another page on view the navigator gave the kept Pass; it says neither now."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(analyzer={"demoDevice": "Line stage"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.set_weighting(points=[[10, 0.0], [100000, 0.0]], name="Flat")
    c.set(noise={"weight": "User", "fft": 8192}, limits={"on": True, "noise": -40.0})
    c.run("noise", wait=True)
    _, nav = _film_nav(tmp, c, ctl, {})
    assert nav["noise"].endswith("Pass"), nav["noise"]
    c.set_weighting(points=[[10, 80.0], [100000, 80.0]], name="Flat +80")
    assert c.results("noise")["verdict"]["pass"] is False and [r for r in c.runs() if r["meas"] == "noise"][-1]["verdict"] is True
    # (changed on purpose, 0.44.0: the navigator gives the verdict saved with the run; its page, recalculated, says so)
    _, nav = _film_nav(tmp, c, ctl, {})
    assert nav["noise"].endswith("Pass"), nav["noise"]
    _, nav = _film_nav(tmp, c, ctl, {"noise": c.results("noise")})
    assert nav["noise"].endswith("Pass") and c.results("noise")["analysis"] == "analysed again", nav["noise"]


def test_runs_side_by_side_say_each_is_analysed_as_the_page_is_set_and_a_run_given_as_measured_says_so(app):
    """consistency2-3: the table head said nothing of how its columns were analysed while they were taken as measured."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"fft": 8192})
    first = c.run("noise", wait=True)["runIds"][-1]
    c.run("noise", wait=True)
    c.overlays("noise", [first])
    t = c.compare("noise")
    t["runs"][0]["note"] = "As measured: analysed and graded on 19 Nov 2026 10:00, with the analysis settings and limits then in force"
    out = run(tmp, c, ctl, "QA.S.server.view.page = 'noise'; QA.S.compare.noise = { t: " + json.dumps(t) + " }; return QA.pages.compare('noise');")
    head = re.sub(r"<[^>]+>", " ", re.search(r'<div class="card-head">.*?</div>', out, re.S).group(0))
    # (changed on purpose: "this run", 0.17.1; each run named by its id, 0.46.0)
    assert f"then this run, {t['runs'][1]['id']}, each recalculated with the page’s current settings" in head
    assert f"change: {t['runs'][1]['id']} minus {t['runs'][0]['id']}" in head
    assert f"L · {t['runs'][0]['label']} (as measured)" in out and f"L · {t['runs'][1]['label']} (as measured)" not in out
    assert "the analysis settings and limits then in force" in out                 # the note, on its column's head


def _foots(html):
    """Each tile's label and foot, as text: {label: foot}."""
    out = {}
    for t in re.split(r'<div class="tile(?=[ "])', html)[1:]:
        lab = re.search(r'<div class="tile-head"><span>(.*?)<button', t)
        ft = re.search(r'<div class="tfoot">(.*?)</div>', t)
        if lab:
            out[re.sub(r'<[^>]+>', '', lab.group(1))] = ft.group(1) if ft else ""      # the title up to its (i), as words
    return out


def test_with_an_external_gain_every_other_level_tile_says_it_is_at_the_analyzer_s_inputs(app):
    """Audit consistency2-5: External gain is taken off the Level (or Noise) tile and the graph only. The other level
    tiles on the page print dBV and volts at the analyzer's inputs, beside an input-referred figure in the same unit;
    with a gain typed, each says where it is, and with none, none does."""
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A line stage")
    c.set(analyzer={"settle": 0.1, "demoDevice": "Line stage"}, thd={"fft": 16384, "xtalk": "Off"}, noise={"fft": 16384})
    c.connect(demo=True)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("thd", wait=True)
    c.run("noise", wait=True)
    AT = "at the analyzer’s inputs"
    THD = ("Residual levels", "Peak asymmetry", "Wideband level", "Out-of-band noise")
    # (changed on purpose: Noise & hum's cards since 0.12.0 say it in their Detail: tests/test_present_pages.py)
    body = "QA.S.results.thd = %s; QA.S.results.noise = %s; return { thd: QA.tiles('thd'), noise: QA.tiles('noise') };"
    c.set(thd={"extGain": 20.0}, noise={"extGain": 20.0})
    ans = run(tmp, c, ctl, body % (json.dumps(c.results("thd")), json.dumps(c.results("noise"))))
    ft = _foots(ans["thd"])
    for k in THD:
        assert AT in ft[k], (k, ft[k])
    assert "input-referred" in ft["RMS level"] and AT not in ft["RMS level"]
    tables = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(c.results("thd")) + "; return QA.pages.harmonics('thd');")
    assert "dBV " + AT in tables
    c.set(thd={"extGain": 0.0}, noise={"extGain": 0.0})
    ans = run(tmp, c, ctl, body % (json.dumps(c.results("thd")), json.dumps(c.results("noise"))))
    assert AT not in ans["thd"]
    assert AT not in run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(c.results("thd")) + "; return QA.pages.harmonics('thd');")


def _xtalk_dir(f, db, floor, bound):
    return {"f": f, "db": db, "floor": floor, "bound": bound, "driven": [0] * len(f), "at1k": None, "at10k": None, "at20k": None,
            "worst": None, "counted": sum(v is not None for v in db), "boundMax": None, "floorBest": None, "unheard": [], "lone": [], "hum": [], "mainsOther": []}


def _xtalk_cursor(tmp, c, ctl, res, hzs):
    # (with the rows the program gives the table, app.present_sweeps.xtalk_rows, as its presentation carries them: the
    # cursor reads them once the graph is drawn)
    from app import present_sweeps as SW
    al = SW._xtalk_table(res, None)["align"]
    return run(tmp, c, ctl, "QA.S.results.xtalk = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'xtalk';"
               " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('xtalk');"
               " QA.present.of = function (pg) { return pg === 'xtalk' ? { steps: { align: " + json.dumps(al) + " } } : null; };"
               " var M = QA.graph.model(); return " + json.dumps(hzs) + ".map(function (hz) { return M.cursor(M.x.map(hz)).parts.map(function (p) { return p.t; }).join(' | ').replace(/\u2212/g, '-').replace(/\u2009/g, ' '); });")


def test_the_crosstalk_cursor_gives_an_uncounted_tone_s_bound_and_reads_each_direction_at_its_own_tones(app):
    """channels2-10: with nothing counted the cursor said 'below the noise, < -148 dB' (the floor) where the result's
    bound (and the tiles) is -139 dB, under a -141 dB leak; and with a tone left out of L→R only, it read R→L at L→R's
    index, one tone early from the gap on. Now each direction is read at its own nearest tone, and a bound is the bound,
    rounded outward."""
    c, ctl, tmp = app
    f = [100.0, 1000.0, 10000.0]
    flat = _xtalk_dir(f, [None] * 3, [-148.0, -148.0, -145.1], [-139.0, -139.0, -136.0])
    out = _xtalk_cursor(tmp, c, ctl, {"directions": {"LR": flat, "RL": flat}, "method": "Stepped"}, [1000, 10000])
    assert out[0] == "1.000 kHz | L→R below the noise, < -139 dB | R→L below the noise, < -139 dB", out
    assert out[1] == "10.00 kHz | L→R below the noise, < -136 dB | R→L below the noise, < -136 dB", out
    rl_f = [82.03, 158.2, 339.84, 1259.77, 19998.05]
    lr = _xtalk_dir([82.03, 339.84, 1259.77, 19998.05], [-91.5, -79.4, -68.0, -58.4], [-140.0] * 4, [-131.0] * 4)
    rl = _xtalk_dir(rl_f, [-121.54, -115.82, -109.49, -98.04, -88.34], [-140.0] * 5, [-131.0] * 5)
    out = _xtalk_cursor(tmp, c, ctl, {"directions": {"LR": lr, "RL": rl}, "method": "Stepped"}, [339.84, 1259.77, 19998.05, 158.2])
    assert out[0] == "339.8 Hz | L→R -79.4 dB | R→L -109.5 dB", out
    assert out[1] == "1.260 kHz | L→R -68.0 dB | R→L -98.0 dB", out
    assert out[2] == "20.00 kHz | L→R -58.4 dB | R→L -88.3 dB", out
    # a tone one direction alone read is its own row, as the table has it (app.present_sweeps.xtalk_rows): the cursor
    # reads that row, never the other direction's neighbouring tone
    assert out[3] == "158.2 Hz | R→L -115.8 dB", out



def test_the_crosstalk_and_cmrr_cursors_print_a_near_floor_reading_in_whole_db_and_round_a_cmrr_bound_down(app):
    """channels2-15-again, gate-b8-n4, channels-08-b8-1: a reading under 17 dB over its floor (dp 0) is whole dB on the
    tiles, readings and report, but both graph cursors printed it to 0.1 dB ('L→R -136.4 dB', 'L 70.4 dB'); and the CMRR
    cursor rounded an uncounted tone's bound to the nearest dB ('more than 111 dB' over a 110.6 dB bound) where the tile
    says '>110'. Now each takes the tone's dp, and the bound is rounded down."""
    c, ctl, tmp = app
    f = [100.0, 1000.0]
    d = dict(_xtalk_dir(f, [-136.38, -98.04], [-150.0, -150.0], [-140.0, -140.0]), dp=[0, 1])
    out = _xtalk_cursor(tmp, c, ctl, {"directions": {"LR": d, "RL": d}, "method": "Stepped"}, [100, 1000])
    assert out[0] == "100.0 Hz | L→R -136 dB | R→L -136 dB", out
    assert out[1] == "1.000 kHz | L→R -98.0 dB | R→L -98.0 dB", out
    g = {"cmrr": [70.37, None, 81.24], "floor": [58.0, 110.6, 60.0], "gainDiff": [0.0] * 3, "gainCm": [-70.4, None, -81.2], "dp": [0, None, 1],
         "cmrrBalanced": [70.37, None, 81.24], "cmrrPlus": None, "cmrrMinus": None, "hum": [], "mainsOther": []}
    cm = {"channelsPlayed": "L", "graph": {"f": [1000.0, 2000.0, 4000.0], "L": g, "R": None},
          "channels": {"L": {"worst": {"db": 70.37, "hz": 1000.0, "bound": False, "dp": 0}, "floorWorst": 58.0, "counted": 2,
                             "at60": None, "at50": None, "at20k": None, "at10k": None,
                             "at1k": {"hz": 1000, "db": 70.37, "floor": None, "tones": [1000.0, 2000.0], "dp": 0}}, "R": None}}
    cur = run(tmp, c, ctl, "QA.S.results.cmrr = { results: " + json.dumps(cm) + " }; QA.S.server.view.page = 'cmrr';"
              " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('cmrr');"
              " var M = QA.graph.model(); return [1000, 2000, 4000].map(function (hz) { return M.cursor(M.x.map(hz)).parts.map(function (p) { return p.t; }).join(' | ').replace(/\u2212/g, '-'); });")
    assert cur[0].startswith("1.000 kHz | L 70 dB ·"), cur
    assert cur[1].startswith("2.000 kHz | L more than 110 dB ·"), cur
    assert cur[2].startswith("4.000 kHz | L 81.2 dB ·"), cur

def _fr_res(L, R):
    f = [100.0 * 1.25 ** k for k in range(36)]
    ch = lambda g, ph: {"f": f, "gain": [g(x) for x in f], "phase": [ph(x) for x in f], "gd": [0.0] * len(f), "pd": [0.0] * len(f), "coh": [1.0] * len(f)}
    return {"graph": {"L": ch(*L), "R": ch(*R)}, "channelsPlayed": "LR", "method": "Log sweep", "level": -10.0, "smoothing": "None",
            "sweeps": 1, "refHz": 1000, "channels": {}}


def test_a_run_laid_on_the_response_with_l_hidden_draws_and_reads_only_its_r_named_by_channel(app):
    """channels2-20: with L hidden, a frequency response's overlaid run still drew its L curve, and the cursor gave that
    hidden L (0.000 dB) named only by the run. Now an overlay draws and reads the channels on show, each named."""
    c, ctl, tmp = app
    res = _fr_res((lambda x: 0.0, lambda x: 0.0), (lambda x: -6.819 if x > 5000 else 0.0, lambda x: -112.66))
    body = ("QA.S.results.fr = { runId: 'r0002', results: " + json.dumps(res) + " }; QA.S.server.view.page = 'fr'; QA.S.server.overlays.fr = ['r0001'];"
            " QA.S.overlayData = { r0001: { key: 'k', page: 'fr', id: 'r0001', res: " + json.dumps(res) + " } };"
            " QA.S.server.settings.fr.view = 'Gain'; QA.S.server.settings.fr.ref = 'Generator';"
            " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); var M = QA.graph.model();"
            " return { parts: M.cursor(M.x.map(10000)).parts.map(function (p) { return p.t.replace(/\u2212/g, '-'); }),"
            " curves: M.series.filter(function (s) { return s.type === 'line' && s.pts.length > 30; }).length };")
    hid = run(tmp, c, ctl, body, ui={"showL": False, "showR": True})
    assert hid["curves"] == 2, hid
    assert hid["parts"][1:] == ["R -6.819 dB", "r0001 R -6.819 dB"], hid
    both = run(tmp, c, ctl, body, ui={"showL": True, "showR": True})
    assert both["curves"] == 4 and "r0001 L 0.000 dB" in both["parts"] and "r0001 R -6.819 dB" in both["parts"], both


def test_a_spectrum_laid_on_the_graph_is_read_by_channel_and_with_l_hidden_reads_its_r(app):
    """channels2-20 (the spectrum's cursor): an overlaid run was read from its L column alone, named only by the run,
    whichever channels were on show."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"fft": 8192, "avg": 1})
    c.run("noise", wait=True)
    main = c.results("noise")
    ov = json.loads(json.dumps(main["results"]))
    sp = ov["graph"]["spectrum"]
    sp["Lmx"] = [v - 300 for v in sp["Lmx"]]                     # the overlay's L 30 dB under its R: told apart
    sp["Rmx"] = [v + 0 for v in sp["Rmx"]]
    body = ("QA.S.results.noise = " + json.dumps(main) + "; QA.S.server.view.page = 'noise'; QA.S.server.overlays.noise = ['r0099'];"
            " QA.S.overlayData = { r0099: { key: 'k', page: 'noise', id: 'r0099', res: " + json.dumps(ov) + " } }; QA.S.ui.snap = false;"
            " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('noise'); var M = QA.graph.model();"
            " var cu = M.cursor(M.x.map(3000)); return cu.parts.map(function (p) { return p.t.replace(/\u2212/g, '-'); });")
    parts = run(tmp, c, ctl, body, ui={"showL": False, "showR": True})
    mine = [p for p in parts if p.startswith("R ")]
    laid = [p for p in parts if p.startswith("r0099")]
    assert len(mine) == 1 and len(laid) == 1 and laid[0].startswith("r0099 R "), parts
    assert laid[0].split(" ")[2] == mine[0].split(" ")[1], parts         # the same run's R column: the same figure


def test_a_stepped_run_laid_on_the_graph_with_l_hidden_draws_only_its_r(app):
    """channels-07 (the stepped graphs): an overlaid run's L line was drawn with L hidden."""
    c, ctl, tmp = app
    steps = [{"f": f, "L": {"thdn": -90.0, "thd": -95.0, "level": -10.0}, "R": {"thdn": -80.0, "thd": -85.0, "level": -10.0}} for f in (100.0, 1000.0, 10000.0)]
    res = {"steps": steps, "channelsPlayed": "LR", "level": -10.0}
    body = ("QA.S.results.tvf = { runId: 'r0002', results: " + json.dumps(res) + " }; QA.S.server.view.page = 'tvf'; QA.S.server.overlays.tvf = ['r0001'];"
            " QA.S.overlayData = { r0001: { key: 'k', page: 'tvf', id: 'r0001', res: " + json.dumps(res) + " } }; QA.S.server.settings.tvf.show = 'THD+N';"
            " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('tvf'); var M = QA.graph.model();"
            " return M.series.filter(function (s) { return /--ov/.test(s.color); }).map(function (s) { return s.pts.map(function (p) { return p[1]; }); });")
    hid = run(tmp, c, ctl, body, ui={"showL": False, "showR": True})
    assert hid == [[-80.0, -80.0, -80.0]], hid
    both = run(tmp, c, ctl, body, ui={"showL": True, "showR": True})
    assert sorted(both) == [[-90.0, -90.0, -90.0], [-80.0, -80.0, -80.0]], both


def test_impedance_tiles_print_a_negative_r_in_ohms_and_l_or_c_without_exponents(app):
    # a negative R went to the milliohm branch ("-1.894e+4 mΩ"); QA.si rounded 0.9998 µF to "1e+03 nF"
    c, ctl, tmp = app
    # (the part's figures: tests/test_present_analog.py, its page drawn from its run's presentation since 0.15.0)
    assert run(tmp, c, ctl, "return [QA.si(9.998e-07, 'F'), QA.si(0.9996, 'H'), QA.si(-4.7e-11, 'F'), QA.si(0, 'J')];") == ["1 µF", "1 H", "−47 pF", "0 J"]


def test_a_stepped_response_on_the_right_channel_alone_counts_its_tones_in_the_chip(app):
    """response2-10: the chip counted the left channel's points, and a stepped run keeps points only for the channel
    that played: 'Stepped: 0 tones' over twelve dots."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(path={"chan": "Right"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.set(fr={"method": "Stepped", "ppo": "1", "level": -10.0, "range": 6})
    c.run("fr", wait=True)
    got = c.results("fr")
    assert len(got["results"]["graph"]["R"]["f"]) == 12
    body = """QA.S.results.fr = %s; QA.S.server.view.page = 'fr'; QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); return QA.graph.model().chip;"""
    chip = run(tmp, c, ctl, body % json.dumps(got), ui={"view": "Gain"})
    assert chip.startswith("Stepped: 12 tones"), chip


def test_the_time_views_words_name_each_traces_own_time_zero(app):
    """Each trace's time views count from where its own response arrives: L over R's from where the device answers
    (how far after the signal reaches IN R, said), each channel's against the generator from its own arrival, their
    timing against each other said as a figure. Before, one zero served both channels (the earlier's) and L over R's
    cancelled, and the words claimed 'where the response arrives' of traces that didn't."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(fr={"ref": "Right input", "level": -10.0, "range": 6})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("fr", wait=True)
    got = c.results("fr")
    res = got["results"]
    assert res["reference"] == "Right input" and res["graph"].get("ir")
    C = res["channels"]
    assert C["L"]["irZeroMs"] is None and C["L"]["irDeviceMs"] is not None and C["R"]["irZeroMs"] is not None
    body = """QA.S.results.fr = %s; QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = '%s'; QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); var M = QA.graph.model(); return { hint: M.hint, chip: M.chip };"""
    words = lambda view: run(tmp, c, ctl, body % (json.dumps(got), view))
    C["L"]["irDeviceMs"], C["R"]["irDeviceMs"] = 2.0, 0.0              # a device 2 ms late, the right input on time
    for view in ("Impulse", "Step"):
        hint = words(view)["hint"]
        assert hint.startswith("from the log sweep · time 0 where each response arrives (L over R 2.00 ms after the signal reaches IN R)"), hint
        assert "L: L over R" in hint and "analyzer’s own delay" not in hint, hint
    C["L"]["irDeviceMs"] = None                                        # L over R's own delay not found: from IN R, said
    hint = words("Impulse")["hint"]
    assert "L over R: time 0 where the signal reaches IN R" in hint and "each response" not in hint, hint
    # against the generator, L 2 ms after R: each from its own arrival, the difference said
    res["reference"] = "Generator"
    C["L"]["irDeviceMs"], C["L"]["irZeroMs"] = 2.0, C["R"]["irZeroMs"] + 2.0
    hint = words("Step")["hint"]
    assert hint.startswith("from the log sweep · time 0 where each response arrives (L 2.00 ms after the analyzer’s own delay)"), hint
    assert "L’s arrives 2.00 ms after R’s" in hint and "IN R" not in hint, hint
    # a run kept before the zeros were per channel: one zero, the earlier input's, said so
    for ch in C.values():
        ch.pop("irZeroMs"), ch.pop("irDeviceMs")
    res["irZeroMs"], res["irDeviceMs"] = 0.965, 0.0
    hint = words("Impulse")["hint"]
    assert hint == "from the log sweep · time 0 where the earlier input’s response arrives", hint


def test_a_stepped_response_whose_tones_clipped_says_so_in_the_chip(app):
    """response-04: when the first tone clipped the graph was empty and its chip read 'Stepped: 0 tones, dots at
    each'; with one of 16 clipped it read '15 tones'. The chip counts the tones drawn against those played, and why."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(fr={"method": "Stepped", "ppo": "1", "level": -10.0, "range": 6})
    c.run("fr", wait=True)
    got = c.results("fr")
    res = got["results"]
    n = len(res["graph"]["L"]["f"])
    assert res["tonesPlayed"] == n and res["tonesClipped"] == 0
    body = """QA.S.results.fr = %s; QA.S.server.view.page = 'fr'; QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); return QA.graph.model().chip;"""
    chip = lambda: run(tmp, c, ctl, body % json.dumps(got), ui={"view": "Gain"})
    assert chip().startswith("Stepped: %d tones, dots at each" % n)
    res["tonesPlayed"], res["tonesClipped"] = n + 1, 1                 # one more played, and it clipped
    assert chip().startswith("Stepped: %d of %d tones drawn (1 clipped the input), dots at each" % (n, n + 1))
    for c_ in ("L", "R"):                                              # the first tone clipped: nothing drawn
        for k in ("f", "gain", "phase", "gd", "pd"):
            res["graph"][c_][k] = []
    res["tonesPlayed"], res["tonesClipped"] = 1, 1
    assert chip().startswith("Stepped: none of 1 tone drawn (it clipped the input)"), chip()


# -- times left that the window counts down itself --------------------------------------------------------------------------
COUNTDOWN = """
  var T = 1000000, timers = [], ends = 0;
  QA.nowMs = function () { return T; };
  setTimeout = function (f, ms) { timers.push({ f: f, ms: ms }); return timers.length; };
  QA.render = function () {};
  QA.onCountdownEnd = function () { ends++; };
  var row = function () { var m = /Settling after the rate change: (\\d+)\\ss to go/.exec(QA.panels('analyzer').replace(/<[^>]+>/g, '')); return m ? +m[1] : null; };
  var live = function () { var m = /waiting (\\d+) s for the clock/.exec(QA.pages.runLine(QA.S.server.live.measurement)); return m ? +m[1] : null; };
  // what the window's timer does when it comes: the time it was set for passes, then its function runs
  var tick = function () { var t = timers.shift(); if (!t) return false; T += t.ms; t.f(); return true; };
"""


def _settling(ctl, secs):
    """The demo analyzer as though its rate had just changed, with `secs` to wait (the demo itself doesn't wait)."""
    import time
    ctl.qa.relock_s = secs
    ctl.qa.rate_changed_at = time.monotonic() + 0.04          # the status rounds to 0.1 s: it reads `secs` for a moment


def test_the_clock_row_counts_down_and_goes_at_zero_asking_for_the_state(app):
    """The owner, 19 Nov 2026: 'Settling after the rate change: 45 s to go' stood still and then went. The window counts
    it down from when the state came, once a second, and asks for the state again at zero."""
    c, ctl, tmp = app
    bench(c, ctl)
    _settling(ctl, 45)
    st = ctl.state()
    assert st["analyzer"]["clockSettling"] == 45.0
    ans = window_js(tmp, COUNTDOWN + """
      var seen = [row()];
      while (seen.length < 60 && tick()) seen.push(row());
      return { seen: seen, ends: ends, left: timers.length };""", st, c.schema())
    seen = ans["seen"]
    assert seen[:4] == [45, 44, 43, 42]
    assert [x for x in seen if x is not None] == list(range(45, 0, -1))   # every second, none skipped or repeated
    assert seen[-1] is None and ans["ends"] == 1 and ans["left"] == 0     # gone at zero, the state asked for once, no more ticks


def test_a_new_state_restarts_the_countdown_from_its_own_figure_and_nothing_ticks_without_one(app):
    c, ctl, tmp = app
    bench(c, ctl)
    _settling(ctl, 45)
    st = ctl.state()
    ans = window_js(tmp, COUNTDOWN + """
      var a = row(); tick(); row(); tick(); var b = row();     // (each tick's draw sets the next)
      // a new state arrives with 30 s left (as main.js's onState notes it): the row starts again from 30
      QA.S.server = JSON.parse(JSON.stringify(QA.S.server)); QA.S.server.analyzer.clockSettling = 30; QA.stateAt = QA.nowMs();
      var c = row(); timers = []; QA.countdownTick(false); var d0 = row(); tick(); var d = row();
      // and one with the clock settled: no row, and no timer set
      QA.S.server.analyzer.clockSettling = 0; QA.stateAt = QA.nowMs(); timers = []; QA.countdownTick(false);
      var e = row();
      return { a: a, b: b, c: c, d0: d0, d: d, e: e, timers: timers.length };""", st, c.schema())
    assert (ans["a"], ans["b"], ans["c"], ans["d0"], ans["d"]) == (45, 43, 30, 30, 29)
    assert ans["e"] is None and ans["timers"] == 0


def test_continuous_mode_is_not_said_to_have_stopped_while_the_outputs_are_on(app):
    """An error in the analysis alone leaves the stream and its tone going (the status's outputOn, which the pill shows): the
    banner says so, and what turns the tone off. With the outputs off it says that continuous mode stopped, and why."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["live"] = {"measurement": "thd", "id": "x", "running": False, "seq": 3, "error": "analysis failed: no block.", "averaged": 1, "of": 4, "blocks": 3,
                  "dropped": 0, "underruns": 0, "toneOn": True, "clockSettling": None, "probing": None, "drive": None,
                  "starting": False, "recording": None, "glitches": []}
    ans = window_js(tmp, """
      QA.S.server.view.page = 'thd'; var a = QA.S.server.analyzer, out = {};
      a.outputOn = '1.000 kHz at 0 dBV'; out.on = QA.pages.banners(); a.outputOn = null; out.off = QA.pages.banners(); return out;""", st, c.schema())
    said = "Continuous mode cannot calculate its readings: analysis failed: no block. The tone is still playing. Click Stop to turn it off."
    assert f">{said}</span>" in ans["on"] and "Continuous mode stopped" not in ans["on"], ans["on"]
    assert ">Continuous mode stopped: analysis failed: no block.</span>" in ans["off"] and "still playing" not in ans["off"], ans["off"]


def test_the_live_line_counts_the_clock_down_too(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["live"] = {"measurement": "thd", "id": "x", "running": True, "seq": 1, "error": None, "averaged": 0, "of": 4, "blocks": 0,
                  "dropped": 0, "underruns": 0, "toneOn": True, "clockSettling": 20.0, "probing": None, "drive": None,
                  "starting": False, "recording": None, "glitches": []}
    ans = window_js(tmp, COUNTDOWN + """
      QA.S.server.view.page = 'thd';
      var seen = [live()]; for (var i = 0; i < 3; i++) { tick(); seen.push(live()); }
      while (tick()) live();
      return { seen: seen, after: live(), ends: ends };""", st, c.schema())
    assert ans["seen"] == [20, 19, 18, 17] and ans["after"] is None and ans["ends"] == 1


def test_each_adaptive_view_has_the_same_units_in_the_window_and_in_the_png_and_a_zoom_from_the_window_holds_its_trace(app):
    """reports2-12: the window picks a waveform's, residual's, hum's and square wave's units by the signal's size (mV for
    a -20 dBV tone, ms for a 100 Hz period) and sends its zoom box and keeps its notes in them; the PNG drew the
    waveform always in V, the noise always in µV and the square wave always in µs, so a ±100 mV zoom left a flat line on
    a V axis, a ±0.5 mV zoom of the noise held none of its trace, and a 2.5 to 7.5 ms zoom of a period held 2 points."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.figure
    import numpy as np
    from app import plots as P
    c, ctl, tmp = app
    bench(c, ctl)

    def both(page, view):
        got = c.results(page)
        ans = _laid(tmp, c, ctl, page, got, {})
        fig = matplotlib.figure.Figure()
        ax = fig.add_subplot(111)
        P.draw(ax, page, got["results"], ctl.settings)
        return got, ans, P._unit_key(ax.get_xlabel()), P._unit_key(ax.get_ylabel())

    seen = {}
    for level, unit in ((-20.0, "mV"), (0.0, "V")):
        c.set(thd={"fft": 8192, "view": "Waveform", "level": level})
        c.run("thd", wait=True)
        for view in ("Waveform", "Residual"):
            c.set(thd={"view": view})
            got, ans, xu, yu = both("thd", view)
            assert (ans["xUnit"], ans["yUnit"]) == (xu, yu), (level, view, ans["yUnit"], yu)
            seen[(level, view)] = yu
    assert seen[(-20.0, "Waveform")] == "mV" and seen[(0.0, "Waveform")] == "V"
    c.set(noise={"fft": 8192, "view": "Waveform"})
    c.run("noise", wait=True)
    for view in ("Waveform", "Hum"):
        c.set(noise={"view": view})
        got, ans, xu, yu = both("noise", view)
        assert (ans["xUnit"], ans["yUnit"]) == (xu, yu), (view, ans["yUnit"], yu)
    for freq, unit in ((100.0, "ms"), (1000.0, "µs")):
        c.set(wave={"fft": 16384, "freq": freq, "vpp": 1.0, "view": "One period"})
        c.run("wave", wait=True)
        for view in ("One period", "Rising edge"):
            c.set(wave={"view": view})
            got, ans, xu, yu = both("wave", view)
            assert (ans["xUnit"], ans["yUnit"]) == (xu, yu), (freq, view, ans["xUnit"], xu)
            if view == "One period":
                assert xu == unit

    def zoomed(page, view, frac=0.25):
        """The window's graph zoomed onto its middle half, saved as a PNG: the picture's axes and its traces."""
        got = c.results(page)
        ans = run(tmp, c, ctl, "QA.S.results[" + json.dumps(page) + "] = " + json.dumps(got) + "; QA.S.server.view.page = " + json.dumps(page)
                  + "; QA.S.server.current = QA.S.server.current || {}; QA.S.server.current[" + json.dumps(page) + "] = " + json.dumps(got["runId"])
                  + "; document.getElementById('plot').clientWidth = 0; QA.graph.render(" + json.dumps(page) + "); var M = QA.graph.model();"
                  + " return { x: [M.x.lo, M.x.hi], y: [M.y.lo, M.y.hi] };")
        (xa, xb), (ya, yb) = ans["x"], ans["y"]
        zoom = {"x0": xa + frac * (xb - xa), "x1": xb - frac * (xb - xa), "y0": ya + frac * (yb - ya), "y1": yb - frac * (yb - ya)}
        held = {}
        save = matplotlib.figure.Figure.savefig

        def spy(fig, *a, **kw):
            ax = fig.axes[0]
            (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
            held["lines"] = []
            for ln in ax.get_lines():
                x, y = np.asarray(ln.get_xdata(), dtype=float), np.asarray(ln.get_ydata(), dtype=float)
                if len(y) >= 8 and str(ln.get_label()).startswith(("IN", "OUT")):
                    inx = (x >= x0) & (x <= x1)
                    held["lines"].append((int(inx.sum()), int((inx & (y >= y0) & (y <= y1)).sum())))
            return save(fig, *a, **kw)
        matplotlib.figure.Figure.savefig = spy
        try:
            c.export_png(got["runId"], None, view, zoom=zoom)
        finally:
            matplotlib.figure.Figure.savefig = save
        return held["lines"]

    c.set(thd={"view": "Waveform", "level": -20.0})
    c.run("thd", wait=True)
    lines = zoomed("thd", "Waveform")
    n = len(c.results("thd")["results"]["graph"]["waveform"]["L"])
    assert lines and all(n // 3 < nx < n and nin > nx // 3 for nx, nin in lines), lines       # the middle half, its trace crossing the box
    c.set(noise={"view": "Waveform"})
    lines = zoomed("noise", "Waveform")
    assert lines and all(nin > nx // 2 for nx, nin in lines), lines
    c.set(wave={"freq": 100.0, "view": "One period"})
    c.run("wave", wait=True)
    lines = zoomed("wave", "One period")
    pts = len(c.results("wave")["results"]["graph"]["stim"])
    assert lines and all(abs(nx - pts / 2) <= 2 for nx, _ in lines), (lines, pts)    # half a period, not 2 points


def test_a_limit_curve_the_run_covered_part_of_says_what_it_covered_and_not_read_in_full_safety2_15(app):
    c, ctl, tmp = app
    curve = {"name": "Within 1 dB", "points": [[20, -1, 1], [20000, -1, 1]]}
    ctl.new_project("P")
    ctl.set_limit_curve("fr", curve)
    c.set(limits={"on": True})
    ch = {"pass": None, "by": 0.89, "at": 532.65, "points": 77, "whole": False, "covered": {"from": 532.7, "to": 4783.0}}
    v = {"pass": False, "metric": "Limit curve", "limit": None, "values": {}, "perChannel": {"L": False, "R": False}, "more": [], "marginal": False,
         "curve": {"name": "Within 1 dB", "pass": None, "whole": False, "from": 20, "to": 20000, "channels": {"L": ch, "R": ch}}, "limitsOn": True}
    html = run(tmp, c, ctl, "QA.S.results.fr = {results: {summary: 'x'}, verdict: " + json.dumps(v) + "}; return QA.pages.moreLimits('fr');")
    assert "L covered 532.7 Hz to 4.78 kHz of 20 Hz to 20 kHz, inside by 0.89 dB" in html and "not read in full" in html and ">PASS<" not in html


def test_a_simulation_read_against_the_riaa_curve_has_the_curve_taken_out_as_the_measurement_does_reports2_14(app):
    """An ideal RIAA stage's AC analysis imported and shown, the response read against the RIAA curve: the measurement is
    the response less the curve, so the simulation has the curve taken out too and lies flat at 0 dB, in gain and phase."""
    np = pytest.importorskip("numpy")
    from qa403 import measure as M
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(fr={"len": 65536, "level": -20.0, "target": "RIAA"})
    assert c.run("fr", wait=True)["state"] == "done"
    f = np.geomspace(10, 30000, 61)
    g, p = M.riaa_response(f)
    text = "Freq.\tV(out)\n" + "".join(f"{a:.6e}\t({40 + b:.6e}dB,{d:.6e}°)\n" for a, b, d in zip(f, g, p))
    ref = ctl.import_ltspice(text=text, name="phono stage, as designed")
    pre = "QA.S.results.fr = " + json.dumps(c.results("fr"), default=str) + "; QA.S.server.view.page = 'fr'; QA.S.refData = {}; QA.S.refData[" \
        + json.dumps(ref["id"]) + "] = " + json.dumps(ctl.reference(ref["id"])) + "; document.getElementById('plot').clientWidth = 0;"
    pick = " QA.graph.render('fr'); return QA.graph.model().series.filter(function (s) { return s.dash && s.dash[0] === 7; }).map(function (s) { return s.pts; });"
    for view in ("Gain", "Phase"):
        sims = run(tmp, c, ctl, pre + " QA.S.server.settings.fr.view = " + json.dumps(view) + ";" + pick)
        assert len(sims) == 1
        band = [y for x, y in sims[0] if 20 <= x <= 20000]
        assert band and max(abs(y) for y in band) < 0.05, (view, min(band), max(band))


def test_a_level_sweep_s_output_level_view_says_against_level_once_reports2_28(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(tvl={"settle": None, "floor": "Off", "show": "Output level"})
    assert c.run("tvl", wait=True)["state"] == "done"
    title = run(tmp, c, ctl, "QA.S.results.tvl = " + json.dumps(c.results("tvl"), default=str) + "; QA.S.server.view.page = 'tvl';"
                " document.getElementById('plot').clientWidth = 0; QA.graph.render('tvl'); return QA.graph.model().title;")
    assert title == "DUT output level vs level"      # (0.25.0: the graph choice is DUT output level)


def _tile(html, label):
    """One tile's html, by its label."""
    return next(t for t in re.split(r'<div class="tile(?=[ "])', html)[1:] if re.sub(r'<[^>]+>', '', (re.search(r'<div class="tile-head"><span>(.*?)<button', t) or re.search('()', '')).group(1)) == label)


def test_the_noise_density_tiles_print_no_finer_than_the_reading_resolves(app):
    """Audit reports2-25: the density at 1 kHz read 99 to 300 nV/√Hz over runs of one noise (FFT 8192, one average) and
    was printed to 0.1. The tiles round each figure to the smallest power of ten at least a tenth of its 95 % half-width,
    the same rule as the readings (readings.density_text); a run kept without the half-width, to three figures."""
    from app.readings import density_text
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A line stage")
    c.set(analyzer={"settle": 0.1}, thd={"fft": 8192, "xtalk": "Off"}, noise={"fft": 8192, "avg": 1})
    c.connect(demo=True)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("thd", wait=True)
    c.run("noise", wait=True)
    cases = [[141.7, 87.0], [141.7, 8.0], [141.7, 0.8], [141.7, None], [14.17, None], [8.123, 0.5], [1234.5, 300.0], [None, 3.0], [99.96, 10.0]]
    got = run(tmp, c, ctl, "return " + json.dumps(cases) + ".map(function (a) { return QA.density(a[0], a[1]); });")
    assert got == [density_text(v, hw, "") for v, hw in cases] and got[:3] == ["140", "142", "141.7"]
    nz, th = c.results("noise"), c.results("thd")
    for ch in (nz["results"]["channels"]["L"], th["results"]["channels"]["L"]):
        ch["density"] = {"at": {"100": 260.4, "1000": 141.7, "10000": 139.2}, "input": {"1000": None, "100": None, "10000": None},
                         "atHw": {"100": 150.0, "1000": 87.0, "10000": 9.0}, "inputHw": {"1000": None, "100": None, "10000": None}}
    body = "QA.S.results.thd = %s; QA.S.results.noise = %s; return { thd: QA.tiles('thd'), noise: QA.tiles('noise') };"
    ans = run(tmp, c, ctl, body % (json.dumps(th), json.dumps(nz)))
    # (changed on purpose: Noise & hum's density cards since 0.12.0: tests/test_present_pages.py)
    assert "· 140 nV/√Hz" in _tile(ans["thd"], "Residual levels")
    # an older run without the half-widths: three figures
    for ch in (nz["results"]["channels"]["L"], th["results"]["channels"]["L"]):
        del ch["density"]["atHw"], ch["density"]["inputHw"]
    ans = run(tmp, c, ctl, body % (json.dumps(th), json.dumps(nz)))
    assert "· 142 nV/√Hz" in _tile(ans["thd"], "Residual levels")


def test_the_thdn_tile_names_a_notch_widened_past_the_one_stated(app):
    """Audit tones2-6: a tone between bins read by Window had THD+N's notch widened (±189 Hz at 1 kHz) while nothing
    beside the figure said so. The tile's foot names the notch where it is wider than stated, and only then."""
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A line stage")
    c.set(analyzer={"settle": 0.1}, thd={"fft": 8192, "xtalk": "Off"})
    c.connect(demo=True)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("thd", wait=True)
    thd = c.results("thd")
    res = thd["results"]
    assert res["notchNominalHz"] is not None and res["channels"]["L"]["notchHz"] == pytest.approx(res["notchNominalHz"], abs=0.01)
    wide = json.loads(json.dumps(thd))
    wide["results"]["channels"]["L"]["notchHz"] = 86.4
    t = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; var a = QA.tiles('thd'); QA.S.results.thd = "
            + json.dumps(wide) + "; return [a, QA.tiles('thd')];")
    assert "notch ±" not in t[0] and "notch ±86.4 Hz" in t[1]


def test_the_octave_notch_is_not_said_as_a_widened_one(app):
    """Audit tones-05-b16-1: with THD+N notch One octave every run's tile foot said 'notch ±293 Hz' and the readings
    'THD+N notch, either side 293.0 Hz', though the octave reaches 293 Hz below a 1 kHz tone and 414 Hz above, and the
    setting chose it. Neither says a notch under the octave."""
    from app import readings as RD
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A line stage")
    c.set(analyzer={"settle": 0.1}, thd={"fft": 32768, "xtalk": "Off", "notch": "One octave (AES17-2015)"})
    c.connect(demo=True)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
    c.run("thd", wait=True)
    thd = c.results("thd")
    res = thd["results"]
    assert res["channels"]["L"]["notchHz"] > res["notchNominalHz"] * 1.001          # the octave's lower side, past ±10 Hz
    assert not [r for r in RD.readings_rows("thd", res, None) if "notch" in r[0].lower()]
    t = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; return QA.tiles('thd');")
    assert "notch ±" not in re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))


# -- how far THD counts: the engine's own count, in every hint, tile and table ----------------------------------------------
def _hints(html_):
    """Panels HTML -> {row label: (what the row says under its control, its class: "warn" or "bad" where it warns or refuses)}, less its explanation."""
    import html as H
    out = {}
    for r in re.split(r'<div class="row(?: away)?"', html_)[1:]:
        lab = re.search(r'<div class="row-label[^"]*"><span>(.*?)</span>', r)
        h = re.findall(r'<div class="hint (fact|warn|bad)"(?: id="[^"]*")?>(.*?)</div>', r, re.S)
        if lab and h:
            kinds = [k for k, _ in h]
            out[re.sub(r"<[^>]+>", "", H.unescape(lab.group(1))).strip()] = (" ".join(H.unescape(t) for _, t in h), "bad" if "bad" in kinds else "warn" if "warn" in kinds else "")
    return out


def _foot(tiles, name):
    import html as H
    t = re.search(r'data-tile="' + name + r'".*?<div class="tfoot">(.*?)</div>', tiles, re.S)
    return H.unescape(re.sub(r"<[^>]+>", "", t.group(1))) if t else None


def test_the_frequency_hint_states_the_harmonics_thd_counts_by_the_engine_s_rule(app):
    c, ctl, tmp = app
    c.new_project("Counts", dut="device")
    c.set(thd={"fft": 32768})
    h = _hints(run(tmp, c, ctl, "return QA.panels('thd');"))
    fq = next(v for k, v in h.items() if k.startswith("Generator frequency"))
    hc = next(v for k, v in h.items() if k.startswith("Maximum harmonic order"))
    assert "THD counts H2 to H10" in fq[0] and fq[1] == ""           # at the defaults, H10 (it said H2 to H19)
    assert hc[0] == "Counts H2 to H10"
    # 96 kHz, a 15 kHz tone: played off the short-period bin, and H2 at 30 kHz is within 0.45 x the rate
    c.set(analyzer={"rate": 96000})
    c.set(thd={"freq": 15000})
    h = _hints(run(tmp, c, ctl, "QA.S.server.analyzer.rate = 96000; return QA.panels('thd');"))
    fq = next(v for k, v in h.items() if k.startswith("Generator frequency"))
    assert "Plays 14997.07 Hz" in fq[0] and "THD counts H2 only" in fq[0] and fq[1] == "", fq


def test_under_band_a_low_tone_s_count_is_the_engine_s_and_the_table_says_what_lies_past_h20(tmp_path):
    from qa403.fake import FakeAnalyzer
    f0 = round(100 / (48000 / 32768)) * 48000 / 32768                   # 99.6 Hz as played; a 10 mV line at H150
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    ctl.fake_factory = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(150 * f0, 0.01)])
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.new_project("Band", dut="device", device="A device")
        c.connect(demo=True)
        c.set(analyzer={"settle": 0.1})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        c.set(thd={"fft": 32768, "harm": "Band", "freq": 100, "level": 0.0})
        c.run("thd", wait=True)
        res = c.results("thd")
        assert res["results"]["channels"]["L"]["thd"] == pytest.approx(-40.0, abs=0.2)
        # the THD card's Detail holds its tile, foot and all
        out = run(tmp_path, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results.thd = " + json.dumps(res)
                  + "; QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: 'thd' } };"
                  + " return { tiles: QA.tiles('thd'), panels: QA.panels('thd'), table: QA.pages.harmonics('thd') };")
        assert _foot(out["tiles"], "thd").startswith("H2 to H200")                       # it said H2 to H99
        hc = next(v for k, v in _hints(out["panels"]).items() if k.startswith("Maximum harmonic order"))
        assert hc[0] == "Counts H2 to H200"                                                  # it said H23
        head = re.sub(r"<[^>]+>", " ", out["table"].split("</div>")[0]).replace("−", "-")
        assert "THD counts to H200" in head and "H21 and up" in head
        assert re.search(r"L -(39\.[89]|40\.[012]) dBc together", head), head
    finally:
        ctl.shutdown()
        srv.stop()


def test_a_run_whose_input_clipped_shows_the_analyzer_s_readings_as_such_never_the_device_s(tmp_path):
    """window2-8: a linear 12 dB device at Level & distortion's defaults (0 dBV, input +6 dBV) into 8 Ω clipped the
    analyzer's input, and the tiles gave THD 21.5 %, THD+N 21.6 %, Level 8.437 dBV, Output power 872.2 mW and Gain
    +8.240 dB as the device's, graded FAIL (it puts out 3.98 V, 1.98 W, no distortion, 12.0 dB of gain). The distortion
    tiles are a dash that says the input clipped; the level, power and gain only what they were at least ('>'); no
    verdict; the headline says so."""
    from qa403.fake import FakeAnalyzer
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                     fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0))
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    try:
        c.new_project("Clips", dut="device", device="A device", load=8, loadWatts=50)
        c.connect(demo=True)
        c.set(analyzer={"settle": 0.1}, limits={"on": True})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
        c.run("thd", wait=True)
        res = c.results("thd")
        assert res["results"]["overloaded"] is True and res["verdict"] is None
        assert res["headline"]["text"].startswith("The analyzer’s input clipped")
        ans = run(tmp_path, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results.thd = " + json.dumps(res) + "; QA.S.ui.tilesAll = { thd: true }; return QA.tiles('thd');")
        assert "FAIL" not in ans and "PASS" not in ans
        tiles = {}
        for t in re.split(r'<div class="tile[^"]*" data-tile=', ans)[1:]:
            title = re.sub(r'<[^>]+>', '', re.search(r'<div class=\"tile-head\"><span>(.*?)<button', t).group(1))
            tiles.setdefault(title, [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r)).replace("&gt;", ">").strip()
                                     for r in re.findall(r'<div class="trow[^"]*">(.*?)</div>', t, re.S)])
        for name in ("THD", "THD+N", "THD+N breakdown", "SNR", "SINAD and ENOB", "Residual levels"):
            assert tiles[name] == ["L — the input clipped", "R — the input clipped"], (name, tiles[name])
        for name in ("RMS level", "Output power", "Gain and phase"):
            assert all(r[2] == ">" and "at least: the input clipped" in r for r in tiles[name]), (name, tiles[name])
        assert tiles["RMS level"][0].startswith("L >+8.4") and tiles["Output power"][0].startswith("L >872.") and tiles["Gain and phase"][0].startswith("L >+8.2")
        assert "%" not in " ".join(tiles["THD"] + tiles["THD+N"])
    finally:
        ctl.shutdown()
        srv.stop()


def test_a_clipped_run_s_tiles_and_hints_quote_no_figure_or_key_of_the_device_s(tmp_path):
    """window-02-b16-1, gate-b16-n1: a 12 dB device with distortion of its own, clipping the +6 dBV range. The Even, odd
    and group tile's rows are the clipping's dashes ('L — the input clipped'), and its foot read '· —: below the
    noise', the key to a dash saying the opposite of the rows (read unclipped, the same run shows -44.5 / -12.9 dB). A
    tile dashed for a clipped input keeps no key to a sign. The 'THD and THD+N in' hint quoted the clipped THD+N
    ('-11.4 dB shows as ...'): it quotes none. The same results read as unclipped quote it."""
    from qa403.fake import FakeAnalyzer
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                     fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, distortion=(1e-2, 1e-2)))
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    try:
        c.new_project("Clips", dut="device", device="A device", load=8, loadWatts=50)
        c.connect(demo=True)
        c.set(analyzer={"settle": 0.1}, thd={"range": 6})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
        c.run("thd", wait=True)
        res = c.results("thd")
        assert res["results"]["overloaded"] is True
        thdn = res["results"]["channels"]["L"]["thdn"]

        def look(r):
            return run(tmp_path, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results.thd = " + json.dumps(r)
                       + "; QA.S.ui.tilesAll = { thd: true }; return { tiles: QA.tiles('thd'), panels: QA.panels('thd') };")
        out = look(res)
        assert _foot(out["tiles"], "harm_groups") == "Even harmonics / odd harmonics, against the tone"
        assert "the input clipped" in re.sub(r"<[^>]+>", " ", out["tiles"].split('data-tile="harm_groups"')[1].split('<div class="tfoot">')[0])
        hint = _hints(out["panels"]).get("Distortion unit", ("", ""))[0]
        assert " dB is " not in hint and ("%.1f" % abs(thdn)) not in hint, hint
        plain = json.loads(json.dumps(res))
        plain["results"]["overloaded"] = False                         # the same figures, read as the device's
        out = look(plain)
        assert " dB is " in _hints(out["panels"])["Distortion unit"][0]
    finally:
        ctl.shutdown()
        srv.stop()


def test_a_level_sweep_across_ranges_is_suspect_for_the_range_change_and_its_noise_modulation_isn_t_judged(app):
    """window2-3: a Stepped level sweep at its defaults (Input range Auto) on a straight loopback read 'suspect: noise
    modulation' on its run line and 'L 4.10 dB at 16 kHz · 3.1 dB over chance · ranges changed' in its tile, the analyzer's
    own range step given as the device's modulation. The run line names what happened, and the tile gives no figure."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.run("tvl", wait=True, timeout=300)
    res = c.results("tvl")
    nm = res["results"]["noiseMod"]
    assert nm["rangesChanged"] is True and len(nm["ranges"]) > 1 and nm["L"]["worst"]["excessDb"] is None
    # (changed on purpose: drawn from the run's presentation: its flag and notice name the cause, its figure no value)
    rs = ", ".join(("+" if r >= 0 else "−") + str(abs(r)) for r in nm["ranges"])
    p = SF.present("tvl", res)
    assert p["flags"] and p["flags"][0]["text"] == "The input range changed: noise modulation not judged", p["flags"]
    assert not any("noise modulation" in x["text"].lower() and "judged" not in x["text"] for x in p["notices"])
    # the window's own words under the title: the flag, read back from the page as it draws it
    shown = run(tmp, c, ctl, "QA.S.results.tvl = " + json.dumps(dict(res, present=p)) + "; QA.S.server.view.page = 'tvl';"
                " return QA.pages.titlebar('tvl').replace(/<[^>]+>/g, ' ');")
    assert "The input range changed: noise modulation not judged" in shown, shown
    rows = SF.figures("tvl", res)["Noise modulation, largest"][0]
    assert all("over chance" not in x and x.endswith("not judged: the input range changed (" + rs + " dBV)") for x in rows), rows


def test_the_noise_modulation_help_says_the_tile_gives_no_figure_when_the_range_changed():
    """window-03-b17-2: the help said the tile and the readings give how far the bands moved when the input range
    changed; the tile gives a dash with 'not judged: the input range changed (...)' (the test above), and only the
    readings and the graph give the spread."""
    help_ = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    p = help_["topics"]["noise_mod"]["paras"][1]
    assert "the tile and the readings then give" not in p
    assert "the card then gives no figure" in p and "the results and the graph give how far the bands moved" in p


@pytest.mark.parametrize("text, said", [
    ("16000 Hz was left out: the second harmonic lies beyond the reach of THD+N (24000 Hz), so distortion there can't be seen.",
     "suspect: 16000 Hz was left out ·"),
    ("IN L: at 8000 Hz the gain had fallen 3 dB under its largest value: the device is compressing or clipping.",
     "suspect: IN L, at 8000 Hz the gain had fallen 3 dB under its largest value ·"),
    ("IN R: the output impedance reads over 10 kΩ at the top of the band and no input or cable capacitance is typed under Analysis: a shunt.",
     "suspect: IN R, the output impedance reads over 10 kΩ at the top of the band and no input or cable capacitance is typed under Analysis ·"),
    # window-03-b17-1: tags built at run time, naming both inputs or their ratio
    ("IN L and IN R: the device's delay, 100 ms, with the analyzer's own, is longer than the silence after the sweep (42.7 ms at 48 kHz): the top of its response arrived after the recording stopped.",
     "suspect: IN L and IN R, the device's delay, 100 ms, with the analyzer's own, is longer than the silence after the sweep (42.7 ms at 48 kHz) ·"),
    ("L over R: the phase turns more than a third of a cycle between two neighbouring points: the delay can't be read.",
     "suspect: L over R, the phase turns more than a third of a cycle between two neighbouring points ·"),
])
def test_the_run_line_names_a_suspect_run_s_fault_not_its_channel_tag(app, text, said):
    """window2-3: the run line cut a check at its first ': ', so a check that led with 'IN L: ' or 'Left out: ' read
    'suspect: IN L' or 'suspect: left out'. A channel tag is kept with the clause after it."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.run("thd", wait=True)
    res = c.results("thd")
    # a page drawn without a presentation (every page but Level & distortion): its run line says the first flag; Level &
    # distortion says its run's flags in a line of their own, in its checks' words (tests/test_present_ux.py)
    res = dict(res, present=None)
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(res) + "; QA.S.server.view.page = 'thd';"
              " var r = QA.S.server.runs.find(function (x) { return x.id === QA.S.results.thd.runId; });"
              " r.flags = [{ level: 'warn', code: 'check', text: " + json.dumps(text) + " }]; return QA.pages.runLine('thd');")
    assert said in ans, ans


def test_a_pass_with_a_channel_not_graded_says_which_channel_it_covers(app):
    """gate-b17-n1: a crosstalk (or IMD) channel whose bound straddles the limit isn't graded (the verdict's unsure); the
    other passing showed a plain PASS on the tile's chip, the run's card and the recipe step's card, as if it covered the
    run. Each says the channel it covers, the words for the other in its title, and the tally counts it apart."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": True})
    rid = c.save_recipe(dict(TWO, steps=[dict(TWO["steps"][0], limit=-20)]))["id"]
    c.run_recipe(rid, wait=True, timeout=120, show=False)
    res = c.results("thd")
    why = "L: the worst crosstalk L→R is only known to be under -124 dB and at least -129.0 dB: whether it is under the -127 dB limit can't be told, so L is not graded."
    res["verdict"] = dict(res["verdict"], **{"pass": True, "values": {"R": -131.4}, "perChannel": {"R": True}, "unsure": {"L": why}})
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(res) + "; QA.S.server.view.page = 'thd'; var st = QA.S.server, k = st.recipeRuns[st.recipeRuns.length - 1];"
              " k.steps[0].ungraded = { L: " + json.dumps(why) + " }; var card = QA.recipeRunCard(st), line = QA.recipeLine(st);"
              " return { tiles: QA.tiles('thd'), card: card, line: line };")
    assert re.search(r'<span class="fv pass" title="[^"]*L is not graded\.">PASS on R</span>', ans["tiles"]), ans["tiles"]
    assert ">Passed, on R only</span>" in ans["card"] and "L is not graded." in ans["card"]       # (0.52.0: the status, the channel it covers)
    assert ans["line"].endswith("1 passed (1 on one channel only), 0 failed"), ans["line"]
    assert QA_partly_none(tmp, c, ctl)


def test_a_pass_on_one_channel_reads_so_in_the_graphs_header_and_the_navigator(app):
    """channels-f10-b18-1: a crosstalk pass on L alone (R's bound straddles the limit, not graded): the tile said 'PASS on
    L' while the graph's header beside it read 'PASS · Worst crosstalk ≤ −131.0' and the navigator 'Pass', as if the pass
    covered the run. Both say the channel it covers, the words for the other in their title."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(xtalk={"pts": "1", "fft": 8192}, limits={"on": True, "xtalk": -100.0})
    c.run("xtalk", wait=True, timeout=300)
    res = c.results("xtalk")
    why = "R: the worst crosstalk R→L is only known to be under -130 dB: whether it is under the -131 dB limit can't be told, so R is not graded."
    res["verdict"] = dict(res["verdict"], **{"pass": True, "values": {"L": -131.3}, "perChannel": {"L": True}, "unsure": {"R": why}, "upperBound": {"L": True}})
    js = ("QA.S.results.xtalk = " + json.dumps(res) + "; QA.S.resultsKey.xtalk = QA.resultsKey(QA.S.server, 'xtalk'); QA.S.server.view.page = 'xtalk';"
          " document.getElementById('plot').clientWidth = 0; QA.graph.render('xtalk');"
          " return { head: document.getElementById('graphHead').innerHTML, nav: QA.pages.nav(), on: QA.shownPassOn('xtalk') };")
    ans = run(tmp, c, ctl, js)
    assert re.search(r'<span class="verdict pass" title="[^"]*R is not graded\.">PASS on L · Worst crosstalk', ans["head"]), ans["head"]
    nav = re.search(r'data-page="xtalk"[^>]*>(.*?)</button>', ans["nav"], re.S).group(1)
    assert re.search(r'<span class="status-tag"[^>]*title="[^"]*R is not graded\.">Pass on L</span>', nav), nav
    assert ans["on"]["on"] == "L"


def test_a_limit_no_channel_could_be_graded_against_says_not_graded(app):
    """b18-xtalk-both-ungraded: crosstalk with a limit both channels' bounds straddle has no verdict, and the window showed
    no grade at all where one would stand. The Worst tile and the graph's header say 'Not graded', each channel's words in
    the title; with limits off, nothing."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(xtalk={"pts": "1", "fft": 8192}, limits={"on": True, "xtalk": -200.0})
    c.run("xtalk", wait=True, timeout=300)
    lim = min(ch["under"] for ch in c.results("xtalk")["results"]["channels"].values()) - 0.5
    c.set(limits={"xtalk": lim})
    res = c.results("xtalk")
    assert res["verdict"] is None and set(res["ungraded"]) == {"L", "R"}
    js = ("QA.S.results.xtalk = " + json.dumps(res) + "; QA.S.resultsKey.xtalk = QA.resultsKey(QA.S.server, 'xtalk'); QA.S.server.view.page = 'xtalk';"
          " document.getElementById('plot').clientWidth = 0; QA.graph.render('xtalk');"
          " var on = { tiles: QA.tiles('xtalk'), head: document.getElementById('graphHead').innerHTML };"
          " QA.S.server.settings.limits.on = false; QA.graph.render('xtalk');"
          " return { on: on, off: { tiles: QA.tiles('xtalk'), head: document.getElementById('graphHead').innerHTML } };")
    ans = run(tmp, c, ctl, js)
    # (its reason reached by the keyboard too, as a hover line, since the fix round: never a pointer-only title)
    chip = r'<span class="(?:fv|verdict) ungraded" tabindex="0" data-tip="L: [^"]*L is not judged\. R: [^"]*R is not judged\." aria-describedby="said-[^"]*">Not judged</span>'
    assert re.search(chip, ans["on"]["tiles"]), ans["on"]["tiles"]
    assert re.search(chip, ans["on"]["head"]), ans["on"]["head"]
    # (changed on purpose, 0.44.0: with Limits off now, the run shown as measured still says what was saved with it)
    assert re.search(chip, ans["off"]["tiles"]) and re.search(chip, ans["off"]["head"]), ans["off"]


def QA_partly_none(tmp, c, ctl):
    """A plain pass, a fail and no verdict are no partial pass."""
    got = run(tmp, c, ctl, "return [QA.partlyGraded({ pass: true, values: { L: 1, R: 1 } }), QA.partlyGraded({ pass: false, values: { R: 1 }, unsure: { L: 'x' } }), QA.partlyGraded(null)];")
    return got == [None, None, None]


def test_the_normalised_views_cursor_names_a_harmonic_left_out_for_hum(app):
    """gate-b14-n2, sweeps-06-b14-1: a step whose harmonic on a mains multiple is left out of the normalised THD (hum read
    there) gave a lower figure with nothing said at the point. The cursor names the harmonic left out, in both normalised
    views; 'Harmonics, normalised' reads the normalised harmonics, not the measured ones; a step with none left out says
    nothing of it."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(tvf={"start": 20.0, "stop": 100.0, "pts": "3", "floor": "Off", "settle": None})
    c.run("tvf", wait=True)
    got = c.results("tvf")
    st = got["results"]["steps"]
    for ch in "LR":
        st[0][ch].update(thd=-52.8, thdNorm=-53.0, hNorm=[-53.0, None, None, None], hMains=[3])
        st[0][ch].pop("thdNormSweep", None)
        st[1][ch].update(thd=-52.8, thdNorm=-52.8, hNorm=[-53.0, -66.0, None, None])
        st[1][ch].pop("hMains", None)
    out = {}
    for view in ("THD, normalised", "Harmonics, normalised"):
        c.set(tvf={"show": view})
        out[view] = run(tmp, c, ctl, "QA.S.results.tvf = " + json.dumps(got) + "; QA.S.server.view.page = 'tvf';"
                        " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('tvf');"
                        " var M = QA.graph.model(); return " + json.dumps([s["f"] for s in st[:2]]) + ".map(function (hz) { return M.cursor(M.x.map(hz)).parts"
                        ".map(function (p) { return p.t; }).join(' | ').replace(/\\u2212/g, '-'); });")
    t = out["THD, normalised"]
    assert "L THD -52.8, corrected -53.0 · H3 left out: hum on the mains" in t[0], t      # the view is named "corrected for the response"
    assert "left out" not in t[1], t
    h = out["Harmonics, normalised"]
    assert "L H2 -53.0, H3 —, H4 —, H5 — · H3 left out: hum on the mains" in h[0], h
    assert "L H2 -53.0, H3 -66.0" in h[1] and "left out" not in h[1], h


def test_the_cursor_says_hum_seen_beside_a_harmonic_and_hum_that_can_move_a_counted_one(app):
    """sweeps-f06-b18-1, -2: a harmonic left out for hum seen only on the multiples beside it (no floor) said 'hum on the
    mains' as though read on its own; one counted though the floor read hum under it, near enough to move it, said
    nothing. The cursor says 'beside' for the first, and how much the hum can move the second."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(tvf={"start": 20.0, "stop": 100.0, "pts": "3", "floor": "Off", "settle": None, "show": "THD, normalised"})
    c.run("tvf", wait=True)
    got = c.results("tvf")
    st = got["results"]["steps"]
    for ch in "LR":
        for k in (0, 1):
            for key in ("hMains", "hMainsBeside", "hMainsMoved", "hMainsMovedDb", "thdNormSweep"):
                st[k][ch].pop(key, None)
        st[0][ch].update(thd=-52.8, thdNorm=-53.0, hMains=[3], hMainsBeside=[3])
        st[1][ch].update(thd=-54.0, thdNorm=-54.0, hMainsMoved=[2], hMainsMovedDb=1.55)
    t = run(tmp, c, ctl, "QA.S.results.tvf = " + json.dumps(got) + "; QA.S.server.view.page = 'tvf';"
            " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render('tvf');"
            " var M = QA.graph.model(); return " + json.dumps([s["f"] for s in st[:2]]) + ".map(function (hz) { return M.cursor(M.x.map(hz)).parts"
            ".map(function (p) { return p.t; }).join(' | ').replace(/\\u2212/g, '-'); });")
    assert "H3 left out: hum on the mains beside" in t[0], t
    assert "H2 counted, hum under it can move it by up to 1.55 dB" in t[1] and "left out" not in t[1], t


def test_the_recovery_tile_times_a_quiet_tone_slow_to_return_though_the_burst_is_hardly_squashed(app):
    """A burst played untouched, the quiet tone after it muted 40 dB for 150 ms: the tile reads the return time, not
    'Burst squashed by 0.00 dB'."""
    import numpy as np
    from app import recovery as RV
    c, ctl, tmp = app
    bench(c, ctl)
    c.run("thd", wait=True)
    thd = c.results("thd")
    spc, on, period = 48, 10, 1000
    k = np.arange(131072)
    cyc = (k // spc) % period
    t_after = ((k % (period * spc)) - on * spc) / 48.0
    g = np.where(cyc < on, 1.0, 0.1 * np.where(t_after < 150.0, 0.01, 1.0))
    x = 0.4472 * g * np.sin(2 * np.pi * k / spc) + np.random.default_rng(1).normal(0, 2e-6, len(k))
    thd["results"]["recovery"] = RV.analyse({"L": x[None, :], "R": x[None, :]}, 48000, 1000.0, on, period, 20.0, "LR")
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; QA.S.ui.tilesAll = { thd: true }; return QA.tiles('thd');")))
    assert "Back within 1 dB after" in t and "Burst compression" not in t and " 150 ms" in t and "dip −40.0 dB" in t.replace("-", "−"), t


def test_a_figure_through_the_user_curve_names_it_wherever_its_weighting_is_named(app):
    """tones2-15: With the user curve On, the Noise and THD+N tiles said nothing of it (no weighting: no word at all; A:
    'A-weighted' beside an A-weighted reading 5 dB away). tones2-23: dBqps is BS.468-4's unit, through its own weighting
    and meter: a quasi-peak reading in dBu through any other weighting, or none, reads dBu."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(thd={"fft": 8192, "xtalk": "Off"}, noise={"fft": 8192})
    ctl.set_user_weighting("Mic", [[20, 12.0], [200, 0.0], [2000, 0.0], [20000, 10.0]])
    c.run("thd", wait=True)
    c.run("noise", wait=True)
    for wt, user, title, foot in (("None", "On", "Noise, through your curve (Mic)", " · through your curve (Mic)"),
                                  ("A", "On", "Noise, A-weighted + your curve (Mic)", " · A-weighted + your curve (Mic)"),
                                  ("User", "Off", "Noise, through your curve (Mic)", " · through your curve (Mic)"),
                                  ("A", "Off", "Noise, A-weighted,", " · A-weighted<")):        # (the card names its detector too)
        c.set(thd={"weight": wt, "weightUser": user}, noise={"weight": wt, "weightUser": user})
        thd, noise = c.results("thd"), c.results("noise")
        assert noise["results"]["weightingUserName"] == ("Mic" if user == "On" or wt == "User" else None)
        ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; QA.S.results.noise = " + json.dumps(noise)
                  + "; return { thd: QA.tiles('thd'), noise: QA.tiles('noise') };")
        assert title in ans["noise"], (wt, user)
        assert "20 Hz – 20 kHz" + foot in ans["thd"], (wt, user)
    c.set(thd={"weight": "None", "weightUser": "Off"}, noise={"weightUser": "Off", "detector": "Quasi-peak", "units": "dBu", "fft": 32768, "avg": 4})
    c.run("noise", wait=True)
    for wt, unit in (("None", "dBu"), ("A", "dBu"), ("ARM", "dBu"), ("468", "dBqps")):
        c.set(noise={"weight": wt})
        noise = c.results("noise")
        # (changed on purpose: the card gives the reading in dBV since 0.12.0, its detector in its name; the readings
        # keep their units)
        t = run(tmp, c, ctl, "QA.S.results.noise = " + json.dumps(noise) + "; return QA.tiles('noise');")
        assert "quasi-peak" in t, wt
        from app import readings as RD
        labels = [r[0].strip() for r in RD.readings_rows("noise", noise["results"], c.settings()["noise"])]
        assert "in " + unit in labels, (wt, labels)                     # the readings, as the tile


BELOW_FOOT = "—: below the noise"


def test_a_noise_from_the_generator_and_a_run_with_no_signal_give_each_dash_its_own_reason(tmp_path):
    """api-07-b16-1, gate-b16-n3: white noise from the generator showed THD '— nothing to count in the band' under 'No
    harmonic in the band', SNR '— no reading', even and odd '— both below the noise', the level 'the strongest line, —';
    IN R with its lead out read its floor with nothing said. A listen-only run that found no signal showed even and odd
    '— both below the noise' and THD's foot 'No harmonic in the band'."""
    from qa403.fake import FakeAnalyzer
    fk = FakeAnalyzer(realtime=False, wiring={"IN L": "OUT L", "IN R": None})
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=lambda: fk)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    try:
        bench(c, ctl)
        c.set(gen={"signal": "White noise", "level": -20.0, "fft": 8192, "duration": 1.0})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
        c.run("gen", wait=True)
        # (changed on purpose: the generator's page is drawn from its run's presentation since 0.16.0; the same cases of it)
        p = c.results("gen")["present"]
        figs = {f["id"]: f for f in p["figures"]}
        for fid in ("thd", "thdn", "snr", "thdEven", "thdOdd", "thdGroup", "sinad", "enob"):
            per = figs[fid]["per"]
            cells = [per.get("L") or per.get("LR"), per.get("R") or per.get("LR")]
            assert all(x["text"] == "—" and x["why"] == "no tone in this signal" for x in cells), (fid, per)
        said = json.dumps(p)
        for words in ("nothing to count in the band", "even and odd below the noise", "no harmonic above the noise", "No harmonic in the band",
                      "the strongest line", "no reading", BELOW_FOOT):
            assert words not in said, words
        lv = figs["level"]["per"]
        assert lv["R"].get("why") == "little of the noise played came back" and not lv["L"].get("why"), lv
        assert any("no tone in it" in d[1] for d in figs["level"]["detail"])
        # listening, and nothing found: the reason is that, under every tile
        c.set(thd={"wave": "Off: listen only", "fund": "Strongest peak", "fft": 8192, "range": 0, "xtalk": "Off"})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the window test")
        c.run("thd", wait=True)
        res = c.results("thd")
        assert res["results"]["noSignal"] is True
        ans = run(tmp_path, c, ctl, "QA.S.results.thd = " + json.dumps(res) + "; QA.S.ui.tilesAll = { thd: true }; return QA.tiles('thd');")
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ans))
        eo = text[text.find("Even, odd and group"):text.find("Residual levels")]
        assert eo.count("— no signal found") == 2 and "even and odd below the noise" not in text and BELOW_FOOT not in eo, eo[:200]
        assert "No harmonic in the band" not in text and "No signal found: no harmonics to count" in text
    finally:
        ctl.shutdown()
        srv.stop()


def test_the_top_bar_says_less_rather_than_cutting_a_word(app):
    """freeze-n1: at 1280 wide the bar keeps to one line and the analyzer chip's line was cut mid-word ('simulated QA4…')
    with Checked, Once and Run beside it. The bar now drops whole parts until nothing in it is cut: the analyzer's line
    after its name first, then the output light's what and how loud; each is in the title of what held it."""
    c, ctl, tmp = app
    bench(c, ctl)
    ans = run(tmp, c, ctl, """
      var bar = QA.pages.bar();
      function fake(cutUntil) {                       // a bar whose parts are cut until the class named is on it
        var cls = {};
        return { cls: cls, classList: { add: function (c) { cls[c] = 1; }, remove: function (c) { delete cls[c]; } },
          querySelectorAll: function () { return [{ clientWidth: 100, get scrollWidth() { return !cutUntil || cls[cutUntil] ? 100 : 180; } }]; } };
      }
      var none = fake(null), one = fake('fit-1'), two = fake('fit-2');
      none.cls['fit-2'] = 1;                          // left over from a narrower moment: taken off when it all fits
      return { bar: bar, none: QA.barFit(none), left: Object.keys(none.cls), one: QA.barFit(one), two: QA.barFit(two) };""")
    assert ans["none"] == [] and ans["left"] == []
    assert ans["one"] == ["fit-1"] and ans["two"] == ["fit-1", "fit-2"]
    bar = ans["bar"]
    assert '<span class="muted chip-more">simulated QA403 · 48 kHz</span>' in bar
    assert 'title="The analyzer this window uses (Demo · simulated QA403 · 48 kHz): open its page"' in bar
    css = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    assert ".bar.fit-1 .chip-more, .bar.fit-2 .pill-more { display: none; }" in css
    js = (JS / "pages.js").read_text(encoding="utf-8")
    assert """<span class="pill-text">Generator on<span class="pill-more"> · ' + esc(out) + '</span> · Stop</span>""" in js
    assert "QA.barFit($('bar'))" in (JS / "main.js").read_text(encoding="utf-8")


def test_the_project_name_gives_way_in_the_top_bar_before_the_analyzer_chip_and_the_output_light(app):
    """freeze-n1-again: at 1280 wide, live, with a long project name, the analyzer chip read '● Dem' and the output light
    'Output on · St…': barFit counted the typed name as cut (it may be shortened; its title holds it), so the name forced
    both steps on even at 1440, and with no step after them both chips kept shrinking. Now the name alone gives way
    first, to a floor; the steps go on while the bar runs past its edge; the name is never counted as cut."""
    c, ctl, tmp = app
    bench(c, ctl)
    ans = run(tmp, c, ctl, """
      // a bar whose project name is cut (a long name, shortened) and which runs past its edge until the class named is on
      function fake(fitsWith) {
        var cls = {}, floor = {};
        var b = { clientWidth: 100, scrollWidth: 352 };
        var name = { offsetWidth: 136, style: { setProperty: function (k, v) { floor[k] = v; } }, querySelector: function () { return b; } };
        var ana = { clientWidth: 74, scrollWidth: 74 };
        return { cls: cls, floor: floor, clientWidth: 1200, get scrollWidth() { return !fitsWith || cls[fitsWith] ? 1200 : 1260; },
          classList: { add: function (c) { cls[c] = 1; }, remove: function (c) { delete cls[c]; } },
          querySelector: function (s) { return s === '.chip.proj' ? name : null; },
          querySelectorAll: function (s) { return s.indexOf(':not(.proj)') >= 0 ? [ana] : [ana, b]; } };
      }
      var fits = fake(null), three = fake('fit-3'), four = fake('fit-4');
      var short = fake(null); short.querySelector('.chip.proj').querySelector('b').scrollWidth = 60;
      return { fits: QA.barFit(fits), floor: fits.floor, three: QA.barFit(three), four: QA.barFit(four),
               short: (QA.barFit(short), short.floor), bar: QA.pages.bar() };""")
    assert ans["fits"] == []                                      # the name shortened is not the bar cut
    assert ans["floor"] == {"--name-floor": "160px"}               # it gives way to 160 px before anything else is dropped
    assert ans["short"] == {"--name-floor": "96px"}                # a short name: no floor wider than the name itself
    assert ans["three"] == ["fit-1", "fit-2", "fit-3"]
    assert ans["four"] == ["fit-1", "fit-2", "fit-3", "fit-4"]
    assert '<button type="button" class="chip proj" data-act="nav" data-page="session" title="The open project: ' in ans["bar"]
    css = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    wide = css[css.find("@media (min-width: 1280px)"):]
    wide = wide[:wide.find("\n}\n")]
    assert ".bar > .chip { min-width: 44px; overflow: hidden; }" in wide             # the analyzer chip doesn't shrink...
    assert ".bar > .chip.proj { flex-shrink: 60; min-width: var(--name-floor, 44px); }" in wide   # ...the name does
    assert ".bar > .bar-run { flex: 0 0 auto; min-width: 0; }" in wide and ".bar-run > .pill.on { flex: 0 0 auto; min-width: 128px; }" in wide
    assert ".bar.fit-3 > .chip.proj { min-width: 44px; }" in wide
    assert ".bar.fit-5 > .chip { flex-shrink: 60; }" in wide and "fit-5 > .bar-run" not in wide     # the output light stays whole


def test_the_top_bar_has_a_last_step_when_its_widest_state_still_runs_past_its_edge(app):
    """b21-topbar-all-buttons: at 1280 wide, in the title bar's room, with a long project name, Not connected, the hookup
    confirmed (Checked), Once, Keep and Run, the bar ran past its edge after fit-4, and fit-4 cut "Not connected": nothing
    was left to drop. The layout menu now leaves the bar (View in the menu bar has the same choices) before the analyzer
    chip may shrink, which is now the fifth and last step."""
    c, ctl, tmp = app
    bench(c, ctl)
    ans = run(tmp, c, ctl, """
      function fake(fitsWith) {
        var cls = {};
        return { cls: cls, clientWidth: 1200, get scrollWidth() { return cls[fitsWith] ? 1200 : 1260; },
          classList: { add: function (c) { cls[c] = 1; }, remove: function (c) { delete cls[c]; } },
          querySelector: function () { return null; }, querySelectorAll: function () { return []; } };
      }
      return { five: QA.barFit(fake('fit-5')), bar: QA.pages.bar() };""")
    assert ans["five"] == ["fit-1", "fit-2", "fit-3", "fit-4", "fit-5"]
    assert '<select id="layoutPick" class="layout-pick"' in ans["bar"]
    css = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    assert ".bar.fit-4 > .layout-pick { display: none; }" in css
    view = [i[1] for i in __import__("app.menus", fromlist=["VIEW"]).VIEW if i]
    assert {"layout-A", "layout-B", "layout-C", "layout-D"} <= set(view)               # the choices it held are still to hand


def test_pointing_at_a_shortened_project_name_shows_the_name_itself(app):
    """live-f02-b21-1: the help says pointing at a shortened project name shows all of it, but the chip's title held only
    the project's folder path: a name with '/' or ':' is not in it as typed ('Preamp L - R - ...'), nor a name changed
    since the project was made. The title now carries the name itself, then where the project is."""
    c, ctl, tmp = app
    bench(c, ctl)
    name = "Preamp L/R: comparison of the left and right channel boards"
    ctl.patch_settings({"session": {"name": name}})                   # renamed: the folder keeps the name it was made with
    proj = ctl.state()["project"]
    assert proj["name"] == name and name not in proj["path"]
    bar = run(tmp, c, ctl, "return QA.pages.bar();")
    title = re.search(r'class="chip proj"[^>]*title="([^"]*)"', bar).group(1)
    assert html.unescape(title) == "The open project: " + name + " (" + proj["path"] + ")"


def test_the_readability_check_sees_a_chip_whose_words_are_pushed_past_its_edge(app):
    """freeze-n1-again: QA.unreadable looked only at elements with text of their own, so the analyzer chip (a dot, a
    name, a line, each its own element) cut to '● Dem' passed. A clipping box with no text of its own is cut when a child's
    words run past its edge, with no ellipsis to show it, so no title excuses it."""
    c, ctl, tmp = app
    bench(c, ctl)
    ans = run(tmp, c, ctl, """
      function node(t, x0, x1, kids, title) {
        var n = { childNodes: t ? [{ nodeType: 3, textContent: t }] : kids.map(function () { return { nodeType: 1 }; }), textContent: t || kids.map(function (k) { return k.textContent; }).join(''),
          firstChild: 1, clientLeft: 1, clientWidth: x1 - x0 - 2, scrollWidth: x1 - x0 - 2, parentElement: null,
          getBoundingClientRect: function () { return { left: x0, right: x1, width: x1 - x0, height: 30 }; },
          getAttribute: function (a) { return a === 'title' ? title || null : null; },
          querySelectorAll: function () { var out = []; (kids || []).forEach(function (k) { out.push(k); }); return out; } };
        (kids || []).forEach(function (k) { k.parentElement = n; });
        return n;
      }
      var dot = node('', 13, 21, []), name = node('Demo', 29, 63);
      var chip = node('', 0, 58, [dot, name], 'The analyzer this window uses (Demo · simulated QA403 · 48 kHz)'); chip.scrollWidth = 74;
      var whole = node('', 0, 80, [node('QA403', 29, 70)]); whole.scrollWidth = 80;
      window.getComputedStyle = function (e) { return e === chip || e === whole ? { overflowX: 'hidden', whiteSpace: 'nowrap', textOverflow: 'clip' } : { overflowX: 'visible', whiteSpace: 'normal', textOverflow: 'clip' }; };
      document.querySelectorAll = function (s) { return s === 'body *' ? [chip, dot, name, whole] : []; };
      return QA.unreadable();""")
    assert ans == ["cut off: “Demo”"]


def test_the_graph_s_legend_row_is_as_tall_with_its_buttons_as_without(app):
    """freeze-n2: the graph moved up 2 px when live stopped: the legend row's line held Record (a .small-btn, 28 px) while
    live ran and only legends (26 px) after. A legend in that row now takes 28 px with its margin, so each line is the
    same height whichever buttons it has."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"fft": 8192})
    c.run("noise", wait=True)
    head = run(tmp, c, ctl, "QA.S.results.noise = " + json.dumps(c.results("noise")) + "; QA.S.server.view.page = 'noise';"
               " document.getElementById('plot').clientWidth = 0; QA.graph.render('noise'); return document.getElementById('graphHead').innerHTML;")
    assert '<div class="graph-tools"' in head and 'class="legend' in head
    css = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    px = lambda sel, prop: float(re.search(re.escape(sel) + r" \{[^}]*?\b" + prop + r": (\d+(?:\.\d+)?)px", css).group(1))
    margin = re.search(r"\.graph-tools \.legend \{ margin: (\d+)px 0; \}", css)
    assert margin, "the legend row's legends have no margin making up the buttons' height"
    assert px(".legend", "height") + 2 * float(margin.group(1)) == px(".small-btn", "height")


def test_crosstalk_and_cmrr_footnotes_name_the_kind_of_bound_the_rows_show(app):
    """gate-b6-n4: CMRR's Lowest footnote said '>: a bound, the floor there with the threshold on it' beside a row
    'a bound: the hum there', and Crosstalk's At 1 kHz and top-end footnotes said '<: too small to tell from the noise
    there' where the bound came from a hummed tone. Each footnote now names the kinds of bound its rows show, and no
    bound where they show none."""
    import html as H
    c, ctl, tmp = app
    c.new_project("Hum feet")

    def foot(t, label):
        f = re.search(r'<div class="tfoot">(.*?)</div>', _tile(t, label), re.S)
        return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", f.group(1))).replace("−", "-")) if f else ""
    d = {"f": [950.0, 1000.0, 10000, 20000], "db": [-120.0, None, -110.0, None], "floor": [-140] * 4, "bound": [-131.0, -100.4, -131.0, -101.0],
         "driven": [0] * 4, "at10k": None, "at20k": None, "hum": [1000.0, 20000], "mainsOther": [],
         "at1k": {"hz": 1000, "db": None, "floor": -100.4, "bound": True, "mixed": True, "hum": True},
         "worst": {"hz": 10000, "db": -110.0, "bound": False}, "counted": 2, "boundMax": -100.4, "floorBest": -140}
    # (changed on purpose: the crosstalk page is drawn from its presentation, each point's bound named beside it)
    f = SF.figures("xtalk", {"directions": {"LR": d, "RL": d}, "level": -10})
    one, top = f["At 1 kHz"][0], f["At 20 kHz"][0]
    assert all("hum" in x and "noise" not in x for x in one), one
    assert all("hum" in x and "noise" not in x for x in top), top
    q = dict(d, hum=[], at1k={"hz": 1000, "db": None, "floor": -130.6, "bound": True, "mixed": False})
    one = SF.figures("xtalk", {"directions": {"LR": d, "RL": q}, "level": -10})["At 1 kHz"][0]
    assert "hum" in one[0] and one[1].endswith("below the listening input's noise"), one          # both kinds, each named
    # (CMRR's Lowest and the kind of bound it shows: tests/test_present_analog.py since 0.15.0)


# -- the window selector [design F4/F5 2, 3] and the DAC settings ------------------------------------------------------------

WIN_PAGES = ("thd", "noise", "gen", "trend", "maxout", "tvf", "tvl")


def _select_options(html_, sel):
    """The option texts of the select data-set=`sel`, in order, unescaped."""
    m = re.search(r'<select data-set="' + re.escape(sel) + r'"[^>]*>(.*?)</select>', html_, re.S)
    assert m, sel
    return [html.unescape(t) for t in re.findall(r"<option[^>]*>(.*?)</option>", m.group(1), re.S)]


def _qa_sig(x):
    """A figure as QA.sig writes it: 3 significant figures, trailing zeros dropped, the minus sign U+2212."""
    t = f"{x:.3g}"
    return t.replace("-", "−")


def test_the_word_recommended_stands_beside_the_four_recommended_windows_and_nowhere_else(app):
    c, ctl, tmp = app
    pages = run(tmp, c, ctl, "var out = {}; " + json.dumps(list(WIN_PAGES)) + ".forEach(function (p) { out[p] = QA.panels(p); }); return out;")
    for pg, h in pages.items():
        opts = _select_options(h, pg + ".win")
        names = [o.split(" (recommended)")[0].split(" · ")[0] for o in opts]
        assert names == ["Rectangle", "Bartlett", "Hamming", "Hann", "Blackman-Harris", "Flat top", "Kaiser 5", "Kaiser 7", "Kaiser 14", "Equiripple"], pg
        marked = [n for n, o in zip(names, opts) if o.startswith(n + " (recommended)")]
        assert marked == ["Hann", "Blackman-Harris", "Flat top", "Equiripple"], (pg, opts)
        assert h.count("recommended") == 4, pg                      # by the word, beside those four names, and nowhere else on the page


def test_the_chosen_window_s_four_costs_stand_under_the_select_at_the_page_s_fft_size_and_rate(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "win": "Blackman-Harris"}, noise={"fft": 16384})
    rate = ctl.state()["settings"]["analyzer"]["rate"]
    # nothing known yet: the chosen window is asked for first, one window at a time, and the select doesn't wait
    ans = run(tmp, c, ctl, "var calls = []; fetch = function (u) { calls.push(String(u)); return new Promise(function () {}); };"
                           " var h = QA.panels('thd'); return { h: h, calls: calls };")
    assert ans["calls"] == ["/api/v1/windows?n=8192&name=Blackman-Harris"], ans["calls"]
    assert "Blackman-Harris at 8k points and " + str(rate // 1000) + " kHz: its costs are being worked out." in html.unescape(ans["h"])
    # the app's answers for this size (the route, served by the demo app), as they come: each shown
    got = {f"8192|{w['name']}": w for w in c.windows(8192)["windows"]}
    seed = "QA.S.winCosts = " + json.dumps(got) + ";"
    ans = run(tmp, c, ctl, seed + " var calls = []; fetch = function (u) { calls.push(String(u)); return new Promise(function () {}); };"
                                  " return { h: QA.panels('thd'), noise: QA.panels('noise'), calls: calls };")
    bh = got["8192|Blackman-Harris"]
    text = html.unescape(re.search(r'<div class="hint win-costs" data-win-costs="thd"[^>]*>(.*?)</div>', ans["h"], re.S).group(1))
    hz = lambda bins: _qa_sig(bins * rate / 8192) + " Hz"          # noqa: E731
    assert text == (f"Blackman-Harris at 8k points and {rate // 1000} kHz: main lobe {_qa_sig(bh['mainLobeBins'])} bins ({hz(bh['mainLobeBins'])}) wide; "
                    f"equivalent noise bandwidth (ENBW) {_qa_sig(bh['enbwBins'])} bins ({hz(bh['enbwBins'])}); worst error between bins {T.num(bh['betweenBinsDb'], 'dB')}; "
                    f"peak sidelobe level {T.num(bh['highestSideLobeDb'], 'dB')}."), text
    assert "main lobe 8 bins" in text and "peak sidelobe level −92 dB" in text
    # the others' costs are reached from the select: each option carries its side lobes and noise bandwidth; the chosen
    # one is named alone, so the closed select is never cut short (its costs stand under it)
    for o in _select_options(ans["h"], "thd.win"):
        name = o.split(" (recommended)")[0].split(" · ")[0]
        w = got[f"8192|{name}"]
        if name == "Blackman-Harris":
            assert o == "Blackman-Harris (recommended)", o
            continue
        assert o.endswith(f" · peak sidelobe level {T.num(w['highestSideLobeDb'], 'dB')}, ENBW {_qa_sig(w['enbwBins'])} bins"), o
    # another page's own size: the noise page asks at 16k, Hann first
    assert ans["calls"] == ["/api/v1/windows?n=16384&name=Hann"], ans["calls"]
    assert "Hann at 16k points" in html.unescape(ans["noise"])
    # with the chosen one known, the others are asked only once the select's list is opened, and only while nothing runs
    # (tests/test_gate_window.py follows them one at a time)
    one = "QA.S.winCosts = " + json.dumps({"8192|Blackman-Harris": bh}) + ";"
    spy = " var calls = []; fetch = function (u) { calls.push(String(u)); return new Promise(function () {}); };"
    names = json.dumps([w for w in c.schema()["groups"]["thd"]["win"]["choices"]])
    busy = run(tmp, c, ctl, one + spy + " QA.S.server.job = { id: 'j1', state: 'running' }; QA.panels('thd'); QA.winListOpen('thd', 8192, " + names + "); return calls;")
    assert busy == []
    idle = run(tmp, c, ctl, one + spy + " QA.S.server.job = null; QA.S.server.live = null; QA.panels('thd'); return calls;")
    assert idle == [], idle
    opened = run(tmp, c, ctl, one + spy + " QA.S.server.job = null; QA.S.server.live = null; QA.panels('thd'); QA.winListOpen('thd', 8192, " + names + "); return calls;")
    assert opened == ["/api/v1/windows?n=8192&name=Rectangle"], opened
    # a figure the app couldn't work out is said, not left blank
    bad = run(tmp, c, ctl, "QA.S.winCosts = { '8192|Blackman-Harris': { error: 'no answer' } }; return QA.panels('thd');")
    assert "Blackman-Harris at 8k points and " in html.unescape(bad) and "its costs couldn’t be worked out (no answer)." in html.unescape(bad)
    # the flat top's worst error between bins (about −0.00978 dB) to the dB's step, as the report prints it: −0.01 dB
    ft = got["8192|Flat top"]
    assert abs(ft["betweenBinsDb"] - -0.009778) < 5e-5, ft
    flat = html.unescape(run(tmp, c, ctl, "QA.S.winCosts = " + json.dumps({"8192|Flat top": ft}) + "; QA.S.server.settings.thd.win = 'Flat top'; return QA.panels('thd');"))
    line = re.search(r'<div class="hint win-costs" data-win-costs="thd"[^>]*>(.*?)</div>', flat, re.S).group(1)
    assert line.startswith("Flat top at 8k points"), line
    assert "worst error between bins −0.01 dB; " in line and T.num(ft["betweenBinsDb"], "dB") == "−0.01 dB", line
    assert f"peak sidelobe level {T.num(ft['highestSideLobeDb'], 'dB')}." in line, line


def test_the_dac_page_shows_the_input_word_length_emphasis_and_temperature(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "inputBits": 16, "bits": 24, "temperatureC": 31.0, "emphasis": "Off (supplementary)"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    for key in ("dac.inputBits", "dac.emphasis", "dac.temperatureC"):
        assert f'data-set="{key}"' in h, key
    # where each sits: the input word length after the word length, the temperature after the warm-up, the emphasis
    # among the DAC's own settings
    assert h.index('data-set="dac.bits"') < h.index('data-set="dac.inputBits"') < h.index('data-set="dac.dither"')
    assert h.index('data-set="dac.warmupMin"') < h.index('data-set="dac.temperatureC"')
    assert h.index('data-set="dac.control"') < h.index('data-set="dac.emphasis"') < h.index('data-set="dac.shownFilter"')
    assert "Dithered at the DAC’s own 16 bits" in h and "⚠ 31 °C is outside AES17’s 23 ± 5 °C: a departure, unless the maker specifies other conditions (say so under DUT filter, mode and firmware)." in h
    assert "⚠ Not the recommended setting: the results are labelled supplementary." in h
    assert _select_options(h, "dac.emphasis") == ["Not stated", "No emphasis control", "Off, as the maker recommends", "On, as the maker recommends",
                                           "Off (supplementary)", "On (supplementary)"]
    c.set(dac={"inputBits": 0, "temperatureC": 0})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    assert "⚠ Not entered: the word length the DAC check finds is used." in h and "AES17 measures at 23 ± 5 °C" in h and "0: not entered" not in h
    c.set(dac={"format": "DSD"})                                    # a DSD stream has no word length
    assert 'data-set="dac.inputBits"' not in run(tmp, c, ctl, "return QA.panels('dac');")


def test_the_low_level_page_shows_the_offsets_and_the_tone_s_frequency_where_the_measurement_plays_them(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"})
    seen = {}
    for what in ("Low-level tone", "Staircase", "Tone on an offset", "Idle tones", "Truncation", "All"):
        for plan in ("1/2, 1/4 and 1/8 of full scale", "One offset"):
            c.set(lowlevel={"what": what, "offsetPlan": plan})
            h = run(tmp, c, ctl, "return QA.panels('lowlevel');")
            shown = tuple(k for k in ("offsetPlan", "offset", "toneAt") if f'data-set="lowlevel.{k}"' in h)
            seen[(what, plan)] = shown
            offsets = what in ("Tone on an offset", "All")
            want = (("offsetPlan",) if offsets else ()) + (("offset",) if offsets and plan == "One offset" else ()) \
                + (("toneAt",) if what in ("Low-level tone", "All") else ())
            assert shown == want, (what, plan, shown)
    c.set(lowlevel={"what": "Tone on an offset", "offsetPlan": "1/2, 1/4 and 1/8 of full scale"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('lowlevel');"))
    assert "Voltage not known until the DAC check measures the maximum input and output levels" in h
    c.set(lowlevel={"offsetPlan": "One offset", "offset": -0.25})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('lowlevel');"))
    assert 'value="-0.25"' in h and "Voltage not known until the DAC check measures the maximum input and output levels" in h


def test_under_every_window_select_the_recommended_four_s_jobs_and_what_no_window_removes(app):
    c, ctl, tmp = app
    pages = run(tmp, c, ctl, "var out = {}; " + json.dumps(list(WIN_PAGES)) + ".forEach(function (p) { out[p] = QA.panels(p); }); return out;")
    for pg, h in pages.items():
        m = re.search(r'<div class="hint win-note" data-win-note="' + pg + r'">(.*?)</div>', h, re.S)
        assert m, pg
        note = html.unescape(m.group(1))
        # the four by name, each with its job; the word itself stays beside their names in the list alone
        assert ("Hann for noise and THD+N, Blackman-Harris for small lines beside a big one, Flat top for a tone’s level, "
                "Equiripple for the smallest lines of all.") in note, (pg, note)
        assert "No window removes the skirts near −110 dBc within about 120 Hz of a large tone" in note and "gain wandering" in note, (pg, note)
        assert "recommended" not in note
        # it sits in the window's own row, under the costs line
        row = h[h.index('<select data-set="' + pg + '.win"'):]
        row = row[:row.index('<div class="row">')] if '<div class="row">' in row else row
        assert row.index('data-win-costs="' + pg + '"') < row.index('data-win-note="' + pg + '"'), pg
    # Kaiser 14's skirts as the window has them (about -106 dB at any length), not 100
    c.set(thd={"win": "Kaiser 14"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('thd');"))
    assert '<option value="Kaiser 14" selected>' in h
    doc = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))
    assert next(x["lines"] for x in doc["choiceLines"] if "thd.win" in x["of"])["Kaiser 14"] == "A wide peak, skirts 106 dB down."


def test_the_low_level_page_gives_the_offsets_in_volts_dc_from_the_measured_full_scale_or_the_maker_s(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"}, lowlevel={"what": "Tone on an offset", "offsetPlan": "1/2, 1/4 and 1/8 of full scale"})
    # a check that found 2 V RMS at 0 dBFS: a 2 V RMS full scale, whose DC full scale is a full-scale sine's peak, 2.83 V (the gain that it
    # measured is not what the run goes by: app.dacsource.full_scale_volts)
    levels = {"l1Dbfs": 0.0, "l2V": 2.0, "gainDbVfs": 12.0}
    ctl._dac_levels = lambda s=None: dict(levels)
    seed = "QA.S.server.dac = Object.assign(QA.S.server.dac || {}, { gainDbVfs: 12 });"
    h = html.unescape(run(tmp, c, ctl, seed + " return QA.panels('lowlevel');"))
    assert "1.41 V, 707 mV, 354 mV DC at the DAC output" in h, h[h.find("Offsets"):][:600]
    c.set(lowlevel={"offsetPlan": "One offset", "offset": -1.0})
    h = html.unescape(run(tmp, c, ctl, seed + " return QA.panels('lowlevel');"))
    assert "−2.83 V DC on both channels" in h
    # no check yet: the maker's stated full scale stands in, said as such
    levels.update(l1Dbfs=None, l2V=None)
    c.set(dac={"fullScaleV": 2.0}, lowlevel={"offsetPlan": "1/2, 1/4 and 1/8 of full scale"})
    h = html.unescape(run(tmp, c, ctl, seed + " return QA.panels('lowlevel');"))
    assert "1.41 V, 707 mV, 354 mV DC at the DAC output" in h
    # neither: no volts, and what would give them
    c.set(dac={"fullScaleV": 0.0})
    h = html.unescape(run(tmp, c, ctl, seed + " return QA.panels('lowlevel');"))
    assert "Voltage not known until the DAC check measures the maximum input and output levels" in h and " V DC" not in h


def test_the_temperature_hint_leaves_room_for_the_maker_s_conditions(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "temperatureC": 12.0})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    assert "⚠ 12 °C is outside AES17’s 23 ± 5 °C: a departure, unless the maker specifies other conditions (say so under DUT filter, mode and firmware)." in h
    topic = " ".join(HELP["topics"]["dac_temperature"]["paras"])
    assert "unless the maker specifies other conditions: then say so under DUT filter, mode and firmware" in topic


def test_the_word_recommended_stays_when_the_schema_has_not_come_once_the_windows_route_has_answered(app):
    c, ctl, tmp = app
    answer = c.windows(65536, name="Hann")
    ans = window_js_async(tmp, """
      QA.render = function () {};
      QA.S.schema = null;
      var reply = """ + json.dumps(answer) + """, release, held = new Promise(function (r) { release = r; }), asked = [];
      fetch = function (u) { asked.push(String(u)); return held.then(function () { return { ok: true, status: 200, headers: { get: function () { return 'application/json'; } }, json: function () { return Promise.resolve(reply); } }; }); };
      var before = (QA.panels('thd').match(/recommended/g) || []).length;   // asks the route for the chosen window
      release();
      for (var i = 0; i < 50; i++) await Promise.resolve();
      var h = QA.panels('thd');
      done({ before: before, after: (h.match(/recommended/g) || []).length, h: h, asked: asked });
    """, ctl.state(), c.schema())
    assert ans["before"] == 0                                        # the schema hasn't come and nothing has answered
    assert ans["asked"] and ans["asked"][0].startswith("/api/v1/windows?n="), ans["asked"]
    assert ans["after"] == 4, ans["after"]
    opts = _select_options(ans["h"], "thd.win")
    assert [o.split(" ·")[0] for o in opts if "(recommended)" in o] == [w + " (recommended)" for w in ("Hann", "Blackman-Harris", "Flat top", "Equiripple")]


def test_while_a_run_goes_on_no_window_s_costs_are_asked_for_not_even_the_chosen_one_s(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "win": "Blackman-Harris"})
    spy = "var calls = []; fetch = function (u) { calls.push(String(u)); return new Promise(function () {}); };"
    for state in ("QA.S.server.job = { id: 'j1', state: 'running' };", "QA.S.server.job = null; QA.S.server.live = { meas: 'thd' };"):
        ans = run(tmp, c, ctl, spy + state + " var h = QA.panels('thd'); return { h: h, calls: calls };")
        assert ans["calls"] == [], (state, ans["calls"])
        assert "Blackman-Harris at 8k points and " in html.unescape(ans["h"]) and "its costs are worked out when the run ends." in html.unescape(ans["h"])
    # once nothing runs, the chosen one is asked first
    ans = run(tmp, c, ctl, spy + " QA.S.server.job = null; QA.S.server.live = null; QA.panels('thd'); return calls;")
    assert ans == ["/api/v1/windows?n=8192&name=Blackman-Harris"], ans


def test_an_adaptive_sweep_s_window_costs_say_the_low_steps_run_longer_blocks(app):
    c, ctl, tmp = app
    c.set(tvf={"fft": 8192, "fftMode": "Adaptive"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('tvf');"))
    up = re.search(r"low-frequency steps? uses? up to (\d+)k", h)
    assert up, "the Adaptive row names the longest block"
    costs = re.search(r'data-win-costs="tvf"[^>]*>(.*?)</div>', h, re.S).group(1)
    assert "The low steps run longer blocks, up to " + up.group(1) + "k points: about the same widths in bins, so narrower in Hz." in costs, costs
    c.set(tvf={"fftMode": "Fixed"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('tvf');"))
    assert "The low steps run longer blocks" not in h


def test_ccir_rms_is_offered_among_the_weightings_and_its_hint_names_aes17(app):
    c, ctl, tmp = app
    c.set(thd={"weight": "CCIR-RMS"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('thd');"))
    sel = re.search(r'<select data-set="thd.weight"[^>]*>(.*?)</select>', h)
    assert sel and '<option value="CCIR-RMS" selected>CCIR-RMS</option>' in sel.group(1), "no CCIR-RMS among the weightings, chosen"
    assert "CCIR-RMS is the same curve again, under AES17-2020’s name" in " ".join(HELP["topics"]["weight"]["paras"])


def test_the_steps_table_says_tries_and_gain_as_the_run_had_them(app):
    """Settling off, one reading a step: "Tries" says so, never that two readings agreed. Tones from an outside source:
    the column is each step's level against the reference tone, never a gain."""
    c, ctl, tmp = app
    st = lambda f, settled: {"f": f, "settled": settled, "tries": 1, "inputRange": 0, "L": {"gain": 0.0, "thdn": -80.0}, "R": {"gain": 0.0, "thdn": -80.0}}  # noqa: E731
    res = {"meas": "tvf", "steps": [st(100.0, None), st(1000.0, None)], "channels": {"L": {}, "R": {}}, "checks": [], "summary": ""}
    t = run(tmp, c, ctl, "QA.S.results.tvf = { runId: 'r1', results: " + json.dumps(res) + " }; return QA.pages.steps('tvf');")
    assert "one, as settling was off" in t and "two agreed" not in t, t[:800]
    assert "L gain" in t
    res["steps"] = [st(100.0, True), st(1000.0, False)]
    res["outside"] = {"ref": {"hz": 1000.0, "dbv": {"L": -10.0}}, "heardS": 4.0}
    t = run(tmp, c, ctl, "QA.S.results.tvf = { runId: 'r1', results: " + json.dumps(res) + " }; return QA.pages.steps('tvf');")
    assert "two agreed" in t and "L level" in t and "L gain" not in t and "against the tone at 1 kHz" in t, t[:800]


def test_a_recipe_choice_that_is_not_a_level_has_no_level_badge_and_no_run_at_every_level(app):
    """DAC: AES17's Gain stability (Skip, An hour first) turns steps on or off: no "at its output" badge beside it, no
    "Run at all 2 levels" tick, and no line about the ceiling, which only levels meet."""
    c, ctl, tmp = app
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeFocus": "dac-aes17"})
    i = page.index("Gain stability")
    card = page[page.rfind("recipe-card", 0, i):]
    card = card[:card.find("recipe-card", 20) if "recipe-card" in card[20:] else len(card)]
    assert "rc-side" not in card and "Run at all" not in card and "0.1 dB" not in card, card[:1500]
    # a level at the device's input over the ceiling is refused by the check before the run: the card says the recipe
    # doesn't start (it said the step is skipped and the rest run); one at its output, worked out as it runs, is skipped
    bench(c, ctl)
    loud = {"name": "Loud input", "session": {"dut": "device"},
            "levels": {"level": {"label": "Input level", "side": "input", "default": "low", "choices": [
                {"id": "low", "label": "-10 dBV", "short": "-10 dBV", "dbv": -10.0}, {"id": "high", "label": "+10 dBV", "short": "+10 dBV", "dbv": 10.0}]}},
            "steps": [{"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"}, "fft": 8192}}}]}
    rid = c.save_recipe(loud)["id"]
    page = run(tmp, c, ctl, "return QA.pages.recipes();", ui={"recipeFocus": rid})
    assert "A level up to 0.1 dB over 0 dBV, the most at the device’s input, plays at 0 dBV; one further over stops the sequence before it starts, naming the step." in page


def test_what_the_path_was_checked_for_follows_what_the_checks_read_and_the_device_held_says_what_is_known(app):
    """"Path checked for rate and word length only." above word-length checks that all read "not shown" was the old
    page's fault: since 0.14.0 the check page has no such sentence, each check is a row of its summary with its own
    result, and the verdict line says the bits shown only where the toggles showed them. A device held for this program
    whose read-back failed is not said to be held "not exclusively"."""
    import gzip
    from app import present as PR
    r = json.load(gzip.open(Path(__file__).resolve().parent / "fixtures" / "present" / "check_dc_quick.json.gz", "rt", encoding="utf-8"))
    p = PR.present("dac", {"results": r["results"], "runId": "r1", "appVersion": r["appVersion"]})
    rows = {x["family"]: x for x in p["summary"]["rows"] if x["kind"] == "check"}
    assert {rows[f]["labelWord"] for f in ("wordlength", "sublsb", "dither")} == {"not checked"}
    assert "bits" not in p["summary"]["line"]["text"] and "Path checked" not in json.dumps(p["summary"])
    c, ctl, tmp = app
    js = """return { held: QA.dacHeldWords({ open: true, heldSince: null, readback: null, soleUse: false }),
               shared: QA.dacHeldWords({ open: true, heldSince: null, readback: { soleUse: false }, soleUse: false }),
               alone: QA.dacHeldWords({ open: true, heldSince: null, readback: { soleUse: true }, soleUse: true }), gone: typeof QA.pathSentence };"""
    got = run(tmp, c, ctl, js)
    assert got["gone"] == "undefined"
    assert "not exclusively" not in got["held"] and "no readback" in got["held"], got
    assert got["shared"].endswith(", not exclusively") and got["alone"].endswith(", for this program alone"), got


def test_the_signal_path_says_what_level_and_distortion_plays_as_that_page_is_set(app):
    """Level & distortion set to 1 W into 8 Ω: the Signal path page says so, never the 0 dBV of its generator setting."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.edit_project(load=8.0)
    c.set(thd={"drive": "Output watts", "outW": 1.0, "level": 0.0})
    sig = run(tmp, c, ctl, "return QA.panels('signal');").replace(" ", " ")
    i = sig.index("Generator signal")
    line = re.sub(r"<[^>]+>", " ", sig[i:i + 1500])
    assert "1 kHz for 1.000 W into 8 Ω out" in line and "0.0 dBV at the device" not in line and "(−6.0 dBV)" not in line, line
    # a converter's: the DAC plays, the analyzer's outputs are silent
    c.set(dac={"source": "Test files"})
    sig = run(tmp, c, ctl, "return QA.panels('signal');").replace("\u00a0", " ")
    i = sig.index("Generator signal")
    line = re.sub(r"<[^>]+>", " ", sig[i:i + 1500])
    assert "the DAC plays its own signals" in line and "silent while a DAC run plays" in line, line


def test_an_analogue_intermodulation_page_s_next_run_names_its_tones_with_their_level(app):
    """(0.21.0 left this) the Next run box cut what plays at its first bracket: "60 Hz and 7 kHz" without its ratio and
    level. It keeps both, up to the words that say the level is a peak as a sine's."""
    c, ctl, tmp = app
    bench(c, ctl)
    for std, want in (("SMPTE", "60 Hz and 7 kHz (4:1) at −12.0 dBV at the device"), ("DIM30", "a 3.15 kHz square and a 15 kHz sine (DIM 30) at −12.0 dBV at the device")):
        c.set(noise={"mains": 50}, imd={"std": std, "level": -12.0})
        box = run(tmp, c, ctl, "return QA.pages.nextRun('imd');")
        first = re.search(r"<li>(.*?)</li>", box).group(1)
        assert QA_words(first) == want[0].upper() + want[1:], first
    c.set(thd={"level": -10.0})
    first = re.search(r"<li>(.*?)</li>", run(tmp, c, ctl, "return QA.pages.nextRun('gen');")).group(1)
    assert "(a peak" not in first                                      # (a page with no bracket before it: as before)


def QA_words(x):
    return re.sub(r"<[^>]+>", "", x).replace("\u00a0", " ")


def test_the_window_and_the_program_take_the_same_stop_generator_level(app):
    """(0.23.0 left this) the window refused a Stop generator level equal to the Start one (Maximum output) and the
    program accepted it. One rule now, the program's, held by one test feeding both the same cases: at least the Start
    generator level."""
    from app import settings as ST
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    for start, top, ok in ((-10.0, -10.0, True), (-11.0, -10.0, True), (-9.0, -10.0, False)):
        try:
            ST.validate_patch(ST.defaults(), {"maxout": {"startLevel": start, "top": top}})
            py = True
        except ST.SettingsError:
            py = False
        s = json.loads(json.dumps(st))
        s["settings"]["maxout"].update(startLevel=start, top=top)
        html_ = window_js(tmp, "return QA.panels('maxout');", s, c.schema(), {})
        i = html_.index('data-set="maxout.top"')
        row = html_[html_.rindex('<div class="row', 0, i):html_.index('</div></div>', i)]
        js = not re.search(r'class="[^"]*\bbad\b', row) and "nowhere to go" not in row
        assert py == js == ok, (start, top, py, js)


def test_a_preset_name_typed_with_two_spaces_is_one_the_window_says_it_replaces(app):
    """(0.28.0 left this) a name typed with two spaces was trimmed by the window and collapsed by the program, so it
    could replace another of that name without the window's "There is one of that name". One rule: the window takes
    the name as the program keeps it (fed the same cases as the program's own), and says so."""
    c, ctl, tmp = app
    bench(c, ctl)
    cases = ["A  B", " A B ", "A\tB", "A\u00a0 B", "x" * 70 + " y", "  ", "1 W  into 8 Ω"]
    got = window_js(tmp, "return " + json.dumps(cases) + ".map(QA.nameAsKept);", {}, {}, {})
    assert got == [" ".join(x.split())[:60] for x in cases]
    ctl.save_preset("thd", "A B")
    st = ctl.state()
    st["view"]["page"] = "thd"
    html_ = window_js(tmp, "QA.S.ui.pName = 'A  B'; return QA.panels('thd');", st, c.schema(), {"pName": "A  B"})
    assert "⚠ There is one of that name: saving replaces it." in html_


def test_a_field_put_back_unchanged_keeps_no_project_for_a_later_edit(tmp_path):
    """(0.28.0 left this) a field typed in and put back to its value without a change kept the project it was begun in:
    one later edit there, after another project was opened, was refused once. Leaving the field lets that go."""
    st = {"project": {"path": "/a"}, "settings": {"thd": {"level": -10.0}}, "view": {"page": "thd"}}
    ans = window_js_async(tmp_path, """
      var said = [], sent = [];
      QA.toast = function (t) { said.push(t); }; QA.render = function () {};
      QA.setMany = function (body) { sent.push(body); return Promise.resolve(true); }; QA.set = function (g, k, v) { sent.push([g, k, v]); return Promise.resolve(true); };
      var f = { tagName: 'INPUT', type: 'text', value: '-10', dataset: { set: 'thd.level' } };
      var fire = function (k) { (__ls[k] || []).forEach(function (h) { h({ target: f }); }); };
      fire('input'); fire('focusout');                       // typed in, put back, left: no change
      QA.S.server.project = { path: '/b' };                  // another project opened
      f.value = '-12'; fire('input'); fire('change');
      for (var k = 0; k < 6; k++) await Promise.resolve();
      done({ said: said, sent: sent });""", st, {}, pre="var __ls = {}; document.addEventListener = function (k, f) { (__ls[k] = __ls[k] || []).push(f); };")
    assert not any("another project is open now" in t for t in ans["said"]), ans
    assert ans["sent"], ans


def test_smpte_s_low_tone_is_named_as_it_plays_and_the_analyzer_page_says_where_record_is(app):
    """Off the mains on 60 Hz mains plays 50 Hz: the standard's hover and the run's line say 50 Hz, not 60. The Guide's
    topics on glitches and the recorder name the pages that read live, where Record is."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"mains": 60}, imd={"std": "SMPTE", "lowTone": "Off the mains"})
    imd = run(tmp, c, ctl, "return QA.panels('imd');")
    assert re.search(r"Plays 49\.8\sHz", re.sub(r"<[^>]+>", "", imd)), imd[:800]
    topics = HELP["topics"]
    assert topics["glitches"]["paras"][0].startswith("On Level & distortion and Noise & hum in continuous mode (Continuous pressed)")
    assert "on Level & distortion or Noise & hum, Record, above the graph, writes" in topics["recorder"]["paras"][0]


def test_a_column_keeps_its_decimals_and_a_note_its_units(app):
    """A column of frequencies gives each unit its own fixed decimals (9.004 kHz beside 10.000 kHz, never 10.00); the
    level sweep's output column one set of decimals (0.0498 beside 0.1245); noise density's note each figure with its
    unit."""
    c, ctl, tmp = app
    got = run(tmp, c, ctl, "var f = QA.hzColumn([60, 2000, 9004, 10000, 17500]); return [60, 9004, 10000, 17500].map(f);")
    assert got == ["60.0 Hz", "9.004 kHz", "10.000 kHz", "17.500 kHz"], got
    assert run(tmp, c, ctl, "return [60, 10000, 17500].map(QA.hzColumn([60, 10000, 17500]));") == ["60.0 Hz", "10.00 kHz", "17.50 kHz"]
    st = lambda dbv, w: {"dbv": dbv, "inputRange": 0, "L": {"watts": w, "gain": 20.0, "thdn": -80.0, "level": 0.0}, "R": {"watts": w, "gain": 20.0, "thdn": -80.0, "level": 0.0}}  # noqa: E731
    res = {"meas": "tvl", "steps": [st(-30.0, 0.04982), st(-26.0, 0.1245), st(-10.0, 4.991)], "drive": {"unit": "W", "by": "Output watts"},
           "channels": {"L": {}, "R": {}}, "checks": [], "summary": ""}
    t = run(tmp, c, ctl, "QA.S.results.tvl = { runId: 'r1', results: " + json.dumps(res) + " }; return QA.pages.steps('tvl');")
    assert "0.0498" in t and "0.1245" in t and "4.9910" in t and "0.04982" not in t, t[:600]


def test_a_check_s_words_kept_by_an_earlier_run_lose_their_section_number_and_pilots(app):
    """Words a DAC run kept before 0.9.2 ("The low-level signals of 6.2's third way", "the pilots around …") read in the
    window's words: the dither check's signals, the timing tones."""
    c, ctl, tmp = app
    got = run(tmp, c, ctl, "return [QA.present.plain(\"The low-level signals of 6.2's third way: not measured in this run.\"), QA.present.plain('timed by the pilots around them; the second pilot lands'), QA.present.plain('timed with the pilot tones around them; the second pilot tone lands')];")
    assert got == ["The low-level signals of the dither check: not measured in this run.", "timed by the timing tones around them; the second timing tone lands",
                   "timed with the timing tones around them; the second timing tone lands"], got
    from app import shown
    assert shown._plain0("the pilot tones; a pilot tone; two pilots") == "the timing tones; a timing tone; two timing tones"


def test_a_results_reply_for_another_run_is_asked_again_a_few_times_then_said_unreadable_and_an_old_page_never_returns(app):
    """A reply for another run than the one on show is asked again with the limit a failed request has (five times,
    later each time), then the page says the run could not be read: never at once and without end. And a state that
    still shows the page before, delivered after this window asked for another, never puts the page before back; a
    state that shows the page asked for ends that, and the next state's page is the page."""
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A DAC")
    st = ctl.state()
    ans = window_js_async(tmp, """
      var timers = [], gets = 0;
      setTimeout = function (f, ms) { timers.push(f); return timers.length; };
      QA.render = function () {};
      QA.report = function () {};
      QA.S.server.view = { page: 'oob' }; QA.S.server.current = QA.S.server.current || {}; QA.S.server.current.oob = 'r0001';
      QA.get = function (p) { if (p === '/api/v1/results/oob') { gets += 1; return Promise.resolve({ runId: 'r0002', results: { generic: 'dac' } }); } return new Promise(function () {}); };
      QA.syncResults('oob');
      for (var i = 0; i < 20; i++) { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); var t = timers.shift(); if (t) t(); }
      for (var j = 0; j < 10; j++) await Promise.resolve();
      var asked = gets, failed = (QA.S.resultsFailed || {}).oob, left = timers.length;
      // a page asked for, and states that still show the page before
      QA.put = function (p, v) { return Promise.resolve({ page: v.page }); };
      var s0 = JSON.parse(JSON.stringify(QA.S.server)); s0.view = { page: 'thd' }; s0.rev = 10;
      QA.applyState(s0);
      var nav = QA.actions['nav']({ dataset: { page: 'imd' } });
      var late = JSON.parse(JSON.stringify(s0)); late.rev = 11;
      QA.applyState(late);
      var during = QA.S.server.view.page;
      await nav;
      var late2 = JSON.parse(JSON.stringify(s0)); late2.rev = 12;
      QA.applyState(late2);
      var after = QA.S.server.view.page;
      var shows = JSON.parse(JSON.stringify(s0)); shows.rev = 13; shows.view = { page: 'imd' };
      QA.applyState(shows);
      var other = JSON.parse(JSON.stringify(s0)); other.rev = 14; other.view = { page: 'noise' };
      QA.applyState(other);
      done({ asked: asked, failed: failed, left: left, during: during, after: after, then: QA.S.server.view.page });""", st, c.schema())
    assert ans["asked"] == 6 and ans["failed"] == "r0001" and ans["left"] == 0, ans
    assert ans["during"] == "thd" and ans["after"] == "imd" and ans["then"] == "noise", ans


def test_an_earlier_dac_sweep_is_laid_on_a_dac_sweep_where_both_have_the_view_and_says_why_where_not(app):
    """The saved-runs build: an earlier DAC sweep ticked to be laid over the graph was never drawn (every overlay of a DAC
    run's page was "left out"). It is drawn where the two runs have the view on show, from the view as each run kept it;
    a run that isn't a DAC run is not drawn, and its legend says why."""
    import copy
    import gzip
    from app import engine as E
    c, ctl, tmp = app
    rec = json.load(gzip.open(Path(__file__).resolve().parent / "fixtures" / "present" / "words_wc_tvf.json.gz", "rt", encoding="utf-8"))
    ctl.new_project("DAC sweeps", {"dut": "none"})
    ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer"}})
    info = ctl.session.add_run("tvf", rec["settings"], E.Raw("tvf", 192000, {}), rec["results"], rec.get("verdict"))
    ctl.open_run(info["id"])
    main = ctl.results("tvf")
    assert main["present"]["source"] == "dac"
    earlier = copy.deepcopy(rec["results"])
    alone = _laid(tmp, c, ctl, "tvf", main, {})
    ans = _laid(tmp, c, ctl, "tvf", main, {"r0090": earlier})
    assert alone["series"] and _ov(alone) == []
    assert _ov(ans) and ans["left"] == [], ans["left"]                    # drawn, under the run on show's own lines
    assert "nothing to draw" not in ans["head"] and "r0090" in ans["head"]
    analogue = {"steps": [], "graph": {}, "summary": "an analogue sweep"}
    other = _laid(tmp, c, ctl, "tvf", main, {"r0091": analogue})
    assert _ov(other) == [] and other["left"] == [{"id": "r0091", "why": "not a DAC run"}]
    assert "nothing to draw in this view: not a DAC run" in other["head"]


def _dac_sweeps(ctl):
    """Two DAC frequency sweeps of the words fixtures in a DAC project, the first on show: (ids, results on show)."""
    import gzip
    from app import engine as E
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    ctl.new_project("DAC sweeps", {"dut": "none"})
    ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer"}})
    ids = []
    for f in ("words_wc_tvf", "sweep_dc_tvf"):
        rec = json.load(gzip.open(here / (f + ".json.gz"), "rt", encoding="utf-8"))
        ids.append(ctl.session.add_run("tvf", rec["settings"], E.Raw("tvf", 192000, {}), rec["results"], rec.get("verdict"))["id"])
    ctl.open_run(ids[0])
    return ids, ctl.results("tvf")


def test_every_tick_of_a_dac_sweep_s_axes_has_the_decimals_its_step_needs(app):
    """The saved-runs fix round: a THD+N axis in steps of 0.5 dB labelled three ticks "−116". Every view of a DAC sweep is
    drawn, and no two ticks of an axis read alike."""
    c, ctl, tmp = app
    ids, main = _dac_sweeps(ctl)
    body = ("QA.S.results.tvf = " + json.dumps(main) + "; QA.S.server.view.page = 'tvf'; QA.S.server.current.tvf = " + json.dumps(ids[0]) + ";"
            " var out = []; (main_views = (QA.S.results.tvf.present.views || []).map(function (v) { return v.id; })).forEach(function (v) {"
            "  QA.present.choose('tvf', v); document.getElementById('plot').clientWidth = 0; QA.graph.invalidate(); QA.graph.render('tvf'); var M = QA.graph.model();"
            "  if (!M || !M.y || !M.y.ticks) return; out.push({ view: v, y: M.y.ticks.map(function (t) { return t.label; }).filter(Boolean), x: (M.x.ticks || []).map(function (t) { return t.label; }).filter(Boolean) }); });"
            " return out;")
    got = run(tmp, c, ctl, body)
    assert len(got) >= 3, got
    for g in got:
        assert len(set(g["y"])) == len(g["y"]), g
        assert len(set(g["x"])) == len(g["x"]), g


def test_runs_side_by_side_of_two_dac_sweeps_say_a_whole_run_s_departures_once_and_in_the_page_s_words(app):
    """The saved-runs fix round: laid over a DAC sweep, an earlier sweep brought the runs side by side, which repeated
    "departs from" three times under every reading with the stored clause numbers ("AES17 4.2: ..."). A departure the
    readings carry alike is one row, at the end; every cell is said in the page's words."""
    from app import compare as CP
    c, ctl, tmp = app
    ids, main = _dac_sweeps(ctl)
    t = ctl.compare("tvf", [ids[1], ids[0]], "measured")
    deps = [r for r in t["rows"] if str(r["reading"]).strip() == "departs from"]
    whole = [r for r in t["rows"] if r["reading"] == CP.EVERY_READING]
    assert whole and len(deps) < 3, (len(deps), len(whole))
    body = ("QA.S.server.view.page = 'tvf'; QA.S.server.current.tvf = " + json.dumps(ids[0]) + "; QA.S.server.overlays.tvf = [" + json.dumps(ids[1]) + "];"
            " QA.S.results.tvf = " + json.dumps(main) + "; QA.S.compare.tvf = { key: 'k', t: " + json.dumps(t) + " }; return QA.pages.compare('tvf');")
    html = run(tmp, c, ctl, body)
    assert "Departs from the standard, for the whole run" in html
    assert not re.search(r"AES17 \d+(\.\d+)+", html), re.search(r".{40}AES17 \d+(\.\d+)+.{40}", html).group(0)
    assert CP._delta(["0 %: 1 average", "0 %: 1 average"]) == "+0 %"           # (a colon ends the unit)


def _analogue_thd(ctl):
    """A Level & distortion run of the words fixtures in an amplifier project, on show: (id, its results)."""
    import gzip
    from app import engine as E
    rec = json.load(gzip.open(Path(__file__).resolve().parent / "fixtures" / "present" / "words_wa_thd.json.gz", "rt", encoding="utf-8"))
    ctl.new_project("Amplifier", {"dut": "device", "device": "Amplifier"})
    rid = ctl.session.add_run("thd", rec["settings"], E.Raw("thd", 192000, {}), rec["results"], rec.get("verdict"))["id"]
    ctl.open_run(rid)
    return rid, ctl.results("thd")


def test_a_read_held_for_a_measurement_is_said_to_wait_everywhere_it_is_named(app):
    """The closing patch: a read held while a measurement captures was shown as "Analysing its recording again…" and
    "reading its recording…" for as long as the measurement lasted. Every place that names a read says it waits."""
    c, ctl, tmp = app
    rid, main = _analogue_thd(ctl)
    body = ("QA.S.results.thd = " + json.dumps(main) + "; QA.S.server.view.page = 'thd'; QA.S.server.current.thd = " + json.dumps(rid) + ";"
            " QA.S.server.overlays.thd = ['r0090']; QA.S.overlayData = { r0090: { id: 'r0090', key: 'k', waitRead: 'k' } };"
            " QA.S.server.reading = [{ page: 'thd', run: " + json.dumps(rid) + ", for: 'analysis', state: 'held', keys: ['thd.win'] },"
            "   { page: 'thd', run: " + json.dumps(rid) + ", for: 'axis', state: 'held' }, { page: 'thd', run: 'r0090', for: 'overlay', state: 'held' }];"
            " return { line: QA.pages.runLine('thd'), page: QA.present.page('thd'), graph: QA.graphReading('thd', null),"
            "  ov: QA.overlayState('thd', 'r0090', null).state };")
    got = run(tmp, c, ctl, body)
    assert "recalculated once the measurement ends" in got["line"], got["line"]
    # (said in few enough words to stay on one line at 1440 wide: "Waits for the measurement to finish, then analyses its
    # recording again" took two)
    assert "Recalculated once the measurement ends" in got["page"] and "Recalculating…" not in got["page"]
    assert "Waits for the measurement to finish, then analyses" not in got["page"]
    assert got["graph"].startswith("Waits for the measurement to finish") and got["ov"] == "held", got


def test_the_earlier_analysis_is_never_called_today_s_before_the_new_figures_are_drawn(app):
    """The closing patch: with the analysis in but its figures not yet fetched, the earlier figures still on show read
    "Analysed again under today's settings" for a moment. Until the new ones are drawn the page says they are coming."""
    c, ctl, tmp = app
    rid, main = _analogue_thd(ctl)
    main = dict(main, analysis="analysed again", reading=[{"page": "thd", "run": rid, "for": "analysis", "state": "reading"}])
    main["present"]["mode"]["analysis"] = "analysed again"
    body = ("QA.S.results.thd = " + json.dumps(main) + "; QA.S.server.view.page = 'thd'; QA.S.server.current.thd = " + json.dumps(rid) + ";"
            " QA.S.server.reading = []; return { page: QA.present.page('thd'), line: QA.pages.runLine('thd') };")
    got = run(tmp, c, ctl, body)
    assert "The new analysis is on its way" in got["page"] and "Recalculated under today’s settings" not in got["page"], got["page"][-600:]
    assert "new analysis on its way" in got["line"], got["line"]


def test_an_earlier_dac_sweep_without_the_chosen_level_is_not_drawn_under_it(app):
    """The closing patch: with a level chosen and an earlier sweep laid on that holds only another, every series of the
    earlier one was drawn under the choice. Nothing is drawn, and the legend says the run has no sweep at that level."""
    c, ctl, tmp = app
    ids, main = _dac_sweeps(ctl)
    body = ("QA.S.results.tvf = " + json.dumps(main) + "; QA.S.server.view.page = 'tvf'; QA.S.server.current.tvf = " + json.dumps(ids[0]) + ";"
            " (QA.S.results.tvf.present.views || []).some(function (v) { if (v.id === 'spectrum' || v.id === 'kept') return false; QA.present.choose('tvf', v.id); return !!QA.present.stim('tvf'); });"
            " var st = QA.present.stim('tvf'), codes = (QA.S.results.tvf.present.stimuli || []).map(function (x) { return x.id; });"
            " if (!st || codes.length < 2) return { skip: true, codes: codes };"
            " var other = JSON.parse(JSON.stringify(QA.S.results.tvf.results)), keep = function (s) { var k = ':' + String(s.key || '') + ':';"
            "   return codes.some(function (c) { return c !== st.id && k.indexOf(':' + c + ':') >= 0; }); };"
            " Object.keys((other.graph || {}).views || {}).forEach(function (v) { other.graph.views[v].series = (other.graph.views[v].series || []).filter(keep); });"
            " ((other.dac || {}).results || []).forEach(function (q) { q.series = (q.series || []).filter(keep); });"
            " QA.S.server.overlays.tvf = ['r0090']; QA.S.overlayData = { r0090: { key: 'k', page: 'tvf', id: 'r0090', res: other } };"
            " document.getElementById('plot').clientWidth = 0; QA.graph.invalidate(); QA.graph.render('tvf'); var M = QA.graph.model();"
            " return { st: st.name, left: M.ovLeftOut || [], laid: M.series.filter(function (s) { return String(s.color).indexOf('--ov') === 0; }).length };")
    got = run(tmp, c, ctl, body)
    assert not got.get("skip"), got
    assert got["laid"] == 0 and got["left"] == [{"id": "r0090", "why": "that run has no sweep at " + got["st"]}], got


def test_the_limits_editor_reads_each_legacy_rule_as_the_grading_does(app):
    """A rule kept under a row's earlier name ("Level", "Channel match, R−L"), or Noise & hum's bare "SNR" from before
    that row named its reference, is graded on today's row (app.terms.rule_reading); the limits editor matches it by
    the same rule (QA.termReading with the run's rows): it shows the grade beside it, never "not read", selects today's
    row and offers it once; and a verdict the run kept under the earlier name meets it (app.limits.verdict_now)."""
    from app import limits as LMT
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": True})
    c.set_limit_rules([{"meas": "noise", "reading": "SNR", "channel": "LR", "min": -500.0},
                       {"meas": "noise", "reading": "SNR against 0 dBV", "channel": "LR", "min": -500.0},
                       {"meas": "thd", "reading": "Level", "channel": "LR", "min": -500.0},
                       {"meas": "thd", "reading": "Channel match, R−L", "channel": "LR", "max": 500.0}])
    for page, now in (("noise", ["SNR re ", "SNR re "]), ("thd", ["RMS level", "Gain matching, R−L"])):
        c.run(page, wait=True, timeout=300)
        res = c.results(page)
        rows = c.readings(page)
        graded = [x["reading"] for x in res["verdict"]["more"]]
        assert all(g.startswith(n) for g, n in zip(graded, now)) and all(x["state"] == "pass" for x in res["verdict"]["more"]), res["verdict"]["more"]
        terms = (ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8")       # (the list of names, as the window loads it)
        html = run(tmp, c, ctl, f"QA.setTerms({terms}); QA.S.server.view.page = '{page}'; QA.S.results.{page} = {json.dumps(res)}; "
                                f"QA.S.readings.{page} = {json.dumps(rows)}; return QA.pages.moreLimits('{page}');")
        assert "not read" not in html and html.count("verdict pass") >= 2, html
        for g in graded:
            # (0.31.0: each option a row by its place in the table, its value that place; the kept rule's own words
            # are an option of their own, value "", only where no row is found for it)
            got = re.findall(r'<option value="(\d*)"(?: data-place="[^"]*")?( selected)?>' + re.escape(g) + "</option>", html)
            assert any(v and sel for v, sel in got) and len(got) <= 2, (g, html)
    # a verdict kept under the earlier name: named as the grading names it today
    res = c.results("thd")
    kept = dict(res["verdict"], more=[dict(x, reading=old) for x, old in zip(res["verdict"]["more"], ("Level", "Channel match, R−L"))])
    assert [x["reading"] for x in LMT.verdict_now("thd", kept, res["results"])["more"]] == ["RMS level", "Gain matching, R−L"]


def test_the_limits_editor_writes_back_a_rule_nobody_touched_as_it_was_kept(app):
    """0.26.0 left this: changing one limit on a reading wrote every kept rule back under today's name of its row. A rule
    the person did not touch is sent exactly as kept; only a rule whose reading the person chooses anew takes today's
    name (0.27.0). The editor still shows and matches every rule by today's name."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": True})
    kept = [{"meas": "thd", "reading": "Level", "channel": "LR", "min": -500.0, "max": None, "margin": 0.0},
            {"meas": "thd", "reading": "Channel match, R−L", "channel": "LR", "min": None, "max": 500.0, "margin": 0.0},
            {"meas": "noise", "reading": "SNR", "channel": "LR", "min": -500.0, "max": None, "margin": 0.0}]
    c.set_limit_rules(kept)
    c.run("thd", wait=True, timeout=300)
    rows = c.readings("thd")
    terms = (ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8")
    st = ctl.state()
    st["view"]["page"] = "thd"
    # (0.31.0: one edit at a time, naming the rule it changes as kept; the rules nobody touched are never sent)
    ans = window_js_async(tmp, "QA.setTerms(" + terms + "); QA.S.readings.thd = " + json.dumps(rows) + """;
      var sent = []; QA.api = function (verb, p, b) { sent.push([verb, p, JSON.parse(JSON.stringify(b))]); return Promise.resolve({ rules: [], curves: {} }); };
      await QA.actions['rule-del']({ dataset: { i: '2' } });
      done(sent);""", st, c.schema())
    assert ans == [["PATCH", "/api/v1/limits/rules", {"index": 2, "was": kept[2], "rule": None, "project": st["project"]["path"]}]], ans
    j = next(k for k, r in enumerate(rows["rows"]) if r[0] == "Gain matching, R−L")
    ans = window_js_async(tmp, "QA.setTerms(" + terms + "); QA.S.readings.thd = " + json.dumps(rows) + """;
      var sent = []; QA.api = function (verb, p, b) { sent.push(JSON.parse(JSON.stringify(b))); return Promise.resolve({ rules: [], curves: {} }); };
      __ls.change.forEach(function (f) { f({ target: { dataset: { rule: 'reading', i: '1' }, value: '""" + str(j) + """' } }); });
      for (var k = 0; k < 6; k++) await Promise.resolve();
      done(sent);""", st, c.schema(), pre="var __ls = {}; document.addEventListener = function (k, f) { (__ls[k] = __ls[k] || []).push(f); };")
    assert ans and ans[-1]["was"] == kept[1] and ans[-1]["index"] == 1 and ans[-1]["rule"]["reading"] == "Gain matching, R−L", ans
    assert {k: v for k, v in ans[-1]["rule"].items() if k != "reading"} == {k: v for k, v in kept[1].items() if k != "reading"}


def test_add_a_limit_never_adds_a_second_rule_on_a_row_kept_under_its_earlier_name(app):
    """(D1) a rule kept under a row's earlier name ("Level") reads today's row ("RMS level"): Add a limit takes another
    row, compared through the same rule the grading uses (QA.termReading)."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": True})
    c.run("thd", wait=True, timeout=300)
    rows = c.readings("thd")
    names = [r[0] for r in rows["rows"]]
    import re as _re
    first = next(r[0] for r in rows["rows"] if _re.match(r"^\s*[-+−]?\d", r[1] or r[2] or ""))
    assert first == "RMS level", first
    c.set_limit_rules([{"meas": "thd", "reading": "Level", "channel": "LR", "min": -500.0}])
    terms = (ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8")
    st = ctl.state()
    st["view"]["page"] = "thd"
    ans = window_js_async(tmp, "QA.setTerms(" + terms + "); QA.S.server.view.page = 'thd'; QA.S.readings.thd = " + json.dumps(rows) + """;
      var sent = []; QA.api = function (verb, p, b) { sent.push(JSON.parse(JSON.stringify(b))); return Promise.resolve({ rules: [], curves: {} }); };
      QA.page = function () { return 'thd'; };
      await QA.actions['rule-add']();
      done(sent);""", st, c.schema())
    assert ans and "was" not in ans[-1] and ans[-1]["rule"]["reading"] not in ("RMS level", "Level"), ans
    assert ans[-1]["rule"]["reading"] in names


def test_two_quick_edits_of_one_limit_rule_in_the_window_keep_both(tmp_path):
    """(0.27.0 left this) Two edits of one rule made before the first came back: each sent the whole list as it last knew
    it, so the second wrote the rule back without the first. Now each is one edit naming the rule it changes, the second
    made on top of the first; the app refuses only an edit made against a rule changed elsewhere meanwhile."""
    rule = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    st = {"project": {"path": "/p"}, "settings": {"moreLimits": {"rules": [rule]}, "limits": {"on": True}}, "view": {"page": "thd"}}
    ans = window_js_async(tmp_path, """
      var kept = JSON.parse(JSON.stringify(QA.S.server.settings.moreLimits.rules)), sent = [];
      var same = function (a, b) { return JSON.stringify(a) === JSON.stringify(b); };
      QA.render = function () {}; QA.toast = function (t) { sent.push({ toast: t }); };
      QA.api = function (verb, p, b) { sent.push(JSON.parse(JSON.stringify(b))); return new Promise(function (ok, no) { setTimeout(function () {
        if (!same(kept[b.index], b.was)) { no({ status: 409, code: 'limit_changed', message: 'changed meanwhile' }); return; }
        kept[b.index] = b.rule; ok({ rules: JSON.parse(JSON.stringify(kept)), curves: {} }); }, 0); }); };
      var setTimeout = function (f) { Promise.resolve().then(f); };
      __ls.change.forEach(function (f) { f({ target: { dataset: { rule: 'max', i: '0' }, value: '2' } }); });
      __ls.change.forEach(function (f) { f({ target: { dataset: { rule: 'min', i: '0' }, value: '-1' } }); });
      for (var k = 0; k < 30; k++) await Promise.resolve();
      done({ sent: sent, kept: kept });""", st, {}, pre="var __ls = {}; document.addEventListener = function (k, f) { (__ls[k] = __ls[k] || []).push(f); };")
    assert not any("toast" in x for x in ans["sent"]), ans
    assert ans["kept"] == [dict(rule, max=2, min=-1)], ans
    assert ans["sent"][1]["was"] == dict(rule, max=2), ans          # the second made on top of the first


# (review F2) the limits editor's edits, against a stand-in for the program that makes them as app/limits.py
# apply_edit does: one edit at a time, refused where `was` is no rule any more, 400 for At least over At most
_FAKE_LIMITS = """
  var server = { rules: JSON.parse(JSON.stringify(QA.S.server.settings.moreLimits.rules)), sent: [], said: [], slow: 0, fail: 0, project: QA.S.server.project.path };
  var key = function (r) { return JSON.stringify([r.meas, r.reading, r.channel || 'LR', r.min === undefined ? null : r.min, r.max === undefined ? null : r.max, +r.margin || 0, r.under || [], r.nth === undefined ? null : r.nth]); };
  QA.render = function () {}; QA.toast = function (t) { server.said.push(t); }; QA.fail = function (e) { server.said.push((e && e.message) || String(e)); };
  var forgot = []; QA.forget = function (id) { forgot.push(id); };
  QA.api = function (verb, p, b) {
    server.sent.push([verb, b === undefined ? null : JSON.parse(JSON.stringify(b))]);
    return new Promise(function (ok, no) { var go = function () {
      if (server.fail > 0) { server.fail -= 1; no({ status: 0, code: 'unreachable', message: 'no answer' }); return; }
      if (verb === 'PATCH') {
        if (b.was === undefined || b.was === null) server.rules.push(b.rule);
        else {
          var i = (b.index >= 0 && b.index < server.rules.length && key(server.rules[b.index]) === key(b.was)) ? b.index : -1;
          if (i < 0) { var hits = []; server.rules.forEach(function (r, k) { if (key(r) === key(b.was)) hits.push(k); }); if (hits.length === 1) i = hits[0]; }
          if (b.project !== undefined && b.project !== server.project) { no({ status: 409, code: 'project_changed', message: 'This limit was edited in another project than the one open now: the edit was not made.' }); return; }
          if (i < 0) { no({ status: 409, code: 'limit_changed', message: 'The limit on ' + b.was.reading + ' was changed meanwhile: your edit was not made. It shows as it is now.' }); return; }
          if (b.rule && b.rule.min !== null && b.rule.max !== null && b.rule.min > b.rule.max) { no({ status: 400, code: 'bad_limit', message: 'at least is above at most' }); return; }
          if (b.rule === null) server.rules.splice(i, 1); else server.rules[i] = b.rule;
        }
      }
      ok({ rules: JSON.parse(JSON.stringify(server.rules)), curves: {} }); };
      var n = server.slow; var tick = function () { if (n-- > 0) Promise.resolve().then(tick); else go(); }; tick(); });
  };
  var row = function (i) { var r = QA.S.server.settings.moreLimits.rules[i];
    return { dataset: { i: String(i), was: JSON.stringify(r), project: QA.S.server.project.path, ops: String(QA.ruleOps()) } }; };
  var edit = function (rw, f, v) { (__ls.change || []).forEach(function (h) { h({ target: { tagName: 'INPUT', value: String(v), dataset: { rule: f, i: rw.dataset.i }, closest: function () { return rw; } } }); }); };
  var settle = async function () { for (var k = 0; k < 400; k++) await Promise.resolve(); };
"""
_PRE = "var __ls = {}; document.addEventListener = function (k, f) { (__ls[k] = __ls[k] || []).push(f); };"


def _limits_state(rules):
    return {"project": {"path": "/p"}, "settings": {"moreLimits": {"rules": rules}, "limits": {"on": True}}, "view": {"page": "thd"}}


_R = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}


def test_limits_editor_three_quick_edits_of_one_row_follow_each_other(tmp_path):
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      server.slow = 5; var rw = row(0);
      edit(rw, 'max', 2); edit(rw, 'min', -1); edit(rw, 'margin', 0.5);
      await settle(); done(server);""", _limits_state([_R]), {}, pre=_PRE)
    assert ans["rules"] == [dict(_R, max=2, min=-1, margin=0.5)] and not ans["said"], ans
    assert [x[1]["was"] for x in ans["sent"]] == [_R, dict(_R, max=2), dict(_R, max=2, min=-1)]


def test_limits_editor_edits_the_second_of_two_equal_rules_where_it_stands(tmp_path):
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      var rw = row(1); edit(rw, 'max', 5); edit(rw, 'min', 0);
      await settle(); done(server);""", _limits_state([_R, _R]), {}, pre=_PRE)
    assert ans["rules"] == [_R, dict(_R, max=5, min=0)] and not ans["said"], ans


def test_limits_editor_an_edit_on_a_row_whose_rule_above_went_meanwhile_lands_on_its_own_rule(tmp_path):
    b = dict(_R, reading="THD", max=-60.0)
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      var rw = row(1); server.rules.splice(0, 1);       // removed elsewhere meanwhile; the state not polled yet
      QA.S.server.settings.moreLimits.rules.splice(0, 1);  // (or polled: the row drawn before still names THD)
      edit(rw, 'max', -70); await settle(); done(server);""", _limits_state([_R, b]), {}, pre=_PRE)
    assert ans["rules"] == [dict(b, max=-70)], ans


def test_limits_editor_a_refused_edit_puts_the_program_s_list_back_in_the_editor(tmp_path):
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      var rw = row(0); edit(rw, 'min', 9);                // above At most 1: refused
      await settle(); done({ server: server, shown: QA.S.server.settings.moreLimits.rules, forgot: forgot });""", _limits_state([_R]), {}, pre=_PRE)
    assert ans["server"]["rules"] == [_R] and ans["shown"] == [_R] and "moreLimits" in ans["forgot"], ans
    assert any("at least is above at most" in x for x in ans["server"]["said"]) and ["GET", None] in ans["server"]["sent"], ans


def test_limits_editor_drops_an_edit_whose_project_is_no_longer_open_and_keeps_going_after_a_failure(tmp_path):
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      server.slow = 5; server.fail = 1; var rw = row(0);
      edit(rw, 'max', 2);                                  // fails: no answer
      edit(rw, 'max', 3);                                  // still sent: one failure never stops the queue
      await settle();
      var rw2 = row(0); server.slow = 20; edit(rw2, 'max', 4); edit(rw2, 'max', 5);
      for (var k = 0; k < 4; k++) await Promise.resolve();  // (the first on its way)
      QA.S.server.project = { path: '/q' };                // another project opened before the second's turn
      await settle(); done(server);""", _limits_state([_R]), {}, pre=_PRE)
    sent = [x for x in ans["sent"] if x[0] == "PATCH"]
    assert [x[1]["rule"]["max"] for x in sent] == [2, 3, 4], ans
    assert ans["rules"] == [dict(_R, max=4)] and any("another project is open now" in x for x in ans["said"]), ans


def test_limits_editor_sends_the_project_it_was_made_in_and_says_a_refusal(tmp_path):
    """(closing G3) each edit carries the project its row was drawn in; the program refusing it (another open by the
    time it arrives), the window says so and shows the open project's list."""
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      var rw = row(0); server.project = '/q';             // the program has another project open by then
      edit(rw, 'max', 2); await settle(); done({ server: server, shown: QA.S.server.settings.moreLimits.rules });""", _limits_state([_R]), {}, pre=_PRE)
    patch = [x for x in ans["server"]["sent"] if x[0] == "PATCH"]
    assert patch and patch[0][1]["project"] == "/p" and ans["server"]["rules"] == [_R], ans
    assert any("another project than the one open now" in x for x in ans["server"]["said"]) and ["GET", None] in ans["server"]["sent"]


def test_limits_editor_a_reply_keeps_what_is_being_typed_in_another_box(tmp_path):
    """(closing G1) every reply put every box of the editor back to its drawn value: tab out of At most, begin typing
    At least, and the reply to the first edit erased the second before it was sent. Only a refused edit's box goes back,
    and never one with the keyboard."""
    ans = window_js_async(tmp_path, _FAKE_LIMITS + """
      var mk = function (f, v) { return { tagName: 'INPUT', value: v, dataset: { rule: f, i: '0' }, getAttribute: function () { return ''; } }; };
      var atMost = mk('max', '2'), atLeast = mk('min', '');
      document.querySelectorAll = function () { return [atMost, atLeast]; };
      document.querySelector = function (q) { return q.indexOf('"max"') >= 0 ? atMost : q.indexOf('"min"') >= 0 ? atLeast : null; };
      server.slow = 10; var rw = row(0);
      (__ls.change || []).forEach(function (h) { h({ target: Object.assign(atMost, { closest: function () { return rw; } }) }); });
      document.activeElement = atLeast; atLeast.value = '-3';  // At least being typed while the first edit is on its way
      await settle();
      var kept = atLeast.value;
      (__ls.change || []).forEach(function (h) { h({ target: Object.assign(atLeast, { closest: function () { return rw; } }) }); });
      await settle(); done({ server: server, kept: kept });""", _limits_state([_R]), {}, pre=_PRE)
    assert ans["kept"] == "-3" and ans["server"]["rules"] == [dict(_R, max=2, min=-3)], ans


def test_limits_editor_a_result_chosen_takes_the_place_its_option_was_drawn_with(tmp_path):
    """(closing G2) the Result menu looked its choice up in the readings as they were when chosen: a run ending while the
    menu was open, one row more above, put the limit on another reading. Each option carries its whole place."""
    rows = {"rows": [["Gain", "1 dB", "1 dB"], ["THD", "-80 dB", "-81 dB"]], "places": [{"reading": "Gain"}, {"reading": "THD"}]}
    ans = window_js_async(tmp_path, "QA.S.readings.thd = " + json.dumps(rows) + ";" + _FAKE_LIMITS + """
      var rw = row(0);
      QA.S.readings.thd = { rows: [["RMS level", "0 dBV", "0 dBV"]].concat(QA.S.readings.thd.rows), places: [{ reading: "RMS level" }].concat(QA.S.readings.thd.places) };
      var opt = { dataset: { place: JSON.stringify({ reading: 'THD' }) } };   // the option drawn for THD, value 1
      (__ls.change || []).forEach(function (h) { h({ target: { tagName: 'SELECT', value: '1', options: [null, opt], selectedIndex: 1, dataset: { rule: 'reading', i: '0' }, closest: function () { return rw; } } }); });
      await settle(); done(server);""", _limits_state([_R]), {}, pre=_PRE)
    assert ans["rules"][0]["reading"] == "THD", ans


def test_limits_editor_two_quick_adds_take_two_rows_and_a_zero_is_a_figure(tmp_path):
    rows = {"rows": [["Gain", "0.00 dB", "1.50 dB"], ["Offset", "—", "2.00 mV"], ["THD", "-80 dB", "-81 dB"]],
            "places": [{"reading": "Gain"}, {"reading": "Offset"}, {"reading": "THD"}]}
    ans = window_js_async(tmp_path, "QA.S.readings.thd = " + json.dumps(rows) + ";" + _FAKE_LIMITS + """
      QA.page = function () { return 'thd'; }; server.slow = 5;
      QA.actions['rule-add'](); QA.actions['rule-add']();
      await settle(); done(server);""", _limits_state([]), {}, pre=_PRE)
    # (Gain from its left 0, not the right 1.5; Offset from its right behind the left dash; each rounded up a tenth)
    assert [(r["reading"], r["max"]) for r in ans["rules"]] == [("Gain", 0.1), ("Offset", 2.1)], ans


def test_add_a_limit_with_every_row_used_adds_nothing_and_says_why(tmp_path):
    """(0.27.0 left this) With every row that has a figure already limited, Add a limit added a second rule on the first
    row. Nothing is added now, and the window says why."""
    rows = {"rows": [["Gain", "1.00 dB", ""], ["DUT filter", "sharp", ""], ["Peak, true (between samples)", "1.2 V", "1.3 V"],
                     ["  sample peak", "1.0 V", "1.1 V"]]}
    rows["places"] = [{"reading": "Gain"}, None, {"reading": "Peak, true (between samples)"},
                      {"reading": "sample peak", "under": ["Peak, true (between samples)"]}]
    used = [{"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 2.0, "margin": 0.0},
            {"meas": "thd", "reading": "Peak, true (between samples)", "channel": "LR", "min": None, "max": 2.0, "margin": 0.0}]
    st = {"project": {"path": "/p"}, "settings": {"moreLimits": {"rules": used}, "limits": {"on": True}}, "view": {"page": "thd"}}
    body = "QA.S.readings.thd = " + json.dumps(rows) + """;
      var sent = []; QA.api = function (verb, p, b) { sent.push(b); return Promise.resolve({ rules: [], curves: {} }); };
      QA.toast = function (t) { sent.push({ toast: t }); }; QA.page = function () { return 'thd'; }; QA.render = function () {};
      await QA.actions['rule-add']();
      done(sent);"""
    ans = window_js_async(tmp_path, body, st, {})
    assert len(ans) == 1 and ans[0]["rule"]["reading"] == "sample peak" and ans[0]["rule"]["under"] == ["Peak, true (between samples)"], ans
    st["settings"]["moreLimits"]["rules"] = used + [dict(used[0], reading="sample peak", under=["Peak, true (between samples)"])]
    ans = window_js_async(tmp_path, body, st, {})
    assert ans == [{"toast": "Every result with a figure here has a limit already: none added."}], ans


def test_the_window_finds_a_limit_rule_s_row_as_the_program_does(tmp_path):
    """One rule, two places: the limits editor's QA.ruleRowIndex and the grading (app/limits.py) fed the same rules and
    rows find the same row for each: a rule with a place, a rule kept without one (the last of a repeated name, a
    stripped sub-row's name reading none), a rule kept under an earlier name of its row."""
    from app import limits as LM
    from app import terms as TM
    rows = [["RMS level", "1 dBV", "1 dBV"], ["Peak, true (between samples)", "1.2 V", "1.3 V"], ["  sample peak", "1.0 V", "1.1 V"],
            ["Maximum output", "10 W", "11 W"], ["  re rated output", "-1 dB", "-2 dB"], ["Dynamic headroom", "1 dB", "1 dB"],
            ["  re rated output", "-5 dB", "-6 dB"], ["THD+N at 1 kHz", "-80 dB", "-81 dB"], ["THD+N at 1 kHz", "-60 dB", "-61 dB"],
            ["DUT filter", "sharp", ""]]
    places = LM.row_addresses(rows)
    rules = [dict(p, meas="thd") for p in places if p] + [
        {"meas": "thd", "reading": "Level"}, {"meas": "thd", "reading": "sample peak"}, {"meas": "thd", "reading": "re rated output"},
        {"meas": "thd", "reading": "THD+N at 1 kHz"}, {"meas": "thd", "reading": "THD+N at 1 kHz", "nth": 5},
        {"meas": "thd", "reading": "re rated output", "under": ["Nowhere"]}, {"meas": "thd", "reading": "No such row"}]

    def py(rule):
        if LM.placed(rule):
            return LM.rule_row("thd", rows, rule)
        name = TM.rule_reading("thd", rule["reading"], {r[0]: r for r in rows})
        hits = [i for i, r in enumerate(rows) if r[0] == name]
        return hits[-1] if hits and not TM.typed_row(name) else None
    want = [py(r) for r in rules]
    terms = (ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8")
    got = window_js(tmp_path, "QA.setTerms(" + terms + "); var places = " + json.dumps(places) + "; return " + json.dumps(rules)
                    + ".map(function (r) { var i = QA.ruleRowIndex('thd', r, places); return i < 0 ? null : i; });", {}, {}, {})
    assert got == want, (got, want)
    assert want[len([p for p in places if p])] == 0                 # "Level", kept before: today's "RMS level"
    assert want[-6] is None and want[-5] is None and want[-4] == 8   # a stripped sub-row reads none; the last of two


def test_the_window_moves_a_tone_onto_the_bin_the_analyzer_plays(tmp_path):
    """(0.48.0) QA.binCentred gives what qa403/signals.py bin_centred plays, half-bin ties included (Python rounds them to
    the even bin: 1054.6875 Hz at 48 kHz on 1024 points is 1031.25 Hz, where the window said 1078.13 Hz), and a bin that
    repeats too soon is left for the same neighbour."""
    from qa403 import signals as SG
    cases = [(1054.6875, 48000, 1024), (1078.125, 48000, 1024), (1000, 48000, 131072), (3000, 48000, 16384), (6000, 96000, 16384),
             (23.4375, 48000, 2048), (46.875, 48000, 2048), (12000, 48000, 4096), (1, 48000, 1024), (997, 192000, 65536),
             (2.9296875, 48000, 16384), (750, 48000, 1024)]
    want = [SG.bin_centred(f, fs, n) for f, fs, n in cases]
    assert want[0] == 1031.25, want
    got = window_js(tmp_path, "return " + json.dumps(cases) + ".map(function (c) { return QA.binCentred(c[0], c[1], c[2]); });", {}, {}, {})
    assert got == want, list(zip(cases, got, want))


def test_a_rule_saved_under_a_parent_s_earlier_name_finds_its_row_in_both_places(tmp_path):
    """(0.48.0) A rule saved on a row under a parent the list has since renamed ("its level" under "Tone heard at", now
    "Measured carrier frequency") finds the same row as before, in the grading (app/limits.py) and in the window's
    QA.ruleRowIndex alike; nothing stored is rewritten."""
    from app import limits as LM
    rows = [["Speed error", "0.1 %", "0.1 %"], ["Measured carrier frequency", "3150 Hz", "3150 Hz"], ["  its level", "-10 dBV", "-10 dBV"]]
    places = LM.row_addresses(rows)
    rules = [{"meas": "wf", "reading": "its level", "under": ["Tone heard at"]},
             {"meas": "wf", "reading": "its level", "under": ["Measured carrier frequency"]},
             {"meas": "wf", "reading": "its level", "under": ["Speed error"]}]
    want = [LM.rule_row("wf", rows, r) for r in rules]
    assert want == [2, 2, None], want
    terms = (ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8")
    got = window_js(tmp_path, "QA.setTerms(" + terms + "); var places = " + json.dumps(places) + "; return " + json.dumps(rules)
                    + ".map(function (r) { var i = QA.ruleRowIndex('wf', r, places); return i < 0 ? null : i; });", {}, {}, {})
    assert got == want, (got, want)


def test_the_limits_editor_shows_no_grade_beside_a_rule_moved_to_another_place(tmp_path):
    """(review F5) the editor matched a graded rule to its row by reading, channels and bounds, not by the place: a rule
    moved from the steady "re rated output" to the burst one kept the steady one's PASS until the next results."""
    rows = {"rows": [["Gain there", "1 dB", "1 dB"], ["  re rated output", "-1.00 dB", "-1.00 dB"], ["Dynamic headroom", "1 dB", "1 dB"],
                     ["  re rated output", "-5.00 dB", "-5.00 dB"]],
            "places": [{"reading": "Gain there"}, {"reading": "re rated output", "under": ["Gain there"]}, {"reading": "Dynamic headroom"},
                       {"reading": "re rated output", "under": ["Dynamic headroom"]}]}
    rule = {"meas": "maxout", "reading": "re rated output", "under": ["Dynamic headroom"], "channel": "LR", "min": -2.0, "max": None, "margin": 0.0}
    graded = dict(rule, under=["Gain there"], values={"L": -1.0, "R": -1.0}, unit="dB", passes={"L": True, "R": True}, state="pass", ok=True,
                  marginal={}, by={}, bounds={}, least={})
    st = {"project": {"path": "/p"}, "settings": {"limits": {"on": True, "maxout": None}, "moreLimits": {"rules": [rule]}, "maxout": {}},
          "current": {"maxout": "r0001"}, "view": {"page": "maxout"}, "results": {}, "stamps": {}}
    html_ = window_js(tmp_path, "QA.S.readings.maxout = " + json.dumps(rows) + "; QA.S.results.maxout = " + json.dumps({"runId": "r0001", "results": {"x": 1}, "verdict": {"pass": True, "more": [graded]}})
                      + "; QA.resultsOn = function () { return QA.S.results.maxout; }; return QA.pages.moreLimits('maxout');", st, {}, {})
    assert "verdict pass" not in html_.split("data-name=\"Limits on other readings\"")[1], html_[-1500:]
    graded["under"] = ["Dynamic headroom"]                         # (graded at its own place: its grade beside it)
    html_ = window_js(tmp_path, "QA.S.readings.maxout = " + json.dumps(rows) + "; QA.S.results.maxout = " + json.dumps({"runId": "r0001", "results": {"x": 1}, "verdict": {"pass": True, "more": [graded]}})
                      + "; QA.resultsOn = function () { return QA.S.results.maxout; }; return QA.pages.moreLimits('maxout');", st, {}, {})
    assert "verdict pass" in html_.split("data-name=\"Limits on other readings\"")[1], html_[-1500:]


def test_the_limits_editor_shows_a_rule_on_a_sub_row_by_its_place(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(limits={"on": True})
    c.run("thd", wait=True, timeout=300)
    rows = c.readings("thd")
    i = next(k for k, r in enumerate(rows["rows"]) if r[0] == "  sample peak")
    ctl.edit_limit_rule({"rule": dict(rows["places"][i], meas="thd", channel="LR", min=None, max=100.0, margin=0.0)})
    st = ctl.state()
    st["view"]["page"] = "thd"
    html_ = window_js(tmp, "QA.S.readings.thd = " + json.dumps(rows) + "; return QA.pages.moreLimits('thd');", st, c.schema(), {})
    # (review F11) the closed box cut the part that tells the place apart: its title and a line under it hold it whole
    assert re.search(r'<select data-rule="reading"[^>]*title="Peak, true \(between samples\) · sample peak"', html_), html_[-3000:]
    assert '<span class="muted rule-place">Peak, true (between samples) · sample peak</span>' in html_
    sel = re.search(r'<select data-rule="reading"[^>]*>(.*?)</select>', html_, re.S).group(1)
    assert re.search(r'<option value="' + str(i) + r'" data-place="[^"]*" selected>Peak, true \(between samples\) · sample peak</option>', sel), sel
    assert '<option value="" selected>' not in sel


def test_a_converter_run_s_plan_before_run_is_the_planner_s_own_count_and_refusal(tmp_path):
    """(0.29.0 left this) A converter run's hints gave no count, and a DAC sweep's Sweep points row was marked red by
    the analogue plan's count. One function in the program (app.dacsource.plan_summary, in GET /state's dac.plan) gives
    the window the plan: each case the hint tells apart is held to the planner's own output (app.dacsource.plans); the
    window adds the count to 0.29.0's sentence, or says the refusal in its own words and marks the row red for it alone."""
    import copy
    from app import dacsource as DS
    from app import settings as ST
    s0 = ST.defaults()
    s0["dac"].update(source="Test files", format="PCM")

    def tones(s, m):
        try:
            ps = DS.plans(m, s)
        except Exception as e:                                   # noqa: BLE001
            return {"refused": str(getattr(e, "words", None) or e)}
        if m == "trend":
            return {"samples": len([p for p in ps if p.name.startswith("stab:")])}
        head = ("f:", "dsd:f:") if m == "tvf" else ("xt:",)
        return {"points": len({p.spec.freq for p in ps if p.name.startswith(head)})}
    cases = {"tvf ISO": ("tvf", dict(pts="ISO", start=100.0, stop=5000.0)), "tvf ISO3": ("tvf", dict(pts="ISO3", start=100.0, stop=110.0)),
             "tvf PPO": ("tvf", dict(pts="3", start=100.0, stop=5000.0)),
             "tvf Custom": ("tvf", dict(pts="Custom", start=100.0, stop=5000.0, list="5000, 100, 100, 30000")),
             "xtalk ISO": ("xtalk", dict(pts="ISO", start=100.0, stop=5000.0)), "xtalk 1": ("xtalk", dict(pts="1", start=100.0, stop=200.0)),
             "trend": ("trend", dict(duration=600.0, every=10.0)), "trend long": ("trend", dict(duration=1e6, every=0.0))}
    seen = {}
    for k, (m, g) in cases.items():
        s = copy.deepcopy(s0)
        s[m].update(g)
        got, want = DS.plan_summary(m, s), tones(s, m)
        assert {x: got[x] for x in want} == want, (k, got, want)
        if "refused" not in got:
            assert got["parts"] == len(DS.plans(m, s)), (k, got)
        seen[k] = got
    assert seen["tvf ISO3"]["points"] > 2                        # a narrow span, valid: AES17's own sweep, never red
    assert "refused" in seen["trend long"] and "Shorten Measurement duration" in seen["trend long"]["refused"]
    assert seen["trend"]["spacingS"] > 0
    d = copy.deepcopy(s0)
    d["dac"]["format"] = "DSD"
    assert DS.plan_summary("tvf", d)["points"] == tones(d, "tvf")["points"] and "refused" in DS.plan_summary("xtalk", d)
    assert DS.plan_summary("thd", s0) is None
    js = window_js(tmp_path, "var c = QA.dacCounted; return [c({points: 9}), c({refused: 'No.'}), c(null),"
                   " QA.dacLogged({samples: 61, spacingS: 10}), QA.dacLogged({refused: 'Shorten it.'}), QA.dacLogged(null)];", {}, {}, {})
    assert js[0] == {"fact": "9 tones"} and js[1] == {"bad": "No."} and js[2] == {}
    assert js[3]["fact"] == " · from a DAC: 61 logged samples, about 10.0 s apart: about 10.0 min from first to last." and js[4] == {"bad": " · Shorten it."}
    # (fix 2, item 8) the span said against Measurement duration only where it is longer, and files only where files play:
    # 60 s at 10 s from an audio device is seven samples over 60 s; from test files each sample a file, further apart
    lg = window_js(tmp_path, "var S = function (src) { return { dac: { source: src, player: 'This computer', format: 'PCM', rate: 48000, acquisitionS: 1.4, waitS: 2 }, trend: { duration: 60, every: 10 } }; };"
                   " return [QA.dacLogged({samples: 7, spacingS: 10}, S('Audio device')), QA.secs(10), QA.secs(60), QA.dacPartS(S('Test files')),"
                   " QA.dacLogged({samples: 7, spacingS: 1}, S('Test files')), QA.secs(QA.dacPartS(S('Test files'))), QA.secs(6 * QA.dacPartS(S('Test files')))];", {}, {}, {})
    assert lg[0] == {"fact": f"1:00 · from a DAC: 7 logged samples, about {lg[1]} apart: about {lg[2]} from first to last."}, lg
    if lg[3] > 1:
        tail = ", longer than Measurement duration." if 6 * lg[3] > 60 else "."
        assert lg[4] == {"fact": f"1:00 · from a DAC: 7 logged samples, about {lg[5]} apart (each plays as its own file): about {lg[6]} from first to last{tail}"}, lg
    # (review F8) DSD Data logging says the plan's own refusal, and that marks it red
    st = {"project": {"path": "/p"}, "settings": json.loads(json.dumps(d)), "view": {"page": "trend"}, "analyzer": {"rate": 48000, "connected": True},
          "dac": {"plan": {"trend": DS.plan_summary("trend", d)}}, "changes": {}, "current": {}, "presets": {}, "stamps": {}}
    html_ = window_js(tmp_path, "return QA.panels('trend');", st, {"groups": {}}, {})
    i = html_.index('data-set="trend.duration"')
    row = html_[html_.rindex('<div class="row', 0, i):html_.index('<div class="row', i)]
    assert "Data logging has no DSD form yet: choose PCM for it." in row and re.search(r'class="[^"]*\bbad\b', row), row[:1200]
    assert js[5] == {"warn": " · from a DAC, at most 120 logged samples; a time too long for them is refused when Run is pressed."}


def test_undo_and_the_other_settings_replies_install_their_plan_and_a_converter_level_sweep_has_no_time(app):
    """(closing G6a, b, d) Undo, Redo, Defaults and Revert installed settings without the plan, so the earlier count,
    refusal or time stood until the next poll; a converter's level sweep showed a time from the analogue plan; files the
    person plays were said to be logged at a spacing nothing holds them to."""
    c, ctl, tmp = app
    c.new_project("Replies")
    c.set(dac={"source": "Test files", "format": "PCM"})
    c.set(tvf={"pts": "3", "start": 100.0, "stop": 5000.0})
    st = ctl.state()
    r = c.request("POST", "/api/v1/settings/undo")
    assert r["dacPlan"]["tvf"] == ctl.state()["dac"]["plan"]["tvf"]
    ans = window_js_async(tmp, "QA.post = function () { return Promise.resolve(" + json.dumps(r) + "); }; QA.render = function () {};"
                          " QA.S.server.dac.plan = { tvf: { points: 999, parts: 999 } };"
                          " await QA.actions['settings-undo'](); var a = QA.S.server.dac.plan.tvf;"
                          " QA.post = function () { return Promise.resolve(" + json.dumps(dict(r, dacPlan=None)) + "); };"
                          " await QA.actions['settings-redo'](); done([a, QA.S.server.dac.plan]);", st, c.schema())
    assert ans[0] == r["dacPlan"]["tvf"] and ans[1] == {}, ans
    js = window_js(tmp, "return [QA.estimate('tvl'), QA.dacLogged({samples: 5, spacingS: 60}, {dac: {source: 'Test files', player: 'I play them'}}),"
                   " QA.dacPlan('tvf', QA.settings(), {})];", ctl.state(), c.schema(), {})
    assert js[0] is None and js[1] == {"fact": " · from a DAC: 5 logged samples."} and js[2] is None, js


def test_a_dac_sweep_s_narrow_valid_span_is_not_marked_and_its_hint_counts_the_plan(app):
    """(0.29.0 left this) a DAC sweep's Sweep points row was marked red by the analogue plan's count: a valid narrow span
    (AES17's own sweep, Start and Stop frequency not used) was marked. The row is red only for what the DAC plan
    refuses, and its hint gives the plan's count."""
    from app import dacsource as DS
    c, ctl, tmp = app
    c.new_project("DAC sweep")
    c.set(dac={"source": "Test files", "format": "PCM"})
    c.set(tvf={"pts": "ISO", "start": 1010.0, "stop": 1100.0})      # (no ISO point between: the analogue plan has none)
    st = ctl.state()
    st["view"]["page"] = "tvf"
    n = DS.plan_summary("tvf", ctl.get_settings())["points"]
    assert st["dac"]["plan"]["tvf"] == DS.plan_summary("tvf", ctl.get_settings()) and st["dac"]["plan"]["tvf"]["points"] == n
    out = window_js(tmp, "return QA.panels('tvf');", st, c.schema(), {})
    i = out.index('data-set="tvf.pts"')
    row = out[out.rindex('<div class="row', 0, i):out.index('<div class="row', i) if '<div class="row' in out[i:] else len(out)]
    pl = st["dac"]["plan"]["tvf"]
    hz = window_js(tmp, f"return [QA.hzShort({pl['firstHz']}), QA.hzShort({pl['lastHz']})];", st, c.schema(), {})
    assert f"{n} tones from {hz[0]} to {hz[1]}" in re.sub(r"<[^>]+>", "", row).replace("\u00a0", " "), row[:1500]
    assert not re.search(r'class="[^"]*\bbad\b', row), row[:1500]
    nav = window_js(tmp, "return QA.pages.nav();", st, c.schema(), {})       # (the page's line in the list: the plan's count too)
    assert f"{n} frequencies · " in nav and "0 frequencies" not in nav, nav[:3000]
    # (review F8) the time beside the Sweep panel's title: the plan's parts, each a part's time, never the analogue plan's;
    # the Crosstalk sweep's line names what its plan plays, not Start to Stop; the settings' reply carries the plan
    parts = DS.plan_summary("tvf", ctl.get_settings())["parts"]
    chip = window_js(tmp, "return ['≈ ' + QA.secs(" + str(parts) + " * QA.dacPartS(QA.settings())), QA.panels('tvf')];", st, c.schema(), {})
    assert f'class="panel-chip"' in chip[1] and f">{chip[0]}</span>" in chip[1], chip[0]
    xt = DS.plan_summary("xtalk", ctl.get_settings())["points"]
    assert f"{xt} frequencies · " in nav and "1.01 kHz – 1.10 kHz" not in nav
    r = c.set(xtalk={"pts": "1", "start": 100.0, "stop": 200.0})
    assert r["dacPlan"]["xtalk"] == DS.plan_summary("xtalk", ctl.get_settings())
    st2 = ctl.state()
    st2["dac"]["plan"] = {}
    none = window_js(tmp, "return QA.panels('tvf');", st2, c.schema(), {})
    assert ">≈ " not in none.split('data-panel="stepped"')[1].split("</h2>")[1][:400]      # (no plan here yet: no time)


def test_a_dac_sweep_s_points_are_the_plan_s_for_each_choice(tmp_path):
    """(0.29.0) What a converter sweep plays for each choice of Sweep points, held to the
    DAC plan's own output (app.dacsource.plans) for one example: AES17's own sweep for the ISO choices, Start and Stop
    frequency aside; the other choices from Start to Stop frequency, a low and a top tone and 997 Hz added; your list
    sorted, doubles dropped, none above the band edge; DSD its own points, the list not used, and crosstalk and Data
    logging not made from DSD; Data logging's hint says the plan's most logged samples."""
    import copy
    from app import dacsource as DS
    from app import settings as ST
    s0 = ST.defaults()
    s0["dac"].update(source="Test files", format="PCM")
    plan = lambda s, m="tvf": sorted({float(p.name.split(":")[1]) for p in DS.plans(m, s, l1_dbfs=0.0, input_bits=24)  # noqa: E731
                                      if p.name.startswith(("f:", "dsd:f:"))} if not p_dsd(s) else
                                     {float(p.name.split(":")[2]) for p in DS.plans(m, s, l1_dbfs=0.0, input_bits=24) if p.name.startswith("dsd:f:")})
    p_dsd = lambda s: s["dac"]["format"] == "DSD"  # noqa: E731
    cases = {"ISO": dict(pts="ISO", start=100.0, stop=5000.0), "PPO": dict(pts="3", start=100.0, stop=5000.0),
             "Custom": dict(pts="Custom", start=100.0, stop=5000.0, list="5000, 100, 100, 30000")}
    got = {}
    for k, g in cases.items():
        s = copy.deepcopy(s0)
        s["tvf"].update(g)
        got[k] = plan(s)
    assert got["ISO"][0] == 20.0 and 100.0 not in got["ISO"]                          # Start and Stop aside
    assert 100.0 in got["PPO"] and 5000.0 in got["PPO"] and 20.0 in got["PPO"] and 997.0 in got["PPO"]  # from Start to Stop, added
    assert got["Custom"] == sorted(set(got["Custom"])) and 30000.0 not in got["Custom"] and got["Custom"].count(100.0) == 1
    d = copy.deepcopy(s0)
    d["dac"]["format"] = "DSD"
    d["tvf"].update(pts="Custom", list="5000, 100")
    assert 100.0 not in plan(d) and plan(d)[0] == 20.0                                  # the list not used
    for m in ("xtalk", "trend"):
        with pytest.raises(Exception):
            DS.plans(m, d, l1_dbfs=0.0, input_bits=24)
    # (what each choice plays from a DAC, in the setting's topic; the settings a run does not use, warned of on the page)
    topic = " ".join(HELP["topics"]["points"]["paras"])
    assert "AES17" in topic, topic
    panels = (JS / "panels.js").read_text(encoding="utf-8")
    assert f"at most {DS.STAB_MOST} logged samples" in panels and "Data logging has only PCM test signals" in panels


def test_a_sequence_step_s_dut_input_word_length_cleared_is_not_entered(app):
    """(0.39.0, fix 2 item 11) Clearing DUT input word length in a DAC sequence step's box is "not entered" (0), as on
    the DAC page: never refused as not a number."""
    c, ctl, tmp = app
    c.new_project("Creator", dut="none")
    raw = {"name": "Word length", "session": {"dut": "none"}, "steps": [{"name": "THD", "meas": "thd", "settings": {"dac": {"inputBits": 16}}}]}
    ans = run(tmp, c, ctl, "var cr = QA.creator.openImport(" + json.dumps(raw) + ", null, 'a.json'); QA.S.ui.creator = cr; cr.open = 0;"
              " QA.creator.write(0, 'dac', 'inputBits', '', null);"
              " return [JSON.stringify(cr.draft.steps[0].settings || {}), JSON.stringify(cr.fieldErr || {})];")
    assert json.loads(ans[0]).get("dac", {}).get("inputBits") == 0 and ans[1] == "{}", ans


def test_a_dac_page_with_generator_chosen_says_one_thing_everywhere(app):
    """(0.39.0, fix 2 item 14) The DAC page as first opened with Signal source Generator: its line, the navigator, the
    Generator's hover and Next run say one thing: the measurements play from the analyzer and the page is not in use;
    to measure a DAC, Audio device or File playback. Nothing says the analyzer's outputs stay silent."""
    c, ctl, tmp = app
    c.new_project("Generator", dut="none")
    c.set(dac={"source": "Analyzer outputs"})
    st = ctl.state()
    st["view"]["page"] = "dac"
    ans = window_js(tmp, "return [QA.pages.runLine('dac'), QA.pages.nav(), QA.panels('dac'), QA.pages.nextRun ? QA.pages.nextRun('dac') : ''];", st, c.schema(), {})
    line, nav, panels, nxt = (html.unescape(x or "") for x in ans)
    assert line == "Not run yet · generator chosen under Signal source: the measurements play from the analyzer and this page is not in use; to measure a DAC, choose Audio device or File playback there", line
    assert "Not in use · Generator chosen" in nav
    assert "The analyzer’s outputs play the signal; a DAC is not measured" in panels
    assert "stay silent" not in line and "stay silent" not in nxt and "No digital source chosen" not in nxt


def test_a_low_level_waveform_s_lsb_axis_says_its_word_length(app):
    """(0.39.0, fix 2 item 19) The Low-level signals waveform's axis in LSB says at which word length (the codes'
    as played, 24 bits), so nobody reads its ±256 as 16-bit LSBs."""
    import re as _re
    src = (Path(__file__).resolve().parent.parent / "app" / "ui" / "js" / "graph.js").read_text(encoding="utf-8")
    assert _re.search(r"if \(yUnit === 'LSB' && bitsPlayed > 0\) M\.yUnit = 'LSB at ' \+ bitsPlayed \+ ' bits';", src)
    assert "const bitsPlayed = +((((res || {}).dac || {}).record || {}).bits) || 0;" in src      # (the run's own, as played)


def test_the_window_s_peak_at_the_inputs_is_the_application_s_over_levels_ranges_and_gains(app):
    """0.41.0: with +10 dB before both inputs and 10 V RMS asked for at the device's output, the window worked out 14.14 V
    peak at the analyzer's inputs where the application's refusal works out 44.72 V: it left out the gain before the
    inputs, and so did its range warning ("Too small for the ... dBV signal"). The window's figure is the application's
    (engine.input_peak_v), its refusal the application's (engine.drive_of), and the signal its range hint holds against
    a range is the level at the inputs, over a grid of levels (the line's boundary among them), input ranges and gains
    (each channel's own): stricter than 0.40.0 behind a preamp, and no longer flagging behind a divider what the
    inputs take."""
    import copy
    from app import engine as E
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8.0})
    line = 40 / math.sqrt(2)                                              # the RMS whose peak is the line, 28.28 V
    gains = [(0.0, 0.0), (10.0, 10.0), (20.0, 0.0), (0.0, 20.0), (-20.0, -20.0), (-20.0, 0.0), (6.0, -6.0), (-6.0, -6.0)]
    levels = [("Output volts", 0.5), ("Output volts", 2.0), ("Output volts", 10.0), ("Output volts", 28.0),
              ("Output volts", line * (1 - 1e-7)), ("Output volts", line), ("Output volts", line * (1 + 1e-7)),
              ("Output volts", 40.0), ("Output watts", 1.0), ("Output watts", 50.0), ("Output watts", 190.0)]
    cases = [{"extL": gl, "extR": gr, "drive": by, "x": x, "range": rng}
             for gl, gr in gains for by, x in levels for rng in (0, 12, 24, 36, 42)]
    got = run(tmp, c, ctl, """
      var cases = """ + json.dumps(cases) + """, out = [], S0 = QA.S.server.settings;
      cases.forEach(function (k) {
        var s = JSON.parse(JSON.stringify(S0));
        s.path.extL = k.extL; s.path.extR = k.extR; s.thd.drive = k.drive; s.thd.range = k.range;
        if (k.drive === 'Output volts') s.thd.outV = k.x; else s.thd.outW = k.x;
        QA.S.server.settings = s;
        var d = QA.drive('thd', s), h = QA.panels('thd').replace(/<[^>]+>/g, ' ');
        var small = /Too small for the\\s+(\\S+)\\s+dBV\\s+signal/.exec(h), spare = /The\\s+(\\S+)\\s+dBV\\s+signal has/.exec(h);
        var asDev = /as before version|at the device;/.exec(h);
        out.push({ peakV: d ? d.peakV : null, err: d ? d.err : null, targetDbv: d ? d.targetDbv : null,
                   small: small ? small[1] : null, spare: spare ? spare[1] : null, asDev: asDev ? asDev[1] : null });
      });
      QA.S.server.settings = S0;
      return out;""")
    assert len(got) == len(cases)

    def settings_of(k):
        s = copy.deepcopy(ctl.settings)
        s["path"].update(extL=k["extL"], extR=k["extR"])
        s["thd"].update(drive=k["drive"], range=k["range"], **({"outV": k["x"]} if k["drive"] == "Output volts" else {"outW": k["x"]}))
        return s, E._out_dbv(k["x"], k["drive"], E.load_ohms(s))
    for k, w in zip(cases, got):                                          # the refusal: the application's
        s, top = settings_of(k)
        assert w["targetDbv"] == pytest.approx(top, abs=1e-9), k
        try:
            E.drive_of("thd", s)
            refused = None
        except E.MeasureError as e:
            refused = str(e)
        assert (w["err"] is not None) == (refused is not None), (k, w, refused)
        if refused:
            said = float(w["err"].split(" is ")[1].split(" V peak")[0])
            assert said == pytest.approx(float(refused.split(" is ")[1].split(" V peak")[0]), abs=0.051), (k, w, refused)
    for k, w in zip(cases, got):                                          # the figure and the range hint's signal
        s, top = settings_of(k)
        app_peak = E.input_peak_v(top, s)
        assert w["peakV"] == pytest.approx(app_peak, rel=1e-9), (k, w)
        at_inputs = 20 * math.log10(app_peak / math.sqrt(2))           # the level the range reads, dBV
        assert (w["small"] is not None) == (k["range"] < at_inputs), (k, w, at_inputs)   # "it will clip"
        assert w["asDev"] is None, (k, w)
        for fig in (w["small"], w["spare"]):                              # the signal's figure, where the hint gives it
            if fig is not None:
                assert float(fig.replace("−", "-")) == pytest.approx(at_inputs, abs=0.051), (k, w)


def test_the_window_s_input_checks_are_the_application_s_on_the_other_pages(app):
    """The same, beyond Level & distortion: Square & triangle response's DUT output voltage (the run's own rule, its
    overshoot budgeted, the figure on the inputs: wave.level_problem), a level sweep with its own levels typed with a
    unit ("500m"), the two-tone page (IMD at the output), and a sequence step that connects its own load (the creator's
    preview, as the run connects it: LV.with_load)."""
    import copy
    from app import engine as E
    from app import levels as LV
    from app import wave as WV
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 4.0})
    gains = [(0.0, 0.0), (10.0, 10.0), (20.0, 0.0), (-20.0, -20.0), (6.0, -6.0)]
    waves = [{"extL": gl, "extR": gr, "vpp": v, "shape": sh} for gl, gr in gains for v in (2.0, 10.0, 16.0, 30.0, 50.0, 51.0, 79.0, 80.0)
             for sh in ("Square", "Triangle")]
    sweeps = [{"extL": gl, "extR": gr, "list": li} for gl, gr in gains for li in ("500m, 2, 15", "1, 20, 30", "100m 250m 1")]
    imds = [{"extL": gl, "extR": gr, "v": v} for gl, gr in gains for v in (1.0, 10.0, 20.0, 28.0, 30.0)]
    steps = [{"extL": gl, "extR": gr, "load": ld, "w": w} for gl, gr in gains for ld in (4.0, 16.0) for w in (10.0, 100.0, 150.0)]
    got = run(tmp, c, ctl, """
      var S0 = QA.S.server.settings, cp = function () { return JSON.parse(JSON.stringify(S0)); }, out = {wave: [], tvl: [], imd: [], step: []};
      """ + json.dumps(waves) + """.forEach(function (k) {
        var s = cp(); s.path.extL = k.extL; s.path.extR = k.extR; s.wave.drive = 'Output volts'; s.wave.outVpp = k.vpp; s.wave.shape = k.shape;
        QA.S.server.settings = s;
        var h = QA.panels('wave').replace(/<[^>]+>/g, ' '), f = /puts about\\s+(\\S+)\\s+V\\s+peak on the inputs([.,][^.]*\\.)/.exec(h);
        out.wave.push(f ? [f[1], f[2].replace(/\\s+/g, ' ').replace(/’/g, "'")] : null);
      });
      """ + json.dumps(sweeps) + """.forEach(function (k) {
        var s = cp(); s.path.extL = k.extL; s.path.extR = k.extR; s.tvl.drive = 'Output volts'; s.tvl.plan = 'Custom'; s.tvl.list = k.list;
        QA.S.server.settings = s; var d = QA.drive('tvl', s); out.tvl.push({ peakV: d.peakV, err: d.err, targetDbv: d.targetDbv });
      });
      """ + json.dumps(imds) + """.forEach(function (k) {
        var s = cp(); s.path.extL = k.extL; s.path.extR = k.extR; s.imd.drive = 'Output volts'; s.imd.mode = 'Single'; s.imd.outV = k.v;
        QA.S.server.settings = s; var d = QA.drive('imd', s); out.imd.push({ peakV: d.peakV, err: d.err });
      });
      """ + json.dumps(steps) + """.forEach(function (k) {
        var s = cp(); s.path.extL = k.extL; s.path.extR = k.extR; QA.S.server.settings = s;
        var cr = { draft: { steps: [{ meas: 'thd', name: 'Step', load: k.load, settings: { thd: { drive: 'Output watts', outW: k.w } } }] }, check: null };
        var S = QA.creator.merged(cr, 0), d = QA.drive('thd', S); out.step.push({ peakV: d.peakV, err: d.err, load: S.session.load });
      });
      QA.S.server.settings = S0;
      return out;""")

    def with_ext(k):
        s = copy.deepcopy(ctl.settings)
        s["path"].update(extL=k["extL"], extR=k["extR"])
        return s

    def refused(meas, s):
        try:
            E.drive_of(meas, s)
        except E.MeasureError as e:
            return str(e)
        return None
    for k, fig in zip(waves, got["wave"]):                                 # the run's own rule, its figure on the inputs
        s = with_ext(k)
        s["wave"].update(drive="Output volts", outVpp=k["vpp"], shape=k["shape"])
        why = WV.level_problem(s, None)
        assert (fig is not None) == (why is not None and "puts about" in why), (k, fig, why)
        if fig is not None:                                                # the same figure, and the same cause (the page in its own words)
            square = k["shape"] == "Square"
            assert f"puts about {fig[0]} V peak on the inputs," in why and ("a square's overshoot (budgeted at 30 % of the step)" in why) is square, (k, fig, why)
            assert re.sub(r" (?=[,.])", "", fig[1]) == (". The overshoot of a square wave, allowed for at 30 % of the step, could take the peak above 40 V, the limit for the inputs." if square else ", above their limit of 40 V."), (k, fig)
    for k, w in zip(sweeps, got["tvl"]):                                  # a level sweep, its own levels typed with a unit
        s = with_ext(k)
        s["tvl"].update(drive="Output volts", plan="Custom", list=k["list"])
        top = 20 * math.log10(max(E.level_list(s["tvl"], "V")))
        assert w["targetDbv"] == pytest.approx(top, abs=1e-9) and w["peakV"] == pytest.approx(E.input_peak_v(top, s), rel=1e-9), (k, w)
        why = refused("tvl", s)
        assert (w["err"] is not None) == (why is not None), (k, w, why)
    for k, w in zip(imds, got["imd"]):                                    # the two-tone page
        s = with_ext(k)
        s["imd"].update(drive="Output volts", mode="Single", outV=k["v"])
        top = 20 * math.log10(k["v"])
        assert w["peakV"] == pytest.approx(E.input_peak_v(top, s), rel=1e-9), (k, w)
        why = refused("imd", s)
        assert (w["err"] is not None) == (why is not None), (k, w, why)
    for k, w in zip(steps, got["step"]):                                  # a sequence step with its own load
        s = LV.with_load(with_ext(k), k["load"])
        s["thd"].update(drive="Output watts", outW=k["w"])
        assert w["load"] == k["load"]
        top = 10 * math.log10(k["w"] * k["load"])
        assert w["peakV"] == pytest.approx(E.input_peak_v(top, s), rel=1e-9), (k, w)
        why = refused("thd", s)
        assert (w["err"] is not None) == (why is not None), (k, w, why)


def test_square_and_triangle_s_range_warning_holds_the_peak_its_run_provokes(app):
    """The input range's warning on Square & triangle response held the level 3 dB up for both shapes: a square's
    budgeted peak is 1.6 times its flat top (4.08 dB), a triangle's is its own peak. A 15 Vpp square on +18 dBV escaped
    the clipping warning though its budgeted peak passes that range."""
    from app import wave as WV
    c, ctl, tmp = app
    bench(c, ctl)
    cases = [{"shape": sh, "vpp": v, "range": r} for sh in ("Square", "Triangle") for v in (2.0, 6.0, 15.0, 22.0, 30.0) for r in (6, 12, 18, 24)]
    got = run(tmp, c, ctl, """
      var S0 = QA.S.server.settings, out = [];
      """ + json.dumps(cases) + """.forEach(function (k) {
        var s = JSON.parse(JSON.stringify(S0)); s.wave.drive = 'Output volts'; s.wave.shape = k.shape; s.wave.outVpp = k.vpp;
        s.wave.range = k.range; QA.S.server.settings = s;
        var h = QA.panels('wave').replace(/<[^>]+>/g, ' '), f = /Too small for the\\s+(\\S+)\\s+dBV\\s+signal/.exec(h);
        out.push(f ? f[1] : null);
      });
      QA.S.server.settings = S0;
      return out;""")
    for k, fig in zip(cases, got):
        level = 20 * math.log10(k["vpp"] / 2 * WV.peak_factor(k["shape"]) / math.sqrt(2))     # the peak the run provokes, as a sine's dBV
        assert (fig is not None) == (k["range"] < level), (k, fig, level)
        if fig is not None:
            assert float(fig.replace("−", "-")) == pytest.approx(level, abs=0.051), (k, fig)


def test_the_creator_s_preview_carries_a_load_forward_as_the_run_does(app):
    """A step that names no load runs into the load the latest earlier step connected (none after a step that takes
    it off): with 4 Ω on the Project page, 16 Ω connected by the first step and 100 W asked by the next, the preview
    said 28.3 V peak where the run works out 56.6 V and refuses it."""
    import copy
    from app import engine as E
    from app import levels as LV
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 4.0})
    drafts = [
        [{"meas": "thd", "name": "A", "load": 16, "settings": {"thd": {"drive": "Output watts", "outW": 1}}},
         {"meas": "thd", "name": "B", "settings": {"thd": {"drive": "Output watts", "outW": 100}}}],
        [{"meas": "thd", "name": "A", "load": 16, "settings": {"thd": {"drive": "Output watts", "outW": 1}}},
         {"meas": "thd", "name": "B", "noLoad": True, "settings": {"thd": {"drive": "Output watts", "outW": 100}}},
         {"meas": "thd", "name": "C", "settings": {"thd": {"drive": "Output watts", "outW": 100}}}],
        [{"meas": "thd", "name": "A", "settings": {"thd": {"drive": "Output watts", "outW": 100}}}],
    ]
    got = run(tmp, c, ctl, """
      return """ + json.dumps(drafts) + """.map(function (steps) {
        var cr = { draft: { steps: steps }, check: null };
        return steps.map(function (st, i) { var S = QA.creator.merged(cr, i), d = QA.drive('thd', S); return { load: S.session.load, err: d.err, peakV: d.peakV }; });
      });""")
    want = [[16, 16], [16, 0, 0], [4]]
    for steps, rows, loads in zip(drafts, got, want):
        for st, w, load in zip(steps, rows, loads):
            assert w["load"] == load, (steps, rows)
            s = copy.deepcopy(ctl.settings)
            s = LV.with_load(s, load) if load else dict(s, session=dict(s["session"], load=0.0, loadWatts=0.0))
            s["thd"].update(drive="Output watts", outW=st["settings"]["thd"]["outW"])
            if load:
                top = 10 * math.log10(st["settings"]["thd"]["outW"] * load)
                assert w["peakV"] == pytest.approx(E.input_peak_v(top, s), rel=1e-9)
                try:
                    E.drive_of("thd", s)
                    refused = False
                except E.MeasureError:
                    refused = True
                assert (w["err"] is not None) == refused, (st, w)
            else:
                assert w["err"] and "need the load" in w["err"]
