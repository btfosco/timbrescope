// The words guard's reader (tests/test_window_words.py): run in the window, in a rendering browser, it opens each state
// it is given and gathers every string the window draws there: each run of text in the page (the settings column with
// every panel opened, the run's line, flags, notices and their evidence, cards and each card's Detail, the checks and
// each check's evidence, "Every reading", the steps, the graph's views with their legends, axes and captions, the
// cursor's readout and a marker's details, the history strip, banners), and every hover line, label and placeholder.
// It reads what is there, never changes what a run holds, and says what QA.unreadable finds at each of the sizes asked
// (the window laid out as one that wide, as the self-test does).
//
// GUARD(plan) -> [{page, state, texts: [..], attrs: [..], visible, unreadable: {"1440x900": [..], ...}, missing: [..]}]
//   plan: {states: [{page, state, run?: id, prompt?: {...}, views?: bool}], sizes: [[w, h], ...]}
window.GUARD = async function (plan) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = async () => { QA.renderNow && QA.renderNow(); await sleep(60); QA.renderNow && QA.renderNow(); };
  const $ = (s) => document.querySelector(s), $$ = (s) => Array.prototype.slice.call(document.querySelectorAll(s));
  const until = async (fn, ms) => { const end = Date.now() + (ms || 15000); for (;;) { let v = null; try { v = fn(); } catch (e) { v = null; } if (v) return v; if (Date.now() > end) return null; await sleep(80); } };
  const nav = async (page) => {
    if (QA.page() !== page) { const b = $('#nav [data-act=nav][data-page="' + page + '"]'); if (b) b.click(); else await QA.api('POST', '/api/v1/window', { command: 'page', args: { page } }).catch(() => null); }
    return until(() => QA.page() === page, 8000);
  };
  // what one state shows, gathered into `got` (a string once a state)
  // where a string stands: the nearest box the window names (its id), and the part of the page that holds it
  const PLACES = ['.pc', '.notice', '.checks', '.cs-summary', '.ck-ev', 'section.detail', '.fcard', '.banner', '.panel', '.tile', '.legend', '.cursor-tip', '.mk-box', '.caption', '.run-line', '.flags', '.recipe-card', '.dialog', '.card'];
  const place = (el) => {
    const id = el.closest('[id]'), k = PLACES.find((c) => el.closest(c));
    return (id ? '#' + id.id : '') + (k ? ' ' + k : '') + ' ' + el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : '');
  };
  const kindOf = (el) => (el.closest('.fnote, .note-text, [data-typed], .fname, #noteInput, .proj-name') ? 'typed'
    : el.closest('svg') ? 'graph' : el.closest('#panels, .field, .unit') ? 'panel'
    // (a table's cell of words is prose; one of figures, a card's figure and a unit set beside a table or a figure, a cell)
    : el.closest('td.w, td.nt') ? 'text' : el.closest('td, th, .table-row, .table-head, .tfig, .tval, .tunit, .pc-name-end, [class*="unit"]') ? 'cell' : 'text');
  const gather = (got) => {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      const el = n.parentElement;
      if (!el || el.closest('#guide, script, style, template, .sr')) continue;
      const t = n.nodeValue.replace(/\s+/g, ' ').trim();
      // (whose: a run's note and a name a person typed are theirs, never the window's words)
      if (t && !got.texts[t]) got.texts[t] = [kindOf(el), place(el)];
    }
    $$('[title], [aria-label], [data-tip], [placeholder], [aria-description]').forEach((x) => {
      if (x.closest('#guide')) return;
      ['title', 'aria-label', 'data-tip', 'placeholder', 'aria-description'].forEach((a) => { const t = x.getAttribute(a); if (t !== null && !got.attrs[t]) got.attrs[t] = [a, x.closest('.fnote, .fname, [data-typed]') ? 'typed' : '', place(x)]; });
    });
    // an element that names itself by nothing: a button, a heading of a table, a label with no words and no name
    $$('button, th, .row-label, .pc-name, .legend, label').forEach((x) => {
      if (x.closest('#guide') || !x.getBoundingClientRect().width) return;
      const t = (x.textContent || '').replace(/\s+/g, ' ').trim(), named = x.getAttribute('aria-label') || x.getAttribute('title') || x.getAttribute('data-tip');
      if (!t && !named && !x.querySelector('svg, canvas, img, input, select') && x.tagName !== 'TH') got.empty.push(x.tagName.toLowerCase() + '.' + String(x.className || '').split(' ')[0]);
    });
  };
  const click = async (el) => { if (el) { el.click(); await frame(); } };
  const opens = (el) => el && el.getAttribute('aria-expanded') !== 'true';
  // the window laid out as one `w` wide (CSS zoom scales its layout to it), QA.unreadable asked there
  const atSizes = (got, label) => {
    const root = document.documentElement, was = root.style.zoom;
    try {
      for (const [w, h] of plan.sizes) {
        root.style.zoom = String(window.innerWidth / w);
        QA.render(); QA.renderNow && QA.renderNow();
        const k = w + 'x' + h;
        (got.unreadable[k] = got.unreadable[k] || []).push(...QA.unreadable().map((x) => label + ': ' + x));
      }
    } finally { root.style.zoom = was; QA.render(); QA.renderNow && QA.renderNow(); }
  };
  const out = [];
  for (const st of plan.states) {
    const got = { page: st.page, state: st.state, texts: {}, attrs: {}, empty: [], unreadable: {}, missing: [], visible: '' };
    out.push(got);
    try {
      await nav(st.page);
      if (st.run) {
        await QA.api('POST', '/api/v1/runs/' + st.run + '/open', {});
        const ok = await until(() => QA.page() === st.page && QA.S.results[st.page] && QA.S.results[st.page].runId === st.run && $('#tiles') && $('#tiles').innerHTML.length > 40, 20000);
        if (!ok) { got.missing.push('run ' + st.run + ' never drawn'); continue; }
      }
      // every panel of the settings column open, nothing folded
      QA.S.ui.folded = {};
      QA.render(); await frame();
      $$('#panels details').forEach((d) => { d.open = true; });
      await sleep(250); await frame();
      if (st.prompt) {
        // a stop at the bench as the window draws it (a job waiting with this prompt), then put back
        const was = QA.S.server.job;
        QA.S.server.job = { id: 'jguard', kind: st.prompt.kind || 'measure', state: 'waiting', created: '2026-12-09T00:00:00', prompt: st.prompt.prompt,
                            progress: { measurement: st.page, index: 0, of: 1, k: 0, n: 1 }, measurements: [st.page], runIds: [] };
        QA.render(); await frame();
        gather(got); atSizes(got, 'prompt');
        got.visible = ($('#banners') || document.body).innerText;
        QA.S.server.job = was; QA.render(); await frame();
        continue;
      }
      gather(got);
      atSizes(got, 'as opened');
      got.visible = ($('#main') || document.body).innerText;
      const P = QA.present && QA.present.of(st.page);
      if (P) {
        // the checks, each check's evidence in turn, each notice's evidence, every reading, the steps, each card's Detail
        if (opens($('[data-act="present-checks"]'))) await click($('[data-act="present-checks"]'));
        gather(got); atSizes(got, 'checks open');
        for (const id of $$('[data-act="present-check"]').map((b) => b.dataset.id).filter((x, i, a) => a.indexOf(x) === i)) {
          const b = $('[data-act="present-check"][data-id="' + CSS.escape(id) + '"]');
          if (opens(b)) await click(b);
          gather(got);
        }
        atSizes(got, 'a check’s evidence open');
        for (const id of $$('[data-act="present-notice"]').map((b) => b.dataset.id).filter((x, i, a) => a.indexOf(x) === i)) {
          await click($('[data-act="present-notice"][data-id="' + CSS.escape(id) + '"]'));
          gather(got);
        }
        // a cell of the checks by tone: the first of each row
        for (const b of $$('[data-act="present-cell"]').slice(0, 12)) { await click($('[data-act="present-cell"][data-row="' + CSS.escape(b.dataset.row) + '"][data-part="' + CSS.escape(b.dataset.part) + '"]')); gather(got); }
        const every = $('[data-act="present-detail"][data-fig="*"]');
        if (opens(every)) await click(every);
        gather(got); atSizes(got, 'every reading');
        const steps = $('[data-act="present-detail"][data-fig="#steps"]');
        if (opens(steps)) { await click(steps); gather(got); atSizes(got, 'the steps'); }
        for (const fig of $$('#tiles .pc [data-act="present-detail"]').map((b) => b.dataset.fig)) {
          const b = $('#tiles .pc [data-act="present-detail"][data-fig="' + CSS.escape(fig) + '"]');
          if (opens(b)) await click(b);
          gather(got);
        }
        atSizes(got, 'a card’s Detail');
        if ($('[data-act="tiles-edit"]')) { await click($('[data-act="tiles-edit"]')); gather(got); await click($('[data-act="tiles-edit"]')); }
      }
      // the graph: each view it offers (the folded ones too), its legend, axes and caption; the cursor's readout at the
      // middle of its axis, and a marker's details
      if (QA.isMeas(st.page) && st.views !== false) {
        if (opens($('[data-act="present-views-more"]'))) await click($('[data-act="present-views-more"]'));
        const views = $$('#graph [data-act="present-view"], #graph [data-act="dac-view"], #graph .seg[aria-label="Graph"] [data-set]').map((b) => [b.getAttribute('data-act') || 'set', b.dataset.v, b.getAttribute('data-set')]);
        const take = async () => {
          await sleep(400); await frame();
          const M = QA.graph && QA.graph.model ? QA.graph.model() : null;
          if (M && M.cursor && M.x) {
            const lo = M.x.lo, hi = M.x.hi, x = M.x.log && lo > 0 ? Math.sqrt(lo * hi) : (lo + hi) / 2;
            QA.S.ui.cur = M.x.map(x); QA.render(); await frame();
          }
          if (M && (M.markers || []).length) { QA.S.ui.mk = M.markers[0].id; QA.markerAt(st.page); QA.render(); await frame(); }
          gather(got);
          QA.S.ui.cur = null; QA.S.ui.mk = null;
        };
        await take();
        const find = (act, v, set) => (act === 'set' ? $('#graph [data-set="' + set + '"][data-v="' + CSS.escape(v) + '"]') : $('#graph [data-act="' + act + '"][data-v="' + CSS.escape(v) + '"]'));
        const was = views.find((x) => { const b = find(x[0], x[1], x[2]); return b && b.classList.contains('on'); });
        for (const [act, v, set] of views.slice(0, 16)) {
          const b = find(act, v, set);
          if (!b || b.classList.contains('on')) continue;
          await click(b);
          // (a view that is a setting of the page: its value reaches the server first)
          if (act === 'set') await until(() => { const x = find(act, v, set); return x && x.classList.contains('on'); }, 5000);
          await take();
        }
        // (and the view the page had put back, so nothing of the project is left changed)
        if (was) { const b = find(was[0], was[1], was[2]); if (b && !b.classList.contains('on')) { await click(b); await until(() => { const x = find(was[0], was[1], was[2]); return x && x.classList.contains('on'); }, 5000); } }
        atSizes(got, 'the graph');
      }
    } catch (e) {
      got.missing.push('error: ' + (e && e.message || e));
    }
  }
  return out.map((g) => Object.assign(g, { texts: Object.entries(g.texts), attrs: Object.entries(g.attrs) }));
};
