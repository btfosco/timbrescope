'use strict';
// The readings tiles: per channel, from the results the API returns, in the units the Display panel chooses.
(() => {
  const QA = window.QA, esc = QA.esc, m = QA.m, sg = QA.sg;
  const DASH = '—';
  const ok = (v) => v !== null && v !== undefined && isFinite(v);   // a figure that can be printed (graph.js has its own)
  // a noise density printed no finer than it is known: rounded to the smallest power of ten at least a tenth of its 95 %
  // half-width (140 for ±87, 142 for ±8); with no half-width (a run kept before it was given), three significant
  // figures. readings.py's density_text is the same rule.
  QA.density = (v, hw) => {
    if (!ok(v)) return DASH;
    if (v === 0) return m(0, 0);
    const e = ok(hw) && hw > 0 ? Math.ceil(Math.log10(hw / 10) - 1e-9) : Math.floor(Math.log10(Math.abs(v))) - 2, st = Math.pow(10, e);
    return m(Math.floor(v / st + 0.5) * st, Math.max(0, -e));
  };

  // A pass that covers some channels only (IMD, Crosstalk: a channel whose range straddles the limit isn't graded, the
  // verdict's unsure): {on: 'R', off: 'L', why: its words}, else null. engine.partly_graded is the same rule: a PASS that
  // covered only the graded channel read as the run's.
  QA.partlyGraded = (v) => {
    if (!v || !v.pass || !v.unsure) return null;
    const on = ['L', 'R'].filter((c) => c in (v.perChannel || v.values || {})).join(''), off = ['L', 'R'].filter((c) => c in v.unsure);
    return on && off.length ? { on, off: off.join(''), why: off.map((c) => v.unsure[c]).join(' ') } : null;
  };

  // -- units: the engine returns dBV at the inputs; the window shows dBV, dBu, V or dBr, less any external gain --------------
  QA.unitOff = (S, res, meas) => {
    const eg = isFinite(S.extGain) ? S.extGain : 0;
    if (S.units === 'dBu') return 2.2185 - eg;
    if (S.units === 'W') { const r = QA.loadOf(res); return (r > 0 ? -10 * Math.log10(r) : 0) - eg; }   // dBW into the run's load
    if (S.units === 'dBr') {
      if (S.dbrRef === 'Typed' || meas === 'noise') return -(isFinite(S.dbrVal) ? S.dbrVal : 0) - eg;
      // against the left channel's tone as measured: both sides of the ratio lose the gain, so it takes nothing off
      const ref = res && res.channels && res.channels.L ? res.channels.L.level : 0;
      return -(isFinite(ref) ? ref : 0);
    }
    return -eg;
  };
  // The load named on the Project page, ohms (0: none), for watts
  QA.loadOhms = () => { const s = QA.settings().session || {}; return s.dut === 'device' && +s.load > 0 ? +s.load : 0; };
  // The load a run was made with (its results say), else today's: watts for a run on show are its own, whatever the Project page says now
  QA.loadOf = (res) => (res && +res.loadOhms > 0 ? +res.loadOhms : res && res.loadOhms === null ? 0 : QA.loadOhms());
  // The sample rate a run was made at (its results say), else the analyzer's now
  // the target curve a response was read against, in words: null when flat
  QA.riaaCurve = (res) => (res && String(res.target || '').indexOf('RIAA') === 0 ? (String(res.target).indexOf('RIAA + IEC') === 0 ? 'the RIAA + IEC curve' : 'the RIAA curve') : null);
  QA.rateOf = (res) => (res && +res.fs > 0 ? +res.fs : QA.rate ? QA.rate() : 48000);
  QA.watts = (w) => (w >= 1 ? [m(w, w >= 100 ? 1 : 3), 'W'] : w >= 1e-3 ? [m(w * 1e3, 3), 'mW'] : w >= 1e-6 ? [m(w * 1e6, 3), 'µW'] : w >= 1e-9 ? [m(w * 1e9, 3), 'nW'] : [m(w * 1e12, 3), 'pW']);
  QA.fmtLevel = (dbv, S, res, meas) => {
    if (dbv === null || dbv === undefined || !isFinite(dbv)) return [DASH, S.units === 'V' ? 'V' : S.units, ''];
    const off = QA.unitOff(S, res, meas);
    if (S.units === 'W') {
      if (!QA.loadOf(res)) return [DASH, 'W', res && res.loadOhms === null ? 'the run named no load' : 'name the load first'];
      const w = Math.pow(10, (dbv + off) / 10);
      return QA.watts(w).concat([m(dbv + off, 1) + ' dBW']);
    }
    // the small figure is the same level in dBV: less the external gain, as the large one is (never the analyzer's beside an input-referred one)
    const ref = dbv - (isFinite(S.extGain) ? S.extGain : 0);
    if (S.units === 'V') {
      const v = Math.pow(10, (dbv + off) / 20);
      return v >= 1 ? [v.toFixed(4), 'V', m(ref, 3) + ' dBV'] : v >= 0.001 ? [(v * 1000).toFixed(3), 'mV', m(ref, 3) + ' dBV'] : [(v * 1e6).toFixed(3), 'µV', m(ref, 1) + ' dBV'];
    }
    const sub = S.units === 'dBV' ? QA.volts(dbv + off) : m(ref, 3) + ' dBV';
    return [m(dbv + off, meas === 'noise' ? 1 : 3), S.units, sub];
  };
  QA.fmtRatio = (db, unit) => {
    if (db === null || db === undefined || !isFinite(db)) return [DASH, '', 'nothing to count in the band'];
    return unit === '%' ? [QA.pct(db).replace(' %', ''), '%', m(db, 1) + ' dB'] : [m(db, 1), 'dB', QA.pct(db)];
  };
  // How many harmonics THD counts, by the engine's rule (analyse_thd): H5 and H10 at most 5 or 10, as far as the analyzer
  // captures (0.45 of the rate); Band every one below the band's top (bandHi, itself cut at 0.45 of the rate), however many
  QA.harmTopOf = (harm, bandHi, rate, f) => {
    if (!(f > 0)) return 0;
    if (harm === 'Band') return Math.floor(Math.min(bandHi, 0.45 * rate) / f + 1e-9);
    return Math.min(harm === 'H5' ? 5 : 10, Math.floor(0.45 * rate / f + 1e-9));
  };
  // ... and as a run counted them: the engine's own count (thdTop), else (an older run) the same rule from its band and rate
  QA.harmTop = (S, res) => {
    if (!res || !res.fundamentalHz) return 0;
    const C = res.channels || {}, cs = ['L', 'R'].filter((c) => C[c] && isFinite(C[c].thdTop) && !C[c].harmonicsUnread);
    if (cs.length) return Math.max.apply(null, cs.map((c) => +C[c].thdTop));
    return QA.harmTopOf(S.harm, res.band ? res.band[1] : 20000, QA.rateOf(res), res.fundamentalHz);
  };

  // A row's badge: a channel's in its colour; any other letter plain (chPlain: a page whose R and L are resistance and inductance)
  let chPlain = false;
  const ch = (c) => `<span class="ch ${chPlain ? 'n' : c === 'L' ? 'l' : c === 'R' ? 'r' : 'n'}">${esc(c)}</span>`;
  // A value of several numbers ("lowest / highest") is set smaller, its note on a line of its own: a pair then stays on one line
  // in the narrowest tile, and what is longer runs on under itself, beside the channel's badge and not under it.
  // How a reading is written. The large figure is a number with its unit, or a dash where there is no reading: never a word standing
  // in for a number. A reading too small to measure is "<" and the level it lies below (the noise there); one out of reach the other
  // way is ">". The note beside the figure says which, in words, and why. A dash carries no unit.
  const lt = (v, dp) => '<' + (v < 0 ? '\u00A0' : '') + m(v, dp === undefined ? 0 : dp);
  const BELOW = 'below the noise';
  // A bound rounded away from what it bounds (up for "<", down for ">"), so the figure never claims more than the bound does
  const outward = (v, dp, up) => { if (typeof v !== 'number') return v; const k = Math.pow(10, dp); return (up ? Math.ceil(v * k - 1e-9) : Math.floor(v * k + 1e-9)) / k; };
  // A mark between a tone that counted and one under the noise: the bound may be the counted tone's reading, well over the noise
  const MIXED = 'the leak at one tone beside it is ' + BELOW;
  const UNREAD = 'too few bins up: a larger FFT reads it';      // the tone so low in the FFT that H2's lobe overlaps its own
  const SPREADS = 'the tone spreads too far: a smaller FFT reads it';   // a wandering tone's harmonics reach halfway to each other (spreadCrowded)
  const BESIDE = 'a harmonic beside the tone’s skirt';          // between bins, its skirt over a harmonic's bins: the two can't be told apart (harmonicsBeside)
  const LEAKS = 'the window leaks too much here';               // the tone's leakage stood too far over what it left (measure.leak_trust)
  const NOSIG = 'no signal found';                              // listening by the strongest peak, and none stood clear of the noise
  const TONELESS = 'no tone in this signal';                    // the generator played a noise or a file: nothing to read against a tone
  // the Signal generator's signal is not one steady tone (gen.analyse): the readings against one are a dash, and why
  const notTone = (res) => (res && res.toneless ? TONELESS : res && res.notOneTone ? 'not one steady tone' : null);
  let notRun = false;                                      // the page has no run to show: every dash on it says so
  let fetching = false;                                    // it has one, whose results haven't come yet
  let unread = false;                                      // it has one, whose results couldn't be read
  // A Level & distortion or Noise run whose analyzer input clipped: its readings are the analyzer's clipped input, not the
  // device's. Its distortion and noise tiles are a dash that says so (CLIP_DASH); its level, power and gain only what the
  // output was at least (a clipped sine reads less than it had), marked '>' (atLeast). Phase and polarity stand.
  let clipped = false;
  const CLIPPED = 'the input clipped';
  const CLIP_DASH = { thd: 1, thdn: 1, thdn_made: 1, snr: 1, snr_measured: 1, harm_groups: 1, residual_levels: 1, sinad: 1, peaks: 1, wideband: 1,
    oob: 1, match: 1, xtalk: 1, baseline: 1, noise: 1, noise_blocks: 1, weight: 1, hum_hiss: 1, noise_bands: 1, hum: 1, snrnoise: 1, rated: 1, noise_density: 1 };
  // [figure, unit, note] as the tile printed it, and the raw figure in that unit: the figure rounded down at the places
  // it was printed to, after '>', the note saying it is a bound and why
  const atLeast = (t, raw, note) => {
    if (!ok(raw) || !/\d/.test(String(t[0]))) return [DASH, '', CLIPPED];
    const dot = String(t[0]).indexOf('.'), dp = dot < 0 ? 0 : String(t[0]).length - dot - 1, f = outward(raw, dp, false);
    return ['>' + (f < 0 ? '\u00A0' : '') + (String(t[0]).charAt(0) === '+' ? sg(f, dp) : m(f, dp)), t[1], 'at least: ' + CLIPPED + (note ? ' · ' + note : '')];
  };
  const PER = { V: 1, mV: 1e3, 'µV': 1e6, W: 1, mW: 1e3, 'µW': 1e6, nW: 1e9, pW: 1e12 };
  const row = (c, value, unit, sub, fail, dim) => {
    if (!/\d/.test(String(value))) unit = '';             // a dash (or two) is not so many decibels
    // a dash never stands alone: its note says why. A tile that knows the reason gives it; without one it is at least "not run" or "no reading"
    if (!sub && String(value).indexOf(DASH) >= 0 && !/\d/.test(String(value))) sub = notRun ? 'not run' : fetching ? 'analysing…' : unread ? 'couldn’t be read' : 'no reading';
    const two = /\S \/ \S/.test(String(value));
    const inner = `<span class="tval num${fail ? ' fail' : dim ? ' dim' : ''}">${esc(value)}</span>${unit ? `${two ? ' ' : ''}<span class="tunit">${esc(unit)}</span>` : ''}${sub ? `<span class="tsub num">${esc(sub)}</span>` : ''}`;
    return `<div class="trow${two ? ' two' : ''}">${ch(c)}${two ? `<span class="tflow">${inner}</span>` : inner}</div>`;
  };
  // Which tiles show is the window's own choice, page by page: a hidden tile isn't drawn, except while choosing.
  let tileEdit = false, tileOff = {}, tileSeen = {}, tileShown = 0;
  // a limit set and no channel graded (IMD, Crosstalk: each one's range straddles it): the words, said on the tile the
  // verdict would stand on (the one given opts.verdict) as "Not graded"; '' where there is a verdict or no limit
  let ungradedNow = '';
  const TILES_FIRST = 8;          // a page shows this many readings until asked for all of them: the graph stays in sight
  const tile = (label, topic, rows, foot, opts) => {
    opts = opts || {};
    const v = opts.verdict;
    const failed = v && v.pass === false;
    const part = QA.partlyGraded(v);          // a pass on some channels only (IMD, Crosstalk): "PASS on R", the why in its title
    tileSeen[topic] = (tileSeen[topic] || 0) + 1;
    const key = tileSeen[topic] > 1 ? topic + '#' + tileSeen[topic] : topic, off = !!tileOff[key];
    if (off && !tileEdit) return '';
    const clipDashed = clipped && CLIP_DASH[topic];
    if (clipDashed) {
      // the input clipped: no figure of these is the device's; a dash for each channel (or direction) the tile showed
      rows = rows.map((r) => { const k = /<span class="ch [^"]*">([^<]*)<\/span>/.exec(String(r)); return row(k ? k[1].replace(/&amp;/g, '&') : '', DASH, '', CLIPPED); });
    }
    // A foot's key to a sign (" · —: below the noise", " · >, <: beyond the sweep") is printed only when that sign stands in the tile's
    // rows, a figure or the note beside one: a key to something that isn't there sends the eye looking for it. A tile dashed
    // for a clipped input keeps none: its dashes are the clipping's, said beside each, not what the key would say.
    if (foot) {
      const figures = (Array.isArray(rows) ? rows.join('') : String(rows)).replace(/<[^>]*>/g, ' ');
      const there = (s) => figures.indexOf(s === '<' ? '&lt;' : s === '>' ? '&gt;' : s) >= 0;
      foot = String(foot).split(' · ').filter((seg) => { const k = /^([—<>](?:, [—<>])*):/.exec(seg); return !k || (!clipDashed && k[1].split(', ').some(there)); }).join(' · ');
    }
    const eye = tileEdit ? `<button type="button" class="tile-eye${off ? '' : ' on'}" data-act="tile-toggle" data-key="${esc(key)}" aria-pressed="${!off}" title="${off ? 'Show this tile' : 'Hide this tile'}">${off ? 'Hidden' : 'Shown'}</button>` : '';
    return `<div class="tile${failed ? ' fail' : ''}${off ? ' off' : ''}" data-tile="${esc(topic)}"><div class="tile-head"><span>${esc(label)}</span>${QA.infoBtn(topic, 'About ' + label.toLowerCase())}<span class="grow"></span>${eye}${v ? `<span class="fv ${v.pass ? 'pass' : 'fail'}" title="Limit: ${esc(v.metric)} ${esc(String(v.limit))}${part ? esc(' · ' + part.why) : ''}">${v.pass ? 'PASS' : 'FAIL'}${part ? ' on ' + part.on : ''}</span>` : 'verdict' in opts && ungradedNow ? `<span class="fv ungraded" title="${esc(ungradedNow)}">Not graded</span>` : ''}</div>${rows.join('')}${foot ? `<div class="tfoot">${esc(foot)}</div>` : ''}${opts.menus || ''}</div>`;
  };
  // How the reading stands against the analyzer's own (its baseline, kept by Check the analyzer): only where one is kept.
  let ownNow = null;
  const ownTile = () => {
    const o = ownNow;
    if (!o) return '';
    const rows = Object.keys(o.channels).map((c) => {
      const x = o.channels[c];
      return row(c, x.above < 1 ? '<1' : m(x.above, 1), 'dB', 'its own ' + m(x.own, 1) + ' ' + o.unit + (x.alone !== null && x.alone !== undefined ? ' · the device alone ' + m(x.alone, 1) : ''), false, o.close);
    });
    return tile('Above the analyzer’s own', 'baseline', rows, o.same ? 'Can’t be told from the analyzer: the device is at least this good' : o.close ? 'Part of what is read is the analyzer’s' : o.what + ' against the baseline of ' + QA.fmtDay(o.at));
  };
  // What THD+N is made of: the largest share large, the other two beside it.
  const MADE = { thd: 'distortion', hum: 'hum', noise: 'noise' };
  // bins too coarse to read the mains' multiples apart: hum and noise only together (made.humCoarse)
  const MADE_COARSE = { thd: 'distortion', humNoise: 'hum and noise' };
  // the nominal a mains read at the other one belongs to (50 or 60 Hz): what Mains can be set to, as the check names it
  const mainsNominal = (hz) => (Math.abs(hz - 50) <= Math.abs(hz - 60) ? 50 : 60);
  const madeTile = (res, C, idle) => {
    const pct = (x) => (x >= 0.995 ? '100' : x < 0.005 ? '<1' : m(100 * x, 0));
    const rows = ['L', 'R'].map((c) => {
      const d = C && C[c] ? C[c].made : null;
      if (!d) return row(c, DASH, '', idle && idle(c) ? 'not playing' : C && C[c] && C[c].noSignal ? NOSIG : (notTone(res) || ''));
      const names = d.humCoarse || d.humOther ? MADE_COARSE : MADE;
      const rest = Object.keys(names).filter((k) => k !== d.most).map((k) => names[k] + '\u00a0' + pct(d.share[k]) + '\u00a0%').join(' · ');     // a share never splits from its %
      return row(c, pct(d.share[d.most]), '%', names[d.most] + ' · ' + rest);
    });
    const kinds = C ? ['L', 'R'].map((c) => (C[c] && C[c].made && C[c].made.humKind ? C[c].made.humKind.name : null)).filter(Boolean) : [];
    const coarse = C && ['L', 'R'].some((c) => C[c] && C[c].made && C[c].made.humCoarse);
    // the mains read at the other nominal (none at the project's): hum and noise together, and why (made.humOther)
    const other = C ? ['L', 'R'].map((c) => (C[c] && C[c].made && C[c].made.humOther ? C[c].made : null)).find(Boolean) : null;
    return tile('THD+N is made of', 'thdn_made', rows, res ? (other ? 'The mains reads ' + mainsNominal(other.humOther) + ' Hz, not the project’s ' + other.mains + ': hum is given with the noise' : kinds.length ? 'The hum: ' + kinds[0] : coarse ? 'The bins are too coarse to tell hum from noise: a larger FFT' : 'Shares of its power, in the band') : '');
  };
  // External gain is taken off the Level (or Noise) tile and the graph only: every other level on the page stays at the
  // analyzer's inputs, and with a gain typed its tile says so (never two references in one unit, unmarked)
  const atInputs = (S, foot) => (foot && S && isFinite(S.extGain) && S.extGain ? foot + ' · at the analyzer’s inputs' : foot);
  const humTile = (res, C, S) => {
    const rows = ['L', 'R'].map((c) => {
      const x = C ? C[c] : null;
      if (!x || x.hiss === undefined) return row(c, DASH, 'dBV', '');
      // bins too coarse to read the multiples apart: hum isn't told from hiss, and the figure beside it is both together
      if (x.hum === null && x.humCoarse) return row(c, DASH, 'dBV', 'not told apart · hum and hiss ' + m(x.hiss, 1) + ' dBV');
      // the mains read at the other nominal: the hum at the project's isn't the hum, so none is given
      if (x.humOther) return row(c, DASH, 'dBV', 'mains reads ' + mainsNominal(x.humOther) + ' Hz: set Mains · hum and hiss ' + m(x.rms, 1) + ' dBV');
      // the hum lines' skirts through this window cover most of the band (or its bass, where a pink hiss has most of its
      // power): too little floor left to read the hiss from
      const hiss = x.hiss === null && x.hissCovered ? 'hiss ' + DASH + ': the hum’s skirts hide the hiss, a window with lower sidelobes reads it' : 'hiss ' + m(x.hiss, 1) + ' dBV';
      return row(c, x.hum === null ? DASH : m(x.hum, 1), 'dBV', (x.hum === null ? 'no hum found · ' : '') + hiss + (x.hum === null ? '' : ' · hum is ' + (x.humShare >= 0.995 ? '100' : x.humShare < 0.005 ? '<1' : m(100 * x.humShare, 0)) + ' % of the noise' + (x.humPp ? ' · ' + QA.vParts(x.humPp).join(' ') + ' p-p' : '')));
    });
    const kinds = C ? ['L', 'R'].map((c) => (C[c] && C[c].humKind ? C[c].humKind.name : null)).filter(Boolean) : [];
    const coarse = C && ['L', 'R'].some((c) => C[c] && C[c].humCoarse), found = C && ['L', 'R'].some((c) => C[c] && C[c].hum !== null && C[c].hum !== undefined);
    const other = C ? ['L', 'R'].map((c) => (C[c] && C[c].humOther) || null).find(Boolean) : null;
    return tile('Hum and hiss', 'hum_hiss', rows, atInputs(S, res ? (other ? 'The mains reads ' + mainsNominal(other) + ' Hz, not the project’s ' + res.mains + ': set Mains under Hum' : kinds.length ? 'Mostly ' + kinds[0] + (res.mainsHz ? ' · mains at ' + m(res.mainsHz, 2) + ' Hz' : '') : coarse ? 'The bins are too coarse to tell hum from noise: a larger FFT' : found ? 'Too little hum to say what kind: under a tenth of the noise, no line 15 dB clear' : 'No multiple of the mains stands clear of the noise') : ''));
  };
  // What lies above the audio band, as far as the sample rate shows
  const oobTile = (res, C, S) => {
    const any = C && (C.L.oob || C.R.oob);
    const rows = ['L', 'R'].map((c) => { const o = C && C[c] ? C[c].oob : null; return row(c, o ? m(o.rms, 1) : DASH, o ? 'dBV' : '', o ? (o.peak ? 'peak ' + m(o.peak.dbv, 1) + ' dBV at ' + QA.hzShort(o.peak.hz) : 'no peak stands clear') : res ? 'not seen at ' + m((res.fs || 48000) / 1000, 0) + ' kHz' : '', o && o.suspect); });
    return tile('Above the audio band', 'oob', rows, atInputs(S, !res ? '' : any ? QA.hzShort(any.from) + ' to ' + QA.hzShort(any.to) + (['L', 'R'].some((c) => C[c].oob && C[c].oob.suspect) ? ' · a strong tone up there: oscillation?' : '') : 'At 48 kHz nothing above 20 kHz is seen: 96 or 192 kHz looks further'));
  };
  // Overload recovery, from the Signal generator's burst
  const recoveryTile = (res) => {
    const rv = res && res.recovery;
    if (!rv) return '';
    const timed = rv.overloaded || rv.slowReturn;
    const rows = ['L', 'R'].filter((c) => rv.channels[c]).map((c) => { const x = rv.channels[c]; if (x.squashed) return row(c, DASH, '', 'squashed flat: the burst comes back ' + sg(x.stands, 1) + ' dB over the quiet tone, nothing to time'); return row(c, timed ? m(x.recoveryMs, x.recoveryMs < 10 ? 1 : 0) : m(x.compression, 2), timed ? 'ms' : 'dB', timed ? 'squashed ' + m(x.compression, 1) + ' dB · dip ' + sg(x.dip, 1) + ' dB' + (x.baselineMs ? ' · mean ' + m(1000 * Math.abs(x.baselineV), 1) + ' mV, ' + m(x.baselineMs, 0) + ' ms' : '') : 'the burst as played: not overloaded'); });
    return tile(timed ? 'Back within 1 dB after' : 'Burst squashed by', 'recovery', rows, timed ? 'After the burst ends · the Recovery graph shows it' : 'Raise the level until the burst is squashed to read its recovery');
  };
  // A compressor's attack, from the same burst: the burst settling to where it holds
  const attackTile = (res) => {
    const rv = res && res.recovery;
    if (!rv || !(rv.overloaded || rv.slowReturn) || !['L', 'R'].some((c) => rv.channels[c] && rv.channels[c].attackMs !== null && rv.channels[c].attackMs !== undefined)) return '';
    const rows = ['L', 'R'].filter((c) => rv.channels[c]).map((c) => { const x = rv.channels[c]; return x.attackMs === null || x.attackMs === undefined ? row(c, DASH, '', rv.rule === 'Time constant' ? 'no change to time' : 'the burst is too short to settle') : row(c, m(x.attackMs, x.attackMs < 10 ? 1 : 0), 'ms', 'overshoot ' + sg(x.overshootDb, 1) + ' dB'); });
    const rule = rv.rule || 'Within 1 dB';
    return tile(rule === 'Time constant' ? 'Attack, time constant' : rule === 'ANSI S3.22' ? 'Attack, within 3 dB' : 'Burst within 1 dB after', 'recovery', rows,
      rule === 'Within 1 dB' ? 'After the burst starts: a compressor’s attack' : 'After the burst starts · ' + rule + ' · release ' + ['L', 'R'].filter((c) => rv.channels[c]).map((c) => m(rv.channels[c].releaseMs, 0)).join(' / ') + ' ms');
  };
  // Noise modulation (Fielder): the band whose noise moved most over the sweep's levels
  const nmTile = (res) => {
    const nm = res ? res.noiseMod : null;
    const rows = ['L', 'R'].map((c) => {
      const x = nm ? nm[c] : null;
      if (!nm) return row(c, DASH, '', res ? 'needs two steps or more' : '');
      if (!x) return row(c, DASH, '', 'not playing');
      if (!x.worst) return row(c, DASH, '', 'every band too few bins: more averages or a larger FFT');
      // the input range changed: the analyzer's own floor stepped with it, about 6 dB a range, so the bands' movement isn't the device's alone
      if (nm.rangesChanged) return row(c, DASH, '', 'not judged: the input range changed (' + nm.ranges.map((r) => (r < 0 ? '−' : '+') + Math.abs(r)).join(', ') + ' dBV)');
      return row(c, m(x.worst.db, 2), 'dB', 'at ' + QA.hzShort(x.worst.hz) + (ok(x.worst.excessDb) ? (x.worst.excessDb > 0 ? ' · ' + m(x.worst.excessDb, 1) + ' dB over chance' : ' · within chance') : ' · chance ' + m(x.worst.chanceDb, 1)) + (nm.ranges && nm.ranges.length > 1 ? ' · ranges changed' : ' · from ' + QA.hzShort(x.from)));
    });
    return tile('Noise modulation', 'noise_mod', rows, res ? 'How far a third octave’s noise moved over the levels, the tone and its harmonics left out' : '');
  };
  // A stepped sweep's points whose first block didn't hold the tone asked for: taken again, or, failing again, left out of
  // the curve (results retaken, missing). The words are the server's (app/words.py retake): "1 point retaken, 1 left out".
  const retakeAt = (x, unit) => (unit === 'dBV' ? (x < 0 ? '−' : '+') + parseFloat(Math.abs(x).toPrecision(4)) + ' dBV' : QA.hzShort(x));   // −20 dBV, as the readings say it
  const retakeList = (xs) => xs.slice(0, 3).join(', ') + (xs.length > 3 ? ', …' : '');
  const WAY = { L: 'L→R', R: 'R→L' };                       // crosstalk: the way a point was read, by the output driven
  const si3 = (v, u) => {                                    // 39.8 mV, 1.25 W: three figures and a prefix, as app/words.py's volts and power
    const pre = [[1, ''], [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n']];
    let i = pre.findIndex((p) => Math.abs(v) >= p[0]);
    if (i < 0) i = pre.length - 1;
    let t = parseFloat((v / pre[i][0]).toPrecision(3));
    if (i > 0 && Math.abs(t) >= 1000) { i -= 1; t = parseFloat((v / pre[i][0]).toPrecision(3)); }
    return t + ' ' + pre[i][1] + u;
  };
  // A point in words (app/words.py retake_points): by frequency, crosstalk's with its way; a level sweep's by its level at the
  // device, or, set at the output, by the output it aimed at in the drive's unit, as the page's axis reads it
  const retakeParts = (res, unit) => {
    if (!res) return null;
    const d = res.drive || {}, outUnit = unit === 'dBV' && (d.unit === 'V' || d.unit === 'W');
    const aimed = {};
    if (outUnit) (res.steps || []).forEach((st) => { if (st && st.dbv !== null && st.dbv !== undefined) aimed[Number(st.dbv).toFixed(4)] = st.target; });
    const level = (dbv, t) => (outUnit && t !== null && t !== undefined && (d.unit === 'V' ? si3(Math.pow(10, t / 20), 'V') : d.loadOhms ? si3(Math.pow(10, t / 10) / d.loadOhms, 'W') : null)) || retakeAt(dbv, 'dBV');
    const ways = res.retakenDriven || [];
    const again = (res.retaken || []).map((x, i) => (unit === 'dBV' ? level(x, aimed[Number(x).toFixed(4)]) : QA.hzShort(x) + (WAY[ways[i]] ? ' ' + WAY[ways[i]] : '')));
    const out = (res.missing || []).map((x) => (unit === 'dBV' ? level(x.dbv, x.target) : QA.hzShort(x.f) + (WAY[x.driven] ? ' ' + WAY[x.driven] : '')));
    if (!again.length && !out.length) return null;
    const pts = (n) => n + ' point' + (n === 1 ? '' : 's');
    const words = again.length && out.length ? pts(again.length) + ' retaken, ' + out.length + ' left out' : again.length ? pts(again.length) + ' retaken' : pts(out.length) + ' left out';
    return { again: again, out: out, words: words };
  };
  // ... said at the foot of a sweep's Steps tile ("" when none) ...
  const retakeFoot = (res, unit) => { const p = retakeParts(res, unit); return p ? p.words + (p.out.length ? ' (left out: ' + retakeList(p.out) + ')' : '') : ''; };
  // ... or, where a page has no Steps tile, in a tile of its own, there only when a point was retaken or left out
  const retakeTile = (res, unit) => {
    const p = retakeParts(res, unit);
    if (!p) return '';
    // each figure named in its own row ("2 retaken", "1 left out"): never a pair under an L R badge, which reads as left / right
    return tile('Retaken and left out', 'retake', [row('L R', String(p.again.length), 'retaken', retakeList(p.again)), row('L R', String(p.out.length), 'left out', retakeList(p.out))],
      p.out.length ? 'What is left out isn’t in the curve, nor graded' : 'Each kept from its second take');
  };
  // A level sweep's static curve: output against input as two straight lines meeting at a knee (app/dynamics.py)
  const dynTile = (res) => {
    const C = res ? res.channels : null;
    const rows = ['L', 'R'].map((c) => {
      const d = C && C[c] ? C[c].dynamics : null;
      if (!C || !C[c]) return row(c, DASH, '', C ? 'not playing' : '');
      if (!d) return row(c, DASH, '', 'too few steps above the noise to fit');
      const r = (d.ratioAtLeast ? '≥ ' : '') + m(d.ratio, 2);
      if (d.kind === 'linear') return row(c, r + ' : 1', '', 'no knee: linear');
      const at = sg(d.thresholdIn, 1) + ' dBV in' + (ok(d.thresholdOut) ? ' (' + sg(d.thresholdOut, 1) + ' dBV out)' : '');     // the knee's output beside it, as the help says
      if (d.clipping) return row(c, DASH, '', 'flattens above ' + at + ' with THD+N to ' + QA.pct(d.thdnAbove) + ': clipping, no ratio');
      return d.kind === 'expansion' ? row(c, '1 : ' + r, '', 'expands below ' + at) : d.kind === 'upward expansion' ? row(c, '1 : ' + r, '', 'expands above ' + at)
        : d.kind === 'upward compression' ? row(c, r + ' : 1', '', 'compresses below ' + at) : row(c, r + ' : 1', '', (d.kind === 'limiting' ? 'limits' : 'compresses') + ' above ' + at);
    });
    return tile('Ratio and threshold', 'dynamics', rows, res ? 'The static curve: output against input, two straight lines meeting at a knee' : '');
  };
  const menus = (meas, S) => {
    const c = (k) => QA.changeOf(meas, k, meas);
    const cb = c('band') || c('lo') || c('hi'), cw = c('weight');
    const bands = [['20-20k', '20 Hz – 20 kHz'], ['22-22k', '22 Hz – 22 kHz'], ['10-24k', '10 Hz – 24 kHz']].concat(0.45 * QA.rate() >= 30000 ? [['20-30k', '20 Hz – 30 kHz']] : []).concat(0.45 * QA.rate() >= 80000 ? [['20-80k', '20 Hz – 80 kHz']] : []).concat([['Custom', 'Custom band']]);
    const ws = [['None', 'Unweighted'], ['A', 'A-weighted'], ['C', 'C-weighted'], ['468', 'ITU-R 468'], ['ARM', 'CCIR-ARM'], ['RIAA', 'RIAA playback'], ['RIAA inv', 'RIAA inverse']].concat(QA.settings().userWeighting ? [['User', QA.settings().userWeighting.name]] : []);
    const sel = (k, list, cur, cls, lbl) => `<select data-set="${meas}.${k}" class="${cls || ''}" aria-label="${lbl}">${list.map((o) => `<option value="${o[0]}"${o[0] === cur ? ' selected' : ''}>${o[1]}</option>`).join('')}</select>`;
    return `<div class="tmenus">${sel('band', bands, S.band, cb, 'Band')}${sel('weight', ws, S.weight, cw, 'Weighting')}</div>`;
  };
  const played = (res) => (res && (res.channelsPlayed || (res.tone && res.tone.channels))) || 'LR';
  const failOf = (v, c) => !!(v && v.perChannel && v.perChannel[c] === false);
  const bandText = (b) => (b ? QA.hzShort(b[0]) + ' – ' + QA.hzShort(b[1]) : '');
  // the weighting a figure went through, the user's own curve named with it where it was on (never nothing then)
  const wtText = (w, user, name) => {
    const mine = 'through your curve' + (name ? ' (' + name + ')' : '');
    if (w === 'User' || (user && (!w || w === 'None'))) return ' · ' + mine;
    return w && w !== 'None' ? ' · ' + w + '-weighted' + (user ? ' + your curve' + (name ? ' (' + name + ')' : '') : '') : '';
  };
  const wtOf = (res) => wtText(res.weighting, res.weightingUser === true, res.weightingUserName);
  // THD+N's notch where it was widened past the one stated (a tone between bins whose leakage stands over the noise): what
  // the figure leaves out is named with it
  const notchText = (res) => {
    const nom = res && res.notchNominalHz, C = (res && res.channels) || {};
    // not with the One octave notch: chosen, not widened, and not the same either side (f0/√2 to f0·√2)
    if (res && /octave/i.test(String(res.notch || ''))) return '';
    const wide = ['L', 'R'].map((c) => C[c] && C[c].thdn !== null && C[c].thdn !== undefined ? C[c].notchHz : null).filter((x) => ok(x) && ok(nom) && x > nom * 1.001);
    return wide.length ? ' · notch ±' + QA.plain(Math.max.apply(null, wide), 3) + ' Hz' : '';
  };
  // A loudspeaker driver's parameters from an Impedance run (its results' ts, app/ts.py), as the Driver tiles: none for a part
  // with no resonance when nothing about a driver is typed; where something is, a run with none read says why. Figures to 3
  // significant figures; Vas, Mms and Cms on an added-mass run, named for the free-air run it is paired with.
  const tsTiles = (ts) => {
    if (!ts) return [];
    const s3 = (v) => (ok(v) ? String(+Number(v).toPrecision(3)) : DASH);
    // ohms with a prefix, as the Impedance tiles beside them give them (2400 as 2.4 kΩ), to 3 significant figures
    const ohm3 = (z) => {
      if (!ok(z)) return [DASH, ''];
      const r = +Number(z).toPrecision(3);
      return r >= 1e6 ? [s3(r / 1e6), 'MΩ'] : r >= 1000 ? [s3(r / 1000), 'kΩ'] : r >= 1 ? [s3(r), 'Ω'] : [s3(r * 1000), 'mΩ'];
    };
    const one = (label, v, unit, sub) => row(label, v, unit, sub || '');
    if (!ts.found) return [tile('Driver', 'ts', [one('fs', DASH, '', 'not read')], ts.why || '')];   // why: no resonance, or a refusal
    const kHz = ts.fs >= 1000, mass = ts.massG ? s3(ts.massG) + ' g' : '';
    const out = [
      tile('Driver: fs', 'ts', [one('fs', s3(kHz ? ts.fs / 1000 : ts.fs), kHz ? 'kHz' : 'Hz', 'f1 ' + QA.hzShort(ts.f1) + ' · f2 ' + QA.hzShort(ts.f2))],
        mass ? 'With ' + mass + ' on the cone: the added-mass run' : 'The resonance as a driver in free air: the |Z| peak, where the phase crosses zero'),
      tile('Driver: Qts', 'ts', [one('Qts', s3(ts.qts), '', 'Qms ' + s3(ts.qms) + ' / Qes ' + s3(ts.qes))],
        mass ? 'With ' + mass + ' on the cone; the free-air run gives the driver’s own' : 'Mechanical and electrical damping together'),
      tile('Driver: Re and Zmax', 'ts', [one('Re', ...ohm3(ts.re), ts.reTyped ? 'as typed' : 'the lowest |Z|'), one('Zmax', ...ohm3(ts.zmax), 'r0 ' + s3(ts.r0))],
        ts.reTyped ? 'Re as measured with DC, typed' : 'Re: the lowest |Z|, a little above the DC resistance'),
    ];
    if (mass) {
      out.push(ts.pairedWith
        ? tile('Driver: Vas', 'ts', [one('Vas', s3(ts.vas), 'litres', ok(ts.vas) ? 'Sd ' + s3(ts.sdCm2) + ' cm²' : 'type the cone’s area, Sd'), one('Mms', s3(ts.mms), 'g'), one('Cms', s3(ts.cms), 'mm/N')],
          'Paired with ' + ts.pairedWith + ', free air: fs ' + QA.hzShort(ts.freeFs))
        : tile('Driver: Vas', 'ts', [one('Vas', DASH, '', 'not paired with a free-air run')], ts.unpaired || ''));
    }
    return out;
  };

  const T = {
    thd(res, S, v) {
      const C = res ? res.channels : null;
      const tone = res && res.tone;
      const top = QA.harmTop(S, res);
      const lr3 = (fn, verdict) => ['L', 'R'].map((c) => { const t = C ? fn(c) : [DASH, '', '']; return row(c, t[0], t[1], t[2], failOf(verdict, c)); });
      const lr = (fn, unit, subFn) => ['L', 'R'].map((c) => row(c, C ? fn(c) : DASH, unit, C && subFn ? subFn(c) : ''));
      const eg = S.extGain ? ' · input-referred' : '';
      // a noise or a file the generator played: no tone, so every reading against one is a dash for that reason (NT); an
      // input that held little of what was played (a lead out) says so under its level
      const toneless = !!(res && res.toneless);
      const fewBack = (c) => toneless && ok(C[c].repeats) && C[c].repeats < 50;
      // a channel the generator didn't play into: its distortion, THD+N, SNR and SINAD are a dash, and the reason is that, not the noise
      const pl = (res && res.signal && res.signal.channels) || played(res), idle = (c) => !!res && !!(tone || res.signal) && pl.indexOf(c) < 0, NP = [DASH, '', 'not playing'];
      const NT = notTone(res) ? [DASH, '', notTone(res)] : null;
      // the input clipped: the level as a bound in the units shown (dBr against the left channel's own clipped level is none)
      const clipLevel = (dbv) => {
        const t = QA.fmtLevel(dbv, S, res, 'thd');
        if (!ok(dbv) || (S.units === 'dBr' && S.dbrRef !== 'Typed')) return [DASH, '', CLIPPED];
        const x = dbv + QA.unitOff(S, res, 'thd');
        return atLeast(t, PER[t[1]] ? Math.pow(10, x / (S.units === 'W' ? 10 : 20)) * PER[t[1]] : x);
      };
      const tiles = [
        tile('Level', 'level', lr3((c) => (clipped ? clipLevel(C[c].level) : fewBack(c) ? ((t) => [t[0], t[1], (t[2] ? t[2] + ' · ' : '') + 'little of the noise played'])(QA.fmtLevel(C[c].level, S, res, 'thd')) : QA.fmtLevel(C[c].level, S, res, 'thd'))), res ? (tone ? 'Tone ' + QA.hz(tone.hz) + ' at ' + m(tone.dbv, 1) + ' dBV' : (res.noSignal ? 'Listen only: no tone stands clear of the noise' : toneless ? 'What came back: everything in the band, no tone in it' : res.signal && !ok(res.fundamentalHz) ? 'What came back' : (res.signal ? 'What came back: the strongest line, ' : 'Listen only: the strongest line, ') + QA.hz(res.fundamentalHz))) + eg : 'Run to measure'),
        tile('THD', 'thd', lr3((c) => (idle(c) && C[c].thd === null ? NP : NT ? NT : C[c].noSignal ? [DASH, '', NOSIG] : C[c].harmonicsUnread ? [DASH, '', C[c].spreadCrowded ? SPREADS : C[c].harmonicsBeside ? BESIDE : UNREAD] : C[c].thd === null && top >= 2 ? (ok(C[c].thdBound) ? [(S.thdUnit === '%' ? '<\u2009' + QA.pct(C[c].thdBound).replace(' %', '') : '<\u2009' + m(C[c].thdBound, 1)), S.thdUnit === '%' ? '%' : 'dB', 'no harmonic above the noise'] : [DASH, '', 'no harmonic above the noise']) : QA.fmtRatio(C[c].thd, S.thdUnit))), res ? (toneless ? 'No tone in this signal' : res.notOneTone ? 'Not one steady tone: no harmonics to count' : res.noSignal ? 'No signal found: no harmonics to count' : top > 2 ? 'H2 to H' + top : top === 2 ? 'H2 only' : 'No harmonic in the band') + (res.weighting && res.weighting !== 'None' ? ' · never weighted: the weighting shapes THD+N and SNR' : '') : ''),
        madeTile(res, C, idle),
        tile('THD+N', 'thdn', lr3((c) => (idle(c) && C[c].thdn === null ? NP : NT ? NT : C[c].noSignal ? [DASH, '', NOSIG] : C[c].thdn === null && C[c].harmonicsUnread && !C[c].harmonicsBeside ? [DASH, '', UNREAD] : C[c].thdn === null && C[c].leakageOver ? [DASH, '', LEAKS] : QA.fmtRatio(C[c].thdn, S.thdUnit)), v), res ? bandText(res.band) + wtOf(res) + notchText(res) : '', { verdict: v, menus: menus('thd', S) }),
        ownTile(),
        tile('SNR', 'snr', lr((c) => m(C[c].snr, 1), 'dB', (c) => (C[c].snr !== null ? '' : idle(c) ? 'not playing' : NT ? NT[2] : C[c].noSignal ? NOSIG : C[c].harmonicsBeside ? BESIDE : C[c].harmonicsUnread ? (C[c].spreadCrowded ? SPREADS : UNREAD) : C[c].leakageOver ? LEAKS : '')), res ? 'The tone against the noise, harmonics left out' : ''),
        ...(res && C.L.snrMeasured !== undefined ? [tile('SNR, measured', 'snr_measured', lr((c) => m(C[c].snrMeasured, 1), 'dB', (c) => 'noise ' + m(C[c].noiseOff, 1) + ' dBV' + (C[c].dynamicRange !== null ? ' · DR ' + m(C[c].dynamicRange, 1) + ' dB' + (C[c].dynamicRangeRef !== undefined && C[c].dynamicRangeRef !== null ? ' re ' + m(C[c].dynamicRangeRef, 1) + ' dBV' : '') : '')),
          atInputs(S, 'Generator off' + (C.L.ein !== null ? ' · input noise ' + m(C.L.ein, 1) + ' / ' + m(C.R.ein, 1) + ' dBV' : '') + ' · DR: the tone 60 dB down, measured from the tone’s own level, not the device’s maximum'))] : []),
        tile('Even, odd and group', 'harm_groups', ['L', 'R'].map((c) => { if (!C) return row(c, DASH, '', '');
          const ev = C[c].thdEven, od = C[c].thdOdd, gr = C[c].thdGroup, grp = 'H' + res.harmonicGroup[0] + '–H' + res.harmonicGroup[1] + ' ';
          return ev === null && od === null ? row(c, DASH, '', idle(c) ? 'not playing' : NT ? NT[2] : C[c].noSignal ? NOSIG : 'both ' + BELOW) : row(c, (ev === null ? DASH : m(ev, 1)) + ' / ' + (od === null ? DASH : m(od, 1)), 'dB', grp + (gr === null ? BELOW : m(gr, 1) + ' dB')); }),
          res ? (toneless ? 'No tone in this signal' : res.notOneTone ? 'Not one steady tone: no harmonics to count' : res.noSignal ? 'No signal found: no harmonics to count' : 'Even harmonics / odd harmonics, against the tone · —: ' + BELOW) : ''),
        tile('Residual levels', 'residual_levels', lr((c) => m(C[c].thdnLevel, 1), 'dBV', (c) => NT ? NT[2] : 'noise ' + m(C[c].noiseLevel, 1) + (C[c].density && C[c].density.at['1000'] !== undefined ? ' · ' + QA.density(C[c].density.at['1000'], (C[c].density.atHw || {})['1000']) + ' nV/√Hz' : '')), atInputs(S, res ? 'THD+N as a level · the noise alone, and its density at 1 kHz' : '')),
        recoveryTile(res),
        attackTile(res),
        oobTile(res, C, S),
        tile('The two peaks', 'peaks', lr((c) => (C[c].asym === null || C[c].asym === undefined ? DASH : sg(C[c].asym, 2)), 'dB', (c) => (C[c].peakPos !== undefined && C[c].peakPos !== null ? '+' + QA.vParts(C[c].peakPos).join(' ') + ' / −' + QA.vParts(-C[c].peakNeg).join(' ') : '')), atInputs(S, res ? 'Positive over negative: 0 for a wave treated alike both ways' : '')),
        tile('Wideband level', 'wideband', lr((c) => m(C[c].rmsWide, 2), 'dBV', (c) => 'true peak ' + QA.vParts(C[c].peakV).join(' ') + ' · crest ' + m(C[c].crest, 2) + ' dB'), atInputs(S, res ? 'Everything, no band or weighting: RMS, the true peak between samples, crest factor' : '')),
        tile('SINAD and ENOB', 'sinad', lr((c) => m(C[c].sinad, 1), 'dB', (c) => (ok(C[c].sinad) ? m(C[c].enob, 2) + ' bits' : idle(c) ? 'not playing' : NT ? NT[2] : C[c].noSignal ? NOSIG : '')), res ? 'The tone against everything else · the bits that equals' : ''),
      ];
      if (res && tone && (res.drive || res.loadOhms)) {
        // The output in watts (with a load named) or volts, and how the level was set when it was set at the output.
        const W = !!res.loadOhms, d = res.drive;
        tiles.splice(1, 0, tile(W ? 'Output power' : 'Output level', 'drive', ['L', 'R'].map((c) => {
          const x = C[c], on = tone.channels.indexOf(c) >= 0;
          const p = x && on ? (W ? QA.wParts(x.watts) : QA.vParts(x.volts)) : [DASH, ''];
          if (clipped && x && on) { const b = atLeast(p, (W ? x.watts : x.volts) * (PER[p[1]] || 1)); return row(c, b[0], b[1], b[2]); }
          return row(c, p[0], p[1], x && on ? (W ? QA.vParts(x.volts).join(' ') + ' RMS' : '') : 'not playing');
        }), (d ? 'Target ' + d.text + ' · generator ' + sg(d.generatorDbv, 2) + ' dBV' : 'Into ' + res.loadOhms + ' Ω') + (isFinite(S.extGain) && S.extGain ? ' · at the device’s output' : '')));
      }
      if (!res || tone) {
        const POL = { same: 'Normal', inverted: 'Inverted', unclear: 'Unclear' };
        if (res && ['L', 'R'].some((c) => C[c] && C[c].polarity)) tiles.push(tile('Polarity', 'polarity', ['L', 'R'].map((c) => row(c, C[c] && C[c].polarity ? POL[C[c].polarity] : DASH, '', C[c] && C[c].phase !== null && C[c].phase !== undefined ? 'phase ' + sg(C[c].phase, 1) + '°' : tone.channels.indexOf(c) < 0 ? 'not playing' : '', C[c] && C[c].polarity === 'inverted' && !!C.L.polarity && !!C.R.polarity && C.L.polarity !== C.R.polarity)),
          // one tone can't tell an inversion from a delay of half a cycle: the caveat whenever a channel reads other than normal
          (['L', 'R'].some((c) => C[c] && (C[c].polarity === 'unclear' || C[c].polarity === 'inverted')) ? 'Assumes the device adds no delay of its own' + ((f) => (ok(f) && f > 0 ? ' (half a cycle at ' + QA.hzShort(f) + ' is ' + QA.si(+(1 / (2 * f)).toPrecision(2), 's') + ')' : ''))(ok(tone.hz) ? tone.hz : res.fundamentalHz) + ' · ' : '')
            + (C.L.polarity && C.R.polarity && C.L.polarity !== C.R.polarity ? 'The two channels differ · ' : '') + 'From the tone’s phase against the generator: near 0° is normal, near 180° inverted'
            + (['L', 'R'].some((c) => C[c] && C[c].polarity === 'unclear') ? '. This phase is near neither, so one tone can’t say' : '')));
        tiles.push(tile('Gain and phase', 'gain', ['L', 'R'].map((c) => {
          const x = C ? C[c] : null;
          const on = res && tone.channels.indexOf(c) >= 0;
          if (clipped && x && on) { const b = atLeast([sg(x.gain, 3), 'dB'], x.gain, x.phase !== null ? 'phase ' + sg(x.phase, 2) + '°' : ''); return row(c, b[0], b[1], b[2]); }
          return row(c, x && on ? sg(x.gain, 3) : DASH, 'dB', x && on && x.phase !== null ? sg(x.phase, 2) + '°' : x && !on ? 'not playing' : '');
        }), res ? 'Against the generator, the analyzer’s delay removed' : ''));
        // no match unless both channels played (the server gives none: the silent input holds only noise)
        tiles.push(tile('Channel match', 'match', [row('R−L', res && res.match ? sg(res.match.db, 3) : DASH, 'dB', res && res.match && res.match.deg !== null ? sg(res.match.deg, 3) + '°' : '')], res ? (res.match ? 'At ' + QA.hzShort(res.fundamentalHz) : 'Needs both channels playing') : ''));
        const x = res && res.crosstalk;
        tiles.push(tile('Crosstalk', 'xtalk', ['L→R', 'R→L'].map((lbl, i) => { const v = x ? (i ? x.RL : x.LR) : null, fl = x ? (i ? x.floorRL : x.floorLR) : null, dp = x ? (i ? x.dpRL : x.dpLR) : null; return row(lbl, x ? (ok(v) ? m(v, ok(dp) ? dp : 1) : ok(fl) ? lt(outward(fl, 0, true), 0) : DASH) : DASH, 'dB', x ? (ok(v) ? (i ? '' : 'at ' + QA.hzShort(res.fundamentalHz)) : 'below the listening input’s noise') : res ? (res.live ? 'not measured live' : tone.channels === 'LR' && S.xtalk === 'Off' ? 'disabled' : 'not measured') : ''); }),
          x ? 'Each output alone; the other input listens' : res ? (res.live ? 'Not measured live: a run (Once) plays each output alone for it' : tone.channels !== 'LR' ? 'Needs both channels playing' : S.xtalk === 'Off' ? 'Crosstalk is disabled under Analysis' : '') : ''));
      }
      return tiles;
    },
    noise(res, S, v) {
      const C = res ? res.channels : null;
      const lr3 = (fn, verdict) => ['L', 'R'].map((c) => { const t = C ? fn(c) : [DASH, '', '']; return row(c, t[0], t[1], t[2], failOf(verdict, c)); });
      const lr = (fn, unit, subFn) => ['L', 'R'].map((c) => row(c, C ? fn(c) : DASH, unit, C && subFn ? subFn(c) : ''));
      const ref = isFinite(S.snrRef) ? S.snrRef : 0;
      const fl = res && res.floors;
      return [
        // with a detector chosen, the figure is what that meter reads (quasi-peak for 468, average for ARM), the RMS beside it
        tile('Noise' + (res ? wtOf(res).replace(' · ', ', ') : '') + (res && res.detector && res.detector !== 'RMS' && C && C.L.detected !== null && C.L.detected !== undefined ? ', ' + res.detector.toLowerCase() + (res.qpRead === 'Highest' ? ', highest' : '') : ''), 'noise',
          lr3((c) => {
            const d = C[c].detected; if (d === null || d === undefined) return QA.fmtLevel(C[c].rms, S, res, 'noise');
            const f = QA.fmtLevel(d, S, res, 'noise'), hi = res.qpRead === 'Highest';
            if (res.detector === 'Quasi-peak' && f[1] === 'dBu' && res.weighting === '468' && res.weightingUser !== true) f[1] = 'dBqps';     // BS.468-4 section 3: its own weighting and meter, re 0.775 V, are dBqps; any other weighting stays dBu, quasi-peak in the title
            const other = res.detector === 'Quasi-peak' ? (hi ? C[c].detectedMean : C[c].detectedHighest) : null;     // the quasi-peak's other reading beside it
            return [f[0], f[1], 'RMS ' + m(C[c].rms, 1) + (other !== null && other !== undefined ? ' · ' + (hi ? 'mean ' : 'highest ') + m(other, 1) : '') + ' dBV'];
          }, v), res ? bandText(res.band) + (S.extGain ? ' · input-referred' : '') + (res.inputCondition ? ' · ' + res.inputCondition : QA.settings().session.dut === 'device' ? ' · the device’s input not stated' : '') : 'Run to measure', { verdict: v, menus: menus('noise', S) }),
        ownTile(),
        // the blocks one by one: how the noise spread over the run (pops, crackle, a beating hum spread it; steady hiss doesn't)
        ...(res && C && C.L && C.L.blocks ? [tile('Across the ' + C.L.blocks.n + ' blocks', 'noise_blocks', lr((c) => (C[c].blocks ? m(C[c].blocks.max, 1) : DASH), 'dBV', (c) => (C[c].blocks ? 'mean ' + m(C[c].blocks.mean, 1) + ' · σ ' + m(C[c].blocks.sd, 2) + ' dB' : '')), atInputs(S, 'The loudest block · the blocks’ mean and standard deviation, in the band and weighting' + (C.L.blocks.overlap ? ' · the blocks overlap: about ' + C.L.blocks.independent + ' independent' : '')))] : []),
        tile('A- and C-weighted', 'weight', lr((c) => m(C[c].a, 1) + ' / ' + m(C[c].c, 1), 'dBV'), atInputs(S, res ? 'Same band; unweighted ' + m(C.L.unweighted, 1) + ' / ' + m(C.R.unweighted, 1) + ' dBV' : '')),
        humTile(res, C, S),
        oobTile(res, C, S),
        tile('Noise in three bands', 'noise_bands', lr((c) => (C[c].bands ? m(C[c].bands.audio, 1) + ' / ' + m(C[c].bands.noHum, 1) + ' / ' + m(C[c].bands.wide, 1) : DASH), 'dBV'),
          atInputs(S, res && res.bandsWide ? '20 Hz – 20 kHz / 400 Hz – 20 kHz / 10 Hz – ' + res.bandsWide[1] / 1000 + ' kHz · unweighted' : '')),
        tile('Largest hum line', 'hum', lr((c) => (C[c].biggestLine ? m(C[c].biggestLine.dbv, 1) : DASH), 'dBV', (c) => (C[c].biggestLine ? 'at ' + QA.hzShort(C[c].biggestLine.hz) : C[c].humOther ? 'mains reads ' + mainsNominal(C[c].humOther) + ' Hz: set Mains' : C[c].humCoarse ? 'bins too coarse: a larger FFT' : 'no hum line found')),
          atInputs(S, res ? res.mains + ' Hz family · above the noise by ' + ['L', 'R'].map((c) => (C[c].biggestLine ? sg(C[c].biggestLine.above, 1) : DASH)).join(' / ') + ' dB' : '')),
        tile('SNR against ' + m(ref, 1) + ' dBV', 'snrnoise', lr((c) => m(C[c].snr, 1), 'dB'), atInputs(S, 'Reference set under Display')),
        ...(res && res.rated ? [tile('SNR against rated output', 'rated', lr((c) => m(res.snrRated[c], 1), 'dB'), res.rated + ' (Project page)')] : []),
        // with an external gain the large figure is the input-referred one, as the foot and the Noise tile say, and the output's beside it
        tile('Noise density at 1 kHz', 'noise_density', lr((c) => { const d = C[c].density; if (!d) return DASH; const inp = d.input && d.input['1000'], hw = ok(inp) ? (d.inputHw || {})['1000'] : (d.atHw || {})['1000']; return QA.density(ok(inp) ? inp : d.at['1000'], hw); }, 'nV/√Hz',
          (c) => { const d = C[c].density; if (!d) return ''; const inp = d.input && d.input['1000'], hw = d.atHw || {}; return ok(inp) ? QA.density(d.at['1000'], hw['1000']) + ' at the output' : 'at 100 Hz ' + QA.density(d.at['100'], hw['100']) + ' · at 10 kHz ' + QA.density(d.at['10000'], hw['10000']); }),
          res ? (S.extGain ? 'Input-referred: the output’s, less the ' + S.extGain + ' dB external gain' : 'Type the device’s gain under Display for its input noise') : ''),
        tile('Offset at the inputs', 'dc', lr((c) => sg(C[c].dc_mv, 2), 'mV'), res ? 'The analyzer’s own · a device’s DC doesn’t show (AC-coupled)' : ''),
        tile('Floor on +6 / +42 dBV', 'floors', ['L', 'R'].map((c) => row(c, fl ? m(fl['6'][c], 1) + ' / ' + m(fl['42'][c], 1) : DASH, 'dBV', fl || !res ? '' : 'disabled')), fl ? (Object.keys(fl).length > 2 ? 'Every range: ' + Object.keys(fl).sort((a, b) => a - b).map((r) => m(fl[r].L, 0)).join(' ') + ' (left)' : 'Higher ranges, more noise') : 'Off: Floors on other ranges, in the Analysis panel'),
      ];
    },
    fr(res, S, v) {
      const C = res ? res.channels : null;
      // the channels whose readings the run gives: those that played, the right input as the reference, and L over R
      // wherever IN L heard the device, whichever output fed it (a run kept before: those that played)
      const pl = (res && res.channelsRead) || played(res);
      const lr = (fn, unit, subFn, verdict) => ['L', 'R'].map((c) => {
        const on = C && pl.indexOf(c) >= 0;
        return row(c, on ? fn(c) : DASH, unit, on && subFn ? subFn(c) : C && !on ? 'not playing' : '', failOf(verdict, c));
      });
      // what the run read against (a reference that read no signal fell back to the generator, and says so); the setting before a run
      const rel = res ? res.reference === 'Right input' || !!res.referenceMissing : S.ref === 'Right input';
      // the pair's match: only where both channels played (R the reference counts as played); an older run's
      // match made against a silent input is not shown
      const both2 = res && (rel || (played(res).indexOf('L') >= 0 && played(res).indexOf('R') >= 0));
      const mt = both2 && res.match ? res.match : null;
      const tiles = [];
      const LP = res && res.loop;
      if (LP && Object.keys(LP).length) {
        // stability first: the loop's margins on each side of the band
        const ks = Object.keys(LP), lab = (c) => (LP[c].label !== c ? 'L/R' : c);
        const okv = (v) => v !== null && v !== undefined && isFinite(v);
        const hz = (v) => (okv(v) ? QA.hzShort(v) : DASH);
        const pmRow = (c, k) => {
          const s = LP[c][k];
          if (!LP[c].above) return row(lab(c), DASH, '', 'the loop gain never reaches 0 dB');
          return okv(s.pm) ? row(lab(c), m(s.pm, 0), '°', 'at ' + hz(s.crossHz)) : row(lab(c), DASH, '', 'the crossover is beyond the sweep: still ' + sg(s.endDb, 1) + ' dB at ' + hz(s.endHz));
        };
        const gmRow = (c, k) => {
          const s = LP[c][k];
          return okv(s.gm) ? row(lab(c), m(s.gm, 1), 'dB', 'at ' + hz(s.gmHz)) : row(lab(c), DASH, '', 'the phase never reaches ' + (k === 'hf' ? '−' : '+') + '180°');
        };
        tiles.push(tile('Phase margin, high', 'fr_pm', ks.map((c) => pmRow(c, 'hf')), 'Above the band · 45° or more is comfortable'));
        tiles.push(tile('Phase margin, low', 'fr_pm', ks.map((c) => pmRow(c, 'lf')), 'Below the band: small means motorboating'));
        tiles.push(tile('Gain margin, high', 'fr_pm', ks.map((c) => gmRow(c, 'hf')), 'Where the phase reaches −180° · 6 dB or more'));
        tiles.push(tile('Gain margin, low', 'fr_pm', ks.map((c) => gmRow(c, 'lf')), 'Where it reaches +180°; none is safest'));
        tiles.push(tile('Loop gain at 1 kHz', 'fr_loop', ks.map((c) => row(lab(c), sg(LP[c].loop1k, 1), 'dB', 'feedback ' + m(LP[c].feedback1k, 1))), (LP[ks[0]].inverted ? 'Read as −T, the inversion taken out' : 'Read as T: a broken loop') + (LP[ks[0]].inversionUnclear ? ' · unclear: the band’s phase sits near ±90°, so the inversion may be read wrong' : '')));
        tiles.push(tile('Closest to −1', 'fr_closest', ks.map((c) => row(lab(c), m(LP[c].closest.dist, 2), '', hz(LP[c].closest.hz) + ', ' + sg(LP[c].closest.peakingDb, 0) + ' dB')), 'Over 0.7 is comfortable; under 0.4 rings'));
      }
      // the part of 20 Hz – 20 kHz the points cover, which the flatness, the match and the coherence are read over (a run from before it was kept: the band)
      const fb = res && res.flatSpan ? QA.hzShort(res.flatSpan[0]) + ' – ' + QA.hzShort(res.flatSpan[1]) : '20 Hz – 20 kHz';
      if (rel && res && res.referenceMissing) tiles.push(tile('L over R at 1 kHz', 'frmatch', [row('L/R', DASH, '', res.referenceMissing)], 'Right input as reference · the readings are against the generator'));
      else if (rel) tiles.push(tile('L over R at 1 kHz', 'frmatch', [row('L/R', mt ? sg(-mt.at1kDb, 4) : DASH, 'dB', mt && ok(mt.bandMaxDb) ? 'largest ' + sg(-mt.bandMaxDb, 4) + ' dB, ' + fb : '')], 'Right input as reference'));
      else tiles.push(tile('Gain at 1 kHz', 'gain', lr((c) => sg(C[c].gain1k, 3), 'dB'), res ? 'Against the generator at ' + m(res.level, 1) + ' dBV' : 'Run to measure'));
      tiles.push(retakeTile(res, 'Hz'));                    // stepped: a point retaken or left out, near the top, since it shapes the curve
      const cn = (k) => (!k || k.hz === null || k.hz === undefined ? DASH : (k.beyond ? (k.hz < 1000 ? '<' : '>') : '') + QA.hzShort(k.hz));
      const hiRow = (c, a, b) => {                           // the high corner large, the low one beneath
        const on = C && pl.indexOf(c) >= 0, K = on ? C[c].corners || {} : {};
        const hz = K[b] && K[b].hz, big = on && hz ? (K[b].beyond ? '>' : '') + (hz >= 1000 ? m(hz / 1000, hz >= 10000 ? 1 : 2) : m(hz, 0)) : DASH;
        return row(c, big, on && hz ? (hz >= 1000 ? 'kHz' : 'Hz') : '', on ? 'low end ' + cn(K[a]) : C ? 'not playing' : '');
      };
      tiles.push(tile('Bandwidth, −3 dB', 'fr_corners', ['L', 'R'].map((c) => hiRow(c, 'lo3', 'hi3')), res ? 'Against the ' + (S.bwRef === '1 kHz' ? 'gain at ' + QA.hzShort(res.refHz || 1000) : 'passband’s median') + ' · >, <: beyond the sweep' : ''));
      tiles.push(tile('Bandwidth, ±1 dB', 'fr_corners', ['L', 'R'].map((c) => hiRow(c, 'lo1', 'hi1')), res ? 'Against the ' + (S.bwRef === '1 kHz' ? 'gain at ' + QA.hzShort(res.refHz || 1000) : 'passband’s median') + ': where the gain first strays 1 dB, either way' : ''));
      if (res && C && (C.L.sweepThd1k !== undefined || C.R.sweepThd1k !== undefined)) {
        // none found at 1 kHz: "<" and the floor it would have had to pass, and why
        const none = (c) => C[c].sweepThd1k === null || C[c].sweepThd1k === undefined, floor = (c) => (C[c].sweepFloor1k === null || C[c].sweepFloor1k === undefined ? null : C[c].sweepFloor1k);
        const upTo = (c) => (!none(c) && ok(C[c].sweepThdBound1k) && C[c].sweepThdBound1k - C[c].sweepThd1k >= 1 ? 'up to ' + m(C[c].sweepThdBound1k, 1) + ' dB with the harmonics unseen' : '');
        tiles.push(tile('THD from the sweep', 'fr_harm', lr((c) => (none(c) ? (floor(c) === null ? DASH : lt(floor(c), 0)) : m(C[c].sweepThd1k, 1)), 'dB',
          (c) => (none(c) ? 'H2 to H5 all below this sweep’s noise' : upTo(c) || (C[c].sweepThdMax ? 'worst ' + m(C[c].sweepThdMax.db, 1) + ' dB at ' + QA.hzShort(C[c].sweepThdMax.hz) : ''))),
        'At 1 kHz, H2 to H5 · the Harmonics view shows every frequency' + (C && (none('L') || none('R')) ? ' · <: a bound, the sum of what each harmonic could hide under the noise' : '')));
      }
      if (res && C && (C.L.cohMean !== undefined || C.R.cohMean !== undefined)) {
        tiles.push(tile('Coherence', 'fr_coh', lr((c) => m(C[c].cohMean, 3), '', (c) => 'lowest ' + m(C[c].cohMin, 2) + ', at ' + QA.hzShort(C[c].cohMinAt)), 'Mean, ' + fb + ' · 1: the output is all response'));
      }
      if (res && res.stepRiseFloorUs !== null && res.stepRiseFloorUs !== undefined) {
        const rise = (c) => C[c].stepRiseUs !== null && C[c].stepRiseUs !== undefined;
        tiles.push(tile('Step response', 'fr_step', lr((c) => (rise(c) ? m(C[c].stepRiseUs, 1) : DASH), 'µs',
          (c) => (rise(c) ? 'overshoot ' + m(C[c].stepOvershootPct, 1) + ' %' + (C[c].ringKhz ? ' · rings at ' + m(C[c].ringKhz, 1) + ' kHz' : '') + (ok(C[c].stepSagPct) && Math.abs(C[c].stepSagPct) >= 1 ? ' · sags ' + m(C[c].stepSagPct, 1) + ' %' : '') : 'no settled step: the response is far from flat')),
          'Rise time, 10 % to 90 %' + (QA.riaaCurve(res) ? ', against ' + QA.riaaCurve(res) : '') + ' · a flat device reads ' + m(res.stepRiseFloorUs, 1) + ' µs' + (ok(res.stepOvershootFloorPct) && res.stepOvershootFloorPct >= 0.5 ? ' and ' + m(res.stepOvershootFloorPct, 1) + ' % overshoot' : '') + ' here' + (res.reference === 'Right input' ? ' · L: L over R' : '')));
      }
      const smoothed = res && res.smoothing && res.smoothing !== 'None' ? ', on the curve smoothed to 1/' + res.smoothing + ' octave' : '';
      tiles.push(tile('Flatness', 'flat', lr((c) => { const dp = Math.max(Math.abs(C[c].flatMin || 0), Math.abs(C[c].flatMax || 0)) >= 1 ? 1 : 3; return m(C[c].flatMin, dp) + ' / ' + sg(C[c].flatMax, dp); }, 'dB', null, v), fb + smoothed + ': lowest / highest, against ' + QA.hzShort((res && res.refHz) || 1000) + (res && res.reference === 'Right input' ? ' · L: L over R; R: the reference itself, against the generator' : ''), { verdict: v }));
      if (v && v.within) {
        const W = v.within, e = (k) => (!k ? DASH : (k.beyond ? (k.hz < ((res && res.refHz) || 1000) ? '<' : '>') : '') + QA.hzShort(k.hz));
        tiles.push(tile('Inside the ±' + m(v.limit, v.limit < 1 ? 2 : 1) + ' dB limit', 'fr_within', ['L', 'R'].map((c) => (W[c] ? row(c, e(W[c].hi).replace(/ k?Hz$/, ''), /kHz$/.test(e(W[c].hi)) ? 'kHz' : 'Hz', 'low end ' + e(W[c].lo)) : row(c, DASH, '', c === 'R' && res && res.reference === 'Right input' ? 'the reference: not judged' : pl.indexOf(c) >= 0 && C ? 'not within it, even at ' + QA.hzShort(res.refHz || 1000) : C ? 'not playing' : ''))), 'The flatness limit, on the curve as drawn: of the gain at ' + QA.hzShort((res && res.refHz) || 1000) + ', outward from it · >, <: beyond the sweep'));
      }
      // where the 20 Hz and 20 kHz readings were taken when the points don't reach them (a stepped sweep's end tones)
      const ra = (C && ((C.L && C.L.readAt) || (C.R && C.R.readAt))) || {};
      const readNote = (keys) => keys.filter((k) => ra[k]).map((k) => 'read at ' + QA.hzShort(ra[k])).join(', ');
      const withRead = (foot, keys) => (readNote(keys) ? foot + ' · ' + readNote(keys) : foot);
      tiles.push(tile('Phase at 20 Hz / 20 kHz', 'ph', lr((c) => sg(C[c].phase20, 2) + ' / ' + sg(C[c].phase20k, 2), '°'), withRead(res && res.reference === 'Right input' ? 'L: L over R · R: the reference, against the generator' + (QA.riaaCurve(res) ? ' · against ' + QA.riaaCurve(res) : '') : QA.riaaCurve(res) ? 'Against ' + QA.riaaCurve(res) + ': the deviation’s phase, delay removed' : 'Against the generator, delay removed', ['20', '20000'])));
      // no reading (null) is a dash, never null / 1000 = 0 ms; one whose sweep is read from above 20 Hz says so
      const f0 = (c) => { const gr = res && res.graph && res.graph[c]; return gr && gr.f && gr.f.length ? gr.f[0] : null; };
      tiles.push(tile('Group delay at 20 Hz', 'fr_view', lr((c) => (ok(C[c].gd20us) ? m(C[c].gd20us / 1000, 2) : DASH), 'ms',
        (c) => (ok(C[c].gd20us) || !(f0(c) > 20) ? '' : 'the sweep is read from ' + QA.hzShort(f0(c)))), withRead('From the phase slope', ['20'])));
      tiles.push(tile('Channel match', 'frmatch', [row('R−L', mt ? sg(mt.at1kDb, 3) : DASH, 'dB', mt && ok(mt.bandMaxDb) ? 'largest ' + sg(mt.bandMaxDb, 3) + ' dB, at ' + QA.hzShort(mt.bandMaxAt) : '')], mt ? 'At 1 kHz, and the largest difference across ' + fb : res ? 'Needs both channels' : ''));
      // the phase between the channels across the band: the largest, where, and at 10 kHz (a stereo spec's "±2° 20 Hz – 20 kHz")
      if (mt && mt.phaseDevDeg !== undefined && mt.phaseDevDeg !== null) tiles.push(tile('Phase between the channels', 'frmatch_phase', [row('R−L', sg(mt.phaseDevDeg, 2), '°', 'largest, at ' + QA.hzShort(mt.phaseDevAt)),
        row('R−L', mt.phase10kDeg === null ? DASH : sg(mt.phase10kDeg, 2), mt.phase10kDeg === null ? '' : '°', 'at 10 kHz')], 'Right against left, ' + fb + ': what sets the stereo image'));
      const stepped = res && res.method === 'Stepped';
      // the time from the analyzer's outputs back to its inputs, as the sweep found it; the analyzer's own part of it is known, and is what
      // the phase has taken out; the rest is the device's (the stepped method doesn't measure it; the noise method fits it, as the sweep does)
      const assumed = stepped;
      const found = (c) => (!assumed && C[c].fittedDelayFrames !== null && C[c].fittedDelayFrames !== undefined && res.fs ? C[c].fittedDelayFrames / res.fs * 1000 : null);
      const extra = (c) => C[c].extraDelayUs;
      tiles.push(tile('Delay, outputs to inputs', 'delay', lr((c) => m(found(c) !== null ? found(c) : C[c].delayMs, 3), 'ms',
        (c) => (C[c].delayMs === null || C[c].delayMs === undefined ? '' : found(c) === null ? 'the analyzer’s own, not measured' : extra(c) === null || extra(c) === undefined ? '' : Math.abs(extra(c)) < 2 ? 'the device adds none'
          : 'the device adds ' + (Math.abs(extra(c)) < 1000 ? sg(extra(c), 0) + ' µs' : sg(extra(c) / 1000, 3) + ' ms'))),
        !res ? '' : assumed ? 'The stepped method takes the analyzer’s own delay as known and doesn’t measure the device’s'
          : 'Found by the ' + (res.method === 'Noise' ? 'noise' : 'sweep') + ' where the impulse response peaks, from the outputs to the inputs' + (C && C.L.delayMs !== null && C.L.delayMs !== undefined ? ' · ' + m(C.L.delayMs, 3) + ' ms of it is the analyzer’s own, which is what the phase has taken out' : '')));
      return tiles;
    },
    tvf(res, S, v, settings) {
      const steps = res ? res.steps : [];
      const C = res ? res.channels : null;
      const pl = played(res);
      const lr = (fn, unit, subFn, verdict) => ['L', 'R'].map((c) => {
        const on = C && C[c] && pl.indexOf(c) >= 0;
        return row(c, on ? fn(c) : DASH, unit, on && subFn ? subFn(c) : C && !on ? 'not playing' : '', failOf(verdict, c));
      });
      const plan = tvfPlan(settings.tvf);
      const first = steps.length ? steps[0] : null;
      return [
        tile('Worst THD+N', 'worst', lr((c) => m(C[c].worstThdn, 1), 'dB', (c) => 'at ' + QA.hzShort(C[c].worstAt), v), res ? bandText(res.band) + wtOf(res) : 'Run to measure', { verdict: v, menus: menus('tvf', S) }),
        // every step's harmonics above the band: the best is the noise alone, and says so
        tile('Best THD+N', 'best', lr((c) => m(C[c].bestThdn, 1), 'dB', (c) => 'at ' + QA.hzShort(C[c].bestAt) + (C[c].bestBlind ? ' · noise only: its harmonics are above the band' : ''))),
        res && res.outside ? tile('Level, first tone', 'st_outside', lr((c) => m(first && first[c] ? first[c].fundamental : null, 2), 'dBV', () => first ? 'at ' + QA.hzShort(first.f) : ''), 'No phase: the tones came from outside, not the generator')
          : tile('Phase, first / last step', 'phband', lr((c) => sg(C[c].phaseFirst, 2) + ' / ' + sg(C[c].phaseLast, 2), '°'), first ? QA.hzShort(first.f) + ' / ' + QA.hzShort(steps[steps.length - 1].f) + ', delay removed' : ''),
        tile(res && res.outside ? 'Response, lowest / highest' : 'Gain, lowest / highest', res && res.outside ? 'st_outside' : 'gainspread', lr((c) => sg(C[c].gainMin, 3) + ' / ' + sg(C[c].gainMax, 3), 'dB'),
          res && res.outside && res.outside.ref ? 'Against the tone at ' + QA.hzShort(res.outside.ref.hz) : 'Against the generator'),
        tile('THD at the first step', 'thd20', ['L', 'R'].map((c) => {
          // no harmonic clear of the noise: "<" the most the harmonics could hold unseen at that step, where the step has it
          // harmonics on a mains multiple left out (their hum reads as distortion): named, and no '<' bound, which counts them
          const x = C && C[c] && pl.indexOf(c) >= 0 ? C[c] : null, fl = first && first[c] ? first[c].thdBound : null, none = x && (x.thdFirst === null || x.thdFirst === undefined);
          // no harmonic could be looked for there (the tone too few bins up), which is not none above the noise
          if (none && first && first[c] && first[c].harmonicsUnread) return row(c, DASH, '', first[c].harmonicsBeside ? BESIDE : UNREAD);
          const out = x && x.thdFirstLeftOut && x.thdFirstLeftOut.length ? x.thdFirstLeftOut.map((h) => 'H' + h).join(', ') + ' left out: on the mains' : '';
          if (out) return row(c, none ? DASH : m(x.thdFirst, 1), 'dB', out);
          return none && fl !== null && fl !== undefined ? row(c, lt(fl, 1), 'dB', 'no harmonic above the noise') : lr((cc) => m(C[cc].thdFirst, 1), 'dB', (cc) => (C[cc].thdFirst === null || C[cc].thdFirst === undefined ? 'no harmonic above the noise' : QA.pct(C[cc].thdFirst)))[c === 'L' ? 0 : 1];
        }), first ? 'At ' + QA.hzShort(first.f) : ''),
        res && res.outside ? tile('Tones heard', 'st_outside', [row('L R', String(steps.length), '', res.stopped ? 'stopped' : 'in ' + QA.secs(res.outside.heardS))], 'Each recorded once it held steady')
          : tile('Steps', 'steps', [row('L R', res ? String(steps.length) : String(plan.length), '', res ? (res.stopped ? 'stopped' : 'done') : '≈ ' + QA.secs(QA.sweepTime('tvf', S, plan)))],
            // the run's own steps say whether they settled, not the page's Settling as it stands now
            res ? [steps.filter((s) => s.settled === false).length ? steps.filter((s) => s.settled === false).length + ' never settled'
              : steps.length && steps.every((s) => s.settled === true) ? 'Every step settled'
                : (res.retaken || []).length || !steps.every((s) => s.settled === null || s.settled === undefined) ? '' : 'Every step read once', retakeFoot(res, 'Hz')].filter(Boolean).join(' · ') : 'Planned'),
      ];
    },
    imp(res) {
      const Z = res ? res.channels.Z : null;
      // 4 figures, the prefix by the size (a negative R by its magnitude, the sign kept) and settled after rounding
      // n: the figures the value holds, where fewer (at1k.rFigures: a capacitor's R is noise)
      const ohm = (z, n = 4) => {
        if (z === null || z === undefined || !isFinite(z)) return [DASH, ''];
        const st = [[1e6, 'MΩ'], [1e3, 'kΩ'], [1, 'Ω'], [1e-3, 'mΩ']];
        let i = st.findIndex(([k]) => Math.abs(z) >= k);
        if (i < 0) i = st.length - 1;
        if (i > 0 && Math.abs(+(z / st[i][0]).toPrecision(n)) >= 1000) i -= 1;
        return [(z / st[i][0]).toPrecision(n).replace('-', '−'), st[i][1]];
      };
      const one = (label, p, sub) => row(label, p[0], p[1], sub || '');
      const a = Z ? Z.at1k : null;
      // a reactance within its own noise is named neither L nor C: "<" and the bound it lies below
      const xb = a && !a.lH && !a.cF && a.xBoundOhm ? ohm(a.xBoundOhm) : null;
      const off1k = Z && (Z.z1k === null || Z.z1k === undefined) ? '1 kHz not in the sweep' : '';   // nothing is read there: a dash, and why
      chPlain = true;                                 // R and L here are resistance and inductance, not the right and left channels
      try {
        return tsTiles(res && res.ts).concat([
        tile('|Z| at 1 kHz', 'imp', [one('Z', Z ? ohm(Z.z1k) : [DASH, ''], off1k || (Z ? sg(Z.phase1k, 1) + '°' : ''))], res ? (res.part || 'The part') + ' through ' + res.rs + ' Ω' : 'Run to measure'),
        tile('As a series circuit at 1 kHz', 'imp', [one('R', a ? ohm(a.r, a.rFigures || 4) : [DASH, ''], off1k), one(a && a.cF ? 'C' : xb ? 'X' : 'L', a ? (a.lH ? [QA.si(a.lH, 'H'), ''] : a.cF ? [QA.si(a.cF, 'F'), ''] : xb ? ['<' + xb[0], xb[1]] : [DASH, '']) : [DASH, ''], off1k || (xb ? 'no reactance measurable' : a && !a.lH && !a.cF && a.xWhy ? 'not read: ' + a.xWhy : ''))], 'R plus a reactance as L or C'),
        tile('Lowest and highest', 'imp', [one('min', Z ? ohm(Z.min.ohm) : [DASH, ''], Z ? 'at ' + QA.hzShort(Z.min.hz) : ''), one('max', Z ? ohm(Z.max.ohm) : [DASH, ''], Z ? 'at ' + QA.hzShort(Z.max.hz) : '')], 'A loudspeaker’s peak is its resonance'),
        tile('At 20 Hz / 20 kHz', 'imp', [one('Z', Z ? [ohm(Z.z20).join(' ') + ' / ' + ohm(Z.z20k).join(' '), ''] : [DASH, ''])]),
        ]);
      } finally { chPlain = false; }
    },
    gen(res, S, v, all) { return T.thd(res, S, v, all); },
    wf(res, S, v) {
      const C = res ? res.channels : null;
      const pc = (x) => (x === null || x === undefined || !isFinite(x) ? DASH : Math.abs(x) >= 0.01 ? x.toFixed(3) : Math.abs(x) >= 0.001 ? x.toFixed(4) : QA.plain(x, 2));   // millionths of a percent are shown, not 0.000 (nor 4.0e-7)
      const two = (fn) => ['L', 'R'].map((c) => { const x = C && C[c]; const p = x ? fn(x) : [DASH, '', C ? 'no test tone' : '']; return row(c, p[0], p[1], p[2], x && p[3]); });
      return [
        tile('Wow & flutter' + (res ? ', ' + res.standard : ''), 'wf_standard', two((x) => [pc(x.reading), '%', res.how, failOf(v, x === C.L ? 'L' : 'R')]), res ? 'At ' + m(res.carrier, 0) + ' Hz' + (res.plays ? ', the analyzer’s own tone' : '') : 'Run to measure', { verdict: v }),
        tile('Weighted and unweighted', 'wf_standard', two((x) => [pc(x.weightedPeak) + ' / ' + pc(x.unweightedPeak), '%', 'RMS ' + pc(x.weightedRms) + ' / ' + pc(x.unweightedRms) + ' % · average ' + pc(x.weightedAvg) + ' %']), res && res.peakHow ? res.peakHow.charAt(0).toUpperCase() + res.peakHow.slice(1) + ', weighted / unweighted' : 'Peak, weighted / unweighted'),
        tile('Wow and flutter, apart', 'wf', two((x) => [pc(x.wowRms) + ' / ' + pc(x.flutterRms), '%', 'drift ' + pc(x.driftRms) + ' %']), 'Unweighted RMS: wow 0.5–6 Hz / flutter 6–' + (res && res.flutterBand ? res.flutterBand[1] : 200) + ' Hz'),
        tile('Speed', 'wf_speed', two((x) => [sg(x.speedErrorPct, 4), '%', m(x.carrierHz, 2) + ' Hz against ' + m(res.nominal, 0)]), 'The tone’s mean against the test tone’s: the speed error'),
        tile('The largest line', 'wf_view', two((x) => (x.lines && x.lines.length ? [pc(x.lines[0].pct), '%', 'at ' + QA.hzShort(x.lines[0].hz) + (x.lines[1] ? ' · next ' + pc(x.lines[1].pct) + ' % at ' + QA.hzShort(x.lines[1].hz) : '')] : [DASH, '', 'no line above the rest'])), 'In the speed’s spectrum: a line at f Hz is something turning f times a second'),
      ];
    },
    pop(res, S, v) {
      const C = res ? res.channels : null;
      const two = (fn) => ['L', 'R'].map((c) => { const x = C && C[c]; const p = x ? fn(x) : [DASH, '', '']; return row(c, p[0], p[1], p[2], x && p[3]); });
      const tiles = [
        tile('Largest peak', 'pop', two((x) => { if (!x.found) return [DASH, '', 'no peak above the noise']; const p = QA.vParts(Math.abs(x.peakV)); return [(x.peakV < 0 ? '−' : '+') + p[0], p[1], m(x.atS, 2) + ' s in', failOf(v, x === C.L ? 'L' : 'R')]; }), res ? 'In ' + m(res.duration, 1) + ' s of listening on ' + (res.inputRange ? '+' + res.inputRange : '0') + ' dBV' : 'Run, then switch the device', { verdict: v }),
        tile('Lasts', 'pop', two((x) => (x.found && x.widthMs !== null ? [m(x.widthMs, x.widthMs < 10 ? 2 : 1), 'ms', ''] : [DASH, '', ''])), 'From the first sample to the last over a tenth of the peak'),
        tile('A-weighted peak', 'pop', two((x) => (x.found && x.peakADbv !== null && x.peakADbv !== undefined ? [m(x.peakADbv, 1), 'dBV', QA.vParts(x.peakAV).join(' ')] : [DASH, '', ''])), '20 Hz to 20 kHz, A-weighted: how click-and-pop figures are quoted (1 mV is −60 dBV)'),
      ];
      if (res && res.loadOhms) tiles.push(tile('Energy', 'pop', two((x) => (x.found && x.energyJ !== null ? QA.si(x.energyJ, 'J').split(' ').concat(['']) : [DASH, '', ''])), 'Into the ' + res.loadOhms + ' Ω load, over the time it lasts'));
      tiles.push(tile('Quietest quarter second', 'pop', two((x) => [m(x.quietDbv, 1), 'dBV', QA.vParts(x.quietRms).join(' ')]), 'What the pop stands out of'));
      return tiles;
    },
    cmrr(res, S, v, all) {
      const C = res ? res.channels : null, pl = played(res);
      // a rejection to the places it carries (whole dB near the floor); every bound in whole dB, rounded down
      // (a mark beside a tone made a bound by the hum says so; a run stored before carried no hum, so the graph's lists are looked at)
      const val = (x, c) => (!x ? [DASH, '', ''] : x.db === null || x.db === undefined ? (x.hum || (x.tones || []).some((t) => hummed(c, t)) ? ['>' + m(outward(x.floor, 0, false), 0), 'dB', 'a bound: the hum at a tone beside it'] : x.mixed ? ['>' + m(outward(x.floor, 0, false), 0), 'dB', MIXED] : ['>' + m(outward(x.floor, 0, false), 0), 'dB', 'the leak is ' + BELOW]) : [m(x.db, ok(x.dp) ? x.dp : 1), 'dB', '']);
      const rowsAt = (key) => ['L', 'R'].map((c) => { const p = C && C[c] ? val(C[c][key], c) : [DASH, '', C && pl.indexOf(c) < 0 ? 'not playing' : '']; return row(c, p[0], p[1], p[2]); });
      const mains = all && all.noise ? all.noise.mains : 60;
      // a tone given as a bound because the input's hum beside it was in its reading (graph hum, mainsOther)
      const hummed = (c, hz) => { const g = (res && res.graph && res.graph[c]) || {}; return (g.hum || []).concat(g.mainsOther || []).some((h) => Math.abs(h - hz) < 0.01); };
      // the footnote names each kind of bound the Lowest rows show, and none where they show none
      const lowFoot = () => {
        const k = [];
        ['L', 'R'].forEach((c) => {
          const x = C && C[c];
          if (!x) return;
          const w = x.worst, kind = !w ? 'floor' : !w.bound ? '' : w.nearFloor ? 'near' : w.noneClear ? 'clear' : hummed(c, w.hz) ? 'hum' : 'floor';
          if (kind && k.indexOf(kind) < 0) k.push(kind);
        });
        const say = { floor: 'the floor there with the threshold on it', hum: 'the reading where the hum there was in it', near: 'near the floor, the lowest reading less its scatter', clear: 'where no one tone stands clear, the lowest reading less its scatter' };
        return k.length ? ' · >: a bound: ' + ['floor', 'hum', 'near', 'clear'].filter((x) => k.indexOf(x) >= 0).map((x) => say[x]).join('; or ') : '';
      };
      return [
        tile('Lowest', 'cmrr', ['L', 'R'].map((c) => { const x = C && C[c]; return !x ? row(c, DASH, '', C ? 'not playing' : '') : x.worst ? (x.worst.bound ? row(c, '>' + m(outward(x.worst.db, 0, false), 0), 'dB', x.worst.nearFloor ? 'near the floor: ' + (x.worst.counted > 1 ? 'the lowest of ' + x.worst.counted + ' readings, ±2 dB each' : 'one reading, ±2 dB') : x.worst.noneClear ? 'no one tone stands clear: the lowest of ' + x.worst.counted + ' readings, ±' + (ok(x.worst.spread) ? x.worst.spread : 0).toFixed(1) + ' dB each' : 'at ' + QA.hzShort(x.worst.hz) + (hummed(c, x.worst.hz) ? ' · a bound: the hum there' : ' · a bound: nothing came through there')) : row(c, m(x.worst.db, ok(x.worst.dp) ? x.worst.dp : 1), 'dB', 'at ' + QA.hzShort(x.worst.hz))) : row(c, '>' + m(outward(x.floorWorst, 0, false), 0), 'dB', 'the leak is ' + BELOW); }), res ? 'The least the input rejects, anywhere in the sweep' + lowFoot() : 'Run to measure'),
        tile('At ' + mains + ' Hz', 'cmrr', rowsAt(mains === 50 ? 'at50' : 'at60'), 'The mains frequency: what hum on the cable meets'),
        tile('At 1 kHz', 'cmrr', rowsAt('at1k')),
        tile('At 10 kHz', 'cmrr', rowsAt('at10k'), res ? 'Electronically balanced inputs fall 6 dB an octave up here' : ''),
        retakeTile(res, 'Hz'),
      ];
    },
    trend(res, S, v) {
      const C = res ? res.channels : null;
      const st = (c, k) => (C && C[c] ? C[c][k] : null);
      const tone = res ? res.signal === 'Tone' : S.signal === 'Tone';
      const off = (c) => res && tone && played(res).indexOf(c) < 0;             // a channel the tone didn't play: no tone of its own
      const two = (k, fn, unit, sub) => ['L', 'R'].map((c) => { const x = st(c, k); return row(c, x ? fn(x) : DASH, x ? unit : '', x && sub ? sub(x) : !x && off(c) ? 'not playing' : ''); });
      const B = res && res.balance;
      if (res && res.hand) {
        const H = res.hand;
        const tl = [
          tile('Readings by hand', 'trend_hand', two('level', (x) => m(x.min, 2) + ' to ' + m(x.max, 2), 'dBV', (x) => 'span ' + m(x.span, 2) + ' dB'), res.points + ' readings against ' + H.what.charAt(0).toLowerCase() + H.what.slice(1)),
          tile('Balance, R−L, at most', 'trend_hand', [row('R−L', B ? sg(B.worst, 2) : DASH, 'dB', B ? 'at ' + B.at : '')], B ? 'first ' + sg(B.first, 2) + ' · last ' + sg(B.last, 2) + ' dB' : ''),
        ];
        if (tone) tl.push(tile('THD+N, lowest to highest', 'trend', two('thdn', (x) => m(x.min, 1) + ' / ' + m(x.max, 1), 'dB', (x) => 'last ' + m(x.last, 1)), 'Against the tone'));
        return tl;
      }
      const tiles = [
        tile('Balance, R−L', 'trend_show', [row('R−L', B ? sg(B.last, 3) : DASH, 'dB', B ? 'first ' + sg(B.first, 3) + ' · at most ' + sg(B.worst, 3) : '')], 'The right input’s level less the left’s'),
        tile('Level, first to last', 'trend', two('level', (x) => sg(x.drift, 3), 'dB', (x) => m(x.first, 2) + ' → ' + m(x.last, 2) + ' dBV'), res ? res.points + ' readings over ' + QA.clock(res.duration) : 'Run to measure'),
        tile('Level, span', 'trend', two('level', (x) => m(x.span, 3), 'dB', (x) => 'jump ' + m(x.step, 3) + ' at ' + QA.clock(x.stepAt) + (x.sd !== undefined ? ' · σ ' + m(x.sd, 3) + ' dB' : '')), 'Highest less lowest · the largest jump between two readings · σ: the standard deviation'),
      ];
      if (tone) tiles.push(tile('THD+N, lowest to highest', 'trend', two('thdn', (x) => m(x.min, 1) + ' / ' + m(x.max, 1), 'dB', (x) => 'last ' + m(x.last, 1)), 'Against the tone'));
      // each channel in its own unit (one 1.002 kHz, the other 997 Hz)
      tiles.push(tile('Frequency', 'trend_show', ['L', 'R'].map((c) => { const x = st(c, 'hz'); if (!x) return row(c, DASH, '', off(c) ? 'not playing' : ''); const k = x.mean >= 1000; return row(c, k ? m(x.mean / 1000, 5) : m(x.mean, 3), k ? 'kHz' : 'Hz', 'span ' + m(x.span / x.mean * 1e6, 1) + ' ppm'); }), 'Of the largest tone · how far it wandered'));
      tiles.push(tile('DC, span', 'trend_show', two('dc', (x) => m(x.span * 1000, 3), 'mV', (x) => m(x.first * 1000, 3) + ' → ' + m(x.last * 1000, 3)), 'Through AC-coupled inputs: only a change shows'));
      return tiles;
    },
    maxout(res, S, v) {
      const C = res ? res.channels : null, pl = played(res), W = res && res.loadOhms;
      // over the target at every level tried: there is no maximum to give, so a dash, the reason beside it
      const big = (x) => { if (!x || x.dbv === null || x.dbv === undefined || (!x.reached && /^over/.test(x.why || ''))) return [DASH, '']; const p = W ? QA.wParts(x.watts) : QA.vParts(x.volts); return [(x.reached ? '' : x.why === 'compression' || x.why === 'THD floor' ? '≤' : '>') + p[0], p[1]]; };
      const lr = (pick, sub) => ['L', 'R'].map((c) => { const on = C && C[c] && pl.indexOf(c) >= 0, x = on ? pick(C[c]) : null, p = big(x); return row(c, p[0], p[1], on && x ? sub(x) : C && !on ? 'not playing' : ''); });
      const tgt = res ? res.target + ' % ' + res.metric : S.target + ' % ' + S.metric;
      // a rating into another load than the one connected: the comparison is of its voltage, named
      const onRated = res && res.ratedByVolts && res.ratedVoltsText ? ' dB on the rated ' + res.ratedVoltsText : ' dB on rated';
      const tiles = [
        tile('Maximum output', 'maxout', lr((x) => x, (x) => (x.reached ? m(x.dbv, 2) + ' dBV' + (x.againstRatedDb !== undefined && x.againstRatedDb !== null ? ' · ' + sg(x.againstRatedDb, 1) + onRated : '') : x.why || '')), res ? 'At ' + tgt + ' · ' + QA.hzShort(res.freq) + (W ? ' · into ' + W + ' Ω' : '') + ' · >: not reached' : 'Run to measure'),
        tile('Input for it', 'maxout', ['L', 'R'].map((c) => { const on = C && C[c] && pl.indexOf(c) >= 0; const p = on && C[c].genDbv !== null ? QA.vParts(Math.pow(10, C[c].genDbv / 20)) : [DASH, '']; return row(c, p[0], p[1], on && C[c].genDbv !== null ? m(C[c].genDbv, 2) + ' dBV · gain ' + sg(C[c].gain, 2) + ' dB' : ''); }), 'The sensitivity: what the generator played to get there'),
      ];
      if (res && res.burst) {
        // the burst lasts its cycles at its own frequency: 20 ms at 1 kHz, 200 ms at 100 Hz
        const burstLasts = (b) => { if (!b.hz) return 'the burst'; const t = b.cyclesOn / b.hz; return t < 1 ? +(1000 * t).toPrecision(3) + ' ms' : +t.toPrecision(3) + ' s'; };
        tiles.push(tile('Burst output', 'maxout_mode', lr((x) => x.burst, (x) => (x.reached ? m(x.dbv, 2) + ' dBV' : x.why || '')), res.burst.cyclesOn + ' cycles ' + (res.burst.hz ? 'at ' + QA.hzShort(res.burst.hz) + ' ' : '') + (res.burst.cyclesBefore ? 'after ' + res.burst.cyclesBefore + ' at −' + res.burst.downDb + ' dB' : 'one a block, ' + res.burst.downDb + ' dB down between') + ' (after CEA-2006)'));
        tiles.push(tile('Dynamic headroom', 'maxout_mode', ['L', 'R'].map((c) => { const on = C && C[c] && pl.indexOf(c) >= 0, h = on && C[c].burst ? C[c].burst.headroomDb : null, hr = on && C[c].burst ? C[c].burst.headroomRatedDb : null; return row(c, h === null || h === undefined ? DASH : sg(h, 2), 'dB', on && (h === null || h === undefined) ? 'needs both reached' : hr !== null && hr !== undefined ? sg(hr, 2) + (res.ratedByVolts && res.ratedVoltsText ? onRated : ' dB against rated') : ''); }), 'Burst over steady: what the supply gives for ' + burstLasts(res.burst)));
      }
      if (res && res.mode === 'Across frequency') {
        // an edge's mark by which end it is: the low edge beyond the sweep lies under it (<), the high over it (>); one read
        // off a point only at most a figure lies no further out (≥ low, ≤ high); ? where the walk ended unknown
        const e = (k, side) => (!k ? DASH : (k.beyond ? (side === 'lo' ? '<' : '>') : k.atMost ? (side === 'lo' ? '≥' : '≤') : '') + QA.hzShort(k.hz) + (k.unknown ? '?' : ''));
        const refOf = (c) => (C && C[c] && ok(C[c].refHz) ? QA.hzShort(C[c].refHz) : C && C[c] && ok(C[c].hz) ? QA.hzShort(C[c].hz) : 'the reference');
        const bwRow = (c, b, none) => (!b ? row(c, DASH, '', none) : b.underAtRef ? row(c, DASH, '', 'already ' + m(b.refDbv - b.atRefDbv, 1) + ' dB under at ' + refOf(c)) : row(c, e(b.hi, 'hi').replace(/ k?Hz\??$/, (t) => (/\?$/.test(t) ? '?' : '')), /kHz\??$/.test(e(b.hi, 'hi')) ? 'kHz' : 'Hz', 'low end ' + e(b.lo, 'lo')));
        // the foot's key: only the signs the tile's edges carry
        const marks = (key) => {
          const shown = ['L', 'R'].map((c) => { const b = C && C[c] && C[c][key]; return b && !b.underAtRef ? e(b.lo, 'lo') + ' ' + e(b.hi, 'hi') : ''; }).join(' ');
          return (/[<>]/.test(shown) ? ' · <, >: beyond the sweep' : '') + (/[≥≤]/.test(shown) ? ' · ≥, ≤: read off a point that is only at most a figure, so no further out' : '')
            + (/\?/.test(shown) ? ' · ?: a limit, or a point only at most a figure, ended the search there: unknown beyond' : '');
        };
        tiles.push(tile('Half power', 'maxout_mode', ['L', 'R'].map((c) => bwRow(c, C && C[c] && C[c].bandwidth, C && C[c] ? 'needs the reference reached' : '')), 'Where maximum output is 3 dB under its value at ' + (C && (C.L || C.R) && ok((C.L || C.R).refHz) ? QA.hzShort((C.L || C.R).refHz) : '1 kHz') + marks('bandwidth')));
        if (C && ['L', 'R'].some((c) => C[c] && C[c].ratedBandwidth)) tiles.push(tile('Power bandwidth', 'rated', ['L', 'R'].map((c) => bwRow(c, C && C[c] && C[c].ratedBandwidth, 'not measured')), (res.ratedByVolts && res.ratedVoltsText ? 'Where maximum output falls 3 dB under the rated output\'s voltage (' + res.ratedVoltsText + ')' : 'Where maximum output falls to half the rated power') + marks('ratedBandwidth')));
      }
      tiles.push(tile('Search', 'maxout', [row('LR', res ? String(res.steps.length) : DASH, '', res ? 'levels tried' : '')], res ? 'Up in 3 dB steps, then halving to 0.1 dB · each channel to its own target' + (res.judgedByThdn && res.judgedByThdn.length ? ' · THD+N judged where THD could not be resolved' : '') : ''));
      return tiles;
    },
    xtalk(res, S, v) {
      const D = res ? res.directions : null;
      // a reading to the places it carries (whole dB near its floor); every bound in whole dB, rounded up
      const val = (x) => (!x ? [DASH, '', ''] : x.db === null || x.db === undefined ? (x.floor !== null && x.floor !== undefined ? (x.hum ? [lt(outward(x.floor, 0, true), 0), 'dB', 'a bound: the hum at a tone beside it'] : x.mixed ? [lt(outward(x.floor, 0, true), 0), 'dB', MIXED] : [lt(outward(x.floor, 0, true), 0), 'dB', BELOW]) : [DASH, '', BELOW]) : [m(x.db, ok(x.dp) ? x.dp : 1), 'dB', '']);
      const rowsAt = (key) => [['L→R', 'LR'], ['R→L', 'RL']].map(([lbl, d]) => { const p = D ? val(key === 'top' ? topAt(d) : D[d][key]) : [DASH, '', '']; return row(lbl, p[0], p[1], p[2]); });
      // the top end as measured: 20 kHz where the sweep reaches it (the app reads there), else its last tone (an ISO
      // 2/3-octave series ends at 16 kHz); before a run, the end it will play
      const topEnd = (d) => {
        const X = D[d], n = (X.f || []).length;
        if (res.ends && X.atHi) return X.atHi;                 // the app's own reading at the series' top tone
        if (X.at20k || !n) return X.at20k;
        const i = n - 1, ok = (x) => x !== null && x !== undefined;
        if ((X.unheard || []).indexOf(X.f[i]) >= 0) return null;   // its driven input held no tone: not read
        return ok(X.db[i]) ? { hz: X.f[i], db: X.db[i], dp: (X.dp || [])[i] } : { hz: X.f[i], db: null, floor: ok((X.bound || [])[i]) ? X.bound[i] : (X.floor || [])[i], bound: true };
      };
      // a top tone given as a bound because the listening input's hum was in its reading (the graph's lists) says so
      const topAt = (d) => {
        const x = topEnd(d), X = D[d];
        return x && (x.db === null || x.db === undefined) && !x.hum && (X.hum || []).concat(X.mainsOther || []).some((h) => Math.abs(h - x.hz) < 0.01) ? Object.assign({}, x, { hum: true }) : x;
      };
      const planTop = () => { const p = S.method === 'Sweep' ? [S.stop] : QA.stepPoints({ start: S.start, stop: S.stop, pts: S.pts, spacing: 'Log' }, 'tvf'); const t = p[p.length - 1]; return t && t < 20000 / 1.05 ? t : 20000; };
      const topHz = D ? (res.ends && res.ends.hi ? res.ends.hi : ['LR', 'RL'].some((d) => D[d].at20k) ? 20000 : Math.max.apply(null, ['LR', 'RL'].map((d) => (D[d].f || []).slice(-1)[0] || 0)) || 20000) : planTop();
      // a tile with a "<" in it says what that is: the leak couldn't be told from the listening channel's own noise, which is at that level
      // (a mark between a counted tone and an uncounted one is a bound for that reason, not because the leak there is under the noise)
      // (and a bound because the input's hum beside the mark was in a tone's reading says that, as its row does)
      const lessFoot = (xs) => {
        const b = xs.filter((x) => x && (x.db === null || x.db === undefined)), k = b.map((x) => (x.hum ? 'hum' : x.mixed ? 'mixed' : 'noise'));
        const say = { noise: 'too small to tell from the noise there', mixed: 'a bound, read from the tones either side', hum: 'a bound: the hum at a tone beside it was in its reading' };
        return !b.length ? '' : '<: ' + ['noise', 'mixed', 'hum'].filter((x) => k.indexOf(x) >= 0).map((x) => say[x]).join('; or ') + '; it is no more than this';
      };
      const under = (key) => lessFoot(D ? ['LR', 'RL'].map((d) => D[d][key]) : []);
      const worstRows = [['L→R', 'LR', 'L'], ['R→L', 'RL', 'R']].map(([lbl, d, c]) => {
        const w = D && D[d].worst;
        // a direction not graded (its driven input held no tone, or the sweep's response came past its gate): a dash
        const unread = D && res.channels && res.channels[c] && !ok(res.channels[c].worst) && !ok(res.channels[c].under) && (D[d].unheard || []).length;
        // (late: the sweep's response came past the gate, which is why its bands went unheard, not a silent input)
        if (unread) return row(lbl, DASH, '', D[d].unheard.length !== (D[d].f || []).length ? 'not read above 100 Hz: see the checks' : ok(D[d].late) ? 'not read: the response came too late' : 'not read: no tone on the driven input', failOf(v, c));
        return row(lbl, D ? (w ? (w.bound ? lt(outward(w.db, 0, true), 0) : m(w.db, ok(w.dp) ? w.dp : 1)) : lt(outward(ok(D[d].boundMax) ? D[d].boundMax : D[d].floorBest, 0, true), 0)) : DASH, 'dB', D ? (w ? (w.nearFloor || w.noneClear ? (w.nearFloor || !ok(w.spread) ? 'near the floor: ' : 'no one tone stands clear: ') + (w.counted > 1 ? 'the largest of ' + w.counted + ' readings, ±' : 'one reading, ±') + (w.nearFloor || !ok(w.spread) ? '2' : w.spread.toFixed(1)) + (w.counted > 1 ? ' dB each' : ' dB') : 'at ' + QA.hzShort(w.hz) + (w.bound ? ' · a bound: an uncounted tone could hold this much' : '')) : BELOW + ' everywhere') : '', failOf(v, c));
      });
      return [
        tile('Worst', 'xtalk', worstRows, res ? 'The most of one channel in the other' : 'Run to measure', { verdict: v }),
        tile('At 1 kHz', 'xtalk', rowsAt('at1k'), under('at1k')),
        tile('At 10 kHz', 'xtalk', rowsAt('at10k'), under('at10k')),
        tile('At ' + QA.hzShort(topHz), 'xtalk', rowsAt('top'), res ? 'Capacitance between the channels makes it rise 6 dB an octave' + (D && lessFoot(['LR', 'RL'].map(topAt)) ? ' · ' + lessFoot(['LR', 'RL'].map(topAt)) : '') : ''),
        retakeTile(res, 'Hz'),
      ];
    },
    imd(res, S, v) {
      const C = res ? res.channels : null, pl = played(res), sweep = res ? res.mode !== 'Single' : S.mode !== 'Single', across = res ? res.mode === 'Frequency' : S.mode === 'Frequency';
      const lr = (fn, sub, verdict) => ['L', 'R'].map((c) => {
        const on = C && C[c] && pl.indexOf(c) >= 0;
        const p = on ? fn(c) : [DASH, ''];
        return row(c, p[0], p[1], p[2] !== undefined ? p[2] : on && sub ? sub(c) : C && !on ? 'not playing' : '', failOf(verdict, c));
      });
      const val = (x, floor) => (x === null || x === undefined ? (floor !== null && floor !== undefined ? [lt(floor, 1), 'dB', BELOW + ' · ' + QA.pct(floor)] : [DASH, '', BELOW]) : [m(x, 1), 'dB']);
      // Multitone TD+N not given (imdNotGiven, a third state beside a figure and below the noise): a dash and why, never
      // 'below the noise' (imd.not_given_words says it the same way)
      const notGiven = (code) => (code ? ({ humOnTone: 'a hum line on or beside a tone’s bin', humLeft: 'a hum line left in, the hum left out' }[code] || 'not given') : null);
      // an NPR sweep's bound: a line standing on its own in any notch a line fills (lineAlone) is called a line, as the
      // check, the notch's row and the worst-notch tile call it (readings._npr_line_words says it the same way)
      const lineIn = (c) => ((res && res.steps) || []).some((st) => st[c] && (st[c].notches || []).some((x) => x.nprAtLeast && x.lineAlone)) ? 'a line in a notch' : 'a hum line in a notch';
      const ngSweep = (x, best) => [DASH, '', 'not given at ' + x.notGivenSteps + (x.notGivenSteps > 1 ? ' steps: ' : ' step: ') + notGiven(x.notGivenWhy) + (!best && ok(x.worstSeen) ? ' · at least ' + m(x.worstSeen, 1) + ' dB' : '')];
      // an order below the noise: "<" and that order's own bound (orderBounds), one "<" an order
      const ob = (c, k) => { const b = C && C[c] && C[c].orderBounds; return b && b[k] !== null && b[k] !== undefined ? b[k] : null; };
      const order = (c, k, x, dp) => (x !== null && x !== undefined ? m(x, dp) : ob(c, k) !== null ? lt(ob(c, k), dp) : '—');
      const pctOf = (x) => (x === null || x === undefined ? '' : QA.pct(x));
      // a reading with products under the noise that can add 0.5 dB or more: the seen sum to the most they can make
      // (imdMax), with how many were under the noise; else the figure, or "<" its bound
      const isRange = (x) => ok(x.imd) && ok(x.imdMax) && x.imdMax - x.imd >= 0.5;
      // an input with none of the signal played on it (noSignal): a dash and why, never 'below the noise'
      const NOSIG_IMD = 'no signal', nosigAll = (c) => C[c].noSignalSteps && !ok(C[c].worst) && !ok(C[c].worstMax) && !ok(C[c].unseenBound) && !C[c].notGivenSteps;
      const reading = (x) => (x.noSignal ? [DASH, '', NOSIG_IMD] : x.imdNotGiven ? [DASH, '', 'not given: ' + notGiven(x.imdNotGiven)] : isRange(x) ? [m(x.imd, 1) + ' to ' + m(outward(x.imdMax, 1, true), 1), 'dB', (x.productsRead - x.productsSeen) + ' of ' + x.productsRead + ' products under the noise'] : val(x.imd, ok(x.bound) ? x.bound : x.floor));
      // the third-order products read, as the run lists them (a difference below zero at its positive frequency; one
      // left out where it lies on a tone, a harmonic or another product)
      // an order none of whose products is read: by choice (Read up to order under it) or for the pair (each on a tone, a
      // harmonic or another product, or out of the band). Its dash says so, not 'below the noise', which it was never read against
      const chosenOut = (k) => res && typeof res.maxOrder === 'number' && res.maxOrder < k;
      const unreadOrder = (k) => { const ps = ((C && (C.L || C.R)) || {}).products; return chosenOut(k) || (Array.isArray(ps) && !ps.some((x) => x.order === k)); };
      const orderRow = (c, k, x) => (x !== null && x !== undefined ? [m(x, 1), 'dB'] : unreadOrder(k) ? [DASH, '', chosenOut(k) ? 'not read: up to order ' + res.maxOrder + ' chosen' : 'not read for this pair'] : val(null, ob(c, String(k))));
      const d3Caption = () => { const ps = ((C && (C.L || C.R)) || {}).products || [], p3 = ps.filter((x) => x.order === 3); return chosenOut(3) ? 'Not read · Read up to order: ' + res.maxOrder : p3.length > 1 ? p3.map((x) => QA.hzShort(x.hz)).join(' and ') : p3.length ? QA.hzShort(p3[0].hz) + ' · one product read' : 'Not read for this pair'; };
      // how the products were added, from the channel's own key (AM only adds each pair as phasors, not as powers)
      const sumWords = () => { const k = C && (C.L || C.R) ? (C.L || C.R).summing : null; return k === 'am' ? 'AM only, each pair as a demodulator reads it' : k === 'power' ? 'all added as powers' : k === 'volts' || /voltages/.test(res.summing) ? 'pairs added as voltages' : 'all added as powers'; };
      if (sweep) {
        const d = res && res.drive, U = d ? d.unit : null;
        // where IMD reaches 1 %: refined by halving to 0.1 dB, so three figures in W or V (not four), one decimal in dBV;
        // where the steps either side can't be joined by a line (one read below the noise), the two levels
        const sig3 = (x, u) => (x >= 1 ? [QA.plain(x, 3), u] : x >= 0.001 ? [QA.plain(x * 1000, 3), 'm' + u] : [QA.plain(x * 1e6, 3), 'µ' + u]);
        const lvl = (x, dp) => (U === 'W' && ok(x.watts) ? sig3(x.watts, 'W') : U === 'V' && ok(x.volts) ? sig3(x.volts, 'V') : [m(x.dbv, dp), 'dBV']);
        const at1pct = (c) => {
          const x = C[c].levelAt1pct;
          if (!x) return [DASH, '', C[c].levelAt1pctWhy === 'notGiven' ? 'not read: TD+N not given at a step it may lie at' : C[c].levelAt1pctWhy === 'over' ? 'over 1 % from the first step' : 'not reached in this sweep'];
          if (x.between) {
            const dp = m(x.between[0].dbv, 1) === m(x.between[1].dbv, 1) ? 2 : 1, a = lvl(x.between[0], dp), b = lvl(x.between[1], dp);
            return [(a[1] === b[1] ? a[0] : a.join(' ') + ' ') + '–' + b[0], b[1], 'between these two steps'];
          }
          return lvl(x, 1).concat([x.refined ? 'refined to 0.1 dB' : '']);
        };
        const top = (c) => (ok(C[c].worstMax) ? C[c].worstMax : C[c].unseenBound);      // the most any step can be
        return [
          // NPR: a hum line fills a notch at the worst step: the worst is at most that (worstAtMost)
          tile('Worst IMD', 'imd_ratio', lr((c) => (nosigAll(c) ? [DASH, '', NOSIG_IMD] : C[c].notGivenSteps ? ngSweep(C[c]) : C[c].worstAtMost && ok(C[c].worst) ? [lt(outward(C[c].worst, 1, true), 1), 'dB', lineIn(c) + ' · ' + QA.pct(C[c].worst)] : val(C[c].worst, top(c))), (c) => pctOf(C[c].worst) + (across && C[c].worstAt ? ' at ' + QA.hzShort(C[c].worstAt) : '') + (ok(top(c)) && top(c) - C[c].worst >= 0.5 ? ' · with what is under the noise: < ' + QA.pct(top(c)) : ''), v), res ? res.std + ' · across ' + res.steps.length + (across ? ' frequencies' : ' levels') : 'Run to measure', { verdict: v }),
          // a figure only where every step read one with nothing that matters under the noise; else under bestUnder
          tile('Best IMD', 'imd_ratio', lr((c) => (nosigAll(c) ? [DASH, '', NOSIG_IMD] : C[c].notGivenSteps ? ngSweep(C[c], true) : ok(C[c].best) ? [m(C[c].best, 1), 'dB'] : ok(C[c].bestUnder) ? [lt(outward(C[c].bestUnder, 1, true), 1), 'dB', (C[c].bestAtMost ? lineIn(c) + ' · ' : 'some products under the noise · ') + QA.pct(C[c].bestUnder)] : [DASH, '', BELOW]), (c) => pctOf(C[c].best))),
          ...(across ? [] : [tile('Where IMD reaches 1 %', 'imd_ratio', lr(at1pct))]),
          tile('At the last step', 'imd_ratio', lr((c) => reading(C[c]), (c) => 'd2 ' + order(c, '2', C[c].d2, 1) + ' · d3 ' + order(c, '3', C[c].d3, 1)), res && res.stopped ? 'Stopped early' : ''),
          retakeTile(res, across ? 'Hz' : 'dBV'),
        ];
      }
      const std = res ? res.std : S.std;
      const lvTile = () => tile('Level, peak as a sine', 'imd_level', lr((c) => (C[c].watts !== null && C[c].watts !== undefined ? QA.wParts(C[c].watts) : [m(C[c].level, 2), 'dBV']), (c) => (C[c].rms !== undefined && C[c].rms !== null ? 'RMS ' + m(C[c].rms, 1) + ' dBV' : QA.volts(C[c].level))), res && res.crestDb ? 'Crest factor ' + m(res.crestDb, 1) + ' dB as played' + (res.loadOhms ? ' · into ' + res.loadOhms + ' Ω' : '') : '');
      if (std === 'Multitone') {
        return [
          // (not given where a line left lies on or beside a tone's bin, the hum included, or a line is left in, the hum left out)
          tile('TD+N', 'imd_multi', lr((c) => (C[c].noSignal ? [DASH, '', NOSIG_IMD] : C[c].imdNotGiven ? [DASH, '', notGiven(C[c].imdNotGiven)] : val(C[c].imd)), (c) => pctOf(C[c].imd), v), res ? res.tonesN + ' tones, ' + (res.mtDensity || 3) + ' to an octave, ' + QA.hzShort(res.f1) + ' – ' + QA.hzShort(res.f2) + ': the gaps against the tones' + (res.humInTdn === false ? ', hum left out' : res.humInTdn === true ? ', hum included' : '') : 'Run to measure', { verdict: v }),
          tile('Even and odd orders', 'imd_multi', lr((c) => [(ok(C[c].even) ? m(C[c].even, 1) : DASH) + ' / ' + (ok(C[c].odd) ? m(C[c].odd, 1) : DASH), 'dB']), 'The products alone in each kind of gap, the noise taken off; together they are TD · —: below the noise'),
          // the noise read while the tones play, in the bins no product reaches: against the noise with nothing playing, it shows noise that comes with the signal
          ...(res && C && C.L && C.L.noise !== undefined ? [tile('Noise, with the tones playing', 'imd_noise', lr((c) => (C[c].noise === null || C[c].noise === undefined ? [DASH, '', C[c].humLeft && C[c].humLeft.length ? 'a hum line left in' : C[c].hum && C[c].hum.unread ? 'the hum’s level not known' : 'no noise above the floor'] : [m(C[c].noise, 1), 'dB']),
            (c) => (C[c].noiseDbv !== null && C[c].noiseDbv !== undefined ? m(C[c].noiseDbv, 1) + ' dBV' + (C[c].noiseOff !== null && C[c].noiseOff !== undefined ? ' · silent ' + m(C[c].noiseOff, 1) + ' dBV' : '') : '')
              + (C[c].humLeft && C[c].humLeft.length ? ' · hum: a line left in' : C[c].hum && C[c].hum.unread ? ' · hum: a line’s level not known' : C[c].hum && C[c].hum.dbv !== null && C[c].hum.dbv !== undefined ? ' · hum ' + m(C[c].hum.dbv, 1) + ' dBV' + (C[c].hum.pm >= 0.1 ? ' ± ' + m(C[c].hum.pm, 1) + ' dB' : '') : '')),
            'In the odd bins, which no product reaches, ' + (res.humInTdn === true ? 'the hum fitted and counted' : 'the hum left out') + ': against the tones' + (C.L.td !== undefined && C.L.td !== null ? ' · distortion alone ' + m(C.L.td, 1) + ' dB' : ''))] : []),
          ...(res && res.crosstalk ? [tile('Crosstalk, worst tone', 'imd_multi', [['L→R', 'LR'], ['R→L', 'RL']].map(([lbl, d]) => { const x = res.crosstalk[d]; return x.noSignal ? row(lbl, DASH, '', 'no signal on IN ' + d[0]) : x.worst ? (x.worst.bound ? row(lbl, lt(outward(x.worst.db, 1, true), 1), 'dB', 'a bound set at ' + QA.hzShort(x.worst.hz)) : row(lbl, m(x.worst.db, 1), 'dB', 'at ' + QA.hzShort(x.worst.hz))) : (x.floorWorst !== null ? row(lbl, lt(outward(x.floorWorst, 0, true), 0), 'dB', BELOW) : row(lbl, DASH, '', BELOW)); }), 'The multitone on one output alone, each way' + (['LR', 'RL'].some((d) => res.crosstalk[d].worst && res.crosstalk[d].worst.bound) ? ' · <: too near the noise to read closer; no tone leaks more than this' : ''))] : []),
          ...(res && C && ((C.L && C.L.snr !== undefined) || (C.R && C.R.snr !== undefined)) ? [tile('SNR', 'imd_multi', lr((c) => (C[c].snr === null || C[c].snr === undefined ? [DASH, '', C[c].noSignal ? NOSIG_IMD : undefined] : [m(C[c].snr, 1), 'dB']), (c) => (C[c].noiseOff !== null && C[c].noiseOff !== undefined ? 'noise ' + m(C[c].noiseOff, 1) + ' dBV' + (C[c].snrSine !== null && C[c].snrSine !== undefined ? ' · as a sine with the same peak ' + m(C[c].snrSine, 1) + ' dB' : '') : '')), 'The tones’ RMS over the noise with nothing playing' + (res.humInTdn === true ? ', its hum counted' : res.humInTdn === false ? ', the hum left out' : '') + '; beside it, the SNR a sine with the same peak would have')] : []),
          tile('Response across the tones', 'imd_multi', lr((c) => [m(C[c].flatMin, 1) + ' / ' + sg(C[c].flatMax, 1), 'dB']), 'Lowest / highest against the tone nearest 1 kHz; there the gain is ' + (C && (C.L || C.R) ? sg((C.L || C.R).gain1k, 2) + ' dB' : '—')),
          lvTile(),
        ];
      }
      if (std === 'NPR') {
        // a notch's figure to the decimals its bins allow (as app/imd.py npr_decimals): 0.1 dB where 1.96 x 4.34 / sqrt(bins)
        // is under 1 dB, else whole dB; the worst notch's own
        const nprDp = (bins) => (bins && 1.96 * 4.343 / Math.sqrt(bins) < 1 ? 1 : 0);
        const worstOf = (c) => (C[c].notches || []).reduce((a, b) => (b.npr !== null && (a === null || b.npr < a.npr) ? b : a), null);
        return [
          tile('NPR, worst notch', 'imd_npr', lr((c) => (C[c].npr === null || C[c].npr === undefined ? [DASH, '', C[c].noSignal ? NOSIG_IMD : undefined] : [(C[c].nprAtLeast ? '>' : '') + m(C[c].npr, nprDp((worstOf(c) || {}).bins)), 'dB']), (c) => { const w = (C[c].notches || []).reduce((a, b) => (b.npr !== null && (a === null || b.npr < a.npr) ? b : a), null); return w ? 'at ' + QA.hzShort(w.hz) + (w.nprAtLeast ? (w.lineAlone ? ' · a line in it' : ' · a hum line in it') : '') : ''; }, v), res ? 'Pink noise, three notches · higher is cleaner' : 'Run to measure', { verdict: v }),
          tile('Each notch', 'imd_npr', lr((c) => [(C[c].notches || []).map((x) => (x.npr === null ? '—' : (x.nprAtLeast ? '>' : '') + m(x.npr, 0))).join(' · '), 'dB']), res && C.L && C.L.notches ? C.L.notches.map((x) => QA.hzShort(x.hz)).join(' · ') + (['L', 'R'].some((c) => C[c] && (C[c].notches || []).some((x) => x.nprAtLeast)) ? (['L', 'R'].some((c) => C[c] && (C[c].notches || []).some((x) => x.nprAtLeast && x.lineAlone)) ? ' · >: a line fills it' : ' · >: a hum line fills it') : '') + (['L', 'R'].some((c) => C[c] && (C[c].notches || []).some((x) => x.humIn && !x.nprAtLeast)) ? ' · hum taken out' : '') : ''),
          lvTile(),
        ];
      }
      return [
        tile('IMD', 'imd_ratio', lr((c) => reading(C[c]), (c) => pctOf(C[c].imd), v), res ? res.std + ' · ' + QA.hzShort(res.f1) + ' + ' + QA.hzShort(res.f2) + (res.offMains ? ', off the ' + res.offMains + ' Hz mains' : '') + (res.reference ? ' · against ' + res.reference : '') + (res.summing ? ' · ' + sumWords() : '') : 'Run to measure', { verdict: v }),
        ...(res && res.kind === 'DIM' ? [tile('The nine products', 'imd_dim', lr((c) => { const ps = C[c].products || [], seen = ps.filter((x) => x.dbc !== null); return [seen.length + ' of ' + ps.length, '']; }, (c) => { const seen = (C[c].products || []).filter((x) => x.dbc !== null).sort((x, y) => y.dbc - x.dbc); return seen.length ? 'largest ' + m(seen[0].dbc, 1) + ' dB at ' + QA.hzShort(seen[0].hz) : 'all ' + BELOW; }), 'Clear of the floor · the sine against each harmonic of the square')] : [tile('Second order, d2', 'imd_orders', lr((c) => orderRow(c, 2, C[c].d2), (c) => pctOf(C[c].d2)), res ? (res.kind === 'Difference' ? 'The ' + QA.hzShort(res.f2 - res.f1) + ' difference tone · against ' + res.reference : 'The first sidebands, ±' + QA.hzShort(res.f1)) : ''),
          tile('Third order, d3', 'imd_orders', lr((c) => orderRow(c, 3, C[c].d3), (c) => pctOf(C[c].d3)), res ? (res.kind === 'Difference' ? d3Caption() : 'The second sidebands, ±2×') : '')]),
        ...(res && C && (C.L || C.R) && (C.L || C.R).orders && Object.keys((C.L || C.R).orders).some((o) => +o > 3)
          ? [tile('Higher orders', 'imd_orders', lr((c) => { const o = C[c].orders || {}; const ks = Object.keys(o).filter((k) => +k > 3); return [ks.map((k) => order(c, k, o[k], 0)).join(' / '), 'dB', ks.length && ks.every((k) => o[k] === null) ? 'all ' + BELOW : undefined]; }), 'Orders ' + Object.keys((C.L || C.R).orders).filter((k) => +k > 3).join(', ') + ' · <: ' + BELOW + ', under that order’s own bound')] : []),
        ...(res && res.kind === 'Sidebands' ? [tile('AM and FM parts', 'imd_amfm', lr((c) => {
          const s = C[c].amfm;
          // a part under the noise in its two bins: "<" its bound (amBound, fmBound), never the noise as a figure
          const part = (x, b) => (ok(x) ? m(x, 1) : ok(b) ? lt(outward(b, 0, true), 0) : '—');
          if (!s || !s.orders || !Object.keys(s.orders).length) return [DASH, '', 'no sideband clear of the noise'];
          return [part(s.am, s.amBound) + ' / ' + part(s.fm, s.fmBound), 'dB', 'AM / FM' + (ok(s.am) && ok(s.fm) ? '' : ' · <: ' + BELOW)];
        }), 'AM: the level moving · FM: the timing moving · against the high tone')] : []),
        tile('The two tones', 'imd_std', lr((c) => [m(C[c].tone1, 1) + ' / ' + m(C[c].tone2, 1), 'dBV']), res ? QA.hzShort(res.f1) + ' / ' + QA.hzShort(res.f2) + ', ' + res.ratio + ':1' : ''),
        tile('Level, peak as a sine', 'imd_level', lr((c) => (C[c].watts !== null && C[c].watts !== undefined ? QA.wParts(C[c].watts) : [m(C[c].level, 2), 'dBV']), (c) => (C[c].watts !== null && C[c].watts !== undefined ? m(C[c].level, 2) + ' dBV' : QA.volts(C[c].level))), res && res.loadOhms ? 'Into ' + res.loadOhms + ' Ω, the sine with the same peak' : 'The sine with the same peak'),
      ];
    },
    wave(res, S, v) {
      const C = res ? res.channels : null, pl = played(res), sq = res ? res.shape === 'Square' : S.shape === 'Square';
      const lr = (fn, sub, verdict) => ['L', 'R'].map((c) => {
        const on = C && C[c] && pl.indexOf(c) >= 0;
        if (on && C[c].noSignal) return row(c, DASH, '', 'no wave came back');
        const p = on ? fn(c) : [DASH, ''];
        return row(c, p[0], p[1], on && sub ? sub(c) : C && !on ? 'not playing' : '', failOf(verdict, c));
      });
      const st = res ? res.stimulus : null;
      // the polarity is read from the fundamental alone: an inversion and a delay of half a cycle read alike (the headline's hedge)
      const inv = res && ['L', 'R'].some((c) => C[c] && C[c].polarity === 'inverted'), f0 = res ? res.freq : null;
      const lvl = tile('Level, peak to peak', 'wave_level', lr((c) => QA.vParts(C[c].vpp), (c) => sg(C[c].gainDb, 2) + ' dB' + (C[c].polarity === 'inverted' ? ' · inverted, or half a cycle late' : C[c].polarity === 'unclear' ? ' · polarity unclear' : '')),
        res ? 'Gain against the stimulus' + (inv && ok(f0) && f0 > 0 ? ' · half a cycle at ' + QA.hzShort(f0) + ' is ' + QA.si(+(1 / (2 * f0)).toPrecision(2), 's') : '') : 'Run to measure');
      if (!sq) {
        return [lvl,
          tile('Linearity', 'wave_lin', lr((c) => [m(C[c].linearityPct, 3), '%']), res ? 'The ramps’ largest bend from a straight line' : ''),
          tile('Rise against fall', 'wave_lin', lr((c) => [sg(C[c].symmetryPct, 2), '%']), res ? 'Of the period: 0 is symmetrical' : ''),
          tile('Flat at the peaks', 'wave_lin', lr((c) => [m(C[c].flatPct, 1), '%'], () => (st ? 'stimulus ' + m(st.flatPct, 1) + ' %' : '')), res ? 'More than the stimulus: clipping or slew limiting' : ''),
          tile('Slew rate', 'wave_slew', lr((c) => [m(C[c].slewVus, 4), 'V/µs'], (c) => 'up ' + m(C[c].slewRiseVus, 4) + ' · down ' + m(C[c].slewFallVus, 4)), st ? 'The stimulus’s own: ' + m(st.slewVus, 4) + ' V/µs' : ''),
        ];
      }
      return [lvl,
        tile('Rise time', 'wave_rise', lr((c) => [m(C[c].riseUs, 2), 'µs'], (c) => 'fall ' + m(C[c].fallUs, 2) + ' µs'), st ? 'The stimulus’s own: ' + m(st.riseUs, 1) + ' µs' : ''),
        tile('Overshoot', 'wave_over', lr((c) => [m(C[c].overshootPct, 2), '%'], (c) => 'undershoot ' + m(C[c].undershootPct, 2) + ' %', v), res ? 'Against the flat top’s own line' : '', { verdict: v }),
        tile('Ringing', 'wave_ring', lr((c) => (C[c].ringKhz === null ? [DASH, ''] : [m(C[c].ringKhz, 1), 'kHz']), (c) => (C[c].ringKhz === null ? 'no ringing found' : '') + (C[c].settleUs !== null && C[c].settleUs !== undefined ? (C[c].ringKhz === null ? ' · ' : '') + 'settles in ' + m(C[c].settleUs, 0) + ' µs' : C[c].settleBeyondUs ? (C[c].ringKhz === null ? ' · ' : '') + 'not settled in ' + m(C[c].settleBeyondUs, 0) + ' µs' : '')), res ? 'Over the half period after the rising edge, to within 1 %' : ''),
        tile('Tilt', 'wave_tilt', lr((c) => (C[c].tiltPct === null || C[c].tiltPct === undefined ? [DASH, '', C[c].settled === false ? 'not settled' : 'half period too short'] : [m(C[c].tiltPct, 2), '%']), (c) => (C[c].topRises ? 'the top rises: a boost or slow settling' : C[c].lfCornerHz === null || C[c].lfCornerHz === undefined ? '' : 'corner ≈ ' + m(C[c].lfCornerHz, C[c].lfCornerHz < 10 ? 2 : 1) + ' Hz')), res ? 'The flat tops’ sag: the bass corner shows here' : ''),
        tile('Slew rate', 'wave_slew', lr((c) => [m(C[c].slewVus, 3), 'V/µs'], (c) => 'up ' + m(C[c].slewRiseVus, 3) + ' · down ' + m(C[c].slewFallVus, 3)), st ? 'The fastest slope; the stimulus’s own is ' + m(st.slewVus, 3) + ' V/µs' : ''),
      ];
    },
    zout(res, S) {
      const C = res ? res.channels : null, pl = played(res);
      // the curve's two ends as measured: 20 Hz and 20 kHz where the sweep reaches them (the app reads there), else its
      // first and last tone (an ISO 2/3-octave series runs from 25 Hz to 16 kHz); before a run, the ends it will play
      const zf = (res && res.graph && res.graph.f) || [], G = (res && res.graph) || {};
      const plan = res ? zf : QA.stepPoints({ start: S.start, stop: S.stop, pts: S.pts, spacing: 'Log' }, 'tvf');
      const has = (key) => !!C && ['L', 'R'].some((c) => C[c] && C[c][key] !== null && C[c][key] !== undefined);
      // (the app names them: ends {lo, hi}, and reads each channel there: zLo, zHi)
      const E = res && res.ends, ok = (x) => x !== null && x !== undefined;
      const loHz = E && ok(E.lo) ? E.lo : res ? (has('z20') || !zf.length ? 20 : zf[0]) : plan.length && plan[0] > 20 * 1.05 ? plan[0] : 20;
      const hiHz = E && ok(E.hi) ? E.hi : res ? (has('z20k') || !zf.length ? 20000 : zf[zf.length - 1]) : plan.length && plan[plan.length - 1] < 20000 / 1.05 ? plan[plan.length - 1] : 20000;
      const endZ = (c, key, i) => {
        const named = i < 0 ? C[c].zHi : C[c].zLo;
        if (E && ok(named)) return named;
        return ok(C[c][key]) ? C[c][key] : G[c] && G[c].mag && zf.length ? G[c].mag[i < 0 ? zf.length - 1 : i] : null;
      };
      const endsTitle = 'At ' + QA.hzShort(loHz) + ' / ' + QA.hzShort(hiHz);
      const ohm = (z) => (z === null || z === undefined ? [DASH, ''] : z >= 1000 ? [(z / 1000).toPrecision(4), 'kΩ'] : z >= 1 ? [z.toPrecision(4), 'Ω'] : [(z * 1000).toPrecision(4), 'mΩ']);
      const lr = (fn, sub) => ['L', 'R'].map((c) => {
        const on = C && C[c] && pl.indexOf(c) >= 0;
        const p = on ? fn(c) : [DASH, ''];
        return row(c, p[0], p[1], on && sub ? sub(c) : C && !on ? 'not playing' : '');
      });
      const loads = res ? res.loads.map((x) => (x > 0 ? x + ' Ω' : 'no load')).join(' then ') : '';
      if (res && res.side === 'input') {
        const big = (z) => (z === null || z === undefined ? [DASH, ''] : z >= 1e6 ? [(z / 1e6).toPrecision(3), 'MΩ'] : z >= 1000 ? [(z / 1000).toPrecision(3), 'kΩ'] : [z.toPrecision(3), 'Ω']);
        return [
          tile('Input impedance at 1 kHz', 'zin', lr((c) => big(C[c].z1k)), 'Through ' + res.rs + ' Ω in series' + (res.rsTotal !== res.rs ? ', each leg' : '')),
          tile(endsTitle, 'zin', lr((c) => { const a = big(endZ(c, 'z20', 0)), b = big(endZ(c, 'z20k', -1)); return a[1] && a[1] === b[1] ? [a[0] + ' / ' + b[0], a[1]] : [a.join(' ') + ' / ' + b.join(' '), '']; }), 'Falling toward ' + QA.hzShort(hiHz) + ': the capacitance across it'),
          tile('As a resistance and a capacitance', 'zin', lr((c) => big(C[c].rp), (c) => (C[c].cpPf !== null && C[c].cpPf !== undefined ? m(C[c].cpPf, 0) + ' pF across it' : 'no capacitance to read')), 'The best fit: R with C in parallel'),
          tile('Level change', 'zin', lr((c) => [sg(C[c].change1k, 2), 'dB']), 'With the resistor in, at 1 kHz: about −6 dB is ideal'),
          retakeTile(res, 'Hz'),
        ];
      }
      return [
        tile('Zout at 1 kHz', 'zout_z', lr((c) => ohm(C[c].z1k)), res ? 'From ' + loads : 'Run to measure'),
        tile(endsTitle, 'zout_z', lr((c) => { const a = ohm(endZ(c, 'z20', 0)), b = ohm(endZ(c, 'z20k', -1)); return a[1] && a[1] === b[1] ? [(+a[0]).toPrecision(3) + ' / ' + (+b[0]).toPrecision(3), a[1]] : [a.join(' ').trim() + ' / ' + b.join(' ').trim(), '']; })),
        tile('Largest', 'zout_z', lr((c) => ohm(C[c].worst), (c) => 'at ' + QA.hzShort(C[c].worstAt)), res ? 'Across the sweep' : ''),
        tile('Damping factor at 1 kHz', 'zout_df', lr((c) => [C[c].df1k === null ? DASH : m(C[c].df1k, C[c].df1k < 10 ? 2 : 1), ''], (c) => 'lowest ' + m(C[c].dfMin, 2)), res ? 'Against ' + res.nominal + ' Ω' : ''),
        res && res.speaker ? tile('Into a loudspeaker', 'zout_spk', lr((c) => [C[c].spk ? m(C[c].spk.span, 2) : DASH, 'dB'], (c) => (C[c].spk ? sg(C[c].spk.max, 2) + ' at ' + QA.hzShort(C[c].spk.maxAt) + ' · ' + sg(C[c].spk.min, 2) + ' at ' + QA.hzShort(C[c].spk.minAt) : '')), 'From highest to lowest, against ' + QA.hzShort(res.speaker.refHz || 1000) + ' · ' + res.speaker.name) : '',
        tile('Series R and L', 'zout_rl', lr((c) => [ohm(C[c].seriesR).join(' '), ''], (c) => m(C[c].seriesLuH, 1) + ' µH'), res ? 'The best fit: R + j2πfL' : ''),
        tile('Level change', 'zout_change', lr((c) => [sg(C[c].change1k, 3), 'dB']), res ? 'Load 2 against load 1, at 1 kHz' + (pl.split('').some((c) => C[c] && C[c].watts2 !== null) ? ' · at most ' + QA.wParts(Math.max.apply(null, pl.split('').map((c) => (C[c] && C[c].watts2) || 0))).join(' ') + ' into load 2' : '') : ''),
        retakeTile(res, 'Hz'),
      ];
    },
    tvl(res, S, v, settings) {
      const C = res ? res.channels : null;
      const pl = played(res);
      const d = res ? res.drive : QA.drive('tvl', settings);
      if (d) return tvlByOutput(res, S, v, settings, d);
      const at = (lv) => ['L', 'R'].map((c) => {
        const x = C && C[c] && pl.indexOf(c) >= 0 ? C[c].thdnAt[String(lv)] : null;
        return row(c, x ? m(x.thdn, 1) : DASH, 'dB', x ? (Math.abs(x.dbv - lv) > 0.01 ? 'at ' + m(x.dbv, 1) + ' dBV' : QA.pct(x.thdn)) : C && pl.indexOf(c) < 0 ? 'not playing' : '');
      });
      const plan = QA.stepPoints(settings.tvl, 'tvl');
      const steps = res ? res.steps : [];
      return [
        tile('THD+N at 0 dBV', 'at0', at(0), res ? 'At ' + tvlFreq(res) + wtOf(res) : 'Run to measure', { menus: menus('tvl', S) }),
        tile('At −10 dBV (316 mV)', 'at10', at(-10)),
        // the window the limit was graded over, as the run found it: no step from −20 to 0 dBV and it is the whole sweep
        tile('At −20 dBV (100 mV)', 'at20', at(-20), C && ['L', 'R'].some((c) => C[c] && C[c].worstTopWindow === 'the whole sweep') ? 'No step from −20 to 0 dBV: the limit applies to the whole sweep' : 'The limit applies from −20 to 0 dBV', { verdict: v }),
        tile('At −40 dBV (10 mV)', 'at40', at(-40)),
        dynTile(res),
        nmTile(res),
        tile('Gain, largest change', 'gainlvl', depRows(C, pl, true), res ? 'Against the gain where the sweep is cleanest' + depAcross(C, pl, steps.length) : ''),
        tile('Steps', 'steps', [row('L R', res ? String(steps.length) : String(plan.length), '', res ? (res.stopped ? 'stopped early' : 'done') : '≈ ' + QA.secs(QA.sweepTime('tvl', S, plan)))],
          [unsettledFoot(res), planFoot(res, S)].filter(Boolean).join(' · ')),
      ];
    },
  };

  // The steps the largest gain change was taken over (departureSteps: those clear of the noise, not overloaded), of the
  // sweep's own: 'across all N levels' only where every step counted on every channel that played; none said where a
  // run kept before the count was carried, or where no step counted (the rows' dashes say why)
  function depAcross(C, pl, total) {
    const n = ['L', 'R'].filter((c) => C && C[c] && pl.indexOf(c) >= 0).map((c) => [c, C[c].departureSteps]);
    if (!n.length || n.some((x) => typeof x[1] !== 'number') || n.every((x) => x[1] === 0)) return '';
    if (n.every((x) => x[1] === n[0][1])) return n[0][1] === total ? ', across all ' + total + ' levels' : ', across ' + n[0][1] + ' of ' + total + ' levels';
    return ', across ' + n.map((x) => x[0] + ' ' + x[1]).join(', ') + ' of ' + total + ' levels';
  }

  // A level sweep's largest gain change, per channel, to 0.01 dB (its steps read their gain to 0.1 dB, 95 %), each with
  // its own level where `at` (by input level, not set at the output); a dash where every step's tone was in the noise
  function depRows(C, pl, at) {
    return ['L', 'R'].map((c) => {
      const x = C && C[c] && pl.indexOf(c) >= 0 ? C[c] : null;
      if (!x) return row(c, DASH, '', C && pl.indexOf(c) < 0 ? 'not playing' : '');
      if (x.gainDeparture === null || x.gainDeparture === undefined) return row(c, DASH, '', x.departureLeftOut ? 'every step in the noise' : '');
      return row(c, sg(x.gainDeparture, 2), 'dB', at && x.departureAt !== null && x.departureAt !== undefined ? 'at ' + m(x.departureAt, 1) + ' dBV' : '');
    });
  }

  // A level sweep set at the device's output: where THD+N rises through 1, 3 and 10 %, in watts or volts out.
  function tvlByOutput(res, S, v, settings, d) {
    const C = res ? res.channels : null, pl = played(res), U = d.unit;
    const parts = (x) => (U === 'W' ? QA.wParts(x) : QA.vParts(x));
    const lr = (fn, sub, verdict) => ['L', 'R'].map((c) => {
      const on = C && C[c] && pl.indexOf(c) >= 0;
      const p = on ? fn(c) : [DASH, ''];
      return row(c, p[0], p[1], p[2] !== undefined ? p[2] : on && sub ? sub(c) : C && !on ? 'not playing' : '', failOf(verdict, c));
    });
    // a dash says which it is: over the mark from the first step (passed below the sweep), or never reached in it
    const over = (c, pct) => (C[c].outAtWhy || {})[pct] === 'over';
    const mark = (c, pct) => { const x = C[c].outAt[pct]; return x === null || x === undefined ? [DASH, '', over(c, pct) ? 'over ' + pct + ' % from the first step' : 'not reached in this sweep'] : parts(x); };
    const overAt = (c) => ['3', '10'].filter((p) => C[c].outAt[p] == null && over(c, p));
    const anyOver = C && ['L', 'R'].some((c) => C[c] && pl.indexOf(c) >= 0 && overAt(c).length);
    const steps = res ? res.steps : [];
    const plan = QA.stepPoints(settings.tvl, 'tvl');
    const one = U === 'W' ? '1 W' : '1 V';
    return [
      tile('Output at 1 % THD+N', 'outat', lr((c) => mark(c, '1')), res ? 'Where THD+N first rises through 1 % · ' + tvlFreq(res) : 'Run to measure', { menus: menus('tvl', S) }),
      tile('At 3 % and 10 %', 'outat', lr((c) => { const t = (x) => (x === null || x === undefined ? '—' : parts(x).join(' ')); const o = overAt(c); return [t(C[c].outAt['3']) + ' / ' + t(C[c].outAt['10']), '', o.length ? 'over ' + o.join(' % and ') + ' % from the first step' : '']; },
        null), res ? 'Where THD+N rises through 3 % / 10 % · —: not reached' + (anyOver ? ', or over from the first step where said' : '') : ''),
      tile('THD+N at ' + one, 'thdnone', lr((c) => [m(C[c].thdnAtOne, 1), C[c].thdnAtOne === null ? '' : 'dB'], (c) => (C[c].thdnAtOne === null ? 'outside the sweep' : QA.pct(C[c].thdnAtOne))), U === 'W' ? 'Into ' + (d.loadOhms || d.R) + ' Ω' : 'At the output'),
      tile('Worst THD+N', 'worst', lr((c) => [m(C[c].worstTopThdn, 1), 'dB'], (c) => QA.pct(C[c].worstTopThdn), v), res && res.stopReason === 'thdn' ? 'Short of the step that stopped the sweep' : (C && (C.L || C.R) && (C.L || C.R).worstTopWindow ? 'Over ' + (C.L || C.R).worstTopWindow : 'Every step'), { verdict: v }),
      tile('Largest output', 'maxout', lr((c) => parts(C[c].maxOut)), res && d.gainDb ? 'Gain at the probe ' + Object.keys(d.gainDb).map((c) => sg(d.gainDb[c], 2)).join(' / ') + ' dB' : ''),
      tile('Gain, largest change', 'gainlvl', depRows(C, pl, false), res ? 'Against the gain where the sweep is cleanest: compression shows below 0' : ''),
      dynTile(res),
      nmTile(res),
      tile('Steps', 'steps', [row('L R', res ? String(steps.length) : String(plan.length), '', res ? (res.stopped ? 'stopped early' : 'done') : '≈ ' + QA.secs(QA.sweepTime('tvl', S, plan)) + ' at most')],
        [unsettledFoot(res), planFoot(res, S)].filter(Boolean).join(' · ')),
    ];
  }

  // A level sweep's tone as it was played: the FFT bin nearest the frequency set, named beside it where they are more
  // than 1 % apart (20 Hz is played at 17.6 Hz at 192 kHz on 32768 points)
  function tvlFreq(res) {
    const p = res.freqPlayed;
    return ok(p) && Math.abs(p - res.freq) > 0.01 * res.freq ? QA.hzShort(p) + ' (set ' + QA.hzShort(res.freq) + ')' : QA.hzShort(res.freq);
  }

  // A level sweep's steps that never settled, from the run's own steps, as the frequency sweep's Steps tile says it
  function unsettledFoot(res) {
    const n = res ? (res.steps || []).filter((st) => st.settled === false).length : 0;
    return n ? n + ' never settled' : '';
  }

  // A level sweep's Steps tile foot: with a run, that run's own step, tone and stop (the page's settings may have changed
  // since); before one, the plan as set
  function planFoot(res, S) {
    let step = res ? res.stepDb : S.step;
    const freq = res ? res.freq : S.freq, stop = res ? res.stopAt : S.stopAt;
    if (res && !ok(step)) {                         // a Custom plan: the spacing its steps' levels show, when even
      const lv = (res.steps || []).map((st) => st.dbv).filter(ok), d = lv.slice(1).map((x, i) => x - lv[i]);
      if (d.length && d.every((x) => Math.abs(x - d[0]) < 0.05)) step = Number(m(Math.abs(d[0]), Math.abs(d[0] - Math.round(d[0])) < 0.05 ? 0 : 1));
    }
    return [retakeFoot(res, 'dBV'), (step !== null && step !== undefined && isFinite(step) ? step + ' dB apart' : ''),
      (res && isFinite(freq) ? tvlFreq(res) : isFinite(freq) ? QA.hzShort(freq) : '') + (stop === 'Off' || stop === null || stop === undefined ? '' : ' · stops above ' + stop + ' %')].filter(Boolean).join(' · ');
  }

  // The frequency sweep's planned steps as the engine plays them (acquire_tvf, sweep_sizes): none above 0.45 × the rate,
  // and set points that land on the same FFT bin (of their own size, when Adaptive) measured once
  function tvfPlan(g) {
    const r = QA.rate(), out = [], seen = {};
    const gcd = (a, b) => (b ? gcd(b, a % b) : a);
    const binOf = (f, n) => {                       // qa403/signals.bin_centred: off a bin whose tone repeats within 256 frames
      const step = r / n, per = (kk) => n / gcd(n, kk);
      let k = Math.max(1, Math.round(f / step));
      if (per(k) < Math.min(256, n)) k = [k - 1, k + 1].filter((kk) => kk >= 1).sort((a, b) => (per(b) - per(a)) || (Math.abs(a * step - f) - Math.abs(b * step - f)))[0];
      return k;
    };
    QA.stepPoints(g, 'tvf').filter((f) => f <= r * 0.45).forEach((f) => {
      const n = g.fftMode === 'Adaptive' ? QA.adaptN(f, g.fft) : g.fft, key = n + ':' + binOf(f, n);
      if (!seen[key]) { seen[key] = 1; out.push(f); }
    });
    return out;
  }

  // Live mode redraws the readings several times a second, and a note that ran to one more line made its whole row of
  // tiles taller, then shorter again at the next update: the graph under the tiles went up and down with it. While a
  // page is live a tile is never less tall than it has been since live began there, at this width and with these
  // tiles on show: a row grows to what its longest note needed and stays. QA.tilesHeld is the rule (held: what is kept,
  // or null; key: what the heights hold for; heights: each tile's now, by its name); QA.tilesHold applies it to the page.
  // A view held after live stopped (QA.S.live.stopped) keeps the hold: stopping moves nothing on the page.
  let held = null;
  QA.tilesHeld = (was, key, heights) => {
    const h = was && was.key === key ? Object.assign({}, was.h) : {};
    Object.keys(heights).forEach((k) => { if (!(h[k] >= heights[k])) h[k] = heights[k]; });
    return { key, h };
  };
  QA.tilesHold = (el, page) => {
    if (!el) return;
    const tiles = Array.prototype.filter.call(el.querySelectorAll('.tile'), (t) => t.offsetParent !== null);
    if (!(QA.S.live && QA.S.live.measurement === page)) {
      if (held) tiles.forEach((t) => { t.style.minHeight = ''; t.style.boxSizing = ''; });
      held = null;
      return;
    }
    const name = (t, i) => (t.dataset.tile || '') + '#' + i;
    tiles.forEach((t) => { t.style.minHeight = ''; });                     // as tall as what it holds now asks for
    const now = {};
    tiles.forEach((t, i) => { now[name(t, i)] = t.getBoundingClientRect().height; });
    held = QA.tilesHeld(held, [page, el.clientWidth, el.className, tiles.map(name).join(' ')].join('|'), now);
    // (the height read is the tile's whole box, padding and border in: the least height is set of the same box)
    tiles.forEach((t, i) => { t.style.boxSizing = 'border-box'; t.style.minHeight = held.h[name(t, i)] + 'px'; });
  };

  QA.tiles = (page) => {
    const settings = QA.settings();
    if (!settings || !T[page]) return '';
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live ? { results: live.results, verdict: live.verdict } : QA.S.results[page];
    const res = r ? r.results : null;
    const offList = QA.S.ui.tilesOff[page] || [];
    tileEdit = QA.S.ui.tilesEdit === page;
    tileOff = {};
    offList.forEach((k) => { tileOff[k] = 1; });
    tileSeen = {};
    tileShown = 0;
    ownNow = !live && r && r.results ? r.own || null : null;
    const all = !!(QA.S.ui.tilesAll || {})[page];
    // the first eight as they stand on the page; the rest wait behind "All N readings"
    fetching = !res && QA.fetching(page);
    unread = !res && QA.unread(page);
    notRun = !res && !fetching && !unread;
    clipped = !!res && res.overloaded === true && (page === 'thd' || page === 'noise');
    // a verdict is shown only where it is in force: graded with limits on, and limits on now (the graph's rule)
    const vf = r && r.verdict && r.verdict.limitsOn !== false && settings.limits && settings.limits.on ? r.verdict : null;
    ungradedNow = !live && !vf && r && r.ungraded && settings.limits && settings.limits.on ? ['L', 'R'].filter((c) => r.ungraded[c]).map((c) => r.ungraded[c]).join(' ') : '';
    const list = T[page](res, settings[page], vf, settings).filter(Boolean);
    tileShown = list.length;
    const hl = !live && r && r.headline && r.headline.text ? `<div class="headline"><span class="hl-text">${esc(r.headline.text)}</span>${r.headline.good ? `<span class="hl-good">${esc(r.headline.good)}</span>` : ''}</div>` : '';
    // while this page's measurement runs, what is here is the run before: dimmed, and said so
    const stale = !live && !!res && (!!QA.measuring(page) || QA.arriving(page));
    const html = (stale ? '<div class="tiles-bar stale-note"><span>These readings are from the run before; the new ones ' + (QA.measuring(page) ? 'come when this measurement ends.' : 'are on their way.') + '</span></div>' : '') + hl + list.map((h, i) => (i >= TILES_FIRST && !tileEdit ? h.replace('<div class="tile', '<div class="tile extra') : h)).join('')
      + (tileShown > TILES_FIRST && !tileEdit ? `<div class="tiles-more"><button type="button" class="link" data-act="tiles-more" aria-expanded="${all}">${all ? 'Fewer readings' : 'All ' + tileShown + ' readings'}</button></div>` : '');
    const tl = document.getElementById('tiles');
    if (tl) tl.classList.toggle('clamped', !all && !tileEdit);
    if (tl) tl.classList.toggle('stale', stale);
    const n = offList.length;
    return html + (tileEdit
      ? `<div class="tiles-bar"><span class="muted">Click Shown or Hidden on a tile. The window remembers, page by page.</span>${QA.infoBtn('tiles_choose', 'About choosing tiles')}<span class="grow"></span><button type="button" class="small-btn" data-act="tiles-all" ${n ? '' : 'disabled'}>Show all</button><button type="button" class="small-btn on" data-act="tiles-edit">Done</button></div>`
      : `<button type="button" class="tiles-choose" data-act="tiles-edit" title="Choose which tiles show" aria-label="Choose which tiles show">${n ? n + ' hidden · ' : ''}Tiles…</button>`);
  };
})();
