"""The text under every control of the window, read against the window's rules, in a rendering browser (tests/browser.py)
at 1440 and 1280 px. The three kinds of text under a control are kept apart:

- the explanation, fixed, at most 60 characters, shown while Show descriptions is on;
- a fact, worked out for the present values: always shown, whole;
- a warning or a refusal: always shown, whole, with a sign before it as well as its colour.

Each page's settings are drawn by the window's own code over the settings that each choice, and a set of values of each
field, gives (tests/rules_walk.js), for a device with a load, a loopback, the impedance jig and a DAC of each route and
format, and read as they are laid out: with Show descriptions on and off. Then every (i): its popover opens, holds the
name and an explanation, stays in the window and off its control, and gives the keyboard back."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser

ROOT = Path(__file__).resolve().parents[1]
TERMS = json.loads((ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
WALK = (ROOT / "tests" / "rules_walk.js").read_text(encoding="utf-8")
READY = "!!(window.QA && QA.S && QA.S.server && QA.S.server.project && QA.S.schema && QA.S.help && Object.keys(QA.S.help.topics).length && Object.keys(QA.terms.hint).length)"

# the settings whose field stands inside another setting's row, under that row's label and (i)
EXEMPT = {
    "tvf.count": "the number of tones, inside the Sweep points row, whose (i) serves both",
    "tvl.list": "the list of levels, inside the Sweep levels row, whose (i) serves both",
}
DEVICE = {"session": {"dut": "device", "device": "Power amplifier", "load": 8, "loadWatts": 50}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Balanced"}}
CONTEXTS = [
    ("a device into 8 ohms", DEVICE),
    ("no load, an attenuator and a gain before the inputs", {"session": {"dut": "device", "load": 0, "loadWatts": 0}, "path": {"mode": "Unbalanced", "pad": 20, "extL": -20, "extR": -20}}),
    ("a raised limit, levels in dBrG", {"session": {"dut": "device", "load": 8, "ceiling": 12}, "path": {"mode": "Mixed", "genUnit": "dBrG", "genRef": -10}}),
    ("a loopback", {"session": {"dut": "none"}, "dac": {"source": "Analyzer outputs"}}),
]
JIG = ("the jig", {"session": {"dut": "jig", "device": "Woofer", "rs": 100}, "path": {"mode": "Unbalanced"}, "dac": {"source": "Analyzer outputs"}})
DACS = [
    ("a DAC, files played by this computer", {"session": {"dut": "none"}, "dac": {"source": "Test files", "player": "This computer", "format": "PCM"}}),
    ("a DAC, an audio device, DSD", {"session": {"dut": "none"}, "dac": {"source": "Audio device", "format": "DSD"}}),
]
ANALOGUE = ("thd", "fr", "noise", "tvf", "tvl", "xtalk", "zout", "cmrr", "wave", "imd", "maxout", "trend", "pop", "gen", "wf")
CAPABLE = ("thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend")
DAC_ONLY = ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse")
# states two changes deep, where a row stands only behind another choice
DEEP = {
    "imd": [(f"IMD type {s}", {**DEVICE, "imd": {"std": s, "mode": m}}) for s in ("Custom", "CCIF", "Multitone", "Three-tone") for m in ("Single", "Sweep", "Frequency")]
    + [("a number of tones", {**DEVICE, "imd": {"std": "Multitone", "mtSpacing": "Number of tones", "mtCount": 300}})],
    "tvf": [("an external source", {**DEVICE, "tvf": {"source": "Outside source", "fit": "Window"}}), ("a list", {**DEVICE, "tvf": {"pts": "Custom"}}),
            ("volts at the output", {**DEVICE, "tvf": {"drive": "Output volts"}})],
    "tvl": [("watts at the output", {**DEVICE, "tvl": {"drive": "Output watts"}}), ("a list", {**DEVICE, "tvl": {"plan": "Custom"}})],
    "thd": [("the spectrogram", {**DEVICE, "thd": {"view": "Spectrogram", "avg": 16}}), ("listening", {**DEVICE, "thd": {"wave": "Off: listen only"}}),
            ("the bands in dBr", {**DEVICE, "thd": {"view": "Bands", "units": "dBr", "dbrRef": "Typed", "fund": "Typed", "trig": "Rising"}})],
    "fr": [("noise", {**DEVICE, "fr": {"method": "Noise"}}), ("stepped", {**DEVICE, "fr": {"method": "Stepped"}}), ("the spectrogram", {**DEVICE, "fr": {"view": "Spectrogram"}}), ("the loop gain", {**DEVICE, "fr": {"loop": "On"}})],
    "noise": [("averages", {**DEVICE, "noise": {"avg": 16, "detector": "Quasi-peak", "input": "Terminated"}})],
    "wave": [("a triangle set at the output", {**DEVICE, "wave": {"shape": "Triangle", "drive": "Output volts"}}), ("a square set at the output", {**DEVICE, "wave": {"drive": "Output volts"}})],
    "gen": [(w, {**DEVICE, "gen": {"signal": w}}) for w in ("Two tones", "Burst", "AM", "FM", "File", "White noise")] + [("a burst longer than its default period", {**DEVICE, "gen": {"signal": "Burst", "on": 2000, "period": 3000, "down": 20}}), ("typed", {**DEVICE, "gen": {"fund": "Typed", "view": "Spectrogram", "trig": "Rising"}})],
    "trend": [("by hand", {**DEVICE, "trend": {"by": "By hand"}})],
    "wf": [("the generator", {**DEVICE, "wf": {"source": "The analyzer", "depth": 0.1}})],
    "zout": [("the device's input", {**DEVICE, "zout": {"side": "Input"}})],
    "dac": [("DSD files", {"session": {"dut": "none"}, "dac": {"source": "Test files", "player": "I play them", "format": "DSD"}})],
    "lowlevel": [("one offset", {"session": {"dut": "none"}, "dac": {"source": "Test files"}, "lowlevel": {"what": "Tone on an offset", "offsetPlan": "One offset"}})],
}


@pytest.fixture(scope="module", params=[1440, 1280])
def walked(request, tmp_path_factory):
    """{page: what the walk of its settings found} at one width, over the analogue project of the layout test."""
    W = request.param
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp(f"rules{W}"), "an")
    got = {}
    try:
        with Browser(tmp_path_factory.mktemp(f"browser{W}")) as b:
            plan = [(p, CONTEXTS + (DACS if p in CAPABLE else []) + DEEP.get(p, [])) for p in ANALOGUE] + [(p, DACS + DEEP.get(p, [])) for p in DAC_ONLY]
            plan += [("imp", [JIG, CONTEXTS[0]]), ("session", CONTEXTS + [JIG]), ("signal", CONTEXTS + [JIG] + DACS[:1]), ("analyzer", CONTEXTS[:1])]
            for p, ctx in plan:
                got[p] = b.run(srv.url + "/", W, 900, READY, [
                    {"eval": f"(async function () {{ await QA.put('/api/v1/view', {{ page: '{p}' }}); for (var i = 0; i < 80 && QA.page() !== '{p}'; i++) await new Promise(function (r) {{ setTimeout(r, 50); }}); QA.renderNow(); return QA.page(); }})()"},
                    {"eval": WALK}, {"eval": f"RULES.page('{p}', {json.dumps(ctx)}, {json.dumps(EXEMPT)})"}], timeout=600)[-1]
            # the sequence editor's cards are the same cards, over a step's settings
            for p in ANALOGUE + DAC_ONLY:
                got["the editor, " + p] = b.run(srv.url + "/", W, 900, READY, [
                    {"eval": WALK}, {"eval": "(async function () { await QA.creator.open({}); for (var i = 0; i < 80 && !document.querySelector('.cr-panels'); i++) { QA.render(); await new Promise(function (r) { setTimeout(r, 50); }); } return !!document.querySelector('.cr-panels'); })()"},
                    {"eval": f"RULES.page('{p}', {json.dumps(CONTEXTS[:1] + (DACS if p in CAPABLE else []))}, {json.dumps(EXEMPT)}, document.querySelector('.cr-panels'))"}], timeout=600)[-1]
    finally:
        ctl.shutdown()
        srv.stop()
    return W, got


def test_every_line_under_a_control_is_of_one_kind_whole_and_shown_as_its_kind_is(walked):
    W, got = walked
    bad = [f"{W}: {x}" for g in got.values() for x in g["bad"]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:80])
    seen = {k: sum(g["seen"].get(k, 0) for g in got.values()) for k in ("expl", "fact", "warn", "bad")}
    assert all(n > 50 for n in seen.values()), seen                       # (the walk met each kind, many times)
    assert sum(g["states"] for g in got.values()) > 600, {p: g["states"] for p, g in got.items()}


def test_the_walk_meets_every_setting_the_pages_show(walked):
    """Each setting that a page's code draws by name (panels.js) is met in some state of the walk: a row that no state
    draws would be judged by nothing."""
    W, got = walked
    met = {k for g in got.values() for key in g["rows"] for k in key.split("+")}
    js = (ROOT / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    named = {f"{g}.{k}" for g, k in re.findall(r"R\.(?:pick|inp|area)\('([a-zA-Z]+)', '([a-zA-Z0-9]+)'", js)}
    assert len(named) > 230 and not sorted(named - met), sorted(named - met)
    # (a step that runs with a DAC has the DAC page's rows in cards of its own)
    assert {"dac.level", "dac.capture", "dac.notchQ", "dac.gateMarginDb"} <= set(got["the editor, thd"]["rows"]), sorted(got["the editor, thd"]["rows"])


def test_the_list_holds_an_explanation_of_every_setting_and_none_over_60_characters():
    sys.path.insert(0, str(ROOT))
    from app import settings as ST
    from app import terms as TM
    long_ = {k: v for e in TERMS["terms"] if e["kind"] == "setting" for k, v in {e["name"]: e.get("hint") or "", **(e.get("hintsByKey") or {})}.items() if len(v) > 60}
    assert not long_, long_
    # (dac.shows: the one field of an earlier version, shown under the three that took its place, with Clear beside it)
    none = [f"{g}.{k}" for g in ST.SCHEMA for k in ST.SCHEMA[g] if g != "limits" and not TM.hint(g, k) and f"{g}.{k}" != "dac.shows"]
    assert not none, none
    # a line for a choice is a line of a choice the setting has, and a paragraph of a topic's own one of a setting it serves
    for c in TERMS["choiceLines"]:
        for gk in c["of"]:
            g, k = gk.split(",")[0].split(".")             # ("path.mode, inputs only": the setting's lines where only the inputs are used)
            have = {str(x) for x in ST.SCHEMA[g][k].choices} | {"*"}
            assert set(c["lines"]) <= have, (gk, set(c["lines"]) - have)
            assert "*" not in c["lines"] or c.get("rest"), gk
    for t, v in HELP.items():
        for gk in v.get("settings") or {}:
            g, k = gk.split(".")
            assert k in ST.SCHEMA[g], (t, gk)


SETTLE = {"eval": "(async function () { QA.render(); QA.renderNow(); if (window.__settle) await window.__settle(0, 300); return true; })()"}


def go(page):
    return {"eval": f"(async function () {{ QA.closePop(false); QA.S.ui.folded = {{}}; await QA.put('/api/v1/view', {{ page: '{page}' }}); for (var i = 0; i < 80 && QA.page() !== '{page}'; i++) await new Promise(function (r) {{ setTimeout(r, 50); }}); QA.render(); QA.renderNow(); await new Promise(function (r) {{ setTimeout(r, 500); }}); return QA.page(); }})()"}


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("rules"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, srv, ctl
    ctl.shutdown()
    srv.stop()


@pytest.mark.parametrize("W", (1440, 1280))
def test_every_i_of_a_page_opens_beside_its_control_and_gives_the_keyboard_back(served, W):
    b, srv, ctl = served
    pages = ANALOGUE + ("imp",) + DAC_ONLY + ("session", "signal", "analyzer")
    out = b.run(srv.url + "/", W, 900, READY, [{"eval": WALK}] + [x for p in pages for x in (go(p), {"eval": "RULES.infos('#main')"})], timeout=600)
    got = dict(zip(pages, out[2::2]))
    bad = [f"{p}: {x}" for p in pages for x in got[p]["bad"]]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:60])
    assert all(got[p]["n"] >= 8 for p in pages), {p: got[p]["n"] for p in pages}


ENTER = {"key": "Enter", "code": "Enter", "vk": 13, "text": "\r"}
SPACE = {"key": " ", "code": "Space", "vk": 32, "text": " "}
ESC = {"key": "Escape", "code": "Escape", "vk": 27}
TAB = {"tab": 1}
STATE = """(function () { var p = document.getElementById('infoPop'), a = document.activeElement;
  return { open: !p.classList.contains('hidden'), name: ((p.querySelector('.pop-name') || {}).textContent || ''), text: p.textContent, inPop: p.contains(a), at: a && a.dataset ? a.dataset.for || a.dataset.topic || a.dataset.act || a.tagName : null,
           n: document.querySelectorAll('.info[aria-expanded="true"]').length, guide: !document.getElementById('guide').classList.contains('hidden'), topic: QA.S.ui.topic }; })()"""


def focus(sel):
    return {"eval": f"(function () {{ var e = document.querySelector({json.dumps(sel)}); e.scrollIntoView({{ block: 'nearest' }}); e.focus(); return document.activeElement === e; }})()"}


def test_the_popover_by_the_keyboard(served):
    """Enter and Space open it, the keyboard goes into it; Esc and a second press close it and the keyboard is back on the
    (i); Tab goes to More, which opens the topic in the Guide; one is open at a time."""
    b, srv, ctl = served
    band, win = '#panels .info[data-for="thd.band"]', '#panels .info[data-for="thd.win"]'
    out = b.run(srv.url + "/", 1440, 900, READY, [
        go("thd"), focus(band), ENTER, SETTLE, {"eval": STATE}, ESC, {"eval": STATE},
        focus(band), SPACE, {"eval": STATE}, focus(win), ENTER, {"eval": STATE}, focus(win), ENTER, {"eval": STATE},
        focus(band), ENTER, TAB, {"eval": STATE}, TAB, {"eval": STATE},
        focus(band), ENTER, TAB, ENTER, SETTLE, {"eval": STATE}, {"eval": "document.querySelector('#guide .topic .tt').textContent"}, ESC, SETTLE, {"eval": STATE}], timeout=300)
    st = [x for x in out if isinstance(x, dict)]
    first, esc, space, second, again, more, past, guide, back = st
    assert first["open"] and first["inPop"] and first["n"] == 1 and first["name"] == "Measurement bandwidth", first
    assert "The frequency range for noise and distortion." in first["text"] and "An older THD+N bandwidth." in first["text"], first["text"]
    assert not esc["open"] and esc["at"] == "thd.band" and esc["n"] == 0, esc
    assert space["open"] and space["inPop"], space
    assert second["open"] and second["n"] == 1 and second["name"] == "Window", second
    assert not again["open"] and again["at"] == "thd.win", again
    assert more["open"] and more["at"] == "pop-more", more
    assert not past["open"] and past["at"] and not past["inPop"], past
    assert not guide["open"] and guide["guide"] and guide["topic"] == "band", guide
    assert "Measurement bandwidth" in out
    assert back["topic"] is None and back["at"] == "thd.band", back


def test_the_popover_by_the_pointer(served):
    """Held over an (i) for 300 ms it opens, and closes once the pointer has left the (i) and the popover; clicked, it
    stays until a click elsewhere."""
    b, srv, ctl = served
    ev = lambda type_, sel, rel="document.body": f"(function () {{ var e = document.querySelector({json.dumps(sel)}); e.scrollIntoView({{ block: 'nearest' }}); e.dispatchEvent(new MouseEvent('{type_}', {{ bubbles: true, relatedTarget: {rel} }})); return true; }})()"  # noqa: E731
    band, pop = '#panels .info[data-for="thd.band"]', "#infoPop .pop-body"
    press = f"(function () {{ var e = document.querySelector({json.dumps(band)}); ['mousedown', 'mouseup', 'click'].forEach(function (t) {{ e.dispatchEvent(new MouseEvent(t, {{ bubbles: true }})); }}); return true; }})()"
    out = b.run(srv.url + "/", 1440, 900, READY, [
        go("thd"), {"eval": "document.activeElement.blur(); true"}, {"eval": ev("mouseover", band)}, {"wait": 120}, {"eval": STATE}, {"wait": 350}, {"eval": STATE},
        {"eval": ev("mouseout", band, "document.querySelector('#infoPop .pop-body')")}, {"eval": ev("mouseover", pop)}, {"wait": 400}, {"eval": STATE},
        {"eval": ev("mouseout", pop)}, {"wait": 400}, {"eval": STATE},
        {"eval": press}, {"wait": 50}, {"eval": ev("mouseout", band)}, {"wait": 400}, {"eval": STATE},
        {"eval": "document.querySelector('#titlebar').dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); true"}, {"eval": STATE}], timeout=300)
    early, held, within, left, clicked, outside = [x for x in out if isinstance(x, dict)]
    assert not early["open"] and held["open"] and not held["inPop"], (early, held)
    assert within["open"] and not left["open"], (within, left)
    assert clicked["open"] and not outside["open"], (clicked, outside)


def test_the_popover_in_a_dialog_holds_the_whole_topic_and_escape_closes_it_alone(served):
    b, srv, ctl = served
    out = b.run(srv.url + "/", 1440, 900, READY, [
        # (the report's dialog: the hookup sheet has no popover, tests/test_ui_rules_protection.py)
        go("thd"), {"eval": "document.querySelector('#titlebar [data-act=report-open]').click(); true"}, SETTLE, SETTLE, focus('#sheet .info[data-topic="report_builder"]'), ENTER, SETTLE, {"eval": STATE},
        TAB, ENTER, SETTLE, {"eval": STATE}, ENTER, {"eval": "[!!document.querySelector('#sheet [aria-modal=\"true\"]')]"}, ESC, SETTLE, {"eval": STATE},
        {"eval": "[!!document.querySelector('#sheet [aria-modal=\"true\"]')]"}, ESC, SETTLE], timeout=300)
    st = [x for x in out if isinstance(x, dict)]
    assert st[0]["open"] and st[0]["inPop"], st[0]
    assert st[1]["open"] and not st[1]["guide"] and len(st[1]["text"]) >= len(st[0]["text"]), st[1]
    assert not st[2]["open"] and st[2]["at"] == "report_builder", st[2]
    assert [x for x in out if isinstance(x, list)] == [[True], [True]], out        # (Enter in the box presses nothing of the dialog)


def test_show_descriptions_is_one_switch_kept_over_a_reload(served):
    """On at first; a switch by its role and state; pressed, the explanations go and the facts stay, on every page, after a
    reload too; the window's command does the same."""
    b, srv, ctl = served
    sw = ".col-head [role=switch]"
    read = f"(function () {{ var s = document.querySelector('{sw}'); return {{ label: s.textContent.trim(), on: s.getAttribute('aria-checked'), at: document.activeElement === s, why: document.querySelectorAll('#panels .hint.expl').length, say: document.querySelectorAll('#panels .card-say').length, facts: document.querySelectorAll('#panels .hint.fact').length, warn: document.querySelectorAll('#panels .hint.warn, #panels .hint.bad').length }}; }})()"
    out = b.run(srv.url + "/", 1440, 900, READY, [go("thd"), {"eval": read}, focus(sw), SPACE, SETTLE, {"eval": read}, go("signal"), {"eval": read},
                                                  {"eval": "QA.looks().descriptions"}], timeout=300)
    on, off, signal = [x for x in out if isinstance(x, dict)]
    assert on["label"] == "Show descriptions" and on["on"] == "true" and on["why"] > 25 and on["say"] >= 6, on
    assert off["on"] == "false" and off["at"] and off["why"] == off["say"] == 0 and (off["facts"], off["warn"]) == (on["facts"], on["warn"]), (on, off)
    assert signal["on"] == "false" and signal["why"] == 0 and out[-1] is False, signal
    again = b.run(srv.url + "/", 1440, 900, READY, [go("thd"), {"eval": read}, {"eval": "QA.command('descriptions', { on: true })"}, SETTLE, {"eval": read}])
    kept, back = [x for x in again if isinstance(x, dict)]
    assert kept["on"] == "false" and kept["why"] == 0, kept
    assert back["on"] == "true" and back["why"] == on["why"], back
