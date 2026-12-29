"""The result cards of a measurement page stand in stacks (docs/ui-rules.md, rule 1), in a rendering browser (tests/browser.py):

- a card is as tall as what it holds, never drawn out to its neighbours' height;
- card i stands in stack i mod n, n being the columns that fit: the first row reads as the cards' order, which is the keyboard's too;
- the stacks start on one line, and in each of them the next card starts one gap under the one above it;
- the buttons under the cards never lie over a card;
- Detail is beside the standing, never under it, with Cards open too;
- a channel's figures share its line where the card is wide enough for them;
- what is said of a card's figures stands between them and the foot, and nothing of a card is left out or cut."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_phase3_e as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402
from test_present_checkpage import rec  # noqa: E402
from test_present_checkpage_browser import READY  # noqa: E402
from test_present_sweeps_browser import serve_sweep  # noqa: E402

pytestmark = need_browser
JS = P.JS + """const seen = () => { const g = $('#tiles .cards'), cards = $$('#tiles .cards > .pc').filter((c) => c.getClientRects().length), G = g && g.getBoundingClientRect();
  const out = cards.map((c) => { const b = c.getBoundingClientRect(), foot = c.querySelector('.pc-foot'), f = foot.getBoundingClientRect(), st = getComputedStyle(c), over = foot.previousElementSibling.getBoundingClientRect();
    const lines = Array.from(c.querySelectorAll('.trow')).map((t) => { const kids = Array.from(t.querySelectorAll(':scope > .ch, .tread > *')), w = kids.reduce((a, k) => a + k.getBoundingClientRect().width + parseFloat(getComputedStyle(k).marginRight), 0) + 4 * (kids.length - 1), F = t.querySelector('.tfig').getBoundingClientRect();
      return [kids.some((k) => kids.some((j) => k.getBoundingClientRect().top > j.getBoundingClientRect().bottom - 3)), w <= t.getBoundingClientRect().width - 1, kids.some((k) => k.matches('.tsub') && k.getBoundingClientRect().top < F.bottom - 3 && k.getBoundingClientRect().height > 24)]; });
    const say = c.querySelector('.pc-why'), figs = c.querySelector('.pc-figs').getBoundingClientRect(), S = say && say.getBoundingClientRect();
    const det = c.querySelector('.pc-foot .pc-detail'), D = det && det.getBoundingClientRect(), stands = Array.from(c.querySelectorAll('.pc-foot .stand')).map((e) => e.getBoundingClientRect());
    return { fig: c.dataset.fig, x: b.left, top: b.top - G.top, bottom: b.bottom - G.top, slack: [f.top - over.bottom - parseFloat(st.rowGap), b.bottom - f.bottom - parseFloat(st.paddingBottom) - parseFloat(st.borderBottomWidth)],
      beside: !D || !stands.length || (stands.every((s) => s.right <= D.left + 1) && stands.some((s) => s.top < D.bottom - 4 && D.top < s.bottom - 4)), foottext: text(foot), last: c.lastElementChild === foot, lines,
      said: say ? [text(say), S.top >= figs.bottom - 1 && S.bottom <= f.top + 1] : null,
      cut: Array.from(c.querySelectorAll('.tfig, .tsub, .stand, .pc-detail, .pc-toggle, .pc-why, .pc-name')).filter((e) => { const r = e.getBoundingClientRect(); return r.right > b.right || r.bottom > b.bottom || r.left < b.left; }).map(text) }; });
  const rest = g ? Array.from(g.children).filter((e) => !e.matches('.pc') && e.getClientRects().length).map((e) => e.getBoundingClientRect()) : [], meets = (r) => cards.filter((c) => { const b = c.getBoundingClientRect(); return b.left < r.right - 1 && r.left < b.right - 1 && b.top < r.bottom - 1 && r.top < b.bottom - 1; }).map((c) => c.dataset.fig);
  return { cards: out, columns: new Set(out.map((c) => Math.round(c.x))).size, gap: g ? parseFloat(getComputedStyle(g).rowGap) : 0, over: rest.flatMap(meets), below: !g || rest.every((r) => r.bottom <= G.bottom + 1), broken: [QA.errors, QA.unreadable().filter((t) => !/\\(detail\\)/.test(t))] }; };      // (the tables under the cards are not these tests')
const arranged = async (arr, guide, edit, p) => { QA.S.ui.arr = arr; QA.S.ui.guide = guide; QA.S.ui.tilesEdit = edit ? p : null; draw(); await new Promise((r) => setTimeout(r, 120)); draw(); return seen(); };
const show = async (p) => { await go(p); await until(() => QA.resultsOn(p) && !QA.fetching(p) && $('#tiles .pc, #tiles .pc-missing, #tiles .cs-summary, #tiles .tile')); return arranged('A', false, false, p); };
"""


@pytest.fixture(scope="module", params=("an", "dc"))
def page(request, tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("cards-" + request.param), request.param)
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def look(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=600)[0]
        look.runs, look.kind = runs, request.param
        yield look
    ctl.shutdown()
    srv.stop()


def stacks(got):
    """The stacks of `got`, each a list of cards from the top, held to the rule."""
    cards, n = got["cards"], got["columns"]
    assert got["broken"] == [[], []]
    out = [cards[i::n] for i in range(n)]
    for i, s in enumerate(out):
        assert all(abs(c["x"] - cards[i]["x"]) < 0.6 for c in s), ("card i in stack i mod n", n, [(c["fig"], c["x"]) for c in cards])
        assert abs(s[0]["top"]) < 0.6, ("the stacks start on one line", [(c["fig"], c["top"]) for c in cards])
        for a, b in zip(s, s[1:]):
            assert abs(b["top"] - a["bottom"] - got["gap"]) < 0.6, ("one gap under the card above", a["fig"], a["bottom"], b["fig"], b["top"])
    assert [c["x"] for c in cards[:n]] == sorted(c["x"] for c in cards[:n]), cards
    for c in cards:
        assert all(abs(x) < 1.1 for x in c["slack"]), ("a card as tall as what it holds", c["fig"], c["slack"])
        assert c["last"] and c["cut"] == [], c
        assert c["beside"], ("Detail on the line of the standing", c["fig"], c["foottext"])
        assert all(not (two and fits) for two, fits, _ in c["lines"]), ("a figure under a line that has room for it", c)
        assert not any(squeezed for *_, squeezed in c["lines"]), ("a figure in several lines beside the first", c)
        assert c["said"] is None or c["said"][1], c
    assert got["over"] == [] and got["below"], ("the buttons over a card", got["over"])
    return out


def each(got, *at):
    for x in got:
        try:
            stacks(x[-1])
        except AssertionError as e:
            raise AssertionError((x[:-1], *at, str(e)[:1500])) from e


@pytest.mark.parametrize("page", ("an",), indirect=True)
@pytest.mark.parametrize("width, columns", ((1440, 3), (1280, 3), (1150, 3), (900, 2)))
def test_the_cards_of_noise_and_hum_stand_in_stacks(page, width, columns):
    got = page("return await show('noise');", width)
    s = stacks(got)
    assert sum(map(len, s)) >= 5 and len(s) >= columns and (columns > 2 or len(s) == columns), [len(x) for x in s]
    if width == 1440:
        # (its card Hum, every mains line is taller than its neighbours, whose stacks go on under them at once)
        assert len({round(x[0]["bottom"]) for x in s}) > 1 and len({round(x[-1]["bottom"]) for x in s}) > 1


@pytest.mark.parametrize("width", (1440, 1280, 1150, 900))
def test_the_cards_of_every_page_stand_in_stacks(page, width):
    got = page("""const out = []; for (const p of %s) out.push([p, await show(p)]); return out;""" % json.dumps(sorted(page.runs)), width)
    assert len([p for p, x in got if x["cards"]]) >= len(got) - 2, [p for p, x in got if not x["cards"]]
    each(got, width)


@pytest.mark.parametrize("width", (1440, 1280, 1150))
def test_the_cards_stand_in_stacks_in_every_arrangement_and_with_cards_open(page, width):
    """The settings at the right, at the left, above and under the results; the Guide closed and open; as read, while the cards are chosen (Cards), and
    with two of them hidden."""
    got = page("""const out = []; for (const p of %s) { await show(p); const off = QA.S.ui.cardsOff || {}, ids = $$('#tiles .cards > .pc').map((c) => c.dataset.fig);
        for (const arr of ['A', 'B', 'C', 'D']) for (const [guide, edit] of [[false, false], [false, true], [true, false], [true, true]]) out.push([p, arr, guide, edit, await arranged(arr, guide, edit, p)]);
        if (ids.length > 3) { QA.S.ui.cardsOff = Object.assign({}, off, { [p]: [ids[0], ids[2]] }); for (const arr of ['A', 'C']) { const x = await arranged(arr, false, false, p); out.push([p, arr, 'two hidden', ids.length - x.cards.length, x]); } QA.S.ui.cardsOff = off; } } return out;"""
               % json.dumps(sorted(page.runs)), width)
    hidden = [x[3] for x in got if x[2] == "two hidden"]
    assert hidden and min(hidden) >= 1, hidden
    each(got, width)


@pytest.mark.parametrize("width", (1440, 1280, 1150))
def test_a_long_standing_keeps_detail_beside_it(page, width):
    """The longest that a card says of its reading, on the first card and on two channels of the second."""
    got = page("""await show('thd'); const out = []; for (const arr of ['A', 'C']) for (const guide of [false, true]) for (const edit of [false, true]) { await arranged(arr, guide, edit, 'thd');
        const st = $$('#tiles .pc-stands'), long = (t) => '<span class="stand s-warn">' + t + '</span>'; st[0].innerHTML = long('limited by the analyzer’s own THD+N'); st[1].innerHTML = long('left: below noise floor') + long('right: limited by the test signal');
        QA.cardsFit($('#tiles'), 'thd'); out.push([arr, guide, edit, seen()]); } QA.S.ui.tilesEdit = null; return out;""", width)
    each(got, width)


@pytest.mark.parametrize("name", ("dx_drop", "dx_swap", "dc_clean"))
def test_the_cards_of_the_dac_check_stand_in_stacks(tmp_path, name):
    """Four cards, one of them much taller than the others: at 1280 in one row, or two by two only where a figure would run past its card."""
    ctl, srv = serve_sweep(tmp_path / "app", rec(name))
    try:
        with Browser(tmp_path / "browser") as b:
            for width in (1440, 1280, 1150):
                got = b.run(srv.url + "/", width, 900, READY, [{"eval": "(async () => { " + JS + "const out = []; for (const arr of ['A', 'B', 'C', 'D']) for (const guide of [false, true]) for (const edit of [false, true]) out.push([arr, guide, edit, await arranged(arr, guide, edit, 'dac')]); return out; })()"}])[0]
                each(got, name, width)
                for *at, x in got:
                    assert len(x["cards"]) == 4 and x["columns"] in ((4,) if width == 1280 else (2, 4)), (name, width, at, x["columns"])
    finally:
        ctl.shutdown()
        srv.stop()


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_a_longer_reading_moves_no_card_to_another_stack(page):
    """As the figures of a run in progress change: a card's stack depends on its order alone, and the cards under one that grows go down with it, drawn again
    or not; the keyboard meets the cards in their order."""
    a, b, tab = page("""const a = await show('noise'); $$('#tiles .cards > .pc .tval').forEach((v, i) => { if (i % 3 === 0) v.textContent = v.textContent + '88'; }); const why = document.createElement('div'); why.textContent = 'a line more'; $('#tiles .pc-figs').append(why);
      await new Promise((r) => setTimeout(r, 200)); return [a, seen(), $$('#tiles .cards .pc-detail').map((e) => [e.dataset.fig, e.tabIndex])];""")
    stacks(a)
    stacks(dict(b, broken=[b["broken"][0], []]))                      # (figures with two digits typed after them)
    assert [(c["fig"], c["x"]) for c in a["cards"]] == [(c["fig"], c["x"]) for c in b["cards"]]
    assert b["cards"][0]["bottom"] - a["cards"][0]["bottom"] > 10
    order = [c["fig"] for c in a["cards"]]
    assert all(i == 0 for _, i in tab) and [f for f, _ in tab] == [f for f in order if f in {f for f, _ in tab}]
