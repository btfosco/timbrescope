"""The banner of a prompt as the window draws it: the head line, the steps numbered in order, what to do once
Continue is pressed (the polarity's cell) numbered on after them, what is read next and about how long, the drawing of
the bench as it is to be, and the connectors the steps name set apart from the app's own list, never from markup in
the words; the buttons as 0.4.0 has them (a choice is its buttons, a typed answer greys Continue until it is typed)."""
import html
import json
import sys

import pytest

from tests.test_window_js import app, window_js  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")


def _banner(tmp, c, ctl, prompt):
    st = ctl.state()
    body = ("var job = { id: 'j1', state: 'waiting', kind: 'run', progress: { measurement: 'cmrr', index: 0, of: 1 }, prompt: "
            + json.dumps(prompt) + " }; return QA.waitBanner(job);")
    return window_js(tmp, body, st, c.schema())


def test_a_stepped_prompt_is_drawn_head_steps_after_reads_and_the_bench(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Banner", dut="device", device="Line stage")
    c.connect()
    d = ctl.hookup_drawing_of(ctl.settings, {"series": 100})        # (a device's tee is said, not drawn)
    b = _banner(tmp, c, ctl, {"n": 2, "text": "plain words", "needs": None, "head": "tie the two legs of the input together",
                              "steps": ["Put a BNC tee on OUT L+.", "Cable it to <b>IN L+</b> and IN L−."],
                              "after": ["Within two seconds, touch IN L+."], "continueLabel": "Continue, then the cell",
                              "reads": "the common-mode pass", "next": {"seconds": 12}, "emphasis": ["OUT L+", "IN L+", "IN L−"],
                              "drawing": d})
    assert "Common-mode rejection is waiting for you: tie the two legs of the input together." in html.unescape(b)
    assert b.count('<ol class="wait-steps"') == 2 and '<ol class="wait-steps" start="3">' in b
    assert "Once you press Continue, then the cell:" in html.unescape(b)
    assert '<b class="conn">OUT L+</b>' in b and '<b class="conn">IN L−</b>' in b
    assert "&lt;b&gt;" in b and "<b>IN L+</b>" not in b                      # markup in the words is shown as words
    assert "Then it reads:</b> the common-mode pass · about 12" in html.unescape(b)
    assert 'class="wait-drawing"' in b and "hk-across" in b and "plain words" not in b
    assert 'data-act="job-continue"' in b and 'data-n="2"' in b                # the button answers its own prompt


def test_a_prompt_that_needs_a_choice_or_an_answer_keeps_its_buttons(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Banner", dut="none")
    c.connect()
    b = _banner(tmp, c, ctl, {"n": 1, "text": "x", "needs": "choice", "head": "the inputs' polarity",
                              "steps": ["Have a 1.5 V dry cell to hand."],
                              "choices": [{"id": "check", "label": "Check polarity now"}, {"id": "skip", "label": "Skip it"}]})
    assert 'data-act="job-continue"' not in b and b.count('data-act="job-choose"') == 2 and "Check polarity now" in b
    b = _banner(tmp, c, ctl, {"n": 1, "text": "x", "needs": "answer", "note": "Mains volts", "head": "a reading to note",
                              "steps": ["Type mains volts to keep with the run."]})
    assert 'data-act="job-continue"' in b and "disabled" in b.split('data-act="job-continue"')[1].split(">")[0]
    # a prompt with no steps (a script's own): its words, as before
    b = _banner(tmp, c, ctl, {"n": 1, "text": "Do the thing.", "needs": None})
    assert "Do the thing." in b and "wait-steps" not in b


def test_what_must_be_known_first_is_above_the_steps_the_time_rounded_and_names_bold_only_whole(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Banner", dut="device", device="Line stage")
    c.connect()
    b = _banner(tmp, c, ctl, {"n": 1, "text": "x", "needs": None, "head": "swap the 8 Ω load for 4 Ω",
                              "caution": ["The 4 Ω load must be rated for at least 4 W."],
                              "steps": ["Swap the loads WITHIN Limit at IN L.", "Keep IN L+ on the output."],
                              "notes": ["The result uses the loads as given."], "emphasis": ["IN L+", "IN L"],
                              "reads": "the second pass", "next": {"seconds": 283.4}, "continueLabel": "Done: load swapped"})
    assert b.index('class="wait-caution"') < b.index('class="wait-steps"') < b.index('class="wait-notes"')
    assert "about 5 min" in b and "283" not in b
    assert "WITHIN Limit" in b and '<b class="conn">IN L</b>.' in b and '<b class="conn">IN L+</b>' in b
    assert ">Done: load swapped</button>" in b
    b = _banner(tmp, c, ctl, {"n": 1, "text": "x", "needs": None, "head": "h", "steps": ["a"], "reads": "r", "next": {"seconds": 4.7}})
    assert "about 5 s" in b and "4.70" not in b


def test_the_sheet_for_noise_and_hum_draws_the_hookup_to_confirm_and_the_wiring_of_its_reading(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Sheet", dut="device", device="Line stage")
    c.connect()
    c.set(noise={"input": "Shorted"})
    sheet = window_js(tmp, """QA.S.server.view.page = 'noise';
      QA.S.ui.sheet = { meas: 'noise', action: 'check', checks: [], key: QA.S.server.hookup.key }; return QA.pages.sheet();""",
                      ctl.state(), c.schema())
    t = html.unescape(sheet)
    assert t.index("The hookup to confirm") < t.index("For this reading") and t.count('class="hk-fit"') == 2
    assert "Confirm the hookup as it stands, drawn first" in t and "still has to be as drawn" not in t


def test_the_guide_says_why_no_drawing_on_a_page_the_analyzer_plays_with_a_dac_as_the_source(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Guide", dut="none")
    c.connect()
    c.set(dac={"source": "Audio device", "device": "sim-sharp-filter"})
    g = window_js(tmp, "QA.S.server.view.page = 'zout'; var g = QA.guide(); return g.slice(g.indexOf('>Hookup<'), g.indexOf('>Steps<'));",
                  ctl.state(), c.schema())
    assert "No drawing here: the hookup in force is the DAC’s" in html.unescape(g) and "hk-fit" not in g


def test_the_creator_keeps_an_instruction_s_lines_and_offers_its_bench_change(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Creator", dut="device")
    ans = window_js(tmp, """
      QA.creator.open({}); var cr = QA.S.ui.creator;
      cr.draft.steps = [{ meas: 'thd', name: 'One', settings: {}, ask: '', note: '' }];
      QA.creator.stepField(0, 'ask', 'Swap the cables:\\n  Unplug both.  \\n\\nPlug them crossed.');
      var kept = cr.draft.steps[0].ask, sent = QA.creator.body(cr).steps[0].ask;
      QA.creator.stepField(0, 'bench', 'swap');
      var drawn = cr.draft.steps[0].bench, view = QA.creator.view();
      QA.creator.stepField(0, 'ask', '');
      if (sent !== 'Swap the cables:\\nUnplug both.\\nPlug them crossed.') return 'sent: ' + sent;
      return { kept: kept, drawn: drawn, cleared: cr.draft.steps[0].bench === undefined, offered: view.indexOf('data-cs="bench"') >= 0 };""",
                    ctl.state(), c.schema())
    # kept as typed while it is typed; its lines trimmed, the empty ones dropped, as it goes to the app
    assert ans == {"kept": "Swap the cables:\n  Unplug both.  \n\nPlug them crossed.", "drawn": "swap", "cleared": True, "offered": True}


def test_the_hookup_sheet_is_as_wide_as_it_says():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    # .dialog sets 580 px later in the stylesheet: the sheet's own rule must outrank it
    assert ".dialog.hookup-dialog { max-width: 840px" in css and ".hookup-dialog { max-width: 840px" not in css.replace(".dialog.hookup-dialog", "")
