'use strict';
// The guide down the right: the topic asked for with an (i), the Explain list, and the page's own guide with the hookup.
(() => {
  const QA = window.QA, esc = QA.esc;

  const arrow = '<span style="align-self: center; color: var(--text-3)">→</span>';
  const boxHtml = (b) => `<div class="box${b[2] ? ' ' + b[2] : ''}"><small>${esc(b[0])}</small><b>${esc(b[1])}</b></div>`;
  // A DAC fed codes [design 12.3]: what plays the codes, the DAC, its outputs to the analyzer's inputs; the
  // analyzer's outputs unconnected (it plays nothing), drawn apart with nothing leading from them
  function dacBoxes(S) {
    const d = S.dac || {}, w = QA.wiring(S.path), dev = QA.dacDevice(S);
    const inName = 'IN L, IN R' + (w.balIn ? ' ±' : ' +');
    const src = !QA.isDigital(S) ? ['Codes from', 'No digital source: choose one under Signal from', 'warn'] : d.source === 'Test files' ? ['Codes from', d.player === 'I play them' ? 'Test files you play' : 'This computer, to its sound output'] : ['Codes from', 'This computer, to ' + (dev ? dev.name : 'the audio device chosen')];
    const boxes = [src, ['DAC', (d.source === 'Test files' || !dev ? 'The DAC' : dev.name) + ', ' + String(d.output || 'Unbalanced').toLowerCase() + ' outputs'], ['QA403', inName]];
    // an unbalanced DAC into balanced inputs: its signal on IN+ and its return (the shield) on IN−, never IN− left open
    const dacBal = d.output === 'Balanced';
    const note = 'The DAC’s outputs go to the analyzer’s inputs, ' + (!w.balIn ? 'each on IN+ with a 50 Ω terminator on IN−. '
      : dacBal ? 'each across IN+ and IN−. ' : 'each signal on IN+ and its return (the shield) on IN−. ')
      + 'Nothing else is on the DAC’s outputs: no amplifier, loudspeakers or headphones, only a load described with its rating. The analyzer’s outputs stay unconnected: it plays nothing in a DAC measurement.';
    return `<div class="boxes dac-boxes">${boxes.map((b, i) => boxHtml(b) + (i < 2 ? arrow : '')).join('')}</div><div class="boxes dac-boxes">${boxHtml(['QA403 outputs', 'Unconnected', 'off'])}</div><p>${esc(note)}</p>`;
  }

  function hookupBoxes(page) {
    const S = QA.settings(), w = QA.wiring(S.path), s = S.session;
    if (QA.dacRun(page, S)) return dacBoxes(S);
    const none = s.dut === 'none';
    const dev = none ? 'Cables only' : [s.device || 'The device', s.tubes].filter(Boolean).join(' · ');
    const outName = (w.outs.length === 2 ? 'OUT L, OUT R' : 'OUT ' + w.outs[0]) + (w.bal ? ' ±' : ' +');
    const inName = 'IN L, IN R' + (w.balIn ? ' ±' : ' +');
    const boxes = page === 'noise'
      ? [['Device inputs', 'Terminated'], [none ? 'Nothing in between' : 'Device under test', none ? 'Outputs silent' : dev + ', powered'], ['QA403', inName]]
      : [['QA403', outName], [none ? 'Nothing in between' : 'Device under test', dev + (w.bal || w.balIn ? ', balanced' : '')], ['QA403', inName]];
    const note = page === 'noise' ? 'Terminate the device’s inputs with their usual source impedance, or short them. Terminate any analyzer input pair with nothing on it.'
      : (w.bal ? 'OUT+ and OUT− carry the signal 180° apart; XLR: + to pin 2, − to pin 3, shells to pin 1. ' : 'OUT− stays open. ')
        + (w.balIn ? 'Each input pair goes across one of the device’s outputs: its hot (+) side to IN+, its common (−) side to IN−, no terminators. ' : 'Each input takes the device’s output on IN+ (hot to the centre pin, common to the shell), with a 50 Ω terminator on IN−. ')
        + 'Both inputs are measured; terminate a pair with nothing on it.' + (none ? ' This session is a loopback: ' + (w.bal && w.balIn ? 'each output leg to the input leg of the same name.' : 'OUT L+ to IN L+ and OUT R+ to IN R+.') : '');
    return `<div class="boxes">${boxes.map((b, i) => `<div class="box"><small>${esc(b[0])}</small><b>${esc(b[1])}</b></div>${i < 2 ? '<span style="align-self: center; color: var(--text-3)">→</span>' : ''}`).join('')}</div><p>${esc(note)}</p>`;
  }

  // A topic of the guide, as the guide shows it (and the recipe creator, which covers the window, beside its fields)
  QA.topicBox = (key) => {
    const T = QA.S.help.topics[key];
    if (!T) return '';
    const body = (T.paras || []).map((p) => `<p>${esc(p)}</p>`).join('')
      + (T.items ? `<ol class="steps-list">${T.items.map((s, i) => `<li><span class="n">${i + 1}</span><span>${esc(s)}</span></li>`).join('')}</ol>` : '')
      + (T.table ? `<div class="hb-table">${T.table.map((r, i) => `<div class="hb-row${i ? '' : ' head'}">${r.map((c) => `<span>${esc(c)}</span>`).join('')}</div>`).join('')}</div>` : '');
    return `<div class="topic"><div style="display: flex; align-items: flex-start; gap: 8px"><span class="tt grow">${esc(T.title)}</span><button type="button" class="info" data-act="topic-close" aria-label="Close" title="Close">✕</button></div>${body}</div>`;
  };

  QA.guide = () => {
    const H = QA.S.help, page = QA.page(), parts = [], ui = QA.S.ui;
    // Search every topic, or browse them all by title
    const q = (ui.guideFind || '').trim().toLowerCase();
    parts.push(`<div class="guide-find"><input id="guideFind" data-live type="search" value="${esc(ui.guideFind || '')}" placeholder="Search the guide" aria-label="Search the guide" autocomplete="off" spellcheck="false"><button type="button" class="tool${ui.guideAll ? ' on' : ''}" data-act="guide-all" aria-pressed="${!!ui.guideAll}" title="Every topic, by title">All</button></div>`);
    if (q || ui.guideAll) {
      const keys = Object.keys(H.topics);
      const text = (k) => { const T = H.topics[k]; return ((T.paras || []).join(' ') + ' ' + (T.items || []).join(' ') + ' ' + (T.table || []).map((r) => r.join(' ')).join(' ')).toLowerCase(); };
      let hits = q ? keys.filter((k) => H.topics[k].title.toLowerCase().indexOf(q) >= 0).concat(keys.filter((k) => H.topics[k].title.toLowerCase().indexOf(q) < 0 && text(k).indexOf(q) >= 0)) : keys.slice().sort((a, b) => H.topics[a].title.localeCompare(H.topics[b].title));
      const n = hits.length;
      if (q) hits = hits.slice(0, 40);
      const seen = {};
      hits = hits.filter((k) => { const t = H.topics[k].title; if (seen[t]) return false; seen[t] = 1; return true; });
      parts.push(`<div class="gsec"><div class="ghead">${q ? (n ? n + ' topic' + (n === 1 ? '' : 's') + ' with “' + esc(ui.guideFind.trim()) + '”' : 'Nothing with “' + esc(ui.guideFind.trim()) + '”') : 'Every topic'}</div><div class="hb-links guide-hits">${hits.map((k) => `<button type="button" data-topic="${esc(k)}"${ui.topic === k ? ' class="on"' : ''}>${esc(H.topics[k].title)}</button>`).join('')}</div></div>`);
    }
    if (QA.S.ui.topic && H.topics[QA.S.ui.topic]) parts.push(QA.topicBox(QA.S.ui.topic));
    if (QA.S.ui.explain) {
      parts.push(`<div class="explain"><div class="ghead">The parts of this window</div>${H.explain.map((e, i) => `<button type="button" data-topic="${esc(e[1])}"><span class="n">${i + 1}</span><span>${esc(e[0])}</span></button>`).join('')}</div>`);
    }
    const G = H.guides[page] || null;                             // every page has its own; none, and the handbook follows
    if (G) {
      parts.push(`<div class="gsec"><div class="ghead">${esc(QA.titles[page] || 'Guide')}</div><p>${esc(G.what)}</p></div>`);
      parts.push(`<div class="gsec"><div class="ghead">Hookup</div>${hookupBoxes(page)}</div>`);
      parts.push(`<div class="gsec"><div class="ghead">Steps</div><ol class="steps-list">${G.steps.map((s, i) => `<li><span class="n">${i + 1}</span><span>${esc(s)}</span></li>`).join('')}</ol></div>`);
      parts.push(`<div class="gsec"><div class="ghead">Reading it</div>${G.reading.map((s) => `<p>${esc(s)}</p>`).join('')}</div>`);
    }
    parts.push(`<div class="gsec"><div class="ghead">Handbook</div><div class="hb-links">${[['tutorial', 'A first measurement, step by step'], ['glossary', 'Words used here'], ['keys', 'Keys'], ['typing', 'Typing values'], ['arrange', 'Arranging the window'], ['hb_safety', 'Safety at the bench'], ['hb_amp', 'Testing a power amplifier'], ['hb_line', 'Testing a line stage or preamplifier'], ['hb_phono', 'Testing a phono stage'], ['hb_tone', 'Tone controls and equalisers'], ['hb_classd', 'Testing a Class D amplifier'], ['hb_unknown', 'A device you don’t know, step by step'], ['hb_source', 'The outputs, and gain into a low impedance'], ['hb_ground', 'Cabling and grounding an unbalanced device'], ['hb_trouble', 'Troubleshooting from the readings'], ['hb_notes', 'Two notes: SMPTE readings, the analyzer’s clock'], ['standards', 'Standards this app names']].map((x) => `<button type="button" data-topic="${x[0]}">${esc(x[1])}</button>`).join('')}</div></div>`);
    parts.push(`<div class="hv"><span>⚠</span><span>Nothing over ±50 V reaches the analyzer except through a divider rated for it. The outputs never play above ${esc(QA.sg(QA.ceiling(), 1))} dBV at the device in this project, and only after the hookup check.</span></div>`);
    return parts.join('');
  };
})();
