"""Noise modulation, Out-of-band tests, Low-level signals and J-test & jitter (docs/ui-rules.md, rules 1 to 4 and 6), in a rendering
browser (tests/browser.py):

- their cards, in the settings column, in the strip and under the results, where they stand in two stacks; nothing is cut off, no
  choice's words touch the edge of its button, in light and in dark, with the Guide open and closed, in PCM and in DSD;
- every setting away from its default is marked, its line names the default, and Reset and Reset card store it: each Reset that is offered
  is one that the settings check (app/settings.py) accepts, and a figure being typed does not come back after one;
- a setting changed since the run on show is amber, with the line of its default under the run's;
- a page without a DSD form says so in a warning that is never folded away, nor with the card it stands in;
- in a closed line of settings that a DSD run does not use, nothing is marked and nothing resets, there and on the pages of a DAC project;
- each explanation is one line in the settings column, no two of a page are the same, and the (i) goes on from it;
- the offset named, and its volts, are those that the run plays and states (app/dacsource.py), out of sight while a change of what they
  hang on is on its way; the page warns of the DC at the output, with the card folded too, and says nothing of either with DSD."""
from __future__ import annotations

import itertools
import json
import math
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_phase3_e as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import dacsource as DS  # noqa: E402
from app import engine as E  # noqa: E402
from app import settings as ST  # noqa: E402
from app import words as W  # noqa: E402
from browser import Browser, need_browser  # noqa: E402
from dac import signals  # noqa: E402
from dac.meas import lowlevel as LL  # noqa: E402
from dac.model import MeasInput  # noqa: E402

pytestmark = need_browser
PAGES = ("nmod", "oob", "lowlevel", "jtest")
BASE = {g: {k: f.default for k, f in ST.SCHEMA[g].items() if f.kind != "view"} for g in PAGES + ("dac",)}
PCM = dict(BASE["dac"], source="Test files")
DSD = dict(PCM, format="DSD", player="I play them")
ALL = {"lowlevel": {"what": "All", "offsetPlan": "One offset"}}            # (every row of the page)
CARDS = {"nmod": (["Signal source"], ["Test", "Presets"]), "oob": (["Signal source"], ["Test", "Presets"]), "jtest": (["Signal source"], ["Test", "Presets"]),
         "lowlevel": (["Signal source"], ["Test", "Offsets and the tone", "Presets"])}
FOLD = {"nmod": "Not used with DSD: Test", "jtest": "Not used with DSD: Test", "oob": "Not used with DSD: Test", "lowlevel": "Not used with DSD: Test, Offsets and the tone"}
SAID = {"nmod": "Which noise modulation test runs.", "oob": "Which test above the audio band runs.", "lowlevel": "Which low-level test runs.", "jtest": "How the jitter test signal is made."}
NO_DSD = "This page has no DSD form: choose PCM on the DAC page to run it."
OWN_SET = "A DSD run plays a set of its own here:"
JS = P.JS + """const kids = (e) => Array.from(e.children).filter((x) => x.matches('.panel, details')).map((e) => Object.assign({ title: e.matches('details') ? text(e.querySelector('summary')) : text(e.querySelector('b')) }, box(e)));
const cards = () => { const S = $$('#panels .page-stacks .cr-stack'); return S.length === 2 ? S.map(kids) : null; };
const cardOf = (title) => $$('#panels .panel').find((p) => text(p.querySelector('b')) === title);
const look = async (arr, dark, guide) => { QA.S.ui.arr = arr; QA.S.ui.theme = dark ? 'dark' : 'light'; QA.S.ui.guide = guide; QA.S.ui.why = true; QA.render(); QA.renderNow(); await new Promise((r) => setTimeout(r, 60)); QA.renderNow(); };
// what does not fit: a card, a button of a choice or the unit of a field wider than its place, and a unit on two lines
const cut = () => $$('#panels .panel, #panels .segs button, #panels .field > span').filter((e) => e.getClientRects().length && (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline' || (e.matches('.field > span') && e.getBoundingClientRect().height > 22))).map((e) => clean(e.className + ' ' + e.textContent).slice(0, 80));
// the buttons of the page's own choices whose words come nearer than 4.9 px to an edge
const tight = (p) => $$('#panels .segs[data-ck^="' + p + '."] button').filter((b) => { const g = document.createRange(); g.selectNodeContents(b); const t = g.getBoundingClientRect(), r = b.getBoundingClientRect(); return r.width && (t.left - r.left < 4.9 || r.right - t.right < 4.9); }).map(text);
const past = () => $$('#panels .field').filter((f) => f.getClientRects().length && Array.from(f.children).some((c) => c.getBoundingClientRect().right > f.getBoundingClientRect().right + 1)).map(text);
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("phase3d"), "dc")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield ctl, srv, b, runs
    ctl.shutdown()
    srv.stop()


@pytest.fixture
def dc(served):
    ctl, srv, b, runs = served

    def put(**groups):
        ctl.patch_settings({g: dict(PCM if g == "dac" else v, **groups.get(g, {})) for g, v in BASE.items()})

    def drive(js, w=1440, h=900):
        return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=600)[0]
    put()

    def steps(js, w=1440, h=900):                                         # (one after another in one tab, a key press among them)
        return b.run(srv.url + "/", w, h, T.READY, [x if isinstance(x, dict) else {"eval": "(async () => { " + JS + x + " })()"} for x in js], timeout=600)
    drive.put, drive.ctl, drive.runs, drive.steps = put, ctl, runs, steps
    yield drive
    put()


# -- the cards ------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("width", (1440, 1280, 1150, 980))
@pytest.mark.parametrize("form", ("PCM", "DSD"))
def test_the_cards_fit_in_every_arrangement(dc, width, form):
    dc.put(dac=PCM if form == "PCM" else DSD, **ALL)
    got = dc("""const out = []; for (const p of %s) { await go(p); for (const arr of ['A', 'B', 'C', 'D']) for (const dark of [false, true]) for (const guide of [false, true]) { await look(arr, dark, guide);
        const c = cards(); out.push({ at: [p, arr, dark, guide], c, cut: cut(), tight: tight(p), past: past(), panels: box($('#panels')), results: box($('.work-main')), next: box($('#panels .next-run')), broken: [QA.errors, QA.unreadable()], wide: document.documentElement.scrollWidth > innerWidth }); } }
      await look('A', false, false); QA.S.ui.guide = false; QA.saveUi(); return out;""" % json.dumps(PAGES), width)
    assert len(got) == 64
    under = set()
    for x in got:
        page, arr, dark, guide = x["at"]
        assert x["c"], x["at"]
        left, right = x["c"]
        every = left + right
        want = CARDS[page]
        if form == "DSD":
            want = (["Signal source"], [FOLD[page], "Presets"])
        assert ([c["title"] for c in left], [c["title"] for c in right]) == want, x
        assert x["cut"] == x["tight"] == [] and x["past"] == [] and x["broken"] == [[], []] and not x["wide"], x
        if arr == "C":
            continue
        if x["panels"]["y"] >= x["results"]["b"] and left[0]["x"] != right[0]["x"]:
            under.add((page, arr))
            P.side_by_side({"left": left, "right": right, "over": [], "broken": x["broken"]}, 280)
            assert x["next"]["w"] >= 2 * left[0]["w"] and x["next"]["b"] < left[0]["y"], x
        else:
            assert len({(c["x"], c["w"]) for c in every}) == 1 and all(a["b"] < b["y"] for a, b in zip(every, every[1:])), x
    if width == 1150:
        assert under == set(itertools.product(PAGES, "ABD")), under


@pytest.mark.parametrize("width", (1440, 1150))
def test_a_folded_card_is_as_wide_as_the_others_of_its_stack(dc, width):
    dc.put(**ALL)
    got = dc("""const out = []; for (const p of %s) { await go(p); await look('A', false, false); const a = cards(); for (const c of a.flat()) { cardOf(c.title).querySelector('.panel-fold').click(); await until(() => cardOf(c.title).classList.contains('folded')); }
      out.push([p, a, cards(), $$('#panels .panel.folded').length]); QA.S.ui.folded = {}; QA.saveUi(); } return out;""" % json.dumps(PAGES), width)
    for page, before, after, n in got:
        assert n == len(before[0] + before[1]) == len(after[0] + after[1])
        for a, b in zip(before, after):
            assert len({c["w"] for c in b}) == 1 and 0 <= b[0]["w"] - a[0]["w"] <= 16, (page, before, after)


def test_a_page_without_a_dsd_form_warns_of_it_outside_the_fold(dc):
    dc.put(dac=DSD, **ALL)
    got = dc("""const out = {}; for (const p of %s) { await go(p); const w = $$('#panels .hint.warn, #panels .hint.fact').find((h) => /DSD/.test(h.textContent)), d = $('#panels details.panel-unused');
        const b = $$('#panels button').find((x) => text(x) === 'Format and level on the DAC page'); out[p] = [w.className, text(w), !!w.closest('details'), !!w.getClientRects().length, !!b && !!b.getClientRects().length && !b.closest('details'), text(d.querySelector('summary')), d.open]; } return out;""" % json.dumps(PAGES))
    for p in PAGES:
        cls, words, folded, shown, way, line, is_open = got[p]
        refused = p in ("nmod", "jtest")
        assert ("warn" in cls) is refused and (words.endswith(NO_DSD) if refused else words.startswith(OWN_SET)), got[p]
        assert not folded and shown and way and line == FOLD[p] and not is_open, got[p]
        try:                                                               # (and the app has none, or has one)
            DS.plans(p, dc.ctl.settings)
            taken = True
        except Exception as e:  # noqa: BLE001
            assert "no DSD form" in str(e), e
            taken = False
        assert taken is not refused, p


# -- the mark, Reset and Reset card -------------------------------------------------------------------------------------------------------
# (setting: the default as its line names it)
NAMED = {("nmod", "what"): "Both", ("oob", "what"): "Out-of-band noise", ("lowlevel", "what"): "Low-level tone", ("lowlevel", "offsetPlan"): "½, ¼ and ⅛ of full scale",
         ("lowlevel", "offset"): "0.5 of full scale", ("lowlevel", "toneAt"): "1 kHz", ("jtest", "bits"): "24 bits"}


def other_values(g, k):
    f = ST.SCHEMA[g][k]
    return [c for c in f.choices if c != f.default] if f.choices else [-1.0, 0.25, 1.0]


def test_every_setting_of_the_pages_is_named_here():
    assert set(NAMED) == {(g, k) for g in PAGES for k in BASE[g]}


@pytest.mark.parametrize("page", PAGES)
def test_a_setting_away_from_its_default_is_marked_and_reset_stores_the_default(dc, page):
    cases = []
    for (g, k), words in NAMED.items():
        if g == page:
            for v in other_values(g, k):
                state = dict(BASE[g], **(ALL["lowlevel"] if g == "lowlevel" else {}))
                state["offsetPlan" if k == "offset" else k] = "One offset" if k == "offset" else BASE[g][k]
                cases.append([g, k, state, v, words])
    got = dc("""const out = [], see = (gk) => { const r = rowOf(gk); return r && [r.classList.contains('away'), own(r), !!r.querySelector('.own-line [data-act="setting-reset"]')]; };
      for (const [g, k, state, v] of %s) { const gk = g + '.' + k; await go(g); await set({ [g]: state }); const x = { before: see(gk) }; await set({ [g]: { [k]: v } }); x.away = see(gk);
        x.keys = $$('#panels .panel-defaults').flatMap((b) => b.dataset.keys.split(',')); rowOf(gk).querySelector('.own-line [data-act="setting-reset"]').click(); await until(() => QA.settings()[g][k] === QA.S.schema.groups[g][k].default); await QA.settled(); draw();
        x.after = see(gk); x.stored = QA.S.server.settings[g][k]; out.push(x); } return out;""" % json.dumps(cases))
    assert len(got) == len(cases) > 0
    for (g, k, state, v, words), x in zip(cases, got):
        assert x["before"][0] is False and x["away"] == [True, f"Default {words} · Reset", True] and f"{g}.{k}" in x["keys"], (g, k, v, x)
        assert x["after"][0] is False and x["stored"] == BASE[g][k], (g, k, v, x)


def states(page):
    """The page's settings in every combination of their choices, each in PCM and in DSD, at two formats."""
    keys = list(BASE[page])
    for dac in (PCM, dict(PCM, rate=192000, bits=16, inputBits=12), DSD):
        for vals in itertools.product(*[[BASE[page][k]] + other_values(page, k)[:7] for k in keys]):
            yield dac, dict(zip(keys, vals))


@pytest.mark.parametrize("page", PAGES)
def test_every_reset_offered_is_one_the_app_accepts(dc, page):
    """In every combination of the page's choices, with PCM: a line per setting away from its default that has a row, with a Reset where and only
    where the settings check takes the default, and Reset card with all of the card's."""
    want = [(d, s) for d, s in states(page)]
    if page == "lowlevel":
        want = want[::5]
    got = dc("""await go('%s'); const keep = QA.settings, out = []; for (const [d, s] of %s) { const S = plain(QA.S.server.settings); Object.assign(S.dac, d); Object.assign(S['%s'], s); QA.settings = () => S; const e = document.createElement('div');
        try { e.innerHTML = QA.panels('%s'); } finally { QA.settings = keep; }
        const rows = {}; e.querySelectorAll('.row').forEach((r) => { const c = r.querySelector('[data-set^="%s."]'), l = r.querySelector('.own-line'); if (c) rows[c.dataset.set.split('.')[1]] = [r.classList.contains('away'), l ? clean(l.textContent) : null, !!r.querySelector('[data-act="setting-reset"]')]; });
        out.push([rows, Array.from(e.querySelectorAll('.panel-defaults')).flatMap((b) => b.dataset.keys.split(','))]); } return out;""" % (page, json.dumps(want), page, page, page), 1440)
    assert len(got) == len(want)
    offered = 0
    for (dac, s), (rows, keys) in zip(want, got):
        now = json.loads(json.dumps(dc.ctl.settings))
        now["dac"].update(dac)
        now[page].update(s)
        for k, (away, line, reset) in rows.items():
            # (with DSD every one of these settings is in the closed line, drawn plainly)
            assert away is (dac["format"] == "PCM" and s[k] != BASE[page][k]) and (line is not None) is away, (s, k, rows)
            if away:
                try:
                    ST.validate_patch(now, {page: {k: BASE[page][k]}})
                    taken = True
                except ST.SettingsError:
                    taken = False
                assert reset is taken and (f"{page}.{k}" in keys) is taken, (s, k, rows, keys)
                offered += 1
    assert offered >= len(want) / 3


def test_reset_card_resets_its_card_alone_and_a_typed_figure_does_not_come_back(dc):
    dc.put(lowlevel=dict(ALL["lowlevel"], offset=0.25, toneAt="Near 1 kHz, clear of mains and USB lines"))
    got = dc("""await go('lowlevel'); const e = $('#panels input[data-set="lowlevel.offset"]'); e.focus(); e.value = '0.7'; e.dispatchEvent(new Event('input', { bubbles: true }));
      const b = cardOf('Offsets and the tone').querySelector('.panel-defaults'), said = [text(b), b.dataset.keys.split(',').sort()]; b.click(); await until(() => QA.S.server.settings.lowlevel.offsetPlan !== 'One offset'); await QA.settled(); draw();
      const one = plain(QA.S.server.settings.lowlevel); await set({ lowlevel: { offsetPlan: 'One offset' } }); const held = $('#panels input[data-set="lowlevel.offset"]').value;
      const c = $('#panels input[data-set="lowlevel.offset"]'); c.focus(); c.value = '0.3'; c.dispatchEvent(new Event('change', { bubbles: true })); await until(() => QA.S.server.settings.lowlevel.offset === 0.3); await QA.settled(); draw();
      const d = $('#panels input[data-set="lowlevel.offset"]'); d.focus(); d.value = '0.9'; d.dispatchEvent(new Event('input', { bubbles: true })); rowOf('lowlevel.offset').querySelector('[data-act="setting-reset"]').click(); await until(() => QA.S.server.settings.lowlevel.offset === 0.5); await QA.settled(); draw();
      return [said, one, held, $('#panels input[data-set="lowlevel.offset"]').value, QA.S.server.settings.lowlevel.offset];""")
    said, one, held, after, stored = got
    assert said == ["Reset card", ["lowlevel.offset", "lowlevel.offsetPlan", "lowlevel.toneAt"]]
    assert {k: one[k] for k in BASE["lowlevel"]} == dict(BASE["lowlevel"], what="All")              # (Test has a card of its own)
    assert held == after == "0.5" and stored == 0.5


@pytest.mark.parametrize("page, key, value, words", (("nmod", "what", "Signal modulation (6.4.4)", ("Both", "Signal modulation")), ("oob", "what", "Images", ("Out-of-band noise", "Images")),
                                                    ("lowlevel", "what", "Staircase", ("Low-level tone", "Staircase")), ("jtest", "bits", 16, ("24 bits", "16 bits"))))
def test_a_setting_changed_since_the_run_has_the_run_s_line_first_and_then_the_default_s(dc, page, key, value, words):
    """(each run on show was made with its page's settings at their defaults)"""
    got = dc("""await go('%s'); await set({ '%s': { '%s': %s } }); const r = rowOf('%s.%s'); return [r.className.split(' '), Array.from(r.children).filter((e) => e.matches('.was, .own-line')).map(text)];""" % (page, page, key, json.dumps(value), page, key))
    classes, lines = got
    assert {"chg", "run", "away"} <= set(classes), got                      # (amber: the run's mark goes before the default's, which test_ui_rules_pattern.py holds)
    assert len(lines) == 2 and lines[0].startswith(f"This run {words[0]} → next run {words[1]}") and lines[1] == f"Default {words[0]} · Reset", got


# -- the texts --------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("width", (1440, 1280))
def test_each_explanation_is_one_line_of_its_own(dc, width):
    dc.put(**ALL)
    got = dc("""const out = {}; for (const p of %s) { await go(p); await look('A', false, false); out[p] = $$('#panels .panel').filter((c) => c.querySelector('[data-set^="' + p + '."]')).map((c) => ({ title: text(c.querySelector('b')), say: text(c.querySelector('.card-say')),
        rows: Array.from(c.querySelectorAll('.row')).map((r) => { const h = r.querySelector('.hint.expl'); return [text(r.querySelector('.row-label > span')), h && text(h), h && Math.round(h.getBoundingClientRect().height / parseFloat(getComputedStyle(h).lineHeight))]; }) })); } return out;""" % json.dumps(PAGES), width)
    for p, cards in got.items():
        assert cards[0]["title"] == "Test" and cards[0]["say"] == SAID[p]
        words = [c["say"] for c in cards] + [r[1] for c in cards for r in c["rows"]]
        assert None not in words and len(set(words)) == len(words), (p, words)
        assert all(r[2] == 1 for c in cards for r in c["rows"]), (p, cards)


def test_the_i_goes_on_from_the_explanation_and_never_says_it_again(dc):
    dc.put(**ALL)
    got = dc("""const out = {}; for (const p of %s) { await go(p); for (const k of $$('#panels [data-ck^="' + p + '."], #panels [data-set^="' + p + '."]').map((e) => e.dataset.ck || e.dataset.set)) { if (out[k]) continue; const r = rowOf(k);
        r.querySelector('.info').scrollIntoView({ block: 'nearest' }); QA.openPop(r.querySelector('.info'), 'click'); out[k] = [text(r.querySelector('.hint.expl')), $$('#infoPop .pop-body p').map(text), text($('#infoPop'))]; QA.closePop(false); } } return out;""" % json.dumps(PAGES))
    assert set(got) == {f"{g}.{k}" for g, k in NAMED}
    for k, (hint, paras, pop) in got.items():
        assert paras[0] == hint and pop.count(hint) == 1 and len(pop) > len(hint) + 100, (k, hint, pop)
    dc_words = "A DC-coupled DAC passes the offset to its output. Check that the connected equipment can accept DC."
    assert {k for k, (_, paras, _) in got.items() if dc_words in paras[1:2]} == {"lowlevel.offset", "lowlevel.offsetPlan"}, got
    # (each about its own setting)
    assert len({pop for _, _, pop in got.values()}) == len(got)


@pytest.mark.parametrize("what, plan, names", (
    ("Low-level tone", "One offset", "Test and Low-level tone frequency"), ("Staircase", "One offset", "Test"), ("Tone on an offset", BASE["lowlevel"]["offsetPlan"], "Test and DC offset mode"),
    ("Tone on an offset", "One offset", "Test, DC offset mode and DC offset"), ("All", "One offset", "Test, DC offset mode, DC offset and Low-level tone frequency"),
    ("All", BASE["lowlevel"]["offsetPlan"], "Test, DC offset mode and Low-level tone frequency")))
def test_the_line_under_format_names_the_settings_the_page_shows(dc, what, plan, names):
    dc.put(lowlevel={"what": what, "offsetPlan": plan})
    line, rows = dc("""await go('lowlevel'); return [$$('#panels .hint.fact').map(text).find((t) => /^Uses /.test(t)), $$('#panels .row').filter((r) => r.querySelector('[data-set^="lowlevel."]')).map((r) => text(r.querySelector('.row-label > span')))];""")
    assert line == f"Uses {names} from this page. All other settings come from the DAC page."
    assert names.replace(" and ", ", ").split(", ") == rows


# -- the offset that the run plays ----------------------------------------------------------------------------------------------------------
LOWERED = ("Lowered to ", " of full scale to leave room for the tone")
OUT = "A DC-coupled DAC passes the offset to its output. Check that the connected equipment can accept DC."
OFFSET_ROW = """const facts = (gk) => { const r = rowOf(gk); return r && Array.from(r.querySelectorAll('.hint.fact:not(.own-line)')).map(text); }, warns = (gk) => { const r = rowOf(gk); return r && Array.from(r.querySelectorAll('.hint.warn')).map(text); };
"""


def volts_dc(ctl, dac, x):
    """The volts DC of an offset of x of full scale as the run states them, with the last check of the DAC as `dac` has it."""
    now = json.loads(json.dumps(ctl.settings))
    now["dac"].update(dac)
    full, _from = DS.full_scale_volts(DS.dac_settings(now), ctl._dac_levels(now))
    return W.minus(W.si(x * math.sqrt(2) * full, "V"))


def in_force(dac, found):
    """The run's own parts for the tones on an offset: the word length in force as app/dacsource.py acquire takes it."""
    bits, _how = DS.input_word_length({"dac": dac}, {"bitsInUse": found})
    return bits, DS._Pcm(rate=48000, bits=dac["bits"], dither="tpdf" if dac["dither"] == "Triangular" else "off", seed=1, acquisition_s=1.0, l1=0.0,
                         edge=20000.0, word=DS._word(dac, bits))


@pytest.mark.parametrize("found", (None, 16, 12))
def test_the_offset_and_the_volts_on_the_page_are_those_that_the_run_plays(dc, monkeypatch, found):
    """The word length entered, found by the last DAC check, or neither; at both ends of the range, the offsets half an LSB from the
    largest that fits among them."""
    levels = dc.ctl._dac_levels
    monkeypatch.setattr(dc.ctl, "_dac_levels", lambda s=None: dict(levels(s) or {}, bitsInUse=found))
    cases, want, further = [], [], set()
    for bits, dither, entered in itertools.product((16, 24), ("Triangular", "Off"), (0, 12, 20)):
        dac = dict(PCM, bits=bits, dither=dither, inputBits=entered, fullScaleV=2)
        in_bits, P_ = in_force(dac, found)
        word = P_.bits_for("offset-tone")
        fs = 2.0 ** (word - 1)
        lo, hi = DS._EX.offset_limits(word, 10 ** (DS._EX.OFFSET_TONE_DBFS / 20) * fs, dither == "Triangular")
        top, low = math.floor(hi), math.ceil(lo)
        for x in ((top - 0.5) / fs, top / fs, (top + 0.5) / fs, (top + 1) / fs, low / fs, (low - 0.5) / fs, (low - 1) / fs, 0.99896, 1.0, -1.0, 0.3):
            g = {"what": "All", "offsetPlan": "One offset", "offset": x}
            (asked, part), = DS._offset_lsbs(P_, g)
            # (what is sent sits on: at the negative end the signal itself takes one LSB more off, for its true peak)
            played = round(float(signals.make(P_.spec("offset-tone", offset_lsb=part)).ideal.mean()))
            assert abs(part) - abs(played) in (0, 1)
            further.add(part != played)
            now = json.loads(json.dumps(dc.ctl.settings))
            now["dac"].update(dac)
            now["lowlevel"].update(g)
            assert [p.name for p in DS.plans("lowlevel", now, input_bits=in_bits) if p.name.startswith("offset:")] == [f"offset:{part}"]
            cases.append([dac, g, played / fs])
            want.append((asked != played, x, volts_dc(dc.ctl, dac, played / fs)))
    got = dc(OFFSET_ROW + """await go('lowlevel'); const out = []; for (const [d, g] of %s) { await set({ dac: d, lowlevel: g }); out.push([facts('lowlevel.offset'), QA.S.server.settings.lowlevel.offset]); } return out;""" % json.dumps(cases))
    met = set()
    for (dac, g, played), (lowered, x, volts), (facts, stored) in zip(cases, want, got):
        at = (dac["bits"], dac["dither"], dac["inputBits"], found, x, played, facts)
        assert stored == x and facts[0].startswith(volts + " DC on both channels"), (at, volts)
        assert len(facts) == 1 + lowered and all(f.startswith(LOWERED[0]) and f.endswith(LOWERED[1]) for f in facts[1:]), at
        if lowered:
            said = float(facts[1][len(LOWERED[0]):].split(" ")[0].replace("−", "-"))
            assert abs(said) < abs(x) and abs(said - played) <= 0.0005 * abs(played), at
        met.add(lowered)
    assert met == further == {True, False}


def test_the_three_fixed_offsets_are_played_as_they_are(dc, monkeypatch):
    levels = dc.ctl._dac_levels
    for found in (None, 8, 16):
        monkeypatch.setattr(dc.ctl, "_dac_levels", lambda s=None: dict(levels(s) or {}, bitsInUse=found))
        cases = [dict(PCM, bits=b, dither=d, inputBits=n, fullScaleV=2) for b, d, n in itertools.product((16, 24), ("Triangular", "Off"), (0, 8, 20))]
        for dac in cases:
            assert all(a == p for a, p in DS._offset_lsbs(in_force(dac, found)[1], {"offsetPlan": BASE["lowlevel"]["offsetPlan"]}))
        got = dc(OFFSET_ROW + """await go('lowlevel'); const out = []; for (const d of %s) { await set({ dac: d, lowlevel: { what: 'Tone on an offset' } }); out.push(facts('lowlevel.offsetPlan')); } return out;""" % json.dumps(cases))
        for dac, f in zip(cases, got):
            assert len(f) == 1 and f[0].startswith(", ".join(volts_dc(dc.ctl, dac, x) for x in (0.5, 0.25, 0.125)) + " DC at the DAC output"), (dac, f)


def test_a_step_of_a_sequence_names_an_offset_near_full_scale_as_the_most(dc):
    """The editor has no plan of a run: it never names a figure that the run may lower."""
    got = dc("""const out = {}; for (const x of [0.5, 0.74, 0.999, -1]) { const c = QA.creator.openImport({ name: 'a', steps: [{ meas: 'lowlevel', settings: { dac: { source: 'Test files' }, lowlevel: { what: 'Tone on an offset', offsetPlan: 'One offset', offset: x } } }] });
        const e = await until(() => { QA.renderNow(); return $('#creator [data-set="lowlevel.offset"]'); }), r = e.closest('.row'); out[x] = [Array.from(r.querySelectorAll('.hint.fact')).map(text), $$('#creator .hint.warn').map(text)]; QA.creator.close(true); } return out;""")
    for x, (facts, warns) in got.items():
        said = [f for f in facts if " DC on both channels" in f]
        assert len(said) == 1 and said[0].startswith("At most ") is (x in ("0.999", "-1")) and not any(LOWERED[0] in f for f in facts), got
        assert sum(OUT in w for w in warns) == 1, got


# (what the last DAC check found: the maximum input level and the output there, the gain; the maker's figure; the volts at 1/8 of full scale)
CHECKED = ((-2.0, 1.6, 6.0, 0, "356 mV"), (None, None, 6.0, 0, None), (None, None, 6.0, 2.0, "354 mV"), (-2.0, 1.6, None, 2.0, "356 mV"), (None, None, None, 2.0, "354 mV"),
           (None, None, None, 0, None))
NO_VOLTS = "Voltage not known until the DAC check measures the maximum input and output levels, or Rated full-scale output is entered on the DAC page."


@pytest.mark.parametrize("l1, l2, gain, maker, volts", CHECKED)
def test_the_volts_on_the_page_are_those_that_the_run_states(dc, tmp_path, l1, l2, gain, maker, volts):
    """One source, the run's own: the maximum input level and the output there first, then the maker's figure, and never the gain alone; on the page,
    in the words of the run before the tone plays, in its result, and in a step of a sequence."""
    ctl, case = dc.ctl, CHECKED.index((l1, l2, gain, maker, volts))
    rate, bits = ((88200, 24), (96000, 24), (176400, 24), (192000, 24), (88200, 16), (96000, 16))[case]        # (a format of its own, so that no other check counts)
    dac = dict(PCM, rate=rate, bits=bits, fullScaleV=maker)
    dc.put(dac=dac, lowlevel={"what": "Tone on an offset", "offsetPlan": "One offset", "offset": 0.125})
    record = {"l1Dbfs": l1, "l2V": l2, "gainDbVfs": gain}
    with ctl.lock:
        ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), {"generic": "dac", "summary": "", "checks": [], "graph": {"views": {}},
                            "channels": {c: {"gainDbVfs": gain} for c in "LR"}, "dac": {"format": DS.format_words(dac), "paths": [], "record": record, "l1Dbfs": l1, "l2V": l2}}, None)
        levels = ctl._dac_levels(ctl.settings)
    assert {k: levels[k] for k in record} == record
    run = [DS.offset_dc_words(p, ctl.settings["dac"], levels) for p in DS.plans("lowlevel", ctl.settings) if p.name.startswith("offset:")]
    full, _ = LL._fs_output_v(MeasInput(parts={}, settings={"dac": ctl.settings["dac"]}, l1_dbfs=l1, l2_v=l2))
    # (the run writes the figure in volts: 356 mV as +0.356 V)
    said = f", +{int(volts.split()[0]) / 1000:.3f} V DC at the DAC's output" if volts else ""
    assert len(run) == 1 and (said in run[0] if volts else run[0] == "It plays a DC offset of +0.125 of full scale."), run
    assert (full is None) is (volts is None) and (volts is None or W.si(0.125 * math.sqrt(2) * full, "V") == volts)
    want = NO_VOLTS if volts is None else volts + " DC on both channels, from " + ("the last DAC check" if l1 is not None else "Rated full-scale output")
    got = dc(OFFSET_ROW + """await go('lowlevel'); await set({ lowlevel: { offset: 0.25 } }); await set({ lowlevel: { offset: 0.125 } }); const a = facts('lowlevel.offset'), d = QA.S.server.dac;
      QA.creator.openImport({ name: 'a', steps: [{ meas: 'lowlevel', settings: { dac: { source: 'Test files' }, lowlevel: { what: 'Tone on an offset', offsetPlan: 'One offset', offset: 0.125 } } }] });
      const e = await until(() => { QA.renderNow(); return $('#creator [data-set="lowlevel.offset"]'); }), r = e.closest('.row'), b = Array.from(r.querySelectorAll('.hint.fact')).map(text); QA.creator.close(true); return [a, b, [d.l1Dbfs, d.l2V, d.gainDbVfs]];""")
    assert got[2] == [l1, l2, gain] and got[0] == [want], got
    assert [t for t in got[1] if "DC on" in t or "Voltage not known" in t] == [want], got


def test_the_lines_of_the_plan_are_out_of_sight_while_a_change_is_on_its_way(dc):
    """One offset changed from +1 to −0.5 while the app has not answered: the volts and the line about the lowered offset are those of +1. The same for the
    rated output, a reset and a refused change; and no row moves meanwhile."""
    dc.put(dac=dict(PCM, rate=48000, fullScaleV=2), lowlevel={"what": "All", "offsetPlan": "One offset", "offset": 1.0})
    out = dc(OFFSET_ROW + """await go('lowlevel'); const patch = QA.patch, post = QA.post, out = {}; let go1, held; const hold = () => { held = new Promise((r) => { go1 = r; }); };
      QA.patch = async (...a) => { await held; return patch(...a); }; QA.post = async (...a) => { if (/defaults/.test(a[0])) await held; return post(...a); };
      const seen = () => { const r = rowOf('lowlevel.offset'); return Array.from(r.querySelectorAll('.hint.fact:not(.own-line)')).filter((h) => getComputedStyle(h).visibility === 'visible').map(text); }, high = () => Math.round(rowOf('lowlevel.toneAt').getBoundingClientRect().top - rowOf('lowlevel.offset').getBoundingClientRect().top);
      const dcWarns = () => warns('lowlevel.offsetPlan').length, still = () => { QA.render(); QA.renderNow(); return seen(); };
      const type = (v) => { const e = $('#panels input[data-set="lowlevel.offset"]'); e.focus(); e.value = v; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); };
      const watch = async (name, act) => { hold(); const x = { before: seen(), top: high() }; act(); await null; await null; x.at = seen(); x.topAt = high(); x.warns = dcWarns(); x.typed = $('#panels input[data-set="lowlevel.offset"]').value; x.drawn = still(); QA.applyState(plain(QA.S.server)); QA.renderNow(); x.state = seen(); go1(); await QA.settled(); draw(); x.after = seen(); out[name] = x; };
      await watch('offset', () => type('-0.5')); await watch('back', () => type('1')); await watch('refused', () => type('5')); await watch('again', () => type('1')); await watch('maker', () => { QA.set('dac', 'fullScaleV', 3); });
      await watch('dither', () => { QA.set('dac', 'dither', 'Off'); }); await watch('other page', () => { QA.set('thd', 'avg', 2); }); await watch('reset', () => rowOf('lowlevel.offset').querySelector('[data-act="setting-reset"]').click()); QA.patch = patch; QA.post = post; return out;""")
    now = json.loads(json.dumps(dc.ctl.settings))
    v = lambda x, maker: volts_dc(dc.ctl, dict(now["dac"], fullScaleV=maker), x)  # noqa: E731
    assert out["offset"]["typed"] == "-0.5"
    for name, x in out.items():
        waits = name != "other page"
        assert x["at"] == x["drawn"] == x["state"] == ([] if waits else x["before"]), (name, x)
        # (a reset takes the row's line of its default away at once, as on every row)
        assert (name == "reset" or x["top"] == x["topAt"]) and x["warns"] == 1, (name, x)
        # (a refused change has its reason in place of the row's facts, until the next)
        assert len(x["after"]) == {"offset": 1, "reset": 1, "refused": 0}.get(name, 2) and (x["before"] != []) is (name != "again"), (name, x)
    assert out["offset"]["before"][1].startswith(LOWERED[0]) and out["offset"]["after"][0].startswith(v(-0.5, 2)), out["offset"]
    assert out["again"]["after"] == out["refused"]["before"] == out["offset"]["before"] and out["reset"]["after"][0].startswith(v(0.5, 3)), out


def in_editor(*steps):
    """[[the facts under DC offset mode and DC offset, every warning of the step] for each step's settings], drawn by the sequence editor."""
    return """const out = []; for (const s of %s) { QA.creator.openImport({ name: 'a', steps: [{ meas: 'lowlevel', settings: s }] }); await until(() => { QA.renderNow(); return $('#creator [data-set="lowlevel.offsetPlan"]'); });
      out.push([['offsetPlan', 'offset'].flatMap((k) => { const e = $('#creator [data-set="lowlevel.' + k + '"]'); return e ? Array.from(e.closest('.row').querySelectorAll('.hint.fact')).map(text) : []; }), $$('#creator .hint.warn').map(text)]); QA.creator.close(true); } return out;""" % json.dumps(steps)


def test_a_dsd_step_of_a_sequence_says_nothing_of_an_offset(dc):
    """A DSD run of Low-level signals plays a set of its own, with no offset (app/dacsource.py _offsets_planned)."""
    steps = [{"dac": dict(source="Test files", player="I play them", format=form), "lowlevel": {"what": what, "offsetPlan": plan, "offset": 1.0}}
             for form in ("DSD", "PCM") for what in ("Tone on an offset", "All") for plan in ST.SCHEMA["lowlevel"]["offsetPlan"].choices]
    dc.put(dac={"fullScaleV": 2})
    got = dc(in_editor(*steps))
    for step, (facts, warns) in zip(steps, got):
        pcm = step["dac"]["format"] == "PCM"
        assert any(" DC " in f for f in facts) is pcm and any(OUT in w for w in warns) is pcm, (step, facts, warns)
        now = json.loads(json.dumps(dc.ctl.settings))
        now["dac"].update(step["dac"])
        now["lowlevel"].update(step["lowlevel"])
        assert any(p.name.startswith("offset:") for p in DS.plans("lowlevel", now)) is pcm


def test_at_most_is_never_below_what_the_run_can_play(dc):
    """Over the word lengths (the stream's, the one entered and the one that the DAC check finds), the dither and the offsets."""
    offsets = [0.7401, 0.75, 0.754, 0.758, 0.79, 0.81, 0.83, 0.9, 0.95, 0.97, 0.99, 0.99896, 1.0]
    offsets += [-x for x in offsets[::3]]
    dacs = [dict(source="Test files", bits=b, dither=d, inputBits=n) for b in (16, 24) for d, n in (("Triangular", 0), ("Triangular", 8), ("Triangular", 9), ("Triangular", 12), ("Triangular", 20), ("Triangular", 32), ("Off", 0), ("Off", 8))]
    cases = [(d, x) for d in dacs for x in offsets]
    dc.put(dac={"fullScaleV": 2})
    got = dc(in_editor(*[{"dac": d, "lowlevel": {"what": "Tone on an offset", "offsetPlan": "One offset", "offset": x}} for d, x in cases]))
    full, _ = DS.full_scale_volts(dc.ctl.settings["dac"], dc.ctl._dac_levels())
    figure = lambda t: abs(float(t.replace("−", "-").split(" ")[0])) * (1e-3 if t.split(" ")[1] == "mV" else 1)  # noqa: E731
    closest = {}
    for (d, x), (facts, _) in zip(cases, got):
        line, = [f for f in facts if " DC on both channels" in f]
        assert line.startswith("At most "), (d, x, line)
        said = figure(line[len("At most "):])
        now = dict(DS.dac_settings(dc.ctl.settings), **d)
        for found in [None] + list(range(4, 25)):
            word = DS._word(now, DS.input_word_length({"dac": now}, {"bitsInUse": found})[0])
            P_ = DS._offset_pcm(now, word)
            (_, part), = DS._offset_lsbs(P_, {"offsetPlan": "One offset", "offset": x})
            plays = figure(W.si(abs(part) / 2.0 ** (P_.bits_for("offset-tone") - 1) * math.sqrt(2) * full, "V"))
            assert said >= plays and (part > 0) is (x > 0) is ("−" not in line.split(" DC")[0]), (d, x, found, line, plays)
            closest[(d["inputBits"], d["dither"], x)] = min(closest.get((d["inputBits"], d["dither"], x), 9.0), said - plays)
    # (and no looser than the word length leaves open: where it is known, within 0.4 % of full scale and what the tone needs)
    assert all(gap <= 0.03 * full * math.sqrt(2) for (n, dith, x), gap in closest.items() if n >= 8 or dith == "Off"), closest


# -- the DC at the output ------------------------------------------------------------------------------------------------------------------
def test_while_the_test_plays_an_offset_the_page_warns_of_the_dc_at_the_output(dc):
    got = dc(OFFSET_ROW + """await go('lowlevel'); const out = []; for (const why of [true, false]) for (const what of QA.S.schema.groups.lowlevel.what.choices) for (const plan of QA.S.schema.groups.lowlevel.offsetPlan.choices) { QA.S.ui.why = why; await set({ lowlevel: { what, offsetPlan: plan } });
        out.push([what, warns('lowlevel.offsetPlan'), $$('#panels .hint').filter((h) => /DC-coupled/.test(h.textContent)).length]); } QA.S.ui.why = true; return out;""")
    assert len(got) == 24
    for what, warns, n in got:
        plays = what in ("Tone on an offset", "All")
        assert warns == ([f"⚠ {OUT}"] if plays else None) and n == plays, (what, warns, n)


def test_a_folded_offsets_card_keeps_the_warning_of_the_dc(dc):
    """Folded, and after another page has been on show; nothing else of the card shows, and nothing at all where the test plays no offset or the format is DSD."""
    got = dc("await go('lowlevel');" + """const nav = async (p) => { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); draw(); }, out = [], NAMES = ['Offsets and the tone', 'Offsets', 'Tone frequency'];
      const mine = () => NAMES.map(cardOf).find(Boolean), see = () => { const c = mine(); return c && [text(c.querySelector('b')), c.classList.contains('folded'), Array.from(c.querySelectorAll('.row')).map((r) => [text(r), !!r.getClientRects().length]), $$('#panels .hint.warn').filter((h) => /DC-coupled/.test(h.textContent)).length]; };
      for (const what of ['Tone on an offset', 'All', 'Low-level tone']) { await set({ lowlevel: { what } }); if (!mine().classList.contains('folded')) mine().querySelector('.panel-fold').click(); await until(() => mine().classList.contains('folded')); const a = see(); await nav('jtest'); await nav('lowlevel'); out.push([what, a, see()]); }
      await set({ dac: %s, lowlevel: { what: 'All' } }); out.push(['DSD', see(), see()]); QA.S.ui.folded = {}; QA.saveUi(); return out;""" % json.dumps(DSD))
    title = {"Tone on an offset": "Offsets", "All": "Offsets and the tone", "Low-level tone": "Tone frequency", "DSD": "Offsets and the tone"}
    for what, folded, again in got:
        stays = what in ("Tone on an offset", "All")
        assert folded == again == [title[what], True, [[f"⚠ {OUT}", True]] if stays else [], int(stays)], (what, folded, again)


# -- a closed line of settings that the run does not use ---------------------------------------------------------------------------------------
LINE = """const inside = () => { const d = $('#panels details.panel-unused'); d.open = true; return { line: text(d.querySelector('summary')), rows: d.querySelectorAll('.row').length, marks: Array.from(d.querySelectorAll('.away, .own-line, .panel-defaults, [data-act="setting-reset"], .chg, .was')).map((e) => e.className),
  said: Array.from(d.querySelectorAll('.hint')).map(text).filter((t) => /full scale for the tone|DC-coupled|DC on both|DC at the/.test(t)) }; };
"""
AWAY = {"nmod": {"what": "Signal modulation (6.4.4)"}, "oob": {"what": "Images"}, "jtest": {"bits": 16}, "lowlevel": {"what": "All", "offsetPlan": "One offset", "offset": 1.0, "toneAt": "Near 1 kHz, clear of mains and USB lines"}}


@pytest.mark.parametrize("page", PAGES)
def test_a_setting_in_the_closed_line_is_drawn_plainly_and_nothing_resets_it(dc, page):
    """(each page has a run on show, made with the defaults: with PCM the same settings are amber)"""
    dc.put(**AWAY)
    pcm, dsd, back = dc(LINE + """await go('%s'); const marks = () => ['.row.away', '.own-line', '.row.chg', '.panel-defaults:not([disabled])'].map((s) => $$('#panels .panel ' + s).length); const a = marks(); await set({ dac: %s }); const b = inside(); await set({ dac: %s }); return [a, b, marks()];""" % (page, json.dumps(DSD), json.dumps(PCM)))
    assert pcm == back and min(pcm) > 0, pcm
    assert dsd["line"].startswith(FOLD[page]) and dsd["rows"] == len(AWAY[page]) and dsd["marks"] == dsd["said"] == [], dsd


@pytest.mark.parametrize("page, dac, settings, line", (
    ("thd", {}, {"level": -20.0, "freq": 2000.0, "weight": "A"}, "Settings a DAC run does not take"), ("tvf", {}, {"fft": 65536}, "Settings a DAC run does not take"),
    ("fr", {}, {"level": -20.0}, "Not used on a DAC project")))
def test_the_same_line_on_the_pages_released_before(dc, page, dac, settings, line):
    before = json.loads(json.dumps(dc.ctl.settings[page]))
    dc.ctl.patch_settings({page: settings})
    try:
        got = dc(LINE + "await go('%s'); return inside();" % page)
    finally:
        dc.ctl.patch_settings({page: before})
    assert got["line"].startswith(line) and got["rows"] > 2 and got["marks"] == [], got


def test_what_the_dac_check_alone_does_not_read_keeps_its_mark_on_the_dac_page(dc):
    """The Generator level and the Sequence formats are read by the runs of other pages, and the DAC page is where they are set."""
    dc.put(dac=dict(PCM, level=-3, formats="44.1k/16"))
    got = dc("""await go('dac'); return ['dac.level', 'dac.formats'].map((k) => { const r = rowOf(k), d = r.closest('details'); return [text(d.querySelector('summary')).split(':')[0], r.classList.contains('away'), own(r)]; });""")
    assert got == [["Not used by the DAC check", True, "Default −1 dBFS · Reset"], ["Not used by the DAC check", True, "Default empty · Reset"]]


# -- a card's side -------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("width, guide", ((1150, False), (1150, True), (1440, True)))
def test_no_card_changes_its_stack(dc, width, guide):
    """In PCM and DSD, for every Test choice, with a run on show (its settings the same or changed): Signal source at the left, everything
    else at the right, the closed line too."""
    got = dc(LINE + """const out = []; for (const p of %s) { await go(p); await look('A', false, %s); const F = QA.S.schema.groups[p], key = F.what ? 'what' : 'bits';
        for (const v of F[key].choices) for (const plan of p === 'lowlevel' ? F.offsetPlan.choices : [null]) for (const d of [%s, %s]) { await set({ dac: d, [p]: Object.assign({ [key]: v }, plan ? { offsetPlan: plan } : {}) }); if (d.format === 'DSD') inside();
          const c = cards(), side = $$('#panels .page-stacks .panel').map((e) => [text(e.querySelector('b')), e.closest('.cr-stack') === $$('#panels .cr-stack')[0] ? 'left' : 'right']); out.push([p, v, d.format, c, side]); } }
        QA.S.ui.guide = false; QA.saveUi(); return out;""" % (json.dumps(PAGES), json.dumps(guide), json.dumps(PCM), json.dumps(DSD)), width)
    assert len(got) == 2 * (len(ST.SCHEMA["nmod"]["what"].choices) + len(ST.SCHEMA["oob"]["what"].choices) + 2 * len(ST.SCHEMA["lowlevel"]["what"].choices) + 2)
    for page, v, form, (left, right), sides in got:
        assert [t for t, s in sides if s == "left"] == ["Signal source"], (page, v, form, sides)
        assert [t for t, _ in sides][1] == "Test" and sides[-1][0] == "Presets", (page, v, form, sides)
        if left[0]["x"] == right[0]["x"]:                                   # (one stack, where two cards of 350 px do not fit: the left one's first)
            assert (width, guide) == (1150, True) and left[-1]["b"] < right[0]["y"], (page, v, form, left, right)
        else:
            P.side_by_side({"left": left, "right": right, "over": [], "broken": [[], []]}, 280)


# -- a folded Signal source, and the keyboard -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("page", ("nmod", "jtest"))
def test_a_folded_signal_source_keeps_the_dsd_warning_and_the_way_out(dc, page):
    see = """(() => { const c = cardOf('Signal source'), f = c.querySelector('.panel-fold'), w = Array.from(c.querySelectorAll('.hint.warn')).filter((h) => h.getClientRects().length).map(text), b = Array.from(c.querySelectorAll('button')).find((x) => text(x) === 'Format and level on the DAC page');
      return [c.classList.contains('folded'), f.getAttribute('aria-expanded'), w, !!b && !!b.getClientRects().length && b.tabIndex >= 0, c.querySelectorAll('.row').length]; })()"""
    got = dc("""await go('%s'); const fold = () => cardOf('Signal source').querySelector('.panel-fold').click(), out = []; fold(); await until(() => cardOf('Signal source').classList.contains('folded')); out.push(%s); await set({ dac: %s }); out.push(%s);
      fold(); await until(() => !cardOf('Signal source').classList.contains('folded')); out.push(%s); fold(); await until(() => cardOf('Signal source').classList.contains('folded')); await set({ dac: { format: 'PCM' } }); out.push(%s); return out;""" % (page, see, json.dumps(DSD), see, see, see))
    pcm, dsd, opened, again = got
    assert pcm == again == [True, "false", [], False, 0]                    # (the fold holds, and hides everything, with PCM)
    assert dsd == [True, "false", ["⚠ " + NO_DSD], True, 2]
    assert opened[:4] == [False, "true", ["⚠ " + NO_DSD], True] and opened[4] > 2


@pytest.mark.parametrize("page", PAGES)
def test_the_closed_line_opened_by_the_keyboard(dc, page):
    """Return opens it; the cards in it are at the right and plain, and the warning and the button to the DAC page are still in view."""
    dc.put(dac=DSD, **AWAY)
    way = "$$('#panels button').find((x) => text(x) === 'Format and level on the DAC page')"
    out = dc.steps([
        "await go('%s'); await look('A', false, false); const s = $('#panels details.panel-unused > summary'); s.focus(); return document.activeElement === s && !s.parentElement.open;" % page, {"key": "Enter", "vk": 13, "text": "\r"},
        LINE + """await until(() => $('#panels details.panel-unused').open); const d = $('#panels details.panel-unused'), was = [document.activeElement === d.querySelector('summary'), $$('#panels .cr-stack').indexOf(d.closest('.cr-stack'))], b = %s;
          b.scrollIntoView({ block: 'nearest' }); const r = b.getBoundingClientRect(); return [was, inside(), !b.closest('details') && r.width > 0 && r.top >= 0 && r.bottom <= innerHeight, $$('#panels .hint').some((h) => /DSD/.test(h.textContent) && !h.closest('details') && h.getClientRects().length)];""" % way], 1150)
    assert out[0] is True and out[-1][0] == [True, 1] and out[-1][1]["marks"] == out[-1][1]["said"] == [] and out[-1][2:] == [True, True], out


# -- Reset card and the settings of other pages --------------------------------------------------------------------------------------------------
def test_reset_card_resets_what_its_card_shows_and_nothing_else(dc):
    """For every Test choice and DC offset mode, with every setting of the page away from its default."""
    keys = tuple(BASE["lowlevel"])
    got = dc("""const away = { offset: 0.25, toneAt: 'Near 1 kHz, clear of mains and USB lines' }, F = QA.S.schema.groups.lowlevel, out = []; await go('lowlevel');
      for (const what of F.what.choices) for (const offsetPlan of F.offsetPlan.choices) for (const i of [0, 1]) { await set({ lowlevel: Object.assign({ what, offsetPlan }, away) }); const b = $$('#panels .panel-defaults')[i]; if (!b) continue;
        const was = plain(QA.S.server.settings.lowlevel), card = b.closest('.panel'), shown = Array.from(card.querySelectorAll('[data-set^="lowlevel."]')).map((e) => e.dataset.set.slice(9)), other = plain(QA.S.server.settings.dac);
        const want = shown.some((k) => was[k] !== F[k].default); if (want) { b.click(); await until(() => shown.every((k) => QA.S.server.settings.lowlevel[k] === F[k].default)); await QA.settled(); draw(); }
        out.push([text(card.querySelector('b')), Array.from(new Set(shown)).sort(), b.dataset.keys.split(',').map((k) => k.slice(9)).sort(), was, plain(QA.S.server.settings.lowlevel), JSON.stringify(other) === JSON.stringify(QA.S.server.settings.dac), b.disabled === !want]); } return out;""")
    assert len(got) == 2 * (6 + 3)                                          # (three of the tests have a card of their own settings)
    for title, shown, named, was, now, dac_same, state in got:
        assert shown == named and dac_same and state, (title, was)
        assert {k: now[k] for k in keys} == {k: BASE["lowlevel"][k] if k in shown else was[k] for k in keys}, (title, was, now)


@pytest.mark.parametrize("form", ("PCM", "DSD"))
def test_the_dac_page_s_settings_are_not_marked_on_these_pages(dc, form):
    dc.put(dac=dict(PCM if form == "PCM" else DSD, player="I play them", conversion=[c for c in ST.SCHEMA["dac"]["conversion"].choices if c != ST.SCHEMA["dac"]["conversion"].default][0]))
    got = dc("""const out = {}; for (const p of %s) { await go(p); const c = cardOf('Signal source'); out[p] = [c.querySelectorAll('[data-set^="dac."]').length, c.querySelectorAll('.away, .own-line, .panel-defaults, [data-act="setting-reset"]').length]; } return out;""" % json.dumps(PAGES))
    assert all(n > 2 and marks == 0 for n, marks in got.values()), got


# -- the width of a number's field ------------------------------------------------------------------------------------------------------------
def test_the_field_of_dc_offset_alone_is_wider_than_150_px_beside_its_label(dc):
    """docs/ui-rules.md, rule 2: in a card under 430 px a number's field is 150 px beside its label. The unit of DC offset has three words."""
    dc.put(**ALL)
    got = dc("""const out = {}; for (const [p, k] of [['lowlevel', 'lowlevel.offset'], ['dac', 'dac.seed']]) { await go(p); await look('A', false, false); const r = rowOf(k), f = r.querySelector('.field'), u = f.querySelector('span'); out[k] = [r.closest('.panel').getBoundingClientRect().width, f.getBoundingClientRect().left > r.querySelector('.row-label').getBoundingClientRect().right - 1, Math.round(f.getBoundingClientRect().width), u ? u.getClientRects().length : 1]; } return out;""", 1150)
    for k, most in (("lowlevel.offset", 200), ("dac.seed", 150)):
        card, beside, w, lines = got[k]
        assert 350 <= card < 430 and beside and w == most and lines == 1, got
    css = (Path(__file__).resolve().parents[1] / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    assert re.findall(r'\.field\.numeric:has\(> \[data-set="([^"]+)"\]\) \{ max-width', css) == ["lowlevel.offset"]
    rule = (Path(__file__).resolve().parents[1] / "docs" / "ui-rules.md").read_text(encoding="utf-8").split("## 2. Rows")[1].split("\n## ")[0]
    assert "DC offset" in rule and "of full scale" in rule
