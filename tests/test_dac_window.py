"""The window's DAC pieces [design 12.3, 12.4, 12.7], run in JavaScriptCore as
tests/test_window_js.py runs the window: the DAC page under Hardware, drawn from GET /state's dac block and from a dac run
on show, its path checks as word tiles carrying the four words exactly, L1 and L2 readable with volts and dBu beside;
the dac settings panels (DSD rows only for DSD, 384 kHz greyed while the app doesn't allow it); the 'Signal from' row on
each page a DAC can play; the silent measurements taken from the state; the hookup drawn as the DAC's outputs to the
analyzer's inputs with the analyzer's outputs unconnected.

The window is the program's own [design 12.7]; what is held to a source here is its words and figures: the four
words of a path check [design 6; design 0, rule 2], every reading a number, a bound or a dash with its reason
[design T19], full scale from the gain at -20 dBFS and the compression at full scale [design 9.1; Dunn AN-5 p.96],
dBu against 0.775 V (the square root of 0.6), and DSD levels in dB SA-CD [design 9.2; SA-CD Part 2 D.2]."""
import html
import html as html_
import json
import math
import re
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots
if sys.platform != "darwin" or not shutil.which("osascript"):
    pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)", allow_module_level=True)

from app import engine as E                          # noqa: E402
from app import settings as ST                       # noqa: E402
from app.client import Client                        # noqa: E402
from app.controller import Controller                # noqa: E402
from app.server import AppServer                     # noqa: E402
from app.store import Store                          # noqa: E402
from dac import text as DT                           # noqa: E402
from dac.model import WORDS                          # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_window_js import recipe_plays, window_js, window_js_async    # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEVICE = "sim-sharp-filter"                          # the demo's first simulated DAC (dac.sim.presets.DEMO_DACS)
L1, L2 = -0.5, 1.99                                  # dBFS, V RMS: a planted check's maximum input and output levels
GAIN, COMP = 6.02, -0.04                             # dB(V/FS), dB: its gain at -20 dBFS and compression at full scale
PATHS = [{"name": "rate", "word": "confirmed", "detail": "997 Hz read at 997 Hz: the rate is 48 kHz"},
         {"name": "level", "word": "not shown", "detail": "no maker's figure to hold L2 against"},
         {"name": "word length (toggle)", "word": "cannot tell", "detail": "the toggled bit sits under the noise"},
         {"name": "continuity", "word": "failed", "detail": "a period departs from the periods beside it 0.8 s into the record"}]


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("DAC window", dut="none")
    c.connect()
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _generic(dsd_offset=-6.02):
    """A dac run's generic result [design 11.1, 12.7] as the controller keeps it, with the four words among its
    paths."""
    return {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {"gainDbVfs": GAIN, "compressionFs": COMP}, "R": {"gainDbVfs": 6.0}},
            "graph": {"views": {}},
            "dac": {"route": "Audio device", "device": {"id": DEVICE, "name": "Sharp-filter DAC", "transport": "usb"},
                    "format": "PCM 48 kHz 24-bit", "paths": PATHS,
                    "record": {"l1Dbfs": L1, "l2V": L2, "l2VByChannel": {"L": L2, "R": 2.0}, "dsdOffsetDb": dsd_offset,
                               "answers": {"shownRate": "48.0 kHz", "shownFormat": "PCM", "volume": "0 dB", "fullScaleV": 2.0,
                                           "shows": "Sharp filter, firmware 1.2"},
                               "dacSettings": {"shows": "Sharp filter, firmware 1.2", "output": "Unbalanced", "control": "No volume control", "volume": "0 dB"},
                               "power": {"supply": "Its own mains supply", "mainsV": 230.0, "computer": "On battery"}},
                    "clock": {"ppm": -47.1, "driftPpmPerS": -0.0031, "sigmaNs": 2.0},
                    "sentence": "The path is exact as far as these checks can show.", "l1Dbfs": L1, "l2V": L2}}


def _plant(c, ctl, **dac):
    """The dac settings set, then a dac run kept in the project for that device and format, as the controller's tests
    plant one (no run made): GET /state's dac block then carries its checks, L1, L2, clock and offset."""
    c.set(dac=dict({"source": "Audio device", "device": DEVICE}, **dac))
    res = _generic()
    with ctl.lock:
        ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)
    return res


def _rows(block: str):
    """Each reading row of a piece of the window's HTML: (figure, unit, the note beside it)."""
    out = []
    for row in re.findall(r'<div class="trow[^"]*">(.*?)</div>', block):
        val = re.search(r'<span class="tval[^"]*">(.*?)</span>', row)
        unit = re.search(r'<span class="tunit">(.*?)</span>', row)
        sub = re.search(r'<span class="tsub[^"]*">(.*?)</span>', row)
        out.append((html.unescape(val.group(1)) if val else "", html.unescape(unit.group(1)) if unit else "",
                    html.unescape(sub.group(1)) if sub else ""))
    return out


def _tiles(block: str):
    """The tiles of a piece of HTML by their data-tile key, in order: (key, label, its whole HTML)."""
    parts = re.split(r'(?=<div class="tile[ "])', block)
    out = []
    for p in parts[1:]:
        key = re.search(r'data-tile="([^"]*)"', p).group(1)
        label = html.unescape(re.sub(r'<[^>]+>', '', re.search(r'<div class=\"tile-head\"><span>(.*?)<button', p).group(1)))
        out.append((key, label, p))
    return out


def _readable(block: str):
    """What QA.unreadable says of a tile's rows, said of this HTML: every figure a number, a '<' or '>' bound, or a dash
    with its reason beside it; no unit after a dash; a word only on a path check's tile, and then one of the four."""
    bad = []
    for key, label, t in _tiles(block):
        for v, u, s in _rows(t):
            if key == "dac_path":
                if v not in WORDS and not (v == "—" and s):
                    bad.append(f"{label}: {v!r} is not one of the four words")
                continue
            if not re.search(r"\d", v):
                if u:
                    bad.append(f"{label}: a unit after a dash ({v} {u})")
                if "—" in v and not s:
                    bad.append(f"{label}: a dash with no reason beside it")
                if re.search(r"[A-Za-z]{3,}", v):
                    bad.append(f"{label}: a word where a figure belongs ({v})")
    return bad


BODY_DAC = """
  QA.S.server.view.page = 'dac'; QA.errors.length = 0;
  return { extra: QA.pages.extra('dac'), unreadable: QA.unreadable(), errors: QA.errors.slice(), nav: QA.pages.nav(),
           title: QA.pages.titlebar(), panels: QA.panels('dac') };"""


def _present(res, rid="r0009"):
    """The page's results as the controller gives them for a run on show (its presentation, as measured)."""
    from app import APP_VERSION
    from app import present as PR
    got = {"measurement": "dac", "runId": rid, "results": res, "analysis": "as measured", "appVersion": APP_VERSION}
    got["present"] = PR.present("dac", got)
    return got


def _page(c, ctl, tmp, res, rid="r0009", state=None):
    """The DAC page with that run on show, as the window draws it: its HTML (the summary, cards, the DAC as played),
    the section above it, and the presentation."""
    got = _present(res, rid)
    st = state or ctl.state()
    st.setdefault("current", {})["dac"] = rid
    body = ("QA.S.results.dac = " + json.dumps(got) + "; QA.S.server.view.page = 'dac'; QA.errors.length = 0;"
            " return { html: QA.present.page('dac'), extra: QA.pages.extra('dac'), errors: QA.errors.slice() };")
    ans = window_js(tmp, body, st, c.schema())
    return ans, got["present"]


def _cards(html: str):
    """Each card of the page by its figure's id: its rows, (channel, figure, the words beside it)."""
    out = {}
    for part in re.split(r'(?=<div class="pc[ "])', html)[1:]:
        fid = re.search(r'data-fig="([^"]*)"', part).group(1)
        rows = []
        for row in re.findall(r'<div class="trow">(.*?)</div>', part):
            ch = re.search(r'<span class="ch [^"]*"[^>]*>(?:<span aria-hidden="true">)?(.*?)</span>', row)
            val = re.search(r'<span class="tval[^"]*">(.*?)</span>', row)
            subs = [html_.unescape(x) for x in re.findall(r'<span class="tsub[^"]*">(.*?)</span>', row)]
            rows.append((ch.group(1) if ch else "", html_.unescape(val.group(1)) if val else "", subs))
        out[fid] = rows
    return out


def _readable(html: str):
    """What QA.unreadable says of the page, read off its HTML (JavaScriptCore lays nothing out): every card's figure a
    number, a '<' or '>' bound, or a dash with its reason beside it; no unit after a dash; never a word where a figure
    belongs; every summary row's result one of the four words."""
    bad = []
    for fid, rows in _cards(html).items():
        for ch, v, subs in rows:
            if not re.search(r"\d", v):
                if "—" in v and not subs:
                    bad.append(f"{fid} {ch}: a dash with no reason beside it")
                if re.search(r"[A-Za-z]{3,}", v):
                    bad.append(f"{fid} {ch}: a word where a figure belongs ({v})")
            elif re.match(r"^—\s*\S", v):
                bad.append(f"{fid} {ch}: a unit after a dash ({v})")
    for name, found, said in _summary(html):
        if not re.match(r"^\W*(confirmed|failed|not checked|inconclusive)\b", said):
            bad.append(f"{name}: {said!r} is not one of the four words")
    return bad


def _summary(html: str):
    """The summary table's rows: (name, found, result's words)."""
    box = html[html.index('class="cs-summary'):html.index('</table>', html.index('class="cs-summary'))]
    rows = []
    for tr in re.findall(r'<tr class="[^"]*" data-row="[^"]*">(.*?)</tr>', box):
        name = html_.unescape(re.sub(r"<[^>]+>", "", re.search(r"<th[^>]*>(.*?)</th>", tr).group(1))).strip()
        cells = [html_.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr)]
        rows.append((name, cells[0], cells[1]))
    return rows


def test_the_dac_page_draws_its_run_summary_first_with_the_four_words_and_readable_levels(app):
    """(Since 0.14.0 the page is its run's presentation: tests/test_present_checkpage.py holds what it says of every
    fixture.) A planted check on show: each path check a row of the summary under its registry name, its word in the
    page's (one of confirmed, not checked, inconclusive, failed), nothing "passed"; L1 in dBFS; L2 a channel each in volts
    with dBV and dBu; the full-scale output from the gain, with its volts and dBu; the clock offset; the device, format
    and what was said of the DAC as the run recorded them."""
    c, ctl, tmp = app
    res = _plant(c, ctl)
    ans, p = _page(c, ctl, tmp, res)
    assert ans["errors"] == []
    page = ans["html"]
    rows = _summary(page)
    assert _readable(page) == [], _readable(page)
    word = lambda r: re.match(r"^\W*(confirmed|failed|not checked|inconclusive)", r).group(1)      # noqa: E731
    assert [(n, word(r)) for n, f, r in rows[:4]] == [
        ("Stream continuity", "failed"), ("DAC runs at the rate sent", "confirmed"), ("Output level vs maker and past runs", "not checked"),
        ("Active word length (bit toggle)", "inconclusive")], rows
    assert "passed" not in page.lower()
    assert page.index("cs-summary") < page.index('class="cards')                  # (the summary first, then the cards)
    # (each path check that is not confirmed: its reason from its own figures, else its own first words, the standard's
    # L2 said as what it is on this page; a confirmed one says no why)
    for pth in PATHS:
        r = next(r for n, f, r in rows if n == {"rate": "DAC runs at the rate sent", "level": "Output level vs maker and past runs",
                                               "word length (toggle)": "Active word length (bit toggle)", "continuity": "Stream continuity"}[pth["name"]])
        if pth["word"] == "confirmed":
            assert r.strip().endswith("confirmed"), (pth, r)
        else:
            mine = pth["detail"].split(":")[0][:30].replace("L2", "the maximum output level")
            assert mine in r or len(r.split(None, 2)) > 2, (pth, r)
    by = _cards(page)
    dbu = lambda v: DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True)    # noqa: E731
    assert by["l1Dbfs"][0][1] == DT.num(L1, "dBFS")
    assert by["l2V"] == [("L", "1.99 V", [f"{DT.sig(20 * math.log10(L2), signed=True)} dBV · {dbu(L2)} dBu"]),
                         ("R", "2.00 V", [f"+6.02 dBV · {dbu(2.0)} dBu"])]       # (to the place of "1.99 V" beside it: app.figs)
    fs = 10 ** (GAIN / 20)
    assert by["#fullScale"][0] == ("L", DT.num(fs, "V"), [f"{DT.sig(GAIN, signed=True)} dBV · {dbu(fs)} dBu", "from the gain"])     # (this run doesn't hold the level its gain was read at)
    assert by["clockPpm"][0][1] == "−47.1 ppm"
    figs = {f["id"]: f for f in p["figures"]}
    assert figs["compressionFs"]["per"]["L"]["text"] == DT.num(COMP, "dB", signed=True)
    assert figs["#drift"]["per"]["LR"]["text"] == "−0.0031 ppm/s"
    assert "Sharp-filter DAC" in page and "PCM 48 kHz 24-bit" in page and "48.0 kHz" in page
    assert "DUT sample rate" in page and "On battery" in page and "230 V" in page
    assert ans["extra"] == ""                                                         # (nothing above the run on show)


def test_the_dac_page_draws_the_run_on_show_and_a_dash_with_its_reason_where_l1_is_only_a_bound(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"].update(l1Dbfs=None, l1UnderDbfs=-20.0, l2V=None, l2VByChannel={})
    res["dac"].update(l1Dbfs=None, l2V=None, paths=PATHS[:1])
    ans, p = _page(c, ctl, tmp, res)
    assert ans["errors"] == []
    page = html.unescape(ans["html"])
    assert [n for n, f, r in _summary(ans["html"])] == ["DAC runs at the rate sent"]   # (the run on show's own checks; its polarity said under them)
    assert "Polarity" in ans["html"] and "not measured by the DAC check" in ans["html"]
    by = _cards(ans["html"])
    assert _readable(ans["html"]) == [], _readable(ans["html"])
    assert by["l1Dbfs"] == [("Both", "< −20 dBFS", [])] and "under the ladder's lowest step" in page
    assert "l2V" not in by and "Maximum output level (not known while the maximum input level is not)" in page
    assert by["#fullScale"][0][2][0].startswith("+6.02 dBV")                   # from the gain the check read
    assert "As run r0009 played it" in page and "48.0 kHz" in page and "On battery" in page and "230 V" in page


def test_with_no_check_on_show_the_page_says_the_dac_as_set_now_and_why_nothing_is_known(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files"})
    ans = window_js(tmp, BODY_DAC, ctl.state(), c.schema())
    ex = html.unescape(ans["extra"])
    assert ans["errors"] == [] and ans["unreadable"] == []
    assert "The DAC, as set now" in ex and "no DAC check yet: Run on this page makes the DAC check" in ex
    assert "Maximum input level, used by the measurements" in ex and "— (not checked as set up now)" in ex
    assert "Not checked" in ex                                         # the state's words: run the DAC check


def test_the_navigator_lists_the_dac_page_under_hardware_and_the_others_under_measurements(app):
    c, ctl, tmp = app
    _plant(c, ctl)
    nav = window_js(tmp, BODY_DAC, ctl.state(), c.schema())["nav"]
    hw = nav[nav.index(">Hardware<"):nav.index(">Measurements<")]
    assert 'data-page="analyzer"' in hw and 'data-page="signal"' in hw and 'data-page="dac"' in hw
    assert "Sharp-filter DAC · PCM 48 kHz 24-bit" in hw
    meas = nav[nav.index(">Measurements<"):]
    for p in ("nmod", "oob", "lowlevel", "jtest", "impulse"):
        assert f'data-page="{p}"' in meas and f'data-page="{p}"' not in hw
    assert 'data-page="dac"' not in meas
    # with the analyzer's outputs, the DAC is not in use and says so
    c.set(dac={"source": "Analyzer outputs"})
    nav = window_js(tmp, BODY_DAC, ctl.state(), c.schema())["nav"]
    assert "Not in use · Generator chosen" in nav[nav.index(">Hardware<"):nav.index(">Measurements<")]


def _row_labels(h, name):
    return h.count(f'<span>{name}</span>')


def test_the_stepped_frequency_sweep_has_one_signal_source_row_with_four_choices(app):
    """docs/terminology.md rule 6: one Signal source. On the Stepped frequency sweep the project's source (dac.source) and
    the sweep's external source (tvf.source) are one row of four choices, each writing the two settings' own keys and
    values: External source writes tvf.source (and dac.source back to the analyzer's outputs where it was digital);
    the others write dac.source and put tvf.source back to the analyzer. The written patch is the one the button carries,
    and the row shows what the two settings make together."""
    c, ctl, tmp = app
    body = "QA.S.server.view.page = 'tvf'; return QA.panels('tvf');"
    btn = lambda h, v: re.search(r'<button type="button" data-set="(\w+\.source)" data-v="' + re.escape(v) + r'" data-patch="([^"]*)" class="(on)?"', h)
    c.set(dac={"source": "Analyzer outputs"}, tvf={"source": "The analyzer"})
    h = window_js(tmp, body, ctl.state(), c.schema())
    assert _row_labels(h, "Signal source") == 1, h.count("Signal source")
    # (every choice carries both keys, its own values, the one made too: whether a press sends them is judged by what was asked
    # for last, main.js pressChoice)
    want = {"Analyzer outputs": ("dac.source", {"dac": {"source": "Analyzer outputs"}, "tvf": {"source": "The analyzer"}}), "Audio device": ("dac.source", {"dac": {"source": "Audio device"}, "tvf": {"source": "The analyzer"}}),
            "Test files": ("dac.source", {"dac": {"source": "Test files"}, "tvf": {"source": "The analyzer"}}),
            "Outside source": ("tvf.source", {"dac": {"source": "Analyzer outputs"}, "tvf": {"source": "Outside source"}})}
    for v, (gk, patch) in want.items():
        m = btn(h, v)
        assert m and m.group(1) == gk and json.loads(html.unescape(m.group(2))) == patch, (v, m and m.groups())
    assert btn(h, "Analyzer outputs").group(3) == "on" and not btn(h, "Outside source").group(3)
    # each patch, applied as the window sends it, gives the choice pressed; the external source writes back to the generator
    for v, (gk, patch) in want.items():
        c.set(dac={"source": "Analyzer outputs"}, tvf={"source": "The analyzer"})
        c.set(**patch)
        h = window_js(tmp, body, ctl.state(), c.schema())
        assert btn(h, v).group(3) == "on" and sum(1 for x in want if btn(h, x).group(3)) == 1, v
        assert _row_labels(h, "Signal source") == 1, v
    # from a digital source: External source puts dac.source back to the analyzer's outputs, the generator the sweep's own back
    c.set(dac={"source": "Test files"}, tvf={"source": "Outside source"})
    h = window_js(tmp, body, ctl.state(), c.schema())
    assert btn(h, "Test files").group(3) == "on"                     # (a DAC run reads no tvf.source: shown as the route it takes)
    assert json.loads(html.unescape(btn(h, "Outside source").group(2))) == {"dac": {"source": "Analyzer outputs"}, "tvf": {"source": "Outside source"}}
    assert json.loads(html.unescape(btn(h, "Analyzer outputs").group(2))) == {"dac": {"source": "Analyzer outputs"}, "tvf": {"source": "The analyzer"}}


def _pair(was_dac, was_tvf):
    return {"run": [{"group": "dac", "key": "source", "label": "Signal source", "was": was_dac, "recorded": True, "used": True},
                    {"group": "tvf", "key": "source", "label": "Signal source", "was": was_tvf, "recorded": True, "used": True}],
            "applied": []}


def test_the_source_row_says_and_puts_back_both_keys_as_the_run_on_show_had_them(app):
    """An External source run on show, the row switched to File playback: the app lists both keys (the sweep's own as well,
    though a digital run reads none of it), the column counts one change, the row says the run's External source, and
    its Undo puts back both in one change (put back alone, dac.source would land on the generator, which plays)."""
    c, ctl, tmp = app
    snap = ST.defaults()
    snap["dac"]["source"], snap["tvf"]["source"] = "Analyzer outputs", "Outside source"
    now = ST.defaults()
    now["dac"]["source"], now["tvf"]["source"] = "Test files", "The analyzer"
    ch = ST.changes("tvf", now, snap)
    assert {(i["group"], i["key"], i["was"]) for i in ch["run"]} >= {("dac", "source", "Analyzer outputs"), ("tvf", "source", "Outside source")}
    c.set(dac={"source": "Test files"}, tvf={"source": "The analyzer"})
    state = ctl.state()
    state["changes"] = dict(state.get("changes") or {}, tvf=_pair("Analyzer outputs", "Outside source"))
    terms = (ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8")       # (the list of names, as the window loads it)
    h = window_js(tmp, "QA.setTerms(" + terms + "); QA.S.server.view.page = 'tvf'; return QA.panels('tvf');", state, c.schema())
    row = h[h.index("<!--source-row-->"):h.index("<!--/source-row-->")]
    assert 'data-chg="dac.source"' in row and 'data-chg="tvf.source"' not in h and "<span hidden" not in row
    assert "External source</b> → next run <b class=\"num\">File playback" in row, row
    m = re.search(r'data-act="set-many" data-patch="([^"]*)"', row)
    assert m and json.loads(html.unescape(m.group(1))) == {"dac": {"source": "Analyzer outputs"}, "tvf": {"source": "Outside source"}}
    assert "1 setting changed" in h and "2 settings changed" not in h
    # every choice sends both keys, so two quick clicks never leave half of one
    for v in ("Analyzer outputs", "Audio device", "Outside source"):
        b = re.search(r'data-v="' + v + r'" data-patch="([^"]*)"', row)
        assert set(json.loads(html.unescape(b.group(1)))) == {"dac", "tvf"}, v
    assert 'data-act="panel-defaults"' not in h[:h.index('data-panel="stepped"')]          # (no Defaults for the row's panel)


def test_a_digital_source_with_the_sweep_s_external_source_left_runs_and_is_read_as_the_dac_route(app):
    c, ctl, tmp = app
    snap = ST.defaults()
    snap["dac"]["source"], snap["tvf"]["source"] = "Test files", "Outside source"
    now = json.loads(json.dumps(snap))
    now["tvf"]["start"] = 30.0
    assert ("tvf", "start") in {(i["group"], i["key"]) for i in ST.changes("tvf", now, snap)["run"]}   # a DAC run reads it
    c.set(dac={"source": "Test files"}, tvf={"source": "Outside source"})
    ans = window_js(tmp, "return { est: QA.estimate('tvf'), listen: +QA.settings().tvf.listen, plays: QA.toneUnder('tvf', QA.settings()), listens: QA.tvfListens(QA.settings()) };",
                    ctl.state(), c.schema())
    assert ans["listens"] is False and ans["est"] != ans["listen"], ans


def test_a_late_reply_is_not_drawn_over_a_later_choice(app):
    """Two quick clicks, Audio device then External source, the first reply coming last: the settings shown are the
    second choice's, whole."""
    c, ctl, tmp = app
    ans = window_js_async(tmp, """
      const base = QA.S.server.settings, mk = (src, tv) => ({ settings: Object.assign({}, base, { dac: Object.assign({}, base.dac, { source: src }), tvf: Object.assign({}, base.tvf, { source: tv }) }), changes: {} });
      let first;
      QA.patch = (p, b) => (b.tvf.source === 'Outside source' ? Promise.resolve(mk('Analyzer outputs', 'Outside source')) : new Promise((r) => { first = r; }));
      const one = QA.setMany({ dac: { source: 'Audio device' }, tvf: { source: 'The analyzer' } });
      await QA.setMany({ dac: { source: 'Analyzer outputs' }, tvf: { source: 'Outside source' } });
      first(mk('Audio device', 'The analyzer')); await one;
      done([QA.S.server.settings.dac.source, QA.S.server.settings.tvf.source]);""", ctl.state(), c.schema())
    assert ans == ["Analyzer outputs", "Outside source"], ans


def test_a_refusal_of_the_two_key_change_is_said_under_the_row_by_label_never_by_key(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Analyzer outputs"}, tvf={"source": "The analyzer"})
    ans = window_js_async(tmp, """
      QA.patch = () => Promise.reject(new Error('tvf.stop: below 9800 Hz at this sample rate'));
      await QA.setMany({ dac: { source: 'Test files' }, tvf: { source: 'The analyzer' } });
      QA.S.server.view.page = 'tvf';
      done({ err: QA.S.ui.fieldErr['dac.source'], toast: QA.toastLog.slice(-1)[0], row: QA.panels('tvf') });""", ctl.state(), c.schema())
    assert ans["err"] and "tvf.stop" not in ans["err"]["text"] and "Stop frequency: below 9800 Hz" in ans["err"]["text"], ans["err"]
    assert "tvf.stop" not in ans["toast"]
    row = ans["row"][ans["row"].index("<!--source-row-->"):ans["row"].index("<!--/source-row-->")]
    assert 'class="hint bad' in row and "Stop frequency: below 9800 Hz" in re.sub(r"</?span[^>]*>", "", html.unescape(row))


def test_a_count_or_a_list_of_one_s_own_sits_inside_its_row_with_no_second_label(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Analyzer outputs"}, tvf={"pts": "N", "count": 20}, tvl={"plan": "Custom"})
    ans = window_js(tmp, "var o = {}; ['tvf', 'tvl'].forEach(function (p) { QA.S.server.view.page = p; o[p] = QA.panels(p); }); return o;",
                    ctl.state(), c.schema())
    assert _row_labels(ans["tvf"], "Sweep points") == 1 and 'data-set="tvf.count"' in ans["tvf"]
    row = ans["tvf"][ans["tvf"].index("<span>Sweep points</span>"):]
    assert row.index('data-set="tvf.count"') < re.search(r'<div class="row[" ]', row).start()     # (inside the row, before the next)
    assert _row_labels(ans["tvl"], "Sweep levels") == 1 and 'data-set="tvl.list"' in ans["tvl"] and 'aria-label="Level list"' in ans["tvl"]
    row = ans["tvl"][ans["tvl"].index("<span>Sweep levels</span>"):]
    assert row.index('data-set="tvl.list"') < re.search(r'<div class="row[" ]', row).start()


def test_signal_from_is_on_every_page_a_dac_can_play_and_on_no_other(app):
    c, ctl, tmp = app
    pages = list(ST.MEASUREMENTS)
    body = "var out = {}; " + json.dumps(pages) + ".forEach(function (p) { QA.S.server.view.page = p; out[p] = QA.panels(p); }); return out;"
    ans = window_js(tmp, body, ctl.state(), c.schema())
    for p in pages:
        has = 'data-set="dac.source"' in ans[p]
        assert has is (p in ST.DAC_CAPABLE or p in ST.DAC_ONLY), p
    assert 'data-set="dac.source"' in ans["thd"] and 'data-set="dac.source"' not in ans["zout"]
    assert ans["thd"].index('data-set="dac.source"') < ans["thd"].index('data-set="thd.')       # first, before the page's own
    # with a digital source, the format played in a line and the way to the DAC page; the audio device as a choice
    c.set(dac={"source": "Audio device"})
    ans = window_js(tmp, body, ctl.state(), c.schema())
    # the format alone: each page plays its own levels, so none is given here
    assert "PCM 48 kHz 24-bit<" in ans["thd"] and "24-bit at " not in ans["thd"] and 'data-act="nav" data-page="dac"' in ans["thd"]
    assert 'data-set="dac.device"' in ans["thd"] and "Sharp-filter DAC" in ans["thd"] and "DSD-capable DAC" in ans["thd"]
    assert "Uses Sweep points" in ans["tvf"] and "Uses Measurement duration and Logging interval from this page." in ans["trend"]
    # a DAC-only page with the analyzer's outputs asks for a digital source
    c.set(dac={"source": "Analyzer outputs"})
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert "⚠ This page measures a DAC from digital signals: choose Audio device or File playback." in ans["nmod"] and "measures a DAC from digital" not in ans["thd"]
    for p in ("nmod", "oob", "lowlevel"):
        assert f'data-set="{p}.what"' in ans[p]
    assert 'data-set="jtest.bits"' in ans["jtest"]


def test_the_dsd_transport_is_a_row_for_an_audio_device_alone(app):
    """With File playback the player of the files decides how the DSD travels: no row offers "DoP" beside the line that
    says so, on the DAC page or in a step of a sequence."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": "sim-dsd", "format": "DSD"})
    ans = window_js(tmp, """
      var S = QA.S.server.settings, out = {};
      var step = function (m) { QA.creator.open({}); var d = QA.S.ui.creator.draft; d.steps[0].meas = m; d.steps[0].settings = { dac: { transport: 'DoP' } };
        var v = QA.creator.view(); QA.creator.close(); return v; };
      var all = function () { return { dac: QA.panels('dac'), check: step('dac'), thd: step('thd') }; };
      out.device = all(); S.dac.source = 'Test files'; out.files = all(); S.dac.player = 'I play them'; out.person = all();
      return out;""", ctl.state(), c.schema())
    for page in ("dac", "check", "thd"):
        dev, files, person = (html.unescape(ans[k][page]) for k in ("device", "files", "person"))
        for text in (dev, files, person):
            assert 'data-set="dac.dsdRate"' in text, page
        assert "DSD transport" in dev and 'data-set="dac.transport"' in dev, page
        for text in (files, person):
            assert "DSD transport" not in text and 'data-set="dac.transport"' not in text and "dac_transport" not in text, page
            assert "The player decides how the DSD reaches the DAC" in text, page


def test_that_this_computer_plays_pcm_only_is_said_where_it_is_true(app):
    """The demo's simulated player plays DSD files too, through a simulated DAC that takes DSD."""
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer", "format": "DSD"})
    st = ctl.state()
    assert st["dac"]["computerPlays"] == "simulated"
    said = window_js(tmp, """
      var out = {}, d = QA.S.server.dac;
      ['simulated', 'device', 'system', 'failed'].forEach(function (x) { d.computerPlays = x; out[x] = /plays PCM only/.test(QA.panels('dac')); });
      return out;""", st, c.schema())
    assert said == {"simulated": False, "device": True, "system": True, "failed": True}


def test_the_dac_panel_shows_dsd_rows_only_for_dsd_and_greys_384_khz_until_the_app_allows_it(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": "sim-dsd"})
    st = ctl.state()
    assert st["capture384Available"] is False
    body = """
      var S = QA.S.server.settings, out = {};
      out.pcm = QA.panels('dac');
      S.dac.format = 'DSD'; out.dsd = QA.panels('dac');
      S.dac.format = 'PCM'; QA.S.server.capture384Available = true; QA.S.server.capture384 = { available: true, case: 'passed', words: 'Both parts passed by 16 Dec 2026' }; out.can384 = QA.panels('dac');
      S.dac.device = 'sim-slow-filter'; out.slow = QA.panels('dac');
      return out;"""
    ans = window_js(tmp, body, st, c.schema())
    dsd_rows = ('dac.dsdRate', 'dac.transport', 'dac.dsdFile', 'dac.profile', 'dac.modDither')
    pcm_rows = ('dac.rate', 'dac.bits', 'dac.dither', 'dac.zero')
    for k in dsd_rows:
        assert f'data-set="{k}"' not in ans["pcm"] and f'data-set="{k}"' in ans["dsd"], k
    for k in pcm_rows:
        assert f'data-set="{k}"' in ans["pcm"] and f'data-set="{k}"' not in ans["dsd"], k
    # every other field of the dac group has its row on the DAC page (view is the graph's; who plays the files is
    # shown with test files alone, below)
    for k in ST.SCHEMA["dac"]:
        if "dac." + k not in dsd_rows + pcm_rows + ("dac.view", "dac.player", "dac.conversion", "dac.shows"):   # (dac.shows: an earlier version's one field, a line under DUT firmware)
            assert f'data-set="dac.{k}"' in ans["pcm"], k
    # 384 kHz: there, greyed out with why, not to be had; offered once the analyzer's own check has passed
    assert 'data-off="384000"' in ans["pcm"] and 'data-set="dac.capture" data-v="384000"' not in ans["pcm"]
    assert "Not checked on this analyzer: see the Analyzer page’s 384 kHz check." in html.unescape(ans["pcm"])
    assert 'data-set="dac.capture" data-v="384000"' in ans["can384"] and 'data-off="384000"' not in ans["can384"]
    # the device's own rates: one it doesn't list is there greyed out (the slow-filter DAC tops out at 192 kHz)
    assert re.search(r'<option value="384000" disabled>384 kHz \(not offered by Slow-filter DAC with volume control\)', ans["slow"])
    assert re.search(r'<option value="192000">192 kHz</option>', ans["slow"])
    # the DSD-capable DAC offers PCM to 384 kHz: every rate it lists is offered, the two above it are greyed out
    assert re.search(r'<option value="384000">384 kHz</option>', ans["pcm"])
    assert re.findall(r'\(not offered by ([^)]*)\)', ans["pcm"]) == ["DSD-capable DAC"] * 2
    assert re.search(r'<option value="768000" disabled>768 kHz \(not offered by DSD-capable DAC\)', ans["pcm"])
    assert re.search(r'<option value="48000" selected>48 kHz</option>', ans["pcm"])


def test_who_plays_the_files_is_a_row_with_test_files_alone(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files"})
    st = ctl.state()
    body = """
      var S = QA.S.server.settings, out = {};
      out.files = QA.panels('dac');
      S.dac.player = 'I play them'; out.person = QA.panels('dac');
      S.dac.player = 'This computer'; S.dac.source = 'Audio device'; out.device = QA.panels('dac');
      return out;"""
    ans = window_js(tmp, body, st, c.schema())
    files = html.unescape(ans["files"])
    assert 'data-set="dac.player" data-v="This computer"' in ans["files"]
    assert 'data-set="dac.player" data-v="I play them"' in ans["files"]
    assert "do not take effect" not in files
    lines = next(x["lines"] for x in json.loads((ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))["choiceLines"] if "dac.player" in x["of"])
    assert lines == {"This computer": "This computer plays each file automatically.", "I play them": "You play each file when asked, on any player."}
    assert 'data-set="dac.player"' not in ans["device"]


def test_the_level_hint_puts_volts_and_dbu_beside_dbfs_from_the_last_check(app):
    c, ctl, tmp = app
    _plant(c, ctl, level=-1.0)
    ans = window_js(tmp, "return QA.panels('dac');", ctl.state(), c.schema())
    plain = lambda h: html.unescape(re.sub(r"<[^>]+>", "", h)).replace("\u00a0", " ")      # noqa: E731
    v = L2 * 10 ** (-L1 / 20) * 10 ** (-1.0 / 20)
    want = "%s V RMS (%s dBu) at the DAC output"
    of = lambda v: want % (DT.sig(v), DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True))      # noqa: E731
    assert of(v) not in plain(ans)          # L2 raised by L1 is not the gain the check measured [design 9.1]
    v = 10 ** (GAIN / 20) * 10 ** (-1.0 / 20)
    assert of(v) in plain(ans)
    assert f"Measured {DT.sig(10 ** (GAIN / 20))} V in the last check" in plain(window_js(tmp, "QA.S.server.settings.dac.fullScaleV = 2; return QA.panels('dac');", ctl.state(), c.schema()))


def test_the_window_s_figures_are_written_as_the_dac_package_writes_them(app):
    c, ctl, tmp = app
    xs = [-0.5, 1.99, -47.1, -0.0031, 123456.0, 6.0, 0.000000412, 999.6, -0.99996, 0.0, 2.10847,
          # exact binary ties, which Python rounds to even and toPrecision up; and near-ties that are not ties
          100.5, 1.125, 10.25, 230.5, -100.5, 1005.0, 0.0125, 999.5, 9.995, 2.675, 6.025, 1004.5, 0.15, 1.0e-12, 3.0e20]
    ans = window_js(tmp, "return [" + ",".join(json.dumps(x) for x in xs) + "].map(function (x) { return [QA.sig(x), QA.sig(x, 3, true)]; });",
                    ctl.state(), c.schema())
    assert ans == [[DT.sig(x), DT.sig(x, signed=True) if x else "0"] for x in xs]


def test_the_recipe_sheet_takes_which_steps_listen_from_the_run_s_own_walk(app):
    """The steps that play nothing are the app's answer for the run about to start (GET /hookup's `recipe`), worked out as the
    run sets each step up: never a copy of the rule in the window, nor the pages' settings, which no step reads."""
    c, ctl, tmp = app
    st = ctl.state()
    assert "noise" in st["dac"]["silent"] and "thd" not in st["dac"]["silent"]
    assert "const SILENT" not in (ROOT / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    save = lambda name, *ms: c.save_recipe({"name": name, "steps": [{"meas": m} for m in ms]})["id"]      # noqa: E731
    says = lambda rid: recipe_plays(tmp, ctl, c.schema(), rid)      # noqa: E731
    both, one, none = save("Both play", "imd", "tvl"), save("One listens", "noise", "tvl"), save("None plays", "noise", "pop")
    assert "plays nothing" not in says(both) and "No step plays a tone" not in says(both)
    assert "Step 1 plays nothing: it listens. The first tone plays in step 2." in says(one)
    assert "No step plays a tone. Every step only listens." in says(none)
    # a digital source: the app's own list then names the pages a DAC plays, and the sheet follows it
    c.set(dac={"source": "Audio device"})
    st = ctl.state()
    assert set(ST.DAC_CAPABLE) <= set(st["dac"]["silent"])
    assert "Every step plays through the DAC" in says(both) and "Every step only listens" not in says(both)


def test_the_hookup_for_a_digital_source_shows_the_dac_and_the_analyzer_s_outputs_unconnected(app):
    c, ctl, tmp = app
    body = """
      QA.S.server.view.page = 'thd';
      var g = QA.guide(), hook = g.slice(g.indexOf('>Hookup<'), g.indexOf('>Steps<'));
      QA.S.ui.sheet = { meas: 'thd', action: 'check', checks: [], key: '' };
      return { hook: hook, sheet: QA.pages.sheet() };"""
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert "OUT L" in ans["hook"] and "DAC" not in ans["hook"]          # the analyzer's outputs play, as ever
    assert "QA403 outputs" in ans["sheet"] and "leave unconnected" not in ans["sheet"]
    c.set(dac={"source": "Audio device", "device": DEVICE})
    hk = c.hookup()
    assert hk.get("dac") is True
    ans = window_js(tmp, body, ctl.state(), c.schema())
    # the guide draws what the sheet draws: the app's own description of the hookup (hookup.drawing), the whole chain
    hook = html.unescape(ans["hook"])
    across = hook[hook.index('<svg class="hk-across"'):hook.index("</svg>")]
    words = [html.unescape(t) for t in re.findall(r">([^<>]+)</text>", across)]
    assert words[:4] == ["This computer", "plays the codes", "Sharp-filter DAC", "unbalanced outputs"], words
    ins = "IN L−" if c.settings()["path"]["mode"] == "Balanced" else "IN L− · 50 Ω cap"      # the inputs as Signal path has them
    bal = c.settings()["path"]["mode"] == "Balanced"           # an unbalanced DAC into balanced inputs: centre and shield apart
    assert "digital" in words and ("OUT L centre" if bal else "OUT L") in words and "IN L+" in words and ins in words
    assert words[-2:] == ["QA403 outputs", "OUT L±, R±: leave unconnected"]
    assert "OUT L+" not in words and "nothing in a DAC measurement" in hook
    sheet = html.unescape(ans["sheet"])
    assert "leave unconnected" in sheet and "Sharp-filter DAC" in sheet
    assert "The DAC plays this measurement’s signals, by Audio device." in sheet
    # test files: the DAC is still what is drawn, fed by this computer (dac.player's default), or from files the person
    # plays
    c.set(dac={"source": "Test files"})
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ">This computer<" in ans["hook"] and ">plays the test signals<" in ans["hook"] and "leave unconnected" in ans["hook"]
    c.set(dac={"source": "Test files", "player": "I play them"})
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ">Your player<" in ans["hook"] and ">digital<" in ans["hook"] and "leave unconnected" in ans["hook"]
    assert "file" not in ans["hook"].split("</svg>")[0].lower()           # the drawing names no file


def test_a_digital_run_on_show_is_named_by_its_format_on_every_page_a_dac_can_play(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": DEVICE})
    res = _generic()
    body = ("var res = " + json.dumps(res) + ", out = {}; QA.errors.length = 0;"
            + json.dumps(list(ST.DAC_CAPABLE)) + ".forEach(function (p) { QA.S.results[p] = { runId: 'r0001', results: res };"
            " out[p] = { line: QA.pages.runLine(p) }; });"
            " QA.S.server.view.page = 'tvf'; out._chain = QA.pages.nextRun('tvf'); out._errors = QA.errors.slice(); return out;")
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ans.pop("_errors") == []
    chain = re.sub(r"<[^>]+>", "", html.unescape(ans.pop("_chain")))       # (the box's words, as read)
    assert "Audio device, Sharp-filter DACPCM 48 kHz 24-bit" in chain and "acquisitions of 1.4 s or longer at 192 kHz" in chain and "OUT L" not in chain
    assert "the DAC’s unbalanced outputs" in chain and "its unbalanced" not in chain
    for p, a in ans.items():
        assert "PCM 48 kHz 24-bit, Audio device, Sharp-filter DAC" in a["line"], (p, a["line"])
        assert "listen only" not in a["line"]


def test_every_guide_topic_the_dac_pieces_name_is_in_the_guide(app):
    """Each (i) on the DAC page, its panels and the 'Signal from' rows opens a topic help.json has."""
    from test_window_js import HELP
    c, ctl, tmp = app
    _plant(c, ctl)
    c.set(dac={"format": "DSD", "device": "sim-dsd"})
    body = ("var out = [QA.pages.extra('dac')]; ['dac', 'nmod', 'oob', 'lowlevel', 'jtest', 'impulse', 'thd', 'tvf'].forEach(function (p) {"
            " QA.S.server.view.page = p; out.push(QA.panels(p)); }); QA.S.server.settings.dac.format = 'PCM'; out.push(QA.panels('dac')); return out.join('');")
    out = window_js(tmp, body, ctl.state(), c.schema())
    topics = set(re.findall(r'data-topic="([^"]+)"', out))
    assert {"dac_source", "dac_device", "dac_format", "dac_dsd_rate", "dac_rate", "dac_capture", "dac_answers", "nmod_what", "jtest_bits", "impulse_window", "impulse_levels"} <= topics
    assert sorted(t for t in topics if t not in HELP["topics"]) == []


def test_welcome_and_project_offer_a_dac_recipe_through_the_recipe_list(app):
    """'What are you testing?' lists every built-in recipe the app gives [design 12.7]: a DAC recipe the app lists is
    offered on the welcome screen and the Project page alike, with nothing in the window naming its id [design 12.5]."""
    c, ctl, tmp = app
    st = ctl.state()
    st["recipes"] = list(st.get("recipes") or []) + [{"id": "dac-example", "kind": "builtin", "name": "DAC: an example", "steps": [{"meas": "dac"}]}]
    ans = window_js(tmp, "return { welcome: QA.pages.welcome(), project: QA.panels('session') };", st, c.schema())
    for where in ("welcome", "project"):
        assert re.search(r'<option value="dac-example"[^>]*>DAC: an example</option>', ans[where]), where
    js = "".join((ROOT / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in ("core.js", "pages.js", "panels.js"))
    assert not re.search(r"'dac-(aes17|quick|posting|dsd)'", js)          # no recipe id written into the window


# -- the silent list and a recipe step's own source [design 12.4, 12.5] ------------------------------------------------
def test_the_window_takes_whether_a_page_plays_from_the_state_s_silent_list_and_nowhere_else(app):
    """[design 12.4]: the window's list of silent measurements and the engine's come from one place. Planted: a trend
    that only listens and a tvf fed by an outside source, under which pop, wf, trend and tvf play nothing."""
    c, ctl, tmp = app
    c.set(trend={"signal": "Listen"}, tvf={"source": "Outside source"})
    st = ctl.state()
    silent = st["dac"]["silent"]
    assert {"noise", "pop", "wf", "trend", "tvf"} <= set(silent) and "thd" not in silent
    body = ("var out = {}; " + json.dumps(list(ST.MEASUREMENTS)) + ".forEach(function (m) { out[m] = QA.needsTone(m); });"
            " QA.S.server.view.page = 'pop'; out._pop = QA.pages.nextRun('pop'); QA.S.server.view.page = 'trend'; out._trend = QA.pages.nextRun('trend');"
            " QA.S.ui.sheet = { meas: 'trend', action: 'check', checks: [], key: '' }; out._sheet = QA.pages.sheet(); return out;")
    ans = window_js(tmp, body, st, c.schema())
    for m in ST.MEASUREMENTS:
        assert ans[m] is (m not in silent), m
    for k in ("_pop", "_trend"):
        chain = html.unescape(ans[k])
        assert "Nothing played" in chain and "OUT L" not in chain, (k, chain)
    assert "plays nothing: it listens" in html.unescape(ans["_sheet"])
    # the window's own copy of engine.needs_tone (for a recipe step's own settings, or a state with no dac block) agrees
    # with the engine's over every measurement and every choice that decides it
    base = ctl.settings
    grid = []
    for wave in ST.SCHEMA["thd"]["wave"].choices:
        for sig in ST.SCHEMA["trend"]["signal"].choices:
            for wf in ST.SCHEMA["wf"]["source"].choices:
                for tvf in ST.SCHEMA["tvf"]["source"].choices:
                    for src in ST.SCHEMA["dac"]["source"].choices:
                        s = json.loads(json.dumps(base))
                        s["thd"]["wave"], s["trend"]["signal"], s["wf"]["source"], s["tvf"]["source"], s["dac"]["source"] = wave, sig, wf, tvf, src
                        grid.append(s)
    body = ("var ms = " + json.dumps(list(ST.MEASUREMENTS)) + "; return " + json.dumps(grid)
            + ".map(function (s) { return ms.map(function (m) { return QA.toneUnder(m, s); }); });")
    got = window_js(tmp, body, st, c.schema())
    want = [[E.needs_tone(m, s) for m in ST.MEASUREMENTS] for s in grid]
    assert got == want
    # with no dac block in the state, the window falls back on that copy
    ans = window_js(tmp, "delete QA.S.server.dac; return " + json.dumps(list(ST.MEASUREMENTS)) + ".map(QA.needsTone);", st, c.schema())
    assert ans == [m not in silent for m in ST.MEASUREMENTS]


def test_a_recipe_step_plays_by_its_own_settings_and_the_app_s_defaults(app):
    """[design 12.5]: a step may set its own group and the dac group; every other setting of its measurement is at the app's
    default, whatever the page holds (0.57.0). With the project's tvf fed from outside and its trend only listening, a step
    that says neither plays. The Signal source that a step sets stays for the steps after it."""
    c, ctl, tmp = app
    c.set(trend={"signal": "Listen"}, tvf={"source": "Outside source"})
    recipes = {
        "own": [{"meas": "tvf", "settings": {"tvf": {"source": "Outside source"}}}, {"meas": "trend", "settings": {"trend": {"signal": "Tone"}}}],
        "project": [{"meas": "tvf"}, {"meas": "trend"}],
        "stays": [{"meas": "trend", "settings": {"trend": {"signal": "Listen"}}}, {"meas": "trend"}],    # (its own page's: not kept)
        "level": [{"meas": "tvf", "settings": {"tvf": {"level": -10}}}],
        "dac": [{"meas": "thd", "settings": {"dac": {"source": "Audio device"}}}, {"meas": "imd"}],   # a DAC plays both
    }
    want = {"own": ["nothing", "analyzer"], "project": ["analyzer"] * 2, "stays": ["nothing", "analyzer"], "level": ["analyzer"], "dac": ["dac"] * 2}
    words = {}
    for name, steps in recipes.items():
        rid = c.save_recipe({"name": f"Said {name}", "steps": steps})["id"]
        assert [x["plays"] for x in c.hookup(recipe=rid)["recipe"]["steps"]] == want[name], name
        words[name] = recipe_plays(tmp, ctl, c.schema(), rid)
    assert "No step plays a tone" not in words["project"] and "listens" not in words["project"]
    assert "Step 1 plays nothing: it listens. The first tone plays in step 2." in words["own"]
    assert "Every step plays through the DAC" in words["dac"]


def test_the_dsd_modulator_s_profiles_are_shown_with_their_own_figures(app):
    """[design 12.2, 5.5]: a profile's own figures are shown beside the choice, as dac.dsd.profiles has them for the DSD
    rate set."""
    from dac.dsd import profiles as PR
    c, ctl, tmp = app
    for rate in (2822400, 5644800):
        c.set(dac={"source": "Audio device", "device": "sim-dsd", "format": "DSD", "dsdRate": rate, "profile": "High level"})
        st = ctl.state()
        q, h = PR.profile("quiet", rate), PR.profile("high-level", rate)
        assert [(p["choice"], p["highestDbSacd"], p["snrDb"]) for p in st["dac"]["profiles"]] == [
            ("Quiet", q.highest_db_sacd, q.snr_db), ("High level", h.highest_db_sacd, h.snr_db)]
        panels = html.unescape(window_js(tmp, "return QA.panels('dac');", st, c.schema()))
        for name, p in (("High level", h), ("Quiet", q)):                         # the one chosen, by its own figures
            shown = panels if name == "High level" else html.unescape(window_js(tmp, "QA.S.server.settings.dac.profile = 'Quiet'; return QA.panels('dac');", st, c.schema()))
            want = f"Up to {DT.sig(p.highest_db_sacd, signed=True)} dB SA-CD · {DT.sig(p.snr_db)} dB SNR"
            assert want in re.sub(r"<[^>]+>", "", shown).replace("\u00a0", " "), (rate, name)
    assert q.highest_db_sacd != PR.profile("quiet", 2822400).highest_db_sacd    # the figures follow the rate


def test_a_dsd_check_is_shown_in_db_sacd_with_its_output_at_0_db_sacd(app):
    """[design 9.2, 12.7]: for a DSD format the highest usable level is in dB SA-CD, and the output at 0 dB SA-CD (the
    DSD reference output) has its own card, in volts with dBV and dBu; nothing is labelled dBFS or L1."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": "sim-dsd", "format": "DSD"})
    res = _generic()
    with ctl.lock:
        dev, fmt = ctl._dac_ident(ctl.settings)
    assert fmt.startswith("DSD64")
    res["dac"].update(device={"id": dev, "name": "DSD-capable DAC", "transport": "usb"}, format=fmt, l1Dbfs=None, l2V=1.4,
                      l1DbSacd=2.5, sacdV=1.0)
    res["dac"]["record"].update(format="DSD", l1Dbfs=None, l2V=1.4, l2VByChannel={}, l1DbSacd=2.5, sacdV=1.0)
    ans, p = _page(c, ctl, tmp, res)
    assert ans["errors"] == []
    by = _cards(ans["html"])
    dbu = lambda v: DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True)    # noqa: E731
    assert by["#l1sacd"] == [("Both", "+2.5 dB SA-CD", [])]
    assert by["sacdV"] == [("Both", "1 V", [f"0 dBV · {dbu(1.0)} dBu"])]
    page = html.unescape(ans["html"])
    # (the PCM name and unit nowhere: a DSD run's is Maximum input level (DSD), in dB SA-CD, since 0.26.0)
    assert "Maximum input level" not in re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", page)).replace("Maximum input level (DSD)", "") and "dBFS: RMS" not in page
    assert next(f for f in p["figures"] if f["id"] == "#l2dsd")["per"]["LR"]["text"] == "1.4 V"   # its output at the highest level
    # no sacdV: the output at 0 dB SA-CD from the DSD-to-PCM offset and the output at full scale, and said so
    res["dac"].pop("sacdV")
    res["dac"]["record"].pop("sacdV")
    by = _cards(_page(c, ctl, tmp, res)[0]["html"])
    v = 10 ** (GAIN / 20) * 10 ** (-6.02 / 20)
    assert by["sacdV"][0][1] == DT.num(v, "V") and "from the DSD-to-PCM offset and the output at full scale" in by["sacdV"][0][2]
    # a PCM page has no such card
    c.set(dac={"format": "PCM", "device": DEVICE})
    assert 'data-fig="sacdV"' not in _page(c, ctl, tmp, _generic())[0]["html"]


def test_a_dsd_highest_usable_level_comes_from_the_level_sweep_for_this_device_and_format(app):
    """[design 9.2, 10.3 S2]: the DSD check plays nothing above 0 dB SA-CD (app.dacanalyse runs S2 in the level sweep,
    tvl, not in the check), so GET /state's dac.l1DbSacd is the latest run's that read one for the device and DSD format
    in force: never another device's or another DSD rate's, never a bound (null in the record), and a dac run's own
    first."""
    from app import dacanalyse as DA
    assert "dsd.s2_highest" not in DA.PROCEDURES["dac/dsd"] and "dsd.s2_highest" in DA.PROCEDURES["tvl/dsd"]
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": "sim-dsd", "format": "DSD"})
    with ctl.lock:
        dev, fmt = ctl._dac_ident(ctl.settings)
    assert fmt.startswith("DSD64")
    chk = _generic()                                 # a DSD check as a real one keeps it: S1's sacdV, no l1DbSacd
    chk["dac"].update(device={"id": dev, "name": "DSD-capable DAC", "transport": "usb"}, format=fmt, l1Dbfs=None, l2V=None)
    chk["dac"]["record"].update(format="DSD", l1Dbfs=None, l2V=None, l2VByChannel={}, sacdV=1.25)

    def keep(meas, device, words, hi, res=None):
        res = res or {"generic": meas, "summary": "", "checks": [], "channels": {}, "graph": {"views": {}},
                      "dac": {"device": {"id": device, "name": "A DAC", "transport": "usb"}, "format": words,
                              "record": {"format": "DSD", "l1DbSacd": hi, "l1DbSacdByChannel": {"L": hi, "R": None}}}}
        with ctl.lock:
            return ctl.session.add_run(meas, ctl.settings, E.Raw(meas, 192000, {}), res, None)["id"]

    keep("dac", dev, fmt, None, chk)
    st = ctl.state()["dac"]
    assert st["l1DbSacd"] is None and st["l1DbSacdRunId"] is None and st["sacdV"] == 1.25
    sweep = keep("tvl", dev, fmt, 2.4)
    keep("tvl", "sim-another", fmt, 1.0)                                       # another DAC
    keep("tvl", dev, fmt.replace("DSD64 (2.8224", "DSD128 (5.6448"), 0.5)    # this DAC at another DSD rate
    keep("tvl", dev, fmt, None)                                                # only a bound: null in the record
    st = ctl.state()["dac"]
    assert st["l1DbSacd"] == 2.4 and st["l1DbSacdRunId"] == sweep
    # (the page, the check on show: what a later run takes now beside the run's own, the sweep's highest level)
    page = html.unescape(_page(c, ctl, tmp, chk, rid="r0001")[0]["html"])
    assert "Maximum input level (DSD), used by the measurements" in page and f"+2.4 dB SA-CD, from run {sweep}" in page
    # a check that carries its own figure is taken first
    chk["dac"]["record"]["l1DbSacd"] = 3.1
    rid = keep("dac", dev, fmt, None, chk)
    st = ctl.state()["dac"]
    assert st["l1DbSacd"] == 3.1 and st["l1DbSacdRunId"] == rid
    # a PCM format never takes a DSD sweep's figure
    c.set(dac={"format": "PCM"})
    assert ctl.state()["dac"]["l1DbSacd"] is None


def QA_si_split(v):
    """A volts figure as the tiles write it (QA.si: three figures, a prefix): (figure, unit)."""
    for scale, unit in ((1, "V"), (1e-3, "mV"), (1e-6, "µV")):
        if abs(v) >= scale * 0.9995:
            return DT.sig(v / scale), unit
    return DT.sig(v / 1e-6), "µV"


def test_without_a_gain_the_full_scale_comes_from_l1_and_l2_and_says_so(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["channels"] = {"L": {}, "R": {}}
    ans, p = _page(c, ctl, tmp, res)
    by = _cards(ans["html"])
    fs = L2 * 10 ** (-L1 / 20)
    assert by["#fullScale"][0][1] == DT.num(fs, "V") and by["#fullScale"][0][2][0].startswith(DT.num(20 * math.log10(fs), "dBV", signed=True))
    assert "from the maximum input level and the output there: no gain measured" in by["#fullScale"][0][2]
    figs = {f["id"]: f for f in p["figures"]}
    # (since the closing patch of 0.14.0 the compression at full scale is shown only where the run read it: never
    # worked out from a gain and an output read at another level)
    assert "compressionFs" not in figs
    res["channels"] = {"L": {"gainDbVfs": GAIN}, "R": {}}
    figs = {f["id"]: f for f in _page(c, ctl, tmp, res)[1]["figures"]}
    assert "compressionFs" not in figs


def test_the_self_test_runs_a_page_once_by_the_button_the_bar_draws_for_it(app):
    """[design 12.4]: live mode isn't offered for a DAC fed codes, so Level & distortion and Noise & hum draw no Once
    button then and their Run runs once. The self-test's runOnce presses the button the bar draws: Once where Run would
    start live mode, Run where a DAC plays (its step 'Level & distortion played from the DAC' waited for a Once that
    never came)."""
    c, ctl, tmp = app
    st = (ROOT / "app" / "ui" / "js" / "selftest.js").read_text(encoding="utf-8")
    body = ("var URLSearchParams = function () { return { get: function (k) { return k === 'selftest' ? 'table' : null; } }; };\n" + st
            + "\n; var once = window.QA_SELFTEST_TABLE.onceButton, out = {};"
              " ['thd', 'noise', 'fr'].forEach(function (m) { QA.S.server.view.page = m; out[m] = { sel: once(m), bar: QA.pages.bar() }; }); return out;")
    for source, dac in (("analyzer", {"source": "Analyzer outputs"}), ("DAC", {"source": "Audio device", "device": DEVICE})):
        c.set(dac=dac)
        ans = window_js(tmp, body, ctl.state(), c.schema())
        for m, a in ans.items():
            # the self-test presses Run, with Until stopped released first where the bar shows it: where the page reads
            # live (an analyzer source), Until stopped stands pressed and Run's hover line says it runs until stopped;
            # a DAC fed codes is never live, and its Run runs once (changed on purpose: the way Run runs is a state
            # beside it, not a second button that runs)
            live = m in ("thd", "noise") and source == "analyzer"
            assert a["sel"] == '[data-act="run"]', (source, m, a["sel"])
            btn = re.search(r'<button[^>]*data-act="run"[^>]*>', a["bar"])
            if m == "fr" and source == "DAC":
                # (since 0.15.0 the response is not read on a DAC project: Run offered disabled, its hover the page's line)
                assert btn and "disabled" in btn.group(0) and 'title="Not read on a DAC project.' in btn.group(0), (source, m, a["bar"])
                continue
            assert btn and "disabled" not in btn.group(0), (source, m, a["bar"])
            assert 'data-act="single"' not in a["bar"]
            if live:
                assert 'data-act="run-mode" aria-pressed="true"' in a["bar"] and 'title="Runs until stopped' in btn.group(0), (source, m, a["bar"])
            elif m != "fr":
                assert 'data-act="run-mode" aria-pressed="false"' not in a["bar"] or 'title="Runs once' in btn.group(0), (source, m, btn.group(0))


def test_the_window_s_readable_check_and_self_test_cover_the_dac_page():
    """[design 12.10, T19]: QA.unreadable reads the DAC page's tiles (drawn below its panels) as the readings', a path
    check's word allowed as a word tile's; the self-test's step "page dac" puts the DAC page on show, and every step
    ends with QA.unreadable on what it left on show. (Under JavaScriptCore QA.unreadable has no layout to read, so this
    is checked in the scripts themselves; _readable() above reads the HTML.)"""
    js = (ROOT / "app" / "ui" / "js" / "main.js").read_text(encoding="utf-8")
    sel = re.search(r"document\.querySelectorAll\('([^']*\.tile[^']*)'\)\.forEach\(\(t\) =>", js)
    assert sel and "#pageExtra .tile" in sel.group(1) and "#tiles .tile" in sel.group(1)
    words = re.search(r"QA\.WORD_TILES = \[([^\]]*)\]", js).group(1)
    assert "'dac_path'" in words
    st = (ROOT / "app" / "ui" / "js" / "selftest.js").read_text(encoding="utf-8")
    assert "def('page ' + p, async () => { await nav(p);" in st and "for (const p of ['session', 'analyzer', 'signal'].concat(QA.MEAS))" in st
    assert re.search(r"const bad = QA\.unreadable\(\);\s*if \(bad\.length\) throw new Error\('on show but not readable", st)
    assert "'dac'" in re.search(r"QA\.MEAS = \[([^\]]*)\]", (ROOT / "app" / "ui" / "js" / "core.js").read_text(encoding="utf-8")).group(1)


def test_an_unbalanced_dac_into_balanced_inputs_has_its_return_on_in_minus(app):
    c, ctl, tmp = app
    c.set(path={"mode": "Balanced"}, dac={"source": "Audio device", "device": DEVICE, "output": "Unbalanced"})
    body = """
      QA.S.server.view.page = 'thd';
      var g = QA.guide(), hook = g.slice(g.indexOf('>Hookup<'), g.indexOf('>Steps<'));
      QA.S.ui.sheet = { meas: 'thd', action: 'check', checks: [], key: '' };
      return { hook: hook, sheet: QA.pages.sheet() };"""
    ans = window_js(tmp, body, ctl.state(), c.schema())
    svg = ans["sheet"][ans["sheet"].index('<svg class="hk-across"'):]
    svg = svg[:svg.index("</svg>")]
    leads = re.findall(r'<path d="M[\d.]+ [\d.]+ C[^"]*" style="([^"]*)"', svg)
    assert len(leads) == 4, leads                                     # L and R: the signal to IN+, the return to IN−
    assert sum("stroke-dasharray" in s for s in leads) == 2           # the returns drawn dashed
    hook = html.unescape(ans["hook"])
    assert "each signal on IN+ and its return (the shield) on IN−" in hook and "across IN+ and IN−" not in hook
    c.set(dac={"output": "Balanced"})
    ans = window_js(tmp, body, ctl.state(), c.schema())
    svg = ans["sheet"][ans["sheet"].index('<svg class="hk-across"'):]
    svg = svg[:svg.index("</svg>")]
    leads = re.findall(r'<path d="M[\d.]+ [\d.]+ C[^"]*" style="([^"]*)"', svg)
    assert len(leads) == 4 and not any("stroke-dasharray" in s for s in leads)
    assert "each across IN+ and IN−" in html.unescape(ans["hook"])


def test_the_window_never_puts_a_one_letter_code_into_a_person_s_words_or_a_formula(app):
    """The dither check's signal "n": named where the words name a signal ("Signal n"), never a person's own "n" (a
    filter they named so) nor the n of 2^(n−1)."""
    c, ctl, tmp = app
    st = ctl.state()
    st.setdefault("current", {})["dac"] = "r0009"
    body = ("QA.S.results.dac = { runId: 'r0009', results: { generic: 'dac' }, present: { v: 2, measurement: 'dac', source: 'dac',"
            " stimuli: [{ id: 'n', name: 'a low-level tone in 16-bit words, dithered' }] } };"
            " return { own: QA.present.named('dac', 'n'), formula: QA.present.named('dac', 'against 2^(n−1), half the code range'),"
            " sig: QA.present.named('dac', 'Signal n') };")
    ans = window_js(tmp, body, st, c.schema())
    assert ans["own"] == "n" and ans["formula"] == "against 2^(n−1), half the code range", ans
    assert ans["sig"] == "Signal a low-level tone in 16-bit words, dithered", ans



def test_the_next_run_s_first_row_never_changes_a_letter_of_a_name(app):
    """The next run's first row begins with a capital where it begins with the program's own words ("A sine …"), never
    where it begins with a name: a device's ("iFi Zen"), a file's ("aTone.wav")."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": DEVICE})
    body = ("var out = {}, real = QA.dacDevice; QA.dacDevice = function () { return { name: 'iFi Zen' }; };"
            " QA.S.server.view.page = 'tvf'; out.dev = QA.pages.nextRun('tvf');"
            " QA.dacDevice = function () { return { name: 'iFi: miniDSP' }; }; out.colon = QA.pages.nextRun('tvf'); QA.dacDevice = real;"
            " var S = QA.settings(); S.dac.source = 'Analyzer outputs'; S.gen.signal = 'File'; S.gen.file = '/x/aTone.wav';"
            " QA.S.server.view.page = 'gen'; out.file = QA.pages.nextRun('gen'); S.gen.file = '/x/a: b.wav'; out.fileColon = QA.pages.nextRun('gen');"
            " S.gen.signal = 'Sine'; out.sine = QA.pages.nextRun('gen'); return out;")
    ans = window_js(tmp, body, ctl.state(), c.schema())
    rows = {k: [re.sub(r"<[^>]+>", "", html.unescape(x)) for x in re.findall(r"<li[^>]*>(.*?)</li>", v)] for k, v in ans.items()}
    first = {k: v[0] for k, v in rows.items()}
    assert first["dev"] == "Audio device, iFi Zen" and rows["dev"][1].startswith("PCM 48 kHz"), first
    # (a name with a colon in it is never split at it, nor given a capital: one row, as typed)
    assert first["colon"] == "Audio device, iFi: miniDSP" and not any(r.startswith("MiniDSP") or r.startswith("miniDSP") for r in rows["colon"]), rows["colon"]
    assert first["file"].startswith("aTone.wav, looped"), first
    assert first["fileColon"].startswith("a: b.wav, looped") and not any(r.startswith("B.wav") or r.startswith("b.wav") for r in rows["fileColon"]), rows["fileColon"]
    assert first["sine"].startswith("A sine at "), first
