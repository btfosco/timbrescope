// The window's settings read against the rules for how a row is laid out (docs/ui-rules.md; tests/test_ui_rules_layout.py),
// over the states that tests/rules_walk.js draws. Loaded after it.
//   LAYOUT.judge: for RULES.page, one state. out.forms: {setting: {n: 'segments' | 'pulldown'}} for each number of choices met;
//     out.cards: how many cards were read label left and label on top; out.fields: how many number fields
//   LAYOUT.cards(root, bad, out): the cards drawn now
//   LAYOUT.whole(): the window as it stands: its figures, its folder paths, its labels
window.LAYOUT = (() => {
  const { clean, shown } = RULES;
  const LEFT_FROM = 350, NUMBER_MOST = 200;
  const CARDS = '.panel, .cr-sec, .cr-box, .cr-level', ROWS = '.row, .cr-f';
  const pen = document.createElement('canvas').getContext('2d');
  const wide = (el, text) => { const s = getComputedStyle(el); pen.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily; return pen.measureText(text).width; };
  const box = (e) => e.getBoundingClientRect();
  // the middle of an element's first line of text
  const firstLine = (e) => {
    const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.textContent.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP) }), n = w.nextNode();
    if (!n) return null;
    const r = document.createRange(); r.selectNodeContents(n);
    const q = r.getClientRects()[0];
    return q ? (q.top + q.bottom) / 2 : null;
  };
  // the control of a row, with the label over or beside it
  const controlOf = (row) => Array.prototype.find.call(row.children, (e) => e.matches('select, .segs, .field, .text, textarea, .cr-cfv, .cr-card, .hint, div:not(.row-label)') && e !== row.firstElementChild);
  const figures = (root, say) => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n, seen = 0;
    while ((n = w.nextNode())) {
      const e = n.parentElement;
      if (!/\d/.test(n.textContent) || !e || e.closest('script, style, .sr, #sheet .hookup-dialog') || !shown(e)) continue;
      seen += 1;
      if (!/tabular-nums/.test(getComputedStyle(e).fontVariantNumeric)) say('a figure not in tabular numerals: ' + clean(n.textContent).slice(0, 60));
    }
    root.querySelectorAll('input, select, textarea').forEach((e) => { if (shown(e) && !e.closest('#sheet .hookup-dialog') && !/tabular-nums/.test(getComputedStyle(e).fontVariantNumeric)) say('a field not in tabular numerals: ' + (e.getAttribute('aria-label') || e.id)); });
    return seen;
  };
  const cards = (root, say, out, exempt) => {
    out.cards = out.cards || { left: 0, top: 0 }; out.forms = out.forms || {}; out.fields = out.fields || 0; out.wide = out.wide || {};
    // (every pulldown and every group of segmented buttons, whoever wrote it: the builder's carry data-ck)
    const picks = Array.prototype.filter.call(root.querySelectorAll('select, .segs, .seg, [role="radiogroup"], [role="group"]'), (c) => c.tagName === 'SELECT' || Array.prototype.some.call(c.querySelectorAll('button'), (b) => b.closest('.segs, .seg, [role="radiogroup"], [role="group"]') === c && (b.getAttribute('role') === 'radio' || c.matches('.segs, .seg'))));
    picks.forEach((c) => {
      if (!shown(c)) return;
      const keys = Array.from(new Set([c].concat(Array.from(c.querySelectorAll('button'))).map((e) => e.dataset && (e.dataset.set || e.dataset.cs || e.dataset.cl || e.dataset.cc || e.dataset.creator || e.dataset.act || (e.dataset.part && 'part:' + e.dataset.part))).filter(Boolean)));
      const key = keys.join('+') || 'the pulldown as the card shows it', n = c.tagName === 'SELECT' ? c.options.length : c.querySelectorAll('button:not(.gone)').length, form = c.tagName === 'SELECT' ? 'pulldown' : 'segments';
      (out.forms[key] = out.forms[key] || {})[n] = form;
      if (exempt[key]) return;
      if (c.dataset.ck === undefined) say('a choice made by hand, not by the builder: ' + key);
      // (a setting that a step may override: its first entry takes the project's value, and it is a pulldown whatever their number)
      if (c.tagName === 'SELECT' && c.options[0] && c.options[0].value === '*project') { (out.project = out.project || {})[key] = 1; if (!/^(?:Project · .|Project$|Step \d+ · .)/.test(c.options[0].textContent)) say(key + ': its first entry is not the project’s value'); return; }
      if ((n >= 5) !== (form === 'pulldown')) say(key + ', ' + n + ' choices, is ' + form);
    });
    root.querySelectorAll(CARDS).forEach((p) => {
      if (!shown(p)) return;
      const P = box(p), cs = getComputedStyle(p), left = P.left + parseFloat(cs.paddingLeft) + parseFloat(cs.borderLeftWidth), right = P.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth);
      const inner = right - left, isWide = P.width >= LEFT_FROM - 0.01, name = clean((p.querySelector('.panel-fold b, .cr-h b') || {}).textContent).slice(0, 30) || p.className;
      let any = false;
      p.querySelectorAll(ROWS).forEach((row) => {
        if (!shown(row) || row.closest(CARDS) !== p) return;
        const lab = row.firstElementChild, c = controlOf(row);
        if (!lab || !c || !(lab.matches('.row-label') || row.matches('.cr-f')) || lab.querySelector('input')) return;          // (a row of buttons, a note, a tick with its words: no label beside a control)
        const what = name + ', ' + clean((lab.querySelector('span') || lab).textContent).slice(0, 40), L = box(lab), C = box(c), own = row.closest('.chg-box');
        if (own) return;                                                                          // (the list of changes: no control in it)
        if (!row.dataset.fit) { say(what + ': a row that does not say how much room its control needs'); return; }
        if (C.right > right + 9 || C.left < left - 9) say(what + ': its control runs out of the card');
        const fits = row.dataset.fit !== 'wide' && window.QA.FITS[+row.dataset.fit - 1] <= inner * 0.58 + 0.6;
        // what stands under the control stands in the control's column
        Array.prototype.forEach.call(row.children, (e) => { if (e !== lab && e !== c && shown(e) && Math.abs(box(e).left - C.left) > 1.5) say(what + ': a line under it is not in its column: ' + clean(e.textContent).slice(0, 40)); });
        if (isWide && fits) {
          any = true;
          if (Math.abs(C.left - (left + inner * 0.42)) > 2) say(what + ': its control starts at ' + Math.round(C.left - left) + ' px, not at 42 % of ' + Math.round(inner));
          if (L.right > C.left + 1) say(what + ': its label runs into its control');
          const a = firstLine(lab), first = c.matches('.text, .hint') ? firstLine(c) : C.top + Math.min(C.height, 30) / 2;
          if (a !== null && first !== null && Math.abs(a - first) > 4) say(what + ': its label is ' + Math.round(a - first) + ' px off its control’s first line');
        } else {
          if (L.bottom > C.top + 1) say(what + ': its label is not over its control in ' + Math.round(P.width) + ' px');
          if (Math.abs(L.left - C.left) > 1.5) say(what + ': its label and control do not start together');
          if (isWide) out.wide[row.dataset.fit] = (out.wide[row.dataset.fit] || 0) + 1;
        }
        // its words whole: a label breaks between words, a choice's words stay in its button, a pulldown shows its choice
        const words = lab.querySelector('span') || lab;
        clean(words.textContent).split(' ').forEach((x) => { if (wide(words, x) > box(words).width + 1.5) say(what + ': the word “' + x + '” is broken or cut in its label'); });
        c.querySelectorAll('button').forEach((b) => { if (b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1) say(what + ': the choice “' + clean(b.textContent) + '” does not fit its button'); });
        if (c.matches('.segs') && fits && isWide) c.querySelectorAll('button').forEach((b) => { if (box(b).height > 31) say(what + ': the choice “' + clean(b.textContent) + '” takes two lines beside its label'); });
        if (c.tagName === 'SELECT' && c.selectedOptions[0] && wide(c, clean(c.selectedOptions[0].textContent)) + 26 > C.width + 1) say(what + ': its pulldown is too narrow for “' + clean(c.selectedOptions[0].textContent) + '”');
        // one under the other, never one over the other
        const kids = Array.prototype.filter.call(row.children, (e) => e !== lab && shown(e));
        kids.forEach((e, i) => { if (i && box(e).top < box(kids[i - 1]).bottom - 1) say(what + ': two of its lines overlap'); });
      });
      out.cards[any ? 'left' : 'top'] += 1;
    });
    root.querySelectorAll('input').forEach((e) => {
      const key = e.dataset.set, tok = e.closest('.field.tok');
      if (!shown(e) || (!key && !tok)) return;
      const [g, k] = (key || '').split('.'), f = ((QA.S.schema.groups[g] || {})[k]) || {}, fld = e.closest('.field'), u = e.dataset.unit;
      if (u) {
        // the unit: words in the box, after the figure, never a part of what is typed, heard with the field
        const s = Array.prototype.find.call(fld.children, (x) => x.tagName === 'SPAN');
        if (!s || !clean(s.textContent) || !(box(s).left >= box(e).right - 1 && box(s).right <= box(fld).right)) say(key + ': its unit is not in its box, after the figure');
        else {
          // (once: with the name where the name has it, else after it)
          const u1 = clean(s.textContent), named = (' ' + (e.getAttribute('aria-label') || '').replace(/[(),]/g, ' ') + ' ').indexOf(' ' + u1 + ' ') >= 0, by = (e.getAttribute('aria-describedby') || '').split(' ').indexOf(s.id) >= 0;
          if (named === by) say(key + ': its unit is ' + (by ? 'heard twice' : 'not heard with it'));
        }
        if (/[A-Za-z°Ω%]$/.test(e.value.trim()) && f.type === 'number') say(key + ': a unit in what is typed: ' + e.value);
      }
      if (f.type !== 'number' && !tok) return;
      out.fields += 1;
      if (box(fld).width > NUMBER_MOST + 0.5) say((key || 'a value worked out') + ': a number’s field ' + Math.round(box(fld).width) + ' px wide');
      if (e.scrollWidth > e.clientWidth + 1 || (!e.value && e.placeholder && wide(e, e.placeholder) > e.clientWidth + 1)) say((key || 'a value worked out') + ': cut in its field: ' + (e.value || e.placeholder));
    });
  };
  const judge = (pg, S, at, exempt, out, creator) => {
    const say = (what) => { const t = pg + ', ' + at + ': ' + what; if (out.bad.length < 60 && out.bad.indexOf(t) < 0) out.bad.push(t); };
    const P = RULES.draw(pg, S, true, creator);
    cards(P, say, out, exempt);
    figures(P, say);
    controlsOf(P).forEach((k) => { out.rows[k] = 1; });
  };
  const controlsOf = (P) => Array.from(P.querySelectorAll('[data-set]')).map((e) => e.dataset.set);
  // A folder path: from the root or the home folder, two names deep. (An address of a page, "http://…/api/v1", is none.)
  const PATH = /(?:^|[\s(“"'])(?:~|\/(?:Users|private|var|tmp|Volumes|Applications|Library|home))\/[^\s]/;
  const whole = () => {
    const bad = [], say = (x) => { if (bad.indexOf(x) < 0) bad.push(x); };
    const n = figures(document.getElementById('app'), say), w = document.createTreeWalker(document.getElementById('app'), NodeFilter.SHOW_TEXT);
    let t;
    while ((t = w.nextNode())) { const e = t.parentElement; if (e && shown(e) && !e.closest('#guide, #infoPop') && PATH.test(t.textContent)) say('a folder path in the window: ' + clean(t.textContent).slice(0, 90)); }
    document.querySelectorAll('#main .row-label, #creator .cr-f > span:first-child, #main button, #creator button, #main summary, #main h1, #main h2, #main .panel-head b').forEach((e) => { if (shown(e) && /(?:…|\.\.\.)$/.test(clean(e.textContent)) && !e.closest('.film, .fcard')) say('a label that ends in “…”: ' + clean(e.textContent).slice(-60)); });
    return { bad, figures: n };
  };
  return { judge, cards, whole };
})(); true
