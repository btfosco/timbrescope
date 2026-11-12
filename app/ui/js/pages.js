'use strict';
// The window's chrome: header, navigator, title bar (with the amber and blue change notes), banners, the sequence
// table, the steps table, the film strip, page extras, the footer and the hookup sheet.
(() => {
  const QA = window.QA, esc = QA.esc, m = QA.m, sg = QA.sg;
  const ICON = {
    session: 'M6 3.5h8.5l4 4v13H6zM14.5 3.5v4h4M9 12h6.5M9 15.5h4.5',
    analyzer: 'M3.5 6.5h17v11h-17zM7 10.5h4M7 13.5h2.5M15.5 12a1.6 1.6 0 1 0 .01 0',
    signal: 'M3 12h4l2-5 3 10 2.5-7 1.5 2H21',
    play: 'M7 4.8v14.4L19 12z',
    stop: 'M6 6h12v12H6z',
  };
  const svg = (d, size, fill) => `<svg width="${size || 17}" height="${size || 17}" viewBox="0 0 24 24" class="ico" aria-hidden="true"${fill ? ' style="fill: currentColor; stroke: none"' : ''}><path d="${d}"></path></svg>`;
  const badge = (n, pos) => (QA.S.ui.explain ? `<span class="badge" style="${pos}">${n}</span>` : '');
  const chText = (w) => (w.outs.length === 2 ? 'both channels' : w.outs[0] === 'L' ? 'left channel' : 'right channel');
  const rangeText = (r) => (r === 'Auto' ? 'input automatic' : 'input ' + (r ? '+' + r : '0') + ' dBV');
  const time = (iso) => (iso ? iso.slice(11, 16) : '');
  const day = (iso) => QA.fmtDay(iso);

  // -- what a measurement will play, in words (the hookup sheet, the navigator, the title bar) ------------------------------
  QA.playText = (meas) => {
    const S = QA.settings(), w = QA.wiring(S.path), where = 'on ' + (w.outs.length === 2 ? 'both channels' : 'the ' + chText(w));
    const at = (lv) => m(lv, 1) + ' dBV at the device';
    const dr = QA.drive(meas);
    const out = (d) => (d.err ? 'a level it can’t set: ' + d.err : d.text + ' at the device’s output (quiet probes from ' + m(QA.probeLevel(d.targetDbv, 80), 1) + ' dBV measure the gain first; never above ' + QA.ceilingText() + ' at the device)');
    const atLv = (lv) => (dr ? out(dr) : at(lv));
    if (meas === 'noise') return 'nothing: the outputs stay off';
    if (meas === 'gen') return QA.genText(S.gen) + ' at ' + m(S.gen.level, 1) + ' dBV (a peak as a sine’s) for ' + QA.clock(S.gen.duration) + ', without a break, ' + where;
    if (meas === 'pop') return 'nothing: it listens for ' + S.pop.duration + ' s while you switch the device';
    if (meas === 'fr') return (S.fr.method === 'Stepped' ? QA.stepPoints(S.fr, 'fr').length + ' steady tones' : S.fr.method === 'Noise' ? (S.fr.noise === 'Pink' ? 'pink' : 'white') + ' noise, peaks as a sine’s,' : 'a log sweep') + ' from ' + QA.hzShort(S.fr.start) + ' to ' + QA.hzShort(S.fr.stop) + ' at ' + atLv(S.fr.level) + ' ' + where;
    if (meas === 'tvf') return QA.stepPoints(S.tvf, 'tvf').length + ' tones ' + (S.tvf.pts === 'Custom' ? 'from your list' : 'from ' + QA.hzShort(S.tvf.start) + ' to ' + QA.hzShort(S.tvf.stop)) + ' at ' + atLv(S.tvf.level) + ' ' + where;
    if (meas === 'cmrr') return QA.stepPoints({ start: S.cmrr.start, stop: S.cmrr.stop, pts: S.cmrr.pts, spacing: 'Log' }, 'tvf').length + ' tones from ' + QA.hzShort(S.cmrr.start) + ' to ' + QA.hzShort(S.cmrr.stop) + ' at ' + at(S.cmrr.level) + ' ' + where + ', then, after you rewire the input for common mode, the same again';
    if (meas === 'trend') return S.trend.signal === 'Tone' ? QA.hzShort(S.trend.freq) + ' at ' + at(S.trend.level) + ' for ' + QA.clock(S.trend.duration) + ', without a break, ' + where : 'nothing: it listens for ' + QA.clock(S.trend.duration);
    if (meas === 'maxout') {
      const X = S.maxout;
      return (X.mode === 'Across frequency' ? 'tones from ' + QA.hzShort(X.start) + ' to ' + QA.hzShort(X.stop) : QA.hzShort(X.freq) + (X.mode === 'Burst' ? ', steady and then in bursts' : '')) + ', rising from ' + m(X.startLevel, 1) + ' dBV until ' + X.metric + ' reaches ' + X.target + ' %, no higher than ' + at(X.top) + ', ' + where;
    }
    if (meas === 'imp') return 'a log sweep from ' + QA.hzShort(S.imp.start) + ' to ' + QA.hzShort(S.imp.stop) + ' at ' + at(S.imp.level) + ' on OUT L alone, through the ' + S.session.rs + ' Ω series resistor into ' + (S.session.device || 'the part');
    if (meas === 'xtalk') {
      const X = S.xtalk;
      return (X.method === 'Sweep' ? 'a log sweep' : QA.stepPoints({ start: X.start, stop: X.stop, pts: X.pts, spacing: 'Log' }, 'tvf').length + ' tones') + ' from ' + QA.hzShort(X.start) + ' to ' + QA.hzShort(X.stop) + ' at ' + atLv(X.level) + ', on the left output alone, then the right';
    }
    if (meas === 'imd') {
      const I = S.imd, sw = I.mode === 'Sweep', d = QA.drive('imd');
      const tonesT = { SMPTE: '60 Hz and 7 kHz (4:1)', DIN: '250 Hz and 8 kHz (4:1)', CCIF: '19 and 20 kHz', DIM30: 'a 3.15 kHz square and a 15 kHz sine (DIM 30)', DIM100: 'a 3.15 kHz square and a 15 kHz sine (DIM 100)', Custom: QA.hzShort(I.f1) + ' and ' + QA.hzShort(I.f2) + ' (' + I.ratio + ':1)', Multitone: '31 tones at once', NPR: 'pink noise with notches' }[I.std];
      if (I.mode === 'Frequency') return tonesT + ' moved through the band from ' + QA.hzShort(I.fStart) + ' to ' + QA.hzShort(I.fStop) + ', at ' + atLv(I.level) + ' (a peak as a sine’s), ' + where;
      return tonesT + (sw ? ', stepping ' + (d ? (d.err ? '—' : QA.outText(d.lo, d)) + ' up to ' + out(d) : 'from ' + m(I.from, 1) + ' to ' + at(I.to)) : ' at ' + atLv(I.level)) + ' (a peak as a sine’s), ' + where;
    }
    if (meas === 'wave') {
      const W = S.wave, by = W.drive === 'Output volts';
      return 'a ' + W.shape.toLowerCase() + ' wave at ' + QA.hzShort(W.freq) + ', ' + (by ? W.outVpp + ' V peak to peak at the device’s output (a sine probe reads the gain first)' : W.vpp + ' V peak to peak at the device') + ' ' + where;
    }
    if (meas === 'zout') {
      const Z = S.zout, R1 = QA.loadOhms(), R2 = +Z.load2, ld = (r) => (r > 0 ? r + ' Ω' : 'no load');
      return QA.stepPoints({ start: Z.start, stop: Z.stop, pts: Z.pts, spacing: 'Log' }, 'tvf').length + ' tones from ' + QA.hzShort(Z.start) + ' to ' + QA.hzShort(Z.stop) + ' at ' + atLv(Z.level) + ' ' + where
        + (Z.side === 'Input' ? ', direct, then, after you put them in, through ' + QA.ohms(Z.rs) + ' in series with each leg that plays' : ', into ' + ld(R1) + ', then, after you swap it, into ' + ld(R2));
    }
    if (meas === 'tvl') return QA.hzShort(S.tvl.freq) + ', stepping from ' + (dr ? (dr.err ? '—' : QA.outText(dr.lo, dr)) + ' up to ' + out(dr) : m(S.tvl.from, 1) + ' to ' + at(S.tvl.to)) + ', ' + where;
    if (S.thd.wave !== 'Sine') return 'nothing: listen only';
    if (dr) return QA.hz(S.thd.freq) + ' at ' + out(dr) + ' ' + where;
    const v = Math.pow(10, S.thd.level / 20);
    const vt = (x) => (x >= 1 ? x.toFixed(2) + ' V' : (x * 1000).toFixed(0) + ' mV');
    return QA.hz(S.thd.freq) + ' at ' + at(S.thd.level) + ' ' + where + ': ' + (w.bal ? vt(v) + ' across each OUT+ and OUT− pair, ' + vt(v / 2) + ' on each leg' : vt(v) + ' on each OUT+ that plays');
  };
  QA.genText = (G) => ({ Sine: 'a sine at ' + QA.hzShort(G.freq), 'Two tones': QA.hzShort(G.freq) + ' and ' + QA.hzShort(G.f2) + ', ' + G.ratio + ':1', 'White noise': 'white noise', 'Pink noise': 'pink noise',
    Burst: 'a ' + QA.hzShort(G.freq) + ' burst, ' + G.on + ' cycles in ' + G.period, AM: QA.hzShort(G.freq) + ' with ' + G.depth + ' % AM at ' + QA.hzShort(G.modHz), FM: QA.hzShort(G.freq) + ' with ±' + G.deviation + ' Hz FM at ' + QA.hzShort(G.modHz),
    File: (G.file ? String(G.file).split('/').pop() : 'a file') + ', looped' }[G.signal] || 'a ' + G.signal.toLowerCase() + ' wave at ' + QA.hzShort(G.freq));
  QA.needsTone = (meas) => { const S = QA.settings(); return meas === 'noise' ? false : meas === 'thd' ? S.thd.wave === 'Sine' : true; };
  QA.estimate = (meas) => {
    const S = QA.settings(), rate = QA.rate();
    if (meas === 'thd') return S.thd.fft * S.thd.avg / rate + 0.4 + (S.thd.xtalk === 'On' && S.path.chan === 'Both' ? 2 * S.thd.fft / rate + 0.3 : 0) + (S.thd.range === 'Auto' ? 0.5 : 0) + (S.thd.snr === 'Measured' && S.thd.wave === 'Sine' ? 2 * S.thd.fft / rate + 1 : 0);
    if (meas === 'noise') return S.noise.fft * S.noise.avg / rate + 0.4 + (S.noise.floors === 'Off' ? 0 : (S.noise.floors === 'On' ? 2 : 8) * (32768 / rate + S.analyzer.settle));
    if (meas === 'fr') return S.fr.method === 'Stepped' ? QA.stepTime(QA.stepPoints(S.fr, 'fr').length, 32768, S.fr.dwell) : S.fr.method === 'Noise' ? S.fr.nfft * (S.fr.navg + 1) / 2 / rate + 0.5 : (S.fr.len / rate + 0.5) * (S.fr.sweeps || 1);
    if (meas === 'imp') return S.imp.len / rate + 0.6;
    if (meas === 'trend') return S.trend.duration + S.trend.fft / rate + 1.5;
    if (meas === 'pop') return S.pop.duration + 1;
    if (meas === 'gen') return Math.max(S.gen.duration, S.gen.fft * S.gen.avg / rate) + 1.5;
    if (meas === 'cmrr') return 2 * QA.stepTime(QA.stepPoints({ start: S.cmrr.start, stop: S.cmrr.stop, pts: S.cmrr.pts, spacing: 'Log' }, 'tvf').length, S.cmrr.fft, S.cmrr.dwell) + 3;
    if (meas === 'maxout') return (S.maxout.mode === 'Across frequency' ? Math.max(1, QA.stepPoints({ start: S.maxout.start, stop: S.maxout.stop, pts: S.maxout.pts, spacing: 'Log' }, 'tvf').length) * 9 : S.maxout.mode === 'Burst' ? 24 : 16) * (S.maxout.fft / rate + 0.15);
    if (meas === 'xtalk' && S.xtalk.method === 'Sweep') return 2 * (S.xtalk.len / rate + 0.5);
    if (meas === 'xtalk') return 2 * QA.stepTime(QA.stepPoints({ start: S.xtalk.start, stop: S.xtalk.stop, pts: S.xtalk.pts, spacing: 'Log' }, 'tvf').length, S.xtalk.fft, S.xtalk.dwell);
    if (meas === 'imd') return (S.imd.mode === 'Sweep' ? QA.stepPoints(S.imd, 'tvl', 'imd').length : S.imd.mode === 'Frequency' ? QA.stepPoints({ start: S.imd.fStart, stop: S.imd.fStop, pts: S.imd.fPts, spacing: 'Log' }, 'tvf').length : S.imd.std === 'Multitone' && S.imd.mtExtra === 'On' ? 4 : 1) * (S.imd.fft / rate + 0.25) + (S.imd.drive !== 'Generator' ? 1.5 : 0);
    if (meas === 'wave') return S.wave.fft * S.wave.avg / rate + (S.wave.range === 'Auto' ? 0.6 : 0.3) + (S.wave.drive === 'Output volts' ? 1.5 : 0);
    if (meas === 'zout') return 2 * QA.stepTime(QA.stepPoints({ start: S.zout.start, stop: S.zout.stop, pts: S.zout.pts, spacing: 'Log' }, 'tvf').length, S.zout.fft, S.zout.dwell) + 3;
    return QA.sweepTime(meas, S[meas], QA.stepPoints(S[meas], meas)) * (1 + Math.min(4, (QA.parseList(S[meas].nest) || []).length));
  };

  // -- the header ---------------------------------------------------------------------------------------------------------
  function bar() {
    const st = QA.S.server, a = st.analyzer, page = QA.page(), mode = QA.mode();
    const job = QA.jobActive(st.job) ? st.job : null;
    const live = st.live;
    const conn = a.connected ? (a.demo ? ['warn', 'Demo', 'simulated QA403 · ' + (a.rate / 1000) + ' kHz'] : ['ok', 'QA403', (a.serial ? 'serial ' + a.serial + ' · ' : '') + (a.rate / 1000) + ' kHz']) : ['bad', 'Not connected', a.error ? 'see the Analyzer page' : 'click to connect'];
    const proj = st.project;
    const out = a.outputOn;
    const isMeas = QA.isMeas(page);
    const ticked = QA.ticked(), nT = ticked.length;
    const canLive = page === 'thd' || page === 'noise';
    let runBtn;
    if (job) runBtn = `<button type="button" class="run stop" data-act="stop" title="Cancel: the outputs go silent at once">${svg(ICON.stop, 14, true)}Stop</button>`;
    else if (live) runBtn = `<button type="button" class="run stop" data-act="stop" title="Stop live: the outputs go silent">${svg(ICON.stop, 14, true)}Stop</button>`;
    else if (nT) {
      // measurements are ticked: Run runs those, whichever page is on show
      runBtn = `<button type="button" class="run" data-act="run" ${!a.connected || !proj ? 'disabled' : ''} title="${!proj ? 'Open or make a project first' : !a.connected ? 'Connect the analyzer first' : 'Run the ticked measurement' + (nT === 1 ? '' : 's, in order') + ': ' + esc(ticked.map((x) => QA.titles[x]).join(', '))}">${svg(ICON.play, 14, true)}Run ${nT} ticked</button>`;
    } else {
      runBtn = `<button type="button" class="run" data-act="run" ${!a.connected || !isMeas || !proj ? 'disabled' : ''} title="${!proj ? 'Open or make a project first' : !a.connected ? 'Connect the analyzer first' : !isMeas ? 'Open a measurement to run it, or tick the ones to run' : canLive ? 'Run continuously: readings update several times a second' : 'Run this measurement once'}">${svg(ICON.play, 14, true)}Run</button>`;
    }
    const extra = [];
    if (live) extra.push(`<button type="button" class="tool" data-act="keep" title="Keep what’s on show (its average) as a run in the film strip">Keep</button>`);
    if (!live && !job && proj && isMeas) {
      const dis = !a.connected ? 'disabled' : '';
      if (nT) {                                                 // beside "Run N ticked": the page on show, by itself
        if (canLive) extra.push(`<button type="button" class="tool" data-act="live" ${dis} title="Run ${esc(QA.titles[page])} continuously, whatever is ticked">Live</button>`);
        extra.push(`<button type="button" class="tool" data-act="single" ${dis} title="Run only ${esc(QA.titles[page])}, once, whatever is ticked">Only this</button>`);
      } else if (canLive) extra.push(`<button type="button" class="tool" data-act="single" ${dis} title="One run, kept in the film strip${page === 'thd' ? ', crosstalk included' : ''}">Once</button>`);
      if (QA.REPEAT(page)) extra.push(`<button type="button" class="tool" data-act="repeat" ${dis} title="Run ${esc(QA.titles[page])} again and again until Stop; the last pass is kept">Repeat</button>`);
    }
    if (!live && !job && proj && isMeas) extra.unshift(`<button type="button" class="tool${st.hookup.confirmed ? ' confirmed' : ''}" data-act="check" title="${st.hookup.confirmed ? 'The hookup is confirmed: look at it again' : 'See what will play and what should be connected, and confirm it, before anything runs'}">${st.hookup.confirmed ? '✓ Checked' : 'Check'}</button>`);
    const brand = `<div class="brand"><svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" style="fill: var(--accent)"></rect><path d="M5 18h2.4l1.8-7.5 2.4 11.5 2.6-16 2.4 14 2-5.5h4.4" class="ico" style="stroke: #FFF; stroke-width: 1.8"></path></svg><div class="brand-text"><b>Timbre</b><span class="scope">scope</span><small>Audio analyzer</small></div></div>`;
    const projChip = proj ? `<button type="button" class="chip" data-act="nav" data-page="session" title="The open project: ${esc(proj.path)}">${svg(ICON.session, 14)}<b style="font-weight: 500">${esc(proj.name)}</b></button>`
      : `<span class="chip"><span class="muted">No project open</span></span>`;
    const anaChip = `<button type="button" class="chip num" data-act="nav" data-page="analyzer" title="The analyzer this window uses: open its page"><span class="dot ${conn[0]}"></span><b style="font-weight: 500">${esc(conn[1])}</b><span class="muted">${esc(conn[2])}</span></button>`;
    const themeBtn = `<button type="button" class="tool" data-act="theme" title="${{ dark: 'Dark now: click for light', light: 'Light now: click to follow the Mac’s appearance', auto: 'Following the Mac’s appearance: click for dark' }[QA.S.ui.theme] || 'Appearance'}" aria-label="Switch appearance">${{ dark: '☀', light: '◐', auto: '☾' }[QA.S.ui.theme] || '☀'}</button>`;
    if (!proj) return brand + projChip + anaChip + '<span class="grow"></span>' + themeBtn;    // the welcome screen
    return brand + projChip + anaChip
      + `<span class="grow"></span>`
      + (() => { const H = st.history || {}, say = (x, verb) => (x ? verb + ': ' + x.labels.join(', ') + (x.n > x.labels.length ? ' and ' + (x.n - x.labels.length) + ' more' : '') + ' (' + x.where.join(', ') + ')' : 'Nothing to ' + verb.toLowerCase());
        return `<span class="undo-pair"><button type="button" class="tool" data-act="settings-undo" ${H.undo ? '' : 'disabled'} title="${esc(say(H.undo, 'Undo'))} · ⌥⌘Z" aria-label="Undo the last change to the settings">↶</button><button type="button" class="tool" data-act="settings-redo" ${H.redo ? '' : 'disabled'} title="${esc(say(H.redo, 'Redo'))} · ⌥⇧⌘Z" aria-label="Redo">↷</button>${QA.infoBtn('undo', 'About Undo, Redo and Defaults')}</span>`; })()
      + `<button type="button" class="tool${QA.S.ui.explain ? ' on' : ''}" data-act="explain" aria-pressed="${QA.S.ui.explain}" title="Number the parts of this window and explain them">Explain</button>`
      + `<button type="button" class="tool${QA.S.ui.guide ? ' on' : ''}" data-act="guide" aria-pressed="${QA.S.ui.guide}" title="Show or hide the guide">Guide</button>`
      + `<select id="layoutPick" class="layout-pick" title="How a measurement’s page is arranged" aria-label="Layout">${[['A', 'Settings on the right'], ['B', 'Settings on the left'], ['C', 'Settings above']].map((o) => `<option value="${o[0]}"${QA.S.ui.arr === o[0] ? ' selected' : ''}>${o[1]}</option>`).join('')}</select>`
      + themeBtn
      + `<div class="bar-run" style="position: relative; display: flex; align-items: center; gap: 8px; margin-left: 4px">${badge(3, 'top: -10px; left: -10px')}${out ? `<button type="button" class="pill num on" data-act="outputs-off" title="The outputs are playing (${esc(out)}): press to stop whatever plays and turn them off">` + '<span class="dot"></span><span class="pill-text">Output on · ' + esc(out) + ' · Stop</span></button>' : '<span class="pill num" title="The analyzer’s outputs are silent"><span class="dot"></span>Output off</span>'}${extra.join('')}${runBtn}${QA.infoBtn('run', 'About Run and the output light')}</div>`;
  }

  // -- the navigator ------------------------------------------------------------------------------------------------------
  function nav() {
    const st = QA.S.server, S = st.settings, page = QA.page(), mode = QA.mode(), w = QA.wiring(S.path);
    const job = st.job;
    const item = (id, title, sub, icon, tip) => `<button type="button" class="nav-item${page === id ? ' current' : ''}" data-act="nav" data-page="${id}" aria-current="${page === id}" title="${esc(tip || title)}">${icon ? `<span style="color: ${page === id ? 'var(--accent)' : 'var(--text-3)'}; margin-top: 1px">${svg(icon)}</span>` : ''}<span class="grow"><b>${esc(title)}</b><small class="num">${esc(sub)}</small></span></button>`;
    const status = (id) => {
      const last = (st.runs || []).filter((r) => r.meas === id).pop();
      if (mode === 'sequence' && S.sequence[id]) {
        if (job && job.kind === 'sequence' && job.measurements.indexOf(id) >= 0) {
          const done = job.results.find((r) => r.measurement === id);
          if (done) return done.verdict ? (done.verdict.pass ? ['Pass', 'ok'] : ['Fail', 'bad']) : ['Done', 'plain'];
          if (job.state === 'running') return job.progress.measurement === id ? ['Running', 'live'] : ['Waiting', 'plain'];
        }
        return ['Ready', 'plain'];
      }
      if (job && job.state === 'waiting' && job.progress.measurement === id) return ['Waiting', 'live'];
      if (job && job.state === 'running' && job.progress.measurement === id) return ['Running', 'live'];
      if (st.live && st.live.measurement === id) return ['Live', 'live'];
      if (last && last.verdict !== null && last.verdict !== undefined && S.limits.on) return last.verdict ? ['Pass', 'ok'] : ['Fail', 'bad'];
      return null;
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
      const s = status(id);
      const seq = QA.SEQ.indexOf(id) >= 0;
      const hit = found(id, title, sub);
      if (hit === null) return '';
      shownMeas += 1;
      if (hit && hit !== ' ') sub = hit;
      return `<div class="nav-meas${page === id ? ' current' : ''}">${seq ? `<input type="checkbox" data-set="sequence.${id}" ${S.sequence[id] ? 'checked' : ''} aria-label="Tick ${esc(title)}: Run runs the ticked measurements" title="Tick it and Run runs it, with the others ticked, in order">` : `<input type="checkbox" disabled aria-label="${esc(title)} runs on its own" title="Runs on its own: it stops for you to change the hookup, or needs the jig">`}`
        + `<button type="button" class="nav-item" data-act="nav" data-page="${id}" aria-current="${page === id}"><span class="grow"><b>${esc(title)}</b><small class="num">${esc(sub)}</small></span>${s ? `<span class="status-tag${s[1] === 'live' ? ' pulse' : ''}" style="${tagCss[s[1]]}">${s[0]}</span>` : ''}</button></div>`;
    };
    const later = (topic, title, sub) => `<div class="nav-meas"><input type="checkbox" disabled aria-label="${esc(title)}, later"><button type="button" class="nav-item" data-topic="${topic}" title="Planned: what it will do"><span class="grow"><b style="color: var(--text-3)">${esc(title)}<span class="later-tag">Later</span></b><small>${esc(sub)}</small></span></button></div>`;
    const sess = S.session;
    const a = st.analyzer;
    const dThd = QA.drive('thd');
    const thdSub = S.thd.wave === 'Sine' ? QA.hzShort(S.thd.freq) + ' · ' + (dThd ? (dThd.err ? 'level unset' : QA.outText(dThd.hi, dThd).replace(' RMS', '') + ' out') : m(S.thd.level, 1) + ' dBV') + ' · ' + chText(w) : 'Listen only · ' + rangeText(S.thd.range);
    const frSub = S.fr.method === 'Stepped' ? 'Stepped · ' + QA.stepPoints(S.fr, 'fr').length + ' tones' : (S.fr.method === 'Noise' ? S.fr.noise + ' noise · ' : 'Log sweep · ') + QA.hzShort(S.fr.start) + ' – ' + QA.hzShort(S.fr.stop);
    const nf = QA.stepPoints(S.tvf, 'tvf').length, nl = QA.stepPoints(S.tvl, 'tvl').length;
    const ticked = QA.MEAS.filter((x) => S.sequence[x]);
    const ticksOn = QA.S.ui.ticks || ticked.length > 0;
    // the recipes that fit what is connected, and one's own: a click opens it on the Recipes page
    const want = sess.dut === 'jig' ? '-' : sess.dut;
    const fits = (st.recipes || []).filter((r) => r.kind !== 'planned' && (r.kind === 'user' || !(r.session || {}).dut || (r.session || {}).dut === want));
    const kind = sess.kind || '';
    fits.sort((a, b) => (b.id === kind) - (a.id === kind) || (b.kind === 'user') - (a.kind === 'user'));
    const recipeList = fits.slice(0, 4).map((r) => `<button type="button" class="nav-sub${QA.S.ui.recipeFocus === r.id && page === 'recipes' ? ' current' : ''}" data-act="recipe-open" data-id="${esc(r.id)}" title="${esc(r.about || r.name)}">${esc(r.name)}${r.id === kind ? '<span class="later-tag">for this project</span>' : ''}</button>`).join('');
    const measList = [
      meas('thd', 'Level & distortion', thdSub) + meas('fr', 'Frequency response', frSub) + meas('noise', 'Noise & hum', 'No signal · ' + rangeText(S.noise.range)),
      meas('tvf', 'Frequency sweep', nf + ' frequencies · ≈ ' + QA.secs(QA.estimate('tvf'))) + meas('tvl', 'Level sweep', nl + ' levels · ≈ ' + QA.secs(QA.estimate('tvl')))
      + meas('xtalk', 'Crosstalk sweep', 'Each channel alone · ' + QA.hzShort(S.xtalk.start) + ' – ' + QA.hzShort(S.xtalk.stop)),
      meas('zout', 'Output & input impedance', S.zout.side === 'Input' ? 'Its input · ' + QA.ohms(S.zout.rs) + ' in series' : (QA.loadOhms() > 0 ? QA.loadOhms() + ' Ω' : 'no load') + ' then ' + (+S.zout.load2 > 0 ? S.zout.load2 + ' Ω' : 'no load') + ' · damping factor')
      + meas('cmrr', 'Common-mode rejection', 'Two passes · you rewire the input between them')
      + meas('wave', 'Square & triangle', S.wave.shape + ' · ' + QA.hzShort(S.wave.freq) + ' · ' + (S.wave.drive === 'Output volts' ? S.wave.outVpp + ' Vpp out' : S.wave.vpp + ' Vpp'))
      + meas('imd', 'Intermodulation', S.imd.std + ' · ' + (S.imd.mode === 'Sweep' ? 'against level' : S.imd.mode === 'Frequency' ? 'against frequency' : (QA.drive('imd') ? 'set at the output' : m(S.imd.level, 1) + ' dBV')))
      + meas('maxout', 'Maximum output', S.maxout.target + ' % ' + S.maxout.metric + ' · ' + (S.maxout.mode === 'Across frequency' ? 'across frequency' : QA.hzShort(S.maxout.freq) + (S.maxout.mode === 'Burst' ? ' · burst' : '')))
      + meas('trend', 'Readings over time', (S.trend.signal === 'Tone' ? QA.hzShort(S.trend.freq) + ' · ' + m(S.trend.level, 1) + ' dBV' : 'Listening') + ' · ' + (S.trend.by === 'By hand' ? 'by hand' : QA.clock(S.trend.duration)))
      + meas('gen', 'Signal generator', QA.genText(S.gen).replace(/^an? /, '') + ' · ' + QA.clock(S.gen.duration))
      + meas('pop', 'Switching transients', 'Listens ' + S.pop.duration + ' s · input ' + (S.pop.range ? '+' + S.pop.range : '0') + ' dBV')
      + meas('imp', 'Impedance', S.session.dut === 'jig' ? (S.session.device || 'The part') + ' · ' + S.session.rs + ' Ω jig' : 'Through a series resistor: the jig'),
    ];
    const findBox = `<div class="nav-find"><input id="navFind" data-live type="search" value="${esc(QA.S.ui.navFind || '')}" placeholder="Find a measurement or a setting" aria-label="Find a measurement or a setting" autocomplete="off" spellcheck="false"></div>`;
    return badge(1, 'top: 6px; right: 8px')
      + `<div><div class="nav-head">Project</div>${item('session', sess.name || 'Project', sess.dut === 'none' ? 'Loopback check, no device' : sess.dut === 'jig' ? 'Impedance jig · ' + (sess.device || 'a part') : [sess.device || 'A device', sess.tubes].filter(Boolean).join(' · '), ICON.session, 'The open project: its name, what is connected, who is measuring; save a copy, open another')}${item('recipes', 'Recipes', (() => { const rr = (QA.S.server.recipeRuns || []); const l = rr[rr.length - 1]; const j = QA.S.server.job; return j && j.kind === 'recipe' && QA.jobActive(j) ? j.recipe.name + ' · step ' + (j.progress.index + 1) + ' of ' + j.progress.of : l ? l.name + ' · ' + l.passed + ' passed, ' + l.failed + ' failed' : 'A kind of device, measured whole'; })(), 'M5 6.5h14M5 12h14M5 17.5h8', 'Recipes: a list of steps run as one job, built in for each kind of device or your own')}${recipeList ? `<div class="nav-subs">${recipeList}</div>` : ''}</div>`
      + `<div><div class="nav-head">Hardware</div>${item('analyzer', 'Analyzer', a.connected ? (a.demo ? 'Demo · ' : 'QA403 · ') + (a.rate / 1000) + ' kHz' : 'Not connected', ICON.analyzer)}${item('signal', 'Signal path', (w.mixed ? 'Mixed' : S.path.mode) + ' · ' + chText(w), ICON.signal)}</div>`
      + `<div class="${ticksOn ? '' : 'no-ticks'}"><div class="nav-head" style="position: relative">${badge(2, 'top: -8px; left: -6px')}<span class="grow">Measurements</span>${QA.infoBtn('nav_find', 'About the list')}</div>${findBox}`
      + `<div class="nav-ticks"><button type="button" class="link" data-act="ticks-toggle" ${ticked.length ? 'disabled' : ''} title="${ticked.length ? 'Untick them all to hide the boxes' : ticksOn ? 'Hide the tick boxes' : 'Show a tick box beside each measurement: Run then runs the ticked ones in order'}">${ticked.length ? ticked.length + ' ticked: Run runs them' : ticksOn ? 'Hide the tick boxes' : 'Tick several…'}</button>${QA.infoBtn('mode', 'About ticking measurements')}</div>`
      + (q && !shownMeas ? `<div class="muted" style="font-size: 12px; padding: 6px 8px">Nothing has “${esc(QA.S.ui.navFind.trim())}” in its name or its settings.</div>` : '')
      + measList[0]
      + (measList[1] ? `<div class="nav-head sub">Stepped sweeps${QA.infoBtn('stepped', 'About stepped sweeps')}</div>` + measList[1] : '')
      + (measList[2] ? `<div class="nav-head sub">Other tests</div>` + measList[2] : '')
      + `</div>`;
  }

  // -- the title bar: what's on show, and how the settings differ from it -----------------------------------------------------
  // The signal's path as the page is set, left to right: what plays, out of where, through what, into where, read how.
  function chainLine(page) {
    const S = QA.settings(), g = S[page] || {}, w = QA.wiring(S.path), ss = S.session;
    const arrow = ' → ';
    const plays = QA.needsTone(page) ? QA.playText(page).replace(/ \(.*$/, '') : 'Nothing played';
    const outs = QA.needsTone(page) ? 'OUT ' + (S.path.chan === 'Both' ? 'L, R' : S.path.chan === 'Left' ? 'L' : 'R') + ' ' + (w.out === 'balanced' ? 'balanced' : 'unbalanced') : null;
    const through = ss.dut === 'device' ? (ss.device || 'the device') + (+ss.load > 0 ? ' into ' + ss.load + ' Ω' : '') : ss.dut === 'jig' ? 'the jig, ' + ss.rs + ' Ω' : 'cables only';
    const ext = +S.path.extL || +S.path.extR ? ' behind ' + sg(Math.min(+S.path.extL || 0, +S.path.extR || 0), 0) + ' dB' : '';
    const range = g.range === undefined ? '' : g.range === 'Auto' ? ', range automatic' : ', ' + (+g.range ? '+' + g.range : '0') + ' dBV range';
    const ins = 'IN L, R ' + (w.in === 'balanced' ? 'balanced' : 'unbalanced') + ext + range;
    const n = g.fft || g.len;
    const read = [n ? QA.kpts(n) + ' points' : '', g.win || '', g.band ? (g.band === 'Custom' ? QA.hzShort(g.lo) + ' – ' + QA.hzShort(g.hi) : g.band.replace('-', ' Hz – ').replace(/k$/, ' kHz')) : '', g.weight && g.weight !== 'None' ? g.weight + '-weighted' : ''].filter(Boolean).join(', ');
    return [plays, outs, through, ins, read].filter(Boolean).join(arrow);
  }

  function runLine(page) {
    const st = QA.S.server;
    if (st.live && st.live.measurement === page) {
      const lv = st.live;
      if (lv.probing) return 'Live · ' + lv.probing + ' · then ' + QA.playText(page);
      return 'Live · ' + (lv.drive ? 'generator ' + sg(lv.drive.generatorDbv, 2) + ' dBV for ' + lv.drive.text + ' · ' : '') + (lv.clockSettling > 0 ? 'waiting ' + Math.ceil(lv.clockSettling) + ' s for the clock to settle after the rate change · ' : '') + lv.blocks + ' blocks · ' + lv.averaged + ' of ' + lv.of + ' averaged' + (lv.dropped ? ' · ' + lv.dropped + ' dropped' : '') + (lv.underruns ? ' · ' + lv.underruns + ' underruns' : '') + ' · ' + QA.playText(page);
    }
    const r = QA.S.results[page];
    const res = r && r.results;
    if (!res) return 'Not run yet · will play ' + QA.playText(page);
    const run = (st.runs || []).find((x) => x.id === r.runId) || {};
    const parts = ['Run ' + r.runId + (run.name ? ' “' + run.name + '”' : '') + ' · ' + day(run.created) + ' ' + time(run.created)];
    parts.push(run.dut === 'device' ? (run.device || 'device') : 'loopback check');
    if ((run.flags || []).length) parts.push('suspect: ' + run.flags[0].text.replace(/(: |\. |\.$).*$/, '').toLowerCase());    // its first clause: a decimal point is not its end
    if (run.wiring) parts.push(run.wiring);
    const rd = res.drive;
    const lvText = (dbv) => (rd ? rd.text + ' out (' + m(dbv, 2) + ' dBV in)' : m(dbv, 1) + ' dBV');
    if (page === 'thd') parts.push(res.tone ? QA.hzShort(res.tone.hz) + ' at ' + lvText(res.tone.dbv) : 'listen only');
    if (page === 'fr') parts.push((res.method === 'Stepped' ? 'stepped' : res.method === 'Noise' ? (res.noise || '').toLowerCase() + ' noise' : 'log sweep') + ' at ' + lvText(res.level));
    if (page === 'tvf') parts.push(res.steps.length + ' tones at ' + lvText(res.level));
    if (page === 'tvl') parts.push(res.steps.length + ' levels at ' + QA.hzShort(res.freq) + (rd ? ', set at the output' : ''));
    if (page === 'imp') parts.push((res.part || 'the part') + ' through ' + res.rs + ' Ω at ' + m(res.level, 1) + ' dBV');
    if (page === 'gen') parts.push('played ' + res.signal.text + ' at ' + m(res.signal.dbv, 1) + ' dBV for ' + QA.clock(res.signal.playedS));
    if (page === 'pop') parts.push('listened for ' + m(res.duration, 1) + ' s');
    if (page === 'cmrr') parts.push(res.graph.f.length + ' tones at ' + m(res.level, 1) + ' dBV, differential then common mode');
    if (page === 'trend') parts.push(res.points + ' readings over ' + QA.clock(res.duration) + ' · ' + (res.signal === 'Tone' ? QA.hzShort(res.freq) + ' at ' + m(res.level, 1) + ' dBV' : 'listening'));
    if (page === 'maxout') parts.push(res.target + ' % ' + res.metric + ' · ' + (res.mode === 'Across frequency' ? res.points.length + ' frequencies' : QA.hzShort(res.freq)) + ' · ' + res.steps.length + ' levels tried');
    if (page === 'xtalk') parts.push((res.directions.LR.f || []).length + ' tones each way at ' + lvText(res.level));
    if (page === 'imd') parts.push(res.std + ' · ' + (res.mode === 'Sweep' ? res.steps.length + ' levels' : res.mode === 'Frequency' ? res.steps.length + ' frequencies at ' + lvText(res.level) : 'at ' + lvText(res.level)));
    if (page === 'wave') parts.push(res.shape.toLowerCase() + ' ' + QA.hzShort(res.freq) + ', ' + (rd ? rd.text + ' out (' + m(res.vpp, 3) + ' Vpp in)' : m(res.vpp, 3) + ' Vpp'));
    if (page === 'zout') parts.push(res.graph.f.length + ' tones at ' + lvText(res.level) + ' · ' + (res.side === 'input' ? 'its input: direct, then through ' + QA.ohms(res.rs) + ' in series' : res.loads.map((x) => (x > 0 ? x + ' Ω' : 'no load')).join(' then ')));
    if (res.inputRange !== undefined && res.inputRange !== null) parts.push('input ' + (res.inputRange ? '+' + res.inputRange : '0') + ' dBV');
    if (res.averages > 1) parts.push(res.averages + ' averages');
    if (run.live) parts.push('kept from live');
    if (run.sequence) parts.push('sequence ' + run.sequence);
    return parts.join(' · ');
  }
  function titlebar() {
    const st = QA.S.server, page = QA.page();
    const titles = { session: 'Project', analyzer: 'Analyzer', signal: 'Signal path', recipes: 'Recipes' };
    let title = QA.titles[page] || titles[page];
    let sub = '';
    const notes = [];
    let chain = '';
    if (QA.isMeas(page)) {
      sub = runLine(page);
      chain = chainLine(page);
      const ch = st.changes[page] || { run: [], applied: [] };
      const uniq = (list) => list.map((c) => c.label).filter((v, i, a) => a.indexOf(v) === i);
      if (ch.run.length) notes.push(`<span class="note amber" title="These settings changed since the run on show: they apply to the next run">Next run: ${esc(uniq(ch.run).join(', '))}<button type="button" class="undo" data-act="revert" data-kind="run" title="Put them back as the run on show had them">Undo</button>${QA.infoBtn('changed', 'About changed settings')}</span>`);
      if (ch.applied.length) notes.push(`<span class="note blue" title="These settings changed since the run on show; the readings already use them">Applied: ${esc(uniq(ch.applied).join(', '))}<button type="button" class="undo" data-act="revert" data-kind="applied" title="Put them back as the run on show had them">Undo</button>${QA.infoBtn('changed', 'About changed settings')}</span>`);
      const hk = st.hookup;
      if (hk.confirmed && QA.needsTone(page)) notes.push(`<span class="note plain" title="Confirmed by ${esc(hk.confirmedBy || '')}">Hookup confirmed ${esc(time(hk.confirmedAt))}<button type="button" class="undo" data-act="hookup-revoke" title="Withdraw it: the next tone asks again">Withdraw</button></span>`);
      notes.push(`<button type="button" class="toggle${st.settings.limits.on ? ' on' : ''}" data-set="limits.on" data-v="${!st.settings.limits.on}" aria-pressed="${st.settings.limits.on}" title="Show pass/fail against the limits">Limits</button>`);
      notes.push(`<button type="button" class="toggle" data-act="report-open" title="A PDF of this project’s runs: choose which, and what goes in">Report…</button>`);
    } else if (page === 'session') {
      const s = st.settings.session;
      sub = (s.dut === 'none' ? 'Loopback check, no device' : [s.device || 'A device', s.model, s.tubes].filter(Boolean).join(' · ')) + (s.operator ? ' · ' + s.operator : '') + ' · ' + st.project.runs + ' runs';
    } else if (page === 'analyzer') {
      const a = st.analyzer;
      const dd = st.settings.analyzer.demoDevice || 'Loopback';
      sub = a.connected ? (a.demo ? 'A simulated QA403' + (dd === 'Loopback' ? ', wired as a balanced stereo loopback' : ' into a simulated ' + { 'Line stage': 'valve line stage', 'Push-pull amp': 'EL84 push-pull amp', 'Single-ended amp': '300B single-ended amp', 'Feedback loop': 'feedback loop, by injection' }[dd]) : 'QuantAsylum QA403 on USB, straight from the Mac · no virtual machine, no QA40x application') : 'Not connected';
    } else if (page === 'recipes') {
      const n = (st.recipes || []).filter((r) => r.kind !== 'planned').length, runs = (st.recipeRuns || []).length;
      sub = n + ' recipes: built in for each kind of device, and your own' + (runs ? ' · run ' + runs + ' time' + (runs === 1 ? '' : 's') + ' in this project' : '');
    } else sub = 'How the analyzer and the device connect, both channels';
    return `<div style="display: flex; flex-direction: column; gap: 3px; min-width: 0"><h1>${esc(title)}</h1><div class="sub num">${esc(sub)}</div>${chain ? `<div class="chain num" title="${esc('Next run: ' + chain)}">Next run: ${esc(chain)}${QA.infoBtn('chain', 'About this line')}</div>` : ''}</div><div class="chips">${notes.join('')}</div>`;
  }

  // -- banners: not connected, errors, the job, the after-run checks ----------------------------------------------------------
  function banners() {
    const st = QA.S.server, page = QA.page(), out = [];
    const a = st.analyzer;
    if (!a.connected) {
      out.push(`<div class="banner warn"><span class="grow">${esc(a.error || 'The analyzer isn’t connected.')}${QA.infoBtn('reconnect', 'About a lost analyzer')}</span>${a.reconnecting ? '<span class="pulse">Looking for it…</span><button type="button" data-act="disconnect" title="Stop looking for the analyzer">Stop looking</button>' : QA.S.ui.connecting ? '<span>Connecting…</span>' : `<button type="button" data-act="connect">Connect</button><button type="button" data-act="connect-demo">Use demo mode</button>`}</div>`);
    }
    if (st.error && st.error !== QA.S.ui.dismissed && a.connected) out.push(`<div class="banner bad"><span class="grow">${esc(st.error)}</span><button type="button" data-act="dismiss">Dismiss</button></div>`);
    const job = st.job;
    if (job && job.state === 'waiting' && job.prompt) {
      const ans = job.prompt.note ? `<span class="field" style="width: 200px; flex: none"><input id="jobAnswer" value="${esc(QA.S.ui.jobAnswer || '')}" placeholder="${esc(job.prompt.note)}" aria-label="${esc(job.prompt.note)}" autocomplete="off" spellcheck="false"></span>` : '';
      out.push(`<div class="banner warn wait"><span class="dot live pulse"></span><span class="grow"><b>${esc(job.recipe ? job.recipe.name + ', step ' + (job.progress.index + 1) + ' of ' + job.progress.of : QA.titles[job.progress.measurement] || 'The measurement')} is waiting for you.</b> ${esc(job.prompt.text)} The outputs are silent until then.</span>${ans}<button type="button" class="primary" data-act="job-continue">Done: continue</button><button type="button" class="small-btn" data-act="stop">Cancel</button>${QA.infoBtn('job_wait', 'About this pause')}</div>`);
    }
    if (job && job.state === 'running') {
      const p = job.progress;
      const frac = p.of ? (p.index + (p.n ? Math.min(p.k, p.n) / p.n : 0)) / p.of : 0;
      out.push(`<div class="progress"><span class="dot live pulse"></span><b style="font-weight: 600">${esc(job.kind === 'sequence' ? 'Sequence ' + (p.index + 1) + ' of ' + p.of + ': ' : '')}${esc(QA.titles[p.measurement] || 'Starting')}</b><span class="muted num">${esc(p.message || '')}${p.n > 1 ? ' · ' + p.k + ' of ' + p.n : ''}</span><span class="track"><span class="fill" style="display: block; width: ${(100 * frac).toFixed(1)}%"></span></span><button type="button" class="small-btn" data-act="stop">Cancel</button>${QA.infoBtn('job', 'About running')}</div>`);
    }
    if (st.live && st.live.error) out.push(`<div class="banner bad"><span class="grow">Live stopped: ${esc(st.live.error)}</span></div>`);
    // sticky warnings: they stay until cleared, so a clip or a drop between glances isn't missed
    const al = st.alerts || {};
    const times = (n) => (n === 1 ? 'once' : n === 2 ? 'twice' : n + ' times');
    const when = (x) => (x.last || '').slice(11, 16);
    if (al.clipped) out.push(`<div class="banner bad"><span class="grow"><b>The input clipped</b> ${times(al.clipped.count)}, last in ${esc(al.clipped.where)} at ${esc(when(al.clipped))}. Readings from a clipped block are wrong: choose a higher input range (or Auto) and measure again.</span><button type="button" data-act="alert-clear" data-kind="clipped">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    if (al.glitch) out.push(`<div class="banner warn"><span class="grow"><b>Live mode caught a glitch</b> ${times(al.glitch.count)}, last at ${esc(when(al.glitch))}: ${esc(al.glitch.where)}. A sharp step that doesn’t repeat: a crackle, a dropout, a valve or a joint making intermittent contact. Tap things while you watch to find it.</span><button type="button" data-act="alert-clear" data-kind="glitch">Clear</button>${QA.infoBtn('glitches', 'About the glitch catcher')}</div>`);
    // the recorder: while live, what the inputs hear goes to a WAV file
    const rec = st.live && st.live.recording;
    if (rec) out.push(`<div class="banner ${rec.done ? 'ok' : 'warn'}"><span class="grow">${rec.done ? '<b>Recorded</b> ' + esc(QA.secs(rec.seconds)) + ' of the inputs to ' + esc(rec.path.split('/').slice(-2).join('/')) : '<span class="dot live pulse"></span> <b>Recording</b> the inputs: ' + esc(m(rec.seconds, 1)) + ' of ' + esc(m(rec.of, 0)) + ' s'}</span>${rec.done ? `<button type="button" data-act="reveal" data-path="${esc(rec.path)}">Show in Finder</button>` : '<button type="button" data-act="record-stop">Stop</button>'}${QA.infoBtn('recorder', 'About the recorder')}</div>`);
    if (al.dropped) out.push(`<div class="banner warn"><span class="grow"><b>Live mode lost data</b> ${times(al.dropped.count)}, last in ${esc(al.dropped.where)} at ${esc(when(al.dropped))}: the Mac fell behind the analyzer for a moment. The averages started again; single runs aren’t affected.</span><button type="button" data-act="alert-clear" data-kind="dropped">Clear</button>${QA.infoBtn('alerts', 'About these warnings')}</div>`);
    if (QA.isMeas(page)) {
      const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
      const r = live || QA.S.results[page];
      const checks = r && r.results ? r.results.checks || [] : [];
      checks.filter((c) => !(al.clipped && /^The input clipped/.test(c.text))).forEach((c) => out.push(`<div class="banner ${c.level === 'ok' ? 'ok' : c.level === 'bad' ? 'bad' : 'warn'}"><span class="grow">${esc(c.text)}</span>${QA.infoBtn('session_check', 'About the after-run check')}</div>`));
    }
    return out.join('');
  }

  // -- the sequence table -----------------------------------------------------------------------------------------------------
  function sequence() {
    const st = QA.S.server, S = st.settings;
    const ms = QA.MEAS.filter((x) => S.sequence[x]);
    const job = st.job && st.job.kind === 'sequence' ? st.job : null;
    const unit = { thd: 'dB', fr: 'dB', noise: 'dBV', tvf: 'dB', tvl: 'dB', wave: '%', imd: 'dB', xtalk: 'dB', pop: 'V' };
    const limLabel = { thd: 'THD+N ≤', fr: 'Within ±', noise: 'Noise ≤', tvf: 'Worst ≤', tvl: '−20 to 0 dBV ≤', wave: 'Overshoot ≤', imd: 'IMD ≤', xtalk: 'Worst ≤', pop: 'Peak ≤' };
    const grid = 'grid-template-columns: 92px minmax(0, 2fr) minmax(0, 1.8fr) minmax(0, 1.5fr) 70px';
    const loads = QA.seqLoads();
    const total = ms.reduce((a, x) => a + QA.estimate(x), 0) * loads.length;
    let pass = 0, fail = 0;
    // one row for each measurement, into each load when a ticked run goes through several
    const units = loads.length > 1 ? [].concat(...loads.map((l) => ms.map((x) => ({ x, load: l })))) : ms.map((x) => ({ x, load: null }));
    const rows = units.map((u, k) => {
      const x = u.x;
      let status = ['Ready', 'plain'], result = '—', color = 'var(--text-2)', t = '≈ ' + QA.secs(QA.estimate(x));
      if (job) {
        const done = job.results.find((r) => r.measurement === x && (u.load === null || r.load === u.load));
        if (done) {
          result = done.summary || 'Done';
          if (done.verdict) { status = done.verdict.pass ? ['Pass', 'ok'] : ['Fail', 'bad']; if (done.verdict.pass) pass++; else { fail++; color = 'var(--danger)'; } } else status = ['Done', 'plain'];
          const run = (st.runs || []).find((r) => r.id === done.runId);
          t = run ? time(run.created) : '';
          if (job.state === 'cancelled' && job.results[job.results.length - 1] === done && /^cancelled/.test((QA.S.results[x] && QA.S.results[x].results && QA.S.results[x].results.stopped) || '')) status = ['Cancelled', 'plain'];
        } else if (job.state === 'running' || job.state === 'waiting') status = (u.load === null ? job.progress.measurement === x : job.progress.index === k) ? [job.state === 'waiting' ? 'Asking' : 'Running', 'live'] : ['Waiting', 'plain'];
        else if (job.state === 'cancelled' || job.state === 'failed') status = ['Not run', 'plain'];
      }
      const css = { ok: 'background: var(--ok-weak); color: var(--ok)', bad: 'background: var(--danger-weak); color: var(--danger)', live: 'background: var(--accent-weak); color: var(--accent)', plain: 'color: var(--text-3)' }[status[1]];
      return `<div class="table-row num" style="${grid}; align-items: center"><span><span class="status-cell${status[1] === 'live' ? ' pulse' : ''}" style="${css}">${status[0]}</span></span><span><button type="button" class="linkish" style="color: var(--text)" data-act="nav" data-page="${x}">${esc(QA.titles[x])}</button>${u.load === null ? '' : ' <span class="muted">· ' + u.load + ' Ω</span>'}</span><span style="color: ${color}">${esc(u.load === null ? result : result.replace(/^[\d.]+ Ω: /, ''))}</span><span style="display: flex; align-items: center; gap: 6px; color: var(--text-2); font-size: 12px">${esc(limLabel[x])}<input class="limit-input num" data-set="limits.${x}" value="${esc(m(S.limits[x], x === 'fr' ? 3 : 1))}" aria-label="${esc(QA.titles[x])} limit">${unit[x]}</span><span class="muted">${esc(t)}</span></div>`;
    });
    const doneAll = job && job.state !== 'running' && job.state !== 'waiting';
    const verdict = doneAll && (pass || fail) ? `<span class="verdict ${fail ? 'fail' : 'pass'}">${fail ? fail + ' of ' + (pass + fail) + ' fail' : 'All ' + pass + ' pass'}</span>` : '';
    return `<div class="card-head"><b>Ticked: what Run runs</b>${QA.infoBtn('seq', 'About the ticked measurements')}<span class="muted num" style="font-size: 12px">${ms.length} measurement${ms.length === 1 ? '' : 's'}${loads.length > 1 ? ' into ' + loads.map((v) => v + ' Ω').join(', then ') : ''} · about ${QA.secs(total)}${job ? ' · ' + job.id + ' ' + job.state : ''}</span><span class="grow"></span>${verdict}<button type="button" class="small-btn" data-act="report-open" ${st.runs.length ? '' : 'disabled'}>Report…</button><button type="button" class="small-btn" data-act="report" data-fmt="csv" ${st.runs.length ? '' : 'disabled'}>Data (CSV)</button></div>`
      + `<div class="table-head num" style="${grid}"><span>Status</span><span>Measurement</span><span>Result, L / R</span><span>Limit</span><span>Time</span></div>`
      + (rows.length ? rows.join('') : '<div class="table-row muted">Tick measurements in the navigator and Run runs them in order.</div>')
      + (rows.length ? `<details class="seq-asks"${ms.some((x) => (S.prompts || {})[x]) ? ' open' : ''}><summary>Ask before a measurement${QA.infoBtn('seq_prompt', 'About asking before a measurement')}</summary>`
        + ms.map((x) => `<div class="table-row" style="grid-template-columns: minmax(0, 1fr) minmax(0, 2.5fr); align-items: center"><span>${esc(QA.titles[x])}</span><span class="field"><input data-set="prompts.${x}" value="${esc((S.prompts || {})[x] || '')}" placeholder="Nothing: it starts at once" aria-label="Ask before ${esc(QA.titles[x])}" spellcheck="false"></span></div>`).join('') + '</details>' : '');
  }

  // -- the steps table (stepped sweeps) ------------------------------------------------------------------------------------------
  function steps(page) {
    const r = QA.S.results[page];
    const res = r && r.results;
    if (!res || !res.steps) return '';
    const rows = res.steps;
    const tvf = page === 'tvf';
    // A level sweep set at the output: the generator level each step played, and what each channel put out in watts or volts.
    const d = !tvf && res.drive, U = d ? d.unit : '', ok = d ? (U === 'W' ? 'watts' : 'volts') : '';
    const grid = 'grid-template-columns: 34px minmax(0, 1.1fr) minmax(0, 0.8fr) repeat(6, minmax(0, 1fr)) 52px';
    const cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r)';
    const heads = tvf ? [['i', '#'], ['x', 'Frequency'], ['in', 'Input'], ['Lgain', 'L gain', cl], ['Lphase', 'L phase', cl], ['Lthdn', 'L THD+N', cl], ['Rgain', 'R gain', cr], ['Rphase', 'R phase', cr], ['Rthdn', 'R THD+N', cr], ['', 'Reads']]
      : [['i', '#'], ['x', d ? 'Generator, dBV' : 'Set, dBV'], ['in', 'Input'], [d ? 'Lout' : 'Llevel', d ? 'L out, ' + U : 'L level', cl], ['Lgain', 'L gain', cl], ['Lthdn', 'L THD+N', cl], [d ? 'Rout' : 'Rlevel', d ? 'R out, ' + U : 'R level', cr], ['Rgain', 'R gain', cr], ['Rthdn', 'R THD+N', cr], ['', 'Reads']];
    // sorted by a click on a heading; each row keeps its step number, and whether the input range changed going into it
    const table = 'steps-' + page;
    const numbered = rows.map((st, k) => ({ s: st, i: k, changed: k > 0 && rows[k - 1].inputRange !== st.inputRange }));
    const sortVal = (o, k) => { if (k === 'i') return o.i; if (k === 'x') return tvf ? o.s.f : o.s.dbv; if (k === 'in') return o.s.inputRange; const c = o.s[k[0]], f = k.slice(1); return !c ? null : f === 'out' ? c[ok] : c[f]; };
    const outOf = (o) => (o && o[ok] !== null && o[ok] !== undefined ? +o[ok].toPrecision(4) + '' : '—');
    const cell = (x) => (Array.isArray(x) ? `<span style="${x[1]}">${esc(x[0])}</span>` : `<span>${esc(x)}</span>`);
    const v = (o, k, dp, signed, suf) => (o ? (signed ? sg(o[k], dp) : m(o[k], dp)) + (suf || '') : '—');
    const body = QA.sortRows(numbered, table, sortVal, 'i', 1).map((o) => {
      const s = o.s, i = o.i;
      const inp = `<span style="color: ${o.changed ? 'var(--accent)' : 'var(--text-2)'}">${s.inputRange ? '+' + s.inputRange : '0'} dBV${s.overloaded ? ' ⚠' : ''}</span>`;
      const reads = `<span style="color: ${s.settled === false ? 'var(--warn)' : 'var(--text-3)'}" title="${s.settled === false ? 'Never settled' : 'Readings taken'}">${s.tries}${s.settled === false ? ' ✕' : ''}</span>`;
      const cells = tvf ? [String(i + 1), QA.hz(s.f)] : [String(i + 1), sg(s.dbv, 1)];
      const rest = tvf ? [v(s.L, 'gain', 4, true), v(s.L, 'phase', 3, true, '°'), v(s.L, 'thdn', 1), v(s.R, 'gain', 4, true), v(s.R, 'phase', 3, true, '°'), v(s.R, 'thdn', 1)]
        : [d ? outOf(s.L) : v(s.L, 'level', 3), v(s.L, 'gain', 4, true), v(s.L, 'thdn', 1), d ? outOf(s.R) : v(s.R, 'level', 3), v(s.R, 'gain', 4, true), v(s.R, 'thdn', 1)];
      const on = QA.S.ui.stepPick && QA.S.ui.stepPick.run === r.runId && QA.S.ui.stepPick.i === i;
      return `<div class="table-row num pick${on ? ' on' : ''}" style="${grid}" data-act="step-pick" data-i="${i}" data-run="${esc(r.runId)}" title="Show this step’s spectrum and waveform">${cells.map(cell).join('')}${inp}${rest.map(cell).join('')}${reads}</div>`;
    }).join('');
    // the picked step's spectrum and waveform, beside the table
    const pk = QA.S.ui.stepPick && QA.S.ui.stepPick.run === r.runId ? QA.S.ui.stepPick : null;
    const pv = pk && QA.S.stepPrev[pk.run + ':' + pk.i];
    const preview = !pk ? `<div class="muted" style="font-size: 12px; padding: 8px 2px 2px">Click a step for its spectrum and waveform.</div>`
      : `<div class="card-head" style="margin-top: 10px"><b>Step ${pk.i + 1}</b><span class="muted num" style="font-size: 12px">${pv ? esc((tvf ? QA.hz(pv.f) + ' · ' : sg(pv.dbv, 1) + ' dBV · ') + 'input +' + pv.inputRange + ' dBV · ' + pv.window + ' window') : 'loading…'}${pv && pv.overloaded ? ' · <b style="color: var(--danger)">clipped</b>' : ''}</span><span class="grow"></span><button type="button" class="small-btn" data-act="step-move" data-d="-1"${pk.i > 0 ? '' : ' disabled'}>‹ Previous</button><button type="button" class="small-btn" data-act="step-move" data-d="1"${pk.i < rows.length - 1 ? '' : ' disabled'}>Next ›</button><button type="button" class="info" data-act="step-close" aria-label="Close the preview">✕</button></div>`
        + `<div class="step-prev"><canvas id="prevSpec"></canvas><canvas id="prevWave"></canvas></div>`;
    return `<div class="card-head"><b>Every step</b>${QA.infoBtn('steps_table', 'About the steps table')}<span class="muted num" style="font-size: 12px">${rows.length} steps, both channels${res.stopped ? ' · stopped: ' + esc(res.stopped) : ''}</span><span class="grow"></span><button type="button" class="small-btn" data-act="report" data-fmt="csv" data-run="${esc(r.runId)}">Data (CSV)</button></div>`
      + `<div class="table-scroll"><div class="table-head num" style="${grid}">${QA.sortHead(table, heads, 'i', 1)}</div>${body}</div>` + preview;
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
    return heads.map((h) => (h[0] ? `<button type="button" class="sort-head${st.key === h[0] ? ' on' : ''}" data-act="sort" data-table="${table}" data-key="${h[0]}" style="${h[2] || ''}" title="Sort by this column">${esc(h[1])}${st.key === h[0] ? (st.dir > 0 ? ' ▲' : ' ▼') : ''}</button>` : `<span style="${h[2] || ''}">${esc(h[1])}</span>`)).join('');
  };

  // -- the harmonics table: every harmonic to H20, both channels, with phase ---------------------------------------------------------
  function harmonics(page) {
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live || QA.S.results[page];
    const res = r && r.results;
    if (!QA.isThd(page) || !res || !res.channels || !res.channels.L || !res.channels.L.harmonics) return '';
    const L = res.channels.L.harmonics, Rr = res.channels.R.harmonics;
    const rows = L.map((h, i) => ({ n: h.n, hz: h.hz, L: h, R: Rr[i] || {} }));
    if (!rows.length) return '';
    const val = (x, k) => (k === 'n' ? x.n : k === 'sim' ? ((QA.simHarmonics()[0] || { t: { harmonics: [] } }).t.harmonics.find((h) => h.n === x.n) || {}).dbc : k === 'dbcL' ? x.L.dbc : k === 'dbcR' ? x.R.dbc : k === 'phL' ? x.L.phase : k === 'phR' ? x.R.phase : x.n);
    const sorted = QA.sortRows(rows, 'harm', val, 'n', 1);
    const cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r)';
    // a transient from LTspice, ticked: its harmonics in a column of their own
    const sim = page === 'thd' ? QA.simHarmonics()[0] : null;
    const simOf = (n) => { const h = sim && sim.t.harmonics.find((x) => x.n === n); return h && h.dbc > -160 ? m(h.dbc, 1) + ' dBc · ' + sg(h.phase, 0) + '°' : '—'; };      // under −160 dBc: the arithmetic's own floor
    const grid = 'grid-template-columns: 70px minmax(0, 1fr) minmax(0, 1.5fr) minmax(0, 0.9fr) minmax(0, 0.7fr) minmax(0, 1.5fr) minmax(0, 0.9fr) minmax(0, 0.7fr)' + (sim ? ' minmax(0, 1.3fr)' : '');
    const lvl = (h) => (h.dbc === null || h.dbc === undefined ? '—' : m(h.dbc, 1) + ' dBc · ' + QA.pct(h.dbc));
    const dbv = (h) => (h.dbc === null || h.dbc === undefined ? (h.floorDbc !== null && h.floorDbc !== undefined ? 'floor ' + m(h.floorDbc, 0) : '—') : m(h.dbv, 1) + ' dBV');
    const ph = (h) => (h.phase === null || h.phase === undefined ? '—' : sg(h.phase, 0) + '°');
    const body = sorted.map((x) => `<div class="table-row num" style="${grid}"><span>H${x.n}</span><span>${esc(QA.hz(x.hz))}</span><span style="${cl}">${esc(lvl(x.L))}</span><span style="${cl}">${esc(dbv(x.L))}</span><span style="${cl}">${esc(ph(x.L))}</span><span style="${cr}">${esc(lvl(x.R))}</span><span style="${cr}">${esc(dbv(x.R))}</span><span style="${cr}">${esc(ph(x.R))}</span>${sim ? `<span class="sim-col">${esc(simOf(x.n))}</span>` : ''}</div>`).join('');
    const seen = rows.filter((x) => (x.L.dbc !== null && x.L.dbc !== undefined) || (x.R.dbc !== null && x.R.dbc !== undefined)).length;
    // the same as bars: each harmonic's level against the tone, left and right, on a scale of dB; the noise there as a tick
    const okv = (v) => v !== null && v !== undefined && isFinite(v);
    const shownBars = rows.filter((x) => x.n <= 12);
    const levels = [];
    shownBars.forEach((x) => ['L', 'R'].forEach((c) => { if (okv(x[c].dbc)) levels.push(x[c].dbc); if (okv(x[c].floorDbc)) levels.push(x[c].floorDbc); }));
    let bars = '';
    if (seen && levels.length) {
      const top = Math.min(0, Math.ceil((Math.max.apply(null, levels) + 2) / 10) * 10), bottom = Math.min(top - 40, Math.floor(Math.min.apply(null, levels) / 10) * 10);
      const hOf = (v) => Math.max(0, Math.min(100, 100 * (v - bottom) / (top - bottom)));
      const grid2 = [];
      for (let g = top; g >= bottom; g -= (top - bottom > 80 ? 20 : 10)) grid2.push(`<span class="hb-grid" style="bottom: ${hOf(g)}%"><i>${m(g, 0)}</i></span>`);
      const col = (x) => `<div class="hb-col" title="H${x.n} · ${esc(QA.hz(x.hz))} · L ${esc(lvl(x.L))} · R ${esc(lvl(x.R))}">`
        + ['L', 'R'].map((c) => `<span class="hb-slot">${okv(x[c].floorDbc) ? `<i class="hb-floor" style="bottom: ${hOf(x[c].floorDbc)}%"></i>` : ''}${okv(x[c].dbc) ? `<b class="hb-bar ${c === 'L' ? 'l' : 'r'}${QA.S.ui.mono && c === 'R' ? ' hatch' : ''}" style="height: ${hOf(x[c].dbc)}%"></b>` : ''}</span>`).join('')
        + `<em>H${x.n}</em></div>`;
      bars = `<div class="harm-bars" role="img" aria-label="Harmonics as bars, dB against the tone"><div class="hb-plot">${grid2.join('')}<div class="hb-cols">${shownBars.map(col).join('')}</div></div><div class="hb-unit muted">dBc ${QA.infoBtn('harm_bars', 'About the bars')}</div></div>`;
    }
    return `<div class="card-head"><b>Harmonics</b>${QA.infoBtn('harm_table', 'About the harmonics table')}<span class="muted num" style="font-size: 12px">H2 to H${rows[rows.length - 1].n} · ${seen} above the noise · level against the tone, and phase against it</span></div>`
      + bars
      + `<div class="table-scroll"><div class="table-head num" style="${grid}">${QA.sortHead('harm', [['n', 'Order'], ['', 'Frequency'], ['dbcL', 'L level', cl], ['', 'L dBV', cl], ['phL', 'L phase', cl], ['dbcR', 'R level', cr], ['', 'R dBV', cr], ['phR', 'R phase', cr]].concat(sim ? [['sim', 'Simulated', 'color: var(--ov3)']] : []), 'n', 1)}</div>${body}</div>`;
  }

  // -- other peaks: the largest that are neither the tone nor its harmonics -------------------------------------------------------
  // Readings by hand: each one as a row, by what was typed for it.
  function hand(page) {
    const r = QA.S.results[page], res = r && r.results;
    if (page !== 'trend' || !res || !res.hand || (QA.S.live && QA.S.live.measurement === page)) return '';
    const H = res.hand, tone = res.signal === 'Tone';
    const grid = 'grid-template-columns: minmax(120px, 1.6fr) repeat(' + (tone ? 5 : 3) + ', minmax(90px, 1fr))';
    const body = H.rows.map((x, i) => `<div class="table-row num" style="${grid}"><span>${esc(x.label)}<span class="muted"> · ${i + 1}</span></span><span style="color: var(--trace-l)">${m(x.L.level, 3)}</span><span style="color: var(--trace-r)">${m(x.R.level, 3)}</span><span style="font-weight: 600">${x.balance === null ? '—' : sg(x.balance, 3)}</span>`
      + (tone ? `<span style="color: var(--trace-l)">${m(x.L.thdn, 1)}</span><span style="color: var(--trace-r)">${m(x.R.thdn, 1)}</span>` : '') + '</div>').join('');
    return `<div class="card-head"><b>Every reading</b>${QA.infoBtn('trend_hand', 'About readings by hand')}<span class="muted num" style="font-size: 12px">${H.rows.length} readings against ${esc(H.what.charAt(0).toLowerCase() + H.what.slice(1))}, in the order taken</span></div>`
      + `<div class="table-scroll hand-table"><div class="table-head num" style="${grid}"><span>${esc(H.what)}</span><span style="color: var(--trace-l)">L · dBV</span><span style="color: var(--trace-r)">R · dBV</span><span>R−L · dB</span>${tone ? '<span style="color: var(--trace-l)">L · THD+N dB</span><span style="color: var(--trace-r)">R · THD+N dB</span>' : ''}</div>${body}</div>`;
  }

  // Limits on other readings of this page, and (response, frequency sweep) a limit curve: shown with the limits.
  function moreLimits(page) {
    const st = QA.S.server;
    if (!QA.isMeas(page) || !st.settings.limits.on || (QA.S.live && QA.S.live.measurement === page)) return '';
    const ml = st.settings.moreLimits || {}, all = ml.rules || [], curved = page === 'fr' || page === 'tvf', curve = (ml.curves || {})[page];
    const r = QA.S.results[page], v = r && r.verdict, graded = (v && v.more) || [];
    const names = ((QA.S.readings[page] || {}).rows || []).map((row) => row[0]);
    const grid = 'grid-template-columns: minmax(170px, 2.2fr) 84px minmax(90px, 1fr) minmax(90px, 1fr) minmax(80px, 0.8fr) minmax(150px, 1.8fr) 34px';
    let k = -1;
    const rows = all.map((rule, i) => {
      if (rule.meas !== page) return '';
      k += 1;
      const g = graded[k] && graded[k].reading === rule.reading ? graded[k] : null;
      const opts = (names.indexOf(rule.reading) < 0 ? [rule.reading] : []).concat(names);
      const val = g && g.state !== 'not read' ? ['L', 'R'].filter((c) => g.values[c] !== undefined).map((c) => c + ' ' + m(g.values[c], 3)).join(' · ') + (g.unit ? ' ' + g.unit : '') : '';
      const badge = !g ? '' : g.state === 'pass' ? '<span class="verdict pass">PASS</span>' : g.state === 'marginal' ? '<span class="verdict marginal">MARGINAL</span>' : g.state === 'fail' ? '<span class="verdict fail">FAIL</span>' : '<span class="muted">not read</span>';
      const num = (f, ph) => `<input type="text" inputmode="decimal" class="num" data-rule="${f}" data-i="${i}" value="${rule[f] === null || rule[f] === undefined || (f === 'margin' && !rule[f]) ? '' : esc(String(rule[f]))}" placeholder="${ph}" aria-label="${ph}">`;
      return `<div class="table-row" style="${grid}; align-items: center"><span><select data-rule="reading" data-i="${i}" aria-label="Reading">${opts.map((o) => `<option${o === rule.reading ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select></span>`
        + `<span><select data-rule="channel" data-i="${i}" aria-label="Channels">${[['LR', 'Both'], ['L', 'Left'], ['R', 'Right']].map((o) => `<option value="${o[0]}"${o[0] === rule.channel ? ' selected' : ''}>${o[1]}</option>`).join('')}</select></span>`
        + `<span>${num('min', 'at least')}</span><span>${num('max', 'at most')}</span><span>${num('margin', 'margin')}</span>`
        + `<span class="num">${badge} <span class="muted">${esc(val)}</span></span><span><button type="button" class="tool" data-act="rule-del" data-i="${i}" title="Remove this limit" aria-label="Remove this limit">×</button></span></div>`;
    }).join('');
    const mine = all.filter((x) => x.meas === page).length;
    let cv = '';
    if (curved) {
      const cg = v && v.curve;
      const how = !curve ? 'none' : esc(curve.name) + ' · ' + curve.points.length + ' points, ' + esc(QA.hzShort(curve.points[0][0])) + ' to ' + esc(QA.hzShort(curve.points[curve.points.length - 1][0]))
        + (cg ? ' · ' + ['L', 'R'].filter((c) => cg.channels[c]).map((c) => c + (cg.channels[c].pass ? ' inside by ' + m(cg.channels[c].by, 2) : ' outside by ' + m(-cg.channels[c].by, 2)) + ' dB at ' + esc(QA.hzShort(cg.channels[c].at))).join(' · ') : '');
      cv = `<div class="hrow" style="margin-top: 10px; gap: 10px"><b style="font-weight: 600">Limit curve</b>${QA.infoBtn('limit_curve', 'About limit curves')}<span class="num muted">${how}</span>${v && v.curve ? `<span class="verdict ${v.curve.pass ? 'pass' : 'fail'}">${v.curve.pass ? 'PASS' : 'FAIL'}</span>` : ''}<span class="grow"></span>`
        + `<button type="button" class="tool" data-act="curve-edit" title="The curve as a table of points, to type or change by hand">${curve ? 'Edit points' : 'Make one by hand'}</button><button type="button" class="tool" data-act="curve-import" title="A text file: Hz, lowest, highest on each line">Import…</button>${curve ? '<button type="button" class="tool" data-act="curve-remove">Remove</button>' : ''}</div>`;
      const ed = QA.S.ui.curveEdit && QA.S.ui.curveEdit.page === page ? QA.S.ui.curveEdit : null;
      if (ed) {
        const tvfp = page === 'tvf', g2 = 'grid-template-columns: minmax(90px, 1fr) minmax(90px, 1fr) minmax(90px, 1fr) 34px';
        const cell = (i, k, ph) => `<input type="text" inputmode="decimal" class="num" data-curve="${k}" data-i="${i}" value="${ed.points[i][k] === null || ed.points[i][k] === undefined ? '' : esc(String(ed.points[i][k]))}" placeholder="${ph}" aria-label="${ph}">`;
        const good = QA.curveNow(page);
        cv += `<div class="curve-editor"><div class="hrow"><span class="muted">Name</span><input type="text" data-curve="name" value="${esc(ed.name)}" style="flex: 1; max-width: 280px" aria-label="The curve’s name">`
          + `<span class="grow"></span><span class="muted">± dB</span><input type="text" inputmode="decimal" class="num" data-curve="tol" value="${esc(String(ed.tol))}" style="width: 56px" aria-label="Tolerance for From this run"><button type="button" class="tool" data-act="curve-from-run" ${r && r.results ? '' : 'disabled'} title="Fill the table from the run on show: this many dB ${tvfp ? 'above' : 'either side of'} it, at the usual frequencies">From this run</button></div>`
          + `<div class="table-scroll"><div class="table-head" style="${g2}"><span>Hz</span><span>${tvfp ? '(not used)' : 'Lowest, dB'}</span><span>${tvfp ? 'THD+N at most, dB' : 'Highest, dB'}</span><span></span></div>`
          + ed.points.map((p, i) => `<div class="table-row" style="${g2}; align-items: center"><span>${cell(i, 0, 'Hz')}</span><span>${tvfp ? '' : cell(i, 1, 'lowest')}</span><span>${cell(i, 2, 'highest')}</span><span><button type="button" class="tool" data-act="curve-point-del" data-i="${i}" aria-label="Remove this point" title="Remove this point">×</button></span></div>`).join('')
          + `</div><div class="hrow" style="margin-top: 8px"><button type="button" class="tool" data-act="curve-point-add">Add a point</button><span class="muted" style="font-size: 12px">${good ? good.points.length + ' points make a curve, drawn dashed on the graph. There, click to add a point and drag a corner to move it' : 'A curve needs two points or more, each with a frequency and a lowest or a highest. Type them, or click on the graph'}</span><span class="grow"></span><button type="button" class="tool" data-act="curve-cancel">Cancel</button><button type="button" class="tool primary" data-act="curve-save" ${good ? '' : 'disabled'}>Save the curve</button></div></div>`;
      }
    }
    return `<div class="card-head"><b>Limits on other readings</b>${QA.infoBtn('more_limits', 'About limits on other readings')}<span class="muted" style="font-size: 12px">${mine ? 'Beside the page’s own limit. Pass or Fail answers for all of them.' : 'None yet: any reading of this page can have a least, a most, or both.'}</span><span class="grow"></span><button type="button" class="tool" data-act="rule-add" ${names.length ? '' : 'disabled title="Run the page first: the readings to choose from come from a run"'}>Add a limit</button></div>`
      + (mine ? `<div class="table-scroll"><div class="table-head" style="${grid}"><span>Reading</span><span>Channels</span><span>At least</span><span>At most</span><span>Margin</span><span>The run on show</span><span></span></div>${rows}</div>` : '') + cv;
  }

  // Runs side by side: the runs laid over the graph and the run on show, every reading, and what changed.
  function compare(page) {
    const st = QA.S.server, ov = (st.overlays[page] || []).filter((id) => id !== st.current[page]);
    const c = QA.S.compare[page];
    if (!ov.length || !st.current[page] || (QA.S.live && QA.S.live.measurement === page) || !c || !c.t || c.t.runs.length < 2) return '';
    const t = c.t, n = t.runs.length, two = t.delta === 'difference';
    const grid = 'grid-template-columns: minmax(150px, 1.6fr) repeat(' + (2 * n + 2) + ', minmax(84px, 1fr))';
    const head = `<div class="table-head num" style="${grid}"><span>Reading</span>`
      + ['L', 'R'].map((ch) => t.runs.map((r) => `<span style="color: var(--trace-${ch.toLowerCase()})" title="${esc(r.id + (r.summary ? ' · ' + r.summary : ''))}">${ch} · ${esc(r.label)}</span>`).join('')
        + `<span style="color: var(--trace-${ch.toLowerCase()})">${ch} · ${two ? 'change' : 'spread'}</span>`).join('') + '</div>';
    const cellD = (d) => `<span class="${d ? '' : 'muted'}" style="font-weight: 600">${esc(d || '—')}</span>`;
    const body = t.rows.filter((r) => r.L.concat(r.R).some((x) => x && x !== '—')).map((r) => `<div class="table-row num" style="${grid}"><span style="white-space: normal">${esc(r.reading)}</span>`
      + r.L.map((x) => `<span>${esc(x || '—')}</span>`).join('') + cellD(r.deltaL) + r.R.map((x) => `<span>${esc(x || '—')}</span>`).join('') + cellD(r.deltaR) + '</div>').join('');
    return `<div class="card-head"><b>Runs side by side</b>${QA.infoBtn('compare', 'About runs side by side')}<span class="muted num" style="font-size: 12px">${n} runs: the ${n > 2 ? n - 1 + ' laid over the graph' : 'one laid over the graph'}, then the run on show · ${two ? 'change: the second less the first' : 'spread: the most less the least'}</span><span class="grow"></span><button type="button" class="tool" data-act="compare-save" title="Write this table as a CSV into the project’s reports folder">Save as CSV</button></div>`
      + `<div class="table-scroll compare-table">${head}${body}</div>`;
  }

  function spurs(page) {
    const live = QA.S.live && QA.S.live.measurement === page ? QA.S.live : null;
    const r = live || QA.S.results[page];
    const res = r && r.results;
    if (!res || !res.channels || !res.channels.L || !res.channels.L.spurs) return '';
    // one row per peak, both channels side by side when they share it (within a few bins)
    const rows = [];
    ['L', 'R'].forEach((c) => (res.channels[c].spurs || []).forEach((p) => {
      let row = rows.find((x) => Math.abs(x.hz - p.hz) <= Math.max(2, p.hz * 0.002));
      if (!row) { row = { hz: p.hz, what: p.what, L: null, R: null }; rows.push(row); }
      row[c] = p;
    }));
    const big = (x) => Math.max(x.L ? x.L.dbv : -999, x.R ? x.R.dbv : -999);
    rows.sort((a, b) => big(b) - big(a));
    const thd = QA.isThd(page) && res.fundamentalHz;
    const grid = 'grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) minmax(0, 1.4fr) minmax(0, 1fr)';
    const cell = (p) => (p ? m(p.dbv, 1) + ' dBV' + (thd && p.dbc !== null ? ' · ' + m(p.dbc, 1) + ' dBc' : '') + ' · +' + m(p.above, 0) : '—');
    const shown = QA.sortRows(rows.slice(0, 10), 'spurs', (x, k) => (k === 'hz' ? x.hz : k === 'big' ? big(x) : x[k] ? x[k].dbv : null), 'big', -1);
    const body = shown.map((x) => `<div class="table-row num" style="${grid}"><span>${esc(QA.hz(x.hz))}</span><span style="color: var(--trace-l)">${esc(cell(x.L))}</span><span style="color: var(--trace-r)">${esc(cell(x.R))}</span><span class="muted">${esc(x.what)}</span></div>`).join('');
    return `<div class="card-head"><b>Other peaks</b>${QA.infoBtn('spurs', 'About other peaks')}<span class="muted num" style="font-size: 12px">${rows.length ? 'The largest peaks that aren’t ' + (thd ? 'the tone or its harmonics' : 'part of the noise') + ', well clear of the floor around them' : 'Nothing stands clear of the floor besides ' + (thd ? 'the tone and its harmonics' : 'the noise')}</span></div>`
      + (rows.length ? `<div class="table-scroll"><div class="table-head num" style="${grid}">${QA.sortHead('spurs', [['hz', 'Frequency'], ['L', 'L · dBV' + (thd ? ' · dBc' : '') + ' · over floor', 'color: var(--trace-l)'], ['R', 'R · dBV' + (thd ? ' · dBc' : '') + ' · over floor', 'color: var(--trace-r)'], ['', 'What']], 'big', -1)}</div>${body}</div>` : '');
  }

  // -- the film strip ----------------------------------------------------------------------------------------------------------
  function film(page) {
    const st = QA.S.server;
    const all = QA.S.ui.filmAll;
    const every = QA.runs().filter((r) => all || r.meas === page).slice().reverse();     // newest first, however many the project holds
    const runs = every.slice(0, QA.S.ui.filmShow || 60);
    const shown = st.current;
    const ovs = st.overlays[page] || [];
    const canOverlay = (r) => r.meas === page && shown[page] !== r.id && !(QA.S.live && QA.S.live.measurement === page) && true;
    const cards = runs.map((r) => {
      const on = shown[r.meas] === r.id;
      const ovOn = ovs.indexOf(r.id) >= 0;
      const k = ovs.indexOf(r.id);
      const noteOn = QA.S.ui.noteEdit && QA.S.ui.noteEdit.id === r.id;
      const note = noteOn ? `<div class="fnote-edit"><input type="text" id="nameInput" class="fname-input" maxlength="60" value="${esc(QA.S.ui.noteEdit.name || '')}" placeholder="A name for this run (optional)" aria-label="Name of ${esc(r.id)}" autocomplete="off" spellcheck="false"><textarea id="noteInput" rows="3" maxlength="2000" placeholder="What you changed, what you heard, why it matters" aria-label="Note on ${esc(r.id)}">${esc(QA.S.ui.noteEdit.text)}</textarea><div class="fbtns"><span class="grow"></span><button type="button" class="fbtn" data-act="note-cancel">Cancel</button><button type="button" class="fbtn on" data-act="note-save" data-id="${esc(r.id)}">Save</button></div></div>`
        : r.note ? `<small class="fnote" title="${esc(r.note)}">${esc(r.note)}</small>` : '';
      return `<div class="fcard${on && r.meas === page ? ' on' : ''}"${ovOn ? ` style="border-color: var(--ov${(k % 4) + 1})"` : ''}><button type="button" class="fopen" data-act="film-open" data-id="${esc(r.id)}" title="${on ? 'On show' : 'Put this run on show'}"><b>${esc(QA.titles[r.meas])}</b>${r.name ? `<small class="fname" title="${esc(r.name)}">${esc(r.name)}</small>` : ''}<small class="num">${esc(r.id)} · ${esc(day(r.created) + ' ' + time(r.created))}${r.live ? ' · live' : ''}${r.sequence ? ' · sequence' : ''}</small>${r.importedFrom ? `<small class="num" title="${esc('Imported: ' + r.importedFrom.id + ' of ' + r.importedFrom.project)}">from ${esc(r.importedFrom.project)}</small>` : ''}<small class="num">${esc(r.dut === 'device' ? (r.device || 'device') : 'loopback')} · ${esc(r.wiring || '')}</small><small class="num" style="color: var(--text-2)">${esc(r.summary || '')}</small></button>${note}`
        + `<div class="fbtns">${r.verdict === true ? '<span class="fv pass">PASS</span>' : r.verdict === false ? '<span class="fv fail">FAIL</span>' : ''}${(r.flags || []).length ? `<span class="fv suspect${r.flags.some((f) => f.level === 'bad') ? ' bad' : ''}" title="${esc(r.flags.map((f) => f.text).join('\n'))}">Suspect</span>` : ''}<span class="grow"></span>`
        + (r.meas === page ? (on ? '<span class="fbtn on" title="This run is on the graph">Shown</span>' : `<button type="button" class="fbtn${ovOn ? ' on' : ''}" data-act="film-overlay" data-id="${esc(r.id)}" ${canOverlay(r) ? '' : 'disabled'} title="${canOverlay(r) ? (ovOn ? 'Take it off the graph' : 'Draw it on the graph to compare') : 'Overlays show on the spectrum, the response and the sweeps'}">${ovOn ? 'Overlaid' : 'Overlay'}</button>`) : '')
        + `<button type="button" class="fbtn" data-act="note-edit" data-id="${esc(r.id)}" title="${r.note || r.name ? 'Change its name or its note' : 'Name this run, or write a note on it'}">✎</button>`
        + `<button type="button" class="fbtn" data-act="film-delete" data-id="${esc(r.id)}" title="Move it to the trash (it can come back)">✕</button></div></div>`;
    });
    // the trash: runs deleted, with Restore; emptying it is for good, so it asks twice
    const trash = st.trash || [];
    const tOpen = QA.S.ui.trashOpen && trash.length;
    const tCards = tOpen ? trash.slice().reverse().map((r) => `<div class="fcard trashed"><div class="fopen"><b>${esc(QA.titles[r.meas] || r.meas)}</b><small class="num">${esc(r.id)} · ${esc(day(r.created) + ' ' + time(r.created))}</small><small class="num" style="color: var(--text-2)">${esc(r.summary || '')}</small><small class="num">deleted ${esc(day(r.deletedAt) + ' ' + time(r.deletedAt))}</small></div><div class="fbtns"><span class="grow"></span><button type="button" class="fbtn on" data-act="trash-restore" data-id="${esc(r.id)}">Restore</button></div></div>`) : [];
    const emptyAsk = QA.S.ui.emptyAsk;
    return badge(7, 'top: -8px; left: -8px')
      + `<div class="film-head"><b style="font-weight: 600">Film strip</b>${QA.infoBtn('film', 'About the film strip')}<span class="muted num" style="font-size: 12px">${every.length} run${every.length === 1 ? '' : 's'}${all ? ' in this project' : ' of ' + esc(QA.titles[page])}${every.length > runs.length ? ', the newest ' + runs.length + ' shown' : ''}</span><span class="grow"></span>${trash.length ? `<button type="button" class="toggle${tOpen ? ' on' : ''}" data-act="trash-toggle" aria-pressed="${!!tOpen}" title="Runs you deleted: they can come back">Trash (${trash.length})</button>` : ''}<button type="button" class="toggle${all ? ' on' : ''}" data-act="film-all" aria-pressed="${!!all}">All measurements</button></div>`
      + `<div class="film-row">${cards.length ? cards.join('') : '<span class="muted" style="font-size: 12px">Runs appear here as you make them, and stay with the project.</span>'}${every.length > runs.length ? `<button type="button" class="tool" data-act="film-more" title="Show the ${Math.min(60, every.length - runs.length)} runs before these">Earlier runs (${every.length - runs.length})…</button>` : ''}</div>`
      + (tOpen ? `<div class="film-head" style="margin-top: 12px"><b style="font-weight: 600">Trash</b><span class="muted" style="font-size: 12px">${trash.length} run${trash.length === 1 ? '' : 's'}: restore one to put it back with the others</span><span class="grow"></span><button type="button" class="toggle" data-act="trash-empty" style="${emptyAsk ? 'color: var(--danger); border-color: var(--danger)' : ''}" title="Delete these for good">${emptyAsk ? 'Delete ' + trash.length + ' for good?' : 'Empty the trash'}</button></div><div class="film-row">${tCards.join('')}</div>` : '');
  }

  // -- page extras: calibration and the API on Analyzer; the event log on Session ---------------------------------------------------
  function extra(page) {
    const st = QA.S.server;
    if (page === 'analyzer') {
      const parts = [];
      const cal = QA.S.cal;
      if (st.analyzer.connected && cal) {
        const rows = cal.inputs.map((r) => ['In ' + (r.rangeDbv ? '+' + r.rangeDbv : '0') + ' dBV', sg(r.L, 3) + ' / ' + sg(r.R, 3)])
          .concat(cal.outputs.map((r) => ['Out ' + sg(r.rangeDbv, 0) + ' dBV', sg(r.L, 3) + ' / ' + sg(r.R, 3)]));
        parts.push(`<section class="card"><div class="card-head"><b>Calibration, read from the analyzer</b><span class="muted" style="font-size: 12px">Corrections in dB, left / right, as stored by QuantAsylum</span>${QA.infoBtn('cal', 'About the calibration')}</div><div class="kv num">${rows.map((r) => `<div><span class="muted2">${esc(r[0])}</span><span>${esc(r[1])}</span></div>`).join('')}</div></section>`);
      }
      const ap = QA.S.apiInfo || {};
      parts.push(`<section class="card"><div class="card-head"><b>Scripting and Claude Code</b>${QA.infoBtn('api', 'About the API')}<span class="muted" style="font-size: 12px">Everything this window does goes through a local HTTP API</span></div><div class="kv num"><div><span class="muted2">Address</span><span>${esc(location.origin)}/api/v1</span></div><div><span class="muted2">Token and address</span><span>~/.timbrescope/api.json</span></div><div><span class="muted2">Reference</span><span>docs/api.md</span></div><div><span class="muted2">From a shell</span><span>python -m app.client state</span></div><div><span class="muted2">Projects folder</span><span>${esc(st.app.dataDir)}</span></div><div><span class="muted2">Version</span><span>${esc(st.app.version)}${ap.pid ? ' · pid ' + ap.pid : ''}</span></div></div></section>`);
      return parts.join('');
    }
    if (page === 'session') {
      const log = (QA.S.log || []).slice(-40).reverse();
      return `<section class="card"><div class="card-head"><b>What happened</b><span class="muted" style="font-size: 12px">The project’s log: connections, hookup confirmations, runs, errors</span></div><div class="table-scroll">${log.length ? log.map((e) => `<div class="table-row num" style="grid-template-columns: 70px 90px minmax(0, 1fr)"><span class="muted">${esc(time(e.at))}</span><span class="muted2">${esc(e.kind)}</span><span style="color: ${e.kind === 'error' ? 'var(--danger)' : 'var(--text)'}">${esc(e.text)}</span></div>`).join('') : '<div class="table-row muted">Nothing yet.</div>'}</div></section>`;
    }
    return '';
  }

  // -- the footer -----------------------------------------------------------------------------------------------------------------
  function foot() {
    const st = QA.S.server, a = st.analyzer;
    const r = (v) => (v === null || v === undefined ? '—' : (v > 0 ? '+' : '') + v);
    // the analyzer's own supply, as it reports it: a sagging USB port shows here first (the QA403 wants 4.75 V or more)
    const tm = a.connected && a.telemetry;
    const low = tm && tm.usbVolts < 4.6;
    const usb = tm ? `<span class="num" id="footUsb" style="${low ? 'color: var(--warn)' : ''}" title="The analyzer’s USB supply, current and temperature, as it reports them${a.demo ? ' (simulated)' : ''}${low ? '. The supply is low: try another port or a powered hub' : ''}">USB ${tm.usbVolts.toFixed(2)} V · ${Math.round(tm.usbMilliamps)} mA · ${tm.temperatureC.toFixed(1)} °C</span>` : '';
    return `<span class="st"><span class="dot ${a.connected ? (a.demo ? 'warn' : 'ok') : 'bad'}"></span>${a.connected ? (a.demo ? 'Demo' : 'QA403') + ' · ' + a.rate / 1000 + ' kHz · in ' + r(a.inputRange) + ' dBV · out ' + r(a.outputRange) + ' dBV' + (a.armed ? ' · armed' : '') : 'Not connected'}</span>` + usb
      + (st.project ? `<span>Project: ${esc(st.project.name)} · ${st.project.runs} run${st.project.runs === 1 ? '' : 's'}</span>` : '<span>No project open</span>') + `<span class="grow"></span><span class="muted">API ${esc(location.origin)} · ${QA.tname} ${esc(st.app.version)}</span>`;
  }

  // -- the hookup sheet -------------------------------------------------------------------------------------------------------------
  // -- the report builder: which runs, which sections, colour or black and white ------------------------------------------------------
  const RS_SECTIONS = [['cover', 'A cover: the session, the device, the analyzer'], ['summary', 'A summary of the runs and their verdicts'],
    ['grades', 'Against the limits: pass, marginal or fail, and by how much'], ['contents', 'A contents page'],
    ['graph', 'Each run’s graph'], ['harmonics', 'Its harmonics: a chart and the table'], ['readings', 'Its readings'], ['checks', 'Its checks'], ['settings', 'Its settings and wiring'],
    ['notes', 'Its note, and the notes on its graph'], ['combined', 'The runs of a measurement together on one chart'], ['log', 'The project’s log']];
  function reportSheet() {
    const rs = QA.S.ui.report, st = QA.S.server, runs = QA.runs();
    const shown = QA.MEAS.filter((m) => st.current[m]).length;
    const latest = QA.MEAS.filter((m) => runs.some((r) => r.meas === m)).length;
    const picked = Object.keys(rs.pick).filter((k) => rs.pick[k]).length;
    const n = { shown, latest, all: st.project ? st.project.runs : runs.length, pick: picked }[rs.scope];
    const radio = (k, v, label, extra) => `<label class="check"><input type="radio" name="rs-${k}" data-act="rs-set" data-k="${k}" data-v="${v}" ${rs[k] === v ? 'checked' : ''}><span>${esc(label)}${extra ? ' <span class="muted num">' + esc(extra) + '</span>' : ''}</span></label>`;
    const pick = rs.scope === 'pick' ? `<div class="rs-pick">${runs.slice().reverse().map((r) => `<label class="check"><input type="checkbox" data-act="rs-pick" data-id="${esc(r.id)}" ${rs.pick[r.id] ? 'checked' : ''}><span class="num">${esc(r.id)} · ${esc(QA.titles[r.meas] || r.meas)} · ${esc((r.created || '').slice(5, 16).replace('T', ' '))} · ${esc(r.summary || '')}</span></label>`).join('')}</div>` : '';
    const pdf = rs.format !== 'csv', anySec = RS_SECTIONS.some((s) => rs.sections[s[0]]);
    const ok = n > 0 && (!pdf || anySec);
    return `<div class="dialog wide" role="dialog" aria-modal="true" aria-label="Make a report"><h2>Make a report${QA.infoBtn('report_builder', 'About reports')}</h2>`
      + `<div class="row"><label class="rl" for="rsTitle">Title</label><div class="field"><input type="text" id="rsTitle" data-rs-title="1" value="${esc(rs.title)}" placeholder="QA403 measurement report" maxlength="120" autocomplete="off"></div></div>`
      + `<div class="rs-grid"><div><h3>Runs</h3>${radio('scope', 'shown', 'The runs on show', '(' + shown + ')')}${radio('scope', 'latest', 'The latest of each measurement', '(' + latest + ')')}${radio('scope', 'all', 'Every run in the project', '(' + (st.project ? st.project.runs : runs.length) + ')')}${radio('scope', 'pick', 'Runs I pick', rs.scope === 'pick' ? '(' + picked + ')' : '')}${pick}`
      + `<h3>Files</h3>${radio('format', 'pdf', 'PDF')}${radio('format', 'both', 'PDF and a CSV per run')}${radio('format', 'csv', 'CSV per run only')}</div>`
      + `<div><h3>In the PDF</h3>${RS_SECTIONS.map((s) => `<label class="check"><input type="checkbox" data-act="rs-sec" data-k="${s[0]}" ${rs.sections[s[0]] ? 'checked' : ''} ${pdf ? '' : 'disabled'}><span>${esc(s[1])}</span></label>`).join('')}`
      + `<h3>Graphs</h3>${radio('views', 'shown', 'The view each run was left on')}${radio('views', 'all', 'Every view of each run', '· two to a page')}`
      + `<h3>Look</h3>${radio('theme', 'light', 'Colour')}${radio('theme', 'bw', 'Black and white, for print', '· the right channel dashed')}</div></div>`
      + `<div class="dialog-buttons"><span class="grow" style="font-size: 12px; color: var(${ok ? '--text-3' : '--warn'})">${ok ? n + ' run' + (n === 1 ? '' : 's') + ' · saved in the project’s reports folder' : n <= 0 ? 'No run to put in it: choose which runs above' + (rs.scope === 'pick' ? ' (none is ticked)' : '') + '.' : 'Nothing to put in the PDF: tick at least one part under What goes in.'}</span><button type="button" class="plain" data-act="rs-cancel">Cancel</button><button type="button" class="primary" data-act="rs-make" ${ok ? '' : 'disabled'} title="${ok ? '' : 'See the line at the left for what is missing'}">Make the report</button></div></div>`;
  }

  // Runs out to a file, or in from one: tick which
  function xferSheet() {
    const x = QA.S.ui.xfer, out = x.mode === 'export';
    const list = out ? QA.runs().slice().reverse() : x.list || [];
    const n = list.filter((r) => x.pick[r.id]).length;
    const rows = list.map((r) => `<label class="check"><input type="checkbox" data-act="xfer-pick" data-id="${esc(r.id)}" ${x.pick[r.id] ? 'checked' : ''}><span class="num">${esc(r.id)}${r.name ? ' “' + esc(r.name) + '”' : ''} · ${esc(QA.titles[r.meas] || r.meas)} · ${esc(QA.fmtDay(r.created, true) + ' ' + String(r.created || '').slice(11, 16))} · ${esc(r.summary || '')}</span></label>`).join('');
    return `<div class="dialog wide" role="dialog" aria-modal="true" aria-label="${out ? 'Export runs' : 'Import runs'}"><h2>${out ? 'Export runs' : 'Import runs from ' + esc(x.from || 'a file')}</h2>`
      + `<p class="muted" style="margin: 0 0 8px; font-size: 12.5px">${out ? 'The runs you tick go into one file, recordings and all, that another project can import.' : 'The runs you tick are copied into this project, each under its next number. Where they came from stays as it is.'}</p>`
      + `<div class="rs-pick" style="max-height: 320px">${rows || '<span class="muted">No runs there.</span>'}</div>`
      + `<div style="display: flex; gap: 8px"><button type="button" class="small-btn" data-act="xfer-all" data-v="1">Tick all</button><button type="button" class="small-btn" data-act="xfer-all" data-v="0">Untick all</button></div>`
      + `<div class="dialog-buttons"><span class="muted grow" style="font-size: 12px">${n} of ${list.length} run${list.length === 1 ? '' : 's'}</span><button type="button" class="plain" data-act="xfer-cancel">Cancel</button><button type="button" class="primary" data-act="xfer-go" ${n ? '' : 'disabled'}>${out ? 'Export…' : 'Import ' + n}</button></div></div>`;
  }
  // The hookup, drawn: the analyzer's outputs, what they feed, and its inputs, as the Signal path and Project pages have it.
  function hookupSvg() {
    const s = QA.settings(), p = s.path, ss = s.session;
    const mixed = p.mode === 'Mixed', outBal = (mixed ? p.out : p.mode) === 'Balanced', inBal = (mixed ? p.in : p.mode) === 'Balanced';
    const play = { Left: 'L', Right: 'R', Both: 'LR' }[p.chan] || 'LR';
    const dut = ss.dut, load = dut === 'device' ? +ss.load || 0 : 0, ext = [+p.extL || 0, +p.extR || 0];
    const W = 620, H = 236, col = { L: 'var(--trace-l)', R: 'var(--trace-r)' };
    const yOf = { L: [52, 78], R: [150, 176] };
    let g = '';
    const box = (x, y, bw, bh, title, sub) => `<rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="8" style="fill: var(--panel-2); stroke: var(--line-strong)"></rect><text x="${x + bw / 2}" y="${y + 16}" text-anchor="middle" style="fill: var(--text); font-size: 11px; font-weight: 600">${esc(title)}</text>${sub ? `<text x="${x + bw / 2}" y="${y + bh - 8}" text-anchor="middle" style="fill: var(--text-3); font-size: 10px">${esc(sub)}</text>` : ''}`;
    const term = (x, y, label, on, side, c) => `<circle cx="${x}" cy="${y}" r="4" style="fill: ${on ? c : 'var(--panel)'}; stroke: ${on ? c : 'var(--line-strong)'}"></circle><text x="${side === 'r' ? x - 9 : x + 9}" y="${y + 3.5}" text-anchor="${side === 'r' ? 'end' : 'start'}" style="fill: ${on ? 'var(--text-2)' : 'var(--text-3)'}; font-size: 10px; opacity: ${on ? 1 : 0.55}">${label}</text>`;
    const wire = (x1, y1, x2, y2, c, dash) => `<path d="M${x1} ${y1} C${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}" style="fill: none; stroke: ${c}; stroke-width: 1.6${dash ? '; stroke-dasharray: 4 3' : ''}"></path>`;
    g += box(8, 22, 112, 190, 'QA403 outputs', outBal ? 'balanced' : 'unbalanced');
    g += box(W - 120, 22, 112, 190, 'QA403 inputs', inBal ? 'balanced' : 'unbalanced');
    const midX = 232, midW = 156;
    const midTitle = dut === 'device' ? (ss.device || 'The device') : dut === 'jig' ? 'Impedance jig' : 'Cables only';
    g += dut === 'none' ? `<text x="${W / 2}" y="${H / 2 + 4}" text-anchor="middle" style="fill: var(--text-3); font-size: 11px">cables only: each output to its input</text>`
      : box(midX, 36, midW, 162, midTitle.length > 24 ? midTitle.slice(0, 23) + '…' : midTitle, dut === 'jig' ? 'series resistor ' + ss.rs + ' Ω' : load ? 'load ' + load + ' Ω' + (+ss.loadWatts ? ', ' + ss.loadWatts + ' W' : '') + ' on each output' : 'no load named');
    ['L', 'R'].forEach((c) => {
      const on = play.indexOf(c) >= 0, y = yOf[c], cc = col[c];
      g += term(120, y[0], 'OUT ' + c + '+', on, 'r', cc) + term(120, y[1], 'OUT ' + c + '−', on && outBal, 'r', cc);
      const listens = dut !== 'jig' || true;
      g += term(W - 120, y[0], 'IN ' + c + '+', listens, 'l', cc) + term(W - 120, y[1], 'IN ' + c + '−', listens && inBal, 'l', cc);
      const x0 = 124, x3 = W - 124, a = dut === 'none' ? x3 : midX, b = dut === 'none' ? x0 : midX + midW;
      if (on) { g += wire(x0, y[0], a, y[0], cc); if (outBal) g += wire(x0, y[1], a, dut === 'none' && !inBal ? y[0] : y[1], cc, !inBal && dut === 'none'); }
      if (dut !== 'none') {
        g += wire(b, y[0], x3, y[0], cc, !on); if (inBal) g += wire(b, y[1], x3, y[1], cc, !on);
        const e = ext[c === 'L' ? 0 : 1];
        if (e) g += `<rect x="${x3 - 62}" y="${y[0] - 9}" width="46" height="${inBal ? 44 : 18}" rx="4" style="fill: var(--panel); stroke: var(--warn)"></rect><text x="${x3 - 39}" y="${y[0] + (inBal ? 17 : 4)}" text-anchor="middle" style="fill: var(--warn); font-size: 10px">${e > 0 ? '+' : '−'}${Math.abs(e)} dB</text>`;
      }
      if (!on) g += `<text x="${midX + midW / 2}" y="${(y[0] + y[1]) / 2 + 4}" text-anchor="middle" style="fill: var(--text-3); font-size: 10px">${c === 'L' ? 'left' : 'right'}: not playing, input listens</text>`;
    });
    if (!outBal) g += `<text x="64" y="${H - 4}" text-anchor="middle" style="fill: var(--text-3); font-size: 9.5px">shells are ground</text>`;
    return `<svg class="hookup-svg" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="The hookup as the Signal path and Project pages have it">${g}</svg>`;
  }
  // What the page will play, at its loudest, in words: the level at the device, in volts too, and against the ceiling.
  function playLine(meas) {
    const s = QA.settings(), top = QA.ceiling ? QA.ceiling() : 0;
    const g = s[meas] || {};
    const by = g.drive && g.drive !== 'Generator' ? g.drive : null;
    const lv = by ? null : (isFinite(+g.level) ? +g.level : isFinite(+g.to) ? +g.to : isFinite(+g.top) ? +g.top : null);
    const what = by === 'Output watts' ? (g.outW || g.toW) + ' W at the device’s output' : by === 'Output volts' ? (g.outV || g.toV) + ' V at its output'
      : lv !== null ? sg(lv, 1) + ' dBV (' + QA.vParts(Math.pow(10, lv / 20)).join(' ') + ' RMS) from the generator' : '';
    return (what ? 'At most ' + what + '. ' : '') + 'The outputs never play above ' + sg(top, 1) + ' dBV in this project.';
  }

  function sheet() {
    if (QA.S.ui.report && QA.S.ui.report.open) return reportSheet();
    if (QA.S.ui.xfer) return xferSheet();
    const sh = QA.S.ui.sheet;
    if (!sh) return '';
    const hk = QA.S.server.hookup;
    // The checks follow the wiring and what's connected: if they changed since the sheet opened, start the ticks again
    if (sh.checks.length !== hk.checks.length || sh.key !== hk.key) { sh.checks = hk.checks.map(() => false); sh.key = hk.key; }
    const what = sh.action === 'sequence' ? 'The sequence plays ' + QA.MEAS.filter((x) => QA.settings().sequence[x] && QA.needsTone(x)).map((x) => QA.titles[x].toLowerCase()).join(', ') + '.' : 'The analyzer will play ' + QA.playText(sh.meas) + '.';
    const all = sh.checks.every(Boolean);
    const T = QA.S.help.topics.hookup;
    const tone = sh.action === 'check' ? QA.needsTone(sh.meas) : true;
    return `<div class="dialog hookup-dialog" role="dialog" aria-modal="true" aria-label="Check the hookup"><h2>Check the hookup${QA.infoBtn('check', 'About Check')}</h2><p>${esc(sh.action === 'check' && !tone ? QA.titles[sh.meas] + ' plays nothing: it listens. The hookup still has to be as drawn for what it reads to mean anything.' : what)} ${esc(hk.lead)}</p>`
      + (tone && sh.action !== 'sequence' && sh.action !== 'recipe' ? `<p class="muted" style="margin-top: -4px">${esc(playLine(sh.meas))}</p>` : '')
      + hookupSvg()
      + hk.checks.map((c, i) => `<label class="check"><input type="checkbox" data-act="hookup-check" data-i="${i}" ${sh.checks[i] ? 'checked' : ''}><span>${esc(c)}</span></label>`).join('')
      + `<button type="button" class="linkish" data-act="hookup-why">${sh.why ? 'Hide why' : 'Why this check?'}</button>`
      + (sh.why && T ? `<div class="why">${T.paras.map((p) => `<p style="margin: 0 0 6px">${esc(p)}</p>`).join('')}</div>` : '')
      + `<div class="dialog-buttons"><button type="button" class="plain" data-act="hookup-cancel">Cancel</button><button type="button" class="primary" data-act="hookup-confirm" ${all ? '' : 'disabled'}>${sh.action === 'check' ? 'Confirm' : sh.action === 'sequence' ? 'Confirm and run the sequence' : sh.action === 'live' ? 'Confirm and go live' : 'Confirm and run'}</button></div></div>`;
  }

  // -- the welcome screen: no project open ------------------------------------------------------------------------------------------
  function welcome() {
    const st = QA.S.server, ui = QA.S.ui, P = QA.S.projects || {};
    const recent = st.recent || [];
    const folder = st.app.dataDir;
    const others = (P.projects || []).filter((p) => !recent.some((r) => r.path === p.path)).slice(0, 12);
    const when = (s) => (s ? QA.fmtDay(s, true) + ' ' + String(s).slice(11, 16) : '');
    const row = (x, missing) => `<div class="wrow${missing ? ' missing' : ''}">${missing
      ? `<span class="grow"><b>${esc(x.name)}</b><small class="num">${esc(x.path)} · not found</small></span>`
      : `<button type="button" class="nav-item grow" data-act="project-open" data-path="${esc(x.path)}" title="${esc(x.path)}"><span class="grow"><b>${esc(x.name)}</b><small class="num">${x.opened ? 'opened ' + esc(when(x.opened)) : esc(when(x.created)) + ' · ' + x.runs + ' run' + (x.runs === 1 ? '' : 's')}${x.error ? ' · ' + esc(x.error) : ''}</small></span></button>`}`
      + (x.opened ? `<button type="button" class="tool" data-act="recent-forget" data-path="${esc(x.path)}" title="Take it off this list (nothing on disk is touched)" aria-label="Take ${esc(x.name)} off the list">✕</button>` : '') + '</div>';
    const where = ui.wFolder || folder;
    return `<section class="card welcome">`
      + `<div class="welcome-brand"><svg width="44" height="44" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" style="fill: var(--accent)"></rect><path d="M5 18h2.4l1.8-7.5 2.4 11.5 2.6-16 2.4 14 2-5.5h4.4" class="ico" style="stroke: #FFF; stroke-width: 1.8"></path></svg><div><div class="wb-name">${QA.tname}</div><div class="muted">Audio analyzer for the QuantAsylum QA403, on the Mac</div></div></div>`
      + `<div class="card-head"><b>Projects</b>${QA.infoBtn('project', 'About projects')}<span class="muted" style="font-size: 12px">A project keeps everything about one device: its settings, runs, reports and log</span></div>`
      + `<div class="welcome-grid"><div class="wcol"><h3>New project</h3>`
      + `<label class="wfield"><span>Name</span><div class="field"><input type="text" id="wName" data-ui="wName" value="${esc(ui.wName || '')}" placeholder="for example, Line stage, unit 1" autocomplete="off" spellcheck="false"></div></label>`
      + `<div class="wfield"><span>Goes in</span><span class="num wpath">${esc(where)}/${esc((ui.wName || 'Name').trim() || 'Name')}.qa403</span></div>`
      + `<div class="wfield wkinds-row"><span>What are you testing?${QA.infoBtn('session_kind', 'About what you are testing')}</span><div class="wkinds" role="radiogroup" aria-label="What are you testing?">${QA.KINDS.map((k) => `<button type="button" class="wkind${(ui.wKind || '') === k[0] ? ' on' : ''}" role="radio" aria-checked="${(ui.wKind || '') === k[0]}" data-act="wkind" data-v="${k[0]}"><b>${esc(k[1])}</b><small>${esc(k[2])}</small></button>`).join('')}</div></div>`
      + ((st.templates || []).length ? `<label class="wfield"><span>Start from</span><select data-ui-select="wTemplate" aria-label="Start from"><option value="">The settings in use now</option>${st.templates.map((x) => `<option value="${esc(x.name)}"${ui.wTemplate === x.name ? ' selected' : ''}>The template ${esc(x.name)}</option>`).join('')}</select></label>` : '')
      + `<div class="wbuttons"><button type="button" class="tool" data-act="project-browse" data-key="wFolder" title="Choose another folder for it">Another folder…</button><button type="button" class="run" data-act="project-new">Make the project</button></div>`
      + `<p class="muted wnote">${ui.wKind ? 'Its recipe opens when the project is made: a set of measurements for that kind of device, with limits that fit. ' : ''}The device’s details go on its Project page afterwards; the settings in use now carry over.</p></div>`
      + `<div class="wcol"><h3>Recent</h3>${recent.length ? recent.map((x) => row(x, !x.exists)).join('') : '<p class="muted">None yet.</p>'}`
      + (others.length ? `<h3>In ${esc(folder)}</h3>${others.map((x) => row(x, false)).join('')}` : '')
      + `<div class="wbuttons"><button type="button" class="tool" data-act="project-open-other" title="Choose a project folder (Name.qa403) anywhere">Open another…</button><button type="button" class="tool" data-act="project-import" title="A project exported as a .zip: it is unpacked into the projects folder and opened">Import a project (.zip)…</button></div></div></div>`
      + `<div class="wfoot"><span class="muted">At start</span><div class="seg" role="group" aria-label="At start">${[[false, 'This screen'], [true, 'The last project']].map(([v, l]) => `<button type="button" data-act="pref-open-last" data-v="${v}" class="${!!((QA.S.server.prefs || P.prefs || {}).openLastAtStart) === v ? 'on' : ''}" aria-pressed="${!!((QA.S.server.prefs || P.prefs || {}).openLastAtStart) === v}">${l}</button>`).join('')}</div></div>`
      + `</section>`;
  }

  // -- the response at the frequencies chosen under Display -------------------------------------------------------------------------
  function marks(page) {
    const r = QA.S.results[page], res = r && r.results;
    if (page !== 'fr' || !res || !res.channels) return '';
    const L = (res.channels.L && res.channels.L.at) || [], Rr = (res.channels.R && res.channels.R.at) || [];
    const n = Math.max(L.length, Rr.length);
    if (!n) return '';
    const pl = res.channelsPlayed || 'LR', cl = 'color: var(--trace-l)', cr = 'color: var(--trace-r)';
    const grid = 'grid-template-columns: minmax(0, 1fr) repeat(6, minmax(0, 1fr))';
    const v = (x, k, dp, unit) => (!x || x[k] === null || x[k] === undefined ? '—' : sg(x[k], dp) + unit);
    const cell = (x, c, st) => (pl.indexOf(c) < 0 ? `<span style="${st}">—</span><span style="${st}">—</span><span style="${st}">—</span>`
      : `<span style="${st}">${esc(v(x, 'gain', 3, ' dB'))}</span><span style="${st}">${esc(v(x, 'abs', 3, ' dB'))}</span><span style="${st}">${esc(v(x, 'phase', 2, '°'))}</span>`);
    const list = [];
    for (let i = 0; i < n; i++) list.push({ i, L: L[i], R: Rr[i], hz: (L[i] || Rr[i]).hz });
    const body = QA.sortRows(list, 'marks', (o, k) => (k === 'i' ? o.i : k === 'hz' ? o.hz : o[k[0]] ? o[k[0]][k.slice(1)] : null), 'i', 1)
      .map((o) => `<div class="table-row num" style="${grid}"><span>${esc(QA.hzShort(o.hz))}</span>${cell(o.L, 'L', cl)}${cell(o.R, 'R', cr)}</div>`).join('');
    return `<div class="card-head"><b>At your frequencies</b>${QA.infoBtn('fr_marks', 'About reading at chosen frequencies')}<span class="muted num" style="font-size: 12px">against the gain at ${esc(QA.hzShort(res.refHz || 1000))}, and against the generator · phase with the analyzer’s delay removed</span></div>`
      + `<div class="table-scroll"><div class="table-head num" style="${grid}">${QA.sortHead('marks', [['hz', 'Frequency'], ['Lgain', 'L relative', cl], ['Labs', 'L gain', cl], ['Lphase', 'L phase', cl], ['Rgain', 'R relative', cr], ['Rabs', 'R gain', cr], ['Rphase', 'R phase', cr]], 'i', 1)}</div>${body}</div>`;
  }

  // -- recipes: the list, the one running or last run, and the editor ---------------------------------------------------------
  function recipes() {
    const st = QA.S.server, all = st.recipes || [], ui = QA.S.ui;
    const job = st.job && st.job.kind === 'recipe' ? st.job : null;
    const busy = QA.jobActive(st.job) || !!st.live;
    const mark = (pass, graded, state) => (state === 'not run' ? '<span class="muted">—</span>' : state === 'failed' ? '<span class="status-tag" style="background: var(--danger-weak); color: var(--danger)">Couldn’t run</span>'
      : pass === true ? '<span class="status-tag" style="background: var(--ok-weak); color: var(--ok)">✓ Pass</span>' : pass === false ? '<span class="status-tag" style="background: var(--danger-weak); color: var(--danger)">✕ Fail</span>'
        : `<span class="muted">${graded === false ? 'Not graded' : 'No limit'}</span>`);
    // the run on show: the job's while it runs, else the project's last
    const last = (st.recipeRuns || [])[(st.recipeRuns || []).length - 1];
    let runCard = '';
    if (job && job.recipe) {
      const rows = job.recipe.steps.map((s, i) => {
        const r = job.results.filter((x) => x.step === i).pop();
        const now = QA.jobActive(job) && job.progress.index === i;
        return `<div class="table-row${now ? ' current' : ''}" style="grid-template-columns: 34px minmax(0, 1.4fr) minmax(0, 1.2fr) 80px minmax(0, 2.2fr) 110px"><span class="num muted">${i + 1}</span><span><b>${esc(s.name)}</b></span><span>${esc(QA.titles[s.meas] || s.meas)}</span><span class="num">${r && r.load ? esc(r.load + ' Ω') : s.load ? esc(s.load + ' Ω') : ''}</span><span class="num">${r ? esc(r.summary || '') : now ? esc(job.state === 'waiting' ? 'Waiting for you' : job.progress.message || 'Running') : ''}</span><span>${r ? mark(r.verdict ? r.verdict.pass : null, null, 'done') : now ? '<span class="status-tag pulse" style="background: var(--accent-weak); color: var(--accent)">' + (job.state === 'waiting' ? 'Waiting' : 'Running') + '</span>' : ''}</span></div>`;
      }).join('');
      runCard = `<section class="card recipe-run"><div class="card-head"><b>${esc(job.recipe.name)}</b><span class="muted num" style="font-size: 12px">${QA.jobActive(job) ? 'step ' + (job.progress.index + 1) + ' of ' + job.progress.of : esc(job.state) + ' · ' + job.results.length + ' of ' + job.recipe.steps.length + ' steps run'}</span><span class="grow"></span>${QA.jobActive(job) ? '<button type="button" class="small-btn" data-act="stop">Stop the recipe</button>' : ''}</div>`
        + `<div class="table-head" style="grid-template-columns: 34px minmax(0, 1.4fr) minmax(0, 1.2fr) 80px minmax(0, 2.2fr) 110px"><span></span><span>Step</span><span>Measurement</span><span>Load</span><span>Result</span><span>Outcome</span></div>${rows}`
        + (job.recipe.note || job.error ? `<div class="hint warn" style="padding: 8px 12px">${esc(job.recipe.note || job.error)}</div>` : '') + `</section>`;
    } else if (last) {
      const rows = last.steps.map((s, i) => `<div class="table-row" style="grid-template-columns: 34px minmax(0, 1.4fr) minmax(0, 1.2fr) 80px minmax(0, 2.2fr) 110px"><span class="num muted">${i + 1}</span><span>${s.runId ? `<button type="button" class="linklike" data-act="film-open" data-id="${esc(s.runId)}" title="Put this step’s run on show"><b>${esc(s.name)}</b></button>` : `<b>${esc(s.name)}</b>`}</span><span>${esc(QA.titles[s.meas] || s.meas)}</span><span class="num">${s.load ? esc(s.load + ' Ω') : ''}</span><span class="num">${esc(s.summary || '')}</span><span>${mark(s.pass, s.graded, s.state)}</span></div>`).join('');
      runCard = `<section class="card recipe-run"><div class="card-head"><b>${esc(last.name)}</b><span class="muted num" style="font-size: 12px">the last recipe run here · ${esc((last.started || '').replace('T', ' '))} · ${last.passed} passed, ${last.failed} failed${last.state !== 'done' ? ' · ' + esc(last.state) : ''}</span></div>`
        + `<div class="table-head" style="grid-template-columns: 34px minmax(0, 1.4fr) minmax(0, 1.2fr) 80px minmax(0, 2.2fr) 110px"><span></span><span>Step</span><span>Measurement</span><span>Load</span><span>Result</span><span>Outcome</span></div>${rows}`
        + (last.note ? `<div class="hint warn" style="padding: 8px 12px">${esc(last.note)}</div>` : '') + `</section>`;
    }
    if (ui.recipeEdit) return runCard + recipeEditor(ui.recipeEdit);
    const dut = st.settings.session.dut;
    const baselineLine = (st) => {
      const b = st.baseline, lr = (o) => ['L', 'R'].map((c) => (o && o[c] !== null && o[c] !== undefined ? m(o[c], 1) : '—')).join(' / ');
      if (!b) return `<p class="muted rc-baseline"><b style="font-weight: 600">Baseline:</b> none kept at this sample rate and wiring. Run this once on the loopback and later readings say how far above the analyzer’s own they stand. ${QA.infoBtn('baseline', 'About the baseline')}</p>`;
      return `<p class="rc-baseline"><b style="font-weight: 600">Baseline</b> kept ${esc(QA.fmtDay(b.at, true))}${b.demo ? ' (simulated)' : ''}: noise <span class="num">${lr(b.noise)}</span> dBV on the 0 dBV range, THD+N <span class="num">${lr(b.thdn)}</span> dB at 0 dBV · ${b.rate / 1000} kHz, ${esc(b.wiring)} ${QA.infoBtn('baseline', 'About the baseline')} <button type="button" class="link" data-act="baseline-forget" title="Forget this baseline: results stop being set against it">Forget</button></p>`;
    };
    const card = (r) => {
      const planned = r.kind === 'planned', own = r.kind === 'user';
      const want = (r.session || {}).dut, wrong = want && want !== dut;
      const why = planned ? 'Not built yet' : !st.analyzer.connected ? 'Connect the analyzer first' : busy ? 'Something is running' : wrong ? (want === 'none' ? 'For cables only: the Project page says a device is connected' : 'For a device: the Project page says none is connected') : '';
      return `<div class="recipe-card${planned ? ' planned' : ''}${QA.S.ui.recipeFocus === r.id ? ' focus' : ''}"><div class="rc-head"><b>${esc(r.name)}</b>${planned ? '<span class="later-tag">Later</span>' : own ? '<span class="later-tag">Yours</span>' : ''}<span class="grow"></span><span class="muted num" style="font-size: 12px">${planned ? '' : r.steps.length + ' step' + (r.steps.length === 1 ? '' : 's')}</span></div>`
        + `<p>${esc(r.about || '')}</p>${r.needs ? `<p class="muted"><b style="font-weight: 600">Needs:</b> ${esc(r.needs)}</p>` : ''}`
        + (r.id === 'analyzer' ? baselineLine(st) : '')
        + (planned ? '' : `<ol class="rc-steps">${r.steps.map((s) => `<li>${esc(s.name)}${s.load ? ' <span class="muted">· ' + esc(s.load + ' Ω') + '</span>' : ''}</li>`).join('')}</ol>`)
        + `<div class="rc-buttons">${planned ? '' : `<button type="button" class="primary" data-act="recipe-run" data-id="${esc(r.id)}" ${why ? 'disabled' : ''} title="${esc(why || 'Run its steps in order; it stops to ask whatever it needs')}">Run</button>`}`
        + (planned ? '' : `<button type="button" class="tool" data-act="recipe-copy" data-id="${esc(r.id)}" title="A copy of your own, to change">Copy…</button>`)
        + (own ? `<button type="button" class="tool" data-act="recipe-edit" data-id="${esc(r.id)}">Edit…</button><button type="button" class="tool${ui.recipeAsk === r.id ? ' danger' : ''}" data-act="recipe-delete" data-id="${esc(r.id)}">${ui.recipeAsk === r.id ? 'Click again to delete' : 'Delete'}</button>` : '')
        + (why && !planned ? `<span class="muted" style="font-size: 12px">${esc(why)}</span>` : '') + `</div></div>`;
    };
    const group = (title, list) => (list.length ? `<h3 class="rc-group">${esc(title)}</h3><div class="recipe-grid">${list.map(card).join('')}</div>` : '');
    return runCard + `<section class="card"><div class="card-head"><b>Recipes</b>${QA.infoBtn('recipes', 'About recipes')}<span class="muted" style="font-size: 12px">A kind of device, measured whole: steps run in order as one job</span><span class="grow"></span><button type="button" class="tool" data-act="recipe-new" title="A recipe of your own, from nothing">New recipe…</button></div>`
      + `<div style="padding: 4px 14px 14px">${group('Yours', all.filter((r) => r.kind === 'user'))}${group('Built in', all.filter((r) => r.kind === 'builtin'))}${group('To come', all.filter((r) => r.kind === 'planned'))}</div></section>`;
  }
  function recipeEditor(ed) {
    const presets = QA.S.server.presets || {};
    const unit = { thd: 'dB', fr: 'dB', noise: 'dBV', tvf: 'dB', tvl: 'dB', wave: '%', imd: 'dB', xtalk: 'dB', pop: 'V' };
    const row = (s, i) => {
      const own = s.settings && Object.keys(s.settings).length, names = (presets[s.meas] || []).map((p) => p.name);
      const setup = `<select data-re="setup" data-i="${i}" aria-label="Settings of step ${i + 1}"><option value="" ${!own && !s.preset ? 'selected' : ''}>As the page stands</option>${own ? '<option value="*" selected>Its own (kept in the step)</option>' : ''}${names.map((n) => `<option value="${esc(n)}" ${s.preset === n ? 'selected' : ''}>Saved setup: ${esc(n)}</option>`).join('')}</select>`;
      const canLimit = unit[s.meas] !== undefined;
      return `<div class="re-step"><div class="re-n num">${i + 1}</div><div class="re-fields">`
        + `<div class="re-line"><span class="field" style="flex: 1.4"><input data-re="name" data-i="${i}" value="${esc(s.name || '')}" placeholder="${esc(QA.titles[s.meas] || 'Name')}" aria-label="Name of step ${i + 1}"></span>`
        + `<select data-re="meas" data-i="${i}" aria-label="Measurement of step ${i + 1}" style="flex: 1.2">${QA.MEAS.filter((x) => x !== 'imp').map((x) => `<option value="${x}" ${s.meas === x ? 'selected' : ''}>${esc(QA.titles[x])}</option>`).join('')}</select>`
        + `<span style="flex: 1.6; display: flex; gap: 6px">${setup}<button type="button" class="tool" data-act="recipe-step-take" data-i="${i}" title="Keep ${esc(QA.titles[s.meas])}’s settings in this step, as its page stands now">Take the page’s settings</button></span></div>`
        + `<div class="re-line"><span class="field" style="width: 120px; flex: none"><input data-re="load" data-i="${i}" class="num" value="${s.load === null || s.load === undefined ? '' : esc(String(s.load))}" placeholder="Load: as it is" aria-label="Load for step ${i + 1}"><span>Ω</span></span>`
        + `<span class="field" style="flex: 2"><input data-re="ask" data-i="${i}" value="${esc(s.ask || '')}" placeholder="Ask first: nothing" aria-label="What step ${i + 1} asks first"></span>`
        + `<span class="field" style="flex: 1.2"><input data-re="note" data-i="${i}" value="${esc(s.note || '')}" placeholder="Note down: nothing" aria-label="What step ${i + 1} has typed"></span></div>`
        + `<div class="re-line">${canLimit ? `<select data-re="graded" data-i="${i}" aria-label="Whether step ${i + 1} is graded" style="width: 150px; flex: none"><option value="yes" ${s.limit !== false ? 'selected' : ''}>Graded</option><option value="no" ${s.limit === false ? 'selected' : ''}>Not graded</option></select>`
          + (s.limit !== false ? `<span class="field" style="width: 190px; flex: none"><input data-re="limit" data-i="${i}" class="num" value="${s.limit === null || s.limit === undefined ? '' : esc(String(s.limit))}" placeholder="Limit: the project’s" aria-label="Limit of step ${i + 1}"><span>${unit[s.meas]}</span></span><select data-re="onFail" data-i="${i}" aria-label="What a fail of step ${i + 1} does" style="width: 190px; flex: none"><option value="continue" ${s.onFail !== 'stop' ? 'selected' : ''}>On a fail: carry on</option><option value="stop" ${s.onFail === 'stop' ? 'selected' : ''}>On a fail: stop the recipe</option></select>` : '') : `<span class="muted" style="font-size: 12px">${esc(QA.titles[s.meas])} has no limit to grade against.</span>`}`
        + `<span class="grow"></span><button type="button" class="tool" data-act="recipe-step-move" data-i="${i}" data-d="-1" ${i ? '' : 'disabled'} title="Earlier" aria-label="Move step ${i + 1} earlier">↑</button><button type="button" class="tool" data-act="recipe-step-move" data-i="${i}" data-d="1" ${i < ed.steps.length - 1 ? '' : 'disabled'} title="Later" aria-label="Move step ${i + 1} later">↓</button><button type="button" class="tool" data-act="recipe-step-dup" data-i="${i}" title="The same step again, to change">Duplicate</button><button type="button" class="tool" data-act="recipe-step-del" data-i="${i}" ${ed.steps.length > 1 ? '' : 'disabled'}>Remove</button></div>`
        + `</div></div>`;
    };
    return `<section class="card recipe-editor"><div class="card-head"><b>${ed.id ? 'Recipe: ' + esc(ed.name || '') : 'A new recipe'}</b>${QA.infoBtn('recipe_step', 'About a recipe’s steps')}<span class="grow"></span><button type="button" class="plain" data-act="recipe-cancel">Cancel</button><button type="button" class="primary" data-act="recipe-save">Save the recipe</button></div>`
      + (QA.S.ui.recipeErr ? `<div class="hint bad" style="padding: 8px 14px">${esc(QA.S.ui.recipeErr)}</div>` : '')
      + `<div style="padding: 10px 14px; display: flex; flex-direction: column; gap: 10px"><div class="re-line"><span class="field" style="flex: 1"><input data-re="name" value="${esc(ed.name || '')}" placeholder="Its name, for example EL84 amplifier, my bench" aria-label="The recipe’s name"></span><span class="field" style="flex: 2"><input data-re="about" value="${esc(ed.about || '')}" placeholder="What it is for (optional)" aria-label="What the recipe is for"></span></div>`
      + ed.steps.map(row).join('') + `<div><button type="button" class="tool" data-act="recipe-step-add">Add a step</button></div></div></section>`;
  }

  QA.pages = { bar, nav, titlebar, banners, sequence, steps, spurs, harmonics, marks, film, extra, foot, sheet, runLine, welcome, recipes, compare, moreLimits, hand };
})();
