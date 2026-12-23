// The words guard's reader (tests/test_window_words.py): run in the window, in a rendering browser, it opens each state
// it is given and gathers every string the window draws there: each run of text in the page (the settings column with
// every panel opened, the run's line, flags, notices and their evidence, cards and each card's Detail, the checks and
// each check's evidence, "Every reading", the steps, the graph's views with their legends, axes and captions, the
// cursor's readout and a marker's details, the history strip, banners), every string the graph draws on its canvas
// (by a hook on the canvas's text calls, never by reading pixels), and every hover line, label and placeholder. Each
// string is kept with every place it stands, each judged there. It reads what is there, never changes what a run holds,
// and says what QA.unreadable finds at each of the sizes asked (the window laid out as one that wide, as the self-test
// does). What it could not open or read it says by name (`missing`): nothing is passed over in silence.
//
// What it leaves out, by design: of a checks-by-tone or by-step table, the first cell of each row and of each column
// is opened (every check and every tone or step is so opened once; the other cells' reasons are the same words with
// another figure); of the graph, the cursor at the middle of its axis and the first marker of each view.
//
// GUARD(plan) -> [{page, state, texts: [[t, [[kind, place], ..]], ..], attrs: [[t, [[attr, typed, place], ..]], ..],
//                  names: [{kind, text, key}, ..], visible, unreadable: {"1440x900": [..], ...}, missing: [..], opened: {...}}]
//   plan: {states: [{page, state, run?: id, prompt?: {...}, views?: bool, ui?: 'guide'|'report'|'trash'|'creator'|
//          'curve'|'progress'|'live', plant?: {where: 'hover'|'canvas', text}}], sizes: [[w, h], ...]}
window.GUARD = async function (plan) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // the window still: nothing it asked for still to come, no draw on its way, the page the same two frames running
  // (tests/settle.js, put in the page by tests/browser_drive.mjs); 60 ms where it is not there
  // (ms: the fixed sleep it replaces, kept while a measurement runs and where the wait is not there)
  const still = (ms) => (window.__settle ? window.__settle(0, ms) : sleep(ms));
  const frame = async (ms) => { QA.renderNow && QA.renderNow(); await still(ms || 60); QA.renderNow && QA.renderNow(); };
  const $ = (s) => document.querySelector(s), $$ = (s) => Array.prototype.slice.call(document.querySelectorAll(s));
  const until = async (fn, ms) => { const end = Date.now() + (ms || 15000); for (;;) { let v = null; try { v = fn(); } catch (e) { v = null; } if (v) return v; if (Date.now() > end) return null; await sleep(80); } };
  // the window holding the server's latest state (a page opened or a run opened sends the state again, a moment later:
  // read before it arrives, a stop drawn into the window would be drawn over by it)
  const synced = async () => { const st = await QA.api('GET', '/api/v1/state').catch(() => null); if (st) { await until(() => QA.S.server && QA.S.server.rev >= st.rev, 8000); await frame(); } };
  const nav = async (page) => {
    if (QA.page() !== page) { const b = $('#nav [data-act=nav][data-page="' + page + '"]'); if (b) b.click(); else await QA.api('POST', '/api/v1/window', { command: 'page', args: { page } }).catch(() => null); }
    return until(() => QA.page() === page, 8000);
  };
  // every string the graph draws on its canvas, as it draws it (a hook on the text calls; the drawing is unchanged)
  if (!window.__guardCanvas && window.CanvasRenderingContext2D) {
    const C = CanvasRenderingContext2D.prototype;
    ['fillText', 'strokeText'].forEach((fn) => { const o = C[fn]; C[fn] = function (t) { if (window.__guardDrawn) window.__guardDrawn.add(String(t)); return o.apply(this, arguments); }; });
    window.__guardCanvas = true;
  }
  window.__guardDrawn = new Set();
  // where a string stands: the nearest box the window names (its id), and the part of the page that holds it
  const PLACES = ['.pc', '.notice', '.checks', '.cs-summary', '.ck-ev', 'section.detail', '.fcard', '.banner', '.panel', '.tile', '.legend', '.cursor-tip', '.mcard', '.caption', '.run-line', '.flags', '.recipe-card', '.dialog', '.card', '.topic', '.trash', '.creator'];
  const place = (el) => {
    const id = el.closest('[id]'), k = PLACES.find((c) => el.closest(c));
    return (id ? '#' + id.id : '') + (k ? ' ' + k : '') + ' ' + el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : '');
  };
  // (an element just after a figure or a field, its own words a unit: "+8.62" then "dB")
  const afterFigure = (el) => { if (el.previousElementSibling && /^(?:INPUT|SELECT)$/.test(el.previousElementSibling.tagName)) return true;      // (a unit beside a field)
    let p = el.previousSibling; while (p && !(p.textContent || '').trim()) p = p.previousSibling; if (!p && el.parentElement) { p = el.parentElement.previousSibling; while (p && !(p.textContent || '').trim()) p = p.previousSibling; } return !!p && /\d%?$/.test((p.textContent || '').trim()); };
  const kindOf = (el) => (el.closest('.fnote, .note-text, [data-typed], .fname, #noteInput, .proj-name') ? 'typed'
    : el.closest('svg') ? 'graph' : el.closest('#panels, .field, .unit, .seg, .panel button, button') ? 'panel'
    // (a table's cell of words is prose; one of figures, a card's figure and a unit set beside a table or a figure, a cell)
    : el.closest('td.w, td.nt') ? 'text'
    // (a unit set just after its figure, in a span of its own)
    : afterFigure(el) ? 'cell' : el.closest('td, th, .table-row, .table-head, .tfig, .tval, .tunit, .pc-name-end, [class*="unit"]') ? 'cell' : 'text');
  // every name the window shows in this state, by what it is, for the list of names (tests/terms_check.py, the names test):
  // each setting's label, card, column head, settings panel's title, choice, page in the menu, the run's results, checks
  // and views as its presentation gives them, the graph's title as drawn (a title built from parts, whole) and the views
  // it offers. (The same reading as the names test's of each page's saved state, test_window_words.py, in every state.)
  // (what a person typed stands in a name as "{typed}": a by-hand log's sweep variable heads its column and names its
  // graph's axis, and is no name of the program's; a column that holds a run's number and time names that run, no name)
  const typedOn = () => {
    const pg = QA.page(), r = (QA.S.results || {})[pg], res = r && r.results, w = res && res.hand && res.hand.what ? String(res.hand.what) : '';
    return w ? [w, w.charAt(0).toLowerCase() + w.slice(1)] : [];
  };
  const named = (got) => {
    const typed = typedOn();
    const add = (kind, text, key) => {
      let t = String(text || '').replace(/\s+/g, ' ').trim(); if (!t) return;
      typed.forEach((w) => { if (w && t.indexOf(w) >= 0) t = t.split(w).join('{typed}'); });
      if (t === '{typed}' || (kind === 'column' && /\br\d{4}\b/.test(t))) return;
      const k = kind + '\u0001' + t + '\u0001' + (key || '');
      if (!got.nameSeen[k]) { got.nameSeen[k] = 1; got.names.push({ kind, text: t, key: key || '' }); }
    };
    $$('#panels .row > .row-label').forEach((l) => { const sp = l.querySelector('span'); if (sp) add('setting', sp.textContent); });
    $$('#tiles .tile-head').forEach((h) => { if (h.closest('.pc')) return; const sp = h.querySelector('span'); if (sp) add('result', sp.textContent); });
    $$('.table-head > *').forEach((c) => { const k = c.cloneNode(true); k.querySelectorAll('.sort-mark').forEach((x) => x.remove()); add('column', k.textContent); });
    $$('#panels .panel-head .panel-fold > b').forEach((b) => add('panel', b.textContent));
    // (since 0.35.0) the characterisation card's and its sheet's choosers of buttons by their names, and a name the
    // window marks with what it is (data-term). Over the whole window a radiogroup's name also finds the DAC pages'
    // "Tone" (present.js, the tone shown), not on the list as a setting and left for the owner's decision
    $$('.char-card [role="radiogroup"][aria-label], .char-wrap [role="radiogroup"][aria-label], .char-dialog [role="radiogroup"][aria-label]').forEach((g) => add('setting', g.getAttribute('aria-label')));
    $$('[data-term]').forEach((e) => add(e.getAttribute('data-term'), e.textContent));
    $$('#panels .row .segs > button[data-v], #panels .row select[data-set] > option, #panels .row select[data-set] > optgroup > option').forEach((o) => {
      const v = o.getAttribute('data-v') !== null ? o.getAttribute('data-v') : o.value, t = o.textContent.trim();
      if (!t || /^[-−+]?[\d.]+$/.test(v) || (/\d/.test(t) && /^[-−+]?[\d.]/.test(t))) return;
      const sel = o.closest('select');
      add('choice', t, (o.getAttribute('data-set') || (sel && sel.getAttribute('data-set')) || '') + ' ' + v);
    });
    $$('#nav .nav-item[data-page]:not([data-page="session"])').forEach((b) => {
      if (b.closest('.nav-subs')) return;
      const h = b.querySelector('.grow > b'); if (h && h.firstChild && h.firstChild.nodeType === 3) add('menu', h.firstChild.nodeValue);
    });
    const pg = QA.page(), r = (QA.S.results || {})[pg], p = r && r.present;
    if (p && p.measurement === pg) {
      (p.figures || []).forEach((f) => add('result', f.name));
      (p.checks || []).forEach((c) => add('check', c.name));
      (p.views || []).forEach((v) => add('view', v.name));
    }
    // (the graph's title as its model gives it: none while a measurement runs, the title's place then saying so)
    if (QA.graph && QA.graph.model && QA.graph.model()) $$('#main .graph-title').forEach((b) => add('graph', b.textContent));
    $$('#main [role="tablist"][aria-label="Graph"] > button, #main select[aria-label="Graph shows"] > option').forEach((b) => {
      const t = b.textContent.trim(), set = b.getAttribute('data-set') || (b.closest('select') && b.closest('select').getAttribute('data-set'));
      if (set) add('choice', t, set + ' ' + (b.getAttribute('data-v') !== null ? b.getAttribute('data-v') : b.value)); else add('view', t);
    });
  };
  // (each place a string stands, once: an exempt place never stands for another)
  const keep = (map, t, ctx) => { const xs = map[t] || (map[t] = []); const k = JSON.stringify(ctx); if (!xs.some((x) => JSON.stringify(x) === k)) xs.push(ctx); };
  // a run of text as drawn: its line breaks and tabs one space, a doubled space within a line kept (so it is seen)
  const asDrawn = (s) => s.replace(/[ \t]*[\n\r]+[ \t]*/g, ' ').replace(/\t/g, ' ').trim();
  const gather = (got, withGuide) => {
    named(got);
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      const el = n.parentElement;
      if (!el || el.closest('script, style, template, .sr') || (!withGuide && el.closest('#guide'))) continue;
      const t = asDrawn(n.nodeValue);
      if (t) keep(got.texts, t, [kindOf(el), place(el)]);
    }
    $$('[title], [aria-label], [data-tip], [placeholder], [aria-description]').forEach((x) => {
      if (!withGuide && x.closest('#guide')) return;
      ['title', 'aria-label', 'data-tip', 'placeholder', 'aria-description'].forEach((a) => { const t = x.getAttribute(a); if (t !== null) keep(got.attrs, t, [a, x.closest('.fnote, .fname, [data-typed]') ? 'typed' : '', place(x)]); });
    });
    // (and an element's words whole, where they run over several of its parts: "−1 dBFS" in a span of its own and
    // " dBFS" after it read as one, so a unit said twice across them is seen)
    $$('th, td, li, p, dt, dd, h1, h2, h3, b, .ntext, .pc-name, .run-line, .banner').forEach((x) => {
      if ((!withGuide && x.closest('#guide')) || !x.children.length || x.querySelector('table, ul, ol, p, div')) return;
      if ([x].concat(Array.prototype.slice.call(x.querySelectorAll('*'))).some((e) => /flex|grid/.test(getComputedStyle(e).display))) return;      // (its parts laid out apart, with gaps that are no words)
      const t = asDrawn(x.innerText || '');          // (as laid out: a part on a line of its own is apart)
      if (t && t.length <= 400) keep(got.texts, t, [kindOf(x), place(x)]);
    });
    // the options of every chooser that is a <select>: each choice's words, as the list shows them
    $$('select option').forEach((o) => { if (withGuide || !o.closest('#guide')) { const t = asDrawn(o.textContent || ''); if (t) keep(got.texts, t, ['text', place(o.parentElement)]); } });
    // what the graph drew on its canvas since the last look
    window.__guardDrawn.forEach((t) => { const s = asDrawn(t); if (s) keep(got.texts, s, ['graph', '#graph canvas']); });
    window.__guardDrawn.clear();
    // an element that names itself by nothing: a button, a heading of a table, a label with no words and no name
    $$('button, th, .row-label, .pc-name, .legend, label').forEach((x) => {
      if ((!withGuide && x.closest('#guide')) || !x.getBoundingClientRect().width) return;
      const t = (x.textContent || '').replace(/\s+/g, ' ').trim(), named = x.getAttribute('aria-label') || x.getAttribute('title') || x.getAttribute('data-tip');
      if (!t && !named && !x.querySelector('svg, canvas, img, input, select') && x.tagName !== 'TH') got.empty.push(x.tagName.toLowerCase() + '.' + String(x.className || '').split(' ')[0]);
    });
  };
  const click = async (el) => { if (el) { el.click(); await frame(); } };
  const opens = (el) => el && el.getAttribute('aria-expanded') !== 'true';
  // a fold opened and seen open, else said by name
  const openFold = async (got, sel, what) => {
    const b = $(sel);
    if (!b) return false;
    if (opens(b)) await click(b);
    const ok = await until(() => { const x = $(sel); return x && x.getAttribute('aria-expanded') === 'true'; }, 3000);
    if (!ok) got.missing.push(what + ' did not open');
    return !!ok;
  };
  // the window laid out as one `w` wide (CSS zoom scales its layout to it), QA.unreadable asked there
  const atSizes = (got, label) => {
    const root = document.documentElement, was = root.style.zoom;
    try {
      for (const [w, h] of plan.sizes) {
        root.style.zoom = String(window.innerWidth / w);
        QA.render(); QA.renderNow && QA.renderNow();
        QA.scrollCues && QA.scrollCues();             // (a wide table's rows as wide as what they hold, as after a layout)
        const k = w + 'x' + h;
        (got.unreadable[k] = got.unreadable[k] || []).push(...QA.unreadable().map((x) => label + ': ' + x));
      }
    } finally { root.style.zoom = was; QA.render(); QA.renderNow && QA.renderNow(); }
  };
  const plant = async (st) => {
    if (!st.plant) return;
    // (a hover line in a title: the one attribute that alone carries it)
    if (st.plant.where === 'title') { const b = Array.prototype.find.call(document.querySelectorAll('#tiles [title]'), (x) => !x.hasAttribute('data-tip')); if (b) b.setAttribute('title', st.plant.text); }
  };
  // a stop at the bench or a recipe's progress as the window draws it (a job with this prompt or progress), then put back
  const asJob = async (got, st, job) => {
    const was = QA.S.server.job;
    QA.S.server.job = job;
    QA.render(); await frame();
    gather(got); atSizes(got, st.prompt ? 'prompt' : 'progress');
    got.visible = ($('#banners') || document.body).innerText;
    if (!got.visible.trim()) got.missing.push('nothing drawn for it');
    QA.S.server.job = was; QA.render(); await frame();
  };
  const ui = {
    // a run's results asked for and not yet come (the window's request for them held, tests/settle.js): the page says
    // the run is being read, in its title and its tiles; then let go and the run drawn
    resultsread: async (got, st) => {
      if (!window.__hold) { got.missing.push('no way to hold the window’s request for the results'); return; }
      window.__hold(new RegExp('/api/v1/results/' + st.page + '(\\?|$)'));
      let let_go = 0;
      try {
        await QA.api('POST', '/api/v1/runs/' + st.other + '/open', {});
        if (!(await until(() => /being read/.test(document.body.innerText), 8000))) got.missing.push('the run ' + st.other + ' was never said to be being read');
        // (the hold caught the window's request for the results: else the words read were not the ones while it waits)
        if (!(await until(() => window.__settleState().held > 0, 8000))) got.missing.push('no request for the results was held');
        await frame();
        gather(got); atSizes(got, 'its results being read');
        got.visible = document.body.innerText;
      } finally { let_go = window.__release(); }
      // (and let go, it went through: the run's results arrived)
      if (!let_go) got.missing.push('nothing was let go');
      if (!(await until(() => QA.S.results[st.page] && QA.S.results[st.page].runId === st.other, 20000))) got.missing.push('the results held never arrived once let go');
      await frame();
    },
    // the words drawn while a DAC tone's raw capture is read: the window's state is SET to say that read is at work for
    // the run on show (as asJob says a job), the graph drawn so, then put back. It checks those words only, never that
    // the program starts the read (a start that broke would not be seen here)
    rawread: async (got, st) => {
      const b = $('#graph [data-act="present-view"][data-v="spectrum"], #graph [data-act="dac-view"][data-v="spectrum"]');
      if (b && !b.classList.contains('on')) { await click(b); await until(() => { const x = $('#graph [data-v="spectrum"].on'); return !b.isConnected || x; }, 5000); }
      const was = QA.S.server.reading;
      QA.S.server.reading = (was || []).concat([{ page: st.page, for: 'spectrum', run: st.run, state: 'reading' }]);
      try {
        QA.graph && QA.graph.invalidate && QA.graph.invalidate(); QA.render(); await frame();
        if (!QA.readingOf(st.page, 'spectrum')) got.missing.push('the raw capture was never being read');
        gather(got); atSizes(got, 'its raw capture being read');
        got.visible = ($('#main') || document.body).innerText;
      } finally {
        QA.S.server.reading = was; QA.graph && QA.graph.invalidate && QA.graph.invalidate(); QA.render(); await frame();
      }
    },
    // an earlier run laid over the graph: the legend, the caption and the runs side by side, read as opened
    overlay: async (got) => { gather(got); atSizes(got, 'an earlier run laid on'); got.visible = ($('#main') || document.body).innerText; },
    // the Guide open on the page's own topic and on its list of topics: its own words, as it draws them
    guide: async (got) => {
      const i = $('#main .info[data-topic]') || $('.info[data-topic]');
      if (!i) { got.missing.push('no (i) to open the Guide from'); return; }
      await click(i);
      if (!(await until(() => $('#infoPop:not(.hidden) .pop-more'), 5000))) { got.missing.push('the (i) opened no popover'); return; }
      gather(got, true); atSizes(got, 'the (i)’s popover');
      await click($('#infoPop .pop-more'));
      if (!(await until(() => $('#guide') && $('#guide').innerText.trim().length > 40, 5000))) { got.missing.push('the Guide did not open'); return; }
      gather(got, true); atSizes(got, 'the Guide');
      const all = $('[data-act="guide-all"]'); if (all) { await click(all); gather(got, true); }
      const close = $('#guide [data-act="topic-close"]') || $('[data-act="guide"]'); if (close) await click(close);
      if (QA.S.ui.guide) { QA.S.ui.guide = false; QA.S.ui.topic = null; QA.render(); await frame(); }
    },
    report: async (got) => {
      if (!$('[data-act="report-open"]')) { got.missing.push('no Report… button'); return; }
      await click($('[data-act="report-open"]'));
      if (!(await until(() => $('.dialog, [role="dialog"]'), 5000))) { got.missing.push('the Report dialog did not open'); return; }
      await frame(360);
      gather(got); atSizes(got, 'the Report dialog');
      const x = $('.dialog [data-act$="close"], [role="dialog"] [data-act$="close"], .dialog [data-act$="cancel"], [role="dialog"] [data-act$="cancel"]'); if (x) await click(x);
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); await frame();
    },
    trash: async (got, st) => {
      // (a run of the page put in the trash, the last state read: the Trash then has one to show)
      if (!$('[data-act="trash-toggle"]')) {
        const r = (QA.S.server.runs || []).filter((x) => x.meas === st.page && x.id !== st.run).pop() || (QA.S.server.runs || []).filter((x) => x.id !== st.run).pop();
        if (r) await QA.api('DELETE', '/api/v1/runs/' + r.id).catch((e) => got.missing.push('trash: ' + e.message));
        await until(() => $('[data-act="trash-toggle"]'), 8000);
      }
      if (!$('[data-act="trash-toggle"]')) { got.missing.push('no Trash button (nothing in the trash)'); return; }
      await click($('[data-act="trash-toggle"]'));
      if (!(await until(() => $('[data-act="trash-restore"]'), 5000))) { got.missing.push('the Trash did not open'); return; }
      gather(got); atSizes(got, 'the Trash');
      await click($('[data-act="trash-toggle"]'));
    },
    creator: async (got) => {
      if (!$('[data-act="creator-open"]')) { got.missing.push('no way to the sequence editor'); return; }
      await click($('[data-act="creator-open"]'));
      if (!(await until(() => $('[data-act="creator-close"]'), 5000))) { got.missing.push('the sequence editor did not open'); return; }
      await frame(360);
      gather(got); atSizes(got, 'the sequence editor');
      for (const b of $$('[data-act="creator-step-open"]').slice(0, 2)) { await click(b); gather(got); }
      await click($('[data-act="creator-close"]'));
    },
    curve: async (got) => {
      // (the limits on, as the curve editor is offered only then; put back after)
      const was = QA.settings().limits.on;
      if (!was) { await QA.set('limits', 'on', true); await until(() => $('[data-act="curve-edit"]'), 8000); }
      const b = $('[data-act="curve-edit"]');
      if (!b) { got.missing.push('no way to the limit curve editor'); return; }
      await click(b);
      if (!(await until(() => QA.S.ui.curveEdit, 3000))) { got.missing.push('the limit curve editor did not open'); return; }
      await frame(360);
      gather(got); atSizes(got, 'the limit curve editor');
      QA.S.ui.curveEdit = null; QA.render(); await frame();
      if (!was) await QA.set('limits', 'on', false);
    },
    progress: async (got, st) => asJob(got, st, { id: 'jguard', kind: 'recipe', state: 'running', created: '2026-12-09T00:00:00', measurements: [st.page], runIds: [],
      progress: Object.assign({ measurement: st.page, index: 0, of: 3, k: 1, n: 3 }, { recipe: { name: 'DAC quick look', stepName: 'The DAC check', round: null, rounds: null, level: null } }) }),
    live: async (got, st) => {
      const h = await QA.api('GET', '/api/v1/hookup').catch(() => null);
      if (h && !h.confirmed) await QA.api('POST', '/api/v1/hookup/confirm', { key: h.key, checks: (h.checks || []).map(() => true), by: 'the words guard' }).catch((e) => got.missing.push('hookup: ' + e.message));
      const on = await QA.api('POST', '/api/v1/live/start', { measurement: st.page, show: true }).catch((e) => { got.missing.push('live: ' + e.message); return null; });
      if (!on) return;
      if (!(await until(() => QA.S.live && QA.S.live.measurement === st.page && QA.S.live.live, 15000))) got.missing.push('no live reading drawn');
      await sleep(800); await frame();
      gather(got); atSizes(got, 'live');
      await QA.api('POST', '/api/v1/live/stop', {}).catch(() => null);
      await until(() => QA.S.live && QA.S.live.stopped, 8000); await frame();
      gather(got); atSizes(got, 'live, stopped');
      await QA.api('POST', '/api/v1/hookup/revoke', {}).catch(() => null);
    },
  };
  const out = [];
  const ovSet = {};
  for (const st of plan.states) {
    const got = { page: st.page, state: st.state, texts: {}, attrs: {}, names: [], nameSeen: {}, empty: [], unreadable: {}, missing: [], visible: '', opened: { cells: 0, views: 0, cursor: 0, marker: 0, folds: 0 } };
    out.push(got);
    try {
      if (!(await nav(st.page))) { got.missing.push('the page never arrived'); continue; }
      if (st.run) {
        await QA.api('POST', '/api/v1/runs/' + st.run + '/open', {});
        const ok = await until(() => QA.page() === st.page && QA.S.results[st.page] && QA.S.results[st.page].runId === st.run && $('#tiles') && $('#tiles').innerHTML.length > 40, 20000);
        if (!ok) { got.missing.push('run ' + st.run + ' never drawn'); continue; }
      }
      // (an earlier run laid over the graph, and the runs side by side that it brings: read as the rest; taken off after)
      if (st.overlay || ovSet[st.page]) {
        await QA.api('PUT', '/api/v1/overlays/' + st.page, { runIds: st.overlay ? [st.overlay] : [] });
        ovSet[st.page] = !!st.overlay;
        if (st.overlay && !(await until(() => $('#compare .compare-table') && $('#graphHead [data-ov]') && $('#graphHead [data-ov]').dataset.ov !== 'fetching' && $('#graphHead [data-ov]').dataset.ov !== 'reading', 30000))) got.missing.push('the overlay ' + st.overlay + ' and the runs side by side never drawn');
      }
      // every panel of the settings column open, nothing folded
      QA.S.ui.folded = {};
      QA.render(); await frame();
      $$('#panels details').forEach((d) => { d.open = true; });
      await frame(310);
      await synced();
      if (st.prompt) {
        await asJob(got, st, { id: 'jguard', kind: st.prompt.kind || 'measure', state: 'waiting', created: '2026-12-09T00:00:00', prompt: st.prompt.prompt,
          progress: { measurement: st.page, index: 0, of: 1, k: 0, n: 1 }, measurements: [st.page], runIds: [] });
        continue;
      }
      if (st.ui) { await ui[st.ui](got, st); continue; }
      await plant(st);
      gather(got);
      atSizes(got, 'as opened');
      got.visible = ($('#main') || document.body).innerText;
      const P = QA.present && QA.present.of(st.page);
      if (P && st.run) {
        // the checks, each check's evidence in turn, each notice's evidence, every reading, the steps, each card's Detail
        if ($('[data-act="present-checks"]')) { if (await openFold(got, '[data-act="present-checks"]', 'the checks')) got.opened.folds++; }
        gather(got); atSizes(got, 'checks open');
        for (const id of $$('[data-act="present-check"]').map((b) => b.dataset.id).filter((x, i, a) => a.indexOf(x) === i)) {
          if (await openFold(got, '[data-act="present-check"][data-id="' + CSS.escape(id) + '"]', 'the evidence of the check ' + id)) got.opened.folds++;
          gather(got);
        }
        atSizes(got, 'a check’s evidence open');
        for (const id of $$('[data-act="present-notice"]').map((b) => b.dataset.id).filter((x, i, a) => a.indexOf(x) === i)) {
          if (await openFold(got, '[data-act="present-notice"][data-id="' + CSS.escape(id) + '"]', 'the evidence of the notice ' + id)) got.opened.folds++;
          gather(got);
        }
        // a cell of the checks by tone or by step: the first of each row and of each column (see the head of this file)
        const cells = $$('[data-act="present-cell"]').map((b) => [b.dataset.row, b.dataset.part]);
        const pick = cells.filter((c, i) => cells.findIndex((x) => x[0] === c[0]) === i || cells.findIndex((x) => x[1] === c[1]) === i);
        for (const [row, part] of pick) {
          const sel = '[data-act="present-cell"][data-row="' + CSS.escape(row) + '"][data-part="' + CSS.escape(part) + '"]';
          await click($(sel));
          if (!(await until(() => { const x = $(sel); return x && x.classList.contains('on'); }, 3000))) got.missing.push('the cell ' + row + ' · ' + part + ' did not open');
          else got.opened.cells++;
          gather(got);
        }
        if ($('[data-act="present-detail"][data-fig="*"]')) { if (await openFold(got, '[data-act="present-detail"][data-fig="*"]', 'Every reading')) got.opened.folds++; }
        gather(got); atSizes(got, 'every reading');
        if ($('[data-act="present-detail"][data-fig="#steps"]')) { if (await openFold(got, '[data-act="present-detail"][data-fig="#steps"]', 'the steps')) got.opened.folds++; gather(got); atSizes(got, 'the steps'); }
        for (const fig of $$('#tiles .pc [data-act="present-detail"]').map((b) => b.dataset.fig)) {
          if (await openFold(got, '#tiles .pc [data-act="present-detail"][data-fig="' + CSS.escape(fig) + '"]', 'the Detail of ' + fig)) got.opened.folds++;
          gather(got);
        }
        atSizes(got, 'a card’s Detail');
        // the more-on-this-row folds of every opened evidence
        for (const d of $$('details.ck-more, details.ck-stored')) { d.open = true; }
        await frame(); gather(got);
        if ($('[data-act="tiles-edit"]')) { await click($('[data-act="tiles-edit"]')); gather(got); await click($('[data-act="tiles-edit"]')); }
      }
      // the graph: each view it offers (the folded ones too, and a chooser that is a list), its legend, axes, caption and
      // what it draws on its canvas; the cursor's readout at the middle of its axis, and the first marker's details
      if (QA.isMeas(st.page) && st.views !== false) {
        if (opens($('[data-act="present-views-more"]'))) await click($('[data-act="present-views-more"]'));
        const views = $$('#graph [data-act="present-view"], #graph [data-act="dac-view"], #graph .seg[aria-label="Graph"] [data-set]').map((b) => [b.getAttribute('data-act') || 'set', b.dataset.v, b.getAttribute('data-set')]);
        const take = async (what) => {
          await frame(460);
          const M = QA.graph && QA.graph.model ? QA.graph.model() : null;
          // (a view with nothing of this run to draw says so in the graph's place: that is read; a graph with neither is not)
          if (!M) { const e = $('#plotEmpty'); if (!(e && e.textContent.trim())) got.missing.push(what + ': a graph with no model and no words in its place'); gather(got); return; }
          if (M.x && M.cursor) {
            const lo = M.x.lo, hi = M.x.hi, x = M.x.log && lo > 0 ? Math.sqrt(lo * hi) : (lo + hi) / 2;
            QA.S.ui.cur = M.x.map ? M.x.map(x) : x; QA.render(); await frame();
            if ($('.cursor-tip') && ($('.cursor-tip').textContent || '').trim()) got.opened.cursor++;
            else got.missing.push(what + ': no cursor readout');
          }
          if ((M.markers || []).length) {
            QA.S.ui.mk = M.markers[0].id; QA.markerAt && QA.markerAt(st.page); QA.render(); await frame();
            if ($('#graph .mcard')) got.opened.marker++; else got.missing.push(what + ': no marker details');
          }
          gather(got);
          QA.S.ui.cur = null; QA.S.ui.mk = null;
        };
        await take('the first view');
        await plant(st);
        if (st.plant && st.plant.where === 'canvas') gather(got);
        const find = (act, v, set) => (act === 'set' ? $('#graph [data-set="' + set + '"][data-v="' + CSS.escape(v) + '"]') : $('#graph [data-act="' + act + '"][data-v="' + CSS.escape(v) + '"]'));
        const was = views.find((x) => { const b = find(x[0], x[1], x[2]); return b && b.classList.contains('on'); });
        for (const [act, v, set] of views) {
          const b = find(act, v, set);
          if (!b || b.classList.contains('on')) continue;
          await click(b);
          if (!(await until(() => { const x = find(act, v, set); return x && x.classList.contains('on'); }, 5000))) { got.missing.push('the view ' + v + ' did not open'); continue; }
          got.opened.views++;
          await take('the view ' + v);
        }
        // (a chooser of views that is a list: each of its choices drawn in turn, the first put back)
        for (const sel of $$('#graph select[data-set]')) {
          const key = sel.getAttribute('data-set'), first = sel.value;
          for (const o of Array.prototype.map.call(sel.options, (x) => x.value)) {
            if (o === first) continue;
            const s2 = $('#graph select[data-set="' + key + '"]'); if (!s2) break;
            s2.value = o; s2.dispatchEvent(new Event('change', { bubbles: true }));
            if (!(await until(() => { const x = $('#graph select[data-set="' + key + '"]'); return x && x.value === o; }, 5000))) { got.missing.push('the view ' + o + ' did not open'); continue; }
            got.opened.views++;
            await take('the view ' + o);
          }
          const s3 = $('#graph select[data-set="' + key + '"]'); if (s3 && s3.value !== first) { s3.value = first; s3.dispatchEvent(new Event('change', { bubbles: true })); await until(() => { const x = $('#graph select[data-set="' + key + '"]'); return x && x.value === first; }, 5000); }
        }
        // (and the view the page had put back, so nothing of the project is left changed)
        if (was) { const b = find(was[0], was[1], was[2]); if (b && !b.classList.contains('on')) { await click(b); await until(() => { const x = find(was[0], was[1], was[2]); return x && x.classList.contains('on'); }, 5000); } }
        atSizes(got, 'the graph');
      }
    } catch (e) {
      got.missing.push('error: ' + (e && e.message || e));
    }
  }
  return out.map((g) => { delete g.nameSeen; return Object.assign(g, { texts: Object.entries(g.texts), attrs: Object.entries(g.attrs) }); });
};
