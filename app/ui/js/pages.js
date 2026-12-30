'use strict';
// The window's chrome: header, navigator, title bar (with the amber and blue change notes), banners, the
// table, the steps table, the film strip, page extras, the footer and the hookup sheet.
(() => {
  const QA = window.QA, esc = QA.esc, m = QA.m, sg = QA.sg;
  const ICON = {
    // undo and redo as toolbars draw them: an arrowhead at the lower left (right) and an arc sweeping back over from the other side
    undo: 'M4 7.5v6h6M20 17.5a8 8 0 0 0-8-8c-2.4 0-4.5 1-6 2.6L4 13.5',
    redo: 'M20 7.5v6h-6M4 17.5a8 8 0 0 1 8-8c2.4 0 4.5 1 6 2.6l2 1.4',
    session: 'M6 3.5h8.5l4 4v13H6zM14.5 3.5v4h4M9 12h6.5M9 15.5h4.5',
    analyzer: 'M3.5 6.5h17v11h-17zM7 10.5h4M7 13.5h2.5M15.5 12a1.6 1.6 0 1 0 .01 0',
    signal: 'M3 12h4l2-5 3 10 2.5-7 1.5 2H21',
    dac: 'M4.5 6.5h15v11h-15zM7.5 14.5v-5h2v5h2v-5h2v5h2v-5h1.5',       // a box with a stair of codes: a DAC

    play: 'M7 4.8v14.4L19 12z',
    stop: 'M6 6h12v12H6z',
  };
  const svg = (d, size, fill) => `<svg width="${size || 17}" height="${size || 17}" viewBox="0 0 24 24" class="ico" aria-hidden="true"${fill ? ' style="fill: currentColor; stroke: none"' : ''}><path d="${d}"></path></svg>`;
  const badge = (n, pos) => (QA.S.ui.explain ? `<span class="badge" style="${pos}">${n}</span>` : '');
  const chText = (w) => (w.outs.length === 2 ? 'both channels' : w.outs[0] === 'L' ? 'left channel' : 'right channel');
  const rangeText = (r) => (r === 'Auto' ? 'input automatic' : 'input ' + (r ? '+' + r : '0') + ' dBV');
  const time = (iso) => (iso ? iso.slice(11, 16) : '');
  const day = (iso) => QA.fmtDay(iso);

  // -- the quiet first reading (0.45.0): the four pages that play at a generator level with no probe play the same signal
  // 40 dB lower first, both inputs read. Whether the page's next run has one, and the sentence that says so (the help
  // topic quiet_first's first paragraph: said on Run's hover, in the Guide's steps and under the page's level)
  QA.quietFirst = (page) => {
    const S = QA.settings();
    if (!S || !QA.isMeas(page) || QA.dacRun(page, S)) return false;
    return page === 'gen' || page === 'imp' || (page === 'trend' && S.trend.signal === 'Tone') || (page === 'wf' && S.wf.source === 'The analyzer');
  };
  QA.quietWords = () => { const T = (((QA.S || {}).help || {}).topics || {}).quiet_first; return T && T.paras ? T.paras[0] : ''; };

  // -- what a measurement will play, in words (the hookup sheet, the navigator, the title bar) ------------------------------
  QA.playText = (meas) => {
    const S = QA.settings(), w = QA.wiring(S.path), where = 'on ' + (w.outs.length === 2 ? 'both channels' : 'the ' + chText(w));
    const at = (lv) => m(lv, 1) + ' dBV at the device';
    const dr = QA.drive(meas);
    const out = (d) => (d.err ? 'a level it can’t set: ' + d.err : d.text + ' at the device’s output (quiet probes from ' + m(QA.probeLevel(d.targetDbv, 80), 1) + ' dBV measure the gain first; never above ' + QA.ceilingText() + ' at the device)');
    const atLv = (lv) => (dr ? out(dr) : at(lv));
    // the tones a stepped run plays, lowest to highest, as they are played (a band's ends need not be tones of its
    // spacing: 20 Hz to 20 kHz in ISO thirds plays 25 Hz to 20 kHz); the band asked for where none would play
    const span = (pts, g) => { const f = (pts || []).filter((x) => isFinite(x) && x > 0); return f.length ? QA.hzShort(Math.min.apply(null, f)) + ' to ' + QA.hzShort(Math.max.apply(null, f)) : QA.hzShort(g.start) + ' to ' + QA.hzShort(g.stop); };
    if (QA.dacRun(meas, S)) {
      // a DAC plays [design 12.3, 12.4]: codes to the device, or test files this computer (or the person) plays, never
      // the analyzer's outputs; a DAC's own page before a digital source is chosen says one is needed
      const d = S.dac, dev = QA.dacDevice(S);
      // (Generator chosen: one statement of it, fix 2 item 14, and nothing said of the analyzer's outputs staying silent)
      if (!QA.isDigital(S)) return QA.GEN_CHOSEN;
      return (d.source === 'Test files' ? (d.player === 'I play them' ? 'test files you play to the DAC, ' : 'signals this computer plays to the DAC, ') + QA.dacFormat(d)
          : 'codes to ' + (dev ? dev.name : 'the audio device, once one is chosen under Signal source') + ', ' + QA.dacFormat(d)) + '; the analyzer’s outputs stay silent';
    }
    if (meas === 'noise') return 'nothing: the outputs stay off';
    if (meas === 'gen') return QA.genText(S.gen) + ' at ' + m(S.gen.level, 1) + ' dBV (a peak as a sine’s), play time about ' + QA.secs(QA.genPlays(S.gen).s) + ' (whole blocks), without a break, ' + where;
    if (meas === 'pop') return 'nothing: it listens for ' + S.pop.duration + ' s while you switch the device';
    if (meas === 'wf') return S.wf.source === 'The analyzer' ? S.wf.carrier + ' Hz at ' + m(S.wf.level, 1) + ' dBV' + (+S.wf.depth > 0 ? ', its speed swinging ±' + S.wf.depth + ' % at ' + S.wf.rate + ' Hz' : '') + ' for ' + S.wf.duration + ' s, ' + where
      : 'nothing: it listens for ' + S.wf.duration + ' s to ' + (QA.isDigital(S) ? 'a steady ' + S.wf.carrier + ' Hz tone played to the converter' : 'the test record or tape playing its ' + S.wf.carrier + ' Hz');
    if (meas === 'fr') return (S.fr.method === 'Stepped' ? QA.stepPoints(S.fr, 'fr').length + ' steady tones from ' + span(QA.stepPoints(S.fr, 'fr'), S.fr) : (S.fr.method === 'Noise' ? (S.fr.noise === 'Pink' ? 'pink' : 'white') + ' noise, peaks as a sine’s,' : 'a log sweep') + ' from ' + QA.hzShort(S.fr.start) + ' to ' + QA.hzShort(S.fr.stop)) + ' at ' + atLv(S.fr.level) + ' ' + where;
    if (meas === 'tvf' && QA.tvfListens(S)) return 'nothing: it listens for up to ' + QA.secs(+S.tvf.listen) + ' to the tones an outside source plays, and records each as a step';
    if (meas === 'tvf') return QA.stepPoints(S.tvf, 'tvf').length + ' tones ' + (S.tvf.pts === 'Custom' ? 'from your list' : 'from ' + span(QA.stepPoints(S.tvf, 'tvf'), S.tvf)) + ' at ' + atLv(S.tvf.level) + ' ' + where;
    if (meas === 'cmrr') return QA.stepPoints({ start: S.cmrr.start, stop: S.cmrr.stop, pts: S.cmrr.pts, spacing: 'Log' }, 'tvf').length + ' tones from ' + span(QA.stepPoints({ start: S.cmrr.start, stop: S.cmrr.stop, pts: S.cmrr.pts, spacing: 'Log' }, 'tvf'), S.cmrr) + ' at ' + at(S.cmrr.level) + ' ' + where + (String(S.cmrr.method || '').indexOf('IEC') === 0 ? ', then the same in three more passes: the input rewired for common mode, then 10 Ω in each leg in turn' : ', then, after you rewire the input for common mode, the same again');
    if (meas === 'trend') return S.trend.signal === 'Tone' ? QA.hzShort(S.trend.freq) + ' at ' + at(S.trend.level) + ' for ' + QA.clock(S.trend.duration) + ', without a break, ' + where : 'nothing: it listens for ' + QA.clock(S.trend.duration);
    if (meas === 'maxout') {
      const X = S.maxout;
      return (X.mode === 'Across frequency' ? 'tones from ' + QA.hzShort(X.start) + ' to ' + QA.hzShort(X.stop) : QA.hzShort(X.freq) + (X.mode === 'Burst' ? ', steady and then in bursts' : '')) + ', rising from ' + m(X.startLevel, 1) + ' dBV until ' + X.metric + ' reaches ' + X.target + ' %, no higher than ' + at(X.top) + ', ' + where;
    }
    if (meas === 'imp') return 'a log sweep from ' + QA.hzShort(S.imp.start) + ' to ' + QA.hzShort(S.imp.stop) + ' at ' + at(S.imp.level) + ' on OUT L alone, through the ' + S.session.rs + ' Ω series resistor into ' + (S.session.device || 'the part');
    if (meas === 'xtalk') {
      const X = S.xtalk;
      return (X.method === 'Sweep' ? 'a log sweep from ' + QA.hzShort(X.start) + ' to ' + QA.hzShort(X.stop) : QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf').length + ' tones from ' + span(QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf'), X)) + ' at ' + atLv(X.level) + ', on the left output alone, then the right';
    }
    if (meas === 'imd') {
      const I = S.imd, sw = I.mode === 'Sweep', d = QA.drive('imd');
      const tonesT = { SMPTE: (I.lowTone === 'Off the mains' && S.noise && +S.noise.mains === 60 ? 50 : 60) + ' Hz and 7 kHz (4:1)', DIN: '250 Hz and 8 kHz (4:1)', CCIF: '19 and 20 kHz', DIM30: 'a 3.15 kHz square and a 15 kHz sine (DIM 30)', DIM100: 'a 3.15 kHz square and a 15 kHz sine (DIM 100)', Custom: QA.hzShort(I.f1) + ' and ' + QA.hzShort(I.f2) + ' (' + I.ratio + ':1)', Multitone: I.mtSpacing === 'Number of tones' ? I.mtCount + ' tones at once, logarithmically spaced' : { 3: '31 tones at once, three to an octave', 6: '61 tones at once, six to an octave', 12: '121 tones at once, twelve to an octave' }[I.mtDensity || 3], NPR: 'pink noise with notches', 'Three-tone': QA.hzShort(I.tf1) + ', ' + QA.hzShort(I.tf2) + ' and ' + QA.hzShort(I.tf3) + (+I.tl2 || +I.tl3 ? ' (the middle and upper tones at ' + QA.sg(+I.tl2, 1) + ' and ' + QA.sg(+I.tl3, 1) + ' dB against the lower)' : ', equal') }[I.std];
      // (a typed count over the most that fit: nothing plays, and the card says the count asked and the most that fit)
      if (I.std === 'Multitone' && I.mtSpacing === 'Number of tones' && +I.mtCount > QA.mtMost(QA.rate(), I.fft)) return 'nothing: ' + I.mtCount + ' tones asked, and at most ' + QA.mtMost(QA.rate(), I.fft) + ' fit at this FFT size and rate';
      if (I.mode === 'Frequency') return tonesT + ' moved through the band from ' + QA.hzShort(I.fStart) + ' to ' + QA.hzShort(I.fStop) + ', at ' + atLv(I.level) + ' (a peak as a sine’s), ' + where;
      return tonesT + (sw ? ', stepping ' + (d ? (d.err ? '—' : QA.outText(d.lo, d)) + ' up to ' + out(d) : 'from ' + m(I.from, 1) + ' to ' + at(I.to)) : ' at ' + atLv(I.level)) + ' (a peak as a sine’s), ' + where;
    }
    if (meas === 'wave') {
      const W = S.wave, by = W.drive === 'Output volts';
      return 'a ' + W.shape.toLowerCase() + ' wave at ' + QA.hzShort(W.freq) + ', ' + (by ? W.outVpp + ' V peak to peak at the device’s output at the gain a sine probe reads first' + (W.shape === 'Square' ? ' (the step between the flat tops; overshoot and sag come on top)' : '') : W.vpp + ' V peak to peak at the device') + ' ' + where;
    }
    if (meas === 'zout') {
      const Z = S.zout, R1 = QA.loadOhms(), R2 = +Z.load2, ld = (r) => (r > 0 ? r + ' Ω' : Z.openOk ? 'no load' : 'a load not entered');
      return QA.stepPoints({ start: Z.start, stop: Z.stop, pts: Z.pts, spacing: 'Log' }, 'tvf').length + ' tones from ' + span(QA.stepPoints({ start: Z.start, stop: Z.stop, pts: Z.pts, spacing: 'Log' }, 'tvf'), Z) + ' at ' + atLv(Z.level) + ' ' + where
        + (Z.side === 'Input' ? ', direct, then, after you put them in, through ' + QA.ohms(Z.rs) + ' in series with each leg that plays' : ', into ' + ld(R1) + ', then, after you swap it, into ' + ld(R2));
    }
    if (meas === 'tvl') return QA.hzShort(S.tvl.freq) + ', stepping from ' + (dr ? (dr.err ? '—' : QA.outText(dr.lo, dr)) + ' up to ' + out(dr) : m(S.tvl.from, 1) + ' to ' + at(S.tvl.to)) + ', ' + where;
    if (S.thd.wave !== 'Sine') return 'nothing: listen only';
    // the frequency as it plays: Round to FFT bin moves it to a bin (the Generator frequency's hint says the same)
    const f0 = +S.thd.freq, fr0 = S.thd.round === 'On' ? QA.binCentred(f0, QA.rate(), +S.thd.fft) : f0;
    const thdHz = Math.abs(fr0 - f0) < 0.0005 ? QA.hz(f0) : fr0.toFixed(fr0 < 100 ? 3 : 2) + ' Hz';
    if (dr) return thdHz + ' at ' + out(dr) + ' ' + where;
    // the volts on the analyzer's terminals: with an attenuator after the outputs they play that much more than the device gets
    const padDb = S.session.dut === 'jig' ? 0 : Math.max(0, +S.path.pad || 0);
    const v = Math.pow(10, (S.thd.level + padDb) / 20);
    const vt = (x) => (x >= 1 ? x.toFixed(2) + ' V' : (x * 1000).toFixed(0) + ' mV');
    const padT = padDb ? ', ' + m(padDb, padDb % 1 ? 1 : 0) + ' dB more than the device gets, for the attenuator to take off' : '';
    return thdHz + ' at ' + at(S.thd.level) + ' ' + where + ': ' + (w.bal ? vt(v) + ' across each OUT+ and OUT− pair, ' + vt(v / 2) + ' on each leg' : vt(v) + ' on each OUT+ that plays') + padT;
  };
  QA.genText = (G) => ({ Sine: 'a sine at ' + QA.hzShort(G.freq), 'Two tones': QA.hzShort(QA.binCentred(G.freq, QA.rate(), G.fft)) + ' and ' + QA.hzShort(QA.binCentred(G.f2, QA.rate(), G.fft)) + ', ' + G.ratio + ':1', 'White noise': 'white noise', 'Pink noise': 'pink noise',
    Burst: 'a ' + QA.hzShort(G.freq) + ' burst, ' + G.on + ' cycles in ' + G.period, AM: QA.hzShort(G.freq) + ' with ' + G.depth + ' % AM at ' + QA.hzShort(QA.binCentred(G.modHz, QA.rate(), G.fft)), FM: QA.hzShort(G.freq) + ' with ±' + G.deviation + ' Hz FM at ' + QA.hzShort(QA.binCentred(G.modHz, QA.rate(), G.fft)),
    File: (G.file ? String(G.file).split('/').pop() : 'a file') + ', looped' }[G.signal] || 'a ' + G.signal.toLowerCase() + ' wave at ' + QA.hzShort(G.freq));
  // engine.needs_tone, for settings the app hasn't worked the list out under: a state with no dac block. tests/test_dac_window.py holds it to the engine's over every measurement and every choice
  // that decides it, so the two can't drift apart.
  QA.toneUnder = (meas, S) => {
    if (QA.dacRun(meas, S)) return false;            // a DAC plays: the analyzer's outputs stay silent [design 12.4]
    if (meas === 'noise' || meas === 'pop') return false;
    if (meas === 'thd') return S.thd.wave === 'Sine';
    if (meas === 'trend') return S.trend.signal === 'Tone';
    if (meas === 'wf') return S.wf.source === 'The analyzer';
    if (meas === 'tvf') return !QA.tvfListens(S);
    return true;
  };
  // Whether the analyzer's outputs play for this page as the project stands: the app's own list (GET /state's
  // dac.silent, engine.needs_tone under the settings in force), the one place the window takes it from [design 12.4]
  QA.needsTone = (meas) => {
    const d = QA.S.server && QA.S.server.dac;
    return d && Array.isArray(d.silent) ? d.silent.indexOf(meas) < 0 : QA.toneUnder(meas, QA.settings());
  };
  // Whether Run opens the hookup sheet first (while the hookup is not confirmed), and the title bar shows the
  // confirmation: a DAC run always (it plays only with its own hookup confirmed [design 12.3]); an analogue run as the
  // window has always asked, before everything but Noise & hum and a Level & distortion without its sine. That includes
  // the pages that only listen (switching transients, a record's wow and flutter, a sweep from an outside source,
  // readings over time when listening): they read through the same hookup, so what they read means nothing unless it is
  // as drawn.
  QA.asksHookup = (meas, S) => {
    S = S || QA.settings();
    if (QA.dacRun(meas, S)) return true;
    return meas === 'noise' ? false : meas === 'thd' ? S.thd.wave === 'Sine' : true;
  };
  // The wait for the input to settle where it acts on a digital run (app.settings dac.settleS's rule: an audio device,
  // or test files of PCM this computer plays), seconds; and about how long one part of a digital run takes: on the
  // test-file route the 0.1 s before the player starts, the file's 2.3 s header, the wait (or the 0.25 s lead), the
  // reading and about 1.4 s of records' overhead (as the simulated player measures it); from an audio device the
  // wait and the reading and half a second
  QA.dacWait = (S) => {
    const d = (S || QA.settings()).dac || {};
    return d.source === 'Audio device' || (d.source === 'Test files' && d.format !== 'DSD' && d.player !== 'I play them') ? Math.max(0, +d.settleS || 0) : 0;
  };
  QA.dacPartS = (S) => {
    const d = (S || QA.settings()).dac || {}, w = QA.dacWait(S), r = +d.acquisitionS || 1.4;
    return d.source === 'Test files' ? 0.1 + 2.3 + Math.max(0.25, w) + r + 1.4 : w + r + 0.5;
  };
  // (with: the settings of a step about to run, over the page's: a recipe's prompt gives them)
  QA.estimate = (meas, withS) => {
    const S = withS ? Object.assign({}, QA.settings(), withS, { analyzer: Object.assign({}, QA.settings().analyzer, withS.analyzer || {}) }) : QA.settings(), rate = QA.rate();
    // a sweep a DAC plays: its plan's parts (the program's planner: GET /state's dac.plan), each a part's time; none known
    // (a step of a sequence, a plan not here yet): no time (NaN), never the analogue plan's
    if (meas === 'tvl' && QA.dacRun(meas, S)) return NaN;    // (a converter's level sweep: no plan here gives its time)
    if ((meas === 'xtalk' || meas === 'tvf') && QA.dacRun(meas, S)) { const p = withS || !QA.dacPlan ? null : QA.dacPlan(meas, S, null); return p && p.parts ? p.parts * QA.dacPartS(S) : NaN; }
    if (meas === 'thd') return S.thd.fft * S.thd.avg / rate + 0.4 + (S.thd.xtalk === 'On' && S.path.chan === 'Both' ? 2 * S.thd.fft / rate + 0.3 : 0) + (S.thd.range === 'Auto' ? 0.5 : 0) + (S.thd.snr === 'Measured' && S.thd.wave === 'Sine' ? 2 * S.thd.fft / rate + 1 : 0);
    if (meas === 'noise') return S.noise.fft * S.noise.avg / rate + 0.4 + (S.noise.floors === 'Off' ? 0 : (S.noise.floors === 'On' ? 2 : 8) * (32768 / rate + S.analyzer.settle));
    if (meas === 'fr') return S.fr.method === 'Stepped' ? QA.stepTime(QA.stepPoints(S.fr, 'fr').length, 32768, S.fr.dwell) : S.fr.method === 'Noise' ? (S.fr.periodic === 'Random' ? S.fr.nfft * (S.fr.navg + 1) / 2 : 2 * S.fr.nfft * S.fr.navg) / rate + 0.5 : (S.fr.len / rate + 0.5) * (S.fr.sweeps || 1);
    if (meas === 'imp') return S.imp.len / rate + 0.6;
    if (meas === 'trend') return S.trend.duration + S.trend.fft / rate + 1.5;
    if (meas === 'pop') return S.pop.duration + 1;
    if (meas === 'wf') return S.wf.duration + 1;
    if (meas === 'gen') return QA.genPlays(S.gen, rate).s + (S.gen.range === 'Auto' ? 0.6 : 0.3);
    if (meas === 'cmrr') return (String(S.cmrr.method || '').indexOf('IEC') === 0 ? 4 : 2) * QA.stepTime(QA.stepPoints({ start: S.cmrr.start, stop: S.cmrr.stop, pts: S.cmrr.pts, spacing: 'Log' }, 'tvf').length, S.cmrr.fft, S.cmrr.dwell) + 3;
    if (meas === 'maxout') return (S.maxout.mode === 'Across frequency' ? Math.max(1, QA.stepPoints({ start: S.maxout.start, stop: S.maxout.stop, pts: S.maxout.pts, spacing: 'Log' }, 'tvf').length) * 9 : S.maxout.mode === 'Burst' ? 24 : 16) * (S.maxout.fft / rate + 0.15);
    if (meas === 'xtalk' && S.xtalk.method === 'Sweep') return 2 * (S.xtalk.len / rate + 0.5);
    if (meas === 'xtalk') return 2 * QA.stepTime(QA.stepPoints({ start: S.xtalk.start, stop: S.xtalk.stop, pts: S.xtalk.pts, spacing: 'Log' }, 'tvf').length, S.xtalk.fft, S.xtalk.dwell);
    if (meas === 'imd') return (S.imd.mode === 'Sweep' ? QA.stepPoints(S.imd, 'tvl', 'imd').length : S.imd.mode === 'Frequency' ? QA.stepPoints({ start: S.imd.fStart, stop: S.imd.fStop, pts: S.imd.fPts, spacing: 'Log' }, 'tvf').length : S.imd.std === 'Multitone' && S.imd.mtExtra === 'On' ? 4 : 1) * (S.imd.fft / rate + 0.25) + (S.imd.drive !== 'Generator' ? 1.5 : 0);
    if (meas === 'wave') return S.wave.fft * S.wave.avg / rate + (S.wave.range === 'Auto' ? 0.6 : 0.3) + (S.wave.drive === 'Output volts' ? 1.5 : 0);
    if (meas === 'zout') return 2 * QA.stepTime(QA.stepPoints({ start: S.zout.start, stop: S.zout.stop, pts: S.zout.pts, spacing: 'Log' }, 'tvf').length, S.zout.fft, S.zout.dwell) + 3;
    if (meas === 'tvf' && QA.tvfListens(S)) return +S.tvf.listen;          // at most: it ends at a silence
    return QA.sweepTime(meas, S[meas], QA.stepPoints(S[meas], meas)) * (1 + Math.min(4, (QA.parseList(S[meas].nest) || []).length));
  };

  // -- the header ---------------------------------------------------------------------------------------------------------
  function bar() {
    const st = QA.S.server, a = st.analyzer, page = QA.page();
    const job = QA.jobActive(st.job) ? st.job : null;
    const live = st.live;
    // live's view held after a stop, on its own page: Keep saves it; nothing of it plays, so Run, not Stop, and no pill
    const frozen = !live && st.liveFrozen && st.liveFrozen.measurement === page && st.liveFrozen.canKeep ? st.liveFrozen : null;
    const conn = a.connected ? (a.demo ? ['warn', 'Demo', 'simulated QA403 · ' + (a.rate / 1000) + ' kHz'] : ['ok', 'QA403', 'connected · ' + (a.rate / 1000) + ' kHz']) : ['bad', 'Not connected', a.error ? 'see the Analyzer page' : 'open the Analyzer page'];
    const proj = st.project;
    const out = a.outputOn;
    const isMeas = QA.isMeas(page);
    const canLive = (page === 'thd' || page === 'noise') && !QA.dacRun(page, QA.settings());   // no live for a DAC [design 12.4]
    let runBtn;
    if (job) runBtn = `<button type="button" class="run stop" data-act="stop" title="${esc(QA.stopSays(job))}">${svg(ICON.stop, 14, true)}Stop</button>`;
    else if (live) runBtn = `<button type="button" class="run stop" data-act="stop" title="Stop continuous mode: the outputs go silent">${svg(ICON.stop, 14, true)}Stop</button>`;
    else {
      const away = QA.present && QA.present.elsewhere ? QA.present.elsewhere(page) : '';
      runBtn = `<button type="button" class="run" data-act="run" ${!a.connected || !isMeas || !proj || away ? 'disabled' : ''} title="${away ? esc(away) : !proj ? 'Open or make a project first' : !a.connected ? 'Connect the analyzer first' : !isMeas ? (page === 'recipes' ? 'Runs a measurement page; each sequence has its own Run' : 'Pick a measurement on the left, Level & distortion say, then Run') : (!QA.runsUntilStopped(page) ? 'Runs once; the run is saved' : QA.runWays(page) === 'live' ? 'Runs until stopped, in continuous mode; Save appears beside it to save the readings' : 'Runs again and again until stopped; the last pass is saved') + (QA.quietFirst(page) ? '. ' + esc(QA.quietWords()) : '')}">${svg(ICON.play, 14, true)}Run</button>`;
    }
    const extra = [];
    if (live) extra.push(`<button type="button" class="tool" data-act="keep" title="Save what’s shown (its average) to the run history">Save</button>`);
    if (!live && !job && proj && isMeas) {
      const dis = !a.connected ? 'disabled' : '';
      // the way Run runs, as a state: pressed, Run runs until stopped; not pressed, it runs once
      const away = QA.present && QA.present.elsewhere ? QA.present.elsewhere(page) : '';
      if (QA.runWays(page)) { const on = QA.runsUntilStopped(page); extra.push(`<button type="button" class="tool toggle${on ? ' on' : ''}" data-act="run-mode" aria-pressed="${on}" ${away ? 'disabled ' : ''}title="${away ? esc(away) : (on ? 'Pressed. ' : 'Not pressed. ') + esc(QA.termState('Continuous'))}">Continuous</button>`); }
    }
    if (frozen && !job && proj) extra.push(`<button type="button" class="tool" data-act="keep" title="Save the stopped view (its average) to the run history">Save</button>`);
    const awayH = QA.present && QA.present.elsewhere ? QA.present.elsewhere(page) : '';
    if (!live && !job && proj && isMeas) extra.unshift(`<button type="button" class="tool${st.hookup.confirmed && !awayH ? ' confirmed' : ''}" data-act="check" ${awayH ? 'disabled ' : ''}title="${awayH ? esc(awayH) : st.hookup.confirmed ? 'The hookup is confirmed: look at it again' : 'See what will play and what should be connected, and confirm it, before anything runs'}">${st.hookup.confirmed && !awayH ? '✓ Hookup confirmed' : 'Check hookup'}</button>`);
    const brand = `<div class="brand" title="Timbrescope, audio analyzer"><svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" style="fill: var(--accent)"></rect><path d="M5 18h2.4l1.8-7.5 2.4 11.5 2.6-16 2.4 14 2-5.5h4.4" class="ico" style="stroke: #FFF; stroke-width: 1.8"></path></svg><div class="brand-text"><b>Timbre</b><span class="scope">scope</span><small>Audio analyzer</small></div></div>`;
    // where the window is (0.54.0), said once: the open project's name, with Projects before it, which closes it as Close
    // project does (off while the program would refuse that, its hover the refusal's own words); with none open, which of
    // the two places is on show, the other one a click away
    const toList = proj ? `<button type="button" class="tool" data-act="project-close"${st.closeRefused ? ' disabled' : ''} title="${esc(QA.closeTip('Closes this project and shows the Projects page.'))}">Projects</button>` : '';
    const place = QA.place(), placeBtn = (id, name, tip) => `<button type="button" data-act="nav" data-page="${id}"${place === id ? ' class="on" aria-current="page"' : ''} title="${esc(place === id ? tip[0] : tip[1])}">${name}</button>`;
    const projChip = proj ? `<button type="button" class="chip proj" data-act="nav" data-page="session" title="The open project: ${esc(proj.name)} (${esc(proj.path)})">${svg(ICON.session, 14)}<b style="font-weight: 500">${esc(proj.name)}</b></button>`
      : `<div class="seg place" role="group" aria-label="Where you are">${placeBtn('projects', 'Projects', ['The Projects page is shown now', 'Show the Projects page'])}${placeBtn('analyzer', 'Analyzer', ['The Analyzer page is shown now', 'Show the Analyzer page'])}</div>`;
    const anaChip = `<button type="button" class="chip num" data-act="nav" data-page="analyzer" title="The analyzer this window uses (${esc(conn[1] + ' · ' + conn[2])}): open its page"><span class="dot ${conn[0]}"></span><b style="font-weight: 500">${esc(conn[1])}</b><span class="muted chip-more">${esc(conn[2])}</span></button>`;
    const themeBtn = `<button type="button" class="tool" data-act="theme" title="${{ dark: 'Dark now: click for light', light: 'Light now: click to follow the Mac’s appearance', auto: 'Following the Mac’s appearance: click for dark' }[QA.S.ui.theme] || 'Appearance'}" aria-label="Switch appearance">${{ dark: '☀', light: '◐', auto: '☾' }[QA.S.ui.theme] || '☀'}</button>`;
    // what the outputs do, in one place, whether or not a project is open
    const pill = out ? `<button type="button" class="pill num on" data-act="outputs-off" title="The outputs are playing (${esc(out)}). Click to stop and turn them off.">` + '<span class="dot"></span><span class="pill-text">Generator on<span class="pill-more"> · ' + esc(out) + '</span> · Stop</span></button>' : '<span class="pill num" title="The analyzer’s outputs are silent"><span class="dot"></span>Generator off</span>';
    // no project open: nothing to run from here; a job that needs none (the characterisation, the 384 kHz check) has its
    // Stop, beside what the outputs do meanwhile
    if (!proj) return brand + projChip + anaChip + '<span class="grow"></span>' + themeBtn + (job || out ? `<div class="bar-run" style="display: flex; align-items: center; gap: 8px; margin-left: 4px">${pill}${job ? runBtn : ''}</div>` : '');
    // (0.52.0) a test sequence running: which step of how many and its status, the step's name in its title; a click
    // opens the Test sequences page
    const seqChip = job && job.kind === 'recipe' && job.recipe ? (() => {
      const p = job.progress || {}, at = QA.stepOf(job), rest = p.measurement === 'rest';
      const S = QA.STEP_STATUS[job.state === 'waiting' ? 'waiting for you' : 'running'];
      const words = 'Step ' + at.k + ' of ' + at.n + (rest ? ', resting' : '');
      return `<button type="button" class="seq-chip num" data-act="nav" data-page="recipes" title="${esc(job.recipe.name + ' · ' + QA.liveStep(job) + '. Opens the Test sequences page')}"><span class="status-tag st st-${S.tone}${S.pulse ? ' st-pulse' : ''}">${esc(S.word)}</span><b>${esc(words)}</b></button>`;
    })() : '';
    return brand + toList + projChip + anaChip + seqChip
      + `<span class="grow"></span>`
      + (() => { const H = st.history || {}, say = (x, verb) => (x ? verb + ': ' + x.labels.join(', ') + (x.n > x.labels.length ? ' and ' + (x.n - x.labels.length) + ' more' : '') + ' (' + x.where.join(', ') + ')' : 'Nothing to ' + verb.toLowerCase());
        const busy = (job && job.kind === 'recipe') || H.recipe, why = 'A sequence is running: its steps set the settings, so Undo and Redo wait until it ends';
        return `<span class="undo-pair"><button type="button" class="tool" data-act="settings-undo" ${H.undo && !busy ? '' : 'disabled'} title="${esc(busy ? why : say(H.undo, 'Undo'))} · ⌥⌘Z" aria-label="Undo the last change to the settings">${svg(ICON.undo, 16)}</button><button type="button" class="tool" data-act="settings-redo" ${H.redo && !busy ? '' : 'disabled'} title="${esc(busy ? why : say(H.redo, 'Redo'))} · ⌥⇧⌘Z" aria-label="Redo">${svg(ICON.redo, 16)}</button>${QA.infoBtn('undo', 'About Undo, Redo and Reset')}</span>`; })()
      + `<button type="button" class="tool${QA.S.ui.explain ? ' on' : ''}" data-act="explain" aria-pressed="${QA.S.ui.explain}" title="Number the parts of this window and explain them">Explain</button>`
      + `<button type="button" class="tool${QA.S.ui.guide ? ' on' : ''}" data-act="guide" aria-pressed="${QA.S.ui.guide}" title="Show or hide the guide: this page’s steps, its hookup, every topic">Guide</button>`
      + `<select id="layoutPick" class="layout-pick" title="How a measurement’s page is arranged" aria-label="Layout">${ARRANGEMENTS.map((o) => `<option value="${o[0]}"${QA.S.ui.arr === o[0] ? ' selected' : ''} title="${esc(o[2])}">${o[1]}</option>`).join('')}</select>`
      + themeBtn
      + `<div class="bar-run" style="position: relative; display: flex; align-items: center; gap: 8px; margin-left: 4px">${badge(3, 'top: -10px; left: -10px')}${pill}${extra.join('')}${runBtn}${QA.infoBtn('run', 'About Run and the output light')}</div>`;
  }

  // At the usual width the bar keeps to one line (app.css), and what doesn't fit was cut short mid-word. Instead it says
  // less, a whole part at a time, until nothing in it is cut. The project's name gives way first: it is typed, so it may
  // be shortened, and its title holds all of it (app.css lets it alone shrink), down to NAME_FLOOR px. When that isn't
  // room enough: the analyzer chip's line after its name, then the output light's what and how loud (it reads Output on
  // · Stop) and the app's own name beside its mark, each in the title of what held it; then the name below its floor; then the layout menu leaves the bar (View
  // in the menu bar has the same choices); last, the analyzer chip may shrink too (its name cut rather than the bar
  // running past its edge: still counted as cut, there being nothing more to drop).
  // Cut here is the app's own words cut, or the bar running past its edge; the typed name isn't counted.
  // Run after the bar is drawn and on every render, so a resize or a state that needs less room brings them back.
  const BAR_FIT = ['fit-1', 'fit-2', 'fit-3', 'fit-4', 'fit-5'], NAME_FLOOR = 160;
  QA.barFit = (el) => {
    if (!el || !el.querySelectorAll) return [];
    BAR_FIT.forEach((c) => el.classList.remove(c));
    const name = el.querySelector && el.querySelector('.chip.proj'), b = name && name.querySelector('b');
    // (a name shorter than the floor keeps its whole width: where it can be, the chip's own width read with nothing
    // shrinking it, to the fraction of a pixel, so its last letters are never given an ellipsis by a rounding)
    if (name && b && name.style) {
      let whole = b.scrollWidth + name.offsetWidth - b.clientWidth;
      if (name.getBoundingClientRect) { name.style.flexShrink = '0'; whole = name.getBoundingClientRect().width; name.style.flexShrink = ''; }
      name.style.setProperty('--name-floor', Math.min(NAME_FLOOR, Math.ceil(whole)) + 'px');
    }
    const cut = () => el.scrollWidth > el.clientWidth + 1
      || Array.prototype.some.call(el.querySelectorAll('.chip:not(.proj), .chip:not(.proj) > b, .chip > .muted, .pill-text'), (e) => e.scrollWidth > e.clientWidth + 1);
    const on = [];
    for (let i = 0; i < BAR_FIT.length && cut(); i++) { el.classList.add(BAR_FIT[i]); on.push(BAR_FIT[i]); }
    return on;
  };

  // -- the navigator ------------------------------------------------------------------------------------------------------
  function nav() {
    const st = QA.S.server, S = st.settings, page = QA.page(), w = QA.wiring(S.path);
    const job = st.job;
    const item = (id, title, sub, icon, tip, tag) => `<button type="button" class="nav-item${page === id ? ' current' : ''}" data-act="nav" data-page="${id}" aria-current="${page === id}" title="${esc(tip || title)}">${icon ? `<span style="color: ${page === id ? 'var(--accent)' : 'var(--text-3)'}; margin-top: 1px">${svg(icon)}</span>` : ''}<span class="grow"><b>${esc(title)}${tag || ''}</b><small class="num">${esc(sub)}</small></span></button>`;
    // beside Recipes, how the run on show ended (R5): a short word, green only when every step it was to run ran; on the
    // title's line, so the line under it keeps the item's width
    const rm = QA.recipeMark(st), recipeTag = rm ? QA.endTag({ words: rm.words.split(',')[0], tone: rm.tone }) : '';
    const status = (id) => {
      if (job && job.state === 'waiting' && job.progress.measurement === id) return ['Waiting', 'live'];
      if (job && job.state === 'running' && job.progress.measurement === id) return ['Running', 'live'];
      if (st.live && st.live.measurement === id) return ['Continuous', 'live'];
      if (st.liveFrozen && st.liveFrozen.measurement === id) return ['Stopped', 'plain'];      // live's view held, not kept
      // Pass or Fail for the run on its page, as the page grades it (C2): the page's own verdict when its results are
      // fresh; else the runs list's, kept when the run was made, only while neither its analysis nor its limits have
      // moved since; else nothing
      const v = QA.shownVerdict(id), on = v === true ? QA.shownPassOn(id) : null;
      // (whose verdict it is, in its hover: the run on show, never the next run the line beside it describes)
      const of = (st.current || {})[id] ? 'Run ' + st.current[id] + '’s verdict' : '';
      return v === true ? ['Pass' + (on ? ' on ' + on.on : ''), 'ok', [of, on ? on.why : ''].filter(Boolean).join(' · ')] : v === false ? ['Fail', 'bad', of] : null;
    };
    const tagCss = { ok: 'background: var(--ok-weak); color: var(--ok)', bad: 'background: var(--danger-weak); color: var(--danger)', live: 'background: var(--accent-weak); color: var(--accent)', plain: 'color: var(--text-3)' };
    // Find: a measurement stays in the list when its name, its line, or the name of one of its settings has what was typed
    const q = (QA.S.ui.navFind || '').trim().toLowerCase();
    const found = (id, title, sub) => {
      if (!q) return '';
      if ((title + ' ' + sub).toLowerCase().indexOf(q) >= 0) return ' ';
      const grp = (QA.S.schema && QA.S.schema.groups[id]) || {};
      const k = Object.keys(grp).find((x) => grp[x].label && grp[x].label.toLowerCase().indexOf(q) >= 0);
      return k ? 'has ' + grp[k].label : null;
    };
    let shownMeas = 0;
    const meas = (id, title, sub) => {
      sub = QA.fig.signedLevels(sub);
      const s = status(id);
      const hit = found(id, title, sub);
      if (hit === null) return '';
      shownMeas += 1;
      if (hit && hit !== ' ') sub = hit;
      return `<div class="nav-meas${page === id ? ' current' : ''}">`
        + `<button type="button" class="nav-item" data-act="nav" data-page="${id}" aria-current="${page === id}"><span class="grow"><b>${esc(title)}</b><small class="num">${esc(sub)}</small></span>${s ? `<span class="status-tag${s[1] === 'live' ? ' pulse' : ''}" style="${tagCss[s[1]]}"${s[2] ? ` title="${esc(s[2])}"` : ''}>${s[0]}</span>` : ''}</button></div>`;
    };
    const sess = S.session;
    const a = st.analyzer;
    const dThd = QA.drive('thd');
    // a page a DAC plays (a digital source) names the DAC and the format, not the analogue tone or level it ignores; the
    // tones, span and length it does read of its own page (settings.DAC_GROUP_READS) kept [design 12.4]
    const viaDac = QA.isDigital(S), dacLine = dacNavLine(S);
    const thdSub = viaDac ? dacLine : S.thd.wave === 'Sine' ? QA.hzShort(S.thd.freq) + ' · ' + (dThd ? (dThd.err ? 'level unset' : QA.outText(dThd.hi, dThd).replace(' RMS', '') + ' out') : m(S.thd.level, 1) + ' dBV') + ' · ' + chText(w) : 'Listen only · ' + rangeText(S.thd.range);
    const frSub = S.fr.method === 'Stepped' ? 'Stepped · ' + QA.stepPoints(S.fr, 'fr').length + ' tones' : (S.fr.method === 'Noise' ? S.fr.noise + ' noise · ' : 'Log sweep · ') + QA.hzShort(S.fr.start) + ' – ' + QA.hzShort(S.fr.stop);
    const nf = QA.stepPoints(S.tvf, 'tvf').length, nl = QA.stepPoints(S.tvl, 'tvl').length;
    // (a DAC sweep's count is its plan's, the program's planner's: never the analogue plan's, which a valid narrow span empties)
    const dacTones = viaDac ? ((QA.dacPlan ? QA.dacPlan('tvf', S, null) : null) || {}).points : null;
    // (a DAC crosstalk sweep plays its plan's frequencies, AES17's from 20 Hz for the ISO choices: never Start to Stop)
    const dacXt = viaDac ? ((QA.dacPlan ? QA.dacPlan('xtalk', S, null) : null) || {}).points : null;
    // the recipes that fit what is connected, and one's own: a click opens it on the Recipes page
    const want = sess.dut === 'jig' ? '-' : sess.dut;
    const fits = (st.recipes || []).filter((r) => r.kind !== 'planned' && (r.kind === 'user' || !(r.session || {}).dut || (r.session || {}).dut === want));
    const kind = sess.kind || '';
    fits.sort((a, b) => (b.id === kind) - (a.id === kind) || (b.kind === 'user') - (a.kind === 'user'));
    const recipeList = fits.slice(0, 4).map((r) => `<button type="button" class="nav-sub${QA.S.ui.recipeFocus === r.id && page === 'recipes' ? ' current' : ''}" data-act="recipe-open" data-id="${esc(r.id)}" title="Opens this sequence; nothing plays until you press its Run">${esc(r.name)}${r.id === kind ? '<span class="later-tag">for this project</span>' : ''}</button>`).join('');
    const measList = [
      meas('thd', 'Level & distortion', thdSub) + meas('fr', 'Frequency response', viaDac ? 'For a DAC: Stepped frequency sweep' : frSub) + meas('noise', 'Noise & hum', viaDac ? dacLine : 'No signal · ' + rangeText(S.noise.range)),
      meas('tvf', 'Stepped frequency sweep', viaDac ? (dacTones ? dacTones + ' frequencies · ' : '') + dacLine : QA.tvfListens(S) ? QA.termChoice('tvf', 'source', 'Outside source') + ' · up to ' + QA.secs(+S.tvf.listen) : nf + ' frequencies · ≈ ' + QA.secs(QA.estimate('tvf'))) + meas('tvl', 'Stepped level sweep', viaDac ? dacLine : nl + ' levels · ≈ ' + QA.secs(QA.estimate('tvl')))
      + meas('xtalk', 'Crosstalk sweep', viaDac ? (dacXt ? dacXt + ' frequencies · ' : '') + dacLine : 'Each channel alone · ' + QA.hzShort(S.xtalk.start) + ' – ' + QA.hzShort(S.xtalk.stop)),
      meas('zout', 'Output & input impedance', viaDac ? 'Not for a DAC' : S.zout.side === 'Input' ? 'Its input · ' + QA.ohms(S.zout.rs) + ' in series' : (QA.loadOhms() > 0 ? QA.loadOhms() + ' Ω' : 'no load') + ' then ' + (+S.zout.load2 > 0 ? S.zout.load2 + ' Ω' : 'no load') + ' · damping factor')
      + meas('cmrr', 'CMRR', viaDac ? 'Not for a DAC' : String(S.cmrr.method || '').indexOf('IEC') === 0 ? 'Four passes · you rewire the input, then put 10 Ω in each leg in turn' : 'Two passes · you rewire the input between them')
      + meas('wave', 'Square & triangle response', S.wave.shape + ' · ' + QA.hzShort(S.wave.freq) + ' · ' + (S.wave.drive === 'Output volts' ? S.wave.outVpp + ' Vpp out' : S.wave.vpp + ' Vpp'))
      + meas('imd', 'IMD', viaDac ? dacLine : S.imd.std + ' · ' + (S.imd.mode === 'Sweep' ? 'vs level' : S.imd.mode === 'Frequency' ? 'vs frequency' : (QA.drive('imd') ? 'set at the output' : m(S.imd.level, 1) + ' dBV')))
      + meas('maxout', 'Maximum output', S.maxout.target + ' % ' + S.maxout.metric + ' · ' + (S.maxout.mode === 'Across frequency' ? 'across frequency' : QA.hzShort(S.maxout.freq) + (S.maxout.mode === 'Burst' ? ' · burst' : '')))
      + meas('trend', 'Data logging', viaDac ? ((QA.dacPlan('trend', S) || {}).samples ? QA.dacPlan('trend', S).samples + ' samples' : QA.clock(S.trend.duration)) + ' · ' + dacLine : (S.trend.signal === 'Tone' ? QA.hzShort(S.trend.freq) + ' · ' + m(S.trend.level, 1) + ' dBV' : 'Listening') + ' · ' + (S.trend.by === 'By hand' ? 'by hand' : QA.clock(S.trend.duration)))
      + meas('gen', 'Signal generator', QA.genText(S.gen).replace(/^an? /, '') + ' · ≈ ' + QA.secs(QA.genPlays(S.gen).s))
      + meas('pop', 'Switching transients', 'Listens ' + S.pop.duration + ' s · input ' + (S.pop.range ? '+' + S.pop.range : '0') + ' dBV')
      + meas('wf', 'Wow & flutter', (S.wf.source === 'The analyzer' ? 'Its own ' + S.wf.carrier + ' Hz' : viaDac ? 'A ' + S.wf.carrier + ' Hz tone played to it' : 'A test record’s or tape’s ' + S.wf.carrier + ' Hz') + ' · ' + S.wf.duration + ' s')
      + meas('imp', 'Impedance', viaDac ? 'Not for a DAC' : S.session.dut === 'jig' ? (S.session.device || 'The part') + ' · ' + ' through ' + S.session.rs + ' Ω' : 'A part, through a series resistor'),
      // the measurements only a DAC plays [design 12.4]: the device itself and its path are under Hardware
      S.nmod ? meas('nmod', QA.titles.nmod, QA.choiceWord(S.nmod.what)) + meas('oob', QA.titles.oob, S.oob.what) + meas('lowlevel', QA.titles.lowlevel, S.lowlevel.what)
        + meas('jtest', QA.titles.jtest, 'J-test at ' + S.jtest.bits + ' bits · jitter')
        + meas('impulse', QA.titles.impulse, '± ' + QA.secs(+S.impulse.window) + ' · ' + (+S.impulse.sweeps > 1 ? S.impulse.sweeps + ' sweeps' : 'one sweep')) : '',
    ];
    const dacTag = (() => { const s = status('dac'); return s ? ` <span class="status-tag${s[1] === 'live' ? ' pulse' : ''}" style="${tagCss[s[1]]}">${esc(s[0])}</span>` : ''; })();
    const findBox = `<div class="nav-find"><input id="navFind" data-live type="search" value="${esc(QA.S.ui.navFind || '')}" placeholder="Find a page or setting" aria-label="Find a page or setting" autocomplete="off" spellcheck="false"></div>`;
    return badge(1, 'top: 6px; right: 8px')
      + `<div><div class="nav-head">Project</div>${item('session', sess.name || 'Project', sess.dut === 'none' ? 'Loopback check, no device' : sess.dut === 'jig' ? 'Impedance jig · ' + (sess.device || 'a part') : [sess.device || 'DUT', sess.tubes].filter(Boolean).join(' · '), ICON.session, 'The open project: its name, what is connected, who is measuring; save a copy, open another')}${item('recipes', 'Test sequences', QA.recipeLine(QA.S.server) || 'A kind of device, measured whole', 'M5 6.5h14M5 12h14M5 17.5h8', 'Test sequences: a list of steps run as one job, built in for each kind of device or your own', recipeTag)}${recipeList ? `<div class="nav-subs">${recipeList}</div>` : ''}</div>`
      + `<div><div class="nav-head">Hardware</div>${item('analyzer', 'Analyzer', a.connected ? (a.demo ? 'Demo · ' : 'QA403 · ') + (a.rate / 1000) + ' kHz' : 'Not connected', ICON.analyzer)}${item('signal', 'Signal path', (w.mixed ? 'Mixed' : S.path.mode) + ' · ' + chText(w), ICON.signal)}${S.dac ? item('dac', 'DAC: device and path', dacNavLine(S), ICON.dac, 'The DAC under test: its device and format, the path checks, its maximum input level and the output there, its clock', dacTag) : ''}</div>`
      + `<div><div class="nav-head" style="position: relative">${badge(2, 'top: -8px; left: -6px')}<span class="grow">Measurements</span>${QA.infoBtn('nav_find', 'About the list')}</div>${findBox}`
      + (q && !shownMeas ? `<div class="muted" style="font-size: 12px; padding: 6px 8px">Nothing has “${esc(QA.S.ui.navFind.trim())}” in its name or its settings.</div>` : '')
      + measList[0]
      + (measList[1] ? `<div class="nav-head sub">Stepped sweeps${QA.infoBtn('stepped', 'About stepped sweeps')}</div>` + measList[1] : '')
      + (measList[2] ? `<div class="nav-head sub">Other tests</div>` + measList[2] : '')
      + (measList[3] ? `<div class="nav-head sub">DAC tests</div>` + measList[3] : '')
      + `</div>`;
  }
  // The DAC under Hardware [design 12.7], in a line: where the codes come from, the device and the format, or that none
  // is in use
  // a DAC measurement page whose DAC has no DAC check at the format set (GET /state's dac.checkedWords): the words that
  // say so before Run, or '' (the DAC page itself, or a check made)
  QA.dacUnchecked = (page) => {
    const S = QA.settings(), sd = (QA.S.server || {}).dac || {};
    return S && QA.dacRun(page, S) && QA.isDigital(S) && sd.checkedWords ? 'this DAC has not been checked at ' + QA.dacFormat(S.dac) + ': the DAC check comes first' : '';
  };
  // What Stop (the bar) and Cancel (the progress line, a waiting banner) say where they are offered: what they do and
  // where the outcome is told, never the outcome (which runs are saved depends on the kind of run and how far it got);
  // the page then says it from what the job returned (QA.pages.stopped). Since 0.40.0.
  // (the analyzer's characterisation and the 384 kHz check say their own ending: only what the control does)
  QA.stopSays = (job, cancel) => (job && job.kind === 'capture' ? 'Ends the recording and saves what was recorded'
    : job && (job.kind === 'characterise' || job.kind === 'check384') ? (cancel ? 'Cancels it' : 'Stops it')
    : cancel ? 'Cancels it; the page then says what was saved' : 'Stops the run; the page then says what was saved');
  // After a job that was stopped (or a repeat, which only Stop ends): the runs it saved, by id, or that nothing was;
  // on the page where Stop was pressed (the page it measured when stopped from elsewhere: a script, a key), until closed,
  // live mode starts or another job does.
  function stopped(page) {
    const j = (QA.S.server || {}).job;
    if (!j || QA.jobActive(j) || (QA.S.server || {}).live || j.kind === 'characterise' || j.kind === 'check384' || j.kind === 'capture' || QA.S.ui.stoppedSeen === j.id) return '';
    if (!(j.state === 'cancelled' || (j.kind === 'repeat' && j.state === 'done'))) return '';
    const at = QA.S.ui.stopAt && QA.S.ui.stopAt.job === j.id ? QA.S.ui.stopAt.page : null;
    const mine = at ? at === page : (j.measurements || []).indexOf(page) >= 0 || (j.progress || {}).measurement === page || (j.kind === 'recipe' && page === 'recipes');
    if (!mine) return '';
    const ids = j.runIds || [];
    const said = (ids.length ? 'Stopped. Saved: ' + (ids.length === 1 ? 'run ' + ids[0] : ids.length + ' runs, ' + ids.join(', ')) + '. A run cut short says so on its page, ungraded.' : 'Stopped. No run was saved.')
      + (j.kind === 'recipe' ? ' The sequence’s record is saved, with its answers.' : '');
    return `<div class="banner stopped"><span class="grow">${esc(said)}</span><button type="button" data-act="stopped-close" data-job="${esc(j.id)}" title="Close this message">Close</button></div>`;
  }
  // what a page's run needs first that the project does not give (GET /state's needs: a device for Output & input
  // impedance, the jig for Impedance), in the refusal's own words, or '' (since 0.40.0)
  QA.needs = (page) => ((((QA.S.server || {}).needs || {})[page]) || {}).say || '';
  // where it is put right, as a button: the Project page, Signal path, or nothing (a control of the page itself)
  QA.needsWay = (to, page) => (to === 'session' ? '<button type="button" class="linkish" data-act="nav" data-page="session">Open the Project page</button>'
    : to === 'signal' ? '<button type="button" class="linkish" data-act="nav" data-page="signal">Open Signal path</button>' : '');
  QA.needsTo = (page) => ((((QA.S.server || {}).needs || {})[page]) || {}).to || '';
  // (fix 2, item 14) a DAC's page with Generator chosen, said one way wherever it is said
  QA.GEN_CHOSEN = 'generator chosen under Signal source: the measurements play from the analyzer and this page is not in use; to measure a DAC, choose Audio device or File playback there';
  // the route a DAC is fed by, in the setting's own words (File playback, automatic or manual; Audio device)
  QA.dacRouteWords = (S) => { const d = (S || QA.settings()).dac || {}; return d.source === 'Test files' ? (d.player === 'I play them' ? 'File playback, manual' : 'File playback, automatic') : 'Audio device'; };
  function dacNavLine(S) {
    const d = S.dac, dev = QA.dacDevice(S);
    if (!QA.isDigital(S)) return 'Not in use · Generator chosen';
    // (the route by the setting's own words; the format kept whole on its line)
    return (d.source === 'Test files' ? (d.player === 'I play them' ? 'File playback, manual' : 'File playback, automatic') : 'Audio device' + (dev ? ', ' + dev.name : ', none chosen')) + ' · ' + QA.dacFormat(d);
  }

  // the arrangements of a measurement's page offered in the bar (and the View menu, app/menus.py): its value, its name, its
  // hover line
  const ARRANGEMENTS = [['A', 'Settings on the right', 'The settings in a column right of the results and the graph'],
    ['B', 'Settings on the left', 'The settings in a column left of the results and the graph'],
    ['C', 'Settings above', 'The settings in a strip across the top, the graph full width'],
    ['D', 'Graph first', 'The graph ahead of the cards, the settings on the right']];

  // -- the title bar: what's on show, and how the settings differ from it -----------------------------------------------------
  const NO_LEVELS = 'Nothing to play: the level list is not valid';
  // The signal's path as the page is set, in order: what plays, out of where, through what, into where, read how; one
  // item each ([] where the page has no next run to say)
  function chainParts(page) {
    const S = QA.settings(), g = S[page] || {}, w = QA.wiring(S.path), ss = S.session;
    if (QA.present && QA.present.converter && QA.present.converter(page)) return [];     // (not read on a DAC project: no next run to say)
    if (QA.dacRun(page, S) && !QA.isDigital(S)) return [QA.GEN_CHOSEN.charAt(0).toUpperCase() + QA.GEN_CHOSEN.slice(1)];
    if (QA.dacRun(page, S)) {
      // a DAC fed codes [design 12.3]: the computer (or the files) plays them, the DAC's outputs go to the analyzer's
      // inputs, the analyzer's outputs stay unconnected and silent; read at the DAC capture rate
      const dev = QA.dacDevice(S), d = S.dac;
      // (a page whose signal is one file played whole, 24 bits whatever the DAC page says: one recording holds all of it)
      const once = QA.DAC_FILES_ONLY.indexOf(page) >= 0, plan = once ? QA.dacPlan(page, S) || {} : {};
      // (since 0.30.0: test files the program plays itself go to the device chosen, with sole use of it)
      const itself = d.source === 'Test files' && d.player !== 'I play them' && ((QA.S.server || {}).dac || {}).computerPlays === 'device';
      // (the route by the setting's own words: File playback, automatic or manual; Audio device)
      const from = !QA.isDigital(S) ? 'No digital source chosen (Signal source)' : d.source === 'Test files' ? (d.player === 'I play them' ? 'File playback, manual: ' : itself ? 'File playback, automatic, to ' + (dev ? dev.name : 'no playback device chosen') + ' with sole use: ' : 'File playback, automatic, to this computer’s sound output: ') + QA.dacFormat(once ? Object.assign({}, d, { bits: 24 }) : d) : 'Audio device, ' + (dev ? dev.name : 'none chosen') + ': ' + QA.dacFormat(d);
      // (the DAC's outputs and the analyzer's inputs configured differently: said in a word, not as a fault: it can be meant)
      const inBal = w.in === 'balanced', outBal = String(d.output || 'Unbalanced') === 'Balanced';
      const dacIns = 'IN L, R ' + (inBal ? 'balanced' : 'unbalanced') + (inBal !== outBal ? ', unlike the DAC’s outputs' : '') + (+S.path.extL || +S.path.extR ? ' behind ' + sg(Math.min(+S.path.extL || 0, +S.path.extR || 0), 0) + ' dB' : '');
      // (the DAC's outputs named as the DAC's: on a row of their own under the computer's, "its" would read as the computer's;
      // the wait for the input to settle said where it acts on files: those this computer plays, PCM, above nought)
      // (the settling time wherever it acts: an audio device, or PCM files this computer plays: QA.dacWait)
      return [from, 'the DAC’s ' + String(d.output || 'Unbalanced').toLowerCase() + ' outputs', dacIns, once ? 'one recording' + (plan.fileS ? ' of ' + QA.secs(plan.fileS) : '') + ' at ' + QA.hzShort(+d.capture)
        : 'acquisitions of ' + QA.sig(+d.acquisitionS) + ' s or longer at ' + QA.hzShort(+d.capture) + (QA.dacWait(S) > 0 ? ' after ' + QA.sig(QA.dacWait(S)) + ' s to settle' : '')];
    }
    // a page that only listens says what for (an outside source's tones, a switch's pop), as the hookup sheet does
    const quiet = QA.needsTone(page) ? '' : QA.playText(page), listens = /^nothing: (it listens .*)$/.exec(quiet);
    // (what plays up to its level: the words from "(a peak as a sine’s)" on left out, else from the first bracket, so a
    // pair's ratio, "60 Hz and 7 kHz (4:1)", keeps its level after it)
    const pt = QA.needsTone(page) ? QA.playText(page) : '', peakAt = pt.indexOf(' (a peak as a sine’s)');
    // (a level sweep's list that a run refuses has no levels to name)
    const plays = page === 'tvl' && QA.badLevelList(g) ? NO_LEVELS : QA.needsTone(page) ? (peakAt >= 0 ? pt.slice(0, peakAt) : pt.replace(/ \(.*$/, '')) : 'Nothing played' + (listens ? ': ' + listens[1] : '');
    const outs = QA.needsTone(page) ? 'OUT ' + (page === 'imp' ? 'L' : S.path.chan === 'Both' ? 'L, R' : S.path.chan === 'Left' ? 'L' : 'R') + ' ' + (w.out === 'balanced' ? 'balanced' : 'unbalanced') : null;
    // (a page that only listens, on a converter project with nothing else named: what it hears is the DAC's output)
    const hearsDac = QA.isDigital(S) && ss.dut === 'none' && !QA.needsTone(page);
    const through = ss.dut === 'device' ? (ss.device || 'the device') + (+ss.load > 0 ? ' into ' + ss.load + ' Ω' : '') : ss.dut === 'jig' ? 'the jig, ' + ss.rs + ' Ω' : hearsDac ? 'the DAC' : 'cables only';
    const ext = +S.path.extL || +S.path.extR ? ' behind ' + sg(Math.min(+S.path.extL || 0, +S.path.extR || 0), 0) + ' dB' : '';
    const range = g.range === undefined ? '' : g.range === 'Auto' ? ', range automatic' : ', ' + (+g.range ? '+' + g.range : '0') + ' dBV range';
    const ins = 'IN L, R ' + (w.in === 'balanced' ? 'balanced' : 'unbalanced') + ext + range;
    const n = g.fft || g.len;
    const read = [n ? QA.kpts(n) + ' points' : '', g.win ? QA.termChoice('thd', 'win', g.win) : '', g.band ? (g.band === 'Custom' ? QA.hzShort(g.lo) + ' – ' + QA.hzShort(g.hi) : g.band.replace('-', ' Hz – ').replace(/k$/, ' kHz')) : '', g.weight ? (g.weight === 'None' ? (g.weightUser === 'On' ? 'through your curve' : 'unweighted') : g.weight + '-weighted') : ''].filter(Boolean).join(', ');
    const padDb = ss.dut === 'jig' ? 0 : Math.max(0, +S.path.pad || 0);
    const pad = outs && padDb ? 'a ' + sg(padDb, padDb % 1 ? 1 : 0).replace(/^\+/, '') + ' dB attenuator' : null;
    return [plays, outs, pad, through, ins, read].filter(Boolean);
  }
  // The box at the head of a measurement's settings column: the next run's path, an item a row, each level signed as
  // every level the window writes ('' where the page has no next run to say). An item that says two things (joined by
  // a colon or ", then," in what plays, or by " · ") takes a row for each, the second under the first with no arrow of its own; the
  // words are the line's own.
  function nextRun(page) {
    const parts = QA.isMeas(page) ? chainParts(page) : [];
    if (!parts.length) return '';
    const words = (x) => QA.keepUnits(esc(QA.fig.signedLevels(x)));
    // (a DAC's format kept whole at the end of its row: where the row wraps in the column, it wraps before the format)
    const S = QA.settings(), fmt = QA.dacRun(page, S) && QA.isDigital(S) ? QA.dacFormat(S.dac) : '';
    const row = (x) => (fmt && x.length > fmt.length && x.slice(-fmt.length) === fmt ? words(x.slice(0, -fmt.length)) + `<span class="nw">${words(fmt)}</span>` : words(x));
    // the names in it (a device's, a file's, a project's or anything typed) held apart first, so that a row is split only
    // at the program's own joins and a capital given only to the program's own words: "iFi: miniDSP" stays whole, as typed
    const dev = QA.dacRun(page, S) && QA.isDigital(S) && (S.dac.source !== 'Test files' || ((QA.S.server || {}).dac || {}).computerPlays === 'device') && QA.dacDevice(S) ? QA.dacDevice(S).name : '';
    const file = page === 'gen' && S.gen && S.gen.signal === 'File' && S.gen.file ? String(S.gen.file).split('/').pop() : '';
    const names = [dev, file].concat(QA.fig.userWords()).filter((k, j, a) => k && a.indexOf(k) === j).sort((a, b) => b.length - a.length);
    // (each name held as a character of the private-use area, between two NULs: nothing a name holds can match it)
    const hold = (x) => names.reduce((t, k, j) => t.split(k).join('\u0000' + String.fromCharCode(0xE000 + j) + '\u0000'), x);
    const back = (x) => x.replace(/\u0000([\uE000-\uF8FF])\u0000/g, (all, c) => names[c.charCodeAt(0) - 0xE000]);
    const cap = (x) => (x.charAt(0) === '\u0000' ? x : x.charAt(0).toUpperCase() + x.slice(1));
    const rows = [];
    parts.forEach((x0, i) => {
      const x = hold(x0);
      const said = (i ? [x] : x.split(/: |, (?=then, )/)).reduce((a, y) => a.concat(y.split(' · ')), []).filter((y) => y.trim());
      said.forEach((y0, k) => {
        const lead = back(!i || k ? cap(y0) : y0);
        rows.push(k ? `<li class="nr-more">${row(lead)}</li>` : `<li>${i ? '<span class="nr-arrow" aria-hidden="true">→</span>' : ''}${row(lead)}</li>`);
      });
    });
    // a DAC run: the test conditions not entered, in one line, with the way to them (nothing when all are entered)
    const miss = QA.dacRun(page, S) && QA.isDigital(S) && QA.condList ? QA.condList(S).filter((c) => !c.entered).map((c) => c.name) : [];
    // (the DAC not checked at this format: the measurement would be refused; the way to the DAC check beside it)
    // (said where the page has no run on show yet: with one, the refusal says it if the format has changed since)
    const unchecked = page !== 'dac' && !(QA.S.results || {})[page] && QA.dacUnchecked(page);
    // (a run of Output & input impedance or Impedance that would be refused as set, with a run on show: said here,
    // with the way to where it is put right; with none on show the run line and the empty graph say it)
    const needNow = !unchecked && (QA.S.results || {})[page] && QA.needs(page);
    const first = needNow ? `<p class="nr-cond nr-first">${esc('Refused as set: ' + needNow.replace(/'/g, '’'))} ${QA.needsWay(QA.needsTo(page), page)}</p>` : unchecked ? `<p class="nr-cond nr-first">${esc(unchecked.charAt(0).toUpperCase() + unchecked.slice(1))}. <button type="button" class="linkish" data-act="nav" data-page="dac" title="The DAC check: Run on that page">Open DAC: device and path</button></p>` : '';
    // (fix 2, item 20: each way leads to where the ones not entered are set: de-emphasis under DUT specifications)
    const inSpec = miss.filter((x) => /de-emphasis/.test(x)), inCond = miss.filter((x) => !/de-emphasis/.test(x));
    const ways = (inCond.length ? `<button type="button" class="linkish" data-act="open-conditions" data-panel="dac_power" data-fold="dac:Test conditions" title="The DAC page’s Test conditions panel">Test conditions</button>` : '')
      + (inCond.length && inSpec.length ? ' · ' : '')
      + (inSpec.length ? `<button type="button" class="linkish" data-act="open-conditions" data-panel="dac_full_scale" data-fold="dac:DUT specifications" data-focus="dac.emphasis" title="The DAC page’s DUT specifications, where DUT de-emphasis is set">DUT specifications</button>` : '');
    const cond = miss.length ? `<p class="nr-cond">Not entered: ${esc(miss.map((x, i) => (i && !/^DUT\b/.test(x) ? x.charAt(0).toLowerCase() + x.slice(1) : x)).join(', '))}. ${ways}</p>` : '';
    return `<div class="next-run" role="group" aria-label="Next run"><div class="next-run-head"><h2 class="hd"><b>Next run</b></h2>${QA.infoBtn('chain', 'About the next run')}</div>${QA.cardLine('nextRun')}<ol class="next-run-rows num">${rows.join('')}</ol>${first}${cond}</div>`;
  }

  function runLine(page) {
    const st = QA.S.server;
    if (st.live && st.live.measurement === page) {
      const lv = st.live;
      if (lv.probing) return 'Continuous · ' + lv.probing + ' · then ' + QA.playText(page);
      return 'Continuous · ' + (lv.drive ? 'generator ' + sg(lv.drive.generatorDbv, 2) + ' dBV for ' + lv.drive.text + ' · ' : '') + (QA.left(lv.clockSettling) > 0 ? 'waiting ' + QA.leftSecs(lv.clockSettling) + ' s for the clock to settle after the rate change · ' : '') + lv.blocks + ' blocks · ' + lv.averaged + ' of ' + lv.of + ' averaged' + (lv.dropped ? ' · ' + lv.dropped + ' dropped' : '') + (lv.underruns ? ' · ' + lv.underruns + ' underruns' : '') + ' · ' + QA.playText(page);
    }
    const fz = st.liveFrozen && st.liveFrozen.measurement === page ? st.liveFrozen : null;
    if (fz) {
      // live's view held after it stopped: when, why if the app stopped it, and that it isn't a run until kept
      const L = QA.S.live && QA.S.live.measurement === page && QA.S.live.live;
      return 'Continuous view as it was when stopped at ' + QA.timeOfDay(fz.at) + (fz.why && fz.why !== 'Stopped' ? ' · ' + QA.lowerFirst(fz.why) : '') + ' · not saved yet: Save adds it to the run history'
        + (L && L.of ? ' · ' + L.averaged + ' of ' + L.of + ' averaged' : '');
    }
    const r = QA.S.results[page];
    // (another run on show than the one these results are of, while it is read or once it could not be: that run, never
    // the run before's number, format or flags)
    const cur = (st.current || {})[page];
    if (r && r.runId && cur && r.runId !== cur) return 'Run ' + cur + (QA.unread(page) || (QA.S.resultsFailed || {})[page] === cur ? ' · couldn’t be read' : ' · being read…');
    const res = r && r.results;
    if (!res && r && r.noResults) return 'Run ' + r.runId + ' · saved no results' + (QA.present && (QA.present.ANALOGUE_ONLY || []).concat(QA.present.ANALOG2 || []).indexOf(page) >= 0 ? '' : ': Recalculate reads its recording');
    // (a page only the analyzer's generator plays, on a converter project: nothing it would play is said)
    if (!res && QA.present && QA.present.converter && QA.present.converter(page)) return QA.fetching(page) ? 'Run ' + st.current[page] + ' · being read…' : 'Not read on a DAC project';
    // (a first run of this page under way: said so, never "Not run yet" while it runs)
    const going = QA.jobActive(st.job) && st.job.progress && st.job.progress.measurement === page;
    // (a DAC page whose DAC is not checked at this format: said before Run is pressed, as the refusal would say it)
    const unchecked = page !== 'dac' && QA.dacUnchecked(page);
    // (a page whose run needs what the project does not give yet: said before Run is pressed, as the refusal says it)
    const need = QA.needs(page) || (page === 'tvl' && !QA.dacRun(page, QA.settings()) && QA.badLevelList(QA.settings().tvl) ? QA.lowerFirst(NO_LEVELS) : '');
    if (!res) return QA.fetching(page) ? 'Run ' + st.current[page] + ' · being read…' : QA.unread(page) ? 'Run ' + st.current[page] + ' · couldn’t be read' : going ? 'Running now: its results show when it ends' : unchecked ? 'Not run yet · the DAC check comes first · will play ' + QA.playText(page) : need ? 'Not run yet · ' + need : QA.playText(page) === QA.GEN_CHOSEN ? 'Not run yet · ' + QA.GEN_CHOSEN : 'Not run yet · will play ' + QA.playText(page);
    // (the run among every run of the project, not only the latest 60 the state carries: one not yet to hand says no
    // date and nothing of what was connected, never a "loopback check" it was not)
    const known = QA.runs().find((x) => x.id === r.runId) || null, run = known || {};
    const parts = [];
    if (r.runId) {
      parts.push('Run ' + r.runId + (run.name ? ' “' + run.name + '”' : '') + (known ? ' · ' + day(run.created) + ' ' + time(run.created) : ''));
      if (!known) { /* (what was connected: said once the project's runs are to hand) */ }
      // (nothing named, on a converter project: the DAC played or was listened to, never a loopback)
      else if (!QA.isGeneric(res)) parts.push(run.dut === 'device' ? (run.device || 'device') : run.dut === 'jig' ? (run.device || 'the part') + ' on the impedance jig'
        : res && res.dac ? 'the DAC' : 'loopback check');     // (the run's own: it played through the DAC or it did not)
      else if (run.dut === 'device' && run.device) parts.push(run.device);
    } else {
      // a Repeat's pass on show, not a run until the Repeat ends: what is connected as the Project page says now
      const j = st.job, sess = (st.settings && st.settings.session) || {};
      const pass = j && j.kind === 'repeat' && j.measurements && j.measurements[0] === page ? j.cycle : 0;
      parts.push('Repeat · ' + (pass ? 'pass ' + pass + ', ' : '') + 'not saved yet');
      parts.push(sess.dut === 'device' ? (sess.device || 'device') : sess.dut === 'jig' ? (sess.device || 'the part') + ' on the impedance jig' : 'loopback check');
    }
    const pres = QA.present && QA.present.of(page);
    // the mode on show, beside the run (its flags: the line under); while it is analysed again, that (what is shown
    // meanwhile is said over the cards)
    const rdA = pres ? QA.readingOf(page, 'analysis', r.runId) : null;
    if (pres) parts.push(rdA ? (rdA.state === 'held' ? 'recalculated once the measurement ends' : 'being recalculated') : (r.reading || []).some((x) => x.for === 'analysis') ? 'new analysis on its way' : r.readFailed && pres.mode.analysis === 'analysed again' ? 'recalculated before the last change' : QA.modeWords(pres.mode.analysis));
    if (pres && QA.olderVersion(pres.appVersion)) parts.push('saved by version ' + pres.appVersion);    // (an earlier version's run, either source)
    if ((run.flags || []).length && !pres) {
      // its first clause (a decimal point is not its end); only a leading word lower-cased: Ω, Hz, THD+N keep their case. A
      // check that leads with its channel ('IN L: at 8000 Hz the gain had fallen ...') keeps the channel and the clause after
      // it: cut at the tag, the line read 'suspect: IN L'. The tag may name both inputs ('IN L and IN R: ') or the
      // ratio of the two ('L over R: ')
      const t0 = QA.rankFlags(run.flags)[0].text, t = QA.present && QA.present.of(page) ? QA.present.named(page, QA.present.public(t0)) : t0;   // by its stimulus's name
      const tag = /^(?:IN [LR](?: and IN [LR])*|L over R): /.exec(t);
      const clause = (x) => QA.lowerFirst(x.replace(/(: |\. |\.$).*$/, ''));
      parts.push('suspect: ' + (tag ? tag[0].slice(0, -2) + ', ' + clause(t.slice(tag[0].length)) : clause(t)));
    }
    if (run.wiring) parts.push(run.meas === 'imp' ? String(run.wiring).replace(/, (stereo|left only|right only)$/, '') : run.wiring);     // (a part on the jig: no channel named)
    if (QA.isGeneric(res)) {
      // a DAC's run [design 12.7]: what played it, not the analogue page's tone or steps, which it has none of
      const D = res.dac || {}, dev = D.device && D.device.name;
      // (the route by the setting's own words, D 0.39.0: File playback, automatic or manual; Audio device and its device)
      const pl = ((D.record || {}).playback || {}).player;
      const route = D.route === 'Test files' ? 'File playback' + (pl === 'I play them' ? ', manual' : pl === 'This computer' ? ', automatic' : '')
        : D.route === 'Audio device' ? 'Audio device' + (dev ? ', ' + dev : '') : dev ? 'on ' + dev : D.route ? QA.termChoice('dac', 'source', D.route) : '';
      parts.push((D.format || 'a DAC run') + (route ? ', ' + route : ''));
      if (run.live) parts.push('saved from continuous mode');
      if (run.sequence) parts.push('one of a batch, ' + run.sequence);
      return parts.join(' · ');
    }
    const rd = res.drive;
    const lvText = (dbv) => (rd ? rd.text + ' out (' + m(dbv, 2) + ' dBV in)' : m(dbv, 1) + ' dBV');
    if (page === 'thd') parts.push(res.tone ? QA.hzShort(res.tone.hz) + ' at ' + lvText(res.tone.dbv) : 'listen only');
    if (page === 'fr') parts.push((res.method === 'Stepped' ? 'stepped' : res.method === 'Noise' ? (res.noise || '').toLowerCase() + ' noise' : 'log sweep') + ' at ' + lvText(res.level));
    if (page === 'tvf') parts.push(res.outside ? res.steps.length + ' tones heard from an outside source' : res.steps.length + ' tones at ' + lvText(res.level));
    if (page === 'tvl') parts.push(res.steps.length + ' levels at ' + QA.hzShort(res.freq) + (rd ? ', set at the output' : ''));
    if (page === 'imp') parts.push((res.part || 'the part') + ' through ' + res.rs + ' Ω at ' + m(res.level, 1) + ' dBV');
    if (page === 'gen') parts.push('played ' + res.signal.text + ' at ' + m(res.signal.dbv, 1) + ' dBV · play time ' + QA.secs(res.signal.playedS));
    if (page === 'pop') parts.push('listened for ' + m(res.duration, 1) + ' s');
    if (page === 'wf') parts.push((res.plays ? 'its own ' : 'listened for ') + m(res.carrier, 0) + ' Hz');
    if (page === 'cmrr') parts.push(res.graph.f.length + ' tones at ' + m(res.level, 1) + ' dBV, differential then common mode');
    // (readings taken by hand keep no time between them: their count and what they were read against)
    if (page === 'trend') parts.push((res.hand ? res.points + (res.points === 1 ? ' logged sample by hand' : ' logged samples by hand') + (res.hand.what ? ' against ' + QA.lowerFirst(String(res.hand.what)) : '') : res.points + (res.points === 1 ? ' logged sample over ' : ' logged samples over ') + QA.clock(res.duration)) + ' · ' + (res.signal === 'Tone' ? QA.hzShort(res.freq) + ' at ' + m(res.level, 1) + ' dBV' : 'listening'));
    if (page === 'maxout') parts.push(res.target + ' % ' + res.metric + ' · ' + (res.mode === 'Across frequency' ? res.points.length + ' frequencies' : QA.hzShort(res.freq)) + ' · ' + res.steps.length + ' levels tried');
    // a sweep plays one log sweep each way and is read at so many frequencies; the stepped method plays that many tones
    // set at the output, each direction plays its own generator level: where they differ, both are named (channels-02-b2-1)
    if (page === 'xtalk') {
      const xl = res.levels || {}, dp = rd ? 2 : 1, own = xl.LR != null && xl.RL != null && m(xl.LR, dp) !== m(xl.RL, dp);
      const both = 'L→R ' + m(xl.LR, dp) + ', R→L ' + m(xl.RL, dp) + ' dBV';
      parts.push((res.method === 'Sweep' ? 'a log sweep each way, read at ' + (res.directions.LR.f || []).length + ' frequencies,' : (res.directions.LR.f || []).length + ' tones each way') + ' at '
        + (!own ? lvText(res.level) : rd ? rd.text + ' out (' + both + ' in)' : both));
    }
    if (page === 'imd') parts.push(res.std + ' · ' + (res.mode === 'Sweep' ? res.steps.length + ' levels' : res.mode === 'Frequency' ? res.steps.length + ' frequencies at ' + lvText(res.level) : 'at ' + lvText(res.level)));
    if (page === 'wave') parts.push(res.shape.toLowerCase() + ' ' + QA.hzShort(res.freq) + ', ' + (rd ? rd.text + ' out (' + m(res.vpp, 3) + ' Vpp in)' : m(res.vpp, 3) + ' Vpp'));
    if (page === 'zout') parts.push(res.graph.f.length + ' tones at ' + lvText(res.level) + ' · ' + (res.side === 'input' ? 'its input: direct, then through ' + QA.ohms(res.rs) + ' in series' : res.loads.map((x) => (x > 0 ? x + ' Ω' : 'no load')).join(' then ')));
    // (a condition it was measured under that this version no longer has: the server's words, reanalyse.measured_under)
    (r.measuredUnder || []).forEach((w) => parts.push(w));
    if (res.inputRange !== undefined && res.inputRange !== null) parts.push('input ' + (res.inputRange ? '+' + res.inputRange : '0') + ' dBV');
    if (res.averages > 1) parts.push(res.averages + ' averages');
    // (a run stamped as made with the splitter, as the report's line says it: app.runpage)
    if (res.xcorr && res.xcorr.splitter) parts.push('both inputs on one output, by a splitter');
    if (run.live) parts.push('saved from continuous mode');
    if (run.sequence) parts.push('one of a batch, ' + run.sequence);
    // (the run on show is an earlier one: what the next run needs first is still said)
    return parts.join(' · ');
  }
  function titlebar() {
    const st = QA.S.server, page = QA.page();
    const titles = { session: 'Project', analyzer: 'Analyzer', signal: 'Signal path', recipes: 'Test sequences' };
    let title = QA.titles[page] || titles[page];
    let sub = '';
    const notes = [];
    if (QA.isMeas(page)) {
      // (every level in the run's line with its sign, as every level the window writes: QA.fig; the next run's path is
      // the settings column's first box, nextRun)
      sub = QA.fig.signedLevels(runLine(page));
      // (what changed since the run on show is said in the settings: the card after the Next run box, and each changed row)
      const ch = st.changes[page] || { run: [], applied: [] };
      const byRecipe = (list) => list.map((c) => c.recipe).filter((v, i, a) => v && a.indexOf(v) === i);
      // the page's settings as a recipe's step left them, the same as the run on show: said once, in a plain note
      const set = (st.recipeSet || {})[page];
      if (set && set.text && !byRecipe(ch.run.concat(ch.applied)).length) {
        const grp = ((QA.S.schema || {}).groups || {})[page] || {}, labels = (set.keys || []).map((k) => (grp[k] || {}).label || k);
        const some = labels.slice(0, 6).join(', ') + (labels.length > 6 ? ' and ' + (labels.length - 6) + ' more' : '');
        notes.push(`<span class="note plain" title="${esc('Settings from the sequence’s step' + (labels.length ? ': ' + some : '') + '. They can’t be changed while the sequence runs. After the run, the page has the settings it had before.')}">${esc(set.text)}</span>`);
      }
      const hk = st.hookup;
      if (hk.confirmed && QA.asksHookup(page, st.settings)) notes.push(`<span class="note plain" title="Confirmed by ${esc(hk.confirmedBy || '')}">Hookup confirmed ${esc(time(hk.confirmedAt))}<button type="button" class="undo" data-act="hookup-revoke" title="Withdraw it: the next run that plays asks for the hookup again">Clear confirmation</button></span>`);
      // (the four pages only the analyzer's generator plays: an empty run's one offer is under its run line, said once;
      // on a converter project no limit applies to them)
      const four = QA.present && (QA.present.ANALOGUE_ONLY || []).concat(QA.present.ANALOG2 || []).indexOf(page) >= 0;
      if ((QA.resultsOn(page) || {}).noResults && !four) notes.push(`<button type="button" class="toggle" data-act="present-mode" data-v="analysed again" title="This run saved no results: read its recording">Recalculate</button>`);
      if (!(four && QA.present.elsewhere(page))) notes.push(`<button type="button" class="toggle${st.settings.limits.on ? ' on' : ''}" data-set="limits.on" data-v="${!st.settings.limits.on}" aria-pressed="${st.settings.limits.on}" title="Show pass/fail against the limits">Limits</button>`);
      notes.push(`<button type="button" class="toggle" data-act="report-open" title="A PDF of this project’s runs: choose which, and what goes in">Report</button>`);
    } else if (page === 'session') {
      const s = st.settings.session;
      sub = (s.dut === 'none' ? 'Loopback check, no device' : [s.device || 'A device', s.model, s.tubes].filter(Boolean).join(' · ')) + (s.operator ? ' · ' + s.operator : '') + ' · ' + st.project.runs + ' run' + (st.project.runs === 1 ? '' : 's') + (st.project.runs ? '' : ' · next: wire it as Signal path shows, then open a measurement on the left and press Run');
    } else if (page === 'analyzer') {
      const a = st.analyzer;
      // (with no project open the simulated analyzer is a bare loopback, whatever the last project's device or source)
      const dd = (st.project && st.settings.analyzer.demoDevice) || 'Loopback';
      sub = a.connected ? (a.demo ? 'A simulated QA403' + (dd === 'Loopback' ? (st.project && QA.isDigital(st.settings) ? ', with a simulated DAC on its inputs' : st.project && st.settings.session.dut !== 'none' ? ', simulating cables only, not the project’s device' : ', wired as a balanced stereo loopback') : ' into a simulated ' + { 'Line stage': 'valve line stage', 'Push-pull amp': 'EL84 push-pull amp', 'Single-ended amp': '300B single-ended amp', 'Feedback loop': 'feedback loop, by injection', 'Loudspeaker driver': 'loudspeaker driver on the impedance jig' }[dd]) : 'QuantAsylum QA403 on USB, straight from the Mac · no virtual machine, no QA40x application') : 'Not connected';
    } else if (page === 'recipes') {
      // the recipe runs the project keeps, truly counted (the state carries the newest 12: from 12 on the whole list is asked for)
      const n = (st.recipes || []).filter((r) => r.kind !== 'planned').length, all = QA.recipeRunsAll(st), k = all.list.length, last = all.list[k - 1];
      const at = (iso) => (!iso ? '' : String(iso).slice(0, 10) === QA.today() ? ', the last at ' + time(iso) : ', the last on ' + day(iso) + ' at ' + time(iso));
      sub = n + ' sequences: built in for each kind of device, and your own' + (k ? ' · ' + k + (all.whole ? '' : ' or more') + ' sequence run' + (k === 1 ? '' : 's') + ' saved here' + at(last && (last.finished || last.started)) : '');
    } else sub = 'How the analyzer and the device connect, both channels';
    // the run's worst fault and its reservation, a few words each, under the run (a page drawn from its presentation)
    // (the check page says its failures and reservations once, in its verdict line at the top of the page)
    const live = !!(QA.S.live && QA.S.live.measurement === page);
    let fl = QA.isMeas(page) && page !== 'dac' && QA.present && QA.present.of(page) && !QA.measuring(page) ? QA.present.flags(page) : [];
    // (a stepped sweep's or a page of tables' kept flags are all its checks' words: its checks say them, in the page's)
    if (QA.isMeas(page) && !live && QA.present && QA.present.of(page) && !QA.present.tabled(QA.present.of(page)) && !QA.measuring(page) && !fl.length) {
      // a flag the run kept that is no check of the page's (channels apart, a level near clipping): its first clause
      const r = QA.S.results[page], run = r && (QA.S.server.runs || []).find((x) => x.id === r.runId);
      const w = run ? QA.flagWords(run.flags, QA.present.runL1(r), r)[0] : '';
      if (w) fl = [{ level: w[0] === '✗' ? 'bad' : 'warn', mark: w[0], text: w.slice(2).replace(/(: |\. |\.$).*$/, '') }];
    }
    // (what a past run is drawn with of today's settings, because it kept none of its own: said, never silently)
    const today = QA.isMeas(page) && !QA.measuring(page) && !live ? QA.todayFlags(page, QA.resultsOn(page)) : [];
    // (its words the stop, its hover line their description; the (i) a button beside them, never inside them)
    const todayHtml = today.map((f) => `<span class="rf today"><span tabindex="0" data-tip="${esc(f.tip)}" aria-describedby="${QA.tipId(f.tip)}">${esc(f.text)}</span>${QA.infoBtn(f.topic, QA.about(f.text.replace(/:.*$/, '')) + ' as used for this run')}</span>`);
    const flags = fl.length || today.length ? `<div class="sub run-flags">${fl.map((f) => `<span class="rf ${f.level === 'bad' ? 'bad' : 'warn'}"><i aria-hidden="true">${esc(f.mark)}</i>${esc(f.text)}</span>`).concat(todayHtml).join('<span class="sep" aria-hidden="true"> · </span>')}</div>` : '';
    // (a setting the run's record does not hold that it was made with all the same: its value, said inferred, why on
    // hover; the presentation lists it, as the report and the CSV do)
    const prInf = QA.isMeas(page) && QA.present && QA.present.of(page) && !QA.measuring(page) ? QA.present.of(page).inferred || [] : [];
    const infHtml = prInf.map((x) => `<span class="sep" aria-hidden="true"> · </span><span class="run-inferred" tabindex="0" data-tip="${esc(x.why)}" aria-describedby="${QA.tipId(x.why)}">${esc(x.label + ' ' + x.said)}</span>`).join('');
    return `<div class="tb-text"><h1>${esc(title)}</h1><div class="sub num">${QA.keepUnits(esc(sub))}${infHtml}</div>${flags}</div><div class="chips">${notes.join('')}</div>`;
  }

  // -- banners: not connected, errors, the job, the after-run checks ----------------------------------------------------------
  // How far a job is: its step, the step's part, and inside a block being recorded how far along it is (the capture the
  // analyzer reports: "Acquiring 1–4 of 4 · 38 s of 90 s"), so a long capture visibly moves instead of looking hung
  // (0.52.0) a sweep's steps counted as the points it has measured (the curve drawn so far), never the step being played:
  // the sweep reports a step before it plays it, so its own count ran one ahead of the points drawn
  QA.progressCount = (p) => (p && p.points > 0 && p.n > 1 ? Math.min(p.points, p.n) : (p || {}).k);
  QA.progressFrac = (p) => {
    const cap = p.capture, sub = cap && cap.of ? Math.min(cap.s / cap.of, 1) : 0;
    return p.of ? (p.index + (p.n ? Math.min(QA.progressCount(p) + sub, p.n) / p.n : 0)) / p.of : 0;
  };
  QA.progressWords = (p) => {
    const cap = p.capture;
    return (p.message || '') + (cap && cap.of >= 3 ? ' · ' + Math.round(cap.s) + ' s of ' + Math.round(cap.of) + ' s' : '');
  };
  // What a job is doing, for the progress line: a recipe names itself, its round and level in a run at every level, its
  // step and the step's measurement ("Iteration check, round 2 of 3 at 0.3 V · step 2 of 2 · Frequency response")
  QA.roundText = (job) => {
    const se = job && job.series;
    if (!se) return '';
    const lv = ((job.recipe || {}).levels || {})[se.level] || (se.entries || [])[se.index] || '';
    return 'round ' + (se.index + 1) + ' of ' + se.of + (lv ? ' at ' + lv : '');
  };
  // (0.52.0) the buttons that end a run where it is shown: Cancel for a measurement; for a test sequence each says what it
  // acts on, Abort this step (a rest: Skip this rest) beside Stop the sequence
  QA.seqButtons = (job, waiting) => {
    const p = job.progress || {};
    if (job.kind !== 'recipe' || !job.recipe) return `<button type="button" class="small-btn" data-act="stop"${waiting ? ` data-job="${esc(job.id)}"` : ''} title="${esc(QA.stopSays(job, true))}">${job.kind === 'capture' ? 'Stop' : 'Cancel'}</button>`;
    // (each shows once on the page: on the Test sequences page they are in the head of its table, not here too)
    if (QA.page && QA.page() === 'recipes') return '';
    return QA.stepButtons(job) + `<button type="button" class="small-btn" data-act="stop" data-job="${esc(job.id)}" title="Ends the whole sequence, the outputs silent; the page then says what was saved">Stop the sequence</button>`;
  };
  // Abort this step, or Skip this rest, for the step running (its round named, for a run at every level)
  QA.stepButtons = (job) => {
    const p = job.progress || {}, rd = ((p.recipe || {}).round);
    const at = ` data-job="${esc(job.id)}" data-i="${esc(String(p.index))}"` + (rd !== null && rd !== undefined ? ` data-round="${esc(String(rd))}"` : '');
    if (!p.measurement) return '';
    return p.measurement === 'rest' ? `<button type="button" class="small-btn" data-act="rest-skip"${at} title="Ends this rest now: the next step starts">Skip this rest</button>`
      : `<button type="button" class="small-btn" data-act="step-abort"${at} title="Ends this step alone, the outputs silent: a sweep is saved as far as it got, without a verdict, and the sequence goes on with the next step">Abort this step</button>`;
  };
  QA.progressHead = (job) => {
    // (the DAC page's measurement by its one name, the DAC check: C1)
    const p = job.progress || {}, t = p.measurement === 'dac' ? 'The DAC check' : QA.titles[p.measurement] || 'Starting', pr = p.recipe;
    if (job.kind === 'sequence') return 'Batch ' + (p.index + 1) + ' of ' + p.of + ': ' + t;     // (a script's job of several measurements: a batch, never a test sequence)
    if (job.kind === 'characterise') return 'Characterising the analyzer';
    if (job.kind === 'check384') return 'The 384 kHz check';
    if (job.kind === 'capture') return 'Recording the inputs';
    if (pr && pr.name) {                     // the app's own words for a recipe's step: its name, its round and level, the step
      const rd = pr.round !== null && pr.round !== undefined && pr.rounds ? 'round ' + (pr.round + 1) + ' of ' + pr.rounds + (pr.level ? ' at ' + pr.level : '') : '';
      if (p.measurement === 'rest') return pr.name + (rd ? ', ' + rd : '') + ' · ' + QA.liveStep(job, true);
      // (the step by its name, as the left list and the table name it: never its measurement's title in its place)
      return pr.name + (rd ? ', ' + rd : '') + ' · step ' + QA.stepOf(job).k + ' of ' + QA.stepOf(job).n + ' · ' + (pr.stepName || t);
    }
    if (job.kind !== 'recipe' || !job.recipe) return t;
    const rd = QA.roundText(job);
    return job.recipe.name + (rd ? ', ' + rd : '') + ' · step ' + QA.stepOf(job).k + ' of ' + QA.stepOf(job).n + ' · ' + t;
  };
  // A job waiting for the person at the bench. What to do, each thing on its own line in the order it is done (steps),
  // with what is read next after them (reads). A plain Continue is never an answer: a prompt that needs a choice shows
  // its choices as buttons named for what they do, and no Continue; one that needs something typed has the field, and
  // its Continue stays greyed until something is there (the owner, 25 November).
  // a time said in a prompt: a whole number of seconds under a minute, else of minutes ("about 5 s", "about 4 min")
  QA.roughly = (s) => (s < 59.5 ? Math.max(1, Math.round(s)) + ' s' : Math.max(1, Math.round(s / 60)) + ' min');
  QA.waitBanner = (job) => {
    const p = job.prompt, needs = p.needs || '', ui = QA.S.ui;
    // what is typed belongs to the prompt it was typed for: another prompt (a script carried the job on) starts empty
    const pk = job.id + ' ' + p.n;
    if (ui.jobAnswerKey !== pk) { ui.jobAnswerKey = pk; ui.jobAnswer = ''; }
    const at = ` data-job="${esc(job.id)}" data-n="${esc(String(p.n))}"`;     // each button answers the prompt it was drawn for
    const head = job.kind === 'characterise' ? 'The characterisation' : job.kind === 'check384' ? 'The 384 kHz check' : job.recipe ? job.recipe.name + (QA.roundText(job) ? ', ' + QA.roundText(job) : '') + ', step ' + QA.stepOf(job).k + ' of ' + QA.stepOf(job).n : QA.titles[job.progress.measurement] || 'The measurement';
    const typed = String(ui.jobAnswer || '').trim();
    const wantsTyping = needs === 'answer' || needs === 'choice or answer';
    // the field as wide as what it asks for (to 40 letters), the rest of a longer one ending in an ellipsis, all of it on hover
    const ans = p.note ? `<span class="field" style="width: ${Math.min(42, Math.max(20, String(p.note).length + 3))}ch; max-width: 100%; flex: 0 1 auto"><input id="jobAnswer" data-key="${esc(pk)}" value="${esc(ui.jobAnswer || '')}" placeholder="${esc(p.note)}" title="${esc(p.note)}" aria-label="${esc(p.note)}" autocomplete="off" spellcheck="false" style="text-overflow: ellipsis"></span>` : '';
    // the connectors the steps name, set apart (the prompt's emphasis: the app's own list, never markup in its words)
    // whole names only: a name with nothing of a name's own before or after it (no bold inside another word)
    const pins = (p.emphasis || []).map((x) => esc(x).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    const named = pins.length ? new RegExp('(^|[^A-Za-z0-9_])(' + pins.join('|') + ')(?![A-Za-z0-9_+\u2212±\\-])', 'g') : null;
    const strong = (t) => (named ? esc(t).replace(named, (all, pre, x) => `${pre}<b class="conn">${x}</b>`) : esc(t));
    const steps = p.steps || [], after = p.after || [];
    // about how long what is read next takes: the seconds the app knows, or the window's own estimate of that
    // measurement's share of its run
    const nx = p.next || {};
    const secs = isFinite(+nx.seconds) && +nx.seconds > 0 ? +nx.seconds : nx.meas && QA.estimate ? QA.estimate(nx.meas, nx.settings) * (+nx.share || 1) : NaN;
    const howLong = isFinite(secs) && secs > 0 ? ' · about ' + QA.roughly(secs) : '';
    // what must be known before anything is done (a rating, a warning, why it is asked again), above the steps; what
    // else the words said, under them
    const caution = (p.caution || []).length ? `<ul class="wait-caution">${p.caution.map((x) => `<li>${strong(x)}</li>`).join('')}</ul>` : '';
    const notes = (p.notes || []).length ? `<div class="wait-notes">${p.notes.map((x) => `<p>${strong(x)}</p>`).join('')}</div>` : '';
    const list = steps.length ? caution + `<ol class="wait-steps">${steps.map((x) => `<li>${strong(x)}</li>`).join('')}</ol>` + notes
      + (after.length ? `<div class="wait-after">Once you press ${esc(p.continueLabel || 'Continue')}:</div><ol class="wait-steps" start="${steps.length + 1}">${after.map((x) => `<li>${strong(x)}</li>`).join('')}</ol>` : '')
      + (p.reads ? `<div class="wait-reads"><b>Then it reads:</b> ${esc(p.reads)}${esc(howLong)}</div>` : '') : '';
    const words = list ? '' : ' ' + QA.keepUnits(esc(p.text));     // (a figure kept with its unit where the line wraps)
    // the bench as it is to be, drawn (the same drawing as the hookup's), what changes heavier
    const drawn = p.drawing ? QA.hookupDraw(p.drawing) : '';
    const hasCont = needs !== 'choice';
    const choices = (p.choices || []).map((c, k) => `<button type="button" class="${k === 0 && !hasCont ? 'primary' : 'tool'}" data-act="job-choose" data-id="${esc(c.id)}"${at}>${esc(c.label)}</button>`).join('');
    const cont = !hasCont ? '' : `<button type="button" class="primary" data-act="job-continue"${at}${wantsTyping ? ' data-needs="answer"' : ''}${wantsTyping && !typed ? ' disabled title="Type ' + esc(p.note || 'the answer') + ' first"' : ''}>${esc(p.continueLabel || 'Done: continue')}</button>`;
    // (a characterisation's prompt is a change of the cables: the outputs stay off through it)
    const silent = p.measurement === 'characterise' ? ' The outputs stay off while you change the cables.' : ' The outputs are silent until then.';
    const said = `<b>${esc(head)} is waiting for you${p.head ? ': ' + esc(p.head) : ''}.</b>${words}${silent}`;
    const body = drawn ? `<span class="wait-body"><span class="wait-text">${list}</span><span class="wait-drawing">${drawn}</span></span>` : list;
    return `<div class="banner warn wait"><span class="dot live pulse"></span><span class="grow">${said}${body}</span>${ans}${cont}${choices}${QA.seqButtons(job, true)}${QA.infoBtn('job_wait', 'About this pause')}</div>`;
  };
  // A run made before the latest job: its checks are that run's, kept off the banners while the job runs, and after it
  // when the job measured this page and kept no run of it (it failed or was cancelled): the old checks never come back
  // as though they were the new run's
  // A DAC project whose inputs' wiring has no characterisation that stands (none, or out of date; each wiring its own):
  // one line saying so, and the way to the Analyzer page's section, never a characterisation started from here (the
  // owner's design, 25 November). Its DAC readings say "not judged" for want of it.
  // a run's flags as the page says them: the worst first, each in the checks' words (never the producer's "cannot tell")
  // (a copy ranked: the run's record keeps them as it saved them)
  QA.rankFlags = (flags) => (flags || []).slice().sort((a, b) => (a.level === 'bad' ? 0 : 1) - (b.level === 'bad' ? 0 : 1));
  // whether a run played through the DAC, by its own record: its history entry says so (since 0.17.1), the run shown
  // by its results, a measurement only a DAC plays, one no DAC plays; else null (an older entry: not said)
  // (res: the run's results, or the page's entry holding them, {runId, results})
  QA.runDac = (r, res) => QA.present.runDac(r, res);
  QA.flagWords = (flags, l1, res) => QA.rankFlags(flags).map((f) => (f.level === 'bad' ? '✗ ' : '! ') + QA.present.reach(QA.present.codeWords(QA.present.plain(QA.present.public(QA.present.checkNames(QA.termWords(String(f.text || ''))))), l1), res));   // (l1: the run's own maximum input level, where it is shown)
  // why DAC results at the capture rate in use would read "not judged", naming that rate ('' when they are judged)
  QA.charJudgedWords = (w) => {
    if (!w || w.state === 'current' || w.state === 'skipped') return '';
    const at = (w.rate / 1000) + ' kHz';
    if (w.state === 'notSupported') return `DAC capture rate is ${at} (DAC: device and path): the analyzer cannot be characterised at that rate, so DAC results are not judged against its own noise and distortion.`;
    // (C3: what is so, and what to do; the button goes where the cure is, Signal path) (a wiring this version cannot
    // characterise: none since 0.51.0, the state kept for one that is not built)
    if (w.state === 'notBuilt') return `The signal path uses the ${w.wiring} inputs. This version cannot characterise the analyzer for DAC measurements with ${w.wiring} inputs, so the DAC can be measured as wired now, its results shown but not judged against the analyzer’s own noise and distortion.`;
    // (each wiring its own record, since 0.51.0: the words name the inputs the record is for)
    const ins = w.wiring ? ` for ${w.wiring} inputs` : '';
    if (w.state === 'outOfDate') return `The analyzer’s characterisation${ins} at ${at}, the rate DAC measurements capture at, is out of date: their results are marked “not judged” until it is made again.`;
    return `The analyzer is not characterised${ins} at ${at}, the rate DAC measurements capture at: their results are marked “not judged”.`;
  };
  QA.charWanted = () => {
    const s = QA.settings && QA.settings(), C = QA.S.char;
    if (!s || !s.dac || !s.dac.source || s.dac.source === 'Analyzer outputs' || !C || !C.connected) return '';
    // the rate DAC measurements capture at, named (its own record is what they are judged against)
    const words = QA.charJudgedWords(C.dacJudged);
    if (!words) return '';
    // (nothing to make at 384 kHz: no button that leads to nothing)
    const go = (C.dacJudged || {}).state === 'notSupported' ? '' : (C.dacJudged || {}).state === 'notBuilt' ? '<button type="button" data-act="nav" data-page="signal" title="Signal path: the analyzer’s inputs, balanced or unbalanced">Open Signal path</button>'
      : '<button type="button" data-act="nav" data-page="analyzer" title="The Analyzer page’s characterisation card">Characterise the analyzer</button>';
    return `<div class="banner warn char-wanted"><span class="grow">${esc(words)}</span>${go}</div>`;
  };
  QA.staleChecks = (r, live) => {
    const j = QA.S.server.job;
    if (live || !j || (j.runIds || []).indexOf(r.runId) >= 0) return false;
    if (r.created && String(r.created) >= String(j.created)) return false;
    if (QA.jobActive(j)) return true;
    const ms = (j.measurements || []).concat(((j.recipe || {}).steps || []).map((x) => x.meas));
    return j.state !== 'done' && ms.indexOf(r.measurement) >= 0;
  };
  const progressLine = (job) => {
    const p = job.progress, frac = QA.progressFrac(p);
    return `<div class="progress"><span class="dot live pulse"></span><b style="font-weight: 600">${esc(QA.progressHead(job))}</b><span class="muted num">${esc(QA.progressWords(p))}${p.n > 1 && p.measurement !== 'rest' && !new RegExp(' of ' + p.n + '\\b').test(p.message || '') ? ' · ' + QA.progressCount(p) + ' of ' + p.n : ''}</span><span class="track"><span class="fill" style="display: block; width: ${(100 * frac).toFixed(1)}%"></span></span>${QA.seqButtons(job, false)}${QA.infoBtn('job', 'About running')}</div>`;
  };
  // The 384 kHz check's prompt or progress above the Projects page: it runs with no project open, from the Analyzer
  // page, and what it asks for must not go out of sight (the characterisation's are in its own card there)
  const jobOverList = () => {
    const j = (QA.S.server || {}).job;
    if (!j || !QA.jobActive(j) || j.kind === 'characterise') return '';
    return `<div class="over-list">${j.state === 'waiting' && j.prompt ? QA.waitBanner(j) : progressLine(j)}</div>`;
  };
  // what a recording that ended has to say beside its length: why it is shorter than requested (not where the person stopped
  // it), the separate stretches it is made up of, the places where frames are missing, and what went wrong after its end
  const recShort = (rec) => {
    const all = rec.lost || [], n = all.filter((e) => e.frames && !e.estimated).length, m = all.length - n, out = [];
    if (rec.why && rec.why !== 'Stopped') out.push('The recording ended early (' + rec.of + ' s requested): ' + rec.why.replace(/\.$/, '') + '.');
    if (rec.pieces > 1) out.push('The file is made up of ' + rec.pieces + ' separate stretches.');
    if (n) out.push('Frames are missing in ' + n + (n === 1 ? ' place.' : ' places.'));
    if (m) out.push('Frames may be missing in ' + m + (n ? ' more' : '') + (m === 1 ? ' place.' : ' places.'));
    if (rec.warning) out.push(rec.warning.replace(/\.$/, '') + '.');
    return out.length ? ' ' + esc(out.join(' ')) : '';
  };
  // A newer release, once GitHub has named one (GET /state's newRelease): one quiet line, the last over the page, with the way to the
  // release's page in the browser (a link that leaves the window), until it is closed or the check is turned off
  QA.releaseWords = () => { const n = (QA.S.server || {}).newRelease; return n ? 'Version ' + n.version + ' is available' : ''; };
  QA.releaseLine = () => {
    const st = QA.S.server || {}, n = st.newRelease;
    if (!n || QA.S.ui.releaseClosed === n.version || (st.prefs || {}).checkForRelease === false) return '';
    return `<div class="banner release" role="status"><span class="grow">${esc(QA.releaseWords())}. You have ${esc(n.have)}. <a class="linkish" href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">Open the release’s page</a></span><button type="button" data-act="release-close" title="Close this message until the next start">Close</button>${QA.infoBtn('new_releases', 'About new releases')}</div>`;
  };
  function banners() {
    const st = QA.S.server, page = QA.page(), out = [];
    const a = st.analyzer;
    if (!a.connected) {
      out.push(`<div class="banner warn"><span class="grow">${esc(a.error || 'The analyzer isn’t connected.')}${QA.infoBtn('reconnect', 'About a lost analyzer')}</span>${a.reconnecting ? '<span class="pulse">Looking for it…</span><button type="button" data-act="disconnect" title="Stop looking for the analyzer">Stop looking</button>' : QA.S.ui.connecting ? '<span>Connecting…</span>' : `<button type="button" data-act="connect" title="Opens the QA403 on USB; Demo mode turns off">Connect the QA403</button><button type="button" data-act="connect-demo" title="Opens the simulated analyzer; Demo mode turns on">Connect in demo mode</button>`}</div>`);
    }
    // (stays until they are back or the project is opened again: nothing plays meanwhile)
    if (st.settingsNotBack) out.push(`<div class="banner bad"><span class="grow">${esc(st.settingsNotBack.text)}</span><button type="button" data-act="settings-put-back">Put the settings back</button></div>`);
    if (st.error && st.error !== QA.S.ui.dismissed && (a.connected || st.error !== a.error)) out.push(`<div class="banner bad"><span class="grow">${esc(QA.present.savedLog(String(st.error)))}</span><button type="button" data-act="dismiss">Dismiss</button></div>`);
    const job = st.job;
    if (job && job.state === 'waiting' && job.prompt) out.push(QA.waitBanner(job));
    const chEnd = QA.charEnding();
    if (chEnd) out.push(chEnd);
    // (nor on a page only the analyzer's generator plays, on a converter project: its characterisation judges nothing there)
    const chWant = (QA.present && QA.present.of(page) && QA.present.dac(page)) || (QA.present && QA.present.converter && QA.present.converter(page)) ? '' : QA.charWanted();
    if (chWant) out.push(chWant);
    // a run of this page refused for want of the DAC check: the page's own message, the way there beside it
    const rf = QA.S.ui.refused;
    // (said while the page shows what it showed when refused: a run made since, from here or elsewhere, ends it)
    if (rf && rf.setup && (rf.project !== (st.project ? st.project.path : null) || QA.needs(rf.page) !== rf.text)) QA.S.ui.refused = null;     // put right, or another project
    if (QA.S.ui.refused && rf.page === page && (((st.current || {})[page] || null) === rf.run)) out.push(`<div class="banner bad refused" role="alert"><span class="grow">${esc(rf.text)}</span>${page === 'dac' ? '' : rf.setup ? QA.needsWay(rf.to, page).replace('class="linkish" ', '') : '<button type="button" data-act="nav" data-page="dac">Open DAC: device and path</button>'}<button type="button" data-act="refused-close" title="Close this message">Close</button></div>`);
    const stop = stopped(page);
    if (stop) out.push(stop);
    if (job && job.state === 'running') out.push(progressLine(job));
    // (an error in the analysis alone: the stream goes on and so does its tone, which the status's outputOn says, as the pill does)
    if (st.live && st.live.error) {
      const said = esc(QA.present.savedLog(String(st.live.error)));
      out.push(`<div class="banner bad"><span class="grow">${a.outputOn ? 'Continuous mode cannot calculate its readings: ' + said.replace(/\.+$/, '') + '. The tone is still playing. Click Stop to turn it off.' : 'Continuous mode stopped: ' + said}</span></div>`);
    }
    // sticky warnings: they stay until cleared, so a clip or a drop between glances isn't missed
    const al = st.alerts || {};
    const times = (n) => (n === 1 ? 'once' : n === 2 ? 'twice' : n + ' times');
    const when = (x) => (x.last || '').slice(11, 16);
    if (al.clipped) out.push(`<div class="banner bad"><span class="grow"><b>The input clipped</b> ${times(al.clipped.count)}, last in ${esc(al.clipped.where)} at ${esc(when(al.clipped))}. Results from a clipped block are wrong: choose a higher input range (or Auto) and measure again.</span><button type="button" data-act="alert-clear" data-kind="clipped">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    // (a DAC run refused once its file had started: worked out, not read, so its own head says so, naming the part)
    if (al.inputLimit) out.push(`<div class="banner bad"><span class="grow">${al.inputLimit.head ? `<b>${esc(al.inputLimit.head)}</b> In ${esc(al.inputLimit.where)} at ${esc(when(al.inputLimit))}.` : `<b>The analyzer’s inputs read more than they take</b> ${times(al.inputLimit.count)}, last in ${esc(al.inputLimit.where)} at ${esc(when(al.inputLimit))}.`} The outputs were silenced (a DAC’s files you play yourself: stop the player) and the hookup withdrawn: lower the level, or put a divider before the inputs (Signal path), then confirm the hookup again.</span><button type="button" data-act="alert-clear" data-kind="inputLimit">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    // (since 0.30.0) a playback device the program could not put back whole, and this computer's sound output moved
    // while it held one: said at once, with what to do by hand (the words are the program's own, from the log)
    if (al.dacNotPutBack) out.push(`<div class="banner bad"><span class="grow"><b>A playback device could not be put back whole</b>: ${esc(al.dacNotPutBack.where)}</span><button type="button" data-act="alert-clear" data-kind="dacNotPutBack">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    if (al.dacOutputMoved) out.push(`<div class="banner warn"><span class="grow">${esc(al.dacOutputMoved.where)}</span><button type="button" data-act="alert-clear" data-kind="dacOutputMoved">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    if (al.glitch) out.push(`<div class="banner warn"><span class="grow"><b>Continuous mode caught a glitch</b> ${times(al.glitch.count)}, last at ${esc(when(al.glitch))}: ${esc(al.glitch.where)}. A sharp step that doesn’t repeat: a crackle, a dropout, a valve or a joint making intermittent contact. Tap things while you watch to find it.</span><button type="button" data-act="alert-clear" data-kind="glitch">Clear</button>${QA.infoBtn('glitches', 'About the glitch catcher')}</div>`);
    // the recorder: while live, what the inputs hear goes to a WAV file; or, ended, a recording started over the API (while it
    // runs it is a job, on the progress line above), until it is closed, another job starts or continuous mode does
    const cap = job && job.kind === 'capture' && !QA.jobActive(job) && !st.live && st.capture && st.capture.job === job.id && st.capture.path && QA.S.ui.stoppedSeen !== job.id ? st.capture : null;
    const rec = (st.live && st.live.recording) || cap;
    if (rec) out.push(`<div class="banner ${rec.done ? 'ok' : 'warn'}"><span class="grow">${rec.done ? '<b>Recorded</b> ' + esc(QA.secs(rec.seconds)) + ' of the inputs to ' + esc(rec.path.split('/').slice(-2).join('/')) + '.' + recShort(rec) : '<span class="dot live pulse"></span> <b>Recording</b> the inputs: ' + esc(m(rec.seconds, 1)) + ' of ' + esc(m(rec.of, 0)) + ' s'}</span>${rec.done ? `<button type="button" data-act="reveal" data-path="${esc(rec.path)}">Reveal in Finder</button>${cap ? `<button type="button" data-act="stopped-close" data-job="${esc(cap.job)}" title="Close this message">Close</button>` : ''}` : '<button type="button" data-act="record-stop">Stop</button>'}${QA.infoBtn('recorder', 'About the recorder')}</div>`);
    if (al.dropped) out.push(`<div class="banner warn"><span class="grow"><b>Continuous mode lost data</b> ${times(al.dropped.count)}, the last time in ${esc(al.dropped.where)} at ${esc(when(al.dropped))}: the Mac fell behind the analyzer, or the stream to its outputs had a gap. Lost blocks are left out of the average, and a gap in the output stream starts the average again. Runs made with Continuous off are not affected.</span><button type="button" data-act="alert-clear" data-kind="dropped">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    if (al.ranged) out.push(`<div class="banner warn"><span class="grow"><b>A transient raised the input range</b> ${times(al.ranged.count)}, last at ${esc(when(al.ranged))}: ${esc(al.ranged.where)}. The average started again on the higher range, whose own floor is higher: until the range comes back down, the noise read may be the range’s rather than the device’s.</span><button type="button" data-act="alert-clear" data-kind="ranged">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    if (QA.isMeas(page)) {
      const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
      const r = live || QA.resultsOn(page);
      // a run made before the job now running: its checks are that run's, not the new one's, and wait in its record
      // a page drawn from its run's presentation says its checks in its own section, a problem above its cards
      const checks = r && r.results && !QA.staleChecks(r, live) && !(QA.present && QA.present.of(page)) ? r.results.checks || [] : [];
      checks.filter((c) => !(al.clipped && /^The input clipped/.test(c.text))).forEach((c) => out.push(`<div class="banner ${c.level === 'ok' ? 'ok' : c.level === 'bad' ? 'bad' : 'warn'}"><span class="grow">${esc(QA.keptWords(c.text))}</span>${QA.infoBtn('session_check', 'About the after-run check')}</div>`));
    }
    out.push(QA.releaseLine());
    return out.join('');
  }

  // -- the steps table (stepped sweeps) ------------------------------------------------------------------------------------------
  function steps(page) {
    const r = QA.resultsOn(page);
    const res = r && r.results;
    if (!res || !res.steps) return '';
    const rows = res.steps;
    const tvf = page === 'tvf';
    // (the picked step first: a page drawn from its presentation needs it alone, and builds no table it won't show)
    // the picked step's spectrum and waveform, beside the table
    const pk = QA.S.ui.stepPick && QA.S.ui.stepPick.run === r.runId ? QA.S.ui.stepPick : null;
    const pv = pk && QA.S.stepPrev[pk.run + ':' + pk.i];
    const preview = !pk ? `<div class="muted" style="font-size: 12px; padding: 8px 2px 2px">Click a step for its spectrum and waveform.</div>`
      : `<div class="card-head" style="margin-top: 10px"><b>Step ${pk.i + 1}</b><span class="muted num" style="font-size: 12px">${pv ? esc((tvf ? QA.hz(pv.f) + ' · ' : sg(pv.dbv, 1) + ' dBV · ') + 'input +' + pv.inputRange + ' dBV · ' + pv.window + ' window') : 'loading…'}${pv && pv.overloaded ? ' · <b style="color: var(--danger)">clipped</b>' : ''}</span><span class="grow"></span><button type="button" class="small-btn" data-act="step-move" data-d="-1"${pk.i > 0 ? '' : ' disabled'}>‹ Previous</button><button type="button" class="small-btn" data-act="step-move" data-d="1"${pk.i < rows.length - 1 ? '' : ' disabled'}>Next ›</button><button type="button" class="info" data-act="step-close" aria-label="Close the preview">✕</button></div>`
        + `<div class="step-prev"><canvas id="prevSpec" role="img" aria-label="Spectrum">Spectrum</canvas><canvas id="prevWave" role="img" aria-label="Waveform">Waveform</canvas></div>`;
    // a page drawn from its run's presentation has its steps in its own table (Sweep data): here, the picked step's
    // spectrum and waveform alone, and the run's data
    if (QA.present && QA.present.of(page)) {
      return `<div class="card-head"><h2 class="hd"><b>A step's spectrum and waveform</b></h2><span class="muted" style="font-size: 12px">${pk ? '' : 'Pick a step in Sweep data, above.'}</span><span class="grow"></span><button type="button" class="small-btn" data-act="report" data-fmt="csv" data-run="${esc(r.runId)}">Data (CSV)</button></div>` + (pk ? preview : '');
    }
    // A level sweep set at the output: the generator level each step played, and what each channel put out in watts or volts.
    const d = !tvf && res.drive, U = d ? d.unit : '', ok = d ? (U === 'W' ? 'watts' : 'volts') : '';
    const grid = 'grid-template-columns: 34px minmax(84px, 1.1fr) minmax(60px, 0.8fr) repeat(6, minmax(82px, 1fr)) 52px';   // the minimums keep the headings whole; the table scrolls sideways when narrower
    const cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r-text)';
    const IN = 'The analyzer’s input range; blue where it changed', TN = ': distortion and noise against the tone';
    // tones from an outside source: no generator to read a gain against, each step's level against the tone at the
    // reference; settling off: one reading a step, none to agree
    const ext = tvf && res.outside, GAIN = ext ? ': the level against the tone at ' + QA.hzShort((res.outside.ref || {}).hz || 1000) : ': the gain read at this step';
    const GW = ext ? 'level' : 'gain', settleOff = rows.every((s) => s.settled === null || s.settled === undefined);
    const TRIES = settleOff ? 'Acquisitions taken at this step: one, as settling was off' : 'Acquisitions taken until two agreed; ✕: they never did';
    const heads = tvf ? [['i', '#', '', 'The step’s number'], ['x', 'Frequency', '', 'The tone played at this step'], ['in', 'Input', '', IN], ['Lgain', 'L ' + GW + ',\u00a0dB', cl, 'Left' + GAIN], ['Lphase', 'L phase (°)', cl, 'Left: the phase read at this step'], ['Lthdn', 'L THD+N,\u00a0dB', cl, 'Left' + TN], ['Rgain', 'R ' + GW + ',\u00a0dB', cr, 'Right' + GAIN], ['Rphase', 'R phase (°)', cr, 'Right: the phase read at this step'], ['Rthdn', 'R THD+N,\u00a0dB', cr, 'Right' + TN], ['', 'Tries', '', TRIES]]
      : [['i', '#', '', 'The step’s number'], ['x', d ? 'Generator, dBV' : 'Set, dBV', '', 'The generator level played at this step'], ['in', 'Input', '', IN], [d ? 'Lout' : 'Llevel', d ? 'L out, ' + U : 'L level,\u00a0dBV', cl, 'Left: the level it put out'], ['Lgain', 'L ' + GW + ',\u00a0dB', cl, 'Left' + GAIN], ['Lthdn', 'L THD+N,\u00a0dB', cl, 'Left' + TN], [d ? 'Rout' : 'Rlevel', d ? 'R out, ' + U : 'R level,\u00a0dBV', cr, 'Right: the level it put out'], ['Rgain', 'R ' + GW + ',\u00a0dB', cr, 'Right' + GAIN], ['Rthdn', 'R THD+N,\u00a0dB', cr, 'Right' + TN], ['', 'Tries', '', TRIES]];
    // sorted by a click on a heading; each row keeps its step number, and whether the input range changed going into it
    const table = 'steps-' + page;
    const numbered = rows.map((st, k) => ({ s: st, i: k, changed: k > 0 && rows[k - 1].inputRange !== st.inputRange }));
    const sortVal = (o, k) => { if (k === 'i') return o.i; if (k === 'x') return tvf ? o.s.f : o.s.dbv; if (k === 'in') return o.s.inputRange; const c = o.s[k[0]], f = k.slice(1); return !c ? null : f === 'out' ? c[ok] : c[f]; };
    // the output column in fixed decimals throughout, three significant figures at its smallest (0.0498 beside 0.1245)
    const outs = d ? rows.reduce((a, s) => a.concat(['L', 'R'].map((c) => s[c] && s[c][ok]).filter((x) => x !== null && x !== undefined && isFinite(x) && x > 0)), []) : [];
    const outDp = outs.length ? Math.min(4, Math.max(0, 2 - Math.floor(Math.log10(Math.min.apply(null, outs))))) : 3;
    const outOf = (o) => (o && o[ok] !== null && o[ok] !== undefined ? (+o[ok]).toFixed(outDp) : '—');
    const hzCol = QA.hzColumn(rows.map((s) => s.f));
    const cell = (x) => (Array.isArray(x) ? `<span style="${x[1]}">${QA.keepUnits(esc(x[0]))}</span>` : `<span>${QA.keepUnits(esc(x))}</span>`);
    const v = (o, k, dp, signed, suf) => (o ? (signed ? sg(o[k], dp) : m(o[k], dp)) + (suf || '') : '—');
    const body = QA.sortRows(numbered, table, sortVal, 'i', 1).map((o) => {
      const s = o.s, i = o.i;
      const inp = `<span style="color: ${o.changed ? 'var(--accent)' : 'var(--text-2)'}"${o.changed ? ' title="Blue: the input range changed going into this step"' : ''}><span class="nw">${s.inputRange ? '+' + s.inputRange : '0'} dBV</span>${s.overloaded ? ' ⚠' : ''}</span>`;
      const reads = `<span style="color: ${s.settled === false ? 'var(--warn)' : 'var(--text-3)'}" title="${s.settled === false ? 'Never settled' : 'Acquisitions taken'}">${s.tries}${s.settled === false ? ' ✕' : ''}</span>`;
      const cells = tvf ? [String(i + 1), hzCol(s.f)] : [String(i + 1), sg(s.dbv, 1)];
      const rest = tvf ? [v(s.L, 'gain', 4, true), v(s.L, 'phase', 3, true, '°'), v(s.L, 'thdn', 1), v(s.R, 'gain', 4, true), v(s.R, 'phase', 3, true, '°'), v(s.R, 'thdn', 1)]
        : [d ? outOf(s.L) : v(s.L, 'level', 3), v(s.L, 'gain', 4, true), v(s.L, 'thdn', 1), d ? outOf(s.R) : v(s.R, 'level', 3), v(s.R, 'gain', 4, true), v(s.R, 'thdn', 1)];
      const on = QA.S.ui.stepPick && QA.S.ui.stepPick.run === r.runId && QA.S.ui.stepPick.i === i;
      return `<div class="table-row num pick${on ? ' on' : ''}" style="${grid}" data-act="step-pick" data-i="${i}" data-run="${esc(r.runId)}" title="Show this step’s spectrum and waveform">${cells.map(cell).join('')}${inp}${rest.map(cell).join('')}${reads}</div>`;
    }).join('');
    return `<div class="card-head"><h2 class="hd"><b>Sweep data</b></h2>${QA.infoBtn('steps_table', 'About the steps table')}<span class="muted num" style="font-size: 12px">${rows.length} steps, both channels${res.stopped ? ' · stopped: ' + esc(res.stopped) : ''}</span><span class="grow"></span><button type="button" class="small-btn" data-act="report" data-fmt="csv" data-run="${esc(r.runId)}">Data (CSV)</button></div>`
      + `<div class="table-scroll" data-name="Sweep data"><div class="table-head num" style="${grid}">${QA.sortHead(table, heads, 'i', 1)}</div>${body}</div>` + preview;
  }

  // -- sortable tables: click a heading to sort by it, again to turn the order round ---------------------------------------------
  // heads: [[key, label, style?]]; the state is kept per table in QA.S.ui.sort[table] = {key, dir}
  QA.sortOf = (table, defKey, defDir) => (QA.S.ui.sort && QA.S.ui.sort[table]) || { key: defKey, dir: defDir || 1 };
  QA.sortRows = (rows, table, value, defKey, defDir) => {
    const st = QA.sortOf(table, defKey, defDir);
    const v = (r) => { const x = value(r, st.key); return x === null || x === undefined || (typeof x === 'number' && !isFinite(x)) ? null : x; };
    return rows.slice().sort((a, b) => { const x = v(a), y = v(b); if (x === null && y === null) return 0; if (x === null) return 1; if (y === null) return -1; return (x < y ? -1 : x > y ? 1 : 0) * st.dir; });
  };
  QA.sortHead = (table, heads, defKey, defDir) => {
    const st = QA.sortOf(table, defKey, defDir);
    // each heading's hover line (h[3]) says what the column holds; a sortable one adds that a click sorts by it
    return heads.map((h) => (h[0] ? `<span class="sort-cell" role="columnheader"${st.key === h[0] ? ` aria-sort="${st.dir > 0 ? 'ascending' : 'descending'}"` : ''} style="${h[2] || ''}"><button type="button" class="sort-head${st.key === h[0] ? ' on' : ''}" data-act="sort" data-table="${table}" data-key="${h[0]}" style="${h[2] || ''}" ${h[3] ? `data-tip="${esc(h[3] + '; click sorts')}" aria-describedby="${QA.tipId(h[3])}"` : 'title="Sort by this column"'}>${esc(h[1])}${st.key === h[0] ? `<span class="sort-mark" aria-hidden="true">${st.dir > 0 ? ' ▲' : ' ▼'}</span>` : ''}</button></span>` : `<span style="${h[2] || ''}"${h[3] ? ` tabindex="0" data-tip="${esc(h[3])}" aria-describedby="${QA.tipId(h[3])}"` : ''}>${esc(h[1])}</span>`)).join('');
  };

  // -- the harmonics table: every harmonic to H20, both channels, with phase ---------------------------------------------------------
  // A stretch of the run's first block on its own (Envelope view, Spectrum of this stretch): its spectrum and waveform, small
  function stretch(page) {
    const st = QA.S.stretch, r = QA.resultsOn(page);
    if (!st || st.page !== page || !r || st.run !== r.runId) return '';
    const p = st.p, lv = ['L', 'R'].map((c) => c + ' ' + sg(p.levels[c], 1) + ' dBV').join(' · ');
    return `<div class="card-head"><h2 class="hd"><b>The stretch from ${m(p.from, 2)} to ${m(p.to, 2)} ms</b></h2>${QA.infoBtn('stretch', 'About a stretch')}<span class="muted num" style="font-size: 12px">${p.frames} frames · ${esc(p.window)} window · bins ${m(p.binHz, 2)} Hz apart · ${esc(lv)}</span><span class="grow"></span><button type="button" class="small-btn" data-act="stretch-close" title="Put the stretch away">Close</button></div>`
      + `<div class="step-prev"><canvas id="prevSpec" role="img" aria-label="Spectrum">Spectrum</canvas><canvas id="prevWave" role="img" aria-label="Waveform">Waveform</canvas></div>`;
  }

  // The dBV columns of the harmonics and spurs tables come from the results, at the analyzer's inputs: with an External
  // gain on the page (taken off its level reading and graph only) the table's head says so
  QA.atInputsOf = (page) => { const g = QA.drawSettings(page, QA.resultsOn(page)) || {}; return isFinite(g.extGain) && g.extGain ? ' · dBV at the analyzer’s inputs' : ''; };
  function harmonics(page) {
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live || QA.resultsOn(page);
    const res = r && r.results;
    if (!QA.isThd(page) || !res || !res.channels || !res.channels.L || !res.channels.L.harmonics) return '';
    const L = res.channels.L.harmonics, Rr = res.channels.R.harmonics;
    const rows = L.map((h, i) => ({ n: h.n, hz: h.hz, L: h, R: Rr[i] || {} }));
    if (!rows.length) return '';
    const val = (x, k) => (k === 'n' ? x.n : k === 'sim' ? ((QA.simHarmonics()[0] || { t: { harmonics: [] } }).t.harmonics.find((h) => h.n === x.n) || {}).dbc : k === 'dbcL' ? x.L.dbc : k === 'dbcR' ? x.R.dbc : k === 'phL' ? x.L.phase : k === 'phR' ? x.R.phase : x.n);
    const sorted = QA.sortRows(rows, 'harm', val, 'n', 1);
    const cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r-text)';
    // a transient from LTspice, ticked: its harmonics in a column of their own
    const sim = page === 'thd' ? QA.simHarmonics()[0] : null;
    const simOf = (n) => { const h = sim && sim.t.harmonics.find((x) => x.n === n); return h && h.dbc > -160 ? m(h.dbc, 1) + ' dBc · ' + sg(h.phase, 0) + '°' : '—'; };      // under −160 dBc: the arithmetic's own floor
    const grid = 'grid-template-columns: 44px minmax(76px, 1fr) minmax(72px, 1.5fr) minmax(76px, 0.9fr) minmax(52px, 0.6fr) minmax(72px, 1.5fr) minmax(76px, 0.9fr) minmax(52px, 0.6fr)' + (sim ? ' minmax(72px, 1.3fr)' : '');
    const lvl = (h) => (h.dbc === null || h.dbc === undefined ? '—' : m(h.dbc, 1) + ' dBc · ' + QA.pct(h.dbc));
    // a harmonic under the noise: its floor as a level, in the column's dBV (the floor is kept against the tone, dBc). The tone's
    // level is the one the harmonics' dBV were worked from (a harmonic seen: its dBV less its dBc), else the channel's fundamental
    const fin = (v) => v !== null && v !== undefined && isFinite(v);
    const toneOf = (c) => { const ch = res.channels[c] || {}, h = (ch.harmonics || []).find((x) => fin(x.dbv) && fin(x.dbc)); return h ? h.dbv - h.dbc : ch.fundamental; };
    // (a floor to one decimal, as the levels read in the same column; each figure kept with its unit)
    // (a level with its sign, as every level the window writes: QA.fig)
    const dbv = (h, c) => (fin(h.dbc) ? QA.fig.level(h.dbv, 1) + ' dBV' : !fin(h.floorDbc) ? '—' : fin(toneOf(c)) ? 'floor ' + QA.fig.level(h.floorDbc + toneOf(c), 1) + ' dBV' : 'floor ' + m(h.floorDbc, 1) + ' dBc');
    const ph = (h) => (h.phase === null || h.phase === undefined ? '—' : sg(h.phase, 0) + '°');
    // a cell may break between its two parts ("−111.0 dBc · 0.00028 %", "floor −138.2 dBV"), never between a figure and its
    // unit, and never runs past its column
    const two = (t) => t.split(/ · |(?<=^floor) /).map((x) => `<span class="nw">${esc(x)}</span>`).join(/ · /.test(t) ? ' · ' : ' ');
    const hzCol = QA.hzColumn(rows.map((x) => x.hz));
    const body = sorted.map((x) => `<div class="table-row num" style="${grid}"><span>H${x.n}</span><span class="nw hz">${esc(hzCol(x.hz))}</span><span style="${cl}">${two(lvl(x.L))}</span><span style="${cl}">${two(dbv(x.L, 'L'))}</span><span style="${cl}">${esc(ph(x.L))}</span><span style="${cr}">${two(lvl(x.R))}</span><span style="${cr}">${two(dbv(x.R, 'R'))}</span><span style="${cr}">${esc(ph(x.R))}</span>${sim ? `<span class="sim-col">${esc(simOf(x.n))}</span>` : ''}</div>`).join('');
    const seen = rows.filter((x) => (x.L.dbc !== null && x.L.dbc !== undefined) || (x.R.dbc !== null && x.R.dbc !== undefined)).length;
    // the same as bars: each harmonic's level against the tone, left and right, on a scale of dB; the noise there as a tick
    const okv = (v) => v !== null && v !== undefined && isFinite(v);
    const shownBars = rows.filter((x) => x.n <= 12);
    const levels = [];
    shownBars.forEach((x) => ['L', 'R'].forEach((c) => { if (okv(x[c].dbc)) levels.push(x[c].dbc); if (okv(x[c].floorDbc)) levels.push(x[c].floorDbc); }));
    let bars = '';
    if (levels.length) {                 // the floors' ticks are worth showing even when no harmonic stands clear (a clean device reads all '<')
      const top = Math.min(0, Math.ceil((Math.max.apply(null, levels) + 2) / 10) * 10), bottom = Math.min(top - 40, Math.floor(Math.min.apply(null, levels) / 10) * 10);
      const hOf = (v) => Math.max(0, Math.min(100, 100 * (v - bottom) / (top - bottom)));
      const grid2 = [];
      for (let g = top; g >= bottom; g -= (top - bottom > 80 ? 20 : 10)) grid2.push(`<span class="hb-grid" style="bottom: ${hOf(g)}%"><i>${m(g, 0)}</i></span>`);
      const col = (x) => `<div class="hb-col" title="H${x.n} · ${esc(QA.hz(x.hz))} · L ${esc(lvl(x.L))} · R ${esc(lvl(x.R))}">`
        + ['L', 'R'].map((c) => `<span class="hb-slot">${okv(x[c].floorDbc) ? `<i class="hb-floor" style="bottom: ${hOf(x[c].floorDbc)}%"></i>` : ''}${okv(x[c].dbc) ? `<b class="hb-bar ${c === 'L' ? 'l' : 'r'}${QA.S.ui.mono && c === 'R' ? ' hatch' : ''}" style="height: ${hOf(x[c].dbc)}%"></b>` : ''}</span>`).join('')
        + `<em>H${x.n}</em></div>`;
      bars = `<div class="harm-bars"><div class="hb-plot" role="img" aria-label="Harmonics as bars, dB against the tone">${grid2.join('')}<div class="hb-cols">${shownBars.map(col).join('')}</div></div><div class="hb-unit muted">dBc ${QA.infoBtn('harm_bars', 'About the bars')}</div></div>`;
    }
    // THD counting past the table's last row (Band, a low tone): how far, and what it counted up there, so the THD tile's figure
    // can be told where it comes from when the table shows none of it
    const lastN = rows[rows.length - 1].n, thdTop = Math.max.apply(null, ['L', 'R'].map((c) => (res.channels[c] && isFinite(res.channels[c].thdTop) ? +res.channels[c].thdTop : 0)));
    const aboveOf = (c) => (res.channels[c] && okv(res.channels[c].thdAboveListed) ? m(res.channels[c].thdAboveListed, 1) + ' dBc together' : 'below the noise');
    const pastTable = thdTop > lastN ? ' · THD counts to H' + thdTop + ', H' + (lastN + 1) + ' and up' + (['L', 'R'].some((c) => res.channels[c] && okv(res.channels[c].thdAboveListed)) ? ': L ' + aboveOf('L') + ', R ' + aboveOf('R') : ' below the noise') : '';
    return `<div class="card-head"><h2 class="hd"><b>Harmonics</b></h2>${QA.infoBtn('harm_table', 'About the harmonics table')}<span class="muted num" style="font-size: 12px">H2 to H${lastN} · ${seen} above the noise${esc(pastTable)} · level against the tone, and phase against it${QA.atInputsOf(page)}</span></div>`
      + bars
      + `<div class="table-scroll" data-name="Harmonics"><div class="table-head num" style="${grid}">${QA.sortHead('harm', [['n', 'Order', '', 'The harmonic’s number: 2 is twice the tone’s frequency'], ['', 'Frequency', '', 'Where the harmonic falls'], ['dbcL', 'L dBc', cl, 'Left: the harmonic against the tone'], ['', 'L dBV', cl, 'Left: the harmonic’s own level'], ['phL', 'L phase (°)', cl, 'Left: its phase against the tone’s'], ['dbcR', 'R dBc', cr, 'Right: the harmonic against the tone'], ['', 'R dBV', cr, 'Right: the harmonic’s own level'], ['phR', 'R phase (°)', cr, 'Right: its phase against the tone’s']].concat(sim ? [['sim', 'Simulated', 'color: var(--ov3)', 'What the simulation gave for it']] : []), 'n', 1)}</div>${body}</div>`;
  }

  // -- spurs: the largest peaks that are neither the tone nor its harmonics ------------------------------------------------
  // Readings by hand: each one as a row, by what was typed for it.
  function hand(page) {
    const r = QA.resultsOn(page), res = r && r.results;
    if (page !== 'trend' || !res || !res.hand || (QA.S.live && QA.S.live.measurement === page)) return '';
    const H = res.hand, tone = res.signal === 'Tone';
    const grid = 'grid-template-columns: minmax(120px, 1.6fr) repeat(' + (tone ? 5 : 3) + ', minmax(90px, 1fr))';
    const body = H.rows.map((x, i) => `<div class="table-row num" style="${grid}"><span>${esc(x.label)}<span class="muted"> · ${i + 1}</span></span><span style="color: var(--trace-l)">${QA.fig.level(x.L.level, 3)}</span><span style="color: var(--trace-r-text)">${QA.fig.level(x.R.level, 3)}</span><span style="font-weight: 600">${x.balance === null ? '—' : sg(x.balance, 3)}</span>`
      + (tone ? `<span style="color: var(--trace-l)">${m(x.L.thdn, 1)}</span><span style="color: var(--trace-r-text)">${m(x.R.thdn, 1)}</span>` : '') + '</div>').join('');
    return `<div class="card-head"><h2 class="hd"><b>All results</b></h2>${QA.infoBtn('trend_hand', 'About readings by hand')}<span class="muted num" style="font-size: 12px">${H.rows.length} ${H.rows.length === 1 ? 'logged sample' : 'logged samples'} against ${esc(H.what.charAt(0).toLowerCase() + H.what.slice(1))}, in the order taken</span></div>`
      + `<div class="table-scroll hand-table" data-name="All results"><div class="table-head num" style="${grid}"><span>${esc(H.what)}</span><span style="color: var(--trace-l)">L · dBV</span><span style="color: var(--trace-r-text)">R · dBV</span><span>R−L · dB</span>${tone ? '<span style="color: var(--trace-l)">L · THD+N dB</span><span style="color: var(--trace-r-text)">R · THD+N dB</span>' : ''}</div>${body}</div>`;
  }

  // Whether results r's verdict may say its curve's outcome beside `curve`: a run shown as measured with its saved
  // verdict, only beside the very curve it was graded with (its points, as the run saved them); any other, always
  QA.savedCurveIs = (r, curve) => !(r && r.results && r.analysis === 'as measured' && !r.gradedNow) || !r.gradedWith
    || JSON.stringify(((r.gradedWith || {}).curve || {}).points || null) === JSON.stringify((curve || {}).points || null);
  // Limits on other readings of this page, and (response, frequency sweep) a limit curve: shown with the limits.
  function moreLimits(page) {
    const st = QA.S.server;
    if (!QA.isMeas(page) || !st.settings.limits.on || (QA.S.live && QA.S.live.measurement === page)) return '';
    const ml = st.settings.moreLimits || {}, all = ml.rules || [], curved = page === 'fr' || page === 'tvf', curve = (ml.curves || {})[page];
    // (a verdict saved with Limits off is none: no Pass or Fail for the run, its rules or its curve, Limits on now or not)
    const r = QA.resultsOn(page), v0 = r && r.verdict, v = v0 && v0.limitsOn !== false ? v0 : null, graded = (v && v.more) || [];
    const savedShown = !!(r && r.results && r.analysis === 'as measured' && !r.gradedNow);
    const rd = QA.S.readings[page] || {}, names = (rd.rows || []).map((row) => row[0]);
    // where a rule finds each row (the app's places: a sub-row by the rows above it, a repeated name by which it is)
    const places = rd.places || names.map((n) => ({ reading: String(n).trim() }));
    // (the Result column the widest: a row's place, "Peak, true (between samples) · sample peak", read at 1280)
    const grid = 'grid-template-columns: minmax(230px, 3fr) 78px minmax(70px, 0.8fr) minmax(70px, 0.8fr) minmax(60px, 0.6fr) minmax(120px, 1.4fr) 34px';
    let k = -1;
    // what a crosstalk limit on L or R judges: a direction (an analyzer run's L is L→R; a DAC's, the channel that heard it)
    const gen = !!(r && r.results && r.results.generic);
    const isWay = (reading) => page === 'xtalk' && /→|^(Crosstalk|In a third octave|At the tone|⅓-octave crosstalk|Selective crosstalk)/.test(String(reading || ''));
    const optsOf = (reading) => (isWay(reading) ? [['LR', 'Both'], ['L', gen ? 'R→L (heard on L)' : 'L→R (driven L)'], ['R', gen ? 'L→R (heard on R)' : 'R→L (driven R)']]
      : [['LR', 'Both'], ['L', 'Left'], ['R', 'Right']]);
    const rows = all.map((rule, i) => {
      if (rule.meas !== page) return '';
      k += 1;
      // (a rule kept under an earlier name of its row: shown, matched and offered under today's, QA.termReading)
      // (a rule with a place, on a sub-row or one of two rows of a name: that row alone, QA.ruleRowIndex as the grading)
      const at = names.length ? QA.ruleRowIndex(page, rule, places) : -1, placed = !!((rule.under && rule.under.length) || (rule.nth !== undefined && rule.nth !== null));
      const rn = placed ? (at >= 0 ? places[at].reading : rule.reading) : QA.termReading(page, rule.reading, names.length ? names : null);
      // the run's grade beside this rule only where this rule graded it: the same reading (its reference in its name),
      // channels, least, most and margin; a grade by another rule on the same reading is said as that, with its rule
      const num0 = (x) => (x === null || x === undefined || x === '' ? null : +x);
      // (by the whole place: a rule moved from the steady "re rated output" to the burst one is not the rule that graded)
      const samePlace = (x) => JSON.stringify(x.under || []) === JSON.stringify(rule.under || []) && (x.nth === undefined || x.nth === null ? null : x.nth) === (rule.nth === undefined || rule.nth === null ? null : rule.nth);
      const g0 = graded[k] && graded[k].reading === rn && samePlace(graded[k]) ? graded[k] : null;
      const whole = !!g0 && String(g0.channel || '') === String(rule.channel || '') && num0(g0.min) === num0(rule.min) && num0(g0.max) === num0(rule.max)
        && (num0(g0.margin) || 0) === (num0(rule.margin) || 0);
      const g = whole ? g0 : null;
      const other = g0 && !whole && g0.state && g0.state !== 'not read' ? 'graded by another rule: ' + [g0.channel, num0(g0.min) !== null ? 'at least ' + m(g0.min, 3) : '', num0(g0.max) !== null ? 'at most ' + m(g0.max, 3) : '', num0(g0.margin) ? 'margin ' + m(g0.margin, 3) : ''].filter(Boolean).join(', ') + ': ' + String(g0.state).toUpperCase() : '';
      const opts = (at < 0 ? [`<option value="" selected>${esc(placed ? QA.placeText(rule) : rn)}</option>`] : [])
        .concat(places.map((p, j) => (p ? `<option value="${j}" data-place="${esc(JSON.stringify(p))}"${j === at ? ' selected' : ''}>${esc(QA.placeText(p))}</option>` : '')));
      // (the figure graded, to the decimals that show which side of the limit it lies on: never one printed onto it)
      const val = g && (g.state !== 'not read' || g.unsure) ? ['L', 'R'].filter((c) => g.values[c] !== undefined).map((c) => c + ' ' + (g.least && g.least[c] ? 'at least ' : '') + QA.sideFixed(+g.values[c], [num0(g.min), num0(g.max)], 3)).join(' · ') + (g.unit ? ' ' + g.unit : '') : '';
      const unsureWhy = g && g.unsure ? ['L', 'R'].filter((c) => g.unsure[c]).map((c) => g.unsure[c]).join(' ') : '';
      // with no verdict for it (none at all when no rule's reading is in the run), a rule on a reading the run on show hasn't is not read
      // (a limit set after the run on show, which its saved verdict does not hold: said, never a blank)
      const saved = savedShown;
      // (0.52.0) no verdict because a channel was not judged: this limit's own words where they name its reading
      const ug = !v && r && r.ungraded ? ['L', 'R'].filter((c) => r.ungraded[c]).map((c) => r.ungraded[c]).join(' ') : '';
      const ugMine = ug && rn && ug.indexOf(String(rn)) >= 0 ? ug : '';
      const badge = other ? `<span class="muted rule-other">${esc(other)}</span>` : !g && ugMine ? `<span class="verdict ungraded" tabindex="0" data-tip="${esc(ugMine)}" aria-describedby="${QA.tipId(ugMine)}">Not judged</span>`
        : !g && ug ? '<span class="muted">no verdict: another limit is not judged</span>' : !g ? (r && r.results && names.length && at < 0 ? '<span class="muted">not read</span>' : saved ? '<span class="muted">not in its saved verdict: Regrade against current limits grades it</span>' : '') : g.state === 'pass' ? '<span class="verdict pass">PASS</span>' : g.state === 'marginal' ? '<span class="verdict marginal">MARGINAL</span>' : g.state === 'fail' ? '<span class="verdict fail">FAIL</span>' : unsureWhy ? `<span class="verdict ungraded" tabindex="0" data-tip="${esc(unsureWhy)}" aria-describedby="${QA.tipId(unsureWhy)}">Not judged</span>` : '<span class="muted">not read</span>';
      const num = (f, ph) => `<input type="text" inputmode="decimal" class="num" data-rule="${f}" data-i="${i}" value="${rule[f] === null || rule[f] === undefined || (f === 'margin' && !rule[f]) ? '' : esc(String(rule[f]))}" placeholder="${ph}" aria-label="${ph}">`;
      // (the row carries the rule it shows and the project it was drawn in, and how many of the window's own removals
      // its list had seen: an edit made on it is built against that rule, main.js, 0.31.0)
      return `<div class="table-row" data-rule-row data-i="${i}" data-was="${esc(JSON.stringify(rule))}" data-project="${esc(st.project ? st.project.path : '')}" data-ops="${QA.ruleOps ? QA.ruleOps() : 0}" style="${grid}; align-items: center"><span><select data-rule="reading" data-i="${i}" aria-label="Reading" title="${esc(at >= 0 ? QA.placeText(places[at]) : placed ? QA.placeText(rule) : rn)}">${opts.join('')}</select>${placed ? `<span class="muted rule-place">${esc(at >= 0 ? QA.placeText(places[at]) : QA.placeText(rule))}</span>` : ''}</span>`
        + `<span><select data-rule="channel" data-i="${i}" aria-label="Channel">${optsOf(rn).map((o) => `<option value="${o[0]}"${o[0] === rule.channel ? ' selected' : ''}>${o[1]}</option>`).join('')}</select></span>`
        + `<span>${num('min', 'at least')}</span><span>${num('max', 'at most')}</span><span>${num('margin', 'margin')}</span>`
        + `<span class="num">${badge} <span class="muted">${esc(val)}</span></span><span><button type="button" class="tool" data-act="rule-del" data-i="${i}" title="Remove this limit" aria-label="Remove this limit">×</button></span></div>`;
    }).join('');
    const mine = all.filter((x) => x.meas === page).length;
    let cv = '';
    if (curved) {
      // (the saved curve's outcome only beside the very curve it was graded against: its points, as the run saved them)
      const sameCurve = QA.savedCurveIs(r, curve);
      const cg = v && v.curve && sameCurve ? v.curve : null;
      const notSaved = savedShown && curve && !cg ? '<span class="muted">not in its saved verdict: Regrade against current limits grades it by this curve</span>' : '';
      const how = !curve ? 'none' : esc(curve.name) + ' · ' + curve.points.length + ' points, ' + esc(QA.hzShort(curve.points[0][0])) + ' to ' + esc(QA.hzShort(curve.points[curve.points.length - 1][0]))
        + (cg ? ' · ' + ['L', 'R'].filter((c) => cg.channels[c]).map((c) => { const ch = cg.channels[c], cov = ch.covered;
          // a run that doesn't reach the curve's ends was held to part of it only: the part it covered, and not read in full
          // a channel with no step graded inside the span (every one a dash) has no room to give: not graded
          if (ch.by === null || ch.by === undefined) return c + ' not judged';
          return c + (ch.pass === null && cov && ch.whole === false ? ' covered ' + esc(QA.hzShort(cov.from)) + ' to ' + esc(QA.hzShort(cov.to)) + ' of ' + esc(QA.hzShort(cg.from)) + ' to ' + esc(QA.hzShort(cg.to)) + ',' : '')
            + (ch.by >= 0 ? ' inside by ' + m(ch.by, 2) : ' outside by ' + m(-ch.by, 2)) + ' dB at ' + esc(QA.hzShort(ch.at)); }).join(' · ')
          // a step inside the curve's span with no THD+N figure wasn't graded: said, so a pass isn't read as covering it
          + (cg.ungraded && cg.ungraded.length ? ' · not judged at ' + cg.ungraded.map((h) => esc(QA.hzShort(h))).join(', ') + ': no THD+N result there' : '') : '');
      cv = `<div class="hrow" style="margin-top: 10px; gap: 10px"><b style="font-weight: 600">Limit curve</b>${QA.infoBtn('limit_curve', 'About limit curves')}<span class="num muted">${how}</span>${cg ? (cg.pass === null ? '<span class="muted">not read in full</span>' : `<span class="verdict ${cg.pass ? 'pass' : 'fail'}">${cg.pass ? 'PASS' : 'FAIL'}</span>`) : notSaved}<span class="grow"></span>`
        + `<button type="button" class="tool" data-act="curve-edit" title="The curve as a table of points, to type or change by hand">${curve ? 'Edit points' : 'Make one by hand'}</button><button type="button" class="tool" data-act="curve-import" title="A text file: Hz, lowest, highest on each line">Import</button>${curve ? '<button type="button" class="tool" data-act="curve-remove">Remove</button>' : ''}${QA.cardLine('limitCurve')}</div>`;
      const ed = QA.S.ui.curveEdit && QA.S.ui.curveEdit.page === page ? QA.S.ui.curveEdit : null;
      if (ed) {
        const tvfp = page === 'tvf', g2 = 'grid-template-columns: minmax(90px, 1fr) minmax(90px, 1fr) minmax(90px, 1fr) 34px';
        const cell = (i, k, ph) => `<input type="text" inputmode="decimal" class="num" data-curve="${k}" data-i="${i}" value="${ed.points[i][k] === null || ed.points[i][k] === undefined ? '' : esc(String(ed.points[i][k]))}" placeholder="${ph}" aria-label="${ph}">`;
        const good = QA.curveNow(page);
        cv += `<div class="curve-editor"><div class="hrow"><span class="muted">Name</span><input type="text" data-curve="name" value="${esc(ed.name)}" style="flex: 1; max-width: 280px" aria-label="The curve’s name">`
          + `<span class="grow"></span><span class="muted">± dB</span><input type="text" inputmode="decimal" class="num" data-curve="tol" value="${esc(String(ed.tol))}" style="width: 56px" aria-label="Tolerance for From this run"><button type="button" class="tool" data-act="curve-from-run" ${r && r.results ? '' : 'disabled'} title="Fill the table from this run: this many dB ${tvfp ? 'above' : 'either side of'} it, at the usual frequencies">From this run</button></div>`
          + `<div class="table-scroll" data-name="Limit curve"><div class="table-head" style="${g2}"><span>Hz</span><span>${tvfp ? '(not used)' : 'Lowest, dB'}</span><span>${tvfp ? 'THD+N limit, dB' : 'Highest, dB'}</span><span></span></div>`
          + ed.points.map((p, i) => `<div class="table-row" style="${g2}; align-items: center"><span>${cell(i, 0, 'Hz')}</span><span>${tvfp ? '' : cell(i, 1, 'lowest')}</span><span>${cell(i, 2, 'highest')}</span><span><button type="button" class="tool" data-act="curve-point-del" data-i="${i}" aria-label="Remove this point" title="Remove this point">×</button></span></div>`).join('')
          + `</div><div class="hrow" style="margin-top: 8px"><button type="button" class="tool" data-act="curve-point-add">Add a point</button><span class="muted" style="font-size: 12px">${good ? good.points.length + ' points make a curve, drawn dashed on the graph. There, click to add a point and drag a corner to move it' : 'A curve needs two points or more, each with a frequency and a lowest or a highest. Type them, or click on the graph'}</span><span class="grow"></span><button type="button" class="tool" data-act="curve-cancel">Cancel</button><button type="button" class="tool primary" data-act="curve-save" ${good ? '' : 'disabled'}>Save the curve</button></div></div>`;
      }
    }
    // the page's own limit, typed (its handle on the graph drags the same number). A level sweep's names what the run on
    // show graded (−20 to 0 dBV, the whole sweep when no step lay there, or every step set at the output), as its verdict
    // (Noise & hum's limit grades the noise, or its S/N against the reference: the row says which, as today's setting has it)
    const snrGrade = page === 'noise' && (st.settings.noise || {}).grade === 'S/N against the reference';
    // (a noise limit set as the other quantity than the page grades by, the one a sequence’s step left or the metric
    // switched since: it judges nothing; said as what it was set as, and the box takes a limit of the page’s own metric)
    const setAs = page === 'noise' ? st.noiseLimitAs : null, unfit = !!setAs && setAs.limit !== null && setAs.level === snrGrade;
    // (named for what it judges; the noise limit is "SNR limit" where its metric is the SNR, a floor: the line under it says
    // so, and a level sweep's line says the span it is judged over, as the run on show's verdict names it)
    const ownLabel = { thd: 'THD+N limit', fr: 'Response tolerance (±)', noise: snrGrade ? 'SNR limit' : 'Noise limit', tvf: 'Frequency sweep THD+N limit', tvl: 'Level sweep THD+N limit', wave: 'Overshoot limit', imd: 'IMD limit', xtalk: 'Crosstalk limit', pop: 'Transient peak limit', wf: 'Wow & flutter limit' }[page];
    // (no verdict yet: what the engine will grade, every step where the level is set at the output, else −20 to 0 dBV)
    const ownSpan = page === 'tvl' ? 'Judged on ' + QA.lowerFirst(v && v.metric ? v.metric : (((st.settings.tvl || {}).drive || 'Generator') !== 'Generator' ? 'Worst THD+N, every step' : 'Worst THD+N, −20 to 0 dBV')) + ': at most this.'
      : snrGrade ? QA.fig.signedLevels('SNR re ' + m((st.settings.noise || {}).snrRef || 0, 1) + ' dBV: at least this.')
      // (which way passes, said beside the box: the engine's rule, at most the limit; the response within ± it)
      : page === 'fr' ? 'A run passes while the response stays within ± this of its level at the reference frequency.' : 'A run passes at or below this.';
    const ownUnit = { thd: 'dB', fr: 'dB', noise: snrGrade ? 'dB' : 'dBV', tvf: 'dB', tvl: 'dB', wave: '%', imd: 'dB', xtalk: 'dB', pop: 'V', wf: '%' }[page];
    // the run on show's grade beside this row only where this row's rule graded it (the same quantity, inequality and
    // limit); a grade by another rule is said with its own rule, never beside today's limit as if that had judged it
    const sameRule = !v || v.limit === null || v.limit === undefined || (Math.abs(+v.limit - +st.settings.limits[page]) < 1e-9
      && (page !== 'noise' || (!!v.atLeast === snrGrade && (snrGrade ? Math.abs(((QA.S.results.noise || {}).results || {}).snrRef - ((st.settings.noise || {}).snrRef || 0)) < 0.005 : true))));
    const ownPass0 = !v ? null : v.own !== undefined ? v.own : v.limit !== null && v.limit !== undefined ? v.pass : null;      // with other limits beside it, the verdict keeps this one's answer apart
    const ownPass = sameRule ? ownPass0 : null;
    // (the verdict in the words the page's card gives it, "PASS on L", "PASS, marginal": one wording for both)
    const ownWord = (pass) => { const w = QA.present && QA.present.gradeWord ? QA.present.gradeWord(page) : null; return w && (w === 'FAIL') === !pass ? w : pass ? 'PASS' : 'FAIL'; };
    const otherRule = !sameRule && (ownPass0 === true || ownPass0 === false) ? (((r || {}).present || {}).grade || {}).rule || v.metric : '';
    // (the limit with every digit its field takes, down to 0.0001: 0.04 % never shown as 0.0 %)
    const limDp = (v, dp) => { for (let d = dp; d < 4; d++) if (Math.abs(+v - +(+v).toFixed(d)) < 1e-9) return d; return 4; };
    // where the limit differs from the default its project's kind of device gives it (its Test sequence's figure, or
    // the program's own in Manual mode: the state's limitDefaults, worked out by the app), that default, and Reset
    // to put it back (one step for Undo)
    // (whether it differs is the app's answer, limitDefaults.differs; a limit with no default in its metric has none)
    const ld = st.limitDefaults || null, dv = ld && ld.values ? ld.values[page] : undefined;
    const ownDefault = !ownLabel || dv === undefined || dv === null || !(ld.differs && ld.differs[page]) ? ''
      : `<div class="hrow own-limit-default"><span class="muted" style="font-size: 12px">Default for ${esc(ld.name)}: ${esc(m(dv, limDp(dv, page === 'fr' ? 3 : 1)))} ${ownUnit}</span>`
        + `<button type="button" class="panel-defaults" data-act="panel-defaults" data-keys="limits.${page}" data-title="${esc(ownLabel)}" aria-label="${esc('Reset ' + QA.lowerFirst(ownLabel))}" title="Resets it to the default for ${esc(ld.name)}. Undo brings it back.">Reset</button></div>`;
    const own = !ownLabel ? '' : `<div class="hrow own-limit"><b style="font-weight: 600">This page’s limit</b>${QA.infoBtn('limits', 'About limits')}<span class="muted">${esc(ownLabel)}</span><input class="limit-input num" data-set="limits.${page}" value="${unfit ? '' : esc(m(st.settings.limits[page], limDp(st.settings.limits[page], page === 'fr' ? 3 : 1)))}"${unfit ? ' placeholder="Not set"' : ''} aria-label="${esc(QA.titles[page])} limit"><span class="muted">${ownUnit}</span>`
      + (ownPass === true || ownPass === false ? `<span class="verdict ${ownPass ? 'pass' : 'fail'}">${esc(ownWord(ownPass))}</span>` : '') + `${r && r.results && ['fr', 'tvf', 'tvl', 'pop'].indexOf(page) >= 0 ? '<span class="muted" style="font-size: 12px">or drag its handle on the graph</span>' : ''}</div>`
      + (QA.showWhy() ? `<div class="hrow own-limit-say">${QA.cardLine('ownLimit')}</div>` : '')
      + (ownSpan ? `<div class="hrow own-limit-span"><span class="muted" style="font-size: 12px">${esc(ownSpan)}</span></div>` : '')
      + (unfit ? `<div class="hrow own-limit-unfit"><span class="muted" style="font-size: 12px"><b style="font-weight: 600">${setAs.level ? 'Noise' : 'SNR'} limit ${esc(m(setAs.limit, limDp(setAs.limit, 1)))}\u00a0${setAs.level ? 'dBV' : 'dB'}</b> does not apply here, because this page judges ${setAs.level ? 'SNR' : 'noise level'}. Enter ${setAs.level ? 'an SNR limit' : 'a noise limit'} to judge runs.</span></div>` : '')
      + ownDefault
      + (otherRule ? `<div class="hrow own-limit-other"><span class="muted" style="font-size: 12px">This run was graded by another rule: ${esc(otherRule)}: <span class="verdict ${ownPass0 ? 'pass' : 'fail'}">${ownPass0 ? 'PASS' : 'FAIL'}</span>. ${unfit ? '' : page === 'noise' && !!v.atLeast !== snrGrade ? 'Recalculate grades it by this one: its figures must be worked out again for this metric.' : 'Regrade against current limits grades it by this one.'}</span></div>` : '');
    return own + `<div class="card-head"><h2 class="hd"><b>Limits on other readings</b></h2>${QA.infoBtn('more_limits', 'About limits on other readings')}${mine ? '' : '<span class="muted" style="font-size: 12px">None yet</span>'}<span class="grow"></span><button type="button" class="tool" data-act="rule-add" ${names.length ? '' : 'disabled title="Run the page first: the readings to choose from come from a run"'}>Add a limit</button>${QA.cardLine('moreLimits')}</div>`
      + (mine ? `<div class="table-scroll" data-name="Limits on other readings"><div class="table-head" style="${grid}"><span>Result</span><span>Channels</span><span>At least</span><span>At most</span><span>Margin</span><span>This run</span><span></span></div>${rows}</div>` : '') + cv;
  }

  // Runs side by side: the runs laid over the graph and the run on show, every reading, and what changed.
  function compare(page) {
    const st = QA.S.server, ov = (st.overlays[page] || []).filter((id) => id !== st.current[page]);
    const c = QA.S.compare[page];
    if (!ov.length || !st.current[page] || (QA.S.live && QA.S.live.measurement === page) || !c || !c.t || c.t.runs.length < 2) return '';
    const t = c.t, n = t.runs.length, two = t.delta === 'difference';
    // (a figure kept whole with its unit needs its room: "−0.0140 ppm/s"; the table scrolls in its own box if wider)
    const grid = 'grid-template-columns: minmax(150px, 1.6fr) repeat(' + (2 * n + 2) + ', minmax(112px, 1fr))';
    const said = (x) => (QA.present && QA.present.of(page) ? QA.present.named(page, QA.present.public(x)) : x);   // the page's words
    const head = `<div class="table-head num" style="${grid}"><span>Result</span>`
      + ['L', 'R'].map((ch) => t.runs.map((r) => `<span style="color: var(--trace-${ch.toLowerCase()})" title="${esc(r.id + (r.summary ? ' · ' + said(r.summary) : '') + (r.note ? ' · ' + r.note : ''))}">${ch} · ${esc(r.label)}${r.note ? ' (as measured)' : ''}</span>`).join('')
        + `<span style="color: var(--trace-${ch.toLowerCase()})">${ch} · ${two ? 'change' : 'spread'}</span>`).join('') + '</div>';
    // (a figure never parted from its unit in the narrow columns: QA.keepUnits)
    // (a file's fingerprint may break anywhere: it has no words to keep whole)
    // (a row of typed words, marked where made (row.typed): its cells as typed, never worded)
    const cellT = (x, typed) => (typed ? esc(x || '—') : QA.keepUnits(esc(x ? said(x) : '—')).replace(/sha256:[0-9a-f]{16,}/g, (d) => `<span class="dg">${d}</span>`));
    const cellD = (d) => `<span class="${d ? '' : 'muted'}" style="font-weight: 600">${QA.keepUnits(esc(d || '—'))}</span>`;
    const body = t.rows.filter((r) => r.L.concat(r.R).some((x) => x && x !== '—')).map((r) => `<div class="table-row num" style="${grid}"><span style="white-space: normal">${QA.keepUnits(esc(said(r.shown || r.reading)))}</span>`
      // (each run's own stored words through the page's rules, as every page says them: no clause numbers, no codes)
      + r.L.map((x) => `<span>${cellT(x, r.typed)}</span>`).join('') + cellD(r.deltaL) + r.R.map((x) => `<span>${cellT(x, r.typed)}</span>`).join('') + cellD(r.deltaR) + '</div>').join('');
    return `<div class="card-head"><h2 class="hd"><b>Runs side by side</b></h2>${QA.infoBtn('compare', 'About runs side by side')}<span class="muted num" style="font-size: 12px">${n} runs: ${n > 2 ? n - 1 + ' laid over the graph' : esc(t.runs[0].id) + ' laid over the graph'}, then this run, ${esc(t.runs[n - 1].id)}, ${t && t.analysis === 'measured' ? 'each as it was measured' : 'each recalculated with the page’s current settings'} · ${two ? 'change: ' + esc(t.runs[1].id) + ' minus ' + esc(t.runs[0].id) : 'spread: the highest minus the lowest'}</span><span class="grow"></span><button type="button" class="tool" data-act="compare-save" title="Write this table as a CSV into the project’s reports folder">Save as CSV</button></div>`
      // (what differs between the runs, the server's names: one line under the head, the server's whole words in its hint)
      + ((t.differs || []).length ? `<p class="muted compare-differs" tabindex="0" data-tip="${esc(t.analysisWords || '')}" aria-describedby="${QA.tipId(t.analysisWords || '')}">Differs between the runs: ${esc(t.differs.join(', '))}.</p>` : '')
      + `<div class="table-scroll compare-table" data-name="Runs side by side">${head}${body}</div>`;
  }

  function spurs(page) {
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live || QA.resultsOn(page);
    const res = r && r.results;
    if (!res || !res.channels || !res.channels.L) return '';
    // the generator's noise, file or a signal of several lines: what it played isn't told from spurs, and the card says so
    const notTone = res.toneless ? 'No tone in this signal: its own bins aren’t told from spurs' : res.notOneTone ? 'Not one steady tone: its own lines aren’t told from spurs' : null;
    if (!res.channels.L.spurs) return notTone && res.signal ? `<div class="card-head"><h2 class="hd"><b>Spurs</b></h2>${QA.infoBtn('spurs', 'About spurs')}<span class="muted num" style="font-size: 12px">${esc(notTone)}</span></div>` : '';
    // one row per peak, both channels side by side when they share it (within a few bins); on Noise & hum the mains lines
    // are its own table's (Mains hum, line by line), never listed here again
    const rows = [];
    const lined = page === 'noise';
    ['L', 'R'].forEach((c) => (res.channels[c].spurs || []).forEach((p) => {
      if (lined && /^mains ×/.test(String(p.what || ''))) return;
      let row = rows.find((x) => Math.abs(x.hz - p.hz) <= Math.max(2, p.hz * 0.002));
      if (!row) { row = { hz: p.hz, what: p.what, L: null, R: null }; rows.push(row); }
      row[c] = p;
    }));
    const big = (x) => Math.max(x.L ? x.L.dbv : -999, x.R ? x.R.dbv : -999);
    rows.sort((a, b) => big(b) - big(a));
    const thd = QA.isThd(page) && res.fundamentalHz;
    // one figure a column: each channel's level, against the tone where read so, and how far above the floor round it
    const per = (c) => [[c, c + ' · dBV', (p) => (p ? QA.fig.level(p.dbv, 1) : '—'), 'level']].concat(thd ? [[c + 'c', c + ' · dBc', (p) => (p && p.dbc !== null ? m(p.dbc, 1) : '—'), 'against the tone']] : [])
      .concat([[c + 'a', c + ' · above noise floor, dB', (p) => (p ? '+' + m(p.above, 0) : '—'), 'above the floor round it']]);
    const cols = per('L').concat(per('R'));
    // (the frequency as wide as it needs, never cut; each figure a column of its own beside it)
    const grid = 'grid-template-columns: max-content ' + cols.map(() => 'minmax(max-content, 1fr)').join(' ') + ' minmax(max-content, 1fr)';   // (never narrower than a figure: the box scrolls sideways)
    const colour = (k) => (k[0] === 'L' ? 'color: var(--trace-l)' : 'color: var(--trace-r-text)');
    const shown = QA.sortRows(rows.slice(0, 10), 'spurs', (x, k) => (k === 'hz' ? x.hz : k === 'big' ? big(x) : x[k] ? x[k].dbv : null), 'big', -1);
    const hzCol = QA.hzColumn(shown.map((x) => x.hz));
    const body = shown.map((x) => `<div class="table-row num" style="${grid}"><span>${QA.keepUnits(esc(hzCol(x.hz)))}</span>${cols.map((k) => `<span style="${colour(k[0])}">${esc(k[2](x[k[0][0]]))}</span>`).join('')}<span class="muted">${esc(x.what)}</span></div>`).join('');
    return `<div class="card-head"><h2 class="hd"><b>Spurs</b></h2>${QA.infoBtn('spurs', 'About spurs')}<span class="muted num" style="font-size: 12px">${rows.length ? 'The largest peaks that aren’t ' + (thd ? 'the tone or its harmonics' : 'part of the noise' + (lined ? ' nor a mains line (those are in Mains hum, line by line, under All results)' : '')) + ', well clear of the floor around them' : 'Nothing stands clear of the floor besides ' + (thd ? 'the tone and its harmonics' : 'the noise' + (lined ? ' and the mains lines' : ''))}${rows.length ? QA.atInputsOf(page) : ''}</span></div>`
      + (rows.length ? `<div class="table-scroll" data-name="Spurs"><div class="table-head num" style="${grid}">${QA.sortHead('spurs', [['hz', 'Frequency', '', 'Where the peak stands']].concat(cols.map((k) => [k[0].length === 1 ? k[0] : '', k[1], colour(k[0]), (k[0][0] === 'L' ? 'Left' : 'Right') + ': ' + k[3]])).concat([['', 'Type / parameter', '', 'What the peak is likely to be']]), 'big', -1)}</div>${body}</div>` : '');
  }

  // -- the film strip ----------------------------------------------------------------------------------------------------------
  // The verdict of the run on show of a measurement, as its page grades it now (true, false, or null for none to show):
  // the page's when its results are those of that run and fresh; else the runs list's verdict, graded when the run was
  // kept, while nothing of its analysis (its page's settings, or what analysis takes beside them: changes[m].extras) and
  // none of its limits has moved since; else null (C2).
  QA.shownVerdict = (m) => {
    // (0.44.0) the verdict saved with the run on show, whether Limits are on now or not: the page's when its results are
    // those of that run shown as measured, else the runs list's; never a regrade's or a recalculation's (one rule for
    // a verdict: the run history's card says the same)
    const st = QA.S.server, rid = st.current[m];
    if (!rid) return null;
    const p = QA.S.results[m];
    // (0.52.0, G-b) regraded against today's limits on its page: the page's verdict, so no reader sees two verdicts of one run
    if (QA.resultsFresh && QA.resultsFresh(m) && p.runId === rid && p.analysis === 'as measured') {
      const v = p.verdict;
      return v && v.limitsOn !== false && typeof v.pass === 'boolean' ? v.pass : null;
    }
    const r = (st.runs || []).find((x) => x.id === rid);
    return r && typeof r.verdict === 'boolean' && r.limitsOn !== false ? r.verdict : null;
  };

  // Where the run on show's pass covers some channels only (IMD, Crosstalk: the other's range straddles the limit, not
  // graded): {on: 'L', why}, from the same verdict QA.shownVerdict reads; else null. The navigator says "Pass on L".
  QA.shownPassOn = (m) => {
    if (QA.shownVerdict(m) !== true) return null;
    const st = QA.S.server, rid = st.current[m], p = QA.S.results[m];
    if (QA.resultsFresh && QA.resultsFresh(m) && p.runId === rid && p.analysis === 'as measured') return QA.partlyGraded(p.verdict);
    const r = (st.runs || []).find((x) => x.id === rid);
    return r && r.passOn ? { on: r.passOn, why: 'the other channel not judged' } : null;
  };

  function film(page) {
    const st = QA.S.server;
    const all = QA.S.ui.filmAll;
    const every = QA.runs().filter((r) => all || r.meas === page).slice().reverse();     // newest first, however many the project holds
    const runs = every.slice(0, QA.S.ui.filmShow || 60);
    const shown = st.current;
    const ovs = st.overlays[page] || [];
    const canOverlay = (r) => r.meas === page && shown[page] !== r.id && !(QA.S.live && QA.S.live.measurement === page) && true;
    const S = st.settings;
    const cards = runs.map((r) => {
      const on = shown[r.meas] === r.id;
      // the run on show of this page takes its figure and verdict from the page, as the page shows it now; every other
      // card is as measured, with the analysis and the limits of its time (C2)
      const pr = on && r.meas === page && QA.S.results[page] && QA.S.results[page].runId === r.id ? QA.S.results[page] : null;
      // a page drawn from its presentation says a run's summary in its words: no clause number or code
      // a run's kept words as the window shows them: by the one rule for run words (present.public), every run's card
      // (and never its kept list of checks by word, which names fewer checks than its page's table: its line says them)
      const noPath = (t) => (page === 'dac' ? String(t).replace(/\s*Path checked for [^.]*\.\s*/, ' ').replace(/\s*In this run, [\s\S]*$/, '').trim() : t);
      // (a card of the run shown: the page's names of its stimuli; any other card its own words, never another run's figures)
      const words = (x) => (QA.present && QA.present.of(page) && r.meas === page && pr ? noPath(QA.minus(QA.present.reach(QA.present.codeWords(QA.present.named(page, QA.present.plain(QA.present.public(x))), QA.present.runL1(pr)), pr)))
        // (the check page's words, a run's kept line included; never its old sentence of what the path was checked for,
        // false of a check that read the level and the channels too: its verdicts say what it checked)
        : page === 'dac' && QA.present ? noPath(QA.present.checkPlain(QA.present.reach(QA.keptWords(x), pr))) : QA.present ? QA.present.reach(QA.keptWords(x), pr) : QA.keptWords(x));
      // (the DAC check on show: its verdict line, as its page says it; never the stored sentence of what the path was
      // checked for, which its summary table says check by check)
      // (this run's: each check its summary names in the word its page's checks give it, so the card never says
      // "inconclusive" of a check the page says was not checked; the run's own summary is kept as it was)
      const asPage = (t) => {
        const rows = pr && pr.present && pr.present.checkTable ? pr.present.checkTable.run || [] : [];
        if (!rows.length) return t;
        const m = /^(In this run, )(.*?)(\.?\s*)$/.exec(String(t));
        if (!m) return t;
        const groups = [];
        m[2].split('; ').forEach((g) => { const k = /^(confirmed|failed|inconclusive|not checked|not shown|cannot tell): (.*)$/.exec(g); if (!k) { groups.push([null, [g]]); return; }
          k[2].split(', ').forEach((name0) => { const name = (QA.present.CHECK_NAMES || {})[String(name0).toLowerCase()] || name0;      // (by the page's own name)
            const row = rows.find((x) => x.name === name), w = row && row.labelWord ? row.labelWord : k[1];
            const at = groups.find((x) => x[0] === w); if (at) at[1].push(name); else groups.push([w, [name]]); }); });
        return m[1] + groups.map((x) => (x[0] ? x[0] + ': ' : '') + x[1].join(', ')).join('; ') + m[3];
      };
      // (the run on show: its line made from its cards as the page shows them now, the presentation's headline, never the
      // summary it stored, which stays as it was; the check page's its verdict line; a run with neither its stored line)
      const hl = pr && pr.present && pr.present.headline && pr.present.headline.text;
      // (the run on show: a line a reading, the two first its page shows as cards, each whole, as the page writes them)
      const lines = pr && pr.present && pr.present.headline && Array.isArray(pr.present.headline.parts) && !(pr.present.summary && pr.present.summary.line && pr.present.summary.line.text) && QA.present
        ? QA.present.stripLines(pr.present.headline.parts.map((x) => Object.assign({}, x, { text: QA.fig.signedLevels(QA.minus(x.text)) })), QA.present.cardsOff(page)) : null;
      // (every level in it with its sign, as every level the window writes: QA.fig; what the run stored stays as it was)
      // (every card hidden: the line the run stored, as before this build, never the headline the page no longer shows)
      const hlShown = lines && !lines.length ? '' : hl;
      const summary = QA.fig.signedLevels(words(pr ? ((pr.present && pr.present.summary && pr.present.summary.line && pr.present.summary.line.text) || hlShown || asPage((pr.results && pr.results.summary) || '')) : (r.summary || '')));
      const sumTitle = pr ? 'As the page shows it now' + (summary ? ': ' + summary : '') : 'As measured' + (summary ? ': ' + summary : '');
      const pv = pr ? pr.verdict : null;
      // (the run on show of a page drawn from its presentation: its flags as the page says them, the same words and
      // counts; every other run's as it was kept, an analogue run's included: its kept flags, a level within 1 dB of
      // clipping among them, are what its title line says)
      // (a DAC's Noise & hum, Intermodulation or Readings over time, and the pages only a DAC plays: the page's
      // flags, as such a run keeps them now)
      const line = page === 'dac' && pr && pr.present && pr.present.summary ? pr.present.summary.line || {} : null;
      // (the check on show: its mark as its verdict line stands, a failure or a reservation, in that line's words)
      const pf = line ? (line.level === 'bad' || line.level === 'warn' ? [{ level: line.level, text: line.text }] : [])
        : pr && pr.present && pr.present.flags && pr.present.source === 'dac' && ['noise', 'imd', 'trend', 'nmod', 'oob', 'lowlevel', 'jtest', 'impulse'].indexOf(page) >= 0 ? pr.present.flags.map((x) => ({ level: x.level, text: x.text })) : null;
      // (a check on show that kept no results: no mark of a result it does not show)
      // (E, 0.39.0) the caveats badge's hover: a count and where to look, never the caveats themselves in a hover
      const cavSaid = (r) => { const n = fl(r).length; return n + (n === 1 ? ' caveat' : ' caveats') + ': show this run, then Show checks lists ' + (n === 1 ? 'it' : 'them') + '.'; };
      const fl = (x) => (x === r && pr && pr.noResults && page === 'dac' ? [] : x === r && pf ? pf : x.flags || []);
      // (every card's verdict is the one saved with its run (0.44.0): the run on show's as its page shows it as measured,
      // never a regrade against today's limits nor a recalculation)
      // (0.52.0, G-b) the run on show regraded on its page: its card says the page's verdict, and says so
      const prSaved = !!(pr && pr.analysis === 'as measured');
      const verdict = prSaved ? (pv && pv.limitsOn !== false && typeof pv.pass === 'boolean' ? pv.pass : null)
        : (typeof r.verdict === 'boolean' && r.limitsOn !== false ? r.verdict : null);      // (on where an older record does not say)
      // a pass on some channels only (IMD, Crosstalk): said, the why in its title where the page's verdict is to hand
      const part = verdict !== true ? null : prSaved ? QA.partlyGraded(pv) : r.passOn ? { on: r.passOn, why: 'the other channel not judged' } : null;
      const vTitle = (prSaved && pr.gradedNow ? 'Graded against today’s limits' : 'As measured, against the limits then') + (part ? ' · ' + part.why : '');
      const ovOn = ovs.indexOf(r.id) >= 0;
      const k = ovs.indexOf(r.id);
      const noteOn = QA.S.ui.noteEdit && QA.S.ui.noteEdit.id === r.id;
      const note = noteOn ? `<div class="fnote-edit"><input type="text" id="nameInput" class="fname-input" maxlength="60" value="${esc(QA.S.ui.noteEdit.name || '')}" placeholder="A name for this run (optional)" aria-label="Name of ${esc(r.id)}" autocomplete="off" spellcheck="false"><textarea id="noteInput" rows="3" maxlength="2000" placeholder="What you changed, what you heard, why it matters" aria-label="Note on ${esc(r.id)}">\n${esc(QA.S.ui.noteEdit.text)}</textarea><div class="fbtns"><span class="grow"></span><button type="button" class="fbtn" data-act="note-cancel">Cancel</button><button type="button" class="fbtn on" data-act="note-save" data-id="${esc(r.id)}">Save</button></div></div>`
        : r.note ? `<small class="fnote" title="${esc(r.note)}">${esc(r.note)}</small>` : '';
      // the card keeps its width: a line too long for it ends in an ellipsis, its whole text in its title
      // (this run, saved by an earlier version: said, as its page's run line says it)
      const older = pr && pr.present && QA.olderVersion(pr.present.appVersion) ? ' · saved by ' + pr.present.appVersion : '';
      const idLine = r.id + ' · ' + day(r.created) + ' ' + time(r.created) + (r.live ? ' · continuous' : '') + (r.sequence ? ' · batch' : '') + older;
      // (nothing named on the Project page: on a converter project the DAC played it, never a loopback)
      const dutLine = [r.dut === 'device' ? (r.device || 'device') : r.dut === 'jig' ? (r.device || 'part') + ' · jig' : QA.runDac(r, pr) === true ? 'the DAC' : QA.runDac(r, pr) === false ? 'loopback' : '',
        r.meas === 'imp' ? String(r.wiring || '').replace(/, (stereo|left only|right only)$/, '') : (r.wiring || '')].filter(Boolean).join(' · ');
      const of = r.id + (r.name ? ' ' + r.name : '');
      return `<div class="fcard${on && r.meas === page ? ' on' : ''}" role="listitem"${ovOn ? ` style="border-color: var(--ov${(k % 4) + 1})"` : ''}><button type="button" class="fopen" data-act="film-open" data-id="${esc(r.id)}"${on && r.meas === page ? ' aria-current="true"' : ''} title="${esc((on ? 'Shown' : 'Show this run') + (page === 'dac' && summary ? '\n' + sumTitle : ''))}"><b>${esc(QA.titles[r.meas])}</b>${r.name ? `<small class="fname" title="${esc(r.name)}">${esc(r.name)}</small>` : ''}<small class="num" title="${esc(idLine)}">${esc(idLine)}</small>${r.importedFrom ? `<small class="num" title="${esc('Imported: ' + r.importedFrom.id + ' of ' + r.importedFrom.project)}">from ${esc(r.importedFrom.project)}</small>` : ''}<small class="num" title="${esc(dutLine)}">${esc(dutLine)}</small>${lines && lines.length ? lines.map((l) => `<small class="num fline" style="color: var(--text-2)" title="${esc('As the page shows it now: ' + l.title)}">${QA.keepUnits(esc(l.text))}</small>`).join('') : `<small class="num fsum" style="color: var(--text-2)" title="${esc(sumTitle)}">${QA.keepUnits(esc(summary))}</small>`}</button>${note}`
        + `<div class="fbtns">${verdict === true ? `<span class="fv pass" title="${esc(vTitle)}">PASS${part ? ' on ' + part.on : ''}</span>` : verdict === false ? `<span class="fv fail" title="${esc(vTitle)}">FAIL</span>` : ''}${(fl(r)).length ? `<span class="fv suspect${fl(r).some((f) => f.level === 'bad') ? ' bad' : ''}"${page === 'dac' || ['fr', 'zout', 'imp', 'cmrr'].indexOf(page) >= 0 ? ` tabindex="0" aria-describedby="${QA.tipId(cavSaid(r))}"` : ''} title="${esc(cavSaid(r))}">${fl(r).some((f) => f.level === 'bad') ? '✗ check failed' : '! with caveats'}</span>` : ''}<span class="grow"></span>`
        + (r.meas === page ? (on ? '<span class="fbtn on" title="This run is on the graph">Shown</span>' : `<button type="button" class="fbtn${ovOn ? ' on' : ''}" data-act="film-overlay" data-id="${esc(r.id)}" aria-label="${esc('Overlay, ' + of)}" aria-pressed="${!!ovOn}" ${canOverlay(r) ? '' : 'disabled'} title="${canOverlay(r) ? (ovOn ? 'Take it off the graph' : 'Draw it on the graph to compare') : 'Overlays show on the spectrum, the response and the sweeps'}">${ovOn ? 'Overlaid' : 'Overlay'}</button>`) : '')
        + `<button type="button" class="fbtn" data-act="note-edit" data-id="${esc(r.id)}" title="${r.note || r.name ? 'Change its name or its note' : 'Name this run, or write a note on it'}" aria-label="${esc((r.note || r.name ? 'Change its name or its note' : 'Name this run, or write a note on it') + ': ' + of)}">✎</button>`
        + `<button type="button" class="fbtn" data-act="film-delete" data-id="${esc(r.id)}" title="Move it to the trash (it can come back)" aria-label="${esc('Move it to the trash: ' + of)}">✕</button></div></div>`;
    });
    // the trash: runs deleted, with Restore; emptying it is for good, so it asks twice
    const trash = st.trash || [];
    const tOpen = QA.S.ui.trashOpen && trash.length;
    const tCards = tOpen ? trash.slice().reverse().map((r) => `<div class="fcard trashed"><div class="fopen"><b>${esc(QA.titles[r.meas] || r.meas)}</b><small class="num">${esc(r.id)} · ${esc(day(r.created) + ' ' + time(r.created))}</small><small class="num" style="color: var(--text-2)" title="${esc(QA.keptWords(r.summary || ''))}">${esc(QA.keptWords(r.summary || ''))}</small><small class="num">deleted ${esc(day(r.deletedAt) + ' ' + time(r.deletedAt))}</small></div><div class="fbtns"><span class="grow"></span><button type="button" class="fbtn on" data-act="trash-restore" data-id="${esc(r.id)}" aria-label="${esc('Restore, ' + r.id)}">Restore</button></div></div>`) : [];
    const emptyAsk = QA.S.ui.emptyAsk;
    return badge(7, 'top: -8px; left: -8px')
      + `<div class="film-head"><h2 class="hd"><b style="font-weight: 600">Run history</b></h2>${QA.infoBtn('film', 'About the run history')}<span class="muted num" style="font-size: 12px">${every.length} run${every.length === 1 ? '' : 's'}${all ? ' in this project' : ' of ' + esc(QA.titles[page])}${every.length > runs.length ? ', the newest ' + runs.length + ' shown' : ''}</span><span class="grow"></span>${trash.length ? `<button type="button" class="toggle${tOpen ? ' on' : ''}" data-act="trash-toggle" aria-pressed="${!!tOpen}" title="Runs you deleted: they can come back">Trash (${trash.length})</button>` : ''}<button type="button" class="toggle${all ? ' on' : ''}" data-act="film-all" aria-pressed="${!!all}" title="List every measurement’s runs here, not only this page’s">All measurements</button></div>`
      + `<div class="film-row"${cards.length ? ' role="list" aria-label="Run history"' : ''}>${cards.length ? cards.join('') : '<span class="muted" style="font-size: 12px">Runs appear here as you make them, and stay with the project.</span>'}${every.length > runs.length ? `<div class="film-more" role="listitem"><button type="button" class="tool" data-act="film-more" title="Show the ${Math.min(60, every.length - runs.length)} runs before these">Earlier runs (${every.length - runs.length})</button></div>` : ''}</div>`
      + (tOpen ? `<div class="film-head" style="margin-top: 12px"><b style="font-weight: 600">Trash</b><span class="muted" style="font-size: 12px">${trash.length} run${trash.length === 1 ? '' : 's'}: restore one to put it back with the others</span><span class="grow"></span><button type="button" class="toggle" data-act="trash-empty" style="${emptyAsk ? 'color: var(--danger); border-color: var(--danger)' : ''}" title="Delete these for good">${emptyAsk ? 'Delete ' + trash.length + ' for good?' : 'Empty the trash'}</button></div><div class="film-row">${tCards.join('')}</div>` : '');
  }

  // -- page extras: calibration and the API on Analyzer; the event log on Session ---------------------------------------------------
  // -- the DAC page: its run is drawn from its presentation (present.js); with none on show, the DAC as set now --------------
  // The device held now: since when, and whether for this program alone as its read-back says; with no read-back, what is
  // known is that it was opened for this program alone, as the program always asks
  QA.dacHeldWords = (sd) => {
    if (!sd || !sd.open) return 'Closed';
    const rb = sd.readback, sole = rb && typeof rb.soleUse === 'boolean' ? rb.soleUse : null;
    return 'Open' + (sd.heldSince ? ' since ' + QA.timeOfDay(sd.heldSince) : '') + (sole === true ? ', for this program alone' : sole === false ? ', not exclusively'
      : ', opened for this program alone; no readback to confirm it');
  };
  function extra(page) {
    const st = QA.S.server;
    if (page === 'analyzer') {
      const parts = [];
      const cal = QA.S.cal;
      if (st.analyzer.connected && cal) {
        const rows = cal.inputs.map((r) => ['In ' + (r.rangeDbv ? '+' + r.rangeDbv : '0') + ' dBV', sg(r.L, 3) + ' / ' + sg(r.R, 3)])
          .concat(cal.outputs.map((r) => ['Out ' + sg(r.rangeDbv, 0) + ' dBV', sg(r.L, 3) + ' / ' + sg(r.R, 3)]));
        parts.push(`<section class="card"><div class="card-head"><h2 class="hd"><b>Calibration, read from the analyzer</b></h2><span class="muted" style="font-size: 12px">In dB, left / right</span>${QA.infoBtn('cal', 'About the calibration')}${QA.cardLine('calibration')}</div><div class="kv num kv-cal">${rows.map((r) => `<div><span class="muted2">${esc(r[0])}</span><span class="nw">${esc(r[1])}</span></div>`).join('')}</div></section>`);
      }
      // Scripts and the API: one section, among the panels above (its address, the projects folder, the version)
      return parts.join('');
    }
    // (the DAC check page: its run on show is its presentation, the DAC as it played beside what is set now; with no run
    // on show, the DAC as set now)
    if (page === 'dac') return (QA.S.server.current || {}).dac ? '' : QA.present.dacSetNow();
    if (page === 'session') {
      const log = (QA.S.log || []).slice(-40).reverse();
      // the log's words as kept (the interface reads them), with the hookup's state in the pill's own word; an entry
      // in a line, the rest behind More, except one that says something failed or was refused, given whole
      const logLine = (e) => {
        // the log's words as kept: a run's line (the program's own sentence) in the page's words, the hookup's state in
        // the pill's word; nothing else changed (names, notes and answers as they were typed)
        // (and the capture rate's line as earlier versions wrote it, with a section number)
        // (since 0.38.0 every program-made sentence a log stored before it in today's words, "saved" for "kept"; a Continue's
        // answer after "Noted: " as it was typed)
        const raw = String(e.text || ''), cut = /^Continued by /.test(raw) ? raw.indexOf(' Noted: ') : -1;
        const t0 = cut >= 0 ? QA.present.savedLog(raw.slice(0, cut)) + raw.slice(cut) : QA.present.savedLog(raw), t = e.kind === 'run' ? QA.minus(QA.present.plainBare(QA.present.public(QA.termWords(t0)))) : e.kind === 'hookup' ? t0.replace(/^Hookup (?:confirmation )?withdrawn\b/, 'Hookup confirmation cleared')
          : e.kind === 'analyzer' ? t0.replace(/ \(the DAC['’]s capture rate, \d+(?:\.\d+)*\)\.$/, ' (the capture rate a DAC run needs).') : t0;
        return e.kind === 'error' || /\b(fail|refus|could ?n[o’']t|stopp|clipp)/i.test(t) ? esc(t) : QA.oneLine('log:' + (QA.S.server.project || {}).path + ':' + e.at + ':' + t.slice(0, 24), t, 90);
      };
      return `<section class="card"><div class="card-head"><h2 class="hd"><b>What happened</b></h2>${QA.cardLine('log')}</div><div class="table-scroll" data-name="What happened" data-list>${log.length ? log.map((e, i) => `<div class="table-row num" style="grid-template-columns: 70px 90px minmax(0, 1fr)"><span class="muted">${esc(time(e.at))}</span><span class="muted2">${esc(QA.present.logKind(e.kind))}</span><span style="color: ${e.kind === 'error' ? 'var(--danger)' : 'var(--text)'}">${logLine(e, i)}</span></div>`).join('') : '<div class="table-row muted">Nothing yet.</div>'}</div></section>`;
    }
    return '';
  }

  // -- the footer -----------------------------------------------------------------------------------------------------------------
  function foot() {
    const st = QA.S.server, a = st.analyzer;
    const r = (v) => (v === null || v === undefined ? '—' : (v > 0 ? '+' : '') + String(v).replace('-', '−'));      // the minus sign the figures use
    // the analyzer's own supply, as it reports it: a sagging USB port shows here first (the QA403 wants 4.75 V or more)
    const tm = a.connected && a.telemetry;
    const low = tm && tm.usbVolts < 4.6;
    const usb = tm ? `<span class="num" id="footUsb" style="${low ? 'color: var(--warn)' : ''}" title="The analyzer’s USB supply, current and temperature, as it reports them${a.demo ? ' (simulated)' : ''}${low ? '. The supply is low: try another port or a powered hub' : ''}">USB ${tm.usbVolts.toFixed(2)} V · ${Math.round(tm.usbMilliamps)} mA · ${tm.temperatureC.toFixed(1)} °C</span>` : '';
    // (a DAC source: the rate its runs capture at said beside the analyzer's own, A4)
    const S0 = QA.settings() || {};
    const dacAt = S0.dac && QA.isDigital(S0) && +S0.dac.capture && +S0.dac.capture !== +a.rate ? ' (' + (+S0.dac.capture / 1000) + ' kHz for DAC runs)' : '';
    // the two relay settings, named as what they are: the input range (the inputs' full scale) and, while the outputs play,
    // the output range (their full scale); silent, the bar says so where the output range stands, never a figure beside "Generator off"
    // the two range settings, always, named as what they are (relay settings, not levels; whether the generator plays is
    // the top bar's pill alone); one run of text, so that the separators keep their spacing
    const ranges = 'input range ' + r(a.inputRange) + ' dBV · output range ' + r(a.outputRange) + ' dBV';
    const rangesTip = 'The ranges set now; a run sets those its page states';
    return `<span class="st"><span class="dot ${a.connected ? (a.demo ? 'warn' : 'ok') : 'bad'}"></span>${a.connected ? `<span title="${rangesTip}">` + (a.demo ? 'Demo' : 'QA403') + ' · ' + a.rate / 1000 + ' kHz' + dacAt + ' · ' + ranges + '</span>' : 'Not connected'}</span>` + usb
      + (st.project ? `<span>Project: ${esc(st.project.name)} · ${st.project.runs} run${st.project.runs === 1 ? '' : 's'}</span>` : '<span>No project open</span>') + `<span class="grow"></span><span class="muted" title="${esc(location.origin + ' · ' + QA.tname + ' ' + st.app.version)}">API ${esc(location.host)} · ${esc(st.app.version)}${st.app.build ? ' · ' + esc(st.app.build) : ''}</span>`;
  }

  // -- the hookup sheet -------------------------------------------------------------------------------------------------------------
  // -- the report builder: which runs, which sections, colour or black and white ------------------------------------------------------
  const RS_SECTIONS = [['cover', 'Cover: the project, the device and the analyzer'], ['summary', 'Summary of the runs and their verdicts'],
    ['grades', 'Against the limits', 'each run’s verdict and margin'], ['contents', 'Contents page'],
    ['graph', 'Each run’s graph'], ['harmonics', 'Each run’s harmonics: a chart and a table'], ['readings', 'Each run’s results'], ['checks', 'Each run’s checks'], ['settings', 'Each run’s settings and wiring'],
    ['notes', 'Each run’s note, and the notes on its graph'], ['combined', 'Combined chart for each measurement'], ['log', 'Project log'],
    ['record', 'The full record', 'every result, and the evidence for each confirmed check']];
  // A recipe's step run, which it is: " · Iteration check, round 2 at 0.3 V, step 1" ('' for a run of its own)
  const recipeOfRun = (r) => {
    const x = r && r.recipe;
    if (!x || typeof x !== 'object') return '';
    const rec = QA.recipeOf(x.id), round = x.pass !== null && x.pass !== undefined ? 'round ' + (x.pass + 1) : '';
    return ' · ' + ((rec && rec.name) || x.run || 'a sequence') + (round || x.level ? ', ' + [round, x.level ? 'at ' + x.level : ''].filter(Boolean).join(' ') : '') + (x.step !== undefined && x.step !== null ? ', step ' + (x.step + 1) : '');
  };
  function reportSheet() {
    const rs = QA.S.ui.report, st = QA.S.server, runs = QA.runs();
    const shown = QA.MEAS.filter((m) => st.current[m]).length;
    const latest = QA.MEAS.filter((m) => runs.some((r) => r.meas === m)).length;
    const picked = Object.keys(rs.pick).filter((k) => rs.pick[k]).length;
    const n = { shown, latest, all: st.project ? st.project.runs : runs.length, pick: picked, recipeRun: rs.nRun || 0, series: rs.nSeries || 0 }[rs.scope];
    // one row: its name, its choices (segmented buttons, or a pulldown from five: QA.choice), and what the choice made means
    const row = (k, name, options, fact) => {
      const list = options.map(([v, label]) => ({ v, label })), c = QA.choice({ value: rs[k], name, ck: 'report.' + k, options: list, said: ` aria-describedby="rsSays-${k}"`, attrs: QA.isPulldown(list) ? `data-rs-choice="${k}"` : `data-act="rs-set" data-k="${k}"` });
      return `<div class="row" data-fit="${c.fit}"><div class="row-label"><span>${esc(name)}</span></div>${c.html}<div class="hint fact" id="rsSays-${k}">${esc(fact)}</div></div>`;
    };
    const stated = (name, fact) => `<div class="row" data-fit="1"><div class="row-label"><span>${esc(name)}</span></div><div class="text">${esc(fact)}</div></div>`;
    const pick = rs.scope === 'pick' ? `<div class="rs-pick">${runs.slice().reverse().map((r) => `<label class="check"><input type="checkbox" data-act="rs-pick" data-id="${esc(r.id)}" ${rs.pick[r.id] ? 'checked' : ''}><span class="num">${esc(r.id)} · ${esc(QA.titles[r.meas] || r.meas)} · ${esc((r.created || '').slice(5, 16).replace('T', ' '))}${esc(recipeOfRun(r))} · ${esc(r.summary || '')}</span></label>`).join('')}</div>` : '';
    // (a sequence run by its sequence's name, never its id alone)
    const rrName = rs.recipeRun ? (((st.recipeRuns || []).find((x) => x.id === rs.recipeRun)) || {}).name || '' : '';
    const pdf = rs.format !== 'csv', anySec = RS_SECTIONS.some((s) => rs.sections[s[0]]);
    const ok = n > 0 && (!pdf || anySec);
    const seq = rs.scope === 'recipeRun' || rs.scope === 'series';
    const scopes = [].concat(rs.recipeRun ? [['recipeRun', rs.series ? 'This round, ' + rs.recipeRun : 'This sequence run' + (rrName ? ': ' + rrName : ', ' + rs.recipeRun)]] : [], rs.series ? [['series', 'Whole series: ' + rs.rounds + ' round' + (rs.rounds === 1 ? '' : 's')]] : [],
      [['shown', 'Shown'], ['latest', 'Newest'], ['all', 'All'], ['pick', 'Selected']]);
    const scopeSays = { recipeRun: 'The run of each step.', series: 'The runs of every round.', shown: 'The run that each page shows.', latest: 'The newest run of each measurement.', all: 'Every run in the project.', pick: 'The runs ticked in the list.' }[rs.scope];
    return `<div class="dialog wide report-dialog" role="dialog" aria-modal="true" aria-label="Make a report"><h2>Make a report${QA.infoBtn('report_builder', 'About reports')}</h2><div class="rs-card">`
      + `<div class="row" data-fit="1"><div class="row-label"><label for="rsTitle">Title</label></div><div class="field"><input type="text" id="rsTitle" data-rs-title="1" value="${esc(rs.title)}" placeholder="QA403 measurement report" maxlength="120" autocomplete="off"></div></div>`
      + row('scope', 'Runs', scopes, scopeSays) + pick
      + row('format', 'Files', [['pdf', 'PDF'], ['both', 'PDF and CSV'], ['csv', 'CSV']], { pdf: 'One PDF file.', both: 'One PDF file, and a CSV file for each run.', csv: 'A CSV file for each run.' }[rs.format])
      + (seq ? stated('Figures and verdicts', 'Each step’s results and verdict, as they were saved.') : row('analysis', 'Figures and verdicts', [['now', 'As shown'], ['measured', 'As measured']], rs.analysis === 'measured' ? 'Each run’s figures and saved verdict, with the settings it was measured with.' : 'The figures and the verdict that each run’s page shows, after any recalculation or Regrade against current limits.'))
      + row('views', 'Graphs', [['shown', 'One view'], ['all', 'Every view']], rs.views === 'all' ? 'Every view of each run, two to a page.' : seq || rs.analysis === 'measured' ? 'The view that each run was measured with.' : 'The view that each run’s page shows.')
      + row('tones', 'Graphs of a run with several tones', [['default', 'Default tone'], ['shown', 'Tone on screen'], ['every', 'Every tone']], 'For a DAC’s Level & distortion run. ' + { default: 'A graph of the default tone, and a table of the others.', shown: 'A graph of the tone that the page shows.', every: 'A graph of each tone.' }[rs.tones || 'default'])
      + row('theme', 'Look', [['light', 'Colour'], ['bw', 'Black and white']], rs.theme === 'bw' ? 'For print. The right channel is dashed.' : 'Each channel in its own colour.')
      + `</div><h3>In the PDF</h3><div class="rs-grid">${RS_SECTIONS.map((s) => `<label class="check"><input type="checkbox" data-act="rs-sec" data-k="${s[0]}" ${rs.sections[s[0]] ? 'checked' : ''} ${pdf ? '' : 'disabled'}><span>${esc(s[1])}${s[2] ? ` <span class="muted">· ${esc(s[2])}</span>` : ''}</span></label>`).join('')}</div>`
      + `<div class="dialog-buttons"><span class="grow" style="font-size: 12px; color: var(${ok ? '--text-3' : '--warn'})">${ok ? n + ' run' + (n === 1 ? '' : 's') + ' · saved in the project’s reports folder' : n <= 0 ? 'No run to put in it: choose which runs above' + (rs.scope === 'pick' ? ' (none is ticked)' : '') + '.' : 'Nothing to put in the PDF: tick at least one part under In the PDF.'}</span><button type="button" class="plain" data-act="rs-cancel">Cancel</button><button type="button" class="primary" data-act="rs-make" ${ok ? '' : 'disabled'} title="${ok ? 'Make the report as chosen' : 'See the line at the left for what is missing'}">Make the report</button></div></div>`;
  }

  // Every project the app knows, the one opened last first, each with a tick: one ticked opens, one or more go to the
  // Trash (asked once more, in place), and Import brings one in from elsewhere (main.js, projects-...)
  QA.projectsKnown = () => (QA.S.projects || {}).known || [];
  // (a tick is for the project it was given to, by its identity: another one at the same place has none)
  QA.projectsTicked = () => { const x = QA.S.ui.projects, now = (QA.S.server.project || {}).path; return x ? QA.projectsKnown().filter((p) => x.pick[p.path] === (p.who || true) && p.path !== now) : []; };
  function projectsSheet() {
    const x = QA.S.ui.projects, st = QA.S.server, now = (st.project || {}).path, list = QA.projectsKnown(), ticked = QA.projectsTicked(), n = ticked.length;
    const when = (s) => (s ? QA.fmtDay(s, true) + ' ' + String(s).slice(11, 16) : '—'), home = String((QA.S.projects || {}).folder || '') + '/';
    const row = (p, i) => {
      const open = p.path === now, away = p.path.indexOf(home) !== 0;
      const more = (p.error ? `<small class="bad">${esc(p.error)}</small>` : '') + (away ? '<small>in another folder</small>' : '');
      return `<div class="prow"><label title="${esc(p.path)}"><input type="checkbox" data-act="projects-pick" data-path="${esc(p.path)}" aria-describedby="prow${i}"${ticked.indexOf(p) >= 0 ? ' checked' : ''}${open || x.busy ? ' disabled' : ''}><span>${esc(p.name)}</span></label>`
        + `<span class="num pwhen" id="prow${i}">${open ? 'open now' : when(p.opened)}</span>${more ? `<div class="pmore">${more}</div>` : ''}</div>`;
    };
    const k = x.arm ? x.arm.list.length : 0, many = k + ' project' + (k === 1 ? '' : 's') + ' and ' + (k === 1 ? 'its' : 'their') + ' runs';
    const failed = (x.lost || []).map((name) => name + ' cannot be deleted here because its project file cannot be read. Delete its folder in the Finder.')
      .concat((x.failed || []).map((f) => f.name + ' was not deleted because ' + f.say + '.')).map((t) => `<p>${esc(t)}</p>`).join('');
    return `<div class="dialog wide projects-dialog" role="dialog" aria-modal="true" aria-label="Browse / Open Recent Project"><h2>Browse / Open Recent Project</h2>`
      + `<p>To open a project, tick it and click Open. To delete projects, tick them and click Delete. Deleted projects are moved to the Trash with their runs. To open a project from another folder or a .zip file, click Import.</p>`
      + `<div class="phead" aria-hidden="true"><span>Project</span><span>Last opened</span></div>`
      + `<div class="plist" role="group" aria-label="Projects">${!QA.S.projects ? '<p class="pnone">Loading the list.</p>' : list.length ? list.map(row).join('') : '<p class="pnone">There are no projects yet.</p>'}</div>`
      + (failed ? `<div class="pfailed" role="alert">${failed}</div>` : '')
      + `<div class="dialog-buttons"><button type="button" class="plain" data-act="projects-import"${x.busy ? ' disabled' : ''}>Import</button><span class="grow"></span>`
      + `<button type="button" class="plain${x.arm ? ' danger' : ''}" data-act="projects-delete"${n && !x.busy ? '' : ' disabled'}>${x.arm ? 'Click again to delete ' + many : 'Delete'}</button>`
      + `<button type="button" class="plain" data-act="projects-cancel">Cancel</button><button type="button" class="primary" data-act="projects-open"${n === 1 && !x.busy ? '' : ' disabled'}>Open</button></div></div>`;
  }

  // All project settings imported: what is now in force that decides what plays and how it is read, by the names of the
  // controls themselves (the wiring, what stands before the outputs' device and the inputs, each page whose level is set at
  // the device's output). Read from the settings in force, so it is never of a file
  QA.importedRows = () => {
    const s = QA.settings(), G = QA.S.schema.groups, name = (g, k) => G[g][k].label, dB = (v) => m(+v, +v % 1 ? 1 : 0) + ' dB';
    const mode = s.path.mode, path = [[name('path', 'mode'), mode]], dac = QA.isDigital(s);
    if (dac) path.push([name('dac', 'output'), s.dac.output]);
    if (mode === 'Mixed') path.push(...(dac ? [] : [[name('path', 'out'), s.path.out]]), [name('path', 'in'), s.path.in]);
    path.push([name('path', 'pad'), dB(s.path.pad)], [name('path', 'extL'), dB(s.path.extL)], [name('path', 'extR'), dB(s.path.extR)]);
    const levels = QA.MEAS.filter((g) => s[g] && s[g].drive && s[g].drive !== 'Generator' && !QA.dacRun(g, s)).map((g) => {
      const d = QA.drive(g), by = QA.termChoice(g, 'drive', s[g].drive);
      if (g === 'wave') return [QA.titles[g], by + ', ' + s.wave.outVpp + ' Vpp'];
      if (!d) return null;                                            // (Level & distortion that only listens: no level)
      // (as its field has it: the figure entered, not rounded)
      return [QA.titles[g], by + ', ' + (d.lo !== d.hi ? +d.lo + ' to ' : '') + +d.hi + ' ' + d.unit + (d.unit === 'V' ? ' RMS' : d.R > 0 ? ' into ' + d.R + ' Ω' : '') + (d.err ? '. ' + d.err : '')];
    }).filter(Boolean);
    return { path, levels };
  };
  function importedSheet() {
    const r = QA.S.ui.imported, x = QA.importedRows(), n = r.changed, k = r.ignored.length;
    // (the curves and limits saved beside the settings, by their names: "The weighting curve and the correction curve changed.")
    const the = r.also.map((w) => 'the ' + w), also = the.length ? 'T' + (the.slice(0, -1).join(', ') + (the.length > 1 ? ' and ' : '') + the[the.length - 1]).slice(1) + ' changed.' : '';
    const list = (rows) => `<dl class="irows">${rows.map((a) => `<div><dt>${esc(a[0])}</dt><dd>${QA.keepUnits(esc(a[1]))}</dd></div>`).join('')}</dl>`;
    return `<div class="dialog imported-dialog" role="dialog" aria-modal="true" aria-label="Project settings imported"><h2>Project settings imported</h2>`
      + `<p>${esc([n ? n + ' setting' + (n === 1 ? '' : 's') + ' changed.' : also ? '' : 'No setting changed.', also].filter(Boolean).join(' '))} You must confirm the hookup again before anything plays.</p>`
      + `<h3>Signal path now</h3>${list(x.path)}`
      + (x.levels.length ? `<h3>Pages with the level set at the device’s output</h3>${list(x.levels)}` : '')
      + (k ? `<h3>Left out</h3><ul class="ileft">${r.ignored.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : '')
      + `<div class="dialog-buttons"><span class="grow"></span><button type="button" class="primary" data-act="imported-close">Close</button></div></div>`;
  }

  // Runs out to a file, or in from one: tick which
  function xferSheet() {
    const x = QA.S.ui.xfer, out = x.mode === 'export';
    const list = out ? QA.runs().slice().reverse() : x.list || [];
    const n = list.filter((r) => x.pick[r.id]).length;
    const rows = list.map((r) => `<label class="check"><input type="checkbox" data-act="xfer-pick" data-id="${esc(r.id)}" ${x.pick[r.id] ? 'checked' : ''}><span class="num">${esc(r.id)}${r.name ? ' “' + esc(r.name) + '”' : ''} · ${esc(QA.titles[r.meas] || r.meas)} · ${esc(QA.fmtDay(r.created, true) + ' ' + String(r.created || '').slice(11, 16))} · ${esc(r.summary || '')}</span></label>`).join('');
    return `<div class="dialog wide xfer-dialog" role="dialog" aria-modal="true" aria-label="${out ? 'Export runs' : 'Import runs'}"><h2>${out ? 'Export runs' : 'Import runs from ' + esc(x.from || 'a file')}</h2>`
      + `<p class="muted" style="margin: 0 0 8px; font-size: 12.5px">${out ? 'The runs that you tick are exported to one file, with their recordings. Another project can import that file.' : 'The runs that you tick are copied into this project, and each copy gets the next number. The original runs are not changed.'}</p>`
      + `<div class="rs-pick" style="max-height: 320px">${rows || '<span class="muted">There are no runs.</span>'}</div>`
      + `<div style="display: flex; gap: 8px"><button type="button" class="small-btn" data-act="xfer-all" data-v="1">Tick all</button><button type="button" class="small-btn" data-act="xfer-all" data-v="0">Untick all</button></div>`
      + `<div class="dialog-buttons"><span class="muted grow" style="font-size: 12px">${n} of ${list.length} run${list.length === 1 ? '' : 's'}</span><button type="button" class="plain" data-act="xfer-cancel">Cancel</button><button type="button" class="primary" data-act="xfer-go" ${n ? '' : 'disabled'}>${out ? 'Export' : 'Import ' + n + ' run' + (n === 1 ? '' : 's')}</button></div></div>`;
  }
  // The hookup, drawn from the app's own description of it (hookup.drawing, app/hookupdraw.py: made from the parts the
  // hookup's key and checks are made from, so nothing is drawn that the confirmation does not name). One drawing for the
  // hookup sheet, the guide and a prompt that changes the bench, in two arrangements of the same boxes: across the page
  // where its box is 700 px or wider, down it below that (CSS container query, .hk-fit). Every word is 12 units, in a
  // drawing 760 units across (shown from 700 px) or 280 down (shown at its width up to 340 px), so no word is under 11 px
  // in any box from 257 px up (the guide's, 304, and the hookup sheet's on a window 380 px wide, 304), and nothing is cut.
  // What sits on a lead (an attenuator, a gain, a resistor) is a numbered mark on the lead, said in a key under the
  // drawing across, and beside the pin the lead reaches down the page. A wiring the app can't draw truthfully is not
  // drawn: it says so, and the checks carry it in words.
  const HK_FS = 12, HK_CH = 6.6;                     // the drawing's text size, and a character's width at it
  const hkColour = (ch) => (ch === 'L' ? 'var(--trace-l)' : ch === 'R' ? 'var(--trace-r)' : 'var(--text-2)');
  // words onto lines of at most n characters; a word longer than a line is broken (after a hyphen or an underscore
  // where it has one), never cut and never run past its box
  const hkWrap = (t, n) => {
    const out = [], words = [];
    String(t || '').split(/\s+/).filter(Boolean).forEach((w) => {
      while (w.length > n) {
        const cut = Math.max(w.lastIndexOf('-', n - 1), w.lastIndexOf('_', n - 1));
        const at = cut >= Math.floor(n / 2) ? cut + 1 : n;
        words.push(w.slice(0, at)); w = w.slice(at);
      }
      if (w) words.push(w);
    });
    words.forEach((w) => { const k = out.length - 1; if (k >= 0 && (out[k] + ' ' + w).length <= n) out[k] += ' ' + w; else out.push(w); });
    return out.length ? out : [''];
  };
  const HK_STATE = { cap: ' · 50 Ω cap', short: ' · shorting cap', open: ' · open', listens: ' · listens' };
  const hkPinWords = (p, mark) => p.label + (HK_STATE[p.state] || '') + (mark ? ' · ' + mark : '');
  const hkText = (x, y, t, o) => { o = o || {}; return `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${o.a || 'start'}"${o.box ? ` data-in="${esc(o.box)}"` : ''} style="fill: ${o.c || 'var(--text-2)'}; font-size: ${o.fs || HK_FS}px${o.b ? '; font-weight: 600' : ''}">${esc(t)}</text>`; };
  const hkBox = (x, y, w, h, b, lines, dashed, id) => {
    const st = dashed ? 'fill: none; stroke: var(--line-strong); stroke-dasharray: 5 4' : 'fill: var(--panel-2); stroke: ' + (b.changed ? 'var(--warn)' : 'var(--line-strong)') + (b.changed ? '; stroke-width: 2' : '');
    let g = `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="8" data-box="${esc(id)}" style="${st}"></rect>`;
    lines.title.forEach((l, i) => { g += hkText(x + w / 2, y + 18 + i * 15, l, { a: 'middle', c: dashed ? 'var(--text-3)' : 'var(--text)', b: true, box: id }); });
    lines.sub.forEach((l, i) => { g += hkText(x + w / 2, y + 18 + lines.title.length * 15 + i * 15, l, { a: 'middle', c: b.changed ? 'var(--warn)' : 'var(--text-3)', box: id }); });
    return g;
  };
  const hkTerm = (x, y, p) => {
    if (p.state === 'cap' || p.state === 'short' || p.state === 'term') return `<rect x="${(x - 7).toFixed(1)}" y="${(y - 6).toFixed(1)}" width="14" height="12" rx="3" style="fill: var(--text-3); stroke: var(--text-2)"></rect>`;
    const on = p.state === 'used' || p.state === 'listens';
    return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" style="fill: ${on ? hkColour(p.ch) : 'var(--panel)'}; stroke: ${on ? hkColour(p.ch) : 'var(--line-strong)'}; stroke-width: 1.4"></circle>`;
  };
  const hkLeadStyle = (x) => `fill: none; stroke: ${hkColour(x.ch)}; stroke-width: ${x.changed ? 2.8 : 1.8}${x.dashed ? '; stroke-dasharray: 5 4' : ''}`;
  const hkCaption = (d, x, y) => ((d.leads || []).some((l) => l.changed) || d.blocks.some((b) => b.changed) ? hkText(x, y, 'Drawn heavier: what changes now.', { c: 'var(--warn)', b: true }) : '');
  // across: the boxes left to right, each pin on the edge it faces, a lead from pin to pin; pins line up by row
  function hkAcross(d) {
    const W = 760, ROW = 28;
    const widthOf = (b) => {
      if (!b.pins.length) return 124;
      let need = 0;
      [0, 1, 2, 3].forEach((r) => { const L = b.pins.find((p) => p.side === 'l' && p.row === r), R = b.pins.find((p) => p.side === 'r' && p.row === r);
        need = Math.max(need, (L ? hkPinWords(L).length : 0) * HK_CH + (R ? hkPinWords(R).length : 0) * HK_CH + (L && R ? 40 : 24)); });
      return Math.min(250, Math.max(150, need));
    };
    const ws = d.blocks.map(widthOf);
    const links = d.links || [];
    const linked = (i) => links.some((k) => k.from === d.blocks[i].id && k.to === (d.blocks[i + 1] || {}).id);
    const gaps = d.blocks.slice(0, -1).map((_, i) => (linked(i) ? 74 : 0));
    const free = Math.max(0, W - 8 - ws.reduce((a, b) => a + b, 0) - gaps.reduce((a, b) => a + b, 0));
    const nLead = gaps.filter((g) => !g).length;
    const lines = d.blocks.map((b, i) => ({ title: hkWrap(b.title, Math.floor((ws[i] - 16) / 7.4)), sub: hkWrap(b.sub, Math.floor((ws[i] - 16) / HK_CH)) }));
    const top = 12 + Math.max.apply(null, lines.map((l) => (l.title.length + l.sub.length) * 15)) + 12;
    const rows = Math.max(1, 1 + Math.max.apply(null, d.blocks.map((b) => Math.max(-1, ...b.pins.map((p) => p.row)))));
    const y0 = 8, yRow = (r) => y0 + top + 10 + r * ROW, hBox = top + 10 + rows * ROW;
    const pos = {}, xs = [];
    let x = 4, g = '';
    d.blocks.forEach((b, i) => {
      xs.push(x);
      const pinless = !b.pins.length;
      const by = pinless ? y0 + (hBox - Math.max(64, top + 8)) / 2 : y0, bh = pinless ? Math.max(64, top + 8) : hBox;
      g += hkBox(x, by, ws[i], bh, b, lines[i], false, b.id);
      b.pins.forEach((p) => {
        const px = p.side === 'r' ? x + ws[i] : x, py = yRow(p.row);
        pos[p.id] = [px, py, p.side];
        g += hkTerm(px, py, p);
        g += hkText(p.side === 'r' ? px - 10 : px + 10, py + 4, hkPinWords(p), { a: p.side === 'r' ? 'end' : 'start', c: p.state === 'open' ? 'var(--text-3)' : 'var(--text-2)', box: b.id });
      });
      x += ws[i] + (i < gaps.length ? (gaps[i] || free / Math.max(1, nLead)) : 0);
    });
    links.forEach((k) => {
      const i = d.blocks.findIndex((b) => b.id === k.from);
      if (i < 0) return;
      const x1 = xs[i] + ws[i], x2 = xs[i + 1], yy = y0 + hBox / 2;
      g += `<path d="M${x1.toFixed(1)} ${yy.toFixed(1)} H${x2.toFixed(1)}" style="stroke: var(--text-2); stroke-width: 2"></path>` + hkText((x1 + x2) / 2, yy - 7, k.label, { a: 'middle', c: 'var(--text-3)' });
    });
    // a lead with a mark ends straight, at its pin's height, where the mark's number sits: one number for each thing
    // said, the same thing on several leads (an attenuator on both legs) one number
    const keyOf = [], badges = [];
    (d.leads || []).forEach((l) => {
      const a = pos[l.from], b = pos[l.to];
      if (!a || !b) return;
      const x1 = a[0] + (a[2] === 'r' ? 5 : -5), x2 = b[0] + (b[2] === 'l' ? -5 : 5);
      if (l.mark) {
        let n = keyOf.indexOf(l.mark);
        if (n < 0) { keyOf.push(l.mark); n = keyOf.length - 1; }
        const xb = x1 + 0.56 * (x2 - x1), xm = (x1 + xb) / 2;
        g += `<path d="M${x1.toFixed(1)} ${a[1].toFixed(1)} C${xm.toFixed(1)} ${a[1].toFixed(1)}, ${xm.toFixed(1)} ${b[1].toFixed(1)}, ${xb.toFixed(1)} ${b[1].toFixed(1)} H${x2.toFixed(1)}" style="${hkLeadStyle(l)}"></path>`;
        badges.push([x1 + 0.78 * (x2 - x1), b[1], n + 1]);
      } else {
        const mx = (x1 + x2) / 2;
        g += `<path d="M${x1.toFixed(1)} ${a[1].toFixed(1)} C${mx.toFixed(1)} ${a[1].toFixed(1)}, ${mx.toFixed(1)} ${b[1].toFixed(1)}, ${x2.toFixed(1)} ${b[1].toFixed(1)}" style="${hkLeadStyle(l)}"></path>`;
      }
    });
    badges.forEach(([bx, by, n]) => { g += `<circle cx="${bx.toFixed(1)}" cy="${by.toFixed(1)}" r="9" style="fill: var(--panel); stroke: var(--warn); stroke-width: 1.4"></circle>` + hkText(bx, by + 4, String(n), { a: 'middle', c: 'var(--warn)', b: true, box: 'badge' }); });
    let H = y0 + hBox + 10;
    (d.apart || []).forEach((ap, k) => {
      const i = d.blocks.length - 1, aw = Math.max(ws[i], ap.sub.length * HK_CH + 20);
      const ax = Math.max(4, xs[i] + ws[i] - aw);
      g += hkBox(ax, H, aw, 50, {}, { title: [ap.title], sub: [ap.sub] }, true, 'apart' + k);
      H += 60;
    });
    // the key to the marks: each number and what sits on its leads, one to a line
    keyOf.forEach((m, k) => {
      hkWrap(m, 100).forEach((l, j) => {
        if (!j) g += `<circle cx="14" cy="${(H + 4).toFixed(1)}" r="9" style="fill: var(--panel); stroke: var(--warn); stroke-width: 1.4"></circle>` + hkText(14, H + 8, String(k + 1), { a: 'middle', c: 'var(--warn)', b: true, box: 'badge' });
        g += hkText(30, H + 8, l, { c: 'var(--text-2)' });
        H += 18;
      });
      H += 4;
    });
    const cap = hkCaption(d, 6, H + 10);
    if (cap) { g += cap; H += 22; }
    return `<svg class="hk-across" viewBox="0 0 ${W} ${Math.ceil(H + 4)}" role="img" aria-label="${esc(d.label)}">${g}</svg>`;
  }
  // down: the boxes one under another, every pin on the right edge, each lead out to a lane of its own beside the
  // boxes and in to its pin, so that no lead crosses a word; what sits on a lead said beside the pin it reaches
  function hkDown(d) {
    const W = 280, BX = 6, BW = 204, PX = BX + BW, ROW = 24, LINE = 15;
    const marks = {};
    (d.leads || []).forEach((l) => { if (l.mark) marks[l.to] = l.mark; });
    const pos = {};
    let y = 6, g = '';
    d.blocks.forEach((b, i) => {
      const title = hkWrap(b.title, 24), sub = hkWrap(b.sub, 28);
      const pins = b.pins.slice().sort((p, q) => (p.side === q.side ? p.row - q.row : p.side === 'l' ? -1 : 1));
      const pl = pins.map((p) => hkWrap(hkPinWords(p, marks[p.id]), 27));
      const head = 12 + (title.length + sub.length) * LINE;
      const h = head + 8 + pl.reduce((a, l) => a + ROW + (l.length - 1) * LINE, 0) + 2;
      g += hkBox(BX, y, BW, Math.max(h, 52), b, { title, sub }, false, b.id);
      let py = y + head + 14;
      pins.forEach((p, k) => {
        pos[p.id] = [PX, py];
        g += hkTerm(PX, py, p);
        pl[k].forEach((l, j) => { g += hkText(PX - 11, py + 4 + j * LINE, l, { a: 'end', c: p.state === 'open' ? 'var(--text-3)' : 'var(--text-2)', box: b.id }); });
        py += ROW + (pl[k].length - 1) * LINE;
      });
      y += Math.max(h, 52);
      const link = (d.links || []).find((k) => k.from === b.id);
      if (i < d.blocks.length - 1) {
        if (link) { g += `<path d="M${BX + BW / 2} ${y} V${y + 36}" style="stroke: var(--text-2); stroke-width: 2"></path>` + hkText(BX + BW / 2 + 10, y + 22, link.label, { c: 'var(--text-3)' }); y += 36; } else y += 30;
      }
    });
    // lanes: a lead takes the first lane free over its span (spans apart by a few units share one)
    const lanes = [];
    const leads = (d.leads || []).map((l) => ({ l, a: pos[l.from], b: pos[l.to] })).filter((x) => x.a && x.b)
      .sort((p, q) => Math.min(p.a[1], p.b[1]) - Math.min(q.a[1], q.b[1]));
    leads.forEach((x) => {
      const lo = Math.min(x.a[1], x.b[1]) - 4, hi = Math.max(x.a[1], x.b[1]) + 4;
      let k = lanes.findIndex((end) => end < lo);
      if (k < 0) { k = lanes.length; lanes.push(hi); } else lanes[k] = hi;
      const lx = PX + 13 + 10 * k;
      g += `<path d="M${PX + 5} ${x.a[1].toFixed(1)} H${lx} V${x.b[1].toFixed(1)} H${PX + 5}" style="${hkLeadStyle(x.l)}"></path>`;
    });
    (d.apart || []).forEach((ap, k) => {
      y += 14;
      const sub = hkWrap(ap.sub, 28);
      g += hkBox(BX, y, BW, 24 + (1 + sub.length) * LINE, {}, { title: [ap.title], sub }, true, 'apart' + k);
      y += 24 + (1 + sub.length) * LINE;
    });
    const cap = hkCaption(d, BX, y + 20);
    if (cap) y += 26;
    return `<svg class="hk-down" viewBox="0 0 ${W} ${Math.ceil(y + 6)}" role="img" aria-label="${esc(d.label)}">${g}${cap}</svg>`;
  }
  // (sheet: on the hookup sheet, whose words stay as they were)
  QA.hookupDraw = (d, sheet) => {
    if (d && d.notDrawn) { const said = 'Not drawn for this wiring: ' + d.notDrawn + '.'; return `<div class="hk-fit hk-none"><p class="hint warn">${esc(sheet ? said : QA.signed('warn', said))}</p></div>`; }
    return d && Array.isArray(d.blocks) && d.blocks.length ? `<div class="hk-fit">${hkAcross(d)}${hkDown(d)}</div>` : '';
  };
  // Under the gate's lead, which states the ceiling itself: only what the lead does not say, the attenuator after the
  // outputs (with one entered, the device gets the ceiling and the outputs play that much more). No guess of a run's
  // loudest level: a sweep, a custom or nested level, a level set at the output or inverse RIAA can go past any figure
  // the window could work out from one setting.
  function playLine() {
    const s = QA.settings(), top = QA.ceiling ? QA.ceiling() : 0;
    const padDb = s.session.dut === 'jig' ? 0 : Math.max(0, +s.path.pad || 0);
    return padDb ? 'The device never gets more than ' + sg(top, 1) + ' dBV in this project: the outputs play ' + sg(padDb, padDb % 1 ? 1 : 0).replace(/^\+/, '') + ' dB more than that into the attenuator, which has to be in the lead.' : '';
  }

  // How the sequence about to run is asked for, as Run sends it: the levels picked on its card, the card's tick "Run at every
  // level", and the steps of a run of some steps again
  QA.sequenceRun = (rid) => {
    const ui = QA.S.ui, ev = (ui.recipeEvery || {})[rid];
    return Object.assign({}, ui.pendingLevels && Object.keys(ui.pendingLevels).length ? { levels: ui.pendingLevels } : {},
      ev !== undefined ? { every: ev || false } : {}, ui.pendingOnly ? { only: ui.pendingOnly } : {});
  };
  // What the sequence about to run would play, as the app works it out from the steps that will run (GET /hookup's `recipe`: the
  // walk the run's own check makes). It is for one project, its settings, presets and saved loads, the sequence as it is, its
  // ticks and the run asked for (the mark): with any of them changed it is asked for again, and until the answer is here nothing
  // is said of what plays and the sheet can't be confirmed. The run is sent with the answer's `plan`, and the app refuses one that
  // would now play otherwise
  QA.sequenceMark = (r) => {
    const s = QA.S.server || {}, of = (m) => (s[m] || {})[r.id];
    // (the test conditions entered on this sheet say nothing of what plays: typing one does not redraw the words above it)
    const S = Object.assign({}, s.settings, { dac: Object.assign({}, (s.settings || {}).dac) });
    (QA.COND_KEYS || []).forEach((k) => { delete S.dac[k.replace('dac.', '')]; });
    return JSON.stringify([s.projectChange, r, QA.sequenceRun(r.id), of('recipeOff') || [], of('recipeLevels') || {}, of('recipeEvery'), S, s.presets, s.parts]);
  };
  // (S.ui.seqPlan: {mark, data: the answer, err: why there is none, in words}; neither while it is on its way, and no answer
  // within the time that a settings change has is said; one that comes after all is taken)
  QA.readSequence = (r) => {
    const ask = QA.sequenceRun(r.id), P = QA.S.ui.seqPlan = { mark: QA.sequenceMark(r), data: null, err: null }, q = { recipe: r.id };
    if (ask.levels) q.levels = ask.levels;
    if (ask.every !== undefined) q.every = String(ask.every);
    if (ask.only) q.only = ask.only.join(',');
    const over = (data, err) => { clearTimeout(late); P.data = data; P.err = data ? null : err || 'The app did not answer.'; if (QA.S.ui.seqPlan === P) QA.render(); };
    const late = setTimeout(() => over(null, 'The app did not answer within ' + QA.TURN_MS / 1000 + ' s.'), QA.TURN_MS);
    return (async () => QA.get('/api/v1/hookup', q))().then((x) => over((x && x.recipe) || null), (e) => over(null, String((e && e.message) || e)));
  };
  // The sequence was not started as a settings change before it was not made: said in place of the description (`why`, a sentence),
  // which Retry asks for again
  QA.sequenceNotStarted = (why) => { const r = QA.recipeOf(QA.S.ui.pendingRecipe); if (r) QA.S.ui.seqPlan = { mark: QA.sequenceMark(r), data: null, err: why, whole: true }; };
  // (the words for before it starts are the answer's too: where they changed since the sheet was opened, it shows the new ones,
  // and Done is asked again)
  const sequencePlan = (r) => {
    let P = QA.S.ui.seqPlan;
    if (!P || P.mark !== QA.sequenceMark(r)) { QA.readSequence(r); P = QA.S.ui.seqPlan; }
    const sh = QA.S.ui.sheet, now = P.data ? P.data.before : undefined;
    if (sh && sh.action === 'recipe' && now !== undefined && now !== (sh.before || '')) { sh.before = now; sh.beforeOk = false; }
    return P;
  };
  // The description on the sheet of the sequence about to run, where it is one to confirm and run: here, for this very run, and
  // of a run that this hookup lets play through (else null)
  QA.sequenceReady = () => { const r = QA.recipeOf(QA.S.ui.pendingRecipe), P = r ? sequencePlan(r) : null; return P && P.data && !P.data.blocked ? P.data : null; };
  // The line over the ticks while it is not: what is waited for, why the description can't be given, or why the run can't be made
  const sequenceLine = (r) => {
    const P = r ? sequencePlan(r) : null;
    if (!P || (P.data && !P.data.blocked)) return '';
    if (P.data) return `<p class="hint warn seq-line" role="status">${esc(P.data.blocked.words)}</p>`;
    if (!P.err) return '<p class="hint seq-line" role="status">Working out what this sequence plays. You can confirm the hookup when the description appears.</p>';
    return `<p class="hint warn seq-line" role="status">${esc((P.whole ? '' : 'Couldn’t work out what this sequence plays. ') + P.err)} <button type="button" class="linkish" data-act="sequence-again">Retry</button></p>`;
  };
  // What a recipe will play, in words, for the hookup sheet before it runs, of the steps that will run alone: how they set
  // their level (a probe of the gain first where it is the device's output), what searches up to the ceiling, the loads it
  // will ask for, what plays them (a DAC or the analyzer's outputs), and a first step that plays nothing. Every fact is the
  // app's (Controller._sequence_facts); the window puts them in words. '' until they are here
  QA.recipePlays = (r) => {
    const D = r ? sequencePlan(r).data : null;
    if (!D || !D.steps.length) return '';
    const on = {};                                                          // each step that will run, in each round it runs in
    D.steps.forEach((x) => { (on[x.step] = on[x.step] || []).push(x); });
    const run = Object.keys(on).map(Number).sort((x, y) => x - y);
    const list = (l) => (l.length < 2 ? l.join('') : l.slice(0, -1).join(', ') + ' and ' + l[l.length - 1]);
    const named = (l) => 'Step' + (l.length === 1 ? ' ' : 's ') + list(l.map((i) => i + 1));
    const out = [], n = run.length + D.rests.length;                         // (a timed rest is a row of its own)
    // a level that the run goes through entry by entry is said as the series (R4), never as one pick
    const at = D.levels.map((v) => (v.all ? QA.everyWords(v.label, v.all).replace(/^Run at /, '') + ' in turn' : v.text)).filter(Boolean);
    out.push('“' + D.name + '” runs ' + n + (n === 1 ? ' step.' : ' steps, each at its own level.') + (at.length ? ' Sequence level: ' + at.join(', ') + '.' : ''));
    if (D.steps.some((x) => x.probe)) out.push('If a step sets its level at the device’s output, a quiet test tone measures the gain first. The generator is then set from that gain.');
    const search = run.filter((i) => on[i].some((x) => x.search));
    if (search.length) out.push(named(search) + (search.length === 1 ? ' raises the level gradually, up to its' : ' raise the level gradually, up to their') + ' target or the Generator level limit.');
    // the loads it stops to ask for, in the order it asks: the first load put back after Output impedance's second one, a step's
    // own, and that second load, partway through its step
    const TIMES = { 2: 'twice', 3: 'three times', 4: 'four times', 10: 'ten times', 0.5: 'half', 0.25: 'a quarter of', 0.1: 'a tenth of' };
    const loads = [], ask = (x) => loads.push(x), at1 = (x) => 'step ' + (x.step + 1) + (on[x.step].length > 1 ? ' in round ' + (x.round + 1) : '');
    D.steps.forEach((x) => {
      const before = 'before ' + at1(x) + ' for ', s2 = x.load2, here = 'at ' + at1(x) + ' for ';
      if (x.putBack !== null) ask(before + (x.putBack > 0 ? 'the ' + QA.ohms(x.putBack) + ' load to be put back' : 'the load to be taken off'));
      if (x.load !== null) ask(before + (x.load > 0 ? 'a load of ' + QA.ohms(x.load) : 'the load to be taken off'));
      if (s2) ask(here + (s2.ohms > 0 ? 'a second load of ' + QA.ohms(s2.ohms) + (s2.times ? ' (' + (TIMES[s2.times] || s2.times + ' times') + ' the first, ' + QA.ohms(s2.first) + ')' : '')
        : 'the load to be taken off, leaving only the analyzer’s input'));
    });
    if (loads.length) out.push('The run stops ' + list(loads) + '.');
    // the wiring it stops to have changed (the outputs' and inputs' wiring, the channels, the attenuator after the outputs, the
    // gain before the inputs), and a DAC's hookup in its other format family, checked again [design 12.3]
    const rewired = D.steps.filter((x) => x.rewired);
    if (rewired.length) out.push('The run stops before ' + (rewired.length > 1 && rewired.every((x) => on[x.step].length === 1) ? 'steps ' + list(rewired.map((x) => x.step + 1)) : list(rewired.map(at1))) + ' for you to change the wiring.');
    if (!D.blocked) D.steps.filter((x) => x.hookup).forEach((x) => out.push('The run stops before ' + at1(x) + ' for you to check the DAC hookup again for ' + x.hookup + '.'));
    // what plays them: a step a DAC plays is no step that listens (the DAC plays its signals, up to its full scale [design 12.3]);
    // where a DAC plays some, or its hookup is the one to confirm, those the analyzer's outputs play are named too, with the
    // most they give the device, rounded up (a sequence the analyzer alone plays: the sheet's lead gives it). A step that one
    // round plays through the DAC and another from the outputs is said by its rounds
    const all = (i, what) => on[i].every((x) => x.plays === what), some = (i, what) => on[i].some((x) => x.plays === what);
    const dac = run.filter((i) => all(i, 'dac')), outs = run.filter((i) => all(i, 'analyzer')), quiet = run.filter((i) => all(i, 'nothing'));
    const mixed = run.filter((i) => dac.indexOf(i) < 0 && outs.indexOf(i) < 0 && quiet.indexOf(i) < 0);
    const most = (is) => { const v = Math.max.apply(null, [].concat.apply([], is.map((i) => on[i])).filter((x) => x.neverAboveDbv !== null).map((x) => x.neverAboveDbv)); return 'up to ' + sg(Math.ceil(v * 10 - 1e-6) / 10, 1) + ' dBV at the device'; };
    const byDac = dac.length ? (dac.length === n && n > 1 ? 'Every step plays' : named(dac) + (dac.length === 1 ? ' plays' : ' play'))
      + ' through the DAC, at levels up to its full scale. The analyzer’s outputs are silent ' + (dac.length === 1 ? 'for it' : dac.length === n ? 'throughout' : 'for them') + '.' : '';
    const hkDac = !!((QA.S.server || {}).hookup || {}).dac;
    if (dac.length || mixed.length || (hkDac && outs.length)) {
      const byOuts = !outs.length ? '' : (outs.length === n && n > 1 ? 'Every step plays' : named(outs) + (outs.length === 1 ? ' plays' : ' play')) + ' from the analyzer’s outputs, ' + most(outs) + '.';
      out.push(...(outs[0] < dac[0] ? [byOuts, byDac] : [byDac, byOuts]).filter(Boolean));      // (in the steps' order)
      mixed.forEach((i) => {
        const rounds = (what) => { const l = on[i].filter((x) => x.plays === what).map((x) => x.round + 1); return 'in round' + (l.length === 1 ? ' ' : 's ') + list(l); };
        out.push(named([i]) + ' ' + [some(i, 'analyzer') ? 'plays from the analyzer’s outputs ' + rounds('analyzer') + ', ' + most([i]) : '', some(i, 'nothing') ? 'plays nothing ' + rounds('nothing') : '',
          some(i, 'dac') ? 'plays through the DAC ' + rounds('dac') : ''].filter(Boolean).join(', and ') + '.');
      });
      if (quiet.length) out.push(named(quiet) + (quiet.length === 1 ? ' plays nothing: it listens.' : ' play nothing: they listen.'));
      return out.join(' ');
    }
    // the steps before the analyzer's first tone, or every step without one, said to listen
    const first = D.steps.findIndex((x) => x.plays === 'analyzer');
    const before = D.steps.slice(0, Math.max(0, first)).map((x) => x.step).filter((i, k, l) => l.indexOf(i) === k && all(i, 'nothing'));
    if (first < 0) out.push('No step plays a tone. Every step only listens.');
    else if (before.length) out.push(named(before) + (before.length > 1 ? ' play nothing: they listen.' : ' plays nothing: it listens.') + ' The first tone plays in step ' + (D.steps[first].step + 1) + '.');
    return out.join(' ');
  };
  // The sheet's lead before a sequence: the app's own for it (GET /hookup's recipe.lead: the hookup's, less that the DAC plays the
  // test signals where it does not play them all), or the hookup's without that where which steps do is not known
  const recipeLead = (r, hk) => { const D = r ? sequencePlan(r).data : null; return D && D.lead ? D.lead : hk.dac ? String(hk.lead).split('. ')[0] + '.' : hk.lead; };
  // Closing the window or quitting while something plays: the app puts the question (the state's quitAsk) and the window
  // asks it, Keep running the main button (Return), Quit beside it
  function quitSheet(q) {
    const text = String(q.question || 'Something is playing. Quit anyway?'), cut = text.indexOf('? ');
    const head = cut >= 0 ? text.slice(0, cut + 1) : text, rest = cut >= 0 ? text.slice(cut + 2) : '';
    return `<div class="dialog quit-dialog" role="alertdialog" aria-modal="true" aria-label="${esc(head)}"><h2>${esc(head)}</h2>${rest ? `<p>${esc(rest)}</p>` : ''}`
      + `<div class="dialog-buttons"><button type="button" class="plain" data-act="quit-answer" data-v="quit">Quit</button><button type="button" class="primary" data-act="quit-answer" data-v="keep">Keep running</button></div></div>`;
  }
  // Uninstall Timbrescope (the installed app's own menu): what goes to the Trash and what stays, in words; Cancel the main
  // button. It can't be done now: why, and the button greyed out
  function uninstallSheet() {
    const u = QA.S.ui.uninstall, x = u.info, keep = !!QA.S.ui.uninstallKeep, no = x.refused ? x.refused.say : '';
    const goes = (x.appStays ? [] : ['The app']).concat(keep ? [] : ['Its settings and logs, with your presets, your own sequences and the analyzer’s characterisation'],
      ['Its temporary files'], keep ? [] : ['What the window remembers, such as the layout and the appearance']);
    return `<div class="dialog uninstall-dialog" role="dialog" aria-modal="true" aria-label="Uninstall Timbrescope?"><h2>Uninstall Timbrescope?${QA.infoBtn('uninstall', 'About uninstalling')}</h2>`
      + `<p>These are moved to the Trash, and Timbrescope quits:</p><ul>${goes.map((g) => `<li>${esc(g)}</li>`).join('')}</ul>`
      + `<label class="check"><input type="checkbox" role="switch" data-ui-check="uninstallKeep"${keep ? ' checked' : ''}${u.busy ? ' disabled' : ''}><span>Keep my settings</span></label>`
      + `<p>Your projects are not touched, nor are their runs, reports and recordings. Projects are in the folder “${esc(x.projectsFolder)}”, unless you chose another.</p>`
      + (x.appStays ? `<p class="hint warn">⚠ The app itself can’t be moved: ${esc(x.appStays)}. After Timbrescope quits, drag it to the Trash.</p>` : '')
      + (no ? `<p class="hint bad" role="status">✗ ${esc(no)}</p>` : '')
      + `<div class="dialog-buttons"><button type="button" class="plain danger" data-act="uninstall-go"${no || u.busy ? ' disabled' : ''}>${u.busy ? 'Moving to the Trash' : 'Move to the Trash'}</button><button type="button" class="primary" data-act="uninstall-cancel"${u.busy ? ' disabled' : ''}>Cancel</button></div></div>`;
  }
  // The DAC hookup sheet's part "Test conditions" (the owner, 17 December 2026): under the ticks, each test condition
  // whose absence adds a departure from AES17, entered (its value, Change) or as its box, the DAC page's own setting.
  // Optional: it gates nothing (no tick, and not the confirm button). The conditions not entered when the sheet opened
  // stay boxes while it is open, so a value typed does not move the sheet under the pointer
  const condOpenOf = (sh) => { if (!sh.condOpen) sh.condOpen = QA.condList().reduce((o, c) => { if (!c.entered) o[c.key] = true; return o; }, {}); return sh.condOpen; };
  // a sequence whose words before it starts ask for the warm-up time (the two DAC sequences, by the app's own list:
  // beforeAsks): its Warm-up time asked beside that step's Done tick, and so not again under Test conditions
  const warmAsked = (sh) => !!(sh && sh.action === 'recipe' && sh.before && QA.condList && QA.condRows
    && ((QA.recipeOf(QA.S.ui.pendingRecipe) || {}).beforeAsks || []).indexOf('dac.warmupMin') >= 0);
  function condPart(sh) {
    if (!QA.condList || !QA.condRows) return '';
    condOpenOf(sh);
    const warm = warmAsked(sh), keys = warm ? QA.condList().map((c) => c.key).filter((k) => k !== 'warmupMin') : null;
    return `<div class="conds" role="group" aria-label="Test conditions"><h3 class="char-h">Test conditions${QA.sheetInfo('dac_conditions', 'About the test conditions')}</h3>`
      + `<p class="muted cond-lead">Optional. Each is saved as you enter it and recorded with the results. One left empty adds a note to the results that they depart from AES17 there. These ${warm ? 'three' : 'four'} are also on the DAC page (de-emphasis under DUT specifications).${warm ? ' The warm-up time is asked under Before it starts.' : ''}</p>`
      + QA.condRows(sh.condOpen, keys) + '</div>';
  }
  // beside the warm-up's Done tick: Warm-up time, the DAC page's own box while it is not entered, else its value with
  // Change, as Test conditions shows it (its code and rules: saved when the box is left, the confirm waits for the save,
  // a refused entry keeps the sheet open with the reason beside the box). Optional: never a gate, never filled in
  function warmPart(sh) {
    if (!warmAsked(sh)) return '';
    condOpenOf(sh);
    const part = `<div class="conds warm-cond" role="group" aria-label="Warm-up time">${QA.condRows(sh.condOpen, ['warmupMin'])}`
      + `<p class="muted cond-lead">Optional. Type how long the DAC has been on, in minutes: it is saved as you enter it and recorded with the results. Left empty, the results carry a note that they depart from AES17 there.</p></div>`;
    return sh.committing ? '<div inert aria-busy="true">' + part + '</div>' : part;
  }
  // (Confirm pressed behind a settings change that was not made: why nothing was confirmed or started, until it is pressed again)
  const notDone = (sh) => (sh.notDone ? `<p class="hint warn seq-line" role="status">${esc(sh.notDone)}</p>` : '');
  function sheet() {
    const qa = QA.S.server && QA.S.server.quitAsk;
    if (qa) return quitSheet(qa);
    if (QA.S.ui.uninstall) return uninstallSheet();
    if (QA.S.ui.report && QA.S.ui.report.open) return reportSheet();
    if (QA.S.ui.projects) return projectsSheet();
    if (QA.S.ui.imported && QA.S.server.project) return importedSheet();
    if (QA.S.ui.xfer) return xferSheet();
    if (QA.S.ui.charView) return charReadoutSheet();
    if (QA.S.ui.c384Open && QA.c384Sheet) return QA.c384Sheet();
    if (QA.S.ui.charSheet) return charSheet();
    const sh = QA.S.ui.sheet;
    if (!sh) return '';
    const hk = QA.S.server.hookup;
    // a recipe whose hookup holds: only what is to be set before it starts, confirmed once (its hookup isn't asked again)
    if (sh.hookupHeld && sh.before && hk.confirmed && sh.key === hk.key) {
      const T0 = QA.recipeOf(QA.S.ui.pendingRecipe);
      return `<div class="dialog hookup-dialog" role="dialog" aria-modal="true" aria-label="Before it starts"><h2>Before it starts</h2><p>${esc((T0 ? T0.name + ': ' : '') + 'the hookup is confirmed as it stands.')}</p>`
        + `<div class="before-box"><p>${esc(sh.before)}</p><label class="check"><input type="checkbox" data-act="before-check"${sh.beforeOk ? ' checked' : ''}${sh.committing ? ' disabled' : ''}><span>Done: set as it says. The run stops after this only where the bench must change.</span></label>${warmPart(sh)}</div>`
        + notDone(sh)
        + `<div class="dialog-buttons"><button type="button" class="plain" data-act="hookup-cancel">Cancel</button><button type="button" class="primary" data-act="hookup-confirm" ${sh.beforeOk && !sh.committing ? '' : 'disabled'}>Run</button></div></div>`;
    }
    if (sh.hookupHeld) { sh.hookupHeld = false; }               // the hookup lapsed meanwhile: asked again, below
    // The checks follow the wiring and what's connected: if they changed since the sheet opened, the checks start again unticked
    if (sh.checks.length !== hk.checks.length || sh.key !== hk.key) { sh.checks = hk.checks.map(() => false); sh.key = hk.key; }
    const dacRun = sh.action !== 'recipe' && QA.dacRun(sh.meas, QA.settings());
    // the hookup drawn is the one the app asks to be confirmed: the DAC's whenever a DAC is the source (hk.dac), its
    // checks the five of [design 12.3], whatever the page or recipe
    const dacHk = !!hk.dac;
    const tone = sh.action === 'check' || dacRun ? QA.needsTone(sh.meas) : true;
    const what = sh.action === 'recipe' ? QA.recipePlays(QA.recipeOf(QA.S.ui.pendingRecipe))
      // (E, 0.39.0: said once; the route by the setting's words)
      : dacRun ? 'The DAC plays this measurement’s signals, by ' + QA.dacRouteWords(QA.settings()) + '.'
        : dacHk && tone ? QA.titles[sh.meas] + ' plays from the analyzer’s outputs, which the DAC hookup leaves unconnected: it runs only with Generator chosen under Signal source, and that hookup confirmed.'
          : 'The analyzer will play ' + QA.playText(sh.meas) + '.';
    // (a sequence: only on a description that is here, for this very run, and of one that can be made)
    const all = sh.checks.every(Boolean) && (!sh.before || sh.beforeOk) && (sh.action !== 'recipe' || !!QA.sequenceReady());
    const T = QA.S.help.topics.hookup;
    // a recipe's own words for before it starts (a warm-up, the volume): on this sheet, confirmed once, never a stop later
    const before = sh.before ? `<div class="before-box"><h3 class="char-h">Before it starts</h3><p>${esc(sh.before)}</p><label class="check"><input type="checkbox" data-act="before-check"${sh.beforeOk ? ' checked' : ''}${sh.committing ? ' disabled' : ''}><span>Done: set as it says. The run stops after this only where the bench must change.</span></label>${warmPart(sh)}</div>` : '';
    // Noise & hum wires the device's input its own way (shorted, terminated): the hookup to confirm drawn first, then
    // the wiring of this reading under it, each said for what it is
    const own = sh.meas === 'noise' && !dacHk && hk.drawings && hk.drawings.noise ? hk.drawings.noise : null;
    const listens = sh.action === 'check' && !tone && !dacRun;
    const said = listens ? QA.titles[sh.meas] + (own ? ' plays nothing: it listens. Confirm the hookup as it stands, drawn first; for this reading the device’s input is as drawn under it.'
      : ' plays nothing: it listens. The hookup still has to be as drawn for what it reads to mean anything.') : what;
    // (a DAC's sheet: the part under the ticks is said at its head, so that it is not missed below the fold)
    return `<div class="dialog hookup-dialog" role="dialog" aria-modal="true" aria-label="Check the hookup"><h2>Check the hookup${QA.sheetInfo('check', 'About Check')}</h2><p>${esc(said)} ${esc(sh.action === 'recipe' ? recipeLead(QA.recipeOf(QA.S.ui.pendingRecipe), hk) : hk.lead)}${dacHk ? ' Under the checks: Test conditions, optional.' : ''}</p>`
      + (tone && !dacHk && sh.action !== 'recipe' && playLine() ? `<p class="muted" style="margin-top: -4px">${esc(playLine())}</p>` : '')
      + before + (own ? `<h3 class="char-h">The hookup to confirm</h3>` : '') + QA.hookupDraw(hk.drawing, true)
      + (own ? `<h3 class="char-h">For this reading</h3>${QA.hookupDraw(own, true)}` : '')
      + `<p class="muted hookup-change">Wired differently? <button type="button" class="linkish" data-act="hookup-wiring" title="Close this and open Signal path, where the outputs and inputs are set balanced or unbalanced">Change the wiring</button></p>`
      + (sh.action === 'recipe' ? sequenceLine(QA.recipeOf(QA.S.ui.pendingRecipe)) : notDone(sh))
      + hk.checks.map((c, i) => `<label class="check"><input type="checkbox" data-act="hookup-check" data-i="${i}" ${sh.checks[i] ? 'checked' : ''}${sh.committing ? ' disabled' : ''}><span>${esc(c)}</span></label>`).join('')
      // (while Confirm waits for the conditions' writes the sheet takes no input: fix 2, item 2)
      + (dacHk ? (sh.committing ? '<div inert aria-busy="true">' + condPart(sh) + '</div>' : condPart(sh)) : '')
      + `<button type="button" class="linkish" data-act="hookup-why">${sh.why ? 'Hide why' : 'Why this check?'}</button>`
      + (sh.why && T ? `<div class="why">${T.paras.map((p) => `<p style="margin: 0 0 6px">${esc(p)}</p>`).join('')}</div>` : '')
      + `<div class="dialog-buttons"><button type="button" class="plain" data-act="hookup-cancel">Cancel</button><button type="button" class="primary" data-act="hookup-confirm" ${all && !sh.committing ? '' : 'disabled'}>${sh.action === 'check' ? 'Confirm' : sh.action === 'live' ? 'Confirm and run continuously' : 'Confirm and run'}</button></div></div>`;
  }

  // -- the Projects page: no project open ------------------------------------------------------------------------------------------
  // The form for a new project: four steps, each closed until those before it are answered.
  // The sequence chosen in step 2 (null: Manual mode, or nothing chosen yet)
  QA.newSequence = () => { const ui = QA.S.ui; return ui.wHow === 'sequence' && ui.wSeq === 'existing' ? QA.recipeOf(ui.wKind) : null; };
  // How it is to be wired: asked, with nothing chosen for the person. {dac: the question is about a DAC's outputs, mode,
  // out, in: as chosen ('' for none), path: what POST /projects takes, null while an answer is missing}. An answer is for
  // the question it was given to: when step 2 changes between a sequence for a DAC and anything else, it is dropped.
  QA.newWiring = () => {
    const ui = QA.S.ui, r = QA.newSequence(), dac = !!r && r.device === 'dac';
    if (ui.wWired && ui.wWired.dac !== dac) ui.wWired = null;
    const a = ui.wWired || {}, mode = a.mode || '', out = a.out || '', inn = a.in || '';
    return { dac, mode, out, in: inn, path: mode === 'Mixed' ? (out && inn ? { mode, out, in: inn } : null) : mode ? { mode } : null };
  };
  // What the question about the wiring was drawn for, as POST /projects takes it (`shown`): the sequence and when it was saved
  // last, and whether it asks about a DAC's outputs; and the same as one mark, which each of its buttons carries
  QA.newShown = () => { const r = QA.newSequence(); return { kind: r ? r.id : '', dac: QA.newWiring().dac, changed: (r && (r.changed || r.made)) || null }; };
  QA.wiringMark = () => JSON.stringify(QA.newShown());
  // A new project's folder in the projects folder, as the program names it (store.py project_folder_name); and whether a
  // project has it already (the program refuses that name in any case, this says it while it is typed)
  const folderName = (name) => (String(name).trim().replace(/\s*[/:\\\x00-\x1f]+\s*/g, ' - ').replace(/^[ .-]+|[ .-]+$/g, '').slice(0, 80) || 'Untitled') + '.qa403';
  QA.newNameTaken = (name) => {
    const at = folderName(name).toLowerCase();
    return !!String(name || '').trim() && ((QA.S.projects || {}).projects || []).some((x) => String(x.id).toLowerCase() === at);
  };
  // The one place that says how far the form is: {next: the first step without an answer (4: all answered), need: what it
  // needs, in words, bad: what was entered can't be used}. The page is drawn from it, and Create the project asks it again.
  QA.newSteps = () => {
    const ui = QA.S.ui, name = String(ui.wName || '').trim();
    if (!name) return { next: 1, need: 'Enter a name for the project.' };
    if (QA.newNameTaken(name)) return { next: 1, need: 'A project with this name already exists. Enter a different name.', bad: true };
    if (ui.wHow !== 'manual') {
      if (ui.wHow !== 'sequence') return { next: 2, need: 'Choose Manual mode or Test sequence.' };
      if (ui.wSeq === 'custom') return { next: 2, need: 'Click Create a sequence, then save your sequence in the editor.' };
      if (ui.wSeq !== 'existing') return { next: 2, need: 'Choose an existing sequence or create a custom one.' };
      if (!QA.newSequence()) return { next: 2, need: 'Choose a sequence from the list.' };
    }
    const w = QA.newWiring();
    if (!w.path) return { next: 3, need: w.mode === 'Mixed' ? 'Choose Unbalanced or Balanced for each end.' : 'Choose how the signal path is wired.' };
    return { next: 4, need: 'Click the button to create the project and open it.' };
  };
  // A choice of two or three on this page: segmented buttons, as a setting's (docs/ui-rules.md, rule 2). The one chosen is filled as a
  // choice is everywhere, inside the group's own frame, so it never looks like Create the project
  const wSegs = (act, key, name, v, opts, dis, needs, more = '') => `<div class="seg wseg" role="radiogroup" aria-required="true" aria-label="${esc(name)}"${needs}${dis ? ' aria-disabled="true"' : ''}>`
    + opts.map(([id, words]) => `<button type="button" data-act="${act}"${key} data-v="${id}" class="${v === id ? 'on' : ''}"${more} role="radio" aria-checked="${v === id}"${dis}>${words}</button>`).join('') + '</div>';
  const wiringAsk = (dis, needs) => {
    const now = QA.newWiring(), w = dis ? { dac: now.dac, mode: '', out: '', in: '' } : now;      // (not reached: nothing looks answered)
    const ends = [['Unbalanced', 'Unbalanced (RCA)'], ['Balanced', 'Balanced (XLR)']], mark = esc(QA.wiringMark());
    const seg = (key, name, v, opts) => wSegs('new-wiring', ` data-key="${key}"`, name, v, opts, dis, needs, ` data-q="${mark}"`);
    const end = (key, name, v) => `<div class="wend"><span>${esc(name)}</span>${seg(key, name, v, ends)}</div>`;
    return `<p class="wlead">${w.dac ? 'How the DAC’s outputs are connected to the analyzer’s inputs.' : 'How the analyzer’s outputs and inputs are wired.'} Choose Mixed if the two ends are wired differently.</p>`
      + seg('mode', 'Signal path configuration', w.mode, ends.concat([['Mixed', 'Mixed']]))
      + (w.mode === 'Mixed' ? end('out', w.dac ? 'DUT output configuration' : 'Generator output configuration', w.out) + end('in', 'Analyzer input configuration', w.in) : '');
  };
  // Where a new project's signals come from, in the settings' own words: by the kind of device its sequence is for
  const sourceLine = () => {
    const say = (v) => QA.termChoice('dac', 'source', v);
    return QA.newWiring().dac ? 'Signal source: ' + say('Test files') + '. Playback mode: ' + QA.termChoice('dac', 'player', 'This computer') + '. Playback device: not chosen.'
      : 'Signal source: ' + say('Analyzer outputs') + '.';
  };
  // One step: its number in a circle, its heading (`info`: the heading's (i)), its controls. The one to do next is marked, with a line that says
  // what it needs, tied to its controls; those after it are greyed, their controls disabled (`body` is given what their markup
  // then carries, and what ties them to that line), but the (i): what a step is about may be read before it is reached.
  const step = (at, n, head, info, body) => {
    const off = n > at.next, now = n === at.next, dis = off ? ' disabled' : '', needs = now ? ' aria-describedby="wNeed"' : '';
    return `<li class="wstep${off ? ' off' : now ? ' now' : ' done'}" data-step="${n}"${now ? ' aria-current="step"' : ''}><span class="wnum" aria-hidden="true">${n}</span><div class="wbody">`
      + `<div class="${n === 4 ? 'sr' : 'whead'}"><h3 id="wStep${n}"><span class="sr">Step ${n}: </span>${head}${off ? '<span class="sr"> (not available yet)</span>' : ''}</h3>${info}</div><div class="wdo" role="group" aria-labelledby="wStep${n}"${needs}${off ? ' aria-disabled="true"' : ''}>${body(dis, needs)}</div>`
      + (now ? `<p class="wneed${at.bad ? ' bad' : ''}" id="wNeed" aria-live="polite">${esc(at.need)}</p>` : '') + '</div></li>';
  };
  function welcome() {
    const ui = QA.S.ui, P = QA.S.projects || {}, at = QA.newSteps();
    // step 2: Manual mode, or a sequence: every one of the list, built in and the person's own; what the chosen one is about
    // and needs under it
    const G = QA.recipeGroups(), chosen = QA.newSequence(), seq = ui.wHow === 'sequence';
    const existing = seq && ui.wSeq === 'existing', custom = seq && ui.wSeq === 'custom', listed = existing ? chosen : null;     // (none looks chosen otherwise)
    const opt = (r) => `<option value="${esc(r.id)}"${listed && r.id === listed.id ? ' selected' : ''}>${esc(r.name)}</option>`;
    const kinds = (dis) => `<select id="wKind" data-ui-select="wKind" aria-label="Test sequence"${dis}><option value=""${listed ? '' : ' selected'}>Choose a sequence</option>`
      + (G.canned.length ? `<optgroup label="Built in">${G.canned.map(opt).join('')}</optgroup>` : '') + (G.own.length ? `<optgroup label="Yours">${G.own.map(opt).join('')}</optgroup>` : '') + '</select>';
    const about = !chosen ? '' : `<div class="wabouts">${[['', chosen.about], ['Needs:', chosen.needs], ['Before it starts:', chosen.before]].filter((x) => x[1])
      .map(([k, v]) => `<p class="muted wabout">${k ? '<b>' + k + '</b> ' : ''}${esc(v)}</p>`).join('')}</div>`;
    const how = (dis, needs) => {
      const sub = seq ? dis : ' disabled';
      const said = ` aria-describedby="wHowSays${needs ? ' wNeed' : ''}"`;
      return '<p class="whow" id="wHowSays">In Manual mode, you run each measurement yourself. A test sequence runs a set of measurements in order.</p>'
        + wSegs('new-how', '', 'How do you want to measure?', ui.wHow, [['manual', 'Manual mode'], ['sequence', 'Test sequence']], dis, said)
        + `<div class="wsub${sub && !dis ? ' off' : ''}">${wSegs('new-seq', '', 'Test sequence', existing ? 'existing' : custom ? 'custom' : '', [['existing', 'Use an existing sequence'], ['custom', 'Create a custom sequence']], sub, seq ? needs : '')}`
        + (custom ? `<button type="button" class="tool wmake" data-act="new-seq-make"${sub}>Create a sequence</button>` : kinds(existing ? sub : ' disabled')) + '</div>'
        + (seq ? about : '');
    };
    // "Its measurements and limits are for one kind of device" holds for a built-in recipe that names a kind of device and grades
    // a step against a limit of its own; not for one that names no kind, grades nothing, or is one's own
    const kindOf = !!chosen && chosen.kind === 'builtin' && !!chosen.device && (chosen.steps || []).some((s) => typeof s.limit === 'number');
    const project = (dis, needs) => `<div class="wname"><label class="wfield"><span>Name</span><div class="field"><input type="text" id="wName" data-ui="wName" data-live value="${esc(ui.wName || '')}" placeholder="for example, Line stage, unit 1" autocomplete="off" spellcheck="false"${needs}${at.bad ? ' aria-invalid="true"' : ''}></div></label><span>or</span><button type="button" class="tool" data-act="projects-browse">Browse / Open Recent Project</button></div>`;
    // (a prompt on this page, above the steps or in the characterisation's card: its button is then the main action. Without
    // one, as where the card has no saved figures yet or no analyzer, Create the project is, whatever waits)
    const over = jobOverList(), card = QA.charCard('welcome'), asks = (over + card).indexOf('class="banner warn wait"') >= 0;
    return over + QA.releaseLine() + `<section class="card welcome">`
      + `<div class="welcome-brand"><svg width="44" height="44" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" style="fill: var(--accent)"></rect><path d="M5 18h2.4l1.8-7.5 2.4 11.5 2.6-16 2.4 14 2-5.5h4.4" class="ico" style="stroke: #FFF; stroke-width: 1.8"></path></svg><div><div class="wb-name">${QA.tname}</div><div class="muted">Audio analyzer for the QuantAsylum QA403, on the Mac</div></div></div>`
      + `<div class="card-head"><h1 class="hd"><b>Projects</b></h1>${QA.infoBtn('project', 'About projects')}${QA.cardLine('projects')}</div>`
      + `<ol class="wsteps">`
      + step(at, 1, 'Project', '', project)
      + step(at, 2, 'How do you want to measure?', QA.infoBtn('session_kind', 'About what you are testing'), how)
      + step(at, 3, 'How is the signal path wired?', QA.infoBtn('wiring', 'About the signal path’s configuration'), wiringAsk)
      + step(at, 4, 'Create the project', '', (dis, needs) => `<button type="button" class="${asks ? 'tool wmain' : 'run'}" data-act="project-new"${dis}${needs}>Create the project</button>`)
      + '</ol>'
      + `<div class="wnotes">${at.next > 2 ? `<p class="muted wnote wsource">${QA.keepUnits(esc(sourceLine()))}</p>` : ''}`
      + `<p class="muted wnote">${chosen ? 'The test sequence opens when the project is created. ' + (kindOf ? 'Its measurements and limits are for one kind of device. ' : '') : ''}Enter the device’s details on the Project page afterwards. The project starts with the default settings.</p></div>`
      + `<div class="wfoot"><span class="muted">On startup</span><div class="seg" role="radiogroup" aria-label="On startup">${[[false, 'Projects'], [true, 'Last project']].map(([v, l]) => `<button type="button" data-act="pref-open-last" data-v="${v}" class="${!!((QA.S.server.prefs || P.prefs || {}).openLastAtStart) === v ? 'on' : ''}" role="radio" aria-checked="${!!((QA.S.server.prefs || P.prefs || {}).openLastAtStart) === v}">${l}</button>`).join('')}</div></div>`
      + `</section>` + card;
  }

  // -- the response at the frequencies chosen under Display -------------------------------------------------------------------------
  function marks(page) {
    const r = QA.resultsOn(page), res = r && r.results;
    if (page !== 'fr' || !res || !res.channels || (QA.present && QA.present.of(page))) return '';
    const L = (res.channels.L && res.channels.L.at) || [], Rr = (res.channels.R && res.channels.R.at) || [];
    const n = Math.max(L.length, Rr.length);
    if (!n) return '';
    const pl = res.channelsPlayed || 'LR', cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r-text)';
    const grid = 'grid-template-columns: minmax(9em, 2.2fr) repeat(6, minmax(0, 1fr))';   // (the frequency, and why one wasn't read, has room)
    const v = (x, k, dp, unit) => (!x || x[k] === null || x[k] === undefined ? '—' : sg(x[k], dp) + unit);
    const cell = (x, c, st) => (pl.indexOf(c) < 0 ? `<span style="${st}">—</span><span style="${st}">—</span><span style="${st}">—</span>`
      : `<span style="${st}">${QA.keepUnits(esc(v(x, 'gain', 3, ' dB')))}</span><span style="${st}">${QA.keepUnits(esc(v(x, 'abs', 3, ' dB')))}</span><span style="${st}">${esc(v(x, 'phase', 2, '°'))}</span>`);
    const list = [];
    for (let i = 0; i < n; i++) list.push({ i, L: L[i], R: Rr[i], hz: (L[i] || Rr[i]).hz, readHz: (L[i] || Rr[i]).readHz, between: ((L[i] && L[i].between) || (Rr[i] && Rr[i].between)) });
    const body = QA.sortRows(list, 'marks', (o, k) => (k === 'i' ? o.i : k === 'hz' ? o.hz : o[k[0]] ? o[k[0]][k.slice(1)] : null), 'i', 1)
      .map((o) => `<div class="table-row num" style="${grid}"><span>${QA.keepUnits(esc(QA.hzShort(o.hz) + (o.readHz ? ', read at ' + QA.hzShort(o.readHz) : '') + (o.between ? ', not read: the nearest points, ' + QA.hzShort(o.between[0]) + ' and ' + QA.hzShort(o.between[1]) + ', are too far apart' : '')))}</span>${cell(o.L, 'L', cl)}${cell(o.R, 'R', cr)}</div>`).join('');
    return `<div class="card-head"><h2 class="hd"><b>At your frequencies</b></h2>${QA.infoBtn('fr_marks', 'About reading at chosen frequencies')}<span class="muted num" style="font-size: 12px">${QA.riaaCurve(res) ? esc('against ' + QA.riaaCurve(res) + ', relative to ' + QA.hzShort(res.refHz || 1000)) : esc('against the gain at ' + QA.hzShort(res.refHz || 1000))}, and the gain ${res.reference === 'Right input' ? 'itself (L: L over R)' : 'against the generator'} · phase ${QA.riaaCurve(res) ? 'against the curve, ' : ''}with the analyzer’s delay removed</span></div>`
      + `<div class="table-scroll" data-name="At your frequencies"><div class="table-head num" style="${grid}">${QA.sortHead('marks', [['hz', 'Frequency', '', 'Where the response is read'], ['Lgain', 'L relative', cl, 'Left: gain against the reference frequency'], ['Labs', 'L gain', cl, 'Left: output over input'], ['Lphase', 'L phase (°)', cl, 'Left: the phase read at this step'], ['Rgain', 'R relative', cr, 'Right: gain against the reference frequency'], ['Rabs', 'R gain', cr, 'Right: output over input'], ['Rphase', 'R phase (°)', cr, 'Right: the phase read at this step']], 'i', 1)}</div>${body}</div>`;
  }

  // -- recipes: the list, the one running or last run, and each one's level ---------------------------------------------------
  // The level a recipe is to run at, level by level: what is being chosen on its card now (the window's own, until the
  // project has it), else what the project keeps for it (chosen on its card before, PUT /recipes/{id}/levels), else its
  // default. A choice's id, or {own: what was typed} for a value of one's own. A kept choice the recipe no longer offers
  // gives way to its default, as the app's own reading of it does.
  QA.keptPick = (r, n) => {
    const lv = ((r && r.levels) || {})[n], k = ((((QA.S.server || {}).recipeLevels || {})[r.id]) || {})[n];
    if (!lv) return undefined;
    if (typeof k === 'string') return (lv.choices || []).some((c) => c.id === k) ? k : undefined;
    return typeof k === 'number' && lv.custom ? { own: String(k) } : undefined;
  };
  // An entry's label, and beside one worked out from the project (from the rated output, or the same as another level)
  // what it comes to as the project stands, as the app works it out: "A third of the rated power (3.33 W)", or what it
  // still needs, "(needs the load)". An entry held the same as another level leads with its rule, then what it comes to
  // in both units: "Same power as 330 Ω — 1 mW (0.182 V)"; the entry it is held to, its voltage: "1 mW (0.574 V)". One
  // whose words name the loads its steps run into (from the rating, into a load other than the rating's; held the same
  // as another, into more than one load) keeps its first figure here, "(Project page: 16.7 W)", "Same power as 8 Ω —
  // 16.7 W", so the pulldown reads whole at the window's narrowest; the other unit into each load is said under it
  // (QA.entryBoth). An entry stated in units whose words name loads (one in watts of a level another is held to, its
  // steps running into more loads than that one: "1 W (2.83 V into 8 Ω, 2 V into 4 Ω)") is its own label, "1 W", the
  // rest under it. `worked`: the creator's check's own; else the state's recipeWorked for the recipe.
  QA.entryLabel = (rid, n, c, worked) => {
    const W = worked || (((QA.S.server || {}).recipeWorked || {})[rid]) || {}, w = (W[n] || {})[c.id], t = String(c.label);
    if (!w || t.indexOf(w) >= 0) return t;
    const first = / \(.+ into .+\)$/.test(w) ? w.replace(/ \(.+\)$/, '') : w;           // "16.7 W (8.16 V into 4 Ω)": 16.7 W
    if (first !== w && ['volts', 'mv', 'dbv', 'watts', 'mw'].some((k) => c[k] !== undefined)) return t;
    if (c.same && !/^needs/.test(w)) return t + ' — ' + first;
    return /\)$/.test(t) ? t.slice(0, -1) + ': ' + first + ')' : t + ' (' + first + ')';   // "… (Project page: 3.33 W)", never two brackets
  };
  // What an entry comes to in both units where its words name the loads its steps run into, as the app works it out:
  // "16.7 W (8.16 V into 4 Ω)", "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)"; '' otherwise.
  QA.entryBoth = (rid, n, c, worked) => {
    const W = worked || (((QA.S.server || {}).recipeWorked || {})[rid]) || {}, w = String((W[n] || {})[c.id] || '');
    return / \(.+ into .+\)$/.test(w) ? w : '';
  };
  // Whether a recipe runs at each entry of a level in turn, as its card's tick has it now: the level's name, or '' for one
  // run at the entry chosen. The tick as just clicked here (the window's own, until the project has it), else as the
  // project keeps it for the recipe (unticked or ticked on its card before: it lasts, in that project, until changed),
  // else as the recipe asks (its file's every).
  QA.keptEvery = (r) => {
    const st = QA.S.server || {}, k = ((st.recipeEvery || {})[r.id]);
    if (k === false || k === '') return '';
    return typeof k === 'string' && ((r.levels || {})[k] || {}).choices && r.levels[k].choices.length > 1 ? k : undefined;
  };
  QA.everyOf = (r) => {
    const mine = (QA.S.ui.recipeEvery || {})[r.id];
    if (mine !== undefined) return mine || '';
    const k = QA.keptEvery(r);
    return k !== undefined ? k : r.every || '';
  };
  // The tick's words, on the card and in the creator alike: how many levels a run at each would play, and the level's
  // label quoted, whatever its shape (a person reads "level" here; "entry" stays where the list is built, in the creator).
  // On a project where they all come to the same level, it says that one plays.
  QA.everyWords = (label, n) => 'Run at all ' + (n > 1 ? n + ' ' : '') + 'levels in “' + label + '”' + (n === 1 ? ': one level here' : '');
  // The Run button's words: "Run all 3 levels" while the tick is on (the rounds that will run), else "Run", as when the
  // levels all come to one here (a single round)
  QA.runWords = (n) => (n > 1 ? 'Run all ' + n + ' levels' : 'Run');
  // What a run at each entry of level n would do on this project, as the app works it out before a run (the state's
  // series preview, per recipe: {level, rounds, skipped: [{entry, same}]}, the entries left out as coming to the same
  // level as an earlier one, by their words): {rounds, skipped: [{id, entry, same}]}, each skipped entry matched to its
  // entry's id. Without a preview (or one for another level), every entry is a round and none is left out.
  QA.seriesPreview = (r, n) => {
    const st = QA.S.server || {}, lv = ((r && r.levels) || {})[n], cs = (lv && lv.choices) || [];
    const norm = (x) => String(x === null || x === undefined ? '' : x).replace(/\u00a0/g, ' ').trim().toLowerCase();
    const W = ((st.recipeWorked || {})[r.id] || {})[n] || {};
    // the words an entry is said in (its id, short and label, and as a level held the same as another reads: "1 mW (same power as 330 Ω)")
    const says = (c) => [c.id, c.short, c.label, W[c.id] && c.short ? String(W[c.id]).replace(/\s*\(.*\)$/, '') + ' (' + c.short + ')' : ''].filter(Boolean).map(norm);
    const pick = (p) => {
      if (!p || typeof p !== 'object' || Array.isArray(p)) return null;
      if (p.level === n || (p.level === undefined && (p.rounds !== undefined || p.skipped !== undefined))) return p;
      return p[n] && typeof p[n] === 'object' ? pick(Object.assign({ level: n }, p[n])) : null;
    };
    const found = [st.recipeSeries, st.seriesPreview, st.recipeSeriesPreview].map((m) => pick(m && m[r.id])).find(Boolean) || pick(r.seriesPreview) || pick(r.series);
    const skipped = [];
    ((found && found.skipped) || []).forEach((x) => {
      if (!x || typeof x !== 'object') return;
      const id = [x.id, x.entryId, x.choice].find((v) => typeof v === 'string' && cs.some((c) => c.id === v))
        || ((cs.find((c) => says(c).indexOf(norm(x.entry)) >= 0) || {}).id);
      if (id && !skipped.some((y) => y.id === id)) skipped.push({ id, entry: String(x.entry || ''), same: String(x.same || '') });
    });
    const rounds = found && typeof found.rounds === 'number' && found.rounds >= 1 ? found.rounds : Math.max(1, cs.length - skipped.length);
    return { rounds, skipped, given: !!found };
  };
  // The load a level's steps run into, as the recipe's steps connect it (app/levels.py's level_loads): a step's load
  // stays connected for the steps after it; with none connected before them, the Project page's (a device's). 0 when
  // its steps run into more than one load or none is named.
  QA.levelLoad = (r, n) => {
    const seen = [];
    let load = null;
    const walk = (v) => (v && typeof v === 'object' ? (typeof v.level === 'string' && (v.param || 'level') === n ? true : Object.keys(v).some((k) => walk(v[k]))) : false);
    ((r && r.steps) || []).forEach((s) => {
      if (s && s.load !== null && s.load !== undefined && isFinite(+s.load)) load = +s.load;
      if (s && walk(s.settingsTpl || {}) && seen.indexOf(load) < 0) seen.push(load);
    });
    const S = (QA.S.server || {}).settings || {}, sess = S.session || {};
    const own = sess.dut === 'device' && +sess.load > 0 ? +sess.load : 0;
    if (seen.length !== 1) return seen.length ? 0 : own;
    return seen[0] === null ? own : seen[0];
  };
  // An entry that comes to the same level as an earlier one on this project, as the card's pulldown says it: its own
  // words, then what it is the same as and into which load: "2.83 V (same as 1 W into 8 Ω)", "A third of the rated power
  // (same as 1 W into 8 Ω)" (what it comes to is that level: no figure of its own beside it). Its short words where the
  // long ones wouldn't fit the card's pulldown at the window's narrowest, 1024 wide.
  const SAME_FITS = 46;
  QA.sameLabel = (r, n, c, sk) => {
    const load = QA.levelLoad(r, n), tail = ' (same as ' + sk.same + (load > 0 ? ' into ' + QA.ohms(load) : '') + ')';
    const own = String(c.label).replace(/\s*\([^()]*\)$/, '') || String(c.short || c.label), short = String(c.short || '').trim();
    const lead = (own + tail).length > SAME_FITS && short && short.length < own.length ? short.charAt(0).toUpperCase() + short.slice(1) : own;
    return lead + tail;
  };
  QA.levelPicks = (r) => {
    const L = (r && r.levels) || {}, mine = ((QA.S.ui.recipeLevel || {})[r.id]) || {}, out = {};
    Object.keys(L).forEach((n) => { const k = QA.keptPick(r, n); out[n] = mine[n] !== undefined ? mine[n] : k !== undefined ? k : L[n].default; });
    return out;
  };
  // Every level's pick as a run takes it and the project keeps it: a choice's id, or a number for a value of one's own;
  // null while a value of one's own isn't a number yet.
  QA.levelRun = (r) => {
    const pk = QA.levelPicks(r), out = {};
    for (const n of Object.keys(pk)) {
      const v = pk[n];
      if (v !== null && typeof v === 'object') { const x = QA.num(v.own); if (String(v.own).trim() === '' || !isFinite(x)) return null; out[n] = x; } else out[n] = v;
    }
    return out;
  };
  // What a run sends and the card's words are fetched for: the levels whose pick isn't the default ({} for none); null
  // while a value of one's own isn't a number yet.
  QA.levelAsk = (r) => {
    const L = (r && r.levels) || {}, pk = QA.levelPicks(r), ask = {};
    for (const n of Object.keys(L)) {
      const v = pk[n];
      if (v !== null && typeof v === 'object') { const x = QA.num(v.own); if (String(v.own).trim() === '' || !isFinite(x)) return null; ask[n] = x; } else if (v !== L[n].default) ask[n] = v;
    }
    return ask;
  };
  // The recipe as the app binds it at the picks on its card: the state's own at the defaults; at any other pick its words
  // come from GET /recipes/{id}?levels= (the window never fills a placeholder itself). A value of one's own waits 250 ms for
  // the typing to stop; an answer for picks no longer chosen is dropped.
  const boundT = {};
  QA.boundFor = (r) => {
    const ask = QA.levelAsk(r);
    if (!ask || !Object.keys(ask).length) return { ask, recipe: null, err: null, loading: false };
    const key = JSON.stringify(ask) + '|' + (r.changed || ''), B = QA.S.ui.recipeBound || (QA.S.ui.recipeBound = {}), b = B[r.id];
    if (b && b.key === key) return { ask, recipe: b.recipe, err: b.err, loading: b.loading };
    B[r.id] = { key, recipe: null, err: null, loading: true };
    const own = Object.keys(ask).some((n) => typeof ask[n] === 'number');
    clearTimeout(boundT[r.id]);
    boundT[r.id] = setTimeout(() => {
      QA.get('/api/v1/recipes/' + r.id, { levels: ask }).then((x) => { const cur = B[r.id]; if (cur && cur.key === key) { cur.recipe = x; cur.loading = false; QA.render(); } })
        .catch((e) => { const cur = B[r.id]; if (cur && cur.key === key) { cur.err = (e && e.message) || String(e); cur.loading = false; QA.render(); } });
    }, own ? 250 : 0);
    return { ask, recipe: null, err: null, loading: true };
  };
  function levelChoices(r, bound) {
    const L = r.levels || {}, names = Object.keys(L);
    if (!names.length) return '';
    const pk = QA.levelPicks(r), ev = QA.everyOf(r);
    // an entry held the same as the level the card's tick steps through: what it comes to changes every round, so it
    // reads as its rule, never one round's figure
    const follows = (n, c) => !!(ev && ev !== n && c.same === ev);
    const rows = names.map((n) => {
      const lv = L[n], v = pk[n], own = v !== null && typeof v === 'object';
      // an entry that comes to the same level as an earlier one on this project says so before any run (R6)
      // and one held the same as the level the card's tick steps through reads as its rule (follows)
      const sk = (lv.choices || []).length > 1 ? QA.seriesPreview(r, n).skipped : [];
      const words = (c) => { const s = sk.find((x) => x.id === c.id); return s ? QA.sameLabel(r, n, c, s) : follows(n, c) ? c.label : QA.entryLabel(r.id, n, c); };
      const opts = (lv.choices || []).map((c) => `<option value="${esc(c.id)}"${!own && v === c.id ? ' selected' : ''}>${esc(words(c))}</option>`).join('')
        + (lv.custom ? `<option value="*own"${own ? ' selected' : ''}>Your own</option>` : '');
      const everyNow = ev === n;
      // the entry chosen, from the rating, into another load than the rating's: both units, under the pulldown; one that
      // follows each round, what it is held to
      const chosen = !own && !everyNow ? (lv.choices || []).find((c) => c.id === v) : null;
      const round = chosen && follows(n, chosen) ? 'In each round, the same ' + (chosen.keep === 'W' ? 'power' : 'voltage') + ' as that round’s level into ' + QA.ohms(chosen.at) : '';
      const both = chosen && !round ? QA.entryBoth(r.id, n, chosen) : '';
      // (a choice that turns steps on or off, a switch, is no level: no side of the device beside it)
      return `<div class="rc-level"><span class="muted">${esc(lv.label)}${lv.switch ? '' : `<span class="rc-side">${lv.side === 'input' ? 'at its input' : 'at its output'}</span>`}</span><select data-recipe-level="${esc(r.id)}" data-level="${esc(n)}" aria-label="${esc(lv.label + ': ' + r.name)}" ${everyNow ? 'disabled title="Every level in turn: the pulldown doesn’t choose one while the tick below is on"' : ''}>${everyNow ? `<option selected>every level in turn</option>` : opts}</select>`
        + (own ? `<span class="field rc-own"><input class="num" id="rlOwn-${esc(r.id)}-${esc(n)}" data-live data-recipe-level-own data-recipe-level="${esc(r.id)}" data-level="${esc(n)}" value="${esc(v.own)}" placeholder="${esc(lv.custom)}" aria-label="${esc(lv.label + ', your own, in ' + lv.custom)}" spellcheck="false"><span>${esc(lv.custom)}</span></span>` : '')
        + (both ? `<small class="rc-worked">${esc(both)} on this project</small>` : round ? `<small class="rc-worked">${esc(round)}</small>` : '') + '</div>';
    }).join('');
    const err = bound.err ? `<div class="hint bad">${esc(QA.signed('bad', bound.err))}</div>` : QA.levelAsk(r) === null ? '<div class="hint warn">⚠ Type the level, a number in its unit.</div>' : '';
    // a level with more than one entry: the recipe can run once at each, in turn, each round a recipe run of its own.
    // The tick says how many levels that plays on this project, and its hint how many rounds and which entries come to
    // the same level as another here (R4, R6): "3 rounds (2.83 V is 1 W here)"
    const multi = names.filter((n) => !L[n].switch && ((L[n].choices || []).length > 1));     // (a switch is no level to run at in turn)
    const everyOn = QA.everyOf(r) === multi[0] && multi.length ? multi[0] : '';
    const pv = multi.length ? QA.seriesPreview(r, multi[0]) : null;
    const roundWords = pv ? pv.rounds + ' round' + (pv.rounds === 1 ? '' : 's') + (pv.skipped.length ? ' (' + pv.skipped.map((x) => x.entry + ' is ' + x.same + ' here').join('; ') + ')' : '') : '';
    // one round: they all come to the same level here, so the recipe runs once
    const roundsHint = !pv ? '' : pv.rounds > 1 ? roundWords + ', each saved as a run of its own; steps that don’t follow the level run once'
      : roundWords + ': on this project they all come to the same level, so the sequence runs once, saved as a run of its own';
    const every = multi.length ? `<label class="rc-every"><input type="checkbox" data-recipe-every="${esc(r.id)}" data-level="${esc(multi[0])}" ${everyOn ? 'checked' : ''}><span>${esc(QA.everyWords(L[multi[0]].label, pv.rounds))}<small class="muted rc-every-hint">${esc(roundsHint)}${multi.length > 1 ? '; any other level stays at what its pulldown shows' : ''}.</small></span></label>` : '';
    // a level over the ceiling: within 0.1 dB, played at it; further over, one at the device's input is refused by the
    // check before the run (the recipe doesn't start, the step and the round named), one at its output, worked out from
    // the gain as the run goes, is kept as couldn't run and the rest still run. Only where the recipe has a level: a
    // switch meets no ceiling
    const lvs = names.filter((n) => !L[n].switch), levelled = lvs.length > 0;
    const atIn = lvs.some((n) => L[n].side === 'input'), atOut = lvs.some((n) => L[n].side !== 'input');
    const refused = 'stops the sequence before it starts, naming the step' + (everyOn ? ' and the round' : ''), skipped = 'is saved as couldn’t run and the rest still run' + (everyOn ? ', in each round' : '');
    // (the figure each kind is held to: a level typed at the device's input, the generator's own 0 dBV whatever the
    // project allows (settings.CEILING_DBV, the setting's top); one set at its output, the project's Generator level limit)
    const lim = 'the Generator level limit (' + QA.ceilingText() + ')';
    const ceil = atIn && atOut ? 'A level up to 0.1 dB over its limit plays at that limit: 0 dBV at the device’s input, ' + lim + ' at its output. Further over, a level at the input ' + refused + ', and one at the output ' + skipped + '.'
      : atIn ? 'A level up to 0.1 dB over 0 dBV, the most at the device’s input, plays at 0 dBV; one further over ' + refused + '.'
      : 'A level up to 0.1 dB over ' + lim + ' plays at that limit; further over, the step ' + skipped + '.';
    return `<div class="rc-levels">${rows}${every}${err}${levelled ? `<p class="muted rc-ceil">${ceil} ${QA.infoBtn('recipe_level', 'About the level a sequence runs at')}</p>` : ''}</div>`;
  }
  // -- a recipe's run, as the Recipes page and the left list show it ----------------------------------------------------------
  // What is on show: the recipe job while it runs; once it ended, the recipe run it kept (found by the id the job names),
  // or the job itself until that is kept; with no recipe job, the project's last kept recipe run.
  const STATE_WORDS = { failed: 'couldn’t run through', stopped: 'stopped', cancelled: 'cancelled', running: 'running', waiting: 'waiting for you' };
  // How a recipe run (a round, a whole series) ended, as a person reads it: a state of the run, never a verdict (R5;
  // Pass and Fail are the limits' word). Done with every step it was to run run through: a plain green "done"; done with
  // some that couldn't run: "done, 6 of 8 ran", amber; stopped (at a failed step, as the recipe says), cancelled, or
  // couldn't run through (not one step could): amber. `ran` and `of` count the steps it was to run. {words, tone}
  // (the fix round: the tag carries no count, so nothing in it can disagree with the table and its end line; amber
  // says that not every step it was to run ran to its end)
  QA.runEnd = (state, ran, of) => {
    if (state === 'done') return { words: 'done', tone: ran >= of ? 'ok' : 'warn' };
    return { words: STATE_WORDS[state] || String(state || ''), tone: 'warn' };
  };
  // Every row of a run's table counted once by its status, a rest and a step turned off among them: {n, words}
  // ("3 passed, 1 failed, 1 rested, 1 turned off"); the counts add up to n
  QA.stepTotals = (steps) => {
    const n = {};
    let all = 0;
    (steps || []).filter((x) => x.state !== 'once').forEach((x) => { const s = QA.statusOf(x); if (s) { n[s] = (n[s] || 0) + 1; all += 1; } });
    const marg = (steps || []).filter((x) => x.state !== 'once' && QA.statusOf(x) === 'passed' && x.marginal).length;
    return { n: all, words: QA.STATUS_ORDER.filter((k) => n[k]).map((k) => n[k] + ' ' + QA.STEP_STATUS[k].word.toLowerCase() + (k === 'passed' && marg ? ' (' + marg + ' marginal)' : '')).join(', ') };
  };
  QA.totalsLine = (steps) => { const T = QA.stepTotals(steps); return T.n + ' step' + (T.n === 1 ? '' : 's') + (T.words ? ': ' + T.words : ''); };
  QA.endTag = (e) => (e && e.words ? `<span class="status-tag rr-end" style="background: var(--${e.tone}-weak); color: var(--${e.tone})">${esc(e.words.charAt(0).toUpperCase() + e.words.slice(1))}</span>` : '');
  // A recipe run's steps counted: those it was to run (a step run once in another round of its series isn't one), those
  // that ran (a cancelled sweep too: it ran as far as it got), and those that couldn't run
  // (a step turned off, or switched off, and a timed rest are none of those: "12 of 12", never "12 of 13" for a run with
  // a step turned off)
  const counted = (steps) => {
    const mine = (steps || []).filter((x) => x.state !== 'once' && !x.off && !x.rest && x.enabled !== false && x.status !== 'turned off');
    // (one ended by Abort this step didn't run through: "done, 7 of 8 ran")
    return { of: mine.length, ran: mine.filter((x) => (x.state === 'done' || x.state === 'cancelled') && !x.aborted).length, couldnt: mine.filter((x) => x.state === 'failed').length };
  };
  // A whole series, ended: its rounds' steps counted together, and its state (the job's while the state has it)
  const seriesEnd = (se) => {
    const n = { of: 0, ran: 0 };
    se.rounds.forEach((x) => { const k = counted(x.steps); n.of += k.of; n.ran += k.ran; });
    const state = se.job ? se.job.state : se.rounds.some((x) => x.state === 'cancelled') ? 'cancelled' : se.rounds.length && se.rounds.every((x) => x.state === 'failed') ? 'failed' : 'done';
    return QA.runEnd(state, n.ran, n.of);
  };
  // (0.52.0) `focus`: for the Test sequences page's table, with no sequence running, the sequence last opened (a card's
  // Steps, the left list) when it isn't the one on show: its last run in this project, else its steps not run yet
  // (fresh: the recipe as listed)
  QA.recipeShown = (st, focus) => {
    const runs = st.recipeRuns || [], job = st.job && st.job.kind === 'recipe' && st.job.recipe ? st.job : null;
    if (job && QA.jobActive(job)) return { job, kept: null };
    const f = focus ? QA.recipeOf(QA.S.ui.recipeFocus) : null;
    const on = job ? job.recipe.id : (runs[runs.length - 1] || {}).recipe;
    if (f && f.id !== on) {
      const mine = QA.recipeRunsAll(st).list.filter((x) => x.recipe === f.id);
      return mine.length ? { job: null, kept: mine[mine.length - 1] } : { job: null, kept: null, fresh: f };
    }
    if (job) return { job, kept: runs.find((x) => x.id === job.recipe.run) || null };
    return { job: null, kept: runs[runs.length - 1] || null };
  };
  // (0.52.0) A step's status on the Test sequences page: one word and a colour each, never the colour alone. The words
  // are the API's own (job.recipe.steps[].status, a saved run's steps[].status); "Couldn’t run" is the page's word for
  // a step that could not be measured. A run saved before 0.52.0 has none: read from what it saved.
  QA.STEP_STATUS = {
    'not run yet': { word: 'Not run yet', tone: 'muted', tip: 'It hasn’t run in this run yet.' },
    running: { word: 'Running', tone: 'accent', pulse: true, tip: 'It is running now.' },
    'waiting for you': { word: 'Waiting for you', tone: 'warn', tip: 'It waits for you at the bench: the outputs are silent until you carry on.' },
    passed: { word: 'Passed', tone: 'ok', tip: 'It ran and passed its limit.' },
    failed: { word: 'Failed', tone: 'danger', tip: 'It ran and failed its limit.' },
    'not judged': { word: 'Not judged', tone: 'warn', tip: 'It ran under a limit that could not judge it: the result column says why.' },
    measured: { word: 'Measured', tone: 'plain', tip: 'It ran with no verdict, nothing to grade it by: the result column says why.' },
    rested: { word: 'Rested', tone: 'plain', tip: 'The rest ran its time, the outputs silent.' },
    "couldn't run": { word: 'Couldn’t run', tone: 'warn', tip: 'It could not be measured: the result column says why.' },
    skipped: { word: 'Skipped', tone: 'muted', tip: 'It did not run: the result column says why.' },
    aborted: { word: 'Aborted', tone: 'warn', tip: 'It was ended before it finished, with no verdict: the result column says what was saved.' },
    'turned off': { word: 'Turned off', tone: 'muted', tip: 'It doesn’t run: its tick is off, or a choice of the sequence turns it off.' },
  };
  // (0.52.0, G-c) a channel's not-judged words as one plain cause, as app.present.plain_why says them
  QA.plainWhy = (w) => {
    const m = /^([LR]): (.*?),? so \1 is not judged\.$/.exec(String(w || '').trim());
    if (!m) return String(w || '').trim();
    const rest = m[2].replace(/[:;, ]+$/, '');
    return (new RegExp('\\bon ' + m[1] + '\\b').test(rest) ? rest : m[1] + ': ' + rest) + '.';
  };
  QA.STATUS_ORDER = ['passed', 'failed', 'not judged', 'measured', 'rested', "couldn't run", 'aborted', 'skipped', 'turned off', 'not run yet', 'running', 'waiting for you'];
  QA.statusOf = (x) => {
    if (x.status === 'done' && x.rest) return 'rested';
    if (x.status) return x.status;
    if (x.state === 'once') return '';
    if (x.state === 'failed') return "couldn't run";
    if (x.state === 'cancelled') return 'aborted';
    if (x.state === 'done') return x.pass === true ? 'passed' : x.pass === false ? 'failed' : 'measured';
    return x.off ? 'turned off' : 'skipped';
  };
  // (`extra`: words after the status, "marginal" for a pass inside its margin, in amber; `tip`: in place of its own)
  QA.statusTag = (status, extra, tone, tip) => {
    const S = QA.STEP_STATUS[status];
    if (!S) return '';
    return `<span class="status-tag st st-${tone || S.tone}${S.pulse ? ' st-pulse' : ''}" title="${esc(tip || S.tip)}">${esc(S.word)}${extra ? ', ' + esc(extra) : ''}</span>`;
  };
  // the headline of a step's result from its summary, for a run saved before 0.52.0 (recipes.headline's way)
  QA.headlineOf = (summary) => {
    const parts = String(summary || '').replace(/\s+/g, ' ').split(' · ').map((x) => { const k = x.search(/[.;](\s|$)/); return (k > 0 ? x.slice(0, k) : x).trim().replace(/[ .;,:]+$/, ''); })
      .filter((x) => x && !/^\d+ [a-z]+$/.test(x));
    let out = parts[0] || '';
    if (parts.length > 1 && out.length < 45 && out.length + 3 + parts[1].length <= 90) out += ' · ' + parts[1];
    return out.length > 90 ? out.slice(0, 88).replace(/\s+\S*$/, '') + '…' : out;
  };
  // where a step stands: its row in the Test sequences page's table of the table's rows ("step 5 of 9": a rest and a
  // step turned off are rows too), as the job's progress.recipe gives it; else the recipe's place
  QA.stepOf = (job) => {
    const p = (job && job.progress) || {}, r = p.recipe || {};
    return r.step ? { k: r.step, n: r.steps } : { k: (p.index || 0) + 1, n: p.of };
  };
  // Where a series runs step i once, from the job's series.once: one item a step, null for a step that follows the level,
  // else {round, after} (the round it runs once in, and whether that is after the last round); a {step: round} map is
  // read too. {round, after?}, or null for a step run in every round (or a series.once that doesn't say)
  const onceAt = (once, i) => {
    const v = once && typeof once === 'object' ? once[i] : undefined;
    const r = v !== null && typeof v === 'object' ? v.round : v;
    if (r === null || r === undefined || r === '' || typeof r === 'boolean' || !isFinite(+r)) return null;
    return v !== null && typeof v === 'object' && typeof v.after === 'boolean' ? { round: +r, after: v.after } : { round: +r };
  };
  // A step's outcome from the job's rows of it (one, or one for each level of a nested sweep), as the kept run keeps it:
  // failed if any run failed, marginal where it passed and a run passed inside its margin, each level's result in turn,
  // and the warnings its runs carry, each once
  const rowsOutcome = (rs) => {
    // only a verdict in force counts: one graded with limits off (limitsOn false) is no verdict here
    const vs = rs.filter((y) => y.verdict && y.verdict.limitsOn !== false).map((y) => y.verdict), r = rs[rs.length - 1];
    const pass = vs.length ? vs.every((v) => !!v.pass) : null, checks = [];
    rs.forEach((y) => (y.checks || []).forEach((c) => {
      if (c && (c.level === 'warn' || c.level === 'bad') && c.text && !checks.some((z) => z.level === c.level && z.text === c.text)) checks.push({ level: c.level, text: c.text });
    }));
    // a pass that covers some channels only (IMD, Crosstalk): the channels not graded, with the words (_step_outcome's ungraded)
    const ungraded = {};
    if (pass === true) vs.forEach((v) => Object.keys(v.unsure || {}).forEach((c) => { if (!(c in ungraded)) ungraded[c] = v.unsure[c]; }));
    // (0.52.0, G4) no verdict because a limit in force could not judge a channel: the job's own words for it (notJudged), kept
    if (pass === null) rs.forEach((y) => Object.keys(y.notJudged || {}).forEach((c) => { if (!(c in ungraded)) ungraded[c] = y.notJudged[c]; }));
    return { pass, marginal: pass === true && vs.some((v) => !!v.marginal), checks, ungraded: Object.keys(ungraded).length ? ungraded : null,
             summary: rs.length > 1 ? rs.map((y) => y.summary).filter(Boolean).join('; ') : r ? r.summary || '' : '' };
  };
  // Its verdicts in words, a marginal pass said apart: "2 passed, 1 marginal, 0 failed"; '' with none
  const verdictWords = (steps) => {
    const marginal = steps.filter((x) => x.pass === true && x.marginal).length, passed = steps.filter((x) => x.pass === true).length - marginal;
    const failed = steps.filter((x) => x.pass === false).length, part = steps.filter((x) => x.pass === true && !x.marginal && x.ungraded).length;
    // (a step that ran with no verdict, its limit check off or no limit in force, counted too, as measured: never left out of a
    // tally that would read as all passed)
    const notGraded = steps.filter((x) => x.state === 'done' && typeof x.pass !== 'boolean').length;
    // a pass on one channel only (the other not graded: IMD, Crosstalk) is counted apart, as the report's tally does
    return passed || failed || marginal ? passed + ' passed' + (part ? ' (' + part + ' on one channel only)' : '') + ', ' + (marginal ? marginal + ' marginal, ' : '') + failed + ' failed' + (notGraded ? ', ' + notGraded + ' measured' : '') : '';
  };
  // A step of the run, whichever it is drawn from: its name and measurement, the load, the result, its outcome, its run
  const shownSteps = (job, kept) => {
    if (kept) return kept.steps.map((x, i) => Object.assign({ i }, x));
    // a run at every level keeps every pass's rows, each saying its pass: the card shows the pass now running; a step
    // the series runs once, in another round (the job's series.once), is said as the kept rounds say it, with no load
    // (as a kept round keeps it: the load is the round's that runs it). Never one of the round now running.
    const mine = job.results.filter((y) => !job.series || y.pass === undefined || y.pass === job.series.index);
    return job.recipe.steps.map((x, i) => {
      const rs = mine.filter((y) => y.step === i), r = rs[rs.length - 1], out = rowsOutcome(rs);
      const o = job.series ? onceAt(job.series.once, i) : null;
      if (!r && o && o.round !== job.series.index && !x.status) return Object.assign({ i, name: x.name, meas: x.meas, load: null, summary: '', runId: null, pass: null, state: 'once', round: o.round, now: false }, 'after' in o ? { after: o.after } : {});
      const now = QA.jobActive(job) && job.progress.index === i;
      const failed = !r && job.state === 'failed' && job.progress.index === i;
      return { i, name: x.name, meas: x.meas, load: r && r.load ? r.load : x.load, summary: out.summary, runId: r ? r.runId : null,
               pass: x.incomplete ? (out.pass === false ? false : null) : out.pass, marginal: out.marginal && !x.incomplete, checks: out.checks, ungraded: out.ungraded, graded: r ? r.graded : undefined, limitsOff: !!(r && r.limitsOff), state: r ? (x.incomplete ? 'cancelled' : 'done') : failed ? 'failed' : 'not run', now,
               // (from its rows while they are whole; the job's own word for a step ended before its end, and for one its
               // limit couldn't judge)
               status: r && !rs.some((y) => y.cancelled) && !x.incomplete ? (out.pass === true ? 'passed' : out.pass === false ? 'failed' : x.status === 'not judged' || out.ungraded ? 'not judged' : 'measured') : x.status || '',
               why: x.why || '', headline: x.headline || '', off: !!x.off, rest: x.rest || null, enabled: x.enabled, aborted: !!x.aborted };
    });
  };
  // Its level and round, in words: "round 2 of 3 · at 1 W"
  const passWords = (job, kept) => {
    const se = (kept && kept.series) || (job && job.series), words = (kept && kept.levels) || (job && job.recipe.levels) || {};
    if (se) {
      const lv = words[se.level] || (job && job.series && job.series.entries ? job.series.entries[se.index] : '') || '';
      return 'round ' + (se.index + 1) + ' of ' + se.of + (lv ? ' · at ' + lv : '');
    }
    // (a switch, which turns steps on or off, is no level: its steps say "Turned off", and its entry is never read as a
    // level the run is at)
    const rid = (kept && kept.recipe) || (job && job.recipe && job.recipe.id), L = ((QA.recipeOf(rid) || {}).levels) || {};
    const at = Object.keys(words).filter((n) => !(L[n] && L[n].switch)).map((n) => words[n]).filter(Boolean);
    return at.length ? 'at ' + at.join(' and ') : '';
  };
  // Every recipe run the project keeps: the state carries the newest 12, so from 12 on the whole list is fetched (GET
  // /recipe-runs), once for each change of the newest. {list, whole: false while the whole list is still coming}
  QA.recipeRunsAll = (st) => {
    const runs = st.recipeRuns || [];
    if (runs.length < 12) return { list: runs, whole: true };
    const last = runs[runs.length - 1] || {}, key = (st.project ? st.project.path : '') + '|' + last.id + '|' + (last.finished || '') + '|' + (last.state || '');
    const A = QA.S.rrAll;
    if (A && A.key === key && A.list) return { list: A.list, whole: true };
    if (!A || A.key !== key) {
      QA.S.rrAll = { key, list: null };
      QA.get('/api/v1/recipe-runs').then((x) => { const cur = QA.S.rrAll; if (cur && cur.key === key) { cur.list = (x && x.recipeRuns) || []; QA.render(); } }).catch(() => null);
    }
    return { list: runs, whole: false };
  };
  // The rounds of a run at every level in turn, each kept as a recipe run of its own under the job that ran them, in
  // order: {jid, rounds, of, active, job: the series' job while the state has it}
  const seriesOf = (st, job, kept) => {
    const jid = job && job.series ? job.id : kept && kept.series ? kept.job : null;
    if (!jid) return null;
    const rounds = QA.recipeRunsAll(st).list.filter((x) => x.job === jid && x.series).sort((a, b) => a.series.index - b.series.index);
    const mine = job && job.id === jid ? job : null;
    return { jid, rounds, of: mine && mine.series ? mine.series.of : kept.series.of, active: !!mine && QA.jobActive(mine), job: mine };
  };
  // How a round ended, as the series' summary counts it, in the words of the round's own mark: couldn't run through (not
  // one step could), done with steps that didn't run ("1 done (2 of 3 ran)", those rounds' steps counted together),
  // cancelled; else by its verdicts (stopped at a failed step counts as failed)
  const ROUND_WORDS = { passed: 'passed', failed: 'failed', ran: 'ran through', part: 'done', couldnt: 'couldn’t run through', cancelled: 'cancelled' };
  const roundOf = (x) => {
    const k = counted(x.steps);
    return x.state === 'failed' ? 'couldnt' : x.state === 'done' && k.ran < k.of ? 'part' : x.state === 'cancelled' ? 'cancelled' : x.failed > 0 || x.state === 'stopped' ? 'failed' : x.passed > 0 ? 'passed' : 'ran';
  };
  QA.seriesWords = (rounds, of) => {
    const n = {}, part = { ran: 0, of: 0 };
    rounds.forEach((x) => { const k = roundOf(x); n[k] = (n[k] || 0) + 1; if (k === 'part') { const c = counted(x.steps); part.ran += c.ran; part.of += c.of; } });
    const parts = ['passed', 'failed', 'ran', 'part', 'couldnt', 'cancelled'].filter((k) => n[k]).map((k) => n[k] + ' ' + ROUND_WORDS[k] + (k === 'part' ? ' (' + part.ran + ' of ' + part.of + ' ran)' : ''));
    return rounds.length + ' round' + (rounds.length === 1 ? '' : 's') + (of > rounds.length ? ' of ' + of : '') + (parts.length ? ': ' + parts.join(', ') : '');
  };
  // The left list's line for Recipes: the recipe, its round while a series runs, the step; once ended a series' summary,
  // led by how it ended when that isn't a plain done ("done, 5 of 6 ran · 3 rounds: …"), a single run's state when it
  // didn't run through, else its verdicts
  // (0.52.0) the step running, in words: "step 4 of 10, Response at 1 W: Running"; a rest "step 7 of 10, Rest, the outputs
  // silent: resting, 1 min 20 s left"
  QA.liveStep = (job, noTime) => {
    const p = job.progress || {}, at = QA.stepOf(job), pr = p.recipe || {};
    if (p.measurement === 'rest') return 'step ' + at.k + ' of ' + at.n + (pr.stepName ? ', ' + pr.stepName : '') + ': resting' + (p.rest && !noTime ? ', ' + QA.restLeft(p.rest.left) + ' left' : '');
    const S = QA.STEP_STATUS[job.state === 'waiting' ? 'waiting for you' : 'running'];
    return 'step ' + at.k + ' of ' + at.n + (pr.stepName ? ', ' + pr.stepName : '') + ': ' + S.word;
  };
  QA.restLeft = (s) => { const t = Math.max(0, Math.ceil(+s || 0)), mm = Math.floor(t / 60), ss = t % 60; return mm ? mm + ' min' + (ss ? ' ' + ss + ' s' : '') : ss + ' s'; };
  QA.recipeLine = (st) => {
    const { job, kept } = QA.recipeShown(st);
    if (job && QA.jobActive(job)) return job.recipe.name + (job.series && job.series.of > 1 ? ' · round ' + (job.series.index + 1) + ' of ' + job.series.of : '') + ' · ' + QA.liveStep(job);
    const r = kept || job;
    if (!r) return '';
    const name = kept ? kept.name : job.recipe.name, state = kept ? kept.state : job.state;
    const se = seriesOf(st, job, kept);
    if (se && se.rounds.length) { const e = se.active ? null : seriesEnd(se); return name + ' · ' + (e && e.tone !== 'ok' ? e.words + ' · ' : '') + QA.seriesWords(se.rounds, se.of); }
    // (the fix round) a run whose every ticked step ran to its end: its verdicts; else how it ended and the table's end
    // line, every row counted once (never a count of the steps the table doesn't show as rows)
    const steps = shownSteps(job, kept), { ran, of } = counted(steps), verdicts = verdictWords(steps);
    if (state === 'done' && ran >= of) return name + ' · ' + (verdicts || QA.totalsLine(steps));
    return name + ' · ' + (STATE_WORDS[state] || state || 'done') + ' · ' + QA.totalsLine(steps);
  };
  // The left list's mark beside Recipes for the run on show once it ended: green Done only when every step it was to run
  // ran, else amber (done with some that couldn't run, stopped, cancelled, couldn't run through); none while it runs
  QA.recipeMark = (st) => {
    const { job, kept } = QA.recipeShown(st);
    if ((job && QA.jobActive(job)) || (!kept && !job)) return null;
    const se = seriesOf(st, job, kept);
    if (se && se.rounds.length) return se.active ? null : seriesEnd(se);
    const k = counted(shownSteps(job, kept));
    return QA.runEnd(kept ? kept.state : job.state, k.ran, k.of);
  };
  // Where a step the series runs once ran, or will run, as its muted row says in the table of another round (R3): "ran
  // once, in round 1"; "runs once, after the rounds" (one that changes the bench, or drives the device to its limits,
  // runs after the last round's own steps); "was to run once, in round 1: couldn't run there". From the kept run of the
  // round that runs it, when there is one. After the rounds as the series says it (the step's after, or the job's
  // series.once); a record that doesn't say (one kept before it did) is read by its round: the last round's, or past it.
  // While the series runs, the job's own plan is the newer word: a step a stopped round handed on runs where series.once
  // now says, whatever a round kept before said; once the series has ended, the kept rounds say where it ran.
  const onceWords = (x, se) => {
    const of = se ? se.of : 0, live = se && se.job && QA.jobActive(se.job) && se.job.series && x.i !== undefined ? onceAt(se.job.series.once, x.i) : null;
    const r = live ? live.round : x.round;
    if (r === null || r === undefined) return 'runs once in the series';
    const says = se && se.rounds.some((y) => (y.steps || []).some((z) => typeof z.after === 'boolean'));     // its records say after where it is
    const after = live && typeof live.after === 'boolean' ? live.after : typeof x.after === 'boolean' ? x.after : says ? false : of > 1 && r >= of - 1;
    const where = after ? 'after the rounds' : 'in round ' + (r + 1);
    const rec = se ? se.rounds.find((y) => y.series && y.series.index === r) : null, there = rec && rec.steps && x.i !== undefined ? rec.steps[x.i] : null;
    if (there && there.state === 'failed') return 'was to run once, ' + where + ': couldn’t run there';
    return (there && (there.state === 'done' || there.state === 'cancelled') ? 'ran once, ' : 'runs once, ') + where;
  };
  const stepResult = (x, se) => (x.state === 'failed' ? x.why || x.summary || ''
    : x.state === 'once' ? onceWords(x, se)
      : x.state === 'cancelled' ? (x.summary ? x.summary + ' · ' : '') + 'cut short by a cancel: no verdict' : x.summary || '');
  // A round's words in the rounds' pulldown: its level, and how it ended unless it ran through ("· done, 1 of 2 ran")
  const roundOption = (x) => {
    const k = counted(x.steps), e = QA.runEnd(x.state, k.ran, k.of);
    return passWords(null, x) + (e.tone === 'ok' ? '' : ' · ' + e.words);
  };
  // (0.52.0) The Test sequences page's table: a row per step with its tick (Enable), its result's headline and its
  // status. It shows the sequence running; with none running, the sequence last opened (a card's Steps, the left list)
  // when another's run is on show, else the last run. The ticks are the project's for the next run, taken while
  // nothing runs (PUT /recipes/{id}/steps); a step that uses a step turned off is turned off with it, said in a notice
  // with Undo. While a step runs: Abort this step (a rest: Skip this rest) beside Stop the sequence. Once it ended: its
  // total in a line, why it ended early, and Run again what failed.
  const tickNotice = (rid) => {
    const n = QA.S.ui.tickNotice;
    if (!n || n.rid !== rid) return '';
    return `<div class="hint warn rr-notice" role="status"><span class="grow">${esc(n.text)}</span><button type="button" class="small-btn" data-act="step-undo" title="Puts every tick back as it was before">Undo</button><button type="button" class="small-btn" data-act="step-notice-close" title="Close this notice">Close</button></div>`;
  };
  const stepOffNow = (st, rid) => ((st.recipeOff || {})[rid] || []);
  QA.recipeRunCard = (st) => {
    const now = QA.recipeShown(st, true);
    if (!now.job && !now.kept && !now.fresh) return '';
    // a series: the round picked from its pulldown, else the one running, else the one the job kept last
    const se = now.fresh ? null : seriesOf(st, now.job, now.kept);
    const picked = se ? se.rounds.find((x) => x.id === QA.S.ui.roundPick) || null : null;
    let job = now.job, kept = now.kept;
    if (picked) { kept = picked; if (se.active) job = null; }
    const live = !!job && QA.jobActive(job), running = live || !!(se && se.active);
    const fresh = now.fresh;
    const rid = fresh ? fresh.id : kept ? kept.recipe : job.recipe.id, R = QA.recipeOf(rid);
    const name = fresh ? fresh.name : kept ? kept.name : job.recipe.name, state = fresh ? '' : kept ? kept.state : job.state;
    const shown = {}, gone = {};
    (st.runs || []).forEach((x) => { shown[x.id] = true; });
    (st.trash || []).forEach((x) => { gone[x.id] = true; });
    const opens = (x) => !!x.runId && (shown[x.runId] || (!x.trashed && !gone[x.runId]));    // the state lists the newest 60: an older run opens too
    // a step's status: one word and a colour (QA.STEP_STATUS); a pass inside its margin, or on one channel only, says so
    const mark = (x) => {
      if (x.state === 'once') return '<span class="muted">—</span>';
      const s = x.now ? (job.state === 'waiting' ? 'waiting for you' : 'running') : QA.statusOf(x);
      if (s === 'passed' && x.marginal) return QA.statusTag(s, 'marginal', 'warn', 'It passed, inside its margin');
      if (s === 'passed' && x.ungraded) return QA.statusTag(s, 'on ' + ['L', 'R'].filter((c) => !(c in x.ungraded)).join('') + ' only', null, Object.keys(x.ungraded).sort().map((c) => x.ungraded[c]).join(' '));
      return QA.statusTag(s);
    };
    // a step's name opens its run while the run is in the project; a run since put in the trash is said, not linked.
    // A number keeps its unit: a narrow cell wraps between words, never between "1" and "W".
    // It opens as it was measured, the page's settings left as they are. Its page shows the grade saved with the run, as its card does (0.44.0); a regrade there is the page's alone
    const nameOf = (x) => (opens(x) ? `<button type="button" class="linklike" data-act="step-open" data-id="${esc(x.runId)}" title="Show this step’s run as it was measured, with the grade it was given"><b>${esc(QA.unitsWhole(x.name))}</b></button>`
      : `<b>${esc(QA.unitsWhole(x.name))}</b>` + (x.runId && (x.trashed || gone[x.runId]) ? ' <span class="muted">(its run is in the trash)</span>' : ''));
    // the warnings a step's run carries, as a tag after its result, their words in its title (open the run for them)
    const warned = (x) => {
      const cs = x.now ? [] : x.checks || [];
      if (!cs.length) return '';
      const bad = cs.some((c) => c.level === 'bad');
      return ` <span class="status-tag" style="background: var(--${bad ? 'danger' : 'warn'}-weak); color: var(--${bad ? 'danger' : 'warn'})" title="${esc(cs.map((c) => c.text).join(' '))}">${cs.length} warning${cs.length === 1 ? '' : 's'}</span>`;
    };
    const uo = fresh ? stepOffNow(st, fresh.id) : [];
    // (a rest runs before the next step that runs, and not at all where that step is turned off)
    const offF = (i) => { const x = (fresh.steps || [])[i] || {}; return !!x.off || uo.indexOf(i) >= 0; };
    const nextOff = (i) => { const fs = fresh.steps || []; for (let k = i + 1; k < fs.length; k++) if (fs[k].meas !== 'rest') return offF(k); return true; };
    const steps = fresh ? (fresh.steps || []).map((x, i) => ({ i, name: x.name, meas: x.meas, load: x.load, rest: x.meas === 'rest' ? (x.seconds || 120) : null,
      status: x.meas === 'rest' ? (nextOff(i) ? 'turned off' : 'not run yet') : !offF(i) ? 'not run yet' : 'turned off',
      why: x.meas === 'rest' ? (nextOff(i) ? 'The step after it is turned off.' : '') : x.off ? 'Turned off by a choice of the sequence, on its card.' : uo.indexOf(i) >= 0 ? 'You turned it off.' : '', off: !!x.off }))
      : shownSteps(job, kept);
    const restNow = live && job.progress && job.progress.measurement === 'rest' ? job.progress.rest : null;
    // the result: the step's headline only (its whole result is a click away, on its page); why, where it didn't run
    // through; the step running, how far it is; a rest counting down, with Skip
    const result = (x) => {
      if (x.rest && restNow && restNow.step === x.i) return `<span class="num">${esc(QA.restLeft(restNow.left))} left of ${esc(QA.restLeft(restNow.seconds))}, the outputs silent</span>`;     // (Skip this rest: in the card's head)
      if (x.rest) { const rs = QA.statusOf(x) === 'rested'; return esc((rs ? 'Rested ' : 'Rests ') + QA.restLeft(x.rest) + ', the outputs silent' + (x.why && !rs ? ' · ' + x.why : '')); }
      if (x.now) return esc(job.state === 'waiting' ? 'Waiting for you at the bench' : QA.progressWords(job.progress) || 'Running');
      if (x.state === 'once') return esc(QA.unitsWhole(stepResult(x, se)));
      const s = QA.statusOf(x), head = x.summary ? QA.headlineOf(x.summary) : x.headline || '';
      if (s === 'aborted') return esc(QA.unitsWhole([head, x.why || 'The sequence was stopped during this step.'].filter(Boolean).join(' · ')));
      if (s === "couldn't run" || s === 'skipped' || s === 'turned off') return `<span class="${s === "couldn't run" ? '' : 'muted'}">${esc(QA.unitsWhole(x.why || x.summary || ''))}</span>`;
      if (s === 'failed' && x.why && (x.incomplete || x.aborted)) return esc(QA.unitsWhole([head, x.why].filter(Boolean).join(' · '))) + warned(x);
      // why it has no verdict: the API's own words (no limit, limits off, not judged and its cause), else from what it saved
      const said = x.noVerdict || (s === 'measured' || s === 'not judged' ? x.why : '');
      const no = s === 'measured' || s === 'not judged' ? (said || (x.limitsOff && x.graded !== false ? 'No verdict: limits were off.' : x.graded === false ? 'No verdict: limits are off for this step.'
        // (0.52.0) a limit in force that could not judge a channel: said with its words, never "no limit"
        : x.ungraded ? 'Not judged: ' + ['L', 'R'].filter((c) => x.ungraded[c]).map((c) => QA.plainWhy(x.ungraded[c])).reduce((a, w) => (a ? a + (/[.!?]$/.test(a) ? ' ' : '. ') : '') + w, '') : s === 'not judged' ? 'Not judged.' : 'No verdict: no limit.')) : '';
      return esc(QA.unitsWhole(head)) + (no ? ` <span class="muted">· ${esc(no)}</span>` : '') + warned(x);
    };
    // the ticks: the project's for the next run of this sequence, changed while nothing runs; a rest has none (it runs
    // before the step after it); a step a choice of the sequence turns off, and one whose step it uses is off, can't be ticked
    const offNow = stepOffNow(st, rid), uses = (i) => ((((R || {}).steps || [])[i] || {}).uses || []);
    const busyNow = QA.jobActive(st.job);
    const tick = (x) => {
      if (x.rest || x.meas === 'rest') return '<span class="muted rr-tick-none" title="A timed rest runs before the step after it, and not at all when that step is turned off">·</span>';
      if (!R || (kept && kept.recipe !== rid)) return '';
      const rs = (R.steps || [])[x.i] || {};
      const sw = !!rs.off, off = offNow.indexOf(x.i) >= 0, needs = uses(x.i).filter((k) => offNow.indexOf(k) >= 0);
      const why = busyNow ? 'A sequence is running: ticks are changed between runs' : sw ? 'A choice of the sequence turns this step off (on its card)'
        : needs.length && off ? 'It uses the result of step ' + needs.map((k) => k + 1).join(' and ') + ', which is turned off: tick that step first' : '';
      return `<input type="checkbox" class="rr-tick" data-act="step-tick" data-id="${esc(rid)}" data-i="${x.i}" ${!off && !sw ? 'checked' : ''} ${why ? 'disabled' : ''} aria-label="${esc('Run step ' + (x.i + 1) + ', ' + x.name)}" title="${esc(why || (off ? 'Turned off: tick to run it' : 'Runs in the next run: untick to leave it out'))}">`;
    };
    // every step of the recipe has its row in every round, so the recipe keeps its shape: one the series runs once, in
    // another round, is a muted row saying where (R3)
    const rows = steps.map((x, i) => `<div class="table-row rr${x.now || (x.rest && restNow && restNow.step === x.i) ? ' current' : ''}${x.state === 'once' ? ' once' : ''}${QA.statusOf(x) === 'turned off' ? ' off' : ''}"><span class="rr-tick-c">${tick(x)}</span><span class="num muted rr-n">${i + 1}</span><span class="rr-name">${nameOf(x)}</span><span class="rr-meas">${esc(x.rest || x.meas === 'rest' ? 'Timed rest' : QA.titles[x.meas] || x.meas)}</span>`
      + `<span class="num rr-load">${x.load ? esc(x.load + ' Ω') : ''}</span><span class="num rr-res">${result(x)}</span><span class="rr-out">${x.rest && restNow && restNow.step === x.i ? QA.statusTag('running') : mark(x)}</span></div>`).join('');
    const k = counted(steps);
    const end = live || fresh ? null : QA.runEnd(state, k.ran, k.of);
    const started = fresh ? '' : kept ? kept.started : job.created;
    const when = (iso) => (iso ? (QA.fmtDay(iso) + ' ' + time(iso)).replace(/ /g, ' ') : '');     // never split between the date and the time
    // what the table shows: its level (and round), how far it got, when; how it ended is its mark ("Done, 6 of 8 ran")
    const verdicts = verdictWords(steps);
    const at = live ? QA.stepOf(job) : null;
    // (ended: the run's own line under the head counts every step, so the head says its level and when)
    const willRun = steps.filter((x) => QA.statusOf(x) !== 'turned off').length;
    const stepLine = !live && !fresh && !se ? '' : fresh ? 'not run in this project yet · ' + willRun + ' of its ' + steps.length + ' steps to run' : live ? 'step ' + at.k + ' of ' + at.n
      : state === 'done' ? [k.couldnt ? k.couldnt + ' couldn’t run' : '', verdicts].filter(Boolean).join(' · ') || (k.ran < k.of ? k.ran + ' of ' + k.of + ' steps run' : k.of + ' step' + (k.of === 1 ? '' : 's') + ' run')
        : k.ran + ' of ' + k.of + ' steps run' + (k.couldnt ? ', ' + k.couldnt + ' couldn’t run' : '') + (verdicts ? ' · ' + verdicts : '');
    let head = [fresh ? '' : passWords(job, kept), stepLine, live || fresh ? '' : (now.job ? '' : 'the last sequence run here · ') + when(started)].filter(Boolean).join(' · '), roundsRow = '';
    let headTag = QA.endTag(end);
    if (se) {
      // the series in one line, then the rounds by a pulldown, which switches the table to that round's kept run
      const first = se.rounds[0];
      head = se.active ? passWords(se.job, null) + ' · step ' + QA.stepOf(se.job).k + ' of ' + QA.stepOf(se.job).n + (se.rounds.length ? ' · so far ' + QA.seriesWords(se.rounds, 0) : '')
        : QA.seriesWords(se.rounds, se.of) + ' · ' + (now.job ? '' : 'the last sequence run here · ') + when(first ? first.started : started);
      headTag = se.active || !se.rounds.length ? '' : QA.endTag(seriesEnd(se));
      const opts = se.rounds.map((x) => ({ v: x.id, t: roundOption(x) }));
      const cur = se.job && !se.rounds.some((x) => x.id === se.job.recipe.run) ? se.job : null;      // the round running, or ended and not kept yet
      if (cur) opts.push({ v: 'now', t: passWords(cur, null) + ' · ' + (STATE_WORDS[cur.state] || cur.state) });
      const sel = picked ? picked.id : cur && (se.active || !now.kept) ? 'now' : kept ? kept.id : '';
      roundsRow = opts.length > 1 ? `<div class="rr-rounds"><select class="rr-round" data-ui-select="roundPick" aria-label="The round the table shows" title="Each round is saved as a sequence run of its own: choose which the table shows">${opts.map((o) => `<option value="${esc(o.v)}"${o.v === sel ? ' selected' : ''}>${esc(o.t)}</option>`).join('')}</select>`
        + (live ? '' : QA.endTag(end) + `<span class="muted num rr-round-line">${esc([stepLine, when(started)].filter(Boolean).join(' · '))}</span>`) + '</div>' : '';
    }
    // the end: every step's status counted in a line, why it ended early, and the steps to run again (those that failed,
    // couldn't run or were aborted, with the steps that use their results; the run adds the steps they use themselves)
    let endBlock = '';
    const ended = !running && !fresh;
    if (ended) {
      // why it ended early, in the stop's own words ("Stopped at step 4: …"), then every row counted once
      const whyEnd = (kept && kept.endedWhy) || (job && job.recipe && job.recipe.endedWhy) || '';
      const again = steps.filter((x) => !x.rest && ['failed', "couldn't run", 'aborted'].indexOf(QA.statusOf(x)) >= 0).map((x) => x.i);
      const deps = ((R || {}).steps || []).map((x, i) => ({ i, uses: x.uses || [] }));
      const more = [];
      for (let grew = true; grew;) {                  // the steps that use their results, through a chain too
        grew = false;
        deps.forEach((d) => { if (again.indexOf(d.i) < 0 && more.indexOf(d.i) < 0 && d.uses.some((u) => again.indexOf(u) >= 0 || more.indexOf(u) >= 0)) { more.push(d.i); grew = true; } });
      }
      const list = again.concat(more).sort((a, b) => a - b);
      const nums = (xs) => (xs.length > 1 ? xs.slice(0, -1).join(', ') + ' and ' + xs[xs.length - 1] : String(xs[0]));
      const can = R && !QA.jobActive(st.job) && st.analyzer && st.analyzer.connected;
      // a run whose sequence was edited since (its steps no longer match by place, measurement and name) is not run again
      // from here: which steps those were is no longer sure
      const cur = (R || {}).steps || [], written = kept && kept.written;
      const edited = !!R && !!kept && (kept.steps.length !== cur.length || kept.steps.some((x, i) => x.meas !== (cur[i] || {}).meas)
        || (Array.isArray(written) && written.some((w, i) => w !== ((cur[i] || {}).nameTpl || (cur[i] || {}).name))));
      const rerun = !list.length || !R || se ? '' : edited ? '<span class="muted rr-why">This sequence was edited since this run, so its steps can’t be run again from here: run it from its card.</span>'
        : `<button type="button" class="small-btn" data-act="recipe-rerun" data-id="${esc(rid)}" data-steps="${list.join(',')}" ${can ? '' : 'disabled'} title="${esc(can ? 'Runs again the steps that failed, could not run or were aborted, with the steps they depend on. The Run sheet opens as for a first run.' : 'Something is running, or the analyzer isn’t connected')}">Run step${list.length > 1 ? 's ' : ' '}${esc(nums(list.map((x) => x + 1)))} again</button>`;
      endBlock = `<div class="rr-summary">${whyEnd ? `<span class="rr-why">${esc(whyEnd)}</span>` : ''}<b class="rr-total">${esc(QA.totalsLine(steps))}</b>${rerun}</div>`;
    }
    // a report of what the table shows, or of the whole series
    const report = !running && kept ? `<button type="button" class="small-btn" data-act="recipe-report" data-run="${esc(kept.id)}"${se ? ` data-series="${esc(se.jid)}"` : ''} title="${se ? 'A PDF of this round, or of the whole series' : 'A PDF of this sequence run'}: its steps’ runs, grouped under it">Report this run</button>` : '';
    const abort = live ? QA.stepButtons(job) : '';
    const runIt = !running && R ? `<button type="button" class="small-btn" data-act="recipe-run" data-id="${esc(rid)}" ${QA.jobActive(st.job) || !(st.analyzer && st.analyzer.connected) ? 'disabled' : ''} title="Runs the ticked steps, through the Run sheet; the levels are those on its card">Run</button>` : '';
    const notes = [];
    [job && (job.recipe.note || job.error), now.job && now.job !== job && (now.job.recipe.note || now.job.error), kept && kept.note].forEach((n) => { if (n && notes.indexOf(n) < 0 && !(ended && n === ((kept && kept.endedWhy) || (job && job.recipe.endedWhy)))) notes.push(n); });
    return `<section class="card recipe-run" id="recipeRun"><div class="card-head"><h2 class="hd"><b>${esc(name)}</b></h2>${headTag}<span class="muted num rr-head">${esc(head)}</span><span class="grow"></span>${running ? abort + '<button type="button" class="small-btn" data-act="stop" title="Ends the whole sequence, the outputs silent">Stop the sequence</button>' : runIt + report}</div>`
      + roundsRow + endBlock + tickNotice(rid)
      + `<div class="table-head rr"><span class="rr-tick-c" title="Each step runs in the next run while ticked">Run</span><span class="rr-n"></span><span class="rr-name">Step</span><span class="rr-meas">Measurement</span><span class="rr-load">Load</span><span class="rr-res">Result</span><span class="rr-out">Status</span></div>${rows}`
      + notes.map((n) => `<div class="hint warn" style="padding: 8px 12px">${esc(n)}</div>`).join('') + `</section>`;
  };
  // Whether a step's name already says the load it connects ("1 kHz into 33 Ω at …"): the card then doesn't repeat it
  QA.namesLoad = (name, ohms) => {
    const t = String(name || '').replace(/\u00a0/g, ' ');
    return [ohms + ' Ω', ohms + 'Ω', QA.ohms(+ohms)].some((x) => x && t.indexOf(String(x).replace(/\u00a0/g, ' ')) >= 0);
  };
  function recipes() {
    const st = QA.S.server, all = st.recipes || [], ui = QA.S.ui;
    const job = st.job && st.job.kind === 'recipe' ? st.job : null;
    const busy = QA.jobActive(st.job) || !!st.live;
    // the run on show: the job's while it runs; once it ended, its kept recipe run (the job's only until that is kept);
    // else the project's last. One way of drawing it, whichever it is.
    const runCard = QA.recipeRunCard(st);
    const dut = st.settings.session.dut;
    const baselineLine = (st) => {
      const b = st.baseline, lr = (o) => ['L', 'R'].map((c) => (o && o[c] !== null && o[c] !== undefined ? m(o[c], 1) : '—')).join(' / ');
      if (!b) return `<p class="muted rc-baseline"><b style="font-weight: 600">Baseline:</b> none saved at this sample rate and wiring. Run this once on the loopback and later results say how far above the analyzer’s own they stand. ${QA.infoBtn('baseline', 'About the baseline')}</p>`;
      return `<p class="rc-baseline"><b style="font-weight: 600">Baseline</b> saved ${esc(QA.fmtDay(b.at, true))}${b.demo ? ' (simulated)' : ''}: noise <span class="num">${lr(b.noise)}</span> dBV on the 0 dBV range, THD+N <span class="num">${lr(b.thdn)}</span> dB at 0 dBV · ${b.rate / 1000} kHz, ${esc(b.wiring)} ${QA.infoBtn('baseline', 'About the baseline')} <button type="button" class="link" data-act="baseline-forget"${QA.jobActive(st.job) ? ' disabled title="Wait for the job running now"' : ' title="Forget this baseline: results stop being set against it"'}>Forget</button></p>`;
    };
    const everyOf = QA.everyOf;
    // a template's {level} as "every level" for the level run at every entry, the others at their picks
    const atEvery = (tpl, ev, words) => String(tpl).replace(/\{([A-Za-z0-9_]+)\}/g, (x, n) => (n === ev ? 'every level' : words && typeof words[n] === 'string' ? words[n] : x));
    // a recipe's about in one line: its first sentence, or where that runs long its first clause; the rest beside its
    // needs and steps
    const aboutLine = (t) => {
      let [one, rest] = QA.firstSentence(t, 20);
      if (one.length > 160) { let k = one.indexOf(': '); if (!(k >= 20 && k <= 200)) k = one.lastIndexOf(', ', 160); if (k >= 20) { const r2 = one.slice(k + 2); rest = r2.charAt(0).toUpperCase() + r2.slice(1) + (rest ? ' ' + rest : ''); one = one.slice(0, k) + '.'; } }
      return [one, rest];
    };
    const card = (r) => {
      const planned = r.kind === 'planned', own = r.kind === 'user';
      const want = (r.session || {}).dut, wrong = want && want !== dut;
      // at a level other than its default, the words are the app's for that level
      const bound = planned ? { ask: {}, recipe: null, err: null } : QA.boundFor(r), B = bound.recipe || r, ev = planned ? '' : everyOf(r);
      const evRounds = ev ? QA.seriesPreview(r, ev).rounds : 0;      // the rounds a run at every level would play here
      // in a run at every level, the level stepped through reads "every level", and one whose entry is held the same as
      // it reads as that entry's rule (same power as 8 Ω): what it comes to changes every round
      const pk = ev ? QA.levelPicks(r) : {}, words = Object.assign({}, B.levelText || r.levelText || {});
      const heldTo = Object.keys(r.levels || {}).filter((n) => {
        const c = ev && n !== ev ? (r.levels[n].choices || []).find((x) => x.id === pk[n]) : null;
        if (c && c.same === ev) words[n] = c.short || c.label;
        return !!(c && c.same === ev);
      });
      const roundTpl = (tpl) => ev && typeof tpl === 'string' && [ev].concat(heldTo).some((n) => tpl.indexOf('{' + n + '}') >= 0);
      const why = planned ? 'Not built yet' : !st.analyzer.connected ? 'Connect the analyzer first' : busy ? 'Something is running' : wrong ? (want === 'none' ? 'For cables only: set Test configuration to Loopback on the Project page' : 'Needs a device: set Test configuration to DUT on the Project page')
        : bound.ask === null ? 'Type the level first' : bound.err ? 'Choose a level the sequence can take' : '';
      // a built-in recipe with a help topic of its own (recipe_<its id>) has its (i) beside its name
      const topic = r.kind === 'builtin' ? 'recipe_' + r.id.replace(/-/g, '_') : '', info = topic && ((QA.S.help || {}).topics || {})[topic] ? QA.infoBtn(topic, 'About ' + r.name) : '';
      return `<div class="recipe-card${planned ? ' planned' : ''}${QA.S.ui.recipeFocus === r.id ? ' focus' : ''}" data-recipe="${esc(r.id)}" role="group" aria-labelledby="rc-${esc(r.id)}"><div class="rc-head"><h4 class="hd"><b id="rc-${esc(r.id)}">${esc(r.name)}</b></h4>${info}${planned ? '<span class="later-tag">Later</span>' : own ? '<span class="later-tag">Yours</span>' : ''}<span class="grow"></span><span class="muted num" style="font-size: 12px">${planned ? '' : r.steps.length + ' step' + (r.steps.length === 1 ? '' : 's')}</span></div>`
        // what it is in a line; what it needs, what to do before it starts and its steps folded under it
        + (() => {
          const [one, rest] = aboutLine(roundTpl(r.aboutTpl) ? atEvery(r.aboutTpl, ev, words) : B.about || '');
          const more = (rest ? `<p>${esc(rest)}</p>` : '') + (B.needs ? `<p class="muted"><b style="font-weight: 600">Needs:</b> ${esc(B.needs)}</p>` : '') + (B.before || r.before ? `<p class="muted"><b style="font-weight: 600">Before it starts:</b> ${esc(B.before || r.before)}</p>` : '')
            + (planned ? '' : `<ol class="rc-steps${bound.loading ? ' loading' : ''}">${(B.steps || r.steps).map((s) => { const nm = roundTpl(s.nameTpl) ? atEvery(s.nameTpl, ev, words) : s.name; return `<li>${esc(QA.unitsWhole(nm))}${s.load && !QA.namesLoad(nm, s.load) ? ' <span class="muted">· ' + esc(s.load + ' Ω') + '</span>' : ''}</li>`; }).join('')}</ol>`);
          return `<p>${esc(one)}</p>` + (more ? QA.fold('rc:' + r.id, planned ? 'More' : 'What it needs, and its steps', more, 'rc-more') : '');
        })()
        + (r.id === 'analyzer' ? baselineLine(st) : '')
        + (planned ? '' : levelChoices(r, bound))
        // with the tick on, Run says the series it starts ("Run all 3 levels": the rounds that will run), so a run at
        // every level is never started by accident from a card showing one level (R4)
        + `<div class="rc-buttons">${planned ? '' : `<button type="button" class="primary" data-act="recipe-run" data-id="${esc(r.id)}" ${why ? 'disabled' : ''} title="${esc(why || (ev && evRounds > 1 ? 'Run its steps at each level of “' + ((r.levels || {})[ev] || {}).label + '” in turn, as one job, each round saved as a run of its own; it stops to ask whatever it needs' : ev ? 'Run its steps once: every level of “' + ((r.levels || {})[ev] || {}).label + '” comes to the same here; it stops to ask whatever it needs' : 'Run its steps in order; it stops to ask whatever it needs'))}">${esc(QA.runWords(ev ? evRounds : null))}</button>`}`
        + (planned ? '' : `<button type="button" class="tool" data-act="recipe-steps" data-id="${esc(r.id)}" title="Shows its steps in the table above, each with its tick: untick a step to leave it out of the next run">Steps</button>`)
        + (planned ? '' : `<button type="button" class="tool" data-act="creator-open" data-from="${esc(r.id)}" title="Open a copy in the sequence editor, to change and save as yours: nothing is saved until you do">Copy</button>`)
        + (own ? `<button type="button" class="tool" data-act="creator-open" data-edit="${esc(r.id)}" title="Change it in the sequence editor">Edit</button>` : '')
        + (planned ? '' : `<button type="button" class="tool" data-act="recipe-export" data-id="${esc(r.id)}" title="Write it to a .json file, to save, share or import elsewhere">Export</button>`)
        + (own ? `<button type="button" class="tool${ui.recipeAsk === r.id ? ' danger' : ''}" data-act="recipe-delete" data-id="${esc(r.id)}">${ui.recipeAsk === r.id ? 'Click again to delete' : 'Delete'}</button>` : '')
        + (why && !planned ? `<span class="muted" style="font-size: 12px">${esc(why)}</span>` : '') + `</div></div>`;
    };
    const group = (title, list) => (list.length ? `<h3 class="rc-group">${esc(title)}</h3><div class="recipe-grid">${list.map(card).join('')}</div>` : '');
    const bad = st.recipeUnreadable || [];
    const unread = bad.length ? `<p class="hint warn rc-unread">Not read from the sequence folder: ${bad.map((x) => esc(x.file) + ' (' + esc(x.error) + ')').join('; ')}. ${QA.infoBtn('recipe_folder', 'About the sequence folder')}</p>` : '';
    return runCard + `<section class="card"><div class="card-head"><h2 class="hd"><b>Test sequences</b></h2>${QA.infoBtn('recipes', 'About sequences')}<span class="grow"></span>`
      + `<button type="button" class="tool" data-act="creator-open" title="A sequence of your own, in the sequence editor: every setting starts at the app’s defaults">New sequence</button>`
      + `<button type="button" class="tool" data-act="recipe-import" title="A sequence file (.json): checked, then saved as yours">Import a sequence</button>`
      + (st.recipeFolder ? `<button type="button" class="tool" data-act="recipe-folder" title="${esc(st.recipeFolder)}">Show the folder</button>` : '') + `${QA.cardLine('sequences')}</div>`
      + `<div style="padding: 4px 14px 14px"><p class="hint">After a run, every page has the settings it had before.</p>${unread}${group('Yours', all.filter((r) => r.kind === 'user'))}${group('Built in', all.filter((r) => r.kind === 'builtin'))}${group('To come', all.filter((r) => r.kind === 'planned'))}</div></section>`;
  }
  // -- the analyzer's own figures: the welcome card, the Analyzer page's section, the sheet and the readout (the owner,
  // 25 November). From GET /api/v1/analyzer/characterisation (QA.S.char); units are named by their label, never their
  // serial. The characterisation needs no project of the person's own: it runs with none open, on its own hookup.
  // the characterisation's job: the one running, else the last one, which the app keeps apart from a project's job so
  // its ending survives a project being opened (GET /state's charJob)
  QA.charJob = () => { const s = QA.S.server, j = s && s.job; return j && j.kind === 'characterise' ? j : (s && s.charJob) || null; };
  // a characterisation job on the screen it was started from: its prompt (with its choices), or how far it is
  QA.charRunning = () => {
    const j = QA.charJob();
    if (!j || !QA.jobActive(j)) return '';
    if (j.state === 'waiting' && j.prompt) return QA.waitBanner(j);
    const p = j.progress || {}, frac = QA.progressFrac(p);
    return `<div class="progress"><span class="dot live pulse"></span><b style="font-weight: 600">Characterising the analyzer</b><span class="muted num">${esc(QA.progressWords(p))}${p.n > 1 ? ' · ' + p.k + ' of ' + p.n : ''}</span><span class="track"><span class="fill" style="display: block; width: ${(100 * frac).toFixed(1)}%"></span></span><button type="button" class="small-btn" data-act="stop" data-job="${esc(j.id)}">Cancel</button></div>`;
  };
  // how the last characterisation ended, until a new run starts or it is put away: its one line and View the readout
  // Shown for the last characterisation whatever the connection, and after the window is opened again, until it is put
  // away (by its job and when it was made: kept with the window's own memory) or another run starts
  QA.charEndKey = (j) => j.id + ' ' + (j.created || '');
  // what the run itself wrote, from its result's own record (kept: {wiring, stepsRun, rates, baseline, unitLabel,
  // notSaved}): said first at its ending and at the top of its readout, so it is plain that nothing is left to save by
  // hand (the owner, 16 December 2026), and still true with another analyzer connected (the unit named by its label)
  const CH_PART = { shorted: 'the shorted inputs’ noise', loopback: 'the loopback', swap: 'the swap', 'rate-wait': 'the sample-rate settling time', polarity: 'the polarity' };
  const chList = (xs) => (xs.length > 1 ? xs.slice(0, -1).join(', ') + ' and ' + xs[xs.length - 1] : xs[0] || '');
  QA.charSavedWords = (r) => {
    const k = (r && r.kept) || {}, parts = k.stepsRun || [], b = k.baseline, out = [], ns = k.notSaved;
    const who = k.unitLabel ? 'QA403 ' + k.unitLabel : 'this analyzer';
    // with a line per rate (since 0.37.0) the lines say what was saved where: this says only for which unit, and how
    // (whatever this run saved, the 384 kHz check's part included: the ledger's own word, anySaved)
    if (r && (r.endingRates || []).length) return (k.anySaved !== undefined ? k.anySaved : (parts.length || (k.baselines || []).length)) ? `Saved for ${who} as each step finished.` : `Nothing was saved for ${who}.`;
    if (parts.length) {
      // each part at the rates this run wrote it at: the noise and the waits at those read, the rest at the rate it ran at
      const pr = k.partRates, groups = [];
      parts.forEach((x) => { const rs = pr ? pr[x] || [] : k.rates || [], key = rs.join(','); let g = groups.find((y) => y.key === key); if (!g) groups.push(g = { key, rs, parts: [] }); g.parts.push(x); });
      const said = groups.map((g) => chList(g.parts.map((x) => CH_PART[x] || x)) + (g.rs.length ? ' at ' + chRates(g.rs) : ''));
      out.push((said.length > 1 ? said.join(', and ') + ',' : said[0]) + ` of the DAC characterisation for ${k.wiring || 'unbalanced'} inputs`);
    }
    if (b) out.push(`the ${b.wiring} baseline at ${chKhz(b.rate)}${(b.flags || []).length ? ', flagged' : ''}`);
    const failed = ns && ns.part ? ` ${chCap(CH_PART[ns.part] || ns.part)} could not be saved${(ns.rates || []).length ? ' beyond ' + chRates(ns.rates) : ''}; what was saved before it stands.` : '';
    if (!out.length) return ns && (ns.rates || []).length ? `Saved for ${who}: ${CH_PART[ns.part] || ns.part} at ${chRates(ns.rates)} only, not at its other rates; what was saved before it stands.` : `Nothing was saved for ${who}.` + failed;
    return `Saved for ${who}: ` + chList(out) + '.' + failed;
  };
  QA.charEnding = () => {
    const j = QA.charJob(), ui = QA.S.ui;
    if (!j || QA.jobActive(j) || QA.charEndSeen() === QA.charEndKey(j)) return '';
    const r = (j.results || [])[0] || {};
    // a lead, then one plain line per rate (the owner, 16 December 2026: every rate's result plainly)
    const lines = r.endingRates || [];
    const lead = lines.length ? QA.charEndWords(Object.assign({}, r, { ending: r.endingLead || '' })) : '';
    const words = lead || QA.charEndWords(r) || (j.state === 'failed' ? 'The characterisation failed: ' + (j.error || '') : 'The characterisation ended.');
    const bad = lines.some((x) => /not saved|could not be read|failed|not read/.test(x.words));
    const ok = j.state === 'done' && /^Characterisation finished/.test(words) && !bad;
    const list = lines.length ? `<ul class="char-end-rates">${lines.map((x) => `<li>${esc(x.words)}</li>`).join('')}</ul>` : '';
    return `<div class="banner ${ok ? 'ok' : 'warn'} char-ending"><span class="grow"><b>${esc(QA.charSavedWords(r))}</b> ${esc(words)}${list}</span>${r.readout ? '<button type="button" data-act="char-view" data-job="' + esc(j.id) + '" aria-haspopup="dialog" title="' + esc(CH_VIEW_HOVER) + '">View characterisation results</button>' : ''}<button type="button" data-act="char-end-close">Close</button></div>`;
  };
  // The card says what is characterised and when, one item per row, grouped by input wiring, each for one sample rate
  // and saying which; one choice of wiring, a line saying what would be replaced, one Characterise button (the owner,
  // 16 December 2026: "Maybe just show what is characterized and when ... warn if they will be overwriting an older
  // saved characterization. Then simply press a characterize button")
  const CH_WIRINGS = ['unbalanced', 'balanced'];
  const chW = (w) => w[0].toUpperCase() + w.slice(1);
  const chKhz = (r) => (r / 1000) + ' kHz';
  const chRates = (rs) => (rs || []).length ? chList(rs.map((r) => String(r / 1000))) + ' kHz' : '';
  const chCap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
  const CH_FLAG = { noise: 'noise', thd: 'distortion' };
  const CH_VIEW_HOVER = 'The saved characterisation’s own figures at each sample rate, in tables';
  const chRate = (C) => C.cardRate || C.rate || 48000;
  // Every rate at a glance (the owner, 16 December 2026: "Have char run at all possible rates ... these char results
  // should be transparent and obvious to the user"): per wiring, per kind, one line per rate, each from that rate's own
  // record (the app's char_state), never another rate's
  const CH_RATES = [48000, 96000, 192000];
  const chRatesOf = (C) => C.charRates || CH_RATES;
  // one rate's line: {cls, state, lines}
  QA.charRateItem = (x) => {
    if (!x) return { cls: 'none', state: 'Not characterised', lines: [] };
    const day = x.made ? QA.fmtDay(x.made, true) : '';
    const why = (x.why || []).length ? [chCap(x.why.join('; ')) + '.'] : [];
    if (x.kind === 'analogue') {
      if (x.state === 'flagged') return { cls: 'flagged', state: `Characterised ${day}, flagged`, lines: why };
      if (x.state === 'current') return { cls: 'current', state: `Characterised ${day}`, lines: [] };
      return { cls: 'none', state: 'Not characterised', lines: [] };
    }
    // (a wiring this version cannot characterise: none since 0.51.0)
    if (x.state === 'notBuilt') return { cls: 'notBuilt', state: 'Not supported in this version', lines: [`DAC results with ${x.wiring || 'these'} inputs are shown but not judged.`], info: true };
    // (what a record not whole holds is not said here: a stored record can't tell a stopped run's from an earlier
    // version's copy; a run's own ending says, a line per rate, what it saved)
    if (x.state === 'partial') return { cls: 'none', state: 'Not characterised', lines: [] };
    if (x.state === 'outOfDate') return { cls: 'outOfDate', state: `Characterised ${day}, out of date`, lines: why.concat(['DAC results at this rate are not judged until it is characterised again.']), view: true };
    if (x.state === 'current' || x.state === 'skipped') return { cls: x.state, state: `Characterised ${day}`, lines: x.short ? [x.short] : [], view: true };
    return { cls: 'none', state: 'Not characterised', lines: [] };
  };
  // the 384 kHz line: the analyzer never plays there, so what is read there is the 384 kHz capture check's own
  QA.char384Item = (c) => {
    if (!c) return { cls: 'none', state: 'Not checked', lines: [] };
    const part = (k) => (c.parts || []).find((p) => p.key === k) || {};
    const q = part('quiet'), d = part('dac'), lines = [];
    let out;
    if (c.available) out = { cls: 'current', state: `Check passed ${QA.fmtDay(c.checkedAt, true)}` };
    else if (c.failed) {
      const p = part(c.failed.part);
      out = { cls: 'failed', state: `Failed ${QA.fmtDay(p.made, true)}` };
      lines.push((p.name ? p.name + ': ' : '') + c.failed.words + '.');
    } else if (q.state === 'notJudged' || d.state === 'notJudged') {
      out = { cls: 'none', state: 'Not judged', dac: q.state !== 'notJudged' };
      lines.push(/repeat the DAC check$/.test(c.words || '') ? 'Part 2 of 2 (with a DAC) uses levels from the DAC check, and part of a recording in that check may be missing. Run DAC: device and path again, then this part.'
        : `Part ${q.state === 'notJudged' ? '1 of 2 (nothing playing)' : '2 of 2 (with a DAC)'}: part of a recording may be missing. Run it again. Closing other programs may help.`);
    } else if (q.state === 'otherFirmware' || d.state === 'otherFirmware') {
      out = { cls: 'outOfDate', state: 'Checked with other firmware' };
      lines.push('It counts as not checked: characterise again.');
    } else if (q.state === 'passed' && d.state === 'none') {
      out = { cls: 'none', state: 'Part 2 not run', dac: true };
      lines.push(`Part 1 of 2 (nothing playing) passed ${QA.fmtDay(q.made, true)}. Part 2 needs a DAC attached and set up.`);
    } else if (q.state === 'none' && d.state === 'passed') {
      out = { cls: 'none', state: 'Part 1 not run' };
      lines.push(`Part 2 of 2 (with a DAC) passed ${QA.fmtDay(d.made, true)}. Part 1 is a tick in Characterise, with the inputs shorted.`);
    } else {
      out = { cls: 'none', state: 'Not checked' };
      lines.push('Part 1 of 2 (nothing playing) is a tick in Characterise, with the inputs shorted.', 'Part 2 of 2 (with a DAC) runs from the 384 kHz check on the Analyzer page.');
    }
    // (once both parts have passed: what the check got the person; else the capture-only line)
    lines.push(c.available ? '384 kHz · capture only can be chosen ' + (QA.place() ? 'as a project’s sample rate' : 'in the sample-rate bar') + '. DAC results at 384 kHz are not judged. The analyzer does not play at 384 kHz, so it cannot be characterised at that rate.'
      : c.notJudged || 'Capture only: the analyzer does not play at 384 kHz, so it cannot be characterised at this rate.');
    return Object.assign(out, { lines, topic: 'char_384', figures: (c.parts || []).some((p) => p.state !== 'none') });
  };
  // one line: the rate on the left, its state on the right or, where the column is too narrow for both, on the line
  // under it; its reasons muted under the state
  const chLine = (x, key, label, readOnly, extra) => `<li class="char-item char-${esc(x.cls)}" data-item="${esc(key)}"><div class="char-item-row"><span class="char-item-name num">${esc(label)}${x.topic && !readOnly ? QA.infoBtn(x.topic, 'About ' + label, { name: label }) : ''}</span>`
    + `<span class="char-item-state">${esc(x.state)}${x.info && !readOnly ? QA.infoBtn('char_balanced', 'Why these DAC results are not judged') : ''}</span></div>`
    + x.lines.map((l) => `<div class="char-item-sub">${esc(l)}</div>`).join('') + (readOnly ? '' : extra || '') + '</li>';
  // the noise correlated between the two inputs, for DAC measurements of one wiring: its name with its (i), what it is in a
  // line, and a line of figures per rate from that rate's own record, or why there is none, with its notes under it (a
  // range with no figure, a line left out, a part in quadrature); no verdict. What is the same at every rate is said once
  const chShared = (C, w) => {
    const by = (C.sharedNoise || {})[w] || {}, rs = Object.keys(by).map(Number).filter((r) => by[r]).sort((a, b) => a - b);
    if (!rs.length) return '';
    const all = (r) => [by[r].words].concat(by[r].notes || []), same = rs.length > 1 && rs.every((r) => all(r).join('\n') === all(rs[0]).join('\n'));
    const line = (label, r) => `<div class="char-shared-line"><span class="num">${esc(label)}</span><span>${all(r).map((x, i) => `<span class="char-shared-${i ? 'note' : 'fig num'}">${QA.keepUnits(esc(x))}</span>`).join('')}</span></div>`;
    return `<li class="char-shared"><div class="char-item-name"><span data-term="name">Correlated input noise</span>${QA.infoBtn('char_shared', 'About the correlated input noise')}</div>`
      + QA.sayLine((QA.terms.rows || {}).charShared) + (same ? line(chRates(rs), rs[0]) : rs.map((r) => line(chKhz(r), r)).join('')) + '</li>';
  };
  // one kind of one wiring: its name (with its (i)) and a line per rate
  const chKind = (C, w, kind, readOnly) => {
    const rows = (((C.chars || {})[w] || {})[kind]) || [];
    const name = kind === 'analogue' ? 'For analogue measurements' : 'For DAC measurements';
    const topic = kind === 'analogue' ? 'char_analogue' : 'char_dac';
    const about = kind === 'analogue' ? 'About the baseline' : 'About the characterisation for DAC measurements';
    // (the characterisation's results, under the lines of the rates they are for and above the 384 kHz line, whose own
    // button is inside it)
    // (each wiring's own: its button opens that wiring's figures)
    const view = kind === 'dac' && !readOnly && rows.some((x) => QA.charRateItem(x).view) ? `<li class="char-view-row"><button type="button" class="tool char-view-btn" data-act="char-view" data-wiring="${esc(w)}" aria-haspopup="dialog" title="${esc(CH_VIEW_HOVER)}">View characterisation results</button></li>` : '';
    const shared = kind === 'dac' && !readOnly ? chShared(C, w) : '';
    let lines;
    if (kind === 'dac' && rows.length && rows.every((x) => x.state === 'notBuilt')) {
      lines = chLine(QA.charRateItem(rows[0]), w + '|dac', chRates(rows.map((x) => x.rate)), readOnly) + shared + view;
    } else {
      // a reason the same at every rate is said once, under them, not three times
      const items = rows.map(QA.charRateItem), same = items.length > 1 && items[0].lines.length && items.every((x) => x.lines.join(' ') === items[0].lines.join(' '));
      const note = same ? items[0].lines : [];
      if (same) items.forEach((x) => { x.lines = []; });
      lines = rows.map((x, i) => chLine(items[i], w + '|' + kind + '|' + x.rate, chKhz(x.rate), readOnly)).join('')
        + (note.length ? `<li class="char-item-sub char-kind-note">At ${esc(chRates(rows.map((x) => x.rate)))}${/^(?:Not measured|Polarity):/.test(note.join(' ')) ? ', ' : ': '}${esc(QA.lowerFirst(note.join(' ')))}</li>` : '') + shared + view;
      if (kind === 'dac' && w === 'unbalanced' && C.check384) {
        const c = QA.char384Item(C.check384), none = !(QA.S.server || {}).project, busy = QA.jobActive((QA.S.server || {}).job) ? ' disabled title="Wait for the job running now"' : '';
        const btns = (c.dac && none ? `<div class="char-item-sub">${esc(QA.C384_NEEDS_PROJECT)}</div>` : c.dac ? `<button type="button" class="tool" data-act="c384-run" data-part="dac" aria-label="Run part 2 of 2 of the 384 kHz check, with a DAC"${busy}>Run part 2 (with a DAC)</button>` : '')
          + (c.figures ? '<button type="button" class="tool" data-act="c384-view" aria-haspopup="dialog" title="The capture check’s figures, each with its limit and verdict">View 384 kHz check results</button>' : '');
        lines += chLine(c, w + '|dac|384000', '384 kHz', readOnly, btns ? `<div class="char-item-btns">${btns}</div>` : '');
      }
    }
    return `<li class="char-kind" data-kind="${esc(w + '|' + kind)}"><div class="char-kind-head"><span data-term="name">${name}</span>${readOnly ? '' : QA.infoBtn(topic, about)}</div><ul class="char-rates">${lines}</ul></li>`;
  };
  // what is saved: grouped by wiring, a kind per group, a line per rate
  // readOnly: another analyzer's (no buttons, no (i): nothing acts on it from here)
  const chItems = (C, label, readOnly) => `<ul class="char-list" aria-label="${esc(label)}">${CH_WIRINGS.map((w) => `<li class="char-wgroup"><h3 class="char-wgroup-head"><span data-term="name">${chW(w)} inputs</span>${readOnly ? '' : QA.infoBtn('char_wiring', 'About the input wiring')}</h3><ul class="char-items">`
    + chKind(C, w, 'analogue', readOnly) + chKind(C, w, 'dac', readOnly) + '</ul></li>').join('')}</ul>`;
  // which inputs the sheet measures. In a project (0.54.0: the card has no choice there): the project's input wiring
  // (Signal path; where the outputs and inputs are wired differently, the inputs'). With none open: the person's choice
  // on the card, for this window session; else the wiring of the project closed to characterise the analyzer (the
  // state's reopen: so after Cancel and after a reload too), and unbalanced where there is none (the owner and two
  // outside engineers, 19 December 2026)
  QA.charPick = () => {
    const p = QA.S.ui.charPick, st = QA.S.server || {}, path = st.project && st.settings && st.settings.path;
    if (path) return QA.wiring(path).balIn ? 'balanced' : 'unbalanced';
    if (p && typeof p === 'object' && CH_WIRINGS.indexOf(p.v) >= 0) return p.v;
    return (st.reopen || {}).wiring === 'balanced' ? 'balanced' : 'unbalanced';
  };
  // the sheet's ticks for a wiring, from the app's own (a part greyed only for a DAC source keeps its tick, for when the
  // analyzer's outputs are chosen): the baseline and the DAC characterisation of that wiring (or, with a DAC source, its
  // shorted inputs' noise) with the options as the app ticks them; the other wiring's DAC characterisation is a run of
  // its own (since 0.51.0 both wirings are characterised, one per run)
  const CH_PLAYS_ONLY = { baseline: 1, unbalanced: 1, balanced: 1, 'rate-wait': 1 };
  // a part's or option's own tick for the wiring chosen (polarity and the shorted inputs: each wiring's own records)
  QA.charTickedFor = (p, w) => !!(p.tickedBy && Object.prototype.hasOwnProperty.call(p.tickedBy, w) ? p.tickedBy[w] : p.ticked);
  QA.charStartTicks = (C, w) => {
    const ticks = {}, other = w === 'balanced' ? 'unbalanced' : 'balanced';
    C.sheet.parts.concat(C.sheet.options).forEach((p) => { if (p.enabled || (C.sheet.playsBlocked && CH_PLAYS_ONLY[p.key])) ticks[p.key] = QA.charTickedFor(p, w); });
    Object.keys(ticks).forEach((k) => { ticks[k] = k === other ? false : (k === 'baseline' || k === w || k === 'shorted' ? true : ticks[k]); });
    return ticks;
  };
  // the wiring a sheet's DAC characterisation is for: the one chosen on the card (unbalanced on an older sheet)
  QA.charSheetWiring = (sh) => (sh && sh.wiring === 'balanced' ? 'balanced' : 'unbalanced');
  // what the parts about to run would write over, exactly, per rate ('' for nothing): the baseline of the wiring chosen;
  // of the DAC characterisation, each part the ticks run that a rate's record holds (every part is read at every rate,
  // and a part run again replaces the whole of it); the 384 kHz check with nothing playing; an unticked part is carried
  // over, never named
  QA.charReplaces = (C, sh) => {
    const t = QA.charTicks(sh), bw = sh.baselineWiring, body = QA.charBody(sh), at = {};
    const add = (r, words) => { (at[r] = at[r] || []).push(words); };
    const day = (x) => (x ? ' of ' + QA.fmtDay(x, true) : '');
    if (t.baseline) (((C.chars || {})[bw] || {}).analogue || []).forEach((x) => { if (x.state !== 'none') add(x.rate, `the ${bw} baseline${day(x.made)}`); });
    (((C.chars || {})[QA.charSheetWiring(sh)] || {}).dac || []).forEach((x) => {
      // each part the ticks read again that this rate's record holds, with that part's own date (optional parts too)
      const had = (x.steps || []).filter((k) => body.steps.indexOf(k) >= 0), pm = x.partsMade || {};
      if (!had.length) return;
      const req = ['shorted', 'loopback', 'swap'].filter((k) => had.indexOf(k) >= 0);
      // (grouped by the day each part was made, as the window says a day)
      const groups = {}, dayOf = {};
      had.forEach((k) => { const d = pm[k] || x.made || '', key = d ? QA.fmtDay(d, true) : ''; dayOf[key] = d; (groups[key] = groups[key] || []).push(k); });
      Object.keys(groups).forEach((g) => {
        const ks = groups[g], all = ['shorted', 'loopback', 'swap'].every((k) => ks.indexOf(k) >= 0);
        const extra = ks.filter((k) => req.indexOf(k) < 0).map((k) => (CH_PART[k] || k));
        add(x.rate, (all ? 'the DAC characterisation' + (extra.length ? ' with ' + chList(extra) : '')
          : 'the DAC characterisation’s ' + chList(ks.map((k) => (CH_PART[k] || k).replace(/^the /, '')))) + day(dayOf[g]));
      });
    });
    const q = ((C.check384 || {}).parts || []).find((p) => p.key === 'quiet');
    if (body.check384 && q && q.state !== 'none') add(384000, `part 1 of 2 of the 384 kHz check (nothing playing)${day(q.made)}`);
    const rs = Object.keys(at).map(Number).sort((a, b) => a - b);
    if (!rs.length) return '';
    const plain = rs.filter((r) => r !== 384000), same = plain.length === 3 && plain.every((r) => chList(at[r]) === chList(at[plain[0]]));
    const lines = same ? [`At ${chRates(plain)}: ${chList(at[plain[0]])}.`].concat(rs.indexOf(384000) >= 0 ? [`At 384 kHz: ${chList(at[384000])}.`] : [])
      : rs.map((r) => `At ${chKhz(r)}: ${chList(at[r])}.`);
    return ['Replaces:'].concat(lines).join('\n');
  };
  // announced politely when it appears; empty (and not shown) when nothing would be replaced
  QA.charReplaceLine = (words) => `<p class="char-replaces${words ? ' warn' : ''}" role="status" aria-live="polite">${esc(words || '')}</p>`;
  // under the list: Characterise: Unbalanced inputs | Balanced inputs, what a DAC as the source leaves, the line, the button
  // (main: whether Characterise is the main action where the card is drawn: on the Analyzer page, not on the Projects page)
  const chChoose = (C, main) => {
    const pick = QA.charPick(C), busy = QA.jobActive(QA.S.server.job);
    const sh = C.sheet ? { ticks: QA.charStartTicks(C, pick), baselineWiring: pick, wiring: pick } : null;
    const eff = sh ? QA.charTicks(sh) : {}, any = Object.keys(eff).some((k) => eff[k]);
    const blocked = C.sheet && C.sheet.playsBlocked;
    // with a DAC as the signal source only what plays nothing can be read: said before the button is pressed, and
    // where nothing could be ticked the button waits, saying why
    const dacSays = blocked || '';
    const why = busy ? 'Wait for the job running now' : !any && blocked ? dacSays : '';
    return `<div class="char-choose"><div class="char-pick-row"><span class="char-pick-label">Characterise:</span>`
      + `<div class="seg char-pick" role="radiogroup" aria-label="Characterise">${CH_WIRINGS.map((w) => `<button type="button" data-act="char-pick" data-v="${w}" class="${pick === w ? 'on' : ''}" role="radio" aria-checked="${pick === w}">${chW(w)} inputs</button>`).join('')}</div>`
      + `${QA.infoBtn('char_pick', 'About what is characterised')}</div><div class="hint">The wiring to characterise.</div>`
      + (dacSays ? `<div class="hint warn char-dac-source">${esc(QA.signed('warn', dacSays))}</div>` : '')
      + QA.charReplaceLine(sh ? QA.charReplaces(C, sh).replace(/^Replaces:/, 'With the default ticks, a characterisation replaces:') : '')
      // nothing is saved by hand (the owner, 16 December 2026): each part is saved by the procedure as it finishes
      + `<div class="wbuttons char-go"><button type="button" class="${main ? 'run' : 'tool'}" data-act="char-open" data-wiring="${pick}"${why ? ' disabled title="' + esc(why) + '"' : ''}>Characterise</button><span class="hint">Each step’s figures are saved as soon as they are measured.</span></div></div>`;
  };
  // In a project (0.54.0): the analyzer is characterised with no project open (the owner, 29 November 2026), so one button
  // closes the project and opens the sheet, and says all it does beside it, in view: "it should be clear to the user
  // that pressing one button will carry out multiple actions which include closing the current project, whose state can
  // be restored afterwards". Off, saying why, whenever the project could not be closed (the refusal's own words) or
  // the sheet could not open after it. (A DAC as the signal source is the project's: it goes with the close.)
  const chClose = (C) => {
    const st = QA.S.server, name = st.project.name;
    const why = !C.connected || !C.sheet || !st.analyzer.connected ? 'Connect the analyzer first.' : st.closeRefused ? st.closeRefused.say : '';
    const does = ['The outputs turn off and this project closes. ' + QA.CLOSE.stays, QA.CLOSE.clears + ' ' + QA.CLOSE.lost,
      `The sheet “Characterise this analyzer” opens with ${QA.charPick()} inputs selected, as in this project. The project’s Generator level limit does not apply. You choose the level on the sheet.`,
      `To return to this project, click “Reopen ${name}” on the Analyzer page. Each page then shows its latest run. You confirm the hookup again before anything plays.`];
    return `<div class="char-choose char-close"><div class="wbuttons char-go"><button type="button" class="run" data-act="project-characterise" data-change="${st.projectChange}" aria-describedby="charCloseDoes"${why ? ' disabled title="' + esc(why) + '"' : ''}>Close the project and characterise</button>`
      + `${QA.infoBtn('char_in_project', 'About characterising from inside a project')}</div>` + (why ? `<div class="hint warn char-close-why">${esc(QA.signed('warn', why))}</div>` : '')
      + `<div id="charCloseDoes"><div class="hint">When you click this button:</div><ol class="char-stages">${does.map((x) => `<li>${esc(x)}</li>`).join('')}</ol></div></div>`;
  };
  // The way back (0.54.0), on the Analyzer page with no project open: the project closed by that button (the state's
  // reopen), until any project is opened or its folder is gone; off, saying why, while a project could not be opened
  QA.reopenRow = () => {
    const r = (QA.S.server || {}).reopen, why = r && r.refused ? r.refused.say : '';
    if (!r) return '';
    return `<div class="place-reopen"><span>You closed <b>${esc(r.name)}</b> to characterise the analyzer.</span><button type="button" class="tool" data-act="project-reopen" data-id="${esc(r.id)}"${why ? ' disabled' : ''} title="${esc(why || 'Opens the project again. You confirm the hookup again before anything plays.')}">Reopen ${esc(r.name)}</button>${why ? `<span class="hint warn">${esc(QA.signed('warn', why))}</span>` : ''}</div>`;
  };
  const chUnit = (C) => `<div class="char-unit">QA403 <b>${esc((C.unit || {}).label || 'this unit')}</b><span class="muted"> · this unit’s name in exported files, in place of its serial number</span></div>`;
  const CH_PURPOSES = '<div class="hint char-purposes">Results are compared with these figures. You can create a project without them, but DAC results are then not judged.</div>';
  const chOthers = (C) => ((C.others || []).length ? `<details class="char-others"${QA.foldAttrs('char-others')}><summary>${C.others.length} other analyzer${C.others.length === 1 ? '' : 's'} with figures saved</summary>${C.others.map((o) => `<div class="char-other"><b>${esc(o.label)}</b>${chItems(Object.assign({ cardRate: chRate(C) }, o), 'What is saved for ' + o.label, true)}</div>`).join('')}</details>` : '');
  QA.charCard = (where) => {
    const C = QA.S.char;
    const head = `<div class="card-head"><h2 class="hd"><b>Analyzer characterisation</b></h2>${QA.infoBtn('characterise', 'About the analyzer’s own figures')}${QA.cardLine('characterise')}</div>`;
    if (!C) return `<section class="card char-card">${head}<p class="muted char-pad">Loading the saved figures.</p></section>`;
    if (!C.connected) return `<section class="card char-card">${head}<div class="char-pad">${QA.charEnding()}<p class="muted">${esc(C.words || 'No analyzer is connected.')}</p>${chOthers(C)}</div></section>`;
    const body = QA.charRunning() + QA.charEnding() + chUnit(C) + CH_PURPOSES + chItems(C, 'What is saved for this analyzer') + chChoose(C, false) + chOthers(C);
    return `<section class="card char-card">${head}<div class="char-pad">${body}</div></section>`;
  };
  // The Analyzer page's section: the same list; with no project open the same choice and button, in a project the button
  // that closes it first
  QA.charRows = () => {
    const C = QA.S.char;
    if (!C) return '<div class="row"><span class="muted">Loading the saved figures.</span></div>';
    const inProject = !!QA.S.server.project;
    if (!C.connected) return `<div class="row"><span class="muted">${esc(C.words || 'No analyzer is connected.')}</span></div>` + (inProject ? `<div class="row char-wrap"><div class="char-pad char-pad-page">${chClose(C)}</div></div>` : '');
    return `<div class="row char-wrap"><div class="char-pad char-pad-page">${chUnit(C)}${CH_PURPOSES}${chItems(C, 'What is saved for this analyzer')}${inProject ? chClose(C) : chChoose(C, true)}</div></div>`;
  };
  // The sheet: what to measure, ticked for the wiring chosen on the card; the cabling the ticked parts need, in the order the
  // run asks for it (shorted, the unbalanced loopback, the swap, the balanced loopback, the cell: to rewire least); its
  // own hookup confirmed, then Start. Raising a ceiling is the person's own act on the Project page, never done here.
  // with a DAC as the source the parts that play are greyed and left out (never unticked: choosing the analyzer's
  // outputs gives the ticks back); the shorted inputs' noise is then a part of its own
  const CH_PLAYS = { baseline: 1, unbalanced: 1, balanced: 1, 'rate-wait': 1 };
  QA.charTicks = (sh) => {
    const C = QA.S.char, blocked = !!(C && C.sheet && C.sheet.playsBlocked), t = {};
    const other = QA.charSheetWiring(sh) === 'balanced' ? 'unbalanced' : 'balanced';
    // (the other wiring's DAC characterisation is never part of this sheet's run)
    Object.keys(sh.ticks).forEach((k) => { t[k] = !!sh.ticks[k] && k !== other && !(blocked && CH_PLAYS[k]) && (k !== 'shorted' || blocked); });
    // the 384 kHz check is read on the shorted inputs: off where their part is not ticked (never Start without it unsaid)
    if ('check384' in t && !(t.unbalanced || t.balanced || t.shorted)) t.check384 = false;
    return t;
  };
  QA.charTicked = (sh) => {
    const t = QA.charTicks(sh), keys = [];
    if (t.shorted) keys.push('shorted');
    if (t.unbalanced) keys.push('unbalanced');
    if (t.balanced) keys.push('balanced');
    if (t.baseline) keys.push('baseline:' + sh.baselineWiring);
    if (t['rate-wait']) keys.push('rate-wait');
    if (t.polarity) keys.push('polarity');
    if (t.check384 && (t.unbalanced || t.balanced || t.shorted)) keys.push('check384');
    return keys;
  };
  QA.charBody = (sh) => {
    const t = QA.charTicks(sh), steps = (t.unbalanced || t.balanced ? ['shorted', 'loopback', 'swap'] : t.shorted ? ['shorted'] : []).concat(t['rate-wait'] ? ['rate-wait'] : []).concat(t.polarity ? ['polarity'] : []);
    // the 384 kHz check with nothing playing is read on the shorted inputs: said only where they are read; the inputs
    // the DAC characterisation is for, said where they are balanced (left out, unbalanced)
    return Object.assign({ steps }, t.baseline ? { baseline: sh.baselineWiring } : {}, steps.indexOf('shorted') >= 0 ? { check384: !!t.check384 } : {},
      QA.charSheetWiring(sh) === 'balanced' ? { wiring: 'balanced' } : {});
  };
  // the level this run may play up to (0.54.0): {needed, lv}. A level is needed only where a ticked part plays above
  // 0 dBV (sheet.levelFor): lv is then the one the person chose on this sheet, or null: none is chosen for them. Where
  // none is needed the run plays to the API's own default, 0 dBV, on that level's confirmation, and a level chosen
  // before is dropped, so that it is asked for again when a part that needs it is ticked. A level the open project's
  // limit has come under since is dropped too, never swapped for another.
  QA.charLevel = (sh) => {
    const S = (QA.S.char || {}).sheet || {}, levels = S.levels || [], t = QA.charTicks(sh);
    const needed = (S.levelFor || []).some((k) => t[k]);
    const lv = levels.find((x) => x.dbv === (needed ? sh.level : S.defaultLevel) && x.enabled !== false) || null;
    return { needed, lv };
  };
  // the sheet's level and its ticks brought to what stands: the ticks are one level's (and one analyzer's), so they
  // clear whenever the hookup they were made for is no longer the one in force, and where the choice of a level stops or
  // starts being needed (0 dBV's own ticks too: they were made for other parts). Asked for in the very step that changes
  // it (a part ticked, a level chosen, the figures read again), at Start and at each drawing, so that a confirmation
  // never outlives the choice it was given for (0.54.0).
  QA.charSettle = (sh) => {
    const L = QA.charLevel(sh), hk = L.lv ? L.lv.hookup : null, key = hk ? hk.key : null;
    sh.level = L.needed && L.lv ? L.lv.dbv : null;
    if (sh.key !== key || (sh.needed !== undefined && sh.needed !== L.needed)) { sh.key = key; sh.checks = hk ? hk.checks.map(() => false) : []; }
    sh.needed = L.needed;
    return L;
  };
  function charSheet() {
    const C = QA.S.char, sh = QA.S.ui.charSheet;
    if (!C || !C.sheet || !(C.sheet.levels || []).length) return `<div class="dialog" role="dialog" aria-modal="true" aria-label="Characterise this analyzer"><h2>Characterise this analyzer</h2><p>${esc((C && C.words) || 'Connect the analyzer first.')}</p><div class="dialog-buttons"><button type="button" class="primary" data-act="char-cancel">Close</button></div></div>`;
    const blocked = C.sheet.playsBlocked, eff = QA.charTicks(sh);
    if (sh.ticks.shorted === undefined) { const p = C.sheet.parts.find((x) => x.key === 'shorted'); if (p) sh.ticks.shorted = QA.charTickedFor(p, QA.charSheetWiring(sh)); }
    // the level this run may play up to, chosen here: its own checks, confirmed again whenever it (or the analyzer) changes
    const L = QA.charSettle(sh), lv = L.lv, hk = lv && lv.hookup, off = !L.needed;
    const on = (p) => p.enabled && !(blocked && CH_PLAYS[p.key]) && (p.key !== 'check384' || !!(eff.unbalanced || eff.balanced || eff.shorted));
    const bw = (C.baselines || []).find((x) => x.wiring === sh.baselineWiring);
    // beside the 384 kHz check's tick: its part with nothing playing as saved (the tick reads that part again)
    const quiet384 = () => { const q = (((C.check384 || {}).parts) || []).find((x) => x.key === 'quiet') || {}; return q.state === 'passed' ? `Passed ${QA.fmtDay(q.made, true)}.` : q.state === 'failed' ? `Failed ${QA.fmtDay(q.made, true)}.` : q.state === 'notJudged' ? 'Not judged: part of a recording may be missing.' : q.state === 'otherFirmware' ? 'Checked with other firmware.' : 'Not checked yet.'; };
    // beside a part: each rate's state, as the card says it (every part is read at every rate)
    const perRate = (rows) => (rows || []).map((x) => chKhz(x.rate) + ': ' + QA.lowerFirst(QA.charRateItem(x).state)).join('; ') + '.';
    const beside = (p) => (p.key === 'unbalanced' || p.key === 'balanced' ? perRate((((C.chars || {})[p.key]) || {}).dac)
      : p.key === 'baseline' ? perRate((((C.chars || {})[sh.baselineWiring]) || {}).analogue)
        : p.key === 'check384' ? (on(p) ? quiet384() + ' ' + p.beside : 'Needs the shorted inputs’ part ticked.') : QA.reDay(p.beside));
    // the wiring switch sits beside the label, not inside it: a click on it never ticks the box
    const tick = (p) => `<div class="char-tick"><label class="check${on(p) ? '' : ' off'}"><input type="checkbox" data-act="char-tick" data-key="${esc(p.key)}"${eff[p.key] ? ' checked' : ''}${on(p) ? '' : ' disabled'}><span><b>${esc(p.label)}</b><br><span class="muted">${esc(beside(p))}</span></span></label>`
      + (p.key === 'baseline' ? `<span class="char-wiring-label">The baseline’s wiring:</span><div class="seg char-wiring" role="radiogroup" aria-label="The baseline’s wiring">${p.wirings.map((w) => `<button type="button" data-act="char-wiring" data-v="${esc(w)}" class="${sh.baselineWiring === w ? 'on' : ''}" role="radio" aria-checked="${sh.baselineWiring === w}">${esc(w[0].toUpperCase() + w.slice(1))}</button>`).join('')}</div>` : '') + `</div>`;
    const ticked = QA.charTicked(sh);
    // (the cabling in the order the run for the wiring chosen asks for it: a balanced run's on its balanced loopback)
    const stages = ((QA.charSheetWiring(sh) === 'balanced' && C.sheet.stagesBalanced) || C.sheet.stages).filter((x) => x.for.some((f) => ticked.indexOf(f) >= 0));
    // the whole run's time as the app plans it for these ticks from the rate the analyzer is at (its changes of rate
    // counted as the run makes them, each with its own wait), shown as given
    const plan = (((QA.charSheetWiring(sh) === 'balanced' && C.sheet.plansBalanced) || C.sheet.plans || {})[ticked.join(',')]) || null;
    const mins = plan ? plan.minutes : 0, waits = plan ? plan.waitMinutes : 0;
    const nm = (x) => `${Math.max(1, Math.round(x))} minute${Math.max(1, Math.round(x)) === 1 ? '' : 's'}`;
    // (no wait after a change of rate only in demo mode or with Sample-rate settling time at Don't wait: said which)
    // (the settling time's own changes are read straight after them, so with only that ticked none may wait either)
    const noWait = QA.S.server && QA.S.server.analyzer && QA.S.server.analyzer.demo ? ': demo mode does not wait' : ((QA.settings() || {}).analyzer || {}).relock === 0 ? ': Sample-rate settling time is Don’t wait' : '';
    const waitWords = (x) => (x * 60 < 59.5 ? Math.round(x * 60) + ' s' : nm(x));
    const time = plan ? `<p class="char-time">${plan.everyRate ? `Every part but the 384 kHz check is saved for each of ${chRates(chRatesOf(C))}. ` : ''}The ticked parts take about <b>${nm(mins)}</b> in all, with the rewiring${plan.changes ? (waits > 0 ? `, ${plan.changes} change${plan.changes === 1 ? '' : 's'} of rate and ${waitWords(waits)} of waiting for the analyzer to settle after them` : ` and ${plan.changes} change${plan.changes === 1 ? '' : 's'} of rate. No wait follows a change of rate${noWait}`) : ''}.</p><p class="muted">${plan.measured ? 'From this unit’s last run.' : 'An estimate: this unit’s own times are used once it has run each part.'}</p>` : '';
    const any = ticked.length > 0, all = !!hk && sh.checks.length === hk.checks.length && sh.checks.every(Boolean);
    // the cabling the first of them asks for, drawn as its prompt will draw it (each step's own wiring, the app's)
    const firstDrawing = stages.length && stages[0].drawing ? `<h3 class="char-h">The first cabling</h3>${QA.hookupDraw(stages[0].drawing)}` : '';
    const greyed = !off && C.sheet.levels.find((x) => x.enabled === false);
    // (every level above the open project's Generator level limit, named, with the limit's figure)
    const greyedWords = () => { const gs = C.sheet.levels.filter((x) => x.enabled === false).map((x) => x.label); return `${chList(gs)} ${gs.length > 1 ? 'are' : 'is'} above this project’s Generator level limit, ${QA.ceilingText()}. To play ${gs.length > 1 ? 'them' : 'it'}, close the project or raise the limit on its Project page.`; };
    // the three levels, each with what it lets a DAC be judged on, for the wiring the sheet is for, all in view at once;
    // off, saying why, where nothing ticked plays above 0 dBV
    const w = QA.charSheetWiring(sh), chosen = (x) => !off && !!lv && x.dbv === lv.dbv;
    const offWhy = !any ? 'Nothing is ticked.' : C.sheet.levelOff;
    const levels = (off ? `<p class="muted char-level-off">${esc(offWhy)}</p>` : `<p class="muted">Choose a level. Each one shows the highest DAC output at which THD+N and harmonics are judged.${w === 'balanced' ? ' Balanced outputs are measured across the pair.' : ''}</p>`)
      + `<div class="char-levels" role="radiogroup" aria-label="Level">${C.sheet.levels.map((x) => { const why = off ? offWhy : x.enabled === false ? x.why || '' : null; return `<button type="button" data-act="char-level" data-v="${x.dbv}" class="char-level${chosen(x) ? ' on' : ''}" role="radio" aria-checked="${chosen(x)}"${why !== null ? ' disabled title="' + esc(why) + '"' : ''}><span class="char-level-dot" aria-hidden="true"></span><span class="char-level-name num"><b>${esc(x.label)}</b><span class="muted">${x.vrms.toFixed(2)} V RMS</span></span><span class="char-level-words">${QA.keepUnits(esc(x.covers[w].words))}</span></button>`; }).join('')}</div>`
      + (greyed ? `<p class="muted char-level-why">${esc(greyedWords())}</p>` : '');
    // (what a level leaves out is in the help, topic "characterise": the sheet gives the voltage and nothing more)
    // what the sheet says of the check of the cabling: the first line whose part is ticked
    const cabling = (C.sheet.cablingCheck || []).find((x) => x.for.some((k) => eff[k]));
    // Start waits for a level where one is needed: said beside it (its ticks appear with the level)
    const startWhy = L.needed && !lv ? 'Choose a level first.' : '';
    return `<div class="dialog char-dialog" role="dialog" aria-modal="true" aria-label="Characterise this analyzer"><h2>Characterise this analyzer${QA.infoBtn('characterise', 'About the analyzer’s own figures')}</h2>`
      + `<p>QA403 <b>${esc((C.unit || {}).label || '')}</b>. The parts that this wiring needs are ticked. Untick any that you do not want.</p><p class="char-saved-note">Each part is saved automatically as it finishes. If you stop part way, only the part in progress is lost.</p>`
      + (blocked ? `<div class="banner warn"><span class="grow">${esc(blocked)}</span><button type="button" data-act="char-analyzer-source">Use the analyzer’s outputs</button></div>` : '')
      // (the DAC characterisation of the wiring chosen on the card: the other wiring's is a run of its own)
      + `<div class="char-ticks">${C.sheet.parts.filter((p) => p.key !== (QA.charSheetWiring(sh) === 'balanced' ? 'unbalanced' : 'balanced')).map(tick).join('')}</div>`
      + `<h3 class="char-h">Options</h3><div class="char-ticks">${C.sheet.options.map(tick).join('')}</div>`
      + `<h3 class="char-h">Level</h3>${levels}`
      + `<h3 class="char-h">What the ticked parts need, in the order they are asked for</h3>`
      + (stages.length ? `<ol class="char-stages">${stages.map((x) => `<li>${esc(x.words)}</li>`).join('')}</ol>` : `<p class="muted">Nothing is ticked.</p>`) + (cabling ? `<p class="muted char-cabling">${QA.keepUnits(esc(cabling.words))}</p>` : '') + time
      + firstDrawing
      + `<h3 class="char-h">Before Start</h3><p>${hk ? esc(hk.lead) : 'Choose a level to see the checks to confirm.'}</p>`
      + (hk ? hk.checks : []).map((c, i) => `<label class="check"><input type="checkbox" data-act="char-check" data-i="${i}" data-key="${esc(sh.key)}"${sh.checks[i] ? ' checked' : ''}><span>${esc(c)}</span></label>`).join('')
      // what the ticked parts would replace, as the card says it, before Start
      + QA.charReplaceLine(QA.charReplaces(C, sh))
      + `<div class="dialog-buttons">${startWhy ? `<span class="char-start-why" id="charStartWhy">${esc(startWhy)}</span>` : ''}<button type="button" class="plain" data-act="char-cancel">Cancel</button><button type="button" class="primary" data-act="char-start"${any && all ? '' : ' disabled'}${startWhy ? ` title="${esc(startWhy)}" aria-describedby="charStartWhy"` : ''}>Start</button></div></div>`;
  }
  // The readout: figures in tables, L and R side by side; what was not read and why; what a higher ceiling adds.
  const dbv = (v) => (v === null || v === undefined || !isFinite(v) ? '—' : Math.abs(v) < 0.05 ? '0' : sg(v, 1));   // zero: "0 dBV"
  const db2 = (v) => (v === null || v === undefined || !isFinite(v) ? '—' : Math.abs(v) < 0.005 ? '0.00' : sg(v, 2));
  const rng = (r) => (r > 0 ? '+' : '') + r + ' dBV';
  // (rate: the tab chosen, whose own two noise columns are shown, and those of any rate the record holds that has no
  // tab of its own (tabs), said as carried by this record: every saved figure stays in reach; none: every rate)
  QA.charReadoutHtml = (ro, rate, tabs) => {
    if (!ro) return '<p class="muted">Nothing is saved yet.</p>';
    const cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r-text)';
    const rates = rate && (ro.rates || []).indexOf(rate) >= 0 ? (ro.rates || []).filter((r) => r === rate || (tabs || []).indexOf(r) < 0) : ro.rates || [];
    const carried = rates.filter((r) => r !== rate && rate && (tabs || []).indexOf(r) < 0);
    const ng = 'grid-template-columns: minmax(64px, 0.8fr) ' + rates.map(() => 'minmax(58px, 1fr) minmax(58px, 1fr)').join(' ');
    const noise = `<div class="card-head"><h2 class="hd"><b>Each input range’s own noise</b></h2><span class="muted num" style="font-size: 12px">dBV, 20 Hz to 20 kHz, inputs shorted${carried.length ? esc(' · noise at ' + chRates(carried) + ' saved with this record') : ''}</span></div>`
      + `<div class="table-scroll" data-name="Each input range’s own noise"><div class="table-head num" style="${ng}"><span>Range</span>${rates.map((r) => `<span style="${cl}">L, ${r / 1000} kHz</span><span style="${cr}">R, ${r / 1000} kHz</span>`).join('')}</div>`
      + (ro.noise || []).map((n) => `<div class="table-row num" style="${ng}"><span>${esc(rng(n.range))}</span>${rates.map((r) => { const x = n.byRate[String(r)] || {}; return `<span style="${cl}">${dbv(x.L)}</span><span style="${cr}">${dbv(x.R)}</span>`; }).join('')}</div>`).join('') + `</div>`;
    // the noise correlated between the two inputs, a row per range at the rate chosen (never another rate's): the figure, the
    // same in dB below the inputs' noise, its level, and the mains lines' own part; a range with none says why across the row
    const sh = ro.sharedNoise, shRate = rate || Number(Object.keys((sh || {}).byRate || {})[0]), shAt = sh ? sh.byRate[String(shRate)] : null;
    const sg3 = 'grid-template-columns: minmax(64px, 0.6fr) minmax(104px, 1fr) minmax(104px, 1fr) minmax(104px, 1fr) minmax(104px, 1fr) minmax(104px, 1fr)';
    const shCells = (x) => [(x.noise || {}).share, (x.noise || {}).below, (x.noise || {}).level, (x.mains || {}).share, (x.mains || {}).level];
    const shared = !shAt || !shAt.line ? '' : `<div class="card-head" style="margin-top: 10px"><b>Correlated input noise</b>${QA.infoBtn('char_shared', 'About the correlated input noise')}<span class="muted num" style="font-size: 12px">${chKhz(shRate)}, 20 Hz to 20 kHz, inputs shorted</span></div>`
      + (!shAt.rows.length ? `<p class="muted">${esc(shAt.line.words)}</p>` : `<div class="table-scroll" data-name="Correlated input noise"><div class="table-head num" style="${sg3}"><span>Range</span><span>Correlated</span><span>Below the noise</span><span>Level</span><span>Mains lines</span><span>Mains level</span></div>`
        + shAt.rows.map((x) => `<div class="table-row num" style="${sg3}"><span>${esc(rng(x.range))}</span>${x.why ? `<span style="grid-column: span 5">Not measured: ${QA.keepUnits(esc(x.why))}.</span>` : shCells(x).map((v) => `<span>${esc(v || '—')}</span>`).join('')}</div>`).join('') + `</div>`
        + ((shAt.line.notes || []).filter((x) => !/^Not measured/.test(x)).map((x) => `<div class="hint char-ro-note">${QA.keepUnits(esc(x))}</div>`).join(''))
        + ['Correlated: noise common to both inputs, in percent of their noise power (−: opposite polarity). “±” is one standard deviation.',
          '“&lt;” is a bound: the correlation is too small to measure. In at least 99 of 100 simulated recordings, the true value was below it.',
          'Below the noise: the same figure in dB: the most that cross-correlation can lower the analyzer’s own noise. With “&gt;”, that limit is at least the figure shown.',
          'Level: the level of the correlated noise. Lines that stand above the noise are excluded from Correlated, Below the noise and Level.',
          shAt.mainsHz ? `Mains lines: the correlated part of the multiples of ${shAt.mainsHz} Hz that stand above the noise, in percent of the inputs’ power at those lines, and its level. “—”: none stands above the noise.` : 'Mains lines: none stands above the noise (“—”).'].map((x) => `<div class="hint char-ro-note">${x}</div>`).join(''));
    const rg = 'grid-template-columns: minmax(64px, 0.7fr) minmax(60px, 0.8fr) minmax(60px, 0.8fr) minmax(104px, 1fr) minmax(56px, 0.7fr) minmax(56px, 0.7fr) minmax(150px, 1.4fr)';
    const ranges = `<div class="card-head" style="margin-top: 10px"><b>Distortion, clip points and range steps</b><span class="muted num" style="font-size: 12px">clip points in dBV</span></div>`
      + `<div class="table-scroll" data-name="Distortion, clip points and range steps"><div class="table-head num" style="${rg}"><span>Range</span><span style="${cl}">THD L, dBc</span><span style="${cr}">THD R, dBc</span><span>Below the range’s top</span><span style="${cl}">Clip L</span><span style="${cr}">Clip R</span><span>Gain step to the next range</span></div>`
      + (ro.ranges || []).map((r) => `<div class="table-row num" style="${rg}" data-r="${esc(String(r.range))}"><span>${esc(rng(r.range))}</span><span style="${cl}">${dbv(r.thd.L)}</span><span style="${cr}">${dbv(r.thd.R)}</span><span>${r.thdUnderDb === null || r.thdUnderDb === undefined ? '—' : esc(m(r.thdUnderDb, 1) + ' dB')}</span>${r.clipShared ? `<span style="grid-column: span 2" aria-colspan="2" title="Saved before each input's own clip point was read: one bound for both">${dbv(r.clip.L)} (both, one bound)</span>` : `<span style="${cl}">${dbv(r.clip.L)}</span><span style="${cr}">${dbv(r.clip.R)}</span>`}<span>${r.stepDb === null || r.stepDb === undefined ? '—' : esc(db2(r.stepDb) + ' dB (to ' + rng(r.stepTo) + ')')}</span></div>`).join('') + `</div>`;
    // what each column holds, and the cause of every dash, said once under the table
    const dash = (ro.ranges || []).some((r) => [r.thd.L, r.thd.R, r.thdUnderDb, r.clip.L, r.clip.R, r.stepDb].some((v) => v === null || v === undefined || !isFinite(v)));
    const causes = (ro.notReadRows || []).filter((x) => /harmonics|clip points|range steps/.test(String(x.what || ''))).map((x) => QA.lowerFirst(String(x.cause || ''))).filter(Boolean);   // (the causes of this table's dashes alone)
    const rangesNote = `<div class="hint char-ro-note">THD: harmonics 2 to 20 of a 997 Hz tone, summed as powers, in dB relative to the tone (dBc); noise between them is not in it. It is measured with the tone the given distance below the range’s top. Gain step: the next range up minus this range, for the same tone, the mean of the channels measured (+: the next range is higher).`
      + (dash ? ` — : not measured${causes.length ? ' (' + esc(causes.join('; ')) + ')' : ''}. The causes are under “Not measured”. THD is not measured on the ranges that use the input attenuator. The highest range has no next range.` : '') + '</div>';
    const cd = ro.channelDiff, pd = (cd && cd.phaseDeg) || {};
    const kv = [['Channel difference, level', cd ? db2(cd.levelDb) + ' dB (L−R)' : '— (the swap was not measured)'],
      ['Channel difference, phase', cd ? (Object.keys(pd).map((f) => QA.hzShort(+f) + ': ' + db2(pd[f]) + '°').join(' · ') + (Object.keys(pd).length ? ' (L−R)' : '')) || '—' : '— (the swap was not measured)'],
      ['Polarity', ro.polarityKnown ? 'checked: neither input inverts' : ro.polarity ? 'L ' + (ro.polarity.L || '—') + ' · R ' + (ro.polarity.R || '—') : 'not checked']];
    const CH_WHAT = { clip: 'clip points', harmonics: 'harmonics', imd: 'modulation distortion', lowFreq: 'low frequencies', rangeSteps: 'range steps', closeIn: 'close-in skirt', swap: 'the swap', rateWait: 'the sample-rate settling time' };
    // what was not read, grouped by cause, as a table (the owner): no clause numbers, no wall of prose
    const ng2 = 'grid-template-columns: minmax(120px, 1fr) minmax(160px, 1.6fr) minmax(120px, 1fr)';
    const nrr = ro.notReadRows || [];
    const unshown = ['low-frequency second harmonic', 'modulation distortion', 'close-in skirt'].filter((k) => nrr.some((x) => String(x.what || '').indexOf(k) >= 0));
    const notRead = nrr.length ? `<div class="card-head" style="margin-top: 10px"><b>Not measured</b></div><div class="table-scroll" data-name="Not measured"><div class="table-head" style="${ng2}"><span>Cause</span><span>Result</span><span>How to measure it</span></div>${nrr.map((x) => `<div class="table-row" style="${ng2}"><span>${esc(x.cause)}</span><span>${esc(x.what)}</span><span>${esc(x.fix)}</span></div>`).join('')}</div>`
      + (unshown.length ? `<div class="hint char-ro-unshown">The tables above do not show ${esc(chList(unshown.map((k) => 'the ' + k)))}.</div>` : '') : '';
    const PW = { shorted: 'Shorted inputs', loopback: 'Loopback', 'rate-wait': 'Sample-rate settling time', swap: 'Swap', polarity: 'Polarity' };
    const pg = 'grid-template-columns: minmax(120px, 1fr) minmax(110px, 1fr) minmax(70px, 0.6fr) minmax(80px, 0.7fr)';
    const partsT = (ro.parts || []).length ? `<div class="card-head" style="margin-top: 10px"><b>Each step</b><span class="muted" style="font-size: 12px">saved when it was finished</span></div><div class="table-scroll" data-name="Each step"><div class="table-head num" style="${pg}"><span>Step</span><span>Made</span><span>Firmware</span><span>Played to</span></div>${ro.parts.map((x) => `<div class="table-row num" style="${pg}"><span>${esc(PW[x.step] || x.step)}</span><span>${esc(x.made ? QA.fmtDay(x.made, true) : '—')}</span><span>${esc(x.firmware === null || x.firmware === undefined ? '—' : String(x.firmware))}</span><span>${x.levelDbv === null || x.levelDbv === undefined ? '—' : esc(dbv(x.levelDbv) + ' dBV')}</span></div>`).join('')}</div>` : '';
    return `<p class="muted num">For DAC measurements, ${esc(ro.wiring || '')} inputs · made ${esc(QA.fmtDay(ro.made, true))}</p>`
      + noise + shared + ranges + rangesNote + `<div class="kv">${kv.map(([k, v]) => `<div><span class="muted">${esc(k)}</span><span class="num">${esc(v)}</span></div>`).join('')}</div>` + notRead + partsT;
  };
  // the run's ending in the window's one date style (the Dates setting), as the readout's made line and parts table
  // give theirs: the app says when it ended (endedAt) and the words it used for it (endedWords)
  QA.charEndWords = (r) => {
    const w = (r && r.ending) || '';
    if (!r || !r.endedAt || !r.endedWords || w.indexOf(r.endedWords) < 0) return w;
    const d = new Date(r.endedAt), hm = isNaN(d) ? '' : ', ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    return w.replace(r.endedWords, QA.fmtDay(r.endedAt, true) + hm);
  };
  QA.charReadoutSheet = () => charReadoutSheet();
  function charReadoutSheet() {
    const v = QA.S.ui.charView, C = QA.S.char || {};
    const j = v.job && QA.charJob() && QA.charJob().id === v.job ? QA.charJob() : null;
    const r = j ? (j.results || [])[0] || {} : null;
    // each rate's own record: a choice of rate where more than one is saved (its loopback is that rate's alone)
    // (a wiring's own button opens that wiring's records, since 0.51.0; the run's own, its wiring's)
    const byW = !r && v.wiring && C.readoutsByWiring ? C.readoutsByWiring[v.wiring] : null;
    const ros = (r ? r.readouts : byW || C.readouts) || {}, rs = Object.keys(ros).map(Number).sort((a, b) => a - b);
    const pick = rs.indexOf(v.rate) >= 0 ? v.rate : rs[0];
    const ro = rs.length ? ros[String(pick)] : (r ? r.readout : byW ? null : C.readout);
    const pickRow = rs.length > 1 ? `<div class="muted char-ro-rate-label">Analyzer sample rate</div><div class="seg char-ro-rate" role="radiogroup" aria-label="Analyzer sample rate">${rs.map((x) => `<button type="button" data-act="char-view-rate" data-v="${x}" class="${x === pick ? 'on' : ''}" role="radio" aria-checked="${x === pick}">${chKhz(x)}</button>`).join('')}</div>` : '';
    const head = r ? QA.charEndWords(r) : 'Saved for this analyzer' + (C.unit && C.unit.label ? ', ' + C.unit.label : '');
    return `<div class="dialog char-dialog char-readout" role="dialog" aria-modal="true" aria-label="Characterisation results"><h2>Characterisation results${QA.infoBtn('characterise', 'About the analyzer’s own figures')}</h2>${r ? `<p class="char-saved-note"><b>${esc(QA.charSavedWords(r))}</b></p>` : ''}<p><b>${esc(head || '')}</b></p>${pickRow}${QA.charReadoutHtml(ro, rs.length ? pick : null, rs)}<div class="dialog-buttons"><button type="button" class="primary" data-act="char-view-close">Close</button></div></div>`;
  }
  QA.pages = { stopped, bar, nav, titlebar, nextRun, banners, steps, spurs, harmonics, stretch, marks, film, extra, foot, sheet, runLine, welcome, recipes, compare, moreLimits, hand };
})();
