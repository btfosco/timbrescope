"""Result layout where a page has no run on show (docs/ui-rules.md, rule 1), in a rendering browser (tests/browser.py):

- Level & distortion follows the layout chosen, and has the chooser, before its first run, in continuous mode, in the view held after Stop and
  with the run kept; a card hidden in one of these is hidden in the others;
- a DAC project's page with nothing run yet has the button Cards too, with Result layout and Done;
- two presses in quick succession end on the last one; a change made outside the window is drawn with no press at all;
- the button Cards takes the keyboard to the layout in force, and Done takes it back to Cards, by real key presses."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_result_ledger_browser as G  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser
# (a page with nothing run has no results to wait for)
JS = G.JS + """const names = () => $$('#tiles .pc').map((c) => c.dataset.fig), form = () => [$('#tiles .cards.ledger') ? 'ledger' : $('#tiles .cards') ? 'columns' : 'tiles', $$('#tiles .tile').length];
const cardsOpen = async () => { $('#tiles [data-act="tiles-edit"]').click(); await until(() => $('#tiles .cards-choose') || $('#tiles .tiles-bar')); QA.renderNow(); return text($('#tiles .cards-choose')); };
const done = async () => { $('#tiles [data-act="tiles-edit"]').click(); await until(() => !$('#tiles .cards-choose') && !$('#tiles .tiles-bar')); QA.renderNow(); };
const press = (v) => $('#tiles .cards-choose [data-v="' + v + '"]').click(), pref = () => QA.S.server.prefs.resultLayout;
"""


@pytest.fixture()
def app(tmp_path):
    """An empty analogue project with the analyzer connected and the hookup confirmed, its live blocks at 8 times real time."""
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=8)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    ctl.new_project("Layout", {"dut": "none"})
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "avg": 1}})
    ctl.set_view({"page": "thd"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    with Browser(tmp_path / "browser") as b:
        yield looker(b, ctl, srv)
    ctl.shutdown()
    srv.stop()


def looker(b, ctl, srv):
    def look(js, w=1440, h=900, more=()):
        out = b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + JS + js + " })()"}, *more], timeout=300)
        return out if more else out[0]
    look.ctl = ctl
    return look


@pytest.fixture(scope="module")
def kept(tmp_path_factory):
    """A project with a run of every page."""
    ctl, srv, *_ = L.serve_kind(tmp_path_factory.mktemp("kept"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield looker(b, ctl, srv)
    ctl.shutdown()
    srv.stop()


def test_level_and_distortion_follows_the_layout_before_a_run_live_held_and_kept(app):
    got = app("""const out = {}, both = async (k) => { const x = {}; for (const v of ['ledger', 'columns']) { await layout(v); await new Promise((r) => setTimeout(r, 60)); QA.renderNow(); x[v] = [form(), names(), rows()]; } x.choose = await cardsOpen(); await done(); out[k] = x; };
        await until(() => $('#tiles .pc')); await both('before');
        // (hidden before the first run, hidden in every state after it)
        await cardsOpen(); $('#tiles .pc[data-fig="gain"] .pc-toggle').click(); await until(() => $('#tiles .pc.off')); await done(); out.hidden = [names(), text($('#tiles .cards-bar'))];
        await QA.post('/api/v1/live/start', { measurement: 'thd' }); await until(() => QA.S.live && QA.S.live.seq >= 2 && $('#tiles .tval')); await both('live');
        const s = QA.S.live.seq; await until(() => QA.S.live.seq > s + 1); out.runs = true; out.detail = await (async () => { $('#tiles .pc-detail').click(); await until(() => $('#tiles .pc.on')); const w = !!$('#tiles .pc.on'); $('#tiles .pc.on .pc-detail').click(); return w; })();
        await QA.post('/api/v1/live/stop', {}); await until(() => QA.S.server.liveFrozen && !QA.S.server.live && QA.S.live && QA.S.live.stopped); QA.renderNow(); await both('held');
        await QA.post('/api/v1/live/keep', {}); await until(() => QA.resultsOn('thd') && !QA.S.live && !QA.fetching('thd') && $('#tiles .pc .tval')); QA.renderNow(); await both('kept');
        await cardsOpen(); $('#tiles .pc[data-fig="gain"] .pc-toggle').click(); await until(() => !$('#tiles .pc.off')); await done(); out.shown = names(); return out;""")
    for k in ("before", "live", "held", "kept"):
        x = got[k]
        assert x["ledger"][0] == ["ledger", 0] and x["columns"][0] == ["columns", 0], (k, x["ledger"][0], x["columns"][0])
        assert x["ledger"][1] == x["columns"][1] and len(x["ledger"][1]) >= 5, (k, x["ledger"][1])
        assert "Result layout" in x["choose"] and "Stacked columns" in x["choose"], (k, x["choose"])
        if k != "before":
            assert G.ruled(x["ledger"][2]) is False, k
    assert "gain" in got["before"]["ledger"][1] and "gain" not in got["hidden"][0] and "1 hidden" in got["hidden"][1]
    for k in ("live", "held", "kept"):
        assert "gain" not in got[k]["ledger"][1], k
    # (a live view says of crosstalk that it is not measured there; a run says so in the line under its cards)
    assert got["live"]["ledger"][1] == got["held"]["ledger"][1] and [x for x in got["live"]["ledger"][1] if x != "xtalk"] == [x for x in got["kept"]["ledger"][1] if x != "xtalk"]
    assert "gain" in got["shown"] and got["detail"]


def test_a_dac_project_s_page_with_nothing_run_has_the_choice_too(app):
    app.ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer"}})
    got = app("""await until(() => $('#tiles .pc.planned')); const n = names(), bar = text($('#tiles .cards-bar')); const line = await cardsOpen(); const open = [$$('#tiles .pc-toggle').length, text($('#tiles .cards-bar'))]; press('ledger'); await until(() => $('#tiles .cards.ledger')); QA.renderNow(); const r = rows(); await done();
        return { n, bar, line, open, form: form(), same: names(), r };""")
    assert got["bar"] == "Cards" and "Result layout" in got["line"] and got["open"] == [0, "Done"]
    assert got["form"] == ["ledger", 0] and got["n"] == got["same"] and len(got["n"]) >= 4
    assert all(c["cut"] == [] and not c["meet"] for c in got["r"]["cards"])


def test_two_presses_in_quick_succession_end_on_the_last(kept):
    got = kept("""await layout('columns'); await show('noise'); await layout('columns'); await cardsOpen(); const sent = [], real = QA.patch; let first = true;
        // (the first write is slow on its way: the second must not pass it, nor be taken for no change)
        QA.patch = async (p, b) => { if (/prefs/.test(p)) { const slow = first; first = false; if (slow) await new Promise((r) => setTimeout(r, 300)); sent.push(b.resultLayout); } return real(p, b); };
        const settled = async () => { await new Promise((r) => setTimeout(r, 900)); QA.renderNow(); return [pref(), form()[0], text($('#tiles .cards-choose [aria-checked="true"]'))]; };
        press('ledger'); press('columns'); const a = await settled(), n = sent.slice(); first = true; press('ledger'); press('columns'); press('ledger'); press('ledger'); const b = await settled(); QA.patch = real; return [a, n, b, sent.slice(n.length)];""")
    assert got[0] == ["columns", "columns", "Stacked columns"] and got[1] == ["ledger", "columns"], got
    assert got[2] == ["ledger", "ledger", "Ledger"] and got[3] == ["ledger", "columns", "ledger"], got


def test_a_change_from_outside_is_drawn_in_an_open_page(kept):
    """A script's PATCH: the page draws itself again, with no press and no draw called."""
    ctl = kept.ctl
    ctl.set_prefs({"resultLayout": "columns"})
    seen = []

    def outside():
        end = time.monotonic() + 60
        while time.monotonic() < end and (ctl.state()["settings"]["thd"]["level"] != -23.0):              # (the page says that it is ready)
            time.sleep(0.05)
        seen.append(ctl.set_prefs({"resultLayout": "ledger"})["resultLayout"])
    t = threading.Thread(target=outside)
    t.start()
    try:
        got = kept("""await show('noise'); const a = form()[0]; await QA.patch('/api/v1/settings', { thd: { level: -23 } }); await until(() => $('#tiles .cards.ledger')); return [a, form()[0]];""")
    finally:
        t.join(70)
    assert got == ["columns", "ledger"] and seen == ["ledger"]


ENTER = {"key": "Enter", "code": "Enter", "vk": 13, "text": "\r"}
SPACE = {"key": " ", "code": "Space", "vk": 32, "text": " "}
RIGHT = {"key": "ArrowRight", "code": "ArrowRight", "vk": 39}
AT = {"eval": "(async () => { await new Promise((r) => setTimeout(r, 500)); QA.renderNow(); const e = document.activeElement; return [e.dataset.act || '', e.dataset.v || '', e.getAttribute('aria-checked'), e.textContent.trim(), QA.S.server.prefs.resultLayout, !!document.querySelector('#tiles .cards-choose'), e.matches('#tiles *')]; })()"}


def test_the_keyboard_goes_from_cards_to_the_layouts_and_back_with_done(kept):
    out = kept("await layout('columns'); await show('noise'); $('#tiles [data-act=\"tiles-edit\"]').focus(); return text(document.activeElement);",
              more=[ENTER, AT, RIGHT, SPACE, AT] + [x for _ in range(48) for x in ({"tab": 1}, AT)])
    assert out[0] == "Cards"
    assert out[1] == ["result-layout", "columns", "true", "Stacked columns", "columns", True, True], out[1]        # (on the layout in force)
    assert out[2] == ["result-layout", "ledger", "true", "Ledger", "ledger", True, True], out[2]
    stops = [x[0] or x[3] for x in out[3:]]
    n = next(i for i, x in enumerate(out[3:]) if x[0] == "tiles-edit")
    assert out[3 + n][3] == "Done" and set(stops[:n]) >= {"present-card"}, stops
    out = kept("await show('noise'); $('#tiles [data-act=\"tiles-edit\"]').focus(); return text(document.activeElement);", more=[SPACE, AT] + [{"tab": 1}] * (n + 1) + [AT, SPACE, AT])
    assert out[1][3] == "Ledger" and out[2][3] == "Done" and out[3][:4] == ["tiles-edit", "", None, "Cards"] and out[3][5:] == [False, True], out[1:]
