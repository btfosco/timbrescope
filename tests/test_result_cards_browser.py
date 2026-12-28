"""The result cards of a measurement page are tiles (docs/ui-rules.md, rule 1), in a rendering browser (tests/browser.py):

- the cards of a row have one height and their feet, the standing and Detail, one line; the next row is directly under it;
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

pytestmark = need_browser
JS = P.JS + """const seen = () => { const cards = $$('#tiles .cards > .pc').filter((c) => c.getClientRects().length), out = [];
  cards.forEach((c) => { const b = c.getBoundingClientRect(), f = c.querySelector('.pc-foot').getBoundingClientRect(), row = out.find((r) => Math.abs(r.top - b.top) < 1);
    const lines = Array.from(c.querySelectorAll('.trow')).map((t) => { const kids = Array.from(t.children), w = kids.reduce((a, k) => a + k.getBoundingClientRect().width + parseFloat(getComputedStyle(k).marginRight), 0) + 4 * (kids.length - 1), F = t.querySelector('.tfig').getBoundingClientRect();
      return [kids.some((k) => kids.some((j) => k.getBoundingClientRect().top > j.getBoundingClientRect().bottom - 3)), w <= t.getBoundingClientRect().width - 1, kids.some((k) => k.matches('.tsub') && k.getBoundingClientRect().top < F.bottom - 3 && k.getBoundingClientRect().height > 24)]; });
    const say = c.querySelector('.pc-why'), figs = c.querySelector('.pc-figs').getBoundingClientRect(), S = say && say.getBoundingClientRect();
    const x = { fig: c.dataset.fig, x: b.left, h: b.height, bottom: b.bottom, foot: f.bottom, last: c.lastElementChild === c.querySelector('.pc-foot'), lines, said: say ? [text(say), S.top >= figs.bottom - 1 && S.bottom <= f.top + 1] : null,
      cut: Array.from(c.querySelectorAll('.tfig, .tsub, .stand, .pc-detail, .pc-why, .pc-name')).filter((e) => { const r = e.getBoundingClientRect(); return r.right > b.right || r.bottom > b.bottom || r.left < b.left; }).map(text) };
    if (row) row.cards.push(x); else out.push({ top: b.top, cards: [x] }); });
  const grid = $('#tiles .cards'), own = {}; if (grid) { grid.style.alignItems = 'start'; cards.forEach((c) => { own[c.dataset.fig] = c.getBoundingClientRect().height; }); grid.style.removeProperty('align-items'); }
  return { own, table: !!$('#tiles .cs-summary'), rows: out, gap: cards.length ? parseFloat(getComputedStyle($('#tiles .cards')).rowGap) : 0, broken: [QA.errors, QA.unreadable()] }; };
const show = async (p) => { await go(p); await until(() => QA.resultsOn(p) && !QA.fetching(p) && $('#tiles .pc, #tiles .pc-missing, #tiles .cs-summary, #tiles .tile')); draw(); QA.S.ui.arr = 'A'; QA.S.ui.guide = false; draw(); await new Promise((r) => setTimeout(r, 120)); draw(); return seen(); };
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


def tiles(got, width=1440):
    """The rows of `got`, each held to be a row of tiles."""
    rows = got["rows"]
    assert got["broken"] == [[], []]
    for r in rows:
        cards = r["cards"]
        assert max(c["h"] for c in cards) - min(c["h"] for c in cards) < 0.6, ("one height", [(c["fig"], c["h"]) for c in cards])
        assert max(c["foot"] for c in cards) - min(c["foot"] for c in cards) < 0.6 and all(c["last"] for c in cards), ("the feet", [(c["fig"], c["foot"]) for c in cards])
        assert all(c["cut"] == [] for c in cards), cards
        assert all(not (two and fits) for c in cards for two, fits, _ in c["lines"]), ("a figure under a line that has room for it", cards)
        assert not any(squeezed for c in cards for *_, squeezed in c["lines"]), ("a figure in several lines beside the first", cards)
        # (under the checks' table, four in a row of narrow cards only where none is far taller than the others)
        assert not got["table"] or len(cards) < 4 or width >= 1440 or max(got["own"].values()) <= 1.5 * min(got["own"].values()), got["own"]
        assert all(c["said"] is None or c["said"][1] for c in cards), cards
    for a, b in zip(rows, rows[1:]):
        assert all(abs(b["top"] - c["bottom"] - got["gap"]) < 0.6 for c in a["cards"]), ("the next row directly under it", a, b["top"])
    return rows


@pytest.mark.parametrize("page", ("an",), indirect=True)
@pytest.mark.parametrize("width, columns", ((1440, 3), (1280, 3), (900, 2)))
def test_the_cards_of_noise_and_hum_are_tiles(page, width, columns):
    rows = tiles(page("return await show('noise');", width), width)
    n = [len(r["cards"]) for r in rows]
    assert sum(n) >= 5 and max(n) >= columns and (columns > 2 or max(n) == columns), n
    assert len({c["x"] for r in rows for c in r["cards"]}) == max(n)


@pytest.mark.parametrize("width", (1440, 1280, 900))
def test_the_cards_of_every_page_are_tiles(page, width):
    got = page("""const out = {}; for (const p of %s) out[p] = await show(p); return out;""" % json.dumps(sorted(page.runs)), width)
    drawn = [m for m, x in got.items() if x["rows"]]
    assert sorted(got) == sorted(page.runs) and len(drawn) >= len(got) - 2, (drawn, sorted(got))
    for m in drawn:
        assert tiles(got[m], width), m


@pytest.mark.parametrize("page", ("an",), indirect=True)
def test_a_longer_reading_moves_no_card_to_another_place(page):
    """As the figures of a run in progress change: a card's place in its row depends on its order alone."""
    a, b = page("""const a = await show('noise'); $$('#tiles .cards > .pc .tval').forEach((v, i) => { if (i %% 3 === 0) v.textContent = v.textContent + '88'; }); return [a, seen()];""".replace("%%", "%"))
    assert [[(c["fig"], c["x"]) for c in r["cards"]] for r in a["rows"]] == [[(c["fig"], c["x"]) for c in r["cards"]] for r in b["rows"]]
    for r in b["rows"]:
        assert max(c["h"] for c in r["cards"]) - min(c["h"] for c in r["cards"]) < 0.6
