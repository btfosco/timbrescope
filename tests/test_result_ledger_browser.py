"""The ledger, the second form of a measurement page's results (docs/ui-rules.md, rule 1), in a rendering browser (tests/browser.py):

- the left figures of all rows start on one line, the right figures on another, the standings and Detail on lines of their own, whatever the rows
  hold and whatever a live figure becomes;
- no text leaves its column or its row, and the page does not scroll sideways, at every width and with the settings in each of their places;
- in a narrow page the name, the standing and Detail are on one line, over the figures;
- every piece of a result (name, figures, standings, grade, notes, Detail) is the very piece that its card shows;
- Result layout is the first line of what the button Cards opens, and the choice is the app's, kept for the next start."""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_present_analog as AN  # noqa: E402
import test_result_cards_browser as C  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser, serve_run  # noqa: E402
from test_present_checkpage import rec  # noqa: E402
from test_present_sweeps_browser import ready, serve_sweep  # noqa: E402

pytestmark = need_browser
FIX = Path(__file__).resolve().parent / "fixtures" / "present"
# (seen() reads the cards' stacks, which a ledger has not)
JS = C.JS.replace("draw(); return seen(); };", "draw(); return $('#tiles .cards.ledger') ? null : seen(); };") + """
const layout = async (v) => { if (QA.S.server.prefs.resultLayout !== v) await QA.patch('/api/v1/prefs', { resultLayout: v }); await until(() => QA.S.server.prefs.resultLayout === v); draw(); };
const R = (e) => e.getBoundingClientRect();
// the ledger as drawn
const rows = () => { const box = $('#tiles .cards-box'), g = $('#tiles .cards.ledger'), key = $('#tiles .pc-key'), shown = (e) => !!e && e.getClientRects().length > 0; if (!g) return null;
  const cards = $$('#tiles .cards.ledger > .pc').map((c) => { const b = R(c), F = Array.from(c.querySelectorAll('.pc-figs > *')), st = c.querySelector('.pc-state'), ac = c.querySelector('.pc-acts'), nm = c.querySelector('.tile-head'), say = c.querySelector('.pc-says');
    const parts = Array.from(c.querySelectorAll('.tfig, .tval, .tval > .nw, .tqual, .tunit, .tsub, .stand, .fv, .pc-detail, .pc-toggle, .pc-why, .pc-rule, .pc-name, .pc-name-end, .pc-stim, .info'));
    // (the numbers' distance from their column's start; where what is said of them starts, from there too, and how far under them)
    const off = F.filter((f) => f.querySelector('.tval')).map((f) => [R(f.querySelector('.tval')).left - R(f).left, !!f.querySelector('.ch')]), one = say && document.createRange(); if (one) one.selectNodeContents(say);
    return { off, sayat: say ? [one.getBoundingClientRect().left - R(F[0]).left, R(say).top - Math.max(...F.map((f) => R(f).bottom))] : null, across: !!c.querySelector('.pc-figs.across'), fig: c.dataset.fig, chs: Array.from(c.querySelectorAll('.pc-figs .ch')).map((e) => e.className.replace('ch ', '')), figs: F.map((f) => [R(f).left, R(f).right]), state: st && R(st).left, acts: ac && R(ac).right, name: R(nm).left,
      top: b.top, bottom: b.bottom, h: b.height, over: F.length ? Math.min(...F.map((f) => R(f).top)) - Math.max(R(nm).bottom, st ? R(st).bottom : 0, ac ? R(ac).bottom : 0) : null, side: F.length ? R(F[0]).left - R(nm).right : null,
      says: say ? [text(say), R(say).top >= Math.max(...F.map((f) => R(f).bottom)) - 0.6] : null, red: getComputedStyle(c).boxShadow, border: getComputedStyle(c).borderTopColor, classes: c.className,
      cut: parts.filter(shown).filter((e) => { const r = R(e), k = R(e.closest('.pc-figs > *, .pc-state, .pc-acts, .pc-says, .tile-head')); return r.right > k.right + 1 || r.left < k.left - 1 || r.right > b.right || r.bottom > b.bottom + 0.5 || r.top < b.top - 0.5; }).map(text),
      apart: (() => { const a = c.querySelector('.pc-name'), z = c.querySelector('.pc-name-end'), t = a && Array.from(a.childNodes).filter((n) => !(n.matches && n.matches('.sr'))).map((n) => n.textContent).join(''); return !!z && /\\d$/.test(t) && /^(dB|[kM]?Hz|%|[mµ]?[VWs]\\b|[kM]?Ω)/.test(text(z)); })(),
      meet: [nm, ...F, st, ac, say].filter(shown).map(R).some((p, i, all) => all.some((q, j) => j > i && p.left < q.right - 0.6 && q.left < p.right - 0.6 && p.top < q.bottom - 0.6 && q.top < p.bottom - 0.6)) }; });
  return { width: R(box).width, cards, head: shown(key) ? Array.from(key.querySelectorAll('span:not(.pc-figs)')).map((e) => [text(e), R(e).left, R(e).bottom]) : null, sideways: document.documentElement.scrollWidth - innerWidth, inside: $$('#tiles .cards-box *').some((e) => e.scrollWidth > e.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(e).overflowX)),
    placed: $$('#tiles .cards.ledger > *').filter((e) => e.style.gridRow || e.style.marginTop).length, broken: [QA.errors.filter((e) => !(window.before || []).includes(e)), QA.unreadable().filter((t) => { const q = /“(.*)”/.exec(t); return !/\\(detail\\)/.test(t) && (!q || clean(box.textContent).includes(clean(q[1]))); })] }; };      // (what a page also has in stacked columns, or under its results, is not these tests')
const at = async (arr, guide, edit, p) => { await arranged(arr, guide, edit, p); return rows(); };
// every piece of each result as it is drawn, by the result: what the two layouts must share to the letter
const pieces = () => Object.fromEntries($$('#tiles .cards > .pc').map((c) => { const one = (s) => Array.from(c.querySelectorAll(s)).map((e) => { const k = e.cloneNode(true); [k, ...k.querySelectorAll('*')].forEach((x) => { x.removeAttribute('style'); x.removeAttribute('tabindex'); if (x.matches('[data-tip]')) x.setAttribute('tabindex', '0'); }); return k.outerHTML; });
  return [c.dataset.fig, { label: c.getAttribute('aria-label'), tile: c.dataset.tile, name: one('.pc-namebox'), stim: one('.pc-stim'), figures: one('.trow'), grade: one('.fv'), standings: one('.pc-stands'), notes: one('.pc-rule'), why: one('.pc-why'), toggle: one('.pc-toggle'), detail: one('.pc-detail'), off: c.classList.contains('off'),
    letters: c.textContent.replace(/\\s/g, '').split('').sort().join('') }]; }));
"""
NARROW = 760


@pytest.fixture(scope="module", params=("an", "dc"))
def page(request, tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("ledger-" + request.param), request.param)
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def look(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=900)[0]
        look.runs, look.kind, look.ctl, look.empty, look.path = runs, request.param, ctl, empty, path
        yield look
    ctl.shutdown()
    srv.stop()


def one(xs):
    return max(xs) - min(xs) < 0.6 if xs else True


def ruled(got):
    """The ledger `got`, held to the rule; whether it is the narrow form."""
    cards, narrow = got["cards"], got["width"] < NARROW
    assert got["broken"] == [[], []] and got["sideways"] <= 0 and not got["inside"] and not got["placed"], {k: v for k, v in got.items() if k != "cards"}
    first, second = [c["figs"][0][0] for c in cards if c["figs"] and c["chs"] != ["r"]], [c["figs"][1][0] for c in cards if len(c["figs"]) > 1 and not c["across"]]
    second += [c["figs"][0][0] for c in cards if c["chs"] == ["r"]]                 # (the right channel's figure alone)
    assert one(first) and one(second) and one([c["state"] for c in cards]) and one([c["acts"] for c in cards]) and one([c["name"] for c in cards]), [(c["fig"], c["figs"], c["state"], c["acts"]) for c in cards]
    if first and second:
        assert min(second) - max(first) > 60
    for a, b in zip(cards, cards[1:]):
        assert 3 <= b["top"] - a["bottom"] <= 5, (a["fig"], b["fig"], a["bottom"], b["top"])
    # (every number after a mark starts at one distance from its column, whatever the mark, and what is said of the figures starts there too)
    assert one([x for c in cards for x, mark in c["off"] if mark]), [(c["fig"], c["off"]) for c in cards]
    for c in cards:
        assert c["cut"] == [] and not c["meet"], (c["fig"], c["cut"], c["meet"])
        assert c["sayat"] is None or (abs(c["sayat"][0] - c["off"][0][0]) < 1.1 and 0 <= c["sayat"][1] < 3), ("said directly under the figures", c["fig"], c["sayat"], c["off"])
        assert not c["apart"], ("the last unit of a name apart from its figure", c["fig"])
        assert c["says"] is None or c["says"][1], c["fig"]
        assert (c["over"] is None or c["over"] >= -0.6) if narrow else (c["side"] is None or c["side"] > 4), (c["fig"], narrow, c["over"], c["side"])
        if len(c["figs"]) == 1 and c["chs"] != ["r"] and second:
            assert c["figs"][0][1] > max(second) + 60, ("one figure across both columns", c["fig"], c["figs"])
    if cards:
        assert (got["head"] is None) == narrow
        if not narrow:
            words = [w for w, *_ in got["head"]]
            assert words[1:-1] in (["Left / Both", "Right"], ["L→R", "R→L"], ["L over R", "R, the reference"], ["The part"]) and (words[0], words[-1]) == ("Result", "Status"), words
            assert all(y <= cards[0]["top"] + 0.6 for *_, y in got["head"]) and (not first or abs(got["head"][1][1] - first[0]) < 0.6) and abs(got["head"][-1][1] - cards[0]["state"]) < 0.6
            assert len(words) == 3 or not second or abs(got["head"][2][1] - second[0]) < 0.6
    return narrow


def each(got, *at):
    forms = set()
    for x in got:
        try:
            if x[-1] is not None:
                forms.add(ruled(x[-1]))
        except AssertionError as e:
            raise AssertionError((x[:-1], *at, str(e)[:1500])) from e
    return forms


@pytest.mark.parametrize("width", (1440, 1280, 1150, 1040))
def test_the_columns_of_the_ledger_are_the_same_in_every_row_on_every_page(page, width):
    """The settings at the right, at the left, above and under the results, the Guide closed and open, and with Cards open."""
    got = page("""await layout('ledger'); const out = []; for (const p of %s) { await show(p); for (const arr of ['A', 'B', 'C', 'D']) for (const [guide, edit] of [[false, false], [false, true], [true, false], [true, true]]) out.push([p, arr, guide, edit, await at(arr, guide, edit, p)]); }
        return out;""" % json.dumps(sorted(page.runs)), width)
    assert len({p for p, *_, x in got if x and x["cards"]}) >= len(page.runs) - 2
    forms = each(got, width)
    # (the results' area: 769 to 1133 px at 1440, 677 to 1017 at 1280, 503 or 843 at 1150, 393 or 733 at 1040)
    assert forms == {1440: {False}, 1040: {True}}.get(width, {True, False}), forms


@pytest.mark.parametrize("theme", ("light", "dark"))
def test_the_ledger_in_a_very_narrow_page_and_in_both_themes(page, theme):
    """The results' box made narrower by hand, to 370 px (the smallest window with the Guide open leaves 377): the narrow form, with nothing cut; and the
    wide form from its least width on, and a pixel either side of it."""
    got = page("""await layout('ledger'); QA.S.ui.theme = '%s'; const out = []; for (const p of %s) { await show(p); if (!$('#tiles .cards.ledger')) continue; for (const w of [370, 420, 520, 640, 759, 760, 761]) { $('#tiles .cards-box').style.width = w + 'px'; await new Promise((r) => setTimeout(r, 40)); out.push([p, w, rows()]); } $('#tiles .cards-box').style.width = ''; } return out;"""
               % (theme, json.dumps(sorted(page.runs))), 1440)
    assert each(got, theme) == {True, False}


@pytest.mark.parametrize("edit", (False, True))
def test_both_layouts_show_the_same_pieces_of_every_result(page, edit):
    got = page("""const out = []; for (const p of %s) { const x = {}; for (const v of ['columns', 'ledger']) { await layout(v); await show(p); await arranged('A', false, %s, p); x[v] = [pieces(), $$('#tiles .cards > .pc').map((c) => c.dataset.fig), $$('#tiles .cards .pc-detail').map((e) => e.dataset.fig), text($('#tiles .pc-missing')), $('#tiles .cards').className]; } out.push([p, x]); } return out;"""
               % (json.dumps(sorted(page.runs)), json.dumps(edit)))
    n = 0
    for p, x in got:
        (a, order, tab, miss, _), (b, order2, tab2, miss2, cls) = x["columns"], x["ledger"]
        assert order == order2 and tab == tab2 and miss == miss2, p
        assert not order or "ledger" in cls.split(), (p, cls)
        for f in order:
            assert a[f] == b[f], (p, f, {k: (a[f][k], b[f][k]) for k in a[f] if a[f][k] != b[f][k]})
            n += 1
    assert n > 40


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_the_stimulus_is_in_one_colour_and_size(page):
    got = page("""const out = []; for (const v of ['columns', 'ledger']) { await layout(v); await show('thd'); out.push($$('#tiles .pc-stim').map((e) => new Set([e, ...e.querySelectorAll('*')].map((x) => getComputedStyle(x).color + getComputedStyle(x).fontSize + getComputedStyle(x).fontWeight)).size)); } return out;""")
    assert all(len(x) >= 6 and set(x) == {1} for x in got), got


FAILED = json.loads((FIX / "analogue_thd_failed.json").read_text(encoding="utf-8"))


def drawn(tmp, serve, record, js, width=1440, at=None):
    ctl, srv = serve(tmp / "app", record)
    try:
        with Browser(tmp / "browser") as b:
            return b.run(srv.url + "/", width, 900, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=300)[0]
    finally:
        ctl.shutdown()
        srv.stop()


def test_a_failed_limit_has_a_red_edge_the_mark_and_its_sentence(tmp_path):
    got = drawn(tmp_path, serve_run, FAILED, """await QA.patch('/api/v1/settings', { limits: { on: true } }); await layout('columns'); await show('thd'); const a = pieces(); await layout('ledger'); const w = await at('A', false, false, 'thd'), n = await at('A', true, false, 'thd');
        const c = $('#tiles .pc.fail'), danger = document.createElement('i'); danger.style.color = 'var(--danger)'; $('#tiles').append(danger); const red = getComputedStyle(danger).color; danger.remove();
        return { a, b: pieces(), w, n, red, fail: $$('#tiles .pc.fail').map((e) => e.dataset.fig), mark: text(c && c.querySelector('.pc-state .fv')), rule: text(c && c.querySelector('.pc-says .pc-rule')), rulered: c && getComputedStyle(c.querySelector('.pc-says .pc-rule')).color };""")
    assert got["a"] == got["b"]
    ruled(got["w"])
    ruled(got["n"])
    assert len(got["fail"]) == 1 and "FAIL" in got["mark"] and got["rule"].startswith("Limit check: ")
    row = next(c for c in got["w"]["cards"] if c["fig"] == got["fail"][0])
    assert got["red"] in row["red"] and "inset" in row["red"] and got["red"] == got["rulered"], row
    assert {c["border"] for c in got["w"]["cards"]} == {row["border"]} and row["border"] != got["red"]                # (the row's ordinary border)
    assert all("inset" not in c["red"] for c in got["w"]["cards"] if c is not row)


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_a_clipped_run_says_so_in_the_status_column(page):
    got = page("""await layout('ledger'); await show('thd'); return [rows(), $$('#tiles .pc.bad').map((c) => [c.dataset.fig, text(c.querySelector('.pc-state')), getComputedStyle(c).borderTopColor])];""")
    ruled(got[0])
    assert len(got[1]) >= 4 and all("clipped" in w for _, w, _ in got[1]), got[1]


@pytest.mark.parametrize("name", ("dx_drop", "dx_swap", "dc_clean"))
def test_the_dac_check_in_the_ledger(tmp_path, name):
    got = drawn(tmp_path, serve_sweep, rec(name), """await layout('columns'); await show('dac'); const a = pieces(); await layout('ledger'); await show('dac'); const b = pieces(), out = []; for (const arr of ['A', 'C']) for (const g of [false, true]) for (const e of [false, true]) out.push([arr, g, e, await at(arr, g, e, 'dac')]); return [a, b, out];""")
    assert got[0] == got[1] and len(got[0]) == 4
    each(got[2], name)


@pytest.mark.parametrize("name", ("analog2_an_wave_left", "analog2_an_gen_left", "analog2_an_maxout_one", "analog2_an_wave_limit", "pages_ax_imd_multitone_lr", "sweep_dx_xtalk"))
def test_runs_of_one_channel_and_of_other_shapes(tmp_path, name):
    with gzip.open(FIX / (name + ".json.gz"), "rt", encoding="utf-8") as f:
        r = json.load(f)
    m = r["meas"]
    got = drawn(tmp_path, serve_sweep, r, """await layout('columns'); await show('%s'); await at('A', true, false, '%s'); window.before = QA.errors.slice(); await show('%s'); const a = pieces(); await layout('ledger'); await show('%s'); const b = pieces(), out = []; for (const arr of ['A', 'B', 'C']) for (const g of [false, true]) out.push([arr, g, await at(arr, g, false, '%s')]); return [a, b, out];""" % ((m,) * 5), 1280)
    assert got[0] == got[1] and got[0]
    for fid, x in got[0].items():                      # (what is said under a card's figures, each thing once)
        said = [AN._plain(t) for h in x["notes"] + x["why"] for t in re.sub(r"<[^>]+>", " ", h).split("; ")]
        assert len(said) == len(set(said)), (fid, said)
    each(got[2], name)


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_a_live_figure_that_changes_its_length_moves_no_column(page):
    a, b, c = page("""await layout('ledger'); await show('noise'); const a = rows(); $$('#tiles .pc .tval').forEach((v, i) => { v.textContent = i % 2 ? '−1' : v.textContent + '8'; }); $$('#tiles .stand').forEach((s) => { s.textContent = 'limited by the test signal'; });
        await new Promise((r) => setTimeout(r, 150)); const b = rows();
        // (live: the height that a result is held at while its page is live is not carried from one layout to the other)
        QA.S.live = { measurement: 'noise', results: QA.S.results.noise.results }; await layout('columns'); QA.tilesHold($('#tiles'), 'noise'); await layout('ledger'); QA.S.live = { measurement: 'noise', results: {} }; QA.S.ui.x = 0; QA.tilesHold($('#tiles'), 'noise'); const h = $$('#tiles .pc').map((e) => [parseFloat(e.style.minHeight), e.scrollHeight]); QA.S.live = null; QA.tilesHold($('#tiles'), 'noise'); draw();
        return [a, b, h];""")
    ruled(b)                                                      # (longer by a digit, and nothing cut)
    for x, y in zip(a["cards"], b["cards"]):
        assert [round(f[0], 1) for f in x["figs"]] == [round(f[0], 1) for f in y["figs"]] and x["state"] == y["state"] and x["acts"] == y["acts"], x["fig"]
    assert c and all(h < 100 for h, _ in c), c


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_result_layout_is_the_first_line_of_what_cards_opens_and_the_keyboard_reaches_it(page):
    got = page("""await layout('columns'); await show('noise'); const none = !!$('#tiles .cards-choose'); $('#tiles [data-act="tiles-edit"]').click(); await until(() => $('#tiles .cards-choose')); QA.renderNow();
        const G = () => $('#tiles .cards-choose [role="radiogroup"]'), B = (v) => $('#tiles .cards-choose [data-v="' + v + '"]'), say = () => Array.from(G().querySelectorAll('[role="radio"]')).map((b) => [text(b), b.getAttribute('aria-checked'), b.tabIndex]);
        const wide = Array.from(G().children).map((b) => R(b).width), line = $('#tiles .cards-choose'), first = Array.from($('#tiles .cards-box').querySelectorAll('button, [tabindex="0"]')).filter((e) => e.tabIndex >= 0).slice(0, 2).map((e) => e.getAttribute('aria-label') || text(e)), over = R(line).bottom <= R($('#tiles .cards')).top + 0.6, flat = Array.from(G().children).every((b) => R(b).height < 30) && one1(Array.from(G().children).map((b) => R(b).top));
        function one1(x) { return Math.max(...x) - Math.min(...x) < 1; }
        const said = [G().getAttribute('aria-label'), text(line.querySelector('.cc-name'))], s0 = say();
        B('ledger').focus(); B('ledger').click(); await until(() => $('#tiles .cards.ledger')); QA.renderNow(); const s1 = say(), kept = document.activeElement === B('ledger'), pref = QA.S.server.prefs.resultLayout, still = QA.S.ui.tilesEdit, rev = QA.S.server.rev; B('ledger').click(); await new Promise((r) => setTimeout(r, 200)); const same = QA.S.server.rev === rev;
        const id = $$('#tiles .pc')[1].dataset.fig, sel = '#tiles .pc[data-fig="' + CSS.escape(id) + '"]'; $(sel + ' .pc-toggle').click(); await until(() => $(sel).classList.contains('off')); $('#tiles [data-act="tiles-edit"]').click(); await until(() => !$('#tiles .cards-choose')); QA.renderNow(); const gone = !$(sel), bar = text($('#tiles .cards-bar')); const R1 = rows();
        await layout('columns'); await show('noise'); const gone2 = !$(sel); QA.S.ui.cardsOff = {}; QA.saveUi(); draw();
        const i = $('#tiles [data-act="tiles-edit"]'); i.click(); await until(() => $('#tiles .cards-choose .info')); $('#tiles .cards-choose .info').click(); await until(() => text($('#infoPopBody'))); const pop = text($('#infoPop')); QA.closePop && QA.closePop(true); QA.S.ui.tilesEdit = null; draw();
        return { none, wide, first, over, flat, said, s0, s1, kept, pref, still, same, gone, gone2, bar, R1, pop };""")
    assert not got["none"] and got["over"] and got["flat"] and got["said"] == ["Result layout", "Result layout"]
    assert got["first"] == ["About result layout", "Stacked columns"] and one(got["wide"])
    assert got["s0"] == [["Stacked columns", "true", 0], ["Ledger", "false", -1]]
    assert got["s1"] == [["Stacked columns", "false", -1], ["Ledger", "true", 0]]
    assert got["kept"] and got["pref"] == "ledger" and got["still"] == "noise" and got["same"]
    assert got["gone"] and got["gone2"] and "1 hidden" in got["bar"]
    ruled(got["R1"])
    assert "How the results on a measurement page are laid out." in got["pop"]               # (the setting's line on the list of terms, as every (i) shows it)
    assert "Result layout" in got["pop"] and "Stacked columns suits" in got["pop"] and "Ledger suits" in got["pop"]


@pytest.mark.parametrize("page", ("dc",), indirect=True)
def test_the_cards_of_a_page_with_no_run_yet_follow_the_layout(page):
    """A DAC project's page before its first run shows the run's cards, empty. (An analogue page has no such cards.)"""
    page.ctl.open_project(page.empty)
    try:
        got = page("""const out = {}; for (const v of ['columns', 'ledger']) { await layout(v); await go('thd'); await until(() => $('#tiles .pc.planned')); draw(); out[v] = [$$('#tiles .pc').map((c) => [c.getAttribute('aria-label'), text(c)]), rows()]; } return out;""")
    finally:
        page.ctl.open_project(page.path)
    assert got["columns"][0] == got["ledger"][0] and len(got["ledger"][0]) >= 3 and got["columns"][1] is None
    x = got["ledger"][1]
    assert [w for w, *_ in x["head"]] == ["Result", "Left / Both", "Right", "Status"] and all(c["cut"] == [] and not c["meet"] for c in x["cards"]) and one([c["state"] for c in x["cards"]])


def test_the_window_opens_in_the_layout_chosen_before_the_app_was_restarted(tmp_path):
    from app.store import Store
    st = Store(tmp_path / "app" / "d", config_dir=tmp_path / "app" / "c")
    st.set_prefs({"resultLayout": "ledger"})
    assert drawn(tmp_path, serve_run, FAILED, "await show('thd'); return !!$('#tiles .cards.ledger > .pc');")


# -- a page's figures of other channels, orders and lengths, put into the presentation the page is drawn from ----------------------------------
PUT = """const P0 = () => QA.present.of('noise'); let was = null;
// the first cards of the page given these figures ([per, more of the figure]), drawn in the ledger; the page put back at the end
const put = (list, cols) => { was = was || JSON.stringify(P0()); const p = P0(), figs = p.figures.filter((f) => f.card).sort((a, b) => a.order - b.order); figs.forEach((f, i) => { if (i >= list.length) f.card = false; else { f.per = list[i][0]; f.note = ''; f.said = { standing: 'measured' }; Object.assign(f, list[i][1] || {}); } }); if (cols) p.columns = cols; draw(); };
const back = () => { const p = P0(), w = JSON.parse(was); Object.keys(p).forEach((k) => delete p[k]); Object.assign(p, w); draw(); };
const dac = (t) => ({ text: t, kind: 'dac' }), an = (t, u) => ({ text: t, unit: u });
const said = () => $$('#tiles .pc').map((c) => Array.from(c.querySelectorAll('.trow')).map((t) => { const k = t.cloneNode(true); k.querySelectorAll('[aria-hidden]').forEach((e) => e.remove()); return clean(k.textContent); }));
const lefts = () => $$('#tiles .pc').map((c) => Array.from(c.querySelectorAll('.trow')).map((t) => [text(t.querySelector('.tval')), Math.round(R(t).left)]));
"""


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_each_figure_is_under_the_heading_of_its_channel_and_says_what_it_is_of(page):
    got = page(PUT + """await layout('ledger'); await show('noise');
        put([[{ L: an('1', 'dBV'), R: an('2', 'dBV') }], [{ R: an('2', 'dBV'), L: an('1', 'dBV') }, { said: { per: { R: 'below the noise', L: 'measured' } } }], [{ R: an('2', 'dBV') }, { note: 'said of the right' }], [{ LR: an('3', 'dBV') }, { note: 'said of both' }],
             [{ 'R→L': an('5', 'dB'), 'L→R': an('4', 'dB') }], [{ 'R−L': an('6', 'dB') }]]);
        const a = { rows: rows(), at: lefts(), said: said(), stands: $$('#tiles .pc')[1].querySelector('.pc-state').textContent };
        await layout('columns'); const c = lefts().map((x) => x.map((y) => y[0])); await layout('ledger'); back();
        put([[{ 'R→L': an('5', 'dB'), 'L→R': an('4', 'dB') }], [{ 'L→R': an('4', 'dB'), 'R→L': an('5', 'dB') }]]); const d = { rows: rows(), at: lefts() }; back();
        put([[{ R: an('2', 'dB'), L: an('1', 'dB') }], [{ L: an('1', 'dB') }]], [['L', 'L over R'], ['R', 'R, the reference']]); const e = { rows: rows(), at: lefts(), said: said() }; back();
        put([[{ 'L over R': an('1', 'dB') }], [{ L: an('2', 'dB') }], [{ LR: an('3', 'Hz') }]], [['L', 'L over R'], ['R', 'R, the reference']]);
        const g = { rows: rows(), nums: $$('#tiles .tval').map((v) => Math.round(R(v).left)), marks: $$('#tiles .trow .ch').map((m) => [text(m), Math.round(R(m).height), R(m).right <= R(m.parentElement.querySelector('.tval')).left]) }; back();
        return { a, c, d, e, g };""")
    a, d, e, g = got["a"], got["d"], got["e"], got["g"]
    for x in (a, d, e, g):
        assert ruled(x["rows"]) is False
    left, right = a["at"][0][0][1], a["at"][0][1][1]
    assert right - left > 150
    assert a["at"][:4] == [[["1", left], ["2", right]], [["1", left], ["2", right]], [["2", right]], [["3", left]]]
    ways = a["at"][4]
    assert [t for t, _ in ways] == ["4", "5"] and ways[0][1] == left and left + 50 < ways[1][1] < right - 20, ways            # (side by side from the left, under no heading)
    assert a["at"][5] == [["6", left]]
    assert a["stands"].index("measured") < a["stands"].index("below noise floor")                             # (the standings in the same order)
    assert got["c"] == [["1", "2"], ["1", "2"], ["2"], ["3"], ["4", "5"], ["6"]]                              # (the cards, in the same order)
    assert a["said"] == [["Left1dBV", "Right2dBV"], ["Left1dBV", "Right2dBV"], ["Right2dBV"], ["Both3dBV"],
                         ["Left driven, heard on the right4dB", "Right driven, heard on the left5dB"], ["Right minus left6dB"]]
    assert [w for w, *_ in d["rows"]["head"]] == ["Result", "L→R", "R→L", "Status"]
    assert d["at"][0] == d["at"][1] == [["4", round(d["rows"]["head"][1][1])], ["5", round(d["rows"]["head"][2][1])]], d["at"]
    assert [w for w, *_ in e["rows"]["head"]] == ["Result", "L over R", "R, the reference", "Status"]
    assert [x[0] for x in e["at"][0]] == ["1", "2"] and e["said"][0] == ["Left over right1dB", "Right, the reference2dB"]
    assert len(set(g["nums"])) == 1 and len({h for _, h, _ in g["marks"]}) == 1 and all(clear for *_, clear in g["marks"]), g            # (the long mark on one line too)


LONGEST = """const two = (x) => ({ L: x, R: Object.assign({}, x) }), long = [[two(dac('< −116.7 dB(V/FS)'))], [two(an('< 100.3', 'nV/√Hz'))], [two(dac('−111 dBV CCIR-RMS'))], [{ L: an('−113.043', 'dBV'), R: dac('−41.2 dB SA-CD') }], [{ LR: dac('> +2.03 dB FS peak') }], [{ LR: dac('< −110 dBV CCIR-RMS') }]].map((x) => [x[0], { said: { per: { L: 'limited by the analyzer', R: 'below the noise' } } }]);
"""


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_the_longest_figures_and_units_are_whole_at_the_least_width_of_the_wide_form_and_in_the_narrowest_card(page):
    """Each with its bound's sign, its unit and its channel's mark, in both columns: at 760 px, a pixel either side, at 370, and in a stacked card of 220 px."""
    got = page(PUT + LONGEST + """await layout('ledger'); await show('noise'); put(long); const out = {}, size = async (w) => { $('#tiles .cards-box').style.width = w ? w + 'px' : ''; await new Promise((r) => setTimeout(r, 60)); };
        for (const w of [370, 759, 760, 761, 1100]) { await size(w); out[w] = rows(); }
        await size(760); out.lines = $$('#tiles .pc').map((c) => Array.from(c.querySelectorAll('.tval')).map((v) => { const g = document.createRange(); g.selectNodeContents(v); return new Set(Array.from(g.getClientRects()).filter((r) => r.width > 1).map((r) => Math.round(r.top / 8))).size; }));
        await layout('columns'); out.cards = {}; for (const w of [220, 370]) { await size(w); draw(); await size(w); out.cards[w] = $$('#tiles .pc').map((c) => { const b = R(c); return [R(c).width, Array.from(c.querySelectorAll('.tval, .tval > .nw, .tunit, .tqual, .tsub')).filter((e) => R(e).right > b.right - 8 || R(e).left < b.left).map(text)]; }); }
        await size(0); back(); return out;""", 1728)
    assert [ruled(got[str(w)]) for w in (370, 759, 760, 761, 1100)] == [True, True, False, False, False]
    assert all(len(got[str(w)]["cards"]) == 6 for w in (370, 760))
    assert [max(x) for x in got["lines"]] == [1, 1, 2, 1, 1, 1], got["lines"]                            # (the weighting alone goes under its figure)
    assert all(w <= 220.5 and not cut for w, cut in got["cards"]["220"]) and all(not cut for _, cut in got["cards"]["370"]), got["cards"]


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_a_figure_in_words_is_kept_with_its_whole_unit(page):
    figs = ["−41.2 dB SA-CD", "−116.7 dB(V/FS)", "100.3 nV/√Hz", "+2.03 dB FS peak", "−111 dBV", "1 kHz"]
    got = page("return %s.map((t) => QA.keepUnits('at ' + t + ', here', true));" % json.dumps(figs, ensure_ascii=False))
    assert got == [f'at <span class="nw">{t}</span>, here' for t in figs]


def test_the_words_of_the_status_column_have_room(page):
    """"< below noise floor" on one line in the ledger at every width, "limited by the analyzer" on two at most, and the button Hidden with room."""
    got = page("""await layout('ledger'); await show('noise'); const out = []; for (const arr of ['A', 'C']) { await arranged(arr, false, true, 'noise'); $$('#tiles .pc-toggle')[0].click(); await until(() => $('#tiles .pc.off')); QA.renderNow(); const st = $$('#tiles .pc .pc-state');
        st[0].innerHTML = '<span class="stand s-noise"><i aria-hidden="true">&lt;</i>below noise floor</span>'; st[1].innerHTML = '<span class="stand s-warn"><i aria-hidden="true">◐</i>limited by the analyzer</span>'; const t = $('#tiles .pc.off .pc-toggle');
        out.push([R(st[0].firstChild).height, R(st[1].firstChild).height, R(t.closest('.pc-acts')).left <= R(t).left - 2, text(t)]); QA.S.ui.cardsOff = {}; QA.S.ui.tilesOff = {}; QA.saveUi(); draw(); } QA.S.ui.tilesEdit = null; draw(); return out;""", 1280)
    for low, mid, room, word in got:
        assert low < 20 and mid < 37 and room and word == "Hidden", got


@pytest.mark.parametrize("page", ("dc",), indirect=True)
def test_a_figure_no_limit_could_judge_says_so_once(page):
    got = page("""await layout('ledger'); await QA.patch('/api/v1/settings', { limits: { on: true } }); await show('thd'); let f = null;
        const out = {}, one = () => { const c = $('#tiles .pc[data-fig="' + f.id + '"]'); return [Array.from(c.querySelectorAll('.fv, .stand')).map(text), c.querySelector('.fv') && c.querySelector('.fv').dataset.tip]; };
        for (const [k, s] of [['same', { standing: 'not judged' }], ['other', { standing: 'below the noise' }]]) for (const v of ['ledger', 'columns']) { await layout(v);
            // (the page may read its run again after the limits are set: the run as it is now, changed, drawn and read with no wait between)
            const p = QA.present.of('thd'), r = QA.S.results.thd, was = [r.verdict, r.ungraded, p.gradeFigure]; f = p.figures.filter((x) => x.card)[0]; const said = f.said;
            r.verdict = null; r.ungraded = { L: 'No reading on the left.', R: 'No reading on the right.' }; p.gradeFigure = f.id; f.said = s; draw(); out[k + ' ' + v] = one();
            f.said = said; r.verdict = was[0]; r.ungraded = was[1]; p.gradeFigure = was[2]; }
        return out;""")
    tip = "No reading on the left. No reading on the right."
    assert got["same ledger"] == got["same columns"] == [["Not judged"], tip], got
    assert got["other columns"][1] == got["other ledger"][1] == tip and len(got["other ledger"][0]) == 2 and "below noise floor" in got["other ledger"][0][1], got


def test_the_buttons_under_the_results_wrap_in_a_narrow_page(page):
    got = page("""const out = []; for (const v of ['ledger', 'columns']) { await layout(v); for (const p of %s) { await show(p); if (!$('#tiles .cards-bar')) continue; for (const w of [370, 520]) { $('#tiles .cards-box').style.width = w + 'px'; await new Promise((r) => setTimeout(r, 40)); const b = R($('#tiles .cards-box')); out.push([v, p, w, $$('#tiles .cards-bar > *').length, $$('#tiles .cards-bar, #tiles .cards-bar *').filter((e) => e.getClientRects().length && !e.closest('.sr') && (R(e).right > b.right + 1 || R(e).left < b.left - 1)).map(text)]); } $('#tiles .cards-box').style.width = ''; } } return out;"""
               % json.dumps(sorted(page.runs)))
    assert len(got) > 20 and max(n for *_, n, _ in got) >= 3
    assert not [x for x in got if x[-1]], [x for x in got if x[-1]][:4]
