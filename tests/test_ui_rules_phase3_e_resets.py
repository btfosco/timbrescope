"""The Project, Signal path, Analyzer and DAC: device and path pages as they are used (docs/ui-rules.md, rules 1, 6 and 8), in a
rendering browser (tests/browser.py):

- a folded card is as wide as its stack, one that spans both among them, folded now or in an earlier session;
- on DAC: device and path, no line and no card offers a reset that the app would refuse, whichever setting stands in the way, one that
  is hidden or on another page too: every Reset and every Reset card is held to the settings check (app/settings.py) through a table of states;
- a Reset card that leaves a setting out names it and says why, before it is pressed and after;
- the room temperature is right in both units, changed since the run or reset while an entry is on its way;
- with no project open the Analyzer page begins with its line, whichever page the project was closed from;
- the DAC page keeps the keyboard, a half-typed figure, a fold and the card of changes as the window's width and the arrangement change."""
from __future__ import annotations

import ast
import gzip
import inspect
import json
import random
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_phase3_e as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import need_browser  # noqa: E402
from test_ui_rules_phase3_e import on, served  # noqa: E402,F401  (fixtures)

pytestmark = need_browser

ROOT = Path(__file__).resolve().parents[1]
BASE = {k: f.default for k, f in ST.SCHEMA["dac"].items() if f.kind != "view"}
FILES = {"source": "Test files"}
JS = """const cardOf = (title) => $$('#panels .panel').find((p) => text(p.querySelector('b')) === title);
const fold = async (title) => { cardOf(title).querySelector('.panel-fold').click(); await until(() => cardOf(title).classList.contains('folded')); return cardOf(title).querySelector('.panel-fold').getAttribute('aria-expanded'); };
const over = () => $$('#panels .panel').filter((p) => p.scrollWidth > p.clientWidth + 1).map((p) => text(p.querySelector('b')));
const done = async () => { await new Promise((r) => setTimeout(r, 50)); await QA.settled(); await new Promise((r) => setTimeout(r, 50)); draw(); };
"""


@pytest.fixture
def page(on, served):  # noqa: F811
    """drive(kind, js, w, h) of the pages' own tests, with the helpers above, and steps(kind, steps, w): keys and changes of the window's size
    among them. Every group that these tests touch is put back after each."""
    b, out = served
    keep = {k: json.loads(json.dumps(c.settings)) for k, c in on.ctl.items()}

    def drive(kind, js, w=1440, h=900):
        return on(kind, JS + js, w, h)
    drive.ctl = on.ctl
    drive.steps = lambda kind, steps, w=1440, ready=T.READY: b.run(out[kind][1].url + "/", w, 900, ready, steps, timeout=600)
    yield drive
    for k, c in on.ctl.items():
        if c.session is not None:
            c.patch_settings({"analyzer": {"rate": keep[k]["analyzer"]["rate"]}, "dac": {x: v for x, v in keep[k]["dac"].items() if x in BASE},
                              **{g: {x: keep[k][g][x] for x in ("stop", "pts")} for g in ("tvf", "xtalk")}, "zout": {"load2": keep[k]["zout"]["load2"], "openOk": keep[k]["zout"]["openOk"]}})


# -- folded cards -------------------------------------------------------------------------------------------------------------
def folded_right(got, before):
    """(The page's scroll bar goes as the cards fold, so a stack may be a few points wider than it was with them open.)"""
    left, right = got["left"], got["right"]
    assert got["broken"] == [[], []]
    assert {c["w"] for c in left} == {c["w"] for c in right} == {left[0]["w"]} and 0 <= left[0]["w"] - before["left"][0]["w"] <= 8, (left, right)
    for c in got["over"]:
        assert c["x"] == left[0]["x"] and abs(c["x"] + c["w"] - right[0]["x"] - right[0]["w"]) <= 1, c
    for s in ("left", "right"):
        assert all(b["y"] - a["b"] == 12 for a, b in zip(got[s], got[s][1:])), got[s]


@pytest.mark.parametrize("name, kind, width", (("session", "an", 1440), ("signal", "an", 1440), ("signal", "dc", 1280), ("analyzer", "an", 1440), ("dac", "dc", 1150)))
def test_every_folded_card_is_as_wide_as_its_stack(page, name, kind, width):
    before, said, after, wide = page(kind, """await go('%s'); const a = stacks(), said = []; for (const t of a.over.concat(a.left, a.right).map((c) => c.title)) if (cardOf(t).querySelector('.panel-fold')) said.push(await fold(t));
      const b = stacks(), o = over(); QA.S.ui.folded = {}; QA.saveUi(); return [a, said, b, o];""" % name, width)
    n = len(before["over"] + before["left"] + before["right"])
    assert said == ["false"] * n and P.titles(after) == P.titles(before) and wide == []
    folded_right(after, before)


def test_a_card_folded_in_an_earlier_session_is_as_wide_as_its_stack(page):
    """Wiring, over both stacks, and Generator outputs: folded, the window opened again."""
    before = page("an", "await go('signal'); const a = stacks(); await fold('Wiring'); await fold('Generator outputs'); QA.saveUi(); return a;")
    try:
        after, shut, wide = page("an", "await until(() => QA.page() === 'signal' && $('#panels .page-stacks')); draw(); return [stacks(), $$('#panels .panel.folded').map((p) => text(p.querySelector('b'))), over()];")
    finally:
        page("an", "QA.S.ui.folded = {}; QA.saveUi(); return 1;")
    assert shut == ["Wiring", "Generator outputs"] and wide == []
    folded_right(after, before)


def test_in_the_strip_over_the_results_a_folded_card_is_as_tall_as_its_head(page):
    got = page("dc", "QA.S.ui.arr = 'C'; await go('dac'); await fold('Format'); const r = cardOf('Format').getBoundingClientRect(); QA.S.ui.folded = {}; QA.saveUi(); return Math.round(r.height);")
    assert got < 60


# -- no reset that the app would refuse -------------------------------------------------------------------------------------------
# each state: what is not at its default of the dac group, and of the two sweeps that a DAC plays
STATES = [
    ({}, {}),
    (dict(FILES, rate=96000), {"tvf": 24000}), (dict(FILES, rate=96000), {"tvf": 30000}), (dict(FILES, rate=96000), {"xtalk": 30000}), (dict(FILES, rate=96000, bits=16), {"tvf": 30000, "xtalk": 30000}),
    (dict(FILES, rate=96000, bandEdge=24000), {}), (dict(FILES, rate=96000, bandEdge=24001, bits=16), {}), (dict(FILES, rate=192000, bandEdge=80000), {"tvf": 60000, "xtalk": 60000}),
    (dict(FILES, format="DSD"), {"tvf": 30000}), (dict(FILES, format="DSD", bandEdge=50000), {}), (dict(FILES, format="DSD", rate=44100, bandEdge=22050), {}), (dict(FILES, format="DSD", rate=44100, bandEdge=23000), {}),
    (dict(FILES, format="DSD", rate=44100), {"xtalk": 22000}), (dict(FILES, format="DSD", rate=96000, bandEdge=30000), {}), (dict(FILES, format="DSD", rate=192000, bandEdge=30000, player="I play them"), {"tvf": 60000}),
    (dict(FILES, capture=384000, rate=192000), {}), (dict(FILES, capture=384000, rate=192000), {"tvf": 90000}), (dict(FILES, capture=384000, rate=192000, bandEdge=90000), {}),
    (dict(FILES, capture=384000, rate=768000, bandEdge=95000), {"tvf": 90000, "xtalk": 86400}), (dict(FILES, capture=384000, format="DSD", bandEdge=95000), {"xtalk": 86399}),
    ({"source": "Audio device", "rate": 96000}, {"tvf": 23520}), ({"source": "Audio device", "rate": 96000}, {"tvf": 23519}), (dict(FILES, rate=176400, bandEdge=88200, capture=384000), {}),
    ({"capture": 384000, "bandEdge": 95000}, {}), ({"rate": 96000, "format": "DSD", "bandEdge": 80000}, {}),
]
SWEEP = {g: {"stop": ST.SCHEMA[g]["stop"].default, "pts": ST.SCHEMA[g]["pts"].default} for g in ("tvf", "xtalk")}


def patch_of(dac, stops):
    return {"dac": dict(BASE, **dac), **{g: dict(SWEEP[g], **({"stop": stops[g]} if g in stops else {})) for g in SWEEP}}


def refusal(settings, patch, met=None):
    """The settings check's refusal of a patch, or None; the line of the rule that refused is added to `met`."""
    try:
        ST.validate_patch(settings, patch, capture_384=True)
    except ST.SettingsError as e:
        tb = e.__traceback__
        while tb.tb_next is not None:
            tb = tb.tb_next
        if met is not None:
            met.add(tb.tb_lineno)
        return str(e)
    return None


def more_states(settings, n=40):
    """States drawn by chance that the app holds: what a rule added later may look at."""
    rnd, out = random.Random(20261226), []
    figures = {"bandEdge": (15000, 20000, 22050, 24000, 40000, 86400, 90000, 96000), "acquisitionS": (1.4, 3), "settleS": (1, 2), "level": (-1, -20)}
    while len(out) < n:
        d = {k: rnd.choice(figures[k] if k in figures else ST.SCHEMA["dac"][k].choices) for k in ("source", "player", "format", "rate", "bits", "dsdRate", "dsdFile", "capture", "dither", "zero", "output", "control", "checks", *figures)}
        s = {g: rnd.choice((1000, 20000, 21700, 23520, 40000, 80000, 90000)) for g in SWEEP}
        if refusal(settings, patch_of(d, s)) is None:
            out.append((d, s))
    return out


SEE = """const see = () => ({ settings: QA.S.server.settings, rows: Object.fromEntries($$('#panels [data-set^="dac."]').map((e) => [e.dataset.set.slice(4), e.closest('.row, .row-in')]).filter(([, r]) => r).map(([k, r]) => [k, [own(r), !!r.querySelector('.own-line [data-act="setting-reset"][data-k="' + k + '"]')]])),
  cards: $$('#panels .panel').filter((p) => p.querySelector('.panel-defaults')).map((p) => { const b = p.querySelector('.panel-defaults'); return { title: text(p.querySelector('b')), keys: b.dataset.keys.split(',').filter(Boolean).map((x) => x.slice(4)), off: b.disabled, tip: b.title, holds: Array.from(new Set(Array.from(p.querySelectorAll('[data-set^="dac."]')).map((e) => e.dataset.set.slice(4)))) }; }) });
"""


def test_no_reset_of_the_dac_page_is_offered_that_the_app_would_refuse(page):
    ctl = page.ctl["dc"]
    ctl._384_forced = True
    met, wrong, resets, cards = set(), [], 0, 0
    try:
        states = STATES + more_states(ctl.settings)
        got = page("dc", SEE + "const out = []; await go('dac'); for (const s of %s) { try { await set(s); } catch (e) { throw new Error(JSON.stringify(s) + ': ' + (e.message || e)); } out.push(see()); } await set(%s); return out;" % (json.dumps([patch_of(*s) for s in states]), json.dumps(patch_of({}, {}))))
        for state, seen in zip(states, got):
            S = seen["settings"]
            assert all(S["dac"][k] == v for k, v in state[0].items()), state
            away = {k for k in BASE if S["dac"][k] != BASE[k]}
            for k, (line, offered) in seen["rows"].items():
                if k not in BASE or k not in away:
                    continue
                no = refusal(S, {"dac": {k: BASE[k]}}, met)
                resets += 1
                if not line or offered is not (no is None) or (no and " · To reset, lower " not in line):
                    wrong.append((state, k, line, no))
            for c in seen["cards"]:
                cards += 1
                whole = {k: BASE[k] for k in c["keys"]}
                no = refusal(S, {"dac": whole}, met) if whole else None
                if no is not None or c["off"] is not (not (away & set(c["keys"]))):
                    wrong.append((state, c["title"], c["keys"], c["off"], no))
                # (left out: only what the app would refuse with the rest of the card, and named)
                for k in (set(c["holds"]) & away) - set(c["keys"]):
                    label = ST.SCHEMA["dac"][k].label
                    if refusal(S, {"dac": dict(whole, **{k: BASE[k]})}, met) is None or f"{label} {'cannot be reset yet' if c['off'] else 'will not be reset'}. To reset it, lower " not in c["tip"]:
                        wrong.append((state, c["title"], "left out", k, c["tip"]))
        assert not wrong, f"{len(wrong)}:\n" + "\n".join(map(str, wrong[:12]))
        assert resets > 150 and cards > 200
    finally:
        ctl._384_forced = None
        ctl.patch_settings(patch_of({}, {}))
    # every rule of the settings check that names a setting of the dac group was met above, so a rule added there needs its state in the
    # table and, where a reset can meet it, its place in the window's own list. One is never met by a reset: it refuses an averaging type of Noise & hum
    # while a DAC is the source, and the default source is the analyzer's generator
    src, at = inspect.getsourcelines(ST.check_consistency)
    code = "".join(src)
    rules = [n for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Raise) and '"dac"' in (ast.get_source_segment(code, n) or "")]
    names = {n: ast.get_source_segment(code, n) for n in rules}
    missed = [t for n, t in names.items() if not any(at + n.lineno - 1 <= x <= at + n.end_lineno - 1 for x in met)]
    assert len(rules) == 4 and len(missed) == 1 and '"avgType"' in missed[0], missed


LINES = [
    (dict(FILES, rate=96000), {"tvf": 24000}, "rate", "Default 48 kHz · To reset, lower Stop frequency on the Stepped frequency sweep page to below 23520 Hz"),
    (dict(FILES, rate=96000), {"xtalk": 30000}, "rate", "Default 48 kHz · To reset, lower Stop frequency on the Crosstalk sweep page to below 23520 Hz"),
    (dict(FILES, rate=192000, bandEdge=80000), {"tvf": 60000}, "rate", "Default 48 kHz · To reset, lower Upper band-edge frequency to 24000 Hz or less, and Stop frequency on the Stepped frequency sweep page to below 23520 Hz"),
    (dict(FILES, rate=192000, bandEdge=80000), {"tvf": 60000, "xtalk": 60000}, "rate", "Default 48 kHz · To reset, lower Upper band-edge frequency to 24000 Hz or less, Stop frequency on the Stepped frequency sweep page to below 23520 Hz, and Stop frequency on the Crosstalk sweep page to below 23520 Hz"),
    (dict(FILES, format="DSD"), {"tvf": 30000}, "format", "Default PCM · To reset, lower Stop frequency on the Stepped frequency sweep page to below 23520 Hz. PCM sample rate stays at 48 kHz."),
    (dict(FILES, format="DSD", rate=44100, bandEdge=23000), {}, "format", "Default PCM · To reset, lower Upper band-edge frequency to 22050 Hz or less. PCM sample rate stays at 44.1 kHz."),
    (dict(FILES, format="DSD", rate=44100, bandEdge=22050), {}, "format", "Default PCM · Reset"),
    (dict(FILES, rate=96000), {"tvf": 24000}, "source", "Default Generator · To reset, lower Stop frequency on the Stepped frequency sweep page to below 23520 Hz"),
    (dict(FILES, capture=384000, rate=192000), {"tvf": 90000}, "capture", "Default 192 kHz · To reset, lower Stop frequency on the Stepped frequency sweep page to below 86400 Hz"),
]


@pytest.mark.parametrize("dac, stops, key, line", LINES)
def test_the_line_names_the_setting_that_stands_in_the_way(page, dac, stops, key, line):
    ctl = page.ctl["dc"]
    ctl._384_forced = True
    try:
        ctl.patch_settings({"analyzer": {"rate": 48000}, **patch_of(dac, stops)})
        assert page("dc", "await go('dac'); return own(rowOf('dac.%s'));" % key) == line
        # (following the line, each figure put just inside what it says, makes the reset one that the app takes)
        if "To reset, lower" in line:
            fix = {"dac": {}}
            for name, below, top, less in re.findall(r"(Upper band-edge frequency|Stop frequency on the [A-Za-z ]+? page) to (below )?([\d.]+) Hz( or less)?", line):
                assert bool(below) is not bool(less), line
                g, k = ("dac", "bandEdge") if name.startswith("Upper") else ("tvf" if "Stepped" in name else "xtalk", "stop")
                fix.setdefault(g, {})[k] = float(top) - (1 if below else 0)
            ctl.patch_settings(fix)
            assert refusal(ctl.settings, {"dac": {key: BASE[key]}}) is None
    finally:
        ctl.patch_settings(patch_of({}, {}))
        ctl._384_forced = None


def test_a_stop_that_its_page_does_not_show_is_said_to_be_hidden(page):
    """The Stepped frequency sweep with a list of its own has no row for Stop frequency, and the app still looks at it."""
    ctl = page.ctl["dc"]
    ctl.patch_settings(patch_of(dict(FILES, rate=96000), {"tvf": 30000}))
    ctl.patch_settings({"tvf": {"pts": "Custom"}})
    got = page("dc", "await go('dac'); const line = own(rowOf('dac.rate')); await go('tvf'); return [line, !!rowOf('tvf.stop')];")
    assert got == ["Default 48 kHz · To reset, lower Stop frequency on the Stepped frequency sweep page to below 23520 Hz. Stop frequency is hidden there while Sweep points is Custom list.", False]


def test_a_step_of_a_sequence_offers_every_reset_while_its_settings_do_not_fit_together_yet(page):
    """In the sequence editor no reset is refused: what does not fit is said when the step is checked."""
    ctl = page.ctl["dc"]
    ctl.patch_settings(patch_of(FILES, {}))
    got = page("dc", """const c = QA.creator.openImport({ name: 'a', steps: [{ meas: 'dac', settings: { dac: { rate: 44100, bandEdge: 40000, dither: 'Off' } } }] }, null, 'a.json'); c.open = 0; if (document.activeElement) document.activeElement.blur(); await until(() => QA.creator.checked()); QA.renderNow();
      const out = ['rate', 'bandEdge', 'dither'].map((k) => own($('#creator [data-set="dac.' + k + '"]').closest('.row'))); QA.creator.close(true); return out;""")
    assert got == ["Set in this step · Use project", "Default 20000 Hz · Reset", "Default TPDF dither · Reset"]


# -- a setting that Reset card leaves out ------------------------------------------------------------------------------------------
HOW = ". To reset it, lower Upper band-edge frequency to 24000 Hz or less."


def test_reset_card_says_which_setting_it_leaves_and_why(page):
    ctl = page.ctl["dc"]
    ctl.patch_settings(patch_of(dict(FILES, rate=96000, bandEdge=24001), {}))
    btn = "const b = () => cardOf('Format').querySelector('.panel-defaults'); "
    off = page("dc", btn + "await go('dac'); return [b().disabled, b().title];")
    assert off == [True, "PCM sample rate cannot be reset yet" + HOW + " Every other setting of this card is at its default."]
    ctl.patch_settings({"dac": {"bits": 16}})
    on_, tip, toast, now, after = page("dc", btn + "await go('dac'); const a = [b().disabled, b().title]; b().click(); await until(() => QA.S.ui.toast && /^Format/.test(QA.S.ui.toast.text)); const t = QA.S.ui.toast.text; await done(); return a.concat([t, [QA.S.server.settings.dac.bits, QA.S.server.settings.dac.rate], b().disabled]);")
    assert not on_ and tip == "Resets 1 setting of this card to its default. Undo brings it back. PCM sample rate will not be reset" + HOW
    assert toast == "Format: 1 setting was reset to the default. Undo brings it back. PCM sample rate was not reset" + HOW and now == [24, 96000] and after
    # (nothing left out, nothing said of it)
    ctl.patch_settings({"dac": {"bandEdge": 20000}})
    assert page("dc", btn + "await go('dac'); return b().title;") == "Resets 1 setting of this card to its default. Undo brings it back."


def test_the_card_of_the_second_load_says_the_same(page):
    ctl = page.ctl["an"]
    ctl.patch_settings({"session": {"load": 4}, "zout": {"load2": 16, "openOk": True}})
    btn = "const b = () => $$('#panels .panel-defaults').find((x) => /zout.openOk/.test(x.dataset.keys)); "
    why = ": its default is the same as the first load."
    try:
        tip, toast, after = page("an", btn + "await go('zout'); const a = b().title; b().click(); await until(() => QA.S.ui.toast && /was reset/.test(QA.S.ui.toast.text)); const t = QA.S.ui.toast.text; await done(); return [a, t, b().title];")
    finally:
        ctl.patch_settings({"session": {"load": 8}})
    assert tip == "Resets 1 setting of this card to its default. Undo brings it back. Second load will not be reset" + why
    assert toast.endswith("1 setting was reset to the default. Undo brings it back. Second load was not reset" + why)
    assert after == "Second load cannot be reset" + why + " Every other setting of this card is at its default."


# -- the room temperature -----------------------------------------------------------------------------------------------------------
@pytest.fixture
def warm(page):
    """A DAC check on show that was run at 20 °C."""
    ctl = page.ctl["dc"]
    from app import engine as E
    with gzip.open(next(f for f in sorted(L.FIX.glob("words_wc_*.json.gz")) if json.load(gzip.open(f, "rt", encoding="utf-8"))["meas"] == "dac"), "rt", encoding="utf-8") as fh:
        r = json.load(fh)
    s = json.loads(json.dumps(r.get("settings") or ctl.settings))
    s["dac"]["temperatureC"] = 20.0
    rid = ctl.session.add_run("dac", s, E.Raw("dac", 48000, {}), r["results"], r.get("verdict"))["id"]
    ctl.open_run(rid)
    ctl.patch_settings({"dac": dict(FILES, temperatureC=22.2)})
    return page


SEEN = "const row = () => rowOf('dac.temperatureC'), see = () => [row().querySelector('input').value, own(row()), text(row().querySelector('.was-text'))]; const unit = async (u) => { $('#panels [data-act=\"temp-unit\"][data-u=\"' + u + '\"]').click(); await until(() => QA.tempUnit() === u); draw(); }; "


def test_a_temperature_entered_since_the_run_is_right_in_either_unit(warm):
    """The temperature is an entry saved with each result, not a setting that a run takes: a change of it is never "changed since this run", so
    its row has no amber line whose figures could be in the wrong unit. (Were it to become such a setting, fieldWords would need the °C figures.)"""
    assert ST.SCHEMA["dac"]["temperatureC"].kind == "label" and warm.ctl["dc"].state()["changes"]["dac"]["run"]
    got = warm("dc", SEEN + """await go('dac'); await unit('C'); const out = [see()]; await unit('F'); out.push(see()); QA.S.ui.tempPending = { raw: '72', rev: QA.revOf('dac.temperatureC') }; draw(); out.push(see()); delete QA.S.ui.tempPending;
      const at = QA.MARKS_DEFAULT.indexOf('dac'); QA.MARKS_DEFAULT.splice(at, 1); draw(); out.push(see()); await unit('C'); out.push(see()); QA.MARKS_DEFAULT.splice(at, 0, 'dac'); return out;""")
    own = "Default empty · Reset"
    assert got == [["22.2", own, None], ["", own, None], ["72", own, None], ["", None, None], ["22.2", None, None]]


@pytest.mark.parametrize("marked", (True, False))
def test_a_temperature_reset_while_an_entry_in_fahrenheit_is_on_its_way_stays_reset(page, marked):
    page.ctl["dc"].patch_settings({"dac": dict(FILES, temperatureC=22)})
    press = "row().querySelector('[data-act=\"setting-reset\"]').click();" if marked else "QA.resetKeys(['dac.temperatureC']);"
    got = page("dc", SEEN + """await go('dac'); await unit('F'); const at = QA.MARKS_DEFAULT.indexOf('dac'); if (!%s) QA.MARKS_DEFAULT.splice(at, 1); draw();
      const real = window.fetch; window.fetch = async (u, o) => { if (o && o.method === 'PATCH') await new Promise((r) => setTimeout(r, 500)); return real(u, o); };
      const i = row().querySelector('input'); i.focus(); i.value = '72'; i.dispatchEvent(new Event('input', { bubbles: true })); i.dispatchEvent(new Event('change', { bubbles: true })); i.blur(); %s
      await done(); window.fetch = real; draw(); const out = [see(), QA.S.server.settings.dac.temperatureC]; await unit('C'); out.push(see()); if (!%s) QA.MARKS_DEFAULT.splice(at, 0, 'dac'); return out;""" % (json.dumps(marked), press, json.dumps(marked)))
    assert got[0][:2] == ["", None] and got[1] == 0 and got[2][:2] == ["", None], got


# -- the Analyzer page with no project open ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("reopen", (False, True))
def test_the_bare_analyzer_page_begins_with_its_line_whichever_page_the_project_was_closed_from(page, reopen):
    """Closed from a measurement whose settings stand at the right of its results (they come after them in the markup); with the calibration read
    from the analyzer under everything, and the offer to open the project again over it where there is one."""
    ctl = page.ctl["an"]
    path = ctl.state()["project"]["path"]
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test: simulated analyzer")
    body = {"reopen": True, "project": path} if reopen else {}
    try:
        after, got, order, tops, offer = page("an", """QA.S.ui.arr = 'A'; await go('thd'); const F = (a, b) => !!(a.compareDocumentPosition(b) & 4), after = F($('#workMain'), $('#panels'));
          await QA.post('/api/v1/project/close', %s); await until(() => !QA.S.server.project); await QA.put('/api/v1/view', { page: 'analyzer' }); await until(() => QA.place() === 'analyzer' && $('#panels .place-note')); draw();
          const cal = $$('#workMain h2').find((h) => /^Calibration/.test(text(h))); return [after, stacks(), F($('#panels'), $('#workMain')), [box($('#panels .place-note')).b, stacks().left[0].y, box(cal).y], $$('#panels .place-reopen').length];""" % json.dumps(body))
    finally:
        ctl.open_project(str(path))
    assert after and order and P.titles(got) == P.BARE and tops == sorted(tops) and offer == int(reopen)
    P.side_by_side(got)


# -- the DAC page as the window changes ----------------------------------------------------------------------------------------------
KEPT = "(() => { " + P.JS + """const a = document.activeElement, box_ = $('#panels .chg-box'), card = (t) => $$('#panels .panel').find((p) => text(p.querySelector('b')) === t); QA.render(); QA.renderNow();
  return { on: a && a.dataset && a.dataset.set, typed: a && a.value, at: a && a.selectionStart, folded: !!card('DUT display') && card('DUT display').classList.contains('folded'), amber: !!box_ && box_.offsetHeight > 0,
    changed: $$('#panels .row.chg').length, stacks: getComputedStyle($('#panels .cr-stack')).display === 'flex' ? new Set($$('#panels .cr-stack').map((s) => Math.round(s.getBoundingClientRect().left))).size : 0,
    under: $('#panels').getBoundingClientRect().top >= $('#workMain').getBoundingClientRect().bottom - 1, wide: $$('#panels .panel').filter((p) => p.scrollWidth > p.clientWidth + 1).length, errors: QA.errors }; })()"""


def test_the_dac_page_keeps_what_a_person_has_in_hand_as_it_changes_shape(warm):
    """The keyboard in Upper band-edge frequency with "2" typed at its end, DUT display folded, a change since the run: through the width at which
    the two stacks appear, the four arrangements and the Guide."""
    start = "(async () => { " + P.JS + JS + """QA.S.ui.arr = 'A'; QA.S.ui.guide = false; await go('dac'); await fold('DUT display'); draw(); const i = $('#panels [data-set="dac.bandEdge"]'); i.scrollIntoView({ block: 'center' }); i.focus(); i.setSelectionRange(2, 2); return i.value; })()"""
    arr = lambda a: {"eval": f"(async () => {{ QA.arrange('{a}'); QA.render(); QA.renderNow(); await new Promise((r) => setTimeout(r, 200)); return QA.S.ui.arr; }})()"}   # noqa: E731
    guide = lambda x: {"eval": f"(async () => {{ QA.S.ui.guide = {x}; QA.render(); QA.renderNow(); await new Promise((r) => setTimeout(r, 200)); return QA.guideShown(); }})()"}   # noqa: E731
    look = {"eval": KEPT}
    out = warm.steps("dc", [{"eval": start}, {"key": "7", "text": "7"}, look, {"size": [1150, 900]}, look, {"size": [980, 900]}, look, {"size": [1440, 900]}, look,
                               arr("B"), look, {"size": [1150, 900]}, look, arr("C"), look, arr("D"), look, {"size": [1440, 900]}, look, guide("true"), look, guide("false"), look, arr("A"), look])
    seen = [x for x in out if isinstance(x, dict)]
    assert out[0] == "20000" and len(seen) == 12
    for i, x in enumerate(seen):
        assert (x["on"], x["typed"], x["at"], x["folded"], x["amber"], x["wide"], x["errors"]) == ("dac.bandEdge", "207000", 3, True, True, 0, []) and x["changed"] == seen[0]["changed"] >= 1, (i, x)
    #                                  A 1440  1150  980  1440  B 1440  1150  C 1150  D 1150  1440  Guide  closed  A
    assert [x["stacks"] for x in seen] == [0, 2, 1, 0, 0, 2, 0, 2, 0, 2, 0, 0]


# -- the four pages at the other widths -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("theme", ("light", "dark"))
@pytest.mark.parametrize("width, guide, columns", ((1024, False, 2), (1280, True, 1)))
def test_the_four_pages_at_1024_and_with_the_guide_open(page, theme, width, guide, columns):
    for kind, name in (("an", "session"), ("an", "signal"), ("an", "analyzer"), ("dc", "dac"), ("an", "dac")):
        got, wide, shown, th = page(kind, """QA.S.ui.arr = 'A'; QA.S.ui.theme = '%s'; QA.S.ui.guide = %s; await go('%s'); await new Promise((r) => setTimeout(r, 150)); draw(); const s = stacks(); return [s, over(), QA.guideShown(), QA.theme()];""" % (theme, json.dumps(guide), name), width)
        want = dict(P.CARDS[name])
        every = got["over"] + got["left"] + got["right"]
        assert wide == [] and shown is guide and th == theme and got["broken"] == [[], []], (name, wide, got["broken"])
        if (kind, name) == ("an", "dac"):
            assert [c["title"] for c in got["left"]] == want["left"][:len(got["left"])] and got["left"], got["left"]
        else:
            assert P.titles(got) == want, name
        assert len({c["x"] for c in got["left"] + got["right"]}) == columns, (name, every)
        if columns == 2:
            P.side_by_side(got, 320)
        else:
            assert len({c["w"] for c in every}) == 1 and all(a["b"] < b["y"] for a, b in zip(every, every[1:])), name


def test_the_offer_to_reopen_stands_over_the_bare_page_at_each_width(page):
    ctl = page.ctl["an"]
    path = ctl.state()["project"]["path"]
    try:
        ctl.set_view({"page": "analyzer"})
        ctl.close_project(reopen=True, project=path)
        for width, theme, columns in ((1440, "light", 2), (1024, "dark", 2), (740, "light", 1)):
            got, offer, note, wide = page.steps("an", [{"eval": "(async () => { " + P.JS + JS + "QA.S.ui.theme = '%s'; await until(() => $('#panels .place-reopen')); draw(); return [stacks(), box($('#panels .place-reopen')), box($('#panels .place-note')), over()]; })()" % theme}], width, "!!(window.QA && QA.S && QA.S.server && QA.S.schema && QA.S.help)")[0]
            assert P.titles(got) == P.BARE and wide == [] and max(offer["b"], note["b"]) < got["left"][0]["y"] and offer["b"] <= note["y"]
            assert offer["w"] >= got["left"][-1]["w"] * columns and len({c["x"] for c in got["left"] + got["right"]}) == columns, width
    finally:
        ctl.open_project(str(path))


# -- words ----------------------------------------------------------------------------------------------------------------------------------
def test_four_texts_that_a_reader_could_not_follow(page):
    """The three tones' line and choice, the divider's rating while nothing divides, the version, and the front panel's lights."""
    page.ctl["dc"].patch_settings({"dac": dict(FILES)})
    tones = page("dc", "await go('dac'); return text(rowOf('dac.threeTones'));")
    assert "The default tones, from Cordell’s in-band test. Four low-frequency products are multiples of 50 Hz." in tones and "see the help" not in tones
    ctl = page.ctl["an"]
    ctl.patch_settings({"path": {"extL": 0, "extR": 0, "extMaxV": 100}})
    try:
        said, rows = page("an", "await go('signal'); const a = text(rowOf('path.extMaxV')); QA.S.apiInfo = { pid: 12345 }; await go('analyzer'); return [a, $$('#panels .row').map(text).filter((t) => /^Version/.test(t))];")
    finally:
        ctl.patch_settings({"path": {"extMaxV": 0}})
    from app import APP_VERSION
    assert "⚠ Used only when Probe / preamp gain is negative." in said and "Counts once" not in said
    assert [r.replace(" ", "") for r in rows] == ["Version" + APP_VERSION]
    front = " ".join(T.HELP["front"]["paras"])
    assert "The Link light" in front and "Disconnect" in front and not any(w in front for w in ("qa40x", "register", "lets go"))
    for f in ("app/ui/terms.json", "app/ui/js/panels.js"):
        assert "see the help" not in (ROOT / f).read_text(encoding="utf-8")
