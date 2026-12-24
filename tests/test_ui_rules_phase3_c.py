"""Square & triangle response, Data logging, Switching transients, Signal generator and Wow & flutter in the arrangement of Level &
distortion (docs/ui-rules.md, rules 1 to 3 and 6), in a rendering browser (tests/browser.py):

- every setting that a card's Reset card puts back is marked while it is away from its default, and the default that its line
  names is the value that Reset puts in, as the control writes it; where the app would refuse the default, no Reset is offered, or the
  reset takes with it the hidden setting that stands in the way, and says so; the sequence editor does the same;
- each explanation is one line at 1440 and at 1280 px, and the (i) goes on from it and never says it again;
- the cards, what each holds, and no row that repeats the title of its card;
- the frequencies and the times that Signal generator says it plays are those that the engine plays, over a grid of settings; no line
  gives the path of a file;
- what the (i) and the Guide say of Data logging, Wow & flutter and Square & triangle response is what the program does."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_pattern as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
PAGES = ("wave", "trend", "pop", "gen", "wf")
ANALOGUE = {"session": {"dut": "device", "device": "Power amplifier", "load": 8, "ceiling": 0}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Balanced", "genUnit": "dBV"}}
# the settings that each card's Reset card puts back, in the states of AWAY taken together
RESETS = {
    "wave": {"Generator": {"shape", "freq", "drive", "vpp", "outVpp"}, "Analyzer input": {"range"}, "Averaging": {"fft", "avg"}},
    "trend": {"Generator": {"signal", "freq", "level"}, "Sampling": {"by", "what", "duration", "every", "fft", "range", "win"}, "Bandwidth & weighting": {"band", "lo", "hi", "weight"}},
    "pop": {"Acquisition": {"duration", "range"}},
    "gen": {"Generator": {"signal", "freq", "level", "duration", "f2", "ratio", "on", "period", "down", "timing", "modHz", "depth", "deviation", "file"}, "Generator outputs": {"phaseR", "polR"},
            "Analyzer input": {"range"}, "Bandwidth & weighting": {"band", "lo", "hi", "weight"}, "Analysis": {"fft", "win", "avg", "fund", "fundHz", "sgFrame"}, "Display": {"units", "scopeMs", "trig", "trigV", "trigCh", "rta"}},
    "wf": {"Test signal": {"source", "carrier", "duration", "level", "depth", "rate"}, "Analyzer input": {"range"}, "Reading": {"standard"}},
}
# the states of a page in which each of its settings has a row, and a value away from the default for each: {page: [(state, {key: value})]}
AWAY = {
    "wave": [({}, {"shape": "Triangle", "freq": 500, "drive": "Output volts", "vpp": 2, "range": 12, "fft": 32768, "avg": 8}), ({"drive": "Output volts"}, {"outVpp": 3})],
    "trend": [({}, {"signal": "Listen", "freq": 500, "level": -20, "by": "By hand", "duration": 30, "every": 5, "fft": 16384, "range": 6, "win": "Flat top", "band": "22-22k", "weight": "A"}),
              ({"by": "By hand"}, {"what": "Volume"}), ({"band": "Custom"}, {"lo": 100, "hi": 10000})],
    "pop": [({}, {"duration": 20, "range": 24})],
    "gen": [({}, {"signal": "Square", "freq": 500, "level": -20, "duration": 8, "phaseR": 90, "polR": "Inverted", "range": 12, "band": "22-22k", "weight": "A", "fft": 65536, "win": "Flat top", "avg": 4, "fund": "Generator", "units": "dBu", "scopeMs": 20, "trig": "Free"}),
            ({"signal": "Two tones"}, {"f2": 5000, "ratio": 4}), ({"signal": "Burst"}, {"on": 20, "period": 500, "down": 35}), ({"signal": "Burst", "down": 20}, {"timing": "Time constant"}), ({"signal": "AM"}, {"modHz": 50, "depth": 30}),
            ({"signal": "FM"}, {"deviation": 50}), ({"signal": "File"}, {"file": "/Users/somebody/Music/tone.wav"}), ({"band": "Custom"}, {"lo": 100, "hi": 10000}), ({"fund": "Typed"}, {"fundHz": 500}),
            ({"trig": "Rising"}, {"trigV": 0.5, "trigCh": "R"}), ({"view": "Bands"}, {"rta": "6"}), ({"view": "Spectrogram"}, {"sgFrame": 512})],
    "wf": [({}, {"source": "The analyzer", "carrier": 3000, "duration": 20, "range": 12, "standard": "NAB"}), ({"source": "The analyzer"}, {"level": -20, "depth": 0.1, "rate": 10})],
}
GO = """const go = async (p) => { QA.S.ui.folded = {}; if (QA.page() !== p) { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); } QA.renderNow(); };
const at = (gk) => $('#panels [data-ck="' + gk + '"]') || $('#panels [data-set="' + gk + '"]'), rowOf = (gk) => at(gk).closest('.row, .row-in');
// the value as the control writes it: the entry chosen, the button pressed, or the field's figure with its unit
const written = (gk) => { const c = at(gk); if (c.tagName === 'SELECT') return clean(c.selectedOptions[0].textContent); if (c.tagName === 'INPUT') { const u = c.parentNode.querySelector('span'); return clean(c.value + ' ' + (u ? u.textContent : '')).replace(' :', ':'); } return clean(c.querySelector('button.on').textContent); };
const own = (gk) => { const l = rowOf(gk).querySelector(':scope > .own-line'); return { away: rowOf(gk).classList.contains('away'), line: l ? clean(l.textContent) : null, reset: !!rowOf(gk).querySelector(':scope > .own-line [data-act="setting-reset"]') }; };
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("phase3c"), "an")
    ctl.patch_settings(ANALOGUE)
    start = {g: dict(ctl.settings[g]) for g in PAGES + ("dac", "session", "path")}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def drive(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": T.WALK}, {"eval": "(async () => { " + P.STILL + GO + js + " })()"}], timeout=600)[-1]
        yield ctl, drive, start
    ctl.shutdown()
    srv.stop()


@pytest.fixture
def an(served):
    ctl, drive, start = served
    default(ctl)
    yield ctl, drive
    ctl.patch_settings(start)


def default(ctl):
    ctl.patch_settings({p: {k: f.default for k, f in ST.SCHEMA[p].items()} for p in PAGES})


def flat(text):
    return re.sub(r"\s+", " ", str(text).replace(" ", " ")).strip()


# -- the blue mark ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("page", PAGES)
def test_every_setting_that_reset_card_puts_back_names_the_default_that_its_reset_puts_in(an, page):
    ctl, drive = an
    met, wrong = {}, []
    for state, away in AWAY[page]:
        default(ctl)
        ctl.patch_settings({page: state})
        got = drive("""await go('%s'); const G = '%s', away = %s, out = { keys: $$('#panels .panel-defaults').map((b) => [clean(b.closest('.panel').querySelector('.panel-fold b').textContent), b.dataset.keys.split(',')]), rows: {} };
          for (const k of Object.keys(away)) { const gk = G + '.' + k, base = plain(QA.settings()[G]), was = QA.S.schema.groups[G][k].default, words = written(gk), before = own(gk);
            await QA.set(G, k, away[k]); await until(() => JSON.stringify(QA.settings()[G][k]) === JSON.stringify(away[k])); QA.renderNow(); const r = own(gk), n = QA.toastLog ? QA.toastLog.length : 0;
            const b = rowOf(gk).querySelector('[data-act="setting-reset"]'); if (b) { b.click(); await until(() => JSON.stringify(QA.settings()[G][k]) === JSON.stringify(was)); QA.renderNow(); }
            out.rows[k] = { words, before, r, after: b ? own(gk).away : null, now: QA.settings()[G][k] }; await QA.setMany({ [G]: base }, G, k, base[k]); await until(() => JSON.stringify(QA.settings()[G]) === JSON.stringify(base)); QA.renderNow(); }
          return out;""" % (page, page, json.dumps(away)))
        for card, keys in got["keys"]:
            assert {k.split(".")[0] for k in keys} == {page}, (card, keys)
            met.setdefault(card, set()).update(k.split(".")[1] for k in keys)
        for k, x in got["rows"].items():
            d = ST.SCHEMA[page][k].default
            # (a pulldown's entry without what follows its name: "128k · 2.73 s · 0.366 Hz bins", "Hann (recommended)", "Auto: 10 ms, or two cycles")
            words = re.sub(r" \(recommended\)$|: .*$", "", x["words"].split(" · ")[0]) or "empty"
            ok = (not x["before"]["away"] and x["r"]["away"] and x["r"]["reset"] and x["after"] is False and x["now"] == d
                  and x["r"]["line"] in [f"Default {words}{unit} · Reset" for unit in ("", " dBV", " points")] + [f"Default {x['words']} · Reset"])
            if not ok:
                wrong.append((k, d, x))
    assert not wrong, "\n".join(map(str, wrong))
    tried = {k for _, away in AWAY[page] for k in away}
    assert met == RESETS[page]                              # (card by card)
    assert set().union(*met.values()) == tried              # (each setting that Reset card puts back was tried, in a state that shows it)


def test_no_reset_is_offered_where_the_app_would_refuse_the_default(an):
    """A burst is shorter than its period: with a burst of 2000 cycles the default period, 1000, is refused, and with a period of 5
    the default length, 10. The line names the default all the same; Reset card puts both back at once."""
    ctl, drive = an
    seen = {}
    for name, g in (("long", {"on": 2000, "period": 3000}), ("short", {"on": 2, "period": 5}), ("free", {"on": 20, "period": 500})):
        ctl.patch_settings({"gen": dict(g, signal="Burst")})
        seen[name] = drive("await go('gen'); return [own('gen.on'), own('gen.period')];")
        for k, x in zip(("on", "period"), seen[name]):
            try:
                ST.validate_patch(ctl.settings, {"gen": {k: ST.SCHEMA["gen"][k].default}})
                taken = True
            except ST.SettingsError:
                taken = False
            assert x["away"] and x["reset"] is taken, (name, k, x, taken)
    assert [x["line"] for x in seen["long"]] == ["Default 10 cycles · Reset", "Default 1000 cycles"], seen
    assert [x["line"] for x in seen["short"]] == ["Default 10 cycles", "Default 1000 cycles · Reset"], seen
    ctl.patch_settings({"gen": {"on": 2000, "period": 3000}})
    got = drive("await go('gen'); $$('#panels .panel-defaults').find((b) => /gen.period/.test(b.dataset.keys)).click(); await until(() => QA.settings().gen.period === 1000); return QA.settings().gen;")
    assert (got["on"], got["period"], got["signal"]) == (10, 1000, "Sine")


@pytest.mark.parametrize("page, away, name, hz", (("gen", "File", "Sine", 21600), ("gen", "Pink noise", "Sine", 21600), ("trend", "Listen", "Tone", 22800)))
def test_a_reset_takes_with_it_the_hidden_frequency_that_a_tone_may_not_have(an, page, away, name, hz):
    """A file, a noise and listening have no frequency, so 30000 Hz stays from a higher sample rate. The app refuses a tone there at 48 kHz:
    the reset of the signal, and Reset card, put the frequency at its default too, and the line says so."""
    ctl, drive = an
    label = {"gen": "Waveform", "trend": "Generator signal"}[page]
    go = """await go('%s'); const said = []; const toast = QA.toast; QA.toast = (t, ms) => { said.push(t); return toast(t, ms); }; const b = %%s, name = b.getAttribute('aria-label'), line = own('%s.signal').line, keys = b.dataset.keys || null;
      b.click(); await until(() => said.length); await QA.settled(); const G = QA.settings()['%s']; return { name, line, keys, signal: G.signal, freq: G.freq, said };""" % (page, page, page)
    row, card = "rowOf('%s.signal').querySelector('[data-act=\"setting-reset\"]')" % page, "$$('#panels .panel-defaults').find((x) => /%s.signal/.test(x.dataset.keys))" % page
    for freq, takes in ((30000, True), (hz, True), (hz - 1, False)):
        for button in (row, card):
            ctl.patch_settings({page: {"signal": away, "freq": freq}})
            if takes:
                with pytest.raises(ST.SettingsError):
                    ST.validate_patch(ctl.settings, {page: {"signal": name}})
            got = drive(go % button)
            assert got["line"] == f"Default {name}{' at 1000 Hz' if takes else ''} · Reset", got
            assert (got["signal"], got["freq"]) == (name, 1000 if takes else freq), got
            if button is row:
                assert got["name"] == f"Reset {label.lower()}{' and generator frequency' if takes else ''}", got
                assert got["said"] == [f"{label} and generator frequency were reset to the defaults. Undo brings them back." if takes else f"{label} was reset to the default. Undo brings it back."], got
            else:
                assert (f"{page}.freq" in got["keys"].split(",")) is takes, got


def test_a_default_in_dbrg_has_the_digits_it_needs(an):
    """−10 dBV against a reference of −3.14 dBV is −6.86 dBrG, and the field's usual digits would name −6.9."""
    ctl, drive = an
    ctl.patch_settings({"path": {"genUnit": "dBrG", "genRef": -3.14}, "gen": {"level": -20}, "wf": {"source": "The analyzer", "level": -20}})
    got = drive("const out = []; for (const p of ['gen', 'wf']) { await go(p); out.push(own(p + '.level').line); } return out;")
    assert got == ["Default −6.86 dBrG · Reset", "Default −10.0 dBV · Reset"]          # (Wow & flutter shows its level in dBV whatever the unit of the others)


def test_the_sequence_editor_offers_the_resets_that_the_page_does(an):
    ctl, drive = an
    got = drive("""const row = (k) => $('#creator [data-set="gen.' + k + '"], #creator [data-ck="gen.' + k + '"]').closest('.row'), line = (k) => { const l = row(k).querySelector('.own-line'); return l ? text(l) : null; };
      const step = (g) => open({ name: 'a', steps: [{ meas: 'gen', settings: { gen: g } }] }), out = {};
      await step({ signal: 'Burst', on: 2000, period: 3000 }); out.long = [line('on'), line('period')];
      await step({ signal: 'Burst', on: 2, period: 5 }); out.short = [line('on'), line('period')];
      const c = await step({ signal: 'File', file: '/a/tone.wav', freq: 30000, avg: 4 }); out.file = line('signal'); row('signal').querySelector('[data-act="creator-unset"]').click(); await still(); out.after = [line('signal'), plain(c.draft.steps[0].settings.gen), (C.checked() && QA.S.ui.creator.check.problems || []).filter((p) => /freq|signal/.test(p.key)).length];
      C.close(true); return out;""")
    assert got["long"] == ["Default 10 cycles · Reset", "Default 1000 cycles"] and got["short"] == ["Default 10 cycles", "Default 1000 cycles · Reset"], got
    assert got["file"] == "Default Sine at 1000 Hz · Reset" and got["after"][0] is None and got["after"][1] == {"file": "/a/tone.wav", "avg": 4} and got["after"][2] == 0, got


def test_the_level_of_wow_and_flutter_is_the_one_entered(an):
    ctl, drive = an
    ctl.patch_settings({"wf": {"source": "The analyzer", "level": -20.04}})
    got = drive("""await go('wf'); const page = $('#panels [data-set="wf.level"]').value; await open({ name: 'a', steps: [{ meas: 'wf', settings: { wf: { source: 'The analyzer', level: -20.04 } } }] });
      const step = $('#creator [data-set="wf.level"]').value; C.close(true); return [page, step];""")
    assert got == ["−20.04", "−20.04"]


# -- the text under a control and behind its (i) -------------------------------------------------------------------------------------------
STATES = {p: [ANALOGUE] + [{**ANALOGUE, p: s} for s, _ in AWAY[p] if s] for p in PAGES}


@pytest.mark.parametrize("W", (1440, 1280))
def test_an_explanation_is_one_line_and_the_i_does_not_say_it_again(an, W):
    """(an explanation that Level & distortion has too is that page's own matter)"""
    ctl, drive = an
    bad = []
    for page in PAGES:
        bad += drive("""const pg = '%s', bad = [], say = (x) => { if (bad.indexOf(x) < 0) bad.push(x); }; await go(pg);
          for (const s of %s) { const S = RULES.clone(QA.S.server.settings); Object.keys(s).forEach((g) => Object.assign(S[g], s[g])); RULES.draw(pg, S, true);
            $$('#panels [data-set^="' + pg + '."]').forEach((c) => { const r = c.closest('.row, .row-in'), e = r.querySelector(':scope > .hint.expl'), i = r.querySelector('.info[data-for]'); if (!e || !i) { say(c.dataset.set + (e ? '' : ' has no explanation') + (i ? '' : ' has no (i)')); return; }
              const lh = parseFloat(getComputedStyle(e).lineHeight), k = c.dataset.set.split('.')[1], shared = QA.termHint('thd', k) === QA.termHint(pg, k); if (!shared && box(e).height > lh * 1.5) say(c.dataset.set + ' takes two lines: ' + clean(e.textContent));
              i.scrollIntoView({ block: 'nearest' }); QA.openPop(i, 'click'); const ps = $$('#infoPop .pop-body p').map((p) => clean(p.textContent)); QA.closePop(false);
              const words = (t) => t.toLowerCase().replace(/[^a-z0-9 ]/g, ''), first = words(clean(e.textContent));
              if (!ps.length || ps[0] !== clean(e.textContent)) say(c.dataset.set + ': its (i) starts with something else');
              ps.slice(1).forEach((p) => { if (words(p).indexOf(first) === 0) say(c.dataset.set + ' says it twice: ' + p.slice(0, 80)); }); }); }
          return bad;""" % (page, json.dumps(STATES[page])), W)
    assert not bad, "\n".join(bad)


# -- the cards ------------------------------------------------------------------------------------------------------------------------------
SAY = {
    "wave": {"Generator": "The square or triangle wave that the outputs play, and its level.", "Averaging": "How many periods are averaged into the wave shown.", "Display": "Which part of the wave the graph shows."},
    "trend": {"Generator": "What the outputs play while the log runs, if anything.", "Sampling": "When samples are logged, and how each one is measured.", "Display": "Which of the logged results the graph shows."},
    "pop": {"Acquisition": "Press Run, then switch the device on or off during the recording.", "Display": "Which part of the recording the graph shows."},
    "gen": {"Generator": "The signal that the outputs play, and for how long.", "Generator outputs": "The outputs that play, and the phase and polarity of the right one.", "Analysis": "How the recording is analysed.",
            "Display": "How results and the graph are shown. Nothing is measured again."},
    "wf": {"Test signal": "The steady tone used to measure wow and flutter.", "Reading": "How the wow and flutter figure is worked out.", "Display": "How the graph shows the speed."},
}
SHARED = {"Signal source": "What plays the test signal: the analyzer, a DAC or something else.", "Analyzer input": "The largest signal that the inputs can take, and how they are wired.",
          "Bandwidth & weighting": "Which frequencies count in noise and distortion, and their weighting.", "Presets": "This page’s settings and limit, saved for use in any project."}
CARDS = {
    "wave": {"Generator": ["shape", "freq", "drive", "vpp"], "Analyzer input": ["range"], "Averaging": ["fft", "avg"], "Display": ["view"]},
    "trend": {"Signal source": [], "Generator": ["signal", "freq", "level"], "Sampling": ["by", "duration", "every", "fft", "range", "win"], "Bandwidth & weighting": ["band", "weight"], "Display": ["show"]},
    "pop": {"Acquisition": ["duration", "range"], "Display": ["view"]},
    "gen": {"Generator": ["signal", "freq", "level", "duration"], "Generator outputs": ["phaseR", "polR"], "Analyzer input": ["range"], "Bandwidth & weighting": ["band", "weight"],
            "Analysis": ["fft", "win", "avg", "fund"], "Display": ["units", "markers", "scopeMs", "trig", "fscale", "panes"]},
    "wf": {"Test signal": ["source", "carrier", "duration"], "Analyzer input": ["range"], "Reading": ["standard"], "Display": ["view"]},
}


def test_each_card_holds_what_its_sentence_says_and_no_row_repeats_its_title(an):
    ctl, drive = an
    for page in PAGES:
        got = drive("""await go('%s'); return $$('#panels .panel').map((p) => ({ title: clean(p.querySelector('.panel-fold b').textContent), say: text(p.querySelector('.card-say')), chip: text(p.querySelector('.panel-chip')),
          labels: Array.from(p.querySelectorAll('.row-label > span:first-child')).map((e) => clean(e.textContent)), keys: Array.from(new Set(Array.from(p.querySelectorAll('[data-set^="%s."]')).map((e) => e.dataset.set.split('.')[1]))) }));""" % (page, page))
        assert {x["title"]: x["keys"] for x in got if x["title"] != "Presets"} == CARDS[page], page
        assert {x["title"]: x["say"] for x in got} == {**{t: w for t, w in SHARED.items() if t in {x["title"] for x in got}}, **SAY[page]}, page
        for x in got:
            assert x["chip"] is None, (page, x)
            assert x["title"] not in x["labels"] or x["title"] == "Signal source", (page, x)          # (that card is the same on every page)
        where = {w: x["title"] for x in got for w in x["labels"]}
        if page in ("wave", "pop", "gen", "wf"):              # (how the inputs are wired stands beside their range)
            assert where["Analyzer input connections"] == where["Analyzer input range (dBV)"], (page, where)


# -- what is said of the present value ----------------------------------------------------------------------------------------------------------
LINES = """await go('gen'); const line = (d, k) => { const c = d.querySelector('[data-set="gen.' + k + '"]'), h = c && c.closest('.row').querySelector('.hint.warn, .hint.bad, .hint.fact:not(.own-line)'); return h ? clean(h.textContent) : null; };
  return %s.map((g) => { const S = RULES.clone(QA.S.server.settings); Object.assign(S.gen, g); const d = RULES.draw('gen', S, false); return { freq: line(d, 'freq'), f2: line(d, 'f2'), period: line(d, 'period') }; });"""


def test_signal_generator_says_what_the_engine_plays(an):
    """Over a grid, against the loop that the engine makes: the frequency; for a burst, how long it is on and how often it comes, a half
    sample a cycle and a length that is no whole number included; a wave with no harmonic below the top, which is silence; and the
    second tone, which half the sample rate folds back."""
    from app import gen as G
    ctl, drive = an
    freqs = ((1000, 131072), (7000, 4096), (20, 8192), (33.3, 65536), (3840, 131072), (7384.6, 8192), (13714.3, 8192), (21599.9, 16384), (21599.9, 4096), (17000, 16384))
    cases = [{"signal": s, "freq": f, "fft": n, "f2": 5000} for s in ("Sine", "Square", "Triangle", "Sawtooth", "Two tones", "Burst", "AM", "FM") for f, n in freqs]
    cases += [{"signal": "Burst", "freq": f, "on": on, "period": p} for f in (1000, 3840, 19200, 32) for on, p in ((10, 1000), (2.5, 5.5), (2, 5.9), (1, 2), (2.2, 2.7), (1.9, 3))]
    cases += [{"signal": "Two tones", "f2": f, "fft": n} for f, n in ((7000, 4096), (23000, 131072), (23999.9, 16384), (24000, 16384), (24003, 4096), (30000, 131072), (46000, 16384), (48000, 16384), (60000, 16384), (94000, 131072))]
    said = drive(LINES % json.dumps(cases))
    fs, wrong = int(ctl.settings["analyzer"]["rate"]), []
    assert fs == 48000
    for g, line in zip(cases, said):
        s = dict(ctl.settings["gen"], **{"fft": 131072, **g})
        left, _, hz, _ = G.build(s, fs, s["fft"], "LR")
        if not np.any(left):
            if not str(line["freq"]).startswith("⚠ Plays nothing. "):
                wrong.append((g, line, "silence"))
            continue
        got = re.fullmatch(r"Plays ([\d.]+) Hz", flat(line["freq"]))
        if not got or abs(float(got.group(1)) - hz) > (0.0006 if hz < 10 else 0.06):
            wrong.append((g, line, hz))
        if g["signal"] == "Burst":
            spc = round(fs / hz)
            cycles = len(left) // spc
            on = sum(bool(np.max(np.abs(left[i * spc:(i + 1) * spc])) > 0) for i in range(cycles))
            if on == cycles:
                ok = flat(line["period"]).startswith(f"⚠ Plays without a pause, because only whole cycles play: {on} in every {cycles}.")
            else:
                whole = s["on"] == int(s["on"]) and s["period"] == int(s["period"])
                m = re.fullmatch(r"(?:Plays (\d+) cycles? in (\d+): )?([\d.]+) ms on in every ([\d.]+) ms", flat(line["period"]))
                ok = bool(m) and (m.group(1) is None) is whole and (whole or (int(m.group(1)), int(m.group(2))) == (on, cycles)) and abs(float(m.group(3)) - 1000 * on * spc / fs) <= 0.0051 and abs(float(m.group(4)) - 1000 * len(left) / fs) <= 0.051
            if not ok:
                wrong.append((g, line, on, cycles, spc))
        if g["signal"] == "Two tones":
            sp = np.abs(np.fft.rfft(left))
            sp[int(round(hz * len(left) / fs))] = 0          # (the first tone, on its bin)
            second = float(np.argmax(sp)) * fs / len(left)
            m = re.match(r"(⚠ )?Plays ([\d.]+) Hz", flat(line["f2"]))
            if not m or abs(float(m.group(2)) - second) > 0.06 or ("half the sample rate" in line["f2"]) is not (G.played_f2_hz(s, fs, s["fft"]) > fs / 2):
                wrong.append((g, line, second))
    assert not wrong, "\n".join(map(str, wrong))


def test_what_signal_generator_says_in_the_cases_that_it_had_wrong(an):
    ctl, drive = an
    got = drive(LINES % json.dumps([{"signal": "Burst", "freq": 3840}, {"signal": "Burst", "on": 2.5, "period": 5.5}, {"signal": "Burst", "on": 2.2, "period": 2.7}, {"signal": "Square", "freq": 21599.9, "fft": 16384},
                                    {"signal": "Two tones", "f2": 30000, "fft": 131072}, {"signal": "Two tones", "f2": 21, "fft": 4096}, {"signal": "Burst", "on": 5, "period": 5}]))
    assert [flat(got[0]["freq"]), flat(got[0]["period"])] == ["Plays 4000.0 Hz", "2.50 ms on in every 250.0 ms"]
    assert flat(got[1]["period"]) == "Plays 2 cycles in 5: 2.00 ms on in every 5.0 ms"
    assert flat(got[2]["period"]) == "⚠ Plays without a pause, because only whole cycles play: 2 in every 2. Enter a longer period."
    assert flat(got[3]["freq"]) == "⚠ Plays nothing. A square wave is made only of frequencies below 21600 Hz, and the nearest frequency that fits the FFT block is 21600.6 Hz. Enter a lower frequency."
    assert flat(got[4]["f2"]) == "⚠ Plays 18000.4 Hz. The frequency entered is above half the sample rate, 24000 Hz, so the tone folds back below it. Enter a lower frequency."
    assert flat(got[5]["f2"]) == "⚠ Plays 23.44 Hz, because a tone plays on a bin of the FFT block, and the bins are 11.719 Hz apart. A larger FFT size brings it nearer."
    assert flat(got[6]["period"]) == "✗ Not longer than Burst length, so there is no pause between the bursts. Enter more cycles."


def test_no_line_gives_the_path_of_the_file_played(an):
    """The field shows the path that was typed; what the run had, what the next run has and the list of changes name the file, and two
    files of one name from the folder on in which they differ."""
    ctl, drive = an
    got = drive("""await go('gen'); const S = plain(QA.S.server.settings), ch = QA.S.server.changes, keep = [QA.S.server.settings, QA.S.server.changes], out = [];
      for (const [was, now] of [['/Users/somebody/Music/old.wav', '/Users/somebody/Music/new.wav'], ['/A/tone.wav', '/B/tone.wav'], ['/Users/somebody/A/x/tone.wav', '/Users/somebody/B/x/tone.wav'], ['tone.wav', '/B/tone.wav']]) {
        Object.assign(S.gen, { signal: 'File', file: now }); QA.S.server.settings = S;
        const it = { group: 'gen', key: 'file', label: 'File', was, recorded: true, used: true }; QA.S.server.changes = Object.assign({}, ch, { gen: { run: [it], analysis: [], applied: [] } });
        try { const d = document.createElement('div'); d.innerHTML = QA.panels('gen'); const r = d.querySelector('[data-set="gen.file"]').closest('.row'); out.push({ line: clean(r.querySelector('.was-text').textContent), undo: r.querySelector('.was-undo').getAttribute('aria-label'), text: clean(d.textContent), typed: d.querySelector('[data-set="gen.file"]').value, words: QA.valueWords('gen', 'file', was) }); }
        finally { [QA.S.server.settings, QA.S.server.changes] = keep; } }
      return out;""")
    assert [x["line"] for x in got] == ["This run “old.wav” → next run “new.wav”", "This run “A/tone.wav” → next run “B/tone.wav”", "This run “A/x/tone.wav” → next run “B/x/tone.wav”", "This run “tone.wav” → next run “B/tone.wav”"], got
    assert [x["undo"] for x in got[:2]] == ["Undo File: put back “old.wav”", "Undo File: put back “A/tone.wav”"], got
    assert got[0]["typed"] == "/Users/somebody/Music/new.wav" and not any("/Users/" in x["text"] or "somebody" in x["text"] for x in got) and [x["words"] for x in got] == ["“old.wav”"] + ["“tone.wav”"] * 3, got


def test_a_level_is_written_one_way_on_every_page(an):
    ctl, drive = an
    ctl.patch_settings({"wf": {"source": "The analyzer"}})
    assert drive("const out = []; for (const p of ['trend', 'gen', 'wf']) { await go(p); out.push(at(p + '.level').value); } return out;") == ["−10.0"] * 3


# -- what the (i) and the Guide say is what the program does --------------------------------------------------------------------------------------
def said(topic, *keys):
    t = T.HELP[topic]
    return flat(" ".join([t["settings"][k] for k in keys] if keys else t["paras"]))


def choice_line(key, name):
    (e,) = [x for x in T.TERMS["choiceLines"] if key in x["of"]]
    return e["lines"][name]


def test_data_logging_says_for_each_trigger_mode_what_it_does():
    from app import trend as TR
    # Frequency: within two bins of the generator's, a stronger tone elsewhere or not; listening, the largest tone in the band
    fs, n = 48000, 32768
    t = np.arange(n) / fs
    f0 = 683 * fs / n
    x = 0.1 * np.sin(2 * np.pi * f0 * t) + 1.0 * np.sin(2 * np.pi * 4096 * fs / n * t)
    read = lambda f: TR._read(x, fs, f, 20.0, 20000.0, "hann", "none")["hz"]      # noqa: E731
    assert abs(read(f0) - f0) < 1 and abs(read(None) - 6000) < 1
    assert "with Tone, the frequency of the tone found within two FFT bins of the generator’s frequency, even if there is a stronger tone elsewhere in the band. With Off (listen only), it is that of the largest tone in the band" in said("trend_show")
    assert choice_line("trend.show", "Frequency") == "The frequency of the generator’s tone or, with Off (listen only), of the largest tone in the band."
    # (every block of the interval, timed; one block and silence between readings, by hand; a capture each, from a DAC)
    timed, manual = "With Trigger mode Timed, every block is analysed, and each logged sample combines the blocks of its interval.", "With Manual, each reading is one block"
    assert said("fft", "trend.fft").startswith(f"{timed} {manual}.") and manual in said("fft") and manual in said("trend")
    assert "With Manual, the outputs are silent between readings." in said("trend", "trend.signal") and "the outputs are silent between readings" in said("trend")
    assert "Every block logs one sample for each block, which lasts as long as the FFT size divided by the sample rate." in said("trend_time", "trend.every")
    for text in (said("trend"), said("trend_time", "trend.every")):
        assert "When a DAC plays, each logged sample is a separate capture." in text


def test_wow_and_flutter_says_what_each_standard_reads_of_a_known_flutter():
    from app import engine as E
    from app import flutter as F
    fs, got = 48000, {}
    for std, how in (("IEC/DIN", "2σ (95th percentile)"), ("Unweighted", "Highest peak"), ("NAB", "2σ (95th percentile)"), ("JIS", "2σ (95th percentile)"), ("IEC/DIN", "2 × standard deviation"), ("Unweighted", "2 × standard deviation")):
        s = ST.defaults()
        s["wf"].update(source="The analyzer", depth=1.0, rate=4.0, standard=std, peak=how)
        x = np.tile(F.test_tone(fs, 3150.0, -10.0, 4.0, 1.0), 5).astype(np.float32)
        raw = E.Raw("wf", fs, {"L": x, "R": x}, {"carrier": 3150.0, "plays": True, "depth": 1.0, "rate": 4.0, "duration": 10.0})
        got[(std, how[:4])] = F.analyse(raw, s)["channels"]["L"]["reading"]
    assert [round(v, 2) for v in got.values()] == [1.0, 1.0, 0.71, 0.71, 1.41, 1.41], got
    whole = said("wf_source")
    assert "At a rate of 4 Hz, IEC/DIN shows the depth as entered. NAB and JIS show 0.707 times the depth" in whole and "A depth of 1 % then reads about 0.707 %." in whole
    assert "If Peak detector is set to 2 × standard deviation, IEC/DIN and Unweighted show 1.41 times the depth." in whole
    row = said("wf_source", "wf.depth")
    assert "IEC/DIN and Unweighted show this depth, or 1.41 times it if Peak detector is set to 2 × standard deviation. NAB and JIS show 0.707 times the depth" in row
    # (the weighting is 0 dB at 4 Hz and lower at every other rate offered; unweighted, about the same at each)
    others = [r for r in ST.SCHEMA["wf"]["rate"].choices if r != 4.0]
    assert all(F.weighting_db(np.array([r]))[0] < -0.5 for r in others) and all(abs(F.unweighted_gain(r) - 1) < 0.01 for r in others)
    assert "lower at every other rate" in said("wf_source", "wf.rate") and "about the same at every rate" in said("wf_source", "wf.rate")


def test_square_and_triangle_says_the_largest_level_that_the_app_takes_and_what_the_stimulus_is_scaled_by():
    s = ST.defaults()
    assert ST.validate_patch(s, {"wave": {"vpp": 2.828}})["wave"]["vpp"] == 2.828
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(s, {"wave": {"vpp": 2.83}})
    for text in (said("wave_level", "wave.vpp"), said("wave_level")):
        assert "at most 2.828 V peak to peak" in text and "2.83" not in text
    assert "The gain of a square is that of the step between its flat tops, and the gain of a triangle that of its peak-to-peak voltage." in said("wave_view")      # (app/wave.py analyse, stimScale)


# -- the warnings of these pages, in ordinary English and with their cause -----------------------------------------------------------------------
def test_the_warnings_say_what_is_wrong_and_what_to_do(an):
    ctl, drive = an
    dsd = {"session": {"dut": "none"}, "dac": {"source": "Test files", "format": "DSD", "player": "I play them"}}
    cases = [("wave", {"wave": {"drive": "Output volts"}}, "drive"), ("wave", {"wave": {"drive": "Output volts", "outVpp": 60}}, "outVpp"), ("wave", {"wave": {"drive": "Output volts", "outVpp": 100, "shape": "Triangle"}}, "outVpp"),
             ("gen", {"gen": {"signal": "File"}}, "file"), ("gen", {"gen": {"signal": "AM", "modHz": 1, "fft": 4096}}, "modHz"),
             ("trend", {"trend": {"every": 1, "fft": 131072}}, "every"), ("trend", {"trend": {"duration": 86400, "fft": 8192}}, "duration"), ("trend", dsd, "duration"),
             ("pop", {}, "range"), ("wf", {}, "duration")]
    got = drive("""const out = [], real = QA.S.server.dac; for (const [p, set, k] of %s) { await go(p); const S = RULES.clone(QA.S.server.settings); Object.keys(set).forEach((g) => Object.assign(S[g], set[g])); QA.S.server.dac = Object.assign({}, real, { plan: {} });
      try { const d = RULES.draw(p, S, false), r = d.querySelector('[data-set="' + p + '.' + k + '"]').closest('.row'); out.push(Array.from(r.querySelectorAll('.hint.warn, .hint.bad, .hint.fact:not(.own-line)')).map((e) => clean(e.textContent)).join(' ')); if (p === 'pop') out.push(Array.from(d.querySelectorAll('.row')).map((x) => clean(x.textContent)).filter((x) => /^Generator/.test(x)).join('|')); } finally { QA.S.server.dac = real; } } return out;""" % json.dumps(cases))
    assert [flat(x) for x in got] == [
        "⚠ A sine probe first measures the device’s gain, and the generator is set from it. The step between the flat tops comes close to this voltage, and overshoot and sag add to it.",
        "✗ 60 V peak to peak at the device’s output puts about 30.0 V peak on the inputs. The overshoot of a square wave, allowed for at 30 % of the step, could take the peak above 40 V, the limit for the inputs.",
        "✗ 100 V peak to peak at the device’s output puts about 50.0 V peak on the inputs, above their limit of 40 V.",
        "⚠ Choose a WAV file, or type its path.",
        "⚠ Plays 11.7 Hz, because the modulation makes a whole number of cycles in the FFT block, in steps of 11.719 Hz. A larger FFT size brings it nearer.",
        "⚠ One block takes 2.73 s, longer than this interval, so every block is logged.",
        "✗ 24:00:00 · More than 20 000 logged samples, the most that a run can hold. Enter a shorter duration, or choose a longer Logging interval or a larger FFT size.",
        "⚠ 1:00 · A DAC playing DSD cannot be logged, because Data logging has only PCM test signals. Choose PCM on the DAC page.",
        "⚠ This range goes up to ±178 V, but the inputs take no more than ±40 V (peak, DC included). For a larger signal, put a divider before the inputs. ⚠ The range cannot change during the run, because the pop comes only once. Start at +42 dBV, and choose a lower range if the pop is small.",
        "GeneratorOff",
        "Ten seconds or more is best, and 7 s is the minimum. A platter at 33⅓ rpm turns once in 1.8 s."]
