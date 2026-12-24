"""The hookup sheet draws the hookup the app asks to be confirmed: the DAC's, with the analyzer's outputs unconnected,
whenever a DAC is the source, for a recipe and for Check on a page the analyzer plays; and it never says a step a DAC
plays only listens [design 12.3]."""
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import DEVICE, window_js, app     # noqa: E402,F401  (app: the fixture)
from test_window_js import with_plan     # noqa: E402

# the drawing of a DAC's hookup (pages.js QA.hookupDraw, from hookup.drawing): the analyzer's outputs drawn apart
DAC_SVG = "OUT L±, R±: leave unconnected"


def _sheet(c, ctl, tmp, action, meas, recipe=None):
    body = ((with_plan(ctl.hookup_for(recipe)["recipe"], "") if recipe else "QA.S.ui.pendingRecipe = null;") + " var hk = QA.S.server.hookup;"
            " QA.S.ui.sheet = { action: " + json.dumps(action) + ", meas: " + json.dumps(meas) + ", checks: hk.checks.map(function () { return false; }), why: false, key: hk.key };"
            " return QA.pages.sheet();")
    return html.unescape(window_js(tmp, body, ctl.state(), c.schema()))


def test_the_dac_recipes_sheets_draw_the_dac_and_say_the_dac_plays(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": DEVICE})
    assert c.hookup()["dac"] is True and not c.hookup()["confirmed"]
    for rid in ("dac-quick", "dac-aes17", "dac-posting", "dac-dsd"):
        sheet = _sheet(c, ctl, tmp, "recipe", "dac", rid)
        assert DAC_SVG in sheet, rid
        assert "Every step only listens" not in sheet and "plays nothing: it listens" not in sheet, rid
        assert "through the DAC" in sheet, rid
        assert "the DAC plays the test signals" in sheet, rid              # the app's lead, beside it


def test_check_on_an_analogue_page_with_a_digital_source_draws_the_dac_s_hookup(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": DEVICE})
    sheet = _sheet(c, ctl, tmp, "check", "fr")
    assert DAC_SVG in sheet
    assert "The analyzer will play" not in sheet and "At most" not in sheet
    assert "Frequency response plays from the analyzer’s outputs, which the DAC hookup leaves unconnected" in sheet
    # with the analyzer's outputs as the source, the analogue hookup as before
    c.set(dac={"source": "Analyzer outputs"})
    sheet = _sheet(c, ctl, tmp, "check", "fr")
    assert DAC_SVG not in sheet and "The analyzer will play" in sheet
