'use strict';
// A page drawn from its run's presentation (the results' `present`, app/present.py): the run line with its analysis
// mode, a line for each problem that matters, up to eight cards (each names its stimulus; its figure, bound and
// standing as the run gave them; the percentage beside a ratio), what wasn't measured, the detail of one figure or of
// every one, the checks with one verdict line, and the graph's stimulus selector. Every figure, bound, standing and
// verdict is the presentation's, copied: nothing here judges a reading again. A page without a presentation (any page
// but Level & distortion, a live view, a run of another version) is drawn by the tiles as before.
(() => {
  const QA = window.QA, esc = QA.esc;
  const V = 1;
  const CARDS = 8;
  const P = (QA.present = {});

  // the presentation of the run on show, where this page is drawn from one
  P.of = (page) => {
    if (QA.S.live && QA.S.live.measurement === page) return null;
    const r = QA.S.results[page];
    const p = r && r.present;
    return p && p.v === V && p.measurement === page ? p : null;
  };
  P.dac = (page) => { const p = P.of(page); return !!p && p.source === 'dac'; };
  const ui = (k, page) => { const u = QA.S.ui[k] || (QA.S.ui[k] = {}); return page === undefined ? u : u[page]; };
  const runOf = (page) => { const r = QA.S.results[page]; return r ? r.runId || '' : ''; };

  // -- the selection, per page and run: a stimulus, a view, the open figure, the open check -----------------------------
  P.stimuli = (page, view) => {
    const p = P.of(page);
    if (!p) return [];
    const v = (p.views || []).find((x) => x.id === (view || P.view(page)));
    return (p.stimuli || []).filter((s) => !v || !v.per || (v.per[s.id] && v.per[s.id] !== 'none'));
  };
  P.stim = (page, view) => {
    const p = P.of(page);
    if (!p) return null;
    const have = P.stimuli(page, view);
    const sel = ui('presentStim', page);
    const pick = sel && sel.run === runOf(page) ? have.find((s) => s.id === sel.id) : null;
    return pick || have.find((s) => s.default) || have[0] || (p.stimuli || []).find((s) => s.default) || null;
  };
  P.pickStim = (page, id) => { ui('presentStim')[page] = { run: runOf(page), id }; };
  // the DAC page's views: its own by id (a saved choice of a near or log spectrum is the one spectrum now)
  P.view = (page) => {
    const p = P.of(page);
    if (!p || p.source !== 'dac') return null;
    const ids = (p.views || []).map((v) => v.id);
    let v = ui('presentView', page) || ((QA.S.ui.dacView || {})[page] || {}).v || 'spectrum';
    if (v === 'spectrum-near' || v === 'spectrum-log') v = 'spectrum';
    return ids.indexOf(v) >= 0 ? v : ids[0] || null;
  };
  P.viewOf = (page) => { const p = P.of(page), v = P.view(page); return p && v ? (p.views || []).find((x) => x.id === v) || null : null; };
  P.trace = (page) => { const v = P.viewOf(page), s = P.stim(page); return !v ? 'none' : v.per && s ? v.per[s.id] || 'none' : v.trace; };
  P.fitted = (page) => !!ui('presentFitted', page);
  P.mode = (page) => { const p = P.of(page); return p ? p.mode.analysis : null; };
  // what a request, a cache or a redraw of this page's graph belongs to beside the run: the mode, the view, the stimulus
  P.key = (page) => { const p = P.of(page); if (!p) return ''; const s = P.stim(page); return [p.mode.analysis, P.view(page) || '', s ? s.id : '', P.fitted(page) ? 'f' : ''].join('|'); };

  // -- a figure's cell ---------------------------------------------------------------------------------------------------
  const STAND = { verified: 's-ok', measured: 's-plain', between: 's-plain', 'a bound': 's-plain', 'below the noise': 's-noise',
    'limited by the analyzer': 's-warn', 'limited by the test signal': 's-warn', 'limited by the window': 's-warn', 'not judged': 's-plain',
    withheld: 's-bad', clipped: 's-bad', 'not measured': 's-plain' };
  const chClass = (c) => (c === 'L' ? 'l' : c === 'R' ? 'r' : 'n');
  // the window may state an analogue level in the Display panel's units, a ratio in the page's unit, as the tiles do
  const shown = (p, c, S, res) => {
    if (c.kind === 'word' && p.source === 'analogue') { const w = String(c.text || ''); return { v: w.charAt(0).toUpperCase() + w.slice(1), u: '', alt: c.alt || '' }; }
    if (c.value === null || c.value === undefined) return { v: c.text || '—', u: '', alt: '' };
    if (p.source === 'analogue' && !c.bound && c.kind === 'level' && S) { const t = QA.fmtLevel(c.value, S, res, 'thd'); return { v: t[0], u: t[1], alt: t[2] || c.alt }; }
    if (p.source === 'analogue' && !c.bound && c.kind === 'ratio' && S) { const t = QA.fmtRatio(c.value, S.thdUnit); return { v: t[0], u: t[1], alt: t[2] || c.alt }; }
    let v = String(c.text || ''), u = c.unit || '';
    if (u && v.slice(-u.length - 1) === ' ' + u) v = v.slice(0, -u.length - 1);
    else if (u && v.indexOf(u) >= 0) u = '';                       // a unit inside the words (dB CCIR-RMS): kept with them
    return { v, u, alt: c.alt || '' };
  };
  const figHtml = (p, f, S, res) => Object.keys(f.per).map((ch) => {
    const c = f.per[ch], t = shown(p, c, S, res);
    // a channel's label, figure and unit kept together on one line (a bound's sign a thin space from its figure)
    const v = String(t.v).replace(/^([<>])(?=\S)/, '$1\u2009');
    return `<span class="pc-cell"><span class="ch ${chClass(ch)}">${esc(ch)}</span><span class="pc-v"><span class="tval num${String(t.v) === '—' ? ' dash' : ''}">${esc(v)}</span>${t.u ? `<span class="tunit">${esc(t.u)}</span>` : ''}</span></span>${t.alt && (c.kind === 'ratio' || /THD/.test(f.name)) ? `<span class="pc-alt num">${esc(t.alt)}</span>` : ''}`;
  }).join('');
  const standOf = (f) => {
    const st = Object.keys(f.per).map((ch) => f.per[ch].standing).filter(Boolean);
    const same = st.length && st.every((x) => x === st[0]);
    return { word: same ? st[0] : st.length ? st.find((x) => x !== 'measured') || st[0] : null, mixed: !same && st.length > 1 };
  };
  // the reason line: the figure's own, the channel named where L and R differ
  const whyOf = (f) => {
    const ws = Object.keys(f.per).map((ch) => [ch, f.per[ch].why || '']);
    const all = ws.filter((w) => w[1]);
    if (!all.length) return f.why || '';
    if (all.every((w) => w[1] === all[0][1]) && all.length === ws.length) return all[0][1];
    return all.map((w) => (w[0] === 'LR' ? '' : w[0] + ': ') + w[1]).join(' · ');
  };
  const stimName = (p, id) => { const s = (p.stimuli || []).find((x) => x.id === id); return s ? s.name : ''; };

  // -- the cards -----------------------------------------------------------------------------------------------------------
  const cardHtml = (page, p, f, S, res, editing, off) => {
    const st = standOf(f), why = whyOf(f), g = p.grade && p.grade.own && p.grade.figure === f.id ? p.grade : null;
    const open = ui('presentDetail', page);
    const on = !!(open && open.run === runOf(page) && open.fig === f.id);
    // a count or a word measured carries no mark; "below the noise" its own
    const plain = st.word === 'measured' && Object.keys(f.per).every((ch) => !f.per[ch].unit);
    const chip = st.word && !plain ? `<span class="stand ${STAND[st.word] || 's-plain'}">${esc(st.word)}${st.mixed ? ' (one channel)' : ''}</span>` : '';
    const grade = g && g.inForce ? `<span class="verdict ${g.state === 'fail' ? 'fail' : g.state === 'marginal' ? 'marginal' : 'pass'}" title="${esc(g.metric + (g.qualifier ? ' (' + g.qualifier + ')' : '') + (g.atLeast ? ' at least ' : ' at most ') + g.limit)}">${g.state === 'fail' ? 'FAIL' : g.state === 'marginal' ? 'MARGINAL' : g.state === 'partial' ? 'PASS on ' + Object.keys(g.channels).filter((c) => g.channels[c]).join('') : 'PASS'}</span>` : '';
    const sn = stimName(p, f.stimulus);
    const toggle = editing ? `<button type="button" class="small-btn pc-toggle${off ? '' : ' on'}" data-act="present-card" data-fig="${esc(f.id)}" aria-pressed="${!off}">${off ? 'Hidden' : 'Shown'}</button>` : '';
    return `<div class="pc${on ? ' on' : ''}${g && g.state === 'fail' && g.inForce ? ' bad' : ''}${off ? ' off' : ''}" data-fig="${esc(f.id)}"><div class="tile-head"><span>${esc(f.name)}</span>${sn ? `<span class="pc-stim">· ${esc(sn)}</span>` : ''}${grade}<span class="grow"></span>${toggle}</div>`
      + `<div class="pc-fig">${figHtml(p, f, S, res)}</div>`
      // the band and weighting the figure was read in, and on THD+N the menus that set them, as the tiles had them
      + (p.source === 'analogue' && (f.id === 'thdn' || f.id === 'snr') && QA.bandWords(res) ? `<div class="pc-band">${esc(QA.bandWords(res))}</div>` : '')
      + (p.source === 'analogue' && f.id === 'thdn' && S && !editing ? QA.tileMenus('thd', S) : '')
      + `<div class="pc-foot">${chip}<span class="pc-why">${esc(why)}</span><button type="button" class="pc-detail" data-act="present-detail" data-fig="${esc(f.id)}" aria-expanded="${on}">Detail ${on ? '▴' : '▸'}</button></div></div>`;
  };
  P.cards = (page, p) => {
    const offs = ui('cardsOff', page) || [];
    // a card with no figure at all is said in the one line of what wasn't measured, not drawn as a card
    const none = (p.missing || []).map((x) => x.id);
    const all = (p.figures || []).filter((f) => f.card && none.indexOf(f.id) < 0).sort((a, b) => a.order - b.order);
    return { all, shown: all.filter((f) => offs.indexOf(f.id) < 0).slice(0, CARDS), offs };
  };

  // -- the detail: one figure, or every figure as one table ---------------------------------------------------------------
  const rowsOf = (p, f, S, res) => {
    const out = [];
    const chans = Object.keys(f.per);
    const cellText = (c) => { const t = shown(p, c, S, res); return t.v + (t.u ? ' ' + t.u : '') + (t.alt ? ' (' + t.alt + ')' : ''); };
    out.push(`<tr><td class="what">${esc(f.name)}${f.stimulus && stimName(p, f.stimulus) ? ' · ' + esc(stimName(p, f.stimulus)) : ''}</td>${chans.length === 1 ? `<td class="n" colspan="2">${esc(chans[0] === 'LR' ? '' : chans[0] + ' ')}${esc(cellText(f.per[chans[0]]))}</td>` : ['L', 'R'].map((c) => `<td class="n">${f.per[c] ? esc(cellText(f.per[c])) : esc(chans.filter((k) => k !== 'L' && k !== 'R').map((k) => k + ' ' + cellText(f.per[k])).join(' · '))}</td>`).join('')}<td>${esc(standOf(f).word || '')}</td><td class="nt">${esc(whyOf(f))}</td></tr>`);
    (f.detail || []).forEach((d) => out.push(`<tr><td class="sub">${esc(d.what || '')}${d.channel ? ' · ' + esc(d.channel) : ''}</td><td class="n" colspan="2">${esc(d.value === undefined || d.value === null ? '' : String(d.value))}</td><td></td><td class="nt">${esc(d.note || '')}</td></tr>`));
    // a check that bears on this figure, not on a card: said in the table
    (p.checks || []).filter((k) => k.material && (k.affects || []).indexOf(f.id) >= 0).forEach((k) => out.push(`<tr><td class="sub">Check: ${esc(k.name)}</td><td class="n flag" colspan="2">${esc(k.symbol + ' ' + k.verdict)}</td><td></td><td class="nt">${esc(k.coverage || '')}</td></tr>`));
    if (f.graded && p.grade) {
      const g = p.grade;
      out.push(`<tr><td class="sub">Limit</td><td class="n" colspan="2">${esc(g.metric + (g.atLeast ? ' ≥ ' : ' ≤ ') + g.limit + (g.qualifier ? ' (' + g.qualifier + ')' : ''))}</td><td>${esc(g.state)}</td><td class="nt">${esc(g.inForce ? '' : 'limits off now: not in force')}</td></tr>`);
    }
    return out.join('');
  };
  const detailHtml = (page, p, S, res) => {
    const open = ui('presentDetail', page);
    if (!open || open.run !== runOf(page)) return '';
    const head = `<thead><tr><th>What</th><th class="n">L</th><th class="n">R</th><th>Standing</th><th>Note</th></tr></thead>`;
    if (open.fig === '*') {
      const rows = (p.figures || []).map((f) => rowsOf(p, f, S, res)).join('');
      return `<section class="detail" aria-label="Every reading"><div class="card-head"><b>All ${(p.figures || []).length} readings</b><span class="muted" style="font-size: 12px">as the run gave them${p.mode.analysis === 'analysed again' ? ', analysed again under today’s settings' : ', as measured'}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="*" aria-label="Close the detail">×</button></div><div class="dt-wrap"><table class="dt">${head}<tbody>${rows}</tbody></table></div></section>`;
    }
    const f = (p.figures || []).find((x) => x.id === open.fig);
    if (!f) return '';
    const more = (p.figures || []).filter((x) => x.id !== f.id && (x.id.split(':')[0] === f.id || x.id === f.id + 'Up' || x.id === f.id + 'Again'));
    return `<section class="detail" aria-label="Detail"><div class="card-head"><b>${esc(f.name)}</b><span class="muted" style="font-size: 12px">${esc(f.stimulus && stimName(p, f.stimulus) ? 'the card’s figure at ' + stimName(p, f.stimulus) : 'as the run gave it')}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="${esc(f.id)}" aria-label="Close the detail">×</button></div><div class="dt-wrap"><table class="dt">${head}<tbody>${rowsOf(p, f, S, res)}${more.map((x) => rowsOf(p, x, S, res)).join('')}</tbody></table></div></section>`;
  };

  // -- the checks ----------------------------------------------------------------------------------------------------------
  const VCLASS = { confirmed: 'v-confirmed', 'not shown': 'v-notshown', 'cannot tell': 'v-cannot', failed: 'v-failed', noted: 'v-noted', 'not applicable': 'v-na' };
  const checksHtml = (page, p) => {
    const L = p.line || { level: 'ok', head: '', text: '' };
    const openAll = !!ui('presentChecks', page) || (p.checks || []).some((k) => k.material);
    const opened = ui('presentCheck', page);
    const mark = L.level === 'bad' ? ['bad', '✗'] : L.level === 'warn' ? ['warn', '!'] : ['ok', '✓'];
    const line = `<div class="ck-line"><span class="ck-mark ${mark[0]}" aria-hidden="true">${mark[1]}</span><span class="grow"><b>${esc(L.head)}.</b> <span class="ck-counts">${esc(L.text)}</span></span>${QA.infoBtn('session_check', 'About the checks')}${(p.checks || []).length ? `<button type="button" class="ck-toggle" data-act="present-checks" aria-expanded="${openAll}">${openAll ? 'Hide checks' : 'Show checks'}</button>` : ''}</div>`;
    if (!openAll || !(p.checks || []).length) return `<section class="checks${L.level === 'bad' ? ' bad' : ''}" aria-label="Checks">${line}</section>`;
    // a row a check, its verdict the weakest of the stimuli it was made at; opened, each stimulus's own verdict and evidence
    const every = {};
    (p.checks || []).forEach((k) => { every[k.id] = k; });
    const evidence = (k, own) => {
      const ev = k.evidence || {};
      const head = own ? `<div class="ck-why"><span class="vw ${VCLASS[k.verdict] || 'v-na'}"><i aria-hidden="true">${esc(k.symbol)}</i>${esc(k.verdict)}</span> · ${esc(k.stimulus || k.coverage || 'the whole run')}</div>` : '';
      return head + (ev.rows && ev.rows.length ? `<table class="dt"><thead><tr>${(ev.head || []).map((h) => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${ev.rows.map((r) => `<tr>${r.map((x, i) => `<td class="${i ? 'n' : 'what'}">${esc(String(x === null || x === undefined ? '' : x))}</td>`).join('')}</tr>`).join('')}</tbody></table>`
        : `<div class="ck-words">${esc(ev.words || ev.notKept || 'no evidence kept')}</div>`);
    };
    const list = p.checkRows || (p.checks || []).map((k) => Object.assign({}, k, { members: [k.id] }));
    const rows = list.map((k) => {
      const on = !!((opened && opened.run === runOf(page) && opened.id === k.id) || (k.material && !(opened && opened.run === runOf(page))));
      const ms = (k.members || [k.id]).map((id) => every[id]).filter(Boolean);
      const body = ms.map((x) => evidence(x, ms.length > 1)).join('');
      const fig = k.coverage || k.stimulus || '';
      return `<tr class="${on ? 'ck-open' : ''}"><td class="what">${esc(k.name)}</td><td><span class="vw ${VCLASS[k.verdict] || 'v-na'}"><i aria-hidden="true">${esc(k.symbol)}</i>${esc(k.verdict)}</span></td><td class="num">${esc(fig)}</td><td class="nt">${esc(k.why || (k.material ? 'bears on ' + ((k.affects || []).length ? (k.affects || []).length + ' figure' + ((k.affects || []).length > 1 ? 's' : '') : 'the run') : ''))}</td><td class="n"><button type="button" class="ck-row-btn" data-act="present-check" data-id="${esc(k.id)}" aria-expanded="${on}" aria-label="Its evidence">${on ? '▾' : '▸'}</button></td></tr>`
        + (on ? `<tr class="ck-ev"><td colspan="5">${body}</td></tr>` : '');
    }).join('');
    return `<section class="checks${L.level === 'bad' ? ' bad' : ''}" aria-label="Checks">${line}<div class="ck-grid"><table class="dt"><colgroup><col class="c-check"><col class="c-verdict"><col class="c-figure"><col class="c-reason"><col class="c-open"></colgroup><thead><tr><th>Check</th><th>Verdict</th><th>At</th><th>Reason</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
  };

  // -- the run line: how the run is shown, and the way to the other ------------------------------------------------------
  const runLine = (page, p, r) => {
    const when = p.mode.created ? String(p.mode.created).replace('T', ' ').slice(0, 16) : '';
    if (p.mode.analysis === 'analysed again')
      return `<div class="run-mode"><b>Analysed again under today’s settings</b><span class="muted">${esc(p.mode.runId || '')}${when ? ' · measured ' + esc(when) : ''}</span><button type="button" class="small-btn" data-act="present-mode" data-v="as measured">Show as measured</button></div>`;
    const graded = r && r.gradedNow ? ' · graded under today’s limits' : '';
    const drawn = r && r.drawnAgain ? ' · its spectrum drawn again for today’s axis' : '';
    return `<div class="run-mode"><b>As measured</b><span class="muted">${esc(p.mode.runId || '')}${when ? ' · ' + esc(when) : ''}${esc(graded + drawn)}</span><button type="button" class="small-btn" data-act="present-mode" data-v="analysed again" title="Analyse the run again from its recording under the page’s analysis settings of today">Analyse again now</button></div>`;
  };

  // -- the page ------------------------------------------------------------------------------------------------------------
  P.page = (page) => {
    const p = P.of(page);
    if (!p) return null;
    const r = QA.S.results[page], res = r.results, S = (QA.settings() || {})[page];
    const editing = QA.S.ui.tilesEdit === page;
    const c = P.cards(page, p);
    const list = editing ? c.all : c.shown;
    const stale = !!res && (!!QA.measuring(page) || QA.arriving(page));
    const problems = (p.problems || []).map((x) => `<div class="banner one ${x.level === 'bad' ? 'bad' : 'warn'}"><span class="grow">${esc(x.text)}</span><button type="button" class="small-btn" data-act="present-check" data-id="${esc(x.check)}">Its evidence</button></div>`).join('');
    const missing = (p.missing || []).length ? `<div class="pc-missing"><b>Not measured in this run:</b> ${esc(p.missing.map((x) => (x.name || x) + (x.why ? ' (' + x.why + ')' : '')).join(', '))}</div>` : '';
    const n = (p.figures || []).length, allOpen = (ui('presentDetail', page) || {}).fig === '*';
    const bar = `<div class="cards-bar"><button type="button" class="small-btn${editing ? ' on' : ''}" data-act="tiles-edit" aria-pressed="${editing}">${editing ? 'Done' : 'Cards…'}</button>${c.offs.length && !editing ? `<span class="muted">${c.offs.length} hidden</span>` : ''}<span class="grow"></span><button type="button" class="link" data-act="present-detail" data-fig="*" aria-expanded="${allOpen}">${allOpen ? 'Fewer readings' : 'All ' + n + ' readings'}</button></div>`;
    return (stale ? '<div class="tiles-bar stale-note"><span>These readings are from the run before; the new ones ' + (QA.measuring(page) ? 'come when this measurement ends.' : 'are on their way.') + '</span></div>' : '')
      + runLine(page, p, r) + problems
      + `<div class="cards">${list.map((f) => cardHtml(page, p, f, S, res, editing, c.offs.indexOf(f.id) >= 0)).join('')}${missing}${bar}</div>`
      + detailHtml(page, p, S, res) + checksHtml(page, p);
  };

  // -- the graph's stimulus: a selector where the view has several, its name where it has one ----------------------------
  P.stimBar = (page) => {
    const p = P.of(page);
    if (!p) return '';
    const have = P.stimuli(page), on = P.stim(page);
    if (!on) return '';
    const word = p.source === 'dac' ? 'Tone' : 'Signal';
    const note = on.default && p.source === 'dac' ? (on.hz ? QA.hzShort(on.hz) + ' · ' : '') + '1 dB below the maximum usable level' : on.hz ? QA.hzShort(on.hz) : '';
    const trace = P.trace(page);
    const tr = p.source === 'dac' && P.view(page) === 'spectrum' ? (trace === 'full' ? 'drawn from the raw capture' : trace === 'reduced' ? 'remainder floor and fitted lines: the raw capture was not kept' : 'no trace kept of this tone') : '';
    const fit = p.source === 'dac' && P.view(page) === 'spectrum' && trace === 'full' ? `<button type="button" class="legend${P.fitted(page) ? ' on' : ''}" data-act="present-fitted" aria-pressed="${P.fitted(page)}" title="The fitted level of each tone and harmonic, as stems">Fitted tones</button>` : '';
    const sel = have.length > 1 ? `<span class="seg" role="group" aria-label="${word}">${have.map((s) => `<button type="button" data-act="present-stim" data-v="${esc(s.id)}" class="${s.id === on.id ? 'on' : ''}" aria-pressed="${s.id === on.id}">${esc(s.name)}</button>`).join('')}</span>` : `<span class="stim-one"><b>${esc(on.name)}</b></span>`;
    return `<div class="stim-row" style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; width: 100%"><span class="stim"><span>${word}</span>${sel}</span><span class="muted" style="font-size: 12px">${esc([note, tr].filter(Boolean).join(' · '))}</span>${fit}</div>`;
  };
  // the DAC page's views, as buttons in the graph's head
  P.viewSeg = (page) => {
    const p = P.of(page);
    if (!p || p.source !== 'dac') return '';
    const on = P.view(page);
    return `<div class="seg" role="group" aria-label="Graph">${(p.views || []).map((v) => `<button type="button" data-act="present-view" data-v="${esc(v.id)}" class="${on === v.id ? 'on' : ''}" aria-pressed="${on === v.id}">${esc(v.name)}</button>`).join('')}</div>`;
  };
})();
