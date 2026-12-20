"""The Intermodulation page's settings for Three-tone and a typed number of tones, as the window draws them: the
choices Maximum IMD order offers three tones, the tone fields' hints, the references' hints, the most tones that fit,
and the Next run card."""
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_window_js import app, bench, run        # noqa: E402,F401  (app: the fixture)


def panel(c, ctl, tmp, **imd):
    c.set(imd=imd)
    return html.unescape(run(tmp, c, ctl, "return QA.panels('imd');"))


def text(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))


def options(h, key):
    sel = re.search(r'<select data-set="imd\.' + key + r'"[^>]*>(.*?)</select>', h, re.S)
    return re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)</option>', sel.group(1)) if sel else None


def test_maximum_imd_order_for_three_tones_offers_standard_and_2_and_reads_a_kept_order_as_standard(app):
    c, ctl, tmp = app
    bench(c, ctl)
    h = panel(c, ctl, tmp, std="Three-tone", maxOrder="Standard")
    assert options(h, "maxOrder") == [("Standard", "Standard: orders 2 and 3"), ("2", "2nd only")]
    assert "Second and third order, the triple beats among them." in text(h)
    h = panel(c, ctl, tmp, maxOrder=2)
    assert "The second-order products alone: no third order, no triple beats." in text(h)
    for kept, word in ((3, "3rd"), (7, "7th")):
        h = panel(c, ctl, tmp, maxOrder=kept)
        assert f"The {word} order set for another IMD type is read as Standard here: orders 2 and 3" in text(h)
        assert 'selected' not in re.search(r'<select data-set="imd\.maxOrder"[^>]*>(.*?)</select>', h, re.S).group(1)


def test_a_three_tone_level_sweep_draws_the_triple_beats(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(imd={"std": "Three-tone", "fft": 32768, "mode": "Sweep", "from": -30.0, "to": -20.0, "step": 10.0, "floor": "Off"})
    c.run("imd", wait=True)
    got = c.results("imd")
    assert got["results"]["std"] == "Three-tone" and len(got["results"]["steps"]) == 2
    body = """QA.S.results.imd = %s; QA.S.server.view.page = 'imd'; QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('imd'); var M = QA.graph.model();
      return { kind: M.kind, dashes: M.series.map(function (s) { return String(s.dash || ''); }), chip: M.chip, hint: M.hint,
               cur: M.cursor(0).parts.map(function (p) { return p.t; }) };"""
    ans = run(tmp, c, ctl, body % json.dumps(got))
    assert ans["kind"] == "imdsweep" and ans["dashes"].count("10,3,2,3") == 2, ans["dashes"]
    assert "long dash-dot: triple beat" in ans["chip"] and ans["hint"].startswith("dB against the three tones, their RMS sum")
    assert any("· triple beat " in t for t in ans["cur"]), ans["cur"]
