"""Before a run, the line under a DAC page's title and the navigator name the DAC's route and format, never an analogue
tone on the analyzer's outputs; a DAC's own page with no digital source chosen says one is needed; an analogue page with
the analyzer as the source keeps its analogue words [design 12.4]."""
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import DEVICE, window_js, app     # noqa: E402,F401  (app: the fixture)


def _lines(c, ctl, tmp):
    body = ("var out = {}; QA.MEAS.forEach(function (p) { QA.S.server.view.page = p; out[p] = QA.pages.runLine(p); });"
            " out._nav = QA.pages.nav(); return out;")
    ans = window_js(tmp, body, ctl.state(), c.schema())
    nav = {p: html.unescape(s) for p, s in re.findall(r'data-page="(\w+)"[^>]*><span class="grow"><b>[^<]*</b><small class="num">(.*?)</small>', ans["_nav"])}
    return {k: html.unescape(v) for k, v in ans.items() if k != "_nav"}, nav


ANALOGUE = re.compile(r"dBV|OUT\+|on both channels|at the device")


def test_the_dac_pages_before_a_run_name_the_route_on_every_route(app):
    c, ctl, tmp = app
    only = ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse")
    capable = ("thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend")
    c.set(dac={"source": "Audio device", "device": DEVICE})
    lines, nav = _lines(c, ctl, tmp)
    for p in only + capable:
        assert lines[p].startswith("Not run yet") and not ANALOGUE.search(lines[p]), (p, lines[p])
        assert "Sharp-filter DAC" in lines[p] and "PCM 48 kHz 24-bit" in lines[p], (p, lines[p])
    for p in capable:
        assert "Audio device, Sharp-filter DAC · PCM 48 kHz 24-bit" in nav[p] and not ANALOGUE.search(nav[p]) and " out" not in nav[p], (p, nav[p])
    c.set(dac={"source": "Test files"})                # this computer plays them (dac.player's default)
    lines, nav = _lines(c, ctl, tmp)
    for p in only + capable:
        assert "signals this computer plays to the DAC" in lines[p] and not ANALOGUE.search(lines[p]), (p, lines[p])
        assert "file" not in lines[p], (p, lines[p])
    for p in capable:
        assert "File playback, automatic · PCM 48 kHz 24-bit" in nav[p], (p, nav[p])
    c.set(dac={"source": "Test files", "player": "I play them"})
    lines, nav = _lines(c, ctl, tmp)
    for p in only + capable:
        assert "test files you play" in lines[p] and not ANALOGUE.search(lines[p]), (p, lines[p])
    for p in capable:
        assert "File playback, manual · PCM 48 kHz 24-bit" in nav[p], (p, nav[p])
    # no digital source chosen: the DAC's own pages say one is needed; the others are the analogue pages again
    c.set(dac={"source": "Analyzer outputs"})
    lines, nav = _lines(c, ctl, tmp)
    for p in only:
        # (0.39.0, fix 2 item 14: Generator chosen said one way: the analyzer plays, this page not in use, the way to a DAC)
        assert "to measure a DAC, choose Audio device or File playback" in lines[p] and not ANALOGUE.search(lines[p]), (p, lines[p])
    assert "dBV" in lines["thd"] and ("out" in nav["thd"] or "dBV" in nav["thd"])
