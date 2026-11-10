'use strict';
// The QA403 window: Level & distortion, live. Talks to app/backend.py through window.pywebview.api.
(() => {
  const $ = (q) => document.querySelector(q);
  const api = () => window.pywebview.api;
  const RANGES = [0, 6, 12, 18, 24, 30, 36, 42];
  const S = {
    status: null, running: false, demo: false, smoke: false, fs: 48000,
    cfg: { tone: true, freq: 1000, level: 0, channels: 'LR', wiring: 'balanced', inputRange: 6, block: 32768, window: 'Hann' },
    confirmedFor: null, seq: 0, last: null, showL: true, showR: true, cur: null,
  };

  // -- formatting -------------------------------------------------------------------------------------------------------
  const m = (v, dp) => { const t = Number(v).toFixed(dp); return t.charAt(0) === '-' ? '−' + t.slice(1) : t; };
  const sg = (v, dp) => (v > 0 ? '+' : '') + m(v, dp);
  const pct = (db) => { const p = 100 * Math.pow(10, db / 20); return (p < 0.001 ? p.toPrecision(2) : p < 0.01 ? p.toFixed(5) : p < 1 ? p.toFixed(4) : p.toFixed(2)) + ' %'; };
  const volts = (dbv) => { const v = Math.pow(10, dbv / 20); return v >= 1 ? v.toFixed(3) + ' V' : v >= 0.001 ? (v * 1000).toFixed(1) + ' mV' : (v * 1e6).toFixed(2) + ' µV'; };
  const hz = (f) => (f >= 10000 ? (f / 1000).toFixed(2) + ' kHz' : f >= 1000 ? (f / 1000).toFixed(3) + ' kHz' : f.toFixed(1) + ' Hz');
  const num = (s) => parseFloat(String(s).replace('−', '-'));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const key = () => S.cfg.wiring + '|' + S.cfg.channels;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // -- the banner ---------------------------------------------------------------------------------------------------------
  let bannerAction = null;
  function banner(text, kind, actionLabel, onAction) {
    $('#bannerText').textContent = text;
    $('#banner').className = 'banner' + (kind === 'bad' ? ' bad' : '');
    const b = $('#bannerAction');
    bannerAction = onAction || null;
    b.textContent = actionLabel || '';
    b.classList.toggle('hidden', !actionLabel);
  }
  function clearBanner() { $('#banner').className = 'banner hidden'; bannerAction = null; }
  $('#bannerAction').addEventListener('click', () => { if (bannerAction) bannerAction(); });

  async function call(name, ...args) {
    const r = await api()[name](...args);
    if (r && r.error) banner(r.error, 'bad');
    return r;
  }

  // -- settings -----------------------------------------------------------------------------------------------------------
  function segSet(id, value) {
    for (const b of document.querySelectorAll('#' + id + ' button')) b.classList.toggle('on', b.dataset.v === String(value));
  }
  function buildRange() {
    $('#rangeSeg').innerHTML = RANGES.map((r) => `<button type="button" data-v="${r}" title="${r === 0 ? '0' : '+' + r} dBV${r >= 24 ? ', attenuator in' : ''}">${r === 0 ? '0' : '+' + r}</button>`).join('');
  }
  function syncControls() {
    segSet('toneSeg', S.cfg.tone ? 'on' : 'off');
    segSet('chanSeg', S.cfg.channels);
    segSet('wireSeg', S.cfg.wiring);
    segSet('rangeSeg', S.cfg.inputRange);
    $('#fft').value = String(S.cfg.block);
    $('#win').value = S.cfg.window;
    for (const id of ['#freq', '#level']) $(id).disabled = !S.cfg.tone;
    hints();
  }
  function hints() {
    const lv = num($('#level').value);
    const bal = S.cfg.wiring === 'balanced';
    const over = S.cfg.tone && (!isFinite(lv) || lv > (S.status ? S.status.ceiling : 0));
    $('#levelField').classList.toggle('bad', over);
    $('#levelHint').classList.toggle('bad', over);
    $('#levelHint').textContent = !S.cfg.tone ? 'The outputs stay off: the analyzer only listens.'
      : !isFinite(lv) ? 'Type a level in dBV.'
        : over ? 'Above the 0 dBV ceiling at the device: the app won’t play it.'
          : m(lv, 1) + ' dBV is ' + volts(lv) + ' RMS at the device' + (bal ? ', ' + volts(lv - 6.0206) + ' on each leg.' : '.');
    $('#wireHint').textContent = bal ? 'OUT+ and OUT− to the device, 180° apart; its + and − back to IN+ and IN−. XLR: + pin 2, − pin 3, shells pin 1.'
      : 'OUT+ to the device, OUT− open; its output back to IN+, with a 50 Ω terminator on IN−.';
    const r = S.cfg.inputRange;
    let t = (r === 0 ? '0' : '+' + r) + ' dBV takes up to ' + volts(r) + ' RMS' + (r >= 24 ? ', attenuator in' : '');
    if (S.cfg.tone && isFinite(lv)) {
      const room = r - lv;
      t += room < 0 ? ': too small for the signal, it will clip.' : room > 12 ? ': ' + Math.round(room) + ' dB above the signal; a lower range reads less noise.' : ': the signal has ' + Math.round(room) + ' dB to spare.';
    } else t += '.';
    $('#rangeHint').textContent = t;
    $('#rangeHint').classList.toggle('bad', S.cfg.tone && isFinite(lv) && r - lv < 0);
    subtitle();
  }
  function subtitle() {
    const c = S.cfg;
    const where = c.channels === 'LR' ? 'both channels' : c.channels === 'L' ? 'left channel' : 'right channel';
    $('#subtitle').textContent = (S.running ? 'Live · ' : 'Stopped · ') + (c.tone ? hz(c.freq) + ' at ' + m(c.level, 1) + ' dBV at the device, ' + where : 'outputs off, listening')
      + ' · ' + c.wiring + ' · input ' + (c.inputRange === 0 ? '0' : '+' + c.inputRange) + ' dBV · ' + (c.block / 1024) + 'k ' + c.window;
  }
  function onSeg(id, fn) {
    $('#' + id).addEventListener('click', (e) => { const b = e.target.closest('button'); if (b && b.dataset.v !== undefined) fn(b.dataset.v); });
  }
  onSeg('toneSeg', async (v) => {
    const tone = v === 'on';
    if (tone === S.cfg.tone) return;
    S.cfg.tone = tone;
    syncControls();
    if (S.running) await restart();
  });
  onSeg('chanSeg', async (v) => {
    if (v === S.cfg.channels) return;
    S.cfg.channels = v;
    syncControls();
    if (S.running && S.cfg.tone) { await stop(); banner('Channels changed: confirm the hookup and press Run.', 'warn'); }
  });
  onSeg('wireSeg', async (v) => {
    if (v === S.cfg.wiring) return;
    S.cfg.wiring = v;
    syncControls();
    $('#navPath').textContent = navPath();
    if (S.running && S.cfg.tone) { await stop(); banner('Wiring changed: confirm the hookup and press Run.', 'warn'); }
  });
  onSeg('rangeSeg', async (v) => {
    const r = parseInt(v, 10);
    if (r === S.cfg.inputRange) return;
    S.cfg.inputRange = r;
    syncControls();
    if (S.running) await call('set_range', r);
  });
  $('#freq').addEventListener('change', async () => {
    const f = num($('#freq').value);
    if (!(f >= 1 && f < S.fs / 2)) { banner('Frequency: 1 Hz to ' + hz(S.fs / 2) + '.', 'bad'); return; }
    S.cfg.freq = f;
    subtitle();
    if (S.running && S.cfg.tone) { const r = await call('set_tone', f, S.cfg.level, S.cfg.channels); if (r && r.freq) $('#freq').value = r.freq.toFixed(2); }
  });
  $('#level').addEventListener('input', hints);
  $('#level').addEventListener('change', async () => {
    const lv = num($('#level').value);
    hints();
    if (!isFinite(lv) || lv > 0) return;
    S.cfg.level = lv;
    subtitle();
    if (S.running && S.cfg.tone) await call('set_tone', S.cfg.freq, lv, S.cfg.channels);
  });
  $('#fft').addEventListener('change', async () => { S.cfg.block = parseInt($('#fft').value, 10); subtitle(); if (S.running) await restart(); });
  $('#win').addEventListener('change', async () => { S.cfg.window = $('#win').value; subtitle(); if (S.running) await call('set_window', S.cfg.window); });
  for (const b of document.querySelectorAll('.legend')) {
    b.addEventListener('click', () => { const c = b.dataset.ch; S['show' + c] = !S['show' + c]; b.classList.toggle('on', S['show' + c]); draw(); });
  }
  $('#theme').addEventListener('click', () => { const a = $('#app'); a.classList.toggle('light'); a.classList.toggle('dark'); draw(); });
  $('#run').addEventListener('click', () => (S.running ? stop() : run()));
  $('#conn').addEventListener('click', async () => { if (!S.running) applyStatus(await api().status()); });

  // -- running ------------------------------------------------------------------------------------------------------------
  async function run() {
    clearBanner();
    if (S.cfg.tone) {
      const lv = num($('#level').value), f = num($('#freq').value);
      if (!isFinite(lv) || lv > 0) { banner('The level is above the 0 dBV ceiling at the device.', 'bad'); return; }
      if (!(f >= 1 && f < S.fs / 2)) { banner('Frequency: 1 Hz to ' + hz(S.fs / 2) + '.', 'bad'); return; }
      S.cfg.level = lv;
      S.cfg.freq = f;
      if (S.confirmedFor !== key()) { openSheet(); return; }
    }
    await start();
  }
  async function start() {
    const r = await api().start(Object.assign({}, S.cfg, { confirmed: S.cfg.tone && S.confirmedFor === key() }));
    if (r.error) { banner(r.error, 'bad'); return; }
    S.seq = 0;
    S.last = null;
    applyStatus(r);
    draw();
  }
  async function stop() { applyStatus(await api().stop()); }
  async function restart() {
    await stop();
    if (S.cfg.tone && S.confirmedFor !== key()) { banner('Confirm the hookup and press Run.', 'warn'); return; }
    await start();
  }

  // -- the hookup check ---------------------------------------------------------------------------------------------------
  function openSheet() {
    const c = S.cfg, bal = c.wiring === 'balanced';
    const outs = c.channels === 'LR' ? ['L', 'R'] : [c.channels];
    const where = outs.length === 2 ? 'both channels' : outs[0] === 'L' ? 'the left channel' : 'the right channel';
    $('#sheetLead').textContent = 'The analyzer will play ' + hz(c.freq) + ' at ' + m(c.level, 1) + ' dBV at the device on ' + where + ': '
      + (bal ? volts(c.level) + ' across each OUT+ and OUT− pair, ' + volts(c.level - 6.0206) + ' on each leg' : volts(c.level) + ' on each OUT+ that plays') + '. Check the hookup first:';
    const checks = [
      'Only cables (a loopback check) or the device under test, powered and warmed up, sit between the outputs and the inputs.',
      bal ? outs.map((x) => 'OUT ' + x + '+ and OUT ' + x + '−').join('; ') + ' go to the device’s balanced input' + (outs.length === 2 ? 's, left and right' : '') + ' (XLR: + to pin 2, − to pin 3, the shells to pin 1).'
        : outs.map((x) => 'OUT ' + x + '+').join('; ') + (outs.length === 2 ? ' go to the device’s inputs, left and right' : ' goes to the device’s input') + '; OUT− stays open.',
      bal ? 'The device’s balanced outputs go to IN L+ and IN L−, and IN R+ and IN R−, with no terminators.' : 'The device’s outputs go to IN L+ and IN R+, with 50 Ω terminators on IN L− and IN R−.',
      'An input pair with nothing on it is terminated; nothing but the device is connected to an output.',
      'Nothing connected to the analyzer is above ±50 V.'];
    $('#sheetChecks').innerHTML = checks.map((t, i) => `<label class="check"><input type="checkbox" data-i="${i}"><span>${esc(t)}</span></label>`).join('');
    $('#sheetOk').disabled = true;
    $('#sheet').classList.remove('hidden');
  }
  $('#sheetChecks').addEventListener('change', () => {
    $('#sheetOk').disabled = Array.from(document.querySelectorAll('#sheetChecks input')).some((x) => !x.checked);
  });
  $('#sheetCancel').addEventListener('click', () => $('#sheet').classList.add('hidden'));
  $('#sheetOk').addEventListener('click', async () => { $('#sheet').classList.add('hidden'); S.confirmedFor = key(); await start(); });

  // -- status -------------------------------------------------------------------------------------------------------------
  function navPath() { return (S.cfg.wiring === 'balanced' ? 'OUT L± R± → IN L± R±' : 'OUT L+ R+ → IN L+ R+') + ' · ' + S.cfg.wiring; }
  function applyStatus(st) {
    if (!st || st.connected === undefined) return;
    S.status = st;
    S.running = !!st.running;
    S.demo = !!st.demo;
    S.fs = st.rate || 48000;
    $('#connDot').className = 'dot ' + (st.connected ? (st.demo ? 'warn' : 'ok') : 'bad');
    $('#connText').textContent = st.connected ? (st.demo ? 'Demo' : 'Connected') : 'Not connected';
    $('#connSub').textContent = st.connected ? (st.demo ? 'simulated QA403' : 'QA403 · USB · ' + (S.fs / 1000) + ' kHz') : '';
    $('#navAnalyzer').textContent = st.connected ? (st.demo ? 'Simulated QA403 · demo' : 'QA403 ' + (st.serial || '') + ' · USB') : 'Not connected';
    $('#navPath').textContent = navPath();
    $('#run').textContent = S.running ? 'Stop' : 'Run';
    $('#run').classList.toggle('stop', S.running);
    $('#run').disabled = !st.connected;
    const playing = S.running && st.armed;
    $('#outPill').classList.toggle('on', playing);
    $('#outText').textContent = playing ? 'Output on · ' + hz(S.cfg.freq) + ' · ' + m(S.cfg.level, 1) + ' dBV · ' + (S.cfg.channels === 'LR' ? 'L R' : S.cfg.channels) : 'Output off';
    $('#fDot').className = 'dot ' + (S.running ? 'live pulse' : st.connected ? 'ok' : 'bad');
    $('#fStatus').lastChild.textContent = S.running ? 'Measuring · live' : st.connected ? 'Ready' : 'Not connected';
    $('#fStats').textContent = st.stats ? st.stats.blocks + ' blocks · ' + st.stats.dropped + ' dropped · ' + st.stats.underruns + ' underruns' : '';
    $('#fRate').textContent = (S.fs / 1000) + ' kHz · 32-bit';
    $('#fVersion').textContent = 'mac-qa403 ' + st.version + (st.demo ? ' · demo' : '');
    if (st.error) banner(st.error, 'bad');
    $('#empty').classList.toggle('hidden', !!S.last);
    $('#empty').textContent = S.running ? 'Waiting for the first block…' : 'Press Run to start';
    subtitle();
  }

  // -- live blocks --------------------------------------------------------------------------------------------------------
  let polling = false;
  async function poll() {
    if (polling || !window.pywebview) return;
    polling = true;
    try {
      const p = await api().latest(S.seq);
      if (p) {
        S.seq = p.seq;
        S.last = p;
        tiles(p);
        $('#empty').classList.add('hidden');
        $('#blockInfo').textContent = 'block ' + p.index + (p.settled ? '' : ' · settling') + ' · ' + (p.block / 1024) + 'k ' + p.window;
        draw();
      }
    } finally { polling = false; }
  }
  function tiles(p) {
    const R = p.read;
    const row = (c, v, unit, sub) => `<div class="row"><span class="ch ${c.toLowerCase()}">${c}</span><span class="value num">${v}</span><span class="unit">${unit}</span><span class="sub num">${sub || ''}</span></div>`;
    const tile = (label, rows, cls) => `<div class="tile ${cls || ''}"><span class="label">${label}</span>${rows}</div>`;
    const both = (fn) => ['L', 'R'].map((c) => fn(c, R[c])).join('');
    const t = [];
    if (p.tone) {
      t.push(tile('Level', both((c, r) => row(c, m(r.fund, 3), 'dBV', volts(r.fund))), p.overloaded ? 'over' : ''));
      t.push(tile('THD', both((c, r) => row(c, r.thd === null ? '—' : m(r.thd, 1), 'dB', r.thd === null ? 'no harmonics in band' : pct(r.thd)))));
      t.push(tile('THD+N', both((c, r) => row(c, m(r.thdn, 1), 'dB', pct(r.thdn)))));
      t.push(tile('SNR', both((c, r) => row(c, m(r.snr, 1), 'dB', ''))));
      t.push(tile('Phase against the generator', both((c, r) => row(c, r.phase === null ? '—' : sg(r.phase, 3), '°', 'delay removed'))));
    } else {
      t.push(tile('Noise, 20 Hz – 20 kHz', both((c, r) => row(c, m(r.rms, 1), 'dBV', volts(r.rms))), p.overloaded ? 'over' : ''));
      t.push(tile('A-weighted', both((c, r) => row(c, m(r.a, 1), 'dBV', ''))));
      t.push(tile('DC offset', both((c, r) => row(c, sg(r.dc, 2), 'mV', 'removed before analysis'))));
    }
    $('#tiles').innerHTML = t.join('');
  }

  // -- the spectrum -------------------------------------------------------------------------------------------------------
  const GEO = { L: 52, R: 10, T: 8, B: 26, top: 10, bot: -180 };
  function draw() {
    const cv = $('#plot'), box = $('#plotBox');
    const dpr = window.devicePixelRatio || 1;
    const W = box.clientWidth || 1000, H = box.clientHeight || 380;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const css = getComputedStyle($('#app'));
    const col = (n) => css.getPropertyValue(n).trim();
    const pw = W - GEO.L - GEO.R, ph = H - GEO.T - GEO.B;
    const p = S.last;
    const fmin = p ? p.fmin : 10, fmax = p ? p.fmax : S.fs / 2;
    const xf = (f) => GEO.L + Math.log(f / fmin) / Math.log(fmax / fmin) * pw;
    const yv = (v) => GEO.T + Math.min(1, Math.max(0, (GEO.top - v) / (GEO.top - GEO.bot))) * ph;
    ctx.lineWidth = 1;
    for (let dec = 10; dec < fmax; dec *= 10) {
      for (let k = 1; k <= 9; k++) {
        const f = k * dec;
        if (f < fmin || f > fmax) continue;
        ctx.strokeStyle = k === 1 || k === 2 || k === 5 ? col('--grid-major') : col('--grid');
        const x = Math.round(xf(f)) + 0.5;
        ctx.beginPath(); ctx.moveTo(x, GEO.T); ctx.lineTo(x, GEO.T + ph); ctx.stroke();
      }
    }
    ctx.font = '11px -apple-system, system-ui, sans-serif';
    ctx.fillStyle = col('--text-3');
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (let v = GEO.top - (GEO.top % 20); v >= GEO.bot; v -= 20) {
      const y = Math.round(yv(v)) + 0.5;
      ctx.strokeStyle = v === 0 ? col('--grid-major') : col('--grid');
      ctx.beginPath(); ctx.moveTo(GEO.L, y); ctx.lineTo(GEO.L + pw, y); ctx.stroke();
      ctx.fillText(m(v, 0), GEO.L - 8, y);
    }
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000]) {
      if (f > fmax) continue;
      ctx.fillText(f >= 1000 ? f / 1000 + 'k' : String(f), xf(f), GEO.T + ph + 7);
    }
    ctx.textAlign = 'right';
    ctx.fillText('Hz', GEO.L + pw, GEO.T + ph + 7);
    ctx.textAlign = 'left';
    ctx.textBaseline = 'bottom';
    ctx.fillText('dBV', 4, GEO.T + 10);
    ctx.strokeStyle = col('--line-strong');
    ctx.beginPath(); ctx.moveTo(GEO.L + 0.5, GEO.T); ctx.lineTo(GEO.L + 0.5, GEO.T + ph + 0.5); ctx.lineTo(GEO.L + pw, GEO.T + ph + 0.5); ctx.stroke();
    if (!p) return;
    const n = p.cols;
    const trace = (mx, mn, color) => {
      ctx.strokeStyle = color;
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const x = GEO.L + (i + 0.5) / n * pw;
        const y1 = yv(mx[i] / 10), y2 = yv(mn[i] / 10);
        if (i === 0) ctx.moveTo(x, y1); else ctx.lineTo(x, y1);
        ctx.lineTo(x, y2);
      }
      ctx.stroke();
    };
    if (S.showR) trace(p.spec.Rmx, p.spec.Rmn, col('--trace-r'));
    if (S.showL) trace(p.spec.Lmx, p.spec.Lmn, col('--trace-l'));
    if (S.cur !== null) {
      const x = Math.round(GEO.L + (S.cur + 0.5) / n * pw) + 0.5;
      ctx.strokeStyle = col('--text-3');
      ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(x, GEO.T); ctx.lineTo(x, GEO.T + ph); ctx.stroke();
      ctx.setLineDash([]);
    }
  }
  $('#plot').addEventListener('mousemove', (e) => {
    const p = S.last;
    if (!p) return;
    const r = e.currentTarget.getBoundingClientRect();
    const pw = r.width - GEO.L - GEO.R;
    const frac = (e.clientX - r.left - GEO.L) / pw;
    if (frac < 0 || frac > 1) { S.cur = null; $('#cursor').classList.add('hidden'); draw(); return; }
    const i = Math.min(p.cols - 1, Math.max(0, Math.floor(frac * p.cols)));
    S.cur = i;
    const f = p.fmin * Math.pow(p.fmax / p.fmin, (i + 0.5) / p.cols);
    const cur = $('#cursor');
    cur.innerHTML = `<b>${hz(f)}</b><span style="color: var(--trace-l)">L ${m(p.spec.Lmx[i] / 10, 1)}</span><span style="color: var(--trace-r)">R ${m(p.spec.Rmx[i] / 10, 1)}</span>`;
    cur.style.left = Math.min(r.width - 120, Math.max(120, e.clientX - r.left)) + 'px';
    cur.classList.remove('hidden');
    draw();
  });
  $('#plot').addEventListener('mouseleave', () => { S.cur = null; $('#cursor').classList.add('hidden'); draw(); });

  // -- the self-test (python -m app --smoke) ------------------------------------------------------------------------------
  async function waitFor(fn, ms) {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { if (fn()) return true; await sleep(100); }
    throw new Error('timed out waiting');
  }
  function tracePixels() {
    const cv = $('#plot'), ctx = cv.getContext('2d');
    const img = ctx.getImageData(0, 0, cv.width, cv.height).data;
    const want = getComputedStyle($('#app')).getPropertyValue('--trace-l').trim();
    const rgb = [1, 3, 5].map((k) => parseInt(want.substr(k, 2), 16));
    let hits = 0;
    for (let i = 0; i < img.length; i += 4) {
      if (Math.abs(img[i] - rgb[0]) < 30 && Math.abs(img[i + 1] - rgb[1]) < 30 && Math.abs(img[i + 2] - rgb[2]) < 30) hits++;
    }
    return hits;
  }
  async function smoke() {
    const res = { ok: false, steps: [] };
    const step = async (t) => { res.steps.push(t); await api().log(t); };
    try {
      S.cfg = Object.assign(S.cfg, { tone: true, freq: 1000, level: -6, channels: 'LR', wiring: 'balanced', inputRange: 6, block: 8192, window: 'Hann' });
      $('#level').value = '-6.0';
      syncControls();
      S.confirmedFor = key();
      await start();
      await waitFor(() => S.last && S.last.tone && S.last.settled, 20000);
      const L = S.last.read.L;
      if (Math.abs(L.fund + 6) > 0.05) throw new Error('level read ' + L.fund);
      await step('tone read ' + L.fund + ' dBV, THD+N ' + L.thdn);
      if ($('#tiles').textContent.indexOf('−6.0') < 0) throw new Error('tiles: ' + $('#tiles').textContent.slice(0, 80));
      const px = tracePixels();
      if (px < 200) throw new Error('spectrum not drawn: ' + px + ' trace pixels');
      await step('spectrum drawn, ' + px + ' trace pixels');
      const r = await api().set_tone(2000, -6, 'LR');
      if (r.error) throw new Error(r.error);
      await waitFor(() => S.last && S.last.tone && Math.abs(S.last.tone - 2000) < 10 && S.last.settled, 20000);
      await step('live change to ' + S.last.tone + ' Hz');
      await stop();
      if (S.status.running || S.status.armed) throw new Error('still running or armed after Stop');
      await step('stopped and disarmed');
      res.ok = true;
    } catch (e) { res.error = String(e && e.message ? e.message : e); }
    await api().smoke_report(res);
  }

  async function smokeQuiet() {
    // On the real analyzer with the outputs off: no tone, so no hookup check is needed.
    const res = { ok: false, steps: [] };
    const step = async (t) => { res.steps.push(t); await api().log(t); };
    try {
      if (!S.status || !S.status.connected || S.status.demo) throw new Error('not connected to the QA403');
      S.cfg = Object.assign(S.cfg, { tone: false, inputRange: 0, block: 32768, window: 'Hann' });
      syncControls();
      await start();
      await waitFor(() => S.last && S.last.index >= 2, 20000);
      const L = S.last.read.L, R = S.last.read.R;
      if (!(L.rms < -100 && R.rms < -100)) throw new Error('noise ' + L.rms + ' / ' + R.rms);
      await step('live noise ' + L.rms + ' / ' + R.rms + ' dBV, block ' + S.last.index);
      const px = tracePixels();
      if (px < 200) throw new Error('spectrum not drawn: ' + px + ' trace pixels');
      await step('spectrum drawn, ' + px + ' trace pixels');
      await stop();
      if (S.status.running || S.status.armed) throw new Error('still running or armed after Stop');
      await step('stopped; outputs never armed');
      res.ok = true;
    } catch (e) { res.error = String(e && e.message ? e.message : e); }
    await api().smoke_report(res);
  }

  // -- start ----------------------------------------------------------------------------------------------------------------
  async function init() {
    if (init.done) return;
    init.done = true;
    try { await setup(); } catch (e) {
      const msg = 'The window failed to start: ' + (e && e.message ? e.message : e);
      banner(msg, 'bad');
      try { await api().log(msg); if (S.smoke) await api().smoke_report({ ok: false, error: msg }); } catch (e2) { /* nothing more to do */ }
    }
  }
  async function setup() {
    buildRange();
    syncControls();
    draw();
    const h = await api().hello();
    if (h.smoke) await api().log('window up, starting the self-test');
    S.smoke = h.smoke || false;
    const st = await api().connect(h.smoke === 'demo' ? true : null);
    if (st.error) {
      applyStatus(await api().status());
      banner(st.error, 'bad', 'Use demo mode', async () => { const s2 = await api().connect(true); if (!s2.error) { clearBanner(); applyStatus(s2); } });
    } else applyStatus(st);
    setInterval(poll, 120);
    setInterval(async () => { if (window.pywebview) applyStatus(await api().status()); }, 1000);
    window.addEventListener('resize', draw);
    if (S.smoke === 'hw') smokeQuiet(); else if (S.smoke) smoke();
  }
  // pywebview attaches the API's methods asynchronously: wait for its ready event unless they are already there.
  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.hello === 'function') init();
  else window.addEventListener('pywebviewready', init);
})();
