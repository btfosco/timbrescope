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
    d = ctl.hookup_drawing_of(ctl.settings, {"tee": True})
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
