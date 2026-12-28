"""The window's drawing of a DAC's generic result [design 12.7, 12.10, T19]: the tiles of every
digital run (the headline readings with their standings in words, levels with their volts beside, the path checks as
word tiles of the four words, the record's essentials under them), every view of its graph, and the self-test's steps
that run the DAC's pages.

The window's scripts run outside the window as tests/test_window_js.py runs them (JavaScriptCore through osascript,
macOS), fed results a demo server made: a simulated DAC of the demo plays, never the computer's audio devices. The tiles
are laid into a small stand-in for the page so the window's own readability check (QA.unreadable) reads them, and the
graph draws into a stand-in canvas that counts what is drawn.

What is held to a source: every reading a number, a bound or a dash with its reason [design T19; design 0, rule 2];
the four words of a path check [design 6]; the standings in words [design 11.2]; volts beside a level from L1 and L2
[design 9.1] or, for DSD, from 0 dB SA-CD and the DSD-to-PCM offset [design 9.2]; the products of the peaks test
read as the change from the lower copy [design 10.2 X12; design errata E14]. The rest is the program's own window
[design 12.7]; the expected volts and words are worked here from the readings given."""
import html
import json
import re

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_js import JS, PAGE, FILES, HELP, SEQUENCE, selftest_table  # noqa: E402  (skips off macOS)

import subprocess  # noqa: E402

import dac.native as N  # noqa: E402
from app import dacanalyse as DA  # noqa: E402
from app import dacviews as DV  # noqa: E402
from app import plots as P  # noqa: E402
from dac import model as DM  # noqa: E402
from dac import text as T  # noqa: E402
from app import engine as E  # noqa: E402
from app import settings as ST  # noqa: E402
from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402

WORDS = ("confirmed", "not shown", "cannot tell", "failed")
STANDING_SAID = {"verified": "verified", "interval": "between", "bound": "a bound", "limited by the analyzer": "limited by the analyzer",
                 "limited by the test signal": "limited by the test signal", "not judged": "not judged"}
# quick settings for each DAC page (as tests/test_api_audit.py's QUICK has them, the reading at its shortest)
QUICK_DAC = {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.25}
QUICK = {"nmod": {"what": "Signal modulation (6.4.4)"}, "oob": {"what": "Out-of-band noise"}, "lowlevel": {"what": "Low-level tone"},
         "jtest": {"bits": 24}}
MORE_KINDS = ("peaks_products", "peaks_line", "pair_on_image")       # readings shown beside the headline (tiles.js DAC_MORE)


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("DAC window", dut="none")
    c.connect()
    c.set(analyzer={"settle": 0.1}, dac=QUICK_DAC)
    c.confirm_hookup(key=c.hookup()["key"], by="the window test")            # the DAC's hookup (dac.source digital)
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def run_through(c, m):
    """A measurement started over HTTP and seen through, whatever it stops to ask."""
    job = c.run(m)
    for _ in range(6):
        job = c.wait(job["id"], 240)
        if job["state"] != "waiting":
            break
        c.continue_job(job["id"], by="the window test")
    assert job["state"] == "done", (m, job)
    return job


def dac_checked(ctl, l1=-0.5, l2=1.99):
    """A `dac` run kept in the project for the device and format in force (as tests/test_dac_controller.py keeps one), so
    the other DAC runs may play without the half a minute a real check takes; test_the_dac_check_* runs the real one."""
    res = {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {"l1Dbfs": l1}, "R": {"l1Dbfs": l1}},
           "graph": {"views": {}},
           "dac": {"record": {"l1Dbfs": l1, "l2V": l2, "l2VByChannel": {"L": l2, "R": l2}}, "paths": [], "headline": [], "results": [],
                   "clock": {}, "sentence": "", "l1Dbfs": l1, "l2V": l2}}
    return ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)["id"]


# A stand-in for the page the tiles are laid into, enough for QA.unreadable: elements parsed from the tiles' HTML, each
# shown and inside its tile, none clipping its text (the window's CSS clips no tile text); a canvas whose context counts
# what is drawn; and the computed style the graph reads its colours from.
DOM = r"""
var __calls = { n: 0, by: {} };
function __ctx() {
  var c = {};
  ['setTransform', 'clearRect', 'beginPath', 'moveTo', 'lineTo', 'stroke', 'fill', 'fillRect', 'strokeRect', 'arc', 'fillText', 'save', 'restore', 'rect', 'clip',
   'setLineDash', 'closePath', 'drawImage', 'putImageData'].forEach(function (k) { c[k] = function () { __calls.n++; __calls.by[k] = (__calls.by[k] || 0) + 1; }; });
  c.measureText = function (t) { return { width: String(t).length * 6 }; };
  c.createImageData = function (w, h) { return { data: new Array(w * h * 4) }; };
  return c;
}
window.getComputedStyle = function () { return { textOverflow: 'clip', overflowX: 'visible', whiteSpace: 'normal', getPropertyValue: function () { return '#808080'; } }; };
window.devicePixelRatio = 1; window.cancelAnimationFrame = function () {};
var __plot = document.getElementById('plot'); __plot.getContext = __ctx; __plot.clientWidth = 800; __plot.clientHeight = 380;
var __unesc = function (s) { return s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&'); };
function __node(tag, attrs, parent) {
  var el = { nodeType: 1, tagName: tag.toUpperCase(), attrs: attrs, childNodes: [], parentElement: parent, clientLeft: 0, clientWidth: 200, scrollWidth: 200,
    getAttribute: function (a) { return a in attrs ? attrs[a] : null; },
    getBoundingClientRect: function () { return { left: 0, right: 200, top: 0, bottom: 20, width: 200, height: 20 }; },
    querySelectorAll: function (sel) { return __select(el, sel); }, querySelector: function (sel) { return __select(el, sel)[0] || null; } };
  Object.defineProperty(el, 'textContent', { get: function () { return el.childNodes.map(function (k) { return k.textContent; }).join(''); } });
  Object.defineProperty(el, 'firstChild', { get: function () { return el.childNodes[0] || null; } });
  return el;
}
function __parse(html) {
  var root = __node('body', {}, null), cur = root, re = /<(\/?)([a-zA-Z0-9]+)((?:\s+[a-zA-Z_:][-a-zA-Z0-9_:.]*(?:="[^"]*")?)*)\s*(\/?)>|[^<]+/g, m;
  while ((m = re.exec(html))) {
    if (m[0].charAt(0) !== '<') { cur.childNodes.push({ nodeType: 3, textContent: __unesc(m[0]) }); continue; }
    if (m[1]) { cur = cur.parentElement || root; continue; }
    var attrs = {}, ar = /([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:="([^"]*)")?/g, a;
    while ((a = ar.exec(m[3] || ''))) attrs[a[1]] = a[2] === undefined ? '' : __unesc(a[2]);
    var el = __node(m[2].toLowerCase(), attrs, cur);
    cur.childNodes.push(el);
    if (!m[4] && !/^(input|br|img|hr)$/i.test(m[2])) cur = el;
  }
  return root;
}
function __simple(el, s) {
  var m, rest = s;
  if (!el || el.nodeType !== 1) return false;
  if ((m = /^[a-zA-Z0-9]+/.exec(rest))) { if (el.tagName !== m[0].toUpperCase()) return false; rest = rest.slice(m[0].length); }
  while (rest) {
    if ((m = /^#([-\w]+)/.exec(rest))) { if (el.attrs.id !== m[1]) return false; }
    else if ((m = /^\.([-\w]+)/.exec(rest))) { if ((' ' + (el.attrs['class'] || '') + ' ').indexOf(' ' + m[1] + ' ') < 0) return false; }
    else if ((m = /^\[([-\w]+)(?:(\^?=)"([^"]*)")?\]/.exec(rest))) { var v = el.attrs[m[1]]; if (v === undefined || (m[2] === '=' && v !== m[3]) || (m[2] === '^=' && v.indexOf(m[3]) !== 0)) return false; }
    else throw new Error('the stand-in page reads no selector like ' + s);
    rest = rest.slice(m[0].length);
  }
  return true;
}
function __matches(el, parts) {
  if (!__simple(el, parts[parts.length - 1])) return false;
  var i = parts.length - 2, up = el.parentElement;
  while (i >= 0 && up) { if (__simple(up, parts[i])) i--; up = up.parentElement; }
  return i < 0;
}
function __select(root, sel) {
  var lists = sel.split(',').map(function (x) { return x.trim().split(/\s+/); }), out = [];
  (function walk(n) { n.childNodes.forEach(function (k) { if (k.nodeType === 1) { if (lists.some(function (p) { return __matches(k, p); })) out.push(k); walk(k); } }); })(root);
  return out;
}
function __lay(html) {
  var body = __parse('<div id="tiles">' + html + '</div>');
  document.querySelectorAll = function (s) {
    if (s !== 'body *') return __select(body, s);
    var all = [];
    (function walk(n) { n.childNodes.forEach(function (k) { if (k.nodeType === 1) { all.push(k); walk(k); } }); })(body);
    return all;
  };
  return body;
}
// Every tile of the page as it would stand, read back: its key, head, figures, notes and foot; and what QA.unreadable finds
function __tilesRead(page) {
  var html = QA.tiles(page), body = __lay(html);
  var tiles = __select(body, '#tiles .tile').map(function (t) {
    return { key: t.getAttribute('data-tile'), head: (t.querySelector('.tile-head span') || {}).textContent || '',
             rows: t.querySelectorAll('.trow').map(function (r) { return { ch: (r.querySelector('.ch') || {}).textContent || '', val: (r.querySelector('.tval') || {}).textContent || '',
               unit: (r.querySelector('.tunit') || {}).textContent || '', sub: (r.querySelector('.tsub') || {}).textContent || '', title: r.getAttribute('title') }; }),
             foot: (t.querySelector('.tfoot') || {}).textContent || '' };
  });
  return { tiles: tiles, bad: QA.unreadable(), foot: (__select(body, '#tiles .dac-foot')[0] || {}).textContent || '', html: html };
}
// Every view of the page's result drawn as the window draws it: the view chosen in the graph's head, the graph rendered
// into the counting canvas; what the model holds, what the canvas was asked to draw, and what the page said
function __viewsDrawn(page, res) {
  var out = {};
  Object.keys(res.graph.views).forEach(function (v) {
    var S = QA.settings()[page] || {};
    (QA.S.ui.dacView || (QA.S.ui.dacView = {}))[page] = { v: v, under: QA.graph.dacSettingView(page, S) };
    QA.graph.invalidate();
    var n0 = __calls.n, by0 = JSON.parse(JSON.stringify(__calls.by));
    QA.graph.render(page);
    var M = QA.graph.model(), by = {};
    Object.keys(__calls.by).forEach(function (k) { by[k] = __calls.by[k] - (by0[k] || 0); });
    out[v] = { model: M ? { view: M.dacView, kind: M.kind, series: M.series.length, xLog: !!M.x.log, xUnit: M.xUnit, yUnit: M.yUnit, title: M.title,
                            styles: M.series.map(function (s) { return [s.type, s.color, s.dash || null, !!s.dots]; }), cursor: M.cursor ? M.cursor(0.5) : null } : null,
               calls: __calls.n - n0, by: by, empty: document.getElementById('plotEmpty').innerHTML, head: document.getElementById('graphHead').innerHTML };
  });
  return out;
}
"""


def window(tmp_path, body, state, schema, ui=None):
    """window_js of test_window_js with the stand-in page above loaded first."""
    src = PAGE + DOM + "\n".join((JS / f).read_text(encoding="utf-8") for f in FILES)
    src += ("\n;(function () { QA.S.server = " + json.dumps(state) + "; QA.S.help = " + json.dumps(HELP) + "; QA.S.schema = " + json.dumps(schema)
            + "; Object.assign(QA.S.ui, " + json.dumps(ui or {}) + "); QA.S.results = QA.S.results || {};"
            + " return JSON.stringify((function () {\n" + body + "\n})()); })()")
    f = tmp_path / "window.js"
    f.write_text(src, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def drawn(tmp, c, ctl, page, got=None):
    """The page's result (the run on show) as the window draws it: its tiles read back and every view rendered."""
    got = got or c.results(page)
    ans = window(tmp, "QA.S.results[" + json.dumps(page) + "] = " + json.dumps(got) + "; QA.S.server.view.page = " + json.dumps(page) + ";"
                 " var t = __tilesRead(" + json.dumps(page) + "), v = __viewsDrawn(" + json.dumps(page) + ", QA.S.results[" + json.dumps(page) + "].results);"
                 " QA.render(); QA.renderNow();"                                  # and the whole page, as the window draws it
                 " return { tiles: t, views: v, errors: QA.errors, tilesShown: document.getElementById('tiles').innerHTML.length };", ctl.state(), c.schema())
    return got["results"], ans


def readings_of(res, key):
    """The readings of a headline key, from the first procedure that read it (the window's rule, and app.dacviews')."""
    for r in res["dac"]["results"]:
        got = [x for x in r["readings"] if x["key"] == key]
        if got:
            return got
    return []


def finite_ys(view):
    return any(y is not None for s in view["series"] for y in s["y"])


def assert_drawn_readably(res, ans):
    """The tiles and views of one generic result, as [design T19] and [design 12.7] ask."""
    assert ans["errors"] == [] and ans["tilesShown"] > 0
    t = ans["tiles"]
    assert t["bad"] == [], t["bad"]                                                     # QA.unreadable(): nothing to say
    tiles = t["tiles"]
    # the headline's tiles, the path checks', and the readings shown beside the headline (tiles.js DAC_MORE: the peaks
    # test's products and lines, a pair's products on an image), after them
    heads = [x for x in tiles if x["key"].startswith("dac_") and not x["key"].startswith("dac_path_words")]
    paths = [x for x in tiles if x["key"].startswith("dac_path_words")]
    more = [x for x in tiles if not x["key"].startswith("dac_")]
    assert all(x["key"] in MORE_KINDS for x in more) and tiles[:len(tiles) - len(more)] == heads + paths, [x["key"] for x in tiles]
    d = res["dac"]
    # a tile for each headline reading, in the headline's order
    assert [x["key"] for x in heads] == ["dac_" + re.sub(r"[^A-Za-z0-9]", "_", k) for k in d["headline"]]
    for tile, key in zip(heads, d["headline"]):
        rs = readings_of(res, key)
        assert tile["rows"] and "AES17" not in tile["head"]                            # the claim stands in the foot, as named says
        for row in tile["rows"]:
            v = row["val"]
            # [design T19]: a number (with its unit), a "<" or ">" bound, or a dash with its reason beside it
            assert re.fullmatch(r"[<>]? ?−?\d[\d.]*", v) or (v == "—" and row["sub"] and row["unit"] == ""), row
            assert "e" not in v and "-" not in v                                        # never exponent form, the minus sign U+2212
        per_ch = any(r["channel"] for r in rs)
        for r in rs:
            if per_ch and not r["channel"]:
                continue                                                               # both channels as one: the table's row
            row = next(x for x in tile["rows"] if x["ch"] == (r["channel"] or "L R"))
            if r["value"] is None:
                assert row["val"] == "—" and row["sub"] == r["reason"] == row["title"], row     # the dash's reason, and its title
                continue
            st = r.get("standing")
            if st:
                assert STANDING_SAID[st["word"]] in row["sub"], (key, r["channel"], row)    # the standing in words under the figure
            if r["bound"]:
                assert row["val"].startswith(r["bound"]), row
    # the path checks as word tiles: each exactly one of the four words, one tile a check
    assert [x["rows"][0]["val"] for x in paths] == [p["word"] for p in d["paths"]]
    assert all(x["rows"][0]["val"] in WORDS for x in paths)
    # the record's essentials under the tiles: format, device, clock, the path sentence as this run's checks read it
    # (changed on purpose: the route's sentence stands only where a check of each part it names reached a result)
    foot = t["foot"]
    told = d["sentence"] in foot or re.search(r"Path checked for [a-z ,]+; [a-z ,]+ not shown\.", foot)
    assert d["format"] in foot and d["device"]["name"] in foot and told and ("clock " in foot), foot
    # every view of the result: drawn into the canvas, its series all there, or said to have nothing to draw
    assert set(ans["views"]) == set(res["graph"]["views"])
    for v, got in ans["views"].items():
        view = res["graph"]["views"][v]
        assert f'data-act="dac-view" data-v="{v}"' in got["head"]                          # each of its views offered in the head
        if not finite_ys(view):
            assert got["model"] is None and got["empty"].startswith("Nothing to draw")
            continue
        m = got["model"]
        assert m and m["view"] == v and m["kind"] == "dac" and m["title"] == view["title"], (v, got)
        assert m["xLog"] == bool(view["x"]["log"]) and m["yUnit"] == view["y"]["unit"]
        assert got["calls"] > 0 and (got["by"].get("lineTo", 0) + got["by"].get("arc", 0) + got["by"].get("fillRect", 0)) > 0, (v, got["by"])
        assert got["empty"] == ""
        # roles styled: as sent dashed grey, the analyzer dotted; measured solid in its channel's colour
        roles = {s["role"] for s in view["series"]}
        styles = m["styles"]
        if "as sent" in roles:
            assert any(s[1] == "--text-3" and s[2] == [6, 4] for s in styles)
        if "measured" in roles and any(s["channel"] == "L" for s in view["series"] if s["role"] == "measured"):
            assert any(s[1] == "--trace-l" and s[2] is None for s in styles)


# ---- the DAC check: its page's tiles and views -----------------------------------------------------------------------

def test_the_dac_check_is_drawn_from_its_presentation_summary_first_and_l1_with_its_volts(app):
    """(Since 0.14.0 the check page is its run's presentation: tests/test_present_checkpage.py holds what it says.) A
    check run through and drawn whole: no tile of the old drawing, its summary a row a check, nothing unreadable, every
    card named with its hover line, every view drawn or said to have nothing to draw; L1 in dBFS, a channel each, with
    the volts the output makes there; L2 in volts."""
    c, ctl, tmp = app
    run_through(c, "dac")
    got, ans = presented(tmp, c, ctl, "dac")
    res, p = got["results"], got["present"]
    assert res["generic"] == "dac" and res["dac"]["paths"] and p["kind"] == "tables" and got["analysis"] == "as measured"
    assert ans["errors"] == [] and ans["read"]["bad"] == [] and ans["read"]["tiles"] == 0, (ans["read"]["bad"], ans["errors"])
    assert ans["read"]["cards"] > 0 and all(tip for _, tip in ans["read"]["names"]), ans["read"]["names"]
    html_ = ans["read"]["html"]
    assert 'class="cs-summary' in html_ and html_.index("cs-summary") < html_.index('class="cards')
    for k in p["checkTable"]["run"]:
        assert f'data-row="{k["id"]}"' in html_, k["name"]
    for v, drawn_ in ans["views"].items():
        assert drawn_["model"] or drawn_["empty"].startswith("Nothing to draw"), (v, drawn_)
    by = {f["id"]: f for f in p["figures"]}
    # L1 in dBFS with its volts beside it [design 12.7, 9.1]: the simulated DAC gives 2 V at full scale, and L1 is full
    # scale
    assert {x["text"] for x in by["l1Dbfs"]["per"].values()} == {"0 dBFS"}
    assert all(re.match(r"(1\.99|2) V\b", x["alt"]) for x in by["l1Dbfs"]["per"].values()), by["l1Dbfs"]["per"]
    assert all(x["text"] in ("2 V", "1.99 V") for x in by["l2V"]["per"].values()), by["l2V"]["per"]


# ---- a DAC-capable page played from the DAC --------------------------------------------------------------------------

def test_level_and_distortion_from_the_dac_shows_each_figure_with_its_standing_and_draws_every_view(app):
    # the page is drawn from the run's presentation (its cards: tests/test_present_page.py); every view of the run's
    # own is still drawn by the generic painter, and the spectrum, one tone at a time, by the one spectrum painter
    c, ctl, tmp = app
    dac_checked(ctl)
    c.set(thd={"fft": 8192})
    run_through(c, "thd")
    got = c.results("thd")
    res, ans = drawn(tmp, c, ctl, "thd", got)
    assert res["generic"] == "dac" and len(res["graph"]["views"]) >= 3
    assert ans["errors"] == [] and ans["tilesShown"] > 0 and ans["tiles"]["bad"] == []
    p = got["present"]
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    # its detail is its rows of the record, the method its label claims among them
    assert thdn["card"] and thdn["name"] == "THD+N" and any("by the method of AES17" in r[0] for sec in thdn["record"] for r in sec["rows"])
    assert all(x["standing"] == "not judged" for x in thdn["per"].values())     # no characterisation in demo: said so, never verified
    html = ans["tiles"]["html"]
    # read twice: its spread beside it, in its card's Detail [design 11.2]
    detail = window(tmp, "QA.S.results.thd = " + json.dumps(got) + "; QA.S.server.view.page = 'thd';"
                    " QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: 'thdn' } }; return QA.tiles('thd');",
                    ctl.state(), c.schema())
    assert "Repeatability" in detail
    default = next(x["name"] for x in p["stimuli"] if x["default"])             # 1 dB below the maximum input level
    assert 'class="pc' in html and "· " + default in re.sub(r'<span class="nw">([^<]*)</span>', r"\1", html)         # (each figure and its unit in one span)
    # the log-frequency view takes a log axis; the spectrum's harmonic stems are drawn as lines up to their tops
    assert ans["views"]["spectrum-log"]["model"]["xLog"] is True
    assert ans["views"]["spectrum"]["by"].get("arc", 0) > 0 or ans["views"]["spectrum"]["model"]["kind"] == "spectrum"


# ---- the DAC's four pages of its own ---------------------------------------------------------------------------------

PRESENT_READ = """
function __presentRead(page) {
  var html = QA.tiles(page), body = __lay(html);
  return { html: html, bad: QA.unreadable(), cards: __select(body, '#tiles .pc').length, tiles: __select(body, '#tiles .tile').length,
           names: __select(body, '#tiles .pc .pc-name').map(function (n) { return [n.textContent, n.getAttribute('data-tip')]; }) };
}
function __presentViews(page) {
  var out = {}, p = QA.present.of(page);
  (p.views || []).forEach(function (v) {
    // (as a click on the view's button chooses it: of this run, the Graph setting as it stands)
    (QA.S.ui.presentView || (QA.S.ui.presentView = {}))[page] = { run: QA.S.results[page].runId || '', v: v.id, set: (QA.settings()[page] || {}).view };
    QA.graph.invalidate();
    var n0 = __calls.n;
    QA.graph.render(page);
    var M = QA.graph.model();
    out[v.id] = { model: M ? { kind: M.kind, series: M.series.length, styles: M.series.map(function (s) { return [s.type, s.color, s.dash || null]; }) } : null,
                  calls: __calls.n - n0, empty: document.getElementById('plotEmpty').innerHTML, head: document.getElementById('graphHead').innerHTML };
  });
  return out;
}
"""


def presented(tmp, c, ctl, page, got=None):
    """A page drawn from its run's presentation, as the window draws it: its cards read back, every view of the run's
    presentation rendered into the counting canvas."""
    got = got or c.results(page)
    ans = window(tmp, PRESENT_READ + "QA.S.results[" + json.dumps(page) + "] = " + json.dumps(got) + "; QA.S.server.view.page = " + json.dumps(page) + ";"
                 " QA.S.server.current[" + json.dumps(page) + "] = " + json.dumps(got.get("runId")) + ";"
                 " var t = __presentRead(" + json.dumps(page) + "), v = __presentViews(" + json.dumps(page) + ");"
                 " QA.render(); QA.renderNow(); return { read: t, views: v, errors: QA.errors };", ctl.state(), c.schema())
    return got, ans


def test_the_four_new_pages_draw_their_results_readably_with_every_view(app):
    """(Since 0.13.0 the four pages are drawn from their run's presentation: tests/test_present_dacpages.py holds what
    the cards say.) Each page's quick run drawn whole: cards, no tile of the old drawing, nothing unreadable, every card
    named with its hover line, every view of the run drawn or said to have nothing to draw; the J-test's largest line a
    "<" bound in dBc; the low-level tone's waveform with the codes as sent dashed."""
    c, ctl, tmp = app
    dac_checked(ctl)
    for m in ("nmod", "oob", "lowlevel", "jtest"):
        c.set(**{m: QUICK[m]})
        run_through(c, m)
        got, ans = presented(tmp, c, ctl, m)
        res, p = got["results"], got["present"]
        assert res["generic"] == "dac" and p["kind"] == "tables" and got["analysis"] == "as measured", m
        assert ans["errors"] == [] and ans["read"]["bad"] == [] and ans["read"]["tiles"] == 0, (m, ans["read"]["bad"], ans["errors"])
        assert ans["read"]["cards"] > 0 and all(tip for _, tip in ans["read"]["names"]), (m, ans["read"]["names"])
        for v, drawn_ in ans["views"].items():
            assert drawn_["model"] or drawn_["empty"].startswith("Nothing to draw"), (m, v, drawn_)
            assert 'data-act="present-view" data-v="' + v + '"' in drawn_["head"], (m, v)
        if m == "jtest":
            f = next(x for x in p["figures"] if x["id"] == "jtest")
            assert all(x["text"].startswith("< −") and x["unit"] == "dBc" for x in f["per"].values()), f["per"]
        if m == "lowlevel":
            wave = ans["views"]["waveform"]["model"]
            assert any(s[1] == "--text-3" and s[2] == [6, 4] for s in wave["styles"])   # the codes as sent, dashed


# ---- what nothing in the demo makes: a planted fault, and pages with no run ------------------------------------------

def test_a_path_check_without_one_of_the_four_words_says_so_and_the_readability_check_bites(app):
    """A check that came back with a word not of the four ("passed") is never printed as it came: its row says it came
    back with no word (since 0.14.0 the check page's summary). And the stand-in page is read for real: a tile with a unit
    after a dash, or a dash with no reason, is caught."""
    from app import present as PR
    res = {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {"thdn": None}, "R": {"thdn": None}}, "graph": {"views": {}},
           "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "headline": ["thdn"], "clock": {},
                   "sentence": "", "pathsWords": "", "paths": [{"name": "rate", "word": "passed", "detail": "made up"}],
                   "results": [{"procedure": "aes17.thdn", "readings": [{"key": "thdn", "label": "THD+N", "value": None, "unit": "dB", "channel": "",
                                                                          "bound": None, "reason": "no tone stood clear", "standing": None}]}]}}
    p = PR.present("dac", {"results": res, "runId": "r1", "appVersion": "0.14.0"})
    row = next(x for x in p["summary"]["rows"] if x["name"] == "DAC runs at the rate sent")
    assert row["labelWord"] == "inconclusive" and row["why"] == "came back with no word" and "passed" not in json.dumps(p)
    c, ctl, tmp = app
    ans = window(tmp, " __lay('<div class=\"tile\" data-tile=\"x\"><div class=\"trow\"><span class=\"tval\">—</span><span class=\"tunit\">dB</span></div></div>');"
                 " return { planted: QA.unreadable() };", ctl.state(), c.schema())
    assert "a unit after a dash (x): “— dB”" in ans["planted"] and "a dash with no reason beside it (x)" in ans["planted"]


def test_a_dac_page_with_no_run_shows_no_tile_and_the_check_page_the_dac_as_set_now(app):
    c, ctl, tmp = app
    ans = window(tmp, "var out = {}; QA.DAC_ONLY.forEach(function (p) { out[p] = __tilesRead(p); }); out.extra = QA.pages.extra('dac'); return out;", ctl.state(), c.schema())
    # (since 0.13.0 the four other pages, since 0.14.0 the check page too, are drawn from a run's presentation: before a
    # run they show no card, as every page so drawn; the line under the title says what the next run plays, and the
    # check page says the DAC as set now)
    for m in ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse"):
        assert ans[m]["tiles"] == [] and ans[m]["bad"] == [], m
    assert "The DAC, as set now" in ans["extra"]
    # a figure as dac.text prints it: three significant figures, no exponent, the minus sign, no trailing zeros
    # with exact ties (1.125, 12.25, 100.5, 0.3125, 1235, 1225: the even digit, as Python's round) and near ones (2.675 is
    # below its tie in binary, 9.995 too); and never finer than its unit's step (dac.text.STEPS, step_for), so a
    # flat response's −2.337e-6 dB reads "0.000 dB", as the report has it
    vals = [2.0, 1.9999995, 0.0, -115.536, 6.0206, -2.337e-6, 12.39, 116.535, 0.00114, 999.6, 123456.0, -0.5, 1e-12, 4.5e11,
            1.125, -1.125, 12.25, -12.25, 100.5, 101.5, 0.3125, -0.125, 2.675, 9.995, 99.95, 1234.5, 1235.0, 1225.0, 0.000125,
            -93.75, 5645520.0, 9.9965, 0.0995, -2.59e-7, 7.45e-7, 0.0005, -0.0005, 0.0015, 0.0025, 0.00049999, 0.00005, -0.00015,
            0.0123456, -0.0031, 0.000449]
    units = ["", "dB", "dBc", "dBFS", "dB SA-CD", "dBV", "ppm", "ppm/s", "%", "°", "V", "ns", "Hz"]
    figs = window(tmp, "var vs = " + json.dumps(vals) + ", us = " + json.dumps(units) + ";"
                  " return us.map(function (u) { return vs.map(function (v) { return [QA.dacFig(v, u), QA.dacFig(v, u, true), QA.dacNum(v, u)]; }); });",
                  ctl.state(), c.schema())
    for u, got in zip(units, figs):
        step = T.step_for(u)
        assert got == [[T.sig(v, step=step), T.sig(v, signed=True, step=step), T.num(v, u)] for v in vals], u
    assert figs[units.index("dB")][vals.index(-2.337e-6)][2] == "0.000 dB"


# ---- the view on show is the one the report and a PNG draw [design 12.7] ---------------------------------------------

def _view_key(ctl, m):
    return "view" if "view" in (ctl.settings.get(m) or {}) else "show"


def _plots_view(m, res, g):
    """What app/plots.py draws for a run of `m` with the page's settings g: default_view, then generic_view (None: nothing,
    or the dac page's path checks in words)."""
    try:
        view = P.default_view(m, {m: g})
    except ValueError:
        return "error"
    return P.generic_view(m, res, view)


def test_the_window_draws_the_view_plots_draws_for_every_dac_page_and_label(app):
    c, ctl, tmp = app
    dac_checked(ctl)
    run_through(c, "imd")
    got = c.results("imd")
    real = got["results"]
    assert real["generic"] == "dac" and "imd" in real["graph"]["views"] and real["graph"]["views"] and list(real["graph"]["views"])[0] != "imd"
    pages = list(ST.DAC_CAPABLE) + list(ST.DAC_ONLY)
    # the window's copy of plots.VIEW_MAP, label for label and in order, for every page a digital run can be on
    maps = window(tmp, "return QA.GENERIC_VIEW_MAP;", ctl.state(), c.schema())
    for m in pages:
        assert list(maps[m].items()) == list(P.VIEW_MAP[m].items()), m
    # a made result whose first view is none of the pages' and which holds some views of their names, none of others
    made = json.loads(json.dumps(real))
    made["graph"]["views"] = {k: real["graph"]["views"]["spectrum"] for k in ("clock", "spectrum", "thdn", "noisemod", "hz", "levels", "sigmod", "images", "staircase", "skirt")}
    cases = []
    for k, res in enumerate((real, made)):
        for m in pages:
            labels = list(P.VIEW_MAP[m]) + ["A view no page has"]
            for lab in labels:
                g = dict(ctl.settings[m])
                g[_view_key(ctl, m)] = lab
                variants = [g]
                if m == "imd":            # its second view only for a multitone at one level
                    variants = [dict(g, std="Multitone", mode="Single"), dict(g, std="SMPTE", mode="Single")]
                for gv in variants:
                    cases.append((m, gv, res, k))
    body = "var out = []; var C = " + json.dumps([[m, g, k] for m, g, _, k in cases]) + ", R = " + json.dumps([real, made]) + ";"
    body += (" C.forEach(function (c) { QA.S.results[c[0]] = { runId: 'x', results: R[c[2]] }; QA.S.server.settings[c[0]] = c[1];"
             " QA.S.ui.dacView = {}; out.push(QA.graph.dacView(c[0])); }); return out;")
    win = window(tmp, body, ctl.state(), c.schema())
    assert len(win) == len(cases)
    for (m, g, res, _), w in zip(cases, win):
        want = _plots_view(m, res, g)
        if want == "error":
            # a label plots has no view for (the report refuses it): a DAC-capable page shows the result's first view, a
            # DAC-only page nothing
            assert w == (DV.views(res)[0] if m in ST.DAC_CAPABLE else None), (m, g, w)
            continue
        assert w == want, (m, {k: g.get(k) for k in ("view", "show", "std", "mode")}, "window", w, "plots", want)
    # the real imd run: its spectrum setting draws the intermodulation products, as the report does, never the first view
    assert [w for (m, g, res, k), w in zip(cases, win) if m == "imd" and k == 0 and g.get("view") in ("", "Spectrum")] == ["imd"] * 4
    # a view chosen in the head sets the page's label that names it, which plots maps back to that view
    back = window(tmp, "var out = {}; " + json.dumps(pages) + ".forEach(function (m) { out[m] = {}; Object.keys(QA.GENERIC_VIEW_MAP[m]).forEach(function (l) {"
                  " var v = QA.GENERIC_VIEW_MAP[m][l]; out[m][v] = QA.graph.dacViewLabel(m, v); }); }); return out;", ctl.state(), c.schema())
    for m in pages:
        for v, lab in back[m].items():
            if lab is not None:
                assert lab and P.VIEW_MAP[m][lab] == v, (m, v, lab)
    assert back["imd"]["imd"] == "Spectrum" and back["tvl"]["noisemod"] == "Noise modulation" and back["trend"]["hz"] == "Frequency"


def test_a_dac_only_page_whose_view_the_run_lacks_says_so_and_the_dac_checks_are_words(app):
    """plots draws "Nothing to draw in this view" (or, on the dac page's Checks, the path checks in words) where the run
    holds nothing for the page's view: the window does the same, never another of the run's views in its place."""
    c, ctl, tmp = app
    views = {"levels": {"title": "Levels", "x": {"unit": "dBFS", "log": False}, "y": {"unit": "V"},
                        "series": [{"key": "a", "label": "Level", "view": "levels", "x": [-20, -10, 0], "y": [0.2, 0.6, 2.0], "role": "measured", "channel": "L", "kind": "line"}]}}
    res = {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "graph": {"views": views},
           "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "headline": [], "clock": {},
                   "sentence": "", "pathsWords": "", "results": [],
                   "paths": [{"name": "rate", "word": "confirmed", "detail": ""}, {"name": "dop", "word": "cannot tell", "detail": ""}]}}
    out = {}
    for lab in ("Levels", "Spectrum", "Checks", "Clock"):
        # (the run on show named as the window names it: the check page never draws a run it has let go)
        body = ("QA.S.results.dac = { runId: 'x', results: " + json.dumps(res) + " }; QA.S.server.current = Object.assign({}, QA.S.server.current, { dac: 'x' });"
                " QA.S.server.view.page = 'dac'; QA.S.server.settings.dac.view = "
                + json.dumps(lab) + "; QA.S.ui.dacView = {}; QA.graph.invalidate(); QA.graph.render('dac'); var M = QA.graph.model();"
                " return { v: QA.graph.dacView('dac'), m: M ? M.dacView : null, empty: document.getElementById('plotEmpty').innerHTML };")
        out[lab] = window(tmp, body, ctl.state(), c.schema())
        want = _plots_view("dac", res, dict(ctl.settings["dac"], view=lab))
        assert out[lab]["v"] == want, (lab, out[lab], want)
    assert out["Levels"]["m"] == "levels" and out["Levels"]["empty"] == ""
    for lab in ("Spectrum", "Clock"):
        assert out[lab]["m"] is None and out[lab]["empty"].startswith("Nothing to draw in this view for this run: it draws Levels"), out[lab]
    assert out["Checks"]["m"] is None and out["Checks"]["empty"] == "The path checks: DAC runs at the rate sent, confirmed; DoP decoding, cannot tell."      # the registry's names (changed on purpose), out["Checks"]
    # the run let go (no run on show), its page's reply still on its way: the graph never draws it
    body = ("QA.S.results.dac = { runId: 'x', results: " + json.dumps(res) + " }; QA.S.server.current = Object.assign({}, QA.S.server.current, { dac: null });"
            " QA.S.server.view.page = 'dac'; QA.S.server.settings.dac.view = 'Levels'; QA.S.ui.dacView = {}; QA.graph.invalidate();"
            " QA.graph.render('dac'); var M = QA.graph.model(); return { m: M ? M.dacView || M.kind || 'drawn' : null };")
    assert window(tmp, body, ctl.state(), c.schema())["m"] is None


# ---- every standing, interval, bound and volts beside a level, as the readings table prints them ---------------------

def _made(readings, **dac):
    d = {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "clock": {}, "sentence": "", "pathsWords": "",
         "paths": [], "headline": list(dict.fromkeys(r["key"] for r in readings)),
         "results": [{"procedure": "made", "readings": readings}]}
    d.update(dac)
    return {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "graph": {"views": {}}, "dac": d}


def _rd(key, value, unit, word, channel="", **kw):
    r = {"key": key, "label": key.capitalize(), "value": value, "unit": unit, "channel": channel, "bound": None, "reason": None,
         "standing": {"word": word} if word else None}
    r.update(kw)
    return r


def _tiles_against_cells(c, ctl, tmp, res):
    """Each tile row of the made result read back, against app.dacviews.cell on the same reading: the figure with its unit,
    then the words under it, which the cell has in brackets ("; " where the tile has " · ")."""
    ans = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd');", ctl.state(), c.schema())
    assert ans["bad"] == [], ans["bad"]
    levels = DV._Levels(res)
    tiles = {t["key"]: t for t in ans["tiles"]}
    seen = []
    for r in res["dac"]["results"][0]["readings"]:
        t = tiles["dac_" + re.sub(r"[^A-Za-z0-9]", "_", r["key"])]
        row = next(x for x in t["rows"] if x["ch"] == (r["channel"] or "L R"))
        win = (row["val"] + (" " + row["unit"] if row["unit"] else "") + (" (" + row["sub"].replace(" · ", "; ") + ")" if row["sub"] else ""))
        assert win.replace("\xa0", " ") == DV.cell(r, levels).replace("\xa0", " "), (r["key"], r["channel"], row)
        seen.append((r["key"], r["channel"], row))
    return seen


def test_every_standing_bound_interval_and_level_reads_as_the_readings_table_has_it(app):
    c, ctl, tmp = app
    # full scale: L2 raised by L1's distance under 0 dBFS [design 9.1], 2.108 V
    l1, l2 = -0.5, 1.99
    rs = [_rd("level", -20.0, "dBFS", "verified", "L"), _rd("level", -60.0, "dBFS", "bound", "R", bound="<"),
          _rd("second", -110.0, "dBc", "interval", interval=[-113.52, -107.5]),
          _rd("third", -120.0, "dBc", "interval", interval=[None, -114.0]),
          _rd("dsd", -6.0, "dB SA-CD", "limited by the test signal", interval=[-7.0, -5.0]),
          _rd("noise", -118.0, "dBFS", "limited by the analyzer"),
          _rd("thdn", -105.123, "dB", "not judged"),
          _rd("over", 3.0, "dBFS", None, bound=">")]
    assert {r["standing"]["word"] for r in rs if r["standing"]} == set(DM.STANDINGS)       # every standing there is
    res = _made(rs, l1Dbfs=l1, l2V=l2, record={"l1Dbfs": l1, "l2V": l2}, sacdV=0.5)
    rows = {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, res)}
    # and against arithmetic of its own: −20 dBFS of 2.108 V is 211 mV; −60 is 2.11 mV; −118 is 2.65 µV; −6 dB SA-CD of 0.5 V is 251 mV
    fs = l2 * 10 ** (-l1 / 20)
    assert abs(fs - 2.108) < 0.001 and abs(fs * 10 ** (-1) - 0.211) < 0.0005 and abs(0.5 * 10 ** (-6 / 20) - 0.251) < 0.0005
    assert rows[("level", "L")]["sub"] == "211 mV · verified"
    assert rows[("level", "R")]["val"].startswith("<") and rows[("level", "R")]["sub"] == "< 2.11 mV · a bound"
    assert rows[("second", "")]["sub"] == "between −114 and −107 dBc"             # each end rounded outward
    assert rows[("third", "")]["sub"] == "at most −114 dBc, perhaps nothing"
    assert rows[("dsd", "")]["unit"] == "dB SA-CD" and rows[("dsd", "")]["sub"] == "251 mV · limited by the test signal; between −7 and −5 dB SA-CD"
    assert rows[("noise", "")]["sub"] == "2.65 µV · limited by the analyzer"
    assert rows[("thdn", "")]["sub"] == "not judged"
    assert rows[("over", "")]["val"].startswith(">") and rows[("over", "")]["sub"].startswith("> ")


def test_dsd_levels_take_their_volts_from_the_dop_check_s_offsets_alone(app):
    """No output at 0 dB SA-CD given: each channel's comes from the DoP check, its offset against the full scale it was
    given (L), or against L2 at L1 where it was given none (R)."""
    c, ctl, tmp = app
    l1, l2 = 0.0, 2.0
    dop = {"name": "dop", "word": "confirmed", "detail": "",
           "figures": {"fullScaleV": None, "channels": {"L": {"offsetDb": -6.0}, "R": {"offsetDb": -3.0}}}}
    rs = [_rd("dsd", -10.0, "dB SA-CD", "verified", "L"), _rd("dsd", -10.0, "dB SA-CD", "verified", "R")]
    res = _made(rs, l1Dbfs=l1, l2V=l2, record={"l1Dbfs": l1, "l2V": l2}, paths=[dop])
    rows = {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, res)}
    # L: 2 V lowered 6 dB is 1.00 V at 0 dB SA-CD, −10 dB under it 317 mV; R: 3 dB, 1.42 V, then 448 mV
    assert rows[("dsd", "L")]["sub"] == "317 mV · verified" and rows[("dsd", "R")]["sub"] == "448 mV · verified"
    # the path check is named by the format's own name (since 0.14.0 a row of the check page's summary)
    from app import present as PR
    p = PR.present("dac", {"results": res, "runId": "r1", "appVersion": "0.14.0"})
    assert [x["name"] for x in p["summary"]["rows"] if x["kind"] == "check"] == ["DoP decoding"]


def test_a_headline_figure_with_no_reading_takes_its_unit_from_one_or_is_a_dash_with_its_title(app):
    c, ctl, tmp = app
    rs = [_rd("thdn", -100.0, "dB", "verified", "L")]
    res = _made(rs)
    res["dac"]["headline"] = ["thdn", "mystery"]
    res["channels"] = {"L": {"thdn": -100.0, "mystery": 3.0}, "R": {"thdn": -101.0, "mystery": 4.0}}
    res["dac"]["channelBounds"] = {"R": {"thdn": "<"}}
    ans = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd');", ctl.state(), c.schema())
    assert ans["bad"] == [], ans["bad"]
    tiles = {t["key"]: t for t in ans["tiles"]}
    r = next(x for x in tiles["dac_thdn"]["rows"] if x["ch"] == "R")
    assert r["val"].replace("\xa0", " ") == "< −101" and r["unit"] == "dB" and r["sub"] == "a bound"
    assert all(x["val"] == "—" and x["unit"] == "" and x["sub"] == x["title"] and "unit" in x["sub"] for x in tiles["dac_mystery"]["rows"])


# ---- the self-test ---------------------------------------------------------------------------------------------------

def test_the_self_test_visits_the_new_pages_and_runs_each_from_a_simulated_dac(tmp_path):
    t = selftest_table(tmp_path)
    for m in ST.DAC_ONLY:
        assert "page " + m in t["demo"]
    runs = [n for n in t["demo"] if "from the DAC" in n or n.startswith("DAC: device and path")]
    # the last of the sequence: the seven DAC runs (Intermodulation since 0.52.0), Level & distortion read at two widths among them
    # (since 0.12.0's fix round the step reads Noise & hum, Intermodulation and Readings over time from the DAC too)
    assert len(runs) == 7 and runs == [n for n in SEQUENCE[-9:] if n in runs] and any(n.startswith("Level & distortion, Noise & hum, Intermodulation and Readings over time at 1280") for n in SEQUENCE[-9:])
    for title in ("DAC: device and path", "Level & distortion", "Intermodulation played from the DAC", "Noise modulation", "Out-of-band tests", "Low-level signals", "J-test & jitter"):
        assert any(n.startswith(title) for n in runs), title
    shard = {n: s for s in t["shards"] for n in s["steps"]}
    alone = [n for n in t["demo"] if n.startswith("Impulse & step response from a test file")]      # (played as a test file alone)
    assert len(alone) == 1 and shard[alone[0]]["name"] == "dacfile" and alone[0] in SEQUENCE[-9:]
    assert {shard[n]["name"] for n in runs} == {"dac", "dacmore"}
    assert "hookup confirmed" in shard[runs[0]]["setup"] and "the DAC checked" in shard[runs[3]]["setup"]
    assert all(not n.startswith(("DAC:", "Level & distortion played", "Intermodulation played")) for n in t["hw"])       # never on the real analyzer's sequence


# ---- what the analysis reports beside the headline [design 10.2 X12, 7.3, 8.5] -------------------

def _more_rows_said(tile, rs):
    """Each channel's row of a reading beside the headline, as the window prints it: the figure (a bound after its
    sign) with its unit, or a dash whose reason stands in full beside it and is its title."""
    for r in rs:
        row = next(x for x in tile["rows"] if x["ch"] == (r["channel"] or "L R"))
        if r["value"] is None:
            assert row["val"] == "—" and row["sub"] == r["reason"] == row["title"] and row["unit"] == "", row
        else:
            # a bound rounded outward, so it holds its figure (dac.text.bound)
            assert row["val"] == ((r["bound"] + " ") if r["bound"] else "") + T.sig(r["value"], toward=T.TOWARD.get(r["bound"])) and row["unit"] == r["unit"], (row, r)
            assert ("a bound" in row["sub"]) == bool(r["bound"]), row


def test_the_peaks_test_s_products_lines_pilots_and_averages_are_shown_and_the_self_test_s_choice_has_views(app):
    """The self-test's quick choice for Out of band (selftest.js DAC_QUICK) has views to draw. Its run, as its page
    gives it (since 0.13.0 from its presentation): the peaks test's products a table, a row each fraction of the rate,
    each figure as its reading (a bound after its sign) and the table saying once what "against the lower copy" means,
    the level step its own; each line at an odd multiple a row of Every reading with what lies there on a linear DAC;
    under the stream check, each part played between pilots with what its pilots found, in one of the four words; each
    part's blocks' overlap and averages in effect in Every reading. Planted: a pair's product on a tone's image is a
    dash with its reason in full there; a pilots' word not of the four is never printed as it came."""
    from app import present as PR
    c, ctl, tmp = app
    choice = selftest_table(tmp)["dacQuick"]["oob"]
    assert choice != QUICK["oob"]
    dac_checked(ctl)
    c.set(oob=choice)
    run_through(c, "oob")
    got = c.results("oob")
    res, p = got["results"], got["present"]
    assert any(finite_ys(v) for v in res["graph"]["views"].values()), (choice, list(res["graph"]["views"]))
    _, ans = presented(tmp, c, ctl, "oob", got)
    assert ans["errors"] == [] and ans["read"]["bad"] == [] and ans["read"]["tiles"] == 0
    readings = [r for q in res["dac"]["results"] for r in q["readings"]]
    peaks = next(x for x in p["tables"] if x["id"] == "peaks")
    keys = list(dict.fromkeys(r["key"] for r in readings if r["key"].startswith("peaksProducts:")))
    assert keys and len(peaks["rows"]) == len(keys)
    from app import present_pages as PPG
    col = {"L": peaks["head"].index("L", 3), "R": peaks["head"].index("R", 4)}       # (the products' own columns)
    for key in keys:
        row = next(x for x in peaks["rows"] if x[0].lower() == PPG._peaks_row(key.split(":")[1])[1].lower())
        for r in (r for r in readings if r["key"] == key and r["value"] is not None):
            said = ((r["bound"] + " ") if r["bound"] else "") + T.sig(r["value"], toward=T.TOWARD.get(r["bound"])) + " " + r["unit"]
            assert row[col[r["channel"]]] == said, (key, r["channel"], said, row)
    from app import dacsource as DS
    step = DS.PEAKS_REF_UNDER_DB
    assert DS._peaks_over_db(4) - DS.PEAKS_REF_DBFS == pytest.approx(step, abs=1e-9)
    assert f"the same tone {T.db(step)} lower" in peaks["note"], peaks["note"]
    every = [(sec["title"], row, sec.get("notes") or []) for sec in p["record"] for row in sec["rows"]]
    for r in readings:
        if r["key"].startswith("peaksLine:"):
            label = r["label"]
            assert any(row[0].startswith(label) for _, row, _ in every), label
    # the pilots around each part that had them, in the four words, in the stream check's evidence
    cont = next(q for q in res["dac"]["paths"] if q["name"] == "continuity")
    pil = {k: v["pilots"] for k, v in cont["figures"]["parts"].items() if v.get("pilots")}
    assert pil, "the peaks test plays parts between pilots"
    row = next(r for r in p["checkTable"]["run"] if r["family"] == "continuity")
    ev = json.dumps(row["evidence"], ensure_ascii=False)
    names = {s["id"]: s["name"] for s in p["stimuli"]}
    for part, q in pil.items():
        assert names[part] in ev and q["word"] in WORDS, (part, names[part])
    # each part's blocks' overlap and averages in effect, in Every reading, as the record words them
    rec_text = json.dumps(p["record"], ensure_ascii=False)
    for part, e in res["dac"]["record"]["points"].items():
        if e.get("effectiveAverages") is not None:
            assert DV._averaging_words(e) in rec_text, (part, DV._averaging_words(e))
    # planted: a pair's product on a tone's image, its reason whole in Every reading; a pilots' word not of the four
    from dac.meas import spectra as SP
    planted = json.loads(json.dumps(got))
    why = SP._image_words((84000.0, 2, -1, 12000.0), 48000.0)
    planted["results"]["dac"]["results"][0]["readings"] += [
        DM.dash("pairProduct:hf:1f1+3f2", "Product f1 + 3f2 at 84000 Hz, order 4, pair hf", "dB", why, channel="L",
                notes=("order 4", "left out of the products' sum", SP.NOT_BEYOND)).to_json()]
    part = next(iter(pil))
    # (the run's list of path checks and the continuity procedure's own, which the page reads: both planted)
    for pc in [q for q in planted["results"]["dac"]["paths"] if q["name"] == "continuity"] + [
            k for q in planted["results"]["dac"]["results"] for k in q.get("checks") or [] if k.get("name") == "continuity"]:
        pc["figures"]["parts"][part]["pilots"]["word"] = "passed"
    p2 = PR.present("oob", dict(planted, results=planted["results"]))
    text = json.dumps(p2["record"], ensure_ascii=False)
    assert "Product f1 + 3f2 at 84000 Hz, order 4, high-frequency pair" in text and "can't be told apart" in text
    row = next(k for k in p2["checkTable"]["run"] if k["family"] == "continuity")
    ev = row["evidence"].get("shown") or row["evidence"]
    said = [x for x in ev["rows"] if x[0] == next(s["name"] for s in p2["stimuli"] if s["id"] == part)]
    assert said and all("confirmed" not in str(x) and "passed" not in str(x) and "no word the program knows" in str(x) for x in said), said


def test_a_view_chosen_on_one_run_is_never_the_next_run_s_and_the_run_before_is_never_drawn_while_another_is_read(app):
    """One state for the view: a view the Graph setting names is that setting; any other, clicked on one run, is that run's
    alone and gives way to a Graph chosen in the Display panel since. While another run is read, nothing of the run before
    is drawn, nor its view buttons."""
    import copy
    import test_present_dacpages as TP
    c, ctl, tmp = app
    r = TP.rec("dc_nmod")
    got = {"runId": "r0001", "results": r["results"], "present": TP.pres("dc_nmod"), "analysis": "as measured"}
    got2 = copy.deepcopy(got)
    got2["runId"] = "r0002"
    js = ("QA.S.results.nmod = " + json.dumps(got) + "; QA.S.server.view.page = 'nmod'; QA.S.server.current.nmod = 'r0001';"
          " var map = QA.DAC_VIEW_MAP.nmod, own = Object.keys(map).map(function (k) { return map[k]; });"
          " var other = QA.present.of('nmod').views.map(function (v) { return v.id; }).filter(function (v) { return own.indexOf(v) < 0; })[0];"
          " var set0 = QA.present.view('nmod'); QA.present.choose('nmod', other); var a = QA.present.view('nmod');"
          " QA.S.results.nmod = " + json.dumps(got2) + "; QA.S.server.current.nmod = 'r0002'; var b = QA.present.view('nmod');"
          " QA.present.choose('nmod', other); var c1 = QA.present.view('nmod');"
          " var lab = Object.keys(map).filter(function (k) { return map[k] !== set0; })[0]; QA.S.server.settings.nmod.view = lab;"
          " var d = QA.present.view('nmod'); QA.S.server.settings.nmod.view = Object.keys(map).filter(function (k) { return map[k] === set0; })[0];"
          # (the panel's choice back to the setting the click was made under: the clicked view never comes back)
          " var e = QA.present.view('nmod');"
          " QA.S.server.current.nmod = 'r0003'; QA.graph.invalidate(); QA.graph.render('nmod'); var M = QA.graph.model('nmod');"
          " var line = QA.pages.runLine('nmod');"
          " return { other: other, set0: set0, a: a, b: b, c: c1, d: d, e: e, line: line, want: map[lab], model: !!M,"
          " head: document.getElementById('graphHead').innerHTML, errors: QA.errors };")
    ans = window(tmp, js, ctl.state(), c.schema())
    assert ans["other"] and ans["errors"] == [], ans
    assert ans["a"] == ans["other"] and ans["b"] == ans["set0"] and ans["c"] == ans["other"] and ans["d"] == ans["want"], ans
    assert ans["e"] == ans["set0"], ans
    # (while run r0003 is read, the run line names it, never the run before's number)
    assert ans["line"].startswith("Run r0003 · being read") and "r0002" not in ans["line"], ans["line"]
    assert not ans["model"] and 'data-act="present-view"' not in ans["head"] and 'data-act="dac-view"' not in ans["head"], ans


def test_a_reading_kept_only_in_channels_reads_its_unit_once_on_the_card_and_in_detail(app):
    """An older record's channel figure, kept in channels and its bound in channelBounds, converted to ps as the other
    channel's: "< 9.6 ps", never "< 9.6 ps ns"."""
    import test_present_dacpages as TP
    c, ctl, tmp = app
    r = TP.rec("dc_jtest")
    d = r["results"]["dac"]
    key = next(x["key"] for p in d["results"] for x in p["readings"] if x["key"].startswith("jitterSkirt:hi:") and x["key"].count(":") == 2)
    p = next(q for q in d["results"] if any(x["key"] == key for x in q["readings"]))
    old = next(x for x in p["readings"] if x["key"] == key and x["channel"] == "R")
    p["readings"] = [x for x in p["readings"] if not (x["key"] == key and x["channel"] == "R")]
    r["results"]["channels"].setdefault("R", {})[key] = old["value"]
    d.setdefault("channelBounds", {}).setdefault("R", {})[key] = "<"
    got = {"runId": "r0001", "results": r["results"], "present": TP.pres("dc_jtest", r), "analysis": "as measured"}
    js = ("QA.S.results.jtest = " + json.dumps(got) + "; QA.S.server.view.page = 'jtest'; QA.S.server.current.jtest = 'r0001';"
          " QA.S.ui.presentDetail = { jtest: { run: 'r0001', fig: " + json.dumps(key) + " } };"
          " return { html: QA.tiles('jtest') };")
    ans = window(tmp, js, ctl.state(), c.schema())
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", ans["html"])))
    assert "ps ns" not in text and re.search(r"< 9\.6 ps", text), re.findall(r".{40}ps ns.{10}", text)[:4]


def test_a_card_measured_with_no_figure_is_said_one_way_above_the_cards_and_in_the_figures(app):
    import test_present_dacpages as TP
    c, ctl, tmp = app
    got = {"runId": "r0001", "results": TP.rec("dc_jtest")["results"], "present": TP.pres("dc_jtest"), "analysis": "as measured"}
    js = ("QA.S.results.jtest = " + json.dumps(got) + "; QA.S.server.view.page = 'jtest'; QA.S.server.current.jtest = 'r0001';"
          " QA.S.ui.presentDetail = { jtest: { run: 'r0001', fig: '*' } }; return { html: QA.tiles('jtest') };")
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", window(tmp, js, ctl.state(), c.schema())["html"])))
    assert "Measured, no figure: Sidebands as jitter, the largest" in text, text[:400]
    row = re.search(r"Sidebands as jitter, the largest — — ([^.]*?)(?: Skirt| $)", text)
    assert row and row.group(1).startswith("measured, no figure") and "not measured" not in row.group(1), row and row.group(1)
