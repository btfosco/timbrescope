// The window's settings read against the rules for the text under a control (tests/test_ui_rules_text.py): each page's
// settings drawn by the window's own code, over the settings each choice and a set of values of each control gives, put
// where the page shows them and read as they are laid out. Nothing is sent to the app: the settings are the walk's own.
//   RULES.page(pg, contexts, exempt) -> {states, bad: [...], rows: {key: 1}, seen: {why, fact, warn, bad}}
//   RULES.infos(sel, exempt) -> what each (i) of a part of the window opens and gives back
window.RULES = (() => {
  const clean = (t) => String(t || '').replace(/\s+/g, ' ').trim(), clone = (x) => JSON.parse(JSON.stringify(x));
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const KINDS = ['expl', 'fact', 'warn', 'bad'], SIGN = { warn: '⚠', bad: '✗' };
  const kindOf = (h) => KINDS.filter((k) => h.classList.contains(k));
  // (nothing asked of the app while the walk draws: the windows' costs stay "being worked out")
  const get0 = QA.get;
  QA.get = (u, o) => (/\/windows\?/.test(u) ? new Promise(() => {}) : get0(u, o));
  // a step of the sequence editor as the editor gives it to its cards (app/ui/js/creator.js, C.ctx), over the settings S: what
  // differs from the default, or of the project's from the project, is what the step states
  const listed = (which, g, k) => ((((QA.S.schema || {}).steps || {})[which] || {})[g] || []).indexOf(k) >= 0;
  const never = (g, k) => listed('notInSteps', g, k);
  let project = null;                                                        // (the project's own settings, while a page is walked)
  const stepOf = (pg, S) => {
    const P = project || S, dac = QA.isDigital(S), mine = (g, k) => listed('projectOwn', g, k) && (g === pg || (g === 'dac' && dac)), def = (g, k) => ((QA.S.schema.groups[g] || {})[k] || {}).default;
    const states = (g, k) => String(S[g][k]) !== String(mine(g, k) ? P[g][k] : def(g, k));
    return { step: 0, own: {}, S, levelWords: '', dac: dac && pg !== 'dac', fixed: never, tag: () => null, token: () => null, err: () => null, canFollow: () => '', sideOf: () => null,
      project: (g, k) => (mine(g, k) && !never(g, k) ? { v: P[g][k], by: null, stated: states(g, k), none: false, typing: false } : null),
      mark: (g, k) => (!states(g, k) ? null : mine(g, k) ? { kind: 'project' } : { kind: 'default', def: def(g, k) }) };
  };
  // the page's settings drawn over S, in their own place in the window
  const draw = (pg, S, why, creator) => {
    const keep = [QA.settings, QA.S.ui.folded, QA.S.server.settings, QA.S.ui.why], P = creator || document.getElementById('panels');
    QA.S.ui.folded = {}; QA.S.ui.why = why; QA.settings = () => S; QA.S.server.settings = S;
    try {
      P.innerHTML = creator ? QA.panels(pg, { creator: stepOf(pg, S) }) : QA.panels(pg);
      P.querySelectorAll('details').forEach((d) => { d.open = true; });
    } finally { [QA.settings, QA.S.ui.folded, QA.S.server.settings, QA.S.ui.why] = keep; }
    return P;
  };
  // the control a row holds: its setting, its choices, a field's value
  const controls = (P) => {
    const out = [];
    P.querySelectorAll('.row, .row-in').forEach((r) => {
      const own = (e) => e.closest('.row, .row-in') === r, c = Array.prototype.filter.call(r.querySelectorAll('[data-set]'), own);
      if (!c.length) return;
      const keys = c.map((e) => e.dataset.set).filter((k, i, a) => a.indexOf(k) === i);
      const o = { key: keys.join('+'), row: r, picks: [] };
      c.forEach((e) => {
        if (e.disabled) return;
        if (e.tagName === 'BUTTON') o.picks.push(e.dataset.patch && e.dataset.patch !== '{}' ? JSON.parse(e.dataset.patch) : [e.dataset.set, e.dataset.v]);
        else if (e.tagName === 'SELECT') Array.prototype.forEach.call(e.options, (x) => { if (!x.disabled && x.value.charAt(0) !== '*') o.picks.push([e.dataset.set, x.value]); });
        else {
          const [g, k] = e.dataset.set.split('.'), f = ((QA.S.schema.groups[g] || {})[k]) || {};
          if (f.type === 'number') [f.min, f.max, f.default, 0, 5, -10, 12, 1000].forEach((v) => { if (typeof v === 'number' && (f.min === undefined || v >= f.min) && (f.max === undefined || v <= f.max)) o.picks.push([e.dataset.set, v]); });
          else ['', '1k, x', '20, 100, 1k', 'Typed words'].forEach((v) => o.picks.push([e.dataset.set, v]));
        }
      });
      out.push(o);
    });
    return out;
  };
  const put = (S, p) => {
    if (!Array.isArray(p)) { Object.keys(p).forEach((g) => Object.assign(S[g], p[g])); return S; }
    const [g, k] = p[0].split('.'), f = ((QA.S.schema.groups[g] || {})[k]) || {}, ch = (f.choices || []).find((c) => String(c) === String(p[1]));
    let v = p[1];
    if (ch !== undefined) v = ch; else if (f.type === 'number' && typeof v === 'string' && v !== '') v = +v; else if (f.type === 'bool') v = v === true || v === 'true'; else if (v === 'null') v = null;
    S[g][k] = v;
    return S;
  };
  // every line under a control that says a fact, warns or refuses, as shown
  // (a window's costs and what they mean, folded under Window until asked for, are a note of their own)
  const LINES = ['.row > .hint', '.row-in > .hint'], all = (more) => LINES.map((s) => s + (more || '')).join(', ');
  const facts = (P) => Array.prototype.filter.call(P.querySelectorAll(all(':not(.expl)')), shown).map((h) => clean(h.textContent));
  // one state judged with the descriptions on, then off
  const judge = (pg, S, at, exempt, out, creator) => {
    const say = (what) => { const t = pg + ', ' + at + ': ' + what; if (out.bad.length < 60 && out.bad.indexOf(t) < 0) out.bad.push(t); };
    let P = draw(pg, S, true, creator);
    const on = facts(P);
    P.querySelectorAll(all()).forEach((h) => {
      if (!shown(h)) return;
      const k = kindOf(h), t = clean(h.textContent);
      if (k.length !== 1) { say('a line of no one kind: ' + t); return; }
      out.seen[k[0]] = (out.seen[k[0]] || 0) + 1;
      if (k[0] === 'expl' && t.length > 60) say('an explanation of ' + t.length + ' characters: ' + t);
      if (SIGN[k[0]] && t.indexOf(SIGN[k[0]] + ' ') !== 0) say('a ' + k[0] + ' without its sign: ' + t);
      if (h.querySelector('details')) say('folded away: ' + t);
      const cs = getComputedStyle(h);
      if (/…$/.test(t) || cs.textOverflow === 'ellipsis' || cs.webkitLineClamp !== 'none' || h.scrollWidth > h.clientWidth + 1 || h.scrollHeight > h.clientHeight + 1) say('cut: ' + t);
    });
    P.querySelectorAll('.panel:not(.folded)').forEach((p) => {
      const s = p.querySelector(':scope > .card-say');
      if (!s || !clean(s.textContent)) say('a card with no sentence: ' + clean((p.querySelector('.panel-fold b') || p).textContent).slice(0, 40));
    });
    controls(P).forEach((c) => {
      out.rows[c.key] = 1;
      const i = c.row.querySelector('.info[data-topic]');
      if (!exempt[c.key] && !(i && i.closest('.row, .row-in') === c.row && i.tabIndex >= 0 && !i.disabled)) say('no (i) on ' + c.key);
      if (!exempt[c.key] && !c.row.querySelector(':scope > .hint.expl')) say('no explanation under ' + c.key);
      // each line is named by the control it stands under
      const ids = {};
      c.row.querySelectorAll('[aria-describedby]').forEach((e) => e.getAttribute('aria-describedby').split(' ').forEach((x) => { ids[x] = 1; }));
      c.row.querySelectorAll(':scope > .hint').forEach((h) => { if (!h.id || !ids[h.id]) say('a line no control names: ' + clean(h.textContent)); });
    });
    P = draw(pg, S, false, creator);
    if (Array.prototype.some.call(P.querySelectorAll('.hint.expl, .card-say'), shown)) say('an explanation with Show descriptions off');
    const off = facts(P);
    if (JSON.stringify(on) !== JSON.stringify(off)) say('facts and warnings differ with the descriptions off: ' + on.filter((x) => off.indexOf(x) < 0).concat(off.filter((x) => on.indexOf(x) < 0)).join(' | ').slice(0, 200));
  };
  // (with: what judges each state, this file's rules or the layout's, tests/rules_layout.js; picks: false for the contexts alone)
  const page = (pg, contexts, exempt, creator, judgeWith, picks) => {
    const out = { states: 0, bad: [], rows: {}, seen: {} }, view = QA.S.server.view.page, seen = {};
    const real = clone(QA.S.server.settings);
    QA.S.server.view.page = creator ? view : pg;
    try {
      contexts.forEach(([name, patch]) => {
        const B = put(clone(real), patch), queue = [[B, name]];
        project = B;
        draw(pg, B, true, creator);
        if (picks !== false) controls(creator || document.getElementById('panels')).forEach((c) => c.picks.forEach((p) => queue.push([put(clone(B), p), name + ', ' + (Array.isArray(p) ? p.join(' = ') : JSON.stringify(p))])));
        queue.forEach(([S, at]) => {
          // (a state whose lines and rows were seen already is not read again)
          const sig = draw(pg, S, true, creator).textContent.replace(/[−+]?\d[\d.,]*/g, '#');
          if (seen[sig]) return;
          seen[sig] = 1; out.states += 1;
          (judgeWith || judge)(pg, S, at, exempt, out, creator);
        });
      });
    } finally { QA.S.server.view.page = view; project = null; }
    return out;
  };
  // every (i) of a part of the window, one after the other: opened as the keyboard opens it, and closed by Escape
  const infos = (sel) => {
    const bad = [], names = [], W = document.documentElement.clientWidth, H = window.innerHeight;
    document.querySelectorAll(sel + ' details').forEach((d) => { d.open = true; });
    const list = Array.prototype.filter.call(document.querySelectorAll(sel + ' .info[data-topic]'), shown);
    list.forEach((b) => {
      b.scrollIntoView({ block: 'nearest' });
      QA.lastPointer = 0;
      b.focus(); b.click();
      const p = document.getElementById('infoPop'), name = clean((p.querySelector('.pop-name') || {}).textContent), say = (w) => bad.push((b.dataset.for || b.dataset.topic) + ': ' + w);
      if (!shown(p)) { say('opened nothing'); return; }
      names.push(name);
      const r = p.getBoundingClientRect(), row = b.closest('.row, .row-in'), q = row && row.getBoundingClientRect();
      if (!name) say('has no name');
      if (!clean((p.querySelector('.pop-body') || {}).textContent)) say('says nothing');
      if (!p.querySelector('[data-act="pop-more"]')) say('has no More');
      if (r.left < 0 || r.top < 0 || r.right > W || r.bottom > H) say('runs past the window');
      if (q && q.width < 560 && r.left < q.right - 1 && r.right > q.left + 1 && r.top < q.bottom - 1 && r.bottom > q.top + 1 && (q.left > r.width + 16 || W - q.right > r.width + 16)) say('lies over its control');
      if (document.activeElement !== p) say('left the keyboard outside');
      if (b.getAttribute('aria-expanded') !== 'true' || b.getAttribute('aria-controls') !== 'infoPop') say('its (i) does not say it is open');
      document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
      if (shown(p)) say('stayed after Escape');
      if (document.activeElement !== b) say('did not give the keyboard back');
      if (b.getAttribute('aria-expanded') !== 'false') say('its (i) still says it is open');
    });
    return { n: list.length, bad, names };
  };
  return { page, infos, clone, draw, clean, shown };
})(); true
