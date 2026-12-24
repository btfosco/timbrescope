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


def lines(of):
    """The line a setting's popover gives each choice (app/ui/terms.json, choiceLines)."""
    doc = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))
    return next(c["lines"] for c in doc["choiceLines"] if of in c["of"])


def text(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))


def options(h, key):
    """The choices of imd.<key> as offered, [(value, name)]: a pulldown's entries, or segmented buttons (two to four)."""
    sel = re.search(r'<select data-set="imd\.' + key + r'"[^>]*>(.*?)</select>', h, re.S)
    if sel is None:
        return re.findall(r'<button type="button" data-set="imd\.' + key + r'" data-v="([^"]*)"[^>]*>([^<]*)</button>', h) or None
    return re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)</option>', sel.group(1)) if sel else None


def test_maximum_imd_order_for_three_tones_offers_standard_and_2_and_reads_a_kept_order_as_standard(app):
    c, ctl, tmp = app
    bench(c, ctl)
    h = panel(c, ctl, tmp, std="Three-tone", maxOrder="Standard")
    assert options(h, "maxOrder") == [("Standard", "Standard: 2nd and 3rd"), ("2", "2nd only")]
    assert "set for another IMD type" not in text(h)
    h = panel(c, ctl, tmp, maxOrder=2)
    assert "set for another IMD type" not in text(h)
    for kept, word in ((3, "3rd"), (7, "7th")):
        h = panel(c, ctl, tmp, maxOrder=kept)
        assert f"⚠ The {word} order was set for another IMD type. Here it is treated as Standard: orders 2 and 3, including the triple beats." in text(h)
        assert not re.search(r'data-set="imd\.maxOrder" data-v="[^"]*" class="on"', h)                       # (neither is pressed)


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
    assert "✗ At most 341 fit at this FFT size and rate: more would leave too few gaps between the tones for the distortion to be read. Choose a larger FFT size, or fewer tones." in h
    assert "Crest factor" not in h
    card = run(tmp, c, ctl, "return QA.playText('imd');")
    assert card == "nothing: 3412 tones asked, and at most 341 fit at this FFT size and rate", card
    h = text(panel(c, ctl, tmp, mtCount=31.0))
    assert "Up to 341 tones fit at this FFT size and sample rate" in h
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
    assert "Plays 9 kHz " in h and "Plays 10.05 kHz · f2 − f1 at 1.05 kHz " in h, h
    assert "Plays 20 kHz · f3 − f2 − f1 at 950.7 Hz " in h, h
    h = text(panel(c, ctl, tmp, tf1=9000.0, tf2=12000.0, tf3=15000.0))
    assert "· f2 + f1 − f3 at 6 kHz " in h, h
    h = text(panel(c, ctl, tmp, tf1=5000.0, tf2=7000.0, tf3=12000.0))
    assert "Plays 12 kHz " in h and "f3 − f2 − f1" not in h.split("Upper tone frequency")[1].split("Middle tone level")[0]
    # a tone at 0.45 of the rate or above (the settings refuse one; the state as a window would hold it otherwise): the
    # field says the run's refusal
    st = ctl.state()
    st["settings"]["imd"].update(tf1=9000.0, tf2=10050.0, tf3=30000.0)
    h = text(html.unescape(window_js(tmp, "return QA.panels('imd');", st, c.schema())))
    assert "✗ Above what 48 kHz reads (0.45 of the rate): choose a lower frequency, or a higher sample rate on the Analyzer page." in h
    # a lower tone under 20 Hz can't be typed (the settings refuse it); the state as a window would hold it otherwise
    with pytest.raises(Exception, match="imd.tf1: at least 20 Hz"):
        c.set(imd={"tf1": 15.0})
    st["settings"]["imd"].update(tf1=15.0, tf2=10050.0, tf3=20000.0)
    h = text(html.unescape(window_js(tmp, "return QA.panels('imd');", st, c.schema())))
    assert "✗ At least 20 Hz at this FFT size and sample rate. Closer to 0 Hz, the tone overlaps its mirror image in the spectrum, and the level measured is too low." in h


def test_the_reference_hints_say_what_each_reference_is(app):
    c, ctl, tmp = app
    bench(c, ctl)
    h = panel(c, ctl, tmp, std="Three-tone", ccifRef="Both, RMS")
    assert 'data-lines="imd.ccifRef, three tones"' in h
    assert [v for v, _ in options(h, "ccifRef")] == ["Both, RMS", "One tone"]
    # (three equal tones' RMS sum is 4.77 dB over one of them, and their voltages added 4.77 dB over that)
    assert lines("imd.ccifRef, three tones") == {"Both, RMS": "Three tones at −4.8 dBV count as 0 dBV.", "Both tones": "The result is 4.8 dB lower for equal tones.",
                                                "One tone": "The result is 4.8 dB higher for equal tones."}
    h = panel(c, ctl, tmp, ccifRef="Both tones")
    assert ("Both tones", "All three, summed") in options(h, "ccifRef") and "Relative to V1 + V2 + V3" in text(h)
    assert "data-lines" not in panel(c, ctl, tmp, std="CCIF").split('data-set="imd.ccifRef"')[1][:200]
    c.set(imd={"std": "Three-tone"})
    h = text(panel(c, ctl, tmp, ccifRef="One tone"))
    assert "Relative to the loudest tone as played. If the loudest tones are equal, the one with the highest frequency is the reference." in h
