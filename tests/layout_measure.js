// The layout's measure (tests/test_layout_1280_browser.py): run in the window, in a rendering browser, it opens a page
// in a state and measures what is drawn: whether the page scrolls sideways, where the first graph's plot stands in the
// first screen, what runs past the box that holds it (text, a control, a table) among the top bar, the settings column,
// the run's tables, the history strip and the Guide, a box that scrolls sideways inside the page, children of a row that
// overlap, and what QA.unreadable finds. It reads; it changes nothing a run holds.
//
// LAYOUT(states) -> [{page, state, sideways, graph, past, overlaps, unreadable, opened}]
//   state: {page, arr?: 'A'|'B'|'C'|'D', guide?: bool, theme?: 'light'|'dark' (light), open?: [selector, ...], noNotices?: bool,
//           js?: 'code run after', expect?: 'a condition read after', quick?: bool (no box-by-box measure), tb?: bool,
//           plotMine?: bool, plotH?: number (the graph's height as set by the person)}
window.LAYOUT = async function (states) {
  // what the graph paints as words on its canvas, where (a hook on the text calls; the drawing is unchanged): the axis's
  // own labels, read from what is drawn
  if (!window.__layoutCanvas && window.CanvasRenderingContext2D) {
    const C = CanvasRenderingContext2D.prototype, o = C.fillText;
    C.fillText = function (t, x, y) { if (this.canvas && this.canvas.id === 'plot' && window.__painted) { const m = this.getTransform ? this.getTransform() : null; window.__painted.push({ t: String(t), y: m ? m.d * y + m.f : y }); } return o.apply(this, arguments); };
    window.__layoutCanvas = true;
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const $ = (s) => document.querySelector(s), $$ = (s, root) => Array.prototype.slice.call((root || document).querySelectorAll(s));
  const until = async (fn, ms) => { const end = Date.now() + (ms || 15000); for (;;) { let v = null; try { v = fn(); } catch (e) { v = null; } if (v) return v; if (Date.now() > end) return null; await sleep(80); } };
  const shown = (el) => { if (!el) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const name = (el) => (el.id ? '#' + el.id : el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : ''));
  // the window still: nothing it asked for still to come, no draw on its way, the page the same two frames running
  // (tests/settle.js, put in the page by tests/browser_drive.mjs); 340 ms where it is not there
  // one limit for a state's waits together (tests/settle.js's), so a state that fails costs that once, not at each wait
  let stateEnd = 0;
  const left = () => Math.max(1000, stateEnd - Date.now());
  const settle = async () => { QA.renderNow && QA.renderNow(); if (window.__settle) await window.__settle(left(), 340); else { await sleep(120); QA.renderNow && QA.renderNow(); await sleep(220); } QA.renderNow && QA.renderNow(); };
  const nav = async (page) => {
    if (QA.page() !== page) { const b = $('#nav [data-act=nav][data-page="' + page + '"]'); if (b) b.click(); else await QA.api('POST', '/api/v1/window', { command: 'page', args: { page } }).catch(() => null); }
    await until(() => QA.page() === page, left());
    return until(() => !QA.isMeas(page) || !QA.S.server.current[page] || (QA.S.results[page] && $('#tiles') && $('#tiles').innerHTML.length > 40), left());
  };
  const BOX = '.ck-counts, .chip, .pill, .bar, .panel, .chg-box, .fcard, .card, .pc, .notice, .cs-summary, .checks, .detail, .banner, td, th, .guide, .topic, .seg, .field, .dialog, .recipe-card, .tile, #main, #panels, #nav, .film-row';
  const past = (scope) => {
    const out = [], W = document.documentElement.clientWidth, range = document.createRange();
    const check = (el, r, what) => {
      if (getComputedStyle(el).textOverflow === 'ellipsis') return;                // (shortened with an ellipsis: QA.unreadable's)
      for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
        const cs = getComputedStyle(a);
        if (cs.overflowX === 'auto' || cs.overflowX === 'scroll' || cs.textOverflow === 'ellipsis') return;      // (measured itself; or QA.unreadable's)
        if (!a.matches(BOX) && cs.overflowX === 'visible') continue;
        const b = a.getBoundingClientRect();
        if (r.right > b.right + 1.5 || r.left < b.left - 1.5) out.push(what + ' past ' + name(a) + ' by ' + Math.round(Math.max(r.right - b.right, b.left - r.left)) + ': “' + txt(el).slice(0, 50) + '”');
        return;
      }
      if (r.right > W + 1) out.push(what + ' past the window: “' + txt(el).slice(0, 50) + '”');
    };
    $$(scope).forEach((root) => {
      if (!shown(root)) return;
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.textContent.trim() && n.parentElement && shown(n.parentElement) && !n.parentElement.closest('svg, canvas, .sr, .hidden') ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
      let n;
      while ((n = w.nextNode())) { range.selectNodeContents(n); const r = range.getBoundingClientRect(); if (r.width) check(n.parentElement, r, 'text'); }
      $$('button, select, input, table, .info, .pc, .fcard, .chip, .pill', root).forEach((el) => { if (shown(el)) check(el, el.getBoundingClientRect(), el.tagName.toLowerCase()); });
      $$('*', root).concat([root]).forEach((el) => {
        if (!shown(el)) return;
        const cs = getComputedStyle(el);
        // (a box that scrolls sideways: the film strip's row of runs, a graph's views and the settings laid above the page
        // are meant to; a step table with more columns than its column holds may, its first column held in view)
        const held = () => { const c = el.querySelector('.dt.steps tbody tr > :first-child, .dt.ev tbody tr > :first-child'); return !!c && c.parentElement.children.length >= 10 && getComputedStyle(c).position === 'sticky'; };
        if ((cs.overflowX === 'auto' || cs.overflowX === 'scroll') && el.scrollWidth > el.clientWidth + 1 && !el.matches('.film-row, .seg-row, #app.arr-C #panels') && !held()) out.push('scrolls sideways: ' + name(el) + ' (' + el.scrollWidth + ' for ' + el.clientWidth + ') “' + txt(el).slice(0, 40) + '”');
      });
    });
    return out;
  };
  const overlaps = (sel) => {
    const out = [];
    $$(sel).forEach((row) => {
      if (!shown(row)) return;
      const kids = Array.prototype.filter.call(row.children, (k) => shown(k) && getComputedStyle(k).position !== 'absolute');
      for (let i = 0; i < kids.length; i++) for (let j = i + 1; j < kids.length; j++) {
        const a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
        const x = Math.min(a.right, b.right) - Math.max(a.left, b.left), y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (x > 1 && y > 1) out.push('overlap in ' + name(row) + ': “' + txt(kids[i]).slice(0, 30) + '” / “' + txt(kids[j]).slice(0, 30) + '”');
      }
    });
    return out;
  };
  const sideways = () => {
    const out = [], d = document.documentElement;
    ['main', 'app', 'bar', 'creator', 'sheet'].forEach((id) => { const e = document.getElementById(id); if (e && shown(e) && e.scrollWidth > e.clientWidth + 1) out.push(id + ' ' + e.scrollWidth + ' for ' + e.clientWidth); });
    if (d.scrollWidth > d.clientWidth + 1) out.push('the page ' + d.scrollWidth + ' for ' + d.clientWidth);
    return out;
  };
  const graphAt = () => {
    const m = $('#main'), g = $('#graph'), p = $('#plotBox'), h = $('#graphHead');
    if (!g || g.classList.contains('hidden') || !shown(p)) return null;
    const M = m.getBoundingClientRect(), P = p.getBoundingClientRect(), H = h.getBoundingClientRect(), T = $('#titlebar').getBoundingClientRect(), G = g.getBoundingClientRect();
    // (the lowest words painted on the plot, the frequency axis's figures and its unit, in the page's points: the canvas's
    // own pixels scaled to its box; none painted reads as not in)
    const cv = $('#plot'), C = cv.getBoundingClientRect(), k = cv.height ? C.height / cv.height : 1, low = (window.__painted || []).reduce((a, w) => Math.max(a, w.y), -1);
    // (the axis's figures are painted from their top: 12 points under it is their foot)
    const labels = low >= 0 && C.top + k * low + 12 <= M.bottom + 1;
    // (the plot's box holds its axes and their figures: axisIn is its foot in the first screen; the title block's whole box)
    return { plotTop: Math.round(P.top), plotH: Math.round(P.height), inFirst: Math.max(0, Math.round(Math.min(P.bottom, M.bottom) - Math.max(P.top, M.top))), headIn: H.top >= M.top - 1 && H.bottom <= M.bottom + 1,
             axisIn: P.bottom <= M.bottom + 1 && labels, painted: (window.__painted || []).length, wholeIn: G.bottom <= M.bottom + 1, titleIn: T.height > 0 && T.top >= M.top - 1 && T.bottom <= M.bottom + 1, graphTop: Math.round(G.top) };
  };
  const out = [];
  for (const st of states) {
    const rec = { page: st.page, state: st.state || '' };
    stateEnd = Date.now() + (window.__SETTLE_LIMIT || 30000);
    try {
      if (!(await nav(st.page))) throw new Error('the page never came: ' + st.page);
      const ui = QA.S.ui, R = document.documentElement;
      ['presentChecks', 'presentDetail', 'presentCheck', 'presentCell'].forEach((k) => { ui[k] = {}; });
      ui.arr = st.arr || 'A'; ui.guide = !!st.guide; ui.topic = null; ui.explain = false; ui.theme = st.theme || 'light';
      // (the graph's height as the person left it: never set (fitted with the graph first), or set by them)
      ui.plotMine = !!st.plotMine; ui.plotH = st.plotH || 380; ui.plotFill = false;
      window.__painted = [];                                    // (what the graph paints in this state's draws)
      // (the bar merged with the window's title bar, as the app sets it: app/titlebar.py's class and room)
      if (st.tb) { R.style.setProperty('--tb-room', '96px'); R.classList.add('tb'); } else { R.classList.remove('tb'); R.style.removeProperty('--tb-room'); }
      QA.graph && QA.graph.invalidate && QA.graph.invalidate(); QA.render();
      await settle();
      $('#main').scrollTop = 0;
      rec.opened = [];
      // (a selector after "?" is opened where the page has it: a checks line with nothing to open has no toggle)
      for (const sel of st.open || []) { const may = sel[0] === '?', b = $(may ? sel.slice(1) : sel); if (!may) rec.opened.push(!!b); if (b) { b.click(); await settle(); } }
      // (a state laid over the window: drawn before it is read)
      if (st.js) { rec.js = await (0, eval)(st.js); QA.render(); await settle(); }
      // (what the state's own code laid over the window, waited for until the page shows it, by the page's state, not a
      // fixed time: laid on again only where a newer state from the program has in fact arrived since and replaced it,
      // the times counted; a window that drops the state it was given with nothing newer is not hidden, and more than
      // three times is a failure that says so; read once more once the window is still)
      if (st.expect) {
        let laid = QA.S.server, again = 0;
        await until(() => {
          if ((0, eval)(st.expect)) return true;
          if (st.js && QA.S.server !== laid && QA.S.server && laid && QA.S.server.rev > laid.rev) { window.__kept = null; (0, eval)(st.js); laid = QA.S.server; again++; QA.render(); QA.renderNow && QA.renderNow(); }
          return false;
        }, left());
        await settle();
        rec.expect = !!(0, eval)(st.expect);
        rec.laidAgain = again;
        if (again > 3) throw new Error('the state laid over the window was drawn over by the program ' + again + ' times');
      }
      // (the run's notices under the cards, or over the graph where it stands first: #tilesHead)
      if (st.noNotices) { $$('#tiles .notices, #tilesHead .notices, #banners > *').forEach((n) => { n.style.display = 'none'; }); window.__painted = []; QA.graph.invalidate(); QA.render(); await settle(); }
      // what of the run's tables is open: Every reading, the steps (their rows), a check's evidence
      // (each a count of rows (a card's rows where Every reading is cards), a check's evidence its rows and its parts with
      // words: one opened empty counts nought)
      rec.tables = { every: $$('#tiles .detail[aria-label="All results"] tbody tr, #tiles .detail[aria-label="All results"] .table-row, #tiles .detail[aria-label="All results"] .trow').length,
                     steps: $$('#tiles .dt.steps tbody tr').length, evidence: $$('#tiles .ck-ev tr, #tiles .ck-ev .table-row, #tiles .ck-ev > td > *').filter((e) => txt(e)).length,
                     strip: $$('#film .fcard').length };
      if (window.__settle) await window.__settle(0, 60); else await sleep(60);
      rec.sideways = sideways();
      rec.graph = graphAt();
      rec.foot = Math.round($('#foot').getBoundingClientRect().height);     // (the footer's height: one line, or two)
      if (st.quick) { if (st.after) await (0, eval)(st.after); out.push(rec); continue; }   // (only what the state's own code reads, and the two above)
      rec.unreadable = QA.unreadable();
      rec.past = past('#bar, #panels, #film, #main table, #main .table-scroll, #tilesHead, #tiles, #guide, #pageExtra, #steps, #titlebar, #welcome, .overlay:not(.hidden)');
      rec.overlaps = overlaps('#bar, #bar .bar-run, .fcard, .fcard .fbtns, .fcard .fopen, .panel-head, .titlebar, .chips, .cards-bar, .ck-line, .notice, .cs-line, .cs-note-row');
      if (st.after) await (0, eval)(st.after);                // (what the state set up, put back once it is measured)
    } catch (e) { rec.error = String(e && e.message || e); }
    out.push(rec);
  }
  return out;
};
