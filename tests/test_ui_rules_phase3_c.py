"""Square & triangle response, Data logging, Switching transients, Signal generator and Wow & flutter in the arrangement of Level &
distortion (docs/ui-rules.md, rules 1 to 3 and 6), in a rendering browser (tests/browser.py):

- every setting that a card's Reset card puts back is marked while it is away from its default, and the default that its line
  names is the value that Reset puts in, as the control writes it; where the app would refuse the default, no Reset is offered;
- each explanation is one line at 1440 and at 1280 px, and the (i) goes on from it and never says it again;
- the cards, what each holds, and no row that repeats the title of its card;
- the frequency that Signal generator says it plays is the one that the engine plays; no line gives the path of a file."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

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
const written = (gk) => { const c = at(gk); if (c.tagName === 'SELECT') return clean(c.selectedOptions[0].textContent); if (c.tagName === 'INPUT') { const u = c.parentNode.querySelector('span'); return clean(c.value + ' ' + (u ? u.textContent : '')); } return clean(c.querySelector('button.on').textContent); };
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
    met, wrong = set(), []
    for state, away in AWAY[page]:
        default(ctl)
        ctl.patch_settings({page: state})
        got = drive("""await go('%s'); const G = '%s', away = %s, out = { keys: $$('#panels .panel-defaults').map((b) => b.dataset.keys.split(',')).flat(), rows: {} };
          for (const k of Object.keys(away)) { const gk = G + '.' + k, base = plain(QA.settings()[G]), was = QA.S.schema.groups[G][k].default, words = written(gk), before = own(gk);
            await QA.set(G, k, away[k]); await until(() => JSON.stringify(QA.settings()[G][k]) === JSON.stringify(away[k])); QA.renderNow(); const r = own(gk), n = QA.toastLog ? QA.toastLog.length : 0;
            const b = rowOf(gk).querySelector('[data-act="setting-reset"]'); if (b) { b.click(); await until(() => JSON.stringify(QA.settings()[G][k]) === JSON.stringify(was)); QA.renderNow(); }
            out.rows[k] = { words, before, r, after: b ? own(gk).away : null, now: QA.settings()[G][k] }; await QA.setMany({ [G]: base }, G, k, base[k]); await until(() => JSON.stringify(QA.settings()[G]) === JSON.stringify(base)); QA.renderNow(); }
          return out;""" % (page, page, json.dumps(away)))
        met |= {k.split(".")[1] for k in got["keys"]}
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
    assert met == tried, (met ^ tried)                      # (each setting that Reset card puts back was tried, in a state that shows it)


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
            $$('#panels [data-set^="' + pg + '."]').forEach((c) => { const r = c.closest('.row, .row-in'), e = r.querySelector(':scope > .hint.expl'), i = r.querySelector('.info[data-for]'); if (!e || !i) return;
              const lh = parseFloat(getComputedStyle(e).lineHeight), k = c.dataset.set.split('.')[1], shared = QA.termHint('thd', k) === QA.termHint(pg, k); if (!shared && box(e).height > lh * 1.5) say(c.dataset.set + ' takes two lines: ' + clean(e.textContent));
              i.scrollIntoView({ block: 'nearest' }); QA.openPop(i, 'click'); const ps = $$('#infoPop .pop-body p').map((p) => clean(p.textContent)); QA.closePop(false);
              const words = (t) => t.toLowerCase().replace(/[^a-z0-9 ]/g, ''), first = words(clean(e.textContent));
              if (!ps.length || ps[0] !== clean(e.textContent)) say(c.dataset.set + ': its (i) starts with something else');
              ps.slice(1).forEach((p) => { if (words(p).indexOf(first) === 0) say(c.dataset.set + ' says it twice: ' + p.slice(0, 80)); }); }); }
          return bad;""" % (page, json.dumps(STATES[page])), W)
    assert not bad, "\n".join(bad)


# -- the cards ------------------------------------------------------------------------------------------------------------------------------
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
        for x in got:
            assert x["say"] and len(x["say"]) <= 80 and x["chip"] is None, (page, x)
            assert x["title"] not in x["labels"] or x["title"] == "Signal source", (page, x)          # (that card is the same on every page)
        where = {w: x["title"] for x in got for w in x["labels"]}
        if page in ("wave", "pop", "gen", "wf"):              # (how the inputs are wired stands beside their range)
            assert where["Analyzer input connections"] == where["Analyzer input range (dBV)"], (page, where)


# -- what is said of the present value ----------------------------------------------------------------------------------------------------------
def test_signal_generator_gives_the_frequency_that_the_engine_plays(an):
    from app import gen as G
    ctl, drive = an
    cases = [{"signal": s, "freq": f, "fft": n} for s in ("Sine", "Square", "Two tones", "Burst", "AM", "FM") for f, n in ((1000, 131072), (7000, 4096), (20, 8192), (33.3, 65536))]
    said = drive("""await go('gen'); return %s.map((g) => { const S = RULES.clone(QA.S.server.settings); Object.assign(S.gen, g); return clean(RULES.draw('gen', S, false).querySelector('[data-set="gen.freq"]').closest('.row').querySelector('.hint.fact:not(.own-line)').textContent); });""" % json.dumps(cases))
    fs = int(ctl.settings["analyzer"]["rate"])
    for g, line in zip(cases, said):
        hz = G.build(dict(ctl.settings["gen"], **g), fs, g["fft"], "LR")[2]
        figure = float(re.fullmatch(r"Plays ([\d.]+) Hz", flat(line)).group(1))
        assert abs(figure - hz) <= (0.0006 if hz < 10 else 0.06), (g, line, hz)


def test_no_line_gives_the_path_of_the_file_played(an):
    """The field shows the path that was typed; what the run had, what the next run has and the list of changes name the file."""
    ctl, drive = an
    got = drive("""await go('gen'); const S = plain(QA.S.server.settings), ch = QA.S.server.changes; Object.assign(S.gen, { signal: 'File', file: '/Users/somebody/Music/new.wav' });
      const it = { group: 'gen', key: 'file', label: 'File', was: '/Users/somebody/Music/old.wav', recorded: true, used: true };
      const keep = [QA.S.server.settings, QA.S.server.changes]; QA.S.server.settings = S; QA.S.server.changes = Object.assign({}, ch, { gen: { run: [it], analysis: [], applied: [] } });
      try { const d = document.createElement('div'); d.innerHTML = QA.panels('gen'); return { text: clean(d.textContent), typed: d.querySelector('[data-set="gen.file"]').value, words: QA.valueWords('gen', 'file', it.was) }; } finally { [QA.S.server.settings, QA.S.server.changes] = keep; }""")
    assert got["typed"] == "/Users/somebody/Music/new.wav" and "/Users/" not in got["text"] and got["words"] == "“old.wav”", got


def test_a_level_is_written_one_way_on_every_page(an):
    ctl, drive = an
    ctl.patch_settings({"wf": {"source": "The analyzer"}})
    assert drive("const out = []; for (const p of ['trend', 'gen', 'wf']) { await go(p); out.push(at(p + '.level').value); } return out;") == ["−10.0"] * 3
