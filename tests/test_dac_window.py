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
from test_window_js import window_js                 # noqa: E402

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


def test_the_dac_page_draws_the_state_s_dac_block_with_the_four_words_and_readable_levels(app):
    c, ctl, tmp = app
    _plant(c, ctl)
    st = ctl.state()
    assert [p["word"] for p in st["dac"]["checks"]] == [p["word"] for p in PATHS] and st["dac"]["l1Dbfs"] == L1
    ans = window_js(tmp, BODY_DAC, st, c.schema())
    assert ans["errors"] == []                     # (QA.unreadable reads no layout under JavaScriptCore: _readable does)
    ex = ans["extra"]
    tiles = _tiles(ex)
    words = [(label, _rows(t)[0][0]) for key, label, t in tiles if key == "dac_path"]
    # the path checks as word tiles: exactly the four words, in the checks' order, each with what was seen
    # each path check under the name the checks' registry gives it, as on every page (changed on purpose)
    assert words == [("DAC runs at the rate sent", "confirmed"), ("Output level vs maker and past runs", "not shown"), ("Bits in use, by toggling", "cannot tell"), ("No dropouts", "failed")]
    assert sorted({w for _, w in words}) == sorted(WORDS) and "passed" not in ex.lower()
    for p in PATHS:
        assert html.escape(p["detail"], quote=False).replace("'", "&#39;") in ex or p["detail"] in html.unescape(ex)
    assert 'dac-word w-failed' in ex and 'dac-word w-confirmed' in ex
    assert _readable(ex) == []
    # L1 in dBFS with the volts it makes (L2: the output at L1) and dBu beside; L2 in volts with dBV and dBu
    by = {key: _rows(t) for key, label, t in tiles}
    dbu = lambda v: DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True)    # noqa: E731
    assert by["dac_l1"] == [(DT.sig(L1), "dBFS", f"{DT.sig(L2)} V · {dbu(L2)} dBu out")]
    assert by["dac_l2"] == [(DT.sig(L2), "V", f"{DT.sig(20 * math.log10(L2), signed=True)} dBV · {dbu(L2)} dBu")]
    # full scale from the gain the check measured [design 9.1], not L2 raised by L1, which here is 0.46 dB higher; the
    # compression at full scale beside it
    fs = 10 ** (GAIN / 20)
    assert abs(20 * math.log10(L2 * 10 ** (-L1 / 20)) - GAIN) > 0.3
    assert by["dac_fs"] == [(DT.sig(GAIN, signed=True), "dBV", f"{DT.sig(fs)} V · {dbu(fs)} dBu"), (DT.sig(COMP, signed=True), "dB", "compression at full scale")]
    assert "From the gain at −20 dBFS" in html.unescape(ex)
    assert by["dac_clock"] == [("−47.1", "ppm", "its clock against the analyzer’s"), ("−0.0031", "ppm/s", "drift over the check")]
    assert by["dac_dsd"] == [("−6.02", "dB", "0 dB SA-CD against PCM full scale")]
    # the device and format as set, and the sentence of the check
    assert "Sharp-filter DAC" in ex and "PCM 48 kHz 24-bit" in ex and "The path is exact as far as these checks can show." in ex
    # what the person says [design 6.3] and the DAC as described, as typed now: nothing typed is a dash with why
    assert "The rate its display shows" in ex and "— (not given)" in ex and "— (not asked)" in ex


def test_the_dac_page_draws_the_run_on_show_and_a_dash_with_its_reason_where_l1_is_only_a_bound(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"].update(l1Dbfs=None, l1UnderDbfs=-20.0, l2V=None, l2VByChannel={})
    res["dac"].update(l1Dbfs=None, l2V=None, paths=PATHS[:1])
    st = ctl.state()
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    ans = window_js(tmp, body, st, c.schema())
    ex = ans["extra"]
    assert ans["errors"] == [] and _readable(ex) == []
    by = {key: _rows(t) for key, label, t in _tiles(ex)}
    assert by["dac_path"] == [("confirmed", "", "")]                    # the run on show's own checks, not the state's
    assert by["dac_l1"] == [("<−20", "dBFS", "under the ladder’s lowest step")]
    assert by["dac_l2"] == [("—", "", "not known while L1 is not")]
    assert by["dac_fs"][0][:2] == ("+6.02", "dBV")                     # from the gain the check read
    assert "As run r0009 played it" in ex and "48.0 kHz" in ex and "On battery" in ex and "230 V" in ex


def test_with_no_check_every_reading_is_a_dash_saying_so(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files"})
    ans = window_js(tmp, BODY_DAC, ctl.state(), c.schema())
    ex = ans["extra"]
    assert ans["errors"] == [] and _readable(ex) == []
    rows = [r for key, label, t in _tiles(ex) for r in _rows(t)]
    assert rows and all(v == "—" and s for v, u, s in rows), rows
    assert any("no DAC check" in s or "not checked" in s for v, u, s in rows)
    assert "Not checked" in ex                                         # the state's words: run the DAC check


def test_the_navigator_lists_the_dac_page_under_hardware_and_the_four_others_under_measurements(app):
    c, ctl, tmp = app
    _plant(c, ctl)
    nav = window_js(tmp, BODY_DAC, ctl.state(), c.schema())["nav"]
    hw = nav[nav.index(">Hardware<"):nav.index(">Measurements<")]
    assert 'data-page="analyzer"' in hw and 'data-page="signal"' in hw and 'data-page="dac"' in hw
    assert "Sharp-filter DAC · PCM 48 kHz 24-bit" in hw
    meas = nav[nav.index(">Measurements<"):]
    for p in ("nmod", "oob", "lowlevel", "jtest"):
        assert f'data-page="{p}"' in meas and f'data-page="{p}"' not in hw
    assert 'data-page="dac"' not in meas
    # with the analyzer's outputs, the DAC is not in use and says so
    c.set(dac={"source": "Analyzer outputs"})
    nav = window_js(tmp, BODY_DAC, ctl.state(), c.schema())["nav"]
    assert "Not in use · the analyzer plays" in nav[nav.index(">Hardware<"):nav.index(">Measurements<")]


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
    assert "its tones" in ans["tvf"] and "how long it runs" in ans["trend"]
    # a DAC-only page with the analyzer's outputs asks for a digital source
    c.set(dac={"source": "Analyzer outputs"})
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert "choose an audio device or test files" in ans["nmod"] and "choose an audio device" not in ans["thd"]
    for p in ("nmod", "oob", "lowlevel"):
        assert f'data-set="{p}.what"' in ans[p]
    assert 'data-set="jtest.bits"' in ans["jtest"]


def test_the_dac_panel_shows_dsd_rows_only_for_dsd_and_greys_384_khz_until_the_app_allows_it(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": "sim-dsd"})
    st = ctl.state()
    assert st["capture384Available"] is False
    body = """
      var S = QA.S.server.settings, out = {};
      out.pcm = QA.panels('dac');
      S.dac.format = 'DSD'; out.dsd = QA.panels('dac');
      S.dac.format = 'PCM'; QA.S.server.capture384Available = true; out.can384 = QA.panels('dac');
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
        if "dac." + k not in dsd_rows + pcm_rows + ("dac.view", "dac.player"):
            assert f'data-set="dac.{k}"' in ans["pcm"], k
    # 384 kHz: there, greyed out with why, not to be had; offered once the app allows it
    assert 'data-off="384000"' in ans["pcm"] and 'data-set="dac.capture" data-v="384000"' not in ans["pcm"]
    assert "isn’t yet confirmed" in html.unescape(ans["pcm"])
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
    assert "plays them itself, through this computer’s sound output" in files
    assert "you play them on the DAC when asked" in html.unescape(ans["person"])
    assert 'data-set="dac.player"' not in ans["device"]


def test_the_level_hint_puts_volts_and_dbu_beside_dbfs_from_the_last_check(app):
    c, ctl, tmp = app
    _plant(c, ctl, level=-1.0)
    ans = window_js(tmp, "return QA.panels('dac');", ctl.state(), c.schema())
    v = L2 * 10 ** (-L1 / 20) * 10 ** (-1.0 / 20)
    want = f"−1 dBFS is {DT.sig(v)} V RMS ({DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True)} dBu) at this DAC’s output"
    assert want not in html.unescape(ans)          # L2 raised by L1 is not the gain the check measured [design 9.1]
    v = 10 ** (GAIN / 20) * 10 ** (-1.0 / 20)
    want = f"−1 dBFS is {DT.sig(v)} V RMS ({DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True)} dBu) at this DAC’s output, from its last check’s gain."
    assert want in html.unescape(ans)
    assert f"the last check measured {DT.sig(10 ** (GAIN / 20))} V." in html.unescape(window_js(tmp, "QA.S.server.settings.dac.fullScaleV = 2; return QA.panels('dac');", ctl.state(), c.schema()))


def test_the_window_s_figures_are_written_as_the_dac_package_writes_them(app):
    c, ctl, tmp = app
    xs = [-0.5, 1.99, -47.1, -0.0031, 123456.0, 6.0, 0.000000412, 999.6, -0.99996, 0.0, 2.10847,
          # exact binary ties, which Python rounds to even and toPrecision up; and near-ties that are not ties
          100.5, 1.125, 10.25, 230.5, -100.5, 1005.0, 0.0125, 999.5, 9.995, 2.675, 6.025, 1004.5, 0.15, 1.0e-12, 3.0e20]
    ans = window_js(tmp, "return [" + ",".join(json.dumps(x) for x in xs) + "].map(function (x) { return [QA.sig(x), QA.sig(x, 3, true)]; });",
                    ctl.state(), c.schema())
    assert ans == [[DT.sig(x), DT.sig(x, signed=True) if x else "0"] for x in xs]


def test_the_recipe_sheet_takes_the_silent_measurements_from_the_state(app):
    c, ctl, tmp = app
    st = ctl.state()
    assert "noise" in st["dac"]["silent"] and "thd" not in st["dac"]["silent"]
    assert "const SILENT" not in (ROOT / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    recipe = {"name": "Two steps", "steps": [{"meas": "imd"}, {"meas": "tvl"}]}
    body = ("var r = " + json.dumps(recipe) + ", out = {};"
            " out.state = QA.recipePlays(r);"
            " QA.S.server.dac.silent = ['imd']; out.imd = QA.recipePlays(r);"
            " QA.S.server.dac.silent = ['imd', 'tvl']; out.both = QA.recipePlays(r);"
            " return out;")
    ans = window_js(tmp, body, st, c.schema())
    assert "plays nothing" not in ans["state"] and "No step plays a tone" not in ans["state"]
    assert "Step 1 plays nothing (it listens): the first tone is step 2’s." in ans["imd"]
    assert "No step plays a tone: every one listens." in ans["both"]
    # a digital source: the app's own list then names the pages a DAC plays, and the sheet follows it
    c.set(dac={"source": "Audio device"})
    st = ctl.state()
    assert set(ST.DAC_CAPABLE) <= set(st["dac"]["silent"])
    ans = window_js(tmp, "return QA.recipePlays(" + json.dumps(recipe) + ");", st, c.schema())
    assert "Every step is played by the DAC" in ans and "every one listens" not in ans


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
    assert "a DAC plays this measurement’s signals" in sheet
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
            " QA.S.server.view.page = 'tvf'; out._chain = QA.pages.titlebar(); out._errors = QA.errors.slice(); return out;")
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ans.pop("_errors") == []
    chain = html.unescape(ans.pop("_chain"))
    assert "Sharp-filter DAC, fed PCM 48 kHz 24-bit" in chain and "captured at 192 kHz" in chain and "OUT L" not in chain
    for p, a in ans.items():
        assert "PCM 48 kHz 24-bit on Sharp-filter DAC (Audio device)" in a["line"], (p, a["line"])
        assert "listen only" not in a["line"]


def test_every_guide_topic_the_dac_pieces_name_is_in_the_guide(app):
    """Each (i) on the DAC page, its panels and the 'Signal from' rows opens a topic help.json has."""
    from test_window_js import HELP
    c, ctl, tmp = app
    _plant(c, ctl)
    c.set(dac={"format": "DSD", "device": "sim-dsd"})
    body = ("var out = [QA.pages.extra('dac')]; ['dac', 'nmod', 'oob', 'lowlevel', 'jtest', 'thd', 'tvf'].forEach(function (p) {"
            " QA.S.server.view.page = p; out.push(QA.panels(p)); }); QA.S.server.settings.dac.format = 'PCM'; out.push(QA.panels('dac')); return out.join('');")
    out = window_js(tmp, body, ctl.state(), c.schema())
    topics = set(re.findall(r'data-topic="([^"]+)"', out))
    assert {"dac_source", "dac_device", "dac_format", "dac_dsd_rate", "dac_rate", "dac_capture", "dac_answers", "nmod_what", "jtest_bits"} <= topics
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
            " QA.S.server.view.page = 'pop'; out._pop = QA.pages.titlebar(); QA.S.server.view.page = 'trend'; out._trend = QA.pages.titlebar();"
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


def test_a_recipe_step_that_sets_its_own_source_is_taken_at_its_word(app):
    """[design 12.5]: a step may set its own group and the dac group. With the project's tvf fed from outside and its
    trend only listening, steps that set the analyzer as the source, or a tone, play; what a step sets stays for the
    steps after."""
    c, ctl, tmp = app
    c.set(trend={"signal": "Listen"}, tvf={"source": "Outside source"})
    st = ctl.state()
    assert "tvf.level" in c.schema()["levelSides"]
    recipes = {
        "own": [{"meas": "tvf", "settings": {"tvf": {"source": "The analyzer"}}}, {"meas": "trend", "settings": {"trend": {"signal": "Tone"}}}],
        "project": [{"meas": "tvf"}, {"meas": "trend"}],
        "second": [{"meas": "noise"}, {"meas": "trend", "settings": {"trend": {"signal": "Tone"}}}],
        "stays": [{"meas": "trend", "settings": {"trend": {"signal": "Tone"}}}, {"meas": "trend"}],
        "level": [{"meas": "tvf", "settings": {"tvf": {"level": -10}}}],                  # its own level: alone, from the analyzer
        "defaults": [{"meas": "trend", "base": "defaults"}],                             # a new project's trend plays a tone
        "dac": [{"meas": "thd", "settings": {"dac": {"source": "Audio device"}}}, {"meas": "imd"}],   # a DAC plays both
    }
    body = ("var R = " + json.dumps(recipes) + ", out = {}; Object.keys(R).forEach(function (k) {"
            " out[k] = { tones: QA.stepTones(R[k]), words: QA.recipePlays({ name: k, steps: R[k] }) }; }); return out;")
    ans = window_js(tmp, body, st, c.schema())
    assert ans["own"]["tones"] == [True, True] and "No step plays a tone" not in ans["own"]["words"]
    assert ans["project"]["tones"] == [False, False] and "No step plays a tone: every one listens." in ans["project"]["words"]
    assert ans["second"]["tones"] == [False, True] and "Step 1 plays nothing (it listens): the first tone is step 2’s." in ans["second"]["words"]
    assert ans["stays"]["tones"] == [True, True]
    assert ans["level"]["tones"] == [True]
    assert ans["defaults"]["tones"] == [True]
    assert ans["dac"]["tones"] == [False, False]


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
        line = lambda name, p: f"{name}: highest {DT.sig(p.highest_db_sacd, signed=True)} dB SA-CD, {DT.sig(p.snr_db)} dB signal to noise in 20 kHz."  # noqa: E731
        want = line("High level", h) + " " + line("Quiet", q)                     # the one chosen first
        assert want in re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", re.sub(r"<summary>[^<]*</summary>", " ", panels))), rate      # a long hint folds after its first sentence
    assert q.highest_db_sacd != PR.profile("quiet", 2822400).highest_db_sacd    # the figures follow the rate


def test_a_dsd_check_is_shown_in_db_sacd_with_its_output_at_0_db_sacd(app):
    """[design 9.2, 12.7]: for a DSD format the highest usable level is in dB SA-CD, and the output at 0 dB SA-CD (the
    DSD reference output) has its own tile, in volts with dBV and dBu; nothing is labelled dBFS or L1."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": "sim-dsd", "format": "DSD"})
    res = _generic()
    with ctl.lock:
        dev, fmt = ctl._dac_ident(ctl.settings)          # the device and format words the check is kept under
    assert fmt.startswith("DSD64")
    res["dac"].update(device={"id": dev, "name": "DSD-capable DAC", "transport": "usb"}, format=fmt, l1Dbfs=None, l2V=1.4,
                      l1DbSacd=2.5, sacdV=1.0)
    res["dac"]["record"].update(format="DSD", l1Dbfs=None, l2V=1.4, l2VByChannel={}, l1DbSacd=2.5, sacdV=1.0)
    with ctl.lock:
        ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)
    st = ctl.state()
    assert st["dac"]["l1DbSacd"] == 2.5 and st["dac"]["sacdV"] == 1.0
    body = BODY_DAC + "\n"
    ans = window_js(tmp, body, st, c.schema())
    ex = ans["extra"]
    assert ans["errors"] == [] and _readable(ex) == []
    tiles = _tiles(ex)
    labels = {key: label for key, label, t in tiles}
    by = {key: _rows(t) for key, label, t in tiles}
    dbu = lambda v: DT.sig(20 * math.log10(v / math.sqrt(0.6)), signed=True)    # noqa: E731
    assert labels["dac_l1"] == "Highest usable level" and by["dac_l1"] == [("+2.5", "dB SA-CD", f"{DT.sig(1.4)} V · {dbu(1.4)} dBu out")]
    assert labels["dac_sacd"] == "Output at 0 dB SA-CD" and by["dac_sacd"] == [("1", "V", f"0 dBV · {dbu(1.0)} dBu")]
    assert "Maximum input level (L1)" not in ex and "dBFS: RMS" not in ex and "Its output at the highest usable level" in ex
    # no sacdV: the output at 0 dB SA-CD from the DSD-to-PCM offset and the output at full scale, and said so
    body = "delete QA.S.server.dac.sacdV;" + BODY_DAC
    ex = html.unescape(window_js(tmp, body, st, c.schema())["extra"])
    by = {key: _rows(t) for key, label, t in _tiles(ex)}
    v = 10 ** (GAIN / 20) * 10 ** (-6.02 / 20)
    assert by["dac_sacd"][0][:2] == tuple(QA_si_split(v)) and "From the DSD-to-PCM offset and the output at full scale" in ex
    # a PCM page has no such tile
    c.set(dac={"format": "PCM", "device": DEVICE})
    assert 'data-tile="dac_sacd"' not in window_js(tmp, BODY_DAC, ctl.state(), c.schema())["extra"]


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
    ex = window_js(tmp, BODY_DAC, ctl.state(), c.schema())["extra"]
    by = {key: _rows(t) for key, label, t in _tiles(ex)}
    assert by["dac_l1"][0][:2] == ("+2.4", "dB SA-CD"), by["dac_l1"]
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
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    ex = window_js(tmp, body, ctl.state(), c.schema())["extra"]
    by = {key: _rows(t) for key, label, t in _tiles(ex)}
    fs = L2 * 10 ** (-L1 / 20)
    assert by["dac_fs"][0][:2] == (DT.sig(20 * math.log10(fs), signed=True), "dBV")
    assert by["dac_fs"][1] == ("—", "", "compression: not known without the gain and L2")
    assert "From the maximum input and output levels (L1, L2): no gain measured" in html.unescape(ex)
    # the gain without the check's own compression reading: L2 less the gain, as [design 9.1] words it
    res["channels"] = {"L": {"gainDbVfs": GAIN}, "R": {}}
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    by = {key: _rows(t) for key, label, t in _tiles(window_js(tmp, body, ctl.state(), c.schema())["extra"])}
    # (to the dB step, as dac.text prints it: −0.0429 dB reads −0.043)
    assert by["dac_fs"][1] == (DT.sig(20 * math.log10(L2) - GAIN, signed=True, step=DT.step_for("dB")), "dB", "L2 less the gain")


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
