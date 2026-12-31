'use strict';
// A page drawn from its run's presentation (the results' `present`, app/present.py): the run line with its analysis
// mode, a line for each problem that matters, up to eight cards, what wasn't measured, every reading, the checks with
// one verdict line, and the graph's stimulus selector. A card IS the tile this page has always drawn for that reading
// (tiles.js QA.tileList: its figures, bounds, reasons, units and reference points by the same rules), chosen and named
// by the presentation: the stimulus it was read at beside its title, and each channel's standing apart. "All readings"
// is the record: every tile of an analogue run; every reading of a DAC run as its report tables have them, one row per
// procedure, reading and channel, with the producer's notes. Nothing here judges a reading again. A page without a
// presentation (a run of another version) is drawn by the tiles alone.
(() => {
  // (a figure and its unit never apart on this page: the two kept on one line by markup, the text as it is)
  const QA = window.QA, esc = QA.esc;
  const escNb = (t) => esc(t === null || t === undefined ? '' : t).replace(/([^\s<>;(]*\d) (dB SA-CD|dB FS peak|dB\(V\/FS\)|dB(?:V|u|c|FS|r|W|qps)?\b|LSB(?: RMS)?\b|[kM]?Hz\b|[mµnp]?V\/√Hz|[mµn]?V\b|[mµnp]?W\b|[mµnp]?s\b|[kM]?Ω|%|bits\b|ppm\/s\b|ppm\b|points\b|p-p\b|min\b|°C|frames\b)/g, '<span class="nw">$1 $2</span>');
  const V = 2;
  const CARDS = 8;
  const NO_FIGURE = 'Measured, no figure';       // (a card the run read and could give no figure for, said one way everywhere)
  const P = (QA.present = {});

  // the presentation of the run on show, where this page is drawn from one
  P.of = (page) => {
    // (a live view: its own presentation, which the server gives with it; Level & distortion's in the ledger alone: its tiles draw it else)
    if (QA.S.live && QA.S.live.measurement === page) { const lp = QA.S.live.results && QA.S.live.results.present; return lp && lp.v === V && lp.measurement === page && (page !== 'thd' || ledger()) ? lp : null; }
    const r = QA.S.results[page];
    // (only the run on show's: while another run's are fetched, or could not be, the run before is never drawn as it)
    const cur = ((QA.S.server || {}).current || {})[page];
    if (r && cur && r.runId && r.runId !== cur) return null;
    if (page === 'dac' && r && r.runId && !cur) return null;      // (the check page with its run let go: never the former run's page)
    const p = r && r.present;
    return p && p.v === V && p.measurement === page ? p : null;
  };
  // what a page drawn from its run's presentation says where it has none to draw: the run on show being read, not
  // read, or kept with no results (its recording read only when asked); '' before any run
  P.waiting = (page) => {
    const st = QA.S.server || {}, cur = (st.current || {})[page], r = QA.S.results[page];
    if (!cur) return page === 'zout' ? P.planned(page) : '';
    if (r && r.runId === cur && r.noResults) {
      return `<div class="pc-missing pres-wait" data-run="${esc(cur)}"><b>Run ${esc(cur)} saved no results.</b> Its recording is read only when asked. <button type="button" class="small-btn" data-act="present-mode" data-v="analysed again">Recalculate</button></div>`;
    }
    if (QA.unread(page) || ((QA.S.resultsFailed || {})[page] === cur && !(r && r.runId === cur))) return `<div class="pc-missing pres-wait" data-run="${esc(cur)}"><b>Run ${esc(cur)} couldn’t be read.</b> The page asks for it again.</div>`;
    if (!(r && r.runId === cur)) return `<div class="pc-missing pres-wait" data-run="${esc(cur)}">Reading run ${esc(cur)}…</div>`;
    return '';
  };
  // before Output & input impedance's first run: the series' ends it will read, as the old page named them (the series'
  // first and last tone where it starts above 20 Hz or stops below 20 kHz, else 20 Hz and 20 kHz)
  P.planned = (page) => {
    const S = QA.settings && QA.settings();
    if (page !== 'zout' || !S || !S.zout || (P.elsewhere && P.elsewhere(page)) || !QA.stepPoints) return '';
    let plan = [];
    try { plan = QA.stepPoints({ start: S.zout.start, stop: S.zout.stop, pts: S.zout.pts, spacing: 'Log' }, 'tvf') || []; } catch (e) { plan = []; }
    if (!plan.length) return '';
    const lo = plan[0] > 20 * 1.05 ? plan[0] : 20, hi = plan[plan.length - 1] < 20000 / 1.05 ? plan[plan.length - 1] : 20000;
    return `<div class="pc-missing pres-wait planned">No run yet. The next run plays up to ${plan.length} tones. Its low and high end results are given at ${esc(QA.hzShort(lo))} and ${esc(QA.hzShort(hi))}.</div>`;
  };
  P.dac = (page) => { const p = P.of(page); return !!p && p.source === 'dac'; };
  // before a page's first run: the cards a run of it gives, empty (the server's `planned`, from the lists its presentation takes them
  // from): on a DAC project a DAC run's, with its graph views (app/present.py dac_planned), never the analogue page's; on an analogue
  // one Level & distortion's (analogue_planned), in the ledger alone: its tiles stand there else, empty
  P.plannedOf = (page) => {
    // (only those fetched for the selection now: another project, source or format fetches its own)
    const st = QA.S.server || {}, r = QA.S.results[page], kept = (QA.S.planned || {})[page];
    // (an analogue run's follow no setting: they stay while they are asked for again)
    const pl = (kept && kept.planned && (kept.planned.source === 'analogue' || (QA.resultsKey && kept.key === QA.resultsKey(st, page))) ? kept.planned : null) || (r && !r.runId && r.planned) || null;
    if ((st.current || {})[page] || !pl || (r && r.runId) || QA.isDigital(QA.settings()) !== (pl.source !== 'analogue') || (pl.source === 'analogue' && !ledger())) return null;
    return pl;
  };
  P.dacPlanned = (page) => { const pl = P.plannedOf(page); return pl && pl.source !== 'analogue' ? pl : null; };
  P.plannedHtml = (page) => {
    const pl = P.plannedOf(page);
    if (!pl || !(pl.figures || []).length) return '';
    // (in the page's words for "not run yet", and where the DAC check must come first, what the run line says there)
    const word = 'Not run yet' + (QA.dacUnchecked && page !== 'dac' && QA.dacUnchecked(page) ? ' · the DAC check comes first' : '');
    // (Level & distortion's can be hidden and shown before a run too; a DAC page's are its whole set, always)
    const editing = QA.S.ui.tilesEdit === page, own = pl.source === 'analogue', offs = own ? P.offsOf(page, pl).filter((id) => pl.figures.some((f) => f.id === id)) : [];
    const all = pl.figures.slice().sort((a, b) => a.order - b.order), figs = (editing ? all : all.filter((f) => offs.indexOf(f.id) < 0)).slice(0, pl.cardsMost || CARDS);
    const foot = `<span class="muted">${esc(word)}</span>`, dash = '<span class="pc-empty" aria-hidden="true">—</span>';
    const card = (f) => {
      const off = offs.indexOf(f.id) >= 0, toggle = editing && own ? toggleHtml(f, off) : '';
      return `<div class="pc planned${off ? ' off' : ''}" data-fig="${esc(f.id)}" role="group" aria-label="${esc(f.name + ', ' + word)}"><div class="tile-head"><span class="pc-namebox"><span class="pc-name">${QA.keepUnits(esc(f.name), true)}</span></span></div>`
        + (ledger() ? `<div class="pc-read"><div class="pc-figs">${dash}</div></div><div class="pc-state">${foot}</div>${toggle ? `<div class="pc-acts">${toggle}</div>` : ''}` : `<div class="pc-figs">${dash}</div><div class="pc-foot">${foot}${toggle}</div>`) + '</div>';
    };
    return `<div class="cards-box">${editing ? layoutChoice() : ''}<div class="cards planned${gridClass(page, figs.length)}">${ledger() && figs.length ? ledgerHead() : ''}${figs.map(card).join('')}`
      + `<div class="cards-bar">${cardsButton(editing, offs.length)}${own ? menusHtml(page, editing) : ''}</div></div></div>`;
  };
  const toggleHtml = (f, off) => `<button type="button" class="small-btn pc-toggle${off ? '' : ' on'}" data-act="present-card" data-fig="${esc(f.id)}" aria-pressed="${!off}">${off ? 'Hidden' : 'Shown'}</button>`;
  const cardsButton = (editing, off) => `<button type="button" class="small-btn${editing ? ' on' : ''}" data-act="tiles-edit" aria-pressed="${editing}">${editing ? 'Done' : 'Cards'}</button>${off && !editing ? `<span class="muted">${off} hidden</span>` : ''}`;
  // (0.52.0) the band and weighting menus THD+N and SNR are read in: in the cards' bar, before a run, live and after a run
  const menusHtml = (page, editing) => (page === 'thd' && !editing && !QA.isDigital(QA.settings()) && QA.tileMenus ? QA.tileMenus('thd', QA.settings().thd) : '');
  P.plannedViewSeg = (page) => {
    const pl = P.dacPlanned(page);
    if (!pl || !(pl.views || []).length) return '';
    const ids = pl.views.map((v) => v.id), chosen = ui('presentView', page), on = ids.indexOf(chosen) >= 0 ? chosen : ids[0];
    // (nothing to show in them before a run: there, greyed, said why)
    return `<div class="seg seg-row" role="tablist" aria-label="Graph">${pl.views.map((v) => `<button type="button" id="view-${esc(v.id)}" class="${on === v.id ? 'on' : ''}" role="tab" aria-selected="${on === v.id}" aria-disabled="true" disabled title="Shown once the page has a run">${esc(v.name)}</button>`).join('')}</div>`;
  };
  // a view chosen on the graph: on a page only a DAC plays, a view its Graph setting names is that setting (the one
  // state the Display panel, a picture and the next run share); any other is this run's own choice while the setting
  // stays as it was, never carried to the next run
  P.choose = (page, v) => {
    const u = ui('presentView');
    if (!P.dacOnly(page)) { u[page] = v; return; }
    const map = (QA.DAC_VIEW_MAP || {})[page] || {}, lab = Object.keys(map).find((k) => map[k] === v);
    // (shown at once; once the setting has it, the setting's)
    u[page] = { run: runOf(page), v, set: ((QA.settings() || {})[page] || {}).view };
    if (lab) QA.set(page, 'view', lab);
  };
  // (present.DAC_ONLY, and the DAC check page beside them: a view chosen of its run alone, its readings compact)
  P.dacOnly = (page) => ['nmod', 'oob', 'lowlevel', 'jtest', 'impulse', 'dac'].indexOf(page) >= 0;
  const ui = (k, page) => { const u = QA.S.ui[k] || (QA.S.ui[k] = {}); return page === undefined ? u : u[page]; };
  // a page whose readings are rows of tables: the stepped sweeps (their steps), Noise & hum, Intermodulation and Readings
  // over time (their lines, products and readings); its cards' detail and every reading are its own, never a tile's
  const tabled = P.tabled = (p) => !!p && (p.kind === 'sweep' || p.kind === 'tables');
  const liveOf = (page) => (QA.S.live && QA.S.live.measurement === page ? QA.S.live : null);
  // what this version took out that the run's record held (the server's words, reanalyse.taken_out), beside the
  // Recalculated line: twelve words at most, the reason in the hint
  const takenOut = (r) => ((r && r.takenOut) || []).map((x) => `<span class="muted" tabindex="0" data-tip="${esc(x.why)}" aria-describedby="${QA.tipId(x.why)}">${esc(x.words)}</span>`).join('');
  const runOf = P.runOf = (page) => { if (QA.S.live && QA.S.live.measurement === page) return 'live'; const r = QA.S.results[page]; return r ? r.runId || '' : ''; };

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
    // (a page only a DAC plays opens on the view its Graph setting names, as its picture and report draw it)
    const set = ((QA.DAC_VIEW_MAP || {})[page] || {})[((QA.settings() || {})[page] || {}).view];
    let chosen = ui('presentView', page);
    // (a Graph chosen in the Display panel since the view was clicked ends that choice for good: the panel's later
    // choices never bring it back)
    if (P.dacOnly(page) && chosen && typeof chosen === 'object' && chosen.set !== ((QA.settings() || {})[page] || {}).view) { ui('presentView')[page] = null; chosen = null; }
    // (a page only a DAC plays: a view chosen of the run on show alone, else its Graph setting's; never the view chosen
    // of another run)
    // (and while the Graph setting stays what it was then: a Graph chosen in the Display panel since is the view)
    const own = P.dacOnly(page) ? (chosen && typeof chosen === 'object' && chosen.run === runOf(page) && chosen.set === ((QA.settings() || {})[page] || {}).view ? chosen.v : null) : chosen;
    let v = own || (P.dacOnly(page) ? null : ((QA.S.ui.dacView || {})[page] || {}).v) || set || 'spectrum';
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
  const WORD_CODES = ['floor', 'square', 'slow', 'wide', 'impulse', 'staircase', 'trunc', 'left', 'right', 'n'];     // (present.WORD_CODES)
  // the words of the run a person typed or the system named (the project's, a run's name and note, a device's and the
  // DAC's names, what was said of the DAC, its filter and firmware): any of them inside a sentence is set aside
  // before a rule runs and put back after, so none is ever changed ("DAC (5.1.3)", "15.2's driver" stay). The
  // presentations carry their run's own (present.typed); the rest is the project's and the runs list's.
  let typedKey = null, typedList = [];
  // (each also as the program writes it inside a sentence, its first letter lower-cased: "against tap L2")
  // (app/shown.py TYPED_HOLD: a figure or a bracket, or a word an earlier version's stored sentence holds)
  const typedOf = (x) => (typeof x === 'string' && /[\d()[\]]|\b(?:[Kk]ept|[Kk]eep|[Ll]ive|LR|[Ss]etup)\b|The two peaks|Burst squashed by|none found/.test(x) && x.trim().length > 1
    ? [x.trim()].concat(/^[A-Z]/.test(x.trim()) ? [x.trim().charAt(0).toLowerCase() + x.trim().slice(1)] : []) : []);
  P.typedNow = () => {
    const st = QA.S.server || {}, res = QA.S.results || {};
    const key = [st, (st.runs || []).length, Object.keys(res).map((k) => (res[k] || {}).runId).join()];
    if (typedKey && key.every((x, i) => x === typedKey[i])) return typedList;
    const S = st.settings || {}, d = S.dac || {}, sd = st.dac || {};
    let xs = [].concat(typedOf((st.project || {}).name), typedOf((S.session || {}).device), typedOf((S.session || {}).name),
      ['shows', 'shownFilter', 'shownMode', 'shownFirmware', 'volume', 'shownRate', 'supply', 'computer', 'output', 'control'].reduce((a, k) => a.concat(typedOf(d[k])), []),
      typedOf((sd.device || {}).name), (sd.devices || []).reduce((a, x) => a.concat(typedOf(x.name)), []),
      (st.runs || []).reduce((a, r) => a.concat(typedOf(r.name), typedOf(r.note), typedOf(r.device), typedOf((r.recipe || {}).name)), []),
      // (the project's other fields and the names of what a run plays or reads, as present.own_words takes them)
      ['model', 'serial', 'tubes', 'operator', 'notes'].reduce((a, k) => a.concat(typedOf((S.session || {})[k])), []),
      typedOf((S.gen || {}).file), typedOf(String((S.gen || {}).file || '').split('/').pop()), typedOf(d.dsdFile), typedOf(String(d.dsdFile || '').split('/').pop()), typedOf(d.profile), typedOf((S.trend || {}).what), typedOf((S.analyzer || {}).demoDevice));
    Object.keys(res).forEach((k) => { const pr = res[k] && res[k].present; if (pr && Array.isArray(pr.typed)) pr.typed.forEach((x) => { if (typeof x === 'string' && x.trim().length > 1) xs.push(x.trim()); }); });    // (the run's own, typed by origin: fix 2, item 10)
    typedKey = key; typedList = xs.filter((x, i, a) => a.indexOf(x) === i).sort((a, b) => b.length - a.length);
    return typedList;
  };
  // (a person's word is held back only where the pass would itself change it, "Tap L2", never "10", and only where it
  // stands whole, never inside a longer word or number: app/shown.py held_back)
  const typedRx = {};
  let typedSeq = 0;
  P.asTyped = (fn) => {
    const changes = new Map();
    return function (...args) {
      const at = typeof args[0] === 'string' || args.length < 2 ? 0 : 1, kept = [];
      let t = String(args[at] === null || args[at] === undefined ? '' : args[at]);
      const alters = (x) => {
        const k = (at ? args[0] + '\u0001' : '') + x;
        if (!changes.has(k)) { const a = args.slice(); a[at] = x; changes.set(k, String(fn.apply(this, a)) !== x); }
        return changes.get(k);
      };
      P.typedNow().forEach((x) => {
        if (!x || t.indexOf(x) < 0 || !alters(x)) return;
        const rx = typedRx[x] || (typedRx[x] = new RegExp('(?<![\\w.])' + x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\w])', 'g'));
        rx.lastIndex = 0;
        if (!rx.test(t)) return;
        rx.lastIndex = 0;
        // (a mark of its own in every call, so a pass called inside another never takes the outer one's for its own)
        const c = String.fromCharCode(0xe100 + (typedSeq++ % 0x100)), mark = '\ue000' + c + '\ue001';
        t = t.replace(rx, () => mark); kept.push([c, x]);
      });
      if (!kept.length) return fn.apply(this, args);
      args[at] = t;
      const back = {}; kept.forEach(([c, x]) => { back[c] = x; });
      return String(fn.apply(this, args)).replace(/\ue000([\ue100-\ue1ff])\ue001/g, (m, c) => (c in back ? back[c] : m));
    };
  };
  P.named = (page, text) => {
    const p = P.of(page);
    // (the window's plain words first, for every page: a standard's level code and a function's name never shown)
    let t = page === 'dac' ? P.checkPlain(P.plain(String(text || ''))) : P.plain(String(text || ''));
    if (!p || p.source !== 'dac') return t;            // (an analogue run's tone has no code: its words stand)
    // (one pass over the text, the longest code first: a code is put as its name once, and never inside a name already
    // said there: "digital zero" stays itself, never "digital digital zero")
    // (a sweep names its parts, the rest their stimuli: a level sweep's "lvl:0" is its 0 dBFS step)
    const ss = (p.stimuli || []).concat(p.parts || []).filter((s, i, a) => s && s.id && s.name && a.findIndex((x) => x && x.id === s.id) === i).slice().sort((a, b) => b.id.length - a.id.length);
    if (!ss.length) return t;
    // (a code whose level the run's words kept with a true minus, "dsd:lvl:−30", is the same code)
    const rx = new RegExp('(^|[^\\w-])(' + ss.map((s) => s.id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/-(?=\d)/g, '[-−]')).join('|') + ')(?![\\w-])(?![ \\u00a0](?:dB[\\w ]*|[kM]?Hz|[mµ]?V|%|ppm|ps)(?![\\w]))', 'g');     // (a figure with its unit is a figure, never a code: "−1 dBFS")
    return t.replace(rx, (all, pre, id0, at) => {
      const id = id0.replace(/−/g, '-'), s = ss.find((x) => x.id === id), name = s ? s.name : id0, start = at + pre.length;
      // (a part whose code is a word, "floor", "square": named only where the words name a part, never "the floor")
      if (WORD_CODES.indexOf(id) >= 0 && t.trim() !== id && !/(?:record of|records of|around|parts?|played|at|Signal|Points of|Digest of|Level figures of|line of) $/.test(t.slice(0, start)) && t.charAt(start + id.length) !== ':') return all;
      // (a one-letter code, the dither check's "n": named only where the words name a signal, never a person's own word
      // or a letter of a formula)
      if (id.length < 2 && !/(?:record of|records of|around|Signal|Points of|Digest of|Level figures of) $/.test(t.slice(0, start))) return all;
      // (the words of its own name before it already there: "digital zero" stays itself)
      for (let k = name.indexOf(id, 1); k > 0; k = name.indexOf(id, k + 1)) if (t.slice(Math.max(0, start - k), start).toLowerCase() === name.slice(0, k).toLowerCase()) return all;
      return pre + name;
    });
  };

  // words as the page prints them: a standard named without its clause numbers, no design reference in brackets
  // (present.public, the same rule)
  // The clause and section numbers a run's kept words can hold, as earlier releases wrote them (present.STORED_SECTIONS,
  // the same list): taken out only where no word says what the number is, so a version alone in brackets ("(1.0.0)") or a
  // figure ("(2.83)") is never taken out of the words
  // the rows of a run's record that hold a person's own words or a name the system gave (present.TYPED_ROWS, the same)
  P.TYPED_ROWS = ["Device", "The device's identifier", "Playback mode", "The DAC's supply", "The computer",
    'System version', "The device's connection", 'Rate the DAC shows', 'Format the DAC shows', 'Volume as set',
    'What the DAC shows and how it is set', "What the DAC shows and how it is set (the DAC's settings)",
    "Volume as set (the DAC's settings)", 'Answers', "The DAC's settings",
    'DUT filter', 'DUT mode', 'DUT firmware', 'DUT filter, mode and firmware'];
  P.STORED_SECTIONS = ['2.2', '2.3', '2.5', '3.3', '3.4', '3.7', '3.9', '3.12.1', '3.12.2', '3.12.3', '3.13', '3.14', '4.1', '4.2', '4.3', '4.4', '4.5', '4.6', '5.1', '5.1.3', '5.2', '5.2.4', '5.2.5', '5.2.6', '5.2.7', '5.2.8', '5.2.9', '5.2.10', '5.2.11', '5.3', '5.4', '5.5', '5.5.2', '5.5.3', '6.1', '6.2', '6.2.1', '6.2.3', '6.2.3.1', '6.2.3.2', '6.2.4', '6.2.5', '6.2.6', '6.2.7', '6.2.8', '6.3.1', '6.3.2', '6.3.3', '6.3.4', '6.3.5', '6.3.6', '6.3.7', '6.4', '6.4.1', '6.4.2', '6.4.3', '6.4.4', '6.4.5', '6.5', '6.5.1', '6.5.2', '6.6', '6.6.7', '6.6.8', '6.7.3', '6.8.1', '6.8.2', '6.8.3', '6.8.4', '7.1', '7.2', '7.3', '7.4', '7.5', '7.6', '8.1', '8.2', '8.3', '8.4', '8.5', '8.6', '9.1', '9.2', '9.3', '9.5', '10.1', '10.2', '10.3', '10.4', '10.5', '11.1', '11.2', '12.1', '12.2', '12.3', '12.4', '12.5', '12.6', '12.7', '12.8', '12.9', '12.10', '13.1', '14.5', '15.2'];
  const SEC = '(?:' + P.STORED_SECTIONS.slice().sort((x, y) => y.length - x.length).map((x) => x.replace(/\./g, '\\.')).join('|') + ')[a-z]?(?![\\d.]*\\d)';
  // (a clause of three parts or more: one naming a thing, "the 6.7.3 toggle", never a figure before its unit, "the 12.5 kHz")
  const SEC3 = '(?:' + P.STORED_SECTIONS.filter((x) => x.split('.').length > 2).sort((x, y) => y.length - x.length).map((x) => x.replace(/\./g, '\\.')).join('|') + ')[a-z]?(?![\\d.]*\\d)';
  const CITED = new RegExp('\\s*\\((?:(?:clauses? |section |design )(?:\\d+(?:\\.\\d+)*[a-z]?|\\d+\\.\\d+(?:\\.\\d+)* item \\d+)|' + SEC + '(?: item \\d+| S\\d+)?)(?:[;,] (?:' + SEC + '(?: item \\d+)?))*\\)|\\s*\\(SB [A-Z](?:\\.\\d+)*\\)', 'g');
  const CLAUSE = /\b(AES17|IEC 60268-3|BS\.468)((?:-\d+)?)\s\d+(?:\.\d+)+[a-z]?(?:(?:,| and) \d+(?:\.\d+)+[a-z]?)*/g;
  const DECIDED = /\s*\((?:design\s+)?(?:Decision|Appendix)\s+\d+[^)]*\)/g, CLAUSE_OF = /\bclauses?\s\d+(?:\.\d+)*[a-z]?(?:(?:,| and) \d+(?:\.\d+)*[a-z]?)*/g, CODE = /\b[KX]\d{1,2}\b\s*/g;
  const CITED_TAIL = new RegExp(',\\s(?:clauses?\\s)?(?:' + SEC + '|SB [A-Z](?:\\.\\d+)*)(?=\\))', 'g'), NAMED_BY = new RegExp("(?:(?<='s )|(?<=the ))" + SEC3 + ' (?=[a-z])', 'g');
  const SECTION_OWNS = new RegExp('\\b' + SEC + "'s (?=\\d)", 'g');        // (present._SECTION_OWNS)
  const PAGE_REF = /\s*\[[A-Z][^\]]*?\bpp?\.\s?\d+[^\]]*\]/g, SECTION_SAYS = new RegExp('\\s*\\(' + SEC + ' (?:reads|item|items|and)\\b[^()]*\\)', 'g');
  // (and the producer's "cannot tell" in the page's word, as dac.names.said_words has it)
  // (present._SECTION_WORDS: a design section or a check's code where the words name a thing, said as the thing)
  // (present._SECTION_WORDS, rule for rule: tests/fixtures/present/public_cases.json holds both sides to one table)
  const SECTION_WORDS = [[new RegExp('(low-pass(?: of 30 dB per octave)?) of ' + SEC + '(?![\\d.]|\\s?[kM]?Hz)', 'g'), '$1'],
    [new RegExp('\\bfound as L1 is(?: \\(' + SEC + '\\))?:', 'g'), 'found the way the maximum input level is found:'],
    [new RegExp('\\(as ' + SEC + ' for a DAC\\b', 'g'), '(as for a DAC'], [/\bK3 for DSD: not shown: K3 is not optional for DSD \(\d+(?:\.\d+)* S\d+\), and no low-pass comparison was made in this run/g, 'The comparison through a low-pass, required for DSD, was not made in this run'],
    [/\b[Dd]eparts from \d+(?:\.\d+)+: K3 is not optional for DSD \(\d+(?:\.\d+)* S\d+\)/g, 'The comparison through a low-pass is required for DSD'],
    [/\bK3 is not optional for DSD \(\d+(?:\.\d+)* S\d+\)/g, 'The comparison through a low-pass is required for DSD'],
    [/\bK3 for DSD: not shown \(no low-pass comparison in this run\)/g, 'The comparison through a low-pass, required for DSD, was not made in this run'],
    [new RegExp('\\bthe gate of ' + SEC + ' does not apply', 'g'), "the clock's gate does not apply"],
    [new RegExp('\\(' + SEC + ' does not measure its response', 'g'), '(the characterisation does not measure its response'],
    [new RegExp('\\b' + SEC + ' does not measure its response', 'g'), 'the characterisation does not measure its response'],
    [new RegExp('(?<=Departures), ' + SEC, 'g'), ''],
    [/\bK3 for DSD: not shown: /g, 'The comparison through a low-pass, required for DSD: not shown: '],
    [new RegExp('^' + SEC + ': (?=[A-Za-z])', 'g'), ''], [new RegExp('(?<=from )' + SEC + ': (?=[A-Za-z])', 'g'), 'the standard: '],
    [/\breason not recorded: (?=The comparison through a low-pass)/g, ''], [/\bit stays: the DAC's own\b/g, 'it stays as the profile changes']];
  P.public = (t) => SECTION_WORDS.reduce((a, [rx, put]) => a.replace(rx, put), String(t)).replace(/\b([Cc])annot tell\b/g, (m, c) => (c === 'C' ? 'I' : 'i') + 'nconclusive').replace(PAGE_REF, '').replace(SECTION_SAYS, '').replace(DECIDED, '').replace(CITED_TAIL, '').replace(CITED, '').replace(CLAUSE, '$1$2').replace(SECTION_OWNS, 'the ').replace(NAMED_BY, '').replace(CLAUSE_OF, 'the standard').replace(CODE, '');
  // a reading's label or note in a bench user's words where the record names its method in the program's own terms,
  // and a level relative to L1 said as what L1 is (the record itself keeps its words)
  // a path check by the name the check page gives it (dac.names.CHECKS through FAMILIES, the same: a test holds them
  // equal), where a run's kept words name it by its own: "In this run, confirmed: level", "Continuity failed: Continuity: …"
  P.CHECK_NAMES = {"K1": "Analyzer's share of each reading", "K2": "Same harmonics on two input ranges", "K3 with and without": "Same readings through a low-pass", "K3 for DSD": "Same readings through a low-pass", "K4": "Known distortion read back", "K5 two methods": "Figures: FFT vs filters", "K5 split": "Tones plus noise equal the total", "K8": "Power vs synchronous averaging", "two two-clock methods": "Harmonics: resampled vs not", "readback": "Device reports the format sent", "rate": "DAC runs at the rate sent", "level": "Output level vs maker and past runs", "word length (toggle)": "Active word length (bit toggle)", "word length (sub-LSB tone)": "Sub-LSB tone", "word length (dither)": "Word-length reduction", "continuity": "Stream continuity", "channels": "Channel identification", "dop": "DSD decoding", "de-emphasis": "De-emphasis", "bit for bit": "Bit-perfect", "staircase monotonic": "Monotonicity", "DSD profile check": "DSD modulator behaves", "lock and switching": "DSD locks and stays locked"};
  const CK_KEYS = Object.keys(P.CHECK_NAMES).sort((x, y) => y.length - x.length), ckRx = (k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const CK_ANY = '(' + CK_KEYS.map(ckRx).join('|') + ')';
  const ckName = (k) => P.CHECK_NAMES[k] || P.CHECK_NAMES[CK_KEYS.find((x) => x.toLowerCase() === String(k).toLowerCase())] || k;
  P.checkNames = (t) => String(t)
    // (a run that played DSD from test files, app/dsdfiles.py: its decoding check's sentences begin with the check's name)
    .replace(/\b[Dd]op(?: (failed|inconclusive|not shown|confirmed|cannot tell|not checked): |: (failed|inconclusive|not shown|confirmed|cannot tell|not checked)\. )(?:DSD decoding(?: failed)?: |(?=The DAC decodes the DSD stream: ))/g,
      (m, a, b) => 'DSD decoding ' + (a || b) + ': ')
    // (a check kept by its code and its producer's words, "K2 two ranges (t1) not shown: …": by its page name)
    .replace(/(^|[.!✗] |\| )(K\d+)((?: [^:()|]*?)?)( \([^()]*\))? (failed|inconclusive|not shown|confirmed|cannot tell|not checked)(: )/g,
      (m, pre, k, rest, br, w, c) => pre + (P.CHECK_NAMES[(k + rest).trim()] || P.CHECK_NAMES[k] || (k + rest)) + (br || '') + ' ' + w + c)
    // (a kept line of verdicts: each check in it by its page name)
    .replace(/\bIn this run, ([^.|]*)\./g, (m, body) => 'In this run, ' + body.split('; ').map((part) => { const i = part.indexOf(': '); return i < 0 ? part
      : part.slice(0, i + 2) + part.slice(i + 2).split(', ').map((x) => ckName(x.trim())).join(', '); }).join('; ') + '.')
    // (a flag that names its check twice, "Continuity failed: Continuity: left: …": once, by the page's name)
    .replace(new RegExp('(^|[.!✗] |\\| )' + CK_ANY + ' (failed|inconclusive|not shown|confirmed|cannot tell|not checked)(: )(?:' + CK_ANY + ': )?', 'gi'),
      (m, pre, k, w, c) => pre + ckName(k) + ' ' + w.toLowerCase() + c)
    // (a verdict's word first, then the check: "Failed: Continuity: …"; a check's word said, then its name again:
    // "continuity: failed. Continuity: …": each by the page's name, once)
    .replace(new RegExp('\\b(Failed|Inconclusive|Not shown|Confirmed|Cannot tell|Not checked): ' + CK_ANY + ': ', 'gi'), (m, w, k) => w + ': ' + ckName(k) + ': ')
    .replace(new RegExp('\\b' + CK_ANY + ': (failed|inconclusive|not shown|confirmed|cannot tell|not checked)\\. ' + CK_ANY + ': ', 'gi'), (m, k, w) => ckName(k) + ' ' + w + ': ');
  // The words a run, a record or the project's log stored before 0.38.0 for what was stored, said "saved" as today's
  // words say it (the owner's "Saved instead of kept" of 16 December 2026; app/shown.py STORED_SAVED, the same rules in
  // the same order); nothing stored is rewritten. P.savedWords: those alone (the project's log, a run's notes)
  const STORED_SAVED = [
    [/\bthe last blocks are kept\b/g, 'the last blocks are saved'],
    [/\bwhat was recorded is kept\b/g, 'what was recorded is saved'],
    [/\bthe readings so far are kept\b/g, 'the readings so far are saved'],
    [/\bthe balanced-source pass is kept beside it\b/g, 'the balanced-source pass is saved beside it'],
    [/\bno harmonics kept\b/g, 'no harmonics saved'],
    [/\bkept as a number alone by the run that read it\b/g, 'saved as a number alone by the run that read it'],
    [/\b(its noise|that point|its clip point) was not kept\b/g, '$1 was not saved'],
    [/\b([Nn])othing was kept(?=[.,]|(?![\s\S]))/g, '$1othing was saved'],
    [/\blabel could not be kept\b/g, 'label could not be saved'],
    [/\bin a run kept from before\b/g, 'in a run saved from before'],
    [/\bit was kept before\b/g, 'it was saved before'],
    [/\bwasn't kept with it\b/g, 'wasn\'t saved with it'],
    [/^Kept from live\b/g, 'Saved from live'],
    [/^Saved from live\b/g, 'Saved from continuous mode'],
    [/\bBaseline kept(?= for this analyzer|, flagged)/g, 'Baseline saved'],
    [/\b(No baseline could|The sequence run couldn't|the Repeat couldn't) be kept\b/g, '$1 be saved'],
    [/\bThe baseline wasn't kept\b/g, 'The baseline wasn\'t saved'],
    [/, nothing kept(?![\s\S])/g, ', nothing saved'],
    [/\band kept as (?=r\d)/g, 'and saved as '],
    [/\bfailed; kept as\b/g, 'failed; saved as'],
    [/\b(rounds?) kept \(/g, '$1 saved ('],
    [/\bthe old file is kept as\b/g, 'the old file is saved as'],
    [/\b(restore record is|the record is|session are) kept\b/g, '$1 saved'],
    [/\. Kept for this analyzer\./g, '. Saved for this analyzer.'],
    // (0.43.0, the owner's decided words: app/shown.py the same rules in the same order)
    [/\blive mode shows the ordinary average of each input\b/g, 'continuous mode shows the ordinary average of each input'],
    [/\bLive mode shows the ordinary average alone\b/g, 'Continuous mode shows the ordinary average alone'],
    [/\bWord-length reduction \(none found\)/g, 'Word-length reduction (No rounding detected)'],
    [/(?<![\w\u00c0-\u024f-])The two peaks(?![\w\u00c0-\u024f-])/g, 'Peak asymmetry'],
    [/(?<![\w\u00c0-\u024f-])Burst squashed by(?![\w\u00c0-\u024f-])/g, 'Burst compression'],
    // (0.79.0: the check of the decoded DSD tone and its reading, one name each on both routes)
    [/\bDoP decoding\b/g, 'DSD decoding'],
    [/\bDoP lock(?=: the decoded tone)/g, 'DSD lock'],
  ];
  const STORED_HINT = ['ept', 'from live', 'ive mode shows', 'none found', 'two peaks', 'squashed', 'DoP '];
  P.savedWords = (t) => (typeof t === 'string' && STORED_HINT.some((h) => t.indexOf(h) >= 0) ? STORED_SAVED.reduce((a, [rx, put]) => a.replace(rx, put), t) : t);
  // The project's log as earlier versions wrote it (app/shown.py STORED_LOG, the same forms in the same order): each
  // sentence the program wrote for what was stored, held whole from the entry's start; any other entry as stored
  const STORED_LOG = [
    [/^Kept from live\b/, 'Saved from live'],
    [/^Saved from live\b/, 'Saved from continuous mode'],
    [/^Baseline kept(?= for this analyzer at |, flagged: )/, 'Baseline saved'],
    [/^No baseline could be kept(?=: its noise or distortion reading is missing\.)/, 'No baseline could be saved'],
    [/^The baseline wasn't kept(?=: )/, 'The baseline wasn\'t saved'],
    [/^The sequence run couldn't be kept(?=: )/, 'The sequence run couldn\'t be saved'],
    [/^(Sequence \w+: .*, \d+ of \d+ steps? run, \d+ passed, \d+ failed); kept as (?=q\d+)/, '$1; saved as '],
    [/^(Sequence \w+: .*), nothing kept(?![\s\S])/, '$1, nothing saved'],
    [/^(Sequence \w+: .* at every level in turn, \d+ of \d+ rounds?) kept(?= \()/, '$1 saved'],
    [/^([^:]+: r\d+ recalculated(?: with .*)?) and kept as (?=r\d+(?![\s\S]))/, '$1 and saved as '],
    [/^([^:]+: the last full pass of the Repeat couldn't be) kept\b/, '$1 saved'],
    [/^(.*'s settings from an earlier session couldn't be put back: the record is) kept(?=, )/, '$1 saved'],
    [/^(.*'s settings from an earlier session are) kept(?= to be put )/, '$1 saved'],
    [/^(.* couldn't be given back cleanly \(.*\): .*\. Its restore record is) kept(?=\.(?![\s\S]))/, '$1 saved'],
    [/^(.* given back \(.*\): its settings couldn't be put back; the restore record is) kept(?=, and the guard keeps trying\.)/, '$1 saved'],
    [/^(The 384 kHz check, .*\.) Kept for this analyzer\.(?![\s\S])/, '$1 Saved for this analyzer.'],
    [/^((?:Waiting: |Continued by [^:]*: ).*?\bType .+?) to keep with the run(?=\.|, then Continue\.)/, '$1 to save with the run'],
    // (0.43.0, the owner's decided words: app/shown.py the same forms in the same order)
    [/^Live: (?=\S)/, 'Continuous mode: '],
    [/^Live stopped(?=: |(?![\s\S]))/, 'Continuous mode stopped'],
    [/^(Continuous mode stopped: .*): start live again(?![\s\S])/, '$1: start continuous mode again'],
    [/^(Outputs off: (?:.*, )?)live stopped(?=,|(?![\s\S]))/, '$1continuous mode stopped'],
    [/^Cleared as live mode started: /, 'Cleared as continuous mode started: '],
    [/^Live mode (lost data|caught a glitch): live (.+?)(?=, (?:left|right) input, |\.(?![\s\S]))/, 'Continuous mode $1: $2 in continuous mode'],
    [/^(A transient raised the input range: Noise & hum) live: /, '$1 in continuous mode: '],
    [/^(The input clipped|The analyzer's inputs read more than they take): live (.+?)(?=: |\.(?![\s\S]))/, '$1: $2 in continuous mode'],
    [/^(Cleared as .*? started: )Live mode (lost data|caught a glitch)\b/, '$1Continuous mode $2'],
    [/^(Cleared as .*? started: .*?, last in )live (.+?)(?= at \d\d:\d\d)/, '$1$2 in continuous mode'],
    [/^(Cleared as .*? started: )Live stopped\b/, '$1Continuous mode stopped'],
    [/^((?:Cleared as .*? started: )?(?:Continuous mode stopped: .*?)?)\bno live block within\b/, '$1no block from continuous mode within'],
    [/^([^:]+: )the setup ('.*'|".*") applied(?![\s\S])/, '$1the preset $2 applied'],
    [/^(?:Setup|Template) applied from (?=.*: \d+ settings)/, 'Project settings applied from '],
    [/^Saved as the template /, 'Project settings saved as '],
  ];
  const LOG_HINT = ['ept', 'eep', 'ive', 'setup', 'Setup', 'emplate'];
  // (a log entry's kind as shown: "live", which programs read and earlier versions stored, said "continuous": app/shown.py log_kind)
  P.logKind = (k) => (k === 'live' ? 'continuous' : k);
  P.savedLog = (t) => (typeof t === 'string' && LOG_HINT.some((h) => t.indexOf(h) >= 0) ? STORED_LOG.reduce((a, [rx, put]) => a.replace(rx, put), t) : t);
  const PLAIN = [...STORED_SAVED,
    // (a test condition a run had no entry for: said "not entered", with where it is entered; app/shown.py the same)
    [/(^|: |\. )([Tt])he room's temperature is not stated(?=$|[.,;:)])/g, "$1$2he room's temperature is not entered (Test conditions, DAC page)"],
    [/(^|: |\. )([Tt])he DAC's warm-up before measuring is not stated(?=$|[.,;:)])/g, "$1$2he DAC's warm-up is not entered (Test conditions, DAC page)"],
    [/(^|: |\. )([Tt])he DAC's supply is not stated(?=$|[.,;:)])/g, "$1$2he DAC's power supply is not entered (Test conditions, DAC page)"],
    [/(^|: |\. )([Tt])he DAC's emphasis setting is not stated(?=$|[.,;:)])/g, "$1$2he DAC's de-emphasis is not entered (DUT specifications, DAC page)"],
    // ("not judged" said one way, 0.39.0: the analyzer's own figure not known is its characterisation having none)
    [/(^|: |\. |, )([Tt])he analyzer's own figure is not known here(?=$|[.,;:)])/g, "$1$2he analyzer's characterisation has no figure for it"],
    [/, (?:the )?removed bins\b/g, ', brick-wall notch'], [/, out of band beside\b/g, ', wide band'], [/, beyond the band\b/g, ', wide band'],
    [/relative to an unverified input: the analyzer input's own polarity/g, "the analyzer input's own polarity"], [/\(?relative to an unverified input\)?/g, "analyzer input's polarity unverified"],
    [/dB re the total signal read through the same low-pass/g, 'dB of the whole signal, through the same filter'], [/dB re the total signal through the same band/g, 'dB of the whole signal in the same band'],
    // (a band by its codes in a run's kept words, as the Band setting names it; the At most setting by its name; a minus)
    [/ \(a clean clock's σ here: (about [^()]*)\)/g, "; a clean clock's σ here: $1"],     // (a bracket less deep: a run kept before it was said so)
    [/\bANSI S3\.22's criteria\b/g, (m, at) => (at === 0 ? 'The' : 'the') + ' criteria of ANSI S3.22'],     // (as the run stores it: said so where shown)
    [/\b20-30k\b/g, '20 Hz – 30 kHz'], [/\b20-80k\b/g, '20 Hz – 80 kHz'], [/\b22-22k\b/g, '22 Hz – 22 kHz'], [/\b10-24k\b/g, '10 Hz – 24 kHz'],
    [/\bthe At most you set, -?/g, (m) => 'the level you set under Stop generator level, ' + (/-$/.test(m) ? '−' : '')], [/\bwith the At most you set at -?/g, (m) => 'with the level under Stop generator level at ' + (/-$/.test(m) ? '−' : '')],
    [/(^|[\s(])-(\d+(?:\.\d+)?[ \u00a0](?:dB|dBV|dBu|dBFS|V|mV|Hz|kHz|%)\b)/g, '$1−$2'],
    [/\bhave pilots or a block check that could not tell\b/g, 'could not be told either way by their timing tones or block check'],
    // (the standard's maximum input level, as the check page names it, before its code is taken off)
    [/\bMaximum input level \((?:L1|by the method of AES17)\)/g, 'Maximum input level'], [/\bMaximum output level \(L2\)/g, 'Maximum output level'],
    // (a run kept with the sentence of what its route checks, then what this run found: what it found, alone)
    [/\s*Path checked for [^.]*\.(?=\s*In this run, )/g, ''],
    [/\bpilot(?:s| tones)\b/g, 'timing tones'], [/\bpilot(?: tone)?\b/g, 'timing tone'],         // the tones that time a record, as the Guide names them
    // (the program's own word for a recording timed against the DAC's clock: said as that)
    [/\bthe capture was not brought onto the DAC's grid\b/g, "the recording could not be timed against the DAC's clock"],
    [/\bnot brought onto the DAC's grid\b/g, "not timed against the DAC's clock"], [/\bnot analysed onto the DAC's grid\b/g, "not analysed against the DAC's clock"],
    [new RegExp('\\bof ' + SEC + "['’]s third way\\b", 'g'), 'of the dither check'],          // a run kept before its words lost the design's section
    // (a step named by its level: never "the the maximum input level step")
    // (a design or clause number said as what it is, never the number)
    [new RegExp('\\(its characterisation, ' + SEC + ', holds no such figure\\)', 'g'), '(its characterisation holds no such figure)'],
    [new RegExp('\\b' + SEC3 + ' allows\\b', 'g'), 'the standard allows'], [/\bL2 of the (L|R) channel itself/g, 'the maximum output level of the $1 channel itself'],
    // (a clause number alone in brackets, or opening them before ":", or before "'s": never a file name, a version, a figure)
    [new RegExp('\\s*\\((?:AES17(?:-2020)? )?' + SEC + '\\)', 'g'), ''], [new RegExp('\\((?:AES17(?:-2020)? )?' + SEC + ':\\s*', 'g'), '('],
    [new RegExp("(^|[\\s(])(?:AES17(?:-2020)? )?" + SEC + "'s\\b", 'g'), "$1the standard's"],
    [/\bthe [−+-]?0(?:\.0+)?[ \u00a0]dB re L1 step\b/g, 'the step at the maximum input level'], [/\bthe ([−+-]?\d+(?:\.\d+)?)[ \u00a0]dB re L1 step\b/g, 'the step $1 dB from the maximum input level'],
    [/\bat [−+-]?0(?:\.0+)?[ \u00a0]dB re L1\b/g, 'at the maximum input level'], [/(?<![\d.,])[−+-]?0(?:\.0+)?[ \u00a0]dB re L1\b/g, 'the maximum input level'], [/(?<![\d.,])([−+-]?\d+(?:\.\d+)?)[ \u00a0]dB re L1\b/g, '$1 dB from the maximum input level'],
    // the maximum output level (L2) and any other level said against L1 or L2: their meaning, never the codes
    [/(?<![\d.,])[−+-]?0(?:\.0+)?[ \u00a0]dB re L2\b/g, 'the maximum output level'], [/(?<![\d.,])([−+-]?\d+(?:\.\d+)?)[ \u00a0]dB re L2\b/g, '$1 dB from the maximum output level'],
    [/\bdB re L1\b/g, 'dB from the maximum input level'], [/\bdB re L2\b/g, 'dB from the maximum output level'],
    [/\bre L1\b/g, 'from the maximum input level'], [/\bre L2\b/g, 're maximum output level'],
    [/\brelative to L1\b/g, 'relative to the maximum input level'], [/\brelative to L2\b/g, 'relative to the maximum output level'],
    // (a setting's or a function's own name in the words a run kept: left out, the words round it kept)
    [/\s*\(dac\.levels\.full_scale\)/g, ''], [new RegExp('\\s*\\((?:design )?' + SEC + ' S\\d+\\)', 'g'), ''], [/\s*\(set dac\.foldingRate for an oversampling DAC\)/g, ''],
    // (and the standard's codes for the two levels wherever else they stand, as the check page says them)
    [/\bL2 at L1\b/g, 'the maximum output level'], [/\s*\(L[12]\)/g, ''], [/\bL1\b/g, 'the maximum input level'], [/\bL2\b/g, 'the maximum output level'],
    [/\bthe the\b/g, 'the'],
    [/\b(\d+)(?:, (\d+)){3,}\b/g, (m) => { const xs = m.split(', ').map(Number); return xs.every((x, i) => x === xs[0] + i) ? xs[0] + ' to ' + xs[xs.length - 1] : m; }]];
  P.plain = (t) => P.checkNames(PLAIN.reduce((a, [rx, put]) => a.replace(rx, put), String(t)));
  // (the plain pass without the stored-words rules: a log line's other words, its stored words left to P.savedLog)
  const PLAIN_BARE = PLAIN.slice(STORED_SAVED.length);
  P.plainBare = (t) => P.checkNames(PLAIN_BARE.reduce((a, [rx, put]) => a.replace(rx, put), String(t)));
  // a level's code in the words a run kept, where the run's own stimuli are not to hand (a run in the history that is
  // not on show): said as the level it is, the way the run's page names it ("dsd:lvl:-30": −30 dB SA-CD)
  // a tone's code said as what it played (dac/aes17 and app/dacsource define them): "dsd:t20" and "dsd:lvl:−30" are
  // absolute levels in dB SA-CD; "pcm:t0" PCM full scale on the DSD stream; "t60" the tone 60 dB under the maximum
  // input level and "lvl:−20" the step 20 dB under it, said in dBFS from the run's own maximum input level (`l1`,
  // dBFS) where it is given, else by how far under that level they were
  const dbfs = (v) => { const x = Math.round(v * 100) / 100 + 0; return (x > 0 ? '+' : x < 0 ? '−' : '') + String(Math.abs(x)) + ' dBFS'; };
  const underL1 = (v, l1) => (Number.isFinite(l1) ? dbfs(l1 + v) : v === 0 ? 'the maximum input level' : String(Math.abs(v)) + ' dB ' + (v < 0 ? 'under' : 'over') + ' the maximum input level');
  // a part of a DAC run by its plain words (app.dacsource._SIMPLE_PART_WORDS, the same: a test holds them equal)
  P.PART_WORDS = {"left": "Left channel", "right": "Right channel", "ratecheck": "Rate check", "zero": "Silence (idle noise)", "zero:codes": "Silence (all-zero codes)", "silence": "Silence (DSD silence pattern)", "sublsb": "Tone under one LSB", "n1": "Word length, dithered at N + 1 bits", "n": "Word length, dithered at N bits", "lowbits:offset": "Low bits, on an offset", "lowbits:plain": "Low bits", "sigmod": "Signal modulation noise", "noise:periodic": "Out-of-band noise", "wide": "One high tone, seen wide", "peaks:ref": "Peaks between samples, reference", "impulse": "Impulse", "square": "Square wave", "over": "Over full scale", "lowtone": "Low-level tone", "staircase": "Staircase", "slow": "Slow sweep", "slow:under": "Slow sweep under a tone", "floor": "Noise floor under a tone", "trunc": "Truncation", "irsweep": "Impulse and step sweep", "jtest": "J-test", "jtest:control": "J-test, its control", "pol": "Polarity", "pol:two-tone": "Polarity, two tones", "pol:burst": "Polarity, burst", "multitone": "Multitone", "pair:hf": "Two tones, high-frequency pair", "pair:mod": "Two tones, modulation pair", "threetone": "Three tones"};
  const PART_RX = new RegExp('\\b(record of|read on|played on|on part|part) (?:(dsd|pcm):)?(' + Object.keys(P.PART_WORDS).sort((x, y) => y.length - x.length).map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')(?![\\w-]|:\\S)', 'g');
  // (and a part named alone between a check's word and what was found: "failed: sigmod: the block check …")
  const PART_ALONE = new RegExp('(: )(?:(dsd|pcm):)?(' + Object.keys(P.PART_WORDS).filter((k) => /[:\d]|^[a-z]+[a-z]{3,}$/.test(k) && !/^(?:left|right|zero|silence|impulse|square|staircase|floor|over|wide|slow|multitone)$/.test(k)).map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')(?=: )', 'g');
  const partSaid = (t) => t.replace(PART_ALONE, (m, pre, fmt, k) => pre + (fmt ? fmt.toUpperCase() + ' ' : '') + P.PART_WORDS[k].charAt(0).toLowerCase() + P.PART_WORDS[k].slice(1)).replace(PART_RX, (m, pre, fmt, k) => pre + ' ' + (fmt === 'pcm' ? 'the PCM ' : fmt === 'dsd' ? 'the DSD ' : 'the ') + P.PART_WORDS[k].charAt(0).toLowerCase() + P.PART_WORDS[k].slice(1));
  // an intermodulation pair's code as the pair it is (app.dacsource.part_words, the same rule): "pair 19-20k" reads
  // "pair of 19 kHz and 20 kHz", a pair's kHz written once at its end for both where the first is the lower
  P.pairSaid = (t) => String(t).replace(/\bpair (\d[\d.]*k?)-(\d[\d.]*k?)(?![\w-])/g, (m, a, b) => {
    if (/k$/i.test(b) && !/k$/i.test(a) && +a <= +b.slice(0, -1)) a += 'k';
    const hz = (x) => { const v = /k$/i.test(x) ? +x.slice(0, -1) * 1000 : +x; return v >= 1000 ? QA.sig(v / 1000, 4) + ' kHz' : QA.sig(v, 4) + ' Hz'; };
    return 'pair of ' + hz(a) + ' and ' + hz(b);
  });
  // a sample format a device reports, in words (present_check.sample_words, the same): "int24" as "24-bit integer"
  P.sampleWords = (physical, width) => {
    const m = /^(int|float)(\d+)$/.exec(String(physical || ''));
    let said = m ? m[2] + '-bit ' + (m[1] === 'int' ? 'integer' : 'floating point') : String(physical || 'format not named');
    if (Number.isFinite(+width) && width !== null && width !== '' && !(m && +m[2] === +width)) said += ', ' + (+width) + ' bits used';
    return said;
  };
  P.readbackWords = (rb) => (+rb.rate >= 1000 ? QA.sig(+rb.rate / 1000, 6) + ' kHz' : QA.sig(+rb.rate, 6) + ' Hz') + ', ' + P.sampleWords(rb.physical, rb.width);
  P.codeWords = (t, l1) => partSaid(String(t)).replace(/\bdsd:lvl:([−-]?\d+(?:\.\d+)?)\b/g, (m, v) => { const x = +v.replace('−', '-'); return (x > 0 ? '+' : '') + v.replace('-', '−') + ' dB SA-CD'; })
    .replace(/\bPCM full scale read on pcm:t0\b/g, 'PCM full scale read on a PCM tone at full scale').replace(/\bpcm:t0\b/g, 'a PCM tone at full scale').replace(/\bpcm:t(\d{1,3})\b/g, (m, v) => 'PCM at −' + v + ' dBFS')
    .replace(/(^|[^\w:-])lvl:([−-]?\d+(?:\.\d+)?)\b/g, (m, pre, v) => pre + underL1(+v.replace('−', '-'), l1))
    .replace(/\bdsd:t(\d{1,3})\b/g, (m, v) => (+v ? '−' + v : '0') + ' dB SA-CD').replace(/(^|[^\w:-])t(\d{1,3})\b/g, (m, pre, v) => pre + underL1(-v, l1));
  // a band a DAC run kept as reaching 100 kHz, named by what its capture read (present._reach_named, the same rule):
  // with the run's results, to the capture's reach (0.45 of its rate) where that is less; without them (a run in the
  // history, not shown), from its lower edge up, never a top it may not have read; what the stream carries as sent
  // keeps its words
  P.reach = (t, res) => {
    const cap = (((res || {}).dac || {}).record || {}).capture, hz = cap && +cap.nominalHz, reach = Number.isFinite(hz) && hz > 0 ? 0.45 * hz : null;
    if (res && (!reach || reach >= 100000)) return String(t);
    const top = reach ? QA.sig(reach / 1000, 3) + ' kHz' : null;
    return String(t).split('; ').map((x) => (/\bwhole\b/.test(x) ? x
      : x.replace(/\b(\d+(?:\.\d+)?)( kHz)? to 100 kHz\b/g, (m, a, k) => (top ? a + (k || ' kHz') + ' to ' + top : 'above ' + a + (k || ' kHz'))))).join('; ');
  };
  // whether a run played through the DAC, by its own record: its runs-list entry says so (since 0.17.1), else its own
  // results where they are to hand (res: the results, or the page's entry holding them), a page only a DAC plays, a
  // page no DAC plays or a device named; else null (an older entry not shown: not said)
  P.runDac = (r, res) => {
    const x = res && res.results && !res.dac ? res.results : res, ONLY = (QA.DAC_ONLY || ['dac', 'nmod', 'oob', 'lowlevel', 'jtest', 'impulse']);
    const CAP = (QA.DAC_CAPABLE || ['thd', 'noise', 'tvf', 'tvl', 'xtalk', 'imd', 'trend']);
    return r.dac === true || ONLY.indexOf(r.meas) >= 0 ? true : x ? !!x.dac
      : CAP.indexOf(r.meas) < 0 || r.dut === 'device' || r.dut === 'jig' ? false : null;
  };
  // the maximum input level a run's words are said from (dBFS), its own record's, or null
  P.runL1 = (res) => { const d = (res || {}).dac || {}, v = d.l1Dbfs !== undefined && d.l1Dbfs !== null ? d.l1Dbfs : (d.record || {}).l1Dbfs; return typeof v === 'number' && Number.isFinite(v) ? v : null; };
  // the check page's own words, after the shared ones (P.named applies them there): the standard's L1 and L2 and the
  // Scarlet Book's annex said as what they are; every other page keeps its words as they were
  const CHECK_PLAIN = [
    // (the standard's L1 and L2 as the page names them: the maximum input level, and the output there, the maximum output level)
    [/\bMaximum input level \(L1\)/g, 'Maximum input level'], [/\bMaximum output level \(L2\)/g, 'Maximum output level'],
    [/\s*\((?:L1|L2)\)/g, ''],
    // (the Scarlet Book's annex and a design section after a low-pass: the book named, the section left out)
    // (a record's word for a check kept with no reason of its own: its words say why, and the page gives the reason)
    [/\breason not recorded: /g, ''],
    [/\bSB D(?:\.\d+)+/g, 'the Scarlet Book'], [new RegExp('(low-pass(?: of 30 dB per octave)?) of ' + SEC + '(?![\\d.]|\\s?[kM]?Hz)', 'g'), '$1'],
    [/^L1\b/, 'The maximum input level'], [/^L2\b/, 'The maximum output level'], [/\bL1\b/g, 'the maximum input level'], [/\bL2\b/g, 'the maximum output level'], [/\bthe the\b/g, 'the'],
  ];
  P.checkPlain = (t) => CHECK_PLAIN.reduce((a, [rx, put]) => a.replace(rx, put), String(t));
  // (each of the window's word passes with a person's words set aside: see P.asTyped)
  ['public', 'plain', 'checkPlain', 'codeWords'].forEach((k) => { P[k] = P.asTyped(P[k]); });
  { const named0 = P.named; P.named = (page, text) => P.asTyped((t) => named0(page, t))(String(text === null || text === undefined ? '' : text)); }
  // a tile's words as this page prints them, its codes put as the stimuli they were
  const once = (t) => t.split(' · ').filter((x, i, a) => a.indexOf(x) === i).join(' · ');
  const tileWords = (page, html) => html.replace(/>([^<]+)</g, (all, txt) => '>' + once(P.named(page, P.plain(P.public(txt)))).replace(/\bDeparts from (AES17[^\s:]*)(:?)/g, (all, s, c) => (c ? 'Departs in part from ' + s + c : 'Departs from ' + s + ' in part')) + '<');

  // -- a figure's standing, each channel's own ------------------------------------------------------------------------------
  // a standing's mark and word, never a colour alone (one word per standing everywhere on the page)
  const STAND = { verified: ['s-ok', '✓'], measured: ['s-plain', ''], between: ['s-plain', '↔'], 'a bound': ['s-plain', '<'], 'below the noise': ['s-noise', '<'],
    'limited by the analyzer': ['s-warn', '◐'], 'limited by the test signal': ['s-warn', '◐'], 'limited by the window': ['s-warn', '◐'], 'not judged': ['s-plain', '○'],
    withheld: ['s-bad', '✗'], clipped: ['s-bad', '✗'], 'not measured': ['s-plain', '–'] };
  const standChip = (w, ch, words, sign) => { const s = STAND[w] || ['s-plain', '']; const mk = w === 'a bound' && sign ? sign : s[1]; return `<span class="stand ${s[0]}">${mk ? `<i aria-hidden="true">${esc(mk)}</i>` : ''}${ch ? `${QA.chSaid(ch)}: ` : ''}${esc(words || STAND_SAID[w] || w)}</span>`; };
  // a stored standing shown by the list's name for it (app/ui/terms.json, the state Below noise floor): its value unchanged
  const STAND_SAID = { 'below the noise': 'below noise floor' };
  // a bound's sign as its figure has it ('>' at least, '<' at most), for its standing's mark
  const signOf = (f, ch) => { const ks = ch ? [ch] : Object.keys(f.per || {}); const c = ks.map((k) => (f.per || {})[k] || {}).find((x) => x.bound === '<' || x.bound === '>' || x.bound === '≥'); return c ? c.bound : ''; };
  // the card's standing once: one word for both channels where it is true of both, else each channel's own
  // the channels of a figure, left before right and each way the same, in whatever order the run's record has them
  const CH_ORDER = ['L', 'R', 'L→R', 'R→L'];
  const inOrder = (per) => { const ks = Object.keys(per || {}); return ks.every((k) => CH_ORDER.indexOf(k) >= 0) ? ks.sort((a, b) => CH_ORDER.indexOf(a) - CH_ORDER.indexOf(b)) : ks; };
  const chips = (f, sweep) => {
    const s = f.said || {};
    // (a sweep page: every card its standing, an output in watts too)
    if (s.standing) return s.standing === 'measured' && !sweep && Object.keys(f.per || {}).every((ch) => !(f.per[ch] || {}).unit) ? '' : standChip(s.standing, '', s.words, signOf(f));
    return inOrder(s.per).filter((ch) => s.per[ch]).map((ch) => standChip(s.per[ch], ch === 'LR' ? '' : ch, (s.perWords || {})[ch], signOf(f, ch))).join('');
  };
  const stimName = (p, id) => { const s = (p.stimuli || []).find((x) => x.id === id); return s ? s.name : ''; };

  // the verdict the page's own limit gave, for the chip on the figure it graded: never a rule's or the curve's
  // (a run shown as measured shows the verdict saved with it, whatever the limits are now (0.44.0); a regrade on
  // request and a recalculation are today's, and need today's limits on)
  const savedShown = (r) => !!(r && r.analysis === 'as measured' && !r.gradedNow);
  const limitsShown = (r, S) => savedShown(r) || !!(S.limits && S.limits.on);
  const ownVerdict = (p, r) => {
    const g = p.grade, v = r && r.verdict, S = QA.settings() || {};
    if (!v || v.limitsOn === false || !limitsShown(r, S)) return null;
    if (!(v.more && v.more.length) && !v.curve) return v;                 // the page's own limit alone: its verdict as it is
    if (!g || !g.own) return null;
    return Object.assign({}, v, { pass: g.own !== 'fail', marginal: g.own === 'marginal', perChannel: g.channels || {}, more: undefined, curve: undefined });
  };
  // the page's own limit's verdict in the words its card gives it ("PASS on L", "PASS, marginal"): the card and the
  // box "This page's limit" say it alike
  P.gradeWord = (page, p0) => {
    const p = p0 || P.of(page), g = p && p.grade;
    if (!g || !g.own) return null;
    return g.own === 'fail' ? 'FAIL' : g.own === 'marginal' ? 'PASS, marginal' : g.own === 'partial' ? 'PASS on ' + (g.passOn || 'some channels') : 'PASS';
  };
  // the limit's grade of the figure it graded: PASS or FAIL, a limit's words alone
  const gradeChip = (p, f, r) => {
    const g = p.grade, v = ownVerdict(p, r), S = QA.settings() || {};
    // a limit no channel could be graded against: said on the figure it grades, each channel's words in its title (as
    // every tile said it)
    if (!(r && r.verdict) && r && r.ungraded && limitsShown(r, S) && f.id === (p.gradeFigure || (g && g.figure))) {
      const why = ['L', 'R'].filter((c) => r.ungraded[c]).map((c) => r.ungraded[c]).join(' ');
      return why ? `<span class="fv ungraded" tabindex="0" data-tip="${esc(why)}" aria-describedby="${QA.tipId(why)}">Not judged</span>` : '';
    }
    if (!g || !g.inForce || !v || (g.figure !== f.id && (g.figures || []).indexOf(f.id) < 0) || !g.own) return '';
    const w = [g.own === 'fail' ? 'fail' : 'pass', P.gradeWord(null, p)];
    // (the rule it was graded by, said with it: never today's limit row in its place)
    // (0.52.0) a figure printed onto its limit: the hover gives it with the decimals that show its side
    const near = Object.keys(g.atLimit || {}).map((c) => c + ' ' + g.atLimit[c]).join('; ');
    const rule = g.rule ? 'Limit check: ' + g.rule + (near ? '. Graded: ' + near : '') : '';
    return `<span class="fv ${w[0]}"${rule ? ` tabindex="0" data-tip="${esc(rule)}" aria-describedby="${QA.tipId(rule)}"` : ''}>${esc(w[1])}</span>`;
  };

  // How the results of a page are laid out (the preference `resultLayout` of GET /state): the cards in stacks, or a ledger, one result per row
  P.LAYOUTS = [{ v: 'columns', label: 'Stacked columns' }, { v: 'ledger', label: 'Ledger' }];
  P.resultLayout = () => (((QA.S.server || {}).prefs || {}).resultLayout === 'ledger' ? 'ledger' : 'columns');
  const ledger = () => P.resultLayout() === 'ledger';
  const gridClass = (page, n) => (ledger() ? ' ledger' : n === 4 ? ' four' : '') + (P.dacOnly(page) ? ' dac-only' : '');
  // (the first line of what the button Cards opens, on every page)
  const layoutChoice = P.layoutChoice = () => `<div class="cards-choose"><span class="cc-name">Result layout</span>${QA.infoBtn('result_layout', QA.about('Result layout'), { name: 'Result layout', key: 'prefs.resultLayout' })}`
    + QA.choice({ attrs: 'data-act="result-layout"', value: P.resultLayout(), options: P.LAYOUTS, name: 'Result layout', ck: 'result-layout' }).html + '</div>';
  // the columns of the ledger's figures, [[key, heading]]: those the page gives (the frequency response against IN R: "L over R" and "R, the
  // reference"; the part on the jig); the two directions where every result is read each way; else the channels, a figure of both in the first
  const WAYS = ['L→R', 'R→L'];
  const ledgerCols = (p, figs) => {
    const c = (p && p.columns) || [], own = c.length > 1 || (c.length === 1 && ['L', 'R', 'LR'].indexOf(c[0][0]) < 0);
    if (own) return c;
    const each = (figs || []).length && figs.every((f) => { const ks = Object.keys(f.per || {}); return ks.length && ks.every((k) => WAYS.indexOf(k) >= 0); });
    return each ? WAYS.map((w) => [w, w]) : [['L', 'Left / Both'], ['R', 'Right']];
  };
  // the ledger's heading, over its first row, for the eye alone: every figure says for itself, in words a screen reader has, its channel,
  // its direction or what else it is of (cellHtml)
  const ledgerHead = (cols) => `<div class="pc-key" aria-hidden="true"><span>Result</span><span class="pc-figs">${(cols || ledgerCols()).map((c) => `<span>${esc(c[1])}</span>`).join('')}</span><span>Status</span></div>`;
  // where a result's figures stand: each under the heading of its key ("right": the second's alone); one of both across the two; any
  // other (a direction, R−L, a count) is no column's: across the two, side by side
  const figsClass = (f, cols) => { const at = inOrder(f.per).map((k) => cols.findIndex((c) => c[0] === k)); return at.length === 1 && at[0] === 1 ? ' right' : at.length > 1 && (cols.length < 2 || at.some((i) => i < 0)) ? ' across' : ''; };

  // -- the cards: name and stimulus, each channel's figure, the standing once, a reason in a few words; the rest in Detail ----
  // a figure that is all zeros carries no sign ("−0.000" is drawn "0.000", as QA.m draws it); any other keeps its own
  // a DAC figure's unit is in its words, and its weighting after it: "−111 dBV CCIR-RMS"; the weighting may go to a line of its own, whole
  const QUALIFIED = /^(.*\d.* dB\S*) (CCIR-RMS|CCIR-ARM)$/;
  const wrapText = (v) => { const m = QUALIFIED.exec(v); return m ? `<span class="nw">${esc(m[1])}</span> <span class="tqual">${esc(m[2])}</span>` : esc(v); };
  const unsigned0 = (t) => String(t).replace(/(^|[\s(<>])[−-](0(?:\.0+)?)(?![\d.])/g, '$1$2');
  const cellHtml = (page, f, p) => inOrder(f.per).map((ch) => {
    const c = f.per[ch] || {}, v = unsigned0(String(c.text || '—').replace(/^([<>≥≤])(?=\S)/, '$1 '));
    const unit = c.unit && v !== '—' && v.indexOf(c.unit) < 0 && c.kind !== 'dac' && c.kind !== 'word' ? c.unit : '';
    // a dash's own reason beside it, unless the card says one or it only says the standing again (its chip says that)
    // ((0.52.0, G-c) nor where its chip says the same words: "R: no reading" once)
    const why = v === '—' && c.why && !(f.said && f.said.reason) && !(c.standing && String(c.why).indexOf(c.standing) >= 0)
      && !(f.said && f.said.perWords && f.said.perWords[ch] === String(c.why)) ? `<span class="tsub">${escNb(QA.present.named(page, P.public(c.why)))}</span>` : '';
    // (on a page only a DAC plays, where it was read and against what wraps in the card's width, never past it)
    // (cardWhere: words for the card alone, that a table's cell leaves out)
    const place = c.where || c.cardWhere, where = place && v !== '—' ? `<span class="tsub${P.dacOnly(page) ? ' wrap' : ''}">${escNb(place)}</span>` : '';
    const cols = (p || {}).columns || [], one = cols.length === 1 && ['L', 'R'].indexOf(cols[0][0]) < 0;     // (the part on the jig: no channel to badge)
    // (a channel's chip said by the channel's name, or by what its column is of: "L" read as a letter means nothing; a figure with no
    // chip says what it is of to a reader alone)
    const col = cols.length > 1 ? cols.find((c) => c[0] === ch && c[1] !== ch) : null, as = col ? col[1].replace(/\bL\b/g, 'left').replace(/\bR\b/g, 'right').replace(/^./, (x) => x.toUpperCase()) : '';
    const badge = f.count || one ? `<span class="sr">${esc(f.count ? 'Count' : cols[0][1])}: </span>` : `<span class="ch ${ch === 'L' ? 'l' : ch === 'R' ? 'r' : ch === 'LR' ? 'n both' : ch === 'L over R' ? 'n wide' : 'n'}">${QA.chSaid(ch, as)}</span>`;
    return `<div class="trow">${badge}<span class="tread"><span class="tfig nw"><span class="tval num${v === '—' ? ' dash' : ''}${QUALIFIED.test(v) ? ' of' : ''}">${wrapText(v)}</span>${unit ? `<span class="tunit">${esc(unit)}</span>` : ''}</span>${c.alt ? `<span class="tsub num">${escNb(unsigned0(c.alt))}</span>` : ''}${where}${why}${c.span && v !== '—' ? `<span class="tsub num">${esc(QA.present.named(page, P.public(c.span)))}</span>` : ''}</span></div>`;
  }).join('');
  const cardHtml = (page, p, f, r, editing, off, tiles, cols) => {
    const open = ui('presentDetail', page);
    const on = !!(open && open.run === runOf(page) && open.fig === f.id);
    const sn = stimName(p, f.stimulus);
    const toggle = editing ? toggleHtml(f, off) : '';
    // (what the card's note says already, said once: cardReason)
    const whole = f.said || {}, why = whole.cardReason === undefined ? whole.reason : whole.cardReason;
    const reason = why ? `<div class="pc-why">${escNb(QA.present.named(page, P.public(why)))}</div>` : '';
    const bad = Object.keys(f.per || {}).some((ch) => ['withheld', 'clipped'].indexOf((f.per[ch] || {}).standing) >= 0);
    // (its name: its hover line where the presentation gives one, reached by the keyboard, and its (i) beside it)
    // (its last word and its (i) kept on one line: a long name never leaves its (i) on a line of its own)
    const words = String(f.name).split(' '); let last = words.pop();
    // ("at 1 kHz", "at 0 dB SA-CD": the unit with its figure)
    for (let n = 1; n <= Math.min(3, words.length); n++) if (/<\/span>\S*$/.test(QA.keepUnits(esc(words.slice(-n).concat(last).join(' ')), true))) { last = words.splice(-n).concat(last).join(' '); break; }
    const info = f.topic ? QA.infoBtn(f.topic, 'About ' + f.name, { name: f.name }) : '';
    // (the (i) a button of its own beside the name, never inside the name the keyboard reaches; a word joiner keeps it
    // on the name's last line)
    // (the name the keyboard reaches is one element, its hover line on it, the whole name its label; the (i) a button of
    // its own after it, never inside it; the last word and the (i) held on one line by a span of their own)
    const tip = f.hover ? ` tabindex="0" data-tip="${esc(f.hover)}" aria-describedby="${QA.tipId(f.hover)}"` : '';
    const name = words.length
      // (the name the keyboard reaches says the whole name: its last word, drawn with the (i) on one line beside it, kept
      // in it for a reader and hidden from a reader where it is drawn)
      ? (f.hover ? `<span class="pc-namebox"><span class="pc-name"${tip}>${QA.keepUnits(esc(words.join(' ')), true)}<span class="sr"> ${esc(last)}</span></span> <span class="nw"><span class="pc-name-end" aria-hidden="true">${QA.keepUnits(esc(last), true)}</span>${info}</span></span>`
        : `<span class="pc-namebox"><span class="pc-name">${QA.keepUnits(esc(words.join(' ')), true)}</span> <span class="nw"><span class="pc-name-end">${QA.keepUnits(esc(last), true)}</span>${info}</span></span>`)
      : `<span class="pc-namebox"><span class="nw"><span class="pc-name"${tip}>${QA.keepUnits(esc(last), true)}</span>${info}</span></span>`;
    const stim = sn ? `<span class="pc-stim">· ${escNb(sn)}</span>` : '', grade = gradeChip(p, f, r), graded = grade && !/ungraded/.test(grade);
    // (0.52.0, G-a) where rounding hides on which side of the limit the figure lies, the line gives the figure graded with
    // the decimals that show it ("Limit check: THD+N, at most −80.02 dB · graded L −80.04 dB")
    const rule = graded && (p.grade || {}).rule ? `<div class="pc-rule muted">Limit check: ${escNb(p.grade.rule)}${Object.keys(p.grade.atLimit || {}).length ? escNb(' · graded ' + Object.keys(p.grade.atLimit).map((c) => c + ' ' + p.grade.atLimit[c]).join(', ')) : ''}</div>` : '';
    // (where its figure is read, said on the card where the page's figures are of two planes: an external gain typed)
    const note = f.note ? `<div class="pc-rule muted pc-note">${escNb(f.note)}</div>` : '';
    // (a limit's "Not judged" beside a standing of the same words: said once, with the limit's hover line; a standing has none)
    const s = f.said || {}, twice = grade && !graded && s.standing === 'not judged' && String(s.words || s.standing).toLowerCase() === 'not judged';
    const stands = `<span class="pc-stands">${twice ? '' : chips(f, tabled(p))}</span>`;
    const detail = tabled(p) || figureHtml(page, p, f, tiles) !== '' ? `<button type="button" class="pc-detail" data-act="present-detail" data-fig="${esc(f.id)}" aria-expanded="${on}" aria-label="Detail of ${esc(f.name)}">Detail ${on ? '▴' : '▸'}</button>` : '';
    const box = (cls, inner) => `<div class="pc${on ? ' on' : ''}${off ? ' off' : ''}${bad ? ' bad' : ''}${cls}" data-fig="${esc(f.id)}" data-tile="${esc(f.tile || '')}" role="group" aria-label="${esc(f.name + (sn ? ', ' + sn : ''))}">${inner}</div>`;
    // (the ledger's row: the same pieces, each in a column of its own; what is said of the figures directly under them)
    if (ledger()) {
      const said = rule + note + reason;
      return box(graded && p.grade.own === 'fail' ? ' fail' : '', `<div class="tile-head">${name}${stim}</div><div class="pc-read"><div class="pc-figs${figsClass(f, cols)}">${cellHtml(page, f, p)}</div>${said ? `<div class="pc-says">${said}</div>` : ''}</div>`
        + `<div class="pc-state">${grade}${stands}</div><div class="pc-acts">${toggle}${detail}</div>`);
    }
    // (what is said of its figures stands under them, over the foot, so that the foot is the last line of every card)
    return box('', `<div class="tile-head">${name}${stim}<span class="grow"></span>${grade}</div><div class="pc-figs">${cellHtml(page, f, p)}</div>${rule}${note}${reason}<div class="pc-foot">${stands}${toggle}${detail}</div>`);
  };
  // the figures with no reading at all, said in the one line of what wasn't measured: never one whose tile says something
  // beside its dashes (a foot: a repeatability, a method), which is drawn as the card it is, its foot in its Detail
  P.missing = (p, tiles) => (p.missing || []).filter((x) => {
    const f = (p.figures || []).find((y) => y.id === x.id), t = f && (tiles || []).find((y) => y.key === f.tile);
    return !(t && /<div class="tfoot[^"]*">[^<]*\S/.test(t.html));
  });
  // the run's lines in the history strip: the first two readings its page shows as cards (a card hidden with Cards is
  // not named), a line each, each whole; one too long for its line has its name shortened, never its figure, and is
  // given whole in its hover; [{text, title}]
  P.STRIP_CHARS = 28;
  // the words a name is shortened by, in order, where its line does not fit (a fixed list: never a cut mid-word)
  P.STRIP_SHORT = [['Dynamic range', 'Dyn. range'], ['Maximum', 'Max.'], ['Minimum', 'Min.'], ['Frequency response flatness', 'Flatness'], ['Frequency', 'Freq.'],
    ['Crosstalk', 'Xtalk'], ['effective number of bits', 'ENOB'], ['by the method of ', ''], [', at the maximum input level', ''],
    ['RMS level', 'RMS'], ['Extrapolated', 'Extrap.']];   // (0.24.0's longer names: each line measured whole at 1280)
  const STRIP_UNIT = /^(?:dB[\w-]*|[pnµmkM]?(?:V|W|Hz|Ω|s)|%|ppm|bits?|°)$/;
  P.stripLines = (parts, offs, budget) => {
    const n = budget || P.STRIP_CHARS, off = offs || [];
    return (parts || []).filter((x) => off.indexOf(x.id) < 0).slice(0, 2).map((x) => {
      const whole = x.name + ': ' + x.text;
      if (whole.length <= n) return { text: whole, title: whole };
      // (first the two channels as "117 / 116 dB", L first; then the words after the unit, a weighting or a detector,
      // "CCIR-RMS"; then the name by the fixed list. The name is never dropped, nor the figure or its unit)
      let fig = x.text, name = x.name;
      const two = /^L (.+?), R (.+)$/.exec(fig);
      if (two && !/ at | \(/.test(fig)) fig = two[1] + ' / ' + two[2];
      const fits = () => (name + ': ' + fig).length <= n;
      if (!fits()) {
        const w = fig.split(' ');
        const u = w.reduce((a, t, k) => (STRIP_UNIT.test(t) ? k : a), -1);
        if (u > 0 && u < w.length - 1 && !/ at | \(/.test(fig)) fig = w.slice(0, u + 1).join(' ');
      }
      P.STRIP_SHORT.forEach(([a, b]) => { if (!fits()) name = name.split(a).join(b); });
      return { text: name + ': ' + fig, title: whole };
    });
  };
  // (0.52.0) one choice of what shows, page by page, kept through a run: a card hidden with Cards on the run's cards, or
  // its tile hidden on the live tiles (continuous mode), is hidden on both
  P.offsOf = (page, p) => {
    const own = ui('cardsOff', page) || [], toff = ((QA.S.ui.tilesOff || {})[page]) || [];
    return own.concat(((p && p.figures) || []).filter((f) => f.card && f.tile && toff.indexOf(f.tile) >= 0 && own.indexOf(f.id) < 0).map((f) => f.id));
  };
  P.cardsOff = (page) => P.offsOf(page, P.of(page) || P.plannedOf(page));
  // (E, 0.39.0) what a run did not measure: on a page whose Test chooses it, the count and the choice that measures
  // every one (the names in the hover), with any left out for a reason of its own named with it
  const notRunHtml = (page, xs, said, one) => {
    const S = QA.settings() || {}, all = page === 'nmod' ? 'Both' : 'All', test = ['oob', 'lowlevel', 'nmod'].indexOf(page) >= 0 && S[page] && S[page].what !== all;
    if (!test) return `<div><b>Not measured in this run:</b> ${escNb(P.dacOnly(page) ? said(xs) : one(xs))}</div>`;
    const plain = xs.filter((x) => !x.why || /^not measured in this run$/i.test(x.why)), own = xs.filter((x) => plain.indexOf(x) < 0);
    const names = plain.map((x) => x.name || x).join(', ');
    return (plain.length ? `<div><b>Not measured in this run:</b> ${plain.length} result${plain.length === 1 ? '' : 's'}; Test: ${esc(all)} measures ${plain.length === 1 ? 'it' : 'them'}. ${QA.fold('notrun:' + page, 'Which', '<span class="fold-rest">' + escNb(names) + '</span>', 'inline')}</div>` : '')
      + (own.length ? `<div><b>Not measured:</b> ${escNb(said(own))}</div>` : '');
  };
  P.cards = (page, p, tiles) => {
    const offs = P.offsOf(page, p);
    const none = P.missing(p, tiles).map((x) => x.id);
    const all = (p.figures || []).filter((f) => f.card && none.indexOf(f.id) < 0).sort((a, b) => a.order - b.order);
    // (a card hidden once and since taken out of the page, or one this run has not: not counted as hidden)
    const have = (p.figures || []).map((f) => f.id);
    // (at most CARDS, or the page's own cardsMost where one measurement's set needs more: a DAC run's IMD page, 0.50.0)
    return { all, shown: all.filter((f) => offs.indexOf(f.id) < 0).slice(0, p.cardsMost || CARDS), offs: offs.filter((id) => have.indexOf(id) >= 0) };
  };

  // -- the detail of one figure, and every reading (the record) ----------------------------------------------------------------
  // (its first column is a row's heading where it names the row: a record, a reading, a channel)
  // a figure: a number with its sign and unit, a bound, or a dash (it stays on one line and is set to the right)
  const FIG = /^[\s<>≥≤−+\-–—\d.,%]*(?:[\d—–][^\s]*)?(?:\s?(?:dB SA-CD|dB FS peak|dB\S*|LSB|V|mV|µV|nV|Hz|kHz|%|bits|ns|ps|µs|ms|s|°|frames?|ppm|ppm\/s|[mµnp]?W|nV\/√Hz))?$/;
  const cellText = (x) => String(x === null || x === undefined ? '' : x);
  P.isFigure = (t) => t.length <= 24 && /\d|^[—–]$/.test(t) && FIG.test(t);
  // each column right-aligned only where every cell of it is a figure (the producer's numeric columns where it names
  // them), and its header with it: a header always takes its column's alignment
  P.figureColumns = (head, rows, numeric) => (head || []).map((h, i) => (numeric ? numeric.indexOf(i) >= 0
    : i > 0 && rows.length > 0 && rows.every((r) => { const t = cellText(r[i]).trim(); return !t || P.isFigure(t); }) && rows.some((r) => cellText(r[i]).trim())));
  // (more: the producer's whole finding for a row, offered under its last cell where it says more than the few words)
  // (tips: a row each, {column: words} for a cell that says why it is as it is when pointed at, as a dash not worked out)
  // (top: [[a group's name, the columns it spans], ...] over the header, where a name is split into columns)
  // (on: the rows to mark, as the steps a figure was read at)
  const tableHtml = (head, rows, cls, numeric, more, tips, top, on, rowAttr, headCell) => {
    const rowHeads = /^(Record|Reading|Channel|Frequency|Generator|Level|Line|Order|Time|Gap|Notch|Input range|Pair|Tones|Label)$/.test((head || [])[0] || ''), figs = P.figureColumns(head, rows, numeric);
    let col = 0;
    const groups = top && top.some((g) => g[0]) ? `<tr class="dt-top">${top.map((g) => { const at = col; col += g[1]; return `<th scope="colgroup" colspan="${g[1]}" class="${g[0] && figs[at] ? 'n grp' : 'what'}">${esc(g[0])}</th>`; }).join('')}</tr>` : '';
    return `<table class="dt${cls ? ' ' + cls : ''}"><thead>${groups}<tr>${(head || []).map((h, i) => `<th scope="col" class="${figs[i] ? 'n' : 'what'}"${headCell ? headCell(i, h).attr : ''}>${headCell ? headCell(i, h).html : esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((r, ri) => `<tr${on && on.indexOf(ri) >= 0 ? ' class="on"' : ''}${rowAttr ? rowAttr(ri) : ''}>${r.map((x, i) => {
      const add = more && more[ri] && i === r.length - 1 ? `<details class="ck-more"${QA.foldAttrs('ck-more:' + String(more[ri]).slice(0, 60))}><summary>More on this row</summary><div>${escNb(more[ri])}</div></details>` : '';
      const tip = tips && tips[ri] && tips[ri][String(i)], said = tip ? `<span class="ck-tipped" tabindex="0" data-tip="${esc(tip)}" aria-describedby="${QA.tipId(tip)}">${escNb(cellText(x))}</span>` : escNb(cellText(x));
      return i === 0 && rowHeads ? `<th scope="row" class="what">${said}</th>` : `<td class="${figs[i] ? 'n' : i === 0 ? 'what' : 'w'}">${said}${add}</td>`;
    }).join('')}</tr>`).join('')}</tbody></table>`;
  };
  // a table that may be wider or longer than its box scrolls inside a box marked for it, reachable by keyboard
  // (a table in it named as the box is: a screen reader says the table's name as it enters it)
  const scrollBox = (html, label, cls) => `<div class="table-scroll ck-scroll${cls ? ' ' + cls : ''}" data-name="${esc(label)}">${/^<table (?![^>]*aria-label=)/.test(String(html)) ? String(html).replace(/^<table /, () => `<table aria-label="${esc(label)}" `) : html}</div>`;
  // the record's sections as the report has them: a table each, its rows and its producer's notes
  // a figure alone stays on one line; a figure with its words wraps in its column
  const noteParts = (n) => { const m = /^(.*?\((?:left|right|both channels)\)): ([\s\S]*)$/.exec(n); return m ? [m[1], m[2].split('; ').filter(Boolean)] : ['', [n]]; };
  const ONCE_SAID = 'A figure across both columns is one figure, not one for each channel.', ONCE_TIP = 'One figure across both columns, not one for each channel';
  const sectionsHtml = (page, secs, shared) => (secs || []).map((sec0) => {
    const hd = new Set((shared || []).filter((x) => x.kind === 'departure').map((x) => x.raw)), hc = new Set((shared || []).filter((x) => x.kind === 'clause').map((x) => x.raw));
    // (a list packed into one cell, "name: value; name: value", as the test levels and input ranges are: a row each)
    const unpack = (r) => {
      if (sec0.whole) return [r];            // (the check page's: a cell kept whole, never split by its punctuation)
      const parts = String(r[2] || '') === '' && typeof r[1] === 'string' ? r[1].split('; ') : [];
      if (parts.length < 2 || !parts.every((x) => /^[^:]{1,80}: \S/.test(x))) return [r];
      return [[r[0], '', '']].concat(parts.map((x) => { const i = x.indexOf(': '); return ['  ' + x.slice(0, i), x.slice(i + 2), '']; }));
    };
    // (the rows the back end names as one figure with no channel of its own: the gain matching, the stream's clock)
    // (the rows of typed words, marked where the back end made them (sec.typed): never split, worded or counted)
    const onceAt = new Set(sec0.once || []), onceRows = new Set(), typedAt = new Set(sec0.typed || []), typedRows = new Set();
    const sec = Object.assign({}, sec0, {
      rows: (sec0.rows || []).map((r, i) => [r, onceAt.has(i), typedAt.has(i)]).filter(([r]) => !(String(r[0]).trim() === 'departs from' && hd.has(String(r[1]))))
        .reduce((a, [r, once, typed]) => { if (typed) { typedRows.add(r); return a.concat([r]); } const got = unpack(r); if (once && got.length === 1) onceRows.add(got[0]); return a.concat(got); }, []),
      notes: (sec0.notes || []).map((n) => { const [h, cs] = noteParts(String(n)), keep = cs.filter((c) => !hc.has(c)); return keep.length ? (h ? h + ': ' : '') + keep.join('; ') : ''; }).filter(Boolean) });
    const two = (sec.rows || []).filter((r) => !(String(r[2] || '') === '' && r[1]));
    const fig = [1, 2].map((i) => two.length > 0 && two.every((r) => { const t = String(r[i] || '').trim(); return !t || P.isFigure(t); }));
    const c = (i) => (fig[i - 1] ? 'n' : 'w');
    // (a DAC's crosstalk reading is the channel that heard it: its columns named by direction, as the cards and graph)
    const [hl, hr] = sec.ways ? ['L→R, heard on R', 'R→L, heard on L'] : ['L', 'R'];       // (a crosstalk reading's: L→R first)
    const span = (sec.rows || []).length > 0 && (sec.rows || []).every((r) => String(r[2] || '') === '');
    // (a record's table: a reading's name wraps in its column, its figures each on one line: never wider than the page)
    const table = `<table class="dt rec" aria-label="${esc(sec.title)}"><thead><tr><th scope="col" class="what">${esc(sec.title)}</th>${span ? '<th scope="col" colspan="2" class="what" aria-label="Both channels"></th>' : `<th scope="col" class="${c(1) === 'n' ? 'n' : 'what'}">${hl}</th><th scope="col" class="${c(2) === 'n' ? 'n' : 'what'}">${hr}</th>`}</tr></thead><tbody>`
      // (said once, under the head, where a figure stands across both columns: never on a table of one column of figures)
      + (!span && onceRows.size ? `<tr><td colspan="3" class="nt once-note">${esc(ONCE_SAID)}</td></tr>` : '')
    + (sec.rows || []).map((r) => typedRows.has(r) || P.TYPED_ROWS.indexOf(String(r[0]).trim()) >= 0
      // (a row of a person's own words or a name the system gave: as written, never through the list of clause numbers)
      ? `<tr><th scope="row" class="what">${escNb(String(r[0]).trim())}</th><td colspan="2" class="w" data-typed>${escNb(r[1] || '')}</td></tr>`
      : `<tr><th scope="row" class="${/^\s/.test(r[0]) ? 'sub' : 'what'}">${escNb(QA.present.named(page, P.plain(P.public(String(r[0]).trim()))))}</th>${String(r[2] || '') === '' && r[1] ? (!span && onceRows.has(r)
      // (one figure with no channel of its own, as the back end names it: the stream's clock, the gain matching, the
      // phase between the channels: one cell across both columns, set left as its neighbours, its hover saying so)
      ? ((fig1) => `<td colspan="2" class="w stream"><span class="ck-tipped" tabindex="0" data-tip="${esc(ONCE_TIP)}" aria-describedby="${QA.tipId(ONCE_TIP)}">${escNb(fig1)}</span></td>`)(
        (P.isFigure(String(r[1]).trim()) || /^[<>]?\s?[−+]?\d[^;:]{0,24}$/.test(String(r[1]).trim())) ? String(r[1]) : QA.present.named(page, P.plain(P.public(r[1]))))
      : (P.isFigure(String(r[1]).trim()) || /^[<>]?\s?[−+]?\d[^;:]{0,24}$/.test(String(r[1]).trim()))
        ? `<td colspan="2" class="w">${escNb(r[1])}</td>`
        : `<td colspan="2" class="w">${escNb(QA.present.named(page, P.plain(P.public(r[1]))))}</td>`) : `<td class="${c(1)}">${escNb(r[1] || '')}</td><td class="${c(2)}">${escNb(r[2] || '')}</td>`}</tr>`).join('')
    + ((sec.notes || []).length ? `<tr><td colspan="3" class="nt">${(sec.notes || []).map((n) => escNb(QA.present.named(page, P.plain(P.public(n))))).join('<br>')}</td></tr>` : '')
    + '</tbody></table>';
    // (what a record keeps of each signal played: one table, folded closed, its rows counted on its fold)
    return sec.fold ? `<details class="rec-fold"${QA.foldAttrs('rec:' + page + ':' + sec.title)}><summary>${esc(sec.title)} <span class="muted num">(${(sec.rows || []).length} signals: description, level, range, points, digest)</span></summary>${table}</details>` : table;
  }).join('');
  // what is said of many readings, once, above them all (present.hoist_shared)
  const sharedHtml = (page, p) => ((p.recordShared || []).length ? `<details class="rec-shared"${QA.foldAttrs('rec-shared:' + page)}><summary><b>Applies to several readings</b> <span class="muted num">(${p.recordShared.length} notes)</span></summary><ul>${p.recordShared.map((x) => `<li>${escNb(QA.present.named(page, P.plain(P.public(x.text))))} <span class="muted num">(${x.count} readings)</span></li>`).join('')}</ul></details>` : '');
  const recordHtml = (page, p, tiles) => (p.source !== 'dac'
    ? `<div class="tiles all-tiles">${tiles.map((t) => tileWords(page, t.html)).join('')}</div>`
    : sectionsHtml(page, p.record, p.recordShared));
  // one figure's detail: everything the tile always said of it (its methods, references, departures, signs), the rows
  // of the record for a DAC figure; never a check's evidence again (that is in the checks)
  const figureHtml = (page, p, f, tiles) => {
    if (tabled(p)) return sweepFigureHtml(page, p, f);
    const t = tiles.find((x) => x.key === f.tile);
    const as = (f.said || {}).words && /limited by the analyzer's own/.test(f.said.words) ? f.said.words : '';
    const same = (h) => (as ? h.replace(/limited by the analyzer(?!'s own)/g, () => as) : h);
    const tile = t ? `<div class="tiles">${same(tileWords(page, t.html))}</div>` : '';
    if (p.source !== 'dac') return tile;
    // the record's rows of this figure, without the notes the tile already says
    const said = t ? t.html.replace(/<[^>]+>/g, ' ') : '';
    const secs = (f.record || []).map((sec) => Object.assign({}, sec, { notes: (sec.notes || []).filter((n) => String(n).length <= 40 || said.indexOf(P.public(n).slice(0, 40)) < 0) }));
    return tile + same(sectionsHtml(page, secs));
  };
  // -- a stepped sweep: every step a row of one table; a card's detail, its figure channel by channel and the steps it was
  // read at marked in that table; every reading, a row a figure ------------------------------------------------------------
  P.built = { steps: 0 };                            // (the step tables built: a redraw builds only what it shows)
  // the step table's name and its rows' word as the page names them: a stepped sweep's "Sweep data", an output impedance's
  // or a CMRR run's "Every tone" (its title)
  const stepsTitle = (p) => ((p || {}).steps || {}).title || 'Sweep data';
  const stepWord = (p) => (/tone/i.test(stepsTitle(p)) ? 'tone' : 'step');
  // a column of All results by its heading: a channel's letter, or a page's own ("The part")
  const colName = (p, c) => ((p.columns || []).find((x) => x[0] === c) || [c, c])[1];
  // a table's rows as drawn: a note said once above the rows it covers (the table's groups) left out of each of them
  P.ungrouped = (t) => {
    const rows = t.rows || [];
    if (!(t.groups || []).length) return rows;
    const drop = rows.map(() => []);
    t.groups.forEach((g) => (g.rows || []).forEach((i) => { if (drop[i]) drop[i].push(g.text); }));
    return rows.map((r, i) => {
      const last = Array.isArray(r) && r.length ? r[r.length - 1] : null;
      if (!drop[i].length || typeof last !== 'string') return r;
      return r.slice(0, -1).concat([last.split('; ').filter((x) => x && drop[i].indexOf(x) < 0).join('; ')]);
    });
  };
  // the notes said once for neighbouring rows: "12 steps from −70 dBFS down: …", each a line above the table
  // (a table sorted otherwise than as played: no group line, each row keeps its own notes)
  const groupsHtml = (page, t, sorted) => (sorted ? [] : t.groups || []).map((g) => `<div class="ck-words steps-all">${esc(QA.present.named(page, P.public(g.where)))}: ${esc(QA.present.named(page, P.public(g.text)))}</div>`).join('');
  const stepsHtml = (page, p, on) => {
    P.built.steps += 1;
    const t = p.steps || {};
    if (!(t.rows || []).length) return '<div class="ck-words">No step was read.</div>';
    // (an analogue run's step: its row picks it, its spectrum and waveform drawn under the graph)
    const run = runOf(page), pick = QA.S.ui.stepPick && QA.S.ui.stepPick.run === run ? QA.S.ui.stepPick.i : null;
    const attr = t.index && p.source === 'analogue' ? (ri) => (t.index[ri] === null || t.index[ri] === undefined ? '' : ` class="pick${pick === t.index[ri] ? ' picked' : ''}${(on || []).indexOf(ri) >= 0 ? ' on' : ''}" data-act="step-pick" data-i="${t.index[ri]}" data-run="${esc(run)}" tabindex="0" aria-current="${pick === t.index[ri] ? 'true' : 'false'}" title="Its spectrum and waveform, under the graph (Enter or Space)"`) : null;
    // sorted by a heading: a figure's column largest first, then smallest first, then as played again (the first
    // column: its last step first, then as played); a row keeps its step whatever its place
    const s = ui('stepSort', page), sort = s && s.run === run && s.col < (t.head || []).length ? s : null;
    const order = t.rows.map((r, i) => i);
    if (sort) {
      const key = (ri) => P.sortValue(cellText(t.rows[ri][sort.col]));
      order.sort((a, b) => { const x = key(a), y = key(b); if (x === null || y === null) return x === null ? (y === null ? a - b : 1) : -1; return (sort.dir < 0 ? y - x : x - y) || a - b; });
    }
    const drawn = sort ? t.rows : P.ungrouped(t), rows = order.map((i) => drawn[i]), onSorted = (on || []).map((i) => order.indexOf(i));
    const group = []; (t.top || []).forEach((g) => { for (let k = 0; k < g[1]; k++) group.push(g[0]); });
    const sortable = (i) => i === 0 || (t.numeric || []).indexOf(i) >= 0;      // (a note is words: nothing to sort by)
    const head = (i, h) => {
      if (!sortable(i)) return { attr: '', html: esc(h) };
      const name = [group[i], h].filter(Boolean).join(' '), now = sort && sort.col === i ? (sort.dir < 0 ? 'descending' : 'ascending') : 'none';
      return { attr: ` aria-sort="${now}"`, html: `<button type="button" class="th-sort" data-act="steps-sort" data-page="${esc(page)}" data-col="${i}" title="Sort by ${esc(name || 'this column')}" aria-label="Sort by ${esc(name || 'this column')}">${esc(h)}${now === 'none' ? '' : now === 'descending' ? ' ↓' : ' ↑'}</button>` };
    };
    const all = (t.allRows || []).length ? `<div class="ck-words steps-all">${esc(stepsTitle(p))}: ${esc(QA.present.named(page, P.public(t.allRows.join('; '))))}</div>` : '';
    // (a note neighbouring rows share, said once for the rows it covers: "12 steps from −70 dBFS down: …")
    // (a row's own hover on its first cell: the two directions' own frequencies, where they were read apart)
    const rowTips = t.rowTips ? order.map((i) => (t.rowTips[i] ? { 0: t.rowTips[i] } : null)) : null;
    return all + groupsHtml(page, t, sort) + scrollBox(tableHtml(t.head, rows, 'steps', t.numeric, null, rowTips, t.top, attr ? [] : onSorted, attr ? (ri) => attr(order[ri]) : null, head), stepsTitle(p), t.rows.length > 14 ? 'ev-tall' : '')
      + (t.note ? `<div class="ck-words">${esc(t.note)}</div>` : '');           // (the key to its marks, where it holds both)
  };
  // how the step table is sorted, in words for its caption ("sorted by THD+N L, largest first"); '' as played
  const sortedBy = (page, p) => {
    const s = ui('stepSort', page), t = p.steps || {};
    if (!(s && s.run === runOf(page) && s.col < (t.head || []).length)) return '';
    const group = []; (t.top || []).forEach((g) => { for (let k = 0; k < g[1]; k++) group.push(g[0]); });
    const name = [group[s.col], t.head[s.col]].filter(Boolean).join(' ');
    return 'sorted by ' + name + (s.dir < 0 ? ', largest first' : ', smallest first');
  };
  // a cell's figure as a number to sort by ("−58.5 dB", "<−123", "0.099 W", "6.3 kHz"); null where it holds none
  P.sortValue = (x) => {
    const m = /^[<>≤≥~ ]*([+\-−]?\d[\d,]*\.?\d*)\s*(k|M|m|µ)?/.exec(String(x || '').trim());
    if (!m) return null;
    const v = parseFloat(m[1].replace('−', '-').replace(/,/g, ''));
    return v * ({ k: 1e3, M: 1e6, m: 1e-3, 'µ': 1e-6 }[m[2]] || 1);
  };
  // a step-table column by the key the old table had ("x", "Lthdn", "Rgain") or the heading ("THD+N L"); -1 as played
  const KEY_GROUP = { thdn: ['THD+N'], thd: ['THD'], gain: ['Gain', 'Response'], phase: ['Phase'], out: ['Output'], level: ['Level'], xtalk: ['Crosstalk'] };
  P.stepColumn = (page, key) => {
    const p = P.of(page) || {}, t = p.steps || {}, head = t.head || [];
    if (key === 'x' || key === head[0]) return 0;
    if (key === 'i') return -1;
    if (key === 'in') { const j = head.indexOf('Input range'); return j > 0 ? j : null; }
    // crosstalk: L is L→R (driven L), R is R→L, as the analyzer's own sweep's table had them
    const xt = /^([LR])xtalk$/.exec(key);
    if (xt) { let at = 0; for (const g of (t.top || [])) { if (String(g[0]).startsWith(xt[1] === 'L' ? 'L→R' : 'R→L')) return at; at += g[1]; } return null; }
    const group = []; (t.top || []).forEach((g) => { for (let k = 0; k < g[1]; k++) group.push(g[0]); });
    const m = /^([LR])(\w+)$/.exec(key);
    for (let i = 1; i < head.length; i++) {
      const name = [group[i], head[i]].filter(Boolean).join(' ');
      if (name === key || (m && head[i] === m[1] && (KEY_GROUP[m[2].toLowerCase()] || []).indexOf(String(group[i]).split(' ·')[0]) >= 0)) return (t.numeric || []).indexOf(i) >= 0 ? i : null;
    }
    return null;
  };
  P.setStepSort = (page, col, dir) => { const u = ui('stepSort'); u[page] = col < 0 ? null : { run: runOf(page), col, dir }; };
  P.sortSteps = (page, col) => {
    const run = runOf(page), u = ui('stepSort'), s = u[page] && u[page].run === run && u[page].col === col ? u[page] : null;
    // a figure's column: largest first, smallest first, off; the first column: its last step first, then off
    const next = !s ? -1 : s.dir < 0 && col !== 0 ? 1 : 0;
    u[page] = next ? { run, col, dir: next } : null;
  };
  // a figure's text with its unit, as its card draws it
  const figText = (c) => { const v = unsigned0(String((c || {}).text || '—')); return v + ((c || {}).unit && v !== '—' && v.indexOf(c.unit) < 0 && c.kind !== 'dac' && c.kind !== 'word' && c.kind !== 'count' ? (c.unit === '°' ? '' : ' ') + c.unit : ''); };
  const chName = (ch) => QA.chShown(ch);
  const standWords = (f, ch) => { const s = f.said || {}, c = (f.per || {})[ch] || {}; return c.standing ? ((s.perWords || {})[ch] || (s.standing === c.standing && s.words) || STAND_SAID[c.standing] || c.standing) : ''; };
  const sweepFigureHtml = (page, p, f) => {
    const keys = Object.keys(f.per || {});
    const head = [keys.some((k) => k.indexOf('→') >= 0) ? 'Direction' : keys.length && keys.every((k) => k === 'Part') ? 'Part' : 'Channel', 'Figure', 'Read at', 'Status', 'Why'];
    const rows = keys.map((ch) => { const c = f.per[ch] || {}; return [chName(ch), figText(c), c.where ? String(c.where).replace(/^(read )?at /, '') : '', standWords(f, ch), QA.present.named(page, P.public(c.whyWhole || c.why || ''))]; });
    const used = head.map((h, i) => i < 2 || rows.some((r) => r[i]));
    const pick = (r) => r.filter((x, i) => used[i]);
    const facts = f.count ? '' : tableHtml(pick(head), rows.map(pick), 'facts', [1]);
    const said = (f.detail || []).map((d) => `<span><b>${esc(d[0])}:</b> ${escNb(QA.present.named(page, P.public(d[1])))}</span>`).join('');
    const n = (f.rows || []).length;
    if (p.kind === 'tables') {
      // the table it was read in, the rows it was read from marked; a DAC figure's rows of the record beneath
      const t = (p.tables || []).find((x) => x.id === f.table);
      const tb = t ? `<div class="detail-sub">${esc(t.title)}${n ? ', the ' + (n === 1 ? 'row' : 'rows') + ' it comes from marked' : ''}</div>` + rowsHtml(page, t, f.rows) : '';
      const rec = p.source === 'dac' && (f.record || []).length ? `<div class="detail-sub">As the run recorded it</div>` + sectionsHtml(page, f.record) : '';
      return facts + (said ? `<div class="ck-say">${said}</div>` : '') + tb + rec;
    }
    const w = stepWord(p), steps = ((p.steps || {}).rows || []).length ? `<div class="detail-sub">${esc(stepsTitle(p))}${n ? ', the ' + (n === 1 ? w : w + 's') + ' it was read at marked' : ''}</div>` + stepsHtml(page, p, f.rows) : '';
    return facts + (said ? `<div class="ck-say">${said}</div>` : '') + steps;
  };
  // one of a page's tables: a row a line, a product or a reading, in its own box where long; the rows a figure was read
  // from marked; what every row shares said once above it, and the key to a sign under it
  const rowsHtml = (page, t, on) => {
    if (!(t.rows || []).length) return `<div class="ck-words">${esc(t.empty || 'Nothing to list.')}</div>`;
    const all = (t.allRows || []).length ? `<div class="ck-words steps-all">Every row: ${esc(QA.present.named(page, P.public(t.allRows.join('; '))))}</div>` : '';
    const rows = P.ungrouped(t).map((r) => r.map((x) => QA.present.named(page, P.plain(P.public(cellText(x))))));
    return all + groupsHtml(page, t) + scrollBox(tableHtml(t.head, rows, 'steps', t.numeric, null, null, t.top, on || []), t.title, t.rows.length > 14 ? 'ev-tall' : '')
      + (t.note ? `<div class="ck-words">${esc(t.note)}</div>` : '');
  };
  // every figure of the run, a row each: its name, each channel's figure (a figure of both, or of one count, across the
  // two), how it stands
  const everyFiguresHtml = (page, p) => {
    const figs = (p.figures || []).slice().sort((a, b) => a.order - b.order);
    // a table per kind of column: the channels L and R, and apart from them the figures read each way (crosstalk, L→R
    // and R→L); never a channel's figure under a direction's heading, nor a row blanked for want of its column
    const way = (f) => Object.keys(f.per || {}).some((k) => k.indexOf('→') >= 0);
    const groups = [figs.filter((f) => !way(f)), figs.filter(way)].filter((g) => g.length);
    // (a page whose figures are of one thing, not of two channels, the part on the jig: its own column)
    return groups.map((g) => figuresTableHtml(page, p, g, way(g[0]) ? ['L→R', 'R→L'] : p.columns ? p.columns.map((c) => c[0]) : ['L', 'R'])).join('');
  };
  const figuresTableHtml = (page, p, figs, cols) => {
    const compact = P.dacOnly(page) || !!p.compact;          // (and a page that asks for it: its table fits 1280 wide)
    // (a card the run read and could give no figure for: said in The figures as the line under the cards says it)
    const noFig = {};
    (p.missing || []).forEach((x) => { if (x.measured === true) noFig[x.id] = x; });
    const body = figs.map((f) => {
      const per = f.per || {}, ks = Object.keys(per);
      // (a figure both channels share, LR, under each; one of another kind, R−L or a count, across the two, named)
      // (a count, words, or one figure of both channels that no channel reads apart, the clock's: once, across)
      const one = ks.length === 1 && cols.indexOf(ks[0]) < 0 && (ks[0] !== 'LR' || f.count || f.both);
      // (a figure of both channels, the clock's: centred across L and R, never right under R)
      const cells = one ? `<td class="${f.both ? 'stream' : f.count && ks[0] === 'LR' && !/^\d+$/.test(String(per.LR.text)) ? 'w' : 'n'}" colspan="2">${escNb(figText(per[ks[0]]))}${f.count ? '' : ` <span class="muted">(${esc(QA.chShown(ks[0]))})</span>`}</td>`
        : cols.map((c) => `<td class="n">${escNb(figText(per[c] || per.LR))}</td>`).join('');
      const ws = ks.map((k) => [k, String((per[k] || {}).where || '').replace(/^(read )?at /, '')]).filter((x) => x[1]);
      const where = new Set(ws.map((x) => x[1])).size > 1 ? ws.map((x) => x[0] + ' ' + x[1]) : ws.slice(0, 1).map((x) => x[1]);
      const st = Array.from(new Set(ks.map((k) => standWords(f, k)).filter(Boolean)));
      // (a page of tables: the card's own reason where it gives one, the weaker channel's, never both channels' at length)
      // (each channel's own reason named by its channel where the two differ: never two ranges side by side unnamed)
      const whys = ks.map((k) => [k, (per[k] || {}).why]).filter((x) => x[1]), differ = new Set(whys.map((x) => x[1])).size > 1;
      const why = (p.kind === 'tables' && f.said && f.said.reason ? [f.said.reason] : differ ? whys.map((x) => (x[0] === 'LR' ? '' : x[0] + ': ') + x[1]) : Array.from(new Set(whys.map((x) => x[1]))))
        .concat(f.testSignal ? [f.testSignal] : []);      // (a DSD test signal over the peak modulation limit)
      if (compact && p.source === 'analogue') return analogueRow(page, p, f, cols, noFig);
      if (compact) {
        // (a page only a DAC plays: each channel's place under its own figure, its standing and reason in one column, so
        // the table fits the page's width with no sideways scroll)
        const at = (c) => { const w = String(((per[c] || per.LR) || {}).where || '').replace(/^(read )?at /, ''); return w ? `<div class="ev-at">${escNb(w)}</div>` : ''; };
        const cc = one ? cells : cols.map((c) => `<td class="n">${escNb(figText(per[c] || per.LR))}${at(c)}</td>`).join('');
        const st1 = noFig[f.id] ? [NO_FIGURE.toLowerCase()] : st;
        const said = st1.join('; ') + (why.length ? (st1.length ? ': ' : '') + QA.present.named(page, P.public(why.join('; '))) : '');
        return [`<th scope="row" class="what">${QA.keepUnits(esc(f.name), true)}</th>${cc}`, escNb(said)];
      }
      return [`<th scope="row" class="what">${QA.keepUnits(esc(f.name), true)}</th>${cells}`, escNb(where.join('; ')), esc(st.join('; ')), escNb(QA.present.named(page, P.public(why.join('; '))))];
    });
    if (compact) {
      return `<table class="dt every compact" aria-label="All results"><thead><tr><th scope="col" class="what">Result</th>${cols.map((c) => `<th scope="col" class="n">${esc(colName(p, c))}</th>`).join('')}<th scope="col" class="what">Status</th></tr></thead><tbody>${body.map((r) => `<tr>${r[0]}<td class="w nt">${r[1]}</td></tr>`).join('')}</tbody></table>`;
    }
    // (a column that says nothing on this run is left out: never an empty "Read at" taking the width)
    const used = [1, 2, 3].map((i) => body.some((r) => String(r[i]).replace(/<[^>]*>/g, '').trim()));
    const heads = ['Read at', 'Status', 'Why'];
    return `<table class="dt every" aria-label="All results"><thead><tr><th scope="col" class="what">Result</th>${cols.map((c) => `<th scope="col" class="n">${esc(colName(p, c))}</th>`).join('')}${heads.map((h, i) => (used[i] ? `<th scope="col" class="what">${h}</th>` : '')).join('')}</tr></thead><tbody>${body.map((r) => `<tr>${r[0]}${[1, 2, 3].map((i) => (used[i - 1] ? `<td class="w${i === 3 ? ' nt' : ''}">${r[i]}</td>` : '')).join('')}</tr>`).join('')}</tbody></table>`;
  };
  // a row of All results on the four pages only the analyzer's generator plays: its name opens its Detail (as a card's
  // does, by the keyboard too); each figure with where it was read on its line ("−77.6 dB at 722.5 Hz"); a figure of
  // both channels, a difference or a count, across the columns, centred, with where it lies (R−L and L over R named by
  // the row and its Detail, never beside the figure); each channel's standing and reason named by its channel where the two differ
  const analogueRow = (page, p, f, cols, noFig) => {
    const per = f.per || {}, ks = Object.keys(per);
    const one = ks.length === 1 && cols.indexOf(ks[0]) < 0 && (ks[0] !== 'LR' || f.count || f.both || cols.length === 1);
    const at = (c) => { const w = String((c || {}).where || ''); return w && c.value !== null && c.value !== undefined ? ` <span class="ev-at-in">${escNb(w)}</span>` : ''; };
    const fig = (c) => `${escNb(figText(c))}${at(c)}`;
    const cells = one
      ? `<td class="${cols.length > 1 ? 'stream' : 'n'}" colspan="${cols.length}">${fig(per[ks[0]])}${f.count || ['LR', 'R−L', 'L over R'].indexOf(ks[0]) >= 0 || cols.length === 1 ? '' : ` <span class="muted">(${esc(ks[0])})</span>`}</td>`
      : cols.map((c) => `<td class="n">${fig(per[c] || per.LR)}</td>`).join('');
    const own = ks.map((k) => {
      const c = per[k] || {}, st = standWords(f, k), w = QA.present.named(page, P.public(c.whyWhole || c.why || ''));
      return [k, st + (w ? (st ? ': ' : '') + w : '')];
    }).filter((x) => x[1]);
    const differ = new Set(own.map((x) => x[1])).size > 1;
    const said = noFig[f.id] ? NO_FIGURE.toLowerCase() : differ ? own.map((x) => (x[0] === 'LR' ? '' : x[0] + ': ') + x[1]).join('; ') : (own[0] || ['', ''])[1];
    const name = `<button type="button" class="ev-name" data-act="present-detail" data-fig="${esc(f.id)}" aria-label="Detail of ${esc(f.name)}"${f.hover ? ` data-tip="${esc(f.hover)}"` : ''}>${QA.keepUnits(esc(f.name), true)}</button>`;
    return [`<th scope="row" class="what">${name}</th>${cells}`, escNb(said)];
  };
  const everySweepHtml = (page, p) => `<div class="detail-sub">The figures</div>${scrollBox(everyFiguresHtml(page, p), 'All results', 'ev-fit')}`
    + (p.kind === 'tables' ? (p.tables || []).map((t) => `<div class="detail-sub">${esc(t.title)}</div>${rowsHtml(page, t)}`).join('') : `<div class="detail-sub">${esc(stepsTitle(p))}</div>${stepsHtml(page, p)}`)
    + (p.source === 'dac' && (p.record || []).length ? `<div class="detail-sub">The other readings, procedure by procedure</div>${sharedHtml(page, p)}${scrollBox(sectionsHtml(page, p.record, p.recordShared), 'The other readings')}` : '');
  P.stepsOpen = (page) => { const o = ui('presentDetail', page); return !!(o && o.run === runOf(page) && o.fig === '#steps'); };
  const everyOpen = P.everyOpen = (page) => { const o = ui('presentDetail', page); return (o && o.run === runOf(page) && o.fig === '*') || (!o && !!(QA.S.ui.tilesAll || {})[page]); };
  // (how many of the run's recordings were made a second time, after lost frames: app.lost.repeated_words)
  const againSaid = (p) => (p.repeated ? ' · ' + escNb(p.repeated) : '');
  const detailHtml = (page, p, tiles) => {
    const open = ui('presentDetail', page);
    if (p.kind === 'sweep' && P.stepsOpen(page)) {
      const n = ((p.steps || {}).rows || []).length;
      return `<section class="detail" aria-label="${esc(stepsTitle(p))}"><div class="card-head"><h2 class="hd"><b>${esc(stepsTitle(p))}</b></h2><span class="muted" style="font-size: 12px">${n} ${n === 1 ? 'row' : 'rows'}, ${sortedBy(page, p) || 'in the order of the sweep'}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="#steps" aria-label="Close ${esc(stepsTitle(p).toLowerCase())}">×</button></div>${stepsHtml(page, p)}</section>`;
    }
    if (tabled(p) && everyOpen(page)) {
      const then = p.kind === 'sweep' ? QA.lowerFirst(stepsTitle(p)) : (p.tables || []).map((t) => QA.lowerFirst(t.title.split(',')[0])).join(', ');
      return `<section class="detail" aria-label="All results"><div class="card-head"><h2 class="hd"><b>All results of the run</b></h2><span class="muted" style="font-size: 12px">${(p.figures || []).length} figures${then ? ', then ' + esc(then) : ''}${againSaid(p)}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="*" aria-label="Close all results">×</button></div>${everySweepHtml(page, p)}</section>`;
    }
    if (everyOpen(page)) {
      // (a row of typed words, marked where made, is no result: not counted)
      const n = p.source === 'dac' ? (p.record || []).reduce((a, s) => a + (s.rows || []).filter((r, i) => !/^\s/.test(r[0]) && (s.typed || []).indexOf(i) < 0).length, 0) : tiles.length;
      return `<section class="detail" aria-label="All results"><div class="card-head"><h2 class="hd"><b>All results of the run</b></h2><span class="muted" style="font-size: 12px">${n} ${p.source === 'dac' ? 'readings, procedure by procedure' : 'cards'}${againSaid(p)}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="*" aria-label="Close all results">×</button></div>${p.source === 'dac' ? sharedHtml(page, p) : ''}${scrollBox(recordHtml(page, p, tiles), 'All results')}</section>`;
    }
    if (!open || open.run !== runOf(page)) return '';
    const f = (p.figures || []).find((x) => x.id === open.fig);
    if (!f) return '';
    return `<section class="detail" aria-label="Detail of ${esc(f.name)}"><div class="card-head"><h2 class="hd"><b>${esc(f.name)}</b></h2><span class="muted" style="font-size: 12px">${esc(f.stimulus && stimName(p, f.stimulus) ? 'read at ' + stimName(p, f.stimulus) : 'as measured')}</span><span class="grow"></span><button type="button" class="x" data-act="present-detail" data-fig="${esc(f.id)}" aria-label="Close the detail">×</button></div>${scrollBox(figureHtml(page, p, f, tiles), 'Detail of ' + f.name)}</section>`;
  };

  // -- the run's notices: one per cause, what failed and where, what the figures show, what to do; failed first --------
  // (and the next run's: the analyzer's characterisation as it stands now, where the next run's readings would not be
  // judged against it; never a claim about this run's)
  // the capture rate a page's result was read at (its results' own), else null
  // (a DAC result: its record's own capture, as reach reads it; it carries no fs)
  const resultRate = (page) => {
    const R = QA.S.results[page], res = R && (R.results || R);
    const cap = (((res || {}).dac || {}).record || {}).capture, hz = cap && +cap.nominalHz;
    return Number.isFinite(hz) && hz > 0 ? hz : res && +res.fs > 0 ? +res.fs : null;
  };
  const todayChar = (page) => {
    const s = QA.settings && QA.settings(), C = QA.S.char;
    if (!s || !s.dac || !s.dac.source || s.dac.source === 'Analyzer outputs' || !C || !C.connected) return null;   // (the analyzer's own outputs: none needed)
    // the state at the rate the result on the page was captured at (its own record, named); without one, the rate DAC
    // measurements capture at now
    const j = C.dacJudged || null, fs = page ? resultRate(page) : null;
    if (!fs || !j) return j;
    if (fs === 384000) return { kind: 'dac', wiring: j.wiring, rate: fs, state: 'notSupported' };
    return (((C.chars || {})[j.wiring] || {}).dac || []).find((x) => x.rate === fs) || j;
  };
  P.notices = (page) => {
    const p = P.of(page);
    if (!p) return [];
    const out = (p.notices || []).slice();
    // (Readings over time on a DAC judges nothing against the analyzer's own: no word of its characterisation there)
    // (nor on a page only a DAC plays whose readings its characterisation never judges)
    const w = p.source === 'dac' && page !== 'trend' && p.judgesOwn !== false ? todayChar(page) : null;
    if (w && ['none', 'partial', 'outOfDate', 'notSupported'].indexOf(w.state) >= 0 && !out.some((x) => x.cause === 'characterisation')) {
      const at = (w.rate / 1000) + ' kHz';
      out.push({ id: 'next', level: 'warn', cause: 'next', rows: [], action: w.state === 'notSupported' ? null : 'characterise',
        text: w.state === 'notSupported' ? `DAC runs at ${at} are shown, but not judged against the analyzer’s own noise and distortion: it does not play at that rate, so it cannot be characterised there.`
          : w.state === 'outOfDate' ? `The analyzer’s characterisation at ${at} is out of date: runs from now on are not judged against it.`
            : `No characterisation of the analyzer for these inputs at ${at}: runs from now on are not judged against it.` });
    }
    return out;
  };
  // a notice's evidence is open where the checks are open at its first row (a row of the whole run, or a cell of its row)
  const noticeOpen = (page, x) => {
    if (!P.checksOpen(page) || !(x.rows || []).length) return false;
    const c = ui('presentCheck', page), e = ui('presentCell', page), run = runOf(page);
    return !!((c && c.run === run && c.id === x.rows[0]) || (e && e.run === run && e.row === x.rows[0]));
  };
  const noticeHtml = (page, x) => {
    const mark = x.level === 'bad' ? '✗' : '!';
    // (a run read on balanced inputs is offered the characterisation as any other, since 0.51.0: each wiring its own)
    // (a result captured at 384 kHz: nothing characterises the analyzer there, so nothing to offer, and said why)
    if (x.cause === 'characterisation' && resultRate(page) === 384000) x = Object.assign({}, x, { action: null, text: String(x.text).replace(/\.?$/, '.') + ' The analyzer is never characterised at 384 kHz: it does not play there.' });
    const act = x.action === 'signal' ? `<button type="button" class="small-btn" data-act="nav" data-page="signal" title="Signal path: the analyzer’s inputs, balanced or unbalanced">Open Signal path</button>`
      : x.action === 'characterise' ? `<button type="button" class="small-btn" data-act="nav" data-page="analyzer" aria-label="Characterise the analyzer" title="The Analyzer page’s characterisation card">Characterise the analyzer</button>`
      : x.action === 'again' ? `<button type="button" class="small-btn" data-act="present-mode" data-v="analysed again">Recalculate</button>`
      : x.action === 'steps' ? `<button type="button" class="small-btn" data-act="present-detail" data-fig="#steps" title="Sweep data: each step's margin over the analyzer's own in a column of its own: under 9.5 dB (three times) is not clear of it">Steps ▸</button>` : '';
    const open = noticeOpen(page, x);
    // (said with the check it is the evidence of, by its name in the checks: a page may have several)
    const ck = (x.rows || []).length ? ((P.of(page) || {}).checks || []).find((c) => c.id === x.rows[0]) : null;
    const ev = (x.rows || []).length ? `<button type="button" class="small-btn" data-act="present-notice" data-id="${esc(x.id)}" aria-expanded="${open}"${ck && ck.name ? ` aria-label="${esc('Evidence, ' + ck.name)}"` : ''}>Evidence ${open ? '▾' : '▸'}</button>` : '';
    return `<div class="notice ${x.level === 'bad' ? 'bad' : 'warn'}" data-cause="${esc(x.cause)}"><span class="nmark" aria-hidden="true">${mark}</span><span class="ntext">${escNb(QA.present.named(page, x.text))}</span><span class="nacts">${act}${ev}</span></div>`;
  };

  // -- the checks: one summary line; opened, the whole run's checks as a table and the tone-by-tone checks as a matrix ----
  // (the DAC check page's checks are its summary table, always open)
  P.checksOpen = (page) => !!ui('presentChecks', page) || !!(P.of(page) || {}).summary;
  const LCLASS = { confirmed: 'v-confirmed', failed: 'v-failed', missing: 'v-notshown', unusable: 'v-notshown', inconclusive: 'v-cannot', limited: 'v-limited', signal: 'v-limited', noted: 'v-noted', unrecorded: 'v-na', none: 'v-na' };
  // a hover line: shown beside the pointer and on keyboard focus (one shared box, set where it fits), and read by a
  // screen reader from its own words (aria-describedby); never anything a person needs to act
  // (each line's words for a screen reader are kept in one hidden list at the end of the checks, never drawn)
  let tipN = 0, tips = [];
  const tipId = (tip) => { const id = 'cktip' + (++tipN); tips.push(`<span id="${id}">${esc(tip)}</span>`); return id; };
  const tipsHtml = () => { const out = tips.length ? `<div hidden>${tips.join('')}</div>` : ''; tips = []; return out; };
  const tipped = (inner, tip, cls, tag) => {
    if (!tip) return inner;
    return `<${tag || 'span'} class="${cls || 'ck-tipped'}" tabindex="0" data-tip="${esc(tip)}" aria-describedby="${tipId(tip)}">${inner}</${tag || 'span'}>`;
  };
  P.tipBox = () => document.getElementById('ckTipBox');
  const showTip = (el) => {
    let box = P.tipBox();
    if (!box) { box = document.createElement('div'); box.id = 'ckTipBox'; box.setAttribute('aria-hidden', 'true'); (document.getElementById('app') || document.body).appendChild(box); }
    box.textContent = el.getAttribute('data-tip');
    box.className = 'on';
    const r = el.getBoundingClientRect(), W = document.documentElement.clientWidth, w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = Math.max(8, Math.min(W - w - 8, r.left)) + 'px';
    const below = !!el.closest('tbody') || r.top - h - 6 < 4;
    box.style.top = (below && r.bottom + h + 6 <= window.innerHeight ? r.bottom + 6 : r.top - h - 6) + 'px';
  };
  const hideTip = () => { const box = P.tipBox(); if (box) box.className = ''; };
  if (typeof document !== 'undefined' && document.addEventListener) {
    ['mouseover', 'focusin'].forEach((ev) => document.addEventListener(ev, (e) => { const el = e.target && e.target.closest && e.target.closest('[data-tip]'); if (el && el.getAttribute('data-tip')) showTip(el); else if (ev === 'focusin') hideTip(); }));
    ['mouseout', 'focusout'].forEach((ev) => document.addEventListener(ev, (e) => { const el = e.target && e.target.closest && e.target.closest('[data-tip]'); if (el && !(e.relatedTarget && el.contains(e.relatedTarget))) hideTip(); }));
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hideTip(); });
  }
  const result = (x, extra, tip) => `<span class="vw ${LCLASS[x.label] || 'v-na'}"><i aria-hidden="true">${esc(x.mark)}</i>${esc(x.labelWord)}</span>${extra ? tipped(`<span class="vw-more">${escNb(extra)}</span>`, tip || x.tip) : ''}`;
  // a check's name: its hover line on it, its (i) beside it
  const rowHead = (r) => {
    const words = String(r.name).split(' '), last = words.pop();
    const inner = (words.length ? esc(words.join(' ')) + ' ' : '') + `<span class="nw">${esc(last)}${r.topic ? QA.infoBtn(r.topic, 'About ' + r.name, { name: r.name }) : ''}</span>`;
    return r.hover ? `<th scope="row" class="what ck-name" tabindex="0" data-tip="${esc(r.hover)}" aria-describedby="${tipId(r.hover)}">${inner}</th>` : `<th scope="row" class="what">${inner}</th>`;
  };
  // (0.52.0, G4) which limits the verdict shown was graded against, from the results' gradedAgainst, as the report and
  // the CSV say it (app.present.BASIS_WORDS); nothing where no channel was judged
  const basisOf = (page) => {
    if (liveOf(page)) return '';                              // (a live view is no run: what the run before was graded against is not its)
    const g = ((QA.S.results || {})[page] || {}).gradedAgainst;
    return g === 'today' ? 'graded against today’s limits' : g === 'saved' ? 'graded against the limits saved with the run' : '';
  };
  const summaryHtml = (page, p) => {
    const t = p.checkTable || { run: [], tone: [], counts: {}, marks: {} };
    const L = p.line || {};
    const failed = t.failedNames || [];
    const counts = Object.keys(t.counts || {}).map((w) => {
      const m = (t.marks || {})[w] || ['', ''];
      // what failed by name ("1 failed: Stream continuity"), two at most
      const which = w === 'failed' ? failed : w === 'noted' ? (t.notedNames || []) : [];
      const named = which.length ? ': ' + which.slice(0, 2).join(', ') + (which.length > 2 ? ' and ' + (which.length - 2) + ' more' : '') : '';
      const n = w === 'failed' && t.failedCount ? t.failedCount : t.counts[w];
      return `<span class="ck-count ${LCLASS[m[1]] || ''}"><i aria-hidden="true">${esc(m[0])}</i>${n} ${esc(w)}${escNb(named)}</span>`;
    });
    const said = [p.stopped ? `<span class="ck-limit">${esc(L.head + ': ' + p.stopped)}</span>` : '']
      .concat(counts.length ? counts : [`<span>${esc(L.head === 'No checks made' ? 'No checks made' : 'Nothing to report: the after-run checks found nothing to say')}</span>`])
      .concat(L.limit && (p.grade || {}).inForce ? [`<span class="ck-limit">${escNb(L.limit)}${basisOf(page) && (p.grade || {}).state !== 'ungraded' ? ` <span class="muted">(${esc(basisOf(page))})</span>` : ''}</span>`] : []).filter(Boolean)
      .join('<span class="sep" aria-hidden="true"> · </span>');
    const open = P.checksOpen(page);
    const toggle = counts.length ? `<button type="button" class="ck-toggle" data-act="present-checks" aria-expanded="${open}">${open ? 'Hide checks ▴' : 'Show checks ▸'}</button>` : '';
    // one rule for the count, said on the line: each row of the checks table once, by the result the row shows
    const rule = 'Each check counted once, by its worst result';
    return `<div class="ck-line"><h2 class="hd"><b>Checks</b></h2><span class="grow ck-counts" tabindex="0" data-tip="${esc(rule)}" aria-describedby="${QA.tipId(rule)}">${said}</span>${QA.infoBtn(t.topic || 'session_check', 'About these checks')}${toggle}</div>`;
  };
  // a check's evidence, opened under its row: why and what to do, what it compared, then its rows (a table that
  // scrolls inside its own box where long), its short words, and a run kept before: its stored words behind a
  // control, in a bounded box
  const evidenceHtml = (page, p, r, member) => {
    const ev = (member ? member.evidence : r.evidence) || {};
    const x = member || r;
    const lines = [x.whyWords ? `<span><b>Why:</b> ${escNb(QA.present.named(page, x.whyWords))}</span>` : '',
      (x.compared || r.compared) ? `<span><b>Compared:</b> ${escNb(QA.present.named(page, x.compared || r.compared))}</span>` : '',
      x.do ? `<span><b>What to do:</b> ${escNb(x.do)}</span>` : ''].filter(Boolean).join('');
    const tb = ev.shown && (ev.shown.rows || []).length ? ev.shown : ev;
    const rows = (tb.rows || []).map((row) => row.map((c) => (typeof c === 'string' ? QA.present.named(page, P.plain(P.public(c))) : c)));
    const more = (tb.more || []).map((m) => (m ? QA.present.named(page, P.plain(P.public(m))) : m));
    // an opened check's evidence in a box of its own: sideways when the column is narrower than it, and down above eight rows
    const table = rows.length ? scrollBox(tableHtml(tb.head, rows, 'ev', tb.numeric, more, tb.tips, tb.top), r.name + ': evidence', 'ev-box' + (rows.length > 8 ? ' ev-tall' : '')) : '';
    // (a figure and its unit kept on one line in a check's own words too)
    const words = [].concat(ev.words || []).filter(Boolean).map((w) => `<div class="ck-words">${escNb(QA.present.named(page, P.public(w)))}</div>`).join('');
    // (one reading said once: a check's own copy of a reading, "Idle channel noise (L) is limited by the analyzer: …", beside
    // the same reading by its method's name with the same figure is the same sentence; present._public does so too)
    const sameAs = (w) => String(w).replace(/\s*\(by the method of AES17[^()]*\)/g, '');
    const stored = [].concat(ev.stored || []).filter(Boolean).filter((w, i, a) => !/ \([LR]\) is limited by the (?:analyzer|test signal)\b/.test(w) || a.findIndex((y) => sameAs(y) === sameAs(w)) === i);
    const kept = stored.length ? `<details class="ck-stored"${QA.foldAttrs('ck-stored:' + page + ':' + (r && r.id))}><summary>The words this run saved (${stored.length > 1 ? stored.length + ' checks' : 'one check'})</summary><div class="ck-stored-box" tabindex="0" role="region" aria-label="The words this run saved for ${esc(r.name)}">${stored.map((w) => `<p>${escNb(QA.present.named(page, P.public(w)))}</p>`).join('')}</div></details>` : '';
    const members = (ev.members || []).map((id) => (p.checks || []).find((k) => k.id === id)).filter((k) => k && !k.quiet)
      .map((k) => `<div class="ck-member"><div class="ck-why">${result(k, k.stimulus || k.coverage)}</div>${evidenceHtml(page, p, Object.assign({}, r, { compared: '' }), Object.assign({}, k, { whyWords: k.whyWords === x.whyWords ? '' : k.whyWords, do: k.do === x.do ? '' : k.do }))}</div>`).join('');
    const none = !table && !words && !kept && !members ? `<div class="ck-words">${esc(ev.notKept || 'no evidence saved')}</div>` : '';
    return (lines ? `<div class="ck-say">${lines}</div>` : '') + table + words + kept + members + none;
  };
  // the count words of the analyzer's share (its figures by how each stands), as the table's words have them
  const COUNT_SAID = { 'a bound': 'as upper bounds', between: 'within a range' };
  const runTableHtml = (page, p, rows, head) => {
    const opened = ui('presentCheck', page);
    const body = rows.map((r) => {
      const on = !!(opened && opened.run === runOf(page) && opened.id === r.id);
      // its count by the window's words (the analyzer's share: its figures by how each stands), else its short reason
      const by = r.count && r.count.by ? Object.keys(r.count.by).sort((a, b) => r.count.by[b] - r.count.by[a]).map((w) => r.count.by[w] + ' ' + (COUNT_SAID[w] || w)).join(' · ') : '';
      const extra = r.label === 'confirmed' ? '' : [r.where ? r.where.trim() : '', by || (r.cell && String(r.labelWord || '').indexOf(r.cell) < 0 ? r.cell : '')].filter(Boolean).join(' · ');
      const tip = by ? 'Of its results, how many stand each way against the analyzer.' : r.tip;
      const why = r.label === 'confirmed' ? '' : QA.present.named(page, r.whyWords || r.tip || '');
      // (a check named for the fault it looks for: what it found before its verdict, "none found · ✓ confirmed", dac.names.FAULT_NAMED)
      const found = r.finding ? `<span class="ck-found">${escNb(QA.present.named(page, r.finding))}</span> · ` : '';
      return `<tr class="${on ? 'ck-open' : ''}${r.label === 'failed' ? ' ck-failed' : ''}" data-row="${esc(r.id)}">${rowHead(r)}<td class="w">${found}${result(r, r.finding && extra === r.finding ? '' : extra, tip)}</td><td class="w nt">${escNb(why)}</td><td class="n"><button type="button" class="ck-row-btn" data-act="present-check" data-id="${esc(r.id)}" aria-expanded="${on}" aria-label="Evidence of ${esc(r.name)}" title="Its evidence">${on ? '▾' : '▸'}</button></td></tr>`
        + (on ? `<tr class="ck-ev"><td colspan="4">${evidenceHtml(page, p, Object.assign({}, r, { whyWords: '' }))}</td></tr>` : '');     // (its Why is in its row)
    }).join('');
    return `<table class="dt ck-run" aria-label="Checks"><colgroup><col class="c-check"><col class="c-result"><col class="c-why"><col class="c-open"></colgroup><thead><tr><th scope="col" class="what">${esc(head)}</th><th scope="col" class="what">Result</th><th scope="col" class="what">Why</th><th scope="col" class="n">Evidence</th></tr></thead><tbody>${body}</tbody></table>`;
  };
  // a check's result at one tone (or step): its mark and its few words, a button that opens its reason below the table
  const cellBtnHtml = (r, c, on, where) => {
    const x = r.cells[c.id];
    if (!x) return `<td class="tc na"><span aria-label="not made at this ${where}">–</span></td>`;
    const picked = !!(on && on.row === r.id && on.part === c.id);
    const words = x.label === 'confirmed' ? '' : x.cell;          // (confirmed: its mark alone, the legend says it)
    const first = words.split(' ')[0], rest = words.slice(first.length);   // (its mark kept with its first word)
    return `<td class="tc"><button type="button" class="cellbtn ${LCLASS[x.label] || ''}${picked ? ' on' : ''}" data-act="present-cell" data-row="${esc(r.id)}" data-part="${esc(c.id)}" data-tip="${esc(x.tip || '')}"${x.tip ? ` aria-describedby="${tipId(x.tip)}"` : ''} aria-expanded="${picked}" aria-controls="ckCell" aria-label="${esc(r.name + ' at ' + c.name + ': ' + x.labelWord + (x.label === 'confirmed' ? '' : ', ' + x.cell))}"><span class="nw"><i aria-hidden="true">${esc(x.mark)}</i>${esc(first)}</span>${esc(rest)}</button></td>`;
  };
  // a check's name over its column: its hover line on it, its (i) beside it
  const colHead = (r) => { const h = rowHead(r); return h.replace('<th scope="row" class="what', '<th scope="col" class="tc'); };
  const toneTableHtml = (page, p, t) => {
    const sel = ui('presentCell', page), on = sel && sel.run === runOf(page) ? sel : null;
    // a sweep's: a row a step, in the sweep's order (its steps are many, its checks made step by step few), a column a check
    const bySteps = p.kind === 'sweep';
    const where = bySteps ? 'step' : 'tone';
    const cols = t.columns.filter((c) => t.tone.some((r) => r.cells[c.id]));
    const head = bySteps ? `<tr><th scope="col" class="what">By step</th>${t.tone.map(colHead).join('')}</tr>`
      : `<tr><th scope="col" class="what">By tone</th>${t.columns.map((c) => `<th scope="col" class="tc">${escNb(c.name)}</th>`).join('')}</tr>`;
    const body = bySteps ? cols.map((c) => `<tr><th scope="row" class="what">${escNb(QA.present.named(page, c.name))}</th>${t.tone.map((r) => cellBtnHtml(r, c, on, where)).join('')}</tr>`).join('')
      : t.tone.map((r) => `<tr${r.label === 'failed' ? ' class="ck-failed"' : ''}>${rowHead(r)}${t.columns.map((c) => cellBtnHtml(r, c, on, where)).join('')}</tr>`).join('');
    const unrec = t.tone.some((r) => Object.keys(r.cells).some((k) => r.cells[k].label === 'unrecorded'));
    const shown = {};
    (t.tone || []).forEach((r) => Object.values(r.cells || {}).forEach((x) => { if (x && x.label !== 'confirmed') shown[x.mark + ' ' + (x.cell || x.labelWord)] = 1; }));
    const marks = Object.keys(shown).slice(0, 6).join(' · ');
    let said = `<div class="ck-legend">✓ confirmed${marks ? ' · ' + esc(marks) : ''} · – not made at this ${where}${unrec ? ' · ◇ reason not recorded: saved by an earlier version' : ''}. Select a cell for its reason.</div>`;     // (in the one region a cell explains itself in)
    const r = on && t.tone.find((x) => x.id === on.row), x = r && r.cells[on.part];
    if (x) {
      const k = (p.checks || []).find((y) => y.id === x.id);
      const col = t.columns.find((c) => c.id === on.part) || {};
      said = `<div class="ck-why"><b>${esc(r.name)} · ${esc(col.name || '')}</b>${r.topic ? QA.infoBtn(r.topic, 'About ' + r.name, { name: r.name }) : ''} ${result(x, x.label === 'confirmed' ? '' : x.cell)}</div>${evidenceHtml(page, p, r, k ? Object.assign({}, k, { whyWords: x.whyWords, do: x.do, compared: x.compared }) : x)}`;
    }
    return scrollBox(`<table class="dt ck-tone${bySteps ? ' by-step' : ''}">${'<thead>' + head + '</thead>'}<tbody>${body}</tbody></table>`, bySteps ? 'Checks by step' : 'Checks by tone', bySteps && cols.length > 12 ? 'ev-tall' : '') + `<div class="ck-cell" id="ckCell" role="status">${said}</div>`;
  };
  const checksHtml = (page, p) => {
    const t = p.checkTable || { run: [], tone: [], columns: [], counts: {} };
    const failed = t.run.concat(t.tone).some((r) => r.label === 'failed');
    const open = P.checksOpen(page) && t.run.concat(t.tone).length;
    tips = []; tipN = 0;
    if (!open) return `<section class="checks${failed ? ' bad' : ''}" aria-label="Checks">${summaryHtml(page, p)}</section>`;     // (no checks: its one line)
    const run = t.run.length ? scrollBox(runTableHtml(page, p, t.run, t.flat ? 'Check' : 'The whole run'), 'Checks of the whole run') : '';
    const tone = t.tone.length ? toneTableHtml(page, p, t) : '';
    return `<section class="checks${failed ? ' bad' : ''}" aria-label="Checks">${summaryHtml(page, p)}<div class="ck-grid">${run}${tone}</div>${tipsHtml()}</section>`;
  };

  // focus kept on the control that was used, once the page has been drawn again (QA.render puts it back)
  // (in the readings, or in the notices' own box over the graph where it stands first)
  P.focus = (page, sel) => { QA.S.ui.focusNext = ':is(#tilesHead, #tiles) ' + sel; };
  // a notice's evidence: the checks opened at its first row (a row of the whole run opens; a row by tone, its cell of
  // the row's own result is chosen); asked again, that row or cell closed
  P.openNotice = (page, id) => {
    const p = P.of(page);
    const x = P.notices(page).find((n) => n.id === id);
    if (!p || !x || !(x.rows || []).length) return;
    P.focus(page, '[data-act="present-notice"][data-id="' + CSS.escape(id) + '"]');
    const run = runOf(page);
    if (noticeOpen(page, x)) { ui('presentCheck')[page] = null; ui('presentCell')[page] = null; return; }    // (the checks stay open)
    ui('presentChecks')[page] = true;
    const t = p.checkTable || { run: [], tone: [] };
    const r = t.run.find((y) => y.id === x.rows[0]);
    if (r) { ui('presentCheck')[page] = { run, id: r.id }; return; }
    const tr = t.tone.find((y) => y.id === x.rows[0]);
    if (tr) {
      const part = Object.keys(tr.cells).find((k) => tr.cells[k].label === tr.label) || Object.keys(tr.cells)[0];
      ui('presentCell')[page] = { run, row: tr.id, part, key: tr.id + '|' + part };
    }
  };

  // -- the run's flag: its worst fault, then its reservation, a few words each (the page head's run line) ----------------
  P.flags = (page) => {
    const p = P.of(page);
    return p ? (p.flags || []).map((x) => ({ level: x.level, mark: x.mark, text: QA.present.named(page, x.text) })) : [];
  };

  // -- the DAC check page: its verdict line and summary table first, open; "The DAC, as this run played it" after the cards ---
  // (present.summary: a row a check, what it found, how it stands and why, its evidence under it; or a finding)
  const SUM_MARK = { measured: '·' };
  // a row's evidence opener: a labelled control, as a card's Detail is, reached and opened by the keyboard
  const evBtn = (x, on) => `<button type="button" class="link ck-ev-btn" data-act="present-check" data-id="${esc(x.id)}" aria-expanded="${on}" aria-label="Evidence of ${esc(x.name)}">${on ? 'Evidence ▾' : 'Evidence ▸'}</button>`;
  const summaryTableHtml = (page, p) => {
    const s = p.summary || { rows: [] }, t = p.checkTable || { run: [], tone: [] }, opened = ui('presentCheck', page);
    const L = s.line || {};
    const mark = L.level === 'bad' ? '✗' : L.level === 'warn' ? '!' : '✓';
    const line = `<div class="cs-line ${L.level === 'bad' ? 'bad' : L.level === 'warn' ? 'warn' : 'ok'}"><span class="nmark" aria-hidden="true">${mark}</span><span class="cs-text">${escNb(QA.present.named(page, L.text || ''))}</span></div>`;
    tips = []; tipN = 0;
    const body = (s.rows || []).map((x) => {
      const r = t.run.concat(t.tone).find((y) => y.id === x.id), on = !!(r && opened && opened.run === runOf(page) && opened.id === x.id);
      const head = rowHead({ name: x.name, hover: x.hover, topic: x.topic });
      const res = `<span class="vw ${LCLASS[x.label] || 'v-na'}"><i aria-hidden="true">${esc(x.mark || SUM_MARK[x.label] || '')}</i>${esc(x.labelWord)}</span>`;
      // (its result and why in one cell, the why after the word; where it fell short, the notice and its evidence say)
      const why = x.why || '';
      const whyTip = r && x.label !== 'confirmed' ? (r.tip || '') : '';
      const btn = r ? evBtn(x, on) : '';
      return `<tr class="${on ? 'ck-open' : ''}${x.label === 'failed' ? ' ck-failed' : ''}" data-row="${esc(x.id)}">${head}<td class="w cs-found">${escNb(QA.present.named(page, x.found || '—'))}</td><td class="w cs-res">${res}${why ? ' ' + tipped(`<span class="vw-more">${escNb(QA.present.named(page, why))}</span>`, whyTip) : ''}</td><td class="n">${btn}</td></tr>`
        + (on && r ? `<tr class="ck-ev"><td colspan="4">${evidenceHtml(page, p, r)}</td></tr>` : '');
    }).join('');
    const table = `<table class="dt ck-run cs-table" aria-label="Checks"><colgroup><col class="c-check"><col class="c-found"><col class="c-result"><col class="c-open"></colgroup><thead><tr><th scope="col" class="what">Check</th><th scope="col" class="what">Found</th><th scope="col" class="what">Result, and why</th><th scope="col" class="n">Evidence</th></tr></thead><tbody>${body}</tbody></table>`;
    // (what is not a check of this run, under the table: the polarity, the readings limited by the analyzer or signal)
    const notes = (s.notes || []).map((x) => {
      const r = t.run.concat(t.tone).find((y) => y.id === x.id), on = !!(r && opened && opened.run === runOf(page) && opened.id === x.id);
      const name = tipped(`<b>${esc(x.name)}:</b>`, x.hover || '') + (x.topic ? QA.infoBtn(x.topic, 'About ' + x.name, { name: x.name }) : '');
      return `<div class="cs-note-row" data-row="${esc(x.id)}"><span class="cs-note-text">${name} ${escNb(QA.present.named(page, x.text || ''))}</span>${r ? evBtn(x, on) : ''}</div>`
        + (on && r ? `<div class="ck-ev cs-note-ev">${evidenceHtml(page, p, r)}</div>` : '');
    }).join('');
    return `<section class="cs-summary${(s.rows || []).some((x) => x.label === 'failed') ? ' bad' : ''}" aria-label="The check, in short">${line}${table}${notes ? `<div class="cs-notes">${notes}</div>` : ''}${tipsHtml()}</section>`;
  };
  // the DAC as set now, beside what the run recorded, by each row's key (GET /state's dac block and the dac settings)
  const NOT_ENTERED = 'not entered';      // a field of the person's left empty, said one way everywhere (app/dacviews.py NOT_ENTERED)
  P.NOT_ENTERED = NOT_ENTERED;
  const setNow = (key) => {
    const st = QA.S.server || {}, S = st.settings || {}, d = S.dac || {}, sd = st.dac || {}, digital = QA.isDigital ? QA.isDigital(S) : true;
    const v = (x, why) => (x === null || x === undefined || x === '' ? { t: null, why } : { t: String(x) });
    const finite = (x) => x !== null && x !== undefined && x !== '' && isFinite(x);
    switch (key) {
      case 'source': return v(d.source ? QA.termChoice('dac', 'source', d.source) : d.source, 'none chosen');
      // (none chosen is said so, never the device the program last held: the next-run line says the same)
      case 'device': return v(d.device && sd.device ? sd.device.name : null, digital ? (d.source === 'Audio device' ? 'none chosen: choose one under Signal source' : 'none') : 'the analyzer plays');
      case 'format': return v(digital ? QA.dacFormat(d) : null, 'no digital source');
      // (since 0.30.0: test files this computer plays itself go to the device chosen, with sole use)
      case 'held': {
        const itself = d.source === 'Test files' && d.player !== 'I play them' && sd.computerPlays === 'device';
        const dev = itself ? (sd.devices || []).find((x) => x.id === d.device) : null;
        if (itself) return v(dev ? dev.name + ', for this program alone, at each file’s rate' : null, 'none chosen: choose one under Signal source');
        return v(d.source === 'Test files' ? 'No readback on this route' : QA.dacHeldWords ? QA.dacHeldWords(sd) : null, '');
      }
      case 'reported': { const rb = sd.readback; return v(rb ? P.readbackWords(rb) : null, sd.open ? 'the device answered nothing' : 'no device opened'); }
      case 'player': return v(d.source === 'Test files' ? QA.termChoice('dac', 'player', d.player) : null, 'not on this route');
      case 'conversion': return v(d.source === 'Test files' && d.player === 'I play them' ? QA.termChoice('dac', 'conversion', d.conversion || 'None') : null, 'not on this route');
      case 'about': return v(sd.device && sd.device.about, '');
      // (what a later run of this DAC and format takes now: the project's last check's, or the level sweep's for DSD)
      // (a PCM level beside a DSD format set now, or the other way: not this format's, said so)
      case 'l1now': if (d.format === 'DSD') return { t: null, why: 'a DSD format is set now' }; return v(finite(sd.l1Dbfs) ? QA.dacNum(+sd.l1Dbfs, 'dBFS') + (sd.runId ? ', from run ' + sd.runId : '') : null, sd.l1Why || (sd.checkedWords ? 'not checked as set up now' : sd.runId ? 'not found in that check' : 'no DAC check yet'));
      case 'l2now': if (d.format === 'DSD') return { t: null, why: 'a DSD format is set now' }; return v(sd.l2V > 0 ? QA.si(+sd.l2V, 'V') + ' · ' + QA.dacNum(QA.dbuOf(+sd.l2V), 'dBu', true) + (sd.runId ? ', from run ' + sd.runId : '') : null, sd.l2Why || (sd.checkedWords ? 'not checked as set up now' : sd.runId ? 'not found in that check' : 'no DAC check yet'));
      case 'hinow': if (d.format !== 'DSD') return { t: null, why: 'a PCM format is set now' }; return v(finite(sd.l1DbSacd) ? QA.dacNum(+sd.l1DbSacd, 'dB SA-CD', true) + (sd.l1DbSacdRunId ? ', from run ' + sd.l1DbSacdRunId : '') : null, 'not measured as set up now');
      // (a field of the person's left empty: "not entered", one wording, plain: 0.39.0)
      case 'shownRate': case 'volume': case 'shows': case 'shownFilter': case 'shownMode': case 'shownFirmware': return v(d[key], NOT_ENTERED);
      case 'shownFormat': return v(d.shownFormat === 'Not asked' ? null : d.shownFormat, NOT_ENTERED);
      case 'fullScaleV': return v(+d.fullScaleV > 0 ? QA.si(+d.fullScaleV, 'V') : null, NOT_ENTERED);
      case 'output': case 'control': case 'supply': return v(d[key], NOT_ENTERED);
      case 'mainsV': return v(+d.mainsV > 0 ? QA.sig(+d.mainsV) + ' V' : null, NOT_ENTERED);
      case 'computer': return v(d.computer === 'Not stated' ? null : QA.termChoice('dac', 'computer', d.computer), NOT_ENTERED);
      case 'warmupMin': return v(+d.warmupMin > 0 ? QA.sig(+d.warmupMin) + ' min, as entered, not timed' : null, NOT_ENTERED);      // (as a run records it)
      case 'temperatureC': return v(+d.temperatureC > 0 ? QA.sig(+d.temperatureC) + ' °C' : null, NOT_ENTERED);
      case 'emphasis': return v(!d.emphasis || d.emphasis === 'Not stated' ? null : d.emphasis, NOT_ENTERED);
      // (what a later run takes from the project's last check, and which run)
      case 'gainnow': return v(finite(sd.gainDbVfs) ? QA.dacNum(+sd.gainDbVfs, 'dB(V/FS)', true) + (sd.runId ? ', from run ' + sd.runId : '') : null, sd.runId ? 'not measured in that check' : 'no DAC check yet');
      case 'clocknow': return v(finite(sd.ppm) ? QA.dacNum(+sd.ppm, 'ppm', true) + ' against the analyzer’s clock' + (sd.runId ? ', from run ' + sd.runId : '') : null, sd.runId ? 'no clock fit in that check' : 'no DAC check yet');
      default: return { t: null, why: '' };
    }
  };
  // what the state says of the DAC beside the run: the device's own words, a check not made as set now, a restore waiting
  const setNowNotes = () => {
    const sd = (QA.S.server || {}).dac || {}, notes = [];
    if (sd.words) notes.push(sd.words);
    if (sd.checkedWords) notes.push(sd.checkedWords);
    (sd.restorePending || []).forEach((x) => notes.push('A restore waits: ' + (x.name || x.deviceName || x.deviceId || 'a device') + (x.why ? ', ' + x.why : '') + '.'));
    return notes.map((t) => `<p class="muted cs-note">${esc(P.checkPlain(P.plain(P.public(t))))}</p>`).join('');      // (in the page's words: no L1 or L2)
  };
  // (a reason as the page says it: no clause; a field of the person's left empty says "not entered", plain)
  const dash = (x) => (x.why === NOT_ENTERED ? `<span class="dash">${NOT_ENTERED}</span>` : `<span class="dash">— (${esc(P.public(x.why || NOT_ENTERED))})</span>`);
  const asPlayedHtml = (page, p) => {
    const rows = p.asPlayed || [], run = runOf(page);
    const tr = (x) => {
      const now = setNow(x.key), was = x.run === null || x.run === undefined ? null : String(x.run);
      // (set otherwise now: its figure, never the run it came from)
      const moved = was !== null && now.t !== null && was !== now.t.replace(/, from run \S+$/, '');
      const nowCell = now.t !== null ? (moved ? `<span class="cs-moved" tabindex="0" data-tip="Set otherwise now than when the run played" aria-describedby="${QA.tipId('Set otherwise now than when the run played')}">${escNb(now.t)}</span>` : escNb(now.t)) : now.why ? dash(now) : '';
      return `<tr><th scope="row" class="what">${esc(x.name)}</th><td class="w">${was !== null ? escNb(was) : dash(x)}</td><td class="w">${nowCell}</td></tr>`;
    };
    const group = (g, title) => { const xs = rows.filter((x) => x.group === g); return xs.length ? `<tr class="cs-group"><th scope="rowgroup" colspan="3">${esc(title)}</th></tr>` + xs.map(tr).join('') : ''; };
    return `<section class="detail cs-played" aria-label="The DAC, as this run played it"><div class="card-head"><h2 class="hd"><b>The DAC, as this run played it</b></h2>${QA.infoBtn('dac_as_played', 'About the DAC as the run played it')}<span class="muted" style="font-size: 12px">as run ${esc(run)} recorded it, beside what is set now</span></div>`
      + `<table class="dt cs-played-t" aria-label="The DAC, as this run played it"><thead><tr><th scope="col" class="what">Type / parameter</th><th scope="col" class="what">As run ${esc(run)} played it</th><th scope="col" class="what">Set now</th></tr></thead><tbody>${group('device', 'The DAC and its route')}${group('said', 'What you entered')}</tbody></table>`
      + setNowNotes() + '</section>';
  };
  // the DAC check page with no run on show: the DAC as set now, the same rows, and what the state says of it
  // the filter, mode and firmware an earlier version kept in one field (dac.shows), whenever it holds text
  const oneFieldNow = () => !!String((((QA.S.server.settings || {}).dac || {}).shows) || '').trim();
  P.dacSetNow = () => {
    const files = ((QA.S.server.settings || {}).dac || {}).source === 'Test files', dsd = ((QA.S.server.settings || {}).dac || {}).format === 'DSD';
    const keys = [['device', 'source', 'Signal source']].concat(files ? [['device', 'player', 'Playback mode']].concat(((QA.S.server.settings || {}).dac || {}).player === 'I play them' ? [['device', 'conversion', 'Player conversion']] : []) : [['device', 'device', 'Device'], ['device', 'about', 'About it']],
      [['device', 'format', 'Format'], ['device', 'held', 'Playback device'],
      ['device', 'reported', 'Format the device reported'], ['device', dsd ? 'hinow' : 'l1now', dsd ? 'Maximum input level (DSD), used by the measurements' : 'Maximum input level, used by the measurements'],
      ['device', 'l2now', 'Maximum output level, used by the measurements'], ['device', 'gainnow', 'Gain, used by the measurements'], ['device', 'clocknow', 'Clock offset, as last checked'],
      ['said', 'shownRate', 'DUT sample rate'], ['said', 'shownFormat', 'DUT audio format'],
      ['said', 'volume', 'DUT volume setting'], ['said', 'fullScaleV', 'Rated full-scale output'], ['said', 'shownFilter', 'DUT filter'], ['said', 'shownMode', 'DUT mode'],
      ['said', 'shownFirmware', 'DUT firmware']].concat(oneFieldNow() ? [['said', 'shows', 'DUT filter, mode and firmware']] : [], [
      ['said', 'output', 'DUT output configuration'], ['said', 'control', 'DUT volume control'], ['said', 'supply', 'DUT power supply'], ['said', 'mainsV', 'Mains voltage'],
      ['said', 'computer', 'Computer earthing'], ['said', 'warmupMin', 'Warm-up time'], ['said', 'temperatureC', 'Room temperature'], ['said', 'emphasis', 'DUT de-emphasis']]));
    const tr = (k) => { const now = setNow(k[1]); return now.t === null && !now.why ? '' : `<tr><th scope="row" class="what">${esc(k[2])}</th><td class="w">${now.t !== null ? escNb(now.t) : dash(now)}</td></tr>`; };
    const group = (g, title) => `<tr class="cs-group"><th scope="rowgroup" colspan="2">${esc(title)}</th></tr>` + keys.filter((k) => k[0] === g).map(tr).join('');
    return `<section class="detail cs-played" aria-label="The DAC, as set now"><div class="card-head"><h2 class="hd"><b>The DAC, as set now</b></h2>${QA.infoBtn('dac_set_now', 'About the DAC')}<span class="muted" style="font-size: 12px">${esc(QA.dacCheckRunning && QA.dacCheckRunning() ? 'the DAC check is running: its results show when it ends' : 'no DAC check yet: Run on this page makes the DAC check')}</span></div>`
      + `<table class="dt cs-played-t" aria-label="The DAC, as set now"><tbody>${group('device', 'The DAC and its route')}${group('said', 'What you entered')}</tbody></table>` + setNowNotes() + '</section>';
  };

  // Four cards take one row where the column holds them with every figure whole (app.css, 1240 to 1439 wide: .row4);
  // a figure that would run past its card's edge keeps them two by two. Run after the cards are drawn, on every render,
  // with the stacks that all result cards stand in (QA.cardsStack).
  // While the page's measurement is live (live mode, or a run of it in progress) the figures change at each redraw:
  // once they are two by two they stay two by two until it ends, so a figure a character longer or shorter never
  // flips the cards between one row and two, and the graph under them never jumps.
  QA.cardsLive = (page) => {
    const j = QA.S.server && QA.S.server.job;
    return !!page && !!((QA.S.live && QA.S.live.measurement === page) || (QA.jobActive && QA.jobActive(j) && j.progress && j.progress.measurement === page));
  };
  QA.cardsFit = (el, page) => {
    if (!el || !el.querySelectorAll) return;
    const live = QA.cardsLive(page), held = QA.S.cardsTwo || (QA.S.cardsTwo = {});
    if (!live) delete held[page];
    const all = Array.prototype.slice.call(el.querySelectorAll('.cards')), grids = all.filter((c) => !c.classList.contains('ledger'));      // (a ledger has no stacks)
    all.forEach(unstack);                                            // (measured in the columns that fit now, not in those of before)
    Array.prototype.forEach.call(el.querySelectorAll('.cards.four'), (c) => {
      if (live && held[page]) { c.classList.remove('row4'); return; }
      c.classList.add('row4');
      const over = Array.prototype.some.call(c.querySelectorAll('.pc'), (pc) => {
        const R = pc.getBoundingClientRect();
        return Array.prototype.some.call(pc.querySelectorAll('.tfig, .tsub, .pc-alt, .tile-head .nw, .stand, .pc-detail'), (x) => { const r = x.getBoundingClientRect(); return r.width > 0 && r.right > R.right - 11; });
      });
      if (over) { c.classList.remove('row4'); if (live) held[page] = true; }
    });
    grids.forEach(QA.cardsStack);
    // (a card that grows or shrinks with no render, a font that arrives late among the causes: its stack follows in the next frame)
    if (typeof ResizeObserver === 'undefined') return;
    if (stackWatch) stackWatch.disconnect();
    stackWatch = new ResizeObserver(() => requestAnimationFrame(() => { grids.forEach((c) => { if (c.isConnected && c.dataset.stacked !== heightsOf(c)) QA.cardsStack(c); }); }));
    grids.forEach((c) => c.querySelectorAll(':scope > .pc').forEach((pc) => stackWatch.observe(pc)));
  };
  let stackWatch = null;
  const PLACED = ['grid-row', 'grid-column', 'margin-top'], bare = (e) => PLACED.forEach((x) => e.style.removeProperty(x));
  const unstack = (c) => { c.querySelectorAll(':scope > .pc, :scope > .cards-bar').forEach(bare); };
  const heightsOf = (c) => Array.from(c.querySelectorAll(':scope > .pc')).map((pc) => { const r = pc.getBoundingClientRect(); return r.width.toFixed(1) + 'x' + r.height.toFixed(1); }).join(' ');
  // The stacks (docs/ui-rules.md, rule 1): card i in column i mod n of the grid, as tall as what it holds, one gap under the card over
  // it. All of them are in the grid's first row, each with the height of those over it as its margin, so that they keep their order in
  // the page, which is the keyboard's and a screen reader's too, whatever their heights.
  QA.cardsStack = (c) => {
    const cards = Array.prototype.slice.call(c.querySelectorAll(':scope > .pc')), bar = c.querySelector(':scope > .cards-bar');
    const put = (e, col, top) => { e.style.gridRow = '1'; e.style.gridColumn = col; e.style.marginTop = top + 'px'; };
    unstack(c);
    if (bar) bar.classList.remove('in-row');
    if (!cards.length) return;
    const st = getComputedStyle(c), n = st.gridTemplateColumns.split(' ').filter(Boolean).length, gap = parseFloat(st.rowGap) || 0, ends = Array.from({ length: n }, () => -gap);
    const tall = cards.map((pc) => pc.getBoundingClientRect().height);
    c.dataset.stacked = heightsOf(c);
    cards.forEach((pc, i) => { const k = i % n; put(pc, String(k + 1), ends[k] + gap); ends[k] += gap + tall[i]; });
    // (1240 to 1439 wide: the cards' buttons, Cards to All results, under the stacks that the last row of cards leaves shorter by a card,
    // level with the foot of the longest; where that row is full, where they do not fit there, and at every other width, a row
    // of their own under the cards)
    const from = cards.length % n;
    if (!bar || !QA.band1280() || n < 2 || !from || c.querySelector(':scope > .pc-missing')) return;
    bar.classList.add('in-row');
    put(bar, (from + 1) + ' / -1', 0);
    const low = Math.max(...ends), top = Math.max(Math.max(...ends.slice(from)) + gap, low - bar.getBoundingClientRect().height);
    if (top < low - 1) { put(bar, (from + 1) + ' / -1', top); return; }
    bar.classList.remove('in-row');
    bare(bar);
  };

  // -- the page ------------------------------------------------------------------------------------------------------------
  // (parts: with the graph first, {head}: the run's notices go to its head, drawn over the graph, and are left out here;
  // the check page keeps its verdict and summary first, its notices after the cards, whatever the arrangement)
  const REGRADE_TIP = 'Grade this run against the limits as they are now. The verdict saved with it stays as it is.';
  const REGRADED_TIP = 'The verdict saved with this run, against the limits when it was measured, is unchanged.';
  P.page = (page, parts) => {
    const p = P.of(page);
    if (!p) return null;
    const live = liveOf(page);
    const r = live || QA.S.results[page], res = r.results;
    const editing = QA.S.ui.tilesEdit === page;
    const tiles = tabled(p) ? [] : QA.tileList(page, r, ownVerdict(p, r));
    const c = P.cards(page, p, tiles), gone = P.missing(p, tiles);
    const list = editing ? c.all : c.shown;
    const stale = !live && !!res && (!!QA.measuring(page) || QA.arriving(page));
    const notices = P.notices(page);
    const notes = notices.length ? `<div class="notices" role="group" aria-label="Notices">${notices.map((x) => noticeHtml(page, x)).join('')}</div>` : '';
    // (what the run played and could give no figure for, apart from what it never played; one reason said once for
    // the cards it holds for)
    const said = (xs) => {
      const by = [];
      xs.forEach((x) => { const w = x.why && !/^not measured in this run$/i.test(x.why) ? QA.present.named(page, P.public(x.why)) : '', g = by.find((b) => b.w === w); if (g) g.n.push(x.name || x); else by.push({ w, n: [x.name || x] }); });
      return by.map((g) => g.n.join(g.n.length === 2 ? ' and ' : ', ') + (g.w ? ' (' + g.w + ')' : '')).join('; ');
    };
    const one = (xs) => xs.map((x) => (x.name || x) + (x.why && !/^not measured in this run$/i.test(x.why) ? ' (' + QA.present.named(page, P.public(x.why)) + ')' : '')).join(xs.some((x) => String(x.name || x).indexOf(',') >= 0) ? '; ' : ', ');
    const noFig = gone.filter((x) => x.measured === true), notRun = gone.filter((x) => x.measured !== true);
    // (one block in the cards' grid, a line each: no gap of the grid between them)
    const missing = noFig.length || notRun.length ? `<div class="pc-missing">${noFig.length ? `<div><b>${NO_FIGURE}:</b> ${escNb(said(noFig))}</div>` : ''}`
      + `${notRun.length ? notRunHtml(page, notRun, said, one) : ''}</div>` : '';
    const allOpen = everyOpen(page);
    // (an analysis again under way: what is shown stays, said what it is, till the new one is in; one that failed: why,
    // over the last good one)
    const rdA = !live && QA.readingOf(page, 'analysis', runOf(page));
    const before = p.mode.analysis === 'analysed again' ? 'the earlier analysis' : 'the run as measured';
    // (the analysis landed but its figures not yet fetched: the ones drawn are the earlier, said so till they come)
    const coming = !live && !rdA && r && (r.reading || []).some((x) => x.for === 'analysis');
    const held = rdA && rdA.state === 'held';
    const failed = !live && !rdA && r && r.readFailed ? `<span class="mode-failed" role="status">${escNb(r.readFailed)} · ${before} is shown, without the last change</span>` : '';
    const again = live ? (live.stopped ? '' : `<span class="muted">Continuous: the readings keep updating</span>`) : rdA
      ? `<span class="mode-busy" role="status" aria-busy="true" tabindex="0" data-tip="${held ? 'Its recording is read once the measurement in progress ends' : 'Under today’s settings; what is shown stays until it is in'}" aria-describedby="${QA.tipId(held ? 'Its recording is read once the measurement in progress ends' : 'Under today’s settings; what is shown stays until it is in')}">${held ? 'Recalculated once the measurement ends' : 'Recalculating…'}</span><span class="muted">${before} is shown meanwhile</span><button type="button" class="small-btn" data-act="present-mode" data-v="as measured" title="Stop analysing it again and show the run as it was measured">Show as measured</button>`
      : coming ? `<span class="mode-busy" role="status" aria-busy="true">The new analysis is on its way…</span><span class="muted">${before} is shown meanwhile</span>`
      : p.mode.analysis === 'analysed again'
      // (after a failure the figures are an earlier analysis: never said to be today's)
      ? `${failed ? '' : '<span class="mode-on">Recalculated under today’s settings</span>' + takenOut(r)}${failed}<button type="button" class="small-btn" data-act="present-mode" data-v="as measured">Show as measured</button>`
      : (QA.S.ui.analysing || {})[page] === runOf(page) ? `<button type="button" class="small-btn" disabled aria-busy="true">Analysing its recording</button>`
      // (0.52.0) a run with nothing to read again (its readings saved, no recording): the button off, the cause beside it
      : p.mode.recalc === false ? `${failed}<button type="button" class="small-btn" disabled aria-disabled="true" aria-describedby="recalcWhy">Recalculate</button><span class="muted" id="recalcWhy">${esc(p.mode.recalcWhy || '')}</span>`
      : `${failed}<button type="button" class="small-btn" data-act="present-mode" data-v="analysed again" title="Analyse its recording again with today’s settings and limits">Recalculate</button>`;
    // the verdict on show: the one saved with the run; graded against today's limits only when asked, said so, and
    // never saved (0.44.0)
    const S0 = QA.settings() || {};
    const regrade = live || rdA || coming || p.mode.analysis !== 'as measured' || !runOf(page) || !r || !r.results ? ''
      : r.gradedNow ? `<span class="mode-on regraded" tabindex="0" data-tip="${esc(REGRADED_TIP)}" aria-describedby="${QA.tipId(REGRADED_TIP)}">Graded against today’s limits</span><button type="button" class="small-btn" data-act="present-regrade" data-v="off">Show the saved verdict</button>`
      : S0.limits && S0.limits.on ? `<button type="button" class="small-btn" data-act="present-regrade" data-v="on" title="${esc(REGRADE_TIP)}">Regrade against current limits</button>` : '';
    const stepsOn = p.kind === 'sweep' && P.stepsOpen(page);
    const steps = p.kind === 'sweep' ? `<button type="button" class="link" data-act="present-detail" data-fig="#steps" aria-expanded="${stepsOn}">${stepsOn ? 'Hide the ' + stepWord(p) + 's' : esc(stepsTitle(p))}</button>` : '';
    const menus = p.source !== 'dac' ? menusHtml(page, editing) : '', cols = ledger() ? ledgerCols(p, c.all) : null;
    const bar = `<div class="cards-bar">${cardsButton(editing, c.offs.length)}${again}${regrade}${menus}<span class="grow"></span><span class="cards-links">${steps}<button type="button" class="link" data-act="present-detail" data-fig="*" aria-expanded="${allOpen}">${allOpen ? 'Hide all results' : 'All results'}</button></span></div>`;
    // (the DAC check page: its verdict line and summary table first, open, in the checks' place; the DAC as the run
    // played it after the cards)
    // (its notices after the cards: a failed check is said by the verdict line and its row, its evidence and what to
    // do under the row; the others, the next run's, below the first screen's cards)
    const sum = p.summary ? summaryTableHtml(page, p) : '';
    const later = p.summary ? notices.filter((x) => x.cause !== 'failed') : [];
    const laterNotes = later.length ? `<div class="notices" role="group" aria-label="Notices">${later.map((x) => noticeHtml(page, x)).join('')}</div>` : '';
    const ahead = !!parts && !p.summary && !stale;
    if (ahead) parts.head = notes + (parts.head || '');
    return (stale ? '<div class="tiles-bar stale-note"><span>These results are from the run before; the new ones ' + (QA.measuring(page) ? 'come when this measurement ends.' : 'are on their way.') + '</span></div>' : '')
      + sum + (stale || p.summary || ahead ? '' : notes)
      // (what every card of the page is read against, where it is not each figure's own: said once, above them)
      + (p.pageNote ? `<div class="pc-page-note muted">${escNb(p.pageNote)}</div>` : '')
      + `<div class="cards-box">${editing ? layoutChoice() : ''}<div class="cards${gridClass(page, list.length)}">${ledger() && list.length ? ledgerHead(cols) : ''}${list.map((f) => cardHtml(page, p, f, r, editing, c.offs.indexOf(f.id) >= 0, tiles, cols)).join('')}${missing}${bar}</div></div>`
      + (stale ? '' : laterNotes) + detailHtml(page, p, tiles) + (p.summary ? asPlayedHtml(page, p) : checksHtml(page, p));
  };

  // -- a page only the analyzer's generator plays, on a converter project: why it is not read there, and where it is ----
  // (the Frequency response page: the latest frequency sweep's response, from the DAC block of the state, and one button
  // that opens that page on its Response view)
  P.ANALOGUE_ONLY = ['fr', 'zout', 'imp', 'cmrr'];          // (present.ANALOGUE_ONLY)
  P.ANALOG2 = ['wave', 'maxout', 'pop', 'gen', 'wf'];       // (present.ANALOG2: analogue runs alone, app.present_analog2)
  // every page not read on a DAC project: the four above, and three of those (app.present_analog2.ELSEWHERE); Switching
  // transients and Wow & flutter listen, and are read there
  P.NOT_ON_DAC = P.ANALOGUE_ONLY.concat(['wave', 'maxout', 'gen']);
  // where a DAC's nearest reading is made, for the three of present_analog2's: one button to that page
  const NEAREST = { wave: 'oob', maxout: 'dac', gen: 'thd' };
  const ELSEWHERE = {
    fr: 'A DAC’s frequency response is read with steady stepped tones, on the Stepped frequency sweep page.',
    zout: 'Output and input impedance play the analyzer’s own outputs into the device, while a DAC project plays test signals through the DAC: they are read in a project for an analogue device.',
    imp: 'Impedance reads a part on the impedance jig, not a DAC: it is read in a project whose Test configuration is Impedance jig.',
    cmrr: 'CMRR plays the analyzer’s own outputs into the device’s balanced input, while a DAC project plays test signals through the DAC: it is read in a project for an analogue device.',
  };
  // (and the three of app/present_analog2.py that play from the analyzer's outputs: its ELSEWHERE, word for word)
  const ELSEWHERE2 = {
    wave: 'Square & triangle response plays the analyzer’s own square or triangle into an analogue device, while a DAC project plays test signals through the DAC: a DAC’s step response and filter are read on Out-of-band tests.',
    maxout: 'Maximum output raises the analyzer’s own tone until the device distorts, while a DAC project plays test signals through the DAC: a DAC’s maximum input level is read by its check, DAC: device and path.',
    gen: 'The Signal generator plays from the analyzer’s own outputs, while a DAC project plays test signals through the DAC: a DAC’s own test tones are played and read on Level & distortion.',
  };
  Object.keys(ELSEWHERE2).forEach((k) => { ELSEWHERE[k] = ELSEWHERE2[k]; });
  // the page's one line on a converter project, for a control it disables (its hover line): '' elsewhere
  P.elsewhere = (page) => {
    const S = QA.settings && QA.settings();
    return P.NOT_ON_DAC.indexOf(page) >= 0 && S && QA.isDigital(S) ? 'Not read on a DAC project. ' + ELSEWHERE[page] : '';
  };
  P.converter = (page) => {
    const S = QA.settings && QA.settings();
    if (P.NOT_ON_DAC.indexOf(page) < 0 || !QA.isDigital(S)) return '';
    let more = NEAREST[page] ? `<div class="elsewhere-act"><button type="button" class="small-btn" data-act="nav" data-page="${esc(NEAREST[page])}">Open ${esc(QA.titles[NEAREST[page]] || NEAREST[page])}</button></div>` : '';
    if (page === 'fr') {
      const r = ((QA.S.server || {}).dac || {}).response;
      const ch = (c) => QA.chShown(c);
      const per = r && r.per ? Object.keys(r.per).map((c) => { const x = r.per[c] || {}, t = unsigned0(String(x.text || '—')); return ch(c) + ' ' + t + (x.unit && t !== '—' && t.indexOf(x.unit) < 0 ? (x.unit === '°' ? '' : ' ') + x.unit : '') + (x.where && t !== '—' ? ' ' + x.where : x.why ? ' (' + x.why + ')' : ''); }).join(', ') : '';
      more = r ? `<div class="elsewhere-sum"><b>Latest sweep, run ${esc(r.runId)}${r.format ? ' (' + esc(r.format) + ')' : ''}:</b> ${escNb((r.name || 'Response') + (per ? ': ' + per : ''))}</div>`
        : '<div class="elsewhere-sum">No frequency sweep in this project yet.</div>';
      more += `<div class="elsewhere-act"><button type="button" class="small-btn" data-act="present-sweep"${r ? ` data-run="${esc(r.runId)}"` : ''}>Open the Stepped frequency sweep</button></div>`;
    }
    return `<div class="pc-missing elsewhere" data-page="${esc(page)}"><div><b>Not read on a DAC project.</b> ${esc(ELSEWHERE[page])}</div>${more}</div>`;
  };

  // -- the graph's stimulus: a selector where the view draws one tone at a time, its name where it has one ---------------
  P.stimBar = (page) => {
    const p = P.of(page);
    if (!p) return '';
    const have = P.stimuli(page), on = P.stim(page);
    if (!on) return '';
    const word = p.stimWord || (p.source === 'dac' ? 'Tone' : 'Signal');
    const note = p.source === 'dac' ? [on.hz ? QA.hzShort(on.hz) : '', on.belowL1 ? '1 dB below the maximum input level' : on.re && on.re.reference !== 'L1' ? 're ' + on.re.reference : ''].filter(Boolean).join(' · ') : on.hz ? QA.hzShort(on.hz) : '';
    const trace = P.trace(page);
    const tone = p.source === 'dac' && (P.view(page) === 'spectrum' || P.view(page) === 'kept');
    // (its raw capture being read: said so, what the run kept drawn meanwhile)
    const tr = tone ? (trace === 'full' ? 'drawn from the raw capture' : trace === 'reduced' ? 'fitted signal and residual' + (P.view(page) !== 'spectrum' ? ', as the run saved them' : QA.readingOf(page, 'spectrum') ? ' for now; the tones its raw capture holds are offered once it is read' : ': the raw capture was not saved') : 'no trace saved of this tone') : '';
    // (not on the Intermodulation page: its spectrum's stems are the pairs' own readings, no fitted tone of the signal on show)
    const fit = tone && trace === 'full' && page !== 'imd' ? `<button type="button" class="legend${P.fitted(page) ? ' on' : ''}" data-act="present-fitted" aria-pressed="${P.fitted(page)}" title="The fitted level of each tone and harmonic, as stems">Fitted tones</button>` : '';
    // overlays and a second pane are drawn on the analogue spectrum; on one tone of a DAC run they are not offered
    const S = (QA.settings() || {})[page] || {};
    // (a DAC sweep's views take earlier sweeps laid over them: only the second pane is not drawn there)
    const sweepView = ['tvf', 'tvl', 'xtalk'].indexOf(page) >= 0 && !tone, ovOn = !sweepView && (QA.S.server.overlays[page] || []).length;
    const off = p.source === 'dac' && (ovOn || (S.panes && S.panes !== 'None')) ? '<span class="muted" style="font-size: 12px">' + (ovOn ? 'Overlays and the second pane are' : 'The second pane is') + ' not drawn on ' + (sweepView ? 'a DAC sweep' : 'one tone of a DAC run') + '.</span>' : '';
    const sel = have.length > 1 ? `<span class="seg" role="radiogroup" aria-label="${word}">${have.map((s) => `<button type="button" data-act="present-stim" data-v="${esc(s.id)}" class="${s.id === on.id ? 'on' : ''}" role="radio" aria-checked="${s.id === on.id}">${esc(s.name)}</button>`).join('')}</span>` : `<span class="stim-one"><b>${esc(on.name)}</b></span>`;
    return `<div class="stim-row" style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; width: 100%"><span class="stim"><span>${word}</span>${sel}</span><span class="muted" style="font-size: 12px">${esc([note, tr].filter(Boolean).join(' · '))}</span>${fit}${off}</div>`;
  };
  // the DAC page's views, as buttons in the graph's head
  P.viewSeg = (page) => {
    const p = P.of(page);
    if (!p || p.source !== 'dac') return '';
    const on = P.view(page);
    const btn = (v) => `<button type="button" data-act="present-view" data-v="${esc(v.id)}" id="view-${esc(v.id)}" class="${on === v.id ? 'on' : ''}" role="tab" aria-selected="${on === v.id}" aria-controls="plotBox">${esc(v.name)}</button>`;
    // (what the Graph setting lists, then the clock, in one row; the views rarely wanted folded under More, open while
    // one of them is on show, none lost)
    const all = p.views || [], more = all.filter((v) => v.more), main = all.filter((v) => !v.more);
    const open = more.length && (!!ui('presentViewsMore', page) || more.some((v) => v.id === on));
    const fold = more.length ? `<button type="button" data-act="present-views-more" aria-expanded="${!!open}" title="${esc(open ? 'Fold the other views' : (more.length === 1 ? 'One more view: ' : more.length + ' more views: ') + more.map((v) => v.name).join(', '))}">More ${open ? '▾' : '▸'}</button>` : '';
    const clock0 = main.filter((v) => v.id === 'clock'), rest = main.filter((v) => v.id !== 'clock');
    const clock = (open ? more : []).concat(clock0), n = rest.length + clock0.length + (more.length ? 1 : 0) + (open ? more.length : 0);
    // (one row that scrolls where they are few; where many, they wrap to a second line in sight)
    // (the tabs in rows of tabs of their own, "More" between them a plain button: two rows where it stands, one otherwise)
    if (!fold) return `<div class="seg${n > 6 ? '' : ' seg-row'}" role="tablist" aria-label="Graph">${rest.map(btn).join('')}${clock.map(btn).join('')}</div>`;
    return `<div class="seg${n > 6 ? '' : ' seg-row'}"><span class="seg-in" role="tablist" aria-label="Graph">${rest.map(btn).join('')}</span>${fold}<span class="seg-in" role="tablist" aria-label="Graph">${clock.map(btn).join('')}</span></div>`;
  };

  // -- Switching transients and Wow & flutter on a DAC project: they listen, and are read there; what each does there,
  // in one line (the three of app/present_analog2.py that play from the analyzer's outputs are not read there: above)
  const CONVERTER = {
    wf: { why: 'Wow & flutter reads the speed of a steady test tone: on a DAC project only a tone you play to the converter reaches the inputs, never the analyzer’s own.',
      near: 'A converter’s clock is read as jitter on J-test & jitter.', page: 'jtest' },
    pop: { why: 'Switching transients listens to the inputs: on a DAC project, the converter’s output while you switch it on or off.', near: '', page: '' },
  };
  P.converterOf = (page) => (CONVERTER[page] && QA.isDigital && QA.isDigital(QA.settings() || {}) ? CONVERTER[page] : null);
  P.converterNote = (page) => {
    const x = P.converterOf(page);
    if (!x) return '';
    const btn = x.page ? `<button type="button" class="small-btn" data-act="nav" data-page="${esc(x.page)}">Open ${esc(QA.titles[x.page] || x.page)}</button>` : '';
    return `<div class="notices conv-note" role="note" data-page="${esc(page)}" style="grid-column: 1 / -1"><div class="notice warn"><span class="nmark" aria-hidden="true">i</span><span class="ntext">${escNb(x.why + (x.near ? ' ' + x.near : ''))}</span><span class="nacts">${btn}</span></div></div>`;
  };
})();
