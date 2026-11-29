"""The window's side of the bench stops: a connector name followed by an ASCII hyphen set apart whole; the guide's
Noise & hum sentence made from the very setting its drawing is; a loopback between balanced and unbalanced said as the
drawing says it, never as a device's hookup; how long a recipe step's reading takes, from that step's own settings;
common mode's estimate counting every pass; the creator's instruction kept as typed through a redraw."""
import html
import json
import sys

import pytest

from tests.test_window_js import app, run, window_js  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")

GUIDE = """
  QA.S.server.view.page = '%s';
  var g = QA.guide();
  return g.slice(g.indexOf('>Hookup<'), g.indexOf('>Steps<'));"""


def test_a_connector_before_an_ascii_hyphen_is_set_apart_whole(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Banner", dut="device", device="Line stage")
    c.connect()
    prompt = {"n": 1, "text": "x", "needs": None, "head": "check the leads", "caution": ["Leave IN L- as it is."],
              "steps": ["Unplug IN L."], "notes": ["IN L-, IN L and IN L+ stay apart."], "emphasis": ["IN L"]}
    b = window_js(tmp, "var job = { id: 'j1', state: 'waiting', kind: 'run', progress: { measurement: 'thd', index: 0, of: 1 },"
                       " prompt: " + json.dumps(prompt) + " }; return QA.waitBanner(job);", ctl.state(), c.schema())
    assert '<b class="conn">IN L</b>-' not in b and "IN L- as it is" in b             # never half a name set apart
    assert '<b class="conn">IN L</b> and IN L+' in b                        # IN L, not inside IN L+


@pytest.mark.parametrize("how,want", [
    ("Shorted", "one short across each input’s + and − legs"),
    ("Terminated", "one 600 Ω resistor across each input’s + and − legs"),
    ("Generator, silent", "the analyzer’s outputs stay on the device’s inputs, playing nothing"),
    ("Not stated", "is not stated (The device’s input, under Noise & hum)")])
def test_the_guide_s_noise_sentence_is_made_from_its_setting(app, how, want):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Noise", dut="device", device="Line stage")
    c.connect()
    c.set(path={"mode": "Balanced"}, noise={"input": how, "inputOhms": 600})
    g = html.unescape(window_js(tmp, GUIDE % "noise", ctl.state(), c.schema()))
    assert want in g, g
    assert "Terminate the device’s inputs with their usual source impedance, or short them" not in g


@pytest.mark.parametrize("out,inp", [("Balanced", "Unbalanced"), ("Unbalanced", "Balanced")])
def test_a_mixed_loopback_in_the_guide_is_the_drawing_s_words_not_a_device_s_hookup(app, out, inp):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Loop", dut="none")
    c.connect()
    c.set(path={"mode": "Mixed", "out": out, "in": inp, "chan": "Left"})
    g = html.unescape(window_js(tmp, GUIDE % "thd", ctl.state(), c.schema()))
    assert "Not drawn for this wiring: a loopback from" in g and "OUT L+ to IN L+, the cable’s shell its return" not in g
    assert "OUT L+ to IN L+, the cable's shell its return" in g
    assert "cabled as the words above say" in g and "device’s outputs" not in g and "OUT R+ to IN R+" not in g


def test_how_long_a_recipe_step_s_reading_takes_is_from_its_own_settings_and_common_mode_counts_every_pass(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Estimate", dut="device", device="Line stage")
    c.connect()
    c.set(cmrr={"method": "Balanced source", "pts": "3"})
    body = """
      var two = QA.estimate('cmrr');
      var four = QA.estimate('cmrr', { cmrr: Object.assign({}, QA.settings().cmrr, { method: 'IEC 60268-3, 10 Ω imbalance' }) });
      var page = QA.estimate('fr'), own = QA.estimate('fr', { fr: Object.assign({}, QA.settings().fr, { method: 'Stepped', pts: '12', dwell: 0.5 }) });
      return { ratio: four / two, page: page, own: own };"""
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert abs(ans["ratio"] - 2.0) < 0.2 and ans["own"] > ans["page"], ans


def test_the_creator_keeps_a_line_just_begun_through_a_redraw(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    ans = window_js(tmp, """
      QA.creator.open({}); var cr = QA.S.ui.creator;
      cr.draft.steps = [{ meas: 'thd', name: 'One', settings: {}, ask: '', note: '' }];
      QA.creator.stepField(0, 'ask', 'Short the inputs:\\n');
      QA.render(); var shown = QA.creator.view();
      var afterDraw = cr.draft.steps[0].ask;
      QA.creator.stepField(0, 'ask', afterDraw + 'Take the leads off ');
      QA.render();
      QA.creator.stepField(0, 'ask', cr.draft.steps[0].ask + 'the inputs.');
      return { afterDraw: afterDraw, shown: shown.indexOf('Short the inputs:\\n</textarea>') >= 0,
               now: cr.draft.steps[0].ask, sent: QA.creator.body(cr).steps[0].ask };""", ctl.state(), c.schema())
    assert ans["afterDraw"] == "Short the inputs:\n" and ans["shown"]
    assert ans["now"] == "Short the inputs:\nTake the leads off the inputs."
    assert ans["sent"] == "Short the inputs:\nTake the leads off the inputs."


def test_an_enter_typed_first_in_the_creator_s_instruction_survives_a_redraw(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    ans = window_js(tmp, """
      QA.creator.open({}); var cr = QA.S.ui.creator;
      cr.draft.steps = [{ meas: 'thd', name: 'One', settings: {}, ask: '', note: '' }];
      QA.creator.stepField(0, 'ask', '\\n');
      var v = QA.creator.view(), at = v.indexOf('id="crAsk"');
      return { box: v.slice(v.indexOf('>', at) + 1, v.indexOf('</textarea>', at)), kept: cr.draft.steps[0].ask };""", ctl.state(), c.schema())
    # a parser drops one newline straight after <textarea>: the one put there, so the Enter typed stays
    assert ans == {"box": "\n\n", "kept": "\n"}, ans


@pytest.mark.parametrize("how", ["Shorted", "Terminated", "Generator, silent", "Not stated"])
def test_the_guide_s_noise_steps_never_contradict_its_input_setting(app, how):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Noise", dut="device", device="Line stage")
    c.connect()
    c.set(noise={"input": how})
    g = html.unescape(window_js(tmp, "QA.S.server.view.page = 'noise'; var g = QA.guide(); return g.slice(g.indexOf('>Steps<'), g.indexOf('>Reading it<'));",
                                ctl.state(), c.schema()))
    assert "Terminate the device inputs" not in g and "as this reading’s input setting says" in g


def test_the_dac_hookup_s_help_lists_what_makes_its_confirmation_lapse():
    import pathlib
    paras = json.loads((pathlib.Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    said = " ".join(paras["topics"]["dac_hookup"]["paras"]) if "topics" in paras else json.dumps(paras)
    for w in ("who plays the test files", "a gain or divider before the analyzer’s inputs", "full-scale output", "demo mode"):
        assert w in said, w
