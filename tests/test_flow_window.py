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


def test_other_analyzers_rows_act_on_nothing_and_the_readout_is_tables_without_clause_numbers(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    from test_characterise_kept import _full
    from app import characterise as CH
    fig = _full(aboveCeiling=[{"step": "clip", "what": "+6 dBV", "toneDbv": 6.6}], ceilingDbv=0.0, notes=["x (7.2 item 1)."])
    fig["parts"]["loopback"]["genLeft"] = [{"what": "harmonics", "where": ["0.5 dB under +12 dBV"]}]
    char = {"connected": True, "unit": {"label": "U-1"}, "wirings": [], "baseline": {"words": "-", "state": "none"},
            "baselines": [], "readout": CH.readout(fig),
            "others": [{"label": "U-2", "wirings": [{"wiring": "unbalanced", "state": "current", "words": "Unbalanced: ok",
                                                     "action": "view"}], "baseline": {"words": "-"}}]}
    ans = window_js(tmp, """
      QA.S.char = %s;
      var card = QA.charCard('welcome'), others = card.split('char-others')[1] || '';
      var ro = QA.charReadoutHtml(QA.S.char.readout);
      return { othersActs: (others.match(/data-act=/g) || []).length, sense: ro.indexOf('L less R') >= 0,
               table: ro.indexOf('Not read, and why') >= 0 && ro.indexOf('The level this run played to') >= 0
                      && /The generator.{1,6}s own limit/.test(ro),
               clause: /\\(\\d+\\.\\d+( item \\d+)?\\)/.test(ro) };""" % __import__("json").dumps(char), st, c.schema())
    assert ans == {"othersActs": 0, "sense": True, "table": True, "clause": False}, ans


def test_a_fast_job_or_a_new_live_session_clears_the_last_runs_messages_and_old_checks_stay_away_after_a_failure(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    ans = window_js(tmp, """
      var prev = JSON.parse(JSON.stringify(QA.S.server)), now = JSON.parse(JSON.stringify(QA.S.server));
      prev.job = { id: 'j0001', kind: 'run', state: 'done', created: '2026-11-28T10:00:00', runIds: ['r0001'] };
      now.job = { id: 'j0002', kind: 'run', state: 'failed', created: '2026-11-28T10:05:00', runIds: [], measurements: ['thd'] };
      QA.S.ui.toast = { text: 'refused' }; QA.S.ui.dismissed = 'old error';
      var fast = QA.newRunClears(prev, now) && !QA.S.ui.toast && QA.S.ui.dismissed === null;
      prev.job = now.job; prev.live = { measurement: 'thd', id: 'L1' }; now.live = { measurement: 'thd', id: 'L2' };
      QA.S.ui.toast = { text: 'live error' };
      var liveAgain = QA.newRunClears(prev, now) && !QA.S.ui.toast;
      QA.S.server.job = now.job;
      var old = { runId: 'r0001', created: '2026-11-28T10:00:01', measurement: 'thd' };
      var hidden = QA.staleChecks(old, false), other = QA.staleChecks({ runId: 'r0009', created: '2026-11-28T10:00:01', measurement: 'noise' }, false);
      return { fast: fast, liveAgain: liveAgain, hidden: hidden, other: other };""", st, c.schema())
    assert ans == {"fast": True, "liveAgain": True, "hidden": True, "other": False}, ans


def test_a_dac_project_whose_wiring_has_no_characterisation_says_so_and_links_to_the_analyzer_page(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(dac={"source": "Test files"}, path={"mode": "Balanced"})
    st = ctl.state()
    char = {"connected": True, "wirings": [{"wiring": "unbalanced", "state": "current", "words": "Unbalanced: ok"},
                                           {"wiring": "balanced", "state": "notBuilt", "words": "Balanced: not available in this version"}]}
    ans = window_js(tmp, """
      QA.S.char = %s; QA.S.server.view.page = 'dac';
      var b = QA.pages.banners();
      QA.S.server.settings.path.mode = 'Unbalanced';
      var ok = QA.pages.banners();
      return { says: /Balanced: not available in this version/.test(b) && /data-act="nav" data-page="analyzer"/.test(b),
               none: ok.indexOf('data-page="analyzer"') < 0 };""" % __import__("json").dumps(char), st, c.schema())
    assert ans == {"says": True, "none": True}, ans
