"""The Intermodulation page's settings for Three-tone and a typed number of tones, as the window draws them: the
choices Maximum IMD order offers three tones, the tone fields' hints, the references' hints, the most tones that fit,
and the Next run card."""
import html
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_window_js import app, bench, run, window_js        # noqa: E402,F401  (app: the fixture)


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
    assert ans["kind"] == "imdsweep" and ans["dashes"].count("10,3,2,3,2,3") == 2, ans["dashes"]
    assert "dash-dot-dot: triple beat" in ans["chip"] and ans["hint"].startswith("dB against the three tones, their RMS sum")
    assert any("· triple beat " in t for t in ans["cur"]), ans["cur"]


def test_a_typed_count_s_field_card_and_hint_say_what_is_true(app):
    c, ctl, tmp = app
    bench(c, ctl)
    h = text(panel(c, ctl, tmp, std="Multitone", fft=32768, mtSpacing="Number of tones", mtCount=3412.0))
    assert "At most 341 fit at this FFT size and rate: more would leave too few gaps between the tones for the distortion to be read." in h
    assert "Crest factor about" not in h and "logarithmically spaced" in h
    card = run(tmp, c, ctl, "return QA.playText('imd');")
    assert card == "nothing: 3412 tones asked, and at most 341 fit at this FFT size and rate", card
    h = text(panel(c, ctl, tmp, mtCount=31.0))
    assert "From 2 to 341 at this FFT size and rate" in h
    assert run(tmp, c, ctl, "return QA.playText('imd');").startswith("31 tones at once, logarithmically spaced")


def test_each_tone_says_why_it_has_nothing_to_draw_for_two_tones(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(imd={"std": "Multitone", "fft": 32768, "mtSpacing": "Number of tones", "mtCount": 2.0, "mtExtra": "Off"})
    c.run("imd", wait=True)
    c.set(imd={"view": "Distortion against frequency", "mtRef": "Each tone"})
    got = c.results("imd")
    body = """QA.S.results.imd = %s; QA.S.server.view.page = 'imd'; QA.report = function (where, e) { throw e; };
      document.getElementById('plot').clientWidth = 0; QA.graph.render('imd');
      return [QA.graph.model() === null, document.getElementById('plotEmpty').innerHTML];"""
    none, words = run(tmp, c, ctl, body % json.dumps(got))
    assert none and words.startswith("Each tone needs a tone with a neighbour on either side, and this run played 2 tones"), words


def test_the_tone_fields_quote_the_tones_as_played_the_right_triple_beat_and_a_refusal(app):
    c, ctl, tmp = app
    bench(c, ctl)
    h = text(panel(c, ctl, tmp, std="Three-tone", fft=65536, tf1=9000.0, tf2=10050.0, tf3=20000.0))
    # the tones as they play on their bins (app/imd.py three_tones): the triple beat at 950.7 Hz, as the run reads it
    assert "Plays 9 kHz." in h and "Plays 10.05 kHz; f2 − f1 lands at 1.05 kHz." in h, h
    assert "Plays 20 kHz; the triple beat f3 − f2 − f1 lands at 950.7 Hz." in h, h
    h = text(panel(c, ctl, tmp, tf1=9000.0, tf2=12000.0, tf3=15000.0))
    assert "the triple beat f2 + f1 − f3 lands at 6 kHz." in h, h
    h = text(panel(c, ctl, tmp, tf1=5000.0, tf2=7000.0, tf3=12000.0))
    assert "Plays 12 kHz." in h and "triple beat" not in h.split("Upper tone frequency")[1].split("Middle tone level")[0]
    # a tone at 0.45 of the rate or above (the settings refuse one; the state as a window would hold it otherwise): the
    # field says the run's refusal
    st = ctl.state()
    st["settings"]["imd"].update(tf1=9000.0, tf2=10050.0, tf3=30000.0)
    h = text(html.unescape(window_js(tmp, "return QA.panels('imd');", st, c.schema())))
    assert "Above what 48 kHz reads (0.45 of the rate)" in h
    # a lower tone under 20 Hz can't be typed (the settings refuse it); the state as a window would hold it otherwise
    with pytest.raises(Exception, match="imd.tf1: at least 20 Hz"):
        c.set(imd={"tf1": 15.0})
    st["settings"]["imd"].update(tf1=15.0, tf2=10050.0, tf3=20000.0)
    h = text(html.unescape(window_js(tmp, "return QA.panels('imd');", st, c.schema())))
    assert "At least 20 Hz at this FFT size and rate: nearer 0 Hz its lobe meets its own image" in h


def test_the_reference_hints_say_what_each_reference_is(app):
    c, ctl, tmp = app
    bench(c, ctl)
    h = text(panel(c, ctl, tmp, std="Three-tone", ccifRef="Both, RMS"))
    assert "No standard fixes a reference for three tones." in h and "This one takes all three together, the root of the sum of their squares." in h
    assert "as CCIF’s pair is read" not in h
    h = text(panel(c, ctl, tmp, ccifRef="Both tones"))
    assert "The three voltages added, as set for CCIF: 4.8 dB below the RMS reference for equal tones." in h
    h = text(panel(c, ctl, tmp, ccifRef="One tone"))
    assert "One tone: the loudest as played (the upper if equal)" in h
