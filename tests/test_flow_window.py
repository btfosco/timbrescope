"""The window's side of the must-fix flow, fix round 1: a Continue or a choice button answers only the prompt it was drawn
for (job id and prompt number on every button, a draft answer kept for that prompt alone); the banner's choice buttons
(one filled button at most); the Run sheet's `before` for the level picked.

The window's scripts run under osascript, as tests/test_window_js.py runs them (macOS only)."""
import pytest

from test_window_js import app, bench, window_js  # noqa: F401  (skips off macOS)


def _waiting(st, n, **prompt):
    st["job"] = {"id": "j0007", "kind": "run", "state": "waiting", "progress": {"measurement": "thd", "index": 0, "of": 1},
                 "prompt": dict({"text": "Swap the load.", "n": n, "needs": None}, **prompt)}
    return st


def test_a_button_answers_the_prompt_it_was_drawn_for_not_the_one_up_now(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = _waiting(ctl.state(), 3)
    ans = window_js(tmp, """
      var html = QA.waitBanner(QA.S.server.job), sent = [];
      QA.post = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
      var drawn = (html.match(/data-act="job-continue" data-job="j0007" data-n="3"/) || []).length;
      // a script carried the job on: the window's copy now holds prompt 4, the button on the screen was drawn for 3
      QA.S.server.job.prompt = { text: 'Connect the 4 ohm load.', n: 4, needs: null };
      QA.actions['job-continue']({ dataset: { job: 'j0007', n: '3' } });
      QA.actions['job-continue']({ dataset: { job: 'j0099', n: '4' } });       // another job's button: nothing sent
      return { drawn: drawn, sent: sent };""", st, c.schema())
    assert ans["drawn"] == 1
    assert ans["sent"] == [["/api/v1/jobs/j0007/continue", {"prompt": 3}]]   # the app answers prompt_changed for it


def test_what_is_typed_belongs_to_its_prompt_and_choices_are_never_two_filled_buttons(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = _waiting(ctl.state(), 5, note="Volume, o'clock", needs="choice or answer", continueLabel="Take the reading",
                  choices=[{"id": "finish", "label": "Finish: no more readings"}])
    ans = window_js(tmp, """
      var job = QA.S.server.job, ui = QA.S.ui;
      QA.waitBanner(job); ui.jobAnswer = '9';
      var kept = QA.waitBanner(job).indexOf('value="9"') >= 0;
      job.prompt = Object.assign({}, job.prompt, { n: 6 });
      var gone = QA.waitBanner(job).indexOf('value="9"') < 0 && ui.jobAnswer === '';
      var h = QA.waitBanner(job), primaries = (h.match(/class="primary"/g) || []).length;
      job.prompt = { text: 'Polarity', n: 7, needs: 'choice', choices: [{ id: 'check', label: 'Check polarity now' }, { id: 'skip', label: 'Skip it' }] };
      var h2 = QA.waitBanner(job);
      return { kept: kept, gone: gone, primaries: primaries, choiceTool: /class="tool" data-act="job-choose" data-id="finish"/.test(h),
               firstFilled: /class="primary" data-act="job-choose" data-id="check"/.test(h2), noContinue: h2.indexOf('job-continue') < 0 };""",
        st, c.schema())
    assert ans == {"kept": True, "gone": True, "primaries": 1, "choiceTool": True, "firstFilled": True, "noContinue": True}
