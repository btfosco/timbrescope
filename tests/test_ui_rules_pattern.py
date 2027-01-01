"""The sequence editor and Level & distortion in the arrangement that the other pages follow (docs/ui-rules.md, rules 1 and 6
to 9), in a rendering browser (tests/browser.py) at 1440 and 1280 px, and what the new controls do:

- the editor's header, the step's header, the two stacks of cards, Before the step runs, Pass or fail, From project, the
  settings that take the project's value;
- the two marks on a row, blue for a setting away from its default and amber for one changed since the run on show;
- the names of the resets and the list of modified settings;
- a click on Reset, Use project, Reset step and Reset all changes the sequence as the control it replaced did in 0.58.0, and a
  sequence built by the same edits is saved byte for byte as 0.58.0 saved it (tests/fixtures/sequence_saved_0_58_0.json, made with
  that version's code by this file: SEQUENCE_SAVED_OUT=file writes what it is now)."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import recipes as RC  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sequence_saved_0_58_0.json"
STILL = """const until = async (f) => { for (let i = 0; i < 400; i++) { const x = f(); if (x) return x; await new Promise((r) => setTimeout(r, 25)); } throw new Error('never: ' + f); };
const $ = (s) => document.querySelector(s), $$ = (s) => Array.from(document.querySelectorAll(s)), C = QA.creator, plain = (x) => JSON.parse(JSON.stringify(x));
// (the editor is not drawn again under a field that has the keyboard)
const still = async () => { if (document.activeElement) document.activeElement.blur(); await until(() => QA.creator.checked()); QA.renderNow(); }, clean = (t) => String(t || '').replace(/\\s+/g, ' ').trim(), box = (e) => e.getBoundingClientRect();
const shown = (e) => !!e && e.getClientRects().length > 0, text = (s) => { const e = typeof s === 'string' ? $(s) : s; return e ? clean(e.innerText) : null; };
const click = async (s) => { QA.renderNow(); const e = await until(() => $(s)); e.click(); QA.render(); QA.renderNow(); await new Promise((r) => setTimeout(r, 0)); QA.renderNow(); };
const open = async (draft, i) => { if (QA.S.ui.creator) C.close(true); const c = C.openImport(draft, null, 'a.json'); c.open = i || 0; await still(); return c; };
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("pattern"), "an")
    start = {g: {k: v for k, v in ctl.settings[g].items()} for g in ("thd", "dac", "limits", "session", "path")}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def drive(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + STILL + js + " })()"}], timeout=300)[0]
        yield ctl, drive, start
    ctl.shutdown()
    srv.stop()


@pytest.fixture
def an(served):
    ctl, drive, start = served
    ctl.patch_settings(start)
    yield ctl, drive
    ctl.patch_settings(start)


def dac(ctl, **more):
    ctl.patch_settings({"dac": dict({"source": "Test files", "player": "This computer", "format": "PCM", "rate": 96000, "bits": 24, "capture": 192000}, **more)})


def seq(*steps, **more):
    return dict({"name": "Check", "steps": [dict({"name": "", "settings": {}}, **s) for s in steps]}, **more)


BOTH = pytest.mark.parametrize("W", (1440, 1280))


# -- the header -------------------------------------------------------------------------------------------------------------------------
@BOTH
def test_the_editor_s_header_says_the_state_and_no_path(an, W):
    """Draft while never saved, Unsaved once a saved one is changed, neither while it is as saved; Reveal in Finder, for a saved one,
    sends the file's place; one filled button that can be pressed: Save the sequence, and while the name's question stands, that
    question's Change the name (the header behind it, its Save as it was, can't be pressed)."""
    ctl, drive = an
    rid = ctl.save_recipe(seq({"meas": "thd"}, name="Header"), if_exists="replace")["id"]
    got = drive("""const head = () => { QA.renderNow(); return { badge: text('#creator .cr-badge'), words: text('#creator .cr-top'), link: ($('#creator .cr-top [data-act="reveal"]') || { dataset: {} }).dataset.path || null, primary: $$('#creator .primary').filter((e) => !e.closest('[inert]')).map(text), top: $$('#creator .cr-top .primary').map(text),
          h: Math.round(box($('#creator .cr-top')).height), path: /\\/[A-Za-z]+\\/|\\.json/.test($('#creator .cr-top').innerText) }; };
      const out = []; await C.open({}); await still(); out.push(head()); await C.open({ from: '%s' }); await still(); out.push(head());
      const c = await C.open({ edit: '%s' }); await still(); out.push(head()); C.write(0, 'thd', 'freq', '2k'); await still(); out.push(head()); C.unset(0, 'thd', 'freq'); await still(); out.push(head());
      await C.open({}); QA.S.ui.creator.draft.name = 'Header'; C.changed(); await still(); await C.save(); out.push(Object.assign(head(), { ask: text('#creator .cr-ask') })); C.close(true); return out;""" % (rid, rid), W)
    new, copy, kept, changed, again, asked = got
    assert [x["badge"] for x in got] == ["Draft", "Draft", None, "Unsaved", None, "Draft"]
    assert all(not x["path"] and x["top"] == ["Save the sequence"] and x["h"] < 62 for x in got), got
    assert [x["primary"] for x in got] == [["Save the sequence"]] * 5 + [["Change the name"]], got
    assert [bool(x["link"]) for x in got] == [False, False, True, True, True, False] and kept["link"] == str(Path(ctl.recipe_folder()) / f"{rid}.json")
    assert "Reveal in Finder" in kept["words"] and "Overwrite it" in asked["ask"]


@BOTH
def test_the_step_s_header_is_one_row(an, W):
    ctl, drive = an
    got = drive("""const out = []; for (const m of QA.MEAS.filter((x) => x !== 'imp').concat('rest')) { const c = await open({ name: 'a', steps: [{ meas: 'thd' }, m === 'rest' ? { meas: 'rest', seconds: 60, name: 'A rest with quite a long name of its own' } : { meas: m, name: 'A step with quite a long name of its own' }, { meas: 'thd' }] }, 1);
        const h = $('#creator .cr-stephead'), k = Array.from(h.children).filter(shown), r = k.map(box), H = box(h);
        out.push({ m, words: k.map((e) => e.matches('select, .field') ? e.tagName : text(e)), rows: Array.from(new Set(r.map((x) => Math.round((x.top + x.bottom) / 20)))).length, over: r.some((x, i) => i && x.top < r[i - 1].bottom && x.left < r[i - 1].right - 0.5),
          cut: k.some((e, i) => r[i].right > H.right + 0.5 || e.scrollWidth > e.clientWidth + 1) }); } C.close(true); return out;""", W)
    for x in got:
        assert x["words"] == ["Step 2 of 3", "Timed rest" if x["m"] == "rest" else "SELECT", "SPAN" if x["m"] == "rest" else "SPAN", "↑", "↓", "Duplicate", "Remove"], x
        assert x["rows"] == 1 if W == 1440 else x["rows"] <= 2, x
        assert not x["over"] and not x["cut"], x


# -- the cards --------------------------------------------------------------------------------------------------------------------------
STACKS = """const read = () => { const P = $('#creator .cr-panels'), S = $$('#creator .cr-stack'), from = $('#creator .cr-from'), cards = $$('#creator .cr-stack > .panel');
  const m = $('#creator .cr-main'), over = (a, b) => a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5 && a.left < b.right - 0.5 && b.left < a.right - 0.5;
  const top = Array.from(m.children).filter(shown).map(box), rects = cards.map(box);
  return { stacks: S.map((s) => Array.from(s.children).map((p) => clean(p.querySelector('.panel-fold b').textContent))), narrow: cards.filter((p) => box(p).width < 350).length,
    empty: cards.filter((p) => !p.querySelector('[data-set], .field')).map((p) => text(p).slice(0, 40)), holes: S.map((s) => Array.from(s.children).slice(1).map((p, i) => Math.round(box(p).top - box(s.children[i]).bottom))).flat().filter((x) => x !== 12),
    level: S.length < 2 || Math.abs(box(S[0]).top - box(S[1]).top) < 1, starts: S.map((s) => Array.from(new Set($$('#creator .cr-stack:nth-child(' + (S.indexOf(s) + 1) + ') .row[data-fit="1"] > :nth-child(2)').map((e) => Math.round(box(e).left))))),
    overlaps: rects.some((a, i) => rects.some((b, j) => j > i && over(a, b))) || top.some((a, i) => i && a.top < top[i - 1].bottom - 0.5), right: Math.max(...rects.map((r) => r.right)) <= box(m).right + 0.5, spans: !from || box(from).width > box(P).width - 1,
    facts: $$('#creator .cr-from .cr-fact').map((e) => [e.dataset.fact, clean(e.querySelector('dt').innerText), clean(e.querySelector('dd').innerText)]), pills: $$('#creator .cr-from .tag, #creator .cr-panels .tag').length }; };
"""
# (the cards of a measurement that stand at the left with them, so that the two stacks are near one height: panels.js, BESIDE)
BESIDE = {"thd": {"Analyzer input", "Bandwidth & weighting", "Other settings"}, "noise": {"Analyzer input", "Bandwidth & weighting", "Display"}, "tvf": {"Bandwidth & weighting"}, "tvl": {"Other settings"},
          "trend": {"Bandwidth & weighting"}, "maxout": {"Bandwidth & weighting"}, "gen": {"Analyzer input", "Bandwidth & weighting"}, "pop": {"Acquisition"}, "wf": {"Analyzer input"}}
LEFT = {"Signal source", "Format", "Generator", "Generator outputs", "Sweep", "Search", "Loads", "Series resistor", "Test signal", "Test", "Offsets", "Offsets and the tone", "Tone frequency", "Test file"}


@BOTH
@pytest.mark.parametrize("source", ("the generator", "a DAC"))
def test_the_cards_stand_in_two_stacks_and_none_is_empty(an, W, source):
    ctl, drive = an
    if source == "a DAC":
        dac(ctl)
    got = drive(STACKS + """const out = {}; for (const m of QA.MEAS.filter((x) => x !== 'imp')) { await open({ name: 'a', steps: [{ meas: m, settings: {} }] }); out[m] = read(); } C.close(true); return out;""", W)
    for m, x in got.items():
        assert 1 <= len(x["stacks"]) <= 2 and not x["empty"] and x["narrow"] == 0 and not x["holes"] and x["level"], (m, x)
        assert not x["overlaps"] and x["right"] and x["spans"] and x["pills"] == 0, (m, x)
        # (played and its format at the left, with the cards that keep them company; the rest at the right)
        if len(x["stacks"]) == 2:
            left = LEFT | BESIDE.get(m, set())
            assert set(x["stacks"][0]) <= left and not set(x["stacks"][1]) & left, (m, x["stacks"])
        # (every control that stands beside its label starts at one line in its stack)
        assert all(len(s) <= 1 for s in x["starts"]), (m, x["starts"])
    assert got["thd"]["stacks"][0][-4:] == ["Generator", "Analyzer input", "Bandwidth & weighting", "Other settings"] and "Analysis" in got["thd"]["stacks"][1], got["thd"]


@BOTH
def test_a_narrow_editor_has_one_stack(an, W):
    ctl, drive = an
    got = drive(STACKS + "await open({ name: 'a', steps: [{ meas: 'thd' }] }); $('#creator .cr-main').style.width = '700px'; const S = $$('#creator .cr-stack').map(box); C.close(true); return [S[0].left === S[1].left, S[1].top > S[0].bottom, S[0].width];", W)
    assert got == [True, True, 700]


# -- what comes from the project --------------------------------------------------------------------------------------------------------
def test_every_setting_that_a_step_can_t_change_is_a_line_of_the_block(an):
    """For each measurement: the settings that the program refuses in a step, where the step uses them, and how the bench is
    wired and what is on it; each with the project's value, and no control anywhere."""
    ctl, drive = an
    ctl.patch_settings({"noise": {"mains": 50}, "fr": {"corr": "On", "corrOn": "IN L"}})
    run = STACKS + "const out = {}; for (const m of QA.MEAS.filter((x) => x !== 'imp')) { await open({ name: 'a', steps: [{ meas: m, settings: {} }] }); out[m] = read().facts; } C.close(true); return out;"
    a = {m: {k: v for k, _, v in x} for m, x in drive(run).items()}
    dac(ctl, formats="44.1k/16, 48k/24", source="Audio device")
    d = {m: {k: v for k, _, v in x} for m, x in drive(run).items()}
    for m in a:
        assert {f"{m}.{k}" for k in RC.NOT_IN_STEPS.get(m, ()) if m != "dac"} <= set(a[m]), (m, a[m])
        assert {"path.mode", "session.dut"} <= set(a[m]) and a[m]["path.mode"] == "Balanced", (m, a[m])
        runs_dac = m in ST.DAC_CAPABLE + ST.DAC_ONLY
        # (Player conversion only where a person plays the files: the next test)
        assert ({f"dac.{k}" for k in RC.NOT_IN_STEPS["dac"] if k != "conversion"} <= set(d[m])) is runs_dac and "dac.conversion" not in d[m], (m, d[m])
        assert ("analyzer.rate" in d[m]) is not runs_dac, (m, d[m])
        assert ("dac.source" in d[m]) is (runs_dac and m != "dac"), (m, d[m])
    assert a["noise"]["noise.mains"] == "50 Hz" and a["fr"]["fr.corr"] == "On" and a["fr"]["fr.corrOn"] == "IN L" and a["thd"]["session.dut"].startswith("DUT · ")
    assert d["thd"]["dac.formats"] == "44.1k/16, 48k/24" and d["thd"]["dac.source"] == "Audio device" and a["thd"]["dac.source"] == "Generator" and a["thd"]["analyzer.rate"] == "48 kHz"


@BOTH
def test_what_the_player_converts_is_a_line_of_the_block_and_never_a_control(an, W):
    """In a DAC check step as in any other that runs with a DAC, where a person plays the files and the project states a
    conversion; elsewhere no line."""
    ctl, drive = an
    run = STACKS + """const out = {}; for (const [n, m, own] of [['dac', 'dac', {}], ['thd', 'thd', {}], ['mine', 'dac', { dac: { player: 'I play them' } }]]) {
        await open({ name: 'a', steps: [{ meas: m, settings: own }] });
        out[n] = [read().facts.filter((x) => x[0] === 'dac.conversion'), $$('#creator [data-set="dac.conversion"]').length, $$('#creator select[data-set="dac.player"]').length]; }
      C.close(true); return out;"""
    line, converts = [["dac.conversion", "Player conversion", "Resampled or converted"]], "Resampled or converted"
    for more, want in (({"player": "I play them", "conversion": converts}, {"dac": line, "thd": line, "mine": line}),
                       ({"player": "I play them", "conversion": "None"}, {"dac": [], "thd": [], "mine": []}),
                       # (a step that states itself who plays the files: the project's conversion is in force there)
                       ({"player": "This computer", "conversion": converts}, {"dac": [], "thd": [], "mine": line}),
                       ({"source": "Audio device", "player": "I play them", "conversion": converts}, {"dac": [], "thd": [], "mine": []})):
        dac(ctl, **more)
        got = drive(run, W)
        assert {n: x[0] for n, x in got.items()} == want and not any(x[1] for x in got.values()), (more, got)
        # (who plays the files is a pulldown of a DAC check step, and of any step that states it)
        assert [got[n][2] for n in ("dac", "thd", "mine")] == [0 if "source" in more else 1, 0, 1], (more, got)


PROJECT = """const read = (gk) => { const e = $$('#creator .cr-panels select[data-set="' + gk + '"]')[0]; if (!e) return null; const r = e.closest('.row'), l = r.querySelector('.own-line');
  return { options: Array.from(e.options).map((o) => [o.value, o.textContent]), at: e.value, line: l && clean(l.innerText), away: r.classList.contains('away'), link: l && l.querySelector('button').dataset.act, typed: !!r.querySelector('input'), by: clean((r.querySelector('.hint.fact:not(.own-line)') || {}).innerText) }; };
const choose = async (gk, v) => { const e = $('#creator .cr-panels select[data-set="' + gk + '"]'); e.value = v; e.dispatchEvent(new Event('change', { bubbles: true })); await still(); QA.renderNow(); };
"""


@BOTH
def test_every_setting_that_a_step_may_override_starts_with_the_project_s_value(an, W):
    """A pulldown whatever the number of its choices, first the project's present value in the setting's own words; any other entry,
    the one that equals the project's too, states the value in the step, and Use project takes it out again. (DSD transport is a
    setting of an audio device alone: the project plays files here, so its pulldown is found in the step that states the device.)"""
    ctl, drive = an
    dac(ctl)
    keys = [f"dac.{k}" for k in RC.PROJECT_OWN["dac"] if k not in RC.NOT_IN_STEPS["dac"]]
    got = drive(PROJECT + """const out = {}, keys = %s;
      for (const [fmt, more] of [['PCM', {}], ['DSD', {}], ['DSD', { source: 'Audio device' }]]) { const c = await open({ name: 'a', steps: [{ meas: 'dac', settings: { dac: Object.assign({ format: fmt }, more) } }] });
        for (const gk of keys) { if (gk === 'dac.format' ? fmt === 'DSD' : !read(gk) || out[gk]) continue; if (gk === 'dac.format') await C.unset(0, 'dac', 'format'), await still(); const k = gk.split('.')[1], x = { before: read(gk), device: !!more.source }; if (!x.before) continue;
          const v = (x.before.options.slice(1).find((o) => o[1] === x.before.options[0][1].replace('Project · ', '')) || x.before.options[1])[0]; x.v = v; if (v === '*other') { await choose(gk, v); x.opened = read(gk); C.write(0, 'dac', k, '20'); await still(); QA.renderNow(); } else await choose(gk, v);
          x.after = read(gk); x.own = plain(c.draft.steps[0].settings); $$('#creator .cr-panels .own-line button').find((b) => b.dataset.k === k).click(); await still(); x.back = read(gk); x.gone = !((c.draft.steps[0].settings.dac || {})[k] !== undefined); out[gk] = x;
          if (gk === 'dac.format') { C.write(0, 'dac', 'format', 'PCM'); await still(); } } }
      const c = await open({ name: 'a', steps: [{ meas: 'gen', settings: { gen: { signal: 'File' } } }] }); out['gen.file'] = { before: read('gen.file') }; await choose('gen.file', '*other'); out['gen.file'].opened = read('gen.file'); C.write(0, 'gen', 'file', '/x/tone.wav'); await still(); out['gen.file'].after = read('gen.file'); C.close(true); return out;""" % json.dumps(keys), W)
    assert set(got) == set(keys) | {"gen.file"}, set(keys) - set(got)
    assert [gk for gk, x in got.items() if x.get("device")] == ["dac.transport"]
    for gk, x in got.items():
        first = x["before"]["options"][0]
        assert first[0] == "*project" and first[1].startswith("Project · ") and x["before"]["at"] == "*project" and not x["before"]["away"] and x["before"]["line"] is None, (gk, x)
        assert x["after"]["line"] == "Set in this step · Use project" and x["after"]["away"] and x["after"]["link"] == "creator-unset" and x["after"]["at"] != "*project", (gk, x)
        if gk != "gen.file":
            assert x["own"]["dac"].get(gk.split(".")[1]) is not None and x["gone"] and x["back"] == x["before"], (gk, x)
    assert got["dac.rate"]["before"]["options"][0][1] == "Project · 96 kHz" and got["dac.rate"]["own"]["dac"]["rate"] == 96000
    assert got["dac.source"]["before"]["options"][0][1] == "Project · File playback" and got["dac.bits"]["before"]["options"][0][1] == "Project · 24 bits"
    # (the two that are typed: the entry Other value opens the field, and states nothing until something is typed)
    for gk in ("dac.inputBits", "gen.file"):
        assert [o[1] for o in got[gk]["before"]["options"]] == ["Project · not entered", "Other value"] and not got[gk]["before"]["typed"] and got[gk]["opened"]["typed"] and got[gk]["opened"]["line"] is None, got[gk]


def test_a_value_that_an_earlier_step_set_is_named_by_its_step(an):
    ctl, drive = an
    dac(ctl)
    got = drive(PROJECT + "await open({ name: 'a', steps: [{ meas: 'dac', name: 'Path', settings: { dac: { rate: 48000 } } }, { meas: 'thd', settings: {} }] }, 1); const a = read('dac.rate'); await choose('dac.rate', '192000'); const b = read('dac.rate'); C.close(true); return [a, b];")
    assert got[0]["options"][0] == ["*project", "Step 1 · 48 kHz"] and got[0]["by"].startswith("Set by step 1, Path") and got[1]["options"][0][1] == "Step 1 · 48 kHz" and got[1]["line"] == "Set in this step · Use project"


def test_a_step_that_runs_with_a_dac_shows_one_generator_level(an):
    """The one in dBFS. The measurement's own, in dBV, sets the analyzer's outputs, which play nothing there (engine.needs_tone,
    settings.dac_own_reads); what a file states for it stays in the step and is said under From project."""
    from app import engine as E
    ctl, drive = an
    read = "const out = {}; for (const m of %s) { const c = await open({ name: 'a', steps: [{ meas: m, settings: { [m]: { level: -20 } } }] }); out[m] = [$$('#creator .cr-panels input').map((e) => e.dataset.set).filter((k) => /\\.level$/.test(k)), plain(c.draft.steps[0].settings[m]), text('#creator .cr-from .hint.fact')]; } C.close(true); return out;" % json.dumps([m for m in ST.DAC_CAPABLE if "level" in ST.SCHEMA[m]])
    analogue = drive(read)
    dac(ctl)
    digital = drive(read)
    assert set(digital) == {"thd", "tvf", "xtalk", "imd", "trend"}
    for m, (keys, own, also) in digital.items():
        assert keys == ["dac.level"] and own == {"level": -20} and "−20 dBV" in also, (m, digital[m])
        assert "level" not in ST.dac_own_reads(m) and not E.needs_tone(m, ctl.settings), m
        assert f"{m}.level" in analogue[m][0] and "dac.level" not in analogue[m][0], (m, analogue[m])


# -- before the step runs, pass or fail --------------------------------------------------------------------------------------------------
@BOTH
def test_before_the_step_runs_is_one_line_until_it_holds_something(an, W):
    ctl, drive = an
    got = drive("""const read = () => { QA.renderNow(); const b = $('#creator [data-act="creator-before"]'), s = b.closest('.cr-box'); return { open: b.getAttribute('aria-expanded') === 'true', h: Math.round(box(s).height), words: text(s), off: b.disabled, labels: $$('#creator .cr-box:first-of-type .row-label').map(text) }; };
      const out = {}, steps = { empty: {}, load: { load: 8 }, ask: { ask: 'Short the inputs' }, note: { note: 'Bias' }, bench: { ask: 'Swap', bench: 'swap' }, askAfterPrevious: { askAfterPrevious: true }, usesPrevious: { usesPrevious: true }, series: { series: 'last' } };
      for (const k of Object.keys(steps)) { await open({ name: 'a', levels: k === 'series' ? { level: { label: 'Level', default: 'a', choices: [{ id: 'a', label: '1 V', volts: 1 }, { id: 'b', label: '2 V', volts: 2 }] } } : undefined, steps: [{ meas: 'thd' }, Object.assign({ meas: 'thd' }, steps[k])] }, 1); out[k] = read(); }
      const c = await open({ name: 'a', steps: [{ meas: 'thd' }, { meas: 'thd', load: 8 }] }, 1); await click('#creator [data-act="creator-before"]'); out.shut = read(); C.stepField(1, 'load', 'eight'); QA.renderNow(); out.wrong = read(); out.said = text('#crLoad-b');
      C.stepField(1, 'load', '8'); await still(); out.right = read(); await click('#creator [data-act="creator-before"]'); C.stepField(1, 'load', ''); await still(); out.emptied = read(); C.close(true); return out;""", W)
    assert not got["empty"]["open"] and got["empty"]["h"] < 40 and got["empty"]["words"] == "▸ Before the step runs · No bench changes", got["empty"]
    for k in ("load", "ask", "note", "bench", "askAfterPrevious", "usesPrevious", "series"):
        assert got[k]["open"], (k, got[k])
    assert got["shut"]["words"] == "▸ Before the step runs · 8 Ω load" and got["wrong"]["open"] and got["wrong"]["off"], got
    assert got["said"] == "✗ “eight” isn’t a resistance (100, 4k7, 1 MΩ). Not changed." and not got["right"]["open"] and got["emptied"]["open"]
    labels = {x for k in got if isinstance(got[k], dict) for x in got[k]["labels"]}
    assert labels == {"Load to connect", "Instruction", "Instruction drawing", "Instruction shown", "Result of the step before", "Manual reading", "Position in a run at all levels"}, labels


@BOTH
def test_a_step_with_no_limit_has_a_note_and_one_with_a_limit_a_bar(an, W):
    ctl, drive = an
    run = """const read = () => { QA.renderNow(); const b = $('#creator .cr-limit'); return { note: text('#creator .cr-nolimit'), bar: b && text(b), h: b && Math.round(box(b).height), inside: b && $$('#creator .cr-cell').every((e) => box(e).right <= box(b).right), limit: QA.S.ui.creator.draft.steps[0].limit === undefined ? null : QA.S.ui.creator.draft.steps[0].limit }; };
      const out = {}; for (const [k, s] of [['none', { meas: 'thd' }], ['off', { meas: 'thd', limit: false }], ['set', { meas: 'thd', limit: -80 }], ['zero', { meas: 'thd', limit: 0 }], ['stop', { meas: 'thd', onFail: 'stop' }], ['never', { meas: 'zout' }]]) { await open({ name: 'a', steps: [s] }); out[k] = read(); }
      const c = await open({ name: 'a', steps: [{ meas: 'thd' }] }); await click('#creator [data-act="creator-limit-add"]'); await still(); out.opened = read(); await new Promise((r) => setTimeout(r, 200)); out.at = document.activeElement.id; C.stepField(0, 'limit', '-90'); await still(); out.typed = read(); C.stepField(0, 'limit', ''); await still(); out.cleared = read();
      await click('#creator button[data-cs="graded"][data-v="no"]'); await still(); out.turned = read(); await click('#creator [data-act="creator-limit-add"]'); await still(); out.again = read(); C.close(true); return out;"""
    ctl.patch_settings({"limits": {"on": False}})
    got = drive(run, W)
    add, never = "No pass/fail limit: Limits is off in the project · Add a limit", "Never graded · Add a limit"
    assert got["none"]["note"] == add and got["off"]["note"] == never and got["none"]["bar"] is None and got["never"]["note"] == "No pass/fail limit for this measurement"
    for k in ("set", "zero", "stop", "opened", "typed", "cleared", "again"):
        assert got[k]["note"] is None and got[k]["bar"].startswith("Pass or fail Limit check") and got[k]["inside"] and got[k]["h"] < (100 if W == 1440 else 140), (k, got[k])
    assert "Limits is off in the project, so this step is not graded" in got["opened"]["bar"] and "Limits is off" not in got["set"]["bar"]
    assert got["opened"]["limit"] is None and got["at"] == "crLimit" and got["typed"]["limit"] == -90 and got["cleared"]["limit"] is None
    assert got["turned"]["limit"] is False and got["turned"]["note"] == never and got["again"]["limit"] is False          # (opened, the bar changes nothing)
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}})
    on = drive(run, W)
    assert on["none"]["note"] == "Project limit: −70 dB · Set a limit" and on["off"]["note"] == never and "The project’s limit is used: −70 dB" in on["opened"]["bar"]


@BOTH
def test_show_descriptions_is_in_the_editor_and_hides_the_explanations_alone(an, W):
    ctl, drive = an
    got = drive("""const c = await open({ name: 'a', steps: [{ meas: 'thd', ask: 'Short the inputs', limit: -80, settings: { thd: { freq: 2000 } } }] });
      const read = () => { QA.renderNow(); const h = $('#creator .cr-sethead'), s = h.querySelector('[role=switch]'), r = h.querySelector('[data-act="creator-step-defaults"]'); return { on: s.getAttribute('aria-checked'), why: $$('#creator .cr-main .hint.expl, #creator .cr-main .card-say').length, facts: $$('#creator .cr-main .hint.fact').map(text), last: box(r).right > box(s).right && Math.abs(box(r).right - box(h).right) < 4, name: text(r), look: getComputedStyle(r).backgroundColor }; };
      const a = read(); await click('#creator .cr-sethead [role=switch]'); const b = read(); await click('#creator .cr-sethead [role=switch]'); const z = read(); C.close(true); return [a, b, z];""", W)
    on, off, back = got
    assert on["on"] == back["on"] == "true" and off["on"] == "false" and on["why"] > 20 and off["why"] == 0 and on["facts"] == off["facts"] and "Default 1000 Hz · Reset" in off["facts"]
    assert on["last"] and on["name"] == "Reset step" and on["look"] == "rgba(0, 0, 0, 0)"


# -- the two marks on a row ----------------------------------------------------------------------------------------------------------------
MARK = """const mark = (r) => { const cs = getComputedStyle(r), rgb = (t) => ((t || '').match(/[\\d.]+/g) || []).slice(0, 3).map(Number), hue = (c) => (!c.length ? null : c[2] > c[0] + 40 ? 'blue' : c[0] > c[2] + 40 ? 'amber' : 'other');
  const lines = Array.from(r.children).filter((e) => e.matches('.was, .own-line')).map((e) => clean(e.innerText)); return { bar: cs.boxShadow === 'none' ? null : hue(rgb(cs.boxShadow)), tint: /rgba\\(0, 0, 0, 0\\)/.test(cs.backgroundColor) ? null : hue(rgb(cs.backgroundColor)) || cs.backgroundColor, lines, tag: text(r.querySelector('.tag')), cross: /×/.test(r.innerText) }; };
"""


@BOTH
def test_a_row_away_from_its_default_is_blue_and_one_changed_since_the_run_amber(an, W):
    """On Level & distortion, over a run: the window away from its default and as the run had it; the FFT size changed since, and
    back at its default; the averages both. Reset puts the default back; so does Reset card, for the card."""
    ctl, drive = an
    ctl.patch_settings({"thd": {"win": "Flat top", "fft": 65536, "avg": 2}})
    run = """const row = (k) => $('#panels [data-ck="thd.' + k + '"]').closest('.row'), sent = []; const post = QA.post; QA.post = (u, b) => { if (/settings\\//.test(u)) sent.push([u, b]); return post(u, b); };
      await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.S.ui.folded = {}; const real = plain(QA.S.server.changes || {});
      QA.S.server.changes = Object.assign({}, real, { thd: { run: [{ group: 'thd', key: 'fft', label: 'FFT size', was: 65536, recorded: true, used: true }, { group: 'thd', key: 'avg', label: 'Averages', was: 2, recorded: true, used: true }], applied: [] } });
      Object.assign(QA.S.server.settings.thd, { fft: 131072, avg: 4 }); QA.renderNow(); const h = QA.panels('thd'); $('#panels').innerHTML = h;
      const out = { win: mark(row('win')), fft: mark(row('fft')), avg: mark(row('avg')), harm: mark(row('harm')) }; out.names = Array.from(new Set($$('#panels .panel-defaults').map(text))); return out;"""
    got = drive(MARK + run, W)
    assert got["win"] == {"bar": "blue", "tint": "blue", "lines": ["Default Hann · Reset"], "tag": None, "cross": False}, got["win"]
    assert got["fft"]["bar"] == got["fft"]["tint"] == got["avg"]["bar"] == got["avg"]["tint"] == "amber", got
    assert got["fft"]["tag"] == "Next run" and got["fft"]["lines"] == ["This run 64k points → next run 128k points Undo"], got["fft"]
    assert got["avg"]["lines"] == ["This run 2 → next run 4 Undo", "Default None · Reset"] and got["harm"]["bar"] is None and got["harm"]["lines"] == []
    assert got["names"] == ["Reset card"]


def test_reset_on_the_page_sends_what_the_card_s_defaults_sent_for_that_setting(an):
    """One POST /settings/defaults, the route and the form that the card's Defaults had in 0.58.0, with the one key; the setting is at
    its default afterwards and nothing else moved. Reset card sends the keys that Defaults sent (the fixture)."""
    ctl, drive = an
    ctl.patch_settings({"thd": {"win": "Flat top", "avg": 4, "fscale": "Linear"}})
    got = drive("""const sent = [], fetch0 = window.fetch; window.fetch = (u, o) => { if (o && o.method === 'POST' && /settings/.test(u)) sent.push([String(u).replace(/^.*\\/api/, '/api'), JSON.parse(o.body)]); return fetch0(u, o); };
      await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.S.ui.folded = {}; QA.renderNow();
      const b = await until(() => $('#panels [data-act="setting-reset"][data-k="win"]')), marked = $$('#panels .row.away').map((r) => r.querySelector('[data-set]').dataset.set); b.click(); await until(() => QA.settings().thd.win === 'Hann'); QA.renderNow();
      const out = { marked, name: b.getAttribute('aria-label'), sent: plain(sent), thd: plain(QA.settings().thd), left: $$('#panels .row.away').length }; const card = $$('#panels .panel-defaults').find((x) => /thd.avg/.test(x.dataset.keys)); out.card = [card.dataset.keys.split(','), text(card), card.getAttribute('aria-label')]; card.click(); await until(() => QA.settings().thd.avg === 1); out.after = plain(sent[1]); QA.renderNow();
      out.keys = Object.fromEntries($$('#panels .panel-defaults').map((x) => [x.dataset.title, x.dataset.keys])); return out;""")
    assert got["marked"] == ["thd.win", "thd.avg"] and got["name"] == "Reset window"                       # (Frequency scale is how the graph is shown: a view)
    assert got["sent"] == [["/api/v1/settings/defaults", {"keys": ["thd.win"]}]] and got["thd"]["avg"] == 4 and got["thd"]["fscale"] == "Linear" and got["left"] == 1
    assert got["card"][1:] == ["Reset card", "Reset card, Analysis"] and got["after"] == ["/api/v1/settings/defaults", {"keys": got["card"][0]}]
    assert got["keys"] == json.loads(FIXTURE.read_text(encoding="utf-8"))["cards"]


@BOTH
def test_a_row_of_the_editor_that_the_step_states_is_blue(an, W):
    ctl, drive = an
    got = drive(MARK + """const c = await open({ name: 'a', levels: { level: { label: 'Level', side: 'output', default: 'a', choices: [{ id: 'a', label: '1 V', volts: 1 }] } }, steps: [{ meas: 'thd', settings: { thd: { freq: 2000, avg: 8, drive: 'Output volts', outV: { level: 'V' } } } }] });
      const row = (k) => $('#creator [data-set="thd.' + k + '"], #creator [data-cr-key="thd.' + k + '"]').closest('.row'), out = {}; for (const k of ['freq', 'avg', 'drive', 'outV', 'round']) out[k] = mark(row(k)); out.amber = $$('#creator .row.chg, #creator .cr-unset').length;
      row('freq').querySelector('[data-act="creator-unset"]').click(); await still(); out.after = [mark(row('freq')), plain(c.draft.steps[0].settings.thd)]; C.close(true); return out;""", W)
    blue = {"bar": "blue", "tint": "blue", "cross": False}
    assert got["freq"] == dict(blue, lines=["Default 1000 Hz · Reset"], tag=None) and got["avg"] == dict(blue, lines=["Default None · Reset"], tag=None) and got["drive"]["lines"] == ["Default Generator · Reset"]
    assert got["outV"]["bar"] == "blue" and got["outV"]["tag"] == "The sequence’s level" and got["outV"]["lines"] == ["Default 1 V"] and got["round"]["bar"] is None and got["amber"] == 0, got["outV"]
    assert got["after"][0]["bar"] is None and got["after"][1] == {"avg": 8, "drive": "Output volts", "outV": {"level": "V"}}


def test_the_mark_is_on_for_the_pages_listed_alone(an):
    """The editor and every measurement page; a page that the list (panels.js MARKS_DEFAULT) does not name has no mark."""
    ctl, drive = an
    on = ["thd", "fr", "tvf", "tvl", "maxout", "imp", "wave", "trend", "pop", "gen", "wf", "noise", "imd", "xtalk", "cmrr", "zout", "dac", "nmod", "oob", "lowlevel", "jtest"]
    got = drive("""const L = QA.MARKS_DEFAULT, out = [plain(L)], marked = (p) => { const S = plain(QA.S.server.settings), keep = QA.settings; S[p].fft = 1; S[p].range = 12; if (p === 'dac') S[p].notchQ = 1.41; if (p === 'jtest') S[p].bits = 16; if (['nmod', 'oob', 'lowlevel'].indexOf(p) >= 0) S[p].what = QA.S.schema.groups[p].what.choices.find((c) => c !== QA.S.schema.groups[p].what.default); QA.settings = () => S; const d = document.createElement('div'); try { d.innerHTML = QA.panels(p); } finally { QA.settings = keep; } return d.querySelectorAll('.away').length > 0; };
      for (const p of out[0]) out.push([p, marked(p)]); const last = L.pop(); try { out.push(['without ' + last, marked(last)]); } finally { L.push(last); } return out;""")
    assert got == [on] + [[p, True] for p in on] + [["without jtest", False]]


# -- the names and the list -------------------------------------------------------------------------------------------------------------------
def test_the_names_of_the_resets_and_the_list_of_modified_settings(an):
    ctl, drive = an
    got = drive("""await open({ name: 'a', steps: [{ meas: 'thd', settings: { thd: { freq: 2000, avg: 4 } } }, { meas: 'noise', settings: { noise: { avg: 8 } }, limit: -90 }] }); const s = $('#creator .cr-sumrow').closest('.cr-sec'), all = $('#creator [data-act="creator-reset-all"]'), bg = (e) => getComputedStyle(e).backgroundColor;
      const out = { head: text('#creator .cr-sumrow'), right: box($('#creator .cr-sumrow')).right - box(all).right < 4, groups: Array.from(s.querySelectorAll('.cr-chg')).map((g) => [text(g.querySelector('.cr-chg-h'))].concat(Array.from(g.querySelectorAll('li')).map((e) => [text(e), getComputedStyle(e).listStyleType, text(e.querySelector('.muted'))]))), quiet: [bg(all), bg($('#creator [data-act="creator-step-defaults"]'))] }; C.close(true); return out;""")
    assert got["head"] == "Modified settings (4) Reset all" and got["right"] and got["quiet"] == ["rgba(0, 0, 0, 0)"] * 2
    assert got["groups"] == [["Step 1 · Level & distortion", ["Generator frequency: 2000 Hz (Default: 1000 Hz)", "disc", "(Default: 1000 Hz)"], ["Averages: 4 (Default: 1)", "disc", "(Default: 1)"]],
                             ["Step 2 · Noise & hum", ["Averages: 8 (Default: 1)", "disc", "(Default: 1)"], ["Limit: −90 dBV (Default: project limit)", "disc", "(Default: project limit)"]]], got["groups"]
    js = "\n".join((Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in ("panels.js", "creator.js", "pages.js"))
    assert not re.search(r">(?:Back to defaults|Defaults|×)</button>.{0,40}(?:unset|defaults)|>Back to defaults<|>Defaults<|Not the default", js)


OLD = ("In a run at each entry in turn", "The bench change drawn", "The instruction undoes", "Uses the result of the step before", "This level is", "What the pulldown lists", "Offer a pulldown", "Preview the steps",
       "to enter any level", "Select the default sequence level", "Reading asked for", "Instruction shown first", "On a fail\\b")


def test_the_old_names_are_gone_from_the_window_the_guide_and_the_change_summary():
    root = Path(__file__).resolve().parents[1]
    for f in ("app/ui/js/creator.js", "app/ui/js/panels.js", "app/ui/js/pages.js", "app/ui/help.json", "app/ui/terms.json", "app/recipes.py"):
        text = (root / f).read_text(encoding="utf-8")
        assert not [w for w in OLD if re.search(w, text)], (f, [w for w in OLD if re.search(w, text)])


def test_the_line_that_says_why_a_choice_is_greyed_out_is_a_fact_until_that_choice_is_the_one_stored(an):
    """Averages on Noise & hum: 500 and 1000 greyed out at a large FFT size; a warning only once one of them is the value stored."""
    ctl, drive = an
    got = drive("""const at = (n) => { const S = plain(QA.S.server.settings), keep = QA.settings, d = document.createElement('div'); Object.assign(S.noise, { fft: 65536, avg: n }); QA.settings = () => S; QA.S.ui.why = false; try { d.innerHTML = QA.panels('noise'); } finally { QA.settings = keep; QA.S.ui.why = true; }
      return Array.from(d.querySelector('[data-ck="noise.avg"]').closest('.row').querySelectorAll('.hint')).filter((h) => /not available/.test(h.textContent)).map((h) => [h.className, clean(h.textContent)]); }; return [at(8), at(500)];""")
    words = "200, 500 and 1000 are not available. One run holds at most 8,388,608 samples, the averages times the FFT size. Choose a smaller FFT size."
    assert got == [[["hint fact", words]], [["hint warn", "⚠ " + words]]]


def test_one_run_is_one_run_under_the_project_s_title():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "st.project.runs + ' run' + (st.project.runs === 1 ? '' : 's')" in js and "st.project.runs + ' runs'" not in js


# -- as 0.58.0 -----------------------------------------------------------------------------------------------------------------------------------
# The same edits, made by the controls, whatever form they have: 0.58.0's (this file run over its code wrote the fixture) or today's.
EDITS = """const P = '#creator [data-creator-step] ', trace = [], note = (what) => trace.push([what, plain(QA.S.ui.creator.draft)]);
const change = (e, v) => { e.value = v; e.dispatchEvent(new Event('change', { bubbles: true })); };
const put = async (gk, v) => { QA.renderNow(); const all = () => $$(P + '[data-set="' + gk + '"]'), button = all().find((e) => e.tagName === 'BUTTON' && e.dataset.v === v); let list = all().find((e) => e.tagName === 'SELECT'), field = all().find((e) => e.tagName === 'INPUT');
  if (button) button.click(); else if (list && Array.from(list.options).some((o) => o.value === v)) change(list, v); else { if (!field) { change(list, '*other'); QA.renderNow(); field = all().find((e) => e.tagName === 'INPUT'); } change(field, v); } await still(); note(gk + ' = ' + v); };
const back = async (gk) => { const [g, k] = gk.split('.'); $(P + '[data-act="creator-unset"][data-g="' + g + '"][data-k="' + k + '"]').click(); await still(); note('back ' + gk); };
const own = async (k, v, sel) => { QA.renderNow(); const at = () => $$('#creator ' + (sel || '[data-cs="' + k + '"]')); if (!at().length && $('#creator [data-act="creator-before"][aria-expanded="false"]')) await click('#creator [data-act="creator-before"]'); if (!at().length && $('#creator [data-act="creator-limit-add"]')) { await click('#creator [data-act="creator-limit-add"]'); await still(); }
  const b = at().find((e) => e.tagName === 'BUTTON' && e.dataset.v === v), f = at().find((e) => e.tagName !== 'BUTTON'); if (b) b.click(); else if (f.dataset.live !== undefined) { f.value = v; f.dispatchEvent(new Event('input', { bubbles: true })); } else change(f, v); await still(); note((sel || k) + ' = ' + v); };
const act = async (a, more) => { await click('#creator [data-act="' + a + '"]' + (more || '')); await still(); note(a); };
"""
DEVICE_EDITS = """const c = await C.open({}); await still(); const name = $('#crName'); name.value = 'Edited in the window'; name.dispatchEvent(new Event('input', { bubbles: true })); await own('dut', 'none', '[data-creator="dut"]'); await own('dut', 'device', '[data-creator="dut"]');
await put('thd.freq', '2k'); await put('thd.avg', '4'); await put('thd.avgType', 'Exponential'); await put('thd.win', 'Flat top'); await put('thd.round', 'Off'); await put('thd.range', '18'); await back('thd.avg'); await put('thd.freq', '1000'); await put('thd.freq', '3000');
await own('ask', 'Short the inputs\\nThen wait'); await own('note', 'Bias current'); await own('limit', '-80'); await own('onFail', 'stop'); await act('creator-step-dup'); await own('limit', ''); await own('graded', 'no'); await own('askAfterPrevious', 'yes'); await own('usesPrevious', 'yes'); await own('bench', 'swap'); await own('name', 'Again');
await put('thd.level', '-10'); await act('creator-step-defaults'); await own('addMeas', 'noise', '[data-creator="addMeas"]'); await act('creator-step-add'); await own('load', '8'); await put('noise.avg', '8'); await put('noise.detector', 'Quasi-peak'); await own('limit', '-95'); await put('noise.grade', 'S/N against the reference'); await own('limit', '90'); await back('noise.grade');
await act('creator-level-add'); await act('creator-step-add'); await own('meas', 'fr'); await put('fr.start', '30'); await put('fr.method', 'Stepped'); await back('fr.start');"""
DAC_EDITS = """const c = await C.open({}); await still(); const name = $('#crName'); name.value = 'Edited for a DAC'; name.dispatchEvent(new Event('input', { bubbles: true })); await own('meas', 'dac');
await put('dac.format', 'PCM'); await put('dac.rate', '48000'); await put('dac.bits', '16'); await put('dac.inputBits', '20'); await put('dac.dither', 'Off'); await put('dac.capture', '192000'); await put('dac.player', 'I play them'); await back('dac.bits'); await back('dac.format'); await put('dac.format', 'DSD'); await put('dac.dsdRate', String(QA.S.schema.groups.dac.dsdRate.choices[1])); await back('dac.format');
await act('creator-step-add'); await put('dac.level', '-20'); await put('dac.rate', '96000'); await put('thd.win', 'Flat top'); await act('creator-step-defaults'); await put('thd.fft', '65536'); await put('dac.acquisitionS', '2'); await back('dac.acquisitionS');"""


def edited(ctl, drive):
    out = {}
    for what, edits in (("a device", DEVICE_EDITS), ("a DAC", DAC_EDITS)):
        if what == "a DAC":
            dac(ctl)
        got = drive(EDITS + edits + " const n = trace.length; const r = await C.save(); return { trace, id: r && r.id, err: c.err, ask: c.ask };")
        assert got["id"], (what, got["err"], got["ask"])
        text = (Path(ctl.recipe_folder()) / f"{got['id']}.json").read_text(encoding="utf-8")
        out[what] = {"trace": got["trace"], "file": re.sub(r'"(made|changed|version|appVersion)": "[^"]*"', r'"\1": "…"', text)}
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    out["reset all"] = drive("const c = C.openImport(%s, null, 'a.json'); await still(); await C.resetAll(); QA.renderNow(); $('#creator [data-act=\"creator-reset-all\"]').click(); await until(() => !Object.keys(c.draft.steps[0].settings.thd || {}).length); await still(); const d = plain(c.draft); C.close(true); return d;"
                             % json.dumps(seq({"meas": "thd", "limit": -80.0, "note": "Bias", "settings": {"thd": {"avg": 4, "win": "Flat top"}, "path": {"chan": "Left"}}}, {"meas": "noise", "limit": False, "settings": {"noise": {"fft": 8192}}})))
    out["cards"] = drive("await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.S.ui.folded = {}; QA.renderNow(); await until(() => $('#panels .panel-defaults')); return Object.fromEntries($$('#panels .panel-defaults').map((x) => [x.dataset.title, x.dataset.keys]));")
    return out


def cured(step):
    """What Reset step does since the correction round: the DAC's settings that the step shows go back too (0.58.0 left them)."""
    kept = {k: v for k, v in step["settings"].get("dac", {}).items() if k not in ("level", "rate")}
    return dict(step, settings={**{g: kv for g, kv in step["settings"].items() if g != "dac"}, **({"dac": kept} if kept else {})})


def test_the_same_edits_make_the_same_sequence_as_in_0_58_0_after_every_click_and_in_the_file(an):
    """But for Reset step on a step that runs with a DAC (cured)."""
    ctl, drive = an
    now = edited(ctl, drive)
    if os.environ.get("SEQUENCE_SAVED_OUT"):
        Path(os.environ["SEQUENCE_SAVED_OUT"]).write_text(json.dumps(now, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    was = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert now.keys() == was.keys()
    for what in ("a device", "a DAC"):
        names = [x[0] for x in was[what]["trace"]]
        after = names.index("creator-step-defaults") if what == "a DAC" else len(names)
        for n, (a, b) in enumerate(zip(was[what]["trace"], now[what]["trace"])):
            if n >= after:
                a = [a[0], dict(a[1], steps=[a[1]["steps"][0], cured(a[1]["steps"][1])])]
            assert a == b, (what, a[0], b[0])
        assert len(was[what]["trace"]) == len(now[what]["trace"]) > 20
    assert was["a device"]["file"] == now["a device"]["file"]
    old, new = json.loads(was["a DAC"]["file"]), json.loads(now["a DAC"]["file"])
    assert dict(old, steps=[old["steps"][0], cured(old["steps"][1])]) == new and old != new
    assert now["reset all"] == was["reset all"] and now["cards"] == was["cards"]
