'use strict';
// A page drawn from its run's presentation (the results' `present`, app/present.py): the run line with its analysis
// mode, a line for each problem that matters, up to eight cards, what wasn't measured, every reading, the checks with
// one verdict line, and the graph's stimulus selector. A card IS the tile this page has always drawn for that reading
// (tiles.js QA.tileList: its figures, bounds, reasons, units and reference points by the same rules), chosen and named
// by the presentation: the stimulus it was read at beside its title, and each channel's standing apart. "All readings"
// is the record: every tile of an analogue run; every reading of a DAC run as its report tables have them, one row per
// procedure, reading and channel, with the producer's notes. Nothing here judges a reading again. A page without a
// presentation (any page but Level & distortion, a live view, a run of another version) is drawn by the tiles alone.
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
  // the stimuli a view draws one at a time (a view that draws every tone at once, or none, offers none)
  P.stimuli = (page, view) => {
    const p = P.of(page);
    if (!p) return [];
    const v = (p.views || []).find((x) => x.id === (view || P.view(page)));
    if (p.source === 'dac' && (!v || !v.per)) return [];
    return (p.stimuli || []).filter((s) => !v || !v.per || (v.per[s.id] && v.per[s.id] !== 'none'));
  };
  P.stim = (page, view) => {
    const p = P.of(page);
    if (!p) return null;
    const have = P.stimuli(page, view);
    if (!have.length) return null;
    const sel = ui('presentStim', page);
    const pick = sel && sel.run === runOf(page) ? have.find((s) => s.id === sel.id) : null;
    return pick || have.find((s) => s.default) || have[0];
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
  // what the spectrum draws for the tone: "full" (its raw capture, for display), "reduced" (what the run kept), "none"
  P.trace = (page) => {
    const v = P.viewOf(page), s = P.stim(page);
    if (!v) return 'none';
    if (v.id === 'kept') return s && v.per && v.per[s.id] !== 'none' ? 'reduced' : 'none';
    return v.per && s ? v.per[s.id] || 'none' : v.trace;
  };
  P.fitted = (page) => !!ui('presentFitted', page);
  P.mode = (page) => { const p = P.of(page); return p ? p.mode.analysis : null; };
  // what a request, a cache, a pin, a note or a redraw of this page's graph belongs to: the run, the mode, the view,
  // the stimulus, the fitted tones
  P.key = (page) => { const p = P.of(page); if (!p) return ''; const s = P.stim(page); return [runOf(page), p.mode.analysis, P.view(page) || '', s ? s.id : '', P.fitted(page) ? 'f' : ''].join('|'); };
  // a saved label or key with each part's code put as the stimulus it played (the cursor, a legend)
  P.named = (page, text) => {
    const p = P.of(page);
    let t = String(text || '');
    if (!p || p.source !== 'dac') return t;            // (an analogue run's tone has no code: its words stand)
    (p.stimuli || []).slice().sort((a, b) => b.id.length - a.id.length).forEach((s) => {
      t = t.replace(new RegExp('(^|[^\\w-])' + s.id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\w-])', 'g'), '$1' + s.name);
    });
    return t;
  };

  // words as the page prints them: a standard named without its clause numbers, no design reference in brackets
  // (present.public, the same rule)
  const CITED = /\s*\((?:clauses? |section |design )?(?:\d+(?:\.\d+)*[a-z]?|\d+\.\d+(?:\.\d+)* item \d+)(?:[;,] (?:\d+\.\d+(?:\.\d+)*[a-z]?(?: item \d+)?))*\)|\s*\(SB [A-Z](?:\.\d+)*\)/g;
  const CLAUSE = /\b(AES17|IEC 60268-3|BS\.468)((?:-\d+)?)\s\d+(?:\.\d+)+[a-z]?(?:(?:,| and) \d+(?:\.\d+)+[a-z]?)*/g;
  const DECIDED = /\s*\((?:design\s+)?(?:Decision|Appendix)\s+\d+[^)]*\)/g, CLAUSE_OF = /\bclauses?\s\d+(?:\.\d+)*[a-z]?(?:(?:,| and) \d+(?:\.\d+)*[a-z]?)*/g, CODE = /\b[KX]\d{1,2}\b\s*/g;
  const CITED_TAIL = /,\s(?:clauses?\s)?\d+(?:\.\d+)+[a-z]?(?=\))/g, NAMED_BY = /(?:(?<='s )|(?<=the ))\d+\.\d+\.\d+[a-z]? (?=[a-z])/g;
  P.public = (t) => String(t).replace(DECIDED, '').replace(CITED_TAIL, '').replace(CITED, '').replace(CLAUSE, '$1$2').replace(NAMED_BY, '').replace(CLAUSE_OF, 'the standard').replace(CODE, '');
  // a tile's words as this page prints them, its codes put as the stimuli they were
  const once = (t) => t.split(' · ').filter((x, i, a) => a.indexOf(x) === i).join(' · ');
  const tileWords = (page, html) => html.replace(/>([^<]+)</g, (all, txt) => '>' + once(P.named(page, P.public(txt))) + '<');

  // -- a figure's standing, each channel's own ------------------------------------------------------------------------------
  const STAND = { verified: 's-ok', measured: 's-plain', between: 's-plain', 'a bound': 's-plain', 'below the noise': 's-noise',
    'limited by the analyzer': 's-warn', 'limited by the test signal': 's-warn', 'limited by the window': 's-warn', 'not judged': 's-plain',
    withheld: 's-bad', clipped: 's-bad', 'not measured': 's-plain' };
  const chips = (f) => {
    const chans = Object.keys(f.per || {});
    const words = chans.map((ch) => [ch, (f.per[ch] || {}).standing || '']);
    const same = words.every((w) => w[1] === words[0][1]);
    const plain = (w) => !w || (w === 'measured' && chans.every((ch) => !(f.per[ch] || {}).unit));
    if (same) return plain(words[0][1]) ? '' : `<span class="stand ${STAND[words[0][1]] || 's-plain'}">${esc(words[0][1])}</span>`;
    return words.filter((w) => w[1]).map((w) => `<span class="stand ${STAND[w[1]] || 's-plain'}">${esc((w[0] === 'LR' ? '' : w[0] + ': ') + w[1])}</span>`).join('');
  };
  const stimName = (p, id) => { const s = (p.stimuli || []).find((x) => x.id === id); return s ? s.name : ''; };

  // the verdict the page's own limit gave, for the chip on the figure it graded: never a rule's or the curve's
  const ownVerdict = (p, r) => {
    const g = p.grade, v = r && r.verdict, S = QA.settings() || {};
    if (!v || v.limitsOn === false || !(S.limits && S.limits.on)) return null;
    if (!(v.more && v.more.length) && !v.curve) return v;                 // the page's own limit alone: its verdict as it is
    if (!g || !g.own) return null;
    return Object.assign({}, v, { pass: g.own !== 'fail', marginal: g.own === 'marginal', perChannel: g.channels || {}, more: undefined, curve: undefined });
  };

  // -- the cards: the tiles, chosen and named ----------------------------------------------------------------------------------
  const cellHtml = (p, f) => Object.keys(f.per).map((ch) => {
    const c = f.per[ch], v = String(c.text || '—').replace(/^([<>])(?=\S)/, '$1 ');
    return `<div class="trow"><span class="ch ${ch === 'L' ? 'l' : ch === 'R' ? 'r' : 'n'}">${esc(ch)}</span><span class="tval num${v === '—' ? ' dash' : ''}">${esc(v)}</span>${c.alt ? `<span class="tsub num">${esc(c.alt)}</span>` : ''}${c.why && v === '—' ? `<span class="tsub">${esc(c.why)}</span>` : ''}</div>`;
  }).join('');
  const cardHtml = (page, p, f, tiles, editing, off) => {
    const open = ui('presentDetail', page);
    const on = !!(open && open.run === runOf(page) && open.fig === f.id);
    const t = tiles.find((x) => x.key === f.tile);
    const sn = stimName(p, f.stimulus);
    const stim = sn ? `<span class="pc-stim">· ${esc(sn)}</span>` : '';
    // the tile as the page has always drawn it, its title followed by the stimulus; a figure with no tile of its own (a
    // DAC's polarity) drawn from its cells
    const body = t ? tileWords(page, t.html).replace(/(<div class="tile-head"><span>[^<]*<\/span>)/, '$1' + stim)
      : `<div class="tile" data-tile="${esc(f.tile || '')}"><div class="tile-head"><span>${esc(f.name)}</span>${stim}<span class="grow"></span></div>${cellHtml(p, f)}${f.why ? `<div class="tfoot">${esc(QA.present.named(page, f.why))}</div>` : ''}</div>`;
    // a Detail only where there is something to show: never an empty panel (an older run's figure kept only per channel)
    const said = figureHtml(page, p, f, tiles) !== '';
    const toggle = editing ? `<button type="button" class="small-btn pc-toggle${off ? '' : ' on'}" data-act="present-card" data-fig="${esc(f.id)}" aria-pressed="${!off}">${off ? 'Hidden' : 'Shown'}</button>` : '';
    return `<div class="pc${on ? ' on' : ''}${off ? ' off' : ''}" data-fig="${esc(f.id)}">${body}<div class="pc-foot">${chips(f)}<span class="grow"></span>${toggle}${said ? `<button type="button" class="pc-detail" data-act="present-detail" data-fig="${esc(f.id)}" aria-expanded="${on}">Detail ${on ? '▴' : '▸'}</button>` : ''}</div></div>`;
  };
  // the figures with no reading at all, said in the one line of what wasn't measured: never one whose tile says something
  // beside its dashes (a foot: a repeatability, a method), which is drawn as the card it is
  P.missing = (p, tiles) => (p.missing || []).filter((x) => {
    const f = (p.figures || []).find((y) => y.id === x.id), t = f && (tiles || []).find((y) => y.key === f.tile);
    return !(t && /<div class="tfoot[^"]*">[^<]*\S/.test(t.html));
  });
  P.cards = (page, p, tiles) => {
    const offs = ui('cardsOff', page) || [];
    // a card with no figure at all is said in the one line of what wasn't measured, not drawn as a card
    const none = P.missing(p, tiles).map((x) => x.id);
    const all = (p.figures || []).filter((f) => f.card && none.indexOf(f.id) < 0).sort((a, b) => a.order - b.order);
    return { all, shown: all.filter((f) => offs.indexOf(f.id) < 0).slice(0, CARDS), offs };
  };

  // -- the detail of one figure, and every reading (the record) ----------------------------------------------------------------
  // a check's evidence as its producer kept it: its rows, else its words
  const VCLASS = { confirmed: 'v-confirmed', 'not shown': 'v-notshown', 'cannot tell': 'v-cannot', failed: 'v-failed', noted: 'v-noted', 'not applicable': 'v-na' };
  const evidence = (page, k, own) => {
    const ev = k.evidence || {};
    const head = own ? `<div class="ck-why"><span class="vw ${VCLASS[k.verdict] || 'v-na'}"><i aria-hidden="true">${esc(k.symbol)}</i>${esc(k.verdict)}</span> · ${esc(k.stimulus || k.coverage || 'the whole run')}</div>` : '';
    const table = ev.rows && ev.rows.length ? `<table class="dt"><thead><tr>${(ev.head || []).map((h) => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${ev.rows.map((r) => `<tr>${r.map((x, i) => `<td class="${i ? 'n' : 'what'}">${esc(String(x === null || x === undefined ? '' : x))}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '';
    const words = ev.words ? `<div class="ck-words">${esc(P.named(page, ev.words))}</div>` : '';
    return head + table + (words || (table ? '' : `<div class="ck-words">${esc(ev.notKept || 'no evidence kept')}</div>`));
  };
  // the record's sections as the report has them: a table each, its rows and its producer's notes
  const sectionsHtml = (secs) => (secs || []).map((sec) => `<table class="dt"><thead><tr><th>${esc(sec.title)}</th><th class="n">L</th><th class="n">R</th></tr></thead><tbody>`
    + (sec.rows || []).map((r) => `<tr><td class="${/^\s/.test(r[0]) ? 'sub' : 'what'}">${esc(String(r[0]).trim())}</td>${String(r[2] || '') === '' && r[1] ? `<td colspan="2">${esc(r[1])}</td>` : `<td class="n">${esc(r[1] || '')}</td><td class="n">${esc(r[2] || '')}</td>`}</tr>`).join('')
    + ((sec.notes || []).length ? `<tr><td colspan="3" class="nt">${(sec.notes || []).map((n) => esc(n)).join('<br>')}</td></tr>` : '')
    + '</tbody></table>').join('');
  const recordHtml = (page, p, tiles) => (p.source !== 'dac'
    // an analogue run: every tile this page draws, as it has always drawn them
    ? `<div class="tiles all-tiles">${tiles.map((t) => tileWords(page, t.html)).join('')}</div>`
    : sectionsHtml(p.record));
  // one figure's detail: what the page already says of it, never said a second way: an analogue figure's tile, a DAC
  // figure's rows of the record; then each check that bears on it, with its evidence
  const figureHtml = (page, p, f, tiles) => {
    const t = tiles.find((x) => x.key === f.tile);
    const own = p.source === 'dac' ? sectionsHtml(f.record) : t ? `<div class="tiles">${tileWords(page, t.html)}</div>` : '';
    const checks = (p.checks || []).filter((k) => k.material && (k.bears || []).indexOf(f.id) >= 0)    // as its producer scoped it
      .map((k) => `<div class="ck-why"><b>${esc(k.name)}</b></div>${evidence(page, k, true)}`).join('');
    return own + checks;
  };
  // every reading open: asked for on this page and run, or the page's "all readings" kept open (QA.S.ui.tilesAll)
  const everyOpen = (page) => { const o = ui('presentDetail', page); return (o && o.run === runOf(page) && o.fig === '*') || (!o && !!(QA.S.ui.tilesAll || {})[page]); };
  const detailHtml = (page, p, tiles) => {
    const open = ui('presentDetail', page);
    if (everyOpen(page)) {
      const n = p.source === 'dac' ? (p.record || []).reduce((a, s) => a + (s.rows || []).filter((r) => !/^\s/.test(r[0])).length, 0) : tiles.length;
      return `<section class="detail" aria-label="Every reading"><div class="card-head"><b>Every reading of the run</b><span class="muted" style="font-size: 12px">${n} ${p.source === 'dac' ? 'readings, procedure by procedure, with what each says of itself' : 'tiles'}${p.mode.analysis === 'analysed again' ? ', analysed again under today’s settings' : ', as measured'}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="*" aria-label="Close the detail">×</button></div><div class="dt-wrap">${recordHtml(page, p, tiles)}</div></section>`;
    }
    if (!open || open.run !== runOf(page)) return '';
    const f = (p.figures || []).find((x) => x.id === open.fig);
    if (!f) return '';
    return `<section class="detail" aria-label="Detail"><div class="card-head"><b>${esc(f.name)}</b><span class="muted" style="font-size: 12px">${esc(f.stimulus && stimName(p, f.stimulus) ? 'read at ' + stimName(p, f.stimulus) : 'as the run gave it')}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="${esc(f.id)}" aria-label="Close the detail">×</button></div><div class="dt-wrap">${figureHtml(page, p, f, tiles)}</div></section>`;
  };

  // -- the checks ----------------------------------------------------------------------------------------------------------
  // the checks open: as the person last left them on this page, else open where one matters
  P.checksOpen = (page) => {
    const p = P.of(page), u = ui('presentChecks', page);
    return u === undefined ? !!p && (p.checks || []).some((k) => k.material) : !!u;
  };
  const checksHtml = (page, p) => {
    const L = p.line || { level: 'ok', head: '', text: '' };
    const openAll = P.checksOpen(page);
    const opened = ui('presentCheck', page);
    const mark = L.level === 'bad' ? ['bad', '✗'] : L.level === 'warn' ? ['warn', '!'] : ['ok', '✓'];
    const line = `<div class="ck-line"><span class="ck-mark ${mark[0]}" aria-hidden="true">${mark[1]}</span><span class="grow"><b>${esc(L.head)}.</b> <span class="ck-counts">${esc(L.text)}</span></span>${QA.infoBtn('session_check', 'About the checks')}${(p.checks || []).length ? `<button type="button" class="ck-toggle" data-act="present-checks" aria-expanded="${openAll}">${openAll ? 'Hide checks' : 'Show checks'}</button>` : ''}</div>`;
    if (!openAll || !(p.checks || []).length) return `<section class="checks${L.level === 'bad' ? ' bad' : ''}" aria-label="Checks">${line}</section>`;
    // a row a check, its verdict the weakest of the stimuli it was made at; opened, each stimulus's own verdict and evidence
    const every = {};
    (p.checks || []).forEach((k) => { every[k.id] = k; });
    const list = p.checkRows || (p.checks || []).map((k) => Object.assign({}, k, { members: [k.id] }));
    const rows = list.map((k) => {
      const on = !!((opened && opened.run === runOf(page) && opened.id === k.id) || (k.material && !(opened && opened.run === runOf(page))));
      const ms = (k.members || [k.id]).map((id) => every[id]).filter(Boolean);
      const body = ms.map((x) => evidence(page, x, ms.length > 1)).join('');
      const why = k.why || ms.map((x) => x.why).filter(Boolean)[0] || '';
      return `<tr class="${on ? 'ck-open' : ''}"><td class="what">${esc(k.name)}</td><td><span class="vw ${VCLASS[k.verdict] || 'v-na'}"><i aria-hidden="true">${esc(k.symbol)}</i>${esc(k.verdict)}</span></td><td class="num">${esc(k.coverage || '')}</td><td class="nt">${esc(why)}</td><td class="n"><button type="button" class="ck-row-btn" data-act="present-check" data-id="${esc(k.id)}" aria-expanded="${on}" aria-label="Its evidence">${on ? '▾' : '▸'}</button></td></tr>`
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
    const r = QA.S.results[page], res = r.results;
    const editing = QA.S.ui.tilesEdit === page;
    const tiles = QA.tileList(page, r, ownVerdict(p, r));
    const c = P.cards(page, p, tiles), gone = P.missing(p, tiles);
    const list = editing ? c.all : c.shown;
    const stale = !!res && (!!QA.measuring(page) || QA.arriving(page));
    const problems = (p.problems || []).map((x) => `<div class="banner one ${x.level === 'bad' ? 'bad' : 'warn'}"><span class="grow">${esc(P.named(page, x.text))}</span><button type="button" class="small-btn" data-act="present-check" data-id="${esc(x.check)}">Its evidence</button></div>`).join('');
    const missing = gone.length ? `<div class="pc-missing"><b>Not measured in this run:</b> ${esc(gone.map((x) => (x.name || x) + (x.why ? ' (' + x.why + ')' : '')).join(', '))}</div>` : '';
    const allOpen = everyOpen(page);
    const bar = `<div class="cards-bar"><button type="button" class="small-btn${editing ? ' on' : ''}" data-act="tiles-edit" aria-pressed="${editing}">${editing ? 'Done' : 'Cards…'}</button>${c.offs.length && !editing ? `<span class="muted">${c.offs.length} hidden</span>` : ''}<span class="grow"></span><button type="button" class="link" data-act="present-detail" data-fig="*" aria-expanded="${allOpen}">${allOpen ? 'Fewer readings' : 'Every reading'}</button></div>`;
    return (stale ? '<div class="tiles-bar stale-note"><span>These readings are from the run before; the new ones ' + (QA.measuring(page) ? 'come when this measurement ends.' : 'are on their way.') + '</span></div>' : '')
      + runLine(page, p, r) + problems
      + `<div class="cards">${list.map((f) => cardHtml(page, p, f, tiles, editing, c.offs.indexOf(f.id) >= 0)).join('')}${missing}${bar}</div>`
      + detailHtml(page, p, tiles) + checksHtml(page, p);
  };

  // -- the graph's stimulus: a selector where the view draws one tone at a time, its name where it has one ---------------
  P.stimBar = (page) => {
    const p = P.of(page);
    if (!p) return '';
    const have = P.stimuli(page), on = P.stim(page);
    if (!on) return '';
    const word = p.source === 'dac' ? 'Tone' : 'Signal';
    const note = p.source === 'dac' ? [on.hz ? QA.hzShort(on.hz) : '', on.belowL1 ? '1 dB below the maximum usable level' : on.re && on.re.reference !== 'L1' ? 're ' + on.re.reference : ''].filter(Boolean).join(' · ') : on.hz ? QA.hzShort(on.hz) : '';
    const trace = P.trace(page);
    const tone = p.source === 'dac' && (P.view(page) === 'spectrum' || P.view(page) === 'kept');
    const tr = tone ? (trace === 'full' ? 'drawn from the raw capture' : trace === 'reduced' ? 'remainder floor and fitted lines' + (P.view(page) === 'spectrum' ? ': the raw capture was not kept' : ', as the run kept them') : 'no trace kept of this tone') : '';
    const fit = tone && trace === 'full' ? `<button type="button" class="legend${P.fitted(page) ? ' on' : ''}" data-act="present-fitted" aria-pressed="${P.fitted(page)}" title="The fitted level of each tone and harmonic, as stems">Fitted tones</button>` : '';
    // overlays and a second pane are drawn on the analogue spectrum; on one tone of a DAC run they are not offered
    const S = (QA.settings() || {})[page] || {};
    const off = p.source === 'dac' && ((QA.S.server.overlays[page] || []).length || (S.panes && S.panes !== 'None')) ? '<span class="muted" style="font-size: 12px">Overlays and the second pane are not drawn on one tone of a DAC run.</span>' : '';
    const sel = have.length > 1 ? `<span class="seg" role="group" aria-label="${word}">${have.map((s) => `<button type="button" data-act="present-stim" data-v="${esc(s.id)}" class="${s.id === on.id ? 'on' : ''}" aria-pressed="${s.id === on.id}">${esc(s.name)}</button>`).join('')}</span>` : `<span class="stim-one"><b>${esc(on.name)}</b></span>`;
    return `<div class="stim-row" style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; width: 100%"><span class="stim"><span>${word}</span>${sel}</span><span class="muted" style="font-size: 12px">${esc([note, tr].filter(Boolean).join(' · '))}</span>${fit}${off}</div>`;
  };
  // the DAC page's views, as buttons in the graph's head
  P.viewSeg = (page) => {
    const p = P.of(page);
    if (!p || p.source !== 'dac') return '';
    const on = P.view(page);
    return `<div class="seg" role="group" aria-label="Graph">${(p.views || []).map((v) => `<button type="button" data-act="present-view" data-v="${esc(v.id)}" class="${on === v.id ? 'on' : ''}" aria-pressed="${on === v.id}">${esc(v.name)}</button>`).join('')}</div>`;
  };
})();
