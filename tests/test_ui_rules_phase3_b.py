"""Noise & hum, IMD, Crosstalk sweep, CMRR and Output & input impedance in the arrangement of Level & distortion
(docs/ui-rules.md, rules 1 to 3 and 6), in a rendering browser (tests/browser.py):

- every setting that a card's Reset card puts back is marked while it is away from its default, in each state of the page; the
  default that its line names is what its control shows after Reset, which the app accepts, and the settings that only say how a
  result is shown have no mark;
- a choice of a few short names has them on one line, and what the names no longer say stands under the control;
- what is behind the (i) of each setting is about that setting, whole;
- no card of these pages repeats its head in a row, and none holds a single read-only fact."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

PAGES = ("noise", "imd", "xtalk", "cmrr", "zout")
# the states that between them draw every setting of the pages' cards
STATES = {
    "noise": [{}, {"avg": 4, "input": "Terminated", "detector": "Quasi-peak", "band": "Custom", "view": "Bands"}],
    "imd": [{}, {"std": "CCIF"}, {"std": "Custom", "mode": "Sweep"}, {"std": "Custom", "mode": "Sweep", "drive": "Output volts"}, {"std": "Custom", "mode": "Sweep", "drive": "Output watts"},
            {"std": "DIN", "mode": "Frequency", "drive": "Output volts"}, {"std": "DIN", "drive": "Output watts"}, {"std": "Multitone"}, {"std": "Multitone", "mtSpacing": "Number of tones", "mtCount": 40}, {"std": "Three-tone"}],
    "xtalk": [{}, {"method": "Sweep"}, {"drive": "Output volts"}, {"drive": "Output watts"}],
    "cmrr": [{}],
    "zout": [{}, {"side": "Input"}, {"drive": "Output volts"}, {"drive": "Output watts"}],
}
# settings that no card of the pages has a control for: a sequence or a script sets them, or they are chosen over the graph or on
# the page's Limits card
NO_ROW = {"noise.settleTime", "noise.outputs", "noise.grade", "noise.rtaBase", "zout.cin", "zout.dfForm", "cmrr.method", "noise.weightUser"}
DEVICE = {"session": {"dut": "device", "device": "Power amplifier", "load": 8, "loadWatts": 0}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Balanced", "genUnit": "dBV"}}
JS = """const until = async (f) => { for (let i = 0; i < 400; i++) { const x = f(); if (x) return x; await new Promise((r) => setTimeout(r, 25)); } throw new Error('never: ' + f); };
const $ = (s) => document.querySelector(s), $$ = (s) => Array.from(document.querySelectorAll(s)), clean = (t) => String(t || '').replace(/\\s+/g, ' ').trim(), text = (e) => (e ? clean(e.innerText) : null);
const draw = () => { if (document.activeElement) document.activeElement.blur(); QA.render(); QA.renderNow(); };
const go = async (p) => { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; draw(); };
const rowOf = (gk) => { const e = $('#panels [data-set="' + gk + '"]'); return e && e.closest('.row, .row-in'); };
const own = (r) => { const l = r && r.querySelector('.own-line'); return l && text(l); };
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("phase3b"), "an")
    ctl.patch_settings(DEVICE)
    start = {g: {k: v for k, v in ctl.settings[g].items()} for g in PAGES + ("dac", "session", "path")}
    for g in PAGES:
        start[g] = {k: f.default for k, f in ST.SCHEMA[g].items()}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def drive(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=600)[0]
        yield ctl, drive, start
    ctl.shutdown()
    srv.stop()


@pytest.fixture
def an(served):
    ctl, drive, start = served
    ctl.patch_settings(start)
    yield ctl, drive
    ctl.patch_settings(start)


# Every setting drawn, moved off its default (the values tried in turn until the app takes one), read, and reset by its own link.
EACH = """const P = %s, out = {}, F = QA.S.schema.groups[P]; await go(P); await until(() => $('#panels [data-set^="' + P + '."]'));
const keys = Array.from(new Set($$('#panels [data-set^="' + P + '."]').map((e) => e.dataset.set.split('.')[1])));
for (const k of keys) { const gk = P + '.' + k, f = F[k], o = out[k] = { kind: f.kind };
  const now = QA.settings()[P][k], els = $$('#panels [data-set="' + gk + '"]'), offered = els[0].tagName === 'INPUT' ? null : els[0].tagName === 'SELECT' ? Array.from(els[0].options).filter((x) => !x.disabled).map((x) => x.value) : els.map((e) => e.dataset.v);
  const tries = (offered ? f.choices ? f.choices.filter((c) => offered.indexOf(String(c)) >= 0) : [!f.default] : f.type === 'number' ? [f.default + 1, f.default - 1, f.default * 2, f.default / 2] : []).filter((v) => String(v) !== String(f.default));
  // (a state may stand off the default by itself: it is read as it is)
  if (JSON.stringify(now) === JSON.stringify(f.default)) { let done = false; for (const v of tries) { try { QA.takeSettings(await QA.patch('/api/v1/settings', { [P]: { [k]: v } })); done = true; break; } catch (e) { o.refused = e.message; } } if (!done) { o.stuck = tries; continue; } }
  draw(); const r = rowOf(gk); if (!r) { o.gone = true; } else { o.away = r.classList.contains('away'); o.line = own(r); }
  if (o.line) { const b = r.querySelector('.own-line [data-act="setting-reset"]'); b.click(); await until(() => JSON.stringify(QA.settings()[P][k]) === JSON.stringify(f.default)); draw(); const q = rowOf(gk);
    if (q) { const c = q.querySelector('[data-set="' + gk + '"]'), u = q.querySelector('.field > span'); o.after = c.tagName === 'INPUT' ? c.value + (u ? ' ' + text(u) : '') : c.tagName === 'SELECT' ? clean(c.options[c.selectedIndex].textContent) : text(q.querySelector('.segs button.on')); o.still = q.classList.contains('away'); } }
  QA.takeSettings(await QA.patch('/api/v1/settings', { [P]: { [k]: now } })); draw(); }
return out;"""


@need_browser
@pytest.mark.parametrize("page", PAGES)
def test_each_default_named_is_what_reset_puts_in(an, page):
    ctl, drive = an
    met, marked = set(), set()
    base = {k: f.default for k, f in ST.SCHEMA[page].items()}
    for state in STATES[page]:
        ctl.patch_settings({page: {**base, **state}})
        got = drive(EACH % json.dumps(page))
        for k, o in got.items():
            met.add(k)
            where = (page, state, k, o)
            assert "stuck" not in o, where
            if o["kind"] == "view":
                assert not o.get("away") and not o.get("line"), where
                continue
            if o.get("gone"):
                continue
            marked.add(k)
            assert o["away"] and o["line"].startswith("Default ") and o["line"].endswith(" · Reset"), where
            named = o["line"][len("Default "):-len(" · Reset")].replace(" points", "")
            shown = o["after"].replace(" (recommended)", "").replace(" :1", ":1")
            # (a bare figure among the choices is named with its unit, which stands in the label: "0 dBV"; a long choice is named without what stands
            # after its name: "32k" of "32k · 683 ms · 1.5 Hz bins")
            assert named in (shown, f"{shown} {ST.SCHEMA[page][k].unit}") or shown.startswith((named + " · ", named + ": ")), where
            assert not o.get("still"), where
    want = {k for k, f in ST.SCHEMA[page].items() if f.kind != "view"} - {x.split(".")[1] for x in NO_ROW if x.startswith(page + ".")}
    assert want <= marked, (want - marked, want - met)


@need_browser
def test_a_row_changed_since_the_run_and_away_from_its_default_has_both_lines(an):
    ctl, drive = an
    got = drive("""await go('noise'); const h = await QA.get('/api/v1/hookup'); await QA.post('/api/v1/hookup/confirm', { checks: h.checks.map(() => true), key: h.key, by: 'test' });
      QA.takeSettings(await QA.patch('/api/v1/settings', { noise: { avg: 2, weight: 'A' } })); const j = await QA.post('/api/v1/run', { measurement: 'noise' }), id = (j.job || j).id;
      await until(() => QA.S.server.job && QA.S.server.job.id === id && !QA.jobActive(QA.S.server.job) && QA.resultsOn('noise')); QA.takeSettings(await QA.patch('/api/v1/settings', { noise: { avg: 4 } })); await until(() => { draw(); return $('#panels .row.chg'); });
      const of = (k) => { const r = rowOf('noise.' + k); return [r.className.split(' ').filter((c) => /^(chg|run|applied|away)$/.test(c)).sort().join(' '), text(r.querySelector('.was')), own(r)]; }; return { avg: of('avg'), weight: of('weight'), fft: of('fft') };""")
    assert got["avg"] == ["away chg run", "This run 2 → next run 4 Undo", "Default None · Reset"]
    assert got["weight"] == ["away", None, "Default None · Reset"] and got["fft"] == ["", None, None], got


@need_browser
def test_the_choices_of_imd_are_short_and_what_they_mean_stands_under_them(an):
    ctl, drive = an
    read = """const of = (k) => { const r = rowOf('imd.' + k), b = Array.from(r.querySelectorAll('.segs button, select option:not(:disabled)')); return { names: b.map((x) => clean(x.textContent)), lines: r.querySelector('.segs') ? new Set(b.map((x) => Math.round(x.getBoundingClientRect().top))).size : 0, tall: r.querySelector('.segs') ? Math.max(...b.map((x) => x.getBoundingClientRect().height)) : 0, fact: Array.from(r.querySelectorAll('.hint.fact:not(.own-line)')).map(text) }; };
      const at = async (o) => { QA.takeSettings(await QA.patch('/api/v1/settings', { imd: o })); draw(); }; await go('imd'); const out = {};
      out.fft = of('fft'); out.order = of('maxOrder'); await at({ maxOrder: 'RP 120 (to 400 Hz)' }); out.rp = of('maxOrder').fact; await at({ maxOrder: 5 }); out.fifth = of('maxOrder').fact;
      await at({ std: 'CCIF', maxOrder: 'Standard' }); out.ref = of('ccifRef'); await at({ ccifRef: 'One tone' }); out.one = of('ccifRef').fact; await at({ std: 'NPR' }); out.npr = of('fft').fact;
      await at({ std: 'Three-tone', ccifRef: 'Both, RMS' }); out.three = of('ccifRef'); await at({ ccifRef: 'One tone' }); out.loudest = of('ccifRef').fact; await at({ mode: 'Sweep' }); out.mode = of('mode').fact; out.step = of('step').fact; return out;"""
    for w in (1440, 1280):
        got = drive(read, w)
        assert got["fft"]["names"] == ["32k", "64k", "128k", "256k"] and got["fft"]["lines"] == 1 and got["fft"]["tall"] < 32, got["fft"]
        assert got["fft"]["fact"] == ["1.37 s · 0.732 Hz bins · Blackman-Harris window"] and got["npr"] == ["1.37 s · 0.732 Hz bins · Rectangular window"]
        assert got["order"]["names"][:2] == ["Standard: 13th", "SMPTE RP 120: 7th"] and got["order"]["fact"] == ["Sidebands to ±750 Hz, as Audio Precision reads them"]
        assert got["rp"] == ["Sidebands to ±400 Hz, as RP 120 specifies"] and got["fifth"] == []
        assert got["ref"]["names"] == ["Both tones, RMS", "Both tones, summed", "One tone"] and got["ref"]["lines"] == 1 and got["ref"]["fact"] == ["Relative to √(V1² + V2²)"], got["ref"]
        assert got["one"] == ["Relative to V1"] and got["three"]["names"] == ["All three, RMS", "One tone"] and got["three"]["fact"] == ["Relative to √(V1² + V2² + V3²)"]
        assert got["loudest"] == ["Relative to the loudest tone as played"]
        assert got["step"] == ["21 levels"] and got["mode"] == ["Frequency sweep is not available. Three tones have no rule for moving together across the band."]        # (the number of levels once)
        ctl.patch_settings({"imd": {k: f.default for k, f in ST.SCHEMA["imd"].items()}})


@need_browser
def test_no_card_repeats_its_head_and_a_single_fact_stands_in_the_card_it_belongs_to(an):
    ctl, drive = an
    cards = """const cards = () => Object.fromEntries($$('#panels .panel').map((p) => [text(p.querySelector('.panel-fold b')), Array.from(p.querySelectorAll(':scope > .row')).map((r) => text(r.querySelector('.row-label span')))]));"""
    got = drive(cards + "const out = {}; for (const p of ['noise', 'xtalk', 'cmrr']) { await go(p); out[p] = cards(); } out.off = await (async () => { await go('noise'); return text($('#panels .panel[data-panel=\"noise_gen\"] .panel-chip')); })(); return out;")
    assert got["noise"]["Generator"] == ["Input termination"] and got["off"] == "Off"
    assert got["xtalk"]["Undriven channel"] == ["Undriven DUT input", "DUT outputs"] and len(got["cmrr"]["Differential and common-mode passes"]) == 3
    ctl.patch_settings({"session": {"dut": "none"}, "dac": {"source": "Test files", "player": "This computer", "format": "PCM"}})
    dac = drive(cards + "await go('xtalk'); return cards();")
    assert "Undriven channel" not in dac and dac["Sweep"][-2:] == ["Levels", "Undriven DUT input"], dac


def test_what_is_behind_the_i_of_a_setting_is_about_that_setting():
    """The popover of an (i) has the setting's explanation, then a line for each choice where most have one, else the topic's paragraph
    about that very setting (app/ui/js/help.js, popHtml), whole. The input range has the topic's own, which says what the inputs take."""
    lines = {gk: c["lines"] for c in T.TERMS["choiceLines"] for gk in c["of"]}
    for g in PAGES:
        for k, f in ST.SCHEMA[g].items():
            gk = f"{g}.{k}"
            if k in ("range", "view", "openOk"):          # (view: chosen over the graph; openOk: the topic is of this setting alone)
                continue
            if len(lines.get(gk) or {}) * 2 >= len(f.choices or ()) and f.choices:
                continue
            para = (T.HELP[f.topic].get("settings") or {}).get(gk)
            assert para, gk
            assert para.endswith(".") and "…" not in para and "—" not in para and " kept" not in para, (gk, para)
            assert len(para) <= 420 or gk == "zout.load2", (gk, len(para))           # (longer is cut at a sentence: its last one is said under the field)


@need_browser
def test_the_loads_stand_beside_the_card_s_name_only_when_both_are_known(an):
    """At 1280 the head of the card stays one line: a load that is not entered is said on its own row."""
    ctl, drive = an
    read = "await go('zout'); const h = $('#panels .panel[data-panel=\"zout_loads\"] .panel-head'); return { chip: text(h.querySelector('.panel-chip')), tall: Math.round(h.getBoundingClientRect().height), first: text($$('#panels .panel[data-panel=\"zout_loads\"] .row')[1]) };"
    both = drive(read, 1280, 800)
    ctl.patch_settings({"session": {"load": 0}, "zout": {"load2": 0}})
    none = drive(read, 1280, 800)
    ctl.patch_settings({"zout": {"openOk": True, "load2": 8}})
    opened = drive(read, 1280, 800)
    assert both["chip"] == "8 Ω → 4 Ω" and none["chip"] is None and opened["chip"] == "no load → 8 Ω", (both, none, opened)
    assert none["tall"] <= both["tall"] and opened["tall"] <= both["tall"], (both, none, opened)
    assert "not entered" in none["first"], none
