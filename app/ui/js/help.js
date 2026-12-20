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

  // A topic of the guide, as the guide shows it (and the recipe creator, which covers the window, beside its fields)
  QA.topicBox = (key) => {
    const T = QA.S.help.topics[key];
    if (!T) return '';
    // an (i) opens its first paragraph, about the thing beside it; the rest of the topic folds under "More in the Guide"
    const paras = T.paras || [], rest = paras.slice(1).map((p) => `<p>${esc(p)}</p>`).join('')
      + (T.items ? `<ol class="steps-list">${T.items.map((s, i) => `<li><span class="n">${i + 1}</span><span>${esc(s)}</span></li>`).join('')}</ol>` : '')
      + (T.table ? `<div class="hb-table">${T.table.map((r, i) => `<div class="hb-row${i ? '' : ' head'}">${r.map((c) => `<span>${esc(c)}</span>`).join('')}</div>`).join('')}</div>` : '');
    const body = (paras.length ? `<p>${esc(paras[0])}</p>` : '') + (rest ? QA.fold('topic:' + key, 'More in the Guide', rest, 'hint-fold') : '');
    // (a region named by its title, which a screen reader is taken to when an (i) is pressed from the keyboard)
    return `<div class="topic" id="topicBox" role="region" aria-label="${esc(T.title)}" tabindex="-1"><div style="display: flex; align-items: flex-start; gap: 8px"><span class="tt grow">${esc(T.title)}</span><button type="button" class="info" data-act="topic-close" aria-label="${esc('Close, ' + T.title)}" title="Close">✕</button></div>${body}</div>`;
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
