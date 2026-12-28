"""The words of a segmented button stand inside it (docs/ui-rules.md, rule 2), in a rendering browser (tests/browser.py), on every page and in the sequence
editor, at four widths, with the settings in each of their places and in both themes:

- no label leaves its button, and no button the control;
- the buttons of a line are equally tall;
- where the labels fit side by side on one line, each is on one line: a long one has the room that a short one does not need.

In the app's own web view a control kept the height of an earlier width while the window changed, which this browser does not: the self-test part
`window` looks for it there (QA.unreadable), and the control is a flex row for that reason."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_layout as R  # noqa: E402
import test_ui_rules_phase3_e as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
JS = P.JS + """const segments = () => { const bad = [], names = new Set();
  $$('.segs, .seg').filter((s) => s.getClientRects().length && !s.closest('[aria-hidden="true"]')).forEach((s) => {
    const S = s.getBoundingClientRect(), bs = Array.from(s.querySelectorAll('button')).filter((b) => b.getClientRects().length), name = (s.getAttribute('aria-label') || s.className) + (s.dataset.ck ? ' ' + s.dataset.ck : ''), scrolls = getComputedStyle(s).overflowX !== 'visible';
    const say = (w, b) => bad.push([name, s.dataset.form || '', Math.round(S.width), w, b ? text(b) : '']);
    names.add(name); if (!bs.length) return;
    const row = bs.every((b) => Math.abs(b.getBoundingClientRect().top - bs[0].getBoundingClientRect().top) < 1);
    const lines = bs.map((b) => { const q = document.createRange(); q.selectNodeContents(b); const r = q.getBoundingClientRect(), B = b.getBoundingClientRect(), tops = new Set(Array.from(q.getClientRects()).filter((x) => x.width > 0).map((x) => Math.round(x.top)));
      if (r.left < B.left - 0.5 || r.right > B.right + 0.5 || r.top < B.top - 0.5 || r.bottom > B.bottom + 0.5) say('a label out of its button', b);
      if (B.top < S.top - 0.5 || B.bottom > S.bottom + 0.5 || !scrolls && (B.left < S.left - 0.5 || B.right > S.right + 0.5)) say('a button out of the control', b);
      return [B, tops.size]; });
    lines.forEach(([B], i) => lines.forEach(([C]) => { if (Math.abs(B.top - C.top) < 1 && Math.abs(B.height - C.height) > 0.6) say('buttons of a line not equally tall', bs[i]); }));
    if (!row || lines.every(([, n]) => n < 2)) return;
    // (the room that the labels need side by side, each on one line)
    const was = bs.map((b) => b.style.cssText); bs.forEach((b) => { b.style.whiteSpace = 'nowrap'; b.style.width = 'max-content'; b.style.flex = 'none'; b.style.justifySelf = 'start'; });
    const st = getComputedStyle(s), need = bs.reduce((a, b) => a + b.getBoundingClientRect().width, 0) + (bs.length - 1) * (parseFloat(st.columnGap) || 0), room = S.width - parseFloat(st.paddingLeft) - parseFloat(st.paddingRight) - 2; bs.forEach((b, i) => { b.style.cssText = was[i]; });
    if (need <= room - 1) lines.forEach(([, n], i) => { if (n > 1) say('two lines where one fits: ' + Math.round(need) + ' of ' + Math.round(room) + ' px', bs[i]); }); });
  return [bad, Array.from(names)]; };
const both = () => { const out = [[], []]; for (const theme of ['light', 'dark']) { QA.S.ui.theme = theme; QA.theme && QA.theme(); draw(); segments().forEach((x, i) => out[i].push(...x)); } return out; };
const walk = async (pages, after) => { const out = [], names = new Set(); for (const p of pages) { await go(p); for (const arr of ['A', 'B', 'C', 'D']) for (const guide of [false, true]) { QA.S.ui.arr = arr; QA.S.ui.guide = guide; draw(); $$('#panels details:not([open])').forEach((d) => { d.open = true; });
    const [bad, seen] = both(); seen.forEach((n) => names.add(n)); bad.forEach((b) => out.push([p, arr, guide].concat(b))); } } QA.S.ui.guide = false; QA.S.ui.arr = 'A'; return [out, Array.from(names)]; };
"""
FILES = {"source": "Test files", "player": "I play them", "format": "PCM", "conversion": "Resampled or converted"}


@pytest.fixture(scope="module", params=("an", "dc"))
def page(request, tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("segments-" + request.param), request.param)
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def look(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}], timeout=600)[0]
        look.kind = request.param
        yield look
    ctl.shutdown()
    srv.stop()


def held(bad, width=None):
    """Nothing wrong; else how often each thing is, and the first places of each."""
    kinds = {}
    for x in bad:
        kinds.setdefault(x[-2].split(":")[0], []).append(x)
    assert not bad, json.dumps([width, {k: [len(v), v[:3], sorted({x[-1] for x in v})[:12]] for k, v in kinds.items()}], ensure_ascii=False)


@pytest.mark.parametrize("width", (1920, 1440, 1280, 1150, 1040))
def test_the_words_of_every_segmented_button_stand_inside_it(page, width):
    pages = [p for p in R.PAGES if p not in ("imp",) or page.kind == "an"]
    if page.kind == "dc":
        pages = list(pages) + ["dac"]
    before = "await set({ dac: %s });" % json.dumps(FILES) if page.kind == "dc" else ""
    bad, names = page(before + "return await walk(%s);" % json.dumps(list(pages)), width)
    assert len(names) > 15 and (page.kind == "an" or any(n.endswith("dac.conversion") for n in names)), names
    held(bad, width)


@pytest.mark.parametrize("page", ("dc",), indirect=True)
@pytest.mark.parametrize("width", (1440, 1280, 1150, 1040))
def test_the_words_of_the_sequence_editor_s_segmented_buttons_stand_inside_them(page, width):
    """A step of each measurement, played from files whose player converts them."""
    steps = [{"meas": m, "settings": {"dac": FILES}} for m in ("thd", "noise", "imd", "xtalk", "tvf", "tvl", "trend", "lowlevel", "nmod", "oob", "jtest", "pop", "wf")]
    bad, names = page("""const out = [], names = new Set(); for (const s of %s) { QA.creator.openImport({ name: 'a', steps: [s] }); await until(() => { QA.renderNow(); return $('#creator .segs'); });
        $$('#creator details:not([open])').forEach((d) => { d.open = true; }); const [bad, seen] = both(); seen.forEach((n) => names.add(n)); bad.forEach((b) => out.push([s.meas].concat(b))); QA.creator.close(true); } return [out, Array.from(names)];""" % json.dumps(steps), width)
    # (Player conversion is not a step's: the project states it)
    assert len(names) > 15, names
    held(bad, width)


def test_every_choice_has_its_words_inside_at_every_width_of_a_card(tmp_path):
    """The builder alone, with every set of two to four choices that the settings have and some longer, in cards of 240 to 700 px."""
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path / "app", "dc")
    try:
        with Browser(tmp_path / "browser") as b:
            bad, n = b.run(srv.url + "/", 1440, 900, T.READY, [{"eval": "(async () => { " + JS + """const host = document.createElement('div'); host.style.cssText = 'position: fixed; left: 0; top: 0; z-index: 99'; document.getElementById('app').appendChild(host);
              const sets = []; Object.entries(QA.S.schema.groups).forEach(([g, ks]) => Object.entries(ks).forEach(([k, f]) => { const c = f.choices; if (c && c.length > 1 && c.length < 5) sets.push([g + '.' + k, c.map((v) => String(QA.termChoice(g, k, v)))]); }));
              sets.push(['long 2', ['None', 'Resampled, converted and turned down']], ['long 3', ['Off', 'On', 'As the DAC check found it at this rate']], ['long 4', ['16', '24', 'Both', 'Whichever the DAC takes']]);
              const out = []; for (const [ck, labels] of sets) for (let w = 240; w <= 700; w += w < 420 ? 6 : 40) { const C = QA.choice({ attrs: 'data-x="1"', value: labels[1], ck, name: ck, options: labels.map((l) => ({ v: l, label: l })) });
                host.innerHTML = '<div class="panel" style="width: ' + w + 'px; box-sizing: border-box"><div class="row" data-fit="' + C.fit + '"><div class="row-label"><span>Label</span></div>' + C.html + '</div></div>';
                segments()[0].filter((x) => x[0].endsWith(' ' + ck)).forEach((x) => out.push([w].concat(x))); } host.remove(); return [out, sets.length]; })()"""}], timeout=600)[0]
    finally:
        ctl.shutdown()
        srv.stop()
    assert n > 20
    held(bad)


def test_the_control_is_a_flex_row():
    css = (Path(__file__).resolve().parent.parent / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    rules = [x for x in css.splitlines() if ".segs" in x]
    assert any(x.startswith(".segs { display: flex;") for x in rules) and not [x for x in rules if "grid-" in x.replace("data-", "") or "display: grid" in x]
