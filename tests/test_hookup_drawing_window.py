"""The hookup drawn in the window: the sheet and the guide draw the app's own description of the hookup (GET /hookup's
drawing), never one worked out again in the window, in its two arrangements (across, 760 units; down, 280 units), every
word 12 units or more, and a DAC's whole chain: what plays the codes and its digital link, the DAC's named outputs, the analyzer's
named input pins with the caps on the unused legs, and the analyzer's outputs apart. The widths the window shows it at
(380, 640 and 900 px) are measured in the real window by the self-test."""
import html
import re
import sys

import pytest

from tests.test_window_js import app, run, window_js  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")

DEVICE = "sim-sharp-filter"
SHEET = """
  QA.S.server.view.page = 'thd';
  QA.S.ui.sheet = { meas: 'thd', action: 'check', checks: [], key: QA.S.server.hookup.key };
  var g = QA.guide();
  return { sheet: QA.pages.sheet(), guide: g.slice(g.indexOf('>Hookup<'), g.indexOf('>Steps<')) };"""


def _svgs(text):
    return re.findall(r'<svg class="(hk-across|hk-down)" viewBox="0 0 (\d+) (\d+)"[^>]*>(.*?)</svg>', text, re.S)


def _texts(svg):
    return [(float(fs), html.unescape(t)) for fs, t in re.findall(r'font-size: ([\d.]+)px[^>]*>([^<]*)</text>', svg)]


def test_the_sheet_and_the_guide_draw_the_app_s_own_description(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Drawn", dut="device", device="Line stage")
    c.connect()
    st = ctl.state()
    st["hookup"]["drawing"]["blocks"][1]["title"] = "Drawn from the description"
    ans = window_js(tmp, SHEET, st, c.schema())
    for where in ("sheet", "guide"):
        svgs = _svgs(ans[where])
        assert [k for k, *_ in svgs] == ["hk-across", "hk-down"], where
        assert [int(w) for _, w, _, _ in svgs] == [760, 280]
        for _, _, _, body in svgs:
            words = _texts(body)
            assert "Drawn from the description" in " ".join(t for _, t in words), where
            assert words and min(fs for fs, _ in words) >= 12, words
            assert not any("…" in t for _, t in words)
    assert "hookup-svg" not in ans["sheet"]


def test_a_dac_s_whole_chain_is_drawn_with_its_pins_and_caps(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("DAC drawn", dut="none")
    c.connect()
    c.set(path={"mode": "Unbalanced"}, dac={"source": "Audio device", "device": DEVICE, "output": "Unbalanced"})
    ans = run(tmp, c, ctl, SHEET)
    for _, _, _, body in _svgs(ans["sheet"]):
        said = " ".join(t for _, t in _texts(body))
        for w in ("This computer", "digital", "Sharp-filter DAC", "OUT L", "OUT R", "IN L+", "IN R+", "IN L− · 50 Ω cap",
                  "IN R− · 50 Ω cap", "QA403 outputs", "leave unconnected"):
            assert w in said, (w, said)
        assert body.count("<path") >= 3                 # the digital link and a lead for each channel
    assert "nothing in a DAC measurement" in html.unescape(ans["guide"]) and "hk-across" in ans["guide"]


def test_the_guide_draws_noise_and_hum_s_own_wiring_and_the_characterisation_sheet_its_first_cabling(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Noise drawn", dut="device", device="Line stage")
    c.connect()
    c.set(noise={"input": "Shorted"})
    body = """
      QA.S.server.view.page = 'noise';
      var g = QA.guide();
      return g.slice(g.indexOf('>Hookup<'), g.indexOf('>Steps<'));"""
    hook = window_js(tmp, body, ctl.state(), c.schema())
    said = " ".join(t for _, t in _texts(_svgs(hook)[0][3]))
    assert "in L+ · short to L−" in said and "nothing on them for this reading" in said
    char = ctl.characterisation()
    body = """
      QA.S.char = %s;
      QA.S.ui.charSheet = { level: 0, ticks: { unbalanced: true }, checks: [], key: '', baselineWiring: 'unbalanced' };
      return QA.pages.sheet();""" % __import__("json").dumps(char)
    sheet = window_js(tmp, body, ctl.state(), c.schema())
    assert "The first cabling" in sheet, sheet[:300]
    said = " ".join(t for _, t in _texts(_svgs(sheet)[0][3]))
    assert "IN L+ · shorting cap" in said and "leave unconnected" in said      # shorted first, as the job asks


def test_a_long_name_wraps_inside_its_box_and_marks_on_crossed_leads_do_not_share_a_place(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Long", dut="device", device="Topping_D90III_Discrete_USB_with_a_long_model_name")
    c.connect()
    c.set(path={"mode": "Unbalanced", "extL": 20, "extR": -6})
    st = ctl.state()
    from app.controller import Controller
    st["hookup"]["drawing"] = Controller.hookup_drawing_of(ctl.settings, {"swap": True})
    ans = window_js(tmp, SHEET, st, c.schema())
    across, down = _svgs(ans["sheet"])[0][3], _svgs(ans["sheet"])[1][3]
    boxed = lambda svg: [t for _, t in _texts(svg) if t != "Drawn heavier: what changes now."]      # the caption runs under the boxes
    assert all(len(t) <= 34 for t in boxed(across)) and all(len(t) <= 28 for t in boxed(down)), boxed(down)
    badges = re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="9"', across)
    marks = [t for _, t in _texts(across) if "before IN" in t]
    assert len(set(badges)) == len(badges) >= 2 and len(marks) == 2          # each mark its own place, said in the key
