"""The window at 1280 by 800, a laptop's, measured where it is drawn (tests/browser.py, tests/layout_measure.js), over a
project of each kind kept from the words fixtures: a DAC fed by test files played by this computer, and the simulated
power amplifier. Measured, never read from the source:

- no page scrolls sideways, in any state the fixtures reach (each measurement page with its run on show, the Guide open,
  the settings above, its tables opened; no run yet; a measurement in progress; the Project, Analyzer, Signal path and
  Recipes pages; the report dialog, the limits on other readings and their curve's editor, the recipe creator);
- the first graph's title, its controls and 300 points of its plot in the first screen, with no notice, on the pages
  that can hold it (FIRST_SCREEN; the others, and why, in MISSES); with the graph first (the fourth arrangement), on
  every page that has a graph but the DAC check page, with no notice and with the fixtures' notices (GRAPH_FIRST), the
  graph ahead of the cards on the page and for the keyboard;
- the next run's path at the head of the settings column, whole there in every arrangement, an item a row, the DAC's
  outputs named as the DAC's;
- nothing runs past the box that holds it, nor overlaps its neighbour, in the run's tables (a sweep's steps, Every
  reading, the checks and their evidence), the history strip (runs with long names), the top bar (connected or not, a
  measurement running) and the settings column; and QA.unreadable finds nothing.

Each list of findings is asserted empty, so a regression names the page, the state and the element."""
from __future__ import annotations

import gzip
import json
import re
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
# 800 (settings on the right, the Guide closed, no notice, the app's own window), each with 10 points to spare
FIRST_SCREEN = {
    "dc": ("wf", "trend"),
    "an": ("maxout", "imp", "cmrr", "tvl", "xtalk"),
}
# every page with a graph: the points of its plot in the first screen it keeps at least (as measured, less 8); a page
# whose plot is below the first screen keeps its plot's top no lower than measured, plus 8 (BELOW). (Every graph stood
# 28 to 45 points higher once the next run's path left the title block for the settings column.)
BELOW = {"dc": {"dac": 1623}, "an": {"thd": 761}}
FLOOR = {
    "dc": {"dac": 0, "imd": 102, "jtest": 166, "lowlevel": 232, "nmod": 169, "noise": 144, "oob": 254, "pop": 269,
           "thd": 114, "trend": 362, "tvf": 193, "tvl": 293, "wf": 372, "xtalk": 255},
    "an": {"cmrr": 314, "fr": 244, "gen": 229, "imd": 176, "imp": 334, "maxout": 365, "noise": 48, "pop": 269,
           "thd": 6, "trend": 194, "tvf": 272, "tvl": 317, "wave": 220, "wf": 260, "xtalk": 306, "zout": 241},
}
# ... and those that cannot, every card kept: what stands above the plot is more than the 467 points the first screen
# leaves over it (the bar, the title and the run's line, the cards, the checks line, the graph's own head)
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
           "pop": "a long graph head", "imp": "a graph head of three lines"},
}
# with the graph first: on every page that has a graph the title, the graph's head and at least 300 points of its plot
# in the first screen, with the fixtures' notices and with none; the points each keeps at least (as measured, less 8,
# never under 300), (with the notices, with none). The plot is 380 high as drawn: 380 is all of it.
GRAPH_FIRST = {
    "dc": dict({p: (372, 372) for p in ("imd", "jtest", "lowlevel", "nmod", "noise", "oob", "pop", "trend", "tvf", "tvl", "xtalk")},
               thd=(300, 372), wf=(324, 372)),
    "an": dict({p: (372, 372) for p in ("cmrr", "fr", "gen", "imd", "imp", "maxout", "noise", "pop", "trend", "tvf", "tvl", "wave",
                                        "wf", "xtalk", "zout")}, thd=(365, 372)),
}
# ... and the page where the graph first changes nothing: the DAC check page keeps its verdict, its summary and the DAC
# as the run played it first in every arrangement, its graph after them where the settings on the right put it
GRAPH_STAYS = {"dc": {"dac": "the check page: its verdict and summary first, in every arrangement"}, "an": {}}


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
# the pages of each kind whose checks open on a row with evidence in the fixtures (its first row's evidence is opened)
EVIDENCE = {"dc": ("imd", "jtest", "lowlevel", "nmod", "noise", "oob", "thd", "trend", "tvf", "tvl", "wf", "xtalk"),
            "an": ("cmrr", "fr", "imd", "imp", "maxout", "thd", "tvf", "tvl", "wave", "xtalk", "zout")}
SWEEPS = ("tvf", "tvl", "xtalk")


@pytest.fixture(scope="module", params=list(KINDS))
def served(request, tmp_path_factory):
    ctl, srv, runs, empty, path = serve_kind(tmp_path_factory.mktemp("serve-" + request.param), request.param)
    yield request.param, ctl, srv, runs, empty, path
    ctl.shutdown()
    srv.stop()


def test_each_page_as_opened_with_the_guide_and_each_arrangement_fits_the_window(browser, served):
    """Each page as opened in the app's own window (its bar beside the window's buttons), light and dark, the Guide
    open, the settings on the left (Guide closed and open) and above."""
    kind, ctl, srv, runs, empty, path = served
    states = []
    for p in runs:
        states += [{"page": p, "state": "as opened", "tb": True}, {"page": p, "state": "as opened, dark", "theme": "dark", "tb": True},
                   {"page": p, "state": "the Guide open", "guide": True, "tb": True}, {"page": p, "state": "settings on the left", "arr": "B", "tb": True},
                   {"page": p, "state": "settings on the left, the Guide open", "arr": "B", "guide": True, "tb": True},
                   {"page": p, "state": "settings above", "arr": "C", "tb": True}]
    bad = findings(measure(browser, srv, states))
    assert not bad, "\n".join(bad)


# where the settings stand against the results: beside them, or under them where the column is too narrow for both
WHERE = """(function () { var p = document.getElementById('panels').getBoundingClientRect(), g = document.getElementById('workMain').getBoundingClientRect();
  return { under: p.top >= g.bottom - 2, beside: p.top < g.bottom && (p.left >= g.right - 2 || p.right <= g.left + 2) }; })()"""


def test_the_settings_go_under_the_results_on_either_side_when_the_guide_takes_the_room(browser, served):
    kind, ctl, srv, runs, empty, path = served
    got = measure(browser, srv, [{"page": "thd", "state": a + (" Guide" if g else ""), "arr": a, "guide": g, "js": WHERE} for a in "ABD" for g in (False, True)])
    at = {g["state"]: g["js"] for g in got}
    assert at["A"]["beside"] and at["B"]["beside"] and at["D"]["beside"], at
    assert at["A Guide"]["under"] and at["B Guide"]["under"] and at["D Guide"]["under"], at


def test_each_page_s_tables_opened_fit_their_column(browser, served):
    """Every reading on every page; the steps where the page has steps; a check's evidence where the fixture has one:
    each seen open, then measured."""
    kind, ctl, srv, runs, empty, path = served
    states = []
    for p in runs:
        states.append({"page": p, "state": "every reading", "open": [EVERY], "tb": True})
        if p in EVIDENCE[kind]:
            states.append({"page": p, "state": "its checks and the first evidence", "open": [CK, EVID], "tb": True})
        if p in SWEEPS:
            states.append({"page": p, "state": "every step", "open": [STEPS], "tb": True})
    got = measure(browser, srv, states)
    for g in got:
        t = g.get("tables") or {}
        if g["state"] == "every reading":
            assert t.get("every", 0) > 0, (g["page"], t)
        if g["state"] == "every step":
            assert t.get("steps", 0) > 0, (g["page"], t)
        if g["state"].startswith("its checks"):
            assert t.get("evidence", 0) > 0, (g["page"], t)
    bad = findings(got)
    assert not bad, "\n".join(bad)


def first_screen(browser, srv, runs):
    """{page: {plotTop, inFirst, headIn}} as opened with no notice: "plot" is the plot's box (#plotBox), its axis
    labels in it."""
    got = measure(browser, srv, [{"page": p, "state": "as opened, no notice", "noNotices": True, "tb": True} for p in runs])
    return {g["page"]: g["graph"] for g in got}


def test_the_first_graph_is_in_the_first_screen_where_the_page_can_hold_it(browser, served):
    """The pages of FIRST_SCREEN hold 300 points of their plot and its head in the first screen; every page with a graph
    keeps at least its floor (FLOOR: what was measured, less 8), so a change that pushes a graph down fails."""
    kind, ctl, srv, runs, empty, path = served
    held = first_screen(browser, srv, runs)
    for p in FIRST_SCREEN[kind]:
        g = held[p]
        assert g and g["headIn"] and g["inFirst"] >= 300, (kind, p, g)
    low = [(p, (held.get(p) or {}).get("inFirst"), f, MISSES[kind].get(p, "")) for p, f in FLOOR[kind].items() if not held.get(p) or held[p]["inFirst"] < f]
    low += [(p, (held.get(p) or {}).get("plotTop"), t, MISSES[kind].get(p, "")) for p, t in BELOW[kind].items() if not held.get(p) or held[p]["plotTop"] > t]
    assert not low, low
    assert set(FLOOR[kind]) == {p for p, g in held.items() if g}, (kind, sorted(held))


# where the graph stands against the readings: its place in the markup (ahead of #tiles, the run's notices in #tilesHead
# ahead of it) and on the screen (its bottom over the cards' top); where the settings stand
ORDER = """(function () { var g = document.getElementById('graph'), t = document.getElementById('tiles'), h = document.getElementById('tilesHead');
  var c = t.querySelector('.cards-box') || t, G = g.getBoundingClientRect(), C = c.getBoundingClientRect(), n = h.querySelectorAll('.notices').length;
  return { markup: !!(g.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING), screen: G.bottom <= C.top + 2,
           noticesFirst: !n || !!(h.compareDocumentPosition(g) & Node.DOCUMENT_POSITION_FOLLOWING), notices: n,
           tilesNotices: t.querySelectorAll('.notices').length, detailUnder: Array.prototype.every.call(t.querySelectorAll('section.detail'), function (d) { return d.getBoundingClientRect().top >= G.bottom - 2; }) }; })()"""


def test_with_the_graph_first_every_page_shows_its_graph_in_the_first_screen(browser, served):
    """Graph first, at 1280 by 800 in the app's window with each run on show: the page's title, the graph's head and at
    least 300 points of its plot in the first screen, with the fixtures' notices (over the graph) and with none, on every
    page that has a graph (GRAPH_FIRST, each with what it keeps); the DAC check page as with the settings on the right."""
    kind, ctl, srv, runs, empty, path = served
    # (each page with its notices first, then with none: a notice hidden is not drawn again on the same page)
    states = [{"page": p, "state": f"{a}{', no notice' if nn else ''}", "arr": a, "noNotices": nn, "tb": True, "js": ORDER} for p in runs for nn in (False, True) for a in "AD"]
    got = measure(browser, srv, states)
    at = {(g["page"], g["state"]): g for g in got}
    held = {p for p in runs if (at[(p, "D")].get("graph"))}
    assert held == set(GRAPH_FIRST[kind]) | set(GRAPH_STAYS[kind]), (kind, sorted(held))
    short = []
    for p, (with_notices, none) in GRAPH_FIRST[kind].items():
        for st, floor in (("D", with_notices), ("D, no notice", none)):
            g = at[(p, st)]
            ok = g["graph"] and g["graph"]["headIn"] and g["graph"]["inFirst"] >= max(300, floor) and g["js"]["markup"] and g["js"]["screen"] and g["js"]["noticesFirst"]
            if not ok:
                short.append((p, st, g.get("graph"), g.get("js")))
        assert at[(p, "D")]["js"]["tilesNotices"] == 0, (p, "a notice left under the graph")
    for p in GRAPH_STAYS[kind]:
        a, d = at[(p, "A")], at[(p, "D")]
        assert d["graph"]["plotTop"] == a["graph"]["plotTop"] and not d["js"]["markup"], (p, a["graph"], d["graph"], d["js"])
    assert not short, short
    # (the title in the first screen too, on every page)
    assert all(at[(p, "D")]["graph"]["headIn"] for p in GRAPH_FIRST[kind])


def test_with_the_graph_first_each_page_fits_the_window_and_opens_its_tables_under_the_graph(browser, served):
    """Graph first: each page as opened, light and dark, the Guide open (the settings then under the results), and with
    Every reading opened (under the graph, where the cards are): nothing past its box, no overlap, nothing unreadable,
    the graph ahead of the cards in each."""
    kind, ctl, srv, runs, empty, path = served
    states = []
    for p in runs:
        states += [{"page": p, "state": "graph first", "arr": "D", "tb": True, "js": ORDER},
                   {"page": p, "state": "graph first, dark", "arr": "D", "theme": "dark", "tb": True, "js": ORDER},
                   {"page": p, "state": "graph first, the Guide open", "arr": "D", "guide": True, "tb": True, "js": ORDER},
                   {"page": p, "state": "graph first, every reading", "arr": "D", "open": [EVERY], "tb": True, "js": ORDER}]
    got = measure(browser, srv, states)
    bad = findings(got)
    assert not bad, "\n".join(bad)
    wrong = [(g["page"], g["state"], g["js"]) for g in got if g["page"] not in GRAPH_STAYS[kind] and (g.get("graph") or g["page"] in GRAPH_FIRST[kind])
             and not (g["js"]["markup"] and g["js"]["screen"] and g["js"]["noticesFirst"] and g["js"]["detailUnder"])]
    assert not wrong, wrong
    assert all((g.get("tables") or {}).get("every", 0) > 0 for g in got if g["state"] == "graph first, every reading"), [(g["page"], g.get("tables")) for g in got if g["state"] == "graph first, every reading"]


# the order the keyboard meets things: from the last control of the settings column (which comes before the results in
# the markup, in every arrangement), Tab after Tab, the part of the page each lands in (the run's notices, the graph,
# the cards, the checks, the history strip), each part named once
TAB_FROM = """(function () { var all = Array.prototype.filter.call(document.querySelectorAll('#panels button, #panels select, #panels input, #panels summary, #panels [tabindex="0"]'),
    function (e) { var r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !e.disabled; }), b = all[all.length - 1]; window.__parts = [];
  var part = function (e) { return e.closest('#tilesHead') ? 'notices' : e.closest('#graph') ? 'graph' : e.closest('#tiles .cards-box') ? 'cards'
    : e.closest('#tiles .checks') ? 'checks' : e.closest('#tiles') ? 'readings' : e.closest('#panels') ? 'settings' : e.closest('#film') ? 'strip' : e.closest('#steps') ? 'tables' : 'other'; };
  window.__tab = function (e) { var k = part(e.target); if (window.__parts[window.__parts.length - 1] !== k) window.__parts.push(k); };
  document.addEventListener('focusin', window.__tab); b.focus(); return !!b && document.activeElement === b; })()"""
TAB_READ = "(function () { document.removeEventListener('focusin', window.__tab); return window.__parts; })()"


@pytest.mark.parametrize("kind,page,arr", (("dc", "thd", "D"), ("dc", "noise", "D"), ("an", "fr", "D"), ("an", "thd", "D"), ("dc", "thd", "A")))
def test_with_the_graph_first_the_keyboard_meets_the_graph_before_the_cards(browser, tmp_path, kind, page, arr):
    """Tab from the settings column's last control: with the graph first the run's notices, then the graph, then the cards,
    then the checks; with the settings on the right (the control) the cards before the graph."""
    ctl, srv, runs, empty, path = serve_kind(tmp_path, kind)
    try:
        setup = LAYOUT_JS + f"\n;LAYOUT([{{page: '{page}', state: 'x', arr: '{arr}', tb: true}}]).then(function () {{ return true; }})"
        got = browser.run(srv.url + "/", W, H, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)",
                          [{"eval": setup}, {"eval": TAB_FROM}, {"key": "Tab", "vk": 9, "times": 90}, {"eval": TAB_READ}], timeout=300)
    finally:
        ctl.shutdown()
        srv.stop()
    assert got[1] is True, got
    seq = got[2]
    first = {k: seq.index(k) for k in ("notices", "graph", "cards", "checks") if k in seq}
    assert "graph" in first and "cards" in first, seq
    if arr == "D":
        assert first["graph"] < first["cards"] < first.get("checks", 99), seq
        assert "notices" not in first or first["notices"] < first["graph"], seq
    else:
        assert first["cards"] < first["graph"], seq


# the next run's path in the settings column: first of the column's blocks, its rows (each one item: no arrow inside a
# row's words; how many lines each takes), whole in the column, and the title block without it
NEXT_RUN = """(function () { var P = document.getElementById('panels'), box = P.querySelector('.next-run'), T = document.getElementById('titlebar');
  if (!box) return { box: false, title: /Next run/.test(T.textContent) };
  var said = Array.prototype.filter.call(P.children, function (k) { return k.textContent.trim(); }), B = box.getBoundingClientRect(), R = P.getBoundingClientRect();
  var rows = Array.prototype.map.call(box.querySelectorAll('.next-run-rows > li'), function (li) {
    var a = li.querySelector('.nr-arrow'), t = li.textContent.replace(a ? a.textContent : '', '').replace(/\\s+/g, ' ').trim(), lh = parseFloat(getComputedStyle(li).lineHeight) || 17;
    return { text: t, lines: Math.round(li.getBoundingClientRect().height / lh) }; });
  return { box: true, first: said[0] === box, whole: B.left >= R.left - 1 && B.right <= R.right + 1 && box.scrollWidth <= box.clientWidth + 1,
           shown: B.width > 200 && B.height > 40, rows: rows, title: /Next run/.test(T.textContent), head: (box.querySelector('.next-run-head') || {}).textContent || '' }; })()"""


def test_the_next_run_s_path_heads_the_settings_column_an_item_a_row(browser, served):
    """In every arrangement at 1280 by 800 (and the Guide open, the settings then under the results), on every page with a
    run on show: the box "Next run" first in the settings column, whole there; an item a row, the DAC's outputs named as
    the DAC's, never "its outputs" (the computer's own sound output stays "its"); none of it left in the title block. Of the
    rows, only the first (what plays) may take two lines at 1280, and on a DAC project only before the format."""
    kind, ctl, srv, runs, empty, path = served
    states = [{"page": p, "state": a + (" Guide" if g else ""), "arr": a, "guide": g, "tb": True, "js": NEXT_RUN}
              for p in runs for a, g in (("A", False), ("B", False), ("C", False), ("D", False), ("A", True))]
    got = measure(browser, srv, states)
    bad = findings(got)
    assert not bad, "\n".join(bad)
    assert all(g["js"]["box"] for g in got), [(g["page"], g["state"]) for g in got if not g["js"]["box"]]
    wrong = []
    for g in got:
        j = g["js"]
        if j["title"]:
            wrong.append((g["page"], g["state"], "the title block says Next run"))
        if not j["box"]:
            continue
        texts = [r["text"] for r in j["rows"]]
        if not (j["first"] and j["whole"] and j["shown"] and j["head"].strip() == "Next run" and len(texts) >= 3):
            wrong.append((g["page"], g["state"], j))
        if any("→" in t for t in texts) or any(re.search(r"\bits (?:balanced |unbalanced )?outputs?\b", t.replace("its sound output", "")) for t in texts):
            wrong.append((g["page"], g["state"], texts))
        if kind == "dc" and any(t.startswith("This computer") for t in texts[:1]) and "the DAC’s unbalanced outputs" not in texts and "the DAC’s balanced outputs" not in texts:
            wrong.append((g["page"], g["state"], texts))
        if g["state"] in ("A", "B", "D") and any(r["lines"] > 1 for r in j["rows"][1:]):
            wrong.append((g["page"], g["state"], "a row after the first wraps", j["rows"]))
    assert not wrong, wrong


# the top bar while a measurement runs, with the outputs on, and with the analyzer not connected: the state the window
# is sent then, laid over the one it has (nothing runs or plays), drawn, and seen on the page before it is measured
RUNNING = """(function () { window.__kept = window.__kept || QA.S.server; var s = window.__kept, p = QA.page();
  QA.S.server = Object.assign({}, s, { job: { id: 'j-layout', kind: 'run', state: 'running', created: s.rev, measurements: [p],
    progress: { measurement: p, step: 1, steps: 3, label: 'Measuring' } },
    analyzer: Object.assign({}, s.analyzer, { outputOn: '997 Hz at −10.0 dBV on both channels' }) }); return true; })()"""
RUNNING_SHOWN = "!!document.querySelector('#bar [data-act=stop]') && /Output on/.test(document.getElementById('bar').textContent)"
UNPLUGGED = """(function () { window.__kept = window.__kept || QA.S.server; var s = window.__kept;
  QA.S.server = Object.assign({}, s, { analyzer: Object.assign({}, s.analyzer, { connected: false, demo: false, outputOn: null, error: null }) }); return true; })()"""
UNPLUGGED_SHOWN = "/Not connected/.test(document.getElementById('bar').textContent)"
BACK = "(function () { if (window.__kept) { QA.S.server = window.__kept; window.__kept = null; } return true; })()"
BACK_SHOWN = "!/Not connected/.test(document.getElementById('bar').textContent) && !document.querySelector('#bar [data-act=stop]')"


# (the name's whole text set apart in the same font, against the box that shows it: a name shortened with an ellipsis
# is wider than its box); the layout menu shown in the bar, whole
NAME_WHOLE = """(function () { var c = document.querySelector('#bar .chip.proj b'), bar = document.getElementById('bar'), s = document.createElement('span');
  s.style.cssText = 'position: absolute; visibility: hidden; white-space: nowrap; font: ' + getComputedStyle(c).font; s.textContent = c.textContent;
  document.body.appendChild(s); var t = s.getBoundingClientRect().width, b = c.getBoundingClientRect().width; s.remove();
  var lp = document.getElementById('layoutPick'), r = lp ? lp.getBoundingClientRect() : null;
  return { whole: t <= b + 0.05, text: t, box: b, pick: !!r && r.width > 0 && r.right <= bar.getBoundingClientRect().right,
           fit: Array.prototype.filter.call(bar.classList, function (k) { return /^fit-/.test(k); }) }; })()"""


def test_the_top_bar_keeps_the_project_s_name_whole_on_every_page(browser, served):
    """In the app's window (the bar beside the window's three buttons, as app/titlebar.py sets it) and in a plain
    browser, idle and connected, on every measurement page with its run on show, each arrangement: the project's name
    (a short one) whole in the bar and the layout menu in it; of what the bar may drop to keep to one line
    (QA.barFit) only the analyzer chip's and the output light's second words."""
    kind, ctl, srv, runs, empty, path = served
    got = measure(browser, srv, [{"page": p, "state": f"idle, {t}, {a}, {'app' if tb else 'browser'}", "theme": t, "arr": a, "tb": tb, "js": NAME_WHOLE, "quick": True}
                                 for p in runs for t, a, tb in (("light", "A", True), ("light", "B", True), ("light", "C", True), ("light", "D", True), ("dark", "A", True), ("light", "A", False))])
    bad = [(g["page"], g["state"], g["js"]) for g in got if not (g["js"]["whole"] and g["js"]["pick"] and set(g["js"]["fit"]) <= {"fit-1", "fit-2"})]
    assert not bad, bad


def test_the_top_bar_and_the_other_pages_fit_the_window(browser, served):
    kind, ctl, srv, runs, empty, path = served
    first = next(iter(runs))
    states = [{"page": p, "state": "a page of the project", "tb": True} for p in ("session", "analyzer", "signal", "recipes")]
    states += [{"page": "recipes", "state": "the Guide open", "guide": True, "tb": True}]
    for a in "ABC":
        states += [{"page": "thd", "state": "a measurement running, the outputs on, " + a, "arr": a, "tb": True, "js": RUNNING, "expect": RUNNING_SHOWN},
                   {"page": "tvl", "state": "a sweep running, the outputs on, " + a, "arr": a, "tb": True, "js": RUNNING, "expect": RUNNING_SHOWN},
                   {"page": "thd", "state": "back", "tb": True, "js": BACK, "expect": BACK_SHOWN},
                   {"page": first, "state": "the analyzer not connected, " + a, "arr": a, "tb": True, "js": UNPLUGGED, "expect": UNPLUGGED_SHOWN},
                   {"page": "thd", "state": "connected again", "tb": True, "js": BACK, "expect": BACK_SHOWN}]
    states += [{"page": "thd", "state": "the report dialog", "open": ['#titlebar [data-act="report-open"]'], "tb": True},
               {"page": "recipes", "state": "the recipe creator", "open": ['[data-act="creator-open"]'], "tb": True},
               {"page": "fr" if kind == "an" else "tvf", "state": "the limits on other readings and a curve's editor",
                "open": ['#titlebar [data-set="limits.on"]', '[data-act="curve-edit"]'], "tb": True}]
    got = measure(browser, srv, states)
    assert all(g.get("expect", True) for g in got), [(g["page"], g["state"]) for g in got if not g.get("expect", True)]
    bad = findings(got)
    assert not bad, "\n".join(bad)
    # (nothing run yet: an empty project of the same kind, each measurement page and the Guide)
    ctl.open_project(empty)
    try:
        got = measure(browser, srv, [{"page": p, "state": "nothing run yet", "tb": True} for p in runs] + [{"page": "thd", "state": "nothing run yet, the Guide open", "guide": True, "tb": True}])
    finally:
        ctl.open_project(path)
    bad = findings(got)
    assert not bad, "\n".join(bad)


def test_a_measurement_in_progress_fits_the_window(browser, tmp_path):
    """Frequency response on the simulated power amplifier repeated until stopped, seen in progress when the window is
    read, on its page and on another."""
    ctl, srv, runs, empty, path = serve_kind(tmp_path, "an")
    busy = "QA.jobActive(QA.S.server.job) && QA.S.server.job.progress.measurement === 'fr'"
    try:
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        ctl.repeat("fr", show=False)
        got = measure(browser, srv, [{"page": "fr", "state": "a measurement in progress", "tb": True, "expect": busy},
                                     {"page": "thd", "state": "another page, one in progress", "tb": True, "expect": busy}])
    finally:
        ctl.shutdown()
        srv.stop()
    assert all(g.get("expect") for g in got), [(g["page"], g.get("expect"), g.get("error")) for g in got]
    bad = findings(got)
    assert not bad, "\n".join(bad)


def test_the_history_strip_keeps_long_names_clear_of_the_card_buttons(browser, served):
    kind, ctl, srv, runs, empty, path = served
    states = [{"page": p, "state": "a run named at length", "tb": True} for p in ("thd", "noise", "dac", "fr") if p in runs]
    got = measure(browser, srv, states)
    assert got and all((g.get("tables") or {}).get("strip", 0) > 0 for g in got), [(g["page"], g.get("tables")) for g in got]
    for g in got:
        assert g["overlaps"] == [] and [x for x in g["past"] if "fcard" in x or "film" in x] == [], (g["page"], g["overlaps"], g["past"])
        assert not [x for x in g["unreadable"] if "Second sample" in x], g["unreadable"]


# a step table too wide for its column, scrolled to its end: the held first column is under no fade, and each held cell
# is drawn in its row's colour (an odd row, an even one, a row marked, a row under the pointer), in both themes
HELD = r"""(async function (mark) {
  var box = Array.prototype.find.call(document.querySelectorAll('#tiles .table-scroll'), function (b) { return b.querySelector('.dt.steps') && b.scrollWidth > b.clientWidth + 1; });
  if (!box) return { box: false };
  box.scrollIntoView({ block: 'center' }); box.scrollLeft = box.scrollWidth; box.dispatchEvent(new Event('scroll')); await new Promise(function (r) { setTimeout(r, 300); });
  var rows = box.querySelectorAll('.dt.steps tbody tr');
  if (mark) rows[2].classList.add('on');
  var rgba = function (t) { var m = /rgba?\(([^)]+)\)/.exec(t || ''); if (!m) return null; var v = m[1].split(',').map(parseFloat); return [v[0], v[1], v[2], v.length > 3 ? v[3] : 1]; };
  var over = function (top, base) { return top ? [0, 1, 2].map(function (i) { return top[i] * top[3] + base[i] * (1 - top[3]); }) : base; };
  var panel = rgba(getComputedStyle(box.closest('.detail, .card') || box).backgroundColor);
  var held = function (c) { var cs = getComputedStyle(c); return over(rgba(cs.backgroundImage), over(rgba(cs.backgroundColor), panel)); };
  var plain = function (c) { return over(rgba(getComputedStyle(c).backgroundColor), panel); };
  var row = function (r) { var a = held(r.children[0]), b = plain(r.children[r.children.length - 1]); return Math.max.apply(null, [0, 1, 2].map(function (i) { return Math.abs(a[i] - b[i]); })); };
  var c0 = rows[1].children[0], br = box.getBoundingClientRect(), cr = c0.getBoundingClientRect();
  return { box: true, scrolled: box.scrollLeft > 0, sticky: getComputedStyle(c0).position, atLeft: Math.abs(cr.left - br.left) < 2,
           mask: getComputedStyle(box).webkitMaskImage || getComputedStyle(box).maskImage || 'none',
           odd: row(rows[0]), even: row(rows[1]), marked: row(rows[2]), hover: rows[3].matches(':hover') ? row(rows[3]) : null };
})"""


@pytest.mark.parametrize("theme", ("light", "dark"))
def test_a_step_table_scrolled_keeps_its_first_column_readable_in_its_row_s_colour(browser, tmp_path, theme):
    ctl, srv, runs, empty, path = serve_kind(tmp_path, "an")
    try:
        setup = (LAYOUT_JS + f"\n;LAYOUT([{{page: 'tvf', state: 'steps', theme: '{theme}', open: [{json.dumps(STEPS)}]}}]).then(function (r) {{ return r[0].tables; }})")
        got = browser.run(srv.url + "/", W, H, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)",
                          [{"eval": setup}, {"eval": HELD + "(true)"}, {"mouse": "#tiles .dt.steps tbody tr:nth-child(4) > :last-child"}, {"eval": HELD + "(false)"}])
    finally:
        ctl.shutdown()
        srv.stop()
    opened, first, second = got[0], got[1], got[2]
    assert opened["steps"] > 0 and first["box"] and first["scrolled"] and first["sticky"] == "sticky" and first["atLeft"], first
    assert "linear-gradient" not in first["mask"] or first["mask"].startswith("linear-gradient(to right, rgb(0, 0, 0)"), first["mask"]
    assert first["odd"] <= 2 and first["even"] <= 2 and first["marked"] <= 2, first
    assert second["hover"] is not None and second["hover"] <= 2, second


def test_four_cards_stay_two_by_two_while_the_page_measures(browser, tmp_path):
    """Four cards a row at 1280 where every figure fits; while the page is live, a figure a little longer puts them two
    by two and they stay so when it is short again; when it ends, one row again."""
    js = r"""(function () {
      var t = document.getElementById('tiles'), c = t.querySelector('.cards.four'), v = c.querySelector('.tval'), was = v.textContent, out = [];
      var live = QA.cardsLive; QA.cardsLive = function () { return true; };
      QA.cardsFit(t, 'cmrr'); out.push(c.classList.contains('row4'));
      v.textContent = was + ' 0000000000000'; QA.cardsFit(t, 'cmrr'); out.push(c.classList.contains('row4'));
      v.textContent = was; QA.cardsFit(t, 'cmrr'); out.push(c.classList.contains('row4'));
      QA.cardsLive = live; QA.cardsFit(t, 'cmrr'); out.push(c.classList.contains('row4'));
      return out; })()"""
    ctl, srv, runs, empty, path = serve_kind(tmp_path, "an")
    try:
        got = measure(browser, srv, [{"page": "cmrr", "state": "redrawn while live", "js": js}])[0]["js"]
    finally:
        ctl.shutdown()
        srv.stop()
    assert got == [True, False, False, True], got


def export_first_screen(out: Path) -> None:
    """The measurement script's exporter (not a test): each page's plot top and its height in the first screen, for
    each project kind, written to <out>/first_<kind>.json."""
    import tempfile
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        with Browser(Path(tmp) / "browser") as b:
            for kind in KINDS:
                ctl, srv, runs, empty, path = serve_kind(Path(tmp) / kind, kind)
                try:
                    (out / f"first_{kind}.json").write_text(json.dumps(first_screen(b, srv, runs)))
                finally:
                    ctl.shutdown()
                    srv.stop()


if __name__ == "__main__":
    export_first_screen(Path(sys.argv[1]))


def test_the_top_bar_with_the_hookup_confirmed_keeps_the_name_whole(browser, tmp_path):
    """The owner's ordinary state: the hookup confirmed ("✓ Hookup checked", wider), in the app's window, both projects,
    idle in each arrangement (with "Until stopped" where the page has it) and running with the outputs on."""
    bad, seen = [], []
    for kind in KINDS:
        ctl, srv, runs, empty, path = serve_kind(tmp_path / kind, kind)
        try:
            ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
            # (tvl: "Until stopped" beside it)
            states = [{"page": p, "state": f"confirmed, {a}", "arr": a, "tb": True, "js": NAME_WHOLE, "quick": True,
                       "expect": "/Hookup checked/.test(document.getElementById('bar').textContent)" + (" && /Until stopped/.test(document.getElementById('bar').textContent)" if p == "tvl" else "")}
                      for p in ("thd", "tvl") for a in "ABC"]
            states += [{"page": p, "state": "confirmed, running", "tb": True, "js": RUNNING, "expect": RUNNING_SHOWN} for p in ("thd", "tvl")]
            states += [{"page": "thd", "state": "back", "tb": True, "js": BACK, "expect": BACK_SHOWN}]
            got = measure(browser, srv, states)
        finally:
            ctl.shutdown()
            srv.stop()
        seen += [(kind, g["page"], g["state"]) for g in got if g.get("expect")]
        bad += [f"{kind} {x}" for x in findings(got)]
        bad += [f"{kind} {g['page']} {g['state']}: {g['js']}" for g in got if isinstance(g.get("js"), dict)
                and not (g["js"]["whole"] and g["js"]["pick"] and set(g["js"]["fit"]) <= {"fit-1", "fit-2"})]
        bad += [f"{kind} {g['page']} {g['state']}: not shown" for g in got if not g.get("expect")]
    assert len(seen) == 2 * 9, seen
    assert not bad, "\n".join(bad)


# the keyboard on the cards' "Cards…" button, a redraw and a resize of one point: it keeps the keyboard, where the bar
# has a row of its own under the cards (imp, xtalk) and where it stands in the room the last row of cards leaves (thd)
FOCUS = """(function () { var b = document.querySelector('#tiles .cards-bar [data-act=tiles-edit]'); b.focus();
  return { on: !!b.closest('.ck-line'), inRow: b.closest('.cards-bar').classList.contains('in-row'), focused: document.activeElement === b }; })()"""
STILL = "(async function () { QA.render(); QA.renderNow && QA.renderNow(); await new Promise(function (r) { setTimeout(r, 300); }); var a = document.activeElement; return !!a && a.getAttribute('data-act') === 'tiles-edit'; })()"


@pytest.mark.parametrize("kind,page,in_row", (("an", "imp", False), ("an", "xtalk", False), ("dc", "thd", True)))
def test_a_button_of_the_cards_bar_keeps_the_keyboard_through_a_redraw_and_a_resize(browser, tmp_path, kind, page, in_row):
    ctl, srv, runs, empty, path = serve_kind(tmp_path, kind)
    try:
        setup = LAYOUT_JS + f"\n;LAYOUT([{{page: '{page}', state: 'x', tb: true}}]).then(function () {{ return true; }})"
        got = browser.run(srv.url + "/", W, H, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)",
                          [{"eval": setup}, {"eval": FOCUS}, {"eval": STILL}, {"size": [W + 1, H]}, {"eval": STILL}, {"size": [W, H]}, {"eval": STILL}])
    finally:
        ctl.shutdown()
        srv.stop()
    assert got[1] == {"on": False, "inRow": in_row, "focused": True}, got[1]
    assert got[2:] == [True, True, True], got


# where the cards' buttons stand: in the cards' grid, never on the checks line; where the last row of cards is full, on a
# row of their own under every card; else in the room that row leaves (1240 to 1439 wide) or on a row of their own
BAR_AT = """(function () { var bar = document.querySelector('#tiles .cards-bar'); if (!bar) return null;
  var c = bar.closest('.cards'), cards = c ? Array.prototype.slice.call(c.querySelectorAll(':scope > .pc')) : [], B = bar.getBoundingClientRect();
  var low = Math.max.apply(null, cards.map(function (x) { return x.getBoundingClientRect().bottom; }).concat([0]));
  var cols = c ? getComputedStyle(c).gridTemplateColumns.split(' ').filter(Boolean).length : 0;
  return { onChecks: !!bar.closest('.ck-line'), inCards: !!c, inRow: bar.classList.contains('in-row'), full: !!cols && cards.length % cols === 0,
           under: B.top >= low - 1, cards: cards.length, cols: cols }; })()"""


@pytest.mark.parametrize("width,height", ((1280, 800), (1440, 900), (1680, 1000)))
def test_the_cards_buttons_never_stand_on_the_checks_line(browser, served, width, height):
    """Each page with its run on show, the settings on the right and with the graph first: the cards' buttons stay in the
    cards' grid; where the last row of cards is full they have a row of their own under the cards, at every width."""
    kind, ctl, srv, runs, empty, path = served
    states = [{"page": p, "state": a, "arr": a, "tb": True, "js": BAR_AT, "quick": True} for p in runs for a in "AD"]
    got = browser.run(srv.url + "/", width, height, "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)",
                      [{"eval": LAYOUT_JS + f"\n;LAYOUT({json.dumps(states)})"}], timeout=600)[0]
    seen = [g for g in got if g.get("js")]
    assert len(seen) >= len(states) // 2, [(g["page"], g.get("error")) for g in got if not g.get("js")]
    bad = [(g["page"], g["state"], g["js"]) for g in seen if g["js"]["onChecks"] or not g["js"]["inCards"] or (g["js"]["full"] and not g["js"]["under"])
           or (g["js"]["inRow"] and not 1240 <= width <= 1439)]
    assert not bad, bad
