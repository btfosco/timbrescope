'use strict';
// The graph: a canvas for the grid and traces; HTML on top of it for the markers, the limit handle, the cursor readout
// and the marker cards. Everything is drawn from the results the API returns, in the units the settings choose.
(() => {
  const QA = window.QA, esc = QA.esc, m = QA.m, sg = QA.sg;
  const PAD0 = { l: 62, r: 18, t: 24, b: 30 };
  const PAD = PAD0;
  // a graph's margins: a spectrogram's right one holds its colour bar
  const padOf = (M) => (M && M.pad) || PAD0;
  const OVC = ['--ov1', '--ov2', '--ov3', '--ov4'];
  const OVD = [[9, 4], [2, 3], [9, 3, 2, 3], [5, 2]];      // each overlay its own dashes too: told apart without colour
  const NAMES = { 2: 'second', 3: 'third', 4: 'fourth', 5: 'fifth', 6: 'sixth', 7: 'seventh', 8: 'eighth', 9: 'ninth', 10: 'tenth' };
  let appEl = null;
  const css = (name) => getComputedStyle(appEl || (appEl = document.getElementById('app'))).getPropertyValue(name).trim();
  const ok = (v) => v !== null && v !== undefined && isFinite(v);

  // -- axes ----------------------------------------------------------------------------------------------------------------
  // unit: the step the axis unit's figures are printed to (a DAC unit's, dac.text.STEPS), or none. With one, the spacing
  // is a whole number of steps, so each tick's label names its own value (2.5 thousandths of a dB would print 0.003)
  const niceStep = (span, n, unit) => {
    const raw = Math.max(span, 1e-12) / (n || 6);
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    const whole = (s) => !(unit > 0) || (s >= unit * (1 - 1e-9) && Math.abs(s / unit - Math.round(s / unit)) < 1e-6);
    for (const k of [1, 2, 2.5, 5, 10]) if (k * p >= raw * (1 - 1e-9) && whole(k * p)) return k * p;
    return unit > 0 ? Math.max(1, Math.ceil(raw / unit - 1e-9)) * unit : 10 * p;
  };
  const dpOf = (step) => { let dp = 0; while (dp < 6 && Math.abs(Math.round(step * Math.pow(10, dp)) - step * Math.pow(10, dp)) > 1e-6) dp++; return dp; };
  const linAxis = (lo, hi, step, fmt) => {
    const ticks = [], dp = dpOf(step);
    for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-6; k++) {
      const v = k * step;
      ticks.push({ v, major: true, label: fmt ? fmt(v, dp) : m(Math.abs(v) < step * 1e-6 ? 0 : v, dp) });
    }
    return { lo, hi, log: false, step, dp, ticks, fmt, map: (v) => (v - lo) / (hi - lo), inv: (t) => lo + t * (hi - lo) };
  };
  const fitAxis = (vals, minSpan, opts) => {
    opts = opts || {};
    let lo = Infinity, hi = -Infinity;
    for (const v of vals) if (ok(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
    (opts.include || []).forEach((v) => { if (ok(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
    if (!isFinite(lo)) { lo = -minSpan / 2; hi = minSpan / 2; }
    const mid = (lo + hi) / 2, span = Math.max(hi - lo, minSpan) * 1.15;
    const step = niceStep(span, opts.n || 6, opts.unitStep);
    return linAxis(Math.floor((mid - span / 2) / step + 1e-9) * step, Math.ceil((mid + span / 2) / step - 1e-9) * step, step, opts.fmt);
  };
  const logAxis = (lo, hi, fmt) => {
    // (a low end at or under zero, or not a number, has no log: a decade under the top stands in, so the ticks below
    // always end; a top not above it, a decade over it)
    if (!(hi > 0) || !isFinite(hi)) hi = 1;
    if (!(lo > 0) || !isFinite(lo) || lo >= hi) lo = Math.min(lo > 0 && isFinite(lo) ? lo : hi / 10, hi / 10);
    const L0 = Math.log(lo), L1 = Math.log(hi), ticks = [];
    for (let d = Math.pow(10, Math.floor(Math.log10(lo))); d <= hi * 1.001; d *= 10) {
      for (let k = 1; k <= 9; k++) {
        const f = +(k * d).toPrecision(6);
        if (f < lo * 0.999 || f > hi * 1.001) continue;
        const major = k === 1 || k === 2 || k === 5;
        ticks.push({ v: f, major, label: major ? (fmt ? fmt(f) : f >= 1000 ? f / 1000 + 'k' : String(f)) : '' });
      }
    }
    return { lo, hi, log: true, ticks, fmt, map: (v) => (Math.log(v) - L0) / (L1 - L0), inv: (t) => Math.exp(L0 + t * (L1 - L0)) };
  };
  // A time axis either side of 0 on a logarithmic scale: linear within `core` of 0, a decade a step beyond it on both
  // sides (matplotlib's symlog with linscale MIRROR_CORE, as app/dacviews.py draws the same view).
  const MIRROR_CORE = 0.5;
  const mirrorAxis = (lo, hi, core, fmt) => {
    const at = (v) => (Math.abs(v) <= core ? (v / core) * MIRROR_CORE : Math.sign(v) * (MIRROR_CORE + Math.log10(Math.abs(v) / core)));
    const back = (u) => (Math.abs(u) <= MIRROR_CORE ? (u / MIRROR_CORE) * core : Math.sign(u) * core * Math.pow(10, Math.abs(u) - MIRROR_CORE));
    const a = at(lo), b = at(hi), ticks = [], close = b - a < 4;
    const say = (v) => (fmt ? fmt(v) : String(v));
    if (lo > -core && hi < core) return Object.assign(linAxis(lo, hi, niceStep(hi - lo, 7)), { mirror: core, fmt });
    if (lo <= 0 && hi >= 0) ticks.push({ v: 0, major: true, strong: true, label: '0' });
    for (let d = core; d <= Math.max(Math.abs(lo), Math.abs(hi)) * 1.001; d *= 10) {
      for (let k = 1; k <= 9; k++) {
        [-1, 1].forEach((s) => {
          const v = s * +(k * d).toPrecision(6);
          if (v < lo * (lo < 0 ? 1.001 : 0.999) || v > hi * (hi > 0 ? 1.001 : 0.999)) return;
          const major = k === 1 || (close && (k === 2 || k === 5));
          ticks.push({ v, major, label: major ? say(v) : '' });
        });
      }
    }
    ticks.sort((p, q) => p.v - q.v);
    return { lo, hi, log: false, mirror: core, dp: 3, ticks, fmt, map: (v) => (at(v) - a) / (b - a), inv: (t) => back(a + t * (b - a)) };
  };
  // Distortion in percent: the dB scale kept, labelled in percent, so the axis is logarithmic: a decade every 20 dB,
  // lines at 1, 2 and 5.
  const pctLabel = (db) => String(+(100 * Math.pow(10, db / 20)).toPrecision(2));
  const pctAxis = (lo, hi) => {
    const ticks = [];
    for (let d = Math.floor(lo / 20) * 20; d <= hi + 1e-9; d += 20) {
      [0, 6.0206, 13.9794].forEach((o, i) => { const v = d + o; if (v >= lo - 1e-9 && v <= hi + 1e-9) ticks.push({ v, major: true, strong: i === 0, label: i === 0 || hi - lo <= 70 ? pctLabel(v) : '' }); });
    }
    return { lo, hi, log: false, pct: true, step: 20, dp: 0, ticks, map: (v) => (v - lo) / (hi - lo), inv: (t) => lo + t * (hi - lo) };
  };
  const pctFit = (vals, include) => {
    let lo = Infinity, hi = -Infinity;
    vals.concat(include || []).forEach((v) => { if (ok(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
    if (!isFinite(lo)) { lo = -100; hi = -40; }
    return pctAxis(Math.floor((lo - 2) / 20) * 20, Math.ceil((hi + 2) / 20) * 20);
  };
  const DIST_VIEWS = ['THD+N', 'Harmonics', 'Even and odd', 'Harmonics, normalised', 'THD, normalised'];
  // a sweep's views as the list names them (the setting keeps its value): what each draws, in a person's words
  const sgFmt = (v, dp) => (Math.abs(v) < 1e-9 ? m(0, dp) : sg(v, dp));
  // a tick's words: an axis of levels (dBV, dBu, dBFS ...) signs each figure, as every level is written (QA.fig)
  const tickText = (t, unit) => (t.label && QA.fig.isLevel(unit) ? QA.fig.signed(t.label) : t.label || '');
  const degFmt = (v, dp) => sgFmt(v, dp) + '°';

  // Interpolate a series at x (log x for frequency axes).
  const interp = (xs, ys, x, log) => {
    const n = xs.length;
    if (!n || x < xs[0] || x > xs[n - 1]) return null;
    let a = 0, b = n - 1;
    while (b - a > 1) { const c = (a + b) >> 1; if (xs[c] <= x) a = c; else b = c; }
    if (xs[b] === xs[a]) return ys[a];
    const t = log ? (Math.log(x) - Math.log(xs[a])) / (Math.log(xs[b]) - Math.log(xs[a])) : (x - xs[a]) / (xs[b] - xs[a]);
    return ok(ys[a]) && ok(ys[b]) ? ys[a] + t * (ys[b] - ys[a]) : null;
  };
  const nearest = (rows, key, x, log) => {
    let best = null, bd = Infinity;
    rows.forEach((r) => { const d = log ? Math.abs(Math.log(r[key]) - Math.log(x)) : Math.abs(r[key] - x); if (d < bd) { bd = d; best = r; } });
    return best;
  };
  const chOn = (c) => (c === 'L' ? QA.S.ui.showL : c === 'R' ? QA.S.ui.showR : true);
  const chColor = (c) => (c === 'L' ? '--trace-l' : '--trace-r');
  // A limit curve's levels inside a span of frequency, for the axis to take in. While one of its corners is being dragged
  // the axis stays as it was when the drag began (it would otherwise run away from the pointer).
  const curveLevels = (curve, lo, hi, sides) => {
    const cd = QA.S.ui.curveDrag;
    if (cd && cd.inc) return cd.inc;
    const out = [];
    if (curve) curve.points.forEach((p) => { if (p[0] >= lo && p[0] <= hi) sides.forEach((k) => { if (p[k] !== null && p[k] !== undefined) out.push(p[k]); }); });
    return out;
  };
  // A spectrum's columns: evenly spaced in octaves, or (g.lin) in hertz. The frequency at the middle of column i, and the column a frequency falls in.
  const colF = (g, i) => (g.lin ? g.fmin + (g.fmax - g.fmin) * (i + 0.5) / g.cols : g.fmin * Math.pow(g.fmax / g.fmin, (i + 0.5) / g.cols));
  const colOf = (g, f) => Math.floor((g.lin ? (f - g.fmin) / (g.fmax - g.fmin) : Math.log(f / g.fmin) / Math.log(g.fmax / g.fmin)) * g.cols);
  const hzFmt = (v) => (v >= 1000 ? +(v / 1000).toPrecision(4) + 'k' : String(+v.toPrecision(4)));
  const playedOf = (res) => (res && (res.channelsPlayed || (res.tone && res.tone.channels))) || 'LR';
  const limitsShown = () => { const s = QA.S.server; return !!s && !!s.settings.limits.on; };
  const limitValue = (page) => (QA.S.ui.drag && QA.S.ui.drag.page === page && ok(QA.S.ui.drag.value) ? QA.S.ui.drag.value : QA.settings().limits[page]);
  // The transients from LTspice that are ticked and loaded: [{r: the reference, t: its first trace}]
  QA.simHarmonics = () => (QA.S.server.references || []).filter((r) => r.shown && r.kind === 'tran')
    .map((r) => ({ r, t: QA.S.refData && QA.S.refData[r.id] && QA.S.refData[r.id].traces[0] })).filter((x) => x.t && x.t.harmonics);
  // The units a view may choose for each run by itself (by size, by length): a run laid on another is converted into
  // the unit of the run on show. ratio(from, to): what a value in `from` is multiplied by to read in `to`; null when the
  // two aren't the same quantity (or aren't known to be), and the overlay is then left off and said so.
  const UNITS = { V: ['V', 1], mV: ['V', 1e-3], 'µV': ['V', 1e-6], s: ['s', 1], seconds: ['s', 1], ms: ['s', 1e-3], 'µs': ['s', 1e-6], minutes: ['s', 60],
    '% of the peak': ['peak', 1e-2], 'ppm of the peak': ['peak', 1e-6] };
  const unitRatio = (from, to) => { if (from === to) return 1; const a = UNITS[from], b = UNITS[to]; return a && b && a[0] === b[0] ? a[1] / b[1] : null; };
  const ovLabel = (o) => (o.name ? o.name + ' · ' + o.id : o.nest && o.nest.label ? o.nest.label + ' · ' + o.id : o.id + ' · ' + (o.created || '').slice(11, 16));

  // -- models: what to draw, per measurement and view ----------------------------------------------------------------------
  // Bands: the spectrum added up into fractions of an octave, left and right side by side in each band.
  // The external gain an overlay's figures are drawn with: its own as its fetch says (extGainShown), else the page's
  QA.ovGain = (o, S) => (o && typeof o.eg === 'number' ? o.eg : +((S || {}).extGain) || 0);
  function bandsModel(page, res, S) {
    const B = res.graph.bands;
    if (!B || !B.f.length) return null;
    const watts = S.units === 'W' && QA.loadOf(res) > 0;
    const off = S.units === 'V' || (S.units === 'W' && !watts) ? 0 : QA.unitOff(S, res, page);
    const unit = S.units === 'V' || (S.units === 'W' && !watts) ? 'dBV' : watts ? 'dBW' : S.units;
    const chans = ['L', 'R'].filter((c) => B[c] && B[c].length && chOn(c));
    const vals = [];
    chans.forEach((c) => B[c].forEach((v) => { if (ok(v)) vals.push(v + off); }));
    const y = fitAxis(vals, 30, { n: 7 });
    const M = { kind: 'bands', x: logAxis(B.lo[0], B.hi[B.hi.length - 1]), y, xUnit: 'Hz', yUnit: unit, series: [], markers: [], off };
    chans.forEach((c, j) => {
      // each channel takes its own half of the band (the whole of it when the other is hidden), a hair apart
      const bars = B.f.map((f, i) => { const a = Math.log(B.lo[i]), w = (Math.log(B.hi[i]) - a) / chans.length; return [Math.exp(a + j * w + w * 0.06), Math.exp(a + (j + 1) * w - w * 0.06), ok(B[c][i]) ? B[c][i] + off : null]; });
      M.series.push({ type: 'bars', bars, color: chColor(c), alpha: 0.85 });
    });
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let i = 0;
      B.f.forEach((f, q) => { if (Math.abs(Math.log(f / fx)) < Math.abs(Math.log(B.f[i] / fx))) i = q; });
      const parts = [{ t: QA.hzShort(B.nominal ? B.nominal[i] : B.f[i]) + ' band · ' + QA.hzShort(B.lo[i]) + ' to ' + QA.hzShort(B.hi[i]), head: true }];
      chans.forEach((c) => parts.push({ t: c + ' ' + m(B[c][i] + off, 1) + ' ' + unit, color: chColor(c) }));
      return { x: B.f[i], parts };
    };
    M.title = (B.perOctave === 1 ? 'Octave' : '1/' + B.perOctave + '-octave') + ' bands' + (B.base === 'Base 2' ? ', base 2' : ', IEC base 10');
    M.hint = unit + ', everything in each band added up, the edge bins by their overlap · log frequency';
    M.chip = B.f.length + ' bands, ' + QA.hzShort(B.nominal ? B.nominal[0] : B.f[0]) + ' to ' + QA.hzShort(B.nominal ? B.nominal[B.f.length - 1] : B.f[B.f.length - 1]) + ' · a band’s level depends little on the FFT size (within 0.2 dB from 128k)' + (B.unresolved ? ' · ' + B.unresolved + ' low band' + (B.unresolved > 1 ? 's' : '') + ' left out: the FFT can’t resolve them' : '');
    return M;
  }

  function spectrumModel(page, res, S, ovs) {
    // zoomed in: the stretch on show fetched again at full resolution, once it has arrived for this run and box
    const zd = QA.S.zoomData && QA.S.zoomData[page];
    const sp = zd && zd.sp && zd.key === QA.zoomDataKey(page) ? zd.sp : res.graph.spectrum;
    const fine = sp !== res.graph.spectrum;
    const live0 = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const dens = page === 'noise' && S.density === 'On' && ok(res.densityOffsetDb);
    const imd = page === 'imd';                                   // IMD has no units or window settings: dBV, its own window
    const watts = !imd && S.units === 'W' && QA.loadOf(res) > 0;
    // columns in a unit of their own (a DAC's tone drawn from its raw capture: dBFS) are drawn in it, nothing taken off
    const fixed = res.graph.spectrum.unit || null;
    const off = fixed ? 0 : (imd || S.units === 'V' || (S.units === 'W' && !watts) ? 0 : QA.unitOff(S, res, page)) + (dens ? res.densityOffsetDb : 0);
    const unit = fixed || (imd || S.units === 'V' || (S.units === 'W' && !watts) ? 'dBV' : watts ? 'dBW' : S.units) + (dens ? '/√Hz' : '');
    // the window the run was made with (its result names it), else the setting's
    const win = imd ? (res.std === 'Multitone' || res.std === 'NPR' ? 'rectangular' : 'Blackman-Harris') : res.window || S.win;
    const fAt = (i, g) => colF(g, i);
    let peak = -Infinity;
    const mins = [];
    ['L', 'R'].forEach((c) => sp[c + 'mx'].forEach((v, i) => { if (fAt(i, sp) >= 20 && v / 10 > peak) peak = v / 10; }));
    sp.Lmn.forEach((v, i) => { if (fAt(i, sp) >= 20) mins.push(v / 10); });
    mins.sort((a, b) => a - b);
    const floor = mins.length ? mins[Math.floor(mins.length * 0.05)] : peak - 100;
    const deep = QA.isThd(page) || page === 'imd';
    const step = deep ? 20 : 10;
    const top = Math.ceil((peak + off + 4) / step) * step;
    let bot = Math.floor((floor + off - 6) / step) * step;
    const minSpan = deep ? 120 : 60, maxSpan = deep ? 220 : 140;
    if (top - bot < minSpan) bot = top - minSpan;
    if (top - bot > maxSpan) bot = top - maxSpan;
    const M = { kind: 'spectrum', x: sp.lin ? linAxis(sp.fmin, sp.fmax, niceStep(sp.fmax - sp.fmin, 10), hzFmt) : logAxis(sp.fmin, sp.fmax), y: linAxis(bot, top, step), xUnit: 'Hz', yUnit: unit || 'dBV', series: [], markers: [], off };
    // Runs laid on it: each column's loudest bin; per root hertz, as the run on show is drawn (each column's power mean)
    // with each run's own bandwidth taken off (its FFT size and window set it). A run without one is left off, said so.
    // (each run laid on drawn with the external gain ITS figures are said with, never the run on show's: QA.ovGain)
    const egPart = fixed || imd || S.units === 'V' || (S.units === 'W' && !watts) || (S.units === 'dBr' && S.dbrRef !== 'Typed' && page !== 'noise') ? 0 : 1;
    const ovEg = (o) => egPart * ((+S.extGain || 0) - QA.ovGain(o, S));
    const ovOff = (o) => (dens ? off - res.densityOffsetDb + o.res.densityOffsetDb : off) + ovEg(o), left = [];
    const ovDens = (o, g) => !dens || (ok(o.res.densityOffsetDb) && !!g.Lav);
    ovs.forEach((o, k) => {
      const g = o.res.graph && o.res.graph.spectrum;
      if (!g || !ovDens(o, g)) { left.push({ id: o.id, why: g ? 'no density in this run' : 'no spectrum in this run' }); return; }
      const oo = ovOff(o);
      ['R', 'L'].forEach((c) => {
        if (!chOn(c)) return;
        if (dens) { if (g[c + 'av']) M.series.push({ type: 'line', pts: g[c + 'av'].map((v, i) => [colF(g, i), v / 10 + oo]), color: OVC[k % 4], width: c === 'L' ? 1.2 : 1, dash: OVD[k % 4], alpha: c === 'L' ? 1 : 0.5 }); }
        else M.series.push({ type: 'cols', g, c, maxOnly: true, color: OVC[k % 4], width: 1, off: off + ovEg(o), alpha: c === 'L' ? 1 : 0.5 });
      });
    });
    if (left.length) M.ovLeftOut = left;
    // density mode draws each column's power mean (a floor's density; the loudest bin rises with the bins a column holds)
    ['R', 'L'].forEach((c) => { if (chOn(c)) M.series.push(dens && sp[c + 'av'] ? { type: 'line', pts: sp[c + 'av'].map((v, i) => [fAt(i, sp), v / 10 + off]), color: chColor(c), width: 1 } : { type: 'cols', g: sp, c, color: chColor(c), width: 1, off }); });
    // cross-correlation: the cross-spectrum's magnitude, one more trace (a picture: no figure is read from it), and the
    // residual the inputs' own noise alone would leave, dashed, which the trace sits on where nothing is shared
    if (sp.Xmx && !dens) {
      M.series.push({ type: 'cols', g: sp, c: 'X', maxOnly: true, color: '--text', width: 1, off });
      if (sp.Xres) M.series.push({ type: 'line', pts: sp.Xres.map((v, i) => [fAt(i, sp), v / 10 + off]), color: '--text', width: 1, dash: [4, 3], alpha: 0.6 });
    }
    if (S.peak === 'On' && (QA.isThd(page) || page === 'noise')) {
      // peak hold: the loudest each column reached in any one block, a thin line over the average
      ['R', 'L'].forEach((c) => { if (chOn(c) && sp[c + 'pk']) M.series.push({ type: 'line', pts: sp[c + 'pk'].map((v, i) => [fAt(i, sp), v / 10 + off]), color: chColor(c), width: 0.8, alpha: 0.55 }); });
    }
    const C = res.channels;
    if (page === 'thd' && res.fundamentalHz) {
      // simulated transients, ticked: each harmonic a short dashed tick at the level it would have beside the measured tone
      const fund = Math.max(ok(C.L.fundamental) ? C.L.fundamental : -999, ok(C.R.fundamental) ? C.R.fundamental : -999);
      QA.simHarmonics().forEach((sim, k) => sim.t.harmonics.forEach((h) => {
        const f = h.n * res.fundamentalHz;
        if (fund > -900 && h.dbc > -160 && f < sp.fmax && fund + h.dbc + off > bot) M.series.push({ type: 'line', pts: [[f / 1.07, fund + h.dbc + off], [f * 1.07, fund + h.dbc + off]], color: OVC[(k + 2) % 4], width: 2, dash: [4, 2], sim: sim.r.id });
      }));
    }
    if (QA.isThd(page) && S.markers === 'On' && res.fundamentalHz) {
      const f0 = res.fundamentalHz;
      const fund = Math.max(ok(C.L.fundamental) ? C.L.fundamental : -999, ok(C.R.fundamental) ? C.R.fundamental : -999);
      M.markers.push({ id: 'tone', x: f0, y: fund + off, name: res.tone ? 'Fundamental ' + QA.hzShort(f0) : 'Fundamental', prio: 2 });
      const topH = QA.harmTop(S, res);
      // the harmonics of the channels that played (one the generator didn't play into has none)
      const hc = (C.L.harmonics || []).length ? 'L' : 'R', ho = hc === 'L' ? 'R' : 'L';
      (C[hc].harmonics || []).forEach((h, i) => {
        const hr = (C[ho].harmonics || [])[i];
        if (!(h.hz < sp.fmax)) return;
        let v = Math.max(ok(h.dbv) ? h.dbv : -999, hr && ok(hr.dbv) ? hr.dbv : -999);
        const under = v < -900;                     // under the noise floor on both channels: marked where the floor is
        if (under && ok(h.floorDbc) && ok(C[hc].fundamental)) v = C[hc].fundamental + h.floorDbc;
        if (v < -900) return;
        M.markers.push({ id: 'H' + h.n, x: h.hz, y: v + off, name: 'H' + h.n, dim: under || h.n > topH, prio: h.n <= 5 ? 1 : 0 });
      });
    }
    if (page === 'imd') {
      // The two tones, and every product clear of the floor on either channel
      const ch = C.L || C.R;
      if (ch && res.std === 'NPR') {
        // each notch, at the floor inside it
        (ch.notches || []).forEach((x, i) => {
          const j = colOf(sp, x.hz);
          // (a notch a line fills is a bound, "more than": rounded down, never to a figure it may not reach)
          if (j >= 0 && j < sp.cols) M.markers.push({ id: 'n' + i, x: x.hz, y: sp.Lmn[j] / 10 + off, name: 'NPR ' + (x.nprAtLeast ? '>' + m(QA.roundOut(x.npr, 0, false), 0) : m(x.npr, 0)), prio: 2 });
        });
      } else if (ch && res.std !== 'Multitone') {
        M.markers.push({ id: 't1', x: res.f1, y: ch.tone1 + off, name: QA.hzShort(res.f1), prio: 2 }, { id: 't2', x: res.f2, y: ch.tone2 + off, name: QA.hzShort(res.f2), prio: 2 });
        if (res.std === 'Three-tone' && ok(res.f3) && ok(ch.tone3)) M.markers.push({ id: 't3', x: res.f3, y: ch.tone3 + off, name: QA.hzShort(res.f3), prio: 2 });
        (ch.products || []).forEach((p, i) => {
          const pr = C.R && C.R.products ? C.R.products[i] : null;
          const v = Math.max(ok(p.dbv) ? p.dbv : -999, pr && ok(pr.dbv) ? pr.dbv : -999);
          if (v > -900) M.markers.push({ id: 'p' + i, x: p.hz, y: v + off, name: 'd' + p.order, prio: p.order <= 3 ? 1 : 0 });
        });
      }
    }
    if (page === 'noise') {
      const lines = {};
      ['L', 'R'].forEach((c) => (C[c].lines || []).forEach((l) => { if (ok(l.above) && l.above >= 3 && ok(l.dbv)) lines[l.hz] = Math.max(ok(lines[l.hz]) ? lines[l.hz] : -999, l.dbv); }));
      Object.keys(lines).forEach((k) => M.markers.push({ id: 'hum' + k, x: +k, y: lines[k] + off, name: QA.hzShort(+k), prio: 1 }));
    }
    M.cursor = (t) => {
      // the column under the pointer on the axis as it stands (zoomed or not), then the nearest peak, if snapping
      const col = (f) => Math.min(sp.cols - 1, Math.max(0, colOf(sp, f)));
      let i = col(M.x.inv(t));
      if (QA.S.ui.snap !== false) {
        const reach = Math.max(2, Math.round(0.012 * sp.cols * (sp.lin ? (M.x.hi - M.x.lo) / (sp.fmax - sp.fmin) : Math.log(M.x.hi / M.x.lo) / Math.log(sp.fmax / sp.fmin))));
        const top = (j) => Math.max(chOn('L') ? sp.Lmx[j] : -1e9, chOn('R') ? sp.Rmx[j] : -1e9);
        for (let j = Math.max(0, i - reach), best = top(i); j <= Math.min(sp.cols - 1, i + reach); j++) if (top(j) > best) { best = top(j); i = j; }
      }
      const f = fAt(i, sp);
      const parts = [{ t: QA.hz(f), head: true }], vals = {};
      ['L', 'R'].forEach((c) => { if (chOn(c)) { vals[c] = (dens && sp[c + 'av'] ? sp[c + 'av'][i] : sp[c + 'mx'][i]) / 10 + off; parts.push({ t: c + ' ' + m(vals[c], 1) + ' ' + unit + (dens ? ' (the column’s mean)' : ''), color: chColor(c) }); } });
      ovs.forEach((o, k) => {
        const g = o.res.graph && o.res.graph.spectrum;
        if (!g || !ovDens(o, g)) return;                       // left off the graph: no figure either
        const j = colOf(g, f);
        if (j >= 0 && j < g.cols) ['L', 'R'].forEach((c) => { const col = dens ? g[c + 'av'] : g[c + 'mx']; if (chOn(c) && col) parts.push({ t: o.id + ' ' + c + ' ' + m(col[j] / 10 + ovOff(o), 1), color: OVC[k % 4] }); });
      });
      return { x: f, parts, vals, unit };
    };
    M.fine = fine;
    const harm = (c) => (C[c].harmonics || []).filter((h) => h.n <= 5).map((h) => m(h.dbc, 1)).join(', ');
    M.title = 'Spectrum';
    M.peak = S.peak === 'On' && (QA.isThd(page) || page === 'noise') && !!(sp.Lpk || sp.Rpk);
    // the external gain named only where the drawing takes it off (not in V, W with no load, IMD, or dBr against the measured left level)
    const egOff = !!S.extGain && !(imd || S.units === 'V' || (S.units === 'W' && !watts)) && QA.unitOff(Object.assign({}, S, { extGain: 0 }), res, page) !== QA.unitOff(S, res, page);
    M.hint = unit + ' per bin' + (watts ? ' into ' + QA.loadOf(res) + ' Ω' : '') + (sp.lin ? ' · linear frequency · ' : ' · log frequency · ') + QA.termChoice('thd', 'win', win) + ' window' + (egOff ? ' · less ' + S.extGain + ' dB DUT gain' : '') + (res.averages > 1 ? ' · ' + res.averages + ' averages, ' + (res.averaging || 'power').toLowerCase() : '')
      // [design F4/F5 5]: the blocks' overlap and the averages in effect, worded alike for blocks that overlap (live,
      // Faster) and for a run's, each its own capture (QA.averagingText mirrors readings.averaging_text)
      + (ok(res.effectiveAverages) ? ' · blocks’ overlap ' + QA.averagingText(res.overlapPct, res.effectiveAverages, res.blocksAveraged !== undefined && res.blocksAveraged !== null ? res.blocksAveraged : res.averages, res.overlapRangePct) : '');
    const peakNote = M.peak ? ' · thin line: peak hold, the loudest any block reached' + (live0 ? ' since continuous mode started' + (live0.live && live0.live.peakBlocks ? ' (' + live0.live.peakBlocks + ' blocks)' : '') : '') : '';
    // (the generator's signal that is not one tone has no harmonics to name: no empty "L · R" for it)
    M.chip = (QA.isThd(page) && page === 'gen' && res && (res.toneless || res.notOneTone) ? (S.markers === 'On' ? 'Click a marker for its details' : '')
      : QA.isThd(page) ? 'Harmonics H2 to H5, dBc' + ['L', 'R'].map((c) => (harm(c) ? ' · ' + c + ' ' + harm(c) : '')).join('') + (S.markers === 'On' ? ' · click a marker for its details' : '')
      : imd && res.std === 'Multitone' ? res.tonesN + ' tones, ' + (res.mtCount ? 'logarithmically spaced' : (res.mtDensity || 3) + ' to an octave') + ', on bins twice an odd number: the gaps between them hold the distortion and noise'
      : imd && res.std === 'NPR' ? 'Pink noise with notches at ' + (((C.L || C.R || {}).notches) || []).map((x) => QA.hzShort(x.hz)).join(', ') + ': what fills them is distortion · click a notch for its details'
      : imd && res.std === 'Three-tone' ? 'Three-tone: ' + QA.hzShort(res.f1) + ', ' + QA.hzShort(res.f2) + ' and ' + QA.hzShort(res.f3) + ' · each product read alone and clear of the floor is marked dN (its order) · click one for its details'
      : imd ? res.std + ': ' + QA.hzShort(res.f1) + ' and ' + QA.hzShort(res.f2) + ', ' + res.ratio + ':1 · each product clear of the floor is marked dN (its order) · click one for its details'
      // (the mains the run looked for, as it kept it: never today's setting over an earlier run)
      : 'Hum lines at ' + (res && isFinite(+res.mains) && +res.mains > 0 ? +res.mains : S.mains) + ' Hz and its harmonics are marked when they stand 3 dB or more above the noise around them') + peakNote;
    return M;
  }

  // A spectrogram's colours, low to high, for each choice of its colour map, and grey for a picture without colour
  // (Monochrome), and the rules for the channel drawn, the columns resolved and the span of levels: held here once for
  // the window (plots.SG_COLOURS, sg_rgb, sg_span and sg_plan hold the same for the report and the PNG, and
  // tests/test_spectrogram_colours.py feeds both the same cases). Rainbow: many clearly different colours, violet
  // through blue, green and yellow to red; violet to yellow: even steps of lightness, readable without telling red from
  // green. The same in both themes.
  const SG_COLOURS = {
    Rainbow: [[48, 18, 110], [36, 60, 215], [0, 140, 240], [0, 190, 170], [60, 200, 60], [190, 220, 20], [255, 200, 0], [255, 120, 0], [215, 25, 28]],
    'Violet to yellow': [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]],
  };
  const SG_GREY = [[24, 24, 24], [236, 236, 236]];
  const SG_ENDS = { Rainbow: ['violet', 'red'], 'Violet to yellow': ['dark violet', 'yellow'], grey: ['dark grey', 'light grey'] };     // the ends in words
  const SG_CELL_MIN = -200, SG_MIN_BINS = 2;            // the cells' floor (one byte, whole dB); a column resolved holds two bins
  const sgName = (S) => (QA.S.ui.mono ? 'grey' : S && SG_COLOURS[S.sgColours] ? S.sgColours : 'Rainbow');
  // the colour of a level a fraction t of the way up the span: below it the lowest colour, above it the highest, never blank
  function sgRgb(t, name) {
    const st = name === 'grey' ? SG_GREY : SG_COLOURS[name] || SG_COLOURS.Rainbow;
    t = Math.max(0, Math.min(1, isFinite(t) ? t : 0)) * (st.length - 1);
    const i = Math.min(st.length - 2, Math.floor(t)), f = t - i;
    return [0, 1, 2].map((j) => Math.floor(st[i][j] + f * (st[i + 1][j] - st[i][j]) + 0.5));
  }
  // a field of the spectrogram's look as the schema has it (its default, its limits)
  const sgField = (k) => (QA.S.schema && QA.S.schema.groups && QA.S.schema.groups.thd && QA.S.schema.groups.thd[k]) || {};
  const sgNum = (v) => (v === null || v === undefined || v === '' || typeof v === 'boolean' || !isFinite(+v) ? null : +v);
  // the levels the colours span: the top the loudest resolved cell rounded up to 10 dB (Peak, and a typed top that is
  // empty or not a number) or the level typed (Typed), held within the typed top's limits; the bottom the range below it
  // (one not a positive number: the schema's default), never under the cells' floor
  function sgSpan(peak, S) {
    S = S || {};
    let rng = sgNum(S.sgRange);
    if (rng === null || !(rng > 0)) rng = +sgField('sgRange').default;
    let hi = S.sgTop === 'Typed' ? sgNum(S.sgTopLevel) : null;
    const top = sgField('sgTopLevel');
    if (hi === null) hi = peak !== null && isFinite(peak) ? Math.ceil(peak / 10) * 10 : +top.min;
    hi = Math.min(Math.max(hi, +top.min), +top.max);
    return { lo: Math.max(hi - rng, SG_CELL_MIN), hi };
  }
  // the lowest frequency a spectrogram resolves: two of its FFT's bins (frames of `frame` points, or Noise & hum's whole
  // blocks of `block` seconds); 0 where neither is kept
  const sgLowestHz = (g) => SG_MIN_BINS * (sgNum(g.frame) ? 2 * g.fmax / g.frame : sgNum(g.block) ? 1 / g.block : 0);
  // what a spectrogram draws (plots.sg_plan): the channel (IN L where shown and kept, else IN R; none where neither), the
  // first column resolved (those centred under the lowest frequency resolved are drawn empty and read by nothing), the
  // loudest resolved cell and the span
  // why a kept spectrogram draws nothing with the switches on show (plots.sg_plan's words), or '' where it draws
  const sgWhyOf = (g, shown) => {
    if (!g.L && !g.R) return 'This spectrogram holds neither channel.';
    if (!shown.L && !shown.R) return 'Both channels are hidden: show IN L or IN R to draw the spectrogram.';
    if ((shown.L && g.L) || (shown.R && g.R)) return '';
    const off = shown.L ? 'L' : 'R', kept = off === 'L' ? 'R' : 'L';
    return 'IN ' + off + ' was not saved in this spectrogram: show IN ' + kept + ' to draw it.';
  };
  function sgPlan(g, S, shown) {
    const why = sgWhyOf(g, shown);
    if (why) return { c: null, why };
    const c = shown.L && g.L ? 'L' : 'R';
    const data = sgCells(g, c), lowest = sgLowestHz(g);
    let first = 0;
    while (first < g.cols && colF(g, first) < lowest) first++;
    let peak = null;
    for (let r = 0; r < g.rows; r++) for (let k = first; k < g.cols; k++) { const v = data[r * g.cols + k] - g.offset; if (peak === null || v > peak) peak = v; }
    const sp = sgSpan(peak, S);
    return { c, data, first, lowest, peak, lo: sp.lo, hi: sp.hi };
  }
  // the colour of each byte a cell can hold (whole dB plus the offset), for one drawing: recoloured, never recomputed
  const sgLut = (name, lo, hi, offset) => { const out = []; for (let b = 0; b < 256; b++) out.push(sgRgb((b - offset - lo) / (hi - lo), name)); return out; };
  const sgAcross = (S) => (S && S.sgAxes ? S.sgAxes : sgField('sgAxes').default) !== 'Frequency across';
  const unb64 = (s) => { const b = atob(s || ''), out = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) out[i] = b.charCodeAt(i); return out; };

  // The spectrogram: each block's spectrum in turn (Noise & hum), short frames through a block (Level & distortion, the
  // generator) or through a log sweep's recording (Frequency response), oldest first; colour is dBV per bin, under the
  // page's colour map, range and top, time across or frequency across, a colour bar beside it
  const SG_DATA = new WeakMap();             // a run's cells decoded once: a change of colours draws them again from these
  const sgCells = (g, c) => { let d = SG_DATA.get(g); if (!d) SG_DATA.set(g, d = {}); return d[c] || (d[c] = unb64(g[c])); };
  function spectroModel(res, S, page) {
    const g = res.graph.spectrogram;
    if (!g) return null;
    const P = sgPlan(g, S, { L: chOn('L'), R: chOn('R') });
    if (!P.c) return null;                    // (needs() says why, from the run and the switches on show)
    const c = P.c, lo = P.lo, hi = P.hi, first = P.first, name = sgName(S), across = sgAcross(S);
    const H = { rows: g.rows, cols: g.cols, fmin: g.fmin, fmax: g.fmax, dt: g.dt, offset: g.offset, data: P.data };
    const T = H.rows * H.dt;
    const tAx = linAxis(0, T, niceStep(T, 6)), fAx = logAxis(H.fmin, H.fmax);
    const step = niceStep(hi - lo, 5), ticks = [];
    for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + 1e-9; k++) ticks.push(k * step);
    const M = { kind: 'spectrogram', sgAcross: across, x: across ? tAx : fAx, y: across ? fAx : tAx, xUnit: across ? 's' : 'Hz', yUnit: across ? 'Hz' : 's',
      series: [{ type: 'heat', h: H, lo, hi, name, across, first }], markers: [], pad: { l: PAD0.l, r: 74, t: PAD0.t, b: PAD0.b },
      bar: { name, lo, hi, unit: 'dBV', ticks } };
    const below = first ? 'below ' + m(P.lowest, 0) + ' Hz: not resolved at this FFT size' : '';      // (whole hertz, as the report's words)
    M.cursor = (t) => {
      if (across) {
        // a moment: the loudest resolved frequency then, and its level
        const time = M.x.inv(t);
        if (!(time >= 0 && time < H.rows * H.dt)) return null;      // (no reading outside the recorded time)
        const r = Math.max(0, Math.min(H.rows - 1, Math.floor(time / H.dt)));
        let best = null, at = first;
        for (let k = first; k < H.cols; k++) { const v = H.data[r * H.cols + k] - H.offset; if (best === null || v > best) { best = v; at = k; } }
        return { x: time, parts: [{ t: m(time, 2) + ' s', head: true }, { t: best === null ? 'nothing resolved' : c + ' loudest ' + m(best, 0) + ' dBV at ' + QA.hz(colF(H, at)), color: chColor(c) }] };
      }
      const f = M.x.inv(t);
      if (!(f >= H.fmin && f <= H.fmax)) return null;              // (nor outside the kept frequencies)
      const k = Math.max(0, Math.min(H.cols - 1, Math.floor(Math.log(f / H.fmin) / Math.log(H.fmax / H.fmin) * H.cols)));
      if (k < first) return { x: f, parts: [{ t: QA.hz(f), head: true }, { t: 'not resolved at this FFT size', color: chColor(c) }] };
      let best = -999, at = 0, sum = 0;
      for (let r = 0; r < H.rows; r++) { const v = H.data[r * H.cols + k] - H.offset; sum += v; if (v > best) { best = v; at = r; } }
      return { x: f, parts: [{ t: QA.hz(f), head: true }, { t: c + ' loudest ' + m(best, 0) + ' dBV at ' + m(at * H.dt, 1) + ' s · mean ' + m(sum / H.rows, 0) + ' dBV', color: chColor(c) }] };
    };
    M.title = 'Spectrogram';
    const sweep = page === 'fr', one = !sweep && g.frameMs !== undefined;     // of one block: short frames through it
    M.hint = (sweep ? 'short FFTs through the sweep’s recording' : one ? 'short FFTs through the first block' : 'each block’s spectrum in turn') + ', oldest at the ' + (across ? 'left' : 'bottom') + ' · ' + (c === 'L' ? 'left' : 'right') + ' channel · log frequency';
    const overlapping = !one && !sweep && g.block && g.hop && g.hop < g.block * 0.999;       // live blocks at the Faster hop share frames
    const ends = SG_ENDS[name];
    // frames further apart than their length: what lies between them is not shown (a long sweep at the frame cap)
    const gapMs = (one || sweep) && g.hopMs > g.frameMs * 1.0001 ? g.hopMs - g.frameMs : 0;
    const frames = m(T * (sweep ? 1 : 1000), sweep ? 1 : 0) + (sweep ? ' s' : ' ms') + ' in ' + H.rows + ' frames of ' + m(g.frameMs, 1) + ' ms, every ' + m(g.hopMs, 1) + ' ms'
      + (gapMs ? ': ' + m(gapMs, 1) + ' ms between frames not shown; a larger Spectrogram FFT size closes it' : '');
    const lv = (v) => QA.fig.level(v, Math.abs(v - Math.round(v)) > 1e-9 ? 1 : 0);      // (a typed top as typed: its tenth kept)
    M.chip = 'Colour: ' + lv(lo) + ' dBV (' + ends[0] + ') to ' + lv(hi) + ' dBV (' + ends[1] + '), quieter or louder in the end colours; each cell the power mean of the bins in its band (a floor reads its density × bin; a tone reads under its level by the bins it shares the band with)'
      + (below ? ' · ' + below + '; a larger ' + (page === 'noise' ? 'FFT size' : 'Spectrogram FFT size') + ' shows lower' : '') + ' · '
      + (sweep ? frames + ' · the sweep rises as a line, each harmonic a line above it (the second an octave up)'
        : (one ? frames : m(T, 1) + ' s in ' + H.rows + ' rows every ' + m(H.dt * 1000, 0) + ' ms' + (overlapping ? ' (blocks of ' + m(g.block * 1000, 0) + ' ms, overlapping)' : g.merge > 1 ? ' (' + g.merge + ' blocks each)' : '') + (g.records > 1 ? ' · ' + g.records + ' records, a gap between each' : ''))
          + (across ? ' · a streak up the graph is a burst; a line that wanders is drift' : ' · a streak across is a burst; a line that wanders is drift'));
    return M;
  }

  function waveModel(page, res, residual, hum) {
    const w0 = hum ? res.graph.mains : res.graph.waveform;
    // The residual view: the same frames, each channel less its own fitted fundamental
    const w = residual && w0.rL ? { ms: w0.ms, dt: w0.dt, L: w0.rL, R: w0.rR } : w0;
    let maxAbs = 0;
    ['L', 'R'].forEach((c) => w[c].forEach((v) => { if (Math.abs(v) > maxAbs) maxAbs = Math.abs(v); }));
    const sc = maxAbs >= 0.5 ? [1, 'V'] : maxAbs >= 5e-4 ? [1e3, 'mV'] : [1e6, 'µV'];
    const A = Math.max(maxAbs * sc[0], 1e-9);
    const step = niceStep(2 * A * 1.1, 4);
    const top = Math.max(step, Math.ceil(A * 1.04 / step) * step);
    const pre = w0.preMs || 0, tg = w0.trig || {};
    const M = { kind: 'wave', x: linAxis(-pre, w.ms - pre, niceStep(w.ms, 10), pre ? sgFmt : undefined), y: linAxis(-top, top, step, sgFmt), xUnit: 'ms', yUnit: sc[1], series: [], markers: [] };
    if ((tg.kind === 'Rising' || tg.kind === 'Falling') && tg.found && !residual) M.series.push({ type: 'line', pts: [[-pre, tg.level * sc[0]], [w.ms - pre, tg.level * sc[0]]], color: '--text-3', width: 1, dash: [3, 4] }, { type: 'line', pts: [[0, -top], [0, top]], color: '--text-3', width: 1, dash: [3, 4] });
    ['R', 'L'].forEach((c) => { if (chOn(c)) M.series.push({ type: 'line', pts: w[c].map((v, i) => [i * w.dt * 1000 - pre, v * sc[0]]), color: chColor(c), width: 1.4 }); });
    M.cursor = (t) => {
      const n = w.L.length, i = Math.max(0, Math.min(n - 1, Math.round((M.x.inv(Math.min(1, Math.max(0, t))) + pre) / (w.dt * 1000))));   // on the axis as it stands
      const parts = [{ t: sg(i * w.dt * 1000 - pre, 3) + ' ms', head: true }];
      ['L', 'R'].forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + sg(w[c][i] * sc[0], 3) + ' ' + sc[1], color: chColor(c) }); });
      return { x: i * w.dt * 1000 - pre, parts };
    };
    M.title = hum ? 'Hum' : residual && w0.rL ? 'Residual' : 'Waveform';
    if (hum) {
      M.kind = 'hum';
      M.hint = sc[1] + ' vs time · two cycles of the mains' + (w0.locked ? ', found at ' + m(w0.hz, 3) + ' Hz' : '') + ' · everything else averaged away';
      const C = res.channels || {}, kinds = ['L', 'R'].map((c) => (C[c] && C[c].humKind ? C[c].humKind.text : null)).filter(Boolean);
      M.chip = w0.locked ? 'Peak to peak ' + ['L', 'R'].map((c) => (w0.pp[c] !== null && w0.pp[c] !== undefined ? QA.vParts(w0.pp[c]).join(' ') : '—')).join(' / ') + (kinds.length ? ' · ' + kinds[0] : '')
        : 'No multiple of the mains stands clear of the noise: nothing to lock to. What is drawn is the noise, averaged at the nominal mains frequency.';
      return M;
    }
    if (residual && w0.rL) M.kind = 'residual';
    M.hint = sc[1] + ' vs time · ' + (w0.trigger ? m(w.ms, 1) + ' ms from the fundamental’s rising zero crossing'
      : tg.kind === 'Rising' || tg.kind === 'Falling' ? (tg.found ? 'triggered where IN ' + tg.ch + ' ' + (tg.kind === 'Rising' ? 'rises' : 'falls') + ' through ' + QA.vParts(tg.level).join(' ') : 'IN ' + tg.ch + ' never ' + (tg.kind === 'Rising' ? 'rises' : 'falls') + ' through ' + QA.vParts(tg.level).join(' ') + ': the start of the block')
        : 'the first ' + m(w.ms, 1) + ' ms of the first block') + (page === 'noise' ? ' · DC removed' : '');
    if (residual && w0.rL) {
      const rr = w0.residualRms || {};
      M.chip = 'The signal less its fitted fundamental: harmonics, crossover spikes and noise · RMS ' + ['L', 'R'].map((c) => (rr[c] !== null && rr[c] !== undefined ? QA.vParts(rr[c]).join(' ') : '—')).join(' / ');
    } else M.chip = QA.isThd(page) ? 'Peak ' + m(maxAbs, 3) + ' V on the larger channel (' + m(maxAbs / Math.SQRT2, 3) + ' V RMS for a sine)' + (w0.trigger ? ' · triggered on ' + QA.hzShort(res.fundamentalHz) : '') : 'The noise itself, ' + m(maxAbs * 1e6, 1) + ' µV at its largest here';
    return M;
  }

  // The envelope: the level against time over the whole first block, dBV (engine.envelope_graph). Zoomed into a stretch,
  // the stretch's own spectrum is a click away (Spectrum of this stretch).
  function envModel(res) {
    const e = res.graph.envelope, chans = ['L', 'R'].filter((c) => e[c]), long = e.ms > 2000, k = long ? 1 : 1000;
    const vals = [];
    chans.forEach((c) => e[c].forEach((v) => { if (v > -250) vals.push(v); }));
    const T = e.ms / 1000 * k;
    const M = { kind: 'envelope', x: linAxis(0, T, niceStep(T, 10)), y: fitAxis(vals, 6, { fmt: sgFmt }), xUnit: long ? 's' : 'ms', yUnit: 'dBV', series: [], markers: [] };
    const tOf = (i) => (e.t0 + i * e.dt) * k;
    ['R', 'L'].forEach((c) => { if (chOn(c) && e[c]) M.series.push({ type: 'line', pts: e[c].map((v, i) => [tOf(i), v]), color: chColor(c), width: 1.4 }); });
    M.cursor = (t) => {
      const n = e[chans[0]].length, i = Math.max(0, Math.min(n - 1, Math.round((M.x.inv(t) / k - e.t0) / e.dt)));
      const parts = [{ t: m(tOf(i), long ? 3 : 1) + (long ? ' s' : ' ms'), head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + sg(e[c][i], 2) + ' dBV', color: chColor(c) }); });
      return { x: tOf(i), parts };
    };
    M.title = 'Envelope';
    M.hint = 'dBV vs time · the level over ' + m(e.winMs, e.winMs < 2 ? 2 : 1) + ' ms windows, the whole first block';
    M.chip = 'Zoom into a stretch (drag across it, or Axes) for its own spectrum';
    return M;
  }

  // Noise modulation (Fielder): each step's noise by third-octave band, the tone and its harmonics left out, one curve
  // a step, fainter for quieter steps; the left solid, the right dashed.
  function noiseModModel(res) {
    const nm = res.noiseMod, f = nm.f, chans = ['L', 'R'].filter((c) => nm[c]);
    const vals = [];
    chans.forEach((c) => nm[c].bands.forEach((row) => (row || []).forEach((v) => { if (ok(v)) vals.push(v); })));
    const M = { kind: 'noisemod', x: logAxis(16, 25000), y: fitAxis(vals, 10, { fmt: sgFmt }), xUnit: 'Hz', yUnit: 'dBV', series: [], markers: [] };
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      const k = nm[c].bands.length;
      nm[c].bands.forEach((row, i) => {
        if (!row) return;
        M.series.push({ type: 'line', pts: f.map((x, j) => [x, row[j]]).filter((p) => ok(p[1])), color: chColor(c), width: i === k - 1 ? 1.6 : 1, alpha: 0.25 + 0.75 * (i + 1) / k, dash: c === 'R' ? [5, 3] : undefined });
      });
    });
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let j = 0;
      f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[j] / fx))) j = k; });
      const parts = [{ t: QA.hz(f[j]) + ' band', head: true }];
      chans.forEach((c) => {
        if (!chOn(c)) return;
        const col = nm[c].bands.map((row) => (row ? row[j] : null)).filter(ok);
        parts.push({ t: c + (col.length ? ' ' + m(Math.min.apply(null, col), 1) + ' to ' + m(Math.max.apply(null, col), 1) + ' dBV · moves ' + m(nm[c].spread[j], 2) + ' dB' : ' —') + (nm[c].chance && ok(nm[c].chance[j]) ? ' (chance alone ' + m(nm[c].chance[j], 1) + ')' : ''), color: chColor(c) });
      });
      return { x: f[j], parts };
    };
    M.title = 'Noise modulation';
    M.hint = 'dBV in each third octave vs frequency, the tone and its harmonics left out · one curve a step, fainter for quieter';
    M.chip = 'Levels ' + m(Math.min.apply(null, nm.levels), 1) + ' to ' + m(Math.max.apply(null, nm.levels), 1) + ' dBV · ' + nm.levels.length + ' steps'
      // the analyzer's own floor moved with the range, about 6 dB a range: the bands' movement isn't the device's alone
      + (nm.rangesChanged ? ' · input range changed: the analyzer’s floor moved with it' : '');
    return M;
  }

  // X–Y: the right input against the left, over the frames the scope shows, on equal scales.
  function xyModel(res, cvId) {
    const w = res.graph.waveform;
    if (!w || !w.L || !w.R) return null;
    let big = 0;
    w.L.concat(w.R).forEach((v) => { if (Math.abs(v) > big) big = Math.abs(v); });
    const sc = big >= 0.5 ? [1, 'V'] : big >= 5e-4 ? [1e3, 'mV'] : [1e6, 'µV'];
    const A = Math.max(big * sc[0] * 1.08, 1e-9);
    const cv = document.getElementById(cvId || 'plot');
    const pw = Math.max(80, (cv && cv.clientWidth ? cv.clientWidth : 900) - PAD.l - PAD.r), ph = Math.max(80, (cv && cv.clientHeight ? cv.clientHeight : 380) - PAD.t - PAD.b);
    const W = A * pw / ph;                                          // equal volts per pixel both ways: a circle is round
    const M = { kind: 'xy', x: linAxis(-W, W, niceStep(2 * W, 10), sgFmt), y: linAxis(-A, A, niceStep(2 * A, 6), sgFmt), xUnit: 'IN L, ' + sc[1], yUnit: 'IN R, ' + sc[1], series: [], markers: [] };
    M.series.push({ type: 'line', pts: [[-W, 0], [W, 0]], color: '--text-3', width: 1, dash: [3, 4] }, { type: 'line', pts: [[0, -A], [0, A]], color: '--text-3', width: 1, dash: [3, 4] });
    M.series.push({ type: 'line', pts: w.L.map((v, i) => [v * sc[0], w.R[i] * sc[0]]), color: '--trace-l', width: 1.5 });
    M.title = 'X–Y';
    M.hint = 'the right input up vs the left input across, ' + m(w.ms, 1) + ' ms of it · equal scales';
    M.chip = 'A line: in phase · an ellipse: a phase difference (a circle at 90°) · its tilt: the level difference';
    return M;
  }

  // Where the log sweep's time views put each trace's time 0, in words. Each channel's is where its own response
  // arrives (channels[c].irDeviceMs: how far past the analyzer's own delay); L over R's is where the device answers
  // (irDeviceMs: how far after the signal reaches IN R), or where the signal reaches IN R when that wasn't found. A
  // run kept before the zeros were per channel had one zero for both (res.irDeviceMs), or none (the analyzer's own).
  function irZeroWords(res, chans) {
    const C = res.channels || {}, lOverR = (c) => c === 'L' && res.reference === 'Right input';
    const okv = (v) => v !== null && v !== undefined && isFinite(v);
    const ms = (v) => QA.plain(Math.abs(v), 3) + ' ms';
    const after = (v, what) => ms(v) + (v < 0 ? ' before ' : ' after ') + what;
    if (!chans.some((c) => C[c] && C[c].irDeviceMs !== undefined)) {          // a run kept before
      const one = res.irDeviceMs;
      const z = okv(one) ? 'time 0 where the earlier input’s response arrives' + (Math.abs(one) >= 0.01 ? ', ' + after(one, 'the analyzer’s own delay') : '') : 'time 0 at the analyzer’s own delay';
      return chans.some(lOverR) ? (chans.includes('R') ? 'R: ' + z + ' · ' : '') + 'L: L over R, time 0 where the signal reaches IN R' : z;
    }
    const gen = chans.filter((c) => !lOverR(c));
    const parts = [];
    let found = true;
    gen.forEach((c) => { if (okv(C[c].irDeviceMs) && Math.abs(C[c].irDeviceMs) >= 0.01) parts.push(c + ' ' + after(C[c].irDeviceMs, 'the analyzer’s own delay')); });
    if (chans.some(lOverR)) {
      if (!okv(C.L.irDeviceMs)) found = false;
      else if (Math.abs(C.L.irDeviceMs) >= 0.01) parts.push('L over R ' + after(C.L.irDeviceMs, 'the signal reaches IN R'));
    }
    let s = (found ? 'time 0 where ' + (chans.length > 1 ? 'each' : 'the') + ' response arrives'
      : (gen.length ? gen.join(', ') + ': time 0 where the response arrives · ' : '') + 'L over R: time 0 where the signal reaches IN R')
      + (parts.length ? ' (' + parts.join(', ') + ')' : '');
    if (gen.length === 2 && okv(C.L.irZeroMs) && okv(C.R.irZeroMs) && Math.abs(C.L.irZeroMs - C.R.irZeroMs) >= 0.01) {
      const d = C.L.irZeroMs - C.R.irZeroMs;              // their timing against each other, as a figure
      s += ' · ' + (d > 0 ? 'L' : 'R') + '’s arrives ' + ms(d) + ' after ' + (d > 0 ? 'R' : 'L') + '’s';
    }
    if (chans.some(lOverR) && found) s += ' · L: L over R';
    return s;
  }

  // The log sweep's impulse or step response: time from just before 0, scaled to its peak (impulse) or settled value (step)
  function irModel(res, S) {
    const g = res.graph.ir || {}, key = S.view === 'Step' ? 'step' : 'h';
    const chans = ['L', 'R'].filter((c) => g[c]);
    if (!chans.length) return null;
    const d0 = g[chans[0]], n = d0[key].length, tOf = (i) => d0.t0Ms + i * d0.dtMs;
    const span = S.view === 'Step' ? 3 : 1.5;                     // ms shown: the interesting part
    const last = Math.min(n - 1, Math.round((span - d0.t0Ms) / d0.dtMs));
    const vals = [];
    chans.forEach((c) => { for (let i = 0; i <= last; i++) vals.push(g[c][key][i]); });
    const M = { kind: 'ir', x: linAxis(tOf(0), tOf(last), niceStep(tOf(last) - tOf(0), 8)), y: fitAxis(vals, 0.2, { fmt: sgFmt }), xUnit: 'ms', yUnit: S.view === 'Step' ? '× settled' : '× peak', series: [], markers: [] };
    if (S.view === 'Step') M.series.push({ type: 'line', pts: [[tOf(0), 1], [tOf(last), 1]], color: '--text-3', width: 1, dash: [4, 4] });
    chans.slice().reverse().forEach((c) => { if (chOn(c)) M.series.push({ type: 'line', pts: g[c][key].slice(0, last + 1).map((v, i) => [tOf(i), v]), color: chColor(c), width: 1.7 }); });
    M.cursor = (t) => {
      const i = Math.max(0, Math.min(last, Math.round((M.x.inv(t) - d0.t0Ms) / d0.dtMs)));
      const parts = [{ t: m(tOf(i), 3) + ' ms', head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + sg(g[c][key][i], 3), color: chColor(c) }); });
      return { x: tOf(i), parts };
    };
    const C = res.channels;
    M.title = S.view === 'Step' ? 'Step response' : 'Impulse response';
    M.hint = 'from the log sweep · ' + irZeroWords(res, chans);
    M.chip = 'Through a Gaussian roll-off at ' + QA.hzShort(res.irEdgeHz || 0.15 * res.fs) + ' (a flat device: ' + m(res.stepRiseFloorUs, 1) + ' µs rise' + (res.stepOvershootFloorPct >= 0.5 ? ', ' + m(res.stepOvershootFloorPct, 1) + ' % overshoot' : ', no overshoot') + ') · ' + chans.map((c) => c + ' over ' + m(C[c].stepOvershootPct, 1) + ' %').join(', ');
    return M;
  }

  // Harmonics against frequency, from the log sweep: per visible channel THD solid, H2 dashed, H3 dotted, H4 and H5
  // faint; the floor grey.
  function sweepHarmModel(res) {
    const H = res.graph.harm || {};
    const chans = ['L', 'R'].filter((c) => H[c] && H[c].f && H[c].f.length && chOn(c));      // a channel with no point read has no axis to give
    if (!chans.length) return null;
    const f = H[chans[0]].f;
    const vals = [];
    chans.forEach((c) => ['thd', 'h2', 'h3'].forEach((k) => H[c][k].forEach((v) => { if (ok(v)) vals.push(v); })));
    const M = { kind: 'sweepharm', x: logAxis(f[0] / 1.1, f[f.length - 1] * 1.1), y: fitAxis(vals, 30), xUnit: 'Hz', yUnit: 'dB', series: [], markers: [] };
    const c0 = chans[0];
    M.series.push({ type: 'line', pts: f.map((x, i) => [x, H[c0].floor[i]]), color: '--text-3', width: 1, dash: [2, 3] });
    chans.slice().reverse().forEach((c) => {
      [['h5', [1, 3], 0.35, 1], ['h4', [1, 3], 0.5, 1], ['h3', [2, 3], 1, 1.2], ['h2', [5, 4], 1, 1.3]].forEach(([k, dash, alpha, w]) => M.series.push({ type: 'line', pts: f.map((x, i) => [x, H[c][k][i]]), color: chColor(c), width: w, dash, alpha }));
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, H[c].thd[i]]), color: chColor(c), width: 1.9 });
    });
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let i = 0;
      f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[i] / fx))) i = k; });
      const parts = [{ t: QA.hz(f[i]) + ' driven', head: true }];
      chans.forEach((c) => parts.push({ t: c + ' THD ' + (ok(H[c].thd[i]) ? m(H[c].thd[i], 1) : '—') + ' · H2 ' + (ok(H[c].h2[i]) ? m(H[c].h2[i], 1) : '—') + ' · H3 ' + (ok(H[c].h3[i]) ? m(H[c].h3[i], 1) : '—'), color: chColor(c) }));
      return { x: f[i], parts };
    };
    M.title = 'Harmonics vs frequency';
    M.hint = 'dB against the fundamental, from the one log sweep · at the frequency driven';
    M.chip = 'Solid: THD (H2–H5) · dashed H2 · dotted H3 · faint H4, H5 · grey: the floor · a harmonic above the sweep’s top isn’t read';
    return M;
  }

  // The RIAA playback curve at f Hz, as qa403/measure.py's riaa_response gives it: gain in dB (0 dB at 1 kHz) and phase in
  // degrees (the curve's own); `iec` adds the 1976 IEC 7950 µs replay pole
  function riaa(f, iec) {
    const h = (w) => {                                   // (1 + jw 318 µs) / ((1 + jw 3180 µs)(1 + jw 75 µs)), as [re, im]
      const mul = (a, b) => [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]];
      const div = (a, b) => { const d = b[0] * b[0] + b[1] * b[1]; return [(a[0] * b[0] + a[1] * b[1]) / d, (a[1] * b[0] - a[0] * b[1]) / d]; };
      let r = div([1, w * 318e-6], mul([1, w * 3180e-6], [1, w * 75e-6]));
      if (iec) r = mul(r, div([0, w * 7950e-6], [1, w * 7950e-6]));
      return r;
    };
    const a = h(2 * Math.PI * f), r = h(2 * Math.PI * 1000);
    return { gain: 20 * Math.log10(Math.hypot(a[0], a[1]) / Math.hypot(r[0], r[1])), phase: Math.atan2(a[1], a[0]) * 180 / Math.PI };
  }

  // The imported simulations shown, each trace with its colour and, for gain, its offset (its 1 kHz gain when the
  // measurement is shown against 1 kHz). Read against the RIAA curve, the measurement is the response less the curve: the
  // simulation has the same curve taken out of its gain and phase, so a stage that matches it lies on it.
  function refLines(S, res) {
    const out = [];
    const tgt = String((res && res.target) || '');
    const curve = tgt.indexOf('RIAA') === 0, iec = tgt.indexOf('RIAA + IEC') === 0;
    (QA.S.server.references || []).filter((r) => r.shown && r.kind !== 'tran').forEach((r, k) => {
      const d = QA.S.refData && QA.S.refData[r.id];
      if (!d) return;
      d.traces.forEach((t0, j) => {
        let t = t0;
        if (curve) {
          const R = t0.f.map((f) => riaa(f, iec));
          t = Object.assign({}, t0, { gain: t0.gain.map((v, i) => v - R[i].gain), phase: t0.phase ? t0.phase.map((v, i) => ((v - R[i].phase + 180) % 360 + 360) % 360 - 180) : t0.phase });
        }
        const g1 = interp(t.f, t.gain, S.normHz || 1000, true);
        out.push({ t, color: OVC[(k + j + 2) % 4], off: S.norm === '1 kHz' && g1 !== null ? g1 : 0, label: r.name + ' ' + t.name + (t.step ? ' ' + t.step : '') });
      });
    });
    return out;
  }

  // Frequency response: a run's reference and the views its stimulus offers are the run's, as its figures give them
  // (an older record without them: today's settings)
  const frRef = (res, S) => (res && res.reference !== undefined ? res.reference === 'Right input' && !res.referenceMissing : S.ref === 'Right input' && !(res && res.referenceMissing));
  const frCoh = (res, S) => (res && res.graph ? ['L', 'R'].some((c) => res.graph[c] && res.graph[c].coh) : S.method === 'Noise' || (S.method === 'Chirp' && S.sweeps > 1));
  function frModel(res, S, ovs, page) {
    const g = res.graph;
    const coh = S.view === 'Coherence';
    const rel = frRef(res, S) && !!g.rel && !coh;          // coherence is each input's own, against the noise
    const key = { Gain: 'gain', Phase: 'phase', 'Group delay': 'gd', 'Phase delay': 'pd', Coherence: 'coh' }[S.view];
    const played = playedOf(res);
    const lines = rel ? [{ c: 'L', d: g.rel, label: 'L/R' }] : ['L', 'R'].filter((c) => played.indexOf(c) >= 0 && g[c] && g[c].f.length).map((c) => ({ c, d: g[c], label: c }));
    let flo = Infinity, fhi = 0;
    lines.forEach((l) => { flo = Math.min(flo, l.d.f[0]); fhi = Math.max(fhi, l.d.f[l.d.f.length - 1]); });
    if (!isFinite(flo)) { flo = 10; fhi = 24000; }
    if (fhi <= flo) { flo /= 2; fhi *= 2; }
    const vals = [];
    lines.forEach((l) => l.d.f.forEach((f, i) => { if (f >= 20 && f <= 20000) vals.push(l.d[key][i]); }));
    if (!vals.length) lines.forEach((l) => l.d[key].forEach((v) => vals.push(v)));
    const refs = refLines(S, res);                  // simulations count in the axis too, inside the sweep's span
    if (key === 'gain' || key === 'phase') refs.forEach((rl) => rl.t.f.forEach((f, i) => { if (f >= Math.max(20, flo) && f <= Math.min(20000, fhi)) vals.push(key === 'gain' ? rl.t.gain[i] - rl.off : rl.t.phase[i]); }));
    const lim = limitValue('fr');
    const showLim = S.view === 'Gain' && S.norm === '1 kHz' && !rel && limitsShown() && ok(lim);
    const curveView = S.view === 'Gain' && S.norm === '1 kHz' && !rel && limitsShown() && !coh;       // the graph a limit curve is drawn on, and by hand
    const curve = curveView ? QA.curveNow('fr') : null;
    const curveInc = curveView ? curveLevels(curve, Math.max(20, flo), Math.min(20000, fhi), [1, 2]) : [];
    let y;
    if (coh) y = linAxis(0, 1.05, 0.2);
    else if (S.view === 'Phase' && S.delay === 'Included' && !rel) y = linAxis(-180, 180, 45, degFmt);
    else if (S.view === 'Phase') y = fitAxis(vals, rel ? 0.1 : 1, { fmt: degFmt });
    else if (S.view === 'Group delay' || S.view === 'Phase delay') y = fitAxis(vals, 20, {});
    else y = fitAxis(vals, rel ? 0.02 : 0.1, { fmt: sgFmt, include: (showLim ? [lim * 1.1, -lim * 1.1] : []).concat(curveInc) });
    const M = { kind: coh ? 'coherence' : 'fr', x: logAxis(flo, fhi), y, xUnit: 'Hz', yUnit: coh ? 'γ²' : S.view === 'Phase' ? 'degrees' : S.view === 'Group delay' || S.view === 'Phase delay' ? 'µs' : 'dB', series: [], markers: [] };
    const stepped = res.method === 'Stepped';
    ovs.forEach((o, k) => {
      const og = o.res.graph;
      const d = rel ? og && og.rel : og && og.L;
      if (d && d[key] && (rel || chOn('L'))) M.series.push({ type: 'line', pts: d.f.map((f, i) => [f, d[key][i]]), color: OVC[k % 4], width: 1.2, dash: OVD[k % 4] });
      if (!rel && og && og.R && og.R[key] && chOn('R')) M.series.push({ type: 'line', pts: og.R.f.map((f, i) => [f, og.R[key][i]]), color: OVC[k % 4], width: 1, dash: OVD[k % 4], alpha: 0.5 });
    });
    lines.slice().reverse().forEach((l) => { if (chOn(l.c) || rel) M.series.push({ type: 'line', pts: l.d.f.map((f, i) => [f, l.d[key][i]]), color: chColor(l.c), width: 1.8, dots: stepped }); });
    // LTspice simulations, dashed: gain against 1 kHz when the measurement is, so the shapes compare
    if (key === 'gain' || key === 'phase') {
      refs.forEach((rl) => M.series.push({ type: 'line', pts: rl.t.f.map((f, i) => [f, key === 'gain' ? rl.t.gain[i] - rl.off : rl.t.phase[i]]), color: rl.color, width: 1.4, dash: [7, 4] }));
    }
    if (S.view === 'Gain' && !rel) {
      // The -3 dB corners, dashed, per channel (a corner beyond the sweep isn't drawn)
      ['L', 'R'].forEach((c) => {
        const K = res.channels && res.channels[c] && res.channels[c].corners;
        if (!K || !chOn(c) || !res.channels[c].playing) return;
        ['lo3', 'hi3'].forEach((k) => { const x = K[k]; if (x && !x.beyond && x.hz > flo && x.hz < fhi) M.series.push({ type: 'line', pts: [[x.hz, y.lo], [x.hz, y.hi]], color: chColor(c), width: 1, dash: [3, 4] }); });
      });
    }
    M.curveView = curveView;
    M.curveInc = curveInc;
    if (curve) [1, 2].forEach((side) => { const pts = curve.points.filter((p) => p[side] !== null && p[0] >= flo && p[0] <= fhi).map((p) => [p[0], p[side]]); if (pts.length > 1) M.series.push({ type: 'line', pts, color: '--danger', width: 1.2, dash: [2, 3] }); });
    if (showLim) {
      M.series.push({ type: 'line', pts: [[Math.max(20, flo), lim], [Math.min(20000, fhi), lim]], color: '--danger', width: 1.2, dash: [6, 4] });
      M.series.push({ type: 'line', pts: [[Math.max(20, flo), -lim], [Math.min(20000, fhi), -lim]], color: '--danger', width: 1.2, dash: [6, 4] });
      M.limit = { page: 'fr', x: Math.min(20000, fhi), y: lim, sym: true, text: '±' + String(+(+lim).toPrecision(3)) + ' dB' };     // (as its card's chip says it: 0.1)
    }
    const fmtV = (v) => (coh ? m(v, 3) : S.view === 'Phase' ? sg(v, 2) + '°' : S.view === 'Group delay' || S.view === 'Phase delay' ? m(v, 1) + ' µs' : sg(v, 3) + ' dB');
    M.cursor = (t) => {
      const f = M.x.inv(t);
      const parts = [{ t: QA.hz(f), head: true }];
      lines.forEach((l) => { const v = interp(l.d.f, l.d[key], f, true); if (v !== null && (chOn(l.c) || rel)) parts.push({ t: l.label + ' ' + fmtV(v), color: chColor(l.c) }); });
      // each overlay channel drawn, named with its channel (the right-input reference: one series, L/R)
      ovs.forEach((o, k) => {
        const og = o.res.graph || {};
        (rel ? [['L/R', og.rel]] : [['L', chOn('L') && og.L], ['R', chOn('R') && og.R]]).forEach(([lbl, d]) => {
          if (!d || !d[key]) return;
          const v = interp(d.f, d[key], f, true);
          if (v !== null) parts.push({ t: o.id + ' ' + lbl + ' ' + fmtV(v), color: OVC[k % 4] });
        });
      });
      if (key === 'gain' || key === 'phase') refs.forEach((rl) => { const v = interp(rl.t.f, key === 'gain' ? rl.t.gain : rl.t.phase, f, true); if (v !== null) parts.push({ t: rl.label + ' ' + fmtV(key === 'gain' ? v - rl.off : v), color: rl.color }); });
      return parts.length > 1 ? { x: f, parts } : null;
    };
    M.title = S.view;
    M.hint = coh ? (res.method === 'Noise' ? 'γ², 0 to 1: how much of the output the noise explains' : 'γ², 0 to 1: how alike the ' + (res.sweeps || '') + ' sweeps read · ' + m(1 / (res.sweeps || 1), 2) + ' is pure noise') + ' · log frequency' : S.view === 'Phase' ? 'degrees, analyzer delay ' + (S.delay === 'Included' && !rel ? 'included' : 'removed') + ' · log frequency'
      : S.view === 'Phase delay' ? 'microseconds, −phase over frequency: how late each frequency’s own cycle arrives' + (S.delay === 'Included' && !rel ? ', analyzer delay included' : '') + ' · log frequency'
      : S.view === 'Group delay' ? 'microseconds, from the phase slope' + (S.delay === 'Included' && !rel ? ', analyzer delay included' : '') + ' · log frequency'
        : (rel ? 'dB, left over right' : S.norm === '1 kHz' ? 'dB relative to ' + QA.hzShort(res.refHz || 1000) : 'dB against the generator') + ' · log frequency';
    // a stepped sweep: the tones drawn, and where fewer than were played, how many and why (a tone that clipped the
    // input is no point of the curve: when the first one did, nothing is drawn)
    const drawn = Math.max(g.L ? g.L.f.length : 0, g.R ? g.R.f.length : 0), tonesPlayed = res.tonesPlayed, clipped = res.tonesClipped || 0;
    const tones = (n) => n + (n === 1 ? ' tone' : ' tones');
    const stepWords = tonesPlayed !== null && tonesPlayed !== undefined && drawn < tonesPlayed
      ? (drawn ? drawn + ' of ' : 'none of ') + tones(tonesPlayed) + ' drawn' + (clipped ? ' (' + (clipped === tonesPlayed ? (tonesPlayed === 1 ? 'it' : 'each') : clipped) + ' clipped the input)' : '') + (drawn ? ', dots at each' : '')
      : tones(drawn) + ', dots at each';
    M.chip = (stepped ? 'Stepped: ' + stepWords : res.method === 'Noise' ? (res.noise || '') + ' noise ' + QA.hzShort(flo) + ' – ' + QA.hzShort(fhi) + ', ' + QA.kpts(res.nfft || 0) + ' blocks' + frAveraging(res) + ' · ' + (res.smoothing === 'None' ? 'no smoothing' : '1/' + res.smoothing + '-octave smoothing') : 'Log sweep ' + QA.hzShort(flo) + ' – ' + QA.hzShort(fhi) + (res.sweeps > 1 ? ', ' + res.sweeps + ' averaged' : '') + ' · ' + (res.smoothing === 'None' ? 'no smoothing' : '1/' + res.smoothing + '-octave smoothing'))
      + ' at ' + m(res.level, 1) + ' dBV' + (rel ? ' · right input as reference' : '')
      + (res.corrected && res.corrected.cal ? ' · less the calibration from ' + res.corrected.cal.runId : '') + (res.corrected && res.corrected.curve ? ' · less the curve ' + res.corrected.curve + (res.corrected.curveOn === 'IN L' || res.corrected.curveOn === 'IN R' ? ' on ' + res.corrected.curveOn : '') : '')
      // (a condition the run on show was measured under that this version no longer has: the server's words)
      + ((QA.S.results[page] && QA.S.results[page].results === res && QA.S.results[page].measuredUnder) || []).map((w) => ' · ' + w).join('');
    return M;
  }

  // The noise method's blocks' overlap and the averages in effect [design F4/F5 5], the first channel's that has them
  // (both channels take the same blocks): ', overlap 50 %: 9.52 averages in effect, of 18 blocks'
  const frAveraging = (res) => {
    const x = ['L', 'R'].map((c) => res.channels && res.channels[c]).find((y) => y && ok(y.effectiveAverages));
    return x ? ', overlap ' + QA.averagingText(x.overlapPct, x.effectiveAverages, x.averages, x.overlapRangePct) : '';
  };

  // -- loop gain: Bode with the margins marked, Nyquist and Nichols ---------------------------------------------------------
  // res.loop[c].label is 'L over R' when the right input is the reference (one series, drawn in L's colour)
  const loopRel = (res, c) => !!(res.loop && res.loop[c] && res.loop[c].label !== c);
  const loopVis = (res, c) => loopRel(res, c) || chOn(c);
  const loopName = (res, c) => (res.loop && res.loop[c] ? res.loop[c].label : c);
  // Why a figure of a loop isn't given, in the words of its cards (app/words.py, loop_withheld and loop_near; tests/test_loop_words_window.py
  // holds the two alike): `s` one side of the band (hf, lf) or the closest approach, `pm` for its phase margin alone too. '' where nothing says so
  const LOOP_SIDES = [['hf', 'above the band', '−180°'], ['lf', 'below the band', '+180°']];
  const POSITIVE = 'positive feedback at peak gain: check Loop inversion', HOW_FAR = 'how far isn’t resolved';
  const loopNear = (step, why) => { const f = Math.sqrt(step[0] * step[1]); return (why || 'the phase isn’t resolved') + ' near ' + (f >= 1000 ? QA.sig(f / 1000, 3) + ' kHz' : QA.sig(f, 3) + ' Hz'); };
  const loopUntold = (x) => !!(x && x.inversionUnclear) && !ok(x.inverted);      // (a run saved by an earlier version was read one way all the same)
  const loopWhy = (x, s, pm) => (loopUntold(x) ? (x.inversionFrom === 'hookup' ? 'phase doesn’t fit an injection: check the hookup, or set Loop inversion' : 'inversion unknown: set Loop inversion')
    : !s ? '' : s.unresolved ? loopNear(s.unresolved) : pm && s.pmUnresolved ? loopNear(s.pmUnresolved, 'too few points')
      : s.delayTurnsMs ? '360° turns unknown with a ' + QA.sig(s.delayTurnsMs, 2) + ' ms delay: start the sweep lower' : s.positiveFeedback ? POSITIVE
        : s.turnUnclear ? '360° turns unknown at the largest gain: start the sweep lower' : s.wrongWay ? 'inversion looks wrong: check Loop inversion' : '');
  // the gain margin's own cause, where the side has none for both (loop_gm_withheld)
  const gmWhy = (x, s, limit) => (!s || loopWhy(x, s) || ok(s.gm) ? '' : s.gmUnresolved ? loopNear(s.gmUnresolved) : s.gmBelow ? 'reaches ' + limit + ' below the sweep: start sweep lower'
    : s.gmBeyond ? 'gain above 0 dB at ' + limit + ': sweep wider' : '');
  const nought = (text) => /^−?0(\.0*)?$/.test(text);
  // a margin's figure; one under nought never written as nought, which would read as none
  const marginFig = (v, dp) => { let d = dp; while (v < 0 && d < 2 && nought(m(v, d))) d += 1; return m(v, d); };
  // how far the gain may fall, or must, never written as nought
  const changeFig = (v) => { const a = Math.abs(v), t = nought(m(a, 1)) ? m(a, 2) : m(a, 1); return nought(t) ? 'under 0.01' : t; };
  const loopNegative = (s) => !!s && ((ok(s.pm) && s.pm < 0) || (ok(s.gm) && s.gm < 0) || !!s.gmBelow);
  // that the loop oscillates if its gain falls, by how much or that this isn't known: [the figure, the words after 'it'], one or both
  const loopFalls = (x) => {
    const sides = LOOP_SIDES.map(([k]) => x[k] || {}), falls = sides.map((s) => s.gmFall).filter(ok), open = sides.filter((s) => s.conditional && !ok(s.gmFall));
    return (falls.length ? [['oscillates', ' if its gain falls by ' + changeFig(Math.min(...falls)) + ' dB']] : [])
      .concat(open.map((s) => ['may oscillate', ' if its gain falls: ' + (s.gmUnresolved ? loopNear(s.gmUnresolved, HOW_FAR) : HOW_FAR)]));
  };
  // every cause for which a margin of this loop isn't given, each once
  const loopCauses = (x) => LOOP_SIDES.map(([k]) => loopWhy(x, x[k], true)).concat(LOOP_SIDES.map(([k, , limit]) => gmWhy(x, x[k], limit))).filter((w, i, all) => w && all.indexOf(w) === i);
  const notGiven = (why) => 'not given (' + why + ')';
  const pmText = (x, s) => {
    const why = loopWhy(x, s, true);
    if (why) return notGiven(why);
    if (s && ok(s.pm)) return marginFig(s.pm, 0) + '°' + (s.crossings > 1 ? ' (smallest of ' + s.crossings + ' crossovers)' : '');
    if (s && ok(s.pmAtMost)) {                           // (loop_at_most: rounded up, never less than it may be; at 179.5° and over it says nothing)
      const whole = Math.ceil(s.pmAtMost - 1e-9);
      return s.pmAtMost >= 179.5 ? 'beyond the sweep (it ends above 0 dB): sweep wider' : '≤ ' + (whole < 180 ? whole : (Math.ceil(s.pmAtMost * 10 - 1e-9) / 10).toFixed(1)) + '° (sweep ends above 0 dB)';
    }
    return s && ok(s.endDb) && s.endDb < 0 ? 'no crossover (gain under 0 dB)' : 'beyond the sweep';
  };
  // the same said of both sides of the band once; '' for a side with nothing to say
  const bothSides = (what, hf, lf) => (hf && hf === lf ? [what + 's ' + hf] : [hf ? what + ' above the band ' + hf + (lf ? ', below the band ' + lf : '') : lf ? what + ' below the band ' + lf : '']).filter(Boolean);
  // One loop's margins in a line: a cause where a figure isn't given, that it would oscillate, and how far its gain may fall
  const loopSaid = (x) => {
    const sides = [x.hf || {}, x.lf || {}], out = [], closest = x.closest || {}, why = loopWhy(x), near = loopWhy(x, closest);
    if (!x.above) out.push('never above 0 dB');
    if (why) out.push(why);
    else {
      const pm = sides.map((s) => pmText(x, s)), withheld = sides.map((s) => !!loopWhy(x, s, true));
      if (!x.above) out.push(...bothSides('phase margin', ...pm.map((t, i) => withheld[i] && t)));
      else out.push(...(withheld[0] && withheld[1] ? bothSides('phase margin', ...pm) : ['phase margin above the band ' + pm[0] + ', below the band ' + pm[1]]));
      const bad = sides.filter(loopNegative);
      if (bad.length) out.push('the loop would oscillate' + (bad.every((s) => ok(s.gm) && s.gm < 0) ? ': its gain must fall by ' + changeFig(Math.min(...bad.map((s) => s.gm))) + ' dB' : ''));
      loopFalls(x).forEach(([verb, rest]) => out.push('it ' + (bad.length ? (verb === 'oscillates' ? 'also oscillates' : 'may also oscillate') : verb) + rest));
      out.push(...bothSides('gain margin', ...LOOP_SIDES.map(([k, , limit]) => { const w = gmWhy(x, x[k], limit); return w && notGiven(w); })));
      if (x.positiveFeedback && !out.some((t) => t.indexOf(POSITIVE) >= 0)) out.push(POSITIVE);
    }
    if (ok(closest.dist)) out.push(('closest to −1: ' + m(closest.dist, 2)).replace(': ', ':\u00a0'));
    else if (near && !out.some((t) => t.indexOf(near) >= 0)) out.push('closest to −1 ' + notGiven(near));
    return out.join(' · ');
  };
  const loopChip = (res) => Object.keys(res.loop || {}).map((c) => loopName(res, c) + ': ' + loopSaid(res.loop[c])).join(' · ');
  // What was done with the loop's inversion, for a graph that shows its phase: taken out of all, of some, of none, or not known
  const loopTurned = (res, keys) => {
    const L = res.loop || {}, taken = keys.filter((c) => L[c] && L[c].inverted === true), untold = keys.filter((c) => loopUntold(L[c])), of = (cs) => (cs.length === keys.length ? '' : ' of ' + cs.map((c) => loopName(res, c)).join(' and '));
    return (taken.length ? ', the loop’s inversion taken out' + of(taken) : '') + (!untold.length ? '' : untold.length === keys.length ? ', as measured, inversion unknown' : ', ' + untold.map((c) => loopName(res, c)).join(' and ') + ' as measured, inversion unknown');
  };

  // The odd half turn that the loop's phase passes at `hz`: the one its own graph is at there, as a pass may lie at +180° above the band. A
  // marker is placed at it and its card names it
  const loopHalf = (d, hz, k) => { const p = d ? interp(d.f, d.phase, hz, true) : null; return p === null ? (k === 'hf' ? -180 : 180) : 360 * Math.round((p - 180) / 360) + 180; };
  // The gain at which a phase margin's marker stands: 0 dB, or the graph's own where the gain only comes near 0 dB (engine.LOOP_CHATTER_DB) without
  // crossing it there
  const loopCrossDb = (d, hz) => { const g = interp(d.f, d.gain, hz, true); return g !== null && Math.abs(g) > 0.02 && Math.abs(g) <= 0.11 ? g : 0; };

  // The crossovers (phase margin) and phase crossings (gain margin) on each side of the band, and the closest approach
  // to -1, placed for the view: Gain and Phase against frequency, Nyquist in the complex plane, Nichols dB against degrees.
  function loopMarkers(res, M, view) {
    const L = res.loop || {}, G = res.graph.loop || {};
    Object.keys(L).forEach((c) => {
      if (!loopVis(res, c) || !G[c]) return;
      const lm = L[c], d = G[c];
      const at = (deg, db, hz) => (view === 'Nyquist' ? [Math.pow(10, db / 20) * Math.cos(deg * Math.PI / 180), Math.pow(10, db / 20) * Math.sin(deg * Math.PI / 180)]
        : view === 'Nichols' ? [deg, db] : view === 'Phase' ? [hz, deg] : [hz, db]);
      const put = (id, p, name, prio) => M.markers.push({ id: 'loop:' + c + ':' + id, x: p[0], y: p[1], name, prio });
      ['hf', 'lf'].forEach((k) => {
        const s = lm[k], prio = k === 'hf' ? 3 : 2;
        if (!s || loopUntold(lm)) return;
        // (a margin under nought before every other: a marker placed first is never left out for one beside it)
        if (ok(s.crossHz) && ok(s.pm)) put('pm' + k, at(s.crossPhase, loopCrossDb(d, s.crossHz), s.crossHz), 'PM ' + marginFig(s.pm, 0) + '°', prio + (s.pm < 0 ? 4 : 0));
        if (ok(s.gmHz) && ok(s.gm) && !s.gmBelow) put('gm' + k, at(loopHalf(d, s.gmHz, k), -s.gm, s.gmHz), 'GM ' + marginFig(s.gm, 1) + ' dB', prio + (s.gm < 0 ? 4 : 0));
        if (ok(s.gmFallHz) && ok(s.gmFall)) put('gf' + k, at(loopHalf(d, s.gmFallHz, k), s.gmFall, s.gmFallHz), 'Max drop ' + changeFig(s.gmFall) + ' dB', prio);
      });
      const cl = lm.closest;
      if (cl && ok(cl.hz) && ok(cl.dist) && (view === 'Nyquist' || view === 'Nichols')) {
        const deg = interp(d.f, d.phase, cl.hz, true), db = interp(d.f, d.gain, cl.hz, true);
        if (ok(deg) && ok(db)) put('closest', at(deg, db, cl.hz), 'Closest', 1);      // (off the curve's ends there is no place for it)
      }
    });
  }
  // What a click on one of them says: its title, frequency, figure and what it means
  function loopMarkerWords(res, id) {
    const parts = id.split(':'), c = parts[1], kind = parts[2], lm = (res.loop || {})[c];
    if (!lm) return null;
    const G = ((res.graph || {}).loop || {})[c], bad = LOOP_SIDES.filter(([k]) => loopNegative(lm[k])), causes = loopCauses(lm), falls = loopFalls(lm);
    const row = (t) => [{ c, t: lm.label + ' · ' + t }];
    const alone = (what, why) => 'This ' + what + ' alone doesn’t show that the loop is stable (' + why.join('; ') + ').';
    const half = (hz, k) => sg(loopHalf(G, hz, k), 0) + '°';
    if (kind === 'closest') {
      const db = lm.closest.peakingDb, far = db < 0, doubts = causes.concat(falls.map(([verb, rest]) => 'it ' + verb + rest));
      return { title: 'Modulus margin', sub: QA.hz(lm.closest.hz), rows: row(m(lm.closest.dist, 3) + ' from −1 · ' + sg(db, 1) + ' dB'),
        note: 'The nearest the loop gain comes to −1. Feedback divides by |1 + T|, so at this frequency the feedback ' + (far ? 'lowers' : 'raises') + ' the loop’s own noise and distortion by ' + m(Math.abs(db), 1) + ' dB'
          + (far ? '' : ', and a square wave rings at about this frequency') + '. ' + (bad.length ? 'This loop would oscillate at any distance from −1.' : doubts.length ? alone('distance', doubts) : 'Over 0.7 away is comfortable; under 0.4 is close.') };
    }
    const k = kind.slice(2), s = lm[k] || {}, word = k === 'hf' ? 'above' : 'below';
    // what a margin with room says of the loop: comfortable only where no margin of the loop is under nought and none is withheld, and never
    // without the fall that a conditionally stable loop doesn't take
    const verdict = (what, fig, fine) => {
      if (bad.length) return 'This side’s ' + what + ' is ' + fig + ', but the loop would oscillate: see the ' + (ok(lm[bad[0][0]].pm) && lm[bad[0][0]].pm < 0 ? 'phase' : 'gain') + ' margin ' + bad[0][1] + '.';
      return (causes.length ? alone('margin', causes) : fine) + falls.map(([verb, rest]) => ' This loop ' + (verb === 'oscillates' ? 'also oscillates' : verb) + rest + '.').join('');
    };
    const positive = lm.positiveFeedback ? ' The feedback is positive at the largest loop gain: check Loop inversion.' : '';
    if (kind.indexOf('pm') === 0) {
      return { title: 'Phase margin, ' + word + ' the band', sub: QA.hz(s.crossHz),
        rows: row(marginFig(s.pm, 1) + '° · loop phase ' + sg(s.crossPhase, 1) + '°' + (s.crossings > 1 ? ' · the smallest of ' + s.crossings + ' crossovers' : '')),
        note: s.pm < 0 ? 'The loop would oscillate: at this crossover its phase is past ±180°.' + positive
          : 'How far the loop’s phase is from ±180°, where feedback turns positive, at the point where the loop gain crosses 0 dB ' + word + ' the band. '
            + verdict('phase margin', marginFig(s.pm, 1) + '°', '45° or more is comfortable; under 30° a square wave rings ' + (k === 'hf' ? 'near this frequency' : 'slowly: motorboating') + '; at 0° it oscillates.') };
    }
    if (kind.indexOf('gf') === 0) {
      // (stable now: only where each side has its margin, or stays under 0 dB, and none is under nought)
      const stable = !bad.length && !causes.length && LOOP_SIDES.every(([q]) => { const y = lm[q] || {}; return ok(y.pm) || (ok(y.endDb) && y.endDb < 0); });
      return { title: 'Maximum gain drop', sub: QA.hz(s.gmFallHz), rows: row(changeFig(s.gmFall) + ' dB'),
        note: (k === 'hf' ? 'Above' : 'Below') + ' the band, the loop’s phase goes past ' + half(s.gmFallHz, k) + ' and comes back while its gain is above 0 dB. '
          + (stable ? 'The loop is stable now, but would oscillate if its gain fell by this much.' : 'The loop would ' + (bad.length ? 'also ' : '') + 'oscillate if its gain fell by this much.') };
    }
    return { title: 'Gain margin, ' + word + ' the band', sub: QA.hz(s.gmHz), rows: row(marginFig(s.gm, 1) + ' dB'),
      note: s.gm < 0 ? 'The loop’s phase reaches ' + half(s.gmHz, k) + ' while its gain is still above 0 dB, so the loop would oscillate. Its gain must fall by at least this much.' + positive
        : 'Where the loop’s phase reaches ' + half(s.gmHz, k) + ', how far its gain is under 1. ' + verdict('gain margin', marginFig(s.gm, 1) + ' dB', '6 dB or more is the usual aim: anything that adds that much loop gain there ('
          + (k === 'hf' ? 'a capacitive load, fresher valves, a larger feedback resistor' : 'a smaller coupling capacitor, a different load') + ') makes it oscillate.') };
  }

  function loopBodeModel(res, S) {
    const G = res.graph.loop || {}, keys = Object.keys(G).filter((c) => loopVis(res, c));
    if (!keys.length) return null;
    const gainView = S.view === 'Gain', key = gainView ? 'gain' : 'phase';
    let flo = Infinity, fhi = 0, lo = Infinity, hi = -Infinity;
    keys.forEach((c) => {
      const d = G[c];
      flo = Math.min(flo, d.f[0]); fhi = Math.max(fhi, d.f[d.f.length - 1]);
      d[key].forEach((v) => { if (ok(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } });
    });
    let y;
    if (gainView) y = fitAxis([lo, hi, 0], 10, { fmt: sgFmt });
    else {
      lo = Math.min(lo, -180); hi = Math.max(hi, 180);
      const st = hi - lo > 540 ? 180 : 90;
      y = linAxis(Math.floor(lo / st) * st, Math.ceil(hi / st) * st, st, degFmt);
    }
    const M = { kind: 'loop', x: logAxis(flo, fhi), y, xUnit: 'Hz', yUnit: gainView ? 'dB' : 'degrees', series: [], markers: [] };
    (gainView ? [0] : [-180, 180]).forEach((v) => { if (v >= y.lo && v <= y.hi) M.series.push({ type: 'line', pts: [[flo, v], [fhi, v]], color: '--danger', width: 1, dash: [5, 4], alpha: 0.7 }); });
    keys.slice().reverse().forEach((c) => M.series.push({ type: 'line', pts: G[c].f.map((f, i) => [f, G[c][key][i]]), color: chColor(c), width: 1.8, dots: res.method === 'Stepped' }));
    loopMarkers(res, M, S.view);
    M.cursor = (t) => {
      const f = M.x.inv(t);
      const parts = [{ t: QA.hz(f), head: true }];
      keys.forEach((c) => {
        const g = interp(G[c].f, G[c].gain, f, true), p = interp(G[c].f, G[c].phase, f, true);
        if (g !== null) parts.push({ t: loopName(res, c) + ' ' + sg(g, 2) + ' dB · ' + sg(p, 1) + '°', color: chColor(c) });
      });
      return parts.length > 1 ? { x: f, parts } : null;
    };
    M.title = 'Loop gain, ' + (gainView ? 'magnitude' : 'phase');
    M.hint = (gainView ? 'dB · above 0 the loop amplifies what goes round it' : 'degrees' + loopTurned(res, keys) + ' · at ±180° feedback turns positive') + ' · log frequency';
    M.chip = loopChip(res);
    return M;
  }

  function loopPlaneModel(res, S) {
    const isLoop = !!res.graph.loop;          // (the run's own: it read the loop gain where it kept it, whatever today's setting) else the device's own response
    const G = (isLoop ? res.graph.loop : res.graph.plane) || {}, keys = Object.keys(G).filter((c) => (isLoop ? loopVis(res, c) : G[c].label !== c || chOn(c)));
    if (!keys.length) return null;
    const nyq = S.view === 'Nyquist';
    const pts = {};
    keys.forEach((c) => {
      const d = G[c];
      pts[c] = d.f.map((f, i) => {
        const a = Math.pow(10, d.gain[i] / 20), p = d.phase[i] * Math.PI / 180;
        return nyq ? [a * Math.cos(p), a * Math.sin(p)] : [d.phase[i], d.gain[i]];
      });
    });
    let x, y;
    const M = { kind: nyq ? 'nyquist' : 'nichols', series: [], markers: [] };
    if (nyq) {
      // equal scales across and up, so the unit circle is round: close in around -1 (+/-1.5 to 2 up the side); the
      // band itself, far out to the right, runs off the edge
      let big = 0;
      keys.forEach((c) => pts[c].forEach((p) => { big = Math.max(big, Math.hypot(p[0], p[1])); }));
      const Rr = isLoop ? Math.min(2, Math.max(1.5, big * 1.05)) : Math.max(1.2, big * 1.1);
      const cv = document.getElementById('plot');
      const pw = Math.max(80, (cv && cv.clientWidth ? cv.clientWidth : 900) - PAD.l - PAD.r), ph = Math.max(80, (cv && cv.clientHeight ? cv.clientHeight : 420) - PAD.t - PAD.b);
      const W = Rr * pw / ph;
      x = linAxis(-W, W, niceStep(2 * W, 8), sgFmt);
      y = linAxis(-Rr, Rr, niceStep(2 * Rr, 6), sgFmt);
      const circle = [];
      for (let k = 0; k <= 180; k++) circle.push([Math.cos(k * Math.PI / 90), Math.sin(k * Math.PI / 90)]);
      M.series.push({ type: 'line', pts: circle, color: '--text-3', width: 1, dash: [4, 4] });
      if (isLoop) M.series.push({ type: 'line', pts: [[-1.12, 0], [-0.88, 0]], color: '--danger', width: 2 }, { type: 'line', pts: [[-1, -0.12], [-1, 0.12]], color: '--danger', width: 2 });
    } else {
      let plo = -200, phi = 200, glo = Infinity, ghi = -Infinity;
      keys.forEach((c) => pts[c].forEach((p) => { plo = Math.min(plo, p[0]); phi = Math.max(phi, p[0]); glo = Math.min(glo, p[1]); ghi = Math.max(ghi, p[1]); }));
      plo = Math.max(plo, -540); phi = Math.min(phi, 540);
      const st = phi - plo > 540 ? 90 : 45;
      x = linAxis(Math.floor(plo / st) * st - st / 2, Math.ceil(phi / st) * st + st / 2, st, degFmt);   // no tick at the edges
      if (!isLoop) { const ps = []; keys.forEach((c) => pts[c].forEach((p) => ps.push(p[0]))); x = fitAxis(ps, 30, { fmt: degFmt, n: 8 }); }
      y = fitAxis([Math.max(glo, -40), ghi, 0], 20, { fmt: sgFmt });
      M.series.push({ type: 'line', pts: [[x.lo, 0], [x.hi, 0]], color: '--text-3', width: 1, dash: [4, 4] });
      if (isLoop) [-180, 180].forEach((v) => {
        M.series.push({ type: 'line', pts: [[v - 12, 0], [v + 12, 0]], color: '--danger', width: 2 }, { type: 'line', pts: [[v, -2], [v, 2]], color: '--danger', width: 2 });
      });
    }
    M.x = x; M.y = y;
    M.xUnit = nyq ? 'real' : 'degrees'; M.yUnit = nyq ? 'imaginary' : 'dB';
    keys.slice().reverse().forEach((c) => M.series.push({ type: 'line', pts: pts[c], color: chColor(c), width: 1.8 }));
    if (isLoop) loopMarkers(res, M, S.view);
    M.title = nyq ? 'Nyquist' : 'Nichols';
    M.hint = !isLoop ? (nyq ? 'the response in the complex plane: gain as the distance from the centre, phase as the angle · dashed: a gain of 1' : 'gain in dB vs phase, unwrapped, the analyzer’s delay removed')
      : nyq ? 'the loop gain in the complex plane · it oscillates if it encircles −1 (the red cross) · dashed: |T| = 1'
        : 'loop gain in dB vs its phase · it oscillates through the red crosses, ±180° at 0 dB';
    if (isLoop && keys.some((c) => loopUntold((res.loop || {})[c]))) M.hint += ' · ' + loopTurned(res, keys).slice(2);
    M.chip = isLoop ? loopChip(res) : 'The device’s own response, against the generator' + (keys.some((c) => G[c].label !== c) ? ' (left over right)' : '') + ' · turn on Loop gain to read it as a feedback loop’s';
    return M;
  }

  const lvlOf = (r, c, k) => (r[c][k] === null || r[c][k] === undefined || r[c].fundamental === null || r[c].fundamental === undefined ? null : r[c].fundamental + r[c][k]);
  const STEP_SHOW_ABS = { key: (r, c) => lvlOf(r, c, 'thdn'), dash: (r, c) => lvlOf(r, c, 'thd'), unit: 'dBV', min: 20, title: 'THD+N and THD as levels', hint: 'dBV at the inputs',
    chip: 'Solid: THD+N · dashed: THD, as levels · grey dots: the noise floor, generator off. A flat line is noise; one that rises with the level is distortion.',
    more: [{ key: (r, c) => (r[c].floorLevel === undefined ? null : r[c].floorLevel), dash: [1, 3], width: 1.2, alpha: 0.8, grey: true }] };
  const STEP_SHOW = {
    'THD+N': { key: (r, c) => r[c].thdn, dash: (r, c) => r[c].thd, unit: 'dB', min: 20, title: 'THD+N and THD', hint: 'dB relative to the tone', chip: 'Solid: THD+N · dashed: THD · grey dots: the noise floor, generator off',
      more: [{ key: (r, c) => (r[c].floor === undefined ? null : r[c].floor), dash: [1, 3], width: 1.2, alpha: 0.8, grey: true }] },
    Level: { key: (r, c) => r[c].level, unit: 'dBV', min: 0.05, title: 'Level', hint: 'dBV at the input' },
    // the tone alone (read selectively: it holds down into the noise, where the RMS in the band would flatten), against a slope-1 line
    // through the gain a linear device would have, taken where the sweep is cleanest (results.channels[c].gainRef)
    'Output level': { key: (r, c) => (r[c].fundamental === undefined ? r[c].level : r[c].fundamental), unit: 'dBV out', min: 10, title: 'DUT output level', hint: 'the tone alone, dBV at the inputs, vs dBV at the device', chip: 'Dashed: slope 1 through the gain where the sweep is cleanest. A device that compresses bends below it near the top; one that clips flattens; noise doesn’t bend it, since the tone is read alone.' },
    // the noise read with the tone playing (the residual less the harmonics), as a level, beside the floor with the generator off: a rise
    // with level is noise that comes with the signal (noise modulation: Metzler, AMH pp.130, 136)
    Noise: { key: (r, c) => (r[c].noise === null || r[c].noise === undefined || r[c].fundamental === null || r[c].fundamental === undefined ? null : r[c].fundamental + r[c].noise), unit: 'dBV', min: 6, title: 'Noise with the tone playing', hint: 'dBV in the band, the harmonics left out',
      chip: 'Solid: the noise while the tone plays · grey dots: the floor with the generator off. Level with the floor: the device’s noise doesn’t care what it plays; rising with level: noise that comes with the signal.',
      more: [{ key: (r, c) => (r[c].floorLevel === undefined ? null : r[c].floorLevel), dash: [1, 3], width: 1.2, alpha: 0.8, grey: true }] },
    Linearity: { key: (r, c) => (r[c].linDev === undefined ? null : r[c].linDev), unit: 'dB', min: 0.05, title: 'Departure from a straight line', hint: 'dB: the gain at each level against the gain where the sweep is cleanest', fmt: sgFmt, chip: '0: perfectly linear. Below 0 near the top: compression or clipping; a rise at the bottom: expansion, or noise in the tone’s own bin.' },
    Gain: { key: (r, c) => r[c].gain, unit: 'dB', min: 0.05, title: 'Gain', hint: 'dB against the generator', fmt: sgFmt },
    Phase: { key: (r, c) => r[c].phase, unit: 'degrees', min: 1, title: 'Phase', hint: 'degrees against the generator, the analyzer’s delay removed', fmt: degFmt },
    SNR: { key: (r, c) => r[c].snr, unit: 'dB', min: 10, title: 'SNR', hint: 'dB, the tone against the noise in the band, harmonics left out' },
    Harmonics: { key: (r, c) => (r[c].h && r[c].h.length > 0 ? r[c].h[0] : null), unit: 'dBc', min: 20, title: 'Harmonics', hint: 'dB against the tone',
      more: [{ key: (r, c) => (r[c].h ? r[c].h[1] : null), dash: [5, 4], width: 1.4 }, { key: (r, c) => (r[c].h ? r[c].h[2] : null), dash: [2, 3], width: 1.2 },
        { key: (r, c) => (r[c].h ? r[c].h[3] : null), dash: [2, 3], width: 1, alpha: 0.5 }, { key: (r, c) => r[c].h6p, dash: [8, 3, 2, 3], width: 1, alpha: 0.7 },
        { key: (r, c) => r[c].noise, dash: [1, 3], width: 1, alpha: 0.6, grey: true }],
      chip: 'Solid H2 · dashed H3 · dotted H4, faint H5 · dash-dot H6 to H10 · grey dots: the noise' },
    'Even and odd': { key: (r, c) => r[c].even, dash: (r, c) => r[c].odd, unit: 'dB', min: 20, title: 'Even and odd harmonics', hint: 'dB against the tone', chip: 'Solid: the even harmonics together (asymmetry) · dashed: the odd ones (symmetric bending, clipping)' },
    'Harmonics, normalised': { key: (r, c) => (r[c].hNorm ? r[c].hNorm[0] : null), unit: 'dBc', min: 20, title: 'Harmonics, response-corrected', hint: 'dB against the tone, each corrected for the device’s gain at its own frequency',
      more: [{ key: (r, c) => (r[c].hNorm ? r[c].hNorm[1] : null), dash: [5, 4], width: 1.4 }, { key: (r, c) => (r[c].hNorm ? r[c].hNorm[2] : null), dash: [2, 3], width: 1.2 }, { key: (r, c) => (r[c].hNorm ? r[c].hNorm[3] : null), dash: [2, 3], width: 1, alpha: 0.5 }],
      chip: 'Solid H2 · dashed H3 · dotted H4, faint H5 · harmonics above the sweep’s top can’t be corrected and are left out, and so is one on a mains multiple where hum was read (said at the point)' },
    // dotted: the same from the harmonics that stand clear for the whole sweep (thdNormSweep), what Worst THD, normalised reads,
    // so a step's harmonic that clears its own gate but not the sweep's is seen as the gap between the two
    'THD, normalised': { key: (r, c) => r[c].thdNorm, dash: (r, c) => r[c].thd, unit: 'dB', min: 20, title: 'THD, response-corrected', hint: 'dB against the tone',
      more: [{ key: (r, c) => (r[c].thdNormSweep === undefined ? null : r[c].thdNormSweep), dash: [1, 3], width: 1.4, alpha: 0.8 }],
      chip: 'Solid: THD with each harmonic corrected for the device’s gain at its frequency, each step gated alone, less any on a mains multiple where hum was read (said at the point) · dashed: THD as measured · dotted: from the harmonics that stand clear for the whole sweep, what Worst THD, normalised reads' },
  };

  function steppedModel(page, res, S, ovs) {
    const tvf = page === 'tvf';
    if (tvf && res.outside && S.show === 'Phase') return null;                // no generator: no phase (needs() says so)
    const rows = res.steps || [];
    const played = playedOf(res);
    // a level sweep's distortion as levels, dBV: the residual against the level played, which shows a noise floor as flat
    // and distortion as rising (Metzler, AMH p.86: "clearer if ... expressed in absolute units")
    const absDist = page === 'tvl' && S.dist === 'dBV' && (S.show || 'THD+N') === 'THD+N';
    const sh = absDist ? STEP_SHOW_ABS : (STEP_SHOW[S.show] || STEP_SHOW['THD+N']);
    const xkey = tvf ? 'f' : 'dbv';
    // A level sweep is drawn against the generator, or against what each channel put out: dBV, or volts or watts on a
    // log axis. As set: the way its levels were set. Output level (the view) stays against the generator.
    const xm = tvf || S.show === 'Output level' ? 'gen' : QA.tvlAxis(res, S.xAxis);
    const drv = xm === 'V' || xm === 'W' ? { unit: xm, loadOhms: res.loadOhms } : null;
    const okey = xm === 'W' ? 'watts' : xm === 'V' ? 'volts' : xm === 'dbv' ? 'level' : null;
    const xOf = (r, c) => (okey ? (r[c] ? r[c][okey] : null) : r[xkey]);
    const ovOk = (o) => xm !== 'W' || (o.res.loadOhms && o.res.loadOhms === res.loadOhms);
    const outFmt = (v) => (xm === 'W' ? QA.wParts(v).join(' ') : xm === 'V' ? QA.vParts(v).join(' ') : sg(v, 2) + ' dBV');
    const xs = rows.map((r) => r[xkey]);
    let x;
    if (drv) {
      const vs = [];
      rows.forEach((r) => ['L', 'R'].forEach((c) => { const v = xOf(r, c); if (ok(v) && v > 0) vs.push(v); }));
      const lo = vs.length ? Math.min.apply(null, vs) : 0.01, hi = vs.length ? Math.max.apply(null, vs) : 10;
      x = logAxis(lo / 1.3, hi * 1.3, (v) => (v >= 1000 ? v / 1000 + 'k' : v >= 1 ? String(v) : v >= 0.001 ? +(v * 1000).toPrecision(3) + 'm' : +(v * 1e6).toPrecision(3) + 'µ'));
    } else if (tvf) {
      let lo = Math.min.apply(null, xs.concat([Infinity])), hi = Math.max.apply(null, xs.concat([0]));
      if (!isFinite(lo)) { lo = 20; hi = 20000; }
      x = logAxis(lo / 1.15, hi * 1.15);
    } else {
      const lv = [];
      if (okey) rows.forEach((r) => ['L', 'R'].forEach((c) => { const v = xOf(r, c); if (ok(v)) lv.push(v); }));
      let lo = Math.min.apply(null, (okey ? lv : xs).concat([Infinity])), hi = Math.max.apply(null, (okey ? lv : xs).concat([-Infinity]));
      if (!isFinite(lo)) { lo = -40; hi = 0; }
      const span = Math.max(hi - lo, 4);
      const st = niceStep(span, 8);
      x = linAxis(Math.floor((lo - span * 0.04) / st) * st, Math.ceil((hi + span * 0.04) / st) * st, st, sgFmt);
    }
    const chans = ['L', 'R'].filter((c) => played.indexOf(c) >= 0);
    const vals = [];
    chans.forEach((c) => rows.forEach((r) => { if (r[c]) { vals.push(sh.key(r, c)); if (sh.dash) vals.push(sh.dash(r, c)); (sh.more || []).forEach((x) => vals.push(x.key(r, c))); } }));
    const lim = limitValue(page);
    const showLim = S.show === 'THD+N' && limitsShown() && ok(lim);
    const pct = S.dist === '%' && DIST_VIEWS.indexOf(S.show) >= 0;
    const dv = (v, dp) => (pct ? QA.pct(v) : m(v, dp));
    const curveView = !!(tvf && S.show === 'THD+N' && !pct && limitsShown());                        // the graph a limit curve is drawn on, and by hand
    const tvfCurve = curveView ? QA.curveNow('tvf') : null;
    const curveInc = curveView ? curveLevels(tvfCurve, x.lo, x.hi, [2]) : [];
    const M = { kind: page, x, y: pct ? pctFit(vals, showLim ? [lim] : []) : fitAxis(vals, sh.min, { fmt: sh.fmt, include: (showLim ? [lim] : []).concat(curveInc) }), xUnit: tvf ? 'Hz' : drv ? (drv.unit === 'W' ? 'W into ' + drv.loadOhms + ' Ω' : 'V RMS out') : okey ? 'dBV at the output' : 'dBV at the device', yUnit: pct ? '%' : sh.unit, series: [], markers: [] };
    ovs.forEach((o, k) => {
      if (!ovOk(o)) return;
      const orows = o.res.steps || [];
      if (chOn('R')) M.series.push({ type: 'line', pts: orows.filter((r) => r.R && ok(xOf(r, 'R'))).map((r) => [xOf(r, 'R'), sh.key(r, 'R')]), color: OVC[k % 4], width: 1, dash: OVD[k % 4], alpha: 0.5 });
      if (chOn('L')) M.series.push({ type: 'line', pts: orows.filter((r) => r.L && ok(xOf(r, 'L'))).map((r) => [xOf(r, 'L'), sh.key(r, 'L')]), color: OVC[k % 4], width: 1.2, dots: true, dash: OVD[k % 4] });
    });
    if (S.show === 'Output level' && rows.length) {                    // the static curve's two lines, where it has a knee
      chans.forEach((c) => {
        const dy = res.channels && res.channels[c] ? res.channels[c].dynamics : null;
        if (!dy || dy.kind === 'linear' || !chOn(c)) return;
        const xk = dy.thresholdIn, yk = dy.thresholdOut;
        M.series.push({ type: 'line', pts: [[x.lo, yk + dy.slopeBelow * (x.lo - xk)], [xk, yk], [x.hi, yk + dy.slopeAbove * (x.hi - xk)]], color: chColor(c), width: 1, dash: [2, 3] });
      });
      const c0 = chans[0], r0 = rows.find((r) => r[c0]);
      const ch0 = res.channels && res.channels[c0];
      if (r0) { const g0 = ch0 && ch0.gainRef !== undefined && ch0.gainRef !== null ? ch0.gainRef : r0[c0].level - r0.dbv; M.series.push({ type: 'line', pts: [[x.lo, x.lo + g0], [x.hi, x.hi + g0]], color: '--text-3', width: 1, dash: [5, 4] }); }
    }
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      const rs = rows.filter((r) => r[c] && ok(xOf(r, c)));
      if (sh.dash) M.series.push({ type: 'line', pts: rs.map((r) => [xOf(r, c), sh.dash(r, c)]), color: chColor(c), width: 1.3, dash: [5, 4] });
      (sh.more || []).forEach((x) => M.series.push({ type: 'line', pts: rs.map((r) => [xOf(r, c), x.key(r, c)]), color: x.grey ? '--text-3' : chColor(c), width: x.width, dash: x.dash, alpha: x.alpha }));
      M.series.push({ type: 'line', pts: rs.map((r) => [xOf(r, c), sh.key(r, c)]), color: chColor(c), width: 1.9, dots: true });
    });
    M.curveView = curveView;
    M.curveInc = curveInc;
    if (tvfCurve) { const pts = tvfCurve.points.filter((p) => p[2] !== null && p[0] >= x.lo && p[0] <= x.hi).map((p) => [p[0], p[2]]); if (pts.length > 1) M.series.push({ type: 'line', pts, color: '--danger', width: 1.2, dash: [2, 3] }); }
    if (showLim) {
      const x1 = tvf || okey ? x.lo : Math.max(-20, x.lo), x2 = tvf || okey ? x.hi : Math.min(0, x.hi);
      if (x2 > x1) {
        M.series.push({ type: 'line', pts: [[x1, lim], [x2, lim]], color: '--danger', width: 1.2, dash: [6, 4] });
        M.limit = { page, x: x2, y: lim, sym: false, text: 'THD+N ≤ ' + (pct ? QA.pct(lim) : m(lim, 1) + ' dB') };
      }
    }
    // a step whose tone spread within its block so far that a figure read nothing says so, and 'no harmonic in the band' isn't
    // said where THD wasn't read at all (sweep step spreadHz with spreadOver or spreadCrowded)
    const one = (r, c) => {
      const s = one0(r, c), o = r[c];
      if (!o || !o.spreadHz || !(o.spreadOver || o.spreadCrowded) || ![o.thd, o.thdn, o.snr].some((v) => !ok(v)) || !/THD|SNR|H2|harmonic/.test(s)) return s;
      return (o.spreadCrowded ? s.replace('no harmonic in the band', 'THD not read') : s) + ' · the tone spread within the block';
    };
    const one0 = (r, c) => {
      const o = r[c];
      if (!o) return c + ' not playing';
      if (absDist) return c + ' THD+N ' + m(lvlOf(r, c, 'thdn'), 1) + ' dBV, ' + (ok(o.thd) ? 'THD ' + m(lvlOf(r, c, 'thd'), 1) + ' dBV' : 'no harmonic in the band') + (ok(o.floorLevel) ? ', floor ' + m(o.floorLevel, 1) : '');
      if (S.show === 'THD+N') return c + ' THD+N ' + dv(o.thdn, 1) + ', ' + (ok(o.thd) ? 'THD ' + dv(o.thd, 1) : 'no harmonic in the band') + (ok(o.floor) ? ', floor ' + dv(o.floor, 1) : '');
      if (S.show === 'Even and odd') return c + ' even ' + (ok(o.even) ? dv(o.even, 1) : '—') + ', odd ' + (ok(o.odd) ? dv(o.odd, 1) : '—');
      if (S.show === 'Level') return c + ' ' + sg(o.level, 4) + ' dBV';
      if (S.show === 'Output level') return c + ' ' + sg(o.fundamental === undefined ? o.level : o.fundamental, 4) + ' dBV';
      if (S.show === 'Linearity') return c + ' ' + (o.linDev === undefined || o.linDev === null ? '—' : sg(o.linDev, 3) + ' dB');
      if (S.show === 'Noise') return c + ' ' + (ok(o.noise) && ok(o.fundamental) ? m(o.fundamental + o.noise, 1) + ' dBV' : '—') + (ok(o.floorLevel) ? ', floor ' + m(o.floorLevel, 1) : '');
      if (S.show === 'Gain') return c + ' ' + sg(o.gain, 4) + ' dB';
      if (S.show === 'Phase') return c + ' ' + sg(o.phase, 3) + '°';
      if (S.show === 'SNR') return c + ' SNR ' + m(o.snr, 1) + ' dB';
      // a harmonic on a mains multiple where hum was read is left out of the normalised figures: said at the point
      // (with no floor block, hum seen on the multiples beside it); one the floor read hum under, counted, can be moved by it
      const humOut = (o.hMains && o.hMains.length ? ' · ' + o.hMains.map((h) => 'H' + h).join(', ') + ' left out: hum on the mains' + (o.hMainsBeside && o.hMainsBeside.length ? ' beside' : '') : '')
        + (o.hMainsMoved && o.hMainsMoved.length && ok(o.hMainsMovedDb) ? ' · ' + o.hMainsMoved.map((h) => 'H' + h).join(', ') + ' counted, hum under it can move it by up to ' + o.hMainsMovedDb + ' dB' : '');
      if (S.show === 'THD, normalised') return c + ' THD ' + dv(o.thd, 1) + ', corrected ' + (ok(o.thdNorm) ? dv(o.thdNorm, 1) : '—')
        + (o.thdNormSweep !== undefined && (ok(o.thdNormSweep) ? !ok(o.thdNorm) || Math.abs(o.thdNorm - o.thdNormSweep) > 0.05 : ok(o.thdNorm)) ? ', over the whole sweep ' + (ok(o.thdNormSweep) ? dv(o.thdNormSweep, 1) : '—') : '') + humOut;
      if (S.show === 'Harmonics, normalised') return c + ' ' + (o.hNorm && o.hNorm.length ? o.hNorm.map((v, i) => 'H' + (i + 2) + ' ' + (ok(v) ? dv(v, 1) : '—')).join(', ') : 'no harmonic in the band') + humOut;
      return c + ' ' + (o.h && o.h.length ? o.h.map((v, i) => 'H' + (i + 2) + ' ' + (ok(v) ? dv(v, 1) : '—')).join(', ') + (ok(o.h6p) ? ', H6 to H10 ' + dv(o.h6p, 1) : '') + (ok(o.noise) ? ', noise ' + dv(o.noise, 1) : '') : 'no harmonic in the band');
    };
    M.cursor = (t) => {
      if (!rows.length) return null;
      const c0 = chans[0] || 'L';
      const xr = okey ? rows.filter((r) => ok(xOf(r, c0))).map((r) => ({ r, x: xOf(r, c0) })) : null;
      if (okey && !xr.length) return null;
      const r = okey ? nearest(xr, 'x', x.inv(t), !!drv).r : nearest(rows, xkey, x.inv(t), tvf);
      const head = tvf ? QA.hz(r.f) : okey ? outFmt(xOf(r, c0)) + ' out · ' + sg(r.dbv, 1) + ' dBV in' : sg(r.dbv, 1) + ' dBV · ' + QA.volts(r.dbv);
      const parts = [{ t: head + (r.inputRange !== undefined && r.inputRange !== null ? ' · in ' + (r.inputRange ? '+' + r.inputRange : '0') + ' dBV' : ''), head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: one(r, c), color: chColor(c) }); });
      if (r.tries > 1 || r.settled === false) parts.push({ t: r.tries + ' acquisitions' + (r.settled === false ? ', never settled' : ''), color: '--warn' });
      return { x: okey ? xOf(r, c0) : r[xkey], parts };
    };
    const ext = tvf && res.outside;                    // the tones came from outside: no generator to measure against
    M.title = (ext && S.show === 'Gain' ? 'Response' : sh.title) + ' vs ' + (tvf ? 'frequency' : drv ? (drv.unit === 'W' ? 'output power' : 'output level') : okey ? 'output level' : 'level');
    M.hint = (pct ? 'percent of the tone, log' : ext && S.show === 'Gain' ? 'dB against the tone at ' + QA.hzShort(res.outside.ref ? res.outside.ref.hz : 1000) : sh.hint) + (ext ? ' · log frequency · the tones of an outside source' : tvf ? ' · log frequency · ' + (res.drive ? res.drive.text + ' at 1 kHz' : m(res.level, 1) + ' dBV') : ' · ' + QA.hzShort(res.freq) + (drv ? ' · log ' + (drv.unit === 'W' ? 'watts' : 'volts') : ''));
    // the grey dots are named only when the run has them (an outside source's run, or one with the floor trace off, has none)
    const dots = rows.some((r) => chans.some((c) => r[c] && (ok(r[c].floor) || ok(r[c].floorLevel))));
    const chip = sh.chip && !dots ? sh.chip.replace(/ · grey dots: [^.·]*/, '') : sh.chip;
    M.chip = (chip ? chip + ' · ' : '') + rows.length + (ext ? ' tones heard' : ' steps') + (res.stopped ? ' · stopped: ' + res.stopped : '');
    return M;
  }

  // A linear axis over log10 of the values, labelled in the values themselves (ohms, a damping factor): the drawing
  // stays linear, the traces are plotted as log10.
  const logVals = (vals, fmt) => {
    const vs = vals.filter((v) => ok(v) && v > 0);
    let lo = vs.length ? Math.min.apply(null, vs) : 0.1, hi = vs.length ? Math.max.apply(null, vs) : 10;
    if (hi / lo < 10) { const g = Math.sqrt(hi * lo); lo = g / Math.sqrt(10); hi = g * Math.sqrt(10); }
    const L0 = Math.floor(Math.log10(lo / 1.2) * 10) / 10, L1 = Math.ceil(Math.log10(hi * 1.2) * 10) / 10, ticks = [];
    for (let d = Math.floor(L0); d <= Math.ceil(L1); d++) {
      [1, 2, 5].forEach((k) => { const v = Math.log10(k) + d; if (v >= L0 - 1e-9 && v <= L1 + 1e-9) ticks.push({ v, major: k === 1, label: fmt(k * Math.pow(10, d)) }); });
    }
    return { lo: L0, hi: L1, log: false, log10: true, ticks, map: (v) => (v - L0) / (L1 - L0), inv: (t) => L0 + t * (L1 - L0) };
  };
  const ohmFmt = (z) => (z >= 1000 ? +(z / 1000).toPrecision(3) + 'k' : z >= 1 ? String(+z.toPrecision(3)) : +(z * 1000).toPrecision(3) + 'm');

  // Square and triangle: one averaged period, or zoomed on an edge, the stimulus dashed (scaled to the output).
  function sqModel(res, S) {
    const g = res.graph, T = g.T;
    const chans = ['L', 'R'].filter((c) => g[c]);
    const edge = S.view !== 'One period' && g.edges ? g.edges[S.view === 'Rising edge' ? 'rise' : 'fall'] : null;
    // One period (decimated), or an edge at full resolution (its stimulus already scaled to the output)
    const src = edge ? Object.assign({ stim: edge.stim }, ...chans.map((c) => ({ [c]: edge[c] }))) : g;
    const Mn = src.stim.length;
    const span = edge ? edge.dtUs * Mn : T * 1e6;
    const t0 = edge ? edge.t0Us : 0;
    const scale = (edge ? span : T * 1e6) >= 5000 ? 1000 : 1, unit = scale === 1000 ? 'ms' : 'µs';
    const a = 0, b = Mn;
    const tOf = (i) => (t0 + i * (edge ? edge.dtUs : T * 1e6 / Mn)) / scale;
    const ref = src.stim.slice();
    if (chans.length && !edge) {
      const ys = g[chans[0]], mx = (v) => Math.max.apply(null, v), mn = (v) => Math.min.apply(null, v);
      // by the flat tops' gain, as the edges are, so overshoot and ringing stand out (a run kept before stimScale: by the peak to peak)
      const k = g.stimScale ? g.stimScale : (mx(ref) - mn(ref)) > 0 ? (mx(ys) - mn(ys)) / (mx(ref) - mn(ref)) : 1;
      for (let i = 0; i < ref.length; i++) ref[i] *= k;
    }
    const vals = [];
    chans.forEach((c) => { if (src[c]) for (let i = a; i < b; i++) vals.push(src[c][i]); });
    for (let i = a; i < b; i++) vals.push(ref[i]);
    const M = { kind: 'sqwave', x: fitAxis([tOf(a), tOf(b - 1)], 1e-6), y: fitAxis(vals, 0.01, { fmt: sgFmt }), xUnit: unit, yUnit: 'V', series: [], markers: [] };
    M.x = linAxis(tOf(a), tOf(b - 1), niceStep(tOf(b - 1) - tOf(a), 8));
    const pts = (arr) => { const out = []; const step = Math.max(1, Math.floor((b - a) / 1200)); for (let i = a; i < b; i += step) out.push([tOf(i), arr[i]]); return out; };
    M.series.push({ type: 'line', pts: pts(ref), color: '--text-3', width: 1, dash: [5, 4] });
    chans.slice().reverse().forEach((c) => { if (chOn(c) && src[c]) M.series.push({ type: 'line', pts: pts(src[c]), color: chColor(c), width: 1.8 }); });
    M.cursor = (t) => {
      const x = M.x.inv(t), i = Math.max(a, Math.min(b - 1, Math.round((x * scale - t0) / (edge ? edge.dtUs : T * 1e6 / Mn))));
      const parts = [{ t: m(tOf(i), scale === 1 ? 1 : 3) + ' ' + unit, head: true }];
      chans.forEach((c) => { if (chOn(c) && src[c]) parts.push({ t: c + ' ' + sg(src[c][i], 4) + ' V', color: chColor(c) }); });
      return { x: tOf(i), parts };
    };
    M.title = res.shape + ' wave, ' + (S.view === 'One period' ? 'one period' : S.view.toLowerCase());
    M.hint = 'volts vs time · averaged over ' + res.averages + ' block' + (res.averages === 1 ? '' : 's');
    M.chip = 'Dashed: the stimulus, scaled to the output · each trace lined up on its own rising edge (its delay and polarity aren’t drawn) · ' + QA.hzShort(res.freq);
    return M;
  }

  // Impedance through the jig: |Z| (log ohms), its phase, or R and X
  function impModel(res, S) {
    const g = res.graph, f = g.f || [], view = S.view || 'Impedance';
    const logy = view === 'Impedance';
    const vals = view === 'R and X' ? g.r.concat(g.x) : view === 'Phase' ? g.phase : g.mag;
    const y = logy ? logVals(vals, ohmFmt) : fitAxis(vals, view === 'Phase' ? 2 : 0.01, { fmt: view === 'Phase' ? degFmt : sgFmt });
    const M = { kind: 'imp', x: logAxis(f[0] / 1.1, f[f.length - 1] * 1.1), y, xUnit: 'Hz', yUnit: view === 'Phase' ? 'degrees' : 'Ω', series: [], markers: [] };
    if (view === 'R and X') {
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, g.x[i]]), color: '--trace-l', width: 1.3, dash: [5, 4] });
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, g.r[i]]), color: '--trace-l', width: 1.9 });
    } else M.series.push({ type: 'line', pts: f.map((x, i) => [x, logy ? (ok(g.mag[i]) && g.mag[i] > 0 ? Math.log10(g.mag[i]) : null) : g.phase[i]]), color: '--trace-l', width: 1.9 });
    M.cursor = (t) => {
      if (!f.length) return null;
      const fx = M.x.inv(t);
      let i = 0;
      f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[i] / fx))) i = k; });
      return { x: f[i], parts: [{ t: QA.hz(f[i]), head: true }, { t: ohmFmt(g.mag[i]) + ' Ω, ' + sg(g.phase[i], 1) + '° · R ' + m(g.r[i], 3) + ', X ' + sg(g.x[i], 3), color: '--trace-l' }] };
    };
    M.title = view === 'Impedance' ? 'Impedance' : view === 'Phase' ? 'Impedance, phase' : 'Resistance and reactance';
    M.hint = (logy ? 'log ohms' : view === 'Phase' ? 'degrees: positive inductive, negative capacitive' : 'ohms: R solid, X dashed') + ' · log frequency';
    M.chip = (res.part || 'The part') + ' through ' + res.rs + ' Ω · the analyzer’s ' + (res.inputOhms / 1000) + ' kΩ input taken off'
      + ((QA.S.results.imp && QA.S.results.imp.results === res && QA.S.results.imp.measuredUnder) || []).map((w) => ' · ' + w).join('');
    return M;
  }

  // Crosstalk against frequency: L→R and R→L, and the floor under each, dotted
  // Switching transients: the stretch round the largest peak sample by sample, or the whole recording as an envelope.
  function popModel(res, S) {
    const g = res.graph, whole = S.view === 'Whole recording', lim = limitValue('pop'), showLim = limitsShown() && ok(lim);
    const vals = [];
    let M;
    if (whole) {
      ['L', 'R'].forEach((c) => { g[c].min.forEach((v) => vals.push(v)); g[c].max.forEach((v) => vals.push(v)); });
      const T = g.n * g.dt;
      M = { kind: 'popwhole', x: linAxis(0, T, niceStep(T, 8)), y: fitAxis(vals, 2e-4, { fmt: sgFmt, include: showLim ? [lim, -lim] : [] }), xUnit: 'seconds', yUnit: 'V', series: [], markers: [] };
      ['R', 'L'].forEach((c) => {
        if (!chOn(c)) return;
        // the envelope: up the largest samples and back down the smallest, as one outline
        const up = g[c].max.map((v, i) => [i * g.dt, v]), down = g[c].min.map((v, i) => [i * g.dt, v]);
        M.series.push({ type: 'line', pts: up, color: chColor(c), width: 1.2, data: c }, { type: 'line', pts: down, color: chColor(c), width: 1.2, data: c });
      });
      M.title = 'The whole recording';
      M.hint = 'volts, the largest and smallest sample in each ' + m(g.dt * 1000, 1) + ' ms · ' + m(T, 1) + ' s';
    } else {
      const z = g.zoom, tOf = (i) => (z.t0 + i * z.dt - z.peakS) * 1000;
      ['L', 'R'].forEach((c) => z[c].forEach((v) => vals.push(v)));
      const n = z.L.length;
      M = { kind: 'pop', x: fitAxis([tOf(0), tOf(n - 1)], 10, { fmt: sgFmt, n: 8 }), y: fitAxis(vals, 2e-4, { fmt: sgFmt, include: showLim ? [lim, -lim] : [] }), xUnit: 'ms', yUnit: 'V', series: [], markers: [] };
      ['R', 'L'].forEach((c) => { if (chOn(c)) M.series.push({ type: 'line', pts: z[c].map((v, i) => [tOf(i), v]), color: chColor(c), width: 1.5 }); });
      M.cursor = (t) => {
        const tx = M.x.inv(t), i = Math.max(0, Math.min(n - 1, Math.round((tx / 1000 + z.peakS - z.t0) / z.dt)));
        const parts = [{ t: sg(tOf(i), 2) + ' ms from the peak', head: true }];
        ['L', 'R'].forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + QA.vParts(z[c][i]).join(' '), color: chColor(c) }); });
        return { x: tOf(i), parts };
      };
      // (no pop stood out: the largest peak, named as what it is, never a pop)
      const popped = ['L', 'R'].some((c) => res && res.channels && res.channels[c] && res.channels[c].found);
      const judged = !['L', 'R'].some((c) => res && res.channels && res.channels[c] && res.channels[c].found === null);
      M.title = popped ? 'Transient' : 'The largest peak';
      M.hint = 'volts vs time from the largest peak, ' + m(z.peakS, 2) + ' s into the recording' + (popped || !judged ? '' : ': no pop stood out of the noise');
    }
    if (showLim) {
      [lim, -lim].forEach((v) => M.series.push({ type: 'line', pts: [[M.x.lo, v], [M.x.hi, v]], color: '--danger', width: 1.2, dash: [6, 4] }));
      M.limit = { page: 'pop', x: M.x.hi, y: lim, sym: true, text: 'peak ≤ ' + QA.vParts(lim).join(' ') };
    }
    M.chip = 'Nothing played · input ' + (res.inputRange ? '+' + res.inputRange : '0') + ' dBV' + (res.overloaded ? ' · the input clipped' : '') + (res.stopped ? ' · stopped early' : '');
    return M;
  }

  // Wow and flutter: the speed's departure against time (weighted solid, unweighted faint), or its spectrum, whose lines name what turns.
  function wfModel(res, S) {
    const g = res.graph || {}, chans = ['L', 'R'].filter((c) => g[c]);
    if (!chans.length) return null;
    const lim = limitValue('wf'), showLim = limitsShown() && ok(lim);
    let M;
    if (S.view === 'Spectrum') {
      const vals = [];
      chans.forEach((c) => g[c].spectrum.pct.forEach((v) => vals.push(v)));
      const top = Math.max.apply(null, vals.concat([1e-4]));
      const ys = niceStep(top * 1.15, 6);                // a size: the scale starts at 0
      M = { kind: 'wfspec', x: logAxis(0.2, 200), y: linAxis(0, Math.ceil(top * 1.15 / ys - 1e-9) * ys, ys, (v, dp) => m(v, Math.max(dp, 2))), xUnit: 'Hz', yUnit: '%', series: [], markers: [] };
      ['R', 'L'].forEach((c) => { if (chOn(c) && g[c]) M.series.push({ type: 'line', pts: g[c].spectrum.f.map((f, i) => [f, g[c].spectrum.pct[i]]), color: chColor(c), width: 1.4 }); });
      M.cursor = (t) => {
        const f = M.x.inv(t), c0 = chans[0], F = g[c0].spectrum.f;
        let i = 0, best = Infinity; F.forEach((v, k) => { const d = Math.abs(Math.log(v / f)); if (d < best) { best = d; i = k; } });
        const parts = [{ t: QA.hz(F[i]) + (F[i] > 0 ? ' · once every ' + m(1 / F[i], F[i] < 1 ? 2 : 3) + ' s' : ''), head: true }];
        chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + m(g[c].spectrum.pct[i], 4) + ' %', color: chColor(c) }); });
        return { x: F[i], parts };
      };
      M.title = 'The speed’s spectrum';
      M.hint = '% peak vs the rate it wanders at: a line at f Hz is something that turns f times a second';
    } else {
      const vals = [];
      chans.forEach((c) => { g[c].weighted.forEach((v) => vals.push(v)); g[c].unweighted.forEach((v) => vals.push(v)); });
      const n = g[chans[0]].weighted.length, dt = g[chans[0]].dt, T = n * dt;
      M = { kind: 'wfdev', x: linAxis(0, T, niceStep(T, 8)), y: fitAxis(vals, 0.01, { fmt: sgFmt, include: showLim ? [lim, -lim] : [] }), xUnit: 'seconds', yUnit: '%', series: [], markers: [] };
      ['R', 'L'].forEach((c) => {
        if (!chOn(c) || !g[c]) return;
        M.series.push({ type: 'line', pts: g[c].unweighted.map((v, i) => [i * dt, v]), color: chColor(c), width: 0.8, alpha: 0.35 });
        M.series.push({ type: 'line', pts: g[c].weighted.map((v, i) => [i * dt, v]), color: chColor(c), width: 1.4 });
      });
      if (showLim) [lim, -lim].forEach((v) => M.series.push({ type: 'line', pts: [[0, v], [T, v]], color: '--danger', width: 1.2, dash: [6, 4] }));
      M.cursor = (t) => {
        const i = Math.max(0, Math.min(n - 1, Math.round(M.x.inv(t) / dt)));
        const parts = [{ t: m(i * dt, 2) + ' s', head: true }];
        chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + sg(g[c].weighted[i], 4) + ' % weighted, ' + sg(g[c].unweighted[i], 4) + ' % unweighted', color: chColor(c) }); });
        return { x: i * dt, parts };
      };
      M.title = 'The speed’s departure';
      M.hint = '% vs time: weighted (solid), unweighted (faint)';
    }
    M.chip = (res.plays ? 'The analyzer’s own ' : 'Heard: ') + m(res.carrier, 0) + ' Hz · input ' + (res.inputRange ? '+' + res.inputRange : '0') + ' dBV' + (res.overloaded ? ' · the input clipped' : '') + (res.stopped ? ' · stopped early' : '');
    return M;
  }

  // Common-mode rejection against frequency: solid per channel, dotted the most the floor lets it read.
  function cmrrModel(res) {
    const g = res.graph, chans = ['L', 'R'].filter((c) => g[c]);
    const vals = [];
    chans.forEach((c) => g[c].cmrr.concat(g[c].floor).forEach((v) => { if (ok(v)) vals.push(v); }));
    const f = g.f;
    const M = { kind: 'cmrr', x: logAxis(f[0] / 1.15, f[f.length - 1] * 1.15), y: fitAxis(vals, 20), xUnit: 'Hz', yUnit: 'dB', series: [], markers: [] };
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, g[c].floor[i]]), color: chColor(c), width: 1, dash: [2, 3] });
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, g[c].cmrr[i]]), color: chColor(c), width: 1.9, dots: true });
    });
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let i = 0;
      f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[i] / fx))) i = k; });
      const parts = [{ t: QA.hz(f[i]), head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + (ok(g[c].cmrr[i]) ? m(g[c].cmrr[i], ok((g[c].dp || [])[i]) ? g[c].dp[i] : 1) + ' dB' : 'more than ' + m(Math.floor(g[c].floor[i] + 1e-9), 0) + ' dB') + ' · gain ' + sg(g[c].gainDiff[i], 2) + ' dB across the legs', color: chColor(c) }); });
      return { x: f[i], parts };
    };
    M.title = 'Common-mode rejection vs frequency';
    M.hint = 'dB · higher is better · log frequency';
    M.chip = 'Solid: CMRR · dotted: the most the floor lets it read' + (res.cmDriveDb ? ' · one generator leg carries ' + m(-res.cmDriveDb, 0) + ' dB less than the pair: allowed for' : '');
    return M;
  }

  // Readings over time: one reading per channel against seconds or minutes.
  // The transfer curve's bend: the output less its fitted fundamental, against where in the swing the fundamental is.
  function transferModel(res) {
    const g = res.graph.transfer, chans = ['L', 'R'].filter((c) => g[c]);
    if (!chans.length) return null;
    const vals = [0];
    chans.forEach((c) => ['up', 'down'].forEach((h) => g[c][h].forEach((v) => { if (ok(v)) vals.push(v); })));
    const big = Math.max.apply(null, vals.map(Math.abs)), k = big < 0.05 ? 1e4 : 1, unit = big < 0.05 ? 'ppm of the peak' : '% of the peak';
    const M = { kind: 'transfer', x: linAxis(-100, 100, 25, sgFmt), y: fitAxis(vals.map((v) => v * k), big < 0.05 ? 2 : 0.01, { fmt: sgFmt }), xUnit: '% of the tone’s peak', yUnit: unit, series: [], markers: [] };
    M.series.push({ type: 'line', pts: [[-100, 0], [100, 0]], color: '--text-3', width: 1, dash: [3, 4] });
    // both halves are data (data: c): a run laid on this one is drawn by both, as the report draws it
    chans.slice().reverse().forEach((c) => { if (chOn(c)) { M.series.push({ type: 'line', pts: g.x.map((x, i) => [x, ok(g[c].down[i]) ? g[c].down[i] * k : null]), color: chColor(c), width: 1.2, dash: [5, 4], data: c }); M.series.push({ type: 'line', pts: g.x.map((x, i) => [x, ok(g[c].up[i]) ? g[c].up[i] * k : null]), color: chColor(c), width: 1.6, data: c }); } });
    M.cursor = (t) => {
      const x = M.x.inv(Math.min(1, Math.max(0, t)));
      let i = 0;
      g.x.forEach((v, q) => { if (Math.abs(v - x) < Math.abs(g.x[i] - x)) i = q; });
      const parts = [{ t: sg(g.x[i], 0) + ' % of the peak', head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' up ' + (ok(g[c].up[i]) ? sg(g[c].up[i] * k, 2) : '—') + ' · down ' + (ok(g[c].down[i]) ? sg(g[c].down[i] * k, 2) : '—') + (k > 1 ? ' ppm' : ' %'), color: chColor(c) }); });
      return { x: g.x[i], parts };
    };
    M.title = 'Transfer characteristic: departure from a straight line';
    M.hint = unit + ' vs the tone’s own value · solid: the wave going up, dashed: coming down · ' + QA.hzShort(res.fundamentalHz);
    M.chip = 'Flat at zero: linear · ends bending inward: compression · a kink at the middle: crossover · the two halves apart: distortion that depends on direction or time';
    return M;
  }

  // Overload recovery: the tone's level against where it settles, across one burst period (the periods laid over each other).
  function recoveryModel(res) {
    const rv = res.recovery, g = rv.graph, chans = ['L', 'R'].filter((c) => g[c]);
    if (!chans.length) return null;
    const vals = [0, 1, -1];
    chans.forEach((c) => g[c].env.forEach((v) => { if (ok(v)) vals.push(v); }));
    const M = { kind: 'recovery', x: linAxis(0, rv.periodMs, niceStep(rv.periodMs, 10)), y: fitAxis(vals, 1, { fmt: sgFmt }), xUnit: 'ms from the burst’s start', yUnit: 'dB against the settled quiet tone', series: [], markers: [] };
    M.series.push({ type: 'line', pts: [[rv.onMs, -1], [rv.periodMs, -1]], color: '--text-3', width: 1, dash: [3, 4] }, { type: 'line', pts: [[rv.onMs, 1], [rv.periodMs, 1]], color: '--text-3', width: 1, dash: [3, 4] });
    M.series.push({ type: 'line', pts: [[rv.onMs, M.y.lo], [rv.onMs, M.y.hi]], color: '--text-3', width: 1, dash: [2, 3] });
    chans.slice().reverse().forEach((c) => { if (chOn(c)) M.series.push({ type: 'line', pts: g.ms.map((t, i) => [t, ok(g[c].env[i]) ? g[c].env[i] : null]), color: chColor(c), width: 1.6 }); });
    M.cursor = (t) => {
      const x = M.x.inv(Math.min(1, Math.max(0, t)));
      const i = Math.max(0, Math.min(g.ms.length - 1, Math.round(x / rv.cycleMs)));
      const parts = [{ t: m(g.ms[i], 1) + ' ms' + (g.ms[i] >= rv.onMs ? ' · ' + m(g.ms[i] - rv.onMs, 1) + ' ms after the burst' : ' · in the burst'), head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + sg(g[c].env[i], 2) + ' dB', color: chColor(c) }); });
      return { x: g.ms[i], parts };
    };
    M.title = 'Recovery after the burst';
    M.hint = 'the tone’s level, a cycle at a time, against where the quiet tone settles · burst ' + m(rv.onMs, 1) + ' ms in every ' + m(rv.periodMs, 0) + ' ms, the quiet tone ' + rv.downDb + ' dB down · dashed: ±1 dB';
    M.chip = rv.text;
    return M;
  }

  // Readings by hand, or the balance (one line: right less left): the same readings against what was typed, or time.
  function trendOther(res, S) {
    const g = res.graph, H = res.hand, bal = S.show === 'Balance';
    const key = bal ? null : { Level: 'level', 'THD+N': 'thdn', THD: 'thd', Frequency: 'hz', DC: 'dc' }[S.show] || 'level';
    const k = key === 'dc' ? 1000 : 1, unit = bal ? 'dB' : { level: 'dBV', thdn: 'dB', thd: 'dB', hz: 'Hz', dc: 'mV' }[key];
    const mins = !H && g.t[g.t.length - 1] > 300, div = mins ? 60 : 1;
    const series = bal ? [['B', g.balance || []]] : ['L', 'R'].filter((c) => g[c] && g[c][key].some((v) => ok(v))).map((c) => [c, g[c][key]]);
    if (!series.length || !series.some((s) => s[1].some((v) => ok(v)))) return null;
    const vals = [];
    series.forEach((s) => s[1].forEach((v) => { if (ok(v)) vals.push(v * k); }));
    if (bal) vals.push(0);
    const xs = g.t.map((t) => t / div), x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), pad = H ? Math.max((x1 - x0) * 0.04, 1e-6) : 0;
    const order = xs.map((x, i) => i).sort((a, b) => xs[a] - xs[b]);                 // typed in any order: drawn in the order of their places
    const M = { kind: 'trend', x: linAxis(H ? x0 - pad : 0, Math.max(x1 + pad, H ? x0 + 1e-6 : 0.1), niceStep(Math.max(x1 - (H ? x0 : 0), 0.1), 8)), y: fitAxis(vals, bal ? 0.02 : { level: 0.02, thdn: 2, thd: 2, hz: 0.001, dc: 0.01 }[key], { fmt: key === 'hz' ? (v, dp) => m(v, dp) : sgFmt }),
      xUnit: H ? (H.numeric ? H.what : 'reading') : mins ? 'minutes' : 'seconds', yUnit: unit, series: [], markers: [] };
    if (bal) M.series.push({ type: 'line', pts: [[M.x.lo, 0], [M.x.hi, 0]], color: '--text-3', width: 1, dash: [3, 4] });
    series.slice().reverse().forEach((s) => { if (s[0] === 'B' || chOn(s[0])) M.series.push({ type: 'line', pts: order.map((i) => [xs[i], ok(s[1][i]) ? s[1][i] * k : null]), color: s[0] === 'B' ? '--accent' : chColor(s[0]), width: 1.6, dots: g.t.length <= 120, data: s[0] === 'B' ? 'pair' : s[0] }); });
    M.cursor = (t) => {
      const tx = M.x.inv(t);
      let i = 0;
      xs.forEach((v, q) => { if (Math.abs(v - tx) < Math.abs(xs[i] - tx)) i = q; });
      const parts = [{ t: (H ? H.labels[i] : QA.clock(g.t[i]) + ' in') + ' · logged sample ' + (i + 1) + ' of ' + g.t.length, head: true }];
      series.forEach((s) => { if (s[0] === 'B' || chOn(s[0])) parts.push({ t: (s[0] === 'B' ? 'R−L ' : s[0] + ' ') + (ok(s[1][i]) ? (bal ? sg(s[1][i], 3) : m(s[1][i] * k, { level: 3, thdn: 1, thd: 1, hz: 3, dc: 3 }[key])) + ' ' + unit : '—'), color: s[0] === 'B' ? '--accent' : chColor(s[0]) }); });
      return { x: xs[i], parts };
    };
    M.title = (bal ? 'Balance, right less left' : { level: 'Level', thdn: 'THD+N', thd: 'THD', hz: 'Frequency of the largest tone', dc: 'DC at the input' }[key]) + ' vs ' + (H ? H.what.charAt(0).toLowerCase() + H.what.slice(1) : 'time');
    M.hint = unit + ' · ' + (res.signal === 'Tone' ? QA.hzShort(res.freq) + ' at ' + m(res.level, 1) + ' dBV' + (H ? ', playing for each logged sample' : ', playing throughout') : 'listening, nothing played');
    // (a run stopped early says so once, in its checks line: never again here)
    M.chip = H ? res.points + (res.points === 1 ? ' logged sample' : ' logged samples') + ' by hand' + (H.numeric ? '' : ' · the entries are names: placed in turn, listed under the graph')
      : res.points + (res.points === 1 ? ' logged sample, ' : ' logged samples, ') + (res.every ? 'one every ' + res.every + ' s' : 'every block') + ' of ' + QA.kpts(res.fft) + ' points';
    return M;
  }

  function trendModel(res, S) {
    if (res.hand || S.show === 'Balance') return trendOther(res, S);
    const g = res.graph, key = { Level: 'level', 'THD+N': 'thdn', THD: 'thd', Frequency: 'hz', DC: 'dc' }[S.show] || 'level';
    const k = key === 'dc' ? 1000 : 1, mins = g.t[g.t.length - 1] > 300, div = mins ? 60 : 1;
    const chans = ['L', 'R'].filter((c) => g[c] && g[c][key].some((v) => ok(v)));
    if (!chans.length) return null;
    const vals = [];
    chans.forEach((c) => g[c][key].forEach((v) => { if (ok(v)) vals.push(v * k); }));
    const min = { level: 0.02, thdn: 2, thd: 2, hz: 0.001, dc: 0.01 }[key];
    const unit = { level: 'dBV', thdn: 'dB', thd: 'dB', hz: 'Hz', dc: 'mV' }[key];
    const M = { kind: 'trend', x: linAxis(0, Math.max(g.t[g.t.length - 1] / div, 0.1), niceStep(Math.max(g.t[g.t.length - 1] / div, 0.1), 8)), y: fitAxis(vals, min, { fmt: key === 'hz' ? (v, dp) => m(v, dp) : sgFmt }), xUnit: mins ? 'minutes' : 'seconds', yUnit: unit, series: [], markers: [] };
    chans.slice().reverse().forEach((c) => { if (chOn(c)) M.series.push({ type: 'line', pts: g.t.map((t, i) => [t / div, ok(g[c][key][i]) ? g[c][key][i] * k : null]), color: chColor(c), width: 1.6, dots: g.t.length <= 120 }); });
    M.cursor = (t) => {
      const tx = M.x.inv(t) * div;
      let i = 0;
      g.t.forEach((v, q) => { if (Math.abs(v - tx) < Math.abs(g.t[i] - tx)) i = q; });
      const parts = [{ t: QA.clock(g.t[i]) + ' in · logged sample ' + (i + 1) + ' of ' + g.t.length, head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + (ok(g[c][key][i]) ? m(g[c][key][i] * k, { level: 3, thdn: 1, thd: 1, hz: 3, dc: 3 }[key]) + ' ' + unit : '—'), color: chColor(c) }); });
      return { x: g.t[i] / div, parts };
    };
    M.title = { level: 'Level', thdn: 'THD+N', thd: 'THD', hz: 'Frequency of the largest tone', dc: 'DC at the input' }[key] + ' vs time';
    M.hint = unit + ' · ' + (res.signal === 'Tone' ? QA.hzShort(res.freq) + ' at ' + m(res.level, 1) + ' dBV, playing throughout' : 'listening, nothing played');
    M.chip = res.points + (res.points === 1 ? ' logged sample, ' : ' logged samples, ') + (res.every ? 'one every ' + res.every + ' s' : 'every block') + ' of ' + QA.kpts(res.fft) + ' points';
    return M;
  }

  // Maximum output: the search (distortion against output, the target dashed), the output against frequency, or the burst.
  function maxoutModel(res, S) {
    const pl = playedOf(res), chans = ['L', 'R'].filter((c) => pl.indexOf(c) >= 0), key = res.metric === 'THD+N' ? 'thdn' : 'thd';
    if (S.view === 'Burst waveform' && res.burst) {      // (a run with no burst draws its search, whatever the setting says)
      const w = res.burst && res.burst.waveform;
      if (!w) return null;
      const vals = [], n = (w.L || w.R).length;
      chans.forEach((c) => (w[c] || []).forEach((v) => vals.push(v)));
      const tOf = (i) => (w.t0 + i * w.dt) * 1000;
      const M = { kind: 'maxburst', x: fitAxis([tOf(0), tOf(n - 1)], 1), y: fitAxis(vals, 0.01, { fmt: sgFmt }), xUnit: 'ms', yUnit: 'V', series: [], markers: [] };
      chans.slice().reverse().forEach((c) => { if (chOn(c) && w[c]) M.series.push({ type: 'line', pts: w[c].map((v, i) => [tOf(i), v]), color: chColor(c), width: 1.4 }); });
      M.title = 'The burst as it came back';
      M.hint = 'volts vs time from the start of the burst · ' + QA.hzShort(res.burst.hz);
      M.chip = res.burst.cyclesOn + ' cycles at full level in every ' + res.burst.cyclesPeriod + ', ' + res.burst.downDb + ' dB down between · the last level the search tried';
      return M;
    }
    if (res.mode === 'Across frequency') {
      const pts = res.points, vals = [];
      pts.forEach((p) => chans.forEach((c) => { if (p[c] && ok(p[c].dbv)) vals.push(p[c].dbv); }));
      const fs = pts.map((p) => p.f);
      const M = { kind: 'maxfreq', x: logAxis(Math.min.apply(null, fs) / 1.15, Math.max.apply(null, fs) * 1.15), y: fitAxis(vals, 6, { fmt: sgFmt }), xUnit: 'Hz', yUnit: 'dBV out', series: [], markers: [] };
      // each point by its bound: a maximum (eq), at most a figure (le: the gain's fall or THD's floor stopped the search),
      // more than one (ge: a limit stopped it), none (over the target at every level: no maximum, so not drawn)
      const bnd = (x) => (x.bound || (x.reached ? 'eq' : x.why === 'compression' || x.why === 'THD floor' ? 'le' : /^over/.test(x.why || '') ? 'none' : 'ge'));
      chans.slice().reverse().forEach((c) => {
        if (!chOn(c)) return;
        M.series.push({ type: 'line', pts: pts.filter((p) => p[c] && ok(p[c].dbv) && !p[c].reached && bnd(p[c]) !== 'none').map((p) => [p.f, p[c].dbv]), color: chColor(c), width: 0.001, dots: true, alpha: 0.45 });
        M.series.push({ type: 'line', pts: pts.map((p) => [p.f, p[c] && p[c].reached ? p[c].dbv : null]), color: chColor(c), width: 1.9, dots: true });
      });
      M.cursor = (t) => {
        const p = nearest(pts, 'f', M.x.inv(t), true);
        const parts = [{ t: QA.hz(p.f), head: true }];
        chans.forEach((c) => { const x = p[c]; if (x && chOn(c)) parts.push({ t: c + ' ' + (ok(x.dbv) ? (bnd(x) === 'none' ? 'over the target at every level' : { eq: '', le: 'at most ', ge: 'more than ' }[bnd(x)] + (res.loadOhms ? QA.wParts(x.watts).join(' ') : QA.vParts(x.volts).join(' ')) + ' · ' + m(x.dbv, 2) + ' dBV · ' + m(x.genDbv, 1) + ' dBV in') : 'not measured'), color: chColor(c) }); });
        return { x: p.f, parts };
      };
      M.title = 'Maximum output vs frequency';
      M.hint = 'dBV at the output where ' + res.metric + ' reaches ' + res.target + ' % · log frequency';
      // the chip names the kinds of unreached point drawn: at most (the gain fell first), more than (a limit stopped it)
      const kinds = {};
      pts.forEach((p) => chans.forEach((c) => { const x = p[c]; if (x && chOn(c) && ok(x.dbv) && !x.reached) kinds[bnd(x)] = true; }));
      const faint = (kinds.le ? ['at most that where the gain fell, or THD’s floor rose, first'] : []).concat(kinds.ge ? ['more than that where a limit stopped the search'] : []);
      M.chip = pts.length + ' frequencies' + (faint.length ? ' · faint dots, the target not reached: ' + faint.join('; ') : '') + (kinds.none ? ' · not drawn: over the target at every level' : '');
      return M;
    }
    const rows = res.steps || [], xs = [], vals = [res.targetDb];
    rows.forEach((r) => chans.forEach((c) => { if (r[c] && ok(r[c].level)) { xs.push(r[c].level); if (ok(r[c][key])) vals.push(r[c][key]); } }));
    const pct = S.dist === '%';
    const M = { kind: 'maxsearch', x: fitAxis(xs, 6, { fmt: sgFmt }), y: fitAxis(vals, 20), xUnit: 'dBV out', yUnit: 'dB', series: [], markers: [] };
    M.series.push({ type: 'line', pts: [[M.x.lo, res.targetDb], [M.x.hi, res.targetDb]], color: '--danger', width: 1.2, dash: [6, 4] });
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      const rs = rows.filter((r) => r[c] && ok(r[c].level) && ok(r[c][key])).slice().sort((a, b) => a[c].level - b[c].level);
      M.series.push({ type: 'line', pts: rs.map((r) => [r[c].level, r[c][key]]), color: chColor(c), width: 1.9, dots: true });
    });
    M.cursor = (t) => {
      const c0 = chans[0], xr = rows.filter((r) => r[c0] && ok(r[c0].level)).map((r) => ({ r, x: r[c0].level }));
      if (!xr.length) return null;
      const r = nearest(xr, 'x', M.x.inv(t), false).r;
      const parts = [{ t: sg(r.dbv, 2) + ' dBV in', head: true }];
      chans.forEach((c) => { const o = r[c]; if (o && chOn(c)) parts.push({ t: c + ' ' + (res.loadOhms ? QA.wParts(o.watts).join(' ') : QA.vParts(o.volts).join(' ')) + ' · ' + res.metric + ' ' + (ok(o[key]) ? m(o[key], 1) + ' dB, ' + QA.pct(o[key]) : '—'), color: chColor(c) }); });
      return { x: r[c0].level, parts };
    };
    M.title = res.metric + ' vs output level: the search';
    M.hint = 'dB relative to the tone · ' + QA.hzShort(res.freq) + ' · dashed: the target, ' + res.target + ' %' + (pct ? '' : ' (' + m(res.targetDb, 1) + ' dB)');
    M.chip = rows.length + ' levels tried: 3 dB steps, then halving to 0.1 dB where the target was crossed';
    return M;
  }

  function xtalkModel(res) {
    const D = res.directions;
    const lines = [['LR', '--trace-l', 'L→R'], ['RL', '--trace-r', 'R→L']];
    let flo = Infinity, fhi = 0;
    const vals = [];
    lines.forEach(([d]) => { const f = D[d].f; if (f.length) { flo = Math.min(flo, f[0]); fhi = Math.max(fhi, f[f.length - 1]); } D[d].db.concat(D[d].floor).forEach((v) => { if (ok(v)) vals.push(v); }); });
    if (!isFinite(flo)) { flo = 20; fhi = 20000; }
    const M = { kind: 'xtalk', x: logAxis(flo / 1.15, fhi * 1.15), y: fitAxis(vals, 20), xUnit: 'Hz', yUnit: 'dB', series: [], markers: [] };
    lines.forEach(([d, color]) => {
      M.series.push({ type: 'line', pts: D[d].f.map((f, i) => [f, D[d].floor[i]]), color, width: 1, dash: [2, 3] });
      M.series.push({ type: 'line', pts: D[d].f.map((f, i) => [f, D[d].db[i]]), color, width: 1.9, dots: true });
    });
    M.cursor = (t) => {
      // each direction read at the nearest of its own tones (a tone left out one way is missing from that direction's
      // f alone); an uncounted tone gives its bound (the floor with the threshold on it, as the tiles do), rounded outward
      const fx = M.x.inv(t);
      const near = (f) => { let i = 0; f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[i] / fx))) i = k; }); return i; };
      // (the rows the table has, app.present_sweeps.xtalk_rows: the nearest row, each direction's own point on it)
      const pr = QA.present && QA.present.of ? QA.present.of('xtalk') : null, al = pr && pr.steps && Array.isArray(pr.steps.align) ? pr.steps.align : null;
      const fits = al && al.every((r) => (r.lr === null || r.lr < (D.LR || { f: [] }).f.length) && (r.rl === null || r.rl < (D.RL || { f: [] }).f.length));
      const row = fits && al.length ? al[near(al.map((r) => r.f))] : null;
      const at = lines.filter(([d]) => D[d].f.length).map(([d, color, lbl]) => ({ d, color, lbl, i: row ? row[d === 'LR' ? 'lr' : 'rl'] : near(D[d].f) }))
        .filter((a) => a.i !== null && a.i !== undefined);
      if (!at.length) return null;
      const hzs = at.map((a) => D[a.d].f[a.i]);
      const one = hzs.every((h) => h === hzs[0]) && (!row || hzs[0] === row.f);
      const head = row ? row.f : hzs.reduce((b, h) => (Math.abs(Math.log(h / fx)) < Math.abs(Math.log(b / fx)) ? h : b), hzs[0]);
      const parts = [{ t: QA.hz(head), head: true }];
      at.forEach(({ d, color, lbl, i }) => {
        const X = D[d], hz = X.f[i], b = ok((X.bound || [])[i]) ? X.bound[i] : null;
        const has = (k) => (X[k] || []).indexOf(hz) >= 0;
        const lt = (v) => '<\u2009' + m(Math.ceil(v - 1e-9), 0) + ' dB';
        const v = ok(X.db[i]) ? m(X.db[i], ok((X.dp || [])[i]) ? X.dp[i] : 1) + ' dB'   // to its own places, as the tiles (whole dB near the floor)
          : (has('unheard') || !ok((X.floor || [])[i])) && ok(X.late) ? 'not read: the response came too late for the gate'
          : has('unheard') || !ok((X.floor || [])[i]) ? 'not read: no tone on the driven input'
          : !ok(b) ? 'below the noise'                       // a result kept before bounds were given: no figure
          : has('hum') || has('mainsOther') ? 'a bound (the hum there), ' + lt(b)
          : has('lone') ? 'a bound (no neighbour stood clear), ' + lt(b)
          : 'below the noise, ' + lt(b);
        parts.push({ t: lbl + ' ' + v + (one || (row && hz === head) ? '' : ' at ' + QA.hz(hz)), color });
      });
      return { x: head, parts };
    };
    M.title = 'Crosstalk vs frequency';
    M.hint = 'dB, what the undriven channel hears against the driven one · log frequency';
    M.chip = 'Solid: crosstalk (blue L→R, orange R→L) · dotted: the floor under it' + (res.method === 'Sweep' ? ' · from one log sweep each way, 6 bands to the octave' : '');
    return M;
  }

  // Multitone: the products in each stretch between neighbouring tones (solid: all, noise taken off; dashed: even orders;
  // dotted: odd), the noise in the same stretch (faint dots), against the tones' total, drawn at the stretch's centre.
  // Against each tone (imd.mtRef): each tone's band, from the tone before it to the tone after, against that tone, drawn at
  // the tone, with everything in the band but the tones (thin solid: IEC 60268-21's relative multi-tone distortion, with
  // the hum counted) beside the products.
  function mtDistModel(res, S) {
    const per = S && S.mtRef === 'Each tone', key = per ? 'bands' : 'segments';
    const C = res.channels || {}, chans = ['L', 'R'].filter((c) => C[c] && C[c][key] && C[c][key].length);
    if (!chans.length) return null;
    const segs = C[chans[0]][key], vals = [];
    chans.forEach((c) => C[c][key].forEach((s) => ['td', 'even', 'odd', 'noise'].concat(per ? ['tdn'] : []).forEach((k) => { if (ok(s[k])) vals.push(s[k]); })));
    const M = { kind: 'mtdist', x: logAxis(segs[0].lo / 1.1, segs[segs.length - 1].hi * 1.1), y: fitAxis(vals, 20), xUnit: 'Hz', yUnit: 'dB', series: [], markers: [] };
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      const pts = (k) => C[c][key].filter((s) => ok(s[k])).map((s) => [s.hz, s[k]]);
      M.series.push({ type: 'line', pts: pts('noise'), color: chColor(c), width: 1.2, dash: [1, 3], alpha: 0.55 });
      if (per) M.series.push({ type: 'line', pts: pts('tdn'), color: chColor(c), width: 1, alpha: 0.6 });
      M.series.push({ type: 'line', pts: pts('odd'), color: chColor(c), width: 1, dash: [2, 3] });
      M.series.push({ type: 'line', pts: pts('even'), color: chColor(c), width: 1.2, dash: [5, 4] });
      M.series.push({ type: 'line', pts: pts('td'), color: chColor(c), width: 1.9, dots: true });
    });
    const humIn = res.humInTdn !== false;
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let i = 0;
      segs.forEach((s, k) => { if (Math.abs(Math.log(s.hz / fx)) < Math.abs(Math.log(segs[i].hz / fx))) i = k; });
      const parts = [{ t: (per ? 'The tone at ' + QA.hzShort(segs[i].hz) + ', ' : '') + QA.hzShort(segs[i].lo) + ' to ' + QA.hzShort(segs[i].hi), head: true }];
      chans.forEach((c) => {
        const s = C[c][key][i];
        if (s && chOn(c)) parts.push({ t: c + (per ? ' all but the tones ' + (ok(s.tdn) ? m(s.tdn, 1) + ' dB' : '—') + ' ·' : '') + ' products ' + (ok(s.td) ? m(s.td, 1) + ' dB' : s.hum ? 'not read, beside a hum line' : 'below the noise') + ' · even ' + (ok(s.even) ? m(s.even, 1) : '—') + ' · odd ' + (ok(s.odd) ? m(s.odd, 1) : '—') + ' · noise ' + (ok(s.noise) ? m(s.noise, 1) : '—'), color: chColor(c) });
      });
      return { x: segs[i].hz, parts };
    };
    M.title = 'Multitone distortion vs frequency';
    M.hint = per ? 'dB against the tone in each band · each tone’s band, from the tone before it to the tone after, at the tone · log frequency'
      : 'dB against the tones’ total · each stretch between two tones, at its centre · log frequency';
    M.chip = (per ? 'Thin solid: all but the tones' + (humIn ? ', as IEC 60268-21 gives it' : ', the hum left out') + ' · ' : '') + 'Solid: the products, the noise taken off · dashed: even orders · dotted: odd orders · faint dots: the noise in the same ' + (per ? 'band' : 'stretch') + ' · a gap: under the noise, or beside a hum line';
    return M;
  }

  // IMD against level: the IMD (solid) and d2, d3 (dashed, dotted) per channel, against the level or the output.
  function imdSweepModel(res) {
    const across = res.mode === 'Frequency';
    const rows = res.steps || [], d = across ? null : res.drive, okey = d ? (d.unit === 'W' ? 'watts' : 'volts') : null;
    const chans = ['L', 'R'].filter((c) => rows.some((r) => r[c]));
    const xOf = (r, c) => (across ? r.f : d ? (r[c] ? r[c][okey] : null) : r.dbv);
    const xs = [];
    rows.forEach((r) => chans.forEach((c) => { const v = xOf(r, c); if (ok(v)) xs.push(v); }));
    const x = across ? logAxis(Math.min.apply(null, xs) / 1.15, Math.max.apply(null, xs) * 1.15)
      : d ? logAxis(Math.min.apply(null, xs) / 1.3, Math.max.apply(null, xs) * 1.3, (v) => (v >= 1 ? String(v) : v >= 0.001 ? +(v * 1000).toPrecision(3) + 'm' : +(v * 1e6).toPrecision(3) + 'µ'))
        : fitAxis(xs, 4, { fmt: sgFmt });
    const vals = [];
    const three = res.std === 'Three-tone';          // (three tones: the triple beats drawn too)
    rows.forEach((r) => chans.forEach((c) => { if (r[c]) ['imd', 'imdMax', 'd2', 'd3', 'floorOff'].concat(three ? ['beat'] : []).forEach((k) => { if (ok(r[c][k])) vals.push(r[c][k]); }); }));
    const pct = (QA.settings().imd || {}).dist === '%';
    const dv = (v, dp) => (pct ? QA.pct(v) : m(v, dp));
    // a step whose products under the noise can add 0.5 dB or more is a range, the seen sum to imdMax, as the tiles and
    // readings give it: the line is the seen sum, the faint one the most each step can be, and the cursor says the range
    const isRange = (o) => o && ok(o.imd) && ok(o.imdMax) && o.imdMax - o.imd >= 0.5;
    const ranged = rows.some((r) => chans.some((c) => isRange(r[c])));
    const up = (v) => (pct ? v : Math.ceil(v * 10 - 1e-9) / 10);          // a top rounded up, as the readings round it
    const M = { kind: 'imdsweep', x, y: pct ? pctFit(vals) : fitAxis(vals, 20), xUnit: across ? 'Hz' : (d ? (d.unit === 'W' ? 'W into ' + d.loadOhms + ' Ω' : 'V out') : 'dBV at the device') + ', peak as a sine', yUnit: pct ? '%' : 'dB', series: [], markers: [] };
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      const pts = (k) => rows.filter((r) => r[c] && ok(r[c][k]) && ok(xOf(r, c))).map((r) => [xOf(r, c), r[c][k]]);
      M.series.push({ type: 'line', pts: pts('floorOff'), color: '--text-3', width: 1.2, dash: [1, 3], alpha: 0.8 });
      M.series.push({ type: 'line', pts: pts('d3'), color: chColor(c), width: 1, dash: [2, 3] });
      M.series.push({ type: 'line', pts: pts('d2'), color: chColor(c), width: 1.2, dash: [5, 4] });
      if (three) M.series.push({ type: 'line', pts: pts('beat'), color: chColor(c), width: 1.2, dash: [10, 3, 2, 3, 2, 3] });
      if (ranged) M.series.push({ type: 'line', pts: rows.filter((r) => r[c] && (ok(r[c].imdMax) || ok(r[c].imd)) && ok(xOf(r, c))).map((r) => [xOf(r, c), ok(r[c].imdMax) ? r[c].imdMax : r[c].imd]), color: chColor(c), width: 1, alpha: 0.45, dash: [6, 2, 1, 2] });
      M.series.push({ type: 'line', pts: pts('imd'), color: chColor(c), width: 1.9, dots: true });
    });
    M.cursor = (t) => {
      if (!rows.length || !chans.length) return null;
      const xv = x.inv(t), c0 = chans[0];
      let best = rows[0];
      rows.forEach((r) => { const v = xOf(r, c0), b = xOf(best, c0); if (ok(v) && (!ok(b) || Math.abs((d || across ? Math.log(v / xv) : v - xv)) < Math.abs((d || across ? Math.log(b / xv) : b - xv)))) best = r; });
      const parts = [{ t: across ? QA.hzShort(best.f1) + ' and ' + QA.hzShort(best.f2) : (d ? (d.unit === 'W' ? QA.wParts(best[c0].watts).join(' ') : QA.vParts(best[c0].volts).join(' ')) + ' out · ' : '') + sg(best.dbv, 1) + ' dBV in', head: true }];
      chans.forEach((c) => { const o = best[c]; if (o && chOn(c)) parts.push({ t: c + ' IMD ' + (isRange(o) ? dv(o.imd, 1) + ' to ' + dv(up(o.imdMax), 1) : ok(o.imd) ? dv(o.imd, 1) : o.imdNotGiven ? 'not given' : 'below the noise') + ' · d2 ' + (ok(o.d2) ? dv(o.d2, 1) : '—') + ' · d3 ' + (ok(o.d3) ? dv(o.d3, 1) : '—') + (three ? ' · triple beat ' + (ok(o.beat) ? dv(o.beat, 1) : '—') : '') + (ok(o.floorOff) ? ' · floor ' + dv(o.floorOff, 1) : ''), color: chColor(c) }); });
      return { x: xOf(best, c0), parts };
    };
    M.title = res.std + ' IMD vs ' + (across ? 'frequency' : d ? (d.unit === 'W' ? 'output power' : 'output level') : 'level');
    M.hint = (three && res.reference ? (pct ? 'percent of ' + res.reference + ', log' : 'dB against ' + res.reference) : pct ? 'percent of the reference tone, log' : 'dB against the reference tone') + (across ? ' · ' + (res.kind === 'Difference' ? 'the pair ' + QA.hzShort(res.f2 - res.f1) + ' apart, drawn at its centre' : 'the upper tone stepped, over ' + QA.hzShort(res.f1)) + ' · ' + m(res.level, 1) + ' dBV' : '') + (d ? ' · log ' + (d.unit === 'W' ? 'watts' : 'volts') : '');
    M.chip = 'Solid: IMD' + (ranged ? ', of the products seen · faint dash-dot: the most it can be with those under the noise' : '') + ' · dashed: d2 · dotted: d3 · ' + (three ? 'dash-dot-dot: triple beat · ' : '') + (rows.some((r) => chans.some((c) => r[c] && ok(r[c].floorOff))) ? 'grey dots: the noise in the products’ lobes, generator off · ' : '') + rows.length + (across ? ' frequencies' : ' levels') + (res.stopped ? ' · stopped: ' + res.stopped : '');
    return M;
  }

  // What the output impedance does to the response into a loudspeaker: dB against res.speaker.refHz (1 kHz, or the nearest
  // frequency the sweep and the curve reach), the loudspeaker's |Z| faint behind; null beyond an imported curve's range.
  function spkModel(res) {
    const g = res.graph, f = g.f || [], chans = ['L', 'R'].filter((c) => g[c] && g[c].spk);
    if (!chans.length || !res.speaker) return null;
    const vals = [0];
    chans.forEach((c) => g[c].spk.forEach((v) => { if (ok(v)) vals.push(v); }));
    const lo = f[0] / 1.15, hi = f[f.length - 1] * 1.15;
    const M = { kind: 'zoutspk', x: logAxis(lo, hi), y: fitAxis(vals, 0.1, { fmt: sgFmt }), xUnit: 'Hz', yUnit: 'dB against ' + QA.hzShort(res.speaker.refHz || 1000), series: [], markers: [] };
    M.series.push({ type: 'line', pts: [[lo, 0], [hi, 0]], color: '--text-3', width: 1, dash: [3, 4] });
    if (g.spkZ) {                                                   // the loudspeaker's own impedance, scaled into the plot: its shape is what the response follows
      const zl = g.spkZ.map((v) => (ok(v) && v > 0 ? Math.log10(v) : null)), zk = zl.filter((v) => v !== null);         // null: beyond an imported curve's range
      const z0 = Math.min.apply(null, zk), z1 = Math.max.apply(null, zk);
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, zl[i] === null ? null : M.y.lo + (M.y.hi - M.y.lo) * (0.06 + 0.5 * (z1 > z0 ? (zl[i] - z0) / (z1 - z0) : 0))]), color: '--text-3', width: 1, alpha: 0.6 });
    }
    chans.slice().reverse().forEach((c) => { if (chOn(c)) M.series.push({ type: 'line', pts: f.map((x, i) => [x, g[c].spk[i]]), color: chColor(c), width: 1.9, dots: true }); });
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let i = 0;
      f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[i] / fx))) i = k; });
      const parts = [{ t: QA.hz(f[i]) + (g.spkZ ? ' · the loudspeaker ' + m(g.spkZ[i], 1) + ' Ω' : ''), head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + sg(g[c].spk[i], 2) + ' dB · Zout ' + m(g[c].mag[i], 3) + ' Ω', color: chColor(c) }); });
      return { x: f[i], parts };
    };
    M.title = 'Response into ' + res.speaker.name;
    M.hint = 'worked out from the output impedance measured: Zs ÷ (Zs + Zout), against its value at ' + QA.hzShort(res.speaker.refHz || 1000) + (res.graph.spkZ && res.graph.spkZ.some((v) => !ok(v)) ? ' · nothing beyond the range the imported curve covers' : '') + ' · the faint line is the loudspeaker’s impedance, to its own scale';
    M.chip = chans.map((c) => { const x = res.channels[c].spk; return c + ' ' + sg(x.max, 2) + ' dB at ' + QA.hzShort(x.maxAt) + ' to ' + sg(x.min, 2) + ' dB at ' + QA.hzShort(x.minAt); }).join(' · ') + ' · no loudspeaker is connected: this is a prediction';
    return M;
  }

  function zoutModel(res, S) {
    if (S.show === 'Into a loudspeaker') return res.side === 'input' ? null : spkModel(res);
    if (res.side === 'input' && S.show === 'Damping factor') return null;
    const g = res.graph, f = g.f || [];
    const chans = ['L', 'R'].filter((c) => g[c]);
    const view = S.show || 'Impedance';
    const logy = view === 'Impedance' || view === 'Damping factor';
    const key = { Impedance: 'mag', 'Damping factor': 'df', Phase: 'phase', 'R and X': 'r' }[view];
    const vals = [];
    chans.forEach((c) => { vals.push(...g[c][key]); if (view === 'R and X') vals.push(...g[c].x); });
    const y = logy ? logVals(vals, view === 'Impedance' ? ohmFmt : (v) => String(+v.toPrecision(3))) : fitAxis(vals, view === 'Phase' ? 2 : 0.01, { fmt: view === 'Phase' ? degFmt : sgFmt });
    const lo = f.length ? f[0] / 1.15 : 20, hi = f.length ? f[f.length - 1] * 1.15 : 20000;
    const M = { kind: 'zout', x: logAxis(lo, hi), y, xUnit: 'Hz', yUnit: { Impedance: 'Ω', 'Damping factor': 'DF', Phase: 'degrees', 'R and X': 'Ω' }[view], series: [], markers: [] };
    const yv = (v) => (logy ? (ok(v) && v > 0 ? Math.log10(v) : null) : v);
    chans.slice().reverse().forEach((c) => {
      if (!chOn(c)) return;
      if (view === 'R and X') M.series.push({ type: 'line', pts: f.map((x, i) => [x, g[c].x[i]]), color: chColor(c), width: 1.3, dash: [5, 4] });
      M.series.push({ type: 'line', pts: f.map((x, i) => [x, yv(g[c][key][i])]), color: chColor(c), width: 1.9, dots: true });
    });
    const fmtV = (c, i) => (view === 'Impedance' ? ohmFmt(g[c].mag[i]) + ' Ω, ' + sg(g[c].phase[i], 1) + '°'
      : view === 'Damping factor' ? 'DF ' + m(g[c].df[i], 2) : view === 'Phase' ? sg(g[c].phase[i], 2) + '°' : 'R ' + m(g[c].r[i], 4) + ' Ω, X ' + sg(g[c].x[i], 4) + ' Ω');
    M.cursor = (t) => {
      if (!f.length) return null;
      const fx = M.x.inv(t);
      let i = 0;
      f.forEach((x, k) => { if (Math.abs(Math.log(x / fx)) < Math.abs(Math.log(f[i] / fx))) i = k; });
      const parts = [{ t: QA.hz(f[i]), head: true }];
      chans.forEach((c) => { if (chOn(c)) parts.push({ t: c + ' ' + fmtV(c, i), color: chColor(c) }); });
      return { x: f[i], parts };
    };
    const inp = res.side === 'input';
    M.title = { Impedance: inp ? 'Input impedance' : 'Output impedance', 'Damping factor': 'Damping factor', Phase: (inp ? 'Input' : 'Output') + ' impedance, phase', 'R and X': 'Resistance and reactance' }[view];
    M.hint = (logy ? 'log scale' : view === 'Phase' ? (inp ? 'negative: capacitive' : 'positive: inductive') : 'R solid, X dashed') + ' · log frequency' + (view === 'Damping factor' ? ' · against ' + res.nominal + ' Ω' : '');
    M.chip = inp ? 'direct, then through ' + QA.ohms(res.rs || res.rsTotal) + ' in series' + (res.rs && res.rsTotal && res.rsTotal !== res.rs ? ', each leg' : '') + ' · ' + f.length + ' tones each · read at the device’s output' : res.loads.map((x) => (x > 0 ? x + ' Ω' : 'no load')).join(' then ') + ' · ' + f.length + ' tones each';
    return M;
  }

  // the marker open on the page's graph: the one opened on this run, mode, view and tone (QA.S.ui.mkAt), never another's
  const mkOpen = (page) => (QA.S.ui.mk && (QA.S.ui.mkAt || '') === (QA.present && QA.present.of(page) ? QA.present.key(page) : '') ? QA.S.ui.mk : null);
  QA.markerAt = (page) => { QA.S.ui.mkAt = QA.present && QA.present.of(page) ? QA.present.key(page) : ''; };
  QA.markerOpen = mkOpen;
  // Pins: readings left on the graph, per page and view (the x they were put at); at most four.
  // (a spectrogram drawn time across pins times, not frequencies: its pins kept apart, those made frequency across, as
  // earlier versions drew it, under the key they always had)
  const pinKey = (page) => page + ':' + QA.viewLabel(page) + (QA.present && QA.present.of(page) ? '|' + QA.present.key(page) : '')
    + (QA.viewLabel(page) === 'Spectrogram' && sgAcross((QA.settings() || {})[page]) ? '|time' : '');
  QA.pins = {
    list: (page) => ((QA.S.ui.pins || {})[pinKey(page)] || []),
    toggle(page, x, near) {
      const all = QA.S.ui.pins || (QA.S.ui.pins = {}), k = pinKey(page), cur = all[k] || [];
      const hit = cur.findIndex((p) => near(p));
      all[k] = hit >= 0 ? cur.filter((_, i) => i !== hit) : cur.concat([x]).slice(-4);
    },
    remove(page, n) { const all = QA.S.ui.pins || {}, k = pinKey(page); all[k] = (all[k] || []).filter((_, i) => i !== n); },
    // the difference between the first two, in words
    delta(page, M) {
      const p = QA.pins.list(page);
      if (p.length < 2 || !M || !M.cursor) return '';
      const save = QA.S.ui.snap;
      QA.S.ui.snap = false;
      let a = null, b = null;
      try { a = M.cursor(M.x.map(p[0])); b = M.cursor(M.x.map(p[1])); } catch (e) { a = b = null; }
      QA.S.ui.snap = save;
      if (!a || !b) return '';
      const out = [M.x.log ? 'ratio ' + m(b.x / a.x, 3) + ' (' + sg(Math.log2(b.x / a.x), 2) + ' octaves)' : 'Δ ' + sg(b.x - a.x, 3) + ' ' + (M.xUnit || '')];
      if (a.vals && b.vals) ['L', 'R'].forEach((c) => { if (ok(a.vals[c]) && ok(b.vals[c])) out.push(c + ' ' + sg(b.vals[c] - a.vals[c], 2) + ' dB'); });
      return 'Pins 1 to 2: ' + out.join(' · ');
    },
  };
  // What a zoomed spectrum's full-resolution data belongs to: the run's analysis and the box on show.
  // the spectrum's zoom of this page as it now stands (its run, mode, view and stimulus): never another tone's
  const spectrumZoom = (page) => { const suf = zoomSuffix(page); const k = Object.keys(QA.S.ui.zoom || {}).find((x) => x.indexOf(page + ':spectrum:') === 0 && (suf ? x.slice(-suf.length) === suf : x.indexOf('|') < 0) && (QA.S.ui.zoom[x] || []).length); return k ? QA.S.ui.zoom[k] : null; };
  QA.zoomDataKey = (page) => { const zs = spectrumZoom(page); const z = zs && zs[zs.length - 1]; return z ? JSON.stringify([QA.S.resultsKey[page], QA.present ? QA.present.key(page) : '', z.x0, z.x1]) : null; };
  QA.zoomBox = (page) => { const zs = spectrumZoom(page); return zs ? zs[zs.length - 1] : null; };

  // Zoom: each page and view keeps a stack of boxes, the last on show; Back pops one, Reset empties it.
  const zoomSuffix = (page) => (QA.present && QA.present.of(page) ? '|' + QA.present.key(page) : '');
  const zoomKey = (page, M) => page + ':' + (M ? M.kind + ':' + M.title : '') + zoomSuffix(page);
  // A spectrogram's zoom boxes and notes are kept as frequency and time (x the frequency, y the time, as earlier
  // versions drew it, so theirs read as they were made): drawn time across, each is turned round as it is drawn and as
  // it is made, and stays on the same frequencies and times either way round
  const sgTurned = (M) => !!(M && M.kind === 'spectrogram' && M.sgAcross);
  const turnBox = (b) => ({ x0: b.y0 === undefined ? null : b.y0, x1: b.y1 === undefined ? null : b.y1, y0: b.x0 === undefined ? null : b.x0, y1: b.x1 === undefined ? null : b.x1 });
  const turnNote = (a) => Object.assign({}, a, { x: a.y, y: a.x }, a.x2 !== undefined ? { x2: a.y2, y2: a.x2 } : {});
  QA.noteAxes = (M, a) => (sgTurned(M) ? turnNote(a) : a);           // a note as kept, in the axes drawn
  QA.noteKept = (M, a) => (sgTurned(M) ? turnNote(a) : a);           // a note in the axes drawn, as it is kept
  // a note being written: held as it will be kept from its first click (a spectrogram's as frequency and time), so the
  // orientation changed before Return keeps it where it was put; px, py its place on the canvas as drawn then
  QA.noteDraft = (page, M, d) => { QA.S.ui.annotDraft = Object.assign(QA.noteKept(M, d), { page, px: d.px, py: d.py }); };
  QA.zoom = {
    stack: (page, M) => (QA.S.ui.zoom || (QA.S.ui.zoom = {}))[zoomKey(page, M)] || [],
    push(page, M, box) { const z = QA.S.ui.zoom || (QA.S.ui.zoom = {}), k = zoomKey(page, M); (z[k] = z[k] || []).push(sgTurned(M) ? turnBox(box) : box); QA.S.ui.zoomRev = (QA.S.ui.zoomRev || 0) + 1; },
    back(page, M) { const s = QA.zoom.stack(page, M); s.pop(); QA.S.ui.zoomRev = (QA.S.ui.zoomRev || 0) + 1; },
    reset(page, M) { if (QA.S.ui.zoom) delete QA.S.ui.zoom[zoomKey(page, M)]; QA.S.ui.zoomRev = (QA.S.ui.zoomRev || 0) + 1; },
  };
  // A second y scale: `to` maps its values onto the first scale's, `from` back.
  const secondAxis = (lo, hi, from, to, unit, fmt) => Object.assign(linAxis(lo, hi, niceStep(hi - lo, 6), fmt), { from, to, unit });

  // Bode: the gain model with the phase model's traces laid over it, dashed, against a second scale on the right.
  function bodeModel(res, S, ovs, page) {
    const loop = res.graph.loop;                                  // (the run's own, as its cards give it)
    const mk = (view) => { const s2 = Object.assign({}, S, { view }); return loop ? loopBodeModel(res, s2) : frModel(res, s2, ovs, page); };
    const M = mk('Gain'), P = mk('Phase');
    if (!M || !P) return M;
    const a = M.y, b = P.y, k = (a.hi - a.lo) / (b.hi - b.lo);
    const to = (v) => a.lo + (v - b.lo) * k, from = (y) => b.lo + (y - a.lo) / k;
    P.series.forEach((s) => {
      if (s.type !== 'line' || s.color === '--danger' || s.color === '--text-3') return;
      M.series.push(Object.assign({}, s, { pts: s.pts.map((p) => [p[0], ok(p[1]) ? to(p[1]) : null]), dash: [6, 4], width: Math.max(1.2, (s.width || 1) - 0.5), dots: false }));
    });
    M.y2 = secondAxis(b.lo, b.hi, from, to, 'degrees', degFmt);
    const cg = M.cursor, cp = P.cursor;
    M.cursor = (t) => {
      const A = cg && cg(t), B = cp && cp(t);
      if (!A) return null;
      if (!loop && B) B.parts.slice(1).forEach((p) => A.parts.push(Object.assign({}, p, { t: p.t + ' phase' })));
      return A;
    };
    M.title = loop ? 'Loop gain, Bode' : 'Bode';
    M.hint = (loop ? 'loop gain in dB (solid, left) and its phase (dashed, right)' + (Object.keys(loop).some((c) => loopUntold((res.loop || {})[c])) ? loopTurned(res, Object.keys(loop)) : '') : 'gain in dB (solid, left) and phase in degrees (dashed, right)' + (S.norm === '1 kHz' && !frRef(res, S) ? ' · gain relative to ' + QA.hzShort(res.refHz || 1000) : '')) + ' · log frequency';
    return M;
  }

  function zoomed(page, M) {
    if (!M) return M;
    const st = QA.zoom.stack(page, M), z0 = st[st.length - 1];
    M.zoomDepth = st.length;
    if (!z0) return M;
    const z = sgTurned(M) ? turnBox(z0) : z0;            // (a spectrogram's box is kept as frequency and time)
    const axis = (a, lo, hi) => (a.mirror ? mirrorAxis(lo, hi, a.mirror, a.fmt) : a.log ? logAxis(lo, hi, a.fmt) : a.pct ? pctAxis(lo, hi) : linAxis(lo, hi, niceStep(hi - lo, 7), a.fmt));
    const fits = (a, lo, hi) => lo !== null && lo !== undefined && hi !== null && hi !== undefined && isFinite(lo) && isFinite(hi) && hi > lo && (!a.log || lo > 0);
    if (fits(M.x, z.x0, z.x1)) M.x = axis(M.x, z.x0, z.x1);
    if (fits(M.y, z.y0, z.y1)) {
      M.y = axis(M.y, z.y0, z.y1);
      if (M.y2) M.y2 = secondAxis(M.y2.from(z.y0), M.y2.from(z.y1), M.y2.from, M.y2.to, M.y2.unit, M.y2.fmt);
    }
    M.limit = null;                                  // the limit handle only on the full view
    M.zoomed = true;
    return M;
  }

  function model(page) {
    return zoomed(page, model0(page));
  }

  // A sweep while it runs: its points so far (QA.S.growing, from the job), one line a channel for each pass or curve.
  // The reading drawn is the one the page's view asks for where the sweep has it, else the sweep's main one (its first).
  function growingModel(G, S) {
    const first = G.points[0], chans = ['L', 'R'].filter((c) => G.points.some((p) => p[c]));
    const has = Object.keys(first[chans[0]] || first.L || first.R || {});
    const asked = { 'THD+N': 'thdn', THD: 'thd', Gain: 'gain', Phase: 'phase', Level: 'level', 'Output level': 'level', Linearity: 'gain' }[S.view || S.show];
    const any = (k) => G.points.some((p) => chans.some((c) => p[c] && ok(p[c][k])));         // a reading still under the noise at every point has nothing to draw
    const q = asked && has.indexOf(asked) >= 0 && any(asked) ? asked : has.find(any) || has[0];
    const info = G.readings[q] || { label: q, unit: '' };
    const traces = [];
    G.points.forEach((p) => { if (traces.indexOf(p.trace) < 0) traces.push(p.trace); });
    const xs = G.points.map((p) => p.x).filter(ok), vals = [];
    G.points.forEach((p) => chans.forEach((c) => { if (p[c] && ok(p[c][q])) vals.push(p[c][q]); }));
    const hz = G.unit === 'Hz';
    let x;
    if (hz) {
      // the whole sweep's span from the page's settings where it has one, so the axis stands still while the curve grows
      const lo = Math.min.apply(null, xs.concat(ok(S.start) && S.start > 0 ? [S.start] : ok(S.fStart) ? [S.fStart] : [])), hi = Math.max.apply(null, xs.concat(ok(S.stop) && S.stop > 0 ? [S.stop] : ok(S.fStop) ? [S.fStop] : []));
      x = logAxis(lo / 1.15, Math.max(hi, lo * 2) * 1.15);
    } else {
      x = fitAxis(xs, G.unit === 's' ? 10 : 6, { n: 8 });
    }
    const M = { kind: 'growing', growing: true, x, y: fitAxis(vals, q === 'gain' || q === 'level' ? 1 : q === 'phase' ? 10 : 20, q === 'phase' ? { fmt: degFmt } : q === 'gain' ? { fmt: sgFmt } : {}),
      xUnit: hz ? 'Hz' : G.unit === 's' ? 's' : 'dBV', yUnit: info.unit, series: [], markers: [] };
    traces.forEach((tr, k) => chans.forEach((c) => {
      if (!chOn(c)) return;
      const pts = G.points.filter((p) => p.trace === tr && p[c] && ok(p[c][q])).map((p) => [p.x, p[c][q]]);
      if (pts.length) M.series.push({ type: 'line', pts, color: chColor(c), width: 1.9, dots: true, dash: k % 2 ? [5, 4] : undefined, alpha: k > 1 ? 0.6 : 1 });
    }));
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let best = null;
      G.points.forEach((p) => { if (ok(p.x) && (best === null || Math.abs(M.x.map(p.x) - t) < Math.abs(M.x.map(best.x) - t))) best = p; });
      if (!best) return null;
      const parts = [{ t: (hz ? QA.hz(best.x) : G.unit === 's' ? QA.secs(best.x) : m(best.x, 1) + ' dBV') + (best.trace ? ' · ' + best.trace : ''), head: true }];
      chans.forEach((c) => { if (best[c] && ok(best[c][q])) parts.push({ t: c + ' ' + m(best[c][q], q === 'gain' || q === 'level' ? 3 : 1) + ' ' + info.unit, color: chColor(c) }); });
      return { x: best.x, parts, fx };
    };
    const against = hz ? 'frequency' : G.unit === 's' ? 'time' : 'level';
    M.title = info.label + ' vs ' + against + ', so far';
    M.hint = 'drawn as it is measured · ' + (hz ? 'log frequency' : G.unit === 's' ? 'seconds' : 'dBV at the generator');
    M.chip = G.points.length + ' point' + (G.points.length === 1 ? '' : 's') + (traces.length > 1 || traces[0] ? ' · ' + traces.map((tr, k) => tr + (k % 2 ? ' (dashed)' : '')).join(' · ') : '') + ' · the finished results come when the run ends';
    return M;
  }

  // What the graph says while its measurement runs: that it does, how far this measurement has got (its own steps, not the recipe's or the
  // sequence's), and that the run before is only put away. Over a sweep that is drawing itself it is a strip at the top.
  let busySince = null;            // when this window first saw the step that is running: {key, at}
  function busyHtml(job, growing) {
    const p = job.progress, waiting = job.state === 'waiting';
    const key = job.id + '/' + p.index + '/' + p.measurement + '/' + (job.cycle || 0);
    if (!busySince || busySince.key !== key || waiting) busySince = { key, at: Date.now() };
    // counted steps where the measurement has them (a stepped sweep, a search); otherwise the time it is expected to take, as its panel says
    const frac = p.n > 1 ? Math.min(QA.progressCount(p), p.n) / p.n : null;
    let est = null;
    try { est = frac === null ? QA.estimate(p.measurement) : null; } catch (e) { est = null; }
    const timed = frac === null && isFinite(est) && est > 0;
    const said = (QA.titles[p.measurement] || 'This measurement') + (p.message ? ' · ' + p.message : '') + (p.n > 1 ? (new RegExp(' of ' + p.n + '\\b').test(p.message || '') ? '' : ' · ' + QA.progressCount(p) + ' of ' + p.n) : timed ? ' · about ' + QA.secs(est) : '');     // (a message that counts for itself isn't counted twice)
    const fill = frac !== null ? `<span class="fill" style="width: ${(100 * frac).toFixed(1)}%"></span>`
      : timed ? `<span class="fill timed" style="animation-duration: ${est.toFixed(2)}s; animation-delay: -${((Date.now() - busySince.at) / 1000).toFixed(2)}s"></span>`
        : '<span class="fill" style="width: 30%"></span>';
    // (0.52.0) the Signal generator's one bar is the progress line's: the graph says what plays, without a second bar
    const bar = waiting || p.measurement === 'gen' ? '' : `<span class="track${frac === null && !timed ? ' indet' : ''}" role="progressbar" aria-label="This measurement’s progress"${frac === null ? '' : ` aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(100 * frac)}"`}>${fill}</span>`;
    return `<div class="plot-busy${growing ? ' strip' : ''}"><b>${waiting ? 'Measurement waiting for you' : 'Measurement in progress'}</b><span class="num">${QA.esc(said)}</span>${bar}`
      + (growing ? '' : `<span class="muted">${waiting ? 'See the banner above. ' : ''}Any earlier run of this page is hidden until this one ends, and comes back if this one is cancelled.</span>`) + `</div>`;
  }

  // A DAC run's page drawn from its presentation: one tone per graph. Its spectrum drawn from the raw capture (a display,
  // never a reading) by the one spectrum painter, the tone's harmonics marked from the run's own readings and its fitted
  // tones as stems where asked; where the raw capture is gone, what the run kept of that tone (the remainder floor and
  // fitted lines, the near view zoomed in, the log view on a log axis), named so; the other views, that tone's series.
  const PART_OF = (s, id, codes) => { const k = ':' + String(s.key || '') + ':'; return k.indexOf(':' + id + ':') >= 0 || !codes.some((c) => k.indexOf(':' + c + ':') >= 0); };
  // a view of a DAC run's own: from its views, or (an older run) from its procedures' series of that view
  const keptView = (res, name, p) => {
    const V = res.graph && res.graph.views && res.graph.views[name];
    if (V) return V;
    // (a view the presentation draws from the readings the run kept: a crosstalk sweep's at full level)
    const pv = p && (p.views || []).find((x) => x.id === name && Array.isArray(x.series));
    if (pv) return Object.assign({}, pv.axes || {}, { series: pv.series });
    const series = [];
    ((res.dac || {}).results || []).forEach((q) => (q.series || []).forEach((s) => { if (s && s.view === name) series.push(s); }));
    return series.length ? { title: name, series } : null;
  };
  // What a DAC page's graph draws, resolved once: the page's view, the tone, the raw capture's display of it or what the
  // run kept (the near view's finer points zoomed under its top, the log view on a log axis), the run's own view of
  // series drawn (`drawn`), the fitted tones. The painter draws it and every writer is asked for it (QA.graph.selection).
  const dacPick = (page, r, S) => {
    const P = QA.present, res = r.results, v = P.view(page);
    // (0.50.0) the IMD page's Three-tone spectrum: the three tones' part, whichever tone the other views show
    const three = page === 'imd' && v === 'three';
    const st = three ? ((r.present || {}).stimuli || []).find((x) => x.id === 'threetone') || null : P.stim(page);
    const spec = v === 'spectrum' || v === 'kept';
    const disp = (v === 'spectrum' || three) && st && r.display && r.display.spectrum && r.display.spectrum[st.id] || null;
    let drawn = v, zk = null;
    if (spec && !disp) {
      const zsk = QA.zoom.stack(page, { kind: 'dac', title: 'Spectrum' });
      zk = zsk.length ? zsk[zsk.length - 1] : null;
      const near = keptView(res, 'spectrum-near'), nearTop = near ? Math.max.apply(null, [0].concat((near.series || []).map((s) => Math.max.apply(null, (s.x || [0]).filter(ok))))) : 0;
      drawn = zk && near && zk.x1 <= nearTop ? 'spectrum-near' : S.fscale !== 'Linear' && keptView(res, 'spectrum-log') ? 'spectrum-log' : 'spectrum';
    } else if (spec) drawn = 'spectrum';
    return { v, st, disp, drawn, zk, kept: spec && !disp, fitted: !!disp && P.fitted(page) };
  };
  function presentDacModel(page, r, S, ovs) {
    const P = QA.present, res = r.results, p = r.present;
    const pick = dacPick(page, r, S), v = pick.v, st = pick.st;
    if (!v) return null;
    const codes = (p.stimuli || []).map((s) => s.id);
    const viewOf = (name) => keptView(res, name, p);
    const only = (name) => { const V = viewOf(name); return V ? Object.assign({}, res, { graph: Object.assign({}, res.graph || {}, { views: Object.assign({}, (res.graph || {}).views || {}, { [name]: Object.assign({}, V, { series: (V.series || []).filter((s) => !st || PART_OF(s, st.id, codes)), align: ((p.views || []).find((x) => x.id === name) || {}).align, places: ((p.views || []).find((x) => x.id === name) || {}).places }) }) }) }) : res; };
    // overlays of another run and a second pane are not drawn on a DAC run's page: each said so in the legend
    const leftOut = (M) => { if (M && ovs && ovs.length) M.ovLeftOut = ovs.map((o) => ({ id: o.id, why: 'not drawn on one tone of a DAC run' })); return M; };
    // (a DAC sweep's views: an earlier sweep is laid on where both runs have the view, model0 does it)
    if (SWEEP_PAGES.indexOf(page) >= 0 && v !== 'spectrum' && v !== 'kept') return genericModel(page, only(v), v);
    if (!(v === 'three' && pick.disp) && ((v !== 'spectrum' && v !== 'kept') || !((P.viewOf(page) || {}).per))) {
      // every view from the run's own series of it (an older run's from its procedures'), the tone's alone where one is
      // chosen; a spectrum the run kept of no one tone, whole
      const M = genericModel(page, only(v), v);
      if (M && st && v === 'density') M.title += ' · ' + st.name;
      // (the three tones' capture not saved, or being read: their products as the run saved them, each a stem in dB)
      if (M && v === 'three') M.hint = (st ? st.name + ' · ' : '') + (QA.readingOf(page, 'spectrum') ? 'its products as saved, drawn until the raw capture is read'
        : 'its products as saved, each a stem in dB against the three tones: the raw capture was not saved, so no spectrum is drawn') + ' · ' + M.hint;
      return leftOut(M);
    }
    if (!st) return null;
    const disp = pick.disp;
    if (disp) {
      // the tone's figures as the run recorded them at that tone (present's `tones`: the one lookup), for the markers and
      // the head: THD+N and each harmonic in dBc, each with the procedure that read it, its bound and its reason
      const fig = (id) => ((p.tones || {})[st.id] || {})[id] || null;
      const chans = {};
      ['L', 'R'].forEach((c) => {
        const at = (f) => (f ? f.per[c] || f.per.LR || null : null);
        const hs = [];
        for (let n = 2; n <= 10; n++) {
          const x = at(fig('h' + n));
          if (!x) continue;
          const dbc = x.value !== null && x.value !== undefined && !x.bound ? x.value : null;
          hs.push({ n, hz: n * disp.toneHz, dbc: dbc === null ? (x.bound === '<' ? x.value : null) : dbc, dbv: dbc === null ? null : (st.level ? st.level.value : 0) + dbc, floorDbc: x.bound === '<' ? x.value : null });
        }
        chans[c] = { fundamental: st.level ? st.level.value : null, harmonics: hs };
      });
      // (0.50.0) the three tones of a DAC's Intermodulation run, in the view Three-tone spectrum: each tone and each
      // product read alone marked as the analogue Three-tone result marks them, at their levels in the unit the capture
      // is drawn in (present's `three`: dBFS where the run fitted the DAC's full scale, else dBV)
      const T3 = v === 'three' && p.three && st.id === p.three.stimulus && p.three.channels && (p.three.hz || []).length === 3 ? p.three : null;
      const U3 = T3 ? T3.unit || disp.unit || 'dBFS' : 'dBFS';
      if (T3) ['L', 'R'].forEach((c) => { const x = T3.channels[c]; chans[c] = x ? { tone1: x.tone1, tone2: x.tone2, tone3: x.tone3, harmonics: [],
        products: (x.products || []).map((q) => Object.assign({}, q, { dbv: q.level })) } : null; });
      if (T3 && !chans.L) delete chans.L;
      if (T3 && !chans.R) delete chans.R;
      // (0.52.0) each other signal of a DAC's Intermodulation run, in its Spectrum view, by the same painter: a pair's two
      // tones and each product read clear of the floor marked as the analogue two-tone result marks them (present's
      // `pairs`: the products as the run read them, in dB against the higher-frequency tone), at their place on the
      // drawn columns; the multitone drawn whole, its tones too many to mark
      const PR2 = page === 'imd' && v === 'spectrum' && p.pairs && p.pairs[st.id] && (p.pairs[st.id].hz || []).length === 2 ? p.pairs[st.id] : null;
      const MT = page === 'imd' && v === 'spectrum' && st.kind === 'multitone';
      const atCol = (c, f) => { const j = colOf(disp, f); return ok(f) && j >= 0 && j < disp.cols ? disp[c + 'mx'][j] / 10 : null; };
      if (PR2) ['L', 'R'].forEach((c) => { const x = PR2.channels[c]; chans[c] = x ? { tone1: atCol(c, PR2.hz[0]), tone2: atCol(c, PR2.hz[1]), harmonics: [],
        products: (x.products || []).map((q) => Object.assign({}, q, { dbv: ok(q.db) && !q.bound ? atCol(c, q.hz) : null })) } : null; });
      if (PR2 && !chans.L) delete chans.L;
      if (PR2 && !chans.R) delete chans.R;
      if (MT) ['L', 'R'].forEach((c) => { chans[c] = { harmonics: [] }; });
      const pseudo = Object.assign({ graph: { spectrum: disp }, channels: chans, fundamentalHz: disp.toneHz, window: disp.window, averages: disp.averages },
        T3 ? { std: 'Three-tone', f1: T3.hz[0], f2: T3.hz[1], f3: T3.hz[2] } : PR2 ? { std: 'Pair', f1: PR2.hz[0], f2: PR2.hz[1] } : MT ? { std: 'Multitone' } : {});
      const M = spectrumModel(PR2 || MT ? 'imd' : page, pseudo, Object.assign({}, S, { peak: 'Off', units: 'V' }), []);
      // (titled as the analogue spectrum is: one zoom for the page's spectrum, kept from tone to tone)
      M.hint = st.name + ' · ' + (T3 ? U3 : disp.unit || 'dBFS') + ' per bin, for display only · ' + (disp.lin ? 'linear frequency · ' : 'log frequency · ') + QA.termChoice('thd', 'win', disp.window) + ' window · ' + disp.points + ' points' + (disp.averages > 1 ? ', ' + disp.averages + ' averages, power' : '');
      const th = fig('thdn');
      const thText = th ? th.name + ' ' + Object.keys(th.per).map((c) => (c === 'LR' ? '' : c + ' ') + th.per[c].text).join(', ') : '';
      // each harmonic as its cell says it (a bound rounded outward, as the run gave it), never rounded again here
      const ht = (n, c) => { const f = fig('h' + n), x = f ? f.per[c] || f.per.LR : null; return x ? String(x.text || '—').replace(/ dBc$/, '') : null; };
      // a channel's four said once where they are all the same ("H2 to H5 < −151"), and both channels once where alike
      const hsOf = (c) => { const v = [2, 3, 4, 5].map((n) => ht(n, c)).filter((x) => x !== null); return !v.length ? '—' : v.every((x) => x === v[0]) ? 'each ' + v[0] : v.join(', '); };
      const hsText = hsOf('L') === hsOf('R') ? 'L and R ' + hsOf('L') : ['L', 'R'].map((c) => c + ' ' + hsOf(c)).join(' · ');
      M.chip = T3 ? st.name + ' · each product read alone and clear of the floor is marked dN (its order) · click one for its details'
        : PR2 ? st.name + ' · the two tones marked · each product clear of the floor is marked dN (its order) · click one for its details'
        : MT ? st.name + ' · drawn from the raw capture; its tones are too many to mark · Multitone TD+N vs frequency reads the gaps between them'
        : st.name + (thText ? ' · ' + thText : '') + (chans.L.harmonics.length ? ' · harmonics H2 to H5, dBc · ' + hsText : ' · its harmonics not read on their own at this tone');
      if (P.fitted(page)) {
        const V = viewOf('spectrum');
        ((V && V.series) || []).filter((s) => s.kind === 'stem' && PART_OF(s, st.id, codes) && (!(s.channel === 'L' || s.channel === 'R') || chOn(s.channel))).forEach((s) => {
          const up = [];
          s.x.forEach((x, i) => { if (ok(x) && ok(s.y[i])) up.push([x, M.y.lo], [x, s.y[i]], [x, null]); });
          M.series.push({ type: 'line', pts: up, color: chColor(s.channel), width: 1.2, dash: [3, 2] });
        });
        M.chip += ' · dashed stems: the fitted tones';
      }
      // a marker's card: the tone's own figure cells (bounds and reasons as the run gave them), never the run's first tone
      const cellText = (f, c) => { const x = f ? f.per[c] || f.per.LR : null; return !x ? 'not read at this tone' : (x.text || '—') + (x.why ? ' (' + x.why + ')' : ''); };
      M.markerWords = (mk) => {
        if (PR2 && /^t[12]$/.test(mk.id)) {
          const j = +mk.id[1], U2 = disp.unit || 'dBFS';
          return { title: j === 1 ? 'The lower tone' : 'The upper tone', sub: QA.hz(PR2.hz[j - 1]),
            rows: ['L', 'R'].filter((c) => chans[c]).map((c) => ({ c, t: ok(chans[c]['tone' + j]) ? m(chans[c]['tone' + j], 1) + ' ' + U2 : 'not drawn here' })),
            note: 'Its level as drawn from the raw capture' + (U2 === 'dBFS' ? ', against the DAC’s full scale' : ', in dBV: the run did not find the DAC’s full scale') + '. The products are read against ' + PR2.reference + '.' };
        }
        if (PR2 && mk.id[0] === 'p') {
          const k = parseInt(mk.id.slice(1), 10), p0 = (chans.L || chans.R).products[k];
          return { title: 'Product ' + p0.name + ', order ' + p0.order, sub: QA.hz(p0.hz),
            rows: ['L', 'R'].filter((c) => chans[c]).map((c) => { const q = chans[c].products[k]; return { c, t: !q ? 'not read' : ok(q.db) && !q.bound ? m(q.db, 1) + ' dB' : ok(q.db) ? 'below the noise, <\u2009' + m(QA.roundOut(q.db, 0, true), 0) + ' dB' : q.why || 'not read' }; }),
            note: 'f1 and f2 are the lower and upper tone; dB against ' + PR2.reference + ', as Products, pair by pair gives it.' };
        }
        if (T3 && /^t[123]$/.test(mk.id)) {
          const j = +mk.id[1];
          return { title: ['The lower tone', 'The middle tone', 'The upper tone'][j - 1], sub: QA.hz(T3.hz[j - 1]),
            // (a tone whose card the run withheld: no figure, the card's cause)
            rows: ['L', 'R'].filter((c) => T3.channels[c]).map((c) => { const x = T3.channels[c], held = (x.tonesWithheld || {})['tone' + j];
              return { c, t: held ? held : ok(x['tone' + j]) ? m(x['tone' + j], 1) + ' ' + U3 : 'not read' }; }),
            note: 'Its level as it came back' + (U3 === 'dBFS' ? ', against the DAC’s full scale' : ', in dBV: the run did not find the DAC’s full scale') + '. The products are read against ' + (T3.reference || 'the three tones') + '.' };
        }
        if (T3 && mk.id[0] === 'p') {
          const k = parseInt(mk.id.slice(1), 10), p0 = (T3.channels.L || T3.channels.R).products[k];
          return { title: 'Product ' + p0.name + ', order ' + p0.order, sub: QA.hz(p0.hz),
            // (a channel whose totals the run withheld: no product's figure, the cards' cause)
            rows: ['L', 'R'].filter((c) => T3.channels[c]).map((c) => { const q = T3.channels[c].products[k]; return { c, t: T3.channels[c].withheld ? T3.channels[c].withheld : q && ok(q.dbc) ? m(q.dbc, 1) + ' dB' + (ok(q.level) ? ' · ' + m(q.level, 1) + ' ' + U3 : '') : 'below the noise' + (q && ok(q.boundDbc) ? ', <\u2009' + m(QA.roundOut(q.boundDbc, 0, true), 0) + ' dB' : '') }; }),
            note: 'f1, f2 and f3 are the lower, middle and upper tone; dB against ' + (T3.reference || 'the three tones') + '.' + (p0.hum ? ' ' + p0.hum[0].toUpperCase() + p0.hum.slice(1) + ': it may include hum.' : '') };
        }
        if (mk.id === 'tone') {
          const tn = fig('thdn');
          return { title: 'The tone', sub: st.name + (disp.toneHz ? ' · ' + QA.hz(disp.toneHz) : ''), rows: ['L', 'R'].map((c) => ({ c, t: tn ? 'THD+N ' + cellText(tn, c) : 'THD+N not read at this tone' })), note: 'The tone played from the DAC, its spectrum drawn from the raw capture.' + (tn ? ' THD+N as ' + tn.procedure + ' read it.' : '') };
        }
        const n = parseInt(String(mk.id).slice(1), 10), h = fig('h' + n);
        return { title: 'H' + n, sub: QA.hz(n * disp.toneHz), rows: ['L', 'R'].map((c) => ({ c, t: cellText(h, c) })), note: 'Its level against the tone as ' + (h ? h.procedure : 'the run') + ' read it at ' + st.name + '.' };
      };
      M.presentKey = P.key(page);
      return leftOut(M);
    }
    // what the run kept, under its true name: the remainder floor and fitted lines (the near view's finer points when
    // zoomed under its top, the log view on a log axis)
    const zk = pick.zk, name = pick.drawn;
    const M = genericModel(page, only(name), name);
    if (!M) return null;
    M.title = 'Spectrum';                             // one spectrum, its log axis a way of drawing it, never a view of its own
    // (a tone whose raw capture is being read: what the run kept meanwhile, never "not kept")
    const why = v !== 'spectrum' ? ', as the run saved them' : QA.readingOf(page, 'spectrum') ? ', drawn until its raw capture is read'
      : ': the raw capture was not saved, so the noise left after the fitted tones is drawn, each tone a stem';
    M.hint = st.name + ' · fitted signal and residual' + why + ' · ' + M.hint;
    if (zk) {
      let n = 0;
      M.series.forEach((s) => (s.pts || []).forEach((pt) => { if (pt && ok(pt[0]) && ok(pt[1]) && pt[0] >= zk.x0 && pt[0] <= zk.x1) n++; }));
      if (n < 40) M.hint += ' · zoomed past the saved points: ' + n + ' of them here, none finer saved';
    }
    return leftOut(M);
  }

  // What the page's graph draws, as one object every writer is given whole (a picture, a report, its CSV): the run, its
  // analysis mode, the view of the run drawn, and on a DAC run's page the tone, the raw capture or what the run kept,
  // the fitted tones and the channels on show; the overlays actually drawn (none on a DAC run's page). The zoom is the
  // drawn graph's own (the picture adds it).
  const selectionOf = (page, r, S, drawnOverlays) => {
    const P = QA.present, pres = P && P.of(page);
    // the view by its id, one spelling (plots.VIEW_MAP's: "Waveform" is "waveform"); the channels on show, both sources
    const label = QA.isGeneric(r.results) ? QA.graph.dacView(page) || QA.viewLabel(page) : QA.viewLabel(page);
    const sel = { page, runId: r.runId, view: (CAPABLE_VIEW_MAP[page] || DAC_VIEW_MAP[page] || {})[label] || label, overlays: drawnOverlays || [],
      channels: (chOn('L') ? 'L' : '') + (chOn('R') ? 'R' : '') };
    if (pres) sel.analysis = pres.mode.analysis;
    if (pres && pres.source === 'dac') {
      const d = dacPick(page, r, S);
      Object.assign(sel, { view: d.drawn, stimulus: d.st ? d.st.id : null, kept: d.kept, fitted: d.fitted, overlays: [] });
    }
    return sel;
  };

  const SWEEP_PAGES = ['tvf', 'tvl', 'xtalk'];
  // Runs laid under the graph: the same model made from each other run (mk(o): {M} or {why}), its data lines laid under
  // this one's in the overlay's colour and dashes. The scales stay this run's, and so do the units: a view that picks its
  // unit by size or length (mV or µV, seconds or minutes) may have picked another for the other run, so its points are
  // converted; one that can't be (another quantity) is left off, and the legend says why (M.ovLeftOut). The ids drawn.
  function layUnder(M, ovs, mk) {
    const under = [], left = (M.ovLeftOut || []).slice(), drawn = [];
    ovs.forEach((o, k) => {
      const got = mk(o) || {}, Mo = got.M;
      if (!Mo || Mo.kind !== M.kind) { left.push({ id: o.id, why: got.why || 'this view has no lines to lay on' }); return; }
      const kx = unitRatio(Mo.xUnit, M.xUnit), ky = unitRatio(Mo.yUnit, M.yUnit);
      if (kx === null || ky === null) { left.push({ id: o.id, why: ky === null ? 'in ' + Mo.yUnit + ', not ' + M.yUnit : 'against ' + Mo.xUnit + ', not ' + M.xUnit }); return; }
      const scale = (v, k2) => (ok(v) ? v * k2 : v);
      let found = 0;
      Mo.series.forEach((s) => {
        // a data line: a channel's (at the width a channel's line is drawn), or one a model marks as data (s.data:
        // 'L', 'R' or 'pair', e.g. a balance, or an outline drawn thinner); never a reference, limit or faint extra
        const chan = s.data || (s.color === '--trace-l' ? 'L' : s.color === '--trace-r' ? 'R' : null);
        if (!chan || (s.type !== 'line' && s.type !== 'cols') || (!s.data && (s.width || 1) < 1.3)) return;
        if (s.type === 'cols' && (kx !== 1 || ky !== 1)) return;                 // columns are dB: never converted
        found++;
        if (chan !== 'pair' && !chOn(chan)) return;
        const pts = s.pts && (kx !== 1 || ky !== 1) ? s.pts.map((p) => [scale(p[0], kx), scale(p[1], ky)]) : s.pts;
        under.push(Object.assign({}, s, { pts, color: OVC[k % 4], width: chan === 'R' ? 1 : 1.2, dash: OVD[k % 4], alpha: chan === 'R' ? 0.5 : 1, dots: false, ring: false }));
      });
      if (!found) left.push({ id: o.id, why: 'this view has no lines to lay on' });
      else drawn.push(o.id);
    });
    M.series = under.concat(M.series);
    if (left.length) M.ovLeftOut = left;
    // (the caption names what an earlier run is drawn as: never mistaken for a reference line of the run on show)
    if (drawn.length && M.chip) M.chip += ' · ' + (drawn.length === 1 ? 'an earlier run' : drawn.length + ' earlier runs') + ' dashed, in the legend’s colour';
    return drawn;
  }

  QA.graphReading = (page, M) => {
    const lin = ((QA.settings() || {})[page] || {}).fscale === 'Linear';
    // (a read held while a measurement captures: said to wait, never "reading" while nothing is read)
    const sp = QA.readingOf(page, 'spectrum'), ax = QA.readingOf(page, 'axis'), zm = QA.readingOf(page, 'zoom');
    const first = (x) => (x && x.state === 'held' ? 'Waits for the measurement to finish, then reads the recording ' : 'Reading the recording ');
    if (sp) return first(sp) + 'for this tone’s spectrum… what the run saved is drawn meanwhile';
    if (ax) return first(ax) + 'to draw the spectrum on a ' + (lin ? 'linear' : 'log') + ' axis…';
    if ((QA.zoomReading && QA.zoomReading(page)) || zm) return first(zm) + 'for every bin of the stretch zoomed into… the coarser columns meanwhile';
    return '';
  };

  function model0(page, view, cvId) {
    const settings = QA.settings();
    if (!settings || !QA.isMeas(page)) return null;
    const grow = QA.S.growing;
    if (grow && grow.meas === page && grow.points.length && !view) return growingModel(grow, settings[page]);
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live ? live : QA.S.results[page];
    const res = r ? r.results : null;
    if (!res) return null;
    // (the check page with its run let go, the reply still on its way: never the run let go drawn)
    if (!live && page === 'dac' && r.runId && !((QA.S.server || {}).current || {})[page]) return null;
    // (a run shown as measured: drawn with the external gain it was measured through, QA.drawSettings)
    const S0 = live ? settings[page] : QA.drawSettings(page, r);
    const S = view ? Object.assign({}, S0, { view }) : S0;       // a second pane: another view of the same run
    const ovIds = (QA.S.server.overlays[page] || []);
    // an overlay is drawn only with the analysis its legend names: fetched for the page as it is set now (never one
    // fetched before a change, while the new one is on its way: main.js marks it `loading` till then)
    const ovs = ovIds.map((id) => QA.S.overlayData[id]).filter((o) => o && o.res && o.page === page && !live && !o.loading && !o.waitRead);
    if (!live && QA.present && QA.present.dac(page)) {
      if (view) return null;                         // a second pane: not drawn beside one tone of a DAC run
      const sweep = SWEEP_PAGES.indexOf(page) >= 0 && ['spectrum', 'kept'].indexOf(QA.present.view(page)) < 0;
      const D = presentDacModel(page, r, S, sweep ? [] : ovIds.map((id) => ({ id })));
      let drawn = [];
      if (D && sweep && ovs.length) {
        // an earlier DAC sweep on the same view: its curves under this one's where the two share the view and its units;
        // where they can't be compared, the legend says why
        const v = QA.present.view(page);
        drawn = layUnder(D, ovs, (o) => {
          if (!QA.isGeneric(o.res)) return { why: 'not a DAC run' };
          const V = keptView(o.res, v);
          // (a view the window draws from a run's presentation, the full-level crosstalk: an earlier run's is not to hand)
          if (!V && v === 'crosstalk-full') return { why: 'an earlier run’s results at full level are not laid under this one' };
          if (!V) return { why: 'that run has no view “' + ((D.title || v)) + '”' };
          // (its view as the run kept it: an older run's from its procedures' series, as the run on show's is drawn; the
          // level chosen for the run on show, where the other run has it, else every one it has)
          const st = QA.present.stim(page), codes = ((r.present || {}).stimuli || []).map((x) => x.id);
          const mine = st ? (V.series || []).filter((x) => PART_OF(x, st.id, codes)) : V.series || [];
          // (the level chosen, or nothing: a sweep at another level is never drawn under this one's choice)
          if (st && !mine.length) return { why: 'that run has no sweep at ' + st.name };
          const V2 = st ? Object.assign({}, V, { series: mine }) : V;
          const Mo = genericModel(page, Object.assign({}, o.res, { graph: Object.assign({}, o.res.graph || {}, { views: Object.assign({}, (o.res.graph || {}).views || {}, { [v]: V2 }) }) }), v);
          return Mo ? { M: Mo } : { why: 'that run has nothing to draw in this view' };
        });
      }
      if (D) { D.selection = selectionOf(page, r, S, drawn); D.ovDrawn = drawn; }   // (a picture of it draws none yet)
      return D;
    }
    if (QA.isThd(page) && S.view === 'X–Y') return xyModel(res, cvId);
    const M = dispatch(page, res, S, ovs, cvId);
    // the views drawn from the signal itself take no External gain off (only the spectrum and Bands do): with one typed, said
    if (M && S.extGain && (QA.isThd(page) || page === 'noise') && ['wave', 'hum', 'residual', 'envelope', 'spectrogram'].indexOf(M.kind) >= 0) M.hint = (M.hint ? M.hint + ' · ' : '') + 'at the analyzer’s inputs, no DUT gain taken off';
    // Graphs that don't draw overlays themselves take them here: the same model made from the other run, its data lines
    // laid under this one's in the overlay's colour and dashes. The scales stay this run's, and so do the units: a view
    // that picks its unit by size or length (mV or µV, seconds or minutes) may have picked another for the other run, so
    // its points are converted; one that can't be (another quantity) is left off, and the legend says so (M.ovLeftOut).
    if (M && ovs.length && !M.ownOverlays && !view) layUnder(M, ovs, (o) => { let Mo = null; try { Mo = dispatch(page, o.res, S, [], cvId); } catch (e) { Mo = null; } return { M: Mo }; });
    if (M && !live && !view && r.runId) M.selection = selectionOf(page, r, S, ovs.map((o) => o.id).filter((id) => !(M.ovLeftOut || []).some((x) => x.id === id)));
    if (M && !view) M.ovDrawn = ovs.map((o) => o.id).filter((id) => !(M.ovLeftOut || []).some((x) => x.id === id));    // (the legend's)
    return M;
  }

  // -- a DAC's generic result [design 12.4, 12.7]: any view of res.graph.views, drawn from its series ------------------------------
  // The view on show is the one app/plots.py draws for the report and a PNG under the same settings (plots.view_setting,
  // default_view, then generic_view): the page's view setting's label names a view through plots.VIEW_MAP (copied here for
  // the DAC's pages, checked against it by tests/test_dac_window_pages.py); the result's view of that name where it has
  // it; else, on a DAC-capable page, the result's first view; on a DAC-only page none ("Nothing to draw", or the dac
  // page's path checks in words). A view chosen in the graph's head (QA.S.ui.dacView) is drawn while the setting stays
  // as it was when it was chosen. Kinds line, stem, points and band; log x where the view or a series asks;
  // roles as app.dacviews.draw styles them: measured solid in its channel's colour, as sent dashed, the analyzer dotted,
  // a limit as the graph's limits are drawn, a reference thin and dashed.
  const DAC_VIEW_MAP = {
    dac: { Checks: 'checks', Levels: 'levels', Compression: 'compression', Spectrum: 'spectrum', Clock: 'clock' },
    nmod: { 'Signal modulation': 'sigmod', 'Noise modulation': 'noisemod' },
    oob: { Spectrum: 'spectrum', Images: 'images', Filter: 'filter', Impulse: 'impulse', Peaks: 'peaks' },
    lowlevel: { Waveform: 'waveform', Staircase: 'staircase', Offsets: 'offsets', Autocorrelation: 'autocorr', Spectrum: 'spectrum' },
    jtest: { Spectrum: 'spectrum', Sidebands: 'sidebands', Skirt: 'skirt' },
    impulse: { Envelope: 'envelope', 'Envelope, linear time': 'envelopeLinear', Impulse: 'impulseResponse', Step: 'stepResponse' },
  };
  QA.DAC_VIEW_MAP = DAC_VIEW_MAP;
  // plots.VIEW_MAP for the pages that take a digital source too (settings.DAC_CAPABLE): "" for a page with one view
  const CAPABLE_VIEW_MAP = {
    thd: { Spectrum: 'spectrum', Bands: 'bands', Waveform: 'waveform', Residual: 'residual', 'X–Y': 'xy', Transfer: 'transfer', Envelope: 'envelope', Spectrogram: 'spectrogram' },
    noise: { Spectrum: 'spectrum', Bands: 'bands', Waveform: 'waveform', Hum: 'hum', Spectrogram: 'spectrogram', Envelope: 'envelope' },
    tvf: { 'THD+N': 'thdn', Level: 'level', Gain: 'gain', Phase: 'phase', SNR: 'snr', Harmonics: 'harmonics', 'Even and odd': 'evenodd', 'THD, normalised': 'thdnorm', 'Harmonics, normalised': 'hnorm' },
    tvl: { 'THD+N': 'thdn', 'Output level': 'output', Gain: 'gain', Harmonics: 'harmonics', 'Even and odd': 'evenodd', 'Noise modulation': 'noisemod', Linearity: 'linearity', Noise: 'noise' },
    xtalk: { '': 'xtalk' },
    imd: { '': 'imd', Spectrum: 'imd', 'Distortion against frequency': 'mtdist' },
    trend: { Level: 'level', 'THD+N': 'thdn', THD: 'thd', Frequency: 'hz', DC: 'dc', Balance: 'balance' },
  };
  QA.CAPABLE_VIEW_MAP = CAPABLE_VIEW_MAP;
  QA.GENERIC_VIEW_MAP = Object.assign({}, CAPABLE_VIEW_MAP, DAC_VIEW_MAP);
  const dacViews = (res) => Object.keys((res && res.graph && res.graph.views) || {});
  // plots.view_setting: the label the page's view (or show) setting holds, as QA.viewLabel reads it, of the settings given
  const settingView = (page, S) => {
    S = S || {};
    if (page === 'imd') return S.std === 'Multitone' && S.mode === 'Single' && S.view === 'Distortion against frequency' ? S.view : '';
    return page === 'xtalk' || page === 'cmrr' ? '' : String(S.view || S.show || '');
  };
  // plots.default_view then plots.generic_view: the result's view the page's setting stands for, or null
  const dacNamed = (page, res, label) => {
    const have = dacViews(res), table = QA.GENERIC_VIEW_MAP[page] || {};
    const name = label ? table[label] : table[Object.keys(table)[0]];
    if (name && have.indexOf(name) >= 0) return name;
    if (QA.DAC_CAPABLE.indexOf(page) >= 0) return have[0] || null;
    return null;
  };
  // the view of the result on show: the one chosen in the head (under today's setting), else the setting's
  function dacViewOf(page, res, S) {
    const have = dacViews(res), ui = (QA.S.ui.dacView || {})[page], label = settingView(page, S);
    if (ui && ui.v && ui.under === label && have.indexOf(ui.v) >= 0) return ui.v;
    return dacNamed(page, res, label);
  }
  // the page's view the setting would name for one of the result's views: a label of the setting's own choices, never ""
  const dacLabelOf = (page, v) => {
    const table = QA.GENERIC_VIEW_MAP[page] || {}, g = QA.S.schema && QA.S.schema.groups && QA.S.schema.groups[page];
    const choices = g ? ((g.view || g.show || {}).choices || null) : null;
    return Object.keys(table).find((k) => k && table[k] === v && (!choices || choices.indexOf(k) >= 0)) || null;
  };
  const DAC_ROLE = {
    measured: (c) => ({ color: c === 'L' || c === 'R' ? chColor(c) : '--accent', width: 1.6 }),
    'as sent': () => ({ color: '--text-3', width: 1.2, dash: [6, 4] }),
    analyzer: (c) => ({ color: c === 'L' || c === 'R' ? chColor(c) : '--text-2', width: 1.3, dash: [2, 3] }),
    limit: () => ({ color: '--danger', width: 1.2, dash: [6, 4] }),
    reference: () => ({ color: '--text-3', width: 1, dash: [3, 4] }),
  };
  // (each line's look first, then what it is: the reader's words, D 0.39.0)
  const DAC_ROLE_WORDS = { measured: 'solid: measured', 'as sent': 'dashed: as sent', analyzer: 'dotted: the analyzer', limit: 'red dashed: a limit', reference: 'thin dashed: a reference', bound: 'ringed: a bound, the figure below or above it' };
  // a tick's label to its axis unit's step (dac.text.STEPS), as every DAC figure is printed
  // (a tick's label with the decimals its step needs: steps of 0.5 dB never print three ticks "−116")
  const dacTick = (v, step, unit, dp) => {
    const z = Math.abs(v) < Math.abs(step) * 1e-6 ? 0 : v, t = String(QA.dacFig(z, unit));
    // (dac.text's own label wherever it reads back as the tick's value; else the decimals the step needs)
    const back = parseFloat(t.replace('−', '-'));
    return !dp || (isFinite(back) && Math.abs(back - z) <= Math.abs(step) * 1e-6 + 1e-12) ? t : m(z, dp);
  };
  // an axis in a unit with a step spans a few steps at least, so no two ticks print alike (a flat response at 1e-6 dB)
  const leastSpan = (unit) => { const st = QA.dacStepFor(unit); return st === null ? 1e-9 : 6 * st; };
  // an axis in words: a level against L1 or L2 as what those are (the maximum input level, the maximum output level)
  const axisWords = (a, unit) => {
    let l = String((a && a.label) || ''), u = String((a && a.unit) || unit || '');
    if (/ re L1$/.test(u)) { l = l.replace(/ re L1$/, '') + ' from the maximum input level'; u = 'dB'; }
    if (/ re L2$/.test(u)) { l = l.replace(/ re L2$/, '') + ' from the maximum output level'; u = 'dB'; }
    return l && u && l !== u ? l + ' (' + u + ')' : l || u;
  };
  // A DAC's crosstalk series is the channel that heard it, the undriven one (dac.meas.aes17: "Crosstalk into L" is R
  // driven, R→L). The crosstalk page keys its legend, colours and channel buttons by the driven channel (L→R blue, as
  // the analyzer's own sweep draws it), so such a series is drawn, shown and named as its direction.
  const XT_WAY = { L: 'R→L', R: 'L→R' };
  const asDriven = (page, s) => (page === 'xtalk' && /^crosstalk/.test(String(s.key || '')) && (s.channel === 'L' || s.channel === 'R')
    ? Object.assign({}, s, { channel: s.channel === 'L' ? 'R' : 'L', heard: s.channel, label: XT_WAY[s.channel] + ' (heard on ' + s.channel + ')', way: XT_WAY[s.channel] }) : s);
  QA.xtWay = XT_WAY;
  function genericModel(page, res, name) {
    const V = res && res.graph && res.graph.views ? res.graph.views[name] : null;
    if (!V) return null;
    let all = (V.series || []).filter((s) => s && Array.isArray(s.x) && Array.isArray(s.y)).map((s) => asDriven(page, s));
    if (page === 'xtalk' && V.align && V.align.rows && V.align.keys) {
      // the rows the table has (app.present_sweeps.xtalk_rows, given with the view): each direction's own point on each
      // row, a step one direction lost a gap in its curve, every array beside x (its bounds, its keys) moved in step; each
      // point keeps its own measured frequency for the cursor (xOwn)
      const rows = V.align.rows, xs0 = rows.map((r) => r.f);
      const inStep = (s) => {
        const heard = ['L', 'R'].find((c) => V.align.keys[c] === String(s.key));
        if (!heard) return s;
        const at = rows.map((r) => (r[heard] === null || r[heard] === undefined || r[heard] >= s.x.length ? -1 : r[heard])), o = Object.assign({}, s, { x: xs0, xOwn: at.map((i) => (i >= 0 ? s.x[i] : null)) });
        Object.keys(s).forEach((k) => { if (k !== 'x' && Array.isArray(s[k]) && s[k].length === s.x.length) o[k] = at.map((i) => (i >= 0 ? s[k][i] : null)); });
        return o; };
      all = all.map((s) => (s.way ? inStep(s) : s));
    }
    // (an axis logarithmic either side of 0: its values are signed, so none is left out as one a log axis can't hold)
    const mirror = V.x && +V.x.mirror > 0 ? +V.x.mirror : 0;
    const log = !mirror && (!!(V.x && V.x.log) || all.some((s) => s.logX));
    // (one series kept twice, the same key of the same channel, is drawn once; two measurements that happen to coincide
    // are both drawn, named and counted: the caption says how many lie exactly under another)
    all = all.filter((s, i) => !(s.key && all.slice(0, i).some((b) => b.key === s.key && b.channel === s.channel)));
    const under = (a, b) => a.y.some(ok) && a.x.every((x, i) => !ok(a.y[i]) || b.x.some((bx, j) => ok(bx) && ok(b.y[j])
      && Math.abs(bx - x) <= 1e-9 * Math.abs(x) + 1e-12 && Math.abs(b.y[j] - a.y[i]) <= 1e-9 * Math.abs(a.y[i]) + 1e-12));
    const shown = all.filter((s) => !(s.channel === 'L' || s.channel === 'R') || chOn(s.channel));
    const xs = [], ys = [];
    let spanOnly = false;
    shown.forEach((s) => s.x.forEach((x, i) => {
      if (!ok(x) || (log && !(x > 0))) return;
      xs.push(x);
      if (ok(s.y[i])) ys.push(s.y[i]);
      else if (s.kind === 'band') spanOnly = true;
    }));
    if (!ys.length) return null;
    const xLo = Math.min.apply(null, xs), xHi = Math.max.apply(null, xs);
    const yMax = Math.max.apply(null, ys.map((v) => Math.abs(v)));
    // (an axis in dB against L1 or L2 is in dB: what it is against, its words say)
    const plainU = (u) => String(u).replace(/ re L[12]$/, '');
    const xUnit = plainU((V.x && V.x.unit) || (all[0] && all[0].xUnit) || ''), yUnit = plainU((V.y && V.y.unit) || (all[0] && all[0].yUnit) || '');
    const x = mirror ? mirrorAxis(xLo, xHi, mirror, (v) => QA.dacFig(v)) : log ? logAxis(xLo / 1.12, Math.max(xHi * 1.12, xLo * 2), (v) => (v >= 1000 ? QA.dacFig(v / 1000) + 'k' : QA.dacFig(v, xUnit)))
      : fitAxis(xs, Math.max(Math.abs(xHi) * 1e-3, leastSpan(xUnit)), { n: 8, unitStep: QA.dacStepFor(xUnit), fmt: (v, dp) => dacTick(v, (xHi - xLo) / 8 || 1, xUnit, dp) });
    let y = fitAxis(ys, Math.max(yMax * 0.02, leastSpan(yUnit)), { unitStep: QA.dacStepFor(yUnit), fmt: (v, dp) => dacTick(v, yMax / 6 || 1, yUnit, dp) });
    // (a level against digital full scale: the axis tops out a little over the highest point, never at +50 dBFS)
    const yTop = Math.max.apply(null, ys);
    if (/^dBFS/.test(yUnit) && yTop <= 0 && y.hi > 10) y = linAxis(y.lo, Math.ceil((yTop + 5) / 10) * 10, y.step, y.fmt);
    // (an envelope in dB of its own peak: from a little over the peak to a little under the lowest drawn, a line each 20 dB)
    if (page === 'impulse' && yUnit === 'dB') y = linAxis(Math.floor((Math.min.apply(null, ys) - 3) / 20) * 20, 10, 20, y.fmt);
    const M = { kind: 'dac', dacView: name, x, y, xUnit, yUnit, series: [], markers: [] };
    // (fix 2, item 19: an axis in LSB says at which word length, the codes' as played: a 24-bit LSB, never read as a 16-bit one)
    const bitsPlayed = +((((res || {}).dac || {}).record || {}).bits) || 0;
    if (yUnit === 'LSB' && bitsPlayed > 0) M.yUnit = 'LSB at ' + bitsPlayed + ' bits';
    const roles = {};
    shown.forEach((s) => {
      const role = DAC_ROLE[s.role] ? s.role : 'measured', st = DAC_ROLE[role](s.channel);
      roles[role] = true;
      const pts = s.x.map((xv, i) => [xv, ok(s.y[i]) ? s.y[i] : null]).filter((p) => ok(p[0]));
      const base = Object.assign({ data: role === 'measured' && (s.channel === 'L' || s.channel === 'R') ? s.channel : undefined }, st);
      if (s.kind === 'stem') {
        // a line from the foot of the plot up to each value, its top marked
        const up = [];
        pts.forEach((p) => { if (ok(p[1])) up.push([p[0], y.lo], [p[0], p[1]], [p[0], null]); });
        M.series.push(Object.assign({}, base, { type: 'line', pts: up }));
        M.series.push(Object.assign({}, base, { type: 'line', pts: pts.filter((p) => ok(p[1])), width: 0.001, dots: true, dash: undefined }));
      } else if (s.kind === 'band') {
        M.series.push(Object.assign({}, base, { type: 'band', pts, alpha: 0.18 }));
      } else if (s.kind === 'points') {
        M.series.push(Object.assign({}, base, { type: 'line', pts, width: 0.001, dots: true, dash: undefined }));
      } else {
        M.series.push(Object.assign({}, base, { type: 'line', pts, dots: pts.length <= 60 }));
      }
      // a point that is a bound ("<" or ">", the series' bounds) is ringed: never drawn as a figure read
      const bnd = Array.isArray(s.bounds) ? s.bounds : [];
      const ringed = s.x.map((xv, i) => [xv, ok(s.y[i]) && (bnd[i] === '<' || bnd[i] === '>') ? s.y[i] : null]).filter((p) => ok(p[0]) && ok(p[1]));
      if (ringed.length) { roles.bound = true; M.series.push(Object.assign({}, base, { type: 'line', pts: ringed, width: 0.001, dots: true, ring: true, dash: undefined })); }
    });
    const named = shown.filter((s) => s.y.some(ok));
    M.cursor = (t) => {
      const fx = M.x.inv(t);
      let best = null, bd = Infinity;
      named.forEach((s) => s.x.forEach((xv, i) => { if (!ok(xv) || !ok(s.y[i])) return; const d = Math.abs(M.x.map(xv) - t); if (d < bd) { bd = d; best = xv; } }));
      if (best === null) return null;
      // (each figure to one decimal finer than its axis's ticks, never finer than its unit's step: every value the
      // cursor reads on one axis to the same place)
      const dpOf = (A, unit) => { const st = QA.dacStepFor(unit), cap = st === null ? 6 : Math.max(0, -Math.floor(Math.log10(st) + 1e-9)); return Math.min((A.dp || 0) + 1, cap); };
      // (a view of one step quantity reads to the places its column of the table writes it: one reading one way)
      const P0 = V.places || null;
      const at = (v, A, unit, toward, value) => QA.fig.fixed(v, value && P0 ? (toward ? P0.boundDp : P0.dp) : dpOf(A, unit), !!(value && P0 && P0.signed), toward) + (unit ? (unit === '°' ? '' : ' ') + unit : '');
      const parts = [{ t: log || mirror ? QA.dacNum(best, xUnit) : at(best, M.x, xUnit), head: true }];
      // (in the legend's order: L→R before R→L)
      const ORDER = { 'L→R': 0, 'R→L': 1 };
      named.slice().sort((a, b) => (ORDER[a.way] === undefined ? -1 : ORDER[a.way]) - (ORDER[b.way] === undefined ? -1 : ORDER[b.way])).forEach((s) => {
        let k = -1, kd = Infinity;
        s.x.forEach((xv, i) => { if (ok(xv) && ok(s.y[i]) && Math.abs(xv - best) < kd) { kd = Math.abs(xv - best); k = i; } });
        // the series' name up to its notes in brackets (the window, the averages), its channel, the value
        const label = QA.termLabel(String(s.label || s.key || '')).replace(/ against /g, ' vs ');      // (a label a run kept, as a graph names it now)
        const name = (QA.present ? QA.present.pairSaid(QA.present.named(page, label)) : label).split(' (')[0].replace(/,\s*[LR]$/, '');
        // each value in its own series' unit (a view kept from before may hold more than one), with its bound's sign;
        // a bound rounded outward, "<" up and ">" down, as dac.text.bound prints it [design errata E20]
        const sign = Array.isArray(s.bounds) && (s.bounds[k] === '<' || s.bounds[k] === '>') ? s.bounds[k] : '';
        const b = sign ? sign + ' ' : '', toward = sign === '<' ? 'up' : sign === '>' ? 'down' : undefined;
        // (a direction read at its own frequency apart from the row's: said)
        const own = Array.isArray(s.xOwn) && k >= 0 && ok(s.xOwn[k]) && Math.abs(s.xOwn[k] - best) > 1e-9 * Math.abs(best) ? ' at ' + QA.dacNum(s.xOwn[k], xUnit) : '';
        if (k >= 0 && kd <= Math.abs(best) * 1e-9 + 1e-12) parts.push({ t: (s.way ? s.way : name + (s.channel ? ' ' + s.channel : '')) + ' ' + b + at(s.y[k], M.y, plainU(String(s.yUnit || yUnit)), toward, true) + own, color: (DAC_ROLE[s.role] || DAC_ROLE.measured)(s.channel).color });
      });
      return { x: best, parts, fx };
    };
    // the view's plain name, as its selector names it (never "re L1"); the run's own title where the page has none
    const pv = QA.present && QA.present.of(page) ? ((QA.present.of(page).views || []).find((v) => v.id === name) || {}).name : '';
    // (a title a run kept from before 0.24.0 says "against" where a graph's name now says "vs": as the list names it)
    M.title = QA.termWords(String(pv || V.title || name)).replace(/ against /g, ' vs ');
    // (what is drawn up the page: a run whose y axis is named only "Level" draws the quantity its view is named for,
    // "THD+N vs input level" its THD+N; a lower-cased first word, never a unit's: "dBFS vs Hz", never "hz")
    const yq = /^Level$/.test(String((V.y && V.y.label) || '')) && /^(THD\+N|THD|Gain linearity|Gain non-linearity|Crosstalk|Noise)\b/.exec(String(V.title || pv || '')) || null;
    const yLsb = M.yUnit !== yUnit ? Object.assign({}, V.y, { unit: M.yUnit, label: String((V.y && V.y.label) || '') === yUnit ? M.yUnit : (V.y || {}).label }) : V.y;      // (an LSB axis with its word length)
    const yWords = yq ? axisWords(Object.assign({}, yLsb, { label: yq[1] }), M.yUnit) : axisWords(yLsb, M.yUnit);
    M.hint = yWords + ' vs ' + axisWords(V.x, xUnit).replace(/^[A-Z][a-z]+\b/, (w) => (/^(Hz|Ohm|dB)$/.test(w) ? w : w.toLowerCase())) + (mirror ? ' · log time' : log ? ' · log ' + (xUnit === 'Hz' ? 'frequency' : 'scale') : '');
    // (what the run marks on the view, by name: a harmonic's echo, the floor; each opens its own words)
    const marks = (Array.isArray(V.marks) ? V.marks : []).filter((k) => k && ok(k.x) && ok(k.y) && !(k.channel && !chOn(k.channel)));
    marks.forEach((k) => M.markers.push({ id: 'v:' + k.id, x: Math.max(M.x.lo, Math.min(M.x.hi, k.x)), y: k.y, name: k.name, prio: +k.prio || 1, inside: true }));
    if (marks.length) M.markerWords = (mk) => { const k = marks.find((q) => 'v:' + q.id === mk.id) || {}; return { title: k.title || k.name || '', sub: k.sub || '', rows: (k.rows || []).filter((r) => chOn(r.c)), note: k.note || '' }; };
    // (a trace lying exactly under another is named, with the one over it: "L under R")
    const lbl = (s) => s.way || ((s.channel ? s.channel : 'a trace') + (s.role && s.role !== 'measured' ? ' ' + s.role : ''));
    const hiddenSaid = [];
    named.forEach((s, i) => { const j = named.findIndex((b, jj) => jj !== i && under(s, b) && (jj < i || !under(b, s))); if (j >= 0) hiddenSaid.push(lbl(s) + ' under ' + lbl(named[j])); });
    const hidden = hiddenSaid.length;
    // (a curve all of bounds is no measured line: its rings say what it is; a ring's words by the bounds it holds)
    const kinds = {};
    shown.forEach((s) => (Array.isArray(s.bounds) ? s.bounds : []).forEach((b, i) => { if ((b === '<' || b === '>') && ok(s.y[i])) kinds[b] = true; }));
    const allBound = shown.filter((s) => (s.role || 'measured') === 'measured' && s.y.some(ok)).every((s) => s.y.every((v, i) => !ok(v) || (Array.isArray(s.bounds) && (s.bounds[i] === '<' || s.bounds[i] === '>'))));
    const ring = kinds['<'] && kinds['>'] ? 'ringed: a bound, the true figure at or below a “<”, at or above a “>”'
      : kinds['>'] ? 'ringed: a bound; the true figure is at or above it' : 'ringed: a bound; the true figure is at or below it';
    M.chip = named.length + ' trace' + (named.length === 1 ? '' : 's') + (hidden ? ', ' + hidden + ' of them lying exactly under another (' + hiddenSaid.join(', ') + ')' : '') + ' · '
      + Object.keys(roles).filter((r) => !(r === 'measured' && allBound && roles.bound)).map((r) => (r === 'bound' ? ring : DAC_ROLE_WORDS[r])).join(' · ') + (spanOnly ? ' · shaded: a span marked across the whole height' : '');
    return M;
  }

  function dispatch(page, res, S, ovs, cvId) {
    if (QA.isGeneric(res)) { const v = dacViewOf(page, res, S); return v ? genericModel(page, res, v) : null; }     // a DAC run's generic result
    if ((QA.isThd(page) || page === 'noise') && S.view === 'Bands') return res.graph.bands ? bandsModel(page, res, S) : null;
    if (page === 'noise' && S.view === 'Hum') return res.graph.mains ? waveModel(page, res, false, true) : null;
    if (QA.isThd(page) && S.view === 'Transfer') return res.graph.transfer ? transferModel(res) : null;
    if (page === 'gen' && S.view === 'Recovery' && res.recovery) return recoveryModel(res);     // (one with none: its spectrum)
    if ((QA.isThd(page) || page === 'noise') && (S.view === 'Waveform' || S.view === 'Residual')) return waveModel(page, res, QA.isThd(page) && S.view === 'Residual');
    if ((QA.isThd(page) || page === 'noise') && S.view === 'Envelope') return res.graph && res.graph.envelope ? envModel(res) : null;
    if (page === 'noise' && S.view === 'Spectrogram') return spectroModel(res, S, page);
    if (QA.isThd(page) && S.view === 'Spectrogram') return res.graph && res.graph.spectrogram ? spectroModel(res, S, page) : null;
    if (QA.isThd(page) || page === 'noise') return own(spectrumModel(page, res, S, ovs));
    // no point of the response kept (a calibration the run doesn't reach): no frequency view; needs() says why
    if (page === 'fr' && res.nothingRead && FR_FREQ_VIEWS.indexOf(S.view) >= 0) return null;
    if (page === 'fr' && (S.view === 'Impulse' || S.view === 'Step')) return res.graph.ir ? irModel(res, S) : null;
    if (page === 'fr' && S.view === 'Spectrogram') return res.graph.spectrogram ? spectroModel(res, S, page) : null;
    if (page === 'fr' && S.view === 'Harmonics') return res.graph.harm ? sweepHarmModel(res) : null;
    if (page === 'fr' && S.view === 'Coherence' && !['L', 'R'].some((c) => res.graph[c] && res.graph[c].coh)) return null;
    if (page === 'fr' && (S.view === 'Nyquist' || S.view === 'Nichols')) return (res.graph.loop || res.graph.plane) ? loopPlaneModel(res, S) : null;
    if (page === 'fr' && S.view === 'Bode') return own(bodeModel(res, S, ovs, page));
    if (page === 'fr' && res.graph.loop && (S.view === 'Gain' || S.view === 'Phase')) return loopBodeModel(res, S);
    if (page === 'fr') return own(frModel(res, S, ovs, page));
    if (page === 'zout') return zoutModel(res, S);
    if (page === 'wave') return sqModel(res, S);
    if (page === 'xtalk') return xtalkModel(res);
    if (page === 'maxout') return maxoutModel(res, S);
    if (page === 'trend') return trendModel(res, S);
    if (page === 'cmrr') return cmrrModel(res);
    if (page === 'pop') return popModel(res, S);
    if (page === 'wf') return wfModel(res, S);
    if (page === 'imp') return impModel(res, S);
    if (page === 'imd') return res.mode !== 'Single' ? imdSweepModel(res) : S.view === 'Distortion against frequency' && res.std === 'Multitone' ? mtDistModel(res, S) : res.graph && res.graph.spectrum ? spectrumModel('imd', res, S, []) : null;
    if (page === 'tvl' && S.show === 'Noise modulation') return res.noiseMod ? noiseModModel(res) : null;
    return own(steppedModel(page, res, S, ovs));
  }
  const own = (M) => { if (M) M.ownOverlays = true; return M; };       // this model drew its overlays itself
  const FR_FREQ_VIEWS = ['Gain', 'Phase', 'Bode', 'Group delay', 'Phase delay', 'Harmonics', 'Nyquist', 'Nichols', 'Coherence'];

  // -- drawing ------------------------------------------------------------------------------------------------------------------
  let lastKey = null, M = null, box = { w: 0, h: 0 };
  function draw(cv, M, mini) {
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h) return;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!mini) box = { w, h };                      // the main graph's size, for its markers and cursor
    if (!M) return;
    const PAD = padOf(M);
    const pw = w - PAD.l - PAD.r, ph = h - PAD.t - PAD.b;
    const X = (v) => PAD.l + M.x.map(v) * pw;
    const Y = (v) => PAD.t + (M.y.log ? 1 - M.y.map(v) : (M.y.hi - v) / (M.y.hi - M.y.lo)) * ph;      // (a log axis up the side: a spectrogram's frequency)
    ctx.lineWidth = 1;
    ctx.font = '11px -apple-system, BlinkMacSystemFont, sans-serif';
    // grid; the x axis's title sits at the left of the tick row, and a tick figure it would print over is left out
    const xTitleEnd = M.xUnit ? 6 + ctx.measureText(M.xUnit).width + 8 : 0;
    M.x.ticks.forEach((t) => {
      const xx = Math.round(X(t.v)) + 0.5, lab = tickText(t, M.xUnit);
      ctx.strokeStyle = css(t.major ? '--grid-major' : '--grid');
      ctx.beginPath(); ctx.moveTo(xx, PAD.t); ctx.lineTo(xx, PAD.t + ph); ctx.stroke();
      if (lab && xx - ctx.measureText(lab).width / 2 >= xTitleEnd) { ctx.fillStyle = css('--text-3'); ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillText(lab, xx, PAD.t + ph + 7); }
    });
    M.y.ticks.forEach((t, i) => {
      const yy = Math.round(Y(t.v)) + 0.5;
      ctx.strokeStyle = css(Math.abs(t.v) < 1e-12 || t.strong ? '--grid-major' : '--grid');
      ctx.beginPath(); ctx.moveTo(PAD.l, yy); ctx.lineTo(PAD.l + pw, yy); ctx.stroke();
      ctx.fillStyle = css('--text-3'); ctx.textAlign = 'right'; ctx.textBaseline = 'middle'; ctx.fillText(tickText(t, M.y.pct ? '%' : M.yUnit), PAD.l - 8, yy);
    });
    if (M.y2) {
      // a second scale, for the dashed traces: its figures inside the right edge
      ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      M.y2.ticks.forEach((t) => {
        const yy = Math.round(Y(M.y2.to(t.v))) + 0.5;
        if (yy < PAD.t + 8 || yy > PAD.t + ph - 6) return;
        ctx.fillStyle = css('--text-3'); ctx.fillText(tickText(t, M.y2.unit), PAD.l + pw - 7, yy);
      });
      ctx.textBaseline = 'top'; ctx.fillStyle = css('--text-3'); ctx.fillText(M.y2.unit + ' (dashed)', PAD.l + pw - 2, 2);
    }
    ctx.strokeStyle = css('--line-strong');
    ctx.strokeRect(PAD.l + 0.5, PAD.t + 0.5, pw - 1, ph - 1);
    ctx.fillStyle = css('--text-3');
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText(M.yUnit, 6, 2);
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText(M.xUnit, 6, PAD.t + ph + 7);
    // traces
    ctx.save();
    ctx.beginPath(); ctx.rect(PAD.l, PAD.t, pw, ph); ctx.clip();
    const mono = !!QA.S.ui.mono;                       // traces without colour: the left solid, the right dashed, both in the text's colour
    M.series.forEach((s) => {
      const isL = s.color === '--trace-l', isR = s.color === '--trace-r';
      ctx.strokeStyle = css(mono && (isL || isR) ? '--text' : s.color);
      ctx.globalAlpha = s.alpha === undefined ? 1 : s.alpha;
      ctx.lineWidth = s.width || 1;
      ctx.setLineDash(mono && isR && !s.dash ? [7, 4] : mono && isR ? [2, 3] : s.dash || []);
      ctx.lineJoin = 'round';
      ctx.beginPath();
      if (s.type === 'heat') {
        // a grid of bytes (whole dB + offset), frames along time and columns log-spaced along frequency, drawn as one
        // image: time across or up, as the page has it, each byte's colour looked up once
        const H = s.h, cv = document.createElement('canvas'), lut = sgLut(s.name, s.lo, s.hi, H.offset), first = s.first || 0;
        const iw = s.across ? H.rows : H.cols, ih = s.across ? H.cols : H.rows;
        cv.width = iw; cv.height = ih;
        const c2 = cv.getContext('2d'), img = c2.createImageData(iw, ih);
        for (let r = 0; r < H.rows; r++) {
          for (let k = 0; k < H.cols; k++) {
            const o = (s.across ? (H.cols - 1 - k) * iw + r : (H.rows - 1 - r) * iw + k) * 4;      // the oldest at the left, or at the bottom
            if (k < first) { img.data[o] = img.data[o + 1] = img.data[o + 2] = img.data[o + 3] = 0; continue; }     // not resolved: empty
            const rgb = lut[H.data[r * H.cols + k]];
            img.data[o] = rgb[0]; img.data[o + 1] = rgb[1]; img.data[o + 2] = rgb[2]; img.data[o + 3] = 255;
          }
        }
        c2.putImageData(img, 0, 0);
        ctx.imageSmoothingEnabled = false;
        if (s.across) ctx.drawImage(cv, X(0), Y(H.fmax), X(H.rows * H.dt) - X(0), Y(H.fmin) - Y(H.fmax));
        else ctx.drawImage(cv, X(H.fmin), Y(H.rows * H.dt), X(H.fmax) - X(H.fmin), Y(0) - Y(H.rows * H.dt));
        return;
      }
      if (s.type === 'band') {
        // a band: filled from its values down to the foot of the plot; one with no value marks its span across the whole height
        ctx.fillStyle = css(s.color);
        const p = s.pts.filter((q) => ok(q[0]) && (!M.x.log || q[0] > 0));
        if (p.length && !p.some((q) => ok(q[1]))) {
          const x0 = X(Math.min.apply(null, p.map((q) => q[0]))), x1 = X(Math.max.apply(null, p.map((q) => q[0])));
          ctx.fillRect(x0, PAD.t, Math.max(1, x1 - x0), ph);
          return;
        }
        let run = [];
        const fill = () => {
          if (run.length) { ctx.beginPath(); ctx.moveTo(X(run[0][0]), PAD.t + ph); run.forEach((q) => ctx.lineTo(X(q[0]), Y(q[1]))); ctx.lineTo(X(run[run.length - 1][0]), PAD.t + ph); ctx.closePath(); ctx.fill(); }
          run = [];
        };
        p.forEach((q) => { if (ok(q[1])) run.push(q); else fill(); });
        fill();
        return;
      }
      if (s.type === 'bars') {
        // filled bars from the bottom of the plot up to each value, across [x0, x1]
        ctx.fillStyle = css(s.color);
        s.bars.forEach((b) => {
          if (!ok(b[2])) return;
          const x0 = X(b[0]), x1 = X(b[1]), yy = Y(Math.min(b[2], M.y.hi));
          if (yy < PAD.t + ph) ctx.fillRect(x0, yy, Math.max(1, x1 - x0), PAD.t + ph - yy);
        });
        return;
      }
      if (s.type === 'cols') {
        // Each column holds the largest and smallest bin under it: a soft band between them, the largest as a line.
        const g = s.g, mx = g[s.c + 'mx'], mn = g[s.c + 'mn'], off = s.off || 0;
        const xs = [], top = [], bot = [];
        for (let i = 0; i < g.cols; i++) {
          const f = colF(g, i);
          if (f < M.x.lo || f > M.x.hi) continue;
          xs.push(X(f)); top.push(Y(mx[i] / 10 + off)); bot.push(Y(mn[i] / 10 + off));
        }
        if (!s.maxOnly && xs.length) {
          ctx.save();
          ctx.globalAlpha = 0.22;
          ctx.fillStyle = css(s.color);
          ctx.beginPath();
          xs.forEach((x, i) => (i ? ctx.lineTo(x, top[i]) : ctx.moveTo(x, top[i])));
          for (let i = xs.length - 1; i >= 0; i--) ctx.lineTo(xs[i], bot[i]);
          ctx.closePath();
          ctx.fill();
          ctx.restore();
        }
        ctx.beginPath();
        xs.forEach((x, i) => (i ? ctx.lineTo(x, top[i]) : ctx.moveTo(x, top[i])));
        ctx.stroke();
      } else {
        let pen = false;
        s.pts.forEach((p) => {
          if (!ok(p[1]) || (M.x.log && !(p[0] > 0))) { pen = false; return; }
          const xx = X(p[0]), yy = Y(p[1]);
          if (pen) ctx.lineTo(xx, yy); else ctx.moveTo(xx, yy);
          pen = true;
        });
        ctx.stroke();
        if (s.dots) {
          ctx.setLineDash([]);
          ctx.fillStyle = css(s.color);
          if (s.ring) { ctx.strokeStyle = css(s.color); ctx.lineWidth = 1.3; }
          s.pts.forEach((p) => { if (ok(p[1]) && (!M.x.log || p[0] > 0)) { ctx.beginPath(); ctx.arc(X(p[0]), Y(p[1]), s.ring ? 5 : 2.6, 0, 2 * Math.PI); if (s.ring) ctx.stroke(); else ctx.fill(); } });
        }
      }
    });
    ctx.restore();
    ctx.setLineDash([]);
    if (M.bar) {
      // the colour bar: the span's colours from the bottom up, its levels beside it in the unit of the cells
      const b = M.bar, bx = PAD.l + pw + 12, bw = 12, n = 128, strip = document.createElement('canvas');
      strip.width = 1; strip.height = n;
      const sc = strip.getContext('2d'), im = sc.createImageData(1, n);
      for (let i = 0; i < n; i++) { const rgb = sgRgb(1 - (i + 0.5) / n, b.name); im.data[i * 4] = rgb[0]; im.data[i * 4 + 1] = rgb[1]; im.data[i * 4 + 2] = rgb[2]; im.data[i * 4 + 3] = 255; }
      sc.putImageData(im, 0, 0);
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(strip, bx, PAD.t, bw, ph);
      ctx.strokeStyle = css('--line-strong');
      ctx.strokeRect(bx + 0.5, PAD.t + 0.5, bw - 1, ph - 1);
      ctx.fillStyle = css('--text-3'); ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      b.ticks.forEach((v) => {
        const yy = Math.round(PAD.t + (b.hi - v) / (b.hi - b.lo) * ph) + 0.5;
        ctx.beginPath(); ctx.moveTo(bx + bw, yy); ctx.lineTo(bx + bw + 3, yy); ctx.stroke();
        ctx.fillText(tickText({ label: m(v, 0) }, b.unit), bx + bw + 5, Math.max(PAD.t + 5, Math.min(PAD.t + ph - 5, yy)));
      });
      ctx.textBaseline = 'top';
      ctx.fillText(b.unit, bx, 2);
    }
  }

  // -- the HTML layer: markers, limit handle, cursor, marker card -------------------------------------------------------------
  function markerCard(page, mk, res, S, px, own) {
    const C = res.channels;
    const rowsHtml = (rows) => rows.map((r) => `<div class="r"><span class="ch ${r.c === 'L' ? 'l' : 'r'}">${r.c}</span><span class="num">${esc(r.t)}</span></div>`).join('');
    let title = '', sub = '', rows = [], note = '';
    if (own) {                                       // a model's own words for its marker (one tone of a DAC run)
      ({ title, sub, rows, note } = own);
    } else if (QA.isThd(page)) {
      const lvl = (dbv) => { const t = QA.fmtLevel(dbv, S, res, 'thd'); return t[0] + ' ' + t[1]; };
      const ratio = (db) => { const t = QA.fmtRatio(db, S.thdUnit); return t[0] + (t[1] ? ' ' + t[1] : ''); };
      if (mk.id === 'tone') {
        title = res.tone ? 'The fundamental' : 'The strongest line';
        sub = QA.hz(res.fundamentalHz);
        rows = ['L', 'R'].map((c) => ({ c, t: lvl(C[c].fundamental) + ' · THD ' + ratio(C[c].thd) + ' · THD+N ' + ratio(C[c].thdn) }));
        note = res.tone ? 'The tone the generator plays' + (QA.settings().thd.round === 'On' ? ', rounded to the FFT so it fills a single bin' : '') + '. THD, THD+N and every harmonic are measured against it.'
          : 'Off (listen only): the largest line in the band is taken as the fundamental.';
      } else {
        const n = parseInt(mk.id.slice(1), 10);
        const topH = QA.harmTop(S, res);
        title = 'H' + n + ', the ' + (NAMES[n] || n + 'th') + ' harmonic';
        rows = ['L', 'R'].map((c) => {
          const hs = C[c].harmonics || [];
          const h = hs.find((x) => x.n === n);
          if (!h) return { c, t: 'not measured' };
          sub = QA.hz(h.hz);
          if (!ok(h.dbc)) return { c, t: ok(h.floorDbc) ? 'below the noise here, about ' + m(h.floorDbc, 1) + ' dBc' : 'not measured' };
          let tot = 0;
          hs.forEach((x) => { if (x.n <= topH && ok(x.dbc)) tot += Math.pow(10, x.dbc / 10); });
          if (ok(C[c].thdAboveListed)) tot += Math.pow(10, C[c].thdAboveListed / 10);    // what THD counted past the table (Band, a low tone)
          const share = n <= topH && tot > 0 ? Math.round(100 * Math.pow(10, h.dbc / 10) / tot) : null;
          sub = QA.hz(h.hz);
          return { c, t: m(h.dbc, 1) + ' dBc · ' + QA.pct(h.dbc) + ' · ' + lvl(h.dbv) + (share !== null ? ' · ' + share + ' % of THD' : '') };
        });
        note = (n % 2 === 0 ? 'An even harmonic: it comes from asymmetry, the two halves of the wave treated differently, as in a single-ended triode stage. Usually the mildest to the ear.'
          : 'An odd harmonic: it comes from symmetric bending, both halves alike, as in push-pull stages, transformer cores and clipping on both sides. Higher odd orders sound harsher.')
          + (n <= topH ? '' : ' Not counted in THD with the band and Harmonics setting in use.');
      }
    } else if (page === 'imd') {
      const k = parseInt(mk.id.slice(1), 10);
      if (res.std === 'Three-tone' && (mk.id === 't1' || mk.id === 't2' || mk.id === 't3')) {
        const j = +mk.id[1];
        title = ['The lower tone', 'The middle tone', 'The upper tone'][j - 1];
        sub = QA.hz(res['f' + j]);
        rows = ['L', 'R'].filter((c) => C[c]).map((c) => ({ c, t: m(C[c]['tone' + j], 2) + ' dBV' }));
        note = 'The products are read against ' + (res.reference || 'the three tones') + (res.summing ? ', ' + res.summing + '.' : '.');
      } else if (mk.id === 't1' || mk.id === 't2') {
        const one = mk.id === 't1';
        title = one ? 'The lower tone' : 'The upper tone';
        sub = QA.hz(one ? res.f1 : res.f2);
        rows = ['L', 'R'].filter((c) => C[c]).map((c) => ({ c, t: m(one ? C[c].tone1 : C[c].tone2, 2) + ' dBV' }));
        note = (res.kind === 'Difference' ? 'The products are read against ' + (res.reference || 'one tone') : 'The ' + res.ratio + ':1 pair: the products are read against the upper tone') + (res.summing ? ', ' + res.summing + '.' : '.');
      } else if (mk.id[0] === 'p' && res.std === 'Three-tone') {
        // (Three-tone: dB against the reference the run names; under the noise, below the detection threshold)
        const p0 = (C.L || C.R).products[k];
        title = 'Product ' + p0.name + ', order ' + p0.order;
        sub = QA.hz(p0.hz);
        rows = ['L', 'R'].filter((c) => C[c]).map((c) => { const p = C[c].products[k], b = p && ok(p.boundDbc) ? p.boundDbc : p && p.floorDbc; return { c, t: p && ok(p.dbc) ? m(p.dbc, 1) + ' dB · ' + QA.fig.level(p.dbv, 1) + ' dBV' : 'below the noise' + (ok(b) ? ', <\u2009' + m(QA.roundOut(b, 0, true), 0) + ' dB' : '') }; });
        note = 'f1, f2 and f3 are the lower, middle and upper tone; dB against ' + (res.reference || 'the three tones') + '. ' + (p0.order === 2 ? 'Second order: it rises 1 dB per dB of level.' : 'Third order: it rises 2 dB per dB of level.') + (p0.hum ? ' ' + p0.hum[0].toUpperCase() + p0.hum.slice(1) + ': it may include hum.' : '');
      } else if (mk.id[0] === 'p') {
        const p0 = (C.L || C.R).products[k];
        title = 'Product ' + p0.name + ', order ' + p0.order;
        sub = QA.hz(p0.hz);
        // (0.52.0) under the noise: below the level it would be seen at, as Three-tone's products (app.present_pages.product_bound)
        rows = ['L', 'R'].filter((c) => C[c]).map((c) => { const p = C[c].products[k], b = QA.productBound(p); return { c, t: p && ok(p.dbc) ? m(p.dbc, 1) + ' dBc · ' + QA.fig.level(p.dbv, 1) + ' dBV' : 'below the noise' + (ok(b) ? ', <\u2009' + m(QA.roundOut(b, 0, true), 0) + ' dBc' : '') }; });
        note = p0.order === 2 ? 'Second order: from asymmetry, as single-ended stages make. It rises 1 dB per dB of level.' : 'Order ' + p0.order + ': from symmetric bending, as push-pull stages and transformer cores make. It rises ' + (p0.order - 1) + ' dB per dB of level.';
      } else if (mk.id[0] === 'n') {
        const n0 = (C.L || C.R).notches[k];
        title = 'The notch at ' + QA.hzShort(n0.hz);
        sub = 'a sixth of an octave wide';
        rows = ['L', 'R'].filter((c) => C[c]).map((c) => ({ c, t: 'NPR ' + (C[c].notches[k].nprAtLeast ? '> ' : '') + ((dp) => m(C[c].notches[k].nprAtLeast ? QA.roundOut(C[c].notches[k].npr, dp, false) : C[c].notches[k].npr, dp))(C[c].notches[k].bins && 1.96 * 4.343 / Math.sqrt(C[c].notches[k].bins) < 1 ? 1 : 0) + ' dB' + (C[c].notches[k].nprAtLeast ? (C[c].notches[k].lineAlone ? ', a line fills it' : ', a hum line fills it') : C[c].notches[k].humUnknown ? ', hum there can’t be told from distortion' : C[c].notches[k].humIn ? ', hum taken out' + (C[c].notches[k].humDbv !== null && C[c].notches[k].humDbv !== undefined ? ' (' + m(C[c].notches[k].humDbv, 1) + ' dBV in it)' : '') : '') }));
        note = 'The noise’s density beside the notch over what fills it. A linear device leaves it empty; distortion of every order fills it.';
      }
    } else if (page === 'fr' && mk.id.indexOf('loop:') === 0) {
      const said = loopMarkerWords(res, mk.id);
      if (said) ({ title, sub, rows, note } = said);
    } else if (page === 'noise') {
      const f = parseFloat(mk.id.slice(3)), k = Math.round(f / res.mains);
      title = 'Hum at ' + QA.hzShort(f);
      sub = k === 1 ? 'the mains frequency' : k + ' × the mains';
      rows = ['L', 'R'].map((c) => {
        const l = (C[c].lines || []).find((x) => Math.abs(x.hz - f) < 0.5);
        return { c, t: l && ok(l.dbv) ? m(l.dbv, 1) + ' dBV · ' + sg(l.above, 1) + ' dB over the noise around it' : 'no line here' };
      });
      note = k === 2 ? 'Twice the mains frequency: usually ripple from a full-wave rectifier getting through the power supply.'
        : k === 1 ? 'The mains frequency itself: usually magnetic pickup from a transformer nearby, or a ground loop.'
          : 'Three times the mains frequency: often magnetic pickup from a transformer, whose field is rich in odd harmonics, or a ground loop.';
      // drawn less the External gain on the spectrum, but read here as the tile reads it: at the analyzer's inputs, said so
      if (S.extGain) note = 'Levels at the analyzer’s inputs, no DUT gain taken off. ' + note;
    }
    const left = Math.min(Math.max(px.x - 150, 4), Math.max(4, box.w - 304));
    const top = px.y < box.h * 0.5 ? px.y + 12 : Math.max(4, px.y - 168);
    return `<div class="mcard" style="left: ${left}px; top: ${top}px" role="dialog" aria-label="${esc(title)}"><div style="display: flex; align-items: baseline; gap: 8px"><span class="t">${esc(title)}</span><span class="muted num" style="font-size: 11.5px">${esc(sub)}</span><span class="grow"></span><button type="button" class="info" data-act="marker-close" aria-label="Close">✕</button></div>${rowsHtml(rows)}<div class="n">${esc(note)}</div></div>`;
  }

  function overlayHtml(page, M) {
    if (!M) return '';
    const PAD = padOf(M);
    const pw = box.w - PAD.l - PAD.r, ph = box.h - PAD.t - PAD.b;
    if (pw <= 0) return '';
    const X = (v) => PAD.l + M.x.map(v) * pw;
    const Y = (v) => PAD.t + (M.y.log ? 1 - M.y.map(v) : (M.y.hi - v) / (M.y.hi - M.y.lo)) * ph;      // (a log axis up the side: a spectrogram's frequency)
    const parts = [];
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live || QA.resultsOn(page);
    const res = r ? r.results : null;
    const S = QA.settings()[page];
    // markers, the most important first; a marker that would overlap one already placed is left out
    const placed = [];
    M.markers.slice().sort((a, b) => b.prio - a.prio || a.x - b.x).forEach((mk) => {
      if (!(mk.x >= M.x.lo && mk.x <= M.x.hi)) return;
      if (M.zoomed && !(mk.y >= M.y.lo && mk.y <= M.y.hi)) return;
      // (a named mark near the plot's edge keeps its words inside the plot, off the axis's figures)
      const x = mk.inside ? Math.max(PAD.l + 30, Math.min(PAD.l + pw - 30, X(mk.x))) : X(mk.x), y = Math.max(PAD.t + 2, Math.min(PAD.t + ph - 18, Y(mk.y) - 22));
      if (placed.some((p) => Math.abs(p.x - x) < 30 && Math.abs(p.y - y) < 16)) return;
      placed.push({ x, y, mk });
    });
    placed.slice().sort((a, b) => a.x - b.x).forEach((p) => {
      const on = mkOpen(page) === p.mk.id;
      parts.push(`<button type="button" class="marker${on ? ' on' : ''}" data-act="marker" data-id="${esc(p.mk.id)}" data-x="${p.x.toFixed(1)}" aria-expanded="${on}" style="left: ${p.x.toFixed(1)}px; top: ${p.y.toFixed(1)}px; transform: translateX(-50%);${p.mk.dim ? ' opacity: .75;' : ''}" title="Details of ${esc(p.mk.name)}" aria-label="Details of ${esc(p.mk.name)}">${esc(p.mk.name)}</button>`);
    });
    if (mkOpen(page) && res) {
      const p = placed.find((q) => q.mk.id === mkOpen(page));
      if (p) parts.push(markerCard(page, p.mk, res, S, { x: p.x, y: p.y }, M && M.markerWords ? M.markerWords(p.mk) : null));
    }
    // the limit handle
    if (M.limit) {
      const x = X(M.limit.x), y = Y(M.limit.y);
      // (red only for a failure of this very limit, by a verdict in force: never a saved one of Limits off, or of another limit)
      const v = r && r.verdict, lim0 = ((QA.settings() || {}).limits || {})[M.limit.page];
      const failed = !!v && v.limitsOn !== false && v.limit !== null && v.limit !== undefined && Math.abs(+v.limit - +lim0) < 1e-9 && (v.own !== undefined ? v.own : v.pass) === false;
      parts.push(`<button type="button" class="handle${failed ? ' fail' : ''}" data-act="limit-handle" data-page="${esc(M.limit.page)}" style="left: ${x.toFixed(1)}px; top: ${y.toFixed(1)}px" title="Drag to move the limit" aria-label="Limit ${esc(M.limit.text)}: drag to move it"></button><div class="handle-label" style="left: ${x.toFixed(1)}px; top: ${y.toFixed(1)}px">${esc(M.limit.text)}</div>`);
    }
    // a limit curve being made by hand: a handle on every corner, to drag (main.js; a click on the plot adds a point)
    const ced = QA.S.ui.curveEdit;
    if (ced && ced.page === page && M.curveView) {
      ced.points.forEach((p, i) => [1, 2].forEach((side) => {
        const f = +p[0], v = p[side];
        if (!(f > 0) || v === null || v === undefined || v === '' || !isFinite(+v) || f < M.x.lo || f > M.x.hi || +v < M.y.lo || +v > M.y.hi) return;
        parts.push(`<button type="button" class="handle curve" data-act="curve-handle" data-i="${i}" data-side="${side}" style="left: ${X(f).toFixed(1)}px; top: ${Y(+v).toFixed(1)}px" title="Drag up or down to move the curve here; with Shift, sideways too" aria-label="Limit curve at ${esc(QA.hzShort(f))}: ${side === 1 ? 'lowest' : 'highest'} ${esc(QA.minus(String(v)))} dB"></button>`);
      }));
    }
    // the run's notes made on this view, and one being written
    const notes = !live && r && r.annotations ? r.annotations : [];
    let num = 0;
    const mv = QA.S.ui.noteDrag;                           // a note being dragged: drawn where the pointer has it
    notes.forEach((a1, n) => {
      if (!QA.noteHere(page, a1)) return;
      num += 1;
      const a0 = QA.noteAxes(M, a1);                    // (a spectrogram's note is kept as frequency and time)
      const a = mv && mv.n === n && mv.page === page && mv.to ? Object.assign({}, a0, { x: a0.x + mv.to.dx, y: a0.y + mv.to.dy }, a0.x2 !== undefined ? { x2: a0.x2 + mv.to.dx, y2: a0.y2 + mv.to.dy } : {}) : a0;
      const boxed = a.x2 !== undefined && a.y2 !== undefined;
      if (boxed) {
        const xa = Math.max(M.x.lo, Math.min(a.x, a.x2)), xb = Math.min(M.x.hi, Math.max(a.x, a.x2)), ya = Math.max(M.y.lo, Math.min(a.y, a.y2)), yb = Math.min(M.y.hi, Math.max(a.y, a.y2));
        if (!(xb > xa && yb > ya)) return;
        parts.push(`<div class="annot-box" style="left: ${X(xa).toFixed(1)}px; top: ${Y(yb).toFixed(1)}px; width: ${(X(xb) - X(xa)).toFixed(1)}px; height: ${(Y(ya) - Y(yb)).toFixed(1)}px"></div>`);
        parts.push(`<div class="annot" data-x="${X(xa).toFixed(1)}" style="left: ${X(xa).toFixed(1)}px; top: ${Y(yb).toFixed(1)}px"><span class="annot-dot">${num}</span><span class="annot-text${mv && mv.n === n ? ' drag' : ''}" data-note="${n}" title="Drag to move it">${esc(a.text)}<button type="button" class="annot-del" data-act="annot-del" data-n="${n}" title="Delete this note" aria-label="${esc('Delete this note: ' + a.text)}">✕</button></span></div>`);
        return;
      }
      if (!(a.x >= M.x.lo && a.x <= M.x.hi && a.y >= M.y.lo && a.y <= M.y.hi)) return;
      const x = X(a.x), y = Y(a.y);
      parts.push(`<div class="annot" data-x="${x.toFixed(1)}" style="left: ${x.toFixed(1)}px; top: ${y.toFixed(1)}px"><span class="annot-dot">${num}</span><span class="annot-text${mv && mv.n === n ? ' drag' : ''}" data-note="${n}" title="Drag to move it">${esc(a.text)}<button type="button" class="annot-del" data-act="annot-del" data-n="${n}" title="Delete this note" aria-label="${esc('Delete this note: ' + a.text)}">✕</button></span></div>`);
    });
    const dr0 = QA.S.ui.annotDraft, dr = dr0 ? Object.assign(QA.noteAxes(M, dr0), { page: dr0.page, px: dr0.px, py: dr0.py }) : null;     // (held as kept)
    if (dr && dr.page === page && dr.x2 !== undefined) {
      const xa = Math.min(dr.x, dr.x2), xb = Math.max(dr.x, dr.x2), ya = Math.min(dr.y, dr.y2), yb = Math.max(dr.y, dr.y2);
      parts.push(`<div class="annot-box" style="left: ${X(xa).toFixed(1)}px; top: ${Y(yb).toFixed(1)}px; width: ${(X(xb) - X(xa)).toFixed(1)}px; height: ${(Y(ya) - Y(yb)).toFixed(1)}px"></div>`);
    }
    if (dr && dr.page === page) {
      parts.push(`<div class="annot" style="left: ${dr.px.toFixed(1)}px; top: ${dr.py.toFixed(1)}px"><span class="annot-dot"></span><input id="annotInput" class="annot-input" type="text" maxlength="200" placeholder="A note here, then Return" aria-label="The note"></div>`);
    }
    // the zoom box being dragged
    const sel = QA.S.ui.sel;
    if (sel && sel.page === page) {
      const x0 = Math.min(sel.x0, sel.x1), y0 = sel.tall ? Math.min(sel.y0, sel.y1) : PAD.t, w = Math.abs(sel.x1 - sel.x0), h = sel.tall ? Math.abs(sel.y1 - sel.y0) : ph;
      parts.push(`<div style="position: absolute; left: ${x0.toFixed(1)}px; top: ${y0.toFixed(1)}px; width: ${w.toFixed(1)}px; height: ${h.toFixed(1)}px; border: 1px dashed var(--accent); background: var(--accent-weak); pointer-events: none"></div>`);
    }
    // pinned readings: a numbered line each, the reading beside its number
    const pins = QA.pins.list(page);
    pins.forEach((px, n) => {
      if (!M.cursor || !(px >= M.x.lo && px <= M.x.hi)) return;
      const save = QA.S.ui.snap;
      QA.S.ui.snap = false;                              // a pin stays where it was put
      let c = null;
      try { c = M.cursor(M.x.map(px)); } catch (e) { c = null; }
      QA.S.ui.snap = save;
      const x = X(px);
      parts.push(`<div style="position: absolute; left: ${x.toFixed(1)}px; top: ${PAD.t}px; height: ${ph}px; border-left: 1px solid var(--accent); opacity: 0.7; pointer-events: none"></div>`);
      parts.push(`<button type="button" class="pin" data-act="pin-remove" data-n="${n}" style="left: ${x.toFixed(1)}px; top: ${(PAD.t + ph - 22 - (n % 2) * 20).toFixed(1)}px" title="Remove this pin"><b>${n + 1}</b>${c ? ' ' + esc(c.parts.map((p) => QA.fig.signedLevels(QA.minus(p.t))).join(' · ')) : ''}</button>`);
    });
    // the cursor
    const cur = QA.S.ui.cur;
    if (cur !== null && cur !== undefined && !QA.S.ui.drag && M.cursor) {
      const c = M.cursor(cur);
      if (c) {
        const x = X(c.x);
        parts.push(`<div style="position: absolute; left: ${x.toFixed(1)}px; top: ${PAD.t}px; height: ${ph}px; border-left: 1px dashed var(--text-3); pointer-events: none"></div>`);
        // (kept inside the plot: its width guessed from its words, at most the plot's, centred on the cursor where it
        // fits; a long one wraps its parts onto a second line, never past the plot's edge)
        const words = c.parts.map((p) => QA.fig.signedLevels(QA.minus(p.t)));
        const half = Math.min(words.reduce((a, t) => a + t.length * 6.4 + 10, 20), box.w - 16) / 2;
        const tipLeft = Math.min(Math.max(x, half + 8), box.w - half - 8);
        parts.push(`<div class="cursor-tip num" style="left: ${tipLeft.toFixed(1)}px; max-width: ${(box.w - 16).toFixed(0)}px">${c.parts.map((p, i) => `<span style="color: ${p.head ? 'var(--text)' : 'var(' + p.color + ')'}; font-weight: ${p.head ? 600 : 400}">${esc(words[i])}</span>`).join('')}</div>`);
      }
    }
    // (the marks laid over the plot, a marker and a note alike, in the markup by the point they mark from the axis's
    // start, as they are read; what has no point of its own stays where it is)
    const at = (h) => { const m = /^<[a-z]+ [^>]*data-x="(-?[\d.]+)"/.exec(h); return m ? +m[1] : null; };
    const pts = parts.filter((h) => at(h) !== null).sort((a, b) => at(a) - at(b));
    return parts.map((h) => (at(h) !== null ? pts.shift() : h)).join('');
  }

  // The note behind the graph's (i): plot_<kind> where there is one, else the note the view already has under another name.
  const PLOT_NOTE = { hum: 'hum_view', xy: 'xy', envelope: 'envelope', noisemod: 'noise_mod', transfer: 'transfer', recovery: 'recovery', bands: 'rta', pop: 'pop_view', popwhole: 'pop_view', cmrr: 'cmrr',
    trend: 'trend_show', maxsearch: 'maxout_view', maxfreq: 'maxout_view', maxburst: 'maxout_view', zoutspk: 'zout_spk' };
  function plotTopic(page, M) {
    const k = M.kind === 'wave' ? (page === 'noise' ? 'wave_noise' : 'wave') : M.kind, T = QA.S.help.topics;
    return T['plot_' + k] ? 'plot_' + k : PLOT_NOTE[k] && T[PLOT_NOTE[k]] ? PLOT_NOTE[k] : 'graph';
  }

  // -- the head: title, legend, view switch, verdict ---------------------------------------------------------------------------
  function headHtml(page, M) {
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    // while this page's measurement runs, the run before is put away: its verdict, its notes and its exports with it
    const r = live || (QA.measuring(page) || QA.arriving(page) ? null : QA.S.results[page]);
    const S = live || !r ? QA.settings()[page] : QA.drawSettings(page, r);
    const res = r ? r.results : null;
    const played = playedOf(res);
    const legend = [];
    // (the run's own reference; one that read nothing: no L over R; the Spectrogram draws one raw input: the inputs' switches)
    const rel = page === 'fr' && S.view !== 'Spectrogram' && frRef(res, S);
    if (rel) legend.push(`<span class="legend on"><span class="swatch" style="border-color: var(--trace-l)"></span>IN L over IN R</span>`);
    else (page === 'imp' ? ['L'] : ['L', 'R']).forEach((c) => {            // (Impedance: the part on the jig, never a channel)
      const on = chOn(c);
      const note = res && page !== 'noise' && page !== 'imp' && played.indexOf(c) < 0 ? ' (not playing)' : '';
      legend.push(`<button type="button" class="legend${on ? ' on' : ''}" data-act="toggle-ch" data-ch="${c}" aria-pressed="${on}" title="${page === 'xtalk' ? (c === 'L' ? 'Show or hide L→R: left driven, heard on the right' : 'Show or hide R→L: right driven, heard on the left') : page === 'imp' ? 'Show or hide the part’s curve' : 'Show or hide the ' + (c === 'L' ? 'left' : 'right') + ' channel'}"><span class="swatch" style="border-color: var(${QA.S.ui.mono ? '--text' : chColor(c)})${QA.S.ui.mono && c === 'R' ? '; border-top-style: dashed' : ''}${on ? '' : '; opacity: .35'}"></span>${page === 'xtalk' ? (c === 'L' ? 'L→R' : 'R→L') : page === 'imp' ? 'The part' : 'IN ' + c}${note}</button>`);
    });
    // cross-correlation's one more trace and its dashed residual (Noise & hum)
    if (res && res.graph && res.graph.spectrum && res.graph.spectrum.Xmx && (S.view === 'Spectrum' || !S.view)) legend.push(`<span class="legend on" title="The cross-spectrum’s magnitude of IN L and IN R; dashed, what the inputs’ own noise alone would leave: no figure is read from it"><span class="swatch" style="border-color: var(--text)"></span>IN L × IN R, magnitude · dashed: its residual</span>`);
    if (page === 'fr' || page === 'thd') (QA.S.server.references || []).filter((r) => (r.kind === 'tran') === (page === 'thd')).forEach((r) => legend.push(`<button type="button" class="legend${r.shown ? ' on' : ''}" data-act="lt-toggle" data-id="${esc(r.id)}" aria-pressed="${!!r.shown}" title="${r.shown ? 'Hide' : 'Show'} the simulation ${esc(r.name)}"><span class="swatch" style="border-color: var(--text-2); border-style: dashed${r.shown ? '' : '; opacity: .35'}"></span>LTspice: ${esc(r.name)}</button>`));
    (QA.S.server.overlays[page] || []).forEach((id, k) => {
      const run = QA.runs().find((x) => x.id === id) || { id };
      // each overlay ends drawn, or with nothing to draw in this view and why; on its way meanwhile, said what it waits for
      const st = QA.overlayState ? QA.overlayState(page, id, M) : { state: 'drawn' };
      const words = st.state === 'drawn' ? '' : st.state === 'held' ? ' · waits for the measurement to finish' : st.state === 'reading' ? ' · reading its recording…' : st.state === 'fetching' ? ' · on its way…'
        : st.state === 'failed' ? ' · couldn’t be read: ' + st.why : ' · nothing to draw in this view: ' + st.why;
      // (an overlay of the run now shown, opened after it was laid over: said so, never a second run in the legend)
      // (never while the page shows a continuous reading, running or stopped: the run then is not what is drawn)
      const isShown = id === (QA.S.server.current || {})[page] && !(QA.S.live && QA.S.live.measurement === page) && !(QA.S.server.liveFrozen && QA.S.server.liveFrozen.measurement === page);
      const tip = st.state === 'reading' ? 'Analysed from its recording as the page is set; drawn when in' : st.state === 'drawn' ? (isShown ? 'This run is now the one shown: remove it as an overlay' : 'Remove this overlay') : 'Not drawn; click to remove this overlay';
      legend.push(`<button type="button" class="legend on${st.state === 'drawn' ? '' : ' ov-' + st.state}" data-act="overlay-remove" data-id="${esc(id)}" data-ov="${esc(st.state)}" title="${esc(tip)}"><span class="swatch" style="border-color: var(${OVC[k % 4]})${st.state === 'drawn' ? '' : '; opacity: .35'}"></span>${esc(ovLabel(run))}${isShown ? ' · now shown' : ''}${esc(((QA.S.overlayData[id] || {}).under || []).map((w) => ' · ' + w).join(''))}${esc(words)} ✕</button>`);
    });
    // what the graph waits for from the run's recording, said in place (read off the window's path)
    const rdNote = !live && r && r.runId ? QA.graphReading(page, M) : '';
    if (rdNote) legend.unshift(`<span class="reading-note" role="status" data-tip="The graph changes when it is in; the page stays usable">${esc(rdNote)}</span>`);
    let views = '';
    const gres = res && QA.isGeneric(res) ? res : null;
    // (a view a setting holds, shown by the list of names' name for it; its stored value unchanged)
    const seg = (key, opts) => `<div class="seg" role="tablist" aria-label="Graph">${opts.map((o) => `<button type="button" data-set="${page}.${key}" data-v="${esc(o)}" id="view-${esc(String(o).replace(/[^A-Za-z0-9]+/g, '-'))}" class="${S[key] === o ? 'on' : ''}" role="tab" aria-selected="${S[key] === o}" aria-controls="plotBox">${esc(QA.termChoice(page, key, o))}</button>`).join('')}</div>`;
    // a DAC's generic result: its own views, whatever the page's setting offers
    if (gres && QA.present && QA.present.dac(page)) views = QA.present.viewSeg(page);
    else if (gres) { const on = dacViewOf(page, gres, S); views = dacViews(gres).length ? `<div class="seg" role="tablist" aria-label="Graph">${dacViews(gres).map((k) => `<button type="button" data-act="dac-view" data-v="${esc(k)}" id="view-${esc(String(k).replace(/[^A-Za-z0-9]+/g, '-'))}" class="${on === k ? 'on' : ''}" role="tab" aria-selected="${on === k}" aria-controls="plotBox">${esc(gres.graph.views[k].title || k)}</button>`).join('')}</div>` : ''; }
    else if (!res && QA.present && QA.present.dacPlanned && QA.present.dacPlanned(page)) views = QA.present.plannedViewSeg(page);     // (a DAC run's views, before the first)
    else if (QA.isThd(page)) views = seg('view', ['Spectrum', 'Bands', 'Waveform', 'Residual', 'X–Y', 'Transfer', 'Envelope', 'Spectrogram'].concat(page === 'gen' && (res ? !!res.recovery : QA.settings().gen.signal === 'Burst' && QA.settings().gen.down !== 'Silent') ? ['Recovery'] : []));
    else if (page === 'noise') views = seg('view', ['Spectrum', 'Bands', 'Waveform', 'Hum', 'Spectrogram', 'Envelope']);
    else if (page === 'fr') views = seg('view', ['Gain', 'Phase', 'Bode', 'Group delay', 'Phase delay', 'Impulse', 'Step', 'Harmonics', 'Spectrogram', 'Nyquist', 'Nichols'].concat(frCoh(res, S) ? ['Coherence'] : []));
    else if (page === 'zout') {
      // (an input's impedance, on show or to come: no damping factor, nothing into a loudspeaker)
      const zr = QA.resultsOn('zout') && QA.resultsOn('zout').results, input = zr ? zr.side === 'input' : QA.settings().zout.side === 'Input';
      views = seg('show', input ? ['Impedance', 'Phase', 'R and X'] : ['Impedance', 'Damping factor', 'Phase', 'R and X', 'Into a loudspeaker']);
    }
    else if (page === 'wave') views = seg('view', ['One period', 'Rising edge', 'Falling edge']);
    else if (page === 'pop') views = seg('view', ['The pop', 'Whole recording']);
    else if (page === 'wf') views = seg('view', ['Deviation', 'Spectrum']);
    else if (page === 'trend') views = seg('show', (QA.settings().trend.signal === 'Tone' ? ['Level', 'Balance', 'THD+N', 'THD', 'Frequency', 'DC'] : ['Level', 'Balance', 'Frequency', 'DC']));
    else if (page === 'maxout') views = ((res ? !!res.burst : QA.settings().maxout.mode === 'Burst') ? seg('view', ['Search', 'Burst waveform']) : '');      // (the run on show's views)
    else if (page === 'imd') views = QA.settings().imd.std === 'Multitone' && QA.settings().imd.mode === 'Single' ? seg('view', ['Spectrum', 'Distortion against frequency']) + (S.view === 'Distortion against frequency' ? ' ' + seg('mtRef', ['All the tones', 'Each tone']) : '') : '';
    // (a page only a DAC plays, and its check page, with no DAC result on show: no views to offer, never another page's)
    else if (page === 'xtalk' || page === 'cmrr' || QA.DAC_ONLY.indexOf(page) >= 0) views = '';
    else if (page === 'imp') views = seg('view', ['Impedance', 'Phase', 'R and X']);
    else {
      const sch = QA.S.schema && QA.S.schema.groups[page] && QA.S.schema.groups[page].show;
      const opts = sch ? sch.choices : ['THD+N', 'Gain'];             // every view the setting offers
      views = `<select data-set="${page}.show" aria-label="Graph" style="height: 28px">${opts.map((o) => `<option value="${esc(o)}"${S.show === o ? ' selected' : ''}>${esc(QA.VIEW_WORDS[o] || o)}</option>`).join('')}</select>`;
    }
    // (between two runs: no views offered, none the run to come may not have, a DAC's or an analogue one's)
    if (!live && QA.arriving(page)) views = '';
    const v = r && r.verdict;
    // the page's own limit, then the limits on other readings and the limit curve where there are any
    const vMore = v && v.more ? v.more.filter((x) => x.state !== 'not read') : [];
    // (the limit with its unit, the measurement's own as the limits' settings give it; a noise page grading its S/N: dB)
    const limField = ((QA.S.schema && QA.S.schema.groups && QA.S.schema.groups.limits) || {})[page] || {};
    // (from the run's own verdict: one graded as S/N is in dB whatever the page's setting is today)
    const limUnit = page === 'noise' && v && (/^S\/N\b/.test(String(v.metric || '')) || (r && /^S\/N/.test(String(r.grade || '')))) ? 'dB' : (limField.unit || '');
    const curveNow = (page === 'fr' || page === 'tvf') && QA.curveNow ? QA.curveNow(page) : null;
    const vText = !v ? '' : (v.limit !== null && v.limit !== undefined ? ' · ' + v.metric + (v.qualifier ? ' (' + v.qualifier + ')' : '') + (v.atLeast ? ' ≥ ' : ' ≤ ') + (page === 'fr' ? String(+(+v.limit).toPrecision(3)) : m(v.limit, Math.abs(v.limit) < 1 ? 2 : 1)) + (limUnit ? '\u00a0' + limUnit : '') : '')
      + (vMore.length ? ' · ' + vMore.filter((x) => x.state !== 'fail').length + ' of ' + vMore.length + ' limits on readings' : '')
      // (a saved curve's outcome only beside the curve it was graded with, as the Limits card compares them)
      + (v.curve && curveNow && !QA.savedCurveIs(r, curveNow) ? ' · the curve shown is not the one in its saved verdict'
        : v.curve ? ' · curve ' + (v.curve.pass === true ? 'held' : v.curve.pass === false ? 'broken' : 'not read in full')
        // a step inside the curve's span with no THD+N figure: named, as the Limits line names it
        + (v.curve.ungraded && v.curve.ungraded.length ? ', not judged at ' + v.curve.ungraded.map((h) => QA.hzShort(h)).join(', ') : '') : '');
    // a pass on some channels only (IMD, Crosstalk: a channel whose range straddles the limit isn't graded): "PASS on L",
    // the why in its title, as the tile says it
    const vPart = QA.partlyGraded(v);
    // a limit set and no channel graded (each one's range straddles it): said where the verdict would stand, with why
    // (a run shown as measured: the verdict saved with it, whatever the limits are now (0.44.0); one graded with Limits
    // off is none)
    const savedR = !live && !!r && r.analysis === 'as measured' && !r.gradedNow;
    // (0.52.0) a run of this page that waits for the person at the bench: its badge says so, never Measuring
    const jw = QA.S.server.job, waitingHere = !!(jw && jw.state === 'waiting' && (jw.progress || {}).measurement === page);
    const unG = !v && !live && r && r.ungraded && (limitsShown() || savedR) ? ['L', 'R'].filter((c) => r.ungraded[c]).map((c) => r.ungraded[c]).join(' ') : '';
    const verdict = v && v.limitsOn !== false && (limitsShown() || savedR) ? `<span class="verdict ${v.pass ? (v.marginal ? 'marginal' : 'pass') : 'fail'}" title="${esc(v.metric || '')}${v.limit !== null && v.limit !== undefined ? (v.atLeast ? ' at least ' : ' at most ') + esc(QA.minus(String(v.limit)) + (limUnit ? '\u00a0' + limUnit : '')) : ''}${vPart ? esc(' · ' + vPart.why) : ''}">${v.pass ? (v.marginal ? 'MARGINAL' : 'PASS') : 'FAIL'}${vPart ? ' on ' + vPart.on : ''}${esc(vText + (!live && r && r.gradedNow ? ' · graded against today’s limits' : ''))}</span>`
      : unG ? `<span class="verdict ungraded" tabindex="0" data-tip="${esc(unG)}" aria-describedby="${QA.tipId(unG)}">Not judged</span>` : '';
    // a live view held after a stop: said stopped and not kept, nothing pulsing
    const liveTag = live && live.stopped ? `<span class="verdict" style="background: var(--panel-2); color: var(--text-2)" title="Continuous mode as it was when it stopped; Save adds it to the run history">Stopped ${esc(QA.timeOfDay(live.stopped.at))} · not saved</span>`
      : live ? `<span class="verdict" style="background: var(--accent-weak); color: var(--accent)"><span class="dot live pulse" style="margin-right: 6px"></span>Continuous · ${live.live ? live.live.averaged + ' of ' + live.live.of + ' averaged' : ''}</span>` : '';
    if (M && M.kind === 'spectrum' && (page === 'noise' || QA.isThd(page))) { const lin = QA.settings()[page].fscale === 'Linear'; legend.push(`<button type="button" class="legend${lin ? ' on' : ''}" data-set="${page}.fscale" data-v="${lin ? 'Log' : 'Linear'}" aria-pressed="${lin}" title="${lin ? 'The frequency axis is linear: each hertz the same width. Click for log' : 'A linear frequency axis: each hertz the same width, harmonics evenly spaced'}">Linear</button>`); }
    legend.push(`<button type="button" class="legend${QA.S.ui.mono ? ' on' : ''}" data-act="mono" aria-pressed="${!!QA.S.ui.mono}" title="${page === 'xtalk' ? 'Tell the traces apart by line, not colour: L→R solid, R→L dashed' : page === 'imp' ? 'Draw the part’s curve without colour' : 'Tell the traces apart by line, not colour: the left solid, the right dashed'}">Monochrome</button>`);
    const snapBtn = M && M.kind === 'spectrum' ? `<button type="button" class="legend${QA.S.ui.snap !== false ? ' on' : ''}" data-act="snap-toggle" aria-pressed="${QA.S.ui.snap !== false}" title="The cursor snaps to the nearest peak">Snap to peaks</button>` : '';
    const pinNote = M ? QA.pins.delta(page, M) : '';
    const zoomBtns = (snapBtn) + (pinNote ? `<span class="legend on" title="Click the graph to pin a reading; click a pin's number to remove it">${esc(pinNote)}</span>` : '') + (M && M.fine ? '<span class="legend on" title="This stretch was fetched again: every FFT bin shows">Full resolution</span>' : '') + (M && M.zoomDepth ? `<span class="legend on" style="gap: 6px">Zoomed${M.zoomDepth > 1 ? ' ×' + M.zoomDepth : ''}<button type="button" class="small-btn" data-act="zoom-back" title="One step out">Back</button><button type="button" class="small-btn" data-act="zoom-reset" title="The whole graph (or double-click it)">Reset</button></span>` : '');
    // the ranges by number: four fields under the legend while Axes is open (a typed zoom: Back and Reset undo it)
    const ax = QA.S.ui.axes && QA.S.ui.axes.page === page ? QA.S.ui.axes : null;
    const axesBtn = M && M.x && !M.growing && !live ? `<button type="button" class="small-btn${ax ? ' on' : ''}" data-act="axes-toggle" aria-pressed="${!!ax}" title="Set the graph’s ranges by number">Axes</button>` : '';
    const axNum = (v) => (ok(v) ? String(+(+v).toPrecision(6)) : '');
    const axField = (k, v, label) => `<label class="axes-field"><span>${label}</span><input type="text" inputmode="decimal" class="num" data-axes="${k}" value="${esc(ax && ax[k] !== undefined ? ax[k] : axNum(v))}" aria-label="${label}"></label>`;
    const axesRow = ax && M && M.x ? `<div class="axes-row" role="group" aria-label="The graph’s ranges">${axField('x0', M.x.lo, 'Across, from')}${axField('x1', M.x.hi, 'to')}<span class="muted">${esc(M.xUnit || '')}</span>`
      + `${axField('y0', M.zoomed ? M.y.lo : null, 'Up, from')}${axField('y1', M.zoomed ? M.y.hi : null, 'to')}<span class="muted">${esc(M.yUnit || '')}</span>`
      + `<button type="button" class="small-btn" data-act="axes-apply" title="Zoom to these ranges">Apply</button>${ax.err ? `<span class="muted" style="color: var(--warn)">${esc(ax.err)}</span>` : '<span class="muted">empty height: the whole height</span>'}</div>` : '';
    const peakBtn = M && M.peak && live && !live.stopped ? `<button type="button" class="small-btn" data-act="peak-reset" title="Start the peak hold again">Reset peaks</button>` : '';
    const recOn = live && QA.S.server.live && QA.S.server.live.recording && !QA.S.server.live.recording.done;
    const recBtn = live && !live.stopped && !recOn ? `<details class="menu"${QA.foldAttrs('menu:record:' + page)}><summary class="small-btn" data-menu="record" title="Record what the inputs hear to a WAV file">Record</summary><div class="menu-items" role="menu" aria-label="Record">${[10, 30, 60, 300].map((sec) => `<button type="button" role="menuitem" data-act="record" data-s="${sec}">${sec < 60 ? sec + ' s' : sec / 60 + ' min'}</button>`).join('')}</div></details>` : '';
    const rOn = !live && r && r.runId;
    const noteBtn = rOn ? `<button type="button" class="small-btn${QA.S.ui.annot ? ' on' : ''}" data-act="annot-toggle" aria-pressed="${!!QA.S.ui.annot}" title="Then click the graph where the note goes">${QA.S.ui.annot ? 'Click the graph' : 'Note'}</button>` : '';
    const pngBtn = rOn ? `<details class="menu"${QA.foldAttrs('menu:png:' + page)}><summary class="small-btn" data-menu="png" title="Save this graph as a picture">PNG</summary><div class="menu-items" role="menu" aria-label="PNG"><button type="button" role="menuitem" data-act="png" data-theme="light">Colour, light</button><button type="button" role="menuitem" data-act="png" data-theme="dark">Colour, dark</button><button type="button" role="menuitem" data-act="png" data-theme="bw">Black and white</button></div></details>` : '';
    const wavBtn = rOn && !live && page !== 'trend' ? `<button type="button" class="small-btn" data-act="run-wav" title="Write this run’s whole recording to a WAV file in the project’s recordings folder">Save recording as WAV</button>` : '';
    const stretchBtn = M && M.kind === 'envelope' && !live ? `<button type="button" class="small-btn" data-act="stretch"${M.zoomed ? '' : ' disabled'} title="${M.zoomed ? 'The spectrum, waveform and level of the stretch shown' : 'Zoom into a stretch first: drag across it, or set it under Axes'}">Spectrum of this stretch</button>` : '';
    // what's left, to be heard: the residual (Level & distortion, the generator), an SMPTE / DIN run's demodulated products
    const listenable = rOn && ((QA.isThd(page) && M && M.kind === 'residual') || (page === 'imd' && r.results && r.results.mode === 'Single' && ['SMPTE', 'DIN', 'Custom'].indexOf(r.results.std) >= 0));
    const playing = QA.S.listen && QA.S.listen.run === (r && r.runId);
    const listenBtn = listenable ? `<button type="button" class="small-btn${playing ? ' on' : ''}" data-act="${playing ? 'listen-stop' : 'listen'}" aria-pressed="${!!playing}" title="${playing ? 'Stop' : 'Play what’s left on the Mac’s speakers, raised to a comfortable level'}">${playing ? 'Stop' + (QA.S.listen.gainDb ? ' (raised ' + m(+QA.S.listen.gainDb, 0) + ' dB)' : '') : 'Listen'}</button>`
      + `<button type="button" class="small-btn" data-act="listen-save" title="Write what’s left (the residual) to a WAV file in the project’s recordings folder">Residual as WAV</button>` : '';
    // the graph's actions together, never one of them alone on the summary's line (at 1280 wide the last dropped onto it)
    legend.push(zoomBtns + peakBtn + `<span class="grow"></span><span class="graph-acts">` + recBtn + stretchBtn + listenBtn + axesBtn + noteBtn + pngBtn + wavBtn + '</span>');
    return QA.badge(6, 'top: -9px; left: -9px') + `<div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; width: 100%"><h2 class="hd" style="font-size: 14px"><b class="graph-title">${esc(M ? M.title : QA.measuring(page) ? 'Measuring' : 'Graph')}</b></h2>${QA.infoBtn(M ? plotTopic(page, M) : 'graph', 'About this graph')}<span class="sub" id="graphHint">${QA.keepUnits(esc(M ? M.hint : ''))}</span><span class="grow"></span>${liveTag}${M && M.growing ? (waitingHere ? '<span class="verdict" style="background: var(--warn-weak); color: var(--warn)" title="The outputs are silent until you carry on: see the banner above">Waiting for you</span>' : '<span class="verdict" style="background: var(--accent-weak); color: var(--accent)"><span class="dot live pulse" style="margin-right: 6px"></span>Measuring</span>') : verdict}${views}</div>`
      + (QA.present && QA.present.of(page) && !live ? QA.present.stimBar(page) : '')
      // (what counts and explains the traces: under the controls; from 1240 to 1439 wide under the plot instead, in
      // #plotCaption, where a legend's explanation belongs)
      + `<div class="graph-tools" style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; width: 100%">${legend.join('')}${QA.band1280() ? '' : `<span class="sub" id="graphChip" style="flex: 1 1 100%; color: var(--text-3)">${QA.keepUnits(esc(M ? M.chip || '' : ''))}</span>`}</div>` + axesRow;
  }

  // What a view needs that the run on show doesn't have
  function needs(page) {
    const v = (QA.settings()[page] || {}).view;
    // (a spectrogram kept that draws nothing with the switches on show: why, worked out from this run and those switches)
    const sgRes = v === 'Spectrogram' && QA.S.results[page] && QA.S.results[page].results;
    const sgKept = sgRes && !QA.isGeneric(sgRes) && sgRes.graph && sgRes.graph.spectrogram;
    if (sgKept && sgWhyOf(sgKept, { L: chOn('L'), R: chOn('R') })) return sgWhyOf(sgKept, { L: chOn('L'), R: chOn('R') });
    const gen = QA.S.results[page] && QA.S.results[page].results;
    // (a run kept with no results on the four pages only the generator plays: nothing to draw in any view, said once
    // above with its one way on; never "press Run")
    // (and on the five of app/present_analog2.py: the same, said once above)
    const five = ['wave', 'maxout', 'pop', 'gen', 'wf'].indexOf(page) >= 0;
    if (QA.S.results[page] && QA.S.results[page].noResults && (['fr', 'zout', 'imp', 'cmrr'].indexOf(page) >= 0 || five)) return 'Run ' + QA.S.results[page].runId + ' saved no results: nothing to draw.';
    if (QA.isGeneric(gen)) {
      // the dac page's Checks with no view of that name: the path checks in words, as plots._draw_dac_checks draws them
      const named = (QA.GENERIC_VIEW_MAP[page] || {})[settingView(page, QA.settings()[page])];
      if (page === 'dac' && named === 'checks') {
        const paths = ((gen.dac || {}).paths || []).filter((p) => p && typeof p === 'object');
        return paths.length ? 'The path checks: ' + paths.map((p) => QA.dacPathLabel(p.name, gen) + ', ' + (QA.DAC_PATH_WORDS.indexOf(p.word) >= 0 ? p.word : 'without one of its four words')).join('; ') + '.'
          : 'No path checks in this run.';
      }
      // (each view by the name its selector gives it, or its own title in the page's words: never a level's code)
      const pv = (QA.present && QA.present.of(page) && QA.present.of(page).views) || [];
      const have = dacViews(gen).map((k) => { const v = pv.find((x) => x.id === k); return v ? v.name : QA.present ? QA.present.named(page, QA.present.public(String(gen.graph.views[k].title || k))) : String(gen.graph.views[k].title || k); })
        .filter((x, i, a) => a.indexOf(x) === i);
      return have.length ? 'Nothing to draw in this view for this run: it draws ' + have.join(', ') + ' (above, beside the title).' : 'This run has no graph: its results are in the cards and the table.';
    }
    const frRes = page === 'fr' && QA.S.results.fr && QA.S.results.fr.results;
    if (frRes && frRes.nothingRead && FR_FREQ_VIEWS.indexOf(v) >= 0) return frRes.nothingRead + '.';
    if (page === 'fr' && v === 'Coherence') return 'Coherence needs the noise method, or two or more log sweeps to compare: set either under Generator and press Run.';
    if (page === 'noise' && v === 'Spectrogram') return 'The spectrogram needs 4 averages or more: each block is one row. Set Averages under Analysis and press Run.';
    if (page === 'fr' && v === 'Spectrogram' && frRes && frRes.method === 'Chirp') {
      // a log sweep with none: its recording held no inputs (the result says so, a null member: plots._draw_spectrogram's
      // rule too), or it was made by an earlier version, which worked none out (no member: its recording gives one)
      return frRes.graph && 'spectrogram' in frRes.graph ? 'This run saved no recording of its inputs to work a spectrogram from.'
        : 'This run was made by an earlier version of the app, which worked out no spectrogram: Recalculate works it out from the run’s recording.';
    }
    if (page === 'fr' && ['Impulse', 'Step', 'Harmonics', 'Spectrogram'].indexOf(v) >= 0) return QA.termChoice('fr', 'view', v) + ' needs the log sweep: choose Log sweep under Generator and press Run.';
    if (page === 'trend') {
      // a tone played, yet no reading had what this view draws (THD with every harmonic below the noise, on a quiet
      // device): say that, not that it only listened
      const t = QA.S.results.trend && QA.S.results.trend.results;
      if (t && t.signal === 'Tone') return (QA.settings().trend || {}).show === 'THD' ? 'THD needs a harmonic above the noise: in every logged sample of this run they were all below it.' : 'THD+N needs the tone heard at the inputs: no logged sample of this run heard it.';
      return 'THD and THD+N need a tone playing: this run only listened.';
    }
    if (page === 'imd' && v === 'Distortion against frequency') {
      // (too few tones for Each tone: two have no tone with a neighbour on each side, so no tone has a band of its own)
      const r = QA.S.results.imd && QA.S.results.imd.results, ch = r && r.channels ? (r.channels.L || r.channels.R || {}) : {};
      if (r && r.std === 'Multitone' && (QA.settings().imd || {}).mtRef === 'Each tone' && (ch.segments || []).length && !(ch.bands || []).length) return 'Each tone needs a tone with a neighbour on either side, and this run played ' + r.tonesN + ' tones: no tone has a band of its own. All the tones shows the gaps between them.';
      return 'Distortion vs frequency is worked out from a multitone run made by this version of the app: press Run.';
    }
    if ((QA.isThd(page) || page === 'noise') && v === 'Envelope') return five ? 'This run was made by a version of the app that saved no envelope.' : 'The envelope is worked out from a run made by this version of the app: press Run.';
    if (page === 'tvf' && (QA.settings().tvf || {}).show === 'Phase') return 'Phase needs the analyzer’s own generator to measure against: the tones of this run came from an outside source.';
    if (page === 'maxout' && v === 'Burst waveform') return 'The burst waveform needs the Burst mode: choose it under Search and press Run.';
    if (page === 'zout' && QA.S.results.zout && QA.S.results.zout.results && QA.S.results.zout.results.side === 'input' && ['Into a loudspeaker', 'Damping factor'].indexOf((QA.settings().zout || {}).show) >= 0) return 'This view needs an output impedance: this run measured the input’s. Impedance, Phase and R and X show it.';
    if (page === 'zout' && (QA.settings().zout || {}).show === 'Into a loudspeaker') return (QA.settings().zout.spk === 'Imported' && !QA.settings().speaker) ? 'This needs your loudspeaker’s impedance, and none has been imported: import a file or use an Impedance run, under Results.' : 'This needs a loudspeaker chosen under Results (Loudspeaker load model): it is worked out from this run, nothing is played.';
    if (QA.isThd(page) && v === 'Spectrogram') {
      if (QA.S.live && QA.S.live.measurement === page) return QA.S.live.stopped ? 'The spectrogram of a block is worked out for runs, not for continuous mode’s view: press Run, or Save.' : 'The spectrogram of a block is worked out for runs, not for continuous mode’s updates: press Save, or Stop and then Run.';
      // the block's frames, from the run itself (sample rate over bin width): the size is blamed only when it is the cause
      const R = QA.S.results[page] && QA.S.results[page].results;
      const sp = R && R.graph && R.graph.spectrum;
      const frames = sp && sp.binHz && R.fs ? Math.round(R.fs / sp.binHz) : null;
      const frame = +((QA.settings()[page] || {}).sgFrame) || 2048;
      if (frames != null && frames >= 2 * frame) return five ? 'This run was made by a version of the app that worked out no spectrogram.' : 'The spectrogram of a block was not worked out for this run: press Run.';
      return 'The spectrogram needs a run whose block holds two frames or more: press Run (a larger FFT size, or a smaller Spectrogram FFT size under Analysis).';
    }
    if (QA.isThd(page) && v === 'Transfer') return 'The transfer curve needs a tone whose frequency the app knows: play one from the generator, or type the fundamental under Analysis.';
    if (page === 'gen' && v === 'Recovery') return 'Recovery needs a burst with a quieter tone between bursts, and a block that holds at least two burst periods (a larger FFT size, or fewer cycles in the period).';
    if (page === 'fr' && (v === 'Nyquist' || v === 'Nichols')) return v + ' has nothing to draw for this run. Press Run.';
    // (a run kept with no results: nothing to draw until its recording is read, never a new run asked for)
    if ((QA.S.results[page] || {}).noResults) return 'Run ' + QA.S.results[page].runId + ' saved no results: Recalculate reads its recording.';
    // (a finished run of the five of app/present_analog2.py that drew nothing here: said of the run, never "press Run")
    if (five && QA.S.results[page] && QA.S.results[page].results) return page === 'wf' && !['L', 'R'].some((c) => (QA.S.results.wf.results.channels || {})[c]) ? 'No test tone was heard in run ' + QA.S.results[page].runId + ': nothing to draw.' : 'Run ' + QA.S.results[page].runId + ' has nothing to draw in this view.';
    return 'This view has nothing to show for this run. Press Run.';
  }

  // -- a step's preview: its spectrum and its triggered waveform, small -------------------------------------------------------------
  let lastPreview = null;
  function previewModels(p) {
    const sp = p.spectrum, fAt = (i) => sp.fmin * Math.pow(sp.fmax / sp.fmin, (i + 0.5) / sp.cols);
    let peak = -999;
    ['L', 'R'].forEach((c) => sp[c + 'mx'].forEach((v, i) => { if (fAt(i) >= 20 && v / 10 > peak) peak = v / 10; }));
    const top = Math.ceil((peak + 4) / 20) * 20;
    const S = { kind: 'spectrum', x: logAxis(sp.fmin, sp.fmax), y: linAxis(top - 160, top, 40), xUnit: 'Hz', yUnit: 'dBV', series: [], markers: [] };
    ['R', 'L'].forEach((c) => { if (chOn(c)) S.series.push({ type: 'cols', g: sp, c, color: chColor(c), width: 1, off: 0 }); });
    const w = p.waveform;
    let mx = 0;
    ['L', 'R'].forEach((c) => w[c].forEach((v) => { mx = Math.max(mx, Math.abs(v)); }));
    const sc = mx >= 0.5 ? [1, 'V'] : mx >= 5e-4 ? [1e3, 'mV'] : [1e6, 'µV'];
    const A = Math.max(mx * sc[0], 1e-9), st = niceStep(2 * A * 1.1, 4), tp = Math.max(st, Math.ceil(A * 1.04 / st) * st);
    const W = { kind: 'wave', x: linAxis(0, w.ms, niceStep(w.ms, 5)), y: linAxis(-tp, tp, st, sgFmt), xUnit: 'ms', yUnit: sc[1], series: [], markers: [] };
    ['R', 'L'].forEach((c) => { if (chOn(c)) W.series.push({ type: 'line', pts: w[c].map((v, i) => [i * w.dt * 1000, v * sc[0]]), color: chColor(c), width: 1.3 }); });
    return [S, W];
  }

  // -- the public part -------------------------------------------------------------------------------------------------------------
  QA.graph = {
    get PAD() { return padOf(M); },          // the margins of the graph on show
    // a spectrogram's colours and span, as the report's (plots.sg_rgb, sg_span): for the tests that hold the two alike
    sg: { rgb: sgRgb, span: sgSpan, plan: (g, S, shown) => { const p = sgPlan(g, S, shown); delete p.data; return p; }, colours: SG_COLOURS, grey: SG_GREY },
    // the axes' ticks and words by kind, as every picture of a graph has them too (app/plots.py log_ticks, lin_ticks,
    // pct_ticks follow these, and tests/test_axes_alike.py holds the two alike)
    axes: { niceStep, linAxis, logAxis, mirrorAxis, pctAxis },
    // The one conversion of the graph's axes into the plot's data coordinates, as a picture is to draw them: each its
    // range, the unit its data is in, the words of its unit, and its ticks (position and words). An axis drawn as log10
    // on a linear scale (impedance, damping factor) is put back into its unit; a level drawn in another unit or as a
    // density (dBu, dBr, W, an external gain: the model's `off`) is put back into the dBV its data is in, its words
    // still the window's; a percentage stays on the dB scale it is drawn on. The picture puts each into its own unit
    // or, where the two units can't be compared, leaves that axis as its painter drew it (app/plots.py window_ticks).
    pictureAxes(Mo) {
      const one = (A, unit, off, words) => {
        if (!A || !unit || !ok(A.lo) || !ok(A.hi) || !(A.hi > A.lo)) return null;
        const at = (v) => (A.log10 ? Math.pow(10, v) : v - off);
        const ticks = (A.ticks || []).filter((t) => ok(t.v) && t.v >= A.lo - 1e-9 * Math.abs(A.hi - A.lo) && t.v <= A.hi + 1e-9 * Math.abs(A.hi - A.lo)).map((t) => [at(t.v), tickText(t, words || unit)]);
        return { lo: at(A.lo), hi: at(A.hi), unit, words: words || unit, ticks, zoomed: !!Mo.zoomed };
      };
      if (!Mo || !Mo.x || !Mo.y) return null;
      const off = ok(Mo.off) && Mo.off !== 0 && (Mo.kind === 'spectrum' || Mo.kind === 'bands') ? Mo.off : 0;
      return { x: one(Mo.x, Mo.xUnit, 0), y: one(Mo.y, Mo.y.pct ? '%' : off ? 'dBV' : Mo.yUnit, off, Mo.y.pct ? '%' : Mo.yUnit) };
    },
    // a loop gain's words and markers for one result: for the tests that hold them to the words of its cards (app/words.py)
    loop: { chip: loopChip, words: loopMarkerWords, turned: loopTurned, markers: (res, view) => { const x = { markers: [] }; loopMarkers(res, x, view); return x.markers; } },
    model: () => M,
    // a tick's words as the graph draws them (an axis of levels signed): for a reader of the model's ticks
    tickWords: (t, unit) => tickText(t, unit),
    // what the page's graph draws, for a writer to be given whole: the drawn model's own, else resolved as it would be
    // (always resolved now, from the page's run and settings as they stand: the overlays drawn are the graph's own only
    // while it is on screen showing that run)
    selection(page) {
      const r = QA.S.results[page], settings = QA.settings();
      if (!(r && r.runId && r.results && settings && settings[page])) return null;
      const drawn = M && M.selection && QA.page() === page && M.selection.page === page && M.selection.runId === r.runId ? M.selection.overlays : [];
      return selectionOf(page, r, settings[page], drawn);
    },
    // A graph's canvas, one picture to a screen reader: named by the graph's title, described by the lines the page
    // writes under it (those of `ids` drawn and holding words); set only where they change
    said(cv, name, ids) {
      if (!cv || !cv.setAttribute || !cv.getAttribute) return;
      const by = ids.filter((id) => { const e = document.getElementById(id); return e && !(e.classList && e.classList.contains('hidden')) && String(e.textContent || '').trim(); }).join(' ');
      if (cv.getAttribute('role') !== 'img') cv.setAttribute('role', 'img');
      if (cv.getAttribute('aria-label') !== name) cv.setAttribute('aria-label', name);
      if (cv.textContent !== name) cv.textContent = name;                 // (a canvas's own fallback words: the same)
      if ((cv.getAttribute('aria-describedby') || '') !== by) { if (by) cv.setAttribute('aria-describedby', by); else cv.removeAttribute('aria-describedby'); }
      const box = cv.id === 'plot' ? document.getElementById('plotBox') : null, tab = document.querySelector('#graphHead [role="tab"][aria-selected="true"]');
      if (box && box.setAttribute) {
        if (tab && tab.id) { if (box.getAttribute('role') !== 'tabpanel') box.setAttribute('role', 'tabpanel'); if (box.getAttribute('aria-labelledby') !== tab.id) box.setAttribute('aria-labelledby', tab.id); }
        else if (box.getAttribute('role')) { box.removeAttribute('role'); box.removeAttribute('aria-labelledby'); }
      }
    },
    render(page, again) {
      const cv = document.getElementById('plot');
      const pb = document.getElementById('plotBox'), hpx = QA.plotHeight() + 'px';
      if (pb.style.height !== hpx) pb.style.height = hpx;          // the canvas follows: its size is part of the draw key
      const settings = QA.settings();
      const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
      // a measurement of this page in progress: the run before is put away (it comes back if this one is cancelled); a sweep draws itself
      const busy = live ? null : QA.measuring(page);
      const growing = !!(QA.S.growing && QA.S.growing.meas === page && QA.S.growing.points.length);
      const arriving = !busy && !live && QA.arriving(page);
      const away = (!!busy && !growing) || arriving;
      const key = JSON.stringify([away, page, QA.S.ui.zoomRev || 0, (QA.S.server.references || []).map((r) => r.id + (r.shown ? '+' : '-') + (QA.S.refData && QA.S.refData[r.id] ? 'd' : '')), live ? 'live' + live.seq : QA.S.resultsKey[page], settings[page], settings.limits, settings.thd.units, QA.S.growing && QA.S.growing.meas === page ? QA.S.growing.series + ':' + QA.S.growing.points.length : 0,
        QA.S.server.overlays[page], (QA.S.server.overlays[page] || []).map((id) => ((QA.S.overlayData[id] || {}).key || '') + '|' + ((QA.S.overlayData[id] || {}).loading || '')), QA.S.ui.showL, QA.S.ui.showR,
        QA.theme(), QA.S.ui.drag ? QA.S.ui.drag.value : null, cv.clientWidth, cv.clientHeight, (QA.S.ui.dacView || {})[page] || null,
        QA.present ? QA.present.key(page) : '']);
      if (key !== lastKey) {
        lastKey = key;
        try { M = away ? null : model(page); } catch (e) { M = null; QA.report('graph', e); }
        draw(cv, M);
        // the second pane: another view of the same run, drawn small, with no cursor or zoom of its own
        const want = (settings[page] || {}).panes, box2 = document.getElementById('plot2Box'), t2 = document.getElementById('plot2Title');
        let M2 = null;
        if (M && !M.growing && want && want !== 'None' && want !== settings[page].view) { try { M2 = model0(page, want, 'plot2'); } catch (e) { M2 = null; QA.report('graph', e); } }
        box2.classList.toggle('hidden', !M2);
        t2.classList.toggle('hidden', !M2);
        if (M2) { t2.innerHTML = '<b>' + QA.esc(M2.title || want) + '</b> · ' + QA.esc(M2.hint || ''); draw(document.getElementById('plot2'), M2, true); QA.graph.said(document.getElementById('plot2'), M2.title || want, ['plot2Title']); }
      }
      QA.setHTML(document.getElementById('graphHead'), headHtml(page, M));
      const cap = document.getElementById('plotCaption'), capText = QA.band1280() && M && M.chip ? M.chip : '';
      cap.classList.toggle('hidden', !capText);
      QA.setHTML(cap, capText ? QA.keepUnits(QA.esc(capText)) : '');
      // (the picture's name and words, said once its empty message, where it has one, is settled below)
      const sayIt = () => QA.graph.said(cv, M ? M.title : QA.measuring(page) ? 'Measuring' : 'Graph', ['graphHint', 'graphChip', 'plotCaption', 'plotEmpty']);
      // (the plot's height reckoned again now the head and the line under it are laid out: where it differs, this same
      // draw is made again at it, once, so the height shown is never one draw late)
      if (!again && pb.style.height !== QA.plotHeight() + 'px') { lastKey = null; this.render(page, true); return; }
      // the notes of this view, by number, under the graph
      const rr = QA.S.results[page], nl = document.getElementById('noteList');
      const mine = (!live && rr && rr.annotations ? rr.annotations : []).filter((a) => QA.noteHere(page, a));
      nl.classList.toggle('hidden', !mine.length || !M || !!M.growing);
      QA.setHTML(nl, mine.map((a, i) => `<span><b>${i + 1}</b>${QA.esc(a.text)}${a.x2 !== undefined ? ' <span class="muted">(a box)</span>' : ''}</span>`).join(''));
      // (a marker that had the keyboard keeps it: the overlay is drawn again for the new size, the same marker found by its id)
      const ov = document.getElementById('plotOverlay'), act = document.activeElement;
      const mk = act && ov.contains(act) && act.getAttribute('data-act') === 'marker' ? act.getAttribute('data-id') : null;
      QA.setHTML(ov, M && M.growing ? '' : overlayHtml(page, M));
      if (mk !== null && document.activeElement !== act) { const b = Array.prototype.find.call(ov.querySelectorAll('[data-act="marker"]'), (x) => x.getAttribute('data-id') === mk); if (b) b.focus({ preventScroll: true }); }
      const empty = document.getElementById('plotEmpty');
      const job = QA.S.server.job;
      const running = job && job.state === 'running' && job.measurements.indexOf(page) >= 0;
      empty.classList.toggle('top', !!busy && growing);
      if (busy) { QA.setHTML(empty, busyHtml(busy, growing)); sayIt(); return; }
      if (arriving) {
        // (another run on show than the results to hand: never the run before drawn; its own being read, or not readable)
        const cur = QA.S.server.current[page];
        QA.setHTML(empty, (QA.S.resultsFailed || {})[page] === cur ? 'Run ' + QA.esc(cur) + ' couldn’t be read: the page asks for it again.' : 'Reading run ' + QA.esc(cur) + '…');
        sayIt();
        return;
      }
      QA.setHTML(empty, M ? '' : live ? 'Continuous: waiting for the first block…' : QA.S.server.job && QA.S.server.job.state === 'waiting' ? 'Waiting for you: see the banner above.' : running ? 'Measuring…'
        : QA.S.results[page] ? needs(page) : QA.present && QA.present.converter(page) ? 'Not read on a DAC project: see above.'
        // (fix 2, item 16: a DAC page whose DAC is not checked at this format invites no Run: the DAC check first, its way)
        : QA.dacUnchecked && QA.dacUnchecked(page) ? 'No run yet: the DAC check comes first. <button type="button" class="linkish" data-act="nav" data-page="dac">Open DAC: device and path</button>'
        // (a run that needs what the project does not give yet: said before Run, with the way to the Project page)
        : QA.needs && QA.needs(page) ? 'No run yet. ' + QA.esc(QA.needs(page)) + ' ' + QA.needsWay(QA.needsTo(page), page)
        : 'No run yet. Press Run' + (QA.runWays(page) ? (QA.runsUntilStopped(page) ? ': it runs until stopped (Continuous is on)' : ' for one run (Continuous is off)') : '') + '.');
      sayIt();
    },
    invalidate() { lastKey = null; },
    // a run on show with no graph in any view: a DAC run that kept none (its readings in the cards and the table), or a
    // Wow & flutter run that heard no test tone (Graph first stands the page as with the settings on the right then)
    none(page) {
      const r = QA.resultsOn(page), res = r && r.results;
      if (!res) return false;
      if (QA.isGeneric(res)) return !dacViews(res).length;
      return page === 'wf' && !['L', 'R'].some((c) => (res.channels || {})[c]);
    },
    // a DAC's generic result on a page: the view of it drawn (its own name, or null for none), the page's setting that
    // names a view, and the label that setting holds as plots.view_setting reads it from the settings given
    dacSettingView(page, S) { return settingView(page, S); },
    dacView(page) { const r = QA.S.results[page]; return r && QA.isGeneric(r.results) ? (QA.present && QA.present.dac(page) ? QA.present.view(page) : dacViewOf(page, r.results, QA.settings()[page])) : null; },
    dacViewLabel(page, v) { return dacLabelOf(page, v); },
    // a generic result's view drawn as a model (the self-test and the tests draw each one in turn)
    dacModel(page, res, v) { return genericModel(page, res, v); },
    drawPreview(p) {
      const a = document.getElementById('prevSpec');
      const key = JSON.stringify([p.i, p.f, p.dbv, QA.S.ui.showL, QA.S.ui.showR, QA.theme(), a.clientWidth, a.clientHeight, a.width]);
      if (key === lastPreview) return;               // the render loop runs on every mouse move: draw only when it changed
      lastPreview = key;
      const ms = previewModels(p);
      draw(document.getElementById('prevSpec'), ms[0], true);
      draw(document.getElementById('prevWave'), ms[1], true);
    },
    // The pointer: x in the plot as 0..1, or null outside.
    pointer(ev) {
      const cv = document.getElementById('plot');
      const rc = cv.getBoundingClientRect(), PAD = padOf(M);
      const t = (ev.clientX - rc.left - PAD.l) / (rc.width - PAD.l - PAD.r);
      const inside = t >= 0 && t <= 1 && ev.clientY - rc.top >= PAD.t && ev.clientY - rc.top <= rc.height - PAD.b;
      return inside ? t : null;
    },
    // A point on the plot in pixels from the canvas corner, and in the axes' own units; null outside the plot.
    at(ev) {
      if (!M) return null;
      const cv = document.getElementById('plot');
      const rc = cv.getBoundingClientRect(), PAD = padOf(M);
      const px = ev.clientX - rc.left, py = ev.clientY - rc.top;
      const tx = (px - PAD.l) / (rc.width - PAD.l - PAD.r), ty = (py - PAD.t) / (rc.height - PAD.t - PAD.b);
      if (tx < 0 || tx > 1 || ty < 0 || ty > 1) return null;
      return { px, py, x: M.x.inv(tx), y: M.y.log ? M.y.inv(1 - ty) : M.y.hi - ty * (M.y.hi - M.y.lo) };
    },
    // The value at a y position, for the limit handle.
    valueAt(clientY) {
      if (!M) return null;
      const cv = document.getElementById('plot');
      const rc = cv.getBoundingClientRect(), PAD = padOf(M);
      const ph = rc.height - PAD.t - PAD.b;
      const t = (clientY - rc.top - PAD.t) / ph;
      return M.y.log ? M.y.inv(1 - t) : M.y.hi - t * (M.y.hi - M.y.lo);
    },
  };
})();
