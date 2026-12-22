"""The measure of what a screen reader and the keyboard meet in the window: each page in a state opened in Chrome as
the browser tests open it (tests/browser.py), Chrome's own accessibility tree read (the DevTools protocol's
Accessibility.getFullAXTree) and the keyboard's path walked (Tab pressed from the top of the page until the focus
leaves it or comes back), then counted by kind (tests/a11y_measure.js):

- unnamed: a control (button, link, field, tab, switch, menu item) with no name, or a sign or one letter for one;
- samename: one name for several controls of a page that do different things;
- unlabelled, untied: a field with no label tied to it; a field whose unit or hint, written beside it, is not tied to it;
- noalt, tables: a graph or a picture with no text alternative; a table with no header cells or no name;
- headings, landmarks: not one h1, a level skipped; a landmark twice, unnamed or missing, the page on show not marked;
- unreachable, deadstops: something that can be pressed but not reached by the keyboard; a stop that does nothing;
- order: the keyboard's stops out of the order the page shows them in (top to bottom, start to end, a block whole);
- noring: a stop with no visible focus ring;
- modal: a dialog shown over the window that the focus was not moved into, that the keyboard leaves, or with
  anything outside it a screen reader can still reach;
- inside: a control inside a picture, or inside a thing whose name is given in place of its words;
- owned: a child a list, a row of tabs, a menu, a set of radio buttons or a table does not own;
- state: a choice, a fold or a disclosure said pressed, checked, selected or open otherwise than it is shown;
- headers: a table whose rows have more or fewer cells than it has headers;
- twice: an attribute written twice in one tag of the markup the window writes;
- cut: a name the keyboard reaches cut short of the name the page shows.

    states = page_states(kind, runs)                  # the states walked for a project of a kind
    got = measure(browser.run, srv.url + "/", states)  # [{page, state, counts, found, stops, title}]

Run as a script it serves the two kinds of project of the layout test and writes the counts of every state to a JSON
file: python tests/a11y_tree.py <out.json> [<state filter>]."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

HERE = Path(__file__).resolve().parent
MEASURE_JS = (HERE / "a11y_measure.js").read_text(encoding="utf-8")
W, H = 1280, 800
KINDS = ("unnamed", "samename", "unlabelled", "untied", "noalt", "tables", "headings", "landmarks", "unreachable",
         "deadstops", "order", "noring", "modal", "inside", "owned", "state", "headers", "twice", "cut")
READY = "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.page)"

CK = "#tiles [data-act=present-checks]"
DETAIL = "#tiles .pc [data-act=present-detail]:not([data-fig='*']):not([data-fig='#steps'])"
INFO = "#tiles .pc button.info, #tiles button.info"
# the states laid over the window, as tests/test_layout_1280_browser.py lays them (nothing runs or plays)
RUNNING = """(function () { window.__kept = window.__kept || QA.S.server; var s = window.__kept, p = QA.page();
  QA.S.server = Object.assign({}, s, { job: { id: 'j-a11y', kind: 'run', state: 'running', created: s.rev, measurements: [p],
    progress: { measurement: p, step: 1, steps: 3, label: 'Measuring' } },
    analyzer: Object.assign({}, s.analyzer, { outputOn: '997 Hz at −10.0 dBV on both channels' }) }); return true; })()"""
BACK = "(function () { if (window.__kept) { QA.S.server = window.__kept; window.__kept = null; } return true; })()"
MENU = "(function () { var d = document.querySelector('#graph details.menu'); if (d) d.open = true; return !!d; })()"
RULE = """(async function () { var until = async function (f) { for (var i = 0; i < 100; i++) { var v = f(); if (v) return v; await new Promise(function (r) { setTimeout(r, 100); }); } return null; };
  if (!QA.settings().limits.on) await QA.set('limits', 'on', true); QA.render();
  var b = await until(function () { return document.querySelector('#moreLimits [data-act="rule-add"]:not([disabled])'); }); if (!b) return false;
  var n = document.querySelectorAll('#moreLimits [data-act="rule-del"]').length; b.click();
  return !!(await until(function () { return document.querySelectorAll('#moreLimits [data-act="rule-del"]').length > n; })); })()"""
OVERLAY = "(function () { var b = document.querySelector('#film [data-act=film-overlay]:not(.on)'); if (b) b.click(); return !!b; })()"
QUIT = """(function () { window.__kept = window.__kept || QA.S.server; var s = window.__kept;
  QA.S.server = Object.assign({}, s, { quitAsk: { question: 'A measurement is running. Quit anyway? It stops and nothing of it is kept.' } }); return true; })()"""
# two notes on the graph, as a run keeps them (nothing is saved)
NOTES = """(function () { var r = QA.S.results.thd, v = QA.noteView('thd'); r.annotations = [{ x: 1000, y: -20, text: 'First note', view: v }, { x: 5000, y: -60, text: 'Second note', view: v }];
  QA.graph.invalidate(); return true; })()"""
# the title block's rows of a setting used as today's and of one inferred, as a run kept before them shows them
TODAY = """(function () { window.__today = window.__today || QA.todayFlags; QA.todayFlags = function () { return [{ text: 'DUT gain (input-referred): none kept, levels at the analyzer’s inputs', tip: 'Made before the setting existed', topic: 'readings' }]; };
  var p = QA.present.of('thd'); if (p) p.inferred = [{ label: 'IMD summation method', said: 'Powers (inferred)', why: 'The run kept no record of it' }]; return true; })()"""
TODAY_BACK = "(function () { if (window.__today) { QA.todayFlags = window.__today; window.__today = null; } var p = QA.present.of('thd'); if (p) delete p.inferred; return true; })()"


def steps(state: dict) -> List[Dict[str, Any]]:
    """The driver's steps for one state: drawn, the tree read, the keyboard walked, the findings counted."""
    return [{"eval": MEASURE_JS + f"\n;A11Y.go({json.dumps(state)})"}, {"ax": True},
            {"tabwalk": {"start": "A11Y.start()", "stop": "A11Y.stop()", "max": 900}},
            {"eval": "A11Y.report()"}]


def measure(run: Callable, url: str, states: List[dict], timeout: float = 900, tries: int = 3) -> List[dict]:
    """Each state measured in one tab: [{page, state, opened, counts, found, stops, title, walk}]. A state whose walk
    was not finished (the focus lost, or the page drawn again under it) is taken whole again, up to `tries` times; one
    never finished keeps walk != "done" (the test fails on it, never passes it short)."""
    plan: List[Dict[str, Any]] = []
    for s in states:
        plan += steps(s)
    out = run(url, W, H, READY, plan, timeout=timeout)
    got = []
    for i, s in enumerate(states):
        opened, rep = out[2 * i], out[2 * i + 1]
        for _ in range(tries - 1):
            if rep.get("walk") == "done":
                break
            again = run(url, W, H, READY, steps(s), timeout=timeout)
            opened, rep = again[0], again[1]
        got.append(dict(page=s["page"], state=s.get("state", ""), opened=(opened or {}).get("opened"), **rep))
    return got


def page_states(kind: str, runs: dict, empty: bool = False) -> List[dict]:
    """The states walked for a project of a kind with a run of each page on show (or, empty, with none): each page
    as opened in each of the four arrangements, then the states the brief names."""
    out = []
    pages = list(runs) if not empty else list(runs)
    for p in pages:
        for a in "ABCD":
            out.append({"page": p, "state": ("empty, " if empty else "") + "arrangement " + a, "arr": a})
    if empty:
        return out
    out += [{"page": "thd", "state": "dark", "theme": "dark"},
            {"page": "thd", "state": "the checks opened", "open": [CK]},
            {"page": "thd", "state": "a card's Detail open", "open": [DETAIL]},
            {"page": "thd", "state": "an (i) open", "open": [INFO]},
            {"page": "thd", "state": "the Guide", "guide": True},
            {"page": "thd", "state": "the report dialog", "open": ['#titlebar [data-act="report-open"]']},
            {"page": "thd", "state": "the hookup check", "open": ['#bar [data-act="check"]']},
            {"page": "thd", "state": "a menu open", "js": MENU},
            {"page": "thd", "state": "a run in progress", "js": RUNNING},
            {"page": "thd", "state": "back", "js": BACK},
            {"page": "session", "state": "the Project page"},
            {"page": "analyzer", "state": "the Analyzer page"},
            {"page": "signal", "state": "the Signal path page"},
            {"page": "recipes", "state": "the sequences"},
            {"page": "recipes", "state": "the Sequence editor", "open": ['[data-act="creator-open"]']},
            {"page": "thd", "state": "runs side by side", "js": OVERLAY},
            {"page": "thd", "state": "the quit question", "js": QUIT},
            {"page": "thd", "state": "back from the quit question", "js": BACK},
            {"page": "thd", "state": "two notes on the graph", "js": NOTES},
            {"page": "thd", "state": "a setting used as today's and one inferred", "js": TODAY},
            {"page": "thd", "state": "back from today's", "js": TODAY_BACK},
            {"page": "thd", "state": "the Trash", "open": ['#film [data-act="trash-toggle"]']},
            {"page": "thd", "state": "settings on the left, the Guide open", "arr": "B", "guide": True},
            {"page": "tvf", "state": "a step's preview", "open": ['#tiles [data-act=present-detail][data-fig="#steps"]', '?#tiles tr[data-act="step-pick"]']},
            {"page": "session", "state": "the runs' export sheet", "open": ['[data-act="xfer-export"]']},
            {"page": "analyzer", "state": "the characterisation's sheet", "js": "(async function () { await QA.actions['char-open']({ dataset: {} }); return true; })()"},
            {"page": "analyzer", "state": "the characterisation's readout", "js": "(async function () { await QA.actions['char-view']({ dataset: {} }); return true; })()"},
            {"page": "fr" if "fr" in runs else "tvf", "state": "the limits editor with a rule", "js": RULE}]
    return out


def serve(tmp: Path, kind: str):
    """The layout test's project of a kind, with a second Level & distortion run in it (Run history with several
    runs): (controller, server, runs, empty, path)."""
    import gzip

    import test_layout_1280_browser as L
    from app import engine as E
    ctl, srv, runs, empty, path = L.serve_kind(tmp, kind)
    f = sorted(L.FIX.glob(L.KINDS[kind][3] + ".json.gz"))
    for x in f:
        with gzip.open(x, "rt", encoding="utf-8") as fh:
            r = json.load(fh)
        if r["meas"] == "thd":
            rid = ctl.session.add_run("thd", r.get("settings") or ctl.settings, E.Raw("thd", 48000, {}), r["results"], r.get("verdict"),
                                      {"name": "Before the new valves"})["id"]
            ctl.open_run(runs["thd"])
            runs["thd2"] = rid
            gone = ctl.session.add_run("thd", r.get("settings") or ctl.settings, E.Raw("thd", 48000, {}), r["results"], r.get("verdict"),
                                       {"name": "A run put in the trash"})["id"]
            ctl.open_run(runs["thd"])
            ctl.delete_run(gone)
    runs.pop("thd2", None)
    ctl.set_view({"page": "thd"})
    return ctl, srv, runs, empty, path


def totals(got: List[dict]) -> Dict[str, int]:
    t = {k: 0 for k in KINDS}
    for g in got:
        for k in KINDS:
            t[k] += (g.get("counts") or {}).get(k, 0)
    return t


if __name__ == "__main__":                       # the counts of every state, both kinds: a11y_tree.py <out.json> [filter]
    import tempfile

    sys.path.insert(0, str(HERE))
    from browser import Browser
    out_file = Path(sys.argv[1])
    only = sys.argv[2] if len(sys.argv) > 2 else ""
    result: Dict[str, Any] = {"states": [], "totals": {}}
    tmp = Path(tempfile.mkdtemp(prefix="a11y-"))
    with Browser(tmp / "b") as b:
        for kind in ("an", "dc"):
            ctl, srv, runs, empty, path = serve(tmp / kind, kind)
            try:
                sts = [s for s in page_states(kind, runs) if only in s["page"] + " " + s["state"]]
                got = []
                for i in range(0, len(sts), 8):
                    got += measure(b.run, srv.url + "/", sts[i:i + 8])
                ctl.open_project(empty)
                sts = [s for s in page_states(kind, runs, empty=True) if only in s["page"] + " " + s["state"]]
                for i in range(0, len(sts), 8):
                    got += measure(b.run, srv.url + "/", sts[i:i + 8])
            finally:
                ctl.shutdown()
                srv.stop()
            for g in got:
                g["kind"] = kind
            result["states"] += got
            print(kind, totals(got), flush=True)
    result["totals"] = totals(result["states"])
    out_file.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result["totals"]))
