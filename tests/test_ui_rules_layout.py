"""The window's settings read against the rules for how a row is laid out (docs/ui-rules.md, rule 2), in a rendering
browser (tests/browser.py), over the states that tests/rules_walk.js draws (tests/test_ui_rules_text.py):

- two to four choices are segmented buttons, five or more a pulldown;
- in a card at least 350 px wide the label stands at the left of its control, the two columns aligned, every line under a
  control in the control's column; in a narrower card the label stands over the control;
- a number's field is at most 200 px wide, its unit in the box after the figure and heard with it;
- every figure of the window has digits of one width; no text of the window is a folder path; no label ends in "…";
- nothing is broken, cut, or drawn over another thing.

At 1440 and 1280 px, each page as it stands; and with every card given a width (WIDTHS), since the settings column's cards are
narrower than 350 px at both."""
from __future__ import annotations

import json
import math
import plistlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
JS = {f: (ROOT / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in ("panels.js", "creator.js", "main.js", "pages.js")}
LAYOUT = (ROOT / "tests" / "rules_layout.js").read_text(encoding="utf-8")

# the pulldowns whose number of choices does not tell their form, each with its reason
EXEMPT = {
    "part:loads": "the person's own saved loads: a list that grows, with Save and Remove beside it; choosing one fills in the fields above",
    "part:dividers": "the person's own saved dividers, likewise",
    "preset": "the person's own saved presets: choosing one copies its values into the step",
    "copyFrom": "the sequences and a file to start from: choosing one replaces the draft",
    "unit": "the unit of the number beside it, a part of that field",
    "the pulldown as the card shows it": "a picture of the pulldown on the sequence's card, not to be used here",
    "meas": "the step's measurement, in the step's header (the header is built later)",
    "addMeas": "the measurement of the step to add, beside its button",
}
# Not walked, as they are no settings: the tabs over a graph and the graph's own pulldown of views (navigation between
# views), the window's layout in the top bar (it shows the same page arranged in another way), the cells of the table of
# limits (each row's choices follow the reading in its first cell), and the level on a sequence's card (the sequence's own
# entries, picked for one run).
WIDTHS = (350, 400, 466, 560, 760)
# (the settings whose number of choices depends on another setting, and so their form)
CHANGES_FORM = {"thd.panes", "gen.panes", "trend.show", "zout.show", "imd.maxOrder"}


def contexts(p):
    if p == "imp":
        return [T.JIG, T.CONTEXTS[0]]
    if p == "analyzer":
        return T.CONTEXTS[:1]
    if p == "session":
        return T.CONTEXTS + [T.JIG]
    if p == "signal":
        return T.CONTEXTS + [T.JIG] + T.DACS[:1]
    return (T.DACS if p in T.DAC_ONLY else T.CONTEXTS + (T.DACS if p in T.CAPABLE else [])) + T.DEEP.get(p, [])


PAGES = T.ANALOGUE + T.DAC_ONLY + ("imp", "session", "signal", "analyzer")
OPEN = "(async function () { await QA.creator.open({}); for (var i = 0; i < 80 && !document.querySelector('.cr-panels'); i++) { QA.render(); await new Promise(function (r) { setTimeout(r, 50); }); } return !!document.querySelector('.cr-panels'); })()"
# a step with everything its box can hold, and a level with several entries, so that each of the editor's own fields is drawn
FULL = """(async function () {
  var c = QA.S.ui.creator, d = c.draft;
  d.levels = { level: { label: 'Level', side: 'output', default: 'a', custom: 'V', choices: [{ id: 'a', label: '1 V', volts: 1 }, { id: 'b', label: '2 V', volts: 2 }] } };
  d.steps.push(JSON.parse(JSON.stringify(d.steps[0])));
  Object.assign(d.steps[1], { ask: 'Short the inputs', note: 'Bias current', usesPrevious: true, askAfterPrevious: true });
  c.open = 1; c.rev += 1; QA.render(); QA.renderNow();
  await new Promise(function (r) { setTimeout(r, 400); });
  return document.querySelectorAll('#creator .cr-f').length; })()"""
READ = "(function () { var out = { bad: [], rows: {}, seen: {} }; LAYOUT.cards(document.getElementById('creator'), function (x) { if (out.bad.indexOf(x) < 0) out.bad.push(x); }, out, %s); var w = LAYOUT.whole(); out.whole = w; return out; })()" % json.dumps(EXEMPT)


def forced(width):
    return {"eval": "(function () { var s = document.getElementById('forced') || document.head.appendChild(document.createElement('style')); s.id = 'forced'; "
                    "s.textContent = '#panels .panel, .cr-panels .panel { width: %dpx !important; flex: none !important; max-width: none !important; max-height: none !important; }'; return true; })()" % width}


def show(p):
    return {"eval": f"(async function () {{ await QA.put('/api/v1/view', {{ page: '{p}' }}); for (var i = 0; i < 80 && QA.page() !== '{p}'; i++) await new Promise(function (r) {{ setTimeout(r, 50); }}); QA.renderNow(); return QA.page(); }})()"}


def walk(p, ctx, root="null", picks="true"):
    return {"eval": f"(function () {{ var o = RULES.page('{p}', {json.dumps(ctx)}, {json.dumps(EXEMPT)}, {root}, LAYOUT.judge, {picks}); return o; }})()"}


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("layout"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, srv, ctl
    ctl.shutdown()
    srv.stop()


@pytest.fixture(scope="module", params=[1440, 1280])
def walked(request, served):
    """{page: what the walk found} at one width: every state as the page shows it, then its contexts in cards of each of
    WIDTHS (at 1440); the sequence editor's cards the same."""
    b, srv, ctl = served
    W, got = request.param, {}
    for p in PAGES:
        steps = [show(p), {"eval": T.WALK}, {"eval": LAYOUT}, {"eval": "LAYOUT.whole()"}, walk(p, contexts(p))]
        out = b.run(srv.url + "/", W, 900, T.READY, steps, timeout=600)
        got[p], got[p]["whole"] = out[-1], out[-2]
        if W == 1440:
            out = b.run(srv.url + "/", W, 900, T.READY, [show(p), {"eval": T.WALK}, {"eval": LAYOUT}] + [x for w in WIDTHS for x in (forced(w), walk(p, contexts(p), picks="false"))], timeout=600)
            for w, o in zip(WIDTHS, out[4::2]):
                got[f"{p}, cards of {w}"] = o
    cr = "document.querySelector('.cr-panels')"
    for p in T.ANALOGUE + T.DAC_ONLY:
        ctx = T.CONTEXTS[:1] + (T.DACS if p in T.CAPABLE else [])
        got["the editor, " + p] = b.run(srv.url + "/", W, 900, T.READY, [{"eval": T.WALK}, {"eval": LAYOUT}, {"eval": OPEN}, walk(p, ctx, cr)], timeout=600)[-1]
    out = b.run(srv.url + "/", W, 900, T.READY, [{"eval": T.WALK}, {"eval": LAYOUT}, {"eval": OPEN}, {"eval": READ}, {"eval": FULL}, {"eval": READ}], timeout=600)
    got["the editor’s own fields"], got["the editor’s own fields, a full step"] = out[-3], out[-1]
    return W, got


@need_browser
def test_every_row_of_every_card_is_laid_out_by_the_rules(walked):
    W, got = walked
    bad = [f"{W}: {where}: {x}" for where, g in got.items() for x in g["bad"]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:80])
    # (the walk met both forms of a row, many times, and hundreds of number fields)
    left, top = (sum(g["cards"][k] for g in got.values()) for k in ("left", "top"))
    assert top > 2000 and left > (400 if W == 1440 else 20), (left, top)
    assert sum(g["fields"] for g in got.values()) > 2000
    if W == 1440:
        assert all(got[f"{p}, cards of {w}"]["cards"]["left"] > 0 for p in PAGES for w in WIDTHS), {k: g["cards"] for k, g in got.items()}


@need_browser
def test_a_choice_has_the_form_its_number_of_choices_gives_it(walked):
    """(the rule itself is held in every state by the walk) Every setting with choices that the pages draw is met; those
    whose number of choices depends on another setting are the ones named here."""
    W, got = walked
    forms: dict = {}
    for g in got.values():
        for key, by in g["forms"].items():
            forms.setdefault(key, {}).update(by)
    met = {k for key in forms for k in key.split("+")}
    named = {f"{g}.{k}" for g, k in re.findall(r"R\.pick\('([a-zA-Z]+)', '([a-zA-Z0-9]+)'", JS["panels.js"])}
    assert len(named) > 130 and not sorted(named - met), sorted(named - met)
    both = {k for k, by in forms.items() if len(set(by.values())) > 1 and k not in EXEMPT}
    assert both == CHANGES_FORM, both
    assert {"range", "weight"} <= {k.split(".")[1] for k, by in forms.items() if "." in k and set(by.values()) == {"pulldown"}}
    for key in ("side", "dut", "graded", "onFail", "usesPrevious", "askAfterPrevious"):              # (the editor's own)
        assert set(forms[key].values()) == {"segments"}, (key, forms[key])


@need_browser
def test_the_window_s_figures_paths_and_labels(walked):
    W, got = walked
    bad = [f"{W}: {where}: {x}" for where, g in got.items() if "whole" in g for x in g["whole"]["bad"]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:60])
    assert sum(g["whole"]["figures"] for g in got.values() if "whole" in g) > 1000


@need_browser
def test_a_folded_card_keeps_its_width_in_every_layout(served):
    """A card is a size container, which takes no width from what it holds: folded, it is as wide as it was open."""
    b, srv, ctl = served
    read = "(function () { var p = document.querySelector('#panels .panel[data-panel=\"band\"]'), r = p.getBoundingClientRect(); return { folded: p.classList.contains('folded'), w: Math.round(r.width) }; })()"
    for arr in "ABCD":
        out = b.run(srv.url + "/", 1440, 900, T.READY, [show("thd"), {"eval": f"QA.S.ui.folded = {{}}; QA.arrange('{arr}'); QA.renderNow(); true"}, {"wait": 300}, {"eval": read},
                                                        {"eval": "document.querySelector('#panels .panel[data-panel=\"band\"] .panel-fold').click(); QA.renderNow(); true"}, {"wait": 200}, {"eval": read}])
        was, now = [x for x in out if isinstance(x, dict)]
        assert not was["folded"] and now["folded"] and was["w"] == now["w"] > 250, (arr, was, now)


@need_browser
def test_a_press_on_a_choice_of_the_editor_s_own_writes_it(served):
    """The segmented buttons of the sequence editor's own fields write what their pulldowns did, by the pointer and by the
    arrow keys, and the words beside a choice do not press one."""
    b, srv, ctl = served
    press = lambda key, v: {"eval": f"document.querySelector('#creator .segs button[data-cs=\"{key}\"][data-v=\"{v}\"]').click(); QA.renderNow(); true"}  # noqa: E731
    state = {"eval": "(function () { var c = QA.S.ui.creator.draft, s = c.steps[0], on = document.querySelector('#creator .segs button[data-cs=\"graded\"].on'); return { limit: s.limit, onFail: s.onFail, dut: (c.session || {}).dut, on: on && on.dataset.v }; })()"}
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        {"eval": OPEN}, state, press("onFail", "stop"), state, press("graded", "no"), state,
        {"eval": "document.querySelector('#creator .segs button[data-creator=\"dut\"][data-v=\"none\"]').click(); QA.renderNow(); true"}, state,
        {"eval": "Array.prototype.find.call(document.querySelectorAll('#creator .cr-f > span'), function (x) { return x.textContent === 'Limit check'; }).click(); QA.renderNow(); true"}, state])
    first, fail, off, dut, words = [x for x in out if isinstance(x, dict)]
    assert first["on"] == "yes" and first["limit"] is not False
    assert fail["onFail"] == "stop" and off["limit"] is False and off["on"] == "no"
    assert dut["dut"] == "none" and words == dut


def test_the_style_sheet_has_a_rule_for_each_room_a_control_may_need():
    """panels.js names the rooms a control may need (QA.FITS); app.css has a rule for each: the label at the left from the card
    that holds it in 58 %, never one under 350 px (320 inside); segmented buttons on one line from the card that holds them."""
    fits = [int(x) for x in re.search(r"const FITS = \[([\d, ]+)\]", JS["panels.js"]).group(1).split(",")]
    left = {int(n): int(w) for w, n in re.findall(r'@container card \(min-width: (\d+)px\) \{ :is\(\.row, \.cr-f\)\[data-fit="(\d)"\] \{ display: grid;', CSS)}
    line = {int(n): int(w) for w, n in re.findall(r'@container card \(min-width: (\d+)px\) \{ \[data-fit="(\d)"\] > \.segs \{ grid-auto-flow: column;', CSS)}
    assert left == {i + 1: max(320, math.ceil(f / 0.58)) for i, f in enumerate(fits)}
    assert line == {i + 1: f for i, f in enumerate(fits)}
    assert "[data-fit] { grid-template-columns: 42% minmax(0, 1fr); }" in CSS and "--num-most: 200px" in CSS


def test_no_caller_chooses_a_control_s_form():
    """One builder draws every choice of a setting; the window's own code writes no pulldown or segmented buttons past it, but
    for the exceptions."""
    js = JS["panels.js"]
    assert not re.search(r"\bR\.(?:sel|seg)\(", js) and js.count("QA.PULLDOWN_FROM = 5;") == 1
    # (`held` rewrites the saved loads' pulldown, "/<select data-part=" to "`<select disabled …": no control of its own)
    drawn = [x for x in re.findall(r".<select [^>]{0,12}", js) if not x.startswith("/") and "`<select disabled" not in x]
    assert len(drawn) == 2, drawn                     # (QA.choice's, and the person's saved parts, EXEMPT)
    # (QA.choice, the unit of the room temperature, and `held` again, which names them twice)
    assert js.count('class="segs ') == 4 and js.count('class="segs held ') == 1 and 'class="segs temp-unit"' in js
    fields = set(re.findall(r"<select data-(?:cs|cl|cc|creator)=\"(\w+)\"", JS["creator.js"]))
    assert fields == {"unit", "copyFrom", "addMeas", "preset", "meas"} and fields <= set(EXEMPT)


def test_the_link_to_the_finder_names_what_it_shows_and_sends_nothing_new():
    """Where a path stood there is a name and the link; the link sends the place the app itself gave, on the route that shows
    only what lies in the projects folder, the open project or the sequence folder."""
    js = JS["panels.js"]
    for row in ("'Location', baseName(info.path)", "'Copy saved to', baseName(copyFolder)", "'Projects folder', baseName((QA.S.server.app || {}).dataDir)"):
        assert row in js, row
    assert js.count(">Reveal in Finder</button>") == 1 and "Show in Finder" not in js + JS["main.js"] + JS["pages.js"]


def test_the_stated_minimum_macos_is_13_where_a_person_and_the_system_read_it(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_app as M
    monkeypatch.setattr(M, "make_icns", lambda src, dest: dest.write_bytes(b""))
    monkeypatch.setattr(M.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["make_app.py", "--dest", str(tmp_path)])
    M.main()
    info = plistlib.loads((tmp_path / "Timbrescope.app" / "Contents" / "Info.plist").read_bytes())
    assert info["LSMinimumSystemVersion"] == "13.0"
    assert "macOS 13 or later" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_rules_are_written_down_and_listed_with_the_documents():
    doc = (ROOT / "docs" / "ui-rules.md").read_text(encoding="utf-8")
    assert "22 December 2026" in doc and "## Decided, not built yet" in doc
    assert "](docs/ui-rules.md)" in (ROOT / "README.md").read_text(encoding="utf-8")
    for name in re.findall(r"`(test_\w+\.py)`", doc):
        assert (ROOT / "tests" / name).is_file(), name
    for fn in re.findall(r"`(?:R|QA)\.(\w+)", doc):
        assert re.search(r"(?:^    " + fn + r"\(|QA\." + fn + r"\b)", JS["panels.js"], re.M), fn
