"""Noise & hum, IMD, Crosstalk sweep, CMRR and Output & input impedance in the arrangement of Level & distortion
(docs/ui-rules.md, rules 1 to 3 and 6), in a rendering browser (tests/browser.py):

- every setting that a card's Reset card puts back is marked while it is away from its default, in each state of the page; its line
  names the default written out here, which Reset stores, and the settings that only say how a result is shown have no mark;
- a default that the app would refuse beside the other settings, or that no run could use, is named without a Reset;
- a choice of a few short names has them on one line, and what the names no longer say stands under the control;
- what is behind the (i) of each setting is about that setting, whole, and is what the program does;
- no card of these pages repeats its head in a row, and none holds a single read-only fact."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import dacsource as DS  # noqa: E402
from app import engine as E  # noqa: E402
from app import imd as I  # noqa: E402
from app import settings as ST  # noqa: E402
from app.controller import LiveBench  # noqa: E402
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
# the default of each setting: as its line names it, and the value that Reset stores ({IMD type: words} where the type changes them)
SWEPT = {"start": ("20 Hz", 20), "stop": ("20000 Hz", 20000), "pts": ("ISO, every 2/3 octave", "ISO"), "range": ("Auto", "Auto"), "dwell": ("None", 0), "fft": ("32k points", 32768)}
DRIVEN = {"drive": ("Generator", "Generator"), "outV": ("1 V", 1), "outW": ("1 W", 1)}
DEFAULTS = {
    "noise": {"input": ("Not stated", "Not stated"), "inputOhms": ("600 Ω", 600), "range": ("0 dBV", 0), "band": ("20 Hz – 20 kHz", "20-20k"), "lo": ("20 Hz", 20), "hi": ("20000 Hz", 20000),
              "weight": ("None", "None"), "fft": ("32k points", 32768), "win": ("Hann", "Hann"), "avg": ("None", 1), "avgType": ("Power", "Power"), "detector": ("RMS", "RMS"), "qpRead": ("Mean", "Mean"),
              "mains": ("60 Hz", 60), "floors": ("Off", "Off"), "units": ("dBV", "dBV"), "rta": ("3", "3"), "extGain": ("0 dB", 0), "snrRef": ("0.0 dBV", 0)},
    "imd": {"std": ("SMPTE", "SMPTE"), "lowTone": ("60 Hz (standard)", "As the standard"), "f1": ("60 Hz", 60), "f2": ("7000 Hz", 7000), "ratio": ("4:1", 4), "kind": ("Sidebands", "Sidebands"),
            "tf1": ("9000 Hz", 9000), "tf2": ("10050 Hz", 10050), "tf3": ("20000 Hz", 20000), "tl2": ("0.0 dB", 0), "tl3": ("0.0 dB", 0), "mode": ("Single level", "Single"), **DRIVEN,
            "level": ("−6.0 dBV", -6), "from": ("−40.0 dBV", -40), "to": ("0.0 dBV", 0), "fromV": ("0.01 V", 0.01), "toV": ("1 V", 1), "fromW": ("0.01 W", 0.01), "toW": ("10 W", 10), "step": ("2 dB", 2),
            "stopAt": ("Off", "Off"), "floor": ("On", "On"), "fStart": ("1000 Hz", 1000), "fStop": ("20000 Hz", 20000), "fPts": ("ISO, every 1/3 octave", "ISO3"), "mtSpacing": ("Tones per octave", "Tones per octave"),
            "mtCount": ("31", 31), "mtDensity": ("3", 3), "mtExtra": ("On", "On"), "mtHum": ("Included", "Included"), "range": ("Auto", "Auto"), "fft": ("64k points", 65536), "sum": ("Voltages", "Voltages"),
            "maxOrder": ({"SMPTE": "Standard: 13th", "DIN": "Standard: 3rd", "CCIF": "Standard: 3rd", "Custom": "Standard: 5th", "Three-tone": "Standard: 2nd and 3rd"}, "Standard"),
            "ccifRef": ({"CCIF": "Both tones, RMS", "Three-tone": "All three, RMS"}, "Both, RMS")},
    "xtalk": {**SWEPT, **DRIVEN, "method": ("Stepped sine", "Stepped"), "level": ("0.0 dBV", 0), "len": ("128k points", 131072)},
    "cmrr": {**SWEPT, "level": ("−10.0 dBV", -10)},
    "zout": {**SWEPT, **DRIVEN, "outW": ("0.5 W", 0.5), "side": ("DUT output", "Output"), "rs": ("10000 Ω", 10000), "load2": ("4 Ω", 4), "openOk": ("Off", False), "level": ("−20.0 dBV", -20), "fft": ("16k points", 16384),
             "rin": ("100 kΩ", 100000), "nominal": ("8 Ω", 8), "spk": ("Off", "Off")},
}
DEVICE = {"session": {"dut": "device", "device": "Power amplifier", "load": 8, "loadWatts": 0}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Balanced", "genUnit": "dBV"}}
DEFAULTS_ALL = {g: {k: f.default for k, f in ST.SCHEMA[g].items()} for g in PAGES}
# (the state, the setting, what stands under it): the sentences in plain English
SAID = [
    ({"noise": {"input": "Not stated"}}, "noise.input", "⚠ Choose how the device’s input is terminated, so that the result states it. A noise figure means little without this information."),
    ({"noise": {"detector": "Quasi-peak"}}, "noise.detector", "⚠ ITU-R 468 measures noise with this detector. Peaks count, because the ear notices clicks and crackle. Use it with the 468 weighting. It needs a recording of 2 s or more."),
    ({"noise": {"avg": 8, "avgType": "Cross-correlation"}}, "noise.avgType", "⚠ This averaging type needs a splitter that feeds one device output to both inputs. The result adds figures for what the two inputs share. Each run first stops so that you can connect the splitter. Restore the usual input wiring before any other run."),
    ({"noise": {"density": "On"}}, "noise.density", "⚠ In dBV/√Hz, each column of the graph shows the mean power of its bins. The noise floor is then the same at every FFT size, but the level of a tone is not."),
    ({"imd": {"std": "CCIF", "sum": "AM only (RP120)"}}, "imd.sum", "⚠ AM only (RP120) applies to sidebands only. Difference tones are added as powers instead, which gives a result 3 dB lower for an equal pair."),
    ({"imd": {"std": "Multitone", "mtHum": "Left out"}}, "imd.mtHum", "⚠ The mains hum lines are left out of TD+N, the noise and the SNR. Use this for hum that comes from the bench and not from the device. TD+N on other analyzers includes hum."),
    ({"imd": {"std": "Three-tone", "maxOrder": 7}}, "imd.maxOrder", "⚠ The 7th order was set for another IMD type. Here it is treated as Standard: orders 2 and 3, including the triple beats."),
    ({"imd": {"std": "Multitone", "mtSpacing": "Number of tones", "mtCount": 60, "fft": 32768}}, "imd.mtCount", "⚠ The lowest tones are in equal steps, because the FFT bins are too coarse for their spacing."),
    ({"zout": {"load2": 8}}, "zout.load2", "✗ The same as the first load. The two must differ, because the output impedance is calculated from the change in level between them."),
    ({"zout": {"load2": 0}}, "zout.openOk", "✗ A load is missing, and a run without one is refused while this is Off. Enter both loads. For an amplifier, a load in both passes is the safe choice."),
    ({"zout": {"spk": "Imported"}}, "zout.spk", "✗ No loudspeaker is imported yet. Import a ZMA text file, or use an Impedance run of this project."),
]
JS = """const plain = (x) => JSON.parse(JSON.stringify(x)), until = async (f) => { for (let i = 0; i < 400; i++) { const x = f(); if (x) return x; await new Promise((r) => setTimeout(r, 25)); } throw new Error('never: ' + f); };
const $ = (s) => document.querySelector(s), $$ = (s) => Array.from(document.querySelectorAll(s)), clean = (t) => String(t || '').replace(/\\s+/g, ' ').trim(), text = (e) => (e ? clean(e.innerText) : null);
const draw = () => { if (document.activeElement) document.activeElement.blur(); QA.render(); QA.renderNow(); };
const go = async (p) => { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; draw(); };
const rowOf = (gk) => { const e = $('#panels [data-set="' + gk + '"]'); return e && e.closest('.row, .row-in'); };
const done = async () => { await new Promise((r) => setTimeout(r, 0)); await QA.settled(); draw(); };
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
  draw(); const r = rowOf(gk); if (!r) { o.gone = true; } else { o.away = r.classList.contains('away'); o.line = own(r); o.was = QA.settings()[P][k]; }
  if (o.line) { r.querySelector('.own-line [data-act="setting-reset"]').click(); await until(() => JSON.stringify(QA.settings()[P][k]) !== JSON.stringify(o.was)); await QA.settled(); draw(); const q = rowOf(gk); o.stored = QA.S.server.settings[P][k]; if (q) o.still = q.classList.contains('away'); }
  QA.takeSettings(await QA.patch('/api/v1/settings', { [P]: { [k]: now } })); draw(); }
return out;"""


@need_browser
@pytest.mark.parametrize("page", PAGES)
def test_each_default_named_is_what_reset_puts_in(an, page):
    ctl, drive = an
    marked = set()
    base = {k: f.default for k, f in ST.SCHEMA[page].items()}
    for state in STATES[page]:
        ctl.patch_settings({page: {**base, **state}})
        got = drive(EACH % json.dumps(page))
        for k, o in got.items():
            where = (page, state, k, o)
            assert "stuck" not in o, where
            if o["kind"] == "view":
                assert not o.get("away") and not o.get("line"), where
                continue
            if o.get("gone"):
                continue
            marked.add(k)
            words, stored = DEFAULTS[page][k]
            words = words[state.get("std", "SMPTE")] if isinstance(words, dict) else words
            assert o["away"] and o["line"] == f"Default {words} · Reset" and o["stored"] == stored and not o.get("still"), where
    # (every setting that a run or its analysis uses has a row, but for those named above, and each is in the table)
    assert marked == set(DEFAULTS[page]) == {k for k, f in ST.SCHEMA[page].items() if f.kind != "view"} - {x.split(".")[1] for x in NO_ROW if x.startswith(page + ".")}


# -- point by point: what the lines and the (i)s say is what the program does ----------------------------------------------------------------
def lines_of(drive, page, *keys):
    """{key: [the line of its default, whether it has a Reset]} on the page as it is set."""
    return drive("await go('%s'); return Object.fromEntries(%s.map((k) => { const r = rowOf('%s.' + k); return [k, [own(r), !!r.querySelector('.own-line [data-act=\"setting-reset\"]')]]; }));" % (page, json.dumps(keys), page))


# a pair of settings whose order the app checks: (page, the state, {key: the line}): the end whose default does not fit has no Reset
PAIRS = [
    ("noise", {"band": "Custom", "lo": 21000, "hi": 22000}, {"lo": "Default 20 Hz · Reset", "hi": "Default 20000 Hz · Change High-pass first"}),
    ("noise", {"band": "Custom", "lo": 5, "hi": 15}, {"lo": "Default 20 Hz · Change Low-pass first", "hi": "Default 20000 Hz · Reset"}),
    ("imd", {"std": "Custom", "f1": 8000, "f2": 10000}, {"f1": "Default 60 Hz · Reset", "f2": "Default 7000 Hz · Change Lower tone frequency first"}),
    ("imd", {"std": "Custom", "f1": 20, "f2": 50}, {"f1": "Default 60 Hz · Change Upper tone frequency first", "f2": "Default 7000 Hz · Reset"}),
    ("imd", {"std": "Three-tone", "tf1": 11000, "tf2": 12000, "tf3": 13000}, {"tf1": "Default 9000 Hz · Reset", "tf2": "Default 10050 Hz · Change Lower tone frequency first", "tf3": "Default 20000 Hz · Reset"}),
    ("imd", {"std": "Three-tone", "tf1": 1000, "tf2": 2000, "tf3": 3000}, {"tf1": "Default 9000 Hz · Change Middle tone frequency first", "tf2": "Default 10050 Hz · Change Upper tone frequency first", "tf3": "Default 20000 Hz · Reset"}),
    ("imd", {"std": "DIN", "mode": "Frequency", "fStart": 100, "fStop": 1000}, {"fStart": "Default 1000 Hz · Change Stop frequency first", "fStop": "Default 20000 Hz · Reset"}),
    ("imd", {"mode": "Sweep", "from": -60, "to": -40}, {"from": "Default −40.0 dBV · Change Stop generator level first", "to": "Default 0.0 dBV · Reset"}),
    ("imd", {"mode": "Sweep", "drive": "Output volts", "fromV": 2, "toV": 5}, {"fromV": "Default 0.01 V · Reset", "toV": "Default 1 V · Change Start DUT output level first"}),
    ("imd", {"mode": "Sweep", "drive": "Output watts", "fromW": 20, "toW": 50}, {"fromW": "Default 0.01 W · Reset", "toW": "Default 10 W · Change Start DUT output level first"}),
] + [(p, {"start": 20500, "stop": 21000}, {"start": "Default 20 Hz · Reset", "stop": "Default 20000 Hz · Change Start frequency first"}) for p in ("xtalk", "cmrr", "zout")] \
  + [(p, {"start": 5, "stop": 15}, {"start": "Default 20 Hz · Change Stop frequency first", "stop": "Default 20000 Hz · Reset"}) for p in ("xtalk", "cmrr", "zout")]


@need_browser
@pytest.mark.parametrize("page, state, want", PAIRS, ids=[f"{p}-{'-'.join(w)}-{i}" for i, (p, _, w) in enumerate(PAIRS)])
def test_a_default_that_does_not_fit_the_other_end_is_named_without_a_reset(an, page, state, want):
    ctl, drive = an
    ctl.patch_settings({page: state})
    for k, line in want.items():
        try:
            ST.validate_patch(ctl.settings, {page: {k: DEFAULTS[page][k][1]}})
            taken = True
        except ST.SettingsError:
            taken = False
        assert line.endswith(" · Reset") is taken, (page, k, line)
    assert lines_of(drive, page, *want) == {k: [line, line.endswith(" · Reset")] for k, line in want.items()}
    # Reset card moves both ends at once
    got = drive("await go('%s'); $$('#panels .panel-defaults').find((b) => b.dataset.keys.split(',').indexOf('%s.%s') >= 0).click(); await done(); return QA.S.server.settings['%s'];" % (page, page, next(iter(want)), page))
    assert {k: got[k] for k in want} == {k: DEFAULTS[page][k][1] for k in want}


@need_browser
def test_the_default_second_load_has_no_reset_while_the_first_load_is_the_same(an):
    """Into a first load of 4 Ω, a second load of 4 Ω is stored, and the run is then refused: the line says why it has no Reset, and Reset card
    leaves the load as it is."""
    ctl, drive = an
    ctl.patch_settings({"session": {"load": 4}, "zout": {"load2": 16, "openOk": True}})
    press = "const b = $$('#panels .panel-defaults').find((x) => /zout.openOk/.test(x.dataset.keys)), keys = b.dataset.keys.split(','), off = b.disabled; b.click(); await done(); return [keys, off, QA.S.server.settings.zout.load2, QA.S.server.settings.zout.openOk, $$('#panels .panel-defaults').find((x) => /zout.openOk/.test(x.dataset.keys)).disabled];"
    assert lines_of(drive, "zout", "load2") == {"load2": ["Default 4 Ω · The same as the first load", False]}
    keys, off, load2, open_ok, after = drive("await go('zout'); " + press)
    assert keys == ["zout.side", "zout.openOk"] and not off and load2 == 16 and open_ok is False and after
    ctl.patch_settings({"session": {"load": 8}})
    assert lines_of(drive, "zout", "load2") == {"load2": ["Default 4 Ω · Reset", True]}
    assert "zout.load2" in drive("await go('zout'); return $$('#panels .panel-defaults').find((x) => /zout.openOk/.test(x.dataset.keys)).dataset.keys;")


@need_browser
def test_the_sequence_editor_offers_the_resets_that_the_page_does(an):
    ctl, drive = an
    ctl.patch_settings({"session": {"load": 4}})
    got = drive("""const line = async (m, g, ks) => { const c = QA.creator.openImport({ name: 'a', steps: [{ meas: m, settings: { [m]: g } }] }, null, 'a.json'); c.open = 0; if (document.activeElement) document.activeElement.blur(); await until(() => QA.creator.checked()); QA.renderNow(); const out = ks.map((k) => own($('#creator [data-set="' + m + '.' + k + '"]').closest('.row'))); QA.creator.close(true); return out; };
      return [await line('imd', { std: 'Custom', f1: 8000, f2: 10000 }, ['f1', 'f2']), await line('zout', { load2: 16 }, ['load2'])];""")
    assert got == [["Default 60 Hz · Reset", "Default 7000 Hz · Change Lower tone frequency first"], ["Default 4 Ω · The same as the first load"]]


@need_browser
def test_a_default_against_the_generator_reference_is_the_one_that_reset_stores(an):
    """The reference at −6.04 dBV: −6 dBV is 0.04 dBrG and not 0.0. Noise & hum plays nothing, and its levels stay in dBV."""
    ctl, drive = an
    ctl.patch_settings({"path": {"genUnit": "dBrG", "genRef": -6.04}, "imd": {"level": -10}, "xtalk": {"level": -10}, "cmrr": {"level": -20}, "zout": {"level": -10}, "noise": {"snrRef": -10}})
    reset = """await go('%s'); const r = () => rowOf('%s'), was = own(r()); r().querySelector('[data-act="setting-reset"]').click(); await done(); return [was, own(r()), QA.S.server.settings['%s']['%s']];"""
    for gk, words, stored in (("imd.level", "0.04 dBrG", -6), ("xtalk.level", "6.04 dBrG", 0), ("cmrr.level", "−3.96 dBrG", -10), ("zout.level", "−13.96 dBrG", -20), ("noise.snrRef", "0.0 dBV", 0)):
        g, k = gk.split(".")
        assert drive(reset % (g, gk, g, k)) == [f"Default {words} · Reset", None, stored], gk
    ctl.patch_settings({"imd": {"mode": "Sweep", "from": -30, "to": -10}})
    assert lines_of(drive, "imd", "from", "to") == {"from": ["Default −33.96 dBrG · Reset", True], "to": ["Default 6.04 dBrG · Reset", True]}


@need_browser
@pytest.mark.parametrize("dither", ("Triangular", "Off"))
def test_the_undriven_input_of_a_dac_run_is_said_to_get_dither_whatever_the_setting(an, dither):
    ctl, drive = an
    ctl.patch_settings({"session": {"dut": "none"}, "dac": {"source": "Test files", "player": "This computer", "format": "PCM", "dither": dither}})
    parts = DS.plans("xtalk", ctl.settings)
    assert len(parts) > 20 and {p.spec.channels for p in parts} == {"L", "R"} and {(p.spec.dither, p.spec.zero) for p in parts} == {("tpdf", "dither")}
    row = drive("await go('xtalk'); return $$('#panels .row').filter((r) => text(r.querySelector('.row-label span')) === 'Undriven DUT input').map((r) => text(r.querySelector('.text')));")
    assert row == ["Dither alone, even if Dither is Off"]


def settings_help(key):
    return T.HELP[ST.SCHEMA[key.split(".")[0]][key.split(".")[1]].topic]["settings"][key]


def test_a_level_at_the_output_of_two_channels_is_said_to_be_that_of_the_channel_with_more_gain():
    """app/imd.py, acquire: gain = max(probe gains), one generator level for both channels."""
    import inspect
    assert 'gain = max(pr["gainDb"].values())' in inspect.getsource(I.acquire)
    for k, unit in (("imd.outV", "voltage"), ("imd.outW", "power")):
        t = settings_help(k)
        assert "The app measures the gain of each channel with a quiet probe first, and sets one generator level for both from the higher gain." in t, t
        assert f"The channel with less gain stays below this {unit}." in t and "never sets the generator above the project’s Generator level limit" in t, t


@need_browser
def test_the_products_marked_are_those_that_the_help_names(an):
    """A product under the noise on both channels has no marker; Multitone has none at all, and NPR has one on each notch (graph.js)."""
    ctl, drive = an
    said = settings_help("imd.mode")
    assert "Single level shows the spectrum and marks each product that is above the noise on at least one channel. NPR marks its notches instead, and Multitone marks nothing." in said
    assert "every product" not in T.HELP["imd_mode"]["paras"][0]
    run = """await go('imd'); QA.takeSettings(await QA.patch('/api/v1/settings', { imd: { std: '%s', fft: 32768, mtExtra: 'Off' } })); const h = await QA.get('/api/v1/hookup'); await QA.post('/api/v1/hookup/confirm', { checks: h.checks.map(() => true), key: h.key, by: 'test' });
      const j = await QA.post('/api/v1/run', { measurement: 'imd' }), id = (j.job || j).id; await until(() => QA.S.server.job && QA.S.server.job.id === id && !QA.jobActive(QA.S.server.job) && QA.resultsOn('imd') && QA.resultsOn('imd').results.std === '%s'); draw(); await until(() => QA.graph.model());
      const res = QA.resultsOn('imd').results, ch = Object.values(res.channels || res), of = (c, k) => (c && Array.isArray(c[k]) ? c[k] : []); const seen = new Set(), all = new Set();
      ch.forEach((c) => of(c, 'products').forEach((p) => { all.add(p.name); if (p.dbv !== null) seen.add(p.name); })); return { ids: QA.graph.model().markers.map((x) => x.id), seen: seen.size, all: all.size };"""
    two = drive(run % ("SMPTE", "SMPTE"))
    assert [i for i in two["ids"] if i[0] == "t"] == ["t1", "t2"] and len([i for i in two["ids"] if i[0] == "p"]) == two["seen"] < two["all"], two
    assert drive(run % ("Multitone", "Multitone"))["ids"] == []
    assert {i[0] for i in drive(run % ("NPR", "NPR"))["ids"]} == {"n"}


def test_a_block_of_continuous_mode_starts_no_later_than_the_one_before_it_ends():
    hop = lambda fft, rate: LiveBench._hop(SimpleNamespace(qa=SimpleNamespace(sample_rate=rate)), {"fft": fft, "liveHop": "Faster"})  # noqa: E731
    assert [hop(n, 48000) for n in (1024, 8192, 32768, 131072, 1048576)] == [1024, 8192, 12000, 16384, 131072]          # 21 ms, 171 ms, 250 ms, then an eighth
    t = settings_help("noise.liveHop")
    assert "whichever is longer, but never later than the end of the block before. Blocks shorter than a quarter of a second therefore do not overlap." in t, t
    assert "never later than the end of the block before" in T.HELP["live_hop"]["paras"][0]
    assert "but at most one block" in next(p for v in T.HELP.values() for p in v.get("paras", []) if p.startswith("Blocks overlap in continuous mode"))


def test_the_number_of_tones_is_said_to_be_the_most_that_play():
    """20, 25 and 31.5 Hz are one FFT bin at 192 kHz and 8192 points; a tone near a multiple of the mains frequency is moved or left out; and
    a DAC plays octaves for ISO, every 2/3 octave."""
    pts = E.step_points({"start": 20, "stop": 20000, "pts": "ISO3", "spacing": "Log"}, "tvf")
    assert len(pts) == 31 and len(E.distinct_bins(pts, 192000, 8192)) < 31 and len({round(f * 8192 / 192000) for f in (20, 25, 31.5)}) == 1
    kept = E.distinct_bins(pts, 48000, 32768)
    assert E.off_mains(kept, 48000, 8192, 60.0, 20.0, 20000.0)[2]
    for g in ("xtalk", "cmrr", "zout"):
        t = settings_help(g + ".pts")
        assert "has 15 frequencies, 25 Hz to 16 kHz" in t and "every 1/3 octave has 31" in t and "Frequencies on the same FFT bin are measured once." in t, t
        assert ("A tone too close to a multiple of the mains frequency is moved or left out." in t) is (g != "zout"), t
        assert ("A DAC plays AES17’s octave points instead of every 2/3 octave." in t) is (g == "xtalk"), t
        assert "gives" not in t


@need_browser
def test_the_facts_that_the_short_choices_of_imd_do_not_say(an):
    """Which tone is the reference where the loudest are equal (three_ref_tone: the highest); which orders are read where the order set is
    SMPTE's own (spec)."""
    ctl, drive = an
    assert I.three_ref_tone([1.0, 1.0, 1.0]) == 2 and I.three_ref_tone([1.0, 1.0, 0.5]) == 1 and I.three_ref_tone([1.0, 0.9, 0.5]) == 0
    of = "const of = (k, c) => Array.from(rowOf('imd.' + k).querySelectorAll('.hint.' + c + ':not(.own-line)')).map(text);"
    ctl.patch_settings({"imd": {"std": "Three-tone", "ccifRef": "One tone"}})
    assert drive("await go('imd'); " + of + " return of('ccifRef', 'fact');") == ["Relative to the loudest tone as played. If the loudest tones are equal, the one with the highest frequency is the reference."]
    rp = "RP 120 (to 400 Hz)"
    # (the warning names SMPTE's order as the window shows it: the choice of IMD type SMPTE, and the pulldown where the order is still set)
    ctl.patch_settings({"imd": {"std": "SMPTE", "maxOrder": rp}})
    chosen = "const s = rowOf('imd.maxOrder').querySelector('select'); return s ? clean(s.options[s.selectedIndex].textContent) : '';"
    name = drive("await go('imd'); " + chosen).split(":")[0]
    assert name == "SMPTE RP 120"
    for std, kind, order, words in (("DIN", "Sidebands", 3, "orders 2 and 3."), ("CCIF", "Sidebands", 3, "orders 2 and 3."), ("Custom", "Difference", 3, "orders 2 and 3."), ("Custom", "Sidebands", 5, "orders 2 to 5."),
                                    ("Three-tone", "Sidebands", 3, "orders 2 and 3, including the triple beats.")):
        assert I.spec(std, {"maxOrder": rp, "kind": kind}, f1=250.0)["max_order"] == order
        ctl.patch_settings({"imd": {"std": std, "kind": kind, "maxOrder": rp}})
        assert drive("await go('imd'); " + of + " return of('maxOrder', 'warn');") == [f"⚠ “{name}” was set for another IMD type. Here it is treated as Standard: {words}"], (std, kind)
        assert drive("await go('imd'); " + chosen) == ("" if std == "Three-tone" else name), (std, kind)
    ctl.patch_settings({"imd": {"std": "SMPTE", "kind": "Sidebands"}})
    assert drive("await go('imd'); " + of + " return [of('maxOrder', 'warn'), of('maxOrder', 'fact')];") == [[], ["Sidebands to ±400 Hz, as RP 120 specifies"]]


@need_browser
@pytest.mark.parametrize("avg, fft, seconds", ((8, 32768, "5.46 s"), (4, 65536, "5.46 s"), (16, 8192, "2.73 s")))
def test_the_time_of_a_cross_correlation_result_is_what_the_run_records(an, avg, fft, seconds):
    ctl, drive = an
    ctl.patch_settings({"noise": {"avg": avg, "fft": fft, "avgType": "Cross-correlation"}})
    taken = []

    class Analyzer:
        sample_rate, input_range, settle_s = 48000, 0, 0.0

        def record(self, n):
            taken.append(n)
            return SimpleNamespace(left=np.zeros(n), right=np.zeros(n), overloaded=False)
    raw = E.acquire_noise(SimpleNamespace(settings=ctl.settings, qa=Analyzer(), progress=lambda *a: None, check=lambda: None))
    assert raw.arrays["L"].shape == (avg, fft) and QA_secs(sum(taken) / 48000) == seconds
    fact = drive("await go('noise'); return Array.from(rowOf('noise.avg').querySelectorAll('.hint.fact:not(.own-line)')).map(text);")
    assert fact[:2] == [f"{seconds} per result", f"{avg} blocks of each input, averaged by power. Added figures show what the two inputs share. In them, only the noise that the inputs do not share falls."]


def QA_secs(t):
    return f"{t:.2f} s"


@need_browser
def test_the_i_of_a_setting_opens_with_its_own_text(an):
    ctl, drive = an
    want = {
        "noise.liveHop": ["FFT overlap", "Auto starts a new block every eighth of a block or every quarter of a second, whichever is longer, but never later than the end of the block before. Blocks shorter than a quarter of a second therefore do not overlap. None waits for each block to fill. It applies to continuous mode only."],
        "imd.mode": ["Measurement mode", "Single level shows the spectrum and marks each product that is above the noise on at least one channel. NPR marks its notches instead, and Multitone marks nothing. Level sweep shows how IMD changes with the level. Frequency sweep shows how it changes across the band, for SMPTE, DIN, CCIF and Custom."],
        "cmrr.pts": ["Sweep points", "More points show more detail and take longer. From 20 Hz to 20 kHz, ISO, every 2/3 octave has 15 frequencies, 25 Hz to 16 kHz, and ISO, every 1/3 octave has 31. Frequencies on the same FFT bin are measured once. A tone too close to a multiple of the mains frequency is moved or left out."],
    }
    got = drive("""const out = {}; for (const gk of %s) { await go(gk.split('.')[0]); const b = $('#panels .info[data-for="' + gk + '"]'); b.scrollIntoView({ block: 'center' }); b.click();
      const e = await until(() => { const x = $('#infoPop'); return x && x.getClientRects().length && x.querySelectorAll('.pop-body p').length > 1 && x; }); out[gk] = [text(e.querySelector('.pop-name')), clean(e.querySelectorAll('.pop-body p')[1].textContent)]; QA.closePop(false); } return out;""" % json.dumps(list(want)))
    assert got == want


@need_browser
def test_the_warnings_of_the_pages_say_what_is_wrong_and_what_to_do(an):
    """In plain English, each with the facts of its older sentence (the exceptions in test_ui_rules_protection.py have those)."""
    ctl, drive = an
    of = "await go('%s'); const r = rowOf('%s'); return Array.from(r.querySelectorAll('.hint.warn, .hint.bad')).map(text);"
    for state, gk, words in SAID:
        ctl.patch_settings(state)
        got = drive(of % (gk.split(".")[0], gk))
        assert words in got, (gk, got)
        ctl.patch_settings({g: DEFAULTS_ALL[g] for g in state})
    # (two that the app refuses to store: the page as a window would hold it)
    held = """await go('imd'); const S = plain(QA.S.server.settings), keep = QA.settings; Object.assign(S.imd, %s); QA.settings = () => S; const d = document.createElement('div'); try { d.innerHTML = QA.panels('imd'); } finally { QA.settings = keep; } return Array.from(d.querySelectorAll('.hint.bad')).map((e) => clean(e.textContent));"""
    assert "✗ Not above Lower tone frequency. Enter a higher frequency." in drive(held % '{ std: "Custom", f1: 9000, f2: 8000 }')
    assert drive(held % '{ std: "Three-tone", tf1: 5000, tf2: 4000, tf3: 3000 }')[:2] == ["✗ Not above Lower tone frequency. Enter a higher frequency.", "✗ Not above Middle tone frequency. Enter a higher frequency."]
    assert "✗ At least 20 Hz at this FFT size and sample rate. Closer to 0 Hz, the tone overlaps its mirror image in the spectrum, and the level measured is too low." in drive(held % '{ std: "Three-tone", tf1: 15 }')
    assert "⚠ A frequency sweep is for two tones. Multitone and NPR already fill the band." in drive(held.replace(".hint.bad", ".hint.warn") % '{ std: "Multitone", mode: "Frequency" }')


@need_browser
def test_the_reason_a_run_is_refused_has_the_window_s_apostrophe(an):
    ctl, drive = an
    ctl.patch_settings({"session": {"load": 0}})
    why = ctl.state()["needs"]["zout"]["say"]
    got = drive("await go('zout'); QA.S.results.zout = { runId: 'r0001', results: {} }; try { const d = document.createElement('div'); d.innerHTML = QA.pages.nextRun('zout'); return clean(d.querySelector('.nr-first').textContent); } finally { delete QA.S.results.zout; }")
    assert "'" in why and got.startswith("Refused as set: " + why.replace("'", "’")) and "'" not in got, (why, got)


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
      await at({ std: 'Three-tone', ccifRef: 'Both, RMS' }); out.three = of('ccifRef'); await at({ mode: 'Sweep' }); out.mode = of('mode').fact; out.step = of('step').fact; return out;"""
    for w in (1440, 1280):
        got = drive(read, w)
        assert got["fft"]["names"] == ["32k", "64k", "128k", "256k"] and got["fft"]["lines"] == 1 and got["fft"]["tall"] < 32, got["fft"]
        assert got["fft"]["fact"] == ["1.37 s · 0.732 Hz bins · Blackman-Harris window"] and got["npr"] == ["1.37 s · 0.732 Hz bins · Rectangular window"]
        assert got["order"]["names"][:2] == ["Standard: 13th", "SMPTE RP 120: 7th"] and got["order"]["fact"] == ["Sidebands to ±750 Hz, as Audio Precision counts them"]
        assert got["rp"] == ["Sidebands to ±400 Hz, as RP 120 specifies"] and got["fifth"] == []
        assert got["ref"]["names"] == ["Both tones, RMS", "Both tones, summed", "One tone"] and got["ref"]["lines"] == 1 and got["ref"]["fact"] == ["Relative to √(V1² + V2²)"], got["ref"]
        assert got["one"] == ["Relative to V1"] and got["three"]["names"] == ["All three, RMS", "One tone"] and got["three"]["fact"] == ["Relative to √(V1² + V2² + V3²)"]
        assert got["step"] == ["21 levels"] and got["mode"] == ["Frequency sweep is not available for Three-tone: there is no rule for how three tones move together across the band."]        # (the number of levels once)
        ctl.patch_settings({"imd": {k: f.default for k, f in ST.SCHEMA["imd"].items()}})


@need_browser
def test_no_card_repeats_its_head_and_a_single_fact_stands_in_the_card_it_belongs_to(an):
    ctl, drive = an
    cards = """const cards = () => Object.fromEntries($$('#panels .panel').map((p) => [text(p.querySelector('.panel-fold b')), Array.from(p.querySelectorAll(':scope > .row')).map((r) => text(r.querySelector('.row-label span')))]));
      const wired = (card) => Array.from($$('#panels .panel').find((p) => text(p.querySelector('.panel-fold b')) === card).querySelectorAll('.row .text')).map(text);"""
    got = drive(cards + "const out = {}; for (const p of ['noise', 'xtalk', 'cmrr']) { await go(p); out[p] = cards(); } out.says = wired('Differential and common-mode passes'); out.off = await (async () => { await go('noise'); return text($('#panels .panel[data-panel=\"noise_gen\"] .panel-chip')); })(); return out;")
    assert got["noise"]["Generator"] == ["Input termination"] and got["off"] == "Off"
    assert got["xtalk"]["Undriven channel"] == ["Undriven DUT input", "DUT outputs"] and got["cmrr"]["Differential and common-mode passes"] == ["Differential pass", "Common-mode pass", "Afterwards"]
    # (how the passes are wired, in the short sentences, and nothing of the longer ones, which the Guide and the run's own dialog give)
    assert got["says"] == ["Wired as usual", "Both input legs tied together, fed from OUT+", "Restore the wiring and confirm the hookup again"]
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    assert drive(cards + "await go('cmrr'); return wired('Differential and common-mode passes');")[1] == "Both input legs tied together, fed from the output"
    ctl.patch_settings({"path": {"mode": "Balanced"}})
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
