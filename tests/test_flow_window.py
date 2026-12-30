"""The window's side of the must-fix flow: a Continue or a choice button answers only the prompt it was drawn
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
      return { othersActs: (others.match(/data-act=/g) || []).length, sense: /dB \\(L−R\\)/.test(ro) && /°[^<]*\\(L−R\\)/.test(ro),
               table: ro.indexOf('data-name="Not measured"') >= 0 && ro.indexOf('The level this run played to') >= 0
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
    # (since 0.37.0 the banner reads the one answer for the rate DAC measurements capture at and the wiring in use)
    judged = ctl.characterisation()["dacJudged"]
    # (since 0.51.0 balanced inputs are characterised: none saved yet, said as for unbalanced inputs)
    assert judged["state"] == "none" and judged["wiring"] == "balanced", judged
    js = __import__("json").dumps
    char = {"connected": True, "dacJudged": judged}
    ok = {"connected": True, "dacJudged": dict(judged, wiring="unbalanced", state="current")}
    ans = window_js(tmp, """
      QA.S.char = %s; QA.S.server.view.page = 'dac';
      var b = QA.pages.banners();
      QA.S.char = %s;
      var ok = QA.pages.banners();
      return { says: /The analyzer is not characterised for balanced inputs at 192 kHz, the rate DAC measurements capture at/.test(b)
                     && /data-act="nav" data-page="analyzer"[^>]*>Characterise the analyzer</.test(b),     // (where the cure is: 0.51.0)
               none: ok.indexOf('data-page="analyzer"') < 0 };""" % (js(char), js(ok)), st, c.schema())
    assert ans == {"says": True, "none": True}, ans


# ---- the Run sheet's words, a late answer, the sheet's refusals and levels, the ending kept, dates -------------------

from test_window_js import window_js_async  # noqa: E402

SETTLE = "var settle = async function () { for (var k = 0; k < 50; k++) await Promise.resolve(); };\n"


def test_the_run_sheets_before_comes_from_the_picks_run_sends_and_a_failed_fetch_starts_nothing(app):
    """The pick is changed on the card while the hookup is being fetched; the sheet's words are those of the pick
    Run will send, and a fetch of them that fails stops there, never the default level's words."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    ans = window_js_async(tmp, SETTLE + """
      var r = QA.recipeOf('amp-solid'), asked = [], fail = false, gate;
      QA.S.ui.recipeLevel = { 'amp-solid': { level: '2.83v' } };
      QA.get = function (p, q) {
        asked.push([p, q || null]);
        if (p === '/api/v1/hookup') return new Promise(function (res) { gate = function () { res(JSON.parse(JSON.stringify(QA.S.server.hookup))); }; });
        if (fail) return Promise.reject(new Error('not reachable'));
        return Promise.resolve(Object.assign({}, r, { before: 'words for ' + q.levels.level }));
      };
      QA.post = function () { return Promise.resolve({}); };
      var run = QA.actions['recipe-run']({ dataset: { id: 'amp-solid' } });
      await settle();
      QA.S.ui.recipeLevel = { 'amp-solid': { level: 'rated' } };        // changed while the hookup is being fetched
      gate(); await run; await settle();
      var first = { before: QA.S.ui.sheet && QA.S.ui.sheet.before, sends: QA.S.ui.pendingLevels };
      QA.S.ui.sheet = null; fail = true;
      var run2 = QA.actions['recipe-run']({ dataset: { id: 'amp-solid' } }); await settle(); gate(); await run2; await settle();
      done({ first: first, second: !!QA.S.ui.sheet, pending: QA.S.ui.pendingRecipe || null });""", st, c.schema())
    assert ans["first"] == {"before": "words for 2.83v", "sends": {"level": "2.83v"}}, ans
    assert ans["second"] is False and ans["pending"] is None, ans


def test_a_late_answer_keeps_the_next_prompts_draft_and_cancel_cancels_only_its_own_job(app):
    """A late answer and a Cancel answer only the prompt and the job they were drawn for."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = _waiting(ctl.state(), 3, note="Bias, mA")
    ans = window_js_async(tmp, SETTLE + """
      var job = QA.S.server.job, ui = QA.S.ui, resolve, sent = [];
      QA.post = function (p, b) { sent.push(p); return p.indexOf('/continue') > 0 ? new Promise(function (res) { resolve = res; }) : Promise.resolve({}); };
      QA.waitBanner(job); ui.jobAnswer = 'old';
      var pr = QA.actions['job-continue']({ dataset: { job: 'j0007', n: '3' } });
      job.prompt = { text: 'Next', n: 4, note: 'Bias, mA', needs: null };
      var html = QA.waitBanner(job); ui.jobAnswer = 'typed for 4';
      resolve({ ok: true }); await pr; await settle();
      var bound = /data-act="stop" data-job="j0007"/.test(html);
      QA.S.server.job = { id: 'j0008', kind: 'run', state: 'running', progress: {} };   // another job started meanwhile
      sent = [];
      await QA.actions.stop({ dataset: { job: 'j0007' } }); await settle();
      done({ draft: ui.jobAnswer, bound: bound, cancelled: sent });""", st, c.schema())
    assert ans == {"draft": "typed for 4", "bound": True, "cancelled": []}, ans


def test_the_sheet_refused_says_the_apps_words_and_follows_a_change_of_source_keeping_the_ticks(app):
    """Opening the sheet while a job runs shows the app's own refusal (not a connect message); with a DAC
    as the source the parts that play are greyed but keep their ticks, the shorted inputs' noise is offered alone, and the
    analyzer's outputs give the ticks back; a level above an open project's ceiling is greyed with one line why."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(path={"mode": "Unbalanced"})
    st = ctl.state()
    free = ctl.characterisation()
    ctl.patch_settings({"dac": {"source": "Test files"}})
    dac = ctl.characterisation()
    ans = window_js_async(tmp, SETTLE + """
      var toasts = [], FREE = %s, DAC = %s;
      QA.toast = function (t) { toasts.push(t); };
      QA.fail = function (e) { toasts.push('fail: ' + e.message); };
      QA.post = function (p) { var e = new Error('A job is running: wait for it, or cancel it.'); e.code = 'busy'; return Promise.reject(e); };
      await QA.actions['char-open']({ dataset: {} }); await settle();
      var refused = { sheet: !!QA.S.ui.charSheet, toasts: toasts.slice() };
      QA.post = function (p) { return Promise.resolve(JSON.parse(JSON.stringify(DAC))); };
      await QA.actions['char-open']({ dataset: {} }); await settle();
      QA.S.char = DAC;
      var sh = QA.S.ui.charSheet;
      var blocked = { ticks: JSON.parse(JSON.stringify(sh.ticks)), body: QA.charBody(sh) };
      QA.S.char = FREE;                                                  // the analyzer's outputs chosen
      var back = QA.charBody(sh);
      var greyed = FREE.sheet.levels.filter(function (x) { return x.enabled === false; }).length;
      done({ refused: refused, blocked: blocked, back: back, greyed: greyed });""" % (
        __import__("json").dumps(free), __import__("json").dumps(dac)), st, c.schema())
    assert ans["refused"]["sheet"] is False, ans
    assert not any("Connect the analyzer" in t for t in ans["refused"]["toasts"]), ans
    assert ans["blocked"]["ticks"].get("unbalanced") is True, ans                       # greyed, its tick kept
    assert ans["blocked"]["body"]["steps"][0] == "shorted" and "loopback" not in ans["blocked"]["body"]["steps"], ans
    assert "loopback" in ans["back"]["steps"], ans                                      # given back
    assert ans["greyed"] == 2, ans                                                     # +10 and +16.5 above the 0 dBV ceiling


def test_the_last_characterisations_ending_stays_after_a_project_is_opened(app):
    """GET /state's charJob carries it; the card shows its ending while the project's job is another."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["job"] = None
    st["charJob"] = {"id": "j0003", "kind": "characterise", "state": "done", "created": "2026-11-29T09:00:00",
                     "results": [{"ending": "Characterisation finished and kept for this analyzer (unbalanced), today.",
                                  "readout": None}]}
    ans = window_js(tmp, "return { end: QA.charEnding() };", st, c.schema())
    assert "Characterisation finished and kept" in ans["end"], ans


def test_the_readout_says_its_dates_in_one_style_and_zero_as_0_dbv(app):
    """The heading (the run's ending), the made line and the parts table give their dates in the window's one style
    (the Dates setting), and a level of zero reads "0 dBV"."""
    c, ctl, tmp = app
    bench(c, ctl)
    from test_characterise_kept import _full
    from app import characterise as CH
    fig = _full(aboveCeiling=[{"step": "clip", "what": "+6 dBV", "toneDbv": 6.6}], ceilingDbv=0.0)
    fig["parts"]["loopback"]["ceilingDbv"] = 0.0
    st = ctl.state()
    st["charJob"] = {"id": "j0003", "kind": "characterise", "state": "done", "created": "2026-11-01T09:00:00",
                     "results": [{"ending": "Characterisation finished and kept for this analyzer (unbalanced), "
                                            "1 Nov 2026, 10:00: the loopback.",
                                  "endedAt": "2026-11-01T10:00:00", "endedWords": "1 Nov 2026, 10:00",
                                  "readout": CH.readout(fig)}]}
    ans = window_js(tmp, """
      QA.S.ui.dates = 'Month first'; QA.S.ui.charView = { job: 'j0003' };
      var html = QA.charReadoutSheet(), end = QA.charEnding();
      return { html: html, end: end };""", st, c.schema())
    html = ans["html"]
    assert "Nov 1, 2026, 10:00" in html and "1 Nov 2026" not in html, html[:600]
    assert "made Nov 1, 2026" in html and "+0.0 dBV" not in html and "0 dBV" in html, html
    assert "Nov 1, 2026, 10:00" in ans["end"], ans["end"]


def test_the_sheet_is_read_again_when_what_is_tested_changes(app):
    """What is tested (session.dut: the jig holds the ceiling at 0 dBV) is in the key the window reads the
    characterisation again by, so a level greyed by the ceiling follows a change made elsewhere."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    ans = window_js(tmp, """
      var a = JSON.parse(JSON.stringify(QA.S.server)), b = JSON.parse(JSON.stringify(QA.S.server));
      b.settings.session.dut = b.settings.session.dut === 'jig' ? 'device' : 'jig';
      return { differ: QA.charKey(a) !== QA.charKey(b) };""", st, c.schema())
    assert ans == {"differ": True}, ans
