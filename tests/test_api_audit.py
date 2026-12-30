"""The API against the window, measurement for measurement: whatever a page of the window can start and show, a script can
start and fetch. Every measurement is run through HTTP on the simulated analyzer and its results, readings, every view
of its graph, its CSV, its record and its recording are fetched; every route has a client method; every address the
window's own code calls is a route (the window has no other way in)."""
import re
import time
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the plots and reports need the app extras (pip install -e '.[app]')

from app import engine as E                          # noqa: E402
from app import plots                                # noqa: E402
from app import settings as ST  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import ROUTES, AppServer  # noqa: E402
from app.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6}, "fr": {"len": 65536, "level": -6.0, "range": 6},
         "noise": {"fft": 8192, "range": 0}, "tvf": {"pts": "1", "fft": 8192, "level": -10.0, "settle": None},
         "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192}, "xtalk": {"pts": "1", "fft": 8192}, "zout": {"load2": 4, "pts": "1", "fft": 8192},
         "cmrr": {"pts": "1", "fft": 8192}, "wave": {}, "imd": {}, "maxout": {"top": -6.0}, "trend": {"duration": 4.0, "fft": 8192},
         "pop": {"duration": 2.0, "range": 0}, "gen": {"duration": 1.0, "fft": 8192}, "imp": {"len": 65536},
         "wf": {"duration": 8.0, "source": "The analyzer", "depth": 0.1},
         # the DAC's own measurements: a simulated DAC of the demo plays them (the quick checks, short readings)
         "dac": {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.3},
         "nmod": {"what": "Signal modulation (6.4.4)"}, "oob": {"what": "Out-of-band noise"}, "lowlevel": {"what": "Low-level tone"},
         "jtest": {"bits": 24}, "impulse": {"window": 0.1, "length": 1.0}}


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("API audit", dut="none")
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def test_the_engine_the_settings_and_the_window_list_the_same_measurements():
    assert set(E.ACQUIRE) == set(E.ANALYSE) == set(ST.MEASUREMENTS) == set(plots.VIEWS) == set(plots.VIEW_MAP)
    core = (ROOT / "app" / "ui" / "js" / "core.js").read_text()
    for m in ST.MEASUREMENTS:
        assert re.search(r"\b" + m + r"\b", core), f"the window's code doesn't know {m}"
        assert m in ST.SCHEMA and m in ST.TITLES and m in QUICK


SAMPLES = ("thd", "r0001", "x0001", "j0001", "0", "a name")       # what goes where an address has a measurement, a run, a name...


def addresses(src: str, quotes: str):
    """Every API address a piece of code can make, from its string literals: each placeholder, and whatever is
    appended to a literal that ends in a slash, filled with each sample in turn."""
    import itertools
    out = set()
    for lit in set(re.findall("[" + quotes + r"](/api/v1[^\s" + quotes + r"?]*)", src)):
        parts = re.split(r"\$?\{[^}]*\}", lit)
        tails = [""] + (list(SAMPLES) if lit.endswith("/") else [])
        for combo in itertools.product(SAMPLES, repeat=len(parts) - 1):
            filled = "".join(a + b for a, b in zip(parts, combo + ("",)))
            out.update(filled + t for t in tails)
    q = "[" + quotes + "]"                              # 'address/' + something + '/more'
    for head, tail in re.findall(q + r"(/api/v1[^\s" + quotes + r"?]*/)" + q + r"\s*\+[^+;,]+\+\s*" + q + r"(/[^\s" + quotes + r"?]*)" + q, src):
        out.update(head + sample + tail for sample in SAMPLES)
    return out


def client_calls(src: str):
    """Every (verb, address) the client's code can send: each self.get(...) is a GET, each self.request("VERB", ...)
    that verb; an address held in a name is read from that name's assignment in the same method."""
    import ast
    tree, out = ast.parse(src), set()
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        names = {t.id: n.value for n in ast.walk(fn) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        for call in ast.walk(fn):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "self"):
                continue
            if call.func.attr == "get" and call.args:
                verb, where = "GET", call.args[0]
            elif call.func.attr == "request" and len(call.args) > 1 and isinstance(call.args[0], ast.Constant):
                verb, where = call.args[0].value, call.args[1]
            else:
                continue
            if isinstance(where, ast.Name):
                where = names.get(where.id, where)
            out.update((verb, a) for a in addresses(ast.get_source_segment(src, where) or "", "\"\'"))
    return out


def routes_without_a_client_call(src: str):
    """The routes no call in this client source makes with the route's own verb."""
    made = client_calls(src)
    return [(m, pat) for m, pat, _, _ in ROUTES if not any(v == m and re.fullmatch(pat, a) for v, a in made)]


def test_every_route_has_a_client_method():
    missing = routes_without_a_client_call((ROOT / "app" / "client.py").read_text())
    assert len(ROUTES) > 95 and missing == []


def test_every_address_the_window_calls_is_a_route():
    js = "".join(p.read_text() for p in sorted((ROOT / "app" / "ui" / "js").glob("*.js")))
    called = addresses(js, "\'`")
    assert len(called) > 60
    literal = set(re.findall(r"[\'`](/api/v1/[a-zA-Z/.-]*)", js))
    for stem in sorted(literal):
        made = [a for a in called if a.startswith(stem)]
        assert any(re.fullmatch(pat, a) for _, pat, _, _ in ROUTES for a in made), f"the window calls {stem}, which is no route"


def run_through(c, m):
    """Start a measurement over HTTP and see it through, answering whatever it stops to ask."""
    job = c.run(m)
    for _ in range(6):
        job = c.wait(job["id"], 120)
        if job["state"] != "waiting":
            break
        assert job["prompt"]["text"]
        c.continue_job(job["id"], by="the audit")
    assert job["state"] == "done", (m, job)
    return job


@pytest.mark.parametrize("m", ST.MEASUREMENTS)
def test_a_measurement_runs_and_gives_all_its_data_over_http(app, m):
    c, ctl, tmp = app
    c.connect()
    c.set(**{g: kv for g, kv in QUICK.items() if kv and g in ("analyzer", m)})
    if m in ST.DAC_ONLY:              # a DAC-only measurement plays from the dac group's digital source, set on the dac group
        c.set(dac=QUICK["dac"])
    if m in ST.DAC_FILES_ONLY:        # ... or, where its signal is one file played whole, from test files
        c.set(dac={"source": "Test files", "player": "This computer"})
    if m == "imp":
        c.set(session={"dut": "jig", "device": "a part", "rs": 1000}, path={"mode": "Unbalanced"})
    elif m in ("zout", "maxout"):
        c.set(session={"dut": "device", "device": "an amplifier", "load": 8})
    c.confirm_hookup(key=c.hookup()["key"], by="the audit")
    before = []                         # the runs kept before this one
    if m in ST.DAC_ONLY and m != "dac":  # the DAC checked for its device and format first (12.6: 409 dac_not_checked)
        before = run_through(c, "dac")["runIds"]
    job = run_through(c, m)
    rid = job["runIds"][-1]
    # what the page shows: the results (with the graph's arrays), the readings table, every view of the graph
    res = c.results(m)
    assert res["runId"] == rid and res["results"]["summary"] and res["results"].get("checks") is not None
    assert c.results(m, graph=False)["results"]["summary"] == res["results"]["summary"]
    rows = c.readings(m)["rows"]
    assert rows and all(len(r) == 3 for r in rows)
    for view in plots.VIEWS[m]:
        assert c.plot(m, view=view, width=600, height=300)[:4] == b"\x89PNG", (m, view)
    assert c.plot(run=rid)[:4] == b"\x89PNG"
    # the run on file: its record, its data as CSV, analysed again, its picture and its recording
    rec = c.run_record(rid)
    assert rec["meas"] == m and rec["settings"][m] == c.settings()[m] and rec["results"]["summary"] == res["results"]["summary"]
    csv = c.run_csv(rid)
    assert csv.startswith("run," + rid) and csv.count("\n") > 5
    assert c.run_results(rid)["results"]["summary"]
    assert Path(c.export_png(run_id=rid)["path"]).exists()
    if m == "trend":                                         # readings over time: no recording to give
        with pytest.raises(ClientError) as e:
            c.run_audio(rid)
        assert e.value.status == 409
    else:
        wav = c.run_audio(rid)
        assert wav[:4] == b"RIFF" and len(wav) > 44 + 8 * 1024
    rep = c.report("both", run_ids=[rid], sections={"contents": True, "harmonics": True})
    assert c.download(rep["files"][-1])[:4] == b"%PDF" and [r["id"] for r in c.runs()] == before + [rid]
    if m in ("tvf", "tvl"):
        assert c.step_preview(rid, 0)["i"] == 0
    if m in ("thd", "noise", "gen"):
        zoom = c.spectrum(m, 900.0, 1100.0)["spectrum"]                    # the spectrum again, every column between two frequencies
        assert zoom["fmin"] >= 890.0 and zoom["fmax"] <= 1110.0 and len(zoom["Lmx"]) == zoom["cols"]


def test_live_listening_repeating_and_several_measurements_as_one_job_over_http(app):
    c, ctl, tmp = app
    c.connect()
    c.set(**{g: QUICK[g] for g in ("analyzer", "thd", "noise")})
    c.confirm_hookup(key=c.hookup()["key"], by="the audit")
    c.live_start("thd")                                      # live: readings as they come, one kept as a run
    seen = None
    for _ in range(100):
        seen = c.live_latest()
        if seen:
            break
        time.sleep(0.05)
    assert seen["channels"]["L"]["level"] is not None and seen["live"]["seq"] >= 1
    kept = c.live_keep()
    c.live_stop()
    assert kept["id"] in [r["id"] for r in c.runs()]
    with pytest.raises(ClientError):
        c.repeat("noise")                                    # the pages that go live don't repeat
    c.set(fr=QUICK["fr"])
    rep = c.repeat("fr")                                     # again and again until stopped; the last pass is kept
    time.sleep(0.5)
    c.cancel(rep["id"])
    assert c.wait(rep["id"], 30)["state"] in ("cancelled", "done")
    seq = c.sequence(["thd", "noise"], wait=True)            # several, one after the other, as one job
    assert seq["state"] == "done" and len(seq["runIds"]) == 2


# Every click the window answers (QA.on in main.js), and what it comes to. Three kinds:
#   routes        the click calls them, so a script calls the same;
#   "draft: ..."  the click only edits something being filled in (a sheet, a table), which the routes named then send;
#   "looks"       how this window looks, nothing the app knows of: a script asks for these with POST /api/v1/window
#                 (LOOKS_BY says with which command) and reads how the window looks from the same call's answer.
#                 The few with no command only close or cancel something being filled in, or show more of a list.
# A new click without an entry here fails the test below: it needs its route, or a reason to have none.
LOOKS = "looks"
ACTIONS = {
    "axes-apply": LOOKS, "axes-toggle": LOOKS, "alert-clear": "POST /alerts/clear", "annot-del": "PUT /runs/r0001/annotations", "annot-toggle": "draft: PUT /runs/r0001/annotations",
    "baseline-forget": "DELETE /baseline", "check": "draft: POST /hookup/confirm", "compare-save": "POST /compare/thd/save",
    "connect": "POST /connect", "connect-demo": "POST /connect", "disconnect": "POST /disconnect",
    "creator-open": "draft: GET /recipes/quick", "creator-close": LOOKS, "creator-save": "POST /recipes; PUT /recipes/quick",
    "creator-overwrite": "POST /recipes", "creator-rename": LOOKS, "creator-from-file": "POST /dialog; POST /recipes/import",
    "creator-older-save": "POST /recipes; PUT /recipes/quick", "creator-older-back": LOOKS,      # what saving changes, said once more: saved, or not yet
    "creator-reset-all": "draft: POST /recipes",       # every modified setting back to its default, on a second click
    "creator-preset-drop": "draft: POST /recipes",     # a missing preset let go: the step has its own settings
    "creator-step-add": "draft: POST /recipes", "creator-step-del": "draft: POST /recipes", "creator-step-dup": "draft: POST /recipes",
    "creator-step-move": "draft: POST /recipes", "creator-before": LOOKS, "creator-limit-add": "draft: POST /recipes",
    "creator-step-open": LOOKS, "creator-step-defaults": "draft: POST /recipes",
    "creator-unset": "draft: POST /recipes", "creator-follow": "draft: POST /recipes",
    "creator-plain": "draft: POST /recipes", "creator-level-add": "draft: POST /recipes", "creator-level-del": "draft: POST /recipes",
    "creator-level-menu": LOOKS,                       # opens the level's choice menu in the creator: nothing of the draft changes
    "creator-choice-add": "draft: POST /recipes", "creator-choice-del": "draft: POST /recipes", "creator-summary": LOOKS,
    "curve-edit": "draft: PUT /limits/curve/fr", "curve-from-run": "draft: PUT /limits/curve/fr", "curve-handle": "draft: PUT /limits/curve/fr",
    "curve-point-add": "draft: PUT /limits/curve/fr", "curve-point-del": "draft: PUT /limits/curve/fr", "curve-cancel": LOOKS,
    "curve-import": "POST /dialog; PUT /limits/curve/fr", "curve-remove": "DELETE /limits/curve/fr", "curve-save": "PUT /limits/curve/fr",
    "dates": LOOKS, "diag-bundle": "POST /diagnostics/bundle", "dismiss": LOOKS, "explain": LOOKS,
    "film-all": LOOKS, "film-more": LOOKS, "film-delete": "DELETE /runs/r0001", "film-open": "POST /runs/r0001/open", "film-overlay": "PUT /overlays/thd",
    "fr-cal-clear": "DELETE /fr/calibration", "fr-cal-store": "POST /fr/calibration", "fr-curve-clear": "PUT /fr/curve",
    "fr-curve-import": "POST /dialog; PUT /fr/curve", "gen-file": "POST /dialog; PATCH /settings", "genref-from-run": "POST /generator-reference",
    "guide": LOOKS, "guide-all": LOOKS, "hookup-cancel": LOOKS, "hookup-check": "draft: POST /hookup/confirm",
    "sequence-again": "GET /hookup",                 # the hookup sheet of a sequence: what it plays asked for again
    "cond-change": LOOKS,                            # the hookup sheet's Test conditions: one line opened into its box
    "temp-unit": LOOKS,                              # the unit the room temperature is typed in: the window's own
    "open-conditions": "PUT /view",                  # Next run's line: the DAC page, at Test conditions
    "refused-close": LOOKS,                          # the page's message of a run refused for want of the DAC check: closed
    "stopped-close": LOOKS,                          # the page's message after a stopped run (which runs it saved): closed
    "char-open": "POST /analyzer/characterise/prepare", "char-level": "draft: POST /analyzer/characterise", "char-analyzer-source": "PATCH /settings", "char-tick": "draft: POST /analyzer/characterise",
    "char-wiring": "draft: POST /analyzer/characterise", "char-pick": "draft: POST /analyzer/characterise", "char-check": "draft: POST /analyzer/characterise",
    "char-cancel": LOOKS, "char-start": "POST /analyzer/characterise", "char-view": "GET /analyzer/characterisation",
    "char-view-close": LOOKS, "char-end-close": LOOKS, "char-view-rate": LOOKS,
    "c384-run": "POST /analyzer/check384", "c384-csv": "POST /dialog; POST /analyzer/check384/export", "c384-view": "GET /analyzer/check384", "c384-go": "GET /analyzer/check384", "before-check": "draft: POST /hookup/confirm", "hookup-why": LOOKS,
    "hookup-confirm": "POST /hookup/confirm", "hookup-wiring": "PUT /view", "hookup-revoke": "POST /hookup/revoke", "job-continue": "POST /jobs/j0001/continue", "job-choose": "POST /jobs/j0001/continue",
    "keep": "POST /live/keep", "limit-handle": "PATCH /settings", "live": "POST /live/start",
    "dac-shows-clear": "PATCH /settings",            # the one field of earlier versions (dac.shows) emptied: a setting changed
    "dac-view": "PATCH /settings",                   # a view of a DAC's generic result: the page's view set where it names one
    "lt-delete": "DELETE /references/x0001", "lt-import": "POST /dialog; POST /references", "lt-toggle": "PUT /references/x0001",
    "marker": LOOKS, "marker-close": LOOKS, "mono": LOOKS, "nav": "PUT /view",
    "note-cancel": LOOKS, "note-edit": "draft: PUT /runs/r0001/note", "note-save": "PUT /runs/r0001/note; PUT /runs/r0001/name",
    "outputs-off": "POST /outputs/off", "overlay-remove": "PUT /overlays/thd", "panel-defaults": "POST /settings/defaults", "setting-reset": "POST /settings/defaults", "panel-fold": LOOKS,
    "part-keep": "PUT /parts", "part-remove": "PUT /parts", "peak-reset": "POST /live/peak/reset", "pin-remove": LOOKS,
    "png": "POST /export/png", "pref-open-last": "PATCH /prefs", "pref-follow": "PATCH /prefs", "result-layout": "PATCH /prefs", "pref-release": "PATCH /prefs", "release-close": LOOKS,
    "uninstall-open": "GET /uninstall", "uninstall-cancel": LOOKS, "uninstall-go": "POST /uninstall",
    "preset-apply": "POST /presets/thd/apply", "preset-delete": "DELETE /presets/thd/a name", "preset-save": "PUT /presets/thd",
    "project-browse": "POST /dialog", "project-close": "POST /project/close", "project-characterise": "POST /project/close; POST /analyzer/characterise/prepare", "project-reopen": "POST /projects/open", "project-delete": "DELETE /project",
    "project-export": "POST /dialog; POST /project/export", "project-new": "POST /projects", "new-wiring": "draft: POST /projects", "new-how": "draft: POST /projects", "new-seq": "draft: POST /projects", "new-seq-make": "draft: GET /recipes/quick",
    "project-open": "POST /projects/open", "project-saveas": "POST /project/save-as",
    "rated-into": "PATCH /settings", "projects-browse": "GET /projects", "projects-cancel": LOOKS, "imported-close": LOOKS,
    "projects-pick": "draft: POST /projects/open", "projects-open": "POST /projects/open", "projects-delete": "DELETE /projects", "projects-import": "POST /dialog; POST /projects/open; POST /projects/import",
    "recipe-delete": "DELETE /recipes/quick", "recipe-export": "POST /dialog; POST /recipes/quick/export", "recipe-folder": "POST /reveal",
    "recipe-import": "POST /dialog; POST /recipes/import", "recipe-open": "PUT /view", "recipe-run": "POST /recipes/quick/run",
    "recipe-rerun": "POST /recipes/quick/run", "recipe-steps": LOOKS, "step-tick": "PUT /recipes/quick/steps", "step-undo": "PUT /recipes/quick/steps",
    "step-notice-close": LOOKS, "step-abort": "POST /jobs/j0001/abort-step", "rest-skip": "POST /jobs/j0001/skip-rest",
    "recipe-report": "draft: POST /report", "quit-answer": "POST /quit/answer",
    "record": "POST /live/record", "record-stop": "POST /live/record/stop", "repeat": "POST /repeat",
    "report": "POST /report", "report-open": "draft: POST /report", "rs-cancel": LOOKS, "rs-make": "POST /report", "rs-pick": "draft: POST /report",
    "rs-sec": "draft: POST /report", "rs-set": "draft: POST /report", "reveal": "POST /reveal", "revert-one": "POST /settings/revert", "revert-all": "POST /settings/revert", "chg-show": LOOKS,
    "rule-add": "PATCH /limits/rules", "rule-del": "PATCH /limits/rules", "run": "POST /run; POST /live/start", "run-wav": "POST /runs/r0001/audio",
    "settings-redo": "POST /settings/redo", "settings-undo": "POST /settings/undo", "settings-put-back": "POST /settings/put-back", "set-many": "PATCH /settings", "setup-export": "POST /dialog; POST /setup/export", "tvf-testfile": "POST /dialog; POST /tvf/testfile",
    "setup-import": "POST /dialog; POST /setup", "single": "POST /run", "run-mode": LOOKS, "snap-toggle": LOOKS, "sort": LOOKS,
    "speaker-import": "POST /dialog; PUT /speaker", "speaker-remove": "DELETE /speaker", "speaker-run": "PUT /speaker",
    "step-close": LOOKS, "steps-sort": LOOKS, "step-open": "POST /runs/r0001/open", "stretch": "GET /runs/r0001/stretch", "stretch-close": LOOKS, "listen": "GET /runs/r0001/residual.wav", "listen-stop": LOOKS, "listen-save": "POST /runs/r0001/residual", "step-move": "GET /runs/r0001/steps/0", "step-pick": "GET /runs/r0001/steps/0", "stop": "POST /jobs/j0001/cancel; POST /live/stop",
    "descriptions": LOOKS, "pop-more": LOOKS,
    "theme": LOOKS, "tile-toggle": LOOKS, "tiles-all": LOOKS, "tiles-edit": LOOKS, "tiles-more": LOOKS,
    "present-mode": "POST /results/thd/analysis", "present-regrade": "POST /results/thd/analysis", "present-sweep": "POST /runs/r0001/open; PUT /view", "present-detail": LOOKS, "present-checks": LOOKS, "present-check": LOOKS,
    "present-card": LOOKS, "present-stim": LOOKS, "present-view": LOOKS, "present-views-more": LOOKS, "present-fitted": LOOKS,
    # a cell of the checks by tone (its reason under the table) and a notice's Evidence (the checks opened at its row):
    # the run's presentation already holds both, nothing is asked of the program
    "present-cell": LOOKS, "present-notice": LOOKS,
    "toast-act": LOOKS, "toggle-ch": LOOKS, "topic-close": LOOKS,
    "trash-empty": "DELETE /trash", "trash-restore": "POST /trash/r0001/restore", "trash-toggle": LOOKS,
    "weight-clear": "PUT /weighting", "weight-import": "POST /dialog; PUT /weighting",
    "xfer-all": "draft: POST /runs/export", "xfer-cancel": LOOKS, "xfer-export": "draft: POST /runs/export", "xfer-go": "POST /runs/export; POST /runs/import",
    "xfer-import": "POST /dialog; POST /runs/import", "xfer-import-folder": "POST /dialog; POST /runs/import", "xfer-pick": "draft: POST /runs/export",
    "zoom-back": LOOKS, "zoom-reset": LOOKS,
}

# The clicks that are only looks, and the command of POST /api/v1/window that does the same from outside. None: the click
# closes or cancels something being filled in, opens the tiles' chooser, or shows more of a list; a script has no use for
# it (it sends the finished thing, and reads whole lists from their routes).
LOOKS_BY = {"descriptions": "descriptions", "pop-more": None, "axes-apply": "zoom", "axes-toggle": None, "dates": "dates", "explain": "explain", "guide": "guide", "marker": "marker", "marker-close": "marker-close", "mono": "mono-toggle",
            "panel-fold": "fold", "run-mode": "run-mode", "pin-remove": "pin-remove", "snap-toggle": "snap", "sort": "sort", "theme": "theme-toggle",
            "tile-toggle": "tile", "tiles-all": "tiles-all", "toggle-ch": "channel", "topic-close": "topic-close", "zoom-back": "zoom-back",
            "zoom-reset": "zoom-reset",
            "creator-close": None, "creator-rename": None, "creator-older-back": None, "creator-step-open": None, "creator-before": None, "creator-summary": None, "creator-level-menu": None,
            "curve-cancel": None, "dismiss": None, "film-all": None, "film-more": None, "guide-all": None, "hookup-cancel": None,
            "hookup-why": None, "note-cancel": None, "rs-cancel": None, "step-close": None, "steps-sort": None, "stretch-close": None, "listen-stop": None, "tiles-edit": None,
            "tiles-more": None, "toast-act": None, "trash-toggle": None, "xfer-cancel": None, "projects-cancel": None, "imported-close": None,
            "char-cancel": None, "char-view-close": None, "char-end-close": None, "char-view-rate": None,
            "present-stim": "stimulus", "present-view": "graph-view", "present-views-more": None, "present-fitted": "fitted", "present-detail": None,
            "present-checks": None, "present-check": None, "present-card": None, "present-cell": None, "present-notice": None,
            "chg-show": None, "cond-change": None, "temp-unit": None, "refused-close": None, "stopped-close": None,
            "recipe-steps": None, "step-notice-close": None, "release-close": None, "uninstall-cancel": None}     # (0.52.0: the Test sequences table's steps shown, its notice closed)


def test_what_is_only_looks_can_be_asked_of_the_window_from_outside():
    from app.controller import Controller
    assert set(LOOKS_BY) == {k for k, v in ACTIONS.items() if v == LOOKS}
    assert {v for v in LOOKS_BY.values() if v} <= set(Controller.WINDOW_COMMANDS)
    # and what the mouse does on the graph with no button to click: a cursor, a pin, a zoom, the graph's height
    assert {"cursor", "cursor-clear", "pin", "pins-clear", "zoom", "plot-height", "looks"} <= set(Controller.WINDOW_COMMANDS)


def test_every_click_in_the_window_has_its_route_or_is_only_looks():
    main = (ROOT / "app" / "ui" / "js" / "main.js").read_text()
    clicks = set(re.findall(r"QA\.on\('([a-z0-9-]+)'", main))
    assert len(clicks) > 140
    assert clicks - set(ACTIONS) == set(), "a click with no entry in ACTIONS: its route, or why it has none"
    assert set(ACTIONS) - clicks == set(), "ACTIONS names clicks the window no longer has"
    for name, what in ACTIONS.items():
        if what == LOOKS:                                # only looks: its handler (one line) calls nothing
            line = re.search(r"QA\.on\('" + name + r"',[^\n]*", main).group(0)
            assert "/api/v1" not in line, name
            continue
        for item in what.replace("draft: ", "").split("; "):
            method, path = item.split(" ", 1)
            assert any(m == method and re.fullmatch(pat, "/api/v1" + path) for m, pat, _, _ in ROUTES), (name, item)
    # the settings in the panels are all one route's: whatever carries data-set is in the schema, so PATCH /settings takes it
    js = "".join(p.read_text() for p in sorted((ROOT / "app" / "ui" / "js").glob("*.js")) if p.name != "selftest.js")
    named = set(re.findall(r"R\.(?:pick|inp|area)\('([a-zA-Z]+)', '([a-zA-Z0-9]+)'", js))
    assert len(named) > 150 and [gk for gk in sorted(named) if gk[0] not in ST.SCHEMA or gk[1] not in ST.SCHEMA[gk[0]]] == []


def test_the_window_goes_to_what_a_script_runs(app):
    c, ctl, tmp = app
    c.connect()
    c.set(**{g: QUICK[g] for g in ("analyzer", "thd", "noise", "fr")})
    c.confirm_hookup(key=c.hookup()["key"], by="the audit")
    assert c.state()["prefs"] == {"openLastAtStart": False, "followRuns": True, "resultLayout": "columns", "checkForRelease": True}
    c.view(page="analyzer")
    c.run("thd", wait=True)
    assert c.view()["page"] == "thd"                          # a run brings its page up
    c.view(page="analyzer")
    c.run("thd", wait=True, show=False)
    assert c.view()["page"] == "analyzer"                     # unless it asks not to
    c.set_prefs(followRuns=False)
    c.run("noise", wait=True)
    assert c.view()["page"] == "analyzer" and c.state()["prefs"]["followRuns"] is False      # or the preference says not to
    c.run("noise", wait=True, show=True)
    assert c.view()["page"] == "noise"                        # the call's own word comes first
    c.set_prefs(followRuns=True)
    c.view(page="session")
    seen = set()
    job = c.sequence(["thd", "fr", "noise"])                  # several as one job: each measurement's page as its turn comes
    while c.job(job["id"])["state"] == "running":
        seen.add(c.view()["page"])
    assert c.wait(job["id"], 60)["state"] == "done" and c.view()["page"] == "noise" and seen - {"session"} <= {"thd", "fr", "noise"}
    c.view(page="session")
    # a sequence: its page, Test sequences, kept on show while it runs (0.52.0; before, each step's page in turn)
    assert c.run_recipe("quick", wait=True)["state"] == "done" and c.view()["page"] == "recipes"
    c.view(page="session")
    c.run_recipe("quick", wait=True, show=False)
    assert c.view()["page"] == "session"
    c.confirm_hookup(key=c.hookup()["key"], by="the audit")
    c.live_start("thd")
    assert c.view()["page"] == "thd"                          # and live mode
    c.live_stop()
    c.view(page="fr")
    c.live_start("noise", show=False)
    assert c.view()["page"] == "fr"
    c.live_stop()
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/run", {"measurement": "thd", "show": "yes"})
    assert e.value.status == 400


def test_whatever_changes_the_results_on_show_changes_their_stamp(app):
    """The state's stamps tell whoever shows a measurement's results to fetch them again: after a run, an analysis
    setting, a correction or weighting curve, a note on the graph, whoever made the change."""
    c, ctl, tmp = app
    c.connect()
    c.set(**{g: QUICK[g] for g in ("analyzer", "thd", "noise", "fr")})
    c.confirm_hookup(key=c.hookup()["key"], by="the audit")
    for m in ("fr", "noise", "thd"):
        c.run(m, wait=True)
    stamp = lambda m: c.state()["stamps"][m]                  # noqa: E731

    def moved(m, do):
        before = stamp(m)
        out = do()
        assert stamp(m) > before, do
        return out
    rid = c.state()["current"]["thd"]
    moved("thd", lambda: c.run("thd", wait=True))
    moved("thd", lambda: c.set_annotations(c.state()["current"]["thd"], [{"view": "Spectrum", "x": 1000.0, "y": -50.0, "text": "here"}]))
    assert c.results("thd")["annotations"][0]["text"] == "here"
    before = stamp("thd")
    c.set_annotations(rid, [{"view": "Spectrum", "x": 1000.0, "y": -50.0, "text": "an older run"}])
    assert stamp("thd") == before                             # a run that isn't on show: nothing shown changed
    assert moved("thd", lambda: c.set(thd={"win": "Blackman-Harris"}))["stamps"]["thd"] == stamp("thd")     # the reply carries them too
    c.set(fr={"corr": "On"})
    moved("fr", lambda: c.set_fr_curve(points=[[20, 5.0], [20000, 5.0]], name="five"))
    moved("fr", lambda: c.set_fr_curve(points=None))
    c.set_weighting(points=[[20, -20.0], [20000, -20.0]], name="twenty")
    c.set(noise={"weight": "User"})
    moved("noise", lambda: c.set_weighting(points=[[20, -10.0], [20000, -10.0]], name="ten"))
    # (the run on show is analysed again off the window's path since the saved-runs build: its stamp moves again when that
    # lands, so the reads end first)
    for _ in range(600):
        if not c.state()["reading"]:
            break
        time.sleep(0.05)
    before = stamp("noise")
    c.results("noise")                                        # reading them is not a change
    assert stamp("noise") == before


def test_a_script_asks_the_window_and_the_window_answers(app):
    c, ctl, tmp = app
    r = c.window("theme-dark", timeout=0.3)                  # nobody there
    assert r["done"] is False and "No window" in r["reason"] and c.state()["windowAsk"]["command"] == "theme-dark"
    assert r["window"] is None                               # and so nothing to say about how it looks
    answers = []

    def a_window():                                          # what the window's code does: sees the ask in the state, does it, says so
        seen, rev = c.state()["windowAsk"]["n"], -1
        for _ in range(3):
            st = c.state(after=rev, timeout=5)
            rev, ask = st["rev"], st["windowAsk"]
            if ask["n"] > seen:
                seen = ask["n"]
                answers.append(ask)
                c.request("POST", "/api/v1/window", {"done": ask["n"], "ok": ask["command"] != "zoom-reset",
                                                     "looks": {"page": "thd", "layout": "A", "cursor": None, "pins": []}})
                if len(answers) == 2:
                    return
    import threading
    t = threading.Thread(target=a_window, daemon=True)
    t.start()
    time.sleep(0.3)
    r = c.window("zoom", x0=900, x1=1100)
    assert r["done"] is True and r["reason"] is None and answers[-1]["args"] == {"x0": 900, "x1": 1100}
    assert r["window"] == {"page": "thd", "layout": "A", "cursor": None, "pins": []}      # how the window says it looks afterwards
    r = c.window("zoom-reset")
    assert r["done"] is False and "nothing to do" in r["reason"] and r["window"]["page"] == "thd"      # nothing done: it still says how it looks
    t.join(5)
    for bad in ("nonsense", "", "topic-", "page-"):
        with pytest.raises(ClientError) as e:
            c.window(bad, timeout=0.1)
        assert e.value.status == 400 and e.value.code == "bad_command"
    assert c.window("topic-thdn", timeout=0.1)["done"] is False and c.window("page-fr", timeout=0.1)["command"] == "page-fr"
    # every command the window knows is one the API lets through, and the other way round
    main = (ROOT / "app" / "ui" / "js" / "main.js").read_text()
    body = main[main.index("QA.command = (name, args) =>"):main.index("// The run of the page on show one older")]
    known = set(re.findall(r"name === '([a-z-]+)'", body)) | {"layout-A", "layout-B", "layout-C", "layout-D"}
    listed = set(ctl.WINDOW_COMMANDS) - {"topic-KEY", "page-PAGE"}
    assert known == listed, (sorted(known - listed), sorted(listed - known))
    for name in sorted(listed):
        assert c.window(name, timeout=0.01)["command"] == name


# -- W-19: the window sends only fields its routes take ---------------------------------------------------------------------------
def _js_args(src: str, start: int):
    """The arguments of the call whose '(' is at src[start], as text, split at the top level (strings, brackets and
    template literals kept whole), and where the call ends."""
    args, depth, part, i, quote = [], 0, "", start + 1, None
    while i < len(src):
        ch = src[i]
        if quote:
            part += ch
            if ch == "\\":
                part += src[i + 1]
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
            part += ch
        elif ch in "([{":
            depth += 1
            part += ch
        elif ch in ")]}":
            if depth == 0:
                args.append(part.strip())
                return args, i
            depth -= 1
            part += ch
        elif ch == "," and depth == 0:
            args.append(part.strip())
            part = ""
        else:
            part += ch
        i += 1
    raise ValueError("unclosed call")


def _js_top_objects(text: str):
    """The object literals at the top of an expression, parentheses or not ('a ? { x: 1 } : ({})' -> ['x: 1', '']),
    leaving out those inside another object or a list."""
    out, depth, quote, begin = [], 0, None, None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote and text[i - 1] != "\\":
                quote = None
            continue
        if ch in "'\"`":
            quote = ch
        elif ch in "[{":
            if ch == "{" and depth == 0:
                begin = i
            depth += 1
        elif ch in "]}":
            depth -= 1
            if ch == "}" and depth == 0 and begin is not None:
                out.append(text[begin + 1:i])
                begin = None
    return out


def _js_keys(inner: str):
    keys, depth, quote, part = [], 0, None, ""
    for i, ch in enumerate(inner + ","):
        if quote:
            part += ch
            if ch == quote and inner[i - 1:i] != "\\":
                quote = None
            continue
        if ch in "'\"`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            k = part.strip()
            if k and not k.startswith("..."):
                keys.append(k.split(":")[0].strip().strip("'\""))
            part = ""
        else:
            part += ch
    return keys


def _route_sample(pattern: str) -> str:
    """A path that fits a route's pattern."""
    from app.server import M_RE
    p = pattern.replace(M_RE, "thd")
    for rx, v in ((r"(r[0-9]+)", "r0001"), (r"(x[0-9]+)", "x0001"), (r"([A-Za-z0-9_-]+)", "quick"), (r"([A-Za-z0-9]+)", "j0001"),
                  (r"(.+)", "a-name"), (r"\.", "."), ("/?", "")):
        p = p.replace(rx, v)
    return p


# Bodies the window builds where this reading of its code can't follow them, and what they hold.
WINDOW_BODIES_BY_HAND = {
    ("main.js", "v"): "setView(v): every caller passes {page}",
    ("creator.js", "C.body(c)"): "the sequence draft (asDraft: the sequence as read, the app's own fields taken off)",
    ("creator.js", "Object.assign(C.body(c), { ifExists: how })"): "the sequence draft, and ifExists",
    ("selftest.js", "body"): "outside(body): {measurement, show} as a script would send",
    ("selftest.js", "patch"): "settings(patch): a shard's setup, settings groups as PATCH /settings takes them",
    ("main.js", "p"): "partsNow(): a copy of the state's parts, {loads, dividers}",
    ("main.js", "req"): "the characterisation's sheet: {steps, baseline?, check384?, wiring?} (QA.charBody), its own hookup as confirm, by?",
}


def test_every_body_the_window_sends_is_one_its_route_takes():
    from app.server import BODY
    seen, by_hand, wrong = 0, set(), []
    for f in sorted((ROOT / "app" / "ui" / "js").glob("*.js")):
        src = f.read_text()
        for m in re.finditer(r"QA\.(post|put|patch|del|api)\(", src):
            args, _ = _js_args(src, m.end() - 1)
            if m.group(1) == "api":
                method, args = args[0].strip("'"), args[1:]
            else:
                method = {"post": "POST", "put": "PUT", "patch": "PATCH", "del": "DELETE"}[m.group(1)]
            if not args or "/api/v1" not in args[0]:
                continue
            pieces = [p.strip() for p in re.split(r"\s\+\s", args[0])]
            literal = [p[1:-1] if p[:1] in "'`" and p[-1:] == p[:1] else None for p in pieces]
            import itertools
            paths = []
            for combo in itertools.product(SAMPLES, repeat=literal.count(None)):
                it = iter(combo)
                paths.append("".join(x if x is not None else next(it) for x in literal))
            routes = {n for mm, pat, n, _ in ROUTES for p in paths if mm == method and re.fullmatch(pat, p)}
            shape = "".join(re.escape(x) if x is not None else "[^/]+" for x in literal)      # '/settings/' + which: any of those
            routes |= {n for mm, pat, n, _ in ROUTES if mm == method and re.fullmatch(shape, _route_sample(pat))}
            assert routes, (f.name, args[0])
            body = args[1] if len(args) > 1 else ""
            line = src[:m.start()].count("\n") + 1
            if not body or body == "{}":
                keys = set()
            elif body.startswith("{") or body.startswith("Object.assign({}") or re.fullmatch(r"[^{}]*\?\s*\{.*\}\s*:\s*\{.*\}", body, re.S):
                keys = {k for obj in _js_top_objects(body if not body.startswith("Object.assign(") else body[len("Object.assign("):-1]) for k in _js_keys(obj)}
            elif re.fullmatch(r"[A-Za-z_]\w*", body):
                before = src[:m.start()]
                decl = list(re.finditer(r"(?:const|let)\s+[^;]*?\b" + body + r"\s*=\s*\{", before))
                if not decl or before.count("\n", decl[-1].start()) > 40:
                    by_hand.add((f.name, body))
                    continue
                d = decl[-1]
                inner = _js_top_objects(before[d.end() - 1:])[0]
                keys = set(_js_keys(inner)) | set(re.findall(r"\b" + body + r"\.([A-Za-z_]\w*)\s*=[^=]", before[d.start():]))
            else:
                by_hand.add((f.name, body))
                continue
            for r in routes:
                extra = keys - set(BODY.get(r, ()))
                if extra:
                    wrong.append(f"{f.name}:{line} sends {sorted(extra)} to {method} {r}")
            seen += 1
    assert wrong == []
    assert by_hand == set(WINDOW_BODIES_BY_HAND), by_hand ^ set(WINDOW_BODIES_BY_HAND)
    assert seen > 100
