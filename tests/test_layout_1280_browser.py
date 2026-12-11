"""The window at 1280 by 800, a laptop's, measured where it is drawn (tests/browser.py, tests/layout_measure.js), over a
project of each kind kept from the words fixtures: a DAC fed by test files played by this computer, and the simulated
power amplifier. Measured, never read from the source:

- no page scrolls sideways, in any state the fixtures reach (each measurement page with its run on show, the Guide open,
  the settings above, its tables opened; no run yet; a measurement in progress; the Project, Analyzer, Signal path and
  Recipes pages; the report dialog, the limits on other readings and their curve's editor, the recipe creator);
- the first graph's title, its controls and 300 points of its plot in the first screen, with no notice, on the pages
  that can hold it (FIRST_SCREEN; the others, and why, in MISSES);
- nothing runs past the box that holds it, nor overlaps its neighbour, in the run's tables (a sweep's steps, Every
  reading, the checks and their evidence), the history strip (runs with long names), the top bar (connected or not, a
  measurement running) and the settings column; and QA.unreadable finds nothing.

Each list of findings is asserted empty, so a regression names the page, the state and the element."""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "present"
LAYOUT_JS = (HERE / "layout_measure.js").read_text(encoding="utf-8")
W, H = 1280, 800
KINDS = {
    "dc": ("DAC, test files", {"dut": "none"}, {"dac": {"source": "Test files", "player": "This computer"}}, "words_wc_*"),
    "an": ("Power amplifier", {"dut": "device", "device": "Power amplifier"}, {"session": {"load": 8}}, "words_wa_*"),
}
LONG_NAME = "Second sample after the new coupling capacitors, warmed up"
LONG_NOTE = "Left channel a little noisier than last week; mains lead moved away from the input cables"

# the pages whose first graph has its title, its controls and 300 points of its plot in the first screen at 1280 by
# 800 (settings on the right, the Guide closed, no notice): by project kind
FIRST_SCREEN = {
    "dc": ("wf", "trend"),
    "an": ("maxout",),
}
# ... and those that cannot, every card kept: what stands above the plot is more than the 467 points the first screen
# leaves over it (the bar, the title and the run's two lines, the cards, the checks line, the graph's own head)
MISSES = {
    "dc": {"thd": "five cards, two notices' worth of checks, and a graph head of five lines (views, tone, traces)",
           "dac": "the check page: its summary table and the DAC as played stand above the graph",
           "noise": "two rows of cards and a graph head with the hum's lines",
           "imd": "two rows of cards and a graph head with the tone pairs", "nmod": "two rows of cards",
           "jtest": "two rows of cards", "tvf": "two rows of cards", "lowlevel": "a graph head of four lines",
           "xtalk": "three cards a row and a full row of the cards' buttons", "pop": "the cards and a long graph head",
           "oob": "a graph head of four lines", "tvl": "a graph head with two rows of views"},
    "an": {"thd": "six cards", "noise": "two rows of cards", "imd": "two rows of cards", "trend": "two rows of cards",
           "wave": "two rows of cards", "zout": "a graph head with two rows of views", "fr": "a graph head with two rows of views",
           "gen": "two rows of cards", "tvf": "a graph head with the tone's line", "wf": "two rows of cards",
           "pop": "a long graph head", "xtalk": "a full row of the cards' buttons", "cmrr": "a graph head of three lines",
           "tvl": "two rows of cards", "imp": "a graph head of three lines"},
}


def serve_kind(tmp: Path, kind: str):
    """(controller, server, {page: run id}, path of an empty project, path of the project): the kind's project with one run of every page it
    reads on show, a few runs named at length with a note; an empty project beside it. The caller shuts both down."""
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    name, fields, patch, pat = KINDS[kind]
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    ctl.connect()
    empty = ctl.new_project(name + ", nothing run yet", dict(fields))["path"]
    ctl.patch_settings(patch)
    path = ctl.new_project(name, dict(fields))["path"]
    ctl.patch_settings(patch)
    runs: dict = {}
    for f in sorted(FIX.glob(pat + ".json.gz")):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            r = json.load(fh)
        m = r["meas"]
        extra = {k: r[k] for k in ("appVersion", "created", "createdUtc", "name", "note") if r.get(k)}
        runs[m] = ctl.session.add_run(m, r.get("settings") or ctl.settings, E.Raw(m, 48000, {}), r["results"], r.get("verdict"), extra or None)["id"]
    for m in ("thd", "noise", "dac", "fr"):
        if m in runs:
            ctl.set_run_name(runs[m], LONG_NAME)
            ctl.set_note(runs[m], LONG_NOTE)
    for rid in runs.values():
        ctl.open_run(rid)
    ctl.set_view({"page": "thd"})
    return ctl, srv, runs, empty, path


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


def measure(browser, srv, states, timeout=600):
    got = browser.run(srv.url + "/", W, H, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)",
                      [{"eval": LAYOUT_JS + f"\n;LAYOUT({json.dumps(states)})"}], timeout=timeout)[0]
    assert len(got) == len(states), got
    return got


def findings(got, keys=("sideways", "past", "overlaps", "unreadable")):
    bad = []
    for g in got:
        at = f"{g['page']} ({g['state']})"
        if g.get("error"):
            bad.append(f"{at}: {g['error']}")
        bad += [f"{at}: {k}: {x}" for k in keys for x in g.get(k) or []]
        bad += [f"{at}: did not open {i + 1}" for i, ok in enumerate(g.get("opened") or []) if not ok]
    return bad


CK = "#tiles [data-act=present-checks]"
EVERY = '#tiles [data-act=present-detail][data-fig="*"]'
STEPS = '#tiles [data-act=present-detail][data-fig="#steps"]'
EVID = "#tiles .checks [data-act=present-check]"


@pytest.fixture(scope="module", params=list(KINDS))
def served(request, tmp_path_factory):
    ctl, srv, runs, empty, path = serve_kind(tmp_path_factory.mktemp("serve-" + request.param), request.param)
    yield request.param, ctl, srv, runs, empty, path
    ctl.shutdown()
    srv.stop()


def test_each_page_as_opened_with_the_guide_and_the_settings_above_fits_the_window(browser, served):
    kind, ctl, srv, runs, empty, path = served
    states = []
    for p in runs:
        states += [{"page": p, "state": "as opened"}, {"page": p, "state": "as opened, dark", "theme": "dark"}, {"page": p, "state": "the Guide open", "guide": True},
                   {"page": p, "state": "settings above", "arr": "C"}]
    bad = findings(measure(browser, srv, states))
    assert not bad, "\n".join(bad)


def test_each_page_s_tables_opened_fit_their_column(browser, served):
    kind, ctl, srv, runs, empty, path = served
    states = []
    for p in runs:
        states += [{"page": p, "state": "its checks and the first evidence", "open": ["?" + CK, "?" + EVID]},
                   {"page": p, "state": "every reading", "open": [EVERY]}]
        if p in ("tvf", "tvl", "xtalk"):
            states.append({"page": p, "state": "every step", "open": [STEPS]})
    bad = findings(measure(browser, srv, states))
    assert not bad, "\n".join(bad)


def test_the_first_graph_is_in_the_first_screen_where_the_page_can_hold_it(browser, served):
    kind, ctl, srv, runs, empty, path = served
    got = measure(browser, srv, [{"page": p, "state": "as opened, no notice", "noNotices": True} for p in runs])
    held = {g["page"]: g["graph"] for g in got}
    for p in FIRST_SCREEN[kind]:
        g = held[p]
        assert g and g["headIn"] and g["inFirst"] >= 300, (kind, p, g)
    assert set(FIRST_SCREEN[kind]) <= set(held), (kind, sorted(held))


# the top bar while a measurement runs, with the outputs on, and with the analyzer not connected: the state the window
# is sent then, laid over the one it has (nothing runs or plays)
RUNNING = """(function () { window.__kept = window.__kept || QA.S.server; var s = window.__kept, p = QA.page();
  QA.S.server = Object.assign({}, s, { job: { id: 'j-layout', kind: 'run', state: 'running', created: s.rev, measurements: [p],
    progress: { measurement: p, step: 1, steps: 3, label: 'Measuring' } },
    analyzer: Object.assign({}, s.analyzer, { outputOn: '997 Hz at −10.0 dBV on both channels' }) }); return true; })()"""
UNPLUGGED = """(function () { window.__kept = window.__kept || QA.S.server; var s = window.__kept;
  QA.S.server = Object.assign({}, s, { analyzer: Object.assign({}, s.analyzer, { connected: false, demo: false, outputOn: null, error: null }) }); return true; })()"""
BACK = "(function () { if (window.__kept) { QA.S.server = window.__kept; window.__kept = null; } return true; })()"


# (the name's whole text set apart in the same font, against the box that shows it: a name shortened with an ellipsis
# is wider than its box)
NAME_WHOLE = """(function () { var c = document.querySelector('#bar .chip.proj b'), bar = document.getElementById('bar'), s = document.createElement('span');
  s.style.cssText = 'position: absolute; visibility: hidden; white-space: nowrap; font: ' + getComputedStyle(c).font; s.textContent = c.textContent;
  document.body.appendChild(s); var t = s.getBoundingClientRect().width, b = c.getBoundingClientRect().width; s.remove();
  return { whole: t <= b + 0.05, text: t, box: b, fit: Array.prototype.filter.call(bar.classList, function (k) { return /^fit-/.test(k); }) }; })()"""


def test_the_top_bar_keeps_the_project_s_name_whole_on_every_page(browser, served):
    """Idle and connected, on every measurement page with its run on show: the project's name (a short one) whole in
    the bar; of what the bar may drop to keep to one line (QA.barFit) only the analyzer chip's and the output light's
    second words, never the layout menu."""
    kind, ctl, srv, runs, empty, path = served
    got = measure(browser, srv, [{"page": p, "state": "idle, " + t + ", " + a, "theme": t, "arr": a, "js": NAME_WHOLE} for p in runs for t in ("light", "dark") for a in "AC"])
    bad = [(g["page"], g["js"]) for g in got if not (g["js"]["whole"] and set(g["js"]["fit"]) <= {"fit-1", "fit-2"})]
    assert not bad, bad


def test_the_top_bar_and_the_other_pages_fit_the_window(browser, served):
    kind, ctl, srv, runs, empty, path = served
    first = next(iter(runs))
    states = [{"page": p, "state": "a page of the project"} for p in ("session", "analyzer", "signal", "recipes")]
    states += [{"page": "recipes", "state": "the Guide open", "guide": True},
               {"page": "thd", "state": "a measurement running, the outputs on", "js": RUNNING},
               {"page": "tvl", "state": "a sweep running, the outputs on", "js": RUNNING},
               {"page": first, "state": "the analyzer not connected", "js": UNPLUGGED},
               {"page": "thd", "state": "connected again", "js": BACK},
               {"page": "thd", "state": "the report dialog", "open": ['#titlebar [data-act="report-open"]']},
               {"page": "recipes", "state": "the recipe creator", "open": ['[data-act="creator-open"]']},
               {"page": "fr" if kind == "an" else "tvf", "state": "the limits on other readings and a curve's editor",
                "open": ['#titlebar [data-set="limits.on"]', '[data-act="curve-edit"]']}]
    got = measure(browser, srv, states)
    bad = findings(got)
    assert not bad, "\n".join(bad)
    # (nothing run yet: an empty project of the same kind, each measurement page and the Guide)
    ctl.open_project(empty)
    try:
        got = measure(browser, srv, [{"page": p, "state": "nothing run yet"} for p in runs] + [{"page": "thd", "state": "nothing run yet, the Guide open", "guide": True}])
    finally:
        ctl.open_project(path)
    bad = findings(got)
    assert not bad, "\n".join(bad)


def test_a_measurement_in_progress_fits_the_window(browser, tmp_path):
    """A repeat of Frequency response on the simulated power amplifier, measuring while the window is read."""
    ctl, srv, runs, empty, path = serve_kind(tmp_path, "an")
    try:
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        ctl.repeat("fr", show=False)
        got = measure(browser, srv, [{"page": "fr", "state": "a measurement in progress"}, {"page": "thd", "state": "another page, one in progress"}])
    finally:
        ctl.shutdown()
        srv.stop()
    bad = findings(got)
    assert not bad, "\n".join(bad)


def test_the_history_strip_keeps_long_names_clear_of_the_card_buttons(browser, served):
    kind, ctl, srv, runs, empty, path = served
    states = [{"page": p, "state": "a run named at length"} for p in ("thd", "noise", "dac", "fr") if p in runs]
    got = measure(browser, srv, states)
    for g in got:
        assert g["overlaps"] == [] and [x for x in g["past"] if "fcard" in x or "film" in x] == [], (g["page"], g["overlaps"], g["past"])
        assert not [x for x in g["unreadable"] if "Second sample" in x], g["unreadable"]


def test_where_the_first_graph_stands(browser, served):
    """Not an assertion beyond the one above: what the report quotes, each page's plot top and its height in the first
    screen, written where TIMBRESCOPE_LAYOUT_OUT points."""
    import os
    out = os.environ.get("TIMBRESCOPE_LAYOUT_OUT")
    if not out:
        pytest.skip("TIMBRESCOPE_LAYOUT_OUT not set")
    kind, ctl, srv, runs, empty, path = served
    got = measure(browser, srv, [{"page": p, "state": "as opened, no notice", "noNotices": True} for p in runs])
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / f"first_{kind}.json").write_text(json.dumps({g["page"]: g["graph"] for g in got}))
