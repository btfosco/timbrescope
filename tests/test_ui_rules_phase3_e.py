"""The Project, Signal path, Analyzer and DAC: device and path pages (docs/ui-rules.md, rules 1, 3, 4 and 6), in a rendering
browser (tests/browser.py):

- their cards stand in two stacks, each card in the stack that its title names, a card on the whole signal path over both; on
  DAC: device and path only while the settings are under the results, and one stack in the settings column;
- no card of these pages holds a single read-only fact, but for Hookup checks, and none is empty;
- every setting that a card's Reset card puts back on DAC: device and path is marked while it is away from its default; its line names
  the default written out here, which Reset stores. The three other pages have no Reset card, and so no mark;
- a default that the app would refuse beside the band edge is named without a Reset;
- what is behind the (i) of a row is about that row, and names no file of the project's folder."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

# the cards of each page: {the stack: titles, in order}
CARDS = {
    "session": {"left": ["Project", "Save a copy", "Runs between projects", "Settings & sharing", "Other projects"], "right": ["Device under test", "Hookup checks"]},
    "signal": {"over": ["Wiring"], "left": ["Generator outputs", "Generator reference", "Device under test"], "right": ["Analyzer inputs", "Pin assignments"]},
    "analyzer": {"left": ["Analyzer characterisation", "Connection", "Front panel"],
                 "right": ["Analyzer sample rate", "384 kHz check", "Generator safety", "Analyzer settling", "Demo mode", "Diagnostics", "Scripts and the API", "Appearance"]},
    "dac": {"left": ["Signal source", "Format", "Acquisition"], "right": ["Analysis", "DUT specifications", "DUT display", "Test conditions", "Sequence formats", "Presets"]},
}
# (with no project open: what a project saves is left out)
BARE = {"left": CARDS["analyzer"]["left"], "right": ["384 kHz check", "Demo mode", "Diagnostics", "Scripts and the API", "Appearance"]}

JS = """const plain = (x) => JSON.parse(JSON.stringify(x)), until = async (f) => { for (let i = 0; i < 400; i++) { const x = f(); if (x) return x; await new Promise((r) => setTimeout(r, 25)); } throw new Error('never: ' + f); };
const $ = (s) => document.querySelector(s), $$ = (s) => Array.from(document.querySelectorAll(s)), clean = (t) => String(t || '').replace(/\\s+/g, ' ').trim(), text = (e) => (e ? clean(e.textContent) : null);
const draw = () => { if (document.activeElement) document.activeElement.blur(); QA.render(); QA.renderNow(); };
const go = async (p) => { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; draw(); };
const set = async (x) => { QA.takeSettings(await QA.patch('/api/v1/settings', x)); draw(); };
const rowOf = (gk) => { const e = $('#panels [data-set="' + gk + '"]'); return e && e.closest('.row, .row-in'); };
const own = (r) => { const l = r && r.querySelector('.own-line'); return l && text(l); };
const box = (e) => { const r = e.getBoundingClientRect(); return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), b: Math.round(r.bottom) }; };
const stacks = () => { const S = $('#panels .page-stacks'), card = (e) => Object.assign({ title: text(e.querySelector('b')) }, box(e)), kids = (e) => Array.from(e.children).filter((x) => x.matches('.panel, details')).map(card);
  const [left, right] = Array.from(S.querySelectorAll('.cr-stack')); return { over: kids(S), left: kids(left), right: kids(right), all: $$('#panels .panel').length, broken: [QA.errors, QA.unreadable()] }; };
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    out = {}
    for kind in ("an", "dc"):
        ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("phase3e-" + kind), kind)
        out[kind] = (ctl, srv, json.loads(json.dumps({g: ctl.settings[g] for g in ("session", "path", "dac")})))
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, out
    for ctl, srv, _ in out.values():
        ctl.shutdown()
        srv.stop()


@pytest.fixture
def on(served):
    b, out = served

    def drive(kind, js, w=1440, h=900):
        return b.run(out[kind][1].url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=600)[0]
    drive.ctl = {k: v[0] for k, v in out.items()}
    yield drive
    for ctl, _, start in out.values():
        if ctl.session is not None:
            ctl.patch_settings(start)


def titles(got):
    return {s: [c["title"] for c in got[s]] for s in ("over", "left", "right") if got[s]}


def side_by_side(got, least=350):
    left, right, over = got["left"], got["right"], got["over"]
    assert len({(c["x"], c["w"]) for c in left}) == len({(c["x"], c["w"]) for c in right}) == 1
    assert left[0]["w"] == right[0]["w"] >= least and left[0]["x"] + left[0]["w"] < right[0]["x"] and left[0]["y"] == right[0]["y"]
    for s in (over, left, right):
        assert all(a["b"] < b["y"] for a, b in zip(s, s[1:])), s
        # (no card waits for a taller one beside it)
        assert all(b["y"] - a["b"] == 12 for a, b in zip(s, s[1:])), s
    for c in over:
        assert c["x"] == left[0]["x"] and abs(c["x"] + c["w"] - right[0]["x"] - right[0]["w"]) <= 1 and c["b"] < left[0]["y"]
    assert got["broken"] == [[], []]


# -- the stacks ---------------------------------------------------------------------------------------------------------------
@need_browser
@pytest.mark.parametrize("width", (1440, 1280))
@pytest.mark.parametrize("kind, page", [(k, p) for k in ("an", "dc") for p in ("session", "signal", "analyzer")])
def test_the_cards_of_a_page_stand_in_two_stacks(on, kind, page, width):
    got = on(kind, "await go('%s'); return stacks();" % page, width)
    assert titles(got) == CARDS[page]
    side_by_side(got)
    assert got["all"] == sum(len(v) for v in CARDS[page].values())


@need_browser
def test_where_two_cards_do_not_fit_there_is_one_stack(on):
    got = on("an", "await go('signal'); return stacks();", 960)
    every = got["over"] + got["left"] + got["right"]
    assert titles(got) == CARDS["signal"] and len({(c["x"], c["w"]) for c in every}) == 1 and all(a["b"] < b["y"] for a, b in zip(every, every[1:]))


@need_browser
@pytest.mark.parametrize("arr", ("A", "B", "D"))
def test_the_settings_column_of_the_dac_page_is_one_stack_and_under_the_results_there_are_two(on, arr):
    see = "QA.S.ui.arr = '%s'; await go('dac'); return Object.assign(stacks(), { panels: box($('#panels')), results: box($('.work-main')), next: box($('#panels .next-run')) });" % arr
    wide = on("dc", see)
    every = wide["left"] + wide["right"]
    assert titles(wide) == CARDS["dac"] and {(c["x"], c["w"]) for c in every} == {(every[0]["x"], every[0]["w"])} and every[0]["w"] < 350
    assert all(b["y"] - a["b"] == 10 for a, b in zip(every, every[1:])) and wide["next"]["w"] == every[0]["w"] and wide["broken"] == [[], []]
    under = on("dc", see, 1150)
    assert titles(under) == CARDS["dac"] and under["panels"]["y"] >= under["results"]["b"]
    side_by_side(under)
    # (what the next run takes is over both stacks)
    assert under["next"]["x"] == under["left"][0]["x"] and abs(under["next"]["x"] + under["next"]["w"] - under["right"][0]["x"] - under["right"][0]["w"]) <= 1


@need_browser
def test_in_the_strip_over_the_results_the_dac_page_s_cards_follow_one_another(on):
    got = on("dc", "QA.S.ui.arr = 'C'; await go('dac'); return stacks();")
    every = got["left"] + got["right"]
    assert titles(got) == CARDS["dac"] and len({c["y"] for c in every}) == 1 and all(a["x"] + a["w"] < b["x"] for a, b in zip(every, every[1:]))


@need_browser
def test_a_folded_card_keeps_its_stack(on):
    got = on("an", "await go('signal'); const c = () => $('#panels .panel[data-panel=\"generator\"]'); c().querySelector('.panel-fold').click(); await until(() => c().classList.contains('folded') && c().querySelector('.panel-fold').getAttribute('aria-expanded') === 'false'); return stacks();")
    assert titles(got) == CARDS["signal"]
    side_by_side(got)


@need_browser
def test_the_analyzer_page_with_no_project_open_has_the_two_stacks_under_its_line(on):
    ctl = on.ctl["an"]
    path = ctl.state()["project"]["path"]
    try:
        got = on("an", "await QA.post('/api/v1/project/close', {}); await until(() => !QA.S.server.project); await go('analyzer'); await until(() => $('#panels .place-note')); return Object.assign(stacks(), { note: box($('#panels .place-note')) });")
    finally:
        ctl.open_project(str(path))
    assert titles(got) == BARE
    side_by_side(got)
    assert got["note"]["b"] < got["left"][0]["y"] and got["note"]["w"] >= 2 * got["left"][0]["w"]


# -- what a card holds --------------------------------------------------------------------------------------------------------
@need_browser
@pytest.mark.parametrize("dut", ("none", "device", "jig"))
def test_no_card_is_empty_or_holds_a_single_read_only_fact(on, dut):
    """Hookup checks is the one exception: a card of its own for one fact, by the owner's decision of 13 December 2026."""
    on.ctl["an"].patch_settings({"session": {"dut": dut}})
    lone = """const out = []; for (const p of ['session', 'signal', 'analyzer']) { await go(p); for (const c of $$('#panels .panel')) { const rows = c.querySelectorAll('.row').length, does = c.querySelectorAll('.row input, .row select, .row textarea, .row button:not(.info)').length;
      if (!text(c.querySelector('.card-say'))) out.push([p, text(c.querySelector('b')), 'no sentence']); if (c.dataset.panel !== 'characterise' && !does && rows < 2 && text(c.querySelector('b')) !== 'Hookup checks') out.push([p, text(c.querySelector('b')), rows]); } }
      await go('session'); const row = $$('#panels .row').find((r) => /^Hookup confirmation/.test(text(r))); return [out, text(row.closest('.panel').querySelector('b')), text(row.querySelector('.text'))];"""
    out, card, said = on("an", lone)
    assert out == [] and card == "Hookup checks" and said == "Not confirmed: asked for before anything plays"


# -- the mark -----------------------------------------------------------------------------------------------------------------
PCM, MANUAL, DSD, DIRECT = ({"source": "Test files"}, {"source": "Test files", "player": "I play them"}, {"source": "Test files", "player": "I play them", "format": "DSD"}, {"source": "Audio device"})
# setting: (the state it is drawn in, a value away from the default (None: another of its choices), the default as its line names it, as it is stored)
DEFAULTS = {
    "source": (PCM, "Audio device", "Generator", "Analyzer outputs"), "device": (DIRECT, None, "none chosen", ""), "player": (PCM, "I play them", "Automatic", "This computer"),
    "conversion": (MANUAL, None, "None", None), "format": (DSD, "DSD", "PCM", "PCM"), "rate": (PCM, 96000, "48 kHz", 48000), "bits": (PCM, 16, "24 bits", 24), "inputBits": (PCM, 20, "not entered", 0),
    "dsdRate": (DSD, None, "DSD64 · 2.8224 MHz", 2822400), "dsdFile": (DSD, "DSDIFF", "DSF", "DSF"), "dither": (PCM, "Off", "TPDF dither", "Triangular"), "zero": (PCM, "All-zero codes", "Both", "Both"),
    "profile": (DSD, "High level", "Low noise", "Quiet"), "modDither": (DSD, "Off", "Profile default", "As profiled"), "seed": (PCM, 2, "1", 1), "level": (PCM, -3, "−1 dBFS", -1),
    "threeTones": (PCM, None, "9, 10.05 and 20 kHz", None), "bandEdge": (PCM, 21000, "20000 Hz", 20000), "acquisitionS": (PCM, 2, "1.4 s", 1.4), "settleS": (PCM, 1, "2 s", 2),
    "checks": (PCM, "Rate, level and continuity", "All", "All"), "fullScaleV": (PCM, 2, "not entered", 0), "output": (PCM, "Balanced", "Unbalanced", "Unbalanced"),
    "control": (PCM, "At maximum", "No volume control", "No volume control"), "emphasis": (PCM, None, "Not entered", "Not stated"), "shownFilter": (PCM, "Slow", "not entered", ""), "shownMode": (PCM, "NOS", "not entered", ""),
    "shownFirmware": (PCM, "1.2", "not entered", ""), "shownRate": (PCM, "48 kHz", "not entered", ""), "shownFormat": (PCM, "PCM", "Not entered", "Not asked"), "volume": (PCM, "0 dB", "not entered", ""),
    "supply": (PCM, "USB", "not entered", ""), "mainsV": (PCM, 120, "not entered", 0), "computer": (PCM, "On battery", "Not entered", "Not stated"), "warmupMin": (PCM, 30, "not entered", 0),
    "temperatureC": (PCM, 22, "not entered", 0), "notchQ": (PCM, None, "3", 3), "gateExcessNs": (PCM, 50, "100 ns", 100), "gateMarginDb": (PCM, 5, "10 dB", 10), "formats": (PCM, "44.1k/16", "empty", ""),
}
# no mark can be seen on these: DoP is the only transport there is, 192 kHz the only capture rate until the analyzer has passed its
# 384 kHz check, and the one text of an earlier version has Clear beside it
UNMARKED = {"transport", "capture", "shows"}


@need_browser
def test_each_default_named_on_the_dac_page_is_what_reset_puts_in(on):
    base = {k: f.default for k, f in ST.SCHEMA["dac"].items() if f.kind != "view"}
    assert set(DEFAULTS) == set(base) - UNMARKED
    cases = {k: [dict(base, **state), v] for k, (state, v, _, _) in DEFAULTS.items()}
    got = on("dc", """const F = QA.S.schema.groups.dac, out = {}; await go('dac'); for (const [k, [state, want]] of Object.entries(%s)) { await set({ dac: state }); let v = want;
      if (v === null) { const e = $$('#panels [data-set="dac.' + k + '"]'), o = e[0].tagName === 'SELECT' ? Array.from(e[0].options).filter((x) => !x.disabled).map((x) => x.value) : e.map((x) => x.dataset.v); v = (F[k].choices ? F[k].choices.filter((c) => o.indexOf(String(c)) >= 0) : o).find((c) => String(c) !== String(F[k].default)); }
      const plainRow = rowOf('dac.' + k), before = k === 'format' ? null : plainRow.classList.contains('away'); await set({ dac: { [k]: v } }); const r = rowOf('dac.' + k); out[k] = [before, r.classList.contains('away'), own(r)];
      r.querySelector('.own-line [data-act="setting-reset"]').click(); await until(() => JSON.stringify(QA.settings().dac[k]) !== JSON.stringify(v)); await QA.settled(); draw(); const q = rowOf('dac.' + k); out[k].push(QA.S.server.settings.dac[k], q ? q.classList.contains('away') : false); } return out;""" % json.dumps(cases))
    for k, (state, _, words, stored) in DEFAULTS.items():
        stored = base[k] if stored is None else stored
        assert stored == base[k]
        assert got[k][1:] == [True, f"Default {words} · Reset", stored, False] and got[k][0] == (None if k == "format" else k in state and state[k] != base[k]), (k, got[k])


@need_browser
def test_the_box_for_a_temperature_in_fahrenheit_never_shows_the_stored_figure(on):
    """22.2 °C is stored: marked, the °F box stays empty, or holds what is being typed."""
    on.ctl["dc"].patch_settings({"dac": dict(PCM, temperatureC=22.2)})
    got = on("dc", """await go('dac'); const see = () => [rowOf('dac.temperatureC').querySelector('input').value, own(rowOf('dac.temperatureC'))], out = [see()];
      $('#panels [data-act="temp-unit"][data-u="F"]').click(); await until(() => QA.tempUnit() === 'F'); draw(); out.push(see()); QA.S.ui.tempPending = { raw: '72', rev: QA.revOf('dac.temperatureC') }; draw(); out.push(see()); return out;""")
    assert got == [[v, "Default not entered · Reset"] for v in ("22.2", "", "72")]


# (the state, the setting, the line): 0.45 of the capture rate and, in PCM, half the stream's rate are the highest band edges the app takes
EDGE = [
    ({"rate": 96000, "bandEdge": 24000}, "rate", "Default 48 kHz · Reset"),
    ({"rate": 96000, "bandEdge": 24001}, "rate", "Default 48 kHz · Change Upper band-edge frequency (at most 24000 Hz) first"),
    ({"format": "DSD", "bandEdge": 24000}, "format", "Default PCM · Reset"),
    ({"format": "DSD", "bandEdge": 50000}, "format", "Default PCM · Change Upper band-edge frequency (at most 24000 Hz) first: PCM sample rate is 48 kHz"),
    ({"rate": 192000, "bandEdge": 80000}, "bandEdge", "Default 20000 Hz · Reset"),
]


@need_browser
@pytest.mark.parametrize("state, key, line", EDGE)
def test_a_default_under_the_band_edge_is_named_without_a_reset(on, state, key, line):
    ctl = on.ctl["dc"]
    base = {k: f.default for k, f in ST.SCHEMA["dac"].items() if f.kind != "view"}
    ctl.patch_settings({"dac": dict(base, **PCM, **state)})
    try:
        ST.validate_patch(ctl.settings, {"dac": {key: base[key]}})
        taken = True
    except ST.SettingsError:
        taken = False
    assert line.endswith(" · Reset") is taken
    said, keys = on("dc", "await go('dac'); const b = rowOf('dac.%s').closest('.panel').querySelector('.panel-defaults'); return [own(rowOf('dac.%s')), b.dataset.keys.split(',')];" % (key, key))
    assert said == line and (f"dac.{key}" in keys) is taken


@need_browser
def test_the_pages_without_a_reset_card_have_no_mark(on):
    on.ctl["an"].patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8, "loadTol": 5, "rated": 10}, "path": {"mode": "Balanced", "pad": 10, "extL": -20}})
    got = on("an", "const out = {}; for (const p of ['session', 'signal', 'analyzer']) { await go(p); out[p] = [$$('#panels .away, #panels .own-line').length, $$('#panels .panel-defaults').length]; } return out;")
    assert got == {p: [0, 0] for p in ("session", "signal", "analyzer")}


# -- what is behind the (i) --------------------------------------------------------------------------------------------------
@need_browser
def test_each_row_has_the_help_that_is_about_it(on):
    got = on("an", "const out = {}; for (const p of ['session', 'analyzer']) { await go(p); $$('#panels .row').forEach((r) => { const i = r.querySelector('.info'), l = r.querySelector('.row-label > span'); if (i && l) out[text(l)] = i.dataset.topic; }); } return out;")
    assert {k: got[k] for k in ("Created", "Location", "Projects folder", "Version", "Script and sequence runs", "Date format", "API address")} == {
        "Created": "project_created", "Location": "session_saved", "Projects folder": "projects_folder", "Version": "app_version", "Script and sequence runs": "follow_runs", "Date format": "date_format", "API address": "api"}
    said = {k: " ".join(T.HELP[k]["paras"]) for k in set(got.values()) | {"parts", "telemetry", "link"} if k in T.HELP}
    assert all(w in T.HELP["front"]["paras"][0] for w in ("Run:", "Atten:", "The Link light"))
    for k, t in said.items():
        assert not re.search(r"project\.json|runs/|reports/|docs/|/api/v1/parts|libusb|status register", t), (k, t)
    # (what the window says of the figures' source is still said, after what they mean)
    assert "QuantAsylum does not publish these readings" in T.HELP["telemetry"]["paras"][1]
