"""The sweep pages in the arrangement of Level & distortion (docs/ui-rules.md): Frequency response, Stepped frequency sweep,
Stepped level sweep, Maximum output and Impedance, in a rendering browser (tests/browser.py).

- every setting that a card's Reset card puts back is marked in blue away from its default, and the default named under it is
  the value that its Reset puts in, in every state in which the page shows the setting; the app takes that value there;
- a default that hangs on another setting (settings.DEFAULT_WHEN: a list of levels in volts or watts, the window with an
  external source) is the one that goes with it, from a row's Reset, from Reset card and from POST /settings/defaults;
- where a run through a DAC takes no level of the page, its one line stands under Signal source, not in a card of its own;
- the (i) of every setting says more than the line under the control, and all of it is shown."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_layout as Y  # noqa: E402
import test_ui_rules_pattern as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import settings as ST  # noqa: E402
from app.controller import ApiError  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

PAGES = ("fr", "tvf", "tvl", "maxout", "imp")
# the states in which each page shows every setting that it has a control for
AN, JIG, DAC = "an", "jig", "dac"
BASE = {AN: {"session": {"dut": "device", "device": "Power amplifier", "load": 8, "loadWatts": 0}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Balanced"}},
        JIG: {"session": {"dut": "jig", "device": "Woofer", "rs": 100}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Unbalanced"}},
        DAC: {"session": {"dut": "none"}, "dac": {"source": "Test files", "player": "This computer", "format": "PCM", "rate": 96000, "bits": 24, "capture": 192000}, "path": {"mode": "Balanced"}}}
STATES = {
    "fr": [(AN, {}), (AN, {"drive": "Output volts", "corr": "On", "view": "Phase"}), (AN, {"drive": "Output watts", "method": "Stepped"}), (AN, {"method": "Noise"}), (AN, {"view": "Spectrogram", "sgTop": "Typed"})],
    "tvf": [(AN, {}), (AN, {"drive": "Output volts", "pts": "PPO", "band": "Custom"}), (AN, {"drive": "Output watts", "pts": "N"}), (AN, {"pts": "Custom"}), (AN, {"source": "Outside source", "pts": "31"}),
            (AN, {"source": "Outside source", "fit": "Window"}), (DAC, {"pts": "3"}), (DAC, {"pts": "Custom"})],
    "tvl": [(AN, {}), (AN, {"band": "Custom", "drive": "Output volts"}), (AN, {"drive": "Output watts"}), (AN, {"plan": "Custom"}), (AN, {"plan": "Custom", "drive": "Output volts"}), (AN, {"plan": "Custom", "drive": "Output watts"})],
    "maxout": [(AN, {}), (AN, {"mode": "Across frequency", "band": "Custom"}), (AN, {"mode": "Burst"})],
    "imp": [(JIG, {})],
}
# the settings of these pages that no control of the window sets (panels.js NO_CONTROL, and those the sequence editor alone shows)
UNSEEN = {"fr.emphTop", "tvf.emphTop", "tvf.steadiness", "tvf.source", "tvf.settleFloor", "tvf.settleOn", "tvl.settleFloor", "tvl.settleOn", "maxout.hold", "maxout.confirm", "imp.cin"}
# a value away from the default for a setting whose control is a field
OTHER = {"start": 40, "stop": 15000, "level": -20, "from": -50, "to": -10, "outV": 0.5, "outW": 0.5, "fromV": 0.02, "toV": 0.5, "fromW": 0.02, "toW": 5, "freq": 500, "startLevel": -40, "top": -6, "step": 3, "normHz": 500,
         "marks": "50, 5k", "list": "0.02, 0.2", "nest": "0.1, 0.2", "lo": 30, "hi": 15000, "perOct": 5, "count": 20, "listen": 60, "quiet": 4, "silence": -60, "ref": 500, "fileTone": 5, "fileGap": 1, "fileLevel": -10}

AWAY_ON = {"tvl": {"nest": "200, 2k"}, "tvf": {"list": "30, 3k"}}

# every setting that the page shows, taken away from its default by the app, its row read, its Reset pressed, and read again
WALK = """const G = %s, base = %s, away = %s, out = [], F = QA.S.schema.groups[G], cl = (t) => clean(t).replace(/\\u2212/g, '-');
  const set = (p) => QA.patch('/api/v1/settings', p).then((r) => { QA.takeSettings(r); QA.S.ui.fieldErr = {}; QA.render(); QA.renderNow(); });
  const at = (k) => $('#panels [data-ck="' + G + '.' + k + '"], #panels input[data-set="' + G + '.' + k + '"]');
  // (what the control shows as chosen, as far as its name goes: "32k" of "32k · 171 ms", "Hann" of "Hann (recommended)")
  const word = (t) => cl(t).split(' · ')[0].replace(/ \\((?:recommended|-?[\\d.]+ dB)\\)$/, '');
  const says = (k) => { const e = at(k), u = e.closest('.field') && e.closest('.field').querySelector('span'); return word(e.tagName === 'SELECT' ? e.selectedOptions[0].textContent : e.matches('.segs') ? e.querySelector('.on').textContent : e.value + (u ? ' ' + u.textContent : '')); };
  const own = (k) => { const l = Array.from(at(k).closest('.row-in, .row').children).find((x) => x.matches('.own-line')); return l ? cl(l.innerText) : null; };
  await QA.put('/api/v1/view', { page: G }); await until(() => QA.page() === G); QA.S.ui.folded = {};
  for (const [who, more] of %s) {
    const fresh = {}; Object.keys(F).forEach((k) => { fresh[k] = QA.defaultIn(G, k, Object.assign({}, more)); });
    await set(base[who]); await set({ [G]: Object.assign(fresh, more) });
    const keys = Array.from(new Set($$('#panels .panel:not(details .panel) [data-set^="' + G + '."]').filter((e) => !e.disabled).map((e) => e.dataset.set.split('.')[1]))).filter((k) => F[k].kind !== 'view' && G + '.' + k !== 'tvf.source');       // (tvf.source: two settings in one row, which no Reset card resets)
    const card = keys.map((k) => { const p = at(k).closest('.panel').querySelector('.panel-defaults'); return !!p && p.dataset.keys.split(',').indexOf(G + '.' + k) >= 0; });
    for (const [i, k] of keys.entries()) {
      const had = QA.settings()[G][k], def = QA.defaultIn(G, k, QA.settings()[G]), quiet = own(k), e = at(k);
      const pick = e.tagName === 'SELECT' ? Array.from(e.options).filter((o) => !o.disabled).map((o) => o.value) : e.matches('.segs') ? Array.from(e.querySelectorAll('button[data-v]')).map((o) => o.dataset.v) : [G === 'tvf' && k === 'nest' && QA.settings().tvf.drive === 'Generator' ? '-10, -20' : away[k]];
      const v = pick.find((x) => String(x) !== String(def));
      // (Level control and the choices that open or close rows are read in the state that they make)
      await set({ [G]: { [k]: v } });
      const now = QA.settings()[G], line = own(k), blue = at(k).closest('.row-in, .row').classList.contains('away'), b = at(k).closest('.row-in, .row').querySelector('.own-line [data-act="setting-reset"][data-k="' + k + '"]');
      const named = plain(QA.defaultIn(G, k, now));
      if (b) { b.click(); await until(() => JSON.stringify(QA.settings()[G][k]) === JSON.stringify(named)); QA.render(); QA.renderNow(); }
      out.push({ who, more, k, card: card[i], quiet: had === def ? quiet : null, line, blue, named, got: plain(QA.settings()[G][k]), shown: at(k) ? says(k) : null, left: at(k) ? own(k) : null });
      await set({ [G]: { [k]: had } });
    }
  }
  return out;"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("sweeps"), "an")
    start = {g: dict(ctl.settings[g]) for g in PAGES + ("dac", "session", "path")}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def drive(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + P.STILL + js + " })()"}], timeout=600)[0]
        yield ctl, drive, start
    ctl.shutdown()
    srv.stop()


@pytest.fixture
def an(served):
    ctl, drive, start = served
    ctl.patch_settings(start)
    yield ctl, drive
    ctl.patch_settings(start)


# -- the blue mark -------------------------------------------------------------------------------------------------------------------
@need_browser
@pytest.mark.parametrize("page", PAGES)
def test_every_default_that_a_row_names_is_what_its_reset_puts_in(an, page):
    ctl, drive = an
    ctl.set_user_weighting("Curve", [[20, 0], [20000, -3]])              # (Additional user weighting is there with a curve alone)
    got = drive(WALK % (json.dumps(page), json.dumps(BASE), json.dumps(dict(OTHER, **AWAY_ON.get(page, {}))), json.dumps(STATES[page])))
    ctl.set_user_weighting(points=None)
    bad = []
    for x in got:
        where = (page, x["who"], x["more"], x["k"])
        if not x["card"] or not x["blue"] or x["quiet"] is not None or x["got"] != x["named"] or x["left"] is not None:
            bad.append((where, x))
        elif x["shown"] is not None and not (x["line"].startswith(f"Default {x['shown']}") and x["line"].endswith(" · Reset")) and not (x["k"] == "nest" and x["named"] == ""):
            bad.append((where, x["line"], x["shown"]))       # (the default in the control's own words)
    assert not bad, f"{len(bad)}:\n" + "\n".join(map(str, bad[:30]))
    met = {f"{page}.{x['k']}" for x in got}
    all_ = {f"{page}.{k}" for k, f in ST.SCHEMA[page].items() if f.kind != "view"}
    assert all_ - met == UNSEEN & all_, (all_ - met) ^ (UNSEEN & all_)


def test_every_sweep_page_is_on_the_list_and_none_of_its_controls_is_an_exception():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    row = js.split("QA.MARKS_DEFAULT = [")[1].split("]")[0]
    assert all(f"'{p}'" in row for p in PAGES), row
    assert not [k for k in list(Y.EXEMPT) + sorted(Y.CHANGES_FORM) if k.split(".")[0] in PAGES]


@need_browser
def test_a_list_of_levels_goes_back_to_figures_in_the_unit_it_is_in(an):
    """The fault: the list of a sweep set in volts or watts at the DUT output got the figures in dBV, which it refuses."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    want = {"Output volts": ("0.01, 0.03, 0.1, 0.3, 1", "V"), "Output watts": ("0.01, 0.03, 0.1, 0.3, 1, 3, 10", "W"), "Generator": ("-40, -30, -20, -10, -6, -3, 0", "dBV")}
    for by, (figures, unit) in want.items():
        ctl.patch_settings({"tvl": {"plan": "Custom", "drive": by, "list": "-9, -5" if unit == "dBV" else "0.2, 0.5"}})
        got = drive("""await QA.put('/api/v1/view', { page: 'tvl' }); await until(() => QA.page() === 'tvl'); QA.S.ui.folded = {}; QA.renderNow(); const f = () => $('#panels input[data-set="tvl.list"]'), row = () => f().closest('.row-in'), before = [f().value, text(row().querySelector('.own-line'))];
          row().querySelector('[data-act="setting-reset"]').click(); await until(() => QA.settings().tvl.list !== before[0]); QA.renderNow();
          return [before, f().value, text(row().querySelector('.field span')), row().classList.contains('away'), $$('#panels .hint.bad').map(text), QA.settings().tvl.drive];""")
        assert got[0][1] == f"Default {figures.replace('-', '−')} {unit} · Reset" and got[1].replace("−", "-") == figures and got[2] == unit, (by, got)
        assert got[3:] == [False, [], by], (by, got)


def test_the_route_puts_in_the_default_that_goes_with_the_settings_it_leaves(served):
    ctl, _, start = served
    ctl.patch_settings(start)
    try:
        ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output watts", "list": "2, 3"}, "tvf": {"source": "Outside source", "fit": "Window"}})
        ctl.patch_settings({"tvf": {"win": "Hann"}})
        assert ctl.set_defaults(["tvl.list", "tvf.win"])["changed"] == 2
        assert ctl.settings["tvl"]["list"] == "0.01, 0.03, 0.1, 0.3, 1, 3, 10" and ctl.settings["tvf"]["win"] == "Kaiser 14"
        assert ctl.set_defaults(["tvl.list", "tvf.win"])["changed"] == 0
        # (Reset card resets Level control and Sweep levels as well: the list in dBV goes with those, in whatever order the keys come)
        for keys in (["tvl.list", "tvl.plan", "tvl.drive"], ["tvl.drive", "tvl.plan", "tvl.list"]):
            ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output watts", "list": "2, 3"}})
            ctl.set_defaults(keys)
            assert {k: ctl.settings["tvl"][k] for k in ("list", "plan", "drive")} == {k: ST.SCHEMA["tvl"][k].default for k in ("list", "plan", "drive")}
        ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output volts", "list": "2, 3"}})
        ctl.set_defaults(["tvl.drive", "tvl.list"])                                              # (the plan stays: a list in dBV)
        assert ctl.settings["tvl"]["list"] == ST.SCHEMA["tvl"]["list"].default and ctl.settings["tvl"]["plan"] == "Custom"
    finally:
        ctl.patch_settings(start)


def test_a_reset_past_the_other_end_of_a_range_is_refused_with_its_cause_and_changes_nothing(served):
    """The start of a search is −30 dBV by default. Below a stop of −40 dBV the settings check does not take it: it says so."""
    ctl, _, start = served
    ctl.patch_settings(start)
    try:
        ctl.patch_settings({"maxout": {"startLevel": -60, "top": -40}})
        with pytest.raises(ApiError, match="'Start generator level' can't be above 'Stop generator level'"):
            ctl.set_defaults(["maxout.startLevel"])
        assert (ctl.settings["maxout"]["startLevel"], ctl.settings["maxout"]["top"]) == (-60, -40)
        ctl.set_defaults(["maxout.startLevel", "maxout.top"])
        assert (ctl.settings["maxout"]["startLevel"], ctl.settings["maxout"]["top"]) == (-30, 0)
    finally:
        ctl.patch_settings(start)


# -- rows and cards ------------------------------------------------------------------------------------------------------------------
@need_browser
def test_settling_tolerance_has_the_editor_s_short_choices_and_the_same_values(an):
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    got = drive("""const read = (s) => Array.from($(s).querySelectorAll('button')).map((b) => [b.dataset.v, text(b)]), out = {};
      for (const p of ['tvf', 'tvl']) { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.renderNow(); out[p] = read('#panels [data-ck="' + p + '.settle"]');
        out[p + ' lines'] = $$('#panels [data-ck="' + p + '.settle"] button').map((b) => { const r = document.createRange(); r.selectNodeContents(b); return new Set(Array.from(r.getClientRects()).map((q) => Math.round(q.top))).size; });
        await open({ name: 'a', steps: [{ meas: p, settings: {} }] }); out[p + ' step'] = read('#creator [data-ck="' + p + '.settle"]'); C.close(true); QA.renderNow(); }
      const b = $('#panels [data-ck="tvl.settle"] button[data-v="0.01"]'); b.click(); await until(() => QA.settings().tvl.settle === 0.01); return out;""", 1280)
    assert [got.pop(f"{p} lines") for p in ("tvf", "tvl")] == [[1] * 4] * 2                       # (at the narrowest too, no figure is parted from its unit)
    want = [["null", "Off"], ["0.1", "Within 0.1 dB"], ["0.05", "Within 0.05 dB"], ["0.01", "Within 0.01 dB"]]
    assert got == {k: want for k in ("tvf", "tvf step", "tvl", "tvl step")}, got
    assert ctl.settings["tvl"]["settle"] == 0.01


@need_browser
def test_a_level_sweep_through_a_dac_has_no_card_for_its_one_line(an):
    """Its levels are the test's own: one line that cannot be changed, under the format; the frequency sweep keeps its Sweep card."""
    ctl, drive = an
    ctl.patch_settings(BASE[DAC])
    got = drive("""const out = {}; for (const p of ['tvl', 'tvf']) { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.renderNow();
      const cards = $$('#panels > .panel'), rows = (c) => Array.from(c.querySelectorAll('.row-label > span:first-child')).map(text); out[p] = Object.fromEntries(cards.map((c) => [text(c.querySelector('.panel-fold b')), rows(c)])); out[p + ' line'] = text(Array.from(document.querySelectorAll('#panels .row')).find((r) => text(r.querySelector('.row-label span')) === 'Levels').querySelector('.text')); } return out;""")
    assert "Sweep" not in got["tvl"] and got["tvl"]["Signal source"][-2:] == ["Format", "Levels"], got["tvl"]
    assert "Levels" in got["tvf"]["Sweep"] and "Levels" not in got["tvf"]["Signal source"], got["tvf"]
    assert got["tvl line"] == got["tvf line"] == "Set by this test, from the maximum input level"


# -- the text --------------------------------------------------------------------------------------------------------------------------
def test_every_setting_has_a_paragraph_or_lines_of_its_own_that_the_popover_shows_whole():
    """What an (i) opens with, after the explanation: the topic's paragraph for this setting, or a line for each choice; never the
    general paragraph of a topic that several settings share. No paragraph starts with the explanation over again, and none is longer
    than the popover shows (help.js, PARA_MOST)."""
    from app import terms as TM
    most = int((Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "help.js").read_text(encoding="utf-8").split("PARA_MOST = ")[1].split(";")[0])
    lines = {gk.split(",")[0] for c in T.TERMS["choiceLines"] for gk in c["of"]}
    shared = {"fr.view", "imp.view", "fr.target", "imp.range"}                                    # (each the only setting of its topic, or with lines)
    bad = []
    for g in PAGES:
        for k, f in ST.SCHEMA[g].items():
            gk, own = f"{g}.{k}", (T.HELP[f.topic].get("settings") or {}).get(f"{g}.{k}") if f.topic else None
            if f.kind == "view" or gk in ("tvf.source",) or gk in lines | shared or k in ("sgFrame",):
                continue
            hint = TM.hint(g, k) or ""
            if not own:
                if k in ("band", "lo", "hi", "weightUser", "weight", "win", "range"):              # (the shared cards of every page)
                    continue
                bad.append((gk, "no paragraph of its own"))
            elif len(own) > most:
                bad.append((gk, len(own)))
            elif own.split(".")[0].strip().lower() == hint.rstrip(".").lower():
                bad.append((gk, "says its explanation twice"))
    assert not bad, bad
