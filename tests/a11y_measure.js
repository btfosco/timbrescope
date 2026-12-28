// The measure of what a screen reader and the keyboard meet (tests/a11y_tree.py): run in the window, in a rendering
// browser, with Chrome's own accessibility tree beside it (tests/browser_drive.mjs's `ax` step puts it in
// window.__ax) and the keyboard's path (its `tabwalk` step presses Tab from the top of the page until the focus leaves
// the page or comes back to where it began, calling A11Y.stop() at each stop). It reads; it changes nothing a run holds.
//
//   A11Y.go(state)   the page in a state ({page, arr, theme, guide, open: [selector], js}), drawn, every element marked
//                    (data-ax) so the tree's nodes are found again
//   A11Y.start()     the focus put before the first thing on the page
//   A11Y.stop()      the stop the keyboard is on, recorded: true while the walk goes on
//   A11Y.report()    what was found, by kind, the marks taken off again
window.A11Y = (() => {
  const A = {};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const $ = (s) => document.querySelector(s), $$ = (s, root) => Array.prototype.slice.call((root || document).querySelectorAll(s));
  const until = async (fn, ms) => { const end = Date.now() + (ms || 15000); for (;;) { let v = null; try { v = fn(); } catch (e) { v = null; } if (v) return v; if (Date.now() > end) return null; await sleep(80); } };
  const settle = async () => { QA.renderNow && QA.renderNow(); if (window.__settle) await window.__settle(0, 340); else { await sleep(340); } QA.renderNow && QA.renderNow(); };
  // (drawn: a box, and nothing hiding it: a fold shut over it, visibility, display)
  // (an element with no box of its own, display: contents, by its children's)
  const shown = (el) => {
    if (!el || !el.getClientRects) return false;
    if (getComputedStyle(el).display === 'contents') return Array.prototype.some.call(el.children, shown);
    if (el.checkVisibility && !el.checkVisibility({ visibilityProperty: true, contentVisibilityAuto: true })) return false;
    const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0;
  };
  const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const norm = (s) => String(s || '').replace(/[\s ]+/g, ' ').trim().toLowerCase();
  const nav = async (page) => {
    if (QA.page() !== page) { const b = $('#nav [data-act=nav][data-page="' + page + '"]'); if (b) b.click(); else await QA.api('POST', '/api/v1/window', { command: 'page', args: { page } }).catch(() => null); }
    await until(() => QA.page() === page, 8000);
    return until(() => !QA.isMeas(page) || !QA.S.server.current[page] || (QA.resultsOn(page) && !QA.fetching(page) && $('#tiles') && $('#tiles').querySelector('.pc, .tile, .pc-missing, .cs-summary')), 20000);
  };
  // what a person can press with the pointer: the window's own actions (one listener on the document reads these),
  // a fold's head, a link, a handle dragged on the graph, a note's label
  const CLICK = '[data-act], [data-topic], button[data-set], [data-patch], summary, a[href], .handle, .annot-text[data-note]';
  const INTERACTIVE = ['button', 'link', 'textbox', 'searchbox', 'combobox', 'checkbox', 'radio', 'switch', 'tab', 'slider', 'menuitem',
    'menuitemcheckbox', 'menuitemradio', 'spinbutton', 'listbox', 'DisclosureTriangle', 'treeitem', 'PopUpButton', 'ToggleButton'];
  const FIELDS = ['textbox', 'searchbox', 'combobox', 'spinbutton', 'slider', 'checkbox', 'radio', 'switch', 'listbox', 'PopUpButton'];
  const LANDMARKS = ['banner', 'navigation', 'main', 'complementary', 'contentinfo', 'region', 'search', 'form'];
  let rest = new Map();                       // a focusable element's look before the walk: what the focus must change
  const look = (el) => { const c = getComputedStyle(el); return [c.outlineStyle, c.outlineWidth, c.outlineColor, c.boxShadow, c.borderColor, c.backgroundColor].join('|'); };
  const FOCUSABLE = 'a[href], button, input, select, textarea, summary, [tabindex], [contenteditable="true"], .table-scroll';
  // (every region's markup as the window writes it, read for an attribute written twice in one tag: the browser keeps the
  // first and drops the other, so the page alone never shows it)
  const TAG = /<[a-z][a-z0-9-]*\s[^<>]*>/gi, ATTR = /\s([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?=\s*=|\s|\/?>)/g;
  const twiceIn = (html) => {
    const out = [];
    String(html).replace(TAG, (tag) => {
      const seen = {}, bare = tag.replace(/"[^"]*"|'[^']*'/g, '""');
      bare.replace(ATTR, (m, a) => { const k = a.toLowerCase(); if (seen[k]) out.push(k + ' in ' + tag.slice(0, 90)); seen[k] = 1; return m; });
      return tag;
    });
    return out;
  };
  if (!window.__axSetHTML && window.QA && QA.setHTML) {
    window.__axSetHTML = QA.setHTML;
    window.__axTwice = new Set();
    QA.setHTML = function (el, html) { twiceIn(html).forEach((x) => window.__axTwice.add((el && el.id ? el.id : '?') + ': ' + x)); return window.__axSetHTML.apply(this, arguments); };
  }
  A.go = async (st) => {
    if (!(await nav(st.page))) throw new Error('the page never came: ' + st.page);
    const ui = QA.S.ui;
    ['presentChecks', 'presentDetail', 'presentCheck', 'presentCell'].forEach((k) => { ui[k] = {}; });
    ui.arr = st.arr || 'A'; ui.guide = !!st.guide; ui.topic = null; ui.explain = false; ui.theme = st.theme || 'light';
    ui.report = null; ui.sheet = null; ui.xfer = null; ui.charSheet = null; ui.charView = null;
    if (window.__kept) { QA.S.server = window.__kept; window.__kept = null; }
    if (ui.creator && QA.creator && QA.creator.close) { try { QA.creator.close(); } catch (e) { ui.creator = null; } }
    QA.graph && QA.graph.invalidate && QA.graph.invalidate(); QA.render();
    await settle();
    $('#main').scrollTop = 0;
    const opened = [];
    for (const sel of st.open || []) { const may = sel[0] === '?', b = $(may ? sel.slice(1) : sel); if (!may) opened.push(!!b); if (b) { b.click(); await settle(); } }
    if (st.js) { await (0, eval)(st.js); QA.render(); await settle(); }
    A.focusAtGo = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    await settle();
    A.stamp();
    return { opened };
  };
  A.stamp = () => {
    $$('body *').forEach((e, i) => e.setAttribute('data-ax', String(i + 1)));
    rest = new Map();
    $$(FOCUSABLE).forEach((e) => { if (shown(e)) rest.set(e, look(e)); });
    window.__tabs = [];
    window.__ax = null;
    return true;
  };
  A.start = () => {
    window.__tabs = []; window.__walkLost = false;
    const m = document.createElement('span');
    m.tabIndex = -1; m.id = '__a11yStart'; m.style.cssText = 'position: absolute; top: 0; left: 0; width: 1px; height: 1px';
    document.body.insertBefore(m, document.body.firstChild);
    m.focus();
    return document.activeElement === m;
  };
  A.stop = () => {
    const s = $('#__a11yStart');
    if (s) s.remove();
    const a = document.activeElement, T = window.__tabs;
    if (!a || a === document.body || !document.hasFocus() || T.length > 900) {
      // (the focus gone to the page's body while the page has it, or the walk too long: not the walk's end)
      window.__walkLost = (a === document.body && document.hasFocus()) || T.length > 900;
      return false;
    }
    const ax = a.getAttribute('data-ax');
    if (T.length && T[0].ax === ax && ax) return false;          // round again to the first: the walk is over
    if (T.length > 2 && T.slice(-3).every((t) => t.ax === ax)) return false;    // held on one control
    const r = a.getBoundingClientRect(), was = rest.get(a);
    const c = getComputedStyle(a), ring = (c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) > 0 && !/rgba\(\d+, \d+, \d+, 0\)|transparent/.test(c.outlineColor))
      || (was !== undefined && look(a) !== was && (c.boxShadow !== 'none' || c.outlineStyle !== 'none' || was.split('|')[4] !== c.borderColor));
    T.push({ ax, el: a, tag: a.tagName.toLowerCase(), box: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)], ring: !!ring, visible: r.width > 0 && r.height > 0 });
    return true;
  };
  // the place of each element in the page as it is seen: siblings side by side (sharing most of their height) from the
  // start, else from the top, a block whole before the next, down to the controls
  const boxOf = (el, memo) => {
    if (memo.has(el)) return memo.get(el);
    let r = null;
    const own = el.getClientRects ? el.getBoundingClientRect() : null;
    if (own && (own.width > 0 || own.height > 0) && getComputedStyle(el).display !== 'contents') r = { l: own.left, t: own.top, r: own.right, b: own.bottom };
    else Array.prototype.forEach.call(el.children || [], (k) => { const x = boxOf(k, memo); if (x) r = r ? { l: Math.min(r.l, x.l), t: Math.min(r.t, x.t), r: Math.max(r.r, x.r), b: Math.max(r.b, x.b) } : Object.assign({}, x); });
    memo.set(el, r);
    return r;
  };
  const seenOrder = (stops) => {
    const memo = new Map(), holds = new Set();
    stops.forEach((s) => { for (let e = s; e; e = e.parentElement) { if (holds.has(e)) break; holds.add(e); } });
    const isStop = new Set(stops), out = [];
    const cmp = (a, b) => {
      const A1 = boxOf(a, memo), B1 = boxOf(b, memo);
      if (!A1 || !B1) return 0;
      // (marks laid over a graph where they fall, each centred on its place: from the start)
      // (a mark that names the point it marks, data-x, by that point)
      if (a.hasAttribute('data-x') && b.hasAttribute('data-x')) return +a.getAttribute('data-x') - +b.getAttribute('data-x');
      if (getComputedStyle(a).position === 'absolute' && getComputedStyle(b).position === 'absolute') return (A1.l + A1.r) - (B1.l + B1.r) || A1.t - B1.t;
      // (result cards in stacks, docs/ui-rules.md rule 1: the first card of each stack from the start, then the second of each, as they stand)
      if (a.matches('.cards > .pc') && b.matches('.cards > .pc')) {
        const down = (e, E) => Array.prototype.filter.call(e.parentElement.children, (k) => k !== e && k.matches('.pc') && Math.abs(boxOf(k, memo).l - E.l) < 2 && boxOf(k, memo).t < E.t).length;
        return down(a, A1) - down(b, B1) || A1.l - B1.l;
      }
      const over = Math.min(A1.b, B1.b) - Math.max(A1.t, B1.t), least = Math.min(A1.b - A1.t, B1.b - B1.t);
      if (over > 0.5 * least && over > 0) return Math.abs(A1.l - B1.l) < 2 ? 0 : A1.l - B1.l;
      return A1.t - B1.t;
    };
    const fixedOrAbs = (e) => { const p = getComputedStyle(e).position; return p === 'fixed'; };
    const rec = (el) => {
      if (isStop.has(el)) out.push(el);
      const kids = Array.prototype.filter.call(el.children || [], (k) => holds.has(k));
      const flow = kids.filter((k) => !fixedOrAbs(k)), over = kids.filter(fixedOrAbs);
      flow.map((k, i) => [k, i]).sort((x, y) => cmp(x[0], y[0]) || x[1] - y[1]).forEach((x) => rec(x[0]));
      over.forEach(rec);
    };
    rec(document.body);
    return out;
  };
  A.seenOrder = (els) => seenOrder(els);
  const lisLength = (xs) => { const t = []; xs.forEach((x) => { let lo = 0, hi = t.length; while (lo < hi) { const m = (lo + hi) >> 1; if (t[m] < x) lo = m + 1; else hi = m; } t[lo] = x; }); return t.length; };
  const sig = (el) => {
    if (!el) return '';
    // (what it does: not its hover line, its fold, nor the builder's mark on a choice, which repeats its data-set)
    const a = [el.tagName];
    Array.prototype.forEach.call(el.attributes, (x) => { if (/^data-(?!ax$|tip$|fold$|ck$)/.test(x.name) || x.name === 'href' || x.name === 'id') a.push(x.name + '=' + x.value); });
    return a.join(' ');
  };
  const regionOf = (el) => {
    const r = el.closest('#bar, #nav, #titlebar, #banners, #panels, #tilesHead, #tiles, #graph, #steps, #compare, #moreLimits, #film, #pageExtra, #guide, #foot, #sheet, #creator, #welcome, #toast');
    return r ? r.id : 'other';
  };
  const describe = (el) => (el ? (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.getAttribute('data-act') ? '[' + el.getAttribute('data-act') + ']' : '') + ' “' + txt(el).slice(0, 40) + '”') : '?');
  A.report = () => {
    const AX = window.__ax || [], T = window.__tabs || [];
    const byStamp = new Map(), elOf = (n) => (n && n.x ? (byStamp.get(n.x) || (byStamp.set(n.x, $('[data-ax="' + n.x + '"]')), byStamp.get(n.x))) : null);
    const byId = new Map(); AX.forEach((n) => byId.set(n.i, n));
    const live = AX.filter((n) => !n.ig);
    const out = { unnamed: [], samename: [], unlabelled: [], untied: [], noalt: [], tables: [], headings: [], landmarks: [], unreachable: [], deadstops: [], order: [], noring: [], modal: [], inside: [], owned: [], state: [], headers: [], twice: [], cut: [] };
    const nameOf = (n) => String(n.n || '').trim();
    const where = (n) => { const e = elOf(n); return (e ? regionOf(e) + ': ' : '') + n.r + ' “' + nameOf(n).slice(0, 60) + '”' + (e ? ' ' + describe(e) : ''); };
    const axOf2 = new Map(); live.forEach((n) => { if (n.x) axOf2.set(n.x, n); });
    const inter = live.filter((n) => INTERACTIVE.indexOf(n.r) >= 0 && (() => { const e = elOf(n); return !e || shown(e); })());
    // 1. no name, or a sign or one letter for a name
    // (a choice in a named group of choices is said with the group's name: "+6" in "Analyzer input range" is a name)
    const SIGN = /^[\s\u2190-\u21ff\u2300-\u27bf\u2b00-\u2bff\u25a0-\u25ff×·•…]*$/u;          // arrows, crosses, pencils, triangles
    const GROUPS = ['group', 'radiogroup', 'toolbar', 'tablist', 'menu', 'menubar', 'listbox'];
    const groupOf = (n) => { for (let p = byId.get(n.p), d = 0; p && d < 8; p = byId.get(p.p), d++) { if (!p.ig && GROUPS.indexOf(p.r) >= 0 && nameOf(p)) return nameOf(p); } return ''; };
    inter.forEach((n) => { const nm = nameOf(n), letters = (nm.match(/[\p{L}\p{N}]/gu) || []).length; if (letters < 2 && !(nm && !SIGN.test(nm) && groupOf(n))) out.unnamed.push(where(n)); });
    // 2. one name for several things that do different things
    const groups = {};
    // (said with its role, as a reader says it: "Graph, button" and "Graph, pop-up button" are told apart)
    inter.forEach((n) => { const k = norm(groupOf(n) + ' ' + nameOf(n)) + ' (' + n.r + ')'; if (!norm(nameOf(n))) return; (groups[k] = groups[k] || []).push(n); });
    Object.keys(groups).forEach((k) => { const g = groups[k], sigs = new Set(g.map((n) => sig(elOf(n)))); if (sigs.size > 1) out.samename.push(g.length + ' × “' + k.slice(0, 60) + '” (' + Array.from(new Set(g.map((n) => { const e = elOf(n); return e ? regionOf(e) : '?'; }))).join(', ') + ')'); });
    // 3. fields: a label tied to each, and the unit and the hint written beside it
    live.filter((n) => FIELDS.indexOf(n.r) >= 0).forEach((n) => {
      const e = elOf(n);
      if (e && !shown(e)) return;
      if (!nameOf(n)) out.unlabelled.push(where(n));
      if (!e) return;
      const row = e.closest('.row, .row-in');
      if (!row || e.closest('.segs, .seg')) return;
      const said = norm(nameOf(n) + ' ' + (n.d || ''));
      const parts = [];
      const fld = e.closest('.field');
      if (fld) $$(':scope > span', fld).forEach((u) => { if (shown(u) && txt(u)) parts.push(['unit', txt(u)]); });
      // (a hint as shown: a fold's words count once it is opened)
      $$(':scope > .hint', row).forEach((h) => { if (shown(h) && txt(h)) parts.push(['hint', h.innerText]); });
      parts.forEach(([kind, t]) => { if (said.indexOf(norm(t)) < 0) out.untied.push(where(n) + ': its ' + kind + ' “' + t.slice(0, 40) + '”'); });
    });
    // a group of choices (a segmented setting) is a field too: its name and its hint
    $$('.segs[role=group], .seg[role=group]').forEach((g) => {
      if (!shown(g)) return;
      const n = live.find((x) => x.x === g.getAttribute('data-ax'));
      if (!n) return;
      if (!nameOf(n)) out.unlabelled.push(where(n));
      const row = g.closest('.row, .row-in');
      if (!row) return;
      const said = norm(nameOf(n) + ' ' + (n.d || ''));
      $$(':scope > .hint', row).forEach((h) => { if (shown(h) && txt(h) && said.indexOf(norm(h.innerText)) < 0) out.untied.push(where(n) + ': its hint “' + txt(h).slice(0, 40) + '”'); });
    });
    // 4. graphs and pictures with a text alternative; tables with header cells and a name
    const named = (e) => { for (let x = e; x && x !== document.body; x = x.parentElement) { const n = live.find((y) => y.x === x.getAttribute('data-ax')); if (n && ['img', 'image', 'figure', 'graphics-document', 'Canvas'].indexOf(n.r) >= 0 && nameOf(n)) return true; if (x.getAttribute('aria-hidden') === 'true') return 'hidden'; } return false; };
    $$('canvas, img, svg').forEach((e) => {
      if (!shown(e)) return;
      const r = e.getBoundingClientRect();
      if (e.tagName.toLowerCase() === 'svg' && (r.width <= 28 && r.height <= 28 || e.closest('button, a, summary, [role=button]'))) return;
      if (e.closest('svg') && e.tagName.toLowerCase() !== 'svg') return;
      if (e.parentElement && e.parentElement.closest('svg')) return;
      const k = named(e);
      if (k === true) return;
      const modalBox = $$('[aria-modal="true"]').filter(shown).pop();
      if (modalBox && !modalBox.contains(e)) return;                // (behind a dialog: out of a reader's reach)
      out.noalt.push(regionOf(e) + ': ' + describe(e) + (k === 'hidden' ? ' (hidden from the reader)' : ''));
    });
    live.filter((n) => n.r === 'table' || n.r === 'grid' || n.r === 'treegrid').forEach((n) => {
      const e = elOf(n);
      if (e && !shown(e)) return;
      let heads = 0;
      const kids = (id) => AX.filter((y) => y.p === id);
      const walk = (id, d) => { if (d > 6) return; kids(id).forEach((y) => { if (!y.ig && (y.r === 'columnheader' || y.r === 'rowheader')) heads++; walk(y.i, d + 1); }); };
      walk(n.i, 0);
      if (!heads) out.tables.push('no header cells: ' + where(n));
      if (!nameOf(n)) out.tables.push('no name: ' + where(n));
    });
    // 5. the outline: one h1, no level skipped; each landmark once and named
    // (in the document's order: the tree's own list is not)
    const docOrder = (a, b) => { const x = elOf(a), y = elOf(b); return !x || !y || x === y ? 0 : (x.compareDocumentPosition(y) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1); };
    const hs = live.filter((n) => n.r === 'heading' && (() => { const e = elOf(n); return !e || shown(e); })()).sort(docOrder);
    // (a dialog open: its own outline is what a reader has; the page's is out of reach)
    const h1 = hs.filter((n) => +n.pr.level === 1).length, held = $$('[aria-modal="true"]').filter(shown).pop();
    if (h1 !== 1 && !held) out.headings.push(h1 + ' headings of level 1');
    let prev = held ? 1 : 0;
    hs.forEach((n) => { const l = +n.pr.level || 2; if (l > prev + 1) out.headings.push('level ' + l + ' after ' + prev + ': ' + where(n)); prev = l; });
    const lm = live.filter((n) => LANDMARKS.indexOf(n.r) >= 0 && (() => { const e = elOf(n); return !e || shown(e); })());
    const seen = {};
    lm.forEach((n) => {
      const k = n.r + '|' + norm(nameOf(n));
      if (seen[k]) out.landmarks.push('twice: ' + where(n)); seen[k] = 1;
      if (!nameOf(n) && ['navigation', 'complementary', 'region', 'form', 'search'].indexOf(n.r) >= 0) out.landmarks.push('no name: ' + where(n));
    });
    ['banner', 'navigation', 'main', 'contentinfo'].forEach((r) => { if (QA.S.server && QA.S.server.project && !held && !lm.some((n) => n.r === r)) out.landmarks.push('none: ' + r); });
    const navEl = $('#nav');
    if (navEl && shown(navEl) && !navEl.querySelector('[aria-current]:not([aria-current="false"])')) out.landmarks.push('the page on show not marked in the list of pages');
    // 6. what can be pressed but not reached; stops that do nothing
    const stopEls = T.map((t) => t.el).filter((e) => e && e.isConnected);
    const stopSet = new Set(stopEls);
    $$(CLICK).forEach((e) => {
      if (!shown(e) || e.disabled || e.closest('[inert]') || e.getAttribute('aria-disabled') === 'true') return;
      if (held && !held.contains(e)) return;                       // (behind a dialog: out of reach while it is open)
      if (stopSet.has(e) || stopEls.some((s) => e.contains(s) || s.contains(e))) return;
      // (a choice in a group the keyboard enters at one stop and moves through by its arrows: reached with the group)
      const grp = e.closest('.segs[role="group"], .seg[role="group"], [role="tablist"], [role="menu"], [role="radiogroup"]');
      if (grp && stopEls.some((x) => grp.contains(x))) return;
      // (a radio button of a set the keyboard enters at the one chosen and moves through by its arrows, as the browser does)
      if (e.type === 'radio' && e.name && stopEls.some((x) => x.type === 'radio' && x.name === e.name && x.form === e.form)) return;
      out.unreachable.push(regionOf(e) + ': ' + describe(e));
    });
    const axOf = new Map(); live.forEach((n) => { if (n.x) axOf.set(n.x, n); });
    T.forEach((t) => {
      const n = axOf.get(t.ax), e = t.el;
      if (!e || !e.isConnected) return;
      const role = n ? n.r : '';
      const scrolls = e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1;
      if (INTERACTIVE.indexOf(role) >= 0 && n && !n.pr.disabled) return;
      if (scrolls && n && nameOf(n)) return;
      // (a word or a mark whose hover line the keyboard shows: a stop where it is said, its words and the line)
      // (a word the page shows, reached for its line: said by its own words where the tree gives it no name)
      if (n && n.d && (nameOf(n) || (n.r === 'generic' && txt(e)))) return;
      // (a row the keyboard picks by Enter or Space, saying whether it is the one picked)
      if (role === 'row' && e.hasAttribute('data-act') && e.hasAttribute('aria-current')) return;
      out.deadstops.push(regionOf(e) + ': ' + (role || 'no role') + (n && n.pr.disabled ? ' (disabled)' : '') + ' ' + describe(e));
    });
    // 7. the keyboard's order against the page's (read with nothing focused, the page at its top: a skip link shown only
    // with the focus, a column that sticks, each where the page puts it)
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    if ($('#main')) $('#main').scrollTop = 0;
    const stuck = $$('body *').filter((e) => getComputedStyle(e).position === 'sticky');
    stuck.forEach((e) => { e.dataset.axPos = e.style.position; e.style.position = 'static'; });
    const seenStops = seenOrder(stopEls);
    stuck.forEach((e) => { e.style.position = e.dataset.axPos; delete e.dataset.axPos; });
    const rank = new Map(); seenStops.forEach((e, i) => rank.set(e, i));
    const ranks = stopEls.map((e) => rank.get(e)).filter((x) => x !== undefined);
    const keep = lisLength(ranks), off = ranks.length - keep;
    if (off) {
      // (which ones: each stop that comes before one the page shows ahead of it, first few named)
      const bad = [];
      for (let i = 1; i < stopEls.length && bad.length < 12; i++) if (rank.get(stopEls[i]) < rank.get(stopEls[i - 1])) bad.push(describe(stopEls[i - 1]) + ' [' + regionOf(stopEls[i - 1]) + '] before ' + describe(stopEls[i]) + ' [' + regionOf(stopEls[i]) + ']');
      out.order.push(off + ' of ' + ranks.length + ' stops out of the page’s order' + (bad.length ? ': ' + bad.join('; ') : ''));
      for (let i = 1; i < off; i++) out.order.push('…');
    }
    // 10. a control inside a picture, or inside a thing whose name is given in place of its words (a heading, a cell, a
    // control named by a label): the reader never meets it, or meets it twice
    const NAMES_ITS_OWN = ['img', 'image', 'button', 'link', 'tab', 'menuitem', 'radio', 'checkbox', 'option', 'heading', 'cell', 'columnheader', 'rowheader'];
    inter.forEach((n) => {
      const e = elOf(n);
      if (!e) return;
      for (let x = e.parentElement; x && x !== document.body; x = x.parentElement) {
        const r = x.getAttribute('role'), labelled = x.hasAttribute('aria-label') || x.hasAttribute('aria-labelledby');
        if (r === 'img' || r === 'presentation' || r === 'none') { out.inside.push(where(n) + ' inside role ' + r + ' ' + describe(x)); break; }
        const ax = axOf2.get(x.getAttribute('data-ax'));
        if (labelled && ax && NAMES_ITS_OWN.indexOf(ax.r) >= 0) { out.inside.push(where(n) + ' inside ' + ax.r + ' named “' + nameOf(ax).slice(0, 40) + '”'); break; }
      }
    });
    // 11. children a role does not own: a list's items, a row of tabs' tabs, a menu's items, a set of radio buttons'
    const OWNS = { list: ['listitem'], tablist: ['tab'], menu: ['menuitem', 'menuitemcheckbox', 'menuitemradio', 'separator', 'group'], radiogroup: ['radio'],
      table: ['row', 'rowgroup', 'caption'], rowgroup: ['row'], row: ['cell', 'columnheader', 'rowheader', 'gridcell'] };
    const kidsOf = (id) => AX.filter((y) => y.p === id);
    const owned = (id, d) => { let got = []; kidsOf(id).forEach((y) => { if (d < 8 && (y.ig || y.r === 'generic' || y.r === 'none' || y.r === 'StaticText' && !String(y.n).trim() || y.r === 'LineBreak')) got = got.concat(y.r === 'StaticText' || y.r === 'LineBreak' ? [] : owned(y.i, d + 1)); else got.push(y); }); return got; };
    live.filter((n) => OWNS[n.r] && (() => { const e = elOf(n); return !e || shown(e); })()).forEach((n) => {
      owned(n.i, 0).filter((y) => OWNS[n.r].indexOf(y.r) < 0 && !(y.r === 'StaticText' && !String(y.n).trim())).forEach((y) => out.owned.push(where(n) + ' holds ' + y.r + ' “' + String(y.n).slice(0, 40) + '”'));
    });
    // 12. a state said otherwise than shown: each choice of a group (pressed, checked or selected as its mark .on
    // shows), a panel's fold (expanded as its panel is open)
    $$('.segs button, .seg button, [role="tablist"] button, [role="radiogroup"] button').forEach((b) => {
      if (!shown(b) || b.disabled || b.hasAttribute('aria-expanded') || !(b.closest('.segs, .seg, [role="tablist"], [role="radiogroup"]'))) return;
      const on = b.classList.contains('on'), said = ['aria-pressed', 'aria-checked', 'aria-selected'].map((a) => b.getAttribute(a)).filter((v) => v !== null);
      if (!said.length || said.some((v) => (v === 'true') !== on)) out.state.push(regionOf(b) + ': ' + describe(b) + ' shown ' + (on ? 'on' : 'off') + ', said ' + (said.join('/') || 'nothing'));
    });
    $$('.panel-fold[aria-expanded]').forEach((b) => { if (!shown(b)) return; const open = !b.closest('.panel').classList.contains('folded'); if ((b.getAttribute('aria-expanded') === 'true') !== open) out.state.push(regionOf(b) + ': ' + describe(b) + ' fold said otherwise'); });
    $$('summary').forEach((s) => { const d = s.parentElement; if (shown(s) && s.hasAttribute('aria-expanded') && (s.getAttribute('aria-expanded') === 'true') !== d.open) out.state.push(regionOf(s) + ': ' + describe(s) + ' said otherwise than its fold'); });
    // 13. a table's headers against its columns, row by row (each cell's span counted)
    const span = (c) => +(c.getAttribute('colspan') || c.getAttribute('aria-colspan') || 1);
    $$('table').forEach((t) => {
      if (!shown(t)) return;
      const rows = $$('tr', t).filter((r) => r.closest('table') === t && shown(r));
      const head = rows.filter((r) => r.closest('thead')).pop();
      if (!head) return;
      const n = Array.prototype.reduce.call(head.children, (a, c) => a + span(c), 0);
      rows.filter((r) => !r.closest('thead')).forEach((r) => { const k = Array.prototype.reduce.call(r.children, (a, c) => a + span(c), 0); if (k !== n && !(r.children.length === 1 && span(r.children[0]) >= n)) out.headers.push(regionOf(t) + ': table “' + (t.getAttribute('aria-label') || '') + '” ' + n + ' headers, a row of ' + k); });
    });
    $$('[role="table"]').forEach((t) => {
      if (!shown(t) || t.tagName === 'TABLE') return;
      const rows = $$('[role="row"]', t).filter((r) => r.closest('[role="table"]') === t && shown(r));
      const head = rows.find((r) => r.querySelector('[role="columnheader"]'));
      if (!head) return;
      const n = Array.prototype.reduce.call(head.children, (a, c) => a + span(c), 0);
      rows.filter((r) => r !== head).forEach((r) => { const k = Array.prototype.reduce.call(r.children, (a, c) => a + (shown(c) ? span(c) : 0), 0); if (k && k !== n) out.headers.push(regionOf(t) + ': table “' + (t.getAttribute('aria-label') || '') + '” ' + n + ' headers, a row of ' + k); });
    });
    // 14. an attribute written twice in one tag
    Array.from(window.__axTwice || []).forEach((x) => out.twice.push(x));
    if (window.__axTwice) window.__axTwice.clear();
    // 15. a name cut short: the stop the keyboard reaches says the first words of a name the page shows whole
    T.forEach((t) => {
      const e = t.el, n = axOf.get(t.ax);
      if (!e || !e.isConnected || !n || /^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName)) return;
      const heard = norm(nameOf(n) || txt(e)), box = e.closest('.pc-namebox, .tile-head, th, label, .row-label');
      if (!box || !heard) return;
      // (what is drawn of the name: its words less the words kept for a reader alone and its buttons)
      const copy = box.cloneNode(true);
      copy.querySelectorAll('button, .info, .sr').forEach((x) => x.parentNode.removeChild(x));
      const seen = norm(copy.textContent);
      if (seen.length > heard.length && seen.indexOf(heard) === 0 && /^\s*\p{L}/u.test(seen.slice(heard.length))) out.cut.push(regionOf(e) + ': heard “' + heard + '”, shown “' + seen.slice(0, 50) + '”');
    });
    // 9. a dialog shown over the window: the keyboard kept in it (no stop outside it); the focus moved into it
    const modal = $$('[aria-modal="true"], dialog[open]').filter((d) => shown(d) && (d.tagName !== 'DIALOG' || d.matches(':modal') || d.getAttribute('aria-modal') === 'true'));
    if (modal.length) {
      const box = modal[modal.length - 1];
      T.forEach((t) => { if (t.el && t.el.isConnected && !box.contains(t.el)) out.modal.push('outside the dialog “' + (box.getAttribute('aria-label') || txt(box).slice(0, 30)) + '”: ' + regionOf(t.el) + ': ' + describe(t.el)); });
      if (!A.focusAtGo || !box.contains(A.focusAtGo)) out.modal.push('the focus not in the dialog when it opened: ' + describe(A.focusAtGo));
      // (a reader's own keys reach what the tree keeps: outside the dialog nothing is to be kept)
      inter.forEach((n) => { const e = elOf(n); if (e && !box.contains(e) && !e.closest('#sayPolite, #sayAlert')) out.modal.push('reachable by a reader outside the dialog: ' + where(n)); });
    }
    // 8. a stop with no ring
    T.forEach((t) => { if (t.visible && !t.ring) out.noring.push((t.el && t.el.isConnected ? regionOf(t.el) + ': ' + describe(t.el) : t.tag)); });
    const stops = T.map((t) => { const n = axOf.get(t.ax); return [n ? n.r : '', n ? nameOf(n).slice(0, 50) : '', t.box, t.el && t.el.isConnected ? regionOf(t.el) : '']; });
    $$('[data-ax]').forEach((e) => e.removeAttribute('data-ax'));
    rest = new Map();
    window.__tabs = []; window.__ax = null;
    const counts = {}; Object.keys(out).forEach((k) => { counts[k] = out[k].length; });
    // (finished: the walk went round, or out of the page, never lost on the way; no stop of it drawn again under it)
    const walk = window.__walkLost ? 'lost' : T.some((t) => t.el && !t.el.isConnected) ? 'drawn under it' : 'done';
    return { counts, found: out, stops, title: document.title, walk };
  };
  return A;
})();
