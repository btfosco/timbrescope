'use strict';
// Settings panels for every page. Each row carries data-set="group.key"; main.js sends changes to the API.
(() => {
  const QA = window.QA, esc = QA.esc, m = QA.m;
  const RANGES = [0, 6, 12, 18, 24, 30, 36, 42];
  const ISO3 = [20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000];

  // (0.31.0) The plan of the next converter run, as the program's planner works it out (GET /state's dac.plan,
  // app/dacsource.py plan_summary): never in the sequence editor, whose step is not the next run
  // (none while a sequence step is drawn, its settings not the project's: the module's own cr says so too)
  QA.dacPlan = (m, S, crArg) => (!crArg && !cr && QA.isDigital(S) ? ((((QA.S.server || {}).dac || {}).plan) || {})[m] || null : null);
  // a sweep's tones as the program's plan counts them (never worked out here), or the plan's refusal in its own words
  QA.dacCounted = (plan) => (plan && plan.refused ? { bad: plan.refused } : plan && plan.points ? { fact: plan.points + ' tones' + (plan.firstHz && plan.lastHz ? ' from ' + QA.hzShort(plan.firstHz) + ' to ' + QA.hzShort(plan.lastHz) : '') } : {});
  // What a DAC run does with the points chosen where that differs from the choice (app/dacsource.py _sweep and the DSD plan say
  // it in the run): DSD, its own points; ISO, every 2/3 octave, AES17's octaves; your list and the choices per octave, tones
  // added and left out. (ISO, every 1/3 octave, is played as chosen; that Start and Stop frequency are not used is said on them)
  // ref: whether 997 Hz is among the tones added (the Stepped frequency sweep's; crosstalk's has none, and no DSD form)
  QA.dacPointsWarn = (g, d, ref) => (d && d.format === 'DSD' ? (ref ? 'From a DAC playing DSD: its own octave points from 20 Hz; the points chosen are not used.' : 'Not measured from a DAC playing DSD.')
    : g.pts === 'ISO' ? 'A DAC run plays AES17’s octave points from 20 Hz instead of every 2/3 octave, and does not use Start and Stop frequency.'
    : g.pts === 'ISO3' ? '' : g.pts === 'Custom' ? 'From a DAC: your list sorted, doubles dropped, none above the band edge; a low and a top tone' + (ref ? ' and 997 Hz' : '') + ' added where none is near.'
      : 'From a DAC: these points from Start to Stop frequency, none above the band edge; a low and a top tone' + (ref ? ' and 997 Hz' : '') + ' added where none is near.');
  // Data logging's duration on a DAC run: the plan's logged samples and their spacing, or its refusal
  // (files the person plays: nothing holds them to the spacing, so none is said)
  // (A10, 0.39.0: each sample plays as a part of its own, so the samples lie further apart than the spacing asked and the run
  // can last longer than Measurement duration: said with the program's own estimate of a part, QA.dacPartS)
  // (after the duration as a clock, in one line with it)
  QA.dacLogged = (plan, S) => {
    const at = S && S.trend ? QA.clock(S.trend.duration) : '';
    return plan && plan.refused ? { bad: at + ' · ' + plan.refused } : plan && plan.samples ? { fact: at + ' · from a DAC: ' + plan.samples + ' logged samples' + (S && S.dac && S.dac.source === 'Test files' && S.dac.player === 'I play them' ? '.' : QA.dacLogSpan(plan, S)) }
      : { warn: at + ' · from a DAC, at most 120 logged samples; a time too long for them is refused when Run is pressed.' };
  };
  // (fix 2, item 8) the samples' spacing and span as the plan and the route give them: a file each where test files are
  // played, so never closer than a part takes; "longer than Measurement duration" only where the span is
  QA.dacLogSpan = (plan, S) => {
    const files = !!(S && S.dac && S.dac.source === 'Test files');
    const gap = Math.max(+plan.spacingS || 0, files && S ? QA.dacPartS(S) : 0), span = Math.max(0, plan.samples - 1) * gap;
    const asked = S && S.trend ? +S.trend.duration : NaN;
    return ', about ' + QA.secs(gap) + ' apart' + (files && gap > (+plan.spacingS || 0) + 1e-9 ? ' (each plays as its own file)' : '') + ': about ' + QA.secs(span) + ' from first to last' + (isFinite(asked) && span > asked + 1e-6 ? ', longer than Measurement duration.' : '.');
  };
  // The set points a stepped sweep will play (the same rule as app/engine.py step_points).
  // A typed list of numbers ("20, 50, 1k"): the numbers, or null when something in it isn't one.
  QA.parseList = (text) => {
    const out = [];
    for (const tok of String(text || '').trim().split(/[,;\s]+/)) {
      if (!tok) continue;
      const x = /^([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)([km]?)$/.exec(tok.replace('−', '-'));
      if (!x) return null;
      out.push(parseFloat(x[1]) * (x[2] === 'k' ? 1e3 : x[2] === 'm' ? 1e-3 : 1));
    }
    return out;
  };
  // Whether a setting stands at `def`: a list of numbers by its numbers, however it was typed (the typographic minus sign, 1k for 1000)
  const LISTS = ['fr.marks', 'tvf.list', 'tvf.nest', 'tvl.list', 'tvl.nest'];
  const isAt = (g, k, v, def) => { const w = LISTS.indexOf(g + '.' + k) >= 0 ? (x) => QA.parseList(x) || x : (x) => x; return JSON.stringify(w(v)) === JSON.stringify(w(def)); };
  // Whether a level sweep's own list, in the unit that its levels are set by, is one that a run refuses (engine.level_list): none, a
  // word, a level at the output that is not above 0, or one at the generator above 0 dBV
  QA.badLevelList = (T) => { const l = QA.parseList(T.list); return T.plan === 'Custom' && (!l || !l.length || l.some((x) => (T.drive === 'Generator' ? x > 0 : !(x > 0)))); };
  QA.stepPoints = (g, kind, meas) => {
    if (kind === 'tvl' && (meas || 'tvl') === 'tvl' && g.plan === 'Custom') {     // your own list, lowest first, as dBV
      const d = g.drive && g.drive !== 'Generator' ? QA.drive('tvl') : null, l = QA.parseList(g.list);
      if (!l || !l.length || (d && d.err)) return [];
      const dbv = d ? l.filter((x) => x > 0).map((x) => (d.unit === 'V' ? 20 * Math.log10(x) : 10 * Math.log10(x * d.R))) : l;
      return Array.from(new Set(dbv)).sort((a, b) => a - b);
    }
    if (kind === 'tvl') {
      let a = g.from, b = g.to;
      const st = Math.abs(g.step);
      if (g.drive && g.drive !== 'Generator') {      // set at the output: the steps are output levels, dB apart
        const d = QA.drive(meas || 'tvl');
        if (!d || !isFinite(d.targetDbv)) return [];
        a = d.fromDbv; b = d.targetDbv;
      }
      if (!(st > 0) || !isFinite(a) || !isFinite(b)) return [];
      const n = Math.floor(Math.abs(b - a) / st + 1e-9) + 1, out = [];
      if (n > 400) return [];                         // the engine refuses more than 400 steps
      for (let i = 0; i < n; i++) out.push(a + Math.sign(b - a) * st * i);
      if (Math.abs(out[out.length - 1] - b) > 1e-9) {
        if (out.length > 1 && Math.abs(out[out.length - 1] - b) < st / 4) out[out.length - 1] = b; else out.push(b);
      }
      return out;
    }
    const lo = g.start, hi = g.stop, pts = kind === 'fr' ? g.ppo : g.pts;
    if (!(lo > 0) || !(hi > lo)) return [];
    if (pts === 'ISO3' || pts === 'ISO') {
      // the series as the app plays it (GET /schema's isoPoints): ISO every other third-octave centre anchored on 1 kHz, so
      // 25 Hz to 16 kHz; the same worked out here while the schema hasn't come
      const i1k = ISO3.indexOf(1000), given = ((QA.S.schema || {}).isoPoints || {})[pts];
      const iso = Array.isArray(given) && given.length ? given : pts === 'ISO3' ? ISO3 : ISO3.filter((f, i) => i % 2 === i1k % 2);
      return iso.filter((f) => f >= lo * 0.999 && f <= hi * 1.001);
    }
    if (pts === 'Custom') { const l = QA.parseList(g.list); return l ? l.filter((f) => f >= 1 && f <= QA.rate() * 0.45) : []; }
    const per = pts === 'PPO' ? +g.perOct : { '1': 1, '3': 3, '6': 6, '12': 12 }[pts];
    const lin = kind === 'tvf' && g.spacing === 'Linear';
    const n = per ? Math.max(2, Math.round(Math.log2(hi / lo) * per) + 1) : pts === 'N' ? Math.round(+g.count) : parseInt(pts, 10);
    if (!(n >= 2) || n > 400) return [];
    const out = [];
    for (let i = 0; i < n; i++) out.push(lin ? lo + (hi - lo) * i / (n - 1) : lo * Math.pow(hi / lo, i / (n - 1)));
    return out;
  };
  // how long a tone from an outside source must last to be recorded (app/outside.py least_tone_s)
  QA.outsideNeed = (G) => { const r = QA.rate(), blk = 4096 * Math.max(1, Math.floor(r / 48000)) / r; return 0.5 + 3 * blk + (G.fft || 32768) * (G.avg || 1) / r + 0.2; };
  QA.stepTime = (n, fft, dwell, settle) => n * ((fft || 32768) / QA.rate() + 0.12 + (dwell || 0)) * (settle ? 2 : 1);
  // Adaptive FFT size: the size chosen, doubled until the tone sits on bin 32 or higher (256k at most).
  QA.adaptN = (f, fft) => { let n = fft; while (n * f / QA.rate() < 32 && n < 262144) n *= 2; return n; };
  // A stepped sweep's time with averages and, for the frequency sweep, adaptive sizes.
  QA.sweepTime = (meas, G, pts) => pts.reduce((a, f) => a + QA.stepTime(1, (meas === 'tvf' && G.fftMode === 'Adaptive' ? QA.adaptN(f, G.fft) : G.fft) * (G.avg || 1), G.dwell, G.settle), 0) + (G.floor === 'On' ? G.fft / QA.rate() + 0.4 : 0);

  // cr: the creator's step while its panels are drawn (QA.panels(meas, {creator})), else null
  let page = 'thd', S = null, results = null, cr = null;
  // DUT gain's fact: what it is taken off, as graph.js draws it (the spectrum and Bands, never in V or in W with no load; the
  // other views never), and in dBr against the left level nothing but a dBV figure; a gain changed that this run's readings
  // do not have yet, tagged "Not applied": what it will do, once applied
  const egHint = (reading, eg, ratio, units, group) => {
    const it = chg && chg.items ? chg.items[group + '.extGain'] : null, h = egHint0(reading, eg, ratio, units);
    return it && it.inReadings === false ? { fact: 'Not applied yet. Recalculate applies it' + (h.fact ? ': ' + QA.lowerFirst(h.fact) : '') } : h;
  };
  const egHint0 = (reading, eg, ratio, units) => {
    if (!eg) return {};
    const by = m(Math.abs(eg), eg % 1 ? 1 : 0) + ' dB ' + (eg > 0 ? 'lower' : 'higher');
    if (ratio) return { fact: 'Only the dBV figure on the ' + reading + ' card is ' + by };
    const spec = !(units === 'V' || (units === 'W' && !(QA.loadOf(results) > 0)));
    return { fact: 'The ' + reading.toLowerCase() + (spec ? ' and the spectrum are ' : ' is ') + by };
  };
  const markFor = (group, key) => {
    if (cr) return null;                                 // (a step has no run to differ from: ownOf says what it states)
    if (QA.isMeas(page)) return chg && chg.suppress[group + '.' + key] ? null : QA.changeOf(group, key, page);
    const ch = QA.S.server ? QA.S.server.changes : {};
    return QA.MEAS.some((mm) => ch[mm] && ch[mm].run.some((c) => c.group === group && c.key === key)) ? 'run' : null;
  };
  // -- a setting that is not at its default (docs/ui-rules.md, rule 6) ---------------------------------------------------------
  // The pages whose rows are marked where their setting is away from the default: a tinted row with a blue bar at its left, and
  // under the control "Default 1.4 s · Reset". The sequence editor's are always marked; a page is added here with the release
  // that gives it its arrangement. (Amber is another mark: a setting changed since the run on show, `chg` below)
  const MARKS_DEFAULT = QA.MARKS_DEFAULT = ['thd', 'fr', 'tvf', 'tvl', 'maxout', 'imp', 'wave', 'trend', 'pop', 'gen', 'wf', 'noise', 'imd', 'xtalk', 'cmrr', 'zout', 'dac', 'nmod', 'oob', 'lowlevel', 'jtest'];
  // How a row's setting stands to its default, or null where nothing is marked:
  // {kind: 'default', def} away from the default, which Reset puts back; in the sequence editor also {kind: 'project'}, stated in
  // the step in place of the project's, which Use project takes; {kind: 'token', def}, worked out when the step runs
  // (a page marks what its cards' Reset card puts back: its own settings but the view's, which say how a result is shown)
  // (unread: the cards being drawn stand in a closed line of settings that no run of this project reads, columnOf)
  let unread = false;
  const ownOf = (g, k) => {
    if (cr) return cr.mark ? cr.mark(g, k) : null;
    if (unread || idPre === 'hk-' || g !== page || MARKS_DEFAULT.indexOf(page) < 0) return null;
    const f = (((QA.S.schema || {}).groups || {})[g] || {})[k], def = QA.defaultIn(g, k, S[g]);
    return f && f.kind !== 'view' && !isAt(g, k, S[g][k], def) ? Object.assign({ kind: 'default', def }, QA.resetGuard(g, k, S[g], +S.analyzer.rate, def, S)) : null;
  };
  // its line under the control. words: the default as the control writes it, with its unit. A default that the app would refuse now is
  // named without a Reset, with why or what to change first, and one that takes a hidden setting with it names that too, "Default Sine at 1000 Hz" (QA.resetGuard)
  const ownLine = (g, k, lbl, own, words) => {
    if (!own) return '';
    // (a field with no label of its own, inside another's row, is named as the setting is)
    const at = `data-g="${esc(g)}" data-k="${esc(k)}"`, name = QA.lowerFirst(lbl || ((((QA.S.schema || {}).groups || {})[g] || {})[k] || {}).label || 'this setting'), id = ` id="${tie('d', g, k)}"`;
    const link = (act, text, say) => `<button type="button" class="linkish" data-act="${act}"${cr ? ` data-i="${cr.step}"` : ''} ${at} data-ck="${esc(g + '.' + k)}" aria-label="${esc(say)}">${text}</button>`;      // (data-ck: once pressed it is gone, and the keyboard goes to the choice it was of)
    if (own.kind === 'project') return `<div class="hint fact own-line"${id}>Set in this step · ${link('creator-unset', 'Use project', 'Use project, ' + name)}</div>`;
    const also = (own.also || []).map((x) => (((QA.S.schema || {}).groups || {})[g] || {})[x] || {});
    const def = `<span class="own-def">Default ${QA.keepUnits(esc([words].concat(also.map((f) => f.default + ' ' + f.unit)).join(' at ')))}</span>`;
    if (own.kind === 'token' || own.stuck) return `<div class="hint fact own-line"${id}>${def}${own.say ? ' · ' + esc(own.say) : ''}</div>`;
    return `<div class="hint fact own-line"${id}>${def} · ${link(cr ? 'creator-unset' : 'setting-reset', 'Reset', 'Reset ' + [name].concat(also.map((f) => QA.lowerFirst(f.label))).join(' and '))}</div>`;
  };
  // In the sequence editor a value worked out when the step runs has a tag beside its label
  const crLabel = (lbl, topic, g, k) => {
    const t = cr.tag(g, k);
    return `<div class="row-label"><span>${esc(lbl)}</span>${topic ? QA.infoBtn(topic, QA.about(lbl), { name: lbl, key: g + '.' + k }) : ''}${t ? `<span class="tag ${t.cls}" title="${esc(t.title)}">${esc(t.text)}</span>` : ''}</div>`;
  };
  const label = (lbl, topic, st, g, k) => (cr && g ? crLabel(lbl, topic, g, k) : plainLabel(lbl, topic, st, g, k));
  const plainLabel = (lbl, topic, st, g, k) => `<div class="row-label${st ? ' changed-' + st : ''}"><span>${esc(lbl)}</span>${topic && idPre === 'hk-' ? QA.sheetInfo(topic, QA.topicHover(topic) || QA.about(lbl)) : topic ? QA.infoBtn(topic, QA.about(lbl), { name: lbl, key: g && k ? g + '.' + k : '' }) : ''}${st ? chgTag(st, chg && g ? chg.items[g + '.' + k] : null, g && k ? g + '.' + k : null) : ''}</div>`;
  // A changed setting's tag, a word or two: whether the readings on show use it, as the app says of that setting
  // (changes' kind and inReadings: a run shown as measured draws some settings with today's at once). On a measurement's
  // page: the next run (a held live view's every change), the readings (or being analysed again with it), or not yet;
  // on another page, a setting some measurement's next run reads. Reached by the keyboard, its hover line its description.
  // (an analysis again under way tags only the settings it applies; one that failed tags those it could not apply)
  const pageReads = (key) => {
    const pg = QA.page(), rd = QA.isMeas(pg) ? QA.readingOf(pg, 'analysis') : null, r = QA.isMeas(pg) ? QA.resultsOn(pg) : null;
    return { applying: !!(rd && key && (rd.keys || []).indexOf(key) >= 0), held: !!(rd && rd.state === 'held'), failed: !!(!rd && r && r.readFailed && key && (r.readFailedKeys || []).indexOf(key) >= 0) };
  };
  const tagWords = (st, it, key) => { const pr = pageReads(key); return st === 'run' ? ['Next run', chg ? 'Changed since ' + chg.ref.since + ': the next run uses it' : 'Changed since this run: the next run uses it']
    : it && it.inReadings === false ? ['Not applied', 'Not in this run’s results yet: Recalculate applies it']
    : pr.failed ? ['Not applied', 'Its analysis again failed: the figures shown are from before it']
    : pr.applying && pr.held ? ['After the measurement', 'Applied once the measurement in progress ends']
    : pr.applying ? ['Being applied', 'The run is being recalculated with it; shown when in']
    : ['Applied', 'Changed since this run: its results already use it']; };
  const chgTag = (st, it, key) => {
    const t = tagWords(st, it, key), id = key ? ` id="${tie('t', ...key.split('.'))}"` : '';
    return `<span class="tag ${st}"${id} tabindex="0" data-tip="${esc(t[1])}" aria-describedby="${QA.tipId(t[1])}">${esc(t[0])}</span>`;
  };
  // -- what changed since the run on show, in the column of a measurement's page -----------------------------------------
  // chg, while that column is drawn: the changes by id ('group.key'), those a row or folded panel shows, what they are
  // compared with (ref) and whether a recipe runs (no Undo then). A changed row is marked (a tinted row, its tag), says the run on show's value as its
  // control writes it, and has an Undo of its own; a folded panel's head counts its changed rows; a change with no row
  // here has a row of its own under the line at the top, which counts them all and puts them all back.
  let chg = null;
  // (fit: how much room the row's control needs, QA.fitOf, or 'wide' for one that always takes the card's width: where the
  // card has it, the row's label stands at the left of the control, else over it: app.css, "a settings row". The hookup
  // sheet's boxes keep their own look)
  const fitAttr = (fit) => (idPre === 'hk-' ? '' : ` data-fit="${fit}"`);
  // (own: ownOf's answer: a row away from its default is tinted; one changed since the run as well keeps the change's look)
  const rowOpen = (g, k, st, fit, own) => {
    const it = chg && st && chg.items[g + '.' + k], away = own ? ' away' : '';
    return it ? `<div class="row chg ${st}${away}" data-chg="${esc(it.id)}"${fitAttr(fit)}>` : `<div class="row${away}"${fitAttr(fit)}>`;
  };
  // a number's field: one width at most, wherever it stands
  const numeric = (g, k) => (idPre !== 'hk-' && ((((QA.S.schema || {}).groups || {})[g] || {})[k] || {}).type === 'number' ? ' numeric' : '');
  // a choice's name as the control writes it, cut at its colon where it explains itself ("Auto: the smallest that fits")
  // (and at its first " · " or " (": "32k · 683 ms · 1.5 Hz bins", "Blackman-Harris (recommended)"), both values alike
  const shortWord = (t) => {
    const x = String(t);
    if (x.length <= 22) return x;
    const at = [': ', ' · ', ' ('].map((c) => x.indexOf(c)).filter((i) => i > 0);
    return at.length ? x.slice(0, Math.min.apply(null, at)) : x;
  };
  // a choice's value as its control names it, with the setting's unit where the name is a bare number ("+6" → "+6 dBV");
  // a value no option has, as the setting is written
  const choiceWords = (g, k, options, v) => {
    const sent = QA.sentinelWords(g, k, v);
    if (sent) return sent;
    const o = options.find((x) => String(optV(x)) === String(v));
    if (o === undefined) return QA.valueWords(g, k, v);
    return QA.choiceAsWritten(g, k, optLabel(g, k, o));
  };
  // a field's value as the field shows it, with its unit (the field's formatting, a level against the generator's
  // reference in dBrG); a sentinel in its words
  const fieldWords = (g, k, x, unit, rel, fmt) => {
    const sent = QA.sentinelWords(g, k, x);
    if (sent) return sent;
    if (x === null || x === undefined || x === '' || g + '.' + k === 'gen.file') return QA.valueWords(g, k, x);
    const t = (rel !== null && rel !== undefined ? m(+x - rel, 1) : fmt ? fmt(x) : String(x)).replace(/(^|, ?)-(?=\d)/g, '$1−');
    return t + (unit ? (unit.charAt(0) === ':' ? '' : ' ') + (rel !== null && rel !== undefined ? 'dBrG' : unit) : '');      // ("4:1")
  };
  const undoTip = (it, words) => (it.inferred ? 'Put back ' + words + ', as this run was made'
    : it.recorded === false ? 'Put back the default, ' + words
    : it.used === false ? 'Put back ' + words + ', the value saved with this run' : 'Put back ' + words + ', as ' + chg.ref.had);
  const wasUndo = (it, words) => (it.recipe ? `<span class="was-by">${esc(QA.lowerFirst(it.recipe))}</span>`
    : chg.busy || chg.ofSequence ? '' : `<button type="button" class="was-undo" data-act="revert-one" data-g="${esc(it.group)}" data-k="${esc(it.key)}" data-tip="${esc(undoTip(it, words))}" aria-describedby="${QA.tipId(undoTip(it, words))}" aria-label="${esc('Undo ' + it.label + ': put back ' + words)}">Undo</button>`);
  // the one form of a changed setting, on its row and in the card, each value as its control writes it (words,
  // nowWords; left out, as the setting is written), then its own Undo (none for a run that a sequence's step made: changedTop says why): one that waits for the next run, "This run
  // 1000 Hz → next run 2000 Hz" (a held live view: "When it stopped …"); one the readings use, or on a run shown as
  // measured do not yet, "Was 3 → now 5" ("this run" is the run whose results are on the page, whichever it is)
  const wasLine = (g, k, words, nowWords, undo) => {
    const it = chg && chg.items[g + '.' + k];
    if (!it || (chg.suppress[it.id] && !chg.inCard)) return '';          // (a row drawn unmarked: its values are in the card)
    const x = ((S || {})[g] || {})[k], files = g + '.' + k === 'gen.file' && it.was && x;      // (two files of one name: with the folders that differ)
    const w = files ? QA.fileWords(it.was, x) : words === undefined || words === null ? QA.valueWords(g, k, it.was) : words;
    const now = files ? QA.fileWords(x, it.was) : nowWords === undefined || nowWords === null ? QA.valueWords(g, k, x) : nowWords;
    const next = it.kind === 'run';
    // (a value this run's record does not hold but it was made with all the same: its value, said inferred, why on hover)
    const left = it.inferred ? `${next ? chg.ref.was : 'Was'} <b class="num">${QA.keepUnits(esc(w))}</b> <span class="was-inferred" tabindex="0" data-tip="${esc(it.inferredWhy || '')}" aria-describedby="${QA.tipId(it.inferredWhy || '')}">(${esc(it.inferredWord)})</span>`
      : it.recorded === false ? 'Not recorded with this run' : it.used === false ? 'Not used by this run'
      : `${next ? chg.ref.was : 'Was'} <b class="num">${QA.keepUnits(esc(w))}</b>`;
    const err = (QA.S.ui.revertErr || {})[it.id];
    return `<div class="was"><span class="was-text" id="${tie('w', g, k)}">${left} → ${next ? 'next run' : 'now'} <b class="num">${QA.keepUnits(esc(now))}</b></span>${undo || wasUndo(it, w)}</div>`
      + (err ? `<div class="hint bad" role="alert">${esc(QA.signed('bad', err))}</div>` : '');
  };
  // a choice's two values: this run's and the one the next run uses
  const wasChoice = (g, k, options) => {
    const it = chg && chg.items[g + '.' + k];
    return it ? [choiceWords(g, k, options, it.was), choiceWords(g, k, options, S[g][k])] : [null, null];
  };
  // (the lines under a row's control, its unit, its was line and tag each have an id the control points at: what a screen
  // reader says after the control's name, as the page writes it beside it; the creator's rows apart from the page's)
  let idPre = 's-';                       // (the hookup sheet's Test conditions draw the same settings with ids of their own)
  const tie = (what, g, k) => (cr ? 'cr-' : idPre) + what + '-' + g + '-' + k;
  const told = (g, k, unit, U, own) => ` aria-describedby="${[unit ? tie('u', g, k) : '', tie('t', g, k), tie('w', g, k), own ? tie('d', g, k) : ''].concat(U.ids).filter(Boolean).join(' ')}"`;
  // The text under a control, its three kinds apart, each with an id of its own that the control names:
  // - the explanation, fixed, from the list of names alone (QA.termHint), drawn while Show descriptions is on;
  // - the facts, worked out for the present values, the result first: always drawn, whole;
  // - a warning ("⚠") or a refusal ("✗", and its field marked red), with its cause: always drawn, whole, never by colour alone.
  // h: {fact, warn, bad}, each a text or a list of texts. Gives {html, ids, bad}: the lines, their ids, whether it refuses
  const texts = (x) => [].concat(x || []).filter(Boolean);
  const SIGN = { warn: '⚠', bad: '✗' };
  QA.signed = (kind, text) => (SIGN[kind] && String(text).indexOf(SIGN[kind]) !== 0 ? SIGN[kind] + ' ' + text : String(text));
  const partOf = (kind, text, id) => `<div class="hint ${kind}"${id ? ` id="${id}"` : ''}>${QA.keepUnits(esc(QA.signed(kind, QA.fig.signedLevels(text))))}</div>`;
  QA.lineUnder = partOf;
  const under = (g, k, h) => {
    if (idPre === 'hk-') return sheetHint(g, k, h);
    const P = h || {}, ids = [], out = [];
    const put = (kind, what, list) => texts(list).forEach((t, i) => { const id = tie(what + (i || ''), g, k); ids.push(id); out.push(partOf(kind, t, id)); });
    if (QA.showWhy()) put('expl', 'y', QA.termHint(g, k));
    // (plan: a fact taken from the plan of the next run, out of sight while that plan is not yet of the settings as they are: core.js planWaits)
    put('fact', 'h', P.fact); put('fact by-plan', 'p', P.plan); put('warn', 'v', P.warn); put('bad', 'b', P.bad);
    return { html: out.join(''), ids, bad: texts(P.bad).length > 0 };
  };
  // The hookup sheet's Test conditions are a part of the hookup confirmation, which stays word for word as it was: under
  // each box one line of its own, whatever Show descriptions says, the longer ones folded after their first sentence
  const SHEET_EMPHASIS = { 'Not stated': 'Not entered: the results AES17 asks for at each de-emphasis setting are marked as departing from AES17.', 'No emphasis control': 'Recorded with every result.',
    'Off, as the maker recommends': 'The standard’s setting: as the maker recommends.', 'On, as the maker recommends': 'The standard’s setting: as the maker recommends.',
    'Off (supplementary)': 'Not the recommended setting: the results are labelled supplementary.', 'On (supplementary)': 'Not the recommended setting: the results are labelled supplementary.' };
  const sheetTemperature = () => {
    const t = +S.dac.temperatureC, F = QA.tempUnit() === 'F', said = QA.S.ui.tempSaid && !F ? QA.S.ui.tempSaid + '. ' : '';
    const now = F && t > 0 ? ' Saved now: ' + QA.sig(t) + ' °C.' : '';
    if (!(t > 0)) return [said + 'AES17 measures at 23 ± 5 °C' + (F ? ' (64.4 to 82.4 °F)' : '') + ' unless the maker says otherwise.' + (F ? ' Type 32.1 to 140 °F.' : ''), ''];
    return t < 18 || t > 28 ? [said + QA.sig(t) + ' °C is outside AES17’s 23 ± 5 °C: a departure, unless the maker specifies other conditions (say so under DUT filter, mode and firmware).' + now, 'warn']
      : [said + QA.sig(t) + ' °C: within AES17’s 23 ± 5 °C' + (F ? ' (64.4 to 82.4 °F).' : '.') + now, ''];
  };
  const SHEET_HINT = { supply: () => ['What powers the DAC, as typed.', ''], emphasis: () => [SHEET_EMPHASIS[S.dac.emphasis] || '', ''], temperatureC: sheetTemperature,
    warmupMin: () => [(+S.dac.warmupMin > 0 ? QA.sig(+S.dac.warmupMin) + ' min, as entered: the program does not time it. ' : '') + 'AES17 asks for the maker’s warm-up, or 5 minutes when none is given.', ''] };
  function sheetHint(g, k, h) {
    const bad = texts((h || {}).bad)[0], [t, cls] = bad ? [bad, 'bad'] : SHEET_HINT[k](), id = tie('h', g, k), words = QA.fig.signedLevels(t);
    return { html: words ? `<div class="hint ${cls}" id="${id}">${cls ? QA.keepUnits(esc(words)) : QA.oneLine('hint:' + page + ':' + words.slice(0, 32), words, 110)}</div>` : '', ids: [id], bad: !!bad };
  }
  // (`lines`: the choice lines of the list of names that hold on this page, where the setting's own are another page's)
  const linesOf = (h) => (h && h.lines ? ` data-lines="${esc(h.lines)}"` : '');
  // a setting refused as it was changed: the reason beside it in place of its facts; what is warned of stays
  const refused = (h, why) => ({ warn: (h || {}).warn, lines: (h || {}).lines, bad: why });
  // the explanation of a row that is no setting of the app's schema (the list of names' rows), under its id
  const rowWhy = (name, id) => (QA.showWhy() && (QA.terms.rows || {})[name] ? partOf('expl', QA.terms.rows[name], id) : '');
  const cap = (t) => (t ? String(t).charAt(0).toUpperCase() + String(t).slice(1) : '');
  // (A5, 0.39.0) a setting a DAC run does not take, drawn greyed out with why: never live-looking
  const offRow = (h) => h.replace(/<(input|select) data-set=/g, '<$1 disabled aria-disabled="true" data-set=').replace(/<button type="button" data-set=/g, '<button type="button" disabled aria-disabled="true" data-set=');
  // (a DAC run takes no Start and Stop frequency with the ISO choices, a list of your own, or DSD: its plan sets them)
  const isoDac = (g) => !cr && QA.isDigital(S) && (S[g].pts === 'ISO' || S[g].pts === 'ISO3' || S[g].pts === 'Custom' || S.dac.format === 'DSD');
  const notFromDac = (g) => ({ warn: S.dac.format === 'DSD' ? 'Not used by a DAC run playing DSD: its own octave points set the frequencies.' : S[g].pts === 'Custom' ? 'Not used by a DAC run: your list sets the frequencies.' : 'Not used by a DAC run: the points chosen set the frequencies.' });
  const startStop = (g) => (isoDac(g) ? [offRow(R.inp(g, 'start', 'Start frequency', 'Hz', 'fr_range', notFromDac(g))), offRow(R.inp(g, 'stop', 'Stop frequency', 'Hz', 'fr_range', notFromDac(g)))]
    : [R.inp(g, 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp(g, 'stop', 'Stop frequency', 'Hz', 'fr_range')]);
  // A value the step works out when it runs (it follows the recipe's level, or the load, the ceiling, the rated output):
  // shown as it works out now, not typed; Make it a plain value puts a number in its place
  // (Make it a plain value where its figure is not known before the sequence runs: the field open, empty, for the person's own)
  QA.crShown = (x) => +(+x).toPrecision(4);
  const crToken = (g, k, lbl, unit, topic, tk, fmt) => {
    const shown = tk.preview === null || tk.preview === undefined || !isFinite(tk.preview) ? '—' : String(QA.crShown(tk.preview)), fe = tk.typing ? cr.err(g, k) : null;
    const words = cap(tk.words) + '.' + (shown === '—' && tk.why ? ' ' + cap(tk.why) + '.' : shown !== '—' ? ' As the project stands now.' : ''), own = ownOf(g, k), U = under(g, k, { fact: words, bad: fe && fe.text });
    return `<div class="row${own ? ' away' : ''}" data-cr-key="${g}.${k}"${fitAttr(1)}>${crLabel(lbl, topic, g, k)}<div class="field ${tk.typing ? (fe ? 'bad ' : '') : 'tok '}numeric">${tk.typing ? `<input data-set="${g}.${k}" data-unit="${esc(unit || '')}" class="num" value="${esc(fe && fe.typed !== undefined ? fe.typed : '')}" placeholder="Enter a value" aria-label="${esc(lbl)}"${told(g, k, '', U, own)} spellcheck="false"${fe ? ' aria-invalid="true"' : ''}>`
      : `<input class="num" value="${esc(shown)}" readonly aria-readonly="true" aria-label="${esc(lbl)}" tabindex="-1">`}${unit ? `<span>${esc(unit)}</span>` : ''}</div>${ownLine(g, k, lbl, own, fieldWords(g, k, own && own.def, unit, null, fmt))}${U.html}`
      + (tk.typing ? '</div>' : `<div><button type="button" class="linkish" data-act="creator-plain" data-i="${cr.step}" data-g="${g}" data-k="${k}" title="Put a number in its place: the step then plays it whatever level is chosen">Make it a plain value</button></div></div>`);
  };
  // A setting that a step can't set (the project's alone) has no row: it is a line of the block From project (crFacts)
  const crFixed = (g, k, lbl, unit, options) => {
    const o = (options || []).find((x) => String(optV(x)) === String(S[g][k]));
    if (g === page) cr.shown[k] = true;
    cr.facts.push({ key: g + '.' + k, label: lbl, value: factWords(g, k, S[g][k], unit, o) });
    return '';
  };
  const factWords = (g, k, v, unit, o) => { const u = unit || ((((QA.S.schema || {}).groups || {})[g] || {})[k] || {}).unit || '';
    return v === '' || v === null || v === undefined ? 'None' : o !== null && typeof o === 'object' ? o.label : QA.termChoice(g, k, v) + (u ? ' ' + u : ''); };
  // The entry of a pulldown that takes the project's value: "Project · 48 kHz", or "Step 1 · DSD" where an earlier step of the
  // sequence sets it for the steps after it; the bare word where no project is open to have one
  const PROJECT = QA.CR_PROJECT = '*project', OTHER = QA.CR_OTHER = '*other';
  const projectEntry = (pr, words) => ({ v: PROJECT, project: true, on: pr.on !== undefined ? pr.on : !pr.stated, label: pr.by ? 'Step ' + (pr.by.step + 1) + ' · ' + words : pr.none ? 'Project' : 'Project · ' + words });
  const setBefore = (pr, h) => (pr && pr.by && !pr.stated ? Object.assign({}, h, { fact: ['Set by step ' + (pr.by.step + 1) + ', ' + pr.by.name].concat(texts((h || {}).fact)) }) : h);
  // Beside a level in volts, watts or dBV, in a recipe that has levels: make it follow the level instead
  const crFollow = (g, k) => { const u = cr.canFollow(g, k); if (!u) return ''; const sd = cr.sideOf ? cr.sideOf(g, k) : null; return `<div><button type="button" class="linkish" data-act="creator-follow" data-i="${cr.step}" data-g="${g}" data-k="${k}" data-unit="${u}" title="The step then plays at the sequence’s measurement level${cr.levelWords ? ', now ' + esc(cr.levelWords) : ''}, as the device’s ${sd === 'input' ? 'input level (the generator)' : 'output level'} in ${esc(u)}: change the level and the step follows">Use the sequence’s level as the ${sd === 'input' ? 'generator level' : 'output level'}${cr.levelWords ? ': ' + esc(QA.lowerFirst(String(cr.levelWords).replace(/\s*\([^()]*(\([^()]*\)[^()]*)*\)\s*$/, ''))) : ''}</button></div>`; };
  const optV = (o) => (o !== null && typeof o === 'object' ? o.v : o);
  // a choice of a setting as it is shown: its own label where the row gives one, else the list of names' (app/ui/terms.json),
  // else its stored value
  const optLabel = (g, k, o) => (o !== null && typeof o === 'object' ? o.label : QA.termChoice(g, k, o));
  // -- a control for a choice (docs/ui-rules.md, rule 2) -----------------------------------------------------------------------
  // Two to four choices are segmented buttons, five or more a pulldown: told by the number of choices offered, never by the
  // caller. Drawn for a setting (R.pick) and for every other choice in the window's cards (actRow; the sequence editor's own
  // fields, creator.js).
  // C: {attrs: what each button, or the pulldown, carries; value: the choice made; options: [{v, label, tip, off (greyed out,
  // the reason), disabled, patch, attrs, on, group, none (a pulldown's first line while nothing is chosen: not a choice)}];
  // cls, lines, name, said (the aria-describedby attribute), ck (what the choice is of, whatever its form: the keyboard finds it
  // again by that, and what is offered now), refused (its last write was refused: a press of the choice made tries again)}
  // -> {html, fit}
  // (none with `gone`: what is chosen is no longer there; said as chosen, not to be pressed, in either form)
  QA.PULLDOWN_FROM = 5;
  // (and one that starts with the project's value, whatever their number: rule 7)
  QA.isPulldown = (options) => options.filter((o) => !(o && o.none)).length >= QA.PULLDOWN_FROM || options.some((o) => o && o.project);
  QA.choice = (C) => {
    const said = C.said || '', ck = C.ck ? ` data-ck="${esc(C.ck)}"` : '', val = String(C.value), isOn = (o) => (o.on !== undefined ? o.on : String(o.v) === val);
    if (QA.isPulldown(C.options)) {
      // an option with a group goes under that heading (the recipes: built in, yours)
      let opts = '', grp = null;
      C.options.forEach((o) => {
        const og = o.group || null;
        if (og !== grp) { opts += (grp ? '</optgroup>' : '') + (og ? `<optgroup label="${esc(og)}">` : ''); grp = og; }
        opts += `<option value="${esc(String(o.v))}"${isOn(o) ? ' selected' : ''}${o.disabled || o.off ? ' disabled' : ''}>${esc(o.label)}</option>`;
      });
      if (grp) opts += '</optgroup>';
      return { html: `<select ${C.attrs}${ck} class="${C.cls || ''}"${C.lines || ''} aria-label="${esc(C.name)}"${said}>${opts}</select>`, fit: QA.fitOf(Math.max.apply(null, C.options.map((o) => QA.textPx(o.fit || o.label, 13))) + 42) };
    }
    const list = C.options.filter((o) => !o.none || (o.gone && isOn(o)));
    const btns = list.map((o) => {
      const on = isOn(o), dsc = said || o.tip ? ` aria-describedby="${[o.tip ? QA.tipId(o.tip) : ''].concat(said.replace(/^ aria-describedby="|"$/g, '').split(' ')).filter(Boolean).join(' ')}"` : '';
      if (o.gone) return `<button type="button" class="off gone" disabled aria-disabled="true" role="radio" aria-checked="true">${esc(o.label)}</button>`;
      if (o.off || o.disabled) return `<button type="button" class="off" disabled aria-disabled="true" role="radio" aria-checked="${on}" data-off="${esc(String(o.v))}" title="${esc(o.off || o.label)}">${esc(o.label)}</button>`;
      return `<button type="button" ${o.attrs || C.attrs} data-v="${esc(String(o.v))}"${o.patch ? ` data-patch="${esc(JSON.stringify(o.patch))}"` : ''} class="${on ? 'on' : ''}" role="radio" aria-checked="${on}"${dsc} ${o.tip ? `data-tip="${esc(o.tip)}"` : `title="${esc(o.label)}"`}>${esc(o.label)}</button>`;
    }).join('');
    const L = segsLook(list.map((o) => o.label));
    return { html: `<div class="segs ${C.cls || ''}" data-form="${L.form}"${ck}${C.refused ? ' data-refused="1"' : ''}${C.lines || ''} role="radiogroup" aria-label="${esc(C.name)}">${btns}</div>`, fit: L.fit };
  };
  // The width of words on one line, in px, from the window's own font (each character's at 12 px, in tenths): a row knows how
  // much room its control needs before it is drawn
  const CW = '33 39 61 77 77 115 87 38 48 48 57 77 38 57 38 38 78 58 74 77 79 76 78 70 79 78 38 38 77 77 77 63 111 83 80 87 88 73 70 90 91 34 67 81 69 106 90 93 78 93 80 78 77 89 83 118 83 81 80 48 38 48 77 72 60 68 75 68 75 70 45 75 72 31 31 68 32 107 72 72 75 75 48 65 46 72 67 96 65 67 66 48 33 48 77'.split(' ').map(Number);
  QA.textPx = (t, px) => Array.from(String(t)).reduce((n, c) => n + (CW[c.charCodeAt(0) - 32] || 85), 0) / 120 * (px || 12);
  // The rooms a control may need, in px: each has its rule in app.css (a row whose control needs FITS[i] carries
  // data-fit="i + 1"). One that needs more than the last always takes the card's width
  const FITS = [185, 210, 240, 280, 330, 400, 480, 560, 640];
  QA.FITS = FITS;
  QA.fitOf = (px) => { const i = FITS.findIndex((f) => px <= f); return i < 0 ? 'wide' : i + 1; };
  // Segmented buttons: the room that keeps every choice on one line at equal widths, and their form where the card is
  // narrower than that: side by side, each as wide as its words ask, which take two lines only where all of them have no room on one
  // ("line"), two by two ("two"), or one under the other
  // ("one"; "stack" where a card of 350 px takes them side by side), whichever comes first to keep each choice to two lines in
  // the narrowest card (258 px, 228 inside)
  const segsLook = (labels) => {
    const n = labels.length, w = labels.map((l) => QA.textPx(l)), narrow = 228 - 6;
    const words = labels.map((l) => String(l).replace(/-/g, '- ').split(' ').map((x) => QA.textPx(x)));
    // (the least width at which a label takes two lines: the better of its breaks)
    const two = w.map((x, i) => { let best = x, a = 0; words[i].forEach((q, j) => { a += q + (j ? 3.3 : 0); best = Math.min(best, Math.max(a, x - a)); }); return Math.max(best, ...words[i]); });
    const sum = two.reduce((s, x) => s + x + 7, 2 * (n - 1));
    // (choices that stand one under the other in the narrowest card stand side by side in one of 350 px where their words then take
    // two lines)
    const form = sum <= narrow ? 'line' : n === 4 && Math.max(...two) + 7 <= (narrow - 2) / 2 ? 'two' : sum <= 314 ? 'stack' : 'one';
    return { fit: QA.fitOf(n * (Math.max(...w) * 1.03 + 7) + 2 * (n - 1) + 6), form };
  };
  // A row whose choice is the window's own, not a setting of the project's (Appearance, Date format, On startup, Script and
  // sequence runs): act, the action its buttons call; why, its row in the list of names; id, the lines' ids
  const actRow = (lbl, topic, act, value, options, why, id, fact) => {
    const w = rowWhy(why, id + '-w'), f = fact ? partOf('fact', fact, id) : '', said = [w ? id + '-w' : '', f ? id : ''].filter(Boolean).join(' ');
    const C = QA.choice({ attrs: `data-act="${act}"`, value, options, name: lbl, ck: act, said: said ? ` aria-describedby="${said}"` : '' });
    return `<div class="row"${fitAttr(C.fit)}>${label(lbl, topic, null)}${C.html}${w}${f}</div>`;
  };
  // The settings that are generator levels at the device (shown in dBrG when the Signal path page says so)
  const GEN_LEVELS = ['thd.level', 'fr.level', 'tvf.level', 'tvl.from', 'tvl.to', 'xtalk.level', 'zout.level', 'imd.level', 'imd.from', 'imd.to', 'cmrr.level',
    'trend.level', 'gen.level', 'maxout.startLevel', 'maxout.top', 'imp.level'];
  // A field that belongs to the row above it (the number of Sweep points, a list of Levels): drawn by R.inp with no label
  // of its own and put inside that row, named for a screen reader by the row's label; its change, was line and hint
  // its own
  const nest = (html, lbl) => html.replace(/^<div class="row((?: [a-z]+)*)"/, (a, c) => '<div class="row-in' + c + '"')
    .replace('<div class="row-label"><span></span></div>', '').replace(/aria-label=""/g, () => 'aria-label="' + esc(lbl) + '"');
  // 384 kHz capture, as the app says it stands for the analyzer connected (GET /state's capture384): offered once the
  // analyzer's own 384 kHz check has passed in both parts with the firmware it runs (the owner, 15 December 2026)
  QA.c384State = () => (QA.S.server && QA.S.server.capture384) || { available: !!(QA.S.server && QA.S.server.capture384Available), case: 'notChecked', words: 'Not checked on this analyzer', why: '' };
  // the check's rows on the Analyzer page: each part, how it stands, its button; the figures folded until asked for,
  // a table per figure with its limit, the failed rows first; what the check does not measure, at the end
  // the rate bar's fourth choice, and when it can be chosen (the same condition as the switch it replaced)
  // The wait after a change of sample rate in force, and where it comes from, in one wording wherever it is shown
  // (since 0.53.0): rw is GET /state's analyzer.rateWait (connected), A the Analyzer page's settings
  // (a clock not timed, or that would not settle: Measured waits its least; a wait of the person's own too short for the clock
  // is warned of. How the clock is timed is the topic's)
  QA.rateWait = (rw, A) => {
    A = A || {};
    const khz = (r) => (r / 1000) + ' kHz', secs = (x) => Math.round(+x) + ' s';
    if (A.demo || (rw && rw.source === 'demo')) return { fact: 'Not used in demo mode' };
    if (A.relock !== 'Measured') {
      const s = +A.relock;
      return !(s > 0) ? { warn: 'No wait: measurements start at once. THD+N can be up to 15 dB high for the first 40 s or so.' }
        : { warn: secs(s) + ': the time you chose. ' + (s >= 45 ? 'If this analyzer’s clock needs longer, THD+N can be up to 15 dB high.' : 'One QA403 needed 36 s, so THD+N may still be high when a measurement starts.') };
    }
    if (!rw) return { fact: '1.5 × the time that the clock took to settle, at least 45 s' };
    const least = secs(rw.seconds) + ', the minimum';
    if (rw.source === 'timed') {
      const rs = +rw.relockS, over = Math.round(+rw.seconds) > 45;
      // (the clock's time as the wait was worked out from it: whole seconds unless 1.5 times them would not be the wait)
      const ck = Math.round(1.5 * Math.round(rs)) === Math.round(+rw.seconds) || !over ? Math.round(rs) + ' s' : rs.toFixed(1) + ' s';
      // (a later timing that was not used: said beside the figure that stands)
      const later = rw.gaveUpAt ? 'A timing on ' + QA.fmtDay(rw.gaveUpAt) + ' did not hold steady and was not used.'
        : rw.notUsedAt ? 'A timing on ' + QA.fmtDay(rw.notUsedAt) + ' found ' + secs(rw.notUsedS) + ' and was not used: the longest figure stands.' : '';
      return { fact: [(over ? secs(rw.seconds) : least) + ' · the clock settled in ' + ck + ' at ' + khz(rw.rate) + (rw.relockAt ? ', timed on ' + QA.fmtDay(rw.relockAt) : ''), later] };
    }
    if (rw.source === 'gaveUp') return { warn: secs(rw.seconds) + ', the minimum: on ' + QA.fmtDay(rw.gaveUpAt) + ' THD+N did not hold steady within 120 s at ' + khz(rw.rate) + ', so the clock was not timed. Check the loopback, then run Characterise with Sample-rate settling time ticked again.' };
    if (rw.source === 'capture') return { fact: least + ' · no tone can time the clock at ' + khz(rw.rate) };
    return { fact: least + ' · the clock has not been timed at ' + khz(rw.rate) };
  };
  // the Analyzer page's settings that a project saves, as the page with no project open names them
  const NEEDS_PROJECT = 'The sample rate, the settling times, the generator’s safety settings, automatic reconnection and the demo device are saved in each project. Open a project to change them.';
  const C384_CHOICE = '384 kHz · capture only';
  const C384_WHEN = 'It becomes selectable once both parts of this analyzer’s 384 kHz check have passed.';
  const C384_STATE = { passed: 'Passed', failed: 'Failed', notJudged: 'Not judged: part of a recording may be missing', otherFirmware: 'Made with other firmware: not counted', none: 'Not run' };
  const c384Unit = (u) => (u === 'ppm' ? 0 : u === 'Hz' ? 3 : u ? 2 : 0);
  const c384Num = (v, u, signed) => (v === null || v === undefined || !isFinite(+v) ? '—' : (signed && Math.round(+v * Math.pow(10, c384Unit(u))) > 0 ? '+' : '') + m(Math.round(+v * Math.pow(10, c384Unit(u))) === 0 ? 0 : +v, c384Unit(u)) + (u ? ' ' + u : ''));
  // (0.54.0) with no project open the part with a DAC cannot run: said in place of its button, wherever that stands
  QA.C384_NEEDS_PROJECT = 'Part 2 plays through a DAC. To run it, open a project, confirm the DAC’s hookup and run a DAC check.';
  // the check's one line of what stands: the sample-rate bar it speaks of is a project's, so not named with none open
  const c384Head = (V) => C384_CHOICE + (QA.place() ? (V.available ? ' can be chosen as a project’s sample rate' : ' cannot be chosen as a project’s sample rate yet')
    : V.available ? ' can be chosen in the sample-rate bar' : ' is greyed out in the sample-rate bar');
  // (a part's button names the part it runs: "Run part 1", "Run part 2 again")
  const c384RunWords = (p) => 'Run part ' + (p.key === 'dac' ? '2' : '1') + (p.state === 'none' ? '' : ' again');
  function c384Rows() {
    const V = QA.S.c384, busy = QA.jobActive(QA.S.server.job) ? ' disabled title="Wait for the job running now"' : '';
    if (!V) return ['<div class="row"><span class="muted">Loading the saved results.</span></div>'];
    if (!V.connected) return [`<div class="row"><span class="muted">${esc(V.words)}</span></div>`];
    const rows = [`<div class="row c384-head"><div class="text"><b>${esc(c384Head(V))}</b> <span class="muted">· ${esc(QA.reDay(V.words))}</span></div></div>`];
    (V.parts || []).forEach((p) => {
      const col = p.state === 'passed' ? 'var(--ok)' : p.state === 'failed' ? 'var(--danger)' : 'var(--text-2)';
      rows.push(`<div class="row c384-part c384-${esc(p.state)}"${fitAttr(1)}>${label(p.name, 'check384_' + p.key, null)}<div class="text" style="color: ${col}">${esc((C384_STATE[p.state] || p.state) + (p.state === 'passed' || p.state === 'failed' ? (p.made ? ', ' + QA.fmtDay(p.made, true) : p.madeWords ? ', ' + QA.reDay(p.madeWords) : '') : ''))}</div>${p.key === 'dac' && QA.place() ? partOf('warn', QA.C384_NEEDS_PROJECT) : R.button(c384RunWords(p), 'c384-run', 'data-part="' + esc(p.key) + '" aria-label="' + esc(c384RunWords(p) + ' of the 384 kHz check, ' + (p.key === 'dac' ? 'with a DAC' : 'nothing playing')) + '"' + busy)}${rowWhy('check384_' + p.key)}</div>`);
    });
    const open = !!QA.S.ui.c384Open, any = (V.parts || []).some((p) => (p.rows || []).length);
    if (any) rows.push(`<div class="row">${R.button('View 384 kHz check results', 'c384-view', 'aria-haspopup="dialog" aria-expanded="' + open + '" title="The capture check’s figures, each with its limit and verdict"')}</div>`);
    return rows;
  }
  // the figures in a sheet of their own, wide enough for a table per figure (as the characterisation's readout)
  QA.c384Sheet = () => {
    const V = QA.S.c384 || {}, parts = (V.parts || []).filter((p) => (p.rows || []).length);
    return `<div class="dialog char-dialog c384-dialog" role="dialog" aria-modal="true" aria-label="384 kHz check results"><h2>384 kHz check results${QA.infoBtn('check384', 'About the 384 kHz check')}</h2><p><b>${esc(c384Head(V))}</b> <span class="muted">· ${esc(QA.reDay(V.words || ''))}</span></p>`
      + `<div class="c384-figs">${parts.length ? parts.map(c384Part).join('') : '<p class="muted">No part has been run on this analyzer.</p>'}<div class="c384-not"><b>Not measured</b><ul>${(V.notMeasured || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div></div>`
      + `<div class="dialog-buttons"><button type="button" class="plain" data-act="c384-csv" title="The figures as a CSV file, with what was not measured">Export CSV</button><button type="button" class="primary" data-act="c384-view">Close</button></div></div>`;
  };
  function c384Part(p) {
    const groups = [];
    p.rows.forEach((r) => { let g = groups.find((x) => x.figure === r.figure && x.unit === r.unit); if (!g) groups.push(g = { figure: r.figure, unit: r.unit, limit: r.limit, rows: [] }); g.rows.push(r); });
    const bad = (r) => (r.verdict === 'pass' ? 1 : 0);
    groups.sort((a, b) => Math.min(...a.rows.map(bad)) - Math.min(...b.rows.map(bad)));
    const gc = 'grid-template-columns: minmax(96px, 1.3fr) minmax(44px, 0.5fr) minmax(84px, 1fr) minmax(84px, 1fr) minmax(84px, 1fr) minmax(64px, 0.7fr)';
    const tables = groups.map((g) => {
      const two = g.rows.some((r) => r.at192 !== null && r.at192 !== undefined);
      const ru = (g.rows[0] || {}).readUnit, vis = (g.rows[0] || {}).valueIs || (two ? 'difference' : 'reading');
      // the figure judged under a head that says what it is: the difference, the line's level re full scale, or the
      // reading at 384 kHz itself (the left channel alone); none where it is the reading already shown
      const judgedHead = { difference: 'Difference', reFullScale: 'Re full scale', at384: 'Judged' }[vis] || '';
      const where = g.rows.every((r) => /Hz on the .* range$/.test(r.where || '')) ? 'Frequency and range' : g.rows.every((r) => /range$/.test(r.where || '')) ? 'Range' : g.rows.every((r) => /Hz$/.test(r.where || '')) ? 'Tone'
        : g.rows.every((r) => /^to within /.test(r.where || '')) ? 'Uncertainty' : g.rows.every((r) => /captured/.test(r.where || '')) ? 'Counted' : 'Where';
      const head = `<div class="table-head num" style="${gc}"><span>${where}</span><span>Input</span><span>${two ? 'At 384 kHz' : 'Read'}</span><span>${two ? 'At 192 kHz' : ''}</span><span>${esc(judgedHead)}</span><span>Verdict</span></div>`;
      const body = g.rows.slice().sort((a, b) => bad(a) - bad(b)).map((r) => `<div class="table-row num c384-${esc(String(r.verdict).replace(' ', '-'))}" style="${gc}"><span>${esc(r.where || '—')}</span><span>${esc(r.input)}</span><span>${esc(c384Num(r.at384, r.readUnit || ru, r.readUnit === 'dB' || r.readUnit === 'ppm'))}</span><span>${two ? esc(c384Num(r.at192, r.readUnit || ru, false)) : ''}</span><span>${judgedHead ? esc(c384Num(r.value, r.unit, true)) : ''}</span><span class="${r.verdict === 'pass' ? 'ok' : r.verdict === 'not judged' ? '' : 'bad'}">${esc(r.verdict === 'pass' ? '✓ Pass' : r.verdict === 'fail' ? '✗ Fail' : r.verdict === 'not judged' ? '— Not judged' : '— Not read')}</span></div>`).join('');
      const gh = ((QA.S.c384 || {}).figureHints || {})[g.figure];
      return `<div class="c384-fig"><div class="c384-fig-head"><b>${esc(g.figure)}</b> <span class="muted">· limit ${esc(g.limit)}</span>${QA.infoBtn('c384_' + c384Topic(g.figure), QA.about(g.figure), { name: g.figure })}</div>${gh ? `<div class="hint">${esc(gh)}</div>` : ''}<div class="table-scroll" data-name="${esc(p.name + ': ' + g.figure)}">${head}${body}</div></div>`;
    }).join('');
    const notes = (p.notes || []).length ? `<ul class="c384-notes">${p.notes.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '';
    return `<div class="c384-partfigs"><div class="c384-part-name"><b>${esc(p.name)}</b> <span class="muted">· ${esc(C384_STATE[p.state] || p.state)}${p.made ? ', ' + esc(QA.fmtDay(p.made, true)) : p.madeWords ? ', ' + esc(QA.reDay(p.madeWords)) : ''}${p.firmware !== null && p.firmware !== undefined ? ', firmware ' + esc(String(p.firmware)) : ''}</span></div>${tables}${notes}</div>`;
  }
  const c384Topic = (f) => (/^Noise/.test(f) ? 'noise' : /^Largest line/.test(f) ? 'line' : /^Blocks/.test(f) ? 'blocks' : /^True rate/.test(f) ? 'rate' : /^Tone level/.test(f) ? 'level' : /^Tone frequency/.test(f) ? 'hz' : /^Left channel/.test(f) ? 'apart' : 'thdn');
  // A multitone's tones as app/imd.py periodic_plan places them: [the last tone's bin, whether the coarse bins pushed
  // any off its target] for nT tones from 20 Hz over `span` (the band's top over 20 Hz); and the most a typed number may be
  // (app/imd.py mt_most): one in ten of the bins a tone may take in the band, and none pushed past the band's top. Every
  // such bin taken, the odd-order products land on tones and read tens of dB low.
  QA.mtPlace = (rate, fft, nT, span) => { const hz = rate / fft; let last = 0, co = false; for (let i = 0; i < nT; i++) { const f = 20 * Math.pow(span, i / (nT - 1)); const k = Math.max(6, 4 * Math.round((f / hz - 2) / 4) + 2); if (last && k <= last) { co = true; last += 4; } else last = k; } return [last, co]; };
  QA.mtMost = (rate, fft) => {
    const top = Math.min(20000, 0.45 * rate), hz = rate / fft, topK = Math.max(6, 4 * Math.round((top / hz - 2) / 4) + 2), at = (n) => QA.mtPlace(rate, fft, n, top / 20)[0];
    let lo = 2, hi = Math.max(2, Math.floor((Math.floor((topK - 6) / 4) + 1) / 10));
    if (at(2) > topK) return 0;
    while (lo < hi) { const mid = Math.floor((lo + hi + 1) / 2); if (at(mid) <= topK) lo = mid; else hi = mid - 1; }
    return lo;
  };
  // Why a choice is greyed out: under the control, as a warning, a line for each cause (`off`), in both forms: a pulldown's
  // entry can show none, and a button's own hover line needs a pointer
  const offSaid = (opts) => {
    const by = [];
    opts.filter((o) => o.off && !o.offSaid).forEach((o) => { const n = o.label.split(' · ')[0].replace(/ \([^()]*\)$/, ''), x = by.find((y) => y.off === o.off); if (x) x.names.push(n); else by.push({ off: o.off, names: [n] }); });
    return by.map((x) => x.names.slice(0, -1).join(', ') + (x.names.length > 1 ? ' and ' : '') + x.names[x.names.length - 1] + (x.names.length > 1 ? ' are' : ' is') + ' not available. ' + x.off).concat(opts.filter((o) => o.off && o.offSaid).map((o) => o.offSaid));
  };
  // a typed value of the project's in an entry's words: its unit after it, a file by its name alone
  const typedWords = (g, k, v, unit) => (v === '' || v === null || v === undefined || (QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 && !(+v)) ? 'not entered' : typeof v === 'number' ? String(v).replace(/^-/, '−') + (unit ? ' ' + unit : '') : String(v).split('/').pop());
  // Whether a field's name already says the unit ("Generator level (Vpp)"): a screen reader then hears it once, with the name
  const unitIn = (name, unit) => !!unit && (' ' + name + ' ').replace(/[(),]/g, ' ').indexOf(' ' + unit + ' ') >= 0;
  const R = {
    // a setting with choices: segmented buttons or a pulldown, by their number alone (QA.choice)
    // (an option with `off`, the reason, is greyed out: there, but not to be had; one with `patch` writes more than its own
    // setting, all at once: the 384 kHz choice, the rate and the 384 kHz capture with it)
    pick(g, k, lbl, options, topic, h, extra) {
      if (cr) { const fx = cr.fixed(g, k); if (fx) return crFixed(g, k, lbl, '', options); const tk = cr.token(g, k); if (tk) return crToken(g, k, lbl, '', topic, tk); const fe = cr.err(g, k); if (fe) h = refused(h, fe.text); }
      else if ((QA.S.ui.fieldErr || {})[g + '.' + k]) h = refused(h, QA.S.ui.fieldErr[g + '.' + k].text);    // (a refused choice: its reason beside it, fix 2 item 3)
      const st = markFor(g, k), opts = options.map((o) => Object.assign({}, o !== null && typeof o === 'object' ? o : {}, { v: optV(o), label: optLabel(g, k, o) }));
      // (a pulldown drawn again while a choice of it is on its way shows that choice, as it did: choosing the one before it is
      // then a change; the page's own settings alone, never those of a step or of another page read for their words)
      let v = S[g][k];
      const pr = cr && cr.project ? cr.project(g, k) : null;
      if (pr || QA.isPulldown(opts)) {
        if (!cr && idPre !== 'hk-' && S === (QA.S.server || {}).settings) v = QA.valueNow(g, k);
        // (a stored value that is not among the choices, as another setting has changed: said as chosen, by its own name, and not
        // to be chosen, so that each entry offered is a change; one that is the project's, not the step's, its own entry says)
        if (!(pr && !pr.stated) && !opts.some((o) => String(o.v) === String(v))) opts.unshift({ v, label: QA.choiceAsWritten(g, k, QA.termChoice(g, k, v)), none: true, disabled: true });
      }
      // (why a choice is greyed out: a fact while it is only not to be had, a warning once it is the one that is stored)
      const why = offSaid(opts), as = opts.some((o) => o.off && String(o.v) === String(S[g][k])) ? 'warn' : 'fact';
      const own = ownOf(g, k);
      if (pr) { opts.unshift(projectEntry(pr, choiceWords(g, k, options, pr.v))); if (!pr.stated) v = PROJECT; h = setBefore(pr, h); }
      const U = under(g, k, why.length ? Object.assign({}, h, { [as]: texts((h || {})[as]).concat(why) }) : h);
      const C = QA.choice({ attrs: `data-set="${g}.${k}"`, value: v, options: opts, cls: st || (own ? 'away' : ''), lines: linesOf(h), name: lbl, said: told(g, k, '', U, own), ck: idPre === 'hk-' ? '' : g + '.' + k, refused: !!(cr ? cr.err(g, k) : (QA.S.ui.fieldErr || {})[g + '.' + k]) });
      return `${rowOpen(g, k, st, C.fit, own)}${label(lbl, topic, st, g, k)}${C.html}${wasLine(g, k, ...wasChoice(g, k, options))}${ownLine(g, k, lbl, own, own && own.kind !== 'project' ? choiceWords(g, k, options, own.def) : '')}${U.html}${extra || ''}</div>`;
    },
    // (said: the field's name for a screen reader, where the label alone does not tell it from another)
    inp(g, k, lbl, unit, topic, h, fmt, said) {
      if (cr) { const fx = cr.fixed(g, k); if (fx) return crFixed(g, k, lbl, unit, null); const tk = cr.token(g, k); if (tk) return crToken(g, k, lbl, unit, topic, tk, fmt); if (cr.unused && cr.unused(g, k)) { cr.shown[k] = true; return ''; } }
      const v = S[g][k], st = markFor(g, k);
      // a generator level, with levels in dBrG: shown and typed against the reference, kept in dBV
      const rel = unit === 'dBV' && S.path.genUnit === 'dBrG' && GEN_LEVELS.indexOf(g + '.' + k) >= 0 ? +S.path.genRef : null;
      const fe = cr ? cr.err(g, k) : QA.S.ui.fieldErr[g + '.' + k];                 // refused: what was typed stays, marked, with the reason
      if (fe) h = refused(h, fe.text);
      // (against the reference: the level itself first, in dBV)
      else if (rel !== null) h = Object.assign({}, h, { fact: m(v, 1) + ' dBV' + (h && h.fact ? ' · ' + h.fact : '') });
      // a typed setting of the project's that the step may state (DUT input word length, the generator's file): the pulldown
      // Project · its value, or Other value with the field under it
      const own = ownOf(g, k), pr = cr && cr.project ? cr.project(g, k) : null;
      if (pr) h = setBefore(pr, h);
      const U = under(g, k, h);
      // (a field of the person's that 0 stands empty for: an empty box with "not entered" in it, never a "0")
      const zero = !fe && QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 && !(+v);
      // (a figure rounded to the words of the default beside it, −0.04 dBV to "0.0": with every digit it has; and the default itself
      // wherever the field's usual digits would name another one, 10.04 dBrG as "10.0"). Never in the °F box, which is for typing one entry
      // and does not hold the stored value, in °C
      const written = (x) => (rel !== null ? m(x - rel, 1) : fmt ? fmt(x) : x === null || x === undefined ? '' : String(x));
      const alike = !!own && own.kind === 'default' && unit !== '°F' && typeof v === 'number' && typeof own.def === 'number' && v !== own.def && written(v) === written(own.def);
      const every = (x) => String(+(+x - (rel || 0)).toPrecision(12)).replace(/^-/, '−');
      const shown = fe && fe.typed !== undefined ? fe.typed : zero ? '' : alike ? every(v) : written(v);
      const it = chg && st && chg.items[g + '.' + k];
      // (a field's value as the field shows it, with its unit; the value kept, not one being typed or refused)
      const fw = (x, u) => fieldWords(g, k, x, u, rel, fmt);
      const was = it ? fw(it.was, QA.unitOf(g, k, runState()) || unit) : null, now = it ? fw(v, unit) : null;
      const said_ = told(g, k, idPre !== 'hk-' && unitIn(said || lbl, rel !== null ? 'dBrG' : unit) ? '' : unit, U, own);
      const C = pr ? QA.choice({ attrs: `data-set="${g}.${k}"`, ck: g + '.' + k, value: pr.stated || pr.typing || fe ? OTHER : PROJECT, name: lbl, cls: own ? 'away' : '', said: said_,
        options: [projectEntry(Object.assign({}, pr, { on: !(pr.stated || pr.typing || fe) }), typedWords(g, k, pr.v, unit)), { v: OTHER, label: 'Other value' }] }) : null;
      // (what the person enters of the device: its default is no entry, whether 0 or an empty text stands for it; an empty list of formats is a choice)
      const none = own && own.kind !== 'project' && (own.def === 0 ? QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 : own.def === '' && g === 'dac' && k !== 'formats');
      const mine = ownLine(g, k, lbl, own, !own || own.kind === 'project' ? '' : none ? 'empty' : typeof own.def === 'number' && QA.num(written(own.def)) !== QA.num(every(own.def)) ? every(own.def) + (unit ? ' ' + (rel !== null ? 'dBrG' : unit) : '') : fieldWords(g, k, own.def, unit, rel, fmt));
      if (C && !(pr.stated || pr.typing || fe)) return `${rowOpen(g, k, st, C.fit, own)}${label(lbl, topic, st, g, k)}${C.html}${mine}${U.html}</div>`;
      return `${rowOpen(g, k, st, C ? C.fit : 1, own)}${label(lbl, topic, st, g, k)}${C ? C.html : ''}<div class="field ${U.bad ? 'bad' : st || (own ? 'away' : '')}${numeric(g, k)}"><input data-set="${g}.${k}"${rel !== null ? ` data-add="${rel}"` : ''}${unit ? ` data-unit="${esc(unit)}"` : ''} class="num" value="${esc(pr && !pr.stated && !fe ? '' : shown)}"${zero || (pr && !pr.stated) ? ' placeholder="not entered"' : ''} aria-label="${esc((said || lbl) + (C ? ', other value' : ''))}"${said_} spellcheck="false"${fe ? ' aria-invalid="true"' : ''}>${unit ? `<span id="${tie('u', g, k)}">${esc(rel !== null ? 'dBrG' : unit)}</span>` : ''}</div>${wasLine(g, k, was, now)}${mine}${U.html}${cr ? crFollow(g, k) : ''}</div>`;
    },
    txt(lbl, text, color, topic, h, extra) {
      const P = h || {}, more = ['fact', 'warn', 'bad'].map((kd) => texts(P[kd]).map((t) => partOf(kd, t)).join('')).join('');
      return `<div class="row"${fitAttr(1)}>${label(lbl, topic, null)}<div class="text" style="color: ${color || 'var(--text)'}">${QA.keepUnits(esc(text))}</div>${more}${extra || ''}</div>`;
    },
    area(g, k, lbl, topic) {
      const st = markFor(g, k);
      const U = under(g, k);
      return `${rowOpen(g, k, st, 'wide')}${label(lbl, topic, cr ? null : st, g, k)}<textarea data-set="${g}.${k}" aria-label="${esc(lbl)}"${told(g, k, '', U)}>\n${esc(S[g][k] || '')}</textarea>${wasLine(g, k)}${U.html}</div>`;
    },
    button(lbl, act, extra, cls) {
      return `<button type="button" class="small-btn ${cls || ''}" data-act="${act}" ${extra || ''}>${esc(lbl)}</button>`;
    },
  };
  // A panel; its title folds it away (the window remembers, page by page).
  // a DAC run's rows of a panel it uses in part: only those it reads (or its display does), the rest left out
  const digKeep = (meas, keys, rows) => (QA.isDigital(S) ? rows.filter((h) => keys.some((k) => String(h).indexOf('data-set="' + meas + '.' + k + '"') >= 0)) : rows);
  // (the same on a page only: the creator offers a recipe step's own settings whatever its source)
  const digShown = (meas, keys, rows) => (cr ? rows : digKeep(meas, keys, rows));
  // (stays: what a folded card shows all the same, a warning that must not be out of sight and the way out of it)
  const panel = (title, topic, rows, chip, stays) => {
    if (cr) {
      const keep = rows.filter(crOwn);
      if (!keep.length) return '';
      if (cr.either) keep.unshift(partOf('fact', routeOf(keep), '').replace('class="hint fact"', 'class="hint fact cr-route"'));
      const ck = 'creator:' + page + ':' + title + (cr.rest ? ':dac' : ''), cshut = !!QA.S.ui.folded[ck];
      return panelHtml(title, topic, cshut ? [] : keep, chip, ck, cshut);
    }
    const key = page + ':' + title, shut = !!QA.S.ui.folded[key];
    // its changed rows (a folded panel keeps their ids, for the column's count, as it draws no rows)
    const mine = [];
    if (chg) rows.join('').replace(/data-chg="([^"]+)"/g, (all, id) => { if (mine.indexOf(id) < 0) mine.push(id); return all; });
    return panelHtml(title, topic, shut ? stays || [] : rows, chip, key, shut, mine);
  };
  // A step that may play the analyzer's outputs or through a DAC, by which other steps run (creator.js, C.mayPlay): which of the two
  // reads a card, and what of the measurement's own card a DAC run takes as well (dacTakes)
  const routeOf = (rows) => {
    const names = [];
    if (cr.dacRows || cr.rest) return 'Used when this step runs through the DAC.';
    rows.join('').replace(/data-(?:set|cr-key)="([a-z]+)\.([A-Za-z0-9]+)"/g, (all, g, k) => { const n = (((QA.S.schema || {}).groups || {})[g] || {})[k]; if (n && dacTakes(k) && names.indexOf(n.label) < 0) names.push(n.label); return all; });
    return 'Used when this step runs through the analyzer’s outputs.' + (names.length ? ' ' + names.slice(0, -1).join(', ') + (names.length > 1 ? ' and ' : '') + names[names.length - 1] + (names.length > 1 ? ' also apply' : ' also applies') + ' when it runs through the DAC.' : '');
  };
  // In the creator a panel keeps a row only if it sets one of the measurement's own run or analysis settings, or, on a step
  // that runs with a DAC, one of the DAC page's (wiring, buttons, curves and readings are the page's, not a recipe's); the
  // settings shown are noted for Other settings.
  const crOwn = (row) => {
    let own = false;
    String(row).replace(/data-(?:set|cr-key)="([a-z]+)\.([A-Za-z0-9]+)"/g, (all, g, k) => {
      if (cr.rest && cr.rest[g + '.' + k]) return all;       // (drawn for the analyzer's outputs already)
      const f = ((QA.S.schema && QA.S.schema.groups[g]) || {})[k];
      if ((g === page || (g === 'dac' && cr.dac && cr.dacRows)) && f && (f.kind === 'run' || f.kind === 'analysis')) { own = true; cr.drawn[g + '.' + k] = true; if (g === page) cr.shown[k] = true; }
      return all;
    });
    return own;
  };
  // The settings a panel shows that are its page's own, and whether any is away from its default: for its Defaults button
  const panelKeys = (rows) => {
    const page = QA.page(), sch = (QA.S.schema && QA.S.schema.groups[page]) || {}, all = QA.settings() || {}, cur = all[page] || {};
    if (!QA.isMeas(page)) return null;
    const keys = [], away = (k) => !isAt(page, k, cur[k], QA.defaultIn(page, k, cur));
    // (the Stepped frequency sweep's Signal source row is two settings' one choice: its Undo and Undo all put it back,
    // never a panel's Defaults)
    rows.join('').replace(/<!--source-row-->[\s\S]*?<!--\/source-row-->/g, '').replace(/data-set="([a-z]+)\.([A-Za-z0-9]+)"/g, (all, g, k) => { if (g === page && sch[k] && sch[k].kind !== 'view' && keys.indexOf(k) < 0) keys.push(k); return all; });
    if (!keys.length) return null;
    // (one whose default the app would refuse, or no run could use, is left as it is, and the button says so)
    const r = QA.cardResets(page, keys, cur, +all.analyzer.rate, all);
    return { keys: r.keys.map((k) => page + '.' + k), away: r.keys.filter(away).length, left: r.left.filter((x) => away(x.k)).map((x) => [sch[x.k].label, x.why, x.how]) };
  };
  // "2 changed" on a folded panel's head: how many settings in it changed since the run on show, so a change is never
  // out of sight
  const foldWords = (ids) => {
    const its = ids.map((id) => (chg && chg.items[id]) || {}), n = ids.length;
    const kinds = its.map((it) => (it.kind === 'run' ? 'for next run' : it.inReadings === false ? 'not applied' : 'applied'));
    return n + ' ' + (kinds.every((x) => x === kinds[0]) ? kinds[0] : 'changed');
  };
  const foldCount = (ids, where) => `<span class="fold-count" data-tip="${ids.length === 1 ? 'A setting ' + where + ' changed' : ids.length + ' settings ' + where + ' changed'} since ${chg ? chg.ref.since : 'this run'}">${esc(foldWords(ids))}</span>`;
  // Panels folded away under "Not used by a DAC run" (and its like): a change the run reads that has its row there (the
  // inputs' wiring, on a DAC run) is not left to that line, which says the panel is not used: it takes a row of its own
  // at the top of the column, as a change with no row here does
  const unclaimed = (html, label) => {
    if (chg) String(html).replace(/ data-chg(?:-ids)?="([^"]+)"/g, (a, v) => { v.split(' ').forEach((id) => { chg.unusedIds[id] = label || 'Not used'; }); return a; });
    return String(html).replace(/ data-chg(-ids)?="/g, ' data-chg$1-unused="');
  };
  // (what is left out, named with why: on the button, and in the message once it is pressed, main.js)
  const defaultsBtn = (rows, title) => { const d = unread ? null : panelKeys(rows), left = d && d.left.length ? QA.leftOut(d.left, d.away ? 'will not be' : 'cannot be') : ''; return d ? `<button type="button" class="panel-defaults" data-act="panel-defaults" data-keys="${esc(d.keys.join(','))}" data-title="${esc(title)}"${left ? ` data-left="${esc(JSON.stringify(d.left))}"` : ''} aria-label="${esc('Reset card, ' + title)}" ${d.away ? '' : 'disabled'} title="${d.away ? 'Resets ' + d.away + (d.away === 1 ? ' setting of this card to its default. Undo brings it back.' : ' settings of this card to their defaults. Undo brings them back.') + (left ? ' ' + esc(left) : '') : left ? esc(left) + ' Every other setting of this card is at its default.' : 'Every setting of this card is at its default'}">Reset card</button>` : ''; };
  // (ids: its rows' settings changed since the run on show; a folded panel says how many in its head, and keeps the ids)
  const panelHtml = (title, topic, rows, chip, key, shut, ids) => `<div class="panel${shut ? ' folded' : ''}" data-panel="${esc(topic)}"${ids && ids.length ? ` data-chg-n="${ids.length}"` + (shut ? ` data-chg-ids="${esc(ids.join(' '))}"` : '') : ''}><div class="panel-head"><h2 class="hd"><button type="button" class="panel-fold" data-act="panel-fold" data-key="${esc(key)}" aria-expanded="${!shut}" title="${shut ? 'Show this panel' : 'Fold this panel away'}"><span class="fold-mark" aria-hidden="true">${shut ? '▸' : '▾'}</span><b>${esc(title)}</b>${shut && ids && ids.length ? foldCount(ids, 'in it') : ''}</button></h2>${chip ? `<span class="panel-chip" style="background: ${chip[1] || 'transparent'}; color: ${chip[2] || 'var(--text-3)'}">${esc(chip[0])}</span>` : ''}<span class="grow"></span>${shut || cr ? '' : defaultsBtn(rows, title)}${QA.infoBtn(topic, 'About the ' + QA.lowerFirst(title) + ' card', { name: title, card: true })}</div>${shut ? '' : QA.sayLine(QA.cardSay(title, topic))}${rows.join('')}</div>`;
  // The head of a page's settings: over a measurement's column its name, and at the right, on every page, Show descriptions
  const colHead = (pg) => `<div class="col-head">${QA.isMeas(pg) ? '<h2 class="hd"><b>Measurement settings</b></h2>' : ''}<span class="grow"></span>${QA.whySwitch()}</div>`;

  // -- what each window costs (GET /windows) ---------------------------------------------------------------------------------
  // Kept per FFT size and window in QA.S.winCosts ({'n|name': the route's entry for it, or {error}}). Asked one window
  // at a time, and only for what is shown: at a long size each costs the app a second or two (ten windows at 1,048,576
  // points, ten to twenty seconds nobody asked for), and the select doesn't wait, each being drawn as it comes
  // [design F4/F5 2]. The chosen window's when its select is drawn (its costs stand under it); the others only once the
  // person opens the select's list (QA.winListOpen), in turn; none while a job or live mode runs, so working them out
  // never slows a measurement. One still waiting is dropped when its select is no longer on show at that size: another
  // page, or the size changed.
  const WIN_N_LEAST = 64, WIN_N_MOST = 1048576;                      // the route's range (app/server.py WINDOW_N_LEAST, _MOST)
  const winAsk = { busy: null, want: [] };
  QA.winAsk = winAsk;                                                 // (read by tests/test_gate_window.py)
  const winKey = (n, name) => n + '|' + name;
  const winIdle = () => { const st = QA.S.server || {}; return !QA.jobActive(st.job) && !st.live; };
  // a select drawn for (meas, n) drops what was waiting for any other: a size or page no longer on show isn't asked
  const winForget = (meas, n) => { winAsk.want = winAsk.want.filter((w) => w.meas === meas && w.n === n); };
  // the window select of `meas` at n points is on show now (its costs line carries the size it was drawn at)
  const winShown = (meas, n) => !!(document.querySelector && document.querySelector('[data-win-costs="' + meas + '"][data-win-n="' + n + '"]'));
  // checked: a pump after an answer, when the page may have moved on (a pump from a select being drawn asks for it)
  const winPump = (checked) => {
    if (checked) winAsk.want = winAsk.want.filter((w) => winShown(w.meas, w.n));
    if (winAsk.busy || !winIdle()) return;
    let i = winAsk.want.findIndex((w) => w.first);
    if (i < 0) i = 0;
    if (i >= winAsk.want.length) return;
    const w = winAsk.want.splice(i, 1)[0];
    winAsk.busy = w.k;
    const done = (entry) => { QA.S.winCosts = QA.S.winCosts || {}; QA.S.winCosts[w.k] = entry; winAsk.busy = null; winLabel(w); QA.render(); winPump(true); };
    QA.get('/api/v1/windows?n=' + w.n + '&name=' + encodeURIComponent(w.name)).then((r) => {
      // the route names the recommended four on every answer: the word stays beside them should the schema not have come
      if (r && Array.isArray(r.recommended)) QA.S.winRecommended = r.recommended;
      done(((r && r.windows) || [])[0] || { error: 'the app gave no figures' });
    }, (e) => done({ error: (e && e.message) || 'the app didn’t answer' }));
  };
  const winHave = (n, name) => (QA.S.winCosts || {})[winKey(n, name)] || null;
  // The costs of window `name` at n points as they have come, else null (asked for: `first`, the chosen one, before others)
  const winCost = (meas, n, name, first) => {
    const k = winKey(n, name), have = winHave(n, name);
    if (have) return have;
    const queued = winAsk.want.find((w) => w.k === k);
    if (queued) { if (first) queued.first = true; } else if (winAsk.busy !== k) winAsk.want.push({ k, n, name, meas, first: !!first });
    winPump();
    return null;
  };
  // The recommended windows of a page's select (the schema's, else the route's last answer)
  const winRec = (meas) => {
    const f = (((QA.S.schema || {}).groups || {})[meas] || {}).win || {};
    return Array.isArray(f.recommended) ? f.recommended : Array.isArray(QA.S.winRecommended) ? QA.S.winRecommended : [];
  };
  // An option's words: the name, "(recommended)" beside the four (the word itself, not a colour [design F4/F5 3]), and
  // once its costs have come, its peak sidelobe level and ENBW
  const winOptLabel = (wn, rec, cst) => QA.termChoice('thd', 'win', wn) + (rec.indexOf(wn) >= 0 ? ' (recommended)' : '')
    + (cst && !cst.error ? ' · peak sidelobe level ' + QA.dacNum(cst.highestSideLobeDb, 'dB') + ', ENBW ' + QA.sig(cst.enbwBins) + ' bins' : '');
  // An answer that comes while the list is open: its option says it at once (the panel isn't redrawn under an open select)
  const winLabel = (w) => {
    if (!document.querySelector) return;
    const sel = document.querySelector('select[data-set="' + w.meas + '.win"]');
    const opt = sel && sel.querySelector ? sel.querySelector('option[value="' + String(w.name).replace(/"/g, '\\"') + '"]') : null;
    if (opt && winShown(w.meas, w.n) && !opt.selected) opt.textContent = winOptLabel(w.name, winRec(w.meas), winHave(w.n, w.name));
  };
  // The person opened the window select of `meas` (drawn at n points, offering `names`): each window's costs not yet had
  // are asked, one at a time, the list's order
  QA.winListOpen = (meas, n, names) => {
    n = +n;
    if (!(n >= WIN_N_LEAST && n <= WIN_N_MOST)) return;
    winForget(meas, n);
    (names || []).forEach((wn) => { if (!winHave(n, wn)) winCost(meas, n, wn, false); });
  };
  // A select pressed, or a key that opens its list pressed on it (main.js): a window select's list is about to show, so
  // the others' costs are asked now, at the size its costs line was drawn at. True if it was a window select.
  QA.winSelectOpened = (sel) => {
    const set = sel && sel.tagName === 'SELECT' && sel.dataset ? String(sel.dataset.set || '') : '';
    if (!/^[a-z]+\.win$/.test(set)) return false;
    const row = sel.closest ? sel.closest('.row') : null, line = row && row.querySelector ? row.querySelector('[data-win-n]') : null;
    if (!line) return false;
    QA.winListOpen(set.split('.')[0], +line.getAttribute('data-win-n'), Array.prototype.map.call(sel.options || [], (o) => o.value));
    return true;
  };
  const winWidth = (bins, n, rate) => { const hz = bins * rate / n; return QA.sig(bins) + ' bins (' + (hz >= 1000 ? QA.sig(hz / 1000) + ' kHz' : QA.sig(hz) + ' Hz') + ')'; };
  // The four costs [design F4/F5 2] of the chosen window at the page's FFT size and rate, in words under its select;
  // `longest`, where some steps run a longer block (a sweep's Adaptive FFT size), says so, since the widths in Hz hold
  // only at n
  const winCostsHtml = (meas, name, n, rate, cst, longest) => {
    const at = name + ' at ' + QA.kpts(n) + ' points' + (rate > 0 ? ' and ' + String(+(rate / 1000).toFixed(1)) + ' kHz' : '');
    const text = (!cst ? at + (winIdle() ? ': its costs are being worked out.' : ': its costs are worked out when the run ends.')
      : cst.error ? at + ': its costs couldn’t be worked out (' + cst.error + ').'
        : at + ': main lobe ' + (rate > 0 ? winWidth(cst.mainLobeBins, n, rate) : QA.sig(cst.mainLobeBins) + ' bins') + ' wide; equivalent noise bandwidth (ENBW) '
          + (rate > 0 ? winWidth(cst.enbwBins, n, rate) : QA.sig(cst.enbwBins) + ' bins') + '; worst error between bins ' + QA.dacNum(cst.betweenBinsDb, 'dB') + '; peak sidelobe level '
          + QA.dacNum(cst.highestSideLobeDb, 'dB') + '.')
      + (longest > n ? ' The low steps run longer blocks, up to ' + QA.kpts(longest) + ' points: about the same widths in bins, so narrower in Hz.' : '');
    return `<div class="hint win-costs" data-win-costs="${esc(meas)}" data-win-n="${n}">${esc(text)}</div>`;
  };
  // Under every window select: the recommended four's jobs (by their names: the word itself stands only beside them in
  // the list) and what no window does [design F4/F5 2, 3], the (i) giving the rest
  const WIN_SMALLEST = 'the smallest lines of all';
  const WIN_JOBS = { Hann: 'noise and THD+N', 'Blackman-Harris': 'small lines beside a big one', 'Flat top': 'a tone’s level', Equiripple: WIN_SMALLEST };
  // The window a hint names where the one chosen leaks too far (an outside source's tones between the bins): of the
  // recommended ones the select marks (winRec, the same list), the one for the smallest lines, else the last that doesn't
  // leak; null where none is known yet. The choice is the program's own
  QA.winLeastLeak = (meas, leaky) => {
    const rec = winRec(meas).filter((wn) => (leaky || []).indexOf(wn) < 0);
    return rec.find((wn) => WIN_JOBS[wn] === WIN_SMALLEST) || rec[rec.length - 1] || null;
  };
  const winNoteHtml = (meas, rec) => {
    const jobs = rec.filter((wn) => WIN_JOBS[wn]).map((wn) => wn + ' for ' + WIN_JOBS[wn]);
    const text = (jobs.length ? 'The ' + rec.length + ' marked each do a job the others don’t: ' + jobs.join(', ') + '. ' : '')
      + 'No window removes the skirts near −110 dBc within about 120 Hz of a large tone: they come from the analyzer’s gain wandering during the capture, not from leakage (the (i) says more).';
    return `<div class="hint win-note" data-win-note="${esc(meas)}">${esc(text)}</div>`;
  };

  const NOT_A_NUMBER = 'Something in the list isn’t a number.';
  const OVER_LOWER = 'Not above Lower tone frequency. Enter a higher frequency.';
  // how many levels a sweep plays; set at the output (d), fewer where the gain would take the top ones past the limit
  const levelsFact = (n, d) => n + ' level' + (n === 1 ? '' : 's') + (d ? ', fewer if the gain puts the top ones above the ' + QA.ceilingText() + ' ceiling.' : '');
  // how many tones a sweep plays, and between which: "31 tones from 20 Hz to 20 kHz"
  // (a list of your own is played in the order typed: its lowest and highest, wherever they stand in it)
  const tonesFact = (list, after) => (!list.length ? { bad: 'Check Start frequency and Stop frequency.' }
    : { fact: list.length + ' tone' + (list.length === 1 ? '' : 's') + (after || (list.length > 1 ? ' from ' + QA.hzShort(Math.min.apply(null, list)) + ' to ' + QA.hzShort(Math.max.apply(null, list)) : ' at ' + QA.hzShort(list[0]))) });
  // -- shared pieces ------------------------------------------------------------------------------------------------------
  const vt = (dbv) => QA.volts(dbv);
  // the ceiling is a peak: a sine's at that level (a square at the same peak carries up to 3 dB more RMS)
  const PEAK_DB = 20 * Math.log10(Math.SQRT2);
  const ceilPeak = (top) => 'The analyzer’s outputs play no signal past ' + vt(+top + PEAK_DB) + ' peak at the device (the peak of a ' + (+top > 0 ? '+' : '') + top + ' dBV sine)';
  // (where the limit is read and not set: its colour and its sign say that it is raised)
  const ceilText = (colour) => { const top = QA.ceiling(); return R.txt('Generator level limit', top > 0 ? QA.signed('warn', ceilPeak(top.toFixed(1)) + ', raised for this project on its Project page') : ceilPeak(top.toFixed(1)), top > 0 ? 'var(--warn)' : colour, 'ceiling'); };
  // What a rating does (the load's power, a divider's voltage; app/engine.py, parts_limit and its stops): a level set at the
  // output is refused before it plays; a sweep stops at the step before or the first over it; a level set at the generator,
  // whose output is not known until it is read, is reported after the run (_parts_words: past the rating by more than 0.1 dB)
  const overRating = (volts) => 'A level set at the output above ' + volts + ' V RMS is refused. A sweep stops before a step that would exceed it, or right after one that does. A level set at the generator that exceeds it by more than 0.1 dB shows in red after the run.';
  // The project's ceiling, on its Project page: 0 dBV unless raised for a device that needs more than 1 V in
  // The bench's own parts: choose one (its values go onto the page), keep the page's values as one, or remove one.
  const partsRow = (kind) => {
    const list = ((QA.S.server.parts || {})[kind]) || [], s = QA.settings();
    const now = kind === 'loads' ? list.findIndex((p) => p.ohms === s.session.load && p.watts === s.session.loadWatts) : list.findIndex((p) => p.db === s.path.extL && p.db === s.path.extR && p.maxV === s.path.extMaxV);
    const can = kind === 'loads' ? s.session.load > 0 : (s.path.extL !== 0 && s.path.extL === s.path.extR);
    const opts = `<option value=""${now < 0 ? ' selected' : ''}>${list.length ? 'Choose one' : 'None saved yet'}</option>` + list.map((p, i) => `<option value="${i}"${i === now ? ' selected' : ''}>${esc(p.name)}</option>`).join('');
    return `<div class="row"${fitAttr('wide')}><div class="row-label"><span>${kind === 'loads' ? 'Saved loads' : 'Saved dividers'}</span>${QA.infoBtn('parts', 'About your parts', { name: kind === 'loads' ? 'Saved loads' : 'Saved dividers' })}</div><div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap"><select data-part="${kind}" aria-label="${kind === 'loads' ? 'Saved loads' : 'Saved dividers'}"${QA.showWhy() ? ` aria-describedby="s-h-${kind}"` : ''} style="flex: 1 1 150px; min-width: 150px">${opts}</select>`
      + `<button type="button" class="tool" data-act="part-keep" data-kind="${kind}" ${can && now < 0 ? '' : 'disabled'} title="Save the values on this page to the list">Save</button><button type="button" class="tool" data-act="part-remove" data-kind="${kind}" data-i="${now}" ${now >= 0 ? '' : 'disabled'} title="Take the chosen one off the saved list, for every project">Remove</button></div>${rowWhy(kind, 's-h-' + kind)}</div>`;
  };
  // A folder or a file is named in the window, never written as a path; where it is, the Finder shows. (The app shows only what
  // lies in its projects folder, the open project or the sequence folder: no link where the folder is another)
  const baseName = (p) => String(p || '').replace(/\/+$/, '').split('/').pop();
  const reveal = (p) => (p ? `<div><button type="button" class="linkish" data-act="reveal" data-path="${esc(p)}" aria-label="${esc('Reveal ' + baseName(p) + ' in Finder')}">Reveal in Finder</button></div>` : '');
  const known = (p) => { const root = String((QA.S.server.app || {}).dataDir || ''); return !!root && (p === root || String(p).indexOf(root.replace(/\/+$/, '') + '/') === 0); };
  const ceilRow = () => { const top = +QA.settings().session.ceiling || 0; return R.inp('session', 'ceiling', 'Generator level limit', 'dBV', 'ceiling',
    top > 0 ? { warn: 'The analyzer’s outputs play no signal past ' + vt(top + PEAK_DB) + ' peak at the device (the peak of a +' + top + ' dBV sine). Above 0 dBV the app goes only where it has measured the gain first: a level set at the device’s output, or the Maximum output search. The hookup check asks about it.' } : { fact: ceilPeak('0') + '.' }, (v) => (v > 0 ? '+' + v : '0')); };
  function common() {
    const w = QA.wiring(S.path);
    const rate = QA.rate();
    const inText = 'IN L and IN R, always both · ' + (w.balIn ? 'across IN+ and IN− (no terminators on connected pairs; terminate any unused pair)' : 'IN+ against ground, terminators on IN−');
    // an attenuator after the outputs (Signal path): every level is the device's, and the outputs play that much more
    const pad = S.session.dut === 'jig' ? 0 : Math.max(0, +S.path.pad || 0);
    const padNote = (lv) => (pad ? '; ' + vt(lv) + ' at the device, after the ' + m(pad, pad % 1 ? 1 : 0) + ' dB attenuator' : '');
    const legText = (lv) => (!isFinite(lv) ? 'Set from the probe’s gain: never above ' + QA.ceilingText() + ' at the device' : (w.bal ? vt(lv + pad - 6.0206) + ' on each leg (' + m(lv + pad - 6.02, 1) + ' dBV), ' + vt(lv + pad) + ' across ' + (w.outs.length === 2 ? 'each pair' : 'the pair') : vt(lv + pad) + ' on ' + (w.outs.length === 2 ? 'each OUT+' : 'OUT+') + '; OUT− open') + padNote(lv));
    // (eq: a level given as the equivalent sine, the RMS of a sine with the same peak, not the waveform's own RMS)
    const plays = (lv) => (pad ? ' · the analyzer plays ' + QA.sg(lv + pad, 1) + ' dBV' : '');
    const levelHint = (lv, eq) => (!isFinite(lv) ? { bad: 'Type a level in dBV.' } : lv > 0 ? { bad: QA.over0() }
      : { fact: (eq ? 'Same peak as a ' + vt(lv) + ' RMS sine' : vt(lv) + ' RMS at the device' + (w.bal ? ', ' + vt(lv - 6.0206) + ' on each leg' : '')) + plays(lv) });
    const modeOpts = [{ v: 'Unbalanced', label: 'Unbalanced', tip: 'OUT+ to the device, its output back to IN+, terminators on IN−' },
      { v: 'Balanced', label: 'Balanced', tip: 'OUT+ and OUT− to the device, its + and − back to IN+ and IN−' },
      { v: 'Mixed', label: 'Mixed', tip: 'Outputs and inputs wired differently: set each on the Signal path page' }];
    const listenOpts = [{ v: 'Unbalanced', label: 'Unbalanced', tip: 'The device’s output to IN+, terminators on IN−' },
      { v: 'Balanced', label: 'Balanced', tip: 'The device’s + and − to IN+ and IN−' }, modeOpts[2]];
    // (the two ends where they differ; and on a DAC project what a DAC run connects, which is not what the choice says of a run
    // that the analyzer plays: nothing goes to its outputs)
    const DAC_WIRED = 'A DAC run: the DAC’s ' + (w.balIn ? '+ and − to IN+ and IN−' : 'output to IN+, a terminator on IN−') + (w.mixed ? ', nothing from OUT.' : ', nothing from OUT. Pages the analyzer plays: ' + (w.bal ? 'OUT+ and OUT− to the device, its + and − back.' : 'OUT+ to the device, its output back to IN+.'));
    const wired = (listen) => ({ fact: [w.mixed ? (listen ? 'Inputs ' + w.in : 'Outputs ' + w.out + ', inputs ' + w.in) : '', QA.isDigital(S) && !listen ? DAC_WIRED : ''], lines: listen ? 'path.mode, inputs only' : '' });
    const wiringRows = (listen) => [R.pick('path', 'mode', 'Signal path configuration', listen ? listenOpts : modeOpts, 'wiring', wired(listen))];
    // a level on a page whose next run has a quiet first reading (0.45.0): said with it
    const quiet = (pg, h) => (QA.quietFirst(pg) && QA.quietWords() && !(h || {}).bad ? Object.assign({}, h, { fact: texts((h || {}).fact).concat(QA.quietWords()) }) : h);
    // (upTo: a page that steps its level up, whose line gives the top step's: said so)
    const outRows = (lv, text, upTo) => wiringRows().concat([R.pick('path', 'chan', 'Generator channels', ['Left', 'Right', 'Both'], 'channels'), R.txt('Generator output', text || (upTo && isFinite(lv) ? 'Up to ' : '') + legText(lv), 'var(--text-2)', 'legs')]);
    const rangeOpts = (auto) => (auto ? [{ v: 'Auto', label: 'Auto', tip: 'Measure first, then pick the range' }] : []).concat(RANGES.map((r) => ({ v: r, label: r === 0 ? '0' : '+' + r, tip: (r === 0 ? '0' : '+' + r) + ' dBV' + (r >= 24 ? ', attenuator in' : '') })));
    // the range chosen: how far it reads and how much room the signal leaves; what is wrong with it, each with its cause
    const rangeHint = (meas, sig) => {
      const r = S[meas].range;
      if (r === 'Auto') return {};
      const warn = [], bad = [];
      let spare = '';
      // the signal (a level at the device) as it reaches the analyzer's inputs, after the gain before them: the range reads that
      // (none from a step's generator that plays nothing, as a DAC plays: what the range reads alone)
      if (sig !== null && isFinite(sig) && !(cr && cr.silent)) {
        const at = sig + QA.extMaxDb(S), room = r - at;
        if (room < 0) bad.push('Too small for the ' + m(at, 1) + ' dBV signal: it will clip.');
        else if (room < 1) warn.push('Only ' + room.toFixed(1) + ' dB above the signal: any gain in the device will clip it.');
        // (the run on show clipped on this page: never advised to go lower, whatever the generator's level; a higher range
        // offered only where there is one above both this setting and the range the run clipped on)
        else if (results && results.overloaded === true) {
          const on = +results.inputRange, top = Math.max.apply(null, RANGES), run = Number.isFinite(on) ? (on === 0 ? '0' : '+' + on) + ' dBV range' : 'its range';
          warn.push(r > on ? 'This run clipped the input on the ' + run + '; this range is higher.'
            : r >= top ? 'This run clipped the input on the highest range.' : 'This run clipped the input: a higher range reads it.');
        }
        else if (room > 12) warn.push(Math.round(room) + ' dB above the ' + m(at, 1) + ' dBV signal expected at the inputs: a lower range has a lower noise floor.');
        else spare = ' · ' + Math.round(room) + ' dB to spare for the ' + QA.sg(at, 1) + ' dBV signal';
      }
      // a range's full scale is what the converter reads, not what the inputs may be driven with: 40 V at most, on any range
      if (r >= 30) warn.push('Connect nothing over ±40 V (peak, DC included): this range reads further, as headroom for peaks, not room for more signal.');
      return { fact: 'Reads up to ' + vt(r) + ' RMS' + (r >= 24 ? ' · attenuator in' : '') + spare, warn, bad };
    };
    const rangeRow = (meas, sig) => R.pick(meas, 'range', 'Analyzer input range (dBV)', rangeOpts(true), 'range', rangeHint(meas, sig));
    // (wiring: 'set', the setting itself here; 'said', the wiring in words, where the page has no row that sets it)
    const inputPanel = (meas, sig, wiring) => {
      const rv = S[meas].range, att = rv !== 'Auto' && rv >= 24;
      return panel('Analyzer input', 'input', [rangeRow(meas, sig)].concat(wiring === 'set' ? wiringRows(meas === 'noise' && !QA.isDigital(S)) : wiring === 'said' ? [R.txt('Signal path configuration', w.mixed ? 'mixed: outputs ' + w.out + ', inputs ' + w.in : w.out + ', both ends', 'var(--text-2)', 'wiring')] : [], [R.txt('Analyzer input connections', inText, 'var(--text-2)', 'measures')]),
        // (its usual state is said by the range alone)
        att ? ['Attenuator in', 'var(--warn-weak)', 'var(--warn)'] : null);
    };
    // 30 and 80 kHz: the old THD+N bandwidths (specs quoted "80 kHz BW"), offered where the rate reaches them
    const bandOpts = [{ v: '20-20k', label: '20 Hz – 20 kHz' }, { v: '22-22k', label: '22 Hz – 22 kHz' }, { v: '10-24k', label: '10 Hz – 24 kHz, all of it' },
      { v: '20-30k', label: '20 Hz – 30 kHz' + (0.45 * rate < 30000 ? ' (96 kHz and up)' : ''), disabled: 0.45 * rate < 30000 }, { v: '20-80k', label: '20 Hz – 80 kHz' + (0.45 * rate < 80000 ? ' (192 kHz)' : ''), disabled: 0.45 * rate < 80000 }, { v: 'Custom', label: 'Custom' }];
    const span = (pts) => QA.hzShort(pts[0][0]) + ' to ' + QA.hzShort(pts[pts.length - 1][0]);
    const weightHint = (meas) => (S[meas].weight !== 'User' ? {} : S.userWeighting ? { fact: S.userWeighting.name + ' · ' + S.userWeighting.points.length + ' points, ' + span(S.userWeighting.points) }
      : { warn: 'No curve yet: import one (two columns, Hz and dB).' });
    // (ITU-R 468's own meter is quasi-peak: read otherwise, the figure is not the standard's)
    const W468 = 'ITU-R 468: peaks 12 dB at 6.3 kHz, where hiss is most annoying; the broadcast and European spec. Read as RMS here (the standard’s meter is quasi-peak).';
    const asRms = (meas) => (S[meas].weight === '468' && S[meas].detector !== 'Quasi-peak' ? { warn: S[meas].detector === 'Average' ? W468.replace('as RMS', 'as an average') : W468 } : {});
    // (a band that this rate does not reach has room for its frequencies alone, but where it is the one stored; and Weighting's
    // label stands where the bandwidth's does)
    const asBand = (band, html) => html.replace(/ data-fit="\w+"/, (/ data-fit="\w+"/.exec(band) || [''])[0]);
    const bandRow = (meas) => R.pick(meas, 'band', 'Measurement bandwidth', bandOpts.map((o) => (o.disabled && S[meas].band !== o.v ? Object.assign({ fit: o.label.replace(/ \(.*$/, '') }, o) : o)), 'band', S[meas].band === 'Custom' ? { fact: QA.hzShort(S[meas].lo) + ' to ' + QA.hzShort(S[meas].hi) } : {});
    const bandPanel = (meas) => { const band = bandRow(meas); return panel('Bandwidth & weighting', 'band', [band]
      .concat(S[meas].band === 'Custom' ? [R.inp(meas, 'lo', 'High-pass', 'Hz', 'band'), R.inp(meas, 'hi', 'Low-pass', 'Hz', 'band')] : [],
        [asBand(band, R.pick(meas, 'weight', 'Weighting', [{ v: 'None', label: 'None', tip: 'Unweighted: every frequency in the band counts alike' }, { v: 'A', label: 'A', tip: 'A-weighting: the ear at low levels' }, { v: 'C', label: 'C', tip: 'C-weighting: flat from 31.5 Hz to 8 kHz, hum kept' }, { v: '468', label: QA.termChoice(meas, 'weight', '468'), tip: 'ITU-R 468: the broadcast noise curve, peaking at 6.3 kHz' }, { v: 'ARM', label: QA.termChoice(meas, 'weight', 'ARM'), tip: 'CCIR-ARM: the 468 curve set 0 dB at 2 kHz, read average' }, { v: 'RIAA', label: 'RIAA', tip: 'The phono playback curve' }, { v: 'RIAA inv', label: QA.termChoice(meas, 'weight', 'RIAA inv'), tip: 'The phono recording curve: RIAA upside down' }, { v: 'User', label: 'User', tip: 'Your own curve, imported from a file' }, { v: 'CCIR-RMS', label: 'CCIR-RMS', tip: 'The CCIR-ARM curve read RMS: AES17’s noise weighting' }], 'weight',
          Object.assign(asRms(meas), weightHint(meas)))),
         ...(S.userWeighting && S[meas].weight !== 'User' ? [R.pick(meas, 'weightUser', 'Additional user weighting', ['Off', 'On'], 'weight', S[meas].weightUser === 'On' ? { fact: S.userWeighting.name + ' is applied as well' } : {})] : []),
         `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button(S.userWeighting ? 'Another curve' : 'Import a weighting curve', 'weight-import', 'title="A text file of two columns: frequency in Hz, gain in dB"')}${S.userWeighting ? R.button('Remove the curve', 'weight-clear') : ''}</div></div>`])); };
    // (a DAC run's: no time, its readings each of the DAC page's length, never this size's)
    // (a DAC run's bins at the rate it captures at, the DAC page's Analyzer sample rate: A4, 0.39.0)
    const fftOpts = (list, noTime) => { const fs = noTime && QA.isDigital(S) ? +S.dac.capture || rate : rate; return list.map((n) => ({ v: n, label: QA.kpts(n) + (noTime ? '' : ' · ' + QA.secs(n / fs)) + ' · ' + (fs / n < 1 ? (fs / n).toFixed(3) : (fs / n).toFixed(1)) + ' Hz bins' + (fs !== rate ? ' at ' + QA.hzShort(fs) : '') })); };
    const winOpts = ['Rectangle', 'Bartlett', 'Hamming', 'Hann', 'Blackman-Harris', 'Flat top', 'Kaiser 5', 'Kaiser 7', 'Kaiser 14', 'Equiripple'];
    // A page's window select [design F4/F5 2, 3]: each window by its name, the four the app recommends (the
    // schema's `recommended`, app/settings.py WINDOWS_RECOMMENDED) with the word beside it, and once its costs at this
    // FFT size have come, its side lobes and noise bandwidth; under it what the chosen window costs at the page's FFT
    // size and rate (and `longest`, the longest block a step runs where that is more)
    // (what the window chosen does to a reading, where it is a thing to know before using it)
    const WIN_WARN = { Rectangle: 'No taper: sharpest for tones that fit the block, worst for anything else.', Bartlett: 'A triangle: its skirts fall slowly, so the tone spills into THD+N.' };
    const winRow = (meas, h, longest) => {
      const g = S[meas], n = +g.fft, f = (((QA.S.schema || {}).groups || {})[meas] || {}).win || {};
      const names = Array.isArray(f.choices) && f.choices.length ? f.choices : winOpts;
      const rec = winRec(meas);
      const ok = n >= WIN_N_LEAST && n <= WIN_N_MOST;
      if (ok) winForget(meas, n);
      const mine = ok ? winCost(meas, n, g.win, true) : null;       // the chosen window's, asked when drawn
      // the others' as they have come: asked only once the list is opened (QA.winListOpen)
      // the chosen one by its name alone, so the closed list is never cut short (its costs are in the line under it)
      const opts = names.map((wn) => ({ v: wn, label: winOptLabel(wn, rec, wn === g.win ? null : ok ? winHave(n, wn) : null), fit: winOptLabel(wn, rec, null) }));
      return R.pick(meas, 'win', 'Window', opts, 'win', h && (h.warn || h.fact) ? h : { warn: WIN_WARN[g.win] || '' }, QA.fold('win:' + meas, 'Compare windows', (ok ? winCostsHtml(meas, g.win, n, rate, mine, +longest || 0) : '') + winNoteHtml(meas, rec), 'hint-fold'));
    };
    // no window where the record is made to fit the block (Resample to FFT bin): what else is on the inputs spreads
    const NO_WINDOW = 'No window at all: the inputs’ drift and hum then spread over the band. Hann leaks nothing of a tone on a bin.';
    // Live updates: overlapping blocks, a new reading every eighth of a block or quarter second, whichever is longer
    const liveRow = (meas) => {
      const g = S[meas], fft = g.fft, hop = Math.max(256, Math.min(fft, Math.max(Math.floor(fft / 8), Math.floor(rate / 4))));
      return R.pick(meas, 'liveHop', 'FFT overlap', ['Faster', 'Every block'], 'live_hop', { fact: 'A new result every ' + QA.secs((g.liveHop === 'Faster' && hop < fft ? hop : fft) / rate) });
    };
    // (what a run refuses, app/engine.py MAX_FRAMES: greyed out with the reason where it is one of the long recordings of Noise &
    // hum's spectrogram, or where it is the one chosen, whose line is then a warning)
    const RUN_MOST = 8388608;
    const avgOpts = (meas, more) => [{ v: 1, label: 'None' }].concat([2, 4, 8, 16, 32, 64, 100].concat(more || []).map((v) => ({ v, label: String(v) + (v > 100 ? ' (spectrogram)' : ''),
      off: v * S[meas].fft > RUN_MOST && (v > 100 || +S[meas].avg === v) ? 'One run holds at most 8,388,608 samples, the averages times the FFT size. Choose a smaller FFT size.' : '' })));
    const avgHint = (meas) => {
      const n = +S[meas].avg || 1, t = QA.secs(n * S[meas].fft / rate), kind = n > 1 ? S[meas].avgType : '';
      if (kind === 'Cross-correlation') return { fact: [t + ' per result', n + ' blocks of each input, averaged by power. Added figures show what the two inputs share. In them, only the noise that the inputs do not share falls.'] };
      if (kind === 'Synchronous' && meas === 'thd' && !syncOff()) return { fact: n + ' blocks averaged in time: random noise falls ' + (10 * Math.log10(n)).toFixed(1) + ' dB and harmonics under it appear. Applies to the spectrum, level, THD, harmonics, waveform and transfer characteristic. THD+N, SNR and noise results use the power average, which does not lower the noise. ' + t + ' per reading.' };
      return { fact: t + ' per result' };
    };
    // Synchronous averaging as app/engine.py does it (sync_asked, sync): only while the generator plays its tone on a bin; the
    // spectra are averaged by power without that ('' where nothing stands in its way)
    const syncOff = () => (S.thd.wave !== 'Sine' ? 'The generator is off' : S.thd.round !== 'On' ? 'Round to FFT bin is Off' : '');
    const syncHint = () => { const off = syncOff(), needs = 'Blocks averaged in time, each shifted into line with the first: needs the analyzer’s own generator with Round to FFT bin On.';
      return off ? { warn: needs + ' ' + off + ', so the spectra are averaged by power instead.' } : { fact: needs }; };
    const CROSS = { warn: 'This averaging type needs a splitter that feeds one device output to both inputs. The result adds figures for what the two inputs share. Each run first stops so that you can connect the splitter. Restore the usual input wiring before any other run.' };
    const dwellOpts = [{ v: 0, label: 'None' }, { v: 0.1, label: '0.1 s' }, { v: 0.5, label: '0.5 s' }, { v: 1, label: '1 s' }, { v: 2, label: '2 s' }];
    const dwellRow = (meas) => R.pick(meas, 'dwell', 'Dwell time', dwellOpts, 'dwell');
    const settleRow = (meas) => R.pick(meas, 'settle', 'Settling tolerance', [{ v: null, label: 'Off' }].concat([0.1, 0.05, 0.01].map((v) => ({ v, label: 'Within ' + v + ' dB' }))), 'settling',
      S[meas].settle ? { fact: 'Up to five tries per step, at least twice the time' } : {});
    // Level control the generator, or at the device's output in volts or watts (a probe measures the gain first).
    const driveOpts = [{ v: 'Generator', label: 'Generator', tip: 'dBV at the DUT input: what the analyzer plays' },
      { v: 'Output volts', label: 'DUT output voltage', tip: 'Volts RMS at the device’s output' }, { v: 'Output watts', label: 'DUT output power', tip: 'Watts into the load named on the Project page' }];
    const driveRows = (meas) => {
      const d = QA.drive(meas), tvl = QA.swept(meas, S[meas]);
      const rows = [R.pick(meas, 'drive', 'Level control', driveOpts, 'drive',
        d ? { fact: 'Never above ' + QA.ceilingText() + ' at the device' } : {})];
      if (!d) return rows;
      const U = d.unit, at = (dbv) => (U === 'W' ? QA.volts(dbv) + ' RMS across ' + d.R + ' Ω' : m(dbv, 2) + ' dBV');
      // (the quiet tones that read the gain first: from 80 dB under the target, no higher than 40 dB under it)
      const p = (below) => m(QA.probeLevel(d.targetDbv, below), 1);
      const ph = d.err ? { bad: d.err } : { fact: (tvl ? 'Up to ' : '') + at(d.targetDbv) + '. The probe starts at ' + p(80) + ' dBV and climbs no higher than ' + p(40) + ' dBV' + (meas === 'fr' || meas === 'tvf' ? ', at 1 kHz.' : '.') };
      if (tvl) {
        if (meas === 'tvl' && S.tvl.plan === 'Custom') { if (d.err) rows.push(R.txt('Level', QA.signed('bad', d.err), 'var(--danger)', 'drive')); return rows; }
        rows.push(R.inp(meas, 'from' + U, 'Start DUT output level', U, 'drive', isFinite(d.fromDbv) ? { fact: at(d.fromDbv) } : {}));
        rows.push(R.inp(meas, 'to' + U, 'Stop DUT output level', U, 'drive', ph));
      } else {
        rows.push(R.inp(meas, 'out' + U, meas === 'imd' ? (U === 'W' ? 'DUT output power (equivalent sine)' : 'DUT output voltage (equivalent sine)') : U === 'W' ? 'DUT output power' : 'DUT output voltage (RMS)', U, 'drive', ph));
      }
      return rows;
    };
    const driveSig = (meas, lv) => { const d = QA.drive(meas); return d ? d.targetDbv : lv; };
    // the scope's span and trigger, and the second pane (Level & distortion and the generator's page)
    const scopeRows = (meas) => {
      const G = S[meas], edge = G.trig === 'Rising' || G.trig === 'Falling';
      return [R.pick(meas, 'scopeMs', 'Time span', [{ v: 'Auto', label: 'Auto: 10 ms, or two cycles' }].concat([1, 2, 5, 10, 20, 50, 100, 200, 500].map((v) => ({ v, label: v + ' ms' }))), 'scope'),
        R.pick(meas, 'trig', 'Scope trigger', ['Tone', 'Rising', 'Falling', 'Free'], 'scope')]
        .concat(edge ? [R.inp(meas, 'trigV', 'Trigger level', 'V', 'scope'), R.pick(meas, 'trigCh', 'Trigger source', [{ v: 'L', label: 'IN L' }, { v: 'R', label: 'IN R' }], 'scope')] : [],
          [R.pick(meas, 'fscale', 'Frequency scale', ['Log', 'Linear'], 'fscale'),
          R.pick(meas, 'panes', 'Second graph pane', ['None', 'Spectrum', 'Bands', 'Waveform', 'X–Y'].filter((v) => v !== G.view), 'panes')]);
    };
    // a spectrogram's look, on every page that has one: view settings, drawn again at once from the run on show
    const sgRows = (meas) => {
      const G = S[meas];
      return [R.pick(meas, 'sgColours', 'Spectrogram colour map', ['Rainbow', 'Violet to yellow'], 'sg_colours'),
        R.pick(meas, 'sgRange', 'Spectrogram range', [60, 90, 120, 150, 180, 200].map((v) => ({ v, label: v + ' dB' })), 'sg_range'),
        R.pick(meas, 'sgTop', 'Spectrogram top of scale', ['Peak', 'Typed'], 'sg_range')]
        .concat(G.sgTop === 'Typed' ? [R.inp(meas, 'sgTopLevel', 'Spectrogram typed top of scale', 'dBV', 'sg_range', {}, (v) => m(v, 1))] : [],
          [R.pick(meas, 'sgAxes', 'Spectrogram orientation', ['Time across', 'Frequency across'], 'sg_axes')]);
    };
    const sgFrameRow = (meas) => R.pick(meas, 'sgFrame', 'Spectrogram FFT size', [256, 512, 1024, 2048, 4096, 8192].map((v) => ({ v, label: v + ' points · ' + m(v / rate * 1000, 1) + ' ms' })), 'plot_spectrogram', { fact: 'Frequency bins ' + m(rate / S[meas].sgFrame, 0) + ' Hz apart' });
    const outPin = S.analyzer.outRange === undefined || S.analyzer.outRange === 'Auto' ? 18 : +S.analyzer.outRange;
    const outLimit = outPin - 0.5 + (w.bal ? 6.0206 : 0) - pad;      // the most the analyzer can give the device (engine.output_limit_dbv)
    // Generator EQ: the level is the one at 1 kHz, and the top of the band plays well above it
    const shaped = (g, sweep) => (g.emph !== 'RIAA inv' ? {} : { warn: sweep ? 'As a cartridge sends it, for a phono stage: the level set is the level at 1 kHz.' : 'As a cartridge sends it, for a phono stage: 19 dB less at 20 Hz, 20 dB more at 20 kHz than the level set, which is the level at 1 kHz.' });
    // Level unit: watts into the load, or none to put them into
    const unitsHint = (meas) => (S[meas].units !== 'W' ? {} : QA.loadOhms() ? { fact: 'Watts into ' + QA.loadOhms() + ' Ω' } : { warn: 'Watts need a load: name it on the Project page.' });
    // a sweep's points on a DAC run: the plan's count, or its refusal; what it plays where that is not what is chosen
    const fromDac = (plan, g, ref) => Object.assign(QA.dacCounted(plan), { warn: QA.dacPointsWarn(g, S.dac, ref) });
    return { w, wired, quiet, shaped, fromDac, rate, outLimit, inText, legText, levelHint, wiringRows, outRows, rangeRow, inputPanel, bandPanel, fftOpts, winRow, NO_WINDOW, avgOpts, avgHint, syncHint, CROSS, dwellRow, settleRow, modeOpts, driveRows, driveSig, liveRow, scopeRows, sgRows, sgFrameRow, unitsHint, span };
  }

  // -- a DAC fed codes [design 12.2, 12.7]: the dac group's panels -------------------------------------------------------------
  // A field's choices as the app's schema gives them (GET /schema), else the value set now alone
  const choicesOf = (g, k) => { const f = ((QA.S.schema || {}).groups || {})[g]; const ch = f && f[k] && f[k].choices; return Array.isArray(ch) && ch.length ? ch : [S[g][k]]; };
  const dacState = () => (QA.S.server && QA.S.server.dac) || {};
  const kHz = (r) => String(+(r / 1000).toFixed(r % 1000 ? 1 : 0)) + ' kHz';
  // What of its own page a digital run reads besides the dac group (app/settings.py DAC_GROUP_READS)
  // (fix 2, item 9) a sweep's: what the selected points take, as the DAC plan takes them (Start and Stop only for the
  // per-octave choices of PCM; your list for Custom; nothing more for the ISO choices or DSD)
  const sweepReads = (g) => (S.dac.format === 'DSD' && g === 'tvf' ? 'Sweep points' : S[g].pts === 'Custom' ? 'Sweep points and your list' : S[g].pts === 'ISO' || S[g].pts === 'ISO3' ? 'Sweep points' : 'Sweep points, Start frequency and Stop frequency');
  // (by key, for a step that may play either way: app/settings.py dac_own_reads, and what the DAC run's spectrum is drawn with)
  const dacTakes = (k) => {
    if (page === 'thd') return k === 'fft' || k === 'win';
    if (page === 'trend') return k === 'duration' || k === 'every';
    if (page !== 'tvf' && page !== 'xtalk') return false;
    const p = S[page].pts, set = cr.SD.dac.format === 'DSD' && page === 'tvf' ? [] : p === 'Custom' ? ['list'] : p === 'ISO' || p === 'ISO3' ? [] : ['start', 'stop'].concat(page === 'xtalk' ? [] : ['spacing'], p === 'PPO' ? ['perOct'] : p === 'N' ? ['count'] : []);
    return k === 'pts' || set.indexOf(k) >= 0;
  };
  const OWN_READS = { thd: 'FFT size and Window', tvf: () => sweepReads('tvf'), xtalk: () => sweepReads('xtalk'), trend: 'Measurement duration and Logging interval', noise: 'Mains frequency',
    // (a page only a DAC plays: what it measures is its own, the format, level and capture the DAC page's)
    nmod: 'Test', oob: 'Test', lowlevel: () => lowReads(), jtest: 'Word length', impulse: 'the test signal and the analysis' };
  // (the settings of Low-level signals that the test chosen plays, by their names: the rows that lowlevelRows draws)
  const lowReads = () => {
    const L = S.lowlevel, all = L.what === 'All', n = ['Test'].concat(all || L.what === 'Tone on an offset' ? ['DC offset mode'].concat(L.offsetPlan === 'One offset' ? ['DC offset'] : []) : [], all || L.what === 'Low-level tone' ? ['Low-level tone frequency'] : []);
    return n.length > 1 ? n.slice(0, -1).join(', ') + ' and ' + n[n.length - 1] : n[0];
  };
  // The Stepped frequency sweep's one Signal source row: the project's source (dac.source: the generator, an audio
  // device, file playback) and the sweep's own external source (tvf.source) as four choices. Every choice writes both
  // keys in one change, their own values: External source is dac.source "Analyzer outputs" with tvf.source "Outside
  // source"; each of the others is its dac.source with tvf.source "The analyzer". (A digital project with tvf.source left
  // at the external source runs as the DAC route, which reads no tvf.source: it is shown as that route.) Where both keys
  // changed since the run on show, the app lists the pair (app.settings.changes) and the column counts it once
  // (QA.panels: the tvf.source item rides on the dac.source one): the row says the run's source from both, and its Undo
  // puts both back in one change.
  // (which of the four the two settings make together: the button's value, and its name)
  QA.sweepSourceNow = (src, tv) => (QA.DAC_DIGITAL.indexOf(src) >= 0 ? src : tv === 'Outside source' ? tv : 'Analyzer outputs');
  const sweepSource = (h) => {
    const d = S.dac, T = S.tvf, dig = QA.DAC_DIGITAL.indexOf(d.source) >= 0;
    const word = (src, tv) => { const v = QA.sweepSourceNow(src, tv); return QA.termChoice(v === 'Outside source' ? 'tvf' : 'dac', 'source', v); };
    const nowWord = word(d.source, T.source), ext = !dig && T.source === 'Outside source';
    const both = (src, tv) => ({ dac: { source: src }, tvf: { source: tv } });
    const opts = [['dac.source', 'Analyzer outputs', 'The analyzer’s outputs play each tone', both('Analyzer outputs', 'The analyzer')],
      ['dac.source', 'Audio device', 'This computer plays codes to a DAC', both('Audio device', 'The analyzer')],
      ['dac.source', 'Test files', 'Files played to the DAC', both('Test files', 'The analyzer')],
      ['tvf.source', 'Outside source', 'A record, tape, disc or player plays the tones; the analyzer only listens', both('Analyzer outputs', 'Outside source')]];
    const fe = QA.S.ui.fieldErr['dac.source'] || QA.S.ui.fieldErr['tvf.source'];       // a refusal of the change, said here
    const itD = chg && chg.items['dac.source'], itT = chg && (chg.items['tvf.source'] || (itD && itD.pair));
    const g0 = itD || !itT ? 'dac' : 'tvf', st = markFor(g0, 'source');
    const U = under(g0, 'source', fe ? refused(h, fe.text) : ext || !dig ? {} : h);
    const wasD = itD ? itD.was : d.source, wasT = itT ? itT.was : T.source, wasWord = word(wasD, wasT);
    const C = QA.choice({ attrs: '', ck: 'dac.source', value: nowWord, cls: st || '', name: 'Signal source', said: ` aria-describedby="${[tie('t', g0, 'source'), tie('w', g0, 'source')].concat(U.ids).join(' ')}"`,
      options: opts.map(([gk, v, tip, patch]) => {
        const lbl = word(gk === 'tvf.source' ? 'Analyzer outputs' : v, gk === 'tvf.source' ? 'Outside source' : 'The analyzer');
        return { v, label: lbl, tip, patch, attrs: `data-set="${gk}"`, on: lbl === nowWord };
      }) });
    // the pair's Undo: both keys back as the run on show had them, in one change (none while a sequence set either)
    const pairUndo = itD && itD.pair && !chg.busy && !chg.ofSequence && !itD.recipe && !itD.pair.recipe
      ? `<button type="button" class="was-undo" data-act="set-many" data-patch="${esc(JSON.stringify(both(wasD, wasT)))}" data-tip="${esc('Put back ' + wasWord + ', as ' + chg.ref.had)}" aria-describedby="${QA.tipId('Put back ' + wasWord + ', as ' + chg.ref.had)}" aria-label="${esc('Undo Signal source: put back ' + wasWord)}">Undo</button>` : null;
    return `<!--source-row-->${rowOpen(g0, 'source', st, C.fit)}${label('Signal source', 'dac_source', st, g0, 'source')}${C.html}`
      + `${wasLine(g0, 'source', wasWord, nowWord, pairUndo)}${U.html}</div><!--/source-row-->`;
  };
  // Where the signal comes from, and the device: the Signal source rows of every DAC page and of each DAC-capable one
  // [design 12.2, 12.7]
  // (a device by its name, and in a word what stands in the way of playing to it)
  const deviceWords = (x) => x.name + (x.transportAllowed === false ? ' (' + x.transport + ': not offered)' : x.speakers ? ' (loudspeakers)' : x.heldElsewhere ? ' (held)' : x.inUse ? ' (in use)' : '');
  const sourceRows = (pg) => {
    const d = S.dac, st = dacState(), only = QA.DAC_ONLY.indexOf(pg) >= 0;
    const byMe = d.player === 'I play them';
    // (a page that only a DAC plays, with the analyzer's outputs chosen: nothing of it can run)
    const h = QA.DAC_FILES_ONLY.indexOf(pg) >= 0 && d.source !== 'Test files' ? { warn: 'This page needs File playback. This computer can play the file to the same DAC.' }
      : only && QA.DAC_DIGITAL.indexOf(d.source) < 0 ? { warn: 'This page measures a DAC from digital signals: choose Audio device or File playback.' } : {};
    const rows = [pg === 'tvf' && !cr ? sweepSource(h) : R.pick('dac', 'source', 'Signal source', [{ v: 'Analyzer outputs', label: QA.termChoice('dac', 'source', 'Analyzer outputs'), tip: 'The analyzer’s outputs play the signal; a DAC is not measured' },
      { v: 'Audio device', label: 'Audio device', tip: 'Codes streamed to a DAC on this computer as they play' }, { v: 'Test files', label: QA.termChoice('dac', 'source', 'Test files'), tip: 'Test files, played by this computer or by you' }], 'dac_source', h)];
    // (since 0.30.0) the program plays test files itself to a device of this computer's, with sole use of it, where it
    // has the computer's audio devices (state.dac.computerPlays "device"); macOS's own player elsewhere
    const itself = d.source === 'Test files' && !byMe && (st.computerPlays === 'device' || st.computerPlays === 'failed');
    if (d.source === 'Test files') {
      rows.push(R.pick('dac', 'player', 'Playback mode', choicesOf('dac', 'player'), 'dac_player',
        // (no playback device of the app's own to choose: the files go wherever the computer's sound goes. The demo's
        // simulated player plays DSD too)
        byMe ? {} : { warn: [d.format === 'DSD' && st.computerPlays !== 'simulated' ? 'This computer plays PCM only: for DSD choose Manual.' : '',
          !itself && st.computerPlays && st.computerPlays !== 'simulated' ? 'This computer plays each file to its sound output as Audio MIDI Setup has it: choose the DAC there, as the hookup sheet asks.' : ''] }));
      // (only the project states it: a sequence step has a line under From project instead, where there is a conversion;
      // creator.js, projectFacts)
      if (byMe && !(cr && cr.fixed('dac', 'conversion'))) rows.push(R.pick('dac', 'conversion', 'Player conversion', choicesOf('dac', 'conversion'), 'dac_conversion'));
    }
    if (d.source === 'Audio device' || itself) {
      const list = st.devices || [], dev = list.find((x) => x.id === d.device) || null;
      // a device another program holds, or is playing through, is said in a word in its name (the hint says it in full);
      // this computer's own loudspeakers are not offered
      if (st.computerPlays === 'failed') rows.push(R.txt('Playback device', QA.signed('bad', st.audioWords || st.words || 'This computer’s audio devices can’t be reached.'), 'var(--danger)', 'dac_device'));
      else if (list.length) {
        const opts = (dev ? [] : [{ v: d.device || '', label: d.device ? 'Not attached' : 'Choose one', none: true, gone: !!d.device }])
          .concat(list.map((x) => ({ v: x.id, label: deviceWords(x), disabled: !!x.speakers && x.id !== d.device })));
        const said = !dev ? { warn: d.device ? 'The device chosen is not attached: plug it in, or choose the output the DAC is on.' : 'Choose the output the DAC is on.' }
          : { fact: [dev.default ? 'This computer’s default output: its other sound is silent while a run plays.' : '', st.computerPlays === 'device' ? 'Not yet confirmed exact on a real DAC at the bench.' : ''],
            warn: [dev.speakers ? 'This computer reports this output as its own loudspeakers, which are not a DAC to measure: choose the output the DAC is on.' : dev.heldElsewhere ? 'Another program holds sole use of ' + dev.name + ': quit it, or have it let go, before a run.'
              : dev.inUse ? 'Another program is playing through ' + dev.name + ': stop its sound before a run.' : '', dev.drives ? 'Whatever it drives plays the test signals at full level.' : ''] };
        rows.push(R.pick('dac', 'device', 'Playback device', opts, 'dac_device', said));
      } else rows.push(R.txt('Playback device', st.words || 'No audio device is listed.', 'var(--text-2)', 'dac_device'));
    }
    return rows;
  };
  // The playback device as it is named where it is only shown (a step takes the project's): '' where this computer plays nothing to one
  QA.playbackNow = (S0) => {
    const d = S0.dac, st = dacState(), itself = d.source === 'Test files' && d.player !== 'I play them' && (st.computerPlays === 'device' || st.computerPlays === 'failed');
    if (d.source !== 'Audio device' && !itself) return '';
    const dev = (st.devices || []).find((x) => x.id === d.device);
    return st.computerPlays === 'failed' ? 'Can’t be reached' : dev ? deviceWords(dev) : d.device ? 'Not attached' : 'None';
  };
  // This DAC's output at full scale as its last check found it: from the gain it measured, else from L1 and L2
  // [design 9.1]
  const lastFullScale = () => { const st = dacState(); return QA.dacFullScale(st.gainDbVfs, st.l1Dbfs, st.l2V); };
  // The level asked for, in volts and dBu at this DAC's output where its last check measured the gain [design 12.7]
  const NO_GAIN = 'No voltage until the DAC check has measured the gain';
  const levelWords = (dbfs) => {
    const fs = lastFullScale();
    if (!isFinite(dbfs)) return { bad: 'Type a level in dBFS.' };
    if (S.dac.format === 'DSD') return {};                    // (read against 0 dB SA-CD: the topic says so)
    if (!fs) return { fact: NO_GAIN };
    const v = fs.v * Math.pow(10, dbfs / 20);
    return { fact: QA.si(v, 'V') + ' RMS (' + QA.dacNum(QA.dbuOf(v), 'dBu', true) + ') at the DAC output, from the last check’s ' + (fs.from === 'gain' ? 'gain' : 'maximum input level and the output there (no gain measured)') };
  };
  // Each DSD modulator profile's own figures at the DSD rate set [design 12.2, 5.5], as the app gives them (GET
  // /state's dac.profiles, from dac.dsd.profiles): its highest level and its signal to noise in 20 kHz at 0 dB SA-CD
  const profileHint = () => {
    const p = (dacState().profiles || []).find((x) => x.choice === S.dac.profile);
    if (!p) return { fact: 'No figures for this DSD rate' };
    const none = (x) => x === null || x === undefined;
    return { fact: (none(p.highestDbSacd) ? 'Highest level not measured' : 'Up to ' + QA.dacNum(p.highestDbSacd, 'dB SA-CD', true)) + ' · ' + (none(p.snrDb) ? 'SNR not measured' : QA.dacNum(p.snrDb, 'dB') + ' SNR') };
  };
  // What the person says of the DAC and the room: its input word length [AES17 3.7], the temperature [AES17 4.1] and
  // its emphasis setting [AES17 4.4], with the hints beside them [design 6.3]
  const inputBitsHint = () => {
    const d = S.dac, n = +d.inputBits;
    // (a converting player, as stated: the check's word length is the player's output, never carried to later runs)
    if (!(n > 0) && S.dac.source === 'Test files' && S.dac.player === 'I play them' && S.dac.conversion === 'Resampled or converted') {
      return { warn: 'Not entered: the files’ own word length is used. AES17 dithers its signals at the DAC’s own input word length.' };
    }
    if (!(n > 0)) return { warn: 'Not entered: the word length the DAC check finds is used. AES17 dithers its signals at the DAC’s own input word length.' };
    // a stated length over the stream's can't be carried: dithered at the stream's, and the results say so
    // [AES17 5.1.3; design errata E8] (app/dacsource.py _word, INPUT_WORD_OVER_WORDS)
    if (n > +d.bits) return { warn: 'AES17 dithers its signals at the DAC’s own word length, but ' + n + ' bits don’t fit in the ' + d.bits + '-bit stream: they are dithered at the stream’s ' + d.bits + ' bits, and the results state the departure.' };
    return { fact: 'Dithered at the DAC’s own ' + n + ' bits' + (n !== +d.bits ? ', not at the ' + d.bits + ' bits played' : '') };
  };
  // the filter, mode and firmware an earlier version kept in one field (dac.shows), where the three fields hold nothing
  const oneField = (d) => (String(d.shows || '').trim() ? `<div class="row one-field"><div class="hint fact typed">${esc('Entered earlier in one field: “' + String(d.shows) + '”')}</div>`
    + `<button type="button" class="linkish" data-act="dac-shows-clear" title="Empty the one field of earlier versions: the three above are what the DAC shows">Clear</button></div>` : '');
  const emphasisHint = () => { const e = String(S.dac.emphasis || 'Not stated'); return e === 'Not stated' || /\(supplementary\)$/.test(e) ? { warn: SHEET_EMPHASIS[e] } : {}; };
  // The room's temperature, typed in °C or °F (the owner, 17 December 2026): the unit chosen for one entry; a value typed
  // in °F is read in °F, turned into °C to a tenth (main.js) and is °C from then on (dac.temperatureC): the box shows
  // the stored value in °C, never in °F, and goes back to °C after an entry
  QA.tempUnit = () => (QA.S.ui.tempUnit === 'F' ? 'F' : 'C');
  QA.fToC = (f) => Math.round((f - 32) * 5 / 9 * 10) / 10;
  const temperatureHint = () => {
    const t = +S.dac.temperatureC, F = QA.tempUnit() === 'F';
    // (typed in °F: what the box takes, and what is stored now)
    const box = F ? 'Enter 32.1 to 140 °F · ' + QA.sig(t) + ' °C saved' : '';
    if (!(t > 0)) return { warn: (F ? 'AES17 measures at 23 ± 5 °C (64.4 to 82.4 °F)' : 'AES17 measures at 23 ± 5 °C') + ' unless the maker says otherwise.' + (F ? ' Type 32.1 to 140 °F.' : '') };
    // [AES17 4.1]: the maker may give other conditions, which then stand instead
    return t < 18 || t > 28 ? { fact: box, warn: QA.sig(t) + ' °C is outside AES17’s 23 ± 5 °C: a departure, unless the maker specifies other conditions (say so under DUT filter, mode and firmware).' } : { fact: ['Within AES17’s 23 ± 5 °C', box] };
  };
  const warmupHint = () => (+S.dac.warmupMin > 0 ? { fact: QA.sig(+S.dac.warmupMin) + ' min, as entered: the program does not time it. AES17 asks for the maker’s warm-up, or 5 minutes when none is given.' } : { warn: 'AES17 asks for the maker’s warm-up, or 5 minutes when none is given.' });
  // the room temperature's box with its unit choice at its right end (°C / °F): the same setting wherever it is drawn;
  // after an entry in °F, one line says what was done ("72 °F entered · 22.2 °C saved")
  const temperatureRow = () => {
    // (fix 2, item 5: "72 °F entered: 22.2 °C" goes whenever the stored temperature is changed by any other way)
    if (QA.S.ui.tempSaid && !(+S.dac.temperatureC === QA.S.ui.tempSaidC)) { delete QA.S.ui.tempSaid; delete QA.S.ui.tempSaidC; }
    const F = QA.tempUnit() === 'F', h = temperatureHint();
    if (QA.S.ui.tempSaid && !F) h.fact = [QA.S.ui.tempSaid.replace(': ', ' · ') + ' saved'].concat(h.fact || []);
    // (the person's °F text, until the app has taken the write, or a newer change of the temperature, a reset among them, takes its place)
    const pend = QA.S.ui.tempPending && QA.S.ui.tempPending.rev === QA.revOf('dac.temperatureC') ? QA.S.ui.tempPending : null;
    const html = F ? R.inp('dac', 'temperatureC', 'Room temperature', '°F', 'dac_temperature', h, () => (pend ? pend.raw : ''))
      : R.inp('dac', 'temperatureC', 'Room temperature', '°C', 'dac_temperature', h);
    const pick = `<div class="segs temp-unit" role="${idPre === 'hk-' ? 'group' : 'radiogroup'}" aria-label="Room temperature typed in °C or °F" aria-describedby="${under('dac', 'temperatureC', h).ids.join(' ')}">${['C', 'F'].map((u) => `<button type="button" data-act="temp-unit" data-u="${u}" role="radio" aria-checked="${QA.tempUnit() === u}" class="${QA.tempUnit() === u ? 'on' : ''}" title="Type the temperature in °${u}">°${u}</button>`).join('')}</div>`;
    // (its field holds the choice of unit too: a little more room, fit 2)
    // (°F typed is turned into °C on entry: the field says so, data-fahrenheit; the choice inside the field, at its end)
    return html.replace(' data-fit="1"', ' data-fit="2"').replace('<input data-set="dac.temperatureC"', '<input data-set="dac.temperatureC"' + (F ? ' data-fahrenheit="1"' + (/placeholder=/.test(html) ? '' : ' placeholder="type °F"') : ''))
      .replace(/(<input data-set="dac\.temperatureC"[^>]*? value=")("[^>]*>)/, (all, a, b) => (F && pend && !QA.S.ui.fieldErr['dac.temperatureC'] ? a + QA.esc(pend.raw) + b : all))
      .replace(/(<input data-set="dac\.temperatureC"[^>]*>(?:<span[^>]*>[^<]*<\/span>)?)(<\/div>)/, '$1' + pick + '$2');
  };
  // The test conditions whose absence adds a departure from AES17 to the results (dac/meas/aes17.py: the DAC's supply
  // [AES17 4.2], its warm-up [4.5], the room's temperature [4.1], its emphasis setting [4.4]), in that order:
  // {key, name, entered, value (as entered, in words)}
  QA.condList = (S0) => {
    const d = ((S0 || QA.settings()) || {}).dac || {};
    const t = +d.temperatureC, w = +d.warmupMin, sup = String(d.supply || '').trim(), em = String(d.emphasis || 'Not stated');
    return [{ key: 'supply', name: 'DUT power supply', entered: !!sup, value: sup },
      { key: 'warmupMin', name: 'Warm-up time', entered: w > 0, value: w > 0 ? QA.sig(w) + ' min' : '' },
      { key: 'temperatureC', name: 'Room temperature', entered: t > 0, value: t > 0 ? QA.sig(t) + ' °C' : '' },
      { key: 'emphasis', name: 'DUT de-emphasis', entered: em !== 'Not stated', value: em !== 'Not stated' ? QA.termChoice('dac', 'emphasis', em) : '' }];
  };
  // The hookup sheet's part "Test conditions" (the owner, 17 December 2026): each condition entered as its value with
  // Change beside it, each other one (or one being changed: `open`) as the DAC page's own box, the same setting. It
  // gates nothing: no tick, and the sheet's confirm, depend on it
  // (keys: only those conditions, where given: a DAC sequence's warm-up asked beside its Done tick)
  QA.condRows = (open, keys) => {
    const was = [page, S, cr, chg, idPre];
    page = 'dac'; S = QA.settings(); cr = null; chg = null; idPre = 'hk-';      // (ids of their own: the sheet may lie over the DAC page)
    try {
      return QA.condList(S).filter((c) => !keys || keys.indexOf(c.key) >= 0).map((c) => {
        if (c.entered && !(open || {})[c.key]) return `<div class="row cond-line" data-cond="${c.key}"><span class="cond-name">${esc(c.name)}</span> <span class="cond-value">${esc(c.value)}</span> <button type="button" class="linkish" data-act="cond-change" data-k="${c.key}" title="Change the ${esc(c.name.toLowerCase())} entered">Change</button></div>`;
        const box = c.key === 'supply' ? R.inp('dac', 'supply', 'DUT power supply', '', 'dac_power')
          : c.key === 'warmupMin' ? R.inp('dac', 'warmupMin', 'Warm-up time', 'min', 'dac_warmup', warmupHint())
            : c.key === 'temperatureC' ? temperatureRow()
              : R.pick('dac', 'emphasis', 'DUT de-emphasis', choicesOf('dac', 'emphasis'), 'dac_emphasis', emphasisHint());
        return `<div class="cond-box" data-cond="${c.key}">${box}</div>`;
      }).join('');
    } finally { [page, S, cr, chg, idPre] = was; }
  };
  // The Low-level signals page: the offsets of the tone on an offset [design 10.2 X8] and the low tone's frequency
  // [design 10.2 X6], each shown
  // when the measurement chosen plays it (app/settings.py: the fields' `relevant`)
  const OFFSETS = [0.5, 0.25, 0.125];                                // lowlevel.offsetPlan's default: 1/2, 1/4 and 1/8 of full scale [design errata, "The tone on an offset"]
  // On a page, the offsets that the next run plays and their volts are the program's planner's (GET /state's dac.plan, app/dacsource.py
  // _offsets_planned), never worked out here. The sequence editor has no plan. Up to this size it gives the volts of the offset entered,
  // and past it, where the run may lower the offset, the most that it can come to
  const OFFSET_FITS = 0.74;
  // The offset entered as rounded to a whole LSB, at the word length that takes it furthest from zero: the run plays that or less. Dithered,
  // the word may be any from 4 bits on (the one entered, or the one that the DAC check finds: app/dacsource.py _word), else the stream's
  const offsetMost = (x) => {
    const d = S.dac, n = +d.inputBits, from = d.dither !== 'Triangular' ? 16 : n >= 4 ? Math.min(n, 16) : 4;
    let most = 0;
    for (let bits = from; bits <= 24; bits += 1) { const fs = Math.pow(2, bits - 1); most = Math.max(most, QA.evenRound(Math.abs(x) * fs) / fs); }
    return Math.sign(x) * most;
  };
  // the offset played, in the field's unit, with as many digits as it takes to differ from the one entered
  const offsetWords = (o) => { let n = 4; while (n < 9 && Math.abs(+o.played.toPrecision(n)) >= Math.abs(o.asked)) n += 1; return QA.sig(o.played, n) + ' of full scale'; };
  const OFFSET_DC = 'A DC-coupled DAC passes the offset to its output. Check that the connected equipment can accept DC.';
  const NO_VOLTS = 'Voltage not known until the DAC check measures the maximum input and output levels, or Rated full-scale output is entered on the DAC page.';
  // The volts of a step's offsets, as the run works them out (app/dacsource.py full_scale_volts: the last check's maximum input level and the
  // output there, else the maker's figure; full scale's DC is a full-scale sine's peak [AES17 3.12.1])
  const stepOffsets = (list) => {
    const st = dacState(), fs = QA.dacFullScale(null, st.l1Dbfs, st.l2V) || (+S.dac.fullScaleV > 0 ? { v: +S.dac.fullScaleV, from: 'maker' } : null);
    return list.map((x) => ({ most: Math.abs(x) > OFFSET_FITS, volts: fs ? (Math.abs(x) > OFFSET_FITS ? offsetMost(x) : x) * fs.v * Math.SQRT2 : null, from: fs ? fs.from : null }));
  };
  const playsOffset = () => S.dac.format !== 'DSD' && (S.lowlevel.what === 'Tone on an offset' || S.lowlevel.what === 'All');       // (a DSD run plays none)
  const lowlevelRows = () => {
    const L = S.lowlevel, rows = [];
    if (L.what === 'Tone on an offset' || L.what === 'All') {
      // (what plays is said before it does [design errata, "The tone on an offset"]; in a line of unused settings, and with DSD, nothing is)
      const one = L.offsetPlan === 'One offset', quiet = unread || !playsOffset();
      const offs = quiet ? [] : cr ? stepOffsets(one ? [+L.offset] : OFFSETS) : (QA.dacPlan('lowlevel', S, cr) || {}).offsets || [], o = offs[0];
      const volts = !o ? '' : o.volts === null ? NO_VOLTS : (o.most ? 'At most ' : '') + offs.map((x) => QA.si(x.volts, 'V')).join(', ') + (one ? ' DC on both channels' : ' DC at the DAC output') + (o.from === 'maker' ? ', from Rated full-scale output' : ', from the last DAC check');
      const lines = (list) => ({ [cr ? 'fact' : 'plan']: list });
      rows.push(R.pick('lowlevel', 'offsetPlan', 'DC offset mode', choicesOf('lowlevel', 'offsetPlan').map((v) => ({ v, label: v === 'One offset' ? v : '½, ¼ and ⅛ of full scale', tip: v })), 'lowlevel_offsets',
        quiet ? {} : Object.assign(lines(one ? '' : volts), { warn: OFFSET_DC })));
      if (one) rows.push(R.inp('lowlevel', 'offset', 'DC offset', 'of full scale', 'lowlevel_offsets', lines([volts, o && o.lowered ? 'Lowered to ' + offsetWords(o) + ' to leave room for the tone' : ''])));
    }
    if (L.what === 'Low-level tone' || L.what === 'All') {
      rows.push(R.pick('lowlevel', 'toneAt', 'Low-level tone frequency', choicesOf('lowlevel', 'toneAt').map((v) => ({ v, label: v === '1 kHz' ? v : 'Near 1 kHz (clear of mains and USB lines)', tip: v })), 'lowlevel_tone_at'));
    }
    return rows;
  };
  // The format: PCM's rate, word length, dither and digital zero; DSD's rate, carriage and modulator only for DSD
  // [design 12.2]; digital zero as dither alone [AES17 3.14], or all-zero codes too [design Decision 17]
  const formatRows = () => {
    // a device's rates and DoP bound the choices on the audio-device route alone: test files go to whatever plays them
    // [design 4.3]
    const d = S.dac, dev = d.source === 'Audio device' ? QA.dacDevice(S) : null, dsd = d.format === 'DSD';
    const offers = (r) => !dev || (dev.rates || []).indexOf(+r) >= 0;
    const rows = [R.pick('dac', 'format', 'Format', ['PCM', 'DSD'], 'dac_format', dsd && dev && !dev.dop ? { warn: 'DSD isn’t sent to this device. Use File playback.' } : {})];
    if (!dsd) {
      rows.push(R.pick('dac', 'rate', 'PCM sample rate', choicesOf('dac', 'rate').map((r) => ({ v: r, label: kHz(+r) + (offers(r) ? '' : ' (not offered by ' + dev.name + ')'), disabled: !offers(r) })), 'dac_rate',
        offers(d.rate) ? {} : { warn: dev.name + ' doesn’t list ' + kHz(+d.rate) + '.' }),
      R.pick('dac', 'bits', 'Word length', choicesOf('dac', 'bits').map((b) => ({ v: b, label: b + ' bits' })), 'dac_bits'),
      R.inp('dac', 'inputBits', 'DUT input word length', 'bits', 'dac_input_bits', inputBitsHint()),
      R.pick('dac', 'dither', 'Dither', ['Triangular', 'Off'], 'dac_dither', d.dither === 'Off' ? { warn: 'Undithered codes: the quantiser’s error stays tied to the signal. Signals that need dither keep it.' } : {}),
      R.pick('dac', 'zero', 'Digital zero', choicesOf('dac', 'zero'), 'dac_zero'));
    } else {
      const dop = (r) => +r / 16;                    // DoP carries 16 one-bit samples of a channel in each 24-bit PCM frame [DoP 1.1 §2]
      // test files are written at every rate, and their player decides how they are sent; DSD1024 is never sent as DoP
      // by the program, whatever the device lists
      const files = d.source === 'Test files', tooFast = (r) => !files && dop(r) > QA.DOP_MOST_HZ;
      const dopOk = (r) => !tooFast(r) && (!dev || (!!dev.dop && (dev.rates || []).indexOf(dop(r)) >= 0));
      rows.push(R.pick('dac', 'dsdRate', 'DSD rate', choicesOf('dac', 'dsdRate').map((r) => ({ v: r, label: QA.dsdName(+r) + ' · ' + String(+(r / 1e6).toFixed(4)) + ' MHz' + (dopOk(r) ? '' : tooFast(r) ? ' (File playback only)' : ' (not offered)'), disabled: !dopOk(r) })), 'dac_dsd_rate',
        // (the PCM rate that carries it is one that the device does not list: the run would be refused)
        { fact: files ? 'The player decides how the DSD reaches the DAC' : tooFast(d.dsdRate) ? '' : 'Sent as PCM frames at ' + kHz(dop(d.dsdRate)),
          warn: tooFast(d.dsdRate) ? QA.dsdName(+d.dsdRate).split(' ')[0] + ' isn’t sent over DoP. Use File playback.'
            : dev && dev.dop && !dopOk(d.dsdRate) ? dev.name + ' doesn’t list ' + kHz(dop(d.dsdRate)) + ', the PCM rate that carries ' + QA.dsdName(+d.dsdRate) + '.' : '' }),
      ...(files ? [] : [R.pick('dac', 'transport', 'DSD transport', choicesOf('dac', 'transport'), 'dac_transport')]),      // (else the files' player chooses it)
      ...(page === 'dac' && d.source !== 'Test files' ? [] : [R.pick('dac', 'dsdFile', 'DSD file format', choicesOf('dac', 'dsdFile'), 'dac_dsd_file')]),
      R.pick('dac', 'profile', 'DSD modulator', choicesOf('dac', 'profile'), 'dac_profile', profileHint()),
      R.pick('dac', 'modDither', 'Modulator dither', choicesOf('dac', 'modDither'), 'dac_profile'));
    }
    const lw = levelWords(+d.level);
    rows.push(R.inp('dac', 'seed', 'Random seed', '', 'dac_seed'));
    // (the DAC check page: what the check does not read, kept, folded under one line that says so: the level the other
    // pages play outside the AES17 set, and DSD's file kind off the test-file route)
    // (in the Sequence editor a step that runs with a DAC also shows its measurement's Generator level, in dBV: a screen
    // reader tells the two fields, and their (i), apart by the unit in this one's name; what is drawn is the same)
    const level0 = R.inp('dac', 'level', 'Generator level', 'dBFS', 'dac_level', lw, null, cr ? 'Generator level, dBFS' : '');
    const level = cr ? level0.replace('aria-label="About generator level"', 'aria-label="About generator level, dBFS"') : level0;
    // (0.50.0) the three tones the Intermodulation set's Three-tone plays: a DAC run's setting, so it lives here, PCM only
    const THREE_SAID = { '9, 10.05 and 20 kHz': 'The default tones, from Cordell’s in-band test. Four low-frequency products are multiples of 50 Hz.',
      '8.6, 9.725 and 19.313 kHz': 'All three below 0.45 of 44.1 kHz; the low products clear of the multiples of 50 and 60 Hz.' };
    // (shown, not folded: the IMD page takes it from here)
    const three = dsd ? null : R.pick('dac', 'threeTones', 'Three-tone frequencies', choicesOf('dac', 'threeTones').map((v) => ({ v, label: v, tip: THREE_SAID[v] || v })), 'dac_three_tones',
      // (the first choice's low products stand beside the hum of 50 Hz mains)
      { [String(d.threeTones).indexOf('9, ') === 0 && S.noise && +S.noise.mains === 50 ? 'warn' : 'fact']: (THREE_SAID[d.threeTones] ? THREE_SAID[d.threeTones] + ' ' : '') + 'Played last on the IMD page, their peaks meeting at −1 dBFS.' });
    const unread = page === 'dac' ? [level].concat(dsd && d.source !== 'Test files' ? [R.pick('dac', 'dsdFile', 'DSD file format', choicesOf('dac', 'dsdFile'), 'dac_dsd_file')] : []) : [];
    const inIds = [];
    if (chg) unread.join('').replace(/ data-chg="([^"]+)"/g, (a, id) => { if (inIds.indexOf(id) < 0) inIds.push(id); chg.folded[id] = 1; return a; });
    if (unread.length) rows.push(`<details class="row-unused"${QA.foldAttrs('row-unused:' + page)}><summary>Not used by the DAC check: ${unread.length > 1 ? 'Generator level; DSD file format' : 'Generator level'}${inIds.length ? ' ' + foldCount(inIds, 'under it') : ''}</summary>${unread.join('')}</details>`);
    else rows.push(level);
    if (three) rows.push(three);
    return rows;
  };
  // How it is captured and read: the capture rate (384 kHz greyed out until the app allows it
  // [design 12.8; design Decision 11]), the reading's length, the band's top, and the analysis settings every digital
  // run is read with
  const captureRows = (withChecks) => {
    const d = S.dac, c384 = QA.c384State(), can384 = !!c384.available;
    // 384 kHz offered once this analyzer's own 384 kHz check has passed; greyed out, saying which case, until then
    const capOpts = choicesOf('dac', 'capture').map((r) => (+r === 384000 && !can384 ? { v: r, label: kHz(+r), off: QA.reDay(c384.words) + ': see the Analyzer page’s 384 kHz check.' } : { v: r, label: kHz(+r) }));
    const reach = 0.45 * (+d.capture || 192000);
    const rows = [R.pick('dac', 'capture', 'Analyzer sample rate', capOpts, 'dac_capture', { fact: 'Reads up to ' + kHz(reach) }),
      R.inp('dac', 'acquisitionS', 'Acquisition length', 's', 'dac_read'),
      ...(d.source === 'Audio device' || (d.source === 'Test files' && d.format !== 'DSD' && d.player !== 'I play them') ? [R.inp('dac', 'settleS', 'Settling time', 's', 'dac_settle', +d.settleS > 0 ? {} : { warn: 'Off: an acquisition may start while the input still settles.' })] : []),
      R.inp('dac', 'bandEdge', 'Upper band-edge frequency', 'Hz', 'dac_band_edge', { fact: 'Up to ' + kHz(reach) + ' at this sample rate' })];
    if (withChecks) rows.push(R.pick('dac', 'checks', 'Signal path checks', choicesOf('dac', 'checks'), 'dac_checks'));
    return rows;
  };
  const analysisRows = () => [R.pick('dac', 'notchQ', 'Notch Q', choicesOf('dac', 'notchQ').map((q) => ({ v: q, label: String(q) })), 'dac_notch'),
    R.inp('dac', 'gateExcessNs', 'Clock wander limit', 'ns', 'dac_gate'), R.inp('dac', 'gateMarginDb', 'Clock error margin', 'dB', 'dac_gate')];
  // The levels of a stepped sweep that a DAC plays: in the Sweep card of the frequency sweep, and under Format on the level sweep,
  // whose DAC run reads nothing else of its page
  const dacLevels = () => R.txt('Levels', 'Set by this test, from the maximum input level', 'var(--text-2)', 'stepped');
  // The compact form a DAC-capable page shows: the format in a line, set on the DAC page
  const NO_DSD = 'This page has no DSD form: choose PCM on the DAC page to run it.';
  const noDsdForm = (pg) => S.dac.format === 'DSD' && (pg === 'nmod' || pg === 'jtest' || pg === 'impulse');   // (app/dacsource.py refuses DSD on these)
  const toDacPage = () => `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Format and level on the DAC page', 'nav', 'data-page="dac" title="Opens the DAC page, where you set the format, level and acquisition and enter the DAC’s data."')}</div></div>`;
  const formatLine = (pg) => {
    const d = S.dac;
    return [R.txt('Format', QA.dacFormat(d), 'var(--text-2)', 'dac_format',
      noDsdForm(pg) ? { warn: NO_DSD }
        : S.dac.format === 'DSD' && (pg === 'oob' || pg === 'lowlevel') ? { fact: 'A DSD run plays a set of its own here: it reads nothing from this page, its format and level from the DAC page.' }
        // (0.50.0: Three-tone is made for PCM test files; the DSD set reads its two pairs by a procedure of its own)
        : S.dac.format === 'DSD' && pg === 'imd' ? { fact: 'A DSD run plays AES17’s two pairs alone, at −1 dB SA-CD; the other pairs, the multitone and Three-tone are PCM only. It takes its format from the DAC page and nothing from this page.' }
        // (A5: one sentence form on every page: which of this page's settings a DAC run takes)
        : { fact: OWN_READS[pg] ? 'Uses ' + (typeof OWN_READS[pg] === 'function' ? OWN_READS[pg]() : OWN_READS[pg]) + ' from this page. All other settings come from the DAC page.' : 'Takes all its settings from the DAC page' }), pg === 'tvl' ? dacLevels() : '', toDacPage()];
  };
  const signalPanel = (pg) => {
    const dig = QA.isDigital(S);
    // (no badge: the panel's own rows say a DAC is the source, D 0.39.0)
    // (a page that does not run as it is says so with the card folded too, and offers the way to the setting that decides it)
    return panel('Signal source', 'dac_source', sourceRows(pg).concat(dig && pg !== 'dac' ? formatLine(pg) : []), null, dig && noDsdForm(pg) ? [`<div class="row">${partOf('warn', NO_DSD)}</div>`, toDacPage()] : []);
  };
  // the DAC page: everything of the dac group
  const dacPanels = () => {
    const d = S.dac;
    const last = lastFullScale();
    // (worked out where the check measured no gain: from the maximum input level and the output there, so not said as measured)
    const fsHint = { fact: last ? (last.from === 'gain' ? 'Measured ' + QA.si(last.v, 'V') + ' in the last check' : 'Calculated as ' + QA.si(last.v, 'V') + ' from the maximum input and output levels of the last check') : '', warn: +d.fullScaleV > 0 ? '' : 'Not entered: the level check rests on what it measures alone.' };
    return [signalPanel('dac'),
      panel('Format', 'dac_format', formatRows()),
      panel('Acquisition', 'dac_capture', captureRows(true)),
      panel('Analysis', 'dac_notch', analysisRows()),
      panel('DUT specifications', 'dac_full_scale', [R.inp('dac', 'fullScaleV', 'Rated full-scale output', 'V', 'dac_full_scale', fsHint),
        R.pick('dac', 'output', 'DUT output configuration', choicesOf('dac', 'output'), 'dac_output'),
        R.pick('dac', 'control', 'DUT volume control', choicesOf('dac', 'control'), 'dac_control', d.control === 'No volume control' ? {} : { warn: 'Set to 0 dB for the session, and put back afterwards.' }),
        R.pick('dac', 'emphasis', 'DUT de-emphasis', choicesOf('dac', 'emphasis'), 'dac_emphasis', emphasisHint())]),
      panel('DUT display', 'dac_answers', [R.inp('dac', 'shownRate', 'DUT sample rate', '', 'dac_answers'),
        R.pick('dac', 'shownFormat', 'DUT audio format', choicesOf('dac', 'shownFormat'), 'dac_answers'),
        R.inp('dac', 'shownFilter', 'DUT filter', '', 'dac_shows'), R.inp('dac', 'shownMode', 'DUT mode', '', 'dac_shows'),
        // (a project of an earlier version keeps its filter, mode and firmware in one field: shown under the three whenever
        // it holds text, as typed (never put through the window's figure rules), with Clear to empty it: the person's act)
        R.inp('dac', 'shownFirmware', 'DUT firmware', '', 'dac_shows') + oneField(d),
        R.inp('dac', 'volume', 'DUT volume setting', '', 'dac_answers')]),
      panel('Test conditions', 'dac_power', [R.inp('dac', 'supply', 'DUT power supply', '', 'dac_power'), R.inp('dac', 'mainsV', 'Mains voltage', 'V', 'dac_power'),
        R.pick('dac', 'computer', 'Computer earthing', choicesOf('dac', 'computer'), 'dac_power'), R.inp('dac', 'warmupMin', 'Warm-up time', 'min', 'dac_warmup', warmupHint()),
        temperatureRow()]),
      panel('Sequence formats', 'dac_formats', [R.inp('dac', 'formats', 'Sequence formats', '', 'dac_formats')])];
  };
  // the four other pages only a DAC plays: what each measures
  const whatPanel = (pg) => panel('Test', pg + '_what', [R.pick(pg, 'what', 'Test', choicesOf(pg, 'what').map((v) => ({ v, label: QA.choiceWord(v) })), pg + '_what')]);

  // -- the pages ------------------------------------------------------------------------------------------------------------
  const pages = {
    dac() { return dacPanels(); },
    nmod() { return [signalPanel('nmod'), whatPanel('nmod')]; },
    oob() { return [signalPanel('oob'), whatPanel('oob')]; },
    lowlevel() {
      const more = lowlevelRows();
      const w = S.lowlevel.what, title = w === 'All' ? ['Offsets and the tone', 'lowlevel_offsets'] : w === 'Low-level tone' ? ['Tone frequency', 'lowlevel_tone_at'] : ['Offsets', 'lowlevel_offsets'];
      // (folded, the card keeps its warning of the DC in view)
      return [signalPanel('lowlevel'), whatPanel('lowlevel')].concat(more.length ? [panel(title[0], title[1], more, null, playsOffset() && !unread ? [`<div class="row">${partOf('warn', OFFSET_DC)}</div>`] : [])] : []);
    },
    jtest() {
      // the word played is never longer than the stream's (app/dacsource.py _jtest_plans) [design 5.3, 10.2 X14]
      const asked = +S.jtest.bits, stream = +S.dac.bits, cut = S.dac.format !== 'DSD' && stream < asked;
      return [signalPanel('jtest'), panel('Test', 'jtest_bits', [R.pick('jtest', 'bits', 'Word length', choicesOf('jtest', 'bits').map((b) => ({ v: b, label: b + ' bits' })), 'jtest_bits',
        cut ? { warn: asked + ' bits asked on a ' + stream + '-bit stream: the ' + stream + '-bit form is played, an adaptation of the 24-bit test, noted with the result.' }
          : asked === 24 ? { fact: 'The J-test as defined: 24 bits.' } : { warn: 'Made at 16 bits: an adaptation of the 24-bit test, noted with the result.' })])];
    },
    impulse() {
      const I = S.impulse, p = QA.dacPlan('impulse', S, cr) || {};
      return [signalPanel('impulse'),
        panel('Test signal', 'impulse_signal', [
          R.inp('impulse', 'window', 'Time window', 's', 'impulse_window'),
          R.inp('impulse', 'start', 'Start frequency', 'Hz', 'impulse_start'),
          R.inp('impulse', 'length', 'Sweep length', 's', 'impulse_length', p.refused ? {} : { fact: (+I.length > 0 ? '' : 'Automatic' + (p.sweepS ? ': ' + QA.secs(p.sweepS) : '')) + (p.fileS ? (+I.length > 0 ? '' : ' · ') + 'Test file: ' + QA.secs(p.fileS) : '') }),
          R.pick('impulse', 'sweeps', 'Sweep averages', choicesOf('impulse', 'sweeps'), 'impulse_sweeps', p.tooLong ? { bad: p.tooLong } : p.mostSweeps ? { fact: (p.mostSweeps > 1 ? 'Up to ' + p.mostSweeps + ' sweeps fit' : 'Only 1 sweep fits') + ' in one recording at ' + QA.hzShort(p.captureHz) } : {}),
          R.pick('impulse', 'direction', 'Sweep direction', choicesOf('impulse', 'direction'), 'impulse_direction', p.secondEchoS ? { fact: 'Second harmonic’s echo: ' + QA.secs(p.secondEchoS) + (I.direction === 'Down' ? ' after' : ' before') + ' the peak' } : {}),
          R.inp('impulse', 'level', 'DAC peak level', 'dBFS', 'impulse_level', p.refused ? { bad: p.refused } : {})]),
        panel('Analysis', 'impulse_levels', [R.inp('impulse', 'levels', 'Ringing levels', 'dB', 'impulse_levels', QA.parseList(I.levels) ? {} : { bad: NOT_A_NUMBER })])];
    },
    thd(c) {
      const T = S.thd, lv = T.level, lh = c.levelHint(lv);
      const nfft = T.fft, f = T.freq;
      const fr = T.round === 'On' ? QA.binCentred(f, c.rate, nfft) : f;      // as acquire plays it: off a short-period bin too
      // the band's top as the engine reads it (band_of: cut at 0.45 of the rate), and how far THD counts by its rule
      const bandWant = T.band === 'Custom' ? +T.hi : { '22-22k': 22000, '10-24k': 24000, '20-30k': 30000, '20-80k': 80000 }[T.band] || 20000;
      const bandTop = Math.min(bandWant, 0.45 * c.rate);
      const hTop = QA.harmTopOf(T.harm, bandTop, c.rate, fr);
      const hStop = T.harm === 'Band' ? 'the band’s top (' + QA.hzShort(bandTop) + ')' : 'what the analyzer captures at this rate (' + QA.hzShort(0.45 * c.rate) + ')';
      const hText = (top) => (top > 2 ? 'H2 to H' + top : top === 2 ? 'H2 only' : 'nothing: H2 is above ' + hStop);
      const listen = T.wave !== 'Sine';
      const gen = [R.pick('thd', 'wave', 'Generator signal', [{ v: 'Sine', label: 'Sine' }, { v: 'Off: listen only', label: 'Off (listen only)' }], 'gen_signal')];
      if (!listen) {
        gen.push(R.inp('thd', 'freq', 'Generator frequency', 'Hz', 'gen_freq', { fact: 'Plays ' + (T.round === 'On' ? fr.toFixed(fr < 100 ? 3 : 2) : f) + ' Hz' + (hTop >= 2 ? ' · THD counts ' + hText(hTop) : ''), warn: hTop < 2 ? 'THD counts ' + hText(hTop) + '.' : '' }),
          R.pick('thd', 'round', 'Round to FFT bin', ['On', 'Off'], 'gen_round', T.round === 'On' ? {} : { warn: 'Exactly as typed: the window has to hide the leakage, and Rectangular can’t.' }),
          ...c.driveRows('thd'));
        if (!QA.drive('thd')) gen.push(R.inp('thd', 'level', 'Generator level', 'dBV', 'gen_level', lh, (v) => m(v, 1)));
      }
      const dThd = QA.drive('thd');
      const fund = T.fund;
      const res = results;
      const f0 = res && res.tone ? res.tone.hz : null;
      const fundHint = !res || fund === 'Typed' ? {} : fund === 'Generator' ? (f0 ? { fact: QA.hz(f0) + ' in this run' } : {})
        : res.noSignal ? { warn: 'Whatever is largest in the band: nothing stood clear of the noise.' } : { fact: QA.hz(res.fundamentalHz) + ' in this run' };
      const topHere = QA.harmTopOf(T.harm, bandTop, c.rate, f0 || fr);
      // a run whose input clipped gives no figure of the device's to quote (its THD+N and level are the analyzer's clipping)
      const unclipped = res && res.channels && res.overloaded !== true;
      const ex = unclipped ? res.channels.L.thdn : null;
      const lvL = unclipped ? res.channels.L.level : null;
      const unitsHint = T.units !== 'dBr' ? c.unitsHint('thd') : T.dbrRef === 'Typed' ? { fact: '0 dBr is ' + m(T.dbrVal, 1) + ' dBV' } : lvL !== null ? { fact: '0 dBr is ' + m(lvL, 3) + ' dBV, the left channel’s level' } : {};
      const xt = c.w.outs.length === 2 && !listen;
      return [
        panel('Generator', 'generator', gen.concat(listen ? [] : c.outRows(dThd ? NaN : lv))),
        c.inputPanel('thd', listen ? null : c.driveSig('thd', lv), listen ? 'said' : ''),
        c.bandPanel('thd'),
        // (a DAC run reads its readings as the DAC page sets them, each a set length: its spectrum for display alone takes
        // this page's FFT size and window, so the rest of the panel is not shown there)
        panel('Analysis', 'analysis', digShown('thd', ['fft', 'win'], [R.pick('thd', 'fft', 'FFT size', c.fftOpts([1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576], QA.isDigital(S)), 'fft'),
          ...(listen ? [R.pick('thd', 'fit', 'Resample to FFT bin', [{ v: 'Resample', label: 'On' }, { v: 'Window', label: 'Off' }], 'fit_resample')] : []),
          c.winRow('thd', listen && T.fit !== 'Window' && T.win === 'Rectangle' ? { warn: c.NO_WINDOW } : {}),
          R.pick('thd', 'avg', 'Averages', c.avgOpts('thd'), 'avg', c.avgHint('thd')), c.liveRow('thd')]
          .concat(T.view === 'Spectrogram' ? [c.sgFrameRow('thd')] : [])
          .concat(T.avg > 1 ? [R.pick('thd', 'avgType', 'Averaging type', ['Power', 'Synchronous', 'Exponential'], 'avg', T.avgType === 'Synchronous' ? c.syncHint() : {})] : [],
            [R.pick('thd', 'fund', 'Fundamental', ['Generator', 'Strongest peak', 'Typed'], 'fund', fundHint)],
            fund === 'Typed' ? [R.inp('thd', 'fundHz', 'Fundamental frequency', 'Hz', 'fund')] : [],
            [R.inp('thd', 'hFrom', 'Harmonic group minimum order', '', 'harm_groups'), R.inp('thd', 'hTo', 'Harmonic group maximum order', '', 'harm_groups', { fact: 'The group card sums H' + T.hFrom + ' to H' + T.hTo }),
          R.pick('thd', 'harm', 'Maximum harmonic order', [{ v: 'Band', label: 'All in band', tip: 'Every harmonic below the top of the band' }, { v: 'H5', label: 'H2 – H5' }, { v: 'H10', label: 'H2 – H10' }], 'harm', topHere >= 2 ? { fact: 'Counts ' + hText(topHere) }
            : { warn: T.harm === 'Band' ? 'Every harmonic below the top of the band: ' + hText(topHere) + ' here.' : 'To ' + T.harm + ' (here nothing: H2 is above ' + hStop + ')' + (T.harm === 'H5' ? ', as some datasheets do, wherever they fall.' : ', as far as the analyzer captures, whatever the band.') }),
              R.pick('thd', 'thdUnit', 'Distortion unit', ['dB', '%'], 'thdunit', ex === null ? {} : { fact: m(ex, 1) + ' dB is ' + QA.pct(ex) }),
              R.pick('thd', 'xtalk', 'Crosstalk', ['On', 'Off'], 'thd_xtalk', !xt ? { warn: 'Measured when both channels play.' } : T.xtalk === 'On' ? { fact: 'Adds two acquisitions' } : {}),
              R.pick('thd', 'snr', 'SNR method', [{ v: 'Spectrum', label: 'From the spectrum' }, { v: 'Measured', label: 'Generator off' }], 'snr_measured', T.snr === 'Measured' ? { fact: 'Two extra acquisitions per run: the generator off (noise, SNR, input noise) and the tone 60 dB down (dynamic range). Not in continuous mode.' } : {})]))),
        // (a DAC run's tone is drawn in dBFS, one pane, no waveform: its markers and its frequency axis alone are read)
        panel('Display', 'display', digShown('thd', ['markers', 'fscale'], [R.pick('thd', 'units', 'Level unit', ['dBV', 'dBu', 'V', 'dBr', 'W'], 'units', unitsHint),
          ...(T.view === 'Bands' ? [R.pick('thd', 'rta', 'Octave resolution', [{ v: '1', label: '1' }, { v: '3', label: '3' }, { v: '6', label: '6' }, { v: '12', label: '12' }], 'rta')] : [])]
          .concat(T.units === 'dBr' ? [R.pick('thd', 'dbrRef', 'dBr reference', [{ v: 'Left level', label: 'Measured IN L' }, { v: 'Typed', label: 'Typed' }], 'dbr')] : [],
            T.units === 'dBr' && T.dbrRef === 'Typed' ? [R.inp('thd', 'dbrVal', 'dBr reference level', 'dBV', 'dbr')] : [],
            [R.inp('thd', 'extGain', 'DUT gain (input-referred)', 'dB', 'extgain', egHint('Level', T.extGain, T.units === 'dBr' && T.dbrRef !== 'Typed', T.units, 'thd')),
              R.pick('thd', 'markers', 'Harmonic markers', ['On', 'Off'], 'markers'),
              ...c.scopeRows('thd'),
              ...(T.view === 'Spectrogram' ? c.sgRows('thd') : []),
              R.pick('thd', 'peak', 'Peak hold', ['Off', 'On'], 'peak_hold')]))),
        panel('LTspice', 'lt_tran', [
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Import a transient', 'lt-import', 'data-kind="tran" title="A transient analysis of a sine: the .raw file, or the waveform exported as text"')}</div></div>`]
          .concat((QA.S.server.references || []).filter((r) => r.kind === 'tran').map((r) => { const t = r.traces[0] || {}; return `<div class="row"><div class="trow2"><label class="rl" style="display: flex; gap: 6px; align-items: center"><input type="checkbox" data-act="lt-toggle" data-id="${esc(r.id)}" ${r.shown ? 'checked' : ''}> <b>${esc(r.name)}</b></label><small class="muted grow num">${esc((t.name || '') + ' · THD ' + m(t.thd, 1) + ' dB (' + QA.pct(t.thd) + ') at ' + QA.hzShort(t.f0) + ', ' + m(t.dbv, 1) + ' dBV')}</small><button type="button" class="tool" data-act="lt-delete" data-id="${esc(r.id)}" aria-label="Delete ${esc(r.name)}" title="Delete it">✕</button></div></div>`; })))];
    },
    fr(c) {
      const F = S.fr, lv = F.level, lh = c.levelHint(lv, F.method === 'Noise'), stepped = F.method === 'Stepped';
      const np = QA.stepPoints(F, 'fr').length;
      const lenOpts = [65536, 131072, 262144, 524288, 1048576].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + QA.secs(n / c.rate) }));
      const ptsOpts = [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }, { v: '12', label: '12 per octave' }];
      const rel = F.ref === 'Right input';
      const noise = F.method === 'Noise', per = F.periodic !== 'Random', nLen = per ? 2 * F.nfft * F.navg : F.nfft * (F.navg + 1) / 2;
      const emphRow = (meas, g) => R.pick(meas, 'emph', 'Generator EQ', [{ v: 'None', label: 'Flat' }, { v: 'RIAA inv', label: 'Inverse RIAA' }], 'fr_emph', c.shaped(g));
      const gen = [R.pick('fr', 'method', 'Method', [{ v: 'Chirp', label: 'Log sweep' }, { v: 'Stepped', label: 'Stepped sine' }, { v: 'Noise', label: 'Noise' }], 'fr_method',
        { fact: stepped ? (np ? np + ' tones, about ' + QA.secs(QA.stepTime(np, 32768, F.dwell)) : '') : noise ? QA.secs(nLen / c.rate) + ' of noise · same peak as a sine at the level set · RMS about 10 dB lower' : QA.secs(F.len / c.rate) + ' for the sweep' }),
        R.inp('fr', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('fr', 'stop', 'Stop frequency', 'Hz', 'fr_range'), ...c.driveRows('fr')];
      const dFr = QA.drive('fr');
      if (!dFr) gen.push(R.inp('fr', 'level', 'Generator level', 'dBV', 'gen_level', lh, (v) => m(v, 1)));
      if (!noise) gen.push(emphRow('fr', F));
      if (stepped) gen.push(R.pick('fr', 'ppo', 'Sweep points', ptsOpts, 'points', tonesFact(QA.stepPoints(F, 'fr'))), c.dwellRow('fr'));
      else if (noise) gen.push(R.pick('fr', 'noise', 'Noise colour', ['Pink', 'White'], 'fr_noise'),
        R.pick('fr', 'nfft', 'FFT size', [4096, 8192, 16384, 32768, 65536].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + m(c.rate / n, 1) + ' Hz steps' })), 'fr_noise'),
        R.pick('fr', 'periodic', 'Noise type', ['Periodic', 'Random'], 'fr_noise'),
        R.pick('fr', 'navg', 'Averages', [4, 8, 16, 32, 64, 128].map((n) => ({ v: n, label: String(n) })), 'fr_noise', { fact: QA.secs(nLen / c.rate) + ' of noise' }));
      else gen.push(R.pick('fr', 'sweeps', 'Sweep averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: v === 1 ? 'None' : String(v) })), 'fr_sweeps', F.sweeps > 1 ? { fact: 'Noise is ' + m(10 * Math.log10(F.sweeps), 0) + ' dB lower' } : {}),
        R.pick('fr', 'len', 'Sweep length', lenOpts, 'fr_len'),
        R.pick('fr', 'fade', 'Sweep fade', [{ v: 0, label: 'None' }, { v: 1, label: '1 ms' }, { v: 5, label: '5 ms' }, { v: 10, label: '10 ms' }], 'fr_fade', F.fade ? {} : { warn: 'Starts and stops abruptly: some energy splashes across the band.' }));
      return [
        panel('Generator', 'generator', gen.concat(c.outRows(dFr ? NaN : lv))),
        c.inputPanel('fr', c.driveSig('fr', lv)),
        panel('Analysis', 'fr_analysis', [R.pick('fr', 'ref', 'Reference signal', ['Generator', 'Right input'], 'fr_ref'),
          R.pick('fr', 'loop', 'Loop gain', ['Off', 'On'], 'fr_loop'),
          ...(F.loop === 'On' ? [R.pick('fr', 'loopInversion', 'Loop inversion', [{ v: 'auto', label: 'Automatic' }, { v: 'included', label: 'In the measurement' }, { v: 'excluded', label: 'Not in the measurement' }], 'fr_loop')] : []),
          R.pick('fr', 'bwRef', 'Bandwidth reference', [{ v: 'Passband median', label: 'Passband median' }, { v: '1 kHz', label: QA.hzShort(+F.normHz || 1000) }], 'fr_corners', { fact: F.bwRef === '1 kHz' ? 'Relative to the gain at ' + QA.hzShort(+F.normHz || 1000) : 'Relative to the median gain from ' + QA.hzShort((+F.normHz || 1000) / Math.sqrt(10)) + ' to ' + QA.hzShort((+F.normHz || 1000) * Math.sqrt(10)) }),
          ...(() => {
            const fc = S.frCorrection || {}, cal = fc.cal, cv = fc.curve;
            return [R.pick('fr', 'cal', 'Path calibration', ['Off', 'On'], 'fr_cal', cal ? { fact: 'Stored from ' + cal.runId + ', ' + QA.fmtDay(cal.created) + ' ' + (cal.created || '').slice(11, 16) + ', at ' + (cal.rate / 1000) + ' kHz' + (F.cal === 'On' ? ' · taken out of every response' : '') }
                : F.cal === 'On' ? { warn: 'Nothing stored yet: measure the path without the device, then store that run.' } : {}),
              `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Store this run as the calibration', 'fr-cal-store', 'title="The response shown becomes the path calibration for later measurements"' + (QA.S.server.current && QA.S.server.current.fr ? '' : ' disabled'))}${cal ? R.button('Remove the calibration', 'fr-cal-clear') : ''}</div></div>`,
              R.pick('fr', 'target', 'Target curve', [{ v: 'Flat', label: 'Flat' }, { v: 'RIAA', label: 'The RIAA curve' }, { v: 'RIAA + IEC 7950 µs', label: 'RIAA + IEC 7950 µs' }], 'fr_target'),
              R.pick('fr', 'corr', 'Correction curve', ['Off', 'On'], 'fr_curve', cv ? { fact: cv.name + ' · ' + cv.points.length + ' points, ' + c.span(cv.points) + (cv.points[0].length > 2 ? ', with phase' : '') + (F.corr === 'On' ? ' · taken out of every response' : '') } : F.corr === 'On' ? { warn: 'No curve yet: import one.' } : {}),
              ...(F.corr === 'On' ? [R.pick('fr', 'corrOn', 'Correction channels', ['Both inputs', 'IN L', 'IN R'], 'fr_curve', rel && F.corrOn !== 'IN L' && F.corrOn !== 'IN R' ? { warn: 'On both inputs it cancels in L over R: choose the input whose path it belongs to.' } : {})] : []),
              `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button(cv ? 'Another curve' : 'Import a correction curve', 'fr-curve-import', 'title="A text file: frequency in Hz, gain in dB, and optionally phase in degrees"')}${cv ? R.button('Remove the curve', 'fr-curve-clear') : ''}</div></div>`];
          })(),
          ...(F.view === 'Spectrogram' && F.method === 'Chirp' ? [c.sgFrameRow('fr')] : []),
          R.pick('fr', 'smooth', 'Smoothing', [{ v: 'None', label: 'None' }, { v: '48', label: '1/48 octave' }, { v: '24', label: '1/24 octave' }, { v: '12', label: '1/12 octave' }, { v: '6', label: '1/6 octave' }, { v: '3', label: '1/3 octave' }], 'smooth',
            stepped ? { warn: 'The stepped method measures single tones: no smoothing.' } : {})]),
        panel('LTspice', 'ltspice', [
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Import from LTspice', 'lt-import', 'title="The simulation’s .raw file, or File, Export data as text, with the AC analysis plot open"')}</div></div>`]
          .concat((QA.S.server.references || []).filter((r) => r.kind !== 'tran').map((r) => `<div class="row"><div class="trow2"><label class="rl" style="display: flex; gap: 6px; align-items: center"><input type="checkbox" data-act="lt-toggle" data-id="${esc(r.id)}" ${r.shown ? 'checked' : ''}> <b>${esc(r.name)}</b></label><small class="muted grow">${esc(r.traces.map((t) => t.name + (t.step ? ' ' + t.step : '')).slice(0, 4).join(', ') + (r.traces.length > 4 ? '…' : ''))}</small><button type="button" class="tool" data-act="lt-delete" data-id="${esc(r.id)}" aria-label="Delete ${esc(r.name)}" title="Delete it">✕</button></div></div>`))),
        panel('Display', 'fr_view', [R.pick('fr', 'view', 'Graph', ['Gain', 'Phase', 'Bode', 'Group delay', 'Phase delay', 'Impulse', 'Step', 'Harmonics', 'Spectrogram', 'Nyquist', 'Nichols'].concat(noise || (F.method === 'Chirp' && F.sweeps > 1) ? ['Coherence'] : []), 'fr_view', F.method !== 'Chirp' && ['Impulse', 'Step', 'Harmonics', 'Spectrogram'].indexOf(F.view) >= 0 ? { warn: 'This graph is available only with the log sweep.' } : {})]
          .concat(F.view === 'Spectrogram' ? c.sgRows('fr') : [])
          .concat((F.loop === 'On' && ['Gain', 'Phase', 'Bode'].indexOf(F.view) >= 0) || F.view === 'Nyquist' || F.view === 'Nichols' ? [] : F.view === 'Gain' || F.view === 'Bode' ? [R.pick('fr', 'norm', 'Gain normalisation', [{ v: '1 kHz', label: 'Relative' }, { v: 'Absolute', label: 'Absolute' }], 'fr_norm'),
              R.inp('fr', 'normHz', 'Reference frequency', 'Hz', 'fr_norm'),
              R.inp('fr', 'marks', 'Spot frequencies', 'Hz', 'fr_marks', QA.parseList(F.marks) ? {} : { bad: NOT_A_NUMBER })]
            : [R.pick('fr', 'delay', 'Analyzer delay', ['Removed', 'Included'], 'fr_delay', rel ? { warn: 'Both inputs share it, so it cancels in L over R.' } : {})]))];
    },
    noise(c) {
      const N = S.noise;
      return [
        panel('Generator', 'noise_gen', [      // (its chip says that the generator is off)
          // what the device's input sees, kept with the run and printed with the result: a noise figure means little without it
          R.pick('noise', 'input', 'Input termination', ['Not stated', 'Shorted', 'Terminated', 'Generator, silent'], 'noise_input',
            N.input === 'Not stated' ? { warn: 'Choose how the device’s input is terminated, so that the result states it. A noise figure means little without this information.' } : {}),
          ...(N.input === 'Terminated' ? [R.inp('noise', 'inputOhms', 'Source impedance', 'Ω', 'noise_input')] : [])], ['Off']),
        c.inputPanel('noise', null, 'set'),
        c.bandPanel('noise'),
        panel('Analysis', 'analysis', digShown('noise', ['mains'], [R.pick('noise', 'fft', 'FFT size', c.fftOpts([1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576]), 'fft'),
          c.winRow('noise', { fact: 'For noise the window hardly matters; hum lines read best with Hann or flat top.' }),
          R.pick('noise', 'avg', 'Averages', c.avgOpts('noise', [200, 500, 1000]), 'avg', c.avgHint('noise')),
          ...(N.avg > 1 ? [R.pick('noise', 'avgType', 'Averaging type', ['Power', 'Exponential', 'Cross-correlation'], 'avg', N.avgType === 'Cross-correlation' ? c.CROSS : {})] : []), c.liveRow('noise'),
          R.pick('noise', 'detector', 'Detector', ['RMS', 'Quasi-peak', 'Average'], 'detector', N.detector === 'Quasi-peak' ? { warn: 'ITU-R 468 measures noise with this detector. Peaks count, because the ear notices clicks and crackle. Use it with the 468 weighting. It needs a recording of 2 s or more.' } : {}),
          ...(N.detector === 'Quasi-peak' ? [R.pick('noise', 'qpRead', 'Quasi-peak statistic', ['Mean', 'Highest'], 'detector')] : []),
          R.pick('noise', 'mains', 'Mains frequency', [{ v: 50, label: '50 Hz' }, { v: 60, label: '60 Hz' }], 'mains', { fact: QA.isDigital(S) ? 'Reads ' + [1, 2, 3, 4].map((k) => k * N.mains).join(', ') + ' and ' + 5 * N.mains + ' Hz' : 'Counts multiples of ' + N.mains + ' Hz up to 3 kHz' }),
          R.pick('noise', 'floors', 'Analyzer noise floor by range', ['On', 'Off', 'Every range'], 'floors', N.floors === 'Off' ? {} : { fact: 'Adds ' + (N.floors === 'On' ? 'two' : 'eight') + ' short acquisitions' })])),
        panel('Display', 'display', ([R.pick('noise', 'units', 'Level unit', ['dBV', 'dBu', 'V', 'W'], 'units', c.unitsHint('noise')),
          ...(N.view === 'Bands' ? [R.pick('noise', 'rta', 'Octave resolution', [{ v: '1', label: '1' }, { v: '3', label: '3' }, { v: '6', label: '6' }, { v: '12', label: '12' }], 'rta')] : []),
          R.pick('noise', 'fscale', 'Frequency scale', ['Log', 'Linear'], 'fscale'),
          R.pick('noise', 'panes', 'Second graph pane', ['None', 'Spectrum', 'Bands', 'Waveform', 'Hum', 'Spectrogram'].filter((v) => v !== N.view), 'panes'),
          R.inp('noise', 'extGain', 'DUT gain (input-referred)', 'dB', 'extgain', egHint('Noise', N.extGain, false, N.units, 'noise')),
          R.inp('noise', 'snrRef', 'SNR reference level', 'dBV', 'snrref', { fact: 'SNR is ' + QA.fig.level(N.snrRef, 1) + ' dBV minus the noise' }, (v) => m(v, 1)),
          R.pick('noise', 'density', 'Spectral density', ['Off', 'On'], 'noise_density', N.density === 'On' ? { warn: 'In dBV/√Hz, each column of the graph shows the mean power of its bins. The noise floor is then the same at every FFT size, but the level of a tone is not.' } : {}),
          R.pick('noise', 'peak', 'Peak hold', ['Off', 'On'], 'peak_hold')]
          .concat(N.view === 'Spectrogram' || N.panes === 'Spectrogram' ? c.sgRows('noise') : [])))];
    },
    zout(c) {
      const Z = S.zout, R1 = QA.loadOhms(), R2 = +Z.load2, dut = S.session.dut === 'device';
      const zg = { start: Z.start, stop: Z.stop, pts: Z.pts, spacing: 'Log' };
      const d = QA.drive('zout');
      const lv = Z.level, lh = c.levelHint(lv);
      const sig = d ? d.targetDbv : lv;
      const ld = (r) => (r > 0 ? r + ' Ω' : Z.openOk ? 'no load (the analyzer’s input only)' : 'not entered (the run is refused while Open-circuit measurement is Off)');
      const open = R1 <= 0 || R2 <= 0;
      // The same drive into the second load: (R1 / R2) times the power into the first, the output's own impedance
      // aside. Into a smaller load that impedance only lowers it, so that is the most; into a larger one it raises the
      // voltage, up to R2 / R1 times (an impedance far above both), so that is the least, and the run stops at the
      // load's rating in Your loads (zout.acquire).
      const v1 = isFinite(sig) ? Math.pow(10, sig / 20) : NaN;
      const p2 = R2 > 0 && isFinite(v1) && d ? v1 * v1 / R2 : NaN;
      const larger = R1 > 0 && R2 > R1;
      const w2 = (x) => QA.wParts(x).join(' ');
      // (the power not known, the level being the generator's: what to rate the load for is said all the same)
      const p2fact = !isFinite(p2) ? 'Rate it for the power the drive puts into it.' : larger ? 'At least ' + w2(p2) + ' into it at this drive, more with the output’s own impedance (up to ' + w2(p2 * (R2 / R1) * (R2 / R1)) + '): the run stops if it passes the rating Saved loads gives it.' : 'About ' + w2(p2) + ' into it at this drive: rate it for twice that.';
      const p2warn = R1 > 0 && R2 < R1 ? 'A smaller load takes more power at the same drive.' : '';
      const loads = [R.txt('First load', dut ? ld(R1) + (R1 > 0 ? ', from the Project page' : '') : '✗ Name the device first', dut ? 'var(--text)' : 'var(--danger)', 'zout_loads'),
        R.inp('zout', 'load2', 'Second load', 'Ω', 'zout_loads', R2 === R1 ? { bad: 'The same as the first load. The two must differ, because the output impedance is calculated from the change in level between them.' } : R2 > 0 ? { fact: [p2fact, 'After the first pass, ' + (R1 > 0 ? 'replace the first load with this one' : 'connect this load') + ', using its own wires.'], warn: p2warn } : { fact: 'No load: the analyzer’s input alone' }, (v) => (v > 0 ? String(v) : '0')),
        R.pick('zout', 'openOk', 'Open-circuit measurement', [{ v: false, label: 'Off' }, { v: true, label: 'On (line stages only)' }], 'zout_open',
          Z.openOk ? { warn: 'A run without a load is allowed. Never run a valve amplifier with an output transformer this way: without a load, the transformer can flash over.' } : open ? { bad: 'A load is missing, and a run without one is refused while this is Off. Enter both loads. For an amplifier, a load in both passes is the safe choice.' } : {})];
      const sweep = [R.inp('zout', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('zout', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
        R.pick('zout', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', tonesFact(QA.stepPoints(zg, 'tvf'), ', two passes')),
        ...c.driveRows('zout')].concat(d ? [] : [R.inp('zout', 'level', 'Generator level', 'dBV', 'gen_level', lh, (v) => m(v, 1))]);
      const input = Z.side === 'Input', bal = c.w.out === 'balanced';
      const what = R.pick('zout', 'side', 'Impedance measured', [{ v: 'Output', label: 'DUT output' }, { v: 'Input', label: 'DUT input' }], 'zin');
      const series = [what, R.inp('zout', 'rs', 'Series resistance (per leg)', 'Ω', 'zin', bal ? { fact: QA.ohms(2 * Z.rs) + ' in total' } : {})];
      // (the loudspeaker as the run on show worked it out, or not: a curve chosen or replaced since, the run shown as
      // measured, is used from "Analyse again now" or the next run, never said to be the run's)
      const spkSaid = () => {
        const zr = (QA.resultsOn('zout') || {}).results, ch = ((QA.S.server.changes || {}).zout) || {};
        const moved = ch.extras || (ch.applied || []).concat(ch.run || []).some((x) => x.group === 'zout' && x.key === 'spk');
        if (!zr) return {};
        return { fact: zr.speaker && !moved ? 'In this run · see Loaded response on the graph' : 'Not in this run, shown as measured: Recalculate works it out, or the next run.' };
      };
      return [
        input ? panel('Series resistor', 'zin', series, [QA.ohms(Z.rs), 'var(--accent-weak)', 'var(--accent)'])
          : panel('Loads', 'zout_loads', [what].concat(loads), (R1 > 0 && R2 > 0) || Z.openOk ? [ld(R1).split(' (')[0] + ' → ' + ld(R2).split(' (')[0], 'var(--accent-weak)', 'var(--accent)'] : null),
        panel('Sweep', 'zout', sweep.concat(c.outRows(d ? NaN : lv)), ['≈ ' + QA.secs(QA.estimate('zout'))]),
        panel('Each step', 'stepped', [c.rangeRow('zout', sig), c.dwellRow('zout'),
          R.pick('zout', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft')]),
        panel('Results', 'zout_show', [R.inp('zout', 'nominal', 'Nominal load impedance', 'Ω', 'zout_df', { fact: 'Damping factor is ' + Z.nominal + ' Ω ÷ the output impedance' }),
          R.pick('zout', 'rin', 'Analyzer input impedance', [{ v: 100000, label: '100 kΩ' }, { v: 200000, label: '200 kΩ' }], 'zout_rin',
            +Z.rin === 100000 && c.w.in === 'balanced' ? { warn: 'Signal path has balanced inputs: choose 200 kΩ if the output drives both IN+ and IN−.' } : {}),
          R.pick('zout', 'spk', 'Loudspeaker load model', [{ v: 'Off', label: 'Off' }, { v: 'Simulated 8 Ω', label: 'Simulated 8 Ω two-way' }, { v: 'Simulated 4 Ω', label: 'Simulated 4 Ω two-way' }, { v: 'Imported', label: S.speaker ? 'Imported: ' + S.speaker.name : 'Imported' }], 'zout_spk',
            Z.spk === 'Off' ? {} : Z.spk === 'Imported' && !S.speaker ? { bad: 'No loudspeaker is imported yet. Import a ZMA text file, or use an Impedance run of this project.' } : spkSaid()),
          `<div class="row"${fitAttr('wide')}><div class="row-label"><span>Loudspeaker impedance</span>${QA.infoBtn('zout_spk', 'About your loudspeaker', { name: 'Loudspeaker impedance' })}</div><div style="display: flex; gap: 6px; flex-wrap: wrap"><button type="button" class="tool" data-act="speaker-import" title="A text file: frequency, ohms, degrees on each line (ZMA)">Import a file</button><button type="button" class="tool" data-act="speaker-run" ${QA.S.server.current.imp ? '' : 'disabled'} title="${QA.S.server.current.imp ? 'Take the Impedance page’s run, ' + QA.S.server.current.imp + ', as the loudspeaker' : 'Run Impedance on the loudspeaker first, with the impedance jig'}">Use a run of the Impedance page</button>${S.speaker ? '<button type="button" class="tool" data-act="speaker-remove">Remove</button>' : ''}</div></div>`,
          R.pick('zout', 'show', 'Graph', Z.side === 'Input' ? ['Impedance', 'Phase', 'R and X'] : ['Impedance', 'Damping factor', 'Phase', 'R and X', 'Into a loudspeaker'], 'zout_show')]),
      ];
    },
    imp(c) {
      const I = S.imp, jig = S.session.dut === 'jig', ub = c.w.out === 'unbalanced' && c.w.balIn === false;
      const lh = c.levelHint(I.level);
      return [
        panel('Impedance jig', 'imp', [R.txt('Jig series resistance', jig ? S.session.rs + ' Ω, from the Project page' : '✗ Choose Test configuration: Impedance jig on the Project page', jig ? 'var(--text)' : 'var(--danger)', 'imp_rs'),
          R.txt('DUT name', jig ? (S.session.device || 'not named') : '— (no jig chosen)', 'var(--text-2)', 'imp'),
          R.pick('path', 'mode', 'Signal path configuration', c.modeOpts, 'wiring', ub ? {} : { bad: 'The jig is wired unbalanced at both ends: choose Unbalanced.' }),
          R.txt('Jig wiring', 'OUT L+ → resistor → node → part → ground. IN L+ at OUT L+, IN R+ at the node; IN L− and IN R− to ground', 'var(--text-2)', 'imp')], jig ? null : ['No jig', 'var(--danger-weak)', 'var(--danger)']),      // (the resistor is in the first row)
        panel('Sweep', 'fr_method', [R.inp('imp', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('imp', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
          R.inp('imp', 'level', 'Generator level', 'dBV', 'gen_level', c.quiet('imp', jig && lh.fact ? { fact: QA.volts(I.level) + ' RMS at OUT L' + (S.session.rs > 0 ? ' · at most ' + QA.si(Math.pow(10, I.level / 20) / S.session.rs, 'A') + ' through the part' : '') } : lh), (v) => m(v, 1)),
          R.pick('imp', 'len', 'Sweep length', [65536, 131072, 262144, 524288, 1048576].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + QA.secs(n / c.rate) })), 'fr_len')]),
        c.inputPanel('imp', I.level),
        panel('Display', 'imp_view', [R.pick('imp', 'view', 'Graph', ['Impedance', 'Phase', 'R and X'], 'imp_view'),
          R.pick('imp', 'smooth', 'Smoothing', [{ v: 'None', label: 'None' }, { v: '48', label: '1/48 octave' }, { v: '24', label: '1/24 octave' }, { v: '12', label: '1/12 octave' }, { v: '6', label: '1/6 octave' }, { v: '3', label: '1/3 octave' }], 'smooth'),
          R.pick('imp', 'rin', 'Analyzer input impedance', [{ v: 100000, label: '100 kΩ' }, { v: 200000, label: '200 kΩ' }], 'zout_rin')]),
      ];
    },
    gen(c) {
      const G = S.gen, k = G.signal, tonal = ['White noise', 'Pink noise', 'File'].indexOf(k) < 0, lh = c.levelHint(G.level, true);
      // a tone moved onto a bin of the FFT block: as it plays, and a warning where that is more than 1 % off
      const steps = m(c.rate / G.fft, 3) + ' Hz';
      const asPlayed = (f, why, dp) => { const p = QA.binCentred(f, c.rate, G.fft), t = 'Plays ' + m(p, dp ? dp(p) : p < 10 ? 3 : 1) + ' Hz'; return Math.abs(p / f - 1) > 0.01 ? { warn: t + why + ' A larger FFT size brings it nearer.' } : { fact: t }; };
      // what plays of the signal, and where that is not what the settings say: a tone past the top plays nothing, or folds back
      const pl = QA.genPlayed(G, c.rate), cut = pl.on !== +G.on || pl.period !== +G.period, limit = (x) => String(+(x).toFixed(1)) + ' Hz';
      const tonePlays = !(G.freq > 0) ? {} : pl.silent ? { warn: 'Plays nothing. A ' + k.toLowerCase() + ' wave is made only of frequencies below ' + limit(0.45 * c.rate) + ', and the nearest frequency that fits the FFT block is ' + m(pl.hz, 1) + ' Hz. Enter a lower frequency.' } : { fact: 'Plays ' + m(pl.hz, pl.hz < 10 ? 3 : 1) + ' Hz' };
      const secondPlays = pl.f2Folded ? { warn: 'Plays ' + m(pl.f2, pl.f2 < 10 ? 3 : 1) + ' Hz. The frequency entered is above half the sample rate, ' + limit(c.rate / 2) + ', so the tone folds back below it. Enter a lower frequency.' }
        : asPlayed(G.f2, ', because a tone plays on a bin of the FFT block, and the bins are ' + steps + ' apart.', (p) => (p < 100 ? 2 : 1));
      const burstPlays = !(G.on < G.period) ? { bad: 'Not longer than Burst length, so there is no pause between the bursts. Enter more cycles.' }
        : pl.on >= pl.period ? { warn: 'Plays without a pause, because only whole cycles play: ' + pl.on + ' in every ' + pl.period + '. Enter a longer period.' }
        : { fact: (cut ? 'Plays ' + pl.on + ' cycle' + (pl.on === 1 ? '' : 's') + ' in ' + pl.period + ': ' : '') + m(pl.onS * 1000, 2) + ' ms on in every ' + m(pl.periodS * 1000, 1) + ' ms' };
      const sig = [R.pick('gen', 'signal', 'Waveform', ['Sine', 'Square', 'Triangle', 'Sawtooth', 'Two tones', 'White noise', 'Pink noise', { v: 'Burst', label: 'Tone burst' }, { v: 'AM', label: 'Amplitude modulation' }, { v: 'FM', label: 'Frequency modulation' }, { v: 'File', label: 'A WAV file' }], 'sig_gen')]
        .concat(tonal ? [R.inp('gen', 'freq', k === 'Two tones' ? 'First tone' : k === 'AM' || k === 'FM' ? 'Carrier' : 'Generator frequency', 'Hz', 'sig_gen', tonePlays)] : [],
          k === 'Two tones' ? [R.inp('gen', 'f2', 'Second tone frequency', 'Hz', 'sig_gen', secondPlays), R.inp('gen', 'ratio', 'Amplitude ratio', ':1', 'sig_gen')] : [],
          k === 'Burst' ? [R.inp('gen', 'on', 'Burst length', 'cycles', 'sig_gen'), R.inp('gen', 'period', 'Burst period', 'cycles', 'sig_gen', burstPlays),
            R.pick('gen', 'down', 'Interburst attenuation', [{ v: 'Silent', label: 'Silent' }, { v: 10, label: '10 dB down' }, { v: 20, label: '20 dB down' }, { v: 35, label: '35 dB down' }, { v: 40, label: '40 dB down' }], 'sig_gen')]
            .concat(G.down !== 'Silent' ? [R.pick('gen', 'timing', 'Attack and release timing criterion', ['Within 1 dB', 'ANSI S3.22', 'Time constant'], 'dynamics')] : []) : [],
          k === 'AM' || k === 'FM' ? [R.inp('gen', 'modHz', 'Modulation frequency', 'Hz', 'sig_gen', asPlayed(G.modHz, ', because the modulation makes a whole number of cycles in the FFT block, in steps of ' + steps + '.')), k === 'AM' ? R.inp('gen', 'depth', 'Amplitude modulation (AM) depth', '%', 'sig_gen') : R.inp('gen', 'deviation', 'Frequency modulation (FM) deviation', 'Hz', 'sig_gen')] : [],
          k === 'File' ? [R.inp('gen', 'file', 'File', '', 'sig_gen', G.file ? { fact: 'Looped · two minutes at most · must be at ' + (c.rate / 1000) + ' kHz' } : { warn: 'Choose a WAV file, or type its path.' }),
            `<div class="row"><div style="display: flex; gap: 8px">${R.button('Choose a file', 'gen-file', 'title="A WAV file: PCM 16, 24 or 32 bits, or 32-bit float"')}</div></div>`] : [],
          [R.inp('gen', 'level', 'Generator level (equivalent sine)', 'dBV', 'sig_gen_level', c.quiet('gen', lh), (v) => m(v, 1)),
            R.inp('gen', 'duration', 'Generator duration', 's', 'sig_gen_duration', { fact: 'Plays for about ' + QA.secs(QA.genPlays(G, c.rate).s) })]);
      return [
        panel('Generator', 'sig_gen', sig),
        panel('Generator outputs', 'sig_gen_phase', (tonal ? [R.inp('gen', 'phaseR', 'Interchannel phase', '°', 'sig_gen_phase', G.phaseR ? { fact: 'The right channel leads by ' + G.phaseR + '°' + (G.polR === 'Inverted' ? ' and is inverted' : '') } : G.polR === 'Inverted' ? { fact: 'The right channel is inverted' } : {})] : [])
          .concat([R.pick('gen', 'polR', 'Right channel', ['Normal', 'Inverted'], 'sig_gen_phase')], c.outRows(G.level))),
        c.inputPanel('gen', NaN),
        c.bandPanel('gen'),
        panel('Analysis', 'analysis', [R.pick('gen', 'fft', 'FFT size', c.fftOpts([4096, 8192, 16384, 32768, 65536, 131072, 262144]), 'fft'),
          c.winRow('gen'),
          R.pick('gen', 'avg', 'Averages', c.avgOpts('gen'), 'avg'),
          ...(G.view === 'Spectrogram' ? [c.sgFrameRow('gen')] : []),
          R.pick('gen', 'fund', 'Fundamental', ['Generator', 'Strongest peak', 'Typed'], 'fund')]
          .concat(G.fund === 'Typed' ? [R.inp('gen', 'fundHz', 'Fundamental frequency', 'Hz', 'fund')] : [])),
        panel('Display', 'display', [R.pick('gen', 'units', 'Level unit', ['dBV', 'dBu', 'V', 'dBr', 'W'], 'units', c.unitsHint('gen')),
          ...(G.view === 'Bands' ? [R.pick('gen', 'rta', 'Octave resolution', [{ v: '1', label: '1' }, { v: '3', label: '3' }, { v: '6', label: '6' }, { v: '12', label: '12' }], 'rta')] : []),
          R.pick('gen', 'markers', 'Harmonic markers', ['On', 'Off'], 'markers'), ...c.scopeRows('gen'),
          ...(G.view === 'Spectrogram' ? c.sgRows('gen') : [])]),
      ];
    },
    wf(c) {
      const X = S.wf, own = X.source === 'The analyzer';
      // the peak as Peak detector reads it (IEC/DIN and Unweighted quote it); NAB and JIS quote the average
      const pk = { '2σ (95th percentile)': 'two-sigma peak', '2 × standard deviation': 'peak, twice the standard deviation', 'Highest peak': 'highest peak', 'Quasi-peak meter (IEC 60386 Method 2)': 'peak, the quasi-peak meter’s maximum' }[X.peak] || 'peak';
      return [
        panel('Test signal', 'wf', [R.pick('wf', 'source', 'Signal source', QA.isDigital(S) ? ['Outside source'] : ['Outside source', 'The analyzer'], 'wf_source'),
          R.pick('wf', 'carrier', 'Carrier frequency', [{ v: 3150, label: '3150 Hz' }, { v: 3000, label: '3000 Hz' }], 'wf'),
          R.inp('wf', 'duration', 'Acquisition length', 's', 'wf', { [+X.duration < 7 ? 'warn' : 'fact']: QA.isDigital(S) ? 'Ten seconds or more is best, and 7 s is the minimum.' : 'Ten seconds or more is best, and 7 s is the minimum. A platter at 33⅓ rpm turns once in 1.8 s.' })]
          .concat(own ? [R.inp('wf', 'level', 'Generator level', 'dBV', 'gen_level', c.quiet('wf', {}), (v) => (+(+v).toFixed(1) === +v ? m(v, 1) : String(v).replace(/^-/, '−'))), R.inp('wf', 'depth', 'Test flutter depth (peak)', '%', 'wf_source', +X.depth > 0 ? { fact: 'The tone swings ±' + X.depth + ' %' } : {}),
            R.pick('wf', 'rate', 'Test flutter rate', [0.5, 1, 2, 4, 10, 20].map((v) => ({ v, label: v + ' Hz' })), 'wf_source')] : [])),
        c.inputPanel('wf'),
        panel('Reading', 'wf_standard', [R.pick('wf', 'standard', 'Weighting standard', ['IEC/DIN', 'NAB', 'JIS', 'Unweighted'], 'wf_standard', { fact: { 'IEC/DIN': 'Weighted ' + pk, NAB: 'Weighted average', JIS: 'Weighted average, with the slower meter', Unweighted: 'Unweighted ' + pk }[X.standard] })]),
        panel('Display', 'wf_view', [R.pick('wf', 'view', 'Graph', ['Deviation', 'Spectrum'], 'wf_view')]),
      ];
    },
    pop(c) {
      const X = S.pop, pk = Math.SQRT2 * Math.pow(10, X.range / 20);
      return [
        panel('Acquisition', 'pop', [R.inp('pop', 'duration', 'Acquisition length', 's', 'pop', isFinite(+X.duration) && +X.duration > 0 ? { fact: 'Records for ' + QA.secs(Math.ceil(+X.duration * QA.rate() / 8192) * 8192 / QA.rate()) } : {}),
          R.pick('pop', 'range', 'Analyzer input range (dBV)', [0, 6, 12, 18, 24, 30, 36, 42].map((r) => ({ v: r, label: r === 0 ? '0' : '+' + r })), 'range',
            { warn: [pk > 40 ? 'This range goes up to ±' + m(pk, 0) + ' V, but the inputs take no more than ±40 V (peak, DC included). For a larger signal, put a divider before the inputs.' : 'Peaks up to ±' + (pk >= 10 ? m(pk, 0) : m(pk, 1)) + ' V fit this range. Connect nothing over ±40 V (peak, DC included).', 'The range cannot change during the run, because the pop comes only once. Start at +42 dBV, and choose a lower range if the pop is small.'] }),
          R.txt('Generator', 'Off', 'var(--text-2)', 'pop')].concat(c.wiringRows(true), [R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')])),
        panel('Display', 'pop_view', [R.pick('pop', 'view', 'Graph', ['The pop', 'Whole recording'], 'pop_view')]),
      ];
    },
    cmrr(c) {
      const X = S.cmrr, lh = c.levelHint(X.level);
      const pts = QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf');
      return [
        panel('Sweep', 'cmrr', [R.inp('cmrr', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('cmrr', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
          R.pick('cmrr', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', tonesFact(pts, String(X.method || '').indexOf('IEC') === 0 ? ', four passes' : ', two passes')),
          R.inp('cmrr', 'level', 'Generator level', 'dBV', 'gen_level', lh, (v) => m(v, 1))].concat(c.outRows(X.level)), ['≈ ' + QA.secs(QA.estimate('cmrr')) + ' + rewiring']),
        panel('Each step', 'stepped', [c.rangeRow('cmrr', X.level), c.dwellRow('cmrr'),
          R.pick('cmrr', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft')]),
        panel('Differential and common-mode passes', 'cmrr', [R.txt('Differential pass', 'Wired as usual', 'var(--text)', 'cmrr'),
          R.txt('Common-mode pass', 'Both input legs tied together, fed from ' + (c.w.out === 'balanced' ? 'OUT+' : 'the output'), 'var(--text)', 'cmrr'),
          R.txt('Afterwards', 'Restore the wiring and confirm the hookup again', 'var(--text-2)', 'cmrr')]),
      ];
    },
    trend(c) {
      const X = S.trend, tone = X.signal === 'Tone', lh = c.levelHint(X.level);
      // (a DAC run reads a file of its own at least the DAC page's reading length apart)
      const per = Math.max(X.every, QA.isDigital(S) ? +(S.dac || {}).acquisitionS || 0.25 : X.fft / c.rate), n = Math.floor(X.duration / per) + 1;
      // (a DAC run reads by the clock whatever "A reading" was left at: its Run for and Logging interval always offered)
      const byHand = X.by === 'By hand' && !QA.isDigital(S);
      return [
        panel('Generator', 'trend', [R.pick('trend', 'signal', 'Generator signal', [{ v: 'Tone', label: 'Tone' }, { v: 'Listen', label: 'Off (listen only)' }], 'trend')]
          .concat(tone ? [R.inp('trend', 'freq', 'Generator frequency', 'Hz', 'st_freq'), R.inp('trend', 'level', 'Generator level', 'dBV', 'gen_level', c.quiet('trend', lh), (v) => m(v, 1))] : [], tone ? c.outRows(X.level) : c.wiringRows())),
        panel('Sampling', 'trend_time', digShown('trend', ['duration', 'every'], [R.pick('trend', 'by', 'Trigger mode', ['Time', 'By hand'], 'trend_hand')]
          .concat(byHand ? [R.inp('trend', 'what', 'Sweep variable', '', 'trend_hand')] : [R.inp('trend', 'duration', 'Measurement duration', 's', 'trend_time', QA.isDigital(S) ? ((S.dac || {}).format === 'DSD' && !QA.dacPlan('trend', S, cr) ? { warn: QA.clock(X.duration) + ' · A DAC playing DSD cannot be logged, because Data logging has only PCM test signals. Choose PCM on the DAC page.' } : QA.dacLogged(QA.dacPlan('trend', S, cr), S))
            : n > 20000 ? { bad: QA.clock(X.duration) + ' · More than 20 000 logged samples, the most that a run can hold. Enter a shorter duration, or choose a longer Logging interval or a larger FFT size.' } : { fact: QA.clock(X.duration) + ' · about ' + n + ' logged samples' }),
          R.pick('trend', 'every', 'Logging interval', [{ v: 0, label: QA.isDigital(S) ? 'As often as possible' : 'Every block' }, { v: 1, label: '1 s' }, { v: 2, label: '2 s' }, { v: 5, label: '5 s' }, { v: 10, label: '10 s' }, { v: 30, label: '30 s' }, { v: 60, label: '1 minute' }], 'trend_time', !QA.isDigital(S) && X.every && X.every < X.fft / c.rate ? { warn: 'One block takes ' + QA.secs(X.fft / c.rate) + ', longer than this interval, so every block is logged.' } : !QA.isDigital(S) && !X.every ? { fact: 'A logged sample every ' + QA.secs(X.fft / c.rate) } : {}),
          ], [R.pick('trend', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft'),
          c.rangeRow('trend', tone ? X.level : NaN),
          c.winRow('trend')]))),
        c.bandPanel('trend'),
        panel('Display', 'trend_show', [R.pick('trend', 'show', 'Graph', tone ? ['Level', 'Balance', 'THD+N', 'THD', 'Frequency', 'DC'] : ['Level', 'Balance', 'Frequency', 'DC'], 'trend_show')]),
      ];
    },
    maxout(c) {
      const X = S.maxout, across = X.mode === 'Across frequency';
      const rows = [R.pick('maxout', 'mode', 'Measurement mode', [{ v: 'One frequency', label: 'One frequency' }, { v: 'Across frequency', label: 'Across frequency' }, { v: 'Burst', label: 'Burst' }], 'maxout_mode')]
        .concat(across ? [R.inp('maxout', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('maxout', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
          R.pick('maxout', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', tonesFact(QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf')))]
          : [R.inp('maxout', 'freq', 'Generator frequency', 'Hz', 'st_freq')])
        .concat([R.pick('maxout', 'metric', 'Target metric', ['THD+N', 'THD'], 'maxout_target'),
          R.pick('maxout', 'target', 'Target distortion', [0.1, 0.3, 0.5, 1, 2, 3, 5, 10].map((v) => ({ v, label: v + ' % (' + m(20 * Math.log10(v / 100), 1) + ' dB)' })), 'maxout_target'),
          R.inp('maxout', 'startLevel', 'Start generator level', 'dBV', 'maxout_levels', {}, (v) => m(v, 1)),
          R.inp('maxout', 'top', 'Stop generator level', 'dBV', 'maxout_levels', X.top < X.startLevel ? { bad: 'Below Start generator level, so the search has no levels to try. Enter that level or a higher one.' }
          : { fact: 'No higher than ' + QA.volts(Math.min(X.top, QA.ceiling())) + ' RMS', warn: X.top > QA.ceiling() ? 'Above this project’s Generator level limit, ' + QA.ceilingText() + ': the search stops there. For a device that needs more, raise Generator level limit on the Project page.' : '' }, (v) => m(v, 1))]);
      return [
        panel('Search', 'maxout', rows.concat(c.outRows(X.top, '', true)), ['≈ ' + QA.secs(QA.estimate('maxout'))]),
        panel('Each step', 'stepped', [c.rangeRow('maxout', NaN),
          R.pick('maxout', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft'),
          c.winRow('maxout'), R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
        c.bandPanel('maxout'),
      ];
    },
    xtalk(c) {
      const X = S.xtalk, d = QA.drive('xtalk');
      const pts = QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf');
      const lv = X.level, lh = c.levelHint(lv), sig = d ? d.targetDbv : lv;
      const swept = X.method === 'Sweep';
      const rows = [R.pick('xtalk', 'method', 'Method', [{ v: 'Stepped', label: 'Stepped sine' }, { v: 'Sweep', label: 'Log sweep' }], 'xtalk_method'),
        R.inp('xtalk', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('xtalk', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
        swept ? R.pick('xtalk', 'len', 'Sweep length', [65536, 131072, 262144, 524288, 1048576].map((v) => ({ v, label: QA.kpts(v) + ' · ' + QA.secs(v / c.rate) })), 'fr_len')
          : R.pick('xtalk', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', tonesFact(pts)),
        ...c.driveRows('xtalk')];
      if (!d) rows.push(R.inp('xtalk', 'level', 'Generator level', 'dBV', 'gen_level', lh, (v) => m(v, 1)));
      if (QA.isDigital(S)) {
        // a DAC plays it: of these it reads From, To and Points (app.settings.dac_own_reads); its levels are the test's
        return [panel('Sweep', 'xtalk', [...startStop('xtalk'),
          R.pick('xtalk', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', c.fromDac(QA.dacPlan('xtalk', S, cr), S.xtalk, false)),
          R.txt('Levels', 'Set by this test, from the maximum input level', 'var(--text-2)', 'stepped'),
          R.txt('Undriven DUT input', 'Dither alone, even if Dither is Off', 'var(--text-2)', 'xtalk')], isFinite(QA.estimate('xtalk')) ? ['≈ ' + QA.secs(QA.estimate('xtalk'))] : null),
        panel('Each step', 'stepped', [c.rangeRow('xtalk', sig), c.dwellRow('xtalk')])];
      }
      return [
        panel('Sweep', 'xtalk', rows.concat([c.wiringRows()[0]]), ['≈ ' + QA.secs(QA.estimate('xtalk'))]),
        panel(swept ? 'Analyzer input' : 'Each step', 'stepped', swept ? [c.rangeRow('xtalk', sig)] : [c.rangeRow('xtalk', sig), c.dwellRow('xtalk'),
          R.pick('xtalk', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft')]),
        panel('Undriven channel', 'xtalk', [R.txt('Undriven DUT input', 'The analyzer’s silent output, 100 Ω per leg', 'var(--text)', 'xtalk'),
          R.txt('DUT outputs', 'Both loaded as in normal use', 'var(--text-2)', 'xtalk')]),
      ];
    },
    imd(c) {
      const I = S.imd, d = QA.drive('imd'), sweep = I.mode === 'Sweep';
      const plan = sweep ? QA.stepPoints(I, 'tvl', 'imd') : [];
      const top = d ? NaN : sweep ? (plan.length ? Math.max.apply(null, plan) : NaN) : I.level;
      const sig = d ? d.targetDbv : top;
      const periodic = I.std === 'Multitone' || I.std === 'NPR';
      const lh = c.levelHint(top, true);
      const own = I.std === 'Custom', diff = I.std === 'CCIF' || (own && I.kind === 'Difference'), three = I.std === 'Three-tone';
      // Three-tone: each tone as played (on its bin), and why a run would refuse it (app/imd.py three_refusal): above 0.45 of
      // the rate, or the lower one under 20 Hz or 9 bins from 0 Hz
      const tbin = c.rate / I.fft, tb = three ? [I.tf1, I.tf2, I.tf3].map((f) => QA.binCentred(+f, c.rate, I.fft)) : [];
      const tbad = tb.map((f, i) => (f >= 0.45 * c.rate ? 'Above what ' + QA.hzShort(c.rate) + ' reads (0.45 of the rate): choose a lower frequency, or a higher sample rate on the Analyzer page.'
        : i === 0 && (f < 20 - tbin / 2 || Math.round(f / tbin) < 9) ? 'At least ' + QA.hzShort(Math.max(20, 9 * tbin)) + ' at this FFT size and sample rate. Closer to 0 Hz, the tone overlaps its mirror image in the spectrum, and the level measured is too low.' : ''));
      // SMPTE reads every pair to about 750 Hz from the low tone as played, as Audio Precision does (bin-centred, as
      // app/imd.py standard_max_order): 50 Hz on a 131k block at 48 kHz plays 50.17 Hz and reads to the 15th, 49.80 Hz to
      // the 16th; RP 120's own reach is the pairs to 400 Hz
      const smpteLow = QA.binCentred(I.lowTone === 'Off the mains' && S.noise && +S.noise.mains === 60 ? 50 : 60, c.rate, I.fft);
      const smpteOrder = Math.max(2, Math.floor(750 / smpteLow) + 1), rp120Order = Math.max(2, Math.floor(400 / smpteLow) + 1);
      const rows = [R.pick('imd', 'std', 'IMD type', [{ v: 'SMPTE', label: 'SMPTE' }, { v: 'DIN', label: 'DIN' }, { v: 'CCIF', label: 'CCIF' }, { v: 'DIM30', label: 'DIM 30' }, { v: 'DIM100', label: 'DIM 100' }, { v: 'Custom', label: 'Custom' }, { v: 'Multitone', label: 'Multitone', tip: 'Many tones at once; the products land between them' }, { v: 'NPR', label: 'NPR', tip: 'Noise power ratio: noise with notches, the products fill them' }, { v: 'Three-tone', label: 'Three-tone', tip: 'Three tones at once; every product of orders 2 and 3 read on its own' }], 'imd_std', (I.std === 'DIM30' || I.std === 'DIM100') && c.rate < 96000 ? { bad: 'It needs 96 kHz or more: set the sample rate on the Analyzer page.' }
          : I.std === 'Multitone' ? { fact: (I.mtSpacing === 'Number of tones' ? String(I.mtCount) : { 3: '31', 6: '61', 12: '121' }[I.mtDensity || 3]) + ' tones' } : {}),
        // the low tone the warning about the mains points to: the setting it names, where it can be changed
        ...(I.std === 'SMPTE' && !QA.isDigital(S) ? [R.pick('imd', 'lowTone', 'SMPTE low tone', [{ v: 'As the standard', label: '60 Hz (standard)', tip: '60 Hz, as SMPTE asks' }, { v: 'Off the mains', label: 'Away from mains', tip: '50 Hz on 60 Hz mains; 60 Hz on 50 Hz mains' }], 'imd_std',
          { fact: 'Plays ' + QA.hzShort(smpteLow) })] : []),
        ...(own ? [R.inp('imd', 'f1', 'Lower tone frequency', 'Hz', 'imd_std'), R.inp('imd', 'f2', 'Upper tone frequency', 'Hz', 'imd_std', I.f2 > I.f1 ? {} : { bad: OVER_LOWER }),
          R.inp('imd', 'ratio', 'Amplitude ratio', ':1', 'imd_std', { fact: I.ratio === 1 ? 'Equal to the upper tone' : m(Math.abs(20 * Math.log10(I.ratio)), 1) + ' dB ' + (I.ratio > 1 ? 'above' : 'below') + ' the upper tone' }),
          R.pick('imd', 'kind', 'IMD products', [{ v: 'Sidebands', label: 'Sidebands' }, { v: 'Difference', label: 'Difference tones' }], 'imd_std', { fact: I.kind === 'Difference' ? 'At multiples of ' + QA.hzShort(I.f2 - I.f1) : QA.hzShort(I.f1) + ' apart, on either side of the upper tone' })] : []),
        // (Three-tone: three tones have no rule for moving together across the band, so no frequency sweep)
        // (the hints quote the tones as played, each on its bin, and the refusal where a run would refuse them:
        // app/imd.py three_refusal)
        ...(three ? [R.inp('imd', 'tf1', 'Lower tone frequency', 'Hz', 'imd_three', tbad[0] ? { bad: tbad[0] } : { fact: 'Plays ' + QA.hzShort(tb[0]) }),
          R.inp('imd', 'tf2', 'Middle tone frequency', 'Hz', 'imd_three', !(I.tf2 > I.tf1) || tbad[1] ? { bad: I.tf2 > I.tf1 ? tbad[1] : OVER_LOWER } : { fact: 'Plays ' + QA.hzShort(tb[1]) + ' · f2 − f1 at ' + QA.hzShort(tb[1] - tb[0]) }),
          R.inp('imd', 'tf3', 'Upper tone frequency', 'Hz', 'imd_three', !(I.tf3 > I.tf2) || tbad[2] ? { bad: I.tf3 > I.tf2 ? tbad[2] : 'Not above Middle tone frequency. Enter a higher frequency.' }
            : { fact: 'Plays ' + QA.hzShort(tb[2]) + (Math.abs(tb[2] - tb[1] - tb[0]) < 8.5 * tbin ? '' : ' · ' + (tb[2] > tb[1] + tb[0] ? 'f3 − f2 − f1' : 'f2 + f1 − f3') + ' at ' + QA.hzShort(Math.abs(tb[2] - tb[1] - tb[0]))) }),
          R.inp('imd', 'tl2', 'Middle tone level', 'dB', 'imd_three', {}, (v) => QA.sg(v, 1)),
          R.inp('imd', 'tl3', 'Upper tone level', 'dB', 'imd_three', {}, (v) => QA.sg(v, 1))] : []),
        R.pick('imd', 'mode', 'Measurement mode', [{ v: 'Single', label: 'Single level' }, { v: 'Sweep', label: 'Level sweep' }, three ? { v: 'Frequency', label: 'Frequency sweep', off: 'Not available for Three-tone: there is no rule for how three tones move together across the band.', offSaid: 'Frequency sweep is not available for Three-tone: there is no rule for how three tones move together across the band.' } : { v: 'Frequency', label: 'Frequency sweep' }], 'imd_mode', {
          warn: [sweep && !plan.length ? (d && !isFinite(d.targetDbv) ? 'The steps cannot be worked out without the load. Enter it on the Project page.' : 'A sweep takes at most 400 steps. Enter a larger step size.') : '', I.mode === 'Frequency' && periodic ? 'A frequency sweep is for two tones. Multitone and NPR already fill the band.' : ''] }),
        ...c.driveRows('imd')];
      if (I.std === 'Multitone') {
        // the tones' spacing: three to an octave (the usual minimum for a sparse multitone) as before, or denser; on coarse bins the lowest fall in equal steps of 4 bins
        // as app/imd.py periodic_plan places them: does any tone land at or below the one before (pushed up 4 bins)?
        // (0.49.0) or a number of tones typed: spread on a log scale over the same band, refused before it plays where the
        // last would be pushed past the band's top (app/imd.py mt_most)
        const byCount = I.mtSpacing === 'Number of tones';
        const top = Math.min(20000, 0.45 * c.rate), span = byCount ? top / 20 : 1000;
        const nT = byCount ? Math.max(2, Math.round(+I.mtCount || 31)) : I.mtDensity === 3 ? 31 : Math.round(I.mtDensity * Math.log2(1000)) + 1;
        const coarse = QA.mtPlace(c.rate, I.fft, nT, span)[1];
        const most = byCount ? QA.mtMost(c.rate, I.fft) : 0;
        rows.push(R.pick('imd', 'mtSpacing', 'Multitone spacing', [{ v: 'Tones per octave', label: 'Tones per octave' }, { v: 'Number of tones', label: 'Number of tones' }], 'imd_mtdensity'));
        if (byCount) rows.push(R.inp('imd', 'mtCount', 'Number of tones', '', 'imd_mtdensity', nT > most ? { bad: 'At most ' + most + ' fit at this FFT size and rate: more would leave too few gaps between the tones for the distortion to be read. Choose a larger FFT size, or fewer tones.' }
          : { fact: 'Up to ' + most + ' tones fit at this FFT size and sample rate', warn: coarse ? 'The lowest tones are in equal steps, because the FFT bins are too coarse for their spacing.' : '' }));
        if (!byCount) rows.push(R.pick('imd', 'mtDensity', 'Tones per octave', [{ v: 3, label: '3' }, { v: 6, label: '6' }, { v: 12, label: '12' }], 'imd_mtdensity',
          { warn: coarse ? 'The bins are too coarse here for the lowest tones to keep the spacing: they fall in equal steps. A larger FFT keeps it.' : '' }));
      }
      if (I.std === 'Multitone' && I.mode === 'Single') rows.push(R.pick('imd', 'mtExtra', 'Multitone crosstalk and SNR', ['On', 'Off'], 'imd_multi', I.mtExtra === 'On' ? { fact: 'Adds three blocks' } : {}));
      if (I.mode === 'Frequency') rows.push(R.inp('imd', 'fStart', 'Start frequency', 'Hz', 'imd_mode'), R.inp('imd', 'fStop', 'Stop frequency', 'Hz', 'imd_mode'),
        R.pick('imd', 'fPts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points'),
        R.pick('imd', 'floor', 'Noise-floor trace', ['On', 'Off'], 'imd_mode'));
      if (!d && !sweep) rows.push(R.inp('imd', 'level', 'Generator level (equivalent sine)', 'dBV', 'imd_level', lh, (v) => m(v, 1)));
      if (!d && sweep) rows.push(R.inp('imd', 'from', 'Start generator level', 'dBV', 'imd_level', {}, (v) => m(v, 1)), R.inp('imd', 'to', 'Stop generator level', 'dBV', 'imd_level', top > 0 ? { bad: QA.over0() } : {}, (v) => m(v, 1)));
      if (sweep) rows.push(R.inp('imd', 'step', 'Step size', 'dB', 'st_step', plan.length ? { fact: levelsFact(plan.length, d) } : {}), R.pick('imd', 'stopAt', 'IMD stop threshold', [{ v: 'Off', label: 'Off' }, { v: 1, label: '1 %' }, { v: 3, label: '3 %' }, { v: 10, label: '10 %' }], 'st_stop', I.stopAt === 'Off' ? {} : { fact: 'Stops at the first step above ' + I.stopAt + ' % whose result isn’t falling.' }),
        R.pick('imd', 'floor', 'Noise-floor trace', ['On', 'Off'], 'imd_mode'));
      const sizes = c.fftOpts([32768, 65536, 131072, 262144]).map((o) => { const at = o.label.indexOf(' · '); return { v: o.v, label: o.label.slice(0, at), tip: o.label.slice(at + 3) }; });
      // what the products are read against, in the tones' names; the sidebands that an order counts, where the choice does not say
      const against = { 'Both, RMS': three ? '√(V1² + V2² + V3²)' : '√(V1² + V2²)', 'Both tones': three ? 'V1 + V2 + V3' : 'V1 + V2', 'One tone': three ? 'the loudest tone as played. If the loudest tones are equal, the one with the highest frequency is the reference.' : 'V1' }[I.ccifRef];
      // SMPTE's own order: one name for its choice, for the pulldown of another IMD type while it is still set, and for the warning there
      const RP = 'RP 120 (to 400 Hz)', rpName = 'SMPTE RP 120', orderName = I.maxOrder === RP ? rpName : I.maxOrder;
      const reach = I.std !== 'SMPTE' ? '' : I.maxOrder === 'Standard' ? 'Sidebands to ±750 Hz, as Audio Precision counts them' : I.maxOrder === RP ? 'Sidebands to ±400 Hz, as RP 120 specifies' : '';
      // an order set for another IMD type that this one does not read (app/imd.py, spec): the orders in force
      const asStandard = (said, orders) => ({ warn: said + ' was set for another IMD type. Here it is treated as Standard: ' + orders + '.' });
      return [
        panel('Generator', 'imd', rows.concat(c.outRows(d ? NaN : top, '', sweep)), [I.std]),
        c.inputPanel('imd', sig),
        // (four sizes, so buttons: each by its size alone, its time and its bins in its tip and, of the one chosen, under them)
        panel('Analysis', 'analysis', ([R.pick('imd', 'fft', 'FFT size', sizes, 'fft', { fact: ((sizes.find((o) => o.v === I.fft) || {}).tip || '') + ' · ' + (periodic ? 'Rectangular' : 'Blackman-Harris') + ' window' })]
          // (Three-tone: orders 2 and 3, or 2 alone; an order set for another IMD type (3rd, 5th, ...) is read as Standard, app/imd.py three_max_order)
          .concat(three ? [R.pick('imd', 'maxOrder', 'Maximum IMD order', [{ v: 'Standard', label: 'Standard: 2nd and 3rd' }, { v: 2, label: '2nd only' }], 'imd_orders', String(I.maxOrder) === '2' || I.maxOrder === 'Standard' ? {} : asStandard(isFinite(+I.maxOrder) ? 'The ' + (+I.maxOrder === 3 ? '3rd' : I.maxOrder + 'th') + ' order' : '“' + orderName + '”', 'orders 2 and 3, including the triple beats'))] : [])
          .concat(periodic || three || I.std === 'DIM30' || I.std === 'DIM100' ? [] : [R.pick('imd', 'maxOrder', 'Maximum IMD order', (I.std !== 'SMPTE' && I.maxOrder === RP ? [{ v: RP, label: rpName, none: true, disabled: true }] : []).concat([{ v: 'Standard', label: 'Standard: ' + (I.std === 'SMPTE' ? smpteOrder + 'th' : diff || I.std === 'DIN' ? '3rd' : '5th') }], I.std === 'SMPTE' ? [{ v: RP, label: rpName + ': ' + rp120Order + 'th' }] : [], [{ v: 2, label: '2nd' }, { v: 3, label: '3rd' }, { v: 5, label: '5th' }, { v: 7, label: '7th' }, { v: 9, label: '9th' }]), 'imd_orders', reach ? { fact: reach } : I.maxOrder === RP ? asStandard('“' + orderName + '”', diff || I.std === 'DIN' ? 'orders 2 and 3' : 'orders 2 to 5') : {})])
          .concat(periodic || three || I.std === 'DIM30' || I.std === 'DIM100' ? [] : [R.pick('imd', 'sum', 'IMD summation method', diff ? ['Voltages', 'Powers'] : ['Voltages', 'Powers', 'AM only (RP120)'], 'imd_sum', diff && I.sum === 'AM only (RP120)' ? { warn: 'AM only (RP120) applies to sidebands only. Difference tones are added as powers instead, which gives a result 3 dB lower for an equal pair.' } : {})])
          .concat(diff ? [R.pick('imd', 'ccifRef', 'IMD reference', [{ v: 'Both, RMS', label: 'Both tones, RMS' }, { v: 'Both tones', label: 'Both tones, summed' }, { v: 'One tone', label: 'One tone' }], 'imd_ref', { fact: 'Relative to ' + against })] : [])
          .concat(three ? [R.pick('imd', 'ccifRef', 'IMD reference', [{ v: 'Both, RMS', label: 'All three, RMS' }, { v: 'One tone', label: 'One tone' }].concat(I.ccifRef === 'Both tones' ? [{ v: 'Both tones', label: 'All three, summed' }] : []), 'imd_ref', { lines: 'imd.ccifRef, three tones', fact: 'Relative to ' + against })] : [])
          .concat(I.std === 'Multitone' ? [R.pick('imd', 'mtHum', 'Multitone hum inclusion', ['Included', 'Left out'], 'imd_mthum', I.mtHum === 'Left out' ? { warn: 'The mains hum lines are left out of TD+N, the noise and the SNR. Use this for hum that comes from the bench and not from the device. TD+N on other analyzers includes hum.' } : {})] : [])
          .concat(sweep ? [R.pick('imd', 'dist', 'Distortion unit', ['dB', '%'], 'st_dist')] : []))),
      ];
    },
    wave(c) {
      const W = S.wave, by = W.drive === 'Output volts', rate = c.rate, top = rate * 0.05;
      const fsq = QA.binCentred(W.freq, rate, W.fft);              // as acquire plays it: off a short-period bin too
      const edgeUs = 0.34 / (0.15 * rate) * 1e6;
      const probeDbv = 20 * Math.log10(W.outVpp / (2 * Math.SQRT2));
      const sig = by ? probeDbv : 20 * Math.log10(W.vpp / (2 * Math.SQRT2));
      const sigRows = [R.pick('wave', 'shape', 'Waveform', ['Square', 'Triangle'], 'wave_shape',
        W.shape === 'Square' ? { fact: 'Edges smoothed over ' + edgeUs.toFixed(1) + ' µs at this rate' } : {}),
        R.inp('wave', 'freq', 'Generator frequency', 'Hz', 'wave_freq', W.freq > top ? { bad: 'At most ' + top + ' Hz at this rate: a square needs its 9th harmonic.' } : { fact: 'Plays ' + fsq.toFixed(fsq < 100 ? 2 : 1) + ' Hz' }),
        R.pick('wave', 'drive', 'Level control', [{ v: 'Generator', label: 'Generator' }, { v: 'Output volts', label: 'DUT output voltage' }], 'wave_drive', by && W.shape === 'Square' ? { warn: 'A sine probe first measures the device’s gain, and the generator is set from it. The step between the flat tops comes close to this voltage, and overshoot and sag add to it.' } : {})];
      // the run's own rule (app/wave.py past_the_line): the flat top (a triangle's peak) on the inputs, behind the input
      // with the most gain before it, with a square's overshoot budgeted on top
      const waveFlat = W.outVpp / 2 * Math.pow(10, QA.extMaxDb(S) / 20), waveBad = QA.waveFlatPast(waveFlat, W.shape);
      const wavePast = W.shape === 'Square' ? '. The overshoot of a square wave, allowed for at ' + Math.round(100 * QA.OVERSHOOT_BUDGET) + ' % of the step, could take the peak above 40 V, the limit for the inputs.' : ', above their limit of 40 V.';
      if (by) sigRows.push(R.inp('wave', 'outVpp', 'DUT output voltage (Vpp)', 'Vpp', 'drive', waveBad ? { bad: String(+W.outVpp) + ' V peak to peak at the device’s output puts about ' + waveFlat.toFixed(1) + ' V peak on the inputs' + wavePast }
        : { fact: (W.outVpp / 2).toFixed(3) + ' V peak · the probe starts at ' + m(QA.probeLevel(probeDbv, 80), 1) + ' dBV' }));
      else sigRows.push(R.inp('wave', 'vpp', 'Generator level (Vpp)', 'Vpp', 'wave_level', W.vpp > 2.8284 ? { bad: QA.ceiling() > 0 ? 'Above 2.828 Vpp, the highest level that can be entered here. It has the same peak as a 1 V RMS sine. To go higher, set Level control to DUT output voltage.' : 'Above 2.828 Vpp, the highest level that this project’s Generator level limit allows. The limit of 0 dBV is a peak of 1.414 V.' } : { fact: (W.vpp / 2).toFixed(3) + ' V peak' + (c.w.bal ? ' across each pair, ' + (W.vpp / 4).toFixed(3) + ' V on each leg' : '') }));
      const blockOpts = [16384, 32768, 65536, 131072, 262144].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + QA.secs(n / rate) }));
      return [
        panel('Generator', 'wave', sigRows.concat(c.outRows(NaN, by ? '' : (c.w.bal ? m(W.vpp / 2, 3) + ' V peak to peak on each leg, ' + m(W.vpp, 3) + ' V across ' + (c.w.outs.length === 2 ? 'each pair' : 'the pair') : m(W.vpp, 3) + ' V peak to peak on ' + (c.w.outs.length === 2 ? 'each OUT+' : 'OUT+') + '; OUT− open')))),
        c.inputPanel('wave', sig + 20 * Math.log10(QA.wavePeakFactor(W.shape))),   // the peak the run provokes, its range's (wave.peak_factor)
        panel('Averaging', 'wave_avg', [R.pick('wave', 'fft', 'FFT size', blockOpts, 'fft', { fact: Math.round(fsq * W.fft / rate) + ' whole periods in each block' }),
          R.pick('wave', 'avg', 'Averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: String(v) })), 'avg')]),
        panel('Display', 'wave_view', [R.pick('wave', 'view', 'Graph', ['One period', 'Rising edge', 'Falling edge'], 'wave_view')]),
      ];
    },
    tvf(c) { return stepped('tvf', c); },
    tvl(c) { return stepped('tvl', c); },
    session(c) {
      const s = S.session, info = QA.S.server.project, ui = QA.S.ui, P = QA.S.projects || {};
      const none = s.dut === 'none', LOAD_FIRST = 'Name the load first.';
      const ratedNoLoad = s.rated > 0 && s.ratedUnit !== 'V' && (!(s.load > 0) || s.ratedLoad < 0);
      // a rating in watts into the load named with it, while a recipe's step left another above: editing the rating keeps
      // it into that one, and only naming a load changes it, so the hint says which, and Rated into names the one above
      const ratedElse = s.rated > 0 && s.ratedUnit !== 'V' && s.ratedLoad > 0 && s.load > 0 && Math.abs(s.ratedLoad - s.load) > 1e-9;
      // while a recipe runs, what its run was checked against stays as it stood (the app refuses a change, 409 busy): what's
      // connected and its name, the load on the output, the rated output, its unit and the load it is into are shown, not changed, and
      // the reason is said once, above them
      const runJob = QA.jobActive(QA.S.server.job) && QA.S.server.job.kind === 'recipe' ? QA.S.server.job : null;
      const heldWhy = runJob ? 'While the sequence ' + ((runJob.recipe || {}).name || '') + ' runs, the DUT name, what’s connected, the load on its output and the rated output can’t be changed, because the run was checked against them.' : '';
      // each held field says why where it is too (its tooltip), the reason above being out of view lower down the page;
      // a held field shows its value without the box of one to type in, and a held pulldown likewise (app.css .held)
      const heldTip = runJob ? esc('Can’t be changed while the sequence ' + ((runJob.recipe || {}).name || '') + ' runs, because the run was checked against it.') : '';
      const held = (html) => (runJob ? html.replace(/<input data-set=/g, () => `<input disabled aria-disabled="true" title="${heldTip}" data-set=`).replace(/<button type="button" data-set=/g, () => `<button type="button" disabled aria-disabled="true" title="${heldTip}" data-set=`)
        .replace(/data-act="rated-into"/g, () => `data-act="rated-into" disabled aria-disabled="true" title="${heldTip}"`).replace(/<select data-part="loads"/g, () => `<select disabled aria-disabled="true" class="held" title="${heldTip}" data-part="loads"`)
        .replace(/<div class="field /g, () => `<div title="${heldTip}" class="field held `).replace(/<div class="segs /g, () => `<div title="${heldTip}" class="segs held `) : html);
      const cables = c.w.bal && c.w.balIn ? 'four cables, each output leg to the input leg of the same name' : 'two cables, OUT L+ to IN L+ and OUT R+ to IN R+, terminators on IN−';
      if (!info) return [];
      // (off while the program would refuse the close, their hovers its own words, as the bar's Projects)
      const shut = QA.S.server.closeRefused ? 'disabled ' : '';
      const recent = (QA.S.server.recent || []).filter((x) => x.path !== info.path && x.exists).slice(0, 6);
      const copyName = ui.sName !== undefined ? ui.sName : info.name + ' copy';
      const copyFolder = ui.sFolder || QA.S.server.app.dataDir;
      const armed = ui.delArm === info.path;
      // what it is: the same recipes as the new project's pulldown; a kind whose recipe isn't in the folder here is kept, and said
      const RG = QA.recipeGroups(), kindGone = !!s.kind && !QA.recipeOf(s.kind);
      const kindOpts = [{ v: '', label: 'Manual mode' }].concat(kindGone ? [{ v: s.kind, label: s.kind + ' (not in the sequence folder)', disabled: true }] : [],
        RG.canned.map((r) => ({ v: r.id, label: r.name, group: 'Built in' })), RG.own.map((r) => ({ v: r.id, label: r.name, group: 'Yours' })));
      return [
        panel('Project', 'project', [R.inp('session', 'name', 'Project name', '', 'session_name'), R.inp('session', 'operator', 'Operator', '', 'session_operator'), R.area('session', 'notes', 'Notes', 'session_notes'),
          R.txt('Created', (info.created || '').replace('T', ' ') + ' · ' + info.runs + ' run' + (info.runs === 1 ? '' : 's'), 'var(--text-2)', 'project_created'),
          R.txt('Location', baseName(info.path), 'var(--text-2)', 'session_saved', null, reveal(info.path)),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Close project', 'project-close', `${shut}title="${esc(QA.closeTip('Closes this project and shows the Projects page.'))}"`)}${armed ? R.button('Click again: delete it and its ' + info.runs + ' run' + (info.runs === 1 ? '' : 's'), 'project-delete', '', 'danger') : R.button('Delete', 'project-delete', 'title="Moves the project and its runs to the Trash, after a second click"')}</div></div>`]),
        panel('Device under test', 'session_dut', [R.pick('session', 'kind', 'Test sequence', kindOpts, 'session_kind', kindGone ? { warn: 'Its sequence isn’t in the sequence folder on this Mac: it comes back when the file does.' } : {}), ...(runJob ? [`<div class="row">${partOf('warn', heldWhy)}</div>`] : []), held(R.pick('session', 'dut', 'Test configuration', [{ v: 'none', label: 'Loopback' }, { v: 'device', label: 'DUT' }, { v: 'jig', label: 'Impedance jig' }], 'session_dut', none ? { fact: 'Cables only: ' + cables } : {}))]
          .concat(none ? [R.txt('Signal path configuration', (c.w.mixed ? 'mixed' : c.w.out) + ', ' + (c.w.outs.length === 2 ? 'both channels' : 'one channel') + ' (Signal path)', 'var(--text-2)', 'wiring'), ceilRow()]
            : s.dut === 'jig' ? [R.inp('session', 'device', 'DUT name', '', 'session_device'), R.inp('session', 'rs', 'Jig series resistance', 'Ω', 'imp_rs')]
            : [held(R.inp('session', 'device', 'DUT name', '', 'session_device')), R.inp('session', 'model', 'Model or build', '', 'session_model'), R.inp('session', 'serial', 'Serial number', '', 'session_serial'), R.inp('session', 'tubes', 'Valve or op-amp types', '', 'session_tubes'),
              held(R.inp('session', 'load', 'Load impedance', 'Ω', 'load_ohms', s.load > 0 ? { fact: 'Power is calculated into ' + s.load + ' Ω' } : { warn: 'None named: the analyzer’s input is the only load. Output power, and setting the level in watts, need one.' }, (v) => (v > 0 ? String(v) : '0'))),
              R.inp('session', 'loadWatts', 'Load power rating', 'W', 'load_rating', !(s.load > 0) ? { warn: LOAD_FIRST } : s.loadWatts > 0 ? { fact: overRating(m(Math.sqrt(s.loadWatts * s.load), 2)) } : { warn: 'With a rating, the app checks the output against it and stops on an overload it finds; the load can still be overdriven.' }, (v) => (v > 0 ? String(v) : '0')),
              R.inp('session', 'loadTol', 'Load impedance tolerance', '%', 'load_ohms', !(s.load > 0) ? { warn: LOAD_FIRST } : +s.loadTol > 0 ? { fact: 'Power is uncertain by ±' + m(Math.abs(10 * Math.log10(1 + s.loadTol / 100)), 2) + ' dB' } : {}),
              // the device's rated output, as its maker states it: results are stated against it (SNR, maximum output, power bandwidth, headroom).
              // A rating in watts with no load to put them into: none named, or none named when a recipe's step connected the
              // one above (ratedLoad -1), which never stands in for it; a button names that one as the rating's, as it does
              // while the rating is into the load named with it and a step left another above (ratedElse)
              held(R.inp('session', 'rated', 'DUT rated output', s.ratedUnit === 'V' || s.ratedUnit === 'mW' ? s.ratedUnit : 'W', 'rated', ratedNoLoad ? { warn: (s.ratedUnit === 'mW' ? 'Milliwatts' : 'Watts') + (s.load > 0 ? ' need the load they’re into, and the ' + s.load + ' Ω above was connected by a sequence’s step, which doesn’t stand in for it: name the load the rating is into, or give the rating in volts.' : ' need the load above: name it, or give the rating in volts.') }
                : { fact: ratedElse ? 'Into the ' + s.ratedLoad + ' Ω named with it: the ' + s.load + ' Ω above was connected by a sequence’s step.' + (runJob ? '' : ' Naming a load puts the rating into it; Rated into ' + s.load + ' Ω names that one.') : '',
                  warn: runJob && s.rated > 0 ? 'Held while the sequence runs: stop it to change it.' : '' })),
              ...((ratedNoLoad && s.load > 0) || ratedElse ? [held(`<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Rated into ' + s.load + ' Ω', 'rated-into', 'title="The rating is into the load above"')}</div></div>`)] : []),
              held(R.pick('session', 'ratedUnit', 'DUT rated output unit', ['W', 'mW', 'V'], 'rated')),
              held(partsRow('loads')), ceilRow()]),
          [none ? 'Loopback' : 'Device', 'var(--accent-weak)', 'var(--accent)']),
        panel('Save a copy', 'project_copy', [
          `<div class="row"${fitAttr(1)}><div class="row-label"><label class="rl" for="sName">Name</label>${QA.infoBtn('project_copy', 'About the name of the copy', { name: 'Name of the copy' })}</div><div class="field"><input type="text" id="sName" data-ui="sName" value="${esc(copyName)}" autocomplete="off" spellcheck="false"${QA.showWhy() ? ' aria-describedby="s-h-sname"' : ''}></div>${rowWhy('sName', 's-h-sname')}</div>`,
          R.txt('Copy saved to', baseName(copyFolder), 'var(--text-2)', 'project_copy', null, known(copyFolder) ? reveal(copyFolder) : ''),
          `<div class="row"><div class="row-label"><label class="rl"><input type="checkbox" data-ui-check="sRuns"${QA.showWhy() ? ' aria-describedby="s-h-sruns"' : ''} ${ui.sRuns === false ? '' : 'checked'}> With its runs</label>${QA.infoBtn('project_copy', 'About copying the runs', { name: 'With its runs' })}</div>${rowWhy('sRuns', 's-h-sruns')}</div>`,
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Another folder', 'project-browse', 'data-key="sFolder"')}${R.button('Save as a copy', 'project-saveas', 'title="Copy it and carry on in the copy; this one stays as it is"')}</div></div>`]),
        panel('Runs between projects', 'runs_xfer', [
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Export runs', 'xfer-export', 'title="Choose runs and write them, recordings and all, to one file"' + (QA.runs().length ? '' : ' disabled'))}${R.button('Import from a file', 'xfer-import', 'title="A runs archive, or a project exported as a .zip"')}${R.button('Import from a project', 'xfer-import-folder', 'title="A project folder (Name.qa403) on this Mac"')}</div></div>`]),
        panel('Settings & sharing', 'project_setup', [
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Export all project settings', 'setup-export')}${R.button('Import all project settings', 'setup-import', 'title="Replaces the settings of this project with those in the file"')}</div></div>`,
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Export the project (.zip)', 'project-export')}</div></div>`]),
        panel('Other projects', 'project', [
          actRow('On startup', 'on_startup', 'pref-open-last', !!(QA.S.server.prefs || P.prefs || {}).openLastAtStart, [{ v: false, label: 'Projects' }, { v: true, label: 'Last project' }], 'openLast', 's-h-startup')]
          .concat(recent.map((x) => `<div class="row"><button type="button" class="nav-item" data-act="project-open" data-path="${esc(x.path)}" title="${esc(x.path)}"><span class="grow"><b>${esc(x.name)}</b><small>opened ${esc((x.opened || '').replace('T', ' ').slice(0, 16))}</small></span></button></div>`))
          .concat([`<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Browse / Open Recent Project', 'projects-browse')}${R.button('New project', 'project-close', `${shut}title="${esc(QA.closeTip('Closes this project and shows the Projects page, where you make a new one.'))}"`)}</div></div>`])),
        panel('Hookup checks', 'session_check', [R.txt('Hookup confirmation', ((hk) => (hk.confirmed ? 'Hookup confirmed ' + (hk.confirmedAt || '').slice(11, 16) : 'Not confirmed: asked for before anything plays'))(QA.S.server.hookup || {}), 'var(--text)', 'hookup')]),
      ];
    },
    analyzer(c) {
      const A = S.analyzer, st = QA.S.server.analyzer, c384 = QA.c384State();
      // (0.54.0) with no project open: what belongs to the analyzer and the program. A setting a project saves is not here,
      // as opening one puts back its own (Controller._switch): said in one line, naming exactly what is left out
      const bare = !!QA.place();
      const follows = (QA.S.server.prefs || {}).followRuns !== false;
      const rateHint = { fact: 'Reads up to ' + QA.hzShort(0.45 * A.rate), warn: A.rate === 384000 ? 'Measurements reach 172.8 kHz. The generator is silent at this rate, so only the measurements that listen run.' : '' };
      const out = [
        // this unit's own figures, the baseline beside the characterisation so they can't be mistaken for each other
        // (the owner, 25 November): per unit, not per project, so here under Hardware
        panel('Analyzer characterisation', 'characterise', [QA.charRows()]),
        panel('Connection', 'analyzer', [R.txt('Analyzer', st.connected ? (st.demo ? 'Demo mode (simulated)' : 'QuantAsylum QA403 · serial ' + st.serial) : 'Not connected', st.connected ? 'var(--text)' : 'var(--danger)', 'analyzer'),
          R.txt('USB link', st.connected ? (st.demo ? 'Not used in demo mode' : 'USB high speed, straight from the Mac' + (st.linkError ? ' · ⚠ ' + st.linkError : '')) : (st.error || 'Plug in the QA403, then press Connect the QA403.'), st.linkError ? 'var(--warn)' : 'var(--text-2)', 'link'),
          ...(st.connected ? [R.txt('Firmware', st.firmware != null ? String(st.firmware) + (st.demo ? ' (simulated)' : '') : '—', 'var(--text-2)', 'telemetry'),
            R.txt('USB supply', st.telemetry ? st.telemetry.usbVolts.toFixed(2) + ' V · ' + st.telemetry.usbMilliamps + ' mA' + (st.demo ? ' (simulated)' : '') : '—', 'var(--text-2)', 'telemetry'),
            R.txt('Temperature', st.telemetry ? (st.telemetry.temperatureC >= 45 ? '⚠ ' : '') + st.telemetry.temperatureC.toFixed(1) + ' °C' + (st.demo ? ' (simulated)' : '') : '—', st.telemetry && st.telemetry.temperatureC >= 45 ? 'var(--warn)' : 'var(--text-2)', 'telemetry')] : []),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${st.connected ? R.button('Disconnect', 'disconnect') : R.button('Connect the QA403', 'connect', 'title="Opens the QA403 on USB; Demo mode turns off"') + R.button('Connect in demo mode', 'connect-demo', 'title="Opens the simulated analyzer; Demo mode turns on"')}</div></div>`,
          bare ? '' : R.pick('analyzer', 'reconnect', 'Automatic reconnection', [{ v: 'On', label: 'Reconnect automatically' }, { v: 'Off', label: 'Notify only' }], 'reconnect')],
          [st.connected ? (st.demo ? 'Demo' : 'Connected') : 'Not connected', st.connected ? (st.demo ? 'var(--warn-weak)' : 'var(--ok-weak)') : 'var(--danger-weak)', st.connected ? (st.demo ? 'var(--warn)' : 'var(--ok)') : 'var(--danger)']),
        // 384 kHz, capture only, is the bar's fourth choice (the owner, 19 December 2026), always there: greyed out with
        // the reason until this analyzer's own 384 kHz check has passed in both parts, the way to the check beside it;
        // chosen, it writes what the switch it replaced wrote: the rate, and 384 kHz capture on
        bare ? '' : panel('Analyzer sample rate', 'rate', [R.pick('analyzer', 'rate', 'Analyzer sample rate', [48000, 96000, 192000].map((r) => ({ v: r, label: r / 1000 + ' kHz', patch: { analyzer: { rate: r, capture384: 'Off' } } })).concat([
          c384.available ? { v: 384000, label: C384_CHOICE, tip: 'Measurements reach 172.8 kHz; nothing plays at this rate.', patch: { analyzer: { rate: 384000, capture384: 'On' } } } : { v: 384000, label: C384_CHOICE, off: QA.reDay(c384.words) + '. ' + C384_WHEN, offSaid: C384_CHOICE + ' is greyed out: ' + QA.lowerFirst(QA.reDay(c384.words)) + '. ' + C384_WHEN }]), 'rate',
          rateHint,
          // (greyed: why, in view under the bar (R.pick), and the way to the check under that)
          c384.available || c384.case === 'noAnalyzer' ? '' : `<div class="c384-why">${R.button('Go to the 384 kHz check', 'c384-go', 'title="The check that makes 384 kHz selectable"')}</div>`),
          // Measured (the default): this unit's own clock time at the rate in use, timed by Characterise's Sample-rate
          // settling time (or a script); the line says the wait in force and where it comes from (QA.rateWaitWords)
          R.pick('analyzer', 'relock', 'Sample-rate settling time', [{ v: 'Measured', label: 'Measured' }, { v: 0, label: 'Don’t wait' }, { v: 20, label: '20 s' }, { v: 45, label: '45 s' }, { v: 60, label: '60 s' }], 'relock',
            QA.rateWait(st.connected ? st.rateWait : null, A))]
          .concat(st.connected && QA.left(st.clockSettling) > 0 ? [R.txt('Sample clock', 'Settling after the rate change: ' + QA.leftSecs(st.clockSettling) + ' s to go', 'var(--warn)', 'relock')] : [])),
        panel('384 kHz check', 'check384', c384Rows()),
        bare ? '' : panel('Generator safety', 'ceiling', [ceilText('var(--text)'),
          R.pick('analyzer', 'outRange', 'Generator output range', [{ v: 'Auto', label: 'Auto' }, { v: -12, label: '−12 dBV, pinned' }, { v: -2, label: '−2 dBV, pinned' }, { v: 8, label: '+8 dBV, pinned' }, { v: 18, label: '+18 dBV, pinned' }], 'out_range',
            A.outRange === 'Auto' ? {} : { warn: 'Stays on ' + (A.outRange > 0 ? '+' : '') + A.outRange + ' dBV: no clicks in a sweep; a signal that doesn’t fit is refused.' }),
          R.pick('analyzer', 'idle', 'Idle output', [{ v: 'Off', label: 'Generator off' }, { v: 'Keep playing', label: 'Generator on' }], 'idle', A.idle === 'Off' ? {} : { warn: 'The Level & distortion tone carries on after a run; the output pill stays red.' })]),
        bare ? '' : panel('Analyzer settling', 'settle', [R.pick('analyzer', 'settle', 'Range settling time', [{ v: 'Measured', label: 'Measured' }, { v: 0.1, label: '0.1 s' }, { v: 0.3, label: '0.3 s' }, { v: 1, label: '1 s' }, { v: 2, label: '2 s' }], 'settle',
          A.settle !== 'Measured' && A.settle <= 0.1 ? { warn: 'Quick; the DC is still settling, which shows below 20 Hz.' } : {})]),
        panel('Demo mode', 'demo', [R.pick('analyzer', 'demo', 'Demo mode', [{ v: false, label: 'Off' }, { v: true, label: 'On' }], 'demo')]
          .concat(A.demo && !bare ? [R.pick('analyzer', 'demoDevice', 'Demo device', ['Loopback', 'Line stage', 'Push-pull amp', 'Single-ended amp', 'Feedback loop', 'Loudspeaker driver'].map((v) => ({ v, label: { 'Loopback': 'Loopback', 'Line stage': 'Valve line stage', 'Push-pull amp': 'Push-pull amplifier', 'Single-ended amp': 'Single-ended amplifier', 'Feedback loop': 'Feedback loop', 'Loudspeaker driver': 'Loudspeaker driver' }[v] })), 'demo_device')] : [])),
        panel('Diagnostics', 'diagnostics', [`<div class="row">${partOf('warn', 'Look inside before you send it: it holds your project’s names and notes.')}</div>`,
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Make a diagnostics bundle', 'diag-bundle')}</div></div>`]),
        panel('Scripts and the API', 'api_follow', [R.txt('API address', location.origin + '/api/v1', 'var(--text)', 'api'),
          R.txt('Projects folder', baseName((QA.S.server.app || {}).dataDir), 'var(--text-2)', 'projects_folder', null, reveal((QA.S.server.app || {}).dataDir)), R.txt('Version', (QA.S.server.app || {}).version || '', 'var(--text-2)', 'app_version'),
          actRow('Script and sequence runs', 'follow_runs', 'pref-follow', follows, [{ v: true, label: 'Follow' }, { v: false, label: 'Stay' }], 'follow', 's-h-pref-follow')],
          [follows ? 'Follows' : 'Stays', follows ? 'var(--accent-weak)' : 'transparent', follows ? 'var(--accent)' : 'var(--text-3)']),
        // (what was found: said whether or not its line over the page was closed)
        panel('New releases', 'new_releases', [actRow('Check at startup', 'new_releases', 'pref-release', (QA.S.server.prefs || {}).checkForRelease !== false, [{ v: true, label: 'On' }, { v: false, label: 'Off' }], 'newRelease', 's-h-release',
          QA.releaseWords() ? QA.releaseWords() + '.' : '')]),
        panel('Appearance', 'appearance', [
          actRow('Appearance', 'appearance', 'theme', QA.S.ui.theme, [{ v: 'dark', label: 'Dark' }, { v: 'light', label: 'Light' }, { v: 'auto', label: 'Auto' }], 'theme', 's-h-appearance', QA.S.ui.theme === 'auto' ? 'Follows the Mac' : ''),
          actRow('Date format', 'date_format', 'dates', QA.S.ui.dates, [{ v: 'Auto', label: 'System setting' }, { v: 'ISO', label: '2026-11-11' }, { v: 'Day first', label: '11 Nov 2026' }, { v: 'Month first', label: 'Nov 11, 2026' }], 'dates', 's-h-dates', 'Today is ' + QA.fmtDay(new Date().toISOString(), true))]),
        panel('Front panel', 'front', [R.txt('Run light', 'On while the analyzer is measuring', 'var(--text)', 'front'), R.txt('Atten light', 'On from +24 dBV up', 'var(--text)', 'front'), R.txt('Link light', 'On while connected', 'var(--text)', 'front')]),
      ];
      return bare ? [QA.reopenRow(), `<p class="place-note muted">${esc(NEEDS_PROJECT)}</p>`].concat(out.filter(Boolean)) : out;
    },
    signal(c) {
      const w = c.w, lv = S.thd.level;
      const played = (ch) => w.outs.indexOf(ch) >= 0;
      const pins = [];
      ['L', 'R'].forEach((ch) => {
        const side = ch === 'L' ? 'left' : 'right';
        // (a DAC fed digitally: what a DAC run connects, its outputs to the inputs and the analyzer's outputs unused)
        const dg = QA.isDigital(S), who = dg ? 'DAC ' : 'Device ';
        pins.push(['OUT ' + ch + '+', dg ? 'Not used by a DAC run' : !played(ch) ? 'Open: this channel doesn’t play' : w.bal ? 'Device ' + side + ' input + (XLR pin 2)' : 'Device ' + side + ' input']);
        pins.push(['OUT ' + ch + '−', !dg && played(ch) && w.bal ? 'Device ' + side + ' input − (XLR pin 3)' : dg ? 'Not used by a DAC run' : 'Open']);
        pins.push(['IN ' + ch + '+', w.balIn ? who + side + ' output, hot (+)' : who + side + ' output, hot']);
        pins.push(['IN ' + ch + '−', w.balIn ? who + side + ' output − (cold; its common if unbalanced)' : '50 Ω terminator']);
      });
      pins.push(['Shells', (QA.isDigital(S) ? 'DAC ground' : 'Device ground') + (w.bal && !QA.isDigital(S) ? ' (XLR pin 1)' : '')]);        // pin 1 only where the outputs go to an XLR input
      const s = S.session;
      const dut = s.dut === 'none' ? (w.bal && w.balIn ? 'None: four cables, each output leg to the input leg of the same name' : 'None: OUT L+ to IN L+ and OUT R+ to IN R+, terminators on IN−')
        : [s.device || 'A device', s.tubes, s.model].filter(Boolean).join(' · ');
      return [
        panel('Wiring', 'wiring', [R.pick('path', 'mode', 'Signal path configuration', c.modeOpts, 'wiring', c.wired(false))], [w.mixed ? 'Mixed' : S.path.mode, 'var(--accent-weak)', 'var(--accent)']),
        panel('Generator outputs', 'generator', [w.mixed ? R.pick('path', 'out', 'Generator output configuration', ['Unbalanced', 'Balanced'], 'wiring') : R.txt('Generator output configuration', (w.bal ? 'Balanced' : 'Unbalanced') + ', from Wiring', 'var(--text-2)', 'wiring'),
          R.pick('path', 'chan', 'Generator channels', ['Left', 'Right', 'Both'], 'channels'),
          R.txt('Generator signal', QA.isDigital(S) ? 'nothing from the analyzer: the DAC plays its own signals' : S.thd.wave !== 'Sine' ? 'nothing: listen only' : ((dr) => (dr && !dr.err ? QA.hzShort(S.thd.freq) + ' for ' + dr.text + ' out, the generator set from the gain read first'
            : dr ? QA.hzShort(S.thd.freq) + ', set at the output: ' + dr.err : QA.hzShort(S.thd.freq) + ' at ' + m(lv, 1) + ' dBV at the device'))(QA.drive('thd', S)), 'var(--text)', 'gen_signal'),
          R.txt('Generator output', QA.isDigital(S) ? 'silent while a DAC run plays' : ((dr) => (S.thd.wave === 'Sine' && dr && !dr.err ? 'set from the gain read first, for ' + dr.text + ' out' : c.legText(lv)))(QA.drive('thd', S)), 'var(--text-2)', 'legs'),
          ...(S.session.dut === 'jig' ? [] : [R.inp('path', 'pad', 'External attenuation', 'dB', 'pad', +S.path.pad > 0
            ? { warn: 'Every level is the device’s, after the attenuator: the analyzer plays ' + m(+S.path.pad, +S.path.pad % 1 ? 1 : 0) + ' dB more, ' + (+Math.pow(10, +S.path.pad / 20).toPrecision(3)) + ' times the voltage, and can give the device ' + QA.sg(c.outLimit, 1) + ' dBV at most. The hookup check asks whether it is fitted.' } : {})]),
          ceilText('var(--text-2)')], [w.bal ? 'Balanced' : 'Unbalanced', w.bal ? 'var(--accent-weak)' : 'transparent', w.bal ? 'var(--accent)' : 'var(--text-3)']),
        panel('Analyzer inputs', 'input', [w.mixed ? R.pick('path', 'in', 'Analyzer input configuration', ['Unbalanced', 'Balanced'], 'measures') : R.txt('Analyzer input configuration', (w.balIn ? 'Balanced' : 'Unbalanced') + ', from Wiring', 'var(--text-2)', 'measures'),
          R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures'),
          // (0.52.0) one value: the one Output & input impedance and Impedance take off their results (their own setting)
          ((zr, ir) => R.txt('Analyzer input impedance', QA.rinWords(zr) + ', each channel' + (ir !== zr ? '; Impedance takes ' + QA.rinWords(ir) : ''), 'var(--text-3)', 'load'))(+S.zout.rin, +S.imp.rin),
          R.inp('path', 'extMaxV', 'Divider voltage rating (RMS)', 'V', 'ext_max', S.path.extMaxV > 0 && (S.path.extL < 0 || S.path.extR < 0) ? { fact: overRating(S.path.extMaxV) } : { [S.path.extMaxV > 0 ? 'warn' : 'fact']: 'Used only when Probe / preamp gain is negative.' }, (v) => (v > 0 ? String(v) : '0')),
          partsRow('dividers'),
          R.inp('path', 'extL', 'Probe / preamp gain (L)', 'dB', 'ext_in'), R.inp('path', 'extR', 'Probe / preamp gain (R)', 'dB', 'ext_in',
            !(S.path.extL || S.path.extR) ? {} : { fact: QA.sg(-S.path.extL, 1) + ' dB added to results on IN L' + (S.path.extL === S.path.extR ? ' and on IN R' : ', ' + QA.sg(-S.path.extR, 1) + ' dB on IN R') })], [w.balIn ? 'Balanced' : 'Unbalanced', w.balIn ? 'var(--accent-weak)' : 'transparent', w.balIn ? 'var(--accent)' : 'var(--text-3)']),
        panel('Generator reference', 'gen_ref', [R.pick('path', 'genUnit', 'Generator level unit', [{ v: 'dBV', label: 'dBV', tip: 'dB against 1 V RMS at the device' }, { v: 'dBrG', label: 'dBrG', tip: 'dB against the generator reference set below' }], 'gen_ref'),
          R.inp('path', 'genRef', 'dBrG reference', 'dBV', 'gen_ref', { fact: QA.volts(S.path.genRef) + ' RMS at the device' }),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Use the Level & distortion run’s level', 'genref-from-run', (QA.S.server.current && QA.S.server.current.thd ? 'title="The level the Level &amp; distortion page’s run played: after a run set at the output, the drive that gave that output"' : 'title="No Level &amp; distortion run yet: run it first" disabled'))}</div></div>`]),
        panel('Pin assignments', 'pins', pins.map((p) => R.txt(p[0], p[1], '', 'pins'))),
        panel('Device under test', 'dut', [R.txt('Connected DUT', dut, 'var(--text)', 'session_dut'), R.txt('High voltage', '⚠ Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated for it.', 'var(--warn)', 'dut')]),
      ];
    },
  };

  function stepped(kind, c) {
    const F = S[kind], tvf = kind === 'tvf';
    const plan = QA.stepPoints(F, kind), n = plan.length;
    const dr = QA.drive(kind);
    const top = dr ? NaN : n ? Math.max.apply(null, tvf ? [F.level] : plan) : NaN;
    const sig = dr ? dr.targetDbv : top;
    const time = isFinite(QA.estimate(kind)) ? '≈ ' + QA.secs(QA.estimate(kind)) : '';
    const ptsOpts = [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }, { v: '12', label: '12 per octave' }, { v: '10', label: '10 steps' }, { v: '31', label: '31 steps' },
      { v: 'PPO', label: 'Points per octave' }, { v: 'N', label: 'Number of points' }, { v: 'Custom', label: 'Custom list' }];
    const ownPts = tvf && F.pts === 'Custom';
    // (the number of points, for Any number of steps: inside the Sweep points row)
    const countIn = tvf && F.pts === 'N' ? nest(R.inp('tvf', 'count', '', '', null), 'Sweep points') : '';
    const lh = c.levelHint(top);
    const outside = tvf && F.source === 'Outside source';
    // (the sweep's own source: on the page it is one of the four choices of the Signal source row above, sweepSource;
    // in the sequence editor, where a step sets tvf.source alone and the project's source is not the step's, its own row)
    const srcRow = cr ? [R.pick('tvf', 'source', 'Signal source', ['The analyzer', 'Outside source'], 'st_outside')] : [];
    // (a DAC run takes AES17's grid from 20 Hz to the band edge, adding to a list of your own (app.dacsource,
    // SWEEP_WHOLE_WORDS and SWEEP_ADDED_WORDS say it in the run): no count of the analogue plan's tones for it)
    const dp = tvf ? QA.dacPlan('tvf', S, cr) : null;
    const ptsHint = !tvf ? {} : QA.isDigital(S) ? c.fromDac(dp, F, true) : n ? tonesFact(plan)
      : { bad: ownPts ? 'Check the list.' : 'Check Start frequency and Stop frequency' + (F.pts === 'PPO' || F.pts === 'N' ? ', and the number: 400 steps at most.' : '.') };
    const listRow = () => R.inp('tvf', 'list', 'Frequencies', 'Hz', 'points', !QA.parseList(F.list) ? { bad: NOT_A_NUMBER } : QA.isDigital(S) ? c.fromDac(dp, F, true) : {});
    const isoPts = F.pts === 'ISO' || F.pts === 'ISO3';
    const spacingRow = () => (isoDac('tvf') || isoPts ? offRow(R.pick('tvf', 'spacing', 'Spacing', ['Log', 'Linear'], 'spacing', isoDac('tvf') && S.dac.format === 'DSD' ? { warn: 'Not used: a DAC run that plays DSD has its own octave points.' }
      : F.pts === 'Custom' ? { warn: 'Not used: your list is played as written.' } : { fact: 'Not used: the ISO frequencies already have log spacing.' })) : R.pick('tvf', 'spacing', 'Spacing', ['Log', 'Linear'], 'spacing'));
    const perOctRow = () => R.inp('tvf', 'perOct', 'Points per octave', '', 'points');
    const planRows = tvf ? (ownPts ? [] : startStop('tvf')).concat([
      R.pick('tvf', 'pts', 'Sweep points', ptsOpts, 'points', ptsHint, countIn)], F.pts === 'PPO' ? [perOctRow()] : [], [ownPts ? listRow() : spacingRow()]) : [];
    const sweepRows = tvf ? srcRow.concat(ownPts ? [] : startStop('tvf')).concat([
      R.pick('tvf', 'pts', 'Sweep points', ptsOpts, 'points', ptsHint, countIn),
      R.pick('tvf', 'emph', 'Generator EQ', [{ v: 'None', label: 'Flat' }, { v: 'RIAA inv', label: 'Inverse RIAA' }], 'fr_emph', c.shaped(F, true))],
      F.pts === 'PPO' ? [perOctRow()] : [], [ownPts ? listRow() : spacingRow(),
      ...c.driveRows('tvf')]).concat(dr && F.emph !== 'RIAA inv' ? [R.pick('tvf', 'regulate', 'Output regulation', ['Off', 'On'], 'st_regulate', F.regulate === 'On' ? { fact: 'At each step the generator is moved until the output is back within 0.1 dB of the target, up to the ceiling: for a device whose gain changes across the band.' } : {})] : []).concat(dr ? [R.pick('tvf', 'approach', 'Generator level increments', ['Normal', 'Careful'], 'st_approach')] : []).concat(dr ? [] : [R.inp('tvf', 'level', 'Generator level', 'dBV', 'gen_level', lh, (v) => m(v, 1))])
      : [R.inp('tvl', 'freq', 'Generator frequency', 'Hz', 'st_freq'),
        ...c.driveRows('tvl'),
        // (a list of one's own: the field inside the Levels row, after Level control, which says what the levels are)
        R.pick('tvl', 'plan', 'Sweep levels', [{ v: 'Steps', label: 'Uniform steps' }, { v: 'Custom', label: 'Custom list' }], 'st_levels', {},
          F.plan === 'Custom' ? nest(R.inp('tvl', 'list', '', dr ? dr.unit : 'dBV', null, !n || (dr && QA.badLevelList(F)) ? { bad: 'The list is not valid. Enter numbers' + (dr ? ' above 0' : '') + ', with commas or spaces between them.' }
            : top > 0 ? { bad: n + ' levels: the top one is above 0 dBV, the most a level typed here may be.' } : { fact: levelsFact(n, dr) }), 'Level list') : '')].concat(dr || F.plan === 'Custom' ? [] : [
        R.inp('tvl', 'from', 'Start generator level', 'dBV', 'gen_level', {}, (v) => m(v, 1)),
        R.inp('tvl', 'to', 'Stop generator level', 'dBV', 'gen_level', top > 0 ? { bad: QA.over0() } : isFinite(top) ? { fact: 'Up to ' + vt(top) + ' RMS at the device' } : {}, (v) => m(v, 1))], [
        ...(F.plan === 'Custom' ? [] : [R.inp('tvl', 'step', 'Step size', 'dB', 'st_step', n ? { fact: levelsFact(n, dr) } : { bad: dr && dr.err ? 'The steps cannot be worked out without the load. Enter it on the Project page.' : 'A sweep takes at most 400 steps. Enter a larger step size.' })]),
        R.pick('tvl', 'stopAt', 'THD+N stop threshold', [{ v: 'Off', label: 'Off' }, { v: 1, label: '1 %' }, { v: 3, label: '3 %' }, { v: 10, label: '10 %' }], 'st_stop',
          F.stopAt !== 'Off' ? { fact: 'Stops at the first step above ' + F.stopAt + ' % (' + m(20 * Math.log10(F.stopAt / 100), 0) + ' dB), before the device clips hard.' } : dr ? { warn: 'Runs to the end whatever the distortion: for an amplifier, a stop at 3 % or 10 % spares it hard clipping.' } : {})]);
    const showOpts = ((QA.S.schema && QA.S.schema.groups[kind].show.choices) || ['THD+N']).map((v) => ({ v, label: QA.VIEW_WORDS[v] || v }));
    const perStep = F.avg > 1 ? { fact: F.avg + ' blocks per step, ' + F.avg + ' × the time' } : {};
    if (QA.isDigital(S)) {
      // a DAC plays the sweep: of this panel it reads the frequencies alone (a level sweep, none); its levels are the test's
      return (tvf ? [panel('Sweep', 'stepped', planRows.concat([dacLevels()]), time ? [time] : null)] : []).concat(
        [panel('Each step', 'stepped', [c.rangeRow(kind, sig), R.pick(kind, 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft')]),
          c.bandPanel(kind), panel('Display', 'st_show', [R.pick(kind, 'show', 'Graph', ((QA.S.schema && QA.S.schema.groups[kind].show.choices) || ['THD+N']).map((v) => ({ v, label: QA.VIEW_WORDS[v] || v })), 'st_show')])]);
    }
    const panels = [
      panel('Sweep', 'stepped', sweepRows.concat([(() => {
        const l = QA.parseList(F.nest), k = l ? l.length : 0, unit = tvf ? (dr ? dr.unit : 'dBV') : 'Hz';
        return R.inp(kind, 'nest', tvf ? 'Nested sweep levels' : 'Nested sweep frequencies', unit, 'st_nest',
          !l ? { bad: NOT_A_NUMBER } : k > 4 ? { bad: 'Four at most.' } : k ? { fact: (k + 1) + ' sweeps in one run' } : {});
      })()], c.outRows(top, '', !tvf)), time ? [time] : null),
      panel('Each step', 'stepped', [c.rangeRow(kind, sig), c.dwellRow(kind), c.settleRow(kind),
        R.pick(kind, 'floor', 'Noise-floor trace', ['On', 'Off'], 'sweep_floor'),
        R.pick(kind, 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft'),
        ...(tvf ? [R.pick('tvf', 'fftMode', 'FFT size mode', ['Fixed', 'Adaptive'], 'st_adapt', F.fftMode !== 'Adaptive' ? {} : (() => { const big = plan.filter((f) => QA.adaptN(f, F.fft) > F.fft);
          return { fact: big.length ? big.length + ' low-frequency step' + (big.length > 1 ? 's use' : ' uses') + ' up to ' + QA.kpts(QA.adaptN(Math.min.apply(null, plan), F.fft)) : 'No step needs more than ' + QA.kpts(+F.fft) }; })())] : []),
        R.pick(kind, 'avg', 'Averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: v === 1 ? 'None' : String(v) })), 'st_avg', perStep),
        c.winRow(kind, {}, tvf && F.fftMode === 'Adaptive' ? Math.max(...plan.map((f) => QA.adaptN(f, F.fft))) : 0), R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
      c.bandPanel(kind),
      panel('Display', 'st_show', [R.pick(kind, 'show', 'Graph', showOpts, 'st_show'),
        R.pick(kind, 'dist', 'Distortion unit', tvf ? ['dB', '%'] : ['dB', '%', 'dBV'], 'st_dist')].concat(tvf ? [] : [
        R.pick('tvl', 'xAxis', 'X-axis', ['As set', 'Generator level', 'Output level', 'Output volts', 'Output watts'], 'st_xaxis',
          F.show === 'Output level' ? { warn: 'Output level is always drawn against the generator.' }
            : F.xAxis === 'Output watts' && !(S.session.load > 0) ? { warn: 'Watts need the load, named on the Project page: volts until then.' } : {})])),
    ];
    if (!outside) return panels;
    // the tones come from outside: what to listen for, each step's reading, and a test file of this sweep's tones
    const LEAKY = ['Rectangle', 'Bartlett', 'Hamming', 'Hann', 'Flat top'], need = QA.outsideNeed(F), leaky = LEAKY.indexOf(F.win) >= 0, calm = QA.winLeastLeak('tvf', LEAKY);
    const short = +F.fileTone < need;
    return [
      panel('Sweep', 'st_outside', srcRow.concat([
        R.inp('tvf', 'listen', 'Acquisition timeout', 's', 'st_outside'),
        R.inp('tvf', 'quiet', 'Silence timeout', 's', 'st_outside'),
        R.inp('tvf', 'silence', 'Silence threshold', 'dBV', 'st_outside', {}, (v) => String(v).replace(/^-/, '−')),
        R.inp('tvf', 'ref', 'Reference frequency', 'Hz', 'st_outside'),
        R.txt('Minimum tone duration', m(need, 1) + ' s or more: shorter ones are passed over, and one that ends is cut where it ended (the next tone, or silence, is never read into it). A smaller FFT size or fewer averages need less.', 'var(--text-2)', 'st_outside')]),
        ['up to ' + QA.secs(+F.listen)]),
      panel('Each step', 'stepped', [c.rangeRow('tvf'),
        R.pick('tvf', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft'),
        R.pick('tvf', 'avg', 'Averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: v === 1 ? 'None' : String(v) })), 'st_avg', perStep),
        R.pick('tvf', 'fit', 'Resample to FFT bin', [{ v: 'Resample', label: 'On' }, { v: 'Window', label: 'Off' }], 'fit_resample'),
        c.winRow('tvf', F.fit === 'Window' && leaky ? { warn: 'An outside source’s tones fall between the bins, and this window’s skirts read as noise: ' + (calm ? 'choose ' + calm + ', recommended' + (WIN_JOBS[calm] ? ' for ' + WIN_JOBS[calm] : '') + '.' : 'choose a window whose skirts fall further.') } : F.fit !== 'Window' && F.win === 'Rectangle' ? { warn: c.NO_WINDOW } : {}),
        R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
      panels[2], panels[3],
      panel('Test file', 'st_testfile', planRows.concat([
        R.pick('tvf', 'fileRate', 'Test file: sample rate', [44100, 48000, 96000, 192000].map((v) => ({ v, label: (v / 1000) + ' kHz' })), 'st_testfile', { fact: 'Tones above ' + QA.hzShort(0.45 * F.fileRate) + ' are left out' }),
        R.pick('tvf', 'fileBits', 'Test file: word length', [{ v: 16, label: '16' }, { v: 24, label: '24' }], 'st_testfile'),
        R.inp('tvf', 'fileTone', 'Tone duration', 's', 'st_testfile', short ? { bad: 'Shorter than the ' + m(need, 1) + ' s this sweep needs to record a tone.' } : { fact: 'This sweep needs ' + m(need, 1) + ' s' }),
        R.inp('tvf', 'fileGap', 'Inter-tone interval', 's', 'st_testfile'),
        R.inp('tvf', 'fileLevel', 'Test file: level', 'dBFS', 'st_testfile', {}, (v) => String(v).replace(/^-/, '−')),
        `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Make the test file', 'tvf-testfile', 'title="A WAV file of these tones, to play through a DAC or burn to a CD"' + (n ? '' : ' disabled'))}</div></div>`]),
        [n + ' tones · ' + QA.clock(1 + n * (+F.fileTone + +F.fileGap))]),
    ];
  }

  QA.panels = (pg, opts) => {
    page = pg;
    if (opts && opts.creator) return creatorPanels(pg, opts.creator);
    S = QA.settings();
    if (!S || !pages[pg]) return '';
    results = QA.resultsOn(pg) ? QA.resultsOn(pg).results : null;       // (the run on show's only, never the run before's)
    if (!QA.isMeas(pg)) {
      // (the offer to open the project again, where there is one, stays over everything on the page)
      const body = columnOf(pg), offer = /^<div class="place-reopen">[\s\S]*?<\/div>/.exec(body);
      return (offer ? offer[0] : '') + colHead(pg) + (offer ? body.slice(offer[0].length) : body);
    }
    let items = QA.changedItems(pg);
    const st = QA.S.server;
    // the Stepped frequency sweep's Signal source: dac.source and tvf.source changed together are one change of its one
    // row, counted once (the tvf.source item rides on the dac.source one, whose row says and puts back both)
    if (pg === 'tvf') {
      const iD = items.find((x) => x.id === 'dac.source'), iT = items.find((x) => x.id === 'tvf.source');
      if (iD && iT) items = items.filter((x) => x !== iT).map((x) => (x === iD ? Object.assign({}, x, { pair: iT }) : x));
    }
    // what the changes are against: the run on show, or a live view held after it stopped (not analysed again, never a run)
    const held = !st.live && st.liveFrozen && st.liveFrozen.measurement === pg;
    const ref = held ? { since: 'continuous mode stopped', was: 'When it stopped', had: 'the continuous view had it', hadThem: 'the continuous view had them' }
      : { since: 'this run', was: 'This run', had: 'this run had it', hadThem: 'this run had them' };
    // (a run that a sequence's step made shows its settings, and none of them can be put on the page: the app refuses it)
    const ofSequence = !held && !!((st.changes || {})[pg] || {}).bySequence;
    const fresh = (suppress) => {
      chg = { items: {}, list: items, claimed: {}, folded: {}, unusedIds: {}, suppress: suppress || {}, ref, busy: QA.jobActive(st.job) && st.job.kind === 'recipe', ofSequence };
      items.forEach((it) => { chg.items[it.id] = it; });
    };
    try {
      fresh();
      let body = columnOf(pg);
      // a counted setting whose row is under a line that says its panel is not used (the inputs' wiring on a DAC run)
      // is drawn there unmarked and stands in the card alone: one place, one count, whichever way the line is
      const away = Object.keys(chg.unusedIds).filter((id) => chg.items[id]);
      if (away.length) {
        const sup = {};
        away.forEach((id) => { sup[id] = chg.unusedIds[id]; });
        fresh(sup);
        body = columnOf(pg);
      }
      // what the column shows: a changed row, or one a folded panel holds (and those folded: in a folded panel, or under
      // a line folding a page not read here)
      body.replace(/data-chg="([^"]+)"/g, (all, id) => { chg.claimed[id] = 1; return all; });
      body.replace(/data-chg-ids="([^"]+)"/g, (all, ids) => { ids.split(' ').forEach((id) => { chg.claimed[id] = 1; chg.folded[id] = 1; }); return all; });
      // (the next run's path first, then what changed since this run, then the panels)
      return colHead(pg) + (QA.pages && QA.pages.nextRun ? QA.pages.nextRun(pg) : '') + changedTop(pg) + body;
    } finally {
      chg = null;
    }
  };
  // The card at the top of a measurement's column, there only while settings differ from this run: how many (every
  // changed row, folded or not, and every change with no row here), where they are, and Undo all, which puts back each of
  // them (none while a sequence runs, nor for a run that a sequence's step made: a line says so in its place); under it, a row for each change this column has no row for: its name, where it is
  // set, both values and its own Undo
  const WHERE = { path: 'signal', analyzer: 'analyzer', session: 'session', dac: 'dac' };
  // This page's own settings that no control in the window sets, whatever is chosen (tests/test_changed_column_window.py
  // proves each against the panels' code): a recipe's step (the creator's Other settings) or a script sets them. Any other
  // of the page's own with no row now has a control hidden by another choice: said so, and no more.
  const NO_CONTROL = ['thd.release', 'thd.thdRef', 'thd.thdCount', 'thd.notch', 'thd.rtaBase', 'noise.outputs', 'noise.grade', 'noise.rtaBase',
    'tvf.settleFloor', 'tvf.settleOn', 'tvl.settleFloor', 'tvl.settleOn', 'zout.cin', 'zout.dfForm', 'imp.cin', 'maxout.hold', 'maxout.confirm',
    'wf.split', 'wf.peak', 'cmrr.method', 'gen.harm', 'gen.hFrom', 'gen.hTo', 'gen.thdUnit', 'gen.extGain', 'gen.rtaBase'];
  QA.NO_CONTROL = NO_CONTROL;
  const ownWhere = (it) => (chg.suppress[it.id] ? 'Its row is under “' + chg.suppress[it.id] + '”'
    : NO_CONTROL.indexOf(it.id) >= 0 ? 'Set by a sequence or a script (no control in the window)' : 'No control showing now');
  // a value of a setting set on another page, as that page's control writes it: the page's panels drawn over the
  // settings with that value (nothing kept, nothing asked of the app), its control read; else as the setting is written
  const ownerWords = (to, g, k, v) => {
    const keep = { page, S, results, chg, settings: QA.settings, folded: QA.S.ui.folded };
    try {
      const S2 = Object.assign({}, keep.S);
      S2[g] = Object.assign({}, keep.S[g]);
      S2[g][k] = v;
      page = to; S = S2; results = null; chg = null; QA.settings = () => S2; QA.S.ui.folded = {};
      const html = pages[to] ? [].concat(pages[to](common())).join('') : '';
      return QA.controlWords(html, g, k, v);
    } catch (e) {
      return null;
    } finally {
      page = keep.page; S = keep.S; results = keep.results; chg = keep.chg; QA.settings = keep.settings; QA.S.ui.folded = keep.folded;
    }
  };
  // (a setting of this page's own: its control on this page, where one is drawn in some state; never a window's, whose
  // drawing asks the app what each costs)
  const cardLine = (it) => {
    const to = (it.group !== page ? WHERE[it.group] : it.key !== 'win' && page) || '';
    // (each side in its own settings' terms: the run's side in the unit the run had, where a unit hangs on another setting)
    const words = (v, s) => QA.sentinelWords(it.group, it.key, v) || (to && !QA.UNIT_OF[it.id] && ownerWords(to, it.group, it.key, v)) || QA.valueWords(it.group, it.key, v, s);
    return wasLine(it.group, it.key, words(it.was, runState()), words(((S || {})[it.group] || {})[it.key], S));
  };
  // The settings as this run had them, as far as the changes say: today's with every listed change's own value
  const runState = () => {
    if (!chg) return S;
    if (!chg.runS) {
      const r = {};
      Object.keys(S || {}).forEach((g) => { r[g] = Object.assign({}, S[g]); });
      chg.list.forEach((it) => { if (r[it.group]) r[it.group][it.key] = it.was; });
      chg.runS = r;
    }
    return chg.runS;
  };
  const changedTop = (pg) => {
    const list = chg.list;
    if (!list.length) return '';
    chg.inCard = true;
    const n = list.length, recipes = list.filter((it) => it.recipe);
    // the recipes that set any of them, by name and step (said in the card, where its row may be folded or listed): while a
    // sequence runs alone, as its end puts every page back
    const names = recipes.map((it) => String(it.recipe).replace(/^Set by the sequence /, '')).filter((v, i, x) => x.indexOf(v) === i);
    const byWords = recipes.length ? ', ' + recipes.length + ' by the sequence ' + names.join('; ') : '';
    const lost = list.filter((it) => !chg.claimed[it.id]), onRows = n - lost.length;
    const folded = list.filter((it) => chg.claimed[it.id] && chg.folded[it.id]).length;
    // (its count a button where there is a row or a fold to go to: each press brings the next into view; plain words when
    // every change is in the card. The line wraps before "since", never inside a word)
    const countWords = `${n} setting${n === 1 ? '' : 's'} changed`;
    const count = `<span class="chg-n">${onRows ? `<button type="button" class="chg-go" data-act="chg-show" data-tip="Show the next changed setting in this column" aria-label="${countWords}: show the next">${countWords}</button>` : `<b>${countWords}</b>`} <span class="nw">since ${chg.ref.since}</span>${esc(byWords)}</span>`;
    // Undo all: its hover line says when it moves the readings on the page (a change in them goes back with it)
    const moves = list.some((it) => it.kind === 'applied' && it.inReadings !== false);
    const dflt = list.filter((it) => it.recorded === false).length;
    const allTip = (n === 1 ? (dflt ? 'Put it back to its default' : 'Put it back as ' + chg.ref.had)
      : 'Put all ' + n + ' back as ' + chg.ref.hadThem
        + (dflt ? ', ' + dflt + ' to ' + (dflt === 1 ? 'its default' : 'their defaults') : '')) + (moves ? ', results too' : '');
    const all = chg.busy ? '<span class="chg-busy">No undo while a sequence runs</span>'
      : chg.ofSequence ? ''
      : `<button type="button" class="chg-all" data-act="revert-all" data-tip="${esc(allTip)}" aria-describedby="${QA.tipId(allTip)}">${n === 1 ? 'Undo' : 'Undo all'}</button>`;
    const ofSeq = chg.ofSequence && !chg.busy ? '<div class="chg-busy">This run was made by a test sequence. Its settings can’t be applied to the page.</div>' : '';
    const allErr = (QA.S.ui.revertErr || {})['*'];
    // where they are: on their rows (folded ones counted), or listed here under the page each is set on (a link to it)
    // or, one of this page's own with no row now, under where it is set
    const whereOf = (it) => (it.group !== pg && WHERE[it.group] ? 'page:' + WHERE[it.group] : 'own:' + ownWhere(it));
    const groups = [];
    lost.forEach((it) => { const w = whereOf(it); if (groups.indexOf(w) < 0) groups.push(w); });
    // (short enough to stay on one line in the narrow column: where they are, the folded ones counted)
    const elsewhere = groups.every((w) => w.indexOf('page:') === 0) ? (groups.length > 1 ? 'on other pages' : 'on another page') : 'with no row here';
    const inFolds = folded ? ' (' + (folded === onRows && onRows === 1 ? 'folded' : folded + ' folded') + ')' : '';
    // (one change: the row it is on named, never "its row" alone)
    const say = !lost.length ? (n === 1 ? 'On its row: ' + String((list[0] || {}).label || 'below') : 'All on their rows') + inFolds + '.'
      : !onRows ? '' : onRows + ' on ' + (onRows === 1 ? 'its row' : 'their rows') + inFolds + ' · ' + lost.length + ' ' + elsewhere + ':';
    const rows = groups.map((w) => {
      const to = w.indexOf('page:') === 0 ? w.slice(5) : '', tl = to ? (QA.titles[to] || to) : '';
      const head = to ? `<div class="chg-where">Set on <button type="button" class="linkish" data-act="nav" data-page="${to}" data-tip="${esc('Open the ' + tl + ' page')}">${esc(tl)}</button></div>`
        : `<div class="chg-where">${esc(w.slice(4))}</div>`;
      return head + lost.filter((it) => whereOf(it) === w).map((it) =>
        `<div class="row chg ${it.kind}" data-chg-top="${esc(it.id)}">${plainLabel(it.label, ((((QA.S.schema || {}).groups || {})[it.group] || {})[it.key] || {}).topic || 'changed', it.kind, it.group, it.key)}${cardLine(it)}</div>`).join('');
    });
    return `<div class="chg-box" role="group" aria-label="${esc('Changed since ' + chg.ref.since)}"><div class="chg-line">${count}<span class="chg-acts">${all}${QA.infoBtn('changed', 'About changed settings')}</span></div>${ofSeq}${allErr ? `<div class="hint bad" role="alert">${esc(QA.signed('bad', allErr))}</div>` : ''}${say ? `<div class="chg-say">${esc(say)}</div>` : ''}${rows.join('')}</div>`;
  };
  function columnOf(pg) {
    // each page a DAC can play [design 12.7]: where its signal comes from, first
    const drawn = () => pages[pg](common());
    // (the cards of a closed line of unused settings, drawn once more for it: plain, with no blue row, no default and no reset, as a
    // reset there would change what no run of this project reads. What the DAC check alone does not read stays as it is: the
    // Generator level and the Sequence formats are set on that page for other runs)
    const plainly = () => { unread = true; try { return drawn(); } finally { unread = false; } };
    // (a DSD run of Out of band or Low-level signals plays the DSD set of its own: nothing of the page's Measure is read)
    const dsd = QA.isDigital(S) && S.dac.format === 'DSD';
    const noDsd = dsd && noDsdForm(pg);
    const unused = QA.isDigital(S) && (dsd && DSD_UNUSED[pg] ? DSD_UNUSED[pg] : DAC_UNUSED[pg]);
    // (a page only the analyzer's generator plays, on a converter project: none of its settings is read there; kept, one
    // line that says so, opened on demand)
    const notHere = QA.isDigital(S) && (QA.present && QA.present.NOT_ON_DAC ? QA.present.NOT_ON_DAC : ['fr', 'zout', 'imp', 'cmrr']).indexOf(pg) >= 0;
    let own = notHere ? plainly() : drawn();
    if (notHere) {
      const all = own.concat((QA.S.server.presets || {})[pg] && S[pg] ? [presetPanel(pg)] : []);
      const titles = all.map((h) => { const m = /<b>([^<]*)<\/b>/.exec(h); return m ? m[1] : ''; }).filter(Boolean);
      // (the whole page is not read here: its changed rows stay its own, folded with it, counted on the line that folds them)
      const ids = [];
      all.join('').replace(/data-chg(?:-ids)?="([^"]+)"/g, (x, v) => { v.split(' ').forEach((id) => { if (ids.indexOf(id) < 0) ids.push(id); }); return x; });
      chg && ids.forEach((id) => { chg.folded[id] = 1; });
      return all.length ? `<details class="panel-unused"${QA.foldAttrs('panel-unused:' + pg + ':dac')}><summary>Not used on a DAC project: ${titles.join(', ')}${ids.length ? ' ' + foldCount(ids, 'under it') : ''}</summary>${all.join('')}</details>` : '';
    }
    if (noDsd && own.length) {
      // (nothing of the page is read, as nothing of it runs in DSD. Signal source, the first card, stays open: under Format it has the
      // reason, a warning, and the way to the DAC page. The page's own cards are folded)
      const rest = plainly().slice(1), names = rest.map((h) => (/<b>([^<]*)<\/b>/.exec(h) || [])[1]).join(', ');
      own = [own[0], `<details class="panel-unused"${QA.foldAttrs('panel-unused:' + pg + ':dsd')}><summary>Not used with DSD: ${names}</summary>${unclaimed(rest.join(''), 'Not used with DSD')}</details>`];
    } else if (unused) {
      // the panels a DAC run does not read (it plays its own signal, at the DAC page's level, band and ranges): kept, one
      // line that says so, opened on demand
      const key = (h) => { const tp = (/^<div class="panel[^"]*" data-panel="([^"]*)"/.exec(h) || [])[1], ti = (/<b>([^<]*)<\/b>/.exec(h) || [])[1]; return tp + '|' + ti in unused ? tp + '|' + ti : tp; };
      const off = (pg === 'dac' || !own.some((h) => key(h) in unused) ? own : plainly()).filter((h) => key(h) in unused);
      // (each panel by its own title, whole; "with DSD" where the DSD set is what leaves them unread)
      const title = (h) => { const m = /<b>([^<]*)<\/b>/.exec(h); return m ? m[1] : esc(unused[key(h)]); };     // (as the panel has it, escaped once)
      // (the DAC check page: what the check itself does not read, said of the check)
      if (off.length) own = own.filter((h) => !(key(h) in unused)).concat([`<details class="panel-unused"${QA.foldAttrs('panel-unused:' + pg + ':off')}><summary>${pg === 'dac' ? 'Not used by the DAC check' : dsd && DSD_UNUSED[pg] ? 'Not used with DSD' : 'Settings a DAC run does not take'}: ${off.map(title).join(', ')}</summary>${unclaimed(off.join(''), pg === 'dac' ? 'Not used by the DAC check' : dsd && DSD_UNUSED[pg] ? 'Not used with DSD' : 'Settings a DAC run does not take')}</details>`]);
    }
    const cards = (S.dac && QA.DAC_CAPABLE.indexOf(pg) >= 0 ? [signalPanel(pg)] : []).concat(own).concat((QA.S.server.presets || {})[pg] && S[pg] ? [presetPanel(pg)] : []);
    return STACKS[pg] ? inStacks(STACKS[pg], cards) : cards.join('');
  }
  // The pages whose cards stand in two stacks (docs/ui-rules.md, rule 1): the titles of the left stack and, where a card
  // describes the whole page's subject, of the cards over both; every other card is at the right. The order in a stack is the page's
  // own. A card's stack hangs on its title alone; a closed line of unused settings is always at the right. Where two cards of
  // 350 px do not fit there is one stack, and in the settings column of a measurement page too (app.css, .page-stacks). What is
  // no card (a line over the page) stays over everything
  const STACKS = {
    session: { left: ['Project', 'Save a copy', 'Runs between projects', 'Settings & sharing', 'Other projects'] },
    signal: { over: ['Wiring'], left: ['Generator outputs', 'Generator reference', 'Device under test'] },
    analyzer: { left: ['Analyzer characterisation', 'Connection', 'New releases', 'Front panel'] },
    dac: { left: ['Signal source', 'Format', 'Acquisition'] },
    nmod: { left: ['Signal source'] }, oob: { left: ['Signal source'] }, jtest: { left: ['Signal source'] },
    lowlevel: { left: ['Signal source'] },
  };
  const inStacks = (at, cards) => {
    const all = cards.filter(Boolean).map((html) => ({ html, card: /^<(div class="panel|details)/.test(html), title: QA.unesc((/<b>([^<]*)<\/b>/.exec(html) || [])[1] || '') }));
    const side = (x) => (!x.card ? 'top' : /^<details/.test(x.html) ? 'right' : (at.over || []).indexOf(x.title) >= 0 ? 'over' : at.left.indexOf(x.title) >= 0 ? 'left' : 'right');
    const of = (s) => all.filter((x) => side(x) === s).map((x) => x.html).join('');
    return `${of('top')}<div class="page-stacks">${of('over')}<div class="cr-stacks">${['left', 'right'].map((s) => `<div class="cr-stack">${of(s)}</div>`).join('')}</div></div>`;
  };
  // what a DAC run of a page does not read, each panel by its topic and named (verified one by one: a DAC's Level &
  // distortion plays from the dac group alone, app/dacsource.plans; its spectrum for display takes this page's FFT size
  // and window, its markers this page's Display panel; overlays and imported transients are not drawn on one tone of a
  // DAC run)
  // (a stepped sweep's DAC run reads its frequencies alone, of its own page: app.settings.dac_own_reads; its graph is the
  // run's own views, never the page's Graph shows; a panel named by its topic and title where one topic has two)
  // a DSD run of these two pages plays a fixed set (app/dacsource.py _dsd_plans): the page's own choices unread
  const DSD_UNUSED = { oob: { oob_what: 'Test' }, lowlevel: { lowlevel_what: 'Test', lowlevel_offsets: 'Offsets', lowlevel_tone_at: 'Tone frequency' } };
  // (the DAC check reads every panel of its page but Recipes: the formats a recipe repeats over, which a recipe reads)
  const DAC_UNUSED = { dac: { dac_formats: 'Sequence formats' }, thd: { generator: 'Generator', input: 'Analyzer input', band: 'Bandwidth & weighting', lt_tran: 'LTspice' },
    // (Noise & hum's DAC run reads Mains alone, its graph the run's own; IMD's reads nothing of its page, its
    // graph no spectrum of its own; Data logging's reads Run for and Logging interval)
    noise: { noise_gen: 'Generator', input: 'Analyzer input', band: 'Bandwidth & weighting', display: 'Display' }, imd: { imd: 'Generator', input: 'Analyzer input', analysis: 'Analysis' },
    trend: { trend: 'Generator', band: 'Bandwidth & weighting', trend_show: 'Display' },
    tvf: { 'stepped|Each step': 'Each step', band: 'Bandwidth & weighting', st_show: 'Display' },
    tvl: { 'stepped|Each step': 'Each step', band: 'Bandwidth & weighting', st_show: 'Display' },
    xtalk: { 'stepped|Each step': 'Each step', 'stepped|Analyzer input': 'Analyzer input' } };
  // The creator's step (app/ui/js/creator.js): the measurement's own panels, drawn by the same renderers as its page,
  // over the settings the step would run with (c.S: the app's defaults, then its own values). While
  // they are drawn QA.settings() is those settings, so every hint and estimate reads the step. Then Other settings: any
  // run or analysis setting no panel showed (a conditional one only when the step sets it).
  // The cards stand in two stacks (docs/ui-rules.md, rule 1), each in the order given here: what is played and its format at the
  // left, and with them the cards that BESIDE names for the measurement, so that the two are near one height as a step is opened;
  // every other card at the right, one not named here before Other settings. A card's stack hangs on its measurement and its
  // title alone, never on the cards that are there now, so that none moves while the editor is open. What only the project
  // states stands over both, in the block From project
  const LEFT = ['Signal source', 'Format', 'Generator', 'Generator outputs', 'Sweep', 'Search', 'Loads', 'Series resistor', 'Test signal', 'Test', 'Offsets', 'Offsets and the tone', 'Tone frequency', 'Test file'];
  const RIGHT = ['Analyzer input', 'Each step', 'Acquisition', 'Sampling', 'Bandwidth & weighting', 'Analysis', 'Averaging', 'Results', 'Reading', 'Undriven channel', 'Graph', 'Display'];
  const BESIDE = { thd: ['Analyzer input', 'Bandwidth & weighting', 'Other settings'], noise: ['Analyzer input', 'Bandwidth & weighting', 'Display'], tvf: ['Bandwidth & weighting'], tvl: ['Other settings'],
    trend: ['Bandwidth & weighting'], maxout: ['Bandwidth & weighting'], gen: ['Analyzer input', 'Bandwidth & weighting'], pop: ['Acquisition'], wf: ['Analyzer input'] };
  const stacksOf = (cards) => {
    const also = BESIDE[page] || [], isLeft = (t) => LEFT.indexOf(t) >= 0 || also.indexOf(t) >= 0;
    const at = (list, t) => { const i = list.indexOf(t); return t === 'Other settings' ? 99 : i < 0 ? 98 : i; };
    const all = cards.filter(Boolean).map((html) => ({ html, title: QA.unesc((/<b>([^<]*)<\/b>/.exec(html) || [])[1] || '') }));
    const lefts = LEFT.concat(also), left = all.filter((x) => isLeft(x.title)).sort((a, b) => at(lefts, a.title) - at(lefts, b.title));
    const right = all.filter((x) => !isLeft(x.title)).sort((a, b) => at(RIGHT, a.title) - at(RIGHT, b.title));
    return all.length ? `<div class="cr-stacks">${[left, right].filter((x) => x.length).map((x) => `<div class="cr-stack">${x.map((y) => y.html).join('')}</div>`).join('')}</div>` : '';
  };
  // The block From project: what a step takes from the project and can never change, a line each; and under them what the
  // step's file sets that no card shows
  const factsBlock = () => {
    const list = (cr.projectFacts ? cr.projectFacts() : []), more = cr.also ? cr.also(cr.drawn) : '';
    cr.facts.forEach((x) => { if (!list.some((y) => y.key === x.key)) list.push(cr.noProject ? Object.assign({}, x, { value: 'Set in the project' }) : x); });
    if (!list.length && !more) return '';
    return `<section class="cr-box cr-from"><div class="cr-h"><b>From project</b>${QA.infoBtn('step_project', 'About the settings from the project', { name: 'From project' })}</div>${QA.cardLine('fromProject')}`
      + `<dl class="cr-facts">${list.map((x) => `<div class="cr-fact" data-fact="${esc(x.key)}"><dt>${esc(x.label)}</dt><dd>${QA.keepUnits(esc(x.value))}</dd></div>`).join('')}</dl>${more ? partOf('fact', more, 'cr-also') : ''}</section>`;
  };
  function creatorPanels(pg, c) {
    const real = QA.settings;
    cr = c;
    cr.shown = {}; cr.drawn = {}; cr.facts = [];
    S = c.S;
    results = null;
    QA.settings = () => c.S;
    try {
      if (!pages[pg] || !S[pg]) return '';
      const out = [].concat(pages[pg](common()));
      // (a step that may run either way: drawn once more as its DAC run has it, for what only that one reads of the measurement's own)
      const by = (S1) => { S = S1; QA.settings = () => S1; };
      if (cr.either) { cr.rest = Object.assign({}, cr.drawn); by(c.SD); out.push(...[].concat(pages[pg](common()))); cr.rest = null; by(c.S); }
      const sch = (QA.S.schema && QA.S.schema.groups[pg]) || {}, own = ((c.own || {})[pg]) || {};
      const rest = Object.keys(sch).filter((k) => (sch[k].kind === 'run' || sch[k].kind === 'analysis') && !cr.shown[k] && !(cr.unused && cr.unused(pg, k)) && (!sch[k].conditional || Object.prototype.hasOwnProperty.call(own, k)));
      const row = (k) => {
        const f = sch[k], lbl = f.label || k;
        if (f.type === 'enum') return R.pick(pg, k, lbl + (f.unit ? ', ' + f.unit : ''), (f.choices || []).map((x) => ({ v: x, label: QA.termChoice(pg, k, x) })), f.topic);      // the tile's word: SNR
        if (f.type === 'bool') return R.pick(pg, k, lbl, [{ v: true, label: 'On' }, { v: false, label: 'Off' }], f.topic);
        return R.inp(pg, k, lbl, f.type === 'number' ? f.unit || '' : '', f.topic);
      };
      if (rest.length) out.push(panel('Other settings', 'recipe_other', rest.map(row)));
      if (cr.dac) {                                    // (a step that runs with a DAC reads the DAC page's settings: the same rows as there)
        cr.dacRows = true;
        by(c.SD || c.S);
        out.push(panel('Format', 'dac_format', formatRows()), panel('Acquisition', 'dac_capture', captureRows(true).concat(analysisRows())));
      }
      return factsBlock() + stacksOf(out);
    } finally {
      QA.settings = real;
      cr = null;
      S = real();
    }
  }
  // A measurement's saved setups: its settings under names, kept with the app
  function presetPanel(pg) {
    const st = QA.S.server, list = st.presets[pg] || [], ui = QA.S.ui;
    // (a key or choice the program took out since the preset was saved is left out of the comparison, as Apply leaves it out)
    const same = (p) => Object.keys(p.settings || {}).filter((k) => (p.retired || []).indexOf(k) < 0).every((k) => JSON.stringify(p.settings[k]) === JSON.stringify(S[pg][k])) && (p.limit === null || p.limit === undefined || p.limit === S.limits[pg]);
    const rows = list.map((p) => `<div class="preset-row"><span class="pname" title="${esc(p.name + ' · saved ' + String(p.made || '').slice(0, 16).replace('T', ' '))}">${esc(p.name)}</span>${same(p) ? '<span class="chip-in">In use</span>' : ''}<span class="grow"></span>${R.button('Apply', 'preset-apply', `data-name="${esc(p.name)}" title="Put these settings back"${same(p) ? ' disabled' : ''}`)}<button type="button" class="small-btn" data-act="preset-delete" data-name="${esc(p.name)}" title="Delete this preset" aria-label="Delete the preset ${esc(p.name)}">✕</button></div>`);
    const typed = QA.nameAsKept(ui.pName);           // (as the program keeps it: two spaces read as one, as saving does)
    const nameSays = QA.isDigital(S) ? 'for example, 44.1 kHz, sharp filter' : 'for example, 1 W into 8 Ω';
    return panel('Presets', 'presets', rows.concat([
      `<div class="row"${fitAttr(QA.fitOf(QA.textPx(nameSays, 13.5) + 24))}><div class="row-label"><label class="rl" for="pName">Name</label>${QA.infoBtn('presets', 'About the preset’s name', { name: 'Name of the preset' })}</div><div class="field"><input type="text" id="pName" data-ui="pName" aria-describedby="s-h-preset-name-w s-h-preset-name" value="${esc(ui.pName || '')}" placeholder="${nameSays}" maxlength="60" autocomplete="off" spellcheck="false"></div>${rowWhy('pName', 's-h-preset-name-w')}${list.some((p) => p.name === typed) ? partOf('warn', 'There is one of that name: saving replaces it.', 's-h-preset-name') : ''}</div>`,
      `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Save these settings', 'preset-save', 'title="Save this page’s settings under the name"')}</div></div>`]));
  }
})();
