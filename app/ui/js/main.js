'use strict';
// The window's loop: follow the app's state over the API (a long poll), fetch what the page on show needs, render,
// and turn clicks and edits into API calls. Nothing here holds state that matters: the app does.
(() => {
  const QA = window.QA;
  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let rev = -1;
  let viewAsked = null;                                       // the page this window last asked for, until a state shows it
  let viewAskedAt = 0;                                        // when it asked: held three seconds at most, then the states' page wins
  QA.S.log = [];
  QA.S.cal = null;
  QA.S.ui.filmAll = false;
  const FILM_STEP = 60;                 // cards the film strip draws at first, and each time "Earlier runs" is pressed
  QA.S.ui.filmShow = FILM_STEP;
  QA.S.ui.del = null;
  QA.S.ui.dismissed = null;

  // -- following the state -----------------------------------------------------------------------------------------------------
  async function follow() {
    for (;;) {
      try {
        const st = await QA.get('/api/v1/state', { after: rev, timeout: 20 });
        QA.S.offline = false;
        onState(st);
      } catch (e) {
        QA.S.offline = true;
        QA.report('state', e);
        QA.render();
        await sleep(e && e.status === 0 ? 1500 : 800);
      }
    }
  }

  // A countdown the window keeps (QA.left) has reached zero: the state as it is now, so what was waiting goes when the
  // app says it is over (and stays, with the app's own figure, if it isn't yet). One at a time; the long poll goes on.
  let nowBusy = false;
  QA.onCountdownEnd = async () => {
    if (nowBusy) return;
    nowBusy = true;
    try { const st = await QA.get('/api/v1/state'); if (st.rev >= rev) onState(st); } catch (e) { QA.report('state', e); }
    nowBusy = false;
  };

  // What a script asks of the window itself (POST /api/v1/window): it comes with the state, numbered; each is done once
  // and answered. Whatever was asked before this window opened is not for it.
  let lastAsk = null;
  function answerAsk(st) {
    const ask = st.windowAsk;
    if (lastAsk === null) { lastAsk = ask ? ask.n : 0; return; }
    if (!ask || ask.n <= lastAsk) return;
    lastAsk = ask.n;
    setTimeout(() => {
      let ok = false;
      try { ok = !!QA.command(ask.command, ask.args || {}); } catch (e) { QA.report('window command', e); }
      // answered once the page has been drawn again, with how the window now looks
      setTimeout(() => {
        let looks = null;
        try { looks = QA.looks(); } catch (e) { QA.report('window looks', e); }
        QA.post('/api/v1/window', { done: ask.n, ok, looks }).catch(() => {});
      }, 170);
    }, 130);                                                      // once the page shows the state the ask came with (a page just changed, a run just put on show)
  }

  // How this window looks, for a script that asked (the answer to every POST /api/v1/window, and all of what `looks` asks for).
  // What on show can't be read as it stands (the self-test asks after every step, and of every page's tiles at their narrowest):
  // text cut off with an ellipsis or clipped by its box (only a name someone typed may be shortened, and then its title holds all of it);
  // a tile's content running out of its card; a tile's large figure that is a word where a number belongs; a unit after a dash; a dash with no note beside it saying why; a foot’s key to a sign that isn’t in the tile’s rows.
  // tiles whose reading is itself a word or a count; dac_path (the DAC page's) and dac_path_words (a DAC result's): a
  // DAC's path check, one of its four words [design 6, 12.7]
  QA.WORD_TILES = ['polarity', 'steps', 'hum_kind', 'maxout_search', 'imd_std', 'imd_dim', 'dac_path', 'dac_path_words', 'dac_polarityBurst', 'dac_polarityTwoTone'];
  // What runs past the box that holds it, a box that never scrolls (the page's column, the checks, a card, the window):
  // a table, a row of a table, a run of text, measured where it is drawn; and the page's column against its own width
  // (it scrolls down, never sideways). A table may be wider or longer than its place only inside a box marked to scroll
  // (.table-scroll): that box itself must fit, be reachable from the keyboard (tabindex) and show where more is hidden
  // (its cue). Any page is measured; the self-test asks it of the pages it names.
  QA.HOLDERS = 'main, .checks, .pc, .notice, .detail, .tile';
  // a table's cell whose words run past its column into the next (a figure and its unit kept on one line, wider than
  // the column): the cell may break between two figures, never past its edge
  // (and a cell of a table of the shared form, the checks', a card's Detail, every reading: its words held whole past its
  // column's edge)
  // A cell whose words run past its column: the text itself measured (a Range over its words), never a box's decoration
  // or a child that overhangs on purpose; a cell that hides what overflows cuts its words, and is said too (an
  // ellipsis is a cut the cell shows, left to the eye)
  QA.cellsOverflow = () => {
    const out = [];
    const past = (c) => {
      const r = c.getBoundingClientRect(); if (!r.width || !r.height || (c.closest && c.closest('.sr'))) return;
      // (a card laid out with no width of its own, as a container sized by its query is for a moment: no column to read)
      const box = c.closest('.card, section'); if (box && box.clientWidth < 40) return;
      const cs = getComputedStyle(c); if (cs.textOverflow === 'ellipsis') return;
      if (!document.createRange || !String(c.textContent || '').trim()) return;
      // (a window laid out narrower by a CSS zoom on its root, as the words guard lays it out: a range's rectangles are
      // not scaled as its cell's are there, so the cell's own overflow is read instead)
      const z = parseFloat(document.documentElement.style.zoom || '1');
      if (z && Math.abs(z - 1) > 1e-3) { if (cs.overflowX === 'visible' && c.scrollWidth > c.clientWidth + 1 && !c.querySelector('table, .table-scroll')) out.push('runs past its column: “' + c.textContent.replace(/\s+/g, ' ').trim().slice(0, 60) + '”'); return; }
      // (its words alone: each run of text measured, a box or a line drawn in it never counted)
      const tw = document.createTreeWalker(c, NodeFilter.SHOW_TEXT), t = { left: Infinity, right: -Infinity };
      let tn;
      while ((tn = tw.nextNode())) {
        if (!tn.nodeValue.trim() || (tn.parentElement && tn.parentElement.closest('.sr'))) continue;
        // (the cell's own words: never those of a table or a box of its own inside it, which scroll or wrap in their own)
        if (tn.parentElement.closest('td, th, .table-row > *') !== c) continue;
        let own = true;
        for (let e = tn.parentElement; e && e !== c; e = e.parentElement) { const x = getComputedStyle(e).overflowX; if (x === 'auto' || x === 'scroll') { own = false; break; } }
        if (!own) continue;
        // (word by word: a space where a line breaks hangs past the edge and is no word of the cell's)
        const rg = document.createRange(), re = /\S+/g;
        let wm;
        while ((wm = re.exec(tn.nodeValue))) {
          rg.setStart(tn, wm.index); rg.setEnd(tn, wm.index + wm[0].length);
          Array.prototype.forEach.call(rg.getClientRects(), (q) => { if (q.width) { t.left = Math.min(t.left, q.left); t.right = Math.max(t.right, q.right); } });
        }
      }
      if (t.right < t.left) return;
      // (past the cell's own edge: into its padding is still its column)
      if (t.right > r.right + 1 || t.left < r.left - 1) out.push((cs.overflowX === 'visible' ? 'runs past its column: “' : 'cut off by its column: “') + c.textContent.replace(/\s+/g, ' ').trim().slice(0, 60) + '”');
    };
    document.querySelectorAll('.table-row').forEach((row) => Array.prototype.forEach.call(row.childNodes, (c) => { if (c.nodeType === 1) past(c); }));
    document.querySelectorAll('#main table td, #main table th').forEach(past);
    return out;
  };
  // The units the window writes, from its own lists: the settings' units (the schema and QA.UNIT_OF), and every unit the
  // page's presentation and results name; never a second hand list
  QA.units = (page) => {
    const u = new Set(), add = (x) => { if (typeof x === 'string' && x.trim() && x.length <= 12 && !/\d/.test(x)) u.add(x.trim()); };
    const g = ((QA.S.schema || {}).groups) || {};
    Object.keys(g).forEach((k) => Object.keys(g[k] || {}).forEach((f) => add((g[k][f] || {}).unit)));
    Object.keys(QA.UNIT_OF || {}).forEach((k) => { try { add(QA.UNIT_OF[k](QA.settings() || {})); } catch (e) { /* (a setting not there) */ } });
    const walk = (o, d) => { if (!o || d > 6 || typeof o !== 'object') return; if (Array.isArray(o)) { o.slice(0, 400).forEach((x) => walk(x, d + 1)); return; }
      Object.keys(o).forEach((k) => { if (/^(?:unit|yUnit|xUnit)$/.test(k)) add(o[k]); else walk(o[k], d + 1); }); };
    const pg = page || (QA.page ? QA.page() : null);
    if (pg) { walk(QA.present && QA.present.of ? QA.present.of(pg) : null, 0); walk((QA.S.results || {})[pg], 0); }
    return Array.from(u);
  };
  // A bound with no figure ("<", "> —", "≤ dBV"), a dash or nothing before a unit ("— dBV", "dBV" alone) in a card, a row
  // of the shared form or a table cell; a column that holds only operators or only units (a key, a Units column) is
  // that column's job, never an alarm
  QA.boundsAndUnits = () => {
    const out = [], txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const esc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const units = QA.units().sort((a, b) => b.length - a.length).map(esc).join('|') || 'dB';
    const U = '(?:' + units + ')';
    const bound = new RegExp('^[<>≤≥]\\s*(?:—|n/a)?\\s*' + '(?:' + U + ')?$'), dashUnit = new RegExp('^(?:—|–|-)\\s*' + U + '$'), unitOnly = new RegExp('^' + U + '$');
    const judge = (t, where, el) => {
      if (bound.test(t)) out.push('a bound with no figure' + where + ': “' + txt(el).slice(0, 60) + '”');
      else if (dashUnit.test(t)) out.push('a dash before a unit' + where + ': “' + txt(el).slice(0, 60) + '”');
      else if (unitOnly.test(t)) out.push('a unit with no number' + where + ': “' + txt(el).slice(0, 60) + '”');
    };
    document.querySelectorAll('#main .pc .trow, #main .tile .trow').forEach((r) => {
      if (!shown(r)) return;
      const v = txt(r.querySelector('.tval')), u = txt(r.querySelector('.tunit'));
      if (/^[<>≤≥]\s*(?:—|n\/a)?$/.test(v)) out.push('a bound with no figure: “' + txt(r).slice(0, 50) + '”');
      else if (u && !/\d/.test(v)) out.push('a card with a unit and no number: “' + txt(r).slice(0, 50) + '”');
      else if (v) judge(v, ' in a card', r);
    });
    // (a table: its columns judged as columns, one of only operators or only units left alone)
    document.querySelectorAll('#main table').forEach((tb) => {
      const cols = {};
      Array.prototype.forEach.call(tb.querySelectorAll('tr'), (tr) => Array.prototype.forEach.call(tr.children, (c, i) => { if (c.tagName === 'TD' && shown(c)) (cols[i] = cols[i] || []).push(c); }));
      Object.keys(cols).forEach((i) => {
        const cs = cols[i], ts = cs.map(txt).filter(Boolean), th = tb.querySelector('thead tr') ? txt(tb.querySelector('thead tr').children[i]) : '';
        if (ts.length && (ts.length > 1 || /\b(?:units?|sign|bound)\b/i.test(th)) && (ts.every((t) => /^[<>≤≥=]$/.test(t)) || ts.every((t) => unitOnly.test(t)))) return;
        cs.forEach((c) => { const t = txt(c); if (t) judge(t, ' in a table', c.parentElement); });
      });
    });
    document.querySelectorAll('#main .table-row').forEach((row) => Array.prototype.forEach.call(row.children, (c) => { if (shown(c)) { const t = txt(c); if (t) judge(t, ' in a list', row); } }));
    return out;
  };
  QA.offEdges = () => {
    const out = [], main = document.getElementById('main');
    const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    // (a page with no layout to measure, as a test's stand-in has, says nothing here)
    if (!main || !main.getBoundingClientRect || typeof NodeFilter === 'undefined' || !document.createTreeWalker || !document.createRange || !shown(main)) return out;
    if (main.scrollWidth > main.clientWidth + 1) out.push('the page is wider than its column: it scrolls sideways (' + main.scrollWidth + ' for ' + main.clientWidth + ')');
    const W = document.documentElement.clientWidth;
    // each box between it and the page that cuts off what runs past it (overflow not visible, or a holder) is asked in
    // turn; inside a box marked to scroll it may run on (that box is measured itself); a name shortened with an ellipsis
    // and whole in its title is QA.unreadable's to judge
    const check = (el, what, r) => {
      for (let a = what === 'a scrolling box' ? el.parentElement : el; a && a !== document.body; a = a.parentElement) {
        if (a !== el && a.classList.contains('table-scroll')) return;
        const cs = getComputedStyle(a);
        // inside a box that scrolls sideways of its own (the film strip): it is read by scrolling it, never cut off
        if (a !== el && a !== main && (cs.overflowX === 'auto' || cs.overflowX === 'scroll')) return;
        if (cs.overflowX === 'visible' && !a.matches(QA.HOLDERS)) continue;
        const b = a.getBoundingClientRect();
        if (r.right > b.right + 1 || r.left < b.left - 1) {
          if (cs.textOverflow === 'ellipsis') return;
          out.push(what + ' runs past its box (' + (a.id || String(a.className).split(' ')[0] || a.tagName.toLowerCase()) + '): “' + txt(el).slice(0, 50) + '”');
          return;
        }
      }
      if (r.right > W + 1) out.push(what + ' runs past the window: “' + txt(el).slice(0, 50) + '”');
    };
    main.querySelectorAll('table, tr').forEach((t) => { if (shown(t)) check(t, t.tagName === 'TABLE' ? 'a table' : 'a row', t.getBoundingClientRect()); });
    // each run of text where it is drawn: a word that overflows its cell is seen even when the cell fits
    const walk = document.createTreeWalker(main, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.textContent.trim() && n.parentElement && shown(n.parentElement) && !n.parentElement.closest('svg, canvas, .hidden, [hidden], .plot, .sr') ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
    const range = document.createRange();
    let n;
    while ((n = walk.nextNode())) {
      range.selectNodeContents(n);
      const r = range.getBoundingClientRect();
      if (r.width && r.height) check(n.parentElement, 'text', r);
    }
    // a box marked to scroll: fits its holders, is reachable from the keyboard, says where more is hidden
    main.querySelectorAll('.table-scroll').forEach((b) => {
      if (!shown(b)) return;
      check(b, 'a scrolling box', b.getBoundingClientRect());
      const over = b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1;
      if (!over) return;
      if (!(b.tabIndex >= 0)) out.push('a box that scrolls cannot be reached from the keyboard: “' + txt(b).slice(0, 40) + '”');
      const atEnd = b.scrollLeft + b.clientWidth >= b.scrollWidth - 1 && b.scrollTop + b.clientHeight >= b.scrollHeight - 1;
      if (!atEnd && !/\bcue-[rld]\b/.test(b.className)) out.push('a box that scrolls does not show that more is hidden: “' + txt(b).slice(0, 40) + '”');
    });
    return out.filter((x, i, a) => a.indexOf(x) === i);
  };
  // A table's header that does not take its column's alignment (figures and their headers to the right, words and
  // theirs to the left): each header of a table in the page's column, against the cells under it, by the alignment
  // each is drawn with (a cell that spans columns, or holds nothing, says nothing of a column).
  QA.misaligned = () => {
    const out = [], main = document.getElementById('main');
    if (!main || !main.getBoundingClientRect) return out;
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const side = (el) => { const a = getComputedStyle(el).textAlign; return a === 'right' || a === 'end' || a === '-webkit-right' ? 'right' : /center/.test(a) ? 'center' : 'left'; };
    main.querySelectorAll('table').forEach((t) => {
      const hr = t.tHead && t.tHead.rows.length ? t.tHead.rows[t.tHead.rows.length - 1] : null;
      if (!hr || !shown(t)) return;
      const heads = [];
      let i = 0;
      Array.prototype.forEach.call(hr.cells, (c) => { if (c.colSpan === 1) heads[i] = c; i += c.colSpan; });
      const cols = [];
      Array.prototype.forEach.call(t.tBodies, (b) => Array.prototype.forEach.call(b.rows, (r) => {
        let j = 0;
        Array.prototype.forEach.call(r.cells, (c) => { if (c.colSpan === 1 && c.textContent.trim() && shown(c)) (cols[j] = cols[j] || []).push(side(c)); j += c.colSpan; });
      }));
      heads.forEach((h, j) => {
        if (!h || !h.textContent.trim() || !shown(h) || !cols[j]) return;
        const right = cols[j].filter((x) => x === 'right').length, left = cols[j].filter((x) => x === 'left').length;
        const col = right > left ? 'right' : left > right ? 'left' : null;
        const hs = side(h);
        if (col && hs !== col) out.push('a header not aligned with its column: “' + h.textContent.replace(/\s+/g, ' ').trim().slice(0, 40) + '” (' + hs + ', its column ' + col + ')');
      });
    });
    return out;
  };
  // A unit as it is written, and with its figure: one drawn re-cased (a header in capitals turns "dBV" into "DBV"), and
  // one drawn on a line of its own, apart from the figure it belongs to. Every run of text of the page's work area (its
  // readings, notices, checks, graph and steps; the settings column is not measured here); a unit on a line of its own
  // on a page drawn from its presentation (Level & distortion's run), the other pages being named here as each is made
  // to keep its units with their figures.
  const UNIT = /(?:^|[\s(·])((?:dB(?:V|u|c|FS|r|A)?|[kM]?Hz|[mµn]?V|[mµn]?s|ppm|%))(?=$|[\s),·;])/g;
  QA.unitsAsWritten = (every) => {
    const out = [], main = document.getElementById('workMain') || document.getElementById('main');
    if (!main || typeof NodeFilter === 'undefined' || !document.createTreeWalker || !document.createRange) return out;
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const walk = document.createTreeWalker(main, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.textContent.trim() && n.parentElement && shown(n.parentElement) && !n.parentElement.closest('svg, canvas, .plot, .sr, [hidden]') ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
    const range = document.createRange();
    // a unit alone on a line: on the pages that keep each figure with its unit (QA.UNITS_KEPT), or everywhere when asked
    const pg = QA.page && QA.page(), kept = QA.UNITS_KEPT || [];
    const lines = !!every || !!(QA.present && pg && QA.present.of(pg)) || ((kept.indexOf('*') >= 0 || kept.indexOf(pg) >= 0) && (QA.UNITS_NOT_KEPT || []).indexOf(pg) < 0);
    let n;
    while ((n = walk.nextNode())) {
      const t = n.textContent, tt = getComputedStyle(n.parentElement).textTransform;
      UNIT.lastIndex = 0;
      let m;
      while ((m = UNIT.exec(t))) {
        const u = m[1], at = m.index + m[0].indexOf(u);
        if ((tt === 'uppercase' || tt === 'capitalize' || tt === 'lowercase') && /[a-z]/.test(u) && /[A-Z]/.test(u)) {
          out.push('a unit re-cased: “' + u + '” drawn as ' + tt + ' (' + t.trim().slice(0, 30) + ')');
        }
        // the figure before it, on the same text: the unit must sit on the figure's line
        if (!lines) continue;
        const before = t.slice(0, at).replace(/\s+$/, '');
        if (!/\d$/.test(before)) continue;
        range.setStart(n, before.length - 1); range.setEnd(n, before.length);
        const a = range.getBoundingClientRect();
        range.setStart(n, at); range.setEnd(n, at + u.length);
        const b = range.getBoundingClientRect();
        if (a.height && b.height && Math.abs(a.top - b.top) > a.height / 2) out.push('a unit on a line of its own: “' + t.trim().slice(0, 40) + '”');
      }
    }
    return out.filter((x, i, arr) => arr.indexOf(x) === i);
  };
  // The self-test's reading of every page's figures (selftest.js), its rule for a page it opens: read where the page draws
  // its figures; passed over ('skip') only where no run is on show and the page has nothing to draw without one; a page
  // with a run on show and nothing of it read, or one that must be read with a run and has none, fails the step
  QA.pageReadRule = (pg, cur, drawn, mustHaveRun) => (drawn ? 'read' : cur ? pg + ': run ' + cur + ' on show, nothing of it read'
    : mustHaveRun ? pg + ': no run on show to read' : 'skip');
  // The channels of one reading written to two places ("0.000007 %" beside "0.0000074 %", "> 0.741 W" beside
  // "> 0.74 W"), where the one rule (QA.fig, app.figs) writes them to one (never a pair the rule leaves alone): on a card
  // or a tile, its rows' figures; in a table, a row's two cells of one pair in one column group (L and R, L→R and R→L,
  // "L · dBV" and "R · dBV"), each cell counted at its own column (a cell across two columns is no pair); the tables
  // made of rows of spans (Harmonics, Spurs) alike
  QA.pairsApart = () => {
    const out = [], txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const all = (el, sel) => Array.prototype.slice.call(el.querySelectorAll(sel) || []);
    const kids = (el) => (el && el.children ? Array.prototype.slice.call(el.children) : []);
    const check = (a, b, where) => { if (QA.fig.differ(a, b)) out.push('a pair of channels written to different places (' + where + '): “' + a + '” beside “' + b + '”'); };
    // (a head's channel and what it is of: "L", "R→L", "L · dBV", "R dBV": [channel, the rest])
    // ("L→R, heard on R" and "R→L, heard on L" one pair: what each heard is not the rest of the head)
    const chOf = (h) => { const m = /^(L→R|R→L|L|R)(?:\b|$)\s*(?:·\s*)?(.*)$/.exec(h); return m ? [m[1], m[2].replace(/^,?\s*heard on [LR]\b\s*/, '')] : null; };
    const MATE = { L: 'R', 'L→R': 'R→L' };
    // the pairs of a row of heads: [i, j] the two columns of one reading, in one group
    const pairsOf = (heads, groups) => {
      const at = [], used = new Set();
      heads.forEach((h, i) => {
        const a = chOf(h); if (!a || !MATE[a[0]]) return;
        // (the nearest mate to its right, not yet taken: "L R L R" is two pairs, never L of one with R of the next)
        const j = heads.findIndex((h2, k) => { const b = chOf(h2); return k > i && !used.has(k) && b && b[0] === MATE[a[0]] && b[1] === a[1] && (groups[k] || '') === (groups[i] || ''); });
        if (j >= 0) { used.add(j); at.push([i, j]); }
      });
      return at;
    };
    // (a row's cells at their columns, a cell across several columns at none of them)
    const byColumn = (cells) => { const out2 = []; cells.forEach((c) => { const n = +(c.getAttribute && c.getAttribute('colspan') || 1); out2.push(n > 1 ? null : c); for (let k = 1; k < n; k++) out2.push(null); }); return out2; };
    all(document, '#tiles .pc, #tiles .tile, #pageExtra .tile').forEach((t) => {
      if (!shown(t)) return;
      const figs = all(t, '.pc-figs .trow, .trow').map((r) => (txt(r.querySelector('.tval')) + ' ' + txt(r.querySelector('.tunit'))).trim()).filter(Boolean);
      for (let i = 1; i < figs.length; i++) check(figs[0], figs[i], txt(t.querySelector('.pc-name, .tile-head')) || t.getAttribute('data-fig') || 'a card');
    });
    all(document, 'table').forEach((tb) => {
      if (!shown(tb)) return;
      const hr = all(tb, 'thead tr'), last = hr.length ? hr[hr.length - 1] : null;
      const heads = byColumn(kids(last)).map((c) => (c ? txt(c) : ''));
      const groups = hr.length > 1 ? byColumn(kids(hr[0])).map(() => '') : heads.map(() => '');
      if (hr.length > 1) { let col = 0; kids(hr[0]).forEach((c) => { const n = +(c.getAttribute && c.getAttribute('colspan') || 1); for (let k = 0; k < n; k++) groups[col + k] = txt(c) + '#' + col; col += n; }); }
      const at = pairsOf(heads, groups);
      if (!at.length) return;
      all(tb, 'tbody tr').forEach((tr) => {
        const cells = byColumn(kids(tr));
        at.forEach(([i, j]) => { if (cells[i] && cells[j]) check(txt(cells[i]), txt(cells[j]), txt(kids(tr)[0]).slice(0, 40) || 'a row'); });
      });
    });
    // (never the runs side by side: each run's figures there are as its record wrote them, what the comparison reads)
    all(document, '.table-scroll').forEach((box) => {
      const head = box.querySelector('.table-head');
      if (!head || !shown(box) || /(^| )compare-table( |$)/.test(box.className || '')) return;
      const at = pairsOf(kids(head).map(txt), []);
      if (!at.length) return;
      all(box, '.table-row').forEach((row) => { const cells = kids(row); at.forEach(([i, j]) => { if (cells[i] && cells[j]) check(txt(cells[i]), txt(cells[j]), txt(cells[0]).slice(0, 40) || 'a row'); }); });
    });
    return out;
  };
  QA.unreadable = () => {
    const out = [], txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const ownText = (el) => Array.prototype.some.call(el.childNodes, (n) => n.nodeType === 3 && n.textContent.trim());
    document.querySelectorAll('body *').forEach((el) => {
      if (!el.firstChild || !shown(el) || (el.closest && el.closest('.sr'))) return;      // (a screen reader's words: never drawn)
      const cs = getComputedStyle(el);
      const clips = cs.textOverflow === 'ellipsis' || ((cs.overflowX === 'hidden' || cs.overflowX === 'clip') && cs.whiteSpace === 'nowrap');
      if (!clips || el.scrollWidth <= el.clientWidth + 1) return;
      if (!ownText(el)) {
        // a box whose words are all in its children (a chip: a dot, a name, a line): those it hides past its edge are cut
        // with no ellipsis to show it, so no title excuses them
        const R = el.getBoundingClientRect(), lo = R.left + el.clientLeft, hi = lo + el.clientWidth;
        const hid = Array.prototype.find.call(el.querySelectorAll('*'), (k) => { if (!ownText(k) || !shown(k)) return false; const r = k.getBoundingClientRect(); return r.right > hi + 1 || r.left < lo - 1; });
        if (hid) out.push('cut off: “' + txt(hid).slice(0, 60) + '”');
        return;
      }
      const title = el.getAttribute('title') || (el.parentElement && el.parentElement.getAttribute('title')) || '';
      if (title.indexOf(txt(el).slice(0, 20)) < 0) out.push('cut off: “' + txt(el).slice(0, 60) + '”');
    });
    out.push(...QA.offEdges());
    out.push(...QA.cellsOverflow());
    out.push(...QA.boundsAndUnits());
    out.push(...QA.misaligned());
    out.push(...QA.unitsAsWritten());
    out.push(...QA.pairsApart());
    // a segmented button's words past its edge, over the control's frame or a line below it (docs/ui-rules.md, rule 2)
    document.querySelectorAll('.segs button').forEach((b) => {
      if (!b.firstChild || !shown(b) || !document.createRange) return;
      const q = document.createRange(); q.selectNodeContents(b);
      const r = q.getBoundingClientRect(), R = b.getBoundingClientRect();
      if (r.top < R.top - 1 || r.bottom > R.bottom + 1 || r.left < R.left - 1 || r.right > R.right + 1) out.push('out of its button: “' + txt(b) + '”');
    });
    // the readings' tiles, and those a page draws below its panels (the DAC page's [design 12.7, 12.10])
    document.querySelectorAll('#tiles .tile, #tiles .pc, #pageExtra .tile').forEach((t) => {
      if (!shown(t)) return;
      // (a card of Level & distortion: its figure's text carries its unit, "18.5 bits", and its reason sits in its foot)
      const R = t.getBoundingClientRect(), key = t.getAttribute('data-tile') || '', card = /(^| )pc( |$)/.test(t.getAttribute('class') || '');
      t.querySelectorAll('.tile-head span, .tval, .tunit, .tsub, .tfoot').forEach((el) => { const r = el.getBoundingClientRect(); if (r.width && (r.right > R.right + 1 || r.left < R.left - 1)) out.push('out of its tile (' + key + '): “' + txt(el).slice(0, 50) + '”'); });
      const figs = Array.prototype.map.call(t.querySelectorAll('.tval, .tsub'), (x) => x.textContent).join(' ');
      txt(t.querySelector('.tfoot')).split(' · ').forEach((seg) => { const k = /^([—<>](?:, [—<>])*):/.exec(seg); if (k && !k[1].split(', ').some((s) => figs.indexOf(s) >= 0)) out.push('a key to a sign that isn’t there (' + key + '): “' + seg.slice(0, 40) + '”'); });
      t.querySelectorAll('.trow').forEach((r) => {
        const v = txt(r.querySelector('.tval')), u = txt(r.querySelector('.tunit'));
        if (v && !/\d/.test(v) && u) out.push('a unit after a dash (' + key + '): “' + v + ' ' + u + '”');
        if (v && v.indexOf('—') >= 0 && !/\d/.test(v) && !txt(r.querySelector('.tsub')) && !(card && (txt(t.querySelector('.pc-why')) || txt(t.querySelector('.stand'))))) out.push('a dash with no reason beside it (' + key + ')');
        const word = card ? v && v.indexOf('—') < 0 && !/^(?:[<>≤≥] ?)?[−+-]?\d/.test(v) : /[A-Za-z]{3,}/.test(v.replace(/\b(of)\b/g, ''));
        if (QA.WORD_TILES.indexOf(key.replace(/#\d+$/, '')) < 0 && word) out.push('a word where a figure belongs (' + key + '): “' + v + '”');
      });
    });
    return out;
  };
  QA.looks = () => {
    const ui = QA.S.ui, pg = QA.page(), M = QA.isMeas(pg) ? QA.graph.model() : null;
    const read = (t, exact) => {
      if (!M || !M.cursor) return null;
      const save = ui.snap;
      if (exact) ui.snap = false;
      let c = null;
      try { c = M.cursor(t); } catch (e) { c = null; }
      ui.snap = save;
      return c ? { x: c.x, readings: c.parts.map((p) => p.t) } : null;
    };
    const z = M ? QA.zoom.stack(pg, M) : [];
    return {
      page: pg, layout: ui.arr, theme: ui.theme, appearance: QA.theme(), dates: ui.dates, mono: !!ui.mono, channels: { L: !!ui.showL, R: !!ui.showR }, snap: ui.snap !== false,
      guide: !!ui.guide, topic: ui.topic || null, explain: !!ui.explain, descriptions: QA.showWhy(), folded: Object.keys(ui.folded || {}),
      // a page drawn from its presentation: its cards by figure id (and the ones turned off), its step table's sort
      tilesOff: QA.present && QA.present.of(pg) ? ((ui.cardsOff || {})[pg] || []) : (ui.tilesOff || {})[pg] || [],
      tiles: Array.prototype.map.call(document.querySelectorAll('#tiles .tile[data-tile], #tiles .pc[data-fig]'), (e) => e.dataset.fig || e.dataset.tile),
      sort: Object.assign({}, ui.sort || {}, (ui.stepSort || {})[pg] ? { ['steps-' + pg]: { column: (ui.stepSort || {})[pg].col, descending: (ui.stepSort || {})[pg].dir < 0 } } : {}),
      plotHeight: QA.plotHeight(), find: ui.navFind || '',
      graph: M ? { kind: M.kind, title: M.title, view: QA.viewLabel(pg), xUnit: M.xUnit || null, yUnit: M.yUnit || null, x: [M.x.lo, M.x.hi], y: [M.y.lo, M.y.hi], log: !!M.x.log,
        zoomed: z.length, markers: (M.markers || []).map((k) => k.id), marker: ui.mk || null } : null,
      cursor: M && ui.cur !== null && ui.cur !== undefined ? read(ui.cur) : null,
      pins: M && M.cursor ? QA.pins.list(pg).map((x) => read(M.x.map(x), true)).filter(Boolean) : [],
    };
  };

  QA.applyState = (st) => onState(st);                          // (for the window's tests: a state as the long poll brings it)
  function onState(st) {
    const prev = QA.S.server;
    // (a state the server made before this window put another page on show, delivered after it: its view is the one
    // before, never put back over the one asked for; a state made since says the view itself)
    if (viewAsked && Date.now() - viewAskedAt > 3000) viewAsked = null;   // (another program moved the page since: follow it)
    // (a project closed meanwhile: the place its close put on show, never the page asked for in the project; one opened
    // meanwhile: its own page, never a place)
    if (viewAsked && prev && (prev.project && !st.project ? true : !prev.project && st.project && (viewAsked === 'projects' || viewAsked === 'analyzer'))) viewAsked = null;
    if (viewAsked && st.view) {
      if (st.view.page === viewAsked) viewAsked = null;
      else if (prev && prev.view) st.view = !prev.project && st.project ? { page: viewAsked } : prev.view;
    }
    QA.S.server = st;
    if (st.settingsNotBack) stopListening();                      // (nothing plays until they are back, through this computer neither)
    QA.askedDrawn();
    QA.stateAt = QA.nowMs();                                     // the times left in it count down from now (QA.left)
    QA.tell(prev, st);
    rev = st.rev;
    answerAsk(st);
    QA.newRunClears(prev, st);
    const page = st.view.page;
    const pid = (x) => (x && x.project ? x.project.path : null);
    // (the same project closed and opened again between two states is a change too: the program counts them)
    const switched = prev && (pid(prev) !== pid(st) || prev.projectChange !== st.projectChange);
    if (prev && (prev.view.page !== page || switched)) { QA.S.ui.cur = null; QA.S.ui.mk = null; QA.S.ui.del = null; }
    if (switched) { QA.S.ui.refused = null; QA.S.log = []; QA.S.results = {}; QA.S.resultsKey = {}; QA.S.overlayData = {}; QA.S.ui.delArm = null; QA.S.ui.sName = undefined; QA.S.ui.emptyAsk = false; QA.S.ui.recipeAsk = null; if (QA.S.ui.creator) QA.S.ui.creator.cancelArm = false; QA.S.ui.imported = null; QA.S.ui.wWired = null; projectsFollow(true); }
    QA.newWiring();                                                // (the chosen sequence changed or gone: a wiring answered for another kind of device goes at once)
    sheetsFollow(prev, st, switched);
    levelsKept(st, switched);
    charFollows(prev, st);
    if (!prev || switched || !QA.S.projects || JSON.stringify(prev.recent) !== JSON.stringify(st.recent)) fetchProjects();
    if (page === 'analyzer' && st.analyzer.connected && !QA.S.cal) fetchCal();
    if (!st.analyzer.connected) QA.S.cal = null;
    if (!st.project) { QA.render(); return; }                     // no project open: nothing else to fetch
    syncResults(page);
    syncOverlays(page);
    syncCompare(page);
    syncZoom(page);
    syncGrowing(st);
    if (QA.liveSync(st)) fetchLive();
    if (page === 'session') fetchLog();
    QA.render();
    if (QA.bannerDue(prev, st)) setTimeout(() => { const b = $('banners'); if (b && b.scrollIntoView) b.scrollIntoView({ block: 'nearest' }); }, 120);
  }
  // No sheet stays up over a project it was not opened for (0.54.0). The characterisation's sheet is for the analyzer with
  // no project open: a project opened or closed since it was opened closes it (its own count, QA.S.ui.charSheet.change:
  // the state that says of the close that opened it, or one from before, leaves it). A measurement's hookup sheet closes
  // with its project; where that project is open again, its ticks go, since the bench may have been rewired meanwhile.
  // One line says why.
  function sheetsFollow(prev, st, switched) {
    // (the same project by what it is, never by its place: one deleted and made again there is another)
    const was = prev && prev.project, now = st.project, same = !!(was && now && was.path === now.path && was.who === now.who);
    const why = now ? (same ? 'the project was opened again' : was ? 'another project was opened' : 'a project was opened')
      : was ? 'the project was closed' : 'a project was opened and closed';
    const cs = QA.S.ui.charSheet, sh = QA.S.ui.sheet;
    let say = '';
    if (cs && (cs.change === undefined || st.projectChange === undefined ? switched : st.projectChange > cs.change || (now && st.projectChange === cs.change))) {
      QA.S.ui.charSheet = null; say = 'The sheet closed because ' + why + '.';
    }
    if (sh && switched) {
      if (same) { sh.checks = sh.checks.map(() => false); sh.beforeOk = false; sh.hookupHeld = false; say = 'The checks were cleared because the project was opened again. Confirm the hookup again.'; }
      else { QA.closeSheet(); say = 'The sheet closed because ' + why + '.'; }
    }
    if (say) QA.toast(say, 9000);
  }
  // A dialog over the window (a sheet, the sequence editor and its question): as it opens the keyboard goes into it, to
  // its first control (the one it asks about first); while it is open Tab goes round within it (QA.trapKey); as it
  // closes the keyboard goes back to what opened it, found again by what it does (QA.focusKey). After each draw.
  const MODAL = '#sheet:not(.hidden) [aria-modal="true"], #creator:not(.hidden) [aria-modal="true"], #creator:not(.hidden) [role="alertdialog"]';
  // (the quit question over all: closing the window again while it is asked quits)
  QA.modalBox = () => { const q = document.querySelector('#sheet:not(.hidden) .quit-dialog'); if (q) return q; const all = document.querySelectorAll(MODAL); return all.length ? all[all.length - 1] : null; };
  const modalWas = { box: null, from: null };
  // (the first a dialog asks about: its first field; where it has none, its main button; never a button that quits,
  // cancels, closes, deletes or replaces, never an (i); in a question of the sequence editor the first button, which is
  // also what Return presses there); null where it has none of these
  const ENDS = /(?:^|-)(?:quit|cancel|close|delete|del|discard|remove|replace|overwrite|clear|forget|empty)(?:$|-)/;
  const firstIn = (box) => {
    const ok = (e) => e.getClientRects().length && e.tabIndex >= 0 && !e.disabled;
    const field = Array.prototype.find.call(box.querySelectorAll('input, select, textarea'), (e) => ok(e) && e.type !== 'hidden');
    if (field) return field;
    const safe = (e) => ok(e) && !e.classList.contains('info') && !e.classList.contains('danger')
      && (e.getAttribute('data-act') === 'quit-answer' ? e.dataset.v !== 'quit' : !ENDS.test(e.getAttribute('data-act') || ''));
    return Array.prototype.find.call(box.classList.contains('cr-ask') ? [] : box.querySelectorAll('.primary'), safe) || Array.prototype.find.call(box.querySelectorAll('button'), safe) || null;
  };
  // (outside the dialog: each sibling of it and of what holds it, up to the window, made inert and hidden from a reader,
  // but the lines said aloud and the hover line's box; what this made so is put back, and only that)
  const KEEP_OUT = ['sayPolite', 'sayAlert', 'saidTips', 'ckTipBox', 'infoPop', 'toast'];
  let shut = [];
  const shutOut = (box) => {
    shut.forEach((e) => { e.inert = false; e.removeAttribute('inert'); e.removeAttribute('aria-hidden'); });
    shut = [];
    if (!box) return;
    for (let x = box; x && x !== document.body; x = x.parentElement) {
      Array.prototype.forEach.call(x.parentElement ? x.parentElement.children : [], (sib) => {
        if (sib === x || KEEP_OUT.indexOf(sib.id) >= 0 || sib.tagName === 'SCRIPT' || sib.hasAttribute('inert')) return;
        sib.setAttribute('inert', ''); sib.setAttribute('aria-hidden', 'true'); shut.push(sib);
      });
    }
  };
  QA.modal = () => {
    if (!document.querySelectorAll) return;
    const box = QA.modalBox(), a = document.activeElement;
    if (box !== modalWas.box || (box && shut.some((e) => !document.contains(e)))) shutOut(box);
    if (box && modalWas.box !== box) {
      // (what opened the first of them: a dialog drawn again, or another over it, keeps it)
      if (!modalWas.box) modalWas.from = a && !box.contains(a) ? QA.focusKey(a) : null;
      modalWas.box = box;
      if (!box.contains(a)) {
        const f = firstIn(box) || box;                     // (a dialog with nothing to take the keyboard first: itself)
        if (f === box && !box.hasAttribute('tabindex')) box.setAttribute('tabindex', '-1');
        f.focus({ preventScroll: true });
      }
    } else if (!box && modalWas.box) {
      const from = modalWas.from;
      modalWas.box = null; modalWas.from = null;
      if (QA.S.ui.topicIn) { QA.S.ui.topic = null; QA.S.ui.topicIn = null; QA.S.ui.topicFrom = null; QA.render(); }      // (its topic gone with it)
      // (what had the keyboard in it may still be named so while its box is hidden: gone all the same)
      if (!a || a === document.body || !document.contains(a) || !a.getClientRects().length) QA.focusAgain(from);
    }
  };
  QA.trapKey = (e) => {
    if (e.key !== 'Tab' || e.metaKey || e.ctrlKey || e.altKey) return false;
    const box = QA.modalBox();
    if (!box) return false;
    const all = Array.prototype.filter.call(box.querySelectorAll('input, select, textarea, button, [tabindex], summary, a[href]'), (x) => !x.disabled && x.tabIndex >= 0 && x.getClientRects().length);
    if (!all.length) return false;
    const i = all.indexOf(document.activeElement);
    if (i >= 0 && !(e.shiftKey ? i === 0 : i === all.length - 1)) return false;           // (within it: as Tab goes)
    (e.shiftKey ? all[all.length - 1] : all[0]).focus();
    return true;
  };
  // A menu open (a details.menu): Escape shuts it and the keyboard goes back to its head
  QA.menuKey = (e) => {
    if (e.key !== 'Escape' || !e.target || !e.target.closest) return false;
    const d = e.target.closest('details.menu[open]');
    if (!d) return false;
    d.open = false;
    const s = d.querySelector('summary');
    if (s) s.focus();
    return true;
  };
  // What changed in the state, said (QA.say): a job started, stopped, failed or waiting for the person, and a run's end
  // (said once the page shows it: QA.tellEnded, as the banners' words are); an error, a warning that stays; the
  // analyzer connected or not. Never of the first state, nor of a project opened (what is on show then is the page's,
  // read as the page is).
  QA.tell = (prev, st) => {
    if (!prev || !st || (prev.project ? prev.project.path : null) !== (st.project ? st.project.path : null)) return;
    const j = st.job, pj = prev.job, after = QA.S.ui.tellAfter || (QA.S.ui.tellAfter = []);
    const head = (x) => (x.kind === 'characterise' ? 'Characterising the analyzer' : QA.progressHead(x));
    const was = QA.jobActive(pj), now = QA.jobActive(j), fresh = !!j && (!pj || pj.id !== j.id);
    // (by the job's identity: a job first seen running, or first seen already ended, is said)
    if (now && fresh) QA.say(head(j) + ': Running');
    const ended = !!j && !now && ((fresh && ['done', 'failed', 'cancelled'].indexOf(j.state) >= 0) || (was && pj.id === j.id));
    if (ended) {
      if (j.kind === 'capture' && j.state === 'done') QA.say(head(j) + ': finished');
      else if (j.state === 'cancelled') QA.say(head(j) + ': Stopped');
      else if (j.state === 'failed') QA.say(head(j) + ': ' + (j.error || 'failed'), true);
      else if (j.kind === 'characterise') after.push(() => { const b = document.querySelector('#banners .char-ending .grow'); QA.say(b ? b.textContent : head(j) + ': done'); });
      else if (j.state === 'done') QA.S.ui.tellEnd = { page: (j.progress || {}).measurement || (j.measurements || [])[0], runs: j.runIds || [], at: Date.now() };
    }
    // (a pause for the person: the whole of what it asks, as the banner says it)
    if (j && j.state === 'waiting' && j.prompt && !(pj && pj.id === j.id && pj.state === 'waiting' && JSON.stringify(pj.prompt) === JSON.stringify(j.prompt))) {
      after.push(() => { const b = document.querySelector('#banners .banner.wait .grow'); if (b) QA.say(b.textContent); });
    }
    // (live readings started and stopped, by the page's name)
    const lv = (x) => (x && x.live && x.live.measurement ? x.live.measurement : null);
    if (lv(st) && lv(st) !== lv(prev)) QA.say((QA.titles[lv(st)] || '') + ': Continuous');
    if (!lv(st) && lv(prev)) QA.say((QA.titles[lv(prev)] || '') + ': Stopped');
    // (an error, once: not again where the failure that brought it was said)
    if (st.error && st.error !== prev.error && !(ended && j.state === 'failed' && String(st.error).indexOf(j.error || '\u0000') >= 0)) QA.say(st.error, true);
    if (st.settingsNotBack && !prev.settingsNotBack) QA.say(st.settingsNotBack.text, true);
    // (a warning that stays, once a run: its count going up within the run is not said again)
    // (the run a warning is said once in: the live session while one runs, else the job)
    const run = st.live && st.live.measurement ? 'live:' + String(st.live.id || st.live.measurement) : (j && j.id) || 'none';
    const al = st.alerts || {}, pal = prev.alerts || {}, told = QA.S.ui.alertsSaid || (QA.S.ui.alertsSaid = {});
    Object.keys(al).forEach((k) => {
      if (!al[k] || (pal[k] && pal[k].count === al[k].count) || told[k] === run) return;
      told[k] = run;
      after.push(() => { const b = document.querySelector('#banners [data-kind="' + k + '"]'), w = b && b.closest('.banner'); if (w) QA.say(w.querySelector('.grow').textContent, k === 'inputLimit'); });
    });
    if (!!st.analyzer.connected !== !!prev.analyzer.connected) QA.say(st.analyzer.connected ? (st.analyzer.demo ? 'Demo' : 'QA403') : 'Not connected');
  };
  // A run that ended, said once its page shows it: the page's title and the whole line under it as the title block
  // shows it (its flags where it has any); on another page, the page's title and the run's id; its results not come in
  // twenty seconds, the page's title and "finished", never nothing
  QA.tellEnded = () => {
    (QA.S.ui.tellAfter || []).splice(0).forEach((f) => f());       // (what is said in the words the page now shows)
    const t = QA.S.ui.tellEnd;
    if (!t) return;
    const page = QA.page(), r = QA.resultsOn(t.page), title = QA.titles[t.page] || '';
    if (Date.now() - t.at > 20000) { QA.S.ui.tellEnd = null; QA.say(title + ': finished'); return; }
    if (page === t.page && !(r && r.runId && t.runs.indexOf(r.runId) >= 0)) {
      if (!t.timer) t.timer = setTimeout(() => { t.timer = null; QA.render(); }, 20500);        // (asked again at the limit)
      return;
    }
    QA.S.ui.tellEnd = null;
    if (page !== t.page) { QA.say(title + ': ' + (t.runs[t.runs.length - 1] || 'finished')); return; }
    const tb = document.getElementById('titlebar'), text = tb ? Array.prototype.map.call(tb.querySelectorAll('.tb-text > .sub'), (x) => x.textContent).join('. ') : '';
    QA.say(title + ': ' + (text || 'finished'));
  };
  // A new run (any job, or live mode) starts: what the run before left on the screen goes (the owner, 26 November): the
  // message at the bottom (a refusal), an error once dismissed (so the next one shows), the characterisation's ending.
  // The app clears its own error and warnings, saying each in the log; the run on show keeps its checks in its record,
  // and the banners hide them while a later job runs (QA.staleChecks).
  // A start is told by the job's or live session's id, whatever state it is first seen in (a fast job seen only once it
  // has ended, live mode replaced by another).
  QA.newRunClears = (prev, st) => {
    const j = st && st.job, pj = prev && prev.job;
    const started = !!(prev && j && (!pj || pj.id !== j.id || pj.created !== j.created));
    const lid = (x) => (x && x.live && x.live.measurement ? String(x.live.id || x.live.measurement) : '');
    const live = !!(prev && lid(st) && lid(st) !== lid(prev));
    if (!started && !live) return false;
    const ui = QA.S.ui;
    if (ui.toast) { ui.toast = null; clearTimeout(QA._toastT); }
    ui.dismissed = null;
    if (pj && pj.kind === 'characterise') QA.charEndPut(pj);          // the last characterisation's ending: put away
    return true;
  };
  // the characterisation's ending put away: kept with the window's own memory, so it isn't shown again on reopening
  QA.charEndSeen = () => { if (QA.S.ui.charEndSeen === undefined) { try { QA.S.ui.charEndSeen = localStorage.getItem('qa403-char-end') || ''; } catch (e) { QA.S.ui.charEndSeen = ''; } } return QA.S.ui.charEndSeen; };
  QA.charEndPut = (j) => { QA.S.ui.charEndSeen = QA.charEndKey(j); try { localStorage.setItem('qa403-char-end', QA.S.ui.charEndSeen); } catch (e) { /* private mode */ } };
  // The banner over the page is brought into view when a recipe starts and whenever a job stops to wait for the person
  // (a new prompt): the page may be scrolled down to the card Run was pressed on, and what to do next is in the banner.
  QA.bannerDue = (prev, st) => {
    const j = st && st.job, pj = prev && prev.job;
    if (!j || !QA.jobActive(j)) return false;
    const fresh = !pj || pj.id !== j.id;
    if (fresh && j.kind === 'recipe') return true;
    return j.state === 'waiting' && (fresh || pj.state !== 'waiting' || JSON.stringify(pj.prompt) !== JSON.stringify(j.prompt));
  };

  // A sweep's points while its job runs: fetched as the count in the job's progress goes up (only what is new), dropped
  // when the job ends or begins another curve. The graph draws them in place of the last run until the result arrives.
  let growBusy = false;
  function syncGrowing(st) {
    const j = st.job, p = j && j.progress;
    if (!QA.jobActive(j) || !p || !p.points) {
      if (QA.S.growing && (!QA.jobActive(j) || (p && p.series !== QA.S.growing.series))) { QA.S.growing = null; QA.graph.invalidate(); }
      return;
    }
    const g = QA.S.growing && QA.S.growing.job === j.id && QA.S.growing.series === p.series ? QA.S.growing : null;
    const have = g ? g.points.length : 0;
    if (have >= p.points || growBusy) return;
    growBusy = true;
    QA.get('/api/v1/jobs/' + j.id + '/points', { after: have, series: p.series }).then((r) => {
      growBusy = false;
      const cur = QA.S.server && QA.S.server.job;
      if (!cur || cur.id !== j.id || !QA.jobActive(cur)) return;
      const base = r.after && g && r.series === g.series ? g.points.slice(0, r.after) : [];
      QA.S.growing = { job: j.id, series: r.series, meas: r.measurement, unit: r.xUnit, readings: r.readings || {}, points: base.concat(r.points) };
      QA.graph.invalidate();
      QA.render();
      if (cur.progress && (cur.progress.series !== r.series || cur.progress.points > QA.S.growing.points.length)) syncGrowing(QA.S.server);
    }).catch(() => { growBusy = false; });
  }

  // The run on show for a measurement: fetched again whenever it, or a setting that changes its analysis, changes.
  const inflight = {};
  const resultsKey = (st, page) => {
    const sch = QA.S.schema && QA.S.schema.groups[page];
    const g = {};
    Object.keys(st.settings[page]).forEach((k) => { if (!sch || !sch[k] || sch[k].kind !== 'view') g[k] = st.settings[page][k]; });
    const pass = st.job && st.job.kind === 'repeat' && st.job.measurements[0] === page ? st.job.cycle : 0;       // each pass of a repeat is new
    return JSON.stringify([st.project ? st.project.path : '', st.current[page], (st.stamps || {})[page] || 0, g, st.settings.limits, st.settings[page].fscale || 0, st.settings.moreLimits || 0, st.settings.speaker ? st.settings.speaker.name + st.settings.speaker.points.length : 0, st.settings.session.dut, (st.settings.noise || {}).mains || 0, pass, st.baseline ? st.baseline.at : 0, dacAnalysis(st, page), (st.analysisMode || {})[page] || 0,
      // (before a first run: the empty cards a DAC run of the page gives follow the source, the format and the capture)
      st.current[page] ? 0 : ((st.settings.dac || {}).source || '') + '|' + ((st.settings.dac || {}).format || '') + '|' + ((st.settings.dac || {}).capture || '')]);
  };
  // A page that can show a DAC's generic result is analysed with the dac group's analysis settings too (its band edge
  // [AES17 4.3], the notch's Q [AES17 5.2.8; design Decision 8], the clock's gate [design 8.4]): a change to one of
  // them fetches the run on show again, as a change on the page does
  const dacAnalysis = (st, page) => {
    if (QA.DAC_ONLY.indexOf(page) < 0 && QA.DAC_CAPABLE.indexOf(page) < 0) return 0;
    const sch = (QA.S.schema && QA.S.schema.groups.dac) || {}, d = st.settings.dac || {}, out = {};
    Object.keys(d).forEach((k) => { if (sch[k] && sch[k].kind === 'analysis') out[k] = d[k]; });
    return out;
  };
  // The page's results for a measurement are fresh when they were fetched for the run on show and today's settings: only
  // then do the film strip and the navigator take the run's figure and verdict from them (C2).
  QA.resultsKey = resultsKey;
  QA.resultsFresh = (page) => !!QA.S.results[page] && QA.S.resultsKey[page] === resultsKey(QA.S.server, page);
  async function syncResults(page) {
    if (!QA.isMeas(page)) return;
    const key = resultsKey(QA.S.server, page);
    if (QA.S.resultsKey[page] === key || inflight[page] === key) return;
    if (gaveUp[page] === key) return;                // (five tries failed for this very selection: asked again only once it changes)
    if (gaveUp[page] !== undefined) { delete gaveUp[page]; retries[page] = 0; }     // (a new selection: its own five tries)
    inflight[page] = key;
    const cur = QA.S.server.current[page], failed = QA.S.resultsFailed || (QA.S.resultsFailed = {});
    try {
      // (answered at once: what its recording still has to give, an analysis again, a DAC tone's spectrum, the columns
      // for another axis, is read off the window's path and said in place, `reading`; the stamp moves when it is in)
      const r = await QA.get('/api/v1/results/' + page, { wait: 0 });
      // a reply for a selection since left (another run, another mode, a setting changed meanwhile) is dropped
      if (resultsKey(QA.S.server, page) !== key || (r.runId && r.runId !== QA.S.server.current[page])) {
        if (inflight[page] === key) delete inflight[page];
        // (the selection moved while it was asked, or the reply is another run's: asked again, as a failed request is,
        // a few times; then the page says the run could not be read)
        askAgain(page, cur, failed);
        QA.render();
        return;
      }
      // (a run that kept no results stays what is on show: the page says so and offers its recording to be read)
      QA.S.results[page] = r.results || (r.noResults && r.runId) ? r : null;
      // (before the first run: the cards a DAC run of the page gives, kept apart from the results, which stay none)
      (QA.S.planned || (QA.S.planned = {}))[page] = !r.runId && r.planned ? { key, planned: r.planned } : null;
      QA.S.resultsKey[page] = key;
      delete failed[page];
      // (the readings' names, for the limits: the check page draws nothing of them, so it is not drawn again for them)
      // (asked without waiting: never a request held on a read, so quick changes can't take every connection)
      if (r.results) QA.get('/api/v1/results/' + page + '/readings', { wait: 0 }).then((rd) => { if (QA.S.resultsKey[page] === key) { QA.S.readings[page] = rd; if (page !== 'dac') QA.render(); } }).catch(() => {});
    } catch (e) {
      QA.report('results', e); failed[page] = cur;      // the page says the run couldn't be read, and asks again shortly
      askAgain(page, cur, failed);
    }
    if (QA.S.resultsKey[page] === key) retries[page] = 0;
    if (inflight[page] === key) delete inflight[page];
    QA.render();
  }
  const retries = {}, gaveUp = {};
  // one limit for asking again, whatever the reason: five times, a little later each time, while the page is on show
  // and its results are not yet the selection's; past it, the page says the run could not be read
  const askAgain = (page, cur, failed) => {
    const n = (retries[page] = (retries[page] || 0) + 1);
    if (n > 5) { failed[page] = cur; gaveUp[page] = resultsKey(QA.S.server, page); return; }
    setTimeout(() => { if (QA.S.server && QA.S.server.view && QA.S.server.view.page === page && QA.S.resultsKey[page] !== resultsKey(QA.S.server, page)) syncResults(page); }, 500 * n);
  };
  QA.askAgainLimit = 5;
  QA.asking = (page) => inflight[page] !== undefined;            // (its results asked for, and not here yet)
  QA.syncResults = (page) => syncResults(page);                 // (for the window's tests: a page's results asked for)

  // A zoomed spectrum: the stretch on show, fetched at full resolution (once per run and box).
  const zoomBusy = {};
  QA.zoomReading = (page) => (!!zoomBusy[page] && zoomBusy[page] === QA.zoomDataKey(page)) || !!(QA.S.zoomData && QA.S.zoomData[page] && QA.S.zoomData[page].waitRead && QA.S.zoomData[page].key === QA.zoomDataKey(page));
  async function syncZoom(page) {
    if (['thd', 'noise', 'gen', 'imd'].indexOf(page) < 0 || (QA.S.live && QA.S.live.measurement === page)) return;
    const key = QA.zoomDataKey(page), box = QA.zoomBox(page), r = QA.S.results[page];
    QA.S.zoomData = QA.S.zoomData || {};
    // a DAC's generic graph has no spectrum to fetch finer, but its page drawn from its presentation has one tone's,
    // drawn from its raw capture where it was kept
    const P = QA.present && QA.present.of(page), st = P && P.source === 'dac' && QA.present.view(page) === 'spectrum' ? QA.present.stim(page) : null;
    if (!key || !box || !r || !r.runId || !QA.S.resultsKey[page]) return;
    if (QA.isGeneric(r.results) && !(st && r.display && r.display.spectrum && r.display.spectrum[st.id])) return;
    const zd = QA.S.zoomData[page];
    if (zd && zd.key === key && zd.waitRead && QA.readingOf(page, 'zoom', r.runId)) return;    // (asked again once its read ends)
    if ((zd && zd.key === key && !zd.waitRead) || zoomBusy[page] === key) return;
    zoomBusy[page] = key;
    QA.render();                                          // (the graph says the stretch is being read)
    try {
      const q = { fmin: box.x0, fmax: box.x1 };
      if (P) q.analysis = P.mode.analysis;
      if (st) q.stimulus = st.id;
      q.run = r.runId;                                    // the run this zoom belongs to, never whichever is on show by then
      q.wait = 0;                                         // (the window's form: never a request held on a read)
      const z = await QA.get('/api/v1/results/' + page + '/spectrum', q);
      if (QA.zoomDataKey(page) === key) { QA.S.zoomData[page] = { key, sp: z.spectrum }; QA.graph.invalidate(); }
    } catch (e) {
      // (a late refusal never wipes a newer zoom; one whose read is at work or held is asked again once it ends)
      const waiting = e && (e.code === 'still_reading' || e.code === 'held_for_measurement');
      if (QA.zoomDataKey(page) === key) QA.S.zoomData[page] = { key, sp: null, waitRead: waiting };
    }
    if (zoomBusy[page] === key) delete zoomBusy[page];
    QA.render();
  }
  // A zoom made in the window (a drag, Back, a script's zoom) fetches its stretch at once: before, the fetch waited for the
  // state poll's next return, up to 20 s when nothing else changed.
  ['push', 'back', 'reset'].forEach((k) => { const f = QA.zoom[k]; QA.zoom[k] = (page, M, box) => { f(page, M, box); syncZoom(page); }; });

  // The table of runs side by side: fetched when the run on show, the runs laid over the graph, or a setting that changes
  // the page's analysis or limits change (every run in it is analysed as the page is set, as the overlays are).
  async function syncCompare(page) {
    if (!QA.isMeas(page)) return;
    const st = QA.S.server, ov = (st.overlays[page] || []).filter((id) => id !== st.current[page]);
    if (!ov.length || !st.current[page]) { delete QA.S.compare[page]; return; }
    const mode = (st.analysisMode || {})[page] || null;               // the server's: the mode of the run on show now
    // (as the page shows its run; a read of the run on show landing is not a change of the table: its stamp less that)
    const key = JSON.stringify([st.project ? st.project.path : '', st.current[page], ov, overlayKey(st, page), mode]);
    const c = QA.S.compare[page];
    // (a table waiting for reads: asked again once none of the page's is at work or held)
    if (c && c.key === key && !(c.waiting && !(st.reading || []).some((x) => x.page === page)) ) return;
    QA.S.compare[page] = { key, t: null };          // the previous selection's table is not shown under this one
    try {
      const q = Object.assign({ wait: 0 }, mode === 'as measured' ? { analysis: 'measured' } : {});    // (never held on a read)
      const t = await QA.get('/api/v1/compare/' + page, q);
      if (QA.S.compare[page] && QA.S.compare[page].key === key) QA.S.compare[page].t = t;
    } catch (e) {
      if (e && (e.code === 'still_reading' || e.code === 'held_for_measurement')) { if (QA.S.compare[page] && QA.S.compare[page].key === key) QA.S.compare[page].waiting = true; }
      else QA.report('compare', e);
    }
    QA.render();
  }
  // The runs laid over the graph: each fetched as the page shows its own run (as measured, or analysed again as the page
  // is set), off the window's path (an overlay analysed again reads its recording: the legend says so). Keyed by the
  // page's settings, limits and mode, never by a read of the run on show landing (that moves its stamp, not theirs).
  const overlayKey = (st, page) => {
    const k = JSON.parse(resultsKey(st, page));
    k[2] = ((st.stamps || {})[page] || 0) - ((st.readsLanded || {})[page] || 0);
    return JSON.stringify(k) + '|' + ((st.analysisMode || {})[page] || '');
  };
  QA.overlayKey = (page) => (QA.S.server ? overlayKey(QA.S.server, page) : null);
  // How an overlay stands: drawn; reading (its recording analysed again); fetching (as measured, on its way); failed
  // (why); none (nothing to draw in this view, why). Never drawn with an analysis fetched before the page changed.
  QA.overlayState = (page, id, M) => {
    const o = QA.S.overlayData[id];
    const rd = QA.readingOf(page, 'overlay', id);
    if (!o || o.loading || o.waitRead) return { state: rd ? (rd.state === 'held' ? 'held' : 'reading') : 'fetching' };
    if (o.failed) return { state: 'failed', why: o.failed };
    if (!o.res) return { state: 'none', why: o.why || 'it saved no results' };
    const off = M && M.ovLeftOut ? M.ovLeftOut.find((x) => x.id === id) : null;
    if (off) return { state: 'none', why: off.why };
    if (!M) return { state: 'none', why: 'no graph of the run on show' };
    if (M.ovDrawn && M.ovDrawn.indexOf(id) < 0) return { state: 'none', why: 'this view has no lines to lay on' };
    return { state: 'drawn' };
  };
  async function syncOverlays(page) {
    if (!QA.isMeas(page)) return;
    const st = QA.S.server;
    const mode = (st.analysisMode || {})[page] || null;                 // the server's: the mode of the run on show now
    const key = overlayKey(st, page);
    (st.overlays[page] || []).forEach((id) => {
      const o = QA.S.overlayData[id];
      if (o && o.key === key && o.loading && o.loading !== key) delete o.loading;     // (back to what it holds: a later reply is stale)
      // (one whose read was at work or held when asked: asked again once the state no longer lists its read)
      if (o && o.waitRead === key && !o.loading && QA.readingOf(page, 'overlay', id)) return;
      if (o && (o.key === key || o.loading === key) && !(o.waitRead === key && !o.loading)) return;
      QA.S.overlayData[id] = Object.assign({}, o || {}, { loading: key });
      // an overlay as the page shows its own run: as measured, or analysed again; in the window's form, never a request
      // held on its read (409 still_reading or held_for_measurement at once)
      QA.get('/api/v1/runs/' + id + '/results', Object.assign({ wait: 0 }, mode === 'as measured' ? { analysis: 'measured' } : {})).then((r) => {
        // a reply for a key since left (another mode, a setting changed, or changed back meanwhile) is dropped
        if (!QA.S.overlayData[id] || QA.S.overlayData[id].loading !== key || overlayKey(QA.S.server, page) !== key) return;
        QA.S.overlayData[id] = { key, page: r.measurement, id, created: r.created, res: r.results, eg: typeof r.extGainShown === 'number' ? r.extGainShown : null, under: r.measuredUnder || [],
          why: r.results ? null : r.noResults ? 'only its summary figures were saved, no curves' : 'nothing in it to draw' };
        QA.graph.invalidate();
        QA.render();
      }).catch((e) => {                                  // said in the legend; asked again when the page changes
        if (QA.S.overlayData[id] && QA.S.overlayData[id].loading === key && e && (e.code === 'still_reading' || e.code === 'held_for_measurement')) {
          QA.S.overlayData[id] = Object.assign({}, QA.S.overlayData[id], { waitRead: key });
          delete QA.S.overlayData[id].loading;
          QA.render();
          return;
        }
        QA.report('overlay', e);
        if (QA.S.overlayData[id] && QA.S.overlayData[id].loading === key) QA.S.overlayData[id] = { key, id, page, res: null, failed: String((e && e.message) || e).replace(/\.$/, '') };
        QA.render();
      });
    });
  }

  // Live mode's view in the window, QA.S.live: the newest result of the session that runs, or of the one whose view is
  // held after it stopped (state liveFrozen: then QA.S.live.stopped is that, and the page draws it as the last update
  // left it). Let go of when neither is there or another session's is. True when a newer result is to be fetched, or
  // Level & distortion's as it is held: drawn with the settings it stopped with, which a change just before Stop may not have reached.
  const heldNew = () => { const L = QA.S.live; return !!(L && L.stopped && L.measurement === 'thd' && !(L.live || {}).stopped); };
  QA.liveSync = (st) => {
    const on = st.live && st.live.measurement ? st.live : null, src = on || st.liveFrozen || null;
    if (QA.S.live && (!src || QA.S.live.measurement !== src.measurement || QA.S.live.id !== src.id)) { QA.S.live = null; QA.S.liveSeq = 0; }
    if (QA.S.live) QA.S.live.stopped = on ? null : src;
    return !!src && (src.seq > QA.S.liveSeq || heldNew());
  };
  let liveBusy = false;
  // (an answer is the session's it was asked for: one that comes once another is there, Continuous started again after Stop, is let go of)
  const liveSrc = () => QA.S.server.live || QA.S.server.liveFrozen, sameLive = (a, b) => !!a && !!b && a.measurement === b.measurement && a.id === b.id;
  async function fetchLive() {
    if (liveBusy) return;
    liveBusy = true;
    try {
      const asked = liveSrc();
      const r = await QA.get('/api/v1/live/latest', { after: heldNew() ? 0 : QA.S.liveSeq });
      const L = r.latest, on = QA.S.server.live, srv = liveSrc();
      if (L && sameLive(asked, srv)) {
        QA.S.live = { measurement: srv.measurement, id: srv.id, results: L, verdict: L.verdict, seq: L.live ? L.live.seq : 0, live: L.live, stopped: on ? null : srv };
        QA.S.liveSeq = QA.S.live.seq;
      }
    } catch (e) { QA.report('live', e); }
    liveBusy = false;
    QA.render();
    const srv = liveSrc();
    if (srv && (srv.seq > QA.S.liveSeq || heldNew())) setTimeout(fetchLive, 30);
  }

  // The analyzer's own figures (QA.S.char): read again when what they depend on changes (the unit, its rate, the wiring,
  // the ceiling and what is tested, the source, a characterisation or baseline kept); and when a characterisation ends, its ending and readout shown
  const charKey = (st) => JSON.stringify([st.analyzer.connected, st.analyzer.unitLabel || '', st.analyzer.rate || 0, st.project ? st.project.path : '',
    ((st.settings || {}).path || {}).mode || '', ((st.settings || {}).path || {}).in || '', ((st.settings || {}).session || {}).ceiling || 0,
    st.baseline ? st.baseline.at : '', st.job && (st.job.kind === 'characterise' || st.job.kind === 'check384') ? st.job.id + st.job.state : '',
    ((st.settings || {}).dac || {}).source || '', ((st.settings || {}).session || {}).dut || '', ((st.settings || {}).dac || {}).capture || '',
    st.analyzer.firmware || '', (st.capture384 || {}).case || '', (st.capture384 || {}).checkedAt || '']);
  QA.charKey = charKey;
  // each answer taken only if no later one was asked for meanwhile: a late one never puts back a state that has passed
  // (`sheet`: the answer the characterisation sheet opens on is taken too while a later one is still on its way, where
  // nothing later has been taken: the figures it would else be drawn from are those of before it was asked for, of the
  // project just closed, whose Generator level limit greyed levels; the later answer follows as ever)
  let charSeq = 0, charGot = 0;
  QA.charAsk = () => ++charSeq;
  // (the open sheet's level and its ticks are held to it at once: QA.charSettle)
  QA.charTake = (n, C, sheet) => {
    const last = n === charSeq;
    if (C && (last || (sheet && n > charGot))) { charGot = n; QA.S.char = C; if (QA.S.ui.charSheet) QA.charSettle(QA.S.ui.charSheet); }
    return last;
  };
  async function fetchChar() {
    const n = QA.charAsk();
    try { QA.charTake(n, await QA.get('/api/v1/analyzer/characterisation')); } catch (e) { if (n === charSeq) QA.report('characterisation', e); }
    QA.render();
  }
  QA.fetchChar = fetchChar;
  // The analyzer's own 384 kHz check (QA.S.c384): read again when the analyzer, its firmware or the check's job changes
  const c384Key = (st) => JSON.stringify([st.analyzer.connected, st.analyzer.unitLabel || '', st.analyzer.firmware || '',
    (st.capture384 || {}).case || '', (st.capture384 || {}).checkedAt || '', st.job && st.job.kind === 'check384' ? st.job.id + st.job.state : '']);
  async function fetchC384() {
    try { QA.S.c384 = await QA.get('/api/v1/analyzer/check384'); } catch (e) { QA.report('384 kHz check', e); }
    QA.render();
  }
  QA.fetchC384 = fetchC384;
  function c384Follows(st) {
    const k = c384Key(st);
    if (k !== QA.S.c384Key) { QA.S.c384Key = k; fetchC384(); }
  }
  function charFollows(prev, st) {
    c384Follows(st);
    const j = st.job, pj = prev && prev.job;
    if (j && j.kind === 'characterise' && !QA.jobActive(j) && pj && pj.id === j.id && QA.jobActive(pj)) {
      // it ended: never in silence (its ending stays up until put away; seen ending here, the readout opens too)
      if ((j.results || [])[0] && j.results[0].readout) QA.S.ui.charView = { job: j.id };
    }
    const k = charKey(st);
    if (k !== QA.S.charKey) { QA.S.charKey = k; fetchChar(); }
  }
  async function fetchCal() {
    try { QA.S.cal = await QA.get('/api/v1/calibration'); } catch (e) { QA.report('calibration', e); }
    QA.render();
  }
  let logBusy = false;
  async function fetchLog() {
    if (logBusy) return;
    logBusy = true;
    try {
      const after = QA.S.log.length ? QA.S.log[QA.S.log.length - 1].n : 0;
      const r = await QA.get('/api/v1/log', { after });
      if (r.log.length) QA.S.log = QA.S.log.concat(r.log).slice(-200);
    } catch (e) { QA.report('log', e); }
    logBusy = false;
    QA.render();
  }
  async function fetchProjects() {
    const was = JSON.stringify(QA.projectsKnown());
    try { QA.S.projects = await QA.get('/api/v1/projects'); } catch (e) { QA.report('projects', e); }
    projectsFollow(JSON.stringify(QA.projectsKnown()) !== was);
    QA.render();
  }
  // The window of projects after its list, or the open project, changed: a tick stays only with the project it was given to, and
  // Delete, if it asked to be clicked again, asks afresh (what it named is no longer what is shown)
  function projectsFollow(changed) {
    const x = QA.S.ui.projects;
    if (!x) return;
    if (changed) x.arm = x.lost = null;
    const keep = {};
    QA.projectsTicked().forEach((p) => { keep[p.path] = x.pick[p.path]; });
    x.pick = keep;
  }

  // -- rendering ---------------------------------------------------------------------------------------------------------------
  function show(id, on) { const el = $(id); if (el) el.classList.toggle('hidden', !on); return el; }
  // Imported simulations' curves: fetched once each, when shown
  QA.S.refData = QA.S.refData || {};
  const refLoading = {};
  function loadRefs() {
    (QA.S.server.references || []).filter((r) => r.shown && !QA.S.refData[r.id] && !refLoading[r.id]).forEach((r) => {
      refLoading[r.id] = true;
      QA.get('/api/v1/references/' + r.id).then((d) => { QA.S.refData[r.id] = d; QA.graph.invalidate(); QA.render(); }).catch(QA.fail).finally(() => { delete refLoading[r.id]; });
    });
  }

  // Graph first (the fourth arrangement): on a measurement's page the graph stands ahead of the cards, everything else as
  // with the settings on the right; not on the DAC check page, whose verdict and summary come first in every arrangement
  // (nor where the graph has nothing to draw: no run yet, a run kept without results or with no graph, another being read; a measurement
  // in progress, live, or its view held after it stopped counts as something)
  QA.graphHas = (page) => {
    const r = QA.resultsOn(page), st = QA.S.server || {}, j = st.job;
    // (a measurement of the page started counts from the moment it starts, before its first block arrives: a job
    // "Starting" names no measurement yet, its list does; live mode from the moment the app says it is on)
    const now = j && j.progress && j.progress.measurement ? j.progress.measurement : j ? (j.measurements || [])[(j.progress && j.progress.index) || 0] : null;
    const started = !!(QA.jobActive && QA.jobActive(j) && now === page) || !!(st.live && st.live.measurement === page);
    return !!((r && r.results && !(QA.graph && QA.graph.none && QA.graph.none(page))) || started || QA.measuring(page) || (QA.S.live && QA.S.live.measurement === page) || (st.liveFrozen && st.liveFrozen.measurement === page)
      || (QA.S.growing && QA.S.growing.meas === page));
  };
  QA.graphFirst = (page) => QA.S.ui.arr === 'D' && page !== 'dac' && QA.graphHas(page);
  // the graph's place in the markup: after the readings (its place in index.html), or, with the graph first, between
  // the run's notices (#tilesHead) and the readings; moved only when its place changes, so nothing in it is redrawn
  // (a control of the graph that had the keyboard keeps it: moved, it would lose it)
  function placeGraph(ahead) {
    const g = $('graph'), t = $('tiles');
    if (!g || !t || !t.parentNode) return;
    const moves = ahead ? g.nextElementSibling !== t : t.nextElementSibling !== g;
    if (!moves) return;
    const a = document.activeElement, had = !!a && a !== document.body && g.contains(a);
    t.parentNode.insertBefore(g, ahead ? t : t.nextSibling);
    if (had && a.isConnected && document.activeElement !== a) a.focus({ preventScroll: true });
  }
  // The settings column in the markup where the page shows it (the keyboard and a screen reader meet it there): after
  // the results where the arrangement stands it after them (on the right, the graph first, or under them where the
  // column is too narrow for both: app.css gives it the flex order 2 there), before them otherwise (on the left, above).
  // The style's own decision read, never a second copy of it; moved only when its place changes, the keyboard kept.
  // (the style read again only when what decides it may have changed: the arrangement, the Guide, the window's width;
  // a move keeps the column's and each panel's scroll, and the selection of a field being typed into)
  let panelsAt = null;
  function placePanels() {
    const p = $('panels'), w = $('workMain');
    if (!p || !w || !p.parentNode || p.parentNode !== w.parentNode || typeof getComputedStyle !== 'function') return;
    const ui = QA.S.ui, key = [ui.arr, QA.guideShown(), window.innerWidth, $('main').classList.contains('meas')].join('|');
    if (key === panelsAt) return;
    panelsAt = key;
    const after = getComputedStyle(p).order === '2';
    if (after === !!(w.compareDocumentPosition(p) & Node.DOCUMENT_POSITION_FOLLOWING)) return;
    const a = document.activeElement, had = !!a && a !== document.body && p.contains(a);
    const sel = had && typeof a.selectionStart === 'number' ? [a.selectionStart, a.selectionEnd, a.selectionDirection] : null;
    const scrolls = [p].concat(Array.prototype.slice.call(p.querySelectorAll('.panel, .chg-box, details.panel-unused'))).map((e) => [e, e.scrollTop, e.scrollLeft]);
    p.parentNode.insertBefore(p, after ? w.nextSibling : w);
    scrolls.forEach(([e, t, l]) => { e.scrollTop = t; e.scrollLeft = l; });
    if (had && a.isConnected && document.activeElement !== a) { a.focus({ preventScroll: true }); if (sel) { try { a.setSelectionRange(sel[0], sel[1], sel[2] || 'none'); } catch (e) { /* no selection */ } } }
  }
  // A sheet's markup, with the topic of an (i) pressed in it at its foot, inside the dialog (one topic box at a time)
  const sheetWithTopic = () => {
    // (the quit question drawn whatever is typed in the dialog it replaces: the report's title taken into its state first)
    const q = !!(QA.S.server && QA.S.server.quitAsk), sh = $('sheet');
    if (sh) {
      sh.classList.toggle('over', q);
      if (q && !sh.querySelector('.quit-dialog')) {
        const t = document.getElementById('rsTitle');
        if (t && QA.S.ui.report) QA.S.ui.report.title = t.value;
        if (document.activeElement && sh.contains(document.activeElement)) document.activeElement.blur();
        QA.S.typed = null;
      }
    }
    const html = QA.pages.sheet();
    return QA.S.ui.topic && QA.S.ui.topicIn === 'sheet' && /<\/div>\s*$/.test(html) ? html.replace(/<\/div>\s*$/, () => QA.topicBox(QA.S.ui.topic) + '</div>') : html;
  };
  // Whether the Guide is shown: asked for, the parts explained, or a topic open that was not opened in a dialog (one opened
  // there is shown in it); the one expression, for the Guide and for where the settings column stands
  QA.guideShown = () => !!(QA.S.ui.guide || QA.S.ui.explain || (QA.S.ui.topic && !QA.S.ui.topicIn));
  // What the new project's form needs next, said to a screen reader as it changes (QA.say: the line itself is drawn anew with
  // the page, which a reader may not hear); not as the page is first shown, nor at every letter of a name
  let needSaid = null, needT = 0;
  function sayNeed() {
    const need = QA.newSteps().need, first = needSaid === null;
    if (need === needSaid) return;
    needSaid = need;
    clearTimeout(needT);
    if (!first) needT = setTimeout(() => { if (QA.place() === 'projects' && QA.newSteps().need === need) QA.say(need); }, 600);
  }
  function renderAll() {
    const st = QA.S.server;
    const app = $('app');
    const cls = QA.theme() + ' arr-' + QA.S.ui.arr;
    if (app.className !== cls) { const themed = app.className.split(' ')[0] !== QA.theme(); app.className = cls; if (themed) QA.graph.invalidate(); }
    if (!st) return;
    QA.S.renders = (QA.S.renders || 0) + 1;
    const page = QA.page(), isMeas = QA.isMeas(page);
    QA.setHTML($('bar'), QA.pages.bar());
    QA.barFit($('bar'));                                         // nothing in the bar cut short: it says less instead
    $('main').classList.toggle('meas', isMeas && !!st.project);
    // the recipe creator: a sheet over the welcome screen or the project
    const cr = QA.S.ui.creator;
    if (show('creator', !!cr) && cr) QA.setHTML($('creator'), QA.creator.view());
    // no project open: the Projects page, or the Analyzer page less what a project saves
    const place = QA.place(), welcome = place === 'projects', bare = place === 'analyzer';
    $('main').classList.toggle('place-analyzer', bare);
    show('welcome', welcome);
    show('skip', !place && isMeas);                               // the skip link: to a measurement's results
    show('nav', !place);
    ['titlebar', 'banners', 'panels', 'pageExtra'].forEach((id) => show(id, !welcome));
    const offline = QA.S.offline ? '<div class="banner bad"><span class="grow">The app isn’t answering. Is it still running?</span></div>' : '';
    if (place) {                                                   // no project open: one of the two places and the footer
      if (welcome) { QA.setHTML($('welcome'), QA.pages.welcome()); sayNeed(); }
      else {
        QA.setHTML($('titlebar'), QA.pages.titlebar());
        QA.setHTML($('banners'), offline + QA.pages.banners());
        $('panels').classList.remove('recipes-page');
        QA.setHTML($('panels'), QA.panels('analyzer'));
        QA.setHTML($('pageExtra'), QA.pages.extra('analyzer'));
        placePanels();                                             // (after the results, if a measurement's page was the last one drawn)
      }
      ['tilesHead', 'tiles', 'graph', 'steps', 'film'].forEach((id) => show(id, false));
      // asked before quitting; or the analyzer's own figures: its sheet, its readout and its 384 kHz check's, which need
      // no project
      const wsheet = !!st.quitAsk || !!QA.S.ui.uninstall || !!QA.S.ui.projects || !!QA.S.ui.charSheet || !!QA.S.ui.charView || !!QA.S.ui.c384Open;
      if (show('sheet', wsheet) && wsheet) QA.setHTML($('sheet'), sheetWithTopic());
      // an (i) pressed here: its topic beside the page at once (the rest of the guide is a project's pages')
      const tp = QA.S.ui.topic && !QA.S.ui.topicIn && QA.S.help && QA.S.help.topics[QA.S.ui.topic];
      if (show('guide', !!tp) && tp) QA.setHTML($('guide'), QA.topicBox(QA.S.ui.topic)); else QA.setHTML($('guide'), '');
      QA.setHTML($('foot'), QA.pages.foot());
      const tw = QA.S.ui.toast;
      if (show('toast', !!tw) && tw) QA.setHTML($('toast'), `<span>${QA.esc(tw.text)}</span>`);
      document.title = 'QA403 · ' + (cr ? 'Sequence editor' : bare ? 'Analyzer' : 'Projects');
      scrollCues();                                                // the readout's tables on the welcome screen too
      QA.modal();
      QA.tellEnded();
      return;
    }
    // the guide first: opening or closing it changes the main column's width, which the graph is drawn to below
    const g = QA.guideShown();
    if (show('guide', g) && g) QA.setHTML($('guide'), QA.guide());
    else QA.setHTML($('guide'), '');                                // (a hidden Guide holds no topic: one topic box at a time)
    QA.setHTML($('nav'), QA.pages.nav());
    QA.setHTML($('titlebar'), QA.pages.titlebar());
    QA.setHTML($('banners'), offline + QA.pages.banners());
    $('panels').classList.toggle('recipes-page', page === 'recipes');            // the run card above the recipes, not beside them
    QA.setHTML($('panels'), page === 'recipes' ? QA.pages.recipes() : QA.badge(4, 'top: -9px; left: -9px') + QA.panels(page));
    QA.planWaits();
    QA.setHTML($('pageExtra'), QA.pages.extra(page));
    placePanels();
    // (on a converter project, the four pages only the analyzer's generator plays draw no graph: nothing of theirs is read there)
    const away = isMeas && QA.present && QA.present.elsewhere ? !!QA.present.elsewhere(page) : false;
    // Graph first: the graph moved in the markup, as well as on the screen, ahead of the cards, under the run's notices
    // (the keyboard and a screen reader meet it there too); the check page keeps its verdict and summary first
    const ahead = isMeas && !away && QA.graphFirst(page);
    placeGraph(ahead);
    const parts = ahead ? { head: '' } : null;
    const tilesHtml = isMeas ? QA.tiles(page, parts) : '';
    if (show('tilesHead', !!(parts && parts.head))) QA.setHTML($('tilesHead'), parts && parts.head ? parts.head : '');
    if (show('tiles', isMeas) && isMeas) QA.setHTML($('tiles'), QA.badge(5, 'top: -9px; left: -9px') + tilesHtml);
    if (isMeas) QA.tilesHold($('tiles'), page);                 // live: no tile shrinks between updates, so the graph stays put
    if (isMeas) QA.cardsFit($('tiles'), page);                  // four cards in a row only where each figure fits its card
    if (page === 'fr' || page === 'thd') loadRefs();
    if (show('graph', isMeas && !away) && isMeas && !away) QA.graph.render(page);
    const mlHtml = isMeas && !away ? QA.pages.moreLimits(page) : '';      // (no limit on a page not read here)
    if (show('moreLimits', !!mlHtml) && mlHtml) QA.setHTML($('moreLimits'), mlHtml);
    const cmpHtml = isMeas ? QA.pages.compare(page) : '';
    if (show('compare', !!cmpHtml) && cmpHtml) QA.setHTML($('compare'), cmpHtml);
    const stepsHtml = page === 'tvf' || page === 'tvl' ? QA.pages.steps(page) : QA.isThd(page) || page === 'noise' ? QA.pages.stretch(page) + QA.pages.harmonics(page) + QA.pages.spurs(page) : page === 'fr' ? QA.pages.marks(page) : page === 'trend' ? QA.pages.hand(page) : '';
    if (show('steps', !!stepsHtml) && stepsHtml) {
      QA.setHTML($('steps'), stepsHtml);
      const pk = QA.S.ui.stepPick, pv = pk && QA.S.stepPrev[pk.run + ':' + pk.i];
      const sx = QA.S.stretch && QA.S.stretch.page === page ? QA.S.stretch.p : null;      // a stretch of the block, on the pages that have one
      if ((page === 'tvf' || page === 'tvl') && pv && $('prevSpec')) QA.graph.drawPreview(pv);
      else if (sx && $('prevSpec')) QA.graph.drawPreview(sx);
    }
    if (show('film', isMeas) && isMeas) QA.setHTML($('film'), QA.pages.film(page));
    QA.setHTML($('foot'), QA.pages.foot());
    const sheetOn = !!st.quitAsk || !!QA.S.ui.uninstall || !!QA.S.ui.projects || !!QA.S.ui.imported || !!QA.S.ui.sheet || !!(QA.S.ui.report && QA.S.ui.report.open) || !!QA.S.ui.xfer || !!QA.S.ui.charSheet || !!QA.S.ui.charView || !!QA.S.ui.c384Open;
    if (show('sheet', sheetOn) && sheetOn) QA.setHTML($('sheet'), sheetWithTopic());
    const t = QA.S.ui.toast;
    if (show('toast', !!t) && t) QA.setHTML($('toast'), `<span>${QA.esc(t.text)}</span>${(t.actions || []).map((a, i) => `<button type="button" data-act="toast-act" data-i="${i}">${QA.esc(a.label)}</button>`).join('')}`);
    document.title = 'QA403 · ' + st.project.name + ' · ' + (QA.titles[page] || '');
    scrollCues();
    QA.modal();
    QA.tellEnded();
  }
  // A table wider than its column (the Guide open at 1024 to 1200) scrolls sideways rather than squeezing its columns:
  // its rows are made as wide as what they hold (the stripes run across), the scrollbar stays visible, and the edge
  // where more is hidden fades (cue-l, cue-r), until it is scrolled to that end.
  // where more is hidden: the edge it is hidden past (cue-l, cue-r, cue-d); a box that scrolls is reached from the
  // keyboard (its arrow keys move it) and named for a screen reader; one that no longer scrolls takes no tab stop
  const cues = (el) => {
    const sw = el.scrollWidth, cw = el.clientWidth, over = sw > cw + 1, down = el.scrollHeight > el.clientHeight + 1;
    el.classList.toggle('cue-l', over && el.scrollLeft > 1);
    el.classList.toggle('cue-r', over && el.scrollLeft + cw < sw - 1);
    el.classList.toggle('cue-d', down && el.scrollTop + el.clientHeight < el.scrollHeight - 1);
    return over || down;
  };
  // A table the window draws as rows of a grid (.table-head, .table-row in a box): said as the table it is, named by
  // its box, its head's cells the column headers. True where it is one.
  const gridTable = (el) => {
    const set = (e, a, v) => { if (e.getAttribute(a) !== v) e.setAttribute(a, v); };
    // (a log's lines, with no heads: a list of them, each an item)
    if (el.dataset && el.dataset.list !== undefined && el.querySelectorAll) {
      set(el, 'role', 'list'); if (el.dataset.name) set(el, 'aria-label', el.dataset.name);
      Array.prototype.forEach.call(el.querySelectorAll(':scope > .table-row'), (r) => set(r, 'role', 'listitem'));
      return true;
    }
    const head = el.querySelector && el.querySelectorAll ? el.querySelector(':scope > .table-head') : null;
    if (!head) return false;
    set(el, 'role', 'table');
    if (el.dataset.name) set(el, 'aria-label', el.dataset.name);
    Array.prototype.forEach.call(el.querySelectorAll('.table-head, .table-row'), (r) => {
      if (r.closest('.table-scroll') !== el) return;
      set(r, 'role', 'row');
      // (a cell that says what it is already, a sort head's, keeps it)
      Array.prototype.forEach.call(r.children, (c) => { if (!c.getAttribute('role') || c.dataset.gridRole) { c.dataset.gridRole = '1'; set(c, 'role', r.classList.contains('table-head') ? 'columnheader' : 'cell'); } });
    });
    return true;
  };
  const cueOne = (el) => {
    if (el.style.getPropertyValue('--rowmin')) el.style.removeProperty('--rowmin');
    const sw = el.scrollWidth, cw = el.clientWidth;
    if (sw > cw + 1) el.style.setProperty('--rowmin', sw + 'px');
    el.style.setProperty('--sbw', Math.max(0, el.offsetWidth - cw) + 'px');
    const scrolls = cues(el);
    if (el.hasAttribute && el.dataset) {
      // (a table drawn as a grid's rows is the table itself, named so, scrolling or not: never a group besides)
      const grid = gridTable(el);
      if (scrolls && !el.hasAttribute('tabindex')) { el.tabIndex = 0; el.dataset.tabbed = '1'; if (el.dataset.name && !grid) { el.setAttribute('role', 'group'); el.setAttribute('aria-label', el.dataset.name); } }
      else if (!scrolls && el.dataset.tabbed) { el.removeAttribute('tabindex'); if (!grid) { el.removeAttribute('role'); el.removeAttribute('aria-label'); } delete el.dataset.tabbed; }
    }
  };
  const scrollCues = () => { document.querySelectorAll('.table-scroll').forEach(cueOne); document.querySelectorAll('.grid-table').forEach(gridTable); };
  QA.scrollCues = scrollCues;
  document.addEventListener('scroll', (e) => { const t = e.target; if (t && t.classList && t.classList.contains('table-scroll')) cues(t); }, true);

  // -- actions -----------------------------------------------------------------------------------------------------------------
  const call = async (fn) => { try { return await fn(); } catch (e) { QA.fail(e); return null; } };
  async function setView(v) {
    viewAsked = v.page === 'project' ? 'session' : v.page;
    viewAskedAt = Date.now();
    const at = projectNow();
    const r = await call(() => QA.put('/api/v1/view', v));
    if (!r) viewAsked = null;                                    // (refused: the states say the page again)
    // (a project opened or closed meanwhile: the answer is for the window as it was, and the state has said its page)
    else if (projectNow() !== at) { viewAsked = null; return; }
    else if (viewAsked !== null && typeof r.page === 'string') viewAsked = r.page;   // (the page as the program names it)
    if (r && QA.S.server) { QA.S.server.view = r; QA.S.ui.cur = null; QA.S.ui.mk = null; syncResults(r.page); syncOverlays(r.page); if (r.page === 'session') fetchLog(); if (r.page === 'analyzer' && QA.S.server.analyzer.connected && !QA.S.cal) fetchCal(); QA.render(); }
  }
  QA.on('nav', (t) => setView({ page: t.dataset.page }));
  // (on a converter project, the Frequency response page's one button: the Frequency sweep, on its Response view)
  // (the run whose response it summed up put on show there, where it is not already: never another run's response)
  QA.on('present-sweep', async (t) => {
    const id = t.dataset.run, cur = ((QA.S.server || {}).current || {}).tvf;
    if (id && id !== cur) await call(() => QA.post('/api/v1/runs/' + id + '/open', { wait: false }));
    QA.present.choose('tvf', 'response');
    setView({ page: 'tvf' });
  });
  QA.on('mono', () => { QA.command('mono-toggle'); });
  const stepSettings = async (which) => {
    const r = await call(() => QA.post('/api/v1/settings/' + which, {}));
    if (!r) return false;
    QA.takeSettings(r);
    if (QA.S.server) QA.S.server.history = { undo: r.undo, redo: r.redo, depth: r.depth };
    QA.S.ui.fieldErr = {};
    QA.toast((which === 'undo' ? 'Undone: ' : 'Done again: ') + r.did.labels.join(', ') + (r.did.n > r.did.labels.length ? ' and ' + (r.did.n - r.did.labels.length) + ' more' : '') + ' (' + r.did.where.join(', ') + ').', 4000);
    return true;
  };
  QA.on('settings-undo', () => stepSettings('undo'));
  QA.on('settings-redo', () => stepSettings('redo'));
  // Reset card and a row's Reset: a change of those settings, in its turn among the others (QA.resetKeys)
  QA.on('panel-defaults', async (t) => {
    const left = t.dataset.left ? ' ' + QA.leftOut(JSON.parse(t.dataset.left), 'was not') : '', r = await QA.resetKeys(t.dataset.keys.split(','));
    if (!r || r.liveStopped) return;
    QA.toast(r.changed ? t.dataset.title + ': ' + r.changed + ' setting' + (r.changed === 1 ? ' was reset to the default. Undo brings it back.' : 's were reset to the defaults. Undo brings them back.') + left : t.dataset.title + (left ? ': no setting was reset.' + left : ' is at its defaults.'), left ? 9000 : 5000);
  });
  // one setting of the page put back to its default (the Reset of its row): as Reset card does for a card's
  QA.on('setting-reset', async (t) => {
    // (with a hidden one that the app would refuse the default for: QA.resetGuard)
    const { g, k } = t.dataset, G = QA.settings()[g], sch = ((QA.S.schema || {}).groups || {})[g] || {}, keys = [k].concat(QA.resetGuard(g, k, G, +QA.settings().analyzer.rate, QA.defaultIn(g, k, G), QA.settings()).also || []);
    const r = await QA.resetKeys(keys.map((x) => g + '.' + x));
    if (!r || r.liveStopped) return;
    const names = keys.map((x) => (sch[x] || {}).label || 'The setting'), two = names.length > 1;
    QA.toast(names.map((n, i) => (i ? QA.lowerFirst(n) : n)).join(' and ') + (two ? ' were reset to the defaults. Undo brings them back.' : ' was reset to the default. Undo brings it back.'), 5000);
  });
  QA.on('recipe-open', (t) => { QA.S.ui.recipeFocus = t.dataset.id; setView({ page: 'recipes' }); setTimeout(() => { const c = document.querySelector('.recipe-card.focus'); if (c && c.scrollIntoView) c.scrollIntoView({ block: 'center' }); }, 150); });
  document.addEventListener('input', (e) => {
    if (e.target && e.target.id === 'navFind') { QA.S.ui.navFind = e.target.value; QA.render(); }
    if (e.target && e.target.id === 'guideFind') { QA.S.ui.guideFind = e.target.value; if (e.target.value.trim()) QA.S.ui.guideAll = false; QA.render(); }
  });
  // (All topics: pressed with something in the search box, it lists them all; the box is emptied, of spaces too)
  QA.on('guide-all', () => {
    const ui = QA.S.ui, f = document.getElementById('guideFind'), typed = String(ui.guideFind || '');
    ui.guideAll = !!typed.trim() || !ui.guideAll;
    if (typed) { ui.guideFind = ''; if (f) f.value = ''; }
    QA.render();
  });

  // live mode isn't offered for a DAC fed codes [design 12.4]: Run runs it once
  const canLive = () => (QA.page() === 'thd' || QA.page() === 'noise') && !QA.dacRun(QA.page(), QA.settings());
  // The changes under way made, before a project is closed (each saved in its project); one that fails, or is not answered in time: said,
  // and the project stays open
  const changesMade = async (what) => { const at = QA.pressed(); await Promise.race([QA.settled(), at.whenLost]); const over = QA.overtaken(at, what); if (over) QA.fail(over); return !over; };
  const startOf = (action) => 'POST /api/v1/' + (action === 'recipe' ? 'recipes/x/run' : action === 'live' ? 'live/start' : action);
  async function start(action) {
    const at = QA.pressed();
    // the hookup's checks follow the latest settings: fetch them first, so the sheet asks the right questions
    const hk = await call(() => QA.get('/api/v1/hookup'));
    // (stopped meanwhile, or a change made before Run failed meanwhile: nothing starts, and no sheet opens for it)
    const over = QA.overtaken(at, startOf(action));
    if (over) { QA.fail(over); return; }
    if (hk && QA.S.server) QA.S.server.hookup = hk;
    const page = QA.page(), S = QA.settings();
    // a DAC run plays nothing from the analyzer, but plays only with its hookup confirmed [design 12.3]; an analogue
    // run that only listens is asked about as one that plays (pages.js QA.asksHookup)
    const needs = QA.asksHookup(page, S);
    if (needs && !QA.S.server.hookup.confirmed) {
      QA.S.ui.sheet = { action, meas: page, checks: QA.S.server.hookup.checks.map(() => false), why: false, key: QA.S.server.hookup.key };
      QA.render();
      return;
    }
    go(action, page);
  }
  // `plan`: of the description a sequence's sheet was confirmed on (its answer's `plan`)
  async function go(action, page, plan) {
    QA.S.ui.refused = null;                       // (a refusal said on the page goes once Run is pressed again)
    try {
      // a sequence brings up the Test sequences page and stays there, or the window stays where it is, as the preference
      // says (Scripts and the API, Analyzer page; since 0.52.0 never each step's page in turn)
      // (QA.sequenceRun is this body too, for the hookup sheet's words: one test holds the two together)
      if (action === 'recipe') await QA.post('/api/v1/recipes/' + QA.S.ui.pendingRecipe + '/run', Object.assign({}, QA.S.ui.pendingLevels && Object.keys(QA.S.ui.pendingLevels).length ? { levels: QA.S.ui.pendingLevels } : {},
        ((QA.S.ui.recipeEvery || {})[QA.S.ui.pendingRecipe] !== undefined ? { every: QA.S.ui.recipeEvery[QA.S.ui.pendingRecipe] || false } : {}),
        (QA.S.ui.pendingOnly ? { only: QA.S.ui.pendingOnly } : {}),       // (0.52.0) Run again what failed: those steps
        (plan ? { plan } : {})));
      else if (action === 'live') await QA.post('/api/v1/live/start', { measurement: page });
      else if (action === 'repeat') await QA.post('/api/v1/repeat', { measurement: page });
      else await QA.post('/api/v1/run', { measurement: page });
    } catch (e) {
      // a run refused for want of the DAC check: said as a message of the page, with the way to the DAC page (C1)
      if (e.code === 'dac_not_checked') { QA.S.ui.refused = { page, text: (e.detail && e.detail.say) || e.message, run: ((QA.S.server || {}).current || {})[page] || null }; QA.render(); return; }
      // (a run refused for what the Project page has not given it: the same, with the way to the Project page)
      if ((e.code === 'zout_setup' || e.code === 'imp_setup' || e.code === 'drive_unmet' || e.code === 'pad_in_the_way') && (page === 'zout' || page === 'imp')) { QA.S.ui.refused = { page, setup: true, to: (e.detail && e.detail.to) || '', text: e.message, project: QA.S.server.project ? QA.S.server.project.path : null, run: ((QA.S.server || {}).current || {})[page] || null }; QA.render(); return; }
      // the sequence would now play otherwise than its sheet said: said, and the sheet opened again on what it plays now
      if (e.code === 'plan_changed') {
        QA.toast(e.message, 12000);
        QA.S.ui.seqPlan = null;                       // (what changed may be nothing that this window has seen: asked for afresh)
        await QA.actions['recipe-run']({ dataset: Object.assign({ id: QA.S.ui.pendingRecipe }, QA.S.ui.pendingOnly ? { steps: QA.S.ui.pendingOnly.join(',') } : {}) });
        return;
      }
      if (e.code !== 'hookup_not_confirmed' && e.code !== 'dac_hookup_not_confirmed') { QA.fail(e); return; }
      // the hookup as it now is: one that lapsed since it was read is asked again, the DAC's as the analyzer's [design 12.3]
      const hk = await call(() => QA.get('/api/v1/hookup'));
      if (hk && QA.S.server) QA.S.server.hookup = hk;
      if (!QA.S.server.hookup.confirmed || e.code !== 'dac_hookup_not_confirmed') { QA.S.ui.sheet = { action, meas: page, checks: QA.S.server.hookup.checks.map(() => false), why: false, key: QA.S.server.hookup.key }; QA.render(); return; }
      // the page's DAC hookup holds, so a recipe's step plays to the DAC through another (the DSD recipe with PCM
      // confirmed): the sheet would confirm the page's again, refused again; the window names what the step sets on
      // the DAC page instead (the program's own words)
      QA.toast(dacHookupWords(e), 12000);
    }
  }
  // The words for a recipe step refused 409 dac_hookup_not_confirmed while the page's DAC hookup holds: the step, and
  // the settings of the DAC's hookup (its route, device, format family, output and stated output [design 12.3]) that
  // the step sets otherwise than the DAC page
  function dacHookupWords(e) {
    const d = e.detail || {}, r = QA.recipeOf(QA.S.ui.pendingRecipe), i = typeof d.step === 'number' ? d.step : null;
    const step = r && i !== null && r.steps ? r.steps[i] : null;
    if (!step) return e.message || 'Confirm the DAC hookup on the DAC page before anything plays to the DAC.';
    const own = Object.assign({}, ((step.settings || {}).dac) || {});
    if (own.format === undefined && (r.everyFormat === 'PCM' || r.everyFormat === 'DSD')) own.format = r.everyFormat;
    const page = (QA.settings() || {}).dac || {}, sch = (QA.S.schema && QA.S.schema.groups.dac) || {};
    const set = ['source', 'device', 'format', 'output', 'fullScaleV'].filter((k) => own[k] !== undefined && own[k] !== page[k])
      .map((k) => ((sch[k] && sch[k].label) || k) + ' to ' + own[k]);
    const there = 'the ' + QA.titles.dac + ' page';
    return 'Step ' + (i + 1) + ', ' + step.name + ': it plays to the DAC through another hookup than the one confirmed. '
      + (set.length ? 'Set ' + set.join(', ') + ' on ' + there : 'Set ' + there + ' as this step plays')
      + ', confirm that hookup, then run the sequence again.';
  }
  // Run: the page on show; continuously where the page can (Level & distortion, Noise & hum), with Once beside it
  QA.on('run', () => { const pg = QA.page(); start(!QA.runsUntilStopped(pg) ? 'run' : QA.runWays(pg) === 'live' && canLive() ? 'live' : 'repeat'); });
  QA.on('run-mode', () => { const pg = QA.page(); QA.S.ui.untilStopped = QA.S.ui.untilStopped || {}; QA.S.ui.untilStopped[pg] = !QA.runsUntilStopped(pg); QA.render(); });
  QA.on('single', () => start('run'));
  QA.on('live', () => start('live'));
  QA.on('repeat', () => start('repeat'));
  QA.on('stop', async (t) => {
    const st = QA.S.server;
    if (st && st.job) QA.S.ui.stopAt = { job: st.job.id, page: QA.page() };     // where the outcome is then said
    // a Cancel drawn for a job cancels that job only: one ended meanwhile, with another started, is left alone
    const jid = t && t.dataset && t.dataset.job;
    if (jid) { if (QA.jobActive(st.job) && st.job.id === jid) await call(() => QA.post('/api/v1/jobs/' + jid + '/cancel', {})); return; }
    if (QA.jobActive(st.job)) await call(() => QA.post('/api/v1/jobs/' + st.job.id + '/cancel', {}));
    else if (st.live) await call(() => QA.post('/api/v1/live/stop', {}));
    else await call(() => QA.post('/api/v1/outputs/off', {}));          // the tone kept between runs
  });
  QA.on('outputs-off', () => call(() => QA.post('/api/v1/outputs/off', {})));
  QA.on('keep', async () => { const r = await call(() => QA.post('/api/v1/live/keep', {})); if (r) QA.toast('Saved as ' + r.id + ' in the run history.'); });
  QA.on('connect', async () => { QA.S.ui.connecting = true; QA.render(); await call(() => QA.post('/api/v1/connect', { demo: false })); QA.S.ui.connecting = false; QA.render(); });
  QA.on('connect-demo', async () => { QA.S.ui.connecting = true; QA.render(); await call(() => QA.post('/api/v1/connect', { demo: true })); QA.S.ui.connecting = false; QA.render(); });
  QA.on('disconnect', () => call(() => QA.post('/api/v1/disconnect', {})));
  // the settings column's Undo: one setting back as the run on show has it, or (Undo all) every change
  // The column's Undo goes through what a settings change goes through (QA.set): the settings, the changes and the stamps
  // taken, the reason under a field it puts back cleared, a stopped live view said; a second setting the rules moved with
  // it is named; a refusal is said on the row it came from (or the card, for Undo all), in the app's words
  const revert = async (where, ask) => {
    QA.S.ui.revertErr = {};
    let r = null;
    const listed = (id) => QA.changedItems(QA.page()).some((it) => id === '*' || it.id === id);
    try {
      r = await ask();
    } catch (e) {
      // the state read again: "Not put back" only where the setting is still listed as changed (a failure after the
      // settings were written, the analyzer not coming back after a rate, is said as any settings change says it)
      try { const st = await QA.get('/api/v1/state'); if (st.rev >= rev) onState(st); } catch (e2) { QA.report('state', e2); }
      if (!listed(where)) { QA.fail(e); QA.render(); return null; }
      const why = String((e && e.message) || e).replace(/^[a-zA-Z]+\.[a-zA-Z0-9]+:\s*/, '');
      QA.S.ui.revertErr[where] = 'Not put back: ' + why + (/[.!?]$/.test(why) ? '' : '.');
      QA.render();
      return null;
    }
    QA.takeSettings(r);
    (r.reverted || []).concat(r.with || []).forEach((x) => { delete QA.S.ui.fieldErr[x.group + '.' + x.key]; });
    if (r.liveStopped) QA.toast('Continuous mode stopped: ' + r.liveStopped, 7000);
    else if ((r.with || []).length) QA.toast(r.with.map((x) => x.label + ' went with it, to ' + QA.valueWords(x.group, x.key, x.value)).join('; ') + '.', 7000);
    QA.render();
    return r;
  };
  // a change of several settings as one (the Stepped frequency sweep's Signal source put back as the run on show had it)
  QA.on('set-many', (t) => { const p = JSON.parse(t.dataset.patch || '{}'); return Object.keys(p).length ? QA.setMany(p) : null; });
  // the settings from before a sequence's run, which could not be put back as it ended, tried again
  QA.on('settings-put-back', () => call(() => QA.post('/api/v1/settings/put-back', {})));
  QA.on('revert-one', (t) => revert(t.dataset.g + '.' + t.dataset.k, () => QA.post('/api/v1/settings/revert', { measurement: QA.page(), group: t.dataset.g, key: t.dataset.k })));
  QA.on('revert-all', () => revert('*', () => QA.post('/api/v1/settings/revert', { measurement: QA.page(), kind: 'all' })));
  QA.on('hookup-check', (t) => { const sh = QA.S.ui.sheet; if (sh && !sh.committing) { sh.checks[+t.dataset.i] = t.checked; QA.render(); } else if (sh) { t.checked = !!sh.checks[+t.dataset.i]; } });
  QA.on('hookup-why', () => { const sh = QA.S.ui.sheet; if (sh) { sh.why = !sh.why; QA.render(); } });
  // Cancel and Escape alike: an edit still in a Test conditions box is dropped (QA.dropConds), entries saved stay;
  // nothing is confirmed or un-confirmed
  QA.dropConds = () => {
    QA.S.ui.dropCond = true;
    const a = document.activeElement;
    if (a && a.closest && a.closest('#sheet .conds') && a.blur) a.blur();          // (its change comes now, and is dropped)
    setTimeout(() => { QA.S.ui.dropCond = false; }, 600);
  };
  // the mouse pressed on Cancel: an edit a box commits meanwhile is held, dropped if Cancel is clicked, and saved after
  // all if the mouse is let go elsewhere and the sheet stays open
  document.addEventListener('mousedown', (e) => { if (e.target && e.target.closest && e.target.closest('#sheet [data-act="hookup-cancel"]')) QA.S.ui.cancelHeld = Date.now(); }, true);
  document.addEventListener('mouseup', () => {
    if (!QA.S.ui.cancelHeld) return;
    const sh = QA.S.ui.sheet;
    setTimeout(() => {                                          // (after the click, if there is one)
      QA.S.ui.cancelHeld = false;
      const held = QA.S.ui.heldEdit;
      QA.S.ui.heldEdit = null;
      if (held && sh && QA.S.ui.sheet === sh && QA.onFieldChange) QA.onFieldChange({ target: held });
      const waits = QA.S.ui.cancelWaits || [];                  // (a confirmation answered meanwhile goes on now)
      QA.S.ui.cancelWaits = [];
      waits.forEach((f) => f());
    }, 0);
  }, true);
  QA.on('hookup-cancel', () => { QA.S.ui.dropCond = false; QA.S.ui.cancelHeld = false; QA.S.ui.heldEdit = null; QA.closeSheet(); QA.render(); });
  // (fix 2, items 1 and 4) a sheet dismissed (Cancel, Escape, Confirm, Change the wiring): the drafts and errors of its
  // Test conditions go with it (a later write's answer for them no longer decides anything), and its drawing is
  // forgotten, so a sheet opened again shows the stored values, never a dropped edit
  QA.closeSheet = () => {
    const sh = QA.S.ui.sheet;
    if (sh && sh.edited) Object.keys(sh.edited).forEach((key) => { delete QA.S.ui.fieldErr[key]; QA.bumpRev(key); if (key === 'dac.temperatureC') delete QA.S.ui.tempPending; });
    QA.S.ui.sheet = null;
    if (QA.forget) QA.forget('sheet');
  };
  // what the sequence plays could not be worked out: asked for again
  QA.on('sequence-again', () => { const r = QA.recipeOf(QA.S.ui.pendingRecipe); if (r) { QA.readSequence(r); QA.render(); } });
  QA.on('refused-close', () => { QA.S.ui.refused = null; QA.render(); });
  QA.on('stopped-close', (t) => { QA.S.ui.stoppedSeen = t && t.dataset ? t.dataset.job : null; QA.render(); });
  // the sheet's Test conditions: Change turns that one line into its box, in place (nothing else on the sheet moves,
  // no tick is cleared)
  QA.on('cond-change', (t) => { const sh = QA.S.ui.sheet; if (sh) { sh.condOpen = Object.assign({}, sh.condOpen, { [t.dataset.k]: true }); QA.render(); } });
  // the unit the room temperature is typed in (°C or °F): the window's own, for the next entry
  QA.on('temp-unit', (t) => { QA.S.ui.tempUnit = t.dataset.u === 'F' ? 'F' : 'C'; delete QA.S.ui.fieldErr['dac.temperatureC']; QA.render(); });
  // Next run's line of test conditions not entered: the DAC page, its Test conditions panel open and in view
  QA.on('open-conditions', async (t) => {
    const pid = (t && t.dataset && t.dataset.panel) || 'dac_power', fold = (t && t.dataset && t.dataset.fold) || 'dac:Test conditions';
    delete QA.S.ui.folded[fold];
    if (QA.page() !== 'dac') await setView({ page: 'dac' });
    QA.render();
    setTimeout(() => {
      // (the field asked for, de-emphasis under DUT specifications; else the panel's first)
      const want = t && t.dataset && t.dataset.focus ? document.querySelector('#panels [data-set="' + t.dataset.focus + '"]') : null;
      const head = document.querySelector('#panels [data-panel="' + pid + '"]');
      const p = want ? want.closest('details, section, .panel') || want : head ? head.closest('details, section, .panel') || head : null;
      if (p) { p.scrollIntoView({ block: 'start' }); const f = want || p.querySelector('[data-set]'); if (f && f.focus) f.focus(); }
    }, 60);
  });
  QA.on('hookup-wiring', () => { QA.closeSheet(); setView({ page: 'signal' }); });      // the sheet closed, Signal path opened
  QA.on('check', () => { QA.S.ui.sheet = { action: 'check', meas: QA.page(), checks: QA.S.server.hookup.checks.map(() => !!QA.S.server.hookup.confirmed), why: false, key: QA.S.server.hookup.key }; QA.render(); });
  // the sheet's Test conditions (optional, never a gate): a box still being edited is committed, and every write of them
  // under way is waited for, before anything is confirmed or run; a refused or unreadable entry keeps the sheet open
  // with its reason beside the box, the ticks as they were, nothing run
  QA.COND_KEYS = ['dac.supply', 'dac.warmupMin', 'dac.temperatureC', 'dac.emphasis'];
  // (fix 2, item 1: only the conditions edited in this sheet can hold its Confirm, and only while their error stands)
  // (`at`, QA.pressed as Confirm was pressed: a change that fails, or is not answered in time, ends the wait)
  QA.condsSettled = async (sh, at) => {
    const box = document.activeElement;
    if (box && box.closest && box.closest('#sheet .conds') && /^(INPUT|SELECT|TEXTAREA)$/.test(box.tagName)) box.blur();     // (its change commits it)
    if (sh) { sh.committing = true; QA.render(); }            // (fix 2, item 2: while waiting the sheet takes no input)
    try { await Promise.race([QA.settled(), at.whenLost]); } finally { if (sh) { sh.committing = false; } }
    return !Object.keys((sh && sh.edited) || {}).some((k) => QA.S.ui.fieldErr[k]);
  };
  // (a sequence's, only with what it plays on the sheet: QA.sequenceReady; its hookup confirmed already, nothing is described)
  const sheetReady = (sh) => !!sh && QA.S.ui.sheet === sh && sh.checks.every(Boolean) && (sh.action !== 'recipe' || sh.hookupHeld || !!QA.sequenceReady()) && (!sh.before || sh.beforeOk);
  QA.on('hookup-confirm', async () => {
    const sh = QA.S.ui.sheet;
    if (!sheetReady(sh) || sh.committing) return;
    const plan = sh.action === 'recipe' && !sh.hookupHeld ? QA.sequenceReady().plan : null;      // (as it stood on the sheet when pressed)
    // (stopped since it was pressed: the sheet closes and nothing starts. A settings change that was under way and was not made:
    // nothing is confirmed or started, and the sheet says why: a sequence's in place of its description, with Retry to read that
    // again; any other over its ticks, its own button there to press again)
    const at = QA.pressed(), overtaken = () => {
      const over = QA.overtaken(at, startOf(sh.action));
      if (!over) return false;
      QA.fail(over);
      if (QA.S.ui.sheet === sh && over.quiet) QA.closeSheet();
      else if (QA.S.ui.sheet === sh && sh.action === 'recipe' && !sh.hookupHeld) QA.sequenceNotStarted(over.message);
      else sh.notDone = over.message;
      QA.render();
      return true;
    };
    sh.notDone = null;
    if (!(await QA.condsSettled(sh, at))) { if (QA.S.ui.sheet === sh) QA.render(); return; }
    if (overtaken()) return;
    // (after the wait every prerequisite again: the same sheet still open, every tick, the sequence's Done)
    if (!sheetReady(sh)) { if (QA.S.ui.sheet === sh) QA.render(); return; }
    if (sh.hookupHeld) { QA.closeSheet(); QA.render(); go(sh.action, sh.meas); return; }
    // the key of the checks the sheet showed: if the hookup changed since (another caller, another page), the app refuses
    // it and the sheet asks again, unticked, with the checks as they now are
    let r = null;
    try { r = await QA.post('/api/v1/hookup/confirm', { checks: sh.checks, key: sh.key, by: 'the window' }); } catch (e) {
      if (e.code !== 'hookup_changed') { QA.fail(e); return; }
      const hk = await call(() => QA.get('/api/v1/hookup'));
      if (hk && QA.S.server) QA.S.server.hookup = hk;
      if (QA.S.ui.sheet === sh) { sh.checks = QA.S.server.hookup.checks.map(() => false); sh.key = QA.S.server.hookup.key; }
      QA.toast((e.detail && e.detail.say) || e.message, 9000);       // (the app's own reason)
      QA.render();
      return;
    }
    if (!r) return;
    QA.S.server.hookup = r;
    // (the mouse held down on Cancel as the answer came: nothing starts until the press resolves; let go on Cancel, its
    // click closes the sheet below and nothing runs; let go elsewhere, it goes on as confirmed)
    if (QA.S.ui.cancelHeld && QA.S.ui.sheet === sh) await new Promise((res) => { (QA.S.ui.cancelWaits || (QA.S.ui.cancelWaits = [])).push(res); });
    // (dismissed while the confirmation was sent, Cancel or Escape: the hookup stands confirmed, and nothing starts)
    if (QA.S.ui.sheet !== sh || !sheetReady(sh)) { QA.render(); return; }
    if (sh.action !== 'check' && overtaken()) return;            // (nothing follows a sheet opened with Check hookup: it is confirmed)
    QA.closeSheet();
    QA.render();
    if (sh.action === 'check') { QA.toast('Hookup confirmed. Run goes straight ahead until the bench changes.'); return; }
    go(sh.action, sh.meas, plan);
  });
  QA.on('hookup-revoke', () => call(() => QA.post('/api/v1/hookup/revoke', {})));
  // The question put before quitting while something plays: Quit (the app quits, the outputs silent, a job kept as
  // cancelled) or Keep running (the question goes away)
  QA.on('quit-answer', async (t) => {
    const answer = t.dataset.v === 'quit' ? 'quit' : 'keep';
    if (answer === 'keep' && QA.S.server) { QA.S.server.quitAsk = null; QA.render(); }
    await call(() => QA.post('/api/v1/quit/answer', { answer }));
  });
  // A job waiting for the person at the bench (a load swap): they say it's done. Recorded as the Project page's operator
  // when one is typed; else no one is named, and the app records this computer's user (the hookup's confirmation, above,
  // still names its own)
  // The analyzer's own figures: the sheet (Characterise this analyzer), its ticks and its own hookup, Start; the readout
  // Opening the sheet silences the outputs, stops live mode and the tone kept between runs, and withdraws the page's
  // hookup, before the person is asked to disconnect anything
  // The card's one button: the wiring chosen on it (data-wiring), the steps that apply to it ticked (QA.charStartTicks)
  let charOpenSeq = 0;
  const openCharSheet = async (wiring) => {
    const k = ++charOpenSeq, n = QA.charAsk();
    const C = await call(() => QA.post('/api/v1/analyzer/characterise/prepare', {}));
    if (k !== charOpenSeq) return;                                  // pressed again meanwhile: the later press decides
    if (!C) return;                                                 // refused (a job running, still playing): said by call
    QA.charTake(n, C, true);
    if (!C.sheet) { QA.toast(C.words || 'Connect the analyzer first.'); return; }
    // (another window or a script opened a project while this was asked for: the state has said so already)
    if (QA.S.server.project && QA.S.server.projectChange > C.projectChange) { QA.toast('The sheet did not open because a project was opened.', 7000); return; }
    const w = ['unbalanced', 'balanced'].indexOf(wiring) >= 0 ? wiring : QA.charPick(C);
    // no level is chosen for the person (0.54.0): the sheet asks for one where a ticked part needs it (QA.charLevel)
    QA.S.ui.charSheet = { ticks: QA.charStartTicks(C, w), baselineWiring: w, wiring: w, level: null, checks: [], key: null, change: C.projectChange };
    QA.render();
  };
  QA.on('char-open', (t) => openCharSheet(t.dataset.wiring));
  // Close the project and characterise (0.54.0), a project's own way to the sheet: the close first, by the route
  // every close takes. Refused, nothing else is done (the outputs, the hookup and the project as they were) and the
  // refusal is shown. Closed, the program has put the Analyzer page on show and offers the project again (reopen: one step
  // with the close, so nothing after it can lose the offer); then the sheet, for the project's input wiring.
  // (the page then shown is another, from its top: the button stands far down the project's, and Reopen at the top)
  const toTop = () => { const el = $('main'); if (el) el.scrollTop = 0; };
  let closingFor = false;
  QA.on('project-characterise', async (t) => {
    if (closingFor || !QA.S.server.project) return;
    // (drawn for a project that has been closed or changed since, and not yet drawn again: nothing is done)
    if (t && t.dataset && t.dataset.change !== undefined && +t.dataset.change !== QA.S.server.projectChange) { QA.render(); return; }
    closingFor = true;
    try {
      // (this project and no other: another window may open one while this waits, and the program then closes nothing)
      const p = QA.S.server.project.path;
      if (!(await changesMade('POST /api/v1/project/close'))) return;   // (a setting still being saved: saved in its project)
      const w = QA.charPick();
      if (!(await call(() => QA.post('/api/v1/project/close', { reopen: true, project: p })))) return;
      QA.S.ui.charPick = null;                                      // (an older choice on the card: the project's wiring now)
      toTop();
      await openCharSheet(w);
    } finally { closingFor = false; }
  });
  // the project closed that way, opened as the Projects page opens one, its Analyzer page shown: the offer pressed, named
  // (the program refuses one that has gone, or with a project open), once for a press
  let reopening = false;
  QA.on('project-reopen', async (t) => {
    const x = QA.S.server.reopen;
    if (!x || reopening) return;
    // (drawn for an offer that another has replaced since, and not yet drawn again: nothing is opened)
    if (t && t.dataset && t.dataset.id !== undefined && t.dataset.id !== String(x.id)) { QA.render(); return; }
    reopening = true;
    try {
      const r = await call(() => QA.post('/api/v1/projects/open', { reopen: x.id }));
      if (r) { await setView({ page: 'analyzer' }); toTop(); QA.toast('Opened ' + r.project.name + '.'); }
    } finally { reopening = false; }
  });
  // the window coming to the front with a project offered: the state read again, since its folder may have been moved,
  // renamed or deleted in the Finder meanwhile (nothing else tells the program)
  const inFront = () => { if (document.visibilityState !== 'hidden' && (QA.S.server || {}).reopen) QA.onCountdownEnd(); };
  window.addEventListener('focus', inFront);
  document.addEventListener('visibilitychange', inFront);
  // the choice is the person's, kept for this window session (QA.charPick)
  QA.on('char-pick', (t) => { QA.S.ui.charPick = { unit: ((QA.S.char || {}).unit || {}).label || '', v: t.dataset.v }; QA.render(); });
  QA.on('char-level', (t) => {
    const sh = QA.S.ui.charSheet, C = QA.S.char;
    const x = C && C.sheet && C.sheet.levels.find((y) => y.dbv === +t.dataset.v);
    // above the open project's ceiling, or not needed by what is ticked: greyed, said why
    if (!sh || !x || x.enabled === false || !QA.charLevel(sh).needed) return;
    sh.level = x.dbv; QA.charSettle(sh); QA.render();
  });
  QA.on('char-analyzer-source', async () => { if (await QA.set('dac', 'source', 'Analyzer outputs')) { const n = QA.charAsk(); const C = await call(() => QA.post('/api/v1/analyzer/characterise/prepare', {})); QA.charTake(n, C); QA.render(); } });
  QA.on('char-tick', (t) => { const sh = QA.S.ui.charSheet; if (!sh) return; sh.ticks[t.dataset.key] = !sh.ticks[t.dataset.key]; QA.charSettle(sh); QA.render(); });
  QA.on('char-wiring', (t) => { const sh = QA.S.ui.charSheet; if (!sh) return; sh.baselineWiring = t.dataset.v; QA.render(); });
  // (a box drawn for another level, pressed before the sheet was drawn again: its sentence is not the one in force, so
  // the press is dropped and the sheet drawn; the box's own state is taken, never the opposite of what was stored)
  QA.on('char-check', (t) => {
    const sh = QA.S.ui.charSheet;
    if (!sh) return;
    QA.charSettle(sh);
    const i = +t.dataset.i;
    if ((t.dataset.key !== undefined && t.dataset.key !== String(sh.key)) || !(i >= 0 && i < sh.checks.length)) { QA.render(); return; }
    sh.checks[i] = typeof t.checked === 'boolean' ? t.checked : !sh.checks[i];
    QA.render();
  });
  QA.on('char-cancel', () => { QA.S.ui.charSheet = null; QA.render(); });
  QA.on('char-start', async () => {
    const sh = QA.S.ui.charSheet;
    // only on the level that stands now (the one chosen, or 0 dBV where none is needed), its own hookup's ticks all made
    // for it, and never inside a project, which the sheet is not for
    const lv = sh && !QA.S.server.project ? QA.charSettle(sh).lv : null;
    if (sh && !lv) QA.render();
    if (!lv || sh.key !== lv.hookup.key || sh.checks.length !== lv.hookup.checks.length || !sh.checks.every(Boolean)) return;
    const op = String((((QA.S.server.settings || {}).session) || {}).operator || '').trim();
    const req = Object.assign(QA.charBody(sh), { level: lv.dbv, confirm: { key: sh.key, checks: sh.checks.slice() } }, op ? { by: op } : {});
    const r = await call(() => QA.post('/api/v1/analyzer/characterise', req));
    if (r) { QA.S.ui.charSheet = null; QA.render(); }
  });
  QA.on('char-view', async (t) => { if (!t.dataset.job) await fetchChar(); QA.S.ui.charView = { job: t.dataset.job || null, wiring: t.dataset.wiring || null }; QA.render(); });
  QA.on('char-view-close', () => { QA.S.ui.charView = null; QA.render(); });
  QA.on('char-view-rate', (t) => { if (QA.S.ui.charView) { QA.S.ui.charView.rate = +t.dataset.v; QA.render(); } });
  // the 384 kHz check: a part run (its prompt then says what to connect), its figures shown, the way to it from the
  // greyed control
  QA.on('c384-run', async (t) => {
    const op = String((((QA.S.server.settings || {}).session) || {}).operator || '').trim();
    await call(() => QA.post('/api/v1/analyzer/check384', op ? { part: t.dataset.part, by: op } : { part: t.dataset.part }));
  });
  QA.on('c384-csv', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'save', types: ['CSV (*.csv)'], name: '384 kHz check.csv', start: QA.S.server.app.dataDir }));
    if (d && d.path) { const r = await call(() => QA.post('/api/v1/analyzer/check384/export', { path: d.path })); if (r) QA.toast('Saved ' + r.path); }
  });
  QA.on('c384-view', async () => { if (!QA.S.ui.c384Open) await fetchC384(); QA.S.ui.c384Open = !QA.S.ui.c384Open; QA.render(); });
  QA.on('c384-go', async () => {
    await fetchC384();
    delete QA.S.ui.folded[QA.page() + ':384 kHz check'];
    QA.render();
    const el = document.querySelector('.c384-head');
    if (el) { el.scrollIntoView({ block: 'center' }); const b = document.querySelector('[data-act="c384-run"]'); if (b) b.focus(); }
  });
  QA.on('char-end-close', () => { const j = QA.charJob(); if (j) QA.charEndPut(j); QA.render(); });
  // A choice a prompt offers (Check polarity now, Skip it, Finish): the Continue that carries it
  QA.on('job-choose', (t) => QA.actions['job-continue']({ dataset: { choice: t.dataset.id, job: t.dataset.job, n: t.dataset.n } }));
  QA.on('job-continue', async (t) => {
    t = t || { dataset: {} };
    const j = QA.S.server.job;
    if (!j || j.state !== 'waiting') return;
    // one Continue per prompt: a second click on the banner already answered (a double click: the window's copy of the
    // job is a moment behind) sends nothing, rather than an error for a stop the first click carried on
    // the prompt the button was drawn for, never the one the window's copy holds now: a Continue for a prompt no longer
    // up is refused by the app (prompt_changed), and the new one stays up for the person to read
    if (t.dataset.job && t.dataset.job !== j.id) return;
    const n = t.dataset.n !== undefined ? +t.dataset.n : (j.prompt ? j.prompt.n : 0);
    const key = j.id + ' ' + n;
    if (QA.S.ui.continued === key) return;
    QA.S.ui.continued = key;
    const op = String((((QA.S.server.settings || {}).session) || {}).operator || '').trim();
    // the prompt on show is the one answered: if a script carried the job on meanwhile and it now asks something new,
    // the app answers prompt_changed and the new prompt stays up for the person to read
    const el0 = $('jobAnswer'), el = el0 && el0.dataset.key === key ? el0 : null, body = { prompt: n };
    const needs = (j.prompt && j.prompt.needs) || '';
    if (needs === 'choice' && !t.dataset.choice) { QA.S.ui.continued = null; return; }       // only its own buttons answer it
    if ((needs === 'answer' || needs === 'choice or answer') && !t.dataset.choice && !(el && el.value.trim())) { QA.S.ui.continued = null; QA.toast('Type ' + (j.prompt.note || 'the answer') + ' first.'); return; }
    if (op) body.by = op;
    if (t.dataset.choice) body.choice = t.dataset.choice;
    else if (el) { body.answer = el.value; el.blur(); }
    const r = await call(() => QA.post('/api/v1/jobs/' + j.id + '/continue', body));
    // what was typed goes only once it is taken, and only if it is still the draft of the prompt answered: a late
    // answer never clears what is being typed for the next prompt
    if (r && QA.S.ui.jobAnswerKey === key) QA.S.ui.jobAnswer = '';
    if (!r && QA.S.ui.continued === key) QA.S.ui.continued = null;   // not carried on: the button answers again
  });
  // -- recipes ---------------------------------------------------------------------------------------------------------------
  QA.on('recipe-run', async (t) => {
    const at = QA.pressed();
    await QA.tickWrites;                                           // the last tick written first: the run takes it
    const r = QA.recipeOf(t.dataset.id), ask = r ? QA.levelRun(r) : {};
    if (ask === null) { QA.toast('Type the level first: a number in its unit.'); return; }
    // (0.52.0) Run again what failed sends its steps (data-steps); Run, every ticked step. The sheet and its gates are the same
    QA.S.ui.pendingOnly = t.dataset.steps ? t.dataset.steps.split(',').map((x) => +x) : null;
    QA.S.ui.recipeFocus = t.dataset.id;
    QA.S.ui.tickNotice = null;
    QA.S.ui.pendingRecipe = t.dataset.id;
    QA.S.ui.pendingLevels = ask;                                    // every level's pick, as the card shows it
    if (r && !QA.S.server.hookup.confirmed) QA.readSequence(r);     // what it will play, for the sheet's words (the sheet waits for nothing)
    const hk = await call(() => QA.get('/api/v1/hookup'));        // the checks follow the latest settings
    if (hk && QA.S.server) QA.S.server.hookup = hk;
    // what the person must know or set before it starts (a warm-up, the volume) is on this one sheet, confirmed once with
    // the hookup: the run then stops only where the bench must change (the owner, 26 November)
    // the `before` of the level picked, as the app binds it (GET /recipes/{id}?levels=), not the default level's
    // (from the very picks Run sends, taken before anything was fetched, never the card read again; a fetch that fails
    // stops here, never the default level's words instead)
    let bound = r;
    const L = (r && r.levels) || {}, q = {};
    Object.keys(ask || {}).forEach((n) => { if (!L[n] || ask[n] !== L[n].default) q[n] = ask[n]; });
    if (r && Object.keys(q).length) {
      bound = await call(() => QA.get('/api/v1/recipes/' + r.id, { levels: q }));
      if (!bound) { QA.S.ui.pendingRecipe = null; QA.toast('The sequence’s words for these levels could not be read: nothing was started.'); return; }
    }
    // (stopped meanwhile, or a change made before Run failed meanwhile: nothing starts, and no sheet opens for it)
    const over = QA.overtaken(at, startOf('recipe'));
    if (over) { QA.fail(over); return; }
    const before = (bound && bound.before) || '';
    if (!QA.S.server.hookup.confirmed) { QA.S.ui.sheet = { action: 'recipe', meas: QA.page(), checks: QA.S.server.hookup.checks.map(() => false), why: false, key: QA.S.server.hookup.key, before, beforeOk: false }; QA.render(); return; }
    // the hookup holds: the sheet asks only what is to be set first (its hookup isn't asked again, nor sent again)
    if (before) { QA.S.ui.sheet = { action: 'recipe', meas: QA.page(), checks: [], why: false, key: QA.S.server.hookup.key, before, beforeOk: false, hookupHeld: true }; QA.render(); return; }
    go('recipe', QA.page());
  });
  QA.on('recipe-rerun', (t) => QA.actions['recipe-run'](t));
  // (0.52.0) the Test sequences page's table: a sequence's steps shown (a card's Steps), its ticks, Undo of the steps
  // turned off with one, Abort this step and Skip this rest
  QA.on('recipe-steps', (t) => { QA.S.ui.recipeFocus = t.dataset.id; QA.S.ui.roundPick = null; QA.render(); setTimeout(() => { const c = document.getElementById('recipeRun'); if (c && c.scrollIntoView) c.scrollIntoView({ block: 'start' }); }, 50); });
  // (the fix round, S9) a tick is written before the next one is sent, each from the list the write before left: none
  // lost; Run waits for the last write (QA.tickWrites)
  QA.tickWrites = Promise.resolve();
  const tickWrite = (fn) => { const next = QA.tickWrites.then(fn, fn); QA.tickWrites = next.catch(() => null); return next; };
  // why each step turned off with another is: its own use of a step that is off now, in words ("Step 2 uses the gain
  // that step 1 measures, so it is turned off too."), through a chain too
  QA.tickWhy = (r) => {
    const off = r.off || [];
    return (r.added || []).map((a) => {
      const d = (r.dependsOn || []).find((x) => x.step === a && off.indexOf(x.uses) >= 0 && (r.added.indexOf(x.uses) < 0 || x.uses < a));
      return 'Step ' + (a + 1) + ' uses ' + (d ? d.words : 'the result of a step turned off') + ', so it is turned off too.';
    }).join(' ');
  };
  QA.on('step-tick', (t) => tickWrite(async () => {
    const rid = t.dataset.id, i = +t.dataset.i, was = (((QA.S.server || {}).recipeOff || {})[rid] || []).slice();
    const off = t.checked ? was.filter((k) => k !== i) : was.concat([i]);
    const r = await call(() => QA.put('/api/v1/recipes/' + rid + '/steps', { off }));
    if (!r) { QA.render(); return; }
    if (QA.S.server) QA.S.server.recipeOff = Object.assign({}, QA.S.server.recipeOff || {}, { [rid]: r.off });
    QA.S.ui.tickNotice = (r.added || []).length ? { rid, was, text: QA.tickWhy(r) } : null;
    QA.render();
  }));
  QA.on('step-undo', () => tickWrite(async () => {
    const n = QA.S.ui.tickNotice;
    if (!n) return;
    const r = await call(() => QA.put('/api/v1/recipes/' + n.rid + '/steps', { off: n.was }));
    if (r && QA.S.server) QA.S.server.recipeOff = Object.assign({}, QA.S.server.recipeOff || {}, { [n.rid]: r.off });
    QA.S.ui.tickNotice = null;
    QA.render();
  }));
  QA.on('step-notice-close', () => { QA.S.ui.tickNotice = null; QA.render(); });
  // (the round sent where the job runs rounds: a late click never lands on the same step of the next round)
  const roundOf = (t) => (t.dataset.round !== undefined && t.dataset.round !== '' ? +t.dataset.round : undefined);
  QA.on('step-abort', (t) => call(() => QA.post('/api/v1/jobs/' + t.dataset.job + '/abort-step', { step: +t.dataset.i, round: roundOf(t) })));
  QA.on('rest-skip', (t) => call(() => QA.post('/api/v1/jobs/' + t.dataset.job + '/skip-rest', { step: +t.dataset.i, round: roundOf(t) })));
  QA.on('before-check', (t) => { const sh = QA.S.ui.sheet; if (!sh) return; if (sh.committing) { if (t) t.checked = !!sh.beforeOk; return; } sh.beforeOk = !sh.beforeOk; QA.render(); });
  // The recipe creator (creator.js): open it new, on a copy of any recipe (nothing saved until Save), or on one of yours
  QA.on('creator-open', (t) => QA.creator.open(t.dataset.edit ? { edit: t.dataset.edit } : t.dataset.from ? { from: t.dataset.from } : {}));
  QA.on('creator-close', () => QA.creator.close());
  QA.on('creator-save', (t) => QA.creator.save(t.dataset.as === 'new'));
  QA.on('creator-overwrite', () => QA.creator.overwrite());
  QA.on('creator-rename', () => QA.creator.rename());
  QA.on('creator-preset-drop', (t) => QA.creator.dropPreset(t.dataset.i));
  QA.on('creator-reset-all', () => QA.creator.resetAll());
  QA.on('creator-older-save', () => QA.creator.olderSave());
  QA.on('creator-older-back', () => QA.creator.olderBack());
  QA.on('creator-from-file', () => QA.creator.fromFile());
  QA.on('creator-before', (t) => QA.creator.toggleBefore(t.dataset.i));
  QA.on('creator-limit-add', (t) => QA.creator.limitAdd(+t.dataset.i));
  QA.on('creator-step-add', () => QA.creator.stepAdd());
  QA.on('creator-step-del', (t) => QA.creator.stepDel(t.dataset.i));
  QA.on('creator-step-dup', (t) => QA.creator.stepDup(t.dataset.i));
  QA.on('creator-step-move', (t) => QA.creator.stepMove(t.dataset.i, t.dataset.d));
  QA.on('creator-step-open', (t) => QA.creator.stepOpen(t.dataset.i));
  QA.on('creator-step-defaults', (t) => QA.creator.stepDefaults(t.dataset.i));
  QA.on('creator-unset', (t) => QA.creator.unset(t.dataset.i, t.dataset.g, t.dataset.k));
  QA.on('creator-follow', (t) => QA.creator.follow(t.dataset.i, t.dataset.g, t.dataset.k, t.dataset.unit));
  QA.on('creator-plain', (t) => QA.creator.plain(t.dataset.i, t.dataset.g, t.dataset.k));
  QA.on('creator-level-add', () => QA.creator.levelAdd());
  QA.on('creator-level-menu', (t) => QA.creator.levelMenu(t.dataset.l));
  QA.on('creator-level-del', (t) => QA.creator.levelDel(t.dataset.l));
  QA.on('creator-choice-add', (t) => QA.creator.choiceAdd(t.dataset.l));
  QA.on('creator-choice-del', (t) => QA.creator.choiceDel(t.dataset.l, t.dataset.j));
  QA.on('creator-summary', (t) => QA.creator.summary(t.dataset.v));
  // Recipe files: export one (a native save dialog), import one (an open dialog), show the folder they are kept in
  QA.on('recipe-export', async (t) => {
    const id = t.dataset.id;
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'save', types: ['Sequences (*.json)'], name: id + '.json', start: QA.S.server.app.dataDir }));
    if (d && d.path) await call(() => QA.exportRecipe(id, d.path));
  });
  QA.on('recipe-import', async () => {
    const st = QA.S.server;
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['Sequences (*.json)'], start: st.recipeFolder || st.app.dataDir }));
    if (d && d.path) await QA.importRecipe(d.path);
  });
  QA.on('recipe-folder', () => call(() => QA.post('/api/v1/reveal', { path: QA.S.server.recipeFolder })));
  QA.on('recipe-delete', async (t) => {
    if (QA.S.ui.recipeAsk !== t.dataset.id) { QA.S.ui.recipeAsk = t.dataset.id; QA.render(); setTimeout(() => { QA.S.ui.recipeAsk = null; QA.render(); }, 5000); return; }
    QA.S.ui.recipeAsk = null;
    const r = await call(() => QA.del('/api/v1/recipes/' + t.dataset.id));
    if (r) QA.toast('Sequence deleted.');
  });
  // The project's own loudspeaker impedance, for the response Output impedance predicts into it
  QA.on('speaker-import', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['Impedance curves (*.zma;*.txt;*.csv)'], start: QA.S.server.app.dataDir }));
    if (!d || !d.path) return;
    const r = await call(() => QA.api('PUT', '/api/v1/speaker', { path: d.path }));
    if (r) QA.toast('Loudspeaker impedance: ' + r.speaker.name + ', ' + r.speaker.points.length + ' points.');     // (chosen as Imported by the import itself)
  });
  QA.on('speaker-run', async () => {
    const rid = QA.S.server.current.imp;
    if (!rid) return;
    const r = await call(() => QA.api('PUT', '/api/v1/speaker', { run: rid }));
    if (r) QA.toast('Loudspeaker impedance: ' + r.speaker.name + ', from Impedance run ' + rid + '.');
  });
  QA.on('speaker-remove', async () => { await call(() => QA.del('/api/v1/speaker')); });
  // The bench's parts: the list is the app's own, for every project
  const partsNow = () => JSON.parse(JSON.stringify(QA.S.server.parts || { loads: [], dividers: [] }));
  QA.on('part-keep', async (t) => {
    const p = partsNow(), s = QA.settings(), kind = t.dataset.kind;
    if (kind === 'loads') p.loads.push({ ohms: s.session.load, watts: s.session.loadWatts || 0 });
    else p.dividers.push({ db: s.path.extL, maxV: s.path.extMaxV || 0 });
    const r = await call(() => QA.api('PUT', '/api/v1/parts', p));
    if (r) QA.toast((kind === 'loads' ? 'Added to saved loads: ' : 'Added to saved dividers: ') + r[kind][r[kind].length - 1].name);
  });
  QA.on('part-remove', async (t) => {
    const p = partsNow(), kind = t.dataset.kind, i = +t.dataset.i;
    if (!(i >= 0)) return;
    const gone = p[kind].splice(i, 1)[0];
    const r = await call(() => QA.api('PUT', '/api/v1/parts', p));
    if (r) QA.toast((kind === 'loads' ? 'Taken off saved loads: ' : 'Taken off saved dividers: ') + gone.name);
  });
  // Limits on other readings (0.31.0): each row of the editor carries the rule it shows and the project it was drawn in
  // (pages.js: data-was, data-project, data-ops). An edit is "this row's rule, this member, this value"; edits wait in one
  // queue; at its turn an edit is built against the row's rule as the program's last reply left it (any number of quick
  // edits of one row follow each other, each `was` the rule the one before made; a row removed by an earlier edit, or a
  // project opened meanwhile, drops it with a message), and sent as one edit (PATCH /limits/rules), the app refusing one
  // made against a rule changed elsewhere meanwhile. An Add chooses its row at its turn. Every reply, made or refused,
  // puts the program's own list into the editor and the boxes show it. One failure never stops the queue.
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const rulesNow = () => clone((QA.S.server.settings.moreLimits || {}).rules || []);
  const ruleKey = (r) => JSON.stringify(r ? [r.meas, String(r.reading || '').trim(), r.channel || 'LR', r.min === undefined || r.min === '' ? null : +r.min, r.max === undefined || r.max === '' ? null : +r.max, +r.margin || 0, r.under || [], r.nth === undefined ? null : r.nth] : null);
  const projectNow = () => (QA.S.server && QA.S.server.project ? QA.S.server.project.path : '');
  let ruleQueue = Promise.resolve(), ruleOps = 0;
  // ruleOps counts the window's own replies (pages.js puts it on each row as it draws it); ruleDels: own removals, in
  // order {op, index}; ruleFollow: "index|rule" a row showed -> what an own edit made of it {index, rule, op}, or gone
  const ruleDels = [];
  let ruleFollow = new Map();
  QA.ruleOps = () => ruleOps;
  // the program's own list into the editor, drawn again; `box`, the box of an edit refused ({f, i}): put back to the
  // kept value, unless it has the keyboard (what is being typed there, and in every other box, is never written over)
  const putList = (r, box) => {
    if (r && Array.isArray(r.rules) && QA.S.server && QA.S.server.settings) QA.S.server.settings.moreLimits = r.rules.length || Object.keys(r.curves || {}).length ? r : undefined;
    QA.forget('moreLimits');
    QA.render();
    const el = box && document.querySelector ? document.querySelector('#moreLimits input[data-rule="' + box.f + '"][data-i="' + box.i + '"]') : null;
    if (el && el !== document.activeElement) { const v = el.getAttribute('value') || ''; if (el.value !== v) el.value = v; }
  };
  const queueRule = (job) => { ruleQueue = ruleQueue.then(job).catch((e) => { QA.fail(e); }); return ruleQueue; };
  const rowOf = (t) => {
    const row = t && t.closest ? t.closest('[data-rule-row]') : null;
    if (row) { try { return { index: +row.dataset.i, was: JSON.parse(row.dataset.was), project: row.dataset.project, ops: +row.dataset.ops || 0 }; } catch (e) { return null; } }
    const i = +((t && t.dataset) || {}).i, was = rulesNow()[i];         // (a control drawn without its row: the list now)
    return was ? { index: i, was, project: projectNow(), ops: ruleOps } : null;
  };
  // the row's rule as the last reply left it: shifted past the window's own removals made since it was drawn, then each
  // own edit of it followed in turn; null where an own edit removed it
  const ruleNow = (row) => {
    let cur = { index: row.index, rule: row.was };
    ruleDels.forEach((d) => { if (d.op >= row.ops && d.index < cur.index) cur.index -= 1; });
    for (let n = 0; n < 1000; n++) {
      const f = ruleFollow.get(cur.index + '|' + ruleKey(cur.rule));
      if (!f || f.op < row.ops) break;                // (an edit the row's own draw already showed: nothing to follow)
      if (f.gone) return null;
      cur = f;
    }
    return cur;
  };
  const sendEdit = async (edit, project, done, box) => {
    try {
      // (the project it was made in goes with it: the program refuses it where another is open by then)
      const r = await QA.api('PATCH', '/api/v1/limits/rules', { index: edit.index, was: edit.was, rule: edit.rule, project });     // (an Add: rule alone)
      if (projectNow() !== project) return;
      if (done) done(r);
      ruleOps += 1;
      putList(r);
    } catch (e) {
      QA.fail(e);
      // (the list of the project that is open now, whichever it is, into the editor)
      try { putList(await QA.api('GET', '/api/v1/limits'), box); } catch (e2) { putList(null, box); }
    }
  };
  const editRow = (row, make, box) => queueRule(async () => {
    if (!row) return;
    if (projectNow() !== row.project) { QA.toast('Limits on other readings: another project is open now. Not changed.', 6000); return; }
    const cur = ruleNow(row);
    if (!cur) { QA.toast('That limit was removed meanwhile. Not changed.', 6000); return; }
    const list = rulesNow();
    const at = list[cur.index] && ruleKey(list[cur.index]) === ruleKey(cur.rule) ? cur.index : list.findIndex((x) => ruleKey(x) === ruleKey(cur.rule));
    let rule;
    try { rule = make(clone(cur.rule)); } catch (e) { QA.fail(e); putList(null, box); return; }
    if (rule === undefined) return;
    await sendEdit({ index: cur.index, was: cur.rule, rule }, row.project, (r) => {
      const idx = at >= 0 ? at : cur.index;
      if (rule === null) {
        const moved = new Map();
        ruleFollow.forEach((f, k) => { const [i0, ...rest] = k.split('|'); const i = +i0; moved.set((i > idx ? i - 1 : i) + '|' + rest.join('|'), f.gone ? f : { index: f.index > idx ? f.index - 1 : f.index, rule: f.rule, op: f.op }); });
        ruleFollow = moved;
        ruleDels.push({ op: ruleOps, index: idx });
        ruleFollow.set(idx + '|' + ruleKey(cur.rule), { gone: true, op: ruleOps });
        if (cur.index !== idx) ruleFollow.set(cur.index + '|' + ruleKey(cur.rule), { gone: true, op: ruleOps });
      } else {
        const k = r.rules[idx] && ruleKey(r.rules[idx]) === ruleKey(rule) ? idx : r.rules.findIndex((x) => ruleKey(x) === ruleKey(rule));
        if (k >= 0) ruleFollow.set(cur.index + '|' + ruleKey(cur.rule), { index: k, rule: r.rules[k], op: ruleOps });
      }
    }, box);
  });
  // a row's first figure: the left reading where it has one, else the right (a 0 is a figure)
  const firstFigure = (row) => { for (const c of [row[1], row[2]]) { if (/^\s*[-+−]?\d/.test(c || '')) { const v = QA.num(c); if (isFinite(v)) return v; } } return null; };
  QA.on('rule-add', async () => {
    // the first row with a figure that no rule of this page reads yet (each rule's row found as the grading finds it,
    // QA.ruleRowIndex), chosen at its turn in the queue (two quick Adds take two rows); with every such row taken,
    // nothing is added and the window says so
    const pg = QA.page(), project = projectNow();
    await queueRule(async () => {
      if (projectNow() !== project) { QA.toast('Limits on other readings: another project is open now. Not changed.', 6000); return; }
      const rd = QA.S.readings[pg] || {}, rows = rd.rows || [], places = rd.places || rows.map((r) => ({ reading: String(r[0]).trim() }));
      if (!rows.length) return;
      const used = rulesNow().filter((r) => r.meas === pg).map((r) => QA.ruleRowIndex(pg, r, places));
      const i = rows.findIndex((r, j) => places[j] && used.indexOf(j) < 0 && firstFigure(r) !== null);
      if (i < 0) { QA.toast('Every result with a figure here has a limit already: none added.', 6000); return; }
      const v = firstFigure(rows[i]);
      await sendEdit({ rule: Object.assign({ meas: pg, reading: places[i].reading, channel: 'LR', min: null, max: Math.ceil(v * 10 + 1e-9) / 10, margin: 0 },
        places[i].under ? { under: places[i].under } : {}, places[i].nth !== undefined ? { nth: places[i].nth } : {}) }, project);
    });
  });
  QA.on('rule-del', (t) => editRow(rowOf(t), () => null));
  QA.on('curve-import', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['Limit curves (*.txt;*.csv)'], start: QA.S.server.app.dataDir }));
    if (!d || !d.path) return;
    const r = await call(() => QA.api('PUT', '/api/v1/limits/curve/' + QA.page(), { path: d.path }));
    if (r) QA.toast('Limit curve: ' + r.curves[QA.page()].name + ', ' + r.curves[QA.page()].points.length + ' points.');
  });
  // A limit curve made or changed by hand: a table of points, drawn on the graph as it is typed, kept on Save
  QA.on('curve-edit', () => {
    const pg = QA.page(), cur = ((QA.S.server.settings.moreLimits || {}).curves || {})[pg];
    QA.S.ui.curveEdit = QA.S.ui.curveEdit && QA.S.ui.curveEdit.page === pg ? null : { page: pg, name: cur ? cur.name : (pg === 'tvf' ? 'THD+N limit' : 'Response window'), tol: pg === 'tvf' ? 6 : 0.5,
      points: cur ? cur.points.map((p) => p.slice()) : (pg === 'tvf' ? [[20, null, -60], [20000, null, -60]] : [[20, -1, 1], [1000, -0.5, 0.5], [20000, -1, 1]]) };
    QA.graph.invalidate(); QA.render();
  });
  QA.on('curve-cancel', () => { QA.S.ui.curveEdit = null; QA.graph.invalidate(); QA.render(); });
  QA.on('curve-point-add', () => { const ed = QA.S.ui.curveEdit; if (!ed) return; const last = ed.points[ed.points.length - 1]; ed.points.push([last && +last[0] > 0 ? Math.min(96000, +last[0] * 2) : 1000, last ? last[1] : null, last ? last[2] : null]); QA.graph.invalidate(); QA.render(); });
  QA.on('curve-point-del', (t) => { const ed = QA.S.ui.curveEdit; if (!ed) return; ed.points.splice(+t.dataset.i, 1); QA.graph.invalidate(); QA.render(); });
  QA.on('curve-from-run', () => {
    const ed = QA.S.ui.curveEdit, pg = QA.page(), r = QA.S.results[pg] && QA.S.results[pg].results;
    if (!ed || !r) return;
    const tol = Math.abs(QA.num(ed.tol)) || (pg === 'tvf' ? 6 : 0.5), pts = [];
    if (pg === 'fr') {
      const c = (r.channelsPlayed || 'L').charAt(0), g = r.graph[c] || r.graph.L, ref = r.refHz || 1000;
      const at = (hz) => { let i = 0; g.f.forEach((f, k) => { if (Math.abs(Math.log(f / hz)) < Math.abs(Math.log(g.f[i] / hz))) i = k; }); return g.gain[i]; };
      const g0 = at(ref);
      [20, 31.5, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 16000, 20000].filter((hz) => hz >= g.f[0] && hz <= g.f[g.f.length - 1]).forEach((hz) => { const v = at(hz) - g0; pts.push([hz, +(v - tol).toFixed(2), +(v + tol).toFixed(2)]); });
    } else (r.steps || []).forEach((st) => { const v = Math.max.apply(null, ['L', 'R'].map((c) => (st[c] && st[c].thdn !== null && st[c].thdn !== undefined ? st[c].thdn : -999))); if (v > -900) pts.push([+(st.set > 0 ? st.set : st.f).toPrecision(4), null, +(v + tol).toFixed(1)]); });     // at the step's set frequency, as the curve grades it
    if (pts.length < 2) { QA.toast('This run has too few points to make a curve from.'); return; }
    ed.points = pts; ed.tol = tol;
    QA.graph.invalidate(); QA.render();
  });
  QA.on('curve-save', async () => {
    const ed = QA.S.ui.curveEdit, good = ed && QA.curveNow(ed.page);
    if (!good) return;
    const r = await call(() => QA.api('PUT', '/api/v1/limits/curve/' + ed.page, { name: ed.name, points: good.points }));
    if (r) { QA.S.ui.curveEdit = null; QA.toast('Limit curve saved: ' + r.curves[QA.page()].name + ', ' + r.curves[QA.page()].points.length + ' points.'); QA.graph.invalidate(); QA.render(); }
  });
  QA.on('curve-remove', async () => { await call(() => QA.del('/api/v1/limits/curve/' + QA.page())); });
  QA.on('compare-save', async () => {
    const pg = QA.page(), t = (QA.S.compare[pg] || {}).t;         // the table on show, in the mode it was made in
    const r = await call(() => QA.post('/api/v1/compare/' + pg + '/save', t && t.analysis === 'measured' ? { analysis: 'measured' } : {}));
    if (r) QA.toast('Saved ' + r.name + ' (' + r.rows + ' results, ' + r.runs.length + ' runs)');
  });
  QA.on('baseline-forget', async () => {
    const r = await call(() => QA.del('/api/v1/baseline'));
    if (r) QA.toast('Baseline forgotten. To save a new one, run the Analyzer baseline sequence.');
  });
  QA.on('report', async (t) => {
    QA.toast('Making the report…', 20000);
    const body = { format: t.dataset.fmt || 'both' };
    if (t.dataset.run) body.runIds = [t.dataset.run];
    // the run on show as the window shows it: its graph's selection (its mode, its view and tone, kept or raw and the
    // fitted lines), drawn whole
    const sel = selections();
    if (Object.keys(sel).length) { body.selection = sel; body.tones = 'shown'; }
    const r = await call(() => QA.post('/api/v1/report', body));
    if (r) QA.toast('Saved ' + r.files.length + ' file' + (r.files.length === 1 ? '' : 's') + ' in ' + r.dir.split('/').slice(-3).join('/'), 12000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.files[r.files.length - 1] })) }]);
  });
  QA.on('reveal', (t) => call(() => QA.post('/api/v1/reveal', { path: t.dataset.path })));
  // All project settings in one file, and project archives
  const dialog = (kind, types, name) => call(() => QA.post('/api/v1/dialog', { kind, types, name, start: QA.S.server.app.dataDir }));
  // A measurement's saved setups
  QA.on('preset-save', async () => {
    const el = $('pName'), name = QA.nameAsKept(el ? el.value : QA.S.ui.pName || ''), pg = QA.page();
    if (!name) { QA.toast('Give the preset a name first.'); return; }
    const r = await call(() => QA.api('PUT', '/api/v1/presets/' + pg, { name }));
    if (r) { QA.S.ui.pName = ''; if (el) { el.value = ''; el.blur(); } QA.toast('Saved ' + QA.titles[pg] + '’s settings as ' + name + '.'); QA.render(); }
  });
  QA.on('preset-apply', async (t) => {
    const r = await call(() => QA.post('/api/v1/presets/' + QA.page() + '/apply', { name: t.dataset.name }));
    if (r) QA.toast(t.dataset.name + ': ' + r.changed + ' setting' + (r.changed === 1 ? '' : 's') + ' changed' + (r.ignored.length ? '; left out ' + r.ignored.slice(0, 3).join(', ') : '') + '.', 8000);
  });
  QA.on('preset-delete', (t) => call(() => QA.del('/api/v1/presets/' + QA.page() + '/' + encodeURIComponent(t.dataset.name))));
  QA.on('setup-export', async () => {
    const d = await dialog('save', ['Project settings (*.json)'], ((QA.S.server.settings.session.device || QA.S.server.project.name || 'setup') + '.qa403setup.json').replace(/[\/:]/g, '-'));
    if (!d || !d.path) return;
    const r = await call(() => QA.post('/api/v1/setup/export', { path: d.path }));
    if (r) QA.toast('Saved ' + r.path.split('/').pop(), 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.path })) }]);
  });
  // A WAV file of the frequency sweep's tones, for an outside source to play back
  QA.on('tvf-testfile', async () => {
    const F = QA.settings().tvf;
    const d = await dialog('save', ['WAVE files (*.wav)'], 'test tones, ' + QA.stepPoints(F, 'tvf').length + ' tones, ' + F.fileRate + ' Hz ' + F.fileBits + ' bit.wav');
    if (!d || !d.path) return;
    const r = await call(() => QA.post('/api/v1/tvf/testfile', { path: d.path }));
    if (r) QA.toast('Saved ' + r.path.split('/').pop() + ': ' + r.tones + ' tones, ' + QA.clock(r.seconds) + (r.short ? '. Each tone is shorter than the ' + r.needS + ' s this sweep needs to record one.' : ''), 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.path })) }]);
  });
  QA.on('setup-import', async () => {
    const p = QA.S.server.project;                                  // (the project it is started for: refused if another is open by then)
    if (!p) return;
    const d = await dialog('open', ['Project settings (*.json)']);
    if (!d || !d.path) return;
    const r = await call(() => QA.post('/api/v1/setup', { path: d.path, project: p.path, who: p.who }));
    if (!r) return;
    QA.takeSettings(r);
    QA.S.ui.imported = { changed: r.changed, also: r.also || [], ignored: r.ignored };  // (what is in force now, said in one window: pages.js importedSheet)
    QA.render();
  });
  QA.on('imported-close', () => { QA.S.ui.imported = null; QA.render(); });
  QA.on('project-export', async () => {
    const d = await dialog('save', ['Zip archives (*.zip)'], QA.S.server.project.name.replace(/[\/:]/g, '-') + '.zip');
    if (!d || !d.path) return;
    QA.toast('Exporting…', 60000);
    const r = await call(() => QA.post('/api/v1/project/export', { path: d.path }));
    if (r) QA.toast('Saved ' + r.path.split('/').pop() + ' (' + (r.bytes / 1e6).toFixed(1) + ' MB)', 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.path })) }]);
  });
  // Runs out to a file and in from one (or from another project's folder)
  QA.on('xfer-export', () => { const pick = {}; const cur = QA.S.server.current; Object.keys(cur).forEach((k) => { if (cur[k]) pick[cur[k]] = true; }); QA.S.ui.xfer = { mode: 'export', pick }; QA.render(); });
  QA.openImport = async (path) => {
    const r = await call(() => QA.post('/api/v1/runs/import', { path, list: true }));
    if (!r) return null;
    if (!r.runs.length) { QA.toast('There are no runs in ' + path.split('/').pop() + '.'); return r; }
    const pick = {};
    r.runs.forEach((x) => { pick[x.id] = true; });
    QA.S.ui.xfer = { mode: 'import', path: r.path, from: r.from, list: r.runs.slice().reverse(), pick };
    QA.render();
    return r;
  };
  QA.on('xfer-import', async () => { const d = await dialog('open', ['Runs and project archives (*.zip)']); if (d && d.path) await QA.openImport(d.path); });
  QA.on('xfer-import-folder', async () => { const d = await dialog('folder'); if (d && d.path) await QA.openImport(d.path); });
  QA.on('xfer-pick', (t) => { const p = QA.S.ui.xfer.pick; p[t.dataset.id] = !p[t.dataset.id]; QA.render(); });
  QA.on('xfer-all', (t) => { const x = QA.S.ui.xfer; const list = x.mode === 'export' ? QA.runs() : x.list || []; x.pick = {}; if (t.dataset.v === '1') list.forEach((r) => { x.pick[r.id] = true; }); QA.render(); });
  QA.on('xfer-cancel', () => { QA.S.ui.xfer = null; QA.render(); });
  QA.exportRunsTo = async (ids, path) => {
    QA.toast('Exporting…', 60000);
    const r = await call(() => QA.post('/api/v1/runs/export', { runIds: ids, path }));
    if (r) QA.toast('Saved ' + r.runs.length + ' run' + (r.runs.length === 1 ? '' : 's') + ' in ' + r.path.split('/').pop() + ' (' + (r.bytes / 1e6).toFixed(1) + ' MB)', 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.path })) }]);
    return r;
  };
  QA.on('xfer-go', async () => {
    const x = QA.S.ui.xfer;
    if (x.mode === 'export') {
      const ids = QA.runs().map((r) => r.id).filter((id) => x.pick[id]);
      const d = x.path ? { path: x.path } : await dialog('save', ['Runs archives (*.zip)'], QA.S.server.project.name.replace(/[\/:]/g, '-') + ' runs.qa403runs.zip');
      if (!d || !d.path) return;
      QA.S.ui.xfer = null;
      QA.render();
      await QA.exportRunsTo(ids, d.path);
    } else {
      const ids = (x.list || []).map((r) => r.id).filter((id) => x.pick[id]).sort();
      QA.S.ui.xfer = null;
      QA.render();
      const r = await call(() => QA.post('/api/v1/runs/import', { path: x.path, runIds: ids }));
      if (r) QA.toast('Imported ' + r.imported.length + ' run' + (r.imported.length === 1 ? '' : 's') + ' from ' + r.from + ': ' + r.imported.slice(0, 4).map((i) => i.id).join(', ') + (r.imported.length > 4 ? '…' : '') + '.', 10000);
    }
  });
  // what each page built on a presentation draws of its run on show, whole: a report takes its mode, its view and its
  // tone from it, never resolving them again
  const selections = () => { const sel = {}; QA.MEAS.forEach((m) => { const x = QA.present && QA.present.of(m) ? QA.graph.selection(m) : null; if (x) sel[m] = x; }); return sel; };
  // The report builder: the last choices are kept for next time (in this window)
  // (opened from a recipe run's card, it offers that run and its series as what to report, and starts on one of them)
  const openReport = (one) => {
    const prev = QA.S.ui.report || {}, mine = (x) => x === 'recipeRun' || x === 'series';
    QA.S.ui.report = { scope: one ? one.scope : mine(prev.scope) ? 'shown' : prev.scope || 'shown', pick: prev.pick || {}, format: prev.format || 'pdf', theme: prev.theme || 'light', views: prev.views || 'shown', analysis: prev.analysis || 'now', tones: prev.tones || 'shown', title: prev.title || '',
      sections: Object.assign({ cover: true, summary: true, grades: true, contents: false, graph: true, harmonics: false, readings: true, checks: true, settings: true, notes: true, combined: false, log: false, record: false }, prev.sections || {}), open: true };
    if (one) Object.assign(QA.S.ui.report, { recipeRun: one.recipeRun, series: one.series || null, nRun: one.nRun, nSeries: one.nSeries, rounds: one.rounds });
    QA.render();
  };
  QA.on('report-open', () => openReport(null));
  // Report this run (the Recipes page's card): the run the table shows, or the whole series it is a round of
  QA.on('recipe-report', (t) => {
    const all = QA.recipeRunsAll(QA.S.server).list, runsOf = (x) => ((x && x.steps) || []).filter((y) => y.runId).length;
    const run = all.find((x) => x.id === t.dataset.run), rounds = t.dataset.series ? all.filter((x) => x.job === t.dataset.series && x.series) : [];
    openReport({ scope: t.dataset.series ? 'series' : 'recipeRun', recipeRun: t.dataset.run, series: t.dataset.series || null, nRun: runsOf(run), nSeries: rounds.reduce((a, x) => a + runsOf(x), 0), rounds: rounds.length });
  });
  QA.on('rs-set', (t) => { QA.S.ui.report[t.dataset.k] = t.dataset.v; QA.render(); });
  QA.on('rs-sec', (t) => { const s = QA.S.ui.report.sections; s[t.dataset.k] = !s[t.dataset.k]; QA.render(); });
  QA.on('rs-pick', (t) => { const p = QA.S.ui.report.pick; p[t.dataset.id] = !p[t.dataset.id]; QA.render(); });
  QA.on('rs-cancel', () => { QA.S.ui.report.open = false; QA.render(); });
  QA.on('rs-make', async () => {
    const rs = QA.S.ui.report, el = document.querySelector('[data-rs-title]');
    if (el) rs.title = el.value;
    const body = { format: rs.format, theme: rs.theme, sections: rs.sections, title: rs.title, views: rs.views, tones: rs.tones || 'default' };
    // what each page built on a presentation draws of its run on show, whole: the report takes its mode, its view and its
    // tone from it, never resolving them again
    const sel = selections();
    if (Object.keys(sel).length) body.selection = sel;
    if (rs.scope === 'pick') body.runIds = Object.keys(rs.pick).filter((k) => rs.pick[k]);
    else if (rs.scope === 'recipeRun') body.recipeRun = rs.recipeRun;
    else if (rs.scope === 'series') body.series = rs.series;
    else body.scope = rs.scope;
    if (rs.scope !== 'recipeRun' && rs.scope !== 'series') body.analysis = rs.analysis;
    rs.open = false;
    QA.toast('Making the report…', 60000);
    const r = await call(() => QA.post('/api/v1/report', body));
    if (r) QA.toast('Saved ' + r.files.length + ' file' + (r.files.length === 1 ? '' : 's') + ' (' + r.runs.length + ' run' + (r.runs.length === 1 ? '' : 's') + (r.pages ? ', ' + r.pages + ' pages' : '') + ') in ' + r.dir.split('/').slice(-3).join('/'), 12000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.files[r.files.length - 1] })) }]);
  });
  QA.on('toast-act', (t) => { const a = QA.S.ui.toast && QA.S.ui.toast.actions[+t.dataset.i]; if (a && a.fn) a.fn(); QA.S.ui.toast = null; QA.render(); });
  QA.on('film-open', (t) => call(() => QA.post('/api/v1/runs/' + t.dataset.id + '/open', { wait: false })));
  // a sequence's step: its run, shown as it was measured and graded; nothing of the page's settings is changed
  QA.on('step-open', (t) => call(() => QA.post('/api/v1/runs/' + t.dataset.id + '/open', { wait: false })));
  QA.on('film-overlay', async (t) => {
    const page = QA.page(), id = t.dataset.id;
    const cur = (QA.S.server.overlays[page] || []).slice();
    const i = cur.indexOf(id);
    if (i >= 0) cur.splice(i, 1); else { if (cur.length >= 4) cur.shift(); cur.push(id); }
    await call(() => QA.put('/api/v1/overlays/' + page, { runIds: cur }));
  });
  QA.on('overlay-remove', async (t) => {
    const page = QA.page();
    await call(() => QA.put('/api/v1/overlays/' + page, { runIds: (QA.S.server.overlays[page] || []).filter((x) => x !== t.dataset.id) }));
  });
  let delTimer = null;
  QA.on('film-delete', async (t) => {                          // into the trash, with Undo: no need to ask first
    const id = t.dataset.id;
    const r = await call(() => QA.del('/api/v1/runs/' + id));
    if (r) QA.toast(id + ' moved to the trash.', 8000, [{ label: 'Undo', fn: () => call(() => QA.post('/api/v1/trash/' + id + '/restore', {})) }]);
  });
  QA.on('trash-toggle', () => { QA.S.ui.trashOpen = !QA.S.ui.trashOpen; QA.S.ui.emptyAsk = false; QA.render(); });
  QA.on('trash-restore', (t) => call(() => QA.post('/api/v1/trash/' + t.dataset.id + '/restore', {})));
  QA.on('trash-empty', async () => {
    if (!QA.S.ui.emptyAsk) { QA.S.ui.emptyAsk = true; QA.render(); clearTimeout(delTimer); delTimer = setTimeout(() => { QA.S.ui.emptyAsk = false; QA.render(); }, 5000); return; }
    QA.S.ui.emptyAsk = false;
    const r = await call(() => QA.del('/api/v1/trash'));
    if (r) { QA.S.ui.trashOpen = false; QA.toast(r.deleted + ' run' + (r.deleted === 1 ? '' : 's') + ' deleted for good.'); }
  });
  // A run's note, written on its card
  QA.on('note-edit', (t) => { const r = QA.runs().find((x) => x.id === t.dataset.id); QA.S.ui.noteEdit = { id: t.dataset.id, text: (r && r.note) || '', name: (r && r.name) || '', name0: (r && r.name) || '', text0: (r && r.note) || '' }; QA.render(); setTimeout(() => { const el = $('noteInput'); if (el) el.focus(); }, 0); });
  // (the film strip isn't redrawn while a box in it has the focus, so the note box gives it up before it goes)
  const leaveNote = () => { for (const id of ['noteInput', 'nameInput']) { const el = $(id); if (el && document.activeElement === el) el.blur(); } QA.S.ui.noteEdit = null; };
  QA.on('note-cancel', () => { leaveNote(); QA.render(); });
  QA.on('note-save', async (t) => {
    const ed = QA.S.ui.noteEdit || {}, el = $('noteInput'), text = el ? el.value : ed.text || '';
    const nel = $('nameInput'), name = (nel ? nel.value : ed.name || '').trim();
    leaveNote();
    if (name !== (ed.name0 || '')) await call(() => QA.api('PUT', '/api/v1/runs/' + t.dataset.id + '/name', { name }));
    if (text !== (ed.text0 || '') || name === (ed.name0 || '')) await call(() => QA.api('PUT', '/api/v1/runs/' + t.dataset.id + '/note', { note: text }));
    QA.render();
  });
  QA.on('film-all', () => { QA.S.ui.filmAll = !QA.S.ui.filmAll; QA.S.ui.filmShow = FILM_STEP; QA.render(); });
  QA.on('film-more', () => { QA.S.ui.filmShow = (QA.S.ui.filmShow || FILM_STEP) + FILM_STEP; QA.render(); });
  QA.on('marker', (t) => { QA.S.ui.mk = QA.S.ui.mk === t.dataset.id ? null : t.dataset.id; QA.markerAt(QA.page()); QA.render(); });
  QA.on('marker-close', () => { QA.S.ui.mk = null; QA.render(); });
  QA.on('alert-clear', (t) => QA.api('POST', '/api/v1/alerts/clear', { kind: t.dataset.kind }).catch((e) => QA.toast(String(e.message || e), 'bad')));
  // a view of a DAC's generic result chosen in the graph's head: kept for the page while the window is open; a view the
  // page's setting names is set there too, so the report and a PNG made from outside draw it as well
  QA.on('dac-view', (t) => {
    const page = QA.page(), v = t.dataset.v, S = QA.settings()[page] || {};
    const label = QA.graph.dacViewLabel(page, v), key = S.view !== undefined ? 'view' : 'show', now = String(S[key] || '');
    // kept under the label the setting will hold, read as the report reads it (plots.view_setting)
    const after = Object.assign({}, S, label ? { [key]: label } : {});
    (QA.S.ui.dacView || (QA.S.ui.dacView = {}))[page] = { v, under: QA.graph.dacSettingView(page, after) };
    if (label && label !== now) QA.set(page, key, label);
    QA.graph.invalidate();
    QA.render();
  });
  QA.on('toggle-ch', (t) => { const k = t.dataset.ch === 'L' ? 'showL' : 'showR'; QA.S.ui[k] = !QA.S.ui[k]; QA.render(); });
  QA.on('explain', () => { QA.S.ui.explain = !QA.S.ui.explain; QA.render(); });
  QA.on('guide', () => { QA.S.ui.guide = !QA.S.ui.guide; if (!QA.S.ui.guide) { QA.S.ui.topic = null; QA.S.ui.explain = false; } QA.saveUi(); QA.render(); });
  // The title bar merged with the bar (app/titlebar.py puts the class tb on the root): the bar's empty stretches do what a
  // title bar does. A press moves the window, a double click zooms it; the app does both, asked from here.
  document.addEventListener('mousedown', (e) => {
    if (e.button !== 0 || !document.documentElement.classList.contains('tb')) return;
    const bar = document.getElementById('bar'), api = window.pywebview && window.pywebview.api;
    if (!bar || !api || !api.tb_drag || !bar.contains(e.target)) return;
    if (e.target.closest('button, a, input, select, textarea, summary, details, label, [data-act], [role="button"], [tabindex]')) return;
    e.preventDefault();
    if (e.detail === 2) api.tb_zoom(); else if (e.detail === 1) api.tb_drag();
  });
  // Commands: what the keys and the menu bar both call. Each returns true when it did something.
  QA.keyCommand = (e) => {
    const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (e.altKey) return e.code === 'KeyZ' ? (e.shiftKey ? 'redo' : 'undo') : null;       // (with Option the key's letter isn't z: its place on the keyboard is)
    if (e.shiftKey) return { r: 'once', l: 'layout-next', d: 'theme-toggle' }[k] || null;
    if (/^[0-9]$/.test(k)) return 'page-' + k;
    return { r: 'run', '.': 'stop', k: 'check', '/': 'guide', f: 'find', '[': 'run-older', ']': 'run-newer' }[k] || null;
  };
  QA.can = (sel) => { const b = document.querySelector(sel); return !!(b && !b.disabled); };
  QA.command = (name, args) => {
    if (!name || !QA.S.server) return false;
    // (a dialog open: nothing that takes the keyboard out of it, a page, the list's search, the Guide, the hookup)
    if (QA.modalBox && QA.modalBox() && /^(find|guide|check|explain|page-|run-older|run-newer|topic-)/.test(name)) return false;
    const st = QA.S.server, press = (sel) => { const b = document.querySelector(sel); if (b && !b.disabled) { b.click(); return true; } return false; };
    if (name === 'run') return press('.bar [data-act="run"]');
    // once and repeat: that way, whatever Until stopped says beside Run (its button the test that Run may start now)
    if (name === 'once') { if (!QA.can('.bar [data-act="run"]')) return false; QA.actions.single(); return true; }
    if (name === 'repeat') { if (!QA.can('.bar [data-act="run"]') || QA.runWays(QA.page()) !== 'repeat') return false; QA.actions.repeat(); return true; }
    if (name === 'stop') return press('.bar [data-act="stop"]') || press('.bar [data-act="outputs-off"]');
    if (name === 'check') return press('.bar [data-act="check"]');
    if (name === 'guide') return press('.bar [data-act="guide"]');
    if (name === 'undo') return press('.bar [data-act="settings-undo"]');
    if (name === 'redo') return press('.bar [data-act="settings-redo"]');
    if (name === 'explain') return press('.bar [data-act="explain"]');
    if (name === 'uninstall') { if (!(st.app || {}).installed || QA.modalBox()) return false; QA.actions['uninstall-open'](); return true; }
    if (name === 'find') { const f = document.getElementById('navFind'); if (f) { f.focus(); f.select(); return true; } return false; }
    // Until stopped beside Run: pressed (on: true), released (on: false), or flipped; only where the page runs both ways
    if (name === 'run-mode') {
      const pg = QA.page(), o = args || {};
      if (!QA.runWays(pg)) return false;
      QA.S.ui.untilStopped = QA.S.ui.untilStopped || {};
      QA.S.ui.untilStopped[pg] = o.on === undefined ? !QA.runsUntilStopped(pg) : !!o.on; QA.render(); return true;
    }
    if (name === 'topic-close') return QA.closePop(true) || QA.closeTopic();
    if (/^topic-/.test(name)) { const k = name.slice(6); if (!QA.S.help.topics[k]) return false; QA.S.ui.guide = true; QA.S.ui.topic = k; QA.saveUi(); QA.render(); return true; }
    if (name === 'zoom' || name === 'zoom-back' || name === 'zoom-reset') {       // the graph on show, in its own units (a script's way to it; the mouse drags a box)
      const pg = QA.page(), M = QA.isMeas(pg) && !(QA.S.live && QA.S.live.measurement === pg) ? QA.graph.model() : null;
      if (!M || !M.x) return false;
      if (name === 'zoom') {
        const a = args || {}, x0 = +a.x0, x1 = +a.x1, tall = a.y0 !== undefined && a.y0 !== null && a.y1 !== undefined && a.y1 !== null;
        if (!(isFinite(x0) && isFinite(x1) && x0 < x1) || (M.x.log && x0 <= 0) || (tall && !(+a.y0 < +a.y1)) || (tall && M.y.log && !(+a.y0 > 0))) return false;
        QA.zoom.push(pg, M, { x0, x1, y0: tall ? +a.y0 : null, y1: tall ? +a.y1 : null });
      } else if (!QA.zoom.stack(pg, M).length) return false;
      else if (name === 'zoom-back') QA.zoom.back(pg, M);
      else QA.zoom.reset(pg, M);
      QA.graph.invalidate(); QA.render();
      return true;
    }
    if (name === 'looks') return true;                                          // nothing to do: the answer carries how the window looks
    const a = args || {}, ui = QA.S.ui, flip = (now, want) => (want === undefined || want === null ? !now : !!want);
    if (name === 'descriptions') { ui.why = flip(QA.showWhy(), a.on); QA.saveUi(); QA.render(); return true; }    // Show descriptions: on, off, or flipped
    if (name === 'dates') { if (['Auto', 'ISO', 'Day first', 'Month first'].indexOf(a.format) < 0) return false; ui.dates = a.format; QA.saveUi(); QA.render(); return true; }
    if (name === 'fold') {                                                      // a panel by its key, "page:Its title"; folded true, false, or left out to flip it
      const k = QA.foldAlias(String(a.panel || ''));
      if (!/^[a-z]+:./.test(k)) return false;
      if (flip(!!ui.folded[k], a.folded)) ui.folded[k] = 1; else delete ui.folded[k];
      QA.saveUi(); QA.render(); return true;
    }
    if (name === 'tile' || name === 'tiles-all') {                               // which readings show on the page on show
      const pg = QA.page();
      if (!QA.isMeas(pg)) return false;
      if (QA.present && QA.present.of(pg)) {                                      // a page drawn from its presentation: its cards
        const p = QA.present.of(pg), u = ui.cardsOff || (ui.cardsOff = {});
        if (name === 'tiles-all') delete u[pg];
        else {
          const fs = (p.figures || []).filter((x) => x.card && (x.id === a.tile || x.tile === a.tile));
          if (!fs.length) return false;
          const cur = (u[pg] || []).slice(), shown = flip(cur.indexOf(fs[0].id) < 0, a.shown);
          fs.forEach((f) => { const i = cur.indexOf(f.id); if (!shown && i < 0) cur.push(f.id); if (shown && i >= 0) cur.splice(i, 1); });
          if (cur.length) u[pg] = cur; else delete u[pg];
        }
        QA.saveUi(); QA.render(); return true;
      }
      if (name === 'tiles-all') delete ui.tilesOff[pg];
      else {
        const k = String(a.tile || ''), cur = (ui.tilesOff[pg] || []).slice(), i = cur.indexOf(k);
        if (!k) return false;
        const shown = flip(i < 0, a.shown);
        if (!shown && i < 0) cur.push(k);
        if (shown && i >= 0) cur.splice(i, 1);
        if (cur.length) ui.tilesOff[pg] = cur; else delete ui.tilesOff[pg];
      }
      QA.saveUi(); QA.render(); return true;
    }
    if (name === 'sort' && QA.present && QA.present.of(QA.page()) && String(a.table || '') === 'steps-' + QA.page()) {
      // a stepped sweep's step table (its presentation's): by "x" (the first column), "i" (as played), a column's key
      // ("Lthdn": THD+N, L) or its heading as the window names it ("THD+N L")
      const pg = QA.page(), col = QA.present.stepColumn(pg, String(a.column || ''));
      if (col === null) return false;
      QA.present.setStepSort(pg, col, a.descending ? -1 : 1);
      QA.render(); return true;
    }
    if (name === 'sort') {                                                      // a table by one of its columns
      if (!a.table || !a.column || !document.querySelector('[data-act="sort"][data-table="' + String(a.table).replace(/"/g, '') + '"][data-key="' + String(a.column).replace(/"/g, '') + '"]')) return false;
      (ui.sort || (ui.sort = {}))[a.table] = { key: String(a.column), dir: a.descending ? -1 : 1 };
      QA.render(); return true;
    }
    if (name === 'channel') { if (a.channel !== 'L' && a.channel !== 'R') return false; const k = a.channel === 'L' ? 'showL' : 'showR'; ui[k] = flip(ui[k], a.shown); QA.graph.invalidate(); QA.render(); return true; }
    if (name === 'snap') { ui.snap = flip(ui.snap !== false, a.on); QA.render(); return true; }
    if (name === 'stimulus' || name === 'graph-view' || name === 'fitted') {    // a page drawn from its presentation: the graph's stimulus, view, fitted tones
      const pg = QA.page();
      if (!QA.present || !QA.present.of(pg)) return false;
      if (name === 'stimulus') { if (!QA.present.stimuli(pg).some((s) => s.id === a.stimulus)) return false; QA.present.pickStim(pg, a.stimulus); syncZoom(pg); }
      else if (name === 'graph-view') { const p = QA.present.of(pg); if (!(p.views || []).some((v) => v.id === a.view)) return false; QA.present.choose(pg, a.view); }
      else { (ui.presentFitted || (ui.presentFitted = {}))[pg] = flip(!!(ui.presentFitted || {})[pg], a.on); }
      QA.graph.invalidate(); QA.render(); return true;
    }
    if (name === 'plot-height') { const h = +a.px; if (!isFinite(h)) return false; ui.plotFill = false; ui.plotMine = true; ui.plotH = Math.max(200, Math.min(1600, Math.round(h))); QA.saveUi(); QA.graph.invalidate(); QA.render(); return true; }
    if (name === 'cursor' || name === 'cursor-clear' || name === 'pin' || name === 'pin-remove' || name === 'pins-clear' || name === 'marker' || name === 'marker-close') {
      const pg = QA.page(), M = QA.isMeas(pg) ? QA.graph.model() : null;        // the graph on show, in its own units
      if (!M) return false;
      if (name === 'marker-close') { if (!ui.mk) return false; ui.mk = null; QA.render(); return true; }
      if (name === 'marker') { if (!(M.markers || []).some((k) => k.id === a.id)) return false; ui.mk = a.id; QA.markerAt(pg); QA.render(); return true; }
      if (!M.cursor) return false;
      if (name === 'cursor-clear') { ui.cur = null; QA.render(); return true; }
      if (name === 'pins-clear') { const n = QA.pins.list(pg).length; for (let i = 0; i < n; i++) QA.pins.remove(pg, 0); QA.graph.invalidate(); QA.render(); return n > 0; }
      if (name === 'pin-remove') { const n = +a.n; if (!(n >= 0 && n < QA.pins.list(pg).length)) return false; QA.pins.remove(pg, n); QA.graph.invalidate(); QA.render(); return true; }
      const x = +a.x;
      if (!isFinite(x) || x < M.x.lo || x > M.x.hi) return false;
      if (name === 'cursor') { ui.cur = M.x.map(x); QA.render(); return true; }
      const c = M.cursor(M.x.map(x));                                          // pin: the reading there (a snapped peak's own x)
      if (!c) return false;
      QA.pins.toggle(pg, c.x, () => false);
      QA.graph.invalidate(); QA.render(); return true;
    }
    if (name === 'mono-toggle') { QA.S.ui.mono = !QA.S.ui.mono; QA.saveUi(); QA.graph.invalidate(); QA.render(); return true; }
    if (name === 'layout-next') { QA.arrange({ A: 'B', B: 'C', C: 'D', D: 'A' }[QA.S.ui.arr] || 'A'); return true; }
    if (/^layout-[ABCD]$/.test(name)) { QA.arrange(name.slice(-1)); return true; }
    if (name === 'theme-toggle' || name === 'theme-dark' || name === 'theme-light' || name === 'theme-auto') { QA.S.ui.theme = name === 'theme-toggle' ? (QA.theme() === 'dark' ? 'light' : 'dark') : name.slice(6); QA.saveUi(); QA.graph.invalidate(); QA.render(); return true; }
    if (/^page-/.test(name)) {
      const k = name.slice(5), place = QA.place();
      // the Projects page: with a project open it is closed, by the bar's own button (off while that would be refused)
      if (k === 'projects') return place === 'projects' ? false : press('.bar [data-act="project-close"]') || press('.bar .place [data-page="projects"]');
      if (place) return k === 'analyzer' && place === 'projects' ? press('.bar .place [data-page="analyzer"]') : false;
      const pg = /^[0-9]$/.test(k) ? (k === '0' ? 'session' : QA.MEAS[+k - 1]) : k;
      return pg ? press('[data-act="nav"][data-page="' + pg + '"]') : false;
    }
    if (name === 'run-older' || name === 'run-newer') {
      const to = runBeside(name === 'run-older' ? -1 : 1);
      if (!to) return false;
      call(() => QA.post('/api/v1/runs/' + to + '/open', { wait: false }));
      return true;
    }
    return false;
  };
  // The run of the page on show one older (-1) or newer (1) than the one on show, or null.
  const runBeside = (by) => {
    const st = QA.S.server, pg = QA.page();
    if (!st || !QA.isMeas(pg)) return null;
    const mine = QA.runs().filter((r) => r.meas === pg).map((r) => r.id), i = mine.indexOf(st.current[pg]);
    return i < 0 ? null : mine[i + by] || null;
  };
  // What the menu bar is told (app/menus.py asks a little over once a second): the commands that would do nothing just
  // now, to grey out, and those in force, to tick. The same tests QA.command makes.
  QA.usable = () => {
    const st = QA.S.server, off = [], on = [];
    if (!st) return { off, on };
    const can = (sel) => { const b = document.querySelector(sel); return !!(b && !b.disabled); };
    const need = (name, ok) => { if (!ok) off.push(name); };
    need('run', can('.bar [data-act="run"]'));
    need('once', can('.bar [data-act="run"]'));
    need('repeat', can('.bar [data-act="run"]') && QA.runWays(QA.page()) === 'repeat');
    need('stop', can('.bar [data-act="stop"]') || can('.bar [data-act="outputs-off"]'));
    ['check', 'guide', 'explain'].forEach((k) => need(k, can('.bar [data-act="' + k + '"]')));
    need('undo', can('.bar [data-act="settings-undo"]'));
    need('redo', can('.bar [data-act="settings-redo"]'));
    need('find', !!document.getElementById('navFind'));
    need('uninstall', !!(st.app || {}).installed && !QA.modalBox());
    // (with no project open: the one of its two places not on show; Projects closes the project open, where it may)
    need('page-projects', can('.bar [data-act="project-close"]') || QA.place() === 'analyzer');
    ['session', 'recipes', 'analyzer', 'signal'].concat(QA.MEAS).forEach((p) => need('page-' + p, st.project ? !!document.querySelector('[data-act="nav"][data-page="' + p + '"]') : p === 'analyzer' && QA.place() === 'projects'));
    need('run-older', !!runBeside(-1));
    need('run-newer', !!runBeside(1));
    on.push('layout-' + (QA.S.ui.arr || 'A'), 'theme-' + QA.theme());
    if (QA.S.ui.mono) on.push('mono-toggle');
    if (QA.S.ui.guide) on.push('guide');
    if (QA.S.ui.explain) on.push('explain');
    return { off, on };
  };
  QA.arrange = (v) => { if (['A', 'B', 'C', 'D'].indexOf(v) < 0 || v === QA.S.ui.arr) return; QA.S.ui.arr = v; QA.saveUi(); QA.graph.invalidate(); QA.render(); };
  QA.on('theme', (t) => { QA.S.ui.theme = t.dataset.v || { dark: 'light', light: 'auto', auto: 'dark' }[QA.S.ui.theme] || 'dark'; QA.saveUi(); QA.graph.invalidate(); QA.render(); });
  // Show descriptions: the explanations under the settings and the cards' sentences, on every page, kept with the window
  QA.on('descriptions', () => { QA.S.ui.why = !QA.showWhy(); QA.saveUi(); QA.render(); });
  QA.on('pop-more', () => QA.popMore(Date.now() - (QA.lastPointer || 0) > 800));
  QA.on('dates', (t) => { QA.S.ui.dates = t.dataset.v; QA.saveUi(); QA.render(); });
  // the count at the top of the settings column: each press brings the next changed row (or folded panel holding one)
  // into view in the column, and moves the keyboard there; nothing is unfolded
  let chgAt = 0;
  // (the keyboard to the row's Undo, else its fold's head: a folded panel's, or the line folding a page not read here)
  QA.on('chg-show', () => {
    const P = $('panels'), all = P ? Array.prototype.filter.call(P.querySelectorAll('.row.chg[data-chg], .panel.folded[data-chg-ids], details:not([open]) > summary'),
      (e) => e.getClientRects().length && (e.tagName !== 'SUMMARY' || e.querySelector('.fold-count'))) : [];
    if (!all.length) return;
    const el = all[chgAt++ % all.length], to = el.tagName === 'SUMMARY' ? el : el.querySelector('.was-undo') || el.querySelector('.panel-fold') || el.querySelector('[data-set]');
    el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (to) to.focus({ preventScroll: true });
  });
  // the one field an earlier version kept the DAC's filter, mode and firmware in (dac.shows): emptied by the person, as
  // any setting is changed (and undone)
  QA.on('dac-shows-clear', () => { QA.set('dac', 'shows', ''); });
  QA.on('panel-fold', (t) => { const k = t.dataset.key; if (QA.S.ui.folded[k]) delete QA.S.ui.folded[k]; else QA.S.ui.folded[k] = 1; QA.saveUi(); QA.render(); });
  // a topic closed: drawn without it, the keyboard back on the (i) that opened it
  // the one way a topic closes (its ✕, Escape, the menu, the interface): the keyboard goes back to what opened it
  QA.closeTopic = () => { if (!QA.S.ui.topic) return false; QA.S.ui.topic = null; QA.S.ui.topicIn = null; QA.topicClosed(); return true; };
  QA.topicClosed = () => {
    const from = QA.S.ui.topicFrom; QA.S.ui.topicFrom = null;
    QA.render(); QA.renderNow();
    if (!from) return;
    const same = Array.prototype.filter.call(document.querySelectorAll('[data-topic]'), (x) => x.dataset.topic === from.topic && !x.closest('.topic'));
    const el = same[from.i] || same[0]; if (el && el.focus) el.focus();
  };
  QA.on('topic-close', () => { QA.closeTopic(); });
  QA.on('dismiss', () => { QA.S.ui.dismissed = QA.S.server.error; QA.render(); });
  // -- projects
  // the form's step 2: Manual mode or a sequence; of a sequence, one of the list, or one to be made: its button then opens the
  // sequence editor (saved there, it is the one chosen here, creator.js). A step not reached takes no answer. Each answer
  // is taken as the radio button changes too (the arrow keys), so the page never shows one and keeps another; the wiring
  // answered for another kind of device goes with it (QA.newWiring).
  QA.on('new-how', (t) => { if (QA.newSteps().next < 2) return; QA.S.ui.wHow = t.dataset.v; QA.newWiring(); QA.render(); });
  QA.on('new-seq', (t) => {
    if (QA.newSteps().next < 2 || QA.S.ui.wHow !== 'sequence') return;
    QA.S.ui.wSeq = t.dataset.v; QA.newWiring();
    QA.render();
  });
  QA.on('new-seq-make', () => { if (QA.newSteps().next >= 2 && QA.S.ui.wHow === 'sequence' && QA.S.ui.wSeq === 'custom') return QA.creator.open({}); return null; });
  // its step 3, the wiring, an answer at a time (QA.newWiring says for which question); another way of wiring clears its ends
  QA.on('new-wiring', (t) => {
    if (QA.newSteps().next < 3) return;
    if (t.dataset.q !== QA.wiringMark()) { QA.render(); return; }   // (drawn for another question than the one asked now: no answer to it)
    const w = QA.newWiring(), k = t.dataset.key, v = t.dataset.v;
    QA.S.ui.wWired = k === 'mode' ? { dac: w.dac, mode: v, out: v === w.mode ? w.out : '', in: v === w.mode ? w.in : '' }
      : { dac: w.dac, mode: 'Mixed', out: k === 'out' ? v : w.out, in: k === 'in' ? v : w.in };
    QA.render();
  });
  let making = false;                                               // one press, one project: another while it is made does nothing
  QA.on('project-new', async () => {
    if (making || QA.newSteps().next !== 4) return;                 // (however it was pressed: no project with a step unanswered)
    const w = QA.newWiring(), name = String(QA.S.ui.wName).trim(), body = { name, path: w.path, shown: QA.newShown() };
    const rcp = QA.newSequence(), kind = rcp ? rcp.id : '', dut = rcp && rcp.session ? rcp.session.dut : '';
    // (shown, what was asked: refused if that sequence is for another kind of device by now, and the wiring is then asked again)
    if (kind) body.fields = dut ? { kind, dut } : { kind };
    making = true;
    let r = null;
    try { r = await QA.post('/api/v1/projects', body); } catch (e) {
      if (e && e.code === 'sequence_changed') { QA.S.ui.wWired = null; QA.toast(e.message, 15000); } else QA.fail(e);
    } finally { making = false; }
    if (r) {
      Object.assign(QA.S.ui, { wName: '', wHow: '', wSeq: '', wKind: '', wWired: null });
      if (kind) {                                                   // its recipe, opened and marked: the next thing to do
        QA.S.ui.recipeFocus = kind;
        QA.toast('Created ' + r.project.name + '. The sequence “' + rcp.name + '” is marked below' + (dut === 'device' ? '. Enter the device and its load on the Project page before you run it.' : '.'), 9000);
        setView({ page: 'recipes' });
      } else QA.toast('Created ' + r.project.name + '.');
    }
  });
  QA.on('project-open', async (t) => { const r = await call(() => QA.post('/api/v1/projects/open', { path: t.dataset.path })); if (r) QA.toast('Opened ' + r.project.name + '.'); });
  QA.on('project-browse', async (t) => {
    const key = t.dataset.key;
    const d = await call(() => QA.post('/api/v1/dialog', { start: QA.S.ui[key] || QA.S.server.app.dataDir }));
    if (d && d.path) { QA.S.ui[key] = d.path; QA.render(); }
  });
  // The window of every project the app knows (pages.js projectsSheet): open one, delete some, import one from elsewhere
  const projectsAt = () => QA.S.ui.projects;
  const projectsBusy = async (fn) => {                              // one thing at a time: its controls wait, a second press does nothing
    const x = projectsAt();
    if (!x || x.busy) return null;
    x.busy = true; QA.render();
    try { return await call(fn); } finally { x.busy = false; QA.render(); }
  };
  QA.on('projects-browse', async () => { QA.S.ui.projects = { pick: {}, arm: null }; QA.render(); await fetchProjects(); });
  QA.on('projects-cancel', () => { QA.S.ui.projects = null; QA.render(); });
  QA.on('projects-pick', (t) => {
    const x = projectsAt(), p = QA.projectsKnown().find((y) => y.path === t.dataset.path);
    if (!x || x.busy || !p) return;
    if (QA.projectsTicked().indexOf(p) >= 0) delete x.pick[p.path]; else x.pick[p.path] = p.who || true;
    x.arm = null; x.failed = null; x.lost = null;
    QA.render();
  });
  QA.on('projects-open', async () => {
    const ticked = QA.projectsTicked();
    if (ticked.length !== 1) return;
    const r = await projectsBusy(() => QA.post('/api/v1/projects/open', { path: ticked[0].path }));
    if (r) { QA.S.ui.projects = null; QA.toast('Opened ' + r.project.name + '.'); }
  });
  QA.on('projects-delete', async () => {
    const x = projectsAt(), ticked = QA.projectsTicked();
    if (!x || x.busy || !ticked.length) return;
    x.failed = null; x.lost = null;
    const lost = ticked.filter((p) => !p.who);                      // (nothing says which project it is: it may be another by the second click)
    if (lost.length) { x.lost = lost.map((p) => p.name); x.arm = null; QA.render(); return; }
    if (!x.arm) {
      // (these projects and no others, by their identities: whatever changes until the second click ends the question)
      const arm = x.arm = { at: Date.now(), list: ticked.map((p) => ({ path: p.path, confirm: p.name, who: p.who || null })) };
      QA.render();
      setTimeout(() => { if (x.arm === arm) { x.arm = null; QA.render(); } }, 6000);
      return;
    }
    if (Date.now() - x.arm.at < 400) return;                        // (the second click of a double click confirms nothing)
    const list = x.arm.list;
    x.arm = null;
    const r = await projectsBusy(() => QA.del('/api/v1/projects', { projects: list }));
    if (r) x.failed = r.failed;                                     // (named in the window, which then stays)
    await fetchProjects();
    if (!r) return;
    if (!r.failed.length && projectsAt() === x) QA.S.ui.projects = null;
    const n = r.deleted.length;
    if (n) QA.toast('Moved ' + (n === 1 ? list.find((p) => p.path === r.deleted[0]).confirm : n + ' projects') + ' to the Trash.');
    QA.render();
  });
  QA.on('projects-import', async () => {
    const d = await projectsBusy(() => QA.post('/api/v1/dialog', { kind: 'project', start: QA.S.server.app.dataDir }));
    if (!d || !d.path) return;
    // (a folder is opened where it is, whatever its name; a .zip is unpacked into the projects folder and opened)
    const zip = !d.folder;
    const r = await projectsBusy(() => (zip ? QA.post('/api/v1/projects/import', { path: d.path }) : QA.post('/api/v1/projects/open', { path: d.path })));
    if (r) { QA.S.ui.projects = null; QA.toast((zip ? 'Imported and opened ' : 'Opened ') + r.project.name + '.'); }
  });
  QA.on('project-saveas', async () => {
    const st = QA.S.server, ui = QA.S.ui;
    const name = (ui.sName !== undefined ? ui.sName : st.project.name + ' copy').trim();
    const body = { name, includeRuns: ui.sRuns !== false };
    if (ui.sFolder) body.folder = ui.sFolder;
    const r = await call(() => QA.post('/api/v1/project/save-as', body));
    if (r) { ui.sName = undefined; QA.toast('Now in the copy: ' + r.project.name + '.'); }
  });
  QA.on('project-close', async () => {
    // (this project and no other: another window may open one while this waits, and the program then closes nothing)
    const p = (QA.S.server.project || {}).path;
    if (!(await changesMade('POST /api/v1/project/close'))) return;     // (a setting still being saved: saved in its project)
    await call(() => QA.post('/api/v1/project/close', p ? { project: p } : {}));
  });
  // the load a recipe's step left connected named as the one a rating in watts is into (the rating was into none)
  QA.on('rated-into', async () => { const s = QA.settings().session; await call(() => QA.api('PATCH', '/api/v1/settings', { session: { load: s.load } })); });
  QA.on('project-delete', async () => {
    const p = QA.S.server.project;
    if (!p) return;
    if (QA.S.ui.delArm !== p.path) {
      QA.S.ui.delArm = p.path;
      QA.render();
      setTimeout(() => { if (QA.S.ui.delArm === p.path) { QA.S.ui.delArm = null; QA.render(); } }, 6000);
      return;
    }
    QA.S.ui.delArm = null;
    const r = await call(() => QA.del('/api/v1/project', { confirm: p.name }));
    if (r) QA.toast('Moved ' + p.name + ' to the Trash.');
  });
  QA.on('pref-open-last', async (t) => { await call(() => QA.patch('/api/v1/prefs', { openLastAtStart: t.dataset.v === 'true' })); fetchProjects(); });
  QA.on('pref-release', (t) => call(() => QA.patch('/api/v1/prefs', { checkForRelease: t.dataset.v === 'true' })));
  QA.on('release-close', () => { QA.S.ui.releaseClosed = ((QA.S.server || {}).newRelease || {}).version; QA.render(); });
  // Uninstall Timbrescope, from the installed app's menu: what goes and what stays is asked of the app as the dialog opens, and
  // again when it refuses (something started meanwhile)
  const uninstallAsk = async () => { const info = await call(() => QA.get('/api/v1/uninstall')); if (info) { QA.S.ui.uninstall = { info }; QA.render(); } };
  QA.on('uninstall-open', () => { QA.S.ui.uninstallKeep = false; return uninstallAsk(); });
  QA.on('uninstall-cancel', () => { if (QA.S.ui.uninstall && QA.S.ui.uninstall.busy) return; QA.S.ui.uninstall = null; QA.render(); });
  QA.on('uninstall-go', async () => {
    const u = QA.S.ui.uninstall;
    if (!u || u.busy || u.info.refused) return;
    u.busy = true; QA.render();
    if (!(await call(() => QA.post('/api/v1/uninstall', { confirm: 'Timbrescope', keepSettings: !!QA.S.ui.uninstallKeep })))) await uninstallAsk();
  });
  QA.on('pref-follow', (t) => call(() => QA.patch('/api/v1/prefs', { followRuns: t.dataset.v === 'true' })));
  QA.on('limit-handle', () => {});
  QA.on('curve-handle', () => {});
  QA.openTopic = (k) => { QA.S.ui.topic = k; QA.render(); const g = $('guide'); if (g) g.scrollTop = 0; };

  // -- events ------------------------------------------------------------------------------------------------------------------
  // a fold opened or closed (QA.fold): kept, so the next draw leaves it as it is
  document.addEventListener('toggle', (e) => {
    const d = e.target;
    // a menu near its column's left edge opens to the right, so its items never run past the box that holds it
    if (d && d.classList && d.classList.contains('menu') && d.open) {
      const sm = d.querySelector('summary'), items = d.querySelector('.menu-items'), box = d.closest('main') || document.body;
      if (sm && items) d.classList.toggle('open-right', sm.getBoundingClientRect().right - box.getBoundingClientRect().left < items.offsetWidth + 8);
    }
    if (!d || !d.dataset || d.dataset.fold === undefined) return;
    QA.S.ui.opened = QA.S.ui.opened || {};
    if (d.open) QA.S.ui.opened[d.dataset.fold] = true; else delete QA.S.ui.opened[d.dataset.fold];
  }, true);
  // (when a pointer last pressed: a click with none just before it came from the keyboard or a screen reader)
  ['pointerdown', 'mousedown', 'pointerup', 'mouseup'].forEach((ev) => document.addEventListener(ev, () => { QA.lastPointer = Date.now(); }, true));
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-act], [data-topic], button[data-set], .cr-f button[role="radio"]');
    if (!t || t.disabled) return;
    if (t.dataset.act) {
      const fn = QA.actions[t.dataset.act];
      if (fn) { Promise.resolve().then(() => fn(t, e)).catch((err) => QA.fail(err)); }
      return;
    }
    if (t.dataset.topic && t.classList.contains('info') && !t.closest('.hookup-dialog')) { QA.pressInfo(t, Date.now() - (QA.lastPointer || 0) > 800); return; }      // (no pointer just before: the keyboard, or a screen reader)
    if (t.dataset.topic) {
      // (where it was pressed: in a dialog, its words open in that dialog; else in the Guide)
      QA.S.ui.topicIn = t.closest('#creator') ? 'creator' : t.closest('#sheet') ? 'sheet' : t.closest('.topic') ? QA.S.ui.topicIn : null;
      // the (i) that opened the topic, found again when the topic is closed: the keyboard goes back to it
      if (!t.closest('.topic')) { const same = Array.prototype.filter.call(document.querySelectorAll('[data-topic]'), (x) => x.dataset.topic === t.dataset.topic && !x.closest('.topic')); QA.S.ui.topicFrom = { topic: t.dataset.topic, i: same.indexOf(t) }; }
      QA.openTopic(t.dataset.topics ? QA.topicHere(t.dataset.topics.split(' ')) : t.dataset.topic);
      // (pressed from the keyboard, or by a screen reader: no pointer pressed or let go just before; its words read next, the
      // keyboard on them; Escape or its cross takes it back to the (i))
      if (Date.now() - (QA.lastPointer || 0) > 800 && !t.closest('.topic')) { QA.renderNow(); const box = document.getElementById('topicBox'); if (box) box.focus({ preventScroll: true }); }
      return;
    }
    pressChoice(t);
  });
  // A press of one of a choice's segmented buttons (panels.js QA.choice). The choice made already does nothing, as choosing a
  // pulldown's own entry again does: nothing is sent, the sequence's draft is as it was. What is made already is never told
  // from what is drawn:
  // - on a page, it is the value last asked for while its write is on its way (QA.valueNow), so that pressing the one still
  //   drawn as chosen takes the change back; with none on its way, the value stored, unless it stands there with a refusal;
  // - in the sequence editor, a setting's value is made only where the step itself states it: one that it only shows, the
  //   project's or the app's default, is written. A field of the draft's own is drawn at once, so what is drawn is what it holds
  const pressChoice = (t) => {
    if (t.dataset.v === undefined) return;
    const seg = t.closest('.segs[data-form]'), v = t.dataset.v, step = t.closest('[data-creator-step]');
    if (QA.S.ui.creator && (step || t.closest('.cr-f'))) {
      if (seg && !seg.dataset.refused && (step && t.dataset.set ? QA.creator.states(+step.dataset.creatorStep, t.dataset.set, v) : t.getAttribute('aria-checked') === 'true')) return;
      if (creatorWrite(t, v)) QA.renderNow();
      return;
    }
    if (seg && seg.dataset.ck && madeAlready(seg.dataset.ck, v, t.dataset.patch !== undefined)) return;
    if (t.dataset.patch !== undefined) QA.writeChoice(JSON.parse(t.dataset.patch));      // (one choice that writes more than one setting: all at once, or none)
    else if (t.dataset.set) { const [g, k] = t.dataset.set.split('.'); QA.writeChoice({ [g]: { [k]: v } }, g, k, v); }
  };
  const madeAlready = (ck, v, more) => {
    if (QA.moving) return false;                              // (an Undo or Defaults on its way: what it leaves is not known)
    const two = more && ck === 'dac.source', now = two ? QA.sweepSourceNow(QA.valueNow('dac', 'source'), QA.valueNow('tvf', 'source')) : QA.valueNow(...ck.split('.'));
    const of = two ? ['dac.source', 'tvf.source'] : [ck];
    return String(now) === v && (of.some((gk) => QA.S.asked[gk]) || !of.some((gk) => QA.S.ui.fieldErr[gk]));
  };
  // Every choice is written this way, whichever form it has, segmented buttons or a pulldown (fix 2, item 3): each is its
  // setting's latest edit, so an earlier write's late answer, a refusal among them, never decides over it
  QA.writeChoice = (patch, g, k, v) => {
    Object.keys(patch).forEach((x) => Object.keys(patch[x]).forEach((y) => QA.bumpRev(x + '.' + y)));
    return QA.setMany(patch, g, k, v);
  };
  document.addEventListener('input', (e) => {             // fields that belong to the window, not to the settings
    const t = e.target;
    if (t.dataset && t.dataset.ui) { QA.S.ui[t.dataset.ui] = t.value; QA.render(); }
    // a note being typed: kept as it grows, so a redraw of the film strip (a run arriving, a job ending) doesn't lose it
    if (t.id === 'noteInput' && QA.S.ui.noteEdit) QA.S.ui.noteEdit.text = t.value;
    if (t.id === 'nameInput' && QA.S.ui.noteEdit) QA.S.ui.noteEdit.name = t.value;
    if (t.id === 'jobAnswer') {                                     // what is being typed for a recipe's step: kept across redraws
      if (t.dataset.key === QA.S.ui.jobAnswerKey) QA.S.ui.jobAnswer = t.value;      // for the prompt it was typed for only
      // the field is left alone while it is typed into, so its Continue follows it here: greyed until something is typed
      const b = document.querySelector('.banner.wait [data-act="job-continue"][data-needs]');
      if (b) { b.disabled = !t.value.trim(); b.title = b.disabled ? 'Type ' + (t.getAttribute('aria-label') || 'the answer') + ' first' : ''; }
    }
    // the creator's words, as they are typed: its name (Save follows it), about, needs, a step's name, what it asks and notes down
    if (t.dataset && t.dataset.live !== undefined && QA.S.ui.creator) {
      if (t.dataset.creator) QA.creator.field(t.dataset.creator, t.value, t);
      else if (t.dataset.cs) QA.creator.stepField(+t.dataset.i, t.dataset.cs, t.value);
    }
    if (t.dataset && t.dataset.recipeLevelOwn !== undefined) recipeLevel(t, { own: t.value });     // a level of one's own, as it is typed
    if (t.dataset && t.dataset.recipeEvery !== undefined) { recipeEvery(t.dataset.recipeEvery, t.checked ? t.dataset.level : ''); return; }
  });
  // A level chosen on a recipe's card: shown at once, and kept in the project (PUT /recipes/{id}/levels), so the card
  // shows it again when the project is opened again; a value of one's own once the typing stops (250 ms), and only once
  // it is a number. What the card shows until the project has it is the window's own (QA.S.ui.recipeLevel).
  const keepT = {};
  const recipeLevel = (t, v) => {
    const id = t.dataset.recipeLevel, n = t.dataset.level, L = QA.S.ui.recipeLevel || (QA.S.ui.recipeLevel = {});
    (L[id] = L[id] || {})[n] = v;
    QA.render();
    clearTimeout(keepT[id]);
    keepT[id] = setTimeout(() => {
      const r = QA.recipeOf(id), all = r ? QA.levelRun(r) : null;
      if (!all || !QA.S.server || !QA.S.server.project) return;
      const keep = {};
      Object.keys(all).forEach((k) => { if (all[k] !== r.levels[k].default) keep[k] = all[k]; });
      QA.put('/api/v1/recipes/' + id + '/levels', { levels: keep }).catch(() => null);      // a level it can't take: the card says why
    }, v !== null && typeof v === 'object' ? 250 : 0);
  };
  // The card's tick, Run at all 3 levels in “<Label>”: shown at once, and kept in the project for the recipe (PUT
  // /recipes/{id}/levels with every), so unticking it lasts, in this project, until it is ticked again
  const recipeEvery = (id, v) => {
    (QA.S.ui.recipeEvery = QA.S.ui.recipeEvery || {})[id] = v;
    QA.render();
    if (!QA.S.server || !QA.S.server.project) return;
    const r = QA.recipeOf(id), all = r ? QA.levelRun(r) : null, keep = {}, body = { every: v || false };
    if (all) { Object.keys(all).forEach((k) => { if (all[k] !== r.levels[k].default) keep[k] = all[k]; }); body.levels = keep; }
    QA.put('/api/v1/recipes/' + id + '/levels', body).catch(() => null);      // the window's own until the project has it
  };
  QA.tickEvery = recipeEvery;
  // What the card was showing of its own is dropped once the project keeps the same (the window then follows the
  // project, whoever changes it next), and all of it when another project opens.
  const levelsKept = (st, switched) => {
    const E = QA.S.ui.recipeEvery;
    if (E && switched) QA.S.ui.recipeEvery = {};
    else if (E) {
      Object.keys(E).forEach((id) => {
        const r = (st.recipes || []).find((x) => x.id === id), k = r ? QA.keptEvery(r) : undefined;
        if (!r || (k !== undefined ? k : r.every || '') === (E[id] || '')) delete E[id];
      });
    }
    const L = QA.S.ui.recipeLevel;
    if (!L) return;
    if (switched) { QA.S.ui.recipeLevel = {}; return; }
    Object.keys(L).forEach((id) => {
      const r = (st.recipes || []).find((x) => x.id === id), mine = L[id];
      Object.keys(mine).forEach((n) => {
        const v = mine[n], lv = r && r.levels && r.levels[n];
        if (!lv) { delete mine[n]; return; }
        const k = QA.keptPick(r, n), have = k !== undefined ? k : lv.default;
        const same = v !== null && typeof v === 'object' ? have !== null && typeof have === 'object' && String(v.own).trim() === have.own : v === have;
        if (same) delete mine[n];
      });
      if (!Object.keys(mine).length) delete L[id];
    });
  };
  // A field's project: the one open when the person began to type in it (QA.S.server.project.path), its change dropped
  // if another is open by then (the change handler); a select's list known open (pressed, or a key that opens it) until
  // it is chosen from or left
  document.addEventListener('input', (e) => {
    const t = e.target;
    if (t && t.dataset && (t.dataset.set || t.dataset.rule || t.dataset.part) && /^(INPUT|TEXTAREA)$/.test(t.tagName) && QA.S.server && QA.S.server.project && t._qaProject === undefined) t._qaProject = QA.S.server.project.path;
  }, true);
  document.addEventListener('mousedown', (e) => { if (e.button === 0 && e.target && e.target.tagName === 'SELECT') QA.S.selectOpen = e.target; }, true);
  document.addEventListener('keydown', (e) => { const t = e.target; if (t && t.tagName === 'SELECT') { if ([' ', 'Enter', 'ArrowDown', 'ArrowUp'].indexOf(e.key) >= 0 && !(e.key === 'Enter' && QA.S.selectOpen === t)) QA.S.selectOpen = t; else if ((e.key === 'Escape' || e.key === 'Tab') && QA.S.selectOpen) { QA.S.selectOpen = null; QA.render(); } } }, true);
  // (a region is not drawn under an open list: it is as the list shuts, whichever way it does)
  ['change', 'focusout'].forEach((ev) => document.addEventListener(ev, (e) => { if (QA.S.selectOpen && e.target === QA.S.selectOpen) { QA.S.selectOpen = null; QA.render(); } }, true));
  // A window select's list opened (pressed, or a key that opens it): only then are the other windows' costs asked
  // (panels.js QA.winSelectOpened); while it sits shut the app works out none but the chosen one's [design F4/F5 2]
  document.addEventListener('mousedown', (e) => { if (e.button === 0 && e.target && e.target.tagName === 'SELECT') QA.winSelectOpened(e.target); });
  document.addEventListener('keydown', (e) => { if (e.target && e.target.tagName === 'SELECT' && [' ', 'Enter', 'ArrowDown', 'ArrowUp'].indexOf(e.key) >= 0) QA.winSelectOpened(e.target); });
  // (true where the control is one of the sequence editor's; a press of one of its segmented buttons writes the same)
  function creatorWrite(t, value) {
    const cs = t.closest && t.closest('[data-creator-step]');
    if (cs && t.dataset.set) { const [g, k] = t.dataset.set.split('.'); QA.creator.write(+cs.dataset.creatorStep, g, k, value, t); } else if (t.dataset.cs) QA.creator.stepField(+t.dataset.i, t.dataset.cs, value);
    else if (t.dataset.creator) QA.creator.field(t.dataset.creator, value, t);
    else if (t.dataset.cl) QA.creator.levelField(t.dataset.l, t.dataset.cl, value);
    else if (t.dataset.cc) QA.creator.choiceField(t.dataset.l, t.dataset.j, t.dataset.cc, value);
    else return false;
    return true;
  }
  QA.onFieldChange = (e) => {
    const t = e.target;
    // (an entry chosen in a pulldown that stood open while its choices changed: one that is no longer offered is never sent)
    if (t.tagName === 'SELECT' && t.dataset && t.dataset.ck && !QA.stillOffered(t)) {
      const o = t.options && t.options[t.selectedIndex];
      QA.toast((t.getAttribute('aria-label') || 'This setting') + ': “' + String((o || {}).textContent || t.value).trim() + '” is no longer available. The setting was not changed.', 7000);
      QA.forget(QA.regionId(t));
      QA.render();
      return;
    }
    // (an edit begun in a project no longer open, a script having opened another meanwhile: dropped, never sent to this
    // one; its stamp gone either way, sent or dropped)
    if (t._qaProject !== undefined) {
      const was = t._qaProject;
      t._qaProject = undefined;
      if (QA.S.server && QA.S.server.project && was !== QA.S.server.project.path) {
        const gk = t.dataset && t.dataset.set ? t.dataset.set.split('.') : null, sch = gk && QA.S.schema && QA.S.schema.groups[gk[0]] && QA.S.schema.groups[gk[0]][gk[1]];
        QA.toast((sch && sch.label ? sch.label + ': ' : '') + 'another project is open now. Not changed.', 6000);
        return;
      }
    }
    if (t.id === 'layoutPick') { QA.arrange(t.value); return; }
    if (t.dataset && t.dataset.recipeLevel !== undefined) {
      if (t.dataset.recipeLevelOwn !== undefined) recipeLevel(t, { own: t.value });
      else { const was = ((QA.S.ui.recipeLevel || {})[t.dataset.recipeLevel] || {})[t.dataset.level]; recipeLevel(t, t.value === '*own' ? { own: was && typeof was === 'object' ? was.own : '' } : t.value); }
      return;
    }
    // the recipe creator: a setting of the open step (its panels), a field of a step, of the recipe, of a level or a choice
    if (QA.S.ui.creator && t.dataset) {
      if (creatorWrite(t, t.type === 'checkbox' ? t.checked : t.value)) return;
    }
    if (t.dataset && t.dataset.part) {                                // one of the bench's parts chosen: its values go onto the page
      const p = ((QA.S.server.parts || {})[t.dataset.part] || [])[+t.value];
      if (!p || t.value === '') return;
      call(() => QA.api('PATCH', '/api/v1/settings', t.dataset.part === 'loads' ? { session: { load: p.ohms, loadWatts: p.watts } } : { path: { extL: p.db, extR: p.db, extMaxV: p.maxV } }));
      return;
    }
    if (t.dataset && t.dataset.curve && QA.S.ui.curveEdit) {          // a field of the limit curve being made by hand
      const ed = QA.S.ui.curveEdit, k = t.dataset.curve;
      if (k === 'name') ed.name = t.value;
      else if (k === 'tol') ed.tol = t.value;
      else if (ed.points[+t.dataset.i]) { const v = +k === 0 ? QA.parseTyped(t.value, 'Hz') : QA.num(t.value); ed.points[+t.dataset.i][+k] = t.value.trim() === '' ? null : isFinite(v) ? v : t.value; }
      QA.graph.invalidate(); QA.render();
      return;
    }
    if (t.dataset && t.dataset.rule) {                                // a field of a limit on a reading
      const f = t.dataset.rule, row = rowOf(t);
      if (!row) return;
      let set;
      if (f === 'reading') {
        // a row chosen by its place: its name, and the rows it sits under or which of a repeated name it is
        // (the place the chosen option carries, as drawn: never looked up in rows that came later)
        const opt = t.options && t.selectedIndex >= 0 ? t.options[t.selectedIndex] : null;
        let p = null;
        if (opt && opt.dataset && opt.dataset.place) { try { p = JSON.parse(opt.dataset.place); } catch (e) { p = null; } } else if (!opt) {
          const pg = QA.page(), rd = QA.S.readings[pg] || {};
          p = t.value === '' ? null : (rd.places || [])[+t.value] || null;
        }
        if (!p) return;
        set = (r) => { r.reading = p.reading; delete r.under; delete r.nth; if (p.under) r.under = p.under; if (p.nth !== undefined) r.nth = p.nth; return r; };
      } else if (f === 'channel') { const v = t.value; set = (r) => { r.channel = v; return r; }; } else {
        const v = t.value.trim() === '' ? (f === 'margin' ? 0 : null) : QA.num(t.value);
        if (v !== null && !isFinite(v)) { QA.toast('“' + t.value + '” isn’t a number.'); putList(null, { f, i: t.dataset.i }); return; }
        set = (r) => { r[f] = v; return r; };
      }
      editRow(row, set, { f, i: t.dataset.i });
      return;
    }
    if (t.dataset && t.dataset.uiCheck) { QA.S.ui[t.dataset.uiCheck] = t.checked; QA.render(); return; }
    if (t.dataset && t.dataset.rsChoice && QA.S.ui.report) { QA.S.ui.report[t.dataset.rsChoice] = t.value; QA.render(); return; }      // (the report's runs, a pulldown from five choices)
    if (t.dataset && t.dataset.rsTitle && QA.S.ui.report) { QA.S.ui.report.title = t.value; return; }
    if (t.dataset && t.dataset.uiSelect) { QA.S.ui[t.dataset.uiSelect] = t.value; if (t.id === 'wKind') QA.newWiring(); QA.render(); return; }
    if (!t.dataset || !t.dataset.set) return;
    if (QA.S.ui.dropCond && t.closest && t.closest('#sheet .conds')) return;       // (Cancel or Escape: the edit dropped)
    // (held while the mouse is down on Cancel, a moment at most: see mouseup)
    if (QA.S.ui.cancelHeld && Date.now() - QA.S.ui.cancelHeld < 2000 && t.closest && t.closest('#sheet .conds')) { QA.S.ui.heldEdit = t; return; }
    const [g, k] = t.dataset.set.split('.');
    // (fix 2, item 3) each edit of a field is its latest: an earlier write's answer never decides over it
    QA.bumpRev(g + '.' + k);
    const inSheet = !!(t.closest && t.closest('#sheet .conds') && QA.S.ui.sheet);
    if (inSheet && QA.S.ui.sheet.committing && document.activeElement === t) return;    // (no input while Confirm waits)
    if (inSheet) QA.S.ui.sheet.edited = Object.assign({}, QA.S.ui.sheet.edited, { [g + '.' + k]: true });
    // a level typed against the generator reference goes to the settings in dBV
    // a field with a unit takes what one would write: 1k, 100 mV, 0 dBu (against the generator reference only a plain number)
    let typed = t.value;
    // a field of the person's that 0 stands empty for (QA.ZERO_EMPTY): an empty box is "not entered", sent as 0
    if (QA.ZERO_EMPTY && QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 && String(t.value).trim() === '') {
      delete QA.S.ui.tempSaid;
      QA.set(g, k, 0);
      return;
    }
    // (a 0 typed where 0 is already stored changes nothing the window draws: drawn again, the box shows "not entered",
    // never the typed 0; fix 2, item 4)
    if (QA.ZERO_EMPTY && QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 && !t.dataset.fahrenheit && QA.num(t.value) === 0) { QA.forget('sheet'); QA.forget('panels'); }
    // the room temperature typed in °F (the owner, 17 December 2026): read strictly in °F as typed, its limits said in
    // °F, then turned into °C to a tenth and saved as °C; a refusal keeps the person's own text in °F; 32 °F (0 °C) is
    // refused, 0 standing for not entered. After an entry the box is °C again, with one line saying what was done
    if (t.dataset.fahrenheit) {
      const raw = String(t.value).trim(), f = QA.parseTyped(raw, '°F');
      const no = (why) => { QA.S.ui.fieldErr[g + '.' + k] = { text: why, typed: raw, unit: 'F' }; QA.render(); };
      if (!isFinite(f)) { no('“' + raw + '” isn’t a temperature in °F (a number, as 72 or 72.5). Not changed.'); return; }
      const c = Math.round((f - 32) * 5 / 9 * 10) / 10;
      if (f < 32 || f > 140) { no('Between 32 and 140 °F (0 to 60 °C). Not changed.'); return; }
      if (c === 0) { no('32 °F is 0 °C, which stands for not entered here: enter the room’s temperature. Not changed.'); return; }
      // (fix 2, item 5) the person's text and °F stay until the app has taken the write; refused by the app, its reason
      // is shown beside their own text, in °F
      delete QA.S.ui.fieldErr[g + '.' + k];
      const rev = QA.revOf(g + '.' + k);
      QA.S.ui.tempPending = { raw, rev };
      QA.set(g, k, c).then((r) => {
        if (QA.revOf(g + '.' + k) !== rev) return;              // (a newer edit decides)
        delete QA.S.ui.tempPending;
        if (r) { QA.S.ui.tempUnit = 'C'; QA.S.ui.tempSaid = QA.sig(f) + ' °F entered: ' + c.toFixed(1) + ' °C'; QA.S.ui.tempSaidC = c; }
        else if (QA.S.ui.fieldErr[g + '.' + k]) Object.assign(QA.S.ui.fieldErr[g + '.' + k], { typed: raw, unit: 'F' });
        QA.render();
      });
      return;
    }
    if (t.dataset.set === 'dac.temperatureC') delete QA.S.ui.tempSaid;
    // (a text setting with a unit beside it, a list of frequencies or levels: sent as typed, the app reads the list;
    // fix 2, item 12)
    const textField = ((((QA.S.schema || {}).groups || {})[g] || {})[k] || {}).type === 'text';
    if (t.tagName === 'INPUT' && t.type !== 'checkbox' && t.dataset.unit && !textField) {
      const v = t.dataset.add !== undefined ? QA.num(t.value) : QA.parseTyped(t.value, t.dataset.unit);
      if (isFinite(v)) typed = t.dataset.add !== undefined ? v + parseFloat(t.dataset.add) : v;
      else if (String(t.value).trim() !== '') {
        const sch = QA.S.schema && QA.S.schema.groups[g] && QA.S.schema.groups[g][k];
        QA.S.ui.fieldErr[g + '.' + k] = { text: '“' + t.value + '” isn’t a value in ' + t.dataset.unit + ' (a number, or the way it is written: 1k, 100 mV). Not changed.', typed: t.value };
        QA.toast((sch && sch.label ? sch.label + ': ' : '') + '“' + t.value + '” isn’t a value in ' + t.dataset.unit + '.', 6000);
        QA.render();
        return;
      }
    }
    if (t.tagName === 'SELECT') { QA.writeChoice({ [g]: { [k]: typed } }, g, k, typed); return; }
    QA.set(g, k, t.type === 'checkbox' ? t.checked : typed);
  };
  document.addEventListener('change', QA.onFieldChange);
  // A group of choices, a row of views (tabs) or a menu's items: the arrows move the keyboard among its buttons (Home
  // and End to its ends), Enter and Space press the one it is on, as the pointer would; Tab leaves the group
  QA.groupKey = (e) => {
    const k = e.key, t = e.target;
    if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].indexOf(k) < 0 || e.metaKey || e.altKey || e.ctrlKey || !t || !t.closest) return false;
    const g = t.closest(QA.ROVE);
    if (!g || t.tagName !== 'BUTTON') return false;
    const all = Array.prototype.filter.call(g.querySelectorAll('button'), (b) => !b.disabled && b.closest(QA.ROVE) === g);
    const i = all.indexOf(t);
    if (i < 0 || all.length < 2) return false;
    const to = k === 'Home' ? 0 : k === 'End' ? all.length - 1 : (i + (k === 'ArrowRight' || k === 'ArrowDown' ? 1 : -1) + all.length) % all.length;
    all[to].focus();
    QA.rove(g.parentNode);                                  // (the group's one stop follows the keyboard)
    return true;
  };
  // (a field left without a change, typed in and put back to its value: its project's stamp goes with the focus, so
  // a later edit there, after another project is opened, is never refused for the project it was begun in: 0.31.0)
  document.addEventListener('focusout', (e) => { if (e.target && e.target._qaProject !== undefined) e.target._qaProject = undefined; });
  // (the sequence editor: the field that Other value opened, left empty: its pulldown says Project again)
  document.addEventListener('focusout', (e) => {
    const t = e.target, step = QA.S.ui.creator && t && t.tagName === 'INPUT' && t.dataset && t.dataset.set && t.closest ? t.closest('[data-creator-step]') : null;
    if (!step) return;
    // (once it is known where the keyboard went: a redraw takes it away and puts it back)
    const [g, k] = t.dataset.set.split('.'), i = +step.dataset.creatorStep;
    setTimeout(() => { const at = document.activeElement; if (!(at && at.tagName === 'INPUT' && at.dataset && at.dataset.set === t.dataset.set)) QA.creator.leave(i, g, k, t.value); }, 0);
  });
  // (the keyboard leaving a group: its one stop back on the choice made, where Tab comes back to it)
  document.addEventListener('focusout', (e) => {
    const g = e.target && e.target.closest && e.target.closest(QA.ROVE);
    if (g && !(e.relatedTarget && g.contains(e.relatedTarget))) QA.rove(g.parentNode, true);
  });
  document.addEventListener('keydown', (e) => {
    if (QA.popKey(e) || QA.groupKey(e) || QA.trapKey(e) || QA.menuKey(e)) { e.preventDefault(); return; }
    if (QA.notesKey && QA.notesKey(e)) { e.preventDefault(); return; }
    if (e.key === 'Enter' && e.target.tagName === 'INPUT' && e.target.type !== 'checkbox' && e.target.type !== 'radio') { e.target.blur(); return; }
    if (e.key === 'Enter' && !e.metaKey && e.target.tagName !== 'TEXTAREA' && e.target.tagName !== 'BUTTON' && e.target.tagName !== 'SELECT') {
      const ask = document.querySelector('#creator:not(.hidden) .cr-ask button');          // the creator's question: Return is its first button
      if (ask) { e.preventDefault(); ask.click(); return; }
      const main = document.querySelector('#sheet:not(.hidden) .dialog-buttons .primary');           // a sheet: Return is its main button
      if (main) { e.preventDefault(); if (!main.disabled) main.click(); return; }
    }
    if (e.metaKey && !e.ctrlKey && QA.command && QA.command(QA.keyCommand(e))) { e.preventDefault(); return; }
    if (e.key === 'Escape') {
      if (QA.S.ui.topic && QA.S.ui.topicIn) { QA.closeTopic(); return; }
      if (QA.S.server && QA.S.server.quitAsk) { QA.actions['quit-answer']({ dataset: { v: 'keep' } }); return; }     // Escape keeps it running
      if (QA.S.ui.uninstall) { QA.actions['uninstall-cancel'](); return; }
      if (QA.S.ui.report && QA.S.ui.report.open) QA.S.ui.report.open = false;
      else if (QA.S.ui.creator && QA.S.ui.topic) { QA.closeTopic(); return; }
      else if (QA.S.ui.creator && QA.S.ui.creator.ask) QA.S.ui.creator.ask = null;
      else if (QA.S.ui.creator) { QA.creator.close(); return; }
      else if (QA.S.ui.sheet) { QA.dropConds(); QA.closeSheet(); }
      else if (QA.S.ui.projects) QA.S.ui.projects = null;
      else if (QA.S.ui.imported) QA.S.ui.imported = null;
      else if (QA.S.ui.xfer) QA.S.ui.xfer = null;
      else if (QA.S.ui.charView) QA.S.ui.charView = null;
      else if (QA.S.ui.c384Open) QA.S.ui.c384Open = false;
      else if (QA.S.ui.charSheet) QA.S.ui.charSheet = null;
      else if (QA.S.ui.navFind) { QA.S.ui.navFind = ''; const nf = document.getElementById('navFind'); if (nf) { nf.value = ''; nf.blur(); } }
      else if (QA.S.ui.mk) QA.S.ui.mk = null;
      else if (QA.S.ui.topic) { QA.closeTopic(); return; }
      else if (QA.S.ui.explain) QA.S.ui.explain = false;
      QA.render();
    }
  });
  const plot = $('plot');
  plot.addEventListener('mousemove', (e) => { QA.S.ui.cur = QA.graph.pointer(e); QA.render(); });
  // Zoom: drag a box (a short drag in height zooms the frequency or time alone); double-click for the whole graph
  plot.addEventListener('mousedown', (e) => {
    const p = QA.graph.at(e);
    if (!p || e.button !== 0) return;
    e.preventDefault();
    QA.S.ui.sel = { page: QA.page(), x0: p.px, y0: p.py, x1: p.px, y1: p.py, a: p, b: p, tall: false };
  });
  window.addEventListener('mousemove', (e) => {
    const s = QA.S.ui.sel;
    if (!s) return;
    const cv = $('plot').getBoundingClientRect();
    s.x1 = Math.max(QA.graph.PAD.l, Math.min(cv.width - QA.graph.PAD.r, e.clientX - cv.left));
    s.y1 = Math.max(QA.graph.PAD.t, Math.min(cv.height - QA.graph.PAD.b, e.clientY - cv.top));
    s.tall = Math.abs(s.y1 - s.y0) > 24;
    s.b = QA.graph.at({ clientX: cv.left + s.x1, clientY: cv.top + s.y1 }) || s.b;
    QA.render();
  });
  window.addEventListener('mouseup', () => {
    const s = QA.S.ui.sel;
    if (!s) return;
    QA.S.ui.sel = null;
    if (QA.S.ui.annot && (Math.abs(s.x1 - s.x0) > 8 || Math.abs(s.y1 - s.y0) > 8) && s.a && s.b) {      // a drag while Note is on: a box
      QA.S.ui.annot = false;
      QA.noteDraft(s.page, QA.graph.model(), { x: s.a.x, y: s.a.y, x2: s.b.x, y2: s.b.y, px: Math.min(s.x0, s.x1), py: Math.min(s.y0, s.y1) });
      QA.render();
      setTimeout(() => { const el = $('annotInput'); if (el) el.focus(); }, 0);
      return;
    }
    if (QA.S.ui.annot && Math.abs(s.x1 - s.x0) <= 8 && s.a) {      // a click while Note is on: write a note there
      QA.S.ui.annot = false;
      QA.noteDraft(s.page, QA.graph.model(), { x: s.a.x, y: s.a.y, px: s.x0, py: s.y0 });
      QA.render();
      setTimeout(() => { const el = $('annotInput'); if (el) el.focus(); }, 0);
      return;
    }
    if (Math.abs(s.x1 - s.x0) <= 4 && Math.abs(s.y1 - s.y0) <= 4 && s.a && QA.curveClick(s.page, s.a.x, s.a.y)) return;      // a point of the curve being made by hand
    if (Math.abs(s.x1 - s.x0) <= 4 && Math.abs(s.y1 - s.y0) <= 4 && s.a && QA.graph.model() && QA.graph.model().cursor) {
      // a click: pin the reading there (the cursor's own x, so a snapped peak is what is pinned); on a pin, remove it
      const M = QA.graph.model(), cv = $('plot').getBoundingClientRect(), pw = cv.width - QA.graph.PAD.l - QA.graph.PAD.r;
      const c = M.cursor((s.x0 - QA.graph.PAD.l) / pw);
      if (c) QA.pins.toggle(s.page, c.x, (p) => Math.abs((M.x.map(p) - M.x.map(c.x)) * pw) < 7);
      QA.graph.invalidate();
      QA.render();
      return;
    }
    if (Math.abs(s.x1 - s.x0) > 8 && s.a && s.b) {
      QA.zoom.push(s.page, QA.graph.model(), { x0: Math.min(s.a.x, s.b.x), x1: Math.max(s.a.x, s.b.x), y0: s.tall ? Math.min(s.a.y, s.b.y) : null, y1: s.tall ? Math.max(s.a.y, s.b.y) : null });
    }
    QA.render();
  });
  plot.addEventListener('dblclick', () => { QA.zoom.reset(QA.page(), QA.graph.model()); QA.render(); });
  QA.on('snap-toggle', () => { QA.S.ui.snap = QA.S.ui.snap === false; QA.render(); });
  QA.on('pin-remove', (t) => { QA.pins.remove(QA.page(), +t.dataset.n); QA.render(); });
  QA.on('zoom-back', () => { QA.zoom.back(QA.page(), QA.graph.model()); QA.render(); });
  // The graph's ranges by number: Axes opens the fields, Apply zooms to what they hold (as POST /api/v1/window zoom does)
  QA.on('axes-toggle', () => { const pg = QA.page(); QA.S.ui.axes = QA.S.ui.axes && QA.S.ui.axes.page === pg ? null : { page: pg }; QA.render(); });
  QA.on('axes-apply', () => {
    const ax = QA.S.ui.axes, M = QA.graph.model();
    if (!ax || !M || !M.x) return;
    // (each axis's figures read in its own unit, "1k" or "20k" on whichever holds hertz; a log axis starts above zero)
    const unitOf = (u) => (u === 'Hz' || u === 's' ? u : '');
    const read = (k) => { const el = document.querySelector('[data-axes="' + k + '"]'), txt = el ? el.value.trim() : ''; ax[k] = txt; return txt === '' ? null : QA.parseTyped(txt, unitOf(k[0] === 'x' ? M.xUnit : M.yUnit)); };
    const x0 = read('x0'), x1 = read('x1'), y0 = read('y0'), y1 = read('y1'), tall = y0 !== null || y1 !== null;
    const bad = !(isFinite(x0) && isFinite(x1)) || x0 === null || x1 === null ? 'Across needs two numbers.' : !(x0 < x1) ? 'Across: from is below to.' : M.x.log && x0 <= 0 ? 'A log axis starts above zero.'
      : tall && !(isFinite(y0) && isFinite(y1) && y0 !== null && y1 !== null && y0 < y1) ? 'Up needs two numbers, from below to; or leave both empty.'
        : tall && M.y.log && y0 <= 0 ? 'A log axis starts above zero.' : '';
    if (bad) { ax.err = bad; QA.render(); return; }
    QA.zoom.push(ax.page, M, { x0, x1, y0: tall ? y0 : null, y1: tall ? y1 : null });
    QA.S.ui.axes = { page: ax.page };
    QA.graph.invalidate();
    QA.render();
  });
  QA.on('zoom-reset', () => { QA.zoom.reset(QA.page(), QA.graph.model()); QA.render(); });
  // Which tiles show: the window's own choice, page by page
  QA.on('tiles-more', () => { const pg = QA.page(); QA.S.ui.tilesAll = QA.S.ui.tilesAll || {}; QA.S.ui.tilesAll[pg] = !QA.S.ui.tilesAll[pg]; QA.render(); });
  // Result layout, in what the button Cards opens: a preference of the app, as Script and sequence runs is. A press is compared with the
  // layout last asked for while its write is on its way (QA.S.asked, as any choice's), and the writes go out one after the other, in order
  const LAYOUT = 'prefs.resultLayout';
  let layoutTurn = Promise.resolve();
  QA.on('result-layout', (t) => {
    const v = t.dataset.v, was = QA.S.asked[LAYOUT];
    if (v === (was ? was.v : QA.present.resultLayout())) return;
    const mine = (QA.S.asked[LAYOUT] = { v });
    layoutTurn = layoutTurn.then(() => call(() => QA.patch('/api/v1/prefs', { resultLayout: v }))).then((r) => { if (r) mine.answered = true; else if (QA.S.asked[LAYOUT] === mine) delete QA.S.asked[LAYOUT]; });
  });
  // (the keyboard goes to the first thing the button opens, the layout in force, and back to the button on Done; with no layout to choose, to Done)
  QA.on('tiles-edit', () => {
    const pg = QA.page(), open = QA.S.ui.tilesEdit !== pg;
    QA.S.ui.tilesEdit = open ? pg : null;
    QA.present.focus(pg, open ? ':is(.cards-choose [role="radio"][aria-checked="true"], [data-act="tiles-edit"])' : '[data-act="tiles-edit"]');
    QA.render();
  });
  QA.on('tile-toggle', (t) => {
    const pg = QA.page(), k = t.dataset.key, cur = (QA.S.ui.tilesOff[pg] || []).slice();
    // (0.52.0) a tile hidden by its cards (QA.tilesOffOf) shown again shows those cards too: one choice for both
    if (QA.tilesOffOf(pg).indexOf(k) >= 0) {
      const i = cur.indexOf(k);
      if (i >= 0) cur.splice(i, 1);
      const u = QA.S.ui.cardsOff || (QA.S.ui.cardsOff = {}), p = QA.present && QA.present.of(pg);
      const ids = ((p && p.figures) || []).filter((f) => f.tile === k).map((f) => f.id).concat([k]);
      if (u[pg]) u[pg] = u[pg].filter((id) => ids.indexOf(id) < 0);
    } else cur.push(k);
    if (cur.length) QA.S.ui.tilesOff[pg] = cur; else delete QA.S.ui.tilesOff[pg];
    QA.saveUi();
    QA.render();
  });
  QA.on('tiles-all', () => { delete QA.S.ui.tilesOff[QA.page()]; if (QA.S.ui.cardsOff) delete QA.S.ui.cardsOff[QA.page()]; QA.saveUi(); QA.render(); });
  // a page drawn from its run's presentation (present.js): each selection kept for its page and run
  const presentToggle = (k, page, val) => { const u = QA.S.ui[k] || (QA.S.ui[k] = {}); const cur = u[page]; u[page] = cur && cur.run === val.run && cur[val.f] === val[val.f] ? null : val; };
  // each opener of the page drawn from its presentation: its state, then the page drawn again with the focus put back
  // on the same control (a Detail's close: back on its card's Detail, the first of the two in the page)
  QA.on('present-detail', (t) => {
    const pg = QA.page(), run = QA.present.runOf(pg);              // (a live view's openers are its own: "live")
    if (t.dataset.fig === '*') {
      // every reading: opened or closed as it shows now (the tiles' own "all readings" may have opened it)
      const u = QA.S.ui.presentDetail || (QA.S.ui.presentDetail = {}), open = QA.present.everyOpen(pg);
      if (QA.S.ui.tilesAll) QA.S.ui.tilesAll[pg] = false;
      u[pg] = open ? { run, fig: null } : { run, fig: '*' };
    } else presentToggle('presentDetail', pg, { run, fig: t.dataset.fig, f: 'fig' });
    QA.present.focus(pg, '[data-act="present-detail"][data-fig="' + CSS.escape(t.dataset.fig) + '"]');
    QA.render();
  });
  QA.on('present-checks', () => { const pg = QA.page(), u = QA.S.ui.presentChecks || (QA.S.ui.presentChecks = {}); u[pg] = !QA.present.checksOpen(pg); QA.present.focus(pg, '[data-act="present-checks"]'); QA.render(); });
  QA.on('present-check', (t) => { const pg = QA.page(), u = QA.S.ui.presentChecks || (QA.S.ui.presentChecks = {}); u[pg] = true; presentToggle('presentCheck', pg, { run: QA.present.runOf(pg), id: t.dataset.id, f: 'id' }); QA.present.focus(pg, '[data-act="present-check"][data-id="' + CSS.escape(t.dataset.id) + '"]'); QA.render(); });
  // a cell of the checks by tone: its reason under the table (again: put away)
  QA.on('present-cell', (t) => { const pg = QA.page(); presentToggle('presentCell', pg, { run: QA.present.runOf(pg), row: t.dataset.row, part: t.dataset.part, f: 'key', key: t.dataset.row + '|' + t.dataset.part }); QA.present.focus(pg, '[data-act="present-cell"][data-row="' + CSS.escape(t.dataset.row) + '"][data-part="' + CSS.escape(t.dataset.part) + '"]'); QA.render(); });
  // a notice's evidence: the checks open at its first row (a row of the whole run opens; a row by tone, its first cell
  // that is not confirmed is chosen)
  QA.on('present-notice', (t) => { QA.present.openNotice(QA.page(), t.dataset.id); QA.render(); });
  QA.on('present-card', (t) => {
    const pg = QA.page(), u = QA.S.ui.cardsOff || (QA.S.ui.cardsOff = {}), cur = (u[pg] || []).slice(), id = t.dataset.fig;
    // (0.52.0) one choice for the run's cards and the live tiles: what is off is either's, and a change is made in both
    const p = QA.present.of(pg) || QA.present.plannedOf(pg), figs = ((p && p.figures) || []).filter((f) => f.card), f = figs.find((x) => x.id === id);
    const toff = (QA.S.ui.tilesOff[pg] || []).slice(), tile = f && f.tile;
    if (QA.present.cardsOff(pg).indexOf(id) >= 0) {
      const i = cur.indexOf(id);
      if (i >= 0) cur.splice(i, 1);
      if (tile && toff.indexOf(tile) >= 0) {
        // the tile shown again: the other cards it hid stay hidden, as cards of their own
        toff.splice(toff.indexOf(tile), 1);
        figs.forEach((x) => { if (x.tile === tile && x.id !== id && cur.indexOf(x.id) < 0) cur.push(x.id); });
      }
    } else {
      cur.push(id);
      // the tile hidden too where every card it stands for is
      if (tile && toff.indexOf(tile) < 0 && figs.filter((x) => x.tile === tile).every((x) => cur.indexOf(x.id) >= 0)) toff.push(tile);
    }
    u[pg] = cur;
    if (toff.length) QA.S.ui.tilesOff[pg] = toff; else delete QA.S.ui.tilesOff[pg];
    QA.saveUi(); QA.present.focus(pg, '[data-act="present-card"][data-fig="' + CSS.escape(id) + '"]'); QA.render();
  });
  // another tone or view: the open marker is that selection's, and closes
  QA.on('present-stim', (t) => { QA.present.pickStim(QA.page(), t.dataset.v); QA.S.ui.mk = null; QA.graph.invalidate(); QA.render(); syncZoom(QA.page()); });
  QA.on('present-view', (t) => {
    QA.present.choose(QA.page(), t.dataset.v);
    QA.S.ui.mk = null; QA.graph.invalidate(); QA.render();
  });
  QA.on('present-views-more', () => { const pg = QA.page(), u = QA.S.ui.presentViewsMore || (QA.S.ui.presentViewsMore = {}); u[pg] = !u[pg]; QA.render(); });
  QA.on('present-fitted', () => { const pg = QA.page(), u = QA.S.ui.presentFitted || (QA.S.ui.presentFitted = {}); u[pg] = !u[pg]; QA.graph.invalidate(); QA.render(); });
  QA.on('present-mode', async (t) => {
    const page = QA.page(), run = QA.S.server.current[page], mode = t.dataset.v, proj = (QA.S.server.project || {}).path;
    QA.present.focus(page, '[data-act="present-mode"]');               // the mode's other button, drawn in its place
    (QA.S.ui.modeAsked || (QA.S.ui.modeAsked = {}))[page] = mode;          // the last asked for wins a quick double click
    // analysing a recording takes a while: it is read off the window's path (the reply comes at once, `reading` saying
    // so) and the page says it is being analysed again until the state says it is in
    const busy = QA.S.ui.analysing || (QA.S.ui.analysing = {});
    if (mode === 'analysed again') { busy[page] = run; QA.render(); }
    let r;
    try { r = await call(() => QA.post('/api/v1/results/' + page + '/analysis', { mode, wait: false })); } finally { if (busy[page] === run) delete busy[page]; }
    if (mode === 'analysed again') QA.render();
    // the reply is the run as now shown: painted at once if the run is still the one on show, nothing changed since, and
    // its mode the one last asked for (or, asked to be analysed again, what it shows while that is read)
    const reading = !!(r && (r.reading || []).some((x) => x.for === 'analysis'));
    // (and only in the project it was asked in: another project's run of the same number never takes its figures)
    if (r && (QA.S.server.project || {}).path === proj && r.runId === QA.S.server.current[page] && r.runId === run && (r.analysis === mode || reading) && QA.S.ui.modeAsked[page] === mode) {
      QA.S.results[page] = r.results ? r : null;
      QA.S.server.analysisMode = Object.assign({}, QA.S.server.analysisMode || {}, { [page]: mode });
      QA.S.server.stamps = Object.assign({}, QA.S.server.stamps || {});
      QA.S.resultsKey[page] = null;                   // the next poll fetches it again under its own key
      QA.graph.invalidate();
      QA.render();
    }
  });
  // Regrade against current limits (0.44.0): the run on show graded against today's limits, said so, never saved;
  // "Show the saved verdict" goes back to the verdict saved with it
  QA.on('present-regrade', async (t) => {
    const page = QA.page(), run = QA.S.server.current[page], on = t.dataset.v === 'on', proj = (QA.S.server.project || {}).path;
    QA.present.focus(page, '[data-act="present-regrade"]');
    const r = await call(() => QA.post('/api/v1/results/' + page + '/analysis', { mode: 'as measured', regrade: on, run, wait: false }));
    if (r && (QA.S.server.project || {}).path === proj && r.runId === QA.S.server.current[page] && r.runId === run) {
      QA.S.results[page] = r.results ? r : null;
      QA.S.resultsKey[page] = null;
      QA.graph.invalidate();
      QA.render();
    }
  });
  QA.on('sort', (t) => {
    const s = QA.S.ui.sort || (QA.S.ui.sort = {}), cur = s[t.dataset.table];
    s[t.dataset.table] = { key: t.dataset.key, dir: cur && cur.key === t.dataset.key ? -cur.dir : (/^(dbc|thd|lvl|above|[LR]thdn$)/.test(t.dataset.key) ? -1 : 1) };
    QA.render();
  });
  QA.on('peak-reset', () => QA.api('POST', '/api/v1/live/peak/reset', {}).catch(QA.fail));
  QA.on('record', (t) => { const det = t.closest('details'); if (det) det.open = false; call(() => QA.post('/api/v1/live/record', { seconds: +t.dataset.s })); });
  QA.on('record-stop', () => call(() => QA.post('/api/v1/live/record/stop', {})));
  QA.on('weight-import', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['Curves (*.txt;*.csv;*.frd)'], start: QA.S.server.app.dataDir }));
    if (!d || !d.path) return;
    const r = await call(() => QA.api('PUT', '/api/v1/weighting', { path: d.path }));
    if (r && r.userWeighting) QA.toast('Weighting curve ' + r.userWeighting.name + ': ' + r.userWeighting.points.length + ' points. Choose User to apply it.');
  });
  QA.on('fr-cal-store', async () => {
    const r = await call(() => QA.post('/api/v1/fr/calibration', {}));
    if (r && r.cal) QA.toast('Calibration stored from ' + r.cal.runId + '. Turn Path calibration on to apply it.');
  });
  QA.on('fr-cal-clear', () => call(() => QA.api('DELETE', '/api/v1/fr/calibration')));
  QA.on('fr-curve-import', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['Curves (*.txt;*.csv;*.frd;*.cal)'], start: QA.S.server.app.dataDir }));
    if (!d || !d.path) return;
    const r = await call(() => QA.api('PUT', '/api/v1/fr/curve', { path: d.path }));
    if (r && r.curve) QA.toast('Correction curve ' + r.curve.name + ': ' + r.curve.points + ' points. Set Correction curve to On to apply it.');
  });
  QA.on('fr-curve-clear', () => call(() => QA.api('PUT', '/api/v1/fr/curve', { points: null })));
  QA.on('weight-clear', () => call(() => QA.api('PUT', '/api/v1/weighting', { points: null })));
  QA.on('genref-from-run', async () => {
    const r = await call(() => QA.post('/api/v1/generator-reference', {}));
    if (r) QA.toast('The dBrG reference is now ' + QA.sg(r.genRef, 2) + ' dBV, the level ' + r.from + ' played.');
  });
  QA.on('gen-file', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['WAVE files (*.wav;*.wave)'], start: QA.S.server.app.dataDir }));
    if (d && d.path) QA.set('gen', 'file', d.path);
  });
  QA.ltDone = (r) => {
    const more = r.available && r.available.length > r.traces.length ? ' The file holds ' + r.available.length + ' traces; ' + r.traces.map((t) => t.name).join(', ') + ' taken.' : '';
    if (r.kind === 'tran') QA.toast('Imported ' + r.name + ': ' + r.traces[0].name + ', THD ' + QA.sg(r.traces[0].thd, 1) + ' dB at ' + QA.hzShort(r.traces[0].f0) + '. It shows on Level & distortion.' + more, 10000);
    else QA.toast('Imported ' + r.name + ': ' + r.traces.length + ' trace' + (r.traces.length === 1 ? '' : 's') + ', dashed on Frequency response’s gain and phase.' + more, 10000);
  };
  QA.on('lt-import', async () => {
    const d = await call(() => QA.post('/api/v1/dialog', { kind: 'open', types: ['LTspice files (*.raw;*.txt)'], start: QA.S.server.app.dataDir }));
    if (!d || !d.path) return;
    const r = await call(() => QA.post('/api/v1/references', { path: d.path }));
    if (r) QA.ltDone(r);
  });
  QA.on('lt-toggle', (t) => { const r = (QA.S.server.references || []).find((x) => x.id === t.dataset.id); if (r) call(() => QA.api('PUT', '/api/v1/references/' + r.id, { shown: !r.shown })); });
  QA.on('lt-delete', (t) => { delete QA.S.refData[t.dataset.id]; call(() => QA.del('/api/v1/references/' + t.dataset.id)); });
  QA.on('diag-bundle', async () => {
    QA.toast('Gathering…', 20000);
    const r = await call(() => QA.post('/api/v1/diagnostics/bundle', {}));
    if (r) QA.toast('Saved ' + r.path.split('/').slice(-2).join('/') + ' (' + Math.round(r.bytes / 1024) + ' KB)', 12000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: r.path })) }]);
  });
  // Notes on a run's graph: saved with the run, shown here, in its PNGs and in the report
  const saveNotes = async (page, list) => {
    const r = QA.S.results[page];
    if (!r || !r.runId) return;
    const out = await call(() => QA.api('PUT', '/api/v1/runs/' + r.runId + '/annotations', { annotations: list }));
    if (out) { r.annotations = out.annotations; QA.graph.invalidate(); QA.render(); }
  };
  // Drag a note's label to move it (a box moves whole): saved when the button comes up
  document.addEventListener('mousedown', (e) => {
    const el = e.target.closest && e.target.closest('.annot-text[data-note]');
    if (!el || e.target.closest('.annot-del') || e.button !== 0) return;
    const p = QA.graph.at(e) || QA.graph.at({ clientX: e.clientX, clientY: e.clientY });
    QA.S.ui.noteDrag = { page: QA.page(), n: +el.dataset.note, from: p, to: null, moved: false };
    e.preventDefault();
  });
  window.addEventListener('mousemove', (e) => {
    const d = QA.S.ui.noteDrag;
    if (!d) return;
    const p = QA.graph.at(e);
    if (!p) return;
    if (!d.from) { d.from = p; return; }
    d.to = { dx: p.x - d.from.x, dy: p.y - d.from.y };
    d.moved = d.moved || Math.abs(p.px - d.from.px) > 3 || Math.abs(p.py - d.from.py) > 3;
    QA.render();
  });
  window.addEventListener('mouseup', () => {
    const d = QA.S.ui.noteDrag;
    if (!d) return;
    QA.S.ui.noteDrag = null;
    const r = QA.S.results[d.page];
    if (!d.moved || !d.to || !r || !r.annotations || !r.annotations[d.n]) { QA.render(); return; }
    // (moved in the axes drawn, and kept as it was: a spectrogram's as frequency and time)
    const M = QA.graph.model(), list = r.annotations.map((a0, i) => { if (i !== d.n) return a0; const a = QA.noteAxes(M, a0); return QA.noteKept(M, Object.assign({}, a, { x: a.x + d.to.dx, y: a.y + d.to.dy }, a.x2 !== undefined ? { x2: a.x2 + d.to.dx, y2: a.y2 + d.to.dy } : {})); });
    saveNotes(d.page, list);
  });
  QA.on('annot-toggle', () => { QA.S.ui.annot = !QA.S.ui.annot; QA.S.ui.annotDraft = null; QA.render(); });
  QA.on('annot-del', (t) => { const page = QA.page(), r = QA.S.results[page]; if (!r) return; const list = (r.annotations || []).slice(); list.splice(+t.dataset.n, 1); saveNotes(page, list); });
  QA.notesKey = (e) => {                                        // Return saves the note being written, Escape drops it
    const d = QA.S.ui.annotDraft;
    if (!d || !e.target || e.target.id !== 'annotInput') return false;
    if (e.key === 'Enter') {
      const text = e.target.value.trim(), r = QA.S.results[d.page];
      QA.S.ui.annotDraft = null;
      if (text && r) saveNotes(d.page, (r.annotations || []).concat([Object.assign({ view: QA.noteView(d.page), x: d.x, y: d.y, text }, d.x2 !== undefined ? { x2: d.x2, y2: d.y2 } : {})]));
      else QA.render();
      return true;
    }
    if (e.key === 'Escape') { QA.S.ui.annotDraft = null; QA.render(); return true; }
    return false;
  };
  QA.on('run-wav', async () => {
    const r = QA.S.results[QA.page()];
    if (!r || !r.runId) return;
    const out = await call(() => QA.post('/api/v1/runs/' + r.runId + '/audio', {}));
    if (out) QA.toast('Saved ' + out.path.split('/').pop() + ': ' + QA.sg(out.seconds, 2).replace('+', '') + ' s at ' + out.rate / 1000 + ' kHz, 1.0 = 1 V at the device' + (out.parts.length > 1 ? ' (the API has its other recordings: ' + out.parts.filter((p) => p !== 'main').join(', ') + ')' : ''), 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: out.path })) }]);
  });
  // What's left of a run, played on the Mac's speakers (GET /runs/{id}/residual.wav), and saved as a WAV
  const stopListening = () => { if (QA.S.listen && QA.S.listen.audio) QA.S.listen.audio.pause(); QA.S.listen = null; };
  // (while the settings from before a sequence are not back, refused as every start is, in the app's words: asked before the
  // recording is fetched, and again as it has come in)
  const listenRefused = () => {
    const x = QA.S.server.settingsNotBack;
    if (x) QA.fail(new Error('The settings from before the sequence could not be put back: ' + x.why + '. Put the settings back, or close the project and open it again.'));
    return !!x;
  };
  QA.on('listen', async () => {
    const page = QA.page(), r = QA.S.results[page];
    if (!r || !r.runId || listenRefused()) return;
    if (QA.S.listen && QA.S.listen.audio) QA.S.listen.audio.pause();
    let got;
    try { got = await QA.blob('/api/v1/runs/' + r.runId + '/residual.wav'); } catch (e) { QA.fail(e); return; }
    if (listenRefused()) return;
    const audio = new Audio(URL.createObjectURL(got.blob));
    audio.loop = true;
    QA.S.listen = { run: r.runId, audio, gainDb: got.gainDb };
    audio.play().catch((e) => { QA.S.listen = null; QA.toast('Couldn’t play it: ' + e); QA.render(); });
    QA.render();
  });
  QA.on('listen-stop', () => { stopListening(); QA.render(); });
  QA.on('listen-save', async () => {
    const r = QA.S.results[QA.page()];
    if (!r || !r.runId) return;
    const out = await call(() => QA.post('/api/v1/runs/' + r.runId + '/residual', {}));
    if (out) QA.toast('Saved ' + out.path.split('/').pop() + ': ' + QA.sg(out.seconds, 1).replace('+', '') + ' s, raised ' + QA.sg(out.gainDb, 0).replace('+', '') + ' dB', 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: out.path })) }]);
  });
  // A stretch of the run's first block: what the zoomed Envelope view shows, read on its own
  QA.on('stretch', async () => {
    const page = QA.page(), r = QA.S.results[page], M = QA.graph.model();
    if (!r || !r.runId || !M || !M.zoomed || M.kind !== 'envelope') return;
    const k = M.xUnit === 's' ? 1000 : 1;
    const p = await call(() => QA.get('/api/v1/runs/' + r.runId + '/stretch?from=' + (Math.max(0, M.x.lo) * k).toFixed(3) + '&to=' + (M.x.hi * k).toFixed(3)));
    if (p) { QA.S.stretch = { page, run: r.runId, p }; QA.render(); }
  });
  QA.on('stretch-close', () => { QA.S.stretch = null; QA.render(); });
  QA.on('png', async (t) => {
    const page = QA.page(), r = QA.S.results[page];
    const det = t.closest('details');
    if (det) det.open = false;
    if (!r || !r.runId) return;
    // the graph as the window drew it, asked for whole: its selection (the run, mode, view, tone, raw or kept, fitted
    // tones, channels, the overlays drawn) and the zoom on show
    const M = QA.graph.model(), sel = QA.graph.selection(page);
    if (!sel) return;
    if (!sel.channels) { QA.toast('No channel is shown: show L or R to save a picture.', 6000); return; }
    // the axes the window drew, their range and ticks in the plot's data coordinates (QA.graph.pictureAxes), so the
    // picture's axes say what the window's say; a zoom as well, as the window has it
    const z = M && M.zoomed ? { x0: M.x.lo, x1: M.x.hi, y0: M.y.lo, y1: M.y.hi } : null;
    const body = { runId: sel.runId, view: sel.view, theme: t.dataset.theme, overlays: sel.overlays, zoom: z, axes: QA.graph.pictureAxes(M), stamp: true };
    ['analysis', 'stimulus', 'fitted', 'kept', 'channels'].forEach((k) => { if (sel[k] !== undefined && sel[k] !== null) body[k] = sel[k]; });
    const out = await call(() => QA.post('/api/v1/export/png', body));
    if (out) QA.toast('Saved ' + out.path.split('/').slice(-3).join('/'), 10000, [{ label: 'Reveal in Finder', fn: () => call(() => QA.post('/api/v1/reveal', { path: out.path })) }]);
  });
  // A stepped sweep's step: fetched once, then drawn small under the table
  QA.S.stepPrev = QA.S.stepPrev || {};
  const pickStep = (run, i) => {
    QA.S.ui.stepPick = { run, i };
    const key = run + ':' + i;
    QA.render();
    if (QA.S.stepPrev[key]) return;
    QA.get('/api/v1/runs/' + run + '/steps/' + i).then((p) => { QA.S.stepPrev[key] = p; QA.render(); }).catch(QA.fail);
  };
  QA.on('step-pick', (t) => pickStep(t.dataset.run, +t.dataset.i));
  // (a redraw replaces the table: the heading or row that had focus gets it back)
  const refocus = (sel) => { QA.renderNow && QA.renderNow(); const e = document.querySelector(sel); if (e) e.focus(); };
  QA.on('steps-sort', (t) => { const col = t.dataset.col; QA.present.sortSteps(t.dataset.page, +col); QA.present.focus(t.dataset.page, '[data-act="steps-sort"][data-col="' + col + '"]'); QA.render(); refocus('#tiles [data-act="steps-sort"][data-col="' + col + '"]'); });
  document.addEventListener('keydown', (e) => {
    const row = e.target && e.target.closest && e.target.closest('tr[data-act="step-pick"]');
    if (!row || (e.key !== 'Enter' && e.key !== ' ')) return;
    e.preventDefault();
    QA.present.focus(QA.page(), 'tr[data-act="step-pick"][data-i="' + row.dataset.i + '"]');
    pickStep(row.dataset.run, +row.dataset.i);
    refocus('#tiles tr[data-act="step-pick"][data-i="' + row.dataset.i + '"]');
  });
  QA.on('step-move', (t) => { const p = QA.S.ui.stepPick; if (p) pickStep(p.run, p.i + +t.dataset.d); });
  QA.on('step-close', () => { QA.S.ui.stepPick = null; QA.render(); });
  plot.addEventListener('mouseleave', () => { QA.S.ui.cur = null; QA.render(); });
  document.addEventListener('mousedown', (e) => {
    const h = e.target.closest('.handle');
    if (!h) return;
    e.preventDefault();
    if (h.dataset.act === 'curve-handle') { const Mh = QA.graph.model(); QA.S.ui.curveDrag = { i: +h.dataset.i, side: +h.dataset.side, inc: (Mh && Mh.curveInc) || [] }; return; }      // a corner of the curve being made by hand (the axis holds still meanwhile)
    const page = h.dataset.page;
    QA.S.ui.drag = { page, value: QA.settings().limits[page] };
    QA.render();
  });
  // A corner of the limit curve dragged on the graph: its level follows the pointer (never past the curve's other side);
  // with Shift its frequency does too, between its neighbours. The table shows it as it goes.
  QA.curveDragTo = (e) => {
    const cd = QA.S.ui.curveDrag, ed = QA.S.ui.curveEdit, p = QA.graph.at(e);
    if (!cd || !ed || !ed.points[cd.i] || !p) return false;
    const pt = ed.points[cd.i], step = ed.page === 'tvf' ? 0.5 : 0.05, other = pt[cd.side === 1 ? 2 : 1];
    let v = +(Math.round(p.y / step) * step).toFixed(2);
    if (other !== null && other !== undefined && other !== '' && isFinite(+other)) v = cd.side === 1 ? Math.min(v, +other) : Math.max(v, +other);
    pt[cd.side] = v;
    if (e.shiftKey) {
      const lo = cd.i > 0 ? +ed.points[cd.i - 1][0] : 0, hi = cd.i < ed.points.length - 1 ? +ed.points[cd.i + 1][0] : Infinity, f = +p.x.toPrecision(3);
      if (f > lo && f < hi) pt[0] = f;
    }
    QA.graph.invalidate();
    QA.render();
    return true;
  };
  window.addEventListener('mousemove', (e) => { if (QA.S.ui.curveDrag) QA.curveDragTo(e); });
  window.addEventListener('mouseup', () => { if (QA.S.ui.curveDrag) { QA.S.ui.curveDrag = null; QA.graph.invalidate(); QA.render(); } });
  // A click on the plot while a curve is being made by hand: a point there, as wide as the tolerance (a stepped sweep: the most allowed)
  QA.curveClick = (page, x, y) => {
    const ed = QA.S.ui.curveEdit, M = QA.graph.model();
    if (!ed || ed.page !== page || !M || !M.curveView) return false;
    const tol = Math.abs(QA.num(ed.tol)) || (page === 'tvf' ? 6 : 0.5), f = +x.toPrecision(3);
    const pt = page === 'tvf' ? [f, null, +(Math.round(y * 2) / 2).toFixed(1)] : [f, +(y - tol).toFixed(2), +(y + tol).toFixed(2)];
    ed.points = ed.points.filter((p) => +p[0] !== f).concat([pt]).sort((a, b) => +a[0] - +b[0]);
    QA.graph.invalidate();
    QA.render();
    return true;
  };
  window.addEventListener('mousemove', (e) => {
    const d = QA.S.ui.drag;
    if (!d) return;
    const v = QA.graph.valueAt(e.clientY);
    if (v === null) return;
    d.value = d.page === 'fr' ? Math.max(0.001, Math.round(Math.abs(v) * 1000) / 1000) : d.page === 'pop' ? Math.max(0.0001, +Math.abs(v).toPrecision(3)) : Math.min(0, Math.round(v * 2) / 2);
    QA.render();
  });
  window.addEventListener('mouseup', () => {
    const d = QA.S.ui.drag;
    if (!d) return;
    QA.S.ui.drag = null;
    QA.set('limits', d.page, d.value);
  });
  window.addEventListener('resize', () => { QA.graph.invalidate(); QA.render(); });
  // The graph's height: drag the strip under it; double-click to fill the window (and again to stop)
  const grip = $('plotGrip');
  grip.addEventListener('mousedown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    QA.S.ui.gripDrag = { y: e.clientY, h: $('plotBox').offsetHeight };
    grip.classList.add('on');
  });
  window.addEventListener('mousemove', (e) => {
    const g = QA.S.ui.gripDrag;
    if (!g) return;
    QA.S.ui.plotFill = false;
    QA.S.ui.plotMine = true;                                  // (a height the person set: never fitted for them)
    QA.S.ui.plotH = Math.max(200, Math.min(1600, g.h + e.clientY - g.y));
    QA.render();
  });
  window.addEventListener('mouseup', () => {
    if (!QA.S.ui.gripDrag) return;
    QA.S.ui.gripDrag = null;
    grip.classList.remove('on');
    QA.saveUi();
    QA.graph.invalidate();
    QA.render();
  });
  grip.addEventListener('dblclick', () => { QA.S.ui.plotFill = !QA.S.ui.plotFill; QA.saveUi(); QA.graph.invalidate(); QA.render(); if (QA.S.ui.plotFill) { const gc = $('graph'); if (gc && gc.scrollIntoView) gc.scrollIntoView({ block: 'start' }); } });

  // -- start ---------------------------------------------------------------------------------------------------------------------
  async function boot() {
    $('app').className = QA.theme() + ' arr-' + QA.S.ui.arr;
    QA.renderers.push(renderAll, QA.popSync);
    try {
      // (the program's one list of names, app/ui/terms.json: a setting's hint and a choice's name are taken from it)
      const [help, schema, terms] = await Promise.all([fetch('/ui/help.json').then((r) => r.json()), QA.get('/api/v1/schema'),
        fetch('/ui/terms.json').then((r) => r.json()).catch((e) => { console.error('The list of names (/ui/terms.json) did not load: choices show their stored values and settings their own hints only.', e); return { terms: [], failed: true }; })]);
      QA.S.help = help;
      QA.S.schema = schema;
      QA.setTerms(terms);
    } catch (e) { QA.report('boot', e); }
    QA.ready = true;
    follow();
  }
  boot();
})();
