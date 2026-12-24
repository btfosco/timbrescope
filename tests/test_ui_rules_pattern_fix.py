"""The corrections of the sequence editor and Level & distortion (docs/ui-rules.md, rules 1, 6 to 9), after two readings of the
arrangement that tests/test_ui_rules_pattern.py holds:

- a level that is hidden is never one that a run may play, no figure is worked out from it, and no reset takes it out;
- what a row, the note of the limit, the pulldown and Modified settings say is what the step holds, what a reset puts back and
  what a run does;
- a cause, a restriction and what the program does by itself are said with Show descriptions off too;
- a Reset has its turn among the writes of a page;
- one stack for a card as long as the editor is open, one bar on a marked row, a name for everything a screen reader meets.

The program's side is asked in a controller over the simulated analyzer; the window's in a rendering browser."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import make_sequence_steps as MS  # noqa: E402
import test_ui_rules_pattern as PT  # noqa: E402
from app import levels as LV  # noqa: E402
from app import recipes as RC  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import need_browser  # noqa: E402
from test_ui_rules_pattern import an, dac, served, seq  # noqa: E402,F401  (fixtures and helpers)

HERE = Path(__file__).resolve().parent
JS = {f: (HERE.parent / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in ("core.js", "creator.js", "main.js", "panels.js", "pages.js")}
# the row of a setting in the open step, as it reads, and an entry of its pulldown chosen as a person's choice arrives
ROW = """const P = '#creator .cr-panels ', at = (gk) => $(P + '[data-ck="' + gk + '"]') || $(P + '[data-set="' + gk + '"]'), rowOf = (gk) => { const e = at(gk); return e && e.closest('.row, .row-in'); };
const hints = (r, kind) => Array.from(r.querySelectorAll(':scope > .hint' + (kind ? '.' + kind : ''))).filter((h) => !h.matches('.own-line, .expl')).map((h) => clean(h.innerText));
const read = (gk) => { const r = rowOf(gk); if (!r) return null; const s = r.querySelector('select'), f = r.querySelector('input[data-set]'), l = r.querySelector('.own-line');
  return { chosen: s && clean(s.selectedOptions[0].textContent), at: s && s.value, off: s && Array.from(s.options).filter((o) => o.disabled).map((o) => clean(o.textContent)), options: s && Array.from(s.options).map((o) => clean(o.textContent)), field: f && f.value, line: l && clean(l.innerText), away: r.classList.contains('away'), warn: hints(r, 'warn'), bad: hints(r, 'bad'), fact: hints(r, 'fact') }; };
const pickOf = async (gk, words) => { QA.renderNow(); const s = rowOf(gk).querySelector('select'), o = Array.from(s.options).find((x) => clean(x.textContent) === words || x.value === words); if (!o || o.disabled) throw new Error('not to be chosen: ' + words); s.focus(); s.value = o.value; s.dispatchEvent(new Event('input', { bubbles: true })); s.dispatchEvent(new Event('change', { bubbles: true })); await new Promise((r) => setTimeout(r, 0)); QA.renderNow(); };
const type = async (gk, v) => { QA.renderNow(); const f = rowOf(gk).querySelector('input[data-set]'); f.focus(); f.value = v; f.dispatchEvent(new Event('input', { bubbles: true })); f.dispatchEvent(new Event('change', { bubbles: true })); f.blur(); await new Promise((r) => setTimeout(r, 0)); QA.renderNow(); };
const own = (i) => plain(QA.S.ui.creator.draft.steps[i || 0].settings || {}), said = () => { QA.renderNow(); return $$('#creator .cr-chg li').map(text); };
"""


@pytest.fixture
def ctl(tmp_path):
    c = MS.demo(tmp_path)
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "x"}})
    yield c
    c.shutdown()


# -- 1. a source that a step sets, in the steps after it ----------------------------------------------------------------------------------
SETS = {"meas": "noise", "name": "Noise", "settings": {"dac": {"source": "Audio device"}}}
PLAYS = {"meas": "thd", "name": "Tone", "settings": {"thd": {"level": -20.0}}}


def digital_steps(ctl, raw, **run):
    """The runs that a DAC plays, (round, step), as the check before a run takes them, and the run's own order."""
    clean = dict(RC.check(raw), id="x", kind="user")
    entries = [c["id"] for c in clean["levels"]["level"]["choices"]] if clean.get("every") else [None]
    passes = [LV.apply(clean, {"level": e} if e else None) for e in entries]
    for p in passes:
        ctl._mark_off(p, [], list(run.get("off") or ()), "you", clean["steps"])
    passes, plan, *_ = ctl._plan_rounds(passes, clean.get("every"))
    got: list = []
    assert ctl._recipe_unfit(clean, passes, plan, ctl.settings, dac_runs=got) is None
    return [x[:2] for x in got], plan


def test_a_source_that_a_step_sets_holds_for_the_steps_after_it_where_that_step_runs(ctl):
    """On: the step after it runs with the DAC too. Off: it sets nothing, and the step after it plays the analyzer's generator,
    at the level that its file states. In a run at every level, the first step of the second round comes after the one that sets it."""
    ctl.patch_settings({"dac": {"device": "sim-slow-filter"}})
    raw = {"name": "x", "steps": [SETS, PLAYS]}
    assert digital_steps(ctl, raw) == ([(0, 0), (0, 1)], [(0, 0), (0, 1)])
    assert digital_steps(ctl, raw, off=[0]) == ([], [(0, 1)])
    every = {"name": "x", "every": "level", "levels": {"level": {"label": "L", "side": "output", "default": "a", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "2 V", "short": "2 V", "volts": 2.0}]}},
             "steps": [{"meas": "thd", "name": "Tone", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}, dict(SETS, series="first")]}
    got, plan = digital_steps(ctl, every)
    assert plan == [(0, 0), (0, 1), (1, 0)] and got == [(0, 1), (1, 0)]
    # the run itself, with that step turned off: the generator plays, at −20 dBV
    rid = ctl.save_recipe(raw)["id"]
    ctl.set_recipe_steps(rid, [0])
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert job["state"] == "done", job.get("error")
    rec = ctl.session.run_record(job["results"][-1]["runId"])
    assert (rec["settings"]["dac"]["source"], rec["settings"]["thd"]["level"]) == ("Analyzer outputs", -20.0) and rec["meas"] == "thd"


CASES = [(own, others, project) for own in (None, "Test files", "Analyzer outputs") for others in (None, "Audio device", "Analyzer outputs") for project in ("Test files", "Analyzer outputs")]


@need_browser
def test_the_level_in_dbv_is_hidden_only_where_no_other_step_can_bring_it_into_play(an):
    """Over every combination of the step's own Signal source, another step's and the project's: hidden where the step runs with a
    DAC whatever the others do, else shown (docs/ui-rules.md; the program's rule and the window's are one). The rest that a step
    with a DAC does not use goes with it: the generator's channels and the analyzer's sample rate."""
    ctl, drive = an
    for project in ("Test files", "Analyzer outputs"):
        dac(ctl, source=project)
        mine = [(o, x) for o, x, p in CASES if p == project]
        steps = [[{"meas": "noise", "name": "", "settings": {"dac": {"source": x}} if x else {}}, {"meas": "thd", "name": "", "settings": dict({"thd": {"level": -20}}, **({"dac": {"source": o}} if o else {}))}] for o, x in mine]
        got = drive("const out = []; for (const steps of %s) { await open({ name: 'a', steps }, 1); out.push([!$$('#creator .cr-panels [data-set=\"thd.level\"]').length, !C.mayPlay(QA.S.ui.creator, 1).generator, !$('#creator [data-fact=\"path.chan\"]'), !$('#creator [data-fact=\"analyzer.rate\"]'), $$('#creator .cr-chg li').some((e) => /−20 dBV/.test(e.innerText))]); } C.close(true); return out;" % json.dumps(steps))
        for (o, x), s, g in zip(mine, steps, got):
            want = o == "Test files" or (o is None and project == "Test files" and x != "Analyzer outputs")
            assert g == [want, want, want, want, not want], (o, x, project, g)
            assert RC.may_play(s, 1, ctl.settings, False)[0] is not want


@need_browser
def test_the_range_of_a_step_with_a_dac_says_nothing_of_a_level_that_is_hidden(an):
    """2. Its own reach alone, with no room "to spare for" a generator that plays nothing, and no warning of clipping by it."""
    ctl, drive = an
    dac(ctl)
    run = ROW + "const out = {}; for (const m of ['thd', 'tvf', 'tvl', 'xtalk', 'imd', 'trend']) { await open({ name: 'a', steps: [{ meas: m, settings: { [m]: { range: 6 } } }] }); const a = read(m + '.range'); await open({ name: 'a', steps: [{ meas: m, settings: { [m]: Object.assign({ range: 0 }, m === 'tvl' ? {} : { level: 0 }) } }] }); out[m] = [a, read(m + '.range')]; } C.close(true); return out;"
    for m, (six, zero) in drive(run).items():
        assert six["fact"] == ["Reads up to 1.995 V RMS"] and zero["fact"] == ["Reads up to 1.000 V RMS"] and not (six["warn"] + six["bad"] + zero["warn"] + zero["bad"]), (m, six, zero)
    dac(ctl, source="Analyzer outputs")
    assert "to spare for the" in drive(run)["thd"][0]["fact"][0]


@need_browser
def test_a_hidden_level_stays_in_the_file_through_every_reset(an):
    """3."""
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """const c = await open({ name: 'a', steps: [{ meas: 'thd', settings: { thd: { level: -20, win: 'Flat top' }, dac: { rate: 48000, level: -3 } } }] }); const list = said();
      C.stepDefaults(0); await still(); const a = own(); C.write(0, 'thd', 'avg', '4'); await still(); await C.resetAll(); QA.renderNow(); $('#creator [data-act="creator-reset-all"]').click(); await until(() => !own().thd.avg); await still(); const b = own(); const from = text('#creator .cr-from .hint.fact'), n = c.check.changes.counts.fromDefaults; C.close(true); return [list, a, b, from, n];""")
    assert got[0] == ["Window: Flat top (Default: Hann)", "PCM sample rate: 48 kHz (Project: 96 kHz)", "Generator level: −3 dBFS (Default: −1 dBFS)"], got[0]
    assert got[1] == got[2] == {"thd": {"level": -20}} and "Generator level −20 dBV" in got[3] and got[4] == 0


# -- 4, 5. the pulldown of what may come from the project ----------------------------------------------------------------------------------
@need_browser
def test_a_stored_value_that_is_not_offered_is_shown_as_chosen_and_every_entry_can_be_taken(an):
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """const c = await open({ name: 'a', steps: [{ meas: 'dac', settings: { dac: { bits: 32, rate: 45000 } } }] }); const a = read('dac.bits'), r = read('dac.rate'); await pickOf('dac.bits', 'Project · 24 bits'); await still(); const b = [read('dac.bits'), own()];
      await open({ name: 'a', steps: [{ meas: 'dac', settings: { dac: { bits: 32 } } }] }); await pickOf('dac.bits', '16 bits'); await still(); const d = [read('dac.bits'), own()];
      const F = QA.S.schema.groups.dac.rate, keep = F.choices; F.choices = keep.filter((x) => x !== 96000); await open({ name: 'a', steps: [{ meas: 'nmod', settings: {} }] }); const e = read('dac.rate'); F.choices = keep; C.close(true); return [a, r, b, d, e];""")       # (the project's rate not among them)
    a, r, b, d, e = got
    assert a["chosen"] == "32 bits" and a["off"] == ["32 bits"] and a["options"][0] == "Project · 24 bits" and a["bad"] and "choose one of 16, 24" in a["bad"][0].lower(), a
    assert r["chosen"].startswith("45") and len(r["off"]) == 1 and r["options"][0] == "Project · 96 kHz", r
    assert b[0]["at"] == "*project" and b[0]["off"] == [] and "bits" not in b[1]["dac"] and d[0]["chosen"] == "16 bits" and d[1] == {"dac": {"bits": 16}}
    assert e["at"] == "*project" and e["chosen"] == "Project · 96 kHz" and e["off"] == [], e


@need_browser
def test_what_is_typed_is_never_read_as_an_entry_of_the_pulldown(an):
    """5. The words "*project" and "*other" typed; Other value opened and left empty goes back to Project."""
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """await open({ name: 'a', steps: [{ meas: 'gen', settings: { gen: { signal: 'File', file: '/x/a.wav' } } }, { meas: 'thd', settings: { thd: { freq: 2000 } } }] }); const out = {};
      await type('gen.file', '*project'); await still(); out.file = own(); await type('gen.file', '*other'); await still(); out.other = own(); out.at = read('gen.file').at; C.stepOpen(1); await still(); await type('thd.freq', '*project'); out.freq = [own(1), read('thd.freq').bad, read('thd.freq').field];
      await open({ name: 'a', steps: [{ meas: 'dac', settings: {} }] }); const before = JSON.stringify(QA.S.ui.creator.draft); await pickOf('dac.inputBits', 'Other value'); out.opened = read('dac.inputBits'); await new Promise((r) => setTimeout(r, 200)); const f = rowOf('dac.inputBits').querySelector('input'); f.focus(); f.blur(); if (!document.hasFocus()) f.dispatchEvent(new FocusEvent('focusout', { bubbles: true })); await new Promise((r) => setTimeout(r, 60)); QA.renderNow(); out.left = read('dac.inputBits');
      await pickOf('dac.inputBits', 'Other value'); await type('dac.inputBits', ''); await still(); out.empty = read('dac.inputBits'); out.same = JSON.stringify(QA.S.ui.creator.draft) === before; C.close(true); return out;""")
    assert got["file"] == {"gen": {"signal": "File", "file": "*project"}} and got["other"]["gen"]["file"] == "*other" and got["at"] == "*other"
    assert got["freq"][0] == {"thd": {"freq": 2000}} and "isn’t a value in Hz" in got["freq"][1][0] and got["freq"][2] == "*project"
    assert got["opened"]["at"] == "*other" and got["opened"]["field"] == "" and got["left"]["at"] == got["empty"]["at"] == "*project" and got["left"]["field"] is None and got["same"]


# -- 6, 7. the limit --------------------------------------------------------------------------------------------------------------------------
LIMIT = ROW + """const bar = () => { QA.renderNow(); const b = $('#creator .cr-limit'); return { note: text('#creator .cr-nolimit'), facts: b && Array.from(b.querySelectorAll('.hint.fact')).map(text), on: b && text(b.querySelector('[data-cs="graded"].on')), limit: QA.S.ui.creator.draft.steps[QA.S.ui.creator.open].limit, unsaved: C.dirty(QA.S.ui.creator) }; };
"""


@need_browser
def test_opening_the_limit_changes_nothing_and_its_three_states_read_differently(an):
    ctl, drive = an
    run = LIMIT + """const out = {}; for (const [k, limit] of [['never', false], ['project', null], ['own', -80]]) { await open({ name: 'a', steps: [{ meas: 'thd', limit }] }); QA.S.ui.creator.initial = JSON.stringify(QA.S.ui.creator.draft); const a = bar(); if (a.note) { await click('#creator [data-act="creator-limit-add"]'); await still(); } out[k] = [a, bar()]; }
      await open({ name: 'a', steps: [{ meas: 'thd', limit: false }] }); await click('#creator [data-act="creator-limit-add"]'); C.stepField(0, 'limit', ''); await still(); out.empty = bar().limit; await click('#creator button[data-cs="graded"][data-v="yes"]'); await still(); out.yes = bar(); await click('#creator button[data-cs="graded"][data-v="no"]'); await still(); out.no = bar(); await click('#creator [data-act="creator-limit-add"]'); C.stepField(0, 'limit', '-90'); await still(); out.typed = bar(); C.close(true); return out;"""
    ctl.patch_settings({"limits": {"on": False, "thd": -70.0}})
    off = drive(run)
    ctl.patch_settings({"limits": {"on": True}})
    on = drive(run)
    for got in (off, on):
        for k in ("never", "project"):
            assert got[k][1]["limit"] == {"never": False, "project": None}[k] and not got[k][1]["unsaved"], (k, got[k])
        assert got["never"][0]["note"] == "Never graded · Add a limit" and got["never"][1]["on"] == "Off" and got["never"][1]["facts"] == ["This step is never graded"]
        assert got["own"][0]["note"] is None and got["own"][0]["on"] == "On" and got["own"][0]["facts"] == ["The result passes at or below this."]
        assert got["empty"] is False and got["yes"]["limit"] is None and got["yes"]["on"] == "On" and got["no"]["limit"] is False and got["no"]["note"] and got["typed"]["limit"] == -90
    assert off["project"][0]["note"] == "No pass/fail limit: Limits is off in the project · Add a limit" and "Limits is off in the project, so this step is not graded" in off["project"][1]["facts"]
    assert on["project"][0]["note"] == "Project limit: −70 dB · Set a limit" and "The project’s limit is used: −70 dB" in on["project"][1]["facts"]


def test_the_figure_of_the_project_s_limit_is_given_only_where_a_run_is_sure_to_use_it(ctl):
    """7. A run puts a step's limit into the project's, where the later steps of the measurement are graded by it."""
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0, "noise": -95.0}})
    ask = lambda *steps: [x["projectLimit"] for x in ctl.check_recipe({"name": "x", "steps": list(steps)})["steps"]]      # noqa: E731
    alone = {"on": True, "unit": "dB", "value": -70.0, "applies": True}
    assert ask({"meas": "thd"}, {"meas": "thd"}, {"meas": "zout"}, {"meas": "thd", "limit": False}) == [alone, alone, None, None]
    assert ask({"meas": "thd", "limit": -80.0}, {"meas": "thd"}, {"meas": "noise", "limit": -90.0}) == [None, dict(alone, value=None, applies=None), None]
    assert ask({"meas": "thd"}, {"meas": "thd", "limit": -80.0})[0]["value"] is None                      # (in a later round it comes before)
    # the run: the second step is graded at the first one's −80 dB
    rid = ctl.save_recipe({"name": "Two", "steps": [{"meas": "thd", "limit": -80.0, "settings": {"thd": {"level": -20.0}}}, {"meas": "thd", "settings": {"thd": {"level": -20.0}}}]})["id"]
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert job["state"] == "done", job.get("error")
    assert [ctl.session.run_record(r["runId"])["settings"]["limits"]["thd"] for r in job["results"]] == [-80.0, -80.0]


def test_the_project_s_noise_limit_keeps_its_own_metric_and_unit(ctl):
    """7b. Set as an SNR in dB, it is one whatever the page grades by now; a step judged by the level has no limit then."""
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}, "limits": {"on": True, "noise": 90.0}})
    snr, level = {"meas": "noise", "settings": {"noise": {"grade": "S/N against the reference"}}}, {"meas": "noise"}
    ask = lambda x: ctl.check_recipe({"name": "x", "steps": [x]})["steps"][0]["projectLimit"]                                # noqa: E731
    for page in ("S/N against the reference", "Level"):
        ctl.patch_settings({"noise": {"grade": page}})
        assert ask(snr) == {"on": True, "unit": "dB", "value": 90.0, "applies": True}, page
        assert ask(level) == {"on": True, "unit": "dB", "value": None, "applies": False}, page


@need_browser
def test_the_note_names_the_limit_as_the_program_does(an):
    ctl, drive = an
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}})
    got = drive(LIMIT + "await open({ name: 'a', steps: [{ meas: 'thd', limit: -80 }, { meas: 'thd', limit: null }] }, 1); const a = bar(); C.stepField(1, 'onFail', 'stop'); await still(); const b = bar(); C.stepField(0, 'limit', ''); await still(); const d = bar(); C.close(true); return [a, b, d];")
    assert got[0]["note"] == "Project limit · Set a limit"
    assert got[1]["facts"] == ["The result passes at or below this.", "The project’s limit is used, unless another step of this measurement has set its own limit first", "The sequence also stops if this step can’t be graded because the input clipped or there was no signal"]
    assert got[2]["facts"][1] == "The project’s limit is used: −70 dB"


# -- 8. the default that a row names --------------------------------------------------------------------------------------------------------
# Every setting whose default hangs on another setting, on the kind of device or on the unit, and where the program works it out:
# (settings.DEFAULT_WHEN): the settings it hangs on, and the default that goes with their values, written out here
HANGS = {("tvf", "win"): (("source", "fit"), {("Outside source", "Window"): "Kaiser 14"}),                        # an outside source read through the window as it is
         ("tvl", "list"): (("plan", "drive"), {("Custom", "Output volts"): "0.01, 0.03, 0.1, 0.3, 1", ("Custom", "Output watts"): "0.01, 0.03, 0.1, 0.3, 1, 3, 10"})}      # the unit that the level is set in


def test_no_other_default_hangs_on_another_setting():
    """Each measurement's step with each choice of each of its settings, and with each two of them: what it leaves out runs at the
    schema's default, but for the table (HANGS); and where the table has another, that is what the step runs with."""
    assert set(ST.DEFAULT_WHEN) == set(HANGS)
    met = set()
    for m in ST.MEASUREMENTS:
        choices = {k: [c for c in (f.choices or ((not f.default,) if isinstance(f.default, bool) else ())) if c != f.default] for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and k not in RC.PROJECT_OWN.get(m, ())}
        enums = [(k, c) for k, cs in choices.items() for c in cs]
        few = [(k, c) for k, cs in choices.items() if not all(isinstance(c, (int, float)) for c in cs) or len(cs) < 3 for c in (cs if len(cs) < 5 else cs[:2] + cs[-1:])]      # (two at a time: not every FFT size with every range)
        sets = [{k: c} for k, c in enums] + [{k: c, k2: c2} for i, (k, c) in enumerate(few) for k2, c2 in few[i + 1:] if k != k2]
        for own in sets:
            try:
                x, _ = RC.set_up({"meas": m, "settings": {m: own}, "limit": None}, ST.defaults(), ST.validate_patch)
            except ST.SettingsError:                       # (the two don't go together: refused)
                continue
            for k, f in ST.SCHEMA[m].items():
                if f.kind in ("run", "analysis") and k not in own and k not in RC.PROJECT_OWN.get(m, ()):
                    on, values = HANGS.get((m, k), ((), {}))
                    want = values.get(tuple(own.get(z, ST.SCHEMA[m][z].default) for z in on), f.default)
                    assert x[m][k] == want, (m, own, k, x[m][k], want)
                    if want != f.default:
                        met.add((m, k))
    assert met == set(HANGS)


def test_a_list_of_levels_starts_with_figures_that_its_unit_takes():
    from app import engine as E
    for by, unit in (("Generator", "dBV"), ("Output volts", "V"), ("Output watts", "W")):
        g = dict(ST.defaults()["tvl"], drive=by, plan="Custom")
        assert len(E.level_list(dict(g, list=ST.default_in("tvl", "list", g)), unit)) > 3
        lo, hi = {"V": ("fromV", "toV"), "W": ("fromW", "toW"), "dBV": ("from", "to")}[unit]
        got = E.level_list(dict(g, list=ST.default_in("tvl", "list", g)), unit)
        assert got[0] >= ST.SCHEMA["tvl"][lo].default and got[-1] <= ST.SCHEMA["tvl"][hi].default          # (never past the even steps' own span)


@need_browser
def test_the_default_a_row_names_is_what_its_reset_puts_in(an):
    """Over the list, with each value that it hangs on: the row's line, the field after Reset, the app's answer for the step without the
    setting; and Modified settings names the same. A value chosen by hand that equals the app's plain default stays a choice."""
    ctl, drive = an
    cases = [("tvf", {"source": "Outside source", "fit": "Window"}, "win", "Hann", "Default Kaiser 14 · Reset", "Kaiser 14"), ("tvf", {"source": "Outside source"}, "win", "Flat top", "Default Hann · Reset", "Hann"),
             ("tvl", {"plan": "Custom", "drive": "Output volts"}, "list", "2, 3", "Default 0.01, 0.03, 0.1, 0.3, 1 V · Reset", "0.01, 0.03, 0.1, 0.3, 1"), ("tvl", {"plan": "Custom", "drive": "Output watts"}, "list", "2, 3", "Default 0.01, 0.03, 0.1, 0.3, 1, 3, 10 W · Reset", "0.01, 0.03, 0.1, 0.3, 1, 3, 10"),
             ("tvl", {"plan": "Custom"}, "list", "-9, -5", "Default −40, −30, −20, −10, −6, −3, 0 dBV · Reset", "-40, -30, -20, -10, -6, -3, 0")]
    got = drive(ROW + """const out = []; for (const [m, more, k, v] of %s) { const c = await open({ name: 'a', steps: [{ meas: m, settings: { [m]: Object.assign({}, more, { [k]: v }) } }] }); const e = () => $(P + '[data-set="' + m + '.' + k + '"]'), r = () => e().closest('.row-in, .row'), a = clean((r().querySelector('.own-line') || {}).innerText), list = said().find((x) => x.indexOf(v) > 0);
        r().querySelector('[data-act="creator-unset"]').click(); await new Promise((r2) => setTimeout(r2, 20)); await still(); const now = plain(c.check.steps[0].setup.settings[m][k]); out.push([a, list, e().value, now, own()[m], r().classList.contains('away')]); C.write(0, m, k, v); await still(); out[out.length - 1].push(own()[m][k]); } C.close(true); return out;""" % json.dumps([c[:4] for c in cases]))
    for (m, more, k, v, line, default), g in zip(cases, got):
        assert g[0].replace("-", "−") == line and "(Default: " in g[1] and g[2] == g[3] == default and g[4] == more and g[5] is False and g[6] == v, (m, more, g)


# -- 9. the list, the rows and the resets ----------------------------------------------------------------------------------------------------
@need_browser
def test_modified_settings_the_rows_and_the_resets_agree(an):
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """const c = await open({ name: 'a', steps: [{ meas: 'dac', name: 'Check', settings: { dac: { rate: 48000, bits: 24 } }, limit: null }, { meas: 'thd', limit: -100, settings: { thd: { avg: 4 }, dac: { rate: 96000, dither: 'Off' } } }, { meas: 'noise', limit: false, settings: {} }] });
      const list = said(), rows = [read('dac.rate').line, read('dac.bits').line, read('dac.rate').away]; C.stepOpen(1); await still(); C.write(1, 'thd', 'freq', 'high'); QA.renderNow(); const err = Object.keys(c.fieldErr); $('#creator [data-act="creator-step-defaults"]').click(); await still(); const step = [own(1), c.draft.steps[1].limit, Object.keys(c.fieldErr), read('thd.freq').field];
      await C.resetAll(); QA.renderNow(); $('#creator [data-act="creator-reset-all"]').click(); await until(() => c.draft.steps[2].limit === null); await still(); const z = [c.draft.steps.map((s) => [plain(s.settings), s.limit]), said()]; C.close(true); return { list, rows, err, step, z };""")
    assert got["list"] == ["PCM sample rate: 48 kHz (Project: 96 kHz)", "Word length: 24 bits (Project: 24 bits)", "Averages: 4 (Default: 1)", "PCM sample rate: 96 kHz (Step 1: 48 kHz)", "Dither: Off (Default: TPDF dither)",
                           "Limit: −100 dB (Default: project limit)", "Limit check: Off (Default: project limit)"], got["list"]
    assert got["rows"] == ["Set in this step · Use project"] * 2 + [True]
    assert got["err"] == ["1:thd.freq"] and got["step"] == [{}, -100, [], "1000"]
    assert got["z"] == [[[{}, None]] * 3, []]


@need_browser
def test_reset_step_drops_a_field_that_is_half_typed(an):
    """As a window whose buttons do not take the keyboard sends the click: the field still has it, and no change was written."""
    ctl, drive = an
    got = drive(ROW + """await open({ name: 'a', steps: [{ meas: 'thd', settings: { thd: { freq: 2000 } } }] }); const f = rowOf('thd.freq').querySelector('input'); f.focus(); f.value = '30'; f.dispatchEvent(new Event('input', { bubbles: true })); $('#creator [data-act="creator-step-defaults"]').click(); await until(() => C.checked()); QA.renderNow(); const out = [own(), read('thd.freq').field, document.activeElement === rowOf('thd.freq').querySelector('input')]; C.close(true); return out;""")
    assert got == [{}, "1000", False]


# -- 10. the project's values while the editor is open -------------------------------------------------------------------------------------------
@need_browser
def test_what_comes_from_the_project_follows_the_project(an):
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """const c = await open({ name: 'a', steps: [{ meas: 'thd', settings: {} }] }), before = JSON.stringify(c.draft), a = [read('dac.rate').chosen, text('#creator [data-fact="path.mode"] dd')];
      await QA.patch('/api/v1/settings', { dac: { rate: 48000 }, path: { mode: 'Unbalanced' } }); await until(() => QA.S.server.settings.dac.rate === 48000); QA.renderNow(); await still(); const b = [read('dac.rate').chosen, text('#creator [data-fact="path.mode"] dd'), c.check.steps[0].setup.settings.dac.rate];
      await QA.patch('/api/v1/settings', { dac: { source: 'Analyzer outputs' } }); await until(() => QA.S.server.settings.dac.source === 'Analyzer outputs'); QA.renderNow(); await still(); const d = [!!at('thd.level'), !!at('dac.rate')]; c.draft.name = 'Follows'; C.changed(); await still(); const r = await C.save(), same = JSON.stringify(Object.assign({}, c.draft, { name: '' })) === JSON.stringify(Object.assign(JSON.parse(before), { name: '' })); return [a, b, d, same, r.id];""")
    ctl.patch_settings({"path": {"mode": "Balanced"}})
    assert got[:4] == [["Project · 96 kHz", "Balanced"], ["Project · 48 kHz", "Unbalanced", 48000], [True, False], True], got
    assert json.loads((Path(ctl.recipe_folder()) / f"{got[4]}.json").read_text(encoding="utf-8"))["steps"][0]["settings"] == {}


# -- 11. warnings, causes and facts -------------------------------------------------------------------------------------------------------------
@need_browser
def test_a_playback_device_keeps_what_stands_in_its_way(an):
    ctl, drive = an
    dac(ctl, source="Audio device", device="sim-slow-filter", format="DSD", dsdRate=11289600)
    got = drive(ROW + """const D = QA.S.server.dac, out = {}, real = D.devices, base = { id: 'sim-slow-filter', name: 'Q', rates: [44100, 176400], dop: true };
      const see = async (x) => { QA.S.server.dac.devices = [Object.assign({}, base, x)]; QA.render(); QA.renderNow(); return text('#creator [data-fact="dac.device"] dd'); };
      for (const m of ['dac', 'thd']) { await open({ name: 'a', steps: [{ meas: m, settings: {} }] }); out[m] = [await see({}), await see({ heldElsewhere: true }), await see({ inUse: true }), await see({ speakers: true }), await see({ transport: 'AirPlay', transportAllowed: false })]; out[m].push(read('dac.dsdRate').warn); }
      QA.S.server.dac.devices = []; QA.render(); QA.renderNow(); out.none = text('#creator [data-fact="dac.device"] dd'); QA.S.server.dac.devices = real; C.close(true); return out;""")
    for m in ("dac", "thd"):
        assert got[m][:5] == ["Q", "Q (held)", "Q (in use)", "Q (loudspeakers)", "Q (AirPlay: not offered)"], (m, got[m])
        assert got[m][5] == ["⚠ Q doesn’t list 705.6 kHz, the PCM rate that carries DSD256."], (m, got[m])
    assert got["none"] == "Not attached"


@need_browser
def test_averages_that_a_run_would_refuse_are_warned_of(an):
    ctl, drive = an
    got = drive(ROW + """const at2 = (p, fft, avg) => { const S = plain(QA.S.server.settings), keep = QA.settings, d = document.createElement('div'); Object.assign(S[p], { fft, avg }); QA.settings = () => S; try { d.innerHTML = QA.panels(p); } finally { QA.settings = keep; } const r = d.querySelector('[data-ck="' + p + '.avg"]').closest('.row'); return [Array.from(r.querySelectorAll('.hint')).filter((h) => /not available/.test(h.textContent)).map((h) => [h.className, clean(h.textContent)]), Array.from(r.querySelectorAll('option:disabled')).map((o) => o.value)]; };
      return [at2('noise', 131072, 100), at2('noise', 131072, 64), at2('noise', 65536, 100), at2('thd', 1048576, 16), at2('thd', 1048576, 8), at2('gen', 262144, 64)];""")
    cause = "One run holds at most 8,388,608 samples, the averages times the FFT size. Choose a smaller FFT size."
    assert got[0] == [[["hint warn", "⚠ 100, 200, 500 and 1000 are not available. " + cause]], ["100", "200", "500", "1000"]]
    assert got[1] == [[["hint fact", "200, 500 and 1000 are not available. " + cause]], ["200", "500", "1000"]] and got[2] == got[1]
    assert got[3] == [[["hint warn", "⚠ 16 is not available. " + cause]], ["16"]] and got[4] == [[], []] and got[5][0][0][0] == "hint warn"


LEVELS = {"level": {"label": "Level", "side": "input", "default": "a", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1}, {"id": "b", "label": "2 V", "short": "2 V", "volts": 2}]}}


@need_browser
def test_a_cause_a_restriction_and_what_the_program_does_are_said_with_show_descriptions_off(an):
    ctl, drive = an
    got = drive(ROW + """const L = %s, steps = [{ meas: 'thd', settings: {} }, { meas: 'thd', ask: 'Connect the outputs again', askAfterPrevious: true, onFail: 'stop', limit: -80, settings: { path: { chan: 'Left' } } }, { meas: 'rest', seconds: 60 }, { meas: 'thd', settings: { thd: { level: { level: 'dBV' } } } }];
      const words = () => { QA.renderNow(); return clean($('#creator .cr-sheet').innerText); }, out = {}; QA.S.ui.why = false; try { const c = await open({ name: 'a', levels: L, steps }, 1); out.step = words(); await click('#creator [data-act="creator-before"]'); out.shut = text('#creator .cr-held'); C.stepOpen(2); out.rest = words(); c.before.set(c.draft.steps[3], true); C.stepOpen(3); out.follows = words(); c.before.set(c.draft.steps[0], true); C.stepOpen(0); out.auto = words();
        C.levelField('level', 'side', 'output'); await still(); out.output = words(); await open({ name: 'a', steps: [{ meas: 'thd', settings: { path: { chan: 'Left' } } }, { meas: 'fr', settings: {} }] }); out.path = text('#creator .cr-held'); C.stepOpen(1); QA.renderNow(); out.none = text('#creator .cr-held'); } finally { QA.S.ui.why = true; C.close(true); } return out;""" % json.dumps(LEVELS))
    for t in ("A power can’t be set at an input. To use a level from the device’s rating, set Level location to Device output.", "Enter the level in volts, millivolts or dBV.", "If two entries give the same level in a project, they run as one round",
              "Changes what this window shows, not the sequence.", "Save presets on the measurement’s page, under Presets.", "Shown right after the step before, whichever step comes next",
              "Runs once: in the first round, or after the last one if it changes the bench or drives the device to its limits", "The sequence also stops if this step can’t be graded because the input clipped or there was no signal"):
        assert t in got["step"], t
    assert "Runs right before the next step. Skipped if that step is turned off." in got["rest"] and "This step follows the level, so it runs in every round" in got["follows"] and "Runs once: in the first round" in got["auto"]
    assert "A quiet test tone measures the device’s gain first" in got["output"] and "wiring set by the step" in got["shut"].lower()
    assert got["path"] == "· Wiring set by the step" and got["none"] == "· No bench changes"
    assert "Its values replace the settings below." in json.loads((HERE.parent / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))["rows"]["stepPreset"] and "'stepPreset' : 'stepPresetNone'" in JS["creator.js"] and "showWhy() ? (QA.terms.rows || {})[presets" not in JS["creator.js"]


@need_browser
def test_that_saving_replaces_the_file_is_said_to_everybody(an):
    ctl, drive = an
    rid = ctl.save_recipe(seq({"meas": "thd"}, name="Replaces"), if_exists="replace")["id"]
    got = drive("""const says = () => { QA.renderNow(); const b = $('#creator .primary'); return [b.getAttribute('aria-describedby').split(' ').map((i) => clean(document.getElementById(i).textContent)).join(' '), b.disabled]; };
      await C.open({ edit: '%s' }); await still(); const a = says(); await click('#creator .cr-top .info'); const pop = await until(() => { const e = $('#infoPop'); return shown(e) && clean(e.innerText); }); QA.closePop(false); await C.open({}); await still(); const b = says(); QA.S.ui.creator.draft.name = 'New'; C.changed(); await still(); const d = says(); C.close(true); return [a, pop, b, d];""" % rid)
    assert got[0] == ["Replaces the saved file.", False] and "Save the sequence replaces its file." in got[1] and got[2] == ["Give the sequence a name first.", True] and got[3] == ["Saves it in the sequence folder.", False]


# -- 12. a Reset on a page ---------------------------------------------------------------------------------------------------------------------
@need_browser
def test_a_reset_has_its_turn_among_the_writes(an):
    """A late answer to a Reset is not drawn over a newer change, clears no newer refusal and no other setting's; one that stops
    continuous mode says so; the pulldown shows the default while the Reset is on its way."""
    ctl, drive = an
    ctl.patch_settings({"thd": {"win": "Flat top", "avg": 4}})
    got = drive("""await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.S.ui.folded = {}; QA.renderNow();
      const post = QA.post, patch = QA.patch, held = []; const hold = (f) => (u, b) => (/^\\/api\\/v1\\/settings/.test(u) ? new Promise((a, z) => held.push({ u, b, a, z })) : f(u, b)); QA.post = hold(post); QA.patch = hold(patch);
      const with_ = (o) => { const s = plain(QA.S.server.settings); Object.assign(s.thd, o); return { settings: s, changed: 1 }; }, tick = () => new Promise((r) => setTimeout(r, 30)), out = {}, toast = () => (QA.S.ui.toast || {}).text || '';
      try {
        $('#panels [data-act="setting-reset"][data-k="win"]').click(); await tick(); out.shown = QA.valueNow('thd', 'win'); QA.set('thd', 'avg', 8); await tick(); held[1].a(with_({ win: 'Flat top', avg: 8 })); await tick(); held[0].a(with_({ win: 'Hann', avg: 4 })); await tick(); out.newer = [QA.settings().thd.avg, held.map((x) => x.u)];
        held.length = 0; QA.S.server.settings.thd.win = 'Flat top'; QA.render(); QA.renderNow(); $('#panels [data-act="setting-reset"][data-k="win"]').click(); await tick(); QA.writeChoice({ thd: { win: 'Bartlett' } }, 'thd', 'win', 'Bartlett'); await tick(); held[1].z(new Error('thd.win: refused for the test')); await tick(); held[0].a(with_({ win: 'Hann' })); await tick(); out.refusal = Object.keys(QA.S.ui.fieldErr);
        QA.S.ui.fieldErr = { 'thd.freq': { text: 'No.', typed: 'x' }, 'thd.avg': { text: 'No.', typed: 'y' } }; held.length = 0; QA.render(); QA.renderNow(); $$('#panels .panel-defaults').find((x) => /thd.avg/.test(x.dataset.keys)).click(); await tick(); held[0].a(Object.assign(with_({ avg: 1 }), { liveStopped: 'the averages changed' })); await tick(); out.others = Object.keys(QA.S.ui.fieldErr); out.live = toast();
      } finally { QA.post = post; QA.patch = patch; QA.S.ui.fieldErr = {}; } return out;""")
    assert got["shown"] == "Hann" and got["newer"] == [8, ["/api/v1/settings/defaults", "/api/v1/settings"]]
    assert got["refusal"] == ["thd.win"] and got["others"] == ["thd.freq"] and got["live"] == "Continuous mode stopped: the averages changed"


# -- 13, 14, 15 --------------------------------------------------------------------------------------------------------------------------------------
@need_browser
def test_a_figure_that_reads_as_its_default_is_given_the_digits_that_part_them(an):
    ctl, drive = an
    run = ROW + "const out = []; for (const v of [-0.04, -0.4, 0]) { await open({ name: 'a', steps: [{ meas: 'thd', settings: { thd: { level: v } } }] }); const x = read('thd.level'); out.push([x.field, x.line]); } C.close(true); return out;"
    assert drive(run) == [["−0.04", "Default 0.0 dBV · Reset"], ["−0.4", "Default 0.0 dBV · Reset"], ["0.0", None]]
    ctl.patch_settings({"path": {"genUnit": "dBrG", "genRef": -10.0}})
    assert drive(run)[0] == ["9.96", "Default 10.0 dBrG · Reset"]
    ctl.patch_settings({"path": {"genUnit": "dBV", "genRef": 0.0}})


@need_browser
def test_everything_that_a_screen_reader_meets_has_a_name_of_its_own(an):
    ctl, drive = an
    dac(ctl)
    rid = ctl.save_recipe(seq({"meas": "thd"}, name="Names"), if_exists="replace")["id"]
    told = """const told = (e) => (e.getAttribute('aria-describedby') || '').split(' ').filter(Boolean).map((i) => clean((document.getElementById(i) || {}).textContent)).join(' ');
"""
    got = drive(ROW + told + """const out = {}; await open({ name: 'a', steps: [{ meas: 'dac', settings: { dac: { inputBits: 20 } } }] }); const r = rowOf('dac.inputBits'); out.other = [r.querySelector('select').getAttribute('aria-label'), r.querySelector('input').getAttribute('aria-label')]; out.fold = told($('#creator [data-act="creator-before"]')); C.close(true); return out;""")
    dac(ctl, source="Analyzer outputs")
    got.update(drive(ROW + told + """const out = {}; await open({ name: 'a', steps: [{ meas: 'tvf', limit: false, onFail: 'stop', settings: { tvf: { pts: 'N', count: 7 } } }] }); const n = $('#creator [data-set="tvf.count"]').closest('.row-in'); out.nested = [n.querySelector('.own-line button').getAttribute('aria-label'), n.querySelector('input').getAttribute('aria-label')];
      await click('#creator [data-act="creator-limit-add"]'); await still(); out.orphans = $$('#creator label.rl').filter((l) => !l.htmlFor || !document.getElementById(l.htmlFor)).map(text); out.check = told($('#creator [data-cs="graded"]')); C.stepField(0, 'graded', 'yes'); C.stepField(0, 'onFail', 'stop'); await still(); out.never = told($('#creator [data-cs="onFail"]')); C.stepField(0, 'limit', '-50'); await still(); out.fail = told($('#creator [data-cs="onFail"]'));
      await C.open({ edit: '%s' }); await still(); const n0 = QA.saidLog.length; C.write(0, 'thd', 'freq', '2k'); await still(); C.write(0, 'thd', 'freq', '3k'); await still(); out.said = QA.saidLog.slice(n0).filter((x) => /Unsaved/.test(x)); C.close(true); return out;""" % rid))
    assert got["other"] == ["DUT input word length", "DUT input word length, other value"] and got["fold"] == "· No bench changes"
    assert got["nested"][0] == "Reset " + ST.SCHEMA["tvf"]["count"].label[:1].lower() + ST.SCHEMA["tvf"]["count"].label[1:] and got["nested"][1] == "Sweep points"
    assert got["orphans"] == [] and got["check"] == "This step is never graded" and got["never"] == "Limits is off in the project, so this step is not graded and never stops the sequence" and "The sequence also stops if" in got["fail"] and got["said"] == ["Unsaved: changed since it was saved"]


MOST = 1.6                                              # how much taller one stack may be than the other
STACK = PT.STACKS + "const sides = () => { const S = $$('#creator .cr-stack'), out = {}; S.forEach((s, i) => Array.from(s.children).forEach((p) => { out[clean(p.querySelector('.panel-fold b').textContent)] = S.length > 1 ? i : null; })); return [out, S.map((s) => Math.round(s.children[s.children.length - 1].getBoundingClientRect().bottom - s.getBoundingClientRect().top))]; };\n"


@need_browser
def test_a_card_never_changes_its_stack_and_the_two_are_near_one_height(an):
    """Over every measurement as it is opened: before the app's answer and after it, with a DAC and without, in the states that add a
    card; and the taller stack of the usual case no more than MOST times the other."""
    ctl, drive = an
    seen = {}
    more = {"tvf": [{"source": "Outside source"}, {"pts": "Custom"}], "tvl": [{"plan": "Custom"}], "zout": [{"side": "Input"}], "imd": [{"std": "Multitone"}, {"std": "Three-tone"}], "gen": [{"signal": "File"}], "lowlevel": [{"what": "All"}], "thd": [{"wave": "Off: listen only"}], "noise": [{"avg": 4}]}
    heights = {}
    for source in ("Analyzer outputs", "Test files"):
        dac(ctl, source=source)
        got = drive(STACK + """const more = %s, out = {}; for (const m of QA.MEAS.filter((x) => x !== 'imp')) { const a = []; for (const x of [{}].concat(more[m] || [])) for (const first of [{}, { dac: { source: 'Test files' } }]) { if (QA.S.ui.creator) C.close(true); const c = C.openImport({ name: 'a', steps: [{ meas: 'noise', settings: first }, { meas: m, settings: { [m]: x } }] }, null, 'a.json'); c.open = 1; QA.renderNow(); a.push(sides()); await still(); a.push(sides()); } out[m] = a; } C.close(true); return out;""" % json.dumps(more))
        for m, states in got.items():
            for cards, _ in states:
                for t, i in cards.items():
                    if i is not None:
                        assert seen.setdefault((m, t), i) == i, (m, t, source, states)
            heights[(m, source)] = states[1][1]
    # (the measurements that only a DAC plays, with a DAC; a pair under 300 px apart is near enough, however short)
    off = {k: h for k, h in heights.items() if len(h) == 2 and max(h) > MOST * min(h) and max(h) - min(h) > 300 and not (k[0] in ST.DAC_ONLY and k[1] == "Analyzer outputs")}
    assert not off, off


@need_browser
def test_a_marked_row_has_one_bar_and_the_band_and_its_weighting_one_form(an):
    ctl, drive = an
    run = ROW + """await open({ name: 'a', steps: [{ meas: 'tvf', settings: { tvf: { pts: 'N', count: 7, band: '22-22k' } } }] }); const n = $('#creator .row-in.away'), r = n.closest('.row'), S = getComputedStyle(n), R = getComputedStyle(r), c = box(r.querySelector('select')), inner = box(n), out = { bars: [S.boxShadow !== 'none', R.boxShadow !== 'none'], in: inner.left >= c.left - 1 && inner.right <= box(r).right + 0.5 };
      const form = (k) => { const x = rowOf('tvf.' + k), l = box(x.firstElementChild), s = box(x.children[1]); return l.right <= s.left + 1 ? 'left' : 'top'; }; out.form = [form('band'), form('weight')]; const f = rowOf('tvf.start').querySelector('.field'), sp = f.querySelector('span'); out.unit = Math.round(box(sp).left - box(f).left); out.right = Math.round(box(rowOf('tvf.start').querySelector('.field')).width); C.close(true); return out;"""
    for W in (1440, 1280):
        got = drive(run, W)
        assert got["bars"] == [False, True] and got["in"] and got["form"] == ["left", "left"], (W, got)
        assert got["right"] <= (200 if W == 1440 else 150), (W, got)


# -- 17. the controls as a person uses them -----------------------------------------------------------------------------------------------------------
@need_browser
def test_the_entries_of_the_pulldowns_write_what_they_say(an):
    """An entry chosen, Project, Other value; a typed 0; the generator's file; each as the draft and the file hold it."""
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """const c = await open({ name: 'Entries', steps: [{ meas: 'dac', settings: {} }, { meas: 'gen', settings: { gen: { signal: 'File' } } }, { meas: 'thd', limit: false, settings: { thd: { level: -20, win: 'Flat top' }, dac: { bits: 16 } } }] }), out = [];
      await pickOf('dac.rate', '192 kHz'); await still(); out.push(own(0)); await pickOf('dac.rate', 'Project · 96 kHz'); await still(); out.push(own(0)); await pickOf('dac.rate', '96 kHz'); await still(); out.push(own(0)); await pickOf('dac.inputBits', 'Other value'); out.push(own(0)); await type('dac.inputBits', '0'); await still(); out.push(own(0), read('dac.inputBits'));
      C.stepOpen(1); await still(); await pickOf('gen.file', 'Other value'); await type('gen.file', '/x/tone.wav'); await still(); out.push(own(1), read('gen.file').chosen); await pickOf('gen.file', 'Project · not entered'); await still(); out.push(own(1));
      C.stepOpen(2); await still(); await click('#creator [data-act="creator-limit-add"]'); await still(); out.push(c.draft.steps[2].limit); $('#creator [data-act="creator-step-defaults"]').click(); await still(); out.push(own(2), c.draft.steps[2].limit); const r = await C.save(); out.push(r && r.id); return out;""")
    assert got[:5] == [{"dac": {"rate": 192000}}, {}, {"dac": {"rate": 96000}}, {"dac": {"rate": 96000}}, {"dac": {"rate": 96000, "inputBits": 0}}], got[:5]
    assert got[5]["chosen"] == "Other value" and got[5]["field"] == "" and got[5]["line"] == "Set in this step · Use project"
    assert got[6:9] == [{"gen": {"signal": "File", "file": "/x/tone.wav"}}, "Other value", {"gen": {"signal": "File"}}] and got[9:12] == [False, {"thd": {"level": -20}}, False]
    saved = json.loads((Path(ctl.recipe_folder()) / f"{got[12]}.json").read_text(encoding="utf-8"))["steps"]
    assert [s["settings"] for s in saved] == [{"dac": {"rate": 96000, "inputBits": 0}}, {"gen": {"signal": "File"}}, {"thd": {"level": -20.0}}] and saved[2]["limit"] is False


# == the closing read of the arrangement ======================================================================================================
# -- a step that may run either way ---------------------------------------------------------------------------------------------------------------
G, D = "Used when this step runs through the analyzer’s outputs.", "Used when this step runs through the DAC."
# each card of the open step with its note and the settings in it, and the line at the top
CARDS = ROW + """const cards = () => { QA.renderNow(); return $$('#creator .cr-stack > .panel').map((p) => [clean(p.querySelector('.panel-fold b').textContent), text(p.querySelector('.cr-route')), Array.from(p.querySelectorAll('[data-set], [data-cr-key]')).map((e) => e.dataset.set || e.dataset.crKey).filter((k, i, a) => a.indexOf(k) === i)]); };
const both = () => ({ top: text('#creator .cr-either'), cards: cards(), facts: $$('#creator [data-fact]').map((e) => e.dataset.fact) }), has = (x, gk) => x.cards.filter((c) => c[2].indexOf(gk) >= 0).map((c) => c[1]);
"""
LEVELS2 = {"level": {"label": "Level", "side": "output", "default": "a", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "2 V", "short": "2 V", "volts": 2.0}]}}
AO, AD, TF = "Analyzer outputs", "Audio device", "Test files"


def src(v=None, meas="noise", **more):
    return dict({"meas": meas, "name": "", "settings": {"dac": {"source": v}} if v else {}}, **more)


# (the project's source, the steps, the step asked about, the levels: whether it may play the generator, and through a DAC)
MAY = [(AO, [src(AD), src(meas="tvl")], 1, None, (True, True)), (TF, [src(AO), src(meas="imd")], 1, None, (True, True)), (AO, [src(), src(meas="thd")], 1, None, (True, False)),
       (TF, [src(), src(meas="thd")], 1, None, (False, True)), (TF, [src(AD), src(meas="thd")], 1, None, (False, True)), (AO, [src(AO), src(meas="thd")], 1, None, (True, False)),
       (AO, [src(AD), src(AO, "thd")], 1, None, (True, False)), (TF, [src(AO), src(TF, "thd")], 1, None, (False, True)),
       # a step after it matters in a second round alone; one between them that sets the other source stands for some choices only
       (AO, [src(meas="thd"), src(AD)], 0, None, (True, False)), (AO, [src(meas="thd"), src(AD)], 0, LEVELS2, (True, True)), (TF, [src(AO), src(AD), src(meas="thd")], 2, None, (True, True)),
       # one whose result it uses runs whenever it runs: a DAC check before it, and the step before where it says so
       (AO, [src(TF, "dac"), src(meas="thd")], 1, None, (False, True)), (AO, [src(TF), src(meas="thd", usesPrevious=True)], 1, None, (False, True)), (AO, [src(AD), src(TF, "dac"), src(AO), src(meas="thd")], 3, None, (True, True)),
       # a measurement of one route alone
       (TF, [src(AO), src(meas="nmod")], 1, None, (False, True)), (AO, [src(AD), src(meas="fr")], 1, None, (True, False))]


@need_browser
def test_which_outputs_a_step_may_play_is_worked_out_over_every_choice_of_the_other_steps(an):
    """The program's rule and the window's are one, over the table; and the program's, against the run's own check before it with
    every choice of the steps that are turned off."""
    from itertools import combinations
    ctl, drive = an
    for project, steps, i, levels, want in MAY:
        dac(ctl, source=project)
        raw = {"name": "x", "steps": steps, **({"levels": levels} if levels else {})}
        assert RC.may_play(steps, i, ctl.settings, RC.goes_round(raw)) == want, (project, steps, i)
        got = drive("const c = await open(%s, %d), m = C.mayPlay(c, %d), x = [m.generator, m.dac], a = c.check.steps[%d].setup.may; C.close(true); return [x, [a.generator, a.dac]];" % (json.dumps(raw), i, i, i))
        assert got == [list(want)] * 2, (project, steps, i, got)
        met = set()
        for n in range(len(steps)):
            for off in combinations([k for k in range(len(steps)) if k != i], n):
                for every in ((None, "level") if levels else (None,)):
                    clean = dict(RC.check(raw), id="x", kind="user")
                    passes = [LV.apply(clean, {"level": e} if e else None) for e in (("a", "b") if every else (None,))]
                    for p in passes:
                        ctl._mark_off(p, [], list(off), "you", clean["steps"])
                    passes, plan, *_ = ctl._plan_rounds(passes, every)
                    dacs: list = []
                    ctl._recipe_unfit(clean, passes, plan, ctl.settings, dac_runs=dacs)
                    met |= {x in [y[:2] for y in dacs] for x in plan if x[1] == i}
        assert (steps[i]["meas"] == "nmod" or (False in met) <= want[0]) and (True in met) <= want[1], (project, steps, i, met, want)
        if not levels and steps[i]["meas"] not in ("nmod", "fr"):
            assert met == ({False} if want[0] else set()) | ({True} if want[1] else set()), (project, steps, i, met, want)


@need_browser
def test_a_step_that_may_run_either_way_shows_the_settings_of_both(an):
    """(a) In an analyzer project, a level sweep after a step that sets a DAC's source: with that step turned off it plays the
    analyzer's outputs through a list that it doesn't state. (b) In a DAC project, a step after one that sets the analyzer's outputs:
    with that one turned off it plays through the DAC at the app's level. Each set under its note, the reason at the top."""
    ctl, drive = an
    ctl.patch_settings({"session": {"dut": "device", "load": 8}})
    dac(ctl, source=AO)
    a = drive(CARDS + """const c = await open({ name: 'a', steps: [{ meas: 'noise', settings: { dac: { source: 'Audio device' } } }, { meas: 'tvl', settings: { tvl: { plan: 'Custom', drive: 'Output watts', stopAt: 3 }, dac: { level: -3 } } }] }, 1); const x = both(); x.list = read('tvl.list') || { field: ($('#creator [data-set="tvl.list"]') || {}).value }; x.level = read('dac.level').field; x.said = said();
      $('#creator [data-act="creator-step-defaults"]').click(); await still(); x.step = own(1); C.close(true); return x;""")
    assert a["top"] == "This step runs through the DAC or through the analyzer’s outputs. Step 1 sets Signal source when it runs.", a["top"]
    has = lambda x, gk: [c[1] for c in x["cards"] if gk in c[2]]      # noqa: E731
    for k in ("freq", "drive", "plan", "list", "stopAt", "nest", "range", "dwell", "settle", "floor", "fft", "avg", "win", "band"):
        assert has(a, f"tvl.{k}") == [G], (k, a["cards"])
    for k in ("format", "rate", "bits", "dither", "seed", "level", "capture", "acquisitionS"):
        assert has(a, f"dac.{k}") == [D], (k, a["cards"])
    assert a["list"]["field"] == "0.01, 0.03, 0.1, 0.3, 1, 3, 10" and a["level"] == "-3" and {"path.chan", "analyzer.rate", "dac.source"} <= set(a["facts"])
    assert a["said"] == ["Signal source: Audio device (Project: Generator)", "Sweep levels: Custom list (Default: Uniform steps)", "Level control: DUT output power (Default: Generator)", "THD+N stop threshold: 3 % (Default: Off)", "Generator level: −3 dBFS (Default: −1 dBFS)"] and a["step"] == {}, (a["said"], a["step"])
    dac(ctl, level=-20.0)
    b = drive(CARDS + "await open({ name: 'a', steps: [{ meas: 'noise', settings: { dac: { source: 'Analyzer outputs' } } }, { meas: 'imd', settings: {} }] }, 1); const x = both(); x.level = read('dac.level').field; x.own = read('imd.level').field; C.stepOpen(0); await still(); x.first = both(); C.write(0, 'dac', 'source', 'Test files'); await still(); C.stepOpen(1); await still(); x.only = both().top; C.write(0, 'dac', 'source', 'Analyzer outputs'); QA.renderNow(); x.soon = [read('dac.level').field, C.checked()]; C.close(true); return x;")
    assert b["top"] and has(b, "dac.level") == [D] and has(b, "imd.level") == [G] and has(b, "imd.lowTone") == [G] and b["level"] == "-1" and b["own"].replace("−", "-") == "-6.0" and "dac.player" in b["facts"], b
    assert b["first"]["top"] is None and all(c[1] is None for c in b["first"]["cards"]) and not has(b["first"], "dac.level") and b["only"] is None and b["soon"] == ["-1", False]      # (its own source: one way, no note)


@need_browser
def test_what_a_dac_run_takes_of_the_measurement_s_own_cards_is_said_and_never_missing(an):
    """A card that both use says which of its settings the DAC run takes; the settings that only a DAC run would read (Sweep points
    beside a log sweep, the duration of a log made by hand) have a card of their own; the cards stand as ever at both widths."""
    ctl, drive = an
    dac(ctl)
    steps = {"thd": {}, "tvf": {"pts": "3"}, "tvl": {}, "noise": {}, "imd": {}, "xtalk": {"method": "Sweep", "pts": "3"}, "trend": {"by": "By hand"}}
    run = PT.STACKS + CARDS.replace("const read =", "const rowRead =") + """const out = {}; for (const [m, x] of Object.entries(%s)) { await open({ name: 'a', steps: [{ meas: 'noise', settings: { dac: { source: 'Analyzer outputs' } } }, { meas: m, settings: { [m]: x } }] }, 1); out[m] = [cards(), read()]; } C.close(true); return out;""" % json.dumps(steps)
    for W in (1440, 1280):
        got = drive(run, W)
        for m, (cards, x) in got.items():
            assert all(c[1] for c in cards), (m, cards)
            assert not x["empty"] and x["narrow"] == 0 and not x["holes"] and not x["overlaps"] and x["right"] and x["level"], (W, m, x)
            every = [k for c in cards for k in c[2]]
            assert len(every) == len(set(every)), (m, every)
            for k in ST.dac_own_reads(m):
                if (m, k) not in (("noise", "mains"), ("tvf", "perOct"), ("tvf", "count"), ("tvf", "list")):          # (the project's; and those of another choice of Sweep points)
                    assert f"{m}.{k}" in every, (m, k)
        note = lambda m, k: next(c[1] for c in got[m][0] if f"{m}.{k}" in c[2])      # noqa: E731
        assert note("tvf", "start") == G + " Start frequency, Stop frequency, Sweep points and Spacing also apply when it runs through the DAC.", note("tvf", "start")
        assert note("thd", "fft") == G + " FFT size and Window also apply when it runs through the DAC." and note("thd", "level") == G
        assert note("xtalk", "pts") == D and note("xtalk", "len") == G + " Start frequency and Stop frequency also apply when it runs through the DAC."
        assert note("trend", "duration") == note("trend", "every") == D and note("trend", "what") == G


# -- a level worked out from one that is measured --------------------------------------------------------------------------------------------------
L1 = {"meas": "thd", "name": "Tone", "settings": {"dac": {"level": {"fromL1": -20}}}}


@need_browser
def test_a_level_under_a_measured_one_is_never_shown_or_saved_as_a_figure_that_the_run_does_not_play(an, monkeypatch):
    ctl, drive = an
    dac(ctl)
    look = ROW + """const tok = (gk) => { QA.renderNow(); const r = $('#creator [data-cr-key="' + gk + '"]'); return r && [r.querySelector('input').value, clean(r.querySelector('.hint.fact:not(.own-line)').innerText), r.querySelector('input').readOnly]; }, plainly = async () => { QA.renderNow(); $('#creator [data-act="creator-plain"]').click(); await still(); await new Promise((r) => setTimeout(r, 150)); QA.renderNow(); };
      const L1 = %s, out = {};""" % json.dumps(L1)
    # known: L1 of the project's last check for this device and format, −6.126 dBFS; the figure that is saved is the one shown, never above it
    monkeypatch.setattr(ctl, "_l1_of", lambda s: -6.126 if s["dac"]["format"] == "PCM" else None)
    k = drive(look + "await open({ name: 'a', steps: [L1] }); out.row = tok('dac.level'); await plainly(); out.own = own(); await open({ name: 'a', steps: [Object.assign({}, L1, { settings: { dac: { level: { fromL1: -20 }, format: 'DSD' } } })] }); out.dsd = tok('dac.level'); C.close(true); return out;")
    assert k["row"][0] == "-26.13" and k["row"][1].startswith("20 dB under L1") and k["own"] == {"dac": {"level": -26.13}}, k
    assert k["dsd"][0] == "-20", k                                                              # (re 0 dB SA-CD: no L1 in it)
    # not known: a DAC check of the sequence measures it, the format hangs on another step, or no check has found it
    u = drive(look + """for (const [k, steps] of [['measured', [{ meas: 'dac', name: 'Check' }, L1]], ['hangs', [{ meas: 'noise', settings: { dac: { rate: 44100 } } }, L1]]]) { await open({ name: 'a', steps }, 1); out[k] = tok('dac.level'); }
      await plainly(); const fld = () => $('#creator input[data-set="dac.level"]'); out.open = [fld() && fld().value, own(1).dac.level, document.activeElement === fld()]; await type('dac.level', ''); await still(); out.empty = [tok('dac.level'), own(1).dac.level]; await plainly(); await type('dac.level', 'loud'); out.bad = [read('dac.level').bad, own(1).dac.level]; await type('dac.level', '-31'); await still(); out.typed = [own(1).dac.level, read('dac.level').field]; C.close(true); return out;""")
    assert u["measured"][0] == "—" and u["measured"][1].startswith("20 dB under L1") and "Step 1 measures the DAC's maximum input level when the sequence runs." in u["measured"][1], u
    assert u["hangs"][0] == "—" and u["hangs"][1].endswith("The DAC's maximum input level depends on its format and connection, which other steps of the sequence can change."), u
    assert u["open"] == ["", {"fromL1": -20}, True] and u["empty"] == [u["hangs"], {"fromL1": -20}] and "isn’t a value in dBFS" in u["bad"][0][0] and u["bad"][1] == {"fromL1": -20} and u["typed"] == [-31, "-31"], u
    monkeypatch.setattr(ctl, "_l1_of", lambda s: None)
    n = ctl.check_recipe({"name": "x", "steps": [L1]})["steps"][0]
    assert n["preview"]["dac"]["level"] is None and "no DAC check in the project has found the DAC's maximum input level" in n["why"]["dac"]["level"]


def test_a_level_from_a_gain_that_a_step_measures_has_no_figure_before_the_run(ctl):
    """The same of the other value that hangs on a step before: the output for so many millivolts in, from the gain it measures."""
    snr = {"meas": "noise", "name": "SNR", "settings": {"noise": {"snrRef": {"fromGain": {"mv": 5, "else": -6.0}}}}}
    ask = lambda *steps: ctl.check_recipe({"name": "x", "steps": list(steps)})["steps"][-1]      # noqa: E731
    assert ask(snr)["preview"]["noise"]["snrRef"] == -6.0                                           # (none before it: a run takes the other value)
    got = ask({"meas": "thd"}, snr)
    assert got["preview"]["noise"]["snrRef"] is None and got["why"]["noise"]["snrRef"] == "step 1 measures the gain when the sequence runs"


# -- Reset all between its two clicks ----------------------------------------------------------------------------------------------------------------
@need_browser
def test_reset_all_never_takes_out_more_than_its_first_click_showed(an):
    """The project's Signal source changed between the two clicks, so that a level that was hidden is listed: the second click is a
    first one again. A change that alters nothing of the list leaves it armed, and the wait still ends it."""
    ctl, drive = an
    dac(ctl)
    got = drive(ROW + """const c = await open({ name: 'a', steps: [{ meas: 'thd', settings: { thd: { level: -40, win: 'Flat top' } } }] }), btn = () => { QA.renderNow(); return $('#creator [data-act="creator-reset-all"]'); }, out = {};
      btn().click(); await until(() => c.resetArm); out.list = said(); out.armed = text(btn()); await QA.patch('/api/v1/settings', { dac: { source: 'Analyzer outputs' } }); await until(() => QA.S.server.settings.dac.source === 'Analyzer outputs'); btn().click(); await still(); await new Promise((r) => setTimeout(r, 60)); out.second = [own(), said(), text(btn())];
      btn().click(); await until(() => !own().thd); out.third = own();
      await open({ name: 'a', steps: [{ meas: 'thd', settings: { thd: { win: 'Flat top' } } }] }); btn().click(); await until(() => QA.S.ui.creator.resetArm); await QA.patch('/api/v1/settings', { session: { device: 'Another' } }); await until(() => QA.S.server.settings.session.device === 'Another'); QA.render(); QA.renderNow(); await still(); out.same = text(btn()); await new Promise((r) => setTimeout(r, 6300)); out.later = text(btn()); C.close(true); return out;""")
    assert got["list"] == ["Window: Flat top (Default: Hann)"] and got["armed"] == "Click again to reset all"
    assert got["second"] == [{"thd": {"level": -40, "win": "Flat top"}}, ["Generator level: −40 dBV (Default: 0 dBV)", "Window: Flat top (Default: Hann)"], "Click again to reset all"], got["second"]
    assert got["third"] == {} and got["same"] == "Click again to reset all" and got["later"] == "Reset all"


# -- the settings writes of the window, one at a time -------------------------------------------------------------------------------------------------
@need_browser
def test_the_writes_of_the_settings_go_out_one_at_a_time_in_the_order_made(an):
    """A Reset of the level, its request slow, and −40 dBV typed at once: the server ends at −40. The next write is sent once the one
    before is answered or has failed, also with the sequence editor open; one that is never answered holds the others for a while
    alone; a Stop waits for nothing, and a Run that waited goes no more."""
    ctl, drive = an
    ctl.patch_settings({"thd": {"level": -20.0}})
    wire = """const real = window.fetch, log = [], held = []; let mode = 'hold'; window.fetch = (u, o) => { const w = o && o.method !== 'GET' && !/\/(view|window|recipes\/check)$/.test(u); if (!w) return real(u, o); log.push(o.method + ' ' + u.replace('/api/v1/', '') + ' ' + o.body); if (!/settings/.test(u)) return Promise.resolve(new Response('{}', { headers: { 'Content-Type': 'application/json' } })); return mode === 'pass' ? real(u, o) : new Promise((a, z) => held.push({ go: () => real(u, o).then(a, z), fail: () => z(new Error('no line')) })); };
      const tick = (ms) => new Promise((r) => setTimeout(r, ms === undefined ? 40 : ms)), out = {};
"""
    got = drive("await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.S.ui.folded = {}; QA.renderNow();" + wire + """try {
        $('#panels [data-act="setting-reset"][data-k="level"]').click(); await tick(0); QA.set('thd', 'level', -40); await tick(); out.one = log.slice(); held.reverse(); while (held.length) { held.shift().go(); await tick(250); } await QA.settled(); out.sent = log.slice(); out.level = QA.settings().thd.level;
        log.length = 0; await C.open({}); QA.set('thd', 'avg', 2); QA.set('thd', 'avg', 4); QA.actions['settings-undo'](); QA.post('/api/v1/run', { measurement: 'thd' }).catch(() => 0); QA.post('/api/v1/outputs/off', {}); await tick(); out.stop = log.slice(); C.close(true);
        held.shift().fail(); await tick(); out.failed = log.slice(); mode = 'pass'; held.shift().go(); await QA.settled(); await until(() => log.length === 4 && !QA.moving); await tick(100); out.all = log.slice();
        log.length = 0; mode = 'hold'; QA.TURN_MS = 200; QA.set('thd', 'avg', 8); QA.set('thd', 'avg', 1); await tick(); out.silent = log.length; await tick(400); out.on = log.slice(); held.forEach((h) => h.fail()); await QA.settled();
      } finally { window.fetch = real; QA.TURN_MS = 30000; QA.S.ui.fieldErr = {}; } return out;""")
    reset, level = 'POST settings/defaults {"keys":["thd.level"]}', 'PATCH settings {"thd":{"level":-40}}'
    assert got["one"] == [reset] and got["sent"] == [reset, level] and got["level"] == -40 and ctl.settings["thd"]["level"] == -40.0, got
    avg = 'PATCH settings {"thd":{"avg":%d}}'
    assert got["stop"] == [avg % 2, "POST outputs/off {}"] and got["failed"] == got["stop"] + [avg % 4], got
    assert got["all"] == got["failed"] + ["POST settings/undo {}"], got["all"]
    assert got["silent"] == 1 and got["on"] == [avg % 8, avg % 1], got


# The window's requests held at the wire: `hold` says which wait (their lines, "PATCH settings"), each answered or refused by hand; the
# others are answered at once, and none reaches the app. `said()`: what the line at the foot has said since the last call
WIRE = r"""const real = window.fetch, log = [], held = [], reads = []; let hold = /^PATCH/, heard = QA.toastLog.length, hookup = null;
      const answer = (b, status) => new Response(JSON.stringify(b || {}), { status: status || 200, headers: { 'Content-Type': 'application/json' } });
      window.fetch = (u, o) => { const verb = (o && o.method) || 'GET', line = verb + ' ' + u.replace('/api/v1/', ''); if (verb === 'GET') { if (u === '/api/v1/state') reads.push(u); if (u !== '/api/v1/hookup') return real(u, o); const h = () => answer(Object.assign({}, QA.S.server.hookup, { confirmed: true })); return hookup ? hookup.then(h) : Promise.resolve(h()); }
        if (/(view|window|check)$/.test(u)) return real(u, o); log.push(line); if (!hold.test(line)) return Promise.resolve(answer());
        return new Promise((a, z) => held.push({ line, ok: () => a(answer()), no: (m, code) => a(answer({ error: { code: code || 'refused', message: m } }, code ? 409 : 400)), dead: () => z(new Error('no line')), go: () => real(u, o).then(a, z) })); };
      const tick = (ms) => new Promise((r) => setTimeout(r, ms === undefined ? 40 : ms)), said = () => { const n = QA.toastLog.slice(), out = n.slice(Math.max(0, n.length - 4)); QA.toastLog.length = 0; return out; }, avg = (n) => { QA.set('thd', 'avg', n); };
      const clear = async () => { held.splice(0).forEach((h) => h.ok()); await tick(); held.splice(0).forEach((h) => h.ok()); await tick(); log.length = 0; reads.length = 0; QA.S.ui.fieldErr = {}; said(); }, post = (p, b) => { QA.post('/api/v1/' + p, b || {}).catch(QA.fail); }, out = {};
      await QA.put('/api/v1/view', { page: 'thd' }); await until(() => QA.page() === 'thd'); QA.S.ui.sheet = null; await clear();
      try {"""
DONE = "} finally { window.fetch = real; QA.TURN_MS = 30000; QA.S.ui.fieldErr = {}; QA.S.ui.sheet = null; } return out;"
HELD = "A test sequence is running. Settings can be changed when it has ended."


@need_browser
def test_a_change_refused_because_a_sequence_runs_has_its_turn_and_no_more(an):
    """The refusal (409 busy) lets the next change go, a limit among them; what waited for the refused change is not sent and says
    why; Stop waits for nothing. A sequence asked for behind a change still waits for it, and a change made after that waits for the
    sequence's answer."""
    ctl, drive = an
    got = drive(WIRE + """avg(2); QA.set('limits', 'thd', -50); post('setup/export', { path: '/x' }); post('outputs/off'); await tick(); out.first = log.slice();
        held.shift().no('%s', 'busy'); await tick(); out.second = log.slice(); out.err = QA.S.ui.fieldErr['thd.avg']; out.said = said(); held.shift().ok(); await tick(); out.third = log.slice(); await clear();
        hold = /^(PATCH|POST recipes)/; avg(4); post('recipes/x/run'); QA.set('limits', 'thd', -60); await tick(); out.order = [log.slice()]; held.shift().ok(); await tick(); out.order.push(log.slice()); held.shift().ok(); await tick(); out.order.push(log.slice()); await clear();""" % HELD + DONE)
    change, stop, run = "PATCH settings", "POST outputs/off", "POST recipes/x/run"
    assert got["first"] == [change, stop] and got["second"] == got["third"] == [change, stop, change], got
    assert got["err"] == {"text": HELD + " Not changed."} and any(HELD in x and x.startswith("The project settings were not exported because") for x in got["said"]), got
    assert got["order"] == [[change], [change, run], [change, run, change]], got["order"]


STARTS = {"run": "QA.actions.single()", "live": "QA.actions.live()", "repeat": "QA.actions.repeat()", "recipe": "post('recipes/x/run')"}


@need_browser
def test_a_stop_takes_the_starts_that_wait_out_of_the_queue(an):
    """A start behind a change that is not answered yet, then a stop: the stop goes at once, and the start never goes, with nothing said.
    The changes that wait stay, and a start made after the stop goes. The same where the stop comes while Run still reads the hookup."""
    ctl, drive = an
    stops = {"off": "QA.actions['outputs-off']()", "live": "{ QA.S.server.live = { measurement: 'thd' }; QA.actions.stop(); QA.S.server.live = null; }", "cancel": "post('jobs/j1/cancel')",
             "revoke": "QA.actions['hookup-revoke']()", "release": "post('dac/release')", "leave": "QA.actions.disconnect()"}
    pairs = [(a, "off") for a in STARTS] + [("run", b) for b in list(stops)[1:]]
    got = drive(WIRE + "".join("avg(2); await tick(); %s; await tick(); avg(4); %s; await tick(); out['%s %s'] = [log.slice()]; held.shift().ok(); await tick(); held.shift().ok(); await tick(); out['%s %s'].push(log.slice(), said(), !!$('.bar [data-act=\"run\"]')); await clear();\n"
                               % (STARTS[a], stops[b], a, b, a, b) for a, b in pairs) + """
        QA.actions.single(); await tick(); out.after = log.slice(); await clear();
        let free; hookup = new Promise((r) => { free = r; }); QA.actions.single(); QA.actions['outputs-off'](); await tick(); free(); await tick(); hookup = null; out.reading = [log.slice(), said()];""" + DONE)
    sent = {"off": "outputs/off", "live": "live/stop", "cancel": "jobs/j1/cancel", "revoke": "hookup/revoke", "release": "dac/release", "leave": "disconnect"}
    for a, b in pairs:
        now, then, said, button = got[f"{a} {b}"]
        assert now == ["PATCH settings", "POST " + sent[b]] and then == now + ["PATCH settings"] and said == [] and button, (a, b, got[f"{a} {b}"])
    assert got["after"] == ["POST run"] and got["reading"] == [["POST outputs/off"], []], got


# what waits behind a change, and how the line at the foot starts where it is not sent
WAITS = {"POST run": "The run was not started", "POST repeat": "The run was not started", "POST live/start": "Continuous mode was not started", "POST recipes/x/run": "The sequence was not started",
         "PUT presets/thd": "The preset was not saved", "POST setup/export": "The project settings were not exported", "POST project/export": "The project was not exported",
         "POST project/save-as": "The copy of the project was not saved", "POST project/close": "The project was not closed", "DELETE project": "The project was not moved to the Trash",
         "POST projects": "The new project was not created", "POST projects/open": "The project was not opened", "POST projects/import": "The project was not imported"}


@need_browser
def test_what_waits_behind_a_change_that_is_not_made_is_not_sent_and_the_line_at_the_foot_says_why(an):
    """Refused, with the app gone, or not answered in time: a start, a preset, an export, a change of project behind it is not sent, and
    the last line says so with the cause. One made after the answer goes. An answer that comes too late has the state read again."""
    ctl, drive = an
    got = drive(WIRE + "for (const w of %s) { const [verb, p] = w.split(' '); avg(2); await tick(); QA.api(verb, '/api/v1/' + p, {}).catch(QA.fail); await tick(); held.shift().no('thd.avg: above what one run can hold'); await tick(); out[w] = [log.slice(), said().pop()]; await clear(); }" % json.dumps(list(WAITS)) + """
        avg(2); QA.actions.single(); await tick(); avg(4); held.shift().dead(); await tick(); out.dead = [log.slice(), said().pop()]; held.shift().ok(); await tick(); QA.actions.single(); await tick(); out.next = log.slice(); await clear();
        let free; hookup = new Promise((r) => { free = r; }); avg(2); await tick(); QA.actions.single(); await tick(); held.shift().no('too many'); await tick(); free(); await tick(); hookup = null; out.quick = [log.slice(), said().pop(), !!QA.S.ui.sheet]; await clear();
        for (const [k, act] of [['close', 'project-close'], ['characterise', 'project-characterise']]) { avg(2); await tick(); QA.actions[act]({ dataset: {} }); await tick(); held.shift().no('too many'); await tick(); out[k] = [log.slice(), said().pop()]; await clear(); }
        QA.TURN_MS = 200; avg(2); QA.actions.single(); await tick(); QA.actions['project-close']({ dataset: {} }); avg(8); await tick(400); out.silent = [log.slice(), said().slice(-2), reads.length]; held.shift().ok(); await tick(); out.late = reads.length; await clear();""" + DONE)
    because = " because an earlier settings change failed. "
    for w, words in WAITS.items():
        assert got[w] == [["PATCH settings"], words + because + "Averages: above what one run can hold."], (w, got[w])
    assert got["dead"][0] == ["PATCH settings"] * 2 and got["dead"][1].startswith(WAITS["POST run"] + because + "The app stopped answering: "), got["dead"]
    assert got["next"] == ["PATCH settings", "PATCH settings", "POST run"], got["next"]
    assert got["quick"] == [["PATCH settings"], WAITS["POST run"] + because + "Too many.", False], got["quick"]
    for k in ("close", "characterise"):
        assert got[k] == [["PATCH settings"], WAITS["POST project/close"] + because + "Too many."], (k, got[k])
    late = " because the app did not answer an earlier settings change within 0.2 s. Check the settings, then try again."
    assert got["silent"] == [["PATCH settings"] * 2, [WAITS["POST run"] + late, WAITS["POST project/close"] + late], 0] or got["silent"] == [["PATCH settings"] * 2, [WAITS["POST project/close"] + late, WAITS["POST run"] + late], 0], got["silent"]
    assert got["late"] == 1, got["late"]


@need_browser
def test_a_change_answered_too_late_is_shown_as_the_app_has_it(an):
    """8 averages, not answered in time; 4, made; then the 8 arrives after all: the window shows the 8 that the app now has."""
    ctl, drive = an
    got = drive(WIRE + "QA.TURN_MS = 150; avg(8); await tick(300); hold = /^$/; const pass = window.fetch; window.fetch = (u, o) => (o && o.method === 'PATCH' ? real(u, o) : pass(u, o)); await QA.set('thd', 'avg', 4); out.four = QA.settings().thd.avg; held.shift().go(); await until(() => reads.length === 1); await until(() => QA.settings().thd.avg === 8); out.avg = QA.settings().thd.avg;" + DONE)
    assert got == {"four": 4, "avg": 8} and ctl.settings["thd"]["avg"] == 8


@need_browser
def test_what_is_done_after_a_run_or_a_change_of_project_waits_until_it_is_answered(an):
    """Change A, not answered yet; Run, or another project opened; change B: B goes once the Run, or the project, is answered, has failed
    or has had its time. A stop still goes at once. The export of a project, which answers once its file is written, holds nothing."""
    ctl, drive = an
    got = drive(WIRE + """hold = /^(PATCH|POST (run|live|recipes|projects|project|setup)|PUT presets)/; const three = async (go, end) => { avg(2); await tick(); go(); await tick(); avg(4); await tick(); const x = [log.slice()]; held.shift().ok(); await tick(); x.push(log.slice()); post('outputs/off'); await tick(); x.push(log.slice()); end(held.shift()); await tick(); x.push(log.slice()); await clear(); return x; };
        for (const w of %s) { const [verb, p] = w.split(' '); out[w] = await three(() => { QA.api(verb, '/api/v1/' + p, {}).catch(QA.fail); }, (h) => h.ok()); }
        out.refused = await three(() => post('run'), (h) => h.no('busy')); QA.TURN_MS = 200; avg(2); await tick(); held.shift().ok(); await tick(); post('run'); avg(4); await tick(); out.before = log.slice(); await tick(300); out.silent = log.slice(); out.words = said();""" % json.dumps([w for w in WAITS if w not in ("POST project/export", "DELETE project", "POST repeat")]) + "await clear(); QA.TURN_MS = 30000; avg(2); await tick(); post('project/export'); avg(4); await tick(); out.waits = log.slice(); held.shift().ok(); await tick(); out.export = log.slice(); await clear();" + DONE)
    A = "PATCH settings"
    for w in [k for k in got if k.split(" ")[0] in ("POST", "PUT")] + ["refused"]:
        x = "POST run" if w == "refused" else w
        assert got[w] == [[A], [A, x], [A, x, "POST outputs/off"], [A, x, "POST outputs/off", A]], (w, got[w])
    assert got["before"] == [A, "POST run"] and got["silent"] == [A, "POST run", A] and got["words"] == [], got
    assert got["waits"] == [A] and got["export"] == [A, "POST project/export", A], got


@need_browser
def test_a_value_worked_out_never_keeps_the_editor_from_being_drawn_again(an):
    """The field of such a value takes no typing, so with the keyboard on the sequence's name, where it is as the editor opens, the
    answer of the check is drawn: the list of changes and Save, not only the row's own line."""
    ctl, drive = an
    dac(ctl)
    got = drive("const c = await open({ name: 'a', steps: [{ meas: 'dac' }, %s] }, 1), out = []; for (const w of ['Flat top', 'Hann']) { $('#crName').focus(); C.write(1, 'thd', 'win', w); await until(() => C.checked()); QA.renderNow(); out.push([document.activeElement.id, text('#creator .cr-sumbtn.on')]); } C.close(true); return out;" % json.dumps(L1))
    assert got == [["crName", "Modified settings (2)"], ["crName", "Modified settings (1)"]], got
