"""Noise modulation, Out-of-band tests, Low-level signals and J-test & jitter (docs/ui-rules.md, rules 1 to 4 and 6), in a rendering
browser (tests/browser.py):

- their cards, in the settings column, in the strip and under the results, where they stand in two stacks; nothing is cut off, no
  choice's words touch the edge of its button, in light and in dark, with the Guide open and closed, in PCM and in DSD;
- every setting away from its default is marked, its line names the default, and Reset and Reset card store it: each Reset that is offered
  is one that the settings check (app/settings.py) accepts, and a figure being typed does not come back after one;
- a setting changed since the run on show is amber, with the line of its default under the run's;
- a page without a DSD form says so in a warning that is never folded away;
- each explanation is one line in the settings column, no two of a page are the same, and the (i) goes on from it;
- the line on an offset too near full scale is there exactly when a run lowers the offset (app/dacsource.py)."""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_phase3_e as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import dacsource as DS  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
PAGES = ("nmod", "oob", "lowlevel", "jtest")
BASE = {g: {k: f.default for k, f in ST.SCHEMA[g].items() if f.kind != "view"} for g in PAGES + ("dac",)}
PCM = dict(BASE["dac"], source="Test files")
DSD = dict(PCM, format="DSD", player="I play them")
ALL = {"lowlevel": {"what": "All", "offsetPlan": "One offset"}}            # (every row of the page)
CARDS = {"nmod": (["Signal source"], ["Test", "Presets"]), "oob": (["Signal source"], ["Test", "Presets"]), "jtest": (["Signal source"], ["Test", "Presets"]),
         "lowlevel": (["Signal source", "Test"], ["Offsets and the tone", "Presets"])}
FOLD = {"nmod": "Not used with DSD: Test", "jtest": "Not used with DSD: Test", "oob": "Settings a DSD run does not take: Test", "lowlevel": "Settings a DSD run does not take: Test, Offsets and the tone"}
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
    drive.put, drive.ctl, drive.runs = put, ctl, runs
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
            # (the fold stands where the first card in it does)
            want = (["Signal source", FOLD[page]], ["Presets"]) if page == "lowlevel" else (["Signal source"], [FOLD[page], "Presets"])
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
    """In every combination of the page's choices: a line per setting away from its default that has a row, with a Reset where and only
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
            assert away is (s[k] != BASE[page][k]) and (line is not None) is away, (s, k, rows)
            if away:
                try:
                    ST.validate_patch(now, {page: {k: BASE[page][k]}})
                    taken = True
                except ST.SettingsError:
                    taken = False
                assert reset is taken and (f"{page}.{k}" in keys) is taken, (s, k, rows, keys)
                offered += 1
    assert offered >= len(want) / 2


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
    dc_words = "A DC-coupled DAC passes the offset to its output. Check that whatever is connected there takes DC."
    assert {k for k, (_, paras, _) in got.items() if dc_words in paras[1:2]} == {"lowlevel.offset", "lowlevel.offsetPlan"}, got
    # (each about its own setting)
    assert len({pop for _, _, pop in got.values()}) == len(got)


@pytest.mark.parametrize("what, plan, names", (
    ("Low-level tone", "One offset", "Test and Low-level tone frequency"), ("Staircase", "One offset", "Test"), ("Tone on an offset", BASE["lowlevel"]["offsetPlan"], "Test and DC offset mode"),
    ("Tone on an offset", "One offset", "Test, DC offset mode and DC offset"), ("All", "One offset", "Test, DC offset mode, DC offset and Low-level tone frequency"),
    ("All", BASE["lowlevel"]["offsetPlan"], "Test, DC offset mode and Low-level tone frequency")))
def test_the_line_under_format_names_the_settings_the_page_shows(dc, what, plan, names):
    dc.put(lowlevel={"what": what, "offsetPlan": plan})
    line, rows = dc("""await go('lowlevel'); return [$$('#panels .hint.fact').map(text).find((t) => /^Takes /.test(t)), $$('#panels .row').filter((r) => r.querySelector('[data-set^="lowlevel."]')).map((r) => text(r.querySelector('.row-label > span')))];""")
    assert line == f"Takes {names} from this page and the rest from the DAC page"
    assert names.replace(" and ", ", ").split(", ") == rows


# -- an offset too near full scale ----------------------------------------------------------------------------------------------------------
LOWERED = "Too near full scale for the tone: the run lowers it to the largest offset that fits"


def test_the_line_on_an_offset_that_the_run_lowers_is_there_exactly_when_it_does(dc):
    cases = []
    for dac, x in itertools.product(({}, {"dither": "Off"}, {"bits": 16}, {"bits": 16, "dither": "Off"}, {"inputBits": 12}, {"inputBits": 12, "dither": "Off"}, {"bits": 16, "inputBits": 20}),
                                    (1.0, -1.0, 0.9992, 0.999, 0.99894, -0.99894, 0.9989, 0.998, -0.998, 0.997, 0.5, 0.0, -0.5)):
        cases.append((dict(PCM, **dac), x))
    said = dc("""await go('lowlevel'); const keep = QA.settings, out = []; for (const [d, x] of %s) { const S = plain(QA.S.server.settings); Object.assign(S.dac, d); Object.assign(S.lowlevel, { what: 'All', offsetPlan: 'One offset', offset: x }); QA.settings = () => S; const e = document.createElement('div');
        try { e.innerHTML = QA.panels('lowlevel'); } finally { QA.settings = keep; } out.push(clean(e.querySelector('[data-set="lowlevel.offset"]').closest('.row').textContent).indexOf(%s) >= 0); } return out;""" % (json.dumps(cases), json.dumps(LOWERED)))
    met = set()
    for (dac, x), shown in zip(cases, said):
        P_ = DS._Pcm(rate=48000, bits=dac["bits"], dither="tpdf" if dac["dither"] == "Triangular" else "off", seed=1, acquisition_s=1.0, l1=0.0, edge=20000.0, word=DS._word(dac, None))
        (asked, played), = DS._offset_lsbs(P_, {"offsetPlan": "One offset", "offset": x})
        assert shown is (asked != played), (dac["bits"], dac["dither"], dac["inputBits"], x, asked, played)
        met.add(shown)
    assert met == {True, False}
