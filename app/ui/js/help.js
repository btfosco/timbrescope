'use strict';
// The guide down the right: the topic asked for with an (i), the Explain list, and the page's own guide with the hookup.
(() => {
  const QA = window.QA, esc = QA.esc;

  // The hookup in the guide: the drawing the hookup sheet shows (QA.hookupDraw, from the app's own description of the
  // hookup to be confirmed), and a few words on what it doesn't say. A DAC fed codes [design 12.3]: its outputs to the
  // analyzer's inputs, the analyzer's outputs apart with nothing on them.
  function dacNote(S) {
    const d = S.dac || {}, w = QA.wiring(S.path), dacBal = d.output === 'Balanced';
    // an unbalanced DAC into balanced inputs: its signal on IN+ and its return (the shield) on IN−, never IN− left open
    return 'The DAC’s outputs go to the analyzer’s inputs, ' + (!w.balIn ? 'each on IN+ with a 50 Ω terminator on IN−. '
      : dacBal ? 'each across IN+ and IN−. ' : 'each signal on IN+ and its return (the shield) on IN−. ')
      + 'Nothing else is on the DAC’s outputs: no amplifier, loudspeakers or headphones (only the analyzer’s inputs). The analyzer’s outputs stay unconnected: it plays nothing in a DAC measurement.';
  }

  // Noise & hum's sentence, from the very setting its drawing is made from (noise.input): one short or one resistor
  // across a balanced input's two legs, the generator left on and silent, or the input not stated
  function noiseNote(S) {
    const N = S.noise || {}, bal = QA.wiring(S.path).bal;
    if (N.input === 'Shorted') return 'For this reading the device’s inputs are shorted: ' + (bal ? 'one short across each input’s + and − legs' : 'each input’s centre to its shell') + ', with the analyzer’s outputs off them.';
    if (N.input === 'Terminated') return 'For this reading the device’s inputs are terminated: one ' + QA.ohms(+N.inputOhms || 600) + ' resistor ' + (bal ? 'across each input’s + and − legs' : 'from each input’s centre to its shell') + ', with the analyzer’s outputs off them.';
    if (N.input === 'Generator, silent') return 'For this reading the analyzer’s outputs stay on the device’s inputs, playing nothing (100 Ω a leg).';
    return 'How the device’s inputs are closed for this reading is not stated (Input termination, under Noise & hum): the analyzer’s outputs stay silent, the inputs are left as you leave them, and the result says it was not stated.';
  }

  function hookupBoxes(page) {
    const S = QA.settings(), w = QA.wiring(S.path), s = S.session, hk = (QA.S.server && QA.S.server.hookup) || {};
    if (QA.dacRun(page, S)) {
      if (!hk.dac) return `<p class="hint warn">${esc('No digital source: choose Audio device or File playback under Signal source, and the DAC’s hookup is drawn here.')}</p>`;
      return QA.hookupDraw(hk.drawing) + `<p>${esc(dacNote(S))}</p>`;
    }
    const none = s.dut === 'none';
    // Noise & hum's own wiring where there is a device: the device's input as that reading has it (noise.input)
    const drawn = page === 'noise' && hk.drawings && hk.drawings.noise ? hk.drawings.noise : hk.drawing;
    const note = page === 'noise' && !none ? noiseNote(S) + ' Terminate any unused analyzer input pair on both legs.'
      : none ? (w.bal ? 'OUT+ and OUT− carry the signal 180° apart. ' : '') + 'This project is a loopback, cables only: '
        + (drawn && drawn.notDrawn ? 'cabled as the words above say.' : (w.bal ? 'each output leg that plays to the input leg of the same name' : 'each output that plays, OUT+, to the IN+ of its own channel, the cable’s shell its return')
          + (w.balIn ? '' : ', a 50 Ω terminator on IN−') + '; terminate any unused input pair on both legs.')
      : (w.bal ? 'OUT+ and OUT− carry the signal 180° apart; XLR: + to pin 2, − to pin 3, shells to pin 1. ' : 'OUT− stays open. ')
        + (w.balIn ? 'Each input pair goes across one of the device’s outputs: hot (+) to IN+, cold (−, or return if unbalanced) to IN−, with no terminators on connected inputs. ' : 'Each input takes the device’s output on IN+ (hot to the centre pin, common to the shell), with a 50 Ω terminator on IN−. ')
        + 'Both inputs are measured; terminate any unused input pair on both legs.';
    // a page the analyzer plays, with a DAC as the source: the hookup confirmed now is the DAC's, which this page
    // doesn't use, so nothing is drawn, and that is said
    const why = hk.dac ? `<p class="hint">${esc('No drawing here: the hookup in force is the DAC’s, and this page plays from the analyzer’s outputs. Choose Generator under Signal source to have its hookup drawn.')}</p>` : '';
    return (hk.dac ? why : QA.hookupDraw(drawn)) + `<p>${esc(note)}</p>`;
  }

  // A topic whole: its paragraphs, its steps or its table, then what it says of each setting that has a paragraph of its own
  // (settings: one topic may serve several), under the setting's name; a paragraph that several settings share is said once.
  // What to know before a setting is changed (risks: what it can do to the device or to a reading) stands first of those
  const topicBody = (T) => {
    const S = (QA.S.schema || {}).groups || {}, by = [];
    [T.risks || {}, T.settings || {}].forEach((own) => Object.keys(own).forEach((gk) => {
      const [g, k] = gk.split('.'), name = k ? ((S[g] || {})[k] || {}).label || '' : gk === 'card' ? '' : gk, have = by.find((x) => x.text === own[gk]);
      if (have) { if (name && have.names.indexOf(name) < 0) have.names.push(name); } else by.push({ names: name ? [name] : [], text: own[gk] });
    }));
    return (T.paras || []).map((p) => `<p>${esc(p)}</p>`).join('') + listed(T)
      + by.map((x) => `<p>${x.names.length ? `<b>${esc(x.names.join(', '))}:</b> ` : ''}${esc(x.text)}</p>`).join('');
  };
  const listed = (T) => (T.items ? `<ol class="steps-list">${T.items.map((s, i) => `<li><span class="n">${i + 1}</span><span>${esc(s)}</span></li>`).join('')}</ol>` : '')
      + (T.table ? `<div class="hb-table${T.table[0].length === 2 ? ' two' : ''}">${T.table.map((r, i) => `<div class="hb-row${i ? '' : ' head'}">${r.map((c) => `<span>${esc(c)}</span>`).join('')}</div>`).join('')}</div>` : '');
  // On the hookup sheet, which stays as it was: its first paragraph, and the rest of its paragraphs folded under it
  const sheetBody = (key, T) => {
    const paras = T.paras || [], rest = paras.slice(1).map((p) => `<p>${esc(p)}</p>`).join('') + listed(T);
    return (paras.length ? `<p>${esc(paras[0])}</p>` : '') + (rest ? QA.fold('topic:' + key, 'More in the Guide', rest, 'hint-fold') : '');
  };
  // A topic of the guide, as the guide shows it: opened by More in an (i)'s popover, a search result or a link of the Guide
  QA.topicBox = (key) => {
    const T = QA.S.help.topics[key];
    if (!T) return '';
    const body = QA.S.ui.topicIn === 'sheet' ? sheetBody(key, T) : topicBody(T);
    // (a region named by its title, which a screen reader is taken to when an (i) is pressed from the keyboard)
    return `<div class="topic" id="topicBox" role="region" aria-label="${esc(T.title)}" tabindex="-1"><div style="display: flex; align-items: flex-start; gap: 8px"><span class="tt grow">${esc(T.title)}</span><button type="button" class="info" data-act="topic-close" aria-label="${esc('Close, ' + T.title)}" title="Close">✕</button></div>${body}</div>`;
  };

  // -- the popover of an (i) ------------------------------------------------------------------------------------------------
  // One box (index.html #infoPop, outside every part of the window that is drawn again), beside the (i) that opened it: by a
  // click, Enter or Space, or 300 ms under the pointer. It holds the name of the thing, its explanation (the list of names'), what
  // to know before it is changed (the topic's `risks`: whole, and before anything else of the topic), a line for each choice
  // where the choices need one, else the topic's paragraph about it, and More: the topic whole, in the Guide, or in this box
  // while a dialog covers the Guide. Esc, a second click on the (i) or a click elsewhere closes it. The hookup sheet, a safety
  // check, has none: its (i)s open their topic in the sheet itself (main.js), and a dialog that opens closes it.
  const HOVER_MS = 300, LEAVE_MS = 200, PARA_MOST = 420;
  let pop = null, hoverT = 0, leaveT = 0;
  const box = () => document.getElementById('infoPop');
  const IN_DIALOG = '#sheet, #creator';
  // the (i) the popover belongs to, found again after each draw by what it is of
  const anchor = () => {
    if (!pop) return null;
    if (pop.at && pop.at.isConnected) return pop.at;
    const k = pop.key, R = k && ((k.region && document.getElementById(k.region)) || document);
    const all = R ? Array.prototype.slice.call(R.querySelectorAll(k.sel)) : [];
    pop.at = all.length === k.of ? all[k.nth] : all.length === 1 ? all[0] : null;
    return pop.at;
  };
  // a long paragraph to the end of a sentence; the whole of it is under More
  const opening = (t) => {
    const s = String(t || '');
    if (s.length <= PARA_MOST) return s;
    const ends = []; const rx = /[.!?](?=\s+[A-Z“0-9±−])/g; let x;
    while ((x = rx.exec(s))) ends.push(x.index + 1);
    const at = ends.filter((i) => i <= PARA_MOST).pop() || ends[0];
    return at ? s.slice(0, at) : s;
  };
  // the choices of the control beside the (i), as it draws them, that have a line: [name, line]; and whether most have one
  const choiceLines = (b, key) => {
    const row = b.closest('.row, .row-in'), own = row && row.querySelector('[data-lines]'), L = (QA.terms.lines || {})[own ? own.dataset.lines : key];
    if (!L || !row) return { rows: [], most: false };
    const opts = Array.prototype.map.call(row.querySelectorAll('select[data-set] option, .segs button[data-v], .segs button[data-off]'), (o) => {
      const v = o.tagName === 'OPTION' ? o.value : o.dataset.off !== undefined ? o.dataset.off : o.dataset.v;
      const of = o.tagName === 'OPTION' ? key : o.dataset.set || key;
      return { v, of, name: String(o.textContent).split(' · ')[0].replace(/ \(recommended\)$/, '').trim() };
    });
    const rows = [];
    let rest = false;
    opts.forEach((o) => {
      const l = (own ? L : (QA.terms.lines || {})[o.of] || L).lines;
      if (l[o.v]) rows.push([o.name, l[o.v]]); else if (l['*'] && !rest) { rest = true; rows.push([L.rest || o.name, l['*']]); }
    });
    return { rows, most: rest || rows.length * 2 >= opts.length };
  };
  const popHtml = (b) => {
    const topic = b.dataset.topic, T = (QA.S.help.topics || {})[topic] || null, key = b.dataset.for || '', [g, k] = key.split('.');
    const name = b.dataset.name || (T ? T.title : String(b.getAttribute('aria-label') || '').replace(/^About /, ''));
    const why = b.dataset.card ? QA.cardSay(name, topic) : key ? QA.termHint(g, k) : '';
    const risk = T ? (T.risks || {})[key || (b.dataset.card ? 'card' : name)] || '' : '';
    if (pop.full && T) return `<div class="pop-name" id="infoPopName">${esc(name)}</div><div class="pop-body" id="infoPopBody">${why ? `<p>${esc(why)}</p>` : ''}${topicBody(T)}</div>`;
    const ch = key ? choiceLines(b, key) : { rows: [], most: false }, para = T ? (T.settings || {})[key] || (T.paras || [])[0] || '' : '';
    return `<div class="pop-name" id="infoPopName">${esc(name)}</div><div class="pop-body" id="infoPopBody">${why ? `<p>${esc(why)}</p>` : ''}${risk ? `<p class="pop-risk">${QA.keepUnits(esc(risk))}</p>` : ''}`
      + (ch.most || !para ? '' : `<p>${QA.keepUnits(esc(opening(para)))}</p>`)
      + (ch.rows.length ? `<dl class="pop-choices">${ch.rows.map((r) => `<div><dt>${esc(r[0])}</dt><dd>${esc(r[1])}</dd></div>`).join('')}</dl>` : '') + '</div>'
      + (T ? `<button type="button" class="linkish pop-more" data-act="pop-more" aria-label="${esc('More about ' + QA.lowerFirst(name))}">More</button>` : '');
  };
  // Beside what the (i) explains, the row, the card's head or the result it stands in, on whichever side has the room; under
  // or over it where neither side has; never past the window's edge
  const place = () => {
    const el = box(), a = anchor();
    if (!el || !a) return;
    const W = document.documentElement.clientWidth, H = window.innerHeight, r = a.getBoundingClientRect();
    const of = a.closest('.row, .row-in, .panel-head, .tile, .pc'), q = of ? of.getBoundingClientRect() : r;
    const card = a.closest('.panel-head') && a.closest('.panel') ? a.closest('.panel').getBoundingClientRect() : q;
    const b = { left: card.left, right: card.right, top: q.top, bottom: q.bottom };
    el.style.maxHeight = '';
    const w = el.offsetWidth, h = el.offsetHeight, GAP = 8, E = 8;
    const x = Math.max(E, Math.min(W - w - E, r.left - 12)), y = Math.max(E, Math.min(H - h - E, r.top - 12));
    const side = { right: [b.right + GAP, y, b.right + GAP + w <= W - E], left: [b.left - GAP - w, y, b.left - GAP - w >= E],
      under: [x, b.bottom + GAP, b.bottom + GAP + h <= H - E], over: [x, b.top - GAP - h, b.top - GAP - h >= E] };
    const order = b.right - b.left > 560 ? ['under', 'over', 'right', 'left'] : ['right', 'left', 'under', 'over'];
    let at = order.map((s) => side[s]).find((s) => s[2]);
    if (!at) {                                               // (no side holds it whole: the taller one, scrolling in itself)
      const down = H - E - b.bottom - GAP >= b.top - GAP - E;
      el.style.maxHeight = Math.max(120, down ? H - E - b.bottom - GAP : b.top - GAP - E) + 'px';
      at = down ? [x, b.bottom + GAP] : [x, Math.max(E, b.top - GAP - el.offsetHeight)];
    }
    el.style.left = Math.round(at[0]) + 'px';
    el.style.top = Math.round(at[1]) + 'px';
  };
  // whether the (i) is in view in every box that scrolls it
  const inView = (a) => {
    const r = a.getBoundingClientRect();
    if (!r.width) return false;
    for (let x = a.parentElement; x && x !== document.body; x = x.parentElement) {
      const o = getComputedStyle(x);
      if (!/auto|scroll|hidden/.test(o.overflowY + o.overflowX)) continue;
      const q = x.getBoundingClientRect();
      if (r.bottom <= q.top || r.top >= q.bottom || r.right <= q.left || r.left >= q.right) return false;
    }
    return true;
  };
  // the hookup sheet's (i)s, and any (i) under a dialog that stands over it: never a popover
  const NO_POP = '.hookup-dialog';
  const under = (b) => { const box_ = QA.modalBox ? QA.modalBox() : null; return !!b.closest(NO_POP) || !!(box_ && !box_.contains(b)); };
  QA.popOpen = () => (pop ? { topic: pop.topic, how: pop.how } : null);
  QA.openPop = (b, how) => {
    const el = box();
    if (!el || !b || under(b)) return;
    QA.closePop(false);
    pop = { at: b, key: QA.focusKey(b), topic: b.dataset.topic, how, full: false };
    el.innerHTML = popHtml(b);
    el.classList.remove('hidden');
    el.scrollTop = 0;
    QA.popSync();
    if (how === 'key') el.focus({ preventScroll: true });
  };
  // closed; the keyboard back on the (i) where it was in the popover or nowhere
  QA.closePop = (back) => {
    clearTimeout(hoverT); clearTimeout(leaveT);
    if (!pop) return false;
    const el = box(), a = anchor(), at = document.activeElement, here = !at || at === document.body || (el && el.contains(at));
    pop = null;
    if (a) a.setAttribute('aria-expanded', 'false');
    if (back && here && a) a.focus({ preventScroll: true });
    if (el) { el.classList.add('hidden'); el.innerHTML = ''; }
    return true;
  };
  // after each draw, and as something scrolls: the popover follows its (i), and closes with it, or as a dialog opens over it
  QA.popSync = () => {
    if (!pop) return;
    const a = anchor();
    if (!a || under(a) || !inView(a)) { QA.closePop(false); return; }
    a.setAttribute('aria-expanded', 'true');
    place();
  };
  // an (i) clicked, or pressed from the keyboard: opens; again: closes (one the pointer had opened stays, now until it is closed)
  QA.pressInfo = (b, keys) => {
    if (pop && anchor() === b) {
      if (pop.how !== 'hover') { QA.closePop(true); return; }
      pop.how = keys ? 'key' : 'click';
      if (keys) box().focus({ preventScroll: true });
      return;
    }
    QA.openPop(b, keys ? 'key' : 'click');
  };
  // More: the topic whole, in the Guide; in this box while a dialog stands over the Guide
  QA.popMore = (keys) => {
    const b = anchor();
    if (!b) return;
    if (b.closest(IN_DIALOG)) { pop.full = true; box().innerHTML = popHtml(b); box().scrollTop = 0; place(); box().focus({ preventScroll: true }); return; }
    const topic = pop.topic, same = Array.prototype.filter.call(document.querySelectorAll('[data-topic]'), (x) => x.dataset.topic === topic && !x.closest('.topic'));
    QA.S.ui.topicFrom = { topic, i: same.indexOf(b) };
    QA.closePop(false);
    QA.openTopic(topic);
    if (keys) { QA.renderNow(); const t = document.getElementById('topicBox'); if (t) t.focus({ preventScroll: true }); }
  };
  // The keyboard in the popover: Esc closes it; Tab goes from it to More, and past either end back to the (i), which it follows;
  // Enter on the box itself presses nothing (never the main button of a dialog under it)
  QA.popKey = (e) => {
    const el = box();
    if (!pop || !el) return false;
    if (e.key === 'Escape') { QA.closePop(true); return true; }
    const at = document.activeElement;
    if (!el.contains(at)) return false;
    if (e.key === 'Tab') {
      const more = el.querySelector('button');
      if (!e.shiftKey && at === el && more) { more.focus(); return true; }
      const a = anchor();
      QA.closePop(true);
      return !!(e.shiftKey && a);
    }
    return at === el && (e.key === 'Enter' || e.key === ' ');
  };
  if (typeof document !== 'undefined' && document.addEventListener) {
    const infoOf = (e) => { const b = e.target && e.target.closest ? e.target.closest('.info[data-topic]') : null; return b && !b.closest(NO_POP) ? b : null; };
    const inPop = (x) => !!(x && x.closest && x.closest('#infoPop'));
    document.addEventListener('mouseover', (e) => {
      const b = infoOf(e);
      if (b || inPop(e.target)) clearTimeout(leaveT);
      if (!b || (pop && (pop.how !== 'hover' || anchor() === b))) return;
      clearTimeout(hoverT);
      hoverT = setTimeout(() => { if (b.isConnected && !(pop && pop.how !== 'hover')) QA.openPop(b, 'hover'); }, HOVER_MS);
    });
    document.addEventListener('mouseout', (e) => {
      const to = e.relatedTarget, b = infoOf(e);
      if (b && !(to && b.contains(to))) clearTimeout(hoverT);
      if (!pop || pop.how !== 'hover' || !(b || inPop(e.target))) return;
      if (inPop(to) || (to && anchor() && anchor().contains(to))) return;
      clearTimeout(leaveT);
      leaveT = setTimeout(() => { if (pop && pop.how === 'hover') QA.closePop(false); }, LEAVE_MS);
    });
    // a click anywhere else closes it
    ['mousedown', 'click'].forEach((ev) => document.addEventListener(ev, (e) => { if (pop && !inPop(e.target) && !(infoOf(e) && infoOf(e) === anchor())) QA.closePop(false); }, true));
    document.addEventListener('scroll', (e) => { if (pop && !inPop(e.target)) QA.popSync(); }, true);
    if (window.addEventListener) window.addEventListener('resize', () => QA.popSync());
  }

  // Every topic's title and words as the search reads them, and the topics in the order of their titles: made once for the
  // topics loaded
  let index = null;
  const guideIndex = () => {
    const T = QA.S.help.topics;
    if (index && index.of === T) return index;
    const all = (o) => Object.keys(o || {}).map((s) => o[s]).join(' '), keys = Object.keys(T);
    const low = {}, text = {};
    keys.forEach((k) => { const t = T[k]; low[k] = t.title.toLowerCase(); text[k] = ((t.paras || []).join(' ') + ' ' + (t.items || []).join(' ') + ' ' + (t.table || []).map((r) => r.join(' ')).join(' ') + ' ' + all(t.risks) + ' ' + all(t.settings)).toLowerCase(); });
    return (index = { of: T, keys, low, text, sorted: keys.slice().sort((a, b) => T[a].title.localeCompare(T[b].title)) });
  };
  // Of the topics behind one line of the list, the one that an (i) of the page on show opens; the first where the page has none.
  // Only an (i) that is displayed counts: the sequence editor's markup stays in the page, hidden, once it is closed
  QA.topicHere = (keys) => {
    const on = Array.prototype.filter.call(document.querySelectorAll('.info[data-topic]'), (b) => !b.closest('#guide') && b.getClientRects().length > 0).map((b) => b.dataset.topic);
    return keys.find((k) => on.indexOf(k) >= 0) || keys[0];
  };

  QA.guide = () => {
    const H = QA.S.help, page = QA.page(), parts = [], ui = QA.S.ui;
    // Search every topic, or browse them all by title
    const q = (ui.guideFind || '').trim().toLowerCase();
    parts.push(`<div class="guide-find"><input id="guideFind" data-live type="search" value="${esc(ui.guideFind || '')}" placeholder="Search the Guide" aria-label="Search the Guide" autocomplete="off" spellcheck="false"><button type="button" class="tool${ui.guideAll && !q ? ' on' : ''}" data-act="guide-all" aria-pressed="${!!ui.guideAll && !q}" title="Lists every topic by its title">All topics</button></div>`);
    if (q || ui.guideAll) {
      const I = guideIndex();
      const found = q ? I.keys.filter((k) => I.low[k].indexOf(q) >= 0).concat(I.keys.filter((k) => I.low[k].indexOf(q) < 0 && I.text[k].indexOf(q) >= 0)) : I.sorted;
      // (topics of one title are one line; the heading counts the lines, and every one of them is in the list)
      const same = {};
      found.forEach((k) => { const t = H.topics[k].title; (same[t] = same[t] || []).push(k); });
      const hits = found.filter((k) => same[H.topics[k].title][0] === k), of = (k) => same[H.topics[k].title];
      const n = hits.length;
      parts.push(`<div class="gsec"><div class="ghead">${q ? (n ? n + ' topic' + (n === 1 ? '' : 's') + ' with “' + esc(ui.guideFind.trim()) + '”' : 'No topic with “' + esc(ui.guideFind.trim()) + '”') : 'All topics'}</div><div class="hb-links guide-hits">${hits.map((k) => `<button type="button" data-topic="${esc(k)}"${of(k).length > 1 ? ` data-topics="${esc(of(k).join(' '))}"` : ''}${of(k).indexOf(ui.topic) >= 0 ? ' class="on"' : ''}>${esc(H.topics[k].title)}</button>`).join('')}</div></div>`);
    }
    if (QA.S.ui.topic && !QA.S.ui.topicIn && H.topics[QA.S.ui.topic]) parts.push(QA.topicBox(QA.S.ui.topic));
    if (QA.S.ui.explain) {
      parts.push(`<div class="explain"><div class="ghead">The parts of this window</div>${H.explain.map((e, i) => `<button type="button" data-topic="${esc(e[1])}"><span class="n">${i + 1}</span><span>${esc((i >= 4 && !QA.isMeas(page) ? 'On a measurement page: ' : '') + e[0])}</span></button>`).join('')}</div>`);
    }
    const G = H.guides[page] || null;                             // every page has its own; none, and the handbook follows
    if (G) {
      parts.push(`<div class="gsec"><div class="ghead">${esc(QA.titles[page] || 'Guide')}</div><p>${esc(G.what)}</p></div>`);
      parts.push(`<div class="gsec"><div class="ghead">Hookup</div>${hookupBoxes(page)}</div>`);
      // (a page whose next run has a quiet first reading says so after its steps: app/ui/help.json, quiet_first)
      const steps = G.steps.concat(QA.quietFirst(page) && QA.quietWords() ? [QA.quietWords()] : []);
      parts.push(`<div class="gsec"><div class="ghead">Steps</div><ol class="steps-list">${steps.map((s, i) => `<li><span class="n">${i + 1}</span><span>${esc(s)}</span></li>`).join('')}</ol></div>`);
      parts.push(`<div class="gsec"><div class="ghead">Reading it</div>${G.reading.map((s) => `<p>${esc(s)}</p>`).join('')}</div>`);
    }
    parts.push(`<div class="gsec"><div class="ghead">Handbook</div><div class="hb-links">${[['tutorial', 'A first measurement, step by step'], ['glossary', 'Words used here'], ['keys', 'Keys'], ['keyboard', 'Keyboard and screen readers'], ['typing', 'Typing values'], ['arrange', 'Arranging the window'], ['hb_safety', 'Safety at the bench'], ['hb_amp', 'Testing a power amplifier'], ['hb_line', 'Testing a line stage or preamplifier'], ['hb_phono', 'Testing a phono stage'], ['hb_tone', 'Tone controls and equalisers'], ['hb_classd', 'Testing a Class D amplifier'], ['hb_unknown', 'A device you don’t know, step by step'], ['hb_source', 'The outputs, and gain into a low impedance'], ['hb_ground', 'Cabling and grounding an unbalanced device'], ['hb_trouble', 'Troubleshooting from the readings'], ['hb_notes', 'Two notes: SMPTE readings, the analyzer’s clock'], ['standards', 'Standards this app names']].map((x) => `<button type="button" data-topic="${x[0]}">${esc(x[1])}</button>`).join('')}</div></div>`);
    parts.push(`<div class="hv"><span>⚠</span><span>Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated for it. ${QA.isDigital(QA.settings() || {}) ? 'A DAC plays up to its own full scale: the analyzer’s output ceiling does not apply to what it plays.' : esc('The analyzer’s outputs play no signal past ' + (Math.SQRT2 * Math.pow(10, QA.ceiling() / 20)).toFixed(3) + ' V peak at the device (the peak of a ' + QA.sg(QA.ceiling(), 1) + ' dBV sine), and only after the hookup check.')}</span></div>`);
    return parts.join('');
  };
})();
