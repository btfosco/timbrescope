'use strict';
// Settings panels for every page. Each row carries data-set="group.key"; main.js sends changes to the API.
(() => {
  const QA = window.QA, esc = QA.esc, m = QA.m;
  const RANGES = [0, 6, 12, 18, 24, 30, 36, 42];
  const ISO3 = [20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000];

  // What a DAC plays of a sweep's points, said for every choice of them (app/dacsource.py _sweep and the DSD plan say
  // it in the run; the count comes from the program's plan, QA.dacCounted, never worked out here)
  // (its cases: DSD, its own plan (crosstalk not made from DSD: ref false); AES17's own sweep, the ISO choices, Start and
  // Stop frequency aside; your list; the other choices, from Start to Stop frequency. tests/test_window_js.py holds each
  // to the plan's own output)
  QA.dacPointsHint = (g, d, ref) => (d && d.format === 'DSD' ? (ref ? 'From a DAC playing DSD: its own octave points from 20 Hz; the points chosen are not used.' : 'Not measured from a DAC playing DSD.')
    : g.pts === 'ISO3' ? 'From a DAC: AES17’s third-octave points, the ISO series from 20 Hz; Start and Stop frequency are not used.'
    : g.pts === 'ISO' ? 'From a DAC: AES17’s octave points from 20 Hz, in place of every 2/3 octave; Start and Stop frequency are not used.'
    : g.pts === 'Custom' ? 'From a DAC: your list sorted, doubles dropped, none above the band edge; a low and a top tone' + (ref ? ' and 997 Hz' : '') + ' added where none is near.'
    : 'From a DAC: these points from Start to Stop frequency, none above the band edge; a low and a top tone' + (ref ? ' and 997 Hz' : '') + ' added where none is near.');

  // (0.31.0) The plan of the next converter run, as the program's planner works it out (GET /state's dac.plan,
  // app/dacsource.py plan_summary): never in the sequence editor, whose step is not the next run
  // (none while a sequence step is drawn, its settings not the project's: the module's own cr says so too)
  QA.dacPlan = (m, S, crArg) => (!crArg && !cr && QA.isDigital(S) ? ((((QA.S.server || {}).dac || {}).plan) || {})[m] || null : null);
  // a sweep's hint with the plan's count of tones in front, or the plan's refusal in its own words in its place
  QA.dacCounted = (plan, hint) => (plan && plan.refused ? plan.refused : (plan && plan.points ? plan.points + ' tones' + (plan.firstHz && plan.lastHz ? ', ' + QA.hzShort(plan.firstHz) + ' to ' + QA.hzShort(plan.lastHz) : '') + '. ' : '') + hint);
  // Data logging's duration, after its clock: the plan's logged samples and their spacing, or its refusal
  // (files the person plays: nothing holds them to the spacing, so none is said)
  // (A10, 0.39.0: each sample plays as a part of its own, so the samples lie further apart than the spacing asked and
  // the run lasts longer than Measurement duration: said with the program's own estimate of a part, QA.dacPartS)
  QA.dacLogged = (plan, S) => (plan && plan.refused ? ' · ' + plan.refused : plan && plan.samples ? ' · from a DAC: ' + plan.samples + ' logged samples' + (S && S.dac && S.dac.source === 'Test files' && S.dac.player === 'I play them' ? '.'
      : QA.dacLogSpan(plan, S))
    : ' · from a DAC, at most 120 logged samples; a time too long for them is refused when Run is pressed.');

  // (fix 2, item 8) the samples' spacing and span as the plan and the route give them: a file each where test files are
  // played, so never closer than a part takes; "longer than Measurement duration" only where the span is longer
  QA.dacLogSpan = (plan, S) => {
    const files = !!(S && S.dac && S.dac.source === 'Test files');
    const gap = Math.max(+plan.spacingS || 0, files && S ? QA.dacPartS(S) : 0), span = Math.max(0, plan.samples - 1) * gap;
    const asked = S && S.trend ? +S.trend.duration : NaN;
    return ', about ' + QA.secs(gap) + ' apart' + (files && gap > (+plan.spacingS || 0) + 1e-9 ? ' (each plays as its own file)' : '') + ': about ' + QA.secs(span) + ' from first to last'
      + (isFinite(asked) && span > asked + 1e-6 ? ', longer than Measurement duration.' : '.');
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
  // External gain's hint: what it is taken off, as graph.js draws it (the spectrum and Bands, never in V or in W with no
  // load; the Waveform, Hum, Envelope and Spectrogram views never), and in dBr against the left level nothing but a dBV figure
  // (a gain changed that this run's readings do not have yet, tagged "Not applied": what it will do, once applied)
  const egHint = (reading, eg, what, ratio, units, group) => {
    const it = group && chg && chg.items ? chg.items[group + '.extGain'] : null;
    if (it && it.inReadings === false) return 'Once applied (Recalculate): ' + egHint0(reading, eg, what, ratio, units).replace(/^The /, 'the ');
    return egHint0(reading, eg, what, ratio, units);
  };
  const egHint0 = (reading, eg, what, ratio, units) => {
    if (ratio) return 'In dBr against the left level both levels have the gain in them: nothing is taken off the dBr figures or the graph, only the ' + reading + ' card’s dBV figure reads ' + eg + ' dB lower. Other levels stay at the analyzer’s inputs.';
    const spec = !(units === 'V' || (units === 'W' && !(QA.loadOf(results) > 0)));
    return 'The ' + reading + ' result' + (spec ? ', the spectrum and the Bands view read ' : ' reads ') + eg + ' dB lower' + what + ' Other levels' + (spec ? ' and the other views' : ' and the graph') + ' stay at the analyzer’s inputs.';
  };
  const markFor = (group, key) => {
    if (cr) { const t = cr.tag(group, key); return t && (t.cls === 'run' || t.cls === 'applied') ? t.cls : null; }
    if (QA.isMeas(page)) return chg && chg.suppress[group + '.' + key] ? null : QA.changeOf(group, key, page);
    const ch = QA.S.server ? QA.S.server.changes : {};
    return QA.MEAS.some((mm) => ch[mm] && ch[mm].run.some((c) => c.group === group && c.key === key)) ? 'run' : null;
  };
  // In the creator a setting's label is marked where its value isn't the app's default (or isn't the recipe copied's, is
  // the project's, or is worked out when the step runs), with × to put the default back
  const crLabel = (lbl, topic, g, k) => {
    const t = cr.tag(g, k);
    return `<div class="row-label${t ? ' cr-' + t.cls : ''}"><span>${esc(lbl)}</span>${topic ? QA.infoBtn(topic, QA.topicHover(topic) || QA.about(lbl)) : ''}${t ? `<span class="tag ${t.cls}" title="${esc(t.title)}">${esc(t.text)}</span>` : ''}`
      + (t && t.unset ? `<button type="button" class="cr-unset" data-act="creator-unset" data-i="${cr.step}" data-g="${g}" data-k="${k}" title="${esc(t.unset)}" aria-label="${esc(t.unset)}">×</button>` : '') + '</div>';
  };
  const label = (lbl, topic, st, g, k) => (cr && g ? crLabel(lbl, topic, g, k) : plainLabel(lbl, topic, st, g, k));
  const plainLabel = (lbl, topic, st, g, k) => `<div class="row-label${st ? ' changed-' + st : ''}"><span>${esc(lbl)}</span>${topic ? QA.infoBtn(topic, QA.topicHover(topic) || QA.about(lbl)) : ''}${st ? chgTag(st, chg && g ? chg.items[g + '.' + k] : null, g && k ? g + '.' + k : null) : ''}</div>`;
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
  const rowOpen = (g, k, st) => {
    const it = chg && st && chg.items[g + '.' + k];
    return it ? `<div class="row chg ${st}" data-chg="${esc(it.id)}">` : '<div class="row">';
  };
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
    if (x === null || x === undefined || x === '') return QA.valueWords(g, k, x);
    const t = (rel !== null && rel !== undefined ? m(+x - rel, 1) : fmt ? fmt(x) : String(x)).replace(/^-/, '−');
    return t + (unit ? ' ' + (rel !== null && rel !== undefined ? 'dBrG' : unit) : '');
  };
  const undoTip = (it, words) => (it.inferred ? 'Put back ' + words + ', as this run was made'
    : it.recorded === false ? 'Put back the default, ' + words
    : it.used === false ? 'Put back ' + words + ', the value saved with this run' : 'Put back ' + words + ', as ' + chg.ref.had);
  const wasUndo = (it, words) => (it.recipe ? `<span class="was-by">${esc(QA.lowerFirst(it.recipe))}</span>`
    : chg.busy ? '' : `<button type="button" class="was-undo" data-act="revert-one" data-g="${esc(it.group)}" data-k="${esc(it.key)}" data-tip="${esc(undoTip(it, words))}" aria-describedby="${QA.tipId(undoTip(it, words))}" aria-label="${esc('Undo ' + it.label + ': put back ' + words)}">Undo</button>`);
  // the one form of a changed setting, on its row and in the card, each value as its control writes it (words,
  // nowWords; left out, as the setting is written), then its own Undo: one that waits for the next run, "This run
  // 1000 Hz → next run 2000 Hz" (a held live view: "When it stopped …"); one the readings use, or on a run shown as
  // measured do not yet, "Was 3 → now 5" ("this run" is the run whose results are on the page, whichever it is)
  const wasLine = (g, k, words, nowWords, undo) => {
    const it = chg && chg.items[g + '.' + k];
    if (!it || (chg.suppress[it.id] && !chg.inCard)) return '';          // (a row drawn unmarked: its values are in the card)
    const w = words === undefined || words === null ? QA.valueWords(g, k, it.was) : words;
    const now = nowWords === undefined || nowWords === null ? QA.valueWords(g, k, ((S || {})[g] || {})[k]) : nowWords;
    const next = it.kind === 'run';
    // (a value this run's record does not hold but it was made with all the same: its value, said inferred, why on hover)
    const left = it.inferred ? `${next ? chg.ref.was : 'Was'} <b class="num">${QA.keepUnits(esc(w))}</b> <span class="was-inferred" tabindex="0" data-tip="${esc(it.inferredWhy || '')}" aria-describedby="${QA.tipId(it.inferredWhy || '')}">(${esc(it.inferredWord)})</span>`
      : it.recorded === false ? 'Not recorded with this run' : it.used === false ? 'Not used by this run'
      : `${next ? chg.ref.was : 'Was'} <b class="num">${QA.keepUnits(esc(w))}</b>`;
    const err = (QA.S.ui.revertErr || {})[it.id];
    return `<div class="was"><span class="was-text" id="${tie('w', g, k)}">${left} → ${next ? 'next run' : 'now'} <b class="num">${QA.keepUnits(esc(now))}</b></span>${undo || wasUndo(it, w)}</div>`
      + (err ? `<div class="hint bad" role="alert">${esc(err)}</div>` : '');
  };
  // a choice's two values: this run's and the one the next run uses
  const wasChoice = (g, k, options) => {
    const it = chg && chg.items[g + '.' + k];
    return it ? [choiceWords(g, k, options, it.was), choiceWords(g, k, options, S[g][k])] : [null, null];
  };
  // a setting's hint: what it does now, to act on, in a line or two; a longer explanation folds after its first
  // sentence (a warning or a refusal is given whole)
  // (a setting's hint: every level in it with its sign, as every level the window writes, QA.fig)
  // (a row's hint, unit, was line and tag, each with an id its control points at: the words a screen reader says
  // after the control's name, as the page writes them beside it; the creator's rows apart from the page's)
  let idPre = 's-';                       // (the hookup sheet's Test conditions draw the same settings with ids of their own)
  const tie = (what, g, k) => (cr ? 'cr-' : idPre) + what + '-' + g + '-' + k;
  const told = (g, k, unit) => ` aria-describedby="${[unit ? tie('u', g, k) : '', tie('t', g, k), tie('w', g, k), tie('h', g, k)].filter(Boolean).join(' ')}"`;
  const hint = (text, cls, id) => { text = text ? QA.fig.signedLevels(text) : text; return text ? `<div class="hint ${cls || ''}"${id ? ` id="${id}"` : ''}>${cls ? QA.keepUnits(esc(text)) : QA.oneLine('hint:' + page + ':' + String(text).slice(0, 32), text, 110)}</div>` : ''; };
  const cap = (t) => (t ? String(t).charAt(0).toUpperCase() + String(t).slice(1) : '');
  // (A5, 0.39.0) a setting a DAC run does not take, drawn greyed out with why: never live-looking
  const offRow = (h) => h.replace(/<(input|select) data-set=/g, '<$1 disabled aria-disabled="true" data-set=').replace(/<button type="button" data-set=/g, '<button type="button" disabled aria-disabled="true" data-set=');
  const NOT_FROM_DAC = 'Not used by a DAC run: the points chosen set the frequencies.';
  // (a DAC run takes no Start and Stop frequency with the ISO choices, a list of your own, or DSD: its plan sets them)
  const isoDac = (g) => !cr && QA.isDigital(S) && (S[g].pts === 'ISO' || S[g].pts === 'ISO3' || S[g].pts === 'Custom' || S.dac.format === 'DSD');
  const notFromDac = (g) => (S.dac.format === 'DSD' ? 'Not used by a DAC run playing DSD: its own octave points set the frequencies.' : S[g].pts === 'Custom' ? 'Not used by a DAC run: your list sets the frequencies.' : NOT_FROM_DAC);
  const startStop = (g) => (isoDac(g) ? [offRow(R.inp(g, 'start', 'Start frequency', 'Hz', 'fr_range', notFromDac(g))), offRow(R.inp(g, 'stop', 'Stop frequency', 'Hz', 'fr_range', notFromDac(g)))]
    : [R.inp(g, 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp(g, 'stop', 'Stop frequency', 'Hz', 'fr_range')]);
  // A value the step works out when it runs (it follows the recipe's level, or the load, the ceiling, the rated output):
  // shown as it works out now, not typed; Make it a plain value puts a number in its place
  const crToken = (g, k, lbl, unit, topic, tk) => {
    const shown = tk.preview === null || tk.preview === undefined || !isFinite(tk.preview) ? '—' : String(+(+tk.preview).toPrecision(4));
    const words = cap(tk.words) + '.' + (shown === '—' && tk.why ? ' ' + cap(tk.why) + '.' : shown !== '—' ? ' As the project stands now.' : '');
    return `<div class="row" data-cr-key="${g}.${k}">${crLabel(lbl, topic, g, k)}<div class="field tok"><input class="num" value="${esc(shown)}" readonly aria-readonly="true" aria-label="${esc(lbl)}" tabindex="-1">${unit ? `<span>${esc(unit)}</span>` : ''}</div>${hint(words)}`
      + `<div><button type="button" class="linkish" data-act="creator-plain" data-i="${cr.step}" data-g="${g}" data-k="${k}" title="Put a number in its place: the step then plays it whatever level is chosen">Make it a plain value</button></div></div>`;
  };
  // A setting that a step can't set (the project's alone): its value as text, with why, never a control
  const crFixed = (g, k, lbl, unit, topic, options, fx) => {
    const v = S[g][k], o = (options || []).find((x) => String(optV(x)) === String(v)), u = unit || ((((QA.S.schema || {}).groups || {})[g] || {})[k] || {}).unit || '';
    const shown = v === '' || v === null || v === undefined ? 'None' : o !== null && typeof o === 'object' ? o.label : QA.termChoice(g, k, v) + (u ? ' ' + u : '');
    return `<div class="row" data-cr-key="${g}.${k}">${crLabel(lbl, topic, g, k)}<div class="text">${esc(shown)}</div>${hint(fx.hint)}</div>`;
  };
  // Beside a level in volts, watts or dBV, in a recipe that has levels: make it follow the level instead
  const crFollow = (g, k) => { const u = cr.canFollow(g, k); if (!u) return ''; const sd = cr.sideOf ? cr.sideOf(g, k) : null; return `<div><button type="button" class="linkish" data-act="creator-follow" data-i="${cr.step}" data-g="${g}" data-k="${k}" data-unit="${u}" title="The step then plays at the sequence’s measurement level${cr.levelWords ? ', now ' + esc(cr.levelWords) : ''}, as the device’s ${sd === 'input' ? 'input level (the generator)' : 'output level'} in ${esc(u)}: change the level and the step follows">Use the sequence’s level as the ${sd === 'input' ? 'generator level' : 'output level'}${cr.levelWords ? ': ' + esc(QA.lowerFirst(String(cr.levelWords).replace(/\s*\([^()]*(\([^()]*\)[^()]*)*\)\s*$/, ''))) : ''}</button></div>`; };
  const optV = (o) => (o !== null && typeof o === 'object' ? o.v : o);
  const optL = (o) => (o !== null && typeof o === 'object' ? o.label : String(o));
  // a choice of a setting as it is shown: its own label where the row gives one, else the list of names' (app/ui/terms.json),
  // else its stored value
  const optLabel = (g, k, o) => (o !== null && typeof o === 'object' ? o.label : QA.termChoice(g, k, o));
  // The settings that are generator levels at the device (shown in dBrG when the Signal path page says so)
  const GEN_LEVELS = ['thd.level', 'fr.level', 'tvf.level', 'tvl.from', 'tvl.to', 'xtalk.level', 'zout.level', 'imd.level', 'imd.from', 'imd.to', 'cmrr.level',
    'trend.level', 'gen.level', 'maxout.startLevel', 'maxout.top', 'imp.level'];
  // A field that belongs to the row above it (the number of Sweep points, a list of Levels): drawn by R.inp with no label
  // of its own and put inside that row, named for a screen reader by the row's label; its change, was line and hint
  // its own
  const nest = (html, lbl) => html.replace(/^<div class="row( chg [a-z]+)?"/, (a, c) => '<div class="row-in' + (c || '') + '"')
    .replace('<div class="row-label"><span></span></div>', '').replace(/aria-label=""/g, () => 'aria-label="' + esc(lbl) + '"');
  // 384 kHz capture, as the app says it stands for the analyzer connected (GET /state's capture384): offered once the
  // analyzer's own 384 kHz check has passed in both parts with the firmware it runs (the owner, 15 December 2026)
  QA.c384State = () => (QA.S.server && QA.S.server.capture384) || { available: !!(QA.S.server && QA.S.server.capture384Available), case: 'notChecked', words: 'Not checked on this analyzer', why: '' };
  // the check's rows on the Analyzer page: each part, how it stands, its button; the figures folded until asked for,
  // a table per figure with its limit, the failed rows first; what the check does not measure, at the end
  // the rate bar's fourth choice, and when it can be chosen (the same condition as the switch it replaced)
  // The wait after a change of sample rate in force, and where it comes from, in one wording wherever it is shown
  // (since 0.53.0): rw is GET /state's analyzer.rateWait (connected), A the Analyzer page's settings
  const RW_HOW = 'To time it, run Characterise with Sample-rate settling time ticked.';
  QA.rateWaitWords = (rw, A) => {
    A = A || {};
    const khz = (r) => (r / 1000) + ' kHz', secs = (x) => Math.round(+x) + ' s';
    if (A.demo || (rw && rw.source === 'demo')) return 'Not used in demo mode: the simulated analyzer settles at once.';
    if (A.relock !== 'Measured') {
      const s = +A.relock;
      if (!(s > 0)) return 'No wait: measurements start at once. THD+N can be up to 15 dB high for the first 40 s or so.';
      return secs(s) + ': the time you chose. ' + (s >= 45 ? 'If this analyzer’s clock needs longer, THD+N can be up to 15 dB high.' : 'One QA403 needed 36 s, so THD+N may still be high when a measurement starts.');
    }
    if (!rw) return 'Measured waits 1.5 times the time that this analyzer’s clock took to settle at the rate in use, and at least 45 s.';
    const on = (iso) => (iso ? ', timed on ' + QA.fmtDay(iso) : '');
    const notUsed = rw.gaveUpAt ? ' A timing on ' + QA.fmtDay(rw.gaveUpAt) + ' did not hold steady and was not used.'
      : rw.notUsedAt ? ' A timing on ' + QA.fmtDay(rw.notUsedAt) + ' found ' + secs(rw.notUsedS) + ' and was not used: the longest figure stands.' : '';
    if (rw.source === 'timed') {
      const rs = +rw.relockS, over = Math.round(+rw.seconds) > 45;
      // (the clock's time as the wait was worked out from it: whole seconds unless 1.5 times them would not be the wait)
      const ck = Math.round(1.5 * Math.round(rs)) === Math.round(+rw.seconds) || !over ? Math.round(rs) + ' s' : rs.toFixed(1) + ' s';
      return (over ? secs(rw.seconds) + ': 1.5 times the ' + ck + ' that this analyzer’s clock took to settle at ' + khz(rw.rate) + on(rw.relockAt) + '.'
        : secs(rw.seconds) + ', the minimum: this analyzer’s clock took ' + ck + ' to settle at ' + khz(rw.rate) + on(rw.relockAt) + '.') + notUsed;
    }
    if (rw.source === 'gaveUp') return secs(rw.seconds) + ', the minimum: on ' + QA.fmtDay(rw.gaveUpAt) + ' THD+N did not hold steady within 120 s at ' + khz(rw.rate) + ', so the clock was not timed. Check the loopback, then run Characterise with Sample-rate settling time ticked again.';
    if (rw.source === 'capture') return secs(rw.seconds) + ', the minimum: at ' + khz(rw.rate) + ' the analyzer captures only, so no tone can time its clock.';
    return secs(rw.seconds) + ', the minimum: this analyzer’s clock has not been timed at ' + khz(rw.rate) + '. ' + RW_HOW;
  };
  // the Analyzer page's settings that a project saves, as the page with no project open names them
  const NEEDS_PROJECT = 'The sample rate, the settling times, the generator’s safety settings, automatic reconnection and the demo device are saved in each project. Open a project to change them.';
  const C384_CHOICE = '384 kHz · capture only';
  const C384_WHEN = 'It becomes selectable once both parts of this analyzer’s 384 kHz check have passed.';
  const C384_STATE = { passed: 'Passed', failed: 'Failed', otherFirmware: 'Made with other firmware: not counted', none: 'Not run' };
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
    if (!V) return ['<div class="row"><span class="muted">Reading what is saved…</span></div>'];
    if (!V.connected) return [`<div class="row"><span class="muted">${esc(V.words)}</span></div>`];
    const rows = [`<div class="row c384-head"><div class="text"><b>${esc(c384Head(V))}</b> <span class="muted">· ${esc(QA.reDay(V.words))}</span></div></div>`];
    (V.parts || []).forEach((p) => {
      const col = p.state === 'passed' ? 'var(--ok)' : p.state === 'failed' ? 'var(--danger)' : 'var(--text-2)';
      rows.push(`<div class="row c384-part c384-${esc(p.state)}">${label(p.name, 'check384_' + p.key, null)}<div class="text" style="color: ${col}">${esc((C384_STATE[p.state] || p.state) + (p.state === 'passed' || p.state === 'failed' ? (p.made ? ', ' + QA.fmtDay(p.made, true) : p.madeWords ? ', ' + QA.reDay(p.madeWords) : '') : ''))}</div>${p.key === 'dac' && QA.place() ? `<div class="hint">${esc(QA.C384_NEEDS_PROJECT)}</div>` : R.button(c384RunWords(p), 'c384-run', 'data-part="' + esc(p.key) + '" aria-label="' + esc(c384RunWords(p) + ' of the 384 kHz check, ' + (p.key === 'dac' ? 'with a DAC' : 'nothing playing')) + '"' + busy)}${hint(p.hint)}</div>`);
    });
    const open = !!QA.S.ui.c384Open, any = (V.parts || []).some((p) => (p.rows || []).length);
    if (any) rows.push(`<div class="row">${R.button('View 384 kHz check results', 'c384-view', 'aria-haspopup="dialog" aria-expanded="' + open + '" title="The capture check’s figures, each with its limit and verdict"')}</div>`);
    return rows;
  }
  // the figures in a sheet of their own, wide enough for a table per figure (as the characterisation's readout)
  QA.c384Sheet = () => {
    const V = QA.S.c384 || {}, parts = (V.parts || []).filter((p) => (p.rows || []).length);
    return `<div class="dialog char-dialog c384-dialog" role="dialog" aria-modal="true" aria-label="384 kHz check results"><h2>384 kHz check results${QA.infoBtn('check384', QA.topicHover('check384') || 'About the 384 kHz check')}</h2><p><b>${esc(c384Head(V))}</b> <span class="muted">· ${esc(QA.reDay(V.words || ''))}</span></p>`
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
      const body = g.rows.slice().sort((a, b) => bad(a) - bad(b)).map((r) => `<div class="table-row num c384-${esc(String(r.verdict).replace(' ', '-'))}" style="${gc}"><span>${esc(r.where || '—')}</span><span>${esc(r.input)}</span><span>${esc(c384Num(r.at384, r.readUnit || ru, r.readUnit === 'dB' || r.readUnit === 'ppm'))}</span><span>${two ? esc(c384Num(r.at192, r.readUnit || ru, false)) : ''}</span><span>${judgedHead ? esc(c384Num(r.value, r.unit, true)) : ''}</span><span class="${r.verdict === 'pass' ? 'ok' : 'bad'}">${esc(r.verdict === 'pass' ? '✓ Pass' : r.verdict === 'fail' ? '✗ Fail' : '— Not read')}</span></div>`).join('');
      const gh = ((QA.S.c384 || {}).figureHints || {})[g.figure];
      return `<div class="c384-fig"><div class="c384-fig-head"><b>${esc(g.figure)}</b> <span class="muted">· limit ${esc(g.limit)}</span>${QA.infoBtn('c384_' + c384Topic(g.figure), QA.topicHover('c384_' + c384Topic(g.figure)) || QA.about(g.figure))}</div>${gh ? `<div class="hint">${esc(gh)}</div>` : ''}<div class="table-scroll" data-name="${esc(p.name + ': ' + g.figure)}">${head}${body}</div></div>`;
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
  const R = {
    sel(g, k, lbl, options, topic, h, hc, extra) {
      if (!h) h = QA.termHint(g, k);                  // (the setting's hint as the list of names holds it, where the row has none)
      if (cr) { const fx = cr.fixed(g, k); if (fx) return crFixed(g, k, lbl, '', topic, options, fx); const tk = cr.token(g, k); if (tk) return crToken(g, k, lbl, '', topic, tk); const fe = cr.err(g, k); if (fe) { h = fe.text; hc = 'bad'; } }
      else if ((QA.S.ui.fieldErr || {})[g + '.' + k]) { h = QA.S.ui.fieldErr[g + '.' + k].text; hc = 'bad'; }    // (a refused choice: its reason beside it, fix 2 item 3)
      const v = S[g][k], st = markFor(g, k);
      // an option with a group goes under that heading (the recipes: built in, yours)
      let opts = '', grp = null;
      options.forEach((o) => {
        const og = o !== null && typeof o === 'object' ? o.group || null : null;
        if (og !== grp) { opts += (grp ? '</optgroup>' : '') + (og ? `<optgroup label="${esc(og)}">` : ''); grp = og; }
        opts += `<option value="${esc(String(optV(o)))}"${String(optV(o)) === String(v) ? ' selected' : ''}${o && o.disabled ? ' disabled' : ''}>${esc(optLabel(g, k, o))}</option>`;
      });
      if (grp) opts += '</optgroup>';
      return `${rowOpen(g, k, st)}${label(lbl, topic, st, g, k)}<select data-set="${g}.${k}" class="${st || ''}" aria-label="${esc(lbl)}"${told(g, k)}>${opts}</select>${wasLine(g, k, ...wasChoice(g, k, options))}${hint(h, hc, tie('h', g, k))}${extra || ''}</div>`;
    },
    inp(g, k, lbl, unit, topic, h, hc, bad, fmt) {
      if (!h) h = QA.termHint(g, k);
      if (cr) { const fx = cr.fixed(g, k); if (fx) return crFixed(g, k, lbl, unit, topic, null, fx); const tk = cr.token(g, k); if (tk) return crToken(g, k, lbl, unit, topic, tk); }
      const v = S[g][k], st = markFor(g, k);
      // a generator level, with levels in dBrG: shown and typed against the reference, kept in dBV
      const rel = unit === 'dBV' && S.path.genUnit === 'dBrG' && GEN_LEVELS.indexOf(g + '.' + k) >= 0 ? +S.path.genRef : null;
      const fe = cr ? cr.err(g, k) : QA.S.ui.fieldErr[g + '.' + k];                 // refused: what was typed stays, marked, with the reason
      if (fe) { bad = true; h = fe.text; hc = 'bad'; }
      // (a field of the person's that 0 stands empty for: an empty box with "not entered" in it, never a "0")
      const zero = !fe && QA.ZERO_EMPTY.indexOf(g + '.' + k) >= 0 && !(+v);
      const shown = fe && fe.typed !== undefined ? fe.typed : zero ? '' : rel !== null ? m(v - rel, 1) : fmt ? fmt(v) : v === null || v === undefined ? '' : String(v);
      const it = chg && st && chg.items[g + '.' + k];
      // (a field's value as the field shows it, with its unit; the value kept, not one being typed or refused)
      const fw = (x, u) => fieldWords(g, k, x, u, rel, fmt);
      const was = it ? fw(it.was, QA.unitOf(g, k, runState()) || unit) : null, now = it ? fw(v, unit) : null;
      return `${rowOpen(g, k, st)}${label(lbl, topic, st, g, k)}<div class="field ${bad ? 'bad' : st || ''}"><input data-set="${g}.${k}"${rel !== null ? ` data-add="${rel}"` : ''}${unit ? ` data-unit="${esc(unit)}"` : ''} class="num" value="${esc(shown)}"${zero ? ' placeholder="not entered"' : ''} aria-label="${esc(lbl)}"${told(g, k, unit)} spellcheck="false"${fe ? ' aria-invalid="true"' : ''}>${unit ? `<span id="${tie('u', g, k)}">${esc(rel !== null ? 'dBrG' : unit)}</span>` : ''}</div>${wasLine(g, k, was, now)}${hint(rel !== null ? (h ? h + ' ' : '') + '(' + m(v, 1) + ' dBV)' : h, hc, tie('h', g, k))}${cr ? crFollow(g, k) : ''}</div>`;
    },
    seg(g, k, lbl, opts, topic, h, hc, cols, extra) {
      if (!h) h = QA.termHint(g, k);
      if (cr) { const fx = cr.fixed(g, k); if (fx) return crFixed(g, k, lbl, '', topic, opts, fx); const tk = cr.token(g, k); if (tk) return crToken(g, k, lbl, '', topic, tk); const fe = cr.err(g, k); if (fe) { h = fe.text; hc = 'bad'; } }
      const v = S[g][k], st = markFor(g, k);
      // an option with `off` (the reason) is shown greyed out: there, but not to be had; one with `patch` writes more
      // than its own setting, all at once (the 384 kHz choice: the rate and the 384 kHz capture with it)
      const btns = opts.map((o) => { const on = String(optV(o)) === String(v); const dsc = ` aria-describedby="${[o && o.tip ? QA.tipId(o.tip) : ''].concat(told(g, k).replace(/^ aria-describedby="|"$/g, '').split(' ')).filter(Boolean).join(' ')}"`;
        return o && o.off ? `<button type="button" class="off" disabled aria-disabled="true" role="radio" aria-checked="false" data-off="${esc(String(optV(o)))}" title="${esc(o.off)}">${esc(optLabel(g, k, o))}</button>` : `<button type="button" data-set="${g}.${k}" data-v="${esc(String(optV(o)))}"${o && o.patch ? ` data-patch="${esc(JSON.stringify(on ? {} : o.patch))}"` : ''} class="${on ? 'on' : ''}" role="radio" aria-checked="${on}"${dsc} ${o && o.tip ? `data-tip="${esc(o.tip)}"` : `title="${esc(optLabel(g, k, o))}"`}>${esc(optLabel(g, k, o))}</button>`; }).join('');
      return `${rowOpen(g, k, st)}${label(lbl, topic, st, g, k)}<div class="segs ${st || ''}" role="radiogroup" aria-label="${esc(lbl)}"${cols ? ` style="grid-auto-flow: row; grid-template-columns: ${cols}"` : ''}>${btns}</div>${wasLine(g, k, ...wasChoice(g, k, opts))}${hint(h, hc, tie('h', g, k))}${extra || ''}</div>`;
    },
    txt(lbl, text, color, topic, h) {
      return `<div class="row">${label(lbl, topic, null)}<div class="text" style="color: ${color || 'var(--text)'}">${esc(text)}</div>${hint(h)}</div>`;
    },
    area(g, k, lbl, topic) {
      const st = markFor(g, k);
      return `${rowOpen(g, k, st)}${label(lbl, topic, cr ? null : st)}<textarea data-set="${g}.${k}" aria-label="${esc(lbl)}">\n${esc(S[g][k] || '')}</textarea>${wasLine(g, k)}</div>`;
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
  const panel = (title, topic, rows, chip) => {
    if (cr) {
      const keep = rows.filter(crOwn);
      if (!keep.length) return '';
      const ck = 'creator:' + page + ':' + title, cshut = !!QA.S.ui.folded[ck];
      return panelHtml(title, topic, cshut ? [] : keep, chip, ck, cshut);
    }
    const key = page + ':' + title, shut = !!QA.S.ui.folded[key];
    // its changed rows (a folded panel keeps their ids, for the column's count, as it draws no rows)
    const mine = [];
    if (chg) rows.join('').replace(/data-chg="([^"]+)"/g, (all, id) => { if (mine.indexOf(id) < 0) mine.push(id); return all; });
    return panelHtml(title, topic, shut ? [] : rows, chip, key, shut, mine);
  };
  // In the creator a panel keeps a row only if it sets one of the measurement's own run or analysis settings, or, on a step
  // that runs with a DAC, one of the DAC page's (wiring, buttons, curves and readings are the page's, not a recipe's); the
  // settings shown are noted for Other settings.
  const crOwn = (row) => {
    let own = false;
    String(row).replace(/data-(?:set|cr-key)="([a-z]+)\.([A-Za-z0-9]+)"/g, (all, g, k) => {
      const f = ((QA.S.schema && QA.S.schema.groups[g]) || {})[k];
      if ((g === page || (g === 'dac' && cr.dac && cr.dacRows)) && f && (f.kind === 'run' || f.kind === 'analysis')) { own = true; if (g === page) cr.shown[k] = true; }
      return all;
    });
    return own;
  };
  // The settings a panel shows that are its page's own, and whether any is away from its default: for its Defaults button
  const panelKeys = (rows) => {
    const page = QA.page(), sch = (QA.S.schema && QA.S.schema.groups[page]) || {}, cur = (QA.settings() || {})[page] || {};
    if (!QA.isMeas(page)) return null;
    const keys = [];
    // (the Stepped frequency sweep's Signal source row is two settings' one choice: its Undo and Undo all put it back,
    // never a panel's Defaults)
    rows.join('').replace(/<!--source-row-->[\s\S]*?<!--\/source-row-->/g, '').replace(/data-set="([a-z]+)\.([A-Za-z0-9]+)"/g, (all, g, k) => { if (g === page && sch[k] && sch[k].kind !== 'view' && keys.indexOf(k) < 0) keys.push(k); return all; });
    if (!keys.length) return null;
    return { keys: keys.map((k) => page + '.' + k), away: keys.filter((k) => JSON.stringify(cur[k]) !== JSON.stringify(sch[k].default)).length };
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
  const defaultsBtn = (rows, title) => { const d = panelKeys(rows); return d ? `<button type="button" class="panel-defaults" data-act="panel-defaults" data-keys="${esc(d.keys.join(','))}" data-title="${esc(title)}" aria-label="${esc('Defaults, ' + title)}" ${d.away ? '' : 'disabled'} title="${d.away ? 'Put this panel’s ' + d.away + ' changed setting' + (d.away === 1 ? '' : 's') + ' back to a new project’s (Undo brings ' + (d.away === 1 ? 'it' : 'them') + ' back)' : 'This panel is at its defaults'}">Defaults</button>` : ''; };
  // (ids: its rows' settings changed since the run on show; a folded panel says how many in its head, and keeps the ids)
  const panelHtml = (title, topic, rows, chip, key, shut, ids) => `<div class="panel${shut ? ' folded' : ''}" data-panel="${esc(topic)}"${ids && ids.length ? ` data-chg-n="${ids.length}"` + (shut ? ` data-chg-ids="${esc(ids.join(' '))}"` : '') : ''}><div class="panel-head"><h2 class="hd"><button type="button" class="panel-fold" data-act="panel-fold" data-key="${esc(key)}" aria-expanded="${!shut}" title="${shut ? 'Show this panel' : 'Fold this panel away'}"><span class="fold-mark" aria-hidden="true">${shut ? '▸' : '▾'}</span><b>${esc(title)}</b>${shut && ids && ids.length ? foldCount(ids, 'in it') : ''}</button></h2>${chip ? `<span class="panel-chip" style="background: ${chip[1] || 'transparent'}; color: ${chip[2] || 'var(--text-3)'}">${esc(chip[0])}</span>` : ''}<span class="grow"></span>${shut || cr ? '' : defaultsBtn(rows, title)}${QA.infoBtn(topic, /\d/.test(title) ? QA.topicHover(topic) || QA.about(title) : 'About ' + title.toLowerCase())}</div>${rows.join('')}</div>`;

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

  // -- shared pieces ------------------------------------------------------------------------------------------------------
  const vt = (dbv) => QA.volts(dbv);
  // the ceiling is a peak: a sine's at that level (a square at the same peak carries up to 3 dB more RMS)
  const PEAK_DB = 20 * Math.log10(Math.SQRT2);
  const ceilLine = () => 'The analyzer’s outputs play no signal past ' + vt(QA.ceiling() + PEAK_DB) + ' peak at the device (the peak of a ' + (QA.ceiling() > 0 ? '+' : '') + QA.ceiling().toFixed(1) + ' dBV sine)' + (QA.ceiling() > 0 ? ', raised for this project on its Project page' : '');
  // The project's ceiling, on its Project page: 0 dBV unless raised for a device that needs more than 1 V in
  // The bench's own parts: choose one (its values go onto the page), keep the page's values as one, or remove one.
  const partsRow = (kind) => {
    const list = ((QA.S.server.parts || {})[kind]) || [], s = QA.settings();
    const now = kind === 'loads' ? list.findIndex((p) => p.ohms === s.session.load && p.watts === s.session.loadWatts) : list.findIndex((p) => p.db === s.path.extL && p.db === s.path.extR && p.maxV === s.path.extMaxV);
    const can = kind === 'loads' ? s.session.load > 0 : (s.path.extL !== 0 && s.path.extL === s.path.extR);
    const opts = `<option value=""${now < 0 ? ' selected' : ''}>${list.length ? 'Choose one' : 'None saved yet'}</option>` + list.map((p, i) => `<option value="${i}"${i === now ? ' selected' : ''}>${esc(p.name)}</option>`).join('');
    return `<div class="row"><div class="row-label"><span>${kind === 'loads' ? 'Saved loads' : 'Saved dividers'}</span>${QA.infoBtn('parts', QA.topicHover('parts') || 'About your parts')}</div><div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap"><select data-part="${kind}" aria-label="${kind === 'loads' ? 'Saved loads' : 'Saved dividers'}" style="flex: 1 1 150px; min-width: 150px">${opts}</select>`
      + `<button type="button" class="tool" data-act="part-keep" data-kind="${kind}" ${can && now < 0 ? '' : 'disabled'} title="Save the values on this page to the list">Save</button><button type="button" class="tool" data-act="part-remove" data-kind="${kind}" data-i="${now}" ${now >= 0 ? '' : 'disabled'} title="Take the chosen one off the saved list, for every project">Remove</button></div></div>`;
  };
  const ceilRow = () => { const top = +QA.settings().session.ceiling || 0; return R.inp('session', 'ceiling', 'Generator level limit', 'dBV', 'ceiling',
    top > 0 ? 'The analyzer’s outputs play no signal past ' + vt(top + PEAK_DB) + ' peak at the device (the peak of a +' + top + ' dBV sine). Above 0 dBV the app goes only where it has measured the gain first: a level set at the device’s output, or the Maximum output search. The hookup check asks about it.'
      : 'The analyzer’s outputs play no signal past 1.414 V peak at the device (the peak of a 0 dBV sine). Raise it (+17.5 dBV at most) only for a device that needs more than 1 V in to reach full output.', top > 0 ? 'warn' : '', false, (v) => (v > 0 ? '+' + v : '0')); };
  function common() {
    const w = QA.wiring(S.path);
    const rate = QA.rate();
    const inText = 'IN L and IN R, always both · ' + (w.balIn ? 'across IN+ and IN− (no terminators on connected pairs; terminate any unused pair)' : 'IN+ against ground, terminators on IN−');
    // an attenuator after the outputs (Signal path): every level is the device's, and the outputs play that much more
    const pad = S.session.dut === 'jig' ? 0 : Math.max(0, +S.path.pad || 0);
    const padNote = (lv) => (pad ? '; ' + vt(lv) + ' at the device, after the ' + m(pad, pad % 1 ? 1 : 0) + ' dB attenuator' : '');
    const legText = (lv) => (!isFinite(lv) ? 'Set from the probe’s gain: never above ' + QA.ceilingText() + ' at the device' : (w.bal ? vt(lv + pad - 6.0206) + ' on each leg (' + m(lv + pad - 6.02, 1) + ' dBV), ' + vt(lv + pad) + ' across ' + (w.outs.length === 2 ? 'each pair' : 'the pair') : vt(lv + pad) + ' on ' + (w.outs.length === 2 ? 'each OUT+' : 'OUT+') + '; OUT− open') + padNote(lv));
    // (eq: a level given as the equivalent sine, the RMS of a sine with the same peak, not the waveform's own RMS)
    const levelHint = (lv, eq) => (!isFinite(lv) ? ['Type a level in dBV.', 'bad'] : lv > 0 ? [QA.over0(), 'bad'] : [m(lv, 1) + ' dBV is ' + vt(lv) + (eq ? ' RMS as an equivalent sine at the device (the waveform’s own RMS depends on its shape)' : ' RMS at the device') + (w.bal ? ', half of it on each leg' : '') + (pad ? '; the analyzer plays ' + m(lv + pad, 1) + ' dBV into the ' + m(pad, pad % 1 ? 1 : 0) + ' dB attenuator' : '') + '.', '']);
    const modeOpts = [{ v: 'Unbalanced', label: 'Unbalanced', tip: 'OUT+ to the device, its output back to IN+, terminators on IN−' },
      { v: 'Balanced', label: 'Balanced', tip: 'OUT+ and OUT− to the device, its + and − back to IN+ and IN−' },
      { v: 'Mixed', label: 'Mixed', tip: 'Outputs and inputs wired differently: set each on the Signal path page' }];
    // (a DAC fed digitally plays nothing from the analyzer's outputs: the DAC's outputs to the inputs, and the outputs only
    // for the pages the analyzer itself plays)
    const digiHint = (bal) => 'A DAC run: the DAC’s ' + (bal ? '+ and − to IN+ and IN−' : 'output to IN+, a terminator on IN−') + ', nothing from OUT. Pages the analyzer plays: ' + (bal ? 'OUT+ and OUT− to the device, its + and − back.' : 'OUT+ to the device, its output back to IN+.');
    const wiringHint = w.mixed ? 'Outputs ' + w.out + ', inputs ' + w.in + ': set each end on the Signal path page.' : QA.isDigital(S) ? digiHint(w.bal) : w.bal ? 'OUT+ and OUT− to the device; its + and − back to IN+ and IN−.' : 'OUT+ to the device; its output back to IN+, a terminator on IN−; OUT− open.';
    // (a page that plays nothing, listening only: the inputs' wiring alone, never the outputs' to the device)
    const listenHint = w.mixed ? 'Inputs ' + w.in + ': nothing plays from the outputs.' : w.balIn || w.bal ? 'The device’s + and − to IN+ and IN−; nothing plays from the outputs.' : 'The device’s output to IN+, a terminator on IN−; nothing plays from the outputs.';
    const listenOpts = [{ v: 'Unbalanced', label: 'Unbalanced', tip: 'The device’s output to IN+, terminators on IN−' },
      { v: 'Balanced', label: 'Balanced', tip: 'The device’s + and − to IN+ and IN−' }, modeOpts[2]];
    const wiringRows = (listen) => [R.seg('path', 'mode', 'Signal path configuration', listen ? listenOpts : modeOpts, 'wiring', listen ? listenHint : wiringHint)];
    const chanHint = w.outs.length === 2 ? 'Both outputs play; both inputs are measured.' : 'Only the ' + (w.outs[0] === 'L' ? 'left' : 'right') + ' output plays; the other input shows crosstalk.';
    // (upTo: a page that steps its level up, whose line gives the top step's: said so)
    const outRows = (lv, text, upTo) => wiringRows().concat([R.seg('path', 'chan', 'Generator channels', ['Left', 'Right', 'Both'], 'channels', chanHint), R.txt('Generator output', text || (upTo && isFinite(lv) ? 'Up to ' : '') + legText(lv), 'var(--text-2)', 'legs')]);
    const rangeOpts = (auto) => (auto ? [{ v: 'Auto', label: 'Auto', tip: 'Measure first, then pick the range' }] : []).concat(RANGES.map((r) => ({ v: r, label: r === 0 ? '0' : '+' + r, tip: (r === 0 ? '0' : '+' + r) + ' dBV' + (r >= 24 ? ', attenuator in' : '') })));
    const rangeHint = (meas, sig) => {
      const rv = S[meas].range;
      if (rv === 'Auto') return [meas === 'noise' ? 'Starts on 0 dBV and moves up only if the input clips.' : meas === 'tvf' || meas === 'tvl' || meas === 'fr' ? 'Picks each step’s range from the step before, with 3 dB to spare; a step that clips is measured again one range up.' : QA.drive(meas) ? 'From the target at the output, once the probe has read the gain: the most sensitive range with 3 dB to spare.' : 'Measures once on +42 dBV, then picks the most sensitive range with 3 dB to spare.', ''];
      const r = rv;
      // a range's full scale is what the converter reads, not what the inputs may be driven with: 40 V RMS at most, on any range
      let t = (r === 0 ? '0' : '+' + r) + ' dBV reads up to ' + vt(r) + ' RMS' + (r >= 24 ? ', attenuator in' : '') + '.' + (r >= 30 ? ' Connect nothing over ±40 V (peak, DC included): this range reads further, as headroom for peaks, not room for more signal.' : '');
      let c = '';
      // the signal (a level at the device) as it reaches the analyzer's inputs, after the gain before them: the range reads that
      if (sig !== null && isFinite(sig)) sig += QA.extMaxDb(S);
      if (sig !== null && isFinite(sig)) {
        const room = r - sig;
        if (room < 0) { t += ' Too small for the ' + m(sig, 1) + ' dBV signal: it will clip.'; c = 'bad'; }
        else if (room < 1) { t += ' Only ' + room.toFixed(1) + ' dB above the signal: any gain in the device will clip it.'; c = 'warn'; }
        // (the run on show clipped on this page: never advised to go lower, whatever the generator's level; a higher range
        // offered only where there is one above both this setting and the range the run clipped on)
        else if (results && results.overloaded === true) {
          const on = +results.inputRange, top = Math.max.apply(null, RANGES);
          const run = Number.isFinite(on) ? (on === 0 ? '0' : '+' + on) + ' dBV range' : 'its range';
          t += r > on ? ' This run clipped the input on the ' + run + '; this range is higher.'
            : r >= top ? ' This run clipped the input on the highest range.' : ' This run clipped the input: a higher range reads it.';
          c = 'warn';
        }
        else if (room > 12) { t += ' ' + Math.round(room) + ' dB above the ' + m(sig, 1) + ' dBV signal expected at the inputs: a lower range has a lower noise floor.'; c = 'warn'; }
        else t += ' The ' + m(sig, 1) + ' dBV signal has ' + Math.round(room) + ' dB to spare.';
      }
      return [t, c];
    };
    const rangeRow = (meas, sig) => { const h = rangeHint(meas, sig); return R.seg(meas, 'range', 'Analyzer input range (dBV)', rangeOpts(true), 'range', h[0], h[1], 'repeat(5, minmax(0, 1fr))'); };
    const inputPanel = (meas, sig, withWiring) => {
      const rv = S[meas].range, att = rv !== 'Auto' && rv >= 24;
      return panel('Analyzer input', 'input', [rangeRow(meas, sig)].concat(withWiring ? wiringRows(meas === 'noise' && !QA.isDigital(S)) : [R.txt('Signal path configuration', w.mixed ? 'mixed: outputs ' + w.out + ', inputs ' + w.in : w.out + ', both ends', 'var(--text-2)', 'wiring')], [R.txt('Analyzer input connections', inText, 'var(--text-2)', 'measures')]),
        [rv === 'Auto' ? 'Range automatic' : att ? 'Attenuator in' : 'Attenuator out', att ? 'var(--warn-weak)' : 'transparent', att ? 'var(--warn)' : 'var(--text-3)']);
    };
    // 30 and 80 kHz: the old THD+N bandwidths (specs quoted "80 kHz BW"), offered where the rate reaches them
    const bandOpts = [{ v: '20-20k', label: '20 Hz – 20 kHz' }, { v: '22-22k', label: '22 Hz – 22 kHz' }, { v: '10-24k', label: '10 Hz – 24 kHz, all of it' },
      { v: '20-30k', label: '20 Hz – 30 kHz' + (0.45 * rate < 30000 ? ' (96 kHz and up)' : ''), disabled: 0.45 * rate < 30000 }, { v: '20-80k', label: '20 Hz – 80 kHz' + (0.45 * rate < 80000 ? ' (192 kHz)' : ''), disabled: 0.45 * rate < 80000 }, { v: 'Custom', label: 'Custom' }];
    const bandHint = (meas) => ({ '20-30k': 'A THD+N bandwidth older specs quote: harmonics of the top octave up to 30 kHz count.', '20-80k': 'The 80 kHz bandwidth of older amplifier specs (“THD+N, 80 kHz BW”): reads more noise than 20 kHz, and the harmonics of tones up to about 25 kHz.', '20-20k': 'The audio band, the usual for specs (AES17 figures are quoted over it).', '22-22k': 'The slightly wider band of IEC practice: reads a little more noise.', '10-24k': 'Everything the 48 kHz rate captures, rumble and the top octave included.', Custom: 'Now ' + QA.hzShort(S[meas].lo) + ' – ' + QA.hzShort(S[meas].hi) + '.' }[S[meas].band]);
    const weightHint = (meas) => ({ RIAA: 'The phono playback curve: +19 dB at 20 Hz, −20 dB at 20 kHz, 0 dB at 1 kHz.', 'RIAA inv': 'The recording curve, RIAA upside down: refers a phono stage’s output to its input.', None: 'Every frequency counts the same.', A: 'Like the ear at low levels: deep bass and the top octave count less. The usual for noise specs.', C: 'Flat from 31.5 Hz to 8 kHz: unlike A, it keeps hum in the result.', 468: 'ITU-R 468: peaks 12 dB at 6.3 kHz, where hiss is most annoying; the broadcast and European spec. Read as RMS here (the standard’s meter is quasi-peak).', ARM: 'CCIR-ARM: the 468 curve set 0 dB at 2 kHz, read as an average: Dolby’s, for tape and preamps.', 'CCIR-RMS': 'CCIR-RMS: AES17-2020’s name for the same curve set 0 dB at 2 kHz, read RMS: the weighting of AES17’s noise and dynamic-range figures, a DAC’s among them.' }[S[meas].weight]);
    const bandPanel = (meas) => panel('Bandwidth & weighting', 'band', [R.sel(meas, 'band', 'Measurement bandwidth', bandOpts, 'band', bandHint(meas))]
      .concat(S[meas].band === 'Custom' ? [R.inp(meas, 'lo', 'High-pass', 'Hz', 'band'), R.inp(meas, 'hi', 'Low-pass', 'Hz', 'band')] : [],
        [R.seg(meas, 'weight', 'Weighting', [{ v: 'None', label: 'None', tip: 'Unweighted: every frequency in the band counts alike' }, { v: 'A', label: 'A', tip: 'A-weighting: the ear at low levels' }, { v: 'C', label: 'C', tip: 'C-weighting: flat from 31.5 Hz to 8 kHz, hum kept' }, { v: '468', label: QA.termChoice(meas, 'weight', '468'), tip: 'ITU-R 468: the broadcast noise curve, peaking at 6.3 kHz' }, { v: 'ARM', label: QA.termChoice(meas, 'weight', 'ARM'), tip: 'CCIR-ARM: the 468 curve set 0 dB at 2 kHz, read average' }, { v: 'RIAA', label: 'RIAA', tip: 'The phono playback curve' }, { v: 'RIAA inv', label: QA.termChoice(meas, 'weight', 'RIAA inv'), tip: 'The phono recording curve: RIAA upside down' }, { v: 'User', label: 'User', tip: 'Your own curve, imported from a file' }, { v: 'CCIR-RMS', label: 'CCIR-RMS', tip: 'The CCIR-ARM curve read RMS: AES17’s noise weighting' }], 'weight',
          S[meas].weight === 'User' ? (S.userWeighting ? 'Your curve, ' + S.userWeighting.name + ': ' + S.userWeighting.points.length + ' points, ' + QA.hzShort(S.userWeighting.points[0][0]) + ' to ' + QA.hzShort(S.userWeighting.points[S.userWeighting.points.length - 1][0]) + '.' : 'No curve yet: import one (two columns, Hz and dB).') : weightHint(meas),
          S[meas].weight === 'User' && !S.userWeighting ? 'warn' : '', 'repeat(4, minmax(0, 1fr))'),
         ...(S.userWeighting && S[meas].weight !== 'User' ? [R.seg(meas, 'weightUser', 'Additional user weighting', ['Off', 'On'], 'weight', S[meas].weightUser === 'On' ? 'Your curve, ' + S.userWeighting.name + ', is applied as well.' : 'The standard curve alone.')] : []),
         `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button(S.userWeighting ? 'Another curve' : 'Import a weighting curve', 'weight-import', 'title="A text file of two columns: frequency in Hz, gain in dB"')}${S.userWeighting ? R.button('Remove the curve', 'weight-clear') : ''}</div></div>`]));
    // (a DAC run's: no time, its readings each of the DAC page's length, never this size's)
    // (a DAC run's bins at the rate it captures at, the DAC page's Analyzer sample rate: A4, 0.39.0)
    const fftOpts = (list, noTime) => { const fs = noTime && QA.isDigital(S) ? +S.dac.capture || rate : rate; return list.map((n) => ({ v: n, label: QA.kpts(n) + (noTime ? '' : ' · ' + QA.secs(n / fs)) + ' · ' + (fs / n < 1 ? (fs / n).toFixed(3) : (fs / n).toFixed(1)) + ' Hz bins' + (fs !== rate ? ' at ' + QA.hzShort(fs) : '') })); };
    const fftHint = (n) => QA.kpts(n) + ' points: ' + QA.secs(n / rate) + ' per acquisition, bins ' + (rate / n).toFixed(rate / n < 1 ? 3 : 2) + ' Hz apart. Doubling halves the bins and doubles the time; THD+N stays the same.';
    // (a DAC run: its readings are the DAC page's, each of a set length; this size is the spectrum drawn of each tone)
    const dacFftHint = (n) => { const fs = +S.dac.capture || rate; return QA.kpts(n) + ' points: the spectrum drawn of each tone, bins ' + (fs / n).toFixed(fs / n < 1 ? 3 : 2) + ' Hz apart at ' + QA.hzShort(fs) + '. The acquisitions are the DAC page’s, ' + QA.sig(+S.dac.acquisitionS) + ' s or longer each.'; };
    const winOpts = ['Rectangle', 'Bartlett', 'Hamming', 'Hann', 'Blackman-Harris', 'Flat top', 'Kaiser 5', 'Kaiser 7', 'Kaiser 14', 'Equiripple'];
    // A page's window select [design F4/F5 2, 3]: each window by its name, the four the app recommends (the
    // schema's `recommended`, app/settings.py WINDOWS_RECOMMENDED) with the word beside it, and once its costs at this
    // FFT size have come, its side lobes and noise bandwidth; under it what the chosen window costs at the page's FFT
    // size and rate (and `longest`, the longest block a step runs where that is more)
    const winRow = (meas, h, hc, longest) => {
      const g = S[meas], n = +g.fft, f = (((QA.S.schema || {}).groups || {})[meas] || {}).win || {};
      const names = Array.isArray(f.choices) && f.choices.length ? f.choices : winOpts;
      const rec = winRec(meas);
      const ok = n >= WIN_N_LEAST && n <= WIN_N_MOST;
      if (ok) winForget(meas, n);
      const mine = ok ? winCost(meas, n, g.win, true) : null;       // the chosen window's, asked when drawn
      // the others' as they have come: asked only once the list is opened (QA.winListOpen)
      // the chosen one by its name alone, so the closed list is never cut short (its costs are in the line under it)
      const opts = names.map((wn) => ({ v: wn, label: winOptLabel(wn, rec, wn === g.win ? null : ok ? winHave(n, wn) : null) }));
      return R.sel(meas, 'win', 'Window', opts, 'win', h, hc, QA.fold('win:' + meas, 'Compare windows', (ok ? winCostsHtml(meas, g.win, n, rate, mine, +longest || 0) : '') + winNoteHtml(meas, rec), 'hint-fold'));
    };
    const winHint = (wn) => ({ 'Kaiser 5': 'Kaiser, β = 5: a narrow peak like Hamming’s, skirts 37 dB down.', 'Kaiser 7': 'Kaiser, β = 7: about Hann’s width, skirts 51 dB down and falling.', 'Kaiser 14': 'Kaiser, β = 14: a wide peak, skirts about 106 dB down: small lines beside a big one.', Equiripple: 'Dolph-Chebyshev: every skirt 170 dB down, a peak about 13 bins wide: the smallest lines beside a big one.', Hann: 'The general choice: narrow peaks, skirts that fall fast.', Hamming: 'A slightly narrower peak than Hann; its skirts stop falling.', 'Blackman-Harris': 'Lower skirts, a wider peak: small lines beside a big one.', 'Flat top': 'The widest peak, but a tone’s level reads true even off-bin: the choice for level.', Rectangle: 'No taper: sharpest for tones that fit the block, worst for anything else.', Bartlett: 'A triangle: its skirts fall slowly, so the tone spills into THD+N.' }[wn]);
    // Live updates: overlapping blocks, a new reading every eighth of a block or quarter second, whichever is longer
    const liveRow = (meas) => {
      const g = S[meas], fft = g.fft, hop = Math.max(256, Math.min(fft, Math.max(Math.floor(fft / 8), Math.floor(rate / 4))));
      return R.seg(meas, 'liveHop', 'FFT overlap', ['Faster', 'Every block'], 'live_hop', g.liveHop === 'Faster' && hop < fft
        ? 'Continuous mode: a new result every ' + QA.secs(hop / rate) + ', each over the last ' + QA.secs(fft / rate) + ' (overlapping blocks).'
        : 'Continuous mode: a new result every ' + QA.secs(fft / rate) + ', when each block is full.');
    };
    // cross-correlation: the choice's hint (app.xcorr): what it needs, and that its figures are added
    const xcorrHint = () => 'One device output to both inputs by a splitter: shared figures added.';
    const avgOpts = [{ v: 1, label: 'None' }].concat([2, 4, 8, 16, 32, 64, 100].map((v) => ({ v, label: String(v) })));
    const avgHint = (meas) => {
      const n = S[meas].avg, t = S[meas].fft / rate;
      if (n <= 1) return 'One acquisition per reading: a new reading every ' + QA.secs(t) + '. Averaging steadies the readings; the (i) explains the two kinds.';
      const sync = meas === 'thd' && S.thd.avgType === 'Synchronous';
      if (S[meas].avgType === 'Cross-correlation') return n + ' blocks of each input, power-averaged, with figures added from what the two share: only the noise they don’t share falls. ' + QA.secs(n * t) + ' per reading.';
      return sync ? n + ' blocks averaged in time: random noise falls ' + (10 * Math.log10(n)).toFixed(1) + ' dB and harmonics under it appear; THD+N reads lower than the device is. ' + QA.secs(n * t) + ' per reading.'
        : n + ' readings averaged by power: the grass is about ' + Math.sqrt(n).toFixed(1) + '× steadier; the floor and THD+N stay where they are. ' + QA.secs(n * t) + ' per reading.';
    };
    const dwellOpts = [{ v: 0, label: 'None' }, { v: 0.1, label: '0.1 s' }, { v: 0.5, label: '0.5 s' }, { v: 1, label: '1 s' }, { v: 2, label: '2 s' }];
    const dwellRow = (meas) => R.sel(meas, 'dwell', 'Dwell time', dwellOpts, 'dwell', S[meas].dwell ? 'Plays each tone ' + S[meas].dwell + ' s before measuring it.' : 'No extra wait: each tone is measured 43 ms after it starts.');
    const settleRow = (meas) => R.sel(meas, 'settle', 'Settling tolerance', [{ v: null, label: 'Off' }, { v: 0.1, label: 'Until two readings agree within 0.1 dB' }, { v: 0.05, label: 'Until two readings agree within 0.05 dB' }, { v: 0.01, label: 'Until two readings agree within 0.01 dB' }], 'settling',
      S[meas].settle ? 'Measures each step again until two acquisitions in a row agree within ' + S[meas].settle + ' dB, up to five tries: at least twice as long.' : 'One acquisition per step: the fastest.');
    // Level control the generator, or at the device's output in volts or watts (a probe measures the gain first).
    const driveOpts = [{ v: 'Generator', label: 'Generator', tip: 'dBV at the DUT input: what the analyzer plays' },
      { v: 'Output volts', label: 'DUT output voltage', tip: 'Volts RMS at the device’s output' }, { v: 'Output watts', label: 'DUT output power', tip: 'Watts into the load named on the Project page' }];
    const driveRows = (meas) => {
      const d = QA.drive(meas), tvl = QA.swept(meas, S[meas]);
      const rows = [R.seg(meas, 'drive', 'Level control', driveOpts, 'drive',
        !d ? (((QA.settings() || {}).session || {}).dut === 'none' ? 'The level that reaches the analyzer’s inputs through the cables (a loopback: no device).' : 'The level the analyzer plays, at the device’s input.') : 'At the device’s output: a quiet probe measures the gain first, and the generator is set from it, never above ' + QA.ceilingText() + (QA.ceiling() > 0 ? ', this project’s ceiling.' : '.'))];
      if (!d) return rows;
      const U = d.unit, at = (dbv) => (U === 'W' ? QA.volts(dbv) + ' RMS across ' + d.R + ' Ω' : m(dbv, 2) + ' dBV');
      const p0 = isFinite(d.targetDbv) ? QA.probeLevel(d.targetDbv, 80) : NaN, p1 = isFinite(d.targetDbv) ? QA.probeLevel(d.targetDbv, 40) : NaN;
      const ph = d.err ? [d.err, 'bad'] : [(tvl ? 'Up to ' : '') + at(d.targetDbv) + '. The probe starts at ' + m(p0, 1) + ' dBV and climbs no higher than ' + m(p1, 1) + ' dBV' + (meas === 'fr' || meas === 'tvf' ? ', at 1 kHz.' : '.'), ''];
      if (tvl) {
        if (meas === 'tvl' && S.tvl.plan === 'Custom') { if (d.err) rows.push(R.txt('Level', d.err, 'var(--danger)', 'drive')); return rows; }
        rows.push(R.inp(meas, 'from' + U, 'Start DUT output level', U, 'drive', isFinite(d.fromDbv) ? at(d.fromDbv) + '.' : '', '', false));
        rows.push(R.inp(meas, 'to' + U, 'Stop DUT output level', U, 'drive', ph[0], ph[1], !!d.err));
      } else {
        rows.push(R.inp(meas, 'out' + U, meas === 'imd' ? (U === 'W' ? 'DUT output power (equivalent sine)' : 'DUT output voltage (equivalent sine)') : U === 'W' ? 'DUT output power' : 'DUT output voltage (RMS)', U, 'drive', ph[0], ph[1], !!d.err));
      }
      return rows;
    };
    const driveSig = (meas, lv) => { const d = QA.drive(meas); return d ? d.targetDbv : lv; };
    // the scope's span and trigger, and the second pane (Level & distortion and the generator's page)
    const scopeRows = (meas) => {
      const G = S[meas], edge = G.trig === 'Rising' || G.trig === 'Falling';
      return [R.sel(meas, 'scopeMs', 'Time span', [{ v: 'Auto', label: 'Auto: 10 ms, or two cycles' }].concat([1, 2, 5, 10, 20, 50, 100, 200, 500].map((v) => ({ v, label: v + ' ms' }))), 'scope'),
        R.seg(meas, 'trig', 'Scope trigger', ['Tone', 'Rising', 'Falling', 'Free'], 'scope', { Tone: 'Where the fundamental rises through zero.', Rising: 'Where the channel rises through the level.', Falling: 'Where it falls through the level.', Free: 'The start of the block.' }[G.trig])]
        .concat(edge ? [R.inp(meas, 'trigV', 'Trigger level', 'V', 'scope'), R.seg(meas, 'trigCh', 'Trigger source', [{ v: 'L', label: 'IN L' }, { v: 'R', label: 'IN R' }], 'scope')] : [],
          [R.seg(meas, 'fscale', 'Frequency scale', ['Log', 'Linear'], 'fscale', G.fscale === 'Linear' ? 'Each hertz the same width: harmonics evenly spaced.' : 'Each octave the same width, as hearing has it.'),
          R.sel(meas, 'panes', 'Second graph pane', ['None', 'Spectrum', 'Bands', 'Waveform', 'X–Y'].filter((v) => v !== G.view), 'panes', G.panes === 'None' || G.panes === G.view ? 'Another view of the same run, under the graph.' : G.panes + ', under the graph.')]);
    };
    // a spectrogram's look, on every page that has one: view settings, drawn again at once from the run on show
    const sgRows = (meas) => {
      const G = S[meas];
      return [R.seg(meas, 'sgColours', 'Spectrogram colour map', ['Rainbow', 'Violet to yellow'], 'sg_colours', G.sgColours === 'Violet to yellow' ? 'Even steps of lightness; suits colour-blind readers.' : 'Violet, blue, green, yellow, red: levels far apart told apart.'),
        R.sel(meas, 'sgRange', 'Spectrogram range', [60, 90, 120, 150, 180, 200].map((v) => ({ v, label: v + ' dB' })), 'sg_range', 'The colours reach this far below the top, never under −200 dBV.'),
        R.seg(meas, 'sgTop', 'Spectrogram top of scale', ['Peak', 'Typed'], 'sg_range', G.sgTop === 'Typed' ? 'The top colour stands for the level typed below.' : 'The top colour is the loudest cell, rounded up to 10 dB.')]
        .concat(G.sgTop === 'Typed' ? [R.inp(meas, 'sgTopLevel', 'Spectrogram typed top of scale', 'dBV', 'sg_range', 'One scale for every run compared: −180 to +55 dBV.', '', false, (v) => m(v, 1))] : [],
          [R.seg(meas, 'sgAxes', 'Spectrogram orientation', ['Time across', 'Frequency across'], 'sg_axes', G.sgAxes === 'Frequency across' ? 'Frequency along the bottom, time up the side.' : 'Time along the bottom, frequency up the side.')]);
    };
    const sgFrameRow = (meas) => R.sel(meas, 'sgFrame', 'Spectrogram FFT size', [256, 512, 1024, 2048, 4096, 8192].map((v) => ({ v, label: v + ' points · ' + m(v / rate * 1000, 1) + ' ms' })), 'plot_spectrogram', 'Shorter: quicker changes, coarser frequencies (bins ' + m(rate / S[meas].sgFrame, 0) + ' Hz apart).');
    const outPin = S.analyzer.outRange === undefined || S.analyzer.outRange === 'Auto' ? 18 : +S.analyzer.outRange;
    const outLimit = outPin - 0.5 + (w.bal ? 6.0206 : 0) - pad;      // the most the analyzer can give the device (engine.output_limit_dbv)
    // a level's hint on a page whose next run has a quiet first reading (0.45.0): the sentence that says so after it
    const quiet = (page, hint) => (QA.quietFirst(page) && QA.quietWords() ? (hint ? hint + ' ' : '') + QA.quietWords() : hint);
    return { w, digiHint, rate, pad, outLimit, inText, legText, levelHint, quiet, wiringRows, outRows, rangeRow, inputPanel, bandPanel, fftOpts, fftHint, winOpts, winHint, winRow, avgOpts, avgHint, xcorrHint, dwellRow, settleRow, modeOpts, driveRows, driveSig, liveRow, scopeRows, sgRows, sgFrameRow, dacFftHint };
  }

  // -- a DAC fed codes [design 12.2, 12.7]: the dac group's panels -------------------------------------------------------------
  // A field's choices as the app's schema gives them (GET /schema), else the value set now alone
  const choicesOf = (g, k) => { const f = ((QA.S.schema || {}).groups || {})[g]; const ch = f && f[k] && f[k].choices; return Array.isArray(ch) && ch.length ? ch : [S[g][k]]; };
  const dacState = () => (QA.S.server && QA.S.server.dac) || {};
  const kHz = (r) => String(+(r / 1000).toFixed(r % 1000 ? 1 : 0)) + ' kHz';
  // What of its own page a digital run reads besides the dac group (app/settings.py DAC_GROUP_READS)
  // (fix 2, item 9) a sweep's: what the selected points take, as the DAC plan takes them (Start and Stop only for the
  // per-octave choices of PCM; your list for Custom; nothing more for the ISO choices or DSD)
  const sweepReads = (g) => (S.dac.format === 'DSD' && g === 'tvf' ? 'nothing more than Sweep points (DSD plays its own octave points)'
    : S[g].pts === 'Custom' ? 'Sweep points and your list' : S[g].pts === 'ISO' || S[g].pts === 'ISO3' ? 'Sweep points alone' : 'Sweep points, Start frequency and Stop frequency');
  const OWN_READS = { thd: 'only FFT size and Window, for the spectrum it draws', tvf: () => sweepReads('tvf'), xtalk: () => sweepReads('xtalk'), trend: 'Measurement duration and Logging interval', noise: 'Mains frequency alone',
    // (a page only a DAC plays: what it measures is its own, the format, level and capture the DAC page's)
    nmod: 'Test', oob: 'Test', lowlevel: 'Test, its offsets and the tone’s frequency', jtest: 'the J-test’s Word length' };
  // The Stepped frequency sweep's one Signal source row: the project's source (dac.source: the generator, an audio
  // device, file playback) and the sweep's own external source (tvf.source) as four choices. Every choice writes both
  // keys in one change, their own values: External source is dac.source "Analyzer outputs" with tvf.source "Outside
  // source"; each of the others is its dac.source with tvf.source "The analyzer". (A digital project with tvf.source left
  // at the external source runs as the DAC route, which reads no tvf.source: it is shown as that route.) Where both keys
  // changed since the run on show, the app lists the pair (app.settings.changes) and the column counts it once
  // (QA.panels: the tvf.source item rides on the dac.source one): the row says the run's source from both, and its Undo
  // puts both back in one change.
  const SRC_TEXT = { ext: 'A test record, CD, tape or DAC plays the tones; the analyzer only listens, and records each new tone once it holds steady.',
    gen: 'The analyzer’s own outputs play each tone.' };
  const sweepSource = (h) => {
    const d = S.dac, T = S.tvf, dig = QA.DAC_DIGITAL.indexOf(d.source) >= 0;
    const word = (src, tv) => (QA.DAC_DIGITAL.indexOf(src) >= 0 ? QA.termChoice('dac', 'source', src) : tv === 'Outside source' ? QA.termChoice('tvf', 'source', 'Outside source') : QA.termChoice('dac', 'source', 'Analyzer outputs'));
    const nowWord = word(d.source, T.source), ext = !dig && T.source === 'Outside source';
    const both = (src, tv) => ({ dac: { source: src }, tvf: { source: tv } });
    const opts = [['dac.source', 'Analyzer outputs', 'The analyzer’s outputs play each tone', both('Analyzer outputs', 'The analyzer')],
      ['dac.source', 'Audio device', 'This computer plays codes to a DAC', both('Audio device', 'The analyzer')],
      ['dac.source', 'Test files', 'Files played to the DAC', both('Test files', 'The analyzer')],
      ['tvf.source', 'Outside source', 'A record, tape, disc or player plays the tones; the analyzer only listens', both('Analyzer outputs', 'Outside source')]];
    const itD = chg && chg.items['dac.source'], itT = chg && (chg.items['tvf.source'] || (itD && itD.pair));
    const g0 = itD || !itT ? 'dac' : 'tvf', st = markFor(g0, 'source');
    const wasD = itD ? itD.was : d.source, wasT = itT ? itT.was : T.source, wasWord = word(wasD, wasT);
    const btns = opts.map(([gk, v, tip, patch]) => {
      const lbl = word(gk === 'tvf.source' ? 'Analyzer outputs' : v, gk === 'tvf.source' ? 'Outside source' : 'The analyzer'), on = lbl === nowWord;
      return `<button type="button" data-set="${gk}" data-v="${esc(v)}" data-patch="${esc(JSON.stringify(on ? {} : patch))}" class="${on ? 'on' : ''}" role="radio" aria-checked="${on}" data-tip="${esc(tip)}" aria-describedby="${[QA.tipId(tip), tie('t', g0, 'source'), tie('w', g0, 'source'), tie('h', g0, 'source')].join(' ')}">${esc(lbl)}</button>`;
    }).join('');
    // the pair's Undo: both keys back as the run on show had them, in one change (none while a sequence set either)
    const pairUndo = itD && itD.pair && !chg.busy && !itD.recipe && !itD.pair.recipe
      ? `<button type="button" class="was-undo" data-act="set-many" data-patch="${esc(JSON.stringify(both(wasD, wasT)))}" data-tip="${esc('Put back ' + wasWord + ', as ' + chg.ref.had)}" aria-describedby="${QA.tipId('Put back ' + wasWord + ', as ' + chg.ref.had)}" aria-label="${esc('Undo Signal source: put back ' + wasWord)}">Undo</button>` : null;
    const fe = QA.S.ui.fieldErr['dac.source'] || QA.S.ui.fieldErr['tvf.source'];       // a refusal of the change, said here
    const text = fe ? fe.text : ext ? SRC_TEXT.ext : dig ? h[0] : SRC_TEXT.gen;
    return `<!--source-row-->${rowOpen(g0, 'source', st)}${label('Signal source', 'dac_source', st, g0, 'source')}<div class="segs ${st || ''}" role="radiogroup" aria-label="Signal source" style="grid-auto-flow: row; grid-template-columns: 1fr 1fr">${btns}</div>`
      + `${wasLine(g0, 'source', wasWord, nowWord, pairUndo)}${hint(text, fe ? 'bad' : ext || !dig ? '' : h[1], tie('h', g0, 'source'))}</div><!--/source-row-->`;
  };
  // Where the signal comes from, and the device: the Signal source rows of every DAC page and of each DAC-capable one
  // [design 12.2, 12.7]
  const sourceRows = (pg) => {
    const d = S.dac, st = dacState(), only = QA.DAC_ONLY.indexOf(pg) >= 0;
    const byMe = d.player === 'I play them';
    // (C5: how the two routes differ, and when to pick which: app/controller.py, the hookup's checks of each)
    const h = d.source === 'Audio device' ? ['The program streams the codes to the device you choose as they play, with sole use, and reads back its rate and format: for a DAC on this computer. The analyzer’s outputs stay silent.', '']
      : d.source === 'Test files' ? [byMe ? 'The program writes the signals as files, and you play them on the DAC when asked; the analyzer’s outputs stay silent.'
        : st.computerPlays === 'device' ? 'The program writes each signal as a file (WAV) and plays it itself, to the playback device below, recognising each by its header; Manual: you play them on any player. The analyzer’s outputs stay silent.'
          : 'The program writes each signal as a file (WAV) and plays it itself, through this computer’s sound output, recognising each by its header; Manual: you play them on any player. The analyzer’s outputs stay silent.', '']
        : only ? ['This page measures a DAC from digital signals: choose an audio device or test files.', 'warn']
        // (a page that plays nothing from them, Noise & hum: its outputs stay silent, as its Generator panel says)
        : QA.needsTone && !QA.needsTone(pg) ? ['Nothing is played: this page listens to what the device puts out.', ''] : ['The analyzer’s own outputs play the signal.', ''];
    const rows = [pg === 'tvf' && !cr ? sweepSource(h) : R.seg('dac', 'source', 'Signal source', [{ v: 'Analyzer outputs', label: QA.termChoice('dac', 'source', 'Analyzer outputs'), tip: 'The analyzer’s outputs play the signal; a DAC is not measured' },
      { v: 'Audio device', label: 'Audio device', tip: 'Codes streamed to a DAC on this computer as they play' }, { v: 'Test files', label: QA.termChoice('dac', 'source', 'Test files'), tip: 'Test files, played by this computer or by you' }], 'dac_source', h[0], h[1])];
    // (since 0.30.0) the program plays test files itself to a device of this computer's, with sole use of it, where it
    // has the computer's audio devices (state.dac.computerPlays "device"); macOS's own player elsewhere
    const itself = d.source === 'Test files' && !byMe && (st.computerPlays === 'device' || st.computerPlays === 'failed');
    if (d.source === 'Test files') {
      rows.push(R.seg('dac', 'player', 'Playback mode', choicesOf('dac', 'player'), 'dac_player',
        byMe ? 'You play each file when asked, on any player.' : (d.format === 'DSD' ? 'This computer plays PCM only: for DSD choose Manual.'
          : itself ? 'This computer plays each file itself to the playback device below, with sole use of it; you do nothing.'
            : st.computerPlays === 'simulated' ? 'The demo plays each file to its simulated DAC when its turn comes; you do nothing.'
              : 'This computer plays each file to its sound output as Audio MIDI Setup has it: choose the DAC there, as the hookup sheet asks.'),
        !byMe && d.format === 'DSD' ? 'warn' : ''));
    }
    if (d.source === 'Audio device' || itself) {
      const list = st.devices || [], dev = list.find((x) => x.id === d.device) || null;
      // a device another program holds, or is playing through, is said in a word in its name (the hint says it in full);
      // this computer's own loudspeakers are not offered
      const busy = (x) => (x.speakers ? ' (loudspeakers)' : x.heldElsewhere ? ' (held)' : x.inUse ? ' (in use)' : '');
      if (st.computerPlays === 'failed') rows.push(R.txt('Playback device', st.audioWords || st.words || 'This computer’s audio devices can’t be reached.', 'var(--danger)', 'dac_device'));
      else if (list.length) {
        const opts = (dev ? [] : [{ v: d.device || '', label: d.device ? 'Not attached' : 'Choose one' }])
          .concat(list.map((x) => ({ v: x.id, label: x.name + (x.transportAllowed === false ? ' (' + x.transport + ': not offered)' : busy(x)), disabled: !!x.speakers && x.id !== d.device })));
        const said = !dev ? (d.device ? 'The device chosen is not attached: plug it in, or choose the output the DAC is on.' : 'Choose the output the DAC is on.')
          : dev.speakers ? 'This computer reports this output as its own loudspeakers, which are not a DAC to measure: choose the output the DAC is on.'
            : dev.heldElsewhere ? 'Another program holds sole use of ' + dev.name + ': quit it, or have it let go, before a run.'
              : dev.inUse ? 'Another program is playing through ' + dev.name + ': stop its sound before a run.'
                : (dev.default ? 'This computer’s default output: its other sound is silent while a run plays. ' : '')
                  + (dev.drives ? 'Whatever it drives plays the test signals at full level. ' : '')
                  + (st.computerPlays === 'device' ? 'Not yet confirmed exact on a real DAC at the bench.' : dev.about || dev.name);
        rows.push(R.sel('dac', 'device', 'Playback device', opts, 'dac_device', said, !dev || dev.speakers || dev.heldElsewhere || dev.inUse ? 'warn' : ''));
      } else rows.push(R.txt('Playback device', st.words || 'No audio device is listed.', 'var(--text-2)', 'dac_device'));
    }
    return rows;
  };
  // This DAC's output at full scale as its last check found it: from the gain it measured, else from L1 and L2
  // [design 9.1]
  const lastFullScale = () => { const st = dacState(); return QA.dacFullScale(st.gainDbVfs, st.l1Dbfs, st.l2V); };
  // The level asked for, in volts and dBu at this DAC's output where its last check measured the gain [design 12.7]
  const levelWords = (dbfs) => {
    const fs = lastFullScale();
    if (!isFinite(dbfs)) return ['Type a level in dBFS.', 'bad'];
    if (S.dac.format === 'DSD') return [QA.dacNum(dbfs, 'dBFS') + ' of the PCM scale; DSD levels are read against 0 dB SA-CD (the DSD-to-PCM offset is on the DAC page).', ''];
    if (!fs) return [QA.dacNum(dbfs, 'dBFS') + ': RMS against a full-scale sine. Volts follow once the DAC check has measured its gain.', ''];
    const v = fs.v * Math.pow(10, dbfs / 20);
    return [QA.dacNum(dbfs, 'dBFS') + ' is ' + QA.si(v, 'V') + ' RMS (' + QA.dacNum(QA.dbuOf(v), 'dBu', true) + ') at this DAC’s output, from its last check’s ' + (fs.from === 'gain' ? 'gain.' : 'maximum input level and the output there (no gain measured).'), ''];
  };
  // Each DSD modulator profile's own figures at the DSD rate set [design 12.2, 5.5], as the app gives them (GET
  // /state's dac.profiles, from dac.dsd.profiles): its highest level and its signal to noise in 20 kHz at 0 dB SA-CD
  const profileHint = () => {
    const list = dacState().profiles || [];
    const one = (p) => QA.termChoice('dac', 'profile', p.choice) + ': ' + (p.highestDbSacd === null || p.highestDbSacd === undefined ? 'highest level not measured' : 'highest ' + QA.dacNum(p.highestDbSacd, 'dB SA-CD', true))
      + ', ' + (p.snrDb === null || p.snrDb === undefined ? 'noise not measured' : QA.dacNum(p.snrDb, 'dB') + ' signal to noise in 20 kHz') + '.';
    const mine = list.find((p) => p.choice === S.dac.profile);
    return list.length ? [mine].concat(list.filter((p) => p !== mine)).filter(Boolean).map(one).join(' ') : 'No profile’s figures for this DSD rate.';
  };
  // What the person says of the DAC and the room: its input word length [AES17 3.7], the temperature [AES17 4.1] and
  // its emphasis setting [AES17 4.4], with the hints beside them [design 6.3]
  const inputBitsHint = () => {
    const d = S.dac, n = +d.inputBits;
    if (!(n > 0)) return 'Not entered: the word length the DAC check finds is used. AES17 dithers its signals at the DAC’s own input word length.';
    // a stated length over the stream's can't be carried: dithered at the stream's, and the results say so
    // [AES17 5.1.3; design errata E8] (app/dacsource.py _word, INPUT_WORD_OVER_WORDS)
    if (n > +d.bits) return 'AES17 dithers its signals at the DAC’s own word length, but ' + n + ' bits don’t fit in the ' + d.bits + '-bit stream: they are dithered at the stream’s ' + d.bits + ' bits, and the results state the departure.';
    return 'AES17 dithers its signals at the DAC’s own ' + n + ' bits' + (n !== +d.bits ? ', not at the ' + d.bits + ' bits played.' : '.');
  };
  // the filter, mode and firmware an earlier version kept in one field (dac.shows), where the three fields hold nothing
  const oneField = (d) => (String(d.shows || '').trim() ? `<div class="row one-field"><div class="hint typed">${esc('Typed before as one field: “' + String(d.shows) + '”')}</div>`
    + `<button type="button" class="linkish" data-act="dac-shows-clear" title="Empty the one field of earlier versions: the three above are what the DAC shows">Clear</button></div>` : '');
  const EMPHASIS_HINTS = { 'Not stated': 'Not entered: the results AES17 asks for at each de-emphasis setting are marked as departing from AES17.', 'No emphasis control': 'Recorded with every result.',
    'Off, as the maker recommends': 'The standard’s setting: as the maker recommends.', 'On, as the maker recommends': 'The standard’s setting: as the maker recommends.',
    'Off (supplementary)': 'Not the recommended setting: the results are labelled supplementary.', 'On (supplementary)': 'Not the recommended setting: the results are labelled supplementary.' };
  // The room's temperature, typed in °C or °F (the owner, 17 December 2026): the unit chosen for one entry; a value typed
  // in °F is read in °F, turned into °C to a tenth (main.js) and is °C from then on (dac.temperatureC): the box shows
  // the stored value in °C, never in °F, and goes back to °C after an entry
  QA.tempUnit = () => (QA.S.ui.tempUnit === 'F' ? 'F' : 'C');
  QA.fToC = (f) => Math.round((f - 32) * 5 / 9 * 10) / 10;
  const temperatureHint = () => {
    const t = +S.dac.temperatureC, F = QA.tempUnit() === 'F';
    const range = F ? 'AES17 measures at 23 ± 5 °C (64.4 to 82.4 °F)' : 'AES17 measures at 23 ± 5 °C';
    const now = F && t > 0 ? ' Saved now: ' + QA.sig(t) + ' °C.' : '';
    if (!(t > 0)) return [range + ' unless the maker says otherwise.' + (F ? ' Type 32.1 to 140 °F.' : ''), ''];
    // [AES17 4.1]: the maker may give other conditions, which then stand instead
    return t < 18 || t > 28 ? [QA.sig(t) + ' °C is outside AES17’s 23 ± 5 °C: a departure, unless the maker specifies other conditions (say so under DUT filter, mode and firmware).' + now, 'warn']
      : [QA.sig(t) + ' °C: within AES17’s 23 ± 5 °C' + (F ? ' (64.4 to 82.4 °F).' : '.') + now, ''];
  };
  const warmupHint = () => (+S.dac.warmupMin > 0 ? QA.sig(+S.dac.warmupMin) + ' min, as entered: the program does not time it. AES17 asks for the maker’s warm-up, or 5 minutes when none is given.'
    : 'AES17 asks for the maker’s warm-up, or 5 minutes when none is given.');
  // the room temperature's box with its unit choice at its right end (°C / °F): the same setting wherever it is drawn;
  // after an entry in °F, one line says what was done ("72 °F entered: 22.2 °C")
  const temperatureRow = () => {
    // (fix 2, item 5: "72 °F entered: 22.2 °C" goes whenever the stored temperature is changed by any other way)
    if (QA.S.ui.tempSaid && !(+S.dac.temperatureC === QA.S.ui.tempSaidC)) { delete QA.S.ui.tempSaid; delete QA.S.ui.tempSaidC; }
    const F = QA.tempUnit() === 'F', [h, hc] = temperatureHint();
    const said = QA.S.ui.tempSaid && !F ? QA.S.ui.tempSaid + '. ' : '';
    const pend = QA.S.ui.tempPending;                  // (the person's °F text, until the app has taken the write)
    const html = F ? R.inp('dac', 'temperatureC', 'Room temperature', '°F', 'dac_temperature', h, hc, false, () => (pend ? pend.raw : ''))
      : R.inp('dac', 'temperatureC', 'Room temperature', '°C', 'dac_temperature', said + h, hc);
    const pick = `<div class="segs temp-unit" role="group" aria-label="Room temperature typed in °C or °F" aria-describedby="${tie('h', 'dac', 'temperatureC')}">${['C', 'F'].map((u) => `<button type="button" data-act="temp-unit" data-u="${u}" role="radio" aria-checked="${QA.tempUnit() === u}" class="${QA.tempUnit() === u ? 'on' : ''}" title="Type the temperature in °${u}">°${u}</button>`).join('')}</div>`;
    // (°F typed is turned into °C on entry: the field says so, data-fahrenheit; the choice inside the field, at its end)
    return html.replace('<input data-set="dac.temperatureC"', '<input data-set="dac.temperatureC"' + (F ? ' data-fahrenheit="1"' + (/placeholder=/.test(html) ? '' : ' placeholder="type °F"') : ''))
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
              : R.sel('dac', 'emphasis', 'DUT de-emphasis', choicesOf('dac', 'emphasis'), 'dac_emphasis', EMPHASIS_HINTS[S.dac.emphasis] || '');
        return `<div class="cond-box" data-cond="${c.key}">${box}</div>`;
      }).join('');
    } finally { [page, S, cr, chg, idPre] = was; }
  };
  // The Low-level signals page: the offsets of the tone on an offset [design 10.2 X8] and the low tone's frequency
  // [design 10.2 X6], each shown
  // when the measurement chosen plays it (app/settings.py: the fields' `relevant`)
  const OFFSETS = [0.5, 0.25, 0.125];                                // lowlevel.offsetPlan's default: 1/2, 1/4 and 1/8 of full scale [design errata, "The tone on an offset"]
  const lowlevelRows = () => {
    // the full scale its last check measured, else the maker's stated figure (the DC is stated before it plays
    // [design errata, "The tone on an offset"])
    const L = S.lowlevel, rows = [], fs = lastFullScale() || (+S.dac.fullScaleV > 0 ? { v: +S.dac.fullScaleV, from: 'maker' } : null);
    const dc = (x) => (fs ? QA.si(x * fs.v * Math.SQRT2, 'V') : null);     // full scale's DC is a full-scale sine's peak [AES17 3.12.1]
    if (L.what === 'Tone on an offset' || L.what === 'All') {
      const one = L.offsetPlan === 'One offset', list = one ? [+L.offset] : OFFSETS;
      const volts = fs ? list.map(dc).join(', ') + ' DC at this DAC’s output, ' + (fs.from === 'maker' ? 'from the maker’s figure' : 'from its last check')
        : 'Volts follow once the DAC check has measured its gain, or with the maker’s full-scale figure on the DAC page';
      rows.push(R.seg('lowlevel', 'offsetPlan', 'DC offset mode', choicesOf('lowlevel', 'offsetPlan').map((v) => ({ v, label: v === 'One offset' ? v : '½, ¼ and ⅛ of full scale', tip: v })), 'lowlevel_offsets',
        one ? 'One offset, the one below.' : 'The tone on each of the three offsets in turn: ' + volts + '.'));
      if (one) rows.push(R.inp('lowlevel', 'offset', 'DC offset', 'of full scale', 'lowlevel_offsets', QA.sig(+L.offset) + ' of full scale, on both channels: ' + volts + '. The tone and the offset together stay within full scale.'));
    }
    if (L.what === 'Low-level tone' || L.what === 'All') {
      rows.push(R.seg('lowlevel', 'toneAt', 'Low-level tone frequency', choicesOf('lowlevel', 'toneAt').map((v) => ({ v, label: v === '1 kHz' ? v : 'Near 1 kHz (clear of mains and USB lines)', tip: v })), 'lowlevel_tone_at',
        L.toneAt === '1 kHz' ? 'At 1 kHz, as usual.' : 'A frequency near 1 kHz whose bins the mains and USB lines leave clear; the result says which.'));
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
    const rows = [R.seg('dac', 'format', 'Format', ['PCM', 'DSD'], 'dac_format', dsd ? (dev && !dev.dop ? dev.name + ' doesn’t take DSD by DoP.' : 'One-bit codes, carried by DoP in PCM frames.') : 'Integer codes at a sample rate and word length.', dsd && dev && !dev.dop ? 'warn' : '')];
    if (!dsd) {
      rows.push(R.sel('dac', 'rate', 'PCM sample rate', choicesOf('dac', 'rate').map((r) => ({ v: r, label: kHz(+r) + (offers(r) ? '' : ' (not offered by ' + dev.name + ')'), disabled: !offers(r) })), 'dac_rate',
        offers(d.rate) ? '' : dev.name + ' doesn’t list ' + kHz(+d.rate) + '.', offers(d.rate) ? '' : 'warn'),
      R.seg('dac', 'bits', 'Word length', choicesOf('dac', 'bits').map((b) => ({ v: b, label: b + ' bits' })), 'dac_bits', '32 bits is beyond what this route carries.'),
      R.inp('dac', 'inputBits', 'DUT input word length', 'bits', 'dac_input_bits', inputBitsHint()),
      R.seg('dac', 'dither', 'Dither', ['Triangular', 'Off'], 'dac_dither', d.dither === 'Off' ? 'Undithered codes: the quantiser’s error stays tied to the signal. Signals that need dither keep it.' : 'Triangular dither of 2 LSB peak to peak; signals defined by their codes play undithered whatever this says.'),
      R.sel('dac', 'zero', 'Digital zero', choicesOf('dac', 'zero'), 'dac_zero', { 'Dither alone (AES17)': 'Idle noise read on dither alone, as AES17 has it.', 'All-zero codes': 'Idle noise read on codes of zero: a DAC that mutes on zero shows it.', Both: 'Both kinds of zero, each read.' }[d.zero]));
    } else {
      const dop = (r) => +r / 16;                    // DoP carries 16 one-bit samples of a channel in each 24-bit PCM frame [DoP 1.1 §2]
      const dopOk = (r) => !dev || (!!dev.dop && (dev.rates || []).indexOf(dop(r)) >= 0);
      rows.push(R.sel('dac', 'dsdRate', 'DSD rate', choicesOf('dac', 'dsdRate').map((r) => ({ v: r, label: QA.dsdName(+r) + ' · ' + String(+(r / 1e6).toFixed(4)) + ' MHz' + (dopOk(r) ? '' : ' (not offered)'), disabled: !dopOk(r) })), 'dac_dsd_rate',
        'By DoP at ' + kHz(dop(d.dsdRate)) + ' PCM frames.'),
      R.seg('dac', 'transport', 'DSD transport', choicesOf('dac', 'transport'), 'dac_transport'),
      ...(page === 'dac' && d.source !== 'Test files' ? [] : [R.seg('dac', 'dsdFile', 'DSD file format', choicesOf('dac', 'dsdFile'), 'dac_dsd_file', d.source === 'Test files' ? (d.dsdFile === 'DSDIFF' ? 'DSDIFF (.dff) files.' : 'DSF (.dsf) files.') : 'For test files written for a player.')]),
      R.seg('dac', 'profile', 'DSD modulator', choicesOf('dac', 'profile'), 'dac_profile', profileHint()),
      R.seg('dac', 'modDither', 'Modulator dither', choicesOf('dac', 'modDither'), 'dac_profile'));
    }
    const lw = levelWords(+d.level);
    rows.push(R.inp('dac', 'seed', 'Random seed', '', 'dac_seed', 'The same seed makes the same codes: a run can be made again exactly.'));
    // (the DAC check page: what the check does not read, kept, folded under one line that says so: the level the other
    // pages play outside the AES17 set, and DSD's file kind off the test-file route)
    // (in the Sequence editor a step that runs with a DAC also shows its measurement's Generator level, in dBV: a screen
    // reader tells the two fields apart by the unit in this one's name; what is drawn is the same)
    const level0 = R.inp('dac', 'level', 'Generator level', 'dBFS', 'dac_level', lw[0], lw[1], lw[1] === 'bad');
    const level = cr ? level0.replace('aria-label="Generator level"', 'aria-label="Generator level, dBFS"') : level0;
    // (0.50.0) the three tones the Intermodulation set's Three-tone plays: a DAC run's setting, so it lives here, PCM only
    const THREE_SAID = { '9, 10.05 and 20 kHz': 'The default tones, Cordell’s in-band test (see the help); four low products lie on multiples of 50 Hz.',
      '8.6, 9.725 and 19.313 kHz': 'All three below 0.45 of 44.1 kHz; the low products clear of the multiples of 50 and 60 Hz.' };
    // (shown, not folded: the IMD page takes it from here)
    const three = dsd ? null : R.seg('dac', 'threeTones', 'Three-tone frequencies', choicesOf('dac', 'threeTones').map((v) => ({ v, label: v, tip: THREE_SAID[v] || v })), 'dac_three_tones',
      (THREE_SAID[d.threeTones] || '') + ' Played last on the IMD page, their peaks meeting at −1 dBFS.');
    const unread = page === 'dac' ? [level].concat(dsd && d.source !== 'Test files' ? [R.seg('dac', 'dsdFile', 'DSD file format', choicesOf('dac', 'dsdFile'), 'dac_dsd_file', 'For test files written for a player.')] : []) : [];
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
    const rows = [R.seg('dac', 'capture', 'Analyzer sample rate', capOpts, 'dac_capture', 'The analyzer captures at ' + kHz(+d.capture) + ': it reads to ' + kHz(reach) + '.'),
      R.inp('dac', 'acquisitionS', 'Acquisition length', 's', 'dac_read'),
      ...(d.source === 'Audio device' || (d.source === 'Test files' && d.format !== 'DSD' && d.player !== 'I play them') ? [R.inp('dac', 'settleS', 'Settling time', 's', 'dac_settle', +d.settleS > 0 ? (d.source === 'Test files' ? 'Each acquisition starts at least this long after its tone starts or the range changes; each file is longer to match.' : 'Each acquisition starts at least this long after a tone starts or the range changes.') : 'Off: an acquisition may start while the input still settles.')] : []),
      R.inp('dac', 'bandEdge', 'Upper band-edge frequency', 'Hz', 'dac_band_edge', 'AES17’s band ends at 20 kHz; at most ' + kHz(reach) + ' at this capture rate.')];
    if (withChecks) rows.push(R.seg('dac', 'checks', 'Signal path checks', choicesOf('dac', 'checks'), 'dac_checks', d.checks === 'All' ? 'Every check of the path: rate, level, word length, continuity and channels.' : 'The quick set: rate, level and continuity.'));
    return rows;
  };
  const analysisRows = () => [R.seg('dac', 'notchQ', 'Notch Q', choicesOf('dac', 'notchQ').map((q) => ({ v: q, label: String(q) })), 'dac_notch', 'The notch that takes the tone out for THD+N; AES17 asks for a Q between 1.2 and 3.'),
    R.inp('dac', 'gateExcessNs', 'Clock wander limit', 'ns', 'dac_gate', 'Wander past this: results show a dash, with the reason.'), R.inp('dac', 'gateMarginDb', 'Clock error margin', 'dB', 'dac_gate', 'A result this close to the error the wander adds: a dash.')];
  // The compact form a DAC-capable page shows: the format in a line, set on the DAC page
  const formatLine = (pg) => {
    const d = S.dac;
    return [R.txt('Format', QA.dacFormat(d), 'var(--text-2)', 'dac_format',
      (S.dac.format === 'DSD' && (pg === 'nmod' || pg === 'jtest') ? 'This page has no DSD form: choose PCM on the DAC page to run it.'
        : S.dac.format === 'DSD' && (pg === 'oob' || pg === 'lowlevel') ? 'A DSD run plays a set of its own here: it reads nothing from this page, its format and level from the DAC page.'
        // (0.50.0: Three-tone is made for PCM test files; the DSD set reads its two pairs by a procedure of its own)
        : S.dac.format === 'DSD' && pg === 'imd' ? 'A DSD run plays AES17’s two pairs alone, at −1 dB SA-CD; the other pairs, the multitone and Three-tone are PCM only. It takes its format from the DAC page and nothing from this page.'
        // (A5: one sentence form on every page: which of this page's settings a DAC run takes)
        : OWN_READS[pg] ? 'A DAC run takes ' + (typeof OWN_READS[pg] === 'function' ? OWN_READS[pg]() : OWN_READS[pg]) + ' from this page; everything else from the DAC page.' : 'A DAC run takes nothing from this page: its settings are the DAC page’s.')),
    `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Format and level on the DAC page', 'nav', 'data-page="dac" title="The DAC page: its format, level, capture and what you say of it"')}</div></div>`];
  };
  const signalPanel = (pg) => {
    const dig = QA.isDigital(S);
    // (no badge: the panel's own rows say a DAC is the source, D 0.39.0)
    return panel('Signal source', 'dac_source', sourceRows(pg).concat(dig && pg !== 'dac' ? formatLine(pg) : []), null);
  };
  // the DAC page: everything of the dac group
  const dacPanels = () => {
    const d = S.dac;
    const fsHint = +d.fullScaleV > 0 ? (() => { const fs = lastFullScale(); return QA.si(+d.fullScaleV, 'V') + ' RMS at full scale, as the maker gives it' + (fs ? '; the last check measured ' + QA.si(fs.v, 'V') + (fs.from === 'gain' ? '' : ' from L1 and L2') + '.' : '. The first witness for the level check.'); })()
      : 'Not entered: the level check rests on what it measures alone.';
    return [signalPanel('dac'),
      panel('Format', 'dac_format', formatRows()),
      panel('Acquisition', 'dac_capture', captureRows(true)),
      panel('Analysis', 'dac_notch', analysisRows()),
      panel('DUT specifications', 'dac_full_scale', [R.inp('dac', 'fullScaleV', 'Rated full-scale output', 'V', 'dac_full_scale', fsHint),
        R.seg('dac', 'output', 'DUT output configuration', choicesOf('dac', 'output'), 'dac_output'),
        R.sel('dac', 'control', 'DUT volume control', choicesOf('dac', 'control'), 'dac_control', d.control === 'No volume control' ? '' : 'Set to 0 dB for the session, and put back afterwards.'),
        R.sel('dac', 'emphasis', 'DUT de-emphasis', choicesOf('dac', 'emphasis'), 'dac_emphasis', EMPHASIS_HINTS[d.emphasis] || '')]),
      panel('DUT display', 'dac_answers', [R.inp('dac', 'shownRate', 'DUT sample rate', '', 'dac_answers', 'A second witness for the rate: what the DAC itself says it receives.'),
        R.seg('dac', 'shownFormat', 'DUT audio format', choicesOf('dac', 'shownFormat'), 'dac_answers'),
        R.inp('dac', 'shownFilter', 'DUT filter', '', 'dac_shows'), R.inp('dac', 'shownMode', 'DUT mode', '', 'dac_shows'),
        // (a project of an earlier version keeps its filter, mode and firmware in one field: shown under the three whenever
        // it holds text, as typed (never put through the window's figure rules), with Clear to empty it: the person's act)
        R.inp('dac', 'shownFirmware', 'DUT firmware', '', 'dac_shows', 'Recorded with every result.') + oneField(d),
        R.inp('dac', 'volume', 'DUT volume setting', '', 'dac_answers')]),
      panel('Test conditions', 'dac_power', [R.inp('dac', 'supply', 'DUT power supply', '', 'dac_power'), R.inp('dac', 'mainsV', 'Mains voltage', 'V', 'dac_power'),
        R.seg('dac', 'computer', 'Computer earthing', choicesOf('dac', 'computer'), 'dac_power'), R.inp('dac', 'warmupMin', 'Warm-up time', 'min', 'dac_warmup', warmupHint()),
        temperatureRow()]),
      panel('Sequence formats', 'dac_formats', [R.inp('dac', 'formats', 'Sequence formats', '', 'dac_formats', d.formats ? 'A sequence that repeats over formats runs once for each.' : 'Empty: the format above alone. For example 44.1k/16, 48k/24, DSD64.')])];
  };
  // the four other pages only a DAC plays: what each measures
  const WHAT_HINTS = {
    nmod: { 'Signal modulation (6.4.4)': 'Noise beside a tone at half the upper band-edge, against the tone’s level.', 'Low-level noise modulation (6.4.5)': 'The noise under a low tone, stepped down in level: how far it moves.', Both: 'Both: signal modulation, then low-level noise modulation.' },
    oob: { 'Out-of-band noise': 'Noise above the band, up to what the capture reads.', Images: 'Images of tones folded about the sample rate.', 'Filter response': 'The reconstruction filter’s pass band, edge and stop band.', 'One high tone': 'A high tone seen wide: its images and harmonics.', 'Peaks and headroom': 'Intersample peaks, and the headroom left over full scale.', 'Impulse and step': 'The filter’s impulse and step.', 'Compression against frequency': 'How far a full-scale tone falls short, frequency by frequency.', All: 'Every one of these, one after the other.' },
    lowlevel: { 'Low-level tone': 'A 1 kHz tone at −90.31 dBFS (±1 LSB at 16 bits), its waveform.', Staircase: 'The smallest steps of the codes, one at a time.', 'Tone on an offset': 'A low tone moved along the codes by an offset.', 'Idle tones': 'Tones the DAC makes by itself from very low signals.', Truncation: 'Whether the DAC keeps every bit it is given.', All: 'Every one of these, one after the other.' },
  };
  const whatPanel = (pg) => panel('Test', pg + '_what', [R.sel(pg, 'what', 'Test', choicesOf(pg, 'what').map((v) => ({ v, label: QA.choiceWord(v) })), pg + '_what', (WHAT_HINTS[pg] || {})[S[pg].what] || '')]);

  // -- the pages ------------------------------------------------------------------------------------------------------------
  const pages = {
    dac() { return dacPanels(); },
    nmod() { return [signalPanel('nmod'), whatPanel('nmod')]; },
    oob() { return [signalPanel('oob'), whatPanel('oob')]; },
    lowlevel() {
      const more = lowlevelRows();
      const w = S.lowlevel.what, title = w === 'All' ? ['Offsets and the tone', 'lowlevel_offsets'] : w === 'Low-level tone' ? ['Tone frequency', 'lowlevel_tone_at'] : ['Offsets', 'lowlevel_offsets'];
      return [signalPanel('lowlevel'), whatPanel('lowlevel')].concat(more.length ? [panel(title[0], title[1], more)] : []);
    },
    jtest() {
      // the word played is never longer than the stream's (app/dacsource.py _jtest_plans) [design 5.3, 10.2 X14]
      const asked = +S.jtest.bits, stream = +S.dac.bits, cut = S.dac.format !== 'DSD' && stream < asked;
      return [signalPanel('jtest'), panel('Test', 'jtest_bits', [R.seg('jtest', 'bits', 'Word length', choicesOf('jtest', 'bits').map((b) => ({ v: b, label: b + ' bits' })), 'jtest_bits',
        cut ? asked + ' bits asked on a ' + stream + '-bit stream: the ' + stream + '-bit form is played, an adaptation of the 24-bit test, noted with the result.'
          : asked === 24 ? 'The J-test as defined: 24 bits.' : 'Made at 16 bits: an adaptation of the 24-bit test, noted with the result.')])];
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
      const gen = [R.sel('thd', 'wave', 'Generator signal', [{ v: 'Sine', label: 'Sine' }, { v: 'Off: listen only', label: 'Off (listen only)' }], 'gen_signal',
        listen ? 'The outputs stay off: for a device making its own signal, such as a DAC playing a test file.' : 'One pure tone: level, THD, THD+N and SNR. Two tones, multitone and notched noise are under IMD; noise also drives Frequency response.')];
      if (!listen) {
        gen.push(R.inp('thd', 'freq', 'Generator frequency', 'Hz', 'gen_freq', (T.round === 'On' ? (Math.abs(fr - f) < 0.0005 ? 'Plays ' + f + ' Hz, already on a bin of the ' + QA.kpts(nfft) + ' FFT.' : 'Plays ' + fr.toFixed(fr < 100 ? 3 : 2) + ' Hz: ' + f + ' Hz moved to the nearest bin of the ' + QA.kpts(nfft) + ' FFT.') : 'Plays exactly ' + f + ' Hz.') + ' THD counts ' + hText(hTop) + '.', hTop < 2 ? 'warn' : ''),
          R.seg('thd', 'round', 'Round to FFT bin', ['On', 'Off'], 'gen_round', T.round === 'On' ? 'A whole number of cycles in the block: little leakage with most windows.' : 'Exactly as typed: the window has to hide the leakage, and Rectangular can’t.'),
          ...c.driveRows('thd'));
        if (!QA.drive('thd')) gen.push(R.inp('thd', 'level', 'Generator level', 'dBV', 'gen_level', lh[0], lh[1], lv > 0, (v) => m(v, 1)));
      }
      const dThd = QA.drive('thd');
      const fund = T.fund;
      const res = results;
      const f0 = res && res.tone ? res.tone.hz : null;
      const fundHint = fund === 'Generator' ? 'The tone the outputs play' + (f0 ? ', ' + QA.hz(f0) : '') + '.' : fund === 'Strongest peak' ? 'Whatever is largest in the band' + (res ? (res.noSignal ? ': nothing stood clear of the noise' : ': ' + QA.hz(res.fundamentalHz)) : '') + '.' : 'Uses ' + QA.hzShort(T.fundHz) + '.';
      const topHere = QA.harmTopOf(T.harm, bandTop, c.rate, f0 || fr), hHere = hText(topHere);
      const harmHint = (T.harm === 'Band' ? 'Every harmonic below the top of the band: ' + hHere + ' here.'
        : (topHere >= 2 ? hHere : 'To ' + T.harm + ' (here nothing: H2 is above ' + hStop + ')') + (T.harm === 'H5' ? ', as some datasheets do, wherever they fall.' : ', as far as the analyzer captures, whatever the band.')) + ' The noise under each harmonic is subtracted from it.';
      // a run whose input clipped gives no figure of the device's to quote (its THD+N and level are the analyzer's clipping)
      const unclipped = res && res.channels && res.overloaded !== true;
      const ex = unclipped ? res.channels.L.thdn : null;
      const lvL = unclipped ? res.channels.L.level : null;
      const ld = QA.loadOhms();
      const wHint = ld ? 'Watts into the ' + ld + ' Ω load named on the Project page; the graph in dBW.' : 'Watts need a load: name it on the Project page.';
      const unitsHint = { W: wHint, dBV: '0 dBV = 1 V RMS.', dBu: '0 dBu = 0.775 V RMS; dBu = dBV + 2.2.', V: 'Volts RMS; the graph stays in dBV.', dBr: '0 dBr = ' + (T.dbrRef === 'Typed' ? m(T.dbrVal, 1) + ' dBV, typed.' : 'the left level' + (lvL !== null ? ', ' + m(lvL, 3) + ' dBV.' : '.')) }[T.units];
      const xt = c.w.outs.length === 2 && !listen;
      return [
        panel('Generator', 'generator', gen.concat(listen ? [] : c.outRows(dThd ? NaN : lv))),
        c.inputPanel('thd', listen ? null : c.driveSig('thd', lv)),
        c.bandPanel('thd'),
        // (a DAC run reads its readings as the DAC page sets them, each a set length: its spectrum for display alone takes
        // this page's FFT size and window, so the rest of the panel is not shown there)
        panel('Analysis', 'analysis', digShown('thd', ['fft', 'win'], [R.sel('thd', 'fft', 'FFT size', c.fftOpts([1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576], QA.isDigital(S)), 'fft', QA.isDigital(S) ? c.dacFftHint(T.fft) : c.fftHint(T.fft)),
          ...(listen ? [R.seg('thd', 'fit', 'Resample to FFT bin', [{ v: 'Resample', label: 'On' }, { v: 'Window', label: 'Off' }], 'fit_resample', T.fit === 'Window' ? 'The record as it is, through the window below: for a signal that isn’t one steady tone.' : 'Resampled onto a bin, as the analyzer’s own tones are, then read through the window below.')] : []),
          c.winRow('thd', listen && T.fit !== 'Window' && T.win === 'Rectangle' ? 'No window at all: the inputs’ drift and hum then spread over the band. Hann leaks nothing of a tone on a bin.' : c.winHint(T.win), listen && T.fit !== 'Window' && T.win === 'Rectangle' ? 'warn' : ''),
          R.sel('thd', 'avg', 'Averages', c.avgOpts, 'avg', c.avgHint('thd')), c.liveRow('thd')]
          .concat(T.view === 'Spectrogram' ? [c.sgFrameRow('thd')] : [])
          .concat(T.avg > 1 ? [R.seg('thd', 'avgType', 'Averaging type', ['Power', 'Synchronous', 'Exponential'], 'avg', T.avgType === 'Power' ? 'Spectra averaged: works on any signal.' : T.avgType === 'Exponential' ? 'A running average: each new block counts 1/' + T.avg + ', older ones fade. Smooth in continuous mode.' : 'Blocks averaged in time, each shifted into line with the first: needs the analyzer’s own generator with Round to FFT bin On.')] : [],
            [R.sel('thd', 'fund', 'Fundamental', ['Generator', 'Strongest peak', 'Typed'], 'fund', fundHint)],
            fund === 'Typed' ? [R.inp('thd', 'fundHz', 'Fundamental frequency', 'Hz', 'fund')] : [],
            [R.inp('thd', 'hFrom', 'Harmonic group minimum order', '', 'harm_groups'), R.inp('thd', 'hTo', 'Harmonic group maximum order', '', 'harm_groups', 'The Even, odd and group card sums H' + T.hFrom + ' to H' + T.hTo + ' as its group.'),
          R.seg('thd', 'harm', 'Maximum harmonic order', [{ v: 'Band', label: 'All in band', tip: 'Every harmonic below the top of the band' }, { v: 'H5', label: 'H2 – H5' }, { v: 'H10', label: 'H2 – H10' }], 'harm', harmHint),
              R.seg('thd', 'thdUnit', 'Distortion unit', ['dB', '%'], 'thdunit', ex === null ? 'Valve gear and loudspeakers are usually quoted in percent, solid-state electronics in dB.' : T.thdUnit === '%' ? m(ex, 1) + ' dB shows as ' + QA.pct(ex) + '.' : QA.pct(ex) + ' shows as ' + m(ex, 1) + ' dB.'),
              R.seg('thd', 'xtalk', 'Crosstalk', ['On', 'Off'], 'thd_xtalk', !xt ? 'Measured when both channels play.' : T.xtalk === 'On' ? 'Two extra acquisitions, each output alone.' : 'Skipped: a little faster.'),
              R.seg('thd', 'snr', 'SNR method', [{ v: 'Spectrum', label: 'From the spectrum' }, { v: 'Measured', label: 'Generator off' }], 'snr_measured', T.snr === 'Measured' ? 'Two extra acquisitions per run: the generator off (noise, SNR, input noise) and the tone 60 dB down (dynamic range). Not in continuous mode.' : 'The tone against the noise beside it, in the same spectrum.')]))),
        // (a DAC run's tone is drawn in dBFS, one pane, no waveform: its markers and its frequency axis alone are read)
        panel('Display', 'display', digShown('thd', ['markers', 'fscale'], [R.seg('thd', 'units', 'Level unit', ['dBV', 'dBu', 'V', 'dBr', 'W'], 'units', unitsHint, T.units === 'W' && !ld ? 'warn' : ''),
          ...(T.view === 'Bands' ? [R.seg('thd', 'rta', 'Octave resolution', [{ v: '1', label: '1' }, { v: '3', label: '3' }, { v: '6', label: '6' }, { v: '12', label: '12' }], 'rta', T.rta === '1' ? 'Whole octaves.' : 'Each a 1/' + T.rta + ' octave wide.')] : [])]
          .concat(T.units === 'dBr' ? [R.seg('thd', 'dbrRef', 'dBr reference', [{ v: 'Left level', label: 'Measured IN L' }, { v: 'Typed', label: 'Typed' }], 'dbr')] : [],
            T.units === 'dBr' && T.dbrRef === 'Typed' ? [R.inp('thd', 'dbrVal', 'dBr reference level', 'dBV', 'dbr')] : [],
            [R.inp('thd', 'extGain', 'DUT gain (input-referred)', 'dB', 'extgain', T.extGain ? egHint('Level', T.extGain, ': at the device’s input.', T.units === 'dBr' && T.dbrRef !== 'Typed', T.units, 'thd') : 'Levels as the analyzer sees them.'),
              R.seg('thd', 'markers', 'Harmonic markers', ['On', 'Off'], 'markers', 'Click a marker on the spectrum for its details.'),
              ...c.scopeRows('thd'),
              ...(T.view === 'Spectrogram' ? c.sgRows('thd') : []),
              R.seg('thd', 'peak', 'Peak hold', ['Off', 'On'], 'peak_hold', T.peak === 'On' ? 'A thin line: the loudest each frequency reached in any one block; in continuous mode, since it started.' : 'Off: the average alone.')]))),
        panel('LTspice', 'lt_tran', [R.txt('Simulated harmonics', 'A transient from LTspice (its .raw file, or exported as text) read for its harmonics: ticks on the spectrum and a column in the harmonics table.', 'var(--text-2)', 'lt_tran'),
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
      const emphRow = (meas, g) => R.seg(meas, 'emph', 'Generator EQ', [{ v: 'None', label: 'Flat' }, { v: 'RIAA inv', label: 'Inverse RIAA' }], 'fr_emph',
        g.emph === 'RIAA inv' ? 'As a cartridge sends it, for a phono stage: 19 dB less at 20 Hz, 20 dB more at 20 kHz than the level set, which is the level at 1 kHz.' : 'The same level at every frequency.');
      const gen = [R.seg('fr', 'method', 'Method', [{ v: 'Chirp', label: 'Log sweep' }, { v: 'Stepped', label: 'Stepped sine' }, { v: 'Noise', label: 'Noise' }], 'fr_method',
        stepped ? np + ' steady tones, about ' + QA.secs(QA.stepTime(np, 32768, F.dwell)) + ': each also reads THD and THD+N, and slow devices get time to settle.'
          : noise ? 'Random noise for ' + QA.secs(nLen / c.rate) + ', averaged against what was played: gain, phase and coherence. Its peaks reach a sine’s at the level set; its RMS is about 10 dB lower (periodic noise is held to a 10 dB crest, so its noises share one RMS), and the result reports it.'
            : 'One sweep through the band in ' + QA.secs(F.len / c.rate) + ': gain and phase at every frequency.'),
        R.inp('fr', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('fr', 'stop', 'Stop frequency', 'Hz', 'fr_range'), ...c.driveRows('fr')];
      const dFr = QA.drive('fr');
      if (!dFr) gen.push(R.inp('fr', 'level', 'Generator level', 'dBV', 'gen_level', lh[0], lh[1], lv > 0, (v) => m(v, 1)));
      if (!noise) gen.push(emphRow('fr', F));
      if (stepped) gen.push(R.sel('fr', 'ppo', 'Sweep points', ptsOpts, 'points', np + ' tones from ' + QA.hzShort(F.start) + ' to ' + QA.hzShort(F.stop) + '.'), c.dwellRow('fr'));
      else if (noise) gen.push(R.seg('fr', 'noise', 'Noise colour', ['Pink', 'White'], 'fr_noise', F.noise === 'Pink' ? 'Equal energy per octave, like music: the bass well covered.' : 'Equal energy per hertz: the treble well covered, the bass thin.'),
        R.sel('fr', 'nfft', 'FFT size', [4096, 8192, 16384, 32768, 65536].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + m(c.rate / n, 1) + ' Hz steps' })), 'fr_noise', 'Finer steps follow the bass; ' + m(c.rate / F.nfft, 1) + ' Hz here.'),
        R.seg('fr', 'periodic', 'Noise type', ['Periodic', 'Random'], 'fr_noise', per ? 'A new block of noise for each average, played twice and read the second time whole, with no window: exact at every bin, and hum averages out.' : 'Never repeats: read in windowed blocks overlapping by half; its coherence also shows distortion.'),
        R.sel('fr', 'navg', 'Averages', [4, 8, 16, 32, 64, 128].map((n) => ({ v: n, label: String(n) })), 'fr_noise', (per ? 'Noises, each played twice: ' : 'Blocks overlapping by half: ') + QA.secs(nLen / c.rate) + ' of noise. More: steadier, and coherence that means more.'));
      else gen.push(R.sel('fr', 'sweeps', 'Sweep averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: v === 1 ? '1: no averaging' : String(v) })), 'fr_sweeps', F.sweeps > 1 ? 'Noise falls ' + m(10 * Math.log10(F.sweeps), 0) + ' dB; the sweeps are compared too: the Coherence view.' : 'One sweep. More lower the noise and give the coherence.'),
        R.sel('fr', 'len', 'Sweep length', lenOpts, 'fr_len', 'Longer: less noise and finer bass detail.'),
        R.sel('fr', 'fade', 'Sweep fade', [{ v: 0, label: 'None' }, { v: 1, label: '1 ms' }, { v: 5, label: '5 ms' }, { v: 10, label: '10 ms' }], 'fr_fade', F.fade ? 'Fades in and out over ' + F.fade + ' ms.' : 'Starts and stops abruptly: some energy splashes across the band.'));
      return [
        panel('Generator', 'generator', gen.concat(c.outRows(dFr ? NaN : lv))),
        c.inputPanel('fr', c.driveSig('fr', lv)),
        panel('Analysis', 'analysis', [R.seg('fr', 'ref', 'Reference signal', ['Generator', 'Right input'], 'fr_ref', rel ? 'L over R: whatever feeds the device cancels.' : 'Each input against the generator, the analyzer’s own delay removed.'),
          R.seg('fr', 'loop', 'Loop gain', ['Off', 'On'], 'fr_loop', F.loop === 'On' ? (rel ? 'L over R is the loop gain, from an injection: margins, Nyquist and Nichols.' : 'Each input’s response is a broken loop’s gain: margins, Nyquist and Nichols.') : 'On when the response is a feedback loop’s gain, for its stability margins.'),
          R.seg('fr', 'bwRef', 'Bandwidth reference', [{ v: 'Passband median', label: 'Passband median' }, { v: '1 kHz', label: QA.hzShort(+F.normHz || 1000) }], 'fr_corners', F.bwRef === '1 kHz' ? 'The −3 dB and ±1 dB points against the gain at ' + QA.hzShort(+F.normHz || 1000) + ', the reference frequency.' : 'Against the median gain from ' + QA.hzShort((+F.normHz || 1000) / Math.sqrt(10)) + ' to ' + QA.hzShort((+F.normHz || 1000) * Math.sqrt(10)) + ', a decade about the reference frequency: right for an amplifier whose transformer peaks above the band.'),
          ...(() => {
            const fc = S.frCorrection || {}, cal = fc.cal, cv = fc.curve;
            return [R.seg('fr', 'cal', 'Path calibration', ['Off', 'On'], 'fr_cal', cal ? 'Stored from ' + cal.runId + ', ' + (cal.created || '').slice(0, 16).replace('T', ' ') + ' at ' + (cal.rate / 1000) + ' kHz' + (F.cal === 'On' ? ': taken out of every response.' : '.') : F.cal === 'On' ? 'Nothing stored yet: measure the path without the device, then store that run.' : 'A stored response of the path alone, taken out of every measurement.', F.cal === 'On' && !cal ? 'warn' : ''),
              `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Store this run as the calibration', 'fr-cal-store', 'title="The response shown becomes what later measurements are read against"' + (QA.S.server.current && QA.S.server.current.fr ? '' : ' disabled'))}${cal ? R.button('Forget it', 'fr-cal-clear') : ''}</div></div>`,
              R.seg('fr', 'target', 'Target curve', [{ v: 'Flat', label: 'Flat' }, { v: 'RIAA', label: 'The RIAA curve' }, { v: 'RIAA + IEC 7950 µs', label: 'RIAA + IEC 7950 µs' }], 'fr_target', F.target === 'RIAA' ? 'A phono stage: the RIAA playback curve is taken out, and what is left is how far the stage is from it.' : String(F.target || '').indexOf('RIAA + IEC') === 0 ? 'A phono stage built to the IEC amendment: the RIAA curve with its 20 Hz replay pole is taken out, and what is left is how far the stage is from it.' : 'The response as it is.'),
              R.seg('fr', 'corr', 'Correction curve', ['Off', 'On'], 'fr_curve', cv ? cv.name + ': ' + cv.points.length + ' points, ' + QA.hzShort(cv.points[0][0]) + ' to ' + QA.hzShort(cv.points[cv.points.length - 1][0]) + (cv.points[0].length > 2 ? ', with phase' : '') + (F.corr === 'On' ? ': taken out of every response.' : '.') : F.corr === 'On' ? 'No curve yet: import one.' : 'The known response of a probe, pad or anti-RIAA network, from a file.', F.corr === 'On' && !cv ? 'warn' : ''),
              ...(F.corr === 'On' ? [R.seg('fr', 'corrOn', 'Correction channels', ['Both inputs', 'IN L', 'IN R'], 'fr_curve', F.corrOn === 'IN L' || F.corrOn === 'IN R' ? 'Taken out of ' + F.corrOn + ' alone: the input whose path holds the probe or pad.' : rel ? 'On both inputs it cancels in L over R: choose the input whose path it belongs to.' : 'Taken out of both inputs.', rel && F.corrOn !== 'IN L' && F.corrOn !== 'IN R' ? 'warn' : '')] : []),
              `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button(cv ? 'Another curve' : 'Import a correction curve', 'fr-curve-import', 'title="A text file: frequency in Hz, gain in dB, and optionally phase in degrees"')}${cv ? R.button('Remove the curve', 'fr-curve-clear') : ''}</div></div>`];
          })(),
          ...(F.view === 'Spectrogram' && F.method === 'Chirp' ? [c.sgFrameRow('fr')] : []),
          R.sel('fr', 'smooth', 'Smoothing', [{ v: 'None', label: 'None' }, { v: '48', label: '1/48 octave' }, { v: '24', label: '1/24 octave' }, { v: '12', label: '1/12 octave' }, { v: '6', label: '1/6 octave' }, { v: '3', label: '1/3 octave' }], 'smooth',
            stepped ? 'The stepped method measures single tones: no smoothing.' : { None: 'The finest: 1/96 octave.', '48': 'Very fine: narrow notches show.', '24': 'Keeps detail like a crossover notch.', '12': 'A little smoother.', '6': 'Smooth.', '3': 'The usual for speakers and rooms.' }[F.smooth])]),
        panel('LTspice', 'ltspice', [R.txt('Simulated response', 'An AC analysis from LTspice (its .raw file, or exported as text), drawn dashed over the gain and phase: the design beside the build.', 'var(--text-2)', 'ltspice'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Import from LTspice', 'lt-import', 'title="The simulation’s .raw file, or File, Export data as text, with the AC analysis plot open"')}</div></div>`]
          .concat((QA.S.server.references || []).filter((r) => r.kind !== 'tran').map((r) => `<div class="row"><div class="trow2"><label class="rl" style="display: flex; gap: 6px; align-items: center"><input type="checkbox" data-act="lt-toggle" data-id="${esc(r.id)}" ${r.shown ? 'checked' : ''}> <b>${esc(r.name)}</b></label><small class="muted grow">${esc(r.traces.map((t) => t.name + (t.step ? ' ' + t.step : '')).slice(0, 4).join(', ') + (r.traces.length > 4 ? '…' : ''))}</small><button type="button" class="tool" data-act="lt-delete" data-id="${esc(r.id)}" aria-label="Delete ${esc(r.name)}" title="Delete it">✕</button></div></div>`))),
        panel('Display', 'display', [R.seg('fr', 'view', 'Graph', ['Gain', 'Phase', 'Bode', 'Group delay', 'Phase delay', 'Impulse', 'Step', 'Harmonics', 'Spectrogram', 'Nyquist', 'Nichols'].concat(noise || (F.method === 'Chirp' && F.sweeps > 1) ? ['Coherence'] : []), 'fr_view', { Coherence: 'How much of each band’s output the noise explains: 1 is all of it.', Bode: F.loop === 'On' ? 'The loop gain and its phase on one graph, the margins marked.' : 'Gain and phase on one graph: gain solid against the left scale, phase dashed against the right.', Nyquist: F.loop === 'On' ? 'The loop gain in the complex plane: how near it passes −1.' : 'The response in the complex plane: gain as distance, phase as angle.', Nichols: F.loop === 'On' ? 'The loop gain’s dB against its phase: how near it passes ±180°, 0 dB.' : 'Gain in dB against phase.', Gain: F.loop === 'On' ? 'The loop gain in dB: where it crosses 0 are the margins.' : 'How much of each frequency comes through.', Phase: F.loop === 'On' ? 'The loop gain’s phase: at ±180° feedback turns positive.' : 'How far each frequency is shifted.', 'Group delay': 'How late each frequency arrives, from the phase slope.', 'Phase delay': 'How late each frequency’s own cycle is: −phase over frequency.', Impulse: 'The response to a click, from the log sweep: ringing shows as a tail.', Step: 'The response to a step, from the log sweep: overshoot and ringing, as a square wave’s edge.', Harmonics: 'H2 to H5 and THD at every frequency, from the same sweep: seconds, where a stepped sweep takes minutes.', Spectrogram: 'The sweep in time: a rising line, its harmonics above it.' }[F.view] + (F.method !== 'Chirp' && ['Impulse', 'Step', 'Harmonics', 'Spectrogram'].indexOf(F.view) >= 0 ? ' It needs the log sweep.' : ''), F.method !== 'Chirp' && ['Impulse', 'Step', 'Harmonics', 'Spectrogram'].indexOf(F.view) >= 0 ? 'warn' : '', 'repeat(3, minmax(0, 1fr))')]
          .concat(F.view === 'Spectrogram' ? c.sgRows('fr') : [])
          .concat((F.loop === 'On' && ['Gain', 'Phase', 'Bode'].indexOf(F.view) >= 0) || F.view === 'Nyquist' || F.view === 'Nichols' ? [] : F.view === 'Gain' || F.view === 'Bode' ? [R.seg('fr', 'norm', 'Gain normalisation', [{ v: '1 kHz', label: 'Relative' }, { v: 'Absolute', label: 'Absolute' }], 'fr_norm', F.norm === '1 kHz' ? 'Each channel against its own gain at ' + QA.hzShort(F.normHz) + ': reads flatness.' : 'Against the generator: reads the device’s gain.'),
              R.inp('fr', 'normHz', 'Reference frequency', 'Hz', 'fr_norm', 'Flatness and the limit are read against the gain here.'),
              R.inp('fr', 'marks', 'Spot frequencies', 'Hz', 'fr_marks', QA.parseList(F.marks) ? 'Gain and phase at each of these, in All results.' : 'Something in the list isn’t a number.', QA.parseList(F.marks) ? '' : 'bad', !QA.parseList(F.marks))]
            : [R.seg('fr', 'delay', 'Analyzer delay', ['Removed', 'Included'], 'fr_delay', rel ? 'Both inputs share it, so it cancels in L over R.' : F.delay === 'Removed' ? 'The analyzer’s own fixed delay is taken out: only the device shows.' : 'The analyzer’s own delay stays in: for a device’s own latency.')]))];
    },
    noise(c) {
      const N = S.noise;
      return [
        panel('Generator', 'noise_gen', [R.txt('Generator', 'Generator off', 'var(--text)', 'noise_gen', 'It listens to what the device puts out on its own.'),
          // what the device's input sees, kept with the run and printed with the result: a noise figure means little without it
          R.sel('noise', 'input', 'Input termination', ['Not stated', 'Shorted', 'Terminated', 'Generator, silent'], 'noise_input',
            { 'Not stated': 'Say how the device’s input is terminated, and the result says so. A noise reading means little without it.', Shorted: 'A short across the input (a shorting plug): the usual for a spec sheet.',
              Terminated: 'A resistor across the input: the source resistance it is used with (a cartridge’s, 600 Ω for a balanced line).', 'Generator, silent': 'Left on the analyzer’s outputs, playing nothing: 100 Ω a leg.' }[N.input]),
          ...(N.input === 'Terminated' ? [R.inp('noise', 'inputOhms', 'Source impedance', 'Ω', 'noise_input')] : [])], ['Off']),
        c.inputPanel('noise', null, true),
        c.bandPanel('noise'),
        panel('Analysis', 'analysis', digShown('noise', ['mains'], [R.sel('noise', 'fft', 'FFT size', c.fftOpts([1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576]), 'fft', c.fftHint(N.fft)),
          c.winRow('noise', 'For noise the window hardly matters; hum lines read best with Hann or flat top.'),
          R.sel('noise', 'avg', 'Averages', c.avgOpts.concat([200, 500, 1000].map((v) => ({ v, label: v + ' (spectrogram)', disabled: v * N.fft > 8388608 }))), 'avg', c.avgHint('noise') + (N.avg >= 4 ? ' The spectrogram shows each block: ' + QA.secs(N.avg * N.fft / c.rate) + ' in all.' : '')),
          ...(N.avg > 1 ? [R.seg('noise', 'avgType', 'Averaging type', ['Power', 'Exponential', 'Cross-correlation'], 'avg', N.avgType === 'Cross-correlation' ? c.xcorrHint(N.avg) + ' Each run stops for the splitter first; put the inputs back for an ordinary run.' : N.avgType === 'Exponential' ? 'A running average: each new block counts 1/' + N.avg + ', older ones fade.' : 'Every block counts the same.')] : []), c.liveRow('noise'),
          R.seg('noise', 'detector', 'Detector', ['RMS', 'Quasi-peak', 'Average'], 'detector', { RMS: 'The power in the band: what every other result here is.', 'Quasi-peak': 'As ITU-R 468 reads noise: its peaks count, as the ear finds clicks and crackle. Use it with the 468 weighting; it needs a record of 2 s or more.', Average: 'The rectified mean, as CCIR-ARM (Dolby) asks for: about 1 dB under the RMS on hiss.' }[N.detector]),
          ...(N.detector === 'Quasi-peak' ? [R.seg('noise', 'qpRead', 'Quasi-peak statistic', ['Mean', 'Highest'], 'detector', N.qpRead === 'Highest' ? 'The most the meter reached over the record, as some instruments report it: higher, the longer the record.' : 'The meter’s average reading, where a needle settles on steady noise.')] : []),
          R.seg('noise', 'mains', 'Mains frequency', [{ v: 50, label: '50 Hz' }, { v: 60, label: '60 Hz' }], 'mains', QA.isDigital(S) ? 'A DAC run reads the first five multiples: ' + [1, 2, 3, 4, 5].map((k) => k * N.mains).join(', ') + ' Hz.' : 'The hum card counts the multiples of ' + N.mains + ' Hz, up to 3 kHz, that stand clear of the noise.'),
          R.seg('noise', 'floors', 'Analyzer noise floor by range', ['On', 'Off', 'Every range'], 'floors', N.floors === 'On' ? 'Two short extra acquisitions, on +6 and +42 dBV.' : N.floors === 'Every range' ? 'Eight short extra acquisitions, one on each input range.' : 'No other input range is read.')])),
        panel('Display', 'display', ([R.seg('noise', 'units', 'Level unit', ['dBV', 'dBu', 'V', 'W'], 'units', { dBV: '0 dBV = 1 V RMS.', dBu: '0 dBu = 0.775 V RMS.', V: 'Microvolts for noise this small; the graph stays in dBV.', W: QA.loadOhms() ? 'The noise’s power into the ' + QA.loadOhms() + ' Ω load; the graph in dBW.' : 'Watts need a load: name it on the Project page.' }[N.units], N.units === 'W' && !QA.loadOhms() ? 'warn' : ''),
          ...(N.view === 'Bands' ? [R.seg('noise', 'rta', 'Octave resolution', [{ v: '1', label: '1' }, { v: '3', label: '3' }, { v: '6', label: '6' }, { v: '12', label: '12' }], 'rta', N.rta === '1' ? 'Whole octaves.' : 'Each a 1/' + N.rta + ' octave wide.')] : []),
          R.seg('noise', 'fscale', 'Frequency scale', ['Log', 'Linear'], 'fscale', N.fscale === 'Linear' ? 'Each hertz the same width: mains multiples like a comb.' : 'Each octave the same width, as hearing has it.'),
          R.sel('noise', 'panes', 'Second graph pane', ['None', 'Spectrum', 'Bands', 'Waveform', 'Hum', 'Spectrogram'].filter((v) => v !== N.view), 'panes', 'Another view of the same run, under the graph.'),
          R.inp('noise', 'extGain', 'DUT gain (input-referred)', 'dB', 'extgain', N.extGain ? egHint('Noise', N.extGain, ': the device’s equivalent input noise.', false, N.units, 'noise') : 'Noise as the analyzer sees it.'),
          R.inp('noise', 'snrRef', 'SNR reference level', 'dBV', 'snrref', 'SNR is ' + QA.fig.level(N.snrRef, 1) + ' dBV minus the noise.', '', false, (v) => m(v, 1)),
          R.seg('noise', 'density', 'Spectral density', ['Off', 'On'], 'noise_density', N.density === 'On' ? 'dBV/√Hz, each column’s power mean: the noise floor reads the same whatever the FFT size; tones don’t.' : 'dBV per bin, as for tones: the floor falls 3 dB each time the FFT size doubles.'),
          R.seg('noise', 'peak', 'Peak hold', ['Off', 'On'], 'peak_hold', N.peak === 'On' ? 'A thin line: the loudest each frequency reached in any one block; in continuous mode, since it started. Catches a crackle the average hides.' : 'Off: the average alone.')]
          .concat(N.view === 'Spectrogram' || N.panes === 'Spectrogram' ? c.sgRows('noise') : [])))];
    },
    zout(c) {
      const Z = S.zout, R1 = QA.loadOhms(), R2 = +Z.load2, dut = S.session.dut === 'device';
      const zg = { start: Z.start, stop: Z.stop, pts: Z.pts, spacing: 'Log' };
      const np = QA.stepPoints(zg, 'tvf').length, d = QA.drive('zout');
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
      const p2hint = larger ? 'At least ' + QA.wParts(p2).join(' ') + ' into it at this drive, more with the output’s own impedance (up to '
        + QA.wParts(p2 * (R2 / R1) * (R2 / R1)).join(' ') + '): the run stops if it passes the rating Saved loads gives it.'
        : 'About ' + QA.wParts(p2).join(' ') + ' into it at this drive: rate it for twice that.';
      const loads = [R.txt('First load', dut ? ld(R1) : 'Name the device first', dut ? 'var(--text)' : 'var(--danger)', 'zout_loads', 'Set on the Project page, with the device: the hookup check confirms it.'),
        R.inp('zout', 'load2', 'Second load', 'Ω', 'zout_loads', R2 === R1 ? 'The same as the first: it must differ.' : (R2 > 0 ? 'After the first pass, ' + (R1 > 0 ? 'replace the first load with it' : 'connect it') + ', on its own wires. ' + (isFinite(p2) ? p2hint : 'Rate it for the power the drive puts into it.') : 'No load: the analyzer’s input only.') + (R1 > 0 && R2 > 0 && R2 < R1 ? ' A smaller load takes more power at the same drive.' : ''), R2 === R1 ? 'bad' : 'whole', R2 === R1, (v) => (v > 0 ? String(v) : '0')),
        R.seg('zout', 'openOk', 'Open-circuit measurement', [{ v: false, label: 'Off' }, { v: true, label: 'On (line stages only)' }], 'zout_open',
          Z.openOk ? 'Allowed: never with a valve amplifier’s output transformer, which can flash over unloaded.' : 'A load on both passes: the safe choice for amplifiers.', Z.openOk ? 'warn' : (open ? 'bad' : ''))];
      const sweep = [R.inp('zout', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('zout', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
        R.sel('zout', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', np + ' tones in each pass.'),
        ...c.driveRows('zout')].concat(d ? [] : [R.inp('zout', 'level', 'Generator level', 'dBV', 'gen_level', lh[0], lh[1], lv > 0, (v) => m(v, 1))]);
      const input = Z.side === 'Input', bal = c.w.out === 'balanced';
      const what = R.seg('zout', 'side', 'Impedance measured', [{ v: 'Output', label: 'DUT output' }, { v: 'Input', label: 'DUT input' }], 'zin', input ? 'From a known resistor put in series with the generator, read at the device’s output.' : 'From the change in level between two loads.');
      const series = [what, R.inp('zout', 'rs', 'Series resistance (per leg)', 'Ω', 'zin', 'Near the impedance expected, so the output falls by about half. ' + (bal ? 'Balanced: one in each leg, ' + 2 * Z.rs + ' Ω in all.' : 'One in the signal conductor of each channel.')),
        R.txt('Procedure', 'One pass direct, then the app waits, outputs off, while you put the resistors in; then the same pass again', 'var(--text-2)', 'zin')];
      // (the loudspeaker as the run on show worked it out, or not: a curve chosen or replaced since, the run shown as
      // measured, is used from "Analyse again now" or the next run, never said to be the run's)
      const spkSaid = () => {
        const zr = (QA.resultsOn('zout') || {}).results, ch = ((QA.S.server.changes || {}).zout) || {};
        const moved = ch.extras || (ch.applied || []).concat(ch.run || []).some((x) => x.group === 'zout' && x.key === 'spk');
        if (!zr) return 'Worked out from the next run.';
        return zr.speaker && !moved ? 'Worked out from this run: see Loaded response on the graph.'
          : 'Not in this run, shown as measured: Recalculate works it out, or the next run.';
      };
      return [
        input ? panel('Series resistor', 'zin', series, [QA.ohms(Z.rs), 'var(--accent-weak)', 'var(--accent)'])
          : panel('Loads', 'zout_loads', [what].concat(loads), [ld(R1).split(' (')[0] + ' → ' + ld(R2).split(' (')[0], 'var(--accent-weak)', 'var(--accent)']),
        panel('Sweep', 'zout', sweep.concat(c.outRows(d ? NaN : lv)), ['≈ ' + QA.secs(QA.estimate('zout'))]),
        panel('Each step', 'stepped', [c.rangeRow('zout', sig), c.dwellRow('zout'),
          R.sel('zout', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(Z.fft)),
          R.txt('Both passes', 'The same level, on the same input range: only the load changes', 'var(--text-2)', 'zout')]),
        panel('Results', 'zout_show', [R.inp('zout', 'nominal', 'Nominal load impedance', 'Ω', 'zout_df', 'Damping factor = ' + Z.nominal + ' Ω ÷ the output impedance: the speaker it drives.'),
          R.seg('zout', 'rin', 'Analyzer input impedance', [{ v: 100000, label: '100 kΩ' }, { v: 200000, label: '200 kΩ' }], 'zout_rin',
            +Z.rin === 100000 ? 'A single-ended output (one side grounded): IN+ alone loads it. Most valve gear.' + (c.w.in === 'balanced' ? ' Signal path has balanced inputs: choose 200 kΩ if the output drives both IN+ and IN−.' : '') : 'A floating or balanced output across IN+ and IN−.'),
          R.sel('zout', 'spk', 'Loudspeaker load model', [{ v: 'Off', label: 'Off' }, { v: 'Simulated 8 Ω', label: 'Simulated 8 Ω two-way' }, { v: 'Simulated 4 Ω', label: 'Simulated 4 Ω two-way' }, { v: 'Imported', label: S.speaker ? 'Imported: ' + S.speaker.name : 'Imported' }], 'zout_spk',
            Z.spk === 'Off' ? 'From the impedance measured, what this output would do into a loudspeaker’s swinging impedance.' : Z.spk === 'Imported' && !S.speaker ? 'None imported yet: a ZMA text file, or an Impedance run of this project.' : spkSaid(), Z.spk === 'Imported' && !S.speaker ? 'bad' : ''),
          `<div class="row"><div class="row-label"><span>Loudspeaker impedance</span>${QA.infoBtn('zout_spk', QA.topicHover('zout_spk') || 'About your loudspeaker')}</div><div style="display: flex; gap: 6px; flex-wrap: wrap"><button type="button" class="tool" data-act="speaker-import" title="A text file: frequency, ohms, degrees on each line (ZMA)">Import a file</button><button type="button" class="tool" data-act="speaker-run" ${QA.S.server.current.imp ? '' : 'disabled'} title="${QA.S.server.current.imp ? 'Take the Impedance page’s run, ' + QA.S.server.current.imp + ', as the loudspeaker' : 'Run Impedance on the loudspeaker first, with the impedance jig'}">Use a run of the Impedance page</button>${S.speaker ? '<button type="button" class="tool" data-act="speaker-remove">Remove</button>' : ''}</div></div>`,
          R.sel('zout', 'show', 'Graph', Z.side === 'Input' ? ['Impedance', 'Phase', 'R and X'] : ['Impedance', 'Damping factor', 'Phase', 'R and X', 'Into a loudspeaker'], 'zout_show',
            { 'Into a loudspeaker': 'The response this output gives into the loudspeaker chosen above, against 1 kHz.', Impedance: '|Z| in ohms, log scale.', 'Damping factor': 'The nominal load over |Z|, log scale.', Phase: 'Z’s phase: positive is inductive, the output transformer’s leakage.', 'R and X': 'Resistance solid, reactance dashed.' }[Z.show])]),
      ];
    },
    imp(c) {
      const I = S.imp, jig = S.session.dut === 'jig', ub = c.w.out === 'unbalanced' && c.w.balIn === false;
      const lh = c.levelHint(I.level);
      return [
        panel('Impedance jig', 'imp', [R.txt('Jig series resistance', jig ? S.session.rs + ' Ω' : 'Choose Test configuration: Impedance jig on the Project page', jig ? 'var(--text)' : 'var(--danger)', 'imp_rs'),
          R.txt('DUT name', jig ? (S.session.device || 'not named') : '— (no jig chosen)', 'var(--text-2)', 'imp'),
          R.seg('path', 'mode', 'Signal path configuration', c.modeOpts, 'wiring', ub ? 'Unbalanced: as the jig needs.' : 'The jig is wired unbalanced at both ends: choose Unbalanced.', ub ? '' : 'bad'),
          R.txt('Jig wiring', 'OUT L+ → resistor → node → part → ground. IN L+ at OUT L+, IN R+ at the node; IN L− and IN R− to ground', 'var(--text-2)', 'imp')], [jig ? 'Jig ' + S.session.rs + ' Ω' : 'No jig', jig ? 'var(--accent-weak)' : 'var(--danger-weak)', jig ? 'var(--accent)' : 'var(--danger)']),
        panel('Sweep', 'fr_method', [R.inp('imp', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('imp', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
          R.inp('imp', 'level', 'Generator level', 'dBV', 'gen_level', c.quiet('imp', (jig ? lh[0].replace(' RMS at the device', ' RMS at OUT L, before the series resistor') : lh[0]) + (jig && S.session.rs > 0 && isFinite(I.level) ? ' At most ' + QA.si(Math.pow(10, I.level / 20) / S.session.rs, 'A') + ' through the part, the current when the part is a short.' : '')), lh[1], I.level > 0, (v) => m(v, 1)),
          R.sel('imp', 'len', 'Sweep length', [65536, 131072, 262144, 524288, 1048576].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + QA.secs(n / c.rate) })), 'fr_len', 'Longer: less noise.')]),
        c.inputPanel('imp', I.level),
        panel('Display', 'display', [R.seg('imp', 'view', 'Graph', ['Impedance', 'Phase', 'R and X'], 'imp_view', { Impedance: '|Z| in ohms, log scale.', Phase: 'Positive: inductive. Negative: capacitive.', 'R and X': 'Resistance solid, reactance dashed.' }[I.view]),
          R.sel('imp', 'smooth', 'Smoothing', [{ v: 'None', label: 'None' }, { v: '48', label: '1/48 octave' }, { v: '24', label: '1/24 octave' }, { v: '12', label: '1/12 octave' }, { v: '6', label: '1/6 octave' }, { v: '3', label: '1/3 octave' }], 'smooth', ''),
          R.seg('imp', 'rin', 'Analyzer input impedance', [{ v: 100000, label: '100 kΩ' }, { v: 200000, label: '200 kΩ' }], 'zout_rin', 'The input impedance chosen is taken off the result.')]),
      ];
    },
    gen(c) {
      const G = S.gen, k = G.signal, tonal = ['White noise', 'Pink noise', 'File'].indexOf(k) < 0, lh = c.levelHint(G.level, true);
      const sig = [R.sel('gen', 'signal', 'Waveform', ['Sine', 'Square', 'Triangle', 'Sawtooth', 'Two tones', 'White noise', 'Pink noise', { v: 'Burst', label: 'Tone burst' }, { v: 'AM', label: 'Amplitude modulation' }, { v: 'FM', label: 'Frequency modulation' }, { v: 'File', label: 'A WAVE file' }], 'sig_gen',
        { Sine: 'One pure tone.', Square: 'Built from its odd harmonics below 0.45 × the rate.', Triangle: 'Odd harmonics falling fast: nearly a sine with corners.', Sawtooth: 'Every harmonic, falling 6 dB an octave.', 'Two tones': 'Any two, at any ratio.', 'White noise': 'Equal power per hertz: every frequency at once.', 'Pink noise': 'Equal power per octave: closer to music.', Burst: 'So many cycles on in every so many.', AM: 'A tone whose level another tone moves.', FM: 'A tone whose frequency another tone moves.', File: 'Any WAVE file at the analyzer’s sample rate, looped.' }[k])]
        .concat(tonal ? [R.inp('gen', 'freq', k === 'Two tones' ? 'First tone' : k === 'AM' || k === 'FM' ? 'Carrier' : 'Generator frequency', 'Hz', 'sig_gen')] : [],
          k === 'Two tones' ? [R.inp('gen', 'f2', 'Second tone frequency', 'Hz', 'sig_gen', ((f2) => (Math.abs(f2 / G.f2 - 1) > 0.01 ? 'Plays ' + m(f2, f2 < 100 ? 2 : 1) + ' Hz: on a bin of the FFT block, as the first (steps of ' + m(c.rate / G.fft, 3) + ' Hz); a larger FFT size brings it nearer.' : ''))(QA.binCentred(G.f2, c.rate, G.fft)), Math.abs(QA.binCentred(G.f2, c.rate, G.fft) / G.f2 - 1) > 0.01 ? 'warn' : ''), R.inp('gen', 'ratio', 'Amplitude ratio', ':1', 'sig_gen')] : [],
          k === 'Burst' ? [R.inp('gen', 'on', 'Burst length', '', 'sig_gen'), R.inp('gen', 'period', 'Burst period', 'cycles', 'sig_gen', G.on < G.period ? m(G.on / (c.rate / Math.max(4, Math.round(c.rate / G.freq))) * 1000, 2) + ' ms on in every ' + m(G.period / (c.rate / Math.max(4, Math.round(c.rate / G.freq))) * 1000, 1) + ' ms.' : 'More than the cycles on.', G.on < G.period ? '' : 'bad', !(G.on < G.period)),
            R.seg('gen', 'down', 'Interburst attenuation', [{ v: 'Silent', label: 'Silent' }, { v: 10, label: '10 dB down' }, { v: 20, label: '20 dB down' }, { v: 35, label: '35 dB down' }, { v: 40, label: '40 dB down' }], 'sig_gen')]
            .concat(G.down !== 'Silent' ? [R.seg('gen', 'timing', 'Attack and release timing criterion', ['Within 1 dB', 'ANSI S3.22', 'Time constant'], 'dynamics', { 'Within 1 dB': 'Until the level stays within 1 dB of where it settles.', 'ANSI S3.22': 'Within 3 dB after the step up, 4 dB after the step down.', 'Time constant': 'The time to make 63 % of the change, in dB.' }[G.timing] || '')] : []) : [],
          k === 'AM' || k === 'FM' ? [R.inp('gen', 'modHz', 'Modulation frequency', 'Hz', 'sig_gen', ((fm) => (Math.abs(fm / G.modHz - 1) > 0.01 ? 'Plays ' + m(fm, fm < 10 ? 3 : 1) + ' Hz: a whole number of cycles in the FFT block (steps of ' + m(c.rate / G.fft, 3) + ' Hz); a larger FFT size brings it nearer.' : ''))(QA.binCentred(G.modHz, c.rate, G.fft)), Math.abs(QA.binCentred(G.modHz, c.rate, G.fft) / G.modHz - 1) > 0.01 ? 'warn' : ''), k === 'AM' ? R.inp('gen', 'depth', 'Amplitude modulation (AM) depth', '%', 'sig_gen') : R.inp('gen', 'deviation', 'Frequency modulation (FM) deviation', 'Hz', 'sig_gen', 'Either side of the carrier.')] : [],
          k === 'File' ? [R.inp('gen', 'file', 'File', '', 'sig_gen', G.file ? 'Looped; at most two minutes of it. It must be at ' + (c.rate / 1000) + ' kHz.' : 'Choose a WAVE file, or type its path.', G.file ? '' : 'warn'),
            `<div class="row"><div style="display: flex; gap: 8px">${R.button('Choose a file', 'gen-file', 'title="A WAVE file: PCM 16, 24 or 32 bits, or 32-bit float"')}</div></div>`] : [],
          [R.inp('gen', 'level', 'Generator level (equivalent sine)', 'dBV', 'sig_gen_level', c.quiet('gen', lh[0]), lh[1], G.level > 0, (v) => m(v, 1)),
            R.inp('gen', 'duration', 'Generator duration', 's', 'sig_gen_duration', ((P) => 'Play time about ' + QA.secs(P.s) + ', without a break: ' + P.blocks + ' whole ' + (P.blocks === 1 ? 'block' : 'blocks') + ' of ' + QA.secs(P.blockS)
              + ' measured (at least the generator duration, ' + QA.clock(G.duration) + ', and ' + G.avg + (+G.avg === 1 ? ' average' : ' averages') + '), and the lead-in before them. Stop ends it early.')(QA.genPlays(G, c.rate)))]);
      return [
        panel('Generator', 'sig_gen', sig),
        panel('Generator outputs', 'sig_gen', (tonal ? [R.inp('gen', 'phaseR', 'Interchannel phase', '°', 'sig_gen_phase', G.phaseR ? 'The right channel leads by ' + G.phaseR + '°, exactly' + (G.polR === 'Inverted' ? ', and is inverted.' : '.') : G.polR === 'Inverted' ? 'No phase offset; the right channel is inverted.' : 'In step.')] : [])
          .concat([R.seg('gen', 'polR', 'Right channel', ['Normal', 'Inverted'], 'sig_gen_phase', G.polR === 'Inverted' ? 'Upside down against the left.' : 'The same way up as the left.')], c.outRows(G.level))),
        c.inputPanel('gen', NaN),
        c.bandPanel('gen'),
        panel('Analysis', 'analysis', [R.sel('gen', 'fft', 'FFT size', c.fftOpts([4096, 8192, 16384, 32768, 65536, 131072, 262144]), 'fft', c.fftHint(G.fft)),
          c.winRow('gen', c.winHint(G.win)),
          ...(G.view === 'Spectrogram' ? [c.sgFrameRow('gen')].concat(c.sgRows('gen')) : []),
          R.sel('gen', 'avg', 'Averages', c.avgOpts, 'avg', (+G.avg > 1 ? 'The last ' + G.avg + ' blocks played are saved; the spectrum and levels are read from them.' : 'The last block played is saved; the spectrum and levels are read from it.')),
          R.sel('gen', 'fund', 'Fundamental', ['Generator', 'Strongest peak', 'Typed'], 'fund', G.fund === 'Generator' ? 'The signal’s own frequency, when it has one.' : G.fund === 'Typed' ? 'The frequency you type.' : 'The largest line in the band.')]
          .concat(G.fund === 'Typed' ? [R.inp('gen', 'fundHz', 'Fundamental frequency', 'Hz', 'fund')] : [],
            [R.seg('gen', 'units', 'Level unit', ['dBV', 'dBu', 'V', 'dBr', 'W'], 'units'), R.seg('gen', 'markers', 'Harmonic markers', ['On', 'Off'], 'markers')], c.scopeRows('gen'),
            G.view === 'Bands' ? [R.seg('gen', 'rta', 'Octave resolution', [{ v: '1', label: '1' }, { v: '3', label: '3' }, { v: '6', label: '6' }, { v: '12', label: '12' }], 'rta')] : [])),
      ];
    },
    wf(c) {
      const X = S.wf, own = X.source === 'The analyzer';
      // the peak as Peak detector reads it (IEC/DIN and Unweighted quote it); NAB and JIS quote the average
      const pk = { '2σ (95th percentile)': 'the two-sigma peak', '2 × standard deviation': 'twice the standard deviation', 'Highest peak': 'the highest peak', 'Quasi-peak meter (IEC 60386 Method 2)': 'the quasi-peak meter’s maximum' }[X.peak] || 'the peak, as Peak detector reads it';
      return [
        panel('Test signal', 'wf', [R.seg('wf', 'source', 'Signal source', QA.isDigital(S) ? ['Outside source'] : ['Outside source', 'The analyzer'], 'wf_source', own ? 'The analyzer plays it, with a flutter of its own added if asked: a check of the measurement through cables, or of the bench.' : QA.isDigital(S) ? 'A steady tone you play to the converter, into the inputs. Nothing plays from the analyzer.' : 'A test record’s or tape’s wow-and-flutter band, played into the inputs. Nothing plays from the analyzer.'),
          R.seg('wf', 'carrier', 'Carrier frequency', [{ v: 3150, label: '3150 Hz' }, { v: 3000, label: '3000 Hz' }], 'wf', X.carrier === 3150 ? 'IEC 386 and DIN 45507.' : 'NAB and JIS.'),
          R.inp('wf', 'duration', 'Acquisition length', 's', 'wf', QA.isDigital(S) ? 'Ten seconds or more is best; 7 s at the least.' : 'Ten seconds or more is best (7 s at the least): a platter at 33⅓ turns once in 1.8 s.')]
          .concat(own ? [R.inp('wf', 'level', 'Generator level', 'dBV', 'gen_level', c.quiet('wf', '')), R.inp('wf', 'depth', 'Test flutter depth (peak)', '%', 'wf_source', +X.depth > 0 ? 'The tone’s frequency swings ±' + X.depth + ' %: what a check should read back.' : '0: a steady tone, to see the bench’s own.'),
            R.seg('wf', 'rate', 'Test flutter rate', [0.5, 1, 2, 4, 10, 20].map((v) => ({ v, label: v + ' Hz' })), 'wf_source', 'The weighting is 0 dB at 4 Hz.')] : [])
          .concat([c.rangeRow('wf')])),
        panel('Reading', 'wf_standard', [R.seg('wf', 'standard', 'Weighting standard', ['IEC/DIN', 'NAB', 'JIS', 'Unweighted'], 'wf_standard', { 'IEC/DIN': 'Weighted, ' + pk + (X.peak === '2σ (95th percentile)' ? ': the usual figure.' : '.'), NAB: 'Weighted, average: a meter that responds to the average, calibrated to read a sine’s RMS.', JIS: 'Weighted, average, as the slower JIS meter reads it (a “WRMS” figure).', Unweighted: pk.charAt(0).toUpperCase() + pk.slice(1) + ' of everything from 0.3 to 200 Hz.' }[X.standard]),
          R.seg('wf', 'view', 'Graph', ['Deviation', 'Spectrum'], 'wf_view', X.view === 'Deviation' ? 'The speed’s departure against time, in %.' : 'Which rates the speed wanders at: each line names a part that turns.')]),
      ];
    },
    pop(c) {
      const X = S.pop, pk = Math.SQRT2 * Math.pow(10, X.range / 20);
      return [
        panel('Acquisition', 'pop', [R.inp('pop', 'duration', 'Acquisition length', 's', 'pop', 'Press Run, then switch the device on or off within this time.' + (isFinite(+X.duration) && +X.duration > 0 ? ' It listens on to the end of a whole block: ' + QA.secs(Math.ceil(+X.duration * QA.rate() / 8192) * 8192 / QA.rate()) + '.' : '')),
          R.seg('pop', 'range', 'Analyzer input range (dBV)', [0, 6, 12, 18, 24, 30, 36, 42].map((r) => ({ v: r, label: r === 0 ? '0' : '+' + r })), 'range',
            (pk > 40 ? 'Its scale reaches ±' + m(pk, 0) + ' V, past ±40 V: connect nothing over ±40 V (peak, DC included), or put a divider before the inputs.' : 'Reads peaks up to ±' + (pk >= 10 ? m(pk, 0) : m(pk, 1)) + ' V; connect nothing over ±40 V (peak, DC included).') + ' Fixed for the run: start on +42 and come down if the pop is small.', '', 'repeat(4, minmax(0, 1fr))'),
          R.txt('Generator', 'Generator off', 'var(--text-2)', 'pop', 'Nothing plays while the transient is caught.')].concat(c.wiringRows(true))),
        panel('Graph', 'pop_view', [R.seg('pop', 'view', 'Graph', ['The pop', 'Whole recording'], 'pop_view', X.view === 'The pop' ? '50 ms before the largest peak to 250 ms after, sample by sample.' : 'Everything recorded, as an envelope.'),
          R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
      ];
    },
    cmrr(c) {
      const X = S.cmrr, lh = c.levelHint(X.level);
      const np = QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf').length;
      return [
        panel('Sweep', 'cmrr', [R.inp('cmrr', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('cmrr', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
          R.sel('cmrr', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', np + ' tones, ' + (String(X.method || '').indexOf('IEC') === 0 ? 'four passes: across the legs, on both together, then with 10 Ω in each leg in turn.' : 'twice: across the legs, then on both together.')),
          R.inp('cmrr', 'level', 'Generator level', 'dBV', 'gen_level', lh[0], lh[1], X.level > 0, (v) => m(v, 1))].concat(c.outRows(X.level)), ['≈ ' + QA.secs(QA.estimate('cmrr')) + ' + rewiring']),
        panel('Each step', 'stepped', [c.rangeRow('cmrr', X.level), c.dwellRow('cmrr'),
          R.sel('cmrr', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(X.fft) + ' Larger reads deeper rejection: the floor falls 3 dB each doubling.')]),
        panel('Differential and common-mode passes', 'cmrr', [R.txt('Differential pass', 'Wired as usual: the tones across the two legs of the device’s input', 'var(--text)', 'cmrr'),
          R.txt('Common-mode pass', 'The app waits while you tie both legs together and feed them from ' + (c.w.out === 'balanced' ? 'OUT+' : 'the output') + ', ground to ground', 'var(--text)', 'cmrr'),
          R.txt('Afterwards', 'Put the wiring back and confirm the hookup again: the app withdraws it', 'var(--text-2)', 'cmrr')]),
      ];
    },
    trend(c) {
      const X = S.trend, tone = X.signal === 'Tone', lh = c.levelHint(X.level);
      // (a DAC run reads a file of its own at least the DAC page's reading length apart)
      const per = Math.max(X.every, QA.isDigital(S) ? +(S.dac || {}).acquisitionS || 0.25 : X.fft / c.rate), n = Math.floor(X.duration / per) + 1;
      // (a DAC run reads by the clock whatever "A reading" was left at: its Run for and Logging interval always offered)
      const byHand = X.by === 'By hand' && !QA.isDigital(S);
      return [
        panel('Generator', 'trend', [R.seg('trend', 'signal', 'Generator signal', [{ v: 'Tone', label: 'Tone' }, { v: 'Listen', label: 'Off (listen only)' }], 'trend', tone ? 'A tone plays the whole time, between logged samples too.' : 'The outputs stay off: for a device making its own signal, or for noise and DC alone.')]
          .concat(tone ? [R.inp('trend', 'freq', 'Generator frequency', 'Hz', 'st_freq'), R.inp('trend', 'level', 'Generator level', 'dBV', 'gen_level', c.quiet('trend', lh[0]), lh[1], X.level > 0, (v) => m(v, 1))] : [], tone ? c.outRows(X.level) : c.wiringRows())),
        panel('Sampling', 'trend_time', digShown('trend', ['duration', 'every'], [R.seg('trend', 'by', 'Trigger mode', ['Time', 'By hand'], 'trend_hand', byHand ? 'You set something, type what it is, and Take the reading takes it. Finish, from the third logged sample on, ends the run.' : 'Logged samples at steady intervals, for as long as set.')]
          .concat(byHand ? [R.inp('trend', 'what', 'Sweep variable', '', 'trend_hand', X.what ? 'Asked for at each logged sample. Numbers place them on the graph; names list them.' : 'For example: Volume, o’clock · Bias, mA · Valve')] : [R.inp('trend', 'duration', 'Measurement duration', 's', 'trend_time', QA.clock(X.duration) + (QA.isDigital(S) ? ((S.dac || {}).format === 'DSD' && !QA.dacPlan('trend', S, cr) ? ' · not made from a DAC playing DSD.' : QA.dacLogged(QA.dacPlan('trend', S, cr), S)) : n > 20000 ? ': more than 20 000 logged samples, too many.' : ' · about ' + n + ' logged samples.'), (n > 20000 && !QA.isDigital(S)) || (QA.isDigital(S) && (QA.dacPlan('trend', S, cr) || {}).refused) ? 'bad' : '', n > 20000 && !QA.isDigital(S)),
          R.sel('trend', 'every', 'Logging interval', [{ v: 0, label: QA.isDigital(S) ? 'As often as a reading allows' : 'Every block (' + QA.secs(X.fft / c.rate) + ')' }, { v: 1, label: '1 s' }, { v: 2, label: '2 s' }, { v: 5, label: '5 s' }, { v: 10, label: '10 s' }, { v: 30, label: '30 s' }, { v: 60, label: '1 minute' }], 'trend_time', !QA.isDigital(S) && X.every && X.every < X.fft / c.rate ? 'A block takes longer than that: every block, then.' : ''),
          ], [R.sel('trend', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', 'Each logged sample is taken from one block: ' + QA.secs(X.fft / c.rate) + '.'),
          c.rangeRow('trend', tone ? X.level : NaN),
          c.winRow('trend', c.winHint(X.win))]))),
        c.bandPanel('trend'),
        panel('Graph', 'trend_show', [R.sel('trend', 'show', 'Graph', tone ? ['Level', 'Balance', 'THD+N', 'THD', 'Frequency', 'DC'] : ['Level', 'Balance', 'Frequency', 'DC'], 'trend_show', { Balance: 'The right input’s level less the left’s.', Level: 'The RMS in the band.', 'THD+N': 'Distortion and noise against the tone.', THD: 'The harmonics alone.', Frequency: 'Of the largest tone, to a fraction of a bin.', DC: 'The average voltage at the input.' }[X.show]),
          R.txt('Stored', 'The logged samples, not the audio: the band, weighting and window belong to the run', 'var(--text-2)', 'trend')]),
      ];
    },
    maxout(c) {
      const X = S.maxout, across = X.mode === 'Across frequency';
      const np = across ? QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf').length : 1;
      const rows = [R.seg('maxout', 'mode', 'Measurement mode', [{ v: 'One frequency', label: 'One frequency' }, { v: 'Across frequency', label: 'Across frequency' }, { v: 'Burst', label: 'Burst' }], 'maxout_mode',
        { 'One frequency': 'The most the device gives at one tone.', 'Across frequency': 'The most it gives at each frequency: its power bandwidth.', Burst: 'Steady, then in 20-cycle bursts (after CEA-2006): dynamic headroom.' }[X.mode])]
        .concat(across ? [R.inp('maxout', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('maxout', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
          R.sel('maxout', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', np + ' frequencies, a search at each.')]
          : [R.inp('maxout', 'freq', 'Generator frequency', 'Hz', 'st_freq')])
        .concat([R.seg('maxout', 'metric', 'Target metric', ['THD+N', 'THD'], 'maxout_target', X.metric === 'THD' ? 'The harmonics alone: noise doesn’t count.' : 'Harmonics and noise together, the usual.'),
          R.sel('maxout', 'target', 'Target distortion', [0.1, 0.3, 0.5, 1, 2, 3, 5, 10].map((v) => ({ v, label: v + ' % (' + m(20 * Math.log10(v / 100), 1) + ' dB)' })), 'maxout_target', X.target === 1 ? 'The usual definition of rated power.' : ''),
          R.inp('maxout', 'startLevel', 'Start generator level', 'dBV', 'maxout_levels', 'The search climbs from here, 3 dB at a time.', '', false, (v) => m(v, 1)),
          R.inp('maxout', 'top', 'Stop generator level', 'dBV', 'maxout_levels', X.top < X.startLevel ? 'At least the Start generator level, or the search has nowhere to go.' : X.top > QA.ceiling() ? 'Above this project’s Generator level limit, ' + QA.ceilingText() + ': the search stops there. For a device that needs more, raise Generator level limit on the Project page.' : 'The generator goes no higher: ' + QA.volts(X.top) + ' RMS.', X.top < X.startLevel ? 'bad' : X.top > QA.ceiling() ? 'warn' : '', X.top < X.startLevel, (v) => m(v, 1))]);
      return [
        panel('Search', 'maxout', rows.concat(c.outRows(X.top, '', true)), ['≈ ' + QA.secs(QA.estimate('maxout'))]),
        panel('Each step', 'stepped', [c.rangeRow('maxout', NaN),
          R.sel('maxout', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(X.fft)),
          c.winRow('maxout', c.winHint(X.win)), R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
        c.bandPanel('maxout'),
      ];
    },
    xtalk(c) {
      const X = S.xtalk, d = QA.drive('xtalk');
      const np = QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf').length;
      const lv = X.level, lh = c.levelHint(lv), sig = d ? d.targetDbv : lv;
      const swept = X.method === 'Sweep';
      const rows = [R.seg('xtalk', 'method', 'Method', [{ v: 'Stepped', label: 'Stepped sine' }, { v: 'Sweep', label: 'Log sweep' }], 'xtalk_method', swept ? 'One sweep each way: seconds. Its floor rises 3 dB an octave.' : 'A steady tone at each frequency: the same floor across the band.'),
        R.inp('xtalk', 'start', 'Start frequency', 'Hz', 'fr_range'), R.inp('xtalk', 'stop', 'Stop frequency', 'Hz', 'fr_range'),
        swept ? R.sel('xtalk', 'len', 'Sweep length', [65536, 131072, 262144, 524288, 1048576].map((v) => ({ v, label: QA.kpts(v) + ' · ' + QA.secs(v / c.rate) })), 'fr_len', 'Longer reads further down: 3 dB a doubling.')
          : R.sel('xtalk', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', np + ' tones each way: the left output alone, then the right.'),
        ...c.driveRows('xtalk')];
      if (!d) rows.push(R.inp('xtalk', 'level', 'Generator level', 'dBV', 'gen_level', lh[0], lh[1], lv > 0, (v) => m(v, 1)));
      if (QA.isDigital(S)) {
        // a DAC plays it: of these it reads From, To and Points (app.settings.dac_own_reads); its levels are the test's
        return [panel('Sweep', 'xtalk', [...startStop('xtalk'),
          R.sel('xtalk', 'pts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', QA.dacCounted(QA.dacPlan('xtalk', S, cr), QA.dacPointsHint(S.xtalk, S.dac, false)), (QA.dacPlan('xtalk', S, cr) || {}).refused ? 'bad' : ''),
          R.txt('Levels', 'Set by this test, from the maximum input level', 'var(--text-2)', 'stepped'),
          R.txt('Driven channel', 'Each channel alone, the other at digital zero (dither alone)', 'var(--text-2)', 'xtalk')], isFinite(QA.estimate('xtalk')) ? ['≈ ' + QA.secs(QA.estimate('xtalk'))] : null),
        panel('Each step', 'stepped', [c.rangeRow('xtalk', sig), c.dwellRow('xtalk')]),
        panel('Undriven channel', 'xtalk', [R.txt('Undriven DUT input', 'At digital zero, with dither alone where dither is on: nothing else drives it', 'var(--text)', 'xtalk')])];
      }
      return [
        panel('Sweep', 'xtalk', rows.concat([c.wiringRows()[0], R.txt('Driven channel', 'Each output alone, the other input listening', 'var(--text-2)', 'xtalk')]), ['≈ ' + QA.secs(QA.estimate('xtalk'))]),
        panel(swept ? 'Analyzer input' : 'Each step', 'stepped', swept ? [c.rangeRow('xtalk', sig)] : [c.rangeRow('xtalk', sig), c.dwellRow('xtalk'),
          R.sel('xtalk', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(X.fft) + ' Larger reads further down: the floor falls 3 dB each doubling.')]),
        panel('Undriven channel', 'xtalk', [R.txt('Undriven DUT input', 'Left on the analyzer’s silent output, 100 Ω a leg: nothing is played into it', 'var(--text)', 'xtalk'),
          R.txt('DUT outputs', 'Loaded as in use', 'var(--text-2)', 'xtalk')]),
      ];
    },
    imd(c) {
      const I = S.imd, d = QA.drive('imd'), sweep = I.mode === 'Sweep';
      const plan = sweep ? QA.stepPoints(I, 'tvl', 'imd') : [];
      const top = d ? NaN : sweep ? (plan.length ? Math.max.apply(null, plan) : NaN) : I.level;
      const sig = d ? d.targetDbv : top;
      const lowHz = I.lowTone === 'Off the mains' && S.noise && +S.noise.mains === 60 ? 50 : 60;      // SMPTE's low tone as it plays here
      const stdTip = { SMPTE: lowHz + ' Hz and 7 kHz, 4:1: the sidebands round 7 kHz. The classic test for amplifiers.', DIN: '250 Hz and 8 kHz, 4:1: the same idea with a higher low tone.', CCIF: '19 and 20 kHz, equal: the 1 kHz difference tone and 18 and 21 kHz. Shows high-frequency nonlinearity in the audio band.',
        Multitone: (I.mtSpacing === 'Number of tones' ? String(I.mtCount) : { 3: '31', 6: '61', 12: '121' }[I.mtDensity || 3]) + ' tones across the band at once, like music: the distortion fills the gaps between them (TD+N), and each tone’s level gives the response.' + (I.mtSpacing === 'Number of tones' ? ' Each run gives its crest factor.' : ' Crest factor about 10 to 15 dB.'),
        NPR: 'Pink noise with three notches (250 Hz, 1 and 4 kHz): how far the distortion fills them, the noise power ratio. Crest factor about 13 dB.',
        'Three-tone': 'Three tones at once: their second- and third-order products, the triple beats among them, each read on its own.' }[I.std];
      const periodic = I.std === 'Multitone' || I.std === 'NPR';
      const lh = c.levelHint(top, true);
      const own = I.std === 'Custom', diff = I.std === 'CCIF' || (own && I.kind === 'Difference'), three = I.std === 'Three-tone';
      // Three-tone: each tone as played (on its bin), and why a run would refuse it (app/imd.py three_refusal): above 0.45 of
      // the rate, or the lower one under 20 Hz or 9 bins from 0 Hz
      const tbin = c.rate / I.fft, tb = three ? [I.tf1, I.tf2, I.tf3].map((f) => QA.binCentred(+f, c.rate, I.fft)) : [];
      const tbad = tb.map((f, i) => (f >= 0.45 * c.rate ? 'Above what ' + QA.hzShort(c.rate) + ' reads (0.45 of the rate): choose a lower frequency, or a higher sample rate on the Analyzer page.'
        : i === 0 && (f < 20 - tbin / 2 || Math.round(f / tbin) < 9) ? 'At least ' + QA.hzShort(Math.max(20, 9 * tbin)) + ' at this FFT size and rate: nearer 0 Hz its lobe meets its own image and it reads low.' : ''));
      // SMPTE reads every pair to about 750 Hz from the low tone as played, as Audio Precision does (bin-centred, as
      // app/imd.py standard_max_order): 50 Hz on a 131k block at 48 kHz plays 50.17 Hz and reads to the 15th, 49.80 Hz to
      // the 16th; RP 120's own reach is the pairs to 400 Hz
      const smpteLow = QA.binCentred(I.lowTone === 'Off the mains' && S.noise && +S.noise.mains === 60 ? 50 : 60, c.rate, I.fft);
      const smpteOrder = Math.max(2, Math.floor(750 / smpteLow) + 1), rp120Order = Math.max(2, Math.floor(400 / smpteLow) + 1);
      const rows = [R.seg('imd', 'std', 'IMD type', [{ v: 'SMPTE', label: 'SMPTE' }, { v: 'DIN', label: 'DIN' }, { v: 'CCIF', label: 'CCIF' }, { v: 'DIM30', label: 'DIM 30' }, { v: 'DIM100', label: 'DIM 100' }, { v: 'Custom', label: 'Custom' }, { v: 'Multitone', label: 'Multitone', tip: 'Many tones at once; the products land between them' }, { v: 'NPR', label: 'NPR', tip: 'Noise power ratio: noise with notches, the products fill them' }, { v: 'Three-tone', label: 'Three-tone', tip: 'Three tones at once; every product of orders 2 and 3 read on its own' }], 'imd_std', own ? 'Any two tones, read as sidebands or as difference tones.' : I.std === 'DIM30' || I.std === 'DIM100' ? 'A 3.15 kHz square (rolled off at ' + (I.std === 'DIM30' ? '30' : '100') + ' kHz) and a 15 kHz sine: transient intermodulation.' + (c.rate < 96000 ? ' It needs 96 kHz or more: set the sample rate on the Analyzer page.' : '') : stdTip, (I.std === 'DIM30' || I.std === 'DIM100') && c.rate < 96000 ? 'bad' : '', 'repeat(3, minmax(0, 1fr))'),
        // the low tone the warning about the mains points to: the setting it names, where it can be changed
        ...(I.std === 'SMPTE' && !QA.isDigital(S) ? [R.seg('imd', 'lowTone', 'SMPTE low tone', [{ v: 'As the standard', label: '60 Hz (standard)', tip: '60 Hz, as SMPTE asks' }, { v: 'Off the mains', label: 'Away from mains', tip: '50 Hz on 60 Hz mains; 60 Hz on 50 Hz mains' }], 'imd_std',
          'Plays ' + QA.hzShort(smpteLow) + (I.lowTone === 'Off the mains' ? ' instead of the mains frequency.' : ', as SMPTE asks.'), 'whole')] : []),
        ...(own ? [R.inp('imd', 'f1', 'Lower tone frequency', 'Hz', 'imd_std'), R.inp('imd', 'f2', 'Upper tone frequency', 'Hz', 'imd_std', I.f2 > I.f1 ? '' : 'Above the lower tone.', I.f2 > I.f1 ? '' : 'bad', !(I.f2 > I.f1)),
          R.inp('imd', 'ratio', 'Amplitude ratio', ':1', 'imd_std', I.ratio === 1 ? 'Equal tones.' : 'The lower tone ' + m(Math.abs(20 * Math.log10(I.ratio)), 1) + ' dB ' + (I.ratio > 1 ? 'above' : 'below') + ' the upper.'),
          R.seg('imd', 'kind', 'IMD products', [{ v: 'Sidebands', label: 'Sidebands' }, { v: 'Difference', label: 'Difference tones' }], 'imd_std', I.kind === 'Difference' ? 'At multiples of ' + QA.hzShort(I.f2 - I.f1) + ' and beside the pair: for two close tones.' : 'Round the upper tone, ' + QA.hzShort(I.f1) + ' apart: for a low tone and a high one.')] : []),
        // (Three-tone: three tones have no rule for moving together across the band, so no frequency sweep)
        // (the hints quote the tones as played, each on its bin, and the refusal where a run would refuse them:
        // app/imd.py three_refusal)
        ...(three ? [R.inp('imd', 'tf1', 'Lower tone frequency', 'Hz', 'imd_three', tbad[0] || 'Plays ' + QA.hzShort(tb[0]) + '. Cordell’s in-band test (see the help) plays 9, 10.05 and 20 kHz.', tbad[0] ? 'bad' : ''),
          R.inp('imd', 'tf2', 'Middle tone frequency', 'Hz', 'imd_three', !(I.tf2 > I.tf1) ? 'Above the lower tone.' : tbad[1] || 'Plays ' + QA.hzShort(tb[1]) + '; f2 − f1 lands at ' + QA.hzShort(tb[1] - tb[0]) + '.', !(I.tf2 > I.tf1) || tbad[1] ? 'bad' : '', !(I.tf2 > I.tf1)),
          R.inp('imd', 'tf3', 'Upper tone frequency', 'Hz', 'imd_three', !(I.tf3 > I.tf2) ? 'Above the middle tone.' : tbad[2] || 'Plays ' + QA.hzShort(tb[2]) + (Math.abs(tb[2] - tb[1] - tb[0]) < 8.5 * tbin ? '.' : '; the triple beat ' + (tb[2] > tb[1] + tb[0] ? 'f3 − f2 − f1' : 'f2 + f1 − f3') + ' lands at ' + QA.hzShort(Math.abs(tb[2] - tb[1] - tb[0])) + '.'), !(I.tf3 > I.tf2) || tbad[2] ? 'bad' : '', !(I.tf3 > I.tf2)),
          R.inp('imd', 'tl2', 'Middle tone level', 'dB', 'imd_three', +I.tl2 === 0 ? 'Against the lower tone: equal.' : 'Against the lower tone.', '', false, (v) => QA.sg(v, 1)),
          R.inp('imd', 'tl3', 'Upper tone level', 'dB', 'imd_three', +I.tl3 === 0 ? 'Against the lower tone: equal.' : 'Against the lower tone.', '', false, (v) => QA.sg(v, 1))] : []),
        R.seg('imd', 'mode', 'Measurement mode', [{ v: 'Single', label: 'Single level' }, { v: 'Sweep', label: 'Level sweep' }, three ? { v: 'Frequency', label: 'Frequency sweep', off: 'Three tones have no rule for moving together across the band.' } : { v: 'Frequency', label: 'Frequency sweep' }], 'imd_mode', I.mode === 'Frequency' ? (periodic ? 'For two tones: Multitone and NPR fill the band already.' : (diff ? 'The pair keeps its spacing; its centre steps through the band.' : 'The low tone stays; the upper one steps through the band.')) : sweep ? (plan.length ? plan.length + ' levels, ' + I.step + ' dB apart.' : 'Check the levels.') : 'One measurement, with the spectrum and every product marked.'),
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
        rows.push(R.seg('imd', 'mtSpacing', 'Multitone spacing', [{ v: 'Tones per octave', label: 'Tones per octave' }, { v: 'Number of tones', label: 'Number of tones' }], 'imd_mtdensity',
          byCount ? 'A number of tones, logarithmically spaced from 20 Hz to ' + QA.hzShort(top) + '.' : 'Three, six or twelve tones to an octave.'));
        if (byCount) rows.push(R.inp('imd', 'mtCount', 'Number of tones', '', 'imd_mtdensity', nT > most ? 'At most ' + most + ' fit at this FFT size and rate: more would leave too few gaps between the tones for the distortion to be read. Choose a larger FFT size, or fewer tones.' : (coarse ? 'The lowest fall in equal steps: the bins are too coarse for their spacing. ' : '') + 'From 2 to ' + most + ' at this FFT size and rate: more would leave too few gaps between the tones for the distortion to be read.', nT > most ? 'bad' : coarse ? 'warn' : '', nT > most));
        if (!byCount) rows.push(R.seg('imd', 'mtDensity', 'Tones per octave', [{ v: 3, label: '3' }, { v: 6, label: '6' }, { v: 12, label: '12' }], 'imd_mtdensity',
          (coarse ? 'The bins are too coarse here for the lowest tones to keep the spacing: they fall in equal steps. A larger FFT keeps it. ' : '')
          + (I.mtDensity === 3 ? 'A third of an octave apart, the usual minimum for a sparse multitone.' : 'A ' + (I.mtDensity === 6 ? 'sixth' : 'twelfth') + ' of an octave apart: narrower gaps, each read with its neighbours’ noise bins.'), coarse ? 'warn' : ''));
      }
      if (I.std === 'Multitone' && I.mode === 'Single') rows.push(R.seg('imd', 'mtExtra', 'Multitone crosstalk and SNR', ['On', 'Off'], 'imd_multi', I.mtExtra === 'On' ? 'Three more blocks: each output alone, then nothing playing.' : 'The one block only.'));
      if (I.mode === 'Frequency') rows.push(R.inp('imd', 'fStart', 'Start frequency', 'Hz', 'imd_mode'), R.inp('imd', 'fStop', 'Stop frequency', 'Hz', 'imd_mode'),
        R.sel('imd', 'fPts', 'Sweep points', [{ v: 'ISO3', label: 'ISO, every 1/3 octave' }, { v: 'ISO', label: 'ISO, every 2/3 octave' }, { v: '1', label: '1 per octave' }, { v: '3', label: '3 per octave' }, { v: '6', label: '6 per octave' }], 'points', 'Steps whose tones or products leave the band are left out.'),
        R.seg('imd', 'floor', 'Noise-floor trace', ['On', 'Off'], 'imd_mode', I.floor === 'On' ? 'Afterwards the generator goes silent and the noise is read where each point’s products fall.' : 'Skipped.'));
      if (!d && !sweep) rows.push(R.inp('imd', 'level', 'Generator level (equivalent sine)', 'dBV', 'imd_level', lh[0], lh[1], I.level > 0, (v) => m(v, 1)));
      if (!d && sweep) rows.push(R.inp('imd', 'from', 'Start generator level', 'dBV', 'imd_level', '', '', false, (v) => m(v, 1)), R.inp('imd', 'to', 'Stop generator level', 'dBV', 'imd_level', top > 0 ? QA.over0() : '', top > 0 ? 'bad' : '', top > 0, (v) => m(v, 1)));
      if (sweep) rows.push(R.inp('imd', 'step', 'Step size', 'dB', 'st_step'), R.seg('imd', 'stopAt', 'IMD stop threshold', [{ v: 'Off', label: 'Off' }, { v: 1, label: '1 %' }, { v: 3, label: '3 %' }, { v: 10, label: '10 %' }], 'st_stop', I.stopAt === 'Off' ? 'Runs to the end.' : 'Stops at the first step above ' + I.stopAt + ' % whose result isn’t falling.'),
        R.seg('imd', 'floor', 'Noise-floor trace', ['On', 'Off'], 'imd_mode', I.floor === 'On' ? 'After the sweep the generator goes silent and the noise is read where the products fall: the grey dots.' : 'Skipped.'));
      return [
        panel('Generator', 'imd', rows.concat(c.outRows(d ? NaN : top, '', sweep)), [I.std]),
        c.inputPanel('imd', sig),
        panel('Analysis', 'analysis', ([R.sel('imd', 'fft', 'FFT size', c.fftOpts([32768, 65536, 131072, 262144]), 'fft', c.fftHint(I.fft) + (periodic ? ' Rectangular: the signal repeats exactly once a block, so each bin holds only its own frequency.' : ' Blackman-Harris: the products sit close to strong tones.'))]
          // (Three-tone: orders 2 and 3, or 2 alone; an order set for another IMD type (3rd, 5th, ...) is read as Standard, app/imd.py three_max_order)
          .concat(three ? [R.sel('imd', 'maxOrder', 'Maximum IMD order', [{ v: 'Standard', label: 'Standard: orders 2 and 3' }, { v: 2, label: '2nd only' }], 'imd_orders', String(I.maxOrder) === '2' ? 'The second-order products alone: no third order, no triple beats.' : I.maxOrder === 'Standard' ? 'Second and third order, the triple beats among them.' : 'The ' + (isFinite(+I.maxOrder) ? (+I.maxOrder === 3 ? '3rd' : I.maxOrder + 'th') + ' order' : '“' + I.maxOrder + '”') + ' set for another IMD type is read as Standard here: orders 2 and 3, the triple beats among them.')] : [])
          .concat(periodic || three || I.std === 'DIM30' || I.std === 'DIM100' ? [] : [R.sel('imd', 'maxOrder', 'Maximum IMD order', [{ v: 'Standard', label: I.std === 'SMPTE' && !diff ? 'Audio Precision’s: ' + smpteOrder + 'th, to ±750 Hz' : 'The standard’s: ' + (diff || I.std === 'DIN' ? '3rd' : '5th') }].concat(I.std === 'SMPTE' ? [{ v: 'RP 120 (to 400 Hz)', label: 'SMPTE RP 120’s: ' + rp120Order + 'th, to ±400 Hz' }] : [], [{ v: 2, label: '2nd' }, { v: 3, label: '3rd' }, { v: 5, label: '5th' }, { v: 7, label: '7th' }, { v: 9, label: '9th' }]), 'imd_orders', 'How far up the products are looked for; each order is reported on its own.')])
          .concat(periodic || three || I.std === 'DIM30' || I.std === 'DIM100' ? [] : [R.seg('imd', 'sum', 'IMD summation method', diff ? ['Voltages', 'Powers'] : ['Voltages', 'Powers', 'AM only (RP120)'], 'imd_sum', I.sum === 'Powers' ? 'Every product as a power: 3 dB lower for an equal pair of products, as QuantAsylum’s software before version 1.198 and earlier versions of this program read it.' : I.sum === 'AM only (RP120)' ? (diff ? 'AM only (RP120) reads sidebands: difference tones add as powers, 3 dB lower for an equal pair.' : 'Each order’s AM part only, as RP120’s demodulator reads it: the FM part left out. Sidebands only.') : 'An order’s two products as voltages, the orders as powers: modulation depth, as QuantAsylum’s software from version 1.198 and Audio Precision read it.')])
          .concat(diff ? [R.sel('imd', 'ccifRef', 'IMD reference', [{ v: 'Both, RMS', label: 'Both tones, RMS: √(V1² + V2²)' }, { v: 'Both tones', label: 'Both tones, summed: V1 + V2' }, { v: 'One tone', label: 'One tone: V1' }], 'imd_ref', I.ccifRef === 'Both tones' ? 'As Audio Precision’s DFD (IEC 60268) and REW: 3 dB lower than the RMS reference for equal tones.' : I.ccifRef === 'One tone' ? 'The older practice: 3 dB higher than the RMS reference for equal tones.' : 'As QuantAsylum’s ITU test: two tones at −3 dBV count as 0 dBV.')] : [])
          .concat(three ? [R.sel('imd', 'ccifRef', 'IMD reference', [{ v: 'Both, RMS', label: 'All three tones, RMS: √(V1² + V2² + V3²)' }, { v: 'One tone', label: 'One tone: the loudest as played (the upper if equal)' }].concat(I.ccifRef === 'Both tones' ? [{ v: 'Both tones', label: 'All three, summed: V1 + V2 + V3' }] : []), 'imd_ref', I.ccifRef === 'One tone' ? 'No standard fixes one: 4.8 dB higher than the RMS reference for three equal tones.' : I.ccifRef === 'Both tones' ? 'The three voltages added, as set for CCIF: 4.8 dB below the RMS reference for equal tones.' : 'No standard fixes a reference for three tones. This one takes all three together, the root of the sum of their squares.')] : [])
          .concat(I.std === 'Multitone' ? [R.seg('imd', 'mtHum', 'Multitone hum inclusion', ['Included', 'Left out'], 'imd_mthum', I.mtHum === 'Left out' ? 'The mains’ hum lines taken out of TD+N, the noise and the SNR too: for hum from the bench, not the device. Other analyzers’ TD+N holds it.' : 'Counted, as THD+N counts everything but the tone: comparable with other analyzers. TD and the orders never hold it.')] : [])
          .concat(sweep ? [R.seg('imd', 'dist', 'Distortion unit', ['dB', '%'], 'st_dist', I.dist === '%' ? 'Percent on a log axis: a decade every 20 dB.' : 'dB against the reference tone.')] : []))),
      ];
    },
    wave(c) {
      const W = S.wave, by = W.drive === 'Output volts', rate = c.rate, top = rate * 0.05;
      const fsq = QA.binCentred(W.freq, rate, W.fft);              // as acquire plays it: off a short-period bin too
      const edgeUs = 0.34 / (0.15 * rate) * 1e6;
      const probeDbv = 20 * Math.log10(W.outVpp / (2 * Math.SQRT2));
      const sig = by ? probeDbv : 20 * Math.log10(W.vpp / (2 * Math.SQRT2));
      const sigRows = [R.seg('wave', 'shape', 'Waveform', ['Square', 'Triangle'], 'wave_shape',
        W.shape === 'Square' ? 'Edges: rise time, overshoot, ringing, and tilt from the low end. Its edges are smoothed so they don’t ring on their own: ' + edgeUs.toFixed(1) + ' µs at this rate.' : 'Ramps: how straight they stay, and flat peaks where the device clips or runs out of slew rate.'),
        R.inp('wave', 'freq', 'Generator frequency', 'Hz', 'wave_freq', W.freq > top ? 'At most ' + top + ' Hz at this rate: a square needs its 9th harmonic.' : 'Plays ' + fsq.toFixed(fsq < 100 ? 2 : 1) + ' Hz. ' + (W.freq <= 100 ? 'Low: the tilt shows the bass corner.' : W.freq >= 1000 ? 'High: the edges show ringing and stability.' : ''), W.freq > top ? 'bad' : '', W.freq > top),
        R.seg('wave', 'drive', 'Level control', [{ v: 'Generator', label: 'Generator' }, { v: 'Output volts', label: 'DUT output voltage' }], 'wave_drive', by ? 'Peak to peak at the device’s output, at the gain a sine probe reads first' + (W.shape === 'Square' ? ': the step between the flat tops comes near it, and overshoot and sag come on top.' : '.') : 'Peak to peak at the device’s input.')];
      // the run's own rule (app/wave.py past_the_line): the flat top (a triangle's peak) on the inputs, behind the input
      // with the most gain before it, with a square's overshoot budgeted on top
      const waveFlat = W.outVpp / 2 * Math.pow(10, QA.extMaxDb(S) / 20), waveBad = QA.waveFlatPast(waveFlat, W.shape);
      const wavePast = W.shape === 'Square' ? ', and a square’s overshoot (budgeted at ' + Math.round(100 * QA.OVERSHOOT_BUDGET) + ' % of the step) could take that past the 40 V they may take.' : ', past the 40 V they may take.';
      if (by) sigRows.push(R.inp('wave', 'outVpp', 'DUT output voltage (Vpp)', 'Vpp', 'drive', waveBad ? String(+W.outVpp) + ' V peak to peak at the device’s output puts about ' + waveFlat.toFixed(1) + ' V peak on the inputs' + wavePast : (W.outVpp / 2).toFixed(3) + ' V peak at the output; the probe starts at ' + m(QA.probeLevel(probeDbv, 80), 1) + ' dBV.', waveBad ? 'bad' : '', waveBad));
      else sigRows.push(R.inp('wave', 'vpp', 'Generator level (Vpp)', 'Vpp', 'wave_level', W.vpp > 2.8284 ? (QA.ceiling() > 0 ? 'Above 2.83 Vpp, the most a level typed here may be (1 V RMS as a sine; it’s a peak). Set Level control to DUT output voltage to go higher.' : 'Above 2.83 Vpp, the most this project’s Generator level limit (0 dBV) allows: the limit is a peak.') : (W.vpp / 2).toFixed(3) + ' V peak' + (c.w.bal ? ' across each pair: ' + (W.vpp / 4).toFixed(3) + ' V peak on each leg.' : '.'), W.vpp > 2.8284 ? 'bad' : '', W.vpp > 2.8284));
      const blockOpts = [16384, 32768, 65536, 131072, 262144].map((n) => ({ v: n, label: QA.kpts(n) + ' · ' + QA.secs(n / rate) }));
      return [
        panel('Generator', 'wave', sigRows.concat(c.outRows(NaN, by ? '' : (c.w.bal ? m(W.vpp / 2, 3) + ' V peak to peak on each leg, ' + m(W.vpp, 3) + ' V across ' + (c.w.outs.length === 2 ? 'each pair' : 'the pair') : m(W.vpp, 3) + ' V peak to peak on ' + (c.w.outs.length === 2 ? 'each OUT+' : 'OUT+') + '; OUT− open'))), [W.shape]),
        c.inputPanel('wave', sig + 20 * Math.log10(QA.wavePeakFactor(W.shape))),   // the peak the run provokes, its range's (wave.peak_factor)
        panel('Averaging', 'avg', [R.sel('wave', 'fft', 'FFT size', blockOpts, 'fft', 'Each block holds whole periods; ' + Math.round(fsq * W.fft / rate) + ' of them here.'),
          R.sel('wave', 'avg', 'Averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: String(v) })), 'avg', 'Every period in every block is averaged into one: noise and hum that aren’t locked to the generator drop out.')]),
        panel('Display', 'wave_view', [R.seg('wave', 'view', 'Graph', ['One period', 'Rising edge', 'Falling edge'], 'wave_view', { 'One period': 'The whole period, the stimulus dashed behind it.', 'Rising edge': 'Zoomed on the rising edge: rise time, overshoot and ringing.', 'Falling edge': 'Zoomed on the falling edge.' }[W.view])]),
      ];
    },
    tvf(c) { return stepped('tvf', c); },
    tvl(c) { return stepped('tvl', c); },
    session(c) {
      const s = S.session, info = QA.S.server.project, ui = QA.S.ui, P = QA.S.projects || {};
      const none = s.dut === 'none';
      const ratedNoLoad = s.rated > 0 && s.ratedUnit !== 'V' && (!(s.load > 0) || s.ratedLoad < 0);
      // a rating in watts into the load named with it, while a recipe's step left another above: editing the rating keeps
      // it into that one, and only naming a load changes it, so the hint says which, and Rated into names the one above
      const ratedElse = s.rated > 0 && s.ratedUnit !== 'V' && s.ratedLoad > 0 && s.load > 0 && Math.abs(s.ratedLoad - s.load) > 1e-9;
      // while a recipe runs, what its run was checked against stays as it stood (the app refuses a change, 409 busy): what's
      // connected, the load on the output, the rated output, its unit and the load it is into are shown, not changed, and
      // the reason is said once, above them
      const runJob = QA.jobActive(QA.S.server.job) && QA.S.server.job.kind === 'recipe' ? QA.S.server.job : null;
      const heldWhy = runJob ? 'While the sequence ' + ((runJob.recipe || {}).name || '') + ' runs, what’s connected, the load on its output and the rated output stay as its run was checked against: stop it to change them.' : '';
      // each held field says why where it is too (its tooltip), the reason above being out of view lower down the page;
      // a held field shows its value without the box of one to type in, and a held pulldown likewise (app.css .held)
      const heldTip = runJob ? esc('Held while the sequence ' + ((runJob.recipe || {}).name || '') + ' runs: its run was checked against it. Stop it to change it.') : '';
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
          R.txt('Created', (info.created || '').replace('T', ' ') + ' · ' + info.runs + ' run' + (info.runs === 1 ? '' : 's'), 'var(--text-2)', 'project'),
          R.txt('Location', info.path, 'var(--text-3)', 'session_saved'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Show in Finder', 'reveal', `data-path="${esc(info.path)}"`)}${R.button('Close project', 'project-close', `${shut}title="${esc(QA.closeTip('Closes this project and shows the Projects page.'))}"`)}${armed ? R.button('Click again: delete it and its ' + info.runs + ' run' + (info.runs === 1 ? '' : 's'), 'project-delete', '', 'danger') : R.button('Delete', 'project-delete', 'title="Moves the project and its runs to the Trash, after a second click"')}</div></div>`]),
        panel('Device under test', 'session_dut', [R.sel('session', 'kind', 'Test sequence', kindOpts, 'session_kind', kindGone ? 'Its sequence isn’t in the sequence folder on this Mac: it comes back when the file does.' : s.kind ? 'Its sequence is put forward; each limit shows its default, none changed.' : 'No sequence is put forward; limits take the analyzer’s own class.', kindGone ? 'warn' : ''), ...(runJob ? [`<div class="row">${hint(heldWhy, 'warn')}</div>`] : []), held(R.seg('session', 'dut', 'Test configuration', [{ v: 'none', label: 'Loopback' }, { v: 'device', label: 'DUT' }, { v: 'jig', label: 'Impedance jig' }], 'session_dut',
          none ? 'Cables only: ' + cables + '. The results are the analyzer’s own.' : s.dut === 'jig' ? 'A series resistor and a part to measure: only Impedance plays into it. Wired unbalanced, OUT L only.' : 'Its details go on every run and into the report.'))]
          .concat(none ? [R.txt('Signal path configuration', (c.w.mixed ? 'mixed' : c.w.out) + ', ' + (c.w.outs.length === 2 ? 'both channels' : 'one channel') + ' (Signal path)', 'var(--text-2)', 'wiring'), ceilRow()]
            : s.dut === 'jig' ? [R.inp('session', 'device', 'DUT name', '', 'session_device'), R.inp('session', 'rs', 'Jig series resistance', 'Ω', 'imp_rs', 'OUT L+ through it to the part; IN L+ before it, IN R+ after it. Choose it near the impedances you want to read.')]
            : [R.inp('session', 'device', 'DUT name', '', 'session_device'), R.inp('session', 'model', 'Model or build', '', 'session_model'), R.inp('session', 'serial', 'Serial number', '', 'session_serial'), R.inp('session', 'tubes', 'Valve or op-amp types', '', 'session_tubes'),
              held(R.inp('session', 'load', 'Load impedance', 'Ω', 'load_ohms', s.load > 0 ? 'Output power is worked out across it (V² ÷ ' + s.load + ' Ω), and the hookup check asks for it.' : 'None named: the analyzer’s input is the only load. Output power, and setting the level in watts, need one.', '', false, (v) => (v > 0 ? String(v) : '0'))),
              R.inp('session', 'loadWatts', 'Load power rating', 'W', 'load_rating', s.load > 0 && s.loadWatts > 0 ? 'A level set at the output above ' + m(Math.sqrt(s.loadWatts * s.load), 2) + ' V RMS is refused. A sweep stops before a step that would exceed it, or right after one that does. A level set at the generator that exceeds it shows in red after the run.' : s.load > 0 ? 'With a rating, the app checks the output against it and stops on an overload it finds; the load can still be overdriven.' : 'Name the load first.', '', false, (v) => (v > 0 ? String(v) : '0')),
              R.inp('session', 'loadTol', 'Load impedance tolerance', '%', 'load_ohms', !(s.load > 0) ? 'Name the load first.' : +s.loadTol > 0 ? '±' + m(+s.loadTol, +s.loadTol % 1 ? 1 : 0) + ' % on the load makes the output power uncertain by ±' + m(Math.abs(10 * Math.log10(1 + s.loadTol / 100)), 2) + ' dB.' : '0: the load is taken as exactly what is typed.'),
              // the device's rated output, as its maker states it: results are stated against it (SNR, maximum output, power bandwidth, headroom).
              // A rating in watts with no load to put them into: none named, or none named when a recipe's step connected the
              // one above (ratedLoad -1), which never stands in for it; a button names that one as the rating's, as it does
              // while the rating is into the load named with it and a step left another above (ratedElse)
              held(R.inp('session', 'rated', 'DUT rated output', s.ratedUnit === 'V' || s.ratedUnit === 'mW' ? s.ratedUnit : 'W', 'rated', s.rated > 0 ? (ratedNoLoad ? (s.ratedUnit === 'mW' ? 'Milliwatts' : 'Watts') + (s.load > 0 ? ' need the load they’re into, and the ' + s.load + ' Ω above was connected by a sequence’s step, which doesn’t stand in for it: name the load the rating is into, or give the rating in volts.' : ' need the load above: name it, or give the rating in volts.') : (runJob ? 'Held while the sequence runs: stop it to change it. ' : '') + (ratedElse ? 'Into the ' + s.ratedLoad + ' Ω named with it: the ' + s.load + ' Ω above was connected by a sequence’s step. ' + (runJob ? '' : 'Naming a load puts the rating into it; Rated into ' + s.load + ' Ω names that one. ') : '') + 'Taken as at 1 % THD+N: Noise, Maximum output and the sequences state their results against it.') : 'As its maker states it, at 1 % THD+N (50 W into 8 Ω, 100 mW into 32 Ω, 2 V): 0 if not known.', ratedNoLoad ? 'warn' : '')),
              ...((ratedNoLoad && s.load > 0) || ratedElse ? [held(`<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Rated into ' + s.load + ' Ω', 'rated-into', 'title="The rating is into the load above"')}</div></div>`)] : []),
              held(R.seg('session', 'ratedUnit', 'DUT rated output unit', ['W', 'mW', 'V'], 'rated')),
              held(partsRow('loads')), ceilRow()]),
          [none ? 'Loopback' : 'Device', 'var(--accent-weak)', 'var(--accent)']),
        panel('Save a copy', 'project_copy', [
          `<div class="row"><label class="rl" for="sName">Name</label><div class="field"><input type="text" id="sName" data-ui="sName" value="${esc(copyName)}" autocomplete="off" spellcheck="false"></div></div>`,
          R.txt('Copy saved to', copyFolder + '/' + (copyName.trim() || 'Name') + '.qa403', 'var(--text-3)', 'project_copy'),
          `<div class="row"><label class="rl"><input type="checkbox" data-ui-check="sRuns" aria-describedby="s-h-sruns" ${ui.sRuns === false ? '' : 'checked'}> With its runs</label><span class="hint" id="s-h-sruns">${ui.sRuns === false ? 'Settings and details only, for the next unit of the same design.' : 'Everything, runs and reports included.'}</span></div>`,
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Another folder', 'project-browse', 'data-key="sFolder"')}${R.button('Save as a copy', 'project-saveas', 'title="Copy it and carry on in the copy; this one stays as it is"')}</div></div>`]),
        panel('Runs between projects', 'runs_xfer', [
          R.txt('Runs', (QA.S.server.project ? QA.S.server.project.runs : 0) + ' in this project. Copies go out as one file, and come in from a file or another project’s folder.', 'var(--text-2)', 'runs_xfer'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Export runs', 'xfer-export', 'title="Choose runs and write them, recordings and all, to one file"' + (QA.runs().length ? '' : ' disabled'))}${R.button('Import from a file', 'xfer-import', 'title="A runs archive, or a project exported as a .zip"')}${R.button('Import from a project', 'xfer-import-folder', 'title="A project folder (Name.qa403) on this Mac"')}</div></div>`]),
        panel('Settings & sharing', 'project_setup', [
          R.txt('All project settings', 'The settings of all measurement pages, the signal path (wiring, External attenuation, Probe / preamp gain) and the limits, in one file. Details of the device, such as its name, load and Test sequence, are not included.', 'var(--text-2)', 'project_setup',
            'You can import the file into any other project. The device details of that project do not change. You must confirm the hookup again before anything plays.'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Export all project settings', 'setup-export')}${R.button('Import all project settings', 'setup-import', 'title="Replaces the settings of this project with those in the file"')}</div></div>`,
          R.txt('Whole project', 'Everything in one .zip file, runs and reports included.', 'var(--text-2)', 'project_setup'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Export the project (.zip)', 'project-export')}</div></div>`]),
        panel('Other projects', 'project', [R.txt('On startup', '', 'var(--text-2)', 'project'),
          `<div class="row"><div class="seg" role="radiogroup" aria-label="On startup">${[[false, 'Projects'], [true, 'Last project']].map(([v, l]) => `<button type="button" data-act="pref-open-last" data-v="${v}" class="${!!((QA.S.server.prefs || P.prefs || {}).openLastAtStart) === v ? 'on' : ''}" role="radio" aria-checked="${!!((QA.S.server.prefs || P.prefs || {}).openLastAtStart) === v}">${l}</button>`).join('')}</div></div>`]
          .concat(recent.map((x) => `<div class="row"><button type="button" class="nav-item" data-act="project-open" data-path="${esc(x.path)}" title="${esc(x.path)}"><span class="grow"><b>${esc(x.name)}</b><small>opened ${esc((x.opened || '').replace('T', ' ').slice(0, 16))}</small></span></button></div>`))
          .concat([`<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Browse / Open Recent Project', 'projects-browse')}${R.button('New project', 'project-close', `${shut}title="${esc(QA.closeTip('Closes this project and shows the Projects page, where you make a new one.'))}"`)}</div></div>`])),
        panel('Hookup checks', 'session_check', [R.txt('Hookup confirmation', ((hk) => (hk.confirmed ? 'Hookup confirmed ' + (hk.confirmedAt || '').slice(11, 16) : 'Not confirmed: asked for before anything plays'))(QA.S.server.hookup || {}), 'var(--text)', 'hookup', 'The analyzer can’t see the cables: the hookup check lists what this page and Signal path say is connected, for you to confirm.'),
          R.txt('Result check', 'Each result says whether it looks like what is connected: a loopback reads 0 dB and the analyzer’s own delay; a device should not.', 'var(--text-2)', 'session_check')]),
      ];
    },
    analyzer(c) {
      const A = S.analyzer, st = QA.S.server.analyzer, c384 = QA.c384State();
      // (0.54.0) with no project open: what belongs to the analyzer and the program. A setting a project saves is not here,
      // as opening one puts back its own (Controller._switch): said in one line, naming exactly what is left out
      const bare = !!QA.place();
      const follows = (QA.S.server.prefs || {}).followRuns !== false;
      const rateHint = { 48000: 'Measurements reach 21.6 kHz: the audio band.', 96000: 'Measurements reach 43.2 kHz: harmonics of high tones, ultrasonic junk from class-D and switching supplies.', 192000: 'Measurements reach 86.4 kHz: wide-band checks, such as an amplifier to 80 kHz.', 384000: 'Measurements reach 172.8 kHz. The generator is silent at this rate, so only the measurements that listen run.' }[A.rate] + ' A change clicks the outputs and the inputs’ DC settles for a few seconds.';
      const out = [
        // this unit's own figures, the baseline beside the characterisation so they can't be mistaken for each other
        // (the owner, 25 November): per unit, not per project, so here under Hardware
        panel('Analyzer characterisation', 'characterise', [QA.charRows()]),
        panel('Connection', 'analyzer', [R.txt('Analyzer', st.connected ? (st.demo ? 'Demo mode (simulated)' : 'QuantAsylum QA403 · serial ' + st.serial) : 'Not connected', st.connected ? 'var(--text)' : 'var(--danger)', 'analyzer'),
          R.txt('USB link', st.connected ? (st.demo ? 'Nothing: everything is simulated' : 'USB high speed, straight from the Mac' + (st.linkError ? ' · ' + st.linkError : '')) : (st.error || 'Plug in the QA403, then press Connect the QA403.'), st.linkError ? 'var(--warn)' : 'var(--text-2)', 'link'),
          ...(st.connected ? [R.txt('Firmware', st.firmware != null ? String(st.firmware) + (st.demo ? ' (simulated)' : '') : '—', 'var(--text-2)', 'telemetry'),
            R.txt('USB supply', st.telemetry ? st.telemetry.usbVolts.toFixed(2) + ' V · ' + st.telemetry.usbMilliamps + ' mA' + (st.demo ? ' (simulated)' : '') : '—', 'var(--text-2)', 'telemetry'),
            R.txt('Temperature', st.telemetry ? st.telemetry.temperatureC.toFixed(1) + ' °C' + (st.demo ? ' (simulated)' : '') : '—', st.telemetry && st.telemetry.temperatureC >= 45 ? 'var(--warn)' : 'var(--text-2)', 'telemetry')] : []),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${st.connected ? R.button('Disconnect', 'disconnect') : R.button('Connect the QA403', 'connect', 'title="Opens the QA403 on USB; Demo mode turns off"') + R.button('Connect in demo mode', 'connect-demo', 'title="Opens the simulated analyzer; Demo mode turns on"')}</div></div>`,
          bare ? '' : R.seg('analyzer', 'reconnect', 'Automatic reconnection', [{ v: 'On', label: 'Reconnect automatically' }, { v: 'Off', label: 'Notify only' }], 'reconnect', A.reconnect === 'Off' ? 'A lost analyzer is reported; Connect brings it back.' : 'The app connects again by itself when the analyzer is back. The hookup has to be confirmed again.')],
          [st.connected ? (st.demo ? 'Demo' : 'Connected') : 'Not connected', st.connected ? (st.demo ? 'var(--warn-weak)' : 'var(--ok-weak)') : 'var(--danger-weak)', st.connected ? (st.demo ? 'var(--warn)' : 'var(--ok)') : 'var(--danger)']),
        // 384 kHz, capture only, is the bar's fourth choice (the owner, 19 December 2026), always there: greyed out with
        // the reason until this analyzer's own 384 kHz check has passed in both parts, the way to the check beside it;
        // chosen, it writes what the switch it replaced wrote: the rate, and 384 kHz capture on
        bare ? '' : panel('Analyzer sample rate', 'rate', [R.seg('analyzer', 'rate', 'Analyzer sample rate', [48000, 96000, 192000].map((r) => ({ v: r, label: r / 1000 + ' kHz', patch: { analyzer: { rate: r, capture384: 'Off' } } })).concat([
          c384.available ? { v: 384000, label: C384_CHOICE, tip: 'Measurements reach 172.8 kHz; nothing plays at this rate.', patch: { analyzer: { rate: 384000, capture384: 'On' } } } : { v: 384000, label: C384_CHOICE, off: QA.reDay(c384.words) + '. ' + C384_WHEN }]), 'rate',
          rateHint, A.rate === 384000 ? 'warn' : '', 'repeat(3, minmax(0, 1fr))',
          // (greyed: why, in view under the bar, one plain sentence, the way to the check beside it)
          c384.available ? '' : `<div class="c384-why"><span class="hint">${esc(C384_CHOICE + ' is greyed out: ' + QA.lowerFirst(QA.reDay(c384.words)) + '. ' + C384_WHEN)}</span>${c384.case === 'noAnalyzer' ? '' : R.button('Go to the 384 kHz check', 'c384-go', 'title="The check that makes 384 kHz selectable"')}</div>`),
          // Measured (the default): this unit's own clock time at the rate in use, timed by Characterise's Sample-rate
          // settling time (or a script); the line says the wait in force and where it comes from (QA.rateWaitWords)
          R.sel('analyzer', 'relock', 'Sample-rate settling time', [{ v: 'Measured', label: 'Measured' }, { v: 0, label: 'Don’t wait' }, { v: 20, label: '20 s' }, { v: 45, label: '45 s' }, { v: 60, label: '60 s' }], 'relock',
            QA.rateWaitWords(st.connected ? st.rateWait : null, A), A.demo || A.relock === 'Measured' || A.relock >= 45 ? '' : 'warn')]
          .concat(st.connected && QA.left(st.clockSettling) > 0 ? [R.txt('Sample clock', 'Settling after the rate change: ' + QA.leftSecs(st.clockSettling) + ' s to go', 'var(--warn)', 'relock')] : [])),
        panel('384 kHz check', 'check384', c384Rows()),
        bare ? '' : panel('Generator safety', 'ceiling', [R.txt('Generator level limit', ceilLine(), QA.ceiling() > 0 ? 'var(--warn)' : 'var(--text)', 'ceiling'),
          R.sel('analyzer', 'outRange', 'Generator output range', [{ v: 'Auto', label: 'Auto' }, { v: -12, label: '−12 dBV, pinned' }, { v: -2, label: '−2 dBV, pinned' }, { v: 8, label: '+8 dBV, pinned' }, { v: 18, label: '+18 dBV, pinned' }], 'out_range',
            A.outRange === 'Auto' ? 'Lowest output noise for each signal; the relay clicks when it changes.' : 'Stays on ' + (A.outRange > 0 ? '+' : '') + A.outRange + ' dBV: no clicks in a sweep; a signal that doesn’t fit is refused.'),
          R.seg('analyzer', 'idle', 'Idle output', [{ v: 'Off', label: 'Generator off' }, { v: 'Keep playing', label: 'Generator on' }], 'idle', A.idle === 'Off' ? 'Silent whenever nothing is measuring: the safe choice.' : 'The Level & distortion tone carries on after a run; the output pill stays red.', A.idle === 'Off' ? '' : 'warn')]),
        bare ? '' : panel('Analyzer settling', 'settle', [R.sel('analyzer', 'settle', 'Range settling time', [{ v: 'Measured', label: 'Measured' }, { v: 0.1, label: '0.1 s' }, { v: 0.3, label: '0.3 s' }, { v: 1, label: '1 s' }, { v: 2, label: '2 s' }], 'settle',
          A.settle === 'Measured' ? '1.5 times this unit’s attenuator release time, and at least 0.3 s. The Analyzer baseline sequence measures the release time. Until then, the wait is 1.5 s.'
            : A.settle <= 0.1 ? 'Quick; the DC is still settling, which shows below 20 Hz.' : A.settle <= 0.3 ? 'Enough for audio-band results.' : 'For noise results down to a few hertz.'),
          R.txt('Range change to 0 dBV', 'From +24 dBV or above: through +6 dBV, 100 ms there, against a burst', 'var(--text-2)', 'burst')]),
        panel('Demo mode', 'demo', [R.seg('analyzer', 'demo', 'Demo mode', [{ v: false, label: 'Off' }, { v: true, label: 'On' }], 'demo', A.demo ? 'Everything runs against a simulated analyzer' + (bare ? '.' : ', with the device chosen below on its outputs.') : 'The real analyzer on USB.')]
          .concat(A.demo && !bare ? [R.sel('analyzer', 'demoDevice', 'Demo device', ['Loopback', 'Line stage', 'Push-pull amp', 'Single-ended amp', 'Feedback loop', 'Loudspeaker driver'].map((v) => ({ v, label: { 'Loopback': 'Loopback', 'Line stage': 'Valve line stage', 'Push-pull amp': 'Push-pull amplifier', 'Single-ended amp': 'Single-ended amplifier', 'Feedback loop': 'Feedback loop', 'Loudspeaker driver': 'Loudspeaker driver' }[v] })), 'demo_device',
            { 'Loopback': 'The analyzer’s own results.', 'Line stage': 'A little second harmonic, a low hum, plenty of headroom.', 'Push-pull amp': '20 dB of gain, third harmonic first, about 0.1 % at 1 W and 1 % near 8 W, ripple hum at 120 Hz, an output impedance near 1.1 Ω.', 'Single-ended amp': 'Second harmonic first, about 1 % at 1 W, softer clipping from about 3 W, 3 Ω out, more hum.', 'Feedback loop': 'L over R is its loop gain: Frequency response, Right input as reference, Loop gain on.', 'Loudspeaker driver': 'A 6.5-inch woofer on the impedance jig, for the Impedance page: its |Z| peaks at its resonance, 42 Hz.' }[A.demoDevice] + ' The Project page’s device details follow.')] : [])),
        panel('Diagnostics', 'diagnostics', [R.txt('Diagnostic archive', 'One zip for someone helping: the logs, the settings, the last five runs’ results, the analyzer’s status and calibration, the app’s recent requests and versions. No recordings. Look inside before you send it: it holds your project’s names and notes.', 'var(--text-2)', 'diagnostics'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Make a diagnostics bundle', 'diag-bundle')}</div></div>`,
          R.txt('Glitch detection', 'On Level & distortion and Noise & hum, in continuous mode (Continuous pressed), sharp steps that don’t repeat raise a warning that stays up.', 'var(--text-2)', 'glitches'),
          R.txt('WAV recording', 'On those pages, in continuous mode, Record above their graph writes what the inputs hear to a WAV file.', 'var(--text-2)', 'recorder')]),
        panel('Scripts and the API', 'api_follow', [R.txt('API address', location.origin + '/api/v1', 'var(--text)', 'api', 'On this Mac only. Everything the window does, a script can: the (i) says how.'),
          R.txt('Projects folder', (QA.S.server.app || {}).dataDir || '', 'var(--text-2)', 'api'), R.txt('Version', ((QA.S.server.app || {}).version || '') + ((QA.S.apiInfo || {}).pid ? ' · pid ' + QA.S.apiInfo.pid : ''), 'var(--text-2)', 'api'),
          `<div class="row">${label('Script and sequence runs', 'api_follow', null)}<div class="segs" role="radiogroup" aria-label="Script and sequence runs">${[[true, 'Follow'], [false, 'Stay']].map(([v, l]) => `<button type="button" data-act="pref-follow" data-v="${v}" class="${follows === v ? 'on' : ''}" role="radio" aria-checked="${follows === v}" aria-describedby="s-h-pref-follow">${l}</button>`).join('')}</div><div class="hint" id="s-h-pref-follow">${follows ? 'The window goes to each measurement a script or a sequence starts: you see it run, and its results when it ends; a sequence ends on its last step’s page, its table on the Test sequences page.' : 'The window stays where you are; the progress line still says what runs, and a sequence’s card links each step’s run.'}</div></div>`],
          [follows ? 'Follows' : 'Stays', follows ? 'var(--accent-weak)' : 'transparent', follows ? 'var(--accent)' : 'var(--text-3)']),
        panel('Appearance', 'appearance', [
          `<div class="row">${label('Appearance', 'appearance', null)}<div class="segs" role="radiogroup" aria-label="Appearance">${['dark', 'light', 'auto'].map((v) => `<button type="button" data-act="theme" data-v="${v}" class="${QA.S.ui.theme === v ? 'on' : ''}" role="radio" aria-checked="${QA.S.ui.theme === v}" aria-describedby="s-h-appearance">${{ dark: 'Dark', light: 'Light', auto: 'Auto' }[v]}</button>`).join('')}</div>${hint(QA.S.ui.theme === 'auto' ? 'Follows the Mac’s own appearance.' : 'Stays ' + QA.S.ui.theme + '.', '', 's-h-appearance')}</div>`,
          `<div class="row">${label('Date format', 'appearance', null)}<div class="segs" role="radiogroup" aria-label="Date format" style="grid-auto-flow: row; grid-template-columns: repeat(2, minmax(0, 1fr))">${['Auto', 'ISO', 'Day first', 'Month first'].map((v) => `<button type="button" data-act="dates" data-v="${v}" class="${QA.S.ui.dates === v ? 'on' : ''}" role="radio" aria-checked="${QA.S.ui.dates === v}" aria-describedby="s-h-dates">${{ Auto: 'System setting', ISO: '2026-11-11', 'Day first': '11 Nov 2026', 'Month first': 'Nov 11, 2026' }[v]}</button>`).join('')}</div>${hint('Today is shown as ' + QA.fmtDay(new Date().toISOString(), true) + '.', '', 's-h-dates')}</div>`,
          R.txt('Panels', 'Click a panel’s title to fold it away; the window remembers', 'var(--text-2)', 'appearance')]),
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
        panel('Wiring', 'wiring', [R.seg('path', 'mode', 'Signal path configuration', c.modeOpts, 'wiring', w.mixed ? 'Outputs and inputs wired differently: set each below.' : QA.isDigital(S) ? c.digiHint(w.bal) : w.bal ? 'OUT+ and OUT− to the device; its + and − back to IN+ and IN−.' : 'OUT+ to the device; its output back to IN+, a terminator on IN−.')], [w.mixed ? 'Mixed' : S.path.mode, 'var(--accent-weak)', 'var(--accent)']),
        panel('Generator outputs', 'generator', [w.mixed ? R.seg('path', 'out', 'Generator output configuration', ['Unbalanced', 'Balanced'], 'wiring') : R.txt('Generator output configuration', (w.bal ? 'Balanced' : 'Unbalanced') + ', from Wiring', 'var(--text-2)', 'wiring'),
          R.seg('path', 'chan', 'Generator channels', ['Left', 'Right', 'Both'], 'channels'),
          R.txt('Generator signal', QA.isDigital(S) ? 'nothing from the analyzer: the DAC plays its own signals' : S.thd.wave !== 'Sine' ? 'nothing: listen only' : ((dr) => (dr && !dr.err ? QA.hzShort(S.thd.freq) + ' for ' + dr.text + ' out, the generator set from the gain read first'
            : dr ? QA.hzShort(S.thd.freq) + ', set at the output: ' + dr.err : QA.hzShort(S.thd.freq) + ' at ' + m(lv, 1) + ' dBV at the device'))(QA.drive('thd', S)), 'var(--text)', 'gen_signal'),
          R.txt('Generator output', QA.isDigital(S) ? 'silent while a DAC run plays' : ((dr) => (S.thd.wave === 'Sine' && dr && !dr.err ? 'set from the gain read first, for ' + dr.text + ' out' : c.legText(lv)))(QA.drive('thd', S)), 'var(--text-2)', 'legs'),
          ...(S.session.dut === 'jig' ? [] : [R.inp('path', 'pad', 'External attenuation', 'dB', 'pad', +S.path.pad > 0
            ? 'Every level is the device’s, after the attenuator: the analyzer plays ' + m(+S.path.pad, +S.path.pad % 1 ? 1 : 0) + ' dB more, ' + (+Math.pow(10, +S.path.pad / 20).toPrecision(3)) + ' times the voltage, and can give the device ' + QA.sg(c.outLimit, 1) + ' dBV at most. The hookup check asks whether it is fitted.'
            : '0: nothing between the outputs and the device. For an input that wants millivolts (a phono stage), a resistive attenuator at the device’s end of the lead takes the analyzer’s own hum and noise down with the signal: type what it takes away, in dB (20 for a 20 dB pad).',
            +S.path.pad > 0 ? 'warn' : '')]),
          R.txt('Generator level limit', ceilLine(), QA.ceiling() > 0 ? 'var(--warn)' : 'var(--text-2)', 'ceiling')], [w.bal ? 'Balanced' : 'Unbalanced', w.bal ? 'var(--accent-weak)' : 'transparent', w.bal ? 'var(--accent)' : 'var(--text-3)']),
        panel('Analyzer inputs', 'input', [w.mixed ? R.seg('path', 'in', 'Analyzer input configuration', ['Unbalanced', 'Balanced'], 'measures') : R.txt('Analyzer input configuration', (w.balIn ? 'Balanced' : 'Unbalanced') + ', from Wiring', 'var(--text-2)', 'measures'),
          R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures'),
          // (0.52.0) one value: the one Output & input impedance and Impedance take off their results (their own setting)
          ((zr, ir) => R.txt('Analyzer input impedance', QA.rinWords(zr) + ', each channel' + (ir !== zr ? '; Impedance takes ' + QA.rinWords(ir) : ''), 'var(--text-3)', 'load',
            'The load Output & input impedance takes off its result, chosen on its page: 100 kΩ for a single-ended output, which loads IN+ alone; 200 kΩ for a balanced or floating output across IN+ and IN−.'))(+S.zout.rin, +S.imp.rin),
          R.inp('path', 'extMaxV', 'Divider voltage rating (RMS)', 'V', 'ext_max', S.path.extMaxV > 0 ? (S.path.extL < 0 || S.path.extR < 0 ? 'A level set at the output above ' + S.path.extMaxV + ' V RMS is refused. A sweep stops before a step that would exceed it, or right after one that does. A level set at the generator that exceeds it shows in red after the run.' : 'Counts once a gain before the inputs is negative.') : 'Counts once a gain before the inputs is negative.', '', false, (v) => (v > 0 ? String(v) : '0')),
          partsRow('dividers'),
          R.inp('path', 'extL', 'Probe / preamp gain (L)', 'dB', 'ext_in'), R.inp('path', 'extR', 'Probe / preamp gain (R)', 'dB', 'ext_in',
            S.path.extL || S.path.extR ? 'Results are given at the device: IN L ' + QA.sg(-S.path.extL, 1) + ' dB, IN R ' + QA.sg(-S.path.extR, 1) + ' dB from what the analyzer sees.' : '0: the device connects straight to the inputs. A 10:1 probe or divider is −20; a preamp is positive.')], [w.balIn ? 'Balanced' : 'Unbalanced', w.balIn ? 'var(--accent-weak)' : 'transparent', w.balIn ? 'var(--accent)' : 'var(--text-3)']),
        panel('Generator reference', 'gen_ref', [R.seg('path', 'genUnit', 'Generator level unit', [{ v: 'dBV', label: 'dBV', tip: 'dB against 1 V RMS at the device' }, { v: 'dBrG', label: 'dBrG', tip: 'dB against the generator reference set below' }], 'gen_ref', S.path.genUnit === 'dBrG' ? 'Typed and shown against the reference below; the dBrG reference is ' + m(S.path.genRef, 2) + ' dBV.' : 'Typed and shown in dBV at the device.'),
          R.inp('path', 'genRef', 'dBrG reference', 'dBV', 'gen_ref', QA.volts(S.path.genRef) + ' RMS at the device.'),
          `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Use the Level & distortion run’s level', 'genref-from-run', (QA.S.server.current && QA.S.server.current.thd ? 'title="The level the Level &amp; distortion page’s run played: after a run set at the output, the drive that gave that output"' : 'title="No Level &amp; distortion run yet: run it first" disabled'))}</div></div>`]),
        panel('Pin assignments', 'pins', pins.map((p) => R.txt(p[0], p[1], '', 'pins'))),
        panel('Device under test', 'dut', [R.txt('Connected DUT', dut, 'var(--text)', 'session_dut', 'Set on the Project page.'), R.txt('High voltage', 'Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated for it.', 'var(--warn)', 'dut')]),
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
    const countIn = tvf && F.pts === 'N' ? nest(R.inp('tvf', 'count', '', '', null, 'From 2 to 400.'), 'Sweep points') : '';
    const lh = c.levelHint(top);
    const outside = tvf && F.source === 'Outside source';
    // (the sweep's own source: on the page it is one of the four choices of the Signal source row above, sweepSource;
    // in the sequence editor, where a step sets tvf.source alone and the project's source is not the step's, its own row)
    const srcRow = cr ? [R.seg('tvf', 'source', 'Signal source', ['The analyzer', 'Outside source'], 'st_outside', outside ? 'A test record, CD, tape or DAC plays them; the analyzer only listens, and records each new tone once it holds steady.' : 'The analyzer plays each tone and measures it.')] : [];
    // (a DAC run takes AES17's grid from 20 Hz to the band edge, adding to a list of your own (app.dacsource,
    // SWEEP_WHOLE_WORDS and SWEEP_ADDED_WORDS say it in the run): no count of the analogue plan's tones for it)
    const dp = tvf ? QA.dacPlan('tvf', S, cr) : null, dpBad = !!(dp && dp.refused);
    const ptsHint = tvf && QA.isDigital(S) ? QA.dacCounted(dp, QA.dacPointsHint(F, S.dac, true))
      : n ? n + ' tones: ' + plan.slice(0, 4).map((x) => QA.hzShort(x)).join(', ') + (n > 4 ? ' …' : '') : ownPts ? 'Check the list.' : 'Check Start frequency and Stop frequency' + (F.pts === 'PPO' || F.pts === 'N' ? ', and the number: 400 steps at most.' : '.');
    const planRows = tvf ? (ownPts ? [] : startStop('tvf')).concat([
      R.sel('tvf', 'pts', 'Sweep points', ptsOpts, 'points', ptsHint, (QA.isDigital(S) ? !dpBad : n) ? '' : 'bad', countIn)],
      F.pts === 'PPO' ? [R.inp('tvf', 'perOct', 'Points per octave', '', 'points', 'From 1 to 96.')] : [],
      ownPts ? [R.inp('tvf', 'list', 'Frequencies', 'Hz', 'points', QA.parseList(F.list) ? (QA.isDigital(S) ? QA.dacCounted(dp, QA.dacPointsHint(F, S.dac, true) + ' Commas or spaces between them; k for thousands.') : 'Played in this order. Commas or spaces between them; k for thousands.') : 'Something in the list isn’t a number.', QA.parseList(F.list) ? '' : 'bad', !QA.parseList(F.list))] : [
        (isoDac('tvf') || F.pts === 'ISO' || F.pts === 'ISO3' ? offRow(R.seg('tvf', 'spacing', 'Spacing', ['Log', 'Linear'], 'spacing', isoDac('tvf') && S.dac.format === 'DSD' ? 'Not used by a DAC run playing DSD: its own octave points.' : F.pts === 'Custom' ? 'Not used: your list is played as written.' : 'Not used: the ISO frequencies are log-spaced already.')) : R.seg('tvf', 'spacing', 'Spacing', ['Log', 'Linear'], 'spacing', F.pts === 'ISO' || F.pts === 'ISO3' ? 'The ISO frequencies are log-spaced already.' : F.spacing === 'Log' ? 'Equal steps per octave.' : 'Equal steps in hertz.'))]) : [];
    const sweepRows = tvf ? srcRow.concat(ownPts ? [] : startStop('tvf')).concat([
      R.sel('tvf', 'pts', 'Sweep points', ptsOpts, 'points', ptsHint, (QA.isDigital(S) ? !dpBad : n) ? '' : 'bad', countIn),
      R.seg('tvf', 'emph', 'Generator EQ', [{ v: 'None', label: 'Flat' }, { v: 'RIAA inv', label: 'Inverse RIAA' }], 'fr_emph', F.emph === 'RIAA inv' ? 'As a cartridge sends it, for a phono stage: the level set is the level at 1 kHz.' : 'The same level at every frequency.')],
      F.pts === 'PPO' ? [R.inp('tvf', 'perOct', 'Points per octave', '', 'points', 'From 1 to 96.')] : [],
      ownPts ? [R.inp('tvf', 'list', 'Frequencies', 'Hz', 'points', QA.parseList(F.list) ? (QA.isDigital(S) ? QA.dacCounted(dp, QA.dacPointsHint(F, S.dac, true) + ' Commas or spaces between them; k for thousands.') : 'Played in this order. Commas or spaces between them; k for thousands.') : 'Something in the list isn’t a number.', QA.parseList(F.list) ? '' : 'bad', !QA.parseList(F.list))] : [
      (isoDac('tvf') || F.pts === 'ISO' || F.pts === 'ISO3' ? offRow(R.seg('tvf', 'spacing', 'Spacing', ['Log', 'Linear'], 'spacing', isoDac('tvf') && S.dac.format === 'DSD' ? 'Not used by a DAC run playing DSD: its own octave points.' : F.pts === 'Custom' ? 'Not used: your list is played as written.' : 'Not used: the ISO frequencies are log-spaced already.')) : R.seg('tvf', 'spacing', 'Spacing', ['Log', 'Linear'], 'spacing', F.pts === 'ISO' || F.pts === 'ISO3' ? 'The ISO frequencies are log-spaced already.' : F.spacing === 'Log' ? 'Equal steps per octave.' : 'Equal steps in hertz.'))], [
      ...c.driveRows('tvf')]).concat(dr && F.emph !== 'RIAA inv' ? [R.seg('tvf', 'regulate', 'Output regulation', ['Off', 'On'], 'st_regulate', F.regulate === 'On' ? 'At each step the generator is moved until the output is back within 0.1 dB of the target, up to the ceiling: for a device whose gain changes across the band.' : 'The generator stays where the probe at 1 kHz set it: the output follows the device’s response.')] : []).concat(dr ? [R.seg('tvf', 'approach', 'Generator level increments', ['Normal', 'Careful'], 'st_approach', F.approach === 'Careful' ? 'Every move up from the probe’s acquisition at 1 kHz on, 1 dB at most an acquisition, and a step near the limit far from every frequency read played under its level first: for an expander, a gate or a limiter. Many more acquisitions.' : 'Each move up sized by the acquisitions so far: for a device whose gain doesn’t change with the level.')] : []).concat(dr ? [] : [R.inp('tvf', 'level', 'Generator level', 'dBV', 'gen_level', lh[0], lh[1], top > 0, (v) => m(v, 1))])
      : [R.inp('tvl', 'freq', 'Generator frequency', 'Hz', 'st_freq', 'Every step at ' + QA.hzShort(F.freq) + '.'),
        ...c.driveRows('tvl'),
        // (a list of one's own: the field inside the Levels row, after Level control, which says what the levels are)
        R.seg('tvl', 'plan', 'Sweep levels', [{ v: 'Steps', label: 'Uniform steps' }, { v: 'Custom', label: 'Custom list' }], 'st_levels', F.plan === 'Custom' ? 'Each level you type once, lowest first.' : 'From one level to another, so many dB apart.', '', '',
          F.plan === 'Custom' ? nest(R.inp('tvl', 'list', '', dr ? dr.unit : 'dBV', null, n ? n + ' levels' + (dr ? ', fewer if the gain puts the top ones above the ' + QA.ceilingText() + ' ceiling.' : top > 0 ? ': the top one is above 0 dBV, the most a level typed here may be.' : '.') : 'Check the list: numbers' + (dr ? ' above 0' : '') + ', with commas or spaces between them.', n && !(top > 0) ? '' : 'bad', !n || top > 0), 'Level list') : '')].concat(dr || F.plan === 'Custom' ? [] : [
        R.inp('tvl', 'from', 'Start generator level', 'dBV', 'gen_level', '', '', false, (v) => m(v, 1)),
        R.inp('tvl', 'to', 'Stop generator level', 'dBV', 'gen_level', top > 0 ? QA.over0() : isFinite(top) ? 'Up to ' + vt(top) + ' RMS at the device.' : '', top > 0 ? 'bad' : '', top > 0, (v) => m(v, 1))], [
        ...(F.plan === 'Custom' ? [] : [R.inp('tvl', 'step', 'Step size', 'dB', 'st_step', n ? n + ' levels' + (dr ? ', fewer if the gain puts the top ones above the ' + QA.ceilingText() + ' ceiling.' : '.') : 'Check the step.', n ? '' : 'bad')]),
        R.seg('tvl', 'stopAt', 'THD+N stop threshold', [{ v: 'Off', label: 'Off' }, { v: 1, label: '1 %' }, { v: 3, label: '3 %' }, { v: 10, label: '10 %' }], 'st_stop',
          F.stopAt === 'Off' ? (dr ? 'Runs to the end whatever the distortion: for an amplifier, a stop at 3 % or 10 % spares it hard clipping.' : 'Runs to the end whatever the distortion.') : 'Stops at the first step above ' + F.stopAt + ' % (' + m(20 * Math.log10(F.stopAt / 100), 0) + ' dB), before the device clips hard.', dr && F.stopAt === 'Off' ? 'warn' : '')]);
    const showOpts = ((QA.S.schema && QA.S.schema.groups[kind].show.choices) || ['THD+N']).map((v) => ({ v, label: QA.VIEW_WORDS[v] || v }));
    const showHint = { 'THD+N': 'Solid THD+N, dashed THD, per channel.', Level: 'The level at each input, per step.', Gain: 'Each step’s level against the generator, in dB.', 'Output level': 'Output against input: a straight line until the device compresses.', Linearity: 'How far the gain at each level departs from the gain where the sweep is cleanest: 0 is a straight line. Compression or clipping reads below 0 near the top.', Noise: 'The noise while the tone plays, as a level, beside the floor with the generator off: noise that rises with the signal shows as a gap.', Phase: 'How far each frequency is shifted, the analyzer’s own delay removed.', SNR: 'The tone against the noise in the band, harmonics left out.', Harmonics: 'H2 to H5 one by one, H6 to H10 together, and the noise: which one rises first.', 'Even and odd': 'The even harmonics together and the odd ones together: asymmetry against symmetric bending.', 'Harmonics, normalised': 'H2 to H5, each corrected for the device’s own gain at its frequency.', 'THD, normalised': 'THD with each harmonic corrected for the device’s own gain at its frequency: a roll-off above the band no longer hides distortion.' }[F.show];
    if (QA.isDigital(S)) {
      // a DAC plays the sweep: of this panel it reads the frequencies alone (a level sweep, none); its levels are the test's
      const levels = R.txt('Levels', 'Set by this test, from the maximum input level', 'var(--text-2)', 'stepped');
      return [panel('Sweep', 'stepped', (tvf ? planRows : []).concat([levels]), time ? [time] : null)].concat(
        [panel('Each step', 'stepped', [c.rangeRow(kind, sig), c.fftRowOf ? c.fftRowOf(kind) : R.sel(kind, 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(F.fft))]),
          c.bandPanel(kind), panel('Display', 'st_show', [R.sel(kind, 'show', 'Graph', ((QA.S.schema && QA.S.schema.groups[kind].show.choices) || ['THD+N']).map((v) => ({ v, label: QA.VIEW_WORDS[v] || v })), 'st_show')])]);
    }
    const panels = [
      panel('Sweep', 'stepped', sweepRows.concat([(() => {
        const l = QA.parseList(F.nest), k = l ? l.length : 0, unit = tvf ? (dr ? dr.unit : 'dBV') : 'Hz';
        return R.inp(kind, 'nest', tvf ? 'Nested sweep levels' : 'Nested sweep frequencies', unit, 'st_nest',
          !l ? 'Something in the list isn’t a number.' : k > 4 ? 'Four at most.' : k ? (k + 1) + ' sweeps from one Run: ' + (k > 1 ? 'these' : 'this one') + ' first, then the one above; the earlier ones are overlaid on the last.' : 'Empty: one sweep. A list (' + (tvf ? (dr ? (dr.unit === 'W' ? '1, 10, 50' : '1, 2.83, 10') : '-20, -10') : '100, 10k') + ') runs a family of them.',
          !l || k > 4 ? 'bad' : '', !l || k > 4);
      })()], c.outRows(top, '', !tvf)), time ? [time] : null),
      panel('Each step', 'stepped', [c.rangeRow(kind, sig), c.dwellRow(kind), c.settleRow(kind),
        R.seg(kind, 'floor', 'Noise-floor trace', ['On', 'Off'], 'sweep_floor', F.floor === 'On' ? 'After the sweep the generator goes silent and the noise is read on each range used: the grey dots.' : 'Skipped.'),
        R.sel(kind, 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(F.fft)),
        ...(tvf ? [R.seg('tvf', 'fftMode', 'FFT size mode', ['Fixed', 'Adaptive'], 'st_adapt', F.fftMode === 'Adaptive' ? (() => { const big = plan.filter((f) => QA.adaptN(f, F.fft) > F.fft); return big.length ? big.length + ' low step' + (big.length > 1 ? 's use' : ' uses') + ' a longer block, up to ' + Math.round(QA.adaptN(plan[0], F.fft) / 1024) + 'k: their harmonics stand apart.' : 'Every step resolves its harmonics at this size already.'; })() : 'The same size at every step.')] : []),
        R.sel(kind, 'avg', 'Averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: v === 1 ? '1: none' : String(v) })), 'st_avg', F.avg > 1 ? F.avg + ' blocks a step, their spectra averaged: a steadier floor, ' + F.avg + ' × the time.' : 'One block a step.'),
        c.winRow(kind, c.winHint(F.win), '', tvf && F.fftMode === 'Adaptive' ? Math.max(...plan.map((f) => QA.adaptN(f, F.fft))) : 0), R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
      c.bandPanel(kind),
      panel('Display', 'st_show', [R.sel(kind, 'show', 'Graph', showOpts, 'st_show', showHint),
        R.seg(kind, 'dist', 'Distortion unit', tvf ? ['dB', '%'] : ['dB', '%', 'dBV'], 'st_dist', F.dist === '%' ? 'Percent on a log axis: a decade every 20 dB.' : F.dist === 'dBV' ? 'THD+N and THD as levels in dBV at the inputs, not ratios: noise is a flat line, distortion rises with the level.' : 'dB against the tone.')].concat(tvf ? [] : [
        R.sel('tvl', 'xAxis', 'X-axis', ['As set', 'Generator level', 'Output level', 'Output volts', 'Output watts'], 'st_xaxis',
          F.show === 'Output level' ? 'Output level is always drawn against the generator.' : F.xAxis === 'Output watts' && !(S.session.load > 0) ? 'Watts need the load, named on the Project page: volts until then.' : { 'As set': 'As Level control set the levels: the generator’s level, or the device’s output.', 'Generator level': 'dBV at the device’s input.', 'Output level': 'dBV at the device’s output, each channel’s own.', 'Output volts': 'Volts RMS at the output, log.', 'Output watts': 'Watts into the load, log.' }[F.xAxis])]).concat([R.txt('Sweep data', 'In “Sweep data”, above the graph: both channels', 'var(--text-2)', 'steps_table')])),
    ];
    if (!outside) return panels;
    // the tones come from outside: what to listen for, each step's reading, and a test file of this sweep's tones
    const LEAKY = ['Rectangle', 'Bartlett', 'Hamming', 'Hann', 'Flat top'], need = QA.outsideNeed(F), leaky = LEAKY.indexOf(F.win) >= 0, calm = QA.winLeastLeak('tvf', LEAKY);
    const short = +F.fileTone < need;
    return [
      panel('Sweep', 'st_outside', srcRow.concat([
        R.inp('tvf', 'listen', 'Acquisition timeout', 's', 'st_outside', 'Start the source just before or after Run.'),
        R.inp('tvf', 'quiet', 'Silence timeout', 's', 'st_outside', 'Once a tone has been recorded, this much silence ends the sweep.'),
        R.inp('tvf', 'silence', 'Silence threshold', 'dBV', 'st_outside', 'Above the hum and hiss between the tones, below the tones themselves.'),
        R.inp('tvf', 'ref', 'Reference frequency', 'Hz', 'st_outside', 'Gain is each tone’s level against that tone’s: the response.'),
        R.txt('Minimum tone duration', m(need, 1) + ' s or more: shorter ones are passed over, and one that ends is cut where it ended (the next tone, or silence, is never read into it). A smaller FFT size or fewer averages need less.', 'var(--text-2)', 'st_outside')]),
        ['up to ' + QA.secs(+F.listen)]),
      panel('Each step', 'stepped', [c.rangeRow('tvf'),
        R.sel('tvf', 'fft', 'FFT size', c.fftOpts([8192, 16384, 32768, 65536, 131072]), 'fft', c.fftHint(F.fft)),
        R.sel('tvf', 'avg', 'Averages', [1, 2, 4, 8, 16].map((v) => ({ v, label: v === 1 ? '1: none' : String(v) })), 'st_avg', F.avg > 1 ? F.avg + ' blocks a step, their spectra averaged: each tone must last longer.' : 'One block a step.'),
        R.seg('tvf', 'fit', 'Resample to FFT bin', [{ v: 'Resample', label: 'On' }, { v: 'Window', label: 'Off' }], 'fit_resample', F.fit === 'Window' ? 'Each step as it is, through the window below.' : 'Each step resampled onto a bin, as the analyzer’s own tones are, then read through the window below.'),
        c.winRow('tvf', F.fit === 'Window' && leaky ? 'An outside source’s tones fall between the bins, and this window’s skirts read as noise: ' + (calm ? 'choose ' + calm + ', recommended' + (WIN_JOBS[calm] ? ' for ' + WIN_JOBS[calm] : '') + '.' : 'choose a window whose skirts fall further.') : F.fit !== 'Window' && F.win === 'Rectangle' ? 'No window at all: the inputs’ drift and hum then spread over the band. Hann leaks nothing of a tone on a bin.' : c.winHint(F.win), (F.fit === 'Window' && leaky) || (F.fit !== 'Window' && F.win === 'Rectangle') ? 'warn' : ''),
        R.txt('Analyzer input connections', c.inText, 'var(--text-2)', 'measures')]),
      panels[2], panels[3],
      panel('Test file', 'st_testfile', planRows.concat([
        R.seg('tvf', 'fileRate', 'Test file: sample rate', [44100, 48000, 96000, 192000].map((v) => ({ v, label: (v / 1000) + ' kHz' })), 'st_testfile', +F.fileRate === 44100 ? 'A CD’s rate.' : 'The tones above ' + QA.hzShort(0.45 * F.fileRate) + ' are left out.'),
        R.seg('tvf', 'fileBits', 'Test file: word length', [{ v: 16, label: '16' }, { v: 24, label: '24' }], 'st_testfile', +F.fileBits === 16 ? 'A CD’s; dithered.' : 'Dithered.'),
        R.inp('tvf', 'fileTone', 'Tone duration', 's', 'st_testfile', short ? 'Shorter than the ' + m(need, 1) + ' s this sweep needs to record a tone.' : 'Long enough: this sweep needs ' + m(need, 1) + ' s.', short ? 'bad' : ''),
        R.inp('tvf', 'fileGap', 'Inter-tone interval', 's', 'st_testfile', 'A gap marks each tone as new, even at one frequency.'),
        R.inp('tvf', 'fileLevel', 'Test file: level', 'dBFS', 'st_testfile', 'The sine’s peak against full scale.'),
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
    if (!QA.isMeas(pg)) return columnOf(pg);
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
    const fresh = (suppress) => {
      chg = { items: {}, list: items, claimed: {}, folded: {}, unusedIds: {}, suppress: suppress || {}, ref, busy: QA.jobActive(st.job) && st.job.kind === 'recipe' };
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
      return (QA.pages && QA.pages.nextRun ? QA.pages.nextRun(pg) : '') + changedTop(pg) + body;
    } finally {
      chg = null;
    }
  };
  // The card at the top of a measurement's column, there only while settings differ from this run: how many (every
  // changed row, folded or not, and every change with no row here), where they are, and Undo all, which puts back each of
  // them but those a recipe's step set; under it, a row for each change this column has no row for: its name, where it is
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
    const n = list.length, recipes = list.filter((it) => it.recipe), own = list.filter((it) => !it.recipe);
    // the recipes that set any of them, by name and step (said in the card, where its row may be folded or listed)
    const names = recipes.map((it) => String(it.recipe).replace(/^Set by the sequence /, '')).filter((v, i, x) => x.indexOf(v) === i);
    const byWords = recipes.length ? ', ' + recipes.length + ' by the sequence ' + names.join('; ') : '';
    const lost = list.filter((it) => !chg.claimed[it.id]), onRows = n - lost.length;
    const folded = list.filter((it) => chg.claimed[it.id] && chg.folded[it.id]).length;
    // (its count a button where there is a row or a fold to go to: each press brings the next into view; plain words when
    // every change is in the card. The line wraps before "since", never inside a word)
    const countWords = `${n} setting${n === 1 ? '' : 's'} changed`;
    const count = `<span class="chg-n">${onRows ? `<button type="button" class="chg-go" data-act="chg-show" data-tip="Show the next changed setting in this column" aria-label="${countWords}: show the next">${countWords}</button>` : `<b>${countWords}</b>`} <span class="nw">since ${chg.ref.since}</span>${esc(byWords)}</span>`;
    // Undo all: its hover line says when it moves the readings on the page (a change in them goes back with it)
    const moves = own.some((it) => it.kind === 'applied' && it.inReadings !== false);
    const dflt = own.filter((it) => it.recorded === false).length;
    const allTip = (own.length === 1 && n === 1 ? (dflt ? 'Put it back to its default' : 'Put it back as ' + chg.ref.had)
      : (recipes.length ? 'Put back the ' + own.length + ' not set by the sequence' : 'Put all ' + n + ' back as ' + chg.ref.hadThem)
        + (dflt ? ', ' + dflt + ' to ' + (dflt === 1 ? 'its default' : 'their defaults') : '')) + (moves ? ', results too' : '');
    const all = chg.busy ? '<span class="chg-busy">No undo while a sequence runs</span>'
      : !own.length ? '' : `<button type="button" class="chg-all" data-act="revert-all" data-tip="${esc(allTip)}" aria-describedby="${QA.tipId(allTip)}">${recipes.length ? 'Undo the other ' + own.length : n === 1 ? 'Undo' : 'Undo all'}</button>`;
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
    return `<div class="chg-box" role="group" aria-label="${esc('Changed since ' + chg.ref.since)}"><div class="chg-line">${count}<span class="chg-acts">${all}${QA.infoBtn('changed', 'About changed settings')}</span></div>${allErr ? `<div class="hint bad" role="alert">${esc(allErr)}</div>` : ''}${say ? `<div class="chg-say">${esc(say)}</div>` : ''}${rows.join('')}</div>`;
  };
  function columnOf(pg) {
    // each page a DAC can play [design 12.7]: where its signal comes from, first
    let own = pages[pg](common());
    // (a DSD run of Out of band or Low-level signals plays the DSD set of its own: nothing of the page's Measure is read)
    const dsd = QA.isDigital(S) && S.dac.format === 'DSD';
    const noDsd = dsd && (pg === 'nmod' || pg === 'jtest');              // (app/dacsource.py refuses DSD on these two)
    const unused = QA.isDigital(S) && (dsd && DSD_UNUSED[pg] ? DSD_UNUSED[pg] : DAC_UNUSED[pg]);
    // (a page only the analyzer's generator plays, on a converter project: none of its settings is read there; kept, one
    // line that says so, opened on demand)
    const notHere = QA.isDigital(S) && (QA.present && QA.present.NOT_ON_DAC ? QA.present.NOT_ON_DAC : ['fr', 'zout', 'imp', 'cmrr']).indexOf(pg) >= 0;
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
      // (nothing of the page is read, as nothing of it runs in DSD: its panels kept, folded under the reason)
      own = [`<details class="panel-unused"${QA.foldAttrs('panel-unused:' + pg + ':dsd')}><summary>No DSD form of this page: choose PCM on the DAC page</summary>${unclaimed(own.join(''), 'No DSD form of this page')}</details>`];
    } else if (unused) {
      // the panels a DAC run does not read (it plays its own signal, at the DAC page's level, band and ranges): kept, one
      // line that says so, opened on demand
      const key = (h) => { const tp = (/^<div class="panel[^"]*" data-panel="([^"]*)"/.exec(h) || [])[1], ti = (/<b>([^<]*)<\/b>/.exec(h) || [])[1]; return tp + '|' + ti in unused ? tp + '|' + ti : tp; };
      const off = own.filter((h) => key(h) in unused);
      // (each panel by its own title, whole; "a DSD run" where the DSD set is what leaves them unread)
      const title = (h) => { const m = /<b>([^<]*)<\/b>/.exec(h); return m ? m[1] : esc(unused[key(h)]); };     // (as the panel has it, escaped once)
      // (the DAC check page: what the check itself does not read, said of the check)
      if (off.length) own = own.filter((h) => !(key(h) in unused)).concat([`<details class="panel-unused"${QA.foldAttrs('panel-unused:' + pg + ':off')}><summary>${pg === 'dac' ? 'Not used by the DAC check' : 'Settings a ' + (dsd && DSD_UNUSED[pg] ? 'DSD' : 'DAC') + ' run does not take'}: ${off.map(title).join(', ')}</summary>${unclaimed(off.join(''), pg === 'dac' ? 'Not used by the DAC check' : 'Settings a ' + (dsd && DSD_UNUSED[pg] ? 'DSD' : 'DAC') + ' run does not take')}</details>`]);
    }
    return (S.dac && QA.DAC_CAPABLE.indexOf(pg) >= 0 ? [signalPanel(pg)] : []).concat(own).concat((QA.S.server.presets || {})[pg] && S[pg] ? [presetPanel(pg)] : []).join('');
  }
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
    trend: { trend: 'Generator', band: 'Bandwidth & weighting', trend_show: 'Graph' },
    tvf: { 'stepped|Each step': 'Each step', band: 'Bandwidth & weighting', st_show: 'Display' },
    tvl: { 'stepped|Each step': 'Each step', band: 'Bandwidth & weighting', st_show: 'Display' },
    xtalk: { 'stepped|Each step': 'Each step', 'stepped|Analyzer input': 'Analyzer input', 'xtalk|Undriven channel': 'Undriven channel' } };
  // The creator's step (app/ui/js/creator.js): the measurement's own panels, drawn by the same renderers as its page,
  // over the settings the step would run with (c.S: the app's defaults, then its own values). While
  // they are drawn QA.settings() is those settings, so every hint and estimate reads the step. Then Other settings: any
  // run or analysis setting no panel showed (a conditional one only when the step sets it).
  function creatorPanels(pg, c) {
    const real = QA.settings;
    cr = c;
    cr.shown = {};
    S = c.S;
    results = null;
    QA.settings = () => c.S;
    try {
      if (!pages[pg] || !S[pg]) return '';
      const out = pages[pg](common());
      const sch = (QA.S.schema && QA.S.schema.groups[pg]) || {}, own = ((c.own || {})[pg]) || {};
      const rest = Object.keys(sch).filter((k) => (sch[k].kind === 'run' || sch[k].kind === 'analysis') && !cr.shown[k] && (!sch[k].conditional || Object.prototype.hasOwnProperty.call(own, k)));
      const row = (k) => {
        const f = sch[k], lbl = f.label || k;
        if (f.type === 'enum') return R.sel(pg, k, lbl + (f.unit ? ', ' + f.unit : ''), (f.choices || []).map((x) => ({ v: x, label: QA.termChoice(pg, k, x) })), f.topic);      // the tile's word: SNR
        if (f.type === 'bool') return R.seg(pg, k, lbl, [{ v: true, label: 'On' }, { v: false, label: 'Off' }], f.topic);
        return R.inp(pg, k, lbl, f.type === 'number' ? f.unit || '' : '', f.topic);
      };
      if (rest.length) out.push(panel('Other settings', 'recipe_creator', rest.map(row)));
      if (cr.dac) {                                    // (a step that runs with a DAC reads the DAC page's settings: the same rows as there)
        cr.dacRows = true;
        out.push(panel('Format', 'dac_format', formatRows()), panel('Acquisition', 'dac_capture', captureRows(true).concat(analysisRows())));
      }
      return out.join('');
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
    return panel('Presets', 'presets', rows.concat([
      `<div class="row"><label class="rl" for="pName">Name</label><div class="field"><input type="text" id="pName" data-ui="pName" aria-describedby="s-h-preset-name" value="${esc(ui.pName || '')}" placeholder="${QA.isDigital(S) ? 'for example, 44.1 kHz, sharp filter' : 'for example, 1 W into 8 Ω'}" maxlength="60" autocomplete="off" spellcheck="false"></div>${hint(list.some((p) => p.name === typed) ? 'There is one of that name: saving replaces it.' : list.length ? '' : 'This page’s settings and its limit, under a name, for this project and any other.', '', 's-h-preset-name')}</div>`,
      `<div class="row"><div style="display: flex; gap: 8px; flex-wrap: wrap">${R.button('Save these settings', 'preset-save', 'title="Save this page’s settings under the name"')}</div></div>`]));
  }
})();
