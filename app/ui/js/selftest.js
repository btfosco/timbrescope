'use strict';
// The window's own end-to-end self-test, run when the page is opened with ?selftest=demo (or =hw). It clicks through
// the window as a person would, through the real server, and posts what it found to /api/v1/selftest.
//   demo: every page, connect (demo), the hookup sheet, a run of each measurement, markers, Applied and Next run with
//         Undo, the waveform, live with Keep, overlays, several measurements as one job and its report, Explain and the guide, a delete.
//         With &shard=NAME, only that shard of it, with a setup of its own (shards(), below): python -m app --smoke
//         runs every shard at once, each in a window of its own.
//   hw:   every page, then Level & distortion listening only and Noise & hum on the real QA403: no tone plays. Then the
//         recipe files and the recipe creator, as in demo (they play nothing either).
(() => {
  const QA = window.QA;
  const query = new URLSearchParams(location.search), mode = query.get('selftest'), shardName = query.get('shard');
  if (!mode) return;
  const steps = [];
  let current = 'starting', beats = 0;
  // The window is hidden, so it gets no frames and draws on a timer instead (QA.render): a short one in the demo's
  // self-test, since nobody looks at it and every step waits on what it draws. A frame (below) waits a little longer than
  // that; a condition is looked at again every POLL ms, and what it reads is drawn first. The analyzer's sequence (hw)
  // keeps the window's own pace, as it always had.
  const quick = mode !== 'hw';
  if (quick) QA.renderWait = 15;
  const POLL = quick ? 25 : 80;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // A heartbeat, so a stall can be told apart: beats that stop mean the page stopped running; beats that go on mean a
  // step is waiting on something.
  const heartbeat = () => setInterval(() => {
    beats += 1;
    const peek = { page: QA.page(), panels: document.querySelectorAll('#panels .panel').length, renders: QA.S.renders || 0,
                   welcome: !!(QA.S.server && !QA.S.server.project), errors: QA.errors.slice(-3) };
    QA.post('/api/v1/selftest', { mode, done: false, ok: null, steps, beat: beats, current, peek, visibility: document.visibilityState }).catch(() => null);
  }, 1000);
  const frame = () => new Promise((r) => { let done = false; const f = () => { if (!done) { done = true; setTimeout(r, 0); } }; requestAnimationFrame(f); setTimeout(f, QA.renderWait + 10); });
  const progress = () => QA.post('/api/v1/selftest', { mode, done: false, ok: null, steps, errors: QA.errors.slice(0, 50), visibility: document.visibilityState }).catch(() => null);
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.prototype.slice.call(document.querySelectorAll(sel));
  async function until(what, fn, ms) {
    const end = Date.now() + (ms || 15000);
    for (;;) {
      let v = null;
      try { v = fn(); } catch (e) { v = null; }
      // what the state says is drawn before it is looked at: a draw still to come is done now, and it is asked again
      if (quick && v && QA.renderNow()) { try { v = fn(); } catch (e) { v = null; } }
      if (v) return v;
      if (Date.now() > end) throw new Error('timed out waiting for ' + what);
      await sleep(POLL);
    }
  }
  async function step(name, fn) {
    current = name;
    const t0 = Date.now();
    const before = QA.errors.length;
    try {
      const detail = await fn();
      await frame();
      if (QA.errors.length > before) throw new Error('window errors: ' + QA.errors.slice(before).join('; '));
      // whatever the step left on show can be read: nothing cut off, no tile's figure a word, no unit after a dash
      const bad = QA.unreadable();
      if (bad.length) throw new Error('on show but not readable (' + QA.page() + '): ' + bad.slice(0, 4).join(' · ') + (bad.length > 4 ? ' · and ' + (bad.length - 4) + ' more' : ''));
      steps.push({ name, ok: true, ms: Date.now() - t0, detail: detail || '' });
      progress();
    } catch (e) {
      // what the window and the project's log said last: the cause is usually there
      let tail = '';
      try { const lg = await QA.get('/api/v1/log'); tail = (lg.entries || lg.log || lg || []).slice(-3).map((x) => x.kind + ': ' + x.text).join(' / '); } catch (err) { tail = ''; }
      steps.push({ name, ok: false, ms: Date.now() - t0, error: String(e && e.message ? e.message : e) + (QA.toastLog.length ? ' · the window said: ' + QA.toastLog.slice(-2).join(' / ') : '') + (tail ? ' · the log: ' + tail : '') + (QA.S.ui.sheet ? ' · the hookup sheet is open: ' + JSON.stringify({ ticks: QA.S.ui.sheet.checks, action: QA.S.ui.sheet.action, meas: QA.S.ui.sheet.meas, shown: $$('#sheet:not(.hidden) [data-act="hookup-check"]').length, confirmDisabled: ($('#sheet:not(.hidden) [data-act="hookup-confirm"]') || {}).disabled, server: QA.S.server.hookup.checks.length, confirmed: QA.S.server.hookup.confirmed }) : '') });
      progress();
      throw e;
    }
  }
  const click = async (sel) => { const el = await until(sel, () => { const x = $(sel); return x && !x.disabled ? x : null; }); el.click(); await frame(); return el; };
  // (a choice of two to four is segmented buttons, of five or more a pulldown: the button pressed where the pulldown is not)
  const choose = async (sel, value) => {
    const seg = sel.replace(/select(?=\[[^ ]*$)/, '.segs button') + '[data-v="' + CSS.escape(String(value)) + '"]';
    const el = await until(sel, () => $(sel) || (seg.indexOf('.segs button') >= 0 && $(seg)));
    if (el.tagName === 'BUTTON') { el.click(); await frame(); return; }
    el.value = String(value); el.dispatchEvent(new Event('change', { bubbles: true })); await frame();
  };
  const type = async (sel, value) => { const el = await until(sel, () => $(sel)); el.focus(); el.value = String(value); el.dispatchEvent(new Event('change', { bubbles: true })); el.blur(); await frame(); };
  const settled = (key) => until('the setting ' + key, () => { const [g, k] = key.split('.'); return QA.settings()[g][k]; }, 5000);
  // the Recipes page draws its cards, not panels: wait for what the page draws
  const nav = async (page) => { await click(`[data-act="nav"][data-page="${page}"]`); await until('page ' + page, () => QA.page() === page && $(page === 'recipes' ? '#panels .recipe-card' : '#panels .panel')); };
  const jobDone = async (ms, before) => {
    await until('the job to start', () => QA.S.server.job && QA.S.server.job.id !== before, 15000);
    const j = await until('the job to finish', () => { const x = QA.S.server.job; return x && x.id !== before && x.state !== 'running' ? x : null; }, ms || 60000);
    if (j.state !== 'done') throw new Error('job ' + j.id + ' ' + j.state + ': ' + (j.error || ''));
    return j;
  };
  const resultsFor = (page, runId) => until(page + ' results', () => { const r = QA.S.results[page]; return r && r.results && (!runId || r.runId === runId) ? r : null; }, 15000);
  const tileValues = () => $$('#tiles .tval').map((e) => e.textContent);
  // the hookup drawing a container shows: of its two arrangements, the one its width calls for (the other is hidden)
  QA.selftestJudge = (svg, what, w) => {
    if (!svg) throw new Error(what + ': no drawing shown');
    const r = svg.getBoundingClientRect(), scale = r.width / svg.viewBox.baseVal.width;
    if (w && r.width > w + 0.5) throw new Error(what + ': the drawing is ' + r.width.toFixed(0) + ' px wide in ' + w + ' px');
    let least = 99;
    const words = Array.prototype.slice.call(svg.querySelectorAll('text'));
    const boxes = {};
    svg.querySelectorAll('rect[data-box]').forEach((e) => { boxes[e.getAttribute('data-box')] = e.getBoundingClientRect(); });
    const inside = (b, o) => b.left >= o.left - 0.5 && b.right <= o.right + 0.5 && b.top >= o.top - 0.5 && b.bottom <= o.bottom + 0.5;
    const rects = words.map((t) => t.getBoundingClientRect());
    words.forEach((t, k) => {
      const px = parseFloat(getComputedStyle(t).fontSize) * scale, b = rects[k];
      least = Math.min(least, px);
      if (px < 11) throw new Error(what + ': “' + t.textContent + '” at ' + px.toFixed(1) + ' px');
      if (!inside(b, r)) throw new Error(what + ': “' + t.textContent + '” cut at the edge');
      const own = boxes[t.getAttribute('data-in')];
      if (own && !inside(b, own)) throw new Error(what + ': “' + t.textContent + '” runs out of its box');
      for (let j = 0; j < k; j += 1) {
        const o = rects[j], over = Math.min(b.right, o.right) - Math.max(b.left, o.left), high = Math.min(b.bottom, o.bottom) - Math.max(b.top, o.top);
        if (over > 1 && high > 1) throw new Error(what + ': “' + t.textContent + '” lies on “' + words[j].textContent + '”');
      }
    });
    return (svg.classList.contains('hk-across') ? 'across' : 'down') + ' ' + least.toFixed(1) + ' px';
  };
  QA.selftestDrawn = (el) => (el ? Array.prototype.slice.call(el.querySelectorAll('.hk-fit svg')).find((e) => getComputedStyle(e).display !== 'none') : null);
  const confirmSheet = async () => {
    await until('the hookup sheet', () => $('#sheet:not(.hidden) .dialog'));
    // tick every check until Confirm enables (the list can change under it when the hookup's state arrives)
    await until('every check ticked', () => {
      $$('#sheet:not(.hidden) [data-act="hookup-check"], #sheet:not(.hidden) [data-act="before-check"]').forEach((c) => { if (!c.checked) c.click(); });
      const b = $('#sheet:not(.hidden) [data-act="hookup-confirm"]');
      return b && !b.disabled ? b : null;
    });
    await click('#sheet:not(.hidden) [data-act="hookup-confirm"]');
  };
  // The button that runs a page once, as the bar draws it: Once where Run starts live mode, Run where the page can't go
  // live (a DAC fed codes has no live mode [design 12.4], and no Once)
  // Run, with Until stopped (beside it, where the page can run either way) released first: one run
  const onceButton = () => '[data-act="run"]';
  // released through the button (as a person would); put back as it was once Run has been pressed (the run started
  // takes its way when pressed), so a later Run on the page runs as it did
  const runWayOnce = async () => {
    const pg = QA.page(), t = $('[data-act="run-mode"][aria-pressed="true"]');
    if (!t) return () => {};
    t.click(); await until('Continuous released', () => $('[data-act="run-mode"][aria-pressed="false"]'));
    return () => { QA.S.ui.untilStopped[pg] = true; QA.render(); };
  };
  const runOnce = async (page, ms) => {
    const runs0 = QA.S.server.session.runs;
    const before = QA.S.server.job ? QA.S.server.job.id : null;
    // the bar as drawn for this page (it may be a frame behind a page change): Run, and Until stopped where the page has it
    await until('Run', () => { QA.renderNow(); return QA.page() === page && $('[data-act="run"]:not([disabled])') && (!QA.runWays(page) || $('[data-act="run-mode"]')); });
    const putBack = await runWayOnce();
    $(onceButton(page)).click();
    // either the hookup sheet opens, or a new job starts (Run's action is taken when its click is handled: the way is
    // put back only after)
    await until('the sheet or the job', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== before), 10000);
    putBack();
    if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
    const j = await jobDone(ms, before);
    await until('the new run', () => QA.S.server.session.runs > runs0);
    const r = await resultsFor(page, j.runIds[j.runIds.length - 1]);
    await frame();
    return r;
  };

  // The app starts on the welcome screen: make a project there, as a person would.
  function welcome(def, name) {
    def('the list of names loaded (app/ui/terms.json): choices and hints are taken from it', async () => {
      if (!QA.terms || QA.terms.failed) throw new Error('the list of names did not load: choices show their stored values');
      if (QA.termChoice('dac', 'dither', 'Triangular') !== 'TPDF dither') throw new Error('a choice is not shown by the list’s name');
      return Object.keys(QA.terms.hint).length + ' hints, ' + Object.keys(QA.terms.choice).length + ' choices';
    });
    def('what are you testing: every sequence in a pulldown on the welcome screen', async () => {
      const sel = await until('the welcome screen', () => $('#welcome:not(.hidden) select#wKind'));
      const canned = (QA.S.server.recipes || []).filter((r) => r.kind === 'builtin').map((r) => r.id);
      const offered = $$('#wKind optgroup[label="Built in"] option').map((o) => o.value);
      if (!sel.disabled || !$('[data-act="new-how"]').disabled || !$('[data-act="project-new"]').disabled) throw new Error('a step is open before the project has a name');
      await nameIt(name);
      await toSequences();
      await click('#welcome [data-act="new-seq"][data-v="existing"]');
      await until('its list open', () => !$('#wKind').disabled);
      if ($('#wKind').value !== '' || !$('#wKind option[value=""]') || canned.length < 12 || offered.join() !== canned.join()) throw new Error('the pulldown: ' + offered.length + ' built in of ' + canned.length + ', chosen “' + sel.value + '”');
      await choose('#wKind', 'amp-valve');
      const amp = QA.recipeOf('amp-valve');
      await until('a valve power amplifier chosen, what it is about and what it needs under it', () => QA.S.ui.wKind === 'amp-valve' && $('#wKind').value === 'amp-valve' && /The test sequence opens/.test($('#welcome').textContent)
        && $$('#welcome .wabout').length === 3 && $('#welcome').textContent.indexOf(amp.needs) >= 0 && $('#welcome').textContent.indexOf(amp.before) >= 0);
      await choose('#wKind', '');
      await until('no sequence again', () => !QA.S.ui.wKind && !/The test sequence opens/.test($('#welcome').textContent) && !$('#welcome .wabout'));
      return canned.length + ' built-in sequences; choosing one shows what it is about and needs';
    });
    def('a new project from the welcome screen', async () => {
      await until('the welcome screen', () => $('#welcome .welcome') && !QA.S.server.project);
      await nameIt(name);
      await until('step 2 is next', () => !$('[data-act="new-how"][data-v="manual"]').disabled);
      await click('#welcome [data-act="new-how"][data-v="manual"]');
      await until('step 3 is next, nothing chosen, and no project can be made yet', () => $('.wstep.now[data-step="3"]') && !$('#welcome [data-act="new-wiring"].on') && $('[data-act="project-new"]').disabled);
      await click('#welcome [data-act="new-wiring"][data-v="Balanced"]');
      await until('every step answered', () => $('.wstep.now[data-step="4"]') && !$('[data-act="project-new"]').disabled);
      await click('[data-act="project-new"]');
      await until('the project', () => QA.S.server.project && QA.S.server.project.name === name);
      await until('the navigator', () => $('#nav .nav-item'));
      return QA.S.server.project.path.split('/').pop();
    });
  }

  // The form's step 1; and its step 2, open at Test sequence
  const nameIt = async (name) => { await type('#wName', name); QA.S.ui.wName = name; QA.render(); await frame(); };
  async function toSequences() {
    await until('step 2 open', () => $('#welcome [data-act="new-how"][data-v="sequence"]') && !$('#welcome [data-act="new-how"][data-v="sequence"]').disabled);
    await click('#welcome [data-act="new-how"][data-v="sequence"]');
    await until('its two ways', () => !$('#welcome [data-act="new-seq"][data-v="custom"]').disabled);
  }

  function pageSteps(def) {
    for (const p of ['session', 'analyzer', 'signal'].concat(QA.MEAS)) {
      def('page ' + p, async () => { await nav(p); return $$('#panels .panel').length + ' panels'; });
    }
  }

  // Browse / Open Recent Project: its window, a project ticked, Open
  async function openRecent(path) {
    await click('#welcome [data-act="projects-browse"]');
    await click(`#sheet [data-act="projects-pick"][data-path="${CSS.escape(path)}"]`);
    await click('#sheet [data-act="projects-open"]');
    await until('the project opened, the window of projects closed', () => QA.S.server.project && QA.S.server.project.path === path && $('#sheet.hidden'));
  }

  // Recipe files and the recipe creator (none of it plays a tone): the creator from the welcome screen with no project
  // open, a copy changed and saved, the overwrite prompt, a built-in name refused, export and import, a level chosen on
  // the Recipes page, and the self-test's recipes deleted again.
  function recipeFileSteps(def) {
    let first = null;                     // the project open as these steps begin: the first closes it, a later one opens it again
    const DATA = () => QA.S.server.app.dataDir;
    const mineNamed = (name) => (QA.S.server.recipes || []).find((r) => r.kind === 'user' && r.name === name) || null;
    const openBlank = async () => {
      await click('#welcome [data-act="new-seq"][data-v="custom"]');
      await click('#welcome [data-act="new-seq-make"]');
      await until('a new sequence in the sequence editor', () => $('#creator:not(.hidden) .cr-sheet') && QA.S.ui.creator && QA.S.ui.creator.mode === 'new' && !QA.S.ui.creator.originalId && QA.S.ui.creator.draft.steps.length === 1);
    };
    const save = async () => {
      await until('Save the sequence ready', () => QA.creator.checked() && $('#creator [data-act="creator-save"]:not([data-as]):not([disabled])'));
      await click('#creator [data-act="creator-save"]:not([data-as])');
    };
    // what the change summary counts against the recipe copied, its steps only (the copy's own name always differs)
    const stepChanges = (c) => { const fo = c.check && c.check.changes && c.check.changes.fromOriginal; return fo ? (fo.steps || []).reduce((n, e) => n + (e.change === 'changed' ? (e.fields || []).length : 1), 0) : null; };
    def('the sequence editor from the welcome screen, no project open: a copy of a built-in sequence changed and saved', async () => {
      first = QA.S.server.project;
      await nav('session');
      await click('#panels [data-act="project-close"]');
      await until('the welcome screen', () => !QA.S.server.project && $('#welcome .welcome'));
      await nameIt('Self-test sequences');
      await toSequences();
      await click('#welcome [data-act="new-seq"][data-v="custom"]');
      await click('#welcome [data-act="new-seq-make"]');
      await until('the sequence editor', () => $('#creator:not(.hidden) .cr-sheet') && QA.S.ui.creator);
      const src = QA.recipeOf('line-solid');
      await choose('#creator select[data-creator="copyFrom"]', 'line-solid');
      const c = await until('the copy in the sequence editor', () => { const x = QA.S.ui.creator; return x && x.originalId === 'line-solid' && x.draft.steps.length === src.steps.length ? x : null; });
      const lv = c.draft.levels && c.draft.levels.level;
      // (the draft can be ready a frame before its level panel is drawn: wait for the panel, then judge both)
      if (src.levels) await until('the level panel drawn', () => $('#creator [data-cl="label"][data-l="level"]'), 5000);
      if (src.levels && (!lv || lv.default !== src.levels.level.default || !$('#creator [data-cl="label"][data-l="level"]'))) throw new Error('the level panel: ' + JSON.stringify(lv));
      if (lv && !/^1 V/.test((lv.choices.find((x) => x.id === lv.default) || {}).label || '')) throw new Error('the default level isn’t 1 V: ' + JSON.stringify(lv));
      await until('its change summary: settings away from the defaults, no step changed from the original', () => { const k = QA.creator.checked() && c.check.changes && c.check.changes.counts; return k && k.fromDefaults > 0 && stepChanges(c) === 0 && $('#creator [data-act="creator-summary"][data-v="original"]'); });
      // step 2's FFT size changed: one change from the original, and the field tagged
      await click('#creator [data-act="creator-step-open"][data-i="1"]');
      const sel = '#creator [data-creator-step="1"] select[data-set="thd.fft"]';
      const fft = await until('step 2’s FFT size', () => $(sel));
      await choose(sel, +fft.value === 65536 ? 32768 : 65536);
      await until('one change from the original, the row marked', () => QA.creator.checked() && stepChanges(QA.S.ui.creator) === 1 && $(sel) && $(sel).closest('.row').querySelector('[data-act="creator-unset"]'));
      const cut = QA.unreadable();                                    // the creator open, with a step's panels: nothing cut off
      if (cut.length) throw new Error('the sequence editor, not readable: ' + cut.slice(0, 4).join(' · '));
      // the steps' names at another level, as the app words them
      if (lv && lv.choices.some((x) => x.id === '0.5v')) {
        await choose('#creator select[data-creator="pick"][data-l="level"]', '0.5v');
        await until('step 2 read at 0.5 V', () => QA.creator.checked() && /Gain and distortion at 0\.5 V/.test(($('#creator .cr-step[data-i="1"]') || {}).textContent || ''));
        await choose('#creator select[data-creator="pick"][data-l="level"]', lv.default);
      }
      await type('#crName', 'Self-test line stage');
      await save();
      const mine = await until('saved as yours', () => !QA.S.ui.creator && mineNamed('Self-test line stage'));
      await until('chosen in the form’s list, under Yours', () => $('.wstep.now[data-step="3"]') && $('#wKind') && $('#wKind').value === mine.id && $(`#wKind optgroup[label="Yours"] option[value="${CSS.escape(mine.id)}"]`));
      return mine.id + ', ' + mine.steps.length + ' steps' + (lv ? ', its level at ' + lv.default : '');
    });
    def('the overwrite prompt: change the name, or overwrite it', async () => {
      await openBlank();
      await type('#crName', 'Self-test line stage');
      await save();
      await until('the question', () => $('#creator .cr-ask [data-act="creator-rename"]') && $('#creator .cr-ask [data-act="creator-overwrite"]'));
      await click('#creator .cr-ask [data-act="creator-rename"]');
      await until('the name field, ready to change', () => !$('#creator .cr-ask') && document.activeElement && document.activeElement.id === 'crName');
      await type('#crName', 'Self-test line stage 2');
      await save();
      await until('saved under the other name', () => !QA.S.ui.creator && mineNamed('Self-test line stage 2'));
      await openBlank();
      await type('#crName', 'Self-test line stage');
      await save();
      await click('#creator .cr-ask [data-act="creator-overwrite"]');
      const mine = await until('overwritten: still one of that name, now with the new sequence’s one step', () => {
        const l = (QA.S.server.recipes || []).filter((r) => r.kind === 'user' && r.name === 'Self-test line stage');
        return !QA.S.ui.creator && l.length === 1 && l[0].steps.length === 1 ? l[0] : null;
      });
      return 'asked twice; ' + mine.id + ' overwritten';
    });
    def('a built-in sequence’s name refused: read-only, change the name', async () => {
      const canned = QA.recipeOf('line-solid');
      await openBlank();
      await type('#crName', canned.name);
      await save();
      await until('the read-only question, with Change the name only', () => $('#creator .cr-ask [data-act="creator-rename"]') && !$('#creator .cr-ask [data-act="creator-overwrite"]') && /read-only/.test($('#creator .cr-ask').textContent));
      await click('#creator .cr-ask [data-act="creator-rename"]');
      await click('#creator [data-act="creator-close"]');
      if (QA.S.ui.creator) await click('#creator [data-act="creator-close"]');            // with changes made it asks once more
      await until('the sequence editor closed, nothing saved', () => !QA.S.ui.creator && $('#creator.hidden') && !mineNamed(canned.name));
      return '“' + canned.name + '” refused';
    });
    def('export a sequence to a file and import it again: its name is taken, so the sequence editor asks', async () => {
      const mine = mineNamed('Self-test line stage'), path = DATA() + '/selftest-recipe.json';
      const out = await QA.exportRecipe(mine.id, path);              // the API's way, no native dialog (as the runs' export)
      if (!out || !(out.bytes > 0)) throw new Error('the export: ' + JSON.stringify(out));
      const r = await QA.importRecipe(path);
      if (!r || r.asked !== 'recipe_exists') throw new Error('the import: ' + JSON.stringify(r));
      await until('the sequence editor on the file, asking', () => QA.S.ui.creator && QA.S.ui.creator.mode === 'import' && $('#creator .cr-ask [data-act="creator-overwrite"]'));
      const cut = QA.unreadable();
      if (cut.length) throw new Error('the sequence editor, asking, not readable: ' + cut.slice(0, 4).join(' · '));
      await click('#creator .cr-ask [data-act="creator-rename"]');
      await type('#crName', 'Self-test imported');
      await save();
      const got = await until('imported under its new name', () => !QA.S.ui.creator && mineNamed('Self-test imported'));
      return out.bytes + ' bytes out; in again as ' + got.id;
    });
    def('a level chosen on the Test sequences page: the steps’ names follow it, and the project saves it', async () => {
      await openRecent(first.path);
      await nav('recipes');
      const r = QA.recipeOf('line-solid'), lv = r.levels && r.levels.level;
      if (!lv || !lv.choices.some((x) => x.id === '0.5v')) throw new Error('Line stage, solid-state offers no 0.5 V: ' + JSON.stringify(r.levels));
      const sel = 'select[data-recipe-level="line-solid"][data-level="level"]', card = () => $('.recipe-card[data-recipe="line-solid"]');
      const kept = () => ((QA.S.server.recipeLevels || {})['line-solid'] || {}).level;
      await choose(sel, '0.5v');
      await until('its steps at 0.5 V', () => card() && /Gain and distortion at 0\.5\sV/.test(card().textContent));
      await until('0.5 V saved in the project', () => kept() === '0.5v' && !(QA.S.ui.recipeLevel || {})['line-solid']);
      // the project closed from the top bar and opened again: the card is still at 0.5 V; between, the analyzer's own place
      await click('#bar [data-act="project-close"]');
      await until('the welcome screen', () => !QA.S.server.project && $('#welcome .welcome'));
      await click('#bar .chip[data-page="analyzer"]');
      await until('the Analyzer page with no project open', () => QA.place() === 'analyzer' && $('#panels .place-note') && $('#panels [data-act="char-open"]') && !$('#panels [data-set="analyzer.rate"]'));
      await click('#bar .place [data-page="projects"]');
      await until('the list of projects again', () => QA.place() === 'projects' && $('#welcome .welcome'));
      await openRecent(first.path);
      await nav('recipes');
      await until('still at 0.5 V, the project opened again', () => kept() === '0.5v' && $(sel) && $(sel).value === '0.5v' && card() && /Gain and distortion at 0\.5\sV/.test(card().textContent));
      await choose(sel, lv.default);
      await until('its steps at the default again', () => card() && !/at 0\.5\sV/.test(card().textContent) && /Gain and distortion at 1\sV/.test(card().textContent));
      await until('nothing saved for it', () => kept() === undefined && !(QA.S.ui.recipeLevel || {})['line-solid']);
      return 'at 0.5 V, saved through closing and opening the project, then at ' + lv.default + ' again';
    });
    def('the self-test’s sequences deleted: the lists no longer have them', async () => {
      const mine = (QA.S.server.recipes || []).filter((r) => r.kind === 'user' && /^Self-test (line stage|line stage 2|imported)$/.test(r.name));
      if (mine.length !== 3) throw new Error('the self-test’s sequences: ' + mine.map((r) => r.name).join(', '));
      for (const r of mine) {
        await click(`[data-act="recipe-delete"][data-id="${CSS.escape(r.id)}"]`);
        await click(`[data-act="recipe-delete"][data-id="${CSS.escape(r.id)}"]`);
        await until(r.name + ' gone', () => !QA.recipeOf(r.id) && !$(`.recipe-card[data-recipe="${CSS.escape(r.id)}"]`));
      }
      await nav('session');
      // (a pulldown, or segmented buttons where there are four choices or fewer)
      const offered = $$('#panels [data-ck="session.kind"] option, #panels [data-ck="session.kind"] button').map((o) => (o.tagName === 'OPTION' ? o.value : o.dataset.v));
      if (!offered.length) throw new Error('no Test sequence on the Project page');
      const left = offered.filter((v) => mine.some((r) => r.id === v));
      if (left.length) throw new Error('still offered on the Project page: ' + left.join(', '));
      return mine.length + ' deleted';
    });
  }

  function roundTrip(def) {
    def('save a copy, close, open again from the recent list', async () => {
      const first = QA.S.server.project;
      await nav('session');
      await type('#sName', first.name + ' template');
      QA.S.ui.sName = first.name + ' template';
      const box = $('[data-ui-check="sRuns"]');
      if (box && box.checked) { box.click(); await frame(); }
      await click('[data-act="project-saveas"]');
      await until('the copy', () => QA.S.server.project && QA.S.server.project.name === first.name + ' template');
      if (QA.S.server.project.runs !== 0) throw new Error('the template saved runs');
      await click('[data-act="project-close"]');
      await until('the welcome screen', () => !QA.S.server.project && $('#welcome .welcome'));
      await openRecent(first.path);
      return first.runs + ' runs back';
    });
  }

  // The whole sequence on the demo, every step in its order, in one project (python -m app --smoke --smoke-serial): a list
  // of [name, what it does]. The shards (shards(), below) run these same steps, a few each, every one with a setup of its own.
  function demoSteps() {
    const list = [], def = (name, fn) => { list.push([name, fn]); };
    welcome(def, 'Self-test');
    def('connect (demo)', async () => {
      if (!QA.S.server.analyzer.connected || !QA.S.server.analyzer.demo) {
        await nav('analyzer');
        const b = $('[data-act="connect-demo"]');
        if (b) b.click(); else await QA.post('/api/v1/connect', { demo: true });
      }
      await until('connected', () => QA.S.server.analyzer.connected, 20000);
      return QA.S.server.analyzer.demo ? 'demo' : 'real';
    });
    pageSteps(def);
    def('Level & distortion, once, through the hookup sheet', async () => {
      await nav('thd');
      if (QA.S.server.hookup.confirmed) await QA.post('/api/v1/hookup/revoke', {});
      await until('hookup withdrawn', () => !QA.S.server.hookup.confirmed);
      await choose('select[data-set="thd.fft"]', 32768);
      await settled('thd.fft');
      const r = await runOnce('thd');
      const vals = tileValues();
      if (vals.filter((v) => v !== '—').length < 6) throw new Error('tiles: ' + vals.join(' | '));
      const M = QA.graph.model();
      if (!M || M.kind !== 'spectrum') throw new Error('no spectrum');
      // what the THD+N is made of: three shares that add up, the largest named on its card where no standing needs the line
      // (a page drawn from its presentation has that tile among every reading)
      const every = $('#tiles [data-act="present-detail"][data-fig="*"]');
      if (every && !$('[data-tile="thdn_made"]')) await click('#tiles [data-act="present-detail"][data-fig="*"]');
      const made = r.results.channels.L.made, mt = await until('what THD+N is made of', () => $('[data-tile="thdn_made"]'), 5000).catch(() => null);
      if (every && $('#tiles .detail [data-act="present-detail"][data-fig="*"]')) await click('#tiles .detail [data-act="present-detail"][data-fig="*"]');
      if (!made || Math.abs(made.share.thd + made.share.hum + made.share.noise - 1) > 0.02 || !mt || !/%\s*(noise|distortion|hum)/.test(mt.textContent)) throw new Error('what THD+N is made of: ' + JSON.stringify(made) + ' · ' + (mt && mt.textContent));
      return r.results.summary;
    });
    def('the spectrum on a linear frequency axis, and back', async () => {
      const M0 = QA.graph.model();
      if (!M0 || M0.kind !== 'spectrum' || !M0.x.log) throw new Error('the spectrum starts on a log axis');
      await click('#graph [data-set="thd.fscale"][data-v="Linear"]');
      const M1 = await until('a linear axis, its columns evenly spaced in hertz', () => { const M = QA.graph.model(), sp = QA.S.results.thd && QA.S.results.thd.results.graph.spectrum; return M && M.kind === 'spectrum' && !M.x.log && sp && sp.lin ? M : null; }, 15000);
      const mid = (M1.x.lo + M1.x.hi) / 2;
      if (Math.abs(M1.x.inv(0.5) - mid) > 1) throw new Error('half way across is ' + M1.x.inv(0.5) + ' Hz, not ' + mid);
      const h3 = M1.markers.find((k) => /^H3$/.test(k.name || '')), h2 = M1.markers.find((k) => /^H2$/.test(k.name || '')), tone = M1.markers.find((k) => /^Tone/.test(k.name || ''));
      if (tone && h2 && h3 && Math.abs((h3.x - h2.x) - (h2.x - tone.x)) > 2) throw new Error('the harmonics aren’t evenly spaced: ' + [tone.x, h2.x, h3.x].join(', '));
      const thdn = QA.S.results.thd.results.channels.L.thdn;
      await click('#graph [data-set="thd.fscale"][data-v="Log"]');
      await until('log again, the readings as they were', () => { const M = QA.graph.model(); return M && M.x.log && !QA.S.results.thd.results.graph.spectrum.lin && QA.S.results.thd.results.channels.L.thdn === thdn; }, 15000);
      return 'linear from ' + Math.round(M1.x.lo) + ' Hz to ' + Math.round(M1.x.hi) + ' Hz, then log again';
    });
    def('the harmonics as bars over their table', async () => {
      await until('bars for the harmonics', () => $('#steps .harm-bars') && $$('#steps .hb-col').length >= 4);
      const res = QA.S.results.thd.results, hs = res.channels.L.harmonics.filter((h) => h.n <= 12);
      const withBar = hs.filter((h) => h.dbc !== null).length, drawn = $$('#steps .hb-bar.l').length;
      if (drawn !== withBar) throw new Error(drawn + ' left bars for ' + withBar + ' harmonics above the noise');
      const cols = $$('#steps .hb-col');
      if (!/^H2/.test(cols[0].title) || !/dBc|—/.test(cols[0].title)) throw new Error('the first column: ' + cols[0].title);
      return cols.length + ' harmonics, ' + drawn + ' with a bar on the left';
    });
    def('a harmonic marker and its card', async () => {
      const mk = await until('markers', () => $('.marker[data-id="H2"]') || $('.marker[data-id="H3"]'));
      mk.click();
      await until('the card', () => $('.mcard'));
      const text = $('.mcard').textContent;
      await click('[data-act="marker-close"]');
      return text.slice(0, 60);
    });
    def('a note on the graph, a PNG of it, then delete the note', async () => {
      await click('[data-act="annot-toggle"]');
      const cv = $('#plot'), rc = cv.getBoundingClientRect(), P = QA.graph.PAD, pw = rc.width - P.l - P.r;
      const fire = (type, x, y, on) => (on || cv).dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, clientX: rc.left + x, clientY: rc.top + y }));
      fire('mousedown', P.l + 0.5 * pw, P.t + 60);
      fire('mouseup', P.l + 0.5 * pw, P.t + 60, window);
      const inp = await until('the note box', () => $('#annotInput'));
      inp.value = 'self-test note';
      inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      await until('the note saved and shown', () => (QA.S.results.thd.annotations || []).length === 1 && $('.annot-text'));
      await click('details.menu > summary');
      await click('[data-act="png"][data-theme="bw"]');
      await until('the PNG saved', () => QA.S.ui.toast && /graphs/.test(QA.S.ui.toast.text));
      await click('[data-act="annot-del"]');
      await until('the note gone', () => (QA.S.results.thd.annotations || []).length === 0 && !$('.annot-text'));
      return 'noted, saved black and white, deleted';
    });
    def('zoom the graph by a drag, then Back', async () => {
      const cv = $('#plot'), rc = cv.getBoundingClientRect(), P = QA.graph.PAD, pw = rc.width - P.l - P.r;
      const fire = (type, x, y, on) => (on || cv).dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, clientX: rc.left + x, clientY: rc.top + y }));
      const lo = QA.graph.model().x.lo;
      fire('mousedown', P.l + 0.3 * pw, P.t + 30);
      fire('mousemove', P.l + 0.6 * pw, P.t + 34, window);
      fire('mouseup', P.l + 0.6 * pw, P.t + 34, window);
      await until('zoomed across only', () => QA.graph.model() && QA.graph.model().zoomed && QA.graph.model().x.lo > lo * 1.5 && $('[data-act="zoom-back"]'));
      const z = QA.graph.model().x;
      await until('the stretch at full resolution', () => QA.graph.model() && QA.graph.model().fine, 20000);
      await click('[data-act="zoom-back"]');
      await until('the whole graph', () => QA.graph.model() && !QA.graph.model().zoomed && !QA.graph.model().fine && !$('[data-act="zoom-back"]'));
      return 'zoomed to ' + QA.hzShort(z.lo) + ' – ' + QA.hzShort(z.hi) + ' at full resolution, and back';
    });
    def('the cursor snaps to a peak; two pins and the difference between them', async () => {
      const cv = $('#plot'), rc = cv.getBoundingClientRect(), P = QA.graph.PAD, pw = rc.width - P.l - P.r;
      const M = QA.graph.model(), f0 = QA.S.results.thd.results.fundamentalHz;
      const near = M.cursor(M.x.map(f0 * 1.03));                      // a little to the side of the tone
      if (Math.abs(near.x - f0) > f0 * 0.01) throw new Error('the cursor read ' + near.x + ' Hz, not the tone beside it');
      const tap = (f) => { const x = P.l + QA.graph.model().x.map(f) * pw; ['mousedown', 'mouseup'].forEach((ty, i) => (i ? window : cv).dispatchEvent(new MouseEvent(ty, { bubbles: true, button: 0, clientX: rc.left + x, clientY: rc.top + P.t + 40 }))); };
      tap(f0);
      await until('one pin', () => $$('.pin').length === 1);
      tap(3 * f0);
      await until('two pins and their difference', () => $$('.pin').length === 2 && /Pins 1 to 2: ratio [23]\.\d/.test($('#graphHead').textContent));
      await click('[data-act="snap-toggle"]');
      const off = QA.graph.model().cursor(QA.graph.model().x.map(f0 * 1.03));
      if (Math.abs(off.x - f0) < f0 * 0.01) throw new Error('with Snap off the cursor should stay where it points');
      await click('[data-act="snap-toggle"]');
      await click('.pin');
      await click('.pin');
      await until('no pins', () => !$('.pin'));
      return 'snapped to ' + QA.hzShort(near.x) + '; pinned, measured, removed';
    });
    // a change since the run on show is said in the settings column: none in the title bar; the column's first line counts
    // it, its row gives the run on show's value and an Undo of its own, which puts back that setting alone
    const changedLine = () => { const n = $('#panels .chg-box .chg-n'); return n ? n.textContent : null; };
    const noChip = () => {
      if (!$('#titlebar h1')) throw new Error('no title bar to read');
      if ($('#titlebar .note.amber, #titlebar .note.blue, #titlebar [data-act^="revert"]')) throw new Error('a note about changed settings in the title bar');
    };
    const valueLine = (id) => { const r = $('#panels .row.chg[data-chg="' + id + '"] .was-text'); return r ? r.textContent : ''; };
    def('an analysis setting changed: its row in the settings column, the count at the top, its own Undo', async () => {
      if ($('#panels .chg-box')) throw new Error('a line about changed settings with nothing changed: ' + changedLine());
      // the THD+N card's tile, its weighting menu and all, is its Detail
      const det = $('#tiles .pc[data-fig="thdn"] [data-act="present-detail"]');
      if (det && det.getAttribute('aria-expanded') !== 'true') await click('#tiles .pc[data-fig="thdn"] [data-act="present-detail"]');
      await choose('#tiles select[data-set="thd.weight"]', 'A');
      await until('the A-weighted reading', () => QA.S.results.thd && QA.S.results.thd.results.weighting === 'A');
      const row = await until('the weighting’s row marked Applied, both its values, its Undo', () => {
        const r = $('#panels .row.chg.applied[data-chg="thd.weight"]');
        return r && /Applied/.test((r.querySelector('.tag') || {}).textContent || '') && /^Was None → now A\b/.test(valueLine('thd.weight')) && r.querySelector('.was-undo') ? r : null;
      });
      await until('the count at the top of the column: 1', () => /^1 setting changed since this run/.test(changedLine() || ''));
      noChip();
      const was = row.querySelector('.was-text').textContent;
      await click('#panels .row.chg[data-chg="thd.weight"] .was-undo');
      await until('the weighting put back, the line and the mark gone', () => QA.settings().thd.weight === 'None' && !$('#panels .chg-box') && !$('#panels .row.chg'));
      await until('the readings unweighted again', () => QA.S.results.thd && QA.S.results.thd.results.weighting === 'None', 15000);
      return was + ', put back';
    });
    def('settings changed for the next run: their rows, the count, Undo all puts back each of them', async () => {
      const avg0 = QA.settings().thd.avg, range0 = QA.settings().thd.range;
      await choose('#panels select[data-set="thd.range"]', '12');
      await until('the range’s row marked Next run, with its Undo', () => { const r = $('#panels .row.chg.run[data-chg="thd.range"]'); return r && /Next run/.test(r.querySelector('.tag').textContent) && r.querySelector('.was-undo'); });
      const avg1 = avg0 === 2 ? 4 : 2;
      await choose('select[data-set="thd.avg"]', avg1);
      await until('the count at the top of the column: 2', () => /^2 settings changed since this run/.test(changedLine() || '') && $$('#panels .row.chg[data-chg]').length === 2);
      noChip();
      const say = ($('#panels .chg-box .chg-say') || {}).textContent || '';
      if (!/^All on their rows/.test(say)) throw new Error('where the two are: “' + say + '”');
      // each pair exactly as its control names the two values (a bare range with its unit)
      const rangeWords = (v) => { const t = ($('#panels select[data-set="thd.range"] option[value="' + v + '"]') || {}).textContent || String(v); return /^[−+-]?\d/.test(t) ? t + ' dBV' : t; };
      const avgWords = (v) => ($('select[data-set="thd.avg"] option[value="' + v + '"]') || {}).textContent || String(v);
      const want = { 'thd.range': 'This run ' + rangeWords(range0) + ' → next run +12 dBV', 'thd.avg': 'This run ' + avgWords(avg0) + ' → next run ' + avgWords(avg1) };
      Object.keys(want).forEach((id) => { if (valueLine(id) !== want[id]) throw new Error(id + '’s values: “' + valueLine(id) + '”, not “' + want[id] + '”'); });
      await click('#panels .chg-box [data-act="revert-all"]');
      await until('both put back, the line and the marks gone', () => String(QA.settings().thd.range) === String(range0) && QA.settings().thd.avg === avg0 && !$('#panels .chg-box') && !$('#panels .row.chg'));
      return 'two changed, both put back by Undo all';
    });
    def('waveform view', async () => {
      await click('[data-set="thd.view"][data-v="Waveform"]');
      await until('the waveform', () => QA.graph.model() && QA.graph.model().kind === 'wave');
      await click('[data-set="thd.view"][data-v="Residual"]');
      await until('the residual, with Listen and Save it beside it', () => QA.graph.model() && QA.graph.model().kind === 'residual' && $('[data-act="listen"]') && $('[data-act="listen-save"]'));
      const heard = await QA.blob('/api/v1/runs/' + QA.S.results.thd.runId + '/residual.wav');      // fetched, not played
      if (!(heard.blob.size > 100000) || !(+heard.gainDb > 20)) throw new Error('the residual to hear: ' + heard.blob.size + ' bytes, raised ' + heard.gainDb + ' dB');
      await click('[data-set="thd.view"][data-v="Transfer"]');
      const tm = await until('the transfer curve', () => QA.graph.model() && QA.graph.model().kind === 'transfer' && QA.graph.model());
      if (tm.x.lo !== -100 || tm.x.hi !== 100 || tm.series.length < 3) throw new Error('the transfer curve: ' + tm.series.length + ' lines over ' + tm.x.lo + ' to ' + tm.x.hi);
      // the spectrogram of the block: short frames through it
      await click('[data-set="thd.view"][data-v="Spectrogram"]');
      await until('the block’s spectrogram, its frame under Analysis', () => QA.graph.model() && QA.graph.model().kind === 'spectrogram' && $('select[data-set="thd.sgFrame"]'));
      // its colours, with a colour bar, changed at once from the same run (a view setting): violet to yellow, then back
      const sgRun = QA.S.results.thd.runId, sgWas = QA.settings().thd.sgColours;
      await click('[data-set="thd.sgColours"][data-v="Violet to yellow"]');
      await until('the spectrogram drawn again in violet to yellow, its colour bar beside it, from the same run', () => QA.graph.model() && QA.graph.model().bar && QA.graph.model().bar.name === 'Violet to yellow' && QA.S.results.thd.runId === sgRun);
      await click('[data-set="thd.sgColours"][data-v="' + sgWas + '"]');
      await until('its colours put back', () => QA.graph.model() && QA.graph.model().bar && QA.graph.model().bar.name === sgWas);
      // the envelope, zoomed by typing, and the spectrum of that stretch under the graph
      await click('[data-set="thd.view"][data-v="Envelope"]');
      await until('the envelope, its stretch button waiting for a zoom', () => QA.graph.model() && QA.graph.model().kind === 'envelope' && $('[data-act="stretch"][disabled]'));
      await click('[data-act="axes-toggle"]');
      await until('the axes fields', () => $$('.axes-row input[data-axes]').length === 4);
      await type('[data-axes="x0"]', '20');
      await type('[data-axes="x1"]', '80');
      await click('[data-act="axes-apply"]');
      await until('20 to 80 ms', () => QA.graph.model().zoomed && $('[data-act="stretch"]:not([disabled])'));
      await click('[data-act="stretch"]');
      await until('the stretch’s spectrum and waveform under the graph', () => QA.S.stretch && QA.S.stretch.p.frames > 2000 && $('#prevSpec') && $('#prevSpec').width > 0 && /The stretch from 20/.test($('#steps').textContent));
      await click('[data-act="stretch-close"]');
      await until('the stretch put away', () => !QA.S.stretch && !$('#prevSpec'));
      await click('[data-act="zoom-reset"]');
      await click('[data-act="axes-toggle"]');
      await click('[data-set="thd.view"][data-v="Spectrum"]');
      await until('the spectrum', () => QA.graph.model() && QA.graph.model().kind === 'spectrum');
      // polarity on its card; the two peaks among every reading (the page drawn from its presentation), or their tiles
      const pol = $('[data-tile="polarity"], #tiles .pc[data-fig="polarity"]');
      let pk = $('[data-tile="peaks"]');
      if (!pk && $('#tiles [data-act="present-detail"][data-fig="*"]')) {
        await click('#tiles [data-act="present-detail"][data-fig="*"]');
        pk = await until('every reading', () => $('#tiles .detail [data-tile="peaks"]'), 5000).catch(() => null);
        await click('#tiles .detail [data-act="present-detail"][data-fig="*"]');
      }
      if (!pol || !/normal/i.test(pol.textContent) || !pk || !/dB/.test(pk.textContent)) throw new Error('polarity and peaks: ' + (pol && pol.textContent) + ' · ' + (pk && pk.textContent));
      return 'ok';
    });
    def('a limit on another reading: added, failed by asking for gain, marginal, removed', async () => {
      await nav('thd');
      if (!QA.settings().limits.on) await QA.set('limits', 'on', true);
      await until('the limits card and the readings to choose from', () => $('#moreLimits:not(.hidden) [data-act="rule-add"]:not([disabled])'));
      await click('[data-act="rule-add"]');
      await until('a limit of this page', () => $('#moreLimits select[data-rule="reading"]') && (QA.settings().moreLimits || {}).rules);
      const sel = $('#moreLimits select[data-rule="reading"]');
      sel.value = Array.from(sel.options).find((o) => o.textContent === 'Gain').value;     // (each row by its place, 0.31.0)
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      await until('the limit is on Gain', () => QA.settings().moreLimits.rules[0].reading === 'Gain');
      await type('#moreLimits input[data-rule="max"]', '100');
      await until('at most 100', () => QA.settings().moreLimits.rules[0].max === 100);
      await type('#moreLimits input[data-rule="min"]', '6');
      await until('gain at least 6 dB: a loopback fails it, though its THD+N passes', () => { const v = QA.S.results.thd && QA.S.results.thd.verdict; return v && v.more && v.more[0].state === 'fail' && v.own === true && !v.pass && /FAIL/.test($('#moreLimits').textContent) && /0 of 1 limits on readings/.test($('#graphHead').textContent); });
      await type('#moreLimits input[data-rule="min"]', '-0.1');
      await until('at least -0.1', () => QA.settings().moreLimits.rules[0].min === -0.1);
      await type('#moreLimits input[data-rule="max"]', '0.1');
      await until('at most 0.1', () => QA.settings().moreLimits.rules[0].max === 0.1);
      await type('#moreLimits input[data-rule="margin"]', '0.5');
      await until('passes, inside its margin: marginal', () => { const v = QA.S.results.thd.verdict; return v.pass && v.marginal && /MARGINAL/.test($('#graphHead').textContent); });
      await click('#moreLimits [data-act="rule-del"]');
      await until('the limit gone, the verdict as it was', () => !QA.settings().moreLimits && QA.S.results.thd.verdict && !QA.S.results.thd.verdict.more);
      return 'gain at least 6 dB failed the loopback; ±0.1 with a margin read marginal';
    });
    def('live, Save, Stop', async () => {
      const runs0 = QA.S.server.session.runs;
      await click('[data-act="run"]');
      await until('the sheet or live mode', () => $('#sheet:not(.hidden) .dialog') || QA.S.live, 20000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      await until('live results', () => QA.S.live && QA.S.live.results, 20000);
      await until('a second live block', () => QA.S.live.seq >= 2, 20000);
      await click('[data-act="keep"]');
      await until('the saved run', () => QA.S.server.session.runs > runs0);
      // the recorder: start 10 s, stop it early, then it says where the file went
      await click('#graph details.menu > summary[title^="Record"]');
      await click('[data-act="record"][data-s="10"]');
      await until('recording', () => QA.S.server.live && QA.S.server.live.recording && QA.S.server.live.recording.seconds > 0.3, 15000);
      await click('[data-act="record-stop"]');
      await until('recorded', () => QA.S.server.live.recording.done && $('#banners [data-act="reveal"]'));
      await click('[data-act="stop"]');
      await until('live stopped', () => !QA.S.server.live && !QA.S.server.analyzer.outputOn, 10000);
      return 'saved; recorded and stopped';
    });
    def('Noise & hum live, then Stop: the readings and the graph stay, said stopped and not saved, and Save adds them to the run history', async () => {
      await nav('noise');
      const runs0 = QA.S.server.session.runs;
      await click('#bar [data-act="run"]');                                            // Noise & hum plays nothing: no hookup sheet
      await until('two live updates on Noise & hum', () => QA.S.server.live && QA.S.live && QA.S.live.measurement === 'noise' && QA.S.live.seq >= 2 && $('#tiles .tval'), 20000);
      await click('#bar [data-act="stop"]');
      // (the last update the app analysed before the stop, which the window may not have fetched yet)
      const fz = await until('the view held after the stop, its last update', () => (!QA.S.server.live && QA.S.server.liveFrozen && QA.S.live && QA.S.live.stopped
        && QA.S.live.seq === QA.S.server.liveFrozen.seq ? QA.S.server.liveFrozen : null), 10000);
      if (QA.S.server.analyzer.outputOn) throw new Error('the outputs said on after the stop: ' + QA.S.server.analyzer.outputOn);
      // the tiles as the last update drew them: figures, not the run before nor "not run"
      const vals = await until('the tiles still read', () => { const v = tileValues(); return v.length && v.some((x) => /\d/.test(x)) ? v : null; });
      const line = $('#titlebar .sub').textContent;
      if (!/^Continuous view as it was when stopped at \d\d:\d\d:\d\d/.test(line) || !/not saved yet: Save adds it to the run history/.test(line)) throw new Error('the run line: ' + line);
      const head = $('#graphHead').textContent;
      if (!/Stopped \d\d:\d\d:\d\d · not saved/.test(head) || /Continuous ·/.test(head) || !QA.graph.model()) throw new Error('the graph after the stop: ' + head);
      if ($('#bar [data-act="stop"]') || !$('#bar [data-act="run"]') || $('#graph details.menu > summary[title^="Record"]') || $('#graph [data-act="peak-reset"]')) throw new Error('Stop, Record or Reset peaks still shown as for live, or no Run');
      const bad = QA.unreadable();                                                     // the held view can be read as it stands
      if (bad.length) throw new Error('held, but not readable: ' + bad.slice(0, 4).join(' · '));
      await click('#bar [data-act="keep"]');
      const kept = await until('saved, and the view no longer held', () => (QA.S.server.session.runs > runs0 && !QA.S.server.liveFrozen && !QA.S.live
        && QA.S.results.noise && QA.S.results.noise.runId === QA.S.server.current.noise ? QA.S.results.noise : null), 15000);
      const run = QA.runs().find((r) => r.id === kept.runId) || {};
      if (!run.live) throw new Error('the run saved is not marked saved from live: ' + kept.runId);
      return vals.length + ' tiles held after the stop at ' + fz.at.slice(11, 19) + '; saved as ' + kept.runId;
    });
    def('a diagnostics bundle', async () => {
      await nav('analyzer');
      QA.S.ui.toast = null;
      await click('[data-act="diag-bundle"]');
      await until('the bundle', () => QA.S.ui.toast && /^Saved .*diagnostics_/.test(QA.S.ui.toast.text), 30000);
      return QA.S.ui.toast.text;
    });
    def('Noise & hum, once, averaged', async () => {
      await nav('noise');
      await choose('select[data-set="noise.avg"]', 2);
      await settled('noise.avg');
      const r = await runOnce('noise');
      await until('its spectrum', () => QA.graph.model() && QA.graph.model().kind === 'spectrum');
      // the hum and the noise without it on cards of their own, and the hum by itself over two cycles of the mains
      const ht = await until('the hum and the hiss', () => $('#tiles .pc[data-fig="hum"]') && $('#tiles .pc[data-fig="hiss"]'));
      if (!ht || r.results.channels.L.hiss === undefined) throw new Error('hum and hiss: ' + (ht && ht.textContent));
      // [design F4/F5 2, 5]: the window's four costs and the averages in effect in the noise's Detail, each block its own
      // capture in a run
      await click('#tiles .pc[data-fig="noise"] [data-act="present-detail"]');
      const av = await until('the noise card’s detail', () => $('#tiles .detail'));
      if (!/0 %: 2 averages, each block its own capture/.test(av.textContent) || !/each block its own capture/.test(QA.graph.model().hint)) throw new Error('the averages in effect: ' + av.textContent.slice(0, 300) + ' · ' + QA.graph.model().hint);
      if (!/peak sidelobe level/.test(av.textContent) || !/ENBW \d/.test(av.textContent)) throw new Error('the window’s costs: ' + av.textContent.slice(0, 300));
      await click('#tiles .detail [data-act="present-detail"]');
      await click('[data-set="noise.view"][data-v="Hum"]');
      const hm = await until('the hum graph', () => QA.graph.model() && QA.graph.model().kind === 'hum' && QA.graph.model());
      if (!/two cycles of the mains/.test(hm.hint) || hm.series.length < 1) throw new Error('the hum graph: ' + hm.hint);
      await click('[data-set="noise.view"][data-v="Spectrum"]');
      await until('the spectrum again', () => QA.graph.model() && QA.graph.model().kind === 'spectrum');
      await choose('select[data-set="noise.avg"]', 1);
      return r.results.summary + ' · ' + r.results.averages + ' averages';
    });
    def('Frequency response, log sweep, all three views', async () => {
      await nav('fr');
      const r = await runOnce('fr');
      for (const v of ['Phase', 'Group delay', 'Gain']) {
        await click(`[data-set="fr.view"][data-v="${v}"]`);
        await until(v, () => QA.graph.model() && QA.graph.model().title === v);
      }
      for (const [v, kind] of [['Impulse', 'ir'], ['Step', 'ir'], ['Harmonics', 'sweepharm'], ['Spectrogram', 'spectrogram']]) {
        await click(`#graph [data-set="fr.view"][data-v="${v}"]`);
        await until(v, () => QA.graph.model() && QA.graph.model().kind === kind && QA.settings().fr.view === v);
      }
      await click('#graph [data-set="fr.view"][data-v="Gain"]');
      await until('gain again', () => QA.graph.model() && QA.graph.model().title === 'Gain');
      // THD from the sweep: a row of All results, in dB (since 0.15.0 the page is its run's presentation; none found,
      // "<" and the floor with why, is tests/test_present_analog.py's)
      if (!$('#tiles section.detail[aria-label="All results"]')) await click('#tiles [data-act="present-detail"][data-fig="*"]');
      const row = await until('THD from the sweep, in dB', () => $$('#tiles section.detail[aria-label="All results"] tbody tr').find((e) => /^THD from the sweep, at 1 kHz/.test(e.textContent.trim()) && /dB/.test(e.textContent)));
      await click('#tiles [data-act="present-detail"][data-fig="*"]');
      return r.results.summary + ' · ' + row.textContent.replace(/\s+/g, ' ').trim().slice(0, 60);
    });
    def('an LTspice simulation over the response: import, show, hide, delete', async () => {
      await nav('fr');
      let text = 'Freq.\tV(out)\n';
      for (let i = 0; i <= 60; i++) { const f = 10 * Math.pow(10, i / 15), g = -10 * Math.log10(1 + Math.pow(f / 20000, 2)); text += f.toExponential(6) + '\t(' + g.toExponential(6) + 'dB,' + (-Math.atan(f / 20000) * 180 / Math.PI).toExponential(6) + '°)\n'; }
      const r = await QA.post('/api/v1/references', { text, name: 'Self-test sim' });
      await click('#graph [data-set="fr.view"][data-v="Gain"]');
      await until('the dashed simulation', () => QA.graph.model() && QA.graph.model().series.some((s) => s.dash && s.dash[0] === 7) && $('[data-act="lt-toggle"][data-id="' + r.id + '"].legend'));
      await click('.legend[data-act="lt-toggle"][data-id="' + r.id + '"]');
      await until('hidden', () => !QA.S.server.references.find((x) => x.id === r.id).shown && !QA.graph.model().series.some((s) => s.dash && s.dash[0] === 7));
      await click('[data-act="lt-delete"][data-id="' + r.id + '"]');
      await until('deleted', () => !(QA.S.server.references || []).length);
      return 'imported ' + r.traces.length + ' trace, drawn, hidden, deleted';
    });
    def('Frequency response, stepped', async () => {
      await click('[data-set="fr.method"][data-v="Stepped"]');
      await choose('select[data-set="fr.ppo"]', '1');
      await settled('fr.ppo');
      const r = await runOnce('fr', 90000);
      await click('[data-set="fr.method"][data-v="Chirp"]');
      return r.results.method + ' · ' + r.results.graph.L.f.length + ' tones';
    });
    def('Frequency response, noise', async () => {
      await click('[data-set="fr.method"][data-v="Noise"]');
      await choose('select[data-set="fr.navg"]', 4);
      await settled('fr.navg');
      const r = await runOnce('fr', 90000);
      await click('#graph [data-set="fr.view"][data-v="Coherence"]');
      await until('coherence', () => QA.graph.model() && QA.graph.model().kind === 'coherence');
      await click('#graph [data-set="fr.view"][data-v="Gain"]');
      await click('[data-set="fr.method"][data-v="Chirp"]');
      if (!(r.results.channels.L.cohMean > 0.99)) throw new Error('loopback coherence ' + r.results.channels.L.cohMean);
      return r.results.method + ' · coherence ' + r.results.channels.L.cohMean;
    });
    def('stepped frequency sweep', async () => {
      await nav('tvf');
      await choose('select[data-set="tvf.pts"]', '1');
      await choose('select[data-set="tvf.fft"]', 8192);
      await choose('select[data-set="tvf.settle"]', 'null');
      await until('settings', () => QA.settings().tvf.fft === 8192 && QA.settings().tvf.settle === null && QA.settings().tvf.pts === '1');
      const r = await runOnce('tvf', 120000);
      // every step a row of the page's one table of steps (Sweep data), each row picking its step's preview
      await click('#tiles [data-act="present-detail"][data-fig="#steps"]');
      await until('the steps table', () => $$('#tiles .dt.steps tbody tr[data-act="step-pick"]').length === r.results.steps.length);
      // a step's preview: click the first, then Next, then close it
      await click('#tiles .dt.steps [data-act="step-pick"][data-i="0"]');
      await until('step 1 previewed', () => QA.S.stepPrev[r.runId + ':0'] && $('#prevSpec') && $('#prevSpec').width > 0);
      await click('#steps [data-act="step-move"][data-d="1"]');
      await until('step 2 previewed', () => QA.S.stepPrev[r.runId + ':1'] && QA.S.ui.stepPick.i === 1);
      await click('#steps [data-act="step-close"]');
      await until('the preview closed', () => !$('#prevSpec'));
      for (const v of ['Phase', 'Harmonics', 'THD+N']) { await choose('select[data-set="tvf.show"]', v); await until(v, () => QA.settings().tvf.show === v); }
      // drag the limit handle up 40 px: the limit follows, then put it back
      const h = await until('the limit handle', () => $('.handle[data-page="tvf"]'));
      const rc = h.getBoundingClientRect(), before = QA.settings().limits.tvf;
      h.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, clientX: rc.left + 8, clientY: rc.top + 8 }));
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: rc.left + 8, clientY: rc.top + 8 - 40 }));
      await frame();
      window.dispatchEvent(new MouseEvent('mouseup', {}));
      const after = await until('the dragged limit', () => (QA.settings().limits.tvf !== before ? QA.settings().limits.tvf : null));
      if (!(after > before)) throw new Error('the limit moved the wrong way: ' + before + ' to ' + after);
      await QA.set('limits', 'tvf', before);
      return r.results.summary + ' · limit dragged ' + before + ' to ' + after + ' dB';
    });
    def('a sweep draws itself as it runs: the curve grows point by point, then the finished result takes its place', async () => {
      await nav('tvf');
      await choose('select[data-set="tvf.pts"]', '6');
      await until('six steps to the octave', () => QA.settings().tvf.pts === '6');
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await click('[data-act="run"]');
      await until('the sheet or the job', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== before), 10000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      // the curve drawn point by point, counted for each reading drawn: where the page's reading shows a dash at the
      // first steps (THD+N at 20 Hz on a small FFT), the graph draws another until the page's own has a point
      const drawn = [];
      let head = '', strip = '', title = null;
      const j = await until('the job to end, its curve seen on the way', () => {
        const x = QA.S.server.job, M = QA.graph.model();
        if (x && x.id !== before && x.state === 'running' && M && M.growing && QA.S.growing) {
          const n = M.series.length ? M.series[0].pts.length : 0;
          if (M.title !== title) { title = M.title; drawn.push([]); }
          const of = drawn[drawn.length - 1];
          if (of[of.length - 1] !== n) of.push(n);
          head = $('#graphHead').textContent;
          const b = $('#plotEmpty');                    // over the growing curve: a strip with this sweep's own count
          if (b.classList.contains('top') && /Measurement in progress/.test(b.textContent) && /\d+ of \d+/.test(b.textContent) && b.querySelector('[role="progressbar"][aria-valuenow]')) strip = b.textContent;
        }
        return x && x.id !== before && x.state !== 'running' ? x : null;
      }, 120000);
      if (j.state !== 'done') throw new Error('job ' + j.state + ': ' + (j.error || ''));
      const sizes = drawn.length ? drawn[drawn.length - 1] : [];                  // the reading on show when the sweep ended
      if (sizes.length < 3 || drawn.some((of) => of.some((n, i) => i && n < of[i - 1]))) throw new Error('the curve was seen at ' + drawn.map((of) => of.join(', ')).join(' points, then of another reading at ') + ' points');
      if (!/THD\+N vs frequency, so far/.test(head) || !/Measuring/.test(head)) throw new Error('its head said: ' + head.slice(0, 120));
      if (!strip) throw new Error('no strip over the growing curve saying the measurement is in progress, with its steps counted');
      const r = await resultsFor('tvf', j.runIds[0]);
      await until('the finished graph in its place', () => { const M = QA.graph.model(); return M && !M.growing && !QA.S.growing && M.kind !== 'growing'; });
      if (sizes[sizes.length - 1] > r.results.steps.length) throw new Error(sizes[sizes.length - 1] + ' points drawn of a sweep of ' + r.results.steps.length);
      if (!QA.S.help.topics.plot_growing) throw new Error('the growing graph has no note in the Guide');
      await choose('select[data-set="tvf.pts"]', '1');
      await until('one step to the octave again', () => QA.settings().tvf.pts === '1');
      return 'seen at ' + sizes.join(', ') + ' of ' + r.results.steps.length + ' points';
    });
    def('the graph’s ranges typed: Axes, four fields, Apply; Back and Reset undo it as they do a drag', async () => {
      await nav('tvf');
      await until('the sweep’s graph, not zoomed', () => { const M = QA.graph.model(); return M && !M.growing && !M.zoomed && $('[data-act="axes-toggle"]'); });
      await click('[data-act="axes-toggle"]');
      await until('the four fields, holding the ranges on show', () => $$('.axes-row input[data-axes]').length === 4 && +$('[data-axes="x0"]').value > 0 && $('[data-axes="y0"]').value === '');
      await type('[data-axes="x0"]', '100');
      await type('[data-axes="x1"]', '10k');
      await click('[data-act="axes-apply"]');
      await until('100 Hz to 10 kHz, the whole height', () => { const M = QA.graph.model(); return M && M.zoomed && Math.abs(M.x.lo - 100) < 1e-6 && Math.abs(M.x.hi - 10000) < 1e-6; });
      await type('[data-axes="y0"]', '-120');
      await type('[data-axes="y1"]', '-80');
      await click('[data-act="axes-apply"]');
      await until('−120 to −80 dB as well', () => { const M = QA.graph.model(); return M && Math.abs(M.y.lo + 120) < 1e-6 && Math.abs(M.y.hi + 80) < 1e-6 && M.zoomDepth === 2; });
      await type('[data-axes="x0"]', '5k');
      await type('[data-axes="x1"]', '50');
      await click('[data-act="axes-apply"]');
      await until('from above to: said, and nothing changed', () => /from is below to/.test($('.axes-row').textContent) && QA.graph.model().zoomDepth === 2);
      await click('[data-act="zoom-back"]');
      await until('Back: one step out', () => QA.graph.model().zoomDepth === 1);
      await click('[data-act="zoom-reset"]');
      await until('Reset: the whole graph', () => !QA.graph.model().zoomed);
      await click('[data-act="axes-toggle"]');
      await until('the fields away', () => !$('.axes-row'));
      return '100 Hz to 10 kHz, then −120 to −80 dB, typed; Back and Reset undid them';
    });
    def('stepped level sweep', async () => {
      await nav('tvl');
      await type('input[data-set="tvl.from"]', '-20');
      await type('input[data-set="tvl.step"]', '5');
      await choose('select[data-set="tvl.fft"]', 8192);
      await until('settings', () => QA.settings().tvl.from === -20 && QA.settings().tvl.step === 5 && QA.settings().tvl.fft === 8192);
      const r = await runOnce('tvl', 120000);
      await choose('select[data-set="tvl.show"]', 'Noise modulation');
      // (its figure in the presentation: a reading of every reading, its card offered by Cards)
      await until('the noise by band, a curve a step, and its figure', () => QA.graph.model() && QA.graph.model().kind === 'noisemod' && QA.graph.model().series.length >= 4 && ((QA.S.results.tvl || {}).present || { figures: [] }).figures.some((f) => f.id === 'noiseMod'));
      for (const v of ['Output level', 'Gain', 'THD+N']) { await choose('select[data-set="tvl.show"]', v); await until(v, () => QA.settings().tvl.show === v); }
      return r.results.summary;
    });
    def('the level set at the output: volts, a level sweep in volts, watts refused without a load', async () => {
      // The demo is a loopback, so the probe reads 0 dB of gain and 0.5 V out takes -6.02 dBV from the generator.
      await click('[data-set="tvl.drive"][data-v="Output volts"]');
      await type('input[data-set="tvl.fromV"]', '0.05');
      await type('input[data-set="tvl.toV"]', '0.5');
      await until('settings', () => QA.settings().tvl.drive === 'Output volts' && QA.settings().tvl.fromV === 0.05 && QA.settings().tvl.toV === 0.5);
      const r = await runOnce('tvl', 120000);
      if (!r.results.drive || Math.abs(r.results.drive.generatorDbv + 6.02) > 0.1) throw new Error('drive: ' + JSON.stringify(r.results.drive));
      const M = await until('the graph in volts', () => { const x = QA.graph.model(); return x && x.x.log && /V RMS out/.test(x.xUnit) ? x : null; });
      await click('[data-set="tvl.drive"][data-v="Generator"]');
      await nav('thd');
      await click('[data-set="thd.drive"][data-v="Output watts"]');
      await until('the load warning', () => $('.hint.bad') && /load/.test($('.hint.bad').textContent));
      await click('[data-set="thd.drive"][data-v="Output volts"]');
      await type('input[data-set="thd.outV"]', '0.5');
      await until('0.5 V', () => QA.settings().thd.outV === 0.5 && QA.settings().thd.drive === 'Output volts');
      const t = await runOnce('thd');
      const d = t.results.drive;
      if (!d || Math.abs(d.generatorDbv + 6.02) > 0.1) throw new Error('thd drive: ' + JSON.stringify(d));
      await until('the output card', () => $('[data-tile="drive"], #tiles .pc[data-fig="output"]'));
      await click('[data-set="thd.drive"][data-v="Generator"]');
      await until('back to the generator', () => QA.settings().thd.drive === 'Generator');
      return r.results.summary + ' · ' + M.xUnit + ' · generator ' + d.generatorDbv.toFixed(2) + ' dBV for ' + d.text;
    });
    def('impedance: the jig on the Project page, unbalanced, a sweep', async () => {
      // The demo is a loopback, not a jig: the reading is meaningless, but the page, the hookup and the graph are real.
      await QA.set('session', 'dut', 'jig');
      await QA.set('session', 'device', 'Demo part');
      await QA.set('path', 'mode', 'Unbalanced');
      await nav('imp');
      const r = await runOnce('imp', 60000);
      for (const v of ['Phase', 'R and X', 'Impedance']) { await click(`#graph [data-set="imp.view"][data-v="${v}"]`); await until(v, () => QA.graph.model() && QA.graph.model().kind === 'imp' && QA.settings().imp.view === v); }
      await QA.set('path', 'mode', 'Balanced');
      await QA.set('session', 'dut', 'none');
      return r.results.summary.slice(0, 50);
    });
    def('crosstalk sweep: each channel alone', async () => {
      await nav('xtalk');
      await choose('select[data-set="xtalk.pts"]', '1');
      await choose('select[data-set="xtalk.fft"]', 8192);
      await until('settings', () => QA.settings().xtalk.pts === '1' && QA.settings().xtalk.fft === 8192);
      const r = await runOnce('xtalk', 90000);
      await until('the crosstalk graph', () => QA.graph.model() && QA.graph.model().kind === 'xtalk');
      return r.results.summary;
    });
    def('repeat: the square wave again and again, Stop saves the last pass', async () => {
      await nav('wave');
      const before = QA.S.server.session.runs;
      const job0 = QA.S.server.job ? QA.S.server.job.id : null;
      const pressed = !!$('[data-act="run-mode"][aria-pressed="true"]');    // as it was found: put back once the passes are done
      if (!pressed) await click('[data-act="run-mode"]');
      await click('[data-act="run"]');
      await until('the sheet or the job', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== job0), 10000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      await until('three passes', () => QA.S.server.job && QA.S.server.job.id !== job0 && QA.S.server.job.kind === 'repeat' && QA.S.server.job.cycle >= 3, 60000);
      await until('a pass on the graph', () => QA.graph.model() && QA.S.results.wave && QA.S.results.wave.runId === null);
      await click('[data-act="stop"]');
      await until('the last pass saved', () => QA.S.server.job.state === 'done' && QA.S.server.session.runs === before + 1 && QA.S.results.wave && QA.S.results.wave.runId, 30000);
      if (!pressed) { await click('[data-act="run-mode"][aria-pressed="true"]'); await until('Continuous released, as it was', () => $('[data-act="run-mode"][aria-pressed="false"]')); }
      return QA.S.server.job.cycle + ' passes, the last saved as ' + QA.S.results.wave.runId;
    });
    def('signal generator: a square wave for two seconds, then what came back', async () => {
      await nav('gen');
      await choose('select[data-set="gen.signal"]', 'Square');
      await QA.set('gen', 'duration', 2);
      await choose('select[data-set="gen.fft"]', 8192);
      await until('settings', () => QA.settings().gen.signal === 'Square' && QA.settings().gen.duration === 2 && QA.settings().gen.fft === 8192);
      const r = await runOnce('gen', 90000);
      await until('the spectrum of what came back', () => QA.graph.model() && QA.graph.model().kind === 'spectrum');
      const h3 = (r.results.channels.L.harmonics || []).find((h) => h.n === 3);
      if (!h3 || h3.dbc === null || Math.abs(h3.dbc + 9.54) > 1) throw new Error('a square wave’s third harmonic should be 9.5 dB down, not ' + (h3 && h3.dbc));
      return r.results.summary;
    });
    def('overload recovery: a burst with a quieter tone after it, read on a loopback', async () => {
      await nav('gen');
      await choose('select[data-set="gen.signal"]', 'Burst');
      await QA.set('gen', 'down', 20);
      await QA.set('gen', 'on', 20);
      await QA.set('gen', 'period', 200);
      await choose('select[data-set="gen.fft"]', 65536);
      await until('settings', () => QA.settings().gen.signal === 'Burst' && QA.settings().gen.down === 20 && QA.settings().gen.period === 200 && QA.settings().gen.fft === 65536);
      const r = await runOnce('gen', 90000);
      const rv = r.results.recovery;
      if (!rv || rv.overloaded || Math.abs(rv.channels.L.compression) > 0.2 || rv.channels.L.recoveryMs > 2) throw new Error('recovery on a loopback: ' + JSON.stringify(rv && rv.channels));
      await until('its tile', () => $('[data-tile="recovery"]') && /not overloaded/.test($('[data-tile="recovery"]').textContent));
      await click('[data-set="gen.view"][data-v="Recovery"]');
      const M = await until('the recovery graph', () => QA.graph.model() && QA.graph.model().kind === 'recovery' && QA.graph.model());
      if (!/Not overloaded/.test(M.chip) || Math.abs(M.x.hi - 200) > 1) throw new Error('the recovery graph: ' + M.chip + ' · to ' + M.x.hi + ' ms');
      await click('[data-set="gen.view"][data-v="Spectrum"]');
      await choose('select[data-set="gen.signal"]', 'Sine');
      await choose('select[data-set="gen.fft"]', 8192);
      await until('a sine again', () => QA.settings().gen.signal === 'Sine' && QA.settings().gen.fft === 8192);
      return rv.text;
    });
    def('switching transients: the demo thumps while the app listens', async () => {
      await nav('pop');
      await QA.set('pop', 'duration', 3);
      await choose('#panels select[data-set="pop.range"]', '0');
      await until('settings', () => QA.settings().pop.range === 0 && QA.settings().pop.duration === 3);
      const r = await runOnce('pop', 90000);
      await until('the pop on the graph', () => QA.graph.model() && QA.graph.model().kind === 'pop');
      if (!r.results.channels.L.found) throw new Error('no pop found');
      await click('#graph [data-set="pop.view"][data-v="Whole recording"]');
      await until('the whole recording', () => QA.graph.model() && QA.graph.model().kind === 'popwhole');
      await click('#graph [data-set="pop.view"][data-v="The pop"]');
      return r.results.summary;
    });
    def('frequency sweep from an outside source: the panels listen instead of play, and say when a test file’s tones are too short', async () => {
      await nav('tvf');
      await click('[data-set="tvf.source"][data-v="Outside source"]');
      await until('the listening panels', () => QA.settings().tvf.source === 'Outside source' && /Acquisition timeout/.test($('#panels').textContent) && /Test file: sample rate/.test($('#panels').textContent));
      if (!/listens for up to/.test(document.body.textContent)) throw new Error('the next-run line still says what it would play');
      await QA.set('tvf', 'fileTone', 1);
      await until('a tone too short for the sweep, said', () => /Shorter than the/.test($('#panels').textContent));
      await QA.set('tvf', 'fileTone', 3);
      await click('[data-set="dac.source"][data-v="Analyzer outputs"]');
      await until('back to playing its own tones', () => QA.settings().tvf.source === 'The analyzer' && !/Acquisition timeout/.test($('#panels').textContent));
      return 'listen, silence, reference and the test file’s fields shown; a 1 s tone flagged';
    });
    def('wow & flutter: the analyzer’s own tone, swung ±0.1 % at 4 Hz, read back', async () => {
      await nav('wf');
      await click('[data-set="wf.source"][data-v="The analyzer"]');
      await QA.set('wf', 'duration', 8);
      await QA.set('wf', 'depth', 0.1);
      await until('settings', () => QA.settings().wf.source === 'The analyzer' && QA.settings().wf.duration === 8 && QA.settings().wf.depth === 0.1);
      const r = await runOnce('wf', 90000);
      await until('the departure on the graph', () => QA.graph.model() && QA.graph.model().kind === 'wfdev');
      const L = r.results.channels.L;
      if (!L || Math.abs(L.weightedPeak - 0.1) > 0.01) throw new Error('read ' + (L && L.weightedPeak) + ' %, not about 0.1 %');
      await click('#graph [data-set="wf.view"][data-v="Spectrum"]');
      await until('the speed’s spectrum', () => QA.graph.model() && QA.graph.model().kind === 'wfspec');
      await click('#graph [data-set="wf.view"][data-v="Deviation"]');
      await QA.set('wf', 'depth', 0);
      await click('[data-set="wf.source"][data-v="Outside source"]');
      return r.results.summary;
    });
    def('readings over time: a tone logged for three seconds', async () => {
      await nav('trend');
      await QA.set('trend', 'duration', 3);
      await choose('select[data-set="trend.fft"]', 8192);
      await until('settings', () => QA.settings().trend.fft === 8192 && QA.settings().trend.duration === 3);
      const r = await runOnce('trend', 90000);
      await until('the graph against time', () => QA.graph.model() && QA.graph.model().kind === 'trend');
      if (r.results.points < 5) throw new Error('only ' + r.results.points + ' readings');
      return r.results.summary;
    });
    def('a measurement in progress: the graph of the run before is put away, this measurement’s own progress in its place; cancelled, it is back', async () => {
      const box = () => $('#plotEmpty');
      // a noise reading has no steps to count: its bar runs on the time it is expected to take
      await nav('noise');
      const was = { fft: QA.settings().noise.fft, avg: QA.settings().noise.avg };
      await until('the run before, on show', () => QA.graph.model() && $('#tiles .tval') && !$('#tiles .stale-note'));
      const run0 = QA.S.results.noise.runId;
      await QA.api('PATCH', '/api/v1/settings', { noise: { fft: 65536, avg: 8 } });           // eleven seconds of listening: long enough to look
      await until('the setting', () => QA.settings().noise.avg === 8);
      let job0 = QA.S.server.job ? QA.S.server.job.id : null;
      await QA.post('/api/v1/run', { measurement: 'noise' });
      await until('the job', () => QA.S.server.job && QA.S.server.job.id !== job0 && QA.jobActive(QA.S.server.job));
      await until('said in the graph, with a bar of its own, and nothing of the run before drawn', () => /Measurement in progress/.test(box().textContent) && /Noise & hum/.test(box().textContent)
        && box().querySelector('[role="progressbar"]') && QA.graph.model() === null && /is hidden until this one ends/.test(box().textContent) && !/PASS|FAIL/.test($('#graphHead').textContent));
      // (the page is its run's presentation: its cards say in a line of their own that they are the run before's)
      await until('the cards marked as the run before', () => $('#tiles .stale-note') && /from the run before/.test($('#tiles').textContent));
      const timed = await until('its own progress: the time it takes', () => { const mm = /about [\d.]+ s/.exec(box().textContent); return mm && box().querySelector('.fill.timed') ? mm[0] : null; });
      await until('ended: the new run on show, nothing marked old', () => !QA.jobActive(QA.S.server.job) && QA.graph.model() && QA.S.results.noise.runId !== run0 && !/in progress|on its way/.test(box().textContent) && !$('#tiles .stale-note'), 40000);
      await QA.api('PATCH', '/api/v1/settings', { noise: was });
      await until('the settings back', () => QA.settings().noise.avg === was.avg);
      // a response of four long sweeps counts them, and is cancelled between two: the run before comes back as it was
      await nav('fr');
      const fwas = { len: QA.settings().fr.len, sweeps: QA.settings().fr.sweeps, method: QA.settings().fr.method };
      await QA.api('PATCH', '/api/v1/settings', { fr: { method: 'Chirp', len: 262144, sweeps: 4 } });
      await until('four long sweeps', () => QA.settings().fr.sweeps === 4 && QA.settings().fr.len === 262144);
      if (!QA.S.results.fr || !QA.S.results.fr.results) await runOnce('fr', 60000);
      await until('a response on show', () => QA.graph.model() && QA.S.results.fr && QA.S.results.fr.runId);
      const frun = QA.S.results.fr.runId;
      job0 = QA.S.server.job ? QA.S.server.job.id : null;
      await click('[data-act="run"]');
      await until('the sheet or the job', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== job0), 10000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      await until('in progress, the response before put away', () => QA.S.server.job && QA.S.server.job.id !== job0 && /Measurement in progress/.test(box().textContent) && /Frequency response/.test(box().textContent) && QA.graph.model() === null, 20000);
      await click('[data-act="stop"]');
      const j = await until('cancelled', () => { const x = QA.S.server.job; return x && x.id !== job0 && !QA.jobActive(x) ? x : null; }, 30000);
      await until('the run before on show again, as it was', () => QA.graph.model() && QA.S.results.fr.runId === frun && !/in progress|on its way/.test(box().textContent) && !$('#tiles').classList.contains('stale'));
      if (j.state === 'done') throw new Error('the response finished before it could be cancelled');
      await QA.api('PATCH', '/api/v1/settings', { fr: fwas });
      await until('the response’s settings back', () => QA.settings().fr.sweeps === fwas.sweeps && QA.settings().fr.len === fwas.len);
      return 'noise: in progress, ' + timed + ', then the new run; response: cancelled (' + j.state + '), the run before back';
    });
    def('an attenuator after the outputs: typed on the Signal path page, levels stay the device’s, the hookup asked again, a run reads the device', async () => {
      await nav('signal');
      await type('input[data-set="path.pad"]', '40');
      await until('40 dB, and what it means said under it', () => QA.settings().path.pad === 40 && /the analyzer plays 40 dB more, 100 times the voltage/.test($('#panels').textContent) && /can give the device [+−-]?[\d.]+ dBV at most/.test($('#panels').textContent));
      await nav('thd');
      const lv = QA.settings().thd.level;
      await until('the level’s note names what the analyzer plays', () => /· the analyzer plays [+−-]?[\d.]+ dBV/.test($('#panels').textContent));
      await until('the next run’s path goes through it', () => /a 40 dB attenuator/.test($('#panels .next-run').textContent));
      await type('input[data-set="thd.level"]', '-30');
      await until('−30 dBV at the device', () => QA.settings().thd.level === -30);
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await until('Level & distortion’s own bar', () => { QA.renderNow(); return QA.page() === 'thd' && $('[data-act="run-mode"]'); });
      const putBack = await runWayOnce();
      (await until('Run', () => $('[data-act="run"]:not([disabled])'))).click();
      await until('Run taken', () => $('#sheet:not(.hidden) .dialog') || QA.S.server.job);
      putBack();
      await until('the hookup sheet: asked again, the attenuator among its checks and drawn on the leads', () => { const d = $('#sheet:not(.hidden) .dialog'); return d && /attenuator of 40 dB/.test(d.textContent) && /would get all of it/.test(d.textContent) && /−40 dB/.test(d.textContent); });
      await confirmSheet();
      const j = await until('the run', () => { const x = QA.S.server.job; return x && x.id !== before && !QA.jobActive(x) ? x : null; }, 60000);
      if (j.state !== 'done') throw new Error('job ' + j.state + ': ' + (j.error || ''));
      const r = await resultsFor('thd', j.runIds[0]);
      const ch = r.results.channels.L;
      if (Math.abs(ch.gain) > 0.05 || Math.abs(ch.level + 30) > 0.05) throw new Error('through the simulated attenuator the gain read ' + ch.gain + ' dB and the level ' + ch.level + ' dBV');
      await nav('signal');
      await type('input[data-set="path.pad"]', '0');
      await until('taken out again', () => QA.settings().path.pad === 0 && !/the analyzer plays \d+ dB more/.test($('#panels').textContent));
      await nav('thd');
      await type('input[data-set="thd.level"]', String(lv));
      await until('the level as it was', () => QA.settings().thd.level === lv);
      return 'through 40 dB: gain ' + QA.sg(ch.gain, 3) + ' dB at ' + QA.m(ch.level, 2) + ' dBV at the device';
    });
    def('maximum output: the search for 1 % THD+N', async () => {
      await nav('maxout');
      await choose('select[data-set="maxout.fft"]', 8192);
      await until('settings', () => QA.settings().maxout.fft === 8192);
      const r = await runOnce('maxout', 90000);
      await until('the search graph', () => QA.graph.model() && QA.graph.model().kind === 'maxsearch');
      if (!r.results.steps.length || !r.results.channels.L) throw new Error('no search steps');
      return r.results.summary;
    });
    def('intermodulation: SMPTE at one level, CCIF against level', async () => {
      await nav('imd');
      await choose('#panels select[data-set="imd.std"]', 'SMPTE');
      await choose('select[data-set="imd.fft"]', 32768);
      await until('settings', () => QA.settings().imd.fft === 32768 && QA.settings().imd.std === 'SMPTE');
      const r = await runOnce('imd');
      await until('the spectrum with the tones marked', () => QA.graph.model() && QA.graph.model().kind === 'spectrum' && QA.graph.model().markers.length >= 2);
      await choose('#panels select[data-set="imd.std"]', 'Multitone');
      await click('[data-set="imd.mtExtra"][data-v="Off"]');
      await until('multitone settings', () => QA.settings().imd.std === 'Multitone' && QA.settings().imd.mtExtra === 'Off');
      const mt = await runOnce('imd');
      await click('[data-set="imd.view"][data-v="Distortion against frequency"]');
      await until('the multitone’s distortion against frequency', () => QA.graph.model() && QA.graph.model().kind === 'mtdist' && QA.graph.model().series.length >= 4);
      if (!((mt.results.channels.L || {}).segments || []).length) throw new Error('no stretches between the tones');
      await click('[data-set="imd.view"][data-v="Spectrum"]');
      await click('[data-set="imd.mtExtra"][data-v="On"]');
      await choose('#panels select[data-set="imd.std"]', 'CCIF');
      await click('[data-set="imd.mode"][data-v="Sweep"]');
      await type('input[data-set="imd.from"]', '-30');
      await type('input[data-set="imd.step"]', '10');
      await until('sweep settings', () => QA.settings().imd.mode === 'Sweep' && QA.settings().imd.from === -30 && QA.settings().imd.step === 10);
      const s = await runOnce('imd', 60000);
      await until('the IMD curve', () => QA.graph.model() && QA.graph.model().kind === 'imdsweep');
      await click('[data-set="imd.mode"][data-v="Single"]');
      await choose('#panels select[data-set="imd.std"]', 'SMPTE');
      return r.results.summary + ' · ' + s.results.summary;
    });
    def('intermodulation: Three-tone at one level, its three tones and products marked', async () => {
      await nav('imd');
      await choose('#panels select[data-set="imd.std"]', 'Three-tone');
      await choose('select[data-set="imd.fft"]', 32768);
      await until('settings', () => QA.settings().imd.std === 'Three-tone' && QA.settings().imd.fft === 32768 && QA.settings().imd.mode === 'Single');
      const r = await runOnce('imd');
      await until('the spectrum with the three tones marked', () => { const M = QA.graph.model(); return M && M.kind === 'spectrum' && ['t1', 't2', 't3'].every((id) => M.markers.some((x) => x.id === id)); });
      const C = r.results.channels || {};
      if (!(C.L || C.R) || !((C.L || C.R).products || []).length) throw new Error('no product of the three tones in the result');
      const bad = QA.unreadable();
      if (bad.length) throw new Error('not readable: ' + bad.slice(0, 4).join(' · '));
      await choose('#panels select[data-set="imd.std"]', 'SMPTE');
      await until('SMPTE again', () => QA.settings().imd.std === 'SMPTE');
      return r.results.summary;
    });
    def('square and triangle: a period, the edges, the readings', async () => {
      await nav('wave');
      await choose('select[data-set="wave.fft"]', 16384);
      await choose('select[data-set="wave.avg"]', 2);
      await until('settings', () => QA.settings().wave.fft === 16384 && QA.settings().wave.avg === 2);
      const r = await runOnce('wave');
      if (!(r.results.channels.L.riseUs > 0) || r.results.channels.L.overshootPct > 1) throw new Error('square: ' + JSON.stringify(r.results.channels.L));
      for (const v of ['Rising edge', 'Falling edge', 'One period']) { await click(`[data-set="wave.view"][data-v="${v}"]`); await until(v, () => QA.graph.model() && QA.graph.model().kind === 'sqwave' && QA.settings().wave.view === v); }
      await click('[data-set="wave.shape"][data-v="Triangle"]');
      const t = await runOnce('wave');
      if (!(t.results.channels.L.linearityPct < 1)) throw new Error('triangle: ' + JSON.stringify(t.results.channels.L));
      await click('[data-set="wave.shape"][data-v="Square"]');
      return r.results.summary + ' · ' + t.results.summary;
    });
    def('an overlay on the square wave: an earlier run under the one on show', async () => {
      await nav('wave');
      const shown = QA.S.server.current.wave, other = (QA.S.server.runs || []).filter((r) => r.meas === 'wave' && r.id !== shown).map((r) => r.id).pop();
      if (!shown || !other) throw new Error('needs two square-wave runs');
      await until('the graph', () => QA.graph.model());
      const n0 = QA.graph.model().series.length;
      await QA.put('/api/v1/overlays/wave', { runIds: [other] });
      await until('the overlay drawn', () => QA.graph.model() && QA.graph.model().series.length > n0 && QA.graph.model().series.some((s) => s.color === '--ov1' && s.dash));
      await QA.put('/api/v1/overlays/wave', { runIds: [] });
      await until('the overlay gone', () => QA.graph.model() && QA.graph.model().series.length === n0);
      return other + ' under ' + shown;
    });
    def('output impedance: the load swap waits for Continue, then the hookup lapses', async () => {
      // The demo is a loopback, so nothing changes between the loads: the run warns that the load wasn't swapped.
      await QA.set('session', 'dut', 'device');
      await QA.set('session', 'device', 'Demo amplifier');
      await QA.set('session', 'load', 8);
      await nav('zout');
      await type('input[data-set="zout.load2"]', '4');
      await choose('select[data-set="zout.pts"]', '1');
      await choose('select[data-set="zout.fft"]', 8192);
      await until('settings', () => QA.settings().zout.load2 === 4 && QA.settings().zout.pts === '1' && QA.settings().zout.fft === 8192);
      const runs0 = QA.S.server.session.runs;
      await click('[data-act="run"]');
      // the sheet may open a frame after the click: wait for it, or for the job's first stop
      await until('the sheet or the wait banner', () => $('#sheet:not(.hidden) .dialog') || $('.banner.wait [data-act="job-continue"]'), 20000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      await until('the wait banner', () => $('.banner.wait [data-act="job-continue"]'), 60000);
      if (QA.S.server.analyzer.outputOn) throw new Error('an output played while waiting');
      // the stop as steps: its head, what the result rests on, the second load's rating and how the inputs sense said
      // before them, each thing to do numbered (the swap, the inputs left where they sense), what it reads next and
      // about how long (in whole seconds or minutes), its Continue named for what was done, and the bench as it is to
      // be, drawn (the 4 Ω load), readable in the banner
      const wb = $('.banner.wait'), steps = wb.querySelectorAll('ol.wait-steps li').length;
      const first = wb.querySelector('ul.wait-caution') ? wb.querySelector('ul.wait-caution').textContent : '';
      if (!(first.indexOf('The result uses the loads as given') >= 0 && first.indexOf('The result uses') < first.indexOf('must be rated') && first.indexOf('must be rated') < first.indexOf('sensing path'))) throw new Error('what to know first, in its order: ' + first);
      if (steps < 2 || !/second load, 4 Ω/.test(wb.textContent) || !/Then it reads: the second pass, into 4 Ω · about \d+ (s|min)$/m.test(wb.querySelector('.wait-reads').textContent)) throw new Error('the stop: ' + wb.textContent);
      if (!wb.querySelector('ul.wait-caution') || !/must be rated for at least/.test(wb.querySelector('ul.wait-caution').textContent)
        || wb.querySelector('ul.wait-caution').compareDocumentPosition(wb.querySelector('ol.wait-steps')) !== Node.DOCUMENT_POSITION_FOLLOWING) throw new Error('the rating isn’t said before the swap: ' + wb.textContent);
      if (!/The result uses the loads as given/.test(wb.textContent) || !/Done: load swapped/.test($('.banner.wait [data-act="job-continue"]').textContent)) throw new Error('the stop’s words or its Continue: ' + wb.textContent);
      const stopDrawn = await until('the stop’s drawing', () => QA.selftestDrawn(wb));
      if (!/4 Ω load on each/.test(stopDrawn.textContent)) throw new Error('the stop’s drawing: ' + stopDrawn.textContent);
      const stopSaid = QA.selftestJudge(stopDrawn, 'the stop’s drawing', wb.querySelector('.wait-drawing').clientWidth);
      await click('.banner.wait [data-act="job-continue"]');
      const j = await until('the job to finish', () => { const x = QA.S.server.job; return x && x.state !== 'running' && x.state !== 'waiting' ? x : null; }, 90000);
      // into a simulated loudspeaker: worked out from the run on show, on a tile and a graph of its own
      await choose('select[data-set="zout.spk"]', 'Simulated 8 Ω');
      const sr = await until('the response into a loudspeaker', () => { const x = QA.S.results.zout; return x && x.results && x.results.speaker && x.results.channels.L.spk ? x : null; }, 15000);
      if (!/simulated 8 Ω two-way/.test(sr.results.speaker.name)) throw new Error('into a loudspeaker: ' + JSON.stringify(sr.results.speaker));
      await until('its card', () => $('#tiles .pc[data-fig="speaker"]'));
      await click('[data-set="zout.show"][data-v="Into a loudspeaker"]');
      await until('its graph', () => QA.graph.model() && QA.graph.model().kind === 'zoutspk' && /prediction/.test(QA.graph.model().chip));
      await click('[data-set="zout.show"][data-v="Impedance"]');
      await choose('select[data-set="zout.spk"]', 'Off');
      await until('off again', () => QA.settings().zout.spk === 'Off');
      if (j.state !== 'done') throw new Error('job ' + j.state + ': ' + (j.error || ''));
      await until('the run', () => QA.S.server.session.runs > runs0);
      const r = await resultsFor('zout', j.runIds[0]);
      await until('the impedance graph', () => QA.graph.model() && QA.graph.model().kind === 'zout');
      for (const v of ['Damping factor', 'Phase', 'R and X', 'Impedance']) { await click(`[data-set="zout.show"][data-v="${v}"]`); await until(v, () => QA.settings().zout.show === v); }
      if (QA.S.server.hookup.confirmed) throw new Error('the hookup should lapse after a load swap');
      if (!r.results.checks.some((c) => /swapped/.test(c.text))) throw new Error('no warning about an unswapped load');
      // the same page turned to the device's input: a resistor in series, the fall read at the output
      await click('[data-set="zout.side"][data-v="Input"]');
      await type('input[data-set="zout.rs"]', '22k');
      await until('its input, through 22 k', () => QA.settings().zout.side === 'Input' && QA.settings().zout.rs === 22000 && /Series resistor/.test($('#panels').textContent));
      const jb = QA.S.server.job ? QA.S.server.job.id : null;
      await click('[data-act="run"]');
      await until('the sheet or the stop for the resistor', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== jb && QA.S.server.job.state === 'waiting'), 30000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      await until('it waits for the resistor, outputs off', () => QA.S.server.job && QA.S.server.job.id !== jb && QA.S.server.job.state === 'waiting' && /resistor in series/.test($('#banners').textContent) && !QA.S.server.analyzer.outputOn, 60000);
      await click('.banner.wait [data-act="job-continue"]');
      const ji = await until('the job to finish', () => { const x = QA.S.server.job; return x && x.id !== jb && x.state !== 'running' && x.state !== 'waiting' ? x : null; }, 90000);
      if (ji.state !== 'done') throw new Error('input impedance: ' + ji.state + ' ' + (ji.error || ''));
      const zi = await resultsFor('zout', ji.runIds[ji.runIds.length - 1]);
      const zc = zi.results.channels.L;
      if (zi.results.side !== 'input' || Math.abs(zc.z1k / 47000 - 1) > 0.06 || Math.abs(zc.rp / 47000 - 1) > 0.06) throw new Error('the simulated 47 k input read ' + JSON.stringify(zc));
      await until('its cards', () => $('#tiles .pc[data-fig="z1k"]') && /Input impedance/.test($('#tiles .pc[data-fig="z1k"]').textContent) && /kΩ/.test($('#tiles .pc[data-fig="z1k"]').textContent) && /Input impedance/.test(QA.graph.model().title));
      await click('[data-set="zout.side"][data-v="Output"]');
      await until('the output again', () => QA.settings().zout.side === 'Output');
      await QA.set('session', 'load', 0);
      await QA.set('session', 'dut', 'none');
      return r.results.summary.slice(0, 60) + ' · its stop in ' + steps + ' steps, drawn ' + stopSaid;
    });
    def('an overlay on the spectrum', async () => {
      await nav('thd');
      await runOnce('thd');
      const b = await until('an overlay button', () => $('[data-act="film-overlay"]:not([disabled])'));
      b.click();
      await until('the overlay drawn', () => { const M = QA.graph.model(); return M && M.series.some((s) => /--ov/.test(s.color)); });
      // with a run laid over the graph: the two side by side, every reading and what changed, and saved as CSV
      const ct = await until('the runs side by side', () => $('#compare:not(.hidden) .compare-table') && QA.S.compare[QA.page()] && QA.S.compare[QA.page()].t);
      if (ct.runs.length !== 2 || ct.delta !== 'difference' || !ct.rows.some((r) => r.deltaL)) throw new Error('side by side: ' + JSON.stringify(ct).slice(0, 300));
      if ($$('#compare .table-row').length < 3 || !/change/.test($('#compare .table-head').textContent)) throw new Error('the side-by-side table: ' + $('#compare').textContent.slice(0, 200));
      await click('[data-act="compare-save"]');
      await until('the CSV saved', () => QA.S.ui.toast && /Saved reports\/compare_/.test(QA.S.ui.toast.text));
      await click('[data-act="overlay-remove"]');
      await until('the table gone with the overlay', () => $('#compare').classList.contains('hidden'));
      await until('the overlay gone', () => !(QA.S.server.overlays.thd || []).length);
      return 'ok';
    });
    def('an LTspice transient beside the measured harmonics: ticks on the spectrum, a column in the table', async () => {
      await nav('thd');
      await click('#graph [data-set="thd.view"][data-v="Spectrum"]');
      let text = 'time\tV(out)\n';
      for (let i = 0; i <= 4000; i++) { const t = i * 2.5e-6, w = 2 * Math.PI * 1000 * t; text += t.toExponential(9) + '\t' + (1.414 * Math.sin(w) + 0.01414 * Math.sin(2 * w) + 0.004 * Math.sin(3 * w)).toExponential(9) + '\n'; }
      const r = await QA.post('/api/v1/references', { text, name: 'Self-test transient' });
      if (r.kind !== 'tran' || Math.abs(r.traces[0].thd + 39.6) > 0.3 || r.traces[0].f0 !== 1000) throw new Error('read as ' + JSON.stringify(r.traces[0]));
      QA.ltDone(r);
      await until('the ticks, the legend and the column', () => QA.graph.model() && QA.graph.model().series.filter((s) => s.sim === r.id).length >= 2
        && $('.legend[data-act="lt-toggle"][data-id="' + r.id + '"]') && $('#steps .sim-col') && /Simulated/.test($('#steps .table-head').textContent));
      const h2 = $$('#steps .table-row')[0].querySelector('.sim-col').textContent;
      if (!/^−40\.0 dBc/.test(h2)) throw new Error('the table shows H2 as ' + h2);
      if (!$('#panels [data-act="lt-toggle"][data-id="' + r.id + '"]')) throw new Error('not listed in the LTspice panel');
      await click('.legend[data-act="lt-toggle"][data-id="' + r.id + '"]');
      await until('hidden', () => !QA.graph.model().series.some((s) => s.sim) && !$('#steps .sim-col'));
      await nav('fr');
      await until('no transient listed on Frequency response (its panels belong to Level & distortion)', () => !$('[data-act="lt-toggle"][data-id="' + r.id + '"]'), 4000);
      await nav('thd');
      await click('#panels [data-act="lt-delete"][data-id="' + r.id + '"]');
      await until('deleted', () => !(QA.S.server.references || []).length);
      return 'THD ' + r.traces[0].thd + ' dB, H2 ' + h2;
    });
    def('a sequence of your own into two loads: it stops for each, the outputs off, and its card has a row for each step', async () => {
      await QA.set('session', 'dut', 'device');
      await QA.set('session', 'device', 'Demo amplifier');
      await QA.set('session', 'load', 8);
      const mine = await QA.post('/api/v1/recipes', { name: 'Self-test, two loads', about: 'Made by the self-test.', before: 'Set the volume where it will be used.', steps: [
        { meas: 'thd', name: 'Distortion into 4 Ω', load: 4 }, { meas: 'noise', name: 'Noise, the 4 Ω on' },
        { meas: 'thd', name: 'Distortion into 8 Ω', load: 8 }, { meas: 'noise', name: 'Noise, the 8 Ω on' }] });
      await click('[data-act="nav"][data-page="recipes"]');
      const runBtn = '[data-act="recipe-run"][data-id="' + mine.id + '"]';
      await until('the sequence among yours, its loads beside its steps', () => $(runBtn) && !$(runBtn).disabled && /4\sΩ/.test($(runBtn).closest('.recipe-card').textContent) && /8\sΩ/.test($(runBtn).closest('.recipe-card').textContent));
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await click(runBtn);
      // what it needs set first is on the Run sheet, confirmed once there, never a stop once it runs
      await until('the Run sheet, saying what to set before it starts', () => $('#sheet:not(.hidden) .before-box') && /Set the volume where it will be used/.test($('#sheet .before-box').textContent), 10000);
      $$('#sheet:not(.hidden) [data-act="hookup-check"]').forEach((c) => { if (!c.checked) c.click(); });
      await frame();
      if (!$('#sheet:not(.hidden) [data-act="hookup-confirm"]:disabled')) throw new Error('Confirm and run before what it needs set first was ticked');
      await confirmSheet();
      const asked = [];
      const j = await until('the job to finish', () => {
        const x = QA.S.server.job;
        if (!x || x.id === before) return null;
        if (x.state === 'waiting' && x.prompt) {
          const b = $('.banner.wait [data-act="job-continue"]'), key = x.progress.index + ' ' + x.prompt.step + ' ' + x.prompt.load;
          if (b && asked.indexOf(key) < 0) {
            if (QA.S.server.analyzer.outputOn) throw new Error('an output played while it asked');
            asked.push(key);
            b.click();
          }
          return null;
        }
        return x.state !== 'running' ? x : null;
      }, 240000);
      if (j.state !== 'done') throw new Error('job ' + j.state + ': ' + (j.error || ''));
      if (asked.join() !== '0 load 4,2 load 8') throw new Error('it asked ' + asked.join() + ' (its before is never a stop)');
      if (j.runIds.length !== 4 || j.results.map((r) => r.load).join() !== '4,4,8,8') throw new Error('runs ' + j.runIds.join() + ' into ' + j.results.map((r) => r.load).join());
      // the window followed the recipe (the preference is on): since 0.52.0 to the Test sequences page, where it stays;
      // the last step's run is the one its page shows
      await until('the window on the Test sequences page, the last step’s run on its page', () => QA.page() === 'recipes' && QA.S.server.current.noise === j.runIds[3]);
      await until('four rows on its card', () => $('.recipe-run') && $$('.recipe-run .table-row').length === 4);
      if (QA.S.server.hookup.confirmed) throw new Error('the hookup should lapse after the loads were swapped');
      if (QA.settings().session.load !== 8) throw new Error('the Project page’s load should have followed to 8 Ω: ' + QA.settings().session.load);
      const r = await QA.get('/api/v1/runs/' + j.runIds[0] + '/results');
      if (r.results.loadOhms !== 4) throw new Error('the first run was into ' + r.results.loadOhms + ' Ω, not 4');
      await QA.del('/api/v1/recipes/' + mine.id);
      await until('the sequence gone', () => !(QA.S.server.recipes || []).some((x) => x.id === mine.id));
      await QA.set('session', 'load', 0);
      await QA.set('session', 'dut', 'none');
      return asked.length + ' stops for a load, runs ' + j.runIds.join(', ');
    });
    def('nothing to tick: Run runs the page; several measurements started from outside run as one job, and a report of them', async () => {
      await nav('fr');
      if ($('[data-act="run"]').textContent.trim() !== 'Run') throw new Error('Run says ' + $('[data-act="run"]').textContent);
      if ($('.nav-meas input') || $('[data-act="ticks-toggle"]') || $('#sequence')) throw new Error('something to tick is still in the window');
      if (QA.S.server.settings.sequence || QA.S.server.view.mode) throw new Error('the state still has ticks or a mode');
      if (!QA.S.server.hookup.confirmed) { await click('.bar [data-act="check"]'); await confirmSheet(); await until('confirmed', () => QA.S.server.hookup.confirmed); }
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await QA.post('/api/v1/sequence', { measurements: ['thd', 'noise'], show: true });       // as a script would
      await until('the progress line says which of how many', () => { const x = QA.S.server.job; return x && x.id !== before && (x.state !== 'running' || /Sequence \d of 2/.test($('#banners').textContent)); }, 20000);
      const j = await jobDone(90000, before);
      if (j.kind !== 'sequence' || j.measurements.join() !== 'thd,noise' || j.runIds.length !== 2) throw new Error('the job: ' + JSON.stringify([j.kind, j.measurements, j.runIds]));
      await until('the window went with it to the last of them', () => QA.page() === 'noise' && QA.S.results.noise && QA.S.results.noise.runId === j.runIds[1]);
      await click('[data-act="report-open"]');
      await click('[data-act="rs-make"]');
      await until('the report', () => QA.S.ui.toast && /^Saved/.test(QA.S.ui.toast.text), 60000);
      return j.runIds.join(', ');
    });
    def('the report builder: every run, black and white, with the log', async () => {
      await click('[data-act="report-open"]');
      await click('[data-act="rs-set"][data-k="scope"][data-v="all"]');
      await click('[data-act="rs-set"][data-k="theme"][data-v="bw"]');
      await click('[data-act="rs-set"][data-k="views"][data-v="all"]');
      for (const k of ['contents', 'harmonics', 'combined']) if (!QA.S.ui.report.sections[k]) await click('[data-act="rs-sec"][data-k="' + k + '"]');
      await until('every view, contents, harmonics, the runs together', () => QA.S.ui.report.views === 'all' && QA.S.ui.report.sections.contents && QA.S.ui.report.sections.harmonics && QA.S.ui.report.sections.combined);
      await click('[data-act="rs-sec"][data-k="log"]');
      await until('the choices', () => QA.S.ui.report.scope === 'all' && QA.S.ui.report.theme === 'bw' && QA.S.ui.report.sections.log);
      QA.S.ui.toast = null;
      await click('[data-act="rs-make"]');
      await until('the report', () => QA.S.ui.toast && /^Saved/.test(QA.S.ui.toast.text), 120000);
      const text = QA.S.ui.toast.text;
      await click('[data-act="report-open"]');
      await until('the last choices saved', () => QA.S.ui.report.open && QA.S.ui.report.scope === 'all' && QA.S.ui.report.sections.log);
      QA.S.ui.report.scope = 'shown'; QA.S.ui.report.theme = 'light'; QA.S.ui.report.sections.log = false;
      await click('[data-act="rs-cancel"]');
      return text;
    });
    def('Explain, the guide and a topic', async () => {
      await click('[data-act="explain"]');
      await until('badges', () => $$('.badge').length >= 5);
      await click('#tiles .info');
      await until('the (i)’s popover, with More', () => $('#infoPop:not(.hidden) .pop-name') && $('#infoPop .pop-more'));
      await click('#infoPop .pop-more');
      await until('the topic in the Guide, the popover closed', () => $('#guide .topic') && $('#infoPop.hidden'));
      await click('[data-act="explain"]');
      await click('[data-act="topic-close"]');
      return $$('#guide .gsec').length + ' guide sections';
    });
    def('the graph taller by its handle, then filling the window, then as it was', async () => {
      await nav('thd');
      const box = $('#plotBox'), grip = $('#plotGrip'), h0 = box.offsetHeight, rc = grip.getBoundingClientRect();
      grip.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, clientX: rc.left + 20, clientY: rc.top + 4 }));
      window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: rc.left + 20, clientY: rc.top + 124 }));
      window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, clientX: rc.left + 20, clientY: rc.top + 124 }));
      await until('120 px taller', () => Math.abs($('#plotBox').offsetHeight - (h0 + 120)) <= 2 && QA.graph.model());
      grip.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
      await until('filling the window', () => QA.S.ui.plotFill && $('#plotBox').offsetHeight > 250 && Math.abs($('#plotBox').offsetHeight - QA.plotHeight()) <= 2);
      const filled = $('#plotBox').offsetHeight;
      // (the traces' line under the plot, where it stands there, within the window with the graph's head and the plot)
      const cap = $('#plotCaption'), head = $('#graphHead');
      if (cap && !cap.classList.contains('hidden') && cap.getBoundingClientRect().bottom - head.getBoundingClientRect().top > $('#main').clientHeight + 1) throw new Error('filling the window, the line under the plot falls below it');
      grip.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
      QA.S.ui.plotH = h0; QA.saveUi(); QA.render();
      await until('as it was', () => !QA.S.ui.plotFill && Math.abs($('#plotBox').offsetHeight - h0) <= 2);
      return h0 + ' px, ' + (h0 + 120) + ' px, filling at ' + filled + ' px, back';
    });
    def('theme: light, auto, dark again; a date form; a panel folded and back', async () => {
      const was = QA.S.ui.theme;
      await click('.bar [data-act="theme"]');
      await until('another appearance', () => QA.S.ui.theme !== was && $('#app').classList.contains(QA.theme()));
      await click('.bar [data-act="theme"]');
      await click('.bar [data-act="theme"]');
      await until('the first appearance again', () => QA.S.ui.theme === was && $('#app').classList.contains(QA.theme()));
      await nav('analyzer');
      await click('[data-act="dates"][data-v="ISO"]');
      if (QA.fmtDay('2026-11-11T08:00:00', true) !== '2026-11-11') throw new Error('ISO dates read ' + QA.fmtDay('2026-11-11T08:00:00', true));
      await click('[data-act="dates"][data-v="Auto"]');
      const n0 = $$('#panels .panel .row').length;
      await click('#panels [data-act="panel-fold"]');
      await until('a panel folded', () => $('#panels .panel.folded') && $$('#panels .panel .row').length < n0);
      await click('#panels .panel.folded [data-act="panel-fold"]');
      await until('and back', () => !$('#panels .panel.folded') && $$('#panels .panel .row').length === n0);
      return QA.S.ui.theme + ', dates ' + QA.S.ui.dates;
    });
    def('every view of every page with a run draws, or says what it needs', async () => {
      const done = [];
      for (const page of QA.MEAS) {
        if (!QA.S.results[page]) continue;
        await nav(page);
        const groups = (QA.S.schema.groups[page]) || {};
        const keys = Object.keys(groups).filter((k) => groups[k].kind === 'view' && groups[k].type === 'enum' && (k === 'view' || k === 'show'));
        for (const k of keys) {
          const was = QA.settings()[page][k];
          for (const v of groups[k].choices) {
            await QA.set(page, k, v);
            await until(page + '.' + k + ' = ' + v, () => QA.settings()[page][k] === v);
            await frame(); await frame();
            const empty = ($('#plotEmpty') || {}).textContent || '';
            if (!QA.graph.model() && !/needs/.test(empty)) throw new Error(page + ' ' + v + ': no graph and no reason (' + empty + ')');
            done.push(page + ':' + v);
          }
          await QA.set(page, k, was);
        }
      }
      return done.length + ' views';
    });
    roundTrip(def);
    recipeFileSteps(def);
    def('the analyzer’s own figures from the welcome screen: the card, the sheet, a choice at the prompt, the ending and its readout', async () => {
      const back = QA.S.server.project;
      await nav('session');
      await click('[data-act="project-close"]');
      const label = QA.S.server.analyzer.unitLabel;
      if (!label) throw new Error('the unit has no label to be named by');
      const card = await until('the card on the welcome screen, naming the unit by its label', () => { const c = $('#welcome .char-card'); return c && c.textContent.indexOf(label) >= 0 && $('#welcome .char-card [data-act="char-open"]') ? c : null; });
      if (QA.S.server.analyzer.serial && card.textContent.indexOf(QA.S.server.analyzer.serial) >= 0) throw new Error('the welcome card shows the serial');
      // balanced inputs are characterised too (0.51.0): each of their rates says its own state, never "not supported"
      const balDac = Array.from(document.querySelectorAll('#welcome .char-card [data-item^="balanced|dac|"] .char-item-state'));
      if (balDac.length !== 3 || balDac.some((e) => /Not supported/.test(e.textContent))) throw new Error('balanced not said: ' + card.textContent.slice(0, 200));
      // the one choice of wiring, then the one button
      await click('#welcome [data-act="char-pick"][data-v="unbalanced"]');
      await until('unbalanced inputs chosen', () => $('#welcome [data-act="char-pick"][data-v="unbalanced"][aria-checked="true"]') && $('#welcome .wbuttons [data-act="char-open"][data-wiring="unbalanced"]'));
      await click('#welcome .wbuttons [data-act="char-open"]');
      await until('the sheet', () => $('#sheet:not(.hidden) .char-dialog'));
      // (the sheet for unbalanced inputs: the balanced characterisation is a run of its own, not offered here)
      if ($('#sheet [data-act="char-tick"][data-key="balanced"]')) throw new Error('balanced inputs offered on the sheet for unbalanced inputs');
      // the characterisation for unbalanced inputs and the polarity: the baseline and the wait after a rate change unticked
      for (const k of ['baseline', 'rate-wait']) if (QA.S.ui.charSheet.ticks[k]) await click(`#sheet [data-act="char-tick"][data-key="${k}"]`);
      for (const k of ['unbalanced', 'polarity']) if (!QA.S.ui.charSheet.ticks[k]) await click(`#sheet [data-act="char-tick"][data-key="${k}"]`);
      // no level is chosen for the person: Start waits, saying why, and no tick is offered until one is; then 0 dBV
      if ($('#sheet .char-levels [aria-checked="true"]')) throw new Error('a level is chosen before the person chose one');
      if (document.querySelectorAll('#sheet .char-levels .char-level-words').length !== 3) throw new Error('what each level covers isn’t in view');
      if (!$('#sheet [data-act="char-start"]:disabled') || !/Choose a level first\./.test($('#sheet .dialog-buttons').textContent)) throw new Error('Start doesn’t wait for a level, saying why');
      if ($('#sheet [data-act="char-check"]')) throw new Error('a hookup to confirm before a level is chosen');
      await click('#sheet [data-act="char-level"][data-v="0"]');
      await until('0 dBV chosen, its ticks there', () => $('#sheet .char-levels button.on[data-v="0"]') && document.querySelectorAll('#sheet [data-act="char-check"]').length === 2);
      await until('its cabling listed: the cell', () => /1\.5 V dry cell held on each/.test($('#sheet').textContent));
      if (!$('#sheet [data-act="char-start"]:disabled')) throw new Error('Start before its hookup was confirmed');
      // each tick redraws the sheet: the boxes are looked up afresh each time
      const nChecks = document.querySelectorAll('#sheet [data-act="char-check"]').length;
      for (let i = 0; i < nChecks; i++) await click(`#sheet [data-act="char-check"][data-i="${i}"]`);
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await click('#sheet [data-act="char-start"]');
      // the bench rewired at each prompt, each a numbered list: the shorting caps, the loopback, the swap
      for (const st of ['shorted', 'loopback', 'swap']) {
        await until('the ' + st + ' prompt, as a list', () => { const j = QA.S.server.job; return j && j.id !== before && j.state === 'waiting' && j.prompt.step === st && document.querySelectorAll('#welcome .banner.wait ol.wait-steps li').length >= 1 && $('#welcome .banner.wait [data-act="job-continue"]'); }, 60000);
        // the connectors its steps name set apart, whole (IN L+, never a part of a word), and its own wiring drawn
        const conn = $$('#welcome .banner.wait b.conn').map((e) => e.textContent);
        if (!conn.length || conn.some((x) => !/^(IN|OUT) [LR][+−]?$/.test(x))) throw new Error('the ' + st + ' prompt’s connectors: ' + conn.join(', '));
        QA.selftestJudge(QA.selftestDrawn($('#welcome .banner.wait')), 'the ' + st + ' prompt’s drawing', $('#welcome .banner.wait .wait-drawing').clientWidth);
        await click('#welcome .banner.wait [data-act="job-continue"]');
        await until('it goes on', () => QA.S.server.job.state !== 'waiting' || QA.S.server.job.prompt.step !== st, 15000);
      }
      await until('the polarity’s choices, and no plain Continue', () => { const j = QA.S.server.job; return j && j.id !== before && j.state === 'waiting' && $('#welcome .banner.wait [data-act="job-choose"][data-id="check"]') && $('#welcome .banner.wait [data-act="job-choose"][data-id="skip"]') && !$('#welcome .banner.wait [data-act="job-continue"]'); }, 120000);
      if (!/Check polarity now/.test($('#welcome .banner.wait').textContent)) throw new Error('the choice isn’t named for what it does');
      await click('#welcome .banner.wait [data-act="job-choose"][data-id="check"]');
      for (const c of ['L', 'R']) {
        // what is done before Continue, then numbered on after it, what is done once it is pressed: the cell
        await until('IN ' + c + '’s cell, its steps as a list, the cell after Continue', () => { const j = QA.S.server.job; return j.state === 'waiting' && j.prompt.step === 'polarity:' + c && document.querySelectorAll('#welcome .banner.wait ol.wait-steps li').length === 4 && /Once you press/.test($('#welcome .banner.wait').textContent); }, 30000);
        await click('#welcome .banner.wait [data-act="job-continue"]');
        await until('it goes on', () => QA.S.server.job.state !== 'waiting' || QA.S.server.job.prompt.step !== 'polarity:' + c, 15000);
      }
      const j = await jobDone(60000, before);
      const end = (j.results[0] || {}).ending || '';
      if (!end) throw new Error('it ended in silence: ' + JSON.stringify(j.results).slice(0, 200));
      // a line per rate (since 0.37.0): each said in the card's ending
      const lines = ((j.results[0] || {}).endingRates || []).map((x) => x.words);
      if (lines.length < 3) throw new Error('no line per rate: ' + JSON.stringify(j.results[0]).slice(0, 200));
      await until('the ending said, in the card, a line per rate', () => $('#welcome .char-ending') && lines.every((l) => $('#welcome .char-ending').textContent.indexOf(l) >= 0));
      const ro = await until('the readout, as tables', () => $('#sheet:not(.hidden) .char-readout'));
      // a populated row: the 0 dBV range's noise, L and R, at 48 kHz, figures not dashes
      const row = Array.from(ro.querySelectorAll('.table-row')).find((r) => /^0 dBV/.test(r.textContent.trim()));
      if (!row || !/48 kHz/.test(ro.textContent) || (row.textContent.match(/−\d+\.\d/g) || []).length < 2) throw new Error('the readout’s 0 dBV row: ' + (row ? row.textContent : 'none'));
      const cut = QA.unreadable();
      if (cut.length) throw new Error('the readout, not readable: ' + cut.slice(0, 4).join(' · '));
      await click('#sheet [data-act="char-view-close"]');
      await until('the readout put away', () => !QA.S.ui.charView);
      await openRecent(back.path);
      await nav('analyzer');
      await until('the Analyzer page: what is saved, one item per row, the DAC characterisation there', () => $('#panels .char-list') && /For analogue measurements/.test($('#panels .char-list').textContent) && /For DAC measurements/.test($('#panels .char-list').textContent) && [48000, 96000, 192000].every((r) => /^Characterised /.test(($(`#panels [data-item="unbalanced|dac|${r}"] .char-item-state`) || { textContent: '' }).textContent.trim())));
      return end;
    });
    def('all project settings: exported to a file, imported again, the device’s details left alone', async () => {
      await nav('session');
      await until('its two buttons', () => $('#panels [data-act="setup-export"]') && $('#panels [data-act="setup-import"]'));
      const path = QA.S.server.app.dataDir + '/selftest.qa403setup.json', f0 = QA.settings().thd.freq, load = QA.settings().session.load;
      await QA.post('/api/v1/setup/export', { path });               // the API's way, no native dialog (as the runs' export)
      await QA.set('thd', 'freq', f0 === 3000 ? 2000 : 3000);
      await QA.set('session', 'load', load === 33 ? 47 : 33);
      const r = await QA.post('/api/v1/setup', { path });
      await until('the page’s setting back, the load as it was left', () => QA.settings().thd.freq === f0 && QA.settings().session.load === (load === 33 ? 47 : 33));
      await QA.set('session', 'load', load);
      return r.applied + ' settings, ' + r.changed + ' changed';
    });
    def('a setup saved under a name, a setting changed, the setup applied, then deleted', async () => {
      await nav('thd');
      const f0 = QA.settings().thd.freq;
      const box = await until('the name box', () => $('#pName'));
      box.value = 'Self-test setup';
      box.dispatchEvent(new Event('input', { bubbles: true }));
      await click('[data-act="preset-save"]');
      await until('the setup, in use', () => (QA.S.server.presets.thd || []).some((p) => p.name === 'Self-test setup') && $('.preset-row .chip-in') && $('[data-act="preset-apply"][data-name="Self-test setup"]').disabled);
      await QA.set('thd', 'freq', f0 === 3000 ? 2000 : 3000);
      await until('no longer in use', () => !$('.preset-row .chip-in') && !$('[data-act="preset-apply"][data-name="Self-test setup"]').disabled);
      await click('[data-act="preset-apply"][data-name="Self-test setup"]');
      await until('the frequency back', () => QA.settings().thd.freq === f0 && $('.preset-row .chip-in'));
      await click('[data-act="preset-delete"][data-name="Self-test setup"]');
      await until('the setup gone', () => !(QA.S.server.presets.thd || []).some((p) => p.name === 'Self-test setup') && !$('.preset-row'));
      return 'saved, applied, deleted at ' + f0 + ' Hz';
    });
    def('runs out to a file and back in as copies', async () => {
      await nav('session');
      const n0 = QA.S.server.session.runs;
      await click('[data-act="xfer-export"]');
      await until('the export sheet, the runs on show ticked', () => $('#sheet:not(.hidden) [data-act="xfer-go"]') && $$('#sheet [data-act="xfer-pick"]').some((c) => c.checked));
      await click('#sheet [data-act="xfer-all"][data-v="0"]');
      await until('none ticked: nothing to export', () => $('#sheet [data-act="xfer-go"]').disabled);
      const first = $$('#sheet [data-act="xfer-pick"]').slice(0, 2);
      for (const c of first) c.click();
      const ids = first.map((c) => c.dataset.id);
      await until('two ticked', () => /^2 of /.test($('#sheet .dialog-buttons .muted').textContent));
      QA.S.ui.xfer.path = QA.S.server.app.dataDir + '/selftest-runs.qa403runs.zip';      // no file dialog in the self-test
      await click('#sheet [data-act="xfer-go"]');
      await until('the archive saved', () => QA.S.ui.toast && /^Saved 2 runs/.test(QA.S.ui.toast.text), 30000);
      const src = await QA.openImport(QA.S.server.app.dataDir + '/selftest-runs.qa403runs.zip');
      if (!src || src.runs.length !== 2) throw new Error('the archive lists ' + (src ? src.runs.length : 'no') + ' runs');
      await until('the import sheet, both ticked', () => $('#sheet:not(.hidden) [data-act="xfer-go"]') && /Import 2/.test($('#sheet [data-act="xfer-go"]').textContent));
      await click('#sheet [data-act="xfer-pick"][data-id="' + ids.slice().sort()[0] + '"]');
      await until('one ticked', () => /Import 1/.test($('#sheet [data-act="xfer-go"]').textContent));
      await click('#sheet [data-act="xfer-go"]');
      await until('one run more, saying where it came from', () => QA.S.server.session.runs === n0 + 1 && (QA.S.server.runs[QA.S.server.runs.length - 1].importedFrom || {}).id === ids.slice().sort()[1]);
      const got = QA.S.server.runs[QA.S.server.runs.length - 1];
      await nav(got.meas);
      await click('[data-act="film-open"][data-id="' + got.id + '"]');
      await until('the copy on show, with its graph', () => QA.S.server.current[got.meas] === got.id && QA.S.results[got.meas] && QA.S.results[got.meas].runId === got.id && QA.graph.model());
      return ids.join(', ') + ' out; ' + got.importedFrom.id + ' back in as ' + got.id;
    });
    def('a run’s recording as a WAV file; a run with nothing to spare is marked suspect', async () => {
      await nav('thd');
      await click('#graph [data-set="thd.view"][data-v="Spectrum"]');
      await click('[data-act="run-wav"]');
      await until('the WAV saved', () => QA.S.ui.toast && /^Saved r\d+_thd\.wav: /.test(QA.S.ui.toast.text), 20000);
      const saved = QA.S.ui.toast.text;
      const was = { range: QA.settings().thd.range, level: QA.settings().thd.level };
      await QA.set('thd', 'level', 0);
      await QA.set('thd', 'range', 0);                              // 0 dBV on the 0 dBV range: within 1 dB of clipping
      const res = await runOnce('thd', 60000);
      const run = await until('the run, flagged', () => { const r = QA.S.server.runs.find((x) => x.id === res.runId); return r && (r.flags || []).length ? r : null; });
      // the run's flag: on its card in the strip, and under the run in the page's head (its first clause)
      await until('the mark on its card and in the title', () => $('.fcard .fv.suspect') && /^\d+ caveats?: /.test($('.fcard .fv.suspect').title) && /clipping/.test(($('#titlebar .run-flags') || {}).textContent || ''));     // (the card's mark a count and where to look: 0.39.0)
      await QA.set('thd', 'range', was.range);
      await QA.set('thd', 'level', was.level);
      return saved.slice(0, 40) + '… · ' + run.flags[0].code;
    });
    def('a run started from outside: the window goes to it, or stays when told to', async () => {
      await nav('analyzer');
      const sel = (v) => '[data-act="pref-follow"][data-v="' + v + '"]';
      await until('the choice, set to show it here', () => $(sel(true)) && $(sel(true)).getAttribute('aria-checked') === 'true' && /\/api\/v1/.test($('#panels').textContent));
      const outside = async (body) => {              // as a script would: straight to the API, no click
        const j0 = QA.S.server.job ? QA.S.server.job.id : null;
        await QA.post('/api/v1/run', body);
        return until('the run from outside to end', () => { const j = QA.S.server.job; return j && j.id !== j0 && j.state !== 'running' ? j : null; }, 60000);
      };
      let j = await outside({ measurement: 'noise' });
      if (j.state !== 'done') throw new Error('the run: ' + j.state + ' ' + (j.error || ''));
      await until('the window on its page, its result on show', () => QA.page() === 'noise' && QA.S.results.noise && QA.S.results.noise.runId === j.runIds[0] && /Noise/.test($('#titlebar h1').textContent));
      await nav('analyzer');
      await click(sel(false));
      await until('told to stay', () => QA.S.server.prefs.followRuns === false && $(sel(false)).getAttribute('aria-checked') === 'true');
      j = await outside({ measurement: 'noise' });
      if (QA.page() !== 'analyzer') throw new Error('the window left its page for ' + QA.page());
      j = await outside({ measurement: 'noise', show: true });
      await until('shown all the same when the call says so', () => QA.page() === 'noise');
      await nav('analyzer');
      await click(sel(true));
      await until('following again', () => QA.S.server.prefs.followRuns === true);
      return 'went to Noise & hum, stayed on Analyzer when told to, went when the call asked';
    });
    def('384 kHz capture: greyed out until this analyzer’s own check has passed, saying why, and refused if asked for', async () => {
      if (QA.c384State().available) return 'offered: the check passed on this analyzer (see the next step)';
      await nav('analyzer');
      const rate0 = QA.settings().analyzer.rate, words = QA.c384State().words;
      const grey = await until('384 kHz shown, greyed out', () => $('button.off[data-off="384000"]'));
      if (!grey.disabled || $('[data-set="analyzer.rate"][data-v="384000"]') || $('[data-set="analyzer.capture384"]')) throw new Error('384 kHz can be chosen');
      if (grey.textContent !== '384 kHz · capture only') throw new Error('the fourth choice is not named as decided: ' + grey.textContent);
      if (grey.title.indexOf(words) !== 0 || words.split(/\s+/).length > 12 || $('#panels').textContent.toLowerCase().indexOf(words.toLowerCase()) < 0) throw new Error('the greyed-out rate doesn’t say why: ' + grey.title);
      if (!$('[data-act="c384-go"]') || !$('[data-act="c384-run"][data-part="quiet"]') || !$('[data-act="c384-run"][data-part="dac"]')) throw new Error('no way to the 384 kHz check beside it');
      QA.S.ui.toast = null;
      await QA.set('analyzer', 'capture384', 'On');
      await until('the refusal', () => QA.S.ui.toast && /greyed out/.test(QA.S.ui.toast.text) && QA.S.ui.toast.text.toLowerCase().indexOf(words.toLowerCase()) >= 0);
      QA.S.ui.toast = null;
      await QA.set('analyzer', 'rate', 384000);
      await until('the refusal of the rate', () => QA.S.ui.toast && /384|greyed out/.test(QA.S.ui.toast.text));
      if (QA.settings().analyzer.rate !== rate0 || QA.settings().analyzer.capture384 !== 'Off' || QA.S.server.analyzer.rate !== rate0) throw new Error('the rate or the capture changed');
      return 'greyed out (' + words + ') · refused: ' + QA.S.ui.toast.text.slice(0, 50);
    });
    def('384 kHz capture: its check with nothing playing runs from the Analyzer page; once offered it listens to 192 kHz, refuses to play, and goes back', async () => {
      await nav('analyzer');
      if (!QA.c384State().available) {
        // the first part, as a person runs it: its prompt says what to connect; the analyzer plays nothing in it
        await click('[data-act="c384-run"][data-part="quiet"]');
        await until('its prompt: short the inputs', () => QA.S.server.job && QA.S.server.job.kind === 'check384' && QA.S.server.job.state === 'waiting' && $('.banner.wait [data-act="job-continue"]'), 20000);
        await click('.banner.wait [data-act="job-continue"]');
        await until('the part saved', () => QA.S.server.job && QA.S.server.job.state === 'done' && QA.S.c384 && QA.S.c384.parts[0].state !== 'none', 240000);
        if (QA.S.c384.parts[0].state !== 'passed') throw new Error('the simulated analyzer’s check with nothing playing did not pass');
        await until('still greyed out, saying which part is missing', () => /Part 2 of 2 \(with a DAC\)/.test(QA.c384State().words) && $('button.off[data-off="384000"]'));
        return 'Part 1 of 2 (nothing playing) passed; still greyed out until part 2 (with a DAC) passes (' + QA.c384State().words + ')';
      }
      if (!QA.S.server.capture384Available) return 'greyed out: not run';
      const rate0 = QA.settings().analyzer.rate;
      const cap0 = QA.settings().analyzer.capture384;
      if ($('[data-set="analyzer.capture384"]') || $('button.off[data-off="384000"]')) throw new Error('the switch is still there, or the choice is greyed out once offered');
      await click('[data-set="analyzer.rate"][data-v="384000"]');
      await until('connected at 384 kHz', () => QA.settings().analyzer.rate === 384000 && QA.S.server.analyzer.connected && QA.S.server.analyzer.rate === 384000, 20000);
      await nav('noise');
      const r = await runOnce('noise', 90000);
      await until('a spectrum to 192 kHz', () => QA.graph.model() && QA.graph.model().kind === 'spectrum' && QA.graph.model().x.hi > 150000);
      await nav('fr');                                             // a measurement that plays: refused, with the reason
      QA.S.ui.toast = null;
      await click('[data-act="run"]');
      const refused = () => QA.S.ui.toast && /capture only/.test(QA.S.ui.toast.text);
      await until('the sheet or the refusal', () => $('#sheet:not(.hidden) .dialog') || refused(), 15000);
      if ($('#sheet:not(.hidden) .dialog')) { await confirmSheet(); await until('the refusal', refused, 15000); }
      if (QA.S.server.job && QA.S.server.job.state === 'running') throw new Error('a measurement that plays started at 384 kHz');
      await nav('analyzer');
      await click('[data-set="analyzer.rate"][data-v="' + rate0 + '"]');
      await until('the rate it had, 384 kHz still offered', () => QA.settings().analyzer.rate === rate0 && QA.S.server.analyzer.connected && QA.S.server.analyzer.rate === rate0 && $('[data-set="analyzer.rate"][data-v="384000"]'), 20000);
      if (QA.settings().analyzer.capture384 !== cap0) await QA.set('analyzer', 'capture384', cap0);     // (put back as it was found)
      return 'noise at 384 kHz: ' + r.results.summary;
    });
    def('a raised ceiling: on the Project page, asked about in the hookup check, where the search for maximum output stops', async () => {
      const was = { ceiling: QA.settings().session.ceiling, top: QA.settings().maxout.top, start: QA.settings().maxout.startLevel };
      await nav('session');
      await type('input[data-set="session.ceiling"]', '6');
      await until('the ceiling raised, and said so', () => QA.settings().session.ceiling === 6 && /play no signal past 2\.822 V peak at the device \(the peak of a \+6 dBV sine\)\. Above 0 dBV the app goes only where it has measured the gain first/.test($('#panels').textContent));
      await nav('maxout');
      await type('input[data-set="maxout.startLevel"]', '-6');
      await type('input[data-set="maxout.top"]', '12');
      await until('At most says where the search will stop', () => /Above this project’s Generator level limit, \+6 dBV/.test($('#panels').textContent));
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await click('[data-act="run"]');
      await until('the hookup sheet, asking about the ceiling', () => $('#sheet:not(.hidden) .dialog') && /raised to \+6 dBV/.test($('#sheet').textContent) && /never above \+6\.0 dBV/.test($('#sheet').textContent));
      await confirmSheet();
      const j = await jobDone(120000, before);
      const r = await resultsFor('maxout', j.runIds[j.runIds.length - 1]);
      const top = Math.max(...r.results.steps.map((s) => s.dbv));
      if (top > 6 + 1e-6) throw new Error('the search played ' + top + ' dBV, above the +6 dBV ceiling');
      QA.S.ui.toast = null;                                       // a level typed at the generator stays at 1 V whatever the project allows
      try { await QA.set('thd', 'level', 3); } catch (e) { /* refused: the toast says why */ }
      await until('a typed level above 0 dBV refused', () => QA.settings().thd.level <= 0 && QA.S.ui.toast && /ceiling/.test(QA.S.ui.toast.text));
      await QA.set('session', 'ceiling', was.ceiling);
      await QA.set('maxout', 'top', was.top);
      await QA.set('maxout', 'startLevel', was.start);
      await until('the ceiling back at 0 dBV', () => QA.ceiling() === 0);
      return 'searched to ' + top.toFixed(1) + ' dBV under a +6 dBV ceiling';
    });
    def('the tone kept between runs: the output light stops it, and so does its setting', async () => {
      const was = QA.settings().analyzer.idle;
      await QA.set('analyzer', 'idle', 'Keep playing');
      await nav('thd');
      await runOnce('thd', 60000);
      const pill = await until('the output light on, as a button', () => $('button.pill.on[data-act="outputs-off"]'), 15000);
      pill.click();
      await until('the outputs off', () => !QA.S.server.analyzer.outputOn && !$('button.pill.on'), 15000);
      await runOnce('thd', 60000);
      await until('playing again after the next run', () => QA.S.server.analyzer.outputOn, 15000);
      await QA.set('analyzer', 'idle', 'Off');
      await until('off with the setting', () => !QA.S.server.analyzer.outputOn, 15000);
      if (was !== 'Off') await QA.set('analyzer', 'idle', was);
      return 'stopped by the light, and by the setting';
    });
    def('sequences: a built-in one run through, a copy changed and run with a question and a note, and deleted', async () => {
      const was = { dut: QA.settings().session.dut, device: QA.settings().session.device, load: QA.settings().session.load };
      await QA.set('session', 'dut', 'none');
      await click('[data-act="nav"][data-page="recipes"]');
      await until('the sequences listed, the four for a phono stage among them', () => $$('.recipe-card').length >= 12 && !$('.recipe-card.planned') && $('[data-act="recipe-run"][data-id="phono-valve"]') && $('[data-act="recipe-run"][data-id="phono-solid-mc"]'));
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await click('[data-act="recipe-run"][data-id="analyzer"]');
      await until('the sheet or the job', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== before), 10000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      const j = await jobDone(240000, before);
      if (j.kind !== 'recipe' || j.results.length !== 5 || !j.results.filter((r) => r.measurement !== 'wave').every((r) => r.verdict && r.verdict.pass)) throw new Error('Analyzer baseline: ' + JSON.stringify(j.results.map((r) => [r.name, r.verdict && r.verdict.pass])));
      // the window followed the recipe (the preference is on): since 0.52.0 to the Test sequences page, where it stays
      await until('the window on the Test sequences page', () => QA.page() === 'recipes');
      await until('its run on the page, four passes of five steps', () => $('.recipe-run') && $$('.recipe-run .table-row').length === 5 && $$('.recipe-run .rr-out .st-ok').length === 4);
      // it passed: its readings are the analyzer's baseline, and a noise run on the same loopback can't be told from it
      const base = await until('the baseline saved and on its card', () => QA.S.server.baseline && /Baseline saved/.test(($('.rc-baseline') || {}).textContent || '') && QA.S.server.baseline);
      if (Object.keys(base.floors).length !== 8) throw new Error('the baseline has the floor of ' + Object.keys(base.floors).length + ' ranges, not 8');
      await nav('noise');
      await QA.set('noise', 'floors', 'Off');
      await runOnce('noise', 60000);
      // (the margin is the noise card's own since 0.12.0's fix round: its standing says the analyzer's share)
      const ownT = await until('the noise card: its standing against the analyzer’s own', () => { const c = $('#tiles .pc[data-fig="noise"]'); return c && /analyzer/.test(c.textContent) ? c : null; });
      if (!QA.S.results.noise.own || !QA.S.results.noise.own.close) throw new Error('the loopback against its own baseline: ' + ownT.textContent);
      await click('[data-act="nav"][data-page="recipes"]');
      await until('the sequences again', () => $('.recipe-card'));
      // a copy, changed in the recipe creator: one step fewer, the first asks and has something typed
      await click('[data-act="creator-open"][data-from="quick"]');
      await until('the sequence editor on the copy', () => $('#creator:not(.hidden) .cr-sheet') && QA.S.ui.creator && QA.S.ui.creator.originalId === 'quick' && QA.S.ui.creator.draft.steps.length === 3);
      await type('#crName', 'Self-test sequence');
      await click('#creator [data-act="creator-step-open"][data-i="2"]');
      await click('#creator [data-act="creator-step-del"][data-i="2"]');
      await click('#creator [data-act="creator-step-open"][data-i="0"]');
      if (!$('#creator textarea[data-cs="ask"]')) await click('#creator [data-act="creator-before"]');
      await type('#creator textarea[data-cs="ask"][data-i="0"]', 'Is the self-test ready?');     // the instruction wraps: a textarea
      await type('#creator input[data-cs="note"][data-i="0"]', 'Bias, mA');
      if (!$('#creator input[data-cs="limit"]')) await click('#creator [data-act="creator-limit-add"]');
      await type('#creator input[data-cs="limit"][data-i="0"]', '-60');
      await click('#creator [data-act="creator-step-open"][data-i="1"]');
      const span = '#creator [data-creator-step="1"] select[data-set="fr.len"]';
      await choose(span, [...$(span).options].map((x) => x.value).find((v) => v !== $(span).value));      // one setting away from the app's default
      await until('Save the sequence ready', () => QA.creator.checked() && QA.S.ui.creator.draft.steps.length === 2 && $('#creator [data-act="creator-save"]:not([data-as]):not([disabled])'));
      await click('#creator [data-act="creator-save"]:not([data-as])');
      const mine = await until('the copy saved as yours', () => !QA.S.ui.creator && (QA.S.server.recipes || []).find((r) => r.kind === 'user' && r.name === 'Self-test sequence'));
      if (mine.steps.length !== 2 || mine.steps[0].limit !== -60 || !mine.steps[1].settings.fr) throw new Error('the saved copy: ' + JSON.stringify(mine.steps));
      const b2 = QA.S.server.job.id;
      await click('[data-act="recipe-run"][data-id="' + mine.id + '"]');
      await until('the sheet or the job', () => $('#sheet:not(.hidden) .dialog') || (QA.S.server.job && QA.S.server.job.id !== b2), 10000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      const box = await until('it waits, asking, with a box for the note', () => QA.S.server.job.state === 'waiting' && /Is the self-test ready\?/.test($('#banners').textContent) && $('#jobAnswer'), 30000);
      box.value = '42';
      box.dispatchEvent(new Event('input', { bubbles: true }));
      await click('[data-act="job-continue"]');
      await until('it goes on after Continue', () => QA.S.server.job.state !== 'waiting', 15000);
      const j2 = await jobDone(120000, b2);
      if (j2.results.length !== 2 || j2.results[0].answers['Bias, mA'] !== '42') throw new Error('the changed sequence: ' + JSON.stringify(j2.results.map((r) => [r.name, r.answers])));
      await until('the hookup withdrawn after it asked', () => !QA.S.server.hookup.confirmed);
      await click('[data-act="nav"][data-page="recipes"]');
      await until('the sequences again, the copy among them', () => $('[data-act="recipe-delete"][data-id="' + mine.id + '"]'));
      await click('[data-act="recipe-delete"][data-id="' + mine.id + '"]');
      await click('[data-act="recipe-delete"][data-id="' + mine.id + '"]');
      await until('the copy gone', () => !(QA.S.server.recipes || []).some((r) => r.id === mine.id));
      await QA.set('session', 'dut', was.dut);
      if (was.dut === 'device') { await QA.set('session', 'device', was.device); await QA.set('session', 'load', was.load); }
      return 'Analyzer baseline: 4 of 4 pass · a copy changed in the sequence editor asked, noted “42” and ran';
    });
    def('the Test sequences table: a step’s tick, the step that uses its result turned off with it and Undo, each status a word', async () => {
      await nav('recipes');
      await click('[data-act="recipe-steps"][data-id="phono-solid"]');
      await until('its six steps in the table, each ticked', () => $('.recipe-run') && $$('.recipe-run .table-row').length === 6 && $$('.recipe-run [data-act="step-tick"]:checked').length === 6);
      await click('.recipe-run [data-act="step-tick"][data-i="0"]');
      await until('the noise step, which uses its gain, turned off with it, said with Undo', () => $('.rr-notice') && /Step 2 uses the gain that step 1 measures, so it is turned off too\./.test($('.rr-notice').textContent) && $$('.recipe-run [data-act="step-tick"]:checked').length === 4);
      if (JSON.stringify((QA.S.server.recipeOff || {})['phono-solid']) !== '[0,1]') throw new Error('saved in the project: ' + JSON.stringify(QA.S.server.recipeOff));
      if ($$('.recipe-run .rr-out').filter((x) => /Turned off/.test(x.textContent)).length !== 2) throw new Error('two steps should read Turned off');
      await click('.rr-notice [data-act="step-undo"]');
      await until('every step ticked again, the notice gone', () => !$('.rr-notice') && $$('.recipe-run [data-act="step-tick"]:checked').length === 6 && !((QA.S.server.recipeOff || {})['phono-solid'] || []).length);
      const words = $$('.recipe-run .rr-out .status-tag').map((x) => x.textContent);
      const known = Object.keys(QA.STEP_STATUS).map((k) => QA.STEP_STATUS[k].word);
      if (words.length !== 6 || words.some((w) => !known.some((k) => w.indexOf(k) === 0))) throw new Error('each status a word: ' + words.join(', '));
      return 'step 1 off took step 2 with it; Undo put both back; ' + words.join(', ');
    });
    def('the bench’s parts: a load with its rating saved, chosen, and a level beyond it refused', async () => {
      const was = { dut: QA.settings().session.dut, device: QA.settings().session.device, load: QA.settings().session.load, watts: QA.settings().session.loadWatts };
      await QA.set('session', 'dut', 'device');
      await QA.set('session', 'device', 'Demo amplifier');
      await QA.set('session', 'load', 8);
      await QA.set('session', 'loadWatts', 2);
      await nav('session');
      await until('the rating and what it means', () => /A level set at the output above 4\.00 V RMS is refused/.test($('#panels').textContent) && $('[data-act="part-keep"][data-kind="loads"]:not([disabled])'));
      await click('[data-act="part-keep"][data-kind="loads"]');
      const kept = await until('saved in the parts', () => { const l = (QA.S.server.parts || {}).loads || []; return l.find((p) => p.ohms === 8 && p.watts === 2); });
      await QA.set('session', 'load', 4);
      await QA.set('session', 'loadWatts', 0);
      await until('the page has the other load', () => QA.settings().session.load === 4 && QA.settings().session.loadWatts === 0);
      await until('the list offers it', () => { const e = $('select[data-part="loads"]'); return e && e.options.length >= 2 && e.value === '' ? e : null; });
      await frame();
      await choose('select[data-part="loads"]', QA.S.server.parts.loads.findIndex((p) => p.ohms === 8 && p.watts === 2));
      await until('choosing it sets the load and its rating', () => QA.settings().session.load === 8 && QA.settings().session.loadWatts === 2);
      // 4 W asked of a load rated for 2: refused before anything plays, the reason on the page
      await QA.set('thd', 'drive', 'Output watts');
      await QA.set('thd', 'outW', 4);
      let refused = null;
      try { const h = await QA.get('/api/v1/hookup'); await QA.post('/api/v1/hookup/confirm', { checks: h.checks.map(() => true), key: h.key, by: 'the self-test' }); await QA.post('/api/v1/run', { measurement: 'thd' }); } catch (e) { refused = e; }
      if (!refused || !/rated for/.test(refused.message || '')) throw new Error('4 W into a load rated for 2 W wasn’t refused: ' + (refused && refused.message));
      await QA.set('thd', 'drive', 'Generator');
      await until('Remove offered for the chosen one', () => $('[data-act="part-remove"][data-kind="loads"]:not([disabled])'));
      await click('[data-act="part-remove"][data-kind="loads"]');
      await until('off the list', () => !((QA.S.server.parts || {}).loads || []).some((p) => p.ohms === 8 && p.watts === 2));
      await QA.post('/api/v1/hookup/revoke', {});
      await QA.set('session', 'loadWatts', was.watts || 0);
      await QA.set('session', 'load', was.load || 0);
      await QA.set('session', 'device', was.device || '');
      await QA.set('session', 'dut', was.dut);
      return 'an 8 Ω, 2 W load saved and chosen; 4 W into it refused: ' + String(refused.message).slice(0, 80);
    });
    def('readings by hand: three typed and read, the balance, the table, and Finish ends it', async () => {
      await nav('trend');
      await click('[data-set="trend.by"][data-v="By hand"]');
      await type('input[data-set="trend.what"]', 'Volume, o’clock');
      await choose('select[data-set="trend.fft"]', 8192);
      await until('by hand, on volume', () => QA.settings().trend.by === 'By hand' && /Volume/.test(QA.settings().trend.what) && QA.settings().trend.fft === 8192);
      const before = QA.S.server.job ? QA.S.server.job.id : null;
      await click('[data-act="run"]');
      await until('the sheet or the first stop', () => $('#sheet:not(.hidden) .dialog') || $('#jobAnswer'), 20000);
      if ($('#sheet:not(.hidden) .dialog')) await confirmSheet();
      for (const a of ['9', '12', '3', '']) {
        const n = ['9', '12', '3', ''].indexOf(a) + 1;
        const box = await until('it waits for reading ' + n, () => QA.S.server.job && QA.S.server.job.state === 'waiting' && QA.S.server.job.prompt.reading === n && $('#jobAnswer'), 30000);
        if (QA.S.server.analyzer.outputOn) throw new Error('an output played while it waited for reading ' + n);
        // nothing typed yet: Take the reading is greyed (a plain Continue is never an answer)
        box.value = '';
        box.dispatchEvent(new Event('input', { bubbles: true }));
        await until('Take the reading greyed with nothing typed', () => $('.banner.wait [data-act="job-continue"]:disabled'));
        if (a === '') {                                  // the fourth: Finish, its own button, offered from the third on
          await click('.banner.wait [data-act="job-choose"][data-id="finish"]');
          await until('it goes on', () => QA.S.server.job.state !== 'waiting' || QA.S.server.job.prompt.reading !== n, 15000);
          continue;
        }
        if (n >= 3 !== !!$('.banner.wait [data-act="job-choose"][data-id="finish"]')) throw new Error('Finish offered at reading ' + n + ': ' + !!$('.banner.wait [data-act="job-choose"]'));
        box.value = a;
        box.dispatchEvent(new Event('input', { bubbles: true }));
        await until('Take the reading, once typed', () => $('.banner.wait [data-act="job-continue"]:not(:disabled)'));
        await click('[data-act="job-continue"]');
        await until('it goes on', () => QA.S.server.job.state !== 'waiting' || QA.S.server.job.prompt.reading !== n, 15000);
      }
      const j = await jobDone(60000, before);
      const r = await resultsFor('trend', j.runIds[j.runIds.length - 1]);
      if (!r.results.hand || r.results.points !== 3 || r.results.hand.labels.join() !== '9,12,3' || !r.results.hand.numeric) throw new Error('by hand: ' + JSON.stringify(r.results.hand).slice(0, 300));
      await until('its table: three rows', () => $$('#steps .hand-table .table-row').length === 3);
      await click('[data-set="trend.show"][data-v="Balance"]');
      const M = await until('the balance against volume', () => { const x = QA.graph.model(); return x && /Balance/.test(x.title) && /volume/.test(x.title) && x; });
      if (M.x.lo > 3 || M.x.hi < 12) throw new Error('the axis: ' + M.x.lo + ' to ' + M.x.hi);
      await click('[data-set="trend.show"][data-v="Level"]');
      await click('[data-set="trend.by"][data-v="Time"]');
      await until('by the clock again, the hookup withdrawn', () => QA.settings().trend.by === 'Time' && !QA.S.server.hookup.confirmed);
      return r.results.summary;
    });
    def('a limit curve made by hand: from the run on show, a point changed until it fails, saved, removed', async () => {
      await nav('fr');
      if (!QA.settings().limits.on) await QA.set('limits', 'on', true);
      if (QA.settings().fr.view !== 'Gain') await click('[data-set="fr.view"][data-v="Gain"]');
      await until('the response on show, and the way to a curve', () => QA.S.results.fr && QA.S.results.fr.results && $('#moreLimits [data-act="curve-edit"]'));
      await click('#moreLimits [data-act="curve-edit"]');
      await until('the table of points', () => $('.curve-editor') && $$('.curve-editor .table-row').length === 3 && !$('[data-act="curve-save"]').disabled);
      await type('.curve-editor input[data-curve="tol"]', '0.3');
      await click('[data-act="curve-from-run"]');
      const n = await until('filled from the run, ±0.3 dB', () => { const ed = QA.S.ui.curveEdit; return ed && ed.points.length >= 8 && Math.abs((ed.points[3][2] - ed.points[3][1]) - 0.6) < 0.011 ? ed.points.length : null; });
      const dashed0 = QA.graph.model().series.filter((s) => s.dash && s.dash[0] === 2 && s.color === '--danger').length;
      if (dashed0 < 2) throw new Error('the curve isn’t drawn while it is edited: ' + dashed0 + ' dashed lines');
      // drawn on the graph: a click on the plot adds a point, with a handle on each of its corners; a corner dragged takes its level along
      const M9 = QA.graph.model(), span9 = M9.y.hi - M9.y.lo, mid9 = (M9.y.hi + M9.y.lo) / 2, tol9 = QA.S.ui.curveEdit.tol;
      QA.S.ui.curveEdit.tol = +(span9 / 8).toFixed(3);                      // (a width that is on the graph whatever its scale)
      if (!QA.curveClick('fr', 3000, mid9)) throw new Error('a click on the graph added nothing');
      QA.S.ui.curveEdit.tol = tol9;
      const added = QA.S.ui.curveEdit.points.find((p) => p[0] === 3000);
      if (!added || Math.abs(added[2] - added[1] - span9 / 4) > 0.03 || QA.S.ui.curveEdit.points.length !== n + 1) throw new Error('the point clicked in at 3 kHz: ' + JSON.stringify(added));
      const i3 = QA.S.ui.curveEdit.points.findIndex((p) => p[0] === 3000), hi9 = added[2], lo9 = added[1];
      const hb = await until('its row in the table and its handles on the graph', () => (document.querySelectorAll('.curve-editor .table-row').length === n + 1 ? document.querySelector('#plotOverlay .handle.curve[data-i="' + i3 + '"][data-side="2"]') : null));
      const M10 = QA.graph.model(), r9 = hb.getBoundingClientRect(), cx = r9.left + r9.width / 2, cy = r9.top + r9.height / 2;
      hb.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, clientX: cx, clientY: cy, button: 0 }));
      if (!QA.S.ui.curveDrag) throw new Error('a press on a corner starts no drag');
      const pb = document.getElementById('plot').getBoundingClientRect(), ph9 = pb.height - QA.graph.PAD.t - QA.graph.PAD.b, up = Math.max(4, Math.round(ph9 / 10));
      window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: cx, clientY: cy - up }));
      window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, clientX: cx, clientY: cy - up }));
      const dragged = QA.S.ui.curveEdit.points[i3], want9 = hi9 + up * (M10.y.hi - M10.y.lo) / ph9;
      if (QA.S.ui.curveDrag || dragged[0] !== 3000 || Math.abs(dragged[2] - want9) > 0.04 + (M10.y.hi - M10.y.lo) / ph9 || dragged[1] !== lo9) throw new Error('dragged up ' + up + ' px to ' + want9.toFixed(2) + ' dB, the corner reads ' + JSON.stringify(dragged));
      QA.S.ui.curveEdit.points.splice(i3, 1);
      QA.graph.invalidate(); QA.render();
      await until('the point taken out again', () => document.querySelectorAll('.curve-editor .table-row').length === n);
      await click('[data-act="curve-save"]');
      // (0.44.0: the run keeps the verdict saved with it; a curve set since grades it on request, Regrade against current limits)
      await until('saved, and the run still as it was graded', () => !QA.S.ui.curveEdit && ((QA.settings().moreLimits || {}).curves || {}).fr && QA.S.results.fr && !(QA.S.results.fr.verdict || {}).curve && $('[data-act="present-regrade"][data-v="on"]'), 15000);
      await click('[data-act="present-regrade"][data-v="on"]');
      await until('regraded, and the response inside it', () => QA.S.results.fr.gradedNow && QA.S.results.fr.verdict && QA.S.results.fr.verdict.curve && QA.S.results.fr.verdict.curve.pass && $('.regraded'), 15000);
      // a point asking for 3 dB of lift at 1 kHz's neighbour: the same run is now outside
      await click('#moreLimits [data-act="curve-edit"]');
      await until('the table again, with the saved points', () => $('.curve-editor') && QA.S.ui.curveEdit.points.length === n);
      const i5 = QA.S.ui.curveEdit.points.findIndex((p) => p[0] === 5000);
      await type('.curve-editor input[data-curve="1"][data-i="' + i5 + '"]', '2.5');
      await type('.curve-editor input[data-curve="2"][data-i="' + i5 + '"]', '3.5');
      await click('[data-act="curve-save"]');
      await until('outside the curve at 5 kHz: fail', () => { const v = QA.S.results.fr.verdict; return !QA.S.ui.curveEdit && v && v.curve && !v.curve.pass && !v.pass && /curve broken/.test($('#graphHead').textContent); }, 15000);
      await click('#moreLimits [data-act="curve-remove"]');
      await until('the curve gone', () => !QA.settings().moreLimits && QA.S.results.fr.verdict && !QA.S.results.fr.verdict.curve, 15000);
      return n + ' points from the run at ±0.3 dB passed it; a point clicked in on the graph and its corner dragged; 3 dB asked at 5 kHz failed it';
    });
    def('undo and redo of settings; Reset card as one step', async () => {
      await nav('thd');
      const f0 = QA.settings().thd.freq, fft0 = QA.settings().thd.fft;
      await type('input[data-set="thd.freq"]', '333');
      await until('333 Hz, and Undo offered for it', () => QA.settings().thd.freq === 333 && QA.S.server.history.undo && /Generator frequency/.test($('.bar [data-act="settings-undo"]').title) && !$('.bar [data-act="settings-undo"]').disabled);
      await click('[data-set="thd.view"][data-v="Waveform"]');
      await until('the waveform (a view: not a step)', () => QA.settings().thd.view === 'Waveform' && /Generator frequency/.test($('.bar [data-act="settings-undo"]').title));
      await click('.bar [data-act="settings-undo"]');
      await until('undone: the frequency back, the view where it was', () => QA.settings().thd.freq === f0 && QA.settings().thd.view === 'Waveform' && !$('.bar [data-act="settings-redo"]').disabled);
      await click('.bar [data-act="settings-redo"]');
      await until('done again', () => QA.settings().thd.freq === 333);
      await click('[data-set="thd.view"][data-v="Spectrum"]');
      // Reset card: the card's own changed settings back in one step
      await choose('select[data-set="thd.fft"]', fft0 === 16384 ? 8192 : 16384);
      await choose('select[data-set="thd.win"]', 'Flat top');
      const btn = await until('Reset card offered by the card that holds them', () => { const b = $$('.panel-defaults:not([disabled])').find((x) => /thd\.fft/.test(x.dataset.keys) && /thd\.win/.test(x.dataset.keys)); return QA.settings().thd.win === 'Flat top' ? b : null; });
      btn.click();
      await until('the panel at its defaults', () => QA.settings().thd.win === 'Hann' && QA.settings().thd.fft === QA.S.schema.groups.thd.fft.default);
      await click('.bar [data-act="settings-undo"]');
      await until('one Undo brings both back', () => QA.settings().thd.win === 'Flat top' && QA.settings().thd.fft !== QA.S.schema.groups.thd.fft.default);
      await QA.set('thd', 'win', 'Hann');
      await QA.set('thd', 'fft', fft0);
      await QA.set('thd', 'freq', f0);
      return 'a frequency undone and made again with the view left alone; Reset card undone in one step';
    });
    def('what the menu bar is told: the commands that would do nothing, and those in force', async () => {
      await nav('thd');
      const u = QA.usable();
      const bad = ['run', 'check', 'guide', 'find', 'page-thd', 'page-session', 'page-recipes'].filter((c) => u.off.indexOf(c) >= 0);
      if (bad.length) throw new Error('reported as doing nothing: ' + bad.join(', '));
      if ((u.off.indexOf('undo') < 0) !== !!QA.S.server.history.undo || (u.off.indexOf('redo') < 0) !== !!QA.S.server.history.redo) throw new Error('Undo and Redo don’t follow the history: ' + u.off.join(' '));
      if (u.on.indexOf('layout-' + QA.S.ui.arr) < 0 || u.on.indexOf('theme-' + QA.theme()) < 0 || u.on.filter((c) => /^layout-|^theme-/.test(c)).length !== 2) throw new Error('in force: ' + u.on.join(' '));
      // every command it calls useless does nothing when sent
      const did = u.off.filter((c) => QA.command(c));
      if (did.length) throw new Error('greyed out, yet it did something: ' + did.join(', '));
      // the runs of the page: Older and Newer follow where the run on show stands among them
      const mine = QA.runs().filter((r) => r.meas === 'thd').map((r) => r.id), i = mine.indexOf(QA.S.server.current.thd);
      if ((u.off.indexOf('run-older') < 0) !== (i > 0) || (u.off.indexOf('run-newer') < 0) !== (i >= 0 && i < mine.length - 1)) throw new Error('Older and Newer: run ' + (i + 1) + ' of ' + mine.length + ', ' + u.off.join(' '));
      // a tick follows its command
      const mono0 = QA.S.ui.mono;
      QA.command('mono-toggle');
      if ((QA.usable().on.indexOf('mono-toggle') >= 0) !== !mono0) throw new Error('Traces Without Colour isn’t ticked when on');
      QA.command('mono-toggle');
      return u.off.length + ' greyed out (' + u.off.filter((c) => !/^page-/.test(c)).join(', ') + '), ' + u.on.join(' and ') + ' ticked';
    });
    def('typing: 2k, 100 mV and 0 dBu understood; a value refused stays, marked, with its reason', async () => {
      const P = QA.parseTyped, near = (a, b) => Math.abs(a - b) < 1e-9;
      const cases = [['1k', 'Hz', 1000], ['1.5 kHz', 'Hz', 1500], ['20', 'Hz', 20], ['100 mV', 'V', 0.1], ['2.83 V', 'V', 2.83], ['0 dBV', 'V', 1], ['1 V', 'dBV', 0], ['100 mV', 'dBV', -20], ['−10', 'dBV', -10],
        ['500 mW', 'W', 0.5], ['4k7', 'Ω', 4700], ['10k', 'Ω', 10000], ['8 ohm', 'Ω', 8], ['500 ms', 's', 0.5], ['2 min', 's', 120], ['-3 dB', 'dB', -3]];
      cases.forEach((c) => { if (!near(P(c[0], c[1]), c[2])) throw new Error('“' + c[0] + '” in ' + c[1] + ' read ' + P(c[0], c[1]) + ', not ' + c[2]); });
      if (Math.abs(P('0 dBu', 'dBV') + 2.218) > 0.001 || isFinite(P('lots', 'Hz')) || isFinite(P('3 V', 'Hz')) || isFinite(P('1 kHz', 'W'))) throw new Error('0 dBu, or something that should not be understood');
      await nav('thd');
      const f0 = QA.settings().thd.freq;
      await type('input[data-set="thd.freq"]', '2k');
      await until('2k is 2000 Hz', () => QA.settings().thd.freq === 2000);
      await type('input[data-set="thd.freq"]', '90k');                          // above what the sample rate plays
      const row = await until('refused, and it stays', () => { const i = $('input[data-set="thd.freq"]'); return i && i.value === '90000' && i.closest('.field').classList.contains('bad') && /Not changed/.test(i.closest('.row').textContent) ? i.closest('.row') : null; });
      if (QA.settings().thd.freq !== 2000) throw new Error('the setting changed to ' + QA.settings().thd.freq);
      const why = row.querySelector('.hint.bad').textContent;
      await type('input[data-set="thd.freq"]', 'fast');
      await until('nonsense refused in the window', () => /isn’t a value in Hz/.test($('input[data-set="thd.freq"]').closest('.row').textContent) && QA.settings().thd.freq === 2000);
      await type('input[data-set="thd.freq"]', String(f0));
      await until('a good value clears it', () => QA.settings().thd.freq === f0 && !$('input[data-set="thd.freq"]').closest('.field').classList.contains('bad'));
      return cases.length + ' ways of writing a value read; 90k refused: ' + why;
    });
    def('the Guide: searched, browsed, the tutorial and the glossary', async () => {
      if (!QA.S.ui.guide) await click('.bar [data-act="guide"]');
      const box = await until('the Guide with its search', () => $('#guide:not(.hidden) #guideFind'));
      box.value = 'damping factor';
      box.dispatchEvent(new Event('input', { bubbles: true }));
      await until('topics found', () => $$('.guide-hits [data-topic]').length >= 2 && /topics? with/.test($('#guide').textContent));
      const found = $$('.guide-hits [data-topic]').length;
      $('#guideFind').value = '';
      $('#guideFind').dispatchEvent(new Event('input', { bubbles: true }));
      await click('[data-act="guide-all"]');
      await until('every topic listed', () => $$('.guide-hits [data-topic]').length > 150);
      await click('[data-act="guide-all"]');
      await click('#guide [data-topic="tutorial"]');
      await until('the tutorial, in steps', () => QA.S.ui.topic === 'tutorial' && $$('#guide .topic .steps-list li').length >= 8);
      await click('#guide [data-topic="glossary"]');
      await until('the glossary, as a table', () => QA.S.ui.topic === 'glossary' && $$('#guide .topic .hb-row').length > 25);
      await click('[data-act="topic-close"]');
      await click('.bar [data-act="guide"]');
      return found + ' topics for “damping factor”; ' + Object.keys(QA.S.help.topics).length + ' in all';
    });
    def('the list: Find narrows it by name and by setting; a sequence opens from it', async () => {
      await nav('thd');
      const all = $$('.nav .nav-meas').length;
      const box = $('#navFind');
      box.value = 'dwell';
      box.dispatchEvent(new Event('input', { bubbles: true }));
      await until('only the pages with a dwell setting', () => { const n = $$('.nav .nav-meas').length; return n > 0 && n < all && /has Dwell/.test($('.nav').textContent); });
      const few = $$('.nav .nav-meas').length;
      $('#navFind').value = 'zzzz';
      $('#navFind').dispatchEvent(new Event('input', { bubbles: true }));
      await until('nothing, and it says so', () => $$('.nav .nav-meas').length === 0 && /Nothing has/.test($('.nav').textContent));
      $('#navFind').value = '';
      $('#navFind').dispatchEvent(new Event('input', { bubbles: true }));
      await until('the whole list again', () => $$('.nav .nav-meas').length === all);
      const sub = await until('sequences under Test sequences', () => $('.nav-sub[data-act="recipe-open"]'));
      const rid = sub.dataset.id;
      sub.click();
      await until('its card on the Test sequences page, marked', () => QA.page() === 'recipes' && $('.recipe-card.focus') && $('.recipe-card.focus [data-act="recipe-run"][data-id="' + rid + '"]'));
      await nav('thd');
      return all + ' measurements; “dwell” finds ' + few + '; ' + rid + ' opened from the list';
    });
    def('Check: the hookup drawn and confirmed without running anything', async () => {
      await nav('thd');
      if (QA.S.server.hookup.confirmed) await QA.post('/api/v1/hookup/revoke', {});
      await until('the hookup withdrawn, Check offered', () => !QA.S.server.hookup.confirmed && $('.bar [data-act="check"]') && /^Check hookup$/.test($('.bar [data-act="check"]').textContent.trim()));
      const runs0 = QA.S.server.session.runs, job0 = QA.S.server.job ? QA.S.server.job.id : null;
      await click('.bar [data-act="check"]');
      // the drawing as the window shows it, the app's own description of the hookup: across the sheet where it is 700 px
      // wide or more, down it where it is narrower
      const shown = () => QA.selftestDrawn($('#sheet:not(.hidden)'));
      // on a window as wide as this one the sheet is 840 px and draws it across; held to 420 px, down the page
      if (window.innerWidth < 900) throw new Error('the self-test’s window is ' + window.innerWidth + ' px: too narrow to see the sheet across');
      await until('the sheet with its drawing, across', () => shown() && shown().classList.contains('hk-across') && /never above/.test($('#sheet').textContent));
      const svgText = shown().textContent;
      const wires = shown().querySelectorAll('path').length;
      const sheetSaid = [];
      const theme0 = QA.S.ui.theme;
      for (const th of ['dark', 'light']) {
        QA.S.ui.theme = th; QA.render(); await frame(); await frame();
        sheetSaid.push(th + ' ' + QA.selftestJudge(shown(), 'the sheet’s drawing (' + th + ')', $('#sheet .hk-fit').clientWidth));
      }
      QA.S.ui.theme = theme0; QA.render();
      const dlg = $('#sheet .dialog');
      dlg.style.maxWidth = '420px';
      await frame(); await frame();
      if (!shown() || !shown().classList.contains('hk-down')) throw new Error('the sheet at 420 px doesn’t draw it down the page');
      sheetSaid.push('narrow ' + QA.selftestJudge(shown(), 'the sheet’s drawing at 420 px', $('#sheet .hk-fit').clientWidth));
      dlg.style.maxWidth = '';
      await frame();
      if (!/QA403 outputs/.test(svgText) || !/QA403 inputs/.test(svgText) || !/OUT L\+/.test(svgText) || !/IN R−/.test(svgText)) throw new Error('the drawing: ' + svgText);
      await confirmSheet();
      await until('confirmed, nothing run', () => QA.S.server.hookup.confirmed && /Hookup confirmed/.test($('.bar [data-act="check"]').textContent) && !$('#sheet:not(.hidden) .dialog'));
      if (QA.S.server.session.runs !== runs0 || (QA.S.server.job ? QA.S.server.job.id : null) !== job0) throw new Error('Check ran something');
      if (/50 Ω/.test(svgText) || /terminator is on IN L-/.test($('#sheet').textContent)) throw new Error('balanced inputs were drawn or listed with terminators');
      // unbalanced: the unused half of each input pair wears a 50 Ω terminator, drawn on it, with a box of its own to tick
      const mode0 = QA.settings().path.mode;
      await QA.api('PATCH', '/api/v1/settings', { path: { mode: 'Unbalanced' } });
      await until('unbalanced: the hookup to be checked again', () => QA.settings().path.mode === 'Unbalanced' && !QA.S.server.hookup.confirmed && /^Check hookup$/.test($('.bar [data-act="check"]').textContent.trim()));
      await click('.bar [data-act="check"]');
      await until('the terminators drawn on IN L− and IN R−, and asked about', () => { const s = shown(); return s && (s.textContent.match(/50 Ω/g) || []).length === 2
        && $$('#sheet [data-act="hookup-check"]').some((c) => /50 ohm terminator is on IN L- and another on IN R-/.test(c.closest('label, .check-row, div').textContent)); });
      await confirmSheet();
      await until('confirmed', () => QA.S.server.hookup.confirmed && !$('#sheet:not(.hidden) .dialog'));
      await QA.api('PATCH', '/api/v1/settings', { path: { mode: mode0 } });
      await until('the wiring as it was, to be checked once more', () => QA.settings().path.mode === mode0 && !QA.S.server.hookup.confirmed && /^Check hookup$/.test($('.bar [data-act="check"]').textContent.trim()));
      await click('.bar [data-act="check"]');
      await confirmSheet();
      await until('confirmed as before', () => QA.S.server.hookup.confirmed && !$('#sheet:not(.hidden) .dialog'));
      return 'drawn with ' + wires + ' wires (' + sheetSaid.join(', ') + '); confirmed without a run; unbalanced, two terminators drawn and ticked';
    });
    // The drawing at the widths it is shown at: a box of 300 (under 330), 380, 640 and 900 px, and the guide's own (304
    // px of content); the hookup sheet's is judged by Check, the step before. In each, the arrangement the width calls
    // for (down under 700 px, across from 700), every word drawn at 11 px or more, inside the drawing and its own box and
    // on no other word, the drawing no wider than its box; for the analogue hookup and a DAC's.
    def('the hookup drawn at 300, 380, 640 and 900 px and in the guide: every word 11 px or more, nothing cut', async () => {
      const said = [], judge = QA.selftestJudge;
      const box = document.createElement('div');
      document.getElementById('app').appendChild(box);
      const look = async (what) => {
        for (const w of [300, 380, 640, 900]) {
          box.style.cssText = 'position: fixed; left: 0; top: 0; z-index: 99; width: ' + w + 'px; background: var(--bg)';
          box.innerHTML = QA.hookupDraw(QA.S.server.hookup.drawing);
          await frame(); await frame();
          const svg = QA.selftestDrawn(box);
          if (!svg || svg.classList.contains(w >= 700 ? 'hk-down' : 'hk-across')) throw new Error(what + ' at ' + w + ' px: ' + (svg ? svg.getAttribute('class') : 'no drawing'));
          said.push(what + ' ' + w + ': ' + judge(svg, what + ' at ' + w + ' px', w));
        }
        box.innerHTML = '';
        // the guide's own column
        const was = QA.S.ui.guide;
        QA.S.ui.guide = true; QA.render();
        const g = await until('the guide with its drawing', () => QA.selftestDrawn($('#guide')));
        said.push(what + ' guide: ' + judge(g, what + ' in the guide', $('#guide').clientWidth));
        QA.S.ui.guide = was; QA.render();
      };
      try {
        await nav('thd');
        await look('analogue');
        await settings({ dac: { source: 'Audio device' } });
        await until('the DAC as the source, its hookup drawn', () => QA.S.server.hookup.dac && QA.S.server.hookup.drawing && QA.S.server.hookup.drawing.blocks[0].id === 'src');
        await look('DAC');
      } finally {
        box.parentNode.removeChild(box);
        await settings({ dac: { source: 'Analyzer outputs' } });
        await until('the analyzer’s outputs the source again', () => !QA.S.server.hookup.dac);
        await confirmHookup();
      }
      return said.join('; ');
    });
    def('the four arrangements: settings on the right, on the left, above, and the graph first', async () => {
      await nav('thd');
      const box = (id) => document.getElementById(id).getBoundingClientRect();
      // (beside the results while the page's column is 940 px or wider, app.css; narrower, under them on the right's
      // arrangement and the left's alike)
      const main = document.getElementById('main'), cs = getComputedStyle(main);
      const wide = main.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) >= 940;
      const said = [];
      for (const v of ['B', 'C', 'D', 'A']) {
        await choose('#layoutPick', v);
        await until('arrangement ' + v, () => QA.S.ui.arr === v && document.getElementById('app').classList.contains('arr-' + v));
        await frame(); await frame();
        const p = box('panels'), g = box('graph'), t = box('tiles');
        // (the graph ahead of the readings with the graph first, on the screen and in the markup; after them otherwise)
        const gEl = document.getElementById('graph'), tEl = document.getElementById('tiles');
        const ahead = !!(gEl.compareDocumentPosition(tEl) & Node.DOCUMENT_POSITION_FOLLOWING);
        if (ahead !== (v === 'D') || (v === 'D' ? g.bottom > t.top + 2 : t.bottom > g.top + 2)) throw new Error(v + ': the graph should stand ' + (v === 'D' ? 'ahead of' : 'after') + ' the readings (' + Math.round(g.top) + ' against ' + Math.round(t.top) + ')');
        if (v !== 'C' && !wide) { if (p.top < Math.max(g.bottom, t.bottom) - 2) throw new Error(v + ': the settings should lie under the readings (' + Math.round(p.top) + ' against ' + Math.round(g.bottom) + ')'); }
        else if (v === 'C' || !wide) { if (p.bottom > Math.min(g.top, t.top) + 2) throw new Error(v + ': the settings should lie above the readings (' + Math.round(p.bottom) + ' against ' + Math.round(t.top) + ')'); }
        else if (v === 'A' || v === 'D') { if (p.left < g.right - 2 || p.width > 380) throw new Error(v + ': the settings should be a column right of the graph (' + Math.round(p.left) + ' against ' + Math.round(g.right) + ')'); }
        else if (p.right > g.left + 2 || p.width > 380) throw new Error('B: the settings should be a column left of the graph (' + Math.round(p.right) + ' against ' + Math.round(g.left) + ')');
        if (!QA.graph.model() || g.width < 300) throw new Error(v + ': the graph is ' + Math.round(g.width) + ' px wide');
        said.push(v + ' graph ' + Math.round(g.width) + ' px');
      }
      let kept = null;
      try { kept = JSON.parse(localStorage.getItem('qa403-ui')).arr; } catch (e) { /* private mode */ }
      if (kept !== null && kept !== 'A') throw new Error('the window saved ' + kept);
      return said.join(' · ') + (wide ? '' : ' (a narrow window: stacked)');
    });
    def('tiles: one hidden, remembered, and all back', async () => {
      // (since 0.16.0 every measurement page with a run is drawn from its presentation: Square & triangle's card chooser,
      // Cards, hides a card, the page remembers it, and it comes back)
      await nav('wave');
      if (!QA.S.server.current.wave) await runOnce('wave');
      let n0 = -1, since = 0;
      await until('the cards to stand still', () => { const n = $$('#tiles .pc').length; if (n !== n0) { n0 = n; since = Date.now(); } return n > 1 && Date.now() - since > 800; });
      const bar = () => (($('#tiles .cards-bar') || {}).textContent || '');
      await click('#tiles [data-act="tiles-edit"]');
      await until('every card with its button', () => $$('#tiles [data-act="present-card"]').length >= n0);
      const fig = $$('#tiles [data-act="present-card"]')[1].dataset.fig, sel = '#tiles [data-act="present-card"][data-fig="' + CSS.escape(fig) + '"]';
      await click(sel);
      await until('marked hidden', () => $(sel) && $(sel).getAttribute('aria-pressed') === 'false');
      await click('#tiles [data-act="tiles-edit"]');
      await until('one card fewer', () => !$('#tiles .pc[data-fig="' + CSS.escape(fig) + '"]') && !$('#tiles [data-act="present-card"]') && /1 hidden/.test(bar()));
      await nav('thd');
      await nav('wave');
      await until('the page remembers: 1 hidden', () => /1 hidden/.test(bar()), 4000);
      let kept = null;
      let stored = true;
      try { kept = JSON.parse(localStorage.getItem('qa403-ui')).cardsOff.wave; } catch (e) { stored = false; /* private mode */ }
      // (kept where the window keeps its choices, wherever it can keep them: never only said)
      if (stored && !(Array.isArray(kept) && kept.indexOf(fig) >= 0)) throw new Error('the card hidden was not saved: ' + JSON.stringify(kept));
      await click('#tiles [data-act="tiles-edit"]');
      await until('its button', () => $(sel));
      await click(sel);
      await click('#tiles [data-act="tiles-edit"]');
      await until('all back', () => $('#tiles .pc[data-fig="' + CSS.escape(fig) + '"]') && !/hidden/.test(bar()));
      return fig + ' hidden and back' + (kept ? ', saved as ' + kept.join() : '');
    });
    def('the steps table sorted by a heading, and back', async () => {
      await nav('tvf');
      await until('every step', () => $('#tiles [data-act="present-detail"][data-fig="#steps"]'));
      if (!QA.present.stepsOpen('tvf')) await click('#tiles [data-act="present-detail"][data-fig="#steps"]');
      await until('the steps', () => $$('#tiles .dt.steps tbody tr[data-act="step-pick"]').length > 3 && $('#tiles .dt.steps [data-act="steps-sort"][data-col="1"]'));
      const order = () => $$('#tiles .dt.steps tbody tr[data-act="step-pick"]').map((e) => +e.dataset.i);
      const played = order();
      if (played.some((v, k) => v !== k)) throw new Error('not in the order played to begin with: ' + played.join());
      await click('#tiles .dt.steps [data-act="steps-sort"][data-col="1"]');           // THD+N, the left channel
      // (read as the table shows it: the column's figures, largest first, those with none after them)
      const col = () => $$('#tiles .dt.steps tbody tr[data-act="step-pick"]').map((e) => QA.present.sortValue((e.children[1] || {}).textContent));
      await until('the worst THD+N first', () => { const v = col(), f = v.filter((y) => y !== null); const gap = v.indexOf(null); return order().join() !== played.join() && f.every((y, k) => !k || f[k - 1] >= y) && (gap < 0 || v.slice(gap).every((y) => y === null)); });
      await click('#tiles .dt.steps [data-act="steps-sort"][data-col="0"]');
      await until('highest frequency first', () => order()[0] === played.length - 1);
      await click('#tiles .dt.steps [data-act="steps-sort"][data-col="0"]');
      await until('as played', () => order().join() === played.join());
      await click('#tiles [data-act="present-detail"][data-fig="#steps"]');
      return played.length + ' steps';
    });
    // a saved run's recording read off the window's path (the app holds the read by the self-test's hook): the window
    // answers meanwhile, and the page says in place what is being read
    def('a run analysed again while its recording is read: the state, another page and back answer at once, the page says so in place', async () => {
      await nav('thd');
      const line = () => ($('#titlebar .sub') || {}).textContent || '';
      let worst = 0, navMs = 0, said = '';
      await QA.post('/api/v1/selftest/reads', { hold: true });
      try {
        QA.actions['present-mode']({ dataset: { v: 'analysed again' } });
        said = (await until('being recalculated, said in place', () => $('#tiles .cards-bar .mode-busy') && /being recalculated/.test(line()) ? $('#tiles .cards-bar') : null, 10000)).textContent;
        for (let i = 0; i < 5; i++) { const t0 = performance.now(); await QA.get('/api/v1/state'); worst = Math.max(worst, performance.now() - t0); await sleep(100); }
        const t1 = performance.now();
        await nav('noise');
        await nav('thd');
        navMs = performance.now() - t1;
        if (!$('#tiles .cards-bar .mode-busy')) throw new Error('back on the page, it no longer says the run is being analysed again');
      } finally {
        await QA.post('/api/v1/selftest/reads', { hold: false });
      }
      if (worst > 1000 || navMs > 4000) throw new Error('the window waited: the state ' + Math.round(worst) + ' ms, another page and back ' + Math.round(navMs) + ' ms');
      if (!/(the earlier analysis|the run as measured) is shown meanwhile/.test(said)) throw new Error('what is shown meanwhile is not said: ' + said);
      await until('the new analysis in place', () => !(QA.S.server.reading || []).length && $('#tiles .cards-bar .mode-on'), 60000);
      await QA.post('/api/v1/results/thd/analysis', { mode: 'as measured' });
      await until('as measured again', () => !$('#tiles .cards-bar .mode-on'));
      return 'the state at most ' + Math.round(worst) + ' ms, another page and back ' + Math.round(navMs) + ' ms';
    });
    def('runs switched quickly: everything under the run line is the run it names, or nothing', async () => {
      await nav('thd');
      const ids = QA.runs().filter((r) => r.meas === 'thd').map((r) => r.id).slice(-2);
      if (ids.length < 2) throw new Error('two runs of Level & distortion are needed: ' + ids.join(', '));
      const was = QA.S.server.current.thd;
      let n = 0, between = 0, release = null;
      const switches = new Set();                    // (the switches a moment between two runs was looked at in)
      const shown = (id) => { const e = document.getElementById(id); return e && !e.classList.contains('hidden') ? e : null; };
      // (each answer of the page held here until the moment between two runs has been looked at: never left to chance)
      const get = QA.get;
      let pending = Promise.resolve();
      QA.get = (p, q) => (/\/results\/thd$/.test(p) ? pending.then(() => get(p, q)) : get(p, q));
      try {
        for (let k = 0; k < 4; k++) {
          const to = ids[k % 2];
          pending = new Promise((r) => { release = r; });
          QA.post('/api/v1/runs/' + to + '/open', { wait: false });
          await until('run ' + to + ' named', () => QA.S.server.current.thd === to);
          for (let i = 0; i < 3; i++) {
            await frame();
            QA.renderNow && QA.renderNow();
            const lineRun = (/\bRun (r\d+)/.exec(($('#titlebar .sub') || {}).textContent || '') || [])[1] || null, r = QA.S.results.thd;
            n++;
            if (!lineRun || !r || r.runId === lineRun) continue;
            between++;
            switches.add(k);
            const st = shown('steps'), lim = shown('moreLimits');
            const peaks = st && Array.prototype.some.call(st.querySelectorAll('.card-head b'), (b) => b.textContent === 'Spurs');
            if (peaks || (lim && lim.querySelector('.own-limit .verdict')) || $('#tiles .pc') || $('#graphHead [data-set="thd.view"]')) throw new Error('the run line names ' + lineRun + ' while run ' + r.runId + '’s ' + (peaks ? 'spurs' : $('#tiles .pc') ? 'cards' : $('#graphHead [data-set="thd.view"]') ? 'views' : 'limit verdict') + ' are shown');
          }
          release();
          await until('run ' + to + ' drawn', () => (QA.S.results.thd || {}).runId === to && $('#tiles .pc'));
        }
      } finally {
        QA.get = get;
        if (release) release();
      }
      if (switches.size < 4) throw new Error('a moment between two runs looked at in ' + switches.size + ' switches of 4');
      await QA.post('/api/v1/runs/' + was + '/open', { wait: false });
      await until('the run on show again', () => (QA.S.results.thd || {}).runId === was && $('#tiles .pc'));
      return n + ' moments looked at, ' + between + ' between two runs, in ' + switches.size + ' switches';
    });
    def('a name for a run: on its card, in the title, and off again', async () => {
      const page = (QA.S.server.runs[QA.S.server.runs.length - 1] || {}).meas || 'thd';
      await nav(page);
      const id = QA.S.server.current[page] || (await until('a card', () => $('#film:not(.hidden) [data-act="note-edit"]'))).dataset.id;
      await click('[data-act="note-edit"][data-id="' + id + '"]');
      const nb = await until('the name box', () => $('#nameInput'));
      nb.value = 'self-test run';
      nb.dispatchEvent(new Event('input', { bubbles: true }));
      await click('[data-act="note-save"]');
      await until('the name on its card', () => (QA.S.server.runs.find((r) => r.id === id) || {}).name === 'self-test run' && $('.fcard .fname') && !$('#nameInput'));
      if (QA.S.server.current[page] === id) await until('and in the title', () => /“self-test run”/.test($('#titlebar').textContent));
      await click('[data-act="note-edit"][data-id="' + id + '"]');
      const nb2 = await until('the name box again', () => $('#nameInput'));
      if (nb2.value !== 'self-test run') throw new Error('the box shows ' + JSON.stringify(nb2.value));
      nb2.value = '';
      nb2.dispatchEvent(new Event('input', { bubbles: true }));
      await click('[data-act="note-save"]');
      await until('the name gone', () => !(QA.S.server.runs.find((r) => r.id === id) || {}).name && !$('.fcard .fname') && !$('#nameInput'));
      return id;
    });
    def('a note on a run, delete it, Undo, delete, restore from the trash, empty it', async () => {
      const n = QA.S.server.session.runs;
      const page = (QA.S.server.runs[QA.S.server.runs.length - 1] || {}).meas || 'thd';
      await nav(page);                                         // the film strip shows on measurement pages only
      const id = (await until('a card', () => $('#film:not(.hidden) [data-act="note-edit"]'))).dataset.id;
      await click('[data-act="note-edit"][data-id="' + id + '"]');
      const ta = await until('the note box', () => $('#noteInput'));
      ta.value = 'self-test: a note';
      ta.dispatchEvent(new Event('input', { bubbles: true }));      // as typing does
      await frame();
      if (!$('#noteInput') || $('#noteInput').value !== 'self-test: a note') throw new Error('the note box lost what was typed');
      await click('[data-act="note-save"]');
      try {
        await until('the note on its card', () => (QA.S.server.runs.find((r) => r.id === id) || {}).note === 'self-test: a note' && $('.fnote'));
      } catch (e) {                                              // say what is there instead
        const run = QA.S.server.runs.find((r) => r.id === id);
        throw new Error(e.message + ': page ' + page + ', run ' + id + (run ? ', its note ' + JSON.stringify(run.note) : ' is not in the list') + ', the card shows ' + ($('.fnote') ? 'a note' : $('#noteInput') ? 'the note box still' : 'no note') + ', rev ' + QA.S.server.rev);
      }
      await click('[data-act="film-delete"][data-id="' + id + '"]');
      await until('one run fewer', () => QA.S.server.session.runs === n - 1 && (QA.S.server.trash || []).some((r) => r.id === id));
      await click('[data-act="toast-act"]');                    // Undo
      await until('back', () => QA.S.server.session.runs === n && !(QA.S.server.trash || []).some((r) => r.id === id));
      await click('[data-act="film-delete"][data-id="' + id + '"]');
      await until('in the trash again', () => (QA.S.server.trash || []).some((r) => r.id === id));
      await click('[data-act="trash-toggle"]');
      await click('[data-act="trash-restore"][data-id="' + id + '"]');
      await until('restored, with its note', () => (QA.S.server.runs.find((r) => r.id === id) || {}).note === 'self-test: a note');
      await click('[data-act="film-delete"][data-id="' + id + '"]');
      await until('in the trash', () => (QA.S.server.trash || []).length >= 1);
      if (!QA.S.ui.trashOpen) await click('[data-act="trash-toggle"]');
      await click('[data-act="trash-empty"]');
      await click('[data-act="trash-empty"]');
      await until('the trash empty', () => !(QA.S.server.trash || []).length);
      return (n - 1) + ' runs left; the note, Undo, restore and emptying all work';
    });
    def('more than 60 runs: every one still within reach (the strip, the report, the export)', async () => {
      // the state carries the latest 60; a project with more used to lose sight of the rest
      const first = QA.S.server.runs[0].id, n0 = QA.S.server.session.runs;
      const some = QA.S.server.runs.filter((r) => r.meas === 'noise' || r.meas === 'thd').slice(0, 12).map((r) => r.id);
      const ex = await QA.post('/api/v1/runs/export', { runIds: some, path: QA.S.server.app.dataDir + '/selftest-many' });
      let total = n0;
      while (total <= 75) { await QA.post('/api/v1/runs/import', { path: ex.path }); total += some.length; }
      await until('the project holding ' + total + ' runs', () => QA.S.server.session.runs === total && QA.S.server.runs.length === 60, 20000);
      await until('every run fetched', () => QA.runs().length === total && QA.runs()[0].id === first, 20000);
      await nav('noise');
      if (!QA.S.ui.filmAll) await click('[data-act="film-all"]');
      await until('the strip: the newest 60, and a way to the rest', () => $$('#film .fcard:not(.trashed)').length === 60 && $('[data-act="film-more"]') && /newest 60 shown/.test($('#film').textContent));
      await click('[data-act="film-more"]');
      await until('the earlier runs on the strip', () => $$('#film .fcard:not(.trashed)').length === total && !$('[data-act="film-more"]'));
      await click('#film .fcard:last-child [data-act="film-open"]');           // the oldest of all: on show
      await until('the first run on show', () => Object.values(QA.S.server.current).indexOf(first) >= 0);
      await click('[data-act="film-all"]');
      await click('[data-act="report-open"]');
      await click('[data-act="rs-set"][data-k="scope"][data-v="pick"]');
      await until('every run in the report’s list', () => $$('[data-act="rs-pick"]').length === total);
      await click('[data-act="rs-cancel"]');
      return total + ' runs; the oldest, ' + first + ', opened from the strip';
    });
    // the four pages only the analyzer's generator plays, each with a run on show (CMRR's made here: the sequence makes
    // none, its rewiring continued as a script continues it): drawn from their run's presentation, never the old tiles;
    // every card's name with its hover line; All results opened, a row for every figure; then at the two sizes
    def(ANALOGUE_TITLE, async () => {
      const said = [];
      for (const pg of ANALOGUE_PAGES) {
        if (!(QA.S.server.current || {})[pg]) await made(pg);
        await nav(pg);
        await until(pg + ' results on show', () => { const r = QA.S.results[pg]; return r && r.results && r.runId === QA.S.server.current[pg]; });
        await until('its cards and checks on ' + pg, () => QA.page() === pg && $('#tiles .pc') && $('#tiles .checks'));
        const p = QA.present.of(pg);
        if (!p || p.source !== 'analogue' || p.measurement !== pg) throw new Error('no presentation of the run on ' + pg);
        if ($('#tiles .tile') || $('#tiles .headline')) throw new Error('the old tiles or headline drawn on ' + pg);
        const names = $$('#tiles .pc .pc-name');
        if (!names.length || names.some((n) => !n.getAttribute('data-tip'))) throw new Error(pg + ': ' + names.length + ' cards, one with no hover line');
        await click('[data-act="present-detail"][data-fig="*"]');
        const box = await until('every reading on ' + pg, () => $('#tiles section.detail[aria-label="All results"]'));
        const rows = box.querySelectorAll('table.every tbody tr').length;
        if (rows !== (p.figures || []).length) throw new Error(pg + ': every reading shows ' + rows + ' rows of ' + (p.figures || []).length + ' figures');
        await click('[data-act="present-detail"][data-fig="*"]');
        await until('every reading closed on ' + pg, () => !$('#tiles section.detail[aria-label="All results"]'));
        said.push(pg + ': ' + names.length + ' cards, ' + rows + ' readings, ' + await readAtSizes(pg));
      }
      return said.join(' · ');
    });
    def('every page’s readings, all of them, at the narrowest a tile gets: nothing cut off, every figure a number or a dash', async () => {
      const pages = $$('.nav-meas [data-act="nav"][data-page]').map((b) => b.getAttribute('data-page')).filter((pg, i, a) => a.indexOf(pg) === i);
      let n = 0;
      const skipped = [];
      const bad = [];
      const read2 = [];
      for (const pg of pages) {
        await nav(pg);
        // (a page drawn from its run's presentation with no run on show has no card to read, as the four pages only a
        // DAC plays before their first run)
        // (this page on show and its run fetched, never the page before's cards; a page drawn from its run's
        // presentation with no run on show has nothing to read: the four only a DAC plays are read with their runs in
        // the DAC shard, at this narrowest width too)
        const cur = () => (QA.S.server.current || {})[pg];
        await until('its tiles on ' + pg, () => QA.page() === pg && (QA.present && QA.present.of(pg) ? $('#tiles .pc, #tiles .pc-missing')
          : !cur() || (QA.S.results[pg] && QA.S.results[pg].runId === cur()) ? $('#tiles .tile, #tiles .pc') : null) || (QA.page() === pg && QA.DAC_ONLY.indexOf(pg) >= 0 && !cur())
          || (QA.page() === pg && ANALOG2_PAGES.indexOf(pg) >= 0 && !cur()));          // (no run of these pages: no card to wait for)
        // (passed over only where no run is on show: a page with its run on show and nothing read fails the step)
        if (!$('#tiles .tile, #tiles .pc')) {
          const rule = QA.pageReadRule(pg, cur(), false, ANALOGUE_PAGES.indexOf(pg) >= 0);   // (the four: read with a run, always)
          if (rule === 'skip') skipped.push(pg); else bad.push(rule);
          continue;
        }
        const box = $('#tiles');
        box.classList.remove('clamped');                                         // the readings past the first eight too
        box.style.gridTemplateColumns = 'repeat(auto-fit, 182px)';               // the least a tile is ever given (app.css)
        await frame();
        n += $$('#tiles .tile, #tiles .pc').length;
        QA.unreadable().forEach((x) => bad.push(pg + ': ' + x));
        // and with every reading the analysis can flag limited by the window's leakage [design F4/F5 4]: its message
        // under the tile's foot is the longest line these pages' tiles carry. Planted on the result on show, then taken
        // off.
        const C = ((QA.S.results[pg] || {}).results || {}).channels;
        if ((pg === 'thd' || pg === 'noise') && C && !(QA.present && QA.present.of(pg))) {
          const keys = ['thdn', 'H2', 'H3', 'H5', 'hiss', 'density:100', 'density:1000', 'density:10000'], was = {};
          ['L', 'R'].filter((c) => C[c]).forEach((c) => {
            const each = {};
            keys.forEach((k, i) => { each[k] = { leakDbc: -93.6 - i, floorDbc: -102.4 - i, per: k === 'thdn' || k === 'hiss' ? 'band' : 'bin' }; });
            was[c] = C[c].leakLimited;
            C[c].leakLimited = { readings: keys, window: 'Blackman-Harris', toneHz: 997.3, leakDbc: -93.6, floorDbc: -102.4, per: 'band', each };
          });
          try {
            QA.render();
            QA.renderNow();
            box.classList.remove('clamped');
            await frame();
            if (!$('#tiles .tleak')) bad.push(pg + ': every reading flagged, yet no tile says it is limited by the window’s leakage');
            QA.unreadable().forEach((x) => bad.push(pg + ', every reading flagged: ' + x));
          } finally {
            Object.keys(was).forEach((c) => { C[c].leakLimited = was[c]; });
          }
        }
        box.style.gridTemplateColumns = '';
        QA.render();
        // (the analogue-only pages drawn from their run's presentation: never the old tiles beside the cards; and read at
        // the window's two usual sizes with their checks, a Detail and every reading open)
        if (ANALOG2_PAGES.indexOf(pg) >= 0) {
          const p = QA.present.of(pg);
          if (!p || p.kind !== 'tables' || p.source !== 'analogue') bad.push(pg + ': run ' + cur() + ' on show, not drawn from its presentation');
          else if ($('#tiles .tile')) bad.push(pg + ': the old tiles drawn beside the cards');
          else if (!$('#tiles [data-act="tiles-edit"]') || !/Cards/.test($('#tiles [data-act="tiles-edit"]').textContent)) bad.push(pg + ': no Cards chooser');
          else {
            try { await readAtSizes(pg); read2.push(pg); } catch (e) { bad.push(pg + ': ' + e.message); }
          }
        }
      }
      // (every analogue-only page on this analogue project read, each with the run the sequence made of it: none passed over)
      if (!QA.isDigital(QA.settings())) ANALOG2_PAGES.filter((pg) => read2.indexOf(pg) < 0).forEach((pg) => bad.push(pg + ': not read with a run on show'));
      // (a sweep that read no page proves nothing)
      if (!pages.length || !n) bad.push('no page read: ' + pages.length + ' pages listed, ' + n + ' figures read');
      if (bad.length) throw new Error(bad.slice(0, 6).join(' · ') + (bad.length > 6 ? ' · and ' + (bad.length - 6) + ' more' : ''));
      return n + ' tiles on ' + (pages.length - skipped.length) + ' pages' + (skipped.length ? ' (' + skipped.join(', ') + ': no run on show here, read in the DAC shard)' : '')
        + (read2.length ? '; ' + read2.join(', ') + ' read at 1280 and 1440 wide, open' : '');
    });
    dacSteps(def);
    return list;
  }

  // A DAC fed digital codes (the demo's simulated DACs, never the computer's audio devices): the DAC check through its
  // hookup sheet, Level & distortion played from it, and the four pages of its own, each run once with quick settings;
  // every tile a figure, a bound or a dash with its reason, the path checks in their four words, the standings in words,
  // and every view of each result drawn [design 12.10, 12.7; 0, rule 2]. The last puts the analyzer's outputs back as the
  // source.
  // Out of band plays the peaks test: the out-of-band noise alone has no view, so "every view drawn" proved nothing there,
  // and the peaks test has views, its products and lines beside the headline and parts timed by their pilots
  const DAC_QUICK = { dac: { source: 'Audio device', checks: 'Rate, level and continuity', acquisitionS: 0.25 },
    nmod: { what: 'Signal modulation (6.4.4)' }, oob: { what: 'Peaks and headroom' }, lowlevel: { what: 'Low-level tone' }, jtest: { bits: 24 },
    impulse: { window: 0.1, length: 1 } };
  const DAC_RUN_MS = 240000;
  // The pages read at the window's two usual sizes, as opened and with everything they hold open (their checks, their
  // first figure's Detail, every reading): nothing runs past the box that holds it (QA.unreadable). A page is added by
  // naming it here and saying what opens it.
  const READ_AT_SIZES = [[1280, 800], [1440, 900]];
  // (every page drawn from its run's presentation that a DAC plays: Level & distortion, Noise & hum, Intermodulation and
  // Readings over time, each run once from the DAC where it has no run yet)
  const READ_AT_PAGES = ['thd', 'noise', 'imd', 'trend'];
  const OPEN_SEL = ['[data-act="present-checks"]', '#tiles .pc [data-act="present-detail"]'];
  // (the four pages only the analyzer's generator plays: their checks where the run kept any, a card's Detail, every
  // reading; each a control they must have, opened and seen so)
  const ANALOGUE_SEL = ['[data-act="present-checks"]', '#tiles .pc [data-act="present-detail"]', '#tiles [data-act="present-detail"][data-fig="*"]'];
  // (the DAC check page: its summary open already; a check's evidence, a card's Detail)
  // what each of the check page's controls opens, seen once it is clicked
  const DAC_OPENS = { '#tiles .cs-summary [data-act="present-check"]': '#tiles .cs-summary .ck-ev', '[data-act="present-checks"]': '#tiles .checks .ck-grid',
    '#tiles .pc [data-act="present-detail"]': '#tiles section.detail[aria-label^="Detail of"]',
    '#tiles [data-act="present-detail"][data-fig="*"]': '#tiles section.detail[aria-label="All results"]' };
  // (Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter: an analogue run's
  // alone, read by every page's readings with the run the sequence made of each on show, opened as the four's are)
  const ANALOG2_PAGES = ['wave', 'maxout', 'pop', 'gen', 'wf'];
  const READ_AT_OPEN = { thd: OPEN_SEL, noise: OPEN_SEL, imd: OPEN_SEL, trend: OPEN_SEL, nmod: OPEN_SEL, oob: OPEN_SEL, lowlevel: OPEN_SEL, jtest: OPEN_SEL, impulse: OPEN_SEL,
    fr: ANALOGUE_SEL, zout: ANALOGUE_SEL, imp: ANALOGUE_SEL, cmrr: ANALOGUE_SEL,
    wave: ANALOGUE_SEL, maxout: ANALOGUE_SEL, pop: ANALOGUE_SEL, gen: ANALOGUE_SEL, wf: ANALOGUE_SEL,
    dac: ['#tiles .cs-summary [data-act="present-check"]', '#tiles .pc [data-act="present-detail"]', '#tiles [data-act="present-detail"][data-fig="*"]'] };
  const READ_AT_TITLE = 'Level & distortion, Noise & hum, Intermodulation and Readings over time at 1280 and 1440 wide, as opened and with their checks and a Detail open: nothing runs past its box';
  const ANALOGUE_PAGES = ['fr', 'zout', 'imp', 'cmrr'];
  const ANALOGUE_TITLE = 'Frequency response, Output & input impedance, Impedance and CMRR, each with a run on show: its cards, their hover lines, every reading, and at 1280 and 1440 wide nothing past its box';
  async function readAtSizes(pg) {
    await nav(pg);
    if (!(QA.S.results[pg] && QA.S.results[pg].results)) {
      if (pg === 'trend') { await QA.set('trend', 'duration', 3); await until('a short run', () => QA.settings().trend.duration === 3); }
      await runOnce(pg, DAC_RUN_MS);
    }
    await until('its page', () => $('#tiles .pc, #tiles .tile'));
    const root = document.documentElement, was = root.style.zoom, bad = [];
    try {
      for (const [w, h] of READ_AT_SIZES) {
        // the window laid out as one this wide: CSS zoom scales the layout's own width to it
        root.style.zoom = String(window.innerWidth / w);
        QA.render();
        await frame(); await frame();
        QA.unreadable().forEach((x) => bad.push(w + '×' + h + ', as opened: ' + x));
        // (the height named too: the analogue-only pages' graph begins in the first screen, under the run's line and cards)
        const g = $('#graph');
        if (ANALOG2_PAGES.indexOf(pg) >= 0 && g && !g.classList.contains('hidden')) {
          let y = 0;
          for (let e = g; e; e = e.offsetParent) y += e.offsetTop;
          if (y >= h) bad.push(w + '×' + h + ', as opened: the graph begins ' + Math.round(y) + ' px down, past the first screen');
        }
        for (const sel of READ_AT_OPEN[pg] || []) {
          const b = $(sel);
          // (the check page's: a control it must have, never passed over when it is missing; and opened, seen so)
          // (the four pages and the five of app/present_analog2.py: the checks bar only where the run kept a check)
          const must = pg === 'dac' || (ANALOGUE_PAGES.concat(ANALOG2_PAGES).indexOf(pg) >= 0 && !(sel === '[data-act="present-checks"]' && !((QA.present.of(pg) || {}).checks || []).length));
          if (!b && must) bad.push(w + '×' + h + ': no ' + sel + ' to open');
          if (b && b.getAttribute('aria-expanded') !== 'true') b.click();
          await frame(); await frame();
          const b2 = $(sel);
          if (must && b2 && b2.getAttribute('aria-expanded') !== 'true') bad.push(w + '×' + h + ': ' + sel + ' did not open');
          // (and what it opens is there: a control still in place, its content drawn)
          if (must && !b2) bad.push(w + '×' + h + ': ' + sel + ' gone once clicked');
          // (the four pages' Checks bar opened: its rows there, a named check each, never an empty table)
          const opens = ANALOGUE_PAGES.concat(ANALOG2_PAGES).indexOf(pg) >= 0 ? Object.assign({ '[data-act="present-checks"]': '#tiles .checks th.ck-name' }, DAC_OPENS) : DAC_OPENS;
          if (must && opens[sel] && !$(opens[sel])) bad.push(w + '×' + h + ': ' + sel + ' opened nothing');
          QA.unreadable().forEach((x) => bad.push(w + '×' + h + ', ' + sel + ' open: ' + x));
        }
        for (const sel of (READ_AT_OPEN[pg] || []).slice().reverse()) { const b = $(sel); if (b && b.getAttribute('aria-expanded') === 'true') b.click(); await frame(); }
      }
    } finally {
      root.style.zoom = was;
      QA.render();
    }
    if (bad.length) throw new Error(bad.slice(0, 6).join(' · ') + (bad.length > 6 ? ' · and ' + (bad.length - 6) + ' more' : ''));
    return 'nothing past its box at ' + READ_AT_SIZES.map((x) => x.join('×')).join(' and ');
  }                  // a DAC run is analysed at length (the two-clock fit of every part)
  async function dacRun(page) {
    if (QA.settings().dac.source !== DAC_QUICK.dac.source || QA.settings().dac.acquisitionS !== DAC_QUICK.dac.acquisitionS) await settings({ dac: DAC_QUICK.dac });
    if (page !== 'dac' && DAC_QUICK[page]) await settings({ [page]: DAC_QUICK[page] });
    await until('the DAC as the source', () => QA.settings().dac.source === DAC_QUICK.dac.source);
    await nav(page);
    const r = await runOnce(page, DAC_RUN_MS);
    if (!QA.isGeneric(r.results)) throw new Error('not a DAC’s result: ' + Object.keys(r.results).join(', '));
    return r;
  }
  // Test files that this computer plays as the source: the hookup asked again, and the DAC checked by that way (0.5 s
  // each: in 0.25 s of a file the check cannot tell the DAC's rate)
  async function dacByFile() {
    await settings({ dac: Object.assign({}, DAC_QUICK.dac, { source: 'Test files', player: 'This computer', acquisitionS: 0.5 }) });
    await until('test files as the source', () => QA.settings().dac.source === 'Test files');
    await confirmHookup();
    await finished(await QA.post('/api/v1/run', { measurement: 'dac', show: false }));
  }
  // Each view of the result, chosen in the graph's head in turn: drawn, or said to have nothing to draw
  async function dacViewsDrawn() {
    const vs = $$('#graphHead [data-act="dac-view"]').map((b) => b.getAttribute('data-v'));
    for (const v of vs) {
      await click('#graphHead [data-act="dac-view"][data-v="' + CSS.escape(v) + '"]');
      await until('the view ' + v, () => { const M = QA.graph.model(); return (M && M.dacView === v) || /^Nothing to draw/.test(($('#plotEmpty') || {}).textContent || ''); });
    }
    return vs;
  }
  function dacSteps(def) {
    def('DAC: device and path, checked on a simulated DAC through its hookup sheet: its verdict line and summary table first, a row a check in its result word, the cards with the maximum input level and the output there, every view drawn', async () => {
      await dacRun('dac');
      const t = await presentRead('dac');
      const p = t.p, sum = $('#tiles .cs-summary'), cards = $('#tiles .cards');
      if (!p.summary || !sum) throw new Error('no summary of the check');
      // (first on the page: the verdict line and the table, before the cards)
      if (!(sum.compareDocumentPosition(cards) & Node.DOCUMENT_POSITION_FOLLOWING)) throw new Error('the summary is not above the cards');
      const line = ($('#tiles .cs-line .cs-text') || {}).textContent || '';
      if (!/\S/.test(line)) throw new Error('no verdict line');
      const rows = $$('#tiles .cs-summary tbody tr[data-row]');
      const ids = rows.map((x) => x.getAttribute('data-row')), checks = p.checkTable.run.concat(p.checkTable.tone);
      if (checks.some((k) => ids.indexOf(k.id) < 0)) throw new Error('a check not in the summary: ' + checks.filter((k) => ids.indexOf(k.id) < 0).map((k) => k.name).join(', '));
      const WORDS = ['confirmed', 'failed', 'not checked', 'not played', 'inconclusive', 'limited by the analyzer', 'limited by the test signal', 'noted', 'reason not recorded', 'does not apply', 'measured', 'not read here'];
      const words = rows.map((x) => ((x.querySelector('.vw') || {}).textContent || '').replace(/^[^a-z]+/, '').trim());
      if (words.some((w) => WORDS.indexOf(w) < 0)) throw new Error('a row whose result is no word of the list: ' + words.join(', '));
      if (rows.some((x) => !x.querySelector('th[data-tip]'))) throw new Error('a row with no hover line on its name');
      const l1 = $('#tiles .pc[data-fig="l1Dbfs"]'), l2 = $('#tiles .pc[data-fig="l2V"]');
      if (!l1 || !/\d/.test(l1.querySelector('.tval').textContent)) throw new Error('no maximum input level: ' + (l1 ? l1.textContent : 'no card'));
      if (!l2 || !/\bV\b/.test(l2.textContent)) throw new Error('no output at the maximum input level in volts: ' + (l2 ? l2.textContent : 'no card'));
      const played = $('#tiles .cs-played');
      if (!played || !/As run/.test(played.textContent)) throw new Error('no DAC as the run played it');
      return rows.length + ' rows (' + words.join(', ') + '); ' + t.cards + ' cards; ' + t.vs.length + ' views';
    });
    def('Level & distortion played from the DAC: each card with its stimulus and standing in words, every tone and view drawn', async () => {
      const r = await dacRun('thd');
      await until('its cards', () => $('#tiles .pc') && $('#tiles .checks'));
      const cards = $$('#tiles .pc'), judged = $$('#tiles .pc .stand').length, named = $$('#tiles .pc .pc-stim').length;
      const bad = QA.unreadable();
      if (bad.length) throw new Error('not readable: ' + bad.slice(0, 4).join(' · '));
      if (!judged) throw new Error('no card says its standing');
      // every tone of the spectrum, chosen in turn: drawn by the one spectrum painter, from the raw capture
      const tones = $$('#graphHead [data-act="present-stim"]').map((b) => b.getAttribute('data-v'));
      for (const t of tones) {
        await click('#graphHead [data-act="present-stim"][data-v="' + CSS.escape(t) + '"]');
        await until('the tone ' + t, () => { const M = QA.graph.model(); return M && M.kind === 'spectrum' && M.yUnit === 'dBFS' && (QA.present.stim('thd') || {}).id === t; });
      }
      const more = $('#graphHead [data-act="present-views-more"][aria-expanded="false"]');
      if (more) { more.click(); await frame(); }                  // (the views folded under More: each drawn too)
      const vs = $$('#graphHead [data-act="present-view"]').map((b) => b.getAttribute('data-v'));
      for (const v of vs) {
        await click('#graphHead [data-act="present-view"][data-v="' + CSS.escape(v) + '"]');
        await until('the view ' + v, () => QA.present.view('thd') === v && (QA.graph.model() || /^Nothing to draw|No run/.test(($('#plotEmpty') || {}).textContent || '')));
      }
      await click('#graphHead [data-act="present-view"][data-v="spectrum"]');
      return cards.length + ' cards, ' + named + ' naming their stimulus, ' + judged + ' with their standing; ' + tones.length + ' tones, ' + vs.length + ' views';
    });
    def('Intermodulation played from the DAC: Three-tone spectrum with its three tones marked, each pair’s spectrum with its two tones', async () => {
      const r = await dacRun('imd');
      await until('its cards', () => $('#tiles .pc'));
      const bad = QA.unreadable();
      if (bad.length) throw new Error('not readable: ' + bad.slice(0, 4).join(' · '));
      if (!$$('#tiles .pc').some((x) => /Three-tone IMD/.test(x.textContent))) throw new Error('no Three-tone IMD card');
      const more = $('#graphHead [data-act="present-views-more"][aria-expanded="false"]');
      if (more) { more.click(); await frame(); }
      await click('#graphHead [data-act="present-view"][data-v="three"]');
      await until('Three-tone spectrum, its tones marked', () => { const M = QA.graph.model(); return QA.present.view('imd') === 'three' && M && M.kind === 'spectrum' && ['t1', 't2', 't3'].every((id) => M.markers.some((x) => x.id === id)); });
      await click('#graphHead [data-act="present-view"][data-v="spectrum"]');
      await until('the Spectrum view', () => QA.present.view('imd') === 'spectrum');
      const pairs = $$('#graphHead [data-act="present-stim"]').map((b) => b.getAttribute('data-v')).filter((v) => /^pair:/.test(v));
      if (!pairs.length) throw new Error('no pair offered in the Spectrum view');
      for (const s of pairs) {
        await click('#graphHead [data-act="present-stim"][data-v="' + CSS.escape(s) + '"]');
        await until('the pair ' + s + ', its two tones marked', () => { const M = QA.graph.model(); return M && M.kind === 'spectrum' && (QA.present.stim('imd') || {}).id === s && ['t1', 't2'].every((id) => M.markers.some((x) => x.id === id)); });
      }
      return r.results.summary.split('. ')[0] + ' · the three tones and ' + pairs.length + ' pairs drawn from their capture';
    });
    def(READ_AT_TITLE, async () => {
      const said = [];
      for (const pg of READ_AT_PAGES) said.push(pg + ': ' + await readAtSizes(pg));
      return said.join(' · ');
    });
    // the four pages only a DAC plays: drawn from their run's presentation, as every page of a DAC run
    const presentRead = async (page) => {
      await until('its cards and checks', () => ($('#tiles .pc') || $('#tiles .pc-missing')) && ($('#tiles .checks') || $('#tiles .cs-summary')));
      const bad = QA.unreadable(), p = QA.present.of(page);
      if (bad.length) throw new Error('not readable: ' + bad.slice(0, 4).join(' · '));
      if (!p || p.kind !== 'tables' || p.source !== 'dac') throw new Error('no presentation of a DAC run on ' + page);
      const names = $$('#tiles .pc .pc-name');
      if (names.some((n) => !n.getAttribute('data-tip'))) throw new Error('a card with no hover line');
      // at the narrowest a card is given, as every page's readings are read
      const box = $('#tiles .cards');
      box.style.gridTemplateColumns = 'repeat(auto-fill, 205px)';            // (the least a card is given: app.css .cards)
      await frame();
      const narrow = QA.unreadable();
      box.style.gridTemplateColumns = '';
      if (narrow.length) throw new Error('at the narrowest card: ' + narrow.slice(0, 4).join(' · '));
      await readAtSizes(page);                                   // and at 1280 and 1440 wide, checks and a Detail open
      if ($('#tiles .tile') || $('#tiles .dac-foot')) throw new Error('the old tiles drawn beside the cards');
      const more = $('#graphHead [data-act="present-views-more"][aria-expanded="false"]');
      if (more) { more.click(); await frame(); }                  // (the views folded under More: each drawn too)
      const vs = $$('#graphHead [data-act="present-view"]').map((b) => b.getAttribute('data-v'));
      for (const v of vs) {
        await click('#graphHead [data-act="present-view"][data-v="' + CSS.escape(v) + '"]');
        await until('the view ' + v, () => QA.present.view(page) === v && (QA.graph.model() || /^Nothing to draw|No run/.test(($('#plotEmpty') || {}).textContent || '')));
      }
      return { p, cards: names.length, vs };
    };
    [['nmod', 'Noise modulation'], ['oob', 'Out-of-band tests'], ['lowlevel', 'Low-level signals']].forEach(([page, title]) => {
      def(title + ' from the DAC, quick: its cards and checks readable, every view of its result drawn', async () => {
        const r = await dacRun(page);
        const t = await presentRead(page);
        if (!t.vs.length) throw new Error('no view to draw: the quick choice ' + JSON.stringify(DAC_QUICK[page]) + ' proves nothing of the views');
        let more = '';
        if (page === 'oob') {
          // the peaks test's readings a table, a row each fraction of the rate; the stream check a row of the checks
          const tb = (t.p.tables || []).find((x) => x.id === 'peaks');
          if (!tb || !tb.rows.length) throw new Error('the peaks test’s readings are no table');
          if (!((t.p.checkTable || {}).run || []).some((x) => x.family === 'continuity')) throw new Error('no stream check among the checks');
          more = ' · the peaks table of ' + tb.rows.length + ' rows';
        }
        return r.results.summary.split('. ')[0] + ' · ' + t.cards + ' cards, ' + t.vs.length + ' views' + more;
      });
    });
    def('J-test & jitter from the DAC, quick: its cards and checks readable, every view drawn, then the analyzer’s outputs the source again', async () => {
      const r = await dacRun('jtest');
      const t = await presentRead('jtest');
      await settings({ dac: { source: 'Analyzer outputs' } });
      await until('the analyzer’s outputs the source again', () => QA.settings().dac.source === 'Analyzer outputs');
      await confirmHookup();
      return r.results.summary.split('. ')[0] + ' · ' + t.cards + ' cards, ' + t.vs.length + ' views';
    });
    def('Impulse & step response from a test file, quick: its cards and checks readable, every view of its result drawn', async () => {
      // (played as a test file alone: the source set for it, then the analyzer's outputs the source again)
      if (QA.settings().dac.source !== 'Test files') await dacByFile();
      await settings({ impulse: DAC_QUICK.impulse });
      await nav('impulse');
      const r = await runOnce('impulse', DAC_RUN_MS);
      const t = await presentRead('impulse');
      if (!t.vs.length) throw new Error('no view to draw');
      await settings({ dac: { source: 'Analyzer outputs' } });
      await until('the analyzer’s outputs the source again', () => QA.settings().dac.source === 'Analyzer outputs');
      await confirmHookup();
      return r.results.summary.split('. ')[0] + ' · ' + t.cards + ' cards, ' + t.vs.length + ' views';
    });
  }

  // On the QA403 with the outputs off (python -m app --smoke-hw): one sequence, in one project
  function hwSteps() {
    const list = [], def = (name, fn) => { list.push([name, fn]); };
    welcome(def, 'Self-test (QA403)');
    def('connect (QA403)', async () => {
      if (!QA.S.server.analyzer.connected) await QA.post('/api/v1/connect', { demo: false });
      await until('connected', () => QA.S.server.analyzer.connected && !QA.S.server.analyzer.demo, 20000);
      return 'serial ' + QA.S.server.analyzer.serial;
    });
    pageSteps(def);
    def('Level & distortion, listening only (outputs off)', async () => {
      await nav('thd');
      await choose('select[data-set="thd.wave"]', 'Off: listen only');
      await choose('select[data-set="thd.fft"]', 32768);
      await until('listen only', () => QA.settings().thd.wave !== 'Sine' && QA.settings().thd.fft === 32768);
      const r = await runOnce('thd');
      if (QA.S.server.analyzer.outputOn) throw new Error('an output played');
      await choose('select[data-set="thd.wave"]', 'Sine');
      return r.results.summary;
    });
    def('Noise & hum (outputs off)', async () => {
      await nav('noise');
      const r = await runOnce('noise');
      return r.results.summary;
    });
    recipeFileSteps(def);
    return list;
  }

  // -- the shards -----------------------------------------------------------------------------------------------------------
  // python -m app --smoke runs the demo's steps in shards, all at once, each in a process and a hidden window of its own
  // (?selftest=demo&shard=NAME). A shard sets up only what its steps lean on, through the API as a script would (a
  // project, the demo, the hookup, and the runs and settings the sequence's earlier steps would have left them), then runs
  // its steps in the sequence's order, the steps themselves unchanged. Every step of demoSteps() is in exactly one shard
  // (tests/test_window_js.py checks it). How fast each shard's simulated analyzer runs is app/__main__.py's SMOKE_SHARDS:
  // real time for the steps that watch the clock (live, a sweep seen growing, a measurement's own progress).

  // The hookup confirmed, every check ticked, as the person at the bench would after looking
  async function confirmHookup() {
    const h = await QA.get('/api/v1/hookup');
    await QA.post('/api/v1/hookup/confirm', { checks: h.checks.map(() => true), key: h.key, by: 'the self-test' });
    await until('the hookup confirmed', () => QA.S.server.hookup.confirmed);
  }
  // A project of its own on the demo analyzer, the hookup confirmed, limits on: as the sequence's first steps leave it
  // (its limit on another reading turns them on, and they stay on: the sweep's limit handle and the reports lean on that)
  async function bench() {
    await until('the welcome screen', () => QA.S.server && !QA.S.server.project && $('#welcome .welcome'), 20000);
    await QA.post('/api/v1/projects', { name: 'Self-test' });
    await until('the project', () => QA.S.server.project && QA.S.server.project.name === 'Self-test' && $('#nav .nav-item'), 20000);
    if (!QA.S.server.analyzer.connected || !QA.S.server.analyzer.demo) await QA.post('/api/v1/connect', { demo: true });
    await until('connected to the demo', () => QA.S.server.analyzer.connected && QA.S.server.analyzer.demo, 20000);
    await settings({ limits: { on: true } });
    await confirmHookup();
  }
  // A job to its end, Continue said wherever it stops for the bench (with `answer` where a step asks for a note)
  async function finished(j, answer) {
    for (;;) {
      j = await QA.get('/api/v1/jobs/' + j.id + '/wait', { timeout: 30 });
      if (j.state === 'waiting') await QA.post('/api/v1/jobs/' + j.id + '/continue', { prompt: j.prompt.n, by: 'the self-test', answer: j.prompt && j.prompt.note ? answer : undefined });
      else if (j.state !== 'running') break;
    }
    if (j.state !== 'done') throw new Error('job ' + j.id + ' ' + j.state + ': ' + (j.error || ''));
    return j;
  }
  // A run made as a script makes one, then on show on its page with its results, as a step's run before would be
  async function made(meas) {
    const j = await finished(await QA.post('/api/v1/run', { measurement: meas, show: false }));
    await nav(meas);
    await resultsFor(meas, j.runIds[j.runIds.length - 1]);
  }
  const settings = async (patch) => { await QA.api('PATCH', '/api/v1/settings', patch); };
  // The analyzer's baseline, kept as the Analyzer baseline sequence keeps it (its runs among the project's, as in the sequence)
  async function baseline() {
    const j = await finished(await QA.post('/api/v1/recipes/analyzer/run', { show: false }));
    await until('the baseline saved', () => QA.S.server.baseline);
    await confirmHookup();
    return j.runIds;
  }
  // The runs the whole sequence has made by the time it builds its report of every run (36 of them), made again as a
  // script would make them, in its order and with the settings its steps chose: a run of every kind it makes, the last
  // run of each page the same kind as there (a response by noise, a sweep of six steps to the octave, a level sweep in
  // volts, a triangle, a burst, a CCIF sweep, an input impedance, ...). For the step that looks at every run (the report);
  // with all false, only the last run of each page (its settings as the steps before left them), for the steps that look
  // at the run on show of every page (every view, every page's readings); with oldest, the sequence's first run as well,
  // before them (a Level & distortion at FFT 32768: the project's oldest run, r0001, which every page's readings open).
  async function sequenceRuns(all, oldest) {
    const runs = [];
    const run = async (meas, patch, last) => {               // last: the last run the sequence makes of its page
      if (patch) await settings(patch);
      if (all || last) runs.push((await finished(await QA.post('/api/v1/run', { measurement: meas, show: false }))).runIds);
    };
    const bench2 = async (session, path) => { await settings(Object.assign({ session }, path ? { path } : {})); await confirmHookup(); };
    await run('thd', { thd: { fft: 32768 } }, oldest);                               // Level & distortion, through the hookup sheet
    if (all) {                                                                       // live, Save, Stop
      await QA.post('/api/v1/live/start', { measurement: 'thd', show: false });
      await until('a second live block', () => QA.S.server.live && QA.S.server.live.seq >= 2, 20000);
      await QA.post('/api/v1/live/keep', {});
      await QA.post('/api/v1/live/stop', {});
      await until('live stopped', () => !QA.S.server.live, 10000);
    }
    await run('noise', { noise: { avg: 2 } });                                       // Noise & hum, averaged
    await settings({ noise: { avg: 1 } });
    await run('fr');                                                                 // the response: log sweep, stepped, by noise
    await run('fr', { fr: { method: 'Stepped', ppo: '1' } });
    await run('fr', { fr: { method: 'Noise', navg: 4 } }, true);
    await settings({ fr: { method: 'Chirp' } });
    await run('tvf', { tvf: { pts: '1', fft: 8192, settle: null } });                 // the stepped sweep, then six steps to the octave
    await run('tvf', { tvf: { pts: '6' } }, true);
    await settings({ tvf: { pts: '1' } });
    await run('tvl', { tvl: { from: -20, step: 5, fft: 8192 } });                     // the level sweep, then set at the output in volts
    await run('tvl', { tvl: { drive: 'Output volts', fromV: 0.05, toV: 0.5 } }, true);
    await settings({ tvl: { drive: 'Generator' } });
    await run('thd', { thd: { drive: 'Output volts', outV: 0.5 } });
    await settings({ thd: { drive: 'Generator' } });
    await bench2({ dut: 'jig', device: 'Demo part' }, { mode: 'Unbalanced' });       // the impedance jig
    await run('imp', null, true);
    await bench2({ dut: 'none' }, { mode: 'Balanced' });
    await run('xtalk', { xtalk: { pts: '1', fft: 8192 } }, true);                     // crosstalk
    await run('wave');                                                               // the square wave's repeat, its last pass saved
    await run('gen', { gen: { signal: 'Square', duration: 2, fft: 8192 } });          // the generator: a square, then a burst
    await run('gen', { gen: { signal: 'Burst', down: 20, on: 20, period: 200, fft: 65536 } }, true);
    await settings({ gen: { signal: 'Sine', fft: 8192 } });
    await run('pop', { pop: { duration: 3, range: 0 } }, true);                       // switching transients
    await run('wf', { wf: { source: 'The analyzer', duration: 8, depth: 0.1 } }, true);   // wow & flutter
    await settings({ wf: { depth: 0, source: 'Outside source' } });
    await run('trend', { trend: { duration: 3, fft: 8192 } }, true);                  // readings over time
    const was = { fft: QA.settings().noise.fft, avg: 1 };
    await run('noise', { noise: { fft: 65536, avg: 8 } });                           // the measurement seen in progress
    await settings({ noise: was });
    const level = QA.settings().thd.level;                                           // through a 40 dB attenuator
    await settings({ path: { pad: 40 }, thd: { level: -30 } });
    await confirmHookup();
    await run('thd');
    await settings({ path: { pad: 0 }, thd: { level } });
    await confirmHookup();
    await run('maxout', { maxout: { fft: 8192 } }, true);                             // maximum output
    await run('imd', { imd: { std: 'SMPTE', fft: 32768 } });                         // intermodulation: SMPTE, multitone, CCIF against level
    await run('imd', { imd: { std: 'Multitone', mtExtra: 'Off' } });
    await run('imd', { imd: { mtExtra: 'On', std: 'CCIF', mode: 'Sweep', from: -30, step: 10 } }, true);
    await settings({ imd: { mode: 'Single', std: 'SMPTE' } });
    await run('wave', { wave: { fft: 16384, avg: 2 } });                              // square and triangle
    await run('wave', { wave: { shape: 'Triangle' } }, true);
    await settings({ wave: { shape: 'Square' } });
    await bench2({ dut: 'device', device: 'Demo amplifier', load: 8 });              // output impedance (Continue for the swap), then input
    await run('zout', { zout: { load2: 4, pts: '1', fft: 8192 } });
    await confirmHookup();
    await run('zout', { zout: { side: 'Input', rs: 22000 } }, true);
    await settings({ zout: { side: 'Output' } });
    await bench2({ load: 0, dut: 'none' });
    await run('thd');                                                                // the overlay on the spectrum
    await bench2({ dut: 'device', device: 'Demo amplifier', load: 8 });              // a recipe of your own into two loads
    if (all) {
      const mine = await QA.post('/api/v1/recipes', { name: 'Self-test, two loads', about: 'Made by the self-test.', before: 'Set the volume where it will be used.', steps: [
        { meas: 'thd', name: 'Distortion into 4 Ω', load: 4 }, { meas: 'noise', name: 'Noise, the 4 Ω on' },
        { meas: 'thd', name: 'Distortion into 8 Ω', load: 8 }, { meas: 'noise', name: 'Noise, the 8 Ω on' }] });
      runs.push((await finished(await QA.post('/api/v1/recipes/' + mine.id + '/run', { show: false }))).runIds);
      await QA.del('/api/v1/recipes/' + mine.id);
    }
    await bench2({ load: 0, dut: 'none' });
    runs.push((await finished(await QA.post('/api/v1/sequence', { measurements: ['thd', 'noise'], show: false }))).runIds);   // the last of both
    const made = runs.reduce((n, ids) => n + ids.length, 0) + (all ? 1 : 0);          // (and the run saved from live)
    const want = all ? 36 : oldest ? 16 : 15;
    if (made !== want) throw new Error(made + ' runs made, not the sequence’s ' + want);
    await told(made, runs);
    return made + (all ? ' runs' : oldest ? ' runs, the oldest and the last of each page' : ' runs, the last of each page');
  }
  // The window told of the project's runs, `made` of them, the last of `runs` (lists of run ids) among them
  async function told(made, runs) {
    const last = runs[runs.length - 1][runs[runs.length - 1].length - 1];
    await until('the window told of them all', () => QA.S.server.session.runs >= made && QA.S.server.runs.some((r) => r.id === last));
  }
  // The runs the sequence makes after every view and before every page's readings, as a script would make them, in its
  // order and with its settings: a Level & distortion within 1 dB of clipping (marked suspect), three noise readings
  // started from outside, the search for maximum output under a +6 dBV ceiling, Level & distortion twice with the tone
  // kept between them, Analyzer baseline (its baseline kept), a noise reading against that baseline, and a copy of the
  // quick recipe that asks first and notes what it is told: its Level & distortion, then its response, a log sweep with
  // the page's settings. The last of these are the last runs of their pages when every page's readings are read (the
  // baseline's tiles on Level & distortion and Noise & hum, a log sweep's on the response). Left out: the run imported as
  // a copy, and the readings by hand, which a later step deletes.
  async function laterRuns() {
    const runs = [], before = QA.S.server.session.runs;
    const run = async (meas) => { runs.push((await finished(await QA.post('/api/v1/run', { measurement: meas, show: false }))).runIds); };
    const thd = { level: QA.settings().thd.level, range: QA.settings().thd.range };
    await settings({ thd: { level: 0, range: 0 } });                                 // 0 dBV on the 0 dBV range: near clipping
    await run('thd');
    await settings({ thd });
    for (let k = 0; k < 3; k++) await run('noise');                                  // started from outside
    const was = { ceiling: QA.settings().session.ceiling, top: QA.settings().maxout.top, startLevel: QA.settings().maxout.startLevel };
    await settings({ session: { ceiling: 6 } });                                     // a raised ceiling, the search up to it
    await settings({ maxout: { startLevel: -6, top: 12 } });
    await confirmHookup();
    await run('maxout');
    await settings({ session: { ceiling: was.ceiling } });
    await settings({ maxout: { top: was.top, startLevel: was.startLevel } });
    await confirmHookup();
    await run('thd');                                                                // the tone kept between runs
    await run('thd');
    runs.push(await baseline());                                                     // Analyzer baseline
    await settings({ noise: { floors: 'Off' } });                                    // a noise reading against the baseline
    await run('noise');
    const groups = QA.S.schema.groups.fr, never = QA.S.schema.steps.notInSteps.fr, fr = {};      // the recipe copy: its response takes the page's settings, but for what only the project states
    Object.keys(QA.settings().fr).forEach((k) => { if (never.indexOf(k) < 0 && groups[k] && (groups[k].kind === 'run' || groups[k].kind === 'analysis')) fr[k] = QA.settings().fr[k]; });
    const mine = await QA.post('/api/v1/recipes', { name: 'Self-test sequence', about: 'Made by the self-test.', steps: [
      { meas: 'thd', name: 'Level and distortion', ask: 'Is the self-test ready?', note: 'Bias, mA', limit: -60 },
      { meas: 'fr', name: 'Response', settings: { fr } }] });
    const j = await finished(await QA.post('/api/v1/recipes/' + mine.id + '/run', { show: false }), '42');
    runs.push(j.runIds);
    await QA.del('/api/v1/recipes/' + mine.id);
    await confirmHookup();                                                           // (withdrawn after it asked)
    const made = runs.reduce((n, ids) => n + ids.length, 0);
    await told(before + made, runs);
    return made + ' after them, the Analyzer baseline sequence’s among them';
  }
  // Every page with a run opened in turn, its run on show in the window (as the steps that made them would leave them)
  async function onShowEverywhere() {
    const pages = QA.MEAS.filter((p) => QA.S.server.current[p]), want = QA.MEAS.filter((p) => p !== 'cmrr' && QA.DAC_ONLY.indexOf(p) < 0);   // (all but common-mode rejection and the DAC's own)
    if (pages.join() !== want.join()) throw new Error('runs on ' + pages.join(', ') + ': not every page the sequence measures');
    for (const p of pages) {
      await nav(p);
      await until(p + ' results on show', () => { const r = QA.S.results[p]; return r && r.results && r.runId === QA.S.server.current[p]; });
    }
    return pages.length + ' pages with a run';
  }

  // Each shard: its setup (what it is, then what it does; none for the shard that starts as the sequence does) and its
  // steps, in the sequence's order. Built once the window is ready (the page steps follow QA.MEAS).
  function shards() {
    const pagesOf = ['session', 'analyzer', 'signal'].concat(QA.MEAS).map((p) => 'page ' + p);
    return {
      start: { setup: null, steps: [
        'the list of names loaded (app/ui/terms.json): choices and hints are taken from it',
        'what are you testing: every sequence in a pulldown on the welcome screen',
        'a new project from the welcome screen',
        'connect (demo)',
        ...pagesOf,
        'Level & distortion, once, through the hookup sheet',
        'the spectrum on a linear frequency axis, and back',
        'the harmonics as bars over their table',
        'a harmonic marker and its card',
        'a note on the graph, a PNG of it, then delete the note',
        'zoom the graph by a drag, then Back',
        'the cursor snaps to a peak; two pins and the difference between them',
        'an analysis setting changed: its row in the settings column, the count at the top, its own Undo',
        'settings changed for the next run: their rows, the count, Undo all puts back each of them',
        'waveform view',
        'a limit on another reading: added, failed by asking for gain, marginal, removed',
        'a diagnostics bundle',
        'Noise & hum, once, averaged',
        'Frequency response, log sweep, all three views',
        'an LTspice simulation over the response: import, show, hide, delete',
        'Frequency response, stepped',
        'Frequency response, noise',
      ] },
      live: { setup: ['a project, the demo, the hookup, a noise reading and a response on show, then Level & distortion at the sequence’s FFT size',
                      async () => { await bench(); await settings({ thd: { fft: 32768 } }); await made('noise'); await made('fr'); await nav('thd'); }], steps: [
        'live, Save, Stop',
        'Noise & hum live, then Stop: the readings and the graph stay, said stopped and not saved, and Save adds them to the run history',
        'a measurement in progress: the graph of the run before is put away, this measurement’s own progress in its place; cancelled, it is back',
      ] },
      progress: { setup: ['a project, the demo, the hookup, the stepped sweep’s quick settings',
                          async () => { await bench(); await settings({ tvf: { pts: '1', fft: 8192, settle: null } }); }], steps: [
        'a sweep draws itself as it runs: the curve grows point by point, then the finished result takes its place',
        'nothing to tick: Run runs the page; several measurements started from outside run as one job, and a report of them',
      ] },
      sweeps: { setup: ['a project, the demo, the hookup', bench], steps: [
        'stepped frequency sweep',
        'the graph’s ranges typed: Axes, four fields, Apply; Back and Reset undo it as they do a drag',
        'stepped level sweep',
        'the level set at the output: volts, a level sweep in volts, watts refused without a load',
        'impedance: the jig on the Project page, unbalanced, a sweep',
        'crosstalk sweep: each channel alone',
        'repeat: the square wave again and again, Stop saves the last pass',
        'signal generator: a square wave for two seconds, then what came back',
        'overload recovery: a burst with a quieter tone after it, read on a loopback',
        'switching transients: the demo thumps while the app listens',
        'frequency sweep from an outside source: the panels listen instead of play, and say when a test file’s tones are too short',
        'wow & flutter: the analyzer’s own tone, swung ±0.1 % at 4 Hz, read back',
        'readings over time: a tone logged for three seconds',
      ] },
      more: { setup: ['a project, the demo, the hookup', bench], steps: [
        'an attenuator after the outputs: typed on the Signal path page, levels stay the device’s, the hookup asked again, a run reads the device',
        'maximum output: the search for 1 % THD+N',
        'intermodulation: SMPTE at one level, CCIF against level',
        'intermodulation: Three-tone at one level, its three tones and products marked',
        'square and triangle: a period, the edges, the readings',
        'an overlay on the square wave: an earlier run under the one on show',
        'output impedance: the load swap waits for Continue, then the hookup lapses',
        'an overlay on the spectrum',
        'an LTspice transient beside the measured harmonics: ticks on the spectrum, a column in the table',
        'a sequence of your own into two loads: it stops for each, the outputs off, and its card has a row for each step',
      ] },
      report: { setup: ['a project, the demo, the hookup, the runs the sequence has made by then, then Noise & hum on show',
                        async () => { await bench(); const n = await sequenceRuns(true); await nav('noise'); await resultsFor('noise', QA.S.server.current.noise); return n; }], steps: [
        'the report builder: every run, black and white, with the log',
        'Explain, the guide and a topic',
        'the graph taller by its handle, then filling the window, then as it was',
        'theme: light, auto, dark again; a date form; a panel folded and back',
      ] },
      views: { setup: ['a project, the demo, the hookup, the last run the sequence has made of each page by then, on show',
                       async () => { await bench(); return (await sequenceRuns(false)) + ', ' + (await onShowEverywhere()); }], steps: [
        'every view of every page with a run draws, or says what it needs',
      ] },
      recipes: { setup: ['a project, the demo, the hookup, a response on show', async () => { await bench(); await made('fr'); }], steps: [
        'sequences: a built-in one run through, a copy changed and run with a question and a note, and deleted',
        'the Test sequences table: a step’s tick, the step that uses its result turned off with it and Undo, each status a word',
        'the bench’s parts: a load with its rating saved, chosen, and a level beyond it refused',
        'readings by hand: three typed and read, the balance, the table, and Finish ends it',
        'a limit curve made by hand: from the run on show, a point changed until it fails, saved, removed',
      ] },
      // (by then the sequence has run Analyzer baseline and kept its baseline, then a noise reading and a recipe's
      // response after it: the tiles against the baseline, and a log sweep's, are among every page's readings)
      readings: { setup: ['a project, the demo, the hookup, its oldest run and the last the sequence has made of each page by every view, then the runs after it to every page’s readings, the Analyzer baseline sequence’s and its baseline among them, on show',
                          async () => { await bench(); const n = await sequenceRuns(false, true); return n + ', ' + (await laterRuns()) + ', ' + (await onShowEverywhere()); }], steps: [
        'more than 60 runs: every one still within reach (the strip, the report, the export)',
        ANALOGUE_TITLE,
        'every page’s readings, all of them, at the narrowest a tile gets: nothing cut off, every figure a number or a dash',
      ] },
      files: { setup: ['a project, the demo, the hookup, a noise reading, then Level & distortion at the sequence’s FFT size on show',
                       async () => { await bench(); await made('noise'); await settings({ thd: { fft: 32768 } }); await made('thd'); }], steps: [
        'save a copy, close, open again from the recent list',
        'the sequence editor from the welcome screen, no project open: a copy of a built-in sequence changed and saved',
        'the overwrite prompt: change the name, or overwrite it',
        'a built-in sequence’s name refused: read-only, change the name',
        'export a sequence to a file and import it again: its name is taken, so the sequence editor asks',
        'a level chosen on the Test sequences page: the steps’ names follow it, and the project saves it',
        'the self-test’s sequences deleted: the lists no longer have them',
        'the analyzer’s own figures from the welcome screen: the card, the sheet, a choice at the prompt, the ending and its readout',
        'all project settings: exported to a file, imported again, the device’s details left alone',
        'a setup saved under a name, a setting changed, the setup applied, then deleted',
        'runs out to a file and back in as copies',
        'a run’s recording as a WAV file; a run with nothing to spare is marked suspect',
        'a run started from outside: the window goes to it, or stays when told to',
        '384 kHz capture: greyed out until this analyzer’s own check has passed, saying why, and refused if asked for',
        '384 kHz capture: its check with nothing playing runs from the Analyzer page; once offered it listens to 192 kHz, refuses to play, and goes back',
        'a raised ceiling: on the Project page, asked about in the hookup check, where the search for maximum output stops',
        'the tone kept between runs: the output light stops it, and so does its setting',
      ] },
      // (by then the sequence has made several Level & distortion runs, the newest on show, and its last stepped sweep
      // took six steps to the octave: the menu bar's Older, and a long steps table to sort)
      window: { setup: ['a project, the demo, the hookup, a stepped sweep of six steps to the octave, then Level & distortion twice, the newer on show',
                        async () => {
                          await bench();
                          await settings({ tvf: { pts: '6', fft: 8192, settle: null } });
                          await made('tvf');
                          await settings({ tvf: { pts: '1' } });
                          await made('thd');
                          await made('thd');
                        }], steps: [
        'undo and redo of settings; Reset card as one step',
        'what the menu bar is told: the commands that would do nothing, and those in force',
        'typing: 2k, 100 mV and 0 dBu understood; a value refused stays, marked, with its reason',
        'the Guide: searched, browsed, the tutorial and the glossary',
        'the list: Find narrows it by name and by setting; a sequence opens from it',
        'Check: the hookup drawn and confirmed without running anything',
        'the hookup drawn at 300, 380, 640 and 900 px and in the guide: every word 11 px or more, nothing cut',
        'the four arrangements: settings on the right, on the left, above, and the graph first',
        'tiles: one hidden, remembered, and all back',
        'the steps table sorted by a heading, and back',
        'a run analysed again while its recording is read: the state, another page and back answer at once, the page says so in place',
        'runs switched quickly: everything under the run line is the run it names, or nothing',
        'a name for a run: on its card, in the title, and off again',
        'a note on a run, delete it, Undo, delete, restore from the trash, empty it',
      ] },
      // A DAC's runs are analysed at length (about half a minute each for the check and Level & distortion): the check and
      // Level & distortion in one shard, the DAC's pages of its own in another, after a check of their own
      dac: { setup: ['a project, the demo, a simulated DAC as the source with quick checks, its hookup confirmed',
                     async () => { await bench(); await settings({ dac: DAC_QUICK.dac }); await until('the DAC as the source', () => QA.settings().dac.source === DAC_QUICK.dac.source); await confirmHookup(); }], steps: [
        'DAC: device and path, checked on a simulated DAC through its hookup sheet: its verdict line and summary table first, a row a check in its result word, the cards with the maximum input level and the output there, every view drawn',
        'Level & distortion played from the DAC: each card with its stimulus and standing in words, every tone and view drawn',
        'Intermodulation played from the DAC: Three-tone spectrum with its three tones marked, each pair’s spectrum with its two tones',
        READ_AT_TITLE,
      ] },
      dacmore: { setup: ['a project, the demo, a simulated DAC as the source with quick checks, its hookup confirmed, the DAC checked',
                         async () => {
                           await bench();
                           await settings({ dac: DAC_QUICK.dac });
                           await until('the DAC as the source', () => QA.settings().dac.source === DAC_QUICK.dac.source);
                           await confirmHookup();
                           await finished(await QA.post('/api/v1/run', { measurement: 'dac', show: false }));
                         }], steps: [
        'Noise modulation from the DAC, quick: its cards and checks readable, every view of its result drawn',
        'Out-of-band tests from the DAC, quick: its cards and checks readable, every view of its result drawn',
        'Low-level signals from the DAC, quick: its cards and checks readable, every view of its result drawn',
        'J-test & jitter from the DAC, quick: its cards and checks readable, every view drawn, then the analyzer’s outputs the source again',
      ] },
      dacfile: { setup: ['a project, the demo, test files that this computer plays as the source with quick checks, its hookup confirmed, the DAC checked',
                         async () => { await bench(); await dacByFile(); }], steps: [
        'Impulse & step response from a test file, quick: its cards and checks readable, every view of its result drawn',
      ] },
    };
  }

  // A list of steps, in order: the first that fails ends it
  async function runAll(list) {
    for (const [name, fn] of list) await step(name, fn);
  }
  // One shard: its setup (a step of its own, named "set up: ..."), then its steps
  async function runShard(name) {
    const sh = shards()[name], byName = new Map(demoSteps());
    if (!sh) {
      await step('set up: the shard “' + name + '”', async () => { throw new Error('no shard of that name; the shards are ' + Object.keys(shards()).join(', ')); });
      return;
    }
    if (sh.setup) await step('set up: ' + sh.setup[0], sh.setup[1]);
    await runAll(sh.steps.map((n) => [n, byName.get(n)]));
  }

  async function main() {
    await until('the window', () => QA.ready && QA.S.server && QA.S.schema, 20000);
    let ok = true;
    try {
      if (mode === 'hw') await runAll(hwSteps());
      else if (shardName) await runShard(shardName);
      else await runAll(demoSteps());
    } catch (e) { ok = false; }
    ok = ok && steps.every((s) => s.ok) && QA.errors.length === 0;
    const report = { mode, done: true, ok, steps, errors: QA.errors.slice(0, 50), visibility: document.visibilityState, userAgent: navigator.userAgent };
    try { await QA.post('/api/v1/selftest', report); } catch (e) { console.error(e); }
    window.QA_SELFTEST = report;
  }
  if (mode === 'table') {            // what the sequence and the shards hold, for the test suite (tests/test_window_js.py)
    const sh = shards();
    window.QA_SELFTEST_TABLE = { demo: demoSteps().map((s) => s[0]), hw: hwSteps().map((s) => s[0]), onceButton, dacQuick: DAC_QUICK,
                                 shards: Object.keys(sh).map((k) => ({ name: k, setup: sh[k].setup ? sh[k].setup[0] : null, steps: sh[k].steps })) };
    return;
  }
  heartbeat();
  progress();
  if (document.readyState === 'complete') main(); else window.addEventListener('load', () => { main(); });
})();
